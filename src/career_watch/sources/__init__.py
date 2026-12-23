"""Which addresses each kind of source reads, and which parser reads them."""

import json
from urllib.parse import quote

from career_watch.http import Fetcher
from career_watch.model import Opening
from career_watch.sources import boards, feeds
from career_watch.sources.feeds import ParseError

__all__ = ["PARSERS", "ParseError", "next_page", "read", "urls"]

PARSERS = {
    "greenhouse": feeds.greenhouse,
    "lever": feeds.lever,
    "ashby": feeds.ashby,
    "teamtailor": feeds.teamtailor,
    "personio": feeds.personio,
    "aisafety": boards.aisafety,
    "studentcompetitions": boards.studentcompetitions,
    "linc": boards.linc,
    "hankinvest": boards.hankinvest,
    "mlh": boards.mlh,
    "ethglobal": boards.ethglobal,
    "himalayas": boards.himalayas,
    "arbetsformedlingen": boards.arbetsformedlingen,
    "page": boards.page,
}

FIXED = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}",
    "teamtailor": "{url}/jobs.rss",
    "personio": "https://{slug}.jobs.personio.com/xml?language=en",
    "aisafety": "https://aisafety.com/api/v1/{slug}",
    # Bachelor or open to everyone; Europe or global; tech, business, maths or social sciences.
    # One filtered page: the terms forbid downloading the whole database.
    "studentcompetitions": "https://studentcompetitions.com/api/v1/competitions?per_page=50"
    "&sort=deadline&education_level%5B%5D=2&education_level%5B%5D=5&region%5B%5D=1&region%5B%5D=2"
    "&category%5B%5D=2&category%5B%5D=4&category%5B%5D=11&category%5B%5D=12",
    "linc": "https://linclund.com/category/job-and-internship-opportunities/feed/",
    "hankinvest": "https://www.hankinvest.org/blog-feed.xml",
    "mlh": "https://www.mlh.com/seasons/{slug}/events",
    "ethglobal": "https://ethglobal.com/events",
    "page": "{url}",
}
SEARCH = {
    "himalayas": "https://himalayas.app/jobs/api/search?q={q}&country=SE",
    "arbetsformedlingen": "https://jobsearch.api.jobtechdev.se/search?q={q}&region={region}&limit=100",
}


def urls(spec: dict) -> list[str]:
    if spec["type"] in SEARCH:
        pattern = SEARCH[spec["type"]]
        return [pattern.format(q=quote(q), region=spec.get("region", "")) for q in spec["search"]]
    return [FIXED[spec["type"]].format(slug=spec.get("slug", ""), url=spec.get("url", ""))]


MOST_PAGES = 10


def next_page(type_: str, url: str, text: str) -> str | None:
    """The rest of a list that comes in several pages. (Himalayas' robots.txt forbids page 2.)"""
    if type_ == "arbetsformedlingen":
        data = json.loads(text)
        first, _, offset = url.partition("&offset=")
        offset = int(offset or 0) + 100
        return f"{first}&offset={offset}" if offset < data["total"]["value"] else None
    return None


def _pages(fetcher: Fetcher, spec: dict):
    for url in urls(spec):
        for _ in range(MOST_PAGES):
            text = fetcher.get(url).text
            yield text
            url = next_page(spec["type"], url, text)
            if not url:
                break


def read(fetcher: Fetcher, spec: dict) -> list[Opening]:
    """Every opening the source lists right now, before any filtering."""
    parse, seen, found = PARSERS[spec["type"]], set(), []
    names = spec.get("rename_places", {})
    for text in _pages(fetcher, spec):
        for opening in parse(text, spec):
            same = (opening.url, opening.title, opening.deadline.day, opening.starts)
            if same in seen:
                continue  # the same ad found by two searches
            seen.add(same)
            opening.field = spec["field"]
            opening.places = [names.get(p, p) for p in opening.places]
            opening.only_my_fields = bool(spec.get("only_my_fields"))
            found.append(opening)
    return found
