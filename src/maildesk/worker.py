"""The schedule. What already ran is kept in the database, so a restart neither repeats nor skips a check."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta

from . import check
from .check import Desk
from .store import now

log = logging.getLogger(__name__)
RETRY = timedelta(minutes=3)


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


def step(desk: Desk, at: datetime) -> str | None:
    """Runs whatever is due. Returns the slot, or None if there was nothing to do."""
    job = due(desk, at)
    if job is None:
        return None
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
