"""One test per rule in PRD §3, with config.yaml as it is committed."""

from datetime import date
from pathlib import Path

import pytest

from career_watch.config import ConfigError, load_config
from career_watch.deadlines import Deadline, find_deadline
from career_watch.fit import Left, judge
from career_watch.model import Opening

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


def opening(title="Software Intern", place="Stockholm, Sweden", **kw):
    kw.setdefault("field", "tech_ai")
    return Opening(
        title, "Acme", "https://acme.se/1", "Acme", places=[place] if place else [], **kw
    )


def score(o, cfg):
    result = judge(o, cfg, TODAY)
    assert not isinstance(result, Left), result
    return result


def reasons(o, cfg):
    return " · ".join(why for _, why in score(o, cfg).points)


def test_every_field_you_follow_ranks_above_other(cfg):
    by_field = {f: score(opening("Intern", field=f), cfg).score for f in cfg["points"]["field"]}
    other = by_field.pop("other")
    assert len({*by_field.values()}) == 1 and min(by_field.values()) > other


@pytest.mark.parametrize(
    "place,tier",
    [
        ("Stockholm, Sweden", "stockholm"),
        ("Göteborg, Sverige", "sweden"),
        ("London, UK", "europe"),
        ("Cambridge, UK", "europe"),
        ("Cambridge, USA", "outside"),
        ("London, CA, America", "outside"),
        ("Honolulu, HI", "outside"),
        ("Remote", "remote"),
        ("Remote-Friendly, United States", "outside"),
        ("Atlantis", "unknown"),
        (None, "unknown"),
    ],
)
def test_places(cfg, place, tier):
    from career_watch.fit import place_tier

    assert place_tier(opening(place=place), cfg) == tier


def test_stockholm_then_sweden_then_europe(cfg):
    a, b, c = (score(opening(place=p), cfg).score for p in ("Stockholm", "Malmö", "Berlin"))
    assert a > b > c


def test_outside_europe_is_hidden_unless_an_internship_or_a_funded_programme(cfg):
    assert score(opening(place="New York, NY"), cfg).place == "outside"
    working = opening("Working student, data", "New York, NY")
    assert isinstance(judge(working, cfg, TODAY), Left)
    paid = opening("Research Fellowship", "Berkeley, USA", kind="programme", funded=True)
    unpaid = opening("Research Fellowship", "Berkeley, USA", kind="programme")
    assert score(paid, cfg).place == "outside"
    assert isinstance(judge(unpaid, cfg, TODAY), Left)


def test_the_best_of_several_places_counts(cfg):
    o = opening()
    o.places = ["New York, United States", "London, United Kingdom"]
    assert score(o, cfg).place == "europe"


@pytest.mark.parametrize(
    "text,ask",
    [
        ("A 4-week internship.", False),
        ("The internship lasts 10 weeks.", True),
        ("Duration: 3 months", True),
        ("Lovely office.", False),
    ],
)
def test_summer_2027_is_for_short_roles(cfg, text, ask):
    result = score(opening("Summer Internship 2027", text=text), cfg)
    assert result.ask is ask and not result.bottom


def test_unknown_summer_length_costs_a_little_and_says_so(cfg):
    short = score(opening("Intern, Summer 2027", text="A 4-week internship."), cfg)
    unknown = score(opening("Intern, Summer 2027"), cfg)
    assert short.score > unknown.score > -50
    assert "length not stated" in reasons(opening("Intern, Summer 2027"), cfg)


@pytest.mark.parametrize(
    "start,end,expected",
    [
        (date(2027, 6, 7), date(2027, 7, 9), "fits"),
        (date(2027, 6, 28), date(2027, 7, 20), "may clash"),
        (date(2027, 8, 9), date(2027, 8, 27), "clash"),
    ],
)
def test_a_busy_period(cfg, start, end, expected):
    o = opening("Summer school", kind="programme", starts=start, ends=end, hours="full_time")
    result, why = score(o, cfg), reasons(o, cfg)
    assert result.bottom is (expected == "clash")
    assert ("may clash with a trip" in why) is (expected == "may clash")
    assert ("clashes with a trip" in why) is (expected == "clash")


def test_events_before_the_chosen_day_rank_down(cfg):
    early = opening("Hackathon", kind="hackathon", starts=date(2027, 1, 9))
    late = opening("Hackathon", kind="hackathon", starts=date(2027, 1, 16))
    assert score(early, cfg).score < score(late, cfg).score


def test_part_time_counts_at_home_only(cfg):
    home = score(opening("Studentmedarbetare", hours="part_time"), cfg)
    away = score(opening("Working Student", "Berlin", hours="part_time"), cfg)
    assert home.kind == away.kind == "part_time"
    assert home.score > 50 > away.score


def test_full_time_in_spring_2027_ranks_down(cfg):
    spring = score(opening("Investment Internship - Spring 2027"), cfg)
    autumn = score(opening("Investment Internship - Autumn 2027"), cfg)
    assert autumn.score - spring.score == -cfg["points"]["full_time_in_term"]


@pytest.mark.parametrize(
    "text,fits",
    [
        ("You are graduating in 2028.", "BSc"),
        ("Expected graduation between December 2028 and summer 2031.", "MSc"),
        ("Open to penultimate year students.", "BSc"),
        ("For first-year students at any university.", "MSc"),
    ],
)
def test_either_degree_counts_and_the_list_says_which(cfg, text, fits):
    o = opening(text=text)
    assert fits in reasons(o, cfg) and not score(o, cfg).bottom


@pytest.mark.parametrize(
    "title,text",
    [
        ("Software Intern", "You graduate in 2027 at the latest: graduation in spring 2027."),
        ("Software Intern", "For final-year students."),
        ("Graduate Software Engineer 2027", ""),
        ("Trainee Program 2027", ""),
    ],
)
def test_final_year_and_graduate_roles_go_to_the_bottom(cfg, title, text):
    assert score(opening(title, text=text), cfg).bottom


def test_study_levels_given_as_data(cfg):
    comp = {"kind": "competition", "place": None, "remote": True, "board": True}
    assert not score(opening("Case", levels=["Bachelor", "Master"], **comp), cfg).bottom
    assert score(opening("Case", levels=["Master", "PhD"], **comp), cfg).bottom
    assert isinstance(
        judge(opening("Case", levels=["High school Students"], **comp), cfg, TODAY), Left
    )


@pytest.mark.parametrize(
    "title", ["Senior Engineer", "Backend Engineer", "PhD Research Intern", "LIA-praktik: sälj"]
)
def test_what_is_not_for_students_is_left_out(cfg, title):
    assert isinstance(judge(opening(title, "Berlin"), cfg, TODAY), Left)


def test_a_passed_deadline_is_left_out_but_today_is_not(cfg):
    past = Deadline("date", date(2026, 12, 22), quote="x")
    today = Deadline("date", TODAY, quote="x")
    assert isinstance(judge(opening(deadline=past), cfg, TODAY), Left)
    score(opening(deadline=today), cfg)


def test_a_yearless_date_that_seems_passed_goes_to_the_bottom_but_stays_unknown(cfg):
    d = find_deadline("Apply no later than December 20th by sending your CV")
    o = opening(deadline=d, posted=date(2026, 12, 1))
    assert o.deadline.status == "unknown"
    assert "probably closed" in reasons(o, cfg) and score(o, cfg).bottom


def test_a_deadline_before_the_posting_date_is_a_typo_not_a_deadline(cfg):
    d = Deadline("date", date(2026, 1, 17), quote="deadline: 17.1.2026")
    result = score(opening(deadline=d, posted=date(2026, 12, 15)), cfg)
    assert result.opening.deadline.status == "unknown"
    assert "17.1.2026" in result.opening.deadline.note


def test_a_season_that_has_started_is_left_out(cfg):
    assert isinstance(judge(opening("Intern, Summer 2026"), cfg, TODAY), Left)


def test_weights_change_the_order_without_code(cfg):
    a, b = opening(place="Stockholm"), opening(place="London, UK")
    assert score(a, cfg).score > score(b, cfg).score
    cfg["points"]["place"]["europe"] = 99
    assert score(a, cfg).score < score(b, cfg).score


def test_the_score_is_the_sum_of_the_reasons_shown(cfg):
    result = score(opening("AI Startup Intern, Summer 2027", text="A 4-week internship."), cfg)
    assert result.score == sum(p for p, _ in result.points) and len(result.points) >= 4


@pytest.mark.parametrize(
    "title,why",
    [
        ("Brand Intern - Italian Speaker", "asks for Italian"),
        ("Finsktalande studentmedarbetare", "asks for Finnish"),
        ("Intern, German speaking", "asks for German"),
        ("Intern, English speaking", None),
        ("Can You Speak for a Minute? (competition)", None),
    ],
)
def test_other_languages(cfg, title, why):
    said = reasons(opening(title), cfg)
    assert (why in said) if why else ("asks for" not in said)


@pytest.mark.parametrize(
    "title,shown",
    [
        ("Extrajobb som städare", False),
        ("Skåpbilschaufför, extrajobb", False),
        ("Extrajobb som AI-utvecklare", True),
        ("Forskningsamanuens i marin robotik", True),
        ("Studentmedarbetare till kansliet", True),
    ],
)
def test_the_public_job_board_only_shows_part_time_work_in_my_fields(cfg, title, shown):
    o = opening(title, field="other", board=True, only_my_fields=True, hours="part_time")
    assert isinstance(judge(o, cfg, TODAY), Left) is not shown


def test_a_graduated_internship_is_for_graduates(cfg):
    m = judge(opening("Graduated Internship (12 months)"), cfg, TODAY)
    assert m.score < cfg["weak_below"] and (-100, "for graduates") in m.points


def test_a_key_written_twice_in_the_config_is_an_error(tmp_path):
    text = Path("config.yaml").read_text()
    (tmp_path / "c.yaml").write_text(text + "\nweak_below: 5\n")
    with pytest.raises(ConfigError, match="weak_below"):
        load_config(tmp_path / "c.yaml")


def test_a_deadline_a_year_too_early_for_its_title_is_unknown_not_passed(cfg):
    due = find_deadline("Application deadline: 17.1.2026")
    m = judge(opening("Internship Program 2027", deadline=due), cfg, TODAY)
    assert m.opening.deadline.status == "unknown" and "17.1.2026" in m.opening.deadline.note
    really = judge(opening("Internship Program", deadline=due), cfg, TODAY)
    assert really == Left("deadline passed")


def test_part_time_work_outside_my_fields_ranks_below_the_same_in_them(cfg):
    plain = score(opening("Studentmedarbetare", field="other", board=True), cfg)
    tech = score(opening("Studentmedarbetare, robotik", field="other", board=True), cfg)
    assert plain.score < cfg["weak_below"] < tech.score
    assert "part-time, but outside your fields" in [why for _, why in plain.points]
