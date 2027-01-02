"""The pages you read: this week's issue, the reader, the archive, and the report at the end."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from .config import Settings
from .domains import host_of, owned
from .store import Store, stamp

MARKS = {"opened", "finished", "more", "less", "skip", "paywall", "broken", "save"}
EITHER = ({"more", "less", "skip"}, {"paywall", "broken"})       # one of each at most
VOICES = {"news": "vN", "investments": "vI", "investing": "vI", "tech": "vT", "real estate": "vR", "stories": "vS", "books": "vB"}
SHOWN = 6                                   # per sender before "show all"


def _day(issue) -> str:
    day = date.fromisoformat(issue["day"])
    return f"{day:%a} {day.day} {day:%b %Y}"


class Shelf:
    """Reads stories together with what you did with them."""

    def __init__(self, store: Store, paywalled: list[str]):
        self.store, self.paywalled = store, {owned(h) for h in paywalled}

    def stories(self, where: str, *args) -> list[dict]:
        rows = self.store.all(f"SELECT s.*, i.day FROM stories s JOIN issues i ON i.id=s.issue WHERE {where}", *args)  # noqa: S608
        marks: dict[str, dict[str, int]] = defaultdict(dict)
        for m in self.store.all("SELECT * FROM marks"):
            marks[m["story"]][m["mark"]] = m["seconds"]
        out = []
        for r in rows:
            s = dict(r)
            s["marks"], s["body"] = marks.get(s["id"], {}), json.loads(s["body"] or "[]")
            s["here"] = bool(s["body"])
            if s["here"] and s["body"][0][1].strip().lower() == s["title"].strip().lower():
                s["body"] = s["body"][1:]
            s["paywalled"] = not s["here"] and owned(host_of(s["url"])) in self.paywalled
            s["href"] = f"/read/{s['id']}" if s["here"] else f"/go/{s['id']}"
            s["voice"] = VOICES.get(s["section"].lower(), "vT")
            out.append(s)
        return out

    def issue(self, number: int | None = None):
        if number is None:
            return self.store.one("SELECT * FROM issues ORDER BY day DESC LIMIT 1")
        return self.store.one("SELECT * FROM issues WHERE id=?", number)

    def mark(self, story: str, mark: str, on: bool = True, seconds: int = 0) -> None:
        if not on:
            self.store.run("DELETE FROM marks WHERE story=? AND mark=?", story, mark)
            return
        for group in EITHER:
            for other in group - {mark} if mark in group else ():
                self.store.run("DELETE FROM marks WHERE story=? AND mark=?", story, other)
        self.store.run("INSERT INTO marks VALUES(?,?,?,?) ON CONFLICT(story,mark) DO UPDATE SET "
                       "seconds=min(seconds+excluded.seconds,7200)", story, mark, stamp(), seconds)


# ---------- the report ----------

WORDS = {"more": "WORTH IT", "less": "NOT FOR ME", "skip": "DID NOT READ"}
VERDICTS = {"yes": "worth my time", "partly": "partly worth my time", "no": "not worth my time"}


def _did(s: dict) -> str:
    done = [w for m, w in WORDS.items() if m in s["marks"]] or ["no mark"]
    done.append("finished" if "finished" in s["marks"] else "opened" if "opened" in s["marks"] else "not opened")
    if seconds := s["marks"].get("opened", 0):
        done.append(f"{round(seconds / 60) or 'under 1'} min on the page, {s['minutes']} expected")
    wall = f"PAYWALL at {host_of(s['url']) or 'unknown site'}"
    done += [w for m, w in (("paywall", wall), ("broken", "BROKEN LINK"), ("save", "saved")) if m in s["marks"]]
    return ", ".join(done)


def report(issue, stories: list[dict], title: str) -> str:
    """Plain text to paste wherever you discuss the site. It holds no links: those can identify you."""
    picks = [s for s in stories if s["place"] in {"pick", "surprise"}]
    lines = [s for s in stories if s["place"] == "line"]
    rest = [s for s in stories if s["place"] == "more" and s["marks"]]

    def count(items: list[dict], *marks: str) -> int:
        return sum(any(m in s["marks"] for m in marks) for s in items)
    minutes = sum(s["marks"].get("opened", 0) for s in stories) / 60
    out = [f"{title.upper()} READING REPORT, issue {issue['id']}, {_day(issue)}",
           f"Overall: {VERDICTS.get(issue['verdict'], 'not answered')}"]
    if issue["comment"]:
        out.append(f"My note: {issue['comment']}")
    out += [f"Picks: {len(picks)}. Opened {count(picks, 'opened')}, finished {count(picks, 'finished')}, "
            f"worth it {count(picks, 'more')}, not for me {count(picks, 'less')}, "
            f"paywall {count(picks, 'paywall')}, broken {count(picks, 'broken')}.",
            f"News lines: {len(lines)}, opened {count(lines, 'opened')}. Opened beyond the front page: {count(rest, 'opened')}.",
            f"Time in the reader: {round(minutes)} min. Time on other sites is not measured.", "", "PICKS"]
    for n, s in enumerate(picks, 1):
        parts = json.loads(s["parts"])
        out += [f"{n}. {s['title']}", f"   {_did(s)}",
                f"   {s['source']}, {s['topic']}, {s['region'] or 'no region'}, "
                f"{'surprise, ' if s['place'] == 'surprise' else ''}score {round(s['score'])} ("
                + ", ".join(f"{k} {round(v)}" for k, v in parts.items()) + ")"]
    for name, items in (("NEWS LINES OPENED", [s for s in lines if s["marks"]]), ("ALSO OPENED OR SAVED", rest)):
        if items:
            out += ["", name] + [f"- {s['title']} ({s['source']}, {s['topic']}): {_did(s)}" for s in items]
    if notes := json.loads(issue["notes"] or "[]"):
        out += ["", "ABOUT THIS ISSUE"] + [f"- {n}" for n in notes]
    return "\n".join(out)


# ---------- the pages ----------

def add_pages(app: FastAPI, pages: Jinja2Templates, settings: Settings, store: Store) -> None:
    shelf, title = Shelf(store, settings.reading.paywalled), settings.reading.title
    pages.env.filters["day"] = _day
    pages.env.globals["paper"] = title
    missing = "That page is not here."

    def page(request: Request, name: str, **more) -> Response:
        return pages.TemplateResponse(request, f"reading/{name}.html", {"here": name, "latest": shelf.issue(), **more})

    def show(request: Request, issue) -> Response:
        front = shelf.stories("s.issue=? AND s.place<>'more' ORDER BY s.rank", issue["id"])
        return page(request, "issue", issue=issue, notes=json.loads(issue["notes"] or "[]"),
                    picks=[s for s in front if s["place"] == "pick"], lines=[s for s in front if s["place"] == "line"],
                    surprise=next((s for s in front if s["place"] == "surprise"), None),
                    more=store.one("SELECT count(*) FROM stories WHERE issue=? AND place='more'", issue["id"])[0])

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        issue = shelf.issue()
        return show(request, issue) if issue else RedirectResponse("/check", 303)

    @app.get("/issue/{number}", response_class=HTMLResponse)
    def one_issue(request: Request, number: int):
        issue = shelf.issue(number)
        return show(request, issue) if issue else PlainTextResponse(missing, 404)

    @app.get("/issue/{number}/all", response_class=HTMLResponse)
    def everything(request: Request, number: int):
        issue = shelf.issue(number)
        if not issue:
            return PlainTextResponse(missing, 404)
        sections: dict[str, dict[str, list[dict]]] = {name: defaultdict(list) for name in settings.reading.sections}
        for s in shelf.stories("s.issue=? ORDER BY s.rank", number):
            sections.setdefault(s["section"], defaultdict(list))[s["source"]].append(s)
        return page(request, "all", issue=issue, sections={k: v for k, v in sections.items() if v}, shown=SHOWN, voices=VOICES)

    @app.get("/issue/{number}/report", response_class=HTMLResponse)
    def report_page(request: Request, number: int):
        issue = shelf.issue(number)
        if not issue:
            return PlainTextResponse(missing, 404)
        stories = shelf.stories("s.issue=? ORDER BY s.rank", number)
        return page(request, "report", issue=issue, picks=[s for s in stories if s["place"] in {"pick", "surprise"}],
                    text=report(issue, stories, title))

    @app.get("/issue/{number}/report.txt")
    def report_text(number: int):
        issue = shelf.issue(number)
        text = report(issue, shelf.stories("s.issue=? ORDER BY s.rank", number), title) if issue else missing
        return PlainTextResponse(text, 200 if issue else 404)

    @app.post("/issue/{number}/verdict")
    def verdict(number: int, verdict: str = Form(""), comment: str = Form("")):
        store.run("UPDATE issues SET verdict=?, comment=? WHERE id=?", verdict if verdict in VERDICTS else None,
                  " ".join(comment.split())[:2000], number)
        return JSONResponse({"ok": True})

    @app.get("/read/{story}", response_class=HTMLResponse)
    def read_here(request: Request, story: str):
        found = shelf.stories("s.id=?", story)
        if not found or not found[0]["here"]:
            return PlainTextResponse(missing, 404)
        s = found[0]
        shelf.mark(story, "opened")
        run = [x for x in request.query_params.get("run", "").split(",") if x.isalnum()][:12]
        rest = run[run.index(story) + 1:] if story in run else []
        after = shelf.stories("s.id=?", rest[0]) if rest else []
        return page(request, "read", s=s, next=after[0] if after and after[0]["here"] else None, run=",".join(run))

    @app.get("/go/{story}")
    def go(story: str):
        """Notes that you opened it, then sends you to the address exactly as the newsletter gave it."""
        row = store.one("SELECT open_url FROM stories WHERE id=?", story)
        if not row or not (row["open_url"] or "").startswith(("https://", "http://")):
            return PlainTextResponse(missing, 404)
        shelf.mark(story, "opened")
        return RedirectResponse(row["open_url"], 303)

    @app.post("/mark")
    def mark(body: dict):
        story, name, seconds = str(body.get("story")), body.get("mark"), body.get("seconds", 0)
        if name not in MARKS or not isinstance(seconds, int) or not store.one("SELECT 1 FROM stories WHERE id=?", story):
            return JSONResponse({"error": "Not saved."}, 400)
        shelf.mark(story, name, body.get("on", True) is True, max(0, min(seconds, 60)))
        return {"ok": True}

    @app.get("/archive", response_class=HTMLResponse)
    def archive(request: Request, q: str = ""):
        q = q.strip()[:80]
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        found = shelf.stories("(s.title LIKE ? ESCAPE '\\' OR s.blurb LIKE ? ESCAPE '\\' OR s.source LIKE ? ESCAPE '\\' OR "
                              "s.topic LIKE ? ESCAPE '\\') ORDER BY i.day DESC, s.rank LIMIT 60", *[like] * 4) if q else []
        issues = [dict(r) for r in store.all("SELECT * FROM issues ORDER BY day DESC")]
        tops = {r["issue"]: dict(r) for r in store.all(
            "SELECT issue,title,topic,min(rank) FROM stories WHERE place='pick' GROUP BY issue")}
        return page(request, "archive", issues=issues, tops=tops, found=found, q=q)

    @app.get("/saved", response_class=HTMLResponse)
    def saved(request: Request):
        return page(request, "saved", found=shelf.stories(
            "s.id IN (SELECT story FROM marks WHERE mark='save') ORDER BY i.day DESC, s.rank"))
