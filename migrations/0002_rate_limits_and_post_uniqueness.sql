-- Prevent duplicate post associations and provide a simple D1-backed
-- creation throttle without adding another paid service.
CREATE UNIQUE INDEX IF NOT EXISTS idx_posts_channel_message
    ON posts(channel_id, message_id);

CREATE TABLE IF NOT EXISTS comment_rate_limits (
    author_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    FOREIGN KEY (author_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_comment_rate_author_time
    ON comment_rate_limits(author_id, created_at);
