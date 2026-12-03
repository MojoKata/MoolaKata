"""Brokerage and plan statements (requirements S1.3.3.8): the summary, the positions and the
cash activity, as Schwab, Fidelity and Empower lay them out; trades are not read."""

import datetime as dt
from decimal import Decimal

import pytest
from edits import make

from moolakata.importers import brokerage

TODAY = dt.date(2026, 10, 13)

SCHWAB = """Charles Schwab & Co., Inc.
Schwab One Account of JANE DOE  Account Number 8812-4417
Statement Period: September 1-30, 2026
Change in Account Value This Period Year to Date
Starting Value $241,380.12 $230,004.11
Deposits 1,500.00 9,000.00
Withdrawals 0.00 (2,000.00)
Dividends and Interest 412.87 3,104.55
Change in Value of Investments 3,257.66 6,442.00
Ending Value $246,550.65 $246,550.65
Positions - Equities
Symbol Description Quantity Price Market Value Cost Basis
AAPL APPLE INC 150.0000 254.74 38,210.50 26,104.00
Positions - Exchange Traded Funds
VTI VANGUARD TOTAL STOCK MARKET ETF 412.0000 303.74 125,140.88 98,410.00
SCHD SCHWAB US DIVIDEND EQUITY ETF
603.2140 28.72 17,322.11 15,901.22
Total Exchange Traded Funds 142,462.99
Cash and Cash Investments
SWVXX SCHWAB VALUE ADVANTAGE MONEY INV 6,214.33 1.00 6,214.33
Transaction Detail
Date Category Action Symbol Description Quantity Price Amount
09/12 Buy AAPL APPLE INC 10.0000 238.91 (2,389.10)
09/15 Deposit MoneyLink Transfer from Joint Household 1,500.00
09/24 Dividend SCHD SCHWAB US DIVIDEND EQUITY ETF 87.42
09/24 Reinvest Shares SCHD SCHWAB US DIVIDEND EQUITY ETF 5.1120 17.10 (87.42)
09/30 Interest Bank Interest SWVXX 6.18
Disclosures
"""

FIDELITY = """Fidelity Investments
INDIVIDUAL Account Number X12-345678
Statement Period: 09/01/2026 - 09/30/2026
Account Summary
Beginning Account Value $50,120.00
Additions 500.00
Subtractions (250.00)
Dividends, Interest & Other Income 31.40
Change in Investment Value 410.60
Ending Account Value $50,812.00
Holdings
Description Quantity Price Value
FXAIX FIDELITY 500 INDEX FUND 210.000 230.00 48,300.00
SPAXX FIDELITY GOVERNMENT MONEY MARKET 2,512.00 1.00 2,512.00
Activity
09/02 Contribution Electronic Funds Transfer Received 500.00
09/16 Withdrawal Check Paid 250.00
09/30 Dividend Received FXAIX 31.40
"""

EMPOWER = """Empower Retirement
Acme Corp 401(k) Plan  Account ending 0099
Statement Period: 07/01/2026 - 09/30/2026
Your Account Summary
Beginning Balance $88,000.00
Contributions 4,500.00
Change in Value 1,210.55
Ending Balance $93,710.55
Your Investments
Fund Units Price Balance
Vanguard Target Retirement 2045 Trust
1,012.4410 54.12 54,793.31
Stable Value Fund
3,891.7240 10.00 38,917.24
"""


def test_a_schwab_statement_reads_its_three_parts():
    b = brokerage.parse(SCHWAB.splitlines(), TODAY)
    s = b.summary
    assert (s.starting, s.ending, s.deposits, s.income, s.change) == (
        Decimal("241380.12"),
        Decimal("246550.65"),
        Decimal("1500.00"),
        Decimal("412.87"),
        Decimal("3257.66"),
    )
    assert (b.periodStart, b.periodEnd) == (dt.date(2026, 9, 1), dt.date(2026, 9, 30))
    assert b.institution == "Charles Schwab & Co., Inc."
    assert [(p.symbol, p.quantity, p.value, p.cash) for p in b.positions] == [
        ("AAPL", Decimal("150.0000"), Decimal("38210.50"), False),
        ("VTI", Decimal("412.0000"), Decimal("125140.88"), False),
        ("SCHD", Decimal("603.2140"), Decimal("17322.11"), False),
        ("SWVXX", Decimal("6214.33"), Decimal("6214.33"), True),
    ]
    assert b.positions[0].cost == Decimal("26104.00")
    assert b.positions[2].label.startswith("SCHD SCHWAB US DIVIDEND"), "two lines read as one"
    kinds = [(a.kind, a.notRead, a.amount) for a in b.activity]
    assert kinds == [
        ("trade", True, Decimal("-2389.10")),
        ("deposit", False, Decimal("1500.00")),
        ("dividend", False, Decimal("87.42")),
        ("trade", True, Decimal("-87.42")),
        ("interest", False, Decimal("6.18")),
    ]
    buy = b.activity[0]
    assert (buy.symbol, buy.quantity, buy.price) == ("AAPL", Decimal("10.0000"), Decimal("238.91"))
    assert brokerage.totals(b)["income"] == Decimal("93.60")


def test_a_fidelity_statement_and_its_core_position():
    b = brokerage.parse(FIDELITY.splitlines(), TODAY)
    assert (b.summary.starting, b.summary.ending, b.summary.withdrawals) == (
        Decimal("50120.00"),
        Decimal("50812.00"),
        Decimal("-250.00"),
    )
    assert [(p.symbol, p.cash) for p in b.positions] == [("FXAIX", False), ("SPAXX", True)]
    # The 500 of the fund's name is part of its name, never its quantity.
    fxaix = b.positions[0]
    assert (fxaix.label, fxaix.quantity, fxaix.price, fxaix.value, fxaix.cost) == (
        "FXAIX FIDELITY 500 INDEX FUND",
        Decimal("210.000"),
        Decimal("230.00"),
        Decimal("48300.00"),
        None,
    )
    assert [(a.kind, a.amount) for a in b.activity] == [
        ("deposit", Decimal("500.00")),
        ("withdrawal", Decimal("-250.00")),
        ("dividend", Decimal("31.40")),
    ]
    t = brokerage.totals(b)
    assert (t["deposits"], t["withdrawals"], t["income"]) == (
        Decimal("500.00"),
        Decimal("-250.00"),
        Decimal("31.40"),
    )


def test_an_empower_plan_statement_names_its_funds():
    b = brokerage.parse(EMPOWER.splitlines(), TODAY)
    assert b.summary.ending == Decimal("93710.55")
    assert b.summary.deposits == Decimal("4500.00"), "contributions"
    assert [(p.label, p.symbol, p.quantity) for p in b.positions] == [
        ("Vanguard Target Retirement 2045 Trust", None, Decimal("1012.4410")),
        ("Stable Value Fund", None, Decimal("3891.7240")),
    ]
    assert b.read


def test_a_line_asked_to_be_ignored_is_shown_ignored_next_time():
    """Only what the person asks (Remember…) is learned; the line is shown, marked, not dropped."""
    layout = brokerage.learn(None, ["Withdrawal Check"])
    again = brokerage.parse(FIDELITY.splitlines(), TODAY, layout)
    assert [(a.kind, a.ignored) for a in again.activity] == [
        ("deposit", None),
        ("withdrawal", "withdrawal check"),
        ("dividend", None),
    ]
    assert brokerage.learn(layout, forget=["withdrawal check"])["brokerage"]["skip"] == []


def test_a_brokerage_statement_is_checked_and_saved(server):
    from conftest import make_user, sign_in
    from test_accounts import add, new_account
    from test_reading import text_pdf
    from test_statements import _import

    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Individual Brokerage", type="brokerage", institution="Schwab")
    # What MoolaKata holds: SCHD short by the reinvestment, the dividend and deposit present.
    for sym, qty, price, day in (
        ("AAPL", "140", "180.00", "2026-01-05"),
        ("VTI", "412", "240.00", "2026-01-05"),
        ("SCHD", "598.1020", "26.00", "2026-01-05"),
    ):
        r = make(
            c,
            "Txn",
            accountId=a["id"],
            date=day,
            kind="buy",
            symbol=sym,
            quantity=qty,
            price=price,
            amount=str((-Decimal(qty) * Decimal(price)).quantize(Decimal("0.01"))),
        )
        assert r.status_code == 200, r.text
    add(c, a["id"], "1500.00", day="2026-09-15", payee="MoneyLink Transfer from Joint Household")
    review = _import(c, a["id"], text_pdf(SCHWAB.splitlines()))["result"]
    assert review["kind"] == "brokerage"
    assert review["summary"]["ending"] == "246550.65"
    pos = {p["symbol"]: p for p in review["positions"]}
    assert pos["VTI"]["difference"] == "0.0000"
    assert pos["AAPL"]["difference"] == "10.0000", "the buy on the 12th isn't entered yet"
    assert pos["SCHD"]["difference"] == "5.1120"
    assert pos["SCHD"]["hint"] == "the Sep 24 reinvestment of 5.1120 isn't entered yet"
    assert pos["AAPL"]["hint"] == "the Sep 12 purchase of 10.0000 isn't entered yet"
    acts = review["activity"]
    assert [x["present"] for x in acts if x["kind"] == "deposit"] == [True]
    trade = next(x for x in acts if x["notRead"])
    assert (trade["symbol"], trade["quantity"], trade["price"]) == ("AAPL", "10.0000", "238.91")
    body = {
        "periodStart": review["periodStart"],
        "periodEnd": review["periodEnd"],
        "endingValue": review["summary"]["ending"],
        "positions": [
            {k: p[k] for k in ("label", "symbol", "instrumentId", "quantity", "price", "cash")}
            | {"marketValue": p["marketValue"], "costBasis": p["costBasis"]}
            for p in review["positions"]
        ],
        "rows": [
            {
                "date": x["date"],
                "description": x["description"],
                "amount": x["amount"],
                "kind": x["kind"],
                "symbol": x["symbol"],
                "include": not x["present"] and not x["notRead"],
            }
            for x in acts
        ],
    }
    url = f"/ui/api/imports/{review['uploadId']}/brokerage"
    bad = {**body, "rows": [{**body["rows"][0], "include": True}]}
    assert c.post(url, json=bad).json()["code"] == "row-not-cash"
    r = c.post(url, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["result"]["added"] == 2, "the dividend and the interest"
    rec = c.get(f"/ui/api/accounts/{a['id']}/reconcile").json()
    assert [v["reported"] for v in rec["valueChecks"]] == [246550.65]
    checks = {h["label"].split()[0]: h for h in rec["holdingChecks"]}
    assert checks["SCHD"]["difference"] == 5.112
    assert checks["SWVXX"]["cash"]


def test_a_write_sharer_saves_a_brokerage_statement_and_teaches_the_owners_layout(server):
    """S1.3.3.4, S9.6: the lines John asks to ignore on Jane's brokerage statement are Jane's
    for her institution, and the statement is hers."""
    from test_reading import text_pdf
    from test_statements import _import, _layouts, _shared

    jane, john, acct, ids = _shared(
        server, name="Individual Brokerage", type="brokerage", institution="Schwab"
    )
    review = _import(john, acct["id"], text_pdf(SCHWAB.splitlines()))["result"]
    body = {
        "periodStart": review["periodStart"],
        "periodEnd": review["periodEnd"],
        "endingValue": review["summary"]["ending"],
        "remember": ["MoneyLink Transfer"],
    }
    r = john.post(f"/ui/api/imports/{review['uploadId']}/brokerage", json=body)
    assert r.status_code == 200, r.text
    learned = _layouts(server)
    assert list(learned) == [(ids["jane"], "Schwab")]
    assert "moneylink transfer" in learned[(ids["jane"], "Schwab")]
    rc = jane.get(f"/ui/api/receipts/{r.json()['result']['receiptId']}").json()
    assert rc["access"]["mine"]


def test_a_plan_kept_by_snapshots_takes_the_positions_as_its_holdings(server):
    from conftest import make_user, sign_in
    from test_accounts import new_account
    from test_reading import text_pdf
    from test_statements import _import

    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Acme 401(k)", type="401k", institution="Empower")
    review = _import(c, a["id"], text_pdf(EMPOWER.splitlines()))["result"]
    assert review["kind"] == "brokerage" and review["snapshot"]
    body = {
        "periodStart": review["periodStart"],
        "periodEnd": review["periodEnd"],
        "endingValue": review["summary"]["ending"],
        "positions": [
            {
                "label": p["label"],
                "quantity": p["quantity"],
                "price": p["price"],
                "marketValue": p["marketValue"],
            }
            for p in review["positions"]
        ],
        "rows": [],
    }
    r = c.post(f"/ui/api/imports/{review['uploadId']}/brokerage", json=body)
    assert r.status_code == 200, r.text
    h = c.get(f"/ui/api/accounts/{a['id']}/holdings").json()
    assert sorted(x["quantity"] for x in h["holdings"]) == [1012.441, 3891.724]
    rec = c.get(f"/ui/api/accounts/{a['id']}/reconcile").json()
    assert all(x["ok"] for x in rec["holdingChecks"])
    # Item 14: the same statement again, its ending value corrected: nothing added twice, the
    # value replaced; and a line asked to be ignored is listed in Profile, and taken back.
    from moolakata.store.entities.accounts import Anchor, HoldingCheck

    again = _import(c, a["id"], text_pdf(EMPOWER.splitlines()))["result"]
    body["endingValue"] = "1.00"
    body["remember"] = ["Employer Match"]
    r = c.post(f"/ui/api/imports/{again['uploadId']}/brokerage", json=body)
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        values = s.query(Anchor).filter_by(accountId=a["id"], source="statement-value").all()
        assert [str(x.balance) for x in values if not x.deleted] == ["1.00"]
        assert s.query(HoldingCheck).filter_by(accountId=a["id"], deleted=False).count() == len(
            review["positions"]
        )
    listed = c.get("/ui/api/statement-layouts/ignored").json()["items"]
    assert listed == [{"institution": "Empower", "kind": "brokerage", "start": "employer match"}]
    assert c.post("/ui/api/statement-layouts/ignored/forget", json=listed[0]).status_code == 204
    assert c.get("/ui/api/statement-layouts/ignored").json()["items"] == []


# ---------- the parser's edges ----------

PLAIN = """Example Brokerage
Ending Value $10,000.00
Holdings

922908769 VANGUARD TOTAL STOCK MARKET 10.0000 2,500.00
Bond Fund 12.000 1,200.00
Money market 1,234.56
Vanguard Target
Retirement 2045 Fund 12.345 50.00 617.25
 1,234.56 2,000.00
Activity
09/03 MISC ADJUSTMENT 5.00
09/04 WIRE FEE 25.00
09/05 DEPOSIT
02/30 NO SUCH DAY 9.00
09/09 Withdrawal to bank 100.00
"""


def test_a_statement_read_without_its_period_takes_its_activitys_and_its_rows_edges():
    """S1.3.3.8: a position named by its CUSIP, one of quantity and value, a cash line of its
    value alone, a name broken over two lines; a figure with no name is no position; an activity
    line of no amount or no day is no line, and one of no known words reads by its sign. With no
    period printed, the activity's first and last days are its period."""
    b = brokerage.parse(PLAIN.splitlines(), TODAY)
    got = [(p.label, p.symbol, p.cusip, p.quantity, p.price, p.value, p.cash) for p in b.positions]
    assert got == [
        ("922908769 VANGUARD TOTAL STOCK MARKET", None, "922908769", Decimal("10.0000"), None,
         Decimal("2500.00"), False),
        ("Bond Fund", None, None, Decimal("12.000"), None, Decimal("1200.00"), False),
        ("Money market", None, None, Decimal("1234.56"), Decimal(1), Decimal("1234.56"), True),
        ("Vanguard Target Retirement 2045 Fund", None, None, Decimal("12.345"), Decimal("50.00"),
         Decimal("617.25"), False),
    ]  # fmt: skip
    assert [(a.date.day, a.kind, a.amount) for a in b.activity] == [
        (3, "deposit", Decimal("5.00")),
        (4, "fee", Decimal("-25.00")),
        (9, "withdrawal", Decimal("-100.00")),
    ]
    assert (b.periodStart, b.periodEnd) == (dt.date(2026, 9, 3), dt.date(2026, 9, 9))
    assert brokerage.totals(b) == {
        "deposits": Decimal("5.00"),
        "withdrawals": Decimal("-100.00"),
        "income": Decimal(0),
    }, "a fee is none of them"


FIGURES = """Example Brokerage
Holdings
ABC ACME CORP 10 230.00 2,300.00
DEF DEFINED CO 1,200 12.50 15,000.00 14,000.00
922908769 VANGUARD FUND 10 25 250
Target 2045 Fund 1,200
"""


def test_a_positions_figures_start_at_its_whole_shares_and_a_leading_cusip_is_its_name():
    """S1.3.3.8: a row's figures start at its first number written with a point or a comma, with
    the whole numbers just before it (whole shares); with none written so, at its first number
    after a CUSIP that leads it. Three or more numbers are all figures; with fewer, a bare whole
    number is none (a fund's *2045*), a figure with a comma is one."""
    b = brokerage.parse(FIGURES.splitlines(), TODAY)
    D = Decimal
    assert b.positions == [
        brokerage.Position("ABC ACME CORP", "ABC", None, D("10"), D("230.00"), D("2300.00")),
        brokerage.Position(
            "DEF DEFINED CO", "DEF", None, D("1200"), D("12.50"), D("15000.00"), D("14000.00")
        ),
        brokerage.Position(
            "922908769 VANGUARD FUND", None, "922908769", D("10"), D("25"), D("250")
        ),
        brokerage.Position("Target 2045 Fund", None, None, None, None, D("1200")),
    ]
    # A CUSIP of digits right before its figures is still its name, never a figure.
    assert brokerage._figures_start("922908769 10 2,500.00") == 10
    assert brokerage._figures_start("922908769 10 25 250") == 10


def test_a_summary_reads_a_labels_first_figure_signed_from_its_first_150_lines():
    """S1.3.3.8: the summary is read from the labelled lines near the top, the first 150; a label
    with no figure after it (a column heading) is passed over for the next; a minus is a loss."""
    s = brokerage.parse(
        [
            "Account Summary",
            "Starting Value Ending Value",
            "Ending Value $10,000.00",
            "Change in Value -1,210.55",
        ],
        TODAY,
    ).summary
    assert (s.starting, s.ending, s.change) == (None, Decimal("10000.00"), Decimal("-1210.55"))
    filler, last = ["Page text"], ["Ending Value 1.00"]
    assert brokerage.parse(filler * 149 + last, TODAY).summary.ending == Decimal("1.00")
    assert brokerage.parse(filler * 150 + last, TODAY).summary.ending is None


def test_a_heading_is_a_line_of_60_characters_at_most_with_no_figures():
    """The section headings start a statement's positions, its activity or a part not read."""
    assert [brokerage._heading(x) for x in ("Holdings", "Transaction Detail", "Disclosures")] == [
        "positions",
        "activity",
        "other",
    ]
    assert brokerage._heading("Holdings".ljust(60, ".")) == "positions"
    assert brokerage._heading("Holdings".ljust(61, ".")) is None
    # A summary's line of the same word is no heading.
    assert brokerage._heading("Investments $25,000.00") is None


def test_a_rows_whole_shares_beside_its_value_alone_are_its_quantity():
    """S1.3.3.8.2: a position's quantity. The whole numbers just before a row's first figure
    written with a point or a comma are its whole shares, as they are on a row of three; a row of
    quantity and value reads both, as `Bond Fund 12.000 1,200.00` does (#720). A fund's name's
    own number still isn't one."""
    b = brokerage.parse(
        ["Holdings", "Bond Fund 12 1,200.00", "Target 2045 Fund 1,200.00", "Retirement 2045 Trust"],
        TODAY,
    )
    assert b.positions == [
        brokerage.Position("Bond Fund", None, None, Decimal("12"), None, Decimal("1200.00")),
        brokerage.Position("Target 2045 Fund", None, None, None, None, Decimal("1200.00")),
    ]


CROSSING = """Example Brokerage
Statement Period: 12/15/2026 - 01/14/2027
Activity
12/20 *Dividend   Received FXAIX ..... 31.40
01/05 Bank Interest SWVXX 6.18
01/06 MISC ADJUSTMENT (5.00)
01/07 MISC ADJUSTMENT 1.00
01/08 MISC ADJUSTMENT 0.00
01/09 sold shares 500.00
01/10 sold {long} 10.00
01/11 interest {long} 1.00
""".format(long="x" * 250)


def test_an_activity_line_is_its_words_before_its_figures_its_kind_its_sign_and_its_symbol():
    """S1.3.3.8.3: a dated line of the cash activity. Its description is the words before its
    first figure, trimmed of dots and stars, its spaces run together, 200 characters at most; its
    amount the last figure. Its kind is by its words, else by its sign: more than 0 is a deposit,
    else a withdrawal (as OFX and CSV lines read). A dividend names its symbol, no other kind
    does. A line not read (a trade) of fewer than three figures has no quantity or price, and no
    symbol where its words have none. A December line on a January statement is the year before
    its period's end."""
    b = brokerage.parse(CROSSING.splitlines(), TODAY)
    A, D, day = brokerage.Activity, Decimal, dt.date
    assert b.activity == [
        A(day(2026, 12, 20), "Dividend Received FXAIX", D("31.40"), "dividend", False, "FXAIX"),
        A(day(2027, 1, 5), "Bank Interest SWVXX", D("6.18"), "interest", False, None),
        A(day(2027, 1, 6), "MISC ADJUSTMENT", D("-5.00"), "withdrawal", False, None),
        A(day(2027, 1, 7), "MISC ADJUSTMENT", D("1.00"), "deposit", False, None),
        A(day(2027, 1, 8), "MISC ADJUSTMENT", D("0.00"), "withdrawal", False, None),
        A(day(2027, 1, 9), "sold shares", D("500.00"), "trade", True, None, None, None),
        A(day(2027, 1, 10), "sold " + "x" * 195, D("10.00"), "trade", True, None, None, None),
        A(day(2027, 1, 11), "interest " + "x" * 191, D("1.00"), "interest", False, None),
    ]


NAMES = """Example Brokerage
Holdings
922908769
10.0000 2,500.00
SCHD
603.2140 28.72 17,322.11
922908770
VANGUARD TOTAL BOND MARKET 20.0000 1,600.00
Fund {long} 12.000 1,200.00
Cash and Cash Investments
ABC ACME TREASURY TRUST 250.00
DEF DEFINED TRUST 75.00
{heading} Cash
GHI GENERAL TRUST 40.00
""".format(long="n" * 125, heading="x" * 116)


def test_a_positions_name_its_line_above_and_the_heading_over_it_are_read_with_its_figures():
    """S1.3.3.8: a row split over two lines is read as one: a CUSIP or a symbol alone on its line
    names the figures below it, and a CUSIP above a name line leads that name. A name is its first
    120 characters. A line over rows that each have their own symbol is their heading, and a cash
    heading (*Cash and Cash Investments*) makes each row under it the cash; a heading is read by
    its first 120 characters too, so a cash word past them is not read."""
    b = brokerage.parse(NAMES.splitlines(), TODAY)
    P, D = brokerage.Position, Decimal
    assert b.positions == [
        P("922908769", None, "922908769", D("10.0000"), None, D("2500.00")),
        P("SCHD", "SCHD", None, D("603.2140"), D("28.72"), D("17322.11")),
        P("922908770 VANGUARD TOTAL BOND MARKET", None, "922908770", D("20.0000"), None,
          D("1600.00")),
        P("Fund " + "n" * 115, None, None, D("12.000"), None, D("1200.00")),
        P("ABC ACME TREASURY TRUST", "ABC", None, D("250.00"), D(1), D("250.00"), None, True),
        P("DEF DEFINED TRUST", "DEF", None, D("75.00"), D(1), D("75.00"), None, True),
        P("GHI GENERAL TRUST", "GHI", None, None, None, D("40.00")),
    ]  # fmt: skip


TOTALS = """Example Brokerage
Activity
09/02 Deposit 100.00
09/03 Deposit 50.00
09/04 Withdrawal 30.00
09/05 Withdrawal 20.00
09/06 Dividend ABC 5.00
09/07 Interest 1.00
09/08 Fee 2.00
09/09 Bought ABC 1 10.00 10.00
"""


def test_the_cash_lines_totals_add_every_line_of_each_kind():
    """S1.3.3.8: the deposits, withdrawals and income read are each the sum of their lines, to
    check against the summary; a fee and a line not read (a trade) are none of them."""
    t = brokerage.totals(brokerage.parse(TOTALS.splitlines(), TODAY))
    assert t == {
        "deposits": Decimal("150.00"),
        "withdrawals": Decimal("-50.00"),
        "income": Decimal("6.00"),
    }


# ---------- what a statement's positions are matched to ----------


def test_an_account_is_kept_by_snapshots_until_a_trade_of_its_own_names_an_instrument(server):
    """S1.3.3.8.1, R3.2: an account kept by snapshots is one with no trades of its own. A
    dividend of a fund is no trade, nor is a buy naming no instrument (it makes no lot), nor a
    deleted buy; a buy in another account is that account's, not this one's."""
    from conftest import make_user, sign_in
    from edits import remove
    from test_accounts import new_account

    from moolakata.importers.parsed import ParsedFile, Row
    from moolakata.store.entities.accounts import Account
    from moolakata.store.repos import ledger as repo
    from moolakata.ui import imports

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    plan = new_account(c, name="Acme 401(k)", type="401k", institution="Empower")
    other = new_account(c, name="Individual Brokerage", type="brokerage", institution="Schwab")

    def kept() -> tuple[bool, bool]:
        with server.db.read(user=jane.id) as s:
            return tuple(imports.snapshot_kept(s, s.get(Account, a["id"])) for a in (plan, other))

    def txn(account, **fields):
        r = make(c, "Txn", accountId=account["id"], date="2026-09-15", **fields)
        assert r.status_code == 200, r.text
        return r.json()

    assert kept() == (True, True)
    txn(plan, kind="dividend", symbol="VTI", amount="31.40")
    # A file's buy naming no security is kept as a buy of no instrument, and makes no lot.
    with server.db.tx(user=jane.id) as s:
        row = Row(date=dt.date(2026, 9, 16), kind="buy", amount=Decimal("-100.00"), fitId="B1")
        file = ParsedFile(format="csv", rows=[row])
        repo.apply_import(s, s.get(Account, plan["id"]), jane.id, file, "plan.csv", "0" * 64)
    gone = txn(plan, kind="buy", symbol="VTI", quantity="1", price="300.00", amount="-300.00")
    assert remove(c, "Txn", gone, confirm=True).status_code == 200
    assert kept() == (True, True)
    txn(plan, kind="buy", symbol="VTI", quantity="2", price="300.00", amount="-600.00")
    assert kept() == (False, True)


def test_a_position_is_matched_by_its_cusip_then_its_symbol_then_its_name_never_a_coin(server):
    """S1.3.3.8.2: a position is named by its symbol, or CUSIP, or a fund's name, and matched
    to an instrument MoolaKata knows, never one made here; a broker's or plan's statement names
    no coins (S2.1), so a coin sharing a ticker or a name is never matched."""
    from conftest import make_user

    from moolakata.store.repos import ledger as repo
    from moolakata.ui import imports

    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        made = {
            "VTI": repo.instrument(s, "VTI", "Vanguard Total Stock Market", "etf", "922908769"),
            "SCHD": repo.instrument(s, "SCHD", "Schwab US Dividend Equity", "etf", "808524797"),
            "Stable": repo.instrument(s, None, "Stable Value Fund", "mutual-fund"),
            "SOL": repo.instrument(s, "SOL", "Solana", "crypto"),
            # What a statement's position of no label saves for an account kept by snapshots
            # (`save_brokerage`): an instrument named by nothing.
            "XYZ": repo.instrument(s, "XYZ", "", "equity"),
            "OLD": repo.instrument(s, "OLD", "Old Fund", "etf"),
        }
        made["OLD"].mark_deleted(jane.id)
        ids = {k: v.id for k, v in made.items()}

    def found(symbol, cusip, label):
        with server.db.read(user=jane.id) as s:
            inst = imports._find_instrument(s, symbol, cusip, label)
            return inst and next(k for k, v in ids.items() if v == inst.id)

    assert found(None, "922908769", "") == "VTI", "by its CUSIP alone"
    assert found("SCHD", "922908769", "Schwab US Dividend Equity") == "VTI", "the CUSIP first"
    assert found("schd", "000000000", "Solana") == "SCHD", "then its symbol, in any case"
    assert found(None, None, "Stable Value Fund") == "Stable", "then a fund's name"
    assert found("SOL", None, "Solana") is None, "never a coin"
    assert found("ZZZZ", None, "") is None, "no name is no match by name"
    assert found("OLD", None, "Old Fund") is None, "never a deleted one"


def test_an_activity_line_of_a_statement_naming_no_period_is_never_dated_in_the_future():
    """S1.3.3.8.3, as S1.3.3.1 for banks: with no period, a line's year is taken from today as
    it would be from the period's end, so a line more than a month past today is last year's
    (#727)."""
    b = brokerage.parse(
        ["Activity", "08/15 Deposit 50.00", "Dec 20 Bank Interest 1.00", "01/05 Deposit 2.00"],
        dt.date(2027, 1, 13),
    )
    assert [a.date for a in b.activity] == [
        dt.date(2026, 8, 15),
        dt.date(2026, 12, 20),
        dt.date(2027, 1, 5),
    ]
