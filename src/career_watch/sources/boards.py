"""Boards and open data that list several organisers' openings, and single programme pages."""

import html
import json
import re
from dataclasses import replace
from datetime import UTC, date, datetime

from career_watch.deadlines import (
    UNKNOWN,
    Deadline,
    date_before,
    find_deadline,
    from_field,
)
from career_watch.model import Opening
from career_watch.sources.feeds import ParseError, day, deadline, load, pick, rss_items
from career_watch.text import clean, html_to_text

ENTRY = re.compile(r"entry|multiple", re.IGNORECASE)


def aisafety(text: str, spec: dict) -> list[Opening]:
    return [_aisafety_one(x, spec) for x in pick(load(text), "data") if _aisafety_live(x, spec)]


def _aisafety_live(x: dict, spec: dict) -> bool:
    if spec["slug"] == "jobs":
        level = x.get("minimumExperience") or ""
        return not level or bool(ENTRY.search(level))
    if spec["slug"] == "training" and "applicationStatus" not in x:
        return False  # a general description of the programme, not a round you can apply to
    if "only" in spec and not {*spec["only"]} & {*(x.get("type") or [])}:
        return False
    return x.get("applicationStatus") != "Closed" or bool(x.get("notYetOpen"))


def _aisafety_one(x: dict, spec: dict) -> Opening:
    if x.get("notYetOpen"):
        due = Deadline("not_open", quote="notYetOpen: true")
    else:
        due = from_field("applicationsClose", x.get("applicationsClose"))
    mode = (x.get("mode") or x.get("workLocation") or "").lower()
    places = x.get("locations") or [p for p in re.split(r"\s*&\s*", x.get("location") or "") if p]
    kinds = {t.lower() for t in x.get("type") or []}
    kind = None
    if spec["slug"] == "training":
        kind = "programme"
    elif spec["slug"] == "events":
        named = {"hackathon", "competition"} & kinds
        kind = named.pop() if named else "event"
    else:  # "Research Fellow", part-time, is a part-time job and not a programme
        role = (x.get("roleType") or "").lower()
        kind = "internship" if "intern" in role else "part_time" if "part" in role else None
    approx = x.get("startDateApprox")  # "in June 2027": the exact dates are then placeholders
    facts = [x.get("description"), x.get("timeCommitment"), x.get("lengthBucket"), x.get("stipend")]
    if approx:
        facts.append(f"Starts {approx}")
    commitment = x.get("timeCommitment") or x.get("roleType") or ""
    return Opening(
        title=clean(x["name"]),
        org=clean(x.get("organization") or x.get("host") or "") or organiser(facts[0] or ""),
        url=x["url"],
        source=spec["name"],
        text=clean("\n".join(f for f in facts if f)),
        places=[p for p in places if p.lower() != "online"],
        remote="online" in mode
        or "remote" in mode
        or "online" in (x.get("location") or "").lower(),
        deadline=due,
        kind=kind,
        hours=_commitment(commitment),
        starts=None if approx else day(x.get("startDate")),
        ends=None if approx else day(x.get("endDate")),
        posted=day(x.get("dateAdded") or x.get("datePublished")),
        funded=x.get("stipend") in ("Stipend included", "Expenses covered"),
        entry_bar=x.get("entryBar"),
        levels=[x["requiredDegree"]] if x.get("requiredDegree") else [],
        board=True,
    )


def _commitment(value: str) -> str | None:
    value = value.lower()
    if "part" in value:
        return "part_time"
    return "full_time" if "full" in value or "intern" in value else None


def studentcompetitions(text: str, spec: dict) -> list[Opening]:
    out = []
    for x in pick(load(text), "data"):
        regions = [r["name"] for r in x.get("regions") or []]
        topics = [c["name"] for c in x.get("categories") or []]
        everywhere = "Global" in regions
        facts = [", ".join(topics), x.get("prize_summary"), ", ".join(regions)]
        out.append(
            Opening(
                title=clean(x["title"]),
                org=clean(x.get("organizer_name") or ""),
                url=f"https://studentcompetitions.com/competitions/{x['slug']}",
                source=spec["name"],
                text=clean("\n".join(f for f in facts if f)),
                places=[] if everywhere else regions,
                remote=everywhere,
                deadline=from_field("competition_deadline", x.get("competition_deadline")),
                kind="competition",
                posted=day(x.get("published_at")),
                levels=[e["name"] for e in x.get("education_levels") or []],
                more_urls=[x["competition_url"]] if x.get("competition_url") else [],
                board=True,
            )
        )
    return out


def linc(text: str, spec: dict) -> list[Opening]:
    """Titles look like 'Investment Internship – Autumn 2027 | Axcel, Stockholm'."""
    out = []
    for item in rss_items(text):
        title = clean(html.unescape(item["title"]))
        name, _, rest = title.rpartition(" | ")
        org, _, place = rest.partition(", ")
        when = re.search(r"\s+(?:H[12]|Spring|Summer|Autumn|Fall|Winter|20\d\d)\b.*$", place)
        if when:  # "Bridgepoint, Stockholm H1 & H2 2027"
            place, name = place[: when.start()], f"{name}, {when[0].strip()}"
        body = html_to_text(item.get("encoded") or item.get("description") or "")
        out.append(
            Opening(
                title=name or title,
                org=org if name else "",
                url=item["link"],
                source=spec["name"],
                text=body,
                places=[place] if name and place else [],
                deadline=find_deadline(body),
                posted=item["posted"],
                board=True,
            )
        )
    return out


def hankinvest(text: str, spec: dict) -> list[Opening]:
    """Titles look like 'KPMG – Women in Deal Advisory', with the deadline in the description."""
    out = []
    for item in rss_items(text):
        title = clean(html.unescape(item["title"]))
        org, dash, name = title.partition(" – ")
        body = html_to_text(item.get("description") or "")
        place = re.search(r"\((Helsinki|Espoo|Stockholm|Copenhagen|Oslo|London)\)\s*$", title)
        out.append(
            Opening(
                title=name if dash else title,
                org=org if dash else "",
                url=item["link"],
                source=spec["name"],
                text=body,
                places=[place[1]] if place else [],
                deadline=find_deadline(body),
                kind="event" if "Events" in item["categories"] else None,
                starts=_event_date(body),
                posted=item["posted"],
                board=True,
            )
        )
    return out


def _event_date(body: str) -> date | None:
    m = re.search(r"Event date:\s*(\d{1,2})\.(\d{1,2})\.(20\d\d)", body)
    try:
        return date(int(m[3]), int(m[2]), int(m[1])) if m else None
    except ValueError:
        return None


def mlh(text: str, spec: dict) -> list[Opening]:
    m = re.search(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', text, re.DOTALL)
    if not m:
        raise ParseError("no event data in the page")
    out = []
    for x in pick(pick(load(m[1]), "props"), "upcomingEvents"):
        where = x.get("venueAddress") or {}
        place = ", ".join(p for p in (where.get("city"), where.get("country")) if p)
        online = x.get("formatType") != "physical"
        region = {"AMER": "America", "APAC": "Asia", "EMEA": "EMEA"}.get(x.get("region"))
        out.append(
            Opening(
                title=clean(x["name"]),
                org="Major League Hacking",
                url=x.get("websiteUrl") or f"https://www.mlh.com{x['url']}",
                source=spec["name"],
                text=x.get("formatLabel") or "",
                places=[] if online else [p for p in (f"{place}, {region}" if place else region,)],
                remote=online,
                deadline=UNKNOWN,
                kind="hackathon",
                starts=day(x.get("startsAt")),
                ends=day(x.get("endsAt")),
                board=True,
            )
        )
    return out


def ethglobal(text: str, spec: dict) -> list[Opening]:
    """The page carries its events as escaped JSON inside a script."""
    plain = text.replace('\\"', '"')
    start = plain.find('"events":[{')
    if start < 0:
        raise ParseError("no event data in the page")
    events, _ = json.JSONDecoder().raw_decode(plain[start + len('"events":') :])
    out = []
    for x in events:
        if x.get("status") not in ("future", "active") or x.get("type") != "hackathon":
            continue
        city = x.get("city") or {}
        country = city.get("country") or {}
        place = ", ".join(p for p in (city.get("name"), country.get("name")) if p)
        listed = (x.get("signupDeadline") or "")[:10]
        note = f"the site's data has sign-up until {listed}, but the page doesn't say so"
        out.append(
            Opening(
                title=clean(x["name"]),
                org="ETHGlobal",
                url=f"https://ethglobal.com/events/{x['slug']}",
                source=spec["name"],
                places=[place] if place else [],
                remote=x.get("medium") == "virtual",
                deadline=Deadline(note=note if listed else None),
                kind="hackathon",
                starts=day(x.get("startTime")),
                ends=day(x.get("endTime")),
                board=True,
            )
        )
    return out


def himalayas(text: str, spec: dict) -> list[Opening]:
    """Remote jobs open to people in Sweden. The board's own expiryDate is not a deadline."""
    out = []
    for x in pick(load(text), "jobs"):
        allowed = x.get("locationRestrictions") or []
        if allowed and "Sweden" not in allowed:
            continue
        body = html_to_text(x.get("description") or "")
        posted = x.get("pubDate")
        out.append(
            Opening(
                title=clean(x["title"]),
                org=clean(x["companyName"]),
                url=x["guid"],
                source=spec["name"],
                text=body,
                remote=True,
                deadline=find_deadline(body),
                hours=_commitment(x.get("employmentType") or ""),
                posted=datetime.fromtimestamp(posted, UTC).date() if posted else None,
                board=True,
            )
        )
    return out


def arbetsformedlingen(text: str, spec: dict) -> list[Opening]:
    out = []
    for x in pick(load(text), "hits"):
        where = x.get("workplace_address") or {}
        place = ", ".join(p for p in (where.get("municipality"), where.get("country")) if p)
        body = clean((x.get("description") or {}).get("text") or "")
        hours = ((x.get("working_hours_type") or {}).get("label") or "").lower()
        own = (x.get("application_details") or {}).get("url")
        out.append(
            Opening(
                title=clean(x["headline"]),
                org=clean((x.get("employer") or {}).get("name") or ""),
                url=x["webpage_url"],
                source=spec["name"],
                text=body,
                places=[place] if place else [],
                deadline=deadline(body, "application_deadline", x.get("application_deadline")),
                hours={"deltid": "part_time", "heltid": "full_time"}.get(hours),
                posted=day(x.get("publication_date")),
                more_urls=[own] if own else [],
                board=True,
            )
        )
    return out


def _boards_date(value: str | None, spec: dict, more: str = "") -> Deadline:
    """A closing date that a list has copied from the organiser, and may have wrong."""
    due = from_field("closes", value)
    note = f"{spec['name']}'s date, so check it on the organiser's page{more}"
    return replace(due, note=note) if due.day else due


def internradar(text: str, spec: dict) -> list[Opening]:
    """Titles without descriptions. `only`: its types. Its own word on work rights and clearance is
    put in the text, where the rules for ads abroad look."""
    out, rows = [], pick(load(text), "roles")
    if rows and not {x["type"] for x in rows} & {*spec["only"]}:
        raise ParseError(f"no {' or '.join(spec['only'])} among the types")
    for x in rows:
        if x["type"] not in spec["only"]:
            continue
        says = [
            x.get("pay"),
            x.get("needsWorkRights") and "You must already have the right to work there",
            x.get("needsClearance") and "Security clearance required",
        ]
        opens, status = x.get("opens"), x["status"]
        later = f"; opens {opens}" if opens and status == "soon" else ""
        due = _boards_date(x.get("closes"), spec, later)
        if due.status == "unknown" and status == "soon":
            due = Deadline(
                "not_open", quote="status: soon" + (f", opens: {opens}" if opens else "")
            )
        elif due.status == "unknown" and status == "rolling":
            due = Deadline("rolling", quote="status: rolling")
        out.append(
            Opening(
                title=clean(x["title"]),
                org=clean(x["company"]),
                url=x["posting"],
                source=spec["name"],
                text=clean("\n".join(said for said in says if said)),
                places=[f"{x['city']}, {x['countryName']}"],
                deadline=due,
                kind="internship" if x["type"] == "Internship" else None,
                posted=day(x.get("posted") or x.get("added")),
                title_only=True,
                board=True,
                links=[(spec["name"], x["rolePage"])],
            )
        )
    return out


VELETA_KINDS = {"Spring week": "spring_week", "Summer internship": "internship"}


def veleta(text: str, spec: dict) -> list[Opening]:
    """Programmes in the UK that are open now. The coming ones have only estimated dates."""
    rows = pick(load(text), "programmes")
    if rows and not {x["status"] for x in rows} & {"Open", "Closed", "Opening soon"}:
        raise ParseError("no status that we know")
    out = []
    for x in rows:
        if x["status"] != "Open":
            continue
        out.append(
            Opening(
                title=clean(x["programme"]),
                org=clean(x["firm"]),
                url=x["apply_link"],
                source=spec["name"],
                text=f"Eligibility: {clean(x['eligibility'])}" if x.get("eligibility") else "",
                places=["United Kingdom"],
                deadline=_boards_date(x.get("closes"), spec),
                kind=VELETA_KINDS.get(x["type"]),
                posted=None if x.get("opens_is_estimate") else day(x.get("opens")),
                title_only=True,
                board=True,
                links=[(spec["name"], x["page"])],  # its terms ask for a link back
            )
        )
    return out


def page(text: str, spec: dict) -> list[Opening]:
    """A programme page: each item is the text between two phrases named in config.yaml.

    `not_open_if`: a phrase that means applications haven't opened. `date_before`: the words that
    follow the date in a timeline ("28 Feb 2027 Application deadline"). `read_by_hand`: a deadline
    a person read on a page this tool doesn't visit; the address and the day are shown with it.
    `note`: anything else the page says about the deadline.
    """
    body = html_to_text(text)
    flat = re.sub(r"\s+", " ", body)
    out = []
    for item in spec["items"]:
        start = flat.find(item["from"])
        if start < 0:
            raise ParseError(f'the page no longer says "{item["from"]}"')
        end = flat.find(item["to"], start + len(item["from"]))
        if end < 0:
            raise ParseError(f'the page no longer says "{item["to"]}"')
        part = flat[start:end]
        out.append(
            Opening(
                title=item["title"],
                org=spec["org"],
                url=spec["url"],
                source=spec["name"],
                text=part,
                places=[p for p in [item.get("place", spec.get("place"))] if p],
                deadline=replace(_page_deadline(part, item), **_note(item)),
                kind=item["kind"],
                hours=item.get("hours"),
                remote=item.get("remote", False),
                starts=item.get("starts"),
                ends=item.get("ends"),
            )
        )
    return out


def _note(item: dict) -> dict:
    return {"note": item["note"]} if "note" in item else {}


def _page_deadline(part: str, item: dict) -> Deadline:
    if (words := item.get("not_open_if")) and words in part:
        return Deadline("not_open", quote=words)
    if words := item.get("date_before"):
        return date_before(part, words)
    found = find_deadline(part)
    if found.status == "unknown" and (hand := item.get("read_by_hand")):
        note = f"read by hand on {hand['read']} at {hand['url']}"
        return Deadline("date", hand["day"], hand.get("time"), hand["quote"], note)
    return found


CAP = r"(?:[A-Z][\w.'’-]*|AI)"
# "for" and "of" belong to the name only after such a word: "Institute for Law & AI", but
# "EuroMedAI for early-career researchers".
KNOWN_START = r"(?:Institute|Centre|Center|Lab|Labs|Advocates|Interface|Foundation|Society|School)"
ORGANISER = re.compile(
    rf"\b(?:[Pp]rogram(?:me)?|[Ff]ellowship|[Cc]ourse|[Rr]un)(?:\s+in\s+{CAP})?\s+(?:by|from)\s+"
    rf"(?:the\s+)?(?P<name>{CAP}(?:\s+(?:{CAP}|&|de\s+la|(?<=Institute\s)for|and(?=\s+{CAP})|"
    rf"(?:for|of)(?:\s+the)?(?=\s+{CAP})))*)"
)


def organiser(text: str) -> str:
    """The name in "Program by the Centre for Effective Altruism (CEA) helping …", if any."""
    if not (m := ORGANISER.search(text)):
        return ""
    words, kept = m["name"].split(), []
    for word in words:
        if word in ("for", "of") and not any(re.fullmatch(KNOWN_START, w) for w in kept):
            break
        kept.append(word)
    while kept and kept[-1] in ("for", "of", "the", "and", "&"):
        kept.pop()
    return " ".join(kept)
