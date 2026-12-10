"""The sign-in's guard (requirements S13.7.5.1, S10.1.6.3, S13.7.5.5): an address locked after
its failures, a username slowed, a two-step sign-in's wrong codes, and what it forgets. Time
is the guard's own clock, set by the test; it starts past 0 so a time and a span differ."""

from moolakata.ratelimit import SignInGuard

START = 1000.0
WINDOW = 15 * 60


def guard_at(now):
    return SignInGuard(clock=lambda: now[0])


def test_a_failure_counts_for_15_minutes_from_the_instant_it_lapses():
    """S13.7.5.1: a username's failures past the third slow it, half a second each, for 15
    minutes; from that instant on they no longer count."""
    now = [START]
    g = guard_at(now)
    for _ in range(4):
        g.failed("ann", "192.0.2.1")
    assert g.delay("ann", "192.0.2.1") == 0.5
    now[0] = START + WINDOW
    assert g.delay("ann", "192.0.2.1") == 0.0


def test_only_failures_inside_15_minutes_lock_an_address():
    """S13.7.5.1: ten failures in 15 minutes lock the address; ones older than that don't
    count toward the ten."""
    now = [START]
    g = guard_at(now)
    for _ in range(5):
        g.failed("ann", "192.0.2.1")
    now[0] = START + 500
    for _ in range(4):
        g.failed("ann", "192.0.2.1")
    now[0] = START + WINDOW  # the first five lapse
    assert g.failed("ann", "192.0.2.1") is False
    assert g.locked("192.0.2.1") == 0.0
    assert [g.failed("ann", "192.0.2.1") for _ in range(5)] == [False] * 4 + [True]


def test_ten_reset_requests_lock_the_address_for_15_minutes_as_settings_say_by_default():
    """S13.7.5.1: a password-reset request counts against its address as a failure does: with
    Settings' defaults the tenth in 15 minutes locks it for 15 minutes, to the instant."""
    now = [START]
    g = guard_at(now)
    assert [g.asked("192.0.2.1", 10, 15) for _ in range(10)] == [False] * 9 + [True]
    assert g.locked("192.0.2.1") == WINDOW
    now[0] = START + WINDOW - 0.5
    assert g.locked("192.0.2.1") == 0.5
    now[0] = START + WINDOW
    assert g.locked("192.0.2.1") == 0.0


def test_a_username_holds_only_the_failures_that_still_count():
    """S13.7.5.5: a username failing now and then, never long enough apart for its key to go,
    holds only its failures of the last 15 minutes, so it doesn't grow the server's memory
    though nothing asks how slow it is."""
    now = [START]
    g = guard_at(now)
    for at in (0, 600, 1000):
        now[0] = START + at
        g.failed("ann", "192.0.2.1")
    assert len(g._by_user["ann"]) == 2


def test_the_sweep_keeps_what_still_counts_and_forgets_what_lapsed():
    """S13.7.5.5, once a window: failures, slowed usernames and wrong codes that still count
    are kept, and go on counting toward the lock, the pause and the fifth code (S10.1.6.3);
    ones lapsed (from their instant on) are forgotten."""
    now = [START]
    g = guard_at(now)
    now[0] = START + WINDOW - 50
    for _ in range(4):
        g.failed("ann", "192.0.2.1")
        g.code_wrong("pending-1")
    now[0] = START + WINDOW  # a window since the guard was made: this sweeps
    g.failed("bob", "192.0.2.2")
    assert g.held() == {"addresses": 2, "usernames": 2, "locks": 0, "codes": 1, "trying": 0}
    assert g.delay("ann", "192.0.2.1") == 0.5
    assert g.code_wrong("pending-1") is True, "the fifth wrong code"
    now[0] = START + 2 * WINDOW  # a window since: bob's failure lapses at its instant
    g.failed("cy", "192.0.2.3")
    assert g.held() == {"addresses": 1, "usernames": 1, "locks": 0, "codes": 0, "trying": 0}


def test_a_two_step_sign_in_done_forgets_its_wrong_codes():
    """S10.1.6.3, S13.7.5.5: once a two-step sign-in is done its wrong codes are forgotten."""
    now = [START]
    g = guard_at(now)
    g.code_wrong("pending-1")
    g.code_wrong("pending-1")
    g.code_done("pending-1")
    assert g.held()["codes"] == 0
    assert [g.code_wrong("pending-1") for _ in range(5)] == [False] * 4 + [True]
