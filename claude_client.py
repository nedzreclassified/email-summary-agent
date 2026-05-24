"""Claude API wrapper for summarization and reply drafting."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

from anthropic import Anthropic, APIError, APIStatusError

log = logging.getLogger("claude_client")


class ClaudeError(Exception):
    """Raised when Claude API call fails after retries."""


@dataclass
class EmailAnalysis:
    summary: str
    intent: str  # e.g. "question", "meeting_request", "complaint", "informational"
    should_reply: bool
    reply_text: str
    flag_for_human: bool
    flag_reason: str | None


SYSTEM_PROMPT = """You are an email assistant. You read incoming emails and produce two things:
1. A one-sentence summary of what the sender wants or is saying.
2. A draft reply written in the persona's voice.

You write replies the persona would actually send: their tone, their length, their style.
You never invent facts, commitments, or details that aren't in the source email or persona.
If the email is sensitive (upset sender, legal/financial commitment, ambiguous), you flag it
for human review rather than auto-sending.

You always respond with a single JSON object — no preamble, no markdown fences."""


def _build_user_message(persona: str, subject: str, from_name: str, body: str, max_reply_chars: int) -> str:
    return f"""<persona>
{persona}
</persona>

<incoming_email>
From: {from_name}
Subject: {subject}

{body}
</incoming_email>

Respond with a JSON object with these exact keys:
- "summary": one sentence, what the sender wants
- "intent": one of "question", "meeting_request", "informational", "complaint", "sales_pitch", "other"
- "should_reply": boolean — false for newsletters, no-reply senders, or notifications
- "reply_text": the draft reply in the persona's voice, max {max_reply_chars} characters, no salutation header (no "Hi X,") — start with the actual response
- "flag_for_human": boolean — true if sensitive, ambiguous, or makes a commitment
- "flag_reason": string explanation if flagged, otherwise null

Output the JSON object only."""


def analyze_email(
    *,
    client: Anthropic,
    model: str,
    persona: str,
    subject: str,
    from_name: str,
    body: str,
    max_reply_chars: int,
    max_retries: int = 3,
) -> EmailAnalysis:
    """Summarize the email and draft a reply. Retries with backoff on transient errors."""
    user_msg = _build_user_message(persona, subject, from_name, body, max_reply_chars)

    last_error: Exception | None = None
    for attempt in range(max_retries):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=1024,
                system=[
                    {
                        "type": "text",
                        "text": SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": user_msg}],
            )
            text = response.content[0].text.strip()
            data = _parse_json(text)
            return EmailAnalysis(
                summary=data.get("summary", "").strip(),
                intent=data.get("intent", "other"),
                should_reply=bool(data.get("should_reply", False)),
                reply_text=data.get("reply_text", "").strip(),
                flag_for_human=bool(data.get("flag_for_human", False)),
                flag_reason=data.get("flag_reason"),
            )
        except APIStatusError as e:
            last_error = e
            if e.status_code in (429, 500, 502, 503, 504):
                wait = (2**attempt) + 0.5
                log.warning("Claude API %d, retrying in %.1fs (attempt %d/%d)", e.status_code, wait, attempt + 1, max_retries)
                time.sleep(wait)
                continue
            raise ClaudeError(f"Claude API error: {e}") from e
        except APIError as e:
            last_error = e
            wait = (2**attempt) + 0.5
            log.warning("Claude API error, retrying in %.1fs: %s", wait, e)
            time.sleep(wait)

    raise ClaudeError(f"Claude API failed after {max_retries} attempts: {last_error}")


def _parse_json(text: str) -> dict:
    """Parse JSON from Claude, tolerating trailing commentary or code fences."""
    text = text.strip()
    if text.startswith("```"):
        # Strip a markdown fence
        lines = text.split("\n")
        text = "\n".join(line for line in lines if not line.startswith("```"))

    # Find the JSON object boundaries
    start = text.find("{")
    if start == -1:
        raise ClaudeError(f"No JSON object in Claude response: {text[:200]}")

    depth = 0
    end = -1
    for i, ch in enumerate(text[start:], start=start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break

    if end == -1:
        raise ClaudeError(f"Unterminated JSON in Claude response: {text[:200]}")

    try:
        return json.loads(text[start:end])
    except json.JSONDecodeError as e:
        raise ClaudeError(f"Invalid JSON from Claude: {e} | text={text[start:end][:200]}") from e
