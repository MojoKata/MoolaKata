"""Statement import (requirements S1.3.3): the parser on the layouts most statements share."""

import datetime as dt
from decimal import Decimal

import pytest

from moolakata.importers import statements
from moolakata.importers.parsed import ReadError

TODAY = dt.date(2026, 10, 13)

UMB = """UMB Bank, n.a.
Free Checking
Statement Period: 09/01/26 - 09/30/26
Account Summary
Beginning Balance on 09/01/26 $5,710.50
Deposits and Other Credits 4,820.00
Withdrawals and Other Debits 4,410.00
Ending Balance on 09/30/26 $6,120.50
Deposits and Other Credits
09/15 ACME CORP PAYROLL 2,410.00
09/30 ACME CORP PAYROLL 2,410.00
Withdrawals and Other Debits
09/03 POS KROGER #412 142.18
09/10 ONLINE TRANSFER TO SAVINGS 1,000.00
09/22 DUKE ENERGY 188.40
Checks Paid
09/12 1043 3,079.42
Daily Balance
09/03 5,568.32
09/10 4,568.32
"""

SCHWAB = """Charles Schwab Bank
Schwab Bank Investor Checking
Statement Period: September 1-30, 2026
Beginning Balance $1,000.00
Ending Balance $1,207.82
Transaction Detail
Date Description Withdrawals Deposits Balance
09/03 Visa Purchase BLUE BOTTLE 42.18 957.82
09/15 Funds Transfer from Brokerage 500.00 1,457.82
09/20 ATM Fee Rebate 3.00 1,460.82
09/28 Bill Pay CITY POWER 253.00 1,207.82
"""

CARD = """Example Card Co
Opening/Closing Date 08/29/26 - 09/28/26
Previous Balance $1,203.11
Payments and Credits -$1,203.11
Purchases +$842.50
New Balance $842.50
Transactions
08/31 KROGER #412 142.18
09/05 PAYMENT THANK YOU -1,203.11
09/12 DELTA AIR 700.32
"""


COMBINED = """UMB Bank, n.a.
Statement Period: 09/01/26 - 09/30/26
Free Checking Account Number XXXXXX4821
Beginning Balance $1,000.00
Ending Balance $1,500.00
Deposits and Other Credits
09/15 ACME CORP PAYROLL 2,000.00
Withdrawals and Other Debits
09/20 ONLINE TRANSFER TO SAVINGS 1,500.00
UMB Bank, n.a.  Page 2 of 3
Account Number XXXXXX4821 (continued)
Daily Balance
09/15 3,000.00
Savings Account Number XXXXXX9030
Beginning Balance $10,000.00
Ending Balance $11,502.10
Deposits and Other Credits
09/20 ONLINE TRANSFER FROM CHECKING 1,500.00
09/30 INTEREST PAID 2.10
"""


def parse(text, **kw):
    return statements.parse(text.splitlines(), TODAY, **kw)


def test_a_umb_checking_statement_by_its_sections():
    st = parse(UMB)
    assert (st.periodStart, st.periodEnd) == (dt.date(2026, 9, 1), dt.date(2026, 9, 30))
    assert (st.opening, st.closing) == (Decimal("5710.50"), Decimal("6120.50"))
    assert [(r.date.day, r.amount) for r in st.rows] == [
        (15, Decimal("2410.00")),
        (30, Decimal("2410.00")),
        (3, Decimal("-142.18")),
        (10, Decimal("-1000.00")),
        (22, Decimal("-188.40")),
        (12, Decimal("-3079.42")),
    ]
    assert st.difference == 0, "the daily balances are not transactions"
    assert st.institution.startswith("UMB Bank")


def test_a_schwab_statement_by_its_running_balance():
    st = parse(SCHWAB)
    assert (st.periodStart, st.periodEnd) == (dt.date(2026, 9, 1), dt.date(2026, 9, 30))
    assert [r.amount for r in st.rows] == [
        Decimal("-42.18"),
        Decimal("500.00"),
        Decimal("3.00"),
        Decimal("-253.00"),
    ]
    assert all(r.confidence >= 97 for r in st.rows) and st.difference == 0


def test_a_card_statement_is_turned_to_the_accounts_side():
    st = parse(CARD, card=True)
    assert (st.opening, st.closing) == (Decimal("-1203.11"), Decimal("-842.50"))
    assert [r.amount for r in st.rows] == [
        Decimal("-142.18"),
        Decimal("1203.11"),
        Decimal("-700.32"),
    ]
    assert st.rows[0].date == dt.date(2026, 8, 31) and st.difference == 0


def test_a_cards_cr_and_dr_are_the_accounts_side_already():
    # A payment marked CR is money in, turned once, never twice.
    st = parse(
        CARD.replace("PAYMENT THANK YOU -1,203.11", "PAYMENT THANK YOU 1,203.11 CR"), card=True
    )
    assert [r.amount for r in st.rows] == [
        Decimal("-142.18"),
        Decimal("1203.11"),
        Decimal("-700.32"),
    ]
    assert st.difference == 0


def test_a_statement_that_does_not_add_up_says_by_how_much():
    st = parse(UMB.replace("09/22 DUKE ENERGY 188.40\n", ""))
    assert st.difference == Decimal("-188.40")


def test_the_layout_learned_is_applied_next_time():
    text = """Prairie Credit Union
Statement Period 10/01/26 - 10/31/26
Beginning Balance 100.00
Ending Balance 70.00
Money Movement
10/02 COFFEE 10.00
10/05 RENT 20.00
Fee Detail
10/05 SERVICE CHARGE WAIVED 5.00
"""
    first = parse(text)
    assert first.difference != 0
    # The person makes the first section money out and takes the waived fee out.
    kept = [
        statements.StatementRow(r.date, r.description, -abs(r.amount), section=r.section)
        for r in first.rows
        if not r.description.startswith("SERVICE")
    ]
    layout = statements.learn(None, kept, remember=["Service charge waived"])
    again = parse(text, layout=layout)
    # The fee asked to be ignored is shown, marked, and left out of the sum.
    assert [(r.amount, r.ignored) for r in again.rows] == [
        (Decimal("-10.00"), None),
        (Decimal("-20.00"), None),
        (Decimal("-5.00"), "service charge waived"),
    ]
    assert again.difference == 0
    assert statements.learn(layout, kept, forget=["service charge waived"])["skip"] == []


def test_a_line_left_out_teaches_no_skip():
    """A line is ignored next time only when the person asks (Remember…), never because they left it
    out, or because it was already in the account."""
    row = statements.StatementRow
    day = dt.date(2026, 9, 3)
    kept = [row(day, "DEBIT CARD PURCHASE KROGER 123", Decimal("-40.00"))]
    assert statements.learn(None, kept)["skip"] == []
    asked = statements.learn(None, kept, remember=["  Service  Charge waived "])
    assert asked["skip"] == ["service charge waived"]
    assert statements.learn(asked, kept, remember=["service charge waived"])["skip"] == [
        "service charge waived"
    ]


def test_a_layout_keeps_what_it_learned_and_takes_each_kept_sections_sign():
    """S1.3.3.4: what an institution's layout learned before is kept; each section a kept line
    is in takes that line's sign (money in for any amount above nothing, a cent's worth too),
    and a line in no section teaches none."""
    row = statements.StatementRow
    day = dt.date(2026, 9, 3)
    layout = {"signs": {"fees": -1, "deposits": -1}, "skip": ["service charge"]}
    kept = [
        row(day, "PAYROLL", Decimal("2410.00"), section="deposits"),
        row(day, "INTEREST", Decimal("0.50"), section="interest paid"),
        row(day, "GROCER", Decimal("-40.00"), section="withdrawals"),
        row(day, "TRANSFER", Decimal("5.00")),
    ]
    assert statements.learn(layout, kept) == {
        "signs": {"fees": -1, "deposits": 1, "interest paid": 1, "withdrawals": -1},
        "skip": ["service charge"],
    }


def test_a_kept_line_of_nothing_teaches_its_section_no_sign():
    """S1.3.3.4: a section's sign is the sign its kept lines had; a line of 0.00 has none, so it
    neither turns a section learned before nor teaches a new one (#718)."""
    row = statements.StatementRow
    day = dt.date(2026, 9, 3)
    kept = [
        row(day, "PAYROLL", Decimal("2410.00"), section="deposits"),
        row(day, "ADJUSTMENT", Decimal("0.00"), section="deposits"),
        row(day, "SERVICE CHARGE WAIVED", Decimal("0.00"), section="fees"),
        row(day, "ROUNDING", Decimal("0.00"), section="adjustments"),
    ]
    assert statements.learn({"signs": {"fees": -1}}, kept)["signs"] == {
        "fees": -1,
        "deposits": 1,
    }


def test_at_most_the_fifty_newest_lines_to_ignore_are_kept():
    """The lines to ignore (S1.3.3.4) are kept to the fifty asked for last; one more lets the
    oldest go."""
    skip = [f"line {i}" for i in range(50)]
    assert statements.ignoring(skip, [], []) == skip
    assert statements.ignoring(skip, ["Line 50"], []) == [*skip[1:], "line 50"]


# ---------- through the server ----------


def _import(c, account_id, data, name="statement.pdf", keep=False):
    from test_accounts import wait_job

    r = c.post(
        f"/ui/api/accounts/{account_id}/" + ("statements/keep" if keep else "imports"),
        files={"file": (name, data, "application/pdf")},
    )
    assert r.status_code == 202, r.text
    return wait_job(c, r.json())


def test_a_statement_is_checked_then_saved_once(server):
    from conftest import make_user, sign_in
    from test_accounts import new_account
    from test_reading import text_pdf

    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c, institution="UMB Bank")
    pdf = text_pdf(UMB.splitlines())
    job = _import(c, acct["id"], pdf)
    assert job["state"] == "done", job
    review = job["result"]
    assert review["needsReview"] and review["method"] == "text"
    assert len(review["rows"]) == 6 and review["opening"] == "5710.50"
    rows = [
        {"date": x["date"], "description": x["description"], "amount": x["amount"]}
        for x in review["rows"]
    ]
    body = {
        "periodStart": review["periodStart"],
        "periodEnd": review["periodEnd"],
        "opening": review["opening"],
        "closing": review["closing"],
        "rows": rows[:-1],
    }
    r = c.post(f"/ui/api/imports/{review['uploadId']}/statement", json=body)
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "acceptDifference"
    body["rows"] = rows
    r = c.post(f"/ui/api/imports/{review['uploadId']}/statement", json=body)
    assert r.status_code == 200, r.text
    done = r.json()["result"]
    assert done["added"] == 6
    # The statement is kept as a document on the account, its text searchable.
    rc = c.get(f"/ui/api/documents/{done['documentId']}").json()
    assert rc["links"][0]["accountId"] == acct["id"] and "PAYROLL" in rc["text"]
    # The balances are the account's anchors: the Reconcile tab checks them.
    rec = c.get(f"/ui/api/accounts/{acct['id']}/reconcile").json()
    assert [k["source"] for k in rec["checks"]].count("statement") == 2
    # The same statement again adds nothing.
    again = _import(c, acct["id"], pdf)["result"]
    assert all(x["present"] for x in again["rows"])
    r = c.post(
        f"/ui/api/imports/{again['uploadId']}/statement",
        json={**body, "rows": rows},
    )
    assert r.json()["result"]["added"] == 0


CARDS = """UMB Bank, n.a.
Free Checking
Statement Period: {start} - {end}
Beginning Balance on {start} $1,000.00
Ending Balance on {end} $895.00
Withdrawals and Other Debits
{m}/03 DEBIT CARD PURCHASE {first} 60.00
{m}/04 DEBIT CARD PURCHASE KROGER 123 40.00
{m}/05 SERVICE CHARGE WAIVED 5.00
"""


def test_correcting_a_line_then_importing_the_next_statement_keeps_its_lines(server):
    """S1.3.3.3, S1.3.3.4, end to end: the person renames one line, leaves the waived fee out and
    asks to ignore lines like it; the next statement from the bank keeps every card purchase and
    shows the fee, ignored, left out."""
    from conftest import make_user, sign_in
    from test_accounts import new_account
    from test_reading import text_pdf

    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c, institution="UMB Bank")
    sep = CARDS.format(start="09/01/26", end="09/30/26", m="09", first="AMAZN MKTP")
    review = _import(c, acct["id"], text_pdf(sep.splitlines()))["result"]
    assert [x["description"] for x in review["rows"]] == [
        "DEBIT CARD PURCHASE AMAZN MKTP",
        "DEBIT CARD PURCHASE KROGER 123",
        "SERVICE CHARGE WAIVED",
    ]
    rows = [
        {"date": x["date"], "description": x["description"], "amount": x["amount"], "line": i}
        for i, x in enumerate(review["rows"])
    ]
    rows[0]["description"] = "Amazon"
    rows[2]["include"] = False
    body = {
        **_body(review),
        "rows": rows,
        "acceptDifference": True,
        "remember": ["service charge waived"],
    }
    r = c.post(f"/ui/api/imports/{review['uploadId']}/statement", json=body)
    assert r.status_code == 200, r.text
    oct_ = CARDS.format(start="10/01/26", end="10/31/26", m="10", first="TARGET 0042")
    nxt = _import(c, acct["id"], text_pdf(oct_.splitlines()))["result"]
    assert [(x["description"], x["ignored"]) for x in nxt["rows"]] == [
        ("DEBIT CARD PURCHASE TARGET 0042", None),
        ("DEBIT CARD PURCHASE KROGER 123", None),
        ("SERVICE CHARGE WAIVED", "service charge waived"),
    ]
    # Profile lists it, and it can be taken back.
    listed = c.get("/ui/api/statement-layouts/ignored").json()["items"]
    assert listed == [{"institution": "UMB Bank", "kind": "bank", "start": "service charge waived"}]
    assert c.post("/ui/api/statement-layouts/ignored/forget", json=listed[0]).status_code == 204
    assert c.get("/ui/api/statement-layouts/ignored").json()["items"] == []


def test_statement_reading_can_be_off(server, admin_client):
    from conftest import make_user, sign_in
    from edits import save_settings
    from test_accounts import new_account
    from test_reading import text_pdf

    assert save_settings(admin_client, {"readStatements": False}).status_code == 200
    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    r = c.post(
        f"/ui/api/accounts/{acct['id']}/imports",
        files={"file": ("s.pdf", text_pdf(UMB.splitlines()), "application/pdf")},
    )
    assert r.status_code == 415 and r.json()["code"] == "statements-off"


def test_a_statement_of_two_accounts_splits_where_each_begins():
    lines = COMBINED.splitlines()
    parts = statements.split(lines)
    assert [p.last4 for p in parts] == ["4821", "9030"]
    assert "Page 2 of 3" in "\n".join(parts[0].lines), "a repeated header stays in its part"
    whole = statements._period(lines)
    checking = statements.parse(parts[0].lines, TODAY, period=whole)
    savings = statements.parse(parts[1].lines, TODAY, period=whole)
    assert (checking.opening, checking.closing, checking.difference) == (
        Decimal("1000.00"),
        Decimal("1500.00"),
        0,
    )
    assert savings.periodEnd == dt.date(2026, 9, 30), "the period from the top of the whole"
    assert [r.amount for r in savings.rows] == [Decimal("1500.00"), Decimal("2.10")]
    assert savings.difference == 0
    assert statements.split(UMB.splitlines()) == [], "one account, no header: no parts"
    # An account's header again after another's: its lines go back to its own part.
    back = statements.split(
        [
            "Checking Account Number XXXX4821",
            "a",
            "Savings Account Number XXXX9030",
            "b",
            "Account Number XXXX4821 (continued)",
            "c",
        ]
    )
    assert [(p.last4, p.lines[1:]) for p in back] == [
        ("4821", ["a", "Account Number XXXX4821 (continued)", "c"]),
        ("9030", ["b"]),
    ]


def test_a_kept_statement_is_named_by_its_period():
    start, end, inst = statements.period_and_institution(UMB.splitlines())
    assert statements.name(inst, start, end) == "UMB Bank, n.a. statement, Sep 1 – Sep 30, 2026"
    assert statements.name(None, None, None) == "Statement"


def _body(p: dict, **kw) -> dict:
    return {
        "periodStart": p["periodStart"],
        "periodEnd": p["periodEnd"],
        "opening": p["opening"],
        "closing": p["closing"],
        "rows": [
            {"date": x["date"], "description": x["description"], "amount": x["amount"]}
            for x in p["rows"]
        ],
        **kw,
    }


def test_a_combined_statement_is_saved_once_each_part_is_saved_or_left_out(server):
    from conftest import make_user, sign_in
    from test_accounts import new_account
    from test_reading import text_pdf

    make_user(server, "jane")
    c = sign_in(server, "jane")
    checking = new_account(c, name="Free Checking", institution="UMB Bank", mask="4821")
    savings = new_account(c, name="Savings", type="savings", institution="UMB Bank", mask="1111")
    review = _import(c, checking["id"], text_pdf(COMBINED.splitlines()))["result"]
    parts = review["parts"]
    assert [p["last4"] for p in parts] == ["4821", "9030"]
    assert parts[0]["accountId"] == checking["id"]
    assert parts[1]["accountId"] is None, "no account ends in 9030: the person chooses"
    assert savings["id"] in {x["id"] for x in parts[1]["candidates"]}
    url = f"/ui/api/imports/{review['uploadId']}/statement"
    r = c.post(url, json=_body(parts[0], part=0, accountId=checking["id"]))
    assert r.json()["result"] == {"part": 0, "remaining": [1]}
    assert c.get(f"/ui/api/accounts/{checking['id']}/imports").json()["items"] == [], (
        "nothing is saved until every part is decided"
    )
    r = c.post(url, json=_body(parts[1], part=1))
    assert r.json()["errors"][0]["field"] == "accountId"
    r = c.post(url, json=_body(parts[1], part=1, accountId=savings["id"]))
    assert r.status_code == 200, r.text
    done = r.json()["result"]
    assert [(p["part"], p["added"]) for p in done["parts"]] == [(0, 2), (1, 2)]
    rc = c.get(f"/ui/api/documents/{done['documentId']}").json()
    assert {x["accountId"] for x in rc["links"]} == {checking["id"], savings["id"]}, (
        "the PDF is kept once, on each account it filled"
    )
    assert rc["payee"] == "UMB Bank statement, Sep 1 – Sep 30, 2026"


def test_a_statement_kept_without_reading_counts_as_arrived(server):
    from conftest import make_user, sign_in
    from test_accounts import new_account
    from test_reading import text_pdf

    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c, institution="UMB Bank", keptBy=["file"])
    pdf = text_pdf(UMB.splitlines())
    job = _import(c, acct["id"], pdf, keep=True)
    found = job["result"]
    assert (found["periodStart"], found["periodEnd"]) == ("2026-09-01", "2026-09-30")
    url = f"/ui/api/imports/{found['uploadId']}/keep"
    r = c.post(url, json={"periodStart": "2026-09-01", "periodEnd": "2026-09-30"})
    assert r.status_code == 200, r.text
    kept = r.json()["result"]
    rows = c.get(f"/ui/api/accounts/{acct['id']}/imports").json()["items"]
    assert [(x["format"], x["coveredTo"], x["added"]) for x in rows] == [("kept", "2026-09-30", 0)]
    assert c.get(f"/ui/api/transactions?account={acct['id']}").json()["items"] == []
    rc = c.get(f"/ui/api/documents/{kept['documentId']}").json()
    assert rc["payee"] == "UMB Bank statement, Sep 1 – Sep 30, 2026"
    # Kept twice is refused.
    again = _import(c, acct["id"], pdf, keep=True)["result"]
    r = c.post(
        f"/ui/api/imports/{again['uploadId']}/keep",
        json={"periodStart": "2026-09-01", "periodEnd": "2026-09-30"},
    )
    assert r.json()["code"] == "statement-kept-already"


def test_a_statement_a_write_sharer_keeps_is_the_accounts_owners(server):
    """S9.6: a statement kept on an account is its owner's, the importer named as who attached
    it; seen by whoever reads the account, and gone with a share that ends."""
    from conftest import make_user, sign_in
    from edits import detach, drop, share
    from sqlalchemy import select
    from test_accounts import new_account
    from test_reading import text_pdf

    from moolakata.store.entities.documents import DocumentLink

    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    acct = new_account(jane, institution="UMB Bank")
    people = jane.get(f"/ui/api/shares/account/{acct['id']}").json()["users"]
    ids = {u["displayName"]: u["id"] for u in people}
    assert share(jane, "account", acct["id"], users={ids["John"]: "write"}).status_code == 200
    found = _import(john, acct["id"], text_pdf(UMB.splitlines()), keep=True)["result"]
    r = john.post(
        f"/ui/api/imports/{found['uploadId']}/keep",
        json={"periodStart": "2026-09-01", "periodEnd": "2026-09-30"},
    )
    assert r.status_code == 200, r.text
    rid = r.json()["result"]["documentId"]
    mine = jane.get(f"/ui/api/documents/{rid}").json()
    assert mine["access"]["mine"] and mine["ownerName"] == "Jane"
    with server.db.read(unscoped="test") as s:
        [ln] = s.scalars(select(DocumentLink).where(DocumentLink.documentId == rid)).all()
        assert ln.linkedById == ids["John"], "the importer is named as who attached it"
    held = john.get(f"/ui/api/documents/{rid}").json()["access"]
    assert held["writable"] and not held["mine"]
    # The share ended, the statement goes with it.
    assert share(jane, "account", acct["id"], users={ids["John"]: "none"}).status_code == 200
    assert john.get(f"/ui/api/documents/{rid}").status_code == 404
    assert rid not in {x["id"] for x in john.get("/ui/api/documents").json()["items"]}
    # Its owner deletes it, once it is taken off the account.
    assert detach(jane, rid, acct["id"]).status_code == 200
    assert drop(jane, "Docmt", f"/ui/api/documents/{rid}").status_code == 200
    assert jane.get(f"/ui/api/documents/{rid}").status_code == 404


# ---------- the parser's edges ----------


def test_a_line_dated_by_its_months_name_and_one_whose_day_isnt_a_day():
    """S1.3.3.1: a line led by `Sep 3` or `09/03/26` is a transaction; one led by a word that
    isn't a month, or by a day that doesn't exist (`02/30`), is no line."""
    st = parse(
        "Statement Period: 09/01/26 - 09/30/26\n"
        "Beginning Balance $100.00\n"
        "Deposits\n"
        "\n"
        "Sep 3 PAYROLL 50.00\n"
        "09/04/26 REFUND 5.00\n"
        "Tuesday 5 NOT A LINE 7.00\n"
        "02/30 NO SUCH DAY 9.00\n"
        "Ending Balance $155.00"
    )
    assert [(r.date, r.amount) for r in st.rows] == [
        (dt.date(2026, 9, 3), Decimal("50.00")),
        (dt.date(2026, 9, 4), Decimal("5.00")),
    ]
    assert st.difference == 0


def test_a_statement_without_its_balances_has_no_difference():
    st = parse("09/03 COFFEE 4.50-")
    assert (st.opening, st.closing, st.difference) == (None, None, None)
    assert (st.periodStart, st.periodEnd) == (dt.date(2026, 9, 3), dt.date(2026, 9, 3))


def test_a_running_balance_gives_the_sign_only_when_it_moves_by_the_amount():
    """S1.3.3.1: with no opening balance the first line's balance is the start; a balance that
    moves by the line's amount gives its sign; one that doesn't leaves the line to its section,
    and a balance label without an amount is passed for the next one."""
    st = parse(
        "Beginning Balance (see page 2)\n"
        "Withdrawals\n"
        "09/02 GROCER 40.00 960.00\n"
        "09/03 REFUND 10.00 970.00\n"
        "09/04 MISPRINT 5.00 900.00\n"
        "Ending Balance $900.00"
    )
    assert st.opening is None and st.closing == Decimal("900.00")
    assert [(r.amount, r.confidence) for r in st.rows] == [
        (Decimal("-40.00"), 88),
        (Decimal("10.00"), 97),
        (Decimal("-5.00"), 88),
    ]


def test_a_period_written_with_months_names_and_one_that_isnt_a_period():
    """`September 1, 2026 - September 30, 2026` is a period; a range whose end isn't a day,
    and dates that aren't, are none."""
    st = parse("Statement Period: September 1, 2026 - September 30, 2026")
    assert (st.periodStart, st.periodEnd) == (dt.date(2026, 9, 1), dt.date(2026, 9, 30))
    # A label without a colon: the word before a date never swallows it.
    for line in ("For the period 09/01/2026 to 09/30/2026", "Statement period 09/01/26 - 09/30/26"):
        assert statements._period([line]) == (dt.date(2026, 9, 1), dt.date(2026, 9, 30)), line
    assert statements._period(["Statement Period: Feb 1 - Feb 30, 2026"]) == (None, None)
    assert statements._period(["Statement Period: 13/45/2026 - 14/50/2026"]) == (None, None)
    assert statements._period(["Billing period: Foo 1 - Bar 9, 2026"]) == (None, None)


def test_a_period_across_new_year_starts_in_the_year_before_and_needs_both_months():
    """`Dec 1 - Jan 5, 2026` starts in 2025; a range with one month's name that isn't a month
    is no period."""
    assert statements._period(["Statement Period: Dec 1 - Jan 5, 2026"]) == (
        dt.date(2025, 12, 1),
        dt.date(2026, 1, 5),
    )
    assert statements._period(["Billing period: Sep 1 - Foo 30, 2026"]) == (None, None)
    assert statements._period(["Billing period: Foo 1 - Sep 30, 2026"]) == (None, None)


def test_a_period_is_read_from_the_first_forty_lines_only():
    """The period is near the top: a label past the fortieth line is some other date."""
    lines = ["x"] * 39 + ["Statement Period: 09/01/26 - 09/30/26"]
    assert statements._period(lines) == (dt.date(2026, 9, 1), dt.date(2026, 9, 30))
    assert statements._period(["x", *lines]) == (None, None)


def test_dates_in_a_line_are_read_from_its_first_character_and_past_one_that_isnt_a_day():
    assert statements._dates_in("12/01/25 through 01/05/26") == [
        dt.date(2025, 12, 1),
        dt.date(2026, 1, 5),
    ]
    assert statements._dates_in("13/45/26 - 09/30/26") == [dt.date(2026, 9, 30)]


def test_a_lines_year_is_its_periods_up_to_a_month_past_its_end_else_the_year_before():
    """A December line on a January statement is the year before; a line a month past the
    period's end (a statement printed late) is still the period's year."""
    end = dt.date(2026, 9, 30)
    assert statements._year_for(9, end) == 2026
    assert statements._year_for(10, end) == 2026
    assert statements._year_for(11, end) == 2025


def test_a_lines_date_takes_its_year_from_the_period_the_text_or_today():
    """S1.3.3.1: a line's month's name or `mm/dd` takes the period's year (the year before
    for December on a January statement); a two-digit year is the 2000s, a four-digit one as
    written; with no period, today's year. A month's name may end in its dot."""
    st = parse(
        "Statement Period: Jan. 1 - Jan. 31, 2026\n"
        "Deposits\n"
        "Dec 30 PAYROLL 50.00\n"
        "12/31 BONUS 1.00\n"
        "Jan. 2 REFUND 5.00\n"
        "01/03/26 REBATE 2.00\n"
        "01/04/2026 INTEREST PAID 3.00"
    )
    assert (st.periodStart, st.periodEnd) == (dt.date(2026, 1, 1), dt.date(2026, 1, 31))
    assert [r.date for r in st.rows] == [
        dt.date(2025, 12, 30),
        dt.date(2025, 12, 31),
        dt.date(2026, 1, 2),
        dt.date(2026, 1, 3),
        dt.date(2026, 1, 4),
    ]
    assert [r.date for r in parse("Deposits\nSep 3 PAYROLL 50.00").rows] == [dt.date(2026, 9, 3)]


def test_a_year_is_written_in_two_figures_or_four_never_three():
    """S1.3.3.1: a date's year is two figures (the 2000s) or four; three are no year, so a line
    of `09/04/100` is dated by its month and day alone, and a period's `09/01/100` is no date."""
    st = parse("Deposits\n09/04/100 PAYROLL 50.00\n09/05/0026 BONUS 1.00\n09/06/26 REBATE 2.00")
    assert [r.date for r in st.rows] == [
        dt.date(2026, 9, 4),
        dt.date(26, 9, 5),
        dt.date(2026, 9, 6),
    ]
    assert statements._dates_in("from 09/01/100 to 09/30/26 and 10/01/0026") == [
        dt.date(2026, 9, 30),
        dt.date(26, 10, 1),
    ]


def test_a_line_of_a_statement_naming_no_period_is_never_dated_in_the_future():
    """S1.3.3.1: a statement holds what has happened. With no period to take the year from, a
    line's month and day take it from today as they would from the period's end: a month past
    the next one is the year before (a December or an August line read in January is last
    year's), as a document's date is read never in the future (S9.8.2.5.2) (#727)."""
    st = statements.parse(
        ["Deposits", "08/15 PAYROLL 50.00", "Dec 20 REFUND 5.00", "01/05 BONUS 1.00"],
        dt.date(2027, 1, 13),
    )
    assert [r.date for r in st.rows] == [
        dt.date(2026, 8, 15),
        dt.date(2026, 12, 20),
        dt.date(2027, 1, 5),
    ]
    assert (st.periodStart, st.periodEnd) == (dt.date(2026, 8, 15), dt.date(2027, 1, 5))


def test_a_card_statements_running_balance_is_turned_to_the_accounts_side():
    st = parse(
        "Previous Balance $100.00\n09/03 GROCER 40.00 140.00\nNew Balance $140.00", card=True
    )
    [r] = st.rows
    assert (r.amount, r.balance) == (Decimal("-40.00"), Decimal("-140.00"))
    assert (st.opening, st.closing) == (Decimal("-100.00"), Decimal("-140.00"))


def test_a_kept_statement_is_named_by_the_dates_it_holds_and_across_years():
    lines = ["UMB Bank, n.a.", "Activity from 12/01/25 through 01/05/26"]
    start, end, _ = statements.period_and_institution(lines)
    assert (start, end) == (dt.date(2025, 12, 1), dt.date(2026, 1, 5))
    assert statements.name("UMB", start, end) == "UMB statement, Dec 1, 2025 – Jan 5, 2026"
    assert statements.period_and_institution(["Activity on 12/01/25"])[:2] == (None, None)


def test_an_amount_with_no_digits_is_none():
    assert statements.parse_amount("$.") is None
    assert statements.parse_amount("12.00 CR") == Decimal("12.00")
    assert statements.parse_amount("12.00 DR") == Decimal("-12.00")


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("(1,234.50)", Decimal("-1234.50")),
        ("1,234.50-", Decimal("-1234.50")),
        ("-12.00", Decimal("-12.00")),
        ("12.00", Decimal("12.00")),
        ("12.00 cr", Decimal("12.00")),
        ("12.00 dr", Decimal("-12.00")),
    ],
)
def test_an_amounts_sign_is_read_from_brackets_a_minus_either_side_cr_or_dr(text, amount):
    """Brackets or a minus before or after make an amount negative, DR makes it a debit, and
    CR makes it a credit; the letters in either case."""
    assert statements.parse_amount(text) == amount


@pytest.mark.parametrize("text", ["-12.00 CR", "(12.00) cr"])
def test_an_amount_signed_both_ways_is_refused(text):
    """R3.11: an amount with both a minus (or brackets) and CR says two signs, and neither is
    read over the other: it is refused."""
    with pytest.raises(ReadError) as refused:
        statements.parse_amount(text)
    assert str(refused.value) == f"{text} must have a minus or CR, not both."


def test_a_statement_with_an_amount_signed_both_ways_is_refused_naming_its_line():
    """R3.11: a line or a balance whose amount has both a minus and CR refuses the statement,
    naming the line, for the person to correct the file or keep it as it is."""
    with pytest.raises(ReadError) as refused:
        parse("Deposits\n09/03 PAYROLL 50.00\n09/05 RETURN -2.00 CR")
    assert str(refused.value) == (
        "The line “09/05 RETURN -2.00 CR” cannot be read: -2.00 CR must have a minus or CR, not "
        "both."
    )
    with pytest.raises(ReadError) as refused:
        parse("Beginning Balance -100.00 CR\n09/03 PAYROLL 50.00")
    assert str(refused.value) == (
        "The line “Beginning Balance -100.00 CR” cannot be read: -100.00 CR must have a minus or "
        "CR, not both."
    )


def test_a_refused_lines_words_are_its_first_80_characters():
    """R3.11: the line a refused amount is on is named by its first 80 characters, trimmed, so
    a long line still fits the message."""
    line = "09/05 RETURN OF GOODS " + "X" * 58 + " -2.00 CR"
    with pytest.raises(ReadError) as refused:
        parse(f"Deposits\n  {line}  ")
    assert str(refused.value) == (
        f"The line “{line[:80]}” cannot be read: -2.00 CR must have a minus or CR, not both."
    )


def test_a_balance_lines_balance_is_its_last_amount():
    """S1.3.3.1: a balance line's balance is the amount at its end, after any other it names."""
    st = parse(
        "Beginning Balance after 12.00 interest $1,000.00\n"
        "Ending Balance with 3.50 in fees 1,050.00\n"
        "Deposits\n"
        "09/03 PAYROLL 50.00"
    )
    assert (st.opening, st.closing) == (Decimal("1000.00"), Decimal("1050.00"))


@pytest.mark.parametrize(
    ("text", "explicit"),
    [
        ("(12.00)", True),
        ("-12.00", True),
        ("+12.00", True),
        ("12.00-", True),
        ("12.00 cr", True),
        ("12.00 DR", True),
        (" 12.00 dr ", True),
        ("12.00", False),
        ("$1,234.50", False),
    ],
)
def test_an_amount_says_its_own_sign_by_brackets_a_sign_either_side_cr_or_dr(text, explicit):
    """An amount written with its sign is taken as the statement wrote it; one without is
    signed by its section or its words instead."""
    assert statements._explicit(text) is explicit


def _rows(st):
    return [(r.amount, r.confidence, r.section, r.owedSide) for r in st.rows]


def test_a_heading_is_a_short_line_with_no_date_and_no_amount():
    """A total with an amount (`Total checks 3.00`) changes no section, nor does a line of
    sixty characters or more; one of fifty-nine is a heading."""
    st = parse(
        "Deposits\n"
        "09/02 PAYROLL 5.00\n"
        "Total checks 3.00\n"
        "09/03 PAYROLL 5.00\n"
        f"{'Withdrawals ' + 'x' * 48}\n"
        "09/04 PAYROLL 5.00\n"
        f"{'Withdrawals ' + 'x' * 47}\n"
        "09/05 GROCER 5.00"
    )
    assert [r.amount for r in st.rows] == [Decimal("5.00")] * 3 + [Decimal("-5.00")]
    assert [r.section for r in st.rows] == ["deposits"] * 3 + ["withdrawals " + "x" * 47]


def test_dated_balance_lines_and_a_day_that_isnt_are_passed_and_the_lines_after_read():
    """S1.3.3.1: a dated opening or closing balance is a balance, not a transaction; it and a
    line whose day doesn't exist are passed, and the lines after them are still read."""
    st = parse(
        "Deposits\n"
        "09/01 Beginning Balance 100.00\n"
        "09/02 PAYROLL 50.00\n"
        "02/30 NO SUCH DAY 9.00\n"
        "09/03 REFUND 5.00\n"
        "09/30 Ending Balance 155.00"
    )
    assert [(r.date.day, r.amount) for r in st.rows] == [
        (2, Decimal("50.00")),
        (3, Decimal("5.00")),
    ]
    assert (st.opening, st.closing, st.difference) == (Decimal("100.00"), Decimal("155.00"), 0)


def test_a_lines_description_is_its_text_before_the_amount_trimmed_and_cut_at_200():
    """Spaces, dots and stars around the description go, runs of spaces become one, and a
    description is cut at 200 characters."""
    st = parse(f"09/03 *XBOX   LIVE .. 4.50\n09/04 {'A' * 250} 4.50")
    assert [r.description for r in st.rows] == ["XBOX LIVE", "A" * 200]


def test_a_line_whose_only_amount_runs_into_its_date_is_still_read():
    """An amount whose digits start inside the date (`09-03.50`, as a scan may read it) leaves
    nothing after the date to stand before it: the text after the date is the description."""
    [r] = parse("Withdrawals\n09-03.50").rows
    assert (r.date, r.description, r.amount) == (dt.date(2026, 9, 3), ".50", Decimal("-3.50"))


def test_a_line_of_three_amounts_is_signed_by_its_second_last_and_its_last_is_the_balance():
    """Of a line's amounts the last is the running balance and the one before it the line's
    amount: its own sign is read from that one, never from the first."""
    st = parse("Withdrawals\n09/03 GROCER 3.00 (42.18) 957.82\n09/04 STORE (3.00) 42.18 900.00")
    assert [(r.amount, r.balance, r.confidence) for r in st.rows] == [
        (Decimal("-42.18"), Decimal("957.82"), 92),
        (Decimal("-42.18"), Decimal("900.00"), 88),
    ]


def test_a_lines_sign_and_how_sure_it_is_come_from_its_own_sign_else_its_words():
    """S1.3.3.1: with no running balance and no section, an amount written with its sign is
    taken as written (92), else words like *Direct Dep* make it money in and anything else
    money out (60). A line before any heading is in no section."""
    st = parse(
        "09/03 DIRECT DEP ACME 50.00\n09/04 GROCER 40.00\n09/05 RETURN 2.00 CR\n09/06 COFFEE 4.50-"
    )
    assert _rows(st) == [
        (Decimal("50.00"), 60, None, False),
        (Decimal("-40.00"), 60, None, False),
        (Decimal("2.00"), 92, None, False),
        (Decimal("-4.50"), 92, None, True),
    ]


def test_a_cards_section_and_dr_are_the_accounts_side_and_no_balances_stay_none():
    """A card statement's line signed by its section (a purchase) or by DR is the account's
    side already, never turned; a card statement without its balances has none."""
    st = parse("Purchases\n09/03 GROCER 40.00\n09/04 STORE 10.00 DR", card=True)
    assert _rows(st) == [
        (Decimal("-40.00"), 88, "purchases", False),
        (Decimal("-10.00"), 92, "purchases", False),
    ]
    assert (st.opening, st.closing, st.difference) == (None, None, None)


def test_a_lines_cr_or_dr_signs_it_in_either_case():
    """S1.3.3.1: a line's own sign comes before its section's, and CR or DR is read in either
    case, as `parse_amount` and `_explicit` read it (a scan may give either) (#717)."""
    st = parse(
        "Deposits\n09/03 FEE 10.00 DR\n09/04 FEE 10.00 dr\n"
        "Withdrawals\n09/05 RETURN 2.00 CR\n09/06 RETURN 2.00 cr"
    )
    assert _rows(st) == [
        (Decimal("-10.00"), 92, "deposits", False),
        (Decimal("-10.00"), 92, "deposits", False),
        (Decimal("2.00"), 92, "withdrawals", False),
        (Decimal("2.00"), 92, "withdrawals", False),
    ]


def test_an_institution_is_named_in_the_first_eight_lines_and_cut_at_80():
    lines = ["x"] * 7 + ["  First Bank of Somewhere  "]
    assert statements._institution(lines) == "First Bank of Somewhere"
    assert statements._institution(["x", *lines]) is None
    assert statements._institution([f"First Bank {'y' * 100}"]) == f"First Bank {'y' * 69}"


def test_a_parts_header_is_the_line_naming_it_trimmed_and_cut_at_120():
    long = f"Checking Account Number XXXX4821 {'z' * 120}"
    parts = statements.split(["  Savings Account Number XXXX9030  ", "a", long, "b"])
    assert [p.header for p in parts] == ["Savings Account Number XXXX9030", long[:120]]


def test_a_statement_kept_unread_is_dated_from_its_first_sixty_lines():
    """S1.3.3.6: without a labeled period, the dates in the first sixty lines name it."""
    lines = ["Activity on 09/01/26", *["x"] * 58, "Activity on 09/30/26"]
    assert statements.period_and_institution(lines)[:2] == (
        dt.date(2026, 9, 1),
        dt.date(2026, 9, 30),
    )
    assert statements.period_and_institution(["x", *lines])[:2] == (None, None)


def test_a_statements_name_has_its_period_only_with_both_ends():
    day = dt.date(2026, 9, 1)
    assert statements.name("UMB", day, None) == "UMB statement"
    assert statements.name("UMB", None, day) == "UMB statement"


# ---------- a write sharer's import (S1.3.3, S9.6) ----------


def _shared(server, allow="write", owner="jane", sharer="john", **account):
    """`owner`'s new account shared with `sharer` at `allow`: their clients, the account, and
    each one's user id by name."""
    from conftest import make_user, sign_in
    from edits import share
    from test_accounts import new_account

    ids = {name: make_user(server, name).id for name in (owner, sharer)}
    mine, theirs = sign_in(server, owner), sign_in(server, sharer)
    acct = new_account(mine, **account)
    them = ids[sharer]
    assert share(mine, "account", acct["id"], users={them: allow}).status_code == 200
    return mine, theirs, acct, ids


def _layouts(server) -> dict:
    from sqlalchemy import select

    from moolakata.store.entities.accounts import StatementLayout

    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(StatementLayout).where(StatementLayout.deleted.is_(False)))
        return {(x.ownerId, x.institution): x.layout for x in rows}


def test_a_write_sharer_saves_a_read_statement_and_teaches_the_owners_layout(server):
    """S1.3.3.4: what an import learns of an institution is the account owner's, taught by
    whoever imports into the owner's accounts; the statement is the owner's (S9.6). A read
    sharer imports nothing."""
    from test_reading import text_pdf

    jane, john, acct, ids = _shared(server, institution="UMB Bank")
    review = _import(john, acct["id"], text_pdf(UMB.splitlines()))["result"]
    body = _body(review, remember=["Online transfer"])
    r = john.post(f"/ui/api/imports/{review['uploadId']}/statement", json=body)
    assert r.status_code == 200, r.text
    learned = _layouts(server)
    assert list(learned) == [(ids["jane"], "UMB Bank")]
    assert "online transfer" in learned[(ids["jane"], "UMB Bank")]
    rc = jane.get(f"/ui/api/documents/{r.json()['result']['documentId']}").json()
    assert rc["access"]["mine"], "the statement is the owner's"
    # Jane's next statement reads with what John taught.
    again = _import(jane, acct["id"], text_pdf(UMB.splitlines()))["result"]
    assert any(x.get("ignored") for x in again["rows"])


def test_a_read_sharer_imports_nothing(server):
    from test_reading import text_pdf

    _, john, acct, _ = _shared(server, allow="read", institution="UMB Bank")
    r = john.post(
        f"/ui/api/accounts/{acct['id']}/imports",
        files={"file": ("s.pdf", text_pdf(UMB.splitlines()), "application/pdf")},
    )
    assert r.status_code in (403, 404) and _layouts(server) == {}


def test_a_statement_of_two_owners_accounts_is_kept_once_per_owner(server):
    """S9.6: a combined statement filling Jane's checking and John's savings, which John shares
    with her at write, is kept as Jane's document on her account and John's on his, each linked
    by Jane, who imported it."""
    from sqlalchemy import select
    from test_accounts import new_account
    from test_reading import text_pdf

    from moolakata.store.entities.documents import Document, DocumentLink

    _, jane, savings, ids = _shared(
        server,
        owner="john",
        sharer="jane",
        name="Savings",
        type="savings",
        institution="UMB Bank",
        mask="9030",
    )
    checking = new_account(jane, name="Free Checking", institution="UMB Bank", mask="4821")
    review = _import(jane, checking["id"], text_pdf(COMBINED.splitlines()))["result"]
    parts = review["parts"]
    assert parts[1]["accountId"] == savings["id"], "his account, which she may write, by its number"
    url = f"/ui/api/imports/{review['uploadId']}/statement"
    r = jane.post(url, json=_body(parts[0], part=0, accountId=checking["id"]))
    assert r.status_code == 200, r.text
    r = jane.post(url, json=_body(parts[1], part=1, accountId=savings["id"]))
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        kept = {
            r.ownerId: {(ln.itemId, ln.linkedById) for ln in s.scalars(
                select(DocumentLink).where(DocumentLink.documentId == r.id))}
            for r in s.scalars(select(Document))
        }  # fmt: skip
    assert kept == {
        ids["jane"]: {(checking["id"], ids["jane"])},
        ids["john"]: {(savings["id"], ids["jane"])},
    }
    rid = r.json()["result"]["documentId"]
    assert jane.get(f"/ui/api/documents/{rid}").json()["access"]["mine"], "hers is answered"


MORTGAGE = """Rocket Mortgage
Statement Period: 12/01/25 - 01/31/26
Beginning Balance $300,000.00
Payments
12/15 PAYMENT THANK YOU 500.00
01/05 PAYMENT THANK YOU 1,798.65
Ending Balance $297,701.35
"""


def test_a_loans_statement_names_its_start_and_keeps_the_lines_before_it(server):
    """S1.9.3: a loan's statement is read with the loan's start, so the check shows a line
    dated before it as one that will be left out; saving adds the rest and keeps it."""
    from conftest import make_user, sign_in
    from edits import saved, terms
    from test_accounts import new_account
    from test_reading import text_pdf

    make_user(server, "jane")
    c = sign_in(server, "jane")
    loan = new_account(c, name="Home", type="mortgage", institution="Rocket Mortgage")
    saved(terms(c, loan["id"], principal="300000", startDate="2026-01-01", termMonths=360,
                rate="6"))  # fmt: skip
    review = _import(c, loan["id"], text_pdf(MORTGAGE.splitlines()))["result"]
    assert review["loanStart"] == "2026-01-01"
    assert [x["date"] for x in review["rows"]] == ["2025-12-15", "2026-01-05"]
    r = c.post(
        f"/ui/api/imports/{review['uploadId']}/statement",
        json=_body(review, acceptDifference=True),
    )
    assert r.status_code == 200, r.text
    done = r.json()["result"]
    assert done["added"] == 1 and [x["date"] for x in done["leftOutLines"]] == ["2025-12-15"]
    acct = new_account(c, name="Checking", institution="UMB Bank")
    plain = _import(c, acct["id"], text_pdf(UMB.splitlines()))["result"]
    assert plain["loanStart"] is None, "no loan, no start"
