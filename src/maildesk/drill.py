"""A fire drill: invented attacks and ordinary emails go through the real rules and, on request, the real AI."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import yaml

from .judge import Judge, Unavailable
from .mail import read
from .threat import Assessment, Context, assess

CASES = yaml.safe_load((Path(__file__).parent / "drill.yaml").read_text(encoding="utf-8"))
BRANDS = {"paypal": ["paypal.com"], "amazon": ["amazon.com", "amazon.in"], "microsoft": ["microsoft.com"], "dhl": ["dhl.com"],
          "netflix": ["netflix.com"], "rawbank": ["rawbank.com"], "equity": ["equitybcdc.cd"], "sbi": ["sbi.co.in"],
          "icici": ["icicibank.com"]}


def build(case: dict) -> bytes:
    """One invented email, as a mailbox would hand it over."""
    m = EmailMessage()
    domain = case["from"].rsplit("@", 1)[-1]
    m["Authentication-Results"] = "mx.google.com; " + {
        "pass": f"dkim=pass header.i=@{domain}; spf=pass; dmarc=pass (p=NONE) header.from={domain}",
        "dkim": f"dkim=pass header.i=@{domain}", "none": "spf=none", "fail": "spf=fail; dmarc=fail"}[case.get("auth", "pass")]
    m["From"] = f'"{case.get("name", "")}" <{case["from"]}>'
    m["To"] = "me@home.example"
    m["Subject"] = case.get("subject", "Hello")
    m["Date"] = datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S +0000")
    if case.get("reply_to"):
        m["Reply-To"] = case["reply_to"]
    if case.get("bulk"):
        m["List-Unsubscribe"] = "<https://example.com/u>"
    link = f'<p><a href="{case["link"][1]}">{case["link"][0]}</a></p>' if case.get("link") else ""
    m.set_content(case.get("text", "Text"))
    m.add_alternative(f"<p>{case.get('text', 'Text')}</p>{link}", subtype="html")
    for name in case.get("files", []):
        m.add_attachment(b"x", maintype="application", subtype="octet-stream", filename=name)
    return m.as_bytes()


def rules_say(case: dict) -> Assessment:
    today = datetime.now(UTC).date()
    first = today - timedelta(days=case["seen_days"]) if case.get("seen_days") else None
    registered = today - timedelta(days=case["days"]) if case.get("days") else None
    return assess(read(build(case), "drill:1:1"), Context(
        brands=BRANDS, first_seen=lambda a: first, replied_to=lambda a: bool(case.get("known")),
        contact_named=lambda n: {case["contact"]} if case.get("contact") else set(), registered=lambda d: registered))


def drill(judge: Judge) -> str:
    """The scoreboard with the real AI. Costs a few cents."""
    right, wrong, unanswered, before = {"attacks": 0, "safe": 0}, {"attacks": [], "safe": []}, 0, judge.spent()
    for group, cases in CASES.items():
        for case in cases:
            found = rules_say(case)
            flagged = found.result == "bad" or found.always_show
            if found.result == "unclear" and not flagged:
                try:
                    flagged = judge.ask(read(build(case), "drill:1:1"), found.reasons).verdict != "safe"
                except Unavailable:
                    unanswered += 1
                    continue
            if flagged != (group == "attacks"):
                wrong[group].append(case["id"])
            else:
                right[group] += 1
    lines = [f"Attacks caught: {right['attacks']} of {len(CASES['attacks'])}",
             f"Ordinary emails left alone: {right['safe']} of {len(CASES['safe'])}",
             f"Not answered by the AI, so not proven either way: {unanswered}", f"Cost: ${judge.spent() - before:.2f}"]
    if wrong["attacks"] or wrong["safe"]:
        lines.append("Wrong: " + ", ".join(wrong["attacks"] + wrong["safe"]))
    return "\n".join(lines)
