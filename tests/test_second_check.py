"""What the second listing check found wrong, in the words of the pages it read."""

import json
from datetime import date

import pytest

from career_watch.config import load_config
from career_watch.deadlines import Deadline
from career_watch.fit import judge
from career_watch.model import Opening
from career_watch.sources import PARSERS

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


def match(cfg, text="", title="Intern", **kw):
    kw.setdefault("places", ["Paris, France"])
    kw.setdefault("url", "https://acme.se/1")
    return judge(
        Opening(title, "Acme", source="Acme", text=text, field="tech_ai", **kw), cfg, TODAY
    )


def why(m):
    return " · ".join(w for _, w in m.points)


# -- when it starts -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "This is a 6-month internship in Paris starting January 2027.",
        "The program runs from January to May 2027.",
        "Available to complete a 6-month internship beginning in February, March, April, May, or "
        "June 2027",
        "you join the team during spring 2027. Stay with us for a summer job in summer 2027.",
        "The preferred start of the internship will be January 2027",
        "with a starting date in March 2027",
    ],
)
def test_a_start_month_in_term_counts_as_term(cfg, text):
    assert "during term, spring 2027" in why(match(cfg, text))


@pytest.mark.parametrize(
    "text",
    [
        "We start reviewing applications in January 2027.",
        "Applications are open from January 2027.",
        "starting in January or August 2027",
        "Start in September 2027",
        "Our fund started in January 2027",
    ],
)
def test_other_months_do_not(cfg, text):
    assert "spring 2027" not in why(match(cfg, text))


def test_full_time_is_only_said_when_the_listing_says_it(cfg):
    text = "Internship starting January 2027."
    assert "full-time" not in why(match(cfg, text))
    assert "full-time during term, spring 2027" in why(match(cfg, text, hours="full_time"))


def test_a_listing_for_a_coming_term_is_not_old(cfg):
    text = "This is a 6-month internship starting September 2027."
    assert "posted" not in why(match(cfg, text, posted=date(2024, 5, 28)))
    assert "posted" in why(match(cfg, "A 6-month internship.", posted=date(2024, 5, 28)))


def test_unpaid_is_said(cfg):
    assert "unpaid" in why(match(cfg, "The internship is unpaid."))
    assert "unpaid" not in why(match(cfg, "We offer 25 days of leave, paid. No unpaid overtime."))


# -- who it is for --------------------------------------------------------------------------------


def test_second_year_of_a_longer_course(cfg):
    schroders = (
        "As long as you’re in your first year of your undergraduate studies (or second year for "
        "students on a four-year course), you’re eligible to apply."
    )
    said = why(match(cfg, schroders))
    assert "MSc fits" in said and "BSc" not in said


def test_a_technical_subject_and_a_fitting_year_must_be_the_same_degree(cfg):
    qube = "Penultimate or final year students pursuing a Bachelor's, or PhD in a STEM discipline"
    m = match(cfg, qube)
    assert "in a technical subject: BSc has the year, MSc the subject, neither has both" in why(m)
    assert "fits" not in why(m)
    anyone = "Penultimate year students in any subject, for example engineering or economics"
    assert "BSc fits" in why(match(cfg, anyone))
    cfg["me"]["degrees"][0]["technical"] = True
    assert "BSc fits" in why(match(cfg, qube))


def test_a_full_time_job_right_after_graduation(cfg):
    m = match(cfg, "Targeting a 2027 full-time start date")
    assert m.bottom and "2027" in why(m)
    assert not match(cfg, "Targeting a 2028 full-time start date").bottom


def test_based_is_not_a_bachelors_degree(cfg):
    nabla = "WHERE YOU'LL BE BASED\nParis\nCurrently pursuing a Master's degree in marketing"
    assert "asks for master's students" in why(match(cfg, nabla))


def test_ideally_in_your_final_year_is_no_demand(cfg):
    text = "Ideally you are a final-year student, but gap-year students are welcome too."
    assert not match(cfg, text).bottom


def test_final_year_with_other_periods_is_not_ruled_out(cfg):
    norvestor = (
        "looking for final-year Bachelor's or Master's students. The preferred start of the "
        "internship will be January 2027, but we also welcome candidates available for other "
        "periods in 2027."
    )
    m = match(cfg, norvestor)
    assert not m.bottom and "BSc is from August 2027" in why(m)
    assert "during term" not in why(m)  # another period is possible
    assert match(cfg, "looking for final-year students, starting January 2027").bottom


@pytest.mark.parametrize(
    "text,points",
    [
        ("fluent in English, and German or Dutch.", "fluent_language"),  # German is enough
        ("fluent in English, and German and Dutch.", "other_language"),
        ("fluent in Dutch or English", None),
    ],
)
def test_languages_after_a_comma_and_with_or(cfg, text, points):
    said = [n for n, w in match(cfg, text).points if "asks for" in w]
    assert said == ([cfg["points"][points]] if points else [])


# -- the sources ----------------------------------------------------------------------------------


def test_hybrid_at_ashby_is_not_remote():
    job = {
        "title": "Intern",
        "jobUrl": "https://jobs.ashbyhq.com/a/1",
        "location": "Paris",
        "isRemote": True,
        "workplaceType": "Hybrid",
    }
    spec = {"name": "Alan", "type": "ashby"}
    (hybrid,) = PARSERS["ashby"](json.dumps({"jobs": [job]}), spec)
    (remote,) = PARSERS["ashby"](json.dumps({"jobs": [job | {"workplaceType": "Remote"}]}), spec)
    (unsaid,) = PARSERS["ashby"](json.dumps({"jobs": [job | {"workplaceType": None}]}), spec)
    assert (hybrid.remote, remote.remote, unsaid.remote) == (False, True, True)


def test_weekly_deadlines_read_by_hand_give_the_next_one(cfg):
    due = {
        "days": [date(2026, 12, 18), date(2026, 12, 25), date(2027, 1, 1)],
        "time": "23:59 PT",
        "field": "deadlines in the script",
    }
    cfg["by_hand"] = [{"url": "https://hack-nation.ai/", "read": TODAY, "deadline": due}]
    at = {"title": "AI Hackathon", "url": "https://hack-nation.ai/", "kind": "hackathon"}
    o = match(cfg, **at).opening
    assert (o.deadline.day, o.deadline.time) == (date(2026, 12, 25), "23:59 PT")
    assert "one of 3" in o.deadline.note
    last = judge(o, cfg, date(2027, 1, 2))
    assert last.why == "deadline passed"


def test_a_note_on_a_page_item_is_shown(saved, specs):
    (o,) = PARSERS["page"](saved("schroders.html"), specs["Schroders"])
    assert o.places == [] and "two-week window" in o.deadline.note
    assert o.deadline == Deadline("not_open", quote=o.deadline.quote, note=o.deadline.note)


def test_an_event_with_weekly_deadlines_keeps_its_id(tmp_path, cfg):
    from career_watch.store import Store

    def run(store, day, today):
        due = Deadline("date", day, quote="Next deadline") if day else Deadline()
        at = {"starts": date(2027, 2, 27), "deadline": due, "kind": "hackathon"}
        m = match(cfg, title="AI Hackathon", url="https://hack-nation.ai/", **at)
        return store.update([m], today, set(), lambda o: judge(o, cfg, today))[0].id

    store = Store.load(tmp_path / "s.json")
    first = run(store, None, TODAY)
    assert run(store, date(2026, 12, 25), TODAY) == first
    assert run(store, date(2027, 1, 1), date(2026, 12, 26)) == first


# -- what its recheck found ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "The program runs from January to May 2027 and it will run 50% alongside your studies.",
        "6 months of part-time availability from February 2027 onwards",
    ],
)
def test_part_time_in_the_text_is_no_clash_with_the_term(cfg, text):
    assert "during term" not in why(match(cfg, text))


def test_the_length_is_shown_beside_the_term_and_in_weeks(cfg):
    assert "6 months" in why(match(cfg, "This is a 6-month internship starting January 2027."))
    assert "you want 5 weeks at most" in why(match(cfg, "A 6-month internship starting July 2027"))


def test_a_technical_subject_that_is_only_desired(cfg):
    text = "Penultimate year student with a degree in computer science (desired but not necessary)"
    assert "BSc fits" in why(match(cfg, text))


@pytest.mark.parametrize(
    "text",
    [
        "in the penultimate year of study in mathematics, physics, econometrics or a related field",
        "Penultimate year students in a technical discipline with a focus on Quantitative Finance",
    ],
)
def test_technical_subjects_in_other_words(cfg, text):
    said = why(match(cfg, text))
    assert "BSc fits" not in said and "neither has both" in said


def test_other_seasons_in_the_text_are_not_the_start(cfg):
    for text in (
        "The next recruitment season begins in Summer 2027",
        "a degree obtained by summer 2027",
    ):
        assert "posted" in why(match(cfg, text, posted=date(2026, 5, 1))), text


def test_an_internship_for_another_schools_students(cfg):
    m = match(cfg, title="Software Engineer Internship for HPI Students")
    assert m.bottom and "HPI students" in why(m)
    assert not match(cfg, title="AI internship for students").bottom
