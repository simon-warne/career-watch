"""Calendars: open events in Stockholm and online."""

import html
import json
import re
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from career_watch.deadlines import DATE, MONTHS, Deadline, date_of
from career_watch.model import Opening
from career_watch.sources.feeds import ParseError, day
from career_watch.text import clean, has_word, html_to_text


def _event(spec: dict, title: str, url: str, starts: date | None, **kw) -> Opening:
    kw.setdefault("org", spec.get("org", ""))
    kw.setdefault("kind", "event")
    return Opening(
        title=" ".join(title.split()),
        url=url,
        source=spec["name"],
        starts=starts,
        board=bool(spec.get("board")),
        **kw,
    )


def _inline(markup: str) -> str:
    """The words of a heading or a label, on one line."""
    return " ".join(html_to_text(markup).split())


# "Digitalt via Teams" is online, but the Digital Futures hub is a place.
ONLINE = re.compile(
    r"(?:online|webinar|zoom)\b|digitalt?(?:$|\s*[,(/–-]|\s+(?:via|på|i|möte|event)\b)", re.I
)


def _where(*named: str) -> dict:
    """ "Folkungagatan 44" and "Hybrid (Stockholm)" are one place; "Online" is none."""
    places = [re.sub(r"^hybrid\s*\((.*)\)$", r"\1", " ".join(x.split()), flags=re.I) for x in named]
    online = [p for p in places if ONLINE.match(p)]
    places = [p for p in places if p and p not in online]
    remote = bool(online) or any(re.search(r"\bonline\b", p, re.IGNORECASE) for p in places)
    return {"places": [", ".join(places)] if places else [], "remote": remote}


def _events_in(data) -> list[dict]:
    """The schema.org events in a block: one, a list, or a list inside something else."""
    if isinstance(data, list):
        return [event for x in data for event in _events_in(x)]
    if not isinstance(data, dict):
        return []
    types = data.get("@type") or ""
    if any(str(t).endswith("Event") for t in (types if isinstance(types, list) else [types])):
        return [data]
    return [e for key in ("@graph", "itemListElement", "item") for e in _events_in(data.get(key))]


def devevents(text: str, spec: dict) -> list[Opening]:
    """The page publishes its events as schema.org data."""
    found = []
    for block in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", text, re.DOTALL):
        try:
            data = json.loads(block)
        except ValueError as e:
            raise ParseError(f"not JSON ({e})") from e
        for x in _events_in(data):
            place = html.unescape((x.get("location") or {}).get("name") or "")
            off = re.search(r"Event(Cancelled|Postponed)$", str(x.get("eventStatus") or ""))
            found.append(
                _event(
                    spec,
                    html.unescape(x["name"]),
                    x["url"],
                    day(x.get("startDate")),
                    ends=day(x.get("endDate")),
                    text=clean(html.unescape(x.get("description") or "")),
                    places=[place] if place else [],
                    remote=not place,
                    skip=off[1].lower() if off else "",
                )
            )
    if not found:
        raise ParseError("no events in the page")
    return found


def aisweden(text: str, spec: dict) -> list[Opening]:
    cards = re.split(r'<div class="alpha-card ', text)[1:]
    found = []
    for card in cards:
        when = re.findall(r'<time datetime="([^"]+)"', card)
        title = re.search(r"<h3[^>]*>(.*?)</h3>", card, re.DOTALL)
        link = re.search(r'href="(/en/events/[^"]+)"', card)
        if not (when and title and link):
            continue
        places = re.findall(r'<span class="location">(.*?)</span>', card, re.DOTALL)
        about = html_to_text(card[title.end() :].split("Read more")[0])
        found.append(
            _event(
                spec,
                _inline(title[1]),
                urljoin("https://www.ai.se", link[1]),
                day(when[0]),
                ends=day(when[-1]),
                text=about,
                label=about,  # "Partner exclusive" stands above or in the description
                **_where(*map(_inline, places)),
            )
        )
    # All 38 cards could be read on 24 Dec 2026. A stray one without a day is no new layout.
    if len(found) <= len(cards) * 3 / 4:
        raise ParseError(f"{len(cards) - len(found)} of {len(cards)} event cards can't be read")
    return found


def teasers(text: str, spec: dict) -> list[Opening]:
    cards = re.findall(r'<article class="eventTeaser.*?</article>', text, re.DOTALL)
    if not cards:
        raise ParseError("no events in the page")
    found = []
    for card in cards:
        title = re.search(r'eventTeaser-heading">(.*?)</h2>', card, re.DOTALL)
        link = re.search(r'<a href="([^"]+)"', card)
        when = re.search(r'<time[^>]*datetime="([^"]+)"', card)
        if not (title and link and when):
            raise ParseError("an event without a title, a link or a day")
        kind = re.search(r'class="badge">(.*?)</div>', card, re.DOTALL)
        about = re.search(r'eventTeaser-text">(.*?)</p>', card, re.DOTALL)
        kind = _inline(kind[1]) if kind else ""
        places = re.findall(
            r'metadata-detailsItem--(?:location|venue)">(.*?)</div>', card, re.DOTALL
        )
        where = _where(*(map(_inline, places) if places else [spec["place"]]))
        where["places"] = [_in_town(place, spec) for place in where["places"]]
        found.append(
            _event(
                spec,
                _inline(title[1]),
                urljoin(spec["url"], html.unescape(link[1])),
                day(when[1]),
                text="\n".join(x for x in (kind, _inline(about[1]) if about else "") if x),
                label=kind,
                **where,
            )
        )
    return found


def _in_town(place: str, spec: dict) -> str:
    """ "Aula" is a room at the school, so it's in the school's city. `here` lists such words."""
    if has_word(place, spec.get("here", [])) and not has_word(place, [spec["place"]]):
        return f"{place}, {spec['place']}"
    return place


def next_teasers(url: str, text: str) -> str | None:
    """The link to the next page, if this one has it."""
    n = int((re.search(r"[?&]page=(\d+)", url) or [0, 1])[1]) + 1
    if not re.search(rf'href="[^"]*\?page={n}"', text):
        return None
    return f"{url.split('?')[0]}?page={n}"


def vevents(text: str, spec: dict) -> list[Opening]:
    """A calendar with the old hCalendar marks: vevent, dtstart, dtend."""
    if 'class="calendar__listing"' not in text and "No calendar events" not in text:
        raise ParseError("no calendar in the page")
    found = []
    for item in re.findall(r'<li class="calendar__event">.*?</li>', text, re.DOTALL):
        link = re.search(r'<a title="([^"]+)" href="([^"]+)"', item)
        when = re.search(r'class="dtstart" title="([^"]+)"', item)
        ends = re.search(r'class="dtend" title="([^"]+)"', item)
        place = re.search(r'<span class="location">(.*?)</span>', item, re.DOTALL)
        if not (link and when):
            raise ParseError("an event without a title or a day")
        where = (
            re.sub(r"\s*\((?:[A-Z]{2,5}, )?(.*)\)$", r", \1", _inline(place[1])) if place else ""
        )
        found.append(
            _event(
                spec,
                html.unescape(link[1]),
                urljoin(spec["url"], html.unescape(link[2])).split("?")[0],
                day(when[1]),
                ends=day(ends[1]) if ends else None,
                **_where(where or spec["place"]),
            )
        )
    if not found and "No calendar events" not in text:
        raise ParseError("no events in the calendar, and it doesn't say that it's empty")
    return found


UNION_CARD = re.compile(
    r'<a href="(?P<link>/kalendarium/[^"]+)" class="calendar-block\b(?P<body>.*?)</a>', re.DOTALL
)


def svingenjorer(text: str, spec: dict) -> list[Opening]:
    """The engineers' union. A card says who may come and the last day to register, but no year:
    that is only in the event's address ("/kalendarium/270128-…")."""
    cards = [(m["link"], m["body"], _card_facts(m["body"])) for m in UNION_CARD.finditer(text)]
    readable = [c for c in cards if "Datum" in c[2] and "Passar för" in c[2] and "<h2" in c[1]]
    if len(readable) <= len(cards) * 3 / 4:
        raise ParseError(f"{len(cards) - len(readable)} of {len(cards)} event cards can't be read")
    found = []
    when = _with_years([(link, facts["Datum"]) for link, _, facts in readable])
    for (link, body, facts), (first, last) in zip(readable, when, strict=True):
        note = (
            f'the page says "Anmäl senast: {facts["Anmäl senast"]}"'
            if facts.get("Anmäl senast")
            else ""
        )
        if not first:
            note += "; " if note else ""
            note += f'the event is on "{facts["Datum"]}", and the year isn\'t clear'
        members_only = "Icke-medlem" not in [x.strip() for x in facts["Passar för"].split(",")]
        found.append(
            _event(
                spec,
                _inline(re.search(r"<h2[^>]*>(.*?)</h2>", body, re.DOTALL)[1]),
                urljoin("https://www.sverigesingenjorer.se", html.unescape(link)),
                first,
                ends=last if last != first else None,
                deadline=Deadline(note=note or None, month_day=_no_year(facts.get("Anmäl senast"))),
                skip="for members only" if members_only else "",
                **_where(facts["place"]),
            )
        )
    return found


def _card_facts(body: str) -> dict[str, str]:
    """ "Datum: 28 januari" by its label. The line without a label is the place."""
    facts = {"place": ""}
    for line in re.findall(r'<div class="calendar-block__info">(.*?)</div>', body, re.DOTALL):
        line = _inline(line)
        # "Hus Zenit (lokal: Zero), Linköping" is a place, not a label
        label = re.match(r"([^\W\d]+(?: [^\W\d]+)?): (.*)", line)
        facts |= {label[1]: label[2]} if label else {"place": line}
    return facts


SWEDISH_DAYS = re.compile(
    r"(\d{1,2})(?:\s+([a-zåäö]+))?(?:\s*[-–]\s*(\d{1,2})(?:\s+([a-zåäö]+))?)?", re.IGNORECASE
)


def _month_days(words: str | None) -> list[tuple[int, int]]:
    """The first and last (month, day) of "28 januari", "16-17 februari", "30 januari - 1 mars"."""
    m = SWEDISH_DAYS.match(words or "")
    months = [MONTHS.get((x or "").lower()) for x in (m[2] or m[4], m[4] or m[2])] if m else []
    if not months or not all(months):
        return []
    return [(months[0], int(m[1])), (months[1], int(m[3] or m[1]))]


def _no_year(words: str | None) -> tuple[int, int] | None:
    return next(iter(_month_days(words)), None)


def _with_years(cards: list[tuple[str, str]]) -> list[tuple[date | None, date | None]]:
    """The first and last day of each event. The year is only in its address, and on 24 Dec 2026
    two of 48 had it wrong. The calendar is in order, so each month tells how many New Years have
    gone by since the first card. An address that doesn't fit what most of them say gives no day.
    """
    turns, turn, before = [], 0, None
    for _, words in cards:
        if first := _no_year(words):
            turn += bool(before and before - first[0] >= 6)
            before = first[0]
        turns.append(turn)
    said = []
    for (link, words), turn in zip(cards, turns, strict=True):
        m = re.search(r"/(\d\d)(\d\d)(\d\d)-", link)
        fits = m and _no_year(words) == (int(m[2]), int(m[3]))
        said.append(2000 + int(m[1]) - turn if fits else None)
    known = [year for year in said if year]
    base = next((y for y in set(known) if known.count(y) * 2 > len(known)), None)
    out = []
    for (_, words), turn, year in zip(cards, turns, said, strict=True):
        try:
            if base is None or year != base:
                raise ValueError
            first, last = _month_days(words)
            start = date(base + turn, *first)
            out.append((start, date(start.year + (last < first), *last)))
        except ValueError:
            out.append((None, None))
    return out


def iva(text: str, spec: dict) -> list[Opening]:
    """The coming events, which are in the page itself. The past ones are only in a script."""
    text = re.sub(r"<script\b.*?</script>", "", text, flags=re.DOTALL)
    items = text.split('class="event-list_events-item"')[1:]
    _, wrapper, rest = text.rpartition("event-list__wrapper")
    if "Kommande evenemang" not in text or not wrapper:
        raise ParseError("no list of coming events in the page")
    if not items and re.search(r'href="/det-iva-gor/evenemang/[^"]', rest):
        raise ParseError("events in the list, but none that can be read")
    found = []
    for item in items:
        title = re.search(r'event-teaser__heading">(.*?)</h2>', item, re.DOTALL)
        link = re.search(r'class="event-teaser__link" href="([^"]+)"', item)
        when = re.search(r'<time datetime="([^"]+)"', item, re.IGNORECASE)
        if not (title and link and when):
            raise ParseError("an event without a title, a link or a day")
        address = re.search(r'event-teaser__address-wrapper">(.*?)</div>', item, re.DOTALL)
        lines = re.findall(r"<p>(.*?)</p>", address[1], re.DOTALL) if address else []
        lines = [line for x in lines if (line := _inline(x))]
        found.append(
            _event(
                spec,
                _inline(title[1]),
                urljoin("https://www.iva.se", html.unescape(link[1])),
                day(when[1]),
                places=[x for x in lines if "digitalt" not in x.lower()][:1],
                remote=any("digitalt" in x.lower() for x in lines) or "Streamas Live" in item,
            )
        )
    return found


SPRINT = re.compile(
    r"(?P<labels>(?:<span[^>]*>[^<]*</span>\s*)+)</div>\s*<h3[^>]*>\s*"
    r'<a[^>]*href="(?P<link>/sprints/[^"]+)"[^>]*>(?P<title>.*?)</a>',
    re.DOTALL,
)


def apart(text: str, spec: dict) -> list[Opening]:
    """The coming sprints carry their dates and place as labels above the name."""
    coming = re.search(r'<section[^>]*id="upcoming".*?</section>', text, re.DOTALL)
    if not coming:
        raise ParseError("no part with the coming sprints")
    found = {}
    for m in SPRINT.finditer(text):
        labels = [
            _inline(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", m["labels"], re.DOTALL)
        ]
        dates = next((d for x in labels if (d := _span(x))), None)
        if not dates:
            continue
        found[m["link"]] = _event(
            spec,
            _inline(m["title"]),
            urljoin("https://www.apartresearch.com", m["link"]),
            dates[0],
            ends=dates[1],
            kind="hackathon",
            **_where(*(x for x in labels if not _span(x))),
        )
    if not found and "<article" in coming[0]:
        raise ParseError("a coming sprint without a name or days that can be read")
    return list(found.values())


MONTH_FIRST = re.compile(
    r"(?P<m1>[a-z]{3,9}) (?P<d1>\d{1,2})(?:, (?P<y1>20\d\d))?"
    r"(?: - (?:(?P<m2>[a-z]{3,9}) )?(?P<d2>\d{1,2}))?, (?P<y2>20\d\d)",
    re.IGNORECASE,
)
DAY_FIRST = re.compile(
    r"(?P<d1>\d{1,2})(?: (?P<m1>[a-z]{3,9}))?(?: (?P<y1>20\d\d))?"
    r"(?: - (?P<d2>\d{1,2}) (?P<m2>[a-z]{3,9}))? (?P<y2>20\d\d)",
    re.IGNORECASE,
)


def _span(label: str) -> tuple[date, date] | None:
    """ "Jan 15 - 17, 2027", "30 Jan – 1 Feb 2027", "Dec 30 - Jan 2, 2027", "Jan 15, 2027"."""
    label = re.sub(r"\s*[-–—]\s*", " - ", label.strip())
    m = MONTH_FIRST.fullmatch(label) or DAY_FIRST.fullmatch(label)
    if not m:
        return None
    year = int(m["y1"] or m["y2"])
    first = _day(f"{m['m1'] or m['m2']} {m['d1']}, {year}")
    last = _day(f"{m['m2'] or m['m1']} {m['d2'] or m['d1']}, {m['y2']}")
    if first and last and first > last and not m["y1"]:  # over New Year
        first = _day(f"{m['m1']} {m['d1']}, {year - 1}")
    return (first, last) if first and last and first <= last else None


def _day(words: str) -> date | None:
    m = re.fullmatch(DATE, words, re.IGNORECASE)
    return date_of(m.groupdict()) if m else None


# -- a calendar feed (iCal), such as Luma's for a city --------------------------------------------

HERE = ZoneInfo("Europe/Stockholm")
ESCAPED = {"n": "\n", "N": "\n"}


def ical(text: str, spec: dict) -> list[Opening]:
    """`place`: where the calendar is, for events whose address is only a link."""
    if "BEGIN:VCALENDAR" not in text:
        raise ParseError("not a calendar")
    lines = re.sub(r"\r?\n[ \t]", "", text)  # long lines are folded
    return [
        _ical_event(m[1], spec)
        for m in re.finditer(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", lines, re.DOTALL)
    ]


def _ical_event(block: str, spec: dict) -> Opening:
    raw = {}
    for line in block.splitlines():
        # A colon may stand inside quotes: ORGANIZER;CN="A: B":MAILTO:x
        if m := re.match(r'([\w-]+)((?:;[\w-]+=(?:"[^"]*"|[^;:"]*))*):(.*)', line):
            raw.setdefault(m[1].upper(), (m[2], m[3]))
    value = {
        k: re.sub(r"\\(.)", lambda m: ESCAPED.get(m[1], m[1]), v).strip()
        for k, (_, v) in raw.items()
    }
    if not value.get("SUMMARY") or "DTSTART" not in raw:
        raise ParseError("an event without a name or a day")
    link = value.get("URL") or next(
        iter(re.findall(r"https://\S+", value.get("DESCRIPTION", ""))), ""
    )
    if not link:
        raise ParseError(f"no link for {value['SUMMARY']}")
    named = re.search(r'CN=(?:"([^"]*)"|([^;]*))', raw.get("ORGANIZER", ("", ""))[0])
    where = value.get("LOCATION", "")
    title = value["SUMMARY"]
    return _event(
        spec,
        title,
        link,
        _ical_day(*raw["DTSTART"]),
        ends=_ical_day(*raw["DTEND"], end=True) if "DTEND" in raw else None,
        org=(named[1] or named[2] or "").strip() if named else "",
        text=clean(value.get("DESCRIPTION", "")),
        kind="hackathon" if has_word(title, ["hackathon*", "hack", "hacknight"]) else "event",
        places=[where if where and not where.startswith("http") else spec["place"]],
        skip="cancelled" if value.get("STATUS") == "CANCELLED" else "",
    )


def _ical_day(about: str, value: str, end: bool = False) -> date:
    """The day in Stockholm. An all-day event ends on the day before its DTEND."""
    try:
        if "T" not in value:
            return datetime.strptime(value, "%Y%m%d").date() - timedelta(days=end)
        when = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    except ValueError as e:
        raise ParseError(f"not a day: {value}") from e
    return when.replace(tzinfo=UTC).astimezone(HERE).date() if value.endswith("Z") else when.date()


# -- lablab.ai -------------------------------------------------------------------------------------

LABLAB_CARD = re.compile(
    r'<h2[^>]*data-slot="title"[^>]*>\s*<a href="(?P<link>/ai-hackathons/[^"]+)"[^>]*>'
    r"(?P<title>.*?)</a>"
    r'(?P<rest>.*?)(?=<h2[^>]*data-slot="title"|\Z)',
    re.DOTALL,
)


def lablab(text: str, spec: dict) -> list[Opening]:
    """Its hackathons, old ones too: those say Ended, and may leave out the year."""
    found = []
    for m in LABLAB_CARD.finditer(text):
        chips = [_inline(x) for x in re.findall(r'data-slot="chip"[^>]*>(.*?)</span>', m["rest"])]
        when = next((x for x in chips if _span(x)), None)
        ends = _span(when)[1] if when else None
        about = re.search(r'data-slot="meta"[^>]*>(.*?)</p>', m["rest"], re.DOTALL)
        state = re.search(r'data-slot="status-line"[^>]*>(.*?)</span>', m["rest"], re.DOTALL)
        ended = state and _inline(state[1]) == "Ended"
        if when:
            due = Deadline(quote=when, note="these are the days it runs; no last day to sign up")
        else:
            due = Deadline(quote=chips[0] if chips else None, note="the page gives no full dates")
        found.append(
            _event(
                spec,
                _inline(m["title"]),
                urljoin("https://lablab.ai", m["link"]),
                None,  # one that has begun can still be joined until it ends
                ends=ends,
                kind="hackathon",
                text=_inline(about[1]) if about else "",
                deadline=due,
                remote=True,
                skip="ended" if ended or (ends and ends < date.today()) else "",
            )
        )
    if not found:
        raise ParseError("no hackathons in the page")
    return found
