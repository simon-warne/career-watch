"""M11: Luma's own calendar feed, lablab.ai, ten company feeds, and parsers of your own."""

from datetime import date

import pytest

from career_watch.config import load_config
from career_watch.fit import Left, Match, judge
from career_watch.sources import PARSERS, ParseError, own_parsers, read, urls

TODAY = date(2026, 12, 25)
NEW = "Redpine Modal Snowflake Asana MongoDB Skydio HelloFresh Pinterest QuantCo".split()


class Page:
    def __init__(self, text):
        self.text = text

    def get(self, url):
        return self


def by_title(found, words):
    (one,) = [o for o in found if words in o.title]
    return one


def calendar(*lines):
    event = "\r\n".join(("BEGIN:VEVENT", *lines, "END:VEVENT"))
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{event}\r\nEND:VCALENDAR\r\n"


# -- Luma's iCal feed ---------------------------------------------------------------------------


def test_lumas_feed_for_stockholm(saved, specs):
    spec = specs["Luma Stockholm"]
    assert urls(spec)[0].startswith("https://api2.luma.com/ics/get?")  # its feed, not its pages
    found = PARSERS["ical"](saved("luma-stockholm.ics"), spec)
    assert len(found) == 12
    hack = by_title(found, "Cancer Pulse")
    assert (hack.kind, hack.starts) == ("hackathon", date(2027, 1, 21))
    assert hack.places == ["Regeringsgatan 25, 111 53 Stockholm, Sweden"]
    assert hack.org and hack.url.startswith("https://luma.com/") and " " not in hack.url
    recap = by_title(found, "NeurIPS")
    assert (recap.kind, recap.places) == ("event", ["Stockholm"])  # its address is only a link
    assert "\\n" not in recap.text and "\\," not in recap.text


def test_only_lumas_events_about_your_subjects(saved, specs):
    found = read(Page(saved("luma-stockholm.ics")), specs["Luma Stockholm"])
    kept = {o.title.split()[0] for o in found if not o.skip}
    assert {"Cancer", "NeurIPS", "Gaming", "Build"} <= kept
    assert not kept & {"UNDERDOG", "MALANKA", "Natural", "NEW"}


@pytest.mark.parametrize(
    ("start", "end", "days"),
    [
        ("DTSTART:20270120T233000Z", "DTEND:20270121T020000Z", (21, 21)),  # half past midnight here
        (
            "DTSTART;VALUE=DATE:20270120",
            "DTEND;VALUE=DATE:20270122",
            (20, 21),
        ),  # the end is the day after
        ("DTSTART;TZID=Europe/Stockholm:20270120T180000", "DTEND:20270120T200000Z", (20, 20)),
    ],
)
def test_days_are_stockholms(specs, start, end, days):
    text = calendar(start, end, "SUMMARY:AI night", "URL:https://luma.com/x")
    (o,) = PARSERS["ical"](text, specs["Luma Stockholm"])
    assert (o.starts, o.ends) == tuple(date(2027, 1, d) for d in days)


def test_a_cancelled_event_and_escaped_words(specs):
    text = calendar(
        "DTSTART:20270120T170000Z",
        'ORGANIZER;CN="A: B, C":MAILTO:x@example.com',
        "SUMMARY:AI\\, wine",
        "  and code",
        "STATUS:CANCELLED",
        "DESCRIPTION:See https://luma.com/abc\\n\\nHello",
    )
    (o,) = PARSERS["ical"](text, specs["Luma Stockholm"])
    assert (o.title, o.org, o.url) == ("AI, wine and code", "A: B, C", "https://luma.com/abc")
    assert o.skip == "cancelled"


def test_something_else_than_a_calendar_is_an_error(specs):
    with pytest.raises(ParseError):
        PARSERS["ical"]("<html>Sign in</html>", specs["Luma Stockholm"])
    assert PARSERS["ical"]("BEGIN:VCALENDAR\r\nEND:VCALENDAR", specs["Luma Stockholm"]) == []


# -- lablab.ai ----------------------------------------------------------------------------------


def test_lablabs_hackathons(saved, specs):
    cfg = load_config("config.yaml", "my.example.yaml")
    found = PARSERS["lablab"](saved("lablab.html"), specs["lablab.ai"])
    game = by_title(found, "Ultimate AI Game")
    assert (game.kind, game.remote, game.ends) == ("hackathon", True, date(2027, 1, 31))
    assert game.deadline.status == "unknown" and "Nov 30, 2026" in game.deadline.quote
    assert isinstance(judge(game, cfg, TODAY), Match)  # it has begun, but can still be joined
    old = by_title(found, "Dark Factory")
    assert judge(old, cfg, TODAY) == Left("ended")
    with pytest.raises(ParseError):
        PARSERS["lablab"]("<html><body>Moved</body></html>", specs["lablab.ai"])


# -- the feeds, and what was closed -------------------------------------------------------------


def test_the_ten_feeds_are_set_up(specs):
    for name in [*NEW, "Da Vinci Derivatives"]:
        assert urls(specs[name])[0].startswith("https://")


def test_ads_that_turned_out_closed_go_to_the_bottom(saved, specs):
    cfg = load_config("config.yaml", "my.example.yaml")
    found = read(Page(saved("internradar.json")), specs["Internradar"])
    closed = {h["url"] for h in cfg["by_hand"] if "closed" in h}
    judged = {o.url: judge(o, cfg, TODAY) for o in found if o.url in closed}
    assert len(judged) == 7
    assert all(m.bottom for m in judged.values())


# -- parsers of your own ------------------------------------------------------------------------


def test_own_parsers(tmp_path):
    assert own_parsers(tmp_path / "my_parsers.py") == {}
    (tmp_path / "my_parsers.py").write_text("PARSERS = {'mine': lambda text, spec: []}\n")
    assert [*own_parsers(tmp_path / "my_parsers.py")] == ["mine"]


def test_an_own_parser_cant_replace_a_built_in_one(tmp_path):
    (tmp_path / "my_parsers.py").write_text("PARSERS = {'page': None}\n")
    with pytest.raises(ValueError, match="page"):
        own_parsers(tmp_path / "my_parsers.py")


def test_a_type_without_a_fixed_address_uses_the_sources_own():
    assert urls({"type": "mine", "url": "https://x.se/jobs"}) == ["https://x.se/jobs"]


def test_rows_of_your_own_read_by_hand(tmp_path):
    more = "more_by_hand: [{url: 'https://x.se/1', read: 2026-12-25, closed: gone}]\n"
    (tmp_path / "my.yaml").write_text(open("my.example.yaml").read() + more)
    ours = load_config("config.yaml", "my.example.yaml")["by_hand"]
    assert len(load_config("config.yaml", tmp_path / "my.yaml")["by_hand"]) == len(ours) + 1
