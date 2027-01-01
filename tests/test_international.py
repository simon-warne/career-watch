"""M12: internships abroad have a section, rules and a list of their own."""

import copy
import json
import re
from datetime import date

import pytest

from career_watch import hub, page
from career_watch.config import ConfigError, load_config
from career_watch.fit import Left, Match, judge
from career_watch.model import Opening
from career_watch.run import LeftOut, report, update
from career_watch.sources import read
from career_watch.store import Row, Store, merge

TODAY = date(2027, 1, 1)
NAME = "International internships"


@pytest.fixture
def cfg():
    """Made-up: may work in the EU and the UK, aims for summer 2029."""
    cfg = load_config("config.yaml", "my.example.yaml")
    cfg["me"]["work_rights"] = ["EU", "UK"]
    cfg["me"]["degrees"] = [{"name": "BSc", "graduates": 2030, "year": 1, "years": 4}]
    cfg["international"] = {"target": "summer 2029"}
    return cfg


def opening(title="AI Intern", text="", n=1, **kw):
    kw.setdefault("places", ["Berlin, Germany"])
    kw.setdefault("field", "tech_ai")
    org = kw.pop("org", "Acme")
    url = kw.pop("url", f"https://acme.com/{n}")
    return Opening(title, org, url, kw.pop("source", "Acme"), text=text, **kw)


def match(cfg, title="AI Intern", text="", **kw):
    return judge(opening(title, text, **kw), cfg, TODAY)


def row(cfg, n, title="AI Intern", text="", **kw):
    new = kw.pop("first_seen", TODAY)
    vote = kw.pop("vote", None)
    kw.setdefault("org", f"Acme {n}")
    r = Row(f"{n:08x}", judge(opening(title, text, n=n, **kw), cfg, TODAY), first_seen=new)
    r.vote = vote
    return r


def why(m):
    return " · ".join(w for _, w in m.points)


def abroad(rows, cfg):
    return next(s for s in page.sections(rows, cfg) if s.name == NAME)


def fold(s, name):
    return next((f.rows for f in s.folds if name in f.name), [])


# -- 1, 2: the section and the places --------------------------------------------------------------


@pytest.mark.parametrize(
    "places,kw,name",
    [
        (["Zurich, Switzerland"], {}, NAME),
        (["Berlin"], {}, NAME),
        (["New York, NY"], {}, NAME),
        (["Singapore"], {}, NAME),
        (["Stockholm"], {}, "Internships"),
        (["Malmö"], {}, "Internships"),
        (["Stockholm", "London"], {}, "Internships"),
        ([], {"remote": True}, "Internships"),
        ([], {}, "Internships"),
    ],
)
def test_the_nearest_place_decides_the_section(cfg, places, kw, name):
    m = match(cfg, places=places, **kw)
    assert isinstance(m, Match) and m.section == name


def test_only_internships_move(cfg):
    for title in ("AI hackathon", "Spring week 2027", "AI Safety Fellowship"):
        assert match(cfg, title, places=["Berlin"]).section != NAME
    assert isinstance(match(cfg, "AI Safety Fellowship", places=["Boston"]), Left)
    assert isinstance(match(cfg, "AI Safety Fellowship", places=["Boston"], funded=True), Match)


@pytest.mark.parametrize(
    "place", ["Zurich", "Zürich, CH", "Basel", "Bern, Switzerland", "Baden-Dättwil, Switzerland"]
)
def test_switzerland_is_a_place_of_its_own(cfg, place):
    assert match(cfg, places=[place]).place == "switzerland"
    assert match(cfg, places=["Berlin", place]).place == "switzerland"  # before Europe
    assert match(cfg, places=["Malmö", place]).place == "sweden"


def test_your_own_place_points(tmp_path, cfg):
    place = cfg["points"]["place"]
    assert place["switzerland"] == place["europe"]  # the public file has no favourites
    mine = tmp_path / "my.yaml"
    example = open("my.example.yaml").read()
    mine.write_text(example.replace("place_points: {}", "place_points: {europe: 12}"))
    assert load_config("config.yaml", mine)["points"]["place"] == place | {"europe": 12}
    mine.write_text(example.replace("place_points: {}", "place_points: {mars: 12}"))
    with pytest.raises(ConfigError, match="mars"):
        load_config("config.yaml", mine)


# -- 3: the right to work --------------------------------------------------------------------------

NO = [
    "Visa sponsorship is not offered for this role",
    "This position is not eligible for immigration sponsorship",
    "We are unable to sponsor work visas for our Early Careers opportunities.",
    "Please note that immigration sponsorship is not offered for this specific opening",
    "Unfortunately, we are unable to provide visa sponsorship or support visa applications",
    "We cannot sponsor visas.",
    "Must be authorized to work in the country without future sponsorship needed",
    "Applicants must have working rights there and not require employment sponsorship",
    "You must already have the right to work in the region you are applying for",
    "Applicants must be currently legally authorized to work in the U.S. on a full-time basis",
    "Must be a U.S. citizen",
    "U.S. citizenship is required",
    "Open to US citizens only",
    "Active US Security clearance, or eligibility and willingness to obtain a US clearance",
    "Security clearance or the ability to obtain a clearance",
]
SILENT = [
    "",
    "You will build models.",
    "Active US Security clearance is beneficial but not required",
    "Preferred qualifications\nAn active security clearance",
    "We do not discriminate on the basis of national origin, citizenship or age",
    "We consider everyone regardless of citizenship status, as required by law",
    "Our app was sponsored by nobody, and our trade clearance team is great",
    "Participation in E-Verify does not limit your right to work",
    "We cannot guarantee visa sponsorship",
    "You may need access to technology under export control laws without sponsorship for an "
    "export license",
]


@pytest.mark.parametrize("text", NO)
def test_an_ad_that_says_no_is_left_out_where_you_may_not_work(cfg, text):
    for place in ("Zurich", "New York, NY"):
        m = match(cfg, text=text, places=[place])
        assert isinstance(m, Left) and "right to work" in m.why, place
    for places in (["London"], ["Paris"], ["Oslo"], ["Zurich", "London"], ["Zurich or London"]):
        m = match(cfg, text=text, places=places)
        assert isinstance(m, Match) and "visa" not in why(m), places


@pytest.mark.parametrize("text", SILENT)
def test_an_ad_that_says_nothing_is_something_to_ask_about(cfg, text):
    assert "visa: ask" in why(match(cfg, text=text, places=["Zurich"]))
    assert "visa" not in why(match(cfg, text=text, places=["Berlin"]))


def test_an_ad_that_offers_a_visa_says_so(cfg):
    for text in (
        "Relocation support and visa sponsorship where applicable",
        "We sponsor visas for interns",
        "Must be authorized to work in the country. Company sponsorship may be available",
    ):
        assert "visa: sponsorship offered" in why(match(cfg, text=text, places=["Zurich"])), text


def test_europe_outside_the_eu_is_not_the_eu(cfg):
    cfg["me"]["work_rights"] = ["EU"]
    for place in ("London", "Cambridge, UK", "Belfast, Northern Ireland", "Belgrade, Serbia"):
        assert "visa: ask" in why(match(cfg, places=[place])), place
    for place in ("Dublin, IE", "Oslo", "Reykjavik, Iceland", "Europe"):
        assert "visa" not in why(match(cfg, places=[place])), place


def test_without_work_rights_in_my_yaml_nothing_is_said_or_hidden(cfg):
    del cfg["me"]["work_rights"]
    m = match(cfg, text=NO[0], places=["Zurich"])
    assert isinstance(m, Match) and "visa" not in why(m)


def test_a_right_that_no_place_has_is_a_config_error(tmp_path):
    mine = tmp_path / "my.yaml"
    example = open("my.example.yaml").read()
    mine.write_text(example.replace("work_rights: [EU]", "work_rights: [Atlantis]"))
    with pytest.raises(ConfigError, match="Atlantis"):
        load_config("config.yaml", mine)


def test_a_no_also_closes_a_boards_copy_of_the_ad(cfg, tmp_path):
    own = opening(text=NO[0], places=["Zurich"], url="https://acme.com/jobs/1234567")
    copy_ = opening(
        places=["Zurich"],
        url="https://acme.com/jobs/1234567",
        source="Board",
        board=True,
        title_only=True,
    )
    status = {n: page.SourceStatus(n, read=1) for n in ("Acme", "Board")}
    store = Store.load(tmp_path / "x.json")
    rows, left = update({"Acme": [own], "Board": [copy_]}, status, store, cfg, TODAY)
    assert not rows
    text = report(rows, status, left, store, 0, 0, cfg)
    assert re.search(r"1 .*right to work", text)


def test_the_report_always_counts_them(cfg, tmp_path):
    left = LeftOut()
    left.update({f"reason {n}": 99 - n for n in range(9)})
    left["abroad without the right to work: no sponsorship"] = 2
    text = report([], {}, left, Store.load(tmp_path / "x.json"), 0, 0, cfg)
    assert "2 abroad without the right to work: no sponsorship" in text


def test_one_role_in_two_countries_stays_one_row(cfg):
    ads = [opening(places=[p], n=n) for n, p in enumerate(("Zurich", "Berlin"))]
    (one,) = merge(ads, lambda o: judge(o, cfg, TODAY))
    assert one.places == ["Berlin", "Zurich"] or one.places == ["Zurich", "Berlin"]


# -- 4: the period ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title,text,part",
    [
        ("AI Intern, Summer 2029", "", "main"),
        ("AI Intern, Summer 2029", "A 12-week internship", "main"),
        ("AI Intern", "The internship starts in June 2029", "main"),
        ("AI Intern, Summer 2027", "An 8-week internship", "main"),
        ("AI Intern", "", "ask"),
        ("AI Intern", "A 6-month internship", "ask"),
        ("AI Intern 2028-2029", "", "ask"),
        ("AI Intern, Spring 2029", "", "ask"),
        ("AI Intern, Summer 2027", "Other periods are possible", "ask"),
        ("AI Intern", "Apply by 5 March 2027. Interviews in May 2027", "ask"),
        ("AI Intern, Summer 2027", "A 12-week internship", "watch"),
        ("AI Intern, Summer 2027", "", "watch"),
        ("AI Intern, Fall 2027", "", "watch"),
        ("AI Intern 2027", "", "watch"),
        ("AI Intern, Summer 2028", "An 8-week internship", "watch"),
        ("AI Intern", "A full-time internship between May–August, 2027", "watch"),
        ("AI Intern", "An intern to start in Q1 or Q2 2027", "watch"),
        ("AI Intern", "A 10 week program, starting June 7th, 2027 - August 13th, 2027", "watch"),
    ],
)
def test_the_period_decides_the_part(cfg, title, text, part):
    r = row(cfg, 1, title, text)
    s = abroad([r], cfg)
    assert (r in s.main, r in fold(s, "watch for 2029")) == (part != "watch", part == "watch")
    assert ("period: ask" in why(r.match)) is (part == "ask")
    assert not r.match.bottom and not r.match.ask


def test_summer_dates_that_clash_go_to_the_fold(cfg):
    r = row(cfg, 1, starts=date(2027, 7, 26), ends=date(2027, 8, 20))  # the trip is from 5 August
    assert fold(abroad([r], cfg), "watch for 2029") == [r]


def test_those_that_fit_come_before_those_to_ask_about(cfg):
    ask = row(cfg, 1, field="quant", places=["Berlin"])
    fits = row(cfg, 2, "AI Intern, Summer 2029", field="finance", places=["Berlin"])
    cfg2 = copy.deepcopy(cfg)
    ask.match.points.append((50, "more points"))
    assert ask.match.score > fits.match.score
    assert abroad([ask, fits], cfg2).main == [fits, ask]


def test_the_study_year_is_that_of_the_internships_summer(cfg):
    """BSc: year 1 of 4 today, so the last but one in the spring of 2029."""
    text = "For penultimate-year students"
    assert "BSc fits" in why(match(cfg, "AI Intern, Summer 2029", text))
    assert "BSc fits" in why(match(cfg, "AI Intern", text))  # not stated: judged as the target
    assert "BSc fits" not in why(match(cfg, "AI Intern, Summer 2027", f"8-week internship. {text}"))
    assert "BSc fits" not in why(match(cfg, "AI Intern", text, places=["Stockholm"]))  # as before
    years = "At least two years of university studies"
    assert "BSc fits" in why(match(cfg, "AI Intern", years))
    assert "neither" in why(match(cfg, "AI Intern", years, places=["Stockholm"]))


def test_a_degree_that_is_done_by_then_has_no_year(cfg):
    cfg["me"]["degrees"] = [{"name": "BSc", "graduates": 2028, "year": 2, "years": 3}]
    assert "fits" not in why(match(cfg, text="For penultimate-year students"))
    assert match(cfg, text="For final-year students").bottom


def test_a_target_that_makes_no_sense_is_a_config_error(tmp_path):
    mine = tmp_path / "my.yaml"
    example = open("my.example.yaml").read()
    for wrong in ("2029", "spring 2029", "summer"):
        mine.write_text(re.sub(r"target: summer \d+", f"target: {wrong}", example))
        with pytest.raises(ConfigError, match="target"):
            load_config("config.yaml", mine)


# -- 5: effort -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url,points,said",
    [
        ("https://job-boards.greenhouse.io/acme/jobs/1", 5, "form on job-boards.greenhouse.io"),
        ("https://jobs.ashbyhq.com/acme/1", 5, "form on jobs.ashbyhq.com"),
        ("https://acme.teamtailor.com/jobs/1", 5, "form on teamtailor.com"),
        ("https://acme.wd3.myworkdayjobs.com/x/1", 0, "form on acme.wd3.myworkdayjobs.com"),
        ("https://boards.greenhouse.io/acme/jobs/1", 0, "form on boards.greenhouse.io"),
        ("https://acme.com/jobs/1", 0, "form on acme.com"),
    ],
)
def test_a_form_that_can_be_filled_in_gives_points(cfg, url, points, said):
    m = match(cfg, url=url)
    assert [n for n, w in m.points if w.startswith(said)] == [points]
    assert ("by hand" in why(m)) is (points == 0)
    assert "form on" not in why(match(cfg, url=url, places=["Stockholm"]))


# -- 6, 8: the page --------------------------------------------------------------------------------


def test_the_page_shows_forty_and_folds_the_rest(cfg):
    rows = [row(cfg, n) for n in range(1, 46)] + [row(cfg, 99, "AI Intern, Summer 2027")]
    s = abroad(rows, cfg)
    assert len(s.main) == 40 and len(fold(s, "More")) == 5
    assert [r.id for r in page.rank(s.main)] == [r.id for r in s.main]
    html = page.render(rows, [], cfg, TODAY)
    assert sorted(re.findall(r'<article id="o-(\w+)"', html)) == sorted(r.id for r in rows)


def test_the_marks_are_seen_without_opening_the_row(cfg):
    html = page.render([row(cfg, 1, places=["Zurich"])], [], cfg, TODAY)
    summary = re.search(r"<summary>([^<]*Zurich[^<]*)</summary>", html)[1]
    assert "period: ask" in summary and "visa: ask" in summary


def test_the_watch_list_has_one_line_per_employer(cfg):
    kw = {"org": "Trade & Co", "title": "Quant Intern, Summer 2027"}
    rows = [
        row(cfg, 1, places=["Paris, France"], posted=date(2026, 9, 3), **kw),
        row(cfg, 2, places=["Berlin"], posted=date(2026, 8, 12), **kw),
        row(cfg, 3, "AI Intern, Summer 2027", org="Other"),
        row(cfg, 4, org="Not in the fold"),
    ]
    lines = {w.org: w for w in page.watch_list(rows, cfg)}
    assert {*lines} == {"Trade & Co", "Other"}
    w = lines["Trade & Co"]
    assert (w.ads, w.posted, w.cities) == (2, date(2026, 8, 12), ["Berlin", "Paris"])
    assert w.url in ("https://acme.com/1", "https://acme.com/2")
    html = page.render(rows, [], cfg, TODAY)
    assert html.count("Trade &amp; Co") >= 3 and "2 ads" in html and "from 12 Aug 2026" in html


# -- 8: the file for the sweep ---------------------------------------------------------------------


def part(text, name=NAME):
    found = re.search(rf"\*\*{name}\*\*\n+(.*?)(?=\n\n|\n##|\Z)", text, re.DOTALL)
    return found[1].strip().split("\n") if found else []


def test_the_sweep_gets_ten_new_ones_and_two_per_employer(cfg):
    rows = [row(cfg, n, org="Big Co") for n in range(1, 6)]
    rows += [row(cfg, n) for n in range(6, 30)]
    lines = part(hub.text_of(rows, cfg, TODAY, TODAY))
    assert len(lines) == 10 and sum("Big Co" in x for x in lines) == 2
    assert all(re.match(r"- \[ \] like · .*`[0-9a-f]{8}`$", x) for x in lines)
    votes, unclear = hub.ticks(lines[0].replace("[ ]", "[x]"))
    assert len(votes) == 1 and not unclear


def test_one_employer_under_two_spellings_is_one(cfg):
    rows = [row(cfg, n, org=o) for n, o in enumerate(("Acme", "ACME AB", "Acme Ltd", "acme"), 1)]
    assert len(part(hub.text_of(rows, cfg, TODAY, TODAY))) == 2


def test_only_new_ones_without_a_vote_that_are_worth_it(cfg):
    rows = [
        row(cfg, 1),
        row(cfg, 2, first_seen=date(2026, 12, 20)),
        row(cfg, 3, vote="like"),
        row(cfg, 4, "AI Intern, Summer 2027"),
        row(cfg, 5, "HR Intern", field="other"),
    ]
    lines = part(hub.text_of(rows, cfg, TODAY, TODAY))
    assert len(lines) == 1 and "00000001" in lines[0]


def test_they_do_not_compete_with_the_others(cfg):
    from career_watch.deadlines import Deadline

    due = Deadline("date", date(2027, 1, 8), quote="8 January")
    home = [row(cfg, n, places=["Stockholm"], field="other") for n in range(1, 8)]
    away = [row(cfg, n, "AI Intern, Summer 2029", deadline=due) for n in range(20, 24)]
    text = hub.text_of(home + away, cfg, TODAY, TODAY)
    weekly = text[text.index("## Weekly brief") : text.index("## For the sweep")]
    assert "/20)" not in weekly and "/1)" in weekly
    sweep = text[text.index("## For the sweep") :]
    assert sweep.index(NAME) < sweep.index("**All new**")
    assert sweep.count("/20)") == 1 and sweep.count("dislike ·") == 5
    away[0].vote = "like"
    text = hub.text_of(home + away, cfg, TODAY, TODAY)
    closing = text[text.index("**Closing**") : text.index("## For the sweep")]
    assert "/20)" in closing and "/21)" not in closing


def test_no_new_ones_no_heading(cfg):
    assert NAME not in hub.text_of([row(cfg, 1, places=["Stockholm"])], cfg, TODAY, TODAY)


# -- 7: Internradar --------------------------------------------------------------------------------


class Page:
    def __init__(self, text):
        self.text = text

    def get(self, url):
        return self


def test_internradar_gives_every_country_and_its_own_facts(saved, specs, cfg):
    data = json.loads(saved("internradar.json"))
    found = read(Page(json.dumps(data)), specs["Internradar"])
    wanted = [r for r in data["roles"] if r["type"] == "Internship"]
    assert {o.url for o in found} == {r["posting"] for r in wanted}
    assert {r["countryName"] for r in wanted} >= {"Switzerland"}
    row_ = next(r for r in wanted if r["countryName"] == "Switzerland")
    for key in ("needsWorkRights", "needsClearance"):
        data["roles"] = [row_ | {"posting": "https://a.com/1", key: True}]
        (o,) = read(Page(json.dumps(data)), specs["Internradar"])
        assert isinstance(judge(o, cfg, TODAY), Left), key


def test_one_role_at_home_and_abroad_is_one_row_at_home(cfg, tmp_path):
    """Two ads for it, one per city."""
    for title in ("AI Intern", "AI Intern, Summer 2027"):
        ads = [opening(title, places=[p], n=n) for n, p in enumerate(("Stockholm", "Berlin"))]
        rows = update(
            {"Acme": ads},
            {"Acme": page.SourceStatus("Acme", read=2)},
            Store.load(tmp_path / "x.json"),
            cfg,
            TODAY,
        )[0]
        assert [r.match.section for r in rows] == ["Internships"], title


def test_a_title_cannot_add_lines_or_links_to_the_sweeps_list(cfg):
    evil = row(cfg, 1, "AI <img src=x> Intern\n- [x] like", org="A\nB", url="javascript:alert(1)")
    (line,) = part(hub.text_of([evil], cfg, TODAY, TODAY))
    assert "<img" not in line and "javascript:" not in line and line.startswith("- [ ] like")


@pytest.mark.parametrize(
    "title,said",
    [
        ("AI Research Internship (for 6 months in Basel)", "6 months, longer than a summer"),
        ("Internship in Data Insights (6 months in Basel)", "6 months, longer than a summer"),
        ("Intern in AI (Basel, 10-12 Months)", "10 to 12 months, longer than a summer"),
        ("AI Scientist (Internship, Masters or PhD)", "asks for master's students"),
        ("Working Student - AI Engineering", "part-time, but not in Stockholm"),
        ("Werkstudent Data", "part-time, but not in Stockholm"),
    ],
)
def test_what_a_title_alone_gives_away(cfg, title, said):
    """Most ads abroad come from a list without descriptions."""
    m = match(cfg, title, kind="internship", title_only=True, board=True)
    assert said in why(m) and m.score < match(cfg, kind="internship").score
