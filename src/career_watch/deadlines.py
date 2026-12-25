"""Read a deadline out of a listing, or say it is unknown. Never guess (PRD §7).

A date counts only when the source's own words tie it to applying, it has a day, a month and a
year, and it is the only such date. Everything else stays unknown, with the words shown.
"""

import re
from dataclasses import dataclass, replace
from datetime import date

STATUSES = ("date", "rolling", "not_open", "unknown")


@dataclass(frozen=True)
class Deadline:
    status: str = "unknown"
    day: date | None = None
    time: str | None = None  # as the source writes it, e.g. "23:59 CET"
    quote: str | None = None  # the source's own words, or "field: value" from its feed
    note: str | None = None  # what the reader should know, e.g. why it is unknown
    month_day: tuple[int, int] | None = None  # a date given without a year: only for ranking
    rolling: bool = False  # a last day, but it may close earlier
    source: str | None = None  # who gives it, when that isn't the listing's own source

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError(f"unknown status {self.status!r}")
        if (self.status == "date") != (self.day is not None):
            raise ValueError("status 'date' needs a day, and only 'date' may have one")
        if self.status != "unknown" and not self.quote:
            raise ValueError("a deadline needs the source's words behind it")


UNKNOWN = Deadline()

MONTHS = {
    name: number
    for number, names in enumerate(
        [
            "january januari jan",
            "february februari feb",
            "march mars mar",
            "april apr",
            "may maj",
            "june juni jun",
            "july juli jul",
            "august augusti aug",
            "september sept sep",
            "october oktober oct okt",
            "november nov",
            "december dec",
        ],
        start=1,
    )
    for name in names.split()
}
MONTH = "(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\b\.?"
_DAY = r"\d{1,2}(?:st|nd|rd|th|:e|:a)?"
_WEEKDAY = (
    r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun|mån|tis|ons|tors|fre|lör|sön)dag?(?:en)?|"
    r"(?:mon|tue|wed|thu|thur|fri|sat|sun))\b[,.]?\s*"
)
_WEEKDAY = r"(?:\b" + _WEEKDAY.replace("dag?", "da[yg]") + ")?"
DATE = (
    rf"{_WEEKDAY}(?:the\s+|den\s+)?(?:"
    r"(?P<iso>20\d\d-\d\d-\d\d)"
    r"|(?P<num>\d{1,2}[./]\d{1,2}[./]20\d\d)"
    rf"|(?P<dmy>{_DAY}\s+(?:of\s+)?{MONTH},?\s+20\d\d)"
    rf"|(?P<mdy>{MONTH}\s+{_DAY},?\s+20\d\d)"
    r"|(?P<dm>\d{1,2}/\d{1,2}\s+20\d\d)"  # 31/1 2027
    rf"|(?P<noyear>{_DAY}\s+(?:of\s+)?{MONTH}|{MONTH}\s+{_DAY}\b)"
    rf"|(?P<vague>(?:the\s+)?(?:end|middle|mid|beginning|start|early|late)[\s-]*(?:of\s+)?{MONTH}"
    r"(?:\s+20\d\d)?)"
    r")"
)
_ZONE = r"(?:CEST|CET|GMT|UTC|BST|EST|EDT|ET|PST|PDT|PT|AoE|EET)"
TIME = (
    r"(?:(?:\d{1,2}[:.]\d{2}(?:\s?[ap]\.?m\b\.?)?|\d{1,2}\s?[ap]\.?m\b\.?|midnight|noon)"
    rf"(?![./:]?\d)(?:[ \t]*\(?{_ZONE}\b\)?)?)"
)

# Words that may stand between "deadline" and its date without changing what the date means.
_FILL = (
    r"(?:[\s:,()\-–—|*]|\b(?:for|of|is|on|are|to|the|this|our|your|an?|all|applications?|"
    r"applying|apply|submissions?|submit|submitted|registrations?|role|position|programme|program|"
    r"internship|date|final|last|latest|new|extended|until|by|before|be|due|will|closes?|closing|"
    r"at|in|no|later|than|received|online|via|är|av|för|den|till|ansökan|ansökningar|senast|att|"
    r"söka|skicka|in|din|tjänsten)\b){0,14}?"
)
_CUE_A = (
    r"\b(?:deadlines?|closing\s+date|last\s+(?:day|date)\s+(?:to|for|of)\s+(?:apply|applying|"
    r"applications?|submi\w+|regist\w+|sign)|last\s+application\s+(?:day|date)|"
    r"applications?\s+(?:are\s+|is\s+|will\s+)?(?:due|close[sd]?|closing|end)|"
    r"application\s+(?:window|period)\s+(?:closes?|ends?)|"
    r"apply\s+(?:by|before|until|till|no\s+later\s+than|latest)|"
    r"applications?\s+(?:are\s+)?open\s+(?:until|till)|sista\s+(?:ansöknings(?:dag|datum)"
    r"(?:en|et)?|(?:dag(?:en)?|datum)\s+(?:för|att)\s+(?:att\s+)?(?:an)?sök\w*)|(?:ansök|sök|ansökan)\s+senast|senast\s+ansökningsdag)\b"
)
_CUE_B = (
    r"\b(?:apply|applications?|submit|register|sign\s+up|ansök|ansökan|sök|"
    r"send\s+(?:us\s+|in\s+)?(?:your|an?)\s+(?:cv|resume|résumé|cover)|"
    r"skicka\s+(?:in\s+)?(?:din|ditt|en|ett)\s+cv)\b"
    r"(?P<gap>[^.!?;\n]{0,80}?)\b(?P<by>by|before|no\s+later\s+than|not\s+later\s+than|until|"
    r"till\s+och\s+med|till|senast|innan)"
)
_LATER = rf"\s*(?:(?P<before>{TIME})\s*,?\s*(?:on\s+|den\s+)?)?"
PATTERN_A = re.compile(rf"{_CUE_A}{_FILL}{_LATER}{DATE}", re.IGNORECASE)
PATTERN_B = re.compile(rf"{_CUE_B}{_LATER}{DATE}", re.IGNORECASE)
AFTER = re.compile(rf"[,| \t]*(?:at|kl\.?|klockan|by|@|\()?[ \t]*(?P<after>{TIME})", re.IGNORECASE)
# "To apply you must have finished your degree by 30 June 2027" is not a deadline.
# Whole words, so that the Startup Academy, START Summit and a graduate programme keep theirs.
OTHER_MEANING = re.compile(
    r"\bgraduat(?:ing|ion|ed)\b|"
    r"\bgraduate\b(?!\s+(?:program\w*|scheme|role|position|job|trainee|intern\w*|analyst))|"
    r"degree|complet(?!ed\s+(?:applic|form))|finish|(?-i:\bstart(?:s|ing|ed)?\b)|"
    r"\bbegin(?:s|ning)?\b|enrol|available|born|"
    r"studie(?!r?medarb)|obtain|examen(?!sbevis)|interview|decision|notif|hear\s+back|get\s+back|"
    r"let\s+you\s+know|\brespon(?:se|ses|d|ds)\b|\boffers?\s+(?:will|are|is|go)\b|"
    r"\bwill\s+open\b|\bopens\b|\bright\s+to\s+work|\bpermit\b|\bvisa\b|\bpriority\b|"
    r"review|contact|(?:week|day|month)s?\s*$",
    re.IGNORECASE,
)
# "Apply for an internship with us until 31 August" is about the internship. "Until" counts when
# it's the applying that lasts: "applications are accepted until", "apply online until".
APPLYING_LASTS = re.compile(
    r"(?:\W|\b(?:are|is|be|can|may|will|being|now|online|here|open|accepted|welcome|received|"
    r"possible|submitted|on|via|through|our|the|this|website|page|form|är|öppen|öppna|ansökan|"
    r"online|digitalt)\b)*$",
    re.IGNORECASE,
)
# "If you apply on or before 31 December, the test is in January" is one of several rounds.
ONLY_IF = re.compile(r"\b(?:if|when|once|om|när)\s+(?:you|du)\s+$", re.IGNORECASE)
# "Apply for our internship from 1 June until 31 August" gives the internship's dates, but
# "Applications are open from 1 December until 15 January" gives the deadline.
FROM = re.compile(r"\b(?:from|från|between|mellan)\b", re.IGNORECASE)
OPEN_FROM = re.compile(
    r"\s*(?:(?:are|is|är|will\s+be|now|period|window)\s+){0,3}(?:open|accepted|öpp)", re.I
)
# What may stand before "deadline". "Offer deadline" or "visa application deadline" is another one.
OUR_DEADLINE = re.compile(
    r"(?:^|[^\w\s-]|\b(?:the|a|an|our|this|final|last|application|applications|applying|submission|"
    r"submissions|registration|entry|entries|sign-?up|extended|new|hard|strict|official|and|with|"
    r"is|has|before|by|till|vår|ansökan|ansöknings))\s*$",
    re.IGNORECASE,
)
OTHER_DEADLINE = re.compile(
    r"\b(?:offer|visa|payment|housing|abstract|paper|project|refund|response|decision|nomination|"
    r"reference|mentor|scholarship|grant|early|priority)\b[^.\n]{0,20}$",
    re.IGNORECASE,
)
# The same before "applications are due": "Visa applications are due by 1 April".
OTHER_APPLICATION = re.compile(
    r"\b(?:visa|housing|payment|offer|refund|permit|reference|scholarship|grant|priority|early)\s+$",
    re.IGNORECASE,
)
# Another date right after the first: "1 December 2026 and 1 February 2027".
NEXT_DATE = re.compile(
    r"(?:[ \t,(/&+–-]|\b(?:and|or|och|eller|extended|förlängd|now|moved|to|till|until|for|then|"
    rf"round|first|second|the|\d)\b){{1,12}}{DATE}",
    re.IGNORECASE,
)
MOVED = re.compile(r"\b(?:extended|moved|postponed|förlängd\w*|förlängt)\b", re.IGNORECASE)
# "Application period: 1 December 2026 – 15 January 2027", and "Application period 2027: 12 …"
PERIOD = re.compile(
    r"\b(?:application\s+(?:period|window)|ansökningsperiod\w*)\b[\s:]*(?:20\d\d\b[\s:]*)?"
    r"(?:(?:is|runs|är|open)\s+)?(?:(?:from|från|between)\s+)?"
    + DATE.replace("(?P<", "(?P<a_")
    + r"\s*(?:-|–|—|to|until|till|and|och)\s*"
    + DATE,
    re.IGNORECASE,
)
ROLLING = re.compile(
    r"\brolling\s+(?P<basis>basis)|\brolling\s+(?:admissions?|applications?|recruitment|deadline)|"
    r"\bdeadline:\s*rolling\b|"
    r"\b(?:urval|intervjuer|rekrytering|tillsättning|ansökningar)\w*[^.!?\n]{0,60}\blöpande\b|"
    r"\blöpande\s+(?:urval|intervjuer|rekrytering|ansökan)|"
    r"\bapplications?\b[^.!?\n]{0,60}\bopen\s+(?:throughout\s+the\s+year|all\s+year)|"
    r"\bno\s+(?:fixed\s+|set\s+|application\s+)?deadline\b",
    re.IGNORECASE,
)
ABOUT_APPLYING = re.compile(
    r"appl(?:y|ic)|review|admission|recruit|hir(?:e|ing)|candidate|interview|select|assess|"
    r"consider|process",
    re.IGNORECASE,
)
NOT = re.compile(r"\b(?:not|never|no\s+longer)\b|n['’]t\b", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.!?](?=\s)|\n")


def find_deadline(text: str) -> Deadline:
    dated: dict[date, Deadline] = {}
    unclear: list[tuple[str, tuple[int, int] | None]] = []
    another: list[str] = []  # dates that seem to be about something else
    for pattern in (PATTERN_A, PERIOD, PATTERN_B):
        for m in pattern.finditer(text):
            if (pattern is PATTERN_B and _not_about_applying(m)) or _another_deadline(text, m):
                another.append(_sentence(text, m))
                continue
            if second := _second_date(text, m):
                unclear.append((_short(text[m.start() : second]), None))
                continue
            day = date_of(m)
            if day is None:
                unclear.append((_short(m.group(0)), _month_day(m["noyear"])))
                continue
            end, time = m.end(), m.groupdict().get("before")
            if time is None and (after := AFTER.match(text, m.end())):
                end, time = after.end(), after["after"]
            quote = _short(text[m.start() : end])
            dated.setdefault(day, Deadline("date", day, _tidy(time), quote))

    rolling_quote = _rolling(text)
    if len(dated) == 1:
        (found,) = dated.values()
        if later := next((w for w, md in unclear if MOVED.search(w) or _soon(md, found.day)), None):
            return Deadline(note=f'the page says "{found.quote}", and also "{later}"')
        if rolling_quote:
            return _may_close_earlier(found, rolling_quote)
        return _may_close_earlier(found, _find_sentence(CLOSES_EARLIER, text))
    if len(dated) > 1:
        quotes = "; ".join(f'"{d.quote}"' for d in dated.values())
        return Deadline(note=f"several dates on the page: {quotes}")
    if unclear:
        words, month_day = unclear[0]
        return Deadline(note=f'the page says "{words}"', month_day=month_day)
    if rolling_quote:
        return Deadline("rolling", quote=rolling_quote)
    if another:
        return Deadline(note=f'no clear deadline, but the page says "{another[0]}"')
    return UNKNOWN


# "Vi plockar ner annonsen när tillräckligt många kandidater har nått slutskedet"
CLOSES_EARLIER = re.compile(
    r"\bplocka\w*\s+(?:ner|ned|bort)\s+annonsen|\bannonsen\s+kan\s+(?:komma\s+att\s+)?(?:stäng|tas|plock)|"
    r"\btjänsten\s+kan\s+(?:komma\s+att\s+)?(?:bli\s+)?tillsatta?s?\s+(?:innan|före)|"
    r"\b(?:close|closed|closing)\s+(?:early|earlier|sooner|once|as\s+soon\s+as)\b",
    re.IGNORECASE,
)


def _find_sentence(pattern: re.Pattern, text: str) -> str | None:
    return _sentence(text, pattern.search(text))


def _may_close_earlier(d: Deadline, words: str | None) -> Deadline:
    return replace(_noted(d, f'also says: "{words}"'), rolling=True) if words else d


def _noted(d: Deadline, note: str) -> Deadline:
    return replace(d, note=f"{d.note}; {note}" if d.note else note)


def _soon(month_day: tuple[int, int] | None, day: date) -> bool:
    """Whether a date without a year is likely the later one: "deadline extended to 15 January"."""
    if not month_day:
        return False
    months = (month_day[0] - day.month) % 12
    return 0 < months <= 4 or (months == 0 and month_day[1] > day.day)


def _not_about_applying(m: re.Match) -> bool:
    gap = m["gap"]
    if OTHER_MEANING.search(gap) or (FROM.search(gap) and not OPEN_FROM.match(gap)):
        return True
    lasts = m["by"].lower() in ("until", "till", "till och med")
    return lasts and not (APPLYING_LASTS.match(gap) or OPEN_FROM.match(gap))


def _another_deadline(text: str, m: re.Match) -> bool:
    before = text[max(0, m.start() - 40) : m.start()].rpartition("\n")[2]
    if ONLY_IF.search(before):
        return True
    if not m.group(0).lower().startswith("deadline"):
        return bool(OTHER_APPLICATION.search(before))
    return bool(OTHER_DEADLINE.search(before) or not OUR_DEADLINE.search(before))


def _second_date(text: str, m: re.Match) -> int | None:
    """Where a second date in the same breath ends. Then it isn't clear which one counts."""
    after = NEXT_DATE.match(text, m.end())
    if not after:
        return None
    if after["vague"]:
        return after.end() if MOVED.search(after.group(0)) else None
    first, second = date_of(m), date_of(after)
    if second:
        return after.end() if second != first else None
    if not after["noyear"]:
        return None
    same = _month_day(after["noyear"]) == (
        (first.month, first.day) if first else _month_day(m["noyear"])
    )
    return None if same else after.end()


def _rolling(text: str) -> str | None:
    for m in ROLLING.finditer(text):
        sentence = _sentence(text, m)
        if m["basis"] and (NOT.search(sentence) or not ABOUT_APPLYING.search(sentence)):
            continue
        return sentence
    return None


def date_before(text: str, words: str) -> Deadline:
    """For a timeline that puts the date in front: '28 Feb 2027 Application deadline'."""
    found = {}
    for m in re.finditer(rf"{DATE}\s*{re.escape(words)}", text, re.IGNORECASE):
        if day := date_of(m):
            found[day] = Deadline("date", day, quote=_short(m.group(0)))
    return found.popitem()[1] if len(found) == 1 else UNKNOWN


def from_field(name: str, value: str | None) -> Deadline:
    """A deadline the source gives as data. Midnight and 23:59 are filler, so no time stated."""
    if not value:
        return UNKNOWN
    try:
        day = date.fromisoformat(value[:10])
    except ValueError:
        return Deadline(note=f'{name} is "{value}"')
    time = re.search(r"T(\d\d:\d\d)(?::\d\d(?:\.\d+)?)?(Z|[+-]\d\d:\d\d)?$", value)
    if time is None or time[1] in ("00:00", "23:59"):
        return Deadline("date", day, quote=f"{name}: {value}")
    zone = {None: "", "Z": " UTC"}.get(time[2], f" UTC{time[2]}")
    return Deadline("date", day, time[1] + zone, f"{name}: {value}")


# "… senast sista ansökningsdagen vid midnatt, CET/CEST": the hour, when the day is a data field.
LAST_HOUR = re.compile(
    r"\b(?:last\s+(?:application\s+)?da(?:y|te)|closing\s+date|deadline|sista\s+ansökningsdag\w*)"
    rf"[^.!?\n]{{0,25}}?\b(?P<time>midnatt|midnight|(?:kl\.?\s*|at\s+){TIME})"
    rf"(?P<zone>,?\s*{_ZONE}(?:/{_ZONE})?)?",
    re.IGNORECASE,
)


def with_time(d: Deadline, text: str) -> Deadline:
    """Add what the text says about a deadline that came as a data field: its clock time, that it
    may close earlier, or another date."""
    if not d.day:
        return d
    d = _may_close_earlier(d, _rolling(text) or _find_sentence(CLOSES_EARLIER, text))
    said = find_deadline(text)
    if said.day and said.day != d.day:
        return _noted(d, f'the text says "{said.quote}"')
    if not said.day and said.note and re.search(r"deadline|sista", said.note, re.IGNORECASE):
        d = _noted(d, said.note.removeprefix("no clear deadline, but "))
    if d.time:
        return d
    if said.day and said.time:
        return replace(d, time=said.time, quote=f"{d.quote}; {said.quote}")
    m = LAST_HOUR.search(text)
    if m and not _another_deadline(text, m):
        time = re.sub(r"^(?:kl\.?|at)\s*", "", m["time"], flags=re.IGNORECASE)
        time = "midnight" if time.lower() == "midnatt" else time
        zone = " " + m["zone"].strip(", ") if m["zone"] else ""
        return replace(d, time=_tidy(time + zone), quote=f"{d.quote}; {_sentence(text, m)}")
    return d


def date_of(m: re.Match | dict) -> date | None:
    try:
        if m["iso"]:
            return date.fromisoformat(m["iso"])
        if m["num"]:
            d, mo, y = (int(x) for x in re.split(r"[./]", m["num"]))
            if "/" in m["num"] and d <= 12 and mo <= 12 and d != mo:
                return None  # 03/04/2027: 3 April or March 4
            if "/" in m["num"] and mo > 12:
                d, mo = mo, d
            return date(y, mo, d)
        if m["dm"]:
            d, mo, y = (int(x) for x in re.split(r"[/\s]+", m["dm"]))
            return None if d <= 12 and d != mo else date(y, mo, d)
        words = m["dmy"] or m["mdy"]
        if words:
            y = int(re.search(r"20\d\d", words).group())
            d = int(re.search(r"\d{1,2}", words).group())
            name = re.search(rf"{MONTH}", words, re.IGNORECASE).group().rstrip(".").lower()
            return date(y, MONTHS[name], d)
    except ValueError:
        return None  # 31 February
    return None


def _sentence(text: str, m: re.Match | None) -> str | None:
    """The sentence around a match, in the source's own words."""
    if m is None:
        return None
    before = [e.end() for e in SENTENCE_END.finditer(text, max(0, m.start() - 160), m.start())]
    after = SENTENCE_END.search(text, m.end())
    start = before[-1] if before else max(0, m.start() - 160)
    return _short(text[start : after.start() if after else len(text)])


def _month_day(words: str | None) -> tuple[int, int] | None:
    if not words:
        return None
    name = re.search(MONTH, words, re.IGNORECASE).group().rstrip(".").lower()
    return MONTHS[name], int(re.search(r"\d{1,2}", words).group())


def _tidy(time: str | None) -> str | None:
    return re.sub(r"[()]", "", re.sub(r"\s+", " ", time)).strip() if time else None


def _short(quote: str, limit: int = 160) -> str:
    quote = quote.strip()
    return quote if len(quote) <= limit else quote[:limit].rstrip()
