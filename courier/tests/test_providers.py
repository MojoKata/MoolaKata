"""Each price provider's parser against recorded answers (requirements S4.2, S4.3, S4.5, S19.7.1):
every answer a source can give, a price, nothing, a refusal, a limit, an error, a body that is
not JSON, no network at all, each becoming a figure or a failure worded for Settings. No
network: a stand-in answers what each test says."""

import datetime as dt
import json
import time
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from moolakata_courier.providers import PROVIDERS
from moolakata_courier.providers.base import (
    Fetch,
    Limited,
    NotListed,
    OutOfTime,
    Provider,
    Ref,
    SourceError,
    register,
)
from moolakata_courier.providers.cboe import Cboe, mark, split_occ
from moolakata_courier.providers.coinbase import Coinbase
from moolakata_courier.providers.massive import Massive
from moolakata_courier.providers.tiingo import Tiingo

d = dt.date
ET = ZoneInfo("America/New_York")
FIXTURES = Path(__file__).parent / "fixtures"
TUESDAY = dt.datetime(2026, 10, 13, 15, tzinfo=dt.UTC)


class Net:
    """A provider's way out, answering each GET with (status, body): a body is JSON unless it
    is bytes; an exception is raised instead. Its clock is where the test says."""

    def __init__(self, *answers, now: dt.datetime = TUESDAY):
        self.answers, self.urls, self.headers, self.at = list(answers), [], [], now

    def now(self) -> dt.datetime:
        return self.at

    def get(self, url, headers=None):
        self.urls.append(url)
        self.headers.append(headers)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if callable(a):
            a = a(url)
        if isinstance(a, Exception):
            raise a
        status, body = a
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()


class Plain(Provider):
    name, label, classes, hosts = "plain", "The plain source", frozenset({"equity"}), ("x.test",)

    def closes(self, ref, start, end):
        return self.get_json("https://x.test/h") or []


@pytest.mark.parametrize(
    ("answer", "outcome"),
    [
        ((200, {"a": 1.5}), {"a": D("1.5")}),  # prices as written, never through a float
        ((399, {"a": 1}), {"a": D(1)}),
        ((404, {}), None),
        ((401, {}), ("source-key-refused", {"status": 401})),
        ((403, {}), ("source-key-refused", {"status": 403})),
        ((429, {}), ("source-limit-exceeded", {})),
        ((400, {}), ("source-http-refused", {"status": 400})),
        ((502, {}), ("source-http-refused", {"status": 502})),
        ((200, b"<html>"), ("source-not-json", {})),
        (TimeoutError(), ("source-unreached", {"kind": "TimeoutError"})),
    ],
)
def test_an_answer_is_a_figure_or_a_failure_worded_for_settings(answer, outcome):
    """A failure by its code and values, its words Courier's table's (S17.3.11)."""
    src = Plain(Net(answer), None)
    if isinstance(outcome, tuple):
        with pytest.raises(SourceError) as e:
            src.get_json("https://x.test/q")
        reason, values = outcome
        assert (e.value.code, e.value.values) == (
            reason,
            {"source": "The plain source", **values},
        )
    else:
        assert src.get_json("https://x.test/q") == outcome


def test_a_price_is_read_as_its_digits_never_through_a_float():
    got = Plain(Net((200, {"a": 0.1})), None).get_json("https://x.test/q")
    assert type(got["a"]) is D and got["a"] == D("0.1")
    listed = Cboe(Net((200, {"data": {"close": 0.1}})), None).listed("quotes", "VTI")
    assert type(listed["close"]) is D and listed["close"] == D("0.1")


def test_a_limit_or_the_jobs_time_passes_through_as_it_is():
    for stop in (Limited(5.0), OutOfTime()):
        with pytest.raises(type(stop)):
            Plain(Net(stop), None).get_json("https://x.test/q")


def test_the_latest_close_is_the_last_of_the_last_ten_days():
    class Three(Plain):
        def closes(self, ref, start, end):
            assert (start, end) == (d(2026, 10, 3), d(2026, 10, 13))
            return [(d(2026, 10, 8), D(9)), (d(2026, 10, 9), D(10)), (d(2026, 10, 12), D(11))]

    assert Three(Net((200, {})), None).latest(Ref("AAA", "equity")) == [(d(2026, 10, 12), D(11))]
    assert Plain(Net((200, [])), None).latest(Ref("AAA", "equity")) == []
    assert Plain(Net((200, {})), None).quote(Ref("AAA", "equity")) is None


def test_every_provider_is_registered_by_its_name_with_its_key_bound_to_its_first_host():
    assert {"tiingo", "massive", "cboe", "coinbase"} == set(PROVIDERS)
    assert PROVIDERS["cboe"] is Cboe and PROVIDERS["tiingo"] is Tiingo
    assert Tiingo.setting() == "priceKey:tiingo" and Tiingo.key_host() == "api.tiingo.com"
    assert Massive.key_host() == "api.polygon.io"
    # Each reads its closes its own way: a source without would raise at its first read.
    assert all(cls.closes is not Provider.closes for cls in PROVIDERS.values())
    with pytest.raises(NotImplementedError):
        Provider(Net((200, {})), None).closes(Ref("AAA", "equity"), d(2026, 10, 1), TUESDAY.date())
    try:
        assert register(Plain) is Plain and PROVIDERS["plain"] is Plain
    finally:
        PROVIDERS.pop("plain", None)


# ---------- Tiingo ----------


def test_tiingo_asks_by_lowercase_symbol_with_its_key_in_a_header_and_reads_past_a_missing_close():
    rows = [
        {"date": "2026-10-12T00:00:00.000Z", "close": None},
        {"date": "2026-10-13T00:00:00.000Z", "close": 101.5},
    ]
    net = Net((200, rows))
    got = Tiingo(net, "k1").closes(Ref("VTI", "etf"), d(2026, 10, 12), d(2026, 10, 13))
    assert got == [(d(2026, 10, 13), D("101.5"))]
    assert net.urls == [
        "https://api.tiingo.com/tiingo/daily/vti/prices?startDate=2026-10-12&endDate=2026-10-13"
    ]
    assert net.headers == [{"Authorization": "Token k1", "Content-Type": "application/json"}]
    assert (
        Tiingo(Net((200, [])), "k").closes(Ref("VTI", "etf"), d(2026, 10, 12), d(2026, 10, 13))
        == []
    )
    with pytest.raises(SourceError, match="refused the key"):
        Tiingo(Net((401, {})), "bad").closes(Ref("VTI", "etf"), d(2026, 1, 1), d(2026, 1, 2))
    for key in (None, ""):
        with pytest.raises(SourceError) as e:
            Tiingo(net, key).closes(Ref("VTI", "etf"), d(2026, 1, 1), d(2026, 1, 2))
        assert (e.value.code, e.value.values) == ("source-key-needed", {"source": "Tiingo"})
    assert Tiingo(net, "k").quote(Ref("VTI", "etf")) is None and Tiingo.quote_delay is None


# ---------- Massive ----------


def utc_midnight(day: dt.date) -> int:
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.UTC).timestamp())


@pytest.fixture
def chicago(monkeypatch):
    """Local time hours behind UTC, so a day read in local time rather than UTC shows."""
    monkeypatch.setenv("TZ", "America/Chicago")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_massive_reads_its_daily_bars_by_their_utc_day_and_needs_its_key(chicago):
    bars = {
        "results": [
            {"t": utc_midnight(d(2026, 10, 15)) * 1000, "c": 6.25},
            {"t": utc_midnight(d(2026, 10, 14)) * 1000, "c": 6.1},
        ]
    }
    net = Net((200, bars))
    got = Massive(net, "k").closes(
        Ref("O:MSFT261120P00480000", "option"), d(2026, 10, 14), d(2026, 10, 15)
    )
    assert got == [(d(2026, 10, 14), D("6.1")), (d(2026, 10, 15), D("6.25"))]
    assert "/ticker/O%3AMSFT261120P00480000/range/1/day/2026-10-14/2026-10-15" in net.urls[0]
    assert net.urls[0].endswith("&apiKey=k")
    empty = Massive(Net((200, {})), "k").closes(Ref("O:X", "option"), d(2026, 1, 1), d(2026, 1, 2))
    assert empty == []
    with pytest.raises(SourceError) as e:
        Massive(net, None).closes(Ref("O:X", "option"), d(2026, 1, 1), d(2026, 1, 2))
    assert (e.value.code, e.value.values) == (
        "source-key-needed",
        {"source": "Massive (Polygon.io)"},
    )


# ---------- Coinbase ----------


def test_coinbase_asks_300_days_a_call_and_leaves_out_todays_open_candle(chicago):
    first = [[utc_midnight(d(2025, 12, 1)), 1, 2, 1, 90000.5, 9]]
    # Newest first, as Coinbase answers; today's candle is still open and is not kept.
    second = [
        [utc_midnight(d(2026, 10, 13)), 1, 2, 1, 99999, 9],
        [utc_midnight(d(2026, 10, 12)), 1, 2, 1, 98000, 9],
        [utc_midnight(d(2026, 9, 27)), 1, 2, 1, 97000, 9],
    ]
    net = Net((200, first), (200, second))
    got = Coinbase(net, None).closes(Ref("btc", "crypto"), d(2025, 12, 1), d(2026, 10, 13))
    assert got == [
        (d(2025, 12, 1), D("90000.5")),
        (d(2026, 9, 27), D(97000)),
        (d(2026, 10, 12), D(98000)),
    ]
    base = "https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400"
    assert net.urls == [
        f"{base}&start=2025-12-01T00:00:00Z&end=2026-09-26T23:59:59Z",
        f"{base}&start=2026-09-27T00:00:00Z&end=2026-10-12T23:59:59Z",
    ]
    assert (
        Coinbase(Net((404, {})), None).closes(Ref("X", "crypto"), d(2026, 10, 1), d(2026, 10, 2))
        == []
    )


def test_coinbase_quotes_a_coins_last_trade_in_utc():
    net = Net((200, {"price": "98000.12", "time": "2026-11-18T18:59:01.5Z"}))
    price, at = Coinbase(net, None).quote(Ref("btc", "crypto"))
    assert price == D("98000.12")
    assert at == dt.datetime(2026, 11, 18, 18, 59, 1, 500000, tzinfo=dt.UTC)
    assert net.urls == ["https://api.exchange.coinbase.com/products/BTC-USD/ticker"]
    offset = Net((200, {"price": "0.15", "time": "2026-11-18T18:59:01-05:00"}))
    price, at = Coinbase(offset, None).quote(Ref("doge", "crypto"))
    assert price == D("0.15") and at.utcoffset() == dt.timedelta(0) and at.hour == 23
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
def test_coinbase_gives_no_quote_for_what_it_cannot_read(body):
    assert Coinbase(Net((200, body)), None).quote(Ref("btc", "crypto")) is None
    assert Coinbase(Net((404, {})), None).quote(Ref("btc", "crypto")) is None


# ---------- CBOE ----------


def test_cboe_marks_options_from_one_chain_per_underlying():
    """S4.5: a chain fetched once marks every contract on it, at the middle of the bid and the
    ask; SPX contracts are found under SPXW too."""
    chains = json.loads((FIXTURES / "cboe-chains.json").read_text())
    net = Net(lambda u: (200, chains[u.rsplit("/", 1)[-1].removesuffix(".json")]))
    src = Cboe(net, None)
    day = d(2026, 10, 14)
    start, end = day - dt.timedelta(days=5), day
    leap = src.closes(Ref("O:AAPL270115C00230000", "option"), start, end)
    assert leap == [(day, D("115.55"))]  # bid 114.30, ask 116.80
    assert src.closes(Ref("O:AAPL261014C00245000", "option"), start, end) == [
        (day, D("97.88"))  # (96.10 + 99.65) / 2 = 97.875, to the even cent
    ]
    weekly = src.closes(Ref("O:SPX261027C07570000", "option"), start, end)
    assert weekly == [(day, D("183.05"))]
    assert src.closes(Ref("O:SPXW261027C07570000", "option"), start, end) == weekly
    assert src.closes(Ref("O:AAPL270115C00999000", "option"), start, end) == []
    assert net.urls == [
        "https://cdn-api.cboe.com/api/global/delayed_quotes/options/AAPL.json",
        "https://cdn-api.cboe.com/api/global/delayed_quotes/options/_SPX.json",
    ]
    # A chain older than the range asked for gives nothing.
    assert src.closes(Ref("O:AAPL270115C00230000", "option"), end + dt.timedelta(1), end) == []


def test_cboe_prices_listed_stocks_and_waits_for_the_close():
    """Stocks and ETFs from CBOE (S4.3): daily closes for a backfill, and the day's close from
    the quote only once the market has closed; a symbol it does not list is answered so."""
    answers = json.loads((FIXTURES / "cboe-listed.json").read_text())

    def answer(url):
        key = url.split("/delayed_quotes/", 1)[1].removesuffix(".json")
        return (200, answers[key]) if key in answers else (403, {})

    tsla = Ref("TSLA", "equity")
    start, day = d(2026, 10, 1), d(2026, 10, 14)
    # 2:00 PM Eastern: the history only, up to yesterday's close.
    rows = Cboe(Net(answer, now=dt.datetime(2026, 10, 14, 18, tzinfo=dt.UTC)), None).closes(
        tsla, start, day
    )
    assert rows[-1] == (d(2026, 10, 13), D("375.23")) and len(rows) == 7
    # 8:00 PM Eastern: today's close from the quote.
    rows = Cboe(Net(answer, now=dt.datetime(2026, 10, 15, tzinfo=dt.UTC)), None).closes(
        tsla, start, day
    )
    assert rows[-1] == (day, D("367.16")) and len(rows) == 8
    with pytest.raises(NotListed, match="does not list VFIAX"):
        Cboe(Net(answer), None).closes(Ref("VFIAX", "etf"), start, day)
    assert "mutual-fund" not in Cboe.classes


def test_cboe_names_what_it_cannot_read():
    with pytest.raises(SourceError, match="MSFT is not an OCC option ticker"):
        split_occ("MSFT")
    assert split_occ("O:MSFT261120P00480000") == ("MSFT", "261120P00480000")
    assert split_occ("X261120P00480000") == ("X", "261120P00480000")
    with pytest.raises(SourceError):
        split_occ("261120P00480000")
    with pytest.raises(SourceError, match="answered without a date for _SPX"):
        Cboe(Net((200, {"data": {"options": []}})), None).chain("_SPX")
    with pytest.raises(SourceError, match="answered without a date for MSFT"):
        Cboe(Net((404, {})), None).chain("MSFT")
    cases = [
        (TimeoutError(), SourceError, "source-unreached", {"kind": "TimeoutError"}),
        ((404, {}), NotListed, "source-symbol-not-listed", {"symbol": "VTI"}),
        ((403, {}), NotListed, "source-symbol-not-listed", {"symbol": "VTI"}),
        ((400, {}), SourceError, "source-http-refused", {"status": 400}),
        ((500, {}), SourceError, "source-http-refused", {"status": 500}),
        ((200, b"nope"), SourceError, "source-not-json", {}),
        ((200, [1, 2]), SourceError, "source-not-json", {}),
    ]
    for answer, kind, reason, values in cases:
        with pytest.raises(kind) as e:
            Cboe(Net(answer), None).listed("quotes", "VTI")
        source = {"source": "CBOE delayed quotes"}
        assert (e.value.code, e.value.values) == (reason, {**source, **values})
    assert Cboe(Net((399, {"data": 1})), None).listed("quotes", "VTI") == 1


@pytest.mark.parametrize(
    ("row", "want"),
    [
        ({"bid": 0.5, "ask": 0.7}, D("0.60")),  # a quote under a dollar is still a quote
        ({"bid": 1.2, "ask": 1.2, "last_trade_price": 1.3}, D("1.20")),  # a locked market
        ({"bid": 0.5, "last_trade_price": 0.7}, D("0.70")),  # no ask: the last trade
        ({"bid": 1.2, "ask": 1.1, "last_trade_price": 1.3}, D("1.30")),  # a crossed quote
        ({"last_trade_price": 0.5}, D("0.50")),  # a last trade under a dollar
        ({"bid": 1.00, "ask": 1.01}, D("1.00")),  # half a cent, to the even cent
        ({"bid": 1.01, "ask": 1.02}, D("1.02")),
        ({"bid": 0, "ask": 1.2, "last_trade_price": 1.005}, D("1.00")),
        ({"bid": 0, "ask": 0, "last_trade_price": 0}, None),  # never traded
    ],
)
def test_a_contracts_mark_is_its_mid_or_its_last_trade(row, want):
    assert mark(row) == want


def test_cboe_dates_a_chain_by_its_last_trade_or_else_its_timestamp_and_asks_it_once():
    both = {"timestamp": "2026-10-12 17:00:00", "data": {"last_trade_time": "2026-10-13T16:00"}}
    assert Cboe(Net((200, both)), None).chain("_SPX")[0] == d(2026, 10, 13)
    stamped = {"timestamp": "2026-10-12 17:00:00", "data": {"options": []}}
    net = Net((200, stamped))
    src = Cboe(net, None)
    assert src.chain("_SPX") == (d(2026, 10, 12), {})
    src.chain("_SPX")  # one answer for every contract on the chain
    assert len(net.urls) == 1


EASTERN_CLOSE = dt.datetime(2026, 10, 13, 20, 15, tzinfo=dt.UTC)  # 4:15 PM in New York


def test_cboe_keeps_closes_in_the_range_and_todays_from_the_quote_once_closed():
    rows = [
        {"date": "2026-10-08", "close": 1},  # before the range
        {"date": "2026-10-09", "close": 2},  # its first day
        {"date": "2026-10-12", "close": None},
        {"date": "2026-10-14", "close": 9},  # after it
    ]
    quote = {"last_trade_time": "2026-10-13T16:00:00", "close": 5}
    net = Net((200, {"data": rows}), (200, {"data": quote}), now=EASTERN_CLOSE)
    got = Cboe(net, None).closes(Ref("vti", "etf"), d(2026, 10, 9), d(2026, 10, 13))
    assert got == [(d(2026, 10, 9), D(2)), (d(2026, 10, 13), D(5))]
    assert net.urls[0].endswith("/charts/historical/VTI.json")
    # Its last day is in the range too.
    net = Net((200, {"data": rows}), (200, {"data": {}}), now=EASTERN_CLOSE)
    got = Cboe(net, None).closes(Ref("VTI", "etf"), d(2026, 10, 10), d(2026, 10, 14))
    assert got == [(d(2026, 10, 14), D(9))]


@pytest.mark.parametrize(
    ("now", "quote", "want"),
    [
        (EASTERN_CLOSE, {"last_trade_time": "2026-10-13T16:00:00", "close": 5}, [D(5)]),
        (
            EASTERN_CLOSE - dt.timedelta(seconds=1),
            {"last_trade_time": "2026-10-13", "close": 5},
            [],
        ),
        (EASTERN_CLOSE, {"last_trade_time": "2026-10-12T16:00:00", "close": 5}, []),  # yesterday's
        (EASTERN_CLOSE, {"close": 5}, []),
        (EASTERN_CLOSE, {"last_trade_time": "2026-10-13T16:00:00", "close": 0}, []),
    ],
)
def test_cboe_takes_todays_close_from_a_quote_of_today_after_the_close(now, quote, want):
    net = Net((200, {"data": []}), (200, {"data": quote}), now=now)
    got = Cboe(net, None).closes(Ref("VTI", "etf"), d(2026, 10, 13), d(2026, 10, 13))
    assert got == [(d(2026, 10, 13), p) for p in want]


def chain_of(day, rows):
    return {"data": {"last_trade_time": f"{day.isoformat()}T16:00:00", "options": rows}}


def test_cboe_marks_an_adjusted_contract_from_its_underlyings_chain():
    rows = [{"option": "FDX1261120C00050000", "bid": 1, "ask": 1.2}]
    net = Net((200, chain_of(d(2026, 10, 13), rows)))
    ref = Ref("O:FDX1261120C00050000", "option")
    assert Cboe(net, None).closes(ref, d(2026, 10, 13), d(2026, 10, 13)) == [
        (d(2026, 10, 13), D("1.10"))
    ]
    assert net.urls == ["https://cdn-api.cboe.com/api/global/delayed_quotes/options/FDX.json"]


def test_cboe_leaves_out_a_contract_with_no_price_or_a_chain_outside_the_range():
    rows = [{"option": "MSFT261120P00480000", "bid": 0, "ask": 0, "last_trade_price": 0}]
    src = Cboe(Net((200, chain_of(d(2026, 10, 13), rows))), None)
    ref = Ref("O:MSFT261120P00480000", "option")
    assert src.closes(ref, d(2026, 10, 13), d(2026, 10, 13)) == []
    assert src.closes(ref, d(2026, 10, 14), d(2026, 10, 15)) == []
    assert src.closes(ref, d(2026, 10, 10), d(2026, 10, 12)) == []


def test_cboe_quotes_a_share_at_its_last_trade_in_eastern_time():
    net = Net((200, {"data": {"current_price": 366.78, "last_trade_time": "2026-10-14T15:59:59"}}))
    price, at = Cboe(net, None).quote(Ref("tsla", "equity"))
    assert price == D("366.78")
    assert at == dt.datetime(2026, 10, 14, 15, 59, 59, tzinfo=ET).astimezone(dt.UTC)
    assert at.utcoffset() == dt.timedelta(0)
    assert net.urls == ["https://cdn-api.cboe.com/api/global/delayed_quotes/quotes/TSLA.json"]
    offset = Net(
        (200, {"data": {"current_price": 0.01, "last_trade_time": "2026-10-14T20:00:00+00:00"}})
    )
    assert Cboe(offset, None).quote(Ref("spy", "etf")) == (
        D("0.01"),
        dt.datetime(2026, 10, 14, 20, tzinfo=dt.UTC),
    )
    assert Cboe.quote_delay == 15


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
def test_cboe_gives_no_quote_for_what_it_cannot_read(data):
    assert Cboe(Net((200, {"data": data})), None).quote(Ref("tsla", "equity")) is None


def test_cboe_quotes_no_option_and_says_when_it_does_not_list_a_share():
    net = Net((200, {"data": {"current_price": 5, "last_trade_time": "2026-10-14T15:59:59"}}))
    assert Cboe(net, None).quote(Ref("O:X261120P00480000", "option")) is None
    assert net.urls == []
    with pytest.raises(NotListed, match="does not list TSLA"):
        Cboe(Net((404, {})), None).quote(Ref("tsla", "equity"))


# ---------- the way out ----------


class Answered:
    def __init__(self, status=200, content=b"{}"):
        self.status_code, self.content = status, content


class Client:
    def __init__(self):
        self.asked = []

    def get(self, url, headers=None):
        self.asked.append((url, headers))
        return Answered()


def test_each_call_is_counted_against_the_limits_before_it_is_made_and_none_once_time_is_spent():
    client, left, now = Client(), [None, 99.0], [0.0]
    fetch = Fetch(
        client, lambda: left.pop(0), lambda: 1791903600.0, budget=10, monotonic=lambda: now[0]
    )
    assert fetch.get("https://x.test/a", {"h": "1"}) == (200, b"{}")
    with pytest.raises(Limited) as e:
        fetch.get("https://x.test/b")
    assert e.value.until == 99.0 and client.asked == [("https://x.test/a", {"h": "1"})]
    now[0] = 10
    with pytest.raises(OutOfTime):
        fetch.get("https://x.test/c")
    assert fetch.now() == dt.datetime(2026, 10, 13, 15, tzinfo=dt.UTC)
