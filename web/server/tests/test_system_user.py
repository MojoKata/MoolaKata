"""System (requirements S10.1.10, docs/schema.md §2): every record that says who did something
names a user, the server's own work System, a user every database has, which never signs in,
is never listed or chosen, and reads System wherever it is named."""

import datetime as dt
import json

import pytest
from conftest import ADMIN_PW, make_user, sign_in
from devmode import set_public_url
from edits import change, create, make
from sqlalchemy import Column, ForeignKey, MetaData, Table, Text, select, text
from sqlalchemy.exc import IntegrityError

from moolakata import activity, ids, people
from moolakata.auth import users as accounts
from moolakata.ids import SYSTEM
from moolakata.links import manage
from moolakata.store import schema_check
from moolakata.store.entities.accounts import Category, Transaction
from moolakata.store.entities.core import Activity
from moolakata.store.entities.education import Person
from moolakata.store.entities.links import Link
from moolakata.store.entities.users import User
from moolakata.store.tables._base import done_by


def _admin(srv) -> User:
    with srv.db.read(unscoped="test") as s:
        return s.scalars(select(User).where(User.username == "admin")).one()


def test_system_is_every_databases_user_with_its_id_and_nothing_to_sign_in_with(db):
    """S10.1.10, schema.md §2: the user prefix and zeros, so it sorts before every other user;
    named System, with no password, email address, two-step, link or person, which the
    database refuses it, and requires of every other user."""
    with db.read(unscoped="test") as s:
        u = s.get(User, SYSTEM)
        assert (u.username, u.displayName, u.active) == ("system", "System", True)
        assert (u.passwordHash, u.email, u.twoStepAt, u.linkId, u.personId) == (None,) * 5
    assert ids.decode(SYSTEM.removeprefix("User_")).int == 0
    assert ids.new_id("User") > SYSTEM
    with db.tx(unscoped="test") as s:
        other = people.make(s, "Someone", "female", SYSTEM).id
    for field, value in (
        ("passwordHash", "h"),
        ("email", "system@home.lan"),
        ("twoStepAt", "2026-01-01T00:00:00.000000Z"),
        ("personId", other),
    ):
        with pytest.raises(IntegrityError, match="ck_User_system"), db.tx(unscoped="test") as s:
            s.execute(text(f'UPDATE "User" SET "{field}" = :v WHERE id = :id'),
                      {"v": value, "id": SYSTEM})  # fmt: skip


def test_every_other_user_has_a_person(server):
    """S10.1.10: only System goes without a person."""
    admin = _admin(server)
    with pytest.raises(IntegrityError, match="ck_User_system"), server.db.tx(unscoped="t") as s:
        s.execute(text('UPDATE "User" SET "personId" = NULL WHERE id = :id'), {"id": admin.id})


@pytest.mark.parametrize("login", ["system", "SYSTEM", " system "])
def test_system_never_signs_in(server, client, login):
    """S10.1.10: no one signs in as System, whatever the password: its login is refused as one
    naming no one is, and the failure is recorded as System's, about no user."""
    before = {a for (a,) in _rows(server, select(Activity.id))}
    r = client.post("/ui/api/session", json={"login": login, "password": "anything at all here"})
    assert r.status_code == 401 and r.json()["code"] == "sign-in-credentials-wrong"
    with server.db.read(unscoped="test") as s:
        assert accounts.by_login(s, login) is None
        new = [a for a in s.scalars(select(Activity)) if a.id not in before]
    assert [(a.kind, a.actorId, a.subjectId) for a in new] == [("signin.failed", SYSTEM, None)]


def _rows(srv, q) -> list:
    with srv.db.read(unscoped="test") as s:
        return list(s.execute(q).all())


def test_system_is_in_no_list_no_count_and_no_ones_to_read(server, admin_client):
    """S10.1.10: System is left out of Users and Groups, the counts of users and admins, and
    what a linked server is sent (S11.3); no user, an admin either, reads it or holds anything
    as it."""
    admin = _admin(server)
    users = admin_client.get("/ui/api/users").json()["items"]
    assert [u["id"] for u in users] == [admin.id]
    with server.db.read(unscoped="test") as s:
        assert accounts.admin_ids(s) == [admin.id]
        assert [u["id"] for u in manage.directory(s)["users"]] == [admin.id]
        q = s.execute
        assert q(text('SELECT count(*) FROM "AccessUser" WHERE "userId" = :u'),
                 {"u": SYSTEM}).scalar() == 0  # fmt: skip
        assert q(text('SELECT count(*) FROM "UserAccess" WHERE :u IN ("targetId", "userId")'),
                 {"u": SYSTEM}).scalar() == 0  # fmt: skip
    with server.db.read(user=admin.id) as s:
        assert s.get(User, SYSTEM) is None


def test_no_users_yet_means_none_but_system(db):
    """S10.1.2, S10.1.10: the welcome's first admin is made while the server has no users;
    System, there from the database's making, is no one."""
    with db.read(unscoped="test") as s:
        assert [u.id for u in s.scalars(select(User))] == [SYSTEM]
        assert not accounts.has_users(s)


@pytest.mark.parametrize(
    "fields",
    [{"displayName": "Not System"}, {"active": False}, {"groupIds": {"add": [], "remove": []}}],
)
def test_system_is_never_renamed_made_inactive_or_changed(server, admin_client, fields):
    """S10.1.10: an admin can't change System: it is no user they read."""
    r = change(admin_client, "User", {"id": SYSTEM, "version": 1}, **fields)
    assert r.status_code == 404, r.text
    with server.db.read(unscoped="test") as s:
        u = s.get(User, SYSTEM)
        assert (u.displayName, u.active, u.version) == ("System", True, 1)


def test_system_is_never_chosen_for_a_group_or_a_share(server, admin_client):
    """S10.1.10: System is no one to add to a group or to share with."""
    r = make(admin_client, "Group", name="Robots", memberIds=[SYSTEM])
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "user-unknown", r.text
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    acct = make(jane, "Acct", name="Checking", type="checking").json()["id"]
    r = create(jane, "AcShr", targetId=acct, allow="read", userId=SYSTEM)
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "user-not-listed", r.text


def test_systems_username_is_no_one_elses(server, admin_client):
    """S10.1.10: `system` is System's, so no user takes it."""
    set_public_url(server)
    r = make(admin_client, "User", displayName="Sys", username="system", email="sys@home.lan",
             sex="female")  # fmt: skip
    assert r.status_code == 422, r.text
    assert [e["code"] for e in r.json()["errors"]] == ["username-taken"], r.text


def test_the_first_admins_person_is_systems_and_an_invited_users_the_inviters(server, admin_client):
    """S10.1.10.1: System makes the first admin's person; the admin who invites a user makes
    theirs."""
    admin = _admin(server)
    set_public_url(server)
    r = make(admin_client, "User", displayName="Eve", username="eve", email="eve@home.lan",
             sex="female")  # fmt: skip
    assert r.status_code == 200, r.text
    eve = r.json()
    with server.db.read(unscoped="test") as s:
        assert s.get(Person, admin.personId).ownerId == SYSTEM
        assert s.get(Person, s.get(User, eve["id"]).personId).ownerId == admin.id


def test_the_shipped_categories_are_systems(server, admin_client):
    """S10.1.10.1: the shipped categories are made by System, and named so."""
    with server.db.read(unscoped="test") as s:
        makers = {c.createdById for c in s.scalars(select(Category)) if c.builtIn}
    assert makers == {SYSTEM}
    cats = admin_client.get("/ui/api/categories").json()["items"]
    shipped = [c for c in cats if c["shipped"]]
    assert {(c["createdById"], c["createdByName"]) for c in shipped} == {(SYSTEM, "System")}


def _remote(server, link_id: str, admin: str) -> tuple[str, str]:
    """A linked server's user, and an account of the admin's shared with them."""
    from moolakata import sharing
    from moolakata.store.entities.accounts import Account

    with server.db.tx(unscoped="test") as s:
        u = User(id=ids.new_id("User"), personId=people.make(s, "Kim", "female", SYSTEM).id,
                 username="kim", displayName="Kim", linkId=link_id, remoteId="kim")  # fmt: skip
        a = Account(id=ids.new_id("Acct"), ownerId=admin, name="Checking", type="checking")
        s.add_all([u, a])
        s.flush()
        share = sharing.new_share("account", a.id, "read", user_id=u.id, by=admin)
        s.add(share)
        return u.id, share.id


def _link(server, admin: str) -> str:
    with server.db.tx(unscoped="test") as s:
        row = Link(id=ids.new_id("Link"), state="active", role="inviter", createdById=admin,
                   address="https://peer.test", peerKey="k" * 43)  # fmt: skip
        s.add(row)
        return row.id


@pytest.mark.parametrize("ended_by", ["peer", "admin"])
def test_a_links_end_removes_its_users_and_their_shares_as_whoever_ended_it(server, ended_by):
    """S10.3.3, S10.1.10.1: a link's end removes its users and the shares naming them, named as
    removed by whoever ended it: System when the peer did, the admin when it was ended here;
    Activity names the same."""
    from moolakata.store.entities.sharing import SHARE_ENTITIES

    admin = _admin(server).id
    link_id = _link(server, admin)
    user, share = _remote(server, link_id, admin)
    if ended_by == "peer":
        manage.ended_by_peer(server, link_id)
    else:
        manage.set_state(server, link_id, admin, "ended")
    who = SYSTEM if ended_by == "peer" else admin
    with server.db.read(unscoped="test") as s:
        assert s.get(User, user).deletedById == who
        assert s.get(SHARE_ENTITIES["account"], share).deletedById == who
        (entry,) = s.scalars(select(Activity).where(Activity.subjectId == link_id))
        assert entry.actorId == who


def test_a_pause_that_runs_out_resumes_as_system(server):
    """S11.7.2, S10.1.10.1: a link whose pause runs out resumes on its own, as System."""
    from moolakata import clock

    admin = _admin(server).id
    link_id = _link(server, admin)
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        row.state, row.pausedUntil = "paused", clock.now() - dt.timedelta(minutes=1)
    assert manage.resume_due(server) == 1
    with server.db.read(unscoped="test") as s:
        (entry,) = s.scalars(select(Activity).where(Activity.subjectId == link_id))
        assert (entry.kind, entry.actorId) == ("link.resumed", SYSTEM)


def test_activity_names_system_as_system_and_a_user_through_what_they_acted_by(server):
    """S10.8, S10.1.10: an entry by System reads System, marked as such, with no picture; one a
    user did through something else names them and it."""
    admin = _admin(server)
    with server.db.tx(unscoped="test") as s:
        activity.record(s, "keys.tested", actor=SYSTEM, via=activity.HOST, for_admins=True)
        activity.record(s, "keys.tested", actor=admin.id, via="access token Claude",
                        for_admins=True)  # fmt: skip
    items = sign_in(server, "admin", ADMIN_PW).get("/ui/api/activity").json()["items"]
    said = [
        (i["actorId"], i["actorName"], i["actorAvatar"], i["system"], i["via"], i["text"])
        for i in items
        if i["kind"] == "keys.tested"
    ]
    assert said == [
        (admin.id, "Ada Admin", None, False, "access token Claude", "Ada Admin tested key storage"),
        (SYSTEM, "System", None, True, "the host", "System tested key storage"),
    ]


def test_an_entry_names_who_did_it_or_is_refused(server):
    """schema.md §2: an Activity entry without who did it is refused by the database."""
    with pytest.raises(IntegrityError, match="actorId"), server.db.tx(unscoped="test") as s:
        s.add(Activity(id=ids.new_id("Actv"), kind="keys.tested", actorId=None, text="",
                       detail=json.dumps({})))  # fmt: skip
        s.flush()


def test_a_record_names_its_maker_and_a_deleted_one_who_deleted_it(server):
    """schema.md §2, §4.1: a transaction names who made it; a deletion names who deleted it,
    and a record restored names no one."""
    admin = _admin(server).id
    with server.db.tx(unscoped="test") as s:
        from moolakata.store.entities.accounts import Account

        a = Account(id=ids.new_id("Acct"), ownerId=admin, name="Checking", type="checking")
        s.add(a)
        s.flush()
        txn = Transaction(id=ids.new_id("Txn"), accountId=a.id, kind="deposit", amount=1,
                          date=dt.date(2026, 1, 1), createdById=admin)  # fmt: skip
        s.add(txn)
        txn_id = txn.id
    q = 'UPDATE "Transaction" SET {} WHERE id = :id'
    for sets in ('"createdById" = NULL', '"deletedAt" = \'2026-01-02T00:00:00.000000Z\'',
                 f'"deletedById" = \'{SYSTEM}\''):  # fmt: skip
        with pytest.raises(IntegrityError), server.db.tx(unscoped="test") as s:
            s.execute(text(q.format(sets)), {"id": txn_id})
    with server.db.tx(unscoped="test") as s:
        row = s.get(Transaction, txn_id)
        row.mark_deleted(admin)
    with server.db.tx(unscoped="test") as s:
        row = s.get(Transaction, txn_id)
        assert (row.deleted, row.deletedById) == (True, admin)
        row.restore()
    with server.db.read(unscoped="test") as s:
        row = s.get(Transaction, txn_id)
        assert (row.deletedAt, row.deletedById) == (None, None)


def test_the_schema_check_finds_a_who_that_may_be_empty():
    """schema.md §2, §5.4: a column naming who did something is NOT NULL, or set exactly when
    its time is; one that may be empty otherwise is reported."""
    md = MetaData()
    Table("User", md, Column("id", Text, primary_key=True))
    thing = Table(
        "Thing",
        md,
        Column("id", Text, primary_key=True),
        Column("madeById", Text, ForeignKey("User.id"), nullable=False),
        Column("endedAt", Text),
        Column("endedById", Text, ForeignKey("User.id")),
        Column("checkedAt", Text),
        Column("checkedById", Text, ForeignKey("User.id")),
        Column("securedById", Text),  # not a key to a user: not a who
        done_by("endedAt", "endedById", "ended_by"),
    )
    assert schema_check._check_who(thing) == [
        "Thing.checkedById names who did something: NOT NULL, or set with checkedAt"
    ]
