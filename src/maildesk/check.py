"""One check: read new mail, sort it, ask the AI about the unclear ones, tell the owner."""
from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import httpx

from . import mailbox, message, threat
from .config import Settings
from .judge import Judge, Unavailable
from .mail import read
from .store import Store, now, stamp

log = logging.getLogger(__name__)
UNJUDGED = "not asked"


@dataclass
class Desk:
    """Everything a check touches in the outside world, so a test can replace any of it."""
    settings: Settings
    store: Store
    judge: Judge
    send: Callable[[str, str], bool]
    new_mail: Callable = mailbox.new_mail
    history: Callable = mailbox.history
    registered: Callable[[str], date | None] = lambda domain: None

    def context(self) -> threat.Context:
        s = self.store
        return threat.Context(brands=self.settings.protected_brands, first_seen=s.first_seen, replied_to=s.replied_to,
                              met=s.met, contact_named=s.contact_named, decision=s.decision, registered=self.registered)


def live_desk(settings: Settings, store: Store) -> Desk:
    return Desk(settings, store, Judge(settings.ai, store.spent, store.record_cost), notify,
                registered=lambda domain: registration_date(store, domain))


# ---------- the outside world ----------

def notify(kind: str, text: str) -> bool:
    """Hands the text to the messenger (an n8n webhook). True only if it says the message went out."""
    try:
        reply = httpx.post(os.environ["NOTIFY_URL"], json={"kind": kind, "text": text}, timeout=60)
        return reply.is_success and reply.json().get("sent") is True
    except (KeyError, httpx.HTTPError, ValueError, AttributeError) as e:
        log.error("message not sent: %s", type(e).__name__)      # never the URL: it is a secret
        return False


def registration_date(store: Store, domain: str) -> date | None:
    """When a domain was first registered, from the public registry (RDAP). Unknown is common and proves nothing."""
    row = store.one("SELECT * FROM domains WHERE domain=?", domain)
    if row and (row["registered"] or row["looked_up"] > stamp(now() - timedelta(days=30))):
        return date.fromisoformat(row["registered"]) if row["registered"] else None
    found = None
    try:
        reply = httpx.get(f"https://rdap.org/domain/{domain}", timeout=8, follow_redirects=True)
        events = reply.json().get("events", []) if reply.is_success else []
        dates = [str(e.get("eventDate"))[:10] for e in events if e.get("eventAction") == "registration"]
        found = date.fromisoformat(dates[0]) if dates else None
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        log.info("no registration date for a domain: %s", type(e).__name__)
        return None                                              # a network fault is not cached
    store.run("INSERT OR REPLACE INTO domains VALUES(?,?,?)", domain, found.isoformat() if found else None, stamp())
    return found


# ---------- the check ----------

def learn(desk: Desk) -> None:
    """Refreshes who writes to you and whom you write to. Without it, more senders count as new; nothing is missed."""
    senders: dict[str, dict] = {}
    contacts: dict[str, str] = {}
    for account in desk.settings.accounts:
        try:
            theirs, yours = desk.history(account)
        except Exception as e:  # noqa: BLE001 - a broken mailbox is reported by the check itself
            log.warning("%s: history not read: %s", account.name, type(e).__name__)
            continue
        for addr, s in theirs.items():
            old = senders.setdefault(addr, s)
            if old is not s:
                old["first_seen"] = min(old["first_seen"], s["first_seen"])
                old["received"] += s["received"]
                old["opened"] += s["opened"]
        contacts |= yours
    desk.store.remember(senders, contacts)


def _days_back(store: Store) -> int:
    """Two days normally; further back after an outage."""
    row = store.one("SELECT max(finished_at) FROM runs WHERE failed='' AND kind IN ('full','hourly')")
    if not row[0]:
        return 2
    return min(max((now() - datetime.fromisoformat(row[0])).days + 2, 2), 14)


def _settle(desk: Desk, mail, found: threat.Assessment) -> tuple[str, list[str], str | None]:
    """An unclear email goes to the AI. If the AI cannot answer, you see the email: doubt is never hidden."""
    try:
        verdict = desk.judge.ask(mail, found.reasons, found.stranger)
    except Unavailable as e:
        if found.stranger:                                       # new is not suspicious, so only the count is shown
            return "safe", found.reasons, f"{UNJUDGED}: {e}"
        return "suspicious", [*found.reasons, f"not double-checked: {e}"], None
    ai = f"{verdict.verdict}: {verdict.reason}"
    if verdict.verdict == "safe":
        return ("suspicious" if found.always_show else "safe"), found.reasons, ai
    return ("bad" if verdict.verdict == "malicious" else "suspicious"), [verdict.reason, *found.reasons], ai


def sort_new_mail(desk: Desk, use_ai: bool, days: int | None = None) -> list[str]:
    """Checks everything new. Returns the mailboxes that could not be read."""
    failed, context, days = [], desk.context(), days or _days_back(desk.store)
    for account in desk.settings.accounts:
        try:
            for mail_id, raw in desk.new_mail(account, days, desk.store.seen):
                try:
                    mail = read(raw, mail_id)
                    found = threat.assess(mail, context)
                except Exception as e:  # noqa: BLE001 - an email built to break the reader must not hide the others
                    log.error("an email could not be read: %s", type(e).__name__)
                    desk.store.run("INSERT OR IGNORE INTO mail(id,checked_at,result,received_at,from_name,from_addr,who,"
                                   "verified,subject,reasons) VALUES(?,?,'suspicious',?,'','unknown','',0,?,?)", mail_id,
                                   stamp(), stamp(), "(unreadable email)", '["could not be read, which is unusual"]')
                    continue
                if found.result != "unclear":
                    desk.store.save(mail, found.result, found.reasons)
                elif use_ai:
                    desk.store.save(mail, *_settle(desk, mail, found))
                # Without the AI an unclear email stays unseen, so the next full check picks it up.
        except Exception as e:  # noqa: BLE001 - one broken mailbox must not hide the other
            log.error("%s failed: %s", account.name, type(e).__name__)
            failed.append(account.name)
    return failed


def full_check(desk: Desk, slot: str, final: bool = True) -> bool:
    """The morning and evening check. Returns False if something failed and there is still time to try again."""
    failed = sort_new_mail(desk, use_ai=True)
    if failed and not final:
        return False
    store = desk.store
    last = store.one("SELECT max(finished_at) FROM runs WHERE kind='full' AND told=1")[0] or ""
    count = {r[0]: r[1] for r in store.all("SELECT result,count(*) FROM mail WHERE checked_at>? GROUP BY result", last)}
    cleared = store.one("SELECT count(*) FROM mail WHERE checked_at>? AND result='safe' AND ai LIKE 'safe:%' "
                        "AND reasons NOT LIKE '[\"first email%'", last)[0]
    unjudged = store.one("SELECT count(*) FROM mail WHERE checked_at>? AND ai LIKE ?", last, UNJUDGED + "%")[0]
    early = store.one("SELECT count(*) FROM mail WHERE told_at>? AND result='bad'", last)[0]
    notes = [f"{early} I already warned you about"] if early else []
    if unjudged:
        notes.append(f"{unjudged} from first-time senders that the AI could not double-check")
    if store.spent() >= 0.9 * desk.settings.ai.monthly_cap_usd:
        notes.append("the AI budget for this month is nearly used, so doubtful emails may come to you unjudged")
    rows = store.untold()
    clock = now().astimezone(desk.settings.tz).strftime("%H:%M")
    told = desk.send("full", message.full(clock, sum(count.values()), rows, cleared, count.get("blocked", 0), failed,
                                          desk.settings.site_url, notes))
    if told:
        store.tell(r["id"] for r in rows)
    elif not final:
        return False
    store.run("INSERT OR REPLACE INTO runs VALUES(?,'full',?,?,?)", slot, stamp(), ",".join(failed), told)
    return True


def hourly_check(desk: Desk, slot: str) -> None:
    """Code only, no AI cost. Speaks up only about clear cases; the rest waits for the next full check."""
    failed = sort_new_mail(desk, use_ai=False)
    rows = [r for r in desk.store.untold() if r["result"] == "bad"]
    if rows and desk.send("urgent", message.urgent(rows, desk.settings.site_url)):
        desk.store.tell(r["id"] for r in rows)
    desk.store.run("INSERT OR REPLACE INTO runs VALUES(?,'hourly',?,?,?)", slot, stamp(), ",".join(failed), bool(rows))


def rehearse(desk: Desk, days: int = 28) -> str:
    """Runs past mail through the rules and the AI as if it had just arrived, and sends nothing. The flagged emails
    appear on the site, so false alarms can be judged before the first real message. The result holds counts only."""
    before = desk.store.spent()
    learn(desk)
    failed = sort_new_mail(desk, use_ai=True, days=days)
    desk.store.tell(r["id"] for r in desk.store.untold())
    count = {r[0]: r[1] for r in desk.store.all("SELECT result,count(*) FROM mail GROUP BY result")}
    asked = desk.store.one("SELECT count(*) FROM mail WHERE ai IS NOT NULL AND ai NOT LIKE ?", UNJUDGED + "%")[0]
    unjudged = desk.store.one("SELECT count(*) FROM mail WHERE ai LIKE ? "
                              "OR reasons LIKE '%not double-checked%'", UNJUDGED + "%")[0]
    return "\n".join([f"Emails: {sum(count.values())} over {days} days",
                      f"Flagged: {count.get('bad', 0)} malicious, {count.get('suspicious', 0)} to be careful with",
                      f"AI asked about: {asked}, cost ${desk.store.spent() - before:.2f}", f"AI could not answer: {unjudged}",
                      f"Mailboxes not read: {', '.join(failed) or 'none'}"])


def heartbeat() -> None:
    """Tells an outside monitor that the desk is alive, so a dead server is noticed too. Optional."""
    if url := os.environ.get("HEARTBEAT_URL"):
        try:
            httpx.get(url, timeout=10)
        except httpx.HTTPError as e:
            log.warning("heartbeat not sent: %s", type(e).__name__)

