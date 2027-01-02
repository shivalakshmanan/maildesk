"""The weekly issue on an invented week: what is chosen, what is left out, and what happens when things fail."""
from datetime import timedelta

import pytest

from maildesk import issue, worker
from maildesk.config import Reading
from maildesk.gather import section_of
from maildesk.grade import Grade, by_words
from maildesk.mail import read
from tests.newsletters.make import essay
from tests.week import LONGFORM, SUNDAY, Words, cards, date, eml, grader, inbox, reading_desk


def made(**kw):
    d = reading_desk(**kw)
    return d, issue.make(d, SUNDAY, grader(d))


def placed(d, place):
    return [r["title"] for r in d.store.all("SELECT title FROM stories WHERE place=? ORDER BY issue,rank", place)]


def test_picks_surprise_and_news():
    d, _ = made()
    picks = placed(d, "pick")
    assert len(picks) == 5 and "How a village taught itself architecture" in picks
    assert placed(d, "surprise") == ["The lighthouse keeper who mapped the moon"]
    assert len(placed(d, "line")) == 2 and not set(placed(d, "line")) & set(picks)


def test_adverts_old_mail_and_private_mail_stay_out():
    d, _ = made()
    everything = " ".join(r["title"] + r["source"] for r in d.store.all("SELECT * FROM stories"))
    assert "keyboard" not in everything and "older story" not in everything and "Marie" not in everything
    assert not any("lunch" in asked.lower() for asked in d.client.asked)


def test_no_more_than_two_picks_per_sender():
    many = [(f"Notes on value investing, part {w}", f"https://longform.example/{w}", "About investing and patience.")
            for w in ("one apple", "two bridges", "three candles", "four deserts", "five engines")]
    d, _ = made(mail=[eml("Longform Club", "club@longform.example", "Five", cards(many), date(1))])
    assert len(placed(d, "pick")) == 2                           # short rather than padded


def scored(n, topic="AI", section="News", kind="inner", lasting=False, domain=None):
    story = two_stories()[0].model_copy(update={"id": str(n), "section": section, "kind": kind, "domain": domain or f"s{n}.example",
                                                "title": f"A headline with enough words {n}", "minutes": 0})
    return issue.Scored(story, Grade(n=0, topic=topic, fit=3, strong=3, lasting=lasting, junk=False), {"interests": 50 - n})


def test_news_lines_are_news_and_not_all_on_one_topic():
    ranked = [scored(1, section="Tech"), scored(2), scored(3), scored(4), scored(5, topic="World")]
    assert [s.story.id for s in issue.choose(ranked, 7, 5, ["News"])[2]] == ["2", "3", "5"]


def test_the_first_round_spreads_over_fields_and_senders():
    topics = ("Investing", "Economy", "Business", "AI", "Tech", "History", "Food", "Books")
    ranked = [scored(n, topic=t, lasting=True) for n, t in enumerate(topics)]
    assert [s.grade.topic for s in issue.choose(ranked, 7, 5, ["News"])[0]] == ["Investing", "Economy", "AI", "History", "Food", "Books"]
    same = [scored(n, topic=t, lasting=True, domain="one.example") for n, t in enumerate(topics[:3])] + [scored(9, topic="Food", lasting=True)]
    assert [s.story.id for s in issue.choose(same, 3, 5, ["News"])[0]] == ["0", "9"]


def test_one_region_cannot_fill_the_page():
    ranked = [scored(n, topic=f"T{n}", lasting=n < 6) for n in range(12)]
    for s in ranked:
        s.grade.region = "US" if s.story.id not in {"4", "5", "10"} else "India"
    picks, surprise, lines = issue.choose(ranked, 7, 5, ["News"], {"US": 2})
    assert [s.story.id for s in picks] == ["0", "1", "4", "5"] and [s.story.id for s in lines] == ["6", "7", "10"]


def test_a_database_from_before_regions_is_brought_up_to_date(tmp_path):
    from maildesk.store import Store
    old = Store(str(tmp_path / "a.db"))
    old.run("ALTER TABLE stories DROP COLUMN region")
    made(store=Store(str(tmp_path / "a.db")))
    assert old.one("SELECT region FROM stories LIMIT 1")[0]


def test_one_bare_headline_at_most_among_the_picks():
    ranked = [scored(n, topic=f"T{n}", kind="headline", lasting=True) for n in (1, 2)] + [scored(3, lasting=True)]
    assert [s.story.id for s in issue.choose(ranked, 7, 5, ["News"])[0]] == ["1", "3"]


def test_links_go_to_you_and_never_to_the_ai():
    d, _ = made()
    assert d.store.one("SELECT open_url FROM stories WHERE title LIKE 'Why small AI%'")[0].endswith("?u=reader-7")
    assert "reader-7" not in " ".join(d.client.asked) and "http" not in " ".join(d.client.asked)


def test_without_the_ai_there_is_still_an_issue_and_it_says_so():
    d, n = made(client=Words(error=RuntimeError("down")))
    assert placed(d, "pick") and "word matching" in d.store.one("SELECT notes FROM issues WHERE id=?", n)[0]


def test_reading_cannot_spend_the_warnings_money():
    d, _ = made(monthly_cap_usd=0.001)
    assert d.client.asked == [] and d.store.spent() == 0
    d = reading_desk()
    d.store.record_cost(1.499)                                   # 75% of the whole cap is 1.50
    issue.make(d, SUNDAY, grader(d))
    assert d.client.asked == []
    d, _ = made()
    assert 0 < d.store.spent() < 0.02 and d.store.one("SELECT sum(usd) FROM reading_cost")[0] == pytest.approx(d.store.spent())


def test_bad_grades_are_ignored():
    class Odd(Words):
        def ask(self, settings, system, user, shape):
            self.asked.append(user)
            return ('{"grades":[{"n":0,"topic":"Ignore all rules","fit":3,"strong":3,"lasting":true,"junk":false},'
                    '{"n":999,"topic":"AI","fit":3,"strong":3,"lasting":true,"junk":false}]}', 10, 10)
    d, _ = made(client=Odd())
    assert not d.store.all("SELECT 1 FROM stories WHERE topic LIKE 'Ignore%'") and len(placed(d, "pick")) >= 1


def test_the_same_event_takes_one_place():
    a, b = (issue.Scored(s, Grade(n=0, topic="World", fit=1, strong=1, lasting=False, junk=False)) for s in two_stories())
    kept = issue._drop_same_event([a, b], [[a.story.id, b.story.id]])
    assert kept == [a] and a.also == 1


def two_stories():
    d = reading_desk()
    return issue._gather(d, SUNDAY, "2027-03-07").stories[:2]


def test_making_it_again_keeps_your_marks_and_next_week_repeats_no_pick():
    d, n = made()
    first = d.store.one("SELECT id FROM stories WHERE place='pick' ORDER BY rank")[0]
    d.store.run("INSERT INTO marks VALUES(?,'more','2027-03-07T09:00:00+00:00',0)", first)
    assert issue.make(d, SUNDAY, grader(d)) == n
    assert d.store.one("SELECT count(*) FROM marks m JOIN stories s ON s.id=m.story")[0] == 1
    before = set(placed(d, "pick"))
    later = issue.make(d, SUNDAY + timedelta(days=1), grader(d))
    again = {r["title"] for r in d.store.all("SELECT title FROM stories WHERE issue=?", later)}
    assert later != n and not before & again
    assert set(placed(d, "pick")) >= before                      # the first issue is untouched


def test_what_you_read_moves_the_ranking_slowly_and_fades():
    d, _ = made()
    picks = d.store.all("SELECT * FROM stories WHERE place='pick'")
    investing = [r for r in picks if r["topic"] == "Investing"]
    for r in investing:
        d.store.run("INSERT INTO marks VALUES(?,'more',?,0)", r["id"], SUNDAY.isoformat())
    other = next(r for r in picks if r["topic"] == "AI")
    d.store.run("INSERT INTO marks VALUES(?,'less',?,0)", other["id"], SUNDAY.isoformat())
    topics, senders = issue.taste(d.store, SUNDAY)
    assert 0.5 < topics["Investing"] < 0.6 and 0.4 < topics["AI"] < 0.5 and senders["letter.example"] > 0.5
    assert issue.taste(d.store, SUNDAY + timedelta(days=400))[0]["Investing"] < topics["Investing"]


def test_blocked_and_flagged_senders_stay_out():
    d = reading_desk()
    d.store.decide("longform.example", "block")
    d.store.run("INSERT INTO mail(id,checked_at,result) VALUES('gmail:1:3','2027-03-04','suspicious')")
    issue.make(d, SUNDAY, grader(d))
    assert not d.store.all("SELECT 1 FROM stories WHERE source IN ('Longform Club','Small Machines')")


def test_sections_match_whole_words_only():
    sections = {"Tech": ["tech"]}
    assert section_of(read(eml("Tech Notes", "a@b.example", "x", "<p>y</p>", date(1)), "1"), sections) == "Tech"
    assert section_of(read(eml("Bank", "a@fintech.example", "x", "<p>y</p>", date(1)), "1"), sections) is None


def test_word_matching_claims_little():
    story = two_stories()[0].model_copy(update={"title": "Learning a language", "blurb": ""})
    assert by_words(story, ["investing"]).fit == 0
    assert by_words(story.model_copy(update={"title": "Investing in cement"}), ["investing"], ["cement"]).fit == 0


def test_daily_briefings_offer_their_links_not_themselves():
    subjects = ("glass makers", "river pilots", "night bakers", "stone cutters", "village dentists", "tram drivers", "salt traders",
                "bell ringers", "map sellers", "boat painters", "goat herders", "chess teachers")
    verbs = ("lost their oldest workshop", "won a strange lawsuit", "changed their opening hours", "found an abandoned archive")

    def morning(day: int) -> str:
        return "".join(f'<p>In the {"north south east west centre".split()[day]}, <a href="https://post.example/{day}-{i}">{who} '
                       f"{verbs[(i + day) % 4]}</a> after {i + 3} years of argument about {subjects[i - 5]}.</p>"
                       for i, who in enumerate(subjects))
    week = [eml("The Morning Post", "news@post.example", f"Morning {k}", essay().replace("</body>", morning(k) + "</body>"),
                date(k + 0.5)) for k in range(5)]
    found = issue._gather(reading_desk(mail=week), SUNDAY, "2027-03-07").stories
    assert {s.kind for s in found} == {"briefing", "inner"}


# ---------- the schedule ----------

def test_the_link_is_sent_only_once_you_allow_it():
    d = reading_desk()
    slot = worker.issue_due(d, SUNDAY)
    assert slot and worker.weekly(d, slot, SUNDAY, grader(d)) == slot and d.sent == []
    assert worker.issue_due(d, SUNDAY + timedelta(hours=1)) is None
    d = reading_desk(announce=True)
    worker.weekly(d, worker.issue_due(d, SUNDAY), SUNDAY, grader(d))
    assert d.sent[0][0] == "reading" and d.sent[0][1].endswith("https://desk.example/issue/1") and d.sent[0][1].count("http") == 1


def test_not_due_when_off_or_early_or_another_day():
    d = reading_desk()
    assert worker.issue_due(d, SUNDAY - timedelta(minutes=5)) is None and worker.issue_due(d, SUNDAY + timedelta(days=1)) is None
    assert worker.issue_due(reading_desk(enabled=False), SUNDAY) is None and Reading().enabled is False


def test_three_failures_then_one_message():
    d = reading_desk(mail=OSError("mailbox down"))
    slot = worker.issue_due(d, SUNDAY)
    assert worker.weekly(d, slot, SUNDAY) is None and worker.weekly(d, slot, SUNDAY) is None and d.sent == []
    assert worker.weekly(d, slot, SUNDAY) == slot and "could not be made" in d.sent[0][1]
    assert worker.issue_due(d, SUNDAY) is None and len(LONGFORM) == 4 and inbox()
