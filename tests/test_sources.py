"""Every parser, against a saved copy of a real page (saved 22-23 December 2026)."""

import json
from datetime import date

import pytest

from career_watch.config import load_config
from career_watch.sources import PARSERS, ParseError, next_page, read, urls


@pytest.fixture
def parse(saved, specs):
    def run(page, source):
        spec = specs[source]
        return PARSERS[spec["type"]](saved(page), spec)

    return run


PAGES = [
    # page, source, openings on the page
    ("greenhouse-imc.json", "IMC", 18),
    ("greenhouse-anthropic.json", "Anthropic", 6),
    ("ashby-parloa.json", "Parloa", 4),
    ("ashby-sierra.json", "Sierra", 7),
    ("lever-palantir.json", "Palantir", 28),
    ("teamtailor-monterro.rss", "Monterro", 4),
    ("teamtailor-karma.rss", "Karma", 2),
    ("aisafety-training.json", "AISafety.com training", 22),
    ("aisafety-jobs.json", "AISafety.com jobs", 16),
    ("studentcompetitions.json", "Student Competitions", 24),
    ("linc.rss", "LINC", 10),
    ("hankinvest.xml", "HankInvest", 7),
    ("mlh.html", "Major League Hacking", 24),
    ("ethglobal.html", "ETHGlobal", 4),
    ("himalayas.json", "Himalayas", 20),
    ("arbetsformedlingen.json", "Arbetsförmedlingen", 20),
    ("bcg-sweden.html", "BCG Sweden", 4),
    ("maribor.html", "University of Maribor", 1),
    ("starthack.html", "START Global", 1),
    ("buildarena.html", "Techarena", 1),
    ("hacknation.html", "Hack-Nation", 1),
    ("makeathon.html", "TUM.ai", 1),
    ("ellipsis.html", "ellipsis Ventures", 1),
    ("schroders.html", "Schroders", 1),
    ("personio-norvestor.xml", "Norvestor", 1),
    ("devevents.html", "dev.events", 10),
    ("aisweden.html", "AI Sweden", 38),
    ("apart.html", "Apart Research", 1),
    ("lever-seb.json", "SEB", 18),
    ("internradar.json", "Internradar", 217),
    ("veleta.json", "Veleta Finance", 45),
    ("svingenjorer.html", "Sveriges Ingenjörer", 48),
    ("iva.html", "IVA", 3),
    ("soderberg.html", "Söderberg & Partners", 5),
    ("luma-stockholm.ics", "Luma Stockholm", 12),
    ("lablab.html", "lablab.ai", 24),
]


@pytest.mark.parametrize("page,source,count", PAGES)
def test_every_opening_on_the_page_is_read(parse, page, source, count):
    found = parse(page, source)
    assert len(found) == count
    for o in found:
        assert o.title and o.url.startswith("https://") and o.source == source
        assert "<" not in o.title and "&amp;" not in o.title and "\n" not in o.title


@pytest.mark.parametrize("page,source,count", PAGES)
def test_a_deadline_is_always_backed_by_the_sources_own_words(parse, saved, page, source, count):
    raw = saved(page)
    for o in parse(page, source):
        if not o.deadline.day:
            assert o.deadline.status != "date"
            continue
        if (o.deadline.note or "").startswith("read by hand"):
            assert "https://" in o.deadline.note
            continue
        # The quote names the day itself, and the page holds the field or the words.
        assert o.deadline.quote
        assert str(o.deadline.day.year) in o.deadline.quote
        assert str(o.deadline.day.day) in o.deadline.quote
        assert o.deadline.quote.split()[-1].strip('."') in raw.replace("\\u2013", "–")


def test_every_type_of_source_in_the_config_has_a_saved_page(specs):
    assert {s["type"] for s in specs.values()} == {specs[source]["type"] for _, source, _ in PAGES}


@pytest.mark.parametrize("page,source,count", PAGES)
def test_a_page_that_changed_shape_is_an_error_not_an_empty_list(specs, page, source, count):
    spec = specs[source]
    with pytest.raises(ParseError):
        PARSERS[spec["type"]]("<html><body>We have moved.</body></html>", spec)


def by_title(found, words):
    (one,) = [o for o in found if words in o.title]
    return one


def test_known_openings(parse):
    maribor = parse("maribor.html", "University of Maribor")[0]
    assert maribor.deadline.day == date(2027, 2, 26)
    associate = by_title(parse("bcg-sweden.html", "BCG Sweden"), "Visiting Associate")
    assert associate.deadline.status == "rolling"
    you = by_title(parse("bcg-sweden.html", "BCG Sweden"), "+You")
    assert you.places == ["Sweden"] and you.deadline.status == "unknown"
    kpmg = by_title(parse("hankinvest.xml", "HankInvest"), "Women in Deal Advisory")
    assert (kpmg.org, kpmg.deadline.day, kpmg.starts) == (
        "KPMG",
        date(2027, 1, 13),
        date(2027, 1, 20),
    )
    lasr = by_title(parse("aisafety-training.json", "AISafety.com training"), "(LASR)")
    assert lasr.deadline.status == "not_open"


def test_programme_pages_that_say_it_their_own_way(parse):
    (start,) = parse("starthack.html", "START Global")
    assert start.deadline.day == date(2027, 2, 28)
    assert start.deadline.quote == "28 Feb 2027 Application deadline"
    (arena,) = parse("buildarena.html", "Techarena")
    assert (arena.deadline.day, arena.deadline.time) == (date(2027, 1, 10), "23:59")
    assert "read by hand on 2026-12-23 at https://luma.com" in arena.deadline.note
    for page, source, words in (
        ("schroders.html", "Schroders", "Applications open January."),
        ("makeathon.html", "TUM.ai", "The Makeathon 2027 is in the making"),
    ):
        (o,) = parse(page, source)
        assert (o.deadline.status, o.deadline.quote) == ("not_open", words)
    (norvestor,) = parse("personio-norvestor.xml", "Norvestor")
    assert norvestor.kind == "internship" and norvestor.places == ["Stockholm"]
    assert norvestor.deadline.status == "unknown"  # "As soon as possible" is no date


def test_an_office_type_is_not_a_place(saved):
    data = {"jobs": [json.loads(saved("greenhouse-imc.json"))["jobs"][0]]}
    data["jobs"][0]["location"] = {"name": "In-Office"}
    data["jobs"][0]["offices"] = [{"name": "Austin, TX", "location": "Austin, TX, United States"}]
    spec = {"name": "Cloudflare", "type": "greenhouse"}
    (job,) = PARSERS["greenhouse"](json.dumps(data), spec)
    assert job.places == ["Austin, TX, United States"]


def test_a_hidden_sign_up_date_is_a_note_not_a_deadline(parse):
    for o in parse("ethglobal.html", "ETHGlobal"):
        assert o.deadline.status == "unknown" and "sign-up until" in (
            o.deadline.note or "sign-up until"
        )


def test_a_boards_own_expiry_date_is_not_a_deadline(parse, saved):
    expiry = {j["guid"]: j.get("expiryDate") for j in json.loads(saved("himalayas.json"))["jobs"]}
    assert any(expiry.values())
    for o in parse("himalayas.json", "Himalayas"):
        assert o.deadline.status != "date" or "expiry" not in o.deadline.quote.lower()


def test_openings_in_a_board_that_is_closed_to_sweden_are_skipped(parse, saved):
    data = json.loads(saved("himalayas.json"))
    data["jobs"][0]["locationRestrictions"] = ["United States"]
    spec = {"name": "Himalayas", "type": "himalayas"}
    assert len(PARSERS["himalayas"](json.dumps(data), spec)) == 19


def test_a_list_in_several_pages_is_read_to_the_end(saved, specs):
    # Himalayas' robots.txt forbids page 2, so it isn't asked for.
    assert next_page("himalayas", urls(specs["Himalayas"])[0], saved("himalayas.json")) is None
    af = urls(specs["Arbetsförmedlingen"])[0]
    many = json.dumps({"total": {"value": 123}, "hits": [{}] * 100})
    assert next_page("arbetsformedlingen", af, many) == af + "&offset=100"
    assert next_page("arbetsformedlingen", af + "&offset=100", many) is None


def test_reading_follows_pages_and_renames_places(saved):
    class Pages:
        asked = []

        def get(self, url):
            self.asked.append(url)
            data = json.loads(saved("greenhouse-imc.json"))
            data["jobs"][0]["location"]["name"] = "Headquarter"

            class Page:
                text = json.dumps(data)

            return Page

    spec = {"name": "IMC", "type": "greenhouse", "slug": "imc", "field": "quant"}
    found = read(Pages(), spec | {"rename_places": {"Headquarter": "Berlin, Germany"}})
    assert found[0].places == ["Berlin, Germany"] and found[0].field == "quant"
    assert len(Pages.asked) == 1


def test_events_have_their_day_place_and_link(parse):
    jfokus = by_title(parse("devevents.html", "dev.events"), "Jfokus")
    assert (jfokus.kind, jfokus.places) == ("event", ["Stockholm, Sweden"])
    assert (jfokus.starts, jfokus.ends) == (date(2027, 2, 8), date(2027, 2, 10))

    work = by_title(parse("aisweden.html", "AI Sweden"), "The future of work in the AI era")
    assert (work.starts, work.places) == (date(2027, 2, 3), ["Stockholm"])
    assert work.url.startswith("https://www.ai.se/en/events/") and work.org == "AI Sweden"
    monthly = by_title(parse("aisweden.html", "AI Sweden"), "AI Monthly | February")
    assert monthly.remote and not monthly.places and "PARTNER EXCLUSIVE" in monthly.text

    (sprint,) = parse("apart.html", "Apart Research")
    assert sprint.title == "Characterizing Capability Progress Hackathon"
    assert (sprint.kind, sprint.remote) == ("hackathon", True)
    assert (sprint.starts, sprint.ends) == (date(2027, 1, 15), date(2027, 1, 17))
    assert sprint.url == "https://www.apartresearch.com/sprints/capability-progress-2027"


def test_what_is_not_open_to_me_is_skipped(saved, specs):
    class Page:
        text = saved("aisweden.html")

    class Pages:
        def get(self, url):
            return Page

    found = [o.title for o in read(Pages(), specs["AI Sweden"]) if not o.skip]
    assert any("future of work" in t for t in found) and not any("AI Monthly" in t for t in found)


def test_sources_of_your_own_are_read_too(tmp_path):
    more = 'more_sources: [{name: My school, type: vevents, url: "https://x.se/", field: other}]'
    text = open("my.example.yaml").read().replace("more_sources: []", more)
    (tmp_path / "my.yaml").write_text(text)
    names = [s["name"] for s in load_config("config.yaml", tmp_path / "my.yaml")["sources"]]
    assert "My school" in names and "AI Sweden" in names


def test_the_config_loads():
    assert len(load_config("config.yaml", "my.example.yaml")["sources"]) >= 10
