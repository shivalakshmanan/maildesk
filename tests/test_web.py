"""The site's locks. The passkey prompt itself needs a real browser and is checked by hand."""
import json

import pytest
from fastapi.testclient import TestClient

from maildesk import auth, check
from maildesk.web import create_app
from tests.helpers import case, desk

ORIGIN = {"Origin": "https://desk.example"}


@pytest.fixture
def site():
    d = desk({"gmail": [case("attacks", "paypal-lookalike"), case("attacks", "favour"), case("attacks", "known-sender-forged"),
                        dict(case("attacks", "known-sender-forged"), **{"from": "service@paypal.com"}, name="PayPal")]})
    check.full_check(d, "s1")
    d.client = TestClient(create_app(d.settings, d.store), base_url="https://desk.example", follow_redirects=False)
    return d


def sign_in(d):
    d.client.cookies.set("maildesk", auth.open_session(d.store))


def ids(d):
    return {r["from_addr"]: r["id"] for r in d.store.all("SELECT * FROM mail WHERE from_addr IS NOT NULL")}


@pytest.mark.parametrize("path", ["/", "/check", "/anything", "/openapi.json", "//check", "/signin/../check"])
def test_everything_is_private(site, path):
    reply = site.client.get(path)
    assert reply.status_code == 303 and reply.headers["location"] == "/signin" and "paypa1" not in reply.text


def test_changes_need_a_session_and_the_sites_own_origin(site):
    form = {"id": ids(site)["service@paypa1.com"], "decision": "block"}
    assert site.client.post("/check/mail", data=form, headers=ORIGIN).headers["location"] == "/signin"
    sign_in(site)
    assert site.client.post("/check/mail", data=form).status_code == 403
    assert site.client.post("/check/mail", data=form, headers={"Origin": "https://evil.example"}).status_code == 403
    assert site.store.all("SELECT * FROM rules") == []
    site.client.post("/check/mail", data=form, headers=ORIGIN)
    assert site.store.one("SELECT * FROM rules")["who"] == "paypa1.com"


def test_browsers_are_allowed_to_say_where_a_form_came_from(site):
    # With "no-referrer" a browser sends "Origin: null" and every button on the site is refused.
    assert site.client.get("/signin").headers["referrer-policy"] == "same-origin"


def test_what_strangers_write_cannot_run(site):
    site.store.run("UPDATE mail SET subject='<script>alert(1)</script>'")
    sign_in(site)
    page = site.client.get("/check")
    assert "<script>alert" not in page.text and "&lt;script&gt;" in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"] and page.headers["cache-control"] == "no-store"


def test_safe_is_remembered_only_for_a_verified_sender(site):
    sign_in(site)
    for addr in ("director.office98@gmail.com", "marie@steelworks.example"):
        site.client.post("/check/mail", data={"id": ids(site)[addr], "decision": "safe"}, headers=ORIGIN)
    assert [r["who"] for r in site.store.all("SELECT * FROM rules")] == ["director.office98@gmail.com"]
    assert "Alerte" not in site.client.get("/check").text


def test_a_forged_brand_cannot_get_the_real_one_blocked(site):
    sign_in(site)
    site.client.post("/check/mail", data={"id": ids(site)["service@paypal.com"], "decision": "block"}, headers=ORIGIN)
    assert site.store.all("SELECT * FROM rules") == []


def test_signing_out_ends_the_session_on_the_server(site):
    sign_in(site)
    token = site.client.cookies["maildesk"]
    site.client.post("/signout", headers=ORIGIN)
    assert not auth.signed_in(site.store, token)
    assert token not in json.dumps([tuple(r) for r in site.store.all("SELECT * FROM sessions")])


def test_codes_work_once_and_guessing_is_limited(site):
    code = auth.new_setup_code(site.store)
    begin = lambda c: site.client.post("/setup/begin", json={"code": c}, headers=ORIGIN)  # noqa: E731
    assert begin(code.lower().replace("-", " ")).status_code == 200
    assert begin(code).json()["error"] == "That code is wrong, used or expired."
    for _ in range(9):
        begin("nope")
    assert "Too many" in begin(auth.new_setup_code(site.store)).json()["error"]


def test_a_made_up_passkey_is_refused(site):
    site.client.post("/signin/begin", json={}, headers=ORIGIN)
    reply = site.client.post("/signin/finish", json={"id": "AAAA", "type": "public-key"}, headers=ORIGIN)
    assert reply.status_code == 400 and "maildesk" not in reply.cookies
