"""PRD v2 §3–§4: five sections, the new weights, the summer rule and full-time jobs."""

import copy
import re
from datetime import date

import pytest

from career_watch import page, run
from career_watch.config import ConfigError, load_config
from career_watch.deadlines import Deadline
from career_watch.fit import Left, Match, judge
from career_watch.model import Opening
from career_watch.store import Row

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


def match(cfg, title="AI Intern", text="", **kw):
    kw.setdefault("places", ["Stockholm"])
    kw.setdefault("field", "tech_ai")
    o = Opening(title, kw.pop("org", "Acme"), "https://acme.se/1", "Acme", text=text, **kw)
    return judge(o, cfg, TODAY)


def row(cfg, title="AI Intern", n=1, **kw):
    kw.setdefault("places", ["Stockholm"])
    kw.setdefault("field", "tech_ai")
    o = Opening(title, kw.pop("org", "Acme"), f"https://acme.se/{n}", "Acme", **kw)
    return Row(f"{n:08x}", judge(o, cfg, TODAY))


def why(m):
    return " · ".join(w for _, w in m.points)


def ids(rows):
    return [int(r.id, 16) for r in rows]


def section(rows, cfg, name):
    return next(s for s in page.sections(rows, cfg) if s.name == name)


def fold(s, name):
    return next((f for f in s.folds if name in f.name), page.Fold(name, []))


# -- the five sections ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title,kw,name",
    [
        ("AI hackathon", {}, "Hackathons"),
        ("Case competition 2027", {}, "Hackathons"),
        ("Networking event at Acme", {}, "Events"),
        ("Spring week 2027", {}, "Events"),
        ("AI Safety Fellowship", {}, "Projects"),
        ("Amanuens i maskininlärning", {}, "Projects"),
        ("Research Assistant, part-time", {}, "Projects"),
        ("Research Fellow", {"kind": "part_time"}, "Projects"),
        ("AI Research Intern", {}, "Internships"),
        ("Amanuens internship", {}, "Internships"),
        ("Working student, strategy", {}, "Jobs"),
        ("Founder's Associate", {}, "Jobs"),
        ("Graduate programme", {}, "Jobs"),
        ("Data Engineer", {"hours": "full_time"}, "Jobs"),
    ],
)
def test_each_kind_has_its_section(cfg, title, kw, name):
    assert match(cfg, title, **kw).section == name


def test_every_opening_is_in_exactly_one_section(cfg):
    kinds = cfg["points"]["kind"]
    rows = [row(cfg, "Something", n, kind=k) for n, k in enumerate(kinds, 1)]
    rows += [row(cfg, "Something", 50 + n, kind=k, places=["Oslo"]) for n, k in enumerate(kinds)]
    placed = [
        i
        for s in page.sections(rows, cfg)
        for part in (s.main, *(f.rows for f in s.folds))
        for i in ids(part)
    ]
    assert sorted(placed) == sorted(ids(rows))
    assert [s.name for s in page.sections(rows, cfg)] == list(cfg["sections"])
    home = ["Hackathons", "Events", "Projects", "Internships"]
    assert list(cfg["sections"]) == [*home, "International internships", "Jobs"]


def test_a_kind_without_a_section_or_in_two_is_a_config_error(tmp_path):
    text = open("config.yaml").read()
    for old, new in (("[hackathon, competition]", "[hackathon]"), ("[internship]", "[event]")):
        (tmp_path / "config.yaml").write_text(text.replace(old, new, 1))
        with pytest.raises(ConfigError, match="sections"):
            load_config(tmp_path / "config.yaml", "my.example.yaml")


def test_an_event_elsewhere_needs_the_points_and_is_otherwise_saved(cfg):
    rows = [
        row(cfg, "Networking event", 1, field="other"),  # Stockholm, few points
        row(cfg, "Networking event", 2, field="other", places=[], remote=True),
        row(cfg, "Networking event", 3, field="other", places=["Oslo"]),
        row(cfg, "Networking event", 4, places=["Oslo"], field="vc_startup"),
    ]
    cfg["weak_below"] = 30
    assert [r.match.score >= 30 for r in rows] == [False, False, False, True]
    events = section(rows, cfg, "Events")
    assert set(ids(events.main)) == {1, 2, 4}
    assert ids(fold(events, "elsewhere").rows) == [3]


def test_closing_soon_is_a_list_of_links_into_the_sections(cfg):
    soon = Deadline("date", date(2026, 12, 30), quote="Apply by 30 December")
    later = Deadline("date", date(2027, 2, 1), quote="Apply by 1 February")
    rows = [
        row(cfg, "AI Intern", 1, deadline=soon),
        row(cfg, "AI hackathon", 2, deadline=Deadline("date", date(2026, 12, 26), quote="26 Dec")),
        row(cfg, "AI Intern", 3, deadline=later),
        row(cfg, "Graduate programme", 4, deadline=soon),  # at the bottom, so not here
    ]
    assert ids(page.closing(rows, cfg, TODAY)) == [2, 1]
    html = page.render(rows, [], cfg, TODAY)
    assert html.index("Closing within 14 days") < html.index("<h2>Hackathons</h2>")
    assert html.count('href="#o-00000001"') == 1 and html.count('id="o-00000001"') == 1
    assert 'href="#o-00000003"' not in html and 'href="#o-00000004"' not in html


def test_the_page_shows_every_row_once_with_its_section(cfg):
    kinds = [k for k in cfg["points"]["kind"] if k != "job"]
    rows = [row(cfg, "Something", n, kind=k) for n, k in enumerate(kinds, 1)]
    html = page.render(rows, [], cfg, TODAY)
    found = re.findall(r'<article id="o-(\w+)"', html)
    assert sorted(found) == sorted(r.id for r in rows)
    for name in cfg["sections"]:
        assert html.count(f"<h2>{name}</h2>") == 1


# -- the weights -------------------------------------------------------------------------------


def test_your_own_field_points_go_over_the_public_ones(tmp_path):
    mine = tmp_path / "my.yaml"
    example = open("my.example.yaml").read()
    mine.write_text(example.replace("field_points: {}", "field_points: {finance: 3}"))
    public = load_config("config.yaml", "my.example.yaml")["points"]["field"]
    assert load_config("config.yaml", mine)["points"]["field"] == public | {"finance": 3}


def test_a_field_that_does_not_exist_is_an_error(tmp_path):
    mine = tmp_path / "my.yaml"
    example = open("my.example.yaml").read()
    mine.write_text(example.replace("field_points: {}", "field_points: {banking: 3}"))
    with pytest.raises(ConfigError, match="banking"):
        load_config("config.yaml", mine)


def test_research_assistant_roles_rank_lower_but_stay(cfg):
    lab = match(cfg, "Forskningsamanuens i marin robotik")
    assert isinstance(lab, Match) and 40 <= lab.score <= 50
    office = match(cfg, "Amanuens Språkstudion", field="other", only_my_fields=True)
    assert isinstance(office, Match)


def test_no_opening_disappears_because_a_weight_changed(cfg):
    titles = [
        ("Amanuens Språkstudion", {"field": "other", "only_my_fields": True}),
        ("Studentmedarbetare till museet", {"field": "other", "only_my_fields": True}),
        ("Extrajobb inom ekonomi, business", {"field": "other", "only_my_fields": True}),
        ("AI Intern", {"places": ["London or New York"]}),
        ("AI Intern", {"places": ["London", "New York"]}),
        ("AI Intern", {"places": ["Oslo"]}),
        ("Data Engineer", {"hours": "full_time"}),
        ("Founder's Associate", {"places": [], "remote": True}),
    ]
    before = [type(match(cfg, t, **kw)) for t, kw in titles]
    assert before == [Match] * len(titles)
    for value in (-50, 0, 50):
        changed = copy.deepcopy(cfg)
        for r in changed["title_points"]:
            r["points"] = value
        for group in ("field", "place", "kind"):
            changed["points"][group] = dict.fromkeys(changed["points"][group], value)
        changed["points"] |= {
            k: value for k, v in changed["points"].items() if isinstance(v, int) and k != "bottom"
        }
        assert [type(match(changed, t, **kw)) for t, kw in titles] == before, value


# -- summer 2027 ---------------------------------------------------------------------------------
# The example calendar: a trip 5 August – 5 September 2027, and 8 weeks at most.


def test_up_to_eight_weeks_in_summer_ranks_normally(cfg):
    m = match(cfg, "Summer intern 2027", "An 8-week internship")
    assert not m.bottom and not m.ask and "8 weeks" in why(m)


def test_longer_without_fixed_dates_is_something_to_ask_about(cfg):
    for text in ("A 12-week internship", "A 6-month internship"):
        m = match(cfg, "Summer intern 2027", text)
        assert m.ask and not m.bottom and "ask" in why(m), text
    either = match(
        cfg, "Software Intern 2027", "A 12-week internship in spring 2027 or summer 2027"
    )
    assert either.ask and not either.bottom
    rows = [Row("a", m), Row("b", match(cfg, "Summer intern 2027", "An 8-week internship"))]
    s = section(rows, cfg, "Internships")
    assert [r.id for r in s.main] == ["b"]
    assert [r.id for r in fold(s, "Ask about dates").rows] == ["a"]


def test_fixed_dates_decide_when_there_are_any(cfg):
    def summer(start, end, **kw):
        kw = {"kind": "programme", "starts": start, "ends": end} | kw
        return match(cfg, "AI Safety programme", **kw)

    early = summer(date(2027, 5, 10), date(2027, 7, 15))
    assert not early.bottom and not early.ask
    long_but_fits = summer(date(2027, 5, 26), date(2027, 7, 18))
    assert not long_but_fits.bottom and not long_but_fits.ask
    clash = summer(date(2027, 6, 1), date(2027, 8, 20))
    assert clash.bottom and not clash.ask and "clashes with a trip" in why(clash)
    remote = summer(date(2027, 6, 1), date(2027, 8, 20), places=[], remote=True)
    assert remote.bottom
    part_time = summer(
        date(2027, 6, 1), date(2027, 8, 20), places=[], remote=True, hours="part_time"
    )
    assert not part_time.bottom


def test_a_start_and_a_length_are_fixed_dates_too(cfg):
    m = match(cfg, "AI Intern", "A 12-week internship", starts=date(2027, 6, 7))
    assert m.bottom and "clashes with a trip" in why(m)
    m = match(cfg, "AI Intern", "A 6-week internship", starts=date(2027, 6, 7))
    assert not m.bottom and not m.ask


# -- full-time jobs ------------------------------------------------------------------------------


def job(cfg, title="Data Engineer", text="", **kw):
    return match(cfg, title, text, **({"hours": "full_time"} | kw))


def test_a_full_time_job_in_my_fields_at_home_is_shown(cfg):
    for kw in ({}, {"places": [], "remote": True}, {"field": "finance"}, {"hours": None}):
        m = job(cfg, **kw)
        assert isinstance(m, Match) and m.kind == "job" and m.full_time, kw
    assert isinstance(job(cfg, places=["Berlin"]), Left)
    assert isinstance(job(cfg, field="other", title="Chef"), Left)
    assert isinstance(job(cfg, field="consulting"), Left)


@pytest.mark.parametrize("title", ["Senior Data Engineer", "Head of Growth", "Engineering Manager"])
def test_senior_jobs_are_out(cfg, title):
    assert isinstance(job(cfg, title), Left)


@pytest.mark.parametrize(
    "text,out",
    [
        ("5+ years of experience in application security", True),
        ("At least 3 years of professional experience", True),
        ("cirka 3–5 års erfarenhet av compliance", True),
        ("Minimum three years of clinical experience in ultrasound", True),
        ("Have 4+ years of post-qualification experience at a law firm", True),
        ("Several years of experience in sales", True),
        ("Du har flera års erfarenhet av försäljning", True),
        ("Experience: 5+ years in B2B sales", True),
        ("Extensive hands-on experience in production engineering", True),
        ("Gedigen erfarenhet av redovisning", True),
        ("Extensive experience is not required", False),
        ("1–3 years of experience in regulatory affairs", False),
        ("At least 2 years of professional experience", False),
        ("You don’t need years of sales experience", False),
        ("5+ years of experience is a plus", False),
        ("Over the past 10 years we have built an experience people love", False),
        ("Our founders have 20 years of experience in fintech", False),
        ("", False),
    ],
)
def test_jobs_that_want_three_years_of_experience_are_out(cfg, text, out):
    assert isinstance(job(cfg, text=text), Left) is out


def test_junior_jobs_come_first(cfg):
    junior = job(cfg, "Junior Data Engineer")
    unsaid = job(cfg)
    assert junior.score > unsaid.score and "junior" in why(junior)
    assert "experience not stated" in why(unsaid)
    assert "junior" in why(job(cfg, text="We're looking for three junior data engineers"))
    for text in ("Mentor and support junior engineers", "You will lead a team of junior analysts"):
        assert "junior" not in why(job(cfg, text=text)), text


def test_full_time_jobs_have_their_own_fold_of_ten_at_most(cfg):
    rows = [row(cfg, "Data Engineer", n, hours="full_time", org=f"Acme {n}") for n in range(1, 15)]
    rows += [row(cfg, "Working student, data", 20), row(cfg, "Founder's Associate", 21)]
    jobs = section(rows, cfg, "Jobs")
    assert ids(jobs.main) == [20]
    full = fold(jobs, "Full-time")
    assert "pausing a programme" in full.name
    assert len(full.rows) == 10 and ids(full.rows)[0] == 21
    assert full.more == 5
    assert "5 more" in page.render(rows, [], cfg, TODAY)


def test_a_part_time_founders_associate_is_not_full_time(cfg):
    m = match(cfg, "Founder's Associate", hours="part_time")
    assert not m.full_time and m.section == "Jobs"


def test_a_part_time_job_in_my_fields_is_with_the_part_time_ones(cfg):
    for kw in ({"hours": "part_time"}, {"hours": None, "text": "You work 15 hours per week"}):
        m = match(cfg, "Machine Learning Engineer", places=[], remote=True, **kw)
        assert isinstance(m, Match) and m.kind == "part_time" and not m.full_time, kw
        assert judge(m.opening, cfg, TODAY).kind == "part_time"  # and the same when read back
    wants = "15 hours per week. 5+ years of experience in ML"
    assert isinstance(match(cfg, "Machine Learning Engineer", wants), Left)
    assert isinstance(match(cfg, "Chef", hours="part_time", field="other"), Left)


def test_judging_what_was_saved_gives_the_same_answer(cfg):
    for kw in ({"hours": "full_time"}, {"hours": "part_time"}, {"hours": None}):
        for text in ("", "You work 15 hours per week", "Passar vid sidan av studier"):
            first = match(cfg, "Data Engineer", text, **kw)
            if isinstance(first, Match):
                again = judge(first.opening, cfg, TODAY)
                assert (again.kind, again.score, again.section) == (
                    first.kind,
                    first.score,
                    first.section,
                )


def test_a_source_counts_only_what_the_page_shows(cfg):
    rows = [row(cfg, "Data Engineer", n, hours="full_time", org=f"Acme {n}") for n in range(1, 15)]
    assert len(page.on_page(rows, cfg)) == 10


def test_the_report_counts_the_stockholm_events_that_fit(cfg):
    def event(title, place="Stockholm, Sweden", field="tech_ai"):
        return match(
            cfg, title, kind="event", places=[place], field=field, starts=date(2027, 5, 17)
        )

    found = [
        event("AI fokus 2027"),
        event("Nordic PGDay 2027", field="other"),  # in Stockholm, but under 30 points
        event("AI Summit", place="Berlin, Germany"),
    ]
    rows = [Row(str(n), m) for n, m in enumerate(found)]
    assert (
        run.stockholm_events(rows, cfg) == "events in Stockholm: 2 ahead, 1 with 30 points or more"
    )
