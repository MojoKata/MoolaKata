"""A 529's plan, contributions and qualified expenses at their edges (requirements S1.8): each
refusal at its field with its code and words, the plan changed through its save, and who a
contribution names."""

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from edits import _save, attach, change, edit, make, new_id, plan529, remove, saved, share, tag
from test_accounts import add, new_account
from test_education import T0, plan

from moolakata import clock
from moolakata import words as msg
from moolakata import words as table

# An education goal's school as the form sends it: from 18, four years, at the public average.
SCHOOLING = {"startAge": 18, "schoolYears": 4, "costBasis": "public"}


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


def _private_person(c, name="Ann Smith"):
    r = make(c, "Persn", name=name, sex="female", private=True)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_529s_plan_is_changed_through_its_save_and_stays_with_its_account(server, jane):
    """S1.8.1: the plan is set on the 529's Settings: changed in place, never a second one,
    never moved to another account or deleted alone; what it holds is refused at its field."""
    acct, lisa, p = plan(jane)
    p = saved(plan529(jane, acct["id"], planName="my529 Plus", stateDeduction="0"))
    assert (p["planName"], p["stateDeduction"], p["beneficiary"]["id"]) == (
        "my529 Plus",
        "0.00",
        lisa["id"],
    )
    assert jane.get(f"/ui/api/accounts/{acct['id']}/plan529").json()["version"] == p["version"]
    second = {"op": "create", "entity": "EdPln", "id": new_id("EdPln"),
              "fields": {"accountId": acct["id"]}}  # fmt: skip
    refused(_save(jane, second, False), "accountId", "plan-exists",
            msg.text("plan-exists"), 409)  # fmt: skip
    other = new_account(jane, name="Max's 529", type="529", institution="my529")
    refused(change(jane, "EdPln", p, accountId=other["id"]), "accountId", "plan-fixed",
            msg.text("plan-fixed"))  # fmt: skip
    refused(remove(jane, "EdPln", p), None, "plan-delete-refused",
            msg.text("plan-delete-refused"))  # fmt: skip
    refused(change(jane, "EdPln", p, stateDeduction="-1"), "stateDeduction", "amount-invalid",
            msg.text("amount-invalid"))  # fmt: skip
    refused(
        change(jane, "EdPln", p, openedOn="2026-10-14"),
        "openedOn",
        "date-today-or-earlier-required",
        msg.text("date-today-or-earlier-required"),
    )
    assert saved(change(jane, "EdPln", p, openedOn="2026-10-13"))["openedOn"] == "2026-10-13"


def test_a_529s_beneficiary_is_one_of_the_household_the_owner_sees(server, jane):
    """S1.8.1, S10.10.2: a private person of someone else's is no one's beneficiary but theirs."""
    acct, _lisa, p = plan(jane)
    john, _ = _john(server)
    hidden = _private_person(john)
    refused(change(jane, "EdPln", p, beneficiaryId=hidden["id"]), "beneficiaryId",
            "beneficiary-invalid", msg.text("beneficiary-invalid"))  # fmt: skip
    cleared = saved(change(jane, "EdPln", p, beneficiaryId=None))
    assert cleared["beneficiary"] is None and cleared["beneficiaryId"] is None
    assert jane.get(f"/ui/api/accounts/{acct['id']}/goal").json() == {
        "beneficiary": None,
        "projection": None,
        "others": 0,
    }
    # S1.8.5: with no one to project for, Start is refused, saying where to name them.
    r = jane.post(f"/ui/api/accounts/{acct['id']}/goal")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
        409,
        "projection-beneficiary-unset",
        msg.text("projection-beneficiary-unset"),
    )


def test_a_529s_plan_is_changed_by_its_writers_only(server, jane):
    """S10.3: shared to read, John sees the plan and changes nothing of it."""
    acct, _, p = plan(jane)
    john, john_id = _john(server)
    share(jane, "account", acct["id"], users={john_id: "read"})
    seen = john.get(f"/ui/api/accounts/{acct['id']}/plan529").json()
    assert seen["planName"] == "my529" and not seen["access"]["writable"]
    r = change(john, "EdPln", p, planName="his")
    assert r.status_code == 403, r.text
    assert r.json()["errors"][0]["code"] == "share-read-only"
    # A reader is refused for their access before anything else is weighed: never told how a
    # plan is deleted when it is not theirs to change.
    r = remove(john, "EdPln", p)
    assert r.status_code == 403, r.text
    assert r.json()["errors"][0]["code"] == "share-read-only"
    share(jane, "account", acct["id"], users={john_id: "write"})
    assert saved(change(john, "EdPln", p, planName="theirs"))["planName"] == "theirs"


def test_only_a_529_has_a_plan(jane):
    bank = new_account(jane, name="Checking")
    r = jane.get(f"/ui/api/accounts/{bank['id']}/plan529")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
        409,
        "account-not-529",
        msg.text("account-not-529"),
    )
    op = {"op": "create", "entity": "EdPln", "id": new_id("EdPln"),
          "fields": {"accountId": bank["id"]}}  # fmt: skip
    refused(_save(jane, op, False), None, "account-not-529", msg.text("account-not-529"), 409)


def test_a_contribution_names_the_owner_a_person_or_a_users_person(server, jane):
    """S1.8.2: who made a deposit is the owner, a person of the household, or a user (their
    own person); anyone else, or a person the owner can't see, is refused."""
    acct, lisa, _ = plan(jane)
    john, john_id = _john(server)
    john_person = john.get("/ui/api/profile").json()["personId"]
    by_user = made(make(jane, "Cntrb", accountId=acct["id"], date="2026-02-01", amount="100",
                         contributor=f"user:{john_id}"))  # fmt: skip
    assert by_user["contributor"] == f"person:{john_person}" and by_user["name"] == "John"
    by_person = made(make(jane, "Cntrb", accountId=acct["id"], date="2026-02-02",
                           amount="200", contributor=f"person:{lisa['id']}"))  # fmt: skip
    assert by_person["name"] == "Lisa Doe"
    hidden = _private_person(john)
    for who in (f"person:{hidden['id']}", "user:Usr_nobody", "pet:Rex", "Lisa"):
        refused(make(jane, "Cntrb", accountId=acct["id"], date="2026-02-03", amount="1",
                     contributor=who), "contributor", "contributor-invalid",
                msg.text("contributor-invalid"))  # fmt: skip
    refused(change(jane, "Cntrb", by_person, contributor="pet:Rex"), "contributor",
            "contributor-invalid", msg.text("contributor-invalid"))  # fmt: skip


def test_a_contribution_is_a_deposit_in_its_529_tagged_once(jane):
    """S1.8.2: a new deposit is more than zero on a day; an existing one is a deposit into
    this 529, tagged once."""
    acct, _, _ = plan(jane)
    base = {"accountId": acct["id"], "date": "2026-02-01"}
    refused(make(jane, "Cntrb", **base, amount="0"), "amount", "amount-not-positive",
            msg.text("amount-not-positive"))  # fmt: skip
    refused(make(jane, "Cntrb", **base), "amount", "amount-required", table.text("amount-required"))
    refused(make(jane, "Cntrb", accountId=acct["id"], amount="5"), "date", "date-missing",
            table.text("date-missing"))  # fmt: skip
    bank = new_account(jane, name="Checking")
    out = add(jane, acct["id"], "-50.00", "2026-03-01")
    elsewhere = add(jane, bank["id"], "50.00", "2026-03-01")
    for t in (out, elsewhere):
        refused(make(jane, "Cntrb", accountId=acct["id"], transactionId=t["id"]),
                "transactionId", "contribution-not-found",
                 msg.text("contribution-not-found"))  # fmt: skip
    gone = add(jane, acct["id"], "70.00", "2026-03-01")
    assert remove(jane, "Txn", gone).status_code == 200
    for missing in (gone["id"], new_id("Txn")):
        refused(make(jane, "Cntrb", accountId=acct["id"], transactionId=missing), None,
                "resource-not-found", msg.text("resource-not-found"), 404)  # fmt: skip
    dep = add(jane, acct["id"], "80.00", "2026-03-02")
    made(make(jane, "Cntrb", accountId=acct["id"], transactionId=dep["id"]))
    refused(
        make(jane, "Cntrb", accountId=acct["id"], transactionId=dep["id"]),
        "transactionId",
        "transaction-tagged-already",
        msg.text("transaction-tagged-already"),
        409,
    )


def test_a_qualified_expense_counts_in_the_year_paid_unless_another_is_given(jane):
    """S1.8.3: an expense with no year given counts in the tax year it was paid, as the
    requirement says a blank means, and follows a change of its date; one paid in December
    and given the next year counts there."""
    acct, _, _ = plan(jane)
    paid = made(make(jane, "QExpn", accountId=acct["id"], date="2026-12-28", kind="tuition",
                     amount="4000"))  # fmt: skip
    given = made(make(jane, "QExpn", accountId=acct["id"], date="2026-12-28", kind="tuition",
                      amount="1500", year=2027))  # fmt: skip
    assert (paid["year"], given["year"]) == (None, 2027)
    url = f"/ui/api/accounts/{acct['id']}/withdrawals"
    counted = lambda: [(y["year"], y["expenses"]) for y in jane.get(url).json()["years"]]  # noqa: E731
    assert counted() == [(2027, "1500.00"), (2026, "4000.00")]
    paid = saved(change(jane, "QExpn", paid, date="2027-01-04"))
    assert paid["year"] is None
    assert counted() == [(2027, "5500.00")]


def test_a_qualified_expenses_year_is_one_either_side_of_the_year_paid(jane):
    """S1.8.3: a given year is the year before or after the year paid, no further, at its
    field with its reason; a change of date that would leave it further off is refused the
    same way and changes nothing, and a given year is kept, never cleared for the date's."""
    acct, _, _ = plan(jane)

    def expense(year):
        return make(jane, "QExpn", accountId=acct["id"], date="2026-12-28", kind="tuition",
                    amount="4000", year=year)  # fmt: skip

    for year in (2028, 2024):
        refused(expense(year), "year", "year-too-far",
                msg.text("year-too-far", {"first": 2025, "last": 2027}))  # fmt: skip
    before, after = made(expense(2025)), made(expense(2027))
    assert (before["year"], after["year"]) == (2025, 2027)
    refused(change(jane, "QExpn", after, date="2025-08-15"), "year", "year-too-far",
            msg.text("year-too-far", {"first": 2024, "last": 2026}))  # fmt: skip
    listed = jane.get(f"/ui/api/accounts/{acct['id']}/withdrawals").json()["expenses"]
    kept = next(x for x in listed if x["id"] == after["id"])
    assert (kept["date"], kept["year"], kept["version"]) == ("2026-12-28", 2027, after["version"])
    moved = saved(change(jane, "QExpn", after, date="2027-02-01"))
    assert (moved["date"], moved["year"]) == ("2027-02-01", 2027)
    blank = saved(change(jane, "QExpn", moved, year=None))
    assert blank["year"] is None


def test_a_qualified_expense_is_changed_and_stays_with_its_529(jane):
    """S1.8.3: an expense is changed in place, its kind one of the qualified ones and its
    amount more than zero; it never moves to another 529."""
    acct, _, _ = plan(jane)
    e = made(make(jane, "QExpn", accountId=acct["id"], date="2026-08-15", kind="tuition",
                   description="Fall tuition", amount="4000"))  # fmt: skip
    e = saved(change(jane, "QExpn", e, amount="4200", year=2027, description="  "))
    assert (e["amount"], e["year"], e["description"]) == ("4200.00", 2027, None)
    listed = jane.get(f"/ui/api/accounts/{acct['id']}/withdrawals").json()["expenses"]
    assert [(x["id"], x["amount"]) for x in listed] == [(e["id"], "4200.00")]
    other = new_account(jane, name="Max's 529", type="529", institution="my529")
    refused(change(jane, "QExpn", e, accountId=other["id"]), "accountId", "expense-fixed",
            msg.text("expense-fixed"))  # fmt: skip
    refused(change(jane, "QExpn", e, kind="car"), "kind", "expense-kind-invalid",
            msg.text("expense-kind-invalid"))  # fmt: skip
    refused(
        change(jane, "QExpn", e, amount="0"),
        "amount",
        "amount-not-positive",
        msg.text("amount-not-positive"),
    )
    assert remove(jane, "QExpn", e).status_code == 200
    refused(
        change(jane, "QExpn", e, amount="1"),
        None,
        "expense-not-found",
        msg.text("expense-not-found"),
        404,
    )


def test_a_529_opened_on_29_february_rolls_over_fifteen_years_on_28_february(jane):
    """S1.8.4: fifteen years after a leap day is the 28th, in a year without one."""
    _, _, p = plan(jane, opened="2024-02-29")
    assert p["rollover"]["possibleFrom"] == "2039-02-28"


def _hidden_529(server, jane):
    """John's 529 for Max, his private person, with Max's contribution, shared with Jane to
    write: the account, Max and John's client."""
    john, _ = _john(server)
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    hidden = made(make(john, "Persn", name="Max Smith", sex="male", birthDate="2015-01-01",
                       private=True))  # fmt: skip
    acct = new_account(john, name="Max's 529", type="529", institution="my529")
    saved(plan529(john, acct["id"], beneficiaryId=hidden["id"]))
    made(make(john, "Cntrb", accountId=acct["id"], date="2026-06-01", amount="300",
              contributor=f"person:{hidden['id']}"))  # fmt: skip
    share(john, "account", acct["id"], users={jane_id: "write"})
    return acct, hidden, john


def test_a_beneficiary_or_contributor_the_reader_cant_see_is_named_and_no_more(server, jane):
    """R3.14, S10.10.2: John's 529 for his private person, shared with Jane, names Max to
    her, and no more of him (his birth date, his relation to John); to John it names his
    person whole."""
    acct, hidden, john = _hidden_529(server, jane)
    mine = john.get(f"/ui/api/accounts/{acct['id']}/plan529").json()
    assert (mine["beneficiary"]["id"], mine["beneficiary"]["birthDate"]) == (
        hidden["id"],
        "2015-01-01",
    )
    seen = jane.get(f"/ui/api/accounts/{acct['id']}/plan529").json()
    assert seen["beneficiary"] == {
        "kind": "person",
        "id": hidden["id"],
        "name": "Max Smith",
        "birthDate": None,
        "deleted": False,
    }
    r = jane.get(f"/ui/api/accounts/{acct['id']}/contributions")
    assert r.status_code == 200, r.text
    [row] = r.json()["rows"]
    assert (row["name"], row["relationship"]) == ("Max Smith", None)


def test_a_writer_who_cant_see_the_beneficiary_starts_their_projection_from_the_529(server, jane):
    """S1.8.5, R3.14: the 529 already names Max, so its Goal tab names him to Jane, who can't
    see him, and Start projects his college from the 529, from his birth date and named for
    him; the projection is hers to change, keeping him. Naming someone she can't see whom it
    doesn't name is still refused."""
    acct, hidden, john = _hidden_529(server, jane)
    goal = f"/ui/api/accounts/{acct['id']}/goal"
    v = jane.get(goal).json()
    assert (v["beneficiary"]["name"], v["beneficiary"]["birthDate"]) == ("Max Smith", None)
    assert v["projection"] is None
    r = jane.post(goal)
    assert r.status_code == 201, r.text
    p = r.json()["projection"]
    assert (p["name"], p["inputs"]["beneficiary"]) == (
        "Max's college",
        {"kind": "person", "id": hidden["id"]},
    )
    a = p["result"]["answer"]
    assert (a["name"], a["firstYear"]) == ("Max Smith", 2033)
    assert jane.get(goal).json()["projection"]["id"] == p["id"]
    more = saved(change(jane, "Prjct", p, inputs={**p["inputs"], "schoolYears": 5}))
    assert (more["inputs"]["beneficiary"]["id"], more["result"]["answer"]["years"]) == (
        hidden["id"],
        5,
    )
    zoe = {"kind": "person", "id": _private_person(john, "Zoe Smith")["id"]}
    refused(change(jane, "Prjct", more, inputs={**more["inputs"], "beneficiary": zoe}),
            "inputs.beneficiary", "beneficiary-required",
             msg.text("beneficiary-required"))  # fmt: skip
    typed = {"kind": "typed", "amount": 1000}
    refused(make(jane, "Prjct", name="Zoe's", goal="education", builtOn=typed,
                 inputs={"beneficiary": zoe, **SCHOOLING, "monthly": 0, "fees": 0.1}),
            "inputs.beneficiary", "beneficiary-required",
             msg.text("beneficiary-required"))  # fmt: skip


def test_a_writer_changes_a_529_keeping_whom_it_names_though_they_cant_see_them(server, jane):
    """S1.8.1, S1.8.2, S10.3.2: what Jane writes she changes: the plan's name keeps Max as its
    beneficiary, and the contribution's election keeps him as its contributor; naming another
    is still someone she sees."""
    acct, hidden, john = _hidden_529(server, jane)
    seen = jane.get(f"/ui/api/accounts/{acct['id']}/plan529").json()
    changed = saved(change(jane, "EdPln", seen, planName="my529 Plus"))
    assert (changed["planName"], changed["beneficiaryId"]) == ("my529 Plus", hidden["id"])
    [row] = jane.get(f"/ui/api/accounts/{acct['id']}/contributions").json()["rows"]
    tagged = saved(change(jane, "Cntrb", row, fiveYear=True))
    assert (tagged["fiveYear"], tagged["contributor"]) == (True, f"person:{hidden['id']}")
    zoe = _private_person(john, "Zoe Smith")
    refused(change(jane, "EdPln", changed, beneficiaryId=zoe["id"]), "beneficiaryId",
            "beneficiary-invalid", msg.text("beneficiary-invalid"))  # fmt: skip
    refused(change(jane, "Cntrb", tagged, contributor=f"person:{zoe['id']}"), "contributor",
            "contributor-invalid", msg.text("contributor-invalid"))  # fmt: skip


def test_the_goal_tab_finds_the_projection_for_its_beneficiary(server, jane):
    """S1.8.5: an education projection for a user's person is the goal of the 529 for that
    person; one for someone else, or with another goal, isn't its goal."""
    john, _ = _john(server)
    john_person = john.get("/ui/api/profile").json()["personId"]
    acct = new_account(jane, name="John's 529", type="529", institution="my529")
    saved(plan529(jane, acct["id"], beneficiaryId=john_person))
    _, lisa, _ = plan(jane)
    typed = {"kind": "typed", "amount": 1000}
    for name, goal, who in (
        ("Retire", "retirement", None),
        ("Lisa's school", "education", {"kind": "person", "id": lisa["id"]}),
        ("John's school", "education", {"kind": "person", "id": john_person}),
    ):
        inputs = (
            # John's person has no birth date: the first year of school is given.
            {"beneficiary": who, **SCHOOLING, "firstYear": 2040, "monthly": 0, "fees": 0.1}
            if who
            else {
                "people": [
                    {
                        "personId": made(
                            make(jane, "Persn", name="Sam", sex="male", birthDate="1980-01-01")
                        )["id"],
                        "retireAge": 65,
                    }
                ],
                "contribution": {"taxable": 0, "growth": 0},
                "horizonAge": 95,
                "fees": 0.1,
            }
        )
        # A retirement's typed amount is one per bucket (S6.5.1).
        on = {"kind": "typed", "taxable": 1000} if goal == "retirement" else typed
        made(make(jane, "Prjct", name=name, goal=goal, builtOn=on, inputs=inputs))
    v = jane.get(f"/ui/api/accounts/{acct['id']}/goal").json()
    assert v["beneficiary"]["id"] == john_person and v["others"] == 0
    assert v["projection"]["name"] == "John's school"


def test_a_plan_or_contribution_no_longer_there_is_not_found(jane):
    acct, _, p = plan(jane)
    c = made(make(jane, "Cntrb", accountId=acct["id"], date="2026-02-01", amount="100"))
    assert remove(jane, "Cntrb", c).status_code == 200
    refused(change(jane, "Cntrb", c, fiveYear=True), None, "contribution-not-found",
            msg.text("contribution-not-found"), 404)  # fmt: skip
    ghost = {**p, "id": new_id("EdPln")}
    refused(
        change(jane, "EdPln", ghost, planName="x"),
        None,
        "resource-not-found",
        msg.text("resource-not-found"),
        404,
    )


# ---- what a 529's lists count, and in what order (S1.8.2, S1.8.3) ----


def _me(c) -> str:
    return c.get("/ui/api/profile").json()["personId"]


def _relate(c, a, b, relation):
    made(make(c, "Rltn", person1Id=a, person2Id=b, relation=relation))


def test_a_529s_contributions_are_its_cash_deposits_by_day_with_who_and_their_relation(jane):
    """S1.8.2: every deposit into the 529, oldest last on its list, names who made it (the
    owner unless recorded) and their relation to the owner; money out, a line of nothing and
    shares moved in are no contribution, and a deposit of exactly $1 is one."""
    acct, _, _ = plan(jane)
    me = _me(jane)
    grace = made(make(jane, "Persn", name="Grace Doe", sex="female"))["id"]
    _relate(jane, grace, me, "child")  # Grace is Jane's mother
    candace = made(make(jane, "Persn", name="Candace Doe", sex="female"))["id"]
    base = {"accountId": acct["id"]}
    # Made out of their days' order, so the list's order is its own.
    made(make(jane, "Cntrb", **base, date="2026-06-01", amount="1"))
    made(make(jane, "Cntrb", **base, date="2026-02-01", amount="2500",
              contributor=f"person:{grace}"))  # fmt: skip
    made(make(jane, "Cntrb", **base, date="2025-11-05", amount="18500",
              contributor=f"person:{candace}"))  # fmt: skip
    made(make(jane, "Cntrb", **base, date="2025-03-01", amount="40"))
    add(jane, acct["id"], "-50.00", "2026-03-01")
    add(jane, acct["id"], "0.00", "2026-03-02")
    add(jane, acct["id"], "500.00", "2026-03-03", kind="transfer-in", symbol="VTI",
        quantity="2", fees="0")  # fmt: skip
    v = jane.get(f"/ui/api/accounts/{acct['id']}/contributions").json()
    rows = [(r["date"], r["amount"], r["contributor"], r["name"], r["relationship"])
            for r in v["rows"]]  # fmt: skip
    assert rows == [
        ("2026-06-01", "1.00", "owner", "Jane", "owner"),
        ("2026-02-01", "2500.00", f"person:{grace}", "Grace Doe", "mother"),
        ("2025-11-05", "18500.00", f"person:{candace}", "Candace Doe", None),
        ("2025-03-01", "40.00", "owner", "Jane", "owner"),
    ]


def test_gift_years_run_newest_first_each_against_its_own_years_exclusion(jane, admin_client):
    """S1.8.2: what counts against the annual gift exclusion, per contributor per year: the
    newest year first, the owner before the people in a year, each year against its own
    exclusion (an admin's correction of 2025's included)."""
    fig = {"year": 2025, "key": "giftExclusion", "value": 18000}
    op = {"op": "create", "entity": "TaxFg", "id": new_id("TaxFg"), "fields": fig}
    saved(admin_client.post("/ui/api/save", json={"ops": [op]}))
    acct, _, _ = plan(jane)
    grace = made(make(jane, "Persn", name="Grace Doe", sex="female"))["id"]
    candace = made(make(jane, "Persn", name="Candace Doe", sex="female"))["id"]
    base = {"accountId": acct["id"]}
    made(make(jane, "Cntrb", **base, date="2025-03-01", amount="40"))
    made(make(jane, "Cntrb", **base, date="2025-11-05", amount="18500",
              contributor=f"person:{candace}"))  # fmt: skip
    # Grace's before the owner's in 2026: the order is the contributors', not the days'.
    made(make(jane, "Cntrb", **base, date="2026-02-01", amount="2500",
              contributor=f"person:{grace}"))  # fmt: skip
    made(make(jane, "Cntrb", **base, date="2026-06-01", amount="1"))
    years = jane.get(f"/ui/api/accounts/{acct['id']}/contributions").json()["years"]
    got = [(y["contributor"], y["year"], y["counted"], y["exclusion"], y["over"]) for y in years]
    assert got == [
        ("owner", 2026, "1.00", "19000.00", False),
        (f"person:{grace}", 2026, "2500.00", "19000.00", False),
        ("owner", 2025, "40.00", "18000.00", False),
        (f"person:{candace}", 2025, "18500.00", "18000.00", True),
    ]


def test_withdrawals_are_the_529s_own_cash_outflows_newest_year_first(jane):
    """S1.8.3: each year's distributions are the 529's own money taken out, against all that
    year's qualified expenses; a fee, shares moved out, a line of nothing, a deposit under $1
    and another account's withdrawal are no distribution."""
    acct, _, _ = plan(jane)
    add(jane, acct["id"], "50000.00", "2020-01-02")
    add(jane, acct["id"], "-1000.00", "2025-08-20")
    add(jane, acct["id"], "-2000.00", "2026-08-20")
    for day, amount in (("2025-08-15", "600"), ("2025-09-15", "300"), ("2026-08-15", "1500")):
        made(make(jane, "QExpn", accountId=acct["id"], date=day, kind="tuition", amount=amount))
    add(jane, acct["id"], "-25.00", "2026-01-31", kind="fee")
    add(jane, acct["id"], "0.00", "2024-03-02")
    add(jane, acct["id"], "0.50", "2023-03-02")
    add(jane, acct["id"], "500.00", "2022-03-03", kind="transfer-in", symbol="VTI",
        quantity="2", fees="0")  # fmt: skip
    add(jane, acct["id"], "-500.00", "2022-03-04", kind="transfer-out", symbol="VTI",
        quantity="2", fees="0")  # fmt: skip
    bank = new_account(jane, name="Checking")
    add(jane, bank["id"], "-700.00", "2026-08-20")
    years = jane.get(f"/ui/api/accounts/{acct['id']}/withdrawals").json()["years"]
    got = [(y["year"], y["distributions"], y["expenses"], y["notCovered"]) for y in years]
    assert got == [(2026, "2000.00", "1500.00", "500.00"), (2025, "1000.00", "900.00", "100.00")]


def test_a_529_read_as_the_server_counts_nothing_deleted(server, jane):
    """S8.14.2: a tax book reads its 529s as the server, where nothing hides what is deleted:
    a deposit or withdrawal deleted counts nowhere, a deposit whose tag is deleted is the
    owner's again, and a beneficiary deleted is named as deleted."""
    from moolakata import education
    from moolakata.store.entities.accounts import Account

    acct, lisa, _ = plan(jane)
    candace = made(make(jane, "Persn", name="Candace Doe", sex="female"))["id"]
    kept = add(jane, acct["id"], "400.00", "2026-02-01")
    tag = made(make(jane, "Cntrb", accountId=acct["id"], transactionId=kept["id"],
                    contributor=f"person:{candace}"))  # fmt: skip
    assert remove(jane, "Cntrb", tag).status_code == 200
    gone = add(jane, acct["id"], "1000.00", "2026-03-01")
    assert remove(jane, "Txn", gone).status_code == 200
    add(jane, acct["id"], "-100.00", "2026-04-01")
    out = add(jane, acct["id"], "-300.00", "2026-05-01")
    assert remove(jane, "Txn", out).status_code == 200
    made(make(jane, "QExpn", accountId=acct["id"], date="2026-04-01", kind="books",
              amount="60"))  # fmt: skip
    spent = made(make(jane, "QExpn", accountId=acct["id"], date="2026-04-02", kind="books",
                      amount="40"))  # fmt: skip
    assert remove(jane, "QExpn", spent).status_code == 200
    assert remove(jane, "Persn", lisa).status_code == 200
    with server.db.read(unscoped="test") as s:
        a = s.get(Account, acct["id"])
        rows = [(r.transactionId, r.amount, r.contributor) for r in education.contributions(s, a)]
        [w] = education.withdrawals(s, a)
        b = education.beneficiary(s, education.plan_of(s, a))
    assert rows == [(kept["id"], 400, "owner")]
    assert (w.year, w.distributions, w.expenses, w.notCovered) == (2026, 100, 60, 40)
    assert (b.id, b.name, b.deleted) == (lisa["id"], "Lisa Doe", True)


def test_a_deleted_beneficiary_is_named_as_deleted(jane):
    """S1.8.1, schema.md §6.4: a 529 keeps its beneficiary by name once they are deleted."""
    acct, lisa, _ = plan(jane)
    assert remove(jane, "Persn", lisa).status_code == 200
    b = jane.get(f"/ui/api/accounts/{acct['id']}/plan529").json()["beneficiary"]
    assert b == {"kind": "person", "id": lisa["id"], "name": "Lisa Doe", "birthDate": None,
                 "deleted": True}  # fmt: skip


# ---- a 529's plan view, its expenses and goal, and the Roth IRA rollover (S1.8) ----


def test_a_529_without_its_plan_has_nothing_set_and_version_0(jane):
    """S1.8.1, S13.8.6: a 529 made without its plan reads as one with nothing set, no id and
    version 0, so its Settings make the plan rather than change one."""
    acct = new_account(jane, name="Max's 529", type="529", institution="my529")
    v = jane.get(f"/ui/api/accounts/{acct['id']}/plan529").json()
    assert {k: v[k] for k in ("planState", "planName", "beneficiary", "openedOn",
                              "stateDeduction", "id", "beneficiaryId", "version")} == {
        "planState": None, "planName": None, "beneficiary": None, "openedOn": None,
        "stateDeduction": None, "id": None, "beneficiaryId": None, "version": 0,
    }  # fmt: skip
    assert v["rollover"]["possibleFrom"] is None


def test_a_plan_saved_without_its_state_or_name_has_none(jane):
    """S1.8.1: a plan's state and name left out are none, as blank ones are."""
    acct = new_account(jane, name="Max's 529", type="529", institution="my529")
    p = saved(plan529(jane, acct["id"], openedOn="2020-01-02"))
    assert (p["planState"], p["planName"], p["openedOn"]) == (None, None, "2020-01-02")
    p = saved(change(jane, "EdPln", p, planState=" ", planName=""))
    assert (p["planState"], p["planName"]) == (None, None)


def test_contributed_this_year_counts_this_years_deposits_alone(jane):
    """S1.8.2: the plan's contributed this year is the deposits of today's year alone (today
    is Oct 13, 2026), from its first day."""
    acct, _, _ = plan(jane)
    assert jane.get(f"/ui/api/accounts/{acct['id']}/plan529").json()["contributedThisYear"] == (
        "0.00"
    )
    for day, amount in (("2025-12-31", "300"), ("2026-01-01", "200"), ("2026-10-13", "50")):
        made(make(jane, "Cntrb", accountId=acct["id"], date=day, amount=amount))
    v = jane.get(f"/ui/api/accounts/{acct['id']}/plan529").json()
    assert v["contributedThisYear"] == "250.00"


def test_a_529s_qualified_expenses_are_its_own_newest_first(jane):
    """S1.8.3: a 529's expenses list and count are its own, the newest first."""
    acct, _, _ = plan(jane)
    other = new_account(jane, name="Max's 529", type="529", institution="my529")
    add(jane, acct["id"], "50000.00", "2025-01-02")
    add(jane, acct["id"], "-5000.00", "2026-08-20")
    # Made out of their days' order, so the list's order is its own.
    for day, amount in (("2026-03-01", "100"), ("2025-09-01", "200"), ("2026-08-15", "400")):
        made(make(jane, "QExpn", accountId=acct["id"], date=day, kind="tuition", amount=amount))
    made(make(jane, "QExpn", accountId=other["id"], date="2026-08-16", kind="books", amount="9"))
    v = jane.get(f"/ui/api/accounts/{acct['id']}/withdrawals").json()
    assert [(e["date"], e["amount"]) for e in v["expenses"]] == [
        ("2026-08-15", "400.00"),
        ("2026-03-01", "100.00"),
        ("2025-09-01", "200.00"),
    ]
    got = [(y["year"], y["distributions"], y["expenses"]) for y in v["years"]]
    assert got == [(2026, "5000.00", "500.00"), (2025, "0.00", "200.00")]


def test_the_goal_projection_is_built_on_the_beneficiarys_529s(jane):
    """S1.8.5: Start builds the beneficiary's projection on every 529 of theirs the caller
    reads, and no one else's."""
    acct, lisa, _ = plan(jane)
    second = new_account(jane, name="Lisa's other 529", type="529", institution="my529")
    saved(plan529(jane, second["id"], beneficiaryId=lisa["id"]))
    max_ = made(make(jane, "Persn", name="Max Doe", sex="male", birthDate="2016-01-01"))
    third = new_account(jane, name="Max's 529", type="529", institution="my529")
    saved(plan529(jane, third["id"], beneficiaryId=max_["id"]))
    r = jane.post(f"/ui/api/accounts/{acct['id']}/goal")
    assert r.status_code == 201, r.text
    built = r.json()["projection"]["builtOn"]
    assert (built["kind"], sorted(built["ids"])) == ("accounts", sorted([acct["id"], second["id"]]))


def test_the_529s_for_a_beneficiary_are_among_the_accounts_given(server, jane):
    """S1.8.5: the 529s a projection is built on are of the accounts its caller reads, given
    to it; read as the server, which hides nothing, another of the beneficiary's isn't
    among them."""
    from moolakata import education

    acct, lisa, _ = plan(jane)
    second = new_account(jane, name="Lisa's other 529", type="529", institution="my529")
    saved(plan529(jane, second["id"], beneficiaryId=lisa["id"]))
    with server.db.read(unscoped="test") as s:
        assert education.accounts_for(s, lisa["id"], [acct["id"]]) == [acct["id"]]


def test_a_person_the_caller_cant_see_is_no_one_to_them_read_as_the_server(server, jane):
    """S10.10.2, R3.14: who a 529 names is one the caller sees, a user standing for their own
    person; read as the server, which hides no one, a private person of another's is still no
    one to them."""
    from moolakata.ui.education import _person_of

    _, lisa, _ = plan(jane)
    john, john_id = _john(server)
    john_person = john.get("/ui/api/profile").json()["personId"]
    hidden = _private_person(john)
    me = SimpleNamespace(id=jane.get("/ui/api/session").json()["user"]["id"])
    with server.db.read(unscoped="test") as s:
        assert _person_of(s, me, "person", hidden["id"]) is None
        assert _person_of(s, me, "person", lisa["id"]).id == lisa["id"]
        assert _person_of(s, me, "user", john_id).id == john_person


def _rollover(jane, moves):
    """A 529 opened in 2008 with these moves: (amount, day, and the move's other fields)."""
    acct, _, _ = plan(jane, opened="2008-01-01")
    for amount, day, kw in moves:
        add(jane, acct["id"], amount, day, **kw)
    return jane.get(f"/ui/api/accounts/{acct['id']}/plan529").json()["rollover"]


def test_a_contribution_made_five_years_ago_to_the_day_can_roll_over(jane):
    """S1.8.4: only the contributions of the last five years stay out of a rollover; one made
    five years ago to the day (Oct 13, 2021) is old enough."""
    p = _rollover(jane, [("20000.00", "2012-01-02", {}), ("1000.00", "2021-10-13", {}),
                         ("2000.00", "2021-10-14", {})])  # fmt: skip
    assert (p["eligible"], p["available"]) == ("21000.00", "21000.00")


def test_a_contribution_made_today_stays_out_as_it_went_in(jane):
    """S1.8.4: a contribution whose return can't be told yet (made today) stays out of a
    rollover as it went in."""
    p = _rollover(jane, [("20000.00", "2012-01-02", {}), ("500.00", "2026-10-13", {})])
    assert (p["eligible"], p["available"]) == ("20000.00", "20000.00")


def test_each_recent_contribution_is_grown_from_its_own_day(jane):
    """S1.8.4: each recent contribution grows by the account's return from its own day, and
    all of them stay out: 9,000 grew 900/29,000 the day after it went in, and 2,000 made since
    grew nothing, so 9,279.31 and 2,000 of the 31,900 can't roll over yet."""
    p = _rollover(jane, [("20000.00", "2012-01-02", {}), ("9000.00", "2024-01-02", {}),
                         ("900.00", "2024-01-03", {"kind": "interest"}),
                         ("2000.00", "2026-01-02", {})])  # fmt: skip
    assert (p["eligible"], p["available"]) == ("20620.69", "20620.69")


def test_a_529s_holdings_count_at_their_price_in_what_can_roll_over(jane):
    """S1.8.4: the 529's value and its return count its holdings at their price, and shares
    moved in are money put in, not growth: 100 VTI bought at 100, 10 moved in, 1 more bought
    at 150, so 18,850 cash and 111 shares at 150 are 35,500; the 9,000 grew 35,500/30,000 to
    10,650."""
    vti = {"symbol": "VTI", "fees": "0"}
    p = _rollover(jane, [
        ("20000.00", "2012-01-02", {}),
        ("9000.00", "2024-01-02", {}),
        ("-10000.00", "2024-06-03", {"kind": "buy", "quantity": "100", "price": "100", **vti}),
        ("0.00", "2025-03-03", {"kind": "transfer-in", "quantity": "10", **vti}),
        ("-150.00", "2026-06-01", {"kind": "buy", "quantity": "1", "price": "150", **vti}),
    ])  # fmt: skip
    assert (p["eligible"], p["available"]) == ("24850.00", "24850.00")


def _rollover_on(server, acct, day: dt.date):
    from moolakata import education
    from moolakata.store.entities.accounts import Account

    with server.db.read(unscoped="test") as s:
        a = s.get(Account, acct["id"])
        return education.rollover(s, a, education.plan_of(s, a), education.contributions(s, a), day)


def test_the_rollover_limit_is_the_figure_of_the_year_asked(server, jane, admin_client):
    """S1.8.4: the lifetime limit is the tax tables' figure of the day's year, an admin's
    correction of it included."""
    fig = {"year": 2025, "key": "rothFrom529", "value": 40000}
    op = {"op": "create", "entity": "TaxFg", "id": new_id("TaxFg"), "fields": fig}
    saved(admin_client.post("/ui/api/save", json={"ops": [op]}))
    acct, _, _ = plan(jane, opened="2008-01-01")
    assert _rollover_on(server, acct, dt.date(2025, 6, 1)).limit == Decimal(40000)
    assert _rollover_on(server, acct, dt.date(2026, 10, 13)).limit == Decimal(35000)


def test_nothing_rolled_over_is_a_decimal_zero(server, jane):
    """What was rolled over is money, a Decimal, $0 when nothing was."""
    acct, _, _ = plan(jane, opened="2008-01-01")
    used = _rollover_on(server, acct, dt.date(2026, 10, 13)).used
    assert (type(used), used) == (Decimal, Decimal(0))


# ---- who changed a 529's plan, and a deposit tagged, untagged and tagged again (S1.8) ----


def _account_activity(server, account_id: str) -> list[tuple]:
    """Every activity entry about the account, as its fields (S11.8)."""
    import json

    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    with server.db.read(unscoped="test: a 529's activity") as s:
        rows = s.scalars(select(Activity).where(Activity.subjectId == account_id)).all()
        return sorted(
            (x.kind, x.actorId, x.subjectKind, x.subjectId, x.ownerId, json.loads(x.detail))
            for x in rows
        )


def test_a_plans_save_is_an_entry_on_its_account_by_whoever_saved_it(server, jane):
    """S11.8: setting a 529's plan and changing it are each an entry on the account, its
    owner's, by the user who saved it, naming the plan as what changed."""
    acct, _, p = plan(jane)
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    john, john_id = _john(server)
    share(jane, "account", acct["id"], users={john_id: "write"})
    saved(change(john, "EdPln", p, planName="theirs"))
    # The account's making and its sharing are entries of their own.
    entries = [
        e
        for e in _account_activity(server, acct["id"])
        if e[0] not in ("account.created", "share.given")
    ]
    said = ("account", acct["id"], jane_id, {"fields": ["plan"]})
    assert entries == sorted(
        [("account.updated", jane_id, *said), ("account.updated", john_id, *said)]
    )


def test_a_deposit_untagged_lists_as_the_owners_and_can_be_tagged_again(jane):
    """S1.8.2: a deposit never tagged, or whose tag was deleted, lists as the owner's with no
    tag (no id, version 0); a deleted tag is gone, so the deposit is tagged afresh."""
    acct, lisa, _ = plan(jane)
    dep = add(jane, acct["id"], "300.00", "2026-03-04")
    url = f"/ui/api/accounts/{acct['id']}/contributions"

    def row() -> tuple:
        (r,) = jane.get(url).json()["rows"]
        return (r["transactionId"], r["id"], r["version"], r["contributor"])

    assert row() == (dep["id"], None, 0, "owner")
    tag = made(make(jane, "Cntrb", accountId=acct["id"], transactionId=dep["id"],
                    contributor=f"person:{lisa['id']}"))  # fmt: skip
    assert row() == (dep["id"], tag["id"], tag["version"], f"person:{lisa['id']}")
    assert tag["version"] > 0
    assert remove(jane, "Cntrb", tag).status_code == 200
    assert row() == (dep["id"], None, 0, "owner")
    again = made(make(jane, "Cntrb", accountId=acct["id"], transactionId=dep["id"]))
    assert again["id"] != tag["id"]
    assert row() == (dep["id"], again["id"], again["version"], "owner")


# ---- a deposit paid into a 529: its two halves, its entry, and who may tag it (S1.8.2) ----


def _txns(server, *account_ids: str) -> list[tuple]:
    """Every transaction of the accounts, as its fields, each half of a transfer naming the
    other's account."""
    from sqlalchemy import select

    from moolakata.store.entities.accounts import Transaction

    with server.db.read(unscoped="test: a 529's deposits") as s:
        rows = s.scalars(select(Transaction).where(Transaction.accountId.in_(account_ids))).all()
        other = {x.id: x.accountId for x in rows}
        return sorted(
            (
                x.accountId,
                str(x.date),
                x.kind,
                x.amount,
                x.payee,
                x.createdById,
                other.get(x.transferId),
            )
            for x in rows
        )


def test_a_new_deposit_is_paid_in_by_whoever_saved_it_with_an_entry_on_the_529(server, jane):
    """S1.8.2, S11.8: a deposit made with its tag is the 529's, paid in by the user who saved
    it; from a bank account it is a transfer, the bank's half paid to the 529 by name; each is
    an entry on the 529, its owner's, by that user. A dollar is more than zero."""
    acct, _, _ = plan(jane)
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    john, john_id = _john(server)
    share(jane, "account", acct["id"], users={john_id: "write"})
    bank = new_account(john, name="John's checking")
    made(make(john, "Cntrb", accountId=acct["id"], date="2026-02-01", amount="1.00"))
    made(make(john, "Cntrb", accountId=acct["id"], date="2026-02-02", amount="250.00",
              fromAccountId=bank["id"]))  # fmt: skip
    paid = (acct["id"], "2026-02-02", "transfer", Decimal("250.00"), "Contribution", john_id)
    sent = (bank["id"], "2026-02-02", "transfer", Decimal("-250.00"), "Lisa's 529", john_id)
    assert _txns(server, acct["id"], bank["id"]) == sorted(
        [
            (acct["id"], "2026-02-01", "deposit", Decimal("1.00"), "Contribution", john_id, None),
            (*paid, bank["id"]),
            (*sent, acct["id"]),
        ]
    )
    entries = [
        e
        for e in _account_activity(server, acct["id"])
        if e[0] not in ("account.created", "account.updated", "share.given")
    ]
    entry = ("529.contribution", john_id, "account", acct["id"], jane_id, {})
    assert entries == [entry, entry]


def test_a_deposit_is_paid_and_tagged_by_writers_of_its_accounts_only(server, jane):
    """S10.3: shared to read, John sees the 529 and neither pays into it nor changes or
    deletes a deposit's tag; shared to write, he pays in only from an account he may change."""
    acct, lisa, _ = plan(jane)
    john, john_id = _john(server)
    share(jane, "account", acct["id"], users={john_id: "read"})
    tag = made(make(jane, "Cntrb", accountId=acct["id"], date="2026-02-01", amount="100",
                    contributor=f"person:{lisa['id']}"))  # fmt: skip

    def read_only(r):
        assert r.status_code == 403, r.text
        assert r.json()["errors"][0]["code"] == "share-read-only"

    read_only(make(john, "Cntrb", accountId=acct["id"], date="2026-02-02", amount="5"))
    read_only(change(john, "Cntrb", tag, fiveYear=True))
    read_only(remove(john, "Cntrb", tag))
    share(jane, "account", acct["id"], users={john_id: "write"})
    checking = new_account(jane, name="Checking")
    share(jane, "account", checking["id"], users={john_id: "read"})
    read_only(make(john, "Cntrb", accountId=acct["id"], date="2026-02-03", amount="5",
                   fromAccountId=checking["id"]))  # fmt: skip
    rows = jane.get(f"/ui/api/accounts/{acct['id']}/contributions").json()["rows"]
    assert [(r["id"], r["fiveYear"]) for r in rows] == [(tag["id"], False)]


def test_a_deposit_of_a_dollar_is_tagged_and_one_of_nothing_is_not(jane):
    """S1.8.2: a deposit already there is tagged when it is more than zero, a dollar on the
    bound; a $0 line is no contribution."""
    acct, _, _ = plan(jane)
    dollar = add(jane, acct["id"], "1.00", "2026-03-01")
    assert made(make(jane, "Cntrb", accountId=acct["id"], transactionId=dollar["id"]))["id"]
    nothing = add(jane, acct["id"], "0.00", "2026-03-02")
    refused(make(jane, "Cntrb", accountId=acct["id"], transactionId=nothing["id"]),
            "transactionId", "contribution-not-found",
             msg.text("contribution-not-found"))  # fmt: skip


def test_an_owners_tag_changed_to_no_one_is_refused(jane):
    """S1.8.2, R3.11: a tag naming the owner, changed to a contributor that is no one (a
    person key with no person, the owner's word in another case), is refused; the owner
    named again is no change."""
    acct, _, _ = plan(jane)
    tag = made(make(jane, "Cntrb", accountId=acct["id"], date="2026-02-01", amount="100"))
    assert tag["contributor"] == "owner"
    for who in ("person:None", "OWNER"):
        refused(change(jane, "Cntrb", tag, contributor=who), "contributor",
                "contributor-invalid", msg.text("contributor-invalid"))  # fmt: skip
    again = saved(change(jane, "Cntrb", tag, contributor="owner", fiveYear=True))
    assert (again["contributor"], again["fiveYear"]) == ("owner", True)


def test_a_deleted_or_missing_deposit_is_no_contribution_read_as_the_server(server, jane):
    """S1.8.2: a deposit deleted, or never made, is tagged by no one; read as the server,
    which hides nothing deleted, it is still refused."""
    from moolakata.errors import Problem
    from moolakata.ui.education import ContributionRecord, _contribution_create

    acct, _, _ = plan(jane)
    gone = add(jane, acct["id"], "70.00", "2026-03-01")
    assert remove(jane, "Txn", gone).status_code == 200
    me = SimpleNamespace(id=jane.get("/ui/api/session").json()["user"]["id"])
    for txn_id in (gone["id"], new_id("Txn")):
        body = ContributionRecord(accountId=acct["id"], transactionId=txn_id)
        with server.db.read(unscoped="test") as s, pytest.raises(Problem) as e:
            _contribution_create(SimpleNamespace(s=s, caller=me), new_id("Cntrb"), body)
        (err,) = e.value.errors
        assert (err.field, err.code, err.message) == (
            "transactionId",
            "contribution-not-found",
            msg.text("contribution-not-found"),
        )


# ---- a tag's deposit and contributor, an expense's documents and writers, the goal (S1.8) ----


def test_a_tags_deposit_is_changed_on_the_transactions_tab_each_refused_at_its_field(jane):
    """S1.8.2: a contribution's tag changes who made it and the election; the deposit it tags,
    its day and amount are the transaction's, refused at the field sent."""
    acct, _, _ = plan(jane)
    tag_ = made(make(jane, "Cntrb", accountId=acct["id"], date="2026-02-01", amount="100"))
    other = add(jane, acct["id"], "80.00", "2026-03-02")
    for field, value in (("transactionId", other["id"]), ("date", "2026-02-02"), ("amount", "5")):
        refused(change(jane, "Cntrb", tag_, **{field: value}), field, "contribution-fixed",
                msg.text("contribution-fixed"))  # fmt: skip


def test_an_owners_tag_is_changed_to_a_person_or_a_user_the_writer_sees(server, jane):
    """S1.8.2: the owner's tag changed to a person of the household names them; to a user,
    their own person."""
    acct, lisa, _ = plan(jane)
    john, _ = _john(server)
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    tag_ = made(make(jane, "Cntrb", accountId=acct["id"], date="2026-02-01", amount="100"))
    tag_ = saved(change(jane, "Cntrb", tag_, contributor=f"person:{lisa['id']}"))
    assert (tag_["contributor"], tag_["name"]) == (f"person:{lisa['id']}", "Lisa Doe")
    tag_ = saved(change(jane, "Cntrb", tag_, contributor=f"user:{john_id}"))
    assert (tag_["contributor"], tag_["name"]) == (f"person:{_me(john)}", "John")


def test_a_qualified_expense_of_a_dollar_keeps_its_description_trimmed_or_none(jane):
    """S1.8.3: an expense of a dollar, on the bound of more than zero, is kept; its
    description is listed as typed, trimmed, and one left out is none."""
    acct, _, _ = plan(jane)
    made(make(jane, "QExpn", accountId=acct["id"], date="2026-08-15", kind="books", amount="1"))
    made(make(jane, "QExpn", accountId=acct["id"], date="2026-08-16", kind="books",
              description="  Calculus text ", amount="120"))  # fmt: skip
    v = jane.get(f"/ui/api/accounts/{acct['id']}/withdrawals").json()["expenses"]
    assert [(e["date"], e["amount"], e["description"]) for e in v] == [
        ("2026-08-16", "120.00", "Calculus text"),
        ("2026-08-15", "1.00", None),
    ]


def test_an_expense_is_changed_and_deleted_by_writers_of_its_529_only(server, jane):
    """S10.3: shared to read, John sees the 529's expenses and neither changes nor deletes
    one; shared to write, he changes it."""
    acct, _, _ = plan(jane)
    john, john_id = _john(server)
    share(jane, "account", acct["id"], users={john_id: "read"})
    e = made(make(jane, "QExpn", accountId=acct["id"], date="2026-08-15", kind="tuition",
                  amount="4000"))  # fmt: skip
    for r in (change(john, "QExpn", e, amount="1"), remove(john, "QExpn", e)):
        assert r.status_code == 403, r.text
        assert r.json()["errors"][0]["code"] == "share-read-only"
    path = f"/ui/api/accounts/{acct['id']}/withdrawals"
    assert [(x["id"], x["amount"]) for x in john.get(path).json()["expenses"]] == [
        (e["id"], "4000.00")
    ]
    share(jane, "account", acct["id"], users={john_id: "write"})
    assert saved(change(john, "QExpn", e, amount="4100"))["amount"] == "4100.00"


def test_an_expenses_document_reads_as_it_does_among_the_readers_documents(jane):
    """S1.8.3, S9.3: a document kept with an expense is listed with it, and with the expense's
    save, as the reader's documents list it: what they may do with it and its link, and their
    own tags on it."""
    acct, _, _ = plan(jane)
    e = made(make(jane, "QExpn", accountId=acct["id"], date="2026-08-15", kind="tuition",
                  description="Fall tuition", amount="4000"))  # fmt: skip
    rid = jane.post(
        "/ui/api/documents", files={"file": ("bill.pdf", b"%PDF-1.4 bill", "application/pdf")}
    ).json()["id"]
    saved(attach(jane, rid, e["id"], "expense"))
    saved(edit(jane, "Docmt", f"/ui/api/documents/{rid}", tagIds=[tag(jane, "school")]))

    def document() -> dict:
        items = jane.get("/ui/api/documents").json()["items"]
        return next(r for r in items if r["id"] == rid)

    [doc] = jane.get(f"/ui/api/accounts/{acct['id']}/withdrawals").json()["expenses"][0][
        "documents"
    ]
    assert doc == document()
    assert (doc["tags"], doc["access"]["writable"]) == (["school"], True)
    assert [(x["kind"], x["itemId"], x["access"] is not None) for x in doc["links"]] == [
        ("expense", e["id"], True)
    ]
    e = jane.get(f"/ui/api/accounts/{acct['id']}/withdrawals").json()["expenses"][0]
    assert saved(change(jane, "QExpn", e, amount="4100"))["documents"] == [document()]


def test_the_goal_is_the_active_education_projection_for_the_beneficiary_else_the_first(jane):
    """S1.8.5: of the projections the reader sees, the Goal tab shows the beneficiary's
    education one that is active, else the first made, past any other goal's; it counts the
    others."""
    acct, lisa, _ = plan(jane)
    goal = f"/ui/api/accounts/{acct['id']}/goal"
    sam = made(make(jane, "Persn", name="Sam", sex="male", birthDate="1980-01-01"))
    # Named to list ahead of the education ones: the reader's projections come by name.
    made(make(jane, "Prjct", name="A retirement", goal="retirement",
              builtOn={"kind": "typed", "taxable": 1000},
              inputs={"people": [{"personId": sam["id"], "retireAge": 65}],
                      "contribution": {"taxable": 0, "growth": 0}, "horizonAge": 95,
                      "fees": 0.1}))  # fmt: skip
    school = {
        "goal": "education",
        "builtOn": {"kind": "typed", "amount": 1000},
        "inputs": {
            "beneficiary": {"kind": "person", "id": lisa["id"]},
            **SCHOOLING,
            "monthly": 0,
            "fees": 0.1,
        },
    }
    ids = {}
    # Made a minute apart, in the opposite order to their names.
    for minutes, name in ((0, "Lisa's university"), (1, "Lisa's college")):
        clock.fix(T0 + dt.timedelta(minutes=minutes))
        ids[name] = made(make(jane, "Prjct", name=name, **school))["id"]
    v = jane.get(goal).json()
    assert (v["projection"]["name"], v["others"]) == ("Lisa's university", 1)
    college = ids["Lisa's college"]
    r = jane.post(f"/ui/api/projections/{college}/activate")
    assert r.status_code == 200, r.text
    v = jane.get(goal).json()
    assert (v["projection"]["name"], v["others"]) == ("Lisa's college", 1)
