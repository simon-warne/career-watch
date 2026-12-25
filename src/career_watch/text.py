"""Turn HTML into readable text, and names into something that can be compared."""

import html
import re
import unicodedata
from urllib.parse import parse_qsl, urlsplit

from bs4 import BeautifulSoup

BLOCKS = {"p", "li", "br", "div", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "section"}


def html_to_text(markup: str) -> str:
    """Visible text, one line per block. Greenhouse sends its HTML escaped, so unescape first."""
    if "&lt;" in markup and "<" not in markup:
        markup = html.unescape(markup)
    soup = BeautifulSoup(markup, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    for tag in soup.find_all(BLOCKS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    return clean(soup.get_text())


def clean(text: str) -> str:
    text = text.replace("\xa0", " ").replace("\u200b", "")
    lines = (re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def slug(text: str) -> str:
    """Lowercase letters and digits only, accents removed: 'Sørling & Co.' -> 'sorling co'."""
    text = unicodedata.normalize("NFKD", text.lower().replace("ø", "o").replace("æ", "ae"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def has_word(text: str, words: list[str]) -> str | None:
    """The first of `words` found in `text` as a whole word (or phrase), else None.

    A trailing * matches any ending: 'praktik*' finds 'praktikant'. A leading * any beginning, and
    one between spaces any word.
    """
    text = text.replace("’", "'")
    for word in words:
        if _pattern(word).search(text):
            return word
    return None


_cache: dict[str, re.Pattern] = {}


def _pattern(word: str) -> re.Pattern:
    if word not in _cache:
        body = (
            re.escape(word.strip("*")).replace(r"\ \*\ ", r"\s+\w+\s+").replace(r"\ ", r"[\s\-]+")
        )
        end = r"\w*" if word.endswith("*") else r"(?!\w)"
        start = r"\w*" if word.startswith("*") else ""
        _cache[word] = re.compile(rf"(?<!\w){start}{body}{end}", re.IGNORECASE)
    return _cache[word]


UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
# Parts of an address that only say where the visitor came from.
TRACKING = re.compile(
    r"utm_|(?:ref|referrer|source|src|gh_src|lever-source|promotion|trk|fbclid|gclid)$", re.I
)


def host(url: str) -> str:
    try:
        return urlsplit(url).netloc.lower().removeprefix("www.")
    except ValueError:  # a malformed address in somebody's ad
        return ""


def url_key(url: str) -> str | None:
    """The same for every spelling of one listing's address; None for a bare homepage."""
    site = host(url)
    if not site:
        return None
    parts = urlsplit(url)
    path, query = parts.path.rstrip("/"), dict(parse_qsl(parts.query))
    if "gh_jid" in query:
        return f"greenhouse:{query['gh_jid']}"
    if "greenhouse.io" in site and (m := re.search(r"/jobs/(\d+)", path)):
        return f"greenhouse:{m[1]}"
    if m := UUID.search(path):
        return m[0].lower()
    if m := re.search(r"/jobs/(\d+)", path):
        return f"{site}/jobs/{m[1]}"  # Teamtailor: the words after the number may change
    own = "&".join(f"{k}={v}" for k, v in sorted(query.items()) if not TRACKING.match(k))
    return f"{site}{path}{'?' + own if own else ''}" if path else None
