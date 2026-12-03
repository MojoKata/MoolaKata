"""One person, once (requirements S10.10.3): a person added under a name already here, ignoring
case, is refused at the name, unless both have birth years and they differ; the refusal says
who it is and whether the caller sees them."""

import pytest
from conftest import make_user, sign_in
from edits import make
from test_people import T0, add

from moolakata import clock
from moolakata.errors import Problem
from moolakata.store.entities.users import User
from moolakata.ui.deps import Caller
from moolakata.ui.gifts import refuse_clash


@pytest.fixture
def two(server):
    clock.fix(T0)
    make_user(server, "jane", admin=False)
    make_user(server, "john", sex="male")
    yield sign_in(server, "jane"), sign_in(server, "john")
    clock.fix(None)


def test_a_name_already_here_is_refused_at_the_name_unless_birth_years_tell_them_apart(two):
    jane, john = two
    add(jane, "Ruth Doe", birthYear=1950)
    r = make(john, "Persn", name="ruth doe", sex="female")
    assert r.status_code == 409, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("name", "person-exists", "Ruth Doe is already here.")
    ]
    # The same birth year doesn't tell them apart; a different one does, unasked.
    assert make(john, "Persn", name="Ruth Doe", sex="female", birthYear=1950).status_code == 409
    other = make(john, "Persn", name="Ruth Doe", sex="female", birthYear=1980)
    assert other.status_code == 200, other.text


def test_the_clash_refusal_names_the_person_and_whether_the_caller_sees_them(server, two):
    """The refusal's own words and the person it carries: one the caller sees is only named;
    one kept private from them says how to go on (Ask to share, or both birth years)."""
    jane, john = two
    seen = add(jane, "Sam Doe", "male")
    hidden = add(jane, "Ruth Doe", private=True)
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(user=john_id) as s:
        c = Caller(s.get(User, john_id), None, False)
        found = {}
        for name in ("sam doe", "RUTH DOE"):
            with pytest.raises(Problem) as e:
                refuse_clash(s, c, name, None)
            found[name] = e.value
    p = found["sam doe"]
    assert (p.status, p.code, p.detail) == (409, "person-exists", "Sam Doe is already here.")
    assert [(x.field, x.code, x.message) for x in p.errors] == [
        ("name", "person-exists", "Sam Doe is already here.")
    ]
    assert p.extra == {
        "person": {
            "id": seen["id"],
            "name": "Sam Doe",
            "visible": True,
            "private": False,
            "createdBy": "Jane",
        }
    }
    p = found["RUTH DOE"]
    assert (p.status, p.code, p.detail) == (
        409,
        "person-exists",
        "Ruth Doe is already here. Ask to share them, or give both birth years to tell them apart.",
    )
    assert [(x.field, x.code, x.message) for x in p.errors] == [
        ("name", "person-exists", "Ruth Doe is already here.")
    ]
    assert p.extra == {
        "person": {
            "id": hidden["id"],
            "name": "Ruth Doe",
            "visible": False,
            "private": True,
            "createdBy": "Jane",
        }
    }
