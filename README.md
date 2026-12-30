# Telegram Channel Comments

A pseudonymous comment and reply system for posts in a private Telegram broadcast channel. An Angular Mini App uses NgRx SignalStore for browser state; Python Worker routes serve its static assets and JSON API; D1 stores comments and identity mappings; a bot webhook handles private administrator commands.

## Architecture and constraints

- Python Cloudflare Worker (`workers-py` / `pywrangler`) with async D1 calls.
- Cloudflare D1 (SQLite), versioned SQL migrations, parameterized statements.
- One-level replies, newest 50 comments per page; the Mini App displays each page chronologically.
- Telegram Mini App data is HMAC-validated on every API request, and membership is checked with Telegram `getChatMember` on every discussion read or write.
- The `Comment removed by admin` tombstone hides content while preserving reply links. Moderators can restore the original comment.
- D1 records only the numeric Telegram ID, current username and a generated stable pseudonym. Public APIs return neither Telegram IDs nor names, phone numbers or photos.
- The Telegram-provided Web App SDK is loaded from `telegram.org` so the Mini App can obtain its signed launch data. Angular is built into `frontend/dist/comments-mini-app/browser/` before Wrangler deploys static assets.

Python Workers run in Pyodide/WebAssembly. D1 methods are asynchronous and the application awaits them. The Worker uses the `python_workers` compatibility flag and the `WorkerEntrypoint` API required by Cloudflare. [Python Workers docs](https://developers.cloudflare.com/workers/languages/python/), [Python D1 example](https://developers.cloudflare.com/d1/examples/query-d1-from-python-workers/).

## Requirements

- Python 3.13, `uv`, and Node.js with npm (for the Angular build and `pywrangler`).
- A Cloudflare account on Workers Free and a D1 database.
- A Telegram bot and a private channel where the bot has administrator rights.
- A GitHub repository for CI and manual deployment.

No paid service is required. Cloudflare and Telegram quotas still apply.

## Telegram setup

1. Create a Telegram bot. Keep its token private.
2. Add the bot as an administrator of the private broadcast channel. It needs permission to edit channel messages for `/attach`. Incoming `channel_post` and `edited_channel_post` updates for the configured channel automatically register or update post titles in D1.
3. Find the channel ID and the owner’s numeric Telegram user ID using a trusted Telegram ID utility or the bot’s controlled update logs. The channel ID is typically a negative `-100…` value; the owner ID is the owner’s personal user ID, not the channel ID. Do not put either value in browser code.
4. Record the bot username and create a Mini App for that bot with BotFather (`/newapp`). Use the short name `comments` (matching `MINI_APP_SHORT_NAME` in `wrangler.jsonc`) and set its URL to `https://<worker-name>.<workers-subdomain>.workers.dev/app`. The test and production bots each need a Mini App entry pointing at their matching Worker. The app short name is used to make channel Comment buttons open the right Mini App with an opaque `startapp` value.

The owner must start a private chat with the bot before the bot can send private admin notifications. Ordinary subscribers can open the Mini App from the channel Comment button; they do not need to join a discussion group.

## Cloudflare setup

The base Wrangler configuration is the test environment (`cloudflare-telegram-comment-bot`, database `telegram-comments`). The named `production` environment deploys `cloudflare-telegram-comment-bot-production` and binds `telegram-comments-production`. Create both D1 databases in the same Cloudflare account used by the deployment credentials. These commands create resources, so skip any database that already exists:

```bash
uv run pywrangler login
uv run pywrangler d1 create telegram-comments
uv run pywrangler d1 create telegram-comments-production
```

Update the matching D1 `database_id` values in `wrangler.jsonc` if using different databases. Non-secret defaults are also configured there (`ADMIN_DISPLAY_NAME`, `PUBLIC_IDENTITY_MODE`, `MAX_COMMENT_LENGTH`, `INIT_DATA_MAX_AGE_SECONDS`, `MINI_APP_SHORT_NAME`). Private identifiers (`TELEGRAM_CHANNEL_ID`, `ADMIN_TELEGRAM_USER_ID`, `BOT_USERNAME`) and credentials (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`) are stored as Cloudflare Worker secrets, separately on the test and production Workers. None of these bindings are included in Mini App responses.

## Database migrations

`migrations/0001_init.sql` creates users, posts, comments, webhook update idempotency and config tables. `0002_rate_limits_and_post_uniqueness.sql` adds a unique channel/message association and the D1-backed comment creation throttle. `0003_remove_redundant_indexes.sql` removes explicit indexes already covered by unique constraints and an unused username index. The database keeps hidden comment bodies for possible restoration; posts/users are not automatically purged. To delete data, take a backup and use a reviewed, explicit SQL migration.

Apply migrations separately to the database for the environment you intend to use. Review the target shown by Wrangler before applying. For production:

```bash
uv run pywrangler d1 migrations list telegram-comments-production --remote --env production
uv run pywrangler d1 migrations apply telegram-comments-production --remote --env production
```

For test, omit `--env production` and use the base database name:

```bash
uv run pywrangler d1 migrations list telegram-comments --remote
uv run pywrangler d1 migrations apply telegram-comments --remote
```

The GitHub deployment workflow builds the Mini App but does not apply migrations.

## Configure Worker secrets and webhook

Set each environment's five secrets on its own Worker through Wrangler or the Cloudflare dashboard. Wrangler prompts for each value; do not put secret values directly in shell commands. These commands target the production Worker:

```bash
uv run pywrangler secret put TELEGRAM_BOT_TOKEN --env production
uv run pywrangler secret put TELEGRAM_WEBHOOK_SECRET --env production
uv run pywrangler secret put TELEGRAM_CHANNEL_ID --env production
uv run pywrangler secret put ADMIN_TELEGRAM_USER_ID --env production
uv run pywrangler secret put BOT_USERNAME --env production
```

For the test/base Worker, use the same commands without `--env production`. `uv run pywrangler secret list` and `uv run pywrangler secret list --env production` show the names configured on each Worker, not their values.

Use a random webhook secret accepted by Telegram (for example, generate one locally with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`) and keep it available for the webhook setup. After deploying the production Worker, enter the bot token and webhook secret at hidden prompts and set the production Worker URL:

```bash
read -rs -p "Production bot token: " TELEGRAM_BOT_TOKEN && echo
read -rs -p "Production webhook secret: " TELEGRAM_WEBHOOK_SECRET && echo
WORKER_URL="https://cloudflare-telegram-comment-bot-production.<workers-subdomain>.workers.dev"
curl --fail --silent --show-error -X POST \
  "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/setWebhook" \
  --data-urlencode "url=${WORKER_URL}/webhook" \
  --data-urlencode "secret_token=${TELEGRAM_WEBHOOK_SECRET}"
unset TELEGRAM_BOT_TOKEN TELEGRAM_WEBHOOK_SECRET WORKER_URL
```

The Worker checks `X-Telegram-Bot-Api-Secret-Token` with constant-time comparison and deduplicates update IDs in D1.

The owner can also set the public admin label with `/setadminname <name>`. `ADMIN_DISPLAY_NAME` is the initial default.

### Verify deployment and webhook

If the bot does not reply to `/start`, check:

1. Webhook status (does not print your token or secret):
   ```bash
   read -rs -p "Bot token: " TELEGRAM_BOT_TOKEN && echo
   curl --fail --silent --show-error \
     "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getWebhookInfo"
   echo
   unset TELEGRAM_BOT_TOKEN
   ```
2. Production secret names and remote migration status:
   ```bash
   uv run pywrangler secret list --env production
   uv run pywrangler d1 migrations list telegram-comments-production --remote --env production
   ```
3. Live Worker logs while sending `/start`:
   ```bash
   uv run pywrangler tail --env production
   ```

## Bot commands and post buttons

Use commands in the bot’s private chat:

| Command | Purpose |
| --- | --- |
| `/start`, `/help` | Show usage. |
| `/attach <message_id>` | Register an existing post in the configured channel and add its Comment button. |
| `/comments` | Show recent comments privately, including author numeric IDs for admin identification. |
| `/reply <comment_ref> <text>` | Add a public admin reply to the selected comment. |
| `/hide <comment_ref>`, `/restore <comment_ref>` | Hide or restore a comment. |
| `/lock <post_ref>`, `/unlock <post_ref>` | Lock or reopen a discussion. |
| `/disable <post_ref>`, `/enable <post_ref>` | Disable or enable comment creation for a post. |
| `/setadminname <name>` | Change the public administrator label. |
| `/stats` | Show a total comment count. |

All admin operations compare the sender’s numeric ID with `ADMIN_TELEGRAM_USER_ID`. `/attach` accepts only a message ID, always combines it with the configured channel ID, and creates an opaque random post reference. It depends on Telegram allowing the bot to edit that channel message. If Telegram rejects the edit, verify bot permissions and channel/message IDs; the created reference can be retried. The button uses a Telegram Mini App deep link (`t.me/<bot>/<app>?startapp=<opaque-ref>`), not a sequential database ID.

New comments are stored before a best-effort private admin notification is sent. Notification failure does not roll back the comment. Subscribers can be notified privately only after they start the bot; subscriber reply notifications are not enabled in this initial implementation.

## Identity and privacy

By default, commenters with a Telegram username display as `@username`; users without one receive a stable generated `Member …` pseudonym. Set `PUBLIC_IDENTITY_MODE=pseudonym_only` to use pseudonyms for everyone. Comment display names are snapshots, so changing a username affects future comments only. Admin comments use the configured public label and an Admin badge.

A Telegram username can contain someone’s real name or identifying details. This system reduces exposure of Telegram account fields but cannot guarantee that a chosen username is anonymous. Phone numbers and profile photos are not collected. The private user-to-Telegram-ID mapping is stored in D1 for membership checks and admin identification. Hidden comment text remains in D1 to support restore. Plan retention and deletion accordingly.

## Tests and checks

```bash
uv run python -m unittest discover tests -v
uv run ruff check .
uv run ruff format --check .
```

Tests use the repository’s SQLite-backed D1 fake and mocked Telegram requests. They do not contact a live bot, Cloudflare account, or production database. CI builds the Angular frontend (`frontend/`), runs lint/format checks and unit tests without production secrets, applies every SQL migration to an in-memory SQLite database, and validates the Wrangler config with `pywrangler deploy --dry-run`.

## CI and deployment

`.github/workflows/ci.yml` runs on pushes and pull requests to `main`. `.github/workflows/deploy.yml` is manually dispatched and restricted to the `main` branch. Choose `test` or `production` in its `deployment_target` input; it defaults to `test`. The workflow uses `pywrangler deploy` for test and `pywrangler deploy --env production` for production, and never receives the Telegram bot token. Configure GitHub `CLOUDFLARE_API_TOKEN` as an environment secret and `CLOUDFLARE_ACCOUNT_ID` as an environment variable or secret in both GitHub environments. These are deployment credentials, separate from Telegram secrets stored on each Cloudflare Worker. Use a narrowly scoped token with Workers edit/deploy permission for only the target account. Configure the `production` GitHub environment with required reviewers if additional approval is desired. [Cloudflare GitHub Actions guidance](https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/).

For initial production setup, configure the production D1 database ID and non-secret defaults in `wrangler.jsonc`, apply production migrations, run CI, and manually dispatch **Deploy Python Worker** from `main` with `deployment_target=production`. After the first deployment, set the five production Worker secrets, create the `comments` Mini App for the production bot with the production `/app` URL, and configure that bot's webhook. For later code updates, run CI and manually dispatch the workflow with the intended target. Deployment does not set the Telegram webhook or modify the database schema.

## License

[GNU General Public License v3](LICENSE)
