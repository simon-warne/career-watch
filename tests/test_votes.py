"""PRD v2 §5: likes and dislikes, the shortlist, undo, and suggestions with evidence."""

import re
from datetime import date

import pytest

from career_watch import hub, page, run
from career_watch.config import load_config
from career_watch.deadlines import Deadline
from career_watch.fit import judge
from career_watch.model import Opening
from career_watch.page import SourceStatus
from career_watch.store import Store
from career_watch.votes import Votes, suggestions

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    cfg = load_config("config.yaml", "my.example.yaml")
    cfg["sources"] = []
    return cfg


def opening(title="AI Intern", n=1, **kw):
    kw.setdefault("places", ["Stockholm"])
    kw.setdefault("field", "tech_ai")
    return Opening(title, kw.pop("org", "Acme"), f"https://acme.se/{n}", "Acme", **kw)


@pytest.fixture
def go(cfg, tmp_path):
    """One run over these openings, with the votes there are. Returns (rows, store, votes)."""

    def once(*openings, day=TODAY, error=None):
        store = Store.load(tmp_path / "openings.json")
        votes = Votes(tmp_path / "votes.json")
        status = {"Acme": SourceStatus("Acme", read=len(openings), error=error)}
        found = {"Acme": [] if error else list(openings)}
        rows, _ = run.update(found, status, store, cfg, day, votes)
        store.save()
        return rows, store, votes

    return once


def by_title(rows, title):
    (one,) = [r for r in rows if r.match.opening.title == title]
    return one


def test_votes_survive_the_next_run(go, cfg):
    three = [opening("AI Intern", 1), opening("ML Intern", 2), opening("Data Intern", 3)]
    rows, _, votes = go(*three)
    votes.set(by_title(rows, "AI Intern"), "like", TODAY)
    votes.set(by_title(rows, "ML Intern"), "dislike", TODAY)

    rows, _, _ = go(*three, day=date(2026, 12, 30))
    assert {r.match.opening.title: r.vote for r in rows} == {
        "AI Intern": "like",
        "ML Intern": "dislike",
        "Data Intern": None,
    }
    assert [r.match.opening.title for r in page.shortlist(rows)] == ["AI Intern"]
    assert "ML Intern" not in {r.match.opening.title for r in page.on_page(rows, cfg)}


def test_a_vote_can_be_changed_and_undone(go):
    rows, _, votes = go(opening())
    votes.set(rows[0], "dislike", TODAY)
    votes.set(rows[0], "like", TODAY)
    assert votes.of(rows[0].id) == "like"
    votes.set(rows[0], None, TODAY)
    assert votes.of(rows[0].id) is None and votes.all == {}
    assert go(opening())[0][0].vote is None
    with pytest.raises(ValueError):
        votes.set(rows[0], "love", TODAY)


def test_a_vote_saved_by_another_program_is_not_lost(go):
    rows, _, votes = go(opening("AI Intern", 1), opening("ML Intern", 2))
    other = Votes(votes.path)
    votes.set(rows[0], "like", TODAY)
    other.set(rows[1], "dislike", TODAY)
    votes.reload()
    assert {votes.of(r.id) for r in rows} == {"like", "dislike"}


def test_a_votes_file_that_cannot_be_read_stops_the_run_and_is_kept(tmp_path):
    path = tmp_path / "votes.json"
    path.write_text('{"abc": {"vote": "li')
    with pytest.raises(ValueError, match="votes.json"):
        Votes(path)
    assert path.read_text() == '{"abc": {"vote": "li'


def test_a_disliked_opening_is_hidden_everywhere_but_can_be_found(go, cfg):
    soon = Deadline("date", date(2026, 12, 28), quote="Apply by 28 December 2026")
    rows, _, votes = go(opening(deadline=soon), opening("ML Intern", 2, deadline=soon))
    votes.set(by_title(rows, "AI Intern"), "dislike", TODAY)
    votes.apply(rows, TODAY)
    assert [r.match.opening.title for r in page.closing(rows, cfg, TODAY)] == ["ML Intern"]
    assert "AI Intern" not in hub.text_of(rows, cfg, TODAY, TODAY)
    html = page.render(rows, [], cfg, TODAY)
    hidden = html[html.index("Hidden by you") :]
    assert "AI Intern" in hidden and "AI Intern" not in html[: html.index("Hidden by you")]


def test_the_shortlist_stands_on_top_soonest_first(go, cfg):
    def due(day):
        return Deadline("date", day, quote=f"Apply by {day}")

    three = [
        opening("AI Intern", 1),
        opening("ML Intern", 2, deadline=due(date(2027, 2, 1))),
        opening("Data Intern", 3, deadline=due(date(2027, 1, 15))),
    ]
    rows, _, votes = go(*three)
    for r in rows:
        votes.set(r, "like", TODAY)
    votes.apply(rows, TODAY)
    html = page.render(rows, [], cfg, TODAY)
    top = html[html.index('id="shortlist"') : html.index("</section>", html.index("shortlist"))]
    assert re.findall(r'href="#o-\w+">(.*?)</a>', top) == ["Data Intern", "ML Intern", "AI Intern"]
    assert (
        html.index('id="shortlist"') < html.index('id="closing"') if 'id="closing"' in html else 1
    )
    assert 'id="shortlist"' not in page.render([], [], cfg, TODAY)


def test_a_liked_opening_that_left_the_list_is_still_named(go, cfg):
    rows, _, votes = go(opening("AI Intern", 1), opening("ML Intern", 2))
    votes.set(by_title(rows, "AI Intern"), "like", TODAY)
    votes.set(by_title(rows, "ML Intern"), "dislike", TODAY)
    rows, _, votes = go(opening("Data Intern", 3))
    assert [v["title"] for v in votes.gone(rows)] == ["AI Intern"]
    html = page.render(rows, [], cfg, TODAY, gone=votes.gone(rows))
    assert "AI Intern" in html and "no longer listed" in html and "ML Intern" not in html


def test_a_liked_full_time_job_is_always_shown(go, cfg):
    cfg["full_time"]["shown"] = 1
    jobs = [opening(f"Junior AI Engineer {w}", n) for n, w in enumerate(("One", "Two", "Three"))]
    rows, _, votes = go(*jobs)
    last = page.rank(rows)[-1]
    assert last.match.full_time and last not in page.on_page(rows, cfg)
    votes.set(last, "like", TODAY)
    votes.apply(rows, TODAY)
    assert last in page.on_page(rows, cfg) and len(page.on_page(rows, cfg)) == 2


def test_the_list_can_be_shown_again_without_reading_the_sources(go, cfg):
    past = Deadline("date", date(2026, 12, 25), quote="Apply by 25 December 2026")
    go(opening("AI Intern", 1), opening("ML Intern", 2, deadline=past))
    rows, store, votes = go(
        opening("AI Intern", 1), opening("ML Intern", 2, deadline=past), opening("Data Intern", 3)
    )
    again, sources, read = run.saved_list(Store.load(store.path), cfg, TODAY, votes)
    key = lambda rs: sorted((r.id, r.match.score, r.match.section, r.new, r.vote) for r in rs)  # noqa: E731
    assert key(again) == key(rows) and sum(r.new for r in again) == 1
    assert (sources[0].name, sources[0].read, sources[0].shown, read) == ("Acme", 3, 3, TODAY)
    # Two days later the deadline has passed.
    later, _, _ = run.saved_list(Store.load(store.path), cfg, date(2026, 12, 27), votes)
    assert {r.match.opening.title for r in later} == {"AI Intern", "Data Intern"}


def test_a_source_that_failed_stays_marked_when_the_list_is_shown_again(go, cfg):
    go(opening())
    rows, store, votes = go(error="down")
    again, sources, _ = run.saved_list(Store.load(store.path), cfg, TODAY, votes)
    assert again[0].stale_since == rows[0].stale_since == TODAY and sources[0].error == "down"


# -- suggestions ---------------------------------------------------------------------------------


def vote(votes, cfg, title, choice, n, **kw):
    m = judge(opening(title, n, **kw), cfg, TODAY)
    votes.set(run.Row(f"{n:08x}", m), choice, TODAY)


def test_after_twenty_votes_a_suggestion_with_its_evidence(cfg, tmp_path):
    votes = Votes(tmp_path / "votes.json")
    before = str(cfg["title_points"])
    for n in range(7):
        vote(votes, cfg, "Marketing Intern", "like" if n == 0 else "dislike", n)
    for n in range(7, 19):
        vote(votes, cfg, "AI Intern", "like", n)
    assert suggestions(votes, cfg) == []  # 19 votes
    vote(votes, cfg, "AI Intern", "like", 19)
    found = suggestions(votes, cfg)
    (support,) = [t for t in found if "support role" in t]
    assert support.startswith("You disliked 6 of 7 “support role” openings (now -12 points)")
    assert "config.yaml" in support and len(found) <= 3
    assert str(cfg["title_points"]) == before  # nothing changes by itself


def test_no_suggestion_from_few_votes_or_an_even_split(cfg, tmp_path):
    votes = Votes(tmp_path / "votes.json")
    for n in range(4):
        vote(votes, cfg, "Marketing Intern", "dislike", n)
    for n in range(4, 30):
        vote(votes, cfg, "AI Intern", "like" if n % 2 else "dislike", n)
    assert suggestions(votes, cfg) == []


def test_disliking_everything_says_nothing_about_one_group(cfg, tmp_path):
    votes = Votes(tmp_path / "votes.json")
    for n in range(30):
        vote(votes, cfg, "Marketing Intern" if n % 2 else "AI Intern", "dislike", n)
    assert suggestions(votes, cfg) == []
