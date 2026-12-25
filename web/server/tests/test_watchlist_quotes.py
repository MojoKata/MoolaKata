"""The Watchlist's quotes through the day (requirements S4.4, S4.7): each source's quote and
what it can't read, the market's hours, when a quote is due and when it is stale, and the task
that takes them, replacing each and dropping one nobody watches. No network: a client answers
what each test says."""

import dataclasses
import datetime as dt
import json
import threading
import time
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from conftest import make_user
from sqlalchemy import select

from moolakata import clock, ids
from moolakata.ids import SYSTEM
from moolakata.prices import quotes
from moolakata.prices.base import SOURCES, Intraday, Ref, SourceError, TickerSource, register
from moolakata.prices.cboe import Cboe
from moolakata.prices.coinbase import Coinbase
from moolakata.prices.stub import Stub
from moolakata.prices.tiingo import Tiingo
from moolakata.store.entities.accounts import Instrument
from moolakata.store.entities.prices import PriceSource, Quote, WatchedInstrument
from moolakata.store.entities.users import User
from moolakata.store.repos import ledger as repo
from moolakata.tasks import Later, ProviderLimits, Spaced, Stopping, TaskContext

ET = ZoneInfo("America/New_York")


def et(y, m, d, hh, mm=0) -> dt.datetime:
    return dt.datetime(y, m, d, hh, mm, tzinfo=ET)


def row(quoted: dt.datetime, fetched: dt.datetime, delay: int = 15) -> Quote:
    """A share's quote that traded at one time and was taken at another."""
    return Quote(
        instrumentId="i", price=D(1), quotedAt=quoted, source="cboe", delayMinutes=delay,
        fetchedAt=fetched,
    )  # fmt: skip


class Answer:
    def __init__(self, status):
        self.status_code = status


class Client:
    def __init__(self, status, body):
        self.status, self.body, self.urls = status, body, []

    def get_bytes(self, url, **kw):
        self.urls.append(url)
        body = self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()
        return Answer(self.status), body


SHARE = Ref("i", "tsla", "equity")
COIN = Ref("i", "btc", "crypto")


# ---------- the sources' quotes ----------


def test_cboe_quotes_a_share_at_its_last_trade_in_eastern_time():
    c = Client(200, {"data": {"current_price": 366.78, "last_trade_time": "2026-10-14T15:59:59"}})
    q = Cboe(c, None).intraday(SHARE)
    assert q == Intraday(
        D("366.78"), et(2026, 10, 14, 15, 59).replace(second=59).astimezone(dt.UTC)
    )
    assert c.urls == ["https://cdn-api.cboe.com/api/global/delayed_quotes/quotes/TSLA.json"]
    assert Cboe.quote_delay == 15


def test_cboe_keeps_a_time_that_names_its_offset():
    c = Client(200, {"data": {"current_price": 5, "last_trade_time": "2026-10-14T20:00:00+00:00"}})
    assert Cboe(c, None).intraday(SHARE).at == dt.datetime(2026, 10, 14, 20, tzinfo=dt.UTC)


@pytest.mark.parametrize(
    "data",
    [
        {"current_price": 0, "last_trade_time": "2026-10-14T15:59:59"},
        {"current_price": -1, "last_trade_time": "2026-10-14T15:59:59"},
        {"current_price": "NaN", "last_trade_time": "2026-10-14T15:59:59"},
        {"current_price": "abc", "last_trade_time": "2026-10-14T15:59:59"},
        {"current_price": 5, "last_trade_time": "yesterday"},
        {"current_price": 5},
        {},
    ],
)
def test_cboe_gives_no_quote_for_what_it_cant_read(data):
    assert Cboe(Client(200, {"data": data}), None).intraday(SHARE) is None


def test_cboe_quotes_no_option_and_says_when_it_doesnt_list_a_share():
    c = Client(200, {"data": {"current_price": 5, "last_trade_time": "2026-10-14T15:59:59"}})
    assert Cboe(c, None).intraday(Ref("i", "O:X261120P00480000", "option")) is None
    assert c.urls == []
    with pytest.raises(SourceError, match="does not list TSLA"):
        Cboe(Client(404, {}), None).intraday(SHARE)


def test_coinbase_quotes_a_coins_last_trade():
    c = Client(200, {"price": "98000.12", "time": "2026-11-18T18:59:01.5Z"})
    q = Coinbase(c, None).intraday(COIN)
    assert q.price == D("98000.12") and q.at == dt.datetime(
        2026, 11, 18, 18, 59, 1, 500000, tzinfo=dt.UTC
    )
    assert c.urls == ["https://api.exchange.coinbase.com/products/BTC-USD/ticker"]
    assert Coinbase.quote_delay == 0


@pytest.mark.parametrize(
    "body",
    [
        {"price": "0", "time": "2026-11-18T18:59:01Z"},
        {"price": "Infinity", "time": "2026-11-18T18:59:01Z"},
        {"price": "x", "time": "2026-11-18T18:59:01Z"},
        {"price": "5", "time": "2026-11-18T18:59:01"},  # no time zone
        {"price": "5", "time": "soon"},
        {"price": "5"},
        [],
    ],
)
def test_coinbase_gives_no_quote_for_what_it_cant_read(body):
    assert Coinbase(Client(200, body), None).intraday(COIN) is None


def test_cboe_quotes_an_etf_as_a_share_at_any_price_above_zero():
    c = Client(200, {"data": {"current_price": 0.01, "last_trade_time": "2026-10-14T15:59:59"}})
    q = Cboe(c, None).intraday(Ref("i", "spy", "etf"))
    assert q is not None and q.price == D("0.01")
    assert c.urls == ["https://cdn-api.cboe.com/api/global/delayed_quotes/quotes/SPY.json"]


def test_coinbase_quotes_a_coin_worth_less_than_a_dollar():
    c = Client(200, {"price": "0.15", "time": "2026-11-18T18:59:01Z"})
    assert Coinbase(c, None).intraday(Ref("i", "doge", "crypto")).price == D("0.15")


@pytest.fixture
def local_zone(monkeypatch):
    """The server's own time zone set where the test says, and put back after it."""

    def set_(name: str) -> None:
        monkeypatch.setenv("TZ", name)
        time.tzset()

    yield set_
    monkeypatch.undo()
    time.tzset()


def test_a_sources_quote_is_timed_in_utc_whatever_the_servers_time_zone(local_zone):
    """Every moment is kept in UTC (S14.3): a quote's time comes from its source so."""
    local_zone("America/Chicago")
    share = Client(200, {"data": {"current_price": 5, "last_trade_time": "2026-10-14T15:59:59"}})
    coin = Client(200, {"price": "98000.12", "time": "2026-11-18T18:59:01-05:00"})
    for q in (Cboe(share, None).intraday(SHARE), Coinbase(coin, None).intraday(COIN)):
        assert q.at.utcoffset() == dt.timedelta(0)
    assert Cboe(share, None).intraday(SHARE).at == dt.datetime(
        2026, 10, 14, 19, 59, 59, tzinfo=dt.UTC
    )


def test_coinbase_gives_no_quote_for_a_coin_it_doesnt_list():
    assert Coinbase(Client(404, {}), None).intraday(COIN) is None


def test_a_source_of_daily_closes_quotes_nothing():
    assert Tiingo.quote_delay is None
    assert Tiingo(None, "k").intraday(SHARE) is None


def test_the_stub_quotes_shares_and_coins_alike_each_minute():
    clock.fix(dt.datetime(2026, 11, 18, 19, 0, 30, tzinfo=dt.UTC))
    try:
        a = Stub(None, None).intraday(SHARE)
        b = Stub(None, None).intraday(SHARE)
        coin = Stub(None, None).intraday(COIN)
        fund = Stub(None, None).intraday(Ref("i", "VTSAX", "mutual-fund"))
    finally:
        clock.fix(None)
    assert a == b and a.at == dt.datetime(2026, 11, 18, 19, tzinfo=dt.UTC)
    assert a.price > 0 and a.price == a.price.quantize(D("0.01")) and coin.price > 0
    assert fund is None  # a fund's NAV is daily


# ---------- the market's hours ----------


@pytest.mark.parametrize(
    ("at", "open_"),
    [
        (et(2026, 11, 18, 9, 29), False),
        (et(2026, 11, 18, 9, 30), True),
        (et(2026, 11, 18, 15, 59), True),
        (et(2026, 11, 18, 16, 0), False),
        (et(2026, 11, 21, 12), False),  # a Saturday
        (et(2026, 11, 22, 12), False),  # a Sunday
    ],
)
def test_the_market_is_open_on_weekdays_from_9_30_to_4(at, open_):
    assert quotes.market_open(at.astimezone(dt.UTC)) is open_


@pytest.mark.parametrize(
    ("start", "end", "hours"),
    [
        (et(2026, 11, 18, 10), et(2026, 11, 18, 12), 2),
        (et(2026, 11, 18, 8), et(2026, 11, 18, 10), 0.5),  # from the open
        (et(2026, 11, 18, 15), et(2026, 11, 18, 18), 1),  # to the close
        (et(2026, 11, 18, 17), et(2026, 11, 19, 10), 0.5),  # from after a close
        (et(2026, 11, 20, 15), et(2026, 11, 23, 10), 1.5),  # over a weekend
        (et(2026, 11, 21, 9), et(2026, 11, 22, 17), 0),  # the weekend alone
        (et(2026, 11, 18, 12), et(2026, 11, 18, 11), 0),  # backwards
        (et(2026, 11, 18, 12), et(2026, 11, 18, 12), 0),
    ],
)
def test_market_time_counts_only_the_open_hours(start, end, hours):
    assert quotes.market_time(start, end) == dt.timedelta(hours=hours)


def test_a_quote_belongs_to_its_markets_day():
    late = dt.datetime(2026, 11, 19, 2, tzinfo=dt.UTC)  # 9 PM Eastern on the 18th
    assert quotes.day_of("equity", late) == dt.date(2026, 11, 18)
    assert quotes.day_of("crypto", late) == dt.date(2026, 11, 19)  # as its candles close


@pytest.mark.parametrize(
    ("cls", "quoted", "now", "stale"),
    [
        # Two hours and its 15 minutes' delay, counted in open hours for a share.
        ("equity", et(2026, 11, 18, 10), et(2026, 11, 18, 12, 15), False),
        ("equity", et(2026, 11, 18, 10), et(2026, 11, 18, 12, 16), True),
        ("equity", et(2026, 11, 20, 15, 59), et(2026, 11, 23, 9, 45), False),  # over a weekend
        ("equity", et(2026, 11, 20, 15, 59), et(2026, 11, 23, 11, 45), True),
        # A coin's by the clock.
        ("crypto", et(2026, 11, 21, 10), et(2026, 11, 21, 12, 15), False),
        ("crypto", et(2026, 11, 21, 10), et(2026, 11, 21, 12, 16), True),
    ],
)
def test_a_quote_is_stale_past_its_interval_and_delay(cls, quoted, now, stale):
    q = row(quoted, quoted + dt.timedelta(minutes=15))  # taken as its delay allows
    assert quotes.is_stale(cls, q, now, dt.timedelta(hours=2)) is stale


@pytest.mark.parametrize(
    ("cls", "fetched", "now", "due"),
    [
        ("equity", None, et(2026, 11, 18, 12), True),  # open
        ("equity", None, et(2026, 11, 18, 8), False),  # before the open
        ("equity", None, et(2026, 11, 18, 17), True),  # after the close, none yet
        ("equity", et(2026, 11, 18, 15), et(2026, 11, 18, 17), True),  # the day's last
        # Taken before its delay reached the close: once more, for the day's last trade.
        ("equity", et(2026, 11, 18, 16, 14), et(2026, 11, 18, 17), True),
        ("equity", et(2026, 11, 18, 16, 15), et(2026, 11, 18, 17), False),  # had it
        ("equity", None, et(2026, 11, 21, 12), False),  # a Saturday
        ("equity", None, et(2026, 11, 21, 17), False),  # nor after 4:00 PM on it
        ("equity", None, et(2026, 11, 22, 17), False),  # nor on a Sunday
        ("crypto", None, et(2026, 11, 21, 3), True),  # any hour
        ("crypto", et(2026, 11, 21, 3), et(2026, 11, 21, 3), True),
    ],
)
def test_a_share_is_quoted_while_the_market_is_open_and_once_after(cls, fetched, now, due):
    # A share's last trade is always before the close: when its quote was taken decides.
    q = None if fetched is None else row(et(2026, 11, 18, 15, 59), fetched)
    assert quotes.due(cls, q, now) is due


def test_the_markets_hours_and_days_are_eastern_whatever_the_servers_time_zone(local_zone):
    """Tokyo's day turns at 10:00 AM Eastern in November: the market's hours and days are
    read in Eastern time all the same (S4.4, S4.7)."""
    local_zone("Asia/Tokyo")
    assert quotes.market_time(et(2026, 11, 18, 10), et(2026, 11, 18, 12)) == dt.timedelta(hours=2)
    assert quotes.opened(et(2026, 11, 18, 10, 30), 15) == et(2026, 11, 18, 10)
    # Traded today, taken at 10:15 AM: the market is open.
    assert not quotes.shows_closed(row(et(2026, 11, 18, 10), et(2026, 11, 18, 10, 15)))
    shut = row(et(2026, 11, 25, 15, 59), et(*THANKSGIVING, 10, 30))
    assert quotes.shows_closed(shut)
    # Its day counts for none: from the next day's open, 2h 16m of market hours is stale.
    assert quotes.is_stale("equity", shut, et(*HALF_DAY, 11, 46), EVERY)
    assert not quotes.is_stale("equity", shut, et(*HALF_DAY, 11, 45), EVERY)
    assert quotes.due("equity", None, et(2026, 11, 18, 17))  # the day's last, after the close


def test_after_the_close_a_share_is_quoted_once_and_not_again_that_evening(market):
    server = market
    enable(server, "quoting-test")
    watch(server, make_user(server, "jane"), "AAPL")
    clock.fix(et(2026, 11, 18, 16, 20).astimezone(dt.UTC))
    assert quotes.refresh(server)["quoted"] == 1
    clock.fix(et(2026, 11, 18, 18, 20).astimezone(dt.UTC))
    assert quotes.refresh(server)["quoted"] == 0
    assert CALLS == ["AAPL"]


# ---------- a day the market never opens ----------

THANKSGIVING = (2026, 11, 26)  # a Thursday, the market shut
HALF_DAY = (2026, 11, 27)  # the day after, closed at 1:00 PM
EVERY = dt.timedelta(hours=2)


@pytest.mark.parametrize(
    ("quoted", "fetched", "closed"),
    [
        # Past the open, the source's delay and a while for the first trades: none today.
        (et(2026, 11, 25, 15, 59), et(*THANKSGIVING, 10), True),
        (et(2026, 11, 25, 15, 59), et(*THANKSGIVING, 17), True),  # after the close too
        # A normal day's first quote: the delayed quote still carries yesterday's last trade.
        (et(2026, 11, 17, 15, 59), et(2026, 11, 18, 9, 59), False),
        (et(2026, 11, 17, 15, 59), et(2026, 11, 18, 9, 31), False),
        (et(2026, 11, 17, 15, 59), et(2026, 11, 18, 8), False),  # before the open
        (et(2026, 11, 18, 10), et(2026, 11, 18, 10, 15), False),  # traded today
        (et(*HALF_DAY, 12, 59), et(*HALF_DAY, 14), False),  # a half day, after its close
        (et(2026, 11, 20, 15, 59), et(2026, 11, 21, 12), False),  # a Saturday, as ever
    ],
)
def test_a_shares_quote_from_an_earlier_trading_day_shows_the_market_shut(quoted, fetched, closed):
    assert quotes.shows_closed(row(quoted, fetched)) is closed


@pytest.mark.parametrize(
    ("now", "stale"),
    [
        (et(*THANKSGIVING, 15, 59), False),  # the day counts for none
        (et(*THANKSGIVING, 23), False),
        (et(*HALF_DAY, 11, 45), False),  # the next day's hours count, from its open
        (et(*HALF_DAY, 11, 46), True),
    ],
)
def test_a_quote_taken_on_a_day_the_market_never_opened_is_not_stale(now, stale):
    q = row(et(2026, 11, 25, 15, 59), et(*THANKSGIVING, 10))
    assert quotes.is_stale("equity", q, now, EVERY) is stale


@pytest.mark.parametrize(
    ("now", "stale"),
    [
        (et(*HALF_DAY, 15, 59), False),  # as current as when it was taken, less its delay
        (et(*HALF_DAY, 23), False),  # the market's hours end at 4:00 PM
        (et(2026, 11, 30, 9, 30), False),  # Monday's open
        (et(2026, 11, 30, 9, 31), True),
    ],
)
def test_a_half_days_quote_taken_after_its_close_is_current_when_taken(now, stale):
    q = row(et(*HALF_DAY, 12, 59), et(*HALF_DAY, 14))
    assert quotes.is_stale("equity", q, now, EVERY) is stale


def test_a_coins_quote_on_a_holiday_is_stale_by_the_clock_as_ever():
    q = row(et(*THANKSGIVING, 10), et(*THANKSGIVING, 10), delay=0)
    assert not quotes.is_stale("crypto", q, et(*THANKSGIVING, 12), EVERY)
    assert quotes.is_stale("crypto", q, et(*THANKSGIVING, 12, 1), EVERY)


def test_once_a_quote_shows_the_market_shut_no_share_is_asked_again_that_day(market):
    server = market
    SHUT.update(AAPL=et(2026, 11, 25, 15, 59), SPY=et(2026, 11, 25, 15, 59))
    jane = make_user(server, "jane")
    enable(server, "quoting-test")
    aapl, spy = watch(server, jane, "AAPL"), watch(server, jane, "SPY", "etf")
    btc = watch(server, jane, "BTC", "crypto")
    clock.fix(et(*THANKSGIVING, 10, 30).astimezone(dt.UTC))
    assert quotes.refresh(server)["quoted"] == 3  # the run that learns it asks them all
    got, later = kept(server), et(*THANKSGIVING, 15).astimezone(dt.UTC)
    assert not quotes.is_stale("equity", got[aapl], later, EVERY)
    assert not quotes.is_stale("etf", got[spy], later, EVERY)
    CALLS.clear()
    clock.fix(et(*THANKSGIVING, 12, 30).astimezone(dt.UTC))
    # SPY confirms it, and is kept as the quote of the SPY watched; no other share is asked.
    assert quotes.refresh(server)["quoted"] == 2
    assert kept(server)[spy].fetchedAt == clock.now()
    clock.fix(et(*THANKSGIVING, 16, 30).astimezone(dt.UTC))
    quotes.refresh(server)  # nor once after the close
    assert CALLS == ["SPY", "BTC", "BTC"]  # a coin trades on a holiday: asked as ever
    assert kept(server)[btc].fetchedAt == clock.now()
    # The next trading day, shares are asked again.
    SHUT.clear()
    CALLS.clear()
    clock.fix(et(*HALF_DAY, 10, 30).astimezone(dt.UTC))
    assert quotes.refresh(server)["quoted"] == 3


def test_a_share_traded_today_keeps_the_market_open_for_one_that_hasnt(market):
    """One share with no trade today (a halt) doesn't shut the market for the rest."""
    server = market
    SHUT.update(HALT=et(2026, 11, 17, 15, 59))
    jane = make_user(server, "jane")
    enable(server, "quoting-test")
    watch(server, jane, "HALT")
    watch(server, jane, "AAPL")
    quotes.refresh(server)
    CALLS.clear()
    clock.fix(clock.now() + EVERY)
    assert quotes.refresh(server)["quoted"] == 2
    assert sorted(CALLS) == ["AAPL", "HALT"]


def test_a_normal_days_first_quote_keeps_shares_asked(market):
    server = market
    SHUT.update(AAPL=et(2026, 11, 17, 15, 59))  # the delayed quote: nothing traded yet
    enable(server, "quoting-test")
    watch(server, make_user(server, "jane"), "AAPL")
    clock.fix(et(2026, 11, 18, 9, 40).astimezone(dt.UTC))
    quotes.refresh(server)
    SHUT.clear()
    clock.fix(et(2026, 11, 18, 11, 40).astimezone(dt.UTC))
    assert quotes.refresh(server)["quoted"] == 1
    assert CALLS == ["AAPL", "AAPL"]


def test_a_half_days_quote_after_its_close_keeps_shares_asked(market):
    server = market
    SHUT.update(AAPL=et(*HALF_DAY, 12, 59))  # its last trade, at the early close
    enable(server, "quoting-test")
    aapl = watch(server, make_user(server, "jane"), "AAPL")
    clock.fix(et(*HALF_DAY, 14).astimezone(dt.UTC))
    quotes.refresh(server)
    clock.fix(et(*HALF_DAY, 15, 45).astimezone(dt.UTC))
    assert quotes.refresh(server)["quoted"] == 1
    assert not quotes.is_stale("equity", kept(server)[aapl], clock.now(), EVERY)


# ---------- SPY's word on a day the watched shares show shut ----------


def shut(server) -> set:
    """The days the market counts as shut, from every share's quote kept and SPY's word."""
    with server.db.read(unscoped="test") as s:
        return quotes.shut_days(s, server.market_days)


def test_on_a_holiday_spy_from_an_earlier_day_confirms_the_market_shut(market):
    server = market
    SHUT.update(AAPL=et(2026, 11, 25, 15, 59), SPY=et(2026, 11, 25, 15, 59))
    enable(server, "quoting-test")
    aapl = watch(server, make_user(server, "jane"), "AAPL")
    clock.fix(et(*THANKSGIVING, 10, 30).astimezone(dt.UTC))
    quotes.refresh(server)
    clock.fix(et(*THANKSGIVING, 12, 30).astimezone(dt.UTC))
    assert quotes.refresh(server) == {"quoted": 0, "removed": 0}  # SPY isn't watched: not kept
    clock.fix(et(*THANKSGIVING, 14, 30).astimezone(dt.UTC))
    quotes.refresh(server)
    assert CALLS == ["AAPL", "SPY"]  # SPY asked once, and no share after it
    assert dt.date(*THANKSGIVING) in shut(server)
    later = et(*THANKSGIVING, 15, 59).astimezone(dt.UTC)
    assert not quotes.is_stale("equity", kept(server)[aapl], later, EVERY, shut(server))


def test_a_halted_share_alone_on_a_normal_day_leaves_the_market_open_and_goes_stale(market):
    """SPY traded today: the share that hasn't is asked as ever, and stale past its interval
    as any share is, its day counting in full."""
    server = market
    SHUT.update(HALT=et(2026, 11, 17, 15, 59))
    enable(server, "quoting-test")
    halt = watch(server, make_user(server, "jane"), "HALT")
    clock.fix(et(2026, 11, 18, 10, 30).astimezone(dt.UTC))
    quotes.refresh(server)
    clock.fix(et(2026, 11, 18, 12, 30).astimezone(dt.UTC))
    assert quotes.refresh(server)["quoted"] == 1  # SPY says open: the share is asked again
    clock.fix(et(2026, 11, 18, 14, 30).astimezone(dt.UTC))
    quotes.refresh(server)
    assert CALLS == ["HALT", "SPY", "HALT", "HALT"]  # SPY asked once that day
    assert shut(server) == set()
    q = kept(server)[halt]
    assert not quotes.is_stale("equity", q, et(2026, 11, 18, 15, 59), EVERY, shut(server))
    # Its last taken at 2:30 PM: past 2h 15m of the market's hours, the next morning, stale.
    assert quotes.is_stale("equity", q, et(2026, 11, 19, 10, 46), EVERY, shut(server))
    assert not quotes.is_stale("equity", q, et(2026, 11, 19, 10, 46), EVERY)  # the old rule


def test_with_spy_unavailable_the_watched_shares_decide_and_it_is_asked_once(market):
    server = market
    SHUT.update(AAPL=et(2026, 11, 25, 15, 59))
    DOWN.add("SPY")
    enable(server, "quoting-test")
    watch(server, make_user(server, "jane"), "AAPL")
    clock.fix(et(*THANKSGIVING, 10, 30).astimezone(dt.UTC))
    quotes.refresh(server)
    clock.fix(et(*THANKSGIVING, 12, 30).astimezone(dt.UTC))
    assert quotes.refresh(server)["quoted"] == 0  # shut, as the shares show
    clock.fix(et(*THANKSGIVING, 14, 30).astimezone(dt.UTC))
    quotes.refresh(server)
    assert CALLS == ["AAPL", "SPY"]
    assert dt.date(*THANKSGIVING) in shut(server)


def test_spy_is_asked_again_on_another_day(market):
    server = market
    SHUT.update(HALT=et(2026, 11, 17, 15, 59))
    enable(server, "quoting-test")
    watch(server, make_user(server, "jane"), "HALT")
    for day in (18, 19):
        clock.fix(et(2026, 11, day, 10, 30).astimezone(dt.UTC))
        quotes.refresh(server)
        clock.fix(et(2026, 11, day, 12, 30).astimezone(dt.UTC))
        quotes.refresh(server)
    assert CALLS == ["HALT", "SPY", "HALT"] * 2
    assert set(server.market_days) == {dt.date(2026, 11, 19)}  # the earlier day's word goes


def spy_asked_on_a_holiday(server) -> str:
    """A share shut since the day before Thanksgiving, and a coin, both watched and quoted
    once that morning: the next run asks SPY first. The coin's id."""
    SHUT.update(AAPL=et(2026, 11, 25, 15, 59))
    enable(server, "quoting-test", 1)
    enable(server, "second-test", 2)
    jane = make_user(server, "jane")
    watch(server, jane, "AAPL")
    btc = watch(server, jane, "BTC", "crypto")
    clock.fix(et(*THANKSGIVING, 10, 30).astimezone(dt.UTC))
    quotes.refresh(server)
    CALLS.clear()
    clock.fix(et(*THANKSGIVING, 12, 30).astimezone(dt.UTC))
    return btc


def test_spy_held_by_its_sources_limits_sets_the_source_aside_and_the_shares_decide(market):
    server = market
    RAISE["SPY"] = Later("quoting-test", 600)
    btc = spy_asked_on_a_holiday(server)
    assert quotes.refresh(server)["quoted"] == 1
    assert CALLS == ["SPY", "second:BTC"]  # the coin goes straight to the next source
    assert (kept(server)[btc].source, kept(server)[btc].price) == ("second-test", D(7))
    assert dt.date(*THANKSGIVING) in shut(server)


@pytest.mark.parametrize(
    "failure, logged",
    [(SourceError("Quoting answered HTTP 500"), False), (ValueError("unexpected token"), True)],
)
def test_spy_failing_leaves_the_shares_to_decide_and_logs_only_the_unexpected(
    market, caplog, failure, logged
):
    server = market
    RAISE["SPY"] = failure
    btc = spy_asked_on_a_holiday(server)
    with caplog.at_level("WARNING", logger="moolakata.prices"):
        assert quotes.refresh(server)["quoted"] == 1
    assert CALLS == ["SPY", "BTC"]  # the source isn't set aside for a failure
    assert kept(server)[btc].source == "quoting-test"
    assert dt.date(*THANKSGIVING) in shut(server)
    warned = [r.getMessage() for r in caplog.records]
    assert warned == (
        ["quoting-test failed to quote SPY: ValueError('unexpected token')"] if logged else []
    )


def test_a_stop_while_spy_is_asked_ends_the_run_and_keeps_nothing(market):
    server = market
    RAISE["SPY"] = Stopping()
    btc = spy_asked_on_a_holiday(server)
    was = kept(server)[btc].fetchedAt
    with pytest.raises(Stopping):
        quotes.refresh(server)
    assert CALLS == ["SPY"] and kept(server)[btc].fetchedAt == was
    assert dt.date(*THANKSGIVING) not in server.market_days  # asked again at the next run


@pytest.mark.parametrize("spy_watched", [True, False])
def test_spy_is_asked_as_a_fund_of_a_source_built_with_the_servers_client_and_the_runs_limits(
    market, spy_watched
):
    """S4.4.1: SPY's word is asked as any quote is: of a source built to call out under the
    task's limits, by the id of the SPY watched (none when nobody watches it)."""
    server = market
    SHUT.update(AAPL=et(2026, 11, 25, 15, 59), SPY=et(2026, 11, 25, 15, 59))
    enable(server, "hosted-test")
    jane = make_user(server, "jane")
    watch(server, jane, "AAPL")
    spy = watch(server, jane, "SPY", "etf") if spy_watched else ""
    clock.fix(et(*THANKSGIVING, 10, 30).astimezone(dt.UTC))
    quotes.refresh(server)
    ASKED.clear()
    clock.fix(et(*THANKSGIVING, 12, 30).astimezone(dt.UTC))
    ctx = TaskContext("quotes", threading.Event(), ProviderLimits())
    quotes.refresh(server, ctx)
    # Built with a client, and no share asked after it.
    assert [(Ref(spy, "SPY", "etf"), True)] == ASKED
    assert server.market_days == {dt.date(*THANKSGIVING): True}
    assert ctx.limits.delay("hosted-test") > 0  # the call counted against the run's limits


def test_spys_word_is_never_another_funds_quote(market):
    """S4.4.1: the fund asked for the day's word is SPY alone: a watched fund of another symbol
    is neither asked in its place nor given SPY's quote, and stays unasked on a shut day."""
    server = market
    day_before = et(2026, 11, 25, 15, 59)
    SHUT.update(AAPL=day_before, VT=day_before, SPY=day_before)
    enable(server, "quoting-test")
    jane = make_user(server, "jane")
    watch(server, jane, "AAPL")
    vt = watch(server, jane, "VT", "etf")
    clock.fix(et(*THANKSGIVING, 10, 30).astimezone(dt.UTC))
    quotes.refresh(server)
    was = kept(server)[vt]
    CALLS.clear()
    clock.fix(et(*THANKSGIVING, 12, 30).astimezone(dt.UTC))
    assert quotes.refresh(server) == {"quoted": 0, "removed": 0}
    assert CALLS == ["SPY"]
    assert (kept(server)[vt].fetchedAt, kept(server)[vt].quotedAt) == (was.fetchedAt, was.quotedAt)


def test_a_watched_spy_asked_for_the_days_word_is_quoted_once_in_the_run(market):
    """S4.4.1: SPY's quote that gave the day's word is its Watchlist quote for the run: on a day
    it says open, the shares are asked as ever and SPY isn't asked again."""
    server = market
    SHUT.update(HALT=et(2026, 11, 17, 15, 59), SPY=et(2026, 11, 17, 15, 59))
    enable(server, "quoting-test")
    jane = make_user(server, "jane")
    watch(server, jane, "HALT")
    spy = watch(server, jane, "SPY", "etf")
    clock.fix(et(2026, 11, 18, 10, 30).astimezone(dt.UTC))
    quotes.refresh(server)  # both quoted, each with the day before's trade
    del SHUT["SPY"]  # SPY has traded today
    CALLS.clear()
    clock.fix(et(2026, 11, 18, 12, 30).astimezone(dt.UTC))
    assert quotes.refresh(server)["quoted"] == 2
    assert CALLS == ["SPY", "HALT"]
    assert server.market_days == {dt.date(2026, 11, 18): False}
    assert kept(server)[spy].quotedAt == et(2026, 11, 18, 12, 15)


def test_the_interval_is_read_at_each_run():
    minutes = [120]
    started = dt.datetime(2026, 11, 18, 12, tzinfo=dt.UTC)
    every = Spaced(lambda: minutes[0])
    assert every.next_due(None, started) == started + dt.timedelta(seconds=30)
    assert every.next_due(started, started) == started + dt.timedelta(hours=2)
    minutes[0] = 15
    assert every.next_due(started, started) == started + dt.timedelta(minutes=15)


# ---------- the task ----------

CALLS: list[str] = []
# A symbol's last trade, where it isn't the source's delay before now.
SHUT: dict[str, dt.datetime] = {}
# Symbols the source answers with a failure.
DOWN: set[str] = set()
# Symbols the source answers by raising what is given.
RAISE: dict[str, BaseException] = {}


@register
class Quoting(TickerSource):
    """Quotes each symbol at a price its name gives: FAIL fails, SLOW waits, NONE has none."""

    name = "quoting-test"
    label = "Quoting"
    classes = frozenset({"equity", "etf", "crypto"})
    quote_delay = 15

    def history(self, ref, start, end):
        return []

    def intraday(self, ref):
        CALLS.append(ref.symbol)
        if ref.symbol in RAISE:
            raise RAISE[ref.symbol]
        if ref.symbol == "FAIL" or ref.symbol in DOWN:
            raise SourceError("Quoting answered HTTP 500")
        if ref.symbol == "ODD":
            raise ValueError("unexpected token")
        if ref.symbol == "SLOW":
            raise Later("quoting-test", 600)
        if ref.symbol == "STOP":
            raise Stopping
        if ref.symbol == "NONE":
            return None
        if ref.symbol in SHUT:
            return Intraday(D("10.50"), SHUT[ref.symbol].astimezone(dt.UTC))
        return Intraday(D("10.50"), clock.now() - dt.timedelta(minutes=15))


@register
class Second(Quoting):
    name = "second-test"
    label = "Second"

    def intraday(self, ref):
        CALLS.append("second:" + ref.symbol)
        return Intraday(D("7"), clock.now())


# What the source that calls out was asked, and whether it was built with a client.
ASKED: list[tuple[Ref, bool]] = []


@register
class Hosted(Quoting):
    """A source that calls out and keeps limits, as CBOE does."""

    name = "hosted-test"
    label = "Hosted"
    hosts = ("quotes.example",)
    limits = ((1, 60.0),)

    def intraday(self, ref):
        ASKED.append((ref, self.client is not None))
        self.wait()
        return super().intraday(ref)


@pytest.fixture
def market(server):
    CALLS.clear()
    ASKED.clear()
    SHUT.clear()
    DOWN.clear()
    RAISE.clear()
    clock.fix(et(2026, 11, 18, 14).astimezone(dt.UTC))
    yield server
    clock.fix(None)


def enable(server, name, cls_order=1):
    with server.db.tx(unscoped="test") as s:
        prefs = {c: cls_order for c in ("equity", "etf", "crypto")}
        s.add(
            PriceSource(
                createdById=SYSTEM,
                id=ids.new_id("Src"),
                name=name,
                enabled=True,
                preference=json.dumps(prefs),
            )
        )


def watch(server, user, symbol, cls="equity") -> str:
    with server.db.tx(unscoped="test") as s:
        inst = repo.instrument(s, symbol, None, cls)
        s.add(WatchedInstrument(userId=user.id, instrumentId=inst.id))
        return inst.id


def kept(server) -> dict[str, Quote]:
    with server.db.read(unscoped="test") as s:
        return {q.instrumentId: q for q in s.scalars(select(Quote))}


def test_the_task_quotes_each_watched_instrument_and_replaces_its_quote(market, monkeypatch):
    server = market
    told = []
    monkeypatch.setattr(server.events, "publish", lambda *a, **kw: told.append((a, kw)))
    jane, bart = make_user(server, "jane"), make_user(server, "bart")
    enable(server, "quoting-test")
    aapl = watch(server, jane, "AAPL")
    watch(server, bart, "AAPL")
    assert quotes.refresh(server) == {"quoted": 1, "removed": 0}
    q = kept(server)[aapl]
    assert (q.price, q.source, q.delayMinutes) == (D("10.50"), "quoting-test", 15)
    assert q.quotedAt == clock.now() - dt.timedelta(minutes=15)
    assert told == [(("quotes", {"taken": 1}), {"users": sorted([jane.id, bart.id])})]
    clock.fix(clock.now() + dt.timedelta(hours=1))
    quotes.refresh(server)
    again = kept(server)
    assert list(again) == [aapl] and again[aapl].quotedAt == clock.now() - dt.timedelta(minutes=15)
    assert again[aapl].id == q.id  # the one quote, replaced: never a history
    assert CALLS == ["AAPL", "AAPL"]  # once a run for both watchers


def test_a_failed_quote_leaves_the_one_before_and_the_next_source_is_asked(market):
    server = market
    jane = make_user(server, "jane")
    enable(server, "quoting-test", 1)
    enable(server, "second-test", 2)
    fail = watch(server, jane, "FAIL")
    odd = watch(server, jane, "ODD")
    none = watch(server, jane, "NONE")
    quotes.refresh(server)
    got = kept(server)
    assert got[fail].price == got[odd].price == got[none].price == D(7)  # from the second
    assert sorted(CALLS) == sorted(
        ["FAIL", "ODD", "NONE", "second:FAIL", "second:ODD", "second:NONE"]
    )


def test_a_source_held_by_its_limits_is_set_aside_for_the_run(market):
    server = market
    jane = make_user(server, "jane")
    enable(server, "quoting-test", 1)
    enable(server, "second-test", 2)
    # A share and a coin of one ticker: whichever is asked first sets the source aside, and
    # the other goes straight to the next.
    share, coin = watch(server, jane, "SLOW"), watch(server, jane, "SLOW", "crypto")
    quotes.refresh(server)
    assert kept(server)[share].price == kept(server)[coin].price == D(7)
    assert CALLS.count("SLOW") == 1 and CALLS.count("second:SLOW") == 2


def test_what_isnt_due_or_has_no_quote_here_isnt_asked(market):
    server = market
    jane = make_user(server, "jane")
    enable(server, "quoting-test")
    watch(server, jane, "VTSAX", "mutual-fund")  # a daily NAV only
    watch(server, jane, "BTC", "crypto")
    clock.fix(et(2026, 11, 21, 12).astimezone(dt.UTC))  # a Saturday
    watch(server, jane, "AAPL")
    assert quotes.refresh(server)["quoted"] == 1
    assert CALLS == ["BTC"]


def test_no_source_that_quotes_with_no_key_means_no_quote(market):
    server = market
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        s.add(PriceSource(createdById=SYSTEM, id=ids.new_id("Src"), name="tiingo", enabled=True))
    watch(server, jane, "AAPL")
    assert quotes.refresh(server) == {"quoted": 0, "removed": 0}
    assert kept(server) == {}


def test_only_a_source_that_quotes_with_a_delay_and_no_key_is_asked_through_the_day():
    """S4.4: a source of daily closes alone isn't asked for a quote, nor one that needs a
    key, whatever it could quote."""

    class Closes(TickerSource):
        name, label, classes = "closes-test", "Closes", frozenset({"equity"})

        def history(self, ref, start, end):
            return []

    class KeyedQuotes(Closes):
        name, label, needs_key, quote_delay = "keyed-quotes-test", "Keyed quotes", True, 0

    def source(name):
        return PriceSource(createdById=SYSTEM, id=ids.new_id("Src"), name=name, enabled=True)

    register(Closes)
    register(KeyedQuotes)
    try:
        rows = [source("closes-test"), source("keyed-quotes-test"), source("cboe")]
        assert [r.name for r in quotes.quoting(rows, "equity")] == ["cboe"]
    finally:
        SOURCES.pop("closes-test", None)
        SOURCES.pop("keyed-quotes-test", None)


def test_only_a_live_users_watch_of_a_live_instrument_is_quoted(market):
    """A deleted user's Watchlist, and an instrument since deleted, are quoted for nobody."""
    server = market
    jane, bart = make_user(server, "jane"), make_user(server, "bart")
    aapl, gone = watch(server, jane, "AAPL"), watch(server, jane, "GONE")
    watch(server, bart, "AAPL")
    watch(server, bart, "TSLA")
    with server.db.read(unscoped="test") as s:
        assert set(quotes.watched(s)[aapl]) == {jane.id, bart.id}
    with server.db.tx(unscoped="test") as s:
        s.get(User, bart.id).mark_deleted(SYSTEM)
        s.get(Instrument, gone).mark_deleted(SYSTEM)
    with server.db.read(unscoped="test") as s:
        assert quotes.watched(s) == {aapl: {jane.id}}


def test_a_quote_nobody_watches_goes(market):
    server = market
    jane = make_user(server, "jane")
    enable(server, "quoting-test")
    aapl = watch(server, jane, "AAPL")
    quotes.refresh(server)
    with server.db.tx(unscoped="test") as s:
        s.scalars(select(WatchedInstrument)).one().mark_deleted(jane.id)
    assert quotes.refresh(server) == {"quoted": 0, "removed": 1}
    assert aapl not in kept(server)


def test_the_task_stops_when_the_server_does(market):
    server = market
    enable(server, "quoting-test")
    watch(server, make_user(server, "jane"), "AAPL")
    stop = threading.Event()
    stop.set()
    with pytest.raises(Stopping):
        quotes.refresh(server, TaskContext("quotes", stop, ProviderLimits()))


def test_a_stop_while_a_source_is_asked_ends_the_run_and_keeps_nothing(market):
    server = market
    enable(server, "quoting-test", 1)
    enable(server, "second-test", 2)
    watch(server, make_user(server, "jane"), "STOP")
    with pytest.raises(Stopping):
        quotes.refresh(server)
    assert kept(server) == {} and CALLS == ["STOP"]  # never on to the next source


def test_a_watched_instrument_is_asked_by_its_id_and_class_of_a_source_built_for_the_run(market):
    """S4.4: each instrument is asked as itself, by its id, symbol and class, of a source built
    to call out with the server's client under the task's limits."""
    server = market
    enable(server, "hosted-test")
    aapl = watch(server, make_user(server, "jane"), "AAPL")
    ctx = TaskContext("quotes", threading.Event(), ProviderLimits())
    assert quotes.refresh(server, ctx)["quoted"] == 1
    assert [(Ref(aapl, "AAPL", "equity"), True)] == ASKED
    assert ctx.limits.delay("hosted-test") > 0  # the call counted against the run's limits


@pytest.mark.parametrize("dev", [True, False])
def test_the_dev_stub_quotes_on_a_dev_server_alone(market, monkeypatch, dev):
    """S4.2: the stub is a source in dev mode only."""
    server = market
    monkeypatch.setattr(server, "config", dataclasses.replace(server.config, dev=dev))
    enable(server, "stub")
    aapl = watch(server, make_user(server, "jane"), "AAPL")
    assert quotes.refresh(server)["quoted"] == int(dev)
    assert {i: q.source for i, q in kept(server).items()} == ({aapl: "stub"} if dev else {})


@pytest.mark.parametrize(
    "failure, logged",
    [(SourceError("Quoting answered HTTP 500"), 0), (ValueError("unexpected token"), 1)],
)
def test_a_failed_quote_is_logged_only_when_the_failure_is_unexpected(
    market, caplog, failure, logged
):
    """A source's own refusal is its answer, kept as its error; anything else is a fault in it,
    worth a line in the log."""
    server = market
    RAISE["AAPL"] = failure
    enable(server, "quoting-test")
    watch(server, make_user(server, "jane"), "AAPL")
    with caplog.at_level("WARNING", logger="moolakata.prices"):
        assert quotes.refresh(server)["quoted"] == 0
    assert len([r for r in caplog.records if r.name == "moolakata.prices"]) == logged


@register
class Ticking(Quoting):
    """A source whose every answer takes forty seconds."""

    name = "ticking-test"
    label = "Ticking"

    def intraday(self, ref):
        clock.fix(clock.now() + dt.timedelta(seconds=40))
        return super().intraday(ref)


def test_a_quote_taken_is_dated_at_its_runs_start_however_long_its_source_takes(market):
    """A run takes its quotes as of the instant it found them due, a new one as a replaced one,
    so a slow source never moves when the next is due."""
    server = market
    enable(server, "ticking-test")
    aapl = watch(server, make_user(server, "jane"), "AAPL")
    for _ in range(2):  # taken, then replaced
        start = clock.now()
        quotes.refresh(server)
        assert kept(server)[aapl].fetchedAt == start


def test_spys_word_is_as_of_its_runs_start_however_long_its_source_takes(market):
    """S4.4.1: SPY asked a moment before midnight of a holiday, its answer coming after it,
    still shuts the holiday: the word is the run's, about the day the run began on."""
    server = market
    SHUT.update(AAPL=et(2026, 11, 25, 15, 59), SPY=et(2026, 11, 25, 15, 59))
    enable(server, "ticking-test")
    watch(server, make_user(server, "jane"), "AAPL")
    clock.fix(et(*THANKSGIVING, 10, 30).astimezone(dt.UTC))
    quotes.refresh(server)  # AAPL's quote shows the market shut: SPY is asked next run
    clock.fix((et(*THANKSGIVING, 23, 59) + dt.timedelta(seconds=40)).astimezone(dt.UTC))
    quotes.refresh(server)
    assert CALLS == ["AAPL", "SPY"]
    assert server.market_days == {dt.date(*THANKSGIVING): True}
