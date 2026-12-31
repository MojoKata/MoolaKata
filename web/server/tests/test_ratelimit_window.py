"""A rate limit's window (requirements S13.7.5): its counts, and the keys it holds; the
refusal past a limit, and the address a limit counts. Time is the window's own clock, set by
the test."""

import pytest

from moolakata import words as msg
from moolakata.errors import Problem
from moolakata.ratelimit import Window, address_key, too_many


def test_a_window_forgets_a_key_once_its_events_have_lapsed_and_keeps_one_still_counting():
    """S13.7.5.5: a counter is dropped once what it counted has lapsed, so keys never seen again
    (addresses, sessions) don't pile up: once a window, a key whose last event has lapsed, or
    that holds none, is forgotten; one whose events still count is kept, and goes on counting."""
    now = [0.0]
    w = Window(2, 10, clock=lambda: now[0])
    w.hit("lapsed")
    now[0] = 9.0
    assert (w.hit("busy"), w.hit("busy")) == (0.0, 0.0)
    now[0] = 10.0  # a window since the last sweep: "lapsed" last counted 10 s ago
    w.hit("new")
    assert len(w) == 2
    assert w.hit("busy") == 9.0, "its two events still count"
    now[0] = 25.0
    assert w.count("busy") == 0  # its events lapsed, its key held empty
    now[0] = 30.0
    w.hit("new")
    assert len(w) == 1, "the emptied key is forgotten"


def test_a_window_counts_only_events_inside_it_from_the_instant_one_lapses():
    """S13.7.5: an event counts for `seconds` and no longer: from the instant it lapses it is
    gone from the count, from the wait and from the limit a new event meets."""
    now = [0.0]
    w = Window(1, 10, clock=lambda: now[0])
    w.hit("counted")
    w.hit("asked")
    now[0] = 10.0
    assert w.count("counted") == 0, "lapsed at its instant"
    now[0] = 12.0
    assert w.wait("asked") == 0.0
    # Two of a limit of two, the first lapsing before a third: the third is counted.
    now = [0.0]
    w = Window(2, 10, clock=lambda: now[0])
    now[0] = 5.0
    w.hit("two")
    now[0] = 6.0
    w.hit("two")
    now[0] = 15.5
    assert w.hit("two") == 0.0
    assert w.count("two") == 2


def test_the_wait_over_a_limit_runs_to_when_its_oldest_event_lapses():
    """S13.7.5: past the limit the wait is what is left of the oldest event's window, whether
    an event is counted (hit) or only asked about (wait)."""
    now = [100.0]
    w = Window(1, 60, clock=lambda: now[0])
    assert w.hit("k") == 0.0
    now[0] = 110.0
    assert w.wait("k") == 50.0
    assert w.hit("k") == 50.0
    assert w.count("k") == 1, "a refused event is not counted"


def test_a_limit_is_refused_with_429_its_words_and_the_seconds_to_wait_rounded_up():
    """S13.7.5: past a limit the answer is 429 `rate-limited`, naming what came too often, with
    Retry-After the whole seconds left, at least 1."""
    now = [0.0]
    w = Window(1, 10, clock=lambda: now[0])
    w.check("k", "calls")
    now[0] = 0.8
    with pytest.raises(Problem) as refused:
        w.check("k", "calls")
    p = refused.value
    assert (p.status, p.code, p.detail, p.headers) == (
        429,
        "rate-limited",
        msg.text("rate-limited", {"what": "calls"}),
        {"Retry-After": "10"},
    )
    p = too_many(0.2, "attempts")
    assert (p.status, p.code, p.detail, p.headers) == (
        429,
        "rate-limited",
        msg.text("rate-limited", {"what": "attempts"}),
        {"Retry-After": "1"},
    )


def test_an_address_counts_as_itself_written_one_way_and_none_as_one():
    """S13.7.5.1, S13.5: an IPv4 address (or one mapped into IPv6) counts as itself, and an
    IPv6 one as its own whole address, written one way, never by its /64; a host that isn't an
    address counts as itself, and a missing one (None, or the "-" the sign-in names it) as one
    key."""
    assert address_key("192.0.2.7") == "192.0.2.7"
    assert address_key("::ffff:192.0.2.7") == "192.0.2.7"
    assert address_key("2001:db8:1:2:3:4:5:6") == "2001:db8:1:2:3:4:5:6"
    assert address_key("2001:0DB8:0001:0002:0000:0000:0000:0006") == "2001:db8:1:2::6"
    assert address_key("2001:db8:1:2::6") != address_key("2001:db8:1:2::7")
    assert address_key("testclient") == "testclient"
    assert address_key(None) == address_key("") == address_key("-") == "-"


def test_lapsed_keys_are_swept_once_a_window_not_at_every_hit():
    """S13.7.5.5: the sweep over every key runs once a window, so it costs no more than the
    hits since: a key that lapses between two sweeps is held until the next one, a window
    after the last. The clock starts where a monotonic clock does, far from 0."""
    now = [1000.0]
    w = Window(2, 60, clock=lambda: now[0])
    w.hit("first")
    now[0] = 1030.0
    w.hit("second")
    now[0] = 1061.0  # a window since the window was made: swept, "first" lapsed
    w.hit("third")
    assert len(w) == 2
    now[0] = 1095.0  # "second" lapsed 5 s ago, but the last sweep was 34 s ago
    w.hit("fourth")
    assert len(w) == 3
    now[0] = 1121.0  # a window since the last sweep: "second" and "third" go
    w.hit("fifth")
    assert len(w) == 2


def test_a_cleared_key_counts_afresh_and_the_others_go_on():
    """A key cleared is forgotten, its events with it, the others kept; one not held is no
    error."""
    w = Window(1, 60, clock=lambda: 0.0)
    w.hit("a")
    w.hit("b")
    w.clear("a")
    w.clear("never")
    assert (w.count("a"), w.count("b"), len(w)) == (0, 1, 1)
    assert w.hit("a") == 0.0
