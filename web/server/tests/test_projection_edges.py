"""Projections at their edges (requirements S6): each input refused at its field (R3.11,
S13.8.3), never an error out of the model."""

import datetime as dt
import itertools
import json
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import change, default_set, make, new_id, saved
from test_projections import T0

from moolakata import clock
from moolakata import words as msg
from moolakata import words as table
from moolakata.ids import SYSTEM


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane", born=1979)
    yield sign_in(server, "jane")
    clock.fix(None)


def bare(unready: list[dict]) -> list[dict]:
    """Why a projection is not worked out, without the words in pieces each carries (S17.3.11):
    its field, code, values and words."""
    return [{k: v for k, v in u.items() if k != "parts"} for u in unready]


def refused(r, field, code="input-invalid"):
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [(field, code)]


@pytest.mark.parametrize("amount", ["NaN", "inf", "-inf", float("nan"), float("inf"), -1,
                                    1e11, "1e11", "lots", "", True, None])  # fmt: skip
def test_a_typed_amount_is_a_finite_number_in_range(jane, amount):
    """R3.11: a typed amount that isn't a number of 0 or more within its bound is refused at
    its field, never sent on to the model."""
    built = {"kind": "typed", "amount": amount, "allocation": {"usStocks": 100}}
    r = make(jane, "Prjct", name="What if", goal="savings", builtOn=built,
             inputs={"target": 1000, "date": "2028-01-01", "monthly": 0,
                     "fees": 0.1})  # fmt: skip
    refused(r, "builtOn.amount", "amount-not-amount")


def test_a_typed_amount_of_nothing_its_most_or_a_decimal_is_taken(jane):
    for amount in (0, 1e10, "1000.50"):
        built = {"kind": "typed", "amount": amount, "allocation": {"cash": 100}}
        r = make(jane, "Prjct", name="What if", goal="savings", builtOn=built,
                 inputs={"target": 1000, "date": "2028-01-01", "monthly": 0,
                     "fees": 0.1})  # fmt: skip
        assert r.status_code == 200, r.text


RETIRE = {"people": [{"personId": "@me", "retireAge": 62}],
          "income": [{"label": "Pension", "person": 0, "fromAge": 67, "monthly": 900,
                      "inflates": True, "taxed": 100}],
          "contribution": {"taxable": 30000, "growth": 3}, "horizonAge": 95,
          "fees": 0.1}  # fmt: skip
PENSION = {"person": 0, "fromAge": 67, "monthly": 1, "inflates": True, "taxed": 100}
US = "overrides.classes.usStocks"
TYPED = {"kind": "typed", "amount": 500000, "allocation": {"usStocks": 60, "bonds": 40}}
# A retirement's typed amount is one per bucket (S6.5).
TYPED_RET = {"kind": "typed", "taxable": 500000, "allocation": {"usStocks": 60, "bonds": 40}}


def _typed(goal: str) -> dict:
    return TYPED_RET if goal == "retirement" else TYPED


def _as_goal(goal: str, built: dict) -> dict:
    """A typed amount as the goal types it: a retirement's all taxable (S6.5.1)."""
    if goal != "retirement" or built.get("kind") != "typed" or "amount" not in built:
        return built
    return {**{k: v for k, v in built.items() if k != "amount"}, "taxable": built["amount"]}


SPENT = {"monthly": 0, "fees": 0.1}  # a goal saving nothing more, at the usual fees
# An education goal's school as the form sends it: from 18, four years, at the public average.
SCHOOLING = {"startAge": 18, "schoolYears": 4, "costBasis": "public"}


def _named(c, inputs: dict) -> dict:
    """The inputs with their people named: @me the signed-in user's person, @jim a person
    born in 1980, @john one with no birth date, each made when first asked for."""
    text = json.dumps(inputs)
    if '"@me"' in text:
        text = text.replace('"@me"', json.dumps(c.get("/ui/api/profile").json()["personId"]))
    for key, name, born in (("@jim", "Jim", 1980), ("@john", "John", None)):
        if f'"{key}"' in text:
            body = {"name": name, "sex": "male"} | ({"birthDate": f"{born}-01-01"} if born else {})
            text = text.replace(f'"{key}"', json.dumps(made(make(c, "Persn", **body))["id"]))
    return json.loads(text)


def _retire(c, built=TYPED_RET, **inputs):
    return make(c, "Prjct", name="Retire", goal="retirement", builtOn=built,
                inputs=_named(c, {**RETIRE, **inputs}))  # fmt: skip


@pytest.mark.parametrize(
    ("inputs", "field", "code"),
    [
        ({"withdrawal": {"method": "fixed", "amount": "lots"}}, "withdrawal.amount",
         "input-negative"),
        ({"withdrawal": {"method": "fixed", "amount": None}}, "withdrawal.amount",
         "input-required"),
        ({"withdrawal": {"method": "fixed"}}, "withdrawal.amount", "input-required"),
        ({"withdrawal": {"method": "fixed", "amount": -1}}, "withdrawal.amount", "input-negative"),
        ({"withdrawal": {"method": "percent", "percent": None}}, "withdrawal.percent",
         "input-required"),
        ({"withdrawal": {"method": "percent", "percent": 101}}, "withdrawal.percent",
         "input-percent-invalid"),
        ({"withdrawal": "fourPercent"}, "withdrawal", "input-not-group"),
        ({"overrides": {"inflation": "x"}}, "overrides.inflation", "input-rate-invalid"),
        ({"overrides": {"inflation": 21}}, "overrides.inflation", "input-rate-invalid"),
        ({"overrides": {"classes": {"usStocks": {"return": None}}}}, f"{US}.return",
         "input-return-invalid"),
        ({"overrides": {"classes": {"usStocks": {"volatility": -1}}}}, f"{US}.volatility",
         "input-volatility-invalid"),
        ({"overrides": {"classes": {"usStocks": {"growth": 1}}}}, f"{US}.growth", "figure-unknown"),
        ({"overrides": {"classes": {"usStocks": 7}}}, US, "class-unknown"),
        ({"overrides": {"classes": {"gold": {"return": 5}}}}, "overrides.classes.gold",
         "class-unknown"),
        ({"overrides": {"taxes": 5}}, "overrides.taxes", "input-unknown"),
        ({"overrides": []}, "overrides", "input-not-group"),
        ({"income": [{**PENSION, "person": "x"}]}, "income.0.person", "input-person-invalid"),
        ({"income": [{**PENSION, "person": 1}]}, "income.0.person", "input-person-invalid"),
        ({"income": [{**PENSION, "fromAge": None}]}, "income.0.fromAge", "input-required"),
        ({"income": [{**PENSION, "monthly": None}]}, "income.0.monthly", "input-required"),
        ({"income": [{**PENSION, "inflates": None}]}, "income.0.inflates", "input-required"),
        ({"income": [{**PENSION, "inflates": "no"}]}, "income.0.inflates", "input-flag-invalid"),
        ({"income": [{**PENSION, "label": 5}]}, "income.0.label", "input-text-invalid"),
        ({"income": ["pension"]}, "income.0", "input-not-group"),
        ({"people": ["Jane"]}, "people.0", "input-not-group"),
        ({"people": [{"personId": "@me", "retireAge": 62, "birthDate": "1979-01-01"}]}, "people.0",
         "input-retirement-invalid"),
        ({"people": [{"retireAge": 62}]}, "people.0.personId", "person-required"),
        ({"people": [{"personId": 5, "retireAge": 62}]}, "people.0.personId", "person-required"),
        ({"people": [{"personId": "Persn_gone", "retireAge": 62}]}, "people.0.personId",
         "person-required"),
        ({"people": [{"personId": "@me", "retireAge": 62}] * 2}, "people.1.personId",
         "person-repeated"),
        ({"people": [{"personId": "@john", "retireAge": 62}]}, "people.0.birthDate",
         "birth-date-unset"),
        ({"people": [{"personId": "@me"}]}, "people.0.retireAge", "input-required"),
        ({"people": []}, "people", "people-invalid"),
        ({"people": None}, "people", "people-invalid"),
        ({"people": [{"personId": "@me", "retireAge": None}]}, "people.0.retireAge",
         "input-required"),
        ({"until": "soon"}, "until", "until-invalid"),
        ({"until": {}}, "until", "until-invalid"),
        ({"until": {"age": 55, "date": "2030-01-01"}}, "until", "until-invalid"),
        ({"until": {"age": 55}}, "until.person", "person-not-of-projection"),
        ({"until": {"age": 55, "person": 1}}, "until.person", "person-not-of-projection"),
        ({"until": {"age": 55, "person": True}}, "until.person", "person-not-of-projection"),
        ({"until": {"age": None, "person": 0}}, "until.age", "input-age-invalid"),
        ({"until": {"age": 55.5, "person": 0}}, "until.age", "input-age-invalid"),
        ({"until": {"age": 63, "person": 0}}, "until.age", "until-too-late"),
        ({"until": {"date": "2041-01-01"}}, "until.date", "until-too-late"),
        ({"contribution": None}, "contribution", "input-not-group"),
        ({"contribution": 3000}, "contribution", "input-not-group"),
        ({"runs": None}, "runs", "input-required"),
        ({"bitcoinModel": "moon"}, "bitcoinModel", "input-model-invalid"),
    ],
)  # fmt: skip
def test_every_input_the_model_reads_is_checked_at_its_field(jane, inputs, field, code):
    """S13.8.3, R3.11: an input the model reads that isn't of its kind and range is refused
    at its field, never a server error."""
    refused(_retire(jane, **inputs), f"inputs.{field}", code)


def test_a_person_without_a_birth_year_is_refused_by_name(jane):
    """S6.2.1, S10.10, R3.11: a person's birth date is theirs; one not set is refused, named,
    never taken from another's."""
    r = _retire(jane, people=[{"personId": "@me", "retireAge": 62},
                              {"personId": "@john", "retireAge": 62}])  # fmt: skip
    refused(r, "inputs.people.1.birthDate", "birth-date-unset")
    assert r.json()["errors"][0]["message"] == (
        msg.text("birth-date-unset", {"name": "John", "where": "people"})
    )


def test_a_person_it_names_no_longer_is_said_in_place_of_its_figures(server, jane):
    """S6.2.1, R3.11: an entry naming nobody, as an earlier version's left one matching no
    person, isn't worked out: it says to choose who it is, as its headline too, and is
    refused at Save until chosen."""
    from moolakata.store.entities.projections import Projection

    p = made(_retire(jane))
    with server.db.tx(unscoped="test: an entry naming nobody") as s:
        row = s.get(Projection, p["id"])
        row.inputs = json.dumps({**json.loads(row.inputs), "people": [{"retireAge": 62}]})
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    said = [{"field": "inputs.people.0.personId", "code": "person-required", "values": {},
             "message": msg.text("person-required")}]  # fmt: skip
    # Away from its field, the headline names it (S12.15.4).
    headline = "Person is required"
    assert bare(got["result"]["unready"]) == said and got["headline"] == headline
    row = next(x for x in jane.get("/ui/api/projections").json()["items"] if x["id"] == p["id"])
    assert row["headline"] == headline
    refused(change(jane, "Prjct", got, name="Retire again"), "inputs.people.0.personId",
            "person-required")  # fmt: skip


def test_a_savings_target_on_a_loan_alone_has_nothing_to_track(jane):
    """S6.7.3, S6.4.2.2: a projection leaves a loan out of its start and its tracking alike;
    built on a loan alone, there is no balance to track it against: untracked, never on track
    with nothing drawn."""
    from test_accounts import new_account

    loan = new_account(jane, name="Mortgage", type="mortgage")
    p = _saving(jane, "Pay it down", {"kind": "accounts", "ids": [loan["id"]]})
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    track = got["tracking"]
    assert track["status"] == "untracked" and track["points"] == []
    # S13.8.2: its start of nothing is still an exact figure, written with its point.
    start = got["result"]["start"]
    assert isinstance(start, Decimal) and start == 0


def test_a_retirement_reads_its_peoples_birth_years_live(jane):
    """S6.2.1, S10.10: a projection names its people; their birth dates are read from them
    each time, so one changed shows in its ages without editing it, and one cleared leaves it
    unworked, saying why, until set again."""
    from edits import change, saved

    p = made(_retire(jane, people=[{"personId": "@jim", "retireAge": 62}]))
    jim = jane.get(f"/ui/api/persons/{p['inputs']['people'][0]['personId']}").json()
    assert p["result"]["answer"]["people"] == [
        {"personId": jim["id"], "name": "Jim", "birthDate": "1980-01-01", "retireAge": 62}
    ]
    assert p["result"]["answer"]["retireYear"] == 2042
    jim = saved(change(jane, "Persn", jim, birthDate="1983-01-01"))
    now = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert now["inputs"] == p["inputs"], "nothing in it changed"
    assert now["result"]["answer"]["people"][0]["birthDate"] == "1983-01-01"
    assert now["result"]["answer"]["retireYear"] == 2045
    saved(change(jane, "Persn", jim, birthDate=None))
    now = jane.get(f"/ui/api/projections/{p['id']}").json()
    words = msg.text("birth-date-unset", {"name": "Jim", "where": "people"})
    unset = {"field": "inputs.people.0.birthDate", "code": "birth-date-unset",
             "values": {"name": "Jim", "where": "people"}, "message": words}  # fmt: skip
    assert bare(now["result"]["unready"]) == [unset]
    assert now["result"]["answer"] is None and now["headline"] == words
    r = jane.post(f"/ui/api/projections/{p['id']}/activate")
    refused(r, "inputs.people.0.birthDate", "birth-date-unset")


def test_a_couple_with_one_not_worked_out_is_unready_by_that_one(server, jane):
    """S6.2.1, R3.11: each person a retirement names is read live: one of a couple removed,
    it is unready at that one, never worked out on the other alone; and one naming no one at
    all asks for one person or a couple."""
    from edits import remove

    from moolakata.store.entities.projections import Projection

    p = made(_retire(jane, people=[{"personId": "@me", "retireAge": 62},
                                   {"personId": "@jim", "retireAge": 62}]))  # fmt: skip
    jim = jane.get(f"/ui/api/persons/{p['inputs']['people'][1]['personId']}").json()
    assert remove(jane, "Persn", jim).status_code == 200
    got = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]
    gone = {"field": "inputs.people.1.personId", "code": "person-required", "values": {},
            "message": msg.text("person-required")}  # fmt: skip
    assert bare(got["unready"]) == [gone]
    assert got["answer"] is None
    with server.db.tx(unscoped="test: a retirement naming no one") as s:
        row = s.get(Projection, p["id"])
        row.inputs = json.dumps({**json.loads(row.inputs), "people": []})
    got = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert bare(got["unready"]) == [
        {
            "field": "inputs.people",
            "code": "people-invalid",
            "values": {},
            "message": msg.text("people-invalid"),
        }
    ]


def test_a_users_birth_year_not_set_is_set_in_their_profile(server, jane):
    """S10.10, R3.11: a user's birth date is theirs to set, in their Profile; a person who
    isn't a user has theirs set on Gifts › People."""
    make_user(server, "john", sex="male")
    r = _retire(sign_in(server, "john"))
    refused(r, "inputs.people.0.birthDate", "birth-date-unset")
    assert r.json()["errors"][0]["message"] == (
        msg.text("birth-date-unset", {"name": "John", "where": "profile"})
    )


@pytest.mark.parametrize(
    ("goal", "inputs", "field", "code", "words"),
    [
        ("savings", {"until": {"age": 50}}, "inputs.until.personId", "person-required",
         msg.text("person-required")),
        ("savings", {"until": {"age": 50, "person": 0}}, "inputs.until", "until-invalid",
         msg.text("until-invalid")),
        ("savings", {"until": {"age": 50, "personId": "Prsn_none"}}, "inputs.until.personId",
         "person-unknown", msg.text("person-unknown")),
        ("savings", {"until": {"date": "2030-01-01"}}, "inputs.until.date", "until-after-target",
         msg.text("until-after-target")),
        ("education", {"until": {"age": 18}}, "inputs.until.age", "until-after-school",
         msg.text("until-after-school")),
        ("education", {"until": {"date": "2045-09-01"}}, "inputs.until.date", "until-after-school",
         msg.text("until-after-school")),
        ("education", {"until": {"age": 10, "person": 0}}, "inputs.until", "until-invalid",
         msg.text("until-invalid")),
    ],
)  # fmt: skip
def test_saving_stops_before_its_goal_never_after(jane, goal, inputs, field, code, words):
    """S6.1.2: an education goal's saving stops when school starts or earlier, at the
    beneficiary's age or on a date; a savings target's on or before its date, on a date."""
    if goal == "savings":
        r = make(jane, "Prjct", name="Car", goal="savings", builtOn=TYPED,
                 inputs={"target": 1000, "date": "2030-01-01", **SPENT, **inputs})  # fmt: skip
    else:
        gift = made(
            make(jane, "Persn", name="Lisa Doe", sex="female", birthDate=f"{2027 - 18}-01-01")
        )
        who = {"kind": "person", "id": gift["id"]}
        r = make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
                 inputs={"beneficiary": who, **SCHOOLING, **SPENT, **inputs})  # fmt: skip
    refused(r, field, code)
    assert r.json()["errors"][0]["message"] == words


@pytest.mark.parametrize(
    ("inputs", "field"),
    [
        ({"startAge": 20, "until": {"age": 19}}, None),
        ({"startAge": 20, "until": {"age": 20}}, "inputs.until.age"),
        ({"until": {"date": "2027-08-31"}}, None),
        ({"until": {"date": "2027-09-01"}}, "inputs.until.date"),
    ],
)  # fmt: skip
def test_an_education_plans_saving_stops_before_its_own_school_start(jane, inputs, field):
    """S6.1.2: an education goal's saving stops before school starts: at an age below the
    plan's own age school starts, or on a date before the Sep 1 its first year starts."""
    # Lisa is 18 in 2027, her first year of school at 18; at 20 it is 2029.
    gift = made(make(jane, "Persn", name="Lisa Doe", sex="female", birthDate=f"{2027 - 18}-01-01"))
    who = {"kind": "person", "id": gift["id"]}
    r = make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
             inputs={"beneficiary": who, **SCHOOLING, **SPENT, **inputs})  # fmt: skip
    if field is None:
        made(r)
    else:
        refused(r, field, "until-after-school")
        assert r.json()["errors"][0]["message"] == msg.text("until-after-school")


def test_a_savings_target_saves_until_a_household_persons_age(jane):
    """S6.1.2: a savings target's saving stops by its date, or earlier at a household
    person's age, the year they reach it; their birth date is needed, and the age must be
    reached by the date's year."""
    lisa = made(make(jane, "Persn", name="Lisa Doe", sex="female", birthDate="2018-01-01"))["id"]
    sam = made(make(jane, "Persn", name="Sam Roe", sex="male"))["id"]
    cash = {"kind": "typed", "amount": 1000, "allocation": {"cash": 100}}
    target = {"target": 50000, "date": "2030-06-01", "monthly": 500, "fees": 0.1}

    def car(until):
        return make(jane, "Prjct", name="Car", goal="savings", builtOn=cash,
                    inputs={**target, "until": until})  # fmt: skip

    r = car({"age": 13, "personId": lisa})
    refused(r, "inputs.until.age", "until-after-target")
    assert r.json()["errors"][0]["message"] == msg.text("until-after-target")
    # An age is placed by its year: one reached in the target date's own year is taken.
    made(car({"age": 12, "personId": lisa}))
    r = car({"age": 10, "personId": sam})
    refused(r, "inputs.until.personId", "date-or-birth-date-required")
    assert r.json()["errors"][0]["message"] == (
        msg.text("date-or-birth-date-required", {"name": "Sam Roe"})
    )
    full = _median(jane, "savings", target, cash)
    # Lisa is 10 in 2028: nothing goes in from then.
    early = _median(jane, "savings", {**target, "until": {"age": 10, "personId": lisa}}, cash)
    assert early[2027 - 2026] == full[2027 - 2026] and early[-1] < full[-1]
    # Lisa is 8 this year: an age already reached saves nothing more.
    reached = _median(jane, "savings", {**target, "until": {"age": 8, "personId": lisa}}, cash)
    assert reached == _median(jane, "savings", {**target, "monthly": 0}, cash)


def test_a_savings_targets_persons_age_ends_its_saving_for_one_not_shown_them(server, jane):
    """S6.1, S6.1.2: one shared a savings target whose saving stops at a household person's
    age sees the results its owner does, the person's birth date read though they don't see
    the person, never saving to the date as if no age were given."""
    from edits import share

    # Private: Jane's to see, never John's (S10.10.2).
    lisa = made(
        make(jane, "Persn", name="Lisa Doe", sex="female", birthDate="2018-01-01", private=True)
    )
    lisa = lisa["id"]
    cash = {"kind": "typed", "amount": 1000, "allocation": {"cash": 100}}
    target = {"target": 50000, "date": "2030-06-01", "monthly": 500, "fees": 0.1, **STILL}
    p = made(make(jane, "Prjct", name="Car", goal="savings", builtOn=cash,
                  inputs={**target, "until": {"age": 10, "personId": lisa}}))  # fmt: skip
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    assert johns.get(f"/ui/api/persons/{lisa}").status_code == 404
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    assert theirs["result"]["percentiles"] == p["result"]["percentiles"]


def test_saving_to_a_date_already_reached_saves_nothing_more():
    """S6.1.2: an end of saving on a date reached since the projection was saved (a save
    refuses one not in the future) saves nothing more, the date's own day included; a date
    ahead saves up to it, the part of its last year counting, never past the default."""
    from moolakata.projections import _until

    today = dt.date(2026, 10, 13)
    for when in ("2026-10-13", "2026-10-12", "2025-01-01"):
        assert _until({"date": when}, 3, 1.0, today, None) == (0, 1.0), when
    years, part = _until({"date": "2028-04-13"}, 3, 1.0, today, None)
    assert years == 2 and part == pytest.approx(0.5, abs=0.01)
    assert _until({"date": "2032-01-01"}, 3, 0.5, today, None) == (3, 0.5)


@pytest.mark.parametrize(
    ("date", "code", "words"),
    [
        ("", "date-invalid", msg.text("date-invalid")),
        (2030, "date-invalid", msg.text("date-invalid")),
        ("someday", "date-invalid", msg.text("date-invalid")),
        ("2026-10-13", "date-in-past", msg.text("date-in-past")),
        ("2127-01-01", "date-too-far", msg.text("date-too-far")),
        ("2200-01-01", "date-too-far", msg.text("date-too-far")),
    ],
)  # fmt: skip
def test_an_until_date_is_a_date_in_the_future(jane, date, code, words):
    """S6.1.2, S6.4, R3.11: an end of saving on a date is a date after today, in a year at
    most 100 on (today is in 2026), each refusal saying which."""
    r = _retire(jane, until={"date": date})
    assert r.status_code == 422, r.text
    got = [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]
    assert got == [("inputs.until.date", code, words)]


def test_an_until_date_100_years_on_is_taken(jane):
    """S6.4: a year 100 on from today's is within the 100 years, for an end of saving as for
    its target's date."""
    r = make(jane, "Prjct", name="Far", goal="savings", builtOn=TYPED,
             inputs={"target": 1000, "date": "2126-12-31", **SPENT,
                     "until": {"date": "2126-01-01"}})  # fmt: skip
    assert made(r)["inputs"]["until"] == {"date": "2126-01-01"}


def test_an_until_age_of_0_is_taken(jane):
    """S6.1.2: an end of saving at an age is one from 0 to 120: at 0 its saving is over."""
    p = made(_retire(jane, until={"age": 0, "person": 0}))
    assert p["inputs"]["until"] == {"age": 0, "person": 0}


@pytest.mark.parametrize(
    ("goal", "key"),
    [("savings", "targetDate"), ("retirement", "date"), ("retirement", "monthly"),
     ("savings", "people"), ("savings", "beneficiary"), ("education", "horizonAge"),
     ("education", "target"), ("retirement", "nonsense")],
)  # fmt: skip
def test_an_input_no_goal_reads_is_refused_at_its_field(jane, goal, key):
    """The API's convention (extra fields refused): a key the projection's goal type doesn't
    read is refused at its field, never kept unread: another goal's as not of the goal chosen
    (R3.11), one no goal reads as not of the record."""
    given = {
        "retirement": RETIRE,
        "savings": {"target": 1000, "date": "2030-01-01", **SPENT},
        "education": {**SCHOOLING, **SPENT},
    }[goal]
    inputs = _named(jane, {**given, key: "2030-01-01"})
    if goal == "education":
        inputs["beneficiary"] = {"kind": "person",
                                 "id": jane.get("/ui/api/profile").json()["personId"]}  # fmt: skip
    r = make(jane, "Prjct", name="Extra", goal=goal, builtOn=_typed(goal), inputs=inputs)
    assert r.status_code == 422, r.text
    extra = [e for e in r.json()["errors"] if e["field"] == f"inputs.{key}"]
    unknown = key in ("targetDate", "nonsense")
    assert extra and (extra[0]["code"], extra[0]["message"]) == (
        ("input.field-unknown", msg.text("input.field-unknown"))
        if unknown
        else ("field-not-of-kind", msg.text("field-not-of-kind"))
    )


def test_a_retirement_age_is_whole_years(jane):
    """R3.11: a retirement age is a whole number of years, never one cut down to it."""
    r = _retire(jane, people=[{"personId": "@me", "retireAge": 62.5}])
    refused(r, "inputs.people.0.retireAge", "input-not-whole")
    assert r.json()["errors"][0]["message"] == msg.text("input-not-whole")


@pytest.mark.parametrize(
    ("inputs", "field", "code", "words"),
    [
        ({"target": 1000}, "inputs.date", "date-required", table.text("date-required")),
        ({"date": "2030-01-01"}, "inputs.target", "input-required", table.text("input-required")),
        ({"target": 1000, "date": "someday", "until": {"date": "2029-01-01"}}, "inputs.date",
         "date-invalid", msg.text("date-invalid")),
        ({"target": 1000, "date": "someday", "until": {"age": 50, "personId": "@jim"}},
         "inputs.date", "date-invalid", msg.text("date-invalid")),
        ({"target": 1000, "until": {"date": "2029-01-01"}}, "inputs.date", "date-required",
         msg.text("date-required")),
        ({"target": 1000, "date": 20300101, "until": {"date": "2029-01-01"}}, "inputs.date",
         "date-invalid", msg.text("date-invalid")),
    ],
)  # fmt: skip
def test_a_savings_target_is_an_amount_by_a_date_given(jane, inputs, field, code, words):
    """S6.2.3, R3.11: a savings target's amount and date are each given, never read as 0 or
    three years on; a target date that isn't one is refused at it, and an end of saving
    against it waits for it, a person's age too."""
    r = make(jane, "Prjct", name="Car", goal="savings", builtOn=TYPED,
             inputs=_named(jane, {**SPENT, **inputs}))  # fmt: skip
    refused(r, field, code)
    assert r.json()["errors"][0]["message"] == words


def test_an_education_goal_saving_to_an_age_needs_their_birth_date(jane):
    """S6.1.2, R3.11: an age is reached in a year only a birth date gives: for a beneficiary
    without one it is refused, naming them, never read from a stand-in."""
    kid = made(make(jane, "Persn", name="Kid Doe", sex="female"))
    r = make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
             inputs={"beneficiary": {"kind": "person", "id": kid["id"]}, **SCHOOLING,
                     **SPENT, "firstYear": 2040, "until": {"age": 10}})  # fmt: skip
    refused(r, "inputs.until.age", "date-required-without-birth-date")
    assert r.json()["errors"][0]["message"] == msg.text(
        "date-required-without-birth-date", {"name": "Kid Doe"}
    )


def test_an_education_goal_saves_until_a_date_before_school(jane):
    """S6.1.2: a date before school starts ends the saving; it is kept."""
    gift = made(make(jane, "Persn", name="Lisa Doe", sex="female", birthDate="2018-01-01"))
    who = {"kind": "person", "id": gift["id"]}
    until = {"date": "2030-01-01"}
    p = made(make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
                  inputs={"beneficiary": who, **SCHOOLING, **SPENT, "until": until}))  # fmt: skip
    assert p["inputs"]["until"] == {"date": "2030-01-01"}


# Cash at a return with no swing: every run alike, whatever the seed, so two projections'
# medians compare exactly.
STILL = {"overrides": {"classes": {"cash": {"volatility": 0}}}}


def _median(c, goal, inputs, built=TYPED):
    built = _as_goal(goal, built)
    r = made(
        make(
            c,
            "Prjct",
            name="Until",
            goal=goal,
            builtOn=built,
            inputs=_named(c, {**inputs, **STILL}),
        )
    )
    return [float(v) for v in r["result"]["percentiles"]["50"]]


def test_contributions_stop_at_their_end(jane):
    """S6.1.2, S6.4.2.1: contributions go on until retirement, school's start or the target
    date, or stop earlier, at an age (the year it is reached) or on a date (part of its year
    counting); an end at the default is the default."""
    cash = {"kind": "typed", "amount": 1000, "allocation": {"cash": 100}}
    plain = {**RETIRE, "withdrawal": {"method": "fixed", "amount": 0}, "income": []}
    full = _median(jane, "retirement", plain, cash)
    # Jane, born 1979, retires at 62 in 2041: stopping at 62 is retiring's own end.
    assert _median(jane, "retirement", {**plain, "until": {"age": 62, "person": 0}}, cash) == full
    early = _median(jane, "retirement", {**plain, "until": {"age": 55, "person": 0}}, cash)
    assert early[2033 - 2026] == full[2033 - 2026] and early[2034 - 2026] < full[2034 - 2026]
    # From 55 (2034) on, nothing more goes in: the balance only grows.
    grown = [b / a for a, b in itertools.pairwise(early[8:16])]
    assert max(grown) - min(grown) < 1e-6, "the same growth each year, to the cent"
    dated = _median(jane, "retirement", {**plain, "until": {"date": "2034-07-01"}}, cash)
    assert early[-1] < dated[-1] < full[-1], "half of 2034's saving counts"
    target = {"target": 50000, "date": "2030-01-01", "monthly": 500, "fees": 0.1}
    full = _median(jane, "savings", target, cash)
    half = _median(jane, "savings", {**target, "until": {"date": "2028-01-01"}}, cash)
    assert half[-1] < full[-1]
    # A day before the date: almost all of its last part of a year saved.
    nearly = _median(jane, "savings", {**target, "until": {"date": "2029-12-31"}}, cash)
    assert half[-1] < nearly[-1] < full[-1] and nearly[-1] > full[-1] - 50


def test_an_education_goal_saves_until_the_age_given(jane):
    gift = made(make(jane, "Persn", name="Lisa Doe", sex="female", birthDate="2018-01-01"))
    who = {"kind": "person", "id": gift["id"]}
    cash = {"kind": "typed", "amount": 1000, "allocation": {"cash": 100}}
    goal = {"beneficiary": who, **SCHOOLING, "monthly": 300, "fees": 0.1}
    full = _median(jane, "education", goal, cash)
    early = _median(jane, "education", {**goal, "until": {"age": 12}}, cash)
    # Lisa is 12 in 2030: nothing goes in from then.
    assert early[2029 - 2026] == full[2029 - 2026] and early[2035 - 2026] < full[2035 - 2026]


def test_a_target_date_that_isnt_text_is_refused(jane):
    r = make(jane, "Prjct", name="Car", goal="savings", builtOn=TYPED,
             inputs={"target": 1000, "date": 20280101, "monthly": 0,
                     "fees": 0.1})  # fmt: skip
    refused(r, "inputs.date", "date-invalid")


@pytest.mark.parametrize(
    "allocation",
    [{"usStocks": 300, "cash": -200}, {"usStocks": "60"}, {"usStocks": float("nan")},
     {"gold": 100}, {"usStocks": 0}, {}, [60, 40], "60/40", {"usStocks": 101}],
)  # fmt: skip
def test_a_typed_mix_is_shares_of_the_classes_never_levered(jane, allocation):
    """S6.4.2.2: a typed amount gives its own mix, each class's share 0 to 100, some of it
    held: never a negative share that levers another."""
    refused(_retire(jane, {**TYPED_RET, "allocation": allocation}), "builtOn.allocation",
            "allocation-invalid")  # fmt: skip


@pytest.mark.parametrize("built", [{"kind": "accounts", "ids": 5},
                                   {"kind": "accounts", "ids": [{"id": "x"}]},
                                   {"kind": "portfolio", "id": 5}])  # fmt: skip
def test_what_it_is_built_on_names_ids(jane, built):
    r = _retire(jane, built)
    assert r.status_code == 422, r.text
    assert [e["field"] for e in r.json()["errors"]] == ["builtOn"]


SAVING = {"target": 1000, "date": "2028-01-01", **SPENT}


@pytest.mark.parametrize(
    ("given", "field", "code", "words"),
    [
        ({"name": ""}, "name", "name-required", msg.text("name-required")),
        ({"name": "x" * 81}, "name", "name-too-long", msg.text("name-too-long", {"most": 80})),
        ({"goal": "moon"}, "goal", "goal-invalid", msg.text("goal-invalid")),
        ({"builtOn": {"kind": "loan"}}, "builtOn", "built-on-invalid",
         msg.text("built-on-invalid")),
        ({"builtOn": {**TYPED, "amount": "lots"}}, "builtOn.amount", "amount-not-amount",
         msg.text("amount-not-amount")),
        ({"builtOn": {**TYPED, "allocation": {}}}, "builtOn.allocation", "allocation-invalid",
         msg.text("allocation-invalid")),
        ({"builtOn": {"kind": "portfolio", "id": 5}}, "builtOn", "portfolio-required",
         msg.text("portfolio-required")),
        ({"builtOn": {"kind": "portfolio", "id": "Prtfl_none"}}, "builtOn",
         "portfolio-required", msg.text("portfolio-required")),
        ({"builtOn": {"kind": "accounts", "ids": []}}, "builtOn", "accounts-unknown",
         msg.text("accounts-unknown")),
    ],
    ids=["blank-name", "long-name", "goal", "kind", "amount", "mix", "portfolio-id",
         "portfolio-unknown", "accounts"],
)  # fmt: skip
def test_a_projections_name_goal_and_backing_are_refused_at_their_field_saying_what_to_give(
    jane, given, field, code, words
):
    """R3.11, S13.8.3: a name, goal or what it is built on that isn't one is refused at its
    field, its words saying what is wanted there."""
    body = {"name": "Car", "goal": "savings", "builtOn": TYPED, "inputs": SAVING} | given
    r = make(jane, "Prjct", **body)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (field, code, words)
    ]


def test_a_projections_name_is_up_to_80_characters(jane):
    p = made(make(jane, "Prjct", name="x" * 80, goal="savings", builtOn=TYPED, inputs=SAVING))
    assert p["name"] == "x" * 80


def test_a_person_a_retirement_names_stays_though_its_owner_no_longer_sees_them(server, jane):
    """R3.14: a person a retirement already names stays named when its owner can no longer
    see them (made private by whoever added them); its other fields still change at Save."""
    make_user(server, "john")
    johns = sign_in(server, "john")
    jim = made(make(johns, "Persn", name="Jim", sex="male", birthDate="1980-01-01"))
    p = made(_retire(jane, people=[{"personId": jim["id"], "retireAge": 62}]))
    saved(change(johns, "Persn", jim, private=True))
    assert jane.get(f"/ui/api/persons/{jim['id']}").status_code == 404
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    after = saved(change(jane, "Prjct", got, name="Retire again"))
    assert after["inputs"]["people"] == [{"personId": jim["id"], "retireAge": 62}]


def test_a_person_its_owner_doesnt_see_is_refused_at_who_it_is(server, jane):
    """S6.2.1, S10.10.2: a retirement names a household person its owner sees; one private to
    whoever added them, not named in it already, is refused at who it is (R3.14 keeps only
    one it named)."""
    lisa = made(
        make(jane, "Persn", name="Lisa", sex="female", birthDate="1980-01-01", private=True)
    )
    make_user(server, "john")
    r = _retire(sign_in(server, "john"), people=[{"personId": lisa["id"], "retireAge": 62}])
    refused(r, "inputs.people.0.personId", "person-unknown")
    assert r.json()["errors"][0]["message"] == msg.text("person-unknown")


def test_no_withdrawal_given_is_the_4_percent_rule_and_taken(jane):
    """S6.2.1: a retirement's withdrawal left blank is the 4% rule, the one group of figures
    that may be; any other blank group is refused."""
    assert made(_retire(jane, withdrawal=None))["inputs"]["withdrawal"] is None
    refused(_retire(jane, contribution=None), "inputs.contribution", "input-not-group")


@pytest.mark.parametrize("share", [1, 0.5])
def test_a_typed_mix_is_shares_of_the_whole_so_any_share_held_is_all_of_it(jane, share):
    """S6.4.2.2: a typed amount's mix adds up to more than nothing and is read as shares of
    its whole: one class held at any share is the whole of it."""
    p = made(_retire(jane, {**TYPED_RET, "allocation": {"cash": share}}))
    assert p["result"]["weights"] == {"cash": Decimal(1)}


def test_a_figures_path_reads_a_groups_key_and_a_lists_place_never_past_its_end():
    """A figure's path names a key of a group, a digit one too, or a place in a list; a place
    past a list's end, or a word in one, names nothing: missing, so refused when asked for."""
    from moolakata.ui.projections import _num

    e = []
    _num({"a": {"0": 5}}, "a.0", 0, 10, e, "Ten or less.", asked=True)
    _num({"a": [5]}, "a.0", 0, 10, e, "Ten or less.", asked=True)
    assert e == []
    for path in ("a.1", "a.x"):
        _num({"a": [5]}, path, 0, 10, e, "Ten or less.", asked=True)
    assert [(x.field, x.code, x.message) for x in e] == [
        ("inputs.a.1", "input-required", msg.text("input-required")),
        ("inputs.a.x", "input-required", msg.text("input-required")),
    ]


def test_a_figure_left_blank_is_refused_only_where_it_is_read_as_it_is_or_asked_for():
    """R3.11: a figure given is a number within its bounds; a blank one (null) is no figure
    given, so it is refused only where the model reads it as it is (`required`) or its goal
    asks for it, never otherwise."""
    from moolakata.ui.projections import _num

    e = []
    _num({"a": None}, "a", 0, 10, e, "Ten or less.")
    assert e == []
    _num({"a": None}, "a", 0, 10, e, "Ten or less.", required=True)
    _num({}, "a", 0, 10, e, "Ten or less.", asked=True)
    _num({"a": 11}, "a", 0, 10, e, "Ten or less.")
    assert [x.field for x in e] == ["inputs.a"] * 3


def test_the_inputs_the_form_sends_are_taken(jane):
    r = _retire(jane, withdrawal={"method": "fixed", "amount": 60000},
                overrides={"inflation": 3, "classes": {"bonds": {"return": 3.5}}},
                bitcoinModel="", contribution={"taxable": 0, "growth": -20})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["result"]["assumptions"]["inflation"] == 3
    r = _retire(jane, {**TYPED_RET, "allocation": {"usStocks": 100, "cash": 0}},
                withdrawal={"method": "percent", "percent": 4},
                bitcoinModel="stockToFlow")  # fmt: skip
    assert r.status_code == 200, r.text


def made(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def _in_cents(xs) -> bool:
    return all(Decimal(str(x)) == Decimal(str(x)).quantize(Decimal("0.01")) for x in xs)


def _bitcoin(server, closes=(("2026-10-12", "100000"),), symbol="BTC"):
    """Bitcoin, with its stored daily closes (S4.6)."""
    import datetime as dt

    from moolakata import ids
    from moolakata.store.entities.accounts import Instrument
    from moolakata.store.entities.prices import Price

    iid = ids.new_id("Instr")
    with server.db.tx(unscoped="test") as s:
        s.add(Instrument(id=iid, symbol=symbol, name="Bitcoin", instrumentClass="crypto"))
        for day, close in closes:
            s.add(Price(instrumentId=iid, date=dt.date.fromisoformat(day), close=Decimal(close),
                        source="test"))  # fmt: skip


@pytest.fixture
def closes():
    """Stored closes value bitcoin, as on the running server."""
    from test_account_world import _closes_installed

    with _closes_installed():
        yield


def test_its_figures_go_out_in_cents(server, jane, closes):
    """S6.9: the fan's percentiles, its path at expected returns, each scenario's path and
    every money answer are rounded to cents and sent as exact numbers; chances aren't money."""
    _bitcoin(server)
    crypto = {**TYPED_RET, "taxable": 123456.78, "allocation": {"usStocks": 80, "crypto": 20}}
    res = made(_retire(jane, crypto, bitcoinModel="ark"))["result"]
    paths = [*res["percentiles"].values(), *res["real"].values(), res["expected"],
             *res["scenarios"].values()]  # fmt: skip
    assert len(res["scenarios"]) == 3 and all(_in_cents(p) for p in paths)
    assert _in_cents([res["answer"]["atRetirement"]])
    assert res["percentiles"]["50"][0] == Decimal("123456.78")
    saving = make(jane, "Prjct", name="Car", goal="savings", builtOn=TYPED,
                  inputs={"target": 600000.5, "date": "2029-06-30", "monthly": 333.33,
                          "fees": 0.1})  # fmt: skip
    a = made(saving)["result"]["answer"]
    assert _in_cents([a["target"], a["monthly"], a["neededMonthly"]])
    assert 0 <= a["chance"] <= 1  # a share of the runs, as it is


def test_an_education_answer_goes_out_in_cents(jane):
    who = {"kind": "person", "id": jane.get("/ui/api/profile").json()["personId"]}
    r = make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
             inputs={"beneficiary": who, **SCHOOLING, "firstYear": 2031, "costBasis": "typed",
                     "cost": 23456.789, "monthly": 100.5, "fees": 0.1})  # fmt: skip
    a = made(r)["result"]["answer"]
    money = [a["costToday"], *a["costs"], a["atStart"], a["needed"], a["monthly"]]
    assert _in_cents(money) and a["costs"][0] != a["costToday"]
    assert a["neededMonthly"] is None or _in_cents([a["neededMonthly"]])


def test_a_baseline_is_kept_in_cents(server, jane):
    import json

    from moolakata.store.entities.projections import Projection

    p = made(_retire(jane))
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    with server.db.read(unscoped="test") as s:
        base = json.loads(s.get(Projection, p["id"]).baseline)
    assert all(_in_cents(base[k]) for k in ("p10", "p50", "p90"))


def test_a_baseline_is_its_fans_years_median_and_band_as_made_active(server, jane):
    """S6.7.2: making a projection active keeps its median path and its 10th-90th band, year
    by year, as its fan stood that day; tracking sends it out whole, with that day, untracked
    (a typed amount) as tracked."""
    p = made(_retire(jane))
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    t = jane.get(f"/ui/api/projections/{p['id']}").json()["tracking"]
    fan = p["result"]["percentiles"]
    base = {"years": p["result"]["years"], "p10": fan["10"], "p50": fan["50"], "p90": fan["90"]}
    assert t == {"status": "untracked", "points": [], "baseline": base, "since": "2026-10-13"}


def test_the_bitcoin_grows_as_the_model_does_in_the_same_year(server, jane, closes):
    """S6.3.1, S6.4.2.3: a bitcoin model sets the bitcoin's growth each year; the projection's
    year grows by the model's growth into that year, its first year's included, so the
    stock-to-flow step at the 2028 halving lands in 2028."""
    from moolakata.projections import bitcoin, modelfigures

    _bitcoin(server)
    btc = {"kind": "typed", "amount": 100000, "allocation": {"crypto": 100}}
    r = make(jane, "Prjct", name="Stack", goal="savings", builtOn=btc,
             inputs={"target": 1, "date": "2033-12-31", "fees": 0, "monthly": 0,
                     "bitcoinModel": "stockToFlow"})  # fmt: skip
    res = made(r)["result"]
    years, path = res["years"], [float(v) for v in res["expected"]]
    with server.db.read(unscoped="test") as s:
        f = modelfigures.figures(s)
    model = [bitcoin.stock_to_flow(y, f) for y in years]
    # Every whole year: the last counts only the part up to the target date.
    for t in range(1, len(years) - 1):
        assert path[t] / path[t - 1] == pytest.approx(model[t] / model[t - 1], rel=1e-6)
    jump = max(range(1, len(years) - 1), key=lambda t: path[t] / path[t - 1])
    assert years[jump] == 2028


CRYPTO = {"kind": "typed", "amount": 100000, "allocation": {"crypto": 100}}


def _stack(c, model):
    goal = {"target": 1, "date": "2033-12-31", "monthly": 0, "fees": 0.1, "bitcoinModel": model}
    return made(make(c, "Prjct", name="Stack", goal="savings", builtOn=CRYPTO, inputs=goal))


def test_with_no_bitcoin_price_no_model_starts_from_a_made_up_one(server, jane, closes):
    """S6.3.1: a model's path starts from today's price; with none on the server, Compare
    models has nothing to show, and a projection's bitcoin grows by the crypto assumption,
    saying the model isn't used, its bear, base and bull cases too."""
    _bitcoin(server, closes=())
    v = jane.get("/ui/api/bitcoin-models").json()
    assert (v["price"], v["rows"], v["history"]) == (None, [], [])
    plain = _stack(jane, "assumption")["result"]
    assert not plain["noBitcoinPrice"]
    for model in ("powerLaw", "ark"):
        res = _stack(jane, model)["result"]
        assert res["noBitcoinPrice"] and res["scenarios"] == {}
        assert res["expected"] == plain["expected"], "the crypto assumption's growth"


def test_compare_models_draws_the_price_history_behind_the_paths(server, jane, closes):
    """S6.3.1.1: the stored daily closes go out with the paths, oldest first, exact; the
    paths start from the latest."""
    days = (("2024-01-02", "45000.5"), ("2025-06-30", "107000"), ("2026-10-12", "98000.25"))
    _bitcoin(server, closes=days)
    v = jane.get("/ui/api/bitcoin-models").json()
    assert v["price"] == Decimal("98000.25")
    assert v["history"] == [[d, Decimal(c)] for d, c in days]
    assert {r["model"] for r in v["rows"]} == {"powerLaw", "logRegression", "stockToFlow",
                                                "saylor", "ark"}  # fmt: skip
    ark = next(r for r in v["rows"] if r["model"] == "ark")
    assert ark["path"][0] == [2026, 98000]
    assert not _stack(jane, "ark")["result"]["noBitcoinPrice"]


def test_bitcoin_is_kept_as_btc_or_btc_usd(server, jane, closes):
    """S6.3.1.1: bitcoin's closes are its own under either symbol a price source keeps it
    by."""
    _bitcoin(server, closes=(("2026-10-12", "98000.25"),), symbol="BTC-USD")
    v = jane.get("/ui/api/bitcoin-models").json()
    close = Decimal("98000.25")
    assert (v["price"], v["history"]) == (close, [["2026-10-12", close]])


@pytest.mark.parametrize(
    ("method", "second"),
    [("fourPercent", 96000 - 4400), ("percent", 96000 - 3840)],
)
def test_the_4_percent_rule_is_4_percent_at_retirement_then_rising_with_inflation(method, second):
    """S6.2.1: the 4% rule takes 4% of the balance at retirement, then that amount rising with
    inflation (10% here), never 4% of each year's balance, which is the percentage method."""
    from moolakata.projections import engine

    plan = engine.Plan(start=100000.0, weights={"cash": 1.0}, returns={"cash": 0.0},
                       vols={"cash": 0.0}, inflation=0.1, fees=0.0, first_year=2026, years=3,
                       withdraw_from=1, withdrawal={"method": method, "percent": 4})  # fmt: skip
    path = engine.run(plan).percentiles[50]
    assert path[1] == pytest.approx(96000) and path[2] == pytest.approx(second)


def test_a_targets_path_stops_at_its_year(server, jane, closes):
    """S6.3.1.6: a target says nothing of the years after it: Compare models draws ARK's path
    to 2030 and Saylor's to 2045, and their figures after them are none."""
    _bitcoin(server)
    rows = {r["model"]: r for r in jane.get("/ui/api/bitcoin-models").json()["rows"]}
    for model, last in (("ark", 2030), ("saylor", 2045), ("powerLaw", 2045)):
        years = [y for y, _ in rows[model]["path"]]
        assert years == list(range(2026, last + 1)), model
    assert rows["ark"]["at"]["2030"] == rows["ark"]["path"][-1][1]
    assert (rows["ark"]["at"]["2035"], rows["ark"]["at"]["2045"]) == (None, None)
    assert None not in rows["saylor"]["at"].values()


def test_after_a_targets_year_the_bitcoin_grows_by_the_crypto_assumption(server, jane, closes):
    """S6.3.1.6: a projection following ARK grows its bitcoin toward the 2030 target, then by
    the crypto assumption's return (8%), its bear, base and bull paths alike."""
    _bitcoin(server)
    r = make(jane, "Prjct", name="Stack", goal="savings", builtOn=CRYPTO,
             inputs={"target": 1, "date": "2033-12-31", "fees": 0, "monthly": 0,
                     "bitcoinModel": "ark"})  # fmt: skip
    res = made(r)["result"]
    years = res["years"]
    for path in (res["expected"], *res["scenarios"].values()):
        growth = {y: float(path[t]) / float(path[t - 1]) for t, y in enumerate(years) if t}
        assert growth[2030] > 1.4, "toward the target, the bear case's too"
        assert growth[2031] == pytest.approx(1.08, rel=1e-6)
        assert growth[2032] == pytest.approx(1.08, rel=1e-6)


@pytest.mark.parametrize("share", [1.0, 0.5])
def test_the_fan_follows_the_model_then_the_assumption(share):
    """S6.3.1.6: each run grows the bitcoin by the model while it has a price, and by the
    crypto assumption after; other coins by the assumption throughout."""
    from moolakata.projections import engine

    plan = engine.Plan(start=100.0, weights={"crypto": 1.0}, returns={"crypto": 0.1},
                       vols={"crypto": 0.0}, inflation=0.0, fees=0.0, first_year=2026,
                       years=3, crypto_path=[1.0, 2.0, None], bitcoin_share=share)  # fmt: skip
    path = engine.run(plan).percentiles[50]
    first = 100.0 * (share * 2.0 + (1 - share) * 1.1)
    assert path == pytest.approx([100.0, first, first * 1.1])


def test_a_cases_path_grows_from_its_first_year():
    """The bear, base and bull paths take the same year's growth as the fan: the first year's
    growth brings today's balance to next year's."""
    from moolakata.projections import engine

    plan = engine.Plan(start=100.0, weights={"crypto": 1.0}, returns={"crypto": 0.0},
                       vols={"crypto": 0.0}, inflation=0.0, fees=0.0, first_year=2026,
                       years=4)  # fmt: skip
    f = {"arkBear": 200_000.0, "arkBase": 400_000.0, "arkBull": 800_000.0}
    paths = engine.scenario_paths(plan, "ark", f, 100_000.0)
    assert paths["base"] == pytest.approx([100.0, 100.0 * 4**0.25, 200.0, 100.0 * 4**0.75])


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("federalDueMonth", 0, "due-month-invalid"),
        ("federalDueMonth", 13, "due-month-invalid"),
        ("federalDueMonth", 4.5, "due-month-invalid"),
        ("federalDueDay", 0, "due-day-invalid"),
        ("federalDueDay", 32, "due-day-invalid"),
        ("federalDueDay", 15.5, "due-day-invalid"),
        ("federalDueDay", True, "due-day-invalid"),
        ("federalDueDay", float("nan"), "due-day-invalid"),
        ("federalDueDay", [4, 15], "due-day-invalid"),
        ("rothPhaseOutSingleStart", -1, "figure-number-invalid"),
        ("rothPhaseOutJointEnd", float("inf"), "figure-number-invalid"),
    ],
)
def test_a_due_dates_month_and_day_and_a_phase_outs_ends_are_each_one_value(key, value, code):
    """S16.11, S8.15.3, R3.11: each field holds one value: the due date's month is one of
    twelve and its day 1 to 31, each whole; a phase-out's start and end are each an amount of
    zero or more; never a yes or no, a list, NaN or an infinity."""
    from moolakata.projections import taxtables

    with pytest.raises(taxtables.Invalid) as e:
        taxtables.check(key, value)
    assert e.value.code == code
    assert taxtables.check("federalDueMonth", 12.0) == 12
    assert taxtables.check("federalDueDay", 31) == 31
    assert taxtables.check("rothPhaseOutSeparateStart", 0) == 0


@pytest.mark.parametrize(
    ("changed", "refused"),
    [
        ({"federalDueMonth": 2, "federalDueDay": 30}, {"federalDueDay"}),
        ({"federalDueMonth": 4, "federalDueDay": 31}, {"federalDueDay"}),
        # Only a leap year has it: the books would find no date in the others.
        ({"federalDueMonth": 2, "federalDueDay": 29}, {"federalDueDay"}),
        ({"federalDueMonth": 2, "federalDueDay": 28}, set()),
        ({"rothPhaseOutSingleEnd": 153000}, {"rothPhaseOutSingleEnd"}),
        ({"rothPhaseOutJointStart": 260000}, {"rothPhaseOutJointEnd"}),
        ({"rothPhaseOutSeparateStart": 10001, "rothPhaseOutSingleEnd": 1}, {
            "rothPhaseOutSeparateEnd", "rothPhaseOutSingleEnd"}),
        ({}, set()),
    ],
)  # fmt: skip
def test_figures_that_go_together_are_checked_together(changed, refused):
    """S16.11: a phase-out's end is above its start, and the due date's day is one its month
    has, read together, so either half may change first."""
    from moolakata.projections import taxtables

    assert set(taxtables.clashes({**taxtables.SHIPPED[2026], **changed})) == refused


@pytest.mark.parametrize(
    "year, single, joint",
    [
        (2016, [117000, 132000], [184000, 194000]),
        (2024, [146000, 161000], [230000, 240000]),
        (2025, [150000, 165000], [236000, 246000]),
        (2026, [153000, 168000], [242000, 252000]),
        (2030, [153000, 168000], [242000, 252000]),  # after the latest: the latest's
    ],
)
def test_every_year_ships_its_roth_phase_outs(year, single, joint):
    """S16.11, S8.6: the IRS's Roth IRA phase-outs by filing status, every year a book may
    cover, each a start and an end; married filing separately's is $0 to $10,000 each year."""
    from moolakata.projections import taxtables

    f = {**taxtables.SHIPPED[taxtables._year(year)]}
    pairs = {
        status: [f[f"rothPhaseOut{status}Start"], f[f"rothPhaseOut{status}End"]]
        for status in ("Single", "Joint", "Separate")
    }
    assert pairs == {"Single": single, "Joint": joint, "Separate": [0, 10000]}
    assert taxtables.clashes(f) == {}
    assert {f"rothPhaseOut{x}{e}" for x in ("Single", "Joint", "Separate")
            for e in ("Start", "End")} <= {x.key for x in taxtables.of_year(year)}  # fmt: skip


def test_a_year_outside_the_tables_takes_the_nearest_shipped():
    """S16.11: a year the tables don't reach yet takes the latest shipped; one before them
    the earliest; a shipped year its own."""
    from moolakata.projections import taxtables

    first, last = taxtables.years()[0], taxtables.years()[-1]
    assert (first, last) == (2016, 2026)
    assert [taxtables._year(y) for y in (1990, 2015, 2016, 2020, 2026, 2027)] == [
        2016, 2016, 2016, 2020, 2026, 2026,
    ]  # fmt: skip


def test_a_figure_a_past_year_doesnt_ship_is_the_earliest_years_that_has_it(server):
    """S16.11: a past year has its own tax figures; one only later years ship (the college
    costs, the metal per share) is the earliest shipped, not the latest."""
    from moolakata.projections import taxtables

    with server.db.read(unscoped="test: a past year's figures") as s:
        f, now = taxtables.figures(s, 2020), taxtables.figures(s, 2026)
    assert f["iraLimit"] == taxtables.SHIPPED[2020]["iraLimit"] == 6000
    assert (f["collegePublic"], f["slvOzPerShare"]) == (26000, 0.8634)  # 2025's, not 2026's
    # Never an RMD figure: each year's are its own rules, its own table's rows alone (S6.5.3).
    rmd = [k for k in taxtables.BY_KEY if k.startswith(("rmdAge", "rmdPeriod"))]
    assert {k: f[k] for k in rmd if k in f} == {k: taxtables.SHIPPED[2020][k] for k in rmd
                                                  if k in taxtables.SHIPPED[2020]}  # fmt: skip
    assert "rmdPeriod116" not in f and "rmdPeriod71" not in now


@pytest.mark.parametrize(
    "key",
    [
        "iraLimit",
        "collectiblesRate",
        "rmdAge1951To1959",
        "rmdPeriod80",
        "federalDueMonth",
        "rmdWaived",
    ],
)
def test_no_figure_is_nan_or_infinite(key):
    """R3.11: a correction is a number, never NaN or an infinity, whatever its kind."""
    from moolakata.projections import modelfigures, taxtables

    for bad in (float("nan"), float("inf")):
        with pytest.raises(taxtables.Invalid):
            taxtables.check(key, bad)
        with pytest.raises(modelfigures.Invalid):
            modelfigures.check("arkBase", bad)


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("collectiblesRate", 101, "figure-percent-invalid"),
        ("collectiblesRate", -1, "figure-percent-invalid"),
        ("iraLimit", -1, "figure-number-invalid"),
        ("iraLimit", True, "figure-number-invalid"),
        ("noSuchFigure", 1, "figure-unknown"),
        ("rmdAge", 73, "figure-unknown"),  # the age is by birth date (S6.5.3)
        ("rmdAgeFrom1960", 74.25, "rmd-age-invalid"),  # whole or half years (S16.11)
        ("rmdAgeBeforeJuly1949", 0.5, "rmd-age-invalid"),
        ("rmdAgeBeforeJuly1949", 0, "rmd-age-invalid"),
        ("rmdAgeBeforeJuly1949", 120.5, "rmd-age-invalid"),
        ("rmdAgeJuly1949To1950", True, "rmd-age-invalid"),
        ("rmdPeriod90", 0, "rmd-divisor-invalid"),
        ("rmdPeriod90", True, "rmd-divisor-invalid"),
        ("rmdAgeBeforeJuly1949", -1, "rmd-age-invalid"),
        # A yes or no, never a number or words read as one (R3.11).
        ("rmdWaived", 1, "figure-yesno-invalid"),
        ("rmdWaived", 0, "figure-yesno-invalid"),
        ("rmdWaived", "yes", "figure-yesno-invalid"),
        ("rmdWaived", None, "figure-yesno-invalid"),
    ],
)
def test_a_correction_is_of_its_figures_kind(key, value, code):
    """S16.11, R3.11: a correction is a figure's kind: a percentage up to 100, an amount of
    zero or more; and only of a figure MoolaKata ships."""
    from moolakata.projections import taxtables

    with pytest.raises(taxtables.Invalid) as e:
        taxtables.check(key, value)
    assert e.value.code == code
    assert taxtables.check("iraLimit", 0) == 0  # zero, on the bound, is an amount
    assert taxtables.check("collectiblesRate", 100) == 100
    assert taxtables.check("rmdAgeFrom1960", 76.0) == 76
    assert type(taxtables.check("rmdAgeFrom1960", 76.0)) is int
    assert taxtables.check("rmdAgeBeforeJuly1949", 120) == 120
    assert taxtables.check("rmdAgeBeforeJuly1949", 1) == 1
    assert taxtables.check("rmdAgeBeforeJuly1949", 70.5) == 70.5
    assert taxtables.check("rmdPeriod120", 0.1) == 0.1
    assert taxtables.check("rmdWaived", True) is True
    assert taxtables.check("rmdWaived", False) is False


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("powerLawA", "1e-17", "figure-not-number"),
        ("powerLawN", True, "figure-not-number"),
        ("saylorBear", 0, "target-invalid"),
        ("arkBull", -5, "target-invalid"),
        ("btcArk2030", 1, "figure-unknown"),
    ],
)
def test_a_models_figure_is_a_number_and_a_target_above_zero(key, value, code):
    """S16.19, R3.11: a model's coefficient is any number, negative too; a target an amount
    above zero; and only a figure MoolaKata ships."""
    from moolakata.projections import modelfigures

    with pytest.raises(modelfigures.Invalid) as e:
        modelfigures.check(key, value)
    assert e.value.code == code
    assert modelfigures.check("logRegressionB", -17.9) == -17.9
    assert modelfigures.check("arkBear", 0.01) == 0.01


@pytest.mark.parametrize(
    ("changed", "named"),
    [
        ({}, []),
        ({"saylorBear": 13_000_000}, ["Saylor, 2045"]),
        ({"arkBull": 1_200_000}, ["ARK, 2030"]),
        ({"arkBase": 100, "saylorBull": 1}, ["Saylor, 2045", "ARK, 2030"]),
        ({"powerLawA": -1}, []),
    ],
)
def test_a_models_targets_run_bear_base_bull(changed, named):
    """S16.19: a model's bear is below its base and its base below its bull, read together so
    any of them may change first; the curves' coefficients have no order."""
    from moolakata.projections import modelfigures

    got = modelfigures.out_of_order({**modelfigures.SHIPPED, **changed})
    assert [n for n, _ in got] == named
    # Each names its base, the figure its refusal is at (S12.15.4).
    assert all(k.endswith("Base") for _, k in got)


def test_a_correction_of_a_figure_no_longer_shipped_is_passed_over(server):
    """A year's figures read only the corrections of figures this release ships: one kept of
    a figure since dropped is left out, never sent on as a figure."""
    from moolakata import ids
    from moolakata.projections import taxtables
    from moolakata.store.entities.projections import TaxFigure

    with server.db.tx(unscoped="test: a correction of a dropped figure") as s:
        s.add(
            TaxFigure(
                changedById=SYSTEM, id=ids.new_id("TaxFg"), year=2026, key="oldFigure", value="5"
            )
        )
        s.add(
            TaxFigure(
                changedById=SYSTEM, id=ids.new_id("TaxFg"), year=2026, key="iraLimit", value="7600"
            )
        )
        s.flush()
        got = taxtables.figures(s, 2026)
    assert "oldFigure" not in got and got["iraLimit"] == 7600


def test_a_models_correction_of_a_figure_no_longer_shipped_is_passed_over(server):
    """S16.19: the models' figures read only the corrections of figures this release ships:
    one kept of a figure since dropped is left out, never sent on as a figure."""
    from moolakata import ids
    from moolakata.projections import modelfigures
    from moolakata.store.entities.projections import ModelFigure

    with server.db.tx(unscoped="test: a correction of a dropped model figure") as s:
        for key, value in (("oldFigure", "5"), ("powerLawN", "5.9")):
            s.add(ModelFigure(changedById=SYSTEM, id=ids.new_id("MdlFg"), key=key, value=value))
        s.flush()
        got = modelfigures.figures(s)
        s.rollback()
    assert "oldFigure" not in got and got["powerLawN"] == 5.9


def test_a_years_figures_are_asked_for_by_their_year(server):
    """A year's figures are read for the year their caller names: none named is refused,
    never taken for this year."""
    from moolakata.projections import taxtables

    with server.db.read(unscoped="test") as s:
        with pytest.raises(TypeError):
            taxtables.figures(s)
        with pytest.raises(TypeError):
            taxtables.figures(s, None)


def test_a_bad_due_date_is_refused_and_the_books_still_open(server, admin_client):
    """A due date no calendar has is refused at its field, so the year's books still find
    their due date."""
    from moolakata.taxes import books

    fig = {"year": 2026, "key": "federalDueDay", "value": 31}
    op = {"op": "create", "entity": "TaxFg", "id": new_id("TaxFg"), "fields": fig}
    r = admin_client.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 422, r.text
    e = r.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (
        "federalDueDay",
        "due-day-not-in-month",
        msg.text("due-day-not-in-month", {"label": "Federal return due, day"}),
    )
    # Its month changed in the same save, the pair fits.
    month = {"year": 2026, "key": "federalDueMonth", "value": 5}
    ops = [op, {"op": "create", "entity": "TaxFg", "id": new_id("TaxFg"), "fields": month}]
    r = admin_client.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        assert books.federal_due(s, 2026) == dt.date(2027, 6, 1)  # May 31 2027 is Memorial Day
    for x in ops:
        got = admin_client.get("/ui/api/settings/tax-tables", params={"year": 2026}).json()
        row = next(r for r in got["rows"] if r["key"] == x["fields"]["key"])
        rm = {"op": "delete", "entity": "TaxFg", "id": row["figureId"], "version": row["version"]}
        assert admin_client.post("/ui/api/save", json={"ops": [rm]}).status_code == 200
    with server.db.read(unscoped="test") as s:
        assert books.federal_due(s, 2026).month == 4


@pytest.mark.parametrize(
    ("cls", "symbol", "name", "grows"),
    [
        ("cash", "SWVXX", "Schwab Value Advantage", "cash"),
        ("money-market", "VMFXX", "Federal Money Market", "cash"),
        ("bond", "T 4 30", "Treasury note", "bonds"),
        ("crypto", "ETH", "Ether", "crypto"),
        ("metal", "GLD", "Gold", "metals"),
        ("option", "AAPL 261218C200", "AAPL call", None),
        ("etf", "VNQ", "Vanguard Real Estate", "realEstate"),
        ("etf", "BND", "Total Bond Market", "bonds"),
        ("etf", "VXUS", "Total International", "intlStocks"),
        ("stock", "AAPL", "Apple", "usStocks"),
        # A bond is a bond by its class, though its name is its issuer's.
        ("bond", "037833DX5", "Apple Inc 3.85% 05/04/2043", "bonds"),
        # A fund's name alone says what it holds, its symbol on no list ...
        ("etf", "XLRE", "Real Estate Select Sector SPDR", "realEstate"),
        ("etf", "IUSB", "iShares Core Total USD Bond Market", "bonds"),
        ("etf", "SCHF", "Schwab International Equity", "intlStocks"),
        # ... and a symbol on a list alone, its name saying nothing.
        ("etf", "VNQ", "Vanguard Index Funds", "realEstate"),
        ("etf", "BND", "Vanguard Index Funds", "bonds"),
        ("etf", "VXUS", "Vanguard Index Funds", "intlStocks"),
        # A phrase split between the symbol and the name says nothing: each is read alone.
        ("etf", "REAL", "Estate Partners", "usStocks"),
        ("etf", "GLOBAL", "Ex-Tech Leaders", "usStocks"),
        ("etf", "WORLD", "Ex Growth", "usStocks"),
    ],
)
def test_a_holding_grows_by_its_class(cls, symbol, name, grows):
    """S6.4.2.2: cash and money-market funds are cash, bonds and bond funds bonds, crypto
    crypto, metals metals; an option isn't grown; other funds and shares are US stocks unless
    their name, or the symbol of a fund known by it, says international, bonds or real estate,
    each read on its own."""
    from moolakata.projections import asset_class
    from moolakata.store.entities.accounts import Instrument

    inst = Instrument(id="Instr_test", symbol=symbol, name=name, instrumentClass=cls)
    assert asset_class(inst) == grows


def test_a_typed_amount_grows_by_its_own_mix_60_40_unless_set():
    """S6.4.2.2: a typed amount gives its own mix, 60/40 US stocks and bonds unless set, its
    shares taken of their sum; it names no coins, so its crypto is taken as bitcoin (S6.3.1)."""
    from moolakata.projections import built_on

    unset = built_on(None, "Users_x", {"kind": "typed", "amount": "1000"})
    assert (unset.value, unset.weights, unset.accounts, unset.label, unset.bitcoin) == (
        Decimal("1000"),
        {"usStocks": 0.6, "bonds": 0.4},
        [],
        "an amount typed",
        Decimal("0.00"),
    )
    mix = {"usStocks": 3, "crypto": 1}
    own = built_on(None, "Users_x", {"kind": "typed", "amount": "1000", "allocation": mix})
    assert (own.weights, own.bitcoin) == ({"usStocks": 0.75, "crypto": 0.25}, Decimal("250.00"))


def _built_on_held(monkeypatch, held: dict, instruments: list):
    """What a projection is built on over accounts holding `held` (account id: its parts, in
    the order valuation gives them), its securities' instruments looked up from
    `instruments`."""
    from types import SimpleNamespace

    from moolakata import projections

    accounts = [SimpleNamespace(id=aid, type="brokerage", ownerId="Users_x") for aid in held]
    found = {i.id: i for i in instruments}
    monkeypatch.setattr(projections, "_accounts", lambda s, u, spec: (accounts, "Mine"))
    monkeypatch.setattr(projections, "repo", SimpleNamespace(load=lambda s, a: a))
    parts = SimpleNamespace(parts=lambda s, ledger, investing: held[ledger.id])
    monkeypatch.setattr(projections, "valuation", parts)
    s = SimpleNamespace(get=lambda entity, ident: found.get(ident))
    return projections.built_on(s, "Users_x", {"kind": "accounts", "ids": list(held)})


def test_accounts_grow_by_what_they_hold_and_name_what_they_leave_out(monkeypatch):
    """S6.4.2.2: the start is what is grown, the mix each class's share of the classes worth
    more than nothing (a class worth a few cents counts); a loan and options are left out,
    the loan named, each account's options counted as one line, its values summed; a holding
    with no price counts nothing and the rest of its account still counts. S6.3.1: the
    bitcoin is the coins held as crypto, in every account, never another coin or a fund
    listed as BTC."""
    from moolakata.store.entities.accounts import Instrument
    from moolakata.valuation import Part, Position

    def inst(ident, cls, symbol):
        return Instrument(id=ident, symbol=symbol, name=symbol, instrumentClass=cls)

    instruments = [
        inst("Instr_btc", "crypto", "BTC"),
        inst("Instr_eth", "crypto", "ETH"),
        inst("Instr_fund", "etf", "BTC"),  # a bitcoin fund: grown as a fund, not as coins
        inst("Instr_bond", "bond", "037833DX5"),
        inst("Instr_aapl", "stock", "AAPL"),
    ]

    def held(name, value, ident=None):
        pos = Position(ident, Decimal(1), None, None) if ident else None
        return Part("security", name, None if value is None else Decimal(value), pos)

    on = _built_on_held(
        monkeypatch,
        {
            "Acct_a": [
                Part("option", "AAPL call", Decimal("300")),
                Part("cash", "Cash", Decimal("0.50")),
                Part("option", "MSFT put", Decimal("200")),
                held("Apple", None, "Instr_aapl"),  # no price
                held("Bitcoin", "1000", "Instr_btc"),
                held("Ether", "900", "Instr_eth"),
                held("Bitcoin Mini Trust", "99.50", "Instr_fund"),
                held("Defaulted bond", "0", "Instr_bond"),  # bonds worth nothing
                Part("loan", "Margin loan", Decimal("-50")),
            ],
            "Acct_b": [
                Part("option", "SPY call", Decimal("40")),
                held("Bitcoin", "2000", "Instr_btc"),
            ],
        },
        instruments,
    )
    assert (on.value, on.weights, on.bitcoin) == (
        Decimal("4000.00"),
        {"cash": 0.000125, "crypto": 0.975, "usStocks": 0.024875},
        Decimal("3000"),
    )
    assert on.leftOut == [
        ("Acct_a", "2 option positions", Decimal("500")),
        ("Acct_a", "Margin loan", Decimal("-50")),
        ("Acct_b", "1 option position", Decimal("40")),
    ]


def test_accounts_with_nothing_grown_start_from_nothing_held_as_cash(monkeypatch):
    """S6.4.2.2: accounts holding only what a projection leaves out start from nothing, their
    mix all cash, never no mix at all."""
    from moolakata.valuation import Part

    on = _built_on_held(monkeypatch, {"Acct_a": [Part("loan", "Mortgage", Decimal("-9000"))]}, [])
    assert (on.value, on.weights, on.bitcoin) == (Decimal(0), {"cash": 1.0}, Decimal(0))


def _closed(server, account_id: str, closes: dict[str, str]) -> None:
    """Closes on Oct 12 for the instruments an account trades, by their symbols."""
    import datetime as dt

    from moolakata.store.entities.accounts import Instrument, Transaction
    from moolakata.store.entities.prices import Price

    with server.db.tx(unscoped="test: closes for an account's instruments") as s:
        rows = s.query(Instrument).join(Transaction, Transaction.instrumentId == Instrument.id)
        by_symbol = {i.symbol: i for i in rows.filter(Transaction.accountId == account_id)}
        for symbol, close in closes.items():
            s.add(Price(id=new_id("Price"), instrumentId=by_symbol[symbol].id,
                        date=dt.date(2026, 10, 12), close=Decimal(close), source="test",
                        fetchedAt=clock.now()))  # fmt: skip


def test_tracking_follows_only_what_a_projection_grows(server, jane, closes):
    """S6.4.2.2, S6.7.3: tracking counts what the start counted: cash, a security at its
    close, and a metal item at its value; an option, a home and a loan aren't drawn on, so
    they are left out of both, though each has a value."""
    from edits import option_trade, terms
    from test_accounts import add, new_account
    from test_assets import item

    cash = new_account(jane, name="Savings", type="savings")
    add(jane, cash["id"], "1000.00", "2026-10-01")
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2026-10-01")
    add(jane, brk["id"], "-1000.00", "2026-10-01", kind="buy", symbol="VTI", quantity="10",
        price="100")  # fmt: skip
    saved(option_trade(jane, brk["id"], "2026-10-01", "buy-to-open", "msft", "call", "480",
                       "2026-11-20", "1", "5.00"))  # fmt: skip
    _closed(server, brk["id"], {"VTI": "110", "MSFT 20NOV26 480 C": "7.00"})
    metals = new_account(jane, name="Metals", type="precious-metals")
    item(jane, metals["id"], name="Silver bar", valuation="spot", metal="silver",
         unitWeight="100", weightUnit="ozt", purity=".999", costBasis="2800")  # fmt: skip
    home = new_account(jane, name="Home", type="real-estate")
    item(jane, home["id"], name="House", costBasis="300000")
    loan = new_account(jane, name="Car loan", type="auto-loan")
    saved(terms(jane, loan["id"], principal="20000", startDate="2026-01-01", termMonths=60,
                rate="6"))  # fmt: skip
    ids_ = [cash["id"], brk["id"], metals["id"], home["id"], loan["id"]]
    p = made(make(jane, "Prjct", name="House", goal="savings",
                  builtOn={"kind": "accounts", "ids": ids_},
                  inputs={"target": 50000, "date": "2030-01-01", **SPENT}))  # fmt: skip
    # Cash 1000 and 8500, the shares 1100 at their close, the silver 2800.
    assert p["result"]["start"] == Decimal("13400.00")
    assert {x["name"] for x in p["result"]["leftOut"]} >= {"House", "Car loan"}
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    t = jane.get(f"/ui/api/projections/{p['id']}").json()["tracking"]
    assert t["points"] == [["2026-10-13", Decimal("13400.00")]] and t["status"] == "on track"


@pytest.mark.parametrize(("span", "step"), [(3, 1), (120, 2), (151, 2)])
def test_tracking_draws_a_point_every_step_of_its_span_and_its_last_day(server, jane, span, step):
    """S6.7.3: tracking draws about 60 points however long it has run: one every step of days
    from the day it was made active, a whole number of days a sixtieth of its span and a day at
    least, of every account alike, and always its last day."""
    from test_accounts import add, new_account
    from test_assets import item

    cash = new_account(jane, name="Savings", type="savings")
    add(jane, cash["id"], "1000.00", "2026-10-01")
    metals = new_account(jane, name="Metals", type="precious-metals")
    item(jane, metals["id"], name="Silver bar", valuation="spot", metal="silver",
         unitWeight="100", weightUnit="ozt", purity=".999", costBasis="2800")  # fmt: skip
    p = made(make(jane, "Prjct", name="House", goal="savings",
                  builtOn={"kind": "accounts", "ids": [cash["id"], metals["id"]]},
                  inputs={"target": 50000, "date": "2030-01-01", **SPENT}))  # fmt: skip
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    # 3 days on, every day; 120 days on, every second, as 151 days on (151 // 60 = 2); then
    # the last.
    clock.fix(T0 + dt.timedelta(days=span))
    t = sign_in(server, "jane").get(f"/ui/api/projections/{p['id']}").json()["tracking"]
    first = T0.date()
    want = [first + dt.timedelta(days=k) for k in (*range(0, span, step), span)]
    assert [d for d, _ in t["points"]] == [d.isoformat() for d in want]
    assert {v for _, v in t["points"]} == {Decimal("3800.00")}


def test_tracking_with_the_account_gone_has_nothing_to_draw(server, jane):
    """S6.7.3: the one account it is built on removed, it starts from nothing and tracking has
    no balance to draw: it is untracked, as one built on a typed amount is, never on track with
    nothing to compare, on its screen and the Dashboard's Plans card."""
    from edits import remove
    from test_accounts import add, new_account

    cash = new_account(jane, name="Savings", type="savings")
    add(jane, cash["id"], "1000.00", "2026-10-01")
    p = made(make(jane, "Prjct", name="House", goal="savings",
                  builtOn={"kind": "accounts", "ids": [cash["id"]]},
                  inputs={"target": 50000, "date": "2030-01-01", **SPENT}))  # fmt: skip
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    acct = jane.get(f"/ui/api/accounts/{cash['id']}").json()
    r = remove(jane, "Acct", acct, confirm=True)
    assert r.status_code == 200, r.text
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert (got["builtOnLabel"], got["result"]["start"]) == ("no accounts", 0)
    assert (got["tracking"]["status"], got["tracking"]["points"]) == ("untracked", [])
    assert got["status"] == "untracked"
    (plan,) = jane.get("/ui/api/dashboard/plans").json()["items"]
    assert (plan["status"], plan["actual"], plan["baseline"]) == ("untracked", [], [])


def _held_still(c, ids: list[str]) -> dict:
    """A savings target made active on the accounts, their cash neither growing nor varying,
    at no fees and nothing more saved: its baseline stays at its start, every year."""
    still = {"overrides": {"classes": {"cash": {"return": 0, "volatility": 0}}}}
    p = made(make(c, "Prjct", name="House", goal="savings",
                  builtOn={"kind": "accounts", "ids": ids},
                  inputs={"target": 50000, "date": "2030-01-01", "monthly": 0, "fees": 0,
                          **still}))  # fmt: skip
    assert c.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    return p


def _baseline(p: dict) -> dict:
    """Its baseline as made active: the fan's years, median and band, and a savings target's
    date, where its last point falls."""
    fan = p["result"]["percentiles"]
    base = {"years": p["result"]["years"], "p10": fan["10"], "p50": fan["50"], "p90": fan["90"]}
    answer = p["result"]["answer"]
    return base | ({"lastOn": answer["date"]} if answer["kind"] == "savings" else {})


@pytest.mark.parametrize(
    ("move", "status"),
    [("-20.00", "on track"), ("20.00", "on track"), ("-20.01", "behind"), ("20.01", "ahead")],
    ids=["on-its-10th", "on-its-90th", "below", "above"],
)  # fmt: skip
def test_tracking_is_on_track_inside_its_band_and_on_its_edges(server, jane, move, status):
    """S6.7.3: the balance on its last day is behind below the band, ahead above it, and on
    track inside it, on either edge too. A baseline held at $1,000 has the band's floor, 2% of
    it either way: $980 to $1,020. Tracking sends its points, its band to the cent, its
    baseline and the day it was made active, whole."""
    from test_accounts import add, new_account

    cash = new_account(jane, name="Savings", type="savings")
    add(jane, cash["id"], "1000.00", "2026-10-01")
    p = _held_still(jane, [cash["id"]])
    clock.fix(T0 + dt.timedelta(days=1))
    c = sign_in(server, "jane")
    add(c, cash["id"], move, "2026-10-14")
    band = [Decimal("980.00"), Decimal("1000.00"), Decimal("1020.00")]
    days = ["2026-10-13", "2026-10-14"]
    assert c.get(f"/ui/api/projections/{p['id']}").json()["tracking"] == {
        "status": status,
        "points": [[days[0], Decimal("1000.00")], [days[1], Decimal("1000.00") + Decimal(move)]],
        "band": [[d, *band] for d in days],
        "baseline": _baseline(p),
        "since": "2026-10-13",
    }


@pytest.mark.parametrize(
    ("start", "move", "band", "status"),
    [
        ("1.00", "-0.50", ("0.49", "0.50", "0.51"), "on track"),
        ("1000.00", "-1000.00", ("980.00", "1000.00", "1020.00"), "behind"),
        (None, "100.00", ("0.00", "0.00", "0.00"), "ahead"),
    ],
    ids=["halved", "spent", "from-nothing"],
)
def test_tracking_anchors_its_band_on_its_first_days_balance(jane, start, move, band, status):
    """S6.7.3: money that moves later on the day a projection is made active moves its start,
    so its band is the baseline scaled by that day's balance over the baseline's start: a
    dollar halved that day halves it. With nothing at either end there is nothing to scale
    by, and the band stays as made: all of it spent that day is behind it, and money in on a
    projection made active on nothing is ahead of it."""
    from test_accounts import add, new_account

    cash = new_account(jane, name="Savings", type="savings")
    if start:
        add(jane, cash["id"], start, "2026-10-01")
    p = _held_still(jane, [cash["id"]])
    add(jane, cash["id"], move, "2026-10-13")
    t = jane.get(f"/ui/api/projections/{p['id']}").json()["tracking"]
    balance = Decimal(start or 0) + Decimal(move)
    assert (t["status"], t["points"]) == (status, [["2026-10-13", balance]])
    assert t["band"] == [["2026-10-13", *(Decimal(x) for x in band)]]


def test_a_viewer_sees_the_sum_of_the_accounts_shared_with_them_and_shared_all_the_whole(
    server, jane
):
    """S6.1: one shared an active projection and two of its three accounts sees its status
    and the balance of those two together, with no band; shared the third too, its tracking
    as its owner sees it."""
    from edits import share
    from test_accounts import add, new_account

    accts = []
    for name, amount in (("A", "1000.00"), ("B", "2000.00"), ("C", "4000.00")):
        accts.append(new_account(jane, name=name, type="savings"))
        add(jane, accts[-1]["id"], amount, "2026-10-01")
    p = made(make(jane, "Prjct", name="House", goal="savings",
                  builtOn={"kind": "accounts", "ids": [a["id"] for a in accts]},
                  inputs={"target": 50000, "date": "2030-01-01", **SPENT}))  # fmt: skip
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    john = make_user(server, "john")
    for kind, item in (("projection", p["id"]), ("account", accts[0]["id"]),
                       ("account", accts[1]["id"])):  # fmt: skip
        assert share(jane, kind, item, users={john.id: "read"}).status_code == 200
    mine = jane.get(f"/ui/api/projections/{p['id']}").json()["tracking"]
    assert mine["points"] == [["2026-10-13", Decimal("7000.00")]] and mine["band"]
    theirs = sign_in(server, "john").get(f"/ui/api/projections/{p['id']}").json()["tracking"]
    assert theirs == {
        "status": mine["status"],
        "points": [["2026-10-13", Decimal("3000.00")]],
        "band": [],
        "baseline": _baseline(p),
        "since": "2026-10-13",
        "partial": True,
    }
    assert share(jane, "account", accts[2]["id"], users={john.id: "read"}).status_code == 200
    assert sign_in(server, "john").get(f"/ui/api/projections/{p['id']}").json()["tracking"] == mine


def test_the_baselines_band_on_a_day_is_a_straight_line_between_its_yearly_points():
    """S6.7.3: the baseline keeps a point a year (365.25 days); on a day between two, its
    10th, median and 90th are each on the straight line between them, and four years on, its
    last point. Points that double each year tell a line between the wrong two apart."""
    from moolakata.projections import _on_baseline

    base = {"p10": [10, 20, 40, 80, 160], "p50": [100, 200, 400, 800, 1600],
            "p90": [1000, 2000, 4000, 8000, 16000]}  # fmt: skip
    start = dt.date(2026, 1, 1)
    assert _on_baseline(base, start, start) == (10, 100, 1000)
    # 548 days: a year and 0.50034 of the second; 1,278 days: three and 0.49897 of the last.
    f = 548 / 365.25 - 1
    want = (20 + 20 * f, 200 + 200 * f, 2000 + 2000 * f)
    assert _on_baseline(base, start, start + dt.timedelta(days=548)) == pytest.approx(want)
    f = 1278 / 365.25 - 3
    want = (80 + 80 * f, 800 + 800 * f, 8000 + 8000 * f)
    assert _on_baseline(base, start, start + dt.timedelta(days=1278)) == pytest.approx(want)
    # 1,461 days, a leap day among them, is four years to the day.
    assert _on_baseline(base, start, dt.date(2030, 1, 1)) == (160, 1600, 16000)
    # A savings target's last point is on its date, 1,278 days on: the line from the point
    # before reaches it there, and runs between them by the days.
    dated = {**base, "lastOn": "2029-07-02"}
    assert _on_baseline(dated, start, dt.date(2029, 7, 2)) == pytest.approx((160, 1600, 16000))
    f = (1187 / 365.25 - 3) / (1278 / 365.25 - 3)
    want = (80 + 80 * f, 800 + 800 * f, 8000 + 8000 * f)
    assert _on_baseline(dated, start, start + dt.timedelta(days=1187)) == pytest.approx(want)
    assert _on_baseline(dated, start, start + dt.timedelta(days=548)) == pytest.approx(
        (
            20 + 20 * (548 / 365.25 - 1),
            200 + 200 * (548 / 365.25 - 1),
            2000 + 2000 * (548 / 365.25 - 1),
        )
    )
    # One made the day before its date has its last point a day on.
    soon = {"p10": [10, 20], "p50": [100, 200], "p90": [1000, 2000], "lastOn": "2026-01-02"}
    assert _on_baseline(soon, start, dt.date(2026, 1, 2)) == pytest.approx((20, 200, 2000))


@pytest.mark.parametrize("day", [dt.date(2027, 6, 30), dt.date(2027, 7, 1)])
def test_a_savings_targets_band_reaches_its_last_point_on_its_date(server, jane, day):
    """S6.7.3, S6.4: a savings target's fan ends on its date, the last year counting only its
    part up to it, so the band runs straight from the point before to that last point,
    reaching it on the date. Made active on Oct 13, 2026 for Jul 1, 2027 (261 days), cash
    growing 10% a year without spread: its median on Jul 1 is the last point, on Jun 30 260/261
    of the way there, the band the 2% floor either side."""
    from test_accounts import add, new_account

    cash = new_account(jane, name="Savings", type="savings")
    add(jane, cash["id"], "1000.00", "2026-10-01")
    steady = {"overrides": {"classes": {"cash": {"return": 10, "volatility": 0}}}}
    p = made(make(jane, "Prjct", name="Car", goal="savings",
                  builtOn={"kind": "accounts", "ids": [cash["id"]]},
                  inputs={"target": 50000, "date": "2027-07-01", "monthly": 0, "fees": 0,
                          **steady}))  # fmt: skip
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    p50 = [Decimal(v) for v in _baseline(p)["p50"]]
    assert len(p50) == 2 and p50[1] > p50[0]
    clock.fix(dt.datetime(day.year, day.month, day.day, 12, tzinfo=dt.UTC))
    t = sign_in(server, "jane").get(f"/ui/api/projections/{p['id']}").json()["tracking"]
    mid = p50[0] + (p50[1] - p50[0]) * (day - T0.date()).days / 261
    want = (mid * Decimal("0.98"), mid, mid * Decimal("1.02"))
    got = t["band"][-1]
    assert got[0] == day.isoformat()
    assert all(abs(g - w) <= Decimal("0.01") for g, w in zip(got[1:], want, strict=True)), got


@pytest.mark.parametrize(
    ("moves", "status", "alerted"),
    [
        ([("-60000.00", "2026-10-20"), ("60000.00", "2026-11-02")], "on track",
         ["projection-behind"]),
        ([("-60000.00", "2026-11-02")], "behind", []),
    ],
    ids=["behind-at-the-months-end", "behind-since"],
)  # fmt: skip
def test_falling_behind_is_checked_as_of_the_last_months_end(server, jane, moves, status, alerted):
    """S6.7.5: the alert is checked monthly, as of the end of the last month: a plan behind on
    Oct 31 alerts on Nov 3 though back inside its band since; one that fell behind on Nov 2
    waits for November's end, though its tracking shows it behind today."""
    from test_accounts import add, new_account

    from moolakata import alerts

    cash = new_account(jane, name="Savings", type="savings")
    add(jane, cash["id"], "100000.00", "2026-10-01")
    p = made(make(jane, "Prjct", name="Nest egg", goal="savings",
                  builtOn={"kind": "accounts", "ids": [cash["id"]]},
                  inputs={"target": 150000, "date": "2030-01-01", "monthly": 500,
                          "fees": 0.1}))  # fmt: skip
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    for amount, day in moves:
        add(jane, cash["id"], amount, day)
    clock.fix(dt.datetime(2026, 11, 3, 12, tzinfo=dt.UTC))
    track = sign_in(server, "jane").get(f"/ui/api/projections/{p['id']}").json()["tracking"]
    assert track["status"] == status
    assert [a.kind for a in alerts.evaluate(server)] == alerted


def test_one_active_education_plan_per_beneficiary(jane):
    """S6.7.1: an education goal's subject is its beneficiary: making a second for the same
    person active turns off the first, and one for another person stays."""
    me = {"kind": "person", "id": jane.get("/ui/api/profile").json()["personId"]}
    gift = made(make(jane, "Persn", name="Lisa Doe", sex="female", birthDate="2018-01-01"))
    lisa = {"kind": "person", "id": gift["id"]}
    goal = {"name": "College", "goal": "education", "builtOn": TYPED}
    a = made(make(jane, "Prjct", **goal, inputs={"beneficiary": me, **SCHOOLING, **SPENT}))
    b = made(make(jane, "Prjct", **goal, inputs={"beneficiary": me, **SCHOOLING, **SPENT}))
    other = made(make(jane, "Prjct", **goal, inputs={"beneficiary": lisa, **SCHOOLING, **SPENT}))
    for p in (a, other):
        assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    assert _replaces(jane, b) == [{"id": a["id"], "name": "College", "accounts": []}]
    # Making it active asks about the same one, for every goal (S6.7.1).
    r = jane.post(f"/ui/api/projections/{b['id']}/activate")
    assert r.status_code == 409
    assert [x["values"] for x in r.json()["confirm"]] == [
        {"name": "College", "shared": "no", "accounts": [], "goal": "education"}
    ]


def test_a_savings_answer_gives_its_median_by_the_date(jane):
    """S6.6: Compare sets a savings target's median by its date beside another's: the fan's
    median in the year the date falls in, its last."""
    p = _saving(jane, "By the date", {"kind": "typed", "amount": 20000})
    r = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert r["answer"]["atTarget"] == r["percentiles"]["50"][-1] > 0


@pytest.mark.parametrize("names", [("A", "B"), ("A", "B", "C")])
def test_a_savings_target_names_every_account_it_shares(jane, names):
    """S6.7.1: the question names each account the two share, as a list."""
    from test_accounts import add, new_account

    accts = [new_account(jane, name=n, type="savings") for n in names]
    for a in accts:
        add(jane, a["id"], "100.00", "2026-10-01")
    on = {"kind": "accounts", "ids": [a["id"] for a in accts]}
    first, second = _saving(jane, "First", on), _saving(jane, "Second", on)
    assert jane.post(f"/ui/api/projections/{first['id']}/activate").status_code == 200
    r = jane.post(f"/ui/api/projections/{second['id']}/activate")
    values = r.json()["confirm"][0]["values"]
    assert (values["name"], values["shared"]) == ("First", "yes")
    assert [x["values"]["name"] for x in values["accounts"]] == list(names)


def test_an_education_goal_is_for_a_person_never_a_user(server, jane):
    """S6.2.2, S1.8.1, S10.10: a beneficiary is a person the user can see; a user's id, their
    own or anyone's (a private person's, a linked server's), is refused at its field."""
    from conftest import make_user

    make_user(server, "john")
    with server.db.read(unscoped="test") as s:
        from moolakata.store.entities.users import User

        users = {u.username: u for u in s.query(User)}
    college = {"name": "College", "goal": "education", "builtOn": TYPED}
    for user in ("jane", "john"):
        who = {"kind": "user", "id": users[user].id}
        r = make(jane, "Prjct", **college, inputs={"beneficiary": who, **SCHOOLING, **SPENT})
        refused(r, "inputs.beneficiary", "beneficiary-required")
    # A person's id is text: one given in a list, though naming her, is refused too.
    listed = {"kind": "person", "id": [users["jane"].personId]}
    r = make(jane, "Prjct", **college, inputs={"beneficiary": listed, **SCHOOLING, **SPENT})
    refused(r, "inputs.beneficiary", "beneficiary-required")
    assert r.json()["errors"][0]["message"] == msg.text("beneficiary-required")
    me = {"kind": "person", "id": users["jane"].personId}
    p = made(make(jane, "Prjct", **college, inputs={"beneficiary": me, **SCHOOLING, **SPENT}))
    assert p["result"]["answer"]["name"] == users["jane"].displayName
    r = change(
        jane,
        "Prjct",
        p,
        inputs={"beneficiary": {"kind": "user", "id": users["jane"].id}, **SCHOOLING, **SPENT},
    )
    refused(r, "inputs.beneficiary", "beneficiary-required")


def test_a_viewer_not_shared_its_accounts_sees_its_start_but_not_their_mix(server, jane):
    """S6.1, S5.1.1: shared a projection but not every account it is built on, a viewer sees
    its start, a result, but not the mix the accounts hold, nor the ids of those they aren't
    shared; shared them all, they see the mix as its owner does."""
    from edits import share
    from test_accounts import add, new_account

    joint = new_account(jane, name="Joint savings", type="savings")
    own = new_account(jane, name="Jane's savings", type="savings")
    add(jane, joint["id"], "1000.00", "2026-10-01")
    add(jane, own["id"], "9000.00", "2026-10-01")
    built = {"kind": "accounts", "ids": [joint["id"], own["id"]]}
    p = made(make(jane, "Prjct", name="House", goal="savings", builtOn=built,
                  inputs={"target": 50000, "date": "2030-01-01", "monthly": 500,
                          "fees": 0.1}))  # fmt: skip
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    john = make_user(server, "john")
    for kind, item in (("projection", p["id"]), ("account", joint["id"])):
        assert share(jane, kind, item, users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    me = johns.get("/ui/api/profile").json()
    assert change(johns, "User", me, shownProjectionIds=[p["id"]]).status_code == 200
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    (row,) = johns.get("/ui/api/projections").json()["items"]
    (plan,) = johns.get("/ui/api/dashboard/plans").json()["items"]
    assert theirs["result"]["start"] == Decimal("10000.00") and theirs["result"]["weights"] is None
    for seen in (theirs, row, plan):
        assert seen["builtOn"] == {"kind": "accounts", "ids": [joint["id"]]}
    mine = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert mine["result"]["weights"] == {"cash": 1} and mine["builtOn"] == built
    assert share(jane, "account", own["id"], users={john.id: "read"}).status_code == 200
    whole = johns.get(f"/ui/api/projections/{p['id']}").json()
    assert whole["result"]["weights"] == {"cash": 1} and whole["builtOn"] == built


def _coins(server, account_id: str, btc: str) -> None:
    """Bitcoin held in a wallet, received on Oct 1."""
    import datetime as dt

    from moolakata import ids
    from moolakata.store.entities.accounts import Lot, Transaction
    from moolakata.store.repos import ledger as repo

    day = dt.date(2026, 10, 1)
    with server.db.tx(unscoped="test: coins held") as s:
        coin = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        got = Transaction(createdById=SYSTEM, id=ids.new_id("Txn"), accountId=account_id, date=day,
                          kind="transfer-in", amount=Decimal(0), instrumentId=coin.id,
                          quantity=Decimal(btc))  # fmt: skip
        s.add(got)
        s.flush()
        s.add(Lot(id=ids.new_id("Lot"), accountId=account_id, instrumentId=coin.id,
                  transactionId=got.id, acquiredOn=day, quantity=Decimal(btc),
                  costBasis=Decimal("50000")))  # fmt: skip


def test_a_viewer_not_shared_its_accounts_isnt_told_its_bitcoin_share(server, jane, closes):
    """S6.1, S5.1.1: the share of bitcoin in what it is built on is of their mix: a viewer
    shared the projection but not every account it is built on isn't sent it; shared them
    all, they are, as its owner is."""
    from edits import share
    from test_accounts import add, new_account

    _bitcoin(server)
    joint = new_account(jane, name="Joint savings", type="savings")
    add(jane, joint["id"], "1000.00", "2026-10-01")
    wallet = new_account(jane, name="Cold storage", type="crypto-wallet")
    _coins(server, wallet["id"], "0.5")
    built = {"kind": "accounts", "ids": [joint["id"], wallet["id"]]}
    p = made(make(jane, "Prjct", name="Stack", goal="savings", builtOn=built,
                  inputs={"target": 90000, "date": "2030-01-01", **SPENT,
                          "bitcoinModel": "powerLaw"}))  # fmt: skip
    mine = p["result"]
    assert (mine["bitcoinModel"], mine["bitcoinShare"]) == ("powerLaw", 1)
    john = make_user(server, "john")
    for kind, item in (("projection", p["id"]), ("account", joint["id"])):
        assert share(jane, kind, item, users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert theirs["start"] == mine["start"] and theirs["bitcoinShare"] is None
    assert share(jane, "account", wallet["id"], users={john.id: "read"}).status_code == 200
    whole = johns.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert whole["bitcoinShare"] == 1


@pytest.mark.parametrize("priced", [True, False])
def test_a_viewer_not_shared_its_accounts_sees_the_fan_not_the_cases(
    server, jane, closes, monkeypatch, priced
):
    """S6.3.1.4, S6.1: a model's bear, base and bull cases follow the bitcoin in its mix: a
    viewer not shared every account it is built on is sent the fan of the same runs in their
    place, and no word of the model's price (S6.3.1.5); shared them all, what its owner is."""
    from edits import share
    from test_accounts import add, new_account

    from moolakata import projections

    _bitcoin(server)
    if not priced:
        # Its coins valued, but no bitcoin price for a model to start from.
        monkeypatch.setattr(projections, "btc_price", lambda s: None)
    joint = new_account(jane, name="Joint savings", type="savings")
    add(jane, joint["id"], "1000.00", "2026-10-01")
    wallet = new_account(jane, name="Cold storage", type="crypto-wallet")
    _coins(server, wallet["id"], "0.5")
    built = {"kind": "accounts", "ids": [joint["id"], wallet["id"]]}
    p = made(make(jane, "Prjct", name="Stack", goal="savings", builtOn=built,
                  inputs={"target": 90000, "date": "2030-01-01", **SPENT,
                          "bitcoinModel": "ark"}))  # fmt: skip
    mine = p["result"]
    cases = ["base", "bear", "bull"] if priced else []
    assert (sorted(mine["scenarios"]), mine["noBitcoinPrice"]) == (cases, not priced)
    john = make_user(server, "john")
    for kind, item in (("projection", p["id"]), ("account", joint["id"])):
        assert share(jane, kind, item, users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert (theirs["scenarios"], theirs["noBitcoinPrice"]) == ({}, False)
    assert theirs["percentiles"] == mine["percentiles"], "the fan of the same runs"
    assert share(jane, "account", wallet["id"], users={john.id: "read"}).status_code == 200
    whole = johns.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert (whole["scenarios"], whole["noBitcoinPrice"]) == (
        mine["scenarios"],
        mine["noBitcoinPrice"],
    )


def test_a_writer_not_shared_its_accounts_keeps_the_owners_unseen_ones(server, jane):
    """S6.1: a writer shared the projection but not every account it is built on changes what
    it is built on among the accounts they see; those they don't see stay, and are still not
    named to them."""
    from edits import share
    from test_accounts import add, new_account

    joint = new_account(jane, name="Joint savings", type="savings")
    own = new_account(jane, name="Jane's savings", type="savings")
    house = new_account(jane, name="House fund", type="savings")
    for a in (joint, own, house):
        add(jane, a["id"], "1000.00", "2026-10-01")
    p = made(make(jane, "Prjct", name="House", goal="savings",
                  builtOn={"kind": "accounts", "ids": [joint["id"], own["id"]]},
                  inputs={"target": 50000, "date": "2030-01-01", **SPENT}))  # fmt: skip
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "write"}).status_code == 200
    for a in (joint, house):
        assert share(jane, "account", a["id"], users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    assert theirs["builtOn"]["ids"] == [joint["id"]]
    chosen = {"kind": "accounts", "ids": [joint["id"], house["id"]]}
    after = saved(change(johns, "Prjct", theirs, builtOn=chosen))
    assert after["builtOn"] == chosen, "the unseen one still not named to them"
    mine = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert sorted(mine["builtOn"]["ids"]) == sorted([joint["id"], house["id"], own["id"]])
    assert mine["result"]["start"] == Decimal("3000.00")
    # Changing only its inputs leaves what it is built on as it is.
    after = saved(change(johns, "Prjct", after, inputs={**after["inputs"], "monthly": 100}))
    assert len(jane.get(f"/ui/api/projections/{p['id']}").json()["builtOn"]["ids"]) == 3
    # Down to one they see, the owner's unseen one stays.
    one = {"kind": "accounts", "ids": [house["id"]]}
    after = saved(change(johns, "Prjct", after, builtOn=one))
    mine = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert sorted(mine["builtOn"]["ids"]) == sorted([house["id"], own["id"]])
    # None of theirs is a blank, refused (R3.11), never read as the owner's alone.
    r = change(johns, "Prjct", after, builtOn={"kind": "accounts", "ids": []})
    refused(r, "builtOn", "accounts-unknown")
    # Shared none of them now, they still change its inputs, and it stays built on them.
    assert share(jane, "account", house["id"], users={john.id: "none"}).status_code == 200
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    assert theirs["builtOn"]["ids"] == []
    saved(change(johns, "Prjct", theirs, inputs={**theirs["inputs"], "monthly": 200}))
    mine = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert sorted(mine["builtOn"]["ids"]) == sorted([house["id"], own["id"]])
    assert mine["inputs"]["monthly"] == 200


def test_a_portfolio_not_shared_is_not_named_by_its_id(server, jane):
    from edits import share
    from test_accounts import add, new_account

    own = new_account(jane, name="Jane's savings", type="savings")
    add(jane, own["id"], "9000.00", "2026-10-01")
    port = made(make(jane, "Portf", name="Nest egg", accountIds=[own["id"]]))
    p = made(make(jane, "Prjct", name="House", goal="savings",
                  builtOn={"kind": "portfolio", "id": port["id"]},
                  inputs={"target": 50000, "date": "2030-01-01", **SPENT}))  # fmt: skip
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    theirs = sign_in(server, "john").get(f"/ui/api/projections/{p['id']}").json()
    assert theirs["builtOn"] == {"kind": "portfolio"} and theirs["result"]["weights"] is None


def test_a_writer_not_shared_its_portfolio_changes_the_rest_and_it_stays(server, jane):
    """S6.1: a writer shared a projection but not the portfolio it is built on saves the
    whole record as they were sent it, and changes its inputs: it stays built on the
    portfolio, never refused as one they didn't choose, and is still not named to them."""
    from edits import share
    from test_accounts import add, new_account

    own = new_account(jane, name="Jane's savings", type="savings")
    add(jane, own["id"], "9000.00", "2026-10-01")
    port = made(make(jane, "Portf", name="Nest egg", accountIds=[own["id"]]))
    on = {"kind": "portfolio", "id": port["id"]}
    p = made(make(jane, "Prjct", name="House", goal="savings", builtOn=on,
                  inputs={"target": 50000, "date": "2030-01-01", **SPENT}))  # fmt: skip
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "write"}).status_code == 200
    johns = sign_in(server, "john")
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    # The whole record as they were sent it, and only its inputs changed.
    for monthly, whole in ((200, {"builtOn": theirs["builtOn"]}), (300, {})):
        inputs = {**theirs["inputs"], "monthly": monthly}
        theirs = saved(change(johns, "Prjct", theirs, inputs=inputs, **whole))
        assert theirs["builtOn"] == {"kind": "portfolio"}, "still not named to them"
        mine = jane.get(f"/ui/api/projections/{p['id']}").json()
        assert (mine["builtOn"], mine["inputs"]["monthly"]) == (on, monthly)
        assert mine["result"]["start"] == Decimal("9000.00")


def _writer_of_jointly_built(server, jane):
    """Jane's savings target built on two of her accounts, John its writer shared only the
    joint one: her ids for the joint and her own, and his client."""
    from edits import share
    from test_accounts import new_account

    joint = new_account(jane, name="Joint savings", type="savings")
    own = new_account(jane, name="Jane's savings", type="savings")
    built = {"kind": "accounts", "ids": [joint["id"], own["id"]]}
    p = _saving(jane, "House", built)
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "write"}).status_code == 200
    assert share(jane, "account", joint["id"], users={john.id: "read"}).status_code == 200
    return p, joint["id"], own["id"], sign_in(server, "john")


def _stored_built_on(server, projection_id: str) -> dict:
    from moolakata.store.entities.projections import Projection

    with server.db.read(unscoped="test") as s:
        return json.loads(s.get(Projection, projection_id).builtOn)


def test_a_writer_choosing_without_a_kind_is_refused_though_its_accounts_are_theirs(server, jane):
    """S6.1, R3.11: what a writer chooses it to be built on names its kind; without one it is
    refused at its field, though the accounts it names are the ones they see, never read as
    the accounts it is built on."""
    p, joint, _own, johns = _writer_of_jointly_built(server, jane)
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    r = change(johns, "Prjct", theirs, builtOn={"ids": [joint]})
    refused(r, "builtOn", "built-on-invalid")
    assert r.json()["errors"][0]["message"] == msg.text("built-on-invalid")


def test_only_accounts_it_was_built_on_stay_for_a_writer_who_moves_it_onto_accounts(server, jane):
    """S6.1: the accounts a writer doesn't see stay only when it was built on accounts; one
    built on a typed amount and moved onto accounts is built on those they chose."""
    from edits import share
    from test_accounts import new_account

    joint = new_account(jane, name="Joint savings", type="savings")
    p = _saving(jane, "House", {"kind": "typed", "amount": "1000"})
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "write"}).status_code == 200
    assert share(jane, "account", joint["id"], users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    chosen = {"kind": "accounts", "ids": [joint["id"]]}
    saved(change(johns, "Prjct", theirs, builtOn=chosen))
    assert _stored_built_on(server, p["id"]) == chosen


def test_its_owners_save_keeps_an_account_no_longer_shared_with_them(server, jane):
    """S6.1: its owner, as a writer, chooses among the accounts shared with them, and those
    that aren't stay as they are: an account shared with them and since taken back stays,
    beside what they chose."""
    from edits import share
    from test_accounts import new_account

    john = make_user(server, "john")
    joint = new_account(jane, name="Joint savings", type="savings")
    assert share(jane, "account", joint["id"], users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    own = new_account(johns, name="John's savings", type="savings")
    p = _saving(johns, "House", {"kind": "accounts", "ids": [own["id"], joint["id"]]})
    assert share(jane, "account", joint["id"], users={john.id: "none"}).status_code == 200
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    saved(change(johns, "Prjct", theirs, name="House deposit"))
    assert _stored_built_on(server, p["id"]) == {
        "kind": "accounts",
        "ids": [own["id"], joint["id"]],
    }
    other = new_account(johns, name="John's checking", type="checking")
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    saved(change(johns, "Prjct", theirs, builtOn={"kind": "accounts", "ids": [other["id"]]}))
    assert _stored_built_on(server, p["id"]) == {
        "kind": "accounts",
        "ids": [other["id"], joint["id"]],
    }


def _logged(server, projection_id: str) -> list[tuple]:
    """The activity about a projection: kind, actor, subject, owner and detail of each."""
    from sqlalchemy import select

    from moolakata.store.entities.core import Activity
    from moolakata.store.sortings import ordered

    with server.db.read(unscoped="test") as s:
        rows = s.scalars(
            ordered(select(Activity).where(Activity.subjectId == projection_id), "oldest first")
        ).all()
        return [(x.kind, x.actorId, x.subjectKind, x.subjectId, x.ownerId, json.loads(x.detail))
                for x in rows]  # fmt: skip


def test_a_projection_made_is_logged_as_its_makers_about_it_for_them(server, jane):
    """S10.8: its making is in the activity, by its maker, about the projection, for its
    owner."""
    from moolakata.store.entities.users import User

    p = made(_retire(jane))
    with server.db.read(unscoped="test") as s:
        (me,) = [u.id for u in s.query(User).filter(User.username == "jane")]
    assert _logged(server, p["id"]) == [("projection.created", me, "projection", p["id"], me, {})]


def test_a_writer_never_deletes_a_projection(server, jane):
    """S6.1, S13.8.4: one shared a projection to change may change it but never delete it:
    refused as its owner's alone to do, and it stays."""
    from edits import remove, share

    p = made(_retire(jane))
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "write"}).status_code == 200
    johns = sign_in(server, "john")
    r = remove(johns, "Prjct", johns.get(f"/ui/api/projections/{p['id']}").json())
    assert r.status_code == 403, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (None, "projection-owner-only", msg.text("projection-owner-only"))
    ]
    assert johns.get(f"/ui/api/projections/{p['id']}").status_code == 200


def test_a_projection_deleted_is_marked_and_logged_as_its_owners(server, jane):
    """S10.8: its owner deleting a projection marks it deleted by them, and the activity says
    so: by them, about the projection, for them."""
    from edits import remove

    from moolakata.store.entities.projections import Projection

    p = made(_retire(jane))
    me = jane.get("/ui/api/session").json()["user"]["id"]
    assert remove(jane, "Prjct", p).status_code == 200
    with server.db.read(unscoped="test") as s:
        assert s.get(Projection, p["id"]).deletedById == me
    assert _logged(server, p["id"]) == [
        ("projection.created", me, "projection", p["id"], me, {}),
        ("projection.deleted", me, "projection", p["id"], me, {}),
    ]


def test_a_change_keeps_an_active_plans_baseline_unless_it_asks(server, jane):
    """S6.7.4: an active plan's new inputs become its baseline only when the save asks;
    saved later without asking, the baseline is the one it had, and no change of it is
    logged."""
    p = made(_retire(jane))
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    before = jane.get(f"/ui/api/projections/{p['id']}").json()
    clock.fix(T0 + dt.timedelta(minutes=5))
    after = saved(change(jane, "Prjct", before, inputs={**before["inputs"], "fees": 1.0}))
    assert after["baselineAt"] == before["baselineAt"]
    changed = [x[-1] for x in _logged(server, p["id"]) if x[0] == "projection.updated"]
    assert changed == [{"fields": ["inputs"]}]


def test_a_rebaseline_keeps_the_fan_as_saved_and_is_logged_as_its_changers(server, jane):
    """S6.7.4, S10.8: an active plan saved with new inputs and asked to re-baseline keeps
    the fan of the inputs saved, as of that save; its change is in the activity, by whoever
    saved it, about the projection, for its owner, naming its inputs and its baseline."""
    from moolakata.store.entities.users import User

    p = made(_retire(jane))
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    before = jane.get(f"/ui/api/projections/{p['id']}").json()
    clock.fix(T0 + dt.timedelta(minutes=5))
    inputs = {**before["inputs"], "fees": 1.0}
    after = saved(change(jane, "Prjct", before, inputs=inputs, rebaseline=True))
    assert _baseline(after) != _baseline(before), "its new inputs make another fan"
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert got["tracking"]["baseline"] == _baseline(after)
    assert got["baselineAt"] == "2026-10-13T12:05:00Z"
    with server.db.read(unscoped="test") as s:
        (me,) = [u.id for u in s.query(User).filter(User.username == "jane")]
    changed = [x for x in _logged(server, p["id"]) if x[0] == "projection.updated"]
    want = ("projection.updated", me, "projection", p["id"], me, {"fields": ["inputs", "baseline"]})
    assert changed == [want]


def test_a_projection_keeps_its_goal_refused_at_its_goal_saying_so(jane):
    """S6.2: a projection's goal is fixed once made: a save changing it is refused at its
    goal, saying to make another, and nothing of it changes."""
    p = made(_retire(jane))
    r = change(jane, "Prjct", p, goal="education", name="Schooling")
    assert r.status_code == 422, r.text
    words = msg.text("goal-fixed")
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("goal", "goal-fixed", words)
    ]
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert (got["goal"], got["name"]) == ("retirement", "Retire")


def test_a_writer_chooses_only_among_the_accounts_shared_with_them(server, jane):
    """S6.1, R3.11: a writer chooses among the accounts shared with them, and those they
    aren't shared stay as they are: naming one of those beside one of theirs, their choice is
    theirs alone and the one not shared stays; naming only one of those, they have chosen
    nothing and it is refused, built on what it was."""
    from edits import share
    from test_accounts import new_account

    from moolakata.store.entities.users import User

    p, joint, own, johns = _writer_of_jointly_built(server, jane)
    other = new_account(jane, name="Holiday savings", type="savings")
    with server.db.read(unscoped="test") as s:
        (john,) = [u.id for u in s.query(User).filter(User.username == "john")]
    assert share(jane, "account", other["id"], users={john: "read"}).status_code == 200
    theirs = johns.get(f"/ui/api/projections/{p['id']}").json()
    r = change(johns, "Prjct", theirs, builtOn={"kind": "accounts", "ids": [own]})
    refused(r, "builtOn", "accounts-unknown")
    assert r.json()["errors"][0]["message"] == msg.text("accounts-unknown")
    assert _stored_built_on(server, p["id"]) == {"kind": "accounts", "ids": [joint, own]}
    saved(change(johns, "Prjct", theirs, builtOn={"kind": "accounts", "ids": [own, other["id"]]}))
    assert _stored_built_on(server, p["id"]) == {"kind": "accounts", "ids": [other["id"], own]}


def _on_my_portfolio(jane) -> tuple[dict, dict]:
    """Jane's savings target built on her portfolio of one account: it and the portfolio."""
    from test_accounts import add, new_account

    own = new_account(jane, name="Jane's savings", type="savings")
    add(jane, own["id"], "9000.00", "2026-10-01")
    port = made(make(jane, "Portf", name="Nest egg", accountIds=[own["id"]]))
    return _saving(jane, "House", {"kind": "portfolio", "id": port["id"]}), port


def test_its_owner_sending_a_portfolio_without_its_id_is_refused(server, jane):
    """S6.1, R3.11: only one not shared the portfolio is sent it without its id; its owner
    sending one so has chosen none, refused at what it is built on, never kept as it was."""
    p, port = _on_my_portfolio(jane)
    r = change(jane, "Prjct", p, builtOn={"kind": "portfolio"})
    refused(r, "builtOn", "portfolio-required")
    assert r.json()["errors"][0]["message"] == msg.text("portfolio-required")
    assert _stored_built_on(server, p["id"]) == {"kind": "portfolio", "id": port["id"]}


def test_one_built_on_a_portfolio_since_deleted_is_refused_till_another_is_chosen(server, jane):
    """S6.1, R3.11: what it is built on waits for its owner to choose again: saved as it
    was, on a portfolio deleted since, it is refused at what it is built on, never saved on
    a portfolio no longer there; moved onto a typed amount, it is built on that."""
    from edits import remove

    p, port = _on_my_portfolio(jane)
    assert remove(jane, "Portf", port).status_code == 200
    r = change(jane, "Prjct", p, name="House deposit")
    refused(r, "builtOn", "portfolio-required")
    assert r.json()["errors"][0]["message"] == msg.text("portfolio-required")
    assert _stored_built_on(server, p["id"]) == {"kind": "portfolio", "id": port["id"]}
    saved(change(jane, "Prjct", p, name="House deposit", builtOn=TYPED))
    assert _stored_built_on(server, p["id"]) == TYPED


NAMED = "Portfolio: Nest egg (deleted)"
NOT_SHARED_PORTFOLIO = "a portfolio not shared with you"


@pytest.mark.parametrize(
    ("gone", "label"),
    [
        ("deleted", NAMED),
        ("unshared", NOT_SHARED_PORTFOLIO),
        # Deletion never widens who reads its name (R3.14): one unshared first isn't told it.
        ("unshared, then deleted", NOT_SHARED_PORTFOLIO),
        ("deleted while shared", NAMED),
        ("deleted while shared with their group", NAMED),
    ],
)
def test_its_owner_reads_one_built_on_a_portfolio_they_no_longer_read(server, jane, gone, label):
    """S6.1.1, docs/schema.md (keeps name), R3.11, R3.14: one built on a portfolio its owner no
    longer reads waits for them to choose again; it is still theirs to read, in their list and
    alone, saying so in place of its figures, never worked out on nothing. A deleted one is
    named, marked deleted, to one who read it until then (its owner, or one it was still
    shared with, directly or through their group); one no longer shared with them isn't,
    deleted after or not."""
    from edits import remove, share

    p, port = _on_my_portfolio(jane)
    owner = jane
    if gone != "deleted":
        john = make_user(server, "john")
        if "group" in gone:
            make_user(server, "root", admin=True)
            g = made(make(sign_in(server, "root"), "Group", name="Family", memberIds=[john.id]))
            shared = {"groups": {g["id"]: "read"}}
        else:
            shared = {"users": {john.id: "read"}}
        assert share(jane, "portfolio", port["id"], **shared).status_code == 200
        owner = sign_in(server, "john")
        p = _saving(owner, "House", {"kind": "portfolio", "id": port["id"]})
        if gone.startswith("unshared"):
            assert share(jane, "portfolio", port["id"], users={john.id: "none"}).status_code == 200
    if "deleted" in gone:
        assert remove(jane, "Portf", port).status_code == 200
    listed = owner.get("/ui/api/projections")
    assert listed.status_code == 200, listed.text
    (row,) = [x for x in listed.json()["items"] if x["id"] == p["id"]]
    assert (row["builtOnLabel"], row["headline"]) == (label, "Built on is required")
    got = owner.get(f"/ui/api/projections/{p['id']}")
    assert got.status_code == 200, got.text
    assert got.json()["builtOnLabel"] == label
    assert bare(got.json()["result"]["unready"]) == [
        {"field": "builtOn", "code": "portfolio-required", "values": {},
         "message": msg.text("portfolio-required")}
    ]  # fmt: skip
    assert got.json()["result"]["answer"] is None


def test_one_shared_a_projection_on_a_deleted_portfolio_isnt_told_its_name(server, jane):
    """S6.1: one shared a projection but not the portfolio it is built on never sees that
    portfolio's name, its owner having deleted it or not."""
    from edits import remove, share

    p, port = _on_my_portfolio(jane)
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    assert remove(jane, "Portf", port).status_code == 200
    theirs = sign_in(server, "john")
    (row,) = [x for x in theirs.get("/ui/api/projections").json()["items"] if x["id"] == p["id"]]
    got = theirs.get(f"/ui/api/projections/{p['id']}").json()
    assert row["builtOnLabel"] == got["builtOnLabel"] == "a portfolio not shared with you"
    assert jane.get(f"/ui/api/projections/{p['id']}").json()["builtOnLabel"] == (
        "Portfolio: Nest egg (deleted)"
    )


def test_one_shared_a_projection_and_its_deleted_portfolio_is_told_its_name(server, jane):
    """S6.1, docs/schema.md (keeps name), R3.14: one shared a projection and the portfolio it
    is built on, until that was deleted, sees the deleted portfolio by its name, as its
    owner does."""
    from edits import remove, share

    p, port = _on_my_portfolio(jane)
    john = make_user(server, "john")
    for kind, target in (("projection", p), ("portfolio", port)):
        assert share(jane, kind, target["id"], users={john.id: "read"}).status_code == 200
    assert remove(jane, "Portf", port).status_code == 200
    got = sign_in(server, "john").get(f"/ui/api/projections/{p['id']}").json()
    assert got["builtOnLabel"] == "Portfolio: Nest egg (deleted)"


def test_a_deleted_portfolio_is_named_only_to_one_who_read_it_until_then(server):
    """S6.1.1, docs/schema.md (keeps name), R3.14: read as the server, a deleted portfolio is
    named to its owner and to one it was still shared with, directly or through an active
    group, still there, they are still in; to anyone else, through a share of another
    portfolio, another's share, a group they left, a deleted or inactive group, or another's
    group, it is unnamed. One still there is never named deleted."""
    from moolakata import ids
    from moolakata.projections import NOT_SHARED, _gone
    from moolakata.store.entities.sharing import SHARE_ENTITIES, Portfolio
    from moolakata.store.entities.users import Group, UserGroup
    from moolakata.store.tables.shares import CLASSES

    jane, john, bob = (make_user(server, n) for n in ("jane", "john", "bob"))
    share = SHARE_ENTITIES["portfolio"]
    with server.db.tx(unscoped="test: rows no save makes") as s:
        now = clock.now()

        def group(member, active=True, gone=False, left=False):
            gid = ids.new_id("Group")
            g = Group(id=gid, name=gid, active=active)
            s.add(g)
            s.flush()
            m = UserGroup(userId=member.id, groupId=g.id, createdAt=now)
            s.add(m)
            if left:
                m.mark_deleted(SYSTEM)
            if gone:
                g.mark_deleted(SYSTEM)
            s.flush()
            return g.id

        def portfolio(name, owner=jane, gone=True, users=(), groups=()):
            port = Portfolio(id=ids.new_id("Portf"), ownerId=owner.id, name=name)
            s.add(port)
            s.flush()
            for who, g in [(u.id, None) for u in users] + [(None, g) for g in groups]:
                s.add(share(id=ids.new_id("PfShr"), targetId=port.id, accessClassId=CLASSES["read"],
                            userId=who, groupId=g, createdById=jane.id))  # fmt: skip
            s.flush()
            if gone:
                port.mark_deleted(jane.id)
                s.flush()
            return port.id

        cases = {
            "still there, shared": portfolio("Live", gone=False, users=[john]),
            "shared": portfolio("Direct", users=[john]),
            "through a group": portfolio("Family", groups=[group(john)]),
            "their own": portfolio("Mine", owner=john),
            "shared with another": portfolio("Bob's", users=[bob]),
            "a group left": portfolio("Left", groups=[group(john, left=True)]),
            "an inactive group": portfolio("Idle", groups=[group(john, active=False)]),
            "a deleted group": portfolio("Gone", groups=[group(john, gone=True)]),
            "another's group": portfolio("Theirs", groups=[group(bob)]),
        }
        got = {k: _gone(s, {"id": v}, john.id) for k, v in cases.items()}
    assert got == {
        "still there, shared": NOT_SHARED,
        "shared": "Portfolio: Direct (deleted)",
        "through a group": "Portfolio: Family (deleted)",
        "their own": "Portfolio: Mine (deleted)",
        "shared with another": NOT_SHARED,
        "a group left": NOT_SHARED,
        "an inactive group": NOT_SHARED,
        "a deleted group": NOT_SHARED,
        "another's group": NOT_SHARED,
    }


def test_a_typed_mix_is_the_projections_own_and_shown_to_a_viewer(server, jane):
    from edits import share

    p = made(_retire(jane))
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    theirs = sign_in(server, "john").get(f"/ui/api/projections/{p['id']}").json()
    assert theirs["result"]["weights"] == {"usStocks": Decimal("0.6"), "bonds": Decimal("0.4")}
    assert theirs["builtOn"] == TYPED_RET


def _saving(c, name, built):
    return made(make(c, "Prjct", name=name, goal="savings", builtOn=built,
                     inputs={"target": 50000, "date": "2030-01-01", **SPENT}))  # fmt: skip


def _active(c) -> set[str]:
    return {p["name"] for p in c.get("/ui/api/projections").json()["items"] if p["active"]}


def _replaces(c, p) -> list[dict]:
    r = c.get(f"/ui/api/projections/{p['id']}/replaces")
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_an_account_backs_at_most_one_active_savings_target(jane):
    """S6.7.1: two active savings targets over one account would both count its whole balance;
    making one active turns off those it shares an account with, a portfolio's included, and
    asks first, naming them and the accounts they share."""
    from test_accounts import add, new_account

    joint = new_account(jane, name="Joint Savings", type="savings")
    other = new_account(jane, name="Brokerage", type="savings")
    for a in (joint, other):
        add(jane, a["id"], "9000.00", "2026-10-01")
    car = _saving(jane, "Car", {"kind": "accounts", "ids": [joint["id"]]})
    trip = _saving(jane, "Trip", {"kind": "accounts", "ids": [other["id"]]})
    port = made(make(jane, "Portf", name="Both", accountIds=[joint["id"], other["id"]]))
    house = _saving(jane, "House", {"kind": "portfolio", "id": port["id"]})
    typed = _saving(jane, "What if", {"kind": "typed", "amount": 1000})
    for p in (car, trip, typed):
        assert jane.post(f"/ui/api/projections/{p['id']}/activate").json() == {"replaced": []}
    assert _active(jane) == {"Car", "Trip", "What if"}, "disjoint and typed never conflict"
    assert _replaces(jane, house) == [
        {"id": car["id"], "name": "Car", "accounts": ["Joint Savings"]},
        {"id": trip["id"], "name": "Trip", "accounts": ["Brokerage"]},
    ]

    # Asked first, each by name with the accounts they share; a confirm for one of them is
    # not a confirm for both (S13.8.11.5).
    def asked(p, account):
        return {"recordId": p["id"], "code": "question.active-replaced",
                "answer": "answer.replace-it", "name": p["name"], "account": account}  # fmt: skip

    asks = [asked(car, "Joint Savings"), asked(trip, "Brokerage")]
    for confirm in ([], asks[:1]):
        body = {
            "confirmation": [
                {"recordId": a["recordId"], "code": a["code"], "answer": a["answer"]}
                for a in confirm
            ]
        }
        r = jane.post(f"/ui/api/projections/{house['id']}/activate", json=body)
        assert r.status_code == 409, r.text
        got = [
            (x["recordId"], x["values"]["name"], x["values"]["accounts"][0]["values"]["name"])
            for x in r.json()["confirm"]
        ]
        assert got == [(a["recordId"], a["name"], a["account"]) for a in asks[len(confirm) :]]
        assert _active(jane) == {"Car", "Trip", "What if"}
    both = {
        "confirmation": [
            {"recordId": a["recordId"], "code": a["code"], "answer": a["answer"]} for a in asks
        ]
    }
    assert jane.post(f"/ui/api/projections/{house['id']}/activate", json=both).json() == {
        "replaced": ["Car", "Trip"]
    }
    assert _active(jane) == {"House", "What if"}
    # One account in common is enough.
    again = _saving(jane, "Car again", {"kind": "accounts", "ids": [joint["id"]]})
    assert [x["name"] for x in _replaces(jane, again)] == ["House"]
    assert _replaces(jane, typed) == []


def test_a_savings_target_replaces_only_savings_targets_on_its_accounts(jane):
    """S6.7.1: one savings target per account; a retirement built on the same account is the
    plan for its people, not a target over the account, and stays active beside it."""
    from test_accounts import add, new_account

    acct = new_account(jane, name="Joint Savings", type="savings")
    add(jane, acct["id"], "9000.00", "2026-10-01")
    on = {"kind": "accounts", "ids": [acct["id"]]}
    retire = made(_retire(jane, on))
    assert jane.post(f"/ui/api/projections/{retire['id']}/activate").status_code == 200
    car = _saving(jane, "Car", on)
    assert _replaces(jane, car) == []
    assert jane.post(f"/ui/api/projections/{car['id']}/activate").json() == {"replaced": []}
    assert _active(jane) == {"Retire", "Car"}


def test_one_active_retirement_per_people_asked_the_same_way(jane):
    """S6.7.1: a retirement's subject is its people, whatever it is built on."""
    a = made(_retire(jane))
    b = made(_retire(jane, people=[{"personId": "@me", "retireAge": 65}]))
    other = made(_retire(jane, people=[{"personId": "@jim", "retireAge": 65}]))
    for p in (a, other):
        assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    assert _replaces(jane, b) == [{"id": a["id"], "name": "Retire", "accounts": []}]


def test_only_its_owner_asks_what_making_it_active_replaces(server, jane):
    from edits import share

    p = _saving(jane, "What if", {"kind": "typed", "amount": 1000})
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    r = sign_in(server, "john").get(f"/ui/api/projections/{p['id']}/replaces")
    assert r.status_code == 403


# Every figure each goal's model reads, given: a blank of any one is refused at its field.
GIVEN = {
    "retirement": RETIRE,
    "savings": {"target": 1000, "date": "2028-01-01", "monthly": 100, "fees": 0.1},
    "education": {"firstYear": 2031, **SCHOOLING, "monthly": 100, "fees": 0.1},
}  # fmt: skip
BLANK = object()  # the key left out


@pytest.mark.parametrize("blank", [BLANK, None], ids=["missing", "null"])
def test_a_retirements_contribution_is_three_amounts_a_blank_none(jane, server, blank):
    """S6.1.2: its contributions are a taxable, a tax-deferred and a tax-free amount, sharing
    one growth; a blank is none, never refused, and a year's contribution is their sum."""
    contribution = {"growth": 3, "taxable": 1000, "free": 500}
    if blank is not BLANK:
        contribution["deferred"] = blank
    p = made(_retire(jane, contribution=contribution))
    prep, _ = _prepared(server, p)
    assert prep.plan.contribution == 1500.0
    assert prep.plan.buckets.shares() == (pytest.approx(2 / 3), [0.0], pytest.approx(1 / 3))


@pytest.mark.parametrize(
    ("contribution", "field", "code"),
    [
        ({"growth": 3, "deferred": -1}, "contribution.deferred", "input-negative"),
        ({"growth": 3, "free": "lots"}, "contribution.free", "input-negative"),
        ({"growth": 3, "amount": 1000}, "contribution.amount", "input.field-unknown"),
    ],
    ids=["negative", "words", "one-amount"],
)
def test_a_contribution_amount_not_of_its_kind_is_refused(jane, contribution, field, code):
    refused(_retire(jane, contribution=contribution), f"inputs.{field}", code)


@pytest.mark.parametrize("blank", [BLANK, None, ""], ids=["missing", "null", "empty"])
@pytest.mark.parametrize(
    ("goal", "path"),
    [("retirement", "contribution.growth"),
     ("retirement", "horizonAge"), ("retirement", "fees"), ("savings", "monthly"),
     ("savings", "fees"),
     ("education", "monthly"), ("education", "fees"), ("education", "startAge"),
     ("education", "schoolYears"), ("education", "costBasis")],
)  # fmt: skip
def test_a_blank_the_model_would_read_as_0_or_its_default_is_refused(jane, goal, path, blank):
    """R3.11: a contribution's growth, a monthly saving, the fees, the age a retirement
    runs to, and an education goal's age school starts, years of school and cost basis are
    each refused blank at their field, never read as 0 or the default (18, 4, the public
    average); made or changed."""
    import copy

    inputs = _named(jane, copy.deepcopy(GIVEN[goal]))
    if goal == "education":
        inputs["beneficiary"] = {"kind": "person",
                                 "id": jane.get("/ui/api/profile").json()["personId"]}  # fmt: skip
    p = made(make(jane, "Prjct", name="Goal", goal=goal, builtOn=_typed(goal), inputs=inputs))
    *group, key = path.split(".")
    at = inputs
    for part in group:
        at = at[part]
    if blank is BLANK:
        del at[key]
    else:
        at[key] = blank
    refused(make(jane, "Prjct", name="Goal", goal=goal, builtOn=_typed(goal), inputs=inputs),
            f"inputs.{path}", "input-required")  # fmt: skip
    refused(change(jane, "Prjct", p, inputs=inputs), f"inputs.{path}", "input-required")


def test_after_school_ends_whats_left_stays_and_grows():
    """S6.2.2: an education plan pays each year of school's cost, rising by its inflation,
    until school ends; what is left over stays, and grows on."""
    from moolakata.projections import engine

    plan = engine.Plan(start=1000.0, weights={"cash": 1.0}, returns={"cash": 0.1},
                       vols={"cash": 0.0}, inflation=0.0, fees=0.0, first_year=2026, years=4,
                       withdraw_from=1,
                       withdrawal={"method": "costs", "amount": 100.0, "growth": 0.0,
                                   "years": 2})  # fmt: skip
    r = engine.run(plan)
    assert r.percentiles[50] == pytest.approx([1000.0, 1000.0, 1000.0, 1100.0])
    assert r.lasted == 1.0


def test_a_model_with_no_cases_has_no_case_paths():
    """S6.3.1.4: only a model with bear, base and bull cases draws them."""
    from moolakata.projections import engine

    plan = engine.Plan(start=100.0, weights={"crypto": 1.0}, returns={"crypto": 0.0},
                       vols={"crypto": 0.0}, inflation=0.0, fees=0.0, first_year=2026,
                       years=2)  # fmt: skip
    assert engine.scenario_paths(plan, "powerLaw", {}, 100_000.0) == {}


def test_your_assumption_is_no_published_model():
    """S6.3.1: the crypto assumption has no median path of a model's, and no targets."""
    from moolakata.projections import bitcoin

    assert bitcoin.median_path("assumption", {}, 100_000.0, [2026, 2027]) is None
    assert bitcoin.scenarios("assumption", {}) is None
    assert bitcoin.scenarios("powerLaw", {}) is None


def test_the_power_law_and_log_regression_price_a_year_at_its_middle():
    """S6.3.1: the power law is A × (days since the genesis block)^n, the log regression
    10^(a × ln(days) − b), a year's days counted to its July 1; at the shipped fits (S16.11)."""
    from moolakata.projections import bitcoin

    fits = {"powerLawA": 1e-17, "powerLawN": 5.8, "logRegressionA": 2.66167155,
            "logRegressionB": 17.91837619}  # fmt: skip
    # Jan 3 to Jul 1, 2009: 28 + 28 + 31 + 30 + 31 + 30 + 1.
    assert bitcoin.days_since_genesis(2009) == 179
    assert bitcoin.days_since_genesis(2030) == 7849
    assert bitcoin.power_law(2030, fits) == pytest.approx(388_976.27, rel=1e-8)
    assert bitcoin.log_regression(2030, fits) == pytest.approx(895_098.17, rel=1e-8)


def test_stock_to_flow_prices_a_year_by_its_supply_over_its_issuance():
    """S6.3.1: stock-to-flow is e^a × (supply / new coins a year)^b, per coin: the supply
    19.95M in 2026, 150,000 more a year, never past 21M; the new coins 3.125 a block, 52,560
    blocks a year, halving every four years from 2024. At the shipped fit (S16.11)."""
    import math

    from moolakata.projections import bitcoin

    fits = {"stockToFlowA": 14.6, "stockToFlowB": 3.3}
    a, b = math.exp(14.6), 3.3
    # 2026: no halving since 2024's; 2030: one, the supply 600,000 more; 2040: four, and the
    # supply at its cap, 21.15M short of it.
    for year, supply, flow in ((2026, 19.95e6, 164_250.0), (2030, 20.55e6, 82_125.0),
                               (2040, 21e6, 10_265.625)):  # fmt: skip
        want = a * (supply / flow) ** b / supply
        assert bitcoin.stock_to_flow(year, fits) == pytest.approx(want, rel=1e-12), year


def test_a_targets_path_is_a_straight_line_on_a_log_scale_reaching_it_in_its_year():
    """S6.3.1.6: a model with a target grows by the same factor each year from today's price
    to reach it in its year, and has no price after; a target this year is today's price, and
    one a year away is reached in that one year."""
    from moolakata.projections import bitcoin

    # 16 times over four years: twice each year.
    path = [bitcoin.toward(100_000.0, 2026, 1_600_000.0, 2030, y) for y in range(2026, 2032)]
    assert path == pytest.approx([100_000, 200_000, 400_000, 800_000, 1_600_000, None])
    assert bitcoin.toward(100_000.0, 2029, 400_000.0, 2030, 2030) == pytest.approx(400_000)
    assert bitcoin.toward(100_000.0, 2030, 400_000.0, 2030, 2030) == pytest.approx(100_000)


def test_the_same_inputs_give_the_same_seed_in_every_process():
    """S6.9: a scenario's figures are reproducible, so its seed is a fixed function of its
    inputs (never of the process, as Python's own hash is): their keys in any order, a value
    JSON can't write by its text, and other inputs another seed. The fixed values pin it."""
    from moolakata.projections import engine

    inputs = {"date": "2027-07-01", "target": 1000}
    assert engine.seed_of("Prjct_1", inputs, "1000.00") == 395_111_422
    assert engine.seed_of() == 1_330_892_193
    backwards = {"target": 1000, "date": "2027-07-01"}
    assert engine.seed_of("Prjct_1", backwards, "1000.00") == 395_111_422
    assert engine.seed_of("Prjct_2", inputs, "1000.00") != 395_111_422
    assert engine.seed_of(Decimal("1000.00"), dt.date(2027, 7, 1)) == engine.seed_of(
        "1000.00", "2027-07-01"
    )


def test_a_models_growth_into_each_year_starts_from_today_not_grown():
    """S6.4.2.3, S6.3.1.6: index 0 is 1, today's balance not grown; index t is year t's price
    over year t − 1's; a year without a price, or after one without, has no growth."""
    from moolakata.projections import engine

    assert engine.growth_by_year([100.0]) == [1.0]
    got = engine.growth_by_year([100.0, 150.0, 300.0, None, 600.0])
    assert got == [1.0, 1.5, 2.0, None, None]


def test_a_models_growth_followed_is_1_where_it_has_none():
    """S6.3.1.6: of a model's growth, the years run are taken, a year it has none for is 1
    and marked not followed."""
    from moolakata.projections import engine

    ratios, followed = engine._followed([1.0, 1.5, None, 2.0], 3)
    assert ratios.tolist() == [1.0, 1.5, 1.0]
    assert followed.tolist() == [True, True, False]


def test_a_class_draws_its_mean_and_volatility_never_below_minus_100_percent():
    """S6.4: a class's yearly returns are log-normal with its expected return as their mean
    and its volatility as their spread, never a loss of more than all of it. A million draws
    at the crypto assumption (8%, 65%) land within a fraction of a point of both."""
    import numpy as np

    from moolakata.projections import engine

    drawn = engine._lognormal(np.random.default_rng(7), 0.08, 0.65, (1_000_000,))
    assert drawn.shape == (1_000_000,)
    assert drawn.mean() == pytest.approx(0.08, abs=0.003)
    assert drawn.std() == pytest.approx(0.65, abs=0.01)
    assert drawn.min() > -1


def test_a_class_with_no_volatility_returns_its_mean_exactly_and_draws_nothing():
    """S6.4: with no volatility a class returns its expected return every year, exactly, and
    takes nothing from the seeded draws, so the other classes draw as they would without it."""
    import numpy as np

    from moolakata.projections import engine

    rng = np.random.default_rng(7)
    assert engine._lognormal(rng, 0.03, 0.0, (2, 3)).tolist() == [[0.03] * 3] * 2
    assert rng.random() == np.random.default_rng(7).random()


def test_a_class_held_at_nothing_changes_nothing():
    """S6.4.2.2: a typed mix may hold a class at 0%; it grows nothing and takes nothing from the
    seeded draws, so the fan is the one without it, a class listed before the others too."""
    from moolakata.projections import engine

    def fan(weights):
        plan = engine.Plan(start=1000.0, weights=weights,
                           returns={"bonds": 0.04, "usStocks": 0.07},
                           vols={"bonds": 0.06, "usStocks": 0.16}, inflation=0.0, fees=0.0,
                           first_year=2026, years=4, runs=200, seed=7)  # fmt: skip
        return engine.run(plan).percentiles

    held = fan({"usStocks": 1.0})
    assert fan({"bonds": 0.0, "usStocks": 1.0}) == held
    assert held[50][-1] != 1000.0, "the stocks grow"


def test_the_bitcoin_following_a_model_grows_by_it_on_average_spread_by_the_crypto_volatility():
    """S6.3.1: each run's bitcoin grows each year by the model's growth on average, spread by
    the crypto volatility in proportion, never losing more than all of it. A million runs at
    the crypto assumption's 65%: a year the model doubles it, 100% on average, spread 130
    points; a year it is flat, none on average, spread 65."""
    import numpy as np

    from moolakata.projections import engine

    plan = engine.Plan(start=100.0, weights={"crypto": 1.0}, returns={"crypto": 0.08},
                       vols={"crypto": 0.65}, inflation=0.0, fees=0.0, first_year=2026,
                       years=3, crypto_path=[1.0, 2.0, 1.0])  # fmt: skip
    drawn = engine._returns(plan, np.random.default_rng(7), 1_000_000)
    assert drawn.shape == (1_000_000, 3)
    doubled, flat = drawn[:, 1], drawn[:, 2]
    assert doubled.mean() == pytest.approx(1.0, abs=0.006)
    assert doubled.std() == pytest.approx(1.3, abs=0.02)
    assert flat.mean() == pytest.approx(0.0, abs=0.003)
    assert flat.std() == pytest.approx(0.65, abs=0.01)
    assert drawn.min() > -1


def test_a_models_path_is_followed_for_the_years_run_only():
    """S6.3.1.6: a model's growth past the years a projection runs is not read, by its runs or
    by its path at expected returns."""
    from moolakata.projections import engine

    plan = engine.Plan(start=100.0, weights={"crypto": 1.0}, returns={"crypto": 0.1},
                       vols={"crypto": 0.0}, inflation=0.0, fees=0.0, first_year=2026,
                       years=2, crypto_path=[1.0, 2.0, 4.0])  # fmt: skip
    r = engine.run(plan)
    assert r.percentiles[50] == pytest.approx([100.0, 200.0])
    assert r.expected == pytest.approx([100.0, 200.0])


def test_the_expected_path_grows_each_class_by_its_expected_return():
    """S6.4, S6.3.1.6: the path at expected returns grows each class by its share times its
    expected return: the bitcoin following a model by the model's growth and the other coins by
    the crypto assumption, then by the assumption alone after the model's last price."""
    from moolakata.projections import engine

    plan = engine.Plan(start=100.0, weights={"usStocks": 0.5, "crypto": 0.5},
                       returns={"usStocks": 0.1, "crypto": 0.2},
                       vols={"usStocks": 0.16, "crypto": 0.65}, inflation=0.0, fees=0.0,
                       first_year=2026, years=3, crypto_path=[1.0, 2.0, None],
                       bitcoin_share=0.5)  # fmt: skip
    # The first year 0.5 × 10% + 0.5 × (half at the model's 100%, half at 20%): 35%; the second,
    # past the model's last price, 0.5 × 10% + 0.5 × 20%: 15%.
    assert engine.run(plan).expected == pytest.approx([100.0, 135.0, 155.25])


def test_a_runs_real_figures_are_its_nominal_ones_in_todays_dollars():
    """S6.4: a run's fan is in the dollars of each year and, beside it, in today's: each year's
    figure divided by the prices that year, inflation compounded from today. Its final
    balances are each run's last year's."""
    from moolakata.projections import engine

    plan = engine.Plan(start=100.0, weights={"cash": 1.0}, returns={"cash": 0.1},
                       vols={"cash": 0.0}, inflation=0.1, fees=0.0, first_year=2026, years=3,
                       runs=3)  # fmt: skip
    r = engine.run(plan)
    nominal = [100.0, 110.0, 121.0]
    assert r.years == [2026, 2027, 2028]
    assert {p: r.percentiles[p] for p in engine.PERCENTILES} == {
        p: pytest.approx(nominal) for p in engine.PERCENTILES
    }
    # Growing as fast as prices rise: today's dollars stay where they started.
    assert {p: r.real[p] for p in engine.PERCENTILES} == {
        p: pytest.approx([100.0, 100.0, 100.0]) for p in engine.PERCENTILES
    }
    assert r.lasted == 1.0
    assert r.at.tolist() == [pytest.approx(nominal)] * 3
    assert r.final.tolist() == pytest.approx([121.0] * 3)
    assert r.expected == pytest.approx(nominal)


def test_following_a_model_throughout_draws_from_the_seed_as_the_assumption_does():
    """S6.9: with the bitcoin all of the crypto and the model priced every year, no other coin
    is drawn by the crypto assumption, so the runs take as many draws as the assumption's would
    and the classes after the crypto draw as they do under the assumption."""
    import numpy as np

    from moolakata.projections import engine

    def left(crypto_path):
        plan = engine.Plan(start=100.0, weights={"crypto": 1.0}, returns={"crypto": 0.08},
                           vols={"crypto": 0.65}, inflation=0.0, fees=0.0, first_year=2026,
                           years=3, crypto_path=crypto_path)  # fmt: skip
        rng = np.random.default_rng(7)
        engine._returns(plan, rng, 10)
        return rng.random()

    assert left([1.0, 2.0, 2.0]) == left(None)


def _sure_cash(start: float, years: int, **fields):
    """A plan of `years` over cash that surely returns `return` (0% unless given) with no
    volatility, no inflation or fees unless given, run ten times."""
    from moolakata.projections import engine

    fields = {"inflation": 0.0, "fees": 0.0, "runs": 10, **fields}
    rate = fields.pop("return", 0.0)
    return engine.Plan(start=start, weights={"cash": 1.0}, returns={"cash": rate},
                       vols={"cash": 0.0}, first_year=2026, years=years, **fields)  # fmt: skip


def test_fees_come_off_after_each_years_growth_and_a_part_year_pays_its_part():
    """S6.4.2.1: each year the balance grows by its return, then the fees come off what it
    has grown to; a target date part-way through the last year counts that part of both."""
    from moolakata.projections import engine

    plan = _sure_cash(1000.0, 3, **{"return": 0.05}, fees=0.01, last_part=0.5)
    # 5% growth less 1%: 1,000 × 1.05 × 0.99; the last year half of each.
    assert engine.run(plan).percentiles[50] == pytest.approx(
        [1000.0, 1039.5, 1039.5 * 1.025 * 0.995]
    )


def test_a_percentage_withdrawal_takes_that_share_of_each_years_balance():
    """S6.2.1: the percentage method takes the percentage given of each year's balance."""
    from moolakata.projections import engine

    plan = _sure_cash(1000.0, 3, withdraw_from=1, withdrawal={"method": "percent", "percent": 10})
    assert engine.run(plan).percentiles[50] == pytest.approx([1000.0, 900.0, 810.0])


def test_a_fixed_withdrawal_rises_with_prices_less_other_income_from_the_year_it_starts():
    """S6.2.1: a fixed withdrawal is in today's dollars, rising with inflation; other income
    pays part of it from the year it starts, rising with inflation too unless it doesn't. At
    10% inflation: $10,000 a year, a pension of $1,000 from the first year that inflates and
    one of $500 from the second that doesn't."""
    from moolakata.projections import engine

    plan = _sure_cash(100_000.0, 4, inflation=0.1, withdraw_from=1,
                      withdrawal={"method": "fixed", "amount": 10_000},
                      income=[(1, 1000.0, True, 0.0), (2, 500.0, False, 0.0)])  # fmt: skip
    # Each year 10,000 × 1.1^t, less 1,000 × 1.1^t, less 500 from the second year.
    want = [100_000.0, 100_000 - 9900, 100_000 - 9900 - 10_390, 100_000 - 9900 - 10_390 - 11_479]
    assert engine.run(plan).percentiles[50] == pytest.approx(want)


def _school(held: float, cost: float, years: int, growth: float = 0.0):
    """Two years of school from next year at `cost` a year in today's dollars, rising by
    `growth`, over `held` in sure cash run for `years`."""
    return _sure_cash(held, years, withdraw_from=1,
                      withdrawal={"method": "costs", "amount": cost, "growth": growth,
                                  "years": 2})  # fmt: skip


def test_schools_costs_rise_by_their_inflation_from_today_until_school_ends():
    """S6.2.2: each year of school costs a year's cost in today's dollars risen by education
    inflation since today; after its last year nothing more is paid, and what is left stays."""
    from moolakata.projections import engine

    r = engine.run(_school(10_000.0, 1000.0, 4, growth=0.1))
    # 1,000 × 1.1 the first year, 1,000 × 1.1² the second, nothing after.
    assert r.percentiles[50] == pytest.approx([10_000.0, 8900.0, 7690.0, 7690.0])
    assert r.lasted == 1.0


@pytest.mark.parametrize(
    ("held", "cost", "lasted"),
    [(1000.0, 500.0, 1.0), (999.99, 500.0, 0.0), (1000.0, 600.0, 0.0)],
    ids=["to-the-cent", "a-cent-short", "the-second-year-short"],
)
def test_a_run_pays_every_year_of_school_in_full_or_has_run_out(held, cost, lasted):
    """S6.2.2: the chance is the share of runs that pay every year of school: one that pays
    the last year to the cent has, one a cent short or short of a later year after paying an
    earlier one hasn't. Either way nothing is left, never less than nothing."""
    from moolakata.projections import engine

    r = engine.run(_school(held, cost, 3))
    assert r.lasted == lasted
    assert r.percentiles[50] == pytest.approx([held, held - cost, 0.0])


@pytest.mark.parametrize(
    ("held", "lasted"),
    [
        (3000.5, 1.0),
        (2999.99, 0.0),
        (3000.0, 1.0),
    ],
    ids=["fifty-cents-left", "a-cent-short", "to-the-cent"],
)  # fmt: skip
def test_a_retirement_lasts_while_it_pays_each_years_spending_in_full(held, lasted):
    """S6.2.1: the money lasts in a run that pays every year's withdrawal in full to the
    horizon, however little is left at the end, and the last year paid to the cent as an
    education goal's is (S6.2.2); a run a cent short has run out. $1,000 a year for three
    years."""
    from moolakata.projections import engine

    plan = _sure_cash(held, 4, withdraw_from=1, withdrawal={"method": "fixed", "amount": 1000})
    assert engine.run(plan).lasted == lasted


def test_a_retirement_needing_nothing_lasts_whatever_it_holds():
    """S6.4.2.1: a run lasts while it pays each year's need in full: nothing held and the 4%
    rule's 4% of nothing to pay, or income covering all of a fixed withdrawal, it lasts in
    every run; nothing held and $1 a year to pay, in none, nor once short in its first year
    though income covers the years after."""
    from moolakata.projections import engine

    def lasted(held: float, **withdrawal) -> float:
        return engine.run(_sure_cash(held, 4, withdraw_from=1, **withdrawal)).lasted

    assert lasted(0.0, withdrawal={"method": "fourPercent"}) == 1.0
    covered = {
        "withdrawal": {"method": "fixed", "amount": 1000},
        "income": [(1, 1000.0, False, 0.0)],
    }
    assert lasted(0.0, **covered) == 1.0
    assert lasted(0.0, withdrawal={"method": "fixed", "amount": 1}) == 0.0
    late = {"withdrawal": {"method": "fixed", "amount": 1000}, "income": [(2, 1000.0, False, 0.0)]}
    assert lasted(0.0, **late) == 0.0


def test_only_the_figures_its_goal_reads_are_asked_for(jane):
    """A savings target has no contribution, age or people to give: only what its model reads
    is asked for."""
    made(make(jane, "Prjct", name="Car", goal="savings", builtOn=TYPED, inputs=GIVEN["savings"]))


SCHOOL = {"costBasis", "startAge", "schoolYears", "cost", "firstYear"}  # an education goal's own


@pytest.mark.parametrize(
    ("inputs", "field", "code", "words"),
    [
        ({"overrides": {"classes": 5}}, "overrides.classes", "input-not-group",
         msg.text("input-not-group")),
        ({"contribution": 3000}, "contribution", "input-not-group", msg.text("input-not-group")),
        ({"people": ["Jane"]}, "people.0", "input-not-group", msg.text("input-not-group")),
        ({"people": [{"personId": "Persn_gone", "retireAge": 62}]}, "people.0.personId",
         "person-required",
         msg.text("person-required")),
        # Jane, born in 1979, retires at 62 in 2041: her saving stops before it.
        ({"until": {"age": 63, "person": 0}}, "until.age", "until-too-late",
         msg.text("until-too-late")),
        ({"until": {"date": "2041-01-01"}}, "until.date", "until-too-late",
         msg.text("until-too-late")),
        # Her horizon is an age at her retirement or later: 61 is 2040.
        ({"horizonAge": 61}, "horizonAge", "input-invalid", msg.text("input-invalid")),
        # An end of saving that isn't a group is refused whole, though it names a key.
        ({"until": ["age"]}, "until", "until-invalid", msg.text("until-invalid")),
        ({"until": {"age": -1, "person": 0}}, "until.age", "input-age-invalid",
         msg.text("input-age-invalid")),
        ({"until": {"age": 121, "person": 0}}, "until.age", "input-age-invalid",
         msg.text("input-age-invalid")),
        ({"until": {"age": 55, "person": 1}}, "until.person", "person-not-of-projection",
         msg.text("person-not-of-projection")),
        ({"costBasis": "free"}, "costBasis", "input-source-invalid",
         msg.text("input-source-invalid")),
        ({"income": "Pension"}, "income", "income-too-many", msg.text("income-too-many")),
        ({"income": [PENSION] * 11}, "income", "income-too-many", msg.text("income-too-many")),
        ({"withdrawal": {"method": "lump"}}, "withdrawal.method", "input-rule-invalid",
         msg.text("input-rule-invalid")),
        ({"people": [{"name": "A"}] * 3}, "people", "people-invalid",
         msg.text("people-invalid")),
        ({"date": "2026-10-13"}, "date", "date-in-past", msg.text("date-in-past")),
        ({"date": "3000-01-01"}, "date", "date-too-far", msg.text("date-too-far")),
        # Each figure just past a bound of its own, low or high.
        ({"contribution": {"taxable": 10_000_001, "growth": 3}}, "contribution.taxable",
         "input-negative",
         msg.text("input-negative")),
        ({"contribution": {"taxable": 30000, "growth": -21}}, "contribution.growth",
         "input-growth-invalid",
         msg.text("input-growth-invalid")),
        ({"contribution": {"taxable": 30000, "growth": 51}}, "contribution.growth",
         "input-growth-invalid",
         msg.text("input-growth-invalid")),
        ({"horizonAge": 121}, "horizonAge", "input-horizon-invalid",
         msg.text("input-horizon-invalid")),
        ({"fees": 6}, "fees", "input-fees-invalid", msg.text("input-fees-invalid")),
        ({"runs": 5001}, "runs", "input-runs-invalid", msg.text("input-runs-invalid")),
        ({"people": [{"personId": "@me", "retireAge": 91}]}, "people.0.retireAge",
         "input-retire-age-invalid",
         msg.text("input-retire-age-invalid")),
        ({"people": [{"personId": "@me", "retireAge": 90.5}]}, "people.0.retireAge",
         "input-retire-age-invalid",
         msg.text("input-retire-age-invalid")),
        ({"people": [{"personId": "@me", "retireAge": 30.5}]}, "people.0.retireAge",
         "input-not-whole",
         msg.text("input-not-whole")),
        # A couple's second retirement age is asked for as the first's is.
        ({"people": [{"personId": "@me", "retireAge": 62}, {"personId": "@jim"}]},
         "people.1.retireAge", "input-required", msg.text("input-required")),
        ({"people": [{"personId": "@me", "retireAge": 62, "birthDate": "1979-01-01"}]}, "people.0",
         "input-retirement-invalid",
         msg.text("input-retirement-invalid")),
        ({"people": [{"personId": 5, "retireAge": 62}]}, "people.0.personId", "person-required",
         msg.text("person-required")),
        ({"people": [{"personId": "@me", "retireAge": 62}] * 2}, "people.1.personId",
         "person-repeated",
         msg.text("person-repeated")),
        ({"income": [{**PENSION, "person": None}]}, "income.0.person", "input-required",
         msg.text("input-required")),
        ({"income": [{**PENSION, "fromAge": 121}]}, "income.0.fromAge", "input-age-invalid",
         msg.text("input-age-invalid")),
        ({"income": [{**PENSION, "monthly": 1_000_001}]}, "income.0.monthly", "input-negative",
         msg.text("input-negative")),
        ({"income": [{**PENSION, "inflates": "no"}]}, "income.0.inflates", "input-flag-invalid",
         msg.text("input-flag-invalid")),
        ({"income": [{**PENSION, "label": 5}]}, "income.0.label", "input-text-invalid",
         msg.text("input-text-invalid")),
        ({"withdrawal": {"method": "fixed", "amount": None}}, "withdrawal.amount",
         "input-required", msg.text("input-required")),
        ({"withdrawal": {"method": "fixed", "amount": 10_000_001}}, "withdrawal.amount",
         "input-negative",
         msg.text("input-negative")),
        ({"withdrawal": {"method": "percent", "percent": 101}}, "withdrawal.percent",
         "input-percent-invalid",
         msg.text("input-percent-invalid")),
        ({"bitcoinModel": "moon"}, "bitcoinModel", "input-model-invalid",
         msg.text("input-model-invalid")),
        ({"monthly": 1_000_001}, "monthly", "input-negative", msg.text("input-negative")),
        ({"date": "2127-01-01"}, "date", "date-too-far", msg.text("date-too-far")),
        ({"startAge": 41}, "startAge", "input-start-age-invalid",
         msg.text("input-start-age-invalid")),
        ({"schoolYears": 13}, "schoolYears", "input-school-years-invalid",
         msg.text("input-school-years-invalid")),
        ({"costBasis": "typed", "cost": 1_000_001}, "cost", "input-negative",
         msg.text("input-negative")),
        ({"firstYear": 2024}, "firstYear", "input-year-invalid",
         msg.text("input-year-invalid")),
        ({"firstYear": 2127}, "firstYear", "input-year-invalid",
         msg.text("input-year-invalid")),
    ],
)  # fmt: skip
def test_each_refusal_says_why_at_its_field(jane, inputs, field, code, words):
    """R3.11: each input refused at its field, with its code and words, sent with the goal
    type that reads it."""
    if inputs.keys() & SCHOOL:
        me = {"kind": "person", "id": jane.get("/ui/api/profile").json()["personId"]}
        r = make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
                 inputs={"beneficiary": me, **SCHOOLING, **SPENT, **inputs})  # fmt: skip
    elif inputs.keys() & {"date", "monthly"}:
        r = make(jane, "Prjct", name="Car", goal="savings", builtOn=TYPED,
                 inputs={**SAVING, **inputs})  # fmt: skip
    else:
        r = _retire(jane, **inputs)
    assert r.status_code == 422, r.text
    got = [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]
    assert got == [(f"inputs.{field}", code, words)]


def test_each_override_past_its_bounds_is_refused_at_its_field_saying_its_bounds(jane):
    """S6.3, R3.11: a projection's own figures are checked as the assumptions' are, each one
    refused at its field with its bounds' words, just past a bound too; a class MoolaKata has
    none of is refused and the classes after it are still checked."""
    overrides = {
        "inflation": 20.5,
        "taxes": 5,
        "classes": {
            "gold": {"return": 5},
            "usStocks": {"return": -50.5, "volatility": 200.5, "growth": 1},
            "bonds": {"return": 100.5},
        },
    }
    r = _retire(jane, overrides=overrides)
    assert r.status_code == 422, r.text
    at = "inputs.overrides"
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (f"{at}.inflation", "input-rate-invalid", msg.text("input-rate-invalid")),
        (f"{at}.taxes", "input-unknown", msg.text("input-unknown")),
        (f"{at}.classes.gold", "class-unknown", msg.text("class-unknown")),
        (f"inputs.{US}.return", "input-return-invalid", msg.text("input-return-invalid")),
        (f"inputs.{US}.volatility", "input-volatility-invalid",
         msg.text("input-volatility-invalid")),
        (f"inputs.{US}.growth", "figure-unknown", msg.text("figure-unknown")),
        (f"{at}.classes.bonds.return", "input-return-invalid", msg.text("input-return-invalid")),
    ]  # fmt: skip


def test_each_override_on_its_bounds_is_taken(jane):
    """S6.3: an override's bounds are its own: no inflation, a return of −50% or 100%, a
    volatility of none or 200%."""
    low = {"inflation": 0, "classes": {"usStocks": {"return": -50, "volatility": 0}}}
    high = {"inflation": 20, "classes": {"bonds": {"return": 100, "volatility": 200}}}
    for overrides in (low, high):
        made(_retire(jane, overrides=overrides))


@pytest.mark.parametrize(
    ("goal", "inputs"),
    [
        # Retiring at 30, run to 60, the fewest runs, ten incomes each from birth of nothing,
        # and none of it withdrawn.
        ("retirement", {"people": [{"personId": "@me", "retireAge": 30}], "horizonAge": 60,
                        "runs": 100, "income": [{**PENSION, "fromAge": 0, "monthly": 0}] * 10,
                        "withdrawal": {"method": "percent", "percent": 0}}),
        ("savings", {**SAVING, "target": 0}),
        ("education", {"firstYear": 2031, **SPENT, "startAge": 3, "schoolYears": 1,
                       "costBasis": "private"}),
        ("education", {"firstYear": 2031, **SPENT, "costBasis": "typed", "cost": 0}),
    ],
    ids=["retirement", "savings", "education-private", "education-typed"],
)  # fmt: skip
def test_each_figure_on_its_bounds_is_taken(jane, goal, inputs):
    """S6.2, R3.11: a figure's bounds are its own and on them it is taken: a retirement age of
    30, an age run to of 60, 100 runs, ten sources of income, an income from age 0 of nothing,
    a withdrawal of 0%; a target of nothing; school from age 3, for a year, at no cost typed or
    a private college's."""
    if goal == "retirement":
        r = _retire(jane, **inputs)
    else:
        if goal == "education":
            me = jane.get("/ui/api/profile").json()["personId"]
            inputs = {"beneficiary": {"kind": "person", "id": me}, **SCHOOLING, **inputs}
        r = make(jane, "Prjct", name="Goal", goal=goal, builtOn=_typed(goal), inputs=inputs)
    made(r)


def test_people_that_arent_a_list_are_refused_at_people_never_a_server_error(jane):
    """S6.2.1, R3.11: who retires is a list, of one person or a couple: text in its place is
    refused at it, never read a character at a time into a server error."""
    r = _retire(jane, people="Jo")
    assert r.status_code == 422, r.text
    got = [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]
    assert ("inputs.people", "people-invalid", msg.text("people-invalid")) in got


@pytest.mark.parametrize("people", ["Jo", {"a": 1}], ids=["text", "group"])
def test_people_that_arent_a_list_are_refused_whole_at_people(jane, people):
    """S6.2.1, R3.11: people that aren't a list are refused whole at their field, once, as a
    contribution that isn't a group is: nothing in them is read."""
    r = _retire(jane, people=people)
    assert r.status_code == 422, r.text
    got = [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]
    assert got == [("inputs.people", "people-invalid", msg.text("people-invalid"))]


EXTRA = ("field-not-of-kind", msg.text("field-not-of-kind"))


@pytest.mark.parametrize(
    ("goal", "built", "inputs", "field"),
    [
        ("savings", {**TYPED, "ids": ["Acct_x"]}, {}, "builtOn.ids"),
        ("savings", {**TYPED, "id": "Portf_x"}, {}, "builtOn.id"),
        ("retirement", TYPED_RET, {"until": {"date": "2030-01-01", "person": 0}},
         "inputs.until.person"),
        ("savings", TYPED, {"until": {"date": "2027-01-01", "personId": "@me"}},
         "inputs.until.personId"),
        ("retirement", TYPED_RET, {"withdrawal": {"method": "fourPercent", "amount": 1}},
         "inputs.withdrawal.amount"),
        ("retirement", TYPED_RET, {"withdrawal": {"method": "fixed", "amount": 1, "percent": 4}},
         "inputs.withdrawal.percent"),
        ("retirement", TYPED_RET, {"withdrawal": {"method": "percent", "percent": 4, "amount": 1}},
         "inputs.withdrawal.amount"),
        ("education", TYPED, {"costBasis": "public", "cost": 100}, "inputs.cost"),
        ("education", TYPED, {"costBasis": "private", "cost": 100}, "inputs.cost"),
    ],
    ids=["typed-ids", "typed-portfolio", "date-person", "date-personId", "4%-amount",
         "fixed-percent", "percent-amount", "public-cost", "private-cost"],
)  # fmt: skip
def test_a_field_its_kind_doesnt_have_is_refused_at_it(jane, goal, built, inputs, field):
    """R3.11 (GH #755): a save sending a field its chosen kind doesn't have is refused at that
    field, never taken and kept unread: a typed amount names no accounts or portfolio, an end
    of saving on a date names no one, a rule of withdrawal reads only its own figure, a
    shipped average no typed cost. Once refused, nothing is saved."""
    if goal == "retirement":
        r = _retire(jane, built, **inputs)
    else:
        me = jane.get("/ui/api/profile").json()["personId"]
        given = (
            {"beneficiary": {"kind": "person", "id": me}, **SCHOOLING, **SPENT}
            if goal == "education"
            else SAVING
        )
        r = make(jane, "Prjct", name="Kind", goal=goal, builtOn=built,
                 inputs=_named(jane, {**given, **inputs}))  # fmt: skip
    assert r.status_code == 422, r.text
    got = [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]
    assert got == [(field, *EXTRA)]
    assert jane.get("/ui/api/projections").json()["items"] == []


def test_a_projection_not_there_is_not_found_and_only_its_owner_turns_it_off(server, jane):
    """S6.7: one not shared, or not there, is not found; making it a scenario again is its
    owner's, and drops its baseline."""
    from edits import share

    gone = (404, "resource-not-found", msg.text("resource-not-found"))
    r = jane.get(f"/ui/api/projections/{new_id('Prjct')}")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == gone
    p = made(_retire(jane))
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    john = make_user(server, "john")
    johns = sign_in(server, "john")
    # One there but not shared with them is not found either, never told apart (S13.8.4).
    r = johns.get(f"/ui/api/projections/{p['id']}")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == gone
    assert share(jane, "projection", p["id"], users={john.id: "write"}).status_code == 200
    r = johns.post(f"/ui/api/projections/{p['id']}/deactivate")
    owner_only = msg.text("projection-owner-only")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
        403,
        "projection-owner-only",
        owner_only,
    )
    assert jane.post(f"/ui/api/projections/{p['id']}/deactivate").status_code == 204
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert (got["active"], got["baselineAt"], got["tracking"]) == (False, None, None)


def test_a_projection_not_shared_is_not_found_whatever_the_session_shows(server, jane):
    """S13.8.4: reading a projection refuses one not shared with the caller by their own
    permissions, a second guard behind the session's scoping: a session that sees every row
    still answers not found."""
    from moolakata.errors import Problem
    from moolakata.ui.projections import _get

    p = made(_retire(jane))
    john = make_user(server, "john")
    with server.db.read(unscoped="test") as s, pytest.raises(Problem) as e:
        _get(s, john.id, p["id"])
    assert (e.value.status, e.value.code, e.value.detail) == (
        404,
        "resource-not-found",
        msg.text("resource-not-found"),
    )


def test_a_projections_row_says_what_its_page_says_and_who_has_it(server, jane):
    """S6.8, S10.6: a projection's row in the list says what its own page says (what it is
    built on as its owner names it, its headline, its status) and names its owner; its owner
    is told how many people have it, one it is shared with who can't share it on, none."""
    from edits import share
    from test_accounts import add, new_account

    acct = new_account(jane, name="Nest egg", type="savings")
    add(jane, acct["id"], "1000.00", "2026-10-01")
    p = _saving(jane, "House", {"kind": "accounts", "ids": [acct["id"]]})
    assert jane.post(f"/ui/api/projections/{p['id']}/activate").status_code == 200
    john, mary = make_user(server, "john"), make_user(server, "mary")
    users = {john.id: "read", mary.id: "read"}
    assert share(jane, "projection", p["id"], users=users).status_code == 200
    own = jane.get(f"/ui/api/projections/{p['id']}").json()
    (row,) = jane.get("/ui/api/projections").json()["items"]
    assert row["builtOnLabel"] == own["builtOnLabel"] == "Nest egg"
    assert row["headline"] == own["headline"]
    assert row["status"] == own["tracking"]["status"] == "on track"
    assert (row["ownerName"], row["sharedWith"]) == ("Jane", 2)
    (theirs,) = sign_in(server, "john").get("/ui/api/projections").json()["items"]
    assert (theirs["ownerName"], theirs["sharedWith"]) == ("Jane", 0)


def _owner_made_inactive(server, jane) -> tuple[dict, object]:
    """Jane's retirement shared with John at Read, then Jane made inactive by an admin: the
    projection and John signed in."""
    from edits import share

    p = made(_retire(jane))
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    make_user(server, "root", admin=True)
    admin = sign_in(server, "root")
    owner = next(u for u in admin.get("/ui/api/users").json()["items"] if u["username"] == "jane")
    saved(change(admin, "User", owner, active=False))
    return p, sign_in(server, "john")


def test_a_projection_of_an_owner_made_inactive_stays_shared(server, jane):
    """S10.1.7: what an owner made inactive shared stays shared: one it is shared with still
    lists it and reads it, though the household no longer reads its owner."""
    p, johns = _owner_made_inactive(server, jane)
    r = johns.get("/ui/api/projections")
    assert r.status_code == 200, r.text
    assert [(x["id"], x["name"]) for x in r.json()["items"]] == [(p["id"], "Retire")]
    assert johns.get(f"/ui/api/projections/{p['id']}").status_code == 200


@pytest.mark.xfail(
    strict=True,
    reason="mutation bug: an owner made inactive is named '' in a projection's row (GH #624)",
)
def test_a_projection_of_an_owner_made_inactive_is_still_named_as_theirs(server, jane):
    """S10.1.7: one it is shared with reads it named as its owner's, by the owner's name, as an
    account of an owner made inactive is."""
    p, johns = _owner_made_inactive(server, jane)
    (row,) = johns.get("/ui/api/projections").json()["items"]
    assert row["ownerName"] == johns.get(f"/ui/api/projections/{p['id']}").json()["ownerName"]
    assert row["ownerName"] == "Jane"


def test_a_save_that_changes_nothing_records_nothing(server, jane):
    """An update of no field leaves no activity entry of a change."""
    p = made(_retire(jane))
    saved(change(jane, "Prjct", p, name=p["name"]))
    entries = jane.get("/ui/api/activity").json()["items"]
    assert [e["kind"] for e in entries if e["kind"].startswith("projection.")] == [
        "projection.created"
    ]


def test_the_plans_card_shows_active_plans_and_those_shared_and_asked_for(server, jane):
    """S6.8.1, S6.8.3: a scenario isn't a plan; one shared with a user shows on their
    Dashboard only once they ask for it."""
    from edits import share

    made(_retire(jane))
    active = made(_retire(jane, people=[{"personId": "@jim", "retireAge": 65}]))
    assert jane.post(f"/ui/api/projections/{active['id']}/activate").status_code == 200
    plans = jane.get("/ui/api/dashboard/plans").json()["items"]
    assert [p["id"] for p in plans] == [active["id"]]
    john = make_user(server, "john")
    assert share(jane, "projection", active["id"], users={john.id: "read"}).status_code == 200
    johns = sign_in(server, "john")
    assert johns.get("/ui/api/dashboard/plans").json()["items"] == []
    me = johns.get("/ui/api/profile").json()
    assert change(johns, "User", me, shownProjectionIds=[active["id"]]).status_code == 200
    (theirs,) = johns.get("/ui/api/dashboard/plans").json()["items"]
    assert theirs["sharedBy"] == jane.get("/ui/api/profile").json()["displayName"]


def _prepared(server, p: dict):
    """The model's plan `prepare` makes of a saved projection, as its owner reads it, and the
    inputs it was made from as they are stored."""
    from moolakata import projections
    from moolakata.store.entities.projections import Projection

    with server.db.read(unscoped="test") as s:
        row = s.get(Projection, p["id"])
        return projections.prepare(s, row, row.ownerId), json.loads(row.inputs)


def _my_assumptions(c, **figures):
    """The signed-in user's default set: its figures with `figures` in place (S6.3): made the
    first time, changed after."""
    current = default_set(c)
    mine = {**current["figures"], **figures}
    if current["id"]:
        saved(change(c, "Asmpt", current, figures=mine))
        return
    fields = {"name": "My assumptions", "isDefault": True, "figures": mine}
    op = {"op": "create", "entity": "Asmpt", "id": new_id("Asmpt"), "fields": fields}
    saved(c.post("/ui/api/save", json={"ops": [op]}))


def test_a_couples_retirement_plan_is_read_from_its_people_and_inputs(server, jane):
    """S6.2.1, S6.4, S6.1.2, S6.3: a retirement runs to the youngest's horizon age; its
    contributions, rising by their growth, stop the year before the last of a couple retires,
    or earlier at the age of the one named; each income starts at its person's age (at once
    when reached), twelve months a year, inflating or not as said; no withdrawal given is
    the 4% rule; the owner's assumptions, the fees and the runs as given, and a seed fixed by
    the projection, its inputs and its start, so the same projection draws the same fan."""
    from moolakata.projections import engine

    classes = default_set(jane)["figures"]["classes"]
    classes["usStocks"] = {"return": 7.5, "volatility": 18}
    _my_assumptions(jane, inflation=3, classes=classes)
    p = made(_retire(jane, people=[{"personId": "@me", "retireAge": 62},
                                   {"personId": "@jim", "retireAge": 60}],
                     until={"age": 55, "person": 1},
                     income=[{"label": "Pension", "person": 1, "fromAge": 70, "monthly": 1000,
                              "inflates": False, "taxed": 100},
                             {"label": "Rent", "person": 0, "fromAge": 40, "monthly": 250.5,
                              "inflates": True, "taxed": 50}],
                     runs=200))  # fmt: skip
    prep, inputs = _prepared(server, p)
    plan = dict(prep.plan.__dict__)
    held = plan.pop("buckets")
    # Typed all taxable, with no gain yet; Jane and Jim reach their RMD age (75) in 2054 and
    # 2055 (S6.5.3), the tax rates the shipped ones (S6.5.2).
    assert (held.taxable, held.basis, held.deferred, held.free) == (500000.0, 500000.0,
                                                                  [0.0, 0.0], 0.0)  # fmt: skip
    assert (held.order, held.income_rate, held.gains_rate) == (engine.BUCKETS, 0.22, 0.15)
    assert [p.index(next(x for x in p if x)) for p in held.periods] == [2054 - 2026, 2055 - 2026]
    assert plan == {
        "start": 500000.0,
        "weights": {"usStocks": 0.6, "bonds": 0.4},
        "returns": {"usStocks": 0.075, "intlStocks": 0.065, "bonds": 0.04, "cash": 0.03,
                    "crypto": 0.08, "realEstate": 0.05, "metals": 0.04},
        "vols": {"usStocks": 0.18, "intlStocks": 0.17, "bonds": 0.06, "cash": 0.01,
                 "crypto": 0.65, "realEstate": 0.12, "metals": 0.15},
        "inflation": 0.03,
        "fees": pytest.approx(0.001, abs=1e-15),
        "first_year": 2026,
        # Jim, born 1980, is the youngest: to 95 is 2075, 50 years from this one.
        "years": 50,
        "contribution": 30000.0,
        "contribution_growth": 0.03,
        # Jim is 55 in 2035: saving the 8 years before; Jane retires last, in 2041.
        "contribute_years": 8,
        "contribute_part": 1.0,
        "last_part": 1.0,
        "withdraw_from": 15,
        "withdrawal": {"method": "fourPercent"},
        # Jim's pension at 70 (2050), not inflating; Jane's rent, at 40 long since, at once.
        "income": [(24, 12000.0, False, 1.0), (1, 3006.0, True, 0.5)],
        "crypto_path": None,
        "bitcoin_share": 0.0,  # no crypto: nothing for a model to drive
        "runs": 200,
        "seed": engine.seed_of(p["id"], inputs, str(prep.base.value)),
        "glide": [],  # no Mix over Time: its mix holds for the whole run (S6.4.3)
        "past": None,  # drawn from its assumptions, the shipped set's draw (S6.4.2.5)
    }  # fmt: skip
    assert [x["birthDate"].year for x in prep.people] == [1979, 1980]
    assert (prep.retire_index, prep.target_index, prep.model) == (15, None, "assumption")
    assert (prep.start_part, prep.btc_now) == (1.0, None)


@pytest.mark.parametrize(
    ("born", "horizon", "retire_index", "saving", "years"),
    [
        (1940, 62, 1, 0, 2),  # retired long since, past the horizon: this year and the next
        (1966, 95, 2, 1, 36),  # retiring in 2028: saving this year only
        (1979, 95, 15, 14, 49),
    ],
)
def test_a_retirement_saves_until_the_year_before_it_and_runs_two_years_at_least(
    server, jane, born, horizon, retire_index, saving, years
):
    """S6.2.1, S6.4: withdrawals start the year the household retires, next year at the
    earliest, and contributions stop the year before, none once retired; a projection runs
    at least this year and the next, however near its horizon."""
    who = made(make(jane, "Persn", name="Ada", sex="female", birthDate=f"{born}-01-01"))["id"]
    p = made(_retire(jane, people=[{"personId": who, "retireAge": 62}], horizonAge=horizon,
                     income=[], runs=100))  # fmt: skip
    plan = _prepared(server, p)[0].plan
    assert (plan.withdraw_from, plan.contribute_years, plan.years) == (retire_index, saving, years)


def test_a_retirement_saving_until_a_date_reads_no_ones_age(server, jane):
    """S6.1.2: an end of saving on a date is that date's, part of its year counting; it names
    no one (a person beside it is refused, `test_a_field_its_kind_doesnt_have_is_refused_at_it`)."""
    p = made(_retire(jane, until={"date": "2030-01-01"}, runs=100))
    plan = _prepared(server, p)[0].plan
    span = (dt.date(2030, 1, 1) - T0.date()).days / 365.25
    assert plan.contribute_years == 4
    assert plan.contribute_part == pytest.approx(span - 3, abs=1e-12)


def test_an_education_plan_pays_schools_costs_from_its_start(server, jane):
    """S6.2.2, S6.3: an education goal saves to school's start, then pays each year's cost,
    rising by the owner's education inflation, for its years; it has no income, and nothing
    else is withdrawn."""
    _my_assumptions(jane, educationInflation=6)
    who = {"kind": "person", "id": jane.get("/ui/api/profile").json()["personId"]}
    p = made(make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
                  inputs={"beneficiary": who, "firstYear": 2031, "startAge": 18,
                          "schoolYears": 4, "costBasis": "typed", "cost": 20000,
                          "monthly": 100, "fees": 0.1,
                          "runs": 100}))  # fmt: skip
    prep, _ = _prepared(server, p)
    plan = prep.plan
    # Sep 1, 2031 is 4 years and a part from Oct 13, 2026: school starts in its fifth year.
    assert (prep.target_index, prep.retire_index, plan.withdraw_from) == (5, 5, 5)
    assert plan.withdrawal == {"method": "costs", "amount": 20000, "growth": 0.06, "years": 4}
    assert (plan.income, plan.contribution, plan.last_part, plan.years) == ([], 1200.0, 1.0, 9)


def test_a_savings_target_a_day_away_counts_that_day_of_its_year(server, jane):
    """S6.4.2.1: a target date tomorrow is a day's part of the projection's first year, saved
    at twelve months' saving a year; a savings target names no people, withdraws nothing and
    has no income."""
    cash = {"kind": "typed", "amount": 1000, "allocation": {"cash": 100}}
    p = made(make(jane, "Prjct", name="Car", goal="savings", builtOn=cash,
                  inputs={"target": 2000, "date": "2026-10-14", "monthly": 100, "fees": 0.1,
                          "runs": 100}))  # fmt: skip
    prep, _ = _prepared(server, p)
    plan = prep.plan
    assert (prep.target_index, plan.years, plan.contribute_years) == (1, 2, 1)
    assert plan.last_part == 1 / 365.25
    assert plan.contribute_part == pytest.approx(1.0, abs=1e-12), "the whole of that day saved"
    assert (plan.contribution, plan.withdraw_from, plan.withdrawal, plan.income) == (
        1200.0, None, {}, []
    )  # fmt: skip
    assert (prep.people, prep.start_part, prep.retire_index) == ([], 1.0, None)


@pytest.mark.parametrize(
    ("model", "allocation", "amount", "follows"),
    [
        ("ark", {"crypto": 100}, 1, True),  # a dollar of bitcoin is bitcoin to follow
        ("powerLaw", {"crypto": 50, "cash": 50}, 1000, True),
        ("ark", {"cash": 100}, 1000, False),  # no bitcoin: nothing to follow
        ("assumption", {"crypto": 100}, 1000, False),  # the crypto row grows it
    ],
)
def test_a_bitcoin_model_draws_a_path_only_for_bitcoin_held(
    server, jane, closes, model, allocation, amount, follows
):
    """S6.3.1, S6.3.1.5: a bitcoin model other than your assumption sets the bitcoin's growth
    from today's price; with no bitcoin held there is nothing for it to drive."""
    _bitcoin(server)
    built = {"kind": "typed", "amount": amount, "allocation": allocation}
    p = made(make(jane, "Prjct", name="Stack", goal="savings", builtOn=built,
                  inputs={"target": 1, "date": "2028-12-31", "monthly": 0, "fees": 0.1,
                          "bitcoinModel": model, "runs": 100}))  # fmt: skip
    prep, _ = _prepared(server, p)
    assert prep.btc_now == 100000.0
    assert (prep.plan.crypto_path is not None) == follows
    if follows:
        assert prep.plan.crypto_path[0] == 1.0 and len(prep.plan.crypto_path) == prep.plan.years


@pytest.mark.parametrize("key", ["person", "fromAge", "monthly", "inflates", "taxed"])
def test_an_income_missing_whose_it_is_its_age_its_amount_or_its_rise_is_refused(jane, key):
    """S6.2.1, R3.11: each income is whose it is, the age it starts at, its amount a month and
    whether it rises with inflation, each given: one left out is refused at its field, as a
    blank one is, never read as a default (rising with inflation among them)."""
    income = {k: v for k, v in RETIRE["income"][0].items() if k != key}
    refused(_retire(jane, income=[income]), f"inputs.income.0.{key}", "input-required")


@pytest.mark.parametrize(
    ("withdrawal", "field"),
    [({"amount": 70000}, "withdrawal.method"), ({"method": "percent"}, "withdrawal.percent")],
    ids=["rule", "percent"],
)
def test_a_withdrawal_missing_its_rule_or_its_percent_is_refused(jane, withdrawal, field):
    """S6.2.1, R3.11: a withdrawal given is its rule and, for a percentage, its percent: one
    left out is refused at its field, as a blank one is, never read as the 4% rule or as 4%.
    No withdrawal at all is the 4% rule."""
    refused(_retire(jane, withdrawal=withdrawal), f"inputs.{field}", "input-required")


# ---------- what `compute` sends (S6.2, S6.9)


def test_an_unready_projection_is_still_named_by_what_it_is_built_on(jane):
    """S6.1, S6.2.1: while it can't be worked out it still names what it is built on, as its
    owner names it: their account's name."""
    from test_accounts import add, new_account

    acct = new_account(jane, name="Nest egg", type="savings")
    add(jane, acct["id"], "1000.00", "2026-10-01")
    p = made(_retire(jane, {"kind": "accounts", "ids": [acct["id"]]},
                     people=[{"personId": "@jim", "retireAge": 62}]))  # fmt: skip
    jim = jane.get(f"/ui/api/persons/{p['inputs']['people'][0]['personId']}").json()
    saved(change(jane, "Persn", jim, birthDate=None))
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    assert got["result"]["answer"] is None and got["result"]["unready"]
    assert got["builtOnLabel"] == got["result"]["builtOnLabel"] == "Nest egg"


def test_one_shared_a_projection_is_named_only_the_left_out_accounts_shared_with_them(server, jane):
    """S6.1, S6.4.2.2: what a projection leaves out is named, with its value, to its owner
    whole, and to one it is shared with only where they can see the account."""
    from edits import share, terms
    from test_accounts import add, new_account
    from test_assets import item

    cash = new_account(jane, name="Savings", type="savings")
    add(jane, cash["id"], "1000.00", "2026-10-01")
    home = new_account(jane, name="Home", type="real-estate")
    item(jane, home["id"], name="House", costBasis="300000")
    loan = new_account(jane, name="Car loan", type="auto-loan")
    saved(terms(jane, loan["id"], principal="20000", startDate="2026-01-01", termMonths=60,
                rate="6"))  # fmt: skip
    p = _saving(jane, "House", {"kind": "accounts", "ids": [cash["id"], home["id"], loan["id"]]})
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    assert share(jane, "account", home["id"], users={john.id: "read"}).status_code == 200
    mine = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]["leftOut"]
    house = {"name": "House", "value": Decimal("300000.00")}
    assert [x["name"] for x in mine] == ["House", "Car loan"] and mine[0] == house
    johns = sign_in(server, "john").get(f"/ui/api/projections/{p['id']}").json()
    assert johns["result"]["leftOut"] == [house]


def test_a_savings_answer_counts_a_target_met_exactly_as_reached(server, jane):
    """S6.2.3, S6.9: a savings target's answer, whole: the chance of reaching it by the date,
    a balance exactly at the target reaching it; the target, its date, the median by then, the
    monthly saving and what would reach it. The fan goes out by percentile, nominal and real,
    with the runs it drew and the seed that fixes it."""
    still = {"overrides": {"classes": {"cash": {"return": 0, "volatility": 0}}}}
    built = {"kind": "typed", "amount": 1000, "allocation": {"cash": 100}}
    inputs = {"target": 1000, "date": "2029-06-30", "monthly": 0, "fees": 0, "runs": 100}
    p = made(make(jane, "Prjct", name="Car", goal="savings", builtOn=built,
                  inputs={**inputs, **still}))  # fmt: skip
    res = p["result"]
    k = Decimal("1000.00")
    assert res["answer"] == {"kind": "savings", "chance": 1.0, "target": k,
                             "date": "2029-06-30", "atTarget": k, "monthly": Decimal("0.00"),
                             "neededMonthly": Decimal("0.00")}  # fmt: skip
    assert list(res["real"]) == list(res["percentiles"]) == ["10", "25", "50", "75", "90"]
    prep, _ = _prepared(server, p)
    assert (res["runs"], res["seed"]) == (100, prep.plan.seed)


def test_a_savings_target_of_nothing_is_certain(jane):
    """S6.2.3: a target of nothing is reached whatever the runs, with nothing more to save."""
    p = made(make(jane, "Prjct", name="Nothing", goal="savings", builtOn=TYPED,
                  inputs={"target": 0, "date": "2029-06-30", **SPENT}))  # fmt: skip
    a = p["result"]["answer"]
    assert (a["chance"], a["neededMonthly"]) == (1.0, Decimal("0.00"))


@pytest.mark.parametrize("model", ["saylor", "ark"])
def test_a_model_with_cases_draws_its_bear_base_and_bull(server, jane, closes, model):
    """S6.3.1.4: Saylor's and ARK's models give bear, base and bull cases: a projection
    following one draws the three paths."""
    _bitcoin(server)
    assert set(_stack(jane, model)["result"]["scenarios"]) == {"bear", "base", "bull"}


def test_a_horizon_at_retirement_is_taken(jane):
    """S6.2.1: a horizon is an age at the household's retirement or later: at it, the fan
    ends the year it retires, and the balance at retirement is its last median."""
    res = made(_retire(jane, horizonAge=62))["result"]  # born 1979: 2041, retiring 2041
    assert res["years"][-1] == 2041 and res["answer"]["retireYear"] == 2041
    assert res["answer"]["atRetirement"] == res["percentiles"]["50"][-1]


def test_a_retirement_past_its_horizon_gives_the_median_at_the_horizon(jane):
    """S6.2.1, S10.10: the answer's balance at retirement is the median the year the household
    retires. Its people's birth dates are read live, so a horizon at retirement when saved may
    fall before it once one changes: the fan then ends first, and that is its last median."""
    kid = made(make(jane, "Persn", name="Kid Doe", sex="female", birthDate="2009-01-01"))
    # Jane, born 1979, retires at 90 in 2069; the youngest, born 2009, is 60 in 2069.
    p = made(_retire(jane, people=[{"personId": "@me", "retireAge": 90},
                                   {"personId": kid["id"], "retireAge": 60}],
                     horizonAge=60))  # fmt: skip
    assert p["result"]["years"][-1] == 2069
    saved(change(jane, "Persn", kid, birthDate="1989-01-01"))  # 60 in 2049
    res = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert res["years"][-1] == 2049 and res["answer"]["retireYear"] == 2069
    assert res["answer"]["atRetirement"] == res["percentiles"]["50"][-1]
    assert res["percentiles"]["50"][-1] != res["percentiles"]["50"][-2]


def test_a_figure_however_large_goes_out_to_the_cent():
    """S6.9: a path may run past Decimal's usual 28 places: every whole dollar a float holds
    is kept, to the cent."""
    import sys

    from moolakata.projections import _cents

    big = sys.float_info.max
    assert _cents(big) == Decimal(repr(big)) and _cents(1e30) == Decimal(10**30)
    assert str(_cents(1e30)).endswith(".00")


# ---------- an education plan's school (S6.2.2)


@pytest.mark.parametrize(
    ("given", "school"),
    [
        # No first year given: the beneficiary's birth date and the age school starts give it.
        ({"startAge": 20, "schoolYears": 1, "costBasis": "public"},
         {"firstYear": 2038, "years": 1, "cost": 27100.0, "basis": "public"}),
        ({"startAge": 18, "firstYear": 2031, "schoolYears": 4, "costBasis": "private"},
         {"firstYear": 2031, "years": 4, "cost": 60300.0, "basis": "private"}),
        ({"startAge": 18, "schoolYears": 6, "costBasis": "typed", "cost": 23456.5},
         {"firstYear": 2036, "years": 6, "cost": 23456.5, "basis": "typed"}),
    ],
    ids=["public", "private", "typed"],
)  # fmt: skip
def test_an_education_plan_pays_for_its_years_of_school_at_their_cost(server, jane, given, school):
    """S6.2.2: the beneficiary's birth date gives the first year of school, unless one is
    given; the years of school are as set, one at least; a year's cost in today's dollars is
    typed, or the shipped average for public or private colleges of the year asked."""
    from moolakata.projections import education_school

    lisa = made(make(jane, "Persn", name="Lisa Doe", sex="female", birthDate="2018-01-01"))
    inputs = {"beneficiary": {"kind": "person", "id": lisa["id"]}, **given}
    with server.db.read(unscoped="test") as s:
        got = education_school(s, inputs, 2026)
    assert got == {"name": "Lisa Doe", "birthDate": dt.date(2018, 1, 1), **school}


@pytest.mark.parametrize("cost", [BLANK, None], ids=["missing", "null"])
def test_a_typed_cost_per_year_left_out_or_blank_is_refused(jane, cost):
    """S6.2.2, R3.11: a cost per year typed is given: one left out or blank is refused at its
    field, never read as nothing a year, every year of school paid for already."""
    who = {"kind": "person", "id": jane.get("/ui/api/profile").json()["personId"]}
    inputs = {"beneficiary": who, **SCHOOLING, "firstYear": 2031, "costBasis": "typed", **SPENT}
    if cost is not BLANK:
        inputs["cost"] = cost
    refused(make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
                 inputs=inputs), "inputs.cost", "input-required")  # fmt: skip


def test_a_beneficiary_with_no_birth_year_needs_a_first_year_of_school(jane):
    """S6.2.2, R3.11: the first year of school is given, or the beneficiary's birth date gives
    it: with neither it is refused at who it is for, naming them, never read from a stand-in;
    their birth date cleared once saved, it says so in place of its figures."""
    kid = made(make(jane, "Persn", name="Kid Doe", sex="female"))
    inputs = {"beneficiary": {"kind": "person", "id": kid["id"]}, **SCHOOLING, **SPENT}
    r = make(jane, "Prjct", name="College", goal="education", builtOn=TYPED, inputs=inputs)
    words = msg.text("birth-date-unset", {"name": "Kid Doe", "where": "people"})
    assert r.status_code == 422, r.text
    got = [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]
    assert got == [("inputs.beneficiary", "birth-date-unset", words)]
    made(make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
              inputs={**inputs, "firstYear": 2040}))  # fmt: skip
    kid = saved(change(jane, "Persn", kid, birthDate="2020-01-01"))
    p = made(make(jane, "Prjct", name="College", goal="education", builtOn=TYPED, inputs=inputs))
    assert p["result"]["answer"]["firstYear"] == 2038
    saved(change(jane, "Persn", kid, birthDate=None))
    got = jane.get(f"/ui/api/projections/{p['id']}").json()
    unset = {"field": "inputs.beneficiary", "code": "birth-date-unset",
             "values": {"name": "Kid Doe", "where": "people"}, "message": words}  # fmt: skip
    assert bare(got["result"]["unready"]) == [unset]
    # Away from its field, the headline says it as it is: an action's words, of no subject.
    assert (got["result"]["answer"], got["headline"]) == (None, words)


def _college(c, cost: float, held: float = 1000, **inputs) -> dict:
    """An education plan for the signed-in user's own person, two years of school from 2028 at
    a typed cost, over `held` ($1,000) in cash growing a sure 5% a year (no volatility), at 1%
    fees, saving nothing more; the owner's education inflation 0, so each year costs the same."""
    _my_assumptions(c, educationInflation=0)
    who = {"kind": "person", "id": c.get("/ui/api/profile").json()["personId"]}
    cash = {"kind": "typed", "amount": held, "allocation": {"cash": 100}}
    sure = {"overrides": {"classes": {"cash": {"return": 5, "volatility": 0}}}}
    return made(make(c, "Prjct", name="College", goal="education", builtOn=cash,
                     inputs={"beneficiary": who, "firstYear": 2028, "startAge": 18,
                             "schoolYears": 2, "costBasis": "typed", "cost": cost,
                             "monthly": 0, "fees": 1, "runs": 100, **sure,
                             **inputs}))  # fmt: skip


def test_an_education_answer_weighs_schools_costs_against_the_balance_at_its_start(jane):
    """S6.2.2: the years of school are worth, when school starts, each year's cost discounted
    a year at a time by the mix's expected return less its fees; the median balance that day
    against it is the percentage funded; the chance is the share of runs that pay every year,
    and the monthly saving that would fund it fully is above nothing."""
    p = _college(jane, 10000)
    a = p["result"]["answer"]
    name = jane.get("/ui/api/profile").json()["displayName"]
    # At 4% a year (5% less 1%): 10,000 / 1.04 + 10,000 / 1.04².
    needed = Decimal("18860.95")
    k = Decimal("10000.00")
    assert {x: v for x, v in a.items() if x not in ("atStart", "funded", "neededMonthly")} == {
        "kind": "education", "name": name, "firstYear": 2028, "years": 2, "costToday": k,
        "costBasis": "typed", "costs": [k, k], "needed": needed, "chance": 0.0,
        "monthly": Decimal("0.00"),
    }  # fmt: skip
    assert 1000 < a["atStart"] < needed
    assert float(a["funded"]) == pytest.approx(float(a["atStart"] / needed) * 100, rel=1e-4)
    assert a["neededMonthly"] > 0


@pytest.mark.parametrize(
    ("held", "until"),
    [
        (1000, None),
        (1, {"age": 5}),
        (0, {"date": "2027-06-01"}),
        (0, {"age": 5}),
    ],
    ids=["held-saving-to-school", "a-dollar-held-saving-stopped", "nothing-held-saving-to-june",
         "nothing-held-saving-stopped"],
)  # fmt: skip
def test_a_school_that_costs_nothing_is_funded_whole(jane, held, until):
    """S6.2.2: with nothing to pay, a plan is a hundred percent funded, every run pays every
    year, and nothing more needs saving, whatever it holds and however long it saves: to
    school, to next June (a year of saving), or to an age passed long since (Jane's 5th)."""
    a = _college(jane, 0, held, **({"until": until} if until else {}))["result"]["answer"]
    assert (a["needed"], a["funded"], a["chance"], a["neededMonthly"]) == (0, 100.0, 1.0, 0)


# ---------- a projection's headline (S6.8.1)


@pytest.mark.parametrize(
    ("answer", "text", "code"),
    [
        ({"kind": "retirement", "chance": 0.73, "horizonAge": 95},
         "73% chance the money lasts to 95", "headline.retirement-chance"),
        ({"kind": "savings", "chance": 0.73, "target": Decimal("50000.00"), "date": "2029-06-30"},
         "73% chance of $50,000 by Jun 30, 2029", "headline.savings-chance"),
        ({"kind": "education", "funded": 62.4, "name": "Lisa Doe", "years": 4},
         "62% funded for Lisa Doe's 4 years", "headline.education-funded"),
    ],
    ids=["retirement", "savings", "education"],
)  # fmt: skip
def test_a_headline_gives_its_answers_chance_or_funding_as_a_whole_percent(answer, text, code):
    """S6.8.1: a retirement's headline is the chance the money lasts, a savings target's the
    chance of its target by its date, an education plan's the percentage funded, each a whole
    percent of the share of runs or of the cost."""
    from moolakata.projections import headline

    got = headline({"answer": answer})
    assert (got.code, got.plain()) == (code, text)
