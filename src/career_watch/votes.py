"""data/votes.json: what you liked and disliked, and what that may say about the points."""

import fcntl
import json
from collections.abc import Iterable
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from career_watch.fit import Match
from career_watch.model import Opening
from career_watch.store import Row, keys_of, recognise

VOTES = ("like", "dislike")
ENOUGH = 20  # votes before anything is suggested
GROUP = 5  # votes on openings of one group
SHARE = 0.75  # of a group with the same vote
APART = 0.25  # and that much more than among the other votes


class Votes:
    def __init__(self, path: Path):
        self.path = path
        self.all: dict[str, dict] = {}
        self.reload()

    def reload(self) -> None:
        try:
            found = json.loads(self.path.read_text()) if self.path.exists() else {}
            if not all(v["vote"] in VOTES for v in found.values()):
                raise ValueError("a vote is like or dislike")
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            raise ValueError(f"{self.path} can't be read, so no vote is touched: {e!r}") from e
        self.all = found

    def of(self, id_: str) -> str | None:
        return self.all.get(id_, {}).get("vote")

    def set(self, row: Row, vote: str | None, today: date) -> None:
        """Save a vote with what the opening was: for the suggestions, for when it's gone, and to
        know it again if it comes back."""
        if vote not in (*VOTES, None):
            raise ValueError(f"a vote is like, dislike or none, not {vote}")
        about = {"vote": vote, "day": today.isoformat(), "groups": groups(row.match)}
        with self._changing():
            self.all.pop(row.id, None)
            if vote:
                self.all[row.id] = about | _known_by(row.match.opening)

    def forget(self, id_: str) -> None:
        with self._changing():
            self.all.pop(id_, None)

    @contextmanager
    def _changing(self):
        """One program at a time, from reading the file to saving it: the page may be open while
        the Sunday run takes in the sweep's votes."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.reload()
            before = json.dumps(self.all)
            yield
            if json.dumps(self.all) != before:
                temporary = self.path.with_suffix(".tmp")
                temporary.write_text(json.dumps(self.all, ensure_ascii=False, indent=1))
                temporary.replace(self.path)

    def apply(self, rows: Iterable[Row], today: date) -> None:
        """Put the votes, as saved right now, on the rows. A vote follows its opening."""
        rows = list(rows)
        with self._changing():
            self._follow(rows, today)
        for r in rows:
            r.vote = self.of(r.id)

    def _follow(self, rows: list[Row], today: date) -> None:
        here = {r.id for r in rows}
        for r in rows:
            for old in r.was:  # merged into this row, whose own vote counts first
                if old not in here and old in self.all:
                    self.all.setdefault(r.id, self.all.pop(old))
        lost = {i: v for i, v in self.all.items() if i not in here}
        known: dict[str, list[str]] = {}
        for id_, v in lost.items():
            for key in v["keys"]:
                known.setdefault(key, []).append(id_)
        closed = {i: _round(v) for i, v in lost.items() if (v["due"] or "9") < today.isoformat()}
        free = [r for r in rows if r.id not in self.all]
        for r, (_, _, old) in zip(
            free, recognise([r.match for r in free], known, closed), strict=True
        ):
            # What was on the list beside it when you voted is something else.
            if old and not (r.first_seen and r.first_seen.isoformat() < self.all[old]["day"]):
                self.all[r.id] = self.all.pop(old)
        for r in rows:
            if r.id in self.all:
                self.all[r.id] |= _known_by(r.match.opening)

    def gone(self, rows: Iterable[Row]) -> list[dict]:
        """Liked openings that aren't on the list any more, newest vote first."""
        here = {r.id for r in rows}
        lost = [{"id": i, **v} for i, v in self.all.items() if v["vote"] == "like"]
        return sorted(
            (v for v in lost if v["id"] not in here), key=lambda v: v["day"], reverse=True
        )


def _known_by(o: Opening) -> dict:
    """A link alone isn't enough: one page may hold several openings."""
    return {
        "title": o.title,
        "org": o.org,
        "url": o.url,
        "due": o.deadline.day and o.deadline.day.isoformat(),
        "starts": o.starts and o.starts.isoformat(),
        "keys": [key for key in keys_of(o) if not key.startswith("link:")],
    }


def _round(vote: dict) -> SimpleNamespace:
    """The days that tell one round from the next, as an opening has them."""
    due, starts = (vote[k] and date.fromisoformat(vote[k]) for k in ("due", "starts"))
    return SimpleNamespace(starts=starts, deadline=SimpleNamespace(day=due))


def groups(m: Match) -> dict[str, int]:
    """What the opening counts as in config.yaml's points, with the points it got for that:
    {"field:quant": 25, "title:support role": -12}."""
    field, place, kind, *others = m.points  # in the order that `judge` gives them
    online = place[1] == "online"
    return {
        f"field:{m.field}": field[0],
        "online event" if online else f"place:{m.place}": place[0],
        f"kind:{m.kind}": kind[0],
    } | {f"title:{why}": n for n, why in others}


def suggestions(votes: Votes, cfg: dict) -> list[str]:
    """Up to three groups you vote on in another way than on the rest, with the count. Only a
    text to read: no points change here. Votes from before a change of points don't count for that
    group, or the same suggestion would come back."""
    if len(votes.all) < ENOUGH:
        return []
    points = cfg["points"]
    weights = {
        f"{part}:{name}": (n, f"points.{part}")
        for part in ("field", "place", "kind")
        for name, n in points[part].items()
    }
    weights["online event"] = (points["online_event"], "points.online_event")
    weights |= {f"title:{t['why']}": (t["points"], "title_points") for t in cfg["title_points"]}
    found = []
    for group, (n, where) in weights.items():
        inside = {i: v["vote"] for i, v in votes.all.items() if v["groups"].get(group) == n}
        outside = [v["vote"] for v in votes.all.values() if group not in v["groups"]]
        if len(inside) < GROUP or not outside:
            continue
        for vote, change in (("dislike", "fewer"), ("like", "more")):
            count = [*inside.values()].count(vote)
            share = count / len(inside)
            apart = share - outside.count(vote) / len(outside)
            if share >= SHARE and apart >= APART:
                name = group.rpartition(":")[2].replace("_", " ")
                text = (
                    f"You {vote}d {count} of {len(inside)} “{name}” openings "
                    f"(now {n:+d} points). Give them {change}? In config.yaml: {where}."
                )
                text = text.replace("+0 points", "0 points")
                found.append((apart, vote, set(inside), name, text))
    kept = []
    for _, vote, ids, name, text in sorted(found, key=lambda x: (-x[0], -len(x[2]), x[4])):
        for other in kept:
            if other[0] == vote and len(other[1] & ids) >= SHARE * len(other[1] | ids):
                other[2].append(name)  # the same votes, so they can't tell which of the two it is
                break
        else:
            kept.append((vote, ids, [], text))
    return [
        text + (f" Nearly the same openings are also “{'”, “'.join(also)}”." if also else "")
        for _, _, also, text in kept[:3]
    ]
