"""The schedule. What already ran is kept in the database, so a restart neither repeats nor skips a check."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta

from . import check, issue
from .check import Desk
from .store import now

log = logging.getLogger(__name__)
RETRY = timedelta(minutes=3)
ISSUE_TRIES, ISSUE_PAUSE = 3, timedelta(minutes=10)


def due(desk: Desk, at: datetime) -> tuple[str, str, datetime] | None:
    """The check that should run at this moment, as (kind, slot, planned time), or None."""
    plan = desk.settings.schedule
    done = {r[0] for r in desk.store.all("SELECT slot FROM runs")}
    for planned in sorted((datetime.combine(at.date(), t, tzinfo=at.tzinfo) for t in plan.times), reverse=True):
        slot = f"full {planned:%Y-%m-%d %H:%M}"
        if planned <= at < planned + timedelta(minutes=plan.late_minutes) and slot not in done:
            return "full", slot, planned
        if timedelta(0) <= planned - at < timedelta(minutes=20):
            return None                                          # a full check is about to start
    slot = f"hourly {at:%Y-%m-%d %H}"
    if plan.hourly_from <= at.time() < plan.hourly_until and slot not in done:
        return "hourly", slot, at
    return None


def issue_due(desk: Desk, at: datetime) -> str | None:
    """The weekly issue, once on its day. It waits for the mail checks, which matter more."""
    reading = desk.settings.reading
    slot = f"issue {at:%Y-%m-%d}"
    if not reading.enabled or at.weekday() != reading.weekday or at.time() < reading.at:
        return None
    if desk.store.one("SELECT 1 FROM runs WHERE slot=?", slot):
        return None
    tried = desk.store.one("SELECT max(finished_at) FROM runs WHERE kind='issue failed' AND slot LIKE ?", slot + "%")[0]
    return slot if not tried or at - datetime.fromisoformat(tried) >= ISSUE_PAUSE else None


def weekly(desk: Desk, slot: str, at: datetime, grader=None) -> str | None:
    """Makes the issue and sends its link. After three failures it says so instead of trying all day."""
    store, reading = desk.store, desk.settings.reading
    tries = store.one("SELECT count(*) FROM runs WHERE kind='issue failed' AND slot LIKE ?", slot + "%")[0]
    try:
        number = issue.make(desk, at, grader)
    except Exception as e:
        log.exception("the weekly issue was not made")
        store.run("INSERT OR REPLACE INTO runs VALUES(?,'issue failed',?,?,0)", f"{slot} try {tries + 1}", check.stamp(),
                  type(e).__name__)
        if tries + 1 < ISSUE_TRIES:
            return None
        told = desk.send("reading", "❗ This week's reading issue could not be made. The mail warnings are not affected.")
        store.run("INSERT INTO runs VALUES(?,'issue',?,'not made',?)", slot, check.stamp(), told)
        return slot
    told = reading.announce and desk.send("reading", issue.invitation(store, number, reading.title, desk.settings.site_url))
    store.run("INSERT INTO runs VALUES(?,'issue',?,'',?)", slot, check.stamp(), told)
    return slot


def step(desk: Desk, at: datetime) -> str | None:
    """Runs whatever is due. Returns the slot, or None if there was nothing to do."""
    job = due(desk, at)
    if job is None:
        slot = issue_due(desk, at)
        return weekly(desk, slot, at) if slot else None
    kind, slot, planned = job
    if kind == "hourly":
        check.hourly_check(desk, slot)
        return slot
    last_try = at + RETRY >= max(planned + timedelta(minutes=desk.settings.schedule.retry_minutes), planned)
    if not desk.store.one("SELECT 1 FROM runs WHERE slot=?", f"learn {at:%Y-%m-%d}"):
        check.learn(desk)
        desk.store.tidy()
        desk.store.run("INSERT INTO runs VALUES(?,'learn',?,'',0)", f"learn {at:%Y-%m-%d}", check.stamp())
    if check.full_check(desk, slot, final=last_try):
        check.heartbeat()
        log.info("%s finished", slot)
        return slot
    return None


def run(desk: Desk) -> None:
    log.info("worker started: full checks at %s", ", ".join(f"{t:%H:%M}" for t in desk.settings.schedule.times))
    while True:
        slot = None
        try:
            slot = step(desk, now().astimezone(desk.settings.tz))
        except Exception:
            log.exception("a check stopped early")               # tried again below
        time.sleep(20 if slot else RETRY.total_seconds() if _waiting(desk) else 20)


def _waiting(desk: Desk) -> bool:
    job = due(desk, now().astimezone(desk.settings.tz))
    return job is not None and job[0] == "full"
