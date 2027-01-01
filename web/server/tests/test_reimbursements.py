"""Reimbursable spending (requirements S2.9, S7.3.4)."""

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from edits import change, make, remove, saved, share
from sqlalchemy import select
from test_accounts import add, new_account
from test_budgets import month, setup_budget

from moolakata import clock, ids
from moolakata import words as msg
from moolakata.errors import Problem
from moolakata.store.entities.accounts import Reimbursement
from moolakata.store.entities.core import Activity
from moolakata.ui import reimbursements

T0 = dt.datetime(2026, 10, 24, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def awaiting(c, b):
    r = c.get(f"/ui/api/budgets/{b['id']}/reimbursements")
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_awaited_spending_isnt_counted_and_a_payback_isnt_income(server, frozen):
    c, acct, cat, b = setup_budget(server)
    flight = add(
        c,
        acct["id"],
        "-412.60",
        "2026-10-02",
        payee="Delta Air Lines",
        categoryId=cat["Travel"],
        reimbursable="412.60",
        owedBy="Acme Corp",
    )
    assert flight["reimbursable"] == "412.60" and flight["owedBy"] == "Acme Corp"
    payroll = add(
        c,
        acct["id"],
        "4820.00",
        "2026-10-15",
        payee="Acme Payroll",
        categoryId=cat["Income › Salary"],
    )
    back = add(
        c,
        acct["id"],
        "412.60",
        "2026-10-09",
        payee="ACME CORP EXPENSE RPT",
        categoryId=cat["Income › Other income"],
    )
    v = month(c, b, "2026-10")
    assert v["spent"] == "0.00" and v["income"] == "5232.60"
    (item,) = awaiting(c, b)
    assert (item["payee"], item["awaited"], item["ageDays"], item["owedBy"]) == (
        "Delta Air Lines",
        "412.60",
        22,
        "Acme Corp",
    )
    # The deposit of the amount awaited is offered first.
    assert [o["transactionId"] for o in item["offers"]][:2] == [back["id"], payroll["id"]]
    r = make(c, "Rmbrs", spendingId=flight["id"], paybackId=back["id"], amount="412.60")
    assert r.status_code == 200, r.text
    assert awaiting(c, b) == []
    v = month(c, b, "2026-10")
    assert v["spent"] == "0.00" and v["income"] == "4820.00"
    assert c.get(f"/ui/api/transactions/{flight['id']}").json()["paidBack"] == "412.60"
    # Unpaired again: awaited again, and the deposit is income again.
    pairing = r.json()
    r = remove(c, "Rmbrs", pairing)
    assert r.status_code == 200, r.text
    assert month(c, b, "2026-10")["income"] == "5232.60"


def test_a_split_part_paid_back_and_the_rest_counted_again(server, frozen):
    c, acct, cat, b = setup_budget(server)
    util = cat["Housing › Utilities"]
    r = make(
        c,
        "Txn",
        accountId=acct["id"],
        date="2026-10-06",
        amount="-175.00",
        payee="City Utilities",
        splits=[
            {"amount": "-87.50", "categoryId": util},
            {"amount": "-87.50", "categoryId": util, "reimbursable": "87.50", "owedBy": "Sam"},
        ],
    )
    assert r.status_code == 200, r.text
    bill = r.json()
    half = next(x for x in bill["splits"] if x["reimbursable"])
    venmo = add(c, acct["id"], "50.00", "2026-10-10", payee="Venmo from Sam")
    assert month(c, b, "2026-10")["spent"] == "87.50"
    r = make(
        c, "Rmbrs", spendingId=bill["id"], splitId=half["id"], paybackId=venmo["id"], amount="50.00"
    )
    assert r.status_code == 200, r.text
    # The pairing as saved names the part it pays back, beside its spending and deposit.
    assert r.json() == {
        "id": r.json()["id"],
        "spendingId": bill["id"],
        "splitId": half["id"],
        "paybackId": venmo["id"],
        "amount": "50.00",
        "version": 1,
    }
    (item,) = awaiting(c, b)
    assert item["awaited"] == "37.50" and item["splitId"] == half["id"]
    # Sam won't pay the rest: lowered to what was paid back, the rest counts again.
    t = c.get(f"/ui/api/transactions/{bill['id']}").json()
    part = next(x for x in t["splits"] if x["reimbursable"])
    saved(change(c, "Split", part, reimbursable="50.00"))
    assert month(c, b, "2026-10")["spent"] == "125.00"
    # The part changed in place keeps its payback: nothing more is awaited.
    assert awaiting(c, b) == []
    t = c.get(f"/ui/api/transactions/{bill['id']}").json()
    assert [x["id"] for x in t["splits"]] == [x["id"] for x in bill["splits"]]
    saved(change(c, "Txn", t, memo="water and power"))
    assert awaiting(c, b) == [], "an edit of the transaction leaves its parts alone"


def test_a_receiver_awaits_what_an_account_they_cant_see_awaits_by_its_name_alone(server, frozen):
    """S7.1.1, S2.9, S10.3.4: John reads Jane's budget and her Checking, not her Ally: what Ally
    awaits counts for him all the same, as one row under Ally's name, which the budget names to
    him, with no payee, date, age or id, and nothing to pair."""
    c, acct, cat, _ = setup_budget(server)
    make_user(server, "john")
    john = sign_in(server, "john")
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    ally = new_account(c, name="Ally", type="savings", mask="2222")
    b = make(c, "Bdgt", name="Both", accountIds=[acct["id"], ally["id"]]).json()
    add(c, acct["id"], "-412.60", "2026-10-02", payee="Delta Air Lines",
        categoryId=cat["Travel"], reimbursable="412.60", owedBy="Acme Corp")  # fmt: skip
    hidden = [
        add(
            c,
            ally["id"],
            "-100.00",
            "2026-10-03",
            payee="Dentist",
            reimbursable="100.00",
            owedBy="Insurer",
        ),
        add(c, ally["id"], "-50.00", "2026-10-04", payee="Pharmacy", reimbursable="50.00"),
    ]
    share(c, "budget", b["id"], users={john_id: "read"})
    share(c, "account", acct["id"], users={john_id: "read"})
    mine = awaiting(c, b)
    r = john.get(f"/ui/api/budgets/{b['id']}/reimbursements")
    assert r.status_code == 200, r.text
    theirs = r.json()["items"]
    assert sum(Decimal(x["awaited"]) for x in mine) == sum(Decimal(x["awaited"]) for x in theirs)
    seen, (other,) = theirs[:1], theirs[1:]
    assert seen[0]["payee"] == "Delta Air Lines" and seen[0]["accountName"] == acct["name"]
    assert other == {
        "spendingId": None, "splitId": None, "date": None, "payee": None,
        "accountName": "Ally", "category": None, "owedBy": None,
        "reimbursable": "150.00", "paidBack": "0.00", "awaited": "150.00", "ageDays": None,
        "offers": [],
    }  # fmt: skip
    for secret in (
        "Dentist",
        "Pharmacy",
        "Insurer",
        *(t["id"] for t in hidden),
    ):
        assert secret not in r.text, secret


def test_a_pairing_names_live_spending_its_own_part_and_a_live_deposit(server, frozen):
    """S2.9.2: spending or a deposit gone is not found, a part of other spending is refused at
    its field; a pairing is never changed, only unpaired, and one unpaired is gone."""
    c, acct, _, _ = setup_budget(server)
    lunch = add(c, acct["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    bill = make(c, "Txn", accountId=acct["id"], date="2026-10-04", amount="-30.00",
                splits=[{"amount": "-10.00", "reimbursable": "10.00"},
                        {"amount": "-20.00"}]).json()  # fmt: skip
    deposit = add(c, acct["id"], "15.00", "2026-10-05")
    gone = add(c, acct["id"], "-5.00", "2026-10-03", reimbursable="5.00")
    assert remove(c, "Txn", gone).status_code == 200
    r = make(c, "Rmbrs", spendingId=gone["id"], paybackId=deposit["id"], amount="1.00")
    e = r.json()["errors"][0]
    assert (r.status_code, e["field"], e["code"]) == (404, "spendingId", "transaction-not-found")
    assert e["message"] == msg.text("transaction-not-found")
    r = make(c, "Rmbrs", spendingId=lunch["id"], splitId=bill["splits"][0]["id"],
             paybackId=deposit["id"], amount="1.00")  # fmt: skip
    e = r.json()["errors"][0]
    assert (r.status_code, e["field"], e["code"]) == (422, "splitId", "transaction-part-not-found")
    assert e["message"] == msg.text("transaction-part-not-found")
    spent = add(c, acct["id"], "8.00", "2026-10-06")
    assert remove(c, "Txn", spent).status_code == 200
    r = make(c, "Rmbrs", spendingId=lunch["id"], paybackId=spent["id"], amount="1.00")
    e = r.json()["errors"][0]
    assert (r.status_code, e["field"], e["code"]) == (404, "paybackId", "deposit-not-found")
    assert e["message"] == msg.text("deposit-not-found")
    # Another's, which the caller can't read, is answered as one gone, never said to exist.
    make_user(server, "john")
    john = sign_in(server, "john")
    his = new_account(john)
    his_lunch = add(john, his["id"], "-9.00", "2026-10-03", reimbursable="9.00")
    his_pay = add(john, his["id"], "9.00", "2026-10-05")
    r = make(c, "Rmbrs", spendingId=his_lunch["id"], paybackId=deposit["id"], amount="1.00")
    e = r.json()["errors"][0]
    assert (r.status_code, e["field"], e["message"]) == (
        404,
        "spendingId",
        msg.text("transaction-not-found"),
    )
    r = make(c, "Rmbrs", spendingId=lunch["id"], paybackId=his_pay["id"], amount="1.00")
    e = r.json()["errors"][0]
    assert (r.status_code, e["field"], e["message"]) == (
        404,
        "paybackId",
        msg.text("deposit-not-found"),
    )
    # An id of no transaction at all is the record's own check's to refuse, at its field.
    for key, other, words in (
        ("spendingId", {"paybackId": deposit["id"]}, msg.text("transaction-not-found")),
        ("paybackId", {"spendingId": lunch["id"]}, msg.text("deposit-not-found")),
    ):
        r = make(c, "Rmbrs", **{key: "nope"}, **other, amount="1.00")
        e = r.json()["errors"][0]
        assert (r.status_code, e["field"], e["message"]) == (404, key, words), r.text
    pair = make(c, "Rmbrs", spendingId=lunch["id"], paybackId=deposit["id"], amount="5.00").json()
    r = change(c, "Rmbrs", pair, amount="6.00")
    e = r.json()["errors"][0]
    assert (r.status_code, e["code"]) == (422, "pairing-fixed")
    assert e["message"] == msg.text("pairing-fixed")
    assert remove(c, "Rmbrs", pair).status_code == 200
    r = remove(c, "Rmbrs", {**pair, "version": pair["version"] + 1})
    e = r.json()["errors"][0]
    assert (r.status_code, e["code"], e["message"]) == (
        404,
        "pairing-not-found",
        msg.text("pairing-not-found"),
    )


def test_marks_and_pairings_are_checked(server, frozen):
    c, acct, _, _ = setup_budget(server)
    bad = make(
        c, "Txn", accountId=acct["id"], date="2026-10-03", amount="-20.00", reimbursable="25.00"
    )
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "reimbursable"
    bad = make(
        c, "Txn", accountId=acct["id"], date="2026-10-03", amount="20.00", reimbursable="5.00"
    )
    assert bad.status_code == 422
    lunch = add(c, acct["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    plain = add(c, acct["id"], "-30.00", "2026-10-03")
    deposit = add(c, acct["id"], "15.00", "2026-10-04")
    r = make(c, "Rmbrs", spendingId=plain["id"], paybackId=deposit["id"], amount="10.00")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "spending-not-reimbursable"
    r = make(c, "Rmbrs", spendingId=lunch["id"], paybackId=deposit["id"], amount="16.00")
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "amount"
    r = make(c, "Rmbrs", spendingId=lunch["id"], paybackId=plain["id"], amount="10.00")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "transaction-not-deposit"
    # Someone else can't pair with the account's spending.
    make_user(server, "john")
    john = sign_in(server, "john")
    mine = new_account(john, name="John's checking")
    theirs = add(john, mine["id"], "20.00", "2026-10-05")
    r = make(john, "Rmbrs", spendingId=lunch["id"], paybackId=theirs["id"], amount="10.00")
    assert r.status_code in (403, 404)


def refusal(r) -> tuple:
    (e,) = r.json()["errors"]
    return (r.status_code, e["field"], e["code"], e["message"])


def paired(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


AMOUNT_INVALID = (422, "amount", "amount-over-awaited",
                  msg.text("amount-over-awaited"))  # fmt: skip
NOT_A_DEPOSIT = (422, "paybackId", "transaction-not-deposit", msg.text("transaction-not-deposit"))


def test_a_pairing_is_refused_at_its_field_saying_why(server, frozen):
    """S2.9.2: spending not marked, a payback that is no deposit (money out, nothing, a
    transfer in), an amount of nothing or less, and a part or a side of no transaction at all,
    each refused at its field with its code and words."""
    c, acct, _, _ = setup_budget(server)
    card = new_account(c, name="Visa", type="credit-card", mask="1111")
    lunch = add(c, acct["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    plain = add(c, acct["id"], "-30.00", "2026-10-03")
    deposit = add(c, acct["id"], "15.00", "2026-10-04")
    nothing = add(c, acct["id"], "0.00", "2026-10-04")
    add(c, acct["id"], "-500.00", "2026-10-05", payee="Card payment")
    moved_in = add(c, card["id"], "500.00", "2026-10-06", payee="Payment thank you",
                   kind="deposit")  # fmt: skip
    assert moved_in["transferId"] and not moved_in.get("instrumentId")

    def pair(**kw):
        return make(c, "Rmbrs", **{"spendingId": lunch["id"], "paybackId": deposit["id"],
                                   "amount": "10.00", **kw})  # fmt: skip

    assert refusal(pair(spendingId=plain["id"])) == (
        422,
        "spendingId",
        "spending-not-reimbursable",
        msg.text("spending-not-reimbursable"),
    )
    for back in (plain, nothing, moved_in):
        assert refusal(pair(paybackId=back["id"])) == NOT_A_DEPOSIT, back
    for amount in ("0.00", "-1.00"):
        assert refusal(pair(amount=amount)) == AMOUNT_INVALID, amount
    assert refusal(pair(splitId="nope")) == (
        422, "splitId", "transaction-part-not-found",
        msg.text("transaction-part-not-found"))  # fmt: skip
    assert refusal(pair(spendingId="nope")) == (
        404, "spendingId", "transaction-not-found", msg.text("transaction-not-found"))  # fmt: skip
    assert refusal(pair(paybackId="nope")) == (
        404,
        "paybackId",
        "deposit-not-found",
        msg.text("deposit-not-found"),
    )
    assert pair().status_code == 200


def test_a_pairing_takes_no_more_than_is_awaited_nor_than_is_left_of_the_deposit(server, frozen):
    """S2.9.2: what spending awaits is its mark less its own live pairings; what a deposit has
    left is its amount less all of its pairings. Each bound is met exactly, and a pairing
    unpaired gives back what it took."""
    c, acct, _, _ = setup_budget(server)
    lunch = add(c, acct["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    dinner = add(c, acct["id"], "-30.00", "2026-10-03", reimbursable="30.00")
    small = add(c, acct["id"], "15.00", "2026-10-04")
    big = add(c, acct["id"], "50.00", "2026-10-04")

    def pair(spent, back, amount):
        return make(c, "Rmbrs", spendingId=spent["id"], paybackId=back["id"], amount=amount)

    first = paired(pair(lunch, small, "10.00"))
    # The deposit has 5.00 left: no more, and exactly that.
    assert refusal(pair(dinner, small, "6.00")) == AMOUNT_INVALID
    paired(pair(dinner, small, "5.00"))
    # Lunch awaits 10.00, its own pairing counted, the dinner's not.
    assert refusal(pair(lunch, big, "11.00")) == AMOUNT_INVALID
    # Dinner awaits 25.00, exactly: lunch's pairing is not its own.
    paired(pair(dinner, big, "25.00"))
    # Lunch's pairing unpaired, all of lunch is awaited again.
    assert remove(c, "Rmbrs", first).status_code == 200
    paired(pair(lunch, big, "20.00"))
    paid = [c.get(f"/ui/api/transactions/{t['id']}").json()["paidBack"] for t in (lunch, dinner)]
    assert paid == ["20.00", "30.00"]


def test_each_part_awaits_its_own_mark_less_its_own_pairings(server, frozen):
    """S2.9.2: a split's parts are paid back each on its own: one part's pairing takes nothing
    from what another awaits."""
    c, acct, _, _ = setup_budget(server)
    bill = make(c, "Txn", accountId=acct["id"], date="2026-10-04", amount="-30.00",
                splits=[{"amount": "-10.00", "reimbursable": "10.00"},
                        {"amount": "-20.00", "reimbursable": "20.00"}]).json()  # fmt: skip
    back = add(c, acct["id"], "40.00", "2026-10-05")
    part = {str(x["reimbursable"]): x["id"] for x in bill["splits"]}
    one, two = part["10.00"], part["20.00"]

    def pair(part, amount):
        return make(c, "Rmbrs", spendingId=bill["id"], splitId=part, paybackId=back["id"],
                    amount=amount)  # fmt: skip

    paired(pair(one, "10.00"))
    assert refusal(pair(one, "0.01")) == AMOUNT_INVALID
    paired(pair(two, "20.00"))


def test_a_pairing_of_one_from_a_deposit_of_one_is_kept(server, frozen):
    # S2.9.2: any amount above nothing pays back, from any deposit above nothing: 1.00 too.
    c, acct, _, _ = setup_budget(server)
    spent = add(c, acct["id"], "-1.00", "2026-10-03", reimbursable="1.00")
    back = add(c, acct["id"], "1.00", "2026-10-04")
    paired(make(c, "Rmbrs", spendingId=spent["id"], paybackId=back["id"], amount="1.00"))
    assert c.get(f"/ui/api/transactions/{spent['id']}").json()["paidBack"] == "1.00"


def test_a_pairing_is_its_makers_and_recorded_about_the_spendings_account(server, frozen):
    """S2.9.2, S11.8: John pairs Jane's lunch, in her checking he may change, with his own
    deposit: the pairing names him as its maker, and the activity entry is his, about her
    checking, owned by her."""
    c, acct, _, _ = setup_budget(server)
    jane_id = c.get("/ui/api/session").json()["user"]["id"]
    john = make_user(server, "john")
    johns = sign_in(server, "john")
    share(c, "account", acct["id"], users={john.id: "write"})
    lunch = add(c, acct["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    his = new_account(johns, name="John's checking")
    back = add(johns, his["id"], "20.00", "2026-10-04")
    p = paired(make(johns, "Rmbrs", spendingId=lunch["id"], paybackId=back["id"], amount="20.00"))
    with server.db.read(unscoped="test: a pairing's maker and its entry") as s:
        assert s.get(Reimbursement, p["id"]).createdById == john.id
        entries = s.scalars(select(Activity).where(Activity.kind.like("reimbursement.%")))
        assert [(a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId) for a in entries] == [
            ("reimbursement.paired", john.id, "account", acct["id"], jane_id)
        ]


def test_a_pairing_asks_to_change_both_accounts_of_its_own(server, frozen):
    # S2.9.2, S10.4: the pairing asks for write access to each side's account itself, not
    # only the save's create rule before it (a second guard, kept, tested on its own).
    c, acct, _, _ = setup_budget(server)
    john = make_user(server, "john")
    johns = sign_in(server, "john")
    share(c, "account", acct["id"], users={john.id: "read"})
    hers_spent = add(c, acct["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    hers_back = add(c, acct["id"], "20.00", "2026-10-04")
    his = new_account(johns, name="John's checking")
    his_spent = add(johns, his["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    his_back = add(johns, his["id"], "20.00", "2026-10-04")
    for spent, back in ((hers_spent, his_back), (his_spent, hers_back)):
        body = reimbursements.PairIn(spendingId=spent["id"], paybackId=back["id"],
                                     amount="5.00")  # fmt: skip
        with pytest.raises(Problem) as e, server.db.tx(user=john.id) as s:
            reimbursements._pair(s, SimpleNamespace(id=john.id), body, ids.new_id("Rmbrs"))
        assert (e.value.status, e.value.code, e.value.detail) == (
            403, "share-read-only", msg.text("share-read-only", {"what": "account"}))  # fmt: skip


def test_a_pairing_unpaired_counts_for_nothing_read_unscoped(server, frozen):
    # S2.9.2: an unpaired pairing pays nothing back. A scoped read never sees it (the access
    # view leaves deleted rows out); the pairing's own filter says so too, and alone where
    # nothing scopes the read (a second guard, kept, tested on its own).
    c, acct, _, _ = setup_budget(server)
    jane_id = c.get("/ui/api/session").json()["user"]["id"]
    lunch = add(c, acct["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    back = add(c, acct["id"], "50.00", "2026-10-04")
    first = paired(make(c, "Rmbrs", spendingId=lunch["id"], paybackId=back["id"], amount="10.00"))
    assert remove(c, "Rmbrs", first).status_code == 200
    body = reimbursements.PairIn(spendingId=lunch["id"], paybackId=back["id"], amount="20.00")
    with server.db.tx(unscoped="test: a pairing read where nothing scopes it") as s:
        r = reimbursements._pair(s, SimpleNamespace(id=jane_id), body, ids.new_id("Rmbrs"))
        assert (r.spendingId, r.amount) == (lunch["id"], Decimal("20.00"))


def test_an_unpairing_is_its_savers_and_recorded_about_the_spendings_account(server, frozen):
    """S2.9.2, S11.8: John unpairs Jane's pairing in her checking he may change: the pairing
    names him as who removed it, and the one entry it makes is his, about her checking, owned
    by her."""
    c, acct, _, _ = setup_budget(server)
    jane_id = c.get("/ui/api/session").json()["user"]["id"]
    john = make_user(server, "john")
    johns = sign_in(server, "john")
    share(c, "account", acct["id"], users={john.id: "write"})
    lunch = add(c, acct["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    back = add(c, acct["id"], "20.00", "2026-10-04")
    p = paired(make(c, "Rmbrs", spendingId=lunch["id"], paybackId=back["id"], amount="20.00"))
    with server.db.read(unscoped="test: entries before the unpairing") as s:
        before = set(s.scalars(select(Activity.id)))
    assert remove(johns, "Rmbrs", p).status_code == 200
    with server.db.read(unscoped="test: an unpairing's saver and its entry") as s:
        r = s.get(Reimbursement, p["id"])
        assert (r.deleted, r.deletedById) == (True, john.id)
        entries = [a for a in s.scalars(select(Activity)) if a.id not in before]
        assert [(a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId) for a in entries] == [
            ("reimbursement.unpaired", john.id, "account", acct["id"], jane_id)
        ]


def test_an_unpairing_asks_to_change_the_spendings_account(server, frozen):
    """S2.9.2, S10.4: John, who only reads Jane's checking, may not unpair her pairing: he is
    refused as a reader, and the pairing stays."""
    c, acct, _, _ = setup_budget(server)
    john = make_user(server, "john")
    johns = sign_in(server, "john")
    share(c, "account", acct["id"], users={john.id: "read"})
    lunch = add(c, acct["id"], "-20.00", "2026-10-03", reimbursable="20.00")
    back = add(c, acct["id"], "20.00", "2026-10-04")
    p = paired(make(c, "Rmbrs", spendingId=lunch["id"], paybackId=back["id"], amount="20.00"))
    r = remove(johns, "Rmbrs", p)
    e = r.json()["errors"][0]
    assert (r.status_code, e["code"], e["message"]) == (
        403, "share-read-only", msg.text("share-read-only", {"what": "account"}))  # fmt: skip
    with server.db.read(unscoped="test: a pairing a reader tried to unpair") as s:
        assert not s.get(Reimbursement, p["id"]).deleted
