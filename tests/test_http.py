"""The fetcher keeps PRD §7: robots.txt first, stop at a refusal, pause per host, day cache."""

from datetime import date

import httpx
import pytest

from career_watch.http import Fetcher, FetchError, Refused


def make(routes, tmp_path=None, **kw):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        reply = routes.get(str(request.url), httpx.Response(404))
        return reply() if callable(reply) else reply

    kw.setdefault("sleep", lambda s: None)
    f = Fetcher(cache_dir=tmp_path, transport=httpx.MockTransport(handler), **kw)
    return f, seen


def test_reads_robots_before_the_page():
    f, seen = make({"https://a.se/jobs": httpx.Response(200, text="hi")})
    assert f.get("https://a.se/jobs").text == "hi"
    assert seen == ["https://a.se/robots.txt", "https://a.se/jobs"]


def test_robots_no_means_the_page_is_never_requested():
    robots = httpx.Response(200, text="User-agent: *\nDisallow: /jobs")
    f, seen = make({"https://a.se/robots.txt": robots})
    with pytest.raises(Refused):
        f.get("https://a.se/jobs")
    assert seen == ["https://a.se/robots.txt"]


@pytest.mark.parametrize("status", [403, 429, 500])
def test_unreadable_robots_counts_as_no(status):
    f, seen = make({"https://a.se/robots.txt": httpx.Response(status)})
    with pytest.raises(Refused):
        f.get("https://a.se/jobs")
    assert seen == ["https://a.se/robots.txt"]


@pytest.mark.parametrize("status", [401, 403, 429, 451])
def test_a_refusal_is_not_retried(status):
    f, seen = make({"https://a.se/jobs": httpx.Response(status)})
    with pytest.raises(Refused):
        f.get("https://a.se/jobs")
    assert seen.count("https://a.se/jobs") == 1


def test_a_redirect_is_checked_against_the_new_hosts_robots():
    f, seen = make(
        {
            "https://a.se/jobs": httpx.Response(302, headers={"location": "https://b.se/x"}),
            "https://b.se/robots.txt": httpx.Response(200, text="User-agent: *\nDisallow: /"),
        }
    )
    with pytest.raises(Refused):
        f.get("https://a.se/jobs")
    assert "https://b.se/x" not in seen


def test_pauses_between_requests_to_the_same_host_and_honours_crawl_delay():
    now, slept = [0.0], []

    def sleep(s):
        slept.append(round(s, 1))
        now[0] += s

    ok = httpx.Response(200, text="x")
    robots = httpx.Response(200, text="User-agent: *\nCrawl-delay: 5")
    f, _ = make(
        {"https://a.se/robots.txt": robots, "https://a.se/1": ok, "https://a.se/2": ok},
        sleep=sleep,
        clock=lambda: now[0],
        pause=1.5,
    )
    f.get("https://a.se/1")
    f.get("https://a.se/2")
    assert slept == [5.0, 5.0]


def test_day_cache_and_fresh(tmp_path):
    routes = {"https://a.se/jobs": httpx.Response(200, text="hi")}
    f, _ = make(routes, tmp_path, today=date(2027, 1, 1))
    f.get("https://a.se/jobs")
    again, seen = make(routes, tmp_path, today=date(2027, 1, 1))
    assert again.get("https://a.se/jobs").from_cache and seen == []
    fresh, seen = make(routes, tmp_path, today=date(2027, 1, 1), fresh=True)
    assert not fresh.get("https://a.se/jobs").from_cache and seen
    tomorrow, seen = make(routes, tmp_path, today=date(2027, 1, 2))
    assert not tomorrow.get("https://a.se/jobs").from_cache


def test_a_network_error_is_a_fetch_error():
    def boom():
        raise httpx.ConnectError("no such host")

    f, _ = make({"https://a.se/jobs": boom})
    with pytest.raises(FetchError):
        f.get("https://a.se/jobs")


def test_the_user_agent_names_no_person():
    from career_watch.http import USER_AGENT

    assert USER_AGENT.startswith("career-watch") and "@" not in USER_AGENT
