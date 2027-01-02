"""Turns a raw email into the few facts the checks need. No network."""
from __future__ import annotations

import email
import re
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime

from bs4 import BeautifulSoup
from pydantic import BaseModel

from .domains import FREE_MAIL, owned

RECEIVERS = ("google.com", "yahoo.com")     # the services that receive the mail and stamp it
MAX_TEXT = 6000


class Link(BaseModel):
    text: str
    href: str


class Mail(BaseModel):
    id: str                                 # account:uidvalidity:uid
    received_at: datetime
    from_name: str = ""
    from_addr: str = ""
    reply_to: str = ""
    subject: str = ""
    text: str = ""
    links: list[Link] = []
    attachments: list[str] = []
    bulk: bool = False                      # offers an unsubscribe link in its headers
    dmarc: str = "none"
    signed_by: list[str] = []               # domains whose DKIM signature the receiver verified

    @property
    def from_domain(self) -> str:
        return self.from_addr.rsplit("@", 1)[-1]

    @property
    def forwarded(self) -> bool:
        """DuckDuckGo rewrites the sender as name_at_site.com_alias@duck.com. The receiver then verifies
        duck.com, which says nothing about the real sender."""
        return self.from_domain == "duck.com" and "_at_" in self.from_addr

    @property
    def sender_domain(self) -> str:
        """The real sender's domain, decoded for forwarded mail."""
        found = re.search(r"_at_([a-z0-9.-]+\.[a-z]{2,})(?=_)", self.from_addr) if self.forwarded else None
        return found.group(1) if found else self.from_domain

    @property
    def verified(self) -> bool:
        """The receiver confirmed that this really comes from the domain it shows."""
        if self.forwarded or self.dmarc == "fail":
            return False
        return self.dmarc == "pass" or owned(self.from_domain) in {owned(d) for d in self.signed_by}

    @property
    def who(self) -> str:
        """What a Safe or Block decision attaches to: a company's domain, but the full address at public mail services."""
        domain = owned(self.from_domain)
        return self.from_addr if self.from_domain in FREE_MAIL or domain in FREE_MAIL else domain


def _identity(message: EmailMessage) -> tuple[str, list[str]]:
    """Reads only the receiving server's own Authentication-Results header.

    Each server adds its header on top, so the receiver's is the first. Any below came with the email,
    and a sender can write "dmarc=pass" there."""
    headers = [str(h) for h in message.get_all("Authentication-Results") or []]
    if not headers:
        return "none", []
    server = (headers[0].split(";", 1)[0].split() or [""])[0].lower()
    if not any(server == r or server.endswith("." + r) for r in RECEIVERS):
        return "none", []
    header = headers[0]
    while (bare := re.sub(r"\([^()]*\)|\"[^\"]*\"", " ", header)) != header:      # comments and quotes may say anything
        header = bare
    results = header.split(";")[1:]
    dmarc, signed = "none", []
    for part in results:
        method = re.match(r"\s*(dmarc|dkim)=(\w+)", part, re.I)
        if not method:
            continue
        value = method.group(2).lower()
        if method.group(1).lower() == "dmarc":
            dmarc = value if value in {"pass", "fail"} else "fail" if value == "permerror" else "none"
        elif value == "pass" and (d := re.search(r"header\.(?:d=|i=[^\s@]*@)([\w.-]+)", part, re.I)):
            signed.append(d.group(1).lower())
    return dmarc, signed


def _bodies(message: EmailMessage) -> tuple[str, str]:
    plain = html = ""
    for part in message.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        kind = part.get_content_type()
        if kind not in {"text/plain", "text/html"}:
            continue
        try:
            content = part.get_content()
        except (LookupError, ValueError):
            content = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if kind == "text/plain":
            plain = plain or content
        else:
            html = html or content
    return plain, html


def bodies(raw: bytes) -> tuple[str, str]:
    """The plain and the HTML version of a raw email."""
    return _bodies(email.message_from_bytes(raw, policy=policy.default))  # type: ignore[arg-type]


def _read_html(html: str) -> tuple[str, list[Link]]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    links = [Link(text=a.get_text(" ", strip=True)[:200], href=a["href"].strip()[:2000])
             for a in soup.find_all("a", href=True) if a["href"].strip().lower().startswith("http")]
    return soup.get_text(" ", strip=True), links


def _date(value: object) -> datetime:
    try:
        date = parsedate_to_datetime(str(value))
    except (TypeError, ValueError):
        return datetime.now(UTC)
    return date if date.tzinfo else date.replace(tzinfo=UTC)


def _address(message: EmailMessage, header: str) -> tuple[str, str]:
    name, address = parseaddr(str(message.get(header, "")))
    return " ".join(name.split()), address.strip().lower()


def read(raw: bytes, mail_id: str) -> Mail:
    message: EmailMessage = email.message_from_bytes(raw, policy=policy.default)  # type: ignore[assignment]
    plain, html = _bodies(message)
    html_text, links = _read_html(html) if html else ("", [])
    if not html:
        links = [Link(text=u, href=u) for u in re.findall(r"https?://[^\s<>\"')]+", plain)]
    # The two versions can differ, and the reader sees the HTML one, so both are checked.
    text = re.sub(r"\s+", " ", f"{html_text} {plain}" if html_text[:200] != plain[:200] else html_text).strip()
    name, address = _address(message, "From")
    dmarc, signed = _identity(message)
    return Mail(
        id=mail_id, received_at=_date(message.get("Date")), from_name=name, from_addr=address,
        reply_to=_address(message, "Reply-To")[1], subject=" ".join(str(message.get("Subject", "")).split()),
        text=text[:MAX_TEXT], links=links[:80],
        attachments=[p.get_filename() or "unnamed" for p in message.walk() if p.get_content_disposition() == "attachment"
                     or (p.get_filename() and not p.get_content_type().startswith("image/"))],
        bulk=message.get("List-Unsubscribe") is not None, dmarc=dmarc, signed_by=signed)
