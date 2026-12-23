"""uv run career-watch: read every source, rank what fits, write the page and the brief."""

import argparse
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from career_watch.config import ConfigError, load_config
from career_watch.fit import Left, Match, demands, judge, unused_by_hand
from career_watch.http import Fetcher, FetchError
from career_watch.model import Opening
from career_watch.page import SourceStatus, brief, live, render
from career_watch.sources import ParseError, read
from career_watch.store import COUNTRY_CODES, Row, Store, merge, name_key
from career_watch.text import slug

ROOT = Path(__file__).resolve().parents[2]


def collect(
    fetcher: Fetcher, specs: list[dict]
) -> tuple[dict[str, list[Opening]], dict[str, SourceStatus]]:
    """Read all sources at once (one request at a time per site). A failure stays its own."""

    def one(spec: dict) -> tuple[str, list[Opening], str | None]:
        try:
            return spec["name"], read(fetcher, spec), None
        except (FetchError, ParseError) as e:
            return spec["name"], [], str(e)
        except Exception as e:  # whatever it is, it stays this source's own
            return spec["name"], [], f"the data has changed shape: {type(e).__name__} {e}"

    found, status = {}, {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        for spec, (name, openings, error) in zip(specs, pool.map(one, specs), strict=True):
            found[name] = openings
            status[name] = SourceStatus(
                name,
                read=len(openings),
                error=error,
                board=bool(spec.get("board")),
                publisher=spec.get("publisher", name),
            )
    return found, status


class LeftOut(Counter):
    """How many were left out and why, and the titles worth a look."""

    def __init__(self):
        super().__init__()
        self.titles: list[str] = []
        self.unused: list[str] = []  # rows in by_hand that match nothing


def update(
    found: dict[str, list[Opening]],
    status: dict[str, SourceStatus],
    store: Store,
    cfg: dict,
    today: date,
) -> tuple[list[Row], Counter]:
    left, fitting = LeftOut(), []
    for openings in found.values():
        for o in openings:
            result = judge(o, cfg, today)
            if isinstance(result, Left):
                left[result.why] += 1
                if result.why == "maybe for students":
                    left.titles.append(f"{o.source}: {o.title} {o.url}")
                if result.why != "deadline passed" or o.board:
                    continue  # one the organiser has closed must also close a board's copy
            fitting.append(o)
    if not any(s.error for s in status.values()):
        left.unused = unused_by_hand([o for listed in found.values() for o in listed], cfg)
    # Judged again after merging: a second source may add a deadline or a place.
    judged = [judge(o, cfg, today) for o in merge(fitting, lambda o: judge(o, cfg, today))]
    matches = [m for m in judged if isinstance(m, Match)]
    for name, s in status.items():
        if not s.error and s.read == 0 and store.counts.get(name, 0) > 0:
            s.warning = f"suddenly empty (last time: {store.counts[name]})"
        if not s.error and not s.warning:
            store.counts[name] = s.read
    failed = {name for name, s in status.items() if s.error or s.warning}
    rows = store.update(matches, today, failed, lambda o: judge(o, cfg, today))
    for r in rows:
        if r.was_due:
            why = f"probably closed: the deadline was {r.was_due}, and now none is given"
            r.match.bottom = True
            r.match.points.append((cfg["points"]["bottom"], why))
    rows = [r for r in rows if r.id not in cfg["hide"]]

    for name, s in status.items():
        s.shown = sum(any(source == name for source, _ in r.match.opening.links) for r in rows)
    return rows, left


def look_alikes(rows: list[Row]) -> list[tuple[str, str]]:
    """Pairs that merging missed: one organiser, the same words in the title and nearly the same
    text. Judged in another way than `merge` does, so that it can catch its mistakes."""
    by_org: dict[str, list[tuple[Row, set[str], set[str]]]] = {}
    codes = {code for group in COUNTRY_CODES.values() for code in group}
    for r in rows:
        o = r.match.opening
        lines = {line for line in o.text.split("\n") if len(line) > 20}
        places = set(slug(" ".join(o.places)).split())
        words = set(slug(o.title).split()) - places - codes
        if len(lines) >= 5:
            by_org.setdefault(slug(o.org), []).append((r, words, lines))
    found = []
    for group in by_org.values():
        for n, (a, words, lines) in enumerate(group):
            for b, other_words, other_lines in group[n + 1 :]:
                x, y = a.match, b.match
                same_round = (x.opening.deadline.day, x.opening.starts, demands(x)) == (
                    y.opening.deadline.day,
                    y.opening.starts,
                    demands(y),
                )
                alike = len(lines & other_lines) / len(lines | other_lines)
                if same_round and alike >= 0.9 and words == other_words:
                    found.append((a.id, b.id))
    return found


def duplicates(rows: list[Row]) -> int:
    """Rows that are the same opening twice: same organiser, title, deadline and start, or
    look-alikes."""
    keys = Counter(
        (name_key(o), o.deadline.day, o.starts, demands(r.match))
        for r in rows
        for o in [r.match.opening]
    )
    named = sum(n - 1 for (key, *_), n in keys.items() if key)
    named = max(named, len({b for _, b in look_alikes(rows)}))
    return named + len(rows) - len({r.id for r in rows})


def report(rows, status, left, store: Store, before: int, requests: int) -> str:
    lines = [f"{'source':26}{'read':>6}{'shown':>7}  status"]
    for s in status.values():
        lines.append(f"{s.name:26}{s.read:6}{s.shown:7}  {s.text}")
    publishers = live(status.values())
    boards = live(s for s in status.values() if s.board)
    lines += [
        "",
        f"{len(publishers)} sources with live openings for you, {len(boards)} of them boards or "
        f"open data ({len(status)} checked, {sum(bool(s.error) for s in status.values())} failed)",
        f"{len(rows)} openings on the list: {store.added} added, {before} before, "
        f"{duplicates(rows)} duplicates",
        f"deadlines: {_deadlines(rows)}",
        f"left out: {', '.join(f'{n} {why}' for why, n in left.most_common(6))}",
        f"{requests} requests",
    ]
    if left.unused:
        lines += [
            "",
            f"by_hand rows in config.yaml that match no listing: {', '.join(left.unused)}",
        ]
    if left.titles:
        lines += ["", "written to students, but `kinds` in config.yaml doesn't know the title:"]
        lines += [f"  {title}" for title in sorted(left.titles)[:15]]
        lines += [f"  … and {len(left.titles) - 15} more"] if len(left.titles) > 15 else []
    return "\n".join(lines)


def _deadlines(rows: list[Row]) -> str:
    kinds = Counter(r.match.opening.deadline.status for r in rows)
    names = {"date": "with a date", "not_open": "not open yet"}
    return ", ".join(f"{n} {names.get(k, k)}" for k, n in kinds.most_common())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="career-watch", description=__doc__)
    parser.add_argument("--fresh", action="store_true", help="don't reuse pages read earlier today")
    parser.add_argument("--config", default=ROOT / "config.yaml", type=Path)
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2

    today = date.today()
    fetcher = Fetcher(cache_dir=ROOT / "data" / "pages", fresh=args.fresh, today=today)
    store = Store.load(ROOT / "data" / "openings.json")
    before = len(store.openings)
    found, status = collect(fetcher, cfg["sources"])
    if all(s.error for s in status.values()):
        print("Every source failed (no internet?). The old list is kept.", file=sys.stderr)
        return 1
    rows, left = update(found, status, store, cfg, today)
    store.save()

    output = ROOT / "output"
    output.mkdir(exist_ok=True)
    sources = list(status.values())
    (output / "index.html").write_text(render(rows, sources, cfg, today))
    (output / "brief.md").write_text(brief(rows, sources, cfg, today))
    print(report(rows, status, left, store, before, fetcher.requests))
    print(f"\nopen {output / 'index.html'}")
    return 0
