"""One row per opening: merge what several sources list, and remember it between runs."""

import dataclasses
import hashlib
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

from career_watch.deadlines import Deadline
from career_watch.fit import ELIGIBILITY, Left, Match, demands
from career_watch.model import Opening
from career_watch.text import host, slug, url_key

COMPANY_ENDINGS = {"ab", "publ", "inc", "ltd", "llc", "gmbh", "plc", "sa", "as", "asa", "oy", "bv"}


def _org(o: Opening) -> str:
    """The organiser however it's spelled. Without one, the listing's own site stands in."""
    org = " ".join(w for w in slug(o.org).split() if w not in COMPANY_ENDINGS)
    return org or host(o.url)


def employer(o: Opening) -> str:
    """Whom to count it under: "Amazon / AWS (Germany)" is Amazon."""
    return _org(replace(o, org=re.split(r"\s+/\s+|\s*\(", o.org)[0]))


def name_key(o: Opening) -> str | None:
    """Organiser and title."""
    org = _org(o)
    title = slug(re.sub(r"\((?:[mfwdxhg]\s*/\s*)+[mfwdxhg]\)", "", o.title, flags=re.IGNORECASE))
    # "BCG Visiting Associate" is "Visiting Associate" at BCG; "SWE Intern - Berlin" is in Berlin
    cities = {slug(city) for city in _cities(o)}
    cities |= {CITY_NAMES[city] for city in cities if city in CITY_NAMES}
    full = title
    for name in (org, *sorted(cities, key=len, reverse=True)):
        rest = " ".join(re.sub(rf"\b{re.escape(name)}\b", " ", title).split())
        title = rest or title
    if title != full:  # "- London, UK": the country goes with its city
        countries = {slug(part) for p in o.places for part in p.split(",")[1:]}
        countries |= {code for name in countries for code in COUNTRY_CODES.get(name, ())}
        for name in countries - {""}:
            title = re.sub(rf"(?<=\S)\s+{re.escape(name)}$", "", title)
    return f"{org}|{title}" if org and title else None


def event_key(o: Opening) -> str | None:
    """Two calendars seldom name the same organiser, but the title and the day are the same."""
    if o.kind not in ("event", "hackathon") or not o.starts:
        return None
    title = " ".join(w for w in slug(o.title).split() if not re.fullmatch(r"20\d\d", w))
    return f"event|{title}|{o.starts}" if title else None


def _towns(o: Opening) -> set[str]:
    """Every part of the places but the country; "online" if it has no other place."""
    parts = {slug(part) for place in o.places for part in place.split(",")} - {""}
    towns = {CITY_NAMES.get(part, part) for part in parts} - {*COUNTRY_CODES}
    return towns or ({"online"} if o.remote else set())


# As slug() writes them.
CITY_NAMES = {
    "lisboa": "lisbon",
    "munchen": "munich",
    "koln": "cologne",
    "wien": "vienna",
    "kobenhavn": "copenhagen",
    "goteborg": "gothenburg",
    "praha": "prague",
    "warszawa": "warsaw",
    "milano": "milan",
    "roma": "rome",
    "geneve": "geneva",
}
COUNTRY_CODES = {
    "united kingdom": ("uk", "gb"),
    "portugal": ("pt",),
    "germany": ("de",),
    "netherlands": ("nl",),
    "france": ("fr",),
    "spain": ("es",),
    "sweden": ("se",),
    "denmark": ("dk",),
    "poland": ("pl",),
    "ireland": ("ie",),
    "switzerland": ("ch",),
}


def _cities(o: Opening) -> list[str]:
    return [city for p in o.places if (city := p.split(",")[0].strip())]


def merge(
    openings: Iterable[Opening], judge: Callable[[Opening], Match | Left] | None = None
) -> list[Opening]:
    """Organisers' own listings first, so that they lead when a board lists the same opening.

    With `judge`, the best of one source's listings leads, and only those with the same demands
    are joined: London's "10 weeks in summer" says nothing about Amsterdam.
    """
    merged: list[Opening] = []
    asks: list[frozenset[str]] = []
    by_key: dict[str, list[int]] = {}
    judged = [(o, judge(o) if judge else None) for o in openings]
    score = {id(o): m.score if isinstance(m, Match) else -999 for o, m in judged}
    asked = {id(o): demands(m) for o, m in judged}
    over = {id(o) for o, m in judged if isinstance(m, Left) and m.why == "deadline passed"}
    closed: set[int] = set()  # their spots in `merged`
    kinds = {id(o): m.kind for o, m in judged if isinstance(m, Match) and m.kind != "job"}
    titled: list[str | None] = []  # what the leading ad's own title says it is
    # A title without its ad has nothing to lose points on, so an ad that was read goes first.
    for o in sorted((o for o, _ in judged), key=lambda o: (o.board, o.title_only, -score[id(o)])):
        links = {url_key(u) for u in (o.url, *o.more_urls)} - {None}
        spot = next(
            (
                i
                for key in (*sorted(links), name_key(o), event_key(o))
                if key
                for i in by_key.get(key, [])
                if _same(merged[i], o, by_link=key in links)
                and (asks[i] == asked[id(o)] or merged[i].source != o.source)
                and not (i in closed and _later(o, merged[i]))  # a board has the next round
            ),
            None,
        )
        if spot is None:
            merged.append(replace(o, links=list(o.links), places=list(o.places)))
            asks.append(asked[id(o)])
            titled.append(kinds.get(id(o)))
            if id(o) in over:
                closed.add(len(merged) - 1)
            spot = len(merged) - 1
        else:
            named = o.title_only and titled[spot]
            merged[spot] = _join(merged[spot], replace(o, kind=None) if named else o)
        for key in links | {name_key(o), event_key(o)} - {None}:
            if spot not in by_key.setdefault(key, []):
                by_key[key].append(spot)
    return merged


def _later(new: Opening, old: Opening) -> bool:
    return bool(new.deadline.day and old.deadline.day and new.deadline.day > old.deadline.day)


def _same(a: Opening, b: Opening, by_link: bool) -> bool:
    if any(source == b.source for source, _ in a.links):
        # One source: one application page with one deadline is one opening, and so is one
        # role in two cities. Two rounds, two dates, or two titles on a homepage are not.
        if a.deadline.day != b.deadline.day:
            return False
        if by_link and a.deadline.day and url_key(a.url) == url_key(b.url):
            return True
        return a.starts == b.starts and name_key(a) == name_key(b)
    if event_key(a) and event_key(a) == event_key(b):
        return bool(_towns(a) & _towns(b))
    return name_key(a) == name_key(b) or (by_link and _same_thing(a, b))


# Words that don't tell two openings on one page apart.
COMMON = set(
    "the a an and of for in at to on winter spring summer autumn fall program programme".split()
)


def _same_thing(a: Opening, b: Opening) -> bool:
    """Two sources give one address. A page for one listing has a number in it; a page like
    /programs may hold a hackathon and a fellowship, so there the titles must have a word in common.
    """
    shared = {url_key(u) for u in (a.url, *a.more_urls)} & {
        url_key(u) for u in (b.url, *b.more_urls)
    }
    if any(key and _has_number(key) for key in shared):
        return True
    words = [{w for w in slug(o.title).split() if not w.isdigit()} - COMMON for o in (a, b)]
    return bool(words[0] & words[1]) or not all(words)


def _has_number(key: str) -> bool:
    """In the path: "programs-2027" and 80000hours.org have none."""
    path = key[key.index("/") :] if "/" in key else key
    return bool(re.search(r"/jobs/\d|[0-9a-f]{8}-|(?<!\d)(?!20\d\d(?!\d))\d{3}", path))


def _join(a: Opening, b: Opening) -> Opening:
    links = a.links + [link for link in b.links if link not in a.links]
    places = a.places + [p for p in b.places if p not in a.places]
    due, other = a.deadline, b.deadline
    if other.day and b.posted and other.day < b.posted:
        pass  # a typo
    elif other.status in ("date", "rolling") and due.status == "unknown":
        note = f"from {b.source}, not on the organiser's own page"
        due = replace(other, note=note, source=other.source or b.source)
    elif due.day and other.day and due.day != other.day:
        due = replace(due, note=f"{b.source} says {other.day}")
    elif due.status == "rolling" and other.day:
        said = f"{b.source} says {other.day}"
        due = replace(due, note=f"{due.note}; {said}" if due.note else said)
    title, other_title = a.title, []
    who = ELIGIBILITY.search(b.text)
    text = f"{a.text}\n{who[0]}" if who and not ELIGIBILITY.search(a.text) else a.text
    if b.source == a.source and name_key(b) != name_key(a):
        other_title = [b.title]
    elif b.source == a.source and slug(b.title) != slug(a.title):
        for city in _cities(a):  # one role in several cities: the title shouldn't name just one
            title = (
                re.sub(rf"[\s,|(–—-]+{re.escape(city)}(?:,\s*[A-Z][\w ]+)?\)?\s*$", "", title)
                or title
            )
    return replace(
        a,
        title=title,
        text=text,
        also=a.also + other_title,
        links=links,
        places=places,
        deadline=due,
        remote=a.remote or (b.remote and not a.places),
        kind=a.kind or b.kind,
        hours=a.hours or b.hours,
        starts=a.starts or b.starts,
        ends=a.ends or b.ends,
        posted=a.posted or b.posted,
        funded=a.funded or b.funded,
    )


@dataclass
class Row:
    id: str
    match: Match
    new: bool = False
    stale_since: date | None = None  # its source failed today; last seen on this day
    was_due: date | None = None  # it had this deadline, now passed, and no longer states one
    vote: str | None = None  # like or dislike
    first_seen: date | None = None
    late: bool = False  # first seen on a Sunday after the sweep had read the list
    was: list[str] = dataclasses.field(default_factory=list)  # IDs of rows that became part of it


class Store:
    """data/openings.json: what is on the list, and when each opening was first seen."""

    def __init__(self, path: Path, data: dict):
        self.path = path
        self.openings: dict[str, dict] = data.get("openings", {})
        self.counts: dict[str, int] = data.get("counts", {})
        self.last: dict = data.get("last", {})  # the day, the sources and what was new
        self.first_run = not data
        self.late = False  # set by a run that comes after the sweep
        self.added = 0

    @classmethod
    def load(cls, path: Path) -> Store:
        return cls(path, json.loads(path.read_text()) if path.exists() else {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"counts": self.counts, "last": self.last, "openings": self.openings}
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))
        temporary.replace(self.path)

    def update(
        self,
        matches: list[Match],
        today: date,
        failed: set[str],
        judge: Callable[[Opening], Match | Left],
    ) -> list[Row]:
        known: dict[str, list[str]] = {}
        for id_, record in self.openings.items():
            for key in record["keys"]:
                known.setdefault(key, []).append(id_)
        rows: dict[str, Row] = {}
        kept: dict[str, dict] = {}
        closed = self._closed(today)
        paired = recognise(matches, known, closed)
        taken = {id_ for *_, id_ in paired}
        for m, keys, id_ in paired:
            new = id_ is None
            if new:
                id_ = _new_id(keys, {*self.openings, *rows})
                self.added += 1
            elif self._lost_a_source(id_, m, failed):
                continue  # kept below, as last seen with all its sources
            first = today.isoformat() if new else self.openings[id_]["first_seen"]
            rows[id_] = Row(
                id_, m, new and not self.first_run, first_seen=date.fromisoformat(first)
            )
            if not new:
                rows[id_].was = self._merged_into(id_, m, keys, known, taken, closed)
            kept[id_] = _record(m.opening, keys, first, today)
            if self.late if new else self.openings[id_].get("late"):
                rows[id_].late = kept[id_]["late"] = True
            if not new and (due := self._was_due(id_, m, today)):
                rows[id_].was_due = due
                kept[id_]["was_due"] = due.isoformat()

        for id_, record in self.openings.items():
            sources = {source for source, _ in record["opening"]["links"]}
            if id_ in rows or not sources & failed:
                continue
            m = judge(revive(record["opening"]))
            if isinstance(m, Match):
                first, last = (date.fromisoformat(record[k]) for k in ("first_seen", "last_seen"))
                late = record.get("late", False)
                rows[id_] = Row(id_, m, stale_since=last, first_seen=first, late=late)
                kept[id_] = record
        self.openings = kept
        return list(rows.values())

    def _merged_into(self, id_, m: Match, keys, known, taken, closed) -> list[str]:
        """Rows that are part of this one since this run: it has a key that only they had."""
        found = []
        for key in keys:
            owners = known.get(key, [])
            if key in self.openings[id_]["keys"]:
                continue
            if _level(key) == "link:" and len(owners) > 1:
                continue
            for x in owners:
                next_round = x in closed and _next_round(m.opening, closed[x])
                if x not in taken and x not in found and not next_round:
                    found.append(x)
        return found

    def _was_due(self, id_: str, m: Match, today: date) -> date | None:
        """The deadline an opening had before its listing stopped saying one, for two months."""
        if m.opening.deadline.status != "unknown":
            return None
        old = self.openings[id_]
        day = old["opening"]["deadline"]["day"] or old.get("was_due")
        day = date.fromisoformat(str(day)) if day else None
        return day if day and day < today <= day + timedelta(days=60) else None

    def _closed(self, today: date) -> dict[str, Opening]:
        """Openings whose deadline has passed: the same page may now hold the next round."""
        saved = {i: r["opening"] for i, r in self.openings.items()}
        past = {i for i, o in saved.items() if str(o["deadline"]["day"] or "9") < today.isoformat()}
        return {i: revive(saved[i]) for i in past}

    def _lost_a_source(self, id_: str, m: Match, failed: set[str]) -> bool:
        before = {source for source, _ in self.openings[id_]["opening"]["links"]}
        return bool((before - {source for source, _ in m.opening.links}) & failed)


def recognise(matches: list[Match], known: dict[str, list[str]], closed: dict[str, Opening]):
    """Pair each opening with its earlier ID: the same round on the same page first, then the same
    round by name (two cities may share it), then the same page and title, then a link of its own.
    """
    keyed = [(m, keys_of(m.opening)) for m in matches]
    ids: dict[int, str] = {}
    for level, by_name in (("round:", False), ("round:", True), ("", False), ("link:", False)):
        for i, (m, keys) in enumerate(keyed):
            for key in keys:
                if i in ids or _level(key) != level:
                    continue
                if level == "round:" and (key == _named_round(m.opening)) != by_name:
                    continue
                owners = known.get(key, [])
                free = [x for x in owners if x not in ids.values()]
                if level != "round:":
                    free = [
                        x for x in free if x not in closed or not _next_round(m.opening, closed[x])
                    ]
                if free and (len(owners) == 1 or level != "link:"):
                    ids[i] = free[0]
    return [(m, keys, ids.get(i)) for i, (m, keys) in enumerate(keyed)]


def _next_round(new: Opening, old: Opening) -> bool:
    """A later deadline or start. The same start with a later deadline is the same event."""
    if new.starts and old.starts:
        return new.starts > old.starts
    return _later(new, old)


def _level(key: str) -> str:
    return next((level for level in ("round:", "link:") if key.startswith(level)), "")


def _named_round(o: Opening) -> str:
    return f"round:{name_key(o)}|{o.deadline.day}|{o.starts}"


def keys_of(o: Opening) -> list[str]:
    """What identifies an opening between runs. The deadline and start tell two rounds apart."""
    links = [url_key(url) for _, url in o.links]
    own = [f"{k}|{slug(o.title)}" for k in links if k] or [k for k in [name_key(o)] if k]
    rounds = [f"round:{k}|{o.deadline.day}|{o.starts}" for k in own]
    if name_key(o) and _named_round(o) not in rounds:
        rounds.append(_named_round(o))
    keys = [*rounds, *own, *(f"link:{k}" for k in links if k)]
    return keys or [f"{o.source}|{slug(o.title)}"]  # no organiser and no usable address


def _new_id(keys: list[str], taken: set[str]) -> str:
    n = 0
    while True:
        id_ = hashlib.sha256(f"{keys[0]}#{n}".encode()).hexdigest()[:8]
        if id_ not in taken:
            return id_
        n += 1


def _record(o: Opening, keys: list[str], first: str, today: date) -> dict:
    saved = dataclasses.asdict(o)
    return {"keys": keys, "first_seen": first, "last_seen": today.isoformat(), "opening": saved}


def revive(saved: dict) -> Opening:
    def day(value):
        return date.fromisoformat(value) if isinstance(value, str) else value

    due = dict(saved["deadline"])
    due["day"] = day(due["day"])
    due["month_day"] = tuple(due["month_day"]) if due.get("month_day") else None
    fields = {**saved, "deadline": Deadline(**due)}
    fields |= {k: day(saved[k]) for k in ("starts", "ends", "posted")}
    fields["links"] = [tuple(link) for link in saved["links"]]
    return Opening(**fields)
