"""What a second pair of eyes found in M12."""

from datetime import date

import pytest
from test_international import TODAY, abroad, cfg, fold, match, opening, part, row, why  # noqa: F401

from career_watch import hub, page, run
from career_watch.fit import Left, Match
from career_watch.store import Store

HIDDEN = [
    "We do not currently offer employment-based visa or permanent residency sponsorship",
    "You have the right to work in Singapore",
    "Candidates should have the right to work in the country",
    "Candidates need the right to work there",
    "Full right to work in the country",
    "Have an unrestricted right to work in the country",
    "You must have the right to live and work in the country",
    "Only candidates with the right to work in Singapore will be considered",
    "Visa sponsorship: No",
    "If you require visa sponsorship, we are unable to proceed",
]
SHOWN = [
    "You will need to be able to work out of our NY office during this time",
    "Must be able to work in the office 4 days a week",
    "We are required by law to check every employee's right to work in the country",
    "Applicants will be required to show documents confirming their right to work",
    "We will arrange the required work permit for you",
    "You do not need visa sponsorship to apply",
    "We welcome candidates whether or not they need sponsorship",
    "Some projects may require security clearance",
    "No security clearance is required",
    "We are interested in applicants who have a current right to work there",
]


@pytest.mark.parametrize("text", HIDDEN)
def test_more_ways_to_say_no(cfg, text):  # noqa: F811
    assert isinstance(match(cfg, text=text, places=["Singapore"]), Left)


@pytest.mark.parametrize("text", SHOWN)
def test_what_only_sounds_like_a_no(cfg, text):  # noqa: F811
    assert "visa: ask" in why(match(cfg, text=text, places=["Singapore"]))


def test_an_offer_with_a_reservation_is_an_offer(cfg):  # noqa: F811
    text = (
        "We do sponsor visas! However, we aren't able to successfully sponsor visas for every "
        "role and every candidate."
    )
    assert "visa: sponsorship offered" in why(match(cfg, text=text, places=["New York"]))


@pytest.mark.parametrize(
    "place,ok",
    [
        ("Zurich/Dublin", True),
        ("Zurich & Paris", True),
        ("Zurich | Berlin", True),
        ("Zurich; Amsterdam", True),
        ("US, Switzerland, Germany", True),
        ("New York City, NY | Berlin, Germany", True),
        ("New York, Zurich, Paris or Singapore", True),
        ("Cambridge, USA", False),
        ("Paris, Texas", False),
        ("London, Ontario, Canada", False),
    ],
)
def test_several_countries_in_one_string(cfg, place, ok):  # noqa: F811
    m = match(cfg, text="Visa sponsorship is not offered", places=[place])
    assert isinstance(m, Match) is ok


def test_an_american_geneva_is_not_in_switzerland(cfg):  # noqa: F811
    for place in ("Geneva, IL", "Lake Zurich, IL"):
        assert match(cfg, places=[place]).place == "outside"


@pytest.mark.parametrize(
    "title,text,kind",
    [
        ("Intern, Summer 2027", "You may join us full-time in summer 2029", "watch"),
        ("Intern 2027", "Applications for Summer 2029 open in July", "watch"),
        ("Intern", "Internship from May 22, 2029 to August 11, 2029", "fits"),
        ("Intern", "The internship runs May 2029 - August 2029", "fits"),
        ("Intern", "In March 2027 we move to a new office", "ask"),
        ("Intern", "We will be 500 people by December 2027", "ask"),
        ("Intern, 2028/29", "", "ask"),
        ("Intern, 2026/27", "", "watch"),
    ],
)
def test_the_period_is_that_of_the_work(cfg, title, text, kind):  # noqa: F811
    m = match(cfg, title, text)
    assert ("watch" if m.watch else "ask" if m.later else "fits") == kind, why(m)


def test_a_later_summer_is_judged_for_its_own_year(cfg):  # noqa: F811
    text = "For final-year students"  # year 1 of 4 today, so the last one before summer 2030
    assert "BSc fits" in why(match(cfg, "Intern, Summer 2030", text))
    assert "BSc fits" in why(match(cfg, "Intern, Fall 2029", text))


@pytest.mark.parametrize(
    "title,text",
    [
        ("Intern", "A 10-week internship"),
        ("Intern", "For penultimate-year students"),
        ("Intern", "At least two years of university studies"),
        ("Intern, Summer 2029", ""),
        ("Intern, Summer 2027", "A 12-week internship"),
    ],
)
def test_one_role_at_home_and_abroad_is_one_row_whatever_it_asks(cfg, tmp_path, title, text):  # noqa: F811
    ads = [opening(title, text, places=[p], n=n) for n, p in enumerate(("Stockholm", "Berlin"))]
    status = {"Acme": page.SourceStatus("Acme", read=2)}
    rows = run.update({"Acme": ads}, status, Store.load(tmp_path / "x"), cfg, TODAY)[0]
    assert [r.match.section for r in rows] == ["Internships"]


def test_an_employers_branches_are_one_employer(cfg):  # noqa: F811
    names = ("Amazon", "Amazon / AWS", "Amazon / AWS (Germany)")
    rows = [row(cfg, n, org=org) for n, org in enumerate(names, 1)]
    assert len(part(hub.text_of(rows, cfg, TODAY, TODAY))) == 2
    rows = [row(cfg, n, "Intern, Summer 2027", org=org) for n, org in enumerate(names, 1)]
    assert [w.ads for w in page.watch_list(rows, cfg)] == [3]


def test_ticked_ones_count_among_the_weeks_ten(cfg):  # noqa: F811
    rows = [row(cfg, n) for n in range(1, 30)]
    for r in rows[:4]:
        r.vote = "like"
    assert len(part(hub.text_of(rows, cfg, TODAY, TODAY))) == 6


def test_an_employer_without_a_name_is_known_by_its_site(cfg):  # noqa: F811
    (w,) = page.watch_list([row(cfg, 1, "Intern, Summer 2027", org="")], cfg)
    assert w.org == "acme.com"


def test_dates_in_this_summer_still_start_after_the_exams(cfg):  # noqa: F811
    r = row(cfg, 1, starts=date(2027, 5, 3), ends=date(2027, 6, 20))
    assert r in fold(abroad([r], cfg), "watch")


def test_a_section_of_two_words_has_an_anchor_without_a_space(cfg):  # noqa: F811
    html = page.render([row(cfg, 1)], [], cfg, TODAY)
    assert 'href="#international-internships"' in html
    assert '<section id="international-internships">' in html
