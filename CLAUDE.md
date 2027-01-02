# maildesk
Checks mailboxes twice a day and reports suspicious emails on WhatsApp. Once a week it makes a private reading issue from newsletters. Runs in Docker on a small server.

## Commands
- Install: `uv venv --python 3.13 && uv pip install -r requirements-dev.txt`
- Test: `uv run --no-project pytest -q`
- Style check: `uv run --no-project ruff check .`
- Server setup: see `docs/install.md`

## Structure
- `src/maildesk/`: the app; `worker.py` reads mail, `web.py` is the website
- `src/maildesk/drill.yaml`: made-up emails used to test the checks
- `issue.py` makes the weekly issue (`gather.py`, `grade.py`); `reading.py` shows it
- `tests/`: tests; `tests/week.py` is an invented week of newsletters

## Rules for this project
- Explain changes in plain English. Short take first, then bullets.
- Ask before you build, delete, push or publish anything.
- Never read or commit `.env` files, passwords or keys.
- Never invent facts or numbers. Ask if something is missing.
- Run the tests before saying something works.
- This repo is public. Use made-up people and `.example` addresses only, never real emails.
- Keep mail access read-only, and keep mail passwords and the AI key out of the website container.
