from maildesk.articles import split_email
from maildesk.inner import inner_links, merge_inner
from tests.newsletters import make
from tests.newsletters.make import track

CODE = "https://paper.example/2026/12/14/harbour.html?unlocked_article_code=abc&smid=x"


def daily(day: int = 1) -> str:
    """A prose briefing: a long opening with links in its sentences, then linked bullets under short headings."""
    return f"""<body><h1><a href="https://paper.example">The Daily</a></h1>
      <p>Good morning. {make.LOREM * 6} Dr. Example said the ports plan for the U.S. coast
      <a href="{track("https://paper.example/ports-" + str(day))}">surprised many</a> in the trade last week. It may not last.
      {make.LOREM * 6}</p>
      <h2>More News</h2>
      <ul><li>The harbour sale was paused by a court, and <a href="{track(CODE)}">the buyers are furious about it</a>.</li>
      <li>A writer explains <a href="https://nl.paper.example/f/a/opaque{day}~~/token">why short bridges last longer</a> than tall ones.</li></ul>
      <p>Advertisement</p><p>Buy a <a href="https://shop.example/a">lovely new mattress for your home</a> this very week only.</p>
      <h2>Games</h2><p>Here is the <a href="https://paper.example/games/bee">puzzle for today</a>, which is harder than the last one.</p>
      <h2>Goodbye</h2><p>Meet the person who writes this every single day, <a href="https://paper.example/by/a-person">A. Person</a>.</p>
      <p>Tell a friend about us so they can also <a href="https://paper.example/tell">enjoy this daily letter for free</a>.</p></body>"""


def find(html):
    return inner_links(html, "", split_email(html, "", "The Daily"))


def test_links_inside_prose_become_readable_items():
    html = daily()
    assert split_email(html, "", "The Daily").method == "essay"
    got = {a.title: a for a in find(html).items}
    ports = next(t for t in got if "surprised many" in t)
    assert ports == "Dr. Example said the ports plan for the U.S. coast surprised many in the trade last week."
    court = next(a for t, a in got.items() if "harbour" in t)
    assert court.topic == "More News"
    assert court.open_url == track(CODE)  # opened as sent, so a free-access code survives
    assert any("short bridges" in t for t in got)


def test_adverts_games_and_profiles_are_left_out_with_a_reason():
    reasons = dict(find(daily()).left_out)
    assert not any(w in a.title for a in find(daily()).items for w in ("mattress", "puzzle", "writes this"))
    assert {"advert", "games, recipes or sign-ups", "home, profile or account page"} <= set(reasons.values())


def test_repeats_across_days_merge_and_standing_lines_go():
    out = merge_inner([find(daily(d)) for d in range(1, 5)])
    titles = [a.title for a in out.items]
    assert not any("Tell a friend" in t for t in titles)
    assert "printed in most emails" in {why for _, why in out.left_out}


def test_main_stories_are_not_repeated():
    html = make.briefing(["Ferries return to the northern route", "A court pauses the harbour sale"])
    assert find(html).items == []


def test_a_sentence_that_cannot_stand_alone_gets_its_context():
    html = f"""<body><p>{make.LOREM * 12}</p><h2>Year in Review</h2>
      <p>Congress passed the harbour budget. But it <a href="https://paper.example/bill">rejected the annual port bill</a>.</p>
      <p>And the books that <a href="https://paper.example/books">readers were most excited about this year</a>.</p>
      <p>If you have any questions, please submit a <a href="https://paper.example/t">help ticket to our team here</a>.</p></body>"""
    titles = [a.title for a in find(html).items]
    assert titles == [
        "Congress passed the harbour budget. But it rejected the annual port bill.",
        "Year in Review: And the books that readers were most excited about this year.",
    ]
