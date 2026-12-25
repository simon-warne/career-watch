"""PRD §7: a deadline is what the source says, or unknown. Never guessed."""

from datetime import date

import pytest

from career_watch.deadlines import Deadline, find_deadline

KNOWN = [
    ("Applications are now open, with a deadline of March 28th, 2027. To apply", date(2027, 3, 28)),
    ("You can apply for the case study by February 26th, 2027 via the form", date(2027, 2, 26)),
    ("Application deadline: 13.01.2027 / Event date: 20.01.2027", date(2027, 1, 13)),
    ("Application Deadline: 10 January 2027 Expected Start Date: February 2027", date(2027, 1, 10)),
    ("Sista ansökningsdag är den 31 januari 2027.", date(2027, 1, 31)),
    ("Ansök senast 2027-02-01.", date(2027, 2, 1)),
    ("Applications close on Friday 5 February 2027", date(2027, 2, 5)),
    ("Please submit your application no later than Jan 9, 2027", date(2027, 1, 9)),
]


@pytest.mark.parametrize("text,day", KNOWN)
def test_a_stated_date_is_read_and_quoted(text, day):
    d = find_deadline(text)
    assert (d.status, d.day) == ("date", day)
    assert d.quote and d.quote in text


@pytest.mark.parametrize(
    "text,time",
    [
        ("Apply by 15 January 2027 at 23:59 CET.", "23:59 CET"),
        ("Deadline: January 15, 2027, 11:59 pm PT", "11:59 pm PT"),
        ("Ansök senast den 15 januari 2027 kl. 12.00", "12.00"),
        ("Apply by 15 January 2027. Interviews start at 09:00", None),
    ],
)
def test_the_time_is_kept_as_written_or_left_out(text, time):
    assert find_deadline(text).time == time


@pytest.mark.parametrize(
    "text",
    [
        "Apply by January 15 to be considered",  # no year
        "Application deadline: 03/04/2027",  # 3 April or March 4
        "Round 1 deadline: 5 January 2027. Round 2 deadline: 2 February 2027.",  # which one?
        "Deadline: end of January 2027",
        "Apply by 31 February 2027",  # no such day
    ],
)
def test_an_unclear_date_stays_unknown_but_is_shown(text):
    d = find_deadline(text)
    assert d.status == "unknown" and d.day is None
    assert d.note


@pytest.mark.parametrize(
    "text",
    [
        "The internship starts on 1 June 2027 and ends on 31 July 2027.",
        "Founded 12 January 2027 in Stockholm",
        "The project deadline culture is healthy. We launched on 3 March 2026.",
        "",
    ],
)
def test_other_dates_are_not_deadlines(text):
    d = find_deadline(text)
    assert (d.status, d.day, d.note) == ("unknown", None, None)


def test_rolling_only_when_the_source_says_so():
    assert find_deadline("We review applications on a rolling basis.").status == "rolling"
    assert find_deadline("Urval sker löpande.").status == "rolling"
    assert find_deadline("Rolling out new products").status == "unknown"
    both = find_deadline("Apply by 15 January 2027. We review applications on a rolling basis.")
    assert both.day == date(2027, 1, 15) and "rolling" in both.note


def test_a_date_without_a_quote_cannot_exist():
    with pytest.raises(ValueError):
        Deadline("date", day=date(2027, 1, 1))
    with pytest.raises(ValueError):
        Deadline("unknown", day=date(2027, 1, 1), quote="x")


@pytest.mark.parametrize("year", ["2027 ", "2027: ", ""])
def test_a_year_may_stand_between_the_period_and_its_dates(year):
    d = find_deadline(f"Application period {year}12 January to 21 February 2027.")
    assert d.day == date(2027, 2, 21) and "21 February 2027" in d.quote
