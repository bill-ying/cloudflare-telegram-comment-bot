# AGENTS.md — Persistent Project Instructions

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

# Build the Angular Mini App
npm --prefix frontend ci && npm --prefix frontend run build
```

## File Structure

```
src/
  entry.py            # Cloudflare Workers top-level entrypoint shim
  cloudflare_telegram_comment_bot/
    worker.py         # Cloudflare Workers fetch handler (entry point); thin routing only
    config.py         # Typed environment binding wrapper
    identity.py       # Public display-identity strategies (Strategy)
    auth/
      init_data.py    # Telegram Mini App HMAC-SHA-256 validation
    db/
      adapter.py      # D1 adapter contract (first/all/run/batch) + implementations
    membership/
      policy.py       # Channel membership policy (Strategy) with TTL cache (Decorator)
    comments/
      repository.py   # D1 SQL access layer
      service.py      # Comment CRUD, idempotency, moderation
      factory.py      # Entity factories (internal IDs, public refs, pseudonyms)
    telegram/
      api.py          # Bot API client (Adapter)
    admin/
      commands.py     # Command registry (Command pattern)
    notifications/
      events.py       # Domain events (Observer)
frontend/             # Angular Mini App (NgRx SignalStore); built to frontend/dist/comments-mini-app/browser/
tests/
  fakes/d1.py         # Real SQLite-backed D1 test double (adapter implementation)
  test_adapter.py     # D1Database adapter and row helper tests
  test_admin.py       # Admin command tests
  test_admin_registry.py # Admin command registry tests
  test_auth.py        # initData validation tests
  test_comments.py    # Comment service tests
  test_config.py      # Config binding tests
  test_identity.py    # Identity strategy tests
  test_membership.py  # Membership policy and cache tests
  test_notifications.py # Event bus and admin notifier tests
  test_worker.py      # Worker HTTP/webhook/API tests
migrations/
  0001_init.sql
  0002_rate_limits_and_post_uniqueness.sql
  0003_remove_redundant_indexes.sql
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
9. **Use `secrets.token_urlsafe()`** for all public-facing IDs
10. **Idempotency keys** for all comment creation to prevent double-submits
11. **Notification failures must not lose comments** — use fire-and-forget patterns

## Common Tasks

### Adding a Migration

1. Create `migrations/NNNN_description.sql`
2. Apply locally: `python -c "from tests.fakes.d1 import SqliteD1; SqliteD1(apply_migration=True)"`
3. Run tests: `python -m unittest discover tests`

### Adding a Worker Route

Target (object-oriented):
1. Add a route handler class in `worker.py` (subclass `ApiRoute`) and register
   it in the `_route_for` route table.
2. Handlers receive their collaborators via the `_RouteContext` parameter
   object (see `worker.py`).
3. Use `_extract_init_data` + `validate_init_data` from `auth/init_data.py`
   for auth.
4. Use the membership policy from `membership/policy.py` for checks.
5. Return `_json_response` or `_error`.

### Extending the Mini App

Edit the Angular app in `frontend/src/` and build it with
`npm --prefix frontend run build` (outputs to
`frontend/dist/comments-mini-app/browser/`, served as Worker static assets from
`wrangler.jsonc`). Do not embed the Mini App as an inline Python string in
`worker.py`. Any frontend build step must use free tooling only. External CDN
dependencies are not allowed other than the Telegram Web App SDK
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
  not a bare list — use `rows_to_dicts()` from `db/adapter.py`
  (imported by `CommentRepository`).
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

## Object-Oriented Design Rules (target architecture)

The project must be object-oriented. Module-level free functions are
acceptable only for pure, stateless helpers; stateful or polymorphic
behavior must live in classes with explicit dependencies. Any deviation
must be documented with a reason.

Required GoF patterns:

1. **Adapter** — one asynchronous D1 contract (`first`, `all`, `run`,
   `batch`) with two implementations: the Cloudflare D1 binding and the
   SQLite test double. No ad-hoc awaitable-or-sync guards (`_value`,
   `resolve`, `_await_value`) in business code.
2. **Command** — admin bot commands and Mini App API routes are command
   or route registry objects, not if/elif dispatch chains.
3. **Strategy** — pluggable policies: public identity/display-name
   selection, moderation actions (`hide`/`restore`), and membership
   eligibility (which `getChatMember` statuses may participate).
4. **Factory** — entity creation (internal IDs, public refs,
   pseudonyms, idempotency-key scoping) centralized in factories.
5. **Observer** — comment creation publishes a domain event; admin
   notification is a fire-and-forget subscriber (failures logged,
   never lose the stored comment).
6. **Decorator** — cross-cutting concerns (membership TTL cache,
   comment rate limiting) as decorators, not inline. Do not wire an
   in-memory membership cache into the request-scoped Worker composition
   root; it is discarded after every invocation.

Rules:

- Never use module-level mutable globals (`_global_fetch`, `_cache`,
  `_local_connection`) in production code.
- Tests must construct real objects with fake adapters; no monkeypatching
  of module globals.
- Exactly one Telegram client, one membership policy, and one
  data-access layer; remove dead or duplicated modules when refactoring.
