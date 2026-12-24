# AGENTS.md — Persistent Instructions for Codex/Claude Code

## Project Overview

This is a Cloudflare Workers Python application for a Telegram Mini App comment
system. It is deployed to Cloudflare Workers free tier with D1 database.

## Key Commands

```bash
# Run tests (pure stdlib, no live services)
uv run python -m unittest discover tests

# Run the Worker locally through pywrangler
uv run pywrangler dev

# Type check (if mypy configured)
# mypy src/

# Lint/format
uv run ruff check . && uv run ruff format --check .
```

## File Structure

```
src/
  entry.py            # Cloudflare Workers top-level entrypoint shim
  cloudflare_telegram_comment_bot/
    worker.py         # Cloudflare Workers fetch handler (entry point)
    config.py         # Environment binding helpers
    auth/
      init_data.py    # Telegram Mini App HMAC-SHA-256 validation
    db/
      queries.py      # D1 query helpers (sync/awaitable agnostic)
    membership/
      check.py        # Channel membership verification
    comments/
      service.py      # Comment CRUD, idempotency, moderation
    telegram/
      api.py          # Bot API client (outbound fetch)
      webhook.py      # Webhook update routing
    admin/
      commands.py     # Admin bot command handlers
tests/
  fakes/d1.py         # Real SQLite-backed D1 test double
  test_admin.py       # Admin command tests
  test_auth.py        # initData validation tests
  test_comments.py    # Comment service tests
  test_worker.py      # Worker HTTP/webhook/API tests
migrations/
  0001_init.sql
  0002_rate_limits_and_post_uniqueness.sql
```

## Development Rules

1. **Never commit secrets** — use `.dev.vars` locally, Cloudflare Worker Secrets
   in production, GitHub Actions secrets for deployment credentials only
2. **Use parameterized SQL** everywhere — no string interpolation in queries
3. **Test with `tests/fakes/d1.SqliteD1`** — real SQLite with migration applied
4. **All automated tests must pass without live services**
5. **Validate initData on every API request** — never trust `initDataUnsafe`
6. **Check membership server-side** — never trust client-supplied channel/user IDs
7. **Opaque public references only** — never expose internal DB IDs or Telegram
   user IDs in URLs, API responses, or client-side code
8. **Constant-time comparison** for webhook secret and HMAC validation
8. **Use `secrets.token_urlsafe()`** for all public-facing IDs
9. **Idempotency keys** for all comment creation to prevent double-submits
10. **Notification failures must not lose comments** — use fire-and-forget patterns

## Common Tasks

### Adding a Migration

1. Create `migrations/NNNN_description.sql`
2. Apply locally: `python -c "from tests.fakes.d1 import SqliteD1; SqliteD1(apply_migration=True)"`
3. Run tests: `python -m unittest discover tests`

### Adding a Worker Route

1. Add handler in `worker.py` under `_handle_api` or new path
2. Use `_extract_init_data` + `validate_init_data` for auth
3. Use `_tg_get_chat_member` for membership checks
4. Return `_json_response` or `_error`

### Extending the Mini App

Edit the `_MINI_APP_HTML` string in `worker.py` (or add a `web/index.html`
and serve it as an asset if it grows). Keep it self-contained — no build step,
and no external CDN dependencies other than the Telegram Web App SDK
(`https://telegram.org/js/telegram-web-app.js`).

## Cloudflare Worker Runtime Notes

- Python Workers use Pyodide / WebAssembly — **no native extensions**
- Use `workers-py` / `pywrangler`, a `WorkerEntrypoint` class and async `fetch`
  method. Do not use an ASGI server as the production entry point.
- Keep `wrangler.jsonc` `"main": "src/entry.py"` so Wrangler attaches
  `cloudflare_telegram_comment_bot/` as a package (pointing `"main"` directly at
  `worker.py` breaks package-relative imports).
- Use `from workers import fetch` (not `from js import fetch`) when passing
  Python keyword arguments (`method=`, `headers=dict`, `body=str`).
- Incoming `js.Request.headers` has case-insensitive `.get()` and no `.items()`
  — use `_header_value()` in `worker.py`.
- D1 bindings are asynchronous — await prepared statement methods. `stmt.all()`
  returns a `D1Result` (`{"results": [...], "success": True, "meta": {...}}`),
  not a bare list — use `_extract_rows()` from `comments/service.py`.
- Environment bindings are on `env` object (e.g. `env.DB`, `env.TELEGRAM_BOT_TOKEN`)
- Always run unit tests before deploying

## Telegram API Notes

- Bot API base: `https://api.telegram.org/bot<TOKEN>/`
- Webhook secret in header: `X-Telegram-Bot-Api-Secret-Token`
- Mini App initData HMAC: derive the secret key with HMAC-SHA-256 using
  `WebAppData` as the key and the bot token as the message, then HMAC the
  sorted `key=value` pairs joined by `\n` (see `auth/init_data.py`)
- `getChatMember` statuses: `creator`, `administrator`, `member`, `restricted`,
  `left`, `kicked` — only first four are eligible

## Security Checklist (per spec)

- [ ] initData HMAC validated server-side
- [ ] auth_date checked against max age
- [ ] Webhook secret validated on every request
- [ ] Update idempotency via `webhook_updates` table
- [ ] Admin commands check numeric user ID, not username
- [ ] Membership verified on every protected action
- [ ] No private data in API responses (no telegram_id, phone, photo)
- [ ] User content escaped in Mini App (no innerHTML with user text)
- [ ] Rate limiting on comment creation (enforced via DB + idempotency)
- [ ] Comments locked/disabled state checked before creation
