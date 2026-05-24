"""IMAP fetch + SMTP send wrapper."""

from __future__ import annotations

import email
import imaplib
import logging
import smtplib
from dataclasses import dataclass
from email.header import decode_header, make_header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, getaddresses, make_msgid, parseaddr

log = logging.getLogger("email_client")


class EmailError(Exception):
    """Base class for email client errors."""


class FetchError(EmailError):
    """Raised when IMAP fetch fails."""


class SendError(EmailError):
    """Raised when SMTP send fails."""


@dataclass
class IncomingEmail:
    uid: bytes
    message_id: str
    from_address: str
    from_name: str
    to_addresses: list[str]
    subject: str
    body: str
    references: str | None


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _extract_body(msg: email.message.Message) -> str:
    """Pull the plain-text body out of a message, falling back to HTML stripped."""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disposition = str(part.get("Content-Disposition", ""))
            if ctype == "text/plain" and "attachment" not in disposition:
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        # Fallback to HTML
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        return ""
    payload = msg.get_payload(decode=True)
    if payload is None:
        return ""
    return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")


def fetch_unread(
    *,
    host: str,
    port: int,
    username: str,
    password: str,
    mailbox: str = "INBOX",
) -> list[IncomingEmail]:
    """Return all unseen messages in the given mailbox. Does NOT mark them as read."""
    try:
        imap = imaplib.IMAP4_SSL(host, port)
        imap.login(username, password)
        imap.select(mailbox)
        status, data = imap.search(None, "UNSEEN")
        if status != "OK":
            raise FetchError(f"IMAP search failed: status={status}")

        uids = data[0].split()
        results: list[IncomingEmail] = []

        for uid in uids:
            status, fetched = imap.fetch(uid, "(BODY.PEEK[])")
            if status != "OK" or not fetched or fetched[0] is None:
                log.warning("Could not fetch UID %s", uid)
                continue
            raw = fetched[0][1]
            msg = email.message_from_bytes(raw)

            from_name, from_addr = parseaddr(_decode(msg.get("From")))
            to_addrs = [addr for _, addr in getaddresses([_decode(msg.get("To", ""))])]

            results.append(
                IncomingEmail(
                    uid=uid,
                    message_id=msg.get("Message-ID", "").strip(),
                    from_address=from_addr.lower(),
                    from_name=from_name,
                    to_addresses=to_addrs,
                    subject=_decode(msg.get("Subject", "")),
                    body=_extract_body(msg).strip(),
                    references=msg.get("References") or msg.get("Message-ID"),
                )
            )

        imap.logout()
        return results

    except imaplib.IMAP4.error as e:
        raise FetchError(f"IMAP error: {e}") from e


def mark_seen(
    *,
    host: str,
    port: int,
    username: str,
    password: str,
    mailbox: str,
    uid: bytes,
) -> None:
    """Mark a specific UID as seen."""
    try:
        imap = imaplib.IMAP4_SSL(host, port)
        imap.login(username, password)
        imap.select(mailbox)
        imap.store(uid, "+FLAGS", "\\Seen")
        imap.logout()
    except imaplib.IMAP4.error as e:
        log.warning("Could not mark UID %s as seen: %s", uid, e)


def send_reply(
    *,
    host: str,
    port: int,
    username: str,
    password: str,
    display_name: str,
    to_address: str,
    subject: str,
    body: str,
    in_reply_to: str,
    references: str | None,
) -> str:
    """Send a reply. Returns the Message-ID of the sent message."""
    msg = MIMEMultipart("alternative")
    msg["From"] = formataddr((display_name, username))
    msg["To"] = to_address
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    msg["Message-ID"] = make_msgid(domain=username.split("@")[1])
    msg["In-Reply-To"] = in_reply_to
    msg["References"] = references or in_reply_to

    msg.attach(MIMEText(body, "plain"))
    html = body.replace("\n", "<br>")
    msg.attach(MIMEText(f"<div style='font-family:Arial,sans-serif'>{html}</div>", "html"))

    try:
        server = smtplib.SMTP(host, port, timeout=30)
        server.starttls()
        server.login(username, password)
        server.sendmail(username, [to_address], msg.as_string())
        server.quit()
        return msg["Message-ID"]
    except (smtplib.SMTPException, OSError) as e:
        raise SendError(f"SMTP send failed: {e}") from e
