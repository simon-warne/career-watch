"""What the review of M9 found (24 December 2026)."""

import os
import re
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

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
ROOT = Path(__file__).parent.parent


def opening(title="AI Intern", n=1, due=None, **kw):
    kw = {"org": "Acme", "places": ["Stockholm"], "field": "tech_ai"} | kw
    if due:
        kw["deadline"] = Deadline("date", due, "23:59", quote=f"Apply by {due}")
    return Opening(title, url=f"https://acme.se/{n}", source="Acme", **kw)


class World:
    def __init__(self, path):
        self.path, self.file = path, path / "openings.md"
        self.cfg = load_config("config.yaml", "my.example.yaml")
        self.cfg |= {"sources": [], "hub_file": str(self.file)}

    def go(self, *openings, day=SUNDAY, late=False):
        store = Store.load(self.path / "openings.json")
        store.late = late
        votes = Votes(self.path / "votes.json")
        run.take_ticks(self.cfg, store, votes, day, self.path / "output")
        status = {"Acme": SourceStatus("Acme", read=len(openings))}
        rows, _ = run.update({"Acme": list(openings)}, status, store, self.cfg, day, votes)
        store.save()
        run.write(self.path / "output", rows, [], self.cfg, day, day, votes)
        return {r.match.opening.title: r.vote for r in rows}

    @property
    def text(self):
        return self.file.read_text()

    def part(self, name):
        return re.search(rf"^## {name}\n(.*?)(?=^## |\Z)", self.text, re.S | re.M)[1]

    def box(self, vote, title):
        lines = self.part("For the sweep").split("\n")
        (line,) = [x for x in lines if x.startswith(f"- [ ] {vote} ·") and title in x]
        return line.replace("[ ]", "[x]")

    def add(self, text):
        self.file.write_text(self.text + text)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


TWO = [opening("AI Intern", 1), opening("ML Intern", 2)]


# 1. A run without internet
def test_ticks_count_in_the_file_even_when_every_source_fails(world, monkeypatch, tmp_path):
    world.go(opening("AI Intern", 1, due=SUNDAY + timedelta(days=9)))
    world.add(world.box("like", "AI Intern") + "\n")
    (tmp_path / "data").mkdir()
    (world.path / "openings.json").rename(tmp_path / "data" / "openings.json")
    monkeypatch.setattr(run, "ROOT", tmp_path)
    monkeypatch.setattr(run, "load_config", lambda path: world.cfg)
    source = {"name": "Acme", "type": "greenhouse", "slug": "acme", "field": "quant"}
    world.cfg["sources"] = [source]
    monkeypatch.setattr(run, "read", lambda *a: (_ for _ in ()).throw(FetchError("offline")))

    class Day(date):
        @classmethod
        def today(cls):
            return SUNDAY + timedelta(days=7)

    monkeypatch.setattr(run, "date", Day)
    assert run.main([]) == 1
    assert "AI Intern" in world.part("Daily brief") and world.part("Ticked").strip() == ""
    assert "AI Intern" not in world.part("For the sweep") and "read: 2026-12-27" in world.text


# 2. Liked is liked, also low on the page
def test_a_liked_opening_in_a_fold_reaches_the_daily(world):
    weak = opening("AI Graduate programme", 1, due=SUNDAY + timedelta(days=2))
    world.go(weak)
    store, votes = Store.load(world.path / "openings.json"), Votes(world.path / "votes.json")
    rows, *_ = run.saved_list(store, world.cfg, SUNDAY, votes)
    votes.set(rows[0], "like", SUNDAY)
    world.go(weak)
    assert "AI Graduate programme" in world.part("Daily brief")


# 3. A run after the sweep has read the file
def test_what_a_late_run_finds_is_new_next_sunday(world):
    world.go(opening("ML Intern", 2), day=SUNDAY)
    world.go(*TWO, day=SUNDAY, late=True)
    world.go(*TWO, day=SUNDAY + timedelta(days=7))
    assert world.box("like", "AI Intern") and "ML Intern" not in world.part("For the sweep")
    world.go(*TWO, day=SUNDAY + timedelta(days=14))
    assert "AI Intern" not in world.part("For the sweep")


@pytest.mark.parametrize(
    "when,late",
    [
        ("2026-12-26 17:27", False),
        ("2026-12-27 06:24", False),  # Sunday's own run
        ("2026-12-27 07:15", True),
        ("2026-12-28 09:00", False),
    ],
)
def test_late_is_a_sunday_after_the_sweep(when, late):
    assert hub.too_late(datetime.fromisoformat(when)) is late


# 4. The file has to do for a week more
def test_the_file_holds_what_closes_after_a_missed_run(world):
    world.go(opening("AI Intern", 1, due=SUNDAY + timedelta(days=20)))
    weekly = world.part("Weekly brief")
    assert "AI Intern" in weekly.split("**Closing**")[1]
    assert "next 14 days, counted from today" in weekly and "isn't today" in weekly


def test_a_list_from_today_is_fresh_and_an_older_one_says_its_day(world):
    world.go(*TWO)
    text = " ".join(world.text.split())
    assert "A list read today is fresh." in text
    assert 'older than that: write "openings list from <that day>"' in text
    assert "8 days" not in text and not re.search(r"\d\d:\d\d|Saturday|Sunday", text)


# 6. A changed mind, and a tick on something that is gone
def test_the_last_tick_counts(world):
    world.go(*TWO)
    world.add(world.box("like", "AI Intern") + "\n" + world.box("dislike", "AI Intern") + "\n")
    assert world.go(*TWO)["AI Intern"] == "dislike" and world.part("Ticked").strip() == ""


def test_a_tick_on_what_has_left_the_list_is_named_and_goes(world, capsys):
    world.go(*TWO)
    world.add("- [x] like · Something old · `ffffffff`\n")
    world.go(*TWO)
    assert "Something old" in capsys.readouterr().err and "ffffffff" not in world.text


# 7. A file that somebody has changed a little
@pytest.mark.parametrize("heading", ["## Ticked ", "### Ticked", "## Ticked\n\n## Ticked", ""])
def test_ticks_survive_a_changed_heading(world, heading):
    world.go(*TWO)
    line = world.box("like", "AI Intern")
    world.file.write_text(world.text.replace("## Ticked", heading) + line + "\n")
    votes = Votes(world.path / "votes.json")
    rows, *_ = run.saved_list(Store.load(world.path / "openings.json"), world.cfg, SUNDAY, votes)
    run.write(world.path / "output", rows, [], world.cfg, SUNDAY, SUNDAY, votes)  # a vote elsewhere
    assert line in world.part("Ticked")
    assert world.go(*TWO)["AI Intern"] == "like"


@pytest.mark.parametrize(
    "change",
    [
        lambda x: x.replace("- [x]", "* [X]"),
        lambda x: x.replace("- [x]", "+  [x] "),
        lambda x: x.replace("`", ""),
        lambda x: x + ".",
        lambda x: x + " ✅ 2026-12-28",
        lambda x: f"  {x}  \r",
    ],
)
def test_ticks_survive_small_changes_to_the_line(world, change):
    world.go(*TWO)
    world.add(change(world.box("like", "AI Intern")) + "\n")
    assert world.go(*TWO) == {"AI Intern": "like", "ML Intern": None}
    assert world.part("Ticked").strip() == ""


def test_two_ticks_on_one_line_are_two_ticks(world):
    world.go(*TWO)
    world.add(world.box("like", "AI Intern") + world.box("dislike", "ML Intern"))
    assert world.go(*TWO) == {"AI Intern": "like", "ML Intern": "dislike"}


def test_a_box_ticked_in_the_file_itself_counts(world):
    world.go(*TWO)
    line = world.box("like", "AI Intern")
    world.file.write_text(world.text.replace(line.replace("[x]", "[ ]"), line))
    assert world.go(*TWO)["AI Intern"] == "like"


def test_a_link_with_an_id_like_number_is_not_the_id(world):
    odd = opening("AI Intern", "62ee78da-c4ce")
    world.go(odd)
    world.add(world.box("like", "AI Intern").replace("`", "") + "\n")
    assert world.go(odd)["AI Intern"] == "like"


# 8, 9. What a routine has to know stands in the file, because it may not reach this repo
def test_the_file_tells_what_not_to_do(world):
    world.go(*TWO)
    assert "aren't sweep proposals" in world.part("Weekly brief")
    assert 'no "find the time"' in world.text


# 10. A byte that isn't text
def test_a_damaged_file_does_not_stop_the_run(world):
    world.go(*TWO)
    world.file.write_bytes(world.file.read_bytes() + b"\xff\n" + b"- [x] nonsense\n")
    world.go(*TWO)
    assert "- [x] nonsense" in world.part("Ticked")


# 11. The install script
def test_an_unknown_option_installs_nothing():
    script = str(ROOT / "scripts" / "install_sunday_run.sh")
    env = os.environ | {"UV": "/opt/uv", "HOME": "/nowhere"}
    done = subprocess.run(["bash", script, "--unistall"], env=env, capture_output=True, text=True)
    assert done.returncode == 2 and "--uninstall" in done.stderr
