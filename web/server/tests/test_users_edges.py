"""Users and Groups' edges (requirements S10.1, S10.2): what the Users and Groups screens show
of each, what is refused as not found, and when a change of groups asks the password again."""

import pytest
from conftest import make_user, sign_in, stale
from edits import change, edit, make, new_id, saved
from sqlalchemy import select

from moolakata import ids, people
from moolakata import words as msg
from moolakata.auth import users as accounts
from moolakata.ids import SYSTEM
from moolakata.store.entities.links import Link
from moolakata.store.entities.users import User

# The smallest image an avatar takes (settings.AVATAR_IMAGE): a PNG as a data URL.
AVATAR = "data:image/png;base64,iVBORw0KGgo="


def _row(c, username: str) -> dict:
    return next(u for u in c.get("/ui/api/users").json()["items"] if u["username"] == username)


def test_a_users_row_shows_their_avatar_admin_and_last_sign_in(server, admin_client):
    """S10.1: the Users screen shows each user's avatar, whether they are an admin, and when
    they last signed in, as kept."""
    make_user(server, "amy", admin=True)
    amy = sign_in(server, "amy")
    assert saved(edit(amy, "User", "/ui/api/profile", avatar=AVATAR))["avatar"] == AVATAR
    make_user(server, "ben")
    with server.db.read(unscoped="test") as s:
        signed_in = s.scalars(select(User.lastSignInAt).where(User.username == "amy")).one()
    assert signed_in is not None
    row = _row(admin_client, "amy")
    assert (row["avatar"], row["admin"]) == (AVATAR, True)
    assert amy.get("/ui/api/session").json()["user"]["avatar"] == AVATAR, "her own, beside her name"
    assert row["lastSignInAt"] == signed_in.isoformat().replace("+00:00", "Z")
    ben = _row(admin_client, "ben")
    assert (ben["avatar"], ben["admin"], ben["lastSignInAt"]) == (None, False, None)


def test_a_groups_row_names_the_built_in_admins_and_everyone(server, admin_client):
    """S10.2, S10.1.8: the built-in Admins and Everyone are marked so on the Groups screen; a
    group made is not."""
    made = make(admin_client, "Group", name="Household").json()
    rows = {g["name"]: g["builtIn"] for g in admin_client.get("/ui/api/groups").json()["items"]}
    assert rows == {"Admins": "admins", "Everyone": "everyone", "Household": None}
    assert made["builtIn"] is None


def test_a_linked_servers_user_is_not_one_an_admin_manages(server, admin_client):
    """S10.4: a linked server's users are listed for sharing, but managed on their own server:
    an admin's actions here find no such user."""
    with server.db.tx(unscoped="test") as s:
        link = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
        )
        s.add(link)
        s.flush()
        ann = User(id=ids.new_id("User"), personId=people.make(s, "Ann", "female", SYSTEM).id,
                   username="ann", displayName="Ann", linkId=link.id, remoteId="ann")  # fmt: skip
        s.add(ann)
        ann_id = ann.id
    for path in (f"/ui/api/users/{ann_id}/invitation", f"/ui/api/users/{ann_id}/two-step/reset"):
        r = admin_client.post(path)
        assert (r.status_code, r.json()["code"]) == (404, "resource-not-found"), path


def test_a_group_not_there_is_refused_as_not_found_in_its_words(admin_client):
    gone = {"id": new_id("Group"), "version": 1}
    r = change(admin_client, "Group", gone, name="Family")
    assert r.status_code == 404, r.text
    assert [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]] == [
        (None, "resource-not-found", msg.text("resource-not-found"), gone["id"])
    ]


def test_only_a_change_of_who_is_an_admin_asks_the_password_again(server, admin_client):
    """S13.7.2: an admin's groups changed with Admins kept asks nothing; taking Admins away
    asks the password again."""
    make_user(server, "amy", admin=True)
    household = make(admin_client, "Group", name="Household").json()["id"]
    with server.db.read(unscoped="test") as s:
        admins = accounts.admins_group(s).id
    stale(server)
    added = {"add": [household], "remove": []}
    amy = saved(change(admin_client, "User", _row(admin_client, "amy"), groupIds=added))
    assert sorted(amy["groupIds"]) == sorted([admins, household])
    r = change(admin_client, "User", amy, groupIds={"add": [], "remove": [admins]})
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required", r.text


def _group_row(c, name: str) -> dict:
    return next(g for g in c.get("/ui/api/groups").json()["items"] if g["name"] == name)


def _errors(r) -> list[tuple]:
    return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]


def test_only_an_admin_puts_a_user_in_a_group_their_own_profile_included(server, admin_client):
    """S10.1.8: groups are an admin's to make up; a user's own record, saved from their
    Profile, can't put them in one."""
    make_user(server, "amy")
    amy = sign_in(server, "amy")
    with server.db.read(unscoped="test") as s:
        admins = accounts.admins_group(s).id
    p = amy.get("/ui/api/profile").json()
    r = change(amy, "User", p, groupIds={"add": [admins], "remove": []})
    assert r.status_code == 403, r.text
    assert _errors(r) == [(None, "admins-only", msg.text("admins-only"))]
    assert _row(admin_client, "amy")["groupIds"] == []


@pytest.mark.parametrize(
    ("fields", "at"),
    [
        ({"birthDate": "1980-01-01", "sex": "male"}, "birthDate"),
        # The name, which an admin may change, sorts first: the refusal is at the part they
        # may not.
        ({"displayName": "Amy Ray", "sex": "male"}, "sex"),
    ],
)
def test_an_admin_is_refused_another_users_profile_at_the_first_field_they_may_not_change(
    server, admin_client, fields, at
):
    """S10.1: a user's profile is theirs, but for the name an admin corrects; an admin sending
    parts of it is refused at the first of those sent that they may not change, in its words."""
    make_user(server, "amy")
    r = change(admin_client, "User", _row(admin_client, "amy"), **fields)
    assert r.status_code == 403, r.text
    assert _errors(r) == [(at, "profile-user-only", msg.text("profile-user-only"))]


def test_each_user_switched_off_in_one_save_has_their_pages_told(server, admin_client, monkeypatch):
    """S10.1.7: switching a user off ends their sessions at once and their open pages are told
    they were disabled, each of them when one save switches off two. The live stream is the
    boundary recorded: what it would send, not a page reading it."""
    told = []
    monkeypatch.setattr(server.events, "publish",
                        lambda kind, data=None, users=None, session_hash=None, spare=None:
                        told.append((kind, data, sorted(users or []), spare)))  # fmt: skip
    ids_ = {name: make_user(server, name).id for name in ("amy", "ben")}
    for name in ids_:
        sign_in(server, name)
    ops = [{"op": "update", "entity": "User", "id": row["id"], "version": row["version"],
            "fields": {"active": False}}
           for row in (_row(admin_client, name) for name in ids_)]  # fmt: skip
    r = admin_client.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text
    ended = sorted(x for x in told if x[0] == "session")
    want = [("session", {"state": "disabled"}, [ids_[name]], None) for name in ids_]
    assert ended == sorted(want)


def test_only_a_change_of_the_admins_members_asks_the_password_again(server, admin_client):
    """S13.7.2: another group's members changed asks nothing; the Admins' asks the password
    again."""
    amy, ben = make_user(server, "amy"), make_user(server, "ben")
    household = make(admin_client, "Group", name="Household", memberIds=[amy.id]).json()
    stale(server)
    out = saved(change(admin_client, "Group", household, memberIds={"add": [ben.id], "remove": []}))
    assert sorted(out["memberIds"]) == sorted([amy.id, ben.id])
    admins = _group_row(admin_client, "Admins")
    r = change(admin_client, "Group", admins, memberIds={"add": [amy.id], "remove": []})
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required", r.text


def test_the_admins_keep_their_name_and_stay_active_whatever_the_password(server, admin_client):
    """S10.1.8: the built-in Admins keep their name and stay active. Neither makes or unmakes
    an admin, so it is refused as such, not asked the password again (S13.7.2)."""
    admins = _group_row(admin_client, "Admins")
    stale(server)
    words = msg.text("admins-group-built-in")
    for fields, at in (({"name": "Bosses"}, "name"), ({"active": False}, "active")):
        r = change(admin_client, "Group", admins, **fields)
        assert r.status_code == 422, r.text
        assert _errors(r) == [(at, "admins-group-built-in", words)], fields
