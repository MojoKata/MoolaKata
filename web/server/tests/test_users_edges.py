"""Users and Groups' edges (requirements S10.1, S10.2): what the Users and Groups screens show
of each, what is refused as not found, and when a change of groups asks the password again."""

from conftest import make_user, sign_in, stale
from edits import change, edit, make, new_id, saved
from sqlalchemy import select

from moolakata import ids, people
from moolakata.auth import users as accounts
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
    assert row["lastSignInAt"] == signed_in.isoformat().replace("+00:00", "Z")
    ben = _row(admin_client, "ben")
    assert (ben["avatar"], ben["admin"], ben["lastSignInAt"]) == (None, False, None)


def test_a_groups_row_names_the_built_in_admins(server, admin_client):
    """S10.2: the built-in Admins are marked so on the Groups screen; a group made is not."""
    made = make(admin_client, "Group", name="Household").json()
    rows = {g["name"]: g["builtIn"] for g in admin_client.get("/ui/api/groups").json()["items"]}
    assert rows == {"Admins": "admins", "Household": None}
    assert made["builtIn"] is None


def test_a_linked_servers_user_is_not_one_an_admin_manages(server, admin_client):
    """S10.4: a linked server's users are listed for sharing, but managed on their own server:
    an admin's actions here find no such user."""
    with server.db.tx(unscoped="test") as s:
        link = Link(id=ids.new_id("Link"), state="active", role="inviter")
        s.add(link)
        s.flush()
        ann = User(id=ids.new_id("User"), personId=people.make(s, "Ann", "female").id,
                   username="ann", displayName="Ann", linkId=link.id, remoteId="ann")  # fmt: skip
        s.add(ann)
        ann_id = ann.id
    for path in (f"/ui/api/users/{ann_id}/invitation", f"/ui/api/users/{ann_id}/two-step/reset"):
        r = admin_client.post(path)
        assert (r.status_code, r.json()["code"]) == (404, "not-found"), path


def test_a_group_not_there_is_refused_as_not_found_in_its_words(admin_client):
    gone = {"id": new_id("Group"), "version": 1}
    r = change(admin_client, "Group", gone, name="Family")
    assert r.status_code == 404, r.text
    assert [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]] == [
        (None, "not-found", "Not found", gone["id"])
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
