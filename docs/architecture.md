# Architecture and data flow

## Module structure

The backend is object-oriented with dependencies injected through constructors
or a single request-context object (`_RouteContext`):

- `src/cloudflare_telegram_comment_bot/worker.py` --- composition root (`App`
  class), webhook update routing (`process_update`, including `channel_post` /
  `edited_channel_post` registration via `upsert_channel_post`), and request
  dispatcher. Route handlers subclass `ApiRoute` and are registered in
  `_route_for`.
- `src/cloudflare_telegram_comment_bot/config.py` --- typed `Config` binding
  wrapper.
- `src/cloudflare_telegram_comment_bot/db/adapter.py` --- `Database` protocol +
  `D1Database` adapter (Adapter pattern). All D1 access goes through this
  layer; `tests/fakes/d1.SqliteD1` implements the same protocol for tests.
- `src/cloudflare_telegram_comment_bot/auth/init_data.py` --- Telegram Mini App
  `initData` HMAC-SHA-256 validation (`validate_init_data`, `extract_user`).
- `src/cloudflare_telegram_comment_bot/membership/policy.py` ---
  `MembershipPolicy` strategy with `StandardStatusEligibility`. The reusable
  `CachedMembershipPolicy` decorator is not wired into the Worker because the
  Worker entrypoint and its `App` are created per invocation; its in-memory
  cache would not survive across requests.
- `src/cloudflare_telegram_comment_bot/comments/repository.py` ---
  `CommentRepository` (D1 SQL access).
- `src/cloudflare_telegram_comment_bot/comments/factory.py` --- `EntityFactory`
  for IDs, public refs, pseudonyms and scoped idempotency keys (Factory
  pattern).
- `src/cloudflare_telegram_comment_bot/comments/service.py` ---
  `CommentService` orchestration plus `comment_public_view` public projection.
- `src/cloudflare_telegram_comment_bot/telegram/api.py` --- `TelegramClient`
  outbound API client (Adapter).
- `src/cloudflare_telegram_comment_bot/admin/commands.py` --- `AdminCommand`
  objects in an `AdminCommandRegistry` (Command pattern); `build_registry()`
  constructs all 13 commands.
- `src/cloudflare_telegram_comment_bot/notifications/events.py` ---
  `CommentCreated` domain event, `CommentEventBus`, `AdminCommentNotifier`
  (Observer pattern; fire-and-forget).
- `src/cloudflare_telegram_comment_bot/identity.py` --- `IdentityStrategy`
  implementations (`UsernameOrPseudonym`, `PseudonymOnly`, `AdminName`) for
  public display identity (Strategy pattern).
- `frontend/` --- Angular Mini App (NgRx SignalStore), built into
  `frontend/dist/comments-mini-app/browser/` and served as static assets.

## Request flow

1. Telegram opens `/app` through the bot’s Mini App deep link. The link
   contains only a random public post reference. In production, Wrangler's
   static-asset router (`not_found_handling: "single-page-application"`,
   `run_worker_first: ["/api/*", "/webhook", "/health"]`) serves the built
   Angular SPA directly without invoking the Python Worker.
2. The page sends Telegram `initData` in `Authorization: tma …` on each API
   request. The `App` composition root validates its HMAC and freshness via
   `validate_init_data`.
3. The route handler checks current channel membership with Telegram
   `getChatMember` through `StandardStatusEligibility`, resolves the public
   post reference against the configured channel, and queries D1 through the
   `Database` adapter.
4. For creation, the Worker validates plain text, parent scope and discussion
   state, updates the minimal user record, enforces a per-user D1 throttle and
   inserts with a scoped idempotency key.
5. The comment response contains only a random public reference, display
   snapshot, text, timestamp, admin flag and parent public reference. Internal
   D1 and Telegram IDs stay server-side.
6. A newly stored comment triggers a best-effort private admin notification
   via `CommentEventBus` (Observer). Notification failures are caught after
   the database write and never roll back or lose the stored comment.

## Tables

| Table | Purpose | Sensitive columns |
| --- | --- | --- |
| `users` | Minimal identity mapping and stable fallback display name | `telegram_id`, `username` |
| `posts` | Association between a configured channel message and an opaque public reference | `channel_id`, `message_id`, internal `id` |
| `comments` | Top-level comments, one-level replies, snapshots, moderation state and idempotency | Internal `id`, `author_id`, `post_id`, `idempotency_key` |
| `webhook_updates` | Unique Telegram update IDs for replay suppression | None beyond operational IDs |
| `config` | Admin display name override | None |
| `comment_rate_limits` | Per-author request timestamps for a small rate window | Internal author key |

Post references and comment references are generated with `secrets.token_urlsafe`. Posts are unique by `(channel_id, message_id)`. Comment parent association is restricted to a top-level comment and the same post in service code. Hidden comments retain text so an administrator can restore them; public responses replace hidden text with a tombstone.

## Platform trade-offs

- Telegram Bot API lets `/attach` call `editMessageReplyMarkup`, but it requires the bot to have sufficient rights over the existing channel post. `/attach` uses the configured channel ID and the supplied numeric message ID, then gives the post a Telegram Mini App URL button. It does not rely on a discussion group.
- Admin `/comments` is private to the numeric allowlisted admin and includes Telegram author IDs so the owner can identify a commenter. Those values never go to the Mini App API.
- D1 Free has invocation query limits and daily read/write quotas. Every discussion access calls Telegram membership verification and a small number of D1 statements. The rate limit is five stored creation attempts per author per minute.
- The Worker has no durable queue. Admin notifications use `ctx.waitUntil` where available; failures do not undo comments. A guaranteed retry queue would need a separate service and is outside this free-tier version.
- D1 migrations are not run by CI deployment. Apply and review them separately before dispatching production deploy.
