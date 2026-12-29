import imaplib

import pytest

from maildesk import mailbox
from maildesk.config import Account


class Imap:
    """A pretend mail server that hangs up after a set number of fetches."""
    drops, calls, fetched = [], [], []

    def __init__(self, host, timeout):
        self.left = Imap.drops.pop(0) if Imap.drops else 99

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, password):
        pass

    def select(self, folder, readonly=False):
        Imap.calls.append(readonly)
        return "OK", [b"3"]

    def response(self, code):
        return code, [b"77"]

    def uid(self, command, *args):
        if command == "SEARCH":
            return "OK", [b"1 2 3"]
        Imap.calls.append(args[1])
        if self.left == 0:
            raise imaplib.IMAP4.abort("bye")
        self.left -= 1
        Imap.fetched.append(args[0])
        return "OK", [(b"x", b"raw " + args[0]), b")"]


@pytest.fixture
def account(monkeypatch):
    monkeypatch.setattr(imaplib, "IMAP4_SSL", Imap)
    monkeypatch.setattr(mailbox, "PAUSE", 0)
    monkeypatch.setenv("U", "u")
    monkeypatch.setenv("P", "p")
    Imap.drops, Imap.calls, Imap.fetched = [], [], []
    return Account(name="box", host="h", user_env="U", password_env="P")


def test_carries_on_after_the_server_hangs_up(account):
    Imap.drops = [1, 1]
    assert [i for i, _ in mailbox.new_mail(account, 2, lambda i: False)] == ["box:77:1", "box:77:2", "box:77:3"]
    assert Imap.fetched == [b"1", b"2", b"3"]


def test_gives_up_when_it_keeps_failing(account):
    Imap.drops = [0] * 9
    with pytest.raises(imaplib.IMAP4.abort):
        list(mailbox.new_mail(account, 2, lambda i: False))


def test_only_new_mail_is_fetched_and_nothing_is_changed(account):
    assert [i for i, _ in mailbox.new_mail(account, 2, lambda i: i.endswith(":2"))] == ["box:77:1", "box:77:3"]
    assert Imap.calls == [True, "(BODY.PEEK[])", "(BODY.PEEK[])"]
