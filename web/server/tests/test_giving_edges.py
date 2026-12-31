"""Charitable giving at its edges (requirements S7.9): each refusal of a plan, an
organization and a donation at its field with its code and words, shares valued at the day's
price, shares into a fund, and the pace of a year past or to come."""

import datetime as dt
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import (
    _save,
    asked,
    change,
    create,
    edit,
    giving_plan,
    make,
    new_id,
    plain,
    remove,
    saved,
    share,
)
from sqlalchemy import select
from test_accounts import add, new_account
from test_giving import T0, _cat, org

from moolakata import clock, giving
from moolakata.errors import Problem
from moolakata.store.entities.accounts import Transaction
from moolakata.store.entities.giving import Donation, GivingPlan, Organization
from moolakata.store.entities.users import User
from moolakata.ui import giving as giving_ui
from moolakata.ui.deps import Caller


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane")
    yield sign_in(server, "jane")
    clock.fix(None)


def refused(r, field, code, words, status=422):
    assert r.status_code == status, r.text
    e = r.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (field, code, words)


def made(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def _john(server):
    make_user(server, "john")
    john = sign_in(server, "john")
    return john, john.get("/ui/api/session").json()["user"]["id"]


def _new_plan(c, **fields):
    op = {"op": "create", "entity": "GvPln", "id": new_id("GvPln"), "fields": fields}
    return _save(c, op, False)


# ---- The plan (S7.9.1, S7.9.2) ----


@pytest.mark.parametrize(
    ("fields", "field", "code", "words"),
    [
        (
            {"targetKind": "share"},
            "targetKind",
            "target-kind-invalid",
            "Must be a percentage or an amount.",
        ),
        ({"percent": "0"}, "percent", "percent-invalid", "Must be between 0% and 100%."),
        ({"percent": "100.01"}, "percent", "percent-invalid", "Must be between 0% and 100%."),
        ({"percent": None}, "percent", "percent-invalid", "Must be between 0% and 100%."),
        ({"targetKind": "amount"}, "amount", "amount-not-positive", "Must be more than zero."),
        (
            {"targetKind": "amount", "amount": "0"},
            "amount",
            "amount-not-positive",
            "Must be more than zero.",
        ),
        (
            {"incomeBasis": "net"},
            "incomeBasis",
            "basis-invalid",
            "Must be take-home, gross or AGI.",
        ),
        ({"incomeBasis": "agi"}, "income", "income-missing", "This field is required."),
        (
            {"incomeBasis": "gross", "income": "0"},
            "income",
            "income-missing",
            "This field is required.",
        ),
        (
            {"dafCounted": "never"},
            "dafCounted",
            "daf-invalid",
            "Must be when funded, or when it grants.",
        ),
    ],
)
def test_a_giving_plans_target_and_income_are_refused_at_their_field(
    jane, fields, field, code, words
):
    refused(_new_plan(jane, year=2026, **fields), field, code, words)


def test_a_plan_refuses_every_field_wrong_at_once_and_takes_its_edges(jane):
    r = _new_plan(jane, year=2026, targetKind="amount", incomeBasis="gross", dafCounted="x")
    assert [e["field"] for e in r.json()["errors"]] == ["amount", "income", "dafCounted"]
    p = saved(_new_plan(jane, year=2026, percent="100"))
    assert p["percent"] == "100.00"


def test_a_year_has_one_plan_which_keeps_its_year(jane):
    p = saved(giving_plan(jane, 2026, percent="10"))
    refused(_new_plan(jane, year=2026), "year", "giving-plan-exists",
            "Already set: this year has its plan. Change it.", 409)  # fmt: skip
    refused(
        change(jane, "GvPln", p, year=2027),
        "year",
        "plan-year-fixed",
        "Cannot change a plan's year.",
    )
    ghost = {**p, "id": new_id("GvPln")}
    refused(change(jane, "GvPln", ghost, percent="5"), None, "not-found", "Not found", 404)


def test_a_plan_shared_to_read_is_not_changed(server, jane):
    john, john_id = _john(server)
    p = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", p["id"], users={john_id: "read"})
    refused(change(john, "GvPln", p, percent="1"), None, "read-only",
            "Cannot change this plan: it is shared with you to read only.", 403)  # fmt: skip
    assert jane.get("/ui/api/giving").json()["plan"]["percent"] == "10.00"


def test_the_pace_of_a_year_past_is_its_target_and_of_one_to_come_nothing(jane):
    """S7.9.6: the even pace runs through the year; a past year's is the whole target, a
    future year's nothing yet."""
    for year in (2025, 2027):
        saved(giving_plan(jane, year, targetKind="amount", amount="1200"))
    assert jane.get("/ui/api/giving", params={"year": 2025}).json()["pace"] == "1200.00"
    assert jane.get("/ui/api/giving", params={"year": 2027}).json()["pace"] == "0.00"


def test_a_plan_chosen_that_isnt_there_is_not_found(jane):
    for path in ("/ui/api/giving", "/ui/api/giving/organizations", "/ui/api/giving/donations"):
        r = jane.get(path, params={"plan": new_id("GvPln")})
        assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
            404,
            "not-found",
            "Not found",
        )


# ---- Organizations (S7.9.5) ----


@pytest.mark.parametrize(
    ("fields", "field", "code", "words"),
    [
        ({"name": "  "}, "name", "name-missing", "This field is required."),
        ({"ein": "36-21670"}, "ein", "ein-invalid", "Must be nine digits, such as 36-2167053."),
        ({"ein": "36-216705X"}, "ein", "ein-invalid", "Must be nine digits, such as 36-2167053."),
        ({"pledge": "-1"}, "pledge", "amount-not-positive", "Must be more than zero."),
        ({"pledge": "25"}, "pledgeEvery", "every-invalid", "Must be a month or a year."),
        (
            {"pledge": "25", "pledgeEvery": "week"},
            "pledgeEvery",
            "every-invalid",
            "Must be a month or a year.",
        ),
    ],
)
def test_an_organizations_name_ein_and_pledge_are_refused_at_their_field(
    jane, fields, field, code, words
):
    refused(make(jane, "Orgzn", **{"name": "Food Bank", **fields}), field, code, words)


def test_a_pledge_of_zero_is_refused_never_read_as_no_pledge(jane):
    """S7.9.5, R3.11: a pledge is an amount promised, more than zero; none is left blank."""
    refused(make(jane, "Orgzn", name="Food Bank", pledge="0", pledgeEvery="month"), "pledge",
            "amount-not-positive", "Must be more than zero.")  # fmt: skip
    o = org(jane, "Food Bank", pledge="0.01", pledgeEvery="month")
    assert (o["pledge"], o["pledgeEvery"]) == ("0.01", "month")
    refused(
        change(jane, "Orgzn", o, pledge="0"),
        "pledge",
        "amount-not-positive",
        "Must be more than zero.",
    )
    o = saved(change(jane, "Orgzn", o, pledge=None, pledgeEvery=None))
    assert (o["pledge"], o["pledgeEvery"]) == (None, None)


def test_an_organization_keeps_its_ein_causes_and_pledge_tidy(jane):
    o = org(jane, " Food Bank ", ein="362167053", causes=["Hunger", " ", "Hunger "])
    assert (o["name"], o["ein"], o["causes"], o["pledge"], o["pledgeEvery"]) == (
        "Food Bank",
        "362167053",
        ["Hunger"],
        None,
        None,
    )
    refused(change(jane, "Orgzn", o, name=""), "name", "name-missing",
            "This field is required.")  # fmt: skip


# ---- Donations (S7.9.3) ----


def test_a_donation_of_no_known_type_is_refused_at_its_type_alone(jane):
    """R3.7: a type that isn't one is refused at it; what the other fields are for can't be
    told without one, so none is refused as not of its type."""
    food = org(jane, "Food Bank")
    r = make(jane, "Dnatn", date="2026-04-01", kind="barter", organizationId=food["id"],
             amount="50", description="A sofa", granted=True)  # fmt: skip
    refused(r, "kind", "donation-kind-invalid", "Must be one of the kinds of donation.")
    assert [e["field"] for e in r.json()["errors"]] == ["kind"]


@pytest.mark.parametrize(
    ("fields", "field", "code", "words"),
    [
        (
            {"kind": "barter"},
            "kind",
            "donation-kind-invalid",
            "Must be one of the kinds of donation.",
        ),
        (
            {"organizationId": None},
            "organizationId",
            "organization-missing",
            "This field is required.",
        ),
        ({"kind": "daf-grant"}, "dafAccountId", "fund-missing", "This field is required."),
        (
            {"kind": "daf-contribution", "organizationId": None},
            "dafAccountId",
            "fund-missing",
            "This field is required.",
        ),
        ({"amount": "0"}, "amount", "amount-not-positive", "Must be more than zero."),
        ({"amount": None}, "amount", "amount-not-positive", "Must be more than zero."),
        (
            {"kind": "goods", "description": " "},
            "description",
            "description-missing",
            "This field is required.",
        ),
        ({"kind": "goods"}, "description", "description-missing", "This field is required."),
    ],
)
def test_a_donations_kind_organization_fund_amount_and_goods_are_refused(
    jane, fields, field, code, words
):
    food = org(jane, "Food Bank")
    body = {"date": "2026-04-01", "kind": "cash", "organizationId": food["id"], "amount": "50"}
    refused(make(jane, "Dnatn", **{**body, **fields}), field, code, words)


def test_a_donation_names_a_fund_an_organization_and_a_transaction_that_are_there(server, jane):
    john, _ = _john(server)
    food = org(jane, "Food Bank")
    his = org(john, "His shelter")
    bank = new_account(jane, name="Checking")
    cash = {"date": "2026-04-01", "kind": "cash", "organizationId": food["id"], "amount": "50"}
    refused(make(jane, "Dnatn", **{**cash, "kind": "daf-grant", "dafAccountId": bank["id"]}),
            "dafAccountId", "not-a-fund", ("Must be a donor-advised fund "
                "from the list."))  # fmt: skip
    refused(make(jane, "Dnatn", **{**cash, "organizationId": his["id"]}), "organizationId",
            "organization-unknown", "Must be an organization from the list.")  # fmt: skip
    gone = add(jane, bank["id"], "-50.00", "2026-04-01")
    assert remove(jane, "Txn", gone).status_code == 200
    for missing in (gone["id"], new_id("Txn")):
        refused(make(jane, "Dnatn", **cash, transactionId=missing), "transactionId",
                "transaction-not-found", "No such transaction.")  # fmt: skip
    refused(make(jane, "Dnatn", **cash, planId=new_id("GvPln")), "planId", "not-found",
            "Not found", 404)  # fmt: skip


def test_an_uncategorized_transaction_recorded_as_cash_is_filed_under_giving(jane):
    """S7.9.3, S7.3.1: what the donation records counts once, in Giving."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    t = add(jane, bank["id"], "-75.00", "2026-04-01", payee="Food Bank")
    d = made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  transactionId=t["id"]))  # fmt: skip
    assert d["amount"] == "75.00" and d["transactionId"] == t["id"]
    assert jane.get(f"/ui/api/transactions/{t['id']}").json()["categoryId"] == _cat(jane, "Giving")
    assert jane.get("/ui/api/giving").json()["given"] == "75.00"


def test_a_donation_recorded_from_money_coming_in_is_refused_at_the_transaction(jane):
    """S7.9.3: a donation recorded from a transaction gives what left the account: one of
    money coming in (a refund, a deposit), or of nothing, is refused at the transaction, and
    an amount sent with it is more than zero, as a donation typed is."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    cash = {"date": "2026-04-01", "kind": "cash", "organizationId": food["id"]}
    for amount in ("75.00", "0.00"):
        t = add(jane, bank["id"], amount, "2026-04-01", payee="Food Bank")
        refused(make(jane, "Dnatn", **cash, transactionId=t["id"]), "transactionId",
                "transaction-not-out", "Must be a transaction of money going out.")  # fmt: skip
    out = add(jane, bank["id"], "-75.00", "2026-04-01", payee="Food Bank")
    for amount in ("0", "-5"):
        refused(make(jane, "Dnatn", **cash, transactionId=out["id"], amount=amount), "amount",
                "amount-not-positive", "Must be more than zero.")  # fmt: skip
    assert jane.get("/ui/api/giving").json()["given"] == "0.00"


def _brokerage(c):
    brk = new_account(c, name="Brokerage", type="brokerage")
    bought = add(c, brk["id"], "-1000.00", "2024-01-05", kind="buy", symbol="VTI",
                 quantity="10", price="100")  # fmt: skip
    lot = c.get(f"/ui/api/accounts/{brk['id']}/holdings").json()["holdings"][0]["lots"][0]
    return brk, {**lot, "instrumentId": bought["instrumentId"]}


def test_shares_given_without_an_amount_are_valued_at_that_days_price(jane):
    """S7.9.3, S4.7: left out, the shares' market value is the owner's price for the day
    times the shares; on a day no price is known, the amount is asked for."""
    food = org(jane, "Food Bank")
    brk, lot = _brokerage(jane)
    saved(create(jane, "TyPrc", instrumentId=lot["instrumentId"], date="2026-09-30",
                 close="331.50"))  # fmt: skip
    shares = {"kind": "securities", "organizationId": food["id"], "fromAccountId": brk["id"],
              "lotId": lot["lotId"], "quantity": "2"}  # fmt: skip
    d = made(make(jane, "Dnatn", date="2026-10-01", **shares))
    assert d["amount"] == "663.00" and d["longTerm"] and d["basis"] == "200.00"
    refused(make(jane, "Dnatn", date="2024-01-04", **shares), "amount", "value-missing",
            "Must be the shares' market value on the day.")  # fmt: skip


def test_shares_come_from_a_lot_in_the_account_named(jane):
    food = org(jane, "Food Bank")
    _brk, lot = _brokerage(jane)
    other = new_account(jane, name="Other brokerage", type="brokerage")
    refused(make(jane, "Dnatn", date="2026-10-01", kind="securities", organizationId=food["id"],
                 fromAccountId=other["id"], lotId=lot["lotId"], quantity="1", amount="300"),
            "lotId", "lot-unknown", "Must be a lot in that account.")  # fmt: skip


def test_shares_into_a_fund_leave_the_lot_and_arrive_with_its_basis(jane):
    """S7.9.3: a donor-advised fund funded with shares holds them from their purchase, at
    their basis; the contribution is counted once, at its market value."""
    saved(giving_plan(jane, 2026, targetKind="amount", amount="5000"))
    fund = new_account(jane, name="Giving fund", type="daf", institution="Fidelity Charitable")
    brk, lot = _brokerage(jane)
    d = made(make(jane, "Dnatn", date="2026-10-01", kind="daf-contribution",
                  dafAccountId=fund["id"], fromAccountId=brk["id"], lotId=lot["lotId"],
                  quantity="4", amount="1320"))  # fmt: skip
    assert d["amount"] == "1320.00" and d["basis"] == "400.00" and d["counted"]
    held = jane.get(f"/ui/api/accounts/{fund['id']}/holdings").json()["holdings"][0]
    assert (held["quantity"], [x["acquiredOn"] for x in held["lots"]]) == ("4.0", ["2024-01-05"])
    assert held["lots"][0]["basis"] == "400.00"
    left = jane.get(f"/ui/api/accounts/{brk['id']}/holdings").json()["holdings"][0]
    assert left["quantity"] == "6.0"
    assert jane.get("/ui/api/giving").json()["given"] == "1320.00"


def test_a_donation_made_with_its_acknowledgment_and_a_grant_paid_later(jane):
    """S7.9.2: the acknowledgment's file, kept as it is recorded, marks it received; a
    grant's paid tick is changed after the fact; a file taken away leaves it received."""
    food = org(jane, "Food Bank")
    fund = new_account(jane, name="Giving fund", type="daf")
    rid = jane.post(
        "/ui/api/documents", files={"file": ("ack.pdf", b"%PDF-1.4 thanks", "application/pdf")}
    ).json()["id"]
    g = made(make(jane, "Dnatn", date="2026-04-01", kind="daf-grant", organizationId=food["id"],
                  dafAccountId=fund["id"], amount="300", granted=False,
                  documentIds=[rid]))  # fmt: skip
    assert g["granted"] is False
    g = saved(change(jane, "Dnatn", g, granted=True))
    assert g["granted"] is True
    g = saved(change(jane, "Dnatn", g, documentIds={"add": [], "remove": [rid]}, acknowledged=True))
    assert g["acknowledged"]


def test_only_an_item_over_5000_needs_an_appraisal(jane):
    """S8.9: goods over $500 in the year need Form 8283; each item over $5,000 an appraisal."""
    shop = org(jane, "Goodwill")
    for amount, what in (("6000", "A piano"), ("400", "Two bags of clothes")):
        made(make(jane, "Dnatn", date="2026-05-01", kind="goods", organizationId=shop["id"],
                  amount=amount, description=what))  # fmt: skip
    notes = [plain(n) for n in jane.get("/ui/api/giving").json()["notes"]]
    assert [n for n in notes if "appraisal" in n] == [
        "A piano to Goodwill is over $5,000: it needs a qualified appraisal."
    ]
    assert any("Form 8283" in n for n in notes)


# ---- What a year's giving reads (S7.9.1, S7.9.3, S7.9.4) ----


def test_a_years_giving_and_income_run_from_its_january_1_to_its_december_31(jane):
    """A year's donations and income take its first and last days and nothing either side."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    salary = _cat(jane, "Salary")
    for day, amount in (("2024-12-31", "1"), ("2025-01-01", "20"), ("2025-12-31", "300"),
                        ("2026-01-01", "4000")):  # fmt: skip
        made(make(jane, "Dnatn", date=day, kind="cash", organizationId=food["id"], amount=amount))
        add(jane, bank["id"], amount, day, categoryId=salary)
    rows = jane.get("/ui/api/giving/donations", params={"year": 2025}).json()["items"]
    assert [(d["date"], d["amount"]) for d in rows] == [
        ("2025-12-31", "300.00"),
        ("2025-01-01", "20.00"),
    ]
    assert jane.get("/ui/api/giving", params={"year": 2025}).json()["income"] == "320.00"


def test_a_gift_is_named_by_its_fund_or_organization_and_kept_once_that_is_deleted(server, jane):
    """A contribution is named by its donor-advised fund and any other gift by its
    organization; deleting either keeps the gift. A deleted fund keeps its name, marked
    deleted, for its owner and read as the server (schema.md §6.4, the walk of Dec 3); one who
    reads the plan and was never shown the fund sees "Donor-advised fund" (S7.9.1). A deleted
    organization keeps its name alike, and one never shown it sees "An organization"."""
    fund = new_account(jane, name="Giving fund", type="daf", institution="Fidelity Charitable")
    bank = new_account(jane, name="Checking")
    add(jane, bank["id"], "20000.00", "2026-01-02")
    red = org(jane, "Red Cross")
    made(make(jane, "Dnatn", date="2026-03-01", kind="daf-contribution", dafAccountId=fund["id"],
              fromAccountId=bank["id"], amount="4000"))  # fmt: skip
    made(make(jane, "Dnatn", date="2026-03-02", kind="cash", organizationId=red["id"],
              amount="50"))  # fmt: skip

    def names():
        rows = jane.get("/ui/api/giving/donations").json()["items"]
        return [(d["kind"], d["name"], d["organizationId"]) for d in rows]

    assert names() == [("cash", "Red Cross", red["id"]), ("daf-contribution", "Giving fund", None)]
    saved(remove(jane, "Acct", jane.get(f"/ui/api/accounts/{fund['id']}").json()))
    saved(remove(jane, "Orgzn", red))
    assert names() == [
        ("cash", "Red Cross (deleted)", None),
        ("daf-contribution", "Giving fund (deleted)", None),
    ]
    uid = _uid(jane)
    with server.db.read(unscoped="test") as s:
        assert [g.name for g in giving.donations(s, [uid], 2026)] == [
            "Red Cross (deleted)",
            "Giving fund (deleted)",
        ]
    john, john_id = _john(server)
    plan = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", plan["id"], users={john_id: "read"})
    rows = john.get("/ui/api/giving/donations", params={"plan": plan["id"]}).json()["items"]
    assert [d["name"] for d in rows] == ["An organization", "Donor-advised fund"]


def test_a_gift_to_a_deleted_organization_keeps_its_tax_treatment(server, jane):
    """Deleting an organization never changes a past gift's tax treatment (schema.md §6.4,
    S8.9): a gift to one whose gifts aren't deductible stays apart from the tax book's
    charitable deduction, and one to a charity stays in it, for its owner and for one who
    reads the plan and was never shown either."""
    campaign = org(jane, "Campaign", deductible=False)
    red = org(jane, "Red Cross")
    made(make(jane, "Dnatn", date="2026-03-01", kind="cash", organizationId=campaign["id"],
              amount="300"))  # fmt: skip
    made(make(jane, "Dnatn", date="2026-03-02", kind="cash", organizationId=red["id"],
              amount="50"))  # fmt: skip
    book = made(make(jane, "TaxBk", year=2026, filers=[_uid(jane)]))

    def charitable():
        g = jane.get(f"/ui/api/tax-books/{book['id']}/panels").json()["giving"]
        return Decimal(g["deductibleTotal"]), [d["name"] for d in g["apart"]]

    assert charitable() == (50, ["Campaign"])
    saved(remove(jane, "Orgzn", campaign))
    saved(remove(jane, "Orgzn", red))
    assert charitable() == (50, ["Campaign (deleted)"])
    rows = jane.get("/ui/api/giving/donations").json()["items"]
    assert {d["name"]: d["deductible"] for d in rows} == {
        "Campaign (deleted)": False,
        "Red Cross (deleted)": True,
    }
    john, john_id = _john(server)
    plan = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", plan["id"], users={john_id: "read"})
    rows = john.get("/ui/api/giving/donations", params={"plan": plan["id"]}).json()["items"]
    assert sorted((Decimal(d["amount"]), d["name"], d["deductible"]) for d in rows) == [
        (50, "An organization", True),
        (300, "An organization", False),
    ]


def test_a_gift_takes_no_tax_treatment_from_another_owners_deleted_organization(server, jane):
    """Schema.md §6.4, S8.9: a deleted organization's deductible setting is kept for its own
    gifts, its owner's; read as the server, a gift naming another owner's deleted charity
    (a row no save makes) takes nothing from it, so it is no deductible gift."""
    uid = _uid(jane)
    _, john_id = _john(server)
    with server.db.tx(unscoped="test: a row no save makes") as s:
        theirs = Organization(id=new_id("Orgzn"), ownerId=john_id, name="Their charity")
        s.add(theirs)
        s.flush()
        theirs.mark_deleted(john_id)
        s.add(Donation(id=new_id("Dnatn"), ownerId=uid, date=dt.date(2026, 4, 2), kind="cash",
                       amount=Decimal(500), organizationId=theirs.id))  # fmt: skip
    with server.db.read(unscoped="test") as s:
        d = s.scalars(select(Donation).where(Donation.ownerId == uid)).one()
        assert giving._kept_deductible(s, d) is False
        assert giving.gift(s, d, {}).deductible is False


def test_charitable_spending_is_money_out_named_by_its_payee_or_giving(jane):
    """S7.9.3: spending in a charitable category is a cash gift named by its payee, "Giving"
    without one; nothing or money in (a refund) there is no gift."""
    bank = new_account(jane, name="Checking")
    giving = _cat(jane, "Giving")
    add(jane, bank["id"], "-0.01", "2026-03-01", categoryId=giving)
    add(jane, bank["id"], "-25.00", "2026-03-02", categoryId=giving, payee="Food Bank")
    add(jane, bank["id"], "0.00", "2026-03-03", categoryId=giving, payee="Nothing given")
    add(jane, bank["id"], "0.50", "2026-03-04", categoryId=giving, payee="A refund")
    rows = jane.get("/ui/api/giving/donations").json()["items"]
    assert [(d["date"], d["kind"], d["name"], d["amount"]) for d in rows] == [
        ("2026-03-02", "cash", "Food Bank", "25.00"),
        ("2026-03-01", "cash", "Giving", "0.01"),
    ]


def test_without_a_plan_a_donor_advised_fund_counts_when_funded(jane):
    """S7.9.4: with no plan, money into the fund counts and its grants don't."""
    fund = new_account(jane, name="Giving fund", type="daf")
    bank = new_account(jane, name="Checking")
    add(jane, bank["id"], "20000.00", "2026-01-02")
    library = org(jane, "Library Foundation")
    made(make(jane, "Dnatn", date="2026-03-01", kind="daf-contribution", dafAccountId=fund["id"],
              fromAccountId=bank["id"], amount="4000"))  # fmt: skip
    made(make(jane, "Dnatn", date="2026-06-01", kind="daf-grant", dafAccountId=fund["id"],
              organizationId=library["id"], amount="1000", granted=True))  # fmt: skip
    v = jane.get("/ui/api/giving").json()
    assert v["plan"] is None and v["given"] == "4000.00"


@pytest.mark.parametrize("basis", ["gross", "agi"])
def test_a_typed_income_is_the_plans_whatever_its_transactions(jane, basis):
    """S7.9.1: a plan on gross income or AGI takes the income typed, not the year's income
    transactions."""
    bank = new_account(jane, name="Checking")
    add(jane, bank["id"], "9000.00", "2026-01-02", categoryId=_cat(jane, "Salary"))
    saved(giving_plan(jane, 2026, percent="10", incomeBasis=basis, income="120000"))
    v = jane.get("/ui/api/giving").json()
    assert v["income"] == "120000.00" and v["target"] == "12000.00"


def _uid(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


def test_read_as_the_server_a_years_gifts_leave_out_what_is_deleted(server, jane):
    """The tax panels and the pledge alert read donations as the server, where no access view
    hides a deleted row (S8.9, S7.9.5): a deleted donation, organization or account counts for
    nothing there, as it doesn't for its owner."""
    uid = _uid(jane)
    bank = new_account(jane, name="Checking")
    card = new_account(jane, name="Old savings", type="savings")
    giving_cat, salary = _cat(jane, "Giving"), _cat(jane, "Salary")
    red, parish = org(jane, "Red Cross"), org(jane, "Parish")
    made(make(jane, "Dnatn", date="2026-03-01", kind="cash", organizationId=red["id"],
              amount="50"))  # fmt: skip
    gone = made(make(jane, "Dnatn", date="2026-03-02", kind="cash", organizationId=parish["id"],
                     amount="70"))  # fmt: skip
    add(jane, bank["id"], "-25.00", "2026-03-03", categoryId=giving_cat, payee="Red Cross")
    add(jane, card["id"], "-40.00", "2026-03-04", categoryId=giving_cat, payee="Parish")
    add(jane, bank["id"], "900.00", "2026-01-02", categoryId=salary)
    add(jane, card["id"], "8000.00", "2026-01-02", categoryId=salary)
    saved(remove(jane, "Dnatn", gone))
    saved(remove(jane, "Orgzn", red))
    saved(remove(jane, "Acct", jane.get(f"/ui/api/accounts/{card['id']}").json()))
    with server.db.read(unscoped="test") as s:
        gifts = giving.donations(s, [uid], 2026)
        assert [(g.amount, g.name, g.organization) for g in gifts] == [
            (25, "Red Cross", None),
            (50, "Red Cross (deleted)", None),
        ]
        assert giving.income(s, None, [uid], 2026) == 900
    assert jane.get("/ui/api/giving").json()["income"] == "900.00"


def test_no_income_is_a_decimal_nothing(server, jane):
    """Income worked out from no transactions is Decimal 0, as every sum of money is."""
    with server.db.read(unscoped="test") as s:
        earned = giving.income(s, None, [_uid(jane)], 2026)
    assert earned == 0 and type(earned) is Decimal


def test_a_split_transaction_counts_through_its_parts_in_the_categories_asked_for(server, jane):
    """S7.3.1: a transaction counts in its category, and a split one through its parts, each
    in its own (it has none of its own)."""
    bank = new_account(jane, name="Checking")
    salary, interest = _cat(jane, "Salary"), _cat(jane, "Interest")
    whole = add(jane, bank["id"], "70.00", "2026-03-01", categoryId=salary)
    split = add(jane, bank["id"], "100.00", "2026-03-02", splits=[
        {"categoryId": salary, "amount": "60.00"},
        {"categoryId": interest, "amount": "40.00"},
    ])  # fmt: skip
    year = (dt.date(2026, 1, 1), dt.date(2026, 12, 31))
    with server.db.read(unscoped="test") as s:
        got = giving.parts(s, [bank["id"]], *year, {salary, interest})
        rows = sorted((p.transaction.id, p.amount) for p in got)
        only = sorted((p.transaction.id, p.amount) for p in giving.parts(s, [bank["id"]], *year,
                                                                          {interest}))  # fmt: skip
    assert rows == sorted([(whole["id"], 70), (split["id"], 60), (split["id"], 40)])
    assert only == [(split["id"], 40)]


def test_a_years_income_counts_a_split_by_its_live_parts_within_the_year(jane):
    """S7.3.1, S7.9.1: a split transaction's income is its parts', on the year's days only,
    and a part since taken out counts nothing (the income is worked out as the server, where
    no access view hides it)."""
    bank = new_account(jane, name="Checking")
    salary, interest = _cat(jane, "Salary"), _cat(jane, "Interest")

    def split(amount, day, wage, bonus):
        parts = [{"categoryId": salary, "amount": wage}, {"categoryId": interest, "amount": bonus}]
        return add(jane, bank["id"], amount, day, splits=parts)

    split("50.00", "2025-12-31", "30.00", "20.00")
    paid = split("1000.00", "2026-02-02", "600.00", "400.00")
    assert jane.get("/ui/api/giving").json()["income"] == "1000.00"
    wage, bonus = (
        next(p for p in paid["splits"] if p["categoryId"] == c) for c in (salary, interest)
    )
    ops = [
        {"op": "update", "entity": "Split", "id": wage["id"], "version": wage["version"],
         "fields": {"amount": "1000.00"}},
        {"op": "delete", "entity": "Split", "id": bonus["id"], "version": bonus["version"]},
    ]  # fmt: skip
    r = jane.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text
    assert jane.get("/ui/api/giving").json()["income"] == "1000.00"


def test_a_percentage_target_is_that_share_of_the_income_to_the_dollar(jane):
    """S7.9.2: 15% of $10,003 is $1,500.45, a target of $1,500."""
    saved(giving_plan(jane, 2026, percent="15", incomeBasis="gross", income="10003"))
    assert jane.get("/ui/api/giving").json()["target"] == "1500.00"


# ---- Pledges (S7.9.5) ----


def _pledge(every: str, since: dt.date, amount: str = "100") -> Organization:
    """An organization's pledge as its save leaves it: an amount, its period, and the first day
    of the period it was set in."""
    return Organization(id="Orgzn_food", ownerId="Usr_jane", name="Food Bank",
                        pledge=Decimal(amount), pledgeEvery=every, pledgeFrom=since)  # fmt: skip


def _gave(o: Organization, day: dt.date, amount: str) -> giving.Gift:
    return giving.Gift(None, day, "cash", Decimal(amount), o, o.name, None, False)


@pytest.mark.parametrize(
    ("every", "first"), [("month", dt.date(2026, 5, 1)), ("year", dt.date(2026, 1, 1))]
)
def test_a_pledges_period_begins_on_the_first_of_its_month_or_year(every, first):
    for day in (dt.date(2026, 5, 1), dt.date(2026, 5, 17), dt.date(2026, 5, 31)):
        assert giving.period_of(every, day) == first


def test_this_periods_pledge_is_short_what_was_given_from_its_first_day():
    """S7.9.5, S7.9.6: what is still to give of this month's pledge counts the gifts from its
    1st on, not those before; given in full, nothing is short."""
    food = _pledge("month", dt.date(2026, 1, 1))
    gifts = [_gave(food, dt.date(2026, 2, 28), "15"), _gave(food, dt.date(2026, 3, 1), "40")]
    assert giving.pledge_short(food, gifts, dt.date(2026, 3, 20)) == 60
    more = [*gifts, _gave(food, dt.date(2026, 3, 20), "75")]
    short = giving.pledge_short(food, more, dt.date(2026, 3, 20))
    assert short == 0 and type(short) is Decimal


class _Today(dt.date):
    """A day that ends a count of a pledge's periods asked about it more often than one could
    have: a count that never ends then fails at once, rather than growing until the mutation
    run stops it for its memory and counts it not run (docs/mutation-testing.md)."""

    def __ge__(self, other):
        # `p <= today` asks this first, `today` being a subclass of `p`'s date.
        self.__dict__["asked"] = self.__dict__.get("asked", 0) + 1
        assert self.__dict__["asked"] <= 1000, "a pledge's periods counted without end"
        return super().__ge__(other)


def test_a_monthly_pledge_falls_due_each_25th_across_the_new_year_oldest_paid_first():
    """S7.9.5: a monthly pledge set in November is due from each month's 25th, December's and
    then January's; what was given from its first day on pays the oldest first."""
    food = _pledge("month", dt.date(2025, 11, 1))
    months = [dt.date(2025, 11, 1), dt.date(2025, 12, 1), dt.date(2026, 1, 1), dt.date(2026, 2, 1)]
    assert giving.pledge_unmet(food, [], _Today(2026, 2, 24)) == months[:3]
    assert giving.pledge_unmet(food, [], _Today(2026, 2, 25)) == months
    # $250 given on the day it was set pays November and December, and not a part of January.
    paid = [_gave(food, dt.date(2025, 11, 1), "250")]
    assert giving.pledge_unmet(food, paid, _Today(2026, 2, 25)) == months[2:]


def test_a_yearly_pledge_falls_due_each_december_1():
    """S7.9.5: a yearly pledge is due from December 1 of the year it was set in and of each
    year after."""
    library = _pledge("year", dt.date(2024, 1, 1), "300")
    years = [dt.date(2024, 1, 1), dt.date(2025, 1, 1), dt.date(2026, 1, 1)]
    assert giving.pledge_unmet(library, [], dt.date(2026, 11, 30)) == years[:2]
    assert giving.pledge_unmet(library, [], dt.date(2026, 12, 1)) == years


def test_a_pledge_without_its_period_is_neither_short_nor_due():
    """S7.9.5: a pledge is an amount a month or a year; the save keeps the two together, and
    the pledge's own reading asks for both again (a second guard, kept): an amount with no
    period counts for nothing."""
    food = _pledge("month", dt.date(2024, 1, 1))
    food.pledgeEvery = None
    assert giving.pledge_short(food, [], dt.date(2026, 12, 20)) == 0
    assert giving.pledge_unmet(food, [], dt.date(2026, 12, 20)) == []


# ---- The year's figures (S7.9.4, S7.9.6, S8.9) ----


def test_the_plan_shown_carries_its_target_and_income_as_saved(jane):
    """S7.9.2: the plan on the Giving screen is the one saved: an amount's target and the
    income typed."""
    saved(giving_plan(jane, 2026, targetKind="amount", amount="5000", incomeBasis="gross",
                      income="120000"))  # fmt: skip
    p = jane.get("/ui/api/giving").json()["plan"]
    assert (p["targetKind"], p["amount"], p["incomeBasis"], p["income"]) == (
        "amount",
        "5000.00",
        "gross",
        "120000.00",
    )


def test_a_years_shares_come_largest_first(jane):
    """S7.9.6: what was given to each organization is listed from the most to the least."""
    for name, amount in (("Alpha", "50"), ("Zed", "300"), ("Mid", "100")):
        made(make(jane, "Dnatn", date="2026-03-01", kind="cash",
                  organizationId=org(jane, name)["id"], amount=amount))  # fmt: skip
    shares = jane.get("/ui/api/giving").json()["byOrganization"]
    assert [(x["label"], x["amount"]) for x in shares] == [
        ("Zed", "300.00"),
        ("Mid", "100.00"),
        ("Alpha", "50.00"),
    ]


def test_a_donor_advised_fund_is_its_owners_worth_its_cash_and_shares_with_its_grants(server, jane):
    """S7.9.4: each of the giver's live donor-advised funds, worth its cash and the shares it
    holds at their price, with what went into it and was granted from it that year; a fund
    shared from someone else is theirs, not counted."""
    john, _ = _john(server)
    uid = _uid(jane)
    fund = new_account(jane, name="Giving fund", type="daf")
    new_account(jane, name="Idle fund", type="daf")
    gone = new_account(jane, name="Closed fund", type="daf")
    saved(remove(jane, "Acct", jane.get(f"/ui/api/accounts/{gone['id']}").json()))
    his = new_account(john, name="His fund", type="daf")
    assert share(john, "account", his["id"], users={uid: "read"}).status_code == 200
    bank = new_account(jane, name="Checking")
    add(jane, bank["id"], "20000.00", "2026-01-02")
    brk, lot = _brokerage(jane)
    saved(create(jane, "TyPrc", instrumentId=lot["instrumentId"], date="2026-09-30",
                 close="331.50"))  # fmt: skip
    library = org(jane, "Library Foundation")
    made(make(jane, "Dnatn", date="2026-03-01", kind="daf-contribution", dafAccountId=fund["id"],
              fromAccountId=bank["id"], amount="1000"))  # fmt: skip
    made(make(jane, "Dnatn", date="2026-10-01", kind="daf-contribution", dafAccountId=fund["id"],
              fromAccountId=brk["id"], lotId=lot["lotId"], quantity="4",
              amount="1320"))  # fmt: skip
    made(make(jane, "Dnatn", date="2026-06-01", kind="daf-grant",
                      dafAccountId=fund["id"], organizationId=library["id"], amount="300",
                      granted=True))  # fmt: skip
    with server.db.read(user=uid) as s:
        got = giving.funds(s, [uid], 2026, giving.donations(s, [uid], 2026))
        rows = {f.account.name: (f.balance, f.contributed, f.granted) for f in got}
        kinds = {type(x) for f in got for x in (f.contributed, f.granted)}
    # $700 of cash (1,000 in, 300 granted) and 4 shares at $331.50.
    assert rows == {
        "Giving fund": (Decimal("2026.00"), 2320, 300),
        "Idle fund": (0, 0, 0),
    }
    assert kinds == {Decimal}


def test_a_leap_years_pace_runs_over_its_366_days():
    """S7.9.6: the even pace is the target's share of the year's days gone, a leap year's
    366, to the dollar."""
    assert giving.pace(Decimal(366), dt.date(2024, 12, 31), 2024) == 366
    assert giving.pace(Decimal(366), dt.date(2024, 2, 29), 2024) == 60
    paced = giving.pace(Decimal(365), dt.date(2025, 12, 31), 2025)
    assert paced == 365 and type(paced) is Decimal


def _given(day: dt.date, kind: str, amount: str) -> giving.Gift:
    return giving.Gift(None, day, kind, Decimal(amount), None, "Food Bank", None, False)


def test_the_years_giving_by_month_is_a_running_total_counted_as_the_plan_counts():
    """S7.9.4, S7.9.6: twelve months, January to December, each what was given by its end;
    a plan counting a donor-advised fund when it grants counts its grants, not what went in."""
    plan = GivingPlan(id="GvPln_jane", ownerId="Usr_jane", year=2026, dafCounted="granted")
    gifts = [
        _given(dt.date(2026, 1, 5), "cash", "100"),
        _given(dt.date(2026, 1, 20), "cash", "20"),
        _given(dt.date(2026, 3, 1), "daf-contribution", "1000"),
        _given(dt.date(2026, 3, 2), "daf-grant", "5"),
        _given(dt.date(2026, 12, 31), "cash", "7"),
    ]
    assert giving.by_month(plan, gifts, 2026) == [120, 120] + [125] * 9 + [132]


def _goods(amount: str, what: str = "A sofa", deductible: bool = True) -> giving.Gift:
    shop = Organization(id="Orgzn_shop", ownerId="Usr_jane", name="Goodwill",
                        deductible=deductible)  # fmt: skip
    d = Donation(id="Dnatn_x", ownerId="Usr_jane", date=dt.date(2026, 5, 1), kind="goods",
                 amount=Decimal(amount), description=what)  # fmt: skip
    return giving.Gift(d.id, d.date, "goods", d.amount, shop, shop.name, None, False, d)


def test_form_8283_is_for_deductible_goods_over_500_and_an_appraisal_for_an_item_over_5000():
    """S8.9: Form 8283 goes with the return once the year's deductible goods come to over
    $500 (cash and goods given where it isn't deductible don't count); an appraisal for each
    item over $5,000."""
    cash = giving.Gift(None, dt.date(2026, 5, 1), "cash", Decimal(600), None, "Parish", None,
                       False)  # fmt: skip
    gifts = [_goods("200"), _goods("300"), cash, _goods("6000", "A piano", deductible=False)]
    assert giving.tax_notes(gifts) == []
    notes = giving.tax_notes([_goods("5000"), _goods("5000.01", "A painting")])
    assert [n.plain() for n in notes] == [
        "Goods given this year come to over $500: Form 8283 goes with the return.",
        "A painting to Goodwill is over $5,000: it needs a qualified appraisal.",
    ]


# ---- The plan's checks and the organizations listed (S7.9.1, S7.9.5) ----


def test_a_plan_takes_any_target_and_typed_income_more_than_zero(jane):
    """S7.9.1: a percentage, an amount and a typed income are refused at zero and taken
    from the least above it: 1 is taken."""
    p = saved(_new_plan(jane, year=2026, percent="1", incomeBasis="gross", income="1"))
    assert (p["percent"], p["income"]) == ("1.00", "1.00")
    # An amount's plan has no percentage: switched, the change clears it (R3.11).
    p = saved(change(jane, "GvPln", p, targetKind="amount", amount="1", percent=None))
    assert (p["targetKind"], p["amount"]) == ("amount", "1.00")


def test_a_refused_plan_or_organization_is_its_first_refusals_code_and_words():
    """A refusal of several fields answers, as a whole, with the first one's code and words,
    each at its field beside it (R3.7), as every refusal does."""
    plan = giving_ui.GivingPlanRecord(year=2026, targetKind="amount", incomeBasis="gross")
    with pytest.raises(Problem) as e:
        giving_ui._plan_checked(plan)
    assert (e.value.status, e.value.code, e.value.detail) == (
        422,
        "amount-not-positive",
        "Must be more than zero.",
    )
    assert [x.code for x in e.value.errors] == ["amount-not-positive", "income-missing"]
    with pytest.raises(Problem) as e:
        giving_ui._org_values(giving_ui.OrganizationIn(name=" ", ein="1"))
    assert (e.value.status, e.value.code, e.value.detail) == (
        422,
        "name-missing",
        "This field is required.",
    )
    assert [x.code for x in e.value.errors] == ["name-missing", "ein-invalid"]


def _listed(c, **params) -> list[dict]:
    keys = ("name", "ein", "deductible", "causes", "pledge", "pledgeEvery", "notes", "given")
    items = c.get("/ui/api/giving/organizations", params=params).json()["items"]
    return [{k: o[k] for k in keys} for o in items]


def test_organizations_are_listed_by_name_case_aside_each_as_saved_with_this_years_giving(jane):
    """S7.9.5: without a plan, one's own organizations, in alphabetical order whatever the
    case of their names (a bracket sorts before the letters, as in any list), each as saved
    with what was given to it this year: every gift to it added up."""
    local = org(jane, "[Local] Food Bank", ein="36-2167053", deductible=False,
                causes=["Hunger"], pledge="25", pledgeEvery="month",
                notes="Pledge card in the desk.")  # fmt: skip
    org(jane, "animal Rescue")
    zoo = org(jane, "Zoo Friends")
    for day, amount in (("2026-02-01", "100"), ("2026-03-01", "50.25"), ("2025-12-31", "7")):
        made(make(jane, "Dnatn", date=day, kind="cash", organizationId=zoo["id"], amount=amount))
    made(make(jane, "Dnatn", date="2026-05-01", kind="cash", organizationId=local["id"],
              amount="25"))  # fmt: skip
    assert _listed(jane) == [
        {"name": "[Local] Food Bank", "ein": "36-2167053", "deductible": False,
         "causes": ["Hunger"], "pledge": "25.00", "pledgeEvery": "month",
         "notes": "Pledge card in the desk.", "given": "25.00"},
        {"name": "animal Rescue", "ein": None, "deductible": True, "causes": [], "pledge": None,
         "pledgeEvery": None, "notes": None, "given": "0.00"},
        {"name": "Zoo Friends", "ein": None, "deductible": True, "causes": [], "pledge": None,
         "pledgeEvery": None, "notes": None, "given": "150.25"},
    ]  # fmt: skip


def test_a_plan_shared_from_another_year_lists_its_owners_organizations(server, jane):
    """S7.9.1: a plan chosen, of whatever year, shows its owner's organizations."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2025, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "read"})
    org(jane, "Parish")
    org(john, "Night Shelter")
    assert [o["name"] for o in _listed(john, plan=hers["id"])] == ["Parish"]
    assert [o["name"] for o in _listed(john)] == ["Night Shelter"]


def test_an_organization_of_a_plan_shared_to_read_is_not_changed_even_read_as_the_server(
    server, jane
):
    """S10.3.2: John reads Jane's plan and its organizations; only a writer of it changes one.
    Checked again on the record, so it holds in a session no access view scopes."""
    _, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    parish = org(jane, "Parish")
    share(jane, "giving-plan", hers["id"], users={john_id: "read"})
    with server.db.read(unscoped="test: only the check") as s:
        him = Caller(s.get(User, john_id), None, False)
        with pytest.raises(Problem) as e:
            giving_ui._writable_org(s, him, parish["id"])
        assert (e.value.status, e.value.code, e.value.detail) == (
            403,
            "share-read-only",
            "You can read this organization but not change it.",
        )
    share(jane, "giving-plan", hers["id"], users={john_id: "write"})
    with server.db.read(unscoped="test: only the check") as s:
        him = Caller(s.get(User, john_id), None, False)
        assert giving_ui._writable_org(s, him, parish["id"]).id == parish["id"]


def test_a_contribution_into_a_fund_is_given_to_no_organization_even_naming_one(server, jane):
    """S7.9.4: money put into one's donor-advised fund is given to no organization yet. The
    save refuses an organization on a contribution (the walk of Dec 3); what was given to each
    organization asks the kind again (a second guard, kept), so a row naming one counts for
    nothing there."""
    uid = _uid(jane)
    parish = org(jane, "Parish")
    fund = new_account(jane, name="Giving fund", type="daf")
    made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=parish["id"],
              amount="30"))  # fmt: skip
    with server.db.tx(unscoped="test: a row no save makes") as s:
        s.add(Donation(id=new_id("Dnatn"), ownerId=uid, date=dt.date(2026, 4, 2),
                       kind="daf-contribution", amount=Decimal(500), dafAccountId=fund["id"],
                       organizationId=parish["id"]))  # fmt: skip
    with server.db.read(user=uid) as s:
        assert giving_ui._given_to(s, [uid]) == {parish["id"]: 30}


# ---- A donation as listed, and what recording one makes (S7.9.1, S7.9.3, S7.9.4) ----


def _donations(c, keys, **params) -> list[dict]:
    items = c.get("/ui/api/giving/donations", params=params).json()["items"]
    return [{k: d[k] for k in keys} for d in sorted(items, key=lambda d: d["date"])]


def test_a_donation_is_listed_as_saved_and_counted_as_the_plan_counts(jane):
    """S7.9.3, S7.9.4: each donation is listed with what it was saved with (goods' description,
    shares' symbol and number, notes), counted as the year's plan counts (here a fund when it
    grants, not when it is funded); a gift that is only a transaction in Giving has no record
    of its own, and is its transaction's to change."""
    saved(giving_plan(jane, 2026, targetKind="amount", amount="5000", dafCounted="granted"))
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    fund = new_account(jane, name="Giving fund", type="daf")
    brk, lot = _brokerage(jane)
    made(make(jane, "Dnatn", date="2026-02-01", kind="goods", organizationId=food["id"],
              amount="80", description="A winter coat",
              notes="Document in the drawer."))  # fmt: skip
    made(make(jane, "Dnatn", date="2026-03-01", kind="securities", organizationId=food["id"],
              fromAccountId=brk["id"], lotId=lot["lotId"], quantity="2",
              amount="600"))  # fmt: skip
    made(make(jane, "Dnatn", date="2026-04-01", kind="daf-contribution", dafAccountId=fund["id"],
              fromAccountId=bank["id"], amount="1000"))  # fmt: skip
    made(make(jane, "Dnatn", date="2026-05-01", kind="daf-grant", dafAccountId=fund["id"],
              organizationId=food["id"], amount="300"))  # fmt: skip
    t = add(jane, bank["id"], "-25.00", "2026-06-01", categoryId=_cat(jane, "Giving"),
            payee="Parish")  # fmt: skip
    keys = ("kind", "name", "counted", "description", "symbol", "quantity", "notes")
    assert _donations(jane, keys) == [
        {"kind": "goods", "name": "Food Bank", "counted": True, "description": "A winter coat",
         "symbol": None, "quantity": None, "notes": "Document in the drawer."},
        {"kind": "securities", "name": "Food Bank", "counted": True, "description": None,
         "symbol": "VTI", "quantity": "2.0", "notes": None},
        {"kind": "daf-contribution", "name": "Giving fund", "counted": False,
         "description": None, "symbol": None, "quantity": None, "notes": None},
        {"kind": "daf-grant", "name": "Food Bank", "counted": True, "description": None,
         "symbol": None, "quantity": None, "notes": None},
        {"kind": "cash", "name": "Parish", "counted": True, "description": None, "symbol": None,
         "quantity": None, "notes": None},
    ]  # fmt: skip
    (paid,) = _donations(jane, ("id", "transactionId", "access", "version"), year=2026)[4:]
    assert paid == {
        "id": None,
        "transactionId": t["id"],
        "access": {"mine": True, "writable": True, "deletable": True, "shareable": False,
                   "configurable": True},
        "version": None,
    }  # fmt: skip


def test_recording_a_transaction_as_cash_files_it_under_giving_unless_it_is_split(jane):
    """S7.9.3, S7.3.1: an uncategorized transaction a cash donation records is filed under
    Giving, whatever other transaction is split, and so is one whose parts were all taken out;
    a split one keeps its parts."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    giving_cat, gifts = _cat(jane, "Giving"), _cat(jane, "Gifts")
    parts = [{"categoryId": giving_cat, "amount": "-30.00"}, {"categoryId": gifts,
             "amount": "-20.00"}]  # fmt: skip
    split = add(jane, bank["id"], "-50.00", "2026-04-01", splits=parts)
    plain_txn = add(jane, bank["id"], "-75.00", "2026-04-02")
    unsplit = add(jane, bank["id"], "-40.00", "2026-04-03", splits=[
        parts[0], {"categoryId": gifts, "amount": "-10.00"}])  # fmt: skip
    ops = [
        {"op": "delete", "entity": "Split", "id": p["id"], "version": p["version"]}
        for p in unsplit["splits"]
    ]
    r = jane.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text
    for t in (split, plain_txn, unsplit):
        made(make(jane, "Dnatn", date=t["date"], kind="cash", organizationId=food["id"],
                  transactionId=t["id"]))  # fmt: skip
    got = {
        t["id"]: jane.get(f"/ui/api/transactions/{t['id']}").json()
        for t in (split, plain_txn, unsplit)
    }
    assert got[split["id"]]["categoryId"] is None
    assert len(got[split["id"]]["splits"]) == 2
    assert got[plain_txn["id"]]["categoryId"] == giving_cat
    assert got[unsplit["id"]]["categoryId"] == giving_cat


def test_what_a_donation_pays_is_made_by_its_recorder_and_paid_to_whom_it_was_given(server, jane):
    """S7.9.1, S7.9.3: the transactions a donation makes in the plan owner's accounts are
    paid to the organization, to the fund, or into the fund from the account it came from,
    and are made by whoever recorded it: here John, writing Jane's plan."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "write"})
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Jane's checking")
    fund = new_account(jane, name="Jane's fund", type="daf")
    for a in (bank, fund):
        share(jane, "account", a["id"], users={john_id: "write"})
    paid = made(make(john, "Dnatn", planId=hers["id"], date="2026-04-01", kind="cash",
                     organizationId=food["id"], fromAccountId=bank["id"], amount="30"))  # fmt: skip
    funded = made(make(john, "Dnatn", planId=hers["id"], date="2026-04-02",
                       kind="daf-contribution", dafAccountId=fund["id"],
                       fromAccountId=bank["id"], amount="100"))  # fmt: skip
    granted = made(make(john, "Dnatn", planId=hers["id"], date="2026-04-03", kind="daf-grant",
                        dafAccountId=fund["id"], organizationId=food["id"],
                        amount="40"))  # fmt: skip
    out = paid["transactionId"], funded["transactionId"], granted["transactionId"]
    with server.db.read(unscoped="test: who made the rows") as s:
        rows = [s.get(Transaction, x) for x in out]
        into = s.get(Transaction, rows[1].transferId)
        made_by = {t.createdById for t in (*rows, into)}
        payees = [t.payee for t in (*rows, into)]
    assert payees == ["Food Bank", "Jane's fund", "Food Bank", "Jane's checking"]
    assert made_by == {john_id}


def test_a_donation_into_anothers_plan_draws_only_on_the_owners_accounts_the_writer_changes(
    server, jane
):
    """S7.9.1: into Jane's plan, John pays from one of her accounts he may change, or none:
    his own, one of hers he can't see and one that isn't there are each refused at the field
    in the same words, which never name her."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "write"})
    food = org(jane, "Food Bank")
    unseen = new_account(jane, name="Jane's savings", type="savings")
    his = new_account(john, name="John's checking")
    cash = {"date": "2026-04-01", "kind": "cash", "organizationId": food["id"], "amount": "30"}
    for account_id in (his["id"], unseen["id"], new_id("Acct")):
        refused(make(john, "Dnatn", planId=hers["id"], fromAccountId=account_id, **cash),
                "fromAccountId", "account-not-plans",
                "Must be one of the plan owner's accounts you can change, or none.")  # fmt: skip


def test_ones_own_donation_draws_only_on_an_account_one_may_change(server, jane):
    """S7.9.3, S10.3.2: Jane's own donation pays from an account she may change; one John
    shares with her to read is refused."""
    john, _ = _john(server)
    food = org(jane, "Food Bank")
    his = new_account(john, name="John's checking")
    share(john, "account", his["id"], users={_uid(jane): "read"})
    r = make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
             fromAccountId=his["id"], amount="30")  # fmt: skip
    assert r.status_code == 403, r.text
    (e,) = r.json()["errors"]
    assert (e["code"], e["message"]) == (
        "share-read-only",
        "You can read this account but not change it.",
    )


# ---- Shares given (S7.9.3, S2.2, S2.3) ----


def _bought(c, name="Brokerage"):
    brk = new_account(c, name=name, type="brokerage")
    buy = add(c, brk["id"], "-1000.00", "2024-01-05", kind="buy", symbol="VTI", quantity="10",
              price="100")  # fmt: skip
    (lot,) = c.get(f"/ui/api/accounts/{brk['id']}/holdings").json()["holdings"][0]["lots"]
    return brk, buy, lot


def test_shares_given_are_more_than_none_and_up_to_what_their_lot_still_holds(jane):
    """S7.9.3, R3.11: the shares given from a lot are more than none, left out or not, and no
    more than it holds that day: one share, then the nine left, and none once it is given
    away whole."""
    food = org(jane, "Food Bank")
    brk, _, lot = _bought(jane)
    shares = {"date": "2026-10-01", "kind": "securities", "organizationId": food["id"],
              "fromAccountId": brk["id"], "lotId": lot["lotId"], "amount": "300"}  # fmt: skip
    for qty in (None, "0", "10.5"):
        refused(make(jane, "Dnatn", **shares, quantity=qty), "quantity", "quantity-over-lot",
                "Too much: at most what the lot still holds.")  # fmt: skip
    for qty in ("1", "9"):
        assert made(make(jane, "Dnatn", **shares, quantity=qty))["quantity"] == f"{qty}.0"
    refused(make(jane, "Dnatn", **shares, quantity="1"), "quantity", "quantity-over-lot",
            "Too much: at most what the lot still holds.")  # fmt: skip


def test_shares_given_leave_as_shares_out_to_whom_they_were_given_by_the_method_of_their_day(
    jane,
):
    """S7.9.3, S2.3: shares given leave their account as a transfer out of no money, paid to
    the organization; the gift keeps the method it was made by, so once its lot is picked
    away (its buy typed again as fewer shares) it takes its lots first in, whatever the
    account's method has become."""
    food = org(jane, "Food Bank")
    brk, buy, lot = _bought(jane)
    d = made(make(jane, "Dnatn", date="2026-10-01", kind="securities", organizationId=food["id"],
                  fromAccountId=brk["id"], lotId=lot["lotId"], quantity="2",
                  amount="600"))  # fmt: skip
    out = jane.get(f"/ui/api/transactions/{d['transactionId']}").json()
    keys = ("kind", "amount", "payee", "symbol", "quantity", "transferId")
    assert {k: out[k] for k in keys} == {
        "kind": "transfer-out", "amount": "0.00", "payee": "Food Bank", "symbol": "VTI",
        "quantity": "-2.0", "transferId": None,
    }  # fmt: skip
    saved(edit(jane, "Acct", f"/ui/api/accounts/{brk['id']}", lotMethod="lifo"))
    r = edit(jane, "Txn", f"/ui/api/transactions/{buy['id']}", quantity="1", amount="-100.00")
    assert asked(r) == ["picks-dropped"]
    assert r.json()["asks"][0]["message"] == (
        "The sale of 2 VTI on Oct 1, 2026 picks lots of this trade: its picks go, and it takes"
        " its lots first in, first out."
    )


def _basis_missing(c) -> list[tuple]:
    attention = c.get("/ui/api/dashboard").json()["attention"]
    return [(a["text"], a["count"]) for a in attention if a["kind"] == "basis-missing"]


def test_shares_into_a_fund_arrive_as_shares_in_from_their_account_with_the_lots_basis(jane):
    """S7.9.3, S2.2: shares put into a donor-advised fund arrive as a transfer in of no money
    from the account they left, paired with its transfer out, their lot's share of its basis
    with them; shares from a lot without a basis arrive without one, and each lot without a
    basis is one the dashboard asks for (S12.11)."""
    fund = new_account(jane, name="Giving fund", type="daf")
    brk, _, lot = _bought(jane)
    d = made(make(jane, "Dnatn", date="2026-10-01", kind="daf-contribution",
                  dafAccountId=fund["id"], fromAccountId=brk["id"], lotId=lot["lotId"],
                  quantity="4", amount="1320"))  # fmt: skip
    out = jane.get(f"/ui/api/transactions/{d['transactionId']}").json()
    into = jane.get(f"/ui/api/transactions/{out['transferId']}").json()
    keys = ("accountId", "kind", "amount", "payee", "symbol", "quantity", "costBasis",
            "transferId")  # fmt: skip
    assert {k: into[k] for k in keys} == {
        "accountId": fund["id"], "kind": "transfer-in", "amount": "0.00", "payee": "Brokerage",
        "symbol": "VTI", "quantity": "4.0", "costBasis": "400.00", "transferId": out["id"],
    }  # fmt: skip
    assert _basis_missing(jane) == []
    # Shares moved in with no basis typed: the lot has none, and the fund's share of it none.
    other = new_account(jane, name="Old broker", type="brokerage")
    add(jane, other["id"], "0.00", "2026-02-02", kind="transfer-in", symbol="KO", quantity="5")
    (bare,) = jane.get(f"/ui/api/accounts/{other['id']}/holdings").json()["holdings"][0]["lots"]
    d = made(make(jane, "Dnatn", date="2026-10-01", kind="daf-contribution",
                  dafAccountId=fund["id"], fromAccountId=other["id"], lotId=bare["lotId"],
                  quantity="2", amount="140"))  # fmt: skip
    assert (d["basis"], d["amount"]) == (None, "140.00")
    out = jane.get(f"/ui/api/transactions/{d['transactionId']}").json()
    assert jane.get(f"/ui/api/transactions/{out['transferId']}").json()["costBasis"] is None
    assert _basis_missing(jane) == [("2 lots without a cost basis", 2)]


def test_a_gift_of_shares_to_an_organization_names_no_fund(jane):
    """R3.11 (GH #755): a save sending a field its kind doesn't have is refused at that field;
    shares given to an organization (S7.9.3) go to it, not into a donor-advised fund."""
    food = org(jane, "Food Bank")
    fund = new_account(jane, name="Giving fund", type="daf")
    brk, _, lot = _bought(jane)
    r = make(jane, "Dnatn", date="2026-10-01", kind="securities", organizationId=food["id"],
             dafAccountId=fund["id"], fromAccountId=brk["id"], lotId=lot["lotId"],
             quantity="2", amount="600")  # fmt: skip
    refused(r, "dafAccountId", "not-of-kind", "Not a field of the kind chosen.")


# ---- What recording a donation takes and makes (S7.9.1, S7.9.2, S7.9.3, R3.11) ----


def test_a_donation_takes_any_amount_more_than_zero(jane):
    """S7.9.3, R3.11: a donation's amount is refused at zero and taken from the least above
    it: 1 is taken."""
    food = org(jane, "Food Bank")
    d = made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  amount="1"))  # fmt: skip
    assert d["amount"] == "1.00"


def test_a_refused_donation_is_its_first_refusals_code_and_words():
    """A refusal of several fields answers, as a whole, with the first one's code and words,
    each at its field beside it (R3.7), as every refusal does. The checks read nothing, so
    neither a session nor a caller is given."""
    body = giving_ui.DonationRecord(date=dt.date(2026, 4, 1), kind="barter", amount=Decimal(0))
    with pytest.raises(Problem) as e:
        giving_ui._record(None, None, body, "Dnatn_x")
    assert (e.value.status, e.value.code, e.value.detail) == (
        422,
        "donation-kind-invalid",
        "Must be one of the kinds of donation.",
    )
    assert [x.code for x in e.value.errors] == [
        "donation-kind-invalid",
        "organization-missing",
        "amount-not-positive",
    ]


def test_a_donation_into_anothers_plan_names_only_the_owners_fund_and_transactions(server, jane):
    """S7.9.1: into Jane's plan, John names one of her funds he may change as its fund, and
    records a transaction in one of her accounts he may change: his own fund and a
    transaction of his own are each refused at their field, in words that never name her."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "write"})
    food = org(jane, "Food Bank")
    his_fund = new_account(john, name="John's fund", type="daf")
    his_bank = new_account(john, name="John's checking")
    t = add(john, his_bank["id"], "-30.00", "2026-04-01")
    gift = {"planId": hers["id"], "date": "2026-04-01", "organizationId": food["id"]}
    refused(make(john, "Dnatn", **gift, kind="daf-grant", dafAccountId=his_fund["id"],
                 amount="30"), "dafAccountId", "fund-not-plans",
            "Must be one of the plan owner's donor-advised funds you can change.")  # fmt: skip
    refused(make(john, "Dnatn", **gift, kind="cash", transactionId=t["id"]), "transactionId",
            "transaction-not-plans",
            "Must be a transaction in one of the plan owner's accounts you can "
            "change.")  # fmt: skip


def test_money_given_from_an_account_is_filed_under_giving_and_into_a_fund_is_a_transfer(jane):
    """S7.9.3, S7.2: cash and a QCD paid from an account leave it as a withdrawal in Giving,
    which carries the charitable tag; money put into a donor-advised fund leaves as a
    transfer, in no category (it is given when the plan says, S7.9.4)."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    ira = new_account(jane, name="IRA", type="ira")
    fund = new_account(jane, name="Giving fund", type="daf")
    paid = [
        made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  fromAccountId=bank["id"], amount="40")),
        made(make(jane, "Dnatn", date="2026-04-02", kind="qcd", organizationId=food["id"],
                  fromAccountId=ira["id"], amount="500")),
        made(make(jane, "Dnatn", date="2026-04-03", kind="daf-contribution",
                  dafAccountId=fund["id"], fromAccountId=bank["id"], amount="100")),
    ]  # fmt: skip
    keys = ("accountId", "kind", "amount", "categoryId")
    out = [jane.get(f"/ui/api/transactions/{d['transactionId']}").json() for d in paid]
    giving_cat = _cat(jane, "Giving")
    assert [tuple(t[k] for k in keys) for t in out] == [
        (bank["id"], "withdrawal", "-40.00", giving_cat),
        (ira["id"], "withdrawal", "-500.00", giving_cat),
        (bank["id"], "transfer", "-100.00", None),
    ]


def test_a_contribution_paid_from_no_account_is_recorded_without_a_transaction(jane):
    """S7.9.1: a donation is paid from one of the owner's accounts or from none, recorded
    without a transaction: a contribution named only by its fund takes nothing out of it."""
    fund = new_account(jane, name="Giving fund", type="daf")
    d = made(make(jane, "Dnatn", date="2026-04-01", kind="daf-contribution",
                  dafAccountId=fund["id"], amount="100"))  # fmt: skip
    assert d["transactionId"] is None
    assert jane.get("/ui/api/transactions", params={"account": fund["id"]}).json()["items"] == []


def test_a_donation_keeps_the_account_it_was_paid_from(jane):
    """S7.9.2: recorded, a donation changes only after the fact: sent again with the account
    it was paid from, beside a note, it is no change to what was recorded; another account
    is refused."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    savings = new_account(jane, name="Savings", type="savings")
    d = made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  fromAccountId=bank["id"], amount="40"))  # fmt: skip
    d = saved(change(jane, "Dnatn", d, fromAccountId=bank["id"], notes="Thanked."))
    assert d["notes"] == "Thanked."
    refused(change(jane, "Dnatn", d, fromAccountId=savings["id"]), "fromAccountId",
            "donation-fixed", "Recorded, a donation changes only after the fact.")  # fmt: skip


def test_a_gift_of_shares_names_the_lot_they_come_from(jane):
    """S7.9.3: appreciated securities are shares from a lot; without one no shares are
    given, and a blank amount is never read as $0 (R3.11) (GH #758)."""
    food = org(jane, "Food Bank")
    brk, _, _ = _bought(jane)
    r = make(jane, "Dnatn", date="2026-10-01", kind="securities", organizationId=food["id"],
             fromAccountId=brk["id"])  # fmt: skip
    refused(r, "lotId", "lot-missing", "This field is required.")


def test_only_a_grant_says_whether_it_was_paid(jane):
    """R3.11 (GH #755): a save sending a field its kind doesn't have is refused at that field;
    only a grant is paid by its fund later (S7.9.2)."""
    food = org(jane, "Food Bank")
    r = make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
             amount="50", granted=True)  # fmt: skip
    refused(r, "granted", "not-of-kind", "Not a field of the kind chosen.")


@pytest.mark.parametrize(
    "kind,field",
    [
        ("daf-contribution", "organizationId"),
        ("cash", "dafAccountId"),
        ("daf-grant", "lotId"),
        ("qcd", "quantity"),
        ("cash", "description"),
    ],
)
def test_a_field_a_donations_type_doesnt_have_is_refused_at_it(jane, kind, field):
    """R3.11 (GH #755): a contribution goes to no organization yet (the walk of Dec 3), only a
    contribution and a grant name a fund, shares come only from a lot given or put into a
    fund, and only goods are described (S7.9.3): each sent with another type is refused at it,
    with every other refusal found."""
    food = org(jane, "Food Bank")
    fund = new_account(jane, name="Giving fund", type="daf")
    _, _, lot = _bought(jane)
    own = {"organizationId": food["id"]} if kind != "daf-contribution" else {}
    if kind.startswith("daf-"):
        own["dafAccountId"] = fund["id"]
    sent = {"organizationId": food["id"], "dafAccountId": fund["id"], "lotId": lot["lotId"],
            "quantity": "2", "description": "A sofa"}[field]  # fmt: skip
    r = make(jane, "Dnatn", date="2026-04-01", kind=kind, amount="50",
             **{**own, field: sent})  # fmt: skip
    refused(r, field, "not-of-kind", "Not a field of the kind chosen.")
    assert [e["field"] for e in r.json()["errors"]] == [field]


@pytest.mark.parametrize("kind", ["goods", "daf-grant"])
def test_goods_and_a_grant_name_no_account_they_were_paid_from(jane, kind):
    """R3.11 (GH #755, #759): a save sending a field its kind doesn't have is refused at that
    field; goods are given, not paid for (S7.9.3), and a grant is paid by its fund. Nothing is
    drawn from the account."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    fund = new_account(jane, name="Giving fund", type="daf")
    own = {"description": "A sofa"} if kind == "goods" else {"dafAccountId": fund["id"]}
    r = make(jane, "Dnatn", date="2026-04-01", kind=kind, organizationId=food["id"],
             fromAccountId=bank["id"], amount="300", **own)  # fmt: skip
    refused(r, "fromAccountId", "not-of-kind", "Not a field of the kind chosen.")
    assert jane.get(f"/ui/api/transactions?account={bank['id']}").json()["items"] == []


@pytest.mark.parametrize("kind", ["goods", "securities", "qcd", "daf-contribution", "daf-grant"])
def test_a_transaction_recorded_elsewhere_is_cash_given_alone(jane, kind):
    """R3.11 (GH #755): a transaction recorded elsewhere is recorded as cash given (S7.3.1):
    sent with any other type, it is refused at it, never taken and dropped."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    fund = new_account(jane, name="Giving fund", type="daf")
    t = add(jane, bank["id"], "-75.00", "2026-04-01")
    own = {"organizationId": food["id"]} if kind != "daf-contribution" else {}
    if kind.startswith("daf-"):
        own["dafAccountId"] = fund["id"]
    if kind == "goods":
        own["description"] = "A sofa"
    r = make(jane, "Dnatn", date="2026-04-01", kind=kind, amount="75", transactionId=t["id"],
             **own)  # fmt: skip
    assert ("transactionId", "not-of-kind") in [
        (e["field"], e["code"]) for e in r.json()["errors"]
    ], r.text


def test_cash_from_a_transaction_names_no_account_it_was_paid_from(jane):
    """R3.11: cash recorded from a transaction is paid as that transaction was (S7.3.1): an
    account sent with it is refused at it, and nothing more is drawn."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    t = add(jane, bank["id"], "-75.00", "2026-04-01")
    r = make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
             transactionId=t["id"], fromAccountId=bank["id"])  # fmt: skip
    refused(r, "fromAccountId", "not-of-kind", "Not a field of the kind chosen.")
    assert len(jane.get(f"/ui/api/transactions?account={bank['id']}").json()["items"]) == 1


@pytest.mark.parametrize("amount", ["0", "-5"])
def test_an_amount_typed_with_a_transaction_is_more_than_zero(jane, amount):
    """R3.11: a transaction recorded gives its own amount when none is typed; one typed is
    more than zero, never read as the transaction's."""
    food = org(jane, "Food Bank")
    bank = new_account(jane, name="Checking")
    t = add(jane, bank["id"], "-75.00", "2026-04-01")
    r = make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
             transactionId=t["id"], amount=amount)  # fmt: skip
    refused(r, "amount", "amount-not-positive", "Must be more than zero.")
    given = make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                 transactionId=t["id"])  # fmt: skip
    assert given.status_code == 200, given.text
    assert given.json()["amount"] in ("75.00", 75)


def test_shares_given_at_a_typed_value_of_nothing_are_refused_at_it(jane):
    """R3.11: shares from a lot give their market value when none is typed; one typed is more
    than zero, never taken as a gift of nothing."""
    food = org(jane, "Food Bank")
    brk, _, lot = _bought(jane)
    r = make(jane, "Dnatn", date="2026-10-01", kind="securities", organizationId=food["id"],
             fromAccountId=brk["id"], lotId=lot["lotId"], quantity="1", amount="0")  # fmt: skip
    refused(r, "amount", "amount-not-positive", "Must be more than zero.")


def test_how_often_left_blank_without_a_pledge_is_kept_as_none():
    """R3.11: a draft holds a blank how-often beside no pledge, which isn't sending it, so the
    organization keeps none, as one sent without."""
    body = giving_ui.OrganizationIn(name="Food bank", pledgeEvery="")
    assert giving_ui._org_values(body)["pledgeEvery"] is None
