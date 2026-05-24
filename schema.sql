-- Email Summary Agent — SQLite schema

CREATE TABLE IF NOT EXISTS processed_emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT UNIQUE NOT NULL,
    from_address TEXT NOT NULL,
    from_name TEXT,
    subject TEXT,
    body_excerpt TEXT,
    summary TEXT,
    draft_reply TEXT,
    reply_sent INTEGER NOT NULL DEFAULT 0,
    reply_sent_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('summarized', 'replied', 'skipped', 'error')),
    skip_reason TEXT,
    error_message TEXT,
    processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_processed_emails_status ON processed_emails(status);
CREATE INDEX IF NOT EXISTS idx_processed_emails_from ON processed_emails(from_address);
