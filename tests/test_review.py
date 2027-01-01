"""The M4 code review's findings, each reproduced before it was fixed."""

from datetime import date

import httpx
import pytest

from career_watch import hub, page, run
from career_watch.config import load_config
from career_watch.deadlines import Deadline, find_deadline, from_field
from career_watch.fit import Left, judge
from career_watch.http import Fetcher
from career_watch.model import Opening
from career_watch.page import SourceStatus
from career_watch.sources import next_page, urls
from career_watch.store import Row, Store, merge, url_key

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


def opening(title="Intern", text="", source="Acme", **kw):
    kw.setdefault("places", ["Malmö, Sweden"])
    kw.setdefault("url", "https://acme.se/1")
    kw.setdefault("field", "tech_ai")
    return Opening(title, kw.pop("org", "Acme"), source=source, text=text, **kw)


def why(m):
    assert not isinstance(m, Left), m
    return " · ".join(w for _, w in m.points)


def due(day):
    return Deadline("date", day, quote=f"apply by {day}")


# -- 1, 13, 14, 15: what is left out --------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "Explore HRT",
        "Discover DRW - London",
        "Career Kickstarter - Tech",
        "FutureFocus: Quants 2027",
        "Aarhus Networking event",
        "Academy Coffee Chats — Class of 2029 (EMEA)",
    ],
)
def test_student_events_are_recognised(cfg, title):
    assert judge(opening(title), cfg, TODAY).kind in ("spring_week", "event")


def test_a_title_we_do_not_know_whose_text_is_for_students_is_reported(cfg):
    text = "Open to students in their first two years of university."
    assert judge(opening("The Launchpad", text), cfg, TODAY).why == "maybe for students"
    assert judge(opening("Data Engineer"), cfg, TODAY).why == "not a student opening"


@pytest.mark.parametrize(
    "title",
    [
        "Chief of Staff / Founder's Associate",
        "Working Student - Lead Generation",
        "Internal Communications Intern",
        "Machine Learning Intern (BSc, MSc or PhD)",
    ],
)
def test_words_that_hid_fitting_roles(cfg, title):
    why(judge(opening(title), cfg, TODAY))


def test_words_that_should_still_hide(cfg):
    for title in ("Senior Venture Analyst", "PhD Research Intern", "Counsel, Competition"):
        assert isinstance(judge(opening(title), cfg, TODAY), Left), title
    assert judge(opening("Product Manager, New Grad (2027)"), cfg, TODAY).bottom


def test_an_opening_that_still_takes_applications_has_not_already_started(cfg):
    winter = opening("Winter 2026 Case Competition", deadline=due(date(2026, 12, 27)))
    why(judge(winter, cfg, TODAY))
    why(judge(opening("Winter Internship 2026/27"), cfg, TODAY))
    began = opening(
        "AI Workshop", kind="event", starts=date(2026, 12, 10), deadline=due(date(2027, 1, 12))
    )
    why(judge(began, cfg, TODAY))
    assert judge(opening("Autumn 2026 Internship"), cfg, TODAY).why == "already started"


def test_a_full_time_student_job_is_not_part_time(cfg):
    at_home = {"places": ["Stockholm"]}
    o = opening("Student till IT-support", hours="full_time", **at_home)
    assert judge(o, cfg, TODAY).kind == "job"
    o = opening("Working Student, Data", hours="full_time", **at_home)
    assert judge(o, cfg, TODAY).kind == "part_time"  # the title is clear, the field a default


# -- 2: Student Competitions ----------------------------------------------------------------------


def test_student_competitions_gets_one_filtered_request(cfg):
    spec = next(s for s in cfg["sources"] if s["type"] == "studentcompetitions")
    (url,) = urls(spec)
    assert all(f"{name}%5B%5D=" in url for name in ("education_level", "category", "region"))
    more = '{"data": [], "links": {"next": "https://studentcompetitions.com/api/v1/x?page=2"}}'
    assert next_page("studentcompetitions", url, more) is None


# -- 3, 4, 16-19: deadlines -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Apply now for our summer internship from 1 June until 31 August 2027",
        "Sök sommarjobb hos oss från 1 juni till 31 augusti 2027",
        "The last day of the internship is 31 July 2027",
        "Applications will be reviewed by 15 March 2027",
        "Submit your application and we will get back to you by 15 March 2027",
        "Applications must be received at least two weeks before 1 March 2027",
        "Offer deadline: 15 March 2027",
        "Visa application deadline: 1 April 2027",
        "Application deadlines: 1 December 2026 and 1 February 2027",
        "Deadline 15 December 2026 (extended to 31 January 2027)",
    ],
)
def test_dates_that_are_not_the_deadline(text):
    assert find_deadline(text).status == "unknown"


def test_several_deadlines_in_one_sentence_are_shown():
    note = find_deadline("Application deadlines: 1 December 2026 and 1 February 2027").note
    assert "1 December 2026 and 1 February 2027" in note


@pytest.mark.parametrize(
    "text,day",
    [
        ("Applications are open from 1 December 2026 until 15 January 2027", date(2027, 1, 15)),
        ("Submit your completed application by 15 January 2027", date(2027, 1, 15)),
        ("Skicka ansökan med CV och examensbevis senast 31 januari 2027", date(2027, 1, 31)),
        ("Sista ansökningsdag är 31/1 2027", date(2027, 1, 31)),
        ("Please send your CV to us no later than October 18, 2026.", date(2026, 10, 18)),
        ("The last day to apply is 10 January 2027.", date(2027, 1, 10)),
        ("Sista dag att söka är den 10 januari 2027", date(2027, 1, 10)),
        ("Final application deadline: 10 January 2027", date(2027, 1, 10)),
        (
            "Applications close 10 January 2027 and the course starts 1 March 2027",
            date(2027, 1, 10),
        ),
    ],
)
def test_deadlines_that_are_stated(text, day):
    assert find_deadline(text).day == day


def test_a_clock_time_in_a_feed_is_kept_with_its_zone():
    d = from_field("application_deadline", "2027-01-01T00:45:00-05:00")
    assert d.time == "00:45 UTC-05:00"
    for filler in ("2027-01-01", "2027-01-01T00:00:00", "2027-01-01T23:59:59Z"):
        assert from_field("application_deadline", filler).time is None


def test_a_time_is_not_taken_from_the_next_line_or_from_a_date():
    d = find_deadline("Application deadline: 15 January 2027\n20.01.2027 Interviews")
    assert (d.day, d.time) == (date(2027, 1, 15), None)


@pytest.mark.parametrize(
    "text,status",
    [
        ("We do not review applications on a rolling basis", "unknown"),
        ("Internships start on a rolling basis", "unknown"),
        ("We may extend the contractor engagement on a rolling basis", "unknown"),
        ("Applications are reviewed on a rolling basis", "rolling"),
        ("We hire on a rolling basis", "rolling"),
        ("There is no fixed deadline", "rolling"),
    ],
)
def test_rolling_only_when_it_is_about_applying(text, status):
    assert find_deadline(text).status == status


# -- 5: summer and busy periods ------------------------------------------------------------------


@pytest.mark.parametrize(
    "title,text",
    [
        ("Trading Intern", "10 week programme, starting 21 June 2027 - 27 August 2027"),
        ("Product Management Intern (2027)", "12 week paid summer internship"),
        ("Intern, summer 2027", "10 week internship. See also Summer 2026 https://acme.com/2027"),
    ],
)
def test_long_summers_are_found_however_they_are_written(cfg, title, text):
    m = judge(opening(title, text), cfg, TODAY)
    assert m.ask or m.bottom, why(m)


def test_dates_in_the_text_that_clash_with_a_busy_period(cfg):
    m = judge(
        opening("AI Intern", "The internship runs 9 August 2027 to 27 August 2027"), cfg, TODAY
    )
    assert "clashes with a trip" in why(m)
    m = judge(opening("AI Intern", "The office opened 9 August 2027 to 27 August 2027"), cfg, TODAY)
    assert "a trip" not in why(m)


# -- 6, 8-10, 20, 21: merging and remembering -----------------------------------------------------


def listed(cfg, *openings, failed=(), store=None, path=None):
    """One run over these openings, by source."""
    found = {}
    for o in openings:
        found.setdefault(o.source, []).append(o)
    status = {name: SourceStatus(name, read=len(os)) for name, os in found.items()}
    status |= {name: SourceStatus(name, error="down") for name in failed}
    for name in failed:
        found[name] = []
    return run.update(found, status, store or Store.load(path), cfg, TODAY)[0]


def test_one_citys_rule_does_not_sink_the_other(cfg, tmp_path):
    title = "Software Engineer Internship (2027 Start)"
    ams = opening(title, places=["Amsterdam"], url="https://a.se/jobs/1")
    ldn = opening(
        title, "10 weeks internship in summer 2027", places=["London"], url="https://a.se/jobs/2"
    )
    for order in ((ams, ldn), (ldn, ams)):
        rows = listed(cfg, *order, path=tmp_path / "none.json")
        said = [next(w for _, w in r.match.points if "round" in w) for r in rows]
        assert sorted((r.match.opening.places, w) for r, w in zip(rows, said, strict=True)) == [
            (["Amsterdam"], "2027 round: no season, length not stated"),
            (["London"], "2027 round: summer 2027, 10 weeks"),
        ]
        assert run.duplicates(rows) == 0


def own_and_board():
    own = opening(
        "Investment Intern",
        source="Monterro",
        org="Monterro",
        places=["Stockholm"],
        deadline=due(date(2027, 1, 15)),
    )
    board = opening(
        "Investment Intern",
        source="LINC",
        org="Monterro",
        places=["Stockholm"],
        board=True,
        url="https://linc.se/p/9",
    )
    return own, board


@pytest.mark.parametrize("still_on_linc", [True, False])
def test_a_merged_opening_survives_when_one_of_its_sources_fails(cfg, tmp_path, still_on_linc):
    own, board = own_and_board()
    path = tmp_path / "s.json"
    store = Store.load(path)
    (before,) = listed(cfg, own, board, store=store)
    store.save()
    store = Store.load(path)
    filler = opening("Other Intern", source="LINC", url="https://linc.se/p/1", org="Other")
    now = [board, filler] if still_on_linc else [filler]
    rows = {r.id: r for r in listed(cfg, *now, failed=["Monterro"], store=store)}
    kept = rows[before.id]
    assert kept.match.opening.deadline.day == date(2027, 1, 15) and kept.stale_since == TODAY


def test_what_the_organiser_has_closed_is_not_shown_via_a_board(cfg, tmp_path):
    own, board = own_and_board()
    own.deadline = due(date(2026, 12, 20))
    assert listed(cfg, own, board, path=tmp_path / "s.json") == []


def test_a_boards_old_date_does_not_hide_what_the_organiser_still_lists(cfg, tmp_path):
    own, board = own_and_board()
    own.deadline, board.deadline = Deadline(), due(date(2026, 10, 1))
    assert len(listed(cfg, own, board, path=tmp_path / "s.json")) == 1


def test_a_malformed_link_does_not_stop_the_run(cfg, tmp_path):
    bad = "https://[email protected]/jobb"
    assert url_key(bad) is None
    o = opening(org="", url=bad, more_urls=[bad])
    (row,) = listed(cfg, o, path=tmp_path / "s.json")
    page.render([row], [], cfg, TODAY)
    hub.text_of([row], cfg, TODAY, TODAY)


def test_any_error_in_one_source_stays_its_own(cfg, monkeypatch):
    def broken(fetcher, spec):
        raise {"A": OSError, "B": RecursionError, "C": httpx.InvalidURL}[spec["name"]]("no")

    monkeypatch.setattr(run, "read", broken)
    fetcher = Fetcher(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    _, status = run.collect(fetcher, [{"name": n} for n in "ABC"])
    assert all(s.error for s in status.values())


def test_hiding_one_round_does_not_hide_the_next(cfg, tmp_path):
    one = opening(
        "AI Fellowship", url="https://a.org/apply?round=1", deadline=due(date(2026, 12, 28))
    )
    two = opening(
        "AI Fellowship", url="https://a.org/apply?round=2", deadline=due(date(2027, 2, 28))
    )
    path = tmp_path / "s.json"
    store = Store.load(path)
    first = {r.match.opening.deadline.day: r.id for r in listed(cfg, one, two, store=store)}
    assert len(first) == 2
    store.save()
    (left,) = listed(cfg, two, store=Store.load(path))
    assert left.id == first[date(2027, 2, 28)]


def test_a_new_round_on_the_same_page_is_a_new_opening(cfg, tmp_path):
    path = tmp_path / "s.json"
    store = Store.load(path)
    (old,) = listed(cfg, opening("AI Fellowship", deadline=due(TODAY)), store=store)
    store.save()
    store = Store.load(path)
    later = date(2026, 12, 24)
    found = {"Acme": [opening("AI Fellowship", deadline=due(date(2027, 6, 1)))]}
    rows, _ = run.update(found, {"Acme": SourceStatus("Acme", 1)}, store, cfg, later)
    assert rows[0].id != old.id and rows[0].new


def test_an_extended_deadline_keeps_the_id(cfg, tmp_path):
    path = tmp_path / "s.json"
    store = Store.load(path)
    (old,) = listed(cfg, opening("AI Fellowship", deadline=due(date(2027, 1, 10))), store=store)
    store.save()
    (now,) = listed(
        cfg, opening("AI Fellowship", deadline=due(date(2027, 1, 20))), store=Store.load(path)
    )
    assert now.id == old.id


def test_different_things_on_one_page_stay_apart_across_sources():
    url = "https://acme.org/programs"
    a = opening("Winter Hackathon", source="events", url=url, kind="hackathon", board=True)
    b = opening("Research Fellowship", source="training", url=url, kind="programme", board=True)
    assert len(merge([a, b])) == 2


# -- 7, 23: places --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "place,tier",
    [
        ("London, Paris, Hong Kong, Tokyo", "europe"),
        ("Stockholm or New York", "stockholm"),
        ("New York, USA or Berlin, Germany", "europe"),
        ("Paris, Texas, USA", "outside"),
        ("London, Ontario, Canada", "outside"),
        ("New York, Tokyo", "outside"),
        ("Remote, Sweden", "remote"),
        ("Remote - Europe", "remote"),
        ("Remote, Germany", "europe"),
    ],
)
def test_places_in_one_string(cfg, place, tier):
    m = judge(opening("AI Fellowship", places=[place], funded=True), cfg, TODAY)
    assert m.place == tier


# -- 11: who may apply ----------------------------------------------------------------------------


def test_an_open_ended_year_is_named_as_such(cfg):
    m = judge(opening(text="Graduating by 2028"), cfg, TODAY)
    assert "asks for graduation by 2028: BSc fits" in why(m)


def test_a_programme_with_an_experienced_mentor_is_not_for_somebody_else(cfg):
    text = "Teams of three, supervised by an experienced researcher, take on a project."
    assert "aimed at" not in why(judge(opening("AI Fellowship", text), cfg, TODAY))


@pytest.mark.parametrize(
    "text,bottom",
    [
        ("Pursuing a degree in Economics, starting January 2027", False),
        ("You are invited to a graduation ceremony in August 2027", False),
        ("Expected graduation 2029, 2030 or 2031", False),
        ("Graduating no sooner than December 2027", False),
        ("You are a second- or final-year student", False),
        ("Expected graduation in 2027", True),
        ("Completing your degree in 2027", True),
        ("Graduating between December 2026 and June 2027", True),
        ("You are a final-year student", True),
    ],
)
def test_who_may_apply(cfg, text, bottom):
    assert judge(opening(text=text), cfg, TODAY).bottom is bottom


# -- 22, 24: counting and the hub -----------------------------------------------------------------


def test_publishers_are_counted_once_and_only_if_they_answered():
    status = [
        SourceStatus("AISafety.com jobs", 5, 5, publisher="AISafety.com"),
        SourceStatus("AISafety.com events", 5, 5, publisher="AISafety.com"),
        SourceStatus("Acme", 3, 2),
        SourceStatus("Down", 0, 4, error="HTTP 500"),
        SourceStatus("Empty", 0, 4, warning="suddenly empty"),
    ]
    assert page.live(status) == ["AISafety.com", "Acme"]


def test_a_source_with_nothing_says_so(cfg, tmp_path):
    status = {"Acme": SourceStatus("Acme", read=0)}
    run.update({"Acme": []}, status, Store.load(tmp_path / "s.json"), cfg, TODAY)
    assert status["Acme"].text == "nothing listed"


def test_what_the_hub_gets_is_safe_to_paste(cfg):
    o = opening("AI <img src=x onerror=alert(1)> Intern", org="A\nB", url="javascript:alert(1)")
    row = Row("1", judge(o, cfg, TODAY), first_seen=TODAY)
    empty = hub.text_of([], cfg, TODAY, TODAY)
    text = hub.text_of([row], cfg, TODAY, TODAY)
    assert "A B" in text and "javascript:" not in text and "<img" not in text
    # A line for the brief and two boxes, where the empty one has "(none)" twice.
    assert text.count("\n") == empty.count("\n") + 1


# -- after the review ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title,text,shown",
    [
        (
            "Career Kickstarter: Women in Tech 2027",
            "You are a:\nFemale-identifying student;",
            "left",
        ),
        ("Women in Finance insight day", "Open to women in their first year", "left"),
        ("Women@Firm insight event", "For students from all study fields.", "bottom"),
        ("Women in Finance insight day", "All genders are welcome.", "main"),
        ("AI Intern", "We encourage applications from women and other groups.", "main"),
    ],
)
def test_programmes_only_for_women_can_be_hidden(cfg, title, text, shown):
    assert not isinstance(judge(opening(title, text), cfg, TODAY), Left)  # shown by default
    cfg["me"]["hide_women_only"] = True
    m = judge(opening(title, text), cfg, TODAY)
    assert ("left" if isinstance(m, Left) else "bottom" if m.bottom else "main") == shown


def test_remote_within_the_us_is_outside(cfg):
    o = opening("AI Accelerator", places=["Seattle, San Francisco, Remote"], funded=True)
    assert judge(o, cfg, TODAY).place == "outside"
    o.places = ["London, New York, Remote"]
    assert judge(o, cfg, TODAY).place == "europe"
