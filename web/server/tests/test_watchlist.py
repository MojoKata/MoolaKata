"""The Watchlist (requirements S12.2.12, S4.4): a user's own list of instruments, added by
symbol and removed, each priced by its quote through the day or its last close, with its day's
and year's change and its last 30 days; nobody else's to read or change."""

import datetime as dt
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from conftest import make_user, sign_in
from edits import change, create, remove, saved
from sqlalchemy import select

from moolakata import clock, ids
from moolakata import words as msg
from moolakata.errors import Problem
from moolakata.ids import SYSTEM
from moolakata.prices import refresh as pricing
from moolakata.store.entities.accounts import Instrument
from moolakata.store.entities.prices import Price, PriceSource, Quote, WatchedInstrument
from moolakata.store.repos import ledger as repo
from moolakata.store.sortings import ordered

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
        ("", "symbol-missing", msg.text("symbol-missing")),
        ("   ", "symbol-missing", msg.text("symbol-missing")),
        ("AAPL!", "symbol-letters-invalid", msg.text("symbol-letters-invalid")),
        ("TOOLONG", "symbol-letters-invalid", msg.text("symbol-letters-invalid")),
        ("1A", "symbol-letters-invalid", msg.text("symbol-letters-invalid")),
    ],
)
def test_a_symbol_that_isnt_one_is_refused_at_its_field(admin_client, symbol, code, words):
    r = add(admin_client, symbol)
    assert refused(r, code) == words
    assert items(admin_client) == []


def test_what_has_no_price_of_its_own_is_refused(admin_client, server):
    closes(server, "SPAXX", "money-market", [])
    r = add(admin_client, "SPAXX")
    assert refused(r, "symbol-unwatchable") == msg.text("symbol-unwatchable", {"symbol": "SPAXX"})


def test_a_symbol_on_the_list_is_refused_again(admin_client):
    saved(add(admin_client, "AAPL"))
    r = add(admin_client, "aapl")
    assert refused(r, "symbol-watched-already", 409) == msg.text(
        "symbol-watched-already", {"symbol": "AAPL"}
    )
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
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (None, "watch-fixed", msg.text("watch-fixed"))
    ]
    assert [x["symbol"] for x in items(admin_client)] == ["AAPL"]


def not_found(r) -> None:
    """The save answered that the entry isn't there to change (S13.8.11)."""
    assert r.status_code == 404, r.text
    assert [(e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("resource-not-found", msg.text("resource-not-found"))
    ]


def test_a_watchlist_is_its_users_alone(admin_client, server):
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    entry = saved(add(admin_client, "AAPL"))
    assert items(jane) == []
    not_found(remove(jane, "Watch", entry))
    not_found(remove(admin_client, "Watch", {**entry, "id": ids.new_id("Watch")}))  # never made
    saved(add(jane, "AAPL"))  # her own, beside the admin's
    assert [x["symbol"] for x in items(jane)] == ["AAPL"]
    assert len(items(admin_client)) == 1


def test_only_its_adders_live_entry_is_theirs_to_remove_even_read_as_the_server(
    admin_client, server
):
    """S12.2.12: another user's entry, or one already removed, isn't there to remove, also in a
    session that isn't scoped to the one removing (schema.md §7.6)."""
    from moolakata.store.entities.users import User
    from moolakata.ui import save, watchlist
    from moolakata.ui.deps import Caller

    jane = make_user(server, "jane")
    his = saved(add(admin_client, "AAPL"))
    mine = saved(add(sign_in(server, "jane"), "MSFT"))
    gone = saved(add(sign_in(server, "jane"), "IBM"))
    assert remove(sign_in(server, "jane"), "Watch", gone).status_code == 200
    with server.db.tx(unscoped="test") as s:
        ctx = save.Ctx(s, Caller(s.get(User, jane.id), s, False), None, frozenset())
        assert watchlist._editable(ctx, mine["id"]).id == mine["id"]
        for other in (his, gone):
            with pytest.raises(Problem) as refused:
                watchlist._editable(ctx, other["id"])
            assert (refused.value.status, refused.value.code, refused.value.detail) == (
                404, "resource-not-found", msg.text("resource-not-found"))  # fmt: skip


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
    # Nothing of the quote shows: neither its time and delay nor a point on the line.
    assert (x["quotedAt"], x["delayMinutes"], x["closeDate"]) == (None, None, TODAY.isoformat())
    assert D(str(x["spark"][-1])) == D(500)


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
        s.add(PriceSource(createdById=SYSTEM, id=ids.new_id("Src"), name="tiingo", enabled=True))
    assert admin_client.get("/ui/api/watchlist").json()["quoting"] is False  # needs a key
    with server.db.tx(unscoped="test") as s:
        s.add(PriceSource(createdById=SYSTEM, id=ids.new_id("Src"), name="coinbase", enabled=True))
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
        # The first entry made is the admin's (docs/schema.md §9).
        first = ordered(select(WatchedInstrument.userId), "default", model=WatchedInstrument)
        admin_id = s.scalars(first).first()
        seen = pricing.priced_seen(s, admin_id)
    assert mine in seen and hers not in seen


# ---------- the quote interval ----------


@pytest.mark.parametrize(
    ("minutes", "code", "values"),
    [
        (0, "setting-duration-too-small", {"least": 900}),
        (10, "setting-duration-too-small", {"least": 900}),
        (50, "setting-duration-not-in-steps", {"each": 900}),
        (1455, "setting-duration-too-large", {"most": 86400}),
        (True, "setting-duration-invalid", {}),
    ],
)
def test_the_quote_interval_is_refused_out_of_range_or_between_steps(
    admin_client, minutes, code, values
):
    r = create(admin_client, "Setng", key="watchlistQuoteMinutes", value=minutes)
    assert r.status_code == 422, r.text
    [e] = r.json()["errors"]
    assert (e["code"], e["values"]) == (code, values)


@pytest.mark.parametrize("minutes", [15, 45, 120, 1440])
def test_the_quote_interval_is_taken_in_its_steps(admin_client, minutes):
    r = create(admin_client, "Setng", key="watchlistQuoteMinutes", value=minutes)
    assert r.status_code == 200, r.text
    assert admin_client.get("/ui/api/watchlist").json()["quoteMinutes"] == minutes


def test_a_change_is_a_percentage_of_its_base_and_none_from_a_base_of_nothing():
    """S12.2.12: the day's and year's change are the price's move as a percentage of the close
    it is measured from, to the cent; a close of 1 is a base like any other, and none (or 0)
    gives no change rather than a division by it."""
    from moolakata.ui.watchlist import _change

    assert _change(D("1.10"), D("1")) == D("10.00")
    assert _change(D("0.75"), D("0.50")) == D("50.00")
    assert (_change(D("5"), D("0")), _change(D("5"), None)) == (None, None)


def test_a_quote_without_a_close_shows_its_source_by_name_and_no_change(
    admin_client, server, fixed
):
    """S12.2.12: a quote is shown with its source's name, and the instrument with its own; with
    no close before it there is nothing to change from. A source no longer known shows by the
    name it was kept under."""
    aapl = closes(server, "AAPL", "equity", [])
    msft = closes(server, "MSFT", "equity", [])
    quote(server, aapl, "200.00", NOW - dt.timedelta(minutes=20))
    quote(server, msft, "300.00", NOW - dt.timedelta(minutes=20), source="gone")
    saved(add(admin_client, "AAPL"))
    saved(add(admin_client, "MSFT"))
    # Both are added at the clock's one instant, so their order is their ids': sorted here.
    got = sorted(
        (x["symbol"], x["name"], x["priceKind"], x["source"], x["dayChange"], x["yearChange"])
        for x in items(admin_client)
    )
    assert got == [
        ("AAPL", "AAPL Inc.", "quote", "CBOE delayed quotes", None, None),
        ("MSFT", "MSFT Inc.", "quote", "gone", None, None),
    ]


def test_two_closes_give_a_days_change(admin_client, server, fixed):
    """S12.2.12: the day's change is against the close before the last, the first one there is."""
    yesterday = TODAY - dt.timedelta(days=1)
    closes(server, "AAPL", "equity", [(yesterday, "100.00"), (TODAY, "110.00")])
    saved(add(admin_client, "AAPL"))
    [x] = items(admin_client)
    assert (x["price"], x["dayChange"]) == (D("110.00"), D("10.00"))


def test_a_coins_quote_is_dated_and_aged_by_utc_and_its_close_by_calendar_days(
    admin_client, server
):
    """S4.3, S4.7: a coin trades every day. Its quote belongs to the UTC day its daily candle
    closes on, so one taken after midnight UTC shows over the close of the day before, even
    while it is still that day in New York; it is stale by the clock, weekends too. Its close is
    stale after two calendar days, not trading days."""
    saturday = dt.datetime(2026, 11, 21, 17, 0, tzinfo=dt.UTC)  # noon in New York
    btc = closes(server, "BTC", "crypto", [(dt.date(2026, 11, 20), "90000")], source="coinbase")
    quote(server, btc, "91000", dt.datetime(2026, 11, 21, 0, 30, tzinfo=dt.UTC),
          source="coinbase", delay=0)  # fmt: skip
    closes(server, "ETH", "crypto", [(dt.date(2026, 11, 18), "3000")], source="coinbase")
    clock.fix(saturday)
    try:
        saved(add(admin_client, "BTC", coin=True))
        saved(add(admin_client, "ETH", coin=True))
        got = sorted((x["symbol"], x["priceKind"], x["stale"]) for x in items(admin_client))
    finally:
        clock.fix(None)
    assert got == [("BTC", "quote", True), ("ETH", "close", True)]


def _read_both_ways(s, read):
    """`read()` in both of the orders SQLite may give unordered rows in (it promises none):
    `reverse_unordered_selects` turns the order round."""
    out = []
    try:
        for reverse in ("OFF", "ON"):
            s.connection().exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")
            out.append(read())
    finally:
        s.connection().exec_driver_sql("PRAGMA reverse_unordered_selects = OFF")
    return out


def test_a_closes_source_is_its_live_close_of_that_day_whatever_the_row_order(server, fixed):
    """S12.2.12: a close shows the source that gave that day's close: not an earlier day's
    source, not a close deleted that day, not another instrument's."""
    from moolakata.ui import watchlist

    yesterday = TODAY - dt.timedelta(days=1)
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        aapl = repo.instrument(s, "AAPL", "Apple", "equity")
        msft = repo.instrument(s, "MSFT", "Microsoft", "equity")
        for inst, day, source, deleted in (
            (aapl, yesterday, "tiingo", False),
            (aapl, TODAY, "massive", True),
            (aapl, TODAY, "cboe", False),
            (msft, TODAY, "coinbase", False),
        ):
            p = Price(id=ids.new_id("Price"), instrumentId=inst.id, date=day, close=D("100"),
                      source=source)  # fmt: skip
            s.add(p)
            s.flush()
            if deleted:
                p.mark_deleted(SYSTEM)
                s.flush()
        s.add(WatchedInstrument(id=ids.new_id("Watch"), userId=jane.id, instrumentId=aapl.id))
        s.flush()
        reads = _read_both_ways(s, lambda: [x.source for x in watchlist.rows(s, jane.id, {})])
        s.rollback()
    assert reads == [["CBOE delayed quotes"], ["CBOE delayed quotes"]]


def test_a_watchlist_is_its_users_live_entries_in_the_order_added_even_read_as_the_server(server):
    """S12.2.12: a Watchlist lists its user's entries in the order they were added, the earlier
    id first among those added at once, also in a session that isn't scoped to them
    (schema.md §7.6): not another user's, not one removed."""
    from moolakata.ui import watchlist

    jane, john = make_user(server, "jane"), make_user(server, "john")
    t0 = dt.datetime(2026, 11, 1, 12, 0, tzinfo=dt.UTC)
    lo, hi, tie_lo, tie_hi = sorted(ids.new_id("Watch") for _ in range(4))
    with server.db.tx(unscoped="test") as s:
        inst = {x: repo.instrument(s, x, x, "equity").id for x in ("AAA", "BBB", "CCC", "DDD")}
        inst |= {x: repo.instrument(s, x, x, "equity").id for x in ("GONE", "HIS")}
        for wid, who, sym, at in (
            (hi, jane, "AAA", t0),  # added first, with the later id
            (lo, jane, "BBB", t0 + dt.timedelta(hours=1)),
            # Added at once: the one stored first, on the earlier instrument, has the later id.
            (tie_hi, jane, "CCC", t0 + dt.timedelta(hours=2)),
            (tie_lo, jane, "DDD", t0 + dt.timedelta(hours=2)),
            (ids.new_id("Watch"), jane, "GONE", t0),
            (ids.new_id("Watch"), john, "HIS", t0),
        ):
            s.add(WatchedInstrument(id=wid, userId=who.id, instrumentId=inst[sym], createdAt=at))
        s.flush()
        gone = s.scalars(
            select(WatchedInstrument).where(WatchedInstrument.instrumentId == inst["GONE"])
        ).one()
        gone.mark_deleted(jane.id)
        s.flush()
        reads = _read_both_ways(s, lambda: [x.symbol for x in watchlist.rows(s, jane.id, {})])
        s.rollback()
    assert reads == [["AAA", "BBB", "DDD", "CCC"]] * 2


def test_a_symbol_is_taken_only_by_its_adders_own_live_entry_even_read_as_the_server(
    admin_client, server
):
    """S12.2.12: a symbol on another user's Watchlist, or one removed from one's own, is free to
    add, also in a session that isn't scoped to the one adding (schema.md §7.6)."""
    from types import SimpleNamespace

    from moolakata.store.entities.users import User
    from moolakata.ui import save, watchlist
    from moolakata.ui.deps import Caller

    jane = make_user(server, "jane")
    saved(add(admin_client, "AAPL"))
    mine = saved(add(sign_in(server, "jane"), "AAPL"))
    assert remove(sign_in(server, "jane"), "Watch", mine).status_code == 200
    # The request stands in only for the server the save hands its after-work to.
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(server=server)))
    with server.db.tx(unscoped="test") as s:
        ctx = save.Ctx(s, Caller(s.get(User, jane.id), s, False), request, frozenset())
        new = ids.new_id("Watch")
        watchlist._create(ctx, new, watchlist.WatchRecord(symbol="aapl"))
        s.flush()
        assert s.get(WatchedInstrument, new).userId == jane.id
        s.rollback()
