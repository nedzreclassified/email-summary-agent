"""SQLite data layer for tracking processed emails."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def init_db(db_path: Path, schema_path: Path) -> None:
    """Create tables if they don't exist."""
    schema = schema_path.read_text()
    with sqlite3.connect(db_path) as conn:
        conn.executescript(schema)
        conn.commit()


def is_processed(db_path: Path, message_id: str) -> bool:
    """Return True if we've already handled this Message-ID."""
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM processed_emails WHERE message_id = ?",
            (message_id,),
        ).fetchone()
    return row is not None


def record_email(
    db_path: Path,
    *,
    message_id: str,
    from_address: str,
    from_name: str | None,
    subject: str | None,
    body_excerpt: str | None,
    summary: str | None,
    draft_reply: str | None,
    status: str,
    skip_reason: str | None = None,
    error_message: str | None = None,
    reply_sent: bool = False,
    reply_sent_at: str | None = None,
) -> None:
    """Insert a record of how the agent handled this email."""
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO processed_emails (
                message_id, from_address, from_name, subject, body_excerpt,
                summary, draft_reply, reply_sent, reply_sent_at, status,
                skip_reason, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                message_id,
                from_address,
                from_name,
                subject,
                body_excerpt,
                summary,
                draft_reply,
                1 if reply_sent else 0,
                reply_sent_at,
                status,
                skip_reason,
                error_message,
            ),
        )
        conn.commit()
