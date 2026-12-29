"""The WhatsApp text. Short, and safe to tap: nothing a stranger wrote can become a link or formatting in it."""
from __future__ import annotations

import json
import re
from collections.abc import Sequence

MAX_SHOWN = 5


def tame(text: str, limit: int = 80) -> str:
    """WhatsApp turns "evil.com" into a link by itself, so its dots become [.] and formatting marks go."""
    text = re.sub(r"[*_~`\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "", " ".join(text.split()))
    text = re.sub(r"(?<=\w)\.(?=\w)", "[.]", text).replace("://", "[:]//")
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _item(row) -> str:
    mark = "⛔" if row["result"] == "bad" else "⚠️"
    name = f"{tame(row['from_name'], 40)} " if row["from_name"] else ""
    reasons = "; ".join(tame(r, 140) for r in json.loads(row["reasons"])[:3])
    return f"{mark} “{tame(row['subject'] or '(no subject)')}”\nFrom {name}({tame(row['from_addr'], 60)})\nWhy: {reasons}"


def _failed(accounts: Sequence[str]) -> str:
    return f"❗ Could not read {' and '.join(accounts)}. Mail there is NOT checked; I will try again next time."


def full(clock: str, checked: int, rows: Sequence, cleared: int, blocked: int, failed: Sequence[str], site: str,
         notes: Sequence[str] = ()) -> str:
    """The morning and evening message. Always sent, because silence would look the same as a failure."""
    count = f"{checked} new email{'' if checked == 1 else 's'}"
    if rows:
        parts = [f"*Mail check {clock}: {len(rows)} to be careful with, out of {count}*", *map(_item, rows[:MAX_SHOWN])]
        if len(rows) > MAX_SHOWN:
            parts.append(f"…and {len(rows) - MAX_SHOWN} more on the site.")
        parts.append(f"Don't click, open or pay. Mark each one safe or block it: {site}/check")
    elif failed and not checked:
        parts = [f"*Mail check {clock}*"]
    else:
        parts = [f"✅ Mail check {clock}: nothing suspicious in {count}."]
    if failed:
        parts.append(_failed(failed))
    extras = [f"{cleared} odd-looking but cleared by the AI, listed on the site" if cleared else "",
              f"{blocked} from senders you blocked" if blocked else "", *notes]
    if extras := [e for e in extras if e]:
        parts.append("Also: " + "; ".join(extras) + ".")
    return "\n\n".join(parts)


def urgent(rows: Sequence, site: str) -> str:
    return "\n\n".join(["*Careful with this email that just arrived*" if len(rows) == 1 else
                        f"*Careful with these {len(rows)} emails that just arrived*", *map(_item, rows[:MAX_SHOWN]),
                        f"Don't click, open or pay. {site}/check"])
