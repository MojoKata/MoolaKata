"""Tax-aware buckets through the API (requirements S6.5): what a retirement's accounts put in
each bucket, a 401(k)'s Roth part, a typed amount's three amounts, the rates and the Draw From
order as saved and refused, and what the answer and its chart say, to its owner and to one
shared it."""

from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import change, make, saved
from test_projection_edges import (
    RETIRE,
    TYPED,
    TYPED_RET,
    _closed,
    _named,
    _prepared,
    _retire,
    closes,  # noqa: F401 - the fixture the tests below use
    made,
)
from test_projections import T0

from moolakata import clock
from moolakata.projections import engine


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane", born=1979)
    yield sign_in(server, "jane")
    clock.fix(None)


def refused(r, field: str, code: str) -> None:
    assert r.status_code == 422, r.text
    assert (field, code) in [(e["field"], e["code"]) for e in r.json()["errors"]], r.text


def _accounts(server, jane):
    """A brokerage account's cash and shares bought for $1,000 that close at $1,100, a 401(k)
    of $10,000 and a Roth IRA of $2,000."""
    from test_accounts import add, new_account

    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2026-10-01")
    add(jane, brk["id"], "-1000.00", "2026-10-01", kind="buy", symbol="VTI", quantity="10",
        price="100")  # fmt: skip
    _closed(server, brk["id"], {"VTI": "110"})
    k401 = new_account(jane, name="Acme 401(k)", type="401k")
    add(jane, k401["id"], "10000.00", "2026-10-01")
    roth = new_account(jane, name="Roth IRA", type="roth-ira")
    add(jane, roth["id"], "2000.00", "2026-10-01")
    return brk, k401, roth


@pytest.mark.usefixtures("closes")
def test_accounts_fill_their_buckets_a_401k_roth_part_tax_free(server, jane):
    """S6.5.1, S6.5.2: a brokerage account is taxable, its basis its lots' and its cash; a
    401(k) tax-deferred but for its Roth part; a Roth IRA tax-free. The answer names the taxes
    and the first RMD, Jane's at 75 (born 1979); the chart's first year is today's money."""
    brk, k401, roth = _accounts(server, jane)
    ids = [brk["id"], k401["id"], roth["id"]]
    p = made(_retire(jane, {"kind": "accounts", "ids": ids}, rothPart={k401["id"]: 25}))
    prep, _ = _prepared(server, p)
    held = prep.plan.buckets
    assert (held.taxable, held.basis, held.deferred, held.free) == (10100.0, 10000.0, [7500.0],
                                                                  4500.0)  # fmt: skip
    res = p["result"]
    assert res["rothAccounts"] == [{"id": k401["id"], "name": "Acme 401(k)"}]
    assert [res["buckets"][k][0] for k in engine.BUCKETS] == [
        Decimal("10100.00"), Decimal("7500.00"), Decimal("4500.00"),
    ]  # fmt: skip
    a = res["answer"]
    assert a["rmd"] == {"year": 2054, "name": prep.people[0]["name"], "age": 75}
    assert a["taxes"] > 0


def test_no_tax_deferred_money_takes_no_rmd_and_zero_rates_pay_no_tax(jane):
    p = made(_retire(jane, overrides={"incomeTaxRate": 0, "gainsTaxRate": 0}))
    a = p["result"]["answer"]
    assert a["rmd"] is None and a["taxes"] == 0
    assert p["result"]["assumptions"]["incomeTaxRate"] == 0


def test_a_retirements_typed_amount_is_three_a_blank_none(server, jane):
    """S6.5.1, R3.11: one amount per bucket, a blank none; the single amount of another goal
    is not of its kind, nor are the three of another goal's."""
    p = made(_retire(jane, {"kind": "typed", "deferred": 300, "free": "200.50"}))
    prep, _ = _prepared(server, p)
    assert (prep.plan.buckets.taxable, prep.plan.buckets.deferred, prep.plan.buckets.free) == (
        0.0, [300.0], 200.5,
    )  # fmt: skip
    assert p["result"]["start"] == Decimal("500.50")
    refused(_retire(jane, {"kind": "typed", "amount": 500}), "builtOn.amount", "field-not-of-kind")
    refused(_retire(jane, {"kind": "typed", "free": "lots"}), "builtOn.free", "amount-not-amount")
    refused(_retire(jane, {"kind": "typed", "taxable": -1}), "builtOn.taxable", "amount-not-amount")
    saving = {"target": 1000, "date": "2030-01-01", "monthly": 0, "fees": 0.1}
    refused(make(jane, "Prjct", name="Car", goal="savings", builtOn={**TYPED, "taxable": 1},
                 inputs=saving), "builtOn.taxable", "field-not-of-kind")  # fmt: skip


def test_nothing_typed_is_nothing_held(jane):
    p = made(_retire(jane, {"kind": "typed"}))
    assert p["result"]["start"] == 0


@pytest.mark.usefixtures("closes")
def test_a_roth_part_is_of_a_401k_it_is_built_on(server, jane):
    """S6.5.1: a Roth part of an account that is not a 401(k), or one it is not built on, is
    refused at it, never kept unread; a typed amount has no 401(k)."""
    brk, k401, _ = _accounts(server, jane)
    on = {"kind": "accounts", "ids": [brk["id"]]}
    refused(_retire(jane, on, rothPart={brk["id"]: 10}), f"inputs.rothPart.{brk['id']}",
            "roth-part-unknown")  # fmt: skip
    refused(_retire(jane, on, rothPart={k401["id"]: 10}), f"inputs.rothPart.{k401['id']}",
            "roth-part-unknown")  # fmt: skip
    refused(_retire(jane, rothPart={k401["id"]: 10}), f"inputs.rothPart.{k401['id']}",
            "roth-part-unknown")  # fmt: skip
    refused(_retire(jane, on, rothPart={k401["id"]: 101}), f"inputs.rothPart.{k401['id']}",
            "input-percent-invalid")  # fmt: skip


def test_the_draw_from_order_is_saved_and_one_not_of_the_three_refused(server, jane):
    p = made(_retire(jane, drawFrom=["free", "deferred", "taxable"]))
    prep, _ = _prepared(server, p)
    assert prep.plan.buckets.order == ("free", "deferred", "taxable")
    refused(_retire(jane, drawFrom=["free", "free", "taxable"]), "inputs.drawFrom",
            "draw-from-invalid")  # fmt: skip
    refused(_retire(jane, drawFrom=None, rothPart="x"), "inputs.rothPart", "input-not-group")


@pytest.mark.parametrize("goal", ["savings", "education"])
def test_another_goal_reads_no_draw_from_order_and_no_tax_rate(jane, goal):
    from test_projection_edges import SCHOOLING, SPENT

    me = jane.get("/ui/api/profile").json()["personId"]
    inputs = (
        {"target": 1000, "date": "2030-01-01", **SPENT}
        if goal == "savings"
        else {"beneficiary": {"kind": "person", "id": me}, **SCHOOLING, "firstYear": 2040,
              **SPENT}
    )  # fmt: skip
    r = make(jane, "Prjct", name="Goal", goal=goal, builtOn=TYPED,
             inputs={**inputs, "drawFrom": ["taxable", "deferred", "free"]})  # fmt: skip
    refused(r, "inputs.drawFrom", "field-not-of-kind")
    r = make(jane, "Prjct", name="Goal", goal=goal, builtOn=TYPED,
             inputs={**inputs, "overrides": {"incomeTaxRate": 10}})  # fmt: skip
    refused(r, "inputs.overrides.incomeTaxRate", "input-unknown")
    p = made(make(jane, "Prjct", name="Goal", goal=goal, builtOn=TYPED, inputs=inputs))
    assert "buckets" not in p["result"] and "taxes" not in p["result"]["answer"]


@pytest.mark.usefixtures("closes")
def test_one_shared_a_retirement_but_not_its_accounts_sees_the_answer_not_the_buckets(server, jane):
    """S6.5.5, S6.1: the buckets are what its accounts hold by type: one shared the projection
    and not every account sees its taxes and its RMDs, and no Balance by Bucket, nor which
    401(k)s it is built on."""
    from edits import share

    brk, k401, roth = _accounts(server, jane)
    p = made(_retire(jane, {"kind": "accounts", "ids": [brk["id"], k401["id"], roth["id"]]}))
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    theirs = sign_in(server, "john").get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert "buckets" not in theirs and theirs["rothAccounts"] == []
    assert theirs["answer"]["taxes"] == p["result"]["answer"]["taxes"]
    assert theirs["answer"]["rmd"] == p["result"]["answer"]["rmd"]


def test_a_rate_of_its_own_moves_the_taxes(jane, monkeypatch):
    """S6.3, S6.5.2: the set's rates, or the projection's own in their place. Both draw the
    same paths, so the rate alone tells them apart: a projection's seed is of its own id, and
    one median run's taxes differ more from one seed to another than the rates move them."""
    monkeypatch.setattr(engine, "seed_of", lambda *parts: 42)
    built = {**TYPED_RET, "deferred": 400000}
    low = made(_retire(jane, built, overrides={"incomeTaxRate": 10}))["result"]["answer"]
    high = made(_retire(jane, built, overrides={"incomeTaxRate": 40}))["result"]["answer"]
    assert 0 < low["taxes"] < high["taxes"]
    assert high["chance"] <= low["chance"]


def test_a_saved_retirement_keeps_its_bucket_inputs(jane):
    p = made(_retire(jane, drawFrom=["deferred", "taxable", "free"],
                     overrides={"gainsTaxRate": 20}))  # fmt: skip
    again = saved(change(jane, "Prjct", p, inputs=_named(jane, {**RETIRE,
                         "drawFrom": ["deferred", "free", "taxable"]})))  # fmt: skip
    assert again["inputs"]["drawFrom"] == ["deferred", "free", "taxable"]


@pytest.mark.usefixtures("closes")
def test_every_employer_plan_takes_a_roth_part(server, jane):
    """S6.5.1: a 403(b) and a 457(b), as a 401(k), each may have a Roth part; an IRA may not."""
    from test_accounts import add, new_account

    plans = {}
    for kind in ("403b", "457b", "ira"):
        plans[kind] = new_account(jane, name=f"Plan {kind}", type=kind)
        add(jane, plans[kind]["id"], "1000.00", "2026-10-01")
    on = {"kind": "accounts", "ids": [a["id"] for a in plans.values()]}
    roth = {plans["403b"]["id"]: 50, plans["457b"]["id"]: 100}
    p = made(_retire(jane, on, rothPart=roth))
    prep, _ = _prepared(server, p)
    assert (prep.plan.buckets.deferred, prep.plan.buckets.free) == ([1500.0], 1500.0)
    assert {a["name"] for a in p["result"]["rothAccounts"]} == {"Plan 403b", "Plan 457b"}
    refused(_retire(jane, on, rothPart={plans["ira"]["id"]: 10}),
            f"inputs.rothPart.{plans['ira']['id']}", "roth-part-unknown")  # fmt: skip


COUPLE = [{"personId": "@me", "retireAge": 62}, {"personId": "@jim", "retireAge": 62}]


def test_a_couples_typed_tax_deferred_money_is_whose_it_is_chosen(server, jane):
    """S6.5.1: the typed tax-deferred money is the person chosen's, the first person's when
    none is: its RMDs start at their age."""
    built = {"kind": "typed", "deferred": 300000}
    first = made(_retire(jane, built, people=COUPLE))
    prep, _ = _prepared(server, first)
    assert prep.plan.buckets.deferred == [300000.0, 0.0]
    jims = saved(change(jane, "Prjct", first, builtOn={**built, "whose": 1}))
    prep, _ = _prepared(server, jims)
    assert prep.plan.buckets.deferred == [0.0, 300000.0]
    assert jims["result"]["answer"]["rmd"]["name"] == "Jim"


@pytest.mark.parametrize("whose", [2, -1, True, "1", 0.5])
def test_whose_is_one_of_its_people(jane, whose):
    built = {"kind": "typed", "deferred": 1, "whose": whose}
    refused(_retire(jane, built, people=COUPLE), "builtOn.whose", "person-not-of-projection")


def test_whose_is_of_a_retirements_typed_amount_alone(jane):
    refused(_retire(jane, {"kind": "typed", "deferred": 1, "whose": 1}), "builtOn.whose",
            "person-not-of-projection")  # fmt: skip
    saving = {"target": 1000, "date": "2030-01-01", "monthly": 0, "fees": 0.1}
    refused(make(jane, "Prjct", name="Car", goal="savings", builtOn={**TYPED, "whose": 0},
                 inputs=saving), "builtOn.whose", "field-not-of-kind")  # fmt: skip


def test_a_couples_tax_deferred_contribution_is_whose_it_is_chosen(server, jane):
    """S6.5.1: a couple's tax-deferred contribution is the person its Whose names, the first
    when none is given, never split as their tax-deferred money is today."""
    built = {"kind": "typed", "deferred": 300000}
    given = {"deferred": 10000, "growth": 0}
    first = made(_retire(jane, built, people=COUPLE, contribution=given))
    prep, _ = _prepared(server, first)
    assert prep.plan.buckets.split == (0.0, [1.0, 0.0], 0.0)
    to_jim = {**first["inputs"], "contribution": {**given, "whose": 1}}
    jims = saved(change(jane, "Prjct", first, inputs=to_jim))
    prep, _ = _prepared(server, jims)
    # All of today's tax-deferred money is Jane's; the contribution is Jim's all the same.
    assert prep.plan.buckets.deferred == [300000.0, 0.0]
    assert prep.plan.buckets.split == (0.0, [0.0, 1.0], 0.0)
    assert jims["inputs"]["contribution"]["whose"] == 1


@pytest.mark.parametrize("whose", [2, -1, True, "1", 0.5, None])
def test_a_contributions_whose_is_one_of_its_people(jane, whose):
    given = {"deferred": 1, "growth": 0, "whose": whose}
    refused(_retire(jane, people=COUPLE, contribution=given), "inputs.contribution.whose",
            "person-not-of-projection")  # fmt: skip


def test_one_persons_contribution_is_theirs_alone(jane):
    """S6.5.1: one person's retirement has no other to name."""
    given = {"deferred": 1, "growth": 0, "whose": 1}
    refused(_retire(jane, contribution=given), "inputs.contribution.whose",
            "person-not-of-projection")  # fmt: skip
    assert _retire(jane, contribution={**given, "whose": 0}).status_code == 200


@pytest.mark.usefixtures("closes")
def test_an_account_of_none_of_its_people_counts_with_the_first_and_is_named(server, jane):
    """S6.5.1: John's IRA, shared with Jane, in her own retirement counts with her RMDs, named
    under the chart; to John, shared the projection and his account, as well."""
    from edits import share
    from test_accounts import add, new_account

    john_user = make_user(server, "john", born=1960)
    john = sign_in(server, "john")
    ira = new_account(john, name="John's IRA", type="ira")
    add(john, ira["id"], "5000.00", "2026-10-01")
    empty = new_account(john, name="John's old IRA", type="ira")
    for a in (ira, empty):
        assert (
            share(john, "account", a["id"], users={_uid(server, "jane"): "read"}).status_code == 200
        )
    brk, *_ = _accounts(server, jane)
    p = made(_retire(jane, {"kind": "accounts", "ids": [ira["id"], empty["id"], brk["id"]]}))
    prep, _ = _prepared(server, p)
    assert prep.plan.buckets.deferred == [5000.0]
    name = prep.people[0]["name"]
    # One holding no tax-deferred money counts nothing, and is not named.
    assert p["result"]["rmdElsewhere"] == [{"account": "John's IRA", "person": name}]
    assert share(jane, "projection", p["id"], users={john_user.id: "read"}).status_code == 200
    theirs = john.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert theirs["rmdElsewhere"] == p["result"]["rmdElsewhere"]


def _uid(server, username: str) -> str:
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    with server.db.read(unscoped="test") as s:
        return s.scalars(select(User.id).where(User.username == username)).one()


@pytest.mark.usefixtures("closes")
def test_a_holding_whose_basis_is_not_known_is_all_gain_and_named(server, jane):
    """S6.5.2: shares moved in without their basis count their whole value as gain, named under
    the chart; ones in a tax-deferred account are not, its gain untaxed as such."""
    from test_accounts import add, new_account

    brk = new_account(jane, name="Schwab", type="brokerage")
    lots = [{"acquiredOn": "2020-01-02", "quantity": "10"}]
    add(jane, brk["id"], "0.00", "2026-01-12", kind="transfer-in", symbol="VTSAX",
        quantity="10", transferLots=lots)  # fmt: skip
    ira = new_account(jane, name="IRA", type="ira")
    add(jane, ira["id"], "0.00", "2026-01-12", kind="transfer-in", symbol="VTSAX",
        quantity="1", transferLots=[{"acquiredOn": "2020-01-02", "quantity": "1"}])  # fmt: skip
    _closed(server, brk["id"], {"VTSAX": "100"})
    _instrument_named(server, "VTSAX", "Vanguard Total Stock Market")
    p = made(_retire(jane, {"kind": "accounts", "ids": [brk["id"], ira["id"]]}))
    prep, _ = _prepared(server, p)
    assert (prep.plan.buckets.taxable, prep.plan.buckets.basis) == (1000.0, 0.0)
    assert p["result"]["basisUnknown"] == [
        {"holding": "Vanguard Total Stock Market", "ticker": "VTSAX", "account": "Schwab"}
    ]
    # Named by its ticker, its name after it when one is recorded (S6.5.2).
    assert p["basisNote"]["text"] == (
        "Basis not known: VTSAX (Vanguard Total Stock Market) in Schwab counted as all gain"
    )
    _instrument_named(server, "VTSAX", None)
    again = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert again["basisNote"]["text"] == "Basis not known: VTSAX in Schwab counted as all gain"


def _instrument_named(server, symbol: str, name: str | None) -> None:
    from sqlalchemy import select

    from moolakata.store.entities.accounts import Instrument

    with server.db.tx(unscoped="test: an instrument's name") as s:
        for i in s.scalars(select(Instrument).where(Instrument.symbol == symbol)):
            i.name = name


def test_the_basis_note_names_each_holding_and_none_when_there_is_none():
    """S6.5.2: each holding by its name and ticker, or its name alone, joined as words."""
    from moolakata import projections

    assert projections.basis_note({"basisUnknown": []}) is None
    assert projections.basis_note({}) is None
    two = [
        {"holding": "Vanguard Total Stock Market", "ticker": "VTSAX", "account": "Schwab"},
        {"holding": "Gold coin", "ticker": None, "account": "Safe"},
    ]
    assert projections.basis_note({"basisUnknown": two}).plain() == (
        "Basis not known: VTSAX (Vanguard Total Stock Market) in Schwab and Gold coin in Safe"
        " counted as all gain"
    )


def test_a_typed_amount_names_no_account(jane):
    p = made(_retire(jane))
    res = p["result"]
    assert (res["rmdElsewhere"], res["basisUnknown"], p["basisNote"]) == ([], [], None)


def test_a_corrected_rmd_figure_moves_a_projections_rmds(server, jane, admin_client):
    """S6.5.3, S16.11: the RMD ages are tax-table figures, corrected in Settings › Tax Tables:
    born 1979, Jane's RMDs start at 75 as shipped, at 73 once its age is corrected; a period
    of nothing is refused at its field."""
    p = made(_retire(jane, {"kind": "typed", "deferred": 100000}))
    assert p["result"]["answer"]["rmd"]["age"] == 75

    def save(key, value):
        return make(admin_client, "TaxFg", year=2026, key=key, value=value)

    r = save("rmdPeriod80", 0)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
        ("rmdPeriod80", "rmd-divisor-invalid")
    ]
    assert save("rmdAgeFrom1960", 73).status_code == 200
    again = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]["answer"]["rmd"]
    assert (again["year"], again["age"]) == (2052, 73)


def test_rmds_waived_is_a_yes_or_no_of_each_year(admin_client):
    """S16.11: RMDs waived is shipped yes for 2020 alone, a switch of each year's tables; a
    correction is a yes or no, never a number read as one, and the shipped value is refused
    as no correction."""

    def rows(year):
        got = admin_client.get("/ui/api/settings/tax-tables", params={"year": year}).json()
        return {r["key"]: r for r in got["rows"]}

    w2020, w2021 = rows(2020)["rmdWaived"], rows(2021)["rmdWaived"]
    assert (w2020["kind"], w2020["value"], w2020["source"]) == ("yesno", True, "CARES Act §2203")
    assert (w2021["value"], w2021["source"]) == (False, "IRC §401(a)(9)")

    def save(year, value):
        return make(admin_client, "TaxFg", year=year, key="rmdWaived", value=value)

    r = save(2021, 1)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
        ("rmdWaived", "figure-yesno-invalid")
    ]
    assert save(2021, False).status_code == 422, "the shipped value is no correction"
    assert save(2021, True).status_code == 200
    assert (rows(2021)["rmdWaived"]["value"], rows(2021)["rmdWaived"]["corrected"]) == (True, True)
