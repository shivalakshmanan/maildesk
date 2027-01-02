"""Finds the reading hidden inside a longer text, such as the links in a daily news briefing.

Plain code: no AI, and no link is ever opened. Each linked sentence becomes one item; the sentence is the headline,
because the linked words alone ("surprised many") rarely make sense."""

from __future__ import annotations

import re
from collections import Counter

from pydantic import BaseModel

from .articles import (
    _CTA,
    _SPONSOR,
    Article,
    Block,
    Split,
    _home_page,
    _strip_furniture,
    _title_key,
    canonical,
    dedupe,
    real_target,
    text_to_blocks,
    to_blocks,
)

MIN_WORDS = 8
ONE_ITEM_WORDS = 45  # up to here a block is one bullet; longer ones are cut into sentences
TITLE_WORDS = 30
_NOT_READING = re.compile(
    r"\b(crosswords?|wordle|spelling bee|sudoku|strands|pangram|connections|games?|quiz|recipes?|"
    r"sign up|subscribe|subscription|gift card|our app|download|print edition|front page|"
    r"unsubscribe|watchlist|help ticket|any questions|email us|write to us|reach (us|our team)|send us)\b",
    re.I,
)
# A sentence that leans on the one before it: no headline on its own ("But it rejected the bill.").
_LEANS = re.compile(
    r"^[\W_]*(and|but|so|or|yet|just|also|it|he|she|they|we|this|that|these|those|his|her|their|its|one|instead|still|"
    r"then|here|there|you|your)\b",
    re.I,
)
_TOPIC_NOT_READING = re.compile(r"\b(games?|play|puzzles?|recipes?|cook|dinner|sponsored?|advertisement)\b", re.I)
_BAD_PATH = re.compile(
    r"^/(by|games|crosswords|puzzles|newsletters?|account|subscriptions?|apps?|privacy|help|staff|authors?|"
    r"people)(/|$)",
    re.I,
)
_BAD_HOST = re.compile(
    r"^(cooking|help|myaccount|account|apps)\.|(^|\.)(facebook|instagram|tiktok|twitter|x|linkedin|apple|"
    r"play\.google)\.com$",
    re.I,
)
_ABBREVIATION = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|St|Gov|Sen|Rep|Gen|Lt|Jr|Sr|No|vs|Inc|Co|Jan|Feb|Aug|Sept|Oct|Nov|Dec)|"
    r"\b[A-Z])\.$"
)


class Inner(BaseModel):
    items: list[Article] = []
    left_out: list[tuple[str, str]] = []  # (the sentence, why): so that wrong decisions can be seen


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    for part in re.split(r"(?<=[.!?])\s+|(?<=[.!?][\"”’)])\s+", text):
        if out and _ABBREVIATION.search(out[-1]):
            out[-1] += " " + part
        else:
            out.append(part)
    return out


def _cut(text: str, words: int) -> str:
    parts = text.split()
    return text if len(parts) <= words else " ".join(parts[:words]) + "…"


def _headline(sentences: list[str], i: int) -> str:
    """The linked sentence, with the one before it when it cannot stand alone."""
    if i and (_LEANS.match(sentences[i]) or len(sentences[i].split()) < 5):
        return f"{sentences[i - 1]} {sentences[i]}"
    return sentences[i]


def _pieces(b: Block) -> list[tuple[str, str, list[str]]]:
    """(headline sentence, blurb, links) for each linked sentence, or one for a whole bullet."""
    sentences = _sentences(b.text)
    linked: dict[int, list[str]] = {}
    at = 0
    for label, href in b.links:
        found = next((i for i in range(at, len(sentences)) if label in sentences[i]), None)
        if found is None:  # the linked words run over a full stop
            found = next((i for i, s in enumerate(sentences) if label.startswith(s) or s in label), at)
        linked.setdefault(found, []).append(href)
        at = found
    if b.words <= ONE_ITEM_WORDS:
        first = min(linked)
        return [(_headline(sentences, first), b.text, [h for i in sorted(linked) for h in linked[i]])]
    return [(_headline(sentences, i), " ".join(sentences[i : i + 2]), hrefs) for i, hrefs in sorted(linked.items())]


def _bad_link(href: str) -> bool:
    target = real_target(href)
    host, _, path = canonical(href).removeprefix("https://").partition("/")
    return _home_page(target) or bool(_BAD_HOST.search(host) or _BAD_PATH.match("/" + path))


def inner_links(html: str, plain: str, split: Split) -> Inner:
    """Linked sentences that are not already a main story of this email."""
    blocks = _strip_furniture(to_blocks(html) if html else text_to_blocks(plain))
    known = {canonical(a.url) for a in split.articles if a.url}
    topic, in_ad = "", False
    items: list[Article] = []
    left_out: list[tuple[str, str]] = []
    for b in blocks:
        if _SPONSOR.match(b.text) and b.words <= 12:
            in_ad = True
            continue
        if b.heading and not b.links and b.words <= 8:
            topic, in_ad = b.text, False
            continue
        if not b.links or in_ad:
            if b.links:
                left_out.append((_cut(b.text, TITLE_WORDS), "advert"))
            continue
        for sentence, blurb, hrefs in _pieces(b):
            title = _cut(sentence if len(sentence.split()) >= 5 else blurb, TITLE_WORDS)
            if topic and (_LEANS.match(title) or len(title.split()) < 5):
                title = f"{topic.rstrip(':.')}: {title}"
            good = [h for h in hrefs if not _bad_link(h)]
            fresh = [h for h in good if canonical(h) not in known]
            if good and not fresh:
                continue  # already shown as a main story
            if len(blurb.split()) < MIN_WORDS or (b.words <= 12 and _CTA.match(b.text)):
                why = "button or too short"
            elif _TOPIC_NOT_READING.search(topic) or _NOT_READING.search(sentence):
                why = "games, recipes or sign-ups"
            elif not fresh:
                why = "home, profile or account page"
            else:
                items.append(
                    Article(
                        title=title,
                        blurb="" if blurb == title else blurb,
                        url=real_target(fresh[0]),
                        open_url=fresh[0],
                        topic=topic,
                    )
                )
                continue
            left_out.append((title, why))
    return Inner(items=dedupe(items), left_out=left_out)


def merge_inner(found: list[Inner]) -> Inner:
    """All of one sender's emails together: repeats merged, and lines they print in most emails dropped."""

    def keys(a: Article) -> set:
        return {canonical(a.url or ""), _title_key(a.title)}

    seen = Counter(k for f in found for k in {k for a in f.items for k in keys(a)})
    limit = max(3, 0.5 * len(found))
    left_out = [x for f in found for x in f.left_out]
    kept = []
    for a in (a for f in found for a in f.items):
        if any(k and seen[k] >= limit for k in keys(a)):
            left_out.append((a.title, "printed in most emails"))
        else:
            kept.append(a)
    return Inner(items=dedupe(kept), left_out=list(dict.fromkeys(left_out)))
