"""The server's clock (moolakata/clock.py): fixed for the generated mockup's build (S12.9), so
what it makes comes out the same every time, and released after."""

import datetime as dt

from moolakata import clock


def test_the_clock_says_whether_it_is_fixed_while_it_is():
    at = dt.datetime(2026, 10, 1, 12, tzinfo=dt.UTC)
    assert not clock.frozen()
    try:
        clock.fix(at)
        assert clock.frozen()
        assert clock.now() == at
    finally:
        clock.fix(None)
    assert not clock.frozen()
