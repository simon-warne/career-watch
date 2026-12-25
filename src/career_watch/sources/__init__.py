"""Which addresses each kind of source reads, and which parser reads them."""

import importlib.util
import json
from datetime import date
from pathlib import Path
from urllib.parse import quote

from career_watch.http import Fetcher
from career_watch.model import Opening
from career_watch.sources import boards, events, feeds
from career_watch.sources.feeds import ParseError
from career_watch.text import has_word, host

__all__ = ["PARSERS", "ParseError", "next_page", "own_parsers", "read", "urls"]

PARSERS = {
    "greenhouse": feeds.greenhouse,
    "lever": feeds.lever,
    "lever_eu": feeds.lever,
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
    "devevents": events.devevents,
    "aisweden": events.aisweden,
    "teasers": events.teasers,
    "vevents": events.vevents,
    "apart": events.apart,
    "internradar": boards.internradar,
    "veleta": boards.veleta,
    "svingenjorer": events.svingenjorer,
    "iva": events.iva,
    "soderberg": feeds.soderberg,
    "ical": events.ical,
    "lablab": events.lablab,
}


def own_parsers(path: Path) -> dict:
    """The PARSERS in my_parsers.py, for sources of your own in my.yaml. No such file: none."""
    if not path.exists():
        return {}
    spec = importlib.util.spec_from_file_location("my_parsers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if taken := {*module.PARSERS} & {*PARSERS}:
        raise ValueError(f"{path}: already the name of a parser: {', '.join(sorted(taken))}")
    return module.PARSERS


PARSERS |= own_parsers(Path(__file__).resolve().parents[3] / "my_parsers.py")

FIXED = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "lever_eu": "https://api.eu.lever.co/v0/postings/{slug}?mode=json",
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
    "devevents": "https://dev.events/{slug}",
    "aisweden": "https://www.ai.se/en/events",
    "teasers": "{url}",
    "vevents": "{url}",
    "apart": "https://www.apartresearch.com/sprints",
    "internradar": "https://internradar.eu/open-roles.json",
    "veleta": "https://veletafinance.com/data/internships.json",
    "svingenjorer": "https://www.sverigesingenjorer.se/kalendarium/",
    "iva": "https://www.iva.se/det-iva-gor/evenemang/",
    "soderberg": "https://www.soderbergpartners.se/karriar/lediga-tjanster/",
    "lablab": "https://lablab.ai/ai-hackathons",
}
SEARCH = {
    "himalayas": "https://himalayas.app/jobs/api/search?q={q}&country=SE",
    "arbetsformedlingen": "https://jobsearch.api.jobtechdev.se/search?q={q}&region={region}&limit=100",
}


def urls(spec: dict) -> list[str]:
    if spec["type"] in SEARCH:
        pattern = SEARCH[spec["type"]]
        return [pattern.format(q=quote(q), region=spec.get("region", "")) for q in spec["search"]]
    url = spec.get("url", "").replace("{today}", date.today().isoformat())
    return [FIXED.get(spec["type"], "{url}").format(slug=spec.get("slug", ""), url=url)]


MOST_PAGES = 10


def next_page(type_: str, url: str, text: str) -> str | None:
    """The rest of a list that comes in several pages. (Himalayas' robots.txt forbids page 2.)"""
    if type_ == "arbetsformedlingen":
        data = json.loads(text)
        first, _, offset = url.partition("&offset=")
        offset = int(offset or 0) + 100
        return f"{first}&offset={offset}" if offset < data["total"]["value"] else None
    if type_ == "teasers":
        return events.next_teasers(url, text)
    return None


def _pages(fetcher: Fetcher, spec: dict):
    for url in urls(spec):
        for _ in range(spec.get("pages", MOST_PAGES)):
            text = fetcher.get(url).text
            yield text
            url = next_page(spec["type"], url, text)
            if not url:
                break


def _for_others(o: Opening, skip: list[str]) -> bool:
    """By its label, its title or its address ("/alumni/"). A description may name alumni too."""
    folders = [word for word in skip if word.startswith("/")]
    words = [word for word in skip if word not in folders]
    return bool(has_word(f"{o.label}\n{o.title}", words)) or any(f in o.url for f in folders)


def _on(site: str, sites: list[str]) -> bool:
    """jobs.example.com is on example.com, but notexample.com isn't."""
    return any(site == x or site.endswith(f".{x}") for x in sites)


def _why_not(o: Opening, spec: dict) -> str:
    """What config.yaml says about this source. `not_from`: sites that have said no themselves, so
    a list that copies their ads is no way around it. `about`: the words a title needs one of."""
    if _for_others(o, spec.get("skip", [])):
        return "not open to you"
    if _on(host(o.url), spec.get("not_from", [])):
        return "on a site that's ruled out"
    if "about" in spec and not has_word(o.title, spec["about"]):
        return "not about your subjects"
    return ""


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
            opening.skip = opening.skip or _why_not(opening, spec)
            opening.field = spec["field"]
            opening.places = [names.get(p, p) for p in opening.places]
            opening.only_my_fields = bool(spec.get("only_my_fields"))
            found.append(opening)
    return found
