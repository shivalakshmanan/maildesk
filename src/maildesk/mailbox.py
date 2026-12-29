"""Reads mail over IMAP. Read-only by construction: folders are opened with readonly=True and emails are fetched
with BODY.PEEK, so nothing is marked as read, moved or deleted."""
from __future__ import annotations

import email
import imaplib
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from email import policy
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

from .config import Account

log = logging.getLogger(__name__)
MAX_DROPS = 3
PAUSE = 5                                   # seconds, longer after each drop
DROPPED = (imaplib.IMAP4.abort, OSError)    # the server hung up


@contextmanager
def _session(account: Account):
    user, password = account.credentials()
    with imaplib.IMAP4_SSL(account.host, timeout=60) as imap:
        imap.login(user, password)
        yield imap


def _search(imap: imaplib.IMAP4_SSL, folder: str, days: int) -> list[bytes]:
    if imap.select(folder, readonly=True)[0] != "OK":
        raise RuntimeError("cannot open the folder")
    since = (datetime.now(UTC) - timedelta(days=days)).strftime("%d-%b-%Y")
    status, data = imap.uid("SEARCH", None, "SINCE", since)
    if status != "OK":
        raise RuntimeError("search failed")
    return (data[0] or b"").split()


def new_mail(account: Account, days: int, seen: Callable[[str], bool]) -> Iterator[tuple[str, bytes]]:
    """Yields (id, raw email) for inbox mail not seen before. Signs in again if the server hangs up."""
    handled: set[bytes] = set()
    drops = 0
    while True:
        try:
            with _session(account) as imap:
                uids = _search(imap, "INBOX", days)
                epoch = (imap.response("UIDVALIDITY")[1] or [b"0"])[0] or b"0"   # changes if the server renumbers
                for uid in uids:
                    mail_id = f"{account.name}:{epoch.decode()}:{uid.decode()}"
                    if uid in handled or seen(mail_id):
                        continue
                    status, parts = imap.uid("FETCH", uid, "(BODY.PEEK[])")
                    handled.add(uid)
                    drops = 0
                    if status == "OK" and parts and isinstance(parts[0], tuple):
                        yield mail_id, parts[0][1]
                return
        except DROPPED as e:
            drops += 1
            if drops > MAX_DROPS:
                raise
            log.warning("%s: connection dropped (%s), reconnecting", account.name, type(e).__name__)
            time.sleep(PAUSE * drops)


def _headers(imap: imaplib.IMAP4_SSL, uids: list[bytes], wanted: str) -> Iterator[tuple[bytes, email.message.Message]]:
    for i in range(0, len(uids), 200):
        _, parts = imap.uid("FETCH", b",".join(uids[i:i + 200]), wanted)
        for part in parts or []:
            if isinstance(part, tuple):
                yield part[0], email.message_from_bytes(part[1], policy=policy.default)


def _sent_folder(imap: imaplib.IMAP4_SSL) -> str | None:
    """Found by its special-use flag, so it works in any language."""
    for line in imap.list()[1] or []:
        text = line.decode(errors="replace") if isinstance(line, bytes) else ""
        if "\\Sent" in text:
            return text.rsplit(' "/" ', 1)[-1].strip() if ' "/" ' in text else text.split()[-1]
    return None


def _day(message: email.message.Message) -> date:
    try:
        return parsedate_to_datetime(str(message.get("Date"))).date()
    except (TypeError, ValueError):
        return datetime.now(UTC).date()


def history(account: Account, days: int = 90) -> tuple[dict[str, dict], dict[str, str]]:
    """Who wrote to you and whether you opened it, and whom you wrote to. Headers only, never the text."""
    senders: dict[str, dict] = {}
    contacts: dict[str, str] = {}
    with _session(account) as imap:
        for info, m in _headers(imap, _search(imap, "INBOX", days), "(FLAGS BODY.PEEK[HEADER.FIELDS (FROM DATE)])"):
            name, addr = parseaddr(str(m.get("From", "")))
            if not addr:
                continue
            s = senders.setdefault(addr.lower(), {"name": name, "first_seen": _day(m), "received": 0, "opened": 0})
            s["first_seen"] = min(s["first_seen"], _day(m))
            s["received"] += 1
            s["opened"] += b"\\Seen" in info
        if sent := _sent_folder(imap):
            for _, m in _headers(imap, _search(imap, sent, days), "(BODY.PEEK[HEADER.FIELDS (TO CC)])"):
                for name, addr in getaddresses([str(v) for h in ("To", "Cc") for v in m.get_all(h) or []]):
                    if addr:
                        contacts[addr.lower()] = name or contacts.get(addr.lower(), "")
        else:
            log.warning("%s: no Sent folder found, so nobody counts as a contact", account.name)
    return senders, contacts
