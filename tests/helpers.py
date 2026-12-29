"""A desk with nothing real behind it."""
from maildesk.check import Desk
from maildesk.config import AI, Account, Settings
from maildesk.drill import BRANDS, CASES, build
from maildesk.judge import Judge, Verdict
from maildesk.store import Store


class FakeAI:
    """Answers with a fixed verdict, or fails."""
    def __init__(self, verdict="suspicious", reason="something is off", error=None):
        self.answer, self.error, self.asked = Verdict(verdict=verdict, reason=reason), error, []

    def ask(self, settings, system, user):
        self.asked.append(user)
        if self.error:
            raise self.error
        return self.answer.model_dump_json(), 1000, 200


def desk(inbox: dict[str, list[dict] | Exception], ai: FakeAI | None = None, cap: float = 2.0, delivered=True) -> Desk:
    """inbox: account name -> cases, or the error that reading it raises. Sent messages land in desk.sent."""
    settings = Settings(timezone="Europe/London", site_url="https://desk.example", protected_brands=BRANDS,
                        ai=AI(monthly_cap_usd=cap),
                        accounts=[Account(name=n, host="h", user_env="U", password_env="P") for n in inbox])
    store, ai = Store(":memory:"), ai or FakeAI()

    def new_mail(account, days, seen):
        cases = inbox[account.name]
        if isinstance(cases, Exception):
            raise cases
        for i, case in enumerate(cases):
            if not seen(f"{account.name}:1:{i}"):
                yield f"{account.name}:1:{i}", build(case)

    sent: list[tuple[str, str]] = []

    def send(kind, text):
        sent.append((kind, text))
        return result.delivered

    result = Desk(settings, store, Judge(settings.ai, store.spent, store.record_cost, lambda: ai), send, new_mail,
                  lambda account: ({}, {}))
    result.sent, result.ai, result.inbox, result.delivered = sent, ai, inbox, delivered
    return result


def case(group: str, name: str) -> dict:
    return next(c for c in CASES[group] if c["id"] == name)

