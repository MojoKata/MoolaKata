"""What the accounts await and the deposits offered to pay it back (requirements S2.9): every
live mark of the accounts asked with what its live pairings paid, and a deposit offered only
while it is money in, not a transfer or a trade's, within 90 days after the spending, with
some of it not yet pairing other spending."""

import datetime as dt
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import make, remove
from test_accounts import add, new_account
from test_budgets import cats

from moolakata import clock, reimbursements
from moolakata import words as msg
from moolakata.reimbursements import Awaiting

T0 = dt.datetime(2026, 10, 24, 15, 0, tzinfo=dt.UTC)
D = Decimal


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def pair(c, spending, payback, amount, part=None):
    r = make(c, "Rmbrs", spendingId=spending["id"], splitId=part and part["id"],
             paybackId=payback["id"], amount=amount)  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json()


def split_txn(c, account, day, amount, parts, **kw):
    r = make(c, "Txn", accountId=account, date=day, amount=amount, splits=parts, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_marks_are_each_live_mark_of_the_accounts_asked_with_what_live_pairings_paid(
    server, frozen
):
    """S2.9: every live mark in the accounts asked, a whole transaction's or a part's, each
    with its own spending, payee, category and who owes it, and the sum its live pairings paid
    back; none of another account, of a deleted transaction or of a deleted part. Oldest first,
    a transaction's parts by their ids, whichever order the database gives the rows in (it
    promises none: SQLite's `reverse_unordered_selects` turns it round)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c)["id"]
    other = new_account(c, name="Ally", type="savings", mask="2222")["id"]
    cat = cats(c)
    travel, util = cat["Travel"], cat["Housing › Utilities"]
    flight = add(c, a, "-100.00", "2026-10-02", payee="Delta", categoryId=travel,
                 reimbursable="100.00", owedBy="Acme")  # fmt: skip
    parts = [
        {"amount": "-30.00", "categoryId": util, "reimbursable": "30.00", "owedBy": "Sam"},
        {"amount": "-40.00", "categoryId": travel, "reimbursable": "40.00", "owedBy": "Kim"},
        {"amount": "-5.00", "reimbursable": "5.00"},
        {"amount": "-20.00"},
    ]
    for p, memo in zip(parts, "skdr", strict=True):
        p["memo"] = memo
    bill = split_txn(c, a, "2026-10-04", "-95.00", parts, payee="City Utilities")
    sam, kim, dropped, rest = (next(x for x in bill["splits"] if x["memo"] == m) for m in "skdr")
    # A part taken out, its amount moved to another so the parts still add up.
    ops = [{"op": "delete", "entity": "Split", "id": dropped["id"], "version": dropped["version"]},
           {"op": "update", "entity": "Split", "id": rest["id"], "version": rest["version"],
            "fields": {"amount": "-25.00"}}]  # fmt: skip
    r = c.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text
    # Gone, or in another account: none of these is awaited.
    gone = add(c, a, "-7.00", "2026-10-01", reimbursable="7.00")
    gone_bill = split_txn(c, a, "2026-10-01", "-9.00",
                          [{"amount": "-9.00", "reimbursable": "9.00"}])  # fmt: skip
    for t in (gone, gone_bill):
        assert remove(c, "Txn", t).status_code == 200
    add(c, other, "-8.00", "2026-10-01", reimbursable="8.00")
    split_txn(c, other, "2026-10-01", "-6.00", [{"amount": "-6.00", "reimbursable": "6.00"}])
    first = add(c, a, "30.00", "2026-10-09")
    second = add(c, a, "50.00", "2026-10-10")
    third = add(c, a, "5.00", "2026-10-11")
    pair(c, flight, first, "30.00")
    pair(c, flight, second, "20.00")
    pair(c, bill, second, "10.00", sam)
    assert remove(c, "Rmbrs", pair(c, flight, third, "5.00")).status_code == 200

    def part(sp, owed, category, mark, paid):
        return Awaiting(bill["id"], sp["id"], a, dt.date(2026, 10, 4), "City Utilities",
                        category, owed, D(mark), D(paid))  # fmt: skip

    whole = Awaiting(flight["id"], None, a, dt.date(2026, 10, 2), "Delta", travel, "Acme",
                     D("100.00"), D("50.00"))  # fmt: skip
    want = [
        whole,
        *sorted(
            [part(sam, "Sam", util, "30.00", "10.00"), part(kim, "Kim", travel, "40.00", "0")],
            key=lambda x: x.splitId,
        ),
    ]
    got = []
    with server.db.read(unscoped="test") as s:
        try:
            for reverse in ("OFF", "ON"):
                s.connection().exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")
                got.append(reimbursements.marked(s, [a]))
        finally:
            s.connection().exec_driver_sql("PRAGMA reverse_unordered_selects = OFF")
        assert reimbursements.marked(s, []) == []
    assert got == [want, want]


def test_a_deposit_is_offered_while_money_in_within_90_days_after_and_not_all_paired(
    server, frozen
):
    """S2.9.2: a deposit in the accounts asked, not a transfer nor a trade's, from the
    spending's own day to 90 days after it, is offered with what of it isn't yet pairing other
    spending: the amount awaited first, then those no larger by date, then the larger. A
    deposit gone, all paired, before the spending or a day too late, a transfer, a dividend
    and one in another account are not. Nothing is offered for a mark with nothing awaited."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c)["id"]
    broker = new_account(c, name="Brokerage", type="brokerage", institution="Schwab")["id"]
    other = new_account(c, name="Ally", type="savings", mask="2222")["id"]
    spent = add(c, a, "-95.00", "2026-10-02", reimbursable="95.00")
    same_day = add(c, a, "40.00", "2026-10-02")
    partly = add(c, a, "100.00", "2026-10-05")
    full = add(c, a, "25.00", "2026-10-06")
    big = add(c, a, "200.00", "2026-10-07")
    last_day = add(c, a, "1.00", "2026-12-31")
    pair(c, spent, partly, "70.00")
    pair(c, spent, full, "25.00")
    add(c, a, "11.00", "2026-10-01")
    add(c, a, "12.00", "2027-01-01")
    assert remove(c, "Txn", add(c, a, "13.00", "2026-10-08")).status_code == 200
    out = add(c, other, "-14.00", "2026-10-08")
    back = add(c, a, "14.00", "2026-10-09", transferWithId=out["id"])
    assert back["transferId"] == out["id"]
    r = make(c, "Txn", accountId=broker, date="2026-10-09", kind="dividend", symbol="VTI",
             amount="15.00")  # fmt: skip
    assert saved_txn(r)["instrumentId"] is not None
    add(c, other, "16.00", "2026-10-09")

    def mark(reimbursable, paid):
        return Awaiting("txn_x", None, a, dt.date(2026, 10, 2), None, None, None,
                        D(reimbursable), D(paid))  # fmt: skip

    def offered(item, accounts=(a, broker)):
        with server.db.read(unscoped="test") as s:
            return [(t.id, f) for t, f in reimbursements.offers(s, item, list(accounts))]

    assert offered(mark("40.00", "0.00")) == [
        (same_day["id"], D("40.00")),
        (partly["id"], D("30.00")),
        (last_day["id"], D("1.00")),
        (big["id"], D("200.00")),
    ]
    # A dollar awaited is offered the dollar first; nothing awaited, or no accounts, nothing.
    assert offered(mark("1.00", "0.00"))[0] == (last_day["id"], D("1.00"))
    assert offered(mark("40.00", "40.00")) == []
    assert offered(mark("40.00", "0.00"), ()) == []


def saved_txn(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def test_a_transaction_is_paid_back_whole_or_by_its_parts_never_both(server, frozen):
    """S2.9: a transaction marked as a whole and in one of its parts too is refused at the
    mark, made with its parts or marked later; one marked so all the same, by hand, is listed
    whole first, then the part."""
    from moolakata.store.entities.accounts import Transaction

    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c)["id"]
    parts = [{"amount": "-30.00", "reimbursable": "30.00"}, {"amount": "-20.00"}]
    r = make(c, "Txn", accountId=a, date="2026-10-04", amount="-50.00", splits=parts,
             reimbursable="50.00")  # fmt: skip
    assert r.status_code == 422
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (
            "reimbursable",
            "reimbursable-twice",
            msg.text("reimbursable-twice"),
        )
    ]
    t = split_txn(c, a, "2026-10-04", "-50.00", parts)
    part = next(x["id"] for x in t["splits"] if x["reimbursable"])
    with server.db.tx(unscoped="test: a mark no save makes, whole and in a part") as s:
        s.get(Transaction, t["id"]).reimbursable = D("50.00")
    with server.db.read(unscoped="test") as s:
        got = [(m.spendingId, m.splitId) for m in reimbursements.marked(s, [a])]
    assert got == [(t["id"], None), (t["id"], part)]
