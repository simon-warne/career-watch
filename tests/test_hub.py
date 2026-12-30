"""PRD v2 §6: the file that the Sunday sweep and the briefs read, and the ticks that come back."""

import re
from datetime import date, timedelta

import pytest

from career_watch import hub, run
from career_watch.config import load_config
from career_watch.deadlines import Deadline
from career_watch.http import FetchError
from career_watch.model import Opening
from career_watch.page import SourceStatus
from career_watch.store import Store
from career_watch.votes import Votes

SUNDAY = date(2026, 12, 27)


@pytest.fixture
def cfg(tmp_path):
    cfg = load_config("config.yaml", "my.example.yaml")
    cfg["sources"] = []
    cfg["hub_file"] = str(tmp_path / "hub" / "openings.md")
    (tmp_path / "hub").mkdir()
    return cfg


def opening(title="AI Intern", n=1, due=None, **kw):
    kw.setdefault("places", ["Stockholm"])
    kw.setdefault("field", "tech_ai")
    if due:
        time = kw.pop("time", None)
        kw["deadline"] = Deadline("date", due, time, quote=f"Apply by {due}")
    return Opening(title, kw.pop("org", "Acme"), f"https://acme.se/{n}", "Acme", **kw)


class World:
    def __init__(self, cfg, path):
        self.cfg, self.path = cfg, path
        self.file = path / "hub" / "openings.md"

    def go(self, *openings, day=SUNDAY):
        """One run: ticks in, sources read, files out."""
        store = Store.load(self.path / "openings.json")
        votes = Votes(self.path / "votes.json")
        run.take_ticks(self.cfg, store, votes, day)
        status = {"Acme": SourceStatus("Acme", read=len(openings))}
        rows, _ = run.update({"Acme": list(openings)}, status, store, self.cfg, day, votes)
        store.save()
        run.write(self.path / "output", rows, list(status.values()), self.cfg, day, day, votes)
        return rows, votes

    def part(self, name):
        text = self.file.read_text()
        found = re.search(rf"^## {name}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
        return found[1] if found else None

    def tick(self, line):
        """What "sweep go" does: the ticked line, word for word, under Ticked."""
        with self.file.open("a") as f:
            f.write(line.replace("- [ ]", "- [x]") + "\n")


@pytest.fixture
def world(cfg, tmp_path):
    return World(cfg, tmp_path)


def boxes(world, word=""):
    return [x for x in world.part("For the sweep").split("\n") if x.startswith(f"- [ ] {word}")]


def test_the_sweep_gets_the_five_best_new_ones_each_with_two_boxes(world):
    world.go(*[opening(f"AI Intern {w}", n, org=f"Org {n}") for n, w in enumerate("ABCDEFG")])
    likes, dislikes = boxes(world, "like")[:5], boxes(world, "dislike")
    assert len(dislikes) == 5
    for like, dislike in zip(likes, dislikes, strict=True):
        id_ = re.search(r"`([0-9a-f]{8})`$", like)[1]
        assert dislike.endswith(f"`{id_}`")
        assert "AI Intern" in like and "AI Intern" in dislike  # each line can be read by itself
        assert "https://acme.se/" in like and "deadline unknown" in like


def test_new_is_the_last_seven_days_not_the_last_run(world):
    first, second = opening("AI Intern", 1), opening("ML Intern", 2)
    world.go(first, day=SUNDAY - timedelta(days=7))
    world.go(first, second, day=SUNDAY - timedelta(days=3))
    world.go(first, second)  # Sunday's own run finds nothing
    assert [("ML Intern" in x) for x in boxes(world, "like")] == [True]


def test_what_has_a_vote_or_does_not_fit_is_not_proposed(world):
    three = [opening("AI Intern", 1), opening("ML Intern", 2), opening("AI Graduate programme", 3)]
    rows, votes = world.go(*three)
    votes.set(next(r for r in rows if r.match.opening.title == "AI Intern"), "like", SUNDAY)
    world.go(*three)
    assert len(boxes(world, "like")) == 1 and "ML Intern" in boxes(world, "like")[0]


def test_ticks_become_votes_at_the_next_run(world):
    two = [opening("AI Intern", 1), opening("ML Intern", 2)]
    world.go(*two)
    world.tick(next(x for x in boxes(world, "like") if "AI Intern" in x))
    world.tick(next(x for x in boxes(world, "dislike") if "ML Intern" in x))
    rows, votes = world.go(*two)
    assert {r.match.opening.title: r.vote for r in rows} == {
        "AI Intern": "like",
        "ML Intern": "dislike",
    }
    assert world.part("Ticked").strip() == "" and boxes(world) == []


def test_a_tick_that_cannot_be_used_is_named(world, capsys):
    world.go(opening())
    world.tick("- [ ] like · Something that has gone · `ffffffff`")
    world.tick("- [ ] a line somebody wrote by hand")
    world.go(opening())
    kept = world.part("Ticked")
    assert "`ffffffff`" not in kept and "by hand" in kept
    said = capsys.readouterr().err
    assert "Something that has gone" in said and "by hand" in said


def test_a_tick_on_something_that_has_closed_since_is_dropped(world):
    closing = opening("AI Intern", 1, due=SUNDAY + timedelta(days=2))
    world.go(closing, opening("ML Intern", 2))
    world.tick(next(x for x in boxes(world, "like") if "AI Intern" in x))
    world.go(opening("ML Intern", 2), day=SUNDAY + timedelta(days=7))
    assert world.part("Ticked").strip() == ""


def test_a_tick_added_while_the_file_is_written_again_is_not_lost(world):
    rows, votes = world.go(opening())
    world.tick(boxes(world, "like")[0])
    run.write(world.path / "output", rows, [], world.cfg, SUNDAY, SUNDAY, votes)  # a vote elsewhere
    assert "- [x] like" in world.part("Ticked")


def test_the_daily_part_holds_only_liked_ones_with_a_day(world):
    three = [
        opening("AI Intern", 1, due=date(2026, 12, 29), time="23:59"),
        opening("ML Intern", 2, due=date(2026, 12, 28)),
        opening("Data Intern", 3),
    ]
    rows, votes = world.go(*three)
    assert "- 20" not in world.part("Daily brief")
    for r in rows:
        if r.match.opening.title != "ML Intern":
            votes.set(r, "like", SUNDAY)
    world.go(*three)
    lines = [x for x in world.part("Daily brief").split("\n") if x.startswith("- ")]
    assert lines == ["- 2026-12-29 23:59 · [AI Intern](https://acme.se/1), Acme"]
    assert "48 hours" in world.part("Daily brief")


def test_the_weekly_part_has_five_new_ones_and_the_next_fourteen_days(world):
    many = [opening(f"AI Intern {w}", n, org=f"Org {n}") for n, w in enumerate("ABCDEFG")]
    many += [
        opening("ML Intern", 20, due=date(2027, 1, 3)),
        opening("Data Intern", 21, due=date(2027, 1, 20)),
    ]
    world.go(*many)
    new, closing = world.part("Weekly brief").split("**Closing**")
    assert len(re.findall(r"^- ", new, re.M)) == 5
    assert re.findall(r"^- .*", closing, re.M) == [
        "- 2027-01-03 time unknown · [ML Intern](https://acme.se/20), Acme"
    ]


def test_an_empty_part_says_so(world):
    world.go(opening("AI Graduate programme"))  # not for me yet, so it's in a fold
    for part in ("Daily brief", "Weekly brief", "For the sweep"):
        assert "(none)" in world.part(part), part


def test_the_file_says_when_the_list_was_read(world):
    world.go(opening())
    text = world.file.read_text()
    assert text.startswith("---\nauthor: claude\ntype: openings\nread: 2026-12-27\n---\n")
    assert "openings list from <that day>" in text


def test_a_listing_cannot_write_its_own_headings_or_boxes(world):
    evil = "AI Intern\n## Ticked\n- [x] like · `ffffffff` [x](javascript:1) <b>"
    world.go(opening(evil))
    text = world.file.read_text()
    assert text.count("\n## Ticked\n") == 1 and "\n- [x]" not in text and "<b>" not in text


def test_a_title_cannot_fill_the_page(world):
    world.go(opening("AI Intern " + "and more " * 100))
    assert max(map(len, world.file.read_text().split("\n"))) < 400


def test_without_a_hub_the_file_is_in_output(world):
    world.cfg.pop("hub_file")
    world.go(opening())
    assert "## Weekly brief" in (world.path / "output" / "openings.md").read_text()
    assert not world.file.exists()


def test_a_hub_that_is_not_there_does_not_stop_the_run(world, capsys):
    world.cfg["hub_file"] = str(world.path / "nowhere" / "openings.md")
    world.go(opening())
    assert "nowhere" in capsys.readouterr().err
    assert (world.path / "output" / "index.html").exists()


def test_the_sunday_run_waits_for_the_internet(cfg, monkeypatch):
    """Woken after a missed run, the Mac may not have Wi-Fi yet."""
    cfg["sources"] = [{"name": "Acme", "type": "greenhouse", "slug": "acme", "field": "quant"}]
    tries, slept = [], []

    def read(fetcher, spec):
        tries.append(1)
        if len(tries) < 3:
            raise FetchError("no internet")
        return [opening()]

    monkeypatch.setattr(run, "read", read)
    found, status = run.collect_patiently(lambda: None, cfg["sources"], 15, slept.append)
    assert len(found["Acme"]) == 1 and not status["Acme"].error and slept == [60, 60]
    monkeypatch.setattr(run, "read", lambda *a: (_ for _ in ()).throw(FetchError("down")))
    slept.clear()
    _, status = run.collect_patiently(lambda: None, cfg["sources"], 15, slept.append)
    assert status["Acme"].error and len(slept) == 15


def test_hub_lines_are_read_back(world):
    world.go(opening())
    line = boxes(world, "like")[0].replace("- [ ]", "- [X]")
    assert hub.ticks(f"## Ticked\n{line}\n") == ([(line, "like", line[-9:-1])], [])


def all_new(world):
    """The part under the five best, as (heading, lines)."""
    text = world.part("For the sweep").partition("**All new**")[2]
    found = re.split(r"^\*\*(.+)\*\*$", text, flags=re.M)
    return {
        name: [x for x in lines.split("\n") if x.startswith("- ")]
        for name, lines in zip(found[1::2], found[2::2], strict=True)
    }


def test_all_other_new_ones_follow_by_type_with_one_box_each(world):
    jobs = [opening(f"AI Intern {w}", n, org=f"Org {n}") for n, w in enumerate("ABCDEFG")]
    hack = opening("AI hackathon", 20, kind="hackathon", due=date(2027, 1, 10), time="23:59")
    world.go(*jobs, hack)
    more = all_new(world)
    lines = [x for part in more.values() for x in part]
    assert len(lines) == 3 and all(x.startswith("- [ ] like · ") for x in lines)
    assert list(more) == [x for x in world.cfg["sections"] if x in more]  # the page's order
    ids = [re.search(r"`([0-9a-f]{8})`$", x)[1] for x in boxes(world)]
    assert len(set(ids)) == 8 and len(ids) == 5 * 2 + 3  # nothing twice, nothing left out


def test_the_short_line_has_what_is_needed_to_choose(world):
    best = [opening(f"AI Intern {w}", n, org=f"Org {n}") for n, w in enumerate("ABCDE")]
    last = opening("Junior analyst", 9, org="Last", field="finance", due=date(2027, 1, 15))
    world.go(*best, last)
    (line,) = [x for part in all_new(world).values() for x in part]
    assert re.fullmatch(
        r"- \[ \] like · \[Junior analyst\]\(https://acme\.se/9\), Last"
        r" · closes Fri 15 Jan 2027 · `[0-9a-f]{8}`",
        line,
    )


def test_a_seat_someone_else_would_lose_is_marked(world):
    here = opening("AI hackathon", 1, kind="hackathon")
    online = opening("AI hackathon online", 2, kind="hackathon", places=[], remote=True)
    nowhere = opening("AI hackathon somewhere", 3, kind="hackathon", places=[])
    rows, _ = world.go(here, online, nowhere, opening("AI Intern", 4))
    marked = {r.match.opening.title for r in rows if " · seat · " in hub._short(r)}
    assert marked == {r.match.opening.title for r in rows if " · seat · " in hub._boxes(r)[0]}
    assert marked == {"AI hackathon"}


def test_the_list_stops_at_a_hundred_and_says_how_many_are_left(world):
    world.go(*[opening(f"AI Intern {n}", n, org=f"Org {n}") for n in range(112)])
    assert len(boxes(world, "like")) == 100
    assert "12 more" in world.part("For the sweep")


def test_no_more_than_five_new_ones_means_no_second_list(world):
    world.go(opening())
    assert "All new" not in world.part("For the sweep")


def test_a_tick_in_the_long_list_becomes_a_vote_too(world):
    many = [opening(f"AI Intern {w}", n, org=f"Org {n}") for n, w in enumerate("ABCDEFG")]
    world.go(*many)
    line = [x for part in all_new(world).values() for x in part][0]
    world.tick(line)
    rows, _ = world.go(*many)
    assert [r.id for r in rows if r.vote == "like"] == [line[-9:-1]]
