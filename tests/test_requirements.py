"""What a listing demands, in the words of real listings that the M4 check caught us missing."""

from dataclasses import replace
from datetime import date

import pytest

from career_watch.config import load_config
from career_watch.fit import judge
from career_watch.model import Opening
from career_watch.sources.boards import organiser
from career_watch.sources.feeds import deadline

TODAY = date(2026, 12, 23)


@pytest.fixture
def cfg():
    return load_config("config.yaml", "my.example.yaml")


def match(cfg, text="", title="Intern", **kw):
    kw.setdefault("places", ["Malmö, Sweden"])
    o = Opening(title, "Acme", "https://acme.se/1", "Acme", text=text, field="tech_ai", **kw)
    return judge(o, cfg, TODAY)


def why(m):
    return " · ".join(w for _, w in m.points)


@pytest.mark.parametrize(
    "text,language",
    [
        ("You’re fluent in both Serbian and English (C1)", "Serbian"),
        ("Ausgezeichnete deutsche Sprachkenntnisse (C1/C2-Niveau) sowie Englisch", "German"),
        ("Fließende Deutschkenntnisse (C2-Niveau) sowie sichere Englischkenntnisse", "German"),
        ("Excellente maîtrise du français et de l'anglais", "French"),
        ("Native-level Finnish and fluent English", "Finnish"),
        ("Proficiency in English and German (C1), other European languages beneficial", "German"),
        ("French native, strong written communication skills in English", "French"),
        ("You have an excellent background and fluency in English and Danish", "Danish"),
        ("Fluency in Arabic, both written and spoken, is essential", "Arabic"),
        ("Very good spoken and written English (German is a plus)", None),
        ("Fluent in English. Other languages such as German or French are an advantage", None),
        ("Fluent in German or English", None),
        ("You are fluent in English and Swedish", None),
        ("You polish our decks and are fluent in English", None),
        ("Our proficient team sits in the German office", None),
    ],
)
def test_a_language_the_text_demands(cfg, text, language):
    said = why(match(cfg, text))
    assert (f"asks for {language}" in said) if language else ("asks for" not in said)


def test_masters_students_graduating_in_a_year_that_only_fits_the_bachelor(cfg):
    imc = (
        "Current university student pursuing a PhD or Master’s degree in Computer Science, "
        "Machine Learning or a related quantitative field, and graduating in 2028"
    )
    optiver = (
        "Student working toward a Master's degree in Electrical Engineering, with the ability to "
        "work full-time upon graduation in 2028"
    )
    for text in (imc, optiver):
        m = match(cfg, text)
        assert m.bottom and "BSc" not in why(m) and "master" in why(m)
    assert not match(cfg, "Pursuing a Bachelor's or Master's degree, graduating in 2028").bottom
    m = match(cfg, "Currently enrolled in a Master's program, graduating in 2031")
    assert not m.bottom and "MSc fits" in why(m)


def test_the_final_year_of_a_masters_degree(cfg):
    assert match(cfg, "Currently in the final year of a Master’s degree in Computer Science").bottom


def test_two_halves_of_a_year_are_no_term(cfg):
    text = "part-time/full-time Interns for a 5-6 month period, starting in January or August 2027"
    m = match(cfg, text, "Private Equity Internship H1 & H2 2027", places=["Stockholm"])
    assert "during term" not in why(m)


def test_a_date_without_a_year_that_has_passed_is_probably_closed(cfg):
    from career_watch.deadlines import find_deadline

    due = find_deadline("Final deadline: September 30.")
    m = match(cfg, deadline=due, posted=date(2026, 9, 17))
    assert m.bottom and "probably closed" in why(m) and m.opening.deadline.status == "unknown"


def test_long_internships_say_so(cfg):
    long = match(cfg, "You are available for at least 6 months")
    assert "6 months" in why(long) and long.score < match(cfg).score
    part = match(cfg, "You are available for at least 6 months", hours="part_time")
    assert part.score == match(cfg, hours="part_time").score  # shown, but it costs nothing


def test_remote_work_tied_to_another_country(cfg):
    text = "Fully remote work. Please note that all work must be performed from Serbia only."
    m = match(cfg, text, "Support Associate (Part-Time, Remote)", remote=True, places=[])
    assert "only from Serbia" in why(m)
    m = match(cfg, "Our team works from Berlin and Paris.", remote=True, places=[])
    assert "only from" not in why(m)


def test_programmes_for_somebody_else(cfg):
    for text in (
        "Program by the Centre for Effective Altruism (CEA) helping experienced professionals",
        "For security professionals looking to secure frontier AI systems.",
        "For early-career researchers from or based in a Mediterranean country.",
        "For law students, professionals, and academics working on US AI law",
    ):
        with_text = match(cfg, text, "AI Fellowship", kind="programme", places=[], remote=True)
        plain = match(cfg, "", "AI Fellowship", kind="programme", places=[], remote=True)
        assert with_text.score <= plain.score - 25, text


@pytest.mark.parametrize(
    "text,name",
    [
        ("Program by Kairos where students and professionals", "Kairos"),
        (
            "Program by the Centre for Effective Altruism (CEA) helping",
            "Centre for Effective Altruism",
        ),
        (
            "Program by Kairos and Constellation for AI safety generalists",
            "Kairos and Constellation",
        ),
        (
            "Fellowship by the Centre for the Governance of AI (GovAI) where",
            "Centre for the Governance of AI",
        ),
        (
            "Run by the Mathematical AI Safety Institute (MAISI) and the",
            "Mathematical AI Safety Institute",
        ),
        ("Program from the Institute for Law & AI supporting law", "Institute for Law & AI"),
        ("Program by EuroMedAI for early-career researchers", "EuroMedAI"),
        ("Small teams work on concrete AI safety projects, guided by a project lead", ""),
        ("Fellows own one mentored project on reward hacking", ""),
    ],
)
def test_the_organiser_named_in_a_description(text, name):
    assert organiser(text) == name


def test_the_closing_time_when_the_date_comes_as_data():
    text = (
        "Ansökan ska vara högskolan tillhanda senast sista ansökningsdagen vid midnatt, CET/CEST "
        "(CentralEuropean Time/Central European Summer Time)."
    )
    d = deadline(text, "application_deadline", "2027-01-10T23:59:59")
    assert (d.day, d.time) == (date(2027, 1, 10), "midnight CET/CEST")
    assert "vid midnatt" in d.quote
    assert deadline("Vi öppnar kl. 08.00", "application_deadline", "2027-01-10").time is None
    both = deadline("Apply by 10 January 2027 at 17:00", "application_deadline", "2027-01-10")
    assert both.time == "17:00"


def test_facts_read_by_hand_correct_a_listing(cfg):
    cfg["by_hand"] = [
        {
            "url": "https://www.acme.se/1/",
            "read": date(2026, 12, 23),
            "org": "Acme Labs",
            "kind": "part_time",
            "deadline": {"day": date(2027, 1, 5), "quote": "Please apply by 5 January 2027"},
            "points": -25,
            "why": "aimed at postdocs",
        }
    ]
    m = match(cfg, title="Research Fellow")
    assert (m.kind, m.opening.org, m.opening.deadline.day) == (
        "part_time",
        "Acme Labs",
        date(2027, 1, 5),
    )
    assert "read by hand on 2026-12-23" in m.opening.deadline.note and "aimed at postdocs" in why(m)
    cfg["by_hand"][0] |= {"closed": "applications closed in October"}
    assert match(cfg, title="Research Fellow").bottom


def test_a_source_that_is_often_out_of_date_ranks_lower(cfg):
    o = match(cfg).opening
    trusted = judge(o, cfg, TODAY)
    doubted = judge(replace(o, source="Himalayas", links=[]), cfg, TODAY)
    assert doubted.score < trusted.score and "often old" in why(doubted)


def test_facts_read_by_hand_also_match_a_bare_homepage(cfg):
    due = {"day": date(2027, 1, 13), "time": "end of day", "quote": "Apply by January 13"}
    cfg["by_hand"] = [{"url": "https://sparai.org/", "read": TODAY, "deadline": due}]
    at = {"places": [], "field": "tech_ai", "remote": True}
    spar = judge(Opening("SPAR Fellowship", "Kairos", "https://sparai.org", "B", **at), cfg, TODAY)
    assert spar.opening.deadline.time == "end of day"
    other = Opening("SPAR Fellowship", "Kairos", "https://sparai.org/mentors", "B", **at)
    assert judge(other, cfg, TODAY).opening.deadline.status == "unknown"


# -- what the recheck found still wrong ---------------------------------------------------------


def test_the_text_is_read_even_if_the_title_names_a_language(cfg):
    wolt = "You're fluent in both Serbian and English (C1)"
    said = why(match(cfg, wolt, "English speaking Support Associate, student", hours="part_time"))
    assert "asks for Serbian" in said
    finn = "fließende Deutschkenntnisse (C1/C2)"
    assert "German, a requirement" in why(match(cfg, finn, "Werkstudent Kundenservice"))


def test_remote_work_tied_to_the_country_it_is_listed_in(cfg):
    text = "Fully remote work. All work must be performed from Serbia only."
    m = match(cfg, text, "Support Associate, student", hours="part_time", places=["Belgrade"])
    assert "only from Serbia" in why(m)


def test_an_easy_entry_bar_says_nothing_if_it_is_for_somebody_else(cfg):
    text = "Program by CEA helping experienced professionals"
    m = match(cfg, text, "AI bootcamp", kind="programme", entry_bar="Low")
    assert "entry bar" not in why(m) and "experienced professional" in why(m)


def test_a_long_internship_is_not_called_full_time_unless_stated(cfg):
    said = why(match(cfg, "You are available for at least 6 months"))
    assert "6 months" in said and "full-time" not in said


def test_rows_read_by_hand_that_match_nothing_are_reported(cfg):
    from career_watch.fit import unused_by_hand

    listed = [Opening("AI Intern", "Acme", "https://acme.se/1", "Acme")]
    rows = [{"url": u, "read": TODAY} for u in ("https://acme.se/1/", "https://gone.se/2")]
    assert unused_by_hand(listed, {"by_hand": rows}) == ["https://gone.se/2"]
