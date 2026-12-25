"""What the review of M8 found (24 December 2026)."""

import json
import multiprocessing
from datetime import date, timedelta

import pytest

from career_watch import hub, page, run
from career_watch.config import load_config
from career_watch.deadlines import Deadline
from career_watch.fit import judge
from career_watch.model import Opening
from career_watch.page import SourceStatus
from career_watch.store import Row, Store
from career_watch.votes import Votes, suggestions

TODAY = date(2026, 12, 24)


@pytest.fixture
def cfg():
    cfg = load_config("config.yaml", "my.example.yaml")
    cfg["sources"] = []
    return cfg


def due(day):
    return Deadline("date", day, quote=f"Apply by {day}")


def opening(title="AI Intern", n=1, source="Acme", **kw):
    kw = {"org": "Acme", "places": ["Stockholm"], "field": "tech_ai"} | kw
    url = kw.pop("url", f"https://acme.se/jobs/{n}")
    return Opening(title, url=url, source=source, **kw)


OTHER = opening("Data Intern", 2)


class World:
    def __init__(self, cfg, path):
        self.cfg, self.path = cfg, path

    def go(self, *openings, days=0, votes=None):
        store = Store.load(self.path / "openings.json")
        self.votes = votes or Votes(self.path / "votes.json")
        names = {"Acme", *(o.source for o in openings)}
        found = {n: [o for o in openings if o.source == n] for n in names}
        status = {n: SourceStatus(n, read=len(listed)) for n, listed in found.items()}
        day = TODAY + timedelta(days=days)
        self.rows, _ = run.update(found, status, store, self.cfg, day, self.votes)
        store.save()
        return {r.match.opening.title: r.vote for r in self.rows}

    def vote(self, title, vote):
        (row,) = [r for r in self.rows if r.match.opening.title == title]
        self.votes.set(row, vote, TODAY)


@pytest.fixture
def world(cfg, tmp_path):
    return World(cfg, tmp_path)


# 1. Away for one run, and changed since the vote
@pytest.mark.parametrize("vote", ["like", "dislike"])
def test_a_vote_is_kept_when_an_opening_comes_back_changed(world, vote):
    world.go(opening(), OTHER)
    world.vote("AI Intern", vote)
    later = opening(deadline=due(date(2027, 2, 1)))
    assert world.go(later, OTHER, days=1)["AI Intern"] == vote
    assert "AI Intern" not in world.go(OTHER, days=2)
    assert world.go(later, OTHER, days=3) == {"AI Intern": vote, "Data Intern": None}
    assert world.votes.gone(world.rows) == []


def test_a_vote_follows_a_deadline_that_moved(world):
    world.go(opening(deadline=due(TODAY + timedelta(days=5))), OTHER)
    world.vote("AI Intern", "like")
    moved = opening(deadline=due(TODAY + timedelta(days=20)))
    world.go(moved, OTHER, days=1)
    world.go(OTHER, days=8)  # past the first deadline
    assert world.go(moved, OTHER, days=9)["AI Intern"] == "like"


def test_the_next_round_is_not_what_you_voted_on(world):
    world.go(opening(deadline=due(TODAY + timedelta(days=2))), OTHER)
    world.vote("AI Intern", "dislike")
    world.go(OTHER, days=30)
    assert world.go(opening(deadline=due(date(2027, 9, 1))), OTHER, days=200)["AI Intern"] is None


def test_another_opening_that_was_there_all_along_does_not_get_the_vote(world):
    first, second = (opening(deadline=due(date(2027, m, 1))) for m in (2, 6))
    world.go(first, second)
    (row,) = [r for r in world.rows if r.match.opening.deadline.day.month == 2]
    world.votes.set(row, "dislike", TODAY + timedelta(days=1))
    assert world.go(second, days=2) == {"AI Intern": None}


def test_two_ads_with_one_name_do_not_swap_votes(world):
    madrid = opening("Software Intern", 1, places=["Madrid, Spain"], text="In Spanish. 10 weeks.")
    paris = opening("Software Intern", 2, places=["Paris, France"], text="Fluent French required.")
    assert len(world.go(madrid, paris)) == 1 and len(world.rows) == 2
    for r in world.rows:
        vote = "like" if r.match.opening.url.endswith("1") else "dislike"
        world.votes.set(r, vote, TODAY)
    world.go(paris, days=1)
    world.go(madrid, paris, days=2)
    votes = {r.match.opening.url[-1]: r.vote for r in world.rows}
    assert votes == {"1": "like", "2": "dislike"}


# 2. Two rows that become one
def test_a_vote_follows_its_row_into_another(world):
    own = opening("AI Research Intern", deadline=due(date(2027, 1, 10)))
    board = opening(
        "AI Research Internship 2027",
        source="Board",
        board=True,
        url="https://board.org/x",
        deadline=due(date(2027, 1, 10)),
    )
    assert len(world.go(own, board)) == 2
    world.vote("AI Research Internship 2027", "like")
    board.title, board.more_urls = "AI Research Intern", ["https://acme.se/jobs/1"]
    board.links = []
    board.__post_init__()
    assert world.go(own, board, days=1) == {"AI Research Intern": "like"}
    assert world.votes.gone(world.rows) == [] and len(world.votes.all) == 1


# 3. A vote while the sources are being read
def test_a_vote_during_a_run_counts_in_that_run(world, cfg, tmp_path):
    world.go(opening())
    early = Votes(tmp_path / "votes.json")  # loaded when the run starts
    world.vote("AI Intern", "dislike")
    assert world.go(opening(), votes=early) == {"AI Intern": "dislike"}


# 4. An old list says how old it is
def test_an_old_list_says_so(world, cfg):
    world.go(opening())
    later = TODAY + timedelta(days=9)
    failed = [SourceStatus("Acme", error="HTTP 500")]
    html = page.render(world.rows, failed, cfg, later, read=TODAY)
    assert "list from Thu 24 Dec" in html
    assert "read properly today" not in html and "read properly on Thu 24 Dec" in html
    assert "read: 2026-12-24" in hub.text_of(world.rows, cfg, later, TODAY)


def test_a_list_from_an_older_version_has_a_day_too(world, cfg, tmp_path):
    world.go(opening())
    store = Store.load(tmp_path / "openings.json")
    store.last = {}
    later = TODAY + timedelta(days=3)
    rows, sources, read = run.saved_list(store, cfg, later, world.votes)
    assert read == TODAY and rows
    html = page.render(rows, sources, cfg, later, read=read)
    assert "0 checked" not in html and "shown after the next run" in html


# 5. Suggestions name what gave the points
def cast(votes, cfg, n, vote, **kw):
    votes.set(Row(f"{n:08x}", judge(opening(n=n, **kw), cfg, TODAY)), vote, TODAY)


ONLINE = {"title": "Web hackathon", "kind": "hackathon", "places": [], "remote": True}


@pytest.fixture
def split(cfg, tmp_path):
    votes = Votes(tmp_path / "votes.json")
    for n in range(10):
        cast(votes, cfg, n, "dislike", **ONLINE)
        cast(votes, cfg, n + 10, "like")
    return votes


def test_an_online_hackathon_says_nothing_about_remote_jobs(split, cfg):
    disliked = [t for t in suggestions(split, cfg) if t.startswith("You disliked")]
    assert len(disliked) == 1  # the same ten votes give one suggestion
    assert "remote" not in disliked[0]
    assert "hackathon" in disliked[0] and "online event" in disliked[0]


def test_old_votes_do_not_ask_again_after_a_change(split, cfg):
    for part, name in (("kind", "hackathon"), ("kind", "internship")):
        cfg["points"][part][name] -= 20
    cfg["points"]["online_event"] = -50
    texts = " ".join(suggestions(split, cfg))
    assert "hackathon" not in texts and "online event" not in texts


# 6. Two programs that save at the same time
def _save_many(path, first):
    cfg = load_config("config.yaml", "my.example.yaml")
    votes = Votes(path)
    row = Row("", judge(opening(), cfg, TODAY))
    for n in range(first, first + 40):
        row.id = f"{n:08x}"
        votes.set(row, "like", TODAY)


def test_two_programs_can_vote_at_once(tmp_path):
    path = tmp_path / "votes.json"
    both = [multiprocessing.Process(target=_save_many, args=(path, n)) for n in (0, 100)]
    for p in both:
        p.start()
    for p in both:
        p.join()
    assert [p.exitcode for p in both] == [0, 0] and len(Votes(path).all) == 80


# 7. A votes file that breaks while the page is open
@pytest.mark.parametrize("text", ["{oops", "[]", '{"a": 1}', '{"a": {"vote": "maybe"}}'])
def test_a_broken_votes_file_is_named_and_kept(site, text):
    token = site.token
    path = site.data / "votes.json"
    path.write_text(text)
    answer, said = site.ask("GET")
    assert answer.status == 500 and "votes.json" in said
    assert site.vote(site.ids[0], "like", token=token) == 500
    assert path.read_text() == text


# 9. The sources are counted again after a vote
def test_the_source_count_follows_the_votes(site):
    assert "from 1 sources" in site.ask("GET")[1]
    for id_ in site.ids:
        site.vote(id_, "dislike")
    assert "from 0 sources" in site.ask("GET")[1]
    assert "from 0 sources" in (site.output / "index.html").read_text()


# 10. A demand that is split over two lines
def test_a_driving_licence_over_two_lines(cfg):
    m = judge(opening(text="You need a driving\nlicence."), cfg, TODAY)
    assert "asks for a driving licence" in [why for _, why in m.points]


def test_a_saved_vote_says_what_the_opening_was(world, tmp_path):
    world.go(opening(deadline=due(date(2027, 2, 1))))
    world.vote("AI Intern", "like")
    (vote,) = json.loads((tmp_path / "votes.json").read_text()).values()
    assert vote["due"] == "2027-02-01" and vote["keys"] and vote["groups"]["kind:internship"] == 10
