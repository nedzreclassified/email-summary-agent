"""Configuration loading and validation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


class ConfigError(Exception):
    """Raised when required configuration is missing or invalid."""


def _required(key: str) -> str:
    value = os.getenv(key, "").strip()
    if not value:
        raise ConfigError(f"Missing required environment variable: {key}")
    return value


def _csv(key: str) -> list[str]:
    raw = os.getenv(key, "").strip()
    if not raw:
        return []
    return [item.strip().lower() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class Config:
    # Email
    email_address: str
    email_password: str
    email_display_name: str
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    mailbox: str

    # Claude
    anthropic_api_key: str
    claude_model: str

    # Agent
    poll_interval_seconds: int
    dry_run: bool
    allowed_senders: list[str]
    blocked_patterns: list[str]
    max_reply_chars: int

    # Paths
    project_root: Path
    db_path: Path
    persona_path: Path


def load_config() -> Config:
    root = Path(__file__).parent.resolve()

    return Config(
        email_address=_required("EMAIL_ADDRESS"),
        email_password=_required("EMAIL_PASSWORD"),
        email_display_name=os.getenv("EMAIL_DISPLAY_NAME", "").strip()
        or _required("EMAIL_ADDRESS").split("@")[0],
        imap_host=os.getenv("IMAP_HOST", "imap.gmail.com"),
        imap_port=int(os.getenv("IMAP_PORT", "993")),
        smtp_host=os.getenv("SMTP_HOST", "smtp.gmail.com"),
        smtp_port=int(os.getenv("SMTP_PORT", "587")),
        mailbox=os.getenv("MAILBOX", "INBOX"),
        anthropic_api_key=_required("ANTHROPIC_API_KEY"),
        claude_model=os.getenv("CLAUDE_MODEL", "claude-haiku-4-5"),
        poll_interval_seconds=int(os.getenv("POLL_INTERVAL_SECONDS", "60")),
        dry_run=os.getenv("DRY_RUN", "true").lower() in ("1", "true", "yes"),
        allowed_senders=_csv("ALLOWED_SENDERS"),
        blocked_patterns=_csv("BLOCKED_PATTERNS")
        or ["noreply", "no-reply", "donotreply", "mailer-daemon"],
        max_reply_chars=int(os.getenv("MAX_REPLY_CHARS", "600")),
        project_root=root,
        db_path=root / "agent.db",
        persona_path=root / "persona.md",
    )
