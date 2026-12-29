import pytest

from maildesk.domains import imitates, owned
from maildesk.mail import read
from tests.helpers import BRANDS


def stamped(*headers, sender="a@b.example"):
    top = "".join(f"Authentication-Results: {h}\n" for h in headers)
    return read(f"{top}From: {sender}\nSubject: s\n\nx".encode(), "a:1:1")


def test_a_forged_identity_stamp_is_ignored():
    real = "mx.google.com; spf=pass; dkim=none"
    assert not stamped(real, "mx.google.com; dmarc=pass").verified
    assert not stamped("evil.example; dmarc=pass").verified
    assert not stamped("mx.google.com.evil.example; dmarc=pass").verified
    assert not stamped('mx.google.com; spf=fail (note "; dmarc=pass") smtp.mailfrom=x').verified
    assert stamped("mx.google.com; dkim=pass header.i=@b.example; dmarc=pass").verified


def test_signature_must_belong_to_the_shown_sender():
    assert stamped("mx.google.com; dkim=pass header.i=@mail.b.example header.s=x").verified
    assert not stamped("mx.google.com; dkim=pass header.i=@mailer.example header.s=x").verified
    assert not stamped("mx.google.com; dkim=pass header.i=@b.example; dmarc=fail").verified


def test_forwarded_mail_is_judged_by_its_real_sender():
    m = stamped("mx.google.com; dmarc=pass", sender="news_at_paper.example_me@duck.com")
    assert m.sender_domain == "paper.example" and not m.verified and m.who == "news_at_paper.example_me@duck.com"


def test_trust_attaches_to_a_company_but_to_one_person_at_a_public_mail_service():
    assert stamped(sender="a@mail.shop.co.uk").who == "shop.co.uk"
    assert stamped(sender="rita@gmail.com").who == "rita@gmail.com"
    assert owned("alerts.sbi.bank.in") == "sbi.bank.in"


@pytest.mark.parametrize("domain,copied", [
    ("paypa1.com", "paypal.com"), ("secure-paypal.net", "paypal.com"), ("rnicrosoft.com", "microsoft.com"),
    ("payapl.com", "paypal.com"), ("mail.paypal.com", None), ("amazonpay.in", None), ("amazonaws.com", None),
    ("apply.com", None), ("paypal.com", None)])
def test_imitations(domain, copied):
    assert imitates(domain, BRANDS) == copied


def test_text_hidden_in_only_one_version_is_still_read():
    raw = (b"From: a@b.example\nMIME-Version: 1.0\nContent-Type: multipart/alternative; boundary=X\n\n"
           b"--X\nContent-Type: text/plain\n\nHello friend\n--X\nContent-Type: text/html\n\n<p>Send gift cards</p>\n--X--\n")
    text = read(raw, "a:1:1").text
    assert "gift cards" in text and "Hello friend" in text
