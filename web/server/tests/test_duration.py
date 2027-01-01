"""Durations as typed (requirements S12.13), on the server and in the browser."""

import datetime as dt

import pytest

from moolakata import duration, words


@pytest.mark.parametrize(
    "text, want",
    [
        ("1d", dt.timedelta(days=1)),
        ("90m", dt.timedelta(minutes=90)),
        ("2w 3d 4h", dt.timedelta(weeks=2, days=3, hours=4)),
        ("2w3d", dt.timedelta(weeks=2, days=3)),
        ("  1H 30M ", dt.timedelta(hours=1, minutes=30)),
        ("52w", dt.timedelta(weeks=52)),
        ("51w 7d", dt.timedelta(weeks=52)),
    ],
)
def test_durations_read_as_typed(text, want):
    assert duration.parse(text) == want


# The longest a duration is (S12.13), in seconds, as a refusal names it.
MOST = {"most": 52 * 7 * 86400}


@pytest.mark.parametrize(
    "text, code, values",
    [
        ("", "duration-required", {}),
        ("3", "duration-unread", {"part": "3"}),
        ("2x", "duration-unit-unknown", {"unit": "x"}),
        ("1d 2d", "duration-unit-twice", {"unit": "d"}),
        ("4h 2d", "duration-units-out-of-order", {}),
        ("0d", "duration-too-short", {"least": 60}),
        ("0d 0m", "duration-too-short", {"least": 60}),
        ("1 day", "duration-unit-unknown", {"unit": "day"}),
        # At most 52 weeks (S12.13), however far past: never an overflow.
        ("52w 1m", "duration-too-long", MOST),
        ("1000000w", "duration-too-long", MOST),
        ("999999999w", "duration-too-long", MOST),
        ("99999999999999999999m", "duration-too-long", MOST),
        pytest.param("9" * 5000 + "m", "duration-too-long", MOST, id="5000 digits"),
    ],
)
def test_other_text_is_refused_with_why(text, code, values):
    """Each by the browser's own code for the same check, with its values (S12.13, S17.3.11)."""
    with pytest.raises(duration.DurationError) as refused:
        duration.parse(text)
    assert (refused.value.code, refused.value.values) == (code, values)
    assert words.known(code) and words.MESSAGES.names(code) == set(values)


def test_a_bound_is_said_as_it_is_typed():
    """The words are the point here: the bounds S12.13 sets, in the units a duration is typed in."""
    assert words.text("duration-too-short", {"least": 60}) == "Duration must be at least 1m"
    assert words.text("duration-too-long", MOST) == "Duration must be at most 52w"


def test_a_duration_shows_as_it_would_be_typed():
    assert duration.format(dt.timedelta(weeks=2, days=3, hours=4)) == "2w 3d 4h"
    assert duration.format(dt.timedelta(minutes=90)) == "1h 30m"
    assert duration.format(duration.parse("2w3d")) == "2w 3d"


def test_less_than_a_minute_shows_as_0m():
    """Under a minute is no unit's worth: shown as `0m`, as the browser's helper shows it."""
    assert duration.format(dt.timedelta(0)) == "0m"
    assert duration.format(dt.timedelta(seconds=59)) == "0m"
