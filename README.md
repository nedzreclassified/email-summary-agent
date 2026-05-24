<p align="center">
  <img src="social-preview.png" alt="Email Summary Agent" width="100%" />
</p>

# Email Summary Agent

> **AI reads your inbox. Summarizes every email. Drafts replies in your voice. You stay in control.**

A small open-source Python agent that watches your email, summarizes
incoming messages with Claude, and drafts contextual replies in *your*
writing style. Auto-sends only to senders you've explicitly approved —
everything else gets saved as a draft for you to review.

Runs on your laptop. No servers, no cloud, no monthly subscription. Just
your email account, an Anthropic API key, and ~5 minutes of setup.

---

## ✨ What it does, in one screenshot

```
$ python agent.py --once

[INFO] Email Summary Agent starting
[INFO] Inbox: alex@example.com
[INFO] Dry-run: True
[INFO] ────────────────────────────────────────────────────
[INFO] SUMMARY [sarah@client.com]: Wants to push Thursday's
       call to Friday at the same time.
[INFO] DRAFT [sarah@client.com]: Friday works — same time?
       I'll send a new invite over.
[INFO] DRAFT SAVED (not sending): dry_run, sender_not_in_allowlist
[INFO] Processed 1 email(s) this cycle.
```

Every email you receive becomes one row in a local database:
**summary**, **draft reply**, **was it sent or saved**, **why**.

---

## 🧠 How it works

For every unread email in your inbox:

1. **Reads the email** (IMAP — works with Gmail, Outlook, iCloud, Fastmail, anything).
2. **Asks Claude to summarize it** in one sentence.
3. **Asks Claude to draft a reply** in your persona's voice.
4. **Saves both** to a local SQLite database.
5. **Optionally sends the reply** — only if the sender is in your allowlist AND dry-run is off AND Claude didn't flag it as sensitive.

By default it runs **dry-run + summary-only**. Nothing leaves your outbox until you opt in.

---

## 🔧 What you need

Five things. No servers. No subscriptions.

| | What | Where to get it |
|---|---|---|
| 1 | Email + app password | [Gmail app passwords](https://myaccount.google.com/apppasswords) / Outlook security settings |
| 2 | Anthropic API key | [console.anthropic.com](https://console.anthropic.com) — pay-as-you-go, ~$0.001/email with Haiku |
| 3 | Python 3.10+ | Probably already installed |
| 4 | A filled-in `persona.md` | Copy `persona.example.md` and describe how you write |
| 5 | A filled-in `.env` | Copy `.env.example` and paste your credentials |

---

## 🚀 5-minute setup

```bash
git clone https://github.com/nedzreclassified/email-summary-agent.git
cd email-summary-agent

pip install -r requirements.txt

# 1. Your credentials
cp .env.example .env
# → edit .env, paste in your email + API key

# 2. Your voice
cp persona.example.md persona.md
# → edit persona.md to describe yourself

# 3. Test in dry-run (default)
python agent.py --once
```

Then check `agent.log` and inspect `agent.db` — every email you got has a summary and a draft reply waiting for you, but nothing was sent.

After `--once` finishes, look at `agent.log` and inspect the SQLite
database (`agent.db`) to see the summaries and drafts. Nothing was sent.

---

## Going live

When you're happy with the drafts:

1. Add specific senders to `ALLOWED_SENDERS` in `.env`. Leave it empty
   to keep the agent in summary-only mode forever (this is the safe
   default — you can still read drafts in the database).
2. Set `DRY_RUN=false` in `.env`.
3. Run `python agent.py` (without `--once`) to keep it polling.

The agent only auto-replies to senders explicitly in the allowlist.
Anything outside the allowlist is summarized + drafted but never sent.

---

## Inspecting drafts and history

```bash
# All summaries and drafts
sqlite3 agent.db "SELECT processed_at, from_address, summary, status FROM processed_emails ORDER BY id DESC LIMIT 20;"

# Read a specific draft
sqlite3 agent.db "SELECT draft_reply FROM processed_emails WHERE id = 1;"
```

---

## Configuration reference

All settings live in `.env`. See `.env.example` for the full list with
comments. The important ones:

| Key | Default | What it does |
|---|---|---|
| `DRY_RUN` | `true` | When true, never send. Just summarize and draft. |
| `ALLOWED_SENDERS` | empty | Comma-separated list of senders the agent may auto-reply to. Empty = never auto-reply. |
| `BLOCKED_PATTERNS` | `noreply,no-reply,...` | Substrings — any sender containing one is skipped entirely. |
| `POLL_INTERVAL_SECONDS` | `60` | How often to check for new mail. |
| `CLAUDE_MODEL` | `claude-haiku-4-5` | Use `claude-sonnet-4-6` for higher-quality drafts at higher cost. |
| `MAX_REPLY_CHARS` | `600` | Hard cap on draft length. |

---

## How it stays safe

- **Dry-run by default.** First runs only summarize.
- **Allowlist for auto-send.** No allowlist = no auto-replies, ever.
- **Blocklist for known noise.** No-reply, mailer-daemon, and notification senders are skipped before Claude is even called.
- **Claude can refuse.** The system prompt tells Claude to flag sensitive emails (upset senders, commitments, ambiguous asks) for human review instead of auto-sending.
- **Idempotent.** Every email is recorded by Message-ID; the agent never processes the same email twice.
- **You stay in control of the inbox.** The agent only marks an email as read after it sends a reply. Drafted-but-unsent emails stay unread so you see them.

---

## Project layout

```
email-summary-agent/
├── agent.py               # main loop
├── email_client.py        # IMAP + SMTP wrapper
├── claude_client.py       # Claude API calls
├── config.py              # .env loading + validation
├── db.py                  # SQLite data layer
├── schema.sql             # SQLite schema
├── persona.example.md     # template — copy to persona.md
├── .env.example           # template — copy to .env
├── requirements.txt
└── README.md
```

---

## License

MIT. Use it however you like.
