"""One person, once (requirements S10.10.3): a person added under a name already here, ignoring
case, is refused at the name, unless both have birth dates and they differ; the refusal names
who it is."""

import pytest
from conftest import make_user, sign_in
from edits import make
from test_people import T0, add

from moolakata import clock
from moolakata import words as msg
from moolakata.errors import Problem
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
    add(jane, "Ruth Doe", birthDate="1950-01-01")
    r = make(john, "Persn", name="ruth doe", sex="female")
    assert r.status_code == 409, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("name", "person-exists", msg.text("person-exists", {"name": "Ruth Doe"}))
    ]
    # The same birth date doesn't tell them apart; a different one does, unasked.
    assert (
        make(john, "Persn", name="Ruth Doe", sex="female", birthDate="1950-01-01").status_code
        == 409
    )
    other = make(john, "Persn", name="Ruth Doe", sex="female", birthDate="1980-01-01")
    assert other.status_code == 200, other.text


def test_the_clash_refusal_names_the_person_alone_whether_or_not_the_caller_sees_them(server, two):
    """S10.10.3: the refusal is the name's, at the name, the same for a person the caller sees
    and one kept private from them: nothing more of them, the dialog asking `/persons/clash`
    who it is."""
    jane, john = two
    add(jane, "Sam Doe", "male")
    add(jane, "Ruth Doe", private=True)
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(user=john_id) as s:
        found = {}
        for name in ("sam doe", "RUTH DOE"):
            with pytest.raises(Problem) as e:
                refuse_clash(s, name, None)
            found[name] = e.value
    for name, p in (("Sam Doe", found["sam doe"]), ("Ruth Doe", found["RUTH DOE"])):
        words = msg.text("person-exists", {"name": name})
        assert (p.status, p.code, p.detail, p.extra) == (409, "person-exists", words, {})
        assert [(x.field, x.code, x.message) for x in p.errors] == [
            ("name", "person-exists", words)
        ]
