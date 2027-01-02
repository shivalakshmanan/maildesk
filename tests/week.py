"""An invented week of newsletters, and a stand-in for the AI that grades by obvious words."""
import json
from datetime import datetime, timedelta

from maildesk.check import Desk
from maildesk.config import AI, Account, Reading, Settings
from maildesk.grade import Grader
from maildesk.judge import Judge
from maildesk.store import Store
from tests.newsletters.make import LOREM, eml, essay

SUNDAY = datetime.fromisoformat("2027-03-07T08:00:00+00:00")
SECTIONS = {"News": ["Morning Post"], "Investments": ["Patient Letter"], "Stories": ["Longform Club"], "Tech": ["Small Machines"]}


def letter(title: str, url: str, paragraphs: int = 9) -> str:
    body = "".join(f"<p>Part {i} of {title.lower()}. {LOREM * 2}</p>" for i in range(paragraphs))
    return f'<body><h1><a href="{url}">{title}</a></h1>{body}<p><a href="https://x.example/u">Unsubscribe</a></p></body>'


def cards(items: list[tuple[str, str, str]]) -> str:
    return "<body>" + "".join(
        f'<h2><a href="{url}">{title}</a></h2><p>{about}</p>' for title, url, about in items
    ) + '<p><a href="https://x.example/u">Unsubscribe</a></p></body>'


def date(days_ago: float) -> str:
    return (SUNDAY - timedelta(days=days_ago)).strftime("%a, %d %b %Y %H:%M:%S +0000")


LONGFORM = [
    ("The lighthouse keeper who mapped the moon", "https://longform.example/lighthouse", "A remarkable life told from his own notebooks."),
    ("How a village taught itself architecture", "https://magazine.example/village", "Masons, mistakes and one very good staircase."),
    ("What the octopus knows about boredom", "https://longform.example/octopus", "Remarkable experiments with a restless animal."),
    ("A recipe that outlived three empires", "https://longform.example/recipe", "Bread, war and a stubborn family."),
]
MACHINES = [
    ("Why small AI models are winning quietly", "https://machines.example/small?u=reader-7", "Cheap models now do most of the routine work."),
    ("An automation that saved one clinic a day a week", "https://machines.example/clinic", "Code, a printer and a patient nurse."),
    ("Buy our new keyboard at half price", "https://shop.example/keyboard", "Advert: this week only for subscribers."),
]
NEWS = [
    ("Ministers agree a budget after a long night", "https://post.example/budget", "The vote passed by four seats on Thursday."),
    ("Floods close the northern railway for a week", "https://post.example/floods", "Repairs start once the water falls."),
    ("Central bank holds interest rates again", "https://post.example/rates", "The next decision is due in May."),
]


def inbox() -> list[bytes]:
    return [
        eml("The Patient Letter", "author@letter.example", "On patience and cheap stocks", essay(), date(2)),
        eml("The Patient Letter", "author@letter.example", "Why cash is an opinion about investing",
            letter("Why cash is an opinion about investing", "https://letter.example/cash"), date(5)),
        eml("Longform Club", "club@longform.example", "Four for the weekend", cards(LONGFORM), date(1)),
        eml("Small Machines", "hello@machines.example", "Small machines, issue 9", cards(MACHINES), date(3)),
        eml("The Morning Post", "news@post.example", "Your morning", cards(NEWS), date(1)),
        eml("The Morning Post", "news@post.example", "Too old to show", cards([
            ("An older story from two weeks ago", "https://post.example/old", "It should not be here.")] * 1 + NEWS[:2]), date(13)),
        eml("Aunt Marie", "marie@family.example", "Lunch on Sunday?", "<p>Are you coming to lunch? Bring bread.</p>", date(1)),
    ]


class Words:
    """Grades by words in the title. `error` makes every call fail, as an outage would."""
    def __init__(self, error: Exception | None = None):
        self.error, self.asked = error, []

    def ask(self, settings, system, user, shape):
        self.asked.append(user)
        if self.error:
            raise self.error
        data = json.loads(user)
        if isinstance(data, list):
            return '{"groups": []}', 500, 20
        grades = []
        for i in data["items"]:
            text = f"{i['title']} {i['about']}".lower()
            fit = 3 if any(w in text for w in ("ai models", "stocks", "investing", "architecture")) else 2 if "automation" in text else 0
            grades.append({"n": i["n"], "topic": "AI" if "models" in text or "automation" in text else "Investing" if fit == 3 and
                           "architecture" not in text else "Architecture" if fit == 3 else "Nature" if "octopus" in text else
                           "Food" if "recipe" in text else "Politics" if "post" in i["from"].lower() else "History",
                           "fit": fit, "strong": 3 if "remarkable" in text else 2, "lasting": "post" not in i["from"].lower(),
                           "junk": "advert" in text})
        return json.dumps({"grades": grades}), 4000, 900


def reading_desk(mail: list[bytes] | None = None, client: Words | None = None, store: Store | None = None, **reading) -> Desk:
    mail, store, client = inbox() if mail is None else mail, store or Store(":memory:"), client or Words()
    settings = Settings(timezone="Europe/London", site_url="https://desk.example", ai=AI(monthly_cap_usd=2.0),
                        accounts=[Account(name="gmail", host="h", user_env="U", password_env="P")],
                        reading=Reading(**{"enabled": True, "sections": SECTIONS, "paywalled": ["magazine.example"],
                                           "interests": ["architecture", "value investing", "AI and automation"], **reading}))
    sent = []

    def new_mail(account, days, seen):
        if isinstance(mail, Exception):
            raise mail
        for i, raw in enumerate(mail):
            yield f"{account.name}:1:{i}", raw

    def send(kind, text):
        sent.append((kind, text))
        return True
    desk = Desk(settings, store, Judge(settings.ai, store.spent, store.record_cost, lambda: None), send, new_mail, lambda a: ({}, {}))
    desk.sent, desk.client = sent, client
    return desk


def grader(desk: Desk) -> Grader:
    from maildesk.issue import live_grader
    return live_grader(desk, lambda: desk.client)
