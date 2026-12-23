"""The second code review's findings, each reproduced before it was fixed."""

from datetime import date

import pytest

from career_watch import run
from career_watch.config import load_config
from career_watch.deadlines import Deadline, find_deadline
from career_watch.fit import Left, judge
from career_watch.model import Opening
from career_watch.page import SourceStatus
from career_watch.sources.feeds import deadline
from career_watch.store import Store, merge

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


def opening(title="Intern", text="", source="Acme", **kw):
    kw.setdefault("places", ["Berlin, Germany"])
    kw.setdefault("url", "https://acme.se/1")
    kw.setdefault("field", "tech_ai")
    return Opening(title, kw.pop("org", "Acme"), source=source, text=text, **kw)


def due(day):
    return Deadline("date", day, quote=f"apply by {day}")


def why(m):
    assert not isinstance(m, Left), m
    return " · ".join(w for _, w in m.points)


def listed(cfg, store, *openings, today=TODAY):
    found = {}
    for o in openings:
        found.setdefault(o.source, []).append(o)
    status = {name: SourceStatus(name, read=len(os)) for name, os in found.items()}
    return run.update(found, status, store, cfg, today)[0]


# -- 1 to 4: deadlines ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Deadline 15 December 2026 (extended to 15 January)",
        "Application deadlines: 1 December 2026 and 1 February",
        "Application deadline: 15 December 2026.\nUPDATE: deadline extended to 15 January!",
        "Application deadline: 1 December or 1 February",
    ],
)
def test_a_second_date_without_a_year_is_unclear_too(cfg, text):
    d = find_deadline(text)
    assert d.status == "unknown" and "1" in d.note and d.month_day is None
    m = judge(opening(deadline=d, posted=date(2026, 11, 20)), cfg, TODAY)
    assert not m.bottom


@pytest.mark.parametrize(
    "text",
    [
        "Apply for a paid internship with us until 31 August 2027",
        "Sök vikariat som studentmedarbetare hos oss till 30 juni 2027",
        "Apply now and we will let you know by 15 February 2027",
        "Apply today – offers will be made by 15 March 2027",
        "Applications for summer 2027 will open by 1 February 2027",
        "Applicants applying need the right to work in the UK until 31 August 2027",
        "Visa applications are due by 1 April 2027",
        "Applications are reviewed on a rolling basis, with priority consideration for submissions "
        "received by September 30, 2026",
        "If you apply on or before 31 December 2026, the online assessment is in January",
    ],
)
def test_more_dates_that_are_not_the_deadline(text):
    assert find_deadline(text).status != "date"


@pytest.mark.parametrize(
    "text",
    [
        "Apply to the Startup Academy by 15 January 2027",
        "Apply to START Summit by 15 January 2027",
        "Apply to the Responsible AI Fellowship by 15 January 2027",
        "Apply to our Graduate Programme by 15 January 2027",
        "Application period: 1 December 2026 – 15 January 2027",
        "Applications are accepted until 15 January 2027",
        "Apply online until 15 January 2027",
        "If you apply on or before 31 December 2026, the test is easy.\n"
        "Application deadline: 15 January 2027",
    ],
)
def test_more_deadlines_that_are_stated(text):
    assert find_deadline(text).day == date(2027, 1, 15)


def test_an_application_window_without_a_year_is_shown():
    d = find_deadline("Application Window: 17th December - 31st December")
    assert d.status == "unknown" and "31st December" in d.note and d.month_day == (12, 31)
    d = find_deadline("Application deadline: Feb 1, 2027 | 23:59 CET")
    assert (d.day, d.time) == (date(2027, 2, 1), "23:59 CET")


def test_a_time_that_belongs_to_another_date_is_not_added():
    d = deadline("Deadline: 5 January 2027 at 12:00", "application_deadline", "2027-01-31")
    assert (d.day, d.time) == (date(2027, 1, 31), None) and "5 January 2027" in d.note
    d = deadline("Offer deadline at 12:00 the day after", "application_deadline", "2027-01-31")
    assert d.time is None


# -- 5, 11: jobs that were hidden -----------------------------------------------------------------


def test_a_student_job_of_a_few_days_a_week_is_part_time_whatever_the_field_says(cfg):
    at = {"places": ["Stockholm"], "hours": "full_time"}
    text = "Har möjlighet att jobba 2-3 dagar i veckan"
    assert (
        judge(opening("Student till IT & Tech-support", text, **at), cfg, TODAY).kind == "part_time"
    )
    text = "Du jobbar 5 dagar i veckan, 40 timmar i veckan"
    assert isinstance(judge(opening("Student till IT-support", text, **at), cfg, TODAY), Left)


def test_swedish_student_titles_and_texts(cfg):
    at = {"places": ["Stockholm"]}
    assert judge(opening("Marknadspraktikant till AI-bolag", **at), cfg, TODAY).kind == "internship"
    assert judge(opening("Studentambassadör", **at), cfg, TODAY).kind == "part_time"
    left = judge(opening("Säljstöd", "Arbetet passar vid sidan av studier.", **at), cfg, TODAY)
    assert left.why == "maybe for students"


@pytest.mark.parametrize(
    "title",
    [
        "Praktikant/LIA inom rekrytering",
        "Case Competition for Bachelor, Master and MBA students",
        "VC Intern (BSc/MSc/MBA)",
        "Research Intern (Undergraduate/PhD)",
        "Internship or Master's Thesis – AI",
        "Founder Associate to the Head of Growth",
    ],
)
def test_a_title_that_offers_a_choice_is_shown(cfg, title):
    why(judge(opening(title), cfg, TODAY))


@pytest.mark.parametrize(
    "title",
    ["LIA-praktik: sälj", "PhD Intern / Postdoc", "Head of Founder Associate team", "MBA Intern"],
)
def test_a_title_without_a_choice_is_not(cfg, title):
    assert isinstance(judge(opening(title), cfg, TODAY), Left)


# -- 6, 8, 13, 14: merging and remembering --------------------------------------------------------


def test_an_old_round_at_the_organiser_does_not_hide_a_new_one_on_a_board(cfg, tmp_path):
    own = opening(deadline=due(date(2026, 12, 1)))
    board = opening(
        source="LINC", board=True, url="https://l.se/2", deadline=due(date(2027, 2, 28))
    )
    (row,) = listed(cfg, Store.load(tmp_path / "s.json"), own, board)
    assert row.match.opening.deadline.day == date(2027, 2, 28)


def test_a_hidden_opening_stays_hidden_when_its_date_disappears(cfg, tmp_path):
    own = opening(deadline=due(TODAY))
    board = opening(source="LINC", board=True, url="https://l.se/2")
    store = Store.load(tmp_path / "s.json")
    (before,) = listed(cfg, store, own, board)
    (after,) = listed(cfg, store, board, today=date(2026, 12, 24))
    assert after.id == before.id and not after.new


def test_a_year_in_the_address_does_not_make_it_one_listing():
    url = "https://acme.org/programs-2027"
    a = opening("Winter Hackathon", source="events", url=url, board=True)
    b = opening("Research Fellowship", source="training", url=url, board=True)
    assert len(merge([a, b])) == 2


def test_a_boards_date_is_mentioned_beside_the_organisers_rolling():
    own = opening(deadline=Deadline("rolling", quote="rolling basis"))
    board = opening(
        source="LINC", board=True, url="https://l.se/2", deadline=due(date(2026, 12, 30))
    )
    (one,) = merge([own, board])
    assert one.deadline.status == "rolling" and "LINC says 2026-12-30" in one.deadline.note


def test_one_role_in_two_cities_with_country_codes_is_one_row():
    a = opening("SWE Intern (2027)", places=["Lisboa, Lisboa, Portugal"], url="https://c.se/1")
    b = opening(
        "SWE Intern (2027) - London, UK", places=["London, United Kingdom"], url="https://c.se/2"
    )
    c = opening(
        "SWE Intern (2027) - Lisbon, PT", places=["Lisboa, Lisboa, Portugal"], url="https://c.se/3"
    )
    d = opening("SWE Intern (2027) - Query Engines", places=["London"], url="https://c.se/4")
    assert len(merge([a, b, c, d])) == 2


def test_look_alikes_are_counted(cfg, tmp_path):
    body = "\n".join(f"Line {n} about the work and the team." for n in range(40))
    a = opening("Software Engineering Intern, Paris team", body, url="https://c.se/1")
    b = opening("Software Engineering Intern, team Paris", body, url="https://c.se/2")
    rows = listed(cfg, Store.load(tmp_path / "s.json"), a, b)
    assert len(rows) == 2 and run.duplicates(rows) == 1


# -- 7, 9: summers and graduation -----------------------------------------------------------------


def test_graduation_seasons_are_not_when_the_work_is(cfg):
    text = (
        "12 week paid summer internship program.\n"
        "You will graduate between fall 2027 and summer 2028."
    )
    m = judge(opening("Product Management Intern (2027)", text), cfg, TODAY)
    assert m.bottom and "12 weeks in summer 2027" in why(m)


@pytest.mark.parametrize(
    "text,said",
    [
        ("graduating between December 2028 and June 2029", "neither degree fits"),
        ("graduating between fall 2027 and summer 2028", "BSc fits"),
        ("graduating in June 2028", "BSc fits"),
        ("graduating in December 2028", "neither degree fits"),
        ("graduating by Summer 2027 or Summer 2028", "graduation by summer 2028: BSc fits"),
        ("Expected graduation between December 2028 and summer 2031", "MSc fits"),
    ],
)
def test_graduation_months_count(cfg, text, said):
    m = judge(opening(text=text), cfg, TODAY)
    assert said in why(m) and "2000" not in why(m)


# -- 10, 12: "not", and who it is for -------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "You will work in Paris (no need to speak French!)",
        "Finnish language skills are not required",
        "You don't need to be fluent in German",
    ],
)
def test_a_language_that_is_not_needed(cfg, text):
    assert "asks for" not in why(judge(opening(text=text), cfg, TODAY))


@pytest.mark.parametrize(
    "text",
    ["You don't need to be based in Berlin.", "Must be based in Germany, Sweden or Denmark."],
)
def test_a_country_that_is_not_the_only_one(cfg, text):
    assert "only from" not in why(judge(opening(text=text, places=[], remote=True), cfg, TODAY))


@pytest.mark.parametrize(
    "title,text,shown",
    [
        ("Women in AI Hackathon", "The hackathon is open to everyone.", "main"),
        ("Women in AI Hackathon", "Open to women, non-binary people and allies.", "main"),
        ("Product Intern, Women's Health", "", "main"),
        ("Girls in Quant insight day", "For female students only.", "left"),
        ("Women in Finance insight day", "Open to all women.", "left"),
    ],
)
def test_who_a_women_programme_is_open_to(cfg, title, text, shown):
    cfg["me"]["hide_women_only"] = True
    m = judge(opening(title, text), cfg, TODAY)
    assert ("left" if isinstance(m, Left) else "bottom" if m.bottom else "main") == shown


# -- seen on the real list after the fixes ---------------------------------------------------------


@pytest.mark.parametrize(
    "text,said",
    [
        ("from a university in Spain\nDemonstrate strong fundamentals", "a university in Spain"),
        (
            "a quantitative field at a university in the Netherlands graduating in 2027",
            "Netherlands",
        ),
    ],
)
def test_universities_in_another_country(cfg, text, said):
    m = judge(opening(text=text), cfg, TODAY)
    assert m.bottom and why(m).endswith(said)


@pytest.mark.parametrize(
    "text", ["Studying at a university in Europe", "at a university in Germany, Sweden or Denmark"]
)
def test_universities_that_may_be_ours(cfg, text):
    assert not judge(opening(text=text), cfg, TODAY).bottom


def test_two_roles_with_one_text_are_no_look_alikes(cfg, tmp_path):
    body = "\n".join(f"Line {n} about the work and the team." for n in range(40))
    a = opening("Software Engineering Intern", body, url="https://c.se/1")
    b = opening("Software Engineering Intern - Frontend", body, url="https://c.se/2")
    assert run.duplicates(listed(cfg, Store.load(tmp_path / "s.json"), a, b)) == 0


def test_shop_jobs_are_not_worth_a_look(cfg):
    text = "Passar vid sidan av studier"
    at = {"places": ["Stockholm"], "field": "other", "board": True, "only_my_fields": True}
    assert judge(opening("Kassabiträde", text, **at), cfg, TODAY).why == "not a student opening"
    assert judge(opening("Junior utvecklare", text, **at), cfg, TODAY).why == "maybe for students"
