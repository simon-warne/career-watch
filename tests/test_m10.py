"""M10: the sources from the research of 24 December 2026, and a robots.txt that names Claude."""

import json
from collections import Counter
from datetime import date
from urllib.parse import urlsplit

import httpx
import pytest

from career_watch.config import load_config
from career_watch.deadlines import Deadline
from career_watch.fit import Left, Match, judge
from career_watch.http import Fetcher, Refused
from career_watch.model import Opening
from career_watch.sources import PARSERS, ParseError, read, urls
from career_watch.store import merge, revive

TODAY = date(2026, 12, 24)
RULED_OUT = ("smartrecruiters.com", "citadel.com", "citadelsecurities.com", "gresearch.com")


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


class Page:
    def __init__(self, text):
        self.text = text

    def get(self, url):
        return self


@pytest.fixture
def listed(saved, specs):
    """The openings of a source in config.yaml, read from its saved page."""

    def of(name: str, page: str, change=lambda text: text) -> list[Opening]:
        return read(Page(change(saved(page))), specs[name])

    return of


def by_title(openings, words) -> Opening:
    (one,) = [o for o in openings if words in o.title]
    return one


def why(m: Match) -> str:
    return "; ".join(reason for _, reason in m.points)


# -- robots.txt that names Claude ---------------------------------------------------------------


def fetch(robots: str, path: str = "/jobs"):
    def answer(request):
        return httpx.Response(200, text=robots if request.url.path == "/robots.txt" else "jobs")

    asked = []
    transport = httpx.MockTransport(lambda r: asked.append(r.url.path) or answer(r))
    fetcher = Fetcher(transport=transport, sleep=lambda s: None)
    return asked, lambda: fetcher.get(f"https://a.se{path}").text


@pytest.mark.parametrize("bot", ["ClaudeBot", "Claude-User", "anthropic-ai"])
def test_a_robots_txt_that_shuts_out_claude_does_not_bind_this_tool(bot):
    """career-watch isn't Anthropic's crawler: the rules for everyone are the ones it follows."""
    robots = f"User-agent: *\nDisallow: /admin\n\nUser-agent: {bot}\nDisallow: /\n"
    assert fetch(robots)[1]() == "jobs"
    asked, get = fetch(robots, "/admin/1")
    with pytest.raises(Refused, match="robots.txt says no"):
        get()
    assert asked == ["/robots.txt"]


@pytest.mark.parametrize(
    "robots",
    [
        "User-agent: GPTBot\nDisallow: /\n",
        "User-agent: *\nAllow: /\n\nUser-agent: ClaudeBot\nAllow: /\n",
        "User-agent: ClaudeBot\nDisallow: /private/\n",
        "User-agent: ClaudeBot\nCrawl-delay: 5\n",
        "",
    ],
)
def test_other_robots_txt_are_read_as_before(robots):
    assert fetch(robots)[1]() == "jobs"


# -- Internradar --------------------------------------------------------------------------------


def test_internradar_gives_nordic_internships_and_quant_ones(listed, saved):
    rows = {r["posting"]: r for r in json.loads(saved("internradar.json"))["roles"]}
    found = listed("Internradar", "internradar.json")
    assert found and {rows[o.url]["type"] for o in found} == {"Internship"}
    nordic = {"Sweden", "Denmark", "Finland", "Norway"}
    assert all(
        rows[o.url]["countryName"] in nordic or rows[o.url]["field"] == "Quant" for o in found
    )
    assert all(o.kind == "internship" and o.board for o in found)
    ericsson = by_title(found, "AI intern")
    assert (ericsson.org, ericsson.places) == ("Ericsson", ["Stockholm, Sweden"])
    assert urlsplit(ericsson.links[0][1]).netloc == "internradar.eu"  # the source is credited


def test_rows_from_ruled_out_sites_are_left_out(listed, cfg):
    """No other way to what a site has refused to give."""
    for name, page in (("Internradar", "internradar.json"), ("Veleta Finance", "veleta.json")):
        found = listed(name, page)
        out = [o for o in found if urlsplit(o.url).netloc.endswith(RULED_OUT)]
        assert out, name
        assert {judge(o, cfg, TODAY) for o in out} == {Left("on a site that's ruled out")}


def test_a_lookalike_address_is_not_ruled_out(cfg, specs):
    row = {"company": "A", "city": "Stockholm", "countryName": "Sweden", "title": "AI Intern"}
    row |= {"type": "Internship", "field": "Software", "status": "open", "closes": None}
    row |= {"opens": None, "rolePage": "https://internradar.eu/roles/1/", "pay": None}
    row |= {"posted": None, "added": "2026-12-01"}
    for site, ruled in (
        ("notcitadel.com", False),
        ("jobs.citadel.com", True),
        ("citadel.com", True),
    ):
        text = json.dumps({"roles": [row | {"posting": f"https://{site}/1"}]})
        (o,) = read(Page(text), specs["Internradar"])
        assert bool(o.skip) == ruled, site


def test_internradars_dates_are_its_own_words(listed):
    found = listed("Internradar", "internradar.json")
    summer = by_title(found, "Södertälje: IT")
    assert summer.deadline.day == date(2027, 2, 28)
    assert summer.deadline.quote == "closes: 2027-02-28"
    assert "opens 2027-01-12" in summer.deadline.note and "check" in summer.deadline.note
    assert by_title(found, "AI intern").deadline.status == "unknown"
    statuses = {o.deadline.quote for o in found if o.deadline.status == "rolling"}
    assert statuses == {"status: rolling"}


def test_a_role_that_opens_later_is_not_open_yet(specs, saved):
    data = json.loads(saved("internradar.json"))
    row = next(r for r in data["roles"] if r["title"] == "AI intern")
    data["roles"] = [row | {"status": "soon", "opens": "2027-02-01"}]
    (o,) = read(Page(json.dumps(data)), specs["Internradar"])
    assert o.deadline == Deadline("not_open", quote="status: soon, opens: 2027-02-01")


def test_an_opening_known_by_its_title_says_so(listed, cfg):
    m = judge(by_title(listed("Internradar", "internradar.json"), "AI intern"), cfg, TODAY)
    assert m.place == "stockholm" and m.section == "Internships"
    assert "only the title was read, length not stated" in why(m)
    summer = judge(
        by_title(listed("Internradar", "internradar.json"), "Södertälje: IT"), cfg, TODAY
    )
    assert why(summer).count("length not stated") == 1


def test_the_employers_own_ad_leads_and_has_been_read(cfg, listed):
    board = by_title(listed("Internradar", "internradar.json"), "AI intern")
    text = "A 10-week internship. " * 5
    own = Opening("AI intern", "Ericsson", board.url, "Ericsson", text=text, places=["Stockholm"])
    (one,) = merge([board, own])
    assert one.source == "Ericsson" and not one.title_only
    assert [source for source, _ in one.links] == ["Ericsson", "Internradar"]


def test_an_opening_saved_before_m10_can_still_be_read():
    import dataclasses

    saved_before = json.loads(
        json.dumps(dataclasses.asdict(Opening("A", "B", "https://b.se/1", "B")), default=str)
    )
    del saved_before["title_only"]
    assert revive(saved_before).title_only is False


# -- Veleta -------------------------------------------------------------------------------------


def test_veleta_gives_what_is_open_now(listed, saved):
    rows = [r for r in json.loads(saved("veleta.json"))["programmes"] if r["status"] == "Open"]
    found = listed("Veleta Finance", "veleta.json")
    assert len(found) == len(rows) == 45
    assert Counter(o.kind for o in found) == {"internship": 23, "spring_week": 22}
    capula = by_title(found, "Discover Capula")
    assert capula.url.startswith("https://apply.workable.com/capula")  # the organiser, not Veleta
    assert capula.links[0][0] == "Veleta Finance"
    assert capula.links[0][1].startswith("https://veletafinance.com/")  # its terms ask for a link
    assert capula.places == ["United Kingdom"]


def test_veletas_deadline_is_shown_as_veletas(listed):
    o = by_title(listed("Veleta Finance", "veleta.json"), "Discover Capula")
    assert o.deadline.day == date(2027, 1, 29) and o.deadline.quote == "closes: 2027-01-29"
    assert "Veleta Finance" in o.deadline.note and "check" in o.deadline.note
    assert (
        by_title(listed("Veleta Finance", "veleta.json"), "Trading Spring Week").deadline.day
        is None
    )


def test_who_a_programme_is_for_is_shown_and_never_guessed(listed, cfg):
    found = listed("Veleta Finance", "veleta.json")
    cfg["me"]["hide_women_only"] = True
    assert judge(by_title(found, "GIC INSPIRES"), cfg, TODAY) == Left("only for women")
    m = judge(by_title(found, "STEM into"), cfg, TODAY)
    assert "eligibility: STEM or diversity organisation" in why(m)


def test_five_rings_is_corrected_by_hand(listed, cfg):
    """Veleta says 18 January. The organiser says the 4th, and who may come."""
    m = judge(by_title(listed("Veleta Finance", "veleta.json"), "QT Connect"), cfg, TODAY)
    assert m.opening.deadline.day == date(2027, 1, 4)
    assert "January 4th, 2027" in m.opening.deadline.quote and "2028" in why(m)
    assert m.score < cfg["weak_below"]


# -- Sveriges Ingenjörer ------------------------------------------------------------------------

UNION = ("Sveriges Ingenjörer", "svingenjorer.html")


def test_only_events_open_to_non_members_and_about_my_subjects(listed, cfg):
    found = listed(*UNION)
    assert len(found) == 48
    left = Counter(o.skip for o in found)
    assert left["for members only"] == 26
    kept = [o for o in found if not o.skip]
    assert 6 <= len(kept) <= 12
    titles = " ".join(o.title for o in kept)
    assert "framgångsrikt bolag" in titles and "AI i praktiken" in titles
    assert "hälsoråd" not in titles and "Sluta motivera" not in titles


def test_an_event_of_the_union(listed, cfg):
    o = by_title(listed(*UNION), "framgångsrikt bolag")
    assert (o.starts, o.kind, o.org) == (date(2027, 1, 28), "event", "Sveriges Ingenjörer")
    assert o.places == ["Celsiussalen, Citykonferensen, Malmskillnadsgatan 46, 111 57 Stockholm"]
    m = judge(o, cfg, TODAY)
    assert m.place == "stockholm" and m.section == "Events"
    online = by_title(listed(*UNION), "affärskoncept")
    assert online.remote and not online.places


def test_the_last_day_to_register_has_no_year_so_it_stays_unknown(listed):
    d = by_title(listed(*UNION), "framgångsrikt bolag").deadline
    assert (d.status, d.month_day) == ("unknown", (1, 25))
    assert '"Anmäl senast: 25 jan."' in d.note


def test_an_address_with_the_wrong_year_gives_no_day(listed, cfg):
    """Two addresses said 2026 on 24 Dec 2026, among events in January 2027."""
    o = by_title(listed(*UNION), "Svensk ingenjörsframtid")
    assert "/260112-" in o.url and o.starts is None
    assert "12 januari" in o.deadline.note
    assert isinstance(judge(o, cfg, TODAY), Match)  # not "already started"


def test_several_days(listed):
    assert by_title(listed(*UNION), "Fackligt ledarskap").starts == date(2027, 4, 13)
    assert by_title(listed(*UNION), "Fackligt ledarskap").ends == date(2027, 4, 14)


@pytest.mark.parametrize(
    "old,new",
    [
        ("calendar-block ", "event-card "),
        ("Passar för", "Riktar sig till"),
        ("Datum:", "När:"),
        ("<h2", "<h4"),
    ],
)
def test_a_new_layout_of_the_unions_calendar_is_an_error(listed, saved, old, new):
    assert old in saved(UNION[1])
    with pytest.raises(ParseError):
        listed(*UNION, lambda text: text.replace(old, new))


# -- IVA ----------------------------------------------------------------------------------------


def test_iva_events(listed, cfg):
    found = listed("IVA", "iva.html")
    assert [o.starts for o in found] == [date(2027, 1, 25), date(2027, 1, 26), date(2027, 2, 18)]
    o = by_title(found, "entreprenörskap")
    assert o.places == ["IVA Konferens, Grev Turegatan 16, Stockholm"] and o.remote
    assert o.url.startswith("https://www.iva.se/det-iva-gor/evenemang/26-jan-")
    m = judge(o, cfg, TODAY)
    assert (m.section, m.place, m.field) == ("Events", "stockholm", "vc_startup")
    third = by_title(found, "cyberangrepp")
    assert third.places == [] and not third.remote  # the page names no place


def test_iva_without_events_is_empty_and_a_new_layout_is_an_error(listed, saved):
    text = saved("iva.html")
    first, last = (text.find("event-list_events-item"), text.rfind("event-list_events-item"))
    assert 0 < first < last
    empty = '<span>Kommande evenemang</span><div class="event-list__wrapper"></div>'
    assert listed("IVA", "iva.html", lambda _: empty) == []
    for old, new in (
        ("Kommande evenemang", "Program"),
        ("event-list_events-item", "card"),
        ("<time ", "<span "),
    ):
        with pytest.raises(ParseError):
            listed("IVA", "iva.html", lambda t, old=old, new=new: t.replace(old, new))


# -- Söderberg & Partners -------------------------------------------------------------------------


def test_soderbergs_student_job(listed, cfg):
    found = listed("Söderberg & Partners", "soderberg.html")
    o = by_title(found, "Finansintresserad student")
    assert o.places == ["Stockholm, Sverige"]
    assert o.deadline.day == date(2027, 1, 15)
    assert o.deadline.quote == "lastApplicationDate: 15 jan. 2027"
    m = judge(o, cfg, TODAY)
    assert (m.section, m.kind, m.place) == ("Jobs", "part_time", "stockholm") and m.score >= 30
    assert isinstance(judge(by_title(found, "Spontanansökan"), cfg, TODAY), Left)


@pytest.mark.parametrize(
    "old,new", [("__PRELOADED_STATE__", "__STATE__"), ("openPositionsListing", "jobs")]
)
def test_a_new_layout_of_soderbergs_page_is_an_error(listed, old, new):
    with pytest.raises(ParseError):
        listed("Söderberg & Partners", "soderberg.html", lambda t: t.replace(old, new))


def test_a_day_that_cant_be_read_is_unknown(listed):
    found = listed(
        "Söderberg & Partners", "soderberg.html", lambda t: t.replace("15 jan. 2027", "snarast")
    )
    d = by_title(found, "Finansintresserad student").deadline
    assert d.status == "unknown" and "snarast" in d.note


# -- pages and feeds in config.yaml ----------------------------------------------------------------


def test_ericssons_summer_internship(listed, cfg):
    (o,) = listed("Ericsson summer internship", "ericsson.html")
    assert o.deadline.day == date(2027, 1, 24)
    assert "Dec 1 2026 - Jan 24 2027" in o.deadline.quote
    m = judge(o, cfg, TODAY)
    assert m.section == "Internships" and not m.bottom and m.score >= 30


def test_scanias_two_summers(listed, cfg):
    (production,) = listed("Scania Internship Production", "scania-production.html")
    assert production.deadline.day == date(2027, 2, 14) and "11 January" in production.deadline.note
    assert (production.starts, production.ends) == (date(2027, 6, 14), date(2027, 8, 20))
    (technology,) = listed("Scania Summer Technology Program", "scania-technology.html")
    assert technology.deadline.day == date(2027, 2, 21)
    m = judge(technology, cfg, TODAY)
    assert m.place == "sweden" and not m.bottom and "5 weeks" in why(m)


def test_scale_capitals_student_analyst(listed, cfg):
    (o,) = listed("Scale Capital", "scale-capital.html")
    assert o.deadline.status == "rolling" and "rolling basis" in o.deadline.quote
    m = judge(o, cfg, TODAY)
    assert (m.section, m.kind, m.field, m.place) == ("Jobs", "part_time", "vc_startup", "stockholm")
    assert not m.bottom and m.score >= 60


def test_swedbank_student_and_not_the_ai_accelerator(listed, cfg):
    found = listed("Swedbank", "teamtailor-swedbank.rss")
    m = judge(by_title(found, "student till Group Internal Audit"), cfg, TODAY)
    assert (m.section, m.kind, m.opening.deadline.day) == ("Jobs", "part_time", date(2027, 1, 15))
    engineers = [judge(o, cfg, TODAY) for o in found if "AI Accelerator" in o.title]
    assert engineers and all(isinstance(m, Left) or m.kind != "programme" for m in engineers)


def test_an_accelerator_is_still_a_programme(cfg):
    for title in (
        "Startup accelerator, spring 2027",
        "Accelerator programme 2027",
        "Career Accelerator: 2027",
    ):
        m = judge(Opening(title, "A", "https://a.se/1", "A", places=["Stockholm"]), cfg, TODAY)
        assert isinstance(m, Match) and m.kind == "programme", title


NEW = """Internradar; Veleta Finance; Sveriges Ingenjörer; IVA; Söderberg & Partners; Swedbank;
ABG Sundal Collier; Industrifonden; Norrsken Launcher; Clearwater; Capega;
German-Swedish Chamber of Commerce; Ericsson summer internship; Scania Internship Production;
Scania Summer Technology Program; Scale Capital"""


def test_every_new_source_is_set_up_and_its_terms_are_written_down(specs):
    documented = open("docs/SOURCES.md").read()
    for name in (" ".join(n.split()) for n in NEW.split(";")):
        assert specs[name]["type"] in PARSERS and urls(specs[name])[0].startswith("https://")
        assert specs[name].get("publisher", name.split(" summer ")[0]) in documented, name
    assert "forskningsamanuens" in specs["Arbetsförmedlingen"]["search"]
