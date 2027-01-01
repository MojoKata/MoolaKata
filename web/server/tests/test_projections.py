"""Projections and assumptions (requirements S6.1–S6.9) and the tax tables (S16.11)."""

import datetime as dt
from decimal import Decimal

import pytest
from browser import made
from conftest import make_user, sign_in
from edits import asked, change, default_set, make, new_id, remove, saved, share
from sqlalchemy import select
from test_accounts import add, new_account

from moolakata import alerts, clock
from moolakata import words as msg
from moolakata.projections import assumptions, engine, pastreturns
from moolakata.store.entities.projections import ShownProjection

T0 = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


@pytest.fixture
def jane(server, frozen):
    make_user(server, "jane", born=1979)
    return sign_in(server, "jane")


def me(c, retire_age=62) -> dict:
    """The signed-in user as a retirement's person: their household person and an age."""
    return {"personId": c.get("/ui/api/profile").json()["personId"], "retireAge": retire_age}


def retirement(c, **inputs):
    body = {
        "name": "Retire at 62",
        "goal": "retirement",
        "builtOn": {
            "kind": "typed",
            "taxable": 500000,
            "allocation": {"usStocks": 60, "bonds": 40},
        },
        "inputs": {
            "people": [me(c)],
            "contribution": {"taxable": 30000, "growth": 3},
            "withdrawal": {"method": "fourPercent"},
            "income": [
                {
                    "label": "Social Security",
                    "person": 0,
                    "fromAge": 67,
                    "monthly": 2900,
                    "inflates": True,
                    "taxed": 85,
                }
            ],
            "horizonAge": 95,
            "fees": 0.1,
            **inputs,
        },
    }
    r = make(c, "Prjct", **body)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_same_inputs_give_the_same_figures(jane):
    p = retirement(jane)
    again = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert again["result"]["percentiles"]["50"] == p["result"]["percentiles"]["50"]
    res = p["result"]
    assert res["years"][0] == 2026 and res["years"][-1] == 1979 + 95
    assert res["assumptions"]["inflation"] == 2.5, "the assumptions it ran on, in full"
    assert [x["name"] for x in res["answer"]["people"]] == ["Jane"]
    lo, mid, hi = (res["percentiles"][k][-10] for k in ("10", "50", "90"))
    assert lo <= mid <= hi
    assert 0 <= res["answer"]["chance"] <= 1 and res["answer"]["retireYear"] == 2041
    assert p["headline"]["text"].endswith("chance the money lasts to 95")


def test_retiring_later_makes_the_money_more_likely_to_last(jane):
    tight = {"withdrawal": {"method": "fixed", "amount": 90000}, "income": []}
    early = retirement(jane, people=[me(jane, 55)], **tight)
    late = retirement(jane, people=[me(jane, 67)], **tight)
    assert late["result"]["answer"]["chance"] > early["result"]["answer"]["chance"] + Decimal("0.2")


def test_a_savings_target_says_how_likely_and_what_would_do_it(jane):
    r = make(
        jane,
        "Prjct",
        name="House deposit",
        goal="savings",
        builtOn={"kind": "typed", "amount": 38200, "allocation": {"cash": 100}},
        inputs={"target": 60000, "date": "2028-10-01", "monthly": 300, "fees": 0.1},
    )
    assert r.status_code == 200, r.text
    a = r.json()["result"]["answer"]
    assert a["chance"] < 0.5, "300 a month falls short"
    assert 800 < a["neededMonthly"] < 1000


def test_inputs_are_checked(jane):
    r = make(
        jane,
        "Prjct",
        name="",
        goal="lottery",
        builtOn={"kind": "accounts", "ids": ["Acct_nope"]},
        inputs={"fees": 9, "date": "2001-01-01"},
    )
    assert r.status_code == 422
    assert {e["field"] for e in r.json()["errors"]} >= {
        "name",
        "goal",
        "builtOn",
        "inputs.fees",
        "inputs.date",
    }


def test_a_changed_projection_is_checked_as_a_new_one_is(jane):
    """Its name, what it is built on and its inputs are each refused at their field."""
    p = retirement(jane)
    for fields, field in (
        ({"name": " "}, "name"),
        ({"builtOn": {"kind": "moon"}}, "builtOn"),
        ({"inputs": {**p["inputs"], "fees": 9}}, "inputs.fees"),
    ):
        r = change(jane, "Prjct", p, **fields)
        assert r.status_code == 422, fields
        assert [e["field"] for e in r.json()["errors"]] == [field]


def test_an_education_projection_keeps_its_beneficiary_made_or_changed(jane):
    """S6.6, S10.10: an education goal is for someone: made or changed without them, it is
    refused at the beneficiary."""
    me = jane.get("/ui/api/profile").json()["personId"]
    body = {"name": "College", "goal": "education",
            "builtOn": {"kind": "typed", "amount": 1000, "allocation": {"bonds": 100}},
            "inputs": {"startAge": 18, "schoolYears": 4, "costBasis": "typed", "cost": 20000,
                       "monthly": 0, "fees": 0.1}}  # fmt: skip
    r = make(jane, "Prjct", **body)
    assert r.status_code == 422
    assert [e["field"] for e in r.json()["errors"]] == ["inputs.beneficiary"]
    who = {"beneficiary": {"kind": "person", "id": me}}
    r = make(jane, "Prjct", **{**body, "inputs": {**body["inputs"], **who}})
    assert r.status_code == 200, r.text
    r = change(jane, "Prjct", r.json(), inputs=body["inputs"])
    assert r.status_code == 422
    assert [e["field"] for e in r.json()["errors"]] == ["inputs.beneficiary"]


def test_built_on_accounts_starts_from_their_value(jane):
    acct = new_account(jane, name="Savings", type="savings")
    add(jane, acct["id"], "12000.00", "2026-10-01")
    r = make(
        jane,
        "Prjct",
        name="Car",
        goal="savings",
        builtOn={"kind": "accounts", "ids": [acct["id"]]},
        inputs={"target": 20000, "date": "2028-01-01", "monthly": 250, "fees": 0.1},
    )
    res = r.json()["result"]
    assert res["start"] == 12000.0 and res["weights"] == {"cash": 1.0}
    assert r.json()["builtOnLabel"] == "Savings"


SAVE = {"target": 20000, "date": "2028-01-01", "monthly": 250, "fees": 0.1}


def test_built_on_a_portfolio_starts_from_its_accounts_only(jane):
    """S6.1: a projection built on a portfolio starts from that portfolio's accounts, never
    every account its owner holds, and is named by the portfolio."""
    held = new_account(jane, name="Savings", type="savings")
    add(jane, held["id"], "9000.00", "2026-10-01")
    other = new_account(jane, name="Checking", type="checking")
    add(jane, other["id"], "1000.00", "2026-10-01")
    port = make(jane, "Portf", name="Nest egg", accountIds=[held["id"]])
    assert port.status_code == 200, port.text
    r = make(jane, "Prjct", name="Car", goal="savings",
             builtOn={"kind": "portfolio", "id": port.json()["id"]}, inputs=SAVE)  # fmt: skip
    assert r.status_code == 200, r.text
    assert (r.json()["builtOnLabel"], r.json()["result"]["start"]) == (
        "Portfolio: Nest egg",
        Decimal("9000.00"),
    )


def test_built_on_several_accounts_is_named_by_their_count(jane):
    """S6.1: one account names a projection by its name; two or more by how many."""
    ids = []
    for name, amount in (("Savings", "1000.00"), ("Checking", "2000.00")):
        acct = new_account(jane, name=name, type="savings")
        add(jane, acct["id"], amount, "2026-10-01")
        ids.append(acct["id"])
    r = make(jane, "Prjct", name="Car", goal="savings",
             builtOn={"kind": "accounts", "ids": ids}, inputs=SAVE)  # fmt: skip
    assert r.status_code == 200, r.text
    assert (r.json()["builtOnLabel"], r.json()["result"]["start"]) == (
        "2 accounts",
        Decimal("3000.00"),
    )


def test_one_active_plan_per_subject_and_its_baseline(jane):
    a = retirement(jane)
    b = retirement(jane, contribution={"taxable": 40000, "growth": 3})
    assert jane.post(f"/ui/api/projections/{a['id']}/activate").json() == {"replaced": []}
    # It asks first, naming the plan it turns off (S6.7.1, S13.8.11.5), and changes nothing.
    r = jane.post(f"/ui/api/projections/{b['id']}/activate")
    assert r.status_code == 409 and r.json()["code"] == "confirmation-needed"
    (ask,) = r.json()["confirm"]
    assert (ask["recordId"], ask["code"]) == (a["id"], "question.active-replaced")
    assert ask["values"] == {"name": "Retire at 62", "shared": "no", "accounts": [],
                             "goal": "retirement"}  # fmt: skip
    assert jane.get(f"/ui/api/projections/{a['id']}").json()["active"]
    confirm = {
        "confirmation": [
            {"recordId": ask["recordId"], "code": ask["code"], "answer": ask["answers"][0]["code"]}
        ]
    }
    assert jane.post(f"/ui/api/projections/{b['id']}/activate", json=confirm).json() == {
        "replaced": ["Retire at 62"]
    }
    rows = {p["id"]: p for p in jane.get("/ui/api/projections").json()["items"]}
    assert rows[b["id"]]["active"] and not rows[a["id"]]["active"]
    got = jane.get(f"/ui/api/projections/{b['id']}").json()
    assert got["tracking"]["status"] == "untracked", "a typed amount has nothing to track"
    # Changing inputs keeps the baseline unless asked to re-baseline.
    base = got["result"]["percentiles"]["50"]
    r = change(jane, "Prjct", got, inputs={**got["inputs"], "fees": 1.0})
    assert saved(r)["result"]["percentiles"]["50"] != base
    assert saved(r)["baselineAt"] == got["baselineAt"]
    clock.fix(dt.datetime(2026, 10, 13, 12, 5, tzinfo=dt.UTC))
    r = change(jane, "Prjct", saved(r), inputs={**got["inputs"], "fees": 0.5}, rebaseline=True)
    assert saved(r)["baselineAt"] == "2026-10-13T12:05:00Z"
    assert change(jane, "Prjct", saved(r), goal="education").json()["errors"][0]["code"] == (
        "goal-fixed"
    )


def test_tracking_against_the_band_and_the_alert_when_behind(server, jane):
    acct = new_account(jane, name="Brokerage cash", type="savings")
    add(jane, acct["id"], "100000.00", "2026-10-01")
    r = make(
        jane,
        "Prjct",
        name="Nest egg",
        goal="savings",
        builtOn={"kind": "accounts", "ids": [acct["id"]]},
        inputs={"target": 150000, "date": "2030-01-01", "monthly": 500, "fees": 0.1},
    )
    pid = r.json()["id"]
    jane.post(f"/ui/api/projections/{pid}/activate")
    assert jane.get(f"/ui/api/projections/{pid}").json()["tracking"]["status"] == "on track"
    # Most of it is spent, and a month passes.
    add(jane, acct["id"], "-60000.00", "2026-10-20")
    clock.fix(dt.datetime(2026, 11, 3, 12, tzinfo=dt.UTC))
    jane2 = sign_in(server, "jane")
    assert jane2.get(f"/ui/api/projections/{pid}").json()["tracking"]["status"] == "behind"
    opened = alerts.evaluate(server)
    assert [a.kind for a in opened] == ["projection-behind"]
    plans = jane2.get("/ui/api/dashboard/plans").json()["items"]
    assert plans[0]["status"] == "behind" and plans[0]["actual"]


def _set_op(op: str, **fields) -> dict:
    return {"op": op, "entity": "Asmpt", "id": new_id("Asmpt"), "fields": fields}


def test_assumptions_are_each_users_and_checked(jane):
    got = jane.get("/ui/api/assumptions").json()["sets"]
    # Keeping the shipped figures, a user has one set, My assumptions, their default, with no
    # record yet (S6.3.2).
    assert [(x["name"], x["isDefault"], x["id"]) for x in got] == [("My assumptions", True, None)]
    figures = got[0]["figures"]
    assert figures["inflation"] == 2.5 and figures["classes"]["usStocks"]["return"] == 7.0
    figures["classes"]["usStocks"]["return"] = 6.0
    op = _set_op("create", name="My assumptions", isDefault=True, figures=figures)
    mine = saved(jane.post("/ui/api/save", json={"ops": [op]}))
    assert mine["figures"]["classes"]["usStocks"]["return"] == 6.0 and mine["isDefault"]
    r = change(jane, "Asmpt", mine, figures={**figures, "inflation": 40})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "figures.inflation"
    # The default is never deleted (S6.3.2.2).
    r = remove(jane, "Asmpt", mine)
    assert r.status_code == 409 and r.json()["errors"][0]["code"] == "default-set-delete-refused", (
        r.text
    )


def test_a_new_set_made_first_keeps_the_one_started_with_as_the_default(jane):
    """S6.3.2.1: New Set… before any save makes the one they started with too, as it stands, so
    a default is kept; a set's name is their own and never blank (S6.3.2.4)."""
    shipped = default_set(jane)["figures"]
    careful = {**shipped, "inflation": 3.5}
    op = _set_op("create", name="Careful", figures=careful)
    made_ = saved(jane.post("/ui/api/save", json={"ops": [op]}))
    sets = jane.get("/ui/api/assumptions").json()["sets"]
    assert [(x["name"], x["isDefault"]) for x in sets] == [("Careful", False),
                                                          ("My assumptions", True)]  # fmt: skip
    assert default_set(jane)["figures"] == shipped
    for name, code in (("Careful", "name-taken"), ("  ", "name-required")):
        r = jane.post("/ui/api/save", json={"ops": [_set_op("create", name=name, figures=careful)]})
        assert r.status_code == 422 and r.json()["errors"][0]["code"] == code, r.text
    r = change(jane, "Asmpt", made_, name="My assumptions")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "name-taken", r.text
    # Made the default, the other gives way; the default can't be unmade but by another.
    now = saved(change(jane, "Asmpt", made_, isDefault=True))
    assert default_set(jane)["name"] == "Careful" and now["isDefault"]
    r = change(jane, "Asmpt", now, isDefault=False)
    assert r.status_code == 409 and r.json()["errors"][0]["code"] == "default-kept", r.text


def test_a_first_new_set_cant_take_the_name_of_the_one_started_with(server, jane):
    """S6.3.2.4: a new set made before any save makes My assumptions too, so it can't take that
    name; and a set named that isn't the user's, or is gone, reads as their default."""
    figures = default_set(jane)["figures"]
    r = jane.post("/ui/api/save", json={"ops": [_set_op("create", name="My assumptions",
                                                        figures=figures)]})  # fmt: skip
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "name-taken", r.text
    uid = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(user=uid) as s:
        assert assumptions.name_of(s, uid, "Asmpt_gone") == "My assumptions"
        assert assumptions.load(s, uid, "Asmpt_gone") == assumptions.defaults()


def test_a_projection_runs_on_its_set_and_one_deleted_asks_then_follows_the_default(jane):
    """S6.3.2.3: a projection names a set of its owner's, or follows the default; a set deleted
    while a projection names it asks first, naming it, and it then follows the default."""
    shipped = default_set(jane)["figures"]
    high = saved(jane.post("/ui/api/save", json={"ops": [_set_op(
        "create", name="High inflation", figures={**shipped, "inflation": 9})]}))  # fmt: skip
    p = made(make(jane, "Prjct", name="On high", goal="savings",
                  builtOn={"kind": "typed", "amount": 1000, "allocation": {"bonds": 100}},
                  inputs={**SAVE, "assumptionSetId": high["id"]}))  # fmt: skip
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert got["assumptionSet"] == "High inflation"
    assert got["result"]["assumptions"]["inflation"] == 9
    r = change(jane, "Prjct", got, inputs={**got["inputs"], "assumptionSetId": "Asmpt_nope"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "inputs.assumptionSetId"
    named = next(x for x in jane.get("/ui/api/assumptions").json()["sets"] if x["id"] == high["id"])
    assert named["usedBy"] == ["On high"]
    r = remove(jane, "Asmpt", high)
    assert asked(r) == ["question.set-deleted"]
    values = r.json()["confirm"][0]["values"]
    assert (values["set"], values["n"], values["default"]) == (
        "High inflation",
        1,
        "My assumptions",
    )
    assert [x["values"] for x in values["names"]] == [{"name": "On high"}]
    assert remove(jane, "Asmpt", high, confirm=True).status_code == 200
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert "assumptionSetId" not in got["inputs"] and got["assumptionSet"] == "My assumptions"
    assert got["result"]["assumptions"]["inflation"] == 2.5


US = "classes.usStocks"


@pytest.mark.parametrize(
    ("path", "value", "words"),
    [
        (f"{US}.return", None, msg.text("input-return-invalid")),
        (f"{US}.return", "7", msg.text("input-return-invalid")),
        (f"{US}.return", True, msg.text("input-return-invalid")),
        (f"{US}.return", -51, msg.text("input-return-invalid")),
        (f"{US}.return", 100.5, msg.text("input-return-invalid")),
        (f"{US}.return", float("nan"), msg.text("input-return-invalid")),
        (f"{US}.volatility", 201, msg.text("input-volatility-invalid")),
        (f"{US}.volatility", False, msg.text("input-volatility-invalid")),
        ("inflation", -1, msg.text("input-rate-invalid")),
        ("inflation", True, msg.text("input-rate-invalid")),
        ("inflation", 20.5, msg.text("input-rate-invalid")),
        ("educationInflation", "5", msg.text("input-rate-invalid")),
        ("bitcoinModel", "moon", msg.text("input-model-invalid")),
        ("classes.gold", {"return": 5, "volatility": 10}, msg.text("class-unknown")),
        (f"{US}.growth", 5, msg.text("figure-unknown")),
        (US, 5, msg.text("class-unknown")),
        ("classes", "x", msg.text("input-not-group")),
    ],
)
def test_each_assumption_is_refused_at_its_field(jane, path, value, words):
    """S6.3, R3.11: a figure that isn't a number in its range, a yes or no among them, is
    refused at its field, never read as a figure; so is an asset class MoolaKata has none of,
    or a figure an asset class has none of, as a projection's overrides refuse one."""
    import copy

    figures = copy.deepcopy(default_set(jane)["figures"])
    *group, key = path.split(".")
    at = figures
    for part in group:
        at = at[part]
    at[key] = value
    op = _set_op("create", name="My assumptions", isDefault=True, figures=figures)
    r = jane.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 422, r.text
    # Each by the projection overrides' own code (S17.3.11): its words are that code's.
    assert [(e["field"], e["message"]) for e in r.json()["errors"]] == [(f"figures.{path}", words)]


def test_ones_own_assumptions_are_made_once_and_only_by_them(server, jane):
    """S6.3: a user's own figures are one record: a second is refused, and another user's is
    not found to them."""
    figures = default_set(jane)["figures"]
    op = _set_op("create", name="My assumptions", isDefault=True, figures=figures)
    mine = saved(jane.post("/ui/api/save", json={"ops": [op]}))
    # A second by the same name is refused: each name is the user's own (S6.3.2.4).
    again = {**op, "id": new_id("Asmpt")}
    r = jane.post("/ui/api/save", json={"ops": [again]})
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("name", "name-taken", msg.text("name-taken"))
    ]
    make_user(server, "john")
    r = change(sign_in(server, "john"), "Asmpt", mine, figures=figures)
    assert r.status_code == 404, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (None, "resource-not-found", msg.text("resource-not-found"))
    ]
    r = change(jane, "Asmpt", {**mine, "id": new_id("Asmpt")}, figures=figures)
    assert r.status_code == 404
    changed = saved(change(jane, "Asmpt", mine, figures={**figures, "inflation": 3.5}))
    assert changed["figures"]["inflation"] == 3.5
    assert default_set(jane)["figures"]["inflation"] == 3.5


def test_anothers_assumptions_are_not_found_whatever_the_session_shows(server, jane):
    """S6.3, S13.8.4: a user's own figures are theirs alone to change, by their own check
    behind the session's scoping: a session that sees every row still answers not found to
    another user, and to their owner once they are deleted."""
    from types import SimpleNamespace

    from moolakata.errors import Problem
    from moolakata.store.entities.projections import AssumptionSet
    from moolakata.ui.projections import _assumptions_editable

    figures = default_set(jane)["figures"]
    op = _set_op("create", name="My assumptions", isDefault=True, figures=figures)
    mine = saved(jane.post("/ui/api/save", json={"ops": [op]}))
    me = jane.get("/ui/api/session").json()["user"]["id"]
    john = make_user(server, "john")
    with server.db.tx(unscoped="test: another's and a deleted assumptions") as s:
        as_me, as_john = (SimpleNamespace(s=s, caller=SimpleNamespace(id=u)) for u in (me, john.id))
        assert _assumptions_editable(as_me, mine["id"]).id == mine["id"]
        with pytest.raises(Problem) as e:
            _assumptions_editable(as_john, mine["id"])
        assert (e.value.status, e.value.code, e.value.detail) == (
            404,
            "resource-not-found",
            msg.text("resource-not-found"),
        )
        s.get(AssumptionSet, mine["id"]).mark_deleted(me)
        with pytest.raises(Problem) as e:
            _assumptions_editable(as_me, mine["id"])
        assert (e.value.status, e.value.code, e.value.detail) == (
            404,
            "resource-not-found",
            msg.text("resource-not-found"),
        )


def test_assumptions_refused_are_refused_whole_in_their_first_figures_words():
    """S6.3, R3.7: figures refused are one refusal, every figure at its own field, the whole
    named by its code and the first figure's words."""
    from moolakata.errors import Problem
    from moolakata.ui.projections import _figures_check

    figures = {**assumptions.defaults(), "inflation": 21, "bitcoinModel": "moon"}
    with pytest.raises(Problem) as e:
        _figures_check(figures)
    assert (e.value.status, e.value.code, e.value.detail) == (
        422,
        "input-rate-invalid",
        msg.text("input-rate-invalid"),
    )
    assert [(x.field, x.code, x.message) for x in e.value.errors] == [
        ("figures.inflation", "input-rate-invalid", msg.text("input-rate-invalid")),
        ("figures.bitcoinModel", "input-model-invalid", msg.text("input-model-invalid")),
    ]


def test_ones_assumptions_made_and_changed_are_logged_as_theirs(server, jane):
    """S10.8: making and changing one's own figures is in the activity, by them, for them."""
    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    figures = default_set(jane)["figures"]
    op = _set_op("create", name="My assumptions", isDefault=True, figures=figures)
    mine = saved(jane.post("/ui/api/save", json={"ops": [op]}))
    saved(change(jane, "Asmpt", mine, figures={**figures, "inflation": 3.5}))
    me = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(Activity).where(Activity.kind.startswith("profile."))).all()
        got = [(x.kind, x.actorId, x.subjectKind, x.subjectId, x.ownerId) for x in rows]
    assert got == [("profile.assumptions", me, None, None, me)] * 2


def _stored_assumptions(server, uid: str) -> list[str]:
    """The user's live assumption rows as the save stored them."""
    from moolakata.store.entities.projections import AssumptionSet

    with server.db.read(unscoped="test: assumptions as stored") as s:
        rows = s.scalars(
            select(AssumptionSet).where(
                AssumptionSet.ownerId == uid, AssumptionSet.deleted.is_(False)
            )
        ).all()
        return [r.figures for r in rows]


def test_assumptions_saved_in_part_are_read_as_written_never_filled_in(server, jane):
    """S6.3, R3.11: a user's own figures are read as the save wrote them: a class or a figure
    the row hasn't is never the shipped one, and one MoolaKata has no row for is not passed
    over. A save keeps every figure, so the row is written here as stored text."""
    import json

    from moolakata import ids
    from moolakata.store.entities.projections import AssumptionSet

    uid = jane.get("/ui/api/session").json()["user"]["id"]
    kept = {"classes": {"bonds": {"return": 4.5}, "gold": {"return": 9}}, "inflation": 3.0}
    with server.db.tx(unscoped="test: assumptions kept in part") as s:
        s.add(AssumptionSet(id=ids.new_id("Asmpt"), ownerId=uid, name="Mine", isDefault=True,
                            figures=json.dumps(kept)))  # fmt: skip
        s.flush()
        assert assumptions.load(s, uid) == kept


def test_the_shipped_inflations_are_2_5_percent_and_5_for_education():
    """S6.3: until a user saves their own, general inflation is 2.5% and education inflation
    5%, and bitcoin follows the crypto row."""
    shipped = assumptions.defaults()
    assert (shipped["inflation"], shipped["educationInflation"], shipped["bitcoinModel"]) == (
        2.5,
        5.0,
        "assumption",
    )


def test_assumptions_with_none_saved_are_the_shipped_ones(server, jane):
    """S6.3: until the user saves their own, and again once theirs are deleted, the figures
    read are the shipped ones, whole."""
    uid = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(user=uid) as s:
        assert assumptions.load(s, uid) == assumptions.defaults()
    got = default_set(jane)
    assert (got["figures"], got["id"]) == (assumptions.defaults(), None)
    mine = _my_assumptions(jane, inflation=3.5)
    with server.db.read(user=uid) as s:
        assert assumptions.load(s, uid)["inflation"] == 3.5
    # The default stays: it can't be deleted (S6.3.2.2).
    assert remove(jane, "Asmpt", mine).status_code == 409
    with server.db.read(user=uid) as s:
        assert assumptions.load(s, uid)["inflation"] == 3.5


def _figure_paths(figures: dict) -> list[tuple[str, ...]]:
    """Every figure's path in a set of assumptions: each class's figures, then the rest."""
    return [
        (*head, k)
        for head, group in ((("classes", c), v) for c, v in figures["classes"].items())
        for k in group
    ] + [(k,) for k in figures if k != "classes"]


def test_a_save_writes_every_class_and_every_figure(server, jane):
    """S6.3, R3.11: the save stores every class's return and volatility, both inflations, the
    two tax rates (S6.5.2), the bitcoin model and the draw and its span (S6.4.2.5), read back
    as stored; one left out is refused at its field, so no row holds the figures in part."""
    import copy
    import json

    uid = jane.get("/ui/api/session").json()["user"]["id"]
    shipped = assumptions.defaults()
    paths = _figure_paths(shipped)
    assert len(paths) == 2 * len(assumptions.CLASS_KEYS) + 7
    for path in paths:
        figures = copy.deepcopy(shipped)
        at = figures
        for k in path[:-1]:
            at = at[k]
        del at[path[-1]]
        op = {
            "op": "create",
            "entity": "Asmpt",
            "id": new_id("Asmpt"),
            "fields": {"name": "My assumptions", "isDefault": True, "figures": figures},
        }
        r = jane.post("/ui/api/save", json={"ops": [op]})
        assert r.status_code == 422, (path, r.text)
        assert [e["field"] for e in r.json()["errors"]] == ["figures." + ".".join(path)]
    assert _stored_assumptions(server, uid) == []
    _my_assumptions(jane, inflation=3.5)
    [stored] = _stored_assumptions(server, uid)
    assert json.loads(stored) == {**shipped, "inflation": 3.5}


def _my_assumptions(c, **figures) -> dict:
    """The user's own assumptions made: the shipped figures with `figures` laid over them."""
    import copy

    current = default_set(c)
    mine = copy.deepcopy(current["figures"])
    mine.update(figures)
    if current["id"]:
        return saved(change(c, "Asmpt", current, figures=mine))
    op = _set_op("create", name="My assumptions", isDefault=True, figures=mine)
    return saved(c.post("/ui/api/save", json={"ops": [op]}))


def test_each_assumption_on_its_bounds_is_taken_and_read_back_as_saved(jane):
    """S6.3: returns from −50% to 100%, volatility from 0% to 200%, inflation from 0% to 20%
    and the tax rates from 0% to 60% (S6.5.2), each bound itself taken; and every figure saved
    is the one read back, education inflation and the bitcoin model among them."""
    classes = default_set(jane)["figures"]["classes"]
    classes["usStocks"] = {"return": -50, "volatility": 0}
    classes["intlStocks"] = {"return": 100, "volatility": 200}
    figures = {"classes": classes, "inflation": 0, "educationInflation": 20,
               "incomeTaxRate": 0, "gainsTaxRate": 60, "bitcoinModel": "powerLaw",
               "drawReturns": "pastYears",
               "span": {"from": pastreturns.LAST, "to": pastreturns.LAST}}  # fmt: skip
    _my_assumptions(jane, **figures)
    assert default_set(jane)["figures"] == figures
    # The other bound of each inflation, changed in place.
    mine = default_set(jane)
    got = saved(change(jane, "Asmpt", mine, figures={**figures, "inflation": 20,
                                                      "educationInflation": 0,
                                                      "incomeTaxRate": 60,
                                                      "gainsTaxRate": 0}))  # fmt: skip
    assert (got["figures"]["inflation"], got["figures"]["educationInflation"]) == (20, 0)
    assert (got["figures"]["incomeTaxRate"], got["figures"]["gainsTaxRate"]) == (60, 0)


@pytest.mark.parametrize(
    ("leave", "fields"),
    [
        # Without its classes, every class's figures are refused at their fields.
        (
            "classes",
            [f"classes.{k}.{f}" for k in assumptions.CLASS_KEYS for f in ("return", "volatility")],
        ),
        # A class left out is refused at its figures.
        ("usStocks", [f"{US}.return", f"{US}.volatility"]),
    ],
)
def test_assumptions_leaving_out_a_class_are_refused_at_its_figures(jane, leave, fields):
    """S6.3, R3.11: a class left out is never read as the shipped one or as none."""
    figures = default_set(jane)["figures"]
    if leave == "classes":
        del figures["classes"]
    else:
        del figures["classes"][leave]
    op = _set_op("create", name="My assumptions", isDefault=True, figures=figures)
    r = jane.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 422, r.text
    assert [e["field"] for e in r.json()["errors"]] == [f"figures.{f}" for f in fields]


def test_a_class_that_isnt_figures_leaves_the_rest_checked(jane):
    """S6.3: a class that isn't a group of figures is refused at it, and the classes after it
    are still checked, each refused at its own field."""
    figures = default_set(jane)["figures"]
    figures["classes"]["usStocks"] = 5
    figures["classes"]["bonds"]["return"] = -51
    op = _set_op("create", name="My assumptions", isDefault=True, figures=figures)
    r = jane.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 422, r.text
    assert [(e["field"], e["message"]) for e in r.json()["errors"]] == [
        (f"figures.{US}", msg.text("class-unknown")),
        ("figures.classes.bonds.return", msg.text("input-return-invalid")),
    ]


def test_a_viewers_own_assumptions_never_work_out_anothers_projection(server, jane):
    """S6.1, S6.3: one shared a projection sees it worked out on its owner's assumptions, never
    on their own; its owner keeping the shipped ones, so does the viewer."""
    p = retirement(jane)
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    _my_assumptions(johns, inflation=1.0)
    mine = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert theirs["assumptions"] == mine["assumptions"]
    assert theirs["assumptions"]["inflation"] == 2.5
    assert theirs["percentiles"] == mine["percentiles"]


def test_one_shared_a_projection_sees_it_worked_out_on_its_owners_assumptions(server, jane):
    """S6.1: a viewer sees its results, which are its owner's: worked out on its owner's own
    assumptions (S6.3), its set's, not one they gave up, nor the viewer's own."""
    _my_assumptions(jane, inflation=4.0)
    figures = {**default_set(jane)["figures"], "inflation": 3.0}
    op = _set_op("create", name="Gone", figures=figures)
    gone = saved(jane.post("/ui/api/save", json={"ops": [op]}))
    assert remove(jane, "Asmpt", gone).status_code == 200
    p = retirement(jane)
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    _my_assumptions(johns, inflation=1.0)
    mine = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert mine["assumptions"]["inflation"] == 4.0
    assert theirs["assumptions"] == mine["assumptions"]
    assert theirs["percentiles"] == mine["percentiles"]


def test_projections_are_listed_by_name(jane):
    """The projections a user reads are listed by name, whatever order they were made in."""
    for name in ("Zeta", "Alpha", "Mid"):
        typed = {"kind": "typed", "amount": 1000, "allocation": {"cash": 100}}
        goal = {"target": 5000, "date": "2030-01-01", "monthly": 50, "fees": 0.1}
        r = make(jane, "Prjct", name=name, goal="savings", builtOn=typed, inputs=goal)
        assert r.status_code == 200, r.text
    items = jane.get("/ui/api/projections").json()["items"]
    assert [i["name"] for i in items] == ["Alpha", "Mid", "Zeta"]


def test_bitcoin_models_compare(server, jane):
    from test_account_world import _closes_installed
    from test_projection_edges import _bitcoin

    _bitcoin(server)
    with _closes_installed():
        rows = {r["model"]: r for r in jane.get("/ui/api/bitcoin-models").json()["rows"]}
    assert set(rows) == {"powerLaw", "logRegression", "stockToFlow", "saylor", "ark"}
    assert rows["ark"]["at"]["2030"] == pytest.approx(1_200_000, rel=0.01)
    assert rows["saylor"]["at"]["2045"] == pytest.approx(13_000_000, rel=0.01)
    assert "stake" in rows["saylor"]["record"] or "holds" in rows["saylor"]["record"]


def test_tax_tables_ship_and_can_be_corrected(server, frozen, admin_client):
    t = admin_client.get("/ui/api/settings/tax-tables").json()
    assert t["year"] == 2026
    ira = next(r for r in t["rows"] if r["key"] == "iraLimit")
    assert ira["value"] == 7500 and not ira["corrected"]
    fig = {"year": 2026, "key": "iraLimit", "value": 8000}
    op = {"op": "create", "entity": "TaxFg", "id": new_id("TaxFg"), "fields": fig}
    t = saved(admin_client.post("/ui/api/save", json={"ops": [op]}))
    ira = next(x for x in t["rows"] if x["key"] == "iraLimit")
    assert ira["corrected"] and ira["value"] == 8000
    # A correction is of its year alone.
    t = admin_client.get("/ui/api/settings/tax-tables", params={"year": 2025}).json()
    was = next(x for x in t["rows"] if x["key"] == "iraLimit")
    assert (t["year"], was["value"], was["corrected"]) == (2025, 7000, False)
    bad = {"year": 2026, "key": "federalDueMonth", "value": 13}
    op = {"op": "create", "entity": "TaxFg", "id": new_id("TaxFg"), "fields": bad}
    assert admin_client.post("/ui/api/save", json={"ops": [op]}).status_code == 422
    # The shipped value is no correction; deleting the correction puts it back.
    correction = {"id": ira["figureId"], "version": ira["version"]}
    r = change(admin_client, "TaxFg", correction, value=7500)
    assert r.json()["errors"][0]["code"] == "figure-shipped-unchanged"
    assert remove(admin_client, "TaxFg", correction).status_code == 200
    t = admin_client.get("/ui/api/settings/tax-tables").json()
    ira = next(x for x in t["rows"] if x["key"] == "iraLimit")
    assert (ira["value"], ira["corrected"]) == (7500, False)


def _figure(c, **fields):
    op = {"op": "create", "entity": "TaxFg", "id": new_id("TaxFg"), "fields": fields}
    return c.post("/ui/api/save", json={"ops": [op]})


def _refused(r, status, field, code, words):
    assert r.status_code == status, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (field, code, words)
    ]


def test_a_tax_figure_correction_is_one_per_figure_and_year(server, frozen, admin_client):
    """S16.11: a correction is of a year this release ships, one per figure and year, kept
    with them, and changed in its place."""
    _refused(_figure(admin_client, year=1999, key="iraLimit", value=1), 422, "year",
             "year-unknown", msg.text("year-unknown"))  # fmt: skip
    t = saved(_figure(admin_client, year=2026, key="iraLimit", value=8000))
    _refused(_figure(admin_client, year=2026, key="iraLimit", value=8100), 409, "key",
             "figure-corrected-already", msg.text("figure-corrected-already"))  # fmt: skip
    ira = next(x for x in t["rows"] if x["key"] == "iraLimit")
    correction = {"id": ira["figureId"], "version": ira["version"]}
    _refused(change(admin_client, "TaxFg", correction, year=2026, key="iraCatchUp", value=1),
             422, "key", "figure-fixed",
             msg.text("figure-fixed"))  # fmt: skip
    t = saved(change(admin_client, "TaxFg", correction, year=2026, key="iraLimit", value=8200))
    assert next(x for x in t["rows"] if x["key"] == "iraLimit")["value"] == 8200
    r = change(admin_client, "TaxFg", {"id": new_id("TaxFg"), "version": 1}, value=1)
    assert r.status_code == 404


def test_only_an_admin_corrects_a_tax_figure(server, frozen, admin_client):
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    r = _figure(jane, year=2026, key="iraLimit", value=8000)
    _refused(r, 403, None, "admins-only", msg.text("admins-only"))
    t = saved(_figure(admin_client, year=2026, key="iraLimit", value=8000))
    ira = next(x for x in t["rows"] if x["key"] == "iraLimit")
    r = change(jane, "TaxFg", {"id": ira["figureId"], "version": ira["version"]}, value=1)
    _refused(r, 403, None, "admins-only", msg.text("admins-only"))


def test_a_correction_is_of_a_figure_its_year_ships_and_never_its_shipped_value(admin_client):
    """S16.11: a correction names a figure its year ships, refused at the figure, and a value
    other than the shipped one, refused at the figure's own key (S12.15.4), each in its own
    words."""
    _refused(_figure(admin_client, year=2016, key="collegePublic", value=1), 422, "key",
             "figure-not-of-year", msg.text("figure-not-of-year"))  # fmt: skip
    _refused(_figure(admin_client, year=2026, key="iraLimit", value=7500), 422, "iraLimit",
             "figure-shipped-unchanged", msg.text("figure-shipped-unchanged"))  # fmt: skip


def _row(c, year, key) -> dict:
    t = c.get("/ui/api/settings/tax-tables", params={"year": year}).json()
    assert t["year"] == year
    return next(x for x in t["rows"] if x["key"] == key)


def test_a_years_tax_table_rows_are_its_shipped_figures_and_its_own_corrections(
    server, frozen, admin_client
):
    """S16.11: each row of a year's tables is its figure as that year ships it, and, while
    one stands, that year's correction: its value and its record. A correction of another
    year, or one deleted, is no record of the row's."""
    import json

    from moolakata.projections import taxtables

    t = admin_client.get("/ui/api/settings/tax-tables", params={"year": 2026}).json()
    shipped = taxtables.SHIPPED[2026]
    assert {x["key"]: x["shipped"] for x in t["rows"]} == {
        f.key: json.loads(json.dumps(shipped[f.key])) for f in taxtables.of_year(2026)
    }
    ira = {
        "key": "iraLimit",
        "label": "IRA contribution limit",
        "kind": "money",
        "group": "Retirement",
        "source": "IRS",
        "value": 7500,
        "shipped": 7500,
        "corrected": False,
        "figureId": None,
        "version": 0,
    }
    assert _row(admin_client, 2026, "iraLimit") == ira
    saved(_figure(admin_client, year=2025, key="iraLimit", value=7100))
    was = _row(admin_client, 2025, "iraLimit")
    assert (was["value"], was["shipped"], was["corrected"]) == (7100, 7000, True)
    assert was["figureId"] and was["version"] >= 1
    # 2025's correction is none of 2026's.
    assert _row(admin_client, 2026, "iraLimit") == ira
    gone = remove(admin_client, "TaxFg", {"id": was["figureId"], "version": was["version"]})
    assert gone.status_code == 200, gone.text
    assert _row(admin_client, 2025, "iraLimit") == {**ira, "value": 7000, "shipped": 7000}


def _tax_activity(server) -> list[tuple]:
    import json

    from sqlalchemy import select

    from moolakata.store.entities.core import Activity
    from moolakata.store.sortings import ordered

    with server.db.read(unscoped="test: the tax tables' activity") as s:
        rows = s.scalars(
            ordered(select(Activity).where(Activity.kind == "settings.tax-tables"), "oldest first")
        ).all()
        return sorted(
            ((x.actorId, x.forAdmins, x.subjectId, x.ownerId, json.loads(x.detail)) for x in rows),
            key=lambda x: x[4]["year"],
        )


def test_a_save_of_tax_corrections_is_one_admins_entry_a_year_naming_its_figures(
    server, frozen, admin_client
):
    """S16.11, S10.8: a save's corrections are in the admins' activity by the admin who made
    them, one entry a year, naming the year and its figures; a deletion is an entry too."""
    me = admin_client.get("/ui/api/session").json()["user"]["id"]
    figures = [(2026, "iraLimit", 8000), (2025, "iraLimit", 7100), (2026, "iraCatchUp", 1200)]
    ops = [
        {"op": "create", "entity": "TaxFg", "id": new_id("TaxFg"),
         "fields": {"year": y, "key": k, "value": v}}
        for y, k, v in figures
    ]  # fmt: skip
    t = saved(admin_client.post("/ui/api/save", json={"ops": ops}))
    assert _tax_activity(server) == [
        (me, True, None, None, {"fields": ["iraLimit"], "year": 2025}),
        (me, True, None, None, {"fields": ["iraCatchUp", "iraLimit"], "year": 2026}),
    ]
    ira = next(x for x in t["rows"] if x["key"] == "iraLimit")
    saved(remove(admin_client, "TaxFg", {"id": ira["figureId"], "version": ira["version"]}))
    assert _tax_activity(server)[2:] == [
        (me, True, None, None, {"fields": ["iraLimit"], "year": 2026}),
    ]


def test_a_tax_correction_keeps_the_admin_who_made_it_and_who_deleted_it(
    server, frozen, admin_client
):
    """S16.11, schema.md: a correction's row names the admin who saved it, and once deleted,
    the admin who deleted it."""
    from moolakata.store.entities.projections import TaxFigure

    me = admin_client.get("/ui/api/session").json()["user"]["id"]
    saved(_figure(admin_client, year=2026, key="iraLimit", value=8000))
    ira = _row(admin_client, 2026, "iraLimit")
    with server.db.read(unscoped="test: a correction's row") as s:
        assert s.get(TaxFigure, ira["figureId"]).changedById == me
    saved(remove(admin_client, "TaxFg", {"id": ira["figureId"], "version": ira["version"]}))
    with server.db.read(unscoped="test: a correction's row") as s:
        row = s.get(TaxFigure, ira["figureId"])
        assert (row.deleted, row.deletedById) == (True, me)


def test_a_tax_correction_never_made_or_deleted_is_not_found(server, frozen, admin_client):
    """S16.11: a correction that doesn't stand, never made or deleted, is not found to change
    or delete, in those words."""
    r = change(admin_client, "TaxFg", {"id": new_id("TaxFg"), "version": 1}, value=1)
    _refused(r, 404, None, "resource-not-found", msg.text("resource-not-found"))
    saved(_figure(admin_client, year=2026, key="iraLimit", value=8000))
    ira = _row(admin_client, 2026, "iraLimit")
    gone = {"id": ira["figureId"], "version": ira["version"]}
    saved(remove(admin_client, "TaxFg", gone))
    _refused(
        change(admin_client, "TaxFg", gone, value=8100),
        404,
        None,
        "resource-not-found",
        msg.text("resource-not-found"),
    )
    _refused(
        remove(admin_client, "TaxFg", gone),
        404,
        None,
        "resource-not-found",
        msg.text("resource-not-found"),
    )


def test_a_bitcoin_model_with_cases_gives_three_paths(server, jane):
    from test_account_world import _closes_installed
    from test_projection_edges import _bitcoin

    _bitcoin(server)
    p = retirement(jane, bitcoinModel="ark")
    # A typed amount with some crypto in it.
    typed = {"kind": "typed", "taxable": 100000, "allocation": {"usStocks": 80, "crypto": 20}}
    with _closes_installed():
        sc = saved(change(jane, "Prjct", p, builtOn=typed))["result"]["scenarios"]
    assert set(sc) == {"bear", "base", "bull"}
    assert sc["bear"][-1] < sc["base"][-1] < sc["bull"][-1]


def test_engine_withdrawals_run_the_money_out():
    plan = engine.Plan(
        start=100000,
        weights={"cash": 1.0},
        returns={"cash": 0.0},
        vols={"cash": 0.0},
        inflation=0.0,
        fees=0.0,
        first_year=2026,
        years=12,
        withdraw_from=1,
        withdrawal={"method": "fixed", "amount": 20000},
    )
    r = engine.run(plan)
    assert r.lasted == 0.0 and r.percentiles[50][5] == 0.0 and r.percentiles[50][4] == 20000


def test_a_bitcoin_model_drives_the_bitcoin_only():
    # Of the crypto, the model drives the bitcoin's part; other coins keep the crypto
    # assumption.
    base = dict(
        start=100_000.0,
        weights={"crypto": 1.0},
        returns={"crypto": 0.0},
        vols={"crypto": 0.0},
        inflation=0.0,
        fees=0.0,
        first_year=2026,
        years=2,
        crypto_path=[2.0, 2.0],
    )
    all_btc = engine._expected_return(engine.Plan(**base, bitcoin_share=1.0))
    half = engine._expected_return(engine.Plan(**base, bitcoin_share=0.5))
    assert list(all_btc) == [1.0, 1.0] and list(half) == [0.5, 0.5]


def test_the_bitcoin_models_figures_are_kept_once_and_corrected_by_an_admin(admin_client, jane):
    """S16.19: each model's figures, under its name and source, not by year; an admin's
    correction is marked and moves the model's path; a target out of order is refused at
    Save; the shipped value again removes it; one who isn't an admin reads none."""
    t = admin_client.get("/ui/api/settings/bitcoin-models").json()
    assert [m["key"] for m in t["models"]] == [
        "powerLaw", "logRegression", "stockToFlow", "saylor", "ark"]  # fmt: skip
    ark = next(x for x in t["rows"] if x["key"] == "arkBase")
    assert (ark["model"], ark["label"], ark["value"], ark["corrected"]) == (
        "ark", "Base", 1_200_000, False)  # fmt: skip
    fig = {"key": "arkBase", "value": 2_500_000}
    op = {"op": "create", "entity": "MdlFg", "id": new_id("MdlFg"), "fields": fig}
    r = admin_client.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 422, r.text
    assert r.json()["errors"][0]["message"] == (
        msg.text("scenarios-out-of-order", {"name": "ARK, 2030"})
    )
    fig["value"] = 0
    r = admin_client.post("/ui/api/save", json={"ops": [op]})
    assert r.json()["errors"][0]["code"] == "target-invalid"
    fig["value"] = 1_500_000
    t = saved(admin_client.post("/ui/api/save", json={"ops": [op]}))
    ark = next(x for x in t["rows"] if x["key"] == "arkBase")
    assert (ark["value"], ark["shipped"], ark["corrected"]) == (1_500_000, 1_200_000, True)
    again = {"op": "create", "entity": "MdlFg", "id": new_id("MdlFg"), "fields": fig}
    r = admin_client.post("/ui/api/save", json={"ops": [again]})
    assert r.status_code == 409 and r.json()["errors"][0]["code"] == "figure-corrected-already"
    assert jane.get("/ui/api/settings/bitcoin-models").status_code == 403
    correction = {"id": ark["figureId"], "version": ark["version"]}
    # A correction changed again stays a correction, of its new value.
    t = saved(change(admin_client, "MdlFg", correction, value=1_600_000))
    ark = next(x for x in t["rows"] if x["key"] == "arkBase")
    assert (ark["value"], ark["corrected"]) == (1_600_000, True)
    correction = {"id": ark["figureId"], "version": ark["version"]}
    r = change(admin_client, "MdlFg", correction, value=1_200_000)
    assert r.json()["errors"][0]["code"] == "figure-shipped-unchanged"
    r = change(admin_client, "MdlFg", correction, key="arkBear", value=1)
    assert r.json()["errors"][0]["code"] == "correction-figure-fixed"
    assert remove(admin_client, "MdlFg", correction).status_code == 200
    # One gone is no correction to change.
    gone = {**correction, "version": correction["version"] + 1}
    assert change(admin_client, "MdlFg", gone, value=1_700_000).status_code == 404
    t = admin_client.get("/ui/api/settings/bitcoin-models").json()
    ark = next(x for x in t["rows"] if x["key"] == "arkBase")
    assert (ark["value"], ark["corrected"]) == (1_200_000, False)


def test_every_year_a_book_may_cover_has_its_own_figures(admin_client):
    # A book ten years back takes that year's figures, never 2025's; a past year lists
    # its tax figures only.
    t = admin_client.get("/ui/api/settings/tax-tables", params={"year": 2016}).json()
    assert t["year"] == 2016 and 2016 in t["years"]
    rows = {r["key"]: r["value"] for r in t["rows"]}
    assert rows["iraLimit"] == 5500 and rows["giftExclusion"] == 14000
    assert "collegePublic" not in rows and "federalDueMonth" in rows
    fig = {"year": 2016, "key": "collegePublic", "value": 1}
    op = {"op": "create", "entity": "TaxFg", "id": new_id("TaxFg"), "fields": fig}
    r = admin_client.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "figure-not-of-year"


def test_the_tracking_floor_is_a_minimum_width():
    # A narrow band widens to 2% of its median; a wide one is left as it is.
    from moolakata.projections import widened

    D = Decimal
    assert widened(D(100), D(100), D(100)) == (D(98), D(100), D(102))
    assert widened(D(80), D(100), D(120)) == (D(80), D(100), D(120))


def test_the_years_a_projection_runs_are_bounded(jane):
    # A birth date centuries back, or a date a thousand years on, would stall the server.
    r = make(
        jane,
        "Prjct",
        name="Far",
        goal="retirement",
        builtOn={"kind": "typed", "amount": "1000"},
        inputs={
            "people": [
                {"birthDate": "1000-01-01"},
                {"birthDate": "1980-01-01"},
                {"birthDate": "1990-01-01"},
            ],
            "income": [{"fromAge": 900, "monthly": 10}],
            "date": "3026-01-01",
            "firstYear": 9999,
        },
    )
    assert r.status_code == 422
    assert {e["field"] for e in r.json()["errors"]} >= {
        "inputs.people",
        "inputs.income.0.fromAge",
        "inputs.date",
        "inputs.firstYear",
    }
    r = make(
        jane,
        "Prjct",
        name="Old",
        goal="retirement",
        builtOn={"kind": "typed", "amount": "1000"},
        inputs={"people": [{"birthDate": "1800-01-01"}]},
    )
    assert "inputs.people.0" in {e["field"] for e in r.json()["errors"]}, "a copy is refused"


def test_a_viewer_tracks_only_the_accounts_shared_with_them(server, jane):
    # S6.1: the projection's results, and the balance of only the accounts they can see.
    shared = new_account(jane, name="Joint savings", type="savings")
    own = new_account(jane, name="Jane's savings", type="savings")
    add(jane, shared["id"], "1000.00", "2026-10-01")
    add(jane, own["id"], "9000.00", "2026-10-01")
    r = make(
        jane,
        "Prjct",
        name="House",
        goal="savings",
        builtOn={"kind": "accounts", "ids": [shared["id"], own["id"]]},
        inputs={"target": 50000, "date": "2030-01-01", "monthly": 500, "fees": 0.1},
    )
    pid = r.json()["id"]
    jane.post(f"/ui/api/projections/{pid}/activate")
    john = make_user(server, "john")
    for kind, item in (("projection", pid), ("account", shared["id"])):
        r = share(jane, kind, item, users={john.id: "read"})
        assert r.status_code == 200, r.text
    mine = jane.get(f"/ui/api/projections/{pid}").json()["tracking"]
    assert mine["band"] and Decimal(str(mine["points"][-1][1])) == 10000
    theirs = sign_in(server, "john").get(f"/ui/api/projections/{pid}").json()["tracking"]
    assert theirs["partial"] and theirs["band"] == [] and theirs["status"] == mine["status"]
    assert Decimal(str(theirs["points"][-1][1])) == 1000, "only the joint account's balance"


@pytest.mark.parametrize("kind", ["portfolio", "accounts"])
def test_one_shared_a_projection_sees_its_results_over_what_it_is_built_on(server, jane, kind):
    # S6.1, S10.3.4: its results are the projection's, worked out over its owner's accounts,
    # though what it is built on isn't shared with them; named by its name all the same.
    own = new_account(jane, name="Jane's savings", type="savings")
    add(jane, own["id"], "9000.00", "2026-10-01")
    built = {"kind": "accounts", "ids": [own["id"]]}
    if kind == "portfolio":
        port = make(jane, "Portf", name="Jane's nest egg", accountIds=[own["id"]])
        assert port.status_code == 200, port.text
        built = {"kind": "portfolio", "id": port.json()["id"]}
    r = make(jane, "Prjct", name="House", goal="savings", builtOn=built,
             inputs={"target": 50000, "date": "2030-01-01", "monthly": 500,
                     "fees": 0.1})  # fmt: skip
    pid = r.json()["id"]
    john = make_user(server, "john")
    assert share(jane, "projection", pid, users={john.id: "read"}).status_code == 200
    mine = jane.get(f"/ui/api/projections/{pid}").json()
    johns = sign_in(server, "john")
    (row,) = johns.get("/ui/api/projections").json()["items"]
    theirs = johns.get(f"/ui/api/projections/{pid}").json()
    assert theirs["result"]["start"] == mine["result"]["start"] == Decimal("9000.00")
    assert theirs["result"]["percentiles"] == mine["result"]["percentiles"]
    assert mine["builtOnLabel"] in ("Portfolio: Jane's nest egg", "Jane's savings")
    assert row["builtOnLabel"] == theirs["builtOnLabel"] == mine["builtOnLabel"]
    assert theirs["builtOn"] != built, "to choose among, only what is shared with them"
    # Shared with them, it is named as its owner names it: the portfolio, though its one
    # account isn't shared with them; the account.
    item = ("portfolio", built["id"]) if kind == "portfolio" else ("account", own["id"])
    assert share(jane, *item, users={john.id: "read"}).status_code == 200
    seen = johns.get(f"/ui/api/projections/{pid}").json()
    assert seen["builtOnLabel"] == mine["builtOnLabel"]
    assert seen["builtOn"] == built, "and by its id"


def test_a_shared_projection_shows_on_a_dashboard_when_its_receiver_asks(server, jane):
    # S6.8.3: a set of the receiver's own record, through the save.
    p = retirement(jane)
    jane.post(f"/ui/api/projections/{p['id']}/activate")
    john_user = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john_user.id: "read"}).status_code == 200
    john = sign_in(server, "john")
    assert john.get(f"/ui/api/projections/{p['id']}").json()["shown"] is False
    me = john.get("/ui/api/profile").json()
    saved(change(john, "User", me, shownProjectionIds=[p["id"]]))
    assert john.get(f"/ui/api/projections/{p['id']}").json()["shown"] is True
    assert john.get("/ui/api/profile").json()["shownProjectionIds"] == [p["id"]]
    me = jane.get("/ui/api/profile").json()
    r = change(jane, "User", me, shownProjectionIds=[p["id"]])
    assert r.status_code == 422
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"], e["message"]) == (
        "shownProjectionIds",
        "projections-is-own",
        msg.text("projections-is-own"),
    )
    # Hidden again, then shown again: the one row, taken up again; hidden, it is marked
    # deleted as its receiver's doing.
    me = saved(change(john, "User", john.get("/ui/api/profile").json(), shownProjectionIds=[]))
    assert me["shownProjectionIds"] == []
    assert john.get(f"/ui/api/projections/{p['id']}").json()["shown"] is False
    with server.db.read(unscoped="test") as s:
        (row,) = s.scalars(select(ShownProjection).where(ShownProjection.userId == john_user.id))
        assert row.deletedById == john_user.id
    me = saved(change(john, "User", me, shownProjectionIds=[p["id"]]))
    assert me["shownProjectionIds"] == [p["id"]]
    # One not shared with them is refused at its field.
    r = change(john, "User", me, shownProjectionIds=["Prjct_00000000000000000000000000"])
    assert r.status_code == 422
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"], e["message"]) == (
        "shownProjectionIds",
        "projection-unshared",
        msg.text("projection-unshared"),
    )


# ---------- the saving that reaches a target (S6.4.2.4)


def _plan(start: float, days: int) -> tuple[engine.Plan, int]:
    """A savings plan to a date `days` away, as `prepare` makes one: the last year counts
    its part."""
    import math

    span = days / 365.25
    idx = max(1, math.ceil(span))
    plan = engine.Plan(start=start, weights={"usStocks": 0.6, "cash": 0.4},
                       returns={"usStocks": 0.07, "cash": 0.03},
                       vols={"usStocks": 0.16, "cash": 0.01}, inflation=0.025, fees=0.001,
                       first_year=2026, years=idx + 1, contribute_years=idx,
                       last_part=span - (idx - 1), seed=7)  # fmt: skip
    return plan, idx


def _reaches(plan: engine.Plan, target: float, idx: int, chance: float, saving: float) -> bool:
    """Whether a yearly saving reaches the target, on the runs `needed_saving` draws."""
    import numpy as np

    trial = engine.Plan(**{**plan.__dict__, "runs": 400})
    rets = engine._returns(trial, np.random.default_rng(plan.seed), trial.runs)
    path, _ = engine._simulate(engine.Plan(**{**trial.__dict__, "contribution": saving}), rets)
    return bool((path[:, idx] >= target).mean() >= chance)


@pytest.mark.parametrize("days", [10, 91, 182, 365, 366, 913, 2190])
@pytest.mark.parametrize("start", [0.0, 4_000.0, 13_000.0])
@pytest.mark.parametrize("chance", [0.9, 0.5])
def test_the_saving_named_reaches_the_target_and_a_dollar_less_doesnt(days, start, chance):
    """Every case of one kind of bug: a search that assumed its bound was enough. Across dates
    (days, months, a year either side of one, years), starts (nothing, part, past the target) and
    both chances asked (savings 90%, education 50%), the saving named is the least that reaches the
    target, to the dollar a year."""
    plan, idx = _plan(start, days)
    target = 12_000.0
    got = engine.needed_saving(plan, target, idx, chance)
    assert got is not None
    if _reaches(plan, target, idx, chance, 0.0):
        assert got == 0.0
    else:
        assert _reaches(plan, target, idx, chance, got)
        assert not _reaches(plan, target, idx, chance, got - engine.PRECISION)


def test_no_saving_changes_todays_balance_and_the_search_has_an_end(monkeypatch):
    plan, idx = _plan(0.0, 91)
    assert engine.needed_saving(plan, 12_000.0, 0) is None, "a date of today"
    monkeypatch.setattr(engine, "DOUBLINGS", 3)
    assert engine.needed_saving(plan, 12_000.0, idx) is None, "past what the search goes to"


def test_a_target_months_away_names_a_saving_that_reaches_it(jane):
    """A target under a year: $12,000 by Apr 13, 2027 from nothing, in cash: the saving named
    reaches it, where $1,000 a month (a bound assumed enough) reaches half."""
    inputs = {"target": 12000, "date": "2027-04-13", "monthly": 1000, "fees": 0.1}
    built = {"kind": "typed", "amount": 0, "allocation": {"cash": 100}}
    r = make(jane, "Prjct", name="Car", goal="savings", builtOn=built, inputs=inputs)
    assert r.status_code == 200, r.text
    a = r.json()["result"]["answer"]
    assert a["chance"] == 0 and 1_950 < a["neededMonthly"] < 2_100
    inputs["monthly"] = a["neededMonthly"]
    again = saved(change(jane, "Prjct", r.json(), inputs=inputs))
    assert again["result"]["answer"]["chance"] >= 0.9


def test_an_answer_no_saving_reaches_says_so(jane, monkeypatch):
    monkeypatch.setattr(engine, "DOUBLINGS", 0)
    inputs = {"target": 12000, "date": "2027-04-13", "monthly": 0, "fees": 0.1}
    built = {"kind": "typed", "amount": 0, "allocation": {"cash": 100}}
    r = make(jane, "Prjct", name="Car", goal="savings", builtOn=built, inputs=inputs)
    assert r.status_code == 200, r.text
    assert r.json()["result"]["answer"]["neededMonthly"] is None


def test_a_saving_that_stops_mid_year_counts_its_part_and_rises_each_year():
    """The model's savings in a year (S6.4): a year's contribution rising by its growth, the last
    year of saving counting its part (school's start). No returns, no fees."""
    plan = engine.Plan(start=0.0, weights={"cash": 1.0}, returns={"cash": 0.0},
                       vols={"cash": 0.0}, inflation=0.0, fees=0.0, first_year=2026, years=4,
                       contribution=1000.0, contribution_growth=0.1, contribute_years=2,
                       contribute_part=0.25)  # fmt: skip
    path, _ = engine._simulate(plan, engine._expected_return(plan)[None, :])
    assert path[0].tolist() == pytest.approx([0.0, 1000.0, 1000.0 + 1100.0 * 0.25, 1275.0])


def test_a_school_year_left_short_fails_the_run_though_the_years_after_are_paid():
    """S6.4.2.1, S6.2.2: a run lasts while it pays each year's need in full: an education run
    short in its first year of school has failed, though its savings pay the next year
    whole. No returns, fees or inflation: 1,000 saved against 1,500, then 2,000."""
    plan = engine.Plan(start=0.0, weights={"cash": 1.0}, returns={"cash": 0.0},
                       vols={"cash": 0.0}, inflation=0.0, fees=0.0, first_year=2026, years=4,
                       contribution=1000.0, contribution_growth=1.0, contribute_years=3,
                       withdraw_from=1, withdrawal={"method": "costs", "amount": 1500.0,
                                                    "years": 2, "growth": 0.0})  # fmt: skip
    path, alive = engine._simulate(plan, engine._expected_return(plan)[None, :])
    assert path[0].tolist() == pytest.approx([0.0, 0.0, 500.0, 4500.0])
    assert alive.tolist() == [False]


@pytest.mark.parametrize(("need", "lasted"), [(0.005, True), (0.006, False)])
def test_a_retirement_short_by_half_a_cent_still_paid_its_year(need, lasted):
    """S6.4.2.1: a run pays each year's need in full to the cent: one short by half a cent,
    with nothing held, still paid it; a tenth of a cent more is short."""
    plan = engine.Plan(start=0.0, weights={"cash": 1.0}, returns={"cash": 0.0},
                       vols={"cash": 0.0}, inflation=0.0, fees=0.0, first_year=2026, years=2,
                       withdraw_from=1,
                       withdrawal={"method": "amount", "amount": need})  # fmt: skip
    _, alive = engine._simulate(plan, engine._expected_return(plan)[None, :])
    assert alive.tolist() == [lasted]


def _flat(start: float) -> tuple[engine.Plan, int]:
    """A plan with no returns, fees or spread: what is saved is what there is."""
    return engine.Plan(start=start, weights={"cash": 1.0}, returns={"cash": 0.0},
                       vols={"cash": 0.0}, inflation=0.0, fees=0.0, first_year=2026, years=2,
                       contribute_years=1), 1  # fmt: skip


def test_a_target_met_exactly_needs_nothing_and_a_quarter_short_needs_a_quarter(monkeypatch):
    plan, idx = _flat(1_000.0)
    assert engine.needed_saving(plan, 1_000.0, idx) == 0.0, "exactly at the target reaches it"
    monkeypatch.setattr(engine, "PRECISION", 0.01)
    plan, idx = _flat(999.75)
    assert engine.needed_saving(plan, 1_000.0, idx) == pytest.approx(0.25, abs=0.01)


def test_a_target_under_a_year_away_is_one_part_year(server, jane):
    """A savings date months away is the projection's first year, counting its part (S6.4.2.1)."""
    from moolakata import projections
    from moolakata.store.entities.projections import Projection

    inputs = {"target": 12000, "date": "2027-04-13", "monthly": 1000, "fees": 0.1}
    built = {"kind": "typed", "amount": 0, "allocation": {"cash": 100}}
    p = make(jane, "Prjct", name="Car", goal="savings", builtOn=built, inputs=inputs).json()
    with server.db.read(unscoped="test") as s:
        row = s.get(Projection, p["id"])
        prep = projections.prepare(s, row, row.ownerId)
    days = (dt.date(2027, 4, 13) - T0.date()).days
    assert prep.target_index == 1 and prep.plan.years == 2
    assert prep.plan.last_part == pytest.approx(days / 365.25)
