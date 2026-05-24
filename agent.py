"""Email Summary Agent — main orchestrator.

Polls an inbox for unread mail, summarizes each message with Claude, drafts a
reply in the configured persona's voice, and (if allowed) auto-sends it.

Usage:
    python agent.py            # run continuously
    python agent.py --once     # process one batch and exit
    python agent.py --dry-run  # force dry-run regardless of .env
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timezone

from anthropic import Anthropic

from claude_client import ClaudeError, analyze_email
from config import Config, ConfigError, load_config
from db import init_db, is_processed, record_email
from email_client import EmailError, FetchError, IncomingEmail, fetch_unread, mark_seen, send_reply

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler("agent.log")],
)
log = logging.getLogger("agent")


def _load_persona(cfg: Config) -> str:
    if not cfg.persona_path.exists():
        raise ConfigError(
            f"Persona file missing: {cfg.persona_path}. "
            "Copy persona.example.md to persona.md and edit it."
        )
    persona = cfg.persona_path.read_text().strip()
    if not persona:
        raise ConfigError(f"Persona file is empty: {cfg.persona_path}")
    return persona


def _is_blocked(address: str, patterns: list[str]) -> bool:
    addr = address.lower()
    return any(p in addr for p in patterns)


def _is_allowed(address: str, allowlist: list[str]) -> bool:
    """If allowlist is non-empty, the sender must be in it. Otherwise nothing is allowed."""
    if not allowlist:
        return False
    return address.lower() in allowlist


def process_email(
    incoming: IncomingEmail,
    *,
    cfg: Config,
    persona: str,
    claude: Anthropic,
    dry_run: bool,
) -> None:
    """Handle a single incoming email: summarize, draft, optionally send."""
    body_excerpt = (incoming.body[:500] + "...") if len(incoming.body) > 500 else incoming.body

    # 1. Blocklist check
    if _is_blocked(incoming.from_address, cfg.blocked_patterns):
        log.info("SKIP (blocked sender): %s | %s", incoming.from_address, incoming.subject)
        record_email(
            cfg.db_path,
            message_id=incoming.message_id,
            from_address=incoming.from_address,
            from_name=incoming.from_name,
            subject=incoming.subject,
            body_excerpt=body_excerpt,
            summary=None,
            draft_reply=None,
            status="skipped",
            skip_reason="blocked_pattern",
        )
        return

    # 2. Analyze with Claude
    try:
        analysis = analyze_email(
            client=claude,
            model=cfg.claude_model,
            persona=persona,
            subject=incoming.subject,
            from_name=incoming.from_name or incoming.from_address,
            body=incoming.body or "(empty body)",
            max_reply_chars=cfg.max_reply_chars,
        )
    except ClaudeError as e:
        log.error("Claude failed for %s: %s", incoming.message_id, e)
        record_email(
            cfg.db_path,
            message_id=incoming.message_id,
            from_address=incoming.from_address,
            from_name=incoming.from_name,
            subject=incoming.subject,
            body_excerpt=body_excerpt,
            summary=None,
            draft_reply=None,
            status="error",
            error_message=str(e),
        )
        return

    log.info("SUMMARY [%s]: %s", incoming.from_address, analysis.summary)
    log.info("DRAFT [%s]: %s", incoming.from_address, analysis.reply_text[:120])

    # 3. Decide whether to send
    should_send = (
        not dry_run
        and analysis.should_reply
        and not analysis.flag_for_human
        and _is_allowed(incoming.from_address, cfg.allowed_senders)
    )

    if not should_send:
        reasons = []
        if dry_run:
            reasons.append("dry_run")
        if not analysis.should_reply:
            reasons.append("claude_should_reply=false")
        if analysis.flag_for_human:
            reasons.append(f"flagged:{analysis.flag_reason}")
        if not _is_allowed(incoming.from_address, cfg.allowed_senders):
            reasons.append("sender_not_in_allowlist")
        log.info("DRAFT SAVED (not sending): %s", ", ".join(reasons))
        record_email(
            cfg.db_path,
            message_id=incoming.message_id,
            from_address=incoming.from_address,
            from_name=incoming.from_name,
            subject=incoming.subject,
            body_excerpt=body_excerpt,
            summary=analysis.summary,
            draft_reply=analysis.reply_text,
            status="summarized",
            skip_reason=", ".join(reasons) or None,
        )
        return

    # 4. Send the reply
    try:
        sent_id = send_reply(
            host=cfg.smtp_host,
            port=cfg.smtp_port,
            username=cfg.email_address,
            password=cfg.email_password,
            display_name=cfg.email_display_name,
            to_address=incoming.from_address,
            subject=incoming.subject,
            body=analysis.reply_text,
            in_reply_to=incoming.message_id,
            references=incoming.references,
        )
        log.info("REPLY SENT: %s -> %s | %s", sent_id, incoming.from_address, incoming.subject)
        record_email(
            cfg.db_path,
            message_id=incoming.message_id,
            from_address=incoming.from_address,
            from_name=incoming.from_name,
            subject=incoming.subject,
            body_excerpt=body_excerpt,
            summary=analysis.summary,
            draft_reply=analysis.reply_text,
            status="replied",
            reply_sent=True,
            reply_sent_at=datetime.now(timezone.utc).isoformat(),
        )
        # Mark the original as seen now that we've replied
        mark_seen(
            host=cfg.imap_host,
            port=cfg.imap_port,
            username=cfg.email_address,
            password=cfg.email_password,
            mailbox=cfg.mailbox,
            uid=incoming.uid,
        )
    except EmailError as e:
        log.error("Send failed for %s: %s", incoming.from_address, e)
        record_email(
            cfg.db_path,
            message_id=incoming.message_id,
            from_address=incoming.from_address,
            from_name=incoming.from_name,
            subject=incoming.subject,
            body_excerpt=body_excerpt,
            summary=analysis.summary,
            draft_reply=analysis.reply_text,
            status="error",
            error_message=str(e),
        )


def run_once(cfg: Config, persona: str, claude: Anthropic, dry_run: bool) -> int:
    """Process all unread mail once. Returns the count handled."""
    try:
        unread = fetch_unread(
            host=cfg.imap_host,
            port=cfg.imap_port,
            username=cfg.email_address,
            password=cfg.email_password,
            mailbox=cfg.mailbox,
        )
    except FetchError as e:
        log.error("Could not fetch mail: %s", e)
        return 0

    if not unread:
        return 0

    handled = 0
    for incoming in unread:
        if not incoming.message_id:
            log.warning("Skipping message with no Message-ID from %s", incoming.from_address)
            continue
        if is_processed(cfg.db_path, incoming.message_id):
            log.debug("Already processed: %s", incoming.message_id)
            continue
        process_email(incoming, cfg=cfg, persona=persona, claude=claude, dry_run=dry_run)
        handled += 1

    return handled


def main() -> int:
    parser = argparse.ArgumentParser(description="Email summary + auto-reply agent")
    parser.add_argument("--once", action="store_true", help="Process one batch and exit")
    parser.add_argument("--dry-run", action="store_true", help="Force dry-run (do not send)")
    args = parser.parse_args()

    try:
        cfg = load_config()
    except ConfigError as e:
        log.error("Config error: %s", e)
        return 2

    dry_run = args.dry_run or cfg.dry_run

    try:
        persona = _load_persona(cfg)
    except ConfigError as e:
        log.error(str(e))
        return 2

    init_db(cfg.db_path, cfg.project_root / "schema.sql")
    claude = Anthropic(api_key=cfg.anthropic_api_key)

    log.info("=" * 60)
    log.info("Email Summary Agent starting")
    log.info("Inbox: %s", cfg.email_address)
    log.info("Model: %s", cfg.claude_model)
    log.info("Dry-run: %s", dry_run)
    log.info("Allowlist: %s", cfg.allowed_senders or "(empty — summary only)")
    log.info("Poll interval: %ds", cfg.poll_interval_seconds)
    log.info("=" * 60)

    if args.once:
        count = run_once(cfg, persona, claude, dry_run)
        log.info("Processed %d email(s). Exiting.", count)
        return 0

    while True:
        try:
            count = run_once(cfg, persona, claude, dry_run)
            if count:
                log.info("Processed %d email(s) this cycle.", count)
        except KeyboardInterrupt:
            log.info("Interrupted by user. Goodbye.")
            return 0
        except Exception as e:
            log.exception("Unexpected error in main loop: %s", e)
        time.sleep(cfg.poll_interval_seconds)


if __name__ == "__main__":
    sys.exit(main())
