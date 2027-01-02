"""Splits a newsletter into separate articles. Plain code: no LLM and no network.

The HTML is flattened into a list of blocks (one per paragraph, heading or cell), because newsletter
layouts are nested tables whose structure says little. Then:
  essay     one long piece                      -> one article with its full text
  stories   repeated headline + blurb + link    -> one article each
  whole     neither pattern is clear            -> the cleaned email as one article, never dropped
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Iterable
from typing import Literal
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup, NavigableString, Tag
from pydantic import BaseModel

Method = Literal["essay", "stories", "whole"]

_BLOCK_TAGS = {
    "p",
    "div",
    "td",
    "th",
    "tr",
    "table",
    "tbody",
    "thead",
    "li",
    "ul",
    "ol",
    "blockquote",
    "section",
    "article",
    "header",
    "footer",
    "center",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "pre",
    "hr",
    "figure",
}
_HEADINGS = {"h1", "h2", "h3", "h4"}
_BREAK = "\x1e"  # marks a <br>; \s matches it, so _clean turns it into a space
_CTA = re.compile(
    r"^(read|continue|keep reading|see|view|listen|watch|learn|shop|subscribe|sign up|log ?in|open|click|get|join|"
    r"download|share|tweet|forward|comment|like|restack|start|claim|upgrade|explore|find out|more|full story|"
    r"lire|voir|en savoir|d[ée]couvrir|add (?:\w+ ){0,3}to (?:your |my )?(?:watchlist|calendar|cart|basket))\b",
    re.I,
)
_FOOTER = re.compile(
    r"unsubscribe|manage (your )?(preferences|subscription|email)|email preferences|privacy (policy|notice)|"
    r"view (this email )?(in|on) (your |the )?(browser|web)|update your (profile|preferences)|"
    r"you('re| are)? (are )?receiv(ed|ing) this|this email was sent|all rights reserved|add us to your address book|"
    r"terms of (service|use)|se d[ée]sabonner|d[ée]sinscri|copyright|^©",
    re.I,
)
_SOCIAL = re.compile(
    r"^(facebook|twitter|x|instagram|linkedin|youtube|tiktok|threads|whatsapp|telegram|rss|app store|"
    r"google play)$",
    re.I,
)
_SPONSOR = re.compile(r"^(advertisement|sponsored( by)?|a message from|presented by|partner content|ad)\b", re.I)
_HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|mso-hide\s*:\s*all|max-height\s*:\s*0", re.I)
_SIZE = re.compile(r"font-size\s*:\s*([\d.]+)\s*px", re.I)
_TRACKING_PARAMS = re.compile(
    r"^(utm_.*|mc_.*|mkt_.*|ck_.*|fbclid|gclid|cmpid|smid|smtyp|emc|nl|te|campaign_id|instance_id|"
    r"segment_id|user_id|regi_id|isFreemail|publication_id|triedRedirect|unlocked_article_code|reflink|r)$",
    re.I,
)
_DISCLAIMER = re.compile(
    r"general in nature|not (constitute |intended (as|to be) )?(an? )?(financial|investment) advice|"
    r"past performance",
    re.I,
)


class Block(BaseModel):
    text: str
    heading: bool = False
    links: list[tuple[str, str]] = []  # (visible text, href)
    lead: str = ""  # the first line, when the block holds a line break

    @property
    def words(self) -> int:
        return len(self.text.split())

    @property
    def link_share(self) -> float:
        return min(1.0, sum(len(t) for t, _ in self.links) / max(len(self.text), 1))


class Article(BaseModel):
    title: str
    blurb: str = ""
    url: str | None = None
    body: list[tuple[str, str]] = []  # ("h" | "p", text): only when the email holds the full text
    seen_in: int = 1  # how many emails carried it
    open_url: str | None = None  # the link exactly as sent: a cleaned one may lose free access. Private: it can name the reader
    topic: str = ""  # the heading it stood under, for links found inside a longer text

    @property
    def words(self) -> int:
        return sum(len(t.split()) for _, t in self.body)

    @property
    def minutes(self) -> int:
        return max(1, round(self.words / 230)) if self.body else 0


class Split(BaseModel):
    method: Method
    articles: list[Article]
    fallback: Article | None = None  # the whole email, for when every story in it proves to be a standing promo


# ---------- links ----------


def real_target(href: str) -> str:
    """Decodes a tracking link when the destination is written inside it. Never opens the link,
    because following it would tell the sender you clicked. Opaque links come back unchanged."""
    href = href.strip()
    parts = urlsplit(href)
    for _, value in parse_qsl(parts.query):
        if re.match(r"https?://", value):
            return real_target(value)
    match = re.search(r"https?(?::|%3A)(?:/|%2F){1,2}[^\s\"<>]+", parts.path, re.I)
    if match:
        return real_target(re.sub(r"^(https?):/+", r"\1://", unquote(match.group(0)), flags=re.I))
    for token in re.findall(r"[A-Za-z0-9_-]{24,}", parts.path):
        try:
            decoded = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("utf-8")
        except (binascii.Error, ValueError):
            continue
        if re.match(r"https?://[\w.-]+\.\w+\S*$", decoded):
            return real_target(decoded)
    return href


def canonical(href: str) -> str:
    """The same story linked from two emails gives the same string."""
    p = urlsplit(real_target(href))
    query = urlencode([(k, v) for k, v in parse_qsl(p.query) if not _TRACKING_PARAMS.match(k)])
    host = (p.hostname or "").removeprefix("www.")
    return urlunsplit(("https", host, p.path.rstrip("/"), query, ""))


# ---------- HTML to blocks ----------


def _clean(text: str) -> str:
    text = re.sub(r"[\u00ad\u034f\u200b-\u200f\u2060\ufeff]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def to_blocks(html: str) -> list[Block]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "title", "noscript", "svg", "template"]):
        tag.decompose()
    for tag in soup.find_all(style=_HIDDEN):
        if not tag.decomposed:
            tag.decompose()

    blocks: list[Block] = []
    text: list[str] = []
    links: list[tuple[str, str]] = []
    chars = {"all": 0, "big": 0}

    def flush() -> None:
        joined = _clean("".join(text))
        if joined:
            lines = [line for part in "".join(text).split(_BREAK) if (line := _clean(part))]
            big = chars["big"] >= 0.8 * max(chars["all"], 1)
            blocks.append(Block(text=joined, heading=big, links=list(links), lead=lines[0] if len(lines) > 1 else ""))
        text.clear()
        links.clear()
        chars.update(all=0, big=0)

    def walk(node: Tag, big: bool) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                if type(child) is NavigableString:  # skips comments and doctypes
                    text.append(str(child))
                    n = len(_clean(str(child)))
                    chars["all"] += n
                    chars["big"] += n if big else 0
                continue
            if not isinstance(child, Tag):
                continue
            name = child.name.lower()
            if name == "br":
                text.append(_BREAK)
                continue
            is_block = name in _BLOCK_TAGS
            if is_block:
                flush()
            size = _SIZE.search(child.get("style") or "")
            child_big = (float(size.group(1)) >= 18) if size else big
            if name in _HEADINGS or name in {"b", "strong"}:
                child_big = True
            start = len(text)
            walk(child, child_big)
            if name == "a" and (child.get("href") or "").strip().lower().startswith("http"):
                label = _clean("".join(text[start:])) if len(text) >= start else ""
                if label:
                    links.append((label, child["href"].strip()))
            if is_block:
                flush()

    walk(soup, False)
    return [part for b in _drop_repeats(blocks) for part in _unpack(b)]


def _unpack(b: Block) -> list[Block]:
    """Some briefings put a list of linked headlines, or a linked headline and its summary, in one paragraph."""
    if b.words <= 30 or b.link_share < 0.7:
        return [b]
    headlines = [(t, h) for t, h in b.links if 3 <= len(t.split()) <= 30]
    if len(headlines) >= 2 and sum(len(t) for t, _ in headlines) >= 0.6 * len(b.text):
        return [Block(text=t, heading=b.heading, links=[(t, h)]) for t, h in headlines]
    first = b.lead or re.split(r"(?<=[.!?])\s", b.text, maxsplit=1)[0]
    if len({h for _, h in b.links}) == 1 and 3 <= len(first.split()) <= 30 and len(first) < len(b.text):
        return [Block(text=first, heading=b.heading, links=[(first, b.links[0][1])]), Block(text=b.text[len(first) :].strip())]
    return [b]


def _drop_repeats(blocks: list[Block]) -> list[Block]:
    """Drops immediate repeats, such as a headline printed once for phones and once for desktop."""
    out: list[Block] = []
    for b in blocks:
        if out and out[-1].text == b.text:
            if not out[-1].links:
                out[-1] = b
            continue
        out.append(b)
    return out


def text_to_blocks(plain: str) -> list[Block]:
    return [
        Block(text=_clean(p), links=[(u, u) for u in re.findall(r"https?://[^\s<>\"')]+", p)])
        for p in re.split(r"\n\s*\n", plain)
        if _clean(p)
    ]


def _strip_furniture(blocks: list[Block]) -> list[Block]:
    """Removes footers, social buttons, bare calls to action and sponsor labels."""
    kept = []
    for i, b in enumerate(blocks):
        if _FOOTER.search(b.text) and b.words < 60:
            if i > len(blocks) * 0.6 and re.search(r"unsubscribe|d[ée]sabonner|d[ée]sinscri", b.text, re.I):
                break  # everything after this is footer
            continue
        if b.words >= 60 and i > len(blocks) * 0.6 and _DISCLAIMER.search(b.text):
            continue
        if _SOCIAL.match(b.text) or not re.search(r"\w{2}", b.text):
            continue
        kept.append(b)
    # When most of the text is set large or bold, that styling says nothing about what is a headline.
    total = sum(b.words for b in kept)
    if total >= 100 and sum(b.words for b in kept if b.heading) > 0.6 * total:
        kept = [b.model_copy(update={"heading": False}) for b in kept]
    return kept


# ---------- blocks to articles ----------


def _is_cta(b: Block) -> bool:
    return bool(b.links) and b.words <= 6 and bool(_CTA.match(b.text))


def _is_title(b: Block) -> bool:
    return 3 <= b.words <= 30 and 12 <= len(b.text) <= 220 and not _CTA.match(b.text) and not _SPONSOR.match(b.text)


def _home_page(href: str) -> bool:
    p = urlsplit(real_target(href))
    return p.path in ("", "/") and not p.query  # click.sender.com/?qs=... is a tracked story link


def _is_headline(b: Block) -> bool:
    if b.links and all(_home_page(h) for _, h in b.links):
        return False  # a masthead or logo line
    return _is_title(b) and (b.link_share >= 0.7 or (b.heading and not b.text.endswith((",", ":"))))


def _gather(blocks: list[Block]) -> list[tuple[Block, list[Block]]]:
    """Each headline with the blocks that follow it, up to the next headline."""
    groups: list[tuple[Block, list[Block]]] = []
    in_ad = False
    for b in blocks:
        if _SPONSOR.match(b.text) and b.words <= 12:
            in_ad = True  # skip the advert up to the next heading
            continue
        if _is_headline(b):
            if in_ad:
                in_ad = False
                continue
            groups.append((b, []))
        elif groups and not in_ad:
            groups[-1][1].append(b)
    return groups


def _story(head: Block, rest: list[Block]) -> Article | None:
    url = head.links[0][1] if head.links else None
    if url is None:
        url = next((h for b in rest for _, h in b.links), None)
    prose = [b for b in rest if not _is_cta(b) and b.words >= 5]
    if not prose and (not head.links or head.words <= 3):
        return None  # a table label or a button
    if url is None and sum(b.words for b in prose) < 20:
        return None  # a section label, not a story
    blurb = " ".join(b.text for b in prose)
    body = [("p", b.text) for b in prose] if sum(b.words for b in prose) >= 150 else []
    return Article(
        title=head.text,
        blurb=blurb if len(blurb) <= 400 else blurb[:400].rsplit(" ", 1)[0] + "…",
        url=real_target(url) if url else None,
        open_url=url,
        body=body,
    )


def _whole(blocks: list[Block], subject: str, method: Method) -> Split:
    body = [("h" if b.heading and b.words <= 20 else "p", b.text) for b in blocks if not _is_cta(b)]
    first = next((b.text for b in blocks if b.words >= 12 and not b.heading), "")
    # The title is often the link to the web version of the piece.
    key = _clean(subject).lower()
    url = next((h for b in blocks[:15] for t, h in b.links if t.lower() == key), None)
    return Split(
        method=method,
        articles=[
            Article(
                title=subject or "(no subject)",
                blurb=first if len(first) <= 400 else first[:400].rsplit(" ", 1)[0] + "…",
                url=real_target(url) if url else None,
                open_url=url,
                body=body,
            )
        ],
    )


def split_email(html: str, plain: str, subject: str) -> Split:
    return split_blocks(_strip_furniture(to_blocks(html) if html else text_to_blocks(plain)), subject)


def _briefs(blocks: list[Block], groups: list[tuple[Block, list[Block]]], prose_words: int) -> list[Article]:
    """A paper's front page in an email: bold headlines, each with a short summary, and one button to open the edition."""
    briefs = []
    for h, rest in groups:
        prose = [b for b in rest if not _is_cta(b) and b.words >= 5]
        if not h.links and h.words >= 5 and 15 <= sum(b.words for b in prose) <= 80:
            briefs.append((h, prose))
    button = next((b.links[0][1] for b in blocks if _is_cta(b)), None)
    if len(briefs) < 2 or prose_words >= 350 or not button or any(h.links and h.words >= 5 for h, _ in groups):
        return []
    return [
        Article(title=h.text, blurb=" ".join(b.text for b in prose), url=real_target(button), open_url=button)
        for h, prose in briefs
    ]


def split_blocks(blocks: list[Block], subject: str) -> Split:
    if not blocks:
        return Split(method="whole", articles=[Article(title=subject or "(no subject)")])
    prose_words = sum(b.words for b in blocks if b.words >= 25 and b.link_share < 0.5)
    groups = _gather(blocks)
    linked = [g for g in groups if g[0].links]
    stories = [s for g in groups if (s := _story(*g))]

    if prose_words >= 350:
        # Long prose is an essay with subheadings, unless most headings lead somewhere else.
        per_story = prose_words / max(len(stories), 1)
        if len(linked) < 4 or (len(linked) < len(groups) * 0.5 and per_story > 200):
            outside = sum(any(b.links for b in rest) or bool(h.links) for h, rest in groups)
            roundup = len(groups) >= 4 and outside >= 0.8 * len(groups) and per_story <= 200
            if not roundup:
                return _whole(blocks, subject, "essay")
    unique = dedupe(stories)
    opening = next((i for i, b in enumerate(blocks) if _is_headline(b)), len(blocks))
    biggest = max(sum(b.words for b in part if b.words >= 25) for part in [blocks[:opening], *(rest for _, rest in groups)])
    if biggest >= 150 and biggest >= 0.5 * prose_words:
        return _whole(blocks, subject, "essay" if prose_words >= 350 else "whole")  # a letter with a few promoted links around it
    # A letter in long sections, whose own headings mostly lead nowhere, with some links around it.
    long = [(h, n) for h, rest in groups if (n := sum(b.words for b in rest if b.words >= 15)) >= 300]
    if sum(n for _, n in long) >= max(350, 0.6 * prose_words) and sum(n for h, n in long if not h.links) >= 0.5 * sum(
        n for _, n in long
    ):
        return _whole(blocks, subject, "essay")
    if briefs := _briefs(blocks, groups, prose_words):
        return Split(method="stories", articles=briefs, fallback=_whole(blocks, subject, "whole").articles[0])
    if sum(bool(a.url) for a in unique) < 0.5 * len(unique):  # headings that lead nowhere are not stories
        return _whole(blocks, subject, "essay" if prose_words >= 350 else "whole")
    if len(unique) >= 2:
        return Split(method="stories", articles=unique, fallback=_whole(blocks, subject, "whole").articles[0])
    return _whole(blocks, subject, "essay" if prose_words >= 350 else "whole")


def shape(html: str, plain: str, limit: int = 150) -> str:
    """The layout without the words, for tuning the splitter without seeing the mail.
    One mark per block: number of words, h for heading style, l for mostly link, T where a story starts."""
    marks = []
    for b in _strip_furniture(to_blocks(html) if html else text_to_blocks(plain))[:limit]:
        marks.append(
            f"{b.words}{'h' if b.heading else ''}{'l' if b.link_share >= 0.7 else 'i' if b.links else ''}"
            f"{'T' if _is_headline(b) else 'c' if _is_cta(b) else ''}"
        )
    return " ".join(marks)


_WELCOME = re.compile(
    r"^(welcome\b|confirm (your|you)|thank(s| you) for (signing|subscribing|joining)|"
    r"you('re| are) (in|subscribed|signed up)\b)",
    re.I,
)
_APPEAL = re.compile(
    r"\bdonat(?:e|ion)s?\b|tax[- ]deductible|year[- ]end (?:gift|giving|campaign)|"
    r"make a gift|matching gift|become a (?:member|supporter)|help (?:us )?(?:close|bridge|fill) the (?:funding )?gap",
    re.I,
)

_APPEAL_HEADLINE = re.compile(
    r"^(?:please )?(?:donate|make a gift|help (?:us )?(?:close|bridge|fill) the (?:funding )?gap)\b", re.I
)
_STILL_THERE = re.compile(
    r"\b(?:are you|you're|do you|if you(?:'re| are)?|would you) still (?:reading|opening|there\b|interested in "
    r"(?:receiving|hearing|our|these)|want(?:ing)? (?:to (?:receive|hear|get)|our|these|this newsletter))|"
    r"\b(?:continue|keep) (?:receiving|getting) (?:our|these|this)\b|\bstay (?:subscribed|on (?:our|the|this) list)|"
    r"\bwe(?:'ve| have)? miss(?:ed)? you\b|haven't (?:opened|been opening|been reading)\b",
    re.I,
)


def housekeeping(subject: str, split: Split) -> bool:
    """A sender's welcome, fundraising or "are you still reading?" email: a notice, not a story. Long letters never count."""
    if split.method == "essay":
        return False
    short = len(split.articles) <= 2
    text = " ".join([subject] + [f"{a.title} {a.blurb} " + " ".join(t for _, t in a.body) for a in split.articles])
    asks = {m.lower() for m in _APPEAL.findall(text)}
    # One appeal phrase is enough in the subject or a headline; inside the text it could be a story about charity.
    headlines = [subject] + [a.title for a in split.articles]
    if short and any(_APPEAL_HEADLINE.search(h) for h in headlines):
        return True
    return bool(_WELCOME.search(subject)) or (short and (len(asks) >= 2 or bool(_STILL_THERE.search(text.replace("’", "'")))))


# ---------- the same story in several emails ----------


def _title_key(title: str) -> frozenset[str]:
    return frozenset(re.findall(r"\w{3,}", title.lower()))


def _same_title(a: frozenset[str], b: frozenset[str]) -> bool:
    return len(a) >= 3 and len(b) >= 3 and len(a & b) / len(a | b) >= 0.8


def _same_body(a: Article, b: Article) -> bool:
    """Daily letters often reuse one subject line, so two full texts are the same only if their words agree."""
    if not (a.body and b.body):
        return True
    x, y = (set(re.findall(r"\w{4,}", " ".join(t for _, t in art.body).lower())) for art in (a, b))
    return len(x & y) >= 0.6 * max(min(len(x), len(y)), 1)


def without_standing(splits: list[Split]) -> list[Split]:
    """Drops what one sender repeats in at least half of three or more emails: book promos, "follow us" links.
    An email left with nothing comes back whole, so no email is lost."""
    links: list[set[str]] = [{canonical(a.url) for a in s.articles if a.url} if s.method == "stories" else set() for s in splits]
    titles = [{_title_key(a.title) for a in s.articles} if s.method == "stories" else set() for s in splits]

    def standing(a: Article) -> bool:
        link, title = canonical(a.url) if a.url else None, _title_key(a.title)
        seen = sum((link in ls) or (title in ts) for ls, ts in zip(links, titles, strict=True))
        return seen >= max(3, 0.5 * len(splits))

    out = []
    for s in splits:
        if s.method != "stories":
            out.append(s)
            continue
        kept = [a for a in s.articles if not standing(a)]
        out.append(
            s.model_copy(update={"articles": kept}) if kept or not s.fallback else Split(method="whole", articles=[s.fallback])
        )
    return out


def dedupe(articles: Iterable[Article]) -> list[Article]:
    """Merges repeats by link, then by near-identical headline, and keeps the fuller version."""
    out: list[Article] = []
    keys: list[tuple[str | None, frozenset[str]]] = []
    for a in articles:
        link, title = canonical(a.url) if a.url else None, _title_key(a.title)
        bare = link is not None and _home_page(link)  # a home page is not a story
        at = next(
            (
                i
                for i, (link_, t) in enumerate(keys)
                if ((link and not bare and link_ == link) or _same_title(t, title)) and _same_body(out[i], a)
            ),
            None,
        )
        if at is None:
            out.append(a.model_copy())
            keys.append((link, title))
            continue
        old = out[at]
        richer = a if (len(a.body), len(a.blurb)) > (len(old.body), len(old.blurb)) else old
        out[at] = richer.model_copy(
            update={
                "seen_in": old.seen_in + a.seen_in,
                "url": richer.url or old.url or a.url,
                "open_url": richer.open_url or old.open_url or a.open_url,
            }
        )
    return out
