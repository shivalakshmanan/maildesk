"""Invented newsletters in the layouts the splitter must handle. No real mail or real publisher content."""

import base64

LOREM = (
    "The committee met twice before the rains and agreed on very little, which is how most useful things begin. "
    "What followed was slower than anyone had promised and cheaper than anyone had feared. "
)


def track(url: str) -> str:
    return "https://click.example-mail.com/f/a/" + base64.urlsafe_b64encode(url.encode()).decode().rstrip("=") + "/x"


def briefing(titles: list[str]) -> str:
    """A daily news briefing: nested tables, tracked links, a phone-only duplicate headline, a footer."""
    rows = "".join(
        f"""<tr><td><table><tr><td style="font-size:0px"><a href="{track("https://news.example/" + str(i))}?utm_source=x">
      <img src="https://img.example/{i}.jpg" width="600"></a></td></tr>
      <tr><td><a href="{track("https://news.example/2026/" + t.lower().replace(" ", "-"))}" style="font-size:22px"><b>{t}</b></a></td></tr>
      <tr style="display:none"><td><a href="https://m.example/{i}">{t}</a></td></tr>
      <tr><td style="font-size:16px">A short summary that says why story number {i} matters to readers today.</td></tr>
      </table></td></tr>"""
        for i, t in enumerate(titles)
    )
    return f"""<html><head><title>x</title></head><body><div style="display:none">Preview text nobody should see</div>
      <table><tr><td><a href="https://news.example">The Daily Example</a></td></tr>{rows}
      <tr><td>Advertisement</td></tr><tr><td><a href="https://shop.example/a">Buy this wonderful mattress for your home</a></td></tr>
      <tr><td><h2><a href="https://news.example/2026/last-word">And finally, one last word</a></h2></td></tr>
      <tr><td>The closing item, kept after the advert.</td></tr>
      <tr><td>You received this email because you signed up. <a href="https://news.example/u">Unsubscribe</a></td></tr>
      <tr><td>1 Example Street, Exampleville</td></tr></table></body></html>"""


def essay() -> str:
    """A full-text letter with subheadings and links inside the prose."""
    para = "".join(f"<p>Point {i}. {LOREM * 2} See <a href='https://ref.example/{i}'>this note</a>.</p>" for i in range(4))
    return f"""<body><h1><a href="https://letters.example/p/patience">On patience and cheap stocks</a></h1>{para}
      <h2>What the market missed</h2>{para}<h2>Where I could be wrong</h2>{para}
      <a href="https://letters.example/like">Like</a><p><a href="https://letters.example/u">Unsubscribe</a></p></body>"""


def roundup() -> str:
    """Bold unlinked headings, each with its own paragraph and a source link inside the text."""
    return (
        "<body>"
        + "".join(
            f"<p><strong>{t}</strong></p><p>{LOREM} {LOREM} (<a href='https://src.example/{i}'>source</a>)</p>"
            for i, t in enumerate(
                [
                    "Ferries return to the northern route",
                    "A court pauses the harbour sale",
                    "Rain delays the long harvest again",
                    "Why bridges are getting shorter",
                    "The library that never closes",
                ]
            )
        )
        + "<p>Unsubscribe here</p></body>"
    )


def cards() -> str:
    """Unlinked headline, blurb, then a "Read more" button."""
    return (
        "<body>"
        + "".join(
            f"<div><h3>{t}</h3><p>Prices and approvals moved this week in this city.</p>"
            f"<a href='https://homes.example/{i}?utm_medium=email'>Read more</a></div>"
            for i, t in enumerate(
                ["Office rents climb in the west", "New housing rules for the coast", "Two towers approved after appeal"]
            )
        )
        + "</body>"
    )


def eml(name: str, addr: str, subject: str, html: str, date: str, extra: str = "") -> bytes:
    return (
        f'From: "{name}" <{addr}>\nTo: me@example.com\nSubject: {subject}\nDate: {date}\n'
        f"Message-ID: <{abs(hash((subject, date)))}@example.com>\nList-Unsubscribe: <https://example.com/u>\n"
        f"Authentication-Results: mx.google.com; spf=pass; dkim=pass; dmarc=pass\n{extra}"
        f"MIME-Version: 1.0\nContent-Type: text/html; charset=utf-8\n\n{html}"
    ).encode()
