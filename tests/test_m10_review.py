"""What the review of M10 found, each with the input that showed it."""

import json
import re
from dataclasses import replace
from datetime import date

import pytest

from career_watch.config import load_config
from career_watch.deadlines import Deadline
from career_watch.fit import Left, Match, find_kind, judge
from career_watch.model import Opening
from career_watch.page import _row
from career_watch.sources import ParseError, read
from career_watch.sources.events import _where
from career_watch.store import Row, merge

TODAY = date(2026, 12, 24)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


class Page:
    def __init__(self, text):
        self.text = text

    def get(self, url):
        return self


def why(m: Match) -> str:
    return "; ".join(reason for _, reason in m.points)


def by_title(openings, words) -> Opening:
    (one,) = [o for o in openings if words in o.title]
    return one


# -- 1, 11: IVA -------------------------------------------------------------------------------


def test_the_script_after_ivas_last_event_says_nothing_about_it(saved, specs):
    script = '<script type="application/json">{"livestream":"Streamas Live"}</script>'
    found = read(Page(saved("iva.html") + script), specs["IVA"])
    assert [o.remote for o in found] == [True, True, False]


def test_ivas_list_with_other_names_is_an_error(saved, specs):
    text = saved("iva.html").replace("event-list_events-item", "x").replace("event-teaser", "y")
    with pytest.raises(ParseError):
        read(Page(text), specs["IVA"])


# -- 2, 10: Sveriges Ingenjörer ---------------------------------------------------------------


def card(address: str, days: str, place: str = "Digitalt") -> str:
    lines = (f"Datum: {days}", "Tid: 17:30 - 20:00", place, "Passar för: Icke-medlem")
    info = "".join(f'<div class="calendar-block__info">{x}</div>' for x in lines)
    link = f'<a href="/kalendarium/{address}-ai/" class="calendar-block x">'
    return f'{link}<h2 class="heading">AI {address}</h2>{info}</a>'


def union(specs, *cards) -> list[Opening]:
    return read(Page("".join(cards)), specs["Sveriges Ingenjörer"])


def test_a_room_in_brackets_is_part_of_the_place(specs, cfg):
    place = "Citykonferensen (lokal: Celsiussalen), Malmskillnadsgatan 46, 111 57 Stockholm"
    (o,) = union(specs, card("270128", "28 januari", place))
    assert o.places == [place] and judge(o, cfg, TODAY).place == "stockholm"


def test_two_wrong_years_in_a_row(specs):
    days = [("260112", "12 januari"), ("260114", "14 januari")]
    days += [("270119", "19 januari"), ("270121", "21 januari"), ("270202", "02 februari")]
    found = union(specs, *(card(*d) for d in days))
    assert [o.starts for o in found] == [
        None,
        None,
        date(2027, 1, 19),
        date(2027, 1, 21),
        date(2027, 2, 2),
    ]


def test_events_far_apart_and_over_new_year_keep_their_days(specs):
    far = union(specs, card("270128", "28 januari"), card("270928", "28 september"))
    assert [o.starts for o in far] == [date(2027, 1, 28), date(2027, 9, 28)]
    over = union(specs, card("261230", "30 december"), card("270112", "12 januari"))
    assert [o.starts for o in over] == [date(2026, 12, 30), date(2027, 1, 12)]


def test_days_that_run_into_the_next_month_or_year(specs):
    (o,) = union(specs, card("270130", "30 januari - 1 februari"))
    assert (o.starts, o.ends) == (date(2027, 1, 30), date(2027, 2, 1))
    (o,) = union(specs, card("261230", "30 december - 2 januari"))
    assert (o.starts, o.ends) == (date(2026, 12, 30), date(2027, 1, 2))


# -- 3, 5, 9: merging -------------------------------------------------------------------------

AD = "Master's students in their final year. Fluent German is required. 6 months from January."


@pytest.mark.parametrize("turned", [False, True])
def test_an_ad_with_a_text_leads_a_title(cfg, turned):
    title = Opening("AI intern", "Ericsson", "https://e.se/jobs/1234567", "Internradar", board=True)
    title = replace(title, title_only=True, kind="internship", places=["Stockholm, Sweden"])
    full = replace(title, source="LINC", title_only=False, text=AD, links=[])
    full = replace(full, links=[("LINC", full.url)])
    pair = [full, title] if turned else [title, full]
    (one,) = merge(pair, lambda o: judge(o, cfg, TODAY))
    assert one.source == "LINC" and one.text == AD and not one.title_only
    assert {s for s, _ in one.links} == {"LINC", "Internradar"}


def test_the_organisers_title_decides_the_kind(cfg):
    own = Opening("Working Student - Tech", "IMC", "https://imc.com/jobs/1234567", "IMC")
    own = replace(own, places=["Aarhus, Denmark"], text="A minimum of 20 hours per week.")
    listed = replace(own, source="Internradar", board=True, title_only=True, kind="internship")
    (one,) = merge([listed, own], lambda o: judge(o, cfg, TODAY))
    assert judge(one, cfg, TODAY).kind == "part_time"
    plain = replace(own, title="Campus Quantitative Researcher")  # the title gives no kind
    (one,) = merge([replace(listed, title=plain.title), plain], lambda o: judge(o, cfg, TODAY))
    assert judge(one, cfg, TODAY).kind == "internship"


def test_what_a_list_says_stays_with_its_name_on_it(cfg):
    own = Opening("Discover Capula", "Capula", "https://c.com/jobs/1234567", "Capula", text="Come.")
    own = replace(own, places=["London, United Kingdom"], kind="spring_week")
    due = Deadline("date", date(2027, 1, 29), quote="closes: 2027-01-29")
    listed = replace(own, source="Veleta Finance", board=True, title_only=True, deadline=due)
    listed = replace(listed, text="Eligibility: Black Heritage")
    (one,) = merge([listed, own], lambda o: judge(o, cfg, TODAY))
    m = judge(one, cfg, TODAY)
    assert "eligibility: Black Heritage" in why(m)
    shown = _row(Row("abc123", m), TODAY, 7)
    assert "Deadline as Veleta Finance&#x27;s data gives it" in shown
    assert "Capula&#x27;s data" not in shown


# -- 4, 7: how long ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title,length",
    [
        ("FY27 Intern - Multimedia R&D Intern – Video & AI - 6 months, Stockholm (Bromma)", "6 m"),
        ("Internship - 6 months - Quants XVA", "6 m"),
        ("AI intern (10 weeks)", "10 w"),
        ("AI intern", None),
        ("AI intern, 3 months old startup", None),
    ],
)
def test_a_length_in_the_title_is_a_length(cfg, title, length):
    o = Opening(title, "A", "https://a.se/1", "B", kind="internship", places=["Stockholm"])
    said = why(judge(replace(o, title_only=True), cfg, TODAY))
    assert "only the title was read" in said
    assert ("length not stated" in said) == (length is None)


def test_scanias_six_weeks_with_a_break_are_six(saved, specs, cfg):
    (o,) = read(Page(saved("scania-production.html")), specs["Scania Internship Production"])
    m = judge(o, cfg, TODAY)
    assert "6 weeks in summer 2027" in why(m) and "10 weeks" not in why(m)


# -- 6: sites that said no --------------------------------------------------------------------


@pytest.mark.parametrize(
    "site",
    [
        "gresearch.wd103.myworkdayjobs.com",
        "citi.wd5.myworkdayjobs.com",
        "www.brightnetwork.co.uk",
        "careers.fidelityinternational.com",
    ],
)
def test_every_address_of_a_site_that_said_no_is_out(specs, saved, site):
    data = json.loads(saved("veleta.json"))
    data["programmes"] = [
        data["programmes"][0] | {"status": "Open", "apply_link": f"https://{site}/1"}
    ]
    (o,) = read(Page(json.dumps(data)), specs["Veleta Finance"])
    assert o.skip == "on a site that's ruled out"


# -- 8: shared code ---------------------------------------------------------------------------


@pytest.mark.parametrize("place", ["Digitalt", "Digital", "Digitalt via Teams", "digitalt, Zoom"])
def test_digital_is_online(place):
    assert _where(place) == {"places": [], "remote": True}


def test_digital_in_the_name_of_a_place_is_not():
    place = "Digital Futures hub, Osquars Backe 5, Stockholm"
    assert _where(place) == {"places": [place], "remote": False}


@pytest.mark.parametrize(
    "title,programme",
    [
        ("From Engineer to Founder: Accelerator 2027", True),
        ("Software Engineer to AI Safety Researcher Fellowship", True),
        ("Developer to Data Scientist Bootcamp", True),
        ("AI Platform Engineer to Swedbank’s Group AI Accelerator", False),
        ("AI Platform Engineer to Swedbank's Group AI Accelerator", False),
    ],
)
def test_a_team_called_accelerator_is_no_programme(cfg, title, programme):
    o = Opening(title, "A", "https://a.se/1", "A", places=["Stockholm"])
    assert (find_kind(o, cfg) == "programme") == programme


# -- 11: Internradar --------------------------------------------------------------------------


def test_internradar_with_other_types_is_an_error(saved, specs):
    text = saved("internradar.json").replace('"Internship"', '"Intern role"')
    with pytest.raises(ParseError):
        read(Page(text), specs["Internradar"])


# -- 12: what was read by hand ----------------------------------------------------------------


def test_a_requirement_is_quoted_and_my_yaml_decides(saved, specs, cfg):
    """config.yaml is public, so it says what an ad asks and not who it suits."""
    assert "not for you" not in open("config.yaml").read()
    qt = by_title(read(Page(saved("veleta.json")), specs["Veleta Finance"]), "QT Connect")
    m = judge(qt, cfg, TODAY)
    assert "Graduating in December 2028" in why(m) and "read by hand" in why(m)
    assert m.score < cfg["weak_below"]
    cfg["me"]["degrees"] = [{"name": "A", "graduates": 2029, "month": 6, "year": 1, "years": 3}]
    assert judge(qt, cfg, TODAY).score > m.score


def test_a_list_doesnt_claim_that_only_it_has_the_date(saved, specs):
    o = by_title(read(Page(saved("veleta.json")), specs["Veleta Finance"]), "Discover Capula")
    assert re.search(r"Veleta Finance's date, so check it", o.deadline.note)


def test_a_woman_only_programme_stays_out_when_the_organiser_leads(cfg):
    cfg["me"]["hide_women_only"] = True
    own = Opening("Insight Day", "GIC", "https://g.com/jobs/1234567", "GIC", kind="spring_week")
    listed = replace(own, source="Veleta Finance", board=True, title_only=True)
    listed = replace(listed, text="Eligibility: Women")
    (one,) = merge([own, listed], lambda o: judge(o, cfg, TODAY))
    assert judge(one, cfg, TODAY) == Left("only for women")


def test_masters_or_phd_degree_is_a_requirement(cfg):
    o = Opening("Quant intern", "A", "https://a.se/1", "A", kind="internship", places=["London"])
    asked = judge(replace(o, text="Requirements: Masters or PhD Degree in Statistics"), cfg, TODAY)
    assert "master's" in why(asked)
    open_to_all = replace(o, text="Requirements: Bachelor, Masters or PhD Degree in Statistics")
    assert "master's" not in why(judge(open_to_all, cfg, TODAY))
