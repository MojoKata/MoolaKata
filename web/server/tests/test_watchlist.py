"""The Watchlist (requirements S12.2.12, S4.4): a user's own list of instruments, added by
symbol and removed, each priced by its quote through the day or its last close, with its day's
and year's change and its last 30 days; nobody else's to read or change."""

import datetime as dt
import json
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from conftest import make_user, sign_in
from edits import change, create, remove, saved
from sqlalchemy import select

from moolakata import clock, ids
from moolakata.prices import refresh as pricing
from moolakata.store.entities.accounts import Instrument
from moolakata.store.entities.prices import Price, PriceSource, Quote, WatchedInstrument
from moolakata.store.repos import ledger as repo

# A Wednesday at 2:00 PM Eastern, the market open.
NOW = dt.datetime(2026, 11, 18, 19, 0, tzinfo=dt.UTC)
TODAY = NOW.date()


@pytest.fixture
def fixed():
    clock.fix(NOW)
    yield
    clock.fix(None)


def items(c) -> list[dict]:
    r = c.get("/ui/api/watchlist")
    assert r.status_code == 200, r.text
    return r.json()["items"]


def add(c, symbol: str, **fields):
    return create(c, "Watch", symbol=symbol, **fields)


def refused(r, code: str, status: int = 422) -> str:
    """The save refused at the symbol's field, with the code given: its words."""
    assert r.status_code == status, r.text
    [e] = r.json()["errors"]
    assert (e["field"], e["code"]) == ("symbol", code)
    return e["message"]


def closes(server, symbol: str, cls: str, rows: list[tuple[dt.date, str]], source="cboe") -> str:
    with server.db.tx(unscoped="test") as s:
        inst = repo.instrument(s, symbol, f"{symbol} Inc.", cls)
        for day, close in rows:
            s.add(
                Price(
                    id=ids.new_id("Price"), instrumentId=inst.id, date=day, close=D(close),
                    source=source,
                )
            )  # fmt: skip
        return inst.id


def quote(server, inst_id: str, price: str, at: dt.datetime, source="cboe", delay=15) -> None:
    with server.db.tx(unscoped="test") as s:
        s.add(
            Quote(
                instrumentId=inst_id, price=D(price), quotedAt=at, source=source,
                delayMinutes=delay, fetchedAt=at,
            )
        )  # fmt: skip


# ---------- adding and removing ----------


def test_an_entry_is_added_by_its_symbol_and_listed_in_the_order_added(admin_client):
    first = saved(add(admin_client, " aapl "))
    assert first["symbol"] == "AAPL" and first["instrumentClass"] == "equity"
    saved(add(admin_client, "VTSAX"))
    saved(add(admin_client, "BTC", coin=True))
    got = items(admin_client)
    assert [(x["symbol"], x["instrumentClass"]) for x in got] == [
        ("AAPL", "equity"),
        ("VTSAX", "mutual-fund"),  # a fund by its symbol's shape (S2.1)
        ("BTC", "crypto"),
    ]
    # Nothing priced yet: no price, no change, no line, and no symbol called unknown.
    assert got[0] | {"id": None, "version": None, "instrumentId": None} == {
        "id": None,
        "version": None,
        "instrumentId": None,
        "symbol": "AAPL",
        "name": None,
        "instrumentClass": "equity",
        "priceKind": None,
        "price": None,
        "quotedAt": None,
        "delayMinutes": None,
        "closeDate": None,
        "source": None,
        "stale": False,
        "dayChange": None,
        "yearChange": None,
        "spark": [],
        "unknownSymbol": False,
    }


def test_a_symbol_already_known_is_that_instrument_and_a_coin_is_told_from_a_share(
    admin_client, server
):
    held = closes(server, "GLD", "etf", [])
    assert saved(add(admin_client, "gld"))["instrumentId"] == held
    share = saved(add(admin_client, "ETH"))
    coin = saved(add(admin_client, "ETH", coin=True))
    assert share["instrumentClass"] == "equity" and coin["instrumentClass"] == "crypto"
    assert share["instrumentId"] != coin["instrumentId"]


@pytest.mark.parametrize(
    ("symbol", "code", "words"),
    [
        ("", "symbol-missing", "Type a symbol, such as AAPL."),
        ("   ", "symbol-missing", "Type a symbol, such as AAPL."),
        ("AAPL!", "symbol-invalid", "A symbol is letters, such as AAPL or BRK.B."),
        ("TOOLONG", "symbol-invalid", "A symbol is letters, such as AAPL or BRK.B."),
        ("1A", "symbol-invalid", "A symbol is letters, such as AAPL or BRK.B."),
    ],
)
def test_a_symbol_that_isnt_one_is_refused_at_its_field(admin_client, symbol, code, words):
    r = add(admin_client, symbol)
    assert refused(r, code) == words
    assert items(admin_client) == []


def test_what_has_no_price_of_its_own_is_refused(admin_client, server):
    closes(server, "SPAXX", "money-market", [])
    r = add(admin_client, "SPAXX")
    assert refused(r, "symbol-unwatchable") == "SPAXX has no price of its own to watch."


def test_a_symbol_on_the_list_is_refused_again(admin_client):
    saved(add(admin_client, "AAPL"))
    r = add(admin_client, "aapl")
    assert refused(r, "symbol-watched", 409) == "AAPL is on your Watchlist."
    assert len(items(admin_client)) == 1


def test_removed_it_leaves_the_list_and_can_be_added_again(admin_client, server):
    entry = saved(add(admin_client, "AAPL"))
    assert remove(admin_client, "Watch", entry).status_code == 200
    assert items(admin_client) == []
    with server.db.read(unscoped="test") as s:
        row = s.get(WatchedInstrument, entry["id"])
        assert row.deleted and row.deletedById is not None  # a soft delete (schema.md §4)
    assert saved(add(admin_client, "AAPL"))["symbol"] == "AAPL"


def test_an_entry_is_never_changed(admin_client):
    entry = saved(add(admin_client, "AAPL"))
    r = change(admin_client, "Watch", entry, symbol="MSFT")
    assert r.status_code == 422, r.text
    assert "remove it and add another" in r.text
    assert [x["symbol"] for x in items(admin_client)] == ["AAPL"]


def test_a_watchlist_is_its_users_alone(admin_client, server):
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    entry = saved(add(admin_client, "AAPL"))
    assert items(jane) == []
    assert remove(jane, "Watch", entry).status_code == 404
    saved(add(jane, "AAPL"))  # her own, beside the admin's
    assert [x["symbol"] for x in items(jane)] == ["AAPL"]
    assert len(items(admin_client)) == 1


def test_adding_asks_the_refresh_and_the_quotes_for_it(admin_client, server, monkeypatch):
    asked = []
    monkeypatch.setattr(server.tasks, "run_now", lambda name, *a: asked.append(name) or True)
    saved(add(admin_client, "AAPL"))
    assert sorted(asked) == ["prices", "quotes"]


# ---------- the figures ----------


def year_of_closes(start: str, step: str) -> list[tuple[dt.date, str]]:
    """A close every weekday for 400 days up to yesterday, rising by `step` a day."""
    out, price = [], D(start)
    day = TODAY - dt.timedelta(days=400)
    while day < TODAY:
        if day.weekday() < 5:
            out.append((day, str(price)))
            price += D(step)
        day += dt.timedelta(days=1)
    return out


def test_with_closes_alone_the_last_close_shows_with_its_changes(admin_client, server, fixed):
    rows = year_of_closes("100.00", "0.10")
    closes(server, "AAPL", "equity", rows)
    saved(add(admin_client, "AAPL"))
    [x] = items(admin_client)
    last, before = D(rows[-1][1]), D(rows[-2][1])
    year = D([c for d, c in rows if d <= TODAY - dt.timedelta(days=365)][-1])
    assert x["priceKind"] == "close" and x["price"] == last
    assert x["closeDate"] == rows[-1][0].isoformat() and x["quotedAt"] is None
    assert x["source"] == "CBOE delayed quotes" and not x["stale"]
    assert x["dayChange"] == ((last - before) / before * 100).quantize(D("0.01"))
    assert x["yearChange"] == ((last - year) / year * 100).quantize(D("0.01"))
    month = [D(c) for d, c in rows if d > TODAY - dt.timedelta(days=30)]
    assert [D(str(v)) for v in x["spark"]] == month


def test_a_quote_after_the_last_close_shows_against_it(admin_client, server, fixed):
    rows = year_of_closes("100.00", "0.10")
    iid = closes(server, "AAPL", "equity", rows)
    quote(server, iid, "200.00", NOW - dt.timedelta(minutes=20))
    saved(add(admin_client, "AAPL"))
    [x] = items(admin_client)
    last = D(rows[-1][1])
    assert x["priceKind"] == "quote" and x["price"] == D(200)
    assert x["quotedAt"].startswith("2026-11-18T18:40") and x["delayMinutes"] == 15
    assert x["closeDate"] is None and not x["stale"]
    assert x["dayChange"] == ((D(200) - last) / last * 100).quantize(D("0.01"))
    assert D(str(x["spark"][-1])) == D(200)  # the line ends at the quote


def test_a_quote_on_the_day_of_the_last_close_gives_way_to_it(admin_client, server, fixed):
    """Once the day's close is stored, it replaces the day's quote (S4.4)."""
    rows = [*year_of_closes("100.00", "0.10"), (TODAY, "500.00")]
    iid = closes(server, "AAPL", "equity", rows)
    quote(server, iid, "499.00", NOW - dt.timedelta(hours=1))
    saved(add(admin_client, "AAPL"))
    [x] = items(admin_client)
    assert x["priceKind"] == "close" and x["price"] == D(500)


def test_a_quote_older_than_its_interval_and_delay_is_stale(admin_client, server, fixed):
    iid = closes(server, "AAPL", "equity", year_of_closes("100.00", "0.10"))
    saved(add(admin_client, "AAPL"))
    # Two hours by default, and CBOE's 15 minutes: stale past 2h 15m of market time.
    quote(server, iid, "200.00", NOW - dt.timedelta(hours=2, minutes=15))
    assert not items(admin_client)[0]["stale"]
    with server.db.tx(unscoped="test") as s:
        s.scalars(select(Quote)).one().quotedAt = NOW - dt.timedelta(hours=2, minutes=16)
    assert items(admin_client)[0]["stale"]


def test_a_quote_taken_on_a_day_the_market_never_opened_is_not_stale(admin_client, server):
    """Thanksgiving: the quote taken that morning carries the day before's last trade (S4.7)."""
    eastern = ZoneInfo("America/New_York")
    traded = dt.datetime(2026, 11, 25, 15, 59, tzinfo=eastern)
    iid = closes(server, "AAPL", "equity", [(dt.date(2026, 11, 24), "100.00")])
    with server.db.tx(unscoped="test") as s:
        s.add(
            Quote(
                instrumentId=iid, price=D("101.00"), quotedAt=traded, source="cboe",
                delayMinutes=15, fetchedAt=dt.datetime(2026, 11, 26, 10, tzinfo=eastern),
            )
        )  # fmt: skip
    clock.fix(dt.datetime(2026, 11, 26, 15, 30, tzinfo=eastern).astimezone(dt.UTC))
    try:
        saved(add(admin_client, "AAPL"))
        [x] = items(admin_client)
    finally:
        clock.fix(None)
    assert x["priceKind"] == "quote" and x["price"] == D(101) and not x["stale"]


def test_a_halted_shares_quote_goes_stale_on_a_day_spy_traded(admin_client, server):
    """S4.4.1: SPY said the market was open, so the share's day counts in full; without SPY's
    word, the share alone would show the market shut."""
    eastern = ZoneInfo("America/New_York")
    iid = closes(server, "HALT", "equity", [(dt.date(2026, 11, 16), "100.00")])
    with server.db.tx(unscoped="test") as s:
        s.add(
            Quote(
                instrumentId=iid, price=D("101.00"),
                quotedAt=dt.datetime(2026, 11, 17, 15, 59, tzinfo=eastern), source="cboe",
                delayMinutes=15, fetchedAt=dt.datetime(2026, 11, 18, 10, 30, tzinfo=eastern),
            )
        )  # fmt: skip
    clock.fix(dt.datetime(2026, 11, 18, 12, 46, tzinfo=eastern).astimezone(dt.UTC))
    try:
        saved(add(admin_client, "HALT"))
        assert not items(admin_client)[0]["stale"]
        server.market_days[dt.date(2026, 11, 18)] = False
        assert items(admin_client)[0]["stale"]
    finally:
        clock.fix(None)
        server.market_days.clear()


def test_a_close_is_stale_by_its_own_rule(admin_client, server, fixed):
    """S4.7: a stock's close past two trading days."""
    closes(server, "AAPL", "equity", [(TODAY - dt.timedelta(days=7), "10.00")])
    saved(add(admin_client, "AAPL"))
    [x] = items(admin_client)
    assert x["stale"] and x["dayChange"] is None and x["yearChange"] is None


def test_a_symbol_no_source_knows_says_so(admin_client, server):
    iid = closes(server, "VTIX", "equity", [])
    with server.db.tx(unscoped="test") as s:
        s.get(Instrument, iid).priceMissedAt = clock.now()
    saved(add(admin_client, "VTIX"))
    assert items(admin_client)[0]["unknownSymbol"]


def test_the_view_says_how_often_quotes_are_taken_and_whether_any_source_quotes(
    admin_client, server
):
    v = admin_client.get("/ui/api/watchlist").json()
    assert v["quoteMinutes"] == 120 and v["quoting"] is False
    with server.db.tx(unscoped="test") as s:
        s.add(PriceSource(id=ids.new_id("Src"), name="tiingo", enabled=True))
    assert admin_client.get("/ui/api/watchlist").json()["quoting"] is False  # needs a key
    with server.db.tx(unscoped="test") as s:
        s.add(PriceSource(id=ids.new_id("Src"), name="coinbase", enabled=True))
    assert admin_client.get("/ui/api/watchlist").json()["quoting"] is True


# ---------- the daily refresh's part ----------


def test_the_daily_refresh_prices_a_watchlist_a_year_back(admin_client, server, fixed):
    """S4.4: watched includes a Watchlist's instruments, held or not, with a year of closes."""
    entry = saved(add(admin_client, "AAPL"))
    with server.db.read(unscoped="test") as s:
        wanted = {i.symbol: first for i, first in pricing.priced(s)}
    assert wanted["AAPL"] == TODAY - dt.timedelta(days=366)
    remove(admin_client, "Watch", entry)
    with server.db.read(unscoped="test") as s:
        assert "AAPL" not in {i.symbol for i, _ in pricing.priced(s)}


def test_settings_names_only_the_viewers_own_watchlist_among_symbols_priced(admin_client, server):
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    mine = saved(add(admin_client, "AAPL"))["instrumentId"]
    hers = saved(add(jane, "MSFT"))["instrumentId"]
    with server.db.read(unscoped="test") as s:
        admin_id = s.scalars(select(WatchedInstrument.userId)).first()
        seen = pricing.priced_seen(s, admin_id)
    assert mine in seen and hers not in seen


# ---------- the quote interval ----------


@pytest.mark.parametrize(
    ("minutes", "words"),
    [
        (0, "15m or more."),
        (10, "15m or more."),
        (50, "In steps of 15m."),
        (1455, "1d or less."),
        (True, "Must be a duration in whole minutes."),
    ],
)
def test_the_quote_interval_is_refused_out_of_range_or_between_steps(admin_client, minutes, words):
    r = create(admin_client, "Setng", key="watchlistQuoteMinutes", value=minutes)
    assert r.status_code == 422, r.text
    assert words in json.dumps(r.json())


@pytest.mark.parametrize("minutes", [15, 45, 120, 1440])
def test_the_quote_interval_is_taken_in_its_steps(admin_client, minutes):
    r = create(admin_client, "Setng", key="watchlistQuoteMinutes", value=minutes)
    assert r.status_code == 200, r.text
    assert admin_client.get("/ui/api/watchlist").json()["quoteMinutes"] == minutes
