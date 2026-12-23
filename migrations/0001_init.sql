-- 0001_init.sql
-- Initial schema for cloudflare-telegram-comment-bot (Cloudflare D1 / SQLite).
--
-- Privacy notes:
-- - telegram_id is private and never returned by public API endpoints.
-- - Real names, phone numbers and profile photos are never stored.
-- - Public display identity (@username or a stable pseudonym) is snapshotted
--   on each comment so historical comments do not change when a username changes.

-- Users: internal representation of Telegram users who participate.
CREATE TABLE users (
    id TEXT PRIMARY KEY,
    telegram_id INTEGER NOT NULL UNIQUE,   -- private: never exposed publicly
    username TEXT,                          -- nullable Telegram username
    pseudonym TEXT,                         -- stable fallback when no username
    first_seen INTEGER NOT NULL,            -- unix seconds
    last_seen INTEGER NOT NULL              -- unix seconds
);

-- Posts: channel posts that have an associated comment discussion.
CREATE TABLE posts (
    id TEXT PRIMARY KEY,
    ref TEXT NOT NULL UNIQUE,               -- opaque public reference (unguessable)
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,            -- private: Telegram channel message id
    title TEXT,                             -- optional short post reference
    comment_enabled INTEGER NOT NULL DEFAULT 1,
    locked INTEGER NOT NULL DEFAULT 0,      -- discussion locked (history preserved)
    created_at INTEGER NOT NULL,            -- unix seconds
    updated_at INTEGER NOT NULL             -- unix seconds
);

-- Comments: top-level comments and one level of replies (parent_id).
CREATE TABLE comments (
    id TEXT PRIMARY KEY,                    -- internal id (never exposed publicly)
    public_ref TEXT NOT NULL UNIQUE,        -- opaque public comment reference
    post_id TEXT NOT NULL,
    author_id TEXT NOT NULL,
    parent_id TEXT,                         -- NULL for top-level comments
    text TEXT NOT NULL,
    display_name TEXT NOT NULL,             -- public snapshot of author identity
    is_admin INTEGER NOT NULL DEFAULT 0,
    status INTEGER NOT NULL DEFAULT 1,      -- 1 = visible, 0 = hidden/deleted
    idempotency_key TEXT UNIQUE,            -- client-generated duplicate prevention
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE,
    FOREIGN KEY (author_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (parent_id) REFERENCES comments(id) ON DELETE SET NULL
);

-- Webhook update idempotency (prevents processing the same Telegram update twice).
CREATE TABLE webhook_updates (
    update_id INTEGER PRIMARY KEY,
    processed_at INTEGER NOT NULL
);

-- Key/value configuration (e.g. admin display name when not bound via env vars).
CREATE TABLE config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Indexes for common access patterns (spec: comments by post, replies by parent,
-- user comments, timestamps).
CREATE INDEX idx_comments_post_created ON comments(post_id, created_at);
CREATE INDEX idx_comments_parent ON comments(parent_id);
CREATE INDEX idx_comments_author ON comments(author_id);
CREATE INDEX idx_comments_status ON comments(status);
CREATE INDEX idx_users_telegram_id ON users(telegram_id);
CREATE INDEX idx_users_username ON users(username);
CREATE INDEX idx_posts_ref ON posts(ref);
