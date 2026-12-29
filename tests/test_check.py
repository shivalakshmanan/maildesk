from datetime import datetime, timedelta

import pytest

from maildesk import check, worker
from maildesk.message import tame
from maildesk.store import TRUST_LAPSES, now, stamp
from tests.helpers import FakeAI, case, desk

BAD = case("attacks", "paypal-lookalike")
FORGED = case("attacks", "known-sender-forged")
PLAIN = case("safe", "stranger-plain")
SENDER = case("safe", "newsletter-new")


def test_clean_mail_still_gets_one_line():
    d = desk({"gmail": [PLAIN]}, FakeAI("safe"))
    check.full_check(d, "s1")
    assert d.sent[0][1].startswith("✅ Mail check") and "nothing suspicious in 1 new email." in d.sent[0][1]


def test_warning_names_the_sender_and_cannot_be_tapped():
    d = desk({"gmail": [BAD, PLAIN]}, FakeAI("safe"))
    check.full_check(d, "s1")
    text = d.sent[0][1]
    assert "1 to be careful with, out of 2" in text and "paypa1[.]com" in text and "paypa1.com" not in text
    assert "https://desk.example/check" in text


def test_nothing_is_told_twice_or_asked_twice():
    d = desk({"gmail": [BAD, FORGED]})
    check.full_check(d, "s1")
    check.full_check(d, "s2")
    assert len(d.ai.asked) == 1 and "nothing suspicious in 0 new emails" in d.sent[1][1]


def test_undelivered_warning_is_repeated_next_time():
    d = desk({"gmail": [BAD]}, delivered=False)
    assert not check.full_check(d, "s1", final=False)
    check.full_check(d, "s1", final=True)
    d.delivered = True
    check.full_check(d, "s2")
    assert "paypa1[.]com" in d.sent[-1][1]


def test_failed_mailbox_is_retried_then_reported():
    d = desk({"gmail": [PLAIN], "yahoo": OSError("down")}, FakeAI("safe"))
    assert not check.full_check(d, "s1", final=False) and d.sent == []
    check.full_check(d, "s1", final=True)
    assert "Could not read yahoo" in d.sent[0][1] and "NOT checked" in d.sent[0][1]


def test_broken_email_is_shown_and_does_not_stop_the_check(monkeypatch):
    real = check.read
    monkeypatch.setattr(check, "read", lambda raw, i: real(raw, i) if b"Question" in raw else 1 / 0)
    d = desk({"gmail": [BAD, PLAIN]}, FakeAI("safe"))
    check.full_check(d, "s1")
    assert "unreadable email" in d.sent[0][1] and "out of 2" in d.sent[0][1]


def test_hourly_check_is_free_and_speaks_only_of_clear_cases():
    d = desk({"gmail": [BAD, FORGED, PLAIN]})
    check.hourly_check(d, "h1")
    assert [k for k, _ in d.sent] == ["urgent"] and d.ai.asked == []
    check.hourly_check(d, "h2")
    assert len(d.sent) == 1
    check.full_check(d, "s1")
    assert len(d.ai.asked) == 2 and "1 I already warned you about" in d.sent[1][1]


# ---------- the AI ----------

def test_ai_can_clear_doubt_but_not_changed_bank_details():
    d = desk({"gmail": [FORGED, case("attacks", "hacked-supplier-bank")]}, FakeAI("safe"))
    d.store.remember({}, {"marie@steelworks.example": "Marie Lunda"})
    check.full_check(d, "s1")
    assert "1 to be careful with, out of 2" in d.sent[0][1] and "confirm by phone" in d.sent[0][1]
    assert "1 odd-looking but cleared" in d.sent[0][1]


@pytest.mark.parametrize("kw", [dict(cap=0.0), dict(ai=FakeAI(error=TimeoutError()))])
def test_without_the_ai_real_doubt_is_shown_and_strangers_are_counted(kw):
    d = desk({"gmail": [FORGED, PLAIN]}, **kw)
    check.full_check(d, "s1")
    text = d.sent[0][1]
    assert "1 to be careful with, out of 2" in text and "not double-checked" in text
    assert "1 from first-time senders that the AI could not double-check" in text


def test_monthly_cap_is_never_crossed():
    many = [dict(FORGED, subject=f"n{i}") for i in range(30)]
    d = desk({"gmail": many}, cap=0.1)
    check.full_check(d, "s1")
    assert 0 < len(d.ai.asked) < 30 and d.store.spent() <= 0.1


def test_ai_sees_no_full_links():
    d = desk({"gmail": [dict(PLAIN, link=["Open", "https://shop.example/reset?token=SECRET"])]})
    check.full_check(d, "s1")
    assert "shop.example" in d.ai.asked[0] and "SECRET" not in d.ai.asked[0]


def test_a_stranger_gets_one_ai_look_only():
    d = desk({"gmail": [SENDER, dict(SENDER, subject="Issue two")]}, FakeAI("safe"))
    check.full_check(d, "s1")
    assert len(d.ai.asked) == 1


# ---------- your decisions ----------

def test_safe_list_needs_a_verified_sender_and_lapses():
    mail = case("attacks", "favour")
    d = desk({"gmail": [mail]})
    d.store.decide(mail["from"], "safe")
    check.full_check(d, "s1")
    assert d.ai.asked == []
    d.inbox["gmail"].append(dict(mail, auth="none"))
    check.full_check(d, "s2")
    assert len(d.ai.asked) == 1
    d.store.run("UPDATE rules SET last_mail=?", stamp(now() - TRUST_LAPSES - timedelta(days=1)))
    d.inbox["gmail"].append(mail)
    check.full_check(d, "s3")
    assert len(d.ai.asked) == 2


def test_blocked_sender_is_only_counted():
    d = desk({"gmail": [PLAIN]})
    d.store.decide("university.example", "block")
    check.full_check(d, "s1")
    assert "1 from senders you blocked" in d.sent[0][1] and "Question" not in d.sent[0][1]


def test_a_flagged_sender_does_not_become_known_by_waiting():
    d = desk({"gmail": [FORGED]})
    d.store.remember({FORGED["from"]: {"name": "M", "first_seen": now().date() - timedelta(days=60), "received": 1,
                                       "opened": 0}}, {})
    assert d.store.first_seen(FORGED["from"])
    check.full_check(d, "s1")
    assert d.store.first_seen(FORGED["from"]) is None


def test_safe_mail_leaves_no_trace_of_its_content():
    d = desk({"gmail": [case("safe", "real-amazon")]})
    d.store.remember({"ship@amazon.in": {"name": "Amazon", "first_seen": now().date() - timedelta(days=60), "received": 9,
                                         "opened": 1}}, {})
    check.full_check(d, "s1")
    row = d.store.one("SELECT * FROM mail")
    assert row["result"] == "safe" and row["subject"] is None and row["from_addr"] is None


def test_rehearsal_sends_nothing_and_reports_counts():
    d = desk({"gmail": [BAD, PLAIN]}, FakeAI("safe"))
    text = check.rehearse(d)
    assert d.sent == [] and "Emails: 2" in text and "1 malicious" in text and "paypa1" not in text
    check.full_check(d, "s1")
    assert "paypa1" not in d.sent[0][1]


# ---------- the schedule ----------

def at(d, clock):
    return datetime.fromisoformat(f"2027-03-01T{clock}").replace(tzinfo=d.settings.tz)


def test_schedule():
    d = desk({"gmail": []})
    assert worker.due(d, at(d, "06:00")) is None
    assert worker.due(d, at(d, "06:41"))[1] == "full 2027-03-01 06:40"
    assert worker.due(d, at(d, "08:30"))[0] == "full"              # the server was down at 06:40
    assert worker.step(d, at(d, "06:41")) == "full 2027-03-01 06:40"
    assert worker.due(d, at(d, "06:42")) is None                   # not twice, even after a restart
    assert worker.due(d, at(d, "08:30"))[0] == "hourly"
    assert worker.step(d, at(d, "08:30")) and worker.due(d, at(d, "08:59")) is None
    assert worker.due(d, at(d, "17:55")) is None                   # leaves room for 18:10
    assert worker.due(d, at(d, "18:10"))[1] == "full 2027-03-01 18:10"


def test_retries_stop_in_time_for_the_deadline():
    d = desk({"gmail": OSError("down")})
    assert worker.step(d, at(d, "06:41")) is None and d.sent == []
    assert worker.step(d, at(d, "06:56")) and "Could not read gmail" in d.sent[0][1]


def test_tame():
    assert tame("*Pay* now at http://evil.com/x") == "Pay now at http[:]//evil[.]com/x"
    assert tame("a\u202eb\nc") == "ab c" and len(tame("x" * 500)) == 80
