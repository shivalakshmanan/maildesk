"""The reading pages: private, safe with strangers' text, and a report that says what you did."""
import json

import pytest
from fastapi.testclient import TestClient

from maildesk import auth, issue
from maildesk.web import create_app
from tests.week import SUNDAY, cards, date, eml, grader, inbox, reading_desk

ORIGIN = {"Origin": "https://desk.example"}


@pytest.fixture
def site():
    evil = eml("Longform Club", "club@longform.example", "Odd", cards([
        ("<img src=x onerror=alert(1)> architecture of traps", "https://longform.example/trap", "<script>alert(2)</script> nothing")]),
        date(1)).replace(b"<img src=x onerror=alert(1)>", b"&lt;img src=x onerror=alert(1)&gt;").replace(
            b"<script>alert(2)</script>", b"&lt;script&gt;alert(2)&lt;/script&gt;")
    d = reading_desk(inbox() + [evil])
    d.issue = issue.make(d, SUNDAY, grader(d))
    d.client = TestClient(create_app(d.settings, d.store), base_url="https://desk.example", follow_redirects=False)
    d.client.cookies.set("maildesk", auth.open_session(d.store))
    return d


def story(d, title):
    return d.store.one("SELECT * FROM stories WHERE title LIKE ?", title + "%")


def mark(d, s, name, **more):
    return d.client.post("/mark", content=json.dumps({"story": s["id"], "mark": name, **more}), headers=ORIGIN | {
        "Content-Type": "application/json"})


def test_everything_needs_a_session(site):
    s = story(site, "On patience")
    site.client.cookies.clear()
    for path in ("/", "/issue/1", "/issue/1/all", "/issue/1/report", "/issue/1/report.txt", f"/read/{s['id']}", f"/go/{s['id']}",
                 "/archive", "/saved"):
        reply = site.client.get(path)
        assert reply.status_code == 303 and reply.headers["location"] == "/signin", path
    assert mark(site, s, "more").headers["location"] == "/signin" and not site.store.all("SELECT 1 FROM marks")


@pytest.mark.parametrize("path", ["/", "/issue/1", "/issue/1/all", "/issue/1/report", "/archive", "/archive?q=octopus", "/saved"])
def test_pages_open_and_strangers_text_stays_text(site, path):
    reply = site.client.get(path)
    assert reply.status_code == 200 and "<img src=x" not in reply.text and "<script>alert" not in reply.text
    assert " style=" not in reply.text and "onclick" not in reply.text          # the content policy would block them


def test_paywall_label_comes_from_your_list(site):
    page = site.client.get("/issue/1").text
    assert page.count("Likely behind a paywall") == 1


def test_a_link_opens_exactly_as_sent_and_is_remembered(site):
    s = story(site, "Why small AI")
    reply = site.client.get(f"/go/{s['id']}")
    assert reply.status_code == 303 and reply.headers["location"] == "https://machines.example/small?u=reader-7"
    assert site.store.one("SELECT mark FROM marks WHERE story=?", s["id"])[0] == "opened"
    site.store.run("UPDATE stories SET open_url='javascript:alert(1)' WHERE id=?", s["id"])
    assert site.client.get(f"/go/{s['id']}").status_code == 404 and site.client.get("/go/nothing").status_code == 404


def test_reading_time_adds_up_and_is_bounded(site):
    s = story(site, "On patience")
    assert "The committee met twice" in site.client.get(f"/read/{s['id']}").text
    for seconds in (15, 15, 9999, -5):
        assert mark(site, s, "opened", seconds=seconds).status_code == 200
    assert site.store.one("SELECT seconds FROM marks WHERE mark='opened'")[0] == 90
    assert mark(site, s, "nonsense").status_code == 400 and mark(site, {"id": "x"}, "more").status_code == 400
    assert mark(site, s, "opened", seconds="5").status_code == 400


def test_marks_exclude_each_other_and_can_be_undone(site):
    s = story(site, "On patience")
    for name in ("more", "save", "less"):
        mark(site, s, name)
    assert {r[0] for r in site.store.all("SELECT mark FROM marks")} == {"save", "less"}
    mark(site, s, "save", on=False)
    assert {r[0] for r in site.store.all("SELECT mark FROM marks")} == {"less"}


def test_the_report_says_what_you_did_and_holds_no_links(site):
    mark(site, story(site, "On patience"), "opened", seconds=60)
    mark(site, story(site, "On patience"), "finished")
    mark(site, story(site, "On patience"), "more")
    mark(site, story(site, "How a village"), "paywall")
    mark(site, story(site, "What the octopus"), "save")
    site.client.post("/issue/1/verdict", data={"verdict": "partly", "comment": "More  on\nbuildings"}, headers=ORIGIN)
    text = site.client.get("/issue/1/report.txt").text
    for part in ("partly worth my time", "My note: More on buildings", "worth it 1", "finished 1", "WORTH IT, finished, 1 min",
                 "PAYWALL at magazine.example", "ALSO OPENED OR SAVED", "What the octopus knows"):
        assert part in text, part
    assert "http" not in text and "reader-7" not in text


def test_an_empty_site_still_opens_on_the_mail_check():
    d = reading_desk()
    client = TestClient(create_app(d.settings, d.store), base_url="https://desk.example", follow_redirects=False)
    client.cookies.set("maildesk", auth.open_session(d.store))
    assert client.get("/").headers["location"] == "/check"
    assert client.get("/archive").status_code == 200 and client.get("/saved").status_code == 200
    assert client.get("/issue/9").status_code == 404 and client.get("/issue/9/report").status_code == 404
