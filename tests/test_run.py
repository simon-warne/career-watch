"""A whole run, from saved pages to the files it writes. Nothing here touches the internet."""

import re
from datetime import date

import httpx
import pytest

from career_watch import page, run
from career_watch.config import load_config
from career_watch.deadlines import Deadline
from career_watch.fit import judge
from career_watch.http import Fetcher
from career_watch.model import Opening
from career_watch.page import SourceStatus
from career_watch.sources import urls
from career_watch.store import Row, Store

TODAY = date(2026, 12, 23)
PAGES = {
    "IMC": "greenhouse-imc.json",
    "Sierra": "ashby-sierra.json",
    "LINC": "linc.rss",
    "HankInvest": "hankinvest.xml",
    "AISafety.com training": "aisafety-training.json",
    "BCG Sweden": "bcg-sweden.html",
}


@pytest.fixture
def cfg():
    cfg = load_config("config.yaml", "my.example.yaml")
    cfg["sources"] = [s for s in cfg["sources"] if s["name"] in PAGES]
    return cfg


@pytest.fixture
def go(cfg, saved, tmp_path):
    """Run once, with some sources broken or empty. Returns (rows, status, store)."""
    answers = {urls(s)[0]: saved(PAGES[s["name"]]) for s in cfg["sources"]}
    names = {urls(s)[0]: s["name"] for s in cfg["sources"]}

    def once(broken=(), changed=None):
        def answer(request):
            url = str(request.url)
            if url.endswith("/robots.txt"):
                return httpx.Response(404)
            if names[url] in broken:
                return httpx.Response(500)
            return httpx.Response(200, text=(changed or {}).get(names[url], answers[url]))

        fetcher = Fetcher(transport=httpx.MockTransport(answer), sleep=lambda s: None, today=TODAY)
        store = Store.load(tmp_path / "openings.json")
        found, status = run.collect(fetcher, cfg["sources"])
        rows, _ = run.update(found, status, store, cfg, TODAY)
        store.save()
        return rows, status, store

    return once


def test_a_second_run_adds_nothing(go):
    first, status, store = go()
    assert store.added == len(first) > 20
    assert all(s.shown and not s.error for s in status.values())
    second, _, store = go()
    assert store.added == 0
    assert {r.id for r in second} == {r.id for r in first}
    assert run.duplicates(second) == 0
    assert not any(r.new for r in second)


def test_the_same_internship_on_a_board_and_at_the_firm_is_one_row(go):
    rows, _, _ = go()
    (bcg,) = [r for r in rows if "Visiting Associate" in r.match.opening.title]
    assert [s for s, _ in bcg.match.opening.links] == ["BCG Sweden", "HankInvest"]


def test_one_broken_source_does_not_stop_the_others_or_lose_its_openings(go):
    before, _, _ = go()
    rows, status, store = go(broken=["LINC"])
    assert status["LINC"].error and not status["IMC"].error
    assert {r.id for r in rows} == {r.id for r in before} and store.added == 0
    stale = [r for r in rows if r.stale_since]
    assert stale and all(r.match.opening.source == "LINC" for r in stale)


def test_a_source_that_changed_shape_is_reported(go):
    _, status, _ = go(changed={"BCG Sweden": "<html>New site</html>", "IMC": '{"jobs": [{}]}'})
    assert "no longer says" in status["BCG Sweden"].error
    assert "changed shape" in status["IMC"].error


def test_a_source_that_is_suddenly_empty_is_reported(go):
    before, _, _ = go()
    rows, status, _ = go(changed={"IMC": '{"jobs": []}'})
    assert "suddenly empty" in status["IMC"].warning
    assert {r.id for r in rows} == {r.id for r in before}  # kept until the source is back
    _, status, _ = go(changed={"IMC": '{"jobs": []}'})
    assert status["IMC"].warning  # and it keeps saying so


def test_a_hidden_id_disappears(go, cfg):
    rows, _, _ = go()
    cfg["hide"] = [rows[0].id]
    again, _, _ = go()
    assert rows[0].id not in {r.id for r in again} and len(again) == len(rows) - 1


def test_a_changed_weight_changes_the_order(go, cfg):
    before = page.rank(go()[0])
    cfg["points"]["field"]["quant"] = 200
    after = page.rank(go()[0])
    assert before[0].match.field != "quant" and after[0].match.field == "quant"


# -- the page and the brief --------------------------------------------------------------------


def row(cfg, title="AI Intern", n=0, new=False, **kw):
    kw.setdefault("url", f"https://acme.se/{n}")
    o = Opening(title, kw.pop("org", "Acme"), source="Acme", field="tech_ai", places=["Oslo"], **kw)
    return Row(f"{n:08x}", judge(o, cfg, TODAY), new)


def due(day, **kw):
    return Deadline("date", day, quote=f"Apply by {day}", **kw)


def test_the_page_escapes_what_a_listing_says(cfg):
    evil = "<script>alert(1)</script>"
    r = row(cfg, f"AI Intern {evil}", org=f'"{evil}', url="javascript:alert(1)")
    r.match.opening.deadline = Deadline(note=evil)
    html = page.render([r], [SourceStatus("Acme", 1, 1, error=evil)], cfg, TODAY)
    assert evil not in html and "javascript:" not in html
    assert html.count("<script>") == 1


def test_the_page_loads_nothing_from_outside(cfg):
    html = page.render([row(cfg)], [], cfg, TODAY)
    assert "default-src 'none'" in html
    assert not re.search(r"<(?:img|link|iframe)|src=|url\(|@import", html)


def test_every_row_has_a_link_and_a_deadline_text(cfg):
    rows = [
        row(cfg, n=1, deadline=due(date(2026, 12, 30))),
        row(cfg, n=2, deadline=due(date(2027, 1, 30), time="17:00")),
        row(cfg, n=3),
        row(cfg, n=4, deadline=Deadline("rolling", quote="rolling basis")),
        row(cfg, n=5, deadline=Deadline("not_open", quote="notYetOpen: true")),
    ]
    html = page.render(rows, [], cfg, TODAY)
    for n in range(1, 6):
        assert f'href="https://acme.se/{n}"' in html
    for text in ("in 7 days · time unknown", "· 17:00", "deadline unknown", "rolling", "not open"):
        assert text in html
    heads = [h for h in re.findall(r"<h2>(.*?)</h2>", html)]
    assert heads[:4] == [
        "Closing within 14 days",
        "Deadline later, or rolling",
        "Deadline unknown: check the listing",
        "Not open yet",
    ]


def test_closing_soon_is_sorted_by_day_and_the_rest_by_points(cfg):
    rows = [
        row(cfg, "Marketing Intern", 1, deadline=due(date(2026, 12, 28))),
        row(cfg, "AI Intern", 2, deadline=due(date(2026, 12, 30))),
        row(cfg, "Marketing Intern", 3),
        row(cfg, "AI Intern", 4),
    ]
    cfg["weak_below"] = 0
    shown = {name: [int(r.id, 16) for r in rs] for name, rs, _ in page.groups(rows, cfg, TODAY)}
    assert shown["Closing within 14 days"] == [1, 2]
    assert shown["Deadline unknown: check the listing"] == [4, 3]


def test_the_brief_is_at_most_ten_lines(cfg):
    rows = [row(cfg, n=n, deadline=due(date(2026, 12, 24))) for n in range(20)]
    rows += [row(cfg, n=n, new=True) for n in range(20, 40)]
    text = page.brief(rows, [SourceStatus("X", error="down")], cfg, TODAY)
    lines = text.strip().split("\n")
    assert len(lines) == 10
    assert "20 close within 14 days, 20 new" in lines[0]
    assert "Thu 24 Dec (time unknown)" in lines[1] and "https://acme.se/" in lines[1]
    assert "Not readable today: X" in lines[-1]


def test_the_brief_with_nothing_to_say(cfg):
    assert page.brief([], [], cfg, TODAY).count("\n") == 1
