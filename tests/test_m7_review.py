"""What the review of M7 found (24 December 2026)."""

import copy
import re
from datetime import date

import httpx
import pytest

from career_watch import run
from career_watch.config import load_config
from career_watch.fit import Left, Match, judge
from career_watch.http import Fetcher, Refused
from career_watch.model import Opening
from career_watch.page import SourceStatus
from career_watch.sources import PARSERS, ParseError, read, urls
from career_watch.sources.events import _span
from career_watch.store import Store, merge

TODAY = date(2026, 12, 24)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


class Pages:
    """A fetcher that gives the same page for every address."""

    def __init__(self, text):
        self.text = text

    def get(self, url):
        return self


def event(title="Data Innovation Summit 2027", source="dev.events", n=1, **kw):
    kw = {"org": "", "kind": "event", "places": ["Stockholm, Sweden"]} | kw
    kw.setdefault("starts", date(2027, 5, 18))
    kw.setdefault("board", source == "dev.events")
    return Opening(title, url=f"https://{source.replace(' ', '')}.se/{n}", source=source, **kw)


# 1. One event, two sources
def test_an_event_on_two_calendars_is_one_row():
    own = event(
        "Data Innovation Summit", "AI Sweden", org="AI Sweden", places=["Kistamässan, Stockholm"]
    )
    (one,) = merge([event(), own])
    assert one.org == "AI Sweden" and [s for s, _ in one.links] == ["AI Sweden", "dev.events"]


def test_events_that_only_look_alike_stay_apart():
    for other in (
        event("Data Innovation Summit", "X", starts=date(2027, 5, 19)),
        event("Data Innovation Summit", "X", places=["Oslo"]),
        event("Data Summit", "X"),
        event("Data Innovation Summit", "X", kind="internship"),
    ):
        assert len(merge([event(), other])) == 2


# 2. A changed layout is an error, not an empty list
@pytest.mark.parametrize(
    "page,source,old,new",
    [
        ("devevents.html", "dev.events", '"EducationEvent"', '"Course"'),
        ("aisweden.html", "AI Sweden", "/en/events/", "/en/calendar/"),
        ("aisweden.html", "AI Sweden", "<h3", "<h2"),
        ("apart.html", "Apart Research", "Jan 15 - 17, 2027", "in the middle of January"),
    ],
)
def test_a_new_layout_is_an_error(saved, specs, page, source, old, new):
    text = saved(page)
    assert old in text
    with pytest.raises(ParseError):
        PARSERS[specs[source]["type"]](text.replace(old, new), specs[source])


def test_most_cards_have_to_be_readable(saved, specs):
    """The past events alone don't make the calendar work."""
    head, *cards = saved("aisweden.html").split('<div class="alpha-card ')
    broken = [c.replace("<time ", "<span ") for c in cards[:14]] + cards[14:]
    with pytest.raises(ParseError):
        PARSERS["aisweden"]('<div class="alpha-card '.join([head, *broken]), specs["AI Sweden"])


def test_events_in_a_list_or_with_two_types_are_read(specs):
    one = (
        '{"@type": ["Event", "EducationEvent"], "name": "A", "url": "https://dev.events/a", '
        '"startDate": "2027-02-02"}'
    )
    text = f'<script type="application/ld+json">[{one}, {one.replace("/a", "/b")}]</script>'
    assert len(PARSERS["devevents"](text, specs["dev.events"])) == 2


# 3. What is left out because it isn't open to me: by its label, its title or its address
def test_a_word_in_the_description_leaves_nothing_out(cfg):
    spec = {
        "name": "School",
        "type": "teasers",
        "url": "https://x.se/events/",
        "place": "Stockholm",
        "field": "other",
        "skip": ["study at our school", "/alumni/", "dissertation"],
    }

    def card(title, about, label="Networking", address="/events/a/"):
        return (
            f'<article class="eventTeaser"><a href="{address}">'
            f'<h2 class="eventTeaser-heading">{title}'
            f'</h2><p class="eventTeaser-text">{about}</p><div class="badge">{label}</div>'
            f'<time datetime="2027-02-0{len(address) % 9 + 1}T17:00"></time></a></article>'
        )

    page = (
        card("Consulting evening", "Meet alumni who work in consulting. Open to all students")
        + card("Case night", "For you who study at our school", address="/events/ab/")
        + card("Meet-up in Oslo", "An evening", address="/events/alumni/oslo/")
        + card("Chat", "Ask us", "Study at our school", "/events/abc/")
    )

    found = read(Pages(page), spec)
    assert [bool(o.skip) for o in found] == [False, False, True, True]
    left = [judge(o, cfg, TODAY) for o in found[2:]]
    assert left == [Left("not open to you")] * 2  # counted in the run's report


def test_for_partners_only(specs, saved):
    text = saved("aisweden.html")
    for words in ("PARTNER EXCLUSIVE", "For AI Sweden partners only", "Endast för partner"):
        changed = text.replace("PARTNER EXCLUSIVE", words)
        found = read(Pages(changed), specs["AI Sweden"])
        assert sum(bool(o.skip) for o in found) >= 25, words


# 4. A robots.txt that says no in its content signals
@pytest.mark.parametrize(
    "line,ok",
    [
        ("Content-Signal: search=no, ai-train=no, ai-input=no", False),
        ("content-signal: ai-input=no", False),
        ("Content-Signal: search=yes, ai-train=no, ai-input=yes", True),
        ("# Content-Signal: search=no", True),
        ("User-agent: OtherBot\nContent-Signal: search=no", True),
        ("User-agent: OtherBot\nUser-agent: *\n\nContent-Signal: search = no", False),
    ],
)
def test_a_content_signal_is_a_no(line, ok):
    def answer(request):
        robots = f"User-agent: *\nDisallow: /app/\n{line}\n"
        return httpx.Response(200, text=robots if request.url.path == "/robots.txt" else "jobs")

    fetcher = Fetcher(transport=httpx.MockTransport(answer), sleep=lambda s: None)
    if ok:
        assert fetcher.get("https://a.se/jobs.rss").text == "jobs"
    else:
        with pytest.raises(Refused, match="content signal"):
            fetcher.get("https://a.se/jobs.rss")


# 5. Cancelled
def test_cancelled_events_are_out(cfg, specs, saved):
    for title in ("CANCELLED: AI fokus", "INSTÄLLT: AI fokus", "AI fokus (inställd)"):
        assert isinstance(judge(event(title), cfg, TODAY), Left), title
    text = saved("devevents.html").replace("EventScheduled", "EventCancelled")
    found = PARSERS["devevents"](text, specs["dev.events"])
    assert found and all(o.skip == "cancelled" for o in found)


# 6. Over New Year, and other ways to write a span
@pytest.mark.parametrize(
    "label,first,last",
    [
        ("Dec 30 - Jan 2, 2027", date(2026, 12, 30), date(2027, 1, 2)),
        ("Dec 30, 2026 - Jan 2, 2027", date(2026, 12, 30), date(2027, 1, 2)),
        ("Jan 15 — 17, 2027", date(2027, 1, 15), date(2027, 1, 17)),
        ("15 - 17 Jan 2027", date(2027, 1, 15), date(2027, 1, 17)),
        ("30 Jan – 1 Feb 2027", date(2027, 1, 30), date(2027, 2, 1)),
        ("Jan 15, 2027", date(2027, 1, 15), date(2027, 1, 15)),
    ],
)
def test_spans_of_days(label, first, last):
    assert _span(label) == (first, last)


# 7. A calendar that shows one period at a time
def test_an_address_can_ask_for_the_period_from_today():
    spec = {"type": "vevents", "url": "https://x.se/calendar?date={today}&length=180"}
    assert urls(spec) == [f"https://x.se/calendar?date={date.today()}&length=180"]


# 8. A room or a street in the school's own city
def test_a_street_of_the_school_is_in_its_city():
    spec = {
        "name": "School",
        "type": "teasers",
        "url": "https://x.se/events/",
        "place": "Stockholm",
        "here": ["aula", "sveavägen"],
        "field": "other",
    }

    def places(where):
        text = (
            '<article class="eventTeaser"><a href="/events/a/">'
            '<h2 class="eventTeaser-heading">A</h2>'
            '<time datetime="2027-02-02"></time><div class="metadata-detailsItem '
            f'metadata-detailsItem--location">{where}</div></a></article>'
        )
        return PARSERS["teasers"](text, spec)[0].places

    assert places("Aula, Sveavägen 65") == ["Aula, Sveavägen 65, Stockholm"]
    assert places("Aula, Stockholm") == ["Aula, Stockholm"]
    assert places("Bar Bistro, Singapore") == ["Bar Bistro, Singapore"]


# 9. Smaller ones
def test_an_event_there_and_online_can_be_joined_online(cfg):
    m = judge(
        event("AI hackathon", "Apart", places=["Washington, D.C."], remote=True, kind="hackathon"),
        cfg,
        TODAY,
    )
    assert isinstance(m, Match) and m.place == "remote"


def test_a_calendar_that_may_be_empty_gives_no_warning(cfg, tmp_path):
    cfg = copy.deepcopy(cfg)
    for quiet in (True, False):
        store = Store.load(tmp_path / f"{quiet}.json")
        store.counts["Acme"] = 1
        status = {"Acme": SourceStatus("Acme", read=0, may_be_empty=quiet)}
        run.update({"Acme": []}, status, store, cfg, TODAY)
        assert bool(status["Acme"].warning) is not quiet


def test_no_source_in_use_is_named_as_out():
    out = open("docs/SOURCES.md").read().split("## Added 24 Dec 2026")[1].split("Out:")[1]
    names = [s["name"] for s in load_config("config.yaml", "my.example.yaml")["sources"]]
    for name in ("Voyado", "Polestar", "Pareto"):
        assert re.search(name, out) and not any(name in n for n in names)
