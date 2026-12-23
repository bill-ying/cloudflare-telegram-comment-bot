# Telegram Channel Comments

A pseudonymous comment and reply system for posts in a private Telegram broadcast channel. Python Worker routes serve the Mini App and JSON API; D1 stores comments and identity mappings; a bot webhook handles private administrator commands.

## Architecture and constraints

- Python Cloudflare Worker (`workers-py` / `pywrangler`) with async D1 calls.
- Cloudflare D1 (SQLite), versioned SQL migrations, parameterized statements.
- One-level replies, newest 50 comments per page; the Mini App displays each page chronologically.
- Telegram Mini App data is HMAC-validated on every API request, and membership is checked with Telegram `getChatMember` on every discussion read or write.
- The `Comment removed by admin` tombstone hides content while preserving reply links. Moderators can restore the original comment.
- D1 records only the numeric Telegram ID, current username and a generated stable pseudonym. Public APIs return neither Telegram IDs nor names, phone numbers or photos.
- The Telegram-provided Web App SDK is loaded from `telegram.org` so the Mini App can obtain its signed launch data. Application assets otherwise have no build step or third-party package dependencies.

Python Workers run in Pyodide/WebAssembly. D1 methods are asynchronous and the application awaits them. The Worker uses the `python_workers` compatibility flag and the `WorkerEntrypoint` API required by Cloudflare. [Python Workers docs](https://developers.cloudflare.com/workers/languages/python/), [Python D1 example](https://developers.cloudflare.com/d1/examples/query-d1-from-python-workers/).

## Requirements

- Python 3.13, `uv`, and Node.js (required by `pywrangler`).
- A Cloudflare account on Workers Free and a D1 database.
- A Telegram bot and a private channel where the bot has administrator rights.
- A GitHub repository for CI and manual deployment.

No paid service is required. Cloudflare and Telegram quotas still apply; see [Free-plan limits](#free-plan-limits).

## Telegram setup

1. Create a bot with [@BotFather](https://t.me/BotFather). Keep its token private.
2. Add the bot as an administrator of the private broadcast channel. It needs permission to edit channel messages for `/attach`; channel post updates can be enabled if you later add automatic association.
3. Find the channel ID and the owner’s numeric Telegram user ID using a trusted Telegram ID utility or the bot’s controlled update logs. Do not put either value in browser code.
4. Record the bot username and configure a Mini App short name with BotFather. After the Worker’s first deployment, set its URL to `https://<worker-name>.<workers-subdomain>.workers.dev/app`. The app short name is used to make channel Comment buttons open the right Mini App with an opaque `startapp` value.

The owner must start a private chat with the bot before the bot can send private admin notifications. Ordinary subscribers can open the Mini App from the channel Comment button; they do not need to join a discussion group.

## Cloudflare setup

Create a D1 database (this creates a resource in your account, so run it only in the account you intend to use):

```bash
uv run pywrangler login
uv run pywrangler d1 create telegram-comments
```

Replace the placeholder database ID and the channel/admin/bot username placeholders in `wrangler.jsonc` with the values collected during Telegram setup. These non-secret bindings are only visible to Worker code; they are never included in Mini App responses.

For local work, copy the placeholder file and enter credentials locally:

```bash
cp .dev.vars.example .dev.vars
```

`.dev.vars` is ignored by Git. It must contain the bot token and webhook secret locally. Do not send credentials in chat or commit them.

Apply migrations locally and start the Worker:

```bash
uv run pywrangler d1 migrations apply telegram-comments --local
uv run pywrangler dev
```

The local Worker URL is printed by `pywrangler`. API calls require valid Telegram Mini App `initData`; opening `/app` in an ordinary browser intentionally does not grant a test identity. Automated tests use mocked Telegram responses and in-memory SQLite instead.

## Database migrations

`migrations/0001_init.sql` creates users, posts, comments, webhook update idempotency and config tables. `0002_rate_limits_and_post_uniqueness.sql` adds a unique channel/message association and the D1-backed comment creation throttle. The database keeps hidden comment bodies for possible restoration; posts/users are not automatically purged. To delete data, take a backup and use a reviewed, explicit SQL migration.

For production, apply migrations separately before deploying code that depends on them:

```bash
uv run pywrangler d1 migrations apply telegram-comments --remote
```

Review the migration and target database in the command output first. The GitHub deployment workflow does not apply migrations.

## Configure Worker secrets and webhook

After the first Worker deployment, set production secrets through Wrangler or the Cloudflare dashboard:

```bash
uv run pywrangler secret put TELEGRAM_BOT_TOKEN
uv run pywrangler secret put TELEGRAM_WEBHOOK_SECRET
```

Use a random webhook secret accepted by Telegram (for example, generate one locally with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`). After deployment, set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, and `WORKER_URL` in a trusted local shell without saving them in shell history, then run:

```bash
curl --fail --silent --show-error -X POST \
  "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/setWebhook" \
  --data-urlencode "url=${WORKER_URL}/webhook" \
  --data-urlencode "secret_token=${TELEGRAM_WEBHOOK_SECRET}"
```

The Worker checks `X-Telegram-Bot-Api-Secret-Token` with constant-time comparison and deduplicates update IDs in D1.

The owner can also set the public admin label with `/setadminname <name>`. `ADMIN_DISPLAY_NAME` is the initial default.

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

Tests use the repository’s SQLite-backed D1 fake and mocked Telegram requests. They do not contact a live bot, Cloudflare account, or production database. CI installs tooling without production secrets and applies every SQL migration to an in-memory SQLite database.

## CI and deployment

`.github/workflows/ci.yml` runs on pushes and pull requests to `main`. `.github/workflows/deploy.yml` is manually dispatched and restricted to the `main` branch; it uses `pywrangler deploy` and never receives the Telegram bot token. A manual workflow dispatch is the explicit deployment action. Configure GitHub `CLOUDFLARE_API_TOKEN` as a repository/environment secret and `CLOUDFLARE_ACCOUNT_ID` as an environment variable or secret. Use a narrowly scoped token with Workers edit/deploy permission for only the target account. Configure the `production` GitHub environment with required reviewers if additional approval is desired. [Cloudflare GitHub Actions guidance](https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/).

For the first setup, update the D1 database ID and non-secret bindings in Wrangler, apply remote migrations, run CI, and manually dispatch **Deploy Python Worker** from `main`. After that first deployment, set Worker secrets and configure the Telegram webhook. For later code updates, run CI and manually dispatch the workflow again. Deployment does not set the Telegram webhook or modify the database schema.

## Free-plan limits and monitoring

Cloudflare documents Workers Free at 100,000 requests/day and 10 ms CPU time per invocation. D1 Free currently includes 5 million rows read/day, 100,000 rows written/day, 5 GB total account storage, up to 10 databases, and a 500 MB per-database size limit. A Free Worker invocation can issue 50 D1 queries; this design keeps each route within that limit. D1 rejects queries after daily read/write limits are reached; at storage capacity inserts and schema changes fail. Monitor Worker invocations/CPU and D1 row metrics/storage in the Cloudflare dashboard. Limits and plans change, so recheck the official pages before launch: [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/), [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/), and [D1 limits](https://developers.cloudflare.com/d1/platform/limits/).

## License

MIT
