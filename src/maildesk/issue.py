"""Makes the weekly issue: gather, grade, pick a few, save. Code decides what you see; the AI only hands it grades."""
from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .articles import _title_key, canonical
from .check import Desk
from .gather import Gathered, Story, gather
from .grade import Grade, Grader
from .judge import Client, Gemini
from .message import tame
from .store import Store, now, stamp

log = logging.getLogger(__name__)
PER_SENDER = 2                              # of the picks
PER_TOPIC = 2
FIELDS = {topic: field for field, topics in {          # near neighbours, so that investing and economy count as one field
    "money": ("Investing", "Economy", "Business"), "machines": ("AI", "Tech"),
    "mind": ("Philosophy", "Spirituality", "Psychology"),
    "places": ("Real estate", "Construction", "Architecture", "Cities", "Design"), "nature": ("Nature", "Climate", "Energy"),
    "people": ("Stories", "Life", "Work", "Celebrity"), "affairs": ("World", "Politics")}.items() for topic in topics}
NEWS_PER_SENDER = 3
MINUTES = 30                                # of full text among the picks
HALF_LIFE = 56                              # days after which something you did counts half
STEADY = 10                                 # imagined neutral reactions, so that one tap never swings the page
WORTH = {"more": 1.0, "save": 1.0, "finished": 1.0, "opened": 0.25}


@dataclass
class Scored:
    story: Story
    grade: Grade
    parts: dict[str, float] = field(default_factory=dict)
    also: int = 0

    @property
    def score(self) -> float:
        return sum(self.parts.values())


# ---------- what you did before ----------

def taste(store: Store, at: datetime | None = None) -> tuple[dict[str, float], dict[str, float]]:
    """How you took to each topic and each sender: 0 is never, 1 is always, 0.5 is unknown.

    Only what you did counts. Leaving a story unopened says almost nothing, so it is not held against anyone."""
    at = at or now()
    good: dict[tuple[str, str], float] = defaultdict(float)
    seen: dict[tuple[str, str], float] = defaultdict(float)
    per_story: dict[str, dict] = {}
    for r in store.all("SELECT m.story,m.mark,m.at,s.topic,s.domain FROM marks m JOIN stories s ON s.id=m.story"):
        entry = per_story.setdefault(r["story"], {"topic": r["topic"], "domain": r["domain"], "at": r["at"], "marks": set()})
        entry["marks"].add(r["mark"])
        entry["at"] = max(entry["at"], r["at"])
    for e in per_story.values():
        weight = 0.5 ** (max((at - datetime.fromisoformat(e["at"])).days, 0) / HALF_LIFE)
        liked = 0.0 if "less" in e["marks"] else max((WORTH.get(m, 0) for m in e["marks"]), default=0)
        if "less" not in e["marks"] and (not liked or "skip" in e["marks"]):
            continue                                             # opened by mistake, or it hit a paywall
        size = 1.0 if "less" in e["marks"] else liked
        for key in (("topic", e["topic"]), ("domain", e["domain"])):
            good[key] += weight * liked
            seen[key] += weight * size
    rate = {k: (good[k] + STEADY * 0.5) / (seen[k] + STEADY) for k in seen}
    return ({k[1]: v for k, v in rate.items() if k[0] == "topic"}, {k[1]: v for k, v in rate.items() if k[0] == "domain"})


def score(story: Story, grade: Grade, topics: dict[str, float], senders: dict[str, float]) -> Scored:
    """Out of 100. Your stated interests lead; what you read moves a story by at most 7.5 points up or down, twice."""
    parts = {"interests": 50 * grade.fit / 3, "substance": 10 * grade.strong / 3, "topic": 15 * topics.get(grade.topic, 0.5),
             "sender": 15 * senders.get(story.domain, 0.5), "placing": 0 if story.kind == "headline" else 10 * story.placing}
    return Scored(story, grade, {k: round(v, 1) for k, v in parts.items()})


# ---------- choosing ----------

def _shown_before(store: Store, day: str) -> tuple[set[str], set[frozenset[str]]]:
    rows = store.all("SELECT s.url,s.title FROM stories s JOIN issues i ON i.id=s.issue WHERE i.day<>? AND (s.place<>'more' OR "
                     "s.id IN (SELECT story FROM marks)) ORDER BY i.day DESC LIMIT 200", day)
    return {canonical(r["url"]) for r in rows if r["url"]}, {_title_key(r["title"]) for r in rows}


def _drop_same_event(ranked: list[Scored], groups: list[list[str]]) -> list[Scored]:
    """Keeps the best-placed story of each group and notes how many others told it."""
    group_of = {i: n for n, g in enumerate(groups) for i in g}
    kept: dict[int, Scored] = {}
    out = []
    for s in ranked:
        n = group_of.get(s.story.id)
        if n is not None and n in kept:
            kept[n].also += 1
            continue
        if n is not None:
            kept[n] = s
        out.append(s)
    return out


def choose(ranked: list[Scored], picks: int, lines: int, news_from: list[str],
           at_most_from: dict[str, int] | None = None) -> tuple[list[Scored], Scored | None, list[Scored]]:
    """The picks, the surprise and the news lines. Never pads: a thin week gives a short issue.

    The first round takes the best of each field from a different sender each time. Only if places are left does a
    second round let a field or a sender come back once."""
    caps = at_most_from or {}
    reads = [s for s in ranked if s.grade.lasting and not s.grade.junk and s.story.kind != "briefing"]
    chosen: list[Scored] = []
    senders, topics, fields, places = Counter(), Counter(), Counter(), Counter()

    def fits(s: Scored, per_sender: int) -> bool:
        return (senders[s.story.domain] < per_sender and topics[s.grade.topic] < PER_TOPIC
                and places[s.grade.region] < caps.get(s.grade.region, picks)
                and sum(c.story.minutes for c in chosen) + s.story.minutes <= MINUTES
                and not (s.story.kind == "headline" and any(c.story.kind == "headline" for c in chosen)))

    def take(s: Scored) -> None:
        chosen.append(s)
        senders[s.story.domain] += 1
        topics[s.grade.topic] += 1
        fields[FIELDS.get(s.grade.topic, s.grade.topic)] += 1
        places[s.grade.region] += 1

    for again in (False, True):
        for s in reads:
            if len(chosen) == picks - 1:
                break
            if s in chosen or s.grade.fit < 1 or (s.grade.fit == 1 and s.grade.strong < 2):
                continue
            if fits(s, PER_SENDER if again else 1) and fields[FIELDS.get(s.grade.topic, s.grade.topic)] < (2 if again else 1):
                take(s)
    chosen.sort(key=lambda s: -s.score)
    odd = [s for s in reads if s not in chosen and s.grade.fit <= 1 and s.grade.strong >= 2
           and not fields[FIELDS.get(s.grade.topic, s.grade.topic)] and fits(s, PER_SENDER)]
    surprise = max(odd, key=lambda s: (s.grade.strong, -s.grade.fit, s.score), default=None)
    news: list[Scored] = []
    told, about, where = Counter(), Counter(), Counter()
    for s in ranked:
        if len(news) == lines:
            break
        if (s.grade.lasting or s.grade.junk or s.story.kind == "briefing" or len(s.story.title.split()) < 5
                or s.story.section not in news_from or about[s.grade.topic] >= PER_TOPIC
                or where[s.grade.region] >= caps.get(s.grade.region, lines)
                or s.grade.fit + s.grade.strong < 2 or told[s.story.domain] >= NEWS_PER_SENDER):
            continue
        news.append(s)
        told[s.story.domain] += 1
        about[s.grade.topic] += 1
        where[s.grade.region] += 1
    return chosen, surprise, news


def _why(s: Scored, place: str, topics: dict[str, float], senders: dict[str, float]) -> str:
    topic = s.grade.topic if s.grade.topic == "AI" else s.grade.topic.lower()
    if place == "surprise":
        return "From outside your usual topics, on purpose"
    if topics.get(s.grade.topic, 0.5) >= 0.56:
        return f"You have liked {topic} here before"
    if senders.get(s.story.domain, 0.5) >= 0.56:
        return f"You often enjoy {s.story.source}"
    return {3: f"Close to your interests: {topic}", 2: f"Related to your interests: {topic}"}.get(
        s.grade.fit, "Looks worth your time, a step away from your interests")


# ---------- making it ----------

def live_grader(desk: Desk, client: Callable[[], Client] = Gemini) -> Grader:
    store = desk.store

    def spent() -> float:
        return store.one("SELECT coalesce(sum(usd),0) FROM reading_cost WHERE substr(at,1,7)=?", now().strftime("%Y-%m"))[0]

    def record(usd: float) -> None:
        store.record_cost(usd)
        store.run("INSERT INTO reading_cost VALUES(?,?)", stamp(), usd)
    return Grader(desk.settings.reading, spent, store.spent, desk.settings.ai.monthly_cap_usd, record, client)


def _gather(desk: Desk, at: datetime, day: str) -> Gathered:
    store = desk.store
    last = store.one("SELECT max(day) FROM issues WHERE day<?", day)[0]
    gap = (at.date() - datetime.fromisoformat(last).date()).days if last else 7
    days = min(max(gap, 7), 14)                                  # a missed week is caught up, a trial issue shortens nothing

    def skip(mail) -> bool:
        flagged = store.one("SELECT 1 FROM mail WHERE id=? AND result IN ('bad','suspicious') AND settled IS NOT 'safe'", mail.id)
        return flagged is not None or store.decision(mail) == "block"
    return gather(desk.settings, desk.new_mail, at - timedelta(days=days), days, skip)


def make(desk: Desk, at: datetime | None = None, grader: Grader | None = None) -> int:
    """Makes the issue for this day, or makes it again, and returns its number. Raises if no mail could be read."""
    at = at or now().astimezone(desk.settings.tz)
    store, reading, day = desk.store, desk.settings.reading, at.date().isoformat()
    found = _gather(desk, at, day)
    if not found.stories:
        raise RuntimeError(f"no stories found; mailboxes not read: {found.failed or 'none'}")
    grader = grader or live_grader(desk)
    links, titles = _shown_before(store, day)
    fresh = [s for s in found.stories if s.kind != "briefing" and not (s.url and canonical(s.url) in links)
             and _title_key(s.title) not in titles]
    grades, by_words = grader.grade(fresh)
    topics, senders = taste(store)
    ranked = sorted((score(s, grades[s.id], topics, senders) for s in fresh), key=lambda s: -s.score)
    useful = [s for s in ranked if not s.grade.junk]
    front = [s for s in useful if s.grade.lasting][:45] + [s for s in useful if not s.grade.lasting][:20]
    ranked = _drop_same_event(ranked, grader.same_event([s.story for s in front]))
    picks, surprise, lines = choose(ranked, reading.picks, reading.news_lines, reading.news_from, reading.at_most_from)

    notes = [f"Could not read {' and '.join(found.failed)}, so its newsletters are missing."] if found.failed else []
    if by_words:
        notes.append(f"{by_words} of {len(fresh)} stories were sorted by word matching, because the AI was not available.")
    if junk := sum(s.grade.junk for s in ranked):
        notes.append(f"Left out as adverts, appeals or notices: {junk}.")
    if found.silent:
        notes.append(f"Nothing to show from: {'; '.join(found.silent[:8])}.")
    store.run("INSERT INTO issues(day,made_at,emails,senders,notes) VALUES(?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET "
              "made_at=excluded.made_at,emails=excluded.emails,senders=excluded.senders,notes=excluded.notes",
              day, stamp(), found.emails, found.senders, json.dumps(notes))
    number = store.one("SELECT id FROM issues WHERE day=?", day)[0]
    store.run("DELETE FROM stories WHERE issue=?", number)
    placed = [(s, "pick") for s in picks] + ([(surprise, "surprise")] if surprise else []) + [(s, "line") for s in lines]
    front_ids = {s.story.id for s, _ in placed}
    placed += [(s, "more") for s in ranked if s.story.id not in front_ids and not s.grade.junk]
    for rank, (s, place) in enumerate(placed):
        _save(store, number, rank, s, place, _why(s, place, topics, senders) if place in {"pick", "surprise"} else "")
    for i, b in enumerate(s for s in found.stories if s.kind == "briefing"):
        _save(store, number, len(placed) + i, Scored(b, Grade(n=0, topic="World", fit=0, strong=0, lasting=False, junk=False)),
              "more", "")
    log.info("issue %s: %d emails, %d stories, %d picks, %d news lines", day, found.emails, len(found.stories),
             len(picks) + bool(surprise), len(lines))
    return number


def _save(store: Store, issue: int, rank: int, s: Scored, place: str, why: str) -> None:
    x = s.story
    number = hashlib.sha256(f"{issue}|{x.id}".encode()).hexdigest()[:16]     # the same if made again
    blurb, body = "" if x.blurb == x.title else x.blurb, json.dumps(x.body, ensure_ascii=False)
    values = (number, issue, place, rank, x.section, s.grade.topic, x.source, x.domain, x.kind, x.title, blurb, x.url, x.open_url,
              body, x.minutes, x.seen_in + s.also, s.score, json.dumps(s.parts), why, s.grade.region)
    store.run(f"INSERT OR REPLACE INTO stories VALUES({','.join('?' * len(values))})", *values)  # noqa: S608 - question marks only


def invitation(store: Store, number: int, title: str, site: str) -> str:
    """The Sunday message: what is inside, and one link."""
    rows = store.all("SELECT * FROM stories WHERE issue=? AND place IN ('pick','surprise') ORDER BY rank", number)
    lines = store.one("SELECT count(*) FROM stories WHERE issue=? AND place='line'", number)[0]
    here = sum(r["minutes"] for r in rows)
    parts = [f"📰 *{title}, issue {number}*", f"{len(rows)} picks and {lines} news lines"
             + (f", {here} minutes of it readable on the page." if here else ".")]
    parts += [f"First up: {tame(rows[0]['title'], 110)}"] if rows else ["A thin week: nothing was good enough to be a pick."]
    return "\n\n".join([*parts, f"{site}/issue/{number}"])
