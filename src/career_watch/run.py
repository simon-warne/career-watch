"""uv run career-watch: read every source, rank what fits, write the page and openings.md."""

import argparse
import dataclasses
import sys
import time
import webbrowser
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from career_watch import hub
from career_watch.config import ConfigError, load_config
from career_watch.fit import NO_RIGHT, Left, Match, demands, judge, unused_by_hand
from career_watch.http import Fetcher, FetchError
from career_watch.model import Opening
from career_watch.page import SourceStatus, live, on_page, render
from career_watch.sources import ParseError, read
from career_watch.store import COUNTRY_CODES, Row, Store, merge, name_key, revive
from career_watch.text import slug
from career_watch.votes import Votes, suggestions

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
                may_be_empty=bool(spec.get("may_be_empty")),
            )
    return found, status


def collect_patiently(
    fetcher: Callable[[], Fetcher], specs: list[dict], minutes: int, sleep=time.sleep
) -> tuple[dict[str, list[Opening]], dict[str, SourceStatus]]:
    """Without internet, try again every minute: a Mac that has just woken up may need some."""
    while True:
        found, status = collect(fetcher(), specs)
        if minutes <= 0 or not all(s.error for s in status.values()):
            return found, status
        minutes -= 1
        sleep(60)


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
    votes: Votes | None = None,
) -> tuple[list[Row], Counter]:
    left, fitting = LeftOut(), []
    for openings in found.values():
        for o in openings:
            result = judge(o, cfg, today)
            if isinstance(result, Left):
                left[result.why] += 1
                if result.why == "maybe for students":
                    left.titles.append(f"{o.source}: {o.title} {o.url}")
                no = result.why == "deadline passed" or result.why.startswith(NO_RIGHT)
                if not no or o.board:
                    continue  # the organiser's own no must also close a board's copy
            fitting.append(o)
    if not any(s.error for s in status.values()):
        left.unused = unused_by_hand([o for listed in found.values() for o in listed], cfg)
    # Judged again after merging: a second source may add a deadline or a place.
    judged = [judge(o, cfg, today) for o in merge(fitting, lambda o: judge(o, cfg, today))]
    matches = [m for m in judged if isinstance(m, Match)]
    for name, s in status.items():
        if not (s.error or s.read or s.may_be_empty) and store.counts.get(name, 0) > 0:
            s.warning = f"suddenly empty (last time: {store.counts[name]})"
        if not s.error and not s.warning:
            store.counts[name] = s.read
    failed = {name for name, s in status.items() if s.error or s.warning}
    rows = _dress(store.update(matches, today, failed, lambda o: judge(o, cfg, today)), cfg)
    if votes is not None:
        votes.apply(rows, today)
    count_shown(rows, status.values(), cfg)
    store.last = {
        "day": today.isoformat(),
        "sources": [dataclasses.asdict(s) for s in status.values()],
        "new": [r.id for r in rows if r.new],
        "stale": [r.id for r in rows if r.stale_since],
    }
    return rows, left


def _dress(rows: list[Row], cfg: dict) -> list[Row]:
    """What the store knows beside the listing: a deadline that was, and what you've hidden."""
    for r in rows:
        if r.was_due:
            why = f"probably closed: the deadline was {r.was_due}, and now none is given"
            r.match.bottom = True
            r.match.points.append((cfg["points"]["bottom"], why))
    return [r for r in rows if r.id not in cfg["hide"]]


def count_shown(rows: list[Row], sources: Iterable[SourceStatus], cfg: dict) -> None:
    shown = on_page(rows, cfg)
    for s in sources:
        s.shown = sum(any(name == s.name for name, _ in r.match.opening.links) for r in shown)


def saved_list(
    store: Store, cfg: dict, today: date, votes: Votes
) -> tuple[list[Row], list[SourceStatus], date | None]:
    """The list of the last run, judged as of today, and the day it was read. A file from before
    the runs were saved says only when each opening was last seen."""
    new, stale = set(store.last.get("new", [])), set(store.last.get("stale", []))
    rows = []
    for id_, record in store.openings.items():
        m = judge(revive(record["opening"]), cfg, today)
        if not isinstance(m, Match):
            continue  # its deadline has passed since then, or a rule has changed
        r = Row(id_, m, new=id_ in new, first_seen=date.fromisoformat(record["first_seen"]))
        r.late = record.get("late", False)
        if id_ in stale:
            r.stale_since = date.fromisoformat(record["last_seen"])
        elif record.get("was_due"):
            r.was_due = date.fromisoformat(record["was_due"])
        rows.append(r)
    rows = _dress(rows, cfg)
    votes.apply(rows, today)
    sources = [SourceStatus(**s) for s in store.last.get("sources", [])]
    count_shown(rows, sources, cfg)
    day = store.last.get("day") or max(
        (r["last_seen"] for r in store.openings.values()), default=""
    )
    return rows, sources, date.fromisoformat(day) if day else None


def write(
    output: Path,
    rows: list[Row],
    sources: list[SourceStatus],
    cfg: dict,
    today: date,
    read: date | None,
    votes: Votes,
) -> None:
    """The page, without buttons since it's a plain file, and the file for the hub."""
    output.mkdir(exist_ok=True)
    more = {"read": read, "gone": votes.gone(rows), "tips": suggestions(votes, cfg)}
    (output / "index.html").write_text(render(rows, sources, cfg, today, **more))
    hub.write(hub.path_of(cfg, output), rows, cfg, today, read)


def take_ticks(
    cfg: dict, store: Store, votes: Votes, today: date, output: Path = ROOT / "output"
) -> int:
    """Save the boxes ticked in the sweep as votes, and write the file again without them. Of two
    ticks on one opening the last one counts."""
    path = hub.path_of(cfg, output)
    try:
        found, unclear = hub.ticks(hub.read_text(path))
    except OSError as e:
        print(f"{path} can't be read: {e}", file=sys.stderr)
        return 0
    for line in unclear:
        print(f"{path.name}: can't tell what this tick is for: {line}", file=sys.stderr)
    if not found:
        return 0
    rows, _, read_day = saved_list(store, cfg, today, votes)
    listed = {r.id: r for r in rows}
    wanted = {id_: vote for _, vote, id_ in found}
    for id_, vote in wanted.items():
        if id_ in listed:
            votes.set(listed[id_], vote, today)
    for line, _, id_ in found:
        if id_ not in listed:
            print(f"{path.name}: no longer on the list: {line}", file=sys.stderr)
    votes.apply(rows, today)
    hub.write(path, rows, cfg, today, read_day, used={line for line, *_ in found})
    return len(wanted.keys() & listed.keys())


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


def stockholm_events(rows: list[Row], cfg: dict) -> str:
    """PRD-v2 §1: how many of the events in Stockholm fit."""
    here = [r.match for r in rows if r.match.section == "Events" and r.match.place == "stockholm"]
    ahead, least = [m for m in here if not m.bottom], cfg["weak_below"]
    fit = sum(m.score >= least for m in ahead)
    return f"events in Stockholm: {len(ahead)} ahead, {fit} with {least} points or more"


def report(rows, status, left, store: Store, before: int, requests: int, cfg: dict) -> str:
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
        stockholm_events(rows, cfg),
        f"left out: {', '.join(_left_out(left))}",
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


def _left_out(left: Counter) -> list[str]:
    """The six most common reasons, and always those that hide an opening abroad."""
    common = left.most_common(6)
    common += [x for x in left.most_common() if x[0].startswith(NO_RIGHT) and x not in common]
    return [f"{n} {why}" for why, n in common]


def _deadlines(rows: list[Row]) -> str:
    kinds = Counter(r.match.opening.deadline.status for r in rows)
    names = {"date": "with a date", "not_open": "not open yet"}
    return ", ".join(f"{n} {names.get(k, k)}" for k, n in kinds.most_common())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="career-watch", description=__doc__)
    parser.add_argument(
        "command",
        nargs="?",
        choices=["run", "open"],
        default="run",
        help="run (the default) reads the sources; open shows the last list, with buttons",
    )
    parser.add_argument("--fresh", action="store_true", help="don't reuse pages read earlier today")
    parser.add_argument(
        "--patient", action="store_true", help="wait up to 10 minutes for the internet"
    )
    parser.add_argument("--config", default=ROOT / "config.yaml", type=Path)
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    data, output = ROOT / "data", ROOT / "output"
    try:
        votes = Votes(data / "votes.json")
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    if args.command == "open":
        return show(cfg, data, output)

    today = date.today()
    fetchers = []

    def fetcher() -> Fetcher:
        fetchers.append(Fetcher(cache_dir=data / "pages", fresh=args.fresh, today=today))
        return fetchers[-1]

    store = Store.load(data / "openings.json")
    before = len(store.openings)
    ticks = take_ticks(cfg, store, votes, today, output)
    found, status = collect_patiently(fetcher, cfg["sources"], 10 if args.patient else 0)
    if all(s.error for s in status.values()):
        print("Every source failed (no internet?). The old list is kept.", file=sys.stderr)
        rows, sources, read_day = saved_list(store, cfg, today, votes)
        write(output, rows, sources, cfg, today, read_day, votes)  # as of today, with its own date
        return 1
    store.late = hub.too_late(datetime.now())
    rows, left = update(found, status, store, cfg, today, votes)
    store.save()
    write(output, rows, list(status.values()), cfg, today, today, votes)
    print(report(rows, status, left, store, before, fetchers[-1].requests, cfg))
    if ticks:
        print(f"{ticks} votes from the sweep")
    for tip in suggestions(votes, cfg):
        print(f"\n{tip}")
    print(f"\nopen {output / 'index.html'}   or, to like and dislike: uv run career-watch open")
    return 0


def show(cfg: dict, data: Path, output: Path) -> int:
    """Serve the last list on this Mac until Ctrl+C."""
    from career_watch.server import make_server  # it needs this module

    if not (data / "openings.json").exists():
        print("There's no list yet: uv run career-watch", file=sys.stderr)
        return 1
    try:
        server = make_server(cfg, data, output)
    except OSError:  # the usual port is taken, perhaps by another window with this page
        server = make_server(cfg, data, output, port=0)
    address = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"{address}\nOnly this Mac can open it. Ctrl+C stops it.")
    webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return 0
