import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import change, edit, make, new_id, remove, saved
from sqlalchemy import text
from test_accounts import add, new_account

from moolakata import clock, figures
from moolakata.ids import SYSTEM
from moolakata.ledger import performance as perf

d = dt.date


def test_twr_ignores_contributions_and_irr_weighs_them():
    values = [(d(2026, 1, 1), D(100)), (d(2026, 7, 1), D(220)), (d(2026, 12, 31), D(242))]
    flow = {d(2026, 7, 1): D(100)}  # $100 more went in mid-year
    r = perf.twr(values, flow)
    assert r.quantize(D("0.0001")) == D("0.2100")  # 10% then 10%
    rate = perf.irr(d(2026, 1, 1), D(100), flow, d(2026, 12, 31), D(242))
    # $100 for the year and $100 for half of it grow into $242: about 28.7% a year.
    assert D("0.28") < rate < D("0.29")
    assert perf.irr(d(2026, 1, 1), D(0), {}, d(2026, 12, 31), D(0)) is None


def test_a_period_the_history_doesnt_reach_back_over_is_a_dash():
    """S5.2.2: weekly points over five years to Oct 13, 2026. An account opened Jul 1, 2026
    has a 1M and a 3M return, and a dash for the year to date, 1Y, 3Y and 5Y, never its 3½
    months under their names; one opened Jan 1, 2025 has every period but 3Y and 5Y."""
    from moolakata import figures

    today = d(2026, 10, 13)
    days = [today - dt.timedelta(days=7 * k) for k in range(261)][::-1]

    def returns(opened):
        values = [(x, D(0) if x < opened else D(1000) + (x - opened).days) for x in days]
        return {k for k, v in figures.period_returns(values, {}, today).items() if v is not None}

    assert returns(d(2026, 7, 1)) == {"1M", "3M"}
    assert returns(d(2025, 1, 1)) == {"1M", "3M", "YTD", "1Y"}
    assert returns(days[0]) == {"1M", "3M", "YTD", "1Y", "3Y", "5Y"}


@pytest.mark.parametrize(
    ("today", "ytd"),
    [
        (d(2026, 12, 31), D(100) / D(99) - 1),  # the year's last day, from the one before's
        (d(2027, 1, 1), D("0.01")),  # its first: its own move, never a dash
        (d(2027, 1, 2), D("0.0201")),  # both its days
    ],
)
def test_the_year_to_date_runs_from_the_value_the_year_began_with(today, ytd):
    """S5.2.2: the year to date runs from last year's last day, as a month's return runs
    from the same day a month back, so January 1 has a return of its own. Worth $99 on
    Dec 30, 2026, then 1% more each day."""
    daily = [(d(2026, 12, 30), D(99)), (d(2026, 12, 31), D(100)), (d(2027, 1, 1), D(101)),
             (d(2027, 1, 2), D("102.01"))]  # fmt: skip
    got = figures.period_returns([(x, v) for x, v in daily if x <= today], {}, today)["YTD"]
    exact = D("1E-20")
    assert got.quantize(exact) == ytd.quantize(exact)
    assert figures.first_day("YTD", today, None) == d(today.year - 1, 12, 31)


def test_benchmark_gets_the_same_money():
    values = [(d(2026, 1, 1), D(100)), (d(2026, 1, 2), D(205)), (d(2026, 1, 3), D(210))]
    flow = {d(2026, 1, 2): D(100)}
    index = [(d(2026, 1, 1), D(10)), (d(2026, 1, 2), D(11)), (d(2026, 1, 3), D(11))]
    out = perf.benchmark(values, flow, index)
    assert out == [
        (d(2026, 1, 1), D(100)),
        (d(2026, 1, 2), D("220.00")),
        (d(2026, 1, 3), D("220.00")),
    ]
    mixed = perf.mix([(D("0.5"), index), (D("0.5"), [(x, D(1)) for x, _ in index])])
    assert mixed[1][1] == D("1.05")


def test_the_60_40_benchmark_is_vt_and_bnd_rebalanced_daily(server):
    """S5.2.1: the 60/40 mix is 60% VT and 40% BND, rebalanced each day: VT up 10% and back,
    BND flat, ends a little above 1, where holding the two unrebalanced would end at 1."""
    from sqlalchemy import select
    from test_account_world import _closes_installed

    from moolakata import figures, ids
    from moolakata.store.entities.accounts import Instrument
    from moolakata.store.entities.prices import Price

    days = [d(2026, 3, 2), d(2026, 3, 3), d(2026, 3, 4)]
    with server.db.tx(unscoped="test") as s:
        figures.ensure_benchmarks(s)
        s.flush()
        sym = {i.symbol: i.id for i in s.scalars(select(Instrument))}
        for symbol, closes in (("VT", ("100", "110", "100")), ("BND", ("50", "50", "50"))):
            for day, close in zip(days, closes, strict=True):
                s.add(Price(id=ids.new_id("Price"), instrumentId=sym[symbol], date=day,
                            close=D(close), source="test"))  # fmt: skip
    with _closes_installed(), server.db.read(unscoped="test") as s:
        got = dict(figures.benchmark_index(s, "60-40", days[0], days[-1]))
    assert got[days[1]] == D("1.06")
    assert got[days[2]] == D("1.06") * (D("0.6") * D(100) / D(110) + D("0.4"))
    assert got[days[2]] > 1


def test_flows_count_money_in_and_out_not_income():
    class T:
        def __init__(self, kind, amount, inst=None):
            self.kind, self.amount, self.instrumentId = kind, D(amount), inst
            self.date, self.quantity = d(2026, 1, 1), None

    out = perf.flows(
        [
            T("deposit", 100),
            T("dividend", 5, "I"),
            T("buy", -50, "I"),
            T("withdrawal", -20),
            T("interest", 1),
        ]
    )
    assert out == {d(2026, 1, 1): D(80)}


def test_dashboard_counts_owned_and_ticked_accounts(server):
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    a = new_account(jane, openingBalance="1000.00", openingDate="2026-01-01")
    add(jane, a["id"], "-40.00", "2026-09-01")
    card = new_account(
        jane,
        name="Card",
        type="credit-card",
        mask="5555",
        openingBalance="0.00",
        openingDate="2026-01-01",
    )
    add(jane, card["id"], "-60.00", "2026-09-02")
    dash = jane.get("/ui/api/dashboard").json()
    assert dash["netWorth"] == "900.00" and dash["cash"] == "960.00"
    assert [g["group"] for g in dash["groups"]] == ["banking", "liabilities"]
    assert any(x["kind"] == "uncategorized" for x in dash["attention"])
    series = jane.get("/ui/api/dashboard/series", params={"range": "1M"}).json()
    assert series["groups"] == ["banking", "liabilities"]
    assert series["points"][-1]["total"] == "900.00"
    assert john.get("/ui/api/dashboard").json()["netWorth"] == "0.00"


def test_a_portfolio_changed_is_checked_and_kept(server):
    """S5.1: a changed name, benchmark or set of accounts is refused at its field when it
    isn't one; a good change keeps each."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a, b = new_account(c, type="brokerage"), new_account(c, type="brokerage", name="Second")
    p = make(c, "Portf", name="Mine", accountIds=[a["id"]]).json()
    for fields, field, code in (
        ({"name": " "}, "name", "name-required"),
        ({"benchmark": "DOW"}, "benchmark", "benchmark-invalid"),
        ({"accountIds": [a["id"], new_id("Acct")]}, "accountIds", "account-unshared"),
    ):
        r = change(c, "Portf", p, **fields)
        assert r.status_code == 422, fields
        assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [(field, code)]
    out = saved(change(c, "Portf", p, name=" Ours ", benchmark="SPY", notes="Both",
                       accountIds=[a["id"], b["id"]]))  # fmt: skip
    assert (out["name"], out["benchmark"], out["notes"]) == ("Ours", "SPY", "Both")
    assert sorted(out["accountIds"]) == sorted([a["id"], b["id"]])


def test_portfolio_series_returns_and_holdings(server):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(
        c, name="Brokerage", type="brokerage", openingBalance="0.00", openingDate="2026-06-30"
    )
    add(c, a["id"], "1000.00", "2026-07-01", kind="deposit")
    add(c, a["id"], "-1000.00", "2026-07-01", kind="buy", symbol="VTI", quantity="10", price="100")
    p = make(c, "Portf", name="Mine", accountIds=[a["id"]]).json()
    s = c.get(f"/ui/api/portfolios/{p['id']}/series", params={"range": "1Y"}).json()
    assert s["end"] == "1000.00" and s["contributed"] == "1000.00" and s["growth"] == "0.00"
    assert s["benchmark"] == "VT"
    rows = c.get(f"/ui/api/portfolios/{p['id']}/returns").json()["items"]
    assert rows[-1]["name"] == "Mine" and set(rows[-1]["periods"]) == {
        "1M",
        "3M",
        "YTD",
        "1Y",
        "3Y",
        "5Y",
    }
    h = c.get(f"/ui/api/portfolios/{p['id']}/holdings").json()
    assert h["holdings"][0]["symbol"] == "VTI" and h["holdings"][0]["weight"] == "100.0"
    assert c.get("/ui/api/portfolios/all/series").status_code == 200


def test_key_storage_and_backups_for_admins(admin_client, server):
    ks = admin_client.get("/ui/api/settings/keys").json()
    assert ks["fingerprint"].startswith("mk-") and ks["reminderMonths"] == 12
    assert ks["previous"] == [] and ks["scheduled"] is None and ks["lastReencryption"] is None
    with server.db.read(unscoped="test") as s:  # the data, wherever it sits: the file or its log
        pages = s.execute(text("PRAGMA page_count")).scalar_one()
    assert ks["databaseBytes"] == pages * 4096 >= server.config.db_path.stat().st_size
    t = admin_client.post("/ui/api/settings/keys/test").json()
    assert t["ok"] and [x["name"] for x in t["checks"]][:2] == ["Keyring", "Database"]
    b = admin_client.get("/ui/api/settings/backups").json()
    assert b["copies"] == 14 and b["backups"] == []
    from moolakata.store import maintenance

    maintenance.backup(server.config, server.store)
    b = admin_client.get("/ui/api/settings/backups").json()
    assert len(b["backups"]) == 1 and b["backups"][0]["masterKey"] == ks["fingerprint"]


def test_a_portfolio_keeps_a_closed_account_up_to_the_day_it_closed(server):
    # The past keeps it (R3.10); from its closing on it counts nothing, and its leaving
    # is no loss.
    make_user(server, "jane")
    c = sign_in(server, "jane")
    ids = []
    for name, mask in (("Kept", "1111"), ("Closed", "2222")):
        a = new_account(c, name=name, mask=mask, openingBalance="0.00", openingDate="2026-06-30")
        add(c, a["id"], "1000.00", "2026-07-01", kind="deposit")
        ids.append(a)
    p = make(c, "Portf", name="Both", accountIds=[x["id"] for x in ids]).json()
    r = edit(c, "Acct", f"/ui/api/accounts/{ids[1]['id']}", closedOn="2026-08-15")
    assert r.status_code == 200, r.text
    s = c.get(f"/ui/api/portfolios/{p['id']}/series", params={"range": "1Y"}).json()
    by_day = {x["date"]: x["value"] for x in s["points"]}
    assert by_day["2026-08-01"] == "2000.00"
    assert s["end"] == "1000.00" and s["growth"] == "0.00"


def test_a_portfolios_returns_count_a_closed_accounts_gain(server):
    # An account's gain before it closed stays in the portfolio's returns (R3.10). Both opened
    # the year before, so the year to date is theirs whole (S5.2.2): 2026's, on a day of it.
    clock.fix(dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC))
    try:
        make_user(server, "jane")
        c = sign_in(server, "jane")
        a = new_account(c, name="Closed", mask="3333", openingBalance="0.00",
                        openingDate="2025-11-30")  # fmt: skip
        add(c, a["id"], "1000.00", "2025-12-01", kind="deposit")
        add(c, a["id"], "100.00", "2026-08-01", kind="interest")
        keep = new_account(c, name="Kept", mask="4444", openingBalance="0.00",
                           openingDate="2025-11-30")  # fmt: skip
        add(c, keep["id"], "1000.00", "2025-12-01", kind="deposit")
        p = make(c, "Portf", name="Both", accountIds=[a["id"], keep["id"]]).json()
        path = f"/ui/api/portfolios/{p['id']}/returns"
        before = c.get(path).json()["items"][-1]["periods"]
        r = edit(c, "Acct", f"/ui/api/accounts/{a['id']}", closedOn="2026-08-15")
        assert r.status_code == 200, r.text
        after = c.get(path).json()["items"][-1]["periods"]
    finally:
        clock.fix(None)
    assert before["YTD"] == "5.00" and after["YTD"] == before["YTD"], (before, after)


def test_a_deleted_account_leaves_a_portfolios_past(server):
    """Deleting is a correction (R3.10): the account was never there, past included."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    ids = []
    for name, mask in (("Kept", "1111"), ("Mistake", "2222")):
        a = new_account(c, name=name, mask=mask, openingBalance="0.00", openingDate="2026-06-30")
        add(c, a["id"], "1000.00", "2026-07-01", kind="deposit")
        ids.append(a)
    p = make(c, "Portf", name="Both", accountIds=[x["id"] for x in ids]).json()
    assert remove(c, "Acct", c.get(f"/ui/api/accounts/{ids[1]['id']}").json()).status_code == 200
    s = c.get(f"/ui/api/portfolios/{p['id']}/series", params={"range": "1Y"}).json()
    by_day = {x["date"]: x["value"] for x in s["points"]}
    assert by_day["2026-08-01"] == "1000.00"


# ---------- one breakdown of an account ----------


def _checking_and_mortgage(server):
    from edits import saved, terms

    make_user(server, "jane")
    c = sign_in(server, "jane")
    bank = new_account(c, name="Checking", openingBalance="0.00", openingDate="2026-06-30")
    add(c, bank["id"], "5000.00", "2026-07-01", kind="deposit")
    loan = new_account(c, name="Mortgage", type="mortgage")
    saved(
        terms(c, loan["id"], principal="300000", startDate="2026-01-01", termMonths=360, rate="6")
    )
    add(c, loan["id"], "2000.00", "2026-07-01", kind="deposit")
    p = make(c, "Portf", name="Both", accountIds=[bank["id"], loan["id"]]).json()
    return c, p, loan


def test_holdings_count_a_loan_at_what_is_owed(server):
    """A loan's payments aren't cash; it counts minus what is owed, on a row of its
    own, and the Holdings total is the portfolio's value."""
    c, p, loan = _checking_and_mortgage(server)
    owed = c.get(f"/ui/api/accounts/{loan['id']}/loan").json()["balance"]
    value = c.get(f"/ui/api/portfolios/{p['id']}").json()["value"]
    h = c.get(f"/ui/api/portfolios/{p['id']}/holdings").json()
    assert h["cash"] == "5000.00"
    assert [(o["kind"], o["name"], o["value"], o["weight"]) for o in h["others"]] == [
        ("loan", "Mortgage", f"-{owed}", None)
    ]
    assert h["total"] == value == f"{D('5000') - D(owed):.2f}"
    assert c.get(f"/ui/api/accounts/{loan['id']}/holdings").json()["total"] == f"-{owed}"


def test_a_projection_leaves_a_loan_out_and_names_it(server):
    """A projection on checking and a mortgage starts from the cash, all of it cash,
    and names the mortgage it leaves out; start + left out = the portfolio's value."""
    c, p, loan = _checking_and_mortgage(server)
    owed = c.get(f"/ui/api/accounts/{loan['id']}/loan").json()["balance"]
    r = make(c, "Prjct", name="Save", goal="savings", builtOn={"kind": "portfolio", "id": p["id"]},
             inputs={"target": 20000, "date": "2030-01-01", "monthly": 0,
                     "fees": 0.1})  # fmt: skip
    assert r.status_code == 200, r.text
    res = c.get(f"/ui/api/projections/{r.json()['id']}").json()["result"]
    assert res["start"] == "5000.00" and res["weights"] == {"cash": 1.0}
    assert res["leftOut"] == [{"name": "Mortgage", "value": f"-{owed}"}]
    value = D(c.get(f"/ui/api/portfolios/{p['id']}").json()["value"])
    assert D(res["start"]) + sum(D(x["value"]) for x in res["leftOut"]) == value


def test_an_accounts_value_on_a_past_day_holds_what_it_held_then(server):
    """A past day's value counts the shares held that day, not today's."""
    from moolakata import valuation
    from moolakata.store.entities.accounts import Account
    from moolakata.store.repos import ledger as repo

    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Brokerage", type="brokerage", openingBalance="0.00",
                    openingDate="2026-01-01")  # fmt: skip
    add(c, a["id"], "3000.00", "2026-01-02", kind="deposit")
    add(c, a["id"], "-1000.00", "2026-01-02", kind="buy", symbol="VTI", quantity="10", price="100")
    add(c, a["id"], "-1100.00", "2026-06-01", kind="buy", symbol="VTI", quantity="10", price="110")
    with server.db.read(unscoped="test") as s:
        led = repo.load(s, s.get(Account, a["id"]))
        march = valuation.account_value(s, led, True, dt.date(2026, 3, 1))
        june = valuation.account_value(s, led, True, dt.date(2026, 6, 2))
    # March: $2,000 cash and 10 shares at the last trade's $100; June: $900 and 20 at $110.
    assert (march, june) == (D("3000.00"), D("3100.00"))


def test_shares_moved_in_are_money_in_not_growth(server):
    """Shares transferred in from another broker count as contributed, at the price the
    series values them; the time-weighted return takes none of them as performance."""
    clock.fix(dt.datetime(2026, 10, 13, 15, 0, tzinfo=dt.UTC))
    try:
        make_user(server, "jane")
        c = sign_in(server, "jane")
        a = new_account(c, name="Brokerage", type="brokerage", openingBalance="0.00",
                        openingDate="2026-01-01")  # fmt: skip
        add(c, a["id"], "10000.00", "2026-01-02", kind="deposit")
        add(c, a["id"], "-10000.00", "2026-01-02", kind="buy", symbol="VTI", quantity="100",
            price="100")  # fmt: skip
        add(c, a["id"], "0.00", "2026-06-01", kind="transfer-in", symbol="VTI", quantity="50",
            costBasis="4000")  # fmt: skip
        p = make(c, "Portf", name="Mine", accountIds=[a["id"]]).json()
        s = c.get(f"/ui/api/portfolios/{p['id']}/series", params={"range": "YTD"}).json()
        assert s["end"] == "15000.00"
        assert s["contributed"] == "15000.00" and s["growth"] == "0.00"
        assert D(s["twr"] or "0") == 0
    finally:
        clock.fix(None)


def _npv(rate, start, cash):
    return sum(c / (1 + rate) ** ((day - start).days / 365.25) for day, c in cash)


def test_irr_finds_the_rate_to_a_billionth_and_says_none_when_there_is_none():
    """The money-weighted rate (S5.4): found to within 1e-9 of the exact one, flows counted
    only inside the period (after its first day, to its last), and None when nothing went in,
    nothing came out, or no rate from -99% to +1000% a year fits."""
    start, end = d(2026, 1, 1), d(2027, 1, 1)
    years = D((end - start).days) / D("365.25")
    exact = D("1.1") ** (1 / years) - 1
    assert abs(perf.irr(start, D(100), {}, end, D(110)) - exact) < D("1e-8")
    loss = perf.irr(start, D(100), {}, end, D(50))
    assert abs(loss - (D("0.5") ** (1 / years) - 1)) < D("1e-8")
    flow = {d(2026, 4, 1): D(50), d(2026, 9, 1): D(-30)}
    rate = perf.irr(start, D(100), flow, end, D(140))
    cash = [(start, -100.0), (d(2026, 4, 1), -50.0), (d(2026, 9, 1), 30.0), (end, 140.0)]
    assert abs(_npv(float(rate), start, cash)) < 1e-6
    # Flows on the first day or after the last aren't the period's.
    outside = {start: D(1000), d(2027, 1, 2): D(1000), **flow}
    assert perf.irr(start, D(100), outside, end, D(140)) == rate
    assert perf.irr(start, D(0), {}, end, D(100)) is None  # nothing went in
    assert perf.irr(start, D(100), {}, end, D(0)) is None  # nothing came out
    assert perf.irr(start, D(1), {}, end, D(1000)) is None  # +99,900%: past the bracket


def test_an_option_without_a_mark_is_worth_what_exercising_it_would_be(server):
    """S3.7: with no close or typed mark, an option counts its intrinsic value at the
    underlying's price, times its 100 shares a contract, labeled as such; one out of the
    money counts nothing, never less."""
    from edits import create, option_trade, saved

    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Options", type="brokerage", openingBalance="0.00",
                    openingDate="2026-01-01")  # fmt: skip
    r = create(c, "Txn", accountId=a["id"], date="2026-09-01", kind="buy", symbol="MSFT",
               quantity="10", price="500", amount="-5000.00")  # fmt: skip
    assert r.status_code == 200, r.text
    for right, strike, n in (("call", "480", "2"), ("put", "520", "1"), ("call", "550", "1")):
        saved(option_trade(c, a["id"], "2026-09-02", "buy-to-open", "MSFT", right, strike,
                           "2026-12-18", n, "5.00"))  # fmt: skip
    h = c.get(f"/ui/api/accounts/{a['id']}/holdings").json()["holdings"]
    got = {x["symbol"]: (x["price"], x["value"], x["priceSource"]) for x in h if " " in x["symbol"]}
    assert got == {
        "MSFT 18DEC26 480 C": (20, 4000, "intrinsic"),
        "MSFT 18DEC26 520 P": (20, 2000, "intrinsic"),
        "MSFT 18DEC26 550 C": (0, 0, "intrinsic"),
    }


def test_a_charts_points_are_a_whole_number_of_days_apart_and_at_least_one():
    """S5.2: a long range's series is taken every so many days (how many is the server's
    choice); the step is always whole days, one or more, whatever the span."""
    first = d(2020, 1, 1)
    for days in (0, 31, 400, 401, 729, 730, 1827, 3 * 366, 20 * 365):
        step = figures.step_for(first, first + dt.timedelta(days=days))
        assert type(step) is int and step >= 1, days


# ---------- combining accounts ----------


def _combined(server, account_ids, first, last, step=1):
    """`figures.combine` over these accounts, read as the server reads them."""
    from moolakata.store.entities.accounts import Account

    with server.db.read(unscoped="test") as s:
        return figures.combine(s, [s.get(Account, i) for i in account_ids], first, last, step)


def test_a_closed_account_counts_to_its_closing_day_and_then_leaves_as_money_out(server):
    """S1.2, R3.10: a closed account counts up to the day it closed; from the next day it
    counts 0, and what it held leaves that day as money out (so the returns take no loss),
    when that day is in the range. No save dates money after the closing (#863); a row dated
    later all the same, made by hand, counts in no figure."""
    from moolakata import ids
    from moolakata.store.entities.accounts import Transaction

    make_user(server, "jane")
    c = sign_in(server, "jane")
    first, last = d(2026, 8, 10), d(2026, 8, 20)
    days = [first + dt.timedelta(days=k) for k in range(11)]

    def closed(name, mask, on, *more, late=None):
        a = new_account(c, name=name, mask=mask, openingBalance="0.00", openingDate="2026-06-30")
        add(c, a["id"], "1000.00", "2026-07-01", kind="deposit")
        for amount, day, kind in more:
            add(c, a["id"], amount, day, kind=kind)
        assert edit(c, "Acct", f"/ui/api/accounts/{a['id']}", closedOn=on).status_code == 200
        if late:
            amount, day = late
            with server.db.tx(unscoped="test: a row no save makes, after the closing") as s:
                s.add(Transaction(createdById=SYSTEM,
                                  id=ids.new_id("Txn"), accountId=a["id"], date=day,
                                  kind="deposit", amount=D(amount)))  # fmt: skip
        got = _combined(server, [a["id"]], first, last)
        return got.byAccount[a["id"]], got.flow

    def held(values):  # what each day of the range holds
        return [(x, D(v)) for x, v in zip(days, values, strict=True)]

    # Closed mid-range with money in on its closing day, and a late deposit the day after.
    series, flow = closed(
        "Mid", "1111", "2026-08-15", ("500.00", "2026-08-15", "deposit"),
        late=("200.00", d(2026, 8, 16)),
    )  # fmt: skip
    assert series == held(["1000.00"] * 5 + ["1500.00"] + ["0"] * 5)
    assert flow == {d(2026, 8, 15): D("500.00"), d(2026, 8, 16): D("-1500.00")}
    # Closed on the range's first day: that day counts, the next it leaves.
    series, flow = closed("First", "2222", "2026-08-10")
    assert series == held(["1000.00"] + ["0"] * 10)
    assert flow == {d(2026, 8, 11): D("-1000.00")}
    # Closed the day before the range: nothing in it, nothing leaving in it.
    series, flow = closed("Before", "3333", "2026-08-09")
    assert series == held(["0"] * 11) and flow == {}
    # Closed the day before the range's last: it leaves on the last.
    series, flow = closed("Eve", "4444", "2026-08-19")
    assert series == held(["1000.00"] * 10 + ["0"])
    assert flow == {d(2026, 8, 20): D("-1000.00")}
    # Closed on the range's last day: it counts throughout, and leaves after the range.
    series, flow = closed("Last", "5555", "2026-08-20")
    assert series == held(["1000.00"] * 11) and flow == {}
    # Emptied before it closed: its withdrawal is money out, and nothing more leaves.
    series, flow = closed("Emptied", "6666", "2026-08-15", ("-1000.00", "2026-08-12", "withdrawal"))
    assert series == held(["1000.00"] * 2 + ["0"] * 9)
    assert flow == {d(2026, 8, 12): D("-1000.00")}
    # Emptied, and a late row the day after it closed: with nothing leaving that day, the
    # late row is still no flow.
    series, flow = closed(
        "Emptied late", "7777", "2026-08-15", ("-1000.00", "2026-08-12", "withdrawal"),
        late=("200.00", d(2026, 8, 16)),
    )  # fmt: skip
    assert series == held(["1000.00"] * 2 + ["0"] * 9)
    assert flow == {d(2026, 8, 12): D("-1000.00")}


def test_a_ranges_points_are_its_step_apart_and_end_on_its_last_day(server):
    """S5.2: a long range's chart takes a point every so many days (the step it is given),
    and always its last day."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, openingBalance="0.00", openingDate="2026-06-30")
    add(c, a["id"], "1000.00", "2026-07-01", kind="deposit")
    first = d(2026, 8, 1)
    got = _combined(server, [a["id"]], first, first + dt.timedelta(days=10), step=3)
    expected = [(first + dt.timedelta(days=k), D("1000.00")) for k in (0, 3, 6, 9, 10)]
    assert got.values == expected and got.byAccount == {a["id"]: expected}


def test_all_begins_on_the_first_day_any_of_the_accounts_has_a_transaction(server):
    """S5.2.1: the All range starts at the accounts' earliest transaction; none without
    one."""
    from moolakata.store.entities.accounts import Account

    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Later", mask="1111")
    add(c, a["id"], "10.00", "2026-03-05", kind="deposit")
    add(c, a["id"], "10.00", "2026-02-01", kind="deposit")
    b = new_account(c, name="Sooner", mask="2222")
    add(c, b["id"], "10.00", "2026-01-10", kind="deposit")
    with server.db.read(unscoped="test") as s:
        later, sooner = s.get(Account, a["id"]), s.get(Account, b["id"])
        assert figures.earliest(s, [later]) == d(2026, 2, 1)
        assert figures.earliest(s, [later, sooner]) == d(2026, 1, 10)
        assert figures.earliest(s, []) is None


def test_contributions_start_at_the_first_value_and_add_each_steps_money_in_and_out():
    """S5.2.1: contributions begin at the series' first value on its first day; each later
    point adds what came in or left after the point before it, to its own day."""
    values = [(d(2026, 7, 1), D(100)), (d(2026, 7, 2), D(150)), (d(2026, 7, 5), D(150))]
    flow = {
        d(2026, 7, 1): D(999),  # the first day's own: already in its value
        d(2026, 7, 2): D(50),
        d(2026, 7, 4): D(-20),
        d(2026, 7, 6): D(7),  # after the last point
    }
    assert figures.contributions(values, flow) == [
        (d(2026, 7, 1), D(100)),
        (d(2026, 7, 2), D(150)),
        (d(2026, 7, 5), D(130)),
    ]
    assert figures.contributions(values[:1], flow) == [(d(2026, 7, 1), D(100))]
    assert figures.contributions([], flow) == []


def test_a_benchmark_is_its_listed_funds_closes_never_a_coins_or_a_deleted_ones(server):
    """S5.2.1, S2.1: a benchmark is the fund's own closes; a coin sharing its ticker, or a
    deleted instrument of the name, is no benchmark (and gives no line)."""
    from test_account_world import _closes_installed

    from moolakata.store.entities.prices import Price
    from moolakata.store.repos import ledger as repo

    days = [d(2026, 3, 2), d(2026, 3, 3)]
    with server.db.tx(unscoped="test") as s:
        spy = repo.instrument(s, "SPY", "SPDR S&P 500 ETF Trust", "etf")
        coin = repo.instrument(s, "VT", "A coin", "crypto")
        gone = repo.instrument(s, "VT", "Vanguard Total World Stock ETF", "etf")
        gone.mark_deleted(SYSTEM)
        s.flush()
        for inst in (spy, coin, gone):
            for day, close in zip(days, ("10", "11"), strict=True):
                s.add(Price(instrumentId=inst.id, date=day, close=D(close), source="test"))
    with _closes_installed(), server.db.read(unscoped="test") as s:
        assert figures.benchmark_index(s, "SPY", days[0], days[-1]) == [
            (days[0], D(10)),
            (days[1], D(11)),
        ]
        assert figures.benchmark_index(s, "VT", days[0], days[-1]) == []


def test_the_benchmarks_are_made_once_as_their_funds(server):
    """S5.2.1, S4: VT, SPY and BND are made at start as the funds they are, named for them (a
    holding of one shows that name), and a second start makes none again."""
    from sqlalchemy import false, select

    from moolakata.store.entities.accounts import Instrument

    with server.db.tx(unscoped="test") as s:
        figures.ensure_benchmarks(s)
        figures.ensure_benchmarks(s)
        made = [
            (i.symbol, i.name, i.instrumentClass)
            for i in s.scalars(select(Instrument).where(Instrument.deleted == false()))
        ]
    assert sorted(made) == [
        ("BND", "Vanguard Total Bond Market ETF", "etf"),
        ("SPY", "SPDR S&P 500 ETF Trust", "etf"),
        ("VT", "Vanguard Total World Stock ETF", "etf"),
    ]


def _weekly_to(today, value):
    """The points the Returns table reads (S5.2.3): every 7 days over five years, the first on
    5Y's first day and the last on today, worth `value(i)` at the i-th."""
    days = [today - dt.timedelta(days=1827 - 7 * i) for i in range(262)]
    assert days[0] == figures.first_day("5Y", today, None)
    return [(x, value(i)) for i, x in enumerate(days)]


def test_a_periods_return_is_time_weighted_from_its_first_point_and_a_year_for_3y_and_5y():
    """S5.2.2, S5.2.3: each period's return runs from its first point on or after its first
    day (5Y's is that very day) to today; 3Y and 5Y are a year's rate over the days between
    those points. Worth $1,000 five years ago and $4 more each week since, to $2,044."""
    today = d(2026, 10, 13)
    got = figures.period_returns(_weekly_to(today, lambda i: D(1000 + 4 * i)), {}, today)
    exact = D("1E-20")
    assert {k: got[k].quantize(exact) for k in ("1M", "3M", "YTD", "1Y")} == {
        "1M": (D(2044) / D(2028) - 1).quantize(exact),  # from Sep 15, 2026
        "3M": (D(2044) / D(1992) - 1).quantize(exact),  # from Jul 14, 2026
        "YTD": (D(2044) / D(1884) - 1).quantize(exact),  # from Jan 6, 2026
        "1Y": (D(2044) / D(1836) - 1).quantize(exact),  # from Oct 14, 2025
    }
    a_year = D("1E-10")
    # (2044 / 1420) ^ (365.25 / 1092) - 1, from Oct 17, 2023; (2044 / 1000) ^ (365.25 / 1827)
    # - 1, from Oct 12, 2021.
    assert got["3Y"].quantize(a_year) == D("0.1295668287")
    assert got["5Y"].quantize(a_year) == D("0.1536410131")


def test_a_history_begun_on_a_periods_second_point_is_a_dash_and_none_has_no_returns():
    """S5.2.2: a history whose first value comes even one point into a period has no return
    over it. With no points, or one worth nothing, every period is a dash."""
    today = d(2026, 10, 13)
    # 1M's first point is the 257th (Sep 15); the money comes on the next.
    late = _weekly_to(today, lambda i: D(0) if i <= 257 else D(1000 + i))
    dashes = dict.fromkeys(("1M", "3M", "YTD", "1Y", "3Y", "5Y"))
    assert figures.period_returns(late, {}, today) == dashes
    assert figures.period_returns([], {}, today) == dashes
    assert figures.period_returns([(today, D(0))], {}, today) == dashes


def test_a_history_never_worth_anything_has_no_return_for_any_period():
    """S5.2.2: a history worth nothing at every point, over five years, has no return for any
    period (a dash), as one begun inside the period has none."""
    today = d(2026, 10, 13)
    empty = _weekly_to(today, lambda i: D(0))
    assert figures.period_returns(empty, {}, today) == dict.fromkeys(
        ("1M", "3M", "YTD", "1Y", "3Y", "5Y")
    )


def test_a_period_with_nothing_invested_is_told_apart_from_one_the_history_doesnt_reach():
    """S5.2.2: both show a dash; only a period the history reaches over with no money in it at
    any point says nothing was invested. Worth $100 for its first six weeks five years ago and
    nothing since, only 5Y had money in it; a history whose money came in last week reaches
    no period, so none is empty."""
    today = d(2026, 10, 13)
    assert figures.empty_periods(_weekly_to(today, lambda i: D(0)), {}, today) == [
        "1M", "3M", "YTD", "1Y", "3Y", "5Y"
    ]  # fmt: skip
    early = _weekly_to(today, lambda i: D(100) if i < 6 else D(0))
    assert figures.empty_periods(early, {}, today) == ["1M", "3M", "YTD", "1Y", "3Y"]
    late = _weekly_to(today, lambda i: D(100) if i >= 260 else D(0))
    assert figures.empty_periods(late, {}, today) == []
    assert figures.empty_periods([], {}, today) == []


def test_a_period_is_empty_only_over_two_points_or_more():
    """S5.2.2: a period says nothing was invested only when it spans two points or more with
    no money in any; a period holding one point spans nothing and is no more than a dash.
    Worth $100 400 days ago and nothing since: with two points since, the four shorter periods
    are empty; with only today's, none is."""
    today = d(2026, 10, 13)
    long_ago = (today - dt.timedelta(days=400), D(100))
    two = [long_ago, (today - dt.timedelta(days=20), D(0)), (today, D(0))]
    assert figures.empty_periods(two, {}, today) == ["1M", "3M", "YTD", "1Y"]
    assert figures.empty_periods([long_ago, (today, D(0))], {}, today) == []


def test_a_read_over_an_owners_accounts_asks_their_prices_once(server):
    """S5.2 (`valuation.price_ahead`): a portfolio's series reads its owner's prices once for
    all their accounts, never once an account; another owner's accounts in it are a read of
    their own."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    from moolakata import ids
    from moolakata.store.entities.accounts import Lot, Transaction
    from moolakata.store.entities.prices import TypedPrice
    from moolakata.store.repos import ledger as repo

    def brokerages(who, n):
        c = sign_in(server, who)
        return [make(c, "Acct", name=f"Brokerage {k}", type="brokerage", openingBalance="500.00",
                     openingDate="2026-06-30").json()["id"]
                for k in range(n)]  # fmt: skip

    make_user(server, "jane")
    make_user(server, "bob")
    janes, bobs = brokerages("jane", 3), brokerages("bob", 1)
    with server.db.tx(unscoped="test: trades") as s:
        for a, symbol in zip([*janes, *bobs], ("VTI", "AAPL", "KO", "MSFT"), strict=True):
            inst = repo.instrument(s, symbol, None, "equity")
            buy = Transaction(createdById=SYSTEM,
                              id=ids.new_id("Txn"), accountId=a, date=d(2026, 7, 1), kind="buy",
                              amount=D(-500), instrumentId=inst.id, quantity=D(5),
                              price=D(100))  # fmt: skip
            s.add(buy)
            s.flush()
            s.add(Lot(id=ids.new_id("Lot"), accountId=a, instrumentId=inst.id,
                      transactionId=buy.id, acquiredOn=buy.date, quantity=D(5),
                      costBasis=D(500)))  # fmt: skip
    typed = TypedPrice.__table__.name

    def price_reads(accounts):
        n = [0]

        def count(_conn, _cursor, statement, *_):
            n[0] += f'FROM "{typed}"' in statement

        event.listen(Engine, "before_cursor_execute", count)
        try:
            got = _combined(server, accounts, d(2026, 8, 1), d(2026, 8, 10))
        finally:
            event.remove(Engine, "before_cursor_execute", count)
        # Each holds its $500 as 5 shares, priced at the trade's $100.
        assert got.values[-1][1] == D(500) * len(accounts)
        return n[0]

    assert price_reads(janes[:1]) == 1
    assert price_reads(janes) == 1
    assert price_reads([*janes, *bobs]) == 2


def test_a_return_is_shown_as_a_percentage_to_two_places():
    """S5.2.3: a rate of 0.051249 is 5.12%; a loss keeps its sign; none is none."""
    assert figures.fmt_rate(D("0.051249")) == "5.12"
    assert figures.fmt_rate(D("-0.2")) == "-20.00"
    assert figures.fmt_rate(None) is None


def test_net_worth_counts_ones_own_counted_accounts_and_the_shared_ones_ticked(server):
    """S10.7: a user's totals take their own accounts that count in net worth, and accounts
    shared with them that they ticked Count in my totals on; never their own left out, nor a
    shared one not ticked (even had its owner counted it)."""
    from edits import share

    from moolakata.store.entities.accounts import Account

    make_user(server, "jane")
    john = make_user(server, "john")
    jane = sign_in(server, "jane")
    counted = new_account(jane, name="Counted", mask="1111")["id"]
    left_out = new_account(jane, name="Left out", mask="2222", countInNetWorth=False)["id"]
    ticked = new_account(jane, name="Ticked", mask="3333")["id"]
    unticked = new_account(jane, name="Unticked", mask="4444")["id"]
    for a in (counted, left_out, ticked, unticked):
        assert share(jane, "account", a, users={john.id: "read"}).status_code == 200
    with server.db.read(unscoped="test") as s:
        jane_id = s.get(Account, counted).ownerId

        def totals(user_id, ticks):
            return {a.name for a in figures.net_worth_accounts(s, user_id, ticks)}

        # A tick on one's own account changes nothing: only its own setting counts.
        assert totals(jane_id, {left_out}) == {"Counted", "Ticked", "Unticked"}
        assert totals(john.id, {ticked, left_out}) == {"Ticked", "Left out"}
        assert totals(john.id, set()) == set()
