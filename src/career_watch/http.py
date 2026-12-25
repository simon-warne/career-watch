"""Polite GET-only fetching: robots.txt first, a pause per host, pages cached for the day.

A 401, 403, 429 or a robots.txt "no" raises Refused. Nothing here retries around a refusal.
"""

import hashlib
import json
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from protego import Protego

USER_AGENT = "career-watch/0.1 (personal, non-commercial; low volume; reads robots.txt)"
REFUSALS = {401, 403, 407, 429, 451}


class FetchError(Exception):
    """The page could not be read. The source is logged and the run moves on."""


class Refused(FetchError):
    """The site said no (robots.txt or a refusal status). Never worked around."""


@dataclass(frozen=True)
class Page:
    url: str
    text: str
    from_cache: bool = False

    def json(self):
        try:
            return json.loads(self.text)
        except ValueError as e:
            raise FetchError(f"{self.url}: not JSON ({e})") from e


def _signals_no(robots: str) -> str | None:
    """A Content-Signal line that says no to search ("hyperlinks and short excerpts", which is what
    this tool makes) or to ai-input (a brief may read the list). Training isn't done here."""
    agents, before = ["*"], ""
    for line in robots.splitlines():
        name, _, value = line.partition("#")[0].partition(":")
        name, value = name.strip().lower(), value.strip().lower()
        if name == "user-agent":
            agents = [*agents, value] if before == "user-agent" else [value]
        before = name or before
        if name == "content-signal" and "*" in agents:
            signals = [part.replace(" ", "") for part in value.split(",")]
            if no := next((s for s in signals if s in ("search=no", "ai-input=no")), None):
                return no
    return None


class Fetcher:
    def __init__(
        self,
        cache_dir: Path | None = None,
        pause: float = 1.5,
        timeout: float = 40,
        transport: httpx.BaseTransport | None = None,
        today: date | None = None,
        sleep=time.sleep,
        clock=time.monotonic,
        fresh: bool = False,
    ):
        self.cache_dir = cache_dir
        self.fresh = fresh  # ignore pages saved earlier today (they are still written)
        self.pause = pause
        self.today = today or date.today()
        self.requests = 0
        self._sleep, self._clock = sleep, clock
        self._robots: dict[str, Protego | None] = {}
        self._last: dict[str, float] = {}
        self._delay: dict[str, float] = {}  # Crawl-delay, when robots.txt asks for one
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en, sv;q=0.8"},
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    def get(self, url: str) -> Page:
        cached = self._read_cache(url)
        if cached is not None:
            return Page(url, cached, from_cache=True)
        final = url
        for _ in range(6):  # each hop is checked against that host's robots.txt
            self._check_robots(final)
            r = self._request(final)
            if r.is_redirect:
                final = str(r.next_request.url)
                continue
            if r.status_code in REFUSALS:
                raise Refused(f"{final}: HTTP {r.status_code}")
            if r.status_code != 200:
                raise FetchError(f"{final}: HTTP {r.status_code}")
            self._write_cache(url, r.text)
            return Page(url, r.text)
        raise FetchError(f"{url}: too many redirects")

    # -- robots.txt -----------------------------------------------------------------------

    def _check_robots(self, url: str) -> None:
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._robots:
            self._robots[host] = self._load_robots(host)
        robots = self._robots[host]
        if robots is None:
            return
        if not robots.can_fetch(url, USER_AGENT):
            raise Refused(f"{url}: robots.txt says no")
        self._delay[parts.netloc] = float(robots.crawl_delay(USER_AGENT) or 0)

    def _load_robots(self, host: str) -> Protego | None:
        url = f"{host}/robots.txt"
        text = self._read_cache(url)
        if text is None:
            for _ in range(6):
                r = self._request(url)
                if not r.is_redirect:
                    break
                url = str(r.next_request.url)
            if r.status_code in (403, 429, 451) or r.status_code >= 500 or r.is_redirect:
                raise Refused(f"{url}: HTTP {r.status_code}, so no permission to read the site")
            elif r.status_code != 200:
                text = ""  # no robots.txt: nothing is disallowed (RFC 9309 §2.3.1.3)
            elif "<html" in r.text[:2000].lower():
                text = ""  # the site answers every path with its app; there is no robots.txt
            else:
                text = r.text
            self._write_cache(f"{host}/robots.txt", text)
        if signal := _signals_no(text):
            raise Refused(f"{host}/robots.txt: its content signal says {signal}")
        return Protego.parse(text) if text.strip() else None

    # -- one request at a time per host ------------------------------------------------------

    def _request(self, url: str) -> httpx.Response:
        host = urlsplit(url).netloc
        with self._guard:
            lock = self._locks.setdefault(host, threading.Lock())
        with lock:
            pause = max(self.pause, self._delay.get(host, 0))
            wait = self._last.get(host, -1e9) + pause - self._clock()
            if wait > 0:
                self._sleep(wait)
            try:
                return self._client.get(url)
            except httpx.HTTPError as e:
                raise FetchError(f"{url}: {type(e).__name__} {e}") from e
            finally:
                self.requests += 1
                self._last[host] = self._clock()

    # -- day cache ---------------------------------------------------------------------------

    def _cache_path(self, url: str) -> Path | None:
        if self.cache_dir is None:
            return None
        name = hashlib.sha256(url.encode()).hexdigest()[:24]
        return self.cache_dir / self.today.isoformat() / name

    def _read_cache(self, url: str) -> str | None:
        path = self._cache_path(url)
        return path.read_text() if path and path.exists() and not self.fresh else None

    def _write_cache(self, url: str, text: str) -> None:
        path = self._cache_path(url)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
