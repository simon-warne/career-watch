"""Decide whether an opening is shown and how it ranks. Every point comes with its reason.

All words, weights and dates come from config.yaml. What the listing doesn't say is never filled
in: it scores nothing, or a small penalty that says "not stated".
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from career_watch.deadlines import DATE, MONTH, MONTHS, Deadline, date_of
from career_watch.model import Opening
from career_watch.text import has_word, host, url_key

KIND_NAMES = {
    "part_time": "part-time",
    "startup_role": "startup or VC role",
    "spring_week": "spring week or insight event",
    "graduate": "graduate role",
    "job": "job",
}
EVENTS = {"event", "hackathon", "competition", "spring_week"}
WORK = {"internship", "programme", "startup_role", "graduate", "job"}


@dataclass(frozen=True)
class Left:
    """Left out of the list, and why."""

    why: str


@dataclass
class Match:
    opening: Opening
    kind: str
    field: str
    place: str
    points: list[tuple[int, str]] = field(default_factory=list)
    bottom: bool = False
    ask: bool = False  # it may fit if the dates can move
    full_time: bool = False  # a job that would mean pausing a programme
    section: str = ""
    later: bool = False  # abroad, and the ad doesn't say it's for a summer that fits: to ask about
    watch: bool = False  # abroad, in a round before the summer you aim for
    asks: tuple[str, ...] = ()  # every reason, also those that cost nothing

    @property
    def score(self) -> int:
        return sum(p for p, _ in self.points)


def judge(o: Opening, cfg: dict, today: date) -> Match | Left:
    by_hand = _by_hand(o, cfg)
    if by_hand:
        o = _corrected(o, by_hand, today)
    o = fix_typo_deadline(o, today)
    if o.skip:
        return Left(o.skip)
    if word := _never(o.title, cfg):
        return Left(f'title says "{word}"')
    women = cfg["me"].get("hide_women_only") and _for_women(o)
    who = ELIGIBILITY.search(o.text)
    if women == "only":
        return Left("only for women")
    place = place_tier(o, cfg)
    kind, ordinary = find_kind(o, cfg), False
    if o.hours != "part_time" and _part_time_in_text(o.text):
        o = replace(o, hours="part_time")
    if kind is None:
        worth_a_look = not o.only_my_fields or _in_my_fields(o.title, find_field(o, cfg), cfg)
        if o.hours != "full_time" and worth_a_look and FOR_STUDENTS.search(o.text):
            return Left("maybe for students")
        kind, ordinary = _ordinary_job(o, cfg), True
    if kind is None:
        return Left("not a student opening")
    if word := _senior(o.title, kind, cfg):
        return Left(f'title says "{word}"')
    job = ordinary or kind == "startup_role"
    if job and (_experience(o.text) or 0) > cfg["full_time"]["max_years"]:
        return Left("job that wants more experience")
    if place == "outside" and not (
        kind == "internship" or (kind == "programme" and o.funded and cfg["show_outside_if_funded"])
    ):
        return Left("outside Europe")
    if o.deadline.day and o.deadline.day < today:
        return Left("deadline passed")
    still_open = o.deadline.day is not None or o.deadline.status == "not_open"
    if o.starts and o.starts < today and not still_open:
        return Left("already started")
    if [x.lower() for x in o.levels] == ["high school students"]:
        return Left("for high school students")
    term = find_term(o, today)
    if term and term.from_title and not still_open and term.start + timedelta(days=45) < today:
        return Left("already started")

    m = Match(o, kind, find_field(o, cfg), place)
    m.full_time = kind == "job" or (kind == "startup_role" and o.hours != "part_time")
    m.section = section_of(m, cfg)
    abroad = is_abroad(m.section, cfg)
    visa = _visa(o, cfg) if abroad else None
    if isinstance(visa, Left):
        return visa
    if kind == "job" and o.hours is None and kind not in cfg["sections"][m.section]["kinds"]:
        m.full_time = False  # a research assistant: often part-time, and the ad doesn't say
    p = cfg["points"]
    m.points.append((p["field"][m.field], m.field.replace("_", " and ").replace("ai", "AI")))
    m.points.append((p["place"][place], "place not stated" if not o.places else place))
    if place == "remote":
        online = kind in EVENTS
        m.points[-1] = (p["online_event"], "online") if online else (p["place"][place], "remote")
    m.points.append((p["kind"][kind], KIND_NAMES.get(kind, kind)))
    if bar := p["entry_bar"].get(o.entry_bar, 0):
        m.points.append((bar, f"entry bar: {o.entry_bar.lower()}"))
    _title(m, cfg)
    _languages(m, cfg)
    summer = None  # the one to judge your study year for; None is today's
    if abroad:
        summer = _when_abroad(m, term, cfg, today)
        _form(m, cfg)
        m.points += [(0, visa)] if visa else []
    else:
        _when(m, term, cfg, today)
    _hours(m, p)
    _junior(m, cfg)
    if kind == "startup_role" and m.full_time and (no := _not_for_full_time(o, cfg)):
        _bottom(m, p, f"full-time, {no}")
    _where_from(m, cfg)
    _eligible(m, cfg, today, summer)
    _audience(m, cfg)
    if UNPAID.search(f"{o.title}\n{o.text}"):
        m.points.append((p["unpaid"], "unpaid"))
    if any(not OPTIONAL.search(_line_of(found, o.text)) for found in LICENCE.finditer(o.text)):
        m.points.append((0, "asks for a driving licence"))
    if women:
        _bottom(m, p, "named for women, and the listing doesn't say whether others may apply")
    if who:
        m.points.append((0, f"eligibility: {who[1]}"))
    _title_only(m)
    _age(m, term, cfg, today)
    if by_hand:
        _add_by_hand(m, by_hand, p)
    if o.only_my_fields and kind == "part_time" and not _in_my_fields(o.title, m.field, cfg):
        return Left("part-time job outside your fields")
    m.asks = tuple(why for _, why in m.points)
    if abroad:  # in the same words as at home, or one role in two cities would be two rows
        at_home = judge(replace(o, places=["Stockholm"], remote=False), cfg, today)
        m.asks = at_home.asks if isinstance(at_home, Match) else m.asks
    m.points = [(n, why) for n, why in m.points if n or SHOWN_AT_ZERO.search(why)]
    return m


# Facts that cost and give nothing, but that you want to know.
SHOWN_AT_ZERO = re.compile(
    r"not stated|subject|of studies|just outside|\d (?:weeks|months)|preferred|licence|"
    r"read by hand|full-time job|of experience|only the title|^eligibility:|"
    r"^visa:|^period:|^form on|^20\d\d round:"
)
# A field of its own in Veleta's data: "Women", "Social mobility".
ELIGIBILITY = re.compile(r"^Eligibility: (.+)$", re.MULTILINE)


def _title_only(m: Match) -> None:
    """A list without descriptions: nothing in the ad itself has been read or judged."""
    if not m.opening.title_only:
        return
    why = "only the title was read"
    said = any("length not stated" in reason for _, reason in m.points)
    if m.kind == "internship" and not said and find_weeks(m.opening)[0] is None:
        why += ", length not stated"
    m.points.append((0, why))


def section_of(m: Match, cfg: dict) -> str:
    """Where it stands on the page. Research work is a project, not a job. Of an opening in several
    places the nearest decides whether it's abroad."""
    for name, s in cfg["sections"].items():
        if m.kind in s.get("abroad", []) and m.place in ABROAD:
            return name
        if m.kind in ("part_time", "job") and has_word(m.opening.title, s.get("titles", [])):
            return name
    return next(name for name, s in cfg["sections"].items() if m.kind in s["kinds"])


ABROAD = ("switzerland", "europe", "outside")


def is_abroad(section: str, cfg: dict) -> bool:
    return "abroad" in cfg["sections"][section]


def _in_my_fields(title: str, field: str, cfg: dict) -> bool:
    """Marked with `mine`, not read from the points: a weight must never hide a listing."""
    good = [row["any"] for row in cfg["title_points"] if row.get("mine")]
    return field != "other" or any(has_word(title, words) for words in good)


def _line_of(m: re.Match, text: str) -> str:
    """The sentence or line around a match."""
    before = re.split(r"[.\n]", text[: m.start()])[-1]
    return before + m[0] + re.split(r"[.\n]", text[m.end() :], maxsplit=1)[0]


LICENCE = re.compile(
    r"\b(?:b-?)?(?:körkort|driving\s+licen[cs]e|driver['’]?s\s+licen[cs]e)\b", re.I
)
UNPAID = re.compile(
    r"\b(?:internship|position|role|programme|program|placement|this)\b[^.\n]{0,40}\bunpaid\b|"
    r"\bunpaid\s+(?:\w+\s+){0,2}(?:internship|position|role|programme|program|placement)|\boavlönad",
    re.IGNORECASE,
)


def _never(title: str, cfg: dict) -> str | None:
    words = cfg["never"]
    if re.search(r"\b(?:bsc|msc|bachelor|master|undergrad)", title, re.IGNORECASE):
        words = [w for w in words if w not in ("phd", "ph.d", "mba")]  # "BSc, MSc or PhD"
    if OR_AN_INTERNSHIP.search(title):
        words = [w for w in words if not re.match(r"lia|exjobb|examensarb|(?:master.*)?thesis", w)]
    return has_word(title, words)


# "Praktikant/LIA", "Internship or Master's Thesis"
_WORK = r"(?:internship|intern|praktik\w*)"
_SCHOOL_WORK = r"(?:lia|(?:master\S*\s+)?thesis|exjobb\w*|examensarbet\w*)"
_OR = r"\s*(?:/|,|&|\b(?:or|and|eller|och)\b)\s*"
OR_AN_INTERNSHIP = re.compile(
    rf"\b(?:{_WORK}{_OR}{_SCHOOL_WORK}|{_SCHOOL_WORK}{_OR}{_WORK})\b", re.IGNORECASE
)


def _senior(title: str, kind: str, cfg: dict) -> str | None:
    """Only for jobs: "Senior Venture Analyst" is no student role, "Working Student, Lead
    Generation" is. Graduate roles go to the bottom anyway."""
    if kind not in ("startup_role", "part_time", "job") or has_word(
        title, ["student*", "werkstudent*"]
    ):
        return None
    # "Founder Associate to the Head of Growth" is no head
    own = re.sub(
        r"chief of staff|lead generation|\bc[a-z]o(?:['’]s)?\s+office|"
        r"\b(?:to|of|for)\s+(?:the|our)\b.*",
        "",
        title,
        flags=re.I,
    )
    if re.match(r"partner\s*(?:,|$)", own, re.IGNORECASE):  # not "Partner Marketing"
        return "partner"
    return has_word(own, cfg["senior"])


# A title we don't know, but whose text is written to students: shown in the run's report.
FOR_STUDENTS = re.compile(
    r"\b(?:first|second|penultimate|final|1st|2nd)(?:[\s-](?:or|and|two|to)[\s-]\w+)?[\s-]*"
    r"(?:years?)\s+(?:of\s+(?:university|college|your\s+(?:degree|studies))|(?:\w+\s+)?students?|"
    r"undergrad\w*)|"
    r"\bfirst\s+two\s+years\s+of\s+(?:university|college)|"
    r"\b(?:open\s+to|for|current)\s+(?:\w+\s+)?(?:university|college|undergraduate)\s+students\b|"
    r"\bcurrently\s+enrolled\b|"
    r"\bvid\s+sidan\s+av\s+(?:dina\s+|sina\s+)?(?:\w+)?studier\w*|"
    r"\b(?:pågående|påbörjade?)\s+(?:\w+\s+)?(?:\w*studier|\w*utbildning)\b|"
    r"\b(?:du\s+som\s+(?:är\s+)?|för\s+dig\s+som\s+(?:är\s+)?)student\b|"
    r"\bstuderar\s+(?:du\s+)?(?:på|vid)\s+(?:universitet|högskola)\w*",
    re.IGNORECASE,
)

# "Har möjlighet att jobba 2-3 dagar i veckan", "it will run 50% alongside your studies"
A_WEEK = r"(?:i\s+veckan|per\s+vecka|/\s*vecka|(?:a|per|each|every)\s+week|/\s*week|weekly)"
PER_WEEK = re.compile(
    rf"(?:\b(?P<low>\d{{1,2}})\s*(?:-|–|to|till)\s*)?\b(?P<n>\d{{1,2}})\s*"
    rf"(?P<unit>days?|dagar|dag|hours?|hrs?|h|timmar|tim)\b\.?\s*{A_WEEK}",
    re.IGNORECASE,
)
PART_TIME = re.compile(
    r"\bpart[\s-]time\s+(?:availab\w+|internship|role|position|basis|programme|program)|"
    r"\b[1-7]\d\s?%\s+(?:alongside|beside|next\s+to|vid\s+sidan)|\b(?:internship|role|position)\s+"
    r"is\s+part[\s-]time",
    re.IGNORECASE,
)
WHERE_NOT_HOW_MUCH = re.compile(
    r"office|on[\s-]?site|home|remote|hybrid|kontor|hemifrån|hemma|distans|plats|on[\s-]?call|"
    r"\bjour|beredskap|\b(?:for|till|för)\s+(?:\w+\s+)?(?:learning|training|study|studies|wellness|"
    r"exercise|volunteering|kompetensutveckling|friskvård|träning)",
    re.IGNORECASE,
)


def _part_time_in_text(text: str) -> bool:
    """The text itself says part-time. "3 days a week in the office" doesn't."""
    amounts = []
    for m in PER_WEEK.finditer(text):
        around = re.split(r"[.\n]", text[max(0, m.start() - 80) : m.start()])[-1]
        around += re.split(r"[.\n]", text[m.end() : m.end() + 60])[0]
        if WHERE_NOT_HOW_MUCH.search(around):
            continue
        days = m["unit"].lower().startswith("da")
        amounts.append(int(m["n"]) <= (4 if days else 32))
    return all(amounts) if amounts else bool(PART_TIME.search(text))


WOMEN = r"(?:wom[aex]n|females?|girls?|kvinnor|kvinnliga|tjejer)"
WOMEN_ONLY = re.compile(
    rf"\bfemale[\s-]+identifying|\bidentif\w+\s+as\s+(?:an?\s+)?{WOMEN}|\b{WOMEN}[\s-](?:students?\s+)?only\b|"
    rf"\b(?:only|exclusively)\s+(?:for|open\s+to)\s+(?:\w+\s+)?{WOMEN}\b|"
    rf"\bopen\s+to\s+(?:all\s+)?(?:\w+\s+)?{WOMEN}\b(?!\s+and\s+men)",
    re.IGNORECASE,
)
ALL_GENDERS = re.compile(
    r"\ball\s+genders\b|\b(?:regardless|irrespective)\s+of\s+(?:your\s+)?gender|"
    r"\b(?:everyone|men)\s+(?:is|are)\s+(?:also\s+)?welcome|\ballies\b|"
    r"\bopen\s+to\s+(?:everyone|everybody|anyone|all\s+(?:students|applicants|genders))\b",
    re.IGNORECASE,
)


def _for_women(o: Opening) -> str | None:
    """ "only" if the listing says so, "named" if just its title does."""
    if (who := ELIGIBILITY.search(o.text)) and re.fullmatch(WOMEN, who[1], re.IGNORECASE):
        return "only"
    title = re.sub(
        rf"\b{WOMEN}['’]?s?\s+(?:health|sports?|football|fashion)", "", o.title, flags=re.I
    )
    if not re.search(rf"\b{WOMEN}\b", title, re.IGNORECASE) or ALL_GENDERS.search(o.text):
        return None  # a text that mentions women is mostly an employer's welcome to apply
    return "only" if WOMEN_ONLY.search(f"{o.title}\n{o.text}") else "named"


# -- facts read by hand ------------------------------------------------------------------------


def _by_hand(o: Opening, cfg: dict) -> dict | None:
    """What a person read on the organiser's own page and wrote down in config.yaml."""
    links = {url_key(u) or host(u) for u in (o.url, *o.more_urls, *(u for _, u in o.links))} - {""}
    rows = cfg.get("by_hand") or []
    return next((h for h in rows if (url_key(h["url"]) or host(h["url"])) in links), None)


def unused_by_hand(openings: list[Opening], cfg: dict) -> list[str]:
    """Rows whose listing is gone, or whose address was written wrong."""
    seen = {url_key(u) or host(u) for o in openings for u in (o.url, *o.more_urls)}
    rows = [h["url"] for h in cfg.get("by_hand") or []]
    return [url for url in rows if (url_key(url) or host(url)) not in seen]


def _corrected(o: Opening, h: dict, today: date) -> Opening:
    new = {k: h[k] for k in ("org", "kind", "hours") if k in h}
    if due := h.get("deadline"):
        note = f"read by hand on {h['read']} at {h['url']}"
        day, quote = due.get("day"), due.get("quote")
        if days := due.get("days"):  # several rounds: the next one, or the last when all are over
            day = next((d for d in sorted(days) if d >= today), max(days))
            quote = f"{due['field']}: {day}"
            note += f"; one of {len(days)} deadlines, the last is {max(days)}"
        note += f"; {due['note']}" if "note" in due else ""
        new["deadline"] = Deadline("date", day, due.get("time"), quote, note)
    if says := h.get("says"):  # the organiser's words, judged like the rest of an ad
        new |= {"text": f"{o.text}\n{says}".strip(), "title_only": False}
    return replace(o, **new)


def demands(m: Match | Left | None) -> frozenset[str]:
    """What a listing asks and offers, apart from where it is and how old. Two ads for one role
    are one row only if these are the same."""
    if not isinstance(m, Match):
        return frozenset([m.why] if m else [])
    where = {"stockholm", "sweden", *ABROAD, "remote", "online", "unknown"}
    return frozenset(
        w
        for w in m.asks
        if w not in where and not re.match(r"posted|place not stated|part-time(?:,| in S)", w)
    )


def _add_by_hand(m: Match, h: dict, p: dict) -> None:
    if closed := h.get("closed"):
        _bottom(m, p, f"{closed} (read by hand on {h['read']})")
    if "says" in h:
        m.points.append((0, f'the page says "{h["says"]}" (read by hand on {h["read"]})'))
    if "points" in h:
        m.points.append((h["points"], f"{h['why']} (read by hand on {h['read']})"))


# -- what and where ----------------------------------------------------------------------------


# "AI Platform Engineer to Swedbank's Group AI Accelerator": the rest is the name of a team.
JOB_AT = re.compile(
    r"\b(?:engineer|developer|architect|manager|specialist|ingenjör|utvecklare|arkitekt)\b"
    r".*?(?P<team>\s(?:(?:to|till)\s+[^\s:]+['’]s|at|hos)\s.*)",
    re.IGNORECASE,
)


def find_kind(o: Opening, cfg: dict) -> str | None:
    if o.kind:
        return o.kind
    job = JOB_AT.search(o.title)
    title = o.title[: job.start("team")] if job else o.title
    for kind, words in cfg["kinds"].items():
        if kind == "part_time" and o.hours == "full_time" and not _part_time_in_text(o.text):
            # "Working student" is clear whatever the feed's field says; "student" alone isn't.
            words = [w for w in words if w != "student"]
        if has_word(title if kind == "programme" else o.title, words):
            return kind
    # "Kundvärd, deltid" whose text looks for a student, in Stockholm or remote
    if (
        o.hours == "part_time"
        and reach(o, cfg) & {"stockholm", "remote"}
        and has_word(o.text, ["student*", "studerande", "studies"])
    ):
        return "part_time"
    return None


def _ordinary_job(o: Opening, cfg: dict) -> str | None:
    """A job that isn't written for students, in a field and a place worth it."""
    if o.only_my_fields or _not_for_full_time(o, cfg):
        return None
    return "part_time" if o.hours == "part_time" else "job"


def _not_for_full_time(o: Opening, cfg: dict) -> str | None:
    """Why a full-time job isn't worth pausing a programme for (PRD-v2 §4)."""
    wanted = cfg["full_time"]
    if not reach(o, cfg) & {*wanted["places"]}:
        return f"and not in {' or '.join(p.capitalize() for p in wanted['places'])}"
    return None if find_field(o, cfg) in wanted["fields"] else "and outside your fields"


def find_field(o: Opening, cfg: dict) -> str:
    if o.board or o.field == "other":
        for name, words in cfg["fields"].items():
            if has_word(o.title, words):
                return name
    return o.field


# Two-letter US states and Canadian provinces, except those that are also European countries.
STATE = re.compile(
    r",\s*(?:AK|AZ|AR|CA|CO|CT|FL|GA|HI|IA|ID|IL|KS|KY|LA|MA|MD|MI|MN|MO|MS|NC|ND|NE|NH|NJ|NM|NV|NY|"
    r"OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VA|VT|WA|WI|WV|WY|DC|ON|QC|BC|AB)\b"
)


def place_tier(o: Opening, cfg: dict) -> str:
    """The best tier among the places named. Which one that is doesn't depend on the points."""
    tiers = {_tier(place, cfg) for place in o.places}
    if _says_remote(o, tiers):
        tiers.add("remote")
    return _best(tiers, cfg) if tiers else "unknown"


def reach(o: Opening, cfg: dict) -> set[str]:
    """Every tier where the work can be done. On a board, "remote" beside "Remote (USA)" and San
    Francisco means remote within the US."""
    tiers = {_tier(place, cfg) for place in o.places}
    return tiers | ({"remote"} if _says_remote(o, tiers) and tiers != {"outside"} else set())


def _says_remote(o: Opening, tiers: set[str]) -> bool:
    if o.remote and o.kind in ("event", "hackathon"):  # "Washington & online" can be joined online
        return True
    return bool(o.remote or has_word(o.title, ["remote"])) and (o.board or not tiers)


def _best(tiers: Iterable[str], cfg: dict) -> str:
    """The first in config.yaml's list, which goes from near to far."""
    order = [*cfg["points"]["place"]]
    return min(tiers, key=lambda t: (t == "outside", order.index(t)))


def _tier(place: str, cfg: dict) -> str:
    """The tier of one place string, which may name several: 'Stockholm or New York'."""
    names = cfg["places"]
    parts = re.split(r"\s+(?:or|and|eller|och|/)\s+", place)
    if len(parts) == 1 and not has_word(place, names["outside"]) and not STATE.search(place):
        parts = place.split(",") if has_word(place, names["outside_cities"]) else [place]
    tiers = [_one_tier(part, names) for part in parts]
    if "outside" in tiers:  # "Seattle, San Francisco, Remote" is remote within the US
        tiers = [t for t in tiers if t != "remote"]
    known = [t for t in tiers if t != "unknown"] or tiers
    return _best(known, cfg)


WIDE = ["europe", "european union", "eu", "emea", "nordics", "sweden", "sverige"]
REMOTE = ["remote", "distans", "online", "global", "virtual", "virtuell*", "digital", "digitalt"]


def _one_tier(place: str, names: dict) -> str:
    if has_word(place, names["outside"]) or has_word(place, names["outside_cities"]):
        return "outside"
    if has_word(place, REMOTE) and has_word(place, WIDE):
        return "remote"  # "Remote, Sweden", but "Remote, Germany" is Germany
    for tier in ("stockholm", "sweden", "switzerland"):
        if has_word(place, names[tier]) and not (tier == "switzerland" and STATE.search(place)):
            return tier
    if STATE.search(place):
        return "outside"
    if has_word(place, names["europe"]):
        return "europe"
    return "remote" if has_word(place, REMOTE) else "unknown"


# -- the right to work abroad --------------------------------------------------------------------

NO_RIGHT = "abroad without the right to work"
_GAP = r"(?:[\w/-]+\s+){0,10}?"
REFUSES = re.compile(
    r"\b(?:no|without)\s+(?:[\w/-]+\s+){0,4}?sponsor\w*|"
    r"(?:\bcannot|\bcan\s*not|n['’]t|\bnot|\bunable\s+to|\bnever)\s+" + _GAP + r"sponsor\w*|"
    r"\bsponsorship\b[^,]{0,25}?(?:\bnot\b|n['’]t\b|\bunavailable\b)|"
    r"\bsponsorship\s*:\s*no\b|"
    r"\bif\b.*\bsponsor\w*.*\b(?:unable|cannot|can['’]t|not\s+(?:able|be|proceed|consider))\b",
    re.IGNORECASE,
)
# "We can't guarantee", "for every role", "without sponsorship for an export licence"
NO_REFUSAL = re.compile(
    r"\bguarantee|\blimited\s+to\b|\bexport\s+licen[cs]e|\bevery\b|\bwhether\b|"
    r"\byou\s+(?:do\s+not|don['’]t)\s+need\b|\bif\b(?!.*(?:\bunable|\bcannot|\bcan['’]t|\bnot\s+))",
    re.IGNORECASE,
)
OFFERS = re.compile(
    r"\b(?:visa|immigration|work\s+permit)\b.{0,40}?\bsponsor\w*|\bsponsor\w*\b.{0,30}?\bvisas?\b|"
    r"\bsponsorship\b.{0,20}?\bavailable\b",
    re.IGNORECASE,
)
NO_OFFER = re.compile(
    r"\b(?:no|not|cannot|unable|without|need|require\w*|full[\s-]time|guarantee\w*)\b|n['’]t\b",
    re.I,
)
_RIGHT = (
    r"(?:\b(?:right|authori[sz]ation|authori[sz]ed|permission|eligible|eligibility|permitted|legally\s+able)\s+"
    r"(?:\w+\s+)?to\s+(?:live\s+and\s+)?work\b|\bwork(?:ing)?\s+(?:rights|authori[sz]ation|permit)\b)"
)
_OWN = r"(?:(?:the|a|an|valid|existing|current|currently|legal|legally|full|unrestricted)\s+)*"
HAS_TO_HAVE = re.compile(
    rf"\b(?:must|required?|requires|have\s+to|needs?\s+to|already)\b.*?{_RIGHT}|"
    rf"{_RIGHT}.*?\b(?:required|mandatory)\b|"
    rf"\b(?:have|has|hold|need|with)\s+{_OWN}{_RIGHT}|"
    rf"^\W*{_OWN}{_RIGHT}\s+(?:in|within)\b",
    re.IGNORECASE,
)
# "proof of your right to work", "we arrange the work permit", "we're interested in those who have"
PROOF = re.compile(
    rf"\b(?:proof|evidence|verif\w*|check\w*|confirm\w*|show|arrange|help|assist|support)\b.{{0,40}}?"
    rf"{_RIGHT}|\b(?:if|whether|interested|encourage\w*)\b",
    re.IGNORECASE,
)
CLEARANCE = re.compile(
    r"\b(?:security|sc|dv|secret)\s+clearance|\b(?:obtain|hold)\w*\s+(?:\w+\s+){0,4}?clearance",
    re.I,
)
NO_CLEARANCE = re.compile(r"\b(?:no|may|might|some)\b.*\bclearance", re.IGNORECASE)
CITIZENS = re.compile(
    r"\b(?:must|only|requires?|needs?\s+to)\b.{0,60}?"
    r"\b(?:citizen\w*|nationals|permanent\s+residents?|us\s+persons?)\b|"
    r"\b(?:citizens?|citizenship|nationals)\b.{0,25}?\b(?:only|required|mandatory)\b",
    re.IGNORECASE,
)
EVERYONE = re.compile(
    r"\b(?:regardless|discriminat\w*|without\s+regard|status|basis|preference)\b", re.IGNORECASE
)


def _visa(o: Opening, cfg: dict) -> Left | str | None:
    """What an ad abroad says about the right to work: Left if it wants one you lack, else the
    words for the row. One place where you may work is enough. Nothing is hidden or said without
    `work_rights` in my.yaml."""
    rights = cfg["me"].get("work_rights")
    if rights is None or any(_may_work(place, rights, cfg) for place in o.places):
        return None
    # "U.S." would end the sentence
    text = re.sub(r"\bU\.\s?S\.(?:A\.)?", "US", f"{o.title}\n{o.text}")
    offers, refuses, wants = False, False, None
    for m in re.finditer(r"[^.!?;\n]+", text):
        said = m[0]
        if REFUSES.search(said) and not NO_REFUSAL.search(said):
            refuses = True
        offers = offers or bool(OFFERS.search(said) and not NO_OFFER.search(said))
        if OPTIONAL.search(said) or NOT_NEEDED.search(said) or _under_wishes(text, m.start()):
            continue
        if CLEARANCE.search(said) and not NO_CLEARANCE.search(said):
            return Left(f"{NO_RIGHT}: security clearance")
        if CITIZENS.search(said) and not EVERYONE.search(said):
            return Left(f"{NO_RIGHT}: citizenship")
        if HAS_TO_HAVE.search(said) and not PROOF.search(said):
            wants = Left(f"{NO_RIGHT}: you must have it already")
    if offers:
        return "visa: sponsorship offered"  # also "we do, but can't for every role"
    if refuses:
        return Left(f"{NO_RIGHT}: no sponsorship")
    return wants or "visa: ask"


def _may_work(place: str, rights: list[str], cfg: dict) -> bool:
    """One place string may name several: "London & Paris", "New York, London, Berlin"."""
    for one in re.split(r"\s+(?:or|and|eller|och)\s+|\s*[/|;&]\s*", place):
        last = one.split(",")[-1]
        if has_word(last, cfg["places"]["outside"]) or STATE.search(one):  # "Cambridge, USA"
            if has_word(one, rights):
                return True
        elif any(_area(part, cfg) in rights for part in one.split(",")):
            return True
    return False


def _area(part: str, cfg: dict) -> str:
    """Whose right to work counts there: all of Europe is the EU's, but for `work_areas`."""
    tier = _one_tier(part, cfg["places"])
    if tier == "switzerland":
        return "Switzerland"
    if tier not in ("stockholm", "sweden", "europe"):
        return ""
    areas = cfg["work_areas"].items()
    return next((area for area, words in areas if has_word(part, words)), "EU")


def _form(m: Match, cfg: dict) -> None:
    """How much work it is to apply, by the site that the form is on."""
    sites = [site for u in (m.opening.url, *m.opening.more_urls) if (site := host(u))]
    for site in sites:
        for known in cfg["easy_forms"]:
            if site == known or site.endswith(f".{known}"):
                why = f"form on {known}, can be filled in for you"
                return m.points.append((cfg["points"]["easy_form"], why))
    if sites:
        m.points.append((0, f"form on {sites[0]}, by hand"))
    return None


# -- the title ---------------------------------------------------------------------------------

LANGUAGES = (
    "swedish english german spanish french finnish danish norwegian italian dutch portuguese "
    "polish czech slovak hungarian romanian bulgarian greek serbian croatian slovenian turkish "
    "ukrainian russian arabic hebrew hindi mandarin chinese cantonese japanese korean "
    "estonian latvian lithuanian icelandic georgian albanian"
).split()
SPEAKER = re.compile(rf"\b({'|'.join(LANGUAGES)})[\s-]+(?:speak\w*|fluen\w*|native)", re.IGNORECASE)


def _title(m: Match, cfg: dict) -> None:
    title = m.opening.title
    for row in cfg["title_points"]:
        if has_word(title, row["any"]):
            m.points.append((row["points"], row["why"]))


# The same languages as job ads in German, French and Swedish write them.
OWN_NAMES = {
    "german": r"deutsch\w*|tyska|allemand\w*",
    "french": r"français\w*|franska|französisch\w*",
    "spanish": r"español\w*|spanska|spanisch\w*",
    "finnish": r"suomi|suomen|finska",
    "danish": r"dansk\w*",
    "norwegian": r"norsk\w*",
    "italian": r"italiano?|italienska|italienisch\w*",
    "dutch": r"nederlands\w*",
    "polish": r"polski\w*",
}
_NAMED = {x: rf"(?-i:{x.title()})" for x in LANGUAGES if x not in ("english", "swedish")}
_NAMED = {x: rf"(?:{p}|{OWN_NAMES[x]})" if x in OWN_NAMES else p for x, p in _NAMED.items()}
_LEVEL = (
    r"(?:fluen\w+|native|proficien\w+|command|knowledge|skills?|excellent\w*|ausgezeichnet\w*|"
    r"very\s+good|strong|fließend\w*|sehr\s+gute?|verhandlungssicher\w*|ma[iî]trise|flytande|"
    r"speak(?:s|ing)?|c1|c2|biegl\w+|płynn\w+)"
)
_SKILL = (
    r"(?:native|fluen\w+|sprachkenntnis\w*|kenntnis\w*|skills?|muttersprach\w*|\(?c[12]\b|speaker)"
)
# "The German market" isn't a language.
_NOUN = (
    r"(?!\s+(?:office|market|team|customer|client|compan|branch|tax|law|gaap|regulat|econom|"
    r"startup|ecosystem|business|entit|site|user|operation|subsidiar))"
)
DEMANDS = {
    x: re.compile(
        rf"\b{_LEVEL}\b(?:[^,;.()\n]|,(?=\s*(?:and|und)\b)){{0,60}}?\b{p}(?:kenntnis\w*)?\b{_NOUN}|"
        rf"\b{p}(?:kenntnis\w*|\s+(?:(?:and|und|&)\s+\w+\s+)?(?:language\s+)?{_SKILL})",
        re.IGNORECASE,
    )
    for x, p in _NAMED.items()
}
OPTIONAL = re.compile(
    r"\b(?:plus|advantage\w*|benefi\w+|merit\w*|nice|bonus|prefer\w*|asset|ideal\w*|desirable|"
    r"vorteil\w*|helpful|welcome|optional|appreciated)\b",
    re.IGNORECASE,
)


# "Finnish is not required", "no need to speak French", "you don't need to be fluent in German"
NOT_NEEDED = re.compile(
    r"\bno\s+need\b|\bnot\s+(?:\w+\s+)?(?:required|needed|necessary|mandatory|a\s+(?:requirement|must))|"
    r"(?:n['’]t|\bnot)\s+(?:have|need)\s+to\b|\binte\s+(?:ett\s+)?krav\b|\bnicht\s+(?:erforderlich|nötig)",
    re.IGNORECASE,
)


def _languages(m: Match, cfg: dict) -> None:
    """The languages asked for, in the title or as a demand in the text."""
    o, me, p = m.opening, cfg["me"], cfg["points"]
    asked = [x.lower() for x in SPEAKER.findall(o.title)]
    asked += [name for name, words in cfg["language_words"].items() if has_word(o.title, words)]
    asked = [x for x in asked if x not in me["languages"]]
    in_text = _demanded(o.text)
    choices = [[x] for x in asked] + in_text
    hard = [c for c in choices if not {*c} & {*me["languages_some"]}]
    if hard:
        m.points.append((p["other_language"], f"asks for {' or '.join(hard[0]).title()}"))
    elif in_text:
        named = " or ".join(x.title() for x in in_text[0])
        m.points.append((p["fluent_language"], f"asks for {named}, a requirement"))
    elif asked:
        m.points.append((p["some_language"], f"asks for {asked[0].title()}"))


def _demanded(text: str) -> list[list[str]]:
    """Each demand as its choices: "German or Dutch" is one demand, "German and Dutch" two."""
    named = {x: p for x, p in DEMANDS.items() if re.search(_NAMED[x], text, re.IGNORECASE)}
    found = []
    if not named:
        return found
    for clause in re.split(r"[;.()\n]|,(?!\s*(?:and|und)\b)", re.sub(r"\((C[12])", r"\1", text)):
        if OPTIONAL.search(clause) or NOT_NEEDED.search(clause):
            continue
        names = []
        for name, pattern in named.items():
            if hit := pattern.search(clause):
                near = clause[hit.start() : hit.end() + 15]
                if not re.search(r"\bor\s+(?:in\s+)?(?:English|Swedish)|English\s+or\b", near):
                    names.append(name)
        at = [re.search(_NAMED[name], clause, re.IGNORECASE) for name in names]
        between = clause[min(x.start() for x in at) : max(x.end() for x in at)] if at else ""
        demands = [names] if re.search(r"\bor\b", between) else [[name] for name in names]
        found += [d for d in demands if d and d not in found]
    return found


_PLACE = r"(?:the[ ]+)?[A-Z][\w.]+(?:[ ]+[A-Z][\w.]+)?"
_PLACES = rf"{_PLACE}(?:[ ]*(?:,[ ]*(?:or|and)?|/|\bor\b|\band\b)[ ]*{_PLACE})*"
# "All work must be performed from Serbia only"
TIED = re.compile(
    r"(?P<not>(?:n['’]t|\bnot)\s+)?"
    r"\b(?:must|only|need\s+to|needs\s+to|required\s+to|has\s+to|have\s+to)\b[^.;\n]{0,40}?"
    r"\b(?:based|located|reside|residing|resident|living|live|work|working|performed)\s+"
    rf"(?:from|in|within)\s+(?P<places>{_PLACES})"
)


def _where_from(m: Match, cfg: dict) -> None:
    says_remote = re.search(r"\bfully\s+remote\b", m.opening.text, re.IGNORECASE)
    if m.place != "remote" and not says_remote:
        return
    for hit in TIED.finditer(m.opening.text):
        if not hit["not"] and (place := _elsewhere(hit["places"], cfg)):
            m.points.append((cfg["points"]["tied_to_place"], f"remote, but only from {place}"))
            return


def _elsewhere(places: str, cfg: dict) -> str | None:
    """The places as written, if we know them and Sweden isn't among them."""
    names, places = cfg["places"], places.strip(".")
    if has_word(places, WIDE) or has_word(places, names["stockholm"] + names["sweden"]):
        return None
    known = any(has_word(places, names[t]) for t in (*ABROAD, "outside_cities"))
    return places if known else None


# -- when --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Term:
    season: str
    year: int
    from_title: bool

    @property
    def start(self) -> date:
        # "Winter 2026" may mean January or December 2026: here the later, so none is lost
        starts = {"spring": (1, 1), "summer": (6, 1), "autumn": (8, 15), "winter": (12, 1)}
        month, d = starts[self.season]
        return date(self.year, month, d)

    @property
    def name(self) -> str:
        return f"{self.season} {self.year}"


SEASONS = {"spring": "spring", "vår": "spring", "h1": "spring", "vt": "spring", "winter": "winter"}
SEASONS |= {"summer": "summer", "sommar": "summer"}
SEASONS |= {"autumn": "autumn", "fall": "autumn", "höst": "autumn", "h2": "autumn", "ht": "autumn"}
_S = r"(?:(?P<{0}>spring|summer|autumn|fall|winter|vår|sommar|höst)\w*|(?P<{0}{0}>h1|h2|vt|ht)\b)"
_ANY_SEASON = re.compile(rf"\b{_S.format('a')}", re.IGNORECASE)
SEASON = re.compile(
    rf"\b{_S.format('a')}(?:\W+(?!20\d\d)\w+){{0,2}}?\W{{1,3}}(?P<y>20\d\d)\b"
    rf"|\b(?P<z>20\d\d)\W{{1,3}}(?:\w+\W+)?{_S.format('b')}",
    re.IGNORECASE,
)


def find_term(o: Opening, today: date) -> Term | None:
    """The half-year or summer the listing names. From the text only if it names just one."""
    about_work = NOT_ABOUT_WORK.sub("", o.text)
    title, text = _seasons(o.title), _seasons(about_work)
    if len(title) == 1:
        return Term(*title.pop(), True)
    if title:
        return None  # "H1 & H2 2027"
    for named in (_starts(about_work), text):  # when it starts, before any other season it names
        named = {(s, y) for s, y in named if Term(s, y, False).start + timedelta(days=90) > today}
        if len(named) == 1:
            return Term(*named.pop(), False)
        if named and named is not text:
            return None  # "starting in January or August 2027"
        text = named
    # "Product Intern (2027)" with "12 week summer internship" in the text is summer 2027.
    years = {int(y) for y in re.findall(r"\b20\d\d\b", o.title)}
    named = {SEASONS[_word(m)] for m in _ANY_SEASON.finditer(about_work)}
    if not text and len(years) == 1 and named == {"summer"}:
        return Term("summer", years.pop(), False)
    return None


# "You will graduate between fall 2027 and summer 2028", "a degree obtained by summer 2027", "the
# next recruitment season begins in summer 2027": seasons, but not when the work is.
NOT_ABOUT_WORK = re.compile(
    r"\bgraduat(?:ing|ion|ed|e)\b(?!\s+(?:program\w*|students?|intern\w*|scheme|role))[^.;\n]*|"
    r"\bdegree\b[^.;,\n]*|\b(?:recruit\w*|hiring|application)\s+(?:season|period|round|process|window)"
    r"[^.;\n]*",
    re.IGNORECASE,
)

# "starting January 2027", "beginning in February, March or April 2027", "during spring 2027"
STARTS = re.compile(
    r"\b(?:start(?:s|ing)?(?:\s+date)?|begin(?:s|ning)?|commenc(?:es|ing)|runs?\s+from|join|during|"
    r"available|availability|startar|börjar|startdatum)\b(?P<gap>[^.;\n]{0,60}?)\b(?:"
    rf"(?P<first>{MONTH})(?P<more>(?:[\s,/]*(?:or|and|to|through|until|-|–)?[\s,/]*"
    rf"(?:(?:early|mid|late)[\s-]+)?{MONTH})*),?\s+(?P<y>20\d\d)"
    r"|(?P<season>spring|summer|autumn|fall|winter)\s+(?:of\s+)?(?P<z>20\d\d))\b",
    re.IGNORECASE,
)
NOT_THE_WORK = re.compile(r"appl|review|interview|graduat|recruit|decision|degree", re.IGNORECASE)


def _starts(text: str) -> set[tuple[str, int]]:
    """The half-years in which the listing says the work starts."""
    found = set()
    for m in STARTS.finditer(text):
        if NOT_THE_WORK.search(m["gap"]):
            continue
        if m["season"]:
            found.add((SEASONS[m["season"].lower()], int(m["z"])))
            continue
        months = [m["first"]]
        if not re.search(r"\b(?:to|through|until)\b|[-–]", m["more"]):
            months += re.findall(MONTH, m["more"], re.IGNORECASE)
        numbers = {MONTHS[x.rstrip(".").lower()] for x in months}
        seasons = {"spring" if n < 6 else "summer" if n < 8 else "autumn" for n in numbers}
        if min(numbers) < 6 and "autumn" not in seasons:
            seasons = {"spring"}  # "February, March, April, May or June"
        found |= {(s, int(m["y"])) for s in seasons}
    return found


def _terms_named(o: Opening, today: date) -> list[str]:
    """Every coming half-year or summer that the listing names, in order."""
    named = _seasons(f"{o.title}\n{NOT_ABOUT_WORK.sub('', o.text)}")
    terms = [Term(s, y, False) for s, y in named]
    coming = [t for t in terms if t.start + timedelta(days=90) > today]
    return [t.name for t in sorted(coming, key=lambda t: t.start)]


def _word(m: re.Match, *groups: str) -> str:
    return next(m[g] for g in groups or ("a", "aa") if m[g]).lower()


def _seasons(text: str) -> set[tuple[str, int]]:
    found = set()
    for m in SEASON.finditer(text):
        year = int(m["y"] or m["z"])
        found |= {(SEASONS[_word(s)], year) for s in _ANY_SEASON.finditer(m.group(0))}
    return found


SPAN_OF_DATES = re.compile(
    r"\b(?:intern\w*|programme|program|placement|fellowship|praktik\w*|start\w*|dates?|runs?|"
    r"from|between)\b[^.!?\n]{0,40}?"
    + DATE.replace("(?P<", "(?P<a_")
    + r"\s*(?:-|–|to|until|till|and|through)\s*"
    + DATE.replace("(?P<", "(?P<b_"),
    re.IGNORECASE,
)


def dates_in_text(text: str) -> tuple[date, date] | None:
    """The work's own dates, if the text gives exactly one full pair: a week to a year apart."""
    found = set()
    for m in SPAN_OF_DATES.finditer(text):
        a, b = (
            date_of({k[2:]: v for k, v in m.groupdict().items() if k[:2] == x})
            for x in ("a_", "b_")
        )
        if b and not a and (words := m["a_noyear"]):  # "from June 7 to August 27, 2027"
            year = next((y for y in (b.year, b.year - 1) if _dated(words, y) < b), b.year)
            a = _dated(words, year)
        if a and b and 7 <= (b - a).days <= 366 and not _about_applying(text, m):
            found.add((a, b))
    return found.pop() if len(found) == 1 else None


def _dated(words: str, year: int) -> date:
    return date_of(re.fullmatch(DATE, f"{words.rstrip('.')} {year}", re.IGNORECASE)) or date.max


START_DAY = re.compile(
    r"\b(?:start(?:s|ing|ar)?|begin(?:s|ning)?|börjar)\b(?:\s*date\b)?(?:\s+(?:on|from|is|den))?\s*:?\s*"
    + DATE,
    re.IGNORECASE,
)


def start_in_text(text: str) -> date | None:
    """ "A 12-week internship starting on 7 June 2027", if the text names one such day."""
    hits = [m for m in START_DAY.finditer(text) if not _about_applying(text, m)]
    found = {day for m in hits if (day := date_of(m.groupdict()))}
    return found.pop() if len(found) == 1 else None


def _about_applying(text: str, m: re.Match) -> bool:
    before = text[max(0, m.start() - 60) : m.end()].rpartition("\n")[2]
    return bool(re.search(r"appl(?:y|ic)|ansök|open\w*\s+from|deadline", before, re.IGNORECASE))


def _dated_by_text(m: Match) -> tuple[Opening, float | None, str]:
    """The opening with the dates its text gives, for the points only, and how long it is."""
    o = m.opening
    if not o.starts and m.kind in WORK and (dates := dates_in_text(o.text)):
        o = replace(o, starts=dates[0], ends=dates[1])
    weeks, words = find_weeks(o)
    if not o.starts and weeks and m.kind in WORK and (day := start_in_text(o.text)):
        o = replace(o, starts=day)
    return o, weeks, words


def target_year(cfg: dict) -> int:
    """The summer you aim for abroad, or else the next one."""
    target = (cfg.get("international") or {}).get("target")
    return int(target.split()[1]) if target else cfg["calendar"]["summer"]["year"]


# "between May–August, 2027", "to start in Q1 or Q2 2027"
MONTH_AND_YEAR = re.compile(
    rf"\b(?P<part>{MONTH}|Q[1-4])(?!\w)[^.;\n]{{0,25}}?\b(?P<year>20[23]\d)\b", re.IGNORECASE
)
OTHER_DATES = re.compile(
    rf"{NOT_THE_WORK.pattern}|deadline|clos(?:es|ing)|launch|found|rais|ansök", re.IGNORECASE
)
ABOUT_WORK = re.compile(
    r"\b(?:intern\w*|program\w*|placement|start\w*|begin\w*|duration|dates?|available|join\w*|"
    r"runs?)\b",
    re.IGNORECASE,
)


def _months_named(o: Opening) -> list[tuple[str, int]]:
    """The months and quarters in which the text says the work is."""
    text = NOT_ABOUT_WORK.sub("", o.text)
    found = []
    for m in MONTH_AND_YEAR.finditer(text):
        line = _line_of(m, text)
        if ABOUT_WORK.search(line) and not OTHER_DATES.search(line):
            found.append((m["part"].lower()[:3], int(m["year"])))
    return found


def _years_in_title(o: Opening) -> set[int]:
    title = NOT_ABOUT_WORK.sub("", o.title)
    years = {int(y) for y in re.findall(r"\b20[23]\d\b", title)}
    spans = re.findall(r"\b(20)[23]\d\s*[/–-]\s*([23]\d)\b(?!\d)", title)  # "2027/28"
    return years | {int(a + b) for a, b in spans}


def _years_named(o: Opening, today: date) -> set[int]:
    """The years in which the ad says the work is, for one that names no single season."""
    if years := _years_in_title(o):
        return years
    years = {year for _, year in _seasons(NOT_ABOUT_WORK.sub("", o.text))}
    years |= {year for _, year in _months_named(o)}
    return {year for year in years if year >= today.year}


def _names_target(o: Opening, target: int) -> bool:
    """It's for the summer you aim for. What the title says goes before what the text mentions."""
    if seasons := _seasons(NOT_ABOUT_WORK.sub("", o.title)):
        return ("summer", target) in seasons
    if (years := _years_in_title(o)) and target not in years:
        return False
    in_text = _seasons(NOT_ABOUT_WORK.sub("", o.text))
    months = {("summer", year) for part, year in _months_named(o) if part in ("may", "jun", "jul")}
    return ("summer", target) in in_text | months


def _when_abroad(m: Match, term: Term | None, cfg: dict, today: date) -> int:
    """Abroad it's about one summer: does the ad say that one, this year's if it's short enough, an
    earlier round, or nothing? Returns the summer that your study year is judged for."""
    o, weeks, words = _dated_by_text(m)
    p, summer, target = cfg["points"], cfg["calendar"]["summer"], target_year(cfg)
    flexible = OTHER_PERIODS.search(o.text)
    in_title = _years_in_title(o)
    if term and not term.from_title and in_title and term.year not in in_title:
        term = None  # "Intern 2027", whose text mentions when the 2029 round opens
    start = o.starts or start_in_text(o.text)
    if start:
        # Elsewhere many start in May. This year your exams are still on then.
        first = date(start.year, 5, 25 if start.year == summer["year"] else 1)
        in_summer = first <= start <= date(start.year, 8, 31)
        season = "summer" if in_summer else "spring" if start.month < 6 else "autumn"
        year = start.year
    else:
        season, year = (term.season, term.year) if term else (None, None)
    length = f", {words}" if weeks else ", length not stated"

    if (season, year) == ("summer", target) or (not start and _names_target(o, target)):
        m.points.append((p["target_summer"], f"summer {target}{length}"))
        return target
    if (season, year) == ("summer", summer["year"]):
        end = o.ends or (start and weeks and start + timedelta(days=round(weeks * 7) - 1)) or start
        away = [b for b in cfg["calendar"]["busy"] if start and start <= b["to"]]
        clash = next((b["name"] for b in away if end >= b["from"]), None)
        if weeks and int(weeks) <= summer["max_weeks"] and not clash:
            m.points.append((p["summer_short"], f"{words} in summer {year}"))
            if near := next((b["name"] for b in away if end >= b["maybe_from"]), None):
                m.points.append((p["maybe_clash"], f"may clash with {near} if it moves earlier"))
            return year
        length += f", clashes with {clash}" if clash else ""
    years = {year} if year else _years_named(o, today)
    short = weeks and int(weeks) <= summer["max_weeks"] and not season  # it may fit this summer
    if years and max(years) < target and not flexible and not short:
        last = max(years)
        m.watch = True
        when = f"{season} {last}" if season else " or ".join(_terms_named(o, today)) or "no season"
        m.points.append((0, f"{last} round: {when}{length}"))
        return last + (season in ("autumn", "winter"))
    m.later = True
    named = f"{season} {year}" if season else "–".join(map(str, sorted(years)))
    m.points.append((0, f"period: ask{f', the ad names {named}' if named else ''}"))
    if weeks and weeks >= 16:
        m.points.append((p["long"], f"{words}, longer than a summer"))
    elif weeks:
        m.points.append((0, words))
    return max(target, year + (season in ("autumn", "winter"))) if year else target


def _when(m: Match, term: Term | None, cfg: dict, today: date) -> None:
    p, cal = cfg["points"], cfg["calendar"]
    o, weeks, words = _dated_by_text(m)
    start, end = o.starts, o.ends or o.starts
    summer = cal["summer"]
    # An internship is full-time unless it says otherwise; a programme only if it says so.
    full_time = o.hours == "full_time" or (o.hours is None and m.kind in WORK - {"programme"})

    if m.kind in EVENTS and start and start < cal["events_from"]:
        m.points.append((p["before_events_from"], f"starts {start}, before {cal['events_from']}"))

    in_summer = (term is not None and term.name == f"summer {summer['year']}") or bool(
        start and date(summer["year"], 5, 25) <= start <= date(summer["year"], 8, 31)
    )
    summer_work = in_summer and m.kind in WORK and o.hours != "part_time"
    if summer_work:
        if start and weeks and not o.ends:
            end = start + timedelta(days=round(weeks * 7) - 1)
        if weeks is None:
            m.points.append((p["summer_length_unknown"], "summer 2027, length not stated"))
        elif int(weeks) <= summer["max_weeks"]:  # two months are 8.7 weeks: June and July
            m.points.append((p["summer_short"], f"{words} in summer {summer['year']}"))
        elif start:  # fixed dates: the busy periods below decide
            m.points.append((0, f"{words} in summer {summer['year']}"))
        else:
            _ask(m, f"{words} in summer {summer['year']}", summer)

    for busy in cal["busy"]:
        if not start:
            continue
        if start <= busy["to"] and end >= busy["from"]:
            if o.hours == "part_time" or (m.place == "remote" and not summer_work):
                m.points.append((p["maybe_clash"], f"partly overlaps {busy['name']}"))
            else:
                _bottom(m, p, f"clashes with {busy['name']}")
        elif start < busy["from"] and end >= busy["maybe_from"]:
            m.points.append(
                (p["maybe_clash"], f"may clash with {busy['name']} if it moves earlier")
            )

    named = term.name if term else None
    if term and term.season == "winter":  # mostly January to March
        named = f"spring {term.year + (term.year == today.year and today.month > 6)}"
    if start and date(start.year, 1, 1) <= start < date(start.year, 5, 25):
        named = f"spring {start.year}"
    in_term = full_time and m.kind in WORK and named in cal["no_full_time"]
    if in_term and OTHER_PERIODS.search(o.text):
        m.points.append((0, f"{named} preferred, other periods possible"))
        in_term, named = False, None
    if in_term and (weeks is None or weeks > 2):
        stated = "full-time " if o.hours == "full_time" else ""
        length = f", {words}" if weeks else ""
        m.points.append((p["full_time_in_term"], f"{stated}during term, {named}{length}"))
    elif weeks and weeks >= 16 and full_time and m.kind == "internship" and not in_summer:
        m.points.append((p["long"], f"{words}, long beside your studies"))
    elif weeks and weeks > summer["max_weeks"] and m.kind in WORK and not in_summer:
        choices = _terms_named(o, today)
        bad = {*cal["no_full_time"], f"summer {summer['year']}"}
        if full_time and len(choices) > 1 and {*choices} <= bad:
            why = f"{words}, only in {' or '.join(choices)}"
            if f"summer {summer['year']}" in choices and not start:
                _ask(m, why, summer)
            else:
                m.points.append((p["full_time_in_term"], why))
        else:
            seasons = {
                SEASONS[_word(s)]
                for s in _ANY_SEASON.finditer(f"{o.title}\n{NOT_ABOUT_WORK.sub('', o.text)}")
            }
            if not named and seasons == {"summer"}:
                named = "in a summer, year not stated"
            m.points.append((0, f"{words}, {named}" if named else words))


def _ask(m: Match, why: str, summer: dict) -> None:
    m.ask = True
    m.points.append(
        (0, f"{why}, over {summer['max_weeks']} weeks: ask for an early start or another period")
    )


NUMBERS = "one two three four five six seven eight nine ten eleven twelve".split()
_N = rf"(?<![\d.,])(?:\d{{1,2}}(?:[.,]\d)?|{'|'.join(NUMBERS)})"
_SPAN = (
    rf"(?P<n>{_N})(?:\s*(?:-|–|to|or)\s*(?P<n2>{_N}))?[\s-]*"
    r"(?P<unit>week|month|veck|månad)(?:s|or|a|er)?"
)
_THING = r"(?:internship|placement|programme|program|fellowship|praktik\w*|sommarjobb\w*)"
LENGTHS = [
    re.compile(rf"\b{_SPAN}[\s-]*(?:(?:long|paid|summer|full-time|off-cycle)\s+)*{_THING}\b", re.I),
    re.compile(rf"\b{_SPAN}\s+(?:duration|period)\b", re.I),
    re.compile(rf"\b(?:duration|length)\s*:?\s*{_SPAN}\b", re.I),
    re.compile(
        rf"\b{_THING}\b[^.\n]{{0,40}}?\b(?:lasts?|runs?|is|for|of|during|over|är|varar|pågår|i|på)\b[^.\n]{{0,15}}?"
        rf"\b{_SPAN}\b",
        re.I,
    ),
    re.compile(rf"\bfor\s+{_SPAN}\s+you\b", re.I),
    re.compile(
        rf"\b(?:available|availability|full-time)\b[^.\n]{{0,30}}?\bfor\s+(?:at\s+least\s+|a\s+minimum\s+"
        rf"of\s+|minimum\s+)?(?:an?\s+)?{_SPAN}\b",
        re.I,
    ),
    re.compile(
        rf"\b(?:minimum|at\s+least)\s+(?:of\s+)?{_SPAN}\s+(?:full|commit|avail|in\s+)", re.I
    ),
    re.compile(
        rf"\b(?:internship\s+program(?:me)?:|length\s+of\s+the\s+internship\s+(?:must\s+be|is)|"
        rf"internships?\s+(?:are|is|lasts?)|internship\s*[(\n]|during(?:\s+your)?)\s*{_SPAN}\b",
        re.I,
    ),
]


def _number(word: str | None) -> float | None:
    if not word:
        return None
    if word[0].isdigit():
        n = float(word.replace(",", "."))
        return int(n) if n.is_integer() else n
    return NUMBERS.index(word.lower()) + 1


def _unit(m: re.Match) -> str:
    return "week" if m["unit"].lower() in ("week", "veck") else "month"


def _with_range(words: str, text: str) -> str:
    """ "3 months" is "3 to 6 months" if another line about the length says so."""
    for pattern in LENGTHS:
        for m in pattern.finditer(text):
            unit = f"{_unit(m)}s"
            if m["n2"] and f"{_number(m['n'])} {unit}" == words:
                return f"{_number(m['n'])} to {_number(m['n2'])} {unit}"
    return words


# "Video & AI - 6 months, Stockholm" and "(10 weeks)": the length alone between two marks.
TITLE_LENGTH = re.compile(
    rf"(?:^|[-–—|,(/])\s*(?:for\s+)?{_SPAN}\s*(?:$|[-–—|,)/]|in\s)", re.IGNORECASE
)


def find_weeks(o: Opening) -> tuple[float | None, str]:
    """How long it is, in weeks, with the words for it. The words count when they say less than
    the dates: six weeks from June to August have a break in them."""
    said, words = _stated_weeks(o)
    if o.starts and o.ends:
        days = (o.ends - o.starts).days + 1
        if said is None or said > days / 7 - 1:
            return days / 7, f"{days} days" if days < 14 else f"{round(days / 7)} weeks"
    return said, words


def _stated_weeks(o: Opening) -> tuple[float | None, str]:
    """The shortest length stated."""
    for pattern in LENGTHS:
        found = {}
        for m in pattern.finditer(f"{o.title}\n{o.text}"):
            n, n2 = (_number(m[g]) for g in ("n", "n2"))
            words = f"{n} to {n2}" if n2 and n2 > n else str(n)
            unit = _unit(m)
            found[n * (1 if unit == "week" else 4.35)] = f"{words} {unit}s"
        if len(found) == 1:
            weeks, words = found.popitem()
            return weeks, _with_range(words, f"{o.title}\n{o.text}")
        if found:
            return None, ""  # it states several lengths
    if m := TITLE_LENGTH.search(o.title):
        n, unit = _number(m["n"]), _unit(m)
        words = f"{n} to {_number(m['n2'])}" if m["n2"] else str(n)
        return n * (1 if unit == "week" else 4.35), f"{words} {unit}s"
    return None, ""


# -- hours, eligibility, age ---------------------------------------------------------------------


def _hours(m: Match, p: dict) -> None:
    if m.kind == "part_time":
        home = m.place in ("stockholm", "remote")
        why = "part-time in Stockholm or remote" if home else "part-time, but not in Stockholm"
        m.points.append((p["part_time_at_home" if home else "part_time_elsewhere"], why))
        if m.field == "other":
            m.points.append((p["part_time_other_field"], "part-time, but outside your fields"))
    elif m.place in ABROAD and has_word(m.opening.title, ["working student*", "werkstudent*"]):
        # a list may call it an internship, but it's beside studies in that city
        m.points.append((p["part_time_elsewhere"], "part-time, but not in Stockholm"))
    if m.kind == "startup_role" and m.opening.hours != "part_time":
        m.points.append((p["full_time_job"], "full-time job"))


_YEARS = r"(?:years?|yrs?|års?)\b['’]?"
_MANY = r"(?:several|many|flera|mångårig)"
_AMOUNT = rf"(?:\d{{1,2}}|{'|'.join(NUMBERS)}|två|tre|fyra|fem)"
_MORE = r"(?:\s*\+|\s+plus\b|\s+or\s+more\b|\s+eller\s+(?:mer|fler)\b)"
_KNOWN = r"(?:experience|\w*erfarenhet(?:er)?)"
# "5+ years of experience", "1–3 years' experience", "minst tre års yrkeserfarenhet"
EXPERIENCE = re.compile(
    rf"(?:\b(?P<n>{_AMOUNT})\b{_MORE}?|\b(?P<many>{_MANY})\b)"
    rf"(?:\s*(?:-|–|to|till)\s*\d{{1,2}}\s*\+?)?\s*{_YEARS}[^.;\n]{{0,80}}?\b{_KNOWN}\b|"
    rf"\b{_KNOWN}\b[^.;\n]{{0,30}}?\b(?P<n2>\d{{1,2}})\s*\+?"
    rf"(?:\s*(?:-|–|to|till)\s*\d{{1,2}})?\s*{_YEARS}",
    re.IGNORECASE,
)
# The same without the word: "8+ years building IT systems", "at least 5 years in security". Not
# "10+ years in business" or "3+ years of studies".
YEARS_OF_WORK = re.compile(
    rf"(?:\b(?:at\s+least|minimum(?:\s+of)?|minst)\s+(?P<n>{_AMOUNT})\b{_MORE}?|"
    rf"\b(?P<n2>\d{{1,2}}){_MORE})\s*{_YEARS}\s+(?:"
    r"as|som|inom|i|in(?!\s+(?:business|operation|existence|a\s+row|the\s+(?:market|making)))|"
    r"of(?!\s+(?:\w+\s+){0,2}?(?:stud\w+|universit\w+|education|college|school|growth|age|history|"
    r"data|funding|runway))|(?!growing|running|going|remaining|during)\w+ing)\b",
    re.IGNORECASE,
)
EXTENSIVE = re.compile(
    rf"\b(?P<many>extensive|gedigen|omfattande)\s+(?:[\w-]+\s+){{0,3}}?{_KNOWN}\b", re.IGNORECASE
)
SWEDISH_NUMBERS = {"två": 2, "tre": 3, "fyra": 4, "fem": 5}
# Whose years they are: the last one named before the experience counts. "Our founders have 20
# years of experience", "We are looking for someone with 5 years of experience".
THEIRS = re.compile(
    r"\b(?:(?:we|vi)(?:['’]ve|\s+(?:have|har|bring|combine|offer))|founders?|grundar\w*|"
    r"(?:our|the)\s+(?:(?!and\b)\w+\s+){0,3}?(?:has|have|brings?|combines?)|"
    r"vår(?:t|a)?\s+(?:(?!och\b)\w+\s+){0,3}?har|"
    r"over\s+the\s+(?:past|last))\b",
    re.IGNORECASE,
)
YOURS = re.compile(
    r"\b(?:you|your|du|dig|din|ditt|dina|someone|somebody|candidates?|applicants?|person|någon|"
    r"kollega|looking\s+for|söker|seeking|hiring|requires?|must)\b",
    re.IGNORECASE,
)
NOT_ASKED = re.compile(r"n['’]t\s+need|\bno\s+need\b|\bnot\s+(?:required|needed)", re.IGNORECASE)
# "… is a plus", "… preferred". But "…, preferably in tech" is a wish about something else.
_WISHED = (
    r"(?:preferred|desir(?:able|ed)|plus|bonus|advantage\w*|benefi\w+|merit\w*|nice|optional|"
    r"helpful|welcome|appreciated|asset)"
)
WISHED_AFTER = re.compile(
    rf"^[\s(–-]*(?:(?:is|are|a|an|strongly|highly)\s+)*{_WISHED}\b|"
    rf"\b(?:is|are|be|är|vore)\s+(?:\w+\s+){{0,3}}?{_WISHED}\b|\b{_WISHED}\W*$",
    re.IGNORECASE,
)
WISHED_FIRST = re.compile(r"^\W*(?:prefer\w*|ideally|nice|bonus|plus|merit\w*|gärna)\b", re.I)


def _experience(text: str) -> int | None:
    """The most years of experience the listing demands, at the low end of each span."""
    asked = []
    for pattern in (EXPERIENCE, YEARS_OF_WORK, EXTENSIVE):
        for m in pattern.finditer(text):
            if _not_demanded(text, m):
                continue
            found = m.groupdict()
            word = (found.get("n") or found.get("n2") or "").lower()
            asked.append(3 if found.get("many") else SWEDISH_NUMBERS.get(word) or _number(word))
    return max(asked, default=None)


def _not_demanded(text: str, m: re.Match) -> bool:
    """The years are the company's own, or a wish, or said not to be needed."""
    before = re.split(r"[.;\n]", text[: m.start()])[-1]
    after = re.split(r"[.;,\n]", text[m.end() :])[0]
    near = before.split(",")[-1]
    theirs, yours = (
        max((x.start() for x in who.finditer(before + m[0])), default=-1) for who in (THEIRS, YOURS)
    )
    return bool(
        theirs > yours
        or NOT_ASKED.search(near + m[0] + after)
        or OPTIONAL.search(near)
        or WISHED_FIRST.search(before)
        or WISHED_AFTER.search(after)
        or _under_wishes(text, m.start())
    )


JUNIOR = re.compile(
    r"\b(?:junior|entry[\s-]level|new\s+grads?|recent\s+graduates?|nyexaminerad\w*|"
    r"no\s+(?:prior\s+|previous\s+)?experience\s+(?:is\s+)?(?:needed|required|necessary))\b",
    re.IGNORECASE,
)


# "Mentor and support junior engineers"
OVER_JUNIORS = re.compile(
    r"\b(?:mentor|support|coach|guid|lead|manag|supervis|train|team\s+of)\w*\b[^.;\n]*$",
    re.IGNORECASE,
)


NOT_JUNIOR = re.compile(r"(?:\bnot|n['’]t|\binte|\bingen)\s+(?:\w+\s+){0,2}$", re.IGNORECASE)


def _says_junior(o: Opening) -> bool:
    if has_word(o.title, ["associate"]) or JUNIOR.search(o.title):
        return True
    sentences = [re.split(r"[.;\n]", o.text[: m.start()])[-1] for m in JUNIOR.finditer(o.text)]
    return any(not (OVER_JUNIORS.search(s) or NOT_JUNIOR.search(s)) for s in sentences)


def _junior(m: Match, cfg: dict) -> None:
    """How far a full-time job is within reach."""
    if m.kind != "job":
        return
    p, o = cfg["points"], m.opening
    years = _experience(o.text)
    if _says_junior(o):
        m.points.append((p["junior_job"], "junior"))
    elif years is None:
        m.points.append((p["experience_unknown"], "experience not stated"))
    if years:
        m.points.append((0, f"asks for {years} year{'s' if years > 1 else ''} of experience"))


GRADUATION = re.compile(
    r"\b(?:graduating|graduation(?:\s+date)?|(?:will|to|you|who)\s+graduate|"
    r"degree\s+(?:in|by)(?=\s+(?:(?:the\s+)?(?:spring|summer|fall|autumn|winter)\s+(?:of\s+)?|"
    r"(?:january|may|june|july|august|september|december)\s+)?20[23]\d))\b"
    r"(?!\s+(?:programme|program|scheme|role|ceremon\w*))"
    r"(?P<gap>[^.;\n]{0,50}?)(?P<a>20[23]\d)(?P<more>(?:[^.;\n]{0,30}?20[23]\d){0,3})"
    r"(?P<open>\s*(?:or\s+later|onwards|and\s+beyond|\+))?",
    re.IGNORECASE,
)


def _eligible(m: Match, cfg: dict, today: date, summer: int | None = None) -> None:
    """With `summer`, your study year is the one you're in just before that summer."""
    o, p, degrees = m.opening, cfg["points"], cfg["me"]["degrees"]
    ahead = summer - (today.year + (today.month >= 8)) if summer else 0
    if ahead:
        today = date(today.year + ahead, today.month, min(today.day, 28))
    levels = " ".join(o.levels).lower()
    if m.kind == "graduate":
        return _bottom(m, p, "for graduates")
    if levels and not re.search(r"bachelor|undergraduate|open to everyone", levels):
        return _bottom(m, p, f"for {', '.join(o.levels)}")
    text = f"{o.title}\n{o.text}"
    masters = _masters_only(text)
    if masters:
        degrees = [d for d in degrees if d.get("includes_master")]
        if FINAL_MASTERS.search(text):
            return _bottom(m, p, "for the last year of a master's degree")

    if start := FULL_TIME_START.search(text):
        year = int(start["a"] or start["b"])
        if all(d["graduates"] > year for d in degrees):
            return _bottom(m, p, f"for people who can start full-time in {year}")

    if other := _other_school(o, cfg):
        return _bottom(m, p, f"only for {other}")

    if g := GRADUATION.search(text):
        times = _times(g["gap"] + g["a"] + g["more"])
        low, high = min(t.low for t in times), max(t.high for t in times)
        several = len({t.name for t in times}) > 1
        first, last = min(times, key=lambda t: t.low).name, max(times, key=lambda t: t.high).name
        asks = f"graduation {first}–{last}" if several else f"graduation {first}"
        if g["open"] or re.search(
            r"\b(?:after|from|earliest|(?:no|not)\s+(?:earlier|sooner)\s+than|not\s+before)\b",
            g["gap"],
            re.I,
        ):
            if not several:
                high, asks = 2100 * 12, f"graduation {first} or later"
        elif re.search(r"\b(?:before|by|latest|no\s+later\s+than)\b", g["gap"], re.I):
            low, asks = 0, f"graduation by {last}"
        if masters:
            asks = f"master's students, {asks}"
        done = {d["name"]: d["graduates"] * 12 + d.get("month", 6) for d in degrees}
        if fits := [name for name, month in done.items() if low <= month <= high]:
            return _fits(m, cfg, f"asks for {asks}", fits, text)
        for name, month in done.items():
            if low - 2 <= month <= high + 2:
                year, n = divmod(month - 1, 12)
                when = f"{date(year, n + 1, 1):%B %Y}"
                return m.points.append((0, f"asks for {asks}, and {name} ({when}) is just outside"))
        return _bottom(m, p, f"asks for {asks}, neither degree fits")

    # A degree that is done by then has no year any more.
    degrees = [d | {"year": d["year"] + ahead} for d in degrees]
    degrees = [d for d in degrees if not ahead or d["year"] <= d["years"]]
    years = _study_years(text)
    if years and not masters:
        fits = [
            d["name"]
            for d in degrees
            if {str(d["year"]), {1: "penultimate", 0: "final"}.get(d["years"] - d["year"])} & years
        ]
        named = "/".join(sorted(years))
        named = named.replace("1", "first").replace("2", "second")
        if fits:
            return _fits(m, cfg, f"for {named}-year students", fits, text)
        if years == {"final"}:
            soon = [d["name"] for d in degrees if d["years"] - d["year"] == 1]
            if not soon or not OTHER_PERIODS.search(text):
                return _bottom(m, p, "for final-year students")
            august = today.year + (today.month >= 8)
            why = f"for final-year students, and {soon[0]} is from August {august}"
            m.points.append((p["final_year_soon"], why))
        return None

    if masters:
        m.points.append((p["masters_only"], "asks for master's students"))
    elif n := _years_done(text):
        asks = f"asks for {n} year{'s' if n > 1 else ''} of studies"
        june = date(today.year + (today.month >= 8), 6, 1)  # when this academic year is done
        term = find_term(o, today)
        start = o.starts or (term.start if term else date(summer, 6, 1) if summer else today)
        if fits := [d["name"] for d in degrees if d["year"] - (start < june) >= n]:
            return _fits(m, cfg, asks, fits, text)
        if soon := [d["name"] for d in degrees if d["year"] >= n and start < june]:
            why = f"{asks}, {' and '.join(soon)} has them from {june:%B %Y}"
            return m.points.append((0, why))
        m.points.append((p["more_years"], f"{asks}, neither degree has them yet"))
    return None


# "har studerat minst ett år", "at least two years of university studies"
YEARS_DONE = re.compile(
    r"\bstuderat\s+(?:i\s+)?minst\s+(?P<a>\d|ett|två|tre)\s+år|"
    r"\b(?:at\s+least|minimum(?:\s+of)?)\s+(?P<b>\d|one|two|three)\s+years?\s+of\s+"
    r"(?:(?:university|college|undergraduate|higher|education)\b|(?:completed\s+)?studies)",
    re.IGNORECASE,
)
YEARS = {"ett": 1, "one": 1, "två": 2, "two": 2, "tre": 3, "three": 3}


# A line that is a heading for what is only wished for.
WISHES = re.compile(
    r"^(?:preferred|nice\s+to\s+have|bonus|desirable|meriterande|pluses?)\b.{0,40}$", re.IGNORECASE
)
DEMANDS_HEADING = re.compile(
    r"^(?:minimum|required?|requirements?|basic|what\s+you|who\s+you|krav)\b.{0,40}$", re.IGNORECASE
)


def _only_wished(text: str, at: int) -> bool:
    """Under a heading like "Preferred qualifications", or on a line that says so."""
    line = text[:at].split("\n")[-1] + text[at:].split("\n")[0]
    return bool(OPTIONAL.search(line)) or _under_wishes(text, at)


def _under_wishes(text: str, at: int) -> bool:
    for heading in reversed(text[:at].split("\n")[:-1]):
        if DEMANDS_HEADING.match(heading):
            return False
        if WISHES.match(heading):
            return True
    return False


def _years_done(text: str) -> int | None:
    m = YEARS_DONE.search(text)
    if not m or re.match(r"[^.\n]{0,20}\b(?:remaining|left|kvar)\b", text[m.end() :]):
        return None
    if _only_wished(text, m.start()):
        return None
    word = (m["a"] or m["b"]).lower()
    return YEARS.get(word) or int(word)


@dataclass(frozen=True)
class Time:
    """A month, season or year as a span of months, counted from year 0."""

    low: int
    high: int
    name: str


_PART = rf"(?:{MONTH}|spring|summer|autumn|fall|winter)"
TIMES = re.compile(
    rf"(?:\b(?P<a>{_PART})\s*(?:/|-|–|\bto\b|\band\b|\bor\b)\s*)?"
    rf"(?:\b(?P<b>{_PART})\s*,?\s*(?:of\s+)?)?(?P<y>20[23]\d)",
    re.IGNORECASE,
)
SEASON_MONTHS = {
    "spring": (1, 6),
    "summer": (5, 9),
    "autumn": (8, 12),
    "fall": (8, 12),
    "winter": (12, 15),
}


def _times(words: str) -> list[Time]:
    """ "between fall 2027 and June 2028" as two spans."""

    def months(part: str) -> tuple[int, int]:
        part = part.lower().rstrip(".")
        return SEASON_MONTHS.get(part) or (MONTHS[part], MONTHS[part])

    def name(part: str, year: int) -> str:
        part = re.sub(r"^fall$", "autumn", part.rstrip("."), flags=re.IGNORECASE)
        return f"{part.lower() if part.lower() in SEASON_MONTHS else part.capitalize()} {year}"

    found = []
    for m in TIMES.finditer(words):
        year = int(m["y"])
        if not m["b"]:
            found.append(Time(year * 12 + 1, year * 12 + 12, m["y"]))
            continue
        low, high = months(m["b"])
        found.append(Time(year * 12 + low, year * 12 + high, name(m["b"], year)))
        if m["a"]:  # "between December and June 2028" starts the year before
            first, last = months(m["a"])
            year -= first > high
            found.append(Time(year * 12 + first, year * 12 + last, name(m["a"], year)))
    return found


# "Internship for HPI Students", "at a university in the Netherlands"
FOR_A_SCHOOL = re.compile(r"\bfor\s+(?P<school>[A-Z]{3,6})\s+[Ss]tudents\b")
NOT_A_SCHOOL = "BSC MSC MBA PHD STEM LLM EEA ALL BBA EECS".split()
UNIVERSITY_IN = re.compile(
    rf"\b(?:at|from|with)\s+an?\s+(?:\w+\s+)?university\s+(?:based\s+|located\s+)?in\s+(?P<places>{_PLACES})"
)


def _other_school(o: Opening, cfg: dict) -> str | None:
    """Students of one named school, or of universities in another country."""
    mine = {d["name"].upper() for d in cfg["me"]["degrees"]}
    if (s := FOR_A_SCHOOL.search(o.title)) and s["school"] not in {*NOT_A_SCHOOL, *mine}:
        return f"{s['school']} students"
    if (u := UNIVERSITY_IN.search(o.text)) and (place := _elsewhere(u["places"], cfg)):
        return f"students at a university in {place}"
    return None


def _fits(m: Match, cfg: dict, asks: str, fits: list[str], text: str) -> None:
    """The year fits. If only a technical subject will do, it must be the same degree's."""
    p, technical = cfg["points"], [d["name"] for d in cfg["me"]["degrees"] if d.get("technical")]
    if _technical_only(text):
        if not {*fits} & {*technical}:
            why = f"{asks} in a technical subject: {' and '.join(fits)} has the year"
            why += f", {' and '.join(technical)} the subject, neither has both" if technical else ""
            return m.points.append((p["other_subject"], why))
        fits = [name for name in fits if name in technical]
    return m.points.append((p["eligible"], f"{asks}: {' and '.join(fits)} fits"))


TECHNICAL = re.compile(
    r"\b(?:degree|study|studying|pursuing|students?|enrolled|bachelor\S*|master\S*|background)\b"
    r"[^.;\n]{0,80}\b(?:(?-i:STEM)|computer\s+science|engineering|mathematics|physics|"
    r"technical\s+(?:field|discipline|subject|degree))\b[^.;\n]*|"
    r"\b(?:studerar|studier|student|utbildning)\b[^.;\n]{0,80}\b(?:teknisk\w*\s+utbildning|"
    r"civilingenjör\w*|högskoleingenjör\w*)\b[^.;\n]*",
    re.IGNORECASE,
)
ANY_SUBJECT = re.compile(
    r"\b(?:any|all)\s+(?:\w+\s+)?(?:subjects?|disciplines?|fields?|degrees?|majors?|backgrounds?)\b|"
    r"\b(?:business|economics|(?<!quantitative\s)finance|social\s+sciences?|humanities)\b",
    re.IGNORECASE,
)


def _technical_only(text: str) -> bool:
    asked = [m[0] for m in TECHNICAL.finditer(text)]
    if any(OPTIONAL.search(x) or NOT_NEEDED.search(x) or "desired" in x.lower() for x in asked):
        return False
    return bool(asked) and not any(ANY_SUBJECT.search(x) for x in asked)


# "Targeting a 2027 full-time start date"
FULL_TIME_START = re.compile(
    r"\b(?P<a>20[23]\d)\s+full[\s-]time\s+start|"
    r"\bfull[\s-]time\s+start(?:\s+date)?\s+(?:in|of)\s+(?:\w+\s+)?(?P<b>20[23]\d)",
    re.IGNORECASE,
)
OTHER_PERIODS = re.compile(
    r"\bother\s+(?:periods|dates|start\w*)|\bflexible\s+start|\bstart\s+date\s+is\s+flexible", re.I
)
FINAL_MASTERS = re.compile(r"\bfinal\s+year\s+of\s+(?:a|your|their)\s+master", re.IGNORECASE)


def _masters_only(text: str) -> bool:
    """It asks for students on a master's or PhD programme, and names no bachelor's degree."""
    asked = re.search(
        r"\b(?:enrolled|pursuing|studying|students?|working\s+towards?|final\s+year\s+of)\b"
        r"[^.\n]{0,60}\b(?:master['’]?s?|msc|ph\.?d)\b|"
        r"\b(?:master['’]?s?|msc)\s+or\s+ph\.?d\b",
        text,
        re.I,
    )
    return bool(asked) and not re.search(
        r"\b(?:bachelor|undergrad|bsc|b\.sc|any\s+degree)|\b(?-i:BS|BA|B\.S)\b", text, re.I
    )


def _audience(m: Match, cfg: dict) -> None:
    """A short programme description that names somebody else: "for security professionals"."""
    o = m.opening
    if m.kind in ("programme", "event") and len(o.text) < 1000:
        if word := has_word(o.text, cfg["not_for_me"]):
            m.points = [(n, why) for n, why in m.points if not why.startswith("entry bar")]
            m.points.append((cfg["points"]["not_for_me"], f"aimed at {word.rstrip('*')}"))


def _study_years(text: str) -> set[str]:
    found = set()
    if re.search(r"\bpenultimate\b", text, re.I):
        found.add("penultimate")
    final = r"\bfinal[\s-]+year\s+(?:\w+\s+)?(?:student|undergrad|bachelor|master)"
    if any(
        not re.search(r"\bideal", text[max(0, m.start() - 60) : m.start()], re.I)
        for m in re.finditer(final, text, re.I)
    ):
        found.add("final")
    for n, word in (("1", "first"), ("2", "second")):
        if re.search(
            rf"\b{word}[\s-]+(?:(?:or|and|to)\s+\w+[\s-]+)?year\s+(?:of\s+(?:your|their|an?)\s+)?"
            r"(?:\w+\s+)?(?:student|undergrad)"
            r"(?!s?\s+(?:on|in|of|with)\s+an?\s+(?:four|five|4|5)[\s-]year)",  # not a 3-year degree
            text,
            re.I,
        ):
            found.add(n)
    return found


def _age(m: Match, term: Term | None, cfg: dict, today: date) -> None:
    o, p = m.opening, cfg["points"]
    often_old = {s["name"] for s in cfg["sources"] if s.get("often_old")}
    if {source for source, _ in o.links} <= often_old:
        m.points.append((p["often_old"], f"{o.source} is often old: check that it's still open"))
    if o.deadline.status != "unknown" or not o.posted:
        return
    if o.deadline.month_day and _next(o.deadline.month_day, o.posted) < today:
        _bottom(m, p, f"probably closed: posted {o.posted}, and {o.deadline.note}")
    elif re.search(rf"\b({today.year + 1}|{today.year + 2})\b", o.title):
        return  # it names a coming year, so its age says nothing
    elif term and term.start > today - timedelta(days=30):
        return
    elif (today - o.posted).days > cfg["old_after_days"]:
        m.points.append((p["old"], f"posted {o.posted}, no deadline"))


def _next(month_day: tuple[int, int], after: date) -> date:
    """The first such day on or after a date (29 February counts as the 28th)."""
    month, d = month_day
    for year in (after.year, after.year + 1):
        try:
            found = date(year, month, d)
        except ValueError:
            found = date(year, month, 28)
        if found >= after:
            return found
    return found


def fix_typo_deadline(o: Opening, today: date) -> Opening:
    """A deadline that can't be right becomes unknown, with the source's words in the note."""
    d = o.deadline
    if not d.day:
        return o
    wrong = None
    if o.posted and d.day < o.posted:
        wrong = f"before it was posted ({o.posted})"
    elif d.day < today and re.search(rf"\b{today.year + 1}\b", o.title):
        if d.day < date(today.year + 1, 1, 1) - timedelta(days=300):
            wrong = f"too early for {today.year + 1}"
    if wrong:
        return replace(o, deadline=Deadline(note=f'the source says "{d.quote}", which is {wrong}'))
    return o


def _bottom(m: Match, p: dict, why: str) -> None:
    m.bottom = True
    m.points.append((p["bottom"], why))
