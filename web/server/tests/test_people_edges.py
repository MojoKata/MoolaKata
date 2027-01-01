"""People, relationships and the family tree at their edges (requirements S10.10): each
refusal at its field with its code and words, what no longer is or isn't the caller's, and
what is worked out for no one."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import change, make, new_id, remove, saved
from sqlalchemy import select, text
from test_people import T0, add, me, relate

from moolakata import clock, people, settings
from moolakata import words as msg
from moolakata import words as table
from moolakata.errors import FieldError, Problem
from moolakata.ids import SYSTEM
from moolakata.people import tree
from moolakata.store.entities.education import (
    Gift,
    GiftPerson,
    GiftPlan,
    GiftPlanReceiver,
    Person,
    Relationship,
)
from moolakata.store.entities.links import Link
from moolakata.store.entities.users import User
from moolakata.ui.gifts import check_person_fields
from moolakata.ui.people import PersonRecord


def _plan_for(s, person_id: str) -> GiftPlanReceiver:
    """A birthday gift plan naming the person as its receiver: its receiver's row."""
    gp = GiftPlan(id=new_id("GfPln"), occasion="birthday")
    s.add(gp)
    s.flush()
    return GiftPlanReceiver(planId=gp.id, personId=person_id, createdAt=clock.now())


@pytest.fixture
def two(server):
    clock.fix(T0)
    make_user(server, "jane", admin=False)
    make_user(server, "john", sex="male")
    yield sign_in(server, "jane"), sign_in(server, "john")
    clock.fix(None)


def refused(r, field, code, words, status=422):
    assert r.status_code == status, r.text
    e = r.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (field, code, words)


def problem(r, status, code, words):
    assert r.status_code == status, r.text
    assert (r.json()["code"], r.json()["detail"]) == (code, words)


# ---- A person's fields (S10.10.1) ----


@pytest.mark.parametrize(
    ("fields", "field", "code", "words"),
    [
        ({"name": ""}, "name", "name-required", msg.text("name-required")),
        ({"name": " "}, "name", "name-required", msg.text("name-required")),
        ({"name": "Ruth\tDoe"}, "name", "name-not-one-line", table.text("name-not-one-line")),
        ({"name": "A" * 81}, "name", "name-too-long", msg.text("name-too-long", {"most": 80})),
        ({"sex": "other"}, "sex", "sex-invalid", msg.text("sex-invalid")),
        ({"birthDate": "2000-13-01"}, "birthDate", "input.value-not-date",
         msg.text("input.value-not-date")),
        ({"birthDate": "2000-05-32"}, "birthDate", "input.value-not-date",
         msg.text("input.value-not-date")),
        ({"birthDate": "2001-02-29"}, "birthDate", "input.value-not-date",
         msg.text("input.value-not-date")),
        ({"birthDate": "1905-12-31"}, "birthDate", "birth-date-invalid",
         msg.text("birth-date-invalid")),
        ({"birthDate": "2026-10-14"}, "birthDate", "birth-date-invalid",
         msg.text("birth-date-invalid")),
        ({"diedOn": "2026-10-14"}, "diedOn", "died-on-invalid",
         msg.text("died-on-invalid")),
        ({"birthDate": "1950-01-01", "diedOn": "1949-12-31"}, "diedOn", "died-on-invalid",
         msg.text("died-on-invalid")),
    ],
)  # fmt: skip
def test_a_persons_fields_are_refused_at_their_field(two, fields, field, code, words):
    """S10.10.1: each refusal at its field. A blank name, empty or spaces, is refused, never
    read as another (R3.11)."""
    jane, _ = two
    body = {"name": "Ruth Doe", "sex": "female", **fields}
    refused(make(jane, "Persn", **body), field, code, words)


@pytest.mark.parametrize(
    "ch",
    ["\x80", "\x85", "\x9f", "\u2028", "\u2029"],
    ids=["C1 first", "next line", "C1 last", "line separator", "paragraph separator"],
)
def test_a_name_holding_a_unicode_line_break_or_c1_control_is_not_one_line(two, ch):
    """S10.1.1: a name is one line without control characters: a C1 control (U+0080 to
    U+009F, next line among them) or a line or paragraph separator, which break a line
    wherever the name shows, is refused as an ASCII one is; a name another server sent takes
    a space for it. A no-break space, just past the C1 controls, is no line break."""
    jane, _ = two
    refused(make(jane, "Persn", name=f"Ruth{ch}Doe", sex="female"), "name", "name-not-one-line",
            table.text("name-not-one-line"))  # fmt: skip
    assert people.one_line(f"Ruth{ch}{ch}Doe") == "Ruth Doe"
    assert people.CONTROL.search("Ruth\xa0Doe") is None


def test_a_persons_fields_refused_together_lead_with_the_first():
    """A person's fields are checked all at once, each refusal at its field, and the refusal's
    own code and words are the first field's."""
    body = PersonRecord(name="Ruth\nDoe", sex="other", birthDate="2000-01-01")
    clock.fix(T0)
    try:
        with pytest.raises(Problem) as e:
            check_person_fields(body)
    finally:
        clock.fix(None)
    p = e.value
    assert (p.status, p.code, p.detail) == (
        422,
        "name-not-one-line",
        table.text("name-not-one-line"),
    )
    assert [(x.field, x.code, x.message) for x in p.errors] == [
        ("name", "name-not-one-line", table.text("name-not-one-line")),
        ("sex", "sex-invalid", msg.text("sex-invalid")),
    ]


def test_a_persons_fields_take_their_edges(two):
    jane, _ = two
    ruth = add(jane, "A" * 80, birthDate="1906-01-01", diedOn="2026-10-13")
    assert (ruth["birthDate"], ruth["diedOn"]) == ("1906-01-01", "2026-10-13")
    # Born today, and died the day they were born: both bounds' other ends.
    sam = add(jane, "Sam Doe", "male", birthDate="2026-10-13", diedOn="2026-10-13")
    assert (sam["birthDate"], sam["diedOn"]) == ("2026-10-13", "2026-10-13")


@pytest.mark.parametrize("notes", [None, "", "Size 8 shoes.\nCollects blue glass.", "x" * 20000])
def test_a_persons_notes_are_kept_as_typed_and_blank_is_none(two, notes):
    """S10.10.1: a person's notes are free text of up to 20,000 characters, kept as typed,
    line breaks and all; a blank is none."""
    jane, _ = two
    ruth = add(jane, "Ruth Doe", notes=notes)
    assert ruth["notes"] == (notes or None)
    again = saved(change(jane, "Persn", ruth, notes=notes))
    assert again["notes"] == (notes or None)


def test_a_persons_notes_past_20000_characters_are_refused_at_their_field(two):
    jane, _ = two
    refused(make(jane, "Persn", name="Ruth Doe", sex="female", notes="x" * 20001), "notes",
            "notes-too-long", msg.text("notes-too-long"))  # fmt: skip


def test_only_whoever_added_a_person_makes_them_private(two, admin_client):
    """S10.10.2: an admin changes anyone's person, but making them private is their creator's."""
    jane, _ = two
    ruth = add(jane, "Ruth Doe")
    seen = admin_client.get(f"/ui/api/persons/{ruth['id']}").json()
    refused(change(admin_client, "Persn", seen, private=True), "private", "private-not-creator",
            msg.text("private-not-creator"))  # fmt: skip
    got = saved(change(admin_client, "Persn", seen, birthDate="1950-01-01"))
    assert got["birthDate"] == "1950-01-01"


def test_a_new_persons_sex_is_one_of_the_two(db):
    """S10.10.1: the store's own maker refuses any other, at the field."""
    with db.tx(unscoped="test") as s, pytest.raises(Problem) as e:
        people.make(s, "Ruth", "other", owner_id=SYSTEM)
    assert (e.value.status, [(x.field, x.code) for x in e.value.errors]) == (
        422,
        [("sex", "sex-invalid")],
    )


# ---- Who reads and changes a person (S10.10.1, S10.10.2) ----


def _ids(s, *usernames):
    return [s.scalars(select(User.id).where(User.username == n)).one() for n in usernames]


def test_a_user_reads_the_households_people_by_name_and_owns_those_they_may_change(server, two):
    """S10.10.2: everyone but the people private to others, by name; *owner* of themself
    and of those they added who aren't users, *read* of any other."""
    with server.db.tx(unscoped="test") as s:
        jane, john = _ids(s, "jane", "john")
        for name, owner, private in (("Zed Doe", jane, False), ("Mia Doe", john, True),
                                     ("Abe Doe", john, False)):  # fmt: skip
            people.make(s, name, "female", owner).private = private
        s.flush()
        mine = {"Abe Doe", "Jane", "John", "Mia Doe", "Zed Doe"}
        seen = [(p.name, how) for p, how in people.visible(s, jane) if p.name in mine]
    assert seen == [("Abe Doe", "read"), ("Jane", "owner"), ("John", "read"), ("Zed Doe", "owner")]


def test_what_offers_people_leaves_out_one_private_to_another_and_an_inactive_users(server, two):
    """R3.14, S10.1.7: what offers people for something new (the household's people, which
    every picker reads, and a tax book's dependents to add) leaves out a person private to
    another and an inactive user's person; one a record already names still opens by id, and
    the record saves again keeping them."""
    jane, _ = two
    make_user(server, "ruth")
    with server.db.tx(unscoped="test") as s:
        jane_id, john_id, ruth_id = _ids(s, "jane", "john", "ruth")
        people.make(s, "Mia Doe", "female", john_id).private = True
        people.make(s, "Abe Doe", "female", john_id)
        ruth_person = s.get(Person, s.get(User, ruth_id).personId)
        ruth_pid, ruth_name = ruth_person.id, ruth_person.name
    known = relate(jane, me(jane), ruth_pid, "friend")
    with server.db.tx(unscoped="test: Ruth made inactive") as s:
        s.get(User, ruth_id).active = False
    offered = [p["name"] for p in jane.get("/ui/api/persons").json()["items"]]
    assert "Abe Doe" in offered and "Mia Doe" not in offered and ruth_name not in offered
    with server.db.read(user=jane_id) as s:
        assert ruth_pid not in {p.id for p, _ in people.choosable(s, jane_id)}
        assert ruth_pid in {p.id for p, _ in people.visible(s, jane_id)}
    r = make(jane, "TaxBk", year=2026, filers=[jane_id])
    assert r.status_code == 200, r.text
    path = f"/ui/api/tax-books/{r.json()['id']}/dependent-candidates"
    named = [x["name"] for x in jane.get(path).json()["items"]]
    assert "Abe Doe" in named and "Mia Doe" not in named and ruth_name not in named
    # Named already: she opens, and the relationship naming her saves again keeping her.
    r = jane.get(f"/ui/api/persons/{ruth_pid}")
    assert (r.status_code, r.json()["name"]) == (200, ruth_name)
    kept = saved(change(jane, "Rltn", known, fromDate="2020-04-02"))
    assert (kept["person2"]["id"], kept["fromDate"]) == (ruth_pid, "2020-04-02")


def test_a_person_unseen_is_not_found_and_one_seen_but_not_theirs_is_read_only(server, two):
    """S10.10.2: whatever session asks, a person the user doesn't read is not found, and
    one they read but may not change is refused with who changes them."""
    with server.db.tx(unscoped="test") as s:
        jane, john = _ids(s, "jane", "john")
        zed, mia = (
            people.make(s, "Zed Doe", "male", jane),
            people.make(s, "Mia Doe", "female", jane),
        )
        mia.private = True
        s.flush()
        assert people.get(s, john, zed.id) is zed
        assert people.get(s, jane, zed.id, change=True) is zed
        refusals = []
        for person, change in ((mia.id, False), (new_id("Persn"), False), (zed.id, True)):
            with pytest.raises(Problem) as e:
                people.get(s, john, person, change)
            refusals.append((e.value.status, e.value.code, e.value.detail))
    assert refusals == [
        (404, "resource-not-found", msg.text("resource-not-found")),
        (404, "resource-not-found", msg.text("resource-not-found")),
        (403, "person-read-only", msg.text("person-read-only")),
    ]


def test_a_users_death_is_recorded_by_an_admin_never_by_another_user(server, two, admin_client):
    """S10.10.2: a user's death is recorded by an admin. Another user who isn't an admin is
    refused, the one who added the person before they became a user too: Jane added Kim,
    who then joined; Jane and John may not record Kim's death, nor Jane John's, and the
    admin may."""
    jane, john = two
    kim = add(jane, "Kim Doe")
    u = make_user(server, "kim")
    with server.db.tx(unscoped="test") as s:
        s.get(User, u.id).personId = kim["id"]
    words = msg.text("person-read-only")
    for c, person in ((jane, kim["id"]), (john, kim["id"]), (jane, me(john))):
        seen = c.get(f"/ui/api/persons/{person}").json()
        r = change(c, "Persn", seen, diedOn="2026-10-01")
        assert (r.status_code, r.json()["code"]) == (403, "save-refused"), r.text
        assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
            (None, "person-read-only", words)
        ]
    seen = admin_client.get(f"/ui/api/persons/{kim['id']}").json()
    assert saved(change(admin_client, "Persn", seen, diedOn="2026-10-01"))["diedOn"] == "2026-10-01"
    assert jane.get(f"/ui/api/persons/{kim['id']}").json()["diedOn"] == "2026-10-01"


def test_a_users_birth_date_is_their_persons_and_no_user_has_none(server):
    """S10.10.1: a user's birth date is their person's."""
    make_user(server, "jane", born=1979)
    make_user(server, "john", sex="male")
    with server.db.read(unscoped="test") as s:
        jane, john = _ids(s, "jane", "john")
        born = [people.birth_date(s, u) for u in (jane, john, "Usr_nobody")]
    assert born == [dt.date(1979, 1, 1), None, None]


# ---- Joining and asking to share (S10.10.1, S10.10.3) ----


def test_only_a_remote_user_is_joined_to_a_person(server, two):
    jane, john = two
    ruth = add(jane, "Ruth Doe")
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    for user_id in (john_id, "Usr_nobody"):
        r = jane.post(f"/ui/api/persons/{ruth['id']}/join", json={"userId": user_id})
        problem(r, 404, "resource-not-found", msg.text("resource-not-found"))


def test_a_user_not_offered_is_never_joined(db):
    """S10.10.1: only one of the users `may_join` offers is joined; any other is refused."""
    with db.tx(unscoped="test") as s:
        p = people.make(s, "Ruth", "female", owner_id=SYSTEM)
        with pytest.raises(Problem) as e:
            people.join(s, "Usr_nobody", p, object())
    assert (e.value.status, e.value.code, e.value.detail) == (
        409,
        "user-cannot-join",
        msg.text("user-cannot-join"),
    )


def _user(s, name: str, username: str, person_id: str | None = None, remote: bool = True):
    """A user by this name, of a linked server unless `remote` is false, with a person of
    its own (no creator, as a linked server's user is given) unless one is named."""
    link = None
    if remote:
        link = Link(
            createdById=SYSTEM,
            id=new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
        )
        s.add(link)
        s.flush()
    u = User(id=new_id("User"), personId=person_id or people.make(s, name, "male", SYSTEM).id,
             username=username, displayName=name, linkId=link and link.id,
             remoteId=link and username, alertEmails="none")  # fmt: skip
    s.add(u)
    s.flush()
    return u


def test_a_person_is_offered_the_remote_users_of_their_name_whose_own_person_is_bare(
    server, two, admin_client
):
    """S10.10.1: someone who may change a person who isn't a user is offered the linked
    servers' live users of that name whose person is still their own, added by no one and
    named by nothing here; never a local user, a removed one, one already joined to another
    person (seen or not) or one whose person a gift plan names. No one is offered for a
    person who is a user, nor to someone who can't change the person."""
    jane, john = two
    bart = add(jane, "Bart Doe", "male", birthDate="1980-01-01")["id"]
    with server.db.tx(unscoped="test") as s:
        jane_id, john_id = (
            s.scalars(select(User.id).where(User.username == n)).one() for n in ("jane", "john")
        )
        offered = _user(s, "Bart Doe", "bart1")
        _user(s, "Bart Doe", "bart2").mark_deleted(SYSTEM)
        named = _user(s, "Bart Doe", "bart3")
        s.add(_plan_for(s, named.personId))
        for private in (False, True):
            theirs = people.make(s, "Bart Doe", "male", john_id, dt.date(1970 + private, 1, 1))
            theirs.private = private
            _user(s, "Bart Doe", f"bart{4 + private}", theirs.id)
        local = _user(s, "Bart Doe", "bartdoe", remote=False)
        local_person, offered_id = local.personId, offered.id
    assert [u["id"] for u in jane.get(f"/ui/api/persons/{bart}").json()["sameAs"]] == [offered_id]
    assert john.get(f"/ui/api/persons/{bart}").json()["sameAs"] == [], "John cannot change Bart"
    assert admin_client.get(f"/ui/api/persons/{local_person}").json()["sameAs"] == []
    # Whatever session asks, as the server does: a removed user is never offered.
    with server.db.tx(unscoped="test") as s:
        assert [u.id for u in people.may_join(s, jane_id, s.get(Person, bart))] == [offered_id]


def test_a_joined_remote_users_own_person_is_removed_by_whoever_joined_them(server, two):
    """S10.10.1: the remote user is the person here from then on, and their own person goes,
    removed by the one who joined them."""
    jane, _ = two
    bart = add(jane, "Bart Doe", "male")["id"]
    with server.db.tx(unscoped="test") as s:
        jane_id = s.scalars(select(User.id).where(User.username == "jane")).one()
        remote = _user(s, "Bart Doe", "bart1")
        remote_id, own = remote.id, remote.personId
    r = jane.post(f"/ui/api/persons/{bart}/join", json={"userId": remote_id})
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        gone = s.get(Person, own)
        assert (s.get(User, remote_id).personId, gone.deleted, gone.deletedById) == (
            bart,
            True,
            jane_id,
        )


def test_a_remote_user_whose_person_anything_here_names_is_offered_to_no_one(
    server, two, admin_client
):
    """S10.10.1, S10.2: whether anything here names a remote user's own person is the
    server's to say, not the asker's: an admin, who changes any person but reads only what
    is shared with them, is never offered, nor can join, one whose person Jane's gift plan
    names, so her plan never names a removed person (See GH #737)."""
    jane, _ = two
    bart = add(jane, "Bart Doe", "male")["id"]
    with server.db.tx(unscoped="test") as s:
        offered, named = _user(s, "Bart Doe", "bart1"), _user(s, "Bart Doe", "bart2")
        s.add(_plan_for(s, named.personId))
        offered_id, named_id, named_person = offered.id, named.id, named.personId
    seen = admin_client.get(f"/ui/api/persons/{bart}").json()
    assert [u["id"] for u in seen["sameAs"]] == [offered_id]
    r = admin_client.post(f"/ui/api/persons/{bart}/join", json={"userId": named_id})
    problem(r, 409, "user-cannot-join", msg.text("user-cannot-join"))
    with server.db.read(unscoped="test") as s:
        assert not s.get(Person, named_person).deleted


def test_a_relationship_the_asker_cant_read_still_names_a_remote_users_person(server, two):
    """S10.10.1, S10.10.4: whether anything names a remote user's own person is read as the
    server: a relationship between it and John's private person, which Jane can't read, still
    names it, so Jane is offered only the other (See GH #737)."""
    jane, _ = two
    bart = add(jane, "Bart Doe", "male")["id"]
    with server.db.tx(unscoped="test") as s:
        john_id = s.scalars(select(User.id).where(User.username == "john")).one()
        offered, named = _user(s, "Bart Doe", "bart1"), _user(s, "Bart Doe", "bart2")
        hidden = people.make(s, "Kit Doe", "female", john_id)
        hidden.private = True
        _rel(s, named.personId, hidden.id, "friend")
        offered_id = offered.id
    assert [u["id"] for u in jane.get(f"/ui/api/persons/{bart}").json()["sameAs"]] == [offered_id]


def test_a_person_is_bare_until_a_live_gift_plan_gift_or_relationship_names_them(server, two):
    """S10.10.1: a remote user's own person is joined away only while nothing here names it:
    a gift plan for them, a gift to or from them, or a relationship on either side. A removed
    one, or one naming someone else, leaves them bare."""
    with server.db.tx(unscoped="test") as s:
        jane = s.scalars(select(User).where(User.username == "jane")).one()

        def named_by(kind: str, person_id: str, removed: bool = False) -> None:
            if kind == "plan":
                row = _plan_for(s, person_id)
            elif kind == "gift":
                gift = Gift(id=new_id("Gift"), ownerId=jane.id, description="Scarf")
                s.add(gift)
                s.flush()
                row = GiftPerson(giftId=gift.id, personId=person_id, createdAt=clock.now())
            else:
                # A child runs from the parent, so either side can be the person's.
                ends = (person_id, people.make(s, "Pat Doe", "female", owner_id=SYSTEM).id)
                first, second = ends if kind == "first" else ends[::-1]
                row = Relationship(
                    id=new_id("Rltn"), person1Id=first, person2Id=second, relation="child"
                )
            if removed:
                row.mark_deleted(jane.id)
            s.add(row)
            s.flush()

        kinds = ("plan", "gift", "first", "second")
        sam, bare = (people.make(s, n, "male", owner_id=SYSTEM).id for n in ("Sam Doe", "Bart Doe"))
        for kind in kinds:
            named_by(kind, sam)
            named_by(kind, bare, removed=True)
        assert people._bare(s, bare)
        for kind in kinds:
            person = people.make(s, "Bart Doe", "male", owner_id=SYSTEM).id
            named_by(kind, person)
            assert not people._bare(s, person), kind


def test_a_new_user_named_as_a_user_here_is_a_person_of_their_own_added_by_their_inviter(
    server, two, admin_client
):
    """S10.10.1: a new local user becomes a person here of their name only if that person
    isn't a user; named as a user here, they are a new person, whose creator (S10.10.2) is
    whoever invited them."""
    jane, _ = two
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://money.home.lan", SYSTEM)
    jane2 = make(admin_client, "User", displayName="Jane", username="jane2",
                 email="jane2@home.lan", sex="female")  # fmt: skip
    assert jane2.status_code == 200, jane2.text
    with server.db.read(unscoped="test") as s:
        person = s.get(User, jane2.json()["id"]).personId
    assert person != me(jane)
    row = admin_client.get(f"/ui/api/persons/{person}").json()
    admin = admin_client.get("/ui/api/session").json()["user"]["displayName"]
    assert (row["name"], row["createdBy"]) == ("Jane", admin)


def test_one_person_once_reads_everyone_of_the_name_but_the_removed_whoever_asks(server, two):
    """S10.10.3: the check reads as the server, so it finds a person private to someone
    else, ignoring case and the spaces around a name, with who added them; a removed one is
    no longer here, and the person being changed is left out."""
    with server.db.tx(unscoped="test") as s:
        jane, _ = _ids(s, "jane", "john")
        theirs = people.make(s, "Ruth Doe", "female", jane, dt.date(1950, 1, 1))
        theirs.private = True
        nobodys = people.make(s, "ruth doe", "female", SYSTEM, dt.date(1960, 1, 1))
        people.make(s, "RUTH DOE", "female", jane).mark_deleted(jane)
        s.flush()
        found = people.same_name(s, "  Ruth DOE ")
        but = people.same_name(s, "Ruth Doe", exclude=nobodys.id)
    assert sorted(found, key=lambda n: n.birthDate) == [
        people.Named(theirs.id, "Ruth Doe", dt.date(1950, 1, 1), True, jane, "Jane"),
        people.Named(nobodys.id, "ruth doe", dt.date(1960, 1, 1), False, SYSTEM, "System"),
    ]
    assert [n.id for n in but] == [theirs.id]


def test_asking_to_share_a_person_already_seen_or_not_there(two):
    jane, john = two
    mine = add(jane, "Ruth Doe", private=True)
    assert jane.post(f"/ui/api/persons/{mine['id']}/ask-to-share").json() == {"asked": False}
    for pid in (new_id("Persn"), add(jane, "Sam Doe", "male")["id"]):
        problem(
            john.post(f"/ui/api/persons/{pid}/ask-to-share"),
            404,
            "resource-not-found",
            msg.text("resource-not-found"),
        )


def test_a_new_person_of_a_name_here_is_added_once_both_birth_dates_tell_them_apart(two):
    """S10.10.3: a name already here is a different person only once both have birth dates
    and they differ, then added as it is; *a different person* without them is refused at the
    birth date with what tells them apart."""
    jane, _ = two
    add(jane, "Ruth Doe", birthDate="1950-01-01")
    assert add(jane, "ruth doe", birthDate="1960-01-01")["birthDate"] == "1960-01-01"
    refused(make(jane, "Persn", name="Ruth Doe", sex="female", differentPerson=True),
            "birthDate", "birth-date-not-distinct",
            msg.text("birth-date-not-distinct"))  # fmt: skip


def test_a_person_renamed_to_a_name_here_is_refused_unless_both_birth_dates_tell_them_apart(two):
    """S10.10.3: renaming a person to the name of someone else here is refused at the name,
    the same as adding them; a birth date differing from theirs tells the two apart."""
    jane, _ = two
    add(jane, "Ruth Doe", birthDate="1950-01-01")
    lisa = add(jane, "Lisa Doe")
    refused(change(jane, "Persn", lisa, name="Ruth Doe"), "name", "person-exists",
            msg.text("person-exists", {"name": "Ruth Doe"}), 409)  # fmt: skip
    ruth = saved(change(jane, "Persn", lisa, name="Ruth Doe", birthDate="1960-01-01"))
    assert (ruth["id"], ruth["name"], ruth["birthDate"]) == (lisa["id"], "Ruth Doe", "1960-01-01")


def test_a_removed_person_or_relationship_names_who_removed_it(server, two):
    """S10.8: what is removed keeps who removed it."""
    jane, _ = two
    uid = jane.get("/ui/api/session").json()["user"]["id"]
    lisa = add(jane, "Lisa Doe")
    pal = relate(jane, me(jane), add(jane, "Bart Doe", "male")["id"], "friend")
    assert remove(jane, "Persn", lisa).status_code == 200
    assert remove(jane, "Rltn", pal).status_code == 200
    with server.db.read(unscoped="test") as s:
        gone = [s.get(Person, lisa["id"]), s.get(Relationship, pal["id"])]
        assert [(x.deleted, x.deletedById) for x in gone] == [(True, uid), (True, uid)]


# ---- Relationships (S10.10.4) ----


def test_a_relationship_is_refused_at_its_field(two):
    jane, _ = two
    a = me(jane)
    lisa = add(jane, "Lisa Doe")
    rel = {"person1Id": a, "person2Id": lisa["id"]}
    refused(make(jane, "Rltn", **rel, relation="cousin"), "relation", "relation-invalid",
            msg.text("relation-invalid"))  # fmt: skip
    refused(make(jane, "Rltn", person1Id=a, person2Id=a, relation="family"), "person2Id",
            "person-is-same", msg.text("person-is-same"))  # fmt: skip
    refused(make(jane, "Rltn", **rel, relation="family", fromDate="2020-01-02",
                 toDate="2020-01-01"), "toDate", "dates-invalid",
            msg.text("dates-invalid"))  # fmt: skip
    relate(jane, a, lisa["id"], "friend", fromDate="2020-01-01")
    refused(make(jane, "Rltn", **rel, relation="friend", fromDate="2020-01-01"), "relation",
            "relationship-exists", msg.text("relationship-exists"), 409)  # fmt: skip


def test_a_relationship_is_changed_by_those_in_it_and_once_gone_is_not_found(two, admin_client):
    jane, john = two
    lisa, bart = add(jane, "Lisa Doe"), add(jane, "Bart Doe", "male")
    r = relate(jane, me(jane), lisa["id"], "child")
    theirs = relate(admin_client, lisa["id"], bart["id"], "family", label="Cousins")
    refused(change(john, "Rltn", theirs, label="Pals"), None, "relationship-change-not-yours",
            msg.text("relationship-change-not-yours"), 403)  # fmt: skip
    assert remove(jane, "Rltn", r).status_code == 200
    refused(
        change(jane, "Rltn", r, fromDate="2018-01-01"),
        None,
        "resource-not-found",
        msg.text("resource-not-found"),
        404,
    )


def test_a_relationship_is_added_by_one_in_it_or_an_admin_and_changed_by_either_side(two):
    """S10.10.4: a user adds relationships they are in, never one between others, nor one
    changed to leave them out; either side changes it, the child as well as the parent."""
    jane, john = two
    words = msg.text("relationship-not-yours")
    lisa, bart = add(jane, "Lisa Doe"), add(jane, "Bart Doe", "male")
    others = make(john, "Rltn", person1Id=lisa["id"], person2Id=bart["id"], relation="friend")
    refused(others, None, "relationship-not-yours", words, 403)
    mom = relate(jane, lisa["id"], me(jane), "child")
    assert (mom["person1"]["id"], mom["person2"]["id"]) == (lisa["id"], me(jane))
    mom = saved(change(jane, "Rltn", mom, fromDate="1980-04-02"))
    assert mom["fromDate"] == "1980-04-02"
    refused(
        change(jane, "Rltn", mom, person2Id=bart["id"]), None, "relationship-not-yours", words, 403
    )


def test_only_a_family_keeps_a_label_trimmed_and_a_blank_one_is_none(two):
    """S10.10.4, R3.11: a family relationship takes a label of its own (*Godmother*), kept
    without the spaces around it, none when blank or not given; the other relations have none,
    and one sent with them is refused at it, never taken and dropped."""
    jane, _ = two
    a = me(jane)
    ids = [add(jane, n)["id"] for n in ("Abe Doe", "Bea Doe", "Cy Doe", "Di Doe")]
    made = [
        relate(jane, a, ids[0], "family", label="  Godmother "),
        relate(jane, a, ids[1], "family", label="   "),
        relate(jane, a, ids[2], "family"),
        relate(jane, a, ids[3], "friend", label=None),
    ]
    assert [x["label"] for x in made] == ["Godmother", None, None, None]
    for relation in ("friend", "spouse", "child", "colleague", "couple"):
        r = make(jane, "Rltn", person1Id=a, person2Id=ids[3], relation=relation, label="Pal")
        assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
            ("label", "field-not-of-kind")
        ]


def test_a_relationship_is_entered_once_per_pair_relation_and_start(two):
    """S10.10.4: the same relation between the same two from the same day (or with no start)
    is entered once; two parents of one child, a friend who is a colleague too, a couple
    married twice, and one removed and entered again are each their own."""
    jane, john = two
    a = me(jane)
    zed, lisa, bart = (
        add(jane, "Zed Doe", "male"),
        add(jane, "Lisa Doe"),
        add(jane, "Bart Doe", "male"),
    )
    relate(jane, a, zed["id"], "child")
    relate(john, me(john), zed["id"], "child")
    relate(jane, a, lisa["id"], "friend")
    relate(jane, a, lisa["id"], "colleague")
    refused(make(jane, "Rltn", person1Id=lisa["id"], person2Id=a, relation="friend"),
            "relation", "relationship-exists", msg.text("relationship-exists"),
            409)  # fmt: skip
    relate(jane, a, bart["id"], "spouse", fromDate="1990-01-01", toDate="1995-01-01")
    relate(jane, a, bart["id"], "spouse", fromDate="2000-01-01", toDate="2005-01-01")
    gone = relate(jane, a, bart["id"], "colleague")
    assert remove(jane, "Rltn", gone).status_code == 200
    relate(jane, a, bart["id"], "colleague")


def test_saving_a_relationship_is_in_its_makers_activity(two):
    """S10.8: a relationship saved is an entry naming who saved it, theirs to see."""
    jane, _ = two
    uid = jane.get("/ui/api/session").json()["user"]["id"]
    relate(jane, me(jane), add(jane, "Lisa Doe")["id"], "friend")
    got = [(x["kind"], x["actorId"], x["text"])
           for x in jane.get("/ui/api/activity").json()["items"]]  # fmt: skip
    assert ("relationship.saved", uid, "Jane saved a relationship") in got


def test_a_marriage_changed_is_confirmed_again_and_one_saved_unchanged_stays_confirmed(
    two, admin_client
):
    """S10.10.4: a marriage changed in its people, relation or dates waits again for either
    spouse, unless whoever changed it confirms a side; an admin's save that changes none of
    them keeps it confirmed."""
    jane, john = two
    wed = relate(jane, me(jane), me(john), "spouse", fromDate="2009-06-14")
    kept = saved(change(admin_client, "Rltn", wed, fromDate="2009-06-14"))
    assert (kept["confirmed"], kept["waitingFor"]) == (True, [])
    moved = saved(change(admin_client, "Rltn", kept, fromDate="2009-06-15"))
    assert (moved["confirmed"], sorted(w["name"] for w in moved["waitingFor"])) == (
        False,
        ["Jane", "John"],
    )


def test_only_a_marriage_is_confirmed_and_by_its_other_spouse(two):
    """S10.10.4: confirming a relationship that isn't a marriage, one already confirmed on
    the caller's side, or one no longer there is refused."""
    jane, john = two
    lisa = add(jane, "Lisa Doe")
    child = relate(jane, me(jane), lisa["id"], "child")
    problem(
        jane.post(f"/ui/api/relationships/{child['id']}/confirm"),
        409,
        "relationship-not-marriage",
        msg.text("relationship-not-marriage"),
    )
    wed = relate(jane, me(jane), me(john), "spouse", fromDate="2009-11-02")
    problem(
        jane.post(f"/ui/api/relationships/{wed['id']}/confirm"),
        403,
        "relationship-confirm-not-yours",
        msg.text("relationship-confirm-not-yours"),
    )
    problem(jane.post(f"/ui/api/relationships/{new_id('Rltn')}/confirm"), 404, "resource-not-found",
            msg.text("resource-not-found"))  # fmt: skip


def test_an_admin_confirms_a_marriage_for_people_who_arent_users(two, admin_client):
    """S10.10.4: a marriage an admin enters between two people who aren't users counts at
    once; one between two other users waits for either of them."""
    jane, john = two
    lisa, bart = add(admin_client, "Lisa Doe"), add(admin_client, "Bart Doe", "male")
    theirs = relate(admin_client, lisa["id"], bart["id"], "spouse", fromDate="2009-11-02")
    users = relate(admin_client, me(jane), me(john), "spouse", fromDate="2010-11-02")
    assert (theirs["confirmed"], theirs["waitingFor"]) == (True, [])
    assert (users["confirmed"], len(users["waitingFor"]), users["canConfirm"]) == (False, 2, False)


def test_a_marriage_or_couple_ends_at_its_end_or_either_ones_death_whichever_is_first(db):
    """S10.10.4.2: a death ends a marriage, and a couple, on its date; a divorce before it
    ends it then; a death ends no other relationship."""
    died, divorced = dt.date(2020, 5, 1), dt.date(2019, 3, 1)
    cases = [
        ("spouse", 1, None, died),
        ("spouse", 2, None, died),
        ("couple", 1, None, died),
        ("couple", 2, None, died),
        ("spouse", 1, divorced, divorced),
        ("couple", 2, dt.date(2021, 1, 1), died),
        ("friend", 1, None, None),
        ("spouse", None, None, None),
    ]
    with db.tx(unscoped="test") as s:
        ends = []
        for i, (relation, who, to, _) in enumerate(cases):
            ids = _people(s, (f"Ann {i}", "female"), (f"Bo {i}", "male"))
            r = _rel(s, ids[f"Ann {i}"], ids[f"Bo {i}"], relation, toDate=to)
            if who is not None:
                s.get(Person, (r.person1Id, r.person2Id)[who - 1]).diedOn = died
            s.flush()
            ends.append(people.ended_on(s, r))
    assert ends == [end for *_, end in cases]


# ---- What is worked out for no one (S10.10.4, S8.14.1) ----


def test_a_user_with_no_person_has_no_spouse_and_files_alone(db):
    with db.tx(unscoped="test") as s:
        day = dt.date(2026, 6, 1)
        assert people.spouse_user_on(s, "Usr_nobody", day) is None
        assert people.spouse_users_ever(s, "Usr_nobody") == set()
        assert people.joint_filers(s, "Usr_nobody", "Usr_noone", 2026) is False


# ---- Marriages that count (S10.10.4, S8.14.1) ----


def _couple(s, i: int, confirmed: bool = True, **kw) -> tuple[str, str, Relationship]:
    """Two local users married to each other, the marriage confirmed by one side or not."""
    a = _user(s, f"Ann {i}", f"ann{i}", remote=False)
    b = _user(s, f"Bo {i}", f"bo{i}", remote=False)
    if confirmed:
        kw["confirmed1At"] = T0
    return a.id, b.id, _rel(s, a.personId, b.personId, "spouse", **kw)


def test_a_spouse_confirms_their_own_side_and_a_relationship_that_isnt_a_marriage_none(db):
    """S10.10.4: each spouse confirms the side that is theirs, once; whether a side changed
    is said, and a relationship that isn't a marriage has no sides to confirm."""
    with db.tx(unscoped="test") as s:
        a, b, r = _couple(s, 1, confirmed=False)
        first, second = (a, b) if s.get(User, a).personId == r.person1Id else (b, a)
        assert people.confirm(s, first, r) is True
        assert (r.confirmed1At is not None, r.confirmed2At) == (True, None)
        assert people.confirm(s, first, r) is False, "their side is already confirmed"
        assert people.confirm(s, second, r) is True
        assert r.confirmed2At is not None
        r.relation = "couple"
        assert people.confirm(s, first, r) is False
        assert (r.confirmed1At, r.confirmed2At) == (None, None)


def test_the_spouse_on_a_day_counts_an_unconfirmed_marriage_only_when_asked_to(db):
    """S10.10.4: an unconfirmed marriage counts for gifts (Profile's partner) but not where
    only a confirmed one does; someone unmarried has no spouse, whoever else is married."""
    day = dt.date(2026, 6, 1)
    with db.tx(unscoped="test") as s:
        ids = _people(s, *((n, "female") for n in ("Ann", "Bo", "Cy", "Di", "Eve")))
        _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=dt.date(2010, 1, 1))
        _rel(s, ids["Cy"], ids["Di"], "spouse", confirmed2At=T0)
        assert people.spouse_on(s, ids["Ann"], day) == ids["Bo"]
        assert people.spouse_on(s, ids["Ann"], day, confirmed_only=True) is None
        assert people.spouse_on(s, ids["Ann"], dt.date(2009, 12, 31)) is None, "not yet wed"
        assert people.spouse_on(s, ids["Cy"], day, confirmed_only=True) == ids["Di"]
        assert people.spouse_on(s, ids["Eve"], day) is None


def test_a_users_spouse_on_a_day_is_a_local_user_by_a_confirmed_marriage(db):
    """S10.10.4, S3.8: wash sales read only a confirmed marriage, to a user of this server."""
    day = dt.date(2026, 6, 1)
    with db.tx(unscoped="test") as s:
        a, b, _ = _couple(s, 1)
        c, d, _ = _couple(s, 2, confirmed=False)
        e = _user(s, "Eve", "eve", remote=False)
        f = _user(s, "Fay", "fay")
        _rel(s, e.personId, f.personId, "spouse", confirmed1At=T0)
        found = [people.spouse_user_on(s, u, day) for u in (a, b, c, d, e.id)]
    assert found == [b, a, None, None, None]


def test_spouses_file_jointly_married_at_the_years_end_or_until_one_died_in_it(db):
    """S8.14.1, S10.10.4.2: two users file jointly when a confirmed marriage of theirs holds
    on the last day of the year, or held until one of them died in it: one ending on the day
    of the death, one with no start, one begun that very day; never one ended before the
    death, a death in another year, an unconfirmed marriage, or someone else's marriage."""
    died = dt.date(2025, 5, 1)
    cases = [
        ({"fromDate": dt.date(2010, 1, 1)}, None, True),
        ({"fromDate": dt.date(2010, 1, 1), "toDate": dt.date(2025, 6, 1)}, None, False),
        ({}, died, True),
        ({"fromDate": dt.date(2010, 1, 1), "toDate": died}, died, True),
        ({"fromDate": died}, died, True),
        ({"fromDate": dt.date(2010, 1, 1), "toDate": dt.date(2025, 3, 1)}, died, False),
        ({"fromDate": dt.date(2010, 1, 1)}, dt.date(2024, 5, 1), False),
    ]
    with db.tx(unscoped="test") as s:
        got = []
        for i, (kw, death, _) in enumerate(cases):
            a, b, _ = _couple(s, i, **kw)
            s.get(Person, s.get(User, b).personId).diedOn = death
            s.flush()
            got.append(people.joint_filers(s, a, b, 2025))
        assert got == [joint for *_, joint in cases]
        a, b, _ = _couple(s, 10, confirmed=False, fromDate=dt.date(2010, 1, 1))
        assert people.joint_filers(s, a, b, 2025) is False, "unconfirmed"
        a, b, _ = _couple(s, 11, fromDate=dt.date(2010, 1, 1))
        assert people.joint_filers(s, a, "Usr_nobody", 2025) is False
        assert people.joint_filers(s, "Usr_nobody", b, 2025) is False
        # Bo is married to Cy, not to Ann, who is married to no one.
        lo, hi = sorted(people.make(s, n, "male", owner_id=SYSTEM).id for n in ("Bo 12", "Cy 12"))
        ann = _user(s, "Ann 12", "ann12", remote=False)
        bo = _user(s, "Bo 12", "bo12", lo, remote=False)
        _rel(s, lo, hi, "spouse", confirmed1At=T0)
        assert people.joint_filers(s, ann.id, bo.id, 2025) is False


def test_spouses_file_jointly_past_their_other_relationships_in_any_row_order(db):
    """S8.14.1: Ann's child and her earlier marriage are passed over to find her marriage to
    Bo, whichever order the database gives her relationships in (it promises none): SQLite's
    `reverse_unordered_selects` turns that order round, so in one of the two reads another
    relationship comes before the marriage asked of."""
    with db.tx(unscoped="test") as s:
        a, b = _user(s, "Ann", "ann", remote=False), _user(s, "Bo", "bo", remote=False)
        kids = _people(s, ("Kid", "female"), ("Ex", "male"))
        _rel(s, a.personId, kids["Kid"], "child")
        _rel(s, a.personId, kids["Ex"], "spouse", confirmed1At=T0,
             fromDate=dt.date(2001, 1, 1), toDate=dt.date(2005, 1, 1))  # fmt: skip
        wed = _rel(s, a.personId, b.personId, "spouse", confirmed1At=T0,
                   fromDate=dt.date(2010, 1, 1))  # fmt: skip
        firsts, joint = set(), []
        try:
            for reverse in ("OFF", "ON"):
                s.connection().exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")
                firsts.add(people.live_relationships(s, [a.personId])[0].id)
                joint.append(people.joint_filers(s, a.id, b.id, 2025))
        finally:
            s.connection().exec_driver_sql("PRAGMA reverse_unordered_selects = OFF")
    assert joint == [True, True]
    assert firsts != {wed.id}, "in one of the two orders another relationship comes first"


def test_no_one_is_their_own_ancestor_however_many_generations_back(db):
    """S10.10.4.1: a parent may not be made the child of their own grandchild; a new child
    who closes no loop is fine."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, *((n, "female") for n in ("Gran", "Mom", "Kid", "New")))
        _rel(s, ids["Gran"], ids["Mom"], "child")
        _rel(s, ids["Mom"], ids["Kid"], "child")
        loop = Relationship(id=new_id("Rltn"), person1Id=ids["Kid"], person2Id=ids["Gran"],
                            relation="child")  # fmt: skip
        with pytest.raises(Problem) as e:
            people.check(s, loop)
        words = msg.text("person-is-own-ancestor")
        assert (e.value.status, e.value.code, e.value.detail) == (
            422,
            "person-is-own-ancestor",
            words,
        )
        assert e.value.errors == [FieldError("person2Id", "person-is-own-ancestor")]
        fine = Relationship(id=new_id("Rltn"), person1Id=ids["Kid"], person2Id=ids["New"],
                            relation="child")  # fmt: skip
        people.check(s, fine)


def test_a_relationships_refusals_are_all_given_the_first_its_problems_own(db):
    """R3.7: every refusal of a relationship's fields comes at once, each at its field; the
    problem's own code and words are the first's."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"))
        bad = Relationship(id=new_id("Rltn"), person1Id=ids["Ann"], person2Id=ids["Ann"],
                           relation="cousin")  # fmt: skip
        with pytest.raises(Problem) as e:
            people.check(s, bad)
    assert (e.value.status, e.value.code, e.value.detail) == (
        422, "relation-invalid", msg.text("relation-invalid"))  # fmt: skip
    assert e.value.errors == [
        FieldError("relation", "relation-invalid"),
        FieldError("person2Id", "person-is-same"),
    ]


def test_a_relationship_ends_after_the_day_it_begins(db):
    """S10.10.4: a relationship holds from its start up to, not on, its end, so one ending
    the day it begins never held: refused at its end, "Must end after it begins." (See GH
    #744)."""
    day = dt.date(2020, 1, 1)
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Bo", "male"))
        same = Relationship(id=new_id("Rltn"), person1Id=ids["Ann"], person2Id=ids["Bo"],
                            relation="friend", fromDate=day, toDate=day)  # fmt: skip
        with pytest.raises(Problem) as e:
            people.check(s, same)
    assert e.value.errors == [FieldError("toDate", "dates-invalid")]


def test_at_most_one_spouse_at_a_time_a_marriage_ending_the_day_the_other_begins(db):
    """S10.10.4.1, S10.10.4.2: a marriage holds from its start up to, not on, its end, so
    Ann may marry again on the day a divorce ends her marriage to Bo, or have had a marriage
    end the day that one began; one overlapping it by any day is refused at its start."""
    words = msg.text("from-spouse-overlap")
    wed, split = dt.date(2000, 1, 1), dt.date(2005, 1, 1)
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Bo", "male"), ("Cy", "male"))
        _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=wed, toDate=split)

        def to_cy(**dates):
            x, y = people.ordered("spouse", ids["Ann"], ids["Cy"])
            r = Relationship(id=new_id("Rltn"), person1Id=x, person2Id=y, relation="spouse",
                             **dates)  # fmt: skip
            people.check(s, r)

        to_cy(fromDate=split)
        to_cy(fromDate=dt.date(1990, 1, 1), toDate=wed)
        with pytest.raises(Problem) as e:
            to_cy(fromDate=dt.date(1990, 1, 1), toDate=dt.date(2000, 1, 2))
    assert (e.value.status, e.value.code, e.value.detail) == (422, "from-spouse-overlap", words)
    assert e.value.errors == [FieldError("fromDate", "from-spouse-overlap")]


def test_a_marriage_or_couple_a_death_ends_holds_through_that_day(db):
    """S10.10.4.2: a death ends a marriage or a couple after its day, not on it: they are
    each other's on the day, so the survivor may marry again from the next day, not that
    one; an end date still ends one on its day."""
    died = dt.date(2010, 3, 1)
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Bo", "male"), ("Cy", "male"), ("Di", "female"))
        for name in ("Bo", "Di"):
            s.get(Person, ids[name]).diedOn = died
        wed = _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=dt.date(2000, 1, 1))
        pair = _rel(s, ids["Cy"], ids["Di"], "couple", fromDate=dt.date(2000, 1, 1))
        split = _rel(s, ids["Ann"], ids["Cy"], "friend", toDate=died)
        for r in (wed, pair):
            assert people.ended_on(s, r) == died
            assert people.held_until(s, r) == died + dt.timedelta(days=1)
            assert people.holds_on(s, r, died)
            assert not people.holds_on(s, r, died + dt.timedelta(days=1))
        assert people.held_until(s, split) == died
        assert not people.holds_on(s, split, died)
        assert people.spouse_on(s, ids["Ann"], died) == ids["Bo"]
        assert people.spouse_on(s, ids["Ann"], died + dt.timedelta(days=1)) is None

        def to_cy(start):
            x, y = people.ordered("spouse", ids["Ann"], ids["Cy"])
            people.check(s, Relationship(id=new_id("Rltn"), person1Id=x, person2Id=y,
                                         relation="spouse", fromDate=start))  # fmt: skip

        to_cy(died + dt.timedelta(days=1))
        with pytest.raises(Problem) as e:
            to_cy(died)
    assert e.value.code == "from-spouse-overlap"


# ---- The family tree (S10.10.5) ----


def _tree(s, ego: str, day=dt.date(2026, 1, 1)) -> dict[str, str]:
    return {s.get(Person, r.personId).name: r.word for r in tree.relations(s, ego, day)}


def _people(s, *names_sexes) -> dict[str, str]:
    out = {}
    for name, sex in names_sexes:
        p = Person(ownerId=SYSTEM, id=new_id("Persn"), name=name, sex=sex)
        s.add(p)
        out[name] = p.id
    s.flush()
    return out


def _rel(s, a: str, b: str, relation: str, **kw) -> Relationship:
    x, y = people.ordered(relation, a, b)
    r = Relationship(id=new_id("Rltn"), person1Id=x, person2Id=y, relation=relation, **kw)
    s.add(r)
    s.flush()
    return r


def test_a_couple_and_a_siblings_spouse_in_the_tree(db):
    """S10.10.5: a couple is each other's couple, and the partner's family relatives, not
    in-laws; a sibling's spouse is a sibling-in-law."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Bo", "male"), ("Bo's mom", "female"),
                      ("Mom", "female"), ("Sis", "female"), ("Sis's man", "male"))  # fmt: skip
        _rel(s, ids["Ann"], ids["Bo"], "couple")
        _rel(s, ids["Bo's mom"], ids["Bo"], "child")
        for kid in ("Ann", "Sis"):
            _rel(s, ids["Mom"], ids[kid], "child")
        _rel(s, ids["Sis"], ids["Sis's man"], "spouse", fromDate=dt.date(2010, 1, 1))
        assert _tree(s, ids["Ann"]) == {
            "Bo": "couple",
            "Bo's mom": "relative",
            "Mom": "mother",
            "Sis": "sister",
            "Sis's man": "brother-in-law",
        }


def test_the_tree_never_names_a_deleted_person_or_ego_themself(db):
    """S10.10.5: a relationship with a deleted person names no one; a stored relationship
    with someone the tree already names keeps the tree's word; a marriage between siblings,
    as entered, never makes a person their own relation; a stored one with anyone else names
    them by it, and one between others names no one."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Bo", "male"), ("Mom", "female"),
                      ("Gone", "male"), ("Pal", "female"))  # fmt: skip
        for kid in ("Ann", "Bo"):
            _rel(s, ids["Mom"], ids[kid], "child")
        _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=dt.date(2010, 1, 1))
        _rel(s, ids["Ann"], ids["Mom"], "family", label="Mom")
        _rel(s, ids["Ann"], ids["Gone"], "friend")
        _rel(s, ids["Ann"], ids["Pal"], "family", label="Godmother")
        _rel(s, ids["Bo"], ids["Pal"], "colleague")
        s.get(Person, ids["Gone"]).mark_deleted(SYSTEM)
        s.flush()
        named = tree.relations(s, ids["Ann"], dt.date(2026, 1, 1))
        assert {s.get(Person, r.personId).name: (r.word, r.stored) for r in named} == {
            "Bo": ("husband", True),
            "Mom": ("mother", True),
            "Pal": ("Godmother", True),
        }


def test_the_tree_on_a_day_counts_what_begins_that_day_and_not_what_ends_that_day(db):
    """S10.10.5 as of a day (R3.10), S10.10.4: a relationship holds from its start up to, not
    on, its end. On the day Ann is adopted, marries Bo and befriends Pal, they are her mother,
    husband and friend; her colleague Col, whose relationship ends that day, isn't, and Fut,
    a friend from the day after, isn't yet. The day before, only Col is."""
    day = dt.date(2020, 6, 1)
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Mom", "female"), ("Bo", "male"),
                      ("Pal", "female"), ("Col", "male"), ("Fut", "female"))  # fmt: skip
        _rel(s, ids["Mom"], ids["Ann"], "child", fromDate=day)
        _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=day)
        _rel(s, ids["Ann"], ids["Pal"], "friend", fromDate=day)
        _rel(s, ids["Ann"], ids["Col"], "colleague", fromDate=dt.date(2010, 1, 1), toDate=day)
        _rel(s, ids["Ann"], ids["Fut"], "friend", fromDate=day + dt.timedelta(days=1))
        assert _tree(s, ids["Ann"], day) == {"Mom": "mother", "Bo": "husband", "Pal": "friend"}
        assert _tree(s, ids["Ann"], day - dt.timedelta(days=1)) == {"Col": "colleague"}


def test_a_marriage_a_death_ended_first_leaves_a_widow_and_one_a_divorce_did_an_ex(db):
    """S10.10.4.2, S10.10.5: a marriage holds through the day of a spouse's death and ends
    after it; from the next day the survivor is the widow(er) and the one who died still the
    husband or wife. A marriage
    whose end date is on or after the death was ended by the death, not a divorce (as
    S8.14.1 files it jointly until the death); one ended before the death was a divorce: an
    ex."""
    died = dt.date(2010, 3, 1)
    later = dt.date(2020, 1, 1)
    with db.tx(unscoped="test") as s:
        pairs = (("Ann", "female"), ("Bo", "male"), ("Cy", "male"), ("Di", "female"))
        pairs += (("Ed", "male"), ("Fay", "female"), ("Gus", "male"), ("Hal", "male"))
        ids = _people(s, *pairs)
        for name, on in (("Bo", died), ("Di", died), ("Fay", died), ("Hal", died)):
            s.get(Person, ids[name]).diedOn = on
        start = dt.date(2000, 1, 1)
        _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=start)
        _rel(s, ids["Cy"], ids["Di"], "spouse", fromDate=start, toDate=dt.date(2015, 1, 1))
        _rel(s, ids["Ed"], ids["Fay"], "spouse", fromDate=start, toDate=died)
        _rel(s, ids["Gus"], ids["Hal"], "spouse", fromDate=start, toDate=dt.date(2008, 1, 1))
        s.flush()
        assert _tree(s, ids["Ann"], died - dt.timedelta(days=1)) == {"Bo": "husband"}
        assert _tree(s, ids["Ann"], died) == {"Bo": "husband"}
        assert _tree(s, ids["Bo"], died) == {"Ann": "wife"}
        after = died + dt.timedelta(days=1)
        assert _tree(s, ids["Ann"], after) == {"Bo": "husband"}
        assert _tree(s, ids["Bo"], after) == {"Ann": "widow"}
        assert _tree(s, ids["Cy"], later) == {"Di": "wife"}
        assert _tree(s, ids["Di"], later) == {"Cy": "widower"}
        assert _tree(s, ids["Ed"], later) == {"Fay": "wife"}
        assert _tree(s, ids["Gus"], later) == {"Hal": "ex-husband"}


def test_a_marriage_ending_on_the_day_of_a_death_is_ended_by_the_death_that_very_day(db):
    """S10.10.4.2, S10.10.5: a marriage whose end date is the day a spouse died was ended by
    the death, on that day as on every day after: the one who died is still the survivor's
    wife and the survivor her widower, never an ex-wife and an ex-husband."""
    died = dt.date(2010, 3, 1)
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ed", "male"), ("Fay", "female"))
        s.get(Person, ids["Fay"]).diedOn = died
        _rel(s, ids["Ed"], ids["Fay"], "spouse", fromDate=dt.date(2000, 1, 1), toDate=died)
        s.flush()
        for day in (died, died + dt.timedelta(days=1)):
            assert _tree(s, ids["Ed"], day) == {"Fay": "wife"}, day
            assert _tree(s, ids["Fay"], day) == {"Ed": "widower"}, day


def test_children_born_days_apart_in_one_month_are_listed_oldest_first(db):
    """S10.10.7: a person's children are listed oldest first, by the day where the month is
    the same: Zed, born two days before Ann, comes first, though Ann's name comes first; Mo,
    whose birth date isn't known, comes after both."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Mom", "female"), ("Ann", "female"), ("Zed", "male"), ("Mo", "male"))
        for name, d in (("Ann", 5), ("Zed", 3), ("Mo", None)):
            p = s.get(Person, ids[name])
            p.birthDate = dt.date(2012, 3, d) if d else None
            _rel(s, ids["Mom"], ids[name], "child")
        named = tree.relations(s, ids["Mom"], dt.date(2026, 1, 1))
        assert [(s.get(Person, r.personId).name, r.word) for r in named] == [
            ("Zed", "son"),
            ("Ann", "daughter"),
            ("Mo", "son"),
        ]


def test_a_relations_word_is_in_the_other_persons_sex_and_great_for_each_generation_past():
    """S10.10.5: the word follows the person's sex, and an ancestor or descendant past the
    grandparents takes a great- for each generation further; with no generations named, none."""
    assert tree.word("parent", "female") == "mother"
    assert tree.word("grandchild", "male") == "grandson"
    assert tree.word("grandparent", "female", 2) == "great-great-grandmother"


def _listed(g: tree.Graph, ego: str) -> list[tuple]:
    """Ego's relations in the order they are listed: name, key, word, entered, label."""
    return [(g.people[r.personId].name, r.key, r.word, r.stored, r.label) for r in g.relations(ego)]


def test_a_persons_relations_are_listed_nearest_first_and_the_entered_ones_marked(db):
    """S10.10.5, S10.10.7: Profile lists a person's relations nearest first: the spouse;
    children, then parents; siblings, then half-siblings; grandchildren and grandparents, a
    generation further one step further each, with a great- for each; step-family and in-laws
    by the table; cousins; then anyone else joined through the tree, a relative. As near,
    the younger generation first, and within a generation blood relatives, then step-family,
    then in-laws: a great-granddaughter, a stepson and a daughter-in-law before a
    great-grandfather, a stepmother and a mother-in-law; a great-great-grandson and a niece
    before a great-great-grandfather and an aunt; a stepbrother before a sister-in-law. Each
    kind by name (a person's children oldest first), not by age: Dad before Mom, though
    she's older.
    A relation is marked entered when it is a stored child, spouse or couple, or when a
    stored relationship joins the two (Aunt, entered as family); the rest are worked out."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Me", "female"), ("Ur", "male"), ("Old", "male"), ("Gpa", "male"),
                      ("Dad", "male"), ("Mom", "female"), ("Kid", "male"), ("Gkid", "male"),
                      ("GGkid", "female"), ("GGGkid", "male"), ("Sis", "female"),
                      ("Half", "male"), ("Step", "female"), ("Stepkid", "male"),
                      ("Aunt", "female"), ("Cousin", "male"), ("Cuzkid", "male"),
                      ("Niece", "female"), ("Sisman", "male"), ("Hub", "male"),
                      ("Hubmum", "female"), ("Hubsis", "female"), ("Hubkid", "male"),
                      ("Kidwife", "female"))  # fmt: skip
        s.get(Person, ids["Mom"]).birthDate = dt.date(1955, 1, 1)
        s.get(Person, ids["Dad"]).birthDate = dt.date(1958, 1, 1)
        for parent, child in (("Ur", "Old"), ("Old", "Gpa"), ("Gpa", "Dad"), ("Gpa", "Aunt"),
                              ("Dad", "Me"), ("Mom", "Me"), ("Dad", "Sis"), ("Mom", "Sis"),
                              ("Dad", "Half"), ("Step", "Half"), ("Step", "Stepkid"),
                              ("Aunt", "Cousin"), ("Cousin", "Cuzkid"), ("Sis", "Niece"),
                              ("Me", "Kid"), ("Kid", "Gkid"), ("Gkid", "GGkid"),
                              ("GGkid", "GGGkid"), ("Hubmum", "Hub"), ("Hubmum", "Hubsis"),
                              ("Hub", "Hubkid")):  # fmt: skip
            _rel(s, ids[parent], ids[child], "child")
        wed = dt.date(2000, 1, 1)
        _rel(s, ids["Mom"], ids["Dad"], "spouse", fromDate=dt.date(1980, 1, 1), toDate=wed)
        for a, b in (("Dad", "Step"), ("Me", "Hub"), ("Sis", "Sisman"), ("Kid", "Kidwife")):
            _rel(s, ids[a], ids[b], "spouse", fromDate=dt.date(2005, 1, 1))
        _rel(s, ids["Me"], ids["Aunt"], "family", label="Godmother")
        assert _listed(tree.graph(s, dt.date(2026, 1, 1)), ids["Me"]) == [
            ("Hub", "spouse", "husband", True, None),
            ("Kid", "child", "son", True, None),
            ("Dad", "parent", "father", True, None),
            ("Mom", "parent", "mother", True, None),
            ("Sis", "sibling", "sister", False, None),
            ("Half", "half-sibling", "half-brother", False, None),
            ("Gkid", "grandchild", "grandson", False, None),
            ("Gpa", "grandparent", "grandfather", False, None),
            ("GGkid", "grandchild", "great-granddaughter", False, None),
            ("Hubkid", "step-child", "stepson", False, None),
            ("Kidwife", "child-in-law", "daughter-in-law", False, None),
            ("Old", "grandparent", "great-grandfather", False, None),
            ("Step", "step-parent", "stepmother", False, None),
            ("Hubmum", "parent-in-law", "mother-in-law", False, None),
            ("GGGkid", "grandchild", "great-great-grandson", False, None),
            ("Niece", "niece-nephew", "niece", False, None),
            ("Ur", "grandparent", "great-great-grandfather", False, None),
            ("Aunt", "aunt-uncle", "aunt", True, None),
            ("Stepkid", "step-sibling", "stepbrother", False, None),
            ("Hubsis", "sibling-in-law", "sister-in-law", False, None),
            ("Sisman", "sibling-in-law", "brother-in-law", False, None),
            ("Cousin", "cousin", "cousin", False, None),
            ("Cuzkid", "relative", "relative", False, None),
        ]


def test_every_worked_out_relation_has_its_stated_place_in_the_order():
    """S10.10.7: relations as near as each other follow one stated order, the younger
    generation first, which places every relation the tree works out once; only the entered
    friend, colleague and family come after them all, by name."""
    assert len(tree.KIN_ORDER) == len(set(tree.KIN_ORDER))
    assert set(tree.KIN_ORDER) == set(tree.WORDS) - {"friend", "colleague", "family"}
    below, above = ("child", "grandchild", "step-child"), ("parent", "grandparent")
    assert max(tree.PLACE[k] for k in below) < tree.PLACE["sibling"]
    assert tree.PLACE["sibling"] < min(tree.PLACE[k] for k in above)


def test_within_a_generation_blood_comes_before_step_family_before_in_laws_before_the_rest():
    """S10.10.7: among relations as near, each generation lists blood relatives, then
    step-family, then in-laws, then the rest: the spouse and couple first, as their nearness
    already puts them."""
    groups = (
        ("child", "grandchild", "niece-nephew", "step-child", "child-in-law"),
        ("spouse", "couple", "sibling", "half-sibling", "cousin", "step-sibling",
         "sibling-in-law", "ex-spouse", "widowed"),
        ("parent", "grandparent", "aunt-uncle", "step-parent", "parent-in-law"),
        ("relative",),
    )  # fmt: skip
    stated = tuple(k for g in groups for k in g)
    assert stated == tree.KIN_ORDER


def test_relations_alike_but_for_the_person_keep_one_order_whatever_order_the_rows_come_in(db):
    """S10.10.7: two relations alike in nearness, kind and name (two cousins Sam, two
    friends Pal, told apart by birth date) are listed by the person's id, so Profile lists
    them in one order on every load, however the database orders the rows it isn't asked to
    order (SQLite's reverse_unordered_selects off, then on). The later id's friend was entered
    first, so the order they were entered in doesn't set it."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Dad", "male"), ("Aunt", "female"),
                      ("Gpa", "male"))  # fmt: skip
        sams = sorted(new_id("Persn") for _ in range(2))
        pals = sorted(new_id("Persn") for _ in range(2))
        for i, (sam, pal) in enumerate(zip(sams, pals, strict=True)):
            s.add(
                Person(
                    ownerId=SYSTEM,
                    id=sam,
                    name="Sam",
                    sex="male",
                    birthDate=dt.date(1990 + i, 1, 1),
                )
            )
            s.add(
                Person(
                    ownerId=SYSTEM,
                    id=pal,
                    name="Pal",
                    sex="female",
                    birthDate=dt.date(1980 + i, 1, 1),
                )
            )
        s.flush()
        for parent, child in (("Gpa", "Dad"), ("Gpa", "Aunt"), ("Dad", "Ann")):
            _rel(s, ids[parent], ids[child], "child")
        for sam in sams:
            _rel(s, ids["Aunt"], sam, "child")
        _rel(s, ids["Ann"], pals[1], "friend", createdAt=T0)
        _rel(s, ids["Ann"], pals[0], "friend", createdAt=T0 + dt.timedelta(seconds=1))
        listed = []
        try:
            for on in ("OFF", "ON"):
                s.execute(text(f"PRAGMA reverse_unordered_selects = {on}"))
                got = tree.relations(s, ids["Ann"], dt.date(2026, 1, 1))
                listed.append([(r.personId, r.key) for r in got if r.key in ("cousin", "friend")])
        finally:
            s.execute(text("PRAGMA reverse_unordered_selects = OFF"))
        assert listed[0] == listed[1]
        assert listed[0] == [
            (sams[0], "cousin"),
            (sams[1], "cousin"),
            (pals[0], "friend"),
            (pals[1], "friend"),
        ]


def test_a_couple_comes_before_children_and_is_entered(db):
    """S10.10.5: a couple is as near as a spouse, listed before the children, and entered."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Bo", "male"), ("Kid", "male"))
        _rel(s, ids["Ann"], ids["Bo"], "couple")
        _rel(s, ids["Ann"], ids["Kid"], "child")
        assert _listed(tree.graph(s, dt.date(2026, 1, 1)), ids["Ann"]) == [
            ("Bo", "couple", "couple", True, None),
            ("Kid", "child", "son", True, None),
        ]


def test_a_widow_lists_her_late_husband_first_and_two_who_died_the_same_day_are_spouses(db):
    """S10.10.4.2, S10.10.5: a survivor's late husband is still her husband and as near as
    one, before her children; a husband and wife who died the same day left no survivor, so
    each is still the other's wife or husband, neither a widow(er)."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Bo", "male"), ("Kid", "male"),
                      ("Cy", "male"), ("Di", "female"))  # fmt: skip
        s.get(Person, ids["Bo"]).diedOn = dt.date(2010, 3, 1)
        for name in ("Cy", "Di"):
            s.get(Person, ids[name]).diedOn = dt.date(2015, 5, 5)
        _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=dt.date(2000, 1, 1))
        _rel(s, ids["Cy"], ids["Di"], "spouse", fromDate=dt.date(2000, 1, 1))
        _rel(s, ids["Ann"], ids["Kid"], "child")
        g = tree.graph(s, dt.date(2020, 1, 1))
        assert _listed(g, ids["Ann"]) == [
            ("Bo", "spouse", "husband", True, None),
            ("Kid", "child", "son", True, None),
        ]
        assert _listed(g, ids["Cy"]) == [("Di", "spouse", "wife", True, None)]
        assert _listed(g, ids["Di"]) == [("Cy", "spouse", "husband", True, None)]


def test_one_both_step_parent_and_parent_in_law_is_named_step_parent(db):
    """S10.10.5: where two relations are as near, the one the table names first stands. Mae,
    who married Ann's father, is Ann's stepmother, though she is also the mother of Ann's
    husband Bo: step-family comes before in-laws."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Dad", "male"), ("Mae", "female"), ("Bo", "male"))
        _rel(s, ids["Dad"], ids["Ann"], "child")
        _rel(s, ids["Mae"], ids["Bo"], "child")
        _rel(s, ids["Dad"], ids["Mae"], "spouse", fromDate=dt.date(2000, 1, 1))
        _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=dt.date(2010, 1, 1))
        assert _listed(tree.graph(s, dt.date(2026, 1, 1)), ids["Ann"]) == [
            ("Bo", "spouse", "husband", True, None),
            ("Dad", "parent", "father", True, None),
            ("Mae", "step-parent", "stepmother", False, None),
        ]


def test_an_entered_relationship_names_one_the_tree_doesnt_once_in_its_own_words(db):
    """S10.10.4, S10.10.5: after the worked-out relations come those only entered, by name:
    a friend or colleague by its relation, a family by its label or, with none, "family".
    One the tree already names keeps the tree's word (Mom, entered as family too), and one
    entered twice (Pal, a friend and then a colleague) is named once, by the one entered
    first, whichever way the database hands the rows back, so the graph is given them in
    both orders."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Mom", "female"), ("Pal", "female"),
                      ("Gm", "female"), ("Fam", "male"))  # fmt: skip
        rows = [
            _rel(s, ids["Mom"], ids["Ann"], "child"),
            _rel(s, ids["Ann"], ids["Mom"], "family", label="Mom"),
            _rel(s, ids["Ann"], ids["Pal"], "friend", createdAt=T0),
            _rel(s, ids["Ann"], ids["Pal"], "colleague", createdAt=T0 + dt.timedelta(seconds=1)),
            _rel(s, ids["Ann"], ids["Gm"], "family", label="Godmother"),
            _rel(s, ids["Ann"], ids["Fam"], "family"),
        ]
        everyone = {p.id: p for p in s.scalars(select(Person))}
        for given in (rows, rows[::-1]):
            named = _listed(tree.Graph(everyone, given, dt.date(2026, 1, 1)), ids["Ann"])
            pal = [x[1:] for x in named if x[0] == "Pal"]
            assert pal == [("friend", "friend", True, None)]
            assert [x for x in named if x[0] != "Pal"] == [
                ("Mom", "parent", "mother", True, None),
                ("Fam", "family", "family", True, None),
                ("Gm", "family", "Godmother", True, "Godmother"),
            ]


def test_each_persons_relation_to_the_viewer_is_as_of_the_day_asked_today_by_default(db):
    """S10.10.5, S10.10.6 (*Lisa, your granddaughter*): each person's relation to the viewer,
    by their id, as of the day asked: Bo, married to Ann from 2000 to 2018, was her husband
    in 2010 and is her ex-husband today; Pal, related to no one, has none."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Bo", "male"), ("Pal", "female"))
        _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=dt.date(2000, 1, 1),
             toDate=dt.date(2018, 1, 1))  # fmt: skip
        for day, word in ((dt.date(2010, 1, 1), "husband"), (None, "ex-husband")):
            got = tree.relation_to(s, ids["Ann"], day) if day else tree.relation_to(s, ids["Ann"])
            assert {k: (r.personId, r.word) for k, r in got.items()} == {
                ids["Bo"]: (ids["Bo"], word)
            }


def test_one_entered_twice_is_named_alike_whatever_order_the_database_returns_the_rows(db):
    """S10.10.5, S10.10.6: what a person is shown changes only with the data. Pal, entered as
    Ann's friend and as her colleague, is named alike however the database orders rows it
    isn't asked to order (SQLite's reverse_unordered_selects off, then on): by the one
    entered first, her friend. (See GH #748)"""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Pal", "female"))
        _rel(s, ids["Ann"], ids["Pal"], "friend", createdAt=T0)
        _rel(s, ids["Ann"], ids["Pal"], "colleague", createdAt=T0 + dt.timedelta(seconds=1))
        named = []
        try:
            for on in ("OFF", "ON"):
                s.execute(text(f"PRAGMA reverse_unordered_selects = {on}"))
                got = tree.relations(s, ids["Ann"], dt.date(2026, 1, 1))
                named.append([(r.personId, r.key, r.word, r.stored) for r in got])
        finally:
            s.execute(text("PRAGMA reverse_unordered_selects = OFF"))
        assert named[0] == named[1] == [(ids["Pal"], "friend", "friend", True)]


# ---- The people and relationships lists (S10.10.6) ----


def test_the_people_list_names_each_by_name_with_their_relation_wedding_and_who_added_them(two):
    """S10.10.6, S10.10.7, S7.7.1: the household's people by name, each with their relation to
    the caller (themself *you*, an entered family by its label), the start of the marriage
    they are in, and who added them (a user's own person no one)."""
    jane, john = two
    zed = add(jane, "Zed Doe", "male")
    abe = add(jane, "Abe Doe")
    relate(jane, me(jane), zed["id"], "child")
    relate(jane, me(jane), me(john), "spouse", fromDate="2009-11-02")
    relate(jane, me(jane), abe["id"], "family", label="Godmother")
    rows = jane.get("/ui/api/persons").json()["items"]
    assert [(x["name"], x["relation"], x["wedding"], x["createdBy"]) for x in rows] == [
        ("Abe Doe", "Godmother", None, "Jane"),
        ("Ada Admin", None, None, None),
        ("Jane", "you", "2009-11-02", None),
        ("John", "husband", "2009-11-02", None),
        ("Zed Doe", "son", None, "Jane"),
    ]


def test_a_relationship_reads_its_label_start_and_confirmation_and_is_changed_by_those_in_it(
    two, admin_client
):
    """S10.10.4, S10.10.6: a person's relationships each with its label and start; only a
    marriage has a confirmation; those in it may change it, anyone else only reads it."""
    jane, _ = two
    zed, abe = add(jane, "Zed Doe", "male"), add(jane, "Abe Doe")
    relate(jane, me(jane), zed["id"], "child")
    relate(jane, me(jane), abe["id"], "family", label="Godmother", fromDate="2015-06-01")
    lisa, bart = add(admin_client, "Lisa Doe"), add(admin_client, "Bart Doe", "male")
    relate(admin_client, lisa["id"], bart["id"], "friend")
    keys = ("mine", "writable", "deletable", "shareable", "configurable")
    theirs = dict(zip(keys, (True, True, True, False, False), strict=True))
    others = dict.fromkeys(keys, False)

    def listed(**params):
        rows = jane.get("/ui/api/relationships", params=params).json()["items"]
        return [(x["relation"], x["label"], x["fromDate"], x["confirmed"], x["access"])
                for x in rows]  # fmt: skip

    assert listed() == [
        ("child", None, None, None, theirs),
        ("family", "Godmother", "2015-06-01", None, theirs),
    ]
    assert listed(person=lisa["id"]) == [("friend", None, None, None, others)]


def test_profile_shows_an_ex_or_a_widower_once_worded_for_what_they_are_now(server, two):
    """S10.10.5, S10.10.6: Profile lists the user's own relationships and then those worked
    out from them; a marriage ended is one relation, worded for what it is now. Jane divorced
    Bart and was married to John when she died: Bart is her ex-husband and John her widower,
    each entered (the marriage's row names them), so neither is listed again as worked out.
    (See GH #749)"""
    jane, john = two
    bart = add(jane, "Bart Doe", "male")
    relate(jane, me(jane), bart["id"], "spouse", fromDate="1990-01-01", toDate="1995-01-01")
    relate(jane, me(jane), me(john), "spouse", fromDate="2000-01-01")
    with server.db.tx(unscoped="test") as s:
        s.get(Person, me(jane)).diedOn = dt.date(2015, 1, 1)
    rows = jane.get("/ui/api/relationships").json()["items"]
    other = [x["person2" if x["person1"]["name"] == "Jane" else "person1"]["name"] for x in rows]
    assert sorted(other) == ["Bart Doe", "John"]
    relations = jane.get("/ui/api/profile").json()["relations"]
    assert [(x["name"], x["word"], x["stored"]) for x in relations] == [
        ("John", "widower", True),
        ("Bart Doe", "ex-husband", True),
    ]


def test_a_person_of_neither_sex_is_refused_at_sex_in_its_words(db):
    """S10.10.1: a person is female or male; any other is refused at its field, the problem
    and the field saying so in the same words, whoever makes the person."""
    with db.tx(unscoped="test") as s, pytest.raises(Problem) as e:
        people.make(s, "Pat Doe", "other", SYSTEM)
    assert (e.value.status, e.value.code, e.value.detail, e.value.errors) == (
        422,
        "sex-invalid",
        msg.text("sex-invalid"),
        [FieldError("sex", "sex-invalid")],
    )


def test_a_removed_user_is_no_longer_the_user_a_person_is(db):
    """S10.1: a person whose user was removed has no user: they are a person again."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"))
        _user(s, "Ann", "ann", ids["Ann"], remote=False).mark_deleted(SYSTEM)
        s.flush()
        assert people.user_of(s, ids["Ann"]) is None


def test_a_users_spouses_ever_are_the_local_users_of_their_own_confirmed_marriages(db):
    """S10.10.4: the local users ever married to one, by a marriage either spouse confirmed:
    never a marriage not yet confirmed, another relation (a friend), or a marriage of two
    others."""
    with db.tx(unscoped="test") as s:
        names = ("Ann", "Bo", "Cy", "Di", "Ed", "Fy")
        ids = _people(s, *((n, "female") for n in names))
        users = {n: _user(s, n, n.lower(), ids[n], remote=False).id for n in names}
        _rel(s, ids["Ann"], ids["Bo"], "spouse", confirmed1At=T0)
        _rel(s, ids["Ann"], ids["Cy"], "spouse")
        _rel(s, ids["Ann"], ids["Di"], "friend")
        _rel(s, ids["Ed"], ids["Fy"], "spouse", confirmed2At=T0)
        assert people.spouse_users_ever(s, users["Ann"]) == {users["Bo"]}


def test_a_marriage_not_yet_begun_leaves_the_relationships_after_it_in_the_tree(db):
    """S10.10.5: a marriage from a later day isn't in the tree on the day asked, and the
    relationships given after it still are, whichever way the rows come."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Bo", "male"), ("Kid", "male"))
        rows = [
            _rel(s, ids["Ann"], ids["Bo"], "spouse", fromDate=dt.date(2030, 1, 1)),
            _rel(s, ids["Ann"], ids["Kid"], "child"),
        ]
        everyone = {p.id: p for p in s.scalars(select(Person))}
        for given in (rows, rows[::-1]):
            g = tree.Graph(everyone, given, dt.date(2026, 1, 1))
            assert _listed(g, ids["Ann"]) == [("Kid", "child", "son", True, None)]


def test_one_reached_only_through_a_marriage_is_a_relative(db):
    """S10.10.5: anyone else joined through the tree is a relative, a marriage being a join
    as a parent or a child is: the mother of Ann's stepmother, reached only through Dad's
    marriage, is Ann's relative."""
    with db.tx(unscoped="test") as s:
        ids = _people(s, ("Ann", "female"), ("Dad", "male"), ("Mae", "female"),
                      ("Gran", "female"))  # fmt: skip
        _rel(s, ids["Dad"], ids["Ann"], "child")
        _rel(s, ids["Dad"], ids["Mae"], "spouse", fromDate=dt.date(2000, 1, 1))
        _rel(s, ids["Gran"], ids["Mae"], "child")
        assert _listed(tree.graph(s, dt.date(2026, 1, 1)), ids["Ann"]) == [
            ("Dad", "parent", "father", True, None),
            ("Mae", "step-parent", "stepmother", False, None),
            ("Gran", "relative", "relative", False, None),
        ]
