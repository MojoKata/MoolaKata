"""The price sources the server knows (S4.2): each declared by its name, what it serves and how
it is reached; a source that calls out is MoolaKata Courier's to fetch (S19.7.1, its providers'
own tests in courier/tests), and those that answer here, dev mode's stub and typed prices, answer
the same for the same day every time. No network."""

import datetime as dt
from decimal import Decimal as D

import pytest

from moolakata import clock
from moolakata.prices.base import SOURCES, Ref, TickerSource, register
from moolakata.prices.cboe import Cboe
from moolakata.prices.coinbase import Coinbase
from moolakata.prices.manual import Manual
from moolakata.prices.massive import Massive
from moolakata.prices.stub import Stub, _seed, walk
from moolakata.prices.tiingo import Tiingo

d = dt.date


class Plain(TickerSource):
    name, label, classes = "plain", "The plain source", frozenset({"equity"})


@pytest.fixture
def at():
    """The clock fixed where the test says, and freed after it."""
    yield clock.fix
    clock.fix(None)


def test_every_source_is_registered_by_its_name():
    assert SOURCES["cboe"] is Cboe and SOURCES["tiingo"] is Tiingo and SOURCES["stub"] is Stub
    try:
        assert register(Plain) is Plain and SOURCES["plain"] is Plain
    finally:
        SOURCES.pop("plain", None)


def test_a_source_that_calls_out_is_couriers_and_its_key_is_bound_to_its_first_host():
    """S19.7.1, S19.6.3: Courier fetches each source that reaches a host; one with a key has it
    sealed for its first host, by a setting of its own."""
    assert all(cls.courier for cls in (Cboe, Coinbase, Massive, Tiingo))
    assert not Stub.courier and not Manual.courier and not Plain.courier
    assert (Tiingo.setting(), Tiingo.key_host()) == ("priceKey:tiingo", "api.tiingo.com")
    assert (Massive.setting(), Massive.key_host()) == ("priceKey:massive", "api.polygon.io")
    assert Cboe.key_host() is None and Plain.key_host() is None
    ref = Ref("i", "AAA", "equity")
    assert (
        Plain().history(ref, d(2026, 1, 1), d(2026, 1, 2)) == [] and Plain().intraday(ref) is None
    )


# The dev stub's walks, pinned: the same symbol and day give the same price in every release,
# so a dev database's history doesn't shift under it (S17.7). Every day of seven years, summed.
@pytest.mark.parametrize(
    ("symbol", "first", "total", "today"),
    [
        ("XAU", D("2599.9"), D("10150936.57"), D("5124.24")),  # gold near its real level
        ("VTI", D("158.25"), D("569328.37"), D("328.04")),
        ("BTC", D("476.86"), D("1784254.84"), D("979.33")),  # its seed apart mod 23 and 24
    ],
)
def test_the_stubs_walk_is_the_same_every_time(symbol, first, total, today):
    span = (d(2026, 12, 31) - d(2020, 1, 1)).days + 1
    days = [d(2020, 1, 1) + dt.timedelta(days=n) for n in range(span)]
    assert sum(walk(symbol, day) for day in days) == total
    assert walk(symbol, d(2020, 1, 1)) == first and walk(symbol, d(2026, 10, 13)) == today
    assert _seed("VTI") == 315277578


# Its quotes through the day, pinned the same way: the same symbol and minute give the same
# price in every release, so a dev server's Watchlist, and a mockup built on a fixed clock
# (S12.9), come out the same every time. Every minute of a day, summed, a share's, a fund's
# and a coin's alike, each taken half a second past its minute.
@pytest.mark.parametrize(
    ("symbol", "cls", "total"),
    [
        ("TSLA", "equity", D("1002828.14")),
        ("VTI", "etf", D("465579.37")),
        ("BTC", "crypto", D("1340570.94")),
    ],
)
def test_the_stubs_quotes_through_a_day_are_the_same_every_time(at, symbol, cls, total):
    day, ref, quotes = d(2026, 11, 18), Ref("i", symbol, cls), []
    for minute in range(24 * 60):
        at(dt.datetime.combine(day, dt.time(minute // 60, minute % 60, 30, 250000), dt.UTC))
        quotes.append(Stub().intraday(ref))
    assert sum(q.price for q in quotes) == total
    assert quotes[90].at == dt.datetime(2026, 11, 18, 1, 30, tzinfo=dt.UTC)  # at its minute


def test_the_stub_has_closes_for_market_days_before_today_and_every_day_for_coins(at):
    at(dt.datetime(2026, 10, 13, 15, tzinfo=dt.UTC))  # a Tuesday
    src = Stub()
    etf = src.history(Ref("i", "VTI", "etf"), d(2026, 10, 9), d(2026, 10, 13))
    assert [day for day, _ in etf] == [d(2026, 10, 9), d(2026, 10, 12)]
    coin = src.history(Ref("i", "BTC", "crypto"), d(2026, 10, 9), d(2026, 10, 13))
    assert [day for day, _ in coin] == [d(2026, 10, 9) + dt.timedelta(days=n) for n in range(5)]
    assert coin[0][1] == walk("BTC", d(2026, 10, 9))
    # An option's premium is a sixtieth of its walk, to the cent.
    occ = "O:VTI261120C00300000"
    opt = src.history(Ref("i", occ, "option"), d(2026, 10, 9), d(2026, 10, 9))
    assert opt == [(d(2026, 10, 9), (walk(occ, d(2026, 10, 9)) / 60).quantize(D("0.01")))]


def test_the_manual_source_asks_no_one_and_has_no_history():
    """S4.3: a manual price is typed or read from a statement: the source calls out to no host,
    needs no key, is not fetched, and its history and quotes are empty whatever is asked."""
    assert (Manual.fetches, Manual.needs_key, Manual.hosts) == (False, False, ())
    m = Manual()
    ref = Ref("Instr_1", "BOND1", "bond")
    assert m.history(ref, dt.date(2021, 1, 1), dt.date(2026, 10, 9)) == []
    assert m.intraday(ref) is None
