# maildesk

Reads your mailboxes twice a day, tells you on WhatsApp which emails look malicious, and learns whom you trust.
It runs on your own small server. Code makes the easy decisions; an AI is asked only about the rest, under a fixed monthly cap.

```
*Mail check 06:52: 1 to be careful with, out of 24 new emails*

⛔ “Your parcel is held”
From DHL Express (info@parcel-hold[.]example)
Why: calls itself dhl but is not sent from a dhl address; asks for account details or money

Don't click, open or pay. Mark each one safe or block it: https://desk.example.com/check
```

## How it decides

1. **Code first.** Is the sender's identity proven? Does the name or address copy a known brand? Does a link show one site and
   open another? Is there a risky attachment? Clear cases are settled here, for free.
2. **The AI second, and rarely.** It sees an email when a rule found something odd, when a sender writes for the first time,
   or when someone you know writes about where to send money. It never sees full links, and it cannot act.
3. **You last.** *Safe* and *Block* on a private page teach it. Trust belongs to a proven sender, lapses after a year without
   mail, and never covers a forged identity, a risky file or changed bank details.

If the AI is down or the budget is spent, real doubts are shown to you as "not double-checked". If a mailbox cannot be read, the
message says so. There is a message even when nothing is wrong, because silence looks the same as a failure.

## How it is built

```
mailboxes ──read-only──> worker ──text──> webhook (n8n) ──> WhatsApp
                           │
                        SQLite
                           │
your phone ──passkey──> website
```

- **Two containers from one image.** The worker holds the mail passwords and the AI key and has no address on the internet.
  The website has an address and holds none of them.
- **Read-only mail access.** It never deletes, moves or marks anything as read.
- **Little is kept.** A safe email leaves only its number. One that was flagged or shown to the AI keeps sender, subject and reasons for a year, never its text.
- **Passkeys, no password.** One-time codes add a device; a strict content policy keeps strangers' text from running as code.

| File | Job |
| --- | --- |
| `threat.py` | the rules |
| `judge.py` | the one place an AI is used, and the budget |
| `mail.py`, `domains.py` | who really sent this |
| `check.py`, `worker.py` | the check itself, and the schedule |
| `message.py` | the text you receive, with links made untappable |
| `auth.py`, `web.py` | sign-in and the Safe/Block page |
| `drill.yaml` | invented attacks and ordinary emails that score all of it |

## Does it work?

`python -m maildesk drill` sends the invented emails in `drill.yaml` through the real rules and the real AI and prints the score.
`python -m maildesk rehearse` runs your own last four weeks and sends nothing, so you see false alarms before they reach you.

The first version tried to manage with word lists alone and passed every case its author had thought of. On 20 new attacks written
afterwards it missed 18. That is why every stranger now gets one look from the AI.

**What it does not do:** it does not open attachments, does not follow links, and does not replace your mail provider's own filter.
It can miss an attack. Treat a quiet message as "nothing obvious", not as a guarantee.

## Run it

```
uv venv --python 3.13       # get uv first: https://docs.astral.sh/uv/
uv pip install -r requirements-dev.txt
uv run --no-project pytest
```

To put it on a server, see [docs/install.md](docs/install.md).

## Credits

Written with Claude (Anthropic) as the coding assistant. MIT licence.
