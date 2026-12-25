"""The page with buttons: who may vote, and what a vote does (PRD v2 §5)."""

from datetime import date

import pytest

from career_watch import run
from career_watch.config import load_config
from career_watch.model import Opening
from career_watch.page import SourceStatus
from career_watch.store import Store
from career_watch.votes import Votes


def test_the_page_has_two_buttons_per_row_only_when_it_is_served(site):
    html = site.ask("GET")[1].split("<script>")[0]
    assert html.count('data-vote="like"') == html.count('data-vote="dislike"') == 2
    assert site.vote(site.ids[0], "like") == 200
    plain = (site.output / "index.html").read_text().split("<script>")[0]
    assert "data-vote" not in plain and "vote-token" not in plain and 'id="shortlist"' in plain


def test_a_like_a_dislike_and_undo(site):
    one, two = site.ids
    assert site.vote(one, "like") == 200 and site.vote(two, "dislike") == 200
    assert site.saved() == {one: "like", two: "dislike"}
    html = site.ask("GET")[1]
    assert 'id="shortlist"' in html and "Hidden by you" in html
    assert f'id="o-{two}"' not in html and f'data-id="{two}" data-vote=""' in html  # Undo
    assert site.vote(two, None) == 200 and site.saved() == {one: "like"}
    assert f'id="o-{two}"' in site.ask("GET")[1]


def test_only_this_mac_can_reach_it(site):
    assert site.server.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize(
    "changed",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": None},
        {"token": "wrong"},
        {"Content_Type": "text/plain"},  # what a form on another site can send unasked
        {"Host": "evil.example"},
        {"Sec_Fetch_Site": "cross-site"},
    ],
)
def test_a_vote_from_another_site_is_refused(site, changed):
    assert site.vote(site.ids[0], "like", **changed) in (403, 415)
    assert site.saved() == {}


def test_a_page_name_that_points_here_gets_nothing(site):
    """DNS rebinding: another site's name, resolved to this Mac."""
    for host in ("evil.example", f"evil.example:{site.port}", "127.0.0.1:1"):
        answer, text = site.ask("GET", Host=host)
        assert answer.status == 403 and "vote-token" not in text


def test_what_a_browser_may_do_with_the_page(site):
    answer, html = site.ask("GET")
    policy = answer.headers["Content-Security-Policy"]
    assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
    assert "connect-src 'self'" in policy and "connect-src 'self'" in html
    assert answer.headers["Cache-Control"] == "no-store"
    assert answer.headers["X-Content-Type-Options"] == "nosniff"
    assert "Access-Control-Allow-Origin" not in answer.headers


def test_nothing_else_is_served(site):
    for path in ("/votes.json", "/data/votes.json", "/../my.yaml", "/vote", "/index.html?x=1"):
        assert site.ask("GET", path)[0].status == 404
    for method in ("PUT", "DELETE", "OPTIONS"):
        assert site.ask(method)[0].status in (405, 501)


def test_a_vote_that_makes_no_sense_is_refused(site):
    assert site.vote("nosuchid", "like") == 404
    assert site.vote(site.ids[0], "love") == 400
    good = {"Content_Type": "application/json", "Origin": f"http://{site.host}"}
    good["X_Vote_Token"] = site.token
    for body in ("not json", "[]", "{}", '{"id": 1, "vote": "like"}', "x" * 5000):
        assert site.ask("POST", "/vote", body, **good)[0].status in (400, 413)
    assert site.saved() == {}


def test_a_run_while_the_page_is_open_shows_up(site):
    cfg = load_config("config.yaml", "my.example.yaml")
    store = Store.load(site.data / "openings.json")
    new = Opening("Data Intern", "Acme", "https://acme.se/9", "Acme", field="tech_ai")
    votes = Votes(site.data / "votes.json")
    run.update(
        {"Acme": [new]}, {"Acme": SourceStatus("Acme", read=1)}, store, cfg, date.today(), votes
    )
    store.save()
    html = site.ask("GET")[1]
    assert "Data Intern" in html and "ML Intern" not in html
