-- UNIQUE constraints already create indexes for these columns.
DROP INDEX IF EXISTS idx_users_telegram_id;
DROP INDEX IF EXISTS idx_posts_ref;

-- No repository query looks up users by username.
DROP INDEX IF EXISTS idx_users_username;
