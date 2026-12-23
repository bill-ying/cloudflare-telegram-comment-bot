# Architecture and data flow

## Request flow

1. Telegram opens `/app` through the bot’s Mini App deep link. The link contains only a random public post reference.
2. The page sends Telegram `initData` in `Authorization: tma …` on each API request. The Worker validates its HMAC and freshness with `TELEGRAM_BOT_TOKEN`.
3. The Worker checks current channel membership with Telegram `getChatMember`, resolves the public post reference against the configured channel, and queries D1.
4. For creation, the Worker validates plain text, parent scope and discussion state, updates the minimal user record, enforces a per-user D1 throttle and inserts with a scoped idempotency key.
5. The comment response contains only a random public reference, display snapshot, text, timestamp, admin flag and parent public reference. Internal D1 and Telegram IDs stay server-side.
6. A newly stored comment triggers a best-effort private admin notification. Notification errors are caught after the database write.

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
