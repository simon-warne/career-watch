"""Company job feeds: Greenhouse, Lever, Ashby, Teamtailor and Personio, and one company's page.

Each parse function takes the feed's text and returns every published job in it.
"""

import json
import re
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime

from career_watch.deadlines import DATE, Deadline, date_of, find_deadline, from_field, with_time
from career_watch.model import Opening
from career_watch.text import clean, html_to_text


class ParseError(Exception):
    """The page no longer looks the way the parser expects."""


def load(text: str):
    try:
        return json.loads(text)
    except ValueError as e:
        raise ParseError(f"not JSON: {e}") from e


def pick(data, key: str):
    if not isinstance(data, dict) or key not in data:
        raise ParseError(f"no '{key}' in the feed")
    return data[key]


def day(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def split_places(places: list[str | None]) -> list[str]:
    """'London, UK; New York, NY | Remote' is three places."""
    parts = (part.strip() for p in places if p for part in re.split(r"[;|]", p))
    return list(dict.fromkeys(re.sub(r"\s+", " ", part) for part in parts if part))


def deadline(text: str, field_name: str = "", value: str | None = None) -> Deadline:
    """The feed's own deadline field if filled in, otherwise what the text says."""
    stated = from_field(field_name, value)
    return with_time(stated, text) if stated.status == "date" else find_deadline(text)


# What some companies write where the city should be. The office says where it is.
NOT_A_PLACE = {"in-office", "hybrid", "on-site", "onsite", "distributed"}


def greenhouse(text: str, spec: dict) -> list[Opening]:
    jobs = []
    for job in pick(load(text), "jobs"):
        body = html_to_text(job.get("content") or "")
        offices = [o.get("location") or o.get("name") for o in job.get("offices") or []]
        place = (job.get("location") or {}).get("name")
        if (place or "").lower() in NOT_A_PLACE:
            place = None
        jobs.append(
            Opening(
                title=clean(job["title"]),
                org=spec["name"],
                url=job["absolute_url"],
                source=spec["name"],
                text=body,
                places=split_places([place] if place else offices),
                deadline=deadline(body, "application_deadline", job.get("application_deadline")),
                posted=day(job.get("first_published")),
            )
        )
    return jobs


def lever(text: str, spec: dict) -> list[Opening]:
    data = load(text)
    if not isinstance(data, list):
        raise ParseError("expected a list of postings")
    jobs = []
    for job in data:
        about = job.get("categories") or {}
        parts = [job.get("descriptionPlain") or ""]
        parts += [f"{x['text']}\n{html_to_text(x['content'])}" for x in job.get("lists") or []]
        parts.append(job.get("additionalPlain") or "")
        body = clean("\n".join(parts))
        created = job.get("createdAt")
        jobs.append(
            Opening(
                title=clean(job["text"]),
                org=spec["name"],
                url=job["hostedUrl"],
                source=spec["name"],
                text=body,
                places=split_places(about.get("allLocations") or [about.get("location")]),
                remote=job.get("workplaceType") == "remote",
                deadline=find_deadline(body),
                hours=_hours(about.get("commitment")),
                posted=datetime.fromtimestamp(created / 1000, UTC).date() if created else None,
            )
        )
    return jobs


def ashby(text: str, spec: dict) -> list[Opening]:
    jobs = []
    for job in pick(load(text), "jobs"):
        if job.get("isListed") is False:
            continue
        body = clean(job.get("descriptionPlain") or html_to_text(job.get("descriptionHtml") or ""))
        places = [job.get("location")] + [
            p.get("location") for p in job.get("secondaryLocations") or []
        ]
        jobs.append(
            Opening(
                title=clean(job["title"]),
                org=spec["name"],
                url=job["jobUrl"],
                source=spec["name"],
                text=body,
                places=split_places(places),
                # "isRemote" is also true for hybrid jobs
                remote=bool(job.get("isRemote")) and job.get("workplaceType") in (None, "Remote"),
                deadline=find_deadline(body),
                hours=_hours(job.get("employmentType")),
                posted=day(job.get("publishedAt")),
            )
        )
    return jobs


def teamtailor(text: str, spec: dict) -> list[Opening]:
    jobs = []
    for item in rss_items(text):
        body = html_to_text(item.get("description", ""))
        jobs.append(
            Opening(
                title=clean(item["title"]),
                org=spec["name"],
                url=item["link"],
                source=spec["name"],
                text=body,
                places=item["places"],
                remote=item.get("remoteStatus") == "fully",
                deadline=find_deadline(body),
                posted=item["posted"],
            )
        )
    return jobs


def personio(text: str, spec: dict) -> list[Opening]:
    root = _xml(text, "workzag-jobs")
    jobs = []
    for job in root.iter("position"):
        get = {_tag(child): (child.text or "").strip() for child in job}
        parts = [
            f"{part.findtext('name') or ''}\n{html_to_text(part.findtext('value') or '')}"
            for part in job.iter("jobDescription")
        ]
        body = clean("\n".join(parts))
        offices = [get.get("office")] + [x.text for x in job.iter("additionalOffice")]
        kinds = {"intern": "internship", "working_student": "part_time"}
        jobs.append(
            Opening(
                title=clean(get["name"]),
                org=spec["name"],
                url=f"https://{spec['slug']}.jobs.personio.com/job/{get['id']}",
                source=spec["name"],
                text=body,
                places=split_places(offices),
                deadline=find_deadline(body),
                kind=kinds.get(get.get("employmentType", "")),
                hours=_hours(get.get("schedule")),
                posted=day(get.get("createdAt")),
            )
        )
    return jobs


def soderberg(text: str, spec: dict) -> list[Opening]:
    """The page holds its list of jobs as JSON inside a string in a script."""
    start = re.search(r"window\.__PRELOADED_STATE__\s*=\s*", text)
    if not start:
        raise ParseError("no list of jobs in the page")
    try:
        state, _ = json.JSONDecoder().raw_decode(text, start.end())
    except ValueError as e:
        raise ParseError(f"the list of jobs can't be read ({e})") from e
    jobs = []
    for job in pick(pick(pick(load(state), "pageContent"), "openPositionsListing"), "items"):
        where = [(x.get("city"), x.get("country")) for x in job.get("locations") or []]
        jobs.append(
            Opening(
                title=clean(job["heading"]),
                org=spec["name"],
                url=job["url"],
                source=spec["name"],
                text=clean(job.get("description") or ""),
                places=split_places([", ".join(p for p in place if p) for place in where]),
                deadline=_written_day("lastApplicationDate", job.get("lastApplicationDate")),
            )
        )
    return jobs


def _written_day(name: str, value: str | None) -> Deadline:
    """A field with a date in words: "15 jan. 2027"."""
    if not value:
        return Deadline()
    m = re.fullmatch(DATE, value.strip(), re.IGNORECASE)
    if day := date_of(m) if m else None:
        return Deadline("date", day, quote=f"{name}: {value}")
    return Deadline(note=f'{name} is "{value}"')


def _xml(text: str, root_tag: str) -> ET.Element:
    if re.search(r"<!DOCTYPE|<!ENTITY", text[:2000]):
        raise ParseError("not an XML feed")
    try:
        root = ET.fromstring(text.strip().encode())
    except ET.ParseError as e:
        raise ParseError(f"not an XML feed: {e}") from e
    if _tag(root) != root_tag:
        raise ParseError(f"not the feed we know: starts with <{_tag(root)}>")
    return root


def rss_items(text: str) -> list[dict]:
    """RSS items as dicts of their simple tags, plus `posted`, `places` and `categories`."""
    root = _xml(text, "rss")
    if root.find("channel") is None:
        raise ParseError("not an RSS feed: no channel")
    items = []
    for node in root.iter("item"):
        item = {_tag(child): (child.text or "").strip() for child in node}
        item["categories"] = [c.text or "" for c in node if _tag(c) == "category"]
        places = [loc for loc in node.iter() if _tag(loc) == "location"]
        item["places"] = [", ".join(_address(loc)) for loc in places if _address(loc)]
        try:
            item["posted"] = parsedate_to_datetime(item["pubDate"]).date()
        except KeyError, ValueError:
            item["posted"] = None
        items.append(item)
    return items


def _tag(node: ET.Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _address(loc: ET.Element) -> list[str]:
    parts = {_tag(x): (x.text or "").strip() for x in loc}
    city = parts.get("city") or parts.get("name")
    return [p for p in (city, parts.get("country")) if p]


def _hours(value: str | None) -> str | None:
    value = (value or "").lower().replace("-", "").replace(" ", "")
    if "parttime" in value:
        return "part_time"
    return "full_time" if "fulltime" in value else None
