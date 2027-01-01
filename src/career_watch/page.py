"""Write output/index.html. Everything from a listing is escaped."""

import base64
import hashlib
import html
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from career_watch.fit import KIND_NAMES, is_abroad, target_year
from career_watch.store import Row, employer
from career_watch.text import host, slug

HERE = Path(__file__).parent
FIELD_NAMES = {
    "vc_startup": "VC and startups",
    "tech_ai": "Tech and AI",
    "quant": "Quant and trading",
}
PLACE_NAMES = {"europe": "Rest of Europe", "sweden": "Rest of Sweden", "outside": "Outside Europe"}
MARKS = ("visa:", "period:")  # what to ask about, shown on the row itself
DUE_NAMES = {
    "soon": "Within {days} days",
    "date": "Later",
    "rolling": "Rolling",
    "unknown": "Unknown",
    "not_open": "Not open yet",
}


@dataclass
class SourceStatus:
    name: str
    read: int = 0
    shown: int = 0
    error: str | None = None
    warning: str | None = None
    board: bool = False
    publisher: str = ""  # AISafety.com's three lists are one publisher
    may_be_empty: bool = False  # a calendar with nothing coming up is no fault

    @property
    def text(self) -> str:
        return self.error or self.warning or ("ok" if self.read else "nothing listed")


def live(sources: Iterable[SourceStatus]) -> list[str]:
    """The publishers that answered in this run with something for you (PRD §1)."""
    answered = [s for s in sources if s.shown and s.read and not s.error]
    return list(dict.fromkeys(s.publisher or s.name for s in answered))


def nice(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b} {day.year}"


def due_group(row: Row, today: date, soon: int) -> str:
    d = row.match.opening.deadline
    if d.day:
        return "soon" if (d.day - today).days <= soon else "date"
    return d.status


def rank(rows: list[Row]) -> list[Row]:
    def key(r: Row):
        o = r.match.opening
        return (r.match.later, -r.match.score, o.deadline.day or date.max, o.title.lower(), r.id)

    return sorted(rows, key=key)


@dataclass
class Fold:
    name: str
    rows: list[Row]
    more: int = 0  # how many rank below the ones shown


@dataclass
class Section:
    name: str
    main: list[Row]
    folds: list[Fold]

    @property
    def listed(self) -> list[Row]:
        """What is worth acting on: all but the weak matches and those that don't fit."""
        return self.main + [
            r for f in self.folds if f.name in (MORE, ASK, FULL_TIME) for r in f.rows
        ]


MORE = "More, ranked lower"
ASK = "Ask about dates"
FULL_TIME = "Full-time: would mean pausing a programme"


def sections(rows: list[Row], cfg: dict) -> list[Section]:
    """The page, best first in each part (PRD-v2 §3). Every row stands in one place."""
    ranked, most = rank(rows), cfg["full_time"]["shown"]
    found = []
    for name, rules in cfg["sections"].items():
        parts: dict[str, list[Row]] = {}
        always = rules.get("always", [])
        earlier = f"{target_year(cfg) - 1} round: watch for {target_year(cfg)}"
        weak_name = "Saved: elsewhere, with fewer points" if always else "Weak matches"
        for r in ranked:
            m = r.match
            if m.section != name or r.vote == "dislike":
                continue
            if m.bottom:
                part = "Doesn't fit you"
            elif m.full_time:
                part = FULL_TIME
            elif m.watch:
                part = earlier
            elif m.ask:
                part = ASK
            elif m.score >= cfg["weak_below"] or m.place in always:
                part = "main"
            else:
                part = weak_name
            parts.setdefault(part, []).append(r)
        if "abroad" in rules and (rest := parts.get("main", [])[rules["shown"] :]):
            parts["main"], parts[MORE] = parts["main"][: rules["shown"]], rest
        names = (MORE, ASK, FULL_TIME, earlier, weak_name, "Doesn't fit you")
        folds = [Fold(n, parts[n]) for n in names if n in parts]
        for f in folds:
            if f.name == FULL_TIME:
                below = f.rows[most:]
                liked = [r for r in below if r.vote == "like"]
                f.rows, f.more = f.rows[:most] + liked, len(below) - len(liked)
        found.append(Section(name, parts.get("main", []), folds))
    return found


@dataclass
class Watched:
    """An employer whose ads were for an earlier round: who to expect, and about when."""

    org: str
    url: str
    cities: list[str]
    ads: int
    posted: date | None


def watch_list(rows: list[Row], cfg: dict) -> list[Watched]:
    """One line per employer in the fold of earlier rounds, the best first."""
    by_org: dict[str, list[Row]] = {}
    for s in sections(rows, cfg):
        for r in (r for f in s.folds for r in f.rows if r.match.watch and not r.match.bottom):
            by_org.setdefault(employer(r.match.opening), []).append(r)
    found = []
    for group in by_org.values():
        openings = [r.match.opening for r in group]
        cities = {p.split(",")[0].strip() for o in openings for p in o.places}
        posted = min((o.posted for o in openings if o.posted), default=None)
        first = openings[0]
        found.append(
            Watched(first.org or host(first.url), first.url, sorted(cities), len(group), posted)
        )
    return found


def on_page(rows: list[Row], cfg: dict) -> list[Row]:
    """All rows but the full-time jobs that rank below the ones shown."""
    placed = sections(rows, cfg)
    return [r for s in placed for r in (*s.main, *(r for f in s.folds for r in f.rows))]


def shortlist(rows: list[Row]) -> list[Row]:
    """What you liked, soonest deadline first."""
    liked = [r for r in rank(rows) if r.vote == "like"]
    return sorted(liked, key=lambda r: r.match.opening.deadline.day or date.max)


def closing(rows: list[Row], cfg: dict, today: date) -> list[Row]:
    """Everything worth acting on whose deadline is close, soonest first."""
    listed = [r for s in sections(rows, cfg) for r in s.listed]
    soon = [r for r in rank(listed) if due_group(r, today, cfg["closing_soon_days"]) == "soon"]
    return sorted(soon, key=lambda r: r.match.opening.deadline.day)


def policy(served: bool) -> str:
    """What the browser may do with the page: run its one script, and nothing from outside."""
    digest = hashlib.sha256((HERE / "page.js").read_bytes()).digest()
    return (
        "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; "
        f"script-src 'sha256-{base64.b64encode(digest).decode()}'"
        + ("; connect-src 'self'" if served else "")
    )


def render(
    rows: list[Row],
    sources: list[SourceStatus],
    cfg: dict,
    today: date,
    *,
    read: date | None = None,
    gone: Iterable[dict] = (),
    tips: Iterable[str] = (),
    token: str | None = None,
) -> str:
    """The page. With a token it's the served one, whose buttons can save a vote."""
    template = (HERE / "page.html").read_text()
    script = (HERE / "page.js").read_text()
    served = token is not None
    soon = cfg["closing_soon_days"]
    placed = sections(rows, cfg)
    shown = on_page(rows, cfg)
    watched = _watch_list(watch_list(rows, cfg), target_year(cfg))
    parts = [
        _section(s, today, soon, served) + (watched if is_abroad(s.name, cfg) else "")
        for s in placed
    ]

    failed = [s for s in sources if s.error]
    warned = [s for s in sources if s.warning]
    publishers = live(sources)
    new = sum(r.new for r in shown)
    origin = f" from {len(publishers)} sources" if sources else ""
    summary = f"{nice(today)} · {len(shown)} openings{origin} · {new} new"
    old = read and read != today
    if old:
        summary += f" · list from {nice(read)}"
    warning = ""
    if failed or warned:
        names = ", ".join(esc(s.name) for s in failed + warned)
        when = f"on {nice(read)}" if old else "today"
        warning = f'<p class="warn">Could not be read properly {when}: {names}. Details below.</p>'
    kinds = sorted({r.match.kind for r in shown})
    fields = [f for f in cfg["points"]["field"] if any(r.match.field == f for r in rows)]
    places = [p for p in cfg["points"]["place"] if any(r.match.place == p for r in rows)]
    fill = {
        "CSP": policy(served),
        "TOKEN": f'<meta name="vote-token" content="{esc(token)}">' if served else "",
        "SUMMARY": esc(summary),
        "WARNING": warning,
        "KINDS": _options({k: kind_name(k) for k in kinds}),
        "FIELDS": _options({f: field_name(f) for f in fields}),
        "PLACES": _options({p: PLACE_NAMES.get(p, p.capitalize()) for p in places}),
        "DUES": _options({k: v.format(days=soon) for k, v in DUE_NAMES.items()}),
        "NAV": "".join(
            f'<a href="#{_anchor(s.name)}">{esc(s.name)} '
            f'<span class="count">{len(s.main)}</span></a>'
            for s in placed
        ),
        "SHORTLIST": _shortlist(shortlist(rows), list(gone), today, served),
        "HIDDEN": _hidden([r for r in rank(rows) if r.vote == "dislike"], served),
        "TIPS": "".join(f'<p class="tip">{esc(t)}</p>' for t in tips),
        "CLOSING": _closing(closing(rows, cfg, today), today, soon),
        "SECTIONS": "\n".join(parts),
        "SOURCES_COUNT": f"{len(sources)} checked, {len(publishers)} with something for you, "
        f"{len(failed)} failed"
        if sources
        else "shown after the next run",
        "SOURCES": "\n".join(_source(s) for s in sources),
        "SCRIPT": script,
    }
    for key, value in fill.items():
        template = template.replace("{{" + key + "}}", value, 1)
    return template


def _anchor(name: str) -> str:
    return slug(name).replace(" ", "-")


def _section(s: Section, today: date, soon: int, served: bool) -> str:
    main = "\n".join(_row(r, today, soon, served) for r in s.main)
    body = f"<div data-group>{main or EMPTY}</div>"
    for f in s.folds:
        more = f'<p class="muted">{f.more} more rank below these.</p>' if f.more else ""
        body += (
            f'<details class="fold" data-group><summary><h3>{esc(f.name)}</h3> '
            f'<span class="count">{len(f.rows)}</span></summary>'
            + "\n".join(_row(r, today, soon, served) for r in f.rows)
            + f"{more}</details>"
        )
    head = f'<h2>{esc(s.name)}</h2> <span class="count">{len(s.main)}</span>'
    return f'<section id="{_anchor(s.name)}">{head}{body}</section>'


def _watch_list(found: list[Watched], target: int) -> str:
    if not found:
        return ""
    lines = ""
    for w in found:
        cities = ", ".join(w.cities[:4]) + (f", {len(w.cities) - 4} more" * (len(w.cities) > 4))
        about = [cities, f"{w.ads} ad{'s' if w.ads > 1 else ''}"]
        about += [f"from {w.posted.day} {w.posted:%b %Y}"] if w.posted else []
        said = esc(" · ".join(a for a in about if a))
        lines += f'<li>{_link(w.url, w.org)} <span class="muted">{said}</span></li>'
    head = f'<h2>Watch for {target}</h2> <span class="count">{len(found)}</span>'
    return (
        f'<section id="watch"><details class="fold"><summary>{head}</summary>'
        '<p class="muted">Employers with ads for an earlier round. The day is the earliest one '
        "their ads give, or when a list first had them.</p>"
        f'<ul class="hidden-rows">{lines}</ul></details></section>'
    )


EMPTY = '<p class="muted">Nothing here right now.</p>'


def _line(r: Row, today: date) -> str:
    """A link down to the row, with its day."""
    o = r.match.opening
    if day := o.deadline.day:
        left = (day - today).days
        when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
        due = f'<span class="day">{day:%a} {day.day} {day:%b}<small>{when}</small></span>'
    else:
        name = {"rolling": "rolling", "not_open": "not open yet"}.get(o.deadline.status, "no date")
        due = f'<span class="muted">{name}</span>'
    return (
        f'<li data-for="o-{r.id}">{due}<span><a href="#o-{r.id}">{esc(o.title)}</a>'
        f"<small>{esc(r.match.section)}</small></span></li>"
    )


def _button(id_: str, vote: str, text: str, name: str = "", pressed: bool | None = None) -> str:
    state = "" if pressed is None else f' aria-pressed="{str(pressed).lower()}"'
    label = f' aria-label="{esc(f"{text}: {name}")}"' if name else ""
    return (
        f'<button type="button" data-id="{esc(id_)}" data-vote="{vote}"{state}{label}>'
        f"{esc(text)}</button>"
    )


def _shortlist(rows: list[Row], gone: list[dict], today: date, served: bool) -> str:
    if not rows and not gone:
        return ""
    lines = [_line(r, today) for r in rows]
    for v in gone:
        remove = _button(v["id"], "", "Remove", v["title"]) if served else ""
        lines.append(
            f'<li><span class="muted">no longer listed</span><span>{_link(v["url"], v["title"])}'
            f"<small>{esc(v['org'])}</small>{remove}</span></li>"
        )
    head = f'<h2>Shortlist</h2> <span class="count">{len(lines)}</span>'
    return f'<section id="shortlist">{head}<ul class="closing">{"".join(lines)}</ul></section>'


def _hidden(rows: list[Row], served: bool) -> str:
    if not rows:
        return ""
    lines = "".join(
        f"<li>{_link(r.match.opening.url, r.match.opening.title)} "
        f'<span class="muted">{esc(r.match.opening.org)}</span> '
        + (_button(r.id, "", "Undo", r.match.opening.title) if served else "")
        + "</li>"
        for r in rows
    )
    head = f'<h2>Hidden by you</h2> <span class="count">{len(rows)}</span>'
    return (
        f'<section><details class="fold" id="hidden"><summary>{head}</summary>'
        f'<ul class="hidden-rows">{lines}</ul></details></section>'
    )


def _closing(rows: list[Row], today: date, soon: int) -> str:
    if not rows:
        return ""
    lines = [_line(r, today) for r in rows]
    head = f'<h2>Closing within {soon} days</h2> <span class="count">{len(rows)}</span>'
    return f'<section id="closing">{head}<ul class="closing">{"".join(lines)}</ul></section>'


def esc(text: object) -> str:
    return html.escape(str(text), quote=True).replace("{{", "&#123;&#123;")


def kind_name(kind: str) -> str:
    return KIND_NAMES.get(kind, kind.replace("_", " "))


def field_name(name: str) -> str:
    return FIELD_NAMES.get(name, name.capitalize())


def _options(names: dict[str, str]) -> str:
    options = ['<option value="">All</option>']
    options += [f'<option value="{esc(k)}">{esc(v)}</option>' for k, v in names.items()]
    return "".join(options)


def is_web(url: str) -> bool:
    return bool(host(url)) and url.lower().startswith(("https://", "http://"))


def _link(url: str, text: str) -> str:
    if not is_web(url):
        return f'<span class="name">{esc(text)}</span>'
    return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(text)}</a>'


def where(row: Row) -> str:
    o = row.match.opening
    named = o.places[:3] + ([f"{len(o.places) - 3} more"] if len(o.places) > 3 else [])
    if row.match.place in ("remote", "unknown") and o.remote:
        named = ["online" if row.match.kind in ("competition", "hackathon", "event") else "remote"]
    return " / ".join(named) or "place not stated"


def marks(row: Row) -> list[str]:
    return [why for _, why in row.match.points if why.startswith(MARKS)]


def _row(row: Row, today: date, soon: int, served: bool = False) -> str:
    m, o = row.match, row.match.opening
    group = due_group(row, today, soon)
    about = [o.org or f"via {o.source}", kind_name(m.kind), where(row)]
    if o.starts:
        about.append(
            nice(o.starts) + (f" to {nice(o.ends)}" if o.ends not in (None, o.starts) else "")
        )
    about += marks(row)
    if row.stale_since:
        about.append(f"source not readable, last seen {nice(row.stale_since)}")
    reasons = "".join(f"<li>{n:+d} {esc(why)}</li>" for n, why in m.points)
    says = f"<p>Same application: {esc('; '.join(o.also))}</p>" if o.also else ""
    if o.deadline.quote and re.match(r"[\w' ]+: 20\d\d-", o.deadline.quote):
        given = f"Deadline as {o.deadline.source or o.source}'s data gives it: “{o.deadline.quote}”"
        says += f"<p>{esc(given)}</p>"
    elif o.deadline.quote:
        says += f"<p>Deadline, in the source's words: “{esc(o.deadline.quote)}”</p>"
    if o.deadline.note:
        says += f"<p>Deadline: {esc(o.deadline.note)}</p>"
    links = " · ".join(_link(url, source) for source, url in o.links)
    data = f'data-kind="{esc(m.kind)}" data-field="{esc(m.field)}" data-place="{esc(m.place)}"'
    data += f' data-due="{group}"' + (' data-new="1"' if row.new else "")
    new = '<span class="new">new</span>' if row.new else ""
    vote = ""
    if served:
        vote = (
            f'<div class="vote">{_button(row.id, "like", "Like", o.title, row.vote == "like")}'
            f"{_button(row.id, 'dislike', 'Dislike', o.title)}</div>"
        )
    return (
        f'<article id="o-{row.id}" {data}>'
        f'<div class="score" title="Points">{m.score}</div>'
        f'<div class="title">{_link(o.url, o.title)}{new}</div>'
        f"{_due(row, today, group)}"
        f'<div class="about"><details class="why"><summary>'
        f"{esc(' · '.join(a for a in about if a))}</summary>"
        f"<ul>{reasons}</ul>{says}<p>Listed by: {links} · ID {row.id}</p></details></div>"
        f"{vote}"
        "</article>"
    )


def _due(row: Row, today: date, group: str) -> str:
    d = row.match.opening.deadline
    if d.day:
        left = (d.day - today).days
        when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
        text = f"<b>{nice(d.day)}</b><small>{when} · {esc(d.time or 'time unknown')}"
        text += " · may close earlier</small>" if d.rolling else "</small>"
        return f'<div class="due {"soon" if group == "soon" else ""}">{text}</div>'
    name = {"rolling": "rolling", "not_open": "not open yet"}.get(d.status, "deadline unknown")
    extra = "<small>the listing hints at one, see details</small>" if d.note else ""
    if d.month_day:
        extra = f"<small>the listing says {_day_month(d.month_day)}, without a year</small>"
    return f'<div class="due muted">{name}{extra if d.status == "unknown" else ""}</div>'


def _day_month(month_day: tuple[int, int]) -> str:
    month, day = month_day
    return f"{day} {date(2000, month, 1):%b}"


def _source(s: SourceStatus) -> str:
    css = ' class="warn"' if s.error or s.warning else ""
    return (
        f'<tr><td>{esc(s.name)}</td><td class="n">{s.read}</td><td class="n">{s.shown}</td>'
        f"<td{css}>{esc(s.text)}</td></tr>"
    )
