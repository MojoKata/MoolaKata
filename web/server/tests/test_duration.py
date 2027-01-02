"""Durations as typed (requirements S12.13), on the server and in the browser: both readers and
every formatter are held to one list of cases (web/ui/kit/duration-cases.json)."""

import datetime as dt
import json
from pathlib import Path

import pytest

from moolakata import duration, words

# The kit's cases, found from wherever these tests run (a mutation run copies them elsewhere).
SHARED = next(
    p / "ui/kit/duration-cases.json"
    for p in Path(__file__).resolve().parents
    if (p / "ui/kit/duration-cases.json").is_file()
)
CASES = json.loads(SHARED.read_text(encoding="utf-8"))
READ = [c for c in CASES["read"] if "minutes" in c]
REFUSED = [c for c in CASES["read"] if "code" in c]


@pytest.mark.parametrize("case", READ, ids=[c["text"] for c in READ])
def test_durations_read_as_typed(case):
    assert duration.parse(case["text"]) == dt.timedelta(minutes=case["minutes"])


@pytest.mark.parametrize("case", REFUSED, ids=[c["text"] for c in REFUSED])
def test_other_text_is_refused_with_why(case):
    """Each by the browser's own code for the same check, with its values (S12.13, S17.3.11)."""
    with pytest.raises(duration.DurationError) as refused:
        duration.parse(case["text"])
    assert (refused.value.code, refused.value.values) == (case["code"], case["values"])
    assert words.known(case["code"])
    assert words.MESSAGES.names(case["code"]) == set(case["values"])


def test_a_duration_of_thousands_of_digits_is_too_long_never_an_overflow():
    with pytest.raises(duration.DurationError) as refused:
        duration.parse("9" * 5000 + "m")
    assert (refused.value.code, refused.value.values) == ("duration-too-long", duration.TOO_LONG)


@pytest.mark.parametrize("case", CASES["words"], ids=[str(c["seconds"]) for c in CASES["words"]])
def test_a_duration_is_said_exactly_in_whole_units_largest_first(case):
    """J4, S17.3.11: the table's `duration` type, as the browser's and the Connector's say it."""
    assert words.text("duration-too-long", {"most": case["seconds"]}) == (
        f"Duration must be at most {case['words']}"
    )


def test_a_bound_is_said_in_words():
    """The words are the point here: the bounds S12.13 sets, in proper English."""
    assert words.text("duration-too-short", duration.TOO_SHORT) == (
        "Duration must be at least 1 minute"
    )
    assert words.text("duration-too-long", duration.TOO_LONG) == (
        "Duration must be at most 52 weeks"
    )


def test_a_duration_shows_as_it_would_be_typed():
    assert duration.format(dt.timedelta(weeks=2, days=3, hours=4)) == "2w 3d 4h"
    assert duration.format(dt.timedelta(minutes=90)) == "1h 30m"
    assert duration.format(duration.parse("2 weeks, 3 days")) == "2w 3d"


def test_less_than_a_minute_shows_as_0m():
    """Under a minute is no unit's worth: shown as `0m`, as the browser's helper shows it."""
    assert duration.format(dt.timedelta(0)) == "0m"
    assert duration.format(dt.timedelta(seconds=59)) == "0m"


def test_the_cases_read_every_name_of_a_unit():
    """The cases both readers are held to name every unit's every name (S12.13), so the two
    take the same ones."""
    named = {unit.lower() for c in READ for _, unit in duration.PART.findall(c["text"])}
    assert named == set(duration.NAMES), sorted(named ^ set(duration.NAMES))
