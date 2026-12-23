"""What the last recheck of the list found, in the pages' own words."""

from datetime import date

import pytest

from career_watch import run
from career_watch.config import load_config
from career_watch.deadlines import Deadline, find_deadline
from career_watch.fit import judge
from career_watch.model import Opening
from career_watch.page import SourceStatus, brief, render
from career_watch.sources.feeds import deadline
from career_watch.store import Store

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


def opening(title="Intern", text="", **kw):
    kw.setdefault("places", ["London, UK"])
    kw.setdefault("url", "https://acme.se/1")
    kw.setdefault("field", "tech_ai")
    return Opening(title, "Acme", source="Acme", text=text, **kw)


def match(cfg, text="", title="Intern", today=TODAY, **kw):
    return judge(opening(title, text, **kw), cfg, today)


def why(m):
    return " · ".join(w for _, w in m.points)


def listed(cfg, tmp_path, *openings):
    status = {"Acme": SourceStatus("Acme", read=len(openings))}
    return run.update({"Acme": list(openings)}, status, Store.load(tmp_path / "s"), cfg, TODAY)[0]


def test_weekly_deadlines_never_quote_another_week(cfg):
    at = {"title": "AI Hackathon", "url": "https://hack-nation.ai/", "kind": "hackathon"}
    for today, day in ((TODAY, "2026-12-25"), (date(2026, 12, 26), "2027-01-01")):
        d = match(cfg, today=today, **at).opening.deadline
        assert str(d.day) == day and day in d.quote and "Dec 26" not in d.quote
        assert 'on 2026-12-23 the page said "Next deadline is Sat, Dec 26' in d.note


def test_every_deadline_read_by_hand_has_its_day_in_the_quote(cfg):
    for h in cfg["by_hand"]:
        if day := h.get("deadline", {}).get("day"):
            assert str(day.day) in h["deadline"]["quote"], h["url"]


def test_two_ads_that_ask_for_different_things_are_two_rows(cfg, tmp_path):
    spain = "with a degree from a university in Spain"
    france = "Targeting a 2027 full-time start date"
    a = opening("SWE Intern", spain, places=["Madrid, Spain"], url="https://acme.se/1")
    b = opening("SWE Intern", france, places=["Paris, France"], url="https://acme.se/2")
    c = opening("SWE Intern", spain, places=["Barcelona, Spain"], url="https://acme.se/3")
    rows = listed(cfg, tmp_path, a, b, c)
    assert sorted(len(r.match.opening.places) for r in rows) == [1, 2]
    assert run.duplicates(rows) == 0


@pytest.mark.parametrize(
    "title,text,said",
    [
        (
            "Software Engineer Intern (2027)",
            "Available Terms\nWinter/Spring (January - May 2027)\nSummer (May - September 2027)\n"
            "Ability to commit to a full-time (40 hours/week) for a minimum 12 week internship.",
            "12 weeks, only in spring 2027 or summer 2027",
        ),
        ("Macro Data Analyst Internship", "During the 10-week program in London", "10 weeks"),
        ("Intern", "A ten-week internship in Autumn 2027", "10 weeks, autumn 2027"),
    ],
)
def test_a_long_internship_always_says_how_long(cfg, title, text, said):
    assert said in why(match(cfg, text, title))


def test_a_long_internship_in_only_terms_that_clash_ranks_down(cfg):
    text = "Winter/Spring (January - May 2027)\nSummer (May - September 2027)\n12 week internship"
    points = dict((w, n) for n, w in match(cfg, text).points)
    assert points["12 weeks, only in spring 2027 or summer 2027"] == -25
    also_autumn = text + "\nAutumn (September - December 2027)"
    assert match(cfg, also_autumn).score == match(cfg, text).score + 25


def test_a_preferred_start_and_a_range_of_months_are_shown(cfg):
    text = (
        "full-time, for an internship with a 4 to 12 months duration.\nThe preferred start of the "
        "internship will be January 2027, but we also welcome candidates for other periods in 2027"
    )
    said = why(match(cfg, text))
    assert "4 to 12 months" in said and "spring 2027 preferred, other periods possible" in said


def test_a_swedish_ad_that_wants_a_technical_education_and_a_year_of_it(cfg):
    text = (
        "Studerar en eftergymnasial teknisk utbildning inom IT, maskinteknik eller motsvarande "
        "och har studerat minst ett år.\nHar B-körkort.\nHar möjlighet att jobba 2 dagar i veckan."
    )
    said = why(match(cfg, text, "Student till IT-support", places=["Stockholm"]))
    assert "asks for a driving licence" in said
    assert (
        "asks for 1 year of studies in a technical subject: BSc has the year, MSc the subject, "
        "neither has both" in said
    )
    assert "BSc fits" in why(match(cfg, "Du har studerat minst ett år på högskola"))
    assert "neither degree" in why(match(cfg, "Du har studerat minst tre år på högskola"))
    assert "driving" not in why(match(cfg, "Körkort är meriterande"))


@pytest.mark.parametrize(
    "text",
    [
        "Urval sker löpande, så skicka gärna in din ansökan redan idag!",
        "Applications are reviewed on a rolling basis.",
        "Vi kommer plocka ner annonsen när tillräckligt många kandidater har nått slutskedet",
    ],
)
def test_a_last_day_that_may_come_earlier_says_so(cfg, tmp_path, text):
    d = deadline(text, "application_deadline", "2027-05-11")
    assert d.day == date(2027, 5, 11) and d.rolling
    rows = listed(cfg, tmp_path, opening(deadline=d))
    status = [SourceStatus("Acme", read=1)]
    assert "may close earlier" in render(rows, status, cfg, TODAY)
    assert not deadline("Apply soon.", "application_deadline", "2027-05-11").rolling
    assert find_deadline(f"Apply by 11 May 2027.\n{text}").rolling


def test_an_earlier_deadline_in_the_text_is_mentioned():
    d = deadline("Priority deadline: 30 December 2026", "applicationsClose", "2027-01-08")
    assert d.day == date(2027, 1, 8) and "30 December 2026" in d.note


def test_a_date_without_a_year_is_named_in_the_row(cfg, tmp_path):
    d = find_deadline("Application Window: 17th December - 31st December")
    rows = listed(cfg, tmp_path, opening(deadline=d, posted=date(2026, 12, 17)))
    page = render(rows, [SourceStatus("Acme", read=1)], cfg, TODAY)
    assert "the listing says 31 Dec, without a year" in page
    rows[0].new, rows[0].match.points = True, [(90, "")]
    assert "31 Dec, no year given" in brief(rows, [], cfg, TODAY)


def test_a_deadline_from_a_feed_says_whose_data_it_is(cfg, tmp_path):
    o = opening(deadline=Deadline("date", date(2027, 1, 8), quote="applicationsClose: 2027-01-08"))
    page = render(listed(cfg, tmp_path, o), [SourceStatus("Acme", read=1)], cfg, TODAY)
    assert "Deadline as Acme&#x27;s data gives it: “applicationsClose: 2027-01-08”" in page


@pytest.mark.parametrize(
    "text",
    [
        "You have at least one year of studies remaining.",
        "Preferred qualifications\nAt least 1 year of university education, or equivalent",
        "Preferred qualifications\nA good eye.\nAt least 1 year of university education",
    ],
)
def test_years_that_are_left_or_only_preferred_are_no_demand(cfg, text):
    assert "of studies" not in why(match(cfg, text))


def test_years_of_study_are_counted_when_the_work_starts(cfg):
    text = "for you who have completed at least two years of studies"
    assert "asks for 2 years of studies: BSc fits" in why(match(cfg, text, "Intern Summer 2027"))
    m = match(cfg, text)
    assert "asks for 2 years of studies, BSc has them from June 2027" in why(m)
    assert m.score == match(cfg).score
    three = why(match(cfg, text.replace("two", "three"), "Intern Summer 2027"))
    assert "asks for 3 years of studies, neither degree has them yet" in three
    assert "BSc has them from June 2027" in why(match(cfg, "Required\n" + text))


# -- the final recheck ----------------------------------------------------------------------------


def test_our_own_label_is_not_called_the_sources_words(cfg, tmp_path):
    o = opening("AI Hackathon", url="https://hack-nation.ai/", kind="hackathon")
    page = render(listed(cfg, tmp_path, o), [SourceStatus("Acme", read=1)], cfg, TODAY)
    assert "source&#x27;s words" not in page and "source's words" not in page
    assert "data gives it: “deadlines in the page&#x27;s own script: 2026-12-25”" in page


def test_fall_and_autumn_are_one_word(cfg, tmp_path):
    a = opening("SWE Intern", "graduating between fall 2027 and summer 2028", places=["Berlin"])
    text = "graduating between Autumn 2027 and Summer 2028"
    b = opening("SWE Intern", text, url="https://acme.se/2")
    assert len(listed(cfg, tmp_path, a, b)) == 1


@pytest.mark.parametrize(
    "text,said",
    [
        ("Duration: 3-6 months\nMinimum 3 months internship duration", "3 to 6 months"),
        ("Internship program: 12 - 24 weeks, full-time, part-time", "12 to 24 weeks"),
        ("The minimum length of the Internship must be 12 weeks.", "12 weeks"),
        ("the goal of deployment during your ten weeks.", "10 weeks"),
        ("SEB’s global business during ten weeks.", "10 weeks"),
        ("Internships are 4–6 months and available in London", "4 to 6 months"),
        ("Paid internship\n10 weeks, full-time\nHands-on", "10 weeks"),
        ("During the 10-week program. Part of our summer internship program", "in a summer, year"),
    ],
)
def test_more_ways_to_state_a_length(cfg, text, said):
    assert said in why(match(cfg, text))


def test_a_length_in_the_title(cfg):
    assert "6 months" in why(match(cfg, title="Sales Representative - Internship (6 months)"))


@pytest.mark.parametrize(
    "text",
    [
        "During your first two weeks you meet the team.",
        "You get feedback every 4 weeks, and 6 weeks of holiday.",
        "We have grown for 18 months. 25 days off.",
    ],
)
def test_other_spans_are_no_length(cfg, text):
    assert not any(x in why(match(cfg, text)) for x in ("weeks", "months"))


def test_polish_in_polish(cfg):
    assert "asks for Polish" in why(match(cfg, "Biegle posługujesz się językiem polskim"))


def test_years_of_education(cfg):
    text = "Completed at least two years of education within logistics or Business Administration"
    assert "2 years of studies, BSc has them from June 2027" in why(match(cfg, text))
