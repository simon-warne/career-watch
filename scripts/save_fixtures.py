"""Save real pages as test fixtures: uv run python scripts/save_fixtures.py [cache dir]

Feeds with hundreds of jobs are cut to a subset of unchanged records: every title that hints at
students, plus the first few others. Recruiters' contact details are left out. Pages over 300 kB
are gzipped.
"""

import gzip
import json
import re
import sys
from pathlib import Path

from career_watch.http import Fetcher, FetchError

OUT = Path(__file__).parent.parent / "tests" / "fixtures"
STUDENT = re.compile(
    r"\b(intern|internship|praktik\w*|student|fellow\w*|graduate|part[- ]time|trainee|"
    r"founder\W?s)\b",
    re.IGNORECASE,
)
AF = "https://jobsearch.api.jobtechdev.se/search?q=praktik%20startup&region=CifL_Rzy_Mku&limit=20"
SETS = {
    "greenhouse-imc.json": "https://boards-api.greenhouse.io/v1/boards/imc/jobs?content=true",
    "greenhouse-anthropic.json": "https://boards-api.greenhouse.io/v1/boards/anthropic/jobs?content=true",
    "ashby-parloa.json": "https://api.ashbyhq.com/posting-api/job-board/parloa",
    "ashby-sierra.json": "https://api.ashbyhq.com/posting-api/job-board/sierra",
    "lever-palantir.json": "https://api.lever.co/v0/postings/palantir?mode=json",
    "teamtailor-monterro.rss": "https://careers.monterro.com/jobs.rss",
    "teamtailor-karma.rss": "https://karma.teamtailor.com/jobs.rss",
    "aisafety-training.json": "https://aisafety.com/api/v1/training",
    "aisafety-events.json": "https://aisafety.com/api/v1/events",
    "aisafety-jobs.json": "https://aisafety.com/api/v1/jobs",
    "studentcompetitions.json": "https://studentcompetitions.com/api/v1/competitions?per_page=50&sort=deadline"
    "&education_level%5B%5D=2&education_level%5B%5D=5&region%5B%5D=1&region%5B%5D=2&category%5B%5D=2&cate"
    "gory%5B%5D=4&category%5B%5D=11&category%5B%5D=12",
    "linc.rss": "https://linclund.com/category/job-and-internship-opportunities/feed/",
    "hankinvest.xml": "https://www.hankinvest.org/blog-feed.xml",
    "mlh.html": "https://www.mlh.com/seasons/2027/events",
    "ethglobal.html": "https://ethglobal.com/events",
    "himalayas.json": "https://himalayas.app/jobs/api/search?q=intern&country=SE",
    "arbetsformedlingen.json": AF,
    "bcg-sweden.html": "https://careers.bcg.com/global/en/locations/sweden",
    "starthack.html": "https://www.startglobal.org/start-hack",
    "buildarena.html": "https://techarena.se/events/techarena-2027/build-arena",
    "hacknation.html": "https://hack-nation.ai/",
    "makeathon.html": "https://makeathon.tum-ai.com/",
    "ellipsis.html": "https://ellipsis-venture.com/scout",
    "schroders.html": "https://www.schroders.com/en/global/individual/careers/spring-insight-programme/",
    "personio-norvestor.xml": "https://norvestor.jobs.personio.com/xml",
    "maribor.html": "https://konferenca.fov.um.si/en/about-conference/student-case-study-competition-2027/",
}
TITLES = ("title", "text", "name", "headline", "jobTitle")


def cut(records: list[dict], extra: int = 3, most: int = 25) -> list[dict]:
    def title(r):
        return next((str(r[k]) for k in TITLES if r.get(k)), "")

    hits = [r for r in records if STUDENT.search(title(r))][:most]
    others = [r for r in records if not STUDENT.search(title(r))][:extra]
    return hits + others


def trim(name: str, text: str) -> str:
    if name.endswith(".html") and not name.startswith(("mlh", "ethglobal")):
        # Only the visible text is read. The scripts hold the site's own API keys.
        return re.sub(r"<(script|style|noscript)\b.*?</\1>|<!--.*?-->", "", text, flags=re.S | re.I)
    if not name.endswith(".json"):
        return text
    data = json.loads(text)
    if name.startswith(
        ("aisafety-training", "aisafety-events", "studentcompetitions", "himalayas")
    ):
        return text
    if isinstance(data, list):
        data = cut(data)
    else:
        key = next(k for k in ("jobs", "hits", "data") if k in data)
        data[key] = data[key] if key == "hits" else cut(data[key])
        for record in data[key]:
            record.pop("application_contacts", None)
            record.pop("employer_contacts", None)
    return json.dumps(data, ensure_ascii=False, indent=1)


def main() -> None:
    fetcher = Fetcher(cache_dir=Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    OUT.mkdir(parents=True, exist_ok=True)
    for name, url in SETS.items():
        try:
            text = trim(name, fetcher.get(url).text)
        except FetchError as e:
            print("failed", name, e)
            continue
        text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "someone@example.com", text)
        text = re.sub(r"\+\d[\d \-()]{7,}\d", "+00 000 00 00", text)
        path, data = OUT / name, text.encode()
        if len(data) > 300_000:
            path, data = OUT / f"{name}.gz", gzip.compress(data, mtime=0)
        path.write_bytes(data)
        print(f"{path.name:36} {len(data) // 1024:5} kB")


if __name__ == "__main__":
    main()
