"""Write output/index.html and output/brief.md. Everything from a listing is escaped."""

import base64
import hashlib
import html
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from career_watch.fit import KIND_NAMES
from career_watch.store import Row
from career_watch.text import host

HERE = Path(__file__).parent
FIELD_NAMES = {
    "vc_startup": "VC and startups",
    "tech_ai": "Tech and AI",
    "quant": "Quant and trading",
}
PLACE_NAMES = {"europe": "Rest of Europe", "sweden": "Rest of Sweden", "outside": "Outside Europe"}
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
        return (-r.match.score, o.deadline.day or date.max, o.title.lower(), r.id)

    return sorted(rows, key=key)


def groups(rows: list[Row], cfg: dict, today: date) -> list[tuple[str, list[Row], bool]]:
    """(heading, rows, folded). Soonest first where the deadline is close, else best first."""
    ranked = rank(rows)
    bottom = [r for r in ranked if r.match.bottom]
    weak = [r for r in ranked if not r.match.bottom and r.match.score < cfg["weak_below"]]
    main = [r for r in ranked if not r.match.bottom and r.match.score >= cfg["weak_below"]]
    soon = cfg["closing_soon_days"]

    def part(*names: str) -> list[Row]:
        return [r for r in main if due_group(r, today, soon) in names]

    closing = sorted(part("soon"), key=lambda r: r.match.opening.deadline.day)
    return [
        (f"Closing within {soon} days", closing, False),
        ("Deadline later, or rolling", part("date", "rolling"), False),
        ("Deadline unknown: check the listing", part("unknown"), False),
        ("Not open yet", part("not_open"), False),
        ("Weak matches", weak, True),
        ("Doesn't fit you", bottom, True),
    ]


def render(rows: list[Row], sources: list[SourceStatus], cfg: dict, today: date) -> str:
    template = (HERE / "page.html").read_text()
    script = (HERE / "page.js").read_text()
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    soon = cfg["closing_soon_days"]
    parts = []
    for name, group, folded in groups(rows, cfg, today):
        if not group:
            continue
        body = "\n".join(_row(r, today, soon) for r in group)
        head = f'<h2>{esc(name)}</h2> <span class="count">{len(group)}</span>'
        if folded:
            body = f'<details class="fold"><summary>{head}</summary>{body}</details>'
        else:
            body = head + body
        parts.append(f"<section data-group>{body}</section>")

    failed = [s for s in sources if s.error]
    warned = [s for s in sources if s.warning]
    publishers = live(sources)
    new = sum(r.new for r in rows)
    summary = f"{nice(today)} · {len(rows)} openings from {len(publishers)} sources · {new} new"
    warning = ""
    if failed or warned:
        names = ", ".join(esc(s.name) for s in failed + warned)
        warning = f'<p class="warn">Could not be read properly today: {names}. Details below.</p>'
    kinds = sorted({r.match.kind for r in rows})
    fields = [f for f in cfg["points"]["field"] if any(r.match.field == f for r in rows)]
    places = [p for p in cfg["points"]["place"] if any(r.match.place == p for r in rows)]
    fill = {
        "CSP": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
        f"form-action 'none'; script-src 'sha256-{digest}'",
        "SUMMARY": esc(summary),
        "WARNING": warning,
        "KINDS": _options({k: kind_name(k) for k in kinds}),
        "FIELDS": _options({f: field_name(f) for f in fields}),
        "PLACES": _options({p: PLACE_NAMES.get(p, p.capitalize()) for p in places}),
        "DUES": _options({k: v.format(days=soon) for k, v in DUE_NAMES.items()}),
        "SECTIONS": "\n".join(parts) or "<section>Nothing found.</section>",
        "SOURCES_COUNT": f"{len(sources)} checked, {len(publishers)} with something for you, "
        f"{len(failed)} failed",
        "SOURCES": "\n".join(_source(s) for s in sources),
        "SCRIPT": script,
    }
    for key, value in fill.items():
        template = template.replace("{{" + key + "}}", value, 1)
    return template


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


def _is_web(url: str) -> bool:
    return bool(host(url)) and url.lower().startswith(("https://", "http://"))


def _link(url: str, text: str) -> str:
    if not _is_web(url):
        return esc(text)
    return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(text)}</a>'


def where(row: Row) -> str:
    o = row.match.opening
    named = o.places[:3] + ([f"{len(o.places) - 3} more"] if len(o.places) > 3 else [])
    if row.match.place in ("remote", "unknown") and o.remote:
        named = ["online" if row.match.kind in ("competition", "hackathon", "event") else "remote"]
    return " / ".join(named) or "place not stated"


def _row(row: Row, today: date, soon: int) -> str:
    m, o = row.match, row.match.opening
    group = due_group(row, today, soon)
    about = [o.org or f"via {o.source}", kind_name(m.kind), where(row)]
    if o.starts:
        about.append(
            nice(o.starts) + (f" to {nice(o.ends)}" if o.ends not in (None, o.starts) else "")
        )
    if row.stale_since:
        about.append(f"source not readable today, last seen {nice(row.stale_since)}")
    reasons = "".join(f"<li>{n:+d} {esc(why)}</li>" for n, why in m.points)
    says = f"<p>Same application: {esc('; '.join(o.also))}</p>" if o.also else ""
    if o.deadline.quote and re.match(r"[\w' ]+: 20\d\d-", o.deadline.quote):
        given = f"Deadline as {o.source}'s data gives it: “{o.deadline.quote}”"
        says += f"<p>{esc(given)}</p>"
    elif o.deadline.quote:
        says += f"<p>Deadline, in the source's words: “{esc(o.deadline.quote)}”</p>"
    if o.deadline.note:
        says += f"<p>Deadline: {esc(o.deadline.note)}</p>"
    links = " · ".join(_link(url, source) for source, url in o.links)
    data = f'data-kind="{esc(m.kind)}" data-field="{esc(m.field)}" data-place="{esc(m.place)}"'
    data += f' data-due="{group}"' + (' data-new="1"' if row.new else "")
    new = '<span class="new">new</span>' if row.new else ""
    return (
        f'<article id="o-{row.id}" {data}>'
        f'<div class="score" title="Points">{m.score}</div>'
        f'<div class="title">{_link(o.url, o.title)}{new}</div>'
        f"{_due(row, today, group)}"
        f'<div class="about"><details class="why"><summary>'
        f"{esc(' · '.join(a for a in about if a))}</summary>"
        f"<ul>{reasons}</ul>{says}<p>Listed by: {links} · ID {row.id}</p></details></div>"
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


def brief(rows: list[Row], sources: list[SourceStatus], cfg: dict, today: date) -> str:
    """At most 10 lines, for the daily or weekly brief to read."""
    shown = groups(rows, cfg, today)
    closing = shown[0][1]
    fresh = [r for r in rank(rows) if r.new and not r.match.bottom and r not in closing]
    fresh = [r for r in fresh if r.match.score >= cfg["weak_below"]]
    best = sorted(rank(closing)[:5], key=lambda r: r.match.opening.deadline.day)
    failed = [s.name for s in sources if s.error or s.warning]
    lines = [f"**Openings, {nice(today)}:** {len(closing)} close within 14 days, {len(fresh)} new."]
    lines[0] = lines[0].replace("14 days", f"{cfg['closing_soon_days']} days")
    lines += [f"- {_brief_due(r)} · {_brief_name(r)}" for r in best]
    lines += [f"- New · {_brief_name(r)} · {_brief_due(r)}" for r in fresh[:3]]
    if failed:
        lines.append(f"- Not readable today: {', '.join(failed[:5])}")
    return "\n".join(lines[:10]) + "\n"


def _brief_name(row: Row) -> str:
    o = row.match.opening
    title = _plain(o.title).replace("[", "(").replace("]", ")")
    url = re.sub(r"[\s)<>]", lambda m: f"%{ord(m[0]):02X}", o.url)
    name = f"[{title}]({url})" if _is_web(o.url) else title
    return name + (f", {_plain(o.org)}" if o.org else "")


def _plain(text: str) -> str:
    """One line, and no HTML: the brief gets pasted into other notes."""
    return " ".join(text.replace("<", "‹").replace(">", "›").split())


def _brief_due(row: Row) -> str:
    d = row.match.opening.deadline
    if d.day:
        earlier = ", may close earlier" if d.rolling else ""
        return f"{d.day:%a} {d.day.day} {d.day:%b} ({d.time or 'time unknown'}{earlier})"
    if d.month_day:
        return f"deadline {_day_month(d.month_day)}, no year given"
    return {"rolling": "rolling", "not_open": "not open yet"}.get(d.status, "deadline unknown")
