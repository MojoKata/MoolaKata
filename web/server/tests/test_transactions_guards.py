"""What a transaction's own code still refuses or keeps when the save has already seen to it
(requirements S1.7, S2.3, S7.3.5, S10.3): each guard tested directly, with rows the save
would never hand it, so it still holds should the save's own check ever slip."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import asked, change, edit, make, new_id, remove, saved, share
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from test_accounts import _reinvesting, add, new_account
from test_budgets import setup_budget

from moolakata import clock
from moolakata import words as msg
from moolakata.errors import Problem
from moolakata.store.entities.accounts import Transaction
from moolakata.store.entities.budgets import BudgetLeaveOut
from moolakata.store.entities.users import User
from moolakata.ui import save
from moolakata.ui import transactions as T
from moolakata.ui.deps import Caller

T0 = dt.datetime(2026, 10, 24, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def _me(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


def test_a_transaction_is_made_only_by_one_who_writes_its_account(server, frozen):
    """S10.3: one an account is shared with to read makes no transaction in it. The save asks
    for write access before the transaction's own code runs; that code asks again itself."""
    make_user(server, "jane")
    john = make_user(server, "john").id
    c = sign_in(server, "jane")
    a = new_account(c)["id"]
    saved(share(c, "account", a, users={john: "read"}))
    body = T.TxnRecord(accountId=a, date=dt.date(2026, 10, 2), amount="-1.00")
    with server.db.tx(user=john) as s:
        ctx = save.Ctx(s, Caller(s.get(User, john), s, False), None, frozenset())
        with pytest.raises(Problem) as e:
            T._make(ctx, body, new_id("Txn"))
        assert (e.value.status, e.value.code) == (403, "share-read-only")
    assert c.get(f"/ui/api/transactions?account={a}").json()["items"] == []


def test_a_deleted_transaction_is_never_paired_as_a_transfer(server, frozen):
    """S1.7: a transaction deleted pairs with nothing, though a live one elsewhere matches it.
    The save never pairs one it has deleted; the pairing itself refuses it too."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    me = _me(c)
    checking = new_account(c, name="Checking")["id"]
    savings = new_account(c, name="Savings", type="savings", mask="2222")["id"]
    gone = add(c, checking, "-100.00", "2026-10-02", kind="transfer")
    assert remove(c, "Txn", gone).status_code == 200
    kept = add(c, savings, "100.00", "2026-10-03", kind="transfer")
    with server.db.tx(unscoped="test: a deleted half handed to the pairing") as s:
        T._match(s, s.get(Transaction, gone["id"]), me)
        s.flush()
        assert (
            s.get(Transaction, gone["id"]).transferId,
            s.get(Transaction, kept["id"]).transferId,
        ) == (None, None)


def test_a_budgets_leave_out_is_set_as_asked_whatever_was_read_before(server, frozen):
    """S7.3.5: leaving a transaction out of a budget it is already left out of keeps it out,
    and counting one again that is already counted keeps it counted. The save reads what it
    was from the live rows, so it never asks either; asked anyway, neither is flipped."""
    c, acct, _, b = setup_budget(server)
    me = _me(c)
    t = add(c, acct["id"], "-20.00", "2026-10-02", payee="Shop")
    saved(change(c, "Txn", t, leftOutOf={"add": [b["id"]], "remove": []}))

    def set_left_out(was: list[str], now: list[str]) -> BudgetLeaveOut:
        with server.db.tx(user=me) as s:
            txn = s.get(Transaction, t["id"])
            T._set_left_out(s, Caller(s.get(User, me), s, False), txn, was, now)
        with server.db.read(unscoped="test: the leave-out as kept") as s:
            return s.get(BudgetLeaveOut, (b["id"], t["id"]))

    assert set_left_out([], [b["id"]]).deleted is False, "left out, it stays out"
    saved(
        edit(
            c, "Txn", f"/ui/api/transactions/{t['id']}", leftOutOf={"add": [], "remove": [b["id"]]}
        )
    )
    assert set_left_out([b["id"]], []).deleted is True, "counted again, it stays counted"


def test_a_sale_is_named_by_the_method_it_was_made_with(server, frozen):
    """S2.3: a sale takes its lots by the method in force when it was made, recorded on it, and
    the question about its picks going says that method, whatever its account's is since. A
    sale without one is refused by the table (`ck_Transaction_sale_method`)."""
    from test_taxpanels import lots_on

    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Brokerage", type="brokerage")["id"]
    moved = add(c, a, "0.00", "2026-01-05", kind="transfer-in", symbol="KO", quantity="5")
    path = f"/ui/api/transactions/{moved['id']}"
    typed = [{"acquiredOn": "2020-01-02", "quantity": "2", "costBasis": "100"},
             {"acquiredOn": "2021-01-04", "quantity": "3", "costBasis": "300"}]  # fmt: skip
    saved(edit(c, "Txn", path, transferLots=typed))
    lot = lots_on(c, a, "2026-03-02")[("KO", "2021-01-04")]["lotId"]
    sale = make(c, "Txn", accountId=a, date="2026-03-02", kind="sell", symbol="KO",
                quantity="3", price="200", amount="600.00", fees="0",
                picks=[{"lotId": lot, "quantity": "3"}])  # fmt: skip
    assert sale.status_code == 200, sale.text
    saved(edit(c, "Acct", f"/ui/api/accounts/{a}", lotMethod="hifo"))
    with (
        pytest.raises(IntegrityError, match="ck_Transaction_sale_method"),
        server.db.tx(unscoped="test: a sale without a method") as s,
    ):
        s.execute(
            update(Transaction).where(Transaction.id == sale.json()["id"]).values(lotMethod=None)
        )
    r = edit(c, "Txn", path, transferLots=[{**typed[0], "quantity": "5"}])
    assert asked(r) == ["question.picks-dropped"]
    values = r.json()["confirm"][0]["values"]
    assert (values["quantity"], values["symbol"], values["date"]) == ("3", "KO", "2026-03-02")
    assert values["method"] in (None, "fifo")


def test_a_reinvestments_other_half_is_none_once_gone_and_none_for_any_other_kind(server):
    """S2.4.8: deleting either half of a typed reinvestment deletes the other, read from
    either half: none once that other is deleted, whether the session sees deleted rows or
    not, and none for a trade that is no reinvestment, though a row names it. The save never
    leaves either shape (deleting either deletes both, retyping drops the income row); they
    are made by hand here."""
    c, a = _reinvesting(server)
    me = _me(c)

    def reinvested(day: str) -> tuple[str, str]:
        t = add(c, a, "-50.00", day, kind="reinvest", symbol="VXUS", quantity="1", price="50",
                fees="0")  # fmt: skip
        items = c.get(f"/ui/api/transactions?account={a}").json()["items"]
        return t["id"], next(x["id"] for x in items if x["reinvestmentId"] == t["id"])

    gone, orphan = reinvested("2026-09-04")
    retyped, _ = reinvested("2026-09-05")
    with server.db.tx(unscoped="test: rows the save never leaves") as s:
        s.get(Transaction, gone).mark_deleted(me)
        s.get(Transaction, retyped).kind = "buy"
    for how in ({"user": me}, {"unscoped": "test: deleted rows seen"}):
        with server.db.read(**how) as s:
            assert T._reinvestment_half(s, s.get(Transaction, orphan)) == []
            assert T._reinvestment_half(s, s.get(Transaction, retyped)) == []


def test_an_income_row_whose_reinvestment_is_gone_says_so_without_naming_it(server):
    """S2.4.8: a reinvestment's income row keeps its figures because they are the
    reinvestment's, and says so naming its holding and day; with the reinvestment gone (the
    save deletes both together, so the row is made by hand here) it says so naming neither."""
    c, a = _reinvesting(server)
    t = add(c, a, "-50.00", "2026-09-04", kind="reinvest", symbol="VXUS", quantity="1",
            price="50", fees="0")  # fmt: skip
    with server.db.tx(unscoped="test: a row the save never leaves") as s:
        s.get(Transaction, t["id"]).mark_deleted(_me(c))
    items = c.get(f"/ui/api/transactions?account={a}").json()["items"]
    income = next(x for x in items if x["reinvestmentId"] == t["id"])
    assert income["figuresFixed"] == (
        "This came with the reinvestment: change that, and this changes with it."
    )


def test_a_pick_of_a_lot_not_there_is_refused_at_the_lot(server):
    """S2.3: a sale picks a live lot of its holding. The save finds no such lot first (not
    found); the pick's own check refuses it too, at the lot."""
    c, a = _reinvesting(server)
    me = _me(c)
    add(c, a, "-50.00", "2026-09-04", kind="buy", symbol="VXUS", quantity="1", price="50",
        fees="0")  # fmt: skip
    sale = add(c, a, "55.00", "2026-09-10", kind="sell", symbol="VXUS", quantity="1",
               price="55", fees="0")  # fmt: skip
    body = T.LotPickRecord(saleId=sale["id"], lotId=new_id("Lot"), quantity="1")
    with server.db.tx(user=me) as s:
        ctx = save.Ctx(s, Caller(s.get(User, me), s, False), None, frozenset())
        with pytest.raises(Problem) as e:
            T._pick_checked(ctx, body)
    assert [(x.field, x.code, x.message) for x in e.value.errors] == [
        ("lotId", "lot-not-of-holding", msg.text("lot-not-of-holding"))
    ]


@pytest.fixture
def given(server):
    """Jane's budget with reserves, her savings counted by it, and two money-in transactions
    there, each given to a reserve in full (S7.10.5): her client and the two, as read."""
    from edits import budget_accounts
    from test_reserves import landed, put_plan, reserves_on

    clock.fix(dt.datetime(2026, 12, 20, 15, 0, tzinfo=dt.UTC))
    c, acct, cat, b = setup_budget(server)
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    reserves_on(c, b)
    assert budget_accounts(c, b, [acct["id"], savings["id"]]).status_code == 200
    repair = cat["Transportation › Car maintenance"]
    line = {"categoryId": repair, "amount": "100", "target": "5000", "heldInId": savings["id"]}
    assert put_plan(c, b, "2026-11-01", [line]).status_code == 200
    ins = [add(c, savings["id"], x, "2026-12-01", payee="Interest", kind="interest")
           for x in ("1.00", "4.20")]  # fmt: skip
    for t in ins:
        assert landed(c, b, t, {repair: t["amount"]}).status_code == 200
    yield c, ins
    clock.fix(None)


def test_money_in_given_in_a_budget_may_come_down_to_exactly_a_dollar(given):
    """S7.10.5: money in given in a budget stays money in, and a smaller amount in is: 1.00,
    on the line between a dollar and more, is money in."""
    c, (_, other) = given
    path = f"/ui/api/transactions/{other['id']}"
    assert saved(edit(c, "Txn", path, amount="1.00"))["amount"] == "1.00"


def test_each_given_transaction_of_a_save_stays_money_in(given):
    """S7.10.5: a save changing two given transactions checks each: the second turned to money
    out is refused though the first stays money in."""
    c, (one, other) = given

    def op(t: dict, amount: str) -> dict:
        x = c.get(f"/ui/api/transactions/{t['id']}").json()
        return {"op": "update", "entity": "Txn", "id": t["id"], "version": x["version"],
                "fields": {"amount": amount}}  # fmt: skip

    r = c.post("/ui/api/save", json={"ops": [op(one, "2.00"), op(other, "-4.20")]})
    assert r.status_code == 422, r.text
    assert [(e["id"], e["field"], e["code"]) for e in r.json()["errors"]] == [
        (other["id"], "amount", "amount-given-in-budget")
    ]
