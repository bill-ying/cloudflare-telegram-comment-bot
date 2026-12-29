# Cloudflare Telegram Comment Bot --- Implementation Specification

**Repository:** `cloudflare-telegram-comment-bot`\
**Purpose:** Build a pseudonymous, post-associated community commenting
system for a private Telegram channel.\
**Primary implementation language:** Python\
**Deployment:** Cloudflare Workers\
**Database:** Cloudflare D1\
**Subscriber interface:** Telegram Mini App\
**Administrator interface:** Telegram bot (no separate admin website in
the initial release)

------------------------------------------------------------------------

## 1. Implementation instructions

You are working in an existing GitHub repository named
`cloudflare-telegram-comment-bot`.

Your task is to inspect the existing repository first, understand its
current state, and then implement the application described in this
specification. Do not blindly replace existing files or discard working
code. Preserve useful existing conventions and explain any necessary
changes.

### Required working method

1.  Inspect the repository, existing README, configuration, source code,
    tests, workflows and Git history if available.
2.  Identify the supported Cloudflare Python Workers runtime and its
    current project conventions. Use current official Cloudflare
    documentation where needed.
3.  Write a short implementation plan before making substantial changes.
4.  Implement in small, testable stages.
5.  Add automated tests for security-sensitive and business-critical
    behavior.
6.  Run all available tests, formatting, linting and type/static checks.
    Fix failures rather than merely reporting them.
7.  Provide database migrations and setup/deployment instructions.
8.  Do not deploy to production, change Cloudflare resources, configure
    a live Telegram webhook, or perform destructive operations without
    the repository owner's explicit approval.
9.  Do not ask the owner to paste bot tokens, API tokens, webhook
    secrets or other credentials into chat, source files or commits.
10. At completion, summarize files changed, implementation decisions,
    tests run, remaining manual setup, and exact deployment steps.

If an implementation detail is not specified, choose the simplest secure
solution compatible with Cloudflare's free offerings. Document the
decision. Do not silently introduce paid services.

------------------------------------------------------------------------

## 2. Product requirements

### 2.1 Channel and discussion model

-   The owner has an existing **private Telegram broadcast channel**.
-   The channel remains the place where the owner publishes posts.
-   Each supported channel post has a **Comment** button that opens the
    Telegram Mini App at the discussion for that specific post.
-   Comments and replies are visible to eligible members of the private
    channel.
-   Subscribers can add top-level comments and reply to other comments.
-   Replies must be associated with the correct parent comment and
    channel post.
-   Discussion for one post must be separate from discussion for another
    post.
-   Subscribers must not need to join a Telegram discussion group.
-   Do not create or rely on a linked public discussion group.

### 2.2 Pseudonymous identity and privacy

The system must distinguish between the public display identity and the
private Telegram identity.

**Public display identity rules:**

1.  If a Telegram user has a username, display it as `@username`.
2.  If the user has no Telegram username, assign a stable pseudonym such
    as `Member 001`.
3.  Do not display the user's Telegram first name, last name, phone
    number, Telegram numeric user ID, profile photo, or other private
    account details to other subscribers.
4.  The public display name must be plain text and safely escaped. Do
    not interpret it as HTML or Markdown.
5.  Store a snapshot of the display name on each comment/reply so
    historical posts do not unexpectedly change when a Telegram username
    changes.
6.  If a user changes their username, use the current username on future
    submissions. Existing comments retain their original display-name
    snapshot unless the owner explicitly chooses a migration/update
    behavior.
7.  Users without a username must still be able to participate.
8.  Never expose internal user IDs or identity mappings in Mini App API
    responses, logs visible to subscribers, URLs, error messages, or
    client-side code.

**Administrator identity:**

-   The channel owner/admin must be able to comment and reply.
-   The owner's comments and replies are visible to subscribers.
-   Display the owner using a configurable public administrator display
    name, for example `Channel Admin` or a name chosen by the owner.
-   Do not automatically expose the owner's Telegram real name or phone
    number.
-   Mark administrator posts/replies clearly (for example, an `Admin`
    label) while displaying the configured public name.
-   The owner must be able to change this public display name through a
    documented configuration setting or bot admin command.

**Important privacy limitation to explain in the README:**

A Telegram username is not the same as a real name or phone number, but
a person may choose a username that contains their real name or other
identifying information. The application cannot guarantee that a
subscriber-chosen username is anonymous. The owner may optionally
configure a privacy mode that uses pseudonyms for everyone instead of
usernames. Do not promise absolute anonymity.

### 2.3 Membership access control

-   Only current members of the configured private channel may read or
    create comments.
-   Verify membership server-side using Telegram Bot API
    `getChatMember`.
-   The bot must be an administrator of the private channel for reliable
    membership checks.
-   Check membership when a Mini App session is established and again on
    sensitive operations where appropriate. Use a short, documented
    cache only if necessary to reduce API calls; do not allow a stale
    cache to grant long-term access to former members.
-   Define and handle statuses deliberately: `creator`, `administrator`,
    `member`, `restricted` (only if currently allowed to participate),
    `left`, and `kicked`.
-   Deny access to users who are not eligible members.
-   Never trust a channel ID, user ID, role, display name, or membership
    claim supplied by the browser without server-side validation.

### 2.4 Comments and replies

-   Support multiple top-level comments per post.
-   Support replies to comments.
-   Prefer a one-level reply model initially (top-level comments plus
    replies). Do not implement unlimited nested threads unless there is
    a compelling reason; document the chosen model.
-   Show comments in chronological order by default, oldest first or
    newest first consistently.
-   Show replies nested under their parent comment.
-   Paginate or load comments in batches so large discussions do not
    require downloading every record.
-   Display timestamps in a readable format, using a consistent timezone
    strategy.
-   Support text comments initially. Safely handle Unicode and emoji.
-   Set a reasonable maximum comment length and enforce it on both
    client and server.
-   Reject empty or whitespace-only comments.
-   Prevent duplicate submissions caused by double-clicks or retries
    (use a client-generated idempotency key or another safe approach).
-   Do not allow a user to edit or delete another user's comments.
-   Provide an owner/admin moderation capability to hide/delete
    inappropriate comments and restore them if practical.
-   Deleted/hidden comments should not break the reply tree. Use a
    tombstone such as "Comment removed by admin" where needed.
-   Add a way to disable comments for an individual post.
-   Consider locking a post's discussion without deleting its history.

### 2.5 Administrator capabilities through Telegram

The initial release must not require a separate web-based admin
dashboard.

The administrator should be able to use the bot in a private chat to:

-   Receive notifications about new top-level comments and replies.
-   See the channel post reference and public display name.
-   Open the relevant Mini App discussion or use bot commands to manage
    the discussion.
-   Reply to a comment or thread, with the reply appearing publicly
    under the configured administrator display name.
-   Hide/delete a comment and restore it if supported.
-   Lock/unlock comments for a post.
-   View pending/recent moderation items.
-   Configure the public administrator display name.
-   View basic statistics, such as comment counts, if practical.

The bot must verify the administrator's Telegram numeric user ID against
a server-side allowlist. Never authorize an admin based on username
alone.

If replying through the bot, make the workflow unambiguous: the admin
must select or reply to a specific comment notification, and the backend
must map that action to the correct post and parent comment. Never infer
the target from untrusted message text alone.

The owner may also use the Mini App as an administrator if that is the
simplest reliable way to provide full moderation, but it must still be
authenticated and authorized server-side. The Telegram bot remains the
administrator entry point.

### 2.6 Notifications

-   Notify the administrator privately when a new comment or reply is
    submitted.
-   Do not send private subscriber identity information to any group or
    channel.
-   Optionally notify a subscriber when someone replies to their
    comment, using a private bot message. This is subject to the
    subscriber having started the bot; explain this Telegram limitation
    in the README.
-   Notification failures must not cause a successfully stored comment
    to be lost.
-   Avoid sending duplicate notifications on webhook retries.

------------------------------------------------------------------------

## 3. User experience

### 3.1 Channel post

Each supported channel post should have an inline button such as:

`💬 Comments`

The button opens the Mini App at the discussion for that post. Use an
opaque, unguessable post reference in the launch URL/start parameter. Do
not put a sequential database ID or private information in the URL.

### 3.2 Mini App discussion screen

The Mini App should provide:

-   The post title or a short post reference.
-   A comment count.
-   A list of top-level comments.
-   Nested replies under each comment.
-   Public display identity (`@username` or assigned pseudonym).
-   A clear administrator badge and configured administrator display
    name.
-   A reply action on each comment.
-   A comment input and submit action.
-   Loading, empty, error, unauthorized, and comments-locked states.
-   Pagination or "load more".
-   Mobile-friendly layout suitable for Telegram's in-app browser.
-   Accessible controls and readable contrast.

Do not expose Telegram `initData`, bot tokens, internal database IDs, or
secret values to other users.

### 3.3 First-time subscriber experience

-   If the user has not started the bot, provide a clear instruction to
    start the bot if Telegram requires this for the chosen flow.
-   Validate the Telegram Mini App launch data on the backend before
    trusting the user identity.
-   If the user is not a current channel member, show a clear
    access-denied message.
-   Do not allow the browser to choose its own public identity.

------------------------------------------------------------------------

## 4. Technical architecture

Use the following architecture unless repository inspection or current
Cloudflare runtime constraints require a documented adjustment.

### Backend

-   Cloudflare Python Worker.
-   Telegram Bot API webhook handled by the Worker.
-   HTTPS API routes for the Mini App.
-   Use the currently supported Cloudflare Python Workers programming
    model and bindings.
-   Keep modules small and separated by responsibility (Telegram API,
    authentication, membership, comments, moderation, database).
-   Avoid a conventional long-running Python server or unsupported
    runtime assumptions.
-   Avoid native-extension dependencies unless verified to work in the
    Cloudflare Python Workers runtime.

### Database

-   Cloudflare D1 (SQLite).
-   Versioned SQL migrations committed to the repository.
-   Use parameterized SQL queries.
-   Add indexes for common queries, including comments by post, replies
    by parent, user comments, and timestamps.
-   Use transactions where multiple related database changes must
    succeed together.
-   Store timestamps consistently, preferably UTC.

### Mini App frontend

-   A lightweight HTML/CSS/JavaScript Telegram Mini App.
-   Keep the frontend in `frontend/` (Angular Mini App built to
    `frontend/dist/comments-mini-app/browser/`) and serve the built static
    assets from the same Worker (via Wrangler assets), or use another
    Cloudflare free-tier static hosting option only if needed.
-   Do not embed the Mini App HTML as an inline Python string in
    source code.
-   A frontend build step is optional. If one is used it must run on
    free tooling and must not introduce paid services; a build-free
    static asset setup is fully acceptable.
-   External CDN dependencies are discouraged for supply-chain and
    privacy reasons; the Telegram Web App SDK
    (`https://telegram.org/js/telegram-web-app.js`) is the only
    permitted external script.
-   Do not introduce a paid frontend hosting provider.
-   The frontend must not contain bot tokens, Cloudflare API tokens,
    webhook secrets, or D1 credentials.

### Suggested logical modules

Adapt to the existing repository rather than forcing these exact names:

-   `src/worker.py` --- Worker entry point, route table and request-context
    assembly (thin composition root); no business logic.
-   `src/telegram/` --- Telegram Bot API client class (Adapter) and webhook
    handling.
-   `src/auth/` --- Mini App `initData` validation and authorization.
-   `src/membership/` --- membership verification policy (Strategy) with TTL
    cache (Decorator).
-   `src/comments/` --- comment service, entity factories, moderation
    strategies and repository.
-   `src/admin/` --- administrator command objects and command registry
    (Command pattern).
-   `src/db/` --- the D1 adapter contract and its implementations.
-   `src/notifications/` --- domain events and subscribers (Observer); may
    live under `comments/` until separated.
-   `frontend/` --- Angular Mini App built to
    `frontend/dist/comments-mini-app/browser/` and served as static assets.
-   `migrations/` --- D1 SQL migrations.
-   `tests/` --- automated tests.
-   `.github/workflows/` --- CI and deployment workflows.

### Object-oriented design requirements (mandatory)

The implementation must follow object-oriented design. Module-level free
functions are acceptable only for pure, stateless helpers; stateful or
polymorphic behavior must live in classes with explicit dependencies.

**Dependency injection**

-   Handlers, services and clients receive their collaborators (database,
    Telegram client, configuration, execution context) through constructors
    or a single request-context object (Parameter Object pattern) --- never
    through module-level mutable globals.
-   Module-level mutable state such as a shared `fetch` handle, an in-memory
    cache or a lazily-created database connection is forbidden; use instance
    state instead.
-   Tests must construct real objects with fake adapters; no monkeypatching of
    module-level globals.

**Required GoF patterns**

Apply these patterns where indicated; any deviation must be documented with a
reason:

1.  **Adapter** --- Define one asynchronous D1 access contract (an adapter
    interface with `first`, `all`, `run`, `batch`). Provide two implementations:
    the Cloudflare D1 binding and the SQLite test double. All code goes
    through the adapter; ad-hoc awaitable-or-sync guards
    (`await-if-has-await`, `resolve`) are forbidden. Production code is
    async-only; only the test double may bridge to synchronous SQLite.
2.  **Command** --- Admin bot commands (`/attach`, `/lock`, `/reply`, ...)
    are command objects discovered through a registry map
    (`{"/lock": LockCommand, ...}`), not an if/elif dispatch chain. The same
    registry approach applies to Mini App API route handlers.
3.  **Strategy** --- Pluggable policies as strategy objects: public-identity
    and display-name selection (`username_or_pseudonym` vs `pseudonym_only` vs
    administrator), moderation actions (`hide`/`restore`), and membership
    eligibility (which `getChatMember` statuses may participate). Each policy
    has exactly one implementation module --- no duplicated eligibility sets
    or Telegram clients.
4.  **Factory** --- Entity creation (comment/user/post internal IDs, public
    references, pseudonyms, idempotency-key scoping) is centralized in
    factories so token generation and ID formats have a single source of truth.
5.  **Observer** --- Comment creation publishes a domain event (for example
    `CommentCreated`); admin notification is a subscriber executed
    fire-and-forget via `ctx.waitUntil`. Notification failures are logged and
    never roll back or lose the stored comment.
6.  **Decorator** --- Cross-cutting concerns such as the membership TTL cache
    and comment rate limiting are decorators around the underlying operation,
    not inline code inside business functions.
7.  **Template Method / simple asset serving** --- The Mini App is served
    from `frontend/` built static assets (see Mini App frontend above), not
    rendered from a Python string.

**Single source of truth**

-   Exactly one Telegram Bot API client class; no parallel private helper
    copies in the Worker.
-   Exactly one membership/eligibility policy; all routes and admin commands
    use it.
-   Exactly one database access layer; dead or duplicated data-access modules
    must be removed, not kept alongside.

------------------------------------------------------------------------

## 5. Security requirements

These requirements are mandatory.

### 5.1 Telegram Mini App authentication

-   Validate Telegram Mini App `initData` on the server using Telegram's
    documented HMAC-SHA-256 validation algorithm and bot token.
-   Follow Telegram's current official documentation exactly.
-   Validate `auth_date` and reject expired or excessively old launch
    data using a configurable, documented maximum age.
-   Use constant-time comparison for hash verification where supported.
-   Never trust `initDataUnsafe` as proof of identity. It may be used by
    the UI for display only; all authorization must be based on
    server-validated `initData`.
-   Do not log the raw `initData`, bot token, or authentication hash.

### 5.2 Webhook security

-   Configure Telegram webhook with a randomly generated `secret_token`.
-   Validate the `X-Telegram-Bot-Api-Secret-Token` request header on
    every webhook request.
-   Reject invalid webhook requests.
-   Make webhook processing idempotent using Telegram `update_id` or an
    equivalent mechanism.
-   Do not log secrets or sensitive message content unnecessarily.

### 5.3 Authorization and privacy

-   Keep the administrator Telegram numeric user ID in a server-side
    configuration/secret or protected environment binding.
-   Never authorize an administrator using a public username.
-   Verify membership and permissions on the server for every protected
    action.
-   Use opaque public post references.
-   Do not return private identity fields from public API endpoints.
-   Prevent insecure direct object reference (IDOR) vulnerabilities by
    checking post membership, comment ownership, and authorization on
    every operation.
-   Apply rate limits to comment creation and replies.
-   Validate and constrain input lengths.
-   Escape user-generated content before rendering. Do not render
    arbitrary HTML from comments.
-   Use safe DOM APIs rather than injecting untrusted HTML.
-   Add appropriate CORS and request-origin protections. Do not treat
    CORS as authentication.
-   Avoid collecting phone numbers or profile photos.
-   Do not include subscriber identities in public error messages or
    URLs.

### 5.4 Secrets

Use Cloudflare Worker Secrets for production secrets:

-   `TELEGRAM_BOT_TOKEN`
-   `TELEGRAM_WEBHOOK_SECRET`

Use GitHub Actions repository secrets only for deployment credentials:

-   `CLOUDFLARE_API_TOKEN`
-   `CLOUDFLARE_ACCOUNT_ID` (may be a GitHub variable rather than a
    secret if desired)

The Telegram bot token must not be stored in GitHub Actions unless there
is a specific, justified deployment need. It must never be committed to
the repository.

For local development, use a local secrets file supported by
Wrangler/Python Workers (for example `.dev.vars` if supported by the
selected project setup). Ensure all local secret files are ignored by
Git. Commit only a safe `.dev.vars.example` containing placeholders.

Use the Cloudflare Worker environment/bindings for non-secret settings
such as:

-   `TELEGRAM_CHANNEL_ID`
-   `ADMIN_TELEGRAM_USER_ID`
-   `ADMIN_DISPLAY_NAME`
-   `PUBLIC_IDENTITY_MODE` (`username_or_pseudonym` initially)
-   `MAX_COMMENT_LENGTH`
-   `INIT_DATA_MAX_AGE_SECONDS`

Do not assume that every value must be a secret; document the
appropriate storage for each.

------------------------------------------------------------------------

## 6. Data model

Design a normalized D1 schema. At minimum, support these logical
entities:

### Users

-   Internal primary key.
-   Telegram numeric user ID (private; unique).
-   Current Telegram username, nullable.
-   Stable assigned pseudonym for users without a username.
-   First-seen and last-seen timestamps.
-   Membership/status metadata only as needed.

### Posts

-   Internal primary key.
-   Opaque public reference, unique and unguessable.
-   Telegram channel ID and message ID (private/internal).
-   Optional title/short description.
-   Comment enabled/locked state.
-   Created timestamp.

### Comments

-   Internal primary key.
-   Post foreign key.
-   Author user foreign key.
-   Optional parent comment foreign key (for replies).
-   Text content.
-   Public display-name snapshot.
-   Created and updated timestamps.
-   Moderation/deletion status.
-   Idempotency key or equivalent duplicate-prevention field.

### Webhook updates

-   Telegram update ID (unique).
-   Processed timestamp.
-   Used for idempotent webhook processing.

### Configuration (optional)

-   Administrator display name and other settings if not held in Worker
    bindings.

Add suitable indexes and foreign keys. Decide and document
deletion/retention behavior. Do not store more personal information than
required.

------------------------------------------------------------------------

## 7. Channel post association

The implementation must support associating a discussion with a specific
channel post.

Inspect Telegram's current Bot API capabilities and choose a safe,
practical workflow.

Preferred behavior:

-   The bot is an administrator in the private channel with only the
    permissions needed to manage its own comment buttons and receive
    relevant channel updates.
-   The owner can publish posts manually.
-   Provide a documented admin workflow to attach or enable the Comment
    button on an existing post, using the configured channel ID and
    message ID.
-   If a reliable workflow for attaching buttons to manually published
    posts is not practical, implement a bot `/publish` command as an
    alternative and document the trade-off.
-   Store the channel message ID and an opaque public post reference in
    D1.
-   Do not assume the bot can edit channel messages unless it has the
    required channel permissions.
-   Ensure a post cannot accidentally be associated with another
    channel's message.

The Mini App must resolve the opaque post reference to a post on the
server. Never trust a client-supplied post ID without checking it
against the database and configured channel.

------------------------------------------------------------------------

## 8. Telegram bot commands

Implement a minimal, documented command set. Exact commands may be
adjusted to fit the final workflow.

Suggested commands:

-   `/start` --- Start the bot and explain how to access discussions.
-   `/help` --- Show help.
-   `/publish` --- Optional admin workflow to publish a post with a
    Comment button.
-   `/attach <message_id>` --- Admin workflow to attach a Comment button
    to an existing post in the configured channel, if supported.
-   `/comments` --- Show recent comments requiring attention.
-   `/reply` --- Begin a guided reply workflow, or use Telegram
    reply-to-notification handling.
-   `/lock <post_ref>` --- Lock a post's discussion.
-   `/unlock <post_ref>` --- Reopen a discussion.
-   `/setadminname <name>` --- Change the public administrator display
    name.
-   `/stats` --- Show basic usage statistics.

All admin commands must verify the sender's numeric Telegram user ID
against the configured admin allowlist. Non-admin users must not be able
to invoke administrative actions.

Do not implement commands that expose a list of subscribers or private
user details to ordinary users.

------------------------------------------------------------------------

## 9. Free-tier-only requirement

Use Cloudflare and GitHub services that can be operated on their free
plans for the initial implementation.

Preferred:

-   Cloudflare Workers Free.
-   Cloudflare D1 Free.
-   Cloudflare Workers KV only if genuinely needed and within Free
    limits.
-   GitHub Free repository and GitHub Actions allowance.
-   Telegram Bot API and Mini Apps.

Avoid requiring:

-   Workers Paid.
-   Paid databases.
-   Paid queues or third-party queue services.
-   Paid logging/analytics.
-   Paid external hosting.
-   Paid domain registration as a prerequisite (a suitable
    Workers-provided URL may be used if supported for the application
    and Telegram Mini App configuration).

Do not assume free plans have unlimited usage. Document current relevant
limits, what happens at limits, and how the owner can monitor usage.
Verify current pricing/limits from official sources before finalizing
documentation.

Do not add optional paid services as hard dependencies. If a feature
cannot be implemented reliably on free plans, explain the limitation and
offer a free alternative.

------------------------------------------------------------------------

## 10. CI/CD and GitHub Actions

Create a safe GitHub Actions workflow.

### Continuous integration

On pull requests and pushes:

-   Install the supported Python/Worker tooling.
-   Run unit tests.
-   Run formatting/lint checks if configured.
-   Validate SQL migrations and configuration where practical.
-   Run frontend checks if frontend tooling is introduced.
-   Do not require production secrets for ordinary tests.

### Deployment

-   Deploy only from the protected/default production branch (for
    example `main`) after CI succeeds.
-   Use a narrowly scoped Cloudflare API token stored as a GitHub
    Actions secret.
-   Use GitHub Actions secrets/variables for deployment credentials
    only.
-   Do not put the Telegram bot token in GitHub Actions.
-   Do not automatically apply destructive database migrations.
-   Separate deployment from production database migration if migration
    safety requires manual approval.
-   Use GitHub Actions environment protection/manual approval if
    available and useful.
-   Pin third-party GitHub Actions to stable versions or immutable
    commit SHAs where practical.
-   Avoid printing secrets in logs.
-   Document how to set up the Cloudflare API token with least
    privilege.

If the repository owner has not supplied deployment credentials, create
the workflow but do not attempt deployment.

------------------------------------------------------------------------

## 11. Testing requirements

At minimum, include tests for:

### Authentication and access

-   Valid Telegram `initData` accepted.
-   Invalid hash rejected.
-   Expired `auth_date` rejected.
-   Missing or malformed `initData` rejected.
-   Non-member cannot read comments.
-   Non-member cannot submit comments.
-   Admin privileges cannot be forged through client input.

### Privacy

-   Public comment API never returns Telegram numeric user IDs.
-   Public comment API never returns real first/last names or phone
    numbers.
-   Public comment API never returns profile photos.
-   Username is displayed when available.
-   Stable pseudonym is used when username is absent.
-   Administrator's configured public display name is displayed, not the
    private Telegram real name.
-   Username and comment text are safely escaped/rendered.
-   Private user-to-Telegram identity mapping is available only to
    authorized admin backend code.

### Comment behavior

-   Create top-level comment.
-   Reply to a comment.
-   Reject reply to a comment belonging to another post.
-   Reject comment on a locked post.
-   Reject empty and oversized comments.
-   Prevent duplicate submission.
-   Hide/delete and restore comment as supported.
-   Preserve reply-tree integrity when a comment is removed.
-   Ensure users cannot edit/delete other users' comments.

### Telegram integration

-   Webhook secret validation.
-   Webhook update idempotency.
-   Admin-only command enforcement.
-   Correct post association.
-   Notification retry/failure does not lose the stored comment.

Use mocked Telegram API responses for automated tests. Do not require a
live bot or production Cloudflare account to run the test suite.

### Design and testability

-   All collaborators are injected, so tests construct real objects with
    fake adapters --- no monkeypatching of module-level globals.
-   The SQLite test double implements the same D1 adapter contract as the
    Cloudflare D1 binding.
-   Each strategy, command and observer has at least one direct unit test.

------------------------------------------------------------------------

## 12. Documentation deliverables

Update or create:

-   `README.md` --- Overview, architecture, setup, usage, privacy model,
    deployment.
-   `AGENTS.md` --- Persistent project instructions, if not already
    present.
-   `.env.example` or `.dev.vars.example` --- Placeholders only, no real
    secrets.
-   `.gitignore` --- Exclude local secrets, generated files and caches.
-   `wrangler.toml` or the current supported Wrangler configuration ---
    Worker, D1 binding, environments and assets.
-   `migrations/` --- Versioned D1 SQL schema.
-   `.github/workflows/ci.yml` --- Automated tests and checks.
-   `.github/workflows/deploy.yml` --- Production deployment.
-   `docs/` --- Architecture, admin guide, setup and security notes as
    useful.

Document:

1.  Creating/configuring the Telegram bot with BotFather.
2.  Making the bot an administrator of the private channel with minimum
    necessary permissions.
3.  Finding the channel ID and administrator numeric user ID safely.
4.  Creating the Cloudflare D1 database.
5.  Configuring Worker bindings and secrets.
6.  Configuring the Telegram webhook.
7.  Configuring the Mini App URL with Telegram.
8.  Running locally.
9.  Running tests.
10. Deploying through GitHub Actions.
11. Applying database migrations safely.
12. Changing the public administrator display name.
13. How usernames and fallback pseudonyms work.
14. Privacy limitations and data deletion/retention.
15. Free-tier limits and monitoring.

------------------------------------------------------------------------

## 13. Acceptance criteria

The project is not complete until all of the following are true:

1.  An eligible private-channel subscriber can open a post's discussion
    from its Comment button.
2.  The subscriber can see comments and replies from other eligible
    subscribers.
3.  A subscriber can create a top-level comment.
4.  A subscriber can reply to another subscriber's comment.
5.  Public identities show `@username` where available, otherwise a
    stable pseudonym.
6.  The channel owner's comments and replies appear under the configured
    administrator display name and are visibly marked as administrator.
7.  Other subscribers cannot obtain another user's Telegram real name,
    phone number, Telegram numeric ID, or profile photo through the
    application.
8.  The owner can identify comment authors privately and reply publicly.
9.  The owner can moderate comments and lock/unlock discussions.
10. Non-members cannot access discussions or submit comments.
11. Telegram webhook and Mini App authentication are validated
    server-side.
12. Secrets are not committed to Git or exposed in browser code.
13. Automated tests cover the critical security and discussion behavior.
14. CI runs without production secrets.
15. Production deployment is configured through GitHub Actions without
    placing the Telegram bot token in GitHub.
16. The initial implementation does not require a paid Cloudflare
    service.
17. Stateful components are classes with injected dependencies; no
    module-level mutable globals.
18. Admin commands and API routes are dispatched through command/route
    registries, not if/elif chains.
19. There is exactly one Telegram client, one membership policy and
    one data-access layer; no dead or duplicated modules remain.
20. All D1 access goes through a single asynchronous adapter contract
    with no ad-hoc sync/await guards in business code.
21. The Mini App is served from `frontend/` built static assets rather than
    an inline Python string.

If an acceptance criterion cannot be met because of a Telegram or
Cloudflare platform limitation, document the exact limitation and
propose the safest practical alternative. Do not claim it is implemented
when it is not.

------------------------------------------------------------------------

## 14. Official references

Use current official documentation; verify details rather than relying
on assumptions:

-   Telegram Bot API: https://core.telegram.org/bots/api
-   Telegram Mini Apps: https://core.telegram.org/bots/webapps
-   Telegram Bot deep linking:
    https://core.telegram.org/bots/features#deep-linking
-   Cloudflare Python Workers:
    https://developers.cloudflare.com/workers/languages/python/
-   Cloudflare Worker secrets:
    https://developers.cloudflare.com/workers/configuration/secrets/
-   Cloudflare D1: https://developers.cloudflare.com/d1/
-   Cloudflare Wrangler:
    https://developers.cloudflare.com/workers/wrangler/
-   Cloudflare GitHub Actions:
    https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/

**End of specification.**
