"""What the review of M6 found (24 December 2026). One part per finding."""

import copy
from datetime import date

import pytest

from career_watch.config import load_config
from career_watch.fit import Left, Match, _experience, demands, judge
from career_watch.model import Opening

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


def match(cfg, title="Data Engineer", text="", **kw):
    kw.setdefault("places", ["Stockholm"])
    kw.setdefault("field", "tech_ai")
    o = Opening(title, kw.pop("org", "Acme"), "https://acme.se/1", "Acme", text=text, **kw)
    return judge(o, cfg, TODAY)


def why(m):
    return " · ".join(w for _, w in m.points)


# 1. A place weight decides the points, never whether an opening is listed.
def test_a_place_weight_never_removes_an_opening(cfg):
    listed = [
        ("Data Engineer", {"places": ["Berlin", "Stockholm"], "hours": "full_time"}),
        ("Data Engineer", {"places": ["Stockholm", "Berlin"], "hours": "full_time"}),
        ("Data Engineer", {"places": ["Berlin or Stockholm"], "hours": "full_time"}),
        ("Data Engineer", {"places": ["Berlin"], "remote": True, "board": True}),
        ("Kundvärd", {"places": ["Berlin", "Stockholm"], "hours": "part_time", "text": "student"}),
        ("Founder's Associate", {"places": ["Oslo", "Stockholm"]}),
    ]

    def seen(cfg):
        found = [match(cfg, t, **kw) for t, kw in listed]
        return [(type(m), m.place, m.section, m.bottom) for m in found]

    before = seen(cfg)
    assert {kind for kind, *_ in before} == {Match}
    for place in cfg["points"]["place"]:
        for value in (-20, 0, 60):
            changed = copy.deepcopy(cfg)
            changed["points"]["place"][place] = value
            assert seen(changed) == before, (place, value)
    changed = copy.deepcopy(cfg)
    changed["points"]["place"] = dict.fromkeys(changed["points"]["place"], 0)
    assert seen(changed) == before


# 2. Jobs that demand three years or more.
@pytest.mark.parametrize(
    "text,years",
    [
        ("You have 5+ years of experience with Go. Knowledge of Rust is a plus.", 5),
        ("7+ years of sales experience, preferably selling a technical product", 7),
        ("At least 7+ years of relevant experience ideally with exposure to AI", 7),
        ("We are looking for someone with 5+ years of experience", 5),
        ("Vi söker dig som har minst 5 års erfarenhet", 5),
        ("Vi söker en kollega med cirka 3–5 års erfarenhet av compliance", 3),
        ("Du har minst tre års yrkeserfarenhet", 3),
        ("5 års arbetslivserfarenhet", 5),
        ("8+ years building secure IT systems", 8),
        ("6+ years in solutions architecture", 6),
        ("5+ years in corporate or physical security", 5),
        ("At least 5 years as an investment professional", 5),
        ("3 or more years of experience", 3),
        ("5 plus years of experience", 5),
        ("You'll join our team and bring 4+ years of experience", 4),
        # not a demand
        ("5+ years of experience is a plus", None),
        ("5+ years of experience in Python would be a bonus", None),
        ("Preferably 5+ years of experience", None),
        ("5+ years of experience preferred", None),
        ("Fem års erfarenhet är meriterande", None),
        ("Nice to have\n5+ years of experience in Go", None),
        ("You will work with our founders, who have 20 years of experience", None),
        ("We have 20 years of experience in fintech", None),
        ("Vårt team har 15 års erfarenhet av handel", None),
        ("With 10+ years in business, Acme is a leader", None),
        ("You don't need 5 years of experience", None),
    ],
)
def test_the_years_a_job_demands(text, years):
    assert _experience(text) == years


# 3. The full-time rules hold for startup and VC roles too.
def test_full_time_startup_roles_follow_the_full_time_rules(cfg):
    asks = "You have 5+ years of experience"
    assert isinstance(match(cfg, "Founder's Associate", asks, field="vc_startup"), Left)
    for kw in ({"places": ["Berlin"]}, {"places": ["London"]}, {"field": "consulting"}):
        m = match(cfg, "Investment Analyst", **kw)
        assert m.bottom and "full-time" in why(m), kw  # named, but not among the ten
    near = match(cfg, "Founder's Associate", field="vc_startup")
    assert near.full_time and not near.bottom
    part_time = match(cfg, "Founder's Associate", places=["Berlin"], hours="part_time")
    assert not part_time.bottom


# 4. Research assistant roles are projects, whatever the ad says about hours.
def test_research_assistants_are_projects(cfg):
    unsaid = match(cfg, "Research Assistant, AI")
    assert unsaid.section == "Projects" and not unsaid.full_time
    full = match(cfg, "Undergraduate Research Assistant", hours="full_time")
    assert full.section == "Projects" and full.full_time
    swedish = match(cfg, "Forskningsassistent i AI", hours="part_time")
    assert (-20, "research assistant or amanuens") in swedish.points


# 5. "Remote (USA)" isn't remote from here.
def test_remote_within_the_us_is_no_full_time_job_for_me(cfg):
    here = {"remote": True, "board": True, "hours": "full_time"}
    for places in (["Remote (USA)"], ["Remote (USA)", "San Francisco Bay Area, USA"]):
        assert isinstance(match(cfg, "AI Associate", places=places, **here), Left), places
    for places in ([], ["Remote"], ["Remote", "San Francisco Bay Area, USA"], ["Remote, Europe"]):
        assert isinstance(match(cfg, "AI Associate", places=places, **here), Match), places
    hackathon = match(cfg, "AI hackathon", places=["San Francisco"], remote=True, board=True)
    assert isinstance(hackathon, Match) and hackathon.place == "remote"  # online or there


def test_other_words_for_online(cfg):
    for place in ("Virtual", "Digitalt", "Virtuellt"):
        assert match(cfg, "AI hackathon", places=[place]).place == "remote", place


# 6–7. Lengths and dates in summer.
def test_two_months_fit_in_june_and_july(cfg):
    m = match(cfg, "Summer Intern 2027", "A 2-month internship")
    assert not m.ask and not m.bottom
    assert match(cfg, "Summer Intern 2027", "A 9-week internship").ask


def test_a_length_in_swedish(cfg):
    m = match(cfg, "Summer Intern 2027", "Praktiken är 10 veckor")
    assert m.ask and "10 weeks" in why(m)
    assert not match(cfg, "Summer Intern 2027", "Praktiken pågår i 6 veckor").ask


def test_two_and_a_half_months(cfg):
    m = match(cfg, "Praktikant", "Din praktik hos oss är minst 2,5 månader")
    assert "2.5 months" in why(m) and "5 months, long" not in why(m)
    m = match(cfg, "Intern", "A 1.5-month internship")
    assert "1.5 months" in why(m) or "month" not in why(m)


@pytest.mark.parametrize(
    "text",
    [
        "The internship runs from June 7 to August 27, 2027",
        "The internship runs 7 June - 27 August 2027",
        "A 12-week internship starting on 7 June 2027",
        "A 12-week internship. Start date: June 7, 2027",
    ],
)
def test_fixed_dates_in_the_text_decide(cfg, text):
    m = match(cfg, "Summer Intern 2027", text)
    assert m.bottom and not m.ask and "clashes with a trip" in why(m)


def test_a_day_to_apply_is_not_the_start(cfg):
    m = match(cfg, "Summer Intern 2027", "A 12-week internship. Applications start on 7 June 2027")
    assert m.ask and not m.bottom


# 8. Time for learning, or on call, isn't the job's hours.
def test_full_time_with_hours_for_something_else(cfg):
    for text in (
        "Full-time position. You get 4 hours per week for learning.",
        "You are on call 1 day per week.",
    ):
        m = match(cfg, "Data Engineer", text, hours="full_time")
        assert m.kind == "job" and m.full_time, text


# 9. Who is junior and who is senior.
def test_not_a_junior_role(cfg):
    assert "junior" not in why(match(cfg, text="This is not a junior role"))
    assert "junior" in why(match(cfg, text="This is a junior role"))


@pytest.mark.parametrize(
    "title",
    [
        "CTO",
        "Chief Technology Officer",
        "Partner, Venture Capital",
        "Teknikchef",
        "Teamledare Data",
        "Seniora utvecklare",
    ],
)
def test_more_senior_titles(cfg, title):
    assert isinstance(match(cfg, title, hours="full_time"), Left)
    assert isinstance(match(cfg, "Associate, CTO Office", hours="full_time"), Match)
    assert isinstance(match(cfg, "Partner Systems & Operations", hours="full_time"), Match)


# 10. Two ads are told apart by what they ask, also when that costs no points.
def test_a_weight_of_zero_does_not_join_two_ads(cfg):
    for name in ("other_language", "some_language", "fluent_language"):
        cfg["points"][name] = 0
    finnish = match(cfg, "Support Intern", "Fluent Finnish is required")
    dutch = match(cfg, "Support Intern", "Fluent Dutch is required")
    assert demands(finnish) != demands(dutch)
