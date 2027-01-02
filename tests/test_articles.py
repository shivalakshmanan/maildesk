from maildesk.articles import Article, Split, canonical, dedupe, housekeeping, real_target, shape, split_email, without_standing
from tests.newsletters import make

TITLES = [
    "Ministers agree on a port deal",
    "The quiet return of night trains",
    "Why cement got cheaper this year",
    "A village votes on its river",
]


def test_briefing_gives_one_article_per_story():
    s = split_email(make.briefing(TITLES), "", "Morning briefing")
    assert s.method == "stories"
    assert [a.title for a in s.articles] == TITLES + ["And finally, one last word"]
    first = s.articles[0]
    assert first.url == "https://news.example/2026/ministers-agree-on-a-port-deal"
    assert first.blurb.startswith("A short summary") and not first.body


def test_adverts_previews_and_footers_never_become_text():
    s = split_email(make.briefing(TITLES), "", "x")
    everything = " ".join(a.title + a.blurb for a in s.articles)
    for junk in ("mattress", "Preview text", "Exampleville", "signed up"):
        assert junk not in everything


def test_essay_with_subheadings_stays_whole():
    s = split_email(make.essay(), "", "On patience and cheap stocks")
    assert s.method == "essay" and len(s.articles) == 1
    a = s.articles[0]
    assert ("h", "What the market missed") in a.body and a.minutes >= 2
    assert a.url == "https://letters.example/p/patience"


def test_unlinked_headings_with_sources_are_split():
    s = split_email(make.roundup(), "", "Daily roundup")
    assert s.method == "stories" and len(s.articles) == 5
    assert s.articles[1].url == "https://src.example/1"


def test_read_more_button_gives_the_link():
    s = split_email(make.cards(), "", "Property news")
    assert [a.url for a in s.articles] == [f"https://homes.example/{i}?utm_medium=email" for i in range(3)]


def test_unclear_mail_is_kept_whole_not_dropped():
    s = split_email("<p>Your order has shipped and will arrive soon.</p>", "", "Order shipped")
    assert s.method == "whole" and s.articles[0].title == "Order shipped"
    assert split_email("", "", "").articles[0].title == "(no subject)"


def test_tracking_links_are_decoded_offline():
    assert real_target(make.track("https://a.example/story")) == "https://a.example/story"
    assert real_target("https://t.example/c?u=https%3A%2F%2Fa.example%2Fs") == "https://a.example/s"
    assert real_target("https://t.example/CL0/https:%2F%2Fa.example%2Fs/1/abc").startswith("https://a.example/s")
    assert real_target("https://t.example/opaque123") == "https://t.example/opaque123"
    assert canonical("https://www.a.example/s/?utm_source=x&id=4") == canonical("http://a.example/s?id=4")


def test_letter_with_promoted_links_stays_one_piece():
    promos = "".join(
        f"<h3><a href='https://letters.example/old/{i}'>An older letter number {i} to read</a></h3>" for i in range(6)
    )
    s = split_email(make.essay().replace("<h2>", "<p>").replace("</h2>", "</p>") + promos, "", "On patience")
    assert s.method == "essay" and len(s.articles) == 1


def test_headings_without_links_are_not_stories():
    html = "".join(f"<h2>Lesson number {i} for today</h2><p>{make.LOREM * 2}</p>" for i in range(8))
    assert split_email(html, "", "A long lesson").method == "essay"


def test_shape_holds_no_words():
    marks = shape(make.briefing(TITLES), "")
    assert "T" in marks and not any(w.lower() in marks.lower() for t in TITLES for w in t.split() if len(w) > 2)


def _p(text, href=None):
    return f'<p><a href="{href}">{text}</a></p>' if href else f"<p>{text}</p>"


def _words(n, seed="word"):
    return " ".join(f"{seed}{i}" for i in range(n)) + "."


def test_headlines_listed_in_one_paragraph_are_separate_stories():
    heads = [
        "Port strike enters a second week in the north",
        "Steel makers cut output as orders fall again",
        "Central bank holds rates for a third time",
        "Airline orders forty new jets for long routes",
    ]
    links = "<br>".join(f'<a href="https://click.paper.example/?qs={i}">{h}</a>' for i, h in enumerate(heads))
    s = split_email(f"<h3>Business</h3><p>{links}</p>", "", "The news")
    assert s.method == "stories" and [a.title for a in s.articles] == heads


def test_linked_paragraph_gives_headline_and_blurb():
    html = "".join(
        _p(f"Town {w} opens a new bridge.<br>{_words(40, w)}", f"https://paper.example/{w}") for w in ("alpha", "bravo", "delta")
    )
    s = split_email(html, "", "x")
    assert [a.title for a in s.articles] == [f"Town {w} opens a new bridge." for w in ("alpha", "bravo", "delta")]
    assert s.articles[0].blurb.startswith("alpha0")


def test_letter_in_long_sections_stays_one_piece():
    long = "".join(_p(_words(50, f"s{i}x")) for i in range(8))
    html = (
        f'<h2><a href="https://a.example/1">What I saw in the market</a></h2>{long}<h2>The second part of it</h2>{long}'
        '<p><a href="https://a.example/2">Buy my newest book</a></p><p><a href="https://a.example/3">Hear the podcast here</a></p>'
        '<p><a href="https://a.example/4">Earlier letters to readers</a></p>'
    )
    assert split_email(html, "", "Letter").method == "essay"


def test_all_bold_email_is_not_cut_at_every_line():
    html = "".join(f"<h3>{_words(n, 'q')}</h3>" for n in (8, 14, 40, 12, 9, 45, 11, 16))
    assert len(split_email(html, "", "Ideas").articles) == 1


def test_different_letters_with_one_subject_line_are_both_kept():
    a, b = (split_email(_p(_words(400, w)), "", "What is new today").articles[0] for w in ("early", "later"))
    assert len(dedupe([a, b])) == 2 and len(dedupe([a, a])) == 1


def test_post_number_in_a_link_tells_posts_apart():
    base = "https://letters.example/app-link/post?publication_id=1&post_id="
    assert canonical(base + "10") != canonical(base + "11")


def test_standing_promos_go_and_the_email_stays():
    promo = Article(title="Buy my newest book", url="https://a.example/book")
    whole = Article(title="A short note", body=[("p", "text")])
    splits = [
        Split(method="stories", articles=[promo, Article(title=f"News item {w}", url=f"https://a.example/{w}")])
        for w in ("one", "two", "six")
    ] + [Split(method="stories", articles=[promo], fallback=whole)]
    out = without_standing(splits)
    assert [len(s.articles) for s in out] == [1, 1, 1, 1]
    assert out[3].articles == [whole] and all(promo not in s.articles for s in out)


def test_long_disclaimer_is_not_an_essay():
    html = "".join(
        _p(f"Company {w} raises its forecast", f"https://a.example/{w}") + _p(_words(20, w)) for w in ("alpha", "bravo", "delta")
    ) + _p("This content is general in nature. " + _words(380))
    assert split_email(html, "", "Weekly").method == "stories"


def test_one_article_with_credits_and_share_links_is_not_cut_up():
    html = (
        _p("Hidden rivers are found again under the town")
        + _p("Photo by A. Person", "https://a.example/?q=1")
        + _p(_words(320))
        + _p("Listen to the show", "https://a.example/?q=2")
        + _p("Find a station near you now", "https://a.example/?q=3")
    )
    assert len(split_email(html, "", "Hidden rivers").articles) == 1


def test_front_page_briefs_share_the_edition_link():
    html = _p("Read the ePaper", "https://paper.example/today") + "".join(
        f"<h3>Cement makers raise prices in {w} region</h3>" + _p(_words(28, w)) for w in ("north", "south", "coast")
    )
    s = split_email(html, "", "Today's edition")
    assert s.method == "stories" and len(s.articles) == 3
    assert {a.url for a in s.articles} == {"https://paper.example/today"}


def test_buttons_and_table_labels_are_not_stories():
    html = "".join(_p(f"Town {w} opens a new bridge", f"https://a.example/{w}") + _p(_words(30, w)) for w in ("alpha", "bravo"))
    s = split_email(html + _p("Manage my plan", "https://a.example/plan") + "<h3>Top index movers</h3><p>4.1</p>", "", "x")
    assert len(s.articles) == 2


def test_welcome_and_fundraising_emails_are_housekeeping():
    note = split_email(
        _p("Our radio stories need you. Your donation is tax-deductible. " + _words(80)), "", "Before the year ends"
    )
    assert housekeeping("Before the year ends", note)
    letter = split_email(_p("A donation changed the town. It was tax-deductible. " + _words(500)), "", "The gift")
    story = split_email(_p("A donation changed the town. " + _words(80)), "", "The gift")
    assert not housekeeping("The gift", letter) and not housekeeping("The gift", story)
    assert housekeeping("Welcome to the daily", story)


def test_a_check_whether_you_still_read_is_housekeeping():
    check = split_email(
        _p("We noticed you haven’t opened our emails. Click below to keep receiving our newsletters. " + _words(40)),
        "",
        "Quick question",
    )
    assert housekeeping("Quick question", check)
    story = split_email(_p("The village is still there and people still read by lamplight. " + _words(80)), "", "By lamplight")
    assert not housekeeping("By lamplight", story)


def test_short_appeals_and_watchlist_buttons_are_not_stories():
    appeal = split_email(
        "<p>Help close the gap</p><p>We are short this month and would love to have you with us.</p>", "", "Help close the gap"
    )
    assert housekeeping("Help close the gap", appeal)
    story = split_email(make.essay(), "", "On patience")
    assert not housekeeping("Help close the gap between ports", story)
    html = make.cards().replace("Office rents climb in the west", "Add companies to Watchlist")
    assert not any("Watchlist" in a.title for a in split_email(html, "", "Homes").articles)
