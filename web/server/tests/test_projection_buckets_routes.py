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
    refused(_retire(jane, {"kind": "typed", "amount": 500}), "builtOn.amount", "not-of-kind")
    refused(_retire(jane, {"kind": "typed", "free": "lots"}), "builtOn.free", "amount-not-amount")
    refused(_retire(jane, {"kind": "typed", "taxable": -1}), "builtOn.taxable", "amount-not-amount")
    saving = {"target": 1000, "date": "2030-01-01", "monthly": 0, "fees": 0.1}
    refused(make(jane, "Prjct", name="Car", goal="savings", builtOn={**TYPED, "taxable": 1},
                 inputs=saving), "builtOn.taxable", "not-of-kind")  # fmt: skip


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
    refused(r, "inputs.drawFrom", "not-of-kind")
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


def test_a_rate_of_its_own_moves_the_taxes(jane):
    """S6.3, S6.5.2: the set's rates, or the projection's own in their place."""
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
