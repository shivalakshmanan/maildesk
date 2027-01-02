"""Turns a week of newsletters into a list of stories. Plain code: no AI, and no link is ever opened."""
from __future__ import annotations

import hashlib
import html as markup
import logging
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import datetime

from pydantic import BaseModel

from .articles import Article, Split, _title_key, canonical, housekeeping, split_email, without_standing
from .config import Settings
from .domains import host_of, owned
from .inner import Inner, inner_links, merge_inner
from .mail import Mail, bodies, read

log = logging.getLogger(__name__)
READ_HERE = 250                             # from this many words a piece is read on the site, not at its source
DAILY = 4                                   # emails a week that make a sender a daily


class Story(BaseModel):
    id: str
    source: str                             # the sender's name
    domain: str                             # who really sent it: two names from one house count as one sender
    section: str
    kind: str                               # main, inner (a link inside a longer text), headline (bare), briefing
    title: str
    blurb: str = ""
    url: str = ""                           # cleaned, for comparing only
    open_url: str = ""                      # exactly as sent, for opening: it may carry free access, and it may name you
    body: list[tuple[str, str]] = []
    minutes: int = 0                        # only for pieces read here; never guessed for the rest
    seen_in: int = 1
    placing: float = 0.5                    # 1 is the top of its email
    heading: str = ""                       # what it stood under

    @property
    def host(self) -> str:
        return host_of(self.url)


class Gathered(BaseModel):
    stories: list[Story] = []
    emails: int = 0
    senders: int = 0
    failed: list[str] = []
    silent: list[str] = []                  # senders with mail this week of which nothing could be used


def section_of(mail: Mail, sections: dict[str, list[str]]) -> str | None:
    """Whole words only, so "tech" does not match fintech.example."""
    where = f"{mail.from_name} {mail.sender_domain}"
    return next((name for name, words in sections.items()
                 if any(re.search(rf"\b{re.escape(w)}\b", where, re.I) for w in words)), None)


def _name(mail: Mail) -> str:
    return markup.unescape(mail.from_name) or mail.sender_domain


def _story(a: Article, mail: Mail, section: str, kind: str, placing: float) -> Story | None:
    readable = bool(a.body) and a.words >= READ_HERE
    opens = a.open_url or a.url or ""
    if not re.match(r"https?://", opens):
        opens = ""
    if not opens and not readable:
        return None                         # nowhere to read it
    key = canonical(a.url) if a.url else ""
    number = hashlib.sha256(f"{mail.received_at:%G-%V}|{key}|{a.title}|{mail.from_addr}".encode()).hexdigest()[:16]
    # A stray "+" or bullet goes, an opening quotation mark stays.
    title = re.sub(r"^[\W_]+(?=\w)", lambda m: "".join(c for c in m[0] if c in "“‘\"'($€£₹#@"), a.title)
    return Story(id=number, source=_name(mail), domain=owned(mail.sender_domain), section=section,
                 kind=kind, title=title[:300], blurb=a.blurb, url=a.url or "", open_url=opens,
                 body=a.body if readable else [], minutes=a.minutes if readable else 0, seen_in=a.seen_in, placing=placing,
                 heading=a.topic)


def _one_sender(items: list[tuple[Mail, Split, Inner]], section: str) -> list[Story]:
    items.sort(key=lambda x: x[0].received_at, reverse=True)
    splits = without_standing([s for _, s, _ in items])
    daily = len(items) >= DAILY
    out: list[Story] = []
    bare = sum(not a.blurb and not a.body for s in splits for a in s.articles)
    headlines = bare >= 25 * len(items)
    for (mail, _, inner), split in zip(items, splits, strict=True):
        briefing = daily and split.method != "stories" and len(inner.items) >= 8
        for i, a in enumerate(split.articles):
            kind = "briefing" if briefing else "headline" if headlines else "main"
            if story := _story(a, mail, section, kind, 1 - i / max(len(split.articles), 1)):
                out.append(story)
    kept = {canonical(a.url or "") + a.title for a in merge_inner([i for _, _, i in items]).items}
    for mail, _, inner in items:
        for i, a in enumerate(inner.items):
            if canonical(a.url or "") + a.title in kept and (
                    story := _story(a, mail, section, "inner", 0.8 - 0.6 * i / len(inner.items))):
                out.append(story)
    return out


def merge(stories: list[Story]) -> list[Story]:
    """The same story from several emails becomes one. The fullest version is kept."""
    order = {"main": 0, "inner": 1, "headline": 2, "briefing": 3}
    out: list[Story] = []
    for s in sorted(stories, key=lambda s: (order[s.kind], -len(s.body), -len(s.blurb))):
        link, title = canonical(s.url) if s.url else "", _title_key(s.title)
        twin = next((o for o in out if o.kind != "briefing" and s.kind != "briefing" and (
            (link and canonical(o.url) == link and not (s.body and o.body))
            or (len(title) >= 4 and _title_key(o.title) == title and not (s.body and o.body)))), None)
        if twin:
            twin.seen_in += s.seen_in
            twin.placing = max(twin.placing, s.placing)
        else:
            out.append(s.model_copy())
    return out


def gather(settings: Settings, new_mail: Callable, since: datetime, days: int, skip: Callable[[Mail], bool]) -> Gathered:
    """Reads only senders listed under reading.sections. `skip` leaves out blocked senders and flagged emails."""
    groups: dict[str, list[tuple[Mail, Split, Inner]]] = defaultdict(list)
    section: dict[str, str] = {}
    reason: dict[str, str] = {}
    result, used, seen = Gathered(), Counter(), Counter()
    for account in settings.accounts:
        try:
            for mail_id, raw in new_mail(account, days, lambda _: False):
                try:
                    mail = read(raw, mail_id)
                    name = section_of(mail, settings.reading.sections)
                    if name is None or mail.received_at < since or skip(mail):
                        continue
                    result.emails += 1
                    who = f"{_name(mail)}|{mail.from_addr}"
                    reason[who] = "could not be taken apart"
                    seen[who] += 1
                    plain, html = bodies(raw)
                    split = split_email(html, plain, mail.subject)
                    if housekeeping(mail.subject, split):
                        reason[who] = "a welcome, appeal or notice"
                        continue
                    reason[who] = "no link and no full text"
                    groups[who].append((mail, split, inner_links(html, plain, split)))
                    section[who] = name
                except Exception as e:  # noqa: BLE001 - one odd newsletter must not cost you the issue
                    log.warning("a newsletter could not be split: %s", type(e).__name__)
        except Exception as e:  # noqa: BLE001 - one broken mailbox must not hide the other
            log.error("%s failed: %s", account.name, type(e).__name__)
            result.failed.append(account.name)
    stories = []
    for who, items in groups.items():
        found = _one_sender(items, section[who])
        used[who] = len(found)
        stories += found
    result.stories, result.senders = merge(stories), sum(n > 0 for n in used.values())
    result.silent = sorted({f"{who.split('|')[0]} ({reason[who]})" for who in seen if not used[who]})
    return result
