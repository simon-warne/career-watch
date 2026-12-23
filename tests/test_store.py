"""One row per opening: across sources, and across runs."""

from datetime import date

import pytest

from career_watch.config import load_config
from career_watch.deadlines import Deadline
from career_watch.fit import judge
from career_watch.model import Opening
from career_watch.store import Store, merge, url_key

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


def opening(title="Investment Intern", org="Monterro", source="Monterro", **kw):
    kw.setdefault("url", f"https://{source.lower()}.example/{title.replace(' ', '-')}")
    kw.setdefault("places", ["Stockholm"])
    return Opening(title, org, source=source, field="vc_startup", **kw)


def due(day):
    return Deadline("date", day, quote=f"apply by {day}")


@pytest.mark.parametrize(
    "a,b",
    [
        ("https://x.se/jobs/1?utm_source=linc", "http://www.x.se/jobs/1/"),
        (
            "https://job-boards.greenhouse.io/imc/jobs/456",
            "https://boards.greenhouse.io/imc/jobs/456?gh_src=x",
        ),
        (
            "https://www.stripe.com/jobs/search?gh_jid=77",
            "https://boards.greenhouse.io/stripe/jobs/77",
        ),
        (
            "https://karma.teamtailor.com/jobs/88-lia/applications/new?promotion=1",
            "https://karma.teamtailor.com/jobs/88-lia-praktik",
        ),
        (
            "https://jobs.ashbyhq.com/parloa/093cbc02-5823-4bbc-a6ac-314bcbc716a1/application",
            "https://jobs.ashbyhq.com/parloa/093cbc02-5823-4bbc-a6ac-314bcbc716a1",
        ),
    ],
)
def test_the_same_page_in_two_spellings(a, b):
    assert url_key(a) == url_key(b)


def test_a_bare_homepage_identifies_nothing():
    assert url_key("https://mavshack.com") is None
    assert url_key("https://mavshack.com/") is None


def test_the_same_role_from_two_sources_is_one_row_with_both_links():
    own = opening(deadline=due(date(2027, 1, 15)))
    board = opening(org="Monterro AB", source="LINC", board=True)
    (one,) = merge([board, own])
    assert one.source == "Monterro"  # the organiser's own listing leads
    assert [s for s, _ in one.links] == ["Monterro", "LINC"]
    assert one.deadline.day == date(2027, 1, 15)


def test_the_same_link_from_two_sources_is_one_row_even_with_another_title():
    own = opening(url="https://careers.monterro.com/jobs/1-investor-intern")
    board = opening(
        "Internship H1",
        source="LINC",
        board=True,
        more_urls=["https://careers.monterro.com/jobs/1"],
    )
    assert len(merge([own, board])) == 1


def test_a_board_fills_in_a_deadline_the_organiser_leaves_out_and_says_so():
    board = opening(source="LINC", board=True, deadline=due(date(2027, 1, 15)))
    (one,) = merge([opening(), board])
    assert one.deadline.day == date(2027, 1, 15) and "LINC" in one.deadline.note


def test_two_sources_that_disagree_keep_the_organisers_date_and_say_so():
    own = opening(deadline=due(date(2027, 1, 15)))
    board = opening(source="LINC", board=True, deadline=due(date(2027, 1, 20)))
    (one,) = merge([own, board])
    assert one.deadline.day == date(2027, 1, 15)
    assert "2027-01-20" in one.deadline.note


def test_one_company_with_the_same_role_in_two_cities_is_one_row():
    a = opening(url="https://m.se/1", places=["Stockholm"])
    b = opening(url="https://m.se/2", places=["Oslo"])
    (one,) = merge([a, b])
    assert one.places == ["Stockholm", "Oslo"] and len(one.links) == 2


def test_two_rounds_with_different_deadlines_stay_two_rows():
    a = opening(url="https://m.se/1", deadline=due(date(2027, 1, 11)))
    b = opening(url="https://m.se/2", deadline=due(date(2027, 2, 11)))
    assert len(merge([a, b])) == 2


def test_one_role_whose_title_names_the_city_is_one_row():
    a = opening(
        "SWE Intern (2027 Start) - Aarhus", url="https://m.se/1", places=["Aarhus, Denmark"]
    )
    b = opening("SWE Intern (2027 Start) - Berlin", url="https://m.se/2", places=["Berlin"])
    (one,) = merge([a, b])
    assert one.title == "SWE Intern (2027 Start)" and one.places == ["Aarhus, Denmark", "Berlin"]


def test_two_events_in_different_cities_on_different_days_stay_two_rows():
    a = opening("ETHGlobal Lisbon 2027", places=["Lisbon"], starts=date(2027, 4, 1))
    b = opening("ETHGlobal Cannes 2027", places=["Cannes"], starts=date(2027, 7, 1))
    assert len(merge([a, b])) == 2


def test_an_organiser_named_in_only_one_of_the_titles_is_no_difference():
    own = opening("BCG Visiting Associate internship", "BCG", "BCG Sweden")
    board = opening("Visiting Associate Internship", "BCG", "HankInvest", board=True, places=[])
    assert len(merge([own, board])) == 1


def test_two_dates_of_one_course_with_one_application_are_one_row():
    link = "https://course.org/apply"
    due_day = due(date(2027, 1, 11))
    jan, feb = date(2027, 1, 19), date(2027, 2, 8)
    a = opening("Career bootcamp, 19 January", url=link, deadline=due_day, starts=jan)
    b = opening("Career bootcamp, 8 February", url=link, deadline=due_day, starts=feb)
    (one,) = merge([a, b])
    assert one.also == ["Career bootcamp, 8 February"]


def test_different_competitions_on_one_page_stay_apart():
    page = ["https://atiner.gr/competitions"]
    a = opening("Economics Competition", "Athens Institute", "SC", board=True, more_urls=page)
    b = opening("Physics Competition", "Athens Institute", "SC", board=True, more_urls=page)
    assert len(merge([a, b])) == 2


def rows(store, openings, cfg, today=TODAY, failed=()):
    kept = [judge(o, cfg, today) for o in merge(openings)]
    return store.update(kept, today, failed=set(failed), judge=lambda o: judge(o, cfg, today))


def test_a_second_run_adds_nothing(tmp_path, cfg):
    found = [opening(), opening("Venture Analyst"), opening(source="LINC", board=True)]
    first = rows(Store.load(tmp_path / "s.json"), found, cfg)
    store = Store.load(tmp_path / "s.json")
    rows(store, found, cfg)
    store.save()
    again = Store.load(tmp_path / "s.json")
    second = rows(again, found, cfg)
    assert again.added == 0 and len(second) == len(first) == 2
    assert len({r.id for r in second}) == 2


def test_an_opening_with_no_organiser_and_only_a_homepage_is_remembered(tmp_path, cfg):
    found = [opening("Career Accelerator", org="", url="https://computefellows.org/")]
    store = Store.load(tmp_path / "s.json")
    rows(store, found, cfg)
    rows(store, found, cfg)
    assert store.added == 1


def test_a_new_opening_is_marked_new_but_not_on_the_very_first_run(tmp_path, cfg):
    store = Store.load(tmp_path / "s.json")
    assert [r.new for r in rows(store, [opening()], cfg)] == [False]
    store.save()
    store = Store.load(tmp_path / "s.json")
    both = rows(store, [opening(), opening("Venture Analyst")], cfg)
    assert {r.match.opening.title: r.new for r in both} == {
        "Investment Intern": False,
        "Venture Analyst": True,
    }


def test_a_renamed_opening_keeps_its_id(tmp_path, cfg):
    store = Store.load(tmp_path / "s.json")
    (before,) = rows(store, [opening(url="https://m.se/jobs/1")], cfg)
    store.save()
    store = Store.load(tmp_path / "s.json")
    (after,) = rows(store, [opening("Investment Internship", url="https://m.se/jobs/1")], cfg)
    assert before.id == after.id and store.added == 0


def test_an_opening_stays_when_its_source_fails_and_goes_when_it_is_taken_down(tmp_path, cfg):
    store = Store.load(tmp_path / "s.json")
    rows(store, [opening()], cfg)
    store.save()
    down = Store.load(tmp_path / "s.json")
    (row,) = rows(down, [], cfg, failed=["Monterro"])
    assert row.stale_since == TODAY
    gone = Store.load(tmp_path / "s.json")
    assert rows(gone, [], cfg) == []
