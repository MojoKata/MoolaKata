"""Who a save may name anew (requirements R3.14, S10.1.7): at every save that names people, an
inactive user's person named anew is refused at that person's field as `person-inactive`, a
person private to another is refused as someone unknown, and one the record already names
saves again. One test a save: a gift plan's receivers, a direct gift's people, a 529's
beneficiary and a contribution's From, a projection's people, beneficiary and savings target's
age-of person, a tax book's dependents, a home's residence periods and a relationship."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import change, make, plan529, saved

from moolakata import clock
from moolakata import words as msg
from moolakata.store.entities.users import User

T0 = dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC)
TYPED = {"kind": "typed", "amount": 500000, "allocation": {"usStocks": 60, "bonds": 40}}
# A retirement's typed amount is one per bucket (S6.5).
TYPED_RET = {"kind": "typed", "taxable": 500000, "allocation": {"usStocks": 60, "bonds": 40}}
SPENT = {"monthly": 0, "fees": 0.1}
SCHOOLING = {"startAge": 18, "schoolYears": 4, "costBasis": "public"}


class Doe:
    """Jane, who saves; Ruth, a user made inactive by `ruth_inactive`; Mia, John's private
    person, whom Jane does not read."""

    def __init__(self, server):
        self.server = server
        make_user(server, "jane", born=1979)
        make_user(server, "john", sex="male")
        make_user(server, "ruth", born=2010)
        self.jane, john = sign_in(server, "jane"), sign_in(server, "john")
        with server.db.tx(unscoped="test") as s:
            self.ruth_id = s.query(User.id).filter(User.username == "ruth").scalar()
            self.ruth = s.get(User, self.ruth_id).personId
            self.jane_id = s.query(User.id).filter(User.username == "jane").scalar()
        r = make(john, "Persn", name="Mia Doe", sex="female", birthDate="2012-01-01", private=True)
        assert r.status_code == 200, r.text
        self.mia = r.json()["id"]
        self.me = self.jane.get("/ui/api/profile").json()["personId"]

    def ruth_inactive(self) -> None:
        with self.server.db.tx(unscoped="test: Ruth made inactive") as s:
            s.get(User, self.ruth_id).active = False


@pytest.fixture
def doe(server):
    clock.fix(T0)
    yield Doe(server)
    clock.fix(None)


def ok(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def inactive_at(r, field: str) -> None:
    """Refused at the field as an inactive user's person, naming her."""
    assert r.status_code == 422, r.text
    errors = [(e["field"], e["code"]) for e in r.json()["errors"]]
    assert (field, "person-inactive") in errors, errors
    [words] = [e["message"] for e in r.json()["errors"] if e["code"] == "person-inactive"]
    assert words == msg.text("person-inactive", {"named": "Ruth"})


def unknown(r) -> None:
    """Refused as someone the saver does not read: never told that they are inactive."""
    assert r.status_code in (404, 422), r.text
    assert "person-inactive" not in r.text


def test_a_gift_plans_receivers(doe):
    plan = {"occasion": "custom", "name": "Graduation", "month": 6, "day": 5}
    kept = ok(make(doe.jane, "GfPln", receivers=[doe.ruth], **plan))
    doe.ruth_inactive()
    row = doe.jane.get(f"/ui/api/gift-plans/{kept['id']}").json()
    assert saved(change(doe.jane, "GfPln", row, notes="Cap and gown"))["notes"] == "Cap and gown"
    inactive_at(make(doe.jane, "GfPln", receivers=[doe.ruth, doe.me], **plan), "receivers")
    unknown(make(doe.jane, "GfPln", receivers=[doe.mia], **plan))


def test_a_direct_gifts_people(doe):
    kept = ok(make(doe.jane, "Gift", description="Kite", people=[doe.ruth]))
    doe.ruth_inactive()
    assert saved(change(doe.jane, "Gift", kept, description="Red kite"))["description"] == (
        "Red kite"
    )
    inactive_at(make(doe.jane, "Gift", description="Scarf", people=[doe.ruth]), "people")
    unknown(make(doe.jane, "Gift", description="Scarf", people=[doe.mia]))


def _a529(c, name: str) -> str:
    return ok(make(c, "Acct", name=name, type="529", institution="my529"))["id"]


def test_a_529s_beneficiary_and_a_contributions_from(doe):
    a = _a529(doe.jane, "Ruth's 529")
    saved(plan529(doe.jane, a, planName="my529", beneficiaryId=doe.ruth))
    gift = ok(make(doe.jane, "Cntrb", accountId=a, date="2026-02-01", amount="300",
                   contributor=f"person:{doe.ruth}"))  # fmt: skip
    doe.ruth_inactive()
    plan = saved(plan529(doe.jane, a, planName="my529 Plus"))
    assert (plan["planName"], plan["beneficiaryId"]) == ("my529 Plus", doe.ruth)
    assert saved(change(doe.jane, "Cntrb", gift, fiveYear=True))["fiveYear"] is True
    b = _a529(doe.jane, "Another 529")
    inactive_at(plan529(doe.jane, b, planName="my529", beneficiaryId=doe.ruth), "beneficiaryId")
    unknown(plan529(doe.jane, b, planName="my529", beneficiaryId=doe.mia))
    new = {"accountId": a, "date": "2026-03-01", "amount": "100"}
    inactive_at(make(doe.jane, "Cntrb", contributor=f"person:{doe.ruth}", **new), "contributor")
    unknown(make(doe.jane, "Cntrb", contributor=f"person:{doe.mia}", **new))


def _retire(c, *people):
    inputs = {
        "people": [{"personId": p, "retireAge": 65} for p in people],
        "contribution": {"taxable": 1000, "growth": 3},
        "horizonAge": 95,
        "fees": 0.1,
    }
    return make(c, "Prjct", name="Retire", goal="retirement", builtOn=TYPED_RET, inputs=inputs)


def _college(c, who: str):
    inputs = {"beneficiary": {"kind": "person", "id": who}, **SCHOOLING, **SPENT}
    return make(c, "Prjct", name="College", goal="education", builtOn=TYPED, inputs=inputs)


def _car(c, who: str):
    inputs = {"target": 1000, "date": "2070-01-01", "until": {"age": 50, "personId": who},
              **SPENT}  # fmt: skip
    return make(c, "Prjct", name="Car", goal="savings", builtOn=TYPED, inputs=inputs)


@pytest.mark.parametrize(
    ("made", "field"),
    [
        (lambda c, who, me: _retire(c, me, who), "inputs.people.1.personId"),
        (lambda c, who, me: _college(c, who), "inputs.beneficiary"),
        (lambda c, who, me: _car(c, who), "inputs.until.personId"),
    ],
    ids=["retirement", "education", "savings-until"],
)
def test_a_projections_people(doe, made, field):
    kept = ok(made(doe.jane, doe.ruth, doe.me))
    doe.ruth_inactive()
    row = doe.jane.get(f"/ui/api/projections/{kept['id']}").json()
    assert saved(change(doe.jane, "Prjct", row, name="Again"))["name"] == "Again"
    inactive_at(made(doe.jane, doe.ruth, doe.me), field)
    unknown(made(doe.jane, doe.mia, doe.me))


def test_a_tax_books_dependents(doe):
    book = ok(make(doe.jane, "TaxBk", year=2026, filers=[doe.jane_id]))
    kept = ok(make(doe.jane, "TxDep", bookId=book["id"], personId=doe.ruth))
    doe.ruth_inactive()
    assert saved(change(doe.jane, "TxDep", kept, months=6))["months"] == 6
    other = ok(make(doe.jane, "TaxBk", year=2025, filers=[doe.jane_id]))
    inactive_at(make(doe.jane, "TxDep", bookId=other["id"], personId=doe.ruth), "personId")
    unknown(make(doe.jane, "TxDep", bookId=other["id"], personId=doe.mia))


def test_a_homes_residence_periods(doe):
    home = ok(make(doe.jane, "Acct", name="Home", type="real-estate"))
    it = ok(make(doe.jane, "Item", accountId=home["id"], name="1428 Elm St",
                 acquiredOn="2020-03-15", costBasis="560000"))  # fmt: skip
    period = {"itemId": it["id"], "fromDate": "2021-01-01"}
    kept = ok(make(doe.jane, "RsPrd", personId=doe.ruth, **period))
    doe.ruth_inactive()
    again = saved(change(doe.jane, "RsPrd", {**kept, "itemId": it["id"]}, toDate="2022-12-30"))
    assert (again["personId"], again["toDate"]) == (doe.ruth, "2022-12-30")
    inactive_at(make(doe.jane, "RsPrd", personId=doe.ruth, **period), "personId")
    unknown(make(doe.jane, "RsPrd", personId=doe.mia, **period))


def test_a_relationship(doe):
    kept = ok(make(doe.jane, "Rltn", person1Id=doe.me, person2Id=doe.ruth, relation="friend"))
    doe.ruth_inactive()
    assert saved(change(doe.jane, "Rltn", kept, fromDate="2020-04-02"))["fromDate"] == (
        "2020-04-02"
    )
    inactive_at(make(doe.jane, "Rltn", person1Id=doe.me, person2Id=doe.ruth,
                     relation="colleague"), "person2Id")  # fmt: skip
    unknown(make(doe.jane, "Rltn", person1Id=doe.me, person2Id=doe.mia, relation="friend"))
