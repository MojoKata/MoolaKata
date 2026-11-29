"""The Watchlist's quotes through the day (requirements S4.4, S4.7): each source's quote and
what it can't read, the market's hours, when a quote is due and when it is stale, and the task
that takes them, replacing each and dropping one nobody watches. No network: a client answers
what each test says."""

import datetime as dt
import json
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from conftest import make_user
from sqlalchemy import select

from moolakata import clock, ids
from moolakata.prices import quotes
from moolakata.prices.base import Intraday, Ref, SourceError, TickerSource, register
from moolakata.prices.cboe import Cboe
from moolakata.prices.coinbase import Coinbase
from moolakata.prices.stub import Stub
from moolakata.prices.tiingo import Tiingo
from moolakata.store.entities.prices import PriceSource, Quote, WatchedInstrument
from moolakata.store.repos import ledger as repo
from moolakata.tasks import Later, ProviderLimits, Spaced, Stopping, TaskContext

ET = ZoneInfo("America/New_York")


def et(y, m, d, hh, mm=0) -> dt.datetime:
    return dt.datetime(y, m, d, hh, mm, tzinfo=ET)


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
    with pytest.raises(SourceError, match="doesn't list TSLA"):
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
    assert quotes.is_stale(cls, quoted, 15, now, dt.timedelta(hours=2)) is stale


@pytest.mark.parametrize(
    ("cls", "quoted", "now", "due"),
    [
        ("equity", None, et(2026, 11, 18, 12), True),  # open
        ("equity", None, et(2026, 11, 18, 8), False),  # before the open
        ("equity", None, et(2026, 11, 18, 17), True),  # after the close, none yet
        ("equity", et(2026, 11, 18, 15), et(2026, 11, 18, 17), True),  # the day's last
        ("equity", et(2026, 11, 18, 16, 1), et(2026, 11, 18, 17), False),  # had it
        ("equity", None, et(2026, 11, 21, 12), False),  # a Saturday
        ("crypto", None, et(2026, 11, 21, 3), True),  # any hour
        ("crypto", et(2026, 11, 21, 3), et(2026, 11, 21, 3), True),
    ],
)
def test_a_share_is_quoted_while_the_market_is_open_and_once_after(cls, quoted, now, due):
    assert quotes.due(cls, quoted, now) is due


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
        if ref.symbol == "FAIL":
            raise SourceError("Quoting answered HTTP 500")
        if ref.symbol == "ODD":
            raise ValueError("unexpected token")
        if ref.symbol == "SLOW":
            raise Later("quoting-test", 600)
        if ref.symbol == "STOP":
            raise Stopping
        if ref.symbol == "NONE":
            return None
        return Intraday(D("10.50"), clock.now() - dt.timedelta(minutes=15))


@register
class Second(Quoting):
    name = "second-test"
    label = "Second"

    def intraday(self, ref):
        CALLS.append("second:" + ref.symbol)
        return Intraday(D("7"), clock.now())


@pytest.fixture
def market(server):
    CALLS.clear()
    clock.fix(et(2026, 11, 18, 14).astimezone(dt.UTC))
    yield server
    clock.fix(None)


def enable(server, name, cls_order=1):
    with server.db.tx(unscoped="test") as s:
        prefs = {c: cls_order for c in ("equity", "etf", "crypto")}
        s.add(
            PriceSource(id=ids.new_id("Src"), name=name, enabled=True, preference=json.dumps(prefs))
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
        s.add(PriceSource(id=ids.new_id("Src"), name="tiingo", enabled=True))
    watch(server, jane, "AAPL")
    assert quotes.refresh(server) == {"quoted": 0, "removed": 0}
    assert kept(server) == {}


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
    import threading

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
