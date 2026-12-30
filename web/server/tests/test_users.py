import datetime as dt
import re

import pytest
from conftest import make_user, new_client, sign_in
from devmode import dev_services, set_public_url
from edits import change, make, save_settings, saved
from sqlalchemy import select
from told import kinds, last_link, mails

from moolakata import ids, settings
from moolakata.auth import passwords
from moolakata.auth import users as accounts
from moolakata.auth.tokens import digest
from moolakata.errors import FieldError, Problem
from moolakata.ids import SYSTEM
from moolakata.people import ONE_LINE
from moolakata.store.entities.core import Activity
from moolakata.store.entities.users import OneTimeToken, Session, User
from moolakata.store.sortings import ordered

PW = "a long user passphrase"


# ---------- signing in and sessions (S13.7.1) ----------


def test_sign_in_by_username_or_email_with_a_strict_cookie(client, server):
    make_user(server, "jane")
    for login in ("jane", "JANE", "jane@home.lan", "Jane@Home.LAN"):
        r = client.post("/ui/api/session", json={"login": login, "password": PW})
        assert r.status_code == 200, login
    cookie = r.headers["set-cookie"]
    for part in ("mk_session=", "Path=/ui", "HttpOnly", "Secure", "SameSite=Strict"):
        assert part in cookie
    token = client.cookies.get("mk_session")
    with server.db.read(unscoped="test") as s:
        hashes = list(s.scalars(select(Session.tokenHash)))
    assert token not in hashes  # stored as a hash only
    assert len(token) >= 43


def _rows(server) -> dict[str, int]:
    """Each table's row count, Activity's left out."""
    from sqlalchemy import func

    from moolakata.store.tables import metadata

    with server.db.read(unscoped="test") as s:
        return {
            t.name: s.scalar(select(func.count()).select_from(t))
            for t in metadata.sorted_tables
            if t is not Activity.__table__
        }


def test_wrong_passwords_lock_the_address_and_only_slow_the_username(client, server):
    """S13.7.5.1: ten failures lock the address they came from, whoever they named; the
    username is slowed, never locked, so nobody can lock an admin out from afar."""
    from conftest import ORIGIN
    from fastapi.testclient import TestClient

    make_user(server, "john")
    before = _rows(server)
    for _ in range(9):
        r = client.post("/ui/api/session", json={"login": "john", "password": "wrong"})
        assert r.status_code == 401
        assert r.json()["code"] == "bad-credentials"
    r = client.post("/ui/api/session", json={"login": "nobody", "password": "wrong"})
    assert r.json()["code"] == "bad-credentials"  # the same answer as a wrong password
    # The tenth failure from this address locks the address: even the right password waits.
    r = client.post("/ui/api/session", json={"login": "john", "password": PW})
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) > 800
    assert "signin.locked" in kinds(server)
    assert kinds(server).count("signin.failed") == 9  # the tenth is recorded as the lockout
    # The counters are held in memory (S13.7.5.5): no table but Activity gained a row.
    assert _rows(server) == before
    # From another address, john still signs in: the username was slowed, not locked.
    elsewhere = TestClient(client.app, base_url=ORIGIN, client=("192.168.1.9", 50000))
    r = elsewhere.post(
        "/ui/api/session", json={"login": "john", "password": PW}, headers={"Origin": ORIGIN}
    )
    assert r.status_code == 200, r.text


def test_failed_sign_ins_are_logged_for_admins_about_the_user_named_and_lock_by_settings_figures(
    client, server
):
    """S13.7.5.1 and S16.3: each failure is an entry for the admins, about the user it named
    (none for a login naming nobody); the one reaching Settings' figure locks the address for
    Settings' minutes, here 3 failures for an hour, and is logged as the lockout."""
    john = make_user(server, "john")
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "lockoutFailures", 3, SYSTEM)
        settings.put(s, "lockoutMinutes", 60, SYSTEM)
    before = _activity_ids(server)
    for login in ("john", "nobody", "john"):
        r = client.post("/ui/api/session", json={"login": login, "password": "wrong"})
        assert r.status_code == 401 and r.json()["code"] == "bad-credentials", login
    assert _new_activity(server, before) == [
        ("signin.failed", SYSTEM, "user", john.id, john.id, True, "{}"),
        ("signin.failed", SYSTEM, None, None, None, True, "{}"),
        ("signin.locked", SYSTEM, "user", john.id, john.id, True, "{}"),
    ]
    r = client.post("/ui/api/session", json={"login": "john", "password": PW})
    assert r.status_code == 429 and 59 * 60 < int(r.headers["retry-after"]) <= 60 * 60 + 1


def test_sign_out_ends_every_session_of_the_user(server):
    make_user(server, "bart")
    a, b = sign_in(server, "bart"), sign_in(server, "bart")
    assert a.delete("/ui/api/session").status_code == 204
    assert b.get("/ui/api/session").status_code == 401
    assert a.get("/ui/api/session").status_code == 401


def test_sessions_expire_when_idle_and_absolutely(server):
    make_user(server, "dan")
    c = sign_in(server, "dan")
    with server.db.tx(unscoped="test") as s:
        row = s.scalars(select(Session)).one()
        row.lastSeenAt -= dt.timedelta(hours=9)
    r = c.get("/ui/api/session")
    assert r.status_code == 401 and r.json()["code"] == "session-expired"
    c = sign_in(server, "dan")
    with server.db.tx(unscoped="test") as s:
        row = s.scalars(select(Session)).one()
        row.expiresAt = accounts.now() - dt.timedelta(seconds=1)
    assert c.get("/ui/api/session").status_code == 401


def test_the_session_lifetimes_are_read_in_minutes(server):
    # S16.3: both lifetimes are kept in minutes, typed as durations (S12.13).
    from moolakata.auth import sessions

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "sessionIdleMinutes", 90, SYSTEM)
        settings.put(s, "sessionAbsoluteMinutes", 1500, SYSTEM)
    assert server.session_max_age() == 1500 * 60
    make_user(server, "dan")
    c = sign_in(server, "dan")
    with server.db.tx(unscoped="test") as s:
        row = s.scalars(select(Session)).one()
        assert row.expiresAt - row.createdAt == dt.timedelta(minutes=1500)
        row.lastSeenAt = accounts.now() - dt.timedelta(minutes=89)
    assert c.get("/ui/api/session").status_code == 200
    with server.db.tx(unscoped="test") as s:
        s.scalars(select(Session)).one().lastSeenAt = accounts.now() - dt.timedelta(minutes=91)
    r = c.get("/ui/api/session")
    assert r.status_code == 401 and r.json()["code"] == "session-expired"
    # The hourly prune reads the idle lifetime the same way.
    sign_in(server, "dan")
    with server.db.tx(unscoped="test") as s:
        s.scalars(select(Session)).one().lastSeenAt = accounts.now() - dt.timedelta(minutes=91)
    with server.db.tx(unscoped="test") as s:
        assert sessions.prune(s) == 1


def test_a_change_of_privilege_gives_a_new_token(server, admin_client):
    john = make_user(server, "john")
    c = sign_in(server, "john")
    before = c.cookies.get("mk_session")
    with server.db.read(unscoped="test") as s:
        admins = accounts.admins_group(s)
    groups = admin_client.get("/ui/api/groups").json()["items"]
    g = next(g for g in groups if g["id"] == admins.id)
    saved(change(admin_client, "Group", g, memberIds={"add": [john.id], "remove": []}))
    r = c.get("/ui/api/session")
    assert r.json()["user"]["admin"] is True
    assert c.cookies.get("mk_session") != before
    with new_client(server) as old:
        old.cookies.set("mk_session", before, domain="mk.test", path="/ui")
        assert old.get("/ui/api/session").status_code == 401


# ---------- invitations (S10.1.3) ----------


def test_invitation_needs_the_public_url_outside_dev_mode(admin_client):
    r = make(
        admin_client, "User", displayName="Eve", username="eve", email="eve@home.lan", sex="female"
    )
    assert r.status_code == 422
    assert r.json()["errors"][0]["field"] == "publicUrl"


def test_invite_join_and_sign_in(admin_client, server):
    set_public_url(server)
    r = make(
        admin_client,
        "User",
        displayName="Eve Shaw",
        username="Eve",
        email="eve@home.lan",
        sex="female",
    )
    assert r.status_code == 200, r.text
    assert r.json()["invited"] is True and r.json()["username"] == "eve"
    msg = mails(server)[-1]
    assert msg["To"] == "eve@home.lan"
    path, token = last_link(server)
    assert path == "https://money.home.lan/ui/welcome"
    with new_client(server) as eve:
        assert (
            eve.post("/ui/api/invitations/lookup", json={"token": token}).json()["username"]
            == "eve"
        )
        r = eve.post(
            "/ui/api/invitations/accept", json={"token": token, "password": "password1234"}
        )
        assert r.json()["errors"][0]["code"] == "password-too-common"
        r = eve.post("/ui/api/invitations/accept", json={"token": token, "password": PW})
        assert r.status_code == 200 and r.json()["user"]["username"] == "eve"
        assert eve.get("/ui/api/profile").status_code == 200
        r = eve.post("/ui/api/invitations/accept", json={"token": token, "password": PW})
        assert r.status_code == 404
    uid = admin_client.get("/ui/api/users").json()["items"]
    eve_row = next(u for u in uid if u["username"] == "eve")
    assert eve_row["invited"] is False
    r = admin_client.post(f"/ui/api/users/{eve_row['id']}/invitation")
    assert r.status_code == 409
    assert "user.invited" in kinds(server) and "user.joined" in kinds(server)


def test_new_users_are_checked_field_by_field(admin_client, server):
    set_public_url(server)
    make_user(server, "taken")
    r = make(
        admin_client,
        "User",
        displayName="",
        username="taken",
        email="taken@home.lan",
        groupIds=["Group_00000000000000000000000001"],
    )
    fields = {e["field"] for e in r.json()["errors"]}
    assert fields == {"displayName", "username", "email", "sex", "groupIds"}


def _invite_eve(admin_client, server, address="eve@hme.lan") -> tuple[dict, str]:
    """Eve invited at a mistyped address: her row, and the link mailed there."""
    set_public_url(server)
    r = make(admin_client, "User", displayName="Eve", username="eve", email=address, sex="female")
    assert r.status_code == 200, r.text
    return r.json(), last_link(server)[1]


def _link_works(server, token: str) -> bool:
    with new_client(server) as c:
        return c.post("/ui/api/invitations/lookup", json={"token": token}).status_code == 200


def test_correcting_an_invited_address_ends_the_old_link_and_sends_one_to_the_new(
    admin_client, server
):
    """The link mailed to the mistyped address stops working, and one invitation goes to the
    corrected one, recorded as a correction and a resend (S10.1.3)."""
    eve, old = _invite_eve(admin_client, server)
    sent = len(mails(server))
    eve = saved(change(admin_client, "User", eve, email="eve@home.lan"))
    assert eve["email"] == "eve@home.lan" and eve["invitationLive"] is True
    assert [m["To"] for m in mails(server)[sent:]] == ["eve@home.lan"]
    assert not _link_works(server, old)
    _, new = last_link(server)
    with new_client(server) as c:
        r = c.post("/ui/api/invitations/accept", json={"token": new, "password": PW})
        assert r.status_code == 200 and r.json()["user"]["username"] == "eve"
    assert kinds(server)[-3:-1] == ["user.updated", "user.invitation-resent"]


def test_an_unchanged_address_sends_nothing_and_keeps_the_link(admin_client, server):
    """The same address, in other case or with spaces, is no correction: no mail, and the
    link sent stays the one that works."""
    eve, link = _invite_eve(admin_client, server, "eve@home.lan")
    sent = len(mails(server))
    eve = saved(change(admin_client, "User", eve, email=" EVE@Home.LAN "))
    eve = saved(change(admin_client, "User", eve, displayName="Eve Shaw"))
    assert eve["email"] == "eve@home.lan" and eve["invitationLive"] is True
    assert len(mails(server)) == sent and _link_works(server, link)
    assert "user.invitation-resent" not in kinds(server)


def test_any_other_problem_sending_refuses_the_correction_whole(admin_client, server, monkeypatch):
    """Only a missing public URL lets the address change without the invitation; any other
    problem sending it refuses the save, so the old link and address stand together."""
    from moolakata.errors import Problem

    eve, old = _invite_eve(admin_client, server)

    def broken(*a, **k):
        raise Problem(503, "mail-down", "The mail relay is down.")

    monkeypatch.setattr(accounts, "_send_invitation", broken)
    r = change(admin_client, "User", eve, email="eve@home.lan")
    assert r.status_code == 503 and "mail-down" in r.text
    monkeypatch.undo()
    with server.db.read(unscoped="test") as s:
        assert s.get(User, eve["id"]).email == "eve@hme.lan"
    assert _link_works(server, old)


def test_a_correction_with_no_public_url_ends_the_old_link_and_sends_none(admin_client, server):
    """With no public URL there is no link to build: the address is still corrected and the
    old link ended, so the wrong mailbox can't use it; Resend invitation sends it later."""
    from moolakata.store.entities.core import Setting

    eve, old = _invite_eve(admin_client, server)
    with server.db.tx(unscoped="test") as s:
        s.delete(s.scalars(select(Setting).where(Setting.key == "publicUrl")).one())
    sent = len(mails(server))
    eve = saved(change(admin_client, "User", eve, email="eve@home.lan"))
    assert eve["email"] == "eve@home.lan" and eve["invitationLive"] is False
    assert len(mails(server)) == sent and not _link_works(server, old)
    assert kinds(server)[-1] == "user.updated"
    set_public_url(server)
    assert admin_client.post(f"/ui/api/users/{eve['id']}/invitation").status_code == 204
    assert mails(server)[-1]["To"] == "eve@home.lan"
    assert _link_works(server, last_link(server)[1])


def test_a_confirmed_new_address_ends_a_reset_link_sent_to_the_old_one(client, server):
    """Whoever holds the old mailbox can't reset the password from a link mailed there before the
    change (S10.1.5)."""
    set_public_url(server)
    make_user(server, "hal")
    c = sign_in(server, "hal")
    assert client.post("/ui/api/password-reset", json={"login": "hal"}).status_code == 204
    _, reset = last_link(server)
    assert c.post("/ui/api/profile/email", json={"email": "hal@new.lan"}).status_code == 204
    _, confirm = last_link(server)
    assert c.post("/ui/api/email-change/confirm", json={"token": confirm}).status_code == 204
    r = client.post(
        "/ui/api/password-reset/confirm", json={"token": reset, "password": "a new long passphrase"}
    )
    assert r.status_code == 404
    assert sign_in(server, "hal")  # the password stands


def test_a_new_address_ends_only_its_own_users_links(client, server):
    """Another user's reset link, mailed to them, works on after this user's address changes."""
    set_public_url(server)
    make_user(server, "hal")
    make_user(server, "ivy")
    assert client.post("/ui/api/password-reset", json={"login": "ivy"}).status_code == 204
    _, ivys = last_link(server)
    c = sign_in(server, "hal")
    assert c.post("/ui/api/profile/email", json={"email": "hal@new.lan"}).status_code == 204
    _, confirm = last_link(server)
    assert c.post("/ui/api/email-change/confirm", json={"token": confirm}).status_code == 204
    r = client.post(
        "/ui/api/password-reset/confirm", json={"token": ivys, "password": "a new long passphrase"}
    )
    assert r.status_code == 204


def test_an_address_is_set_only_where_the_links_mailed_to_the_old_one_end():
    """Every case of one kind of bug: a link outliving the address it was mailed to. A user's
    address is assigned in one place, `_set_email`, which ends them; a linked server's users,
    mirrored, have no password and so no link."""
    import ast
    from pathlib import Path

    import moolakata

    root = Path(moolakata.__file__).parent
    found = set()
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(fn):
                targets = node.targets if isinstance(node, ast.Assign) else []
                if any(isinstance(t, ast.Attribute) and t.attr == "email" for t in targets):
                    # Under a mutation run a function's changed copies are x_<name>__mutmut_<n>.
                    name = re.sub(r"^x_(.+)__mutmut_\w+$", r"\1", fn.name)
                    found.add(f"{path.relative_to(root).as_posix()}:{name}")
    assert found == {"auth/users.py:_set_email", "links/manage.py:apply_directory"}


PURPOSES = ("invitation", "reset", "email-change", "two-step")


def test_every_purpose_a_link_has_is_judged_here():
    """A new purpose in the schema needs a decision below: does it end with the address?"""
    from moolakata.store.tables.users import OneTimeToken as table

    checks = [str(c.sqltext) for c in table.constraints if hasattr(c, "sqltext")]
    (check,) = [c for c in checks if c.startswith("purpose IN")]
    assert set(re.findall(r"'([a-z-]+)'", check)) == set(PURPOSES)
    assert set(accounts.MAILED) < set(PURPOSES)


@pytest.mark.parametrize("new", ["fay@new.lan", "fay@home.lan", None])
def test_a_new_address_ends_the_links_mailed_to_the_old_one_and_only_those(server, new):
    """Every purpose against each kind of change: an invitation or a reset was mailed to the old
    address and ends with it; a pending change's link went to the new address it names, and a
    two-step sign-in is the user's own, so both stay. The same address ends nothing."""
    from moolakata.store.entities.users import OneTimeToken

    fay = make_user(server, "fay", email="fay@home.lan")
    with server.db.tx(unscoped="test") as s:
        u = s.get(User, fay.id)
        for purpose in PURPOSES:
            accounts._issue(s, u, purpose, dt.timedelta(hours=1), "fay@next.lan")
        accounts._set_email(s, u, new)
        s.flush()
        left = {
            t.purpose for t in s.scalars(select(OneTimeToken).where(OneTimeToken.userId == u.id))
        }
        assert u.email == new
    ended = set() if new == "fay@home.lan" else set(accounts.MAILED)
    assert left == set(PURPOSES) - ended


def test_only_admins_manage_users(server):
    make_user(server, "john")
    c = sign_in(server, "john")
    assert c.get("/ui/api/users").status_code == 403
    assert c.get("/ui/api/settings").status_code == 403


# ---------- password reset and change (S10.1.5) ----------


def test_password_reset(client, server):
    set_public_url(server)
    make_user(server, "fay")
    other = sign_in(server, "fay")
    assert client.post("/ui/api/password-reset", json={"login": "nobody"}).status_code == 204
    assert mails(server) == []
    assert client.post("/ui/api/password-reset", json={"login": "fay"}).status_code == 204
    path, token = last_link(server)
    assert path.endswith("/ui/reset")
    r = client.post(
        "/ui/api/password-reset/confirm", json={"token": token, "password": "a new long passphrase"}
    )
    assert r.status_code == 204
    assert other.get("/ui/api/session").status_code == 401  # every session ended
    assert (
        client.post(
            "/ui/api/password-reset/confirm",
            json={"token": token, "password": "another passphrase!"},
        ).status_code
        == 404
    )
    assert sign_in(server, "fay", "a new long passphrase")
    assert "changed" in mails(server)[-1]["Subject"]


def test_a_login_too_long_to_name_anyone_is_a_wrong_sign_in_never_kept(client, server):
    # S10.1.5: the same answer as any wrong sign-in; S13.7.5.5: nothing kept for its name.
    r = client.post("/ui/api/session", json={"login": "x" * 300, "password": "wrong"})
    assert r.status_code == 401 and r.json()["code"] == "bad-credentials"
    assert server.sign_in.held()["usernames"] == 0
    assert kinds(server).count("signin.failed") == 1, "counted against the address"


def test_ten_reset_requests_lock_the_address_as_ten_failed_sign_ins_do(client, server):
    """S13.7.5.1: ten password-reset requests lock the address they came from for 15 minutes,
    for sign-in and resets alike; another address is left alone."""
    from conftest import ORIGIN
    from fastapi.testclient import TestClient

    set_public_url(server)
    make_user(server, "fay")
    for _ in range(10):
        assert client.post("/ui/api/password-reset", json={"login": "fay"}).status_code == 204
    r = client.post("/ui/api/password-reset", json={"login": "fay"})
    assert r.status_code == 429 and 14 * 60 < int(r.headers["retry-after"]) <= 15 * 60 + 1
    r = client.post("/ui/api/session", json={"login": "fay", "password": PW})
    assert r.status_code == 429
    elsewhere = TestClient(client.app, base_url=ORIGIN, client=("192.168.1.9", 50000))
    r = elsewhere.post(
        "/ui/api/session", json={"login": "fay", "password": PW}, headers={"Origin": ORIGIN}
    )
    assert r.status_code == 200, "a reset request slows no username"


def test_reset_requests_lock_the_address_by_settings_figures(client, server):
    # S16.3's lockout, as for failed sign-ins: here 3 requests lock for an hour.
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "lockoutFailures", 3, SYSTEM)
        settings.put(s, "lockoutMinutes", 60, SYSTEM)
    for _ in range(3):
        assert client.post("/ui/api/password-reset", json={"login": "nobody"}).status_code == 204
    r = client.post("/ui/api/password-reset", json={"login": "nobody"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 59 * 60


def test_password_change_keeps_this_browser_signed_in(server):
    make_user(server, "gus")
    here, there = sign_in(server, "gus"), sign_in(server, "gus")
    r = here.post(
        "/ui/api/profile/password",
        json={"currentPassword": "wrong", "newPassword": "a fresh passphrase!"},
    )
    assert r.json()["errors"][0]["field"] == "currentPassword"
    r = here.post(
        "/ui/api/profile/password",
        json={"currentPassword": PW, "newPassword": "a fresh passphrase!"},
    )
    assert r.status_code == 204
    assert here.get("/ui/api/profile").status_code == 200
    assert there.get("/ui/api/profile").status_code == 401


def test_a_password_change_leaves_its_browsers_old_session_a_few_seconds(server):
    """S13.7.1: a request the browser sent before its fresh cookie reached it (a list read again
    at a stream's word) is still answered with its old token; the old one ends 10 seconds on,
    and the user's other sessions at once."""
    import httpx

    from moolakata.auth import sessions

    make_user(server, "ivy")
    here, there = sign_in(server, "ivy"), sign_in(server, "ivy")
    old = here.cookies.get(sessions.COOKIE)
    r = here.post(
        "/ui/api/profile/password",
        json={"currentPassword": PW, "newPassword": "a fresh passphrase!"},
    )
    assert r.status_code == 204 and here.cookies.get(sessions.COOKIE) != old
    stale = httpx.Cookies({sessions.COOKIE: old})
    assert here.get("/ui/api/profile", cookies=stale).status_code == 200
    assert there.get("/ui/api/profile").status_code == 401
    with server.db.tx(unscoped="test") as s:
        row = sessions.by_hash(s, sessions.digest(old))
        assert row.expiresAt <= sessions.now() + dt.timedelta(seconds=sessions.REPLACED_SECONDS)
        row.expiresAt = sessions.now()
    assert here.get("/ui/api/profile", cookies=stale).status_code == 401
    assert here.get("/ui/api/profile").status_code == 200


def test_email_change_needs_recent_password_and_a_confirmed_link(server):
    set_public_url(server)
    make_user(server, "hal")
    c = sign_in(server, "hal")
    with server.db.tx(unscoped="test") as s:
        row = s.scalars(select(Session)).one()
        row.authAt -= dt.timedelta(minutes=11)
    r = c.post("/ui/api/profile/email", json={"email": "hal@new.lan"})
    assert r.status_code == 403 and r.json()["code"] == "reauth-required"
    assert c.post("/ui/api/session/reauth", json={"password": "wrong"}).status_code == 401
    assert c.post("/ui/api/session/reauth", json={"password": PW}).status_code == 204
    assert c.post("/ui/api/profile/email", json={"email": "hal@new.lan"}).status_code == 204
    assert mails(server)[-1]["To"] == "hal@new.lan"
    assert c.get("/ui/api/profile").json()["email"] == "hal@home.lan"
    assert c.get("/ui/api/profile").json()["pendingEmail"] == "hal@new.lan"
    _, token = last_link(server)
    assert c.post("/ui/api/email-change/confirm", json={"token": token}).status_code == 204
    assert c.get("/ui/api/profile").json()["email"] == "hal@new.lan"


def test_an_address_asked_for_is_checked_and_ones_own_is_not_taken(server):
    """A new address is refused at its field when it isn't one or another user has it; the
    user's own, typed again in another case, is theirs, not refused, and no change (S10.1.5)."""
    set_public_url(server)
    make_user(server, "hal")
    make_user(server, "ivy")
    c = sign_in(server, "hal")
    for address, code in (("not an address", "email-invalid"), ("IVY@home.lan", "email-taken")):
        r = c.post("/ui/api/profile/email", json={"email": address})
        assert r.status_code == 422, address
        assert (r.json()["errors"][0]["field"], r.json()["errors"][0]["code"]) == ("email", code)
        # Outside a save, the problem itself is its first refusal's, for a client reading it.
        assert (r.json()["code"], r.json()["detail"]) == (code, r.json()["errors"][0]["message"])
    assert c.post("/ui/api/profile/email", json={"email": "HAL@home.lan"}).status_code == 204
    assert mails(server) == []
    assert c.get("/ui/api/profile").json()["email"] == "hal@home.lan"


def test_an_address_taken_before_its_link_is_opened_is_refused(server):
    """The link confirms the address only if no one took it in the meantime."""
    set_public_url(server)
    make_user(server, "hal")
    c = sign_in(server, "hal")
    assert c.post("/ui/api/profile/email", json={"email": "hal@new.lan"}).status_code == 204
    _, token = last_link(server)
    make_user(server, "ivy", email="hal@new.lan")
    r = c.post("/ui/api/email-change/confirm", json={"token": token})
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "email-taken"
    assert c.get("/ui/api/profile").json()["email"] == "hal@home.lan"


def test_an_admins_edit_of_a_name_or_invited_address_is_checked(admin_client, server):
    """A blank name and a broken address are refused at their fields; an invited address
    corrected only in its case is the user's own, not taken (S10.1.3)."""
    eve, _ = _invite_eve(admin_client, server)
    for fields, field, code in (
        ({"displayName": " "}, "displayName", "name-required"),
        ({"email": "eve at home"}, "email", "email-invalid"),
    ):
        r = change(admin_client, "User", eve, **fields)
        assert r.status_code == 422, fields
        assert (r.json()["errors"][0]["field"], r.json()["errors"][0]["code"]) == (field, code)
    with server.db.tx(unscoped="test") as s:
        s.get(User, eve["id"]).email = "Eve@hme.lan"
    eve = next(u for u in admin_client.get("/ui/api/users").json()["items"] if u["id"] == eve["id"])
    assert saved(change(admin_client, "User", eve, email="eve@hme.lan"))["email"] == "eve@hme.lan"


# ---------- the active flag (S10.1.7) ----------


def test_deactivation_ends_sessions_and_reactivation_can_be_asked(admin_client, server):
    ivy = make_user(server, "ivy")
    c = sign_in(server, "ivy")
    row = next(u for u in admin_client.get("/ui/api/users").json()["items"] if u["id"] == ivy.id)
    assert saved(change(admin_client, "User", row, active=False))["active"] is False
    assert c.get("/ui/api/session").status_code == 401
    with new_client(server) as again:
        r = again.post("/ui/api/session", json={"login": "ivy", "password": PW})
        assert r.status_code == 403 and r.json()["code"] == "account-disabled"
        r = again.post("/ui/api/session", json={"login": "ivy", "password": "wrong"})
        assert r.status_code == 401  # a wrong password says nothing about the account
        body = {"login": "ivy", "password": PW}
        assert again.post("/ui/api/reactivation-requests", json=body).status_code == 204
    row = next(u for u in admin_client.get("/ui/api/users").json()["items"] if u["id"] == ivy.id)
    assert row["reactivationAskedAt"] is not None


def test_a_reactivation_request_answers_the_same_whatever_the_account(admin_client, server):
    # S10.1.7: right or wrong, active or not, asked already or not: one answer; a wrong
    # password counts as a sign-in's.
    ivy = make_user(server, "ivy")
    make_user(server, "jo")
    row = next(u for u in admin_client.get("/ui/api/users").json()["items"] if u["id"] == ivy.id)
    saved(change(admin_client, "User", row, active=False))
    asked = "/ui/api/reactivation-requests"
    with new_client(server) as c:
        answers = [
            c.post(asked, json=body).status_code
            for body in (
                {"login": "ivy", "password": PW},
                {"login": "ivy", "password": PW},
                {"login": "jo", "password": PW},
                {"login": "jo", "password": "wrong"},
                {"login": "nobody", "password": "wrong"},
            )
        ]
        assert answers == [204] * 5
    assert kinds(server).count("signin.failed") == 2
    assert kinds(server).count("user.reactivation-asked") == 1


def test_a_wrong_password_asked_again_counts_toward_the_lockout(server, monkeypatch):
    # S13.7.5.1: re-authentication and the current password are guarded as a sign-in is.
    from moolakata.ui import session

    monkeypatch.setattr(session.time, "sleep", lambda s: None)
    make_user(server, "kim")
    c = sign_in(server, "kim")
    for _ in range(5):
        assert c.post("/ui/api/session/reauth", json={"password": "wrong"}).status_code == 401
    for _ in range(5):
        r = c.post(
            "/ui/api/profile/password",
            json={"currentPassword": "wrong", "newPassword": "another long passphrase"},
        )
        assert r.status_code == 422 and r.json()["code"] == "password-wrong"
    assert c.post("/ui/api/session/reauth", json={"password": PW}).status_code == 429


def test_the_last_admin_stays(admin_client, server):
    with server.db.read(unscoped="test") as s:
        admin = s.scalars(select(User).where(User.username == "admin")).one()
        admins = accounts.admins_group(s)
    row = next(u for u in admin_client.get("/ui/api/users").json()["items"] if u["id"] == admin.id)
    r = change(admin_client, "User", row, active=False)
    assert r.status_code == 409 and r.json()["errors"][0]["code"] == "last-admin"
    g = next(g for g in admin_client.get("/ui/api/groups").json()["items"] if g["id"] == admins.id)
    r = change(admin_client, "Group", g, memberIds={"add": [], "remove": g["memberIds"]})
    assert r.status_code == 409
    for fields in ({"name": "Bosses"}, {"active": False}):
        r = change(admin_client, "Group", g, **fields)
        assert r.status_code == 422 and r.json()["errors"][0]["code"] == "group-built-in"


def test_one_of_two_admins_may_be_switched_off_and_the_last_is_refused_with_the_words_shown(
    admin_client, server
):
    amy = make_user(server, "amy", admin=True)
    rows = {u["username"]: u for u in admin_client.get("/ui/api/users").json()["items"]}
    assert saved(change(admin_client, "User", rows["amy"], active=False))["id"] == amy.id
    r = change(admin_client, "User", rows["admin"], active=False)
    words = "Cannot make the last active admin inactive: make someone else an admin first."
    assert r.status_code == 409
    [error] = r.json()["errors"]
    assert (error["field"], error["code"], error["message"]) == ("active", "last-admin", words)


def test_groups(admin_client, server):
    a, b = make_user(server, "amy"), make_user(server, "ben")
    r = make(admin_client, "Group", name="Household", memberIds=[a.id])
    assert r.status_code == 200
    g = r.json()
    r = make(admin_client, "Group", name="household")
    assert r.json()["errors"][0]["code"] == "name-taken"
    out = saved(change(admin_client, "Group", g, name="Family",
                       memberIds={"add": [b.id], "remove": []}))  # fmt: skip
    assert sorted(out["memberIds"]) == sorted([a.id, b.id])
    r = change(admin_client, "Group", g, name="Stale")
    assert r.status_code == 412 and r.json()["current"][0]["current"]["name"] == "Family"
    rows = {u["username"]: u for u in admin_client.get("/ui/api/users").json()["items"]}
    assert rows["ben"]["groupIds"] == [g["id"]]


def test_a_groups_name_is_checked_at_its_field_and_its_own_in_another_case_is_free(admin_client):
    """A group's name is refused at `name` (not a person's `displayName`) when blank or too
    long, made or changed; changing only its case is no clash with itself."""
    for bad, code in ((" ", "name-required"), ("x" * 81, "name-too-long")):
        r = make(admin_client, "Group", name=bad)
        assert r.status_code == 422, bad
        assert (r.json()["errors"][0]["field"], r.json()["errors"][0]["code"]) == (
            "name", code)  # fmt: skip
    g = make(admin_client, "Group", name="Family").json()
    r = change(admin_client, "Group", g, name=" ")
    assert r.status_code == 422
    assert (r.json()["errors"][0]["field"], r.json()["errors"][0]["code"]) == (
        "name", "name-required")  # fmt: skip
    assert saved(change(admin_client, "Group", g, name="FAMILY"))["name"] == "FAMILY"


# ---------- profile ----------


def test_profile_changes_are_checked_and_versioned(server):
    make_user(server, "joy")
    c = sign_in(server, "joy")
    p = c.get("/ui/api/profile").json()
    assert p["timeZone"] == "auto" and p["zone"]
    r = change(c, "User", p, alertEmails="none", birthYear=1979)
    assert saved(r)["alertEmails"] == "none" and saved(r)["version"] == p["version"] + 1
    r = change(c, "User", p, alertEmails="each")
    assert r.status_code == 412
    v = r.json()["current"][0]["current"]["version"]
    for bad in (
        {"avatar": "javascript:alert(1)"},
        {"alertEmails": "hourly"},
        {"bitcoinUnit": "bits"},
        {"birthYear": 1200},
    ):
        r = change(c, "User", {"id": p["id"], "version": v}, **bad)
        assert r.status_code == 422, bad
        assert r.json()["errors"][0]["field"] == next(iter(bad))


def test_a_users_profile_is_theirs_and_their_email_changes_by_request(server, admin_client):
    make_user(server, "kit")
    kit = sign_in(server, "kit")
    row = next(
        u for u in admin_client.get("/ui/api/users").json()["items"] if u["username"] == "kit"
    )
    r = change(admin_client, "User", row, alertEmails="none")
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "own-profile"
    p = kit.get("/ui/api/profile").json()
    assert change(kit, "User", p, email="kit@else.lan").status_code == 403
    assert change(kit, "User", p, active=False).status_code == 403


# ---------- settings ----------


def test_settings_are_checked_together_and_recorded(admin_client, server):
    r = admin_client.get("/ui/api/settings")
    assert r.json()["values"]["passwordMinLength"] == 12
    r = save_settings(admin_client, {"passwordMinLength": 4, "backupTime": "9pm"})
    assert {e["field"] for e in r.json()["errors"]} == {"passwordMinLength", "backupTime"}
    assert admin_client.get("/ui/api/settings").json()["values"]["passwordMinLength"] == 12
    r = save_settings(admin_client, {"passwordMinLength": 14, "householdName": "The Does"})
    assert r.status_code == 200
    assert admin_client.get("/ui/api/session").json()["household"]["name"] == "The Does"
    assert "settings.changed" in kinds(server)


# ---------- the live stream (S12.6) ----------


def test_the_stream_says_hello_and_ends(server):
    make_user(server, "kim")
    c = sign_in(server, "kim")
    server.stream_seconds = 0.2
    with c.stream("GET", "/ui/api/events") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    assert "event: hello" in body and '"version"' in body


def test_a_sign_in_from_a_new_address_is_emailed(client, server):
    """S10.1.9: once a user has signed in from somewhere, a sign-in from an address not seen
    in 30 days sends them a notice; the same address again does not."""
    from conftest import ORIGIN
    from fastapi.testclient import TestClient

    set_public_url(server)
    make_user(server, "gil")
    sign_in(server, "gil")  # the first address seen: nothing to compare with
    sign_in(server, "gil")
    assert [m["Subject"] for m in mails(server)] == []
    far = TestClient(client.app, base_url=ORIGIN, client=("203.0.113.9", 50000))
    r = far.post(
        "/ui/api/session", json={"login": "gil", "password": PW}, headers={"Origin": ORIGIN}
    )
    assert r.status_code == 200, r.text
    subjects = [m["Subject"] for m in mails(server)]
    assert subjects == ["MoolaKata · A sign-in from a new address"]
    assert "signin.new-address" in kinds(server)
    far.post("/ui/api/session", json={"login": "gil", "password": PW}, headers={"Origin": ORIGIN})
    assert len(mails(server)) == 1  # now a known address


def test_making_an_admin_needs_the_password_again(admin_client, server):
    """S13.7.2: changing who is in Admins, whichever route does it."""
    from conftest import stale

    from moolakata.auth import users as accounts

    with server.db.read(unscoped="test") as s:
        admins = accounts.admins_group(s).id
    make_user(server, "ivy")
    listed = admin_client.get("/ui/api/users").json()["items"]
    ivy = next(u for u in listed if u["username"] == "ivy")
    stale(server)
    # A change that leaves Admins alone asks nothing.
    ivy = saved(change(admin_client, "User", ivy, displayName="Ivy L."))
    r = change(admin_client, "User", ivy, groupIds={"add": [admins], "remove": []})
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required"
    r = make(
        admin_client,
        "User",
        displayName="Jo",
        username="jo",
        email="jo@home.lan",
        sex="female",
        groupIds=[admins],
    )
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required"


# ---------- who is an admin, and a live invitation, called directly ----------


def _admins_world(server) -> dict:
    """Admins and not: amy an admin, ben a Family member only, cat an admin no longer (her
    membership deleted), dan an inactive admin, eve a deleted one, fay a linked server's user
    in Admins; and the Family group, under "family"."""
    from moolakata import ids
    from moolakata.store.entities.links import Link
    from moolakata.store.entities.users import Group, UserGroup

    amy = make_user(server, "amy", admin=True)
    ben = make_user(server, "ben")
    cat, dan, eve, fay = (make_user(server, n, admin=True) for n in ("cat", "dan", "eve", "fay"))
    with server.db.tx(unscoped="test") as s:
        family = Group(id=ids.new_id("Group"), name="Family")
        s.add(family)
        s.flush()
        s.add(UserGroup(userId=ben.id, groupId=family.id, createdAt=accounts.now()))
        admins = accounts.admins_group(s).id
        [left] = s.scalars(
            select(UserGroup).where(UserGroup.userId == cat.id, UserGroup.groupId == admins)
        ).all()
        left.mark_deleted(SYSTEM)
        s.get(User, dan.id).active = False
        s.get(User, eve.id).mark_deleted(SYSTEM)
        link = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            role="joiner",
            peerName="doe-parents",
            householdName="Jeremy & Candace",
            address="https://parents.test",
            peerKey="k" * 43,
        )
        s.add(link)
        s.flush()
        # A linked server's user (S10.3.3) has no password here: it signs in there.
        remote = s.get(User, fay.id)
        remote.linkId, remote.remoteId, remote.passwordHash = link.id, "User_x", None
    return {"amy": amy, "ben": ben, "cat": cat, "dan": dan, "eve": eve, "fay": fay,
            "family": family.id}  # fmt: skip


def test_admins_are_the_live_active_local_members_of_the_admins_group(server):
    # S10.1.8. Read unscoped, as a sign-up's confirmation finds the admins to tell.
    w = _admins_world(server)
    with server.db.read(unscoped="test") as s:
        first = s.scalars(select(User).where(User.username == "admin")).one().id
        assert sorted(accounts.admin_ids(s)) == sorted([first, w["amy"].id])


def test_an_admin_is_a_live_member_of_the_live_active_admins_group_as_a_live_active_user(server):
    """S10.1.8: being an admin is a live membership of the built-in Admins group, while that
    group is active and not deleted, as an active user who isn't deleted; another group's member
    is none. Read unscoped, as the server's work reads it, where no access view leaves a
    deleted row out."""
    from sqlalchemy import text

    w = _admins_world(server)
    names = ("amy", "ben", "cat", "dan", "eve")
    with server.db.tx(unscoped="test") as s:
        assert [accounts.is_admin(s, w[n].id) for n in names] == [True] + [False] * 4
        # The built-in group, whichever order the rows come in (Family was made after it).
        s.execute(text("PRAGMA reverse_unordered_selects = ON"))
        try:
            admins = accounts.admins_group(s)
        finally:
            s.execute(text("PRAGMA reverse_unordered_selects = OFF"))
        assert (admins.builtIn, admins.name) == ("admins", "Admins")
        admins.active = False
        s.flush()
        assert not accounts.is_admin(s, w["amy"].id), "the group inactive"
        admins.active = True
        admins.mark_deleted(SYSTEM)
        s.flush()
        assert not accounts.is_admin(s, w["amy"].id), "the group deleted"
        again = accounts.admins_group(s)
        assert again.id != admins.id and (again.builtIn, again.deleted) == ("admins", False)


def test_a_users_groups_are_the_live_groups_of_their_live_memberships(server):
    """S10.1.8: a user's groups leave out a group deleted, its membership kept or not. Read
    unscoped, where no access view leaves a deleted group out."""
    from moolakata.store.entities.users import Group

    w = _admins_world(server)
    with server.db.tx(unscoped="test") as s:
        assert accounts.group_ids(s, w["ben"].id) == [w["family"]]
        s.get(Group, w["family"]).mark_deleted(SYSTEM)
        s.flush()
        assert accounts.group_ids(s, w["ben"].id) == []


def test_a_deleted_or_linked_user_signs_in_by_no_login_and_holds_no_username_or_email(server):
    """S10.1.10, schema.md §4.3: a deleted user's username and email address may be used
    again, and a linked server's user (S10.3.3) signs in there, not here: neither signs in by
    them nor holds them. A live local user's are theirs, and their email address another's is
    refused in the words shown. Read unscoped, where no access view leaves a deleted user out."""
    w = _admins_world(server)
    taken = [
        FieldError("email", "email-taken", "Already taken: another user has this email address.")
    ]
    with server.db.read(unscoped="test") as s:
        logins = ("eve", "fay", "eve@home.lan", "fay@home.lan")
        assert [accounts.by_login(s, x) for x in logins] == [None] * 4
        assert accounts.by_login(s, " AMY@home.lan ").id == w["amy"].id
        assert [accounts.username_held(s, n) for n in ("eve", "fay", "AMY")] == [False, False, True]
        assert accounts._email_problems(s, "eve@home.lan", None) == []
        assert accounts._email_problems(s, "fay@home.lan", None) == []
        assert accounts._email_problems(s, "amy@home.lan", w["amy"].id) == []
        assert accounts._email_problems(s, " Amy@home.lan ", w["ben"].id) == taken


def test_an_email_address_is_up_to_254_characters(server):
    """RFC 5321: an address is at most 254 characters: 254 is taken, 255 refused."""
    with server.db.read(unscoped="test") as s:
        assert accounts._email_problems(s, "a" * 245 + "@home.lan", None) == []
        assert accounts._email_problems(s, "a" * 246 + "@home.lan", None) == [
            FieldError("email", "email-invalid", "Must be an email address.")
        ]


@pytest.fixture
def frozen():
    from moolakata import clock

    clock.fix(dt.datetime(2026, 10, 13, 12, 0, 0, tzinfo=dt.UTC))
    yield clock.now()
    clock.fix(None)


def test_an_invitation_is_live_for_its_own_user_until_its_very_end(server, frozen):
    from moolakata.auth.tokens import digest
    from moolakata.store.entities.users import OneTimeToken

    ann, eve = make_user(server, "ann"), make_user(server, "eve")
    with server.db.tx(unscoped="test") as s:
        for user, purpose, ends in (
            (ann, "invitation", frozen + dt.timedelta(seconds=1)),
            (eve, "invitation", frozen),
            (eve, "reset", frozen + dt.timedelta(hours=1)),
        ):
            s.add(
                OneTimeToken(
                    tokenHash=digest(f"{user.username} {purpose}"),
                    purpose=purpose,
                    userId=user.id,
                    createdAt=frozen,
                    expiresAt=ends,
                )
            )
    with server.db.read(unscoped="test") as s:
        assert (accounts.invited(s, ann.id), accounts.invited(s, eve.id)) == (True, False)


# ---------- the first admin and the fields' own refusals, called directly ----------


def test_the_first_admin_is_made_once_an_admin_and_logged_as_their_own_doing(store, frozen):
    # S10.1.2: made only while the server has no users. 80 characters is a name's longest
    # (S10.1.1), counted without the spaces around it.
    name = "Pat " + "T" * 76
    with store.db.tx(unscoped="test") as s:
        uid = accounts.make_first_admin(
            s, f"  {name} ", "female", " Pat@Home.lan ", passwords.choose(PW, 12)
        ).id
    with store.db.read(unscoped="test") as s:
        u = s.get(User, uid)
        assert (u.username, u.displayName, u.email) == ("admin", name, "pat@home.lan")
        assert u.passwordChangedAt == frozen
        assert accounts.admin_ids(s) == [uid]
        [a] = s.scalars(select(Activity).where(Activity.kind == "user.created-first-admin"))
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins) == (
            uid,
            "user",
            uid,
            uid,
            True,
        )
    with pytest.raises(Problem) as e, store.db.tx(unscoped="test") as s:
        accounts.make_first_admin(s, "Sam", "male", "sam@home.lan", passwords.choose(PW, 12))
    assert (e.value.status, e.value.code, e.value.detail) == (
        409,
        "admin-exists",
        "This server's admin is set up already: sign in.",
    )


@pytest.mark.parametrize("name", ["", "P" * 81])
def test_the_first_admins_refusals_come_at_once_each_at_its_field_with_the_words_shown(store, name):
    # S10.1.2, R3.7: every refusal at once, the problem's own words the first one's.
    short = passwords.choose("short", 12)
    with pytest.raises(Problem) as e, store.db.tx(unscoped="test") as s:
        accounts.make_first_admin(s, name, "other", "nope", short)
    p = e.value
    words = "This field is required." if not name else "At most 80 characters."
    code = "name-required" if not name else "name-too-long"
    assert (p.status, p.code, p.detail) == (422, code, words)
    assert [(f.field, f.code, f.message) for f in p.errors] == [
        ("displayName", code, words),
        ("sex", "sex-invalid", "Must be female or male."),
        ("password", *short.problem),
        ("email", "email-invalid", "Must be an email address."),
    ]
    with store.db.read(unscoped="test") as s:
        assert not accounts.has_users(s)


def test_the_first_admins_name_of_more_than_one_line_is_refused_first(store):
    # S10.1.2, R3.7: the name's refusal is the first, so the problem's words are its.
    short = passwords.choose("short", 12)
    with pytest.raises(Problem) as e, store.db.tx(unscoped="test") as s:
        accounts.make_first_admin(s, "Pat\tTester", "other", "nope", short)
    assert (e.value.code, e.value.detail) == ("name-not-one-line", ONE_LINE)
    assert [f.field for f in e.value.errors] == ["displayName", "sex", "password", "email"]


def test_the_once_published_password_is_refused_only_at_the_welcome(store):
    # S10.1.2: no password is published, so the welcome refuses the one that once was;
    # anywhere else a password is judged by S13.7.3's rule alone.
    assert accounts.new_password(store.db, accounts.DEFAULT_PASSWORD).problem is None
    assert accounts.new_password(store.db, accounts.DEFAULT_PASSWORD, setup=True).problem == (
        accounts.IS_DEFAULT.code,
        accounts.IS_DEFAULT.message,
    )


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("N" * 80, None),
        (" " + "N" * 80 + " ", None),
        ("N" * 81, "At most 80 characters."),
        ("  ", "This field is required."),
        ("Pat\tTester", ONE_LINE),
    ],
)
def test_a_name_is_one_line_of_at_most_80_characters_refused_at_its_field(name, words):
    # S10.1.1, at the field the caller names (a group's is "name").
    code = {"At most 80 characters.": "name-too-long", ONE_LINE: "name-not-one-line"}.get(
        words, "name-required"
    )
    expected = [] if words is None else [FieldError("name", code, words)]
    assert accounts._name_problems(name, "name") == expected


def test_a_username_a_user_holds_is_taken_at_its_field_with_the_words_shown(server):
    make_user(server, "ann")
    with server.db.read(unscoped="test") as s:
        assert accounts._username_problems(s, "ann") == [
            FieldError("username", "username-taken", "Already taken: choose another username.")
        ]
        assert accounts._username_problems(s, "bob") == []


# ---------- a mailed link's token, called directly ----------


def _plant(s, user: User, purpose: str, ends: dt.datetime) -> str:
    """A link's token for `user`, kept as its hash as `_issue` keeps one: the token itself."""
    from moolakata.auth.tokens import digest
    from moolakata.store.entities.users import OneTimeToken

    token = f"{user.username} {purpose}"
    s.add(
        OneTimeToken(
            tokenHash=digest(token),
            purpose=purpose,
            userId=user.id,
            createdAt=ends - dt.timedelta(hours=1),
            expiresAt=ends,
        )
    )
    s.flush()
    return token


def test_a_new_link_ends_its_users_earlier_one_of_its_purpose_and_no_other(server, frozen):
    # S10.1.3: a user has one live link of a purpose; a new one ends the earlier, and leaves
    # the user's links of other purposes and other users' links as they were.
    from moolakata.auth.tokens import digest
    from moolakata.store.entities.users import OneTimeToken

    ann, eve = make_user(server, "ann"), make_user(server, "eve")
    later = frozen + dt.timedelta(days=1)
    with server.db.tx(unscoped="test") as s:
        kept = [_plant(s, u, p, later) for u in (ann, eve) for p in ("invitation", "reset")][1:]
        new = accounts._issue(s, s.get(User, ann.id), "invitation", dt.timedelta(hours=2), "x")
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(OneTimeToken).where(OneTimeToken.userId.in_([ann.id, eve.id])))
        assert sorted(r.tokenHash for r in rows) == sorted(map(digest, [*kept, new]))
        [row] = s.scalars(select(OneTimeToken).where(OneTimeToken.tokenHash == digest(new)))
        assert (row.purpose, row.userId, row.data, row.createdAt, row.expiresAt) == (
            "invitation",
            ann.id,
            "x",
            frozen,
            frozen + dt.timedelta(hours=2),
        )


@pytest.mark.parametrize(
    "look",
    [
        lambda s, token: accounts._take(s, token, "invitation").userId,
        lambda s, token: accounts.peek_invitation(s, token).id,
    ],
    ids=["take", "peek"],
)
def test_a_link_is_good_for_its_own_purpose_until_its_very_end_refused_with_the_words_shown(
    server, frozen, look
):
    # S10.1.3: a link opens only what it was mailed for, and not at or after its end.
    ann, eve = make_user(server, "ann"), make_user(server, "eve")
    with server.db.tx(unscoped="test") as s:
        live = _plant(s, ann, "invitation", frozen + dt.timedelta(seconds=1))
        ended = _plant(s, eve, "invitation", frozen)
        other = _plant(s, ann, "reset", frozen + dt.timedelta(hours=1))
    with server.db.read(unscoped="test") as s:
        assert look(s, live) == ann.id
        for token in (ended, other, "nobody's token"):
            with pytest.raises(Problem) as e:
                look(s, token)
            assert (e.value.status, e.value.code, e.value.detail) == (
                404,
                "link-not-valid",
                "This link has expired or was already used.",
            ), token


# ---------- an invitation, called directly ----------


def test_an_invitation_makes_a_user_the_admin_added_and_mails_a_link_for_seven_days(server, frozen):
    """S10.1.3: the invited user's person is added by the inviting admin (S10.10.2); the
    activity is about the new user, theirs and the admins'; the email names who invited and
    the household, and links to the welcome, built from the config (dev mode: localhost, no
    public URL), its link good for the 7 days it says."""
    from told import EXPIRES

    from moolakata.store.entities.education import Person

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "householdName", "Shaw", SYSTEM)
        by = accounts.by_login(s, "admin")
        u = accounts.invite(
            s, dev_services(server), by, " Eve Shaw ", " Eve ", " Eve@Home.LAN ", [], "female"
        )
        s.flush()
        assert (u.username, u.displayName, u.email) == ("eve", "Eve Shaw", "eve@home.lan")
        assert s.get(Person, u.personId).ownerId == by.id
        (a,) = s.scalars(select(Activity).where(Activity.kind == "user.invited")).all()
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins) == (
            by.id,
            "user",
            u.id,
            u.id,
            True,
        )
        uid = u.id
    (msg,) = mails(server)
    assert (msg["To"], msg["Subject"]) == ("eve@home.lan", "MoolaKata · Ada Admin invited you")
    assert msg[EXPIRES] == (frozen + dt.timedelta(days=7)).isoformat()
    path, token = last_link(server)
    assert path == f"https://localhost:{server.config.port}/ui/welcome"
    assert msg.get_body(("plain",)).get_content() == (
        "Hello Eve Shaw,\n\nAda Admin invited you to Shaw's server, where the household "
        "keeps its accounts, budgets and plans.\n\nYour username is eve. Choose your password "
        f"here:\n\n{path}#{token}\n\nThe link works once, for a week.\n"
    )
    with server.db.read(unscoped="test") as s:
        assert accounts.peek_invitation(s, token).id == uid


def test_an_invitations_refusals_come_at_once_each_at_its_field_with_the_words_shown(server):
    # S10.1.3, R3.7: every refusal at once; R3.11: a blank username is refused, never read as
    # one. Nothing is made and nothing mailed.
    with pytest.raises(Problem) as e, server.db.tx(unscoped="test") as s:
        accounts.invite(
            s,
            dev_services(server),
            accounts.by_login(s, "admin"),
            "Eve",
            "",
            "eve@home.lan",
            ["Group_00000000000000000000000001"],
            "other",
        )
    assert [(f.field, f.code, f.message) for f in e.value.errors] == [
        (
            "username",
            "username-invalid",
            "Must be 2 to 32 lowercase letters, digits, dots, dashes or underscores, starting "
            "with a letter or digit.",
        ),
        ("sex", "sex-invalid", "Must be female or male."),
        ("groupIds", "group-unknown", "Must be existing groups."),
    ]
    with server.db.read(unscoped="test") as s:
        assert accounts.by_login(s, "eve") is None
    assert mails(server) == []


def test_an_invitation_resent_to_a_user_who_has_joined_is_refused_with_the_words_shown(server):
    # S10.1.3: only a user who hasn't joined has an invitation to resend.
    ann = make_user(server, "ann")
    with pytest.raises(Problem) as e, server.db.tx(unscoped="test") as s:
        accounts.resend_invitation(
            s, dev_services(server), accounts.by_login(s, "admin"), s.get(User, ann.id)
        )
    words = "Ann has already joined."
    assert (e.value.status, e.value.code, e.value.detail) == (409, "already-joined", words)
    assert [(f.field, f.code, f.message) for f in e.value.errors] == [
        (None, "already-joined", words)
    ]
    assert mails(server) == []


# ---------- joining, and a reset, called directly ----------


def _invited(server, username: str) -> User:
    """A user invited who hasn't joined yet: no password."""
    u = make_user(server, username)
    with server.db.tx(unscoped="test") as s:
        s.get(User, u.id).passwordHash = None
    return u


def test_a_resent_invitation_is_the_admins_doing_about_the_user_theirs_and_the_admins(server):
    # S10.1.3, S10.8: the resend is logged like the invitation, about the invited user.
    eve = _invited(server, "eve")
    with server.db.tx(unscoped="test") as s:
        by = accounts.by_login(s, "admin")
        accounts.resend_invitation(s, dev_services(server), by, s.get(User, eve.id))
        s.flush()
        (a,) = s.scalars(select(Activity).where(Activity.kind == "user.invitation-resent")).all()
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins) == (
            by.id,
            "user",
            eve.id,
            eve.id,
            True,
        )
    (msg,) = mails(server)
    assert msg["To"] == "eve@home.lan"


def test_joining_keeps_the_password_chosen_now_ends_the_link_and_is_the_users_own_doing(
    server, frozen
):
    # S10.1.3: the invited user chooses their password through the link, which works once;
    # S10.8: joining is logged as the user's own doing, theirs and the admins'.
    from moolakata.store.entities.users import OneTimeToken

    eve = _invited(server, "eve")
    chosen = accounts.new_password(server.db, PW)
    with server.db.tx(unscoped="test") as s:
        token = _plant(s, eve, "invitation", frozen + dt.timedelta(days=1))
    with server.db.tx(unscoped="test") as s:
        assert accounts.accept_invitation(s, token, chosen).id == eve.id
    with server.db.read(unscoped="test") as s:
        u = s.get(User, eve.id)
        assert (u.passwordHash, u.passwordChangedAt) == (chosen.hash, frozen)
        assert s.scalars(select(OneTimeToken).where(OneTimeToken.userId == eve.id)).all() == []
        (a,) = s.scalars(select(Activity).where(Activity.kind == "user.joined")).all()
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins) == (
            eve.id,
            "user",
            eve.id,
            eve.id,
            True,
        )


def test_joining_with_a_password_the_rule_refuses_is_refused_at_its_field(server, frozen):
    # S10.1.5, R3.7: the password rule's refusal shows at the password field; nothing is kept.
    eve = _invited(server, "eve")
    chosen = accounts.new_password(server.db, "short")
    assert chosen.problem[0] == "password-too-short"
    with server.db.tx(unscoped="test") as s:
        token = _plant(s, eve, "invitation", frozen + dt.timedelta(days=1))
    with pytest.raises(Problem) as e, server.db.tx(unscoped="test") as s:
        accounts.accept_invitation(s, token, chosen)
    assert [(f.field, f.code, f.message) for f in e.value.errors] == [("password", *chosen.problem)]
    with server.db.read(unscoped="test") as s:
        assert s.get(User, eve.id).passwordHash is None


@pytest.mark.parametrize("purpose", ["invitation", "reset"])
def test_a_link_of_a_user_removed_or_switched_off_opens_nothing(server, frozen, purpose):
    # S10.1.7: a user switched off can't set a password through a link mailed earlier; nor can
    # a removed one (a linked server's user, S10.3.3).
    gone, off = make_user(server, "gon"), make_user(server, "off")
    chosen = accounts.new_password(server.db, "a new long passphrase")
    with server.db.tx(unscoped="test") as s:
        s.get(User, gone.id).mark_deleted(SYSTEM)
        s.get(User, off.id).active = False
        tokens = [_plant(s, u, purpose, frozen + dt.timedelta(hours=1)) for u in (gone, off)]
    for u, token in zip((gone, off), tokens, strict=True):
        with pytest.raises(Problem) as e, server.db.tx(unscoped="test") as s:
            if purpose == "invitation":
                accounts.accept_invitation(s, token, chosen)
            else:
                accounts.reset_password(s, dev_services(server), token, chosen)
        assert (e.value.status, e.value.code, e.value.detail) == (
            404,
            "link-not-valid",
            "This link has expired or was already used.",
        ), u.username
        with server.db.read(unscoped="test") as s:
            assert s.get(User, u.id).passwordHash == u.passwordHash, u.username


def test_a_reset_link_is_mailed_only_to_an_active_user_who_has_joined(server, frozen):
    # S10.1.5: a reset is mailed to an active user with a password, to their address; one
    # switched off or not yet joined gets nothing, and the asker is told the same either way.
    # Dev mode, no public URL: the link is built on localhost (S17.7).
    ann, bob = make_user(server, "ann"), make_user(server, "bob")
    _invited(server, "cyd")
    with server.db.tx(unscoped="test") as s:
        s.get(User, bob.id).active = False
    for login in ("bob", "cyd", "ann"):
        with server.db.tx(unscoped="test") as s:
            accounts.request_reset(s, dev_services(server), login)
    (msg,) = mails(server)
    assert (msg["To"], msg["Subject"]) == ("ann@home.lan", "MoolaKata · Reset your password")
    path, token = last_link(server)
    assert path == f"https://localhost:{server.config.port}/ui/reset"
    with server.db.read(unscoped="test") as s:
        assert accounts._take(s, token, "reset").userId == ann.id


# ---------- a password changed, called directly ----------


def test_a_password_change_is_refused_at_the_current_password_unless_it_was_found_right_and_is(
    server,
):
    # S10.1.5: the current password is asked for; one found wrong, one found right against a
    # hash changed since, and one found right with no new password chosen are all refused at
    # the current password, with the words shown, and nothing is kept.
    gus = make_user(server, "gus")
    chosen = accounts.new_password(server.db, "a fresh passphrase!")
    for checked, new in ((None, chosen), ("an earlier hash", chosen), (gus.passwordHash, None)):
        with pytest.raises(Problem) as e, server.db.tx(user=gus.id) as s:
            accounts.change_password(s, server.services, s.get(User, gus.id), checked, new)
        assert [(f.field, f.code, f.message) for f in e.value.errors] == [
            ("currentPassword", "password-wrong", "That is not your current password.")
        ], checked
    with server.db.read(unscoped="test") as s:
        assert s.get(User, gus.id).passwordHash == gus.passwordHash
    assert "user.password-changed" not in kinds(server)
    assert mails(server) == []


@pytest.mark.parametrize(
    ("held", "said"),
    [(0, ""), (1, " and its access token revoked"), (2, " and its 2 access tokens revoked")],
)
def test_a_changed_password_is_the_users_own_doing_and_mailed_with_the_tokens_it_stopped(
    server, frozen, held, said
):
    # S10.1.5: the new password is kept, changed now; S10.9.4: every access token of the user
    # stops, and S10.1.9: the email tells the user so, one token or many; S10.8: logged as the
    # user's own doing, about them, theirs and the admins'.
    from moolakata import tokens

    gus = make_user(server, "gus")
    chosen = accounts.new_password(server.db, "a fresh passphrase!")
    with server.db.tx(unscoped="test") as s:
        for i in range(held):
            tokens.make(s, gus.id, f"Laptop {i}", "all", [], 30)
    with server.db.tx(user=gus.id) as s:
        u = s.get(User, gus.id)
        accounts.change_password(s, server.services, u, u.passwordHash, chosen)
    with server.db.read(unscoped="test") as s:
        u = s.get(User, gus.id)
        assert (u.passwordHash, u.passwordChangedAt) == (chosen.hash, frozen)
        (a,) = s.scalars(select(Activity).where(Activity.kind == "user.password-changed")).all()
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins) == (
            gus.id,
            "user",
            gus.id,
            gus.id,
            True,
        )
    (msg,) = mails(server)
    assert (msg["To"], msg["Subject"]) == ("gus@home.lan", "MoolaKata · Your password was changed")
    assert msg.get_body(("plain",)).get_content() == (
        "Hello Gus,\n\nThe password for gus was just changed, and every session was signed out"
        f"{said}. If you did not do this, ask an admin to reset your account.\n"
    )


# ---------- an email change, called directly ----------


def test_an_email_change_mails_the_new_address_a_link_to_confirm_it_for_a_day(server, frozen):
    # S10.1.5: the new address takes effect only when a link sent to it is opened, a link that
    # works once, for 24 hours; S10.1.9: the email goes to the new address, built from the
    # config (dev mode: localhost, no public URL, S17.7), and says the old one stays in use.
    from told import EXPIRES

    hal = make_user(server, "hal")
    with server.db.tx(user=hal.id) as s:
        accounts.request_email_change(s, dev_services(server), s.get(User, hal.id), " Hal@New.LAN ")
    (msg,) = mails(server)
    assert (msg["To"], msg["Subject"]) == (
        "hal@new.lan",
        "MoolaKata · Confirm your new email address",
    )
    assert msg[EXPIRES] == (frozen + dt.timedelta(hours=24)).isoformat()
    path, token = last_link(server)
    assert path == f"https://localhost:{server.config.port}/ui/confirm-email"
    assert msg.get_body(("plain",)).get_content() == (
        "Hello Hal,\n\nTo use this address for hal, open this link:\n\n"
        f"{path}#{token}\n\nIt works once, for a day. Until then your old address stays in use.\n"
    )
    with server.db.read(unscoped="test") as s:
        row = accounts._take(s, token, "email-change")
        assert (row.userId, row.data) == (hal.id, "hal@new.lan")
        assert s.get(User, hal.id).email == "hal@home.lan"


def _email_link(server, user: User, address: str) -> str:
    """An email-change link to `address`, as `request_email_change` keeps one, for 24 hours."""
    with server.db.tx(unscoped="test") as s:
        return accounts._issue(
            s, s.get(User, user.id), "email-change", dt.timedelta(hours=24), address
        )


def test_a_confirmed_email_change_takes_effect_tells_the_old_address_and_is_the_users_own_doing(
    server, frozen
):
    # S10.1.5: the new address takes effect when its link is opened; S10.1.9: the old address
    # is told, once the change took effect, so a change the person didn't make is noticed;
    # S10.8: logged as the user's own doing, about them, theirs and the admins', naming the field.
    hal = make_user(server, "hal")
    token = _email_link(server, hal, "hal@new.lan")
    with server.db.tx(unscoped="test") as s:
        assert accounts.confirm_email_change(s, token, server.services).id == hal.id
    with server.db.read(unscoped="test") as s:
        assert s.get(User, hal.id).email == "hal@new.lan"
        (a,) = s.scalars(select(Activity).where(Activity.kind == "user.email-changed")).all()
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins, a.detail) == (
            hal.id,
            "user",
            hal.id,
            hal.id,
            True,
            '{"fields": ["email"]}',
        )
    (msg,) = mails(server)
    assert (msg["To"], msg["Subject"]) == (
        "hal@home.lan",
        "MoolaKata · Your email address was changed",
    )
    assert msg.get_body(("plain",)).get_content() == (
        "Hello Hal,\n\nThe email address for hal is now hal@new.lan. This address "
        "no longer receives its emails.\n\nIf you did not make this change, tell an admin at "
        "once.\n"
    )


def test_an_email_change_confirming_the_address_held_tells_no_one_and_logs_nothing(server, frozen):
    # S10.1.5: the address held is no change, so a link to it (one mailed before the address
    # came to be held) tells no one (S10.1.9) and is logged nowhere; the link is used up.
    hal = make_user(server, "hal")
    token = _email_link(server, hal, "hal@home.lan")
    before = _activity_ids(server)
    with server.db.tx(unscoped="test") as s:
        accounts.confirm_email_change(s, token, server.services)
    with server.db.read(unscoped="test") as s:
        assert s.get(User, hal.id).email == "hal@home.lan"
        assert accounts.token_by_hash(s, digest(token)) is None
    assert mails(server) == []
    assert _new_activity(server, before) == []


def test_asking_for_the_address_held_is_no_change(server, frozen):
    # S10.1.5: the address a user holds, asked for again in any case, mails no link, keeps
    # none and is logged nowhere.
    hal = make_user(server, "hal")
    before = _activity_ids(server)
    with server.db.tx(user=hal.id) as s:
        accounts.request_email_change(
            s, dev_services(server), s.get(User, hal.id), " HAL@home.lan "
        )
    assert mails(server) == []
    assert _new_activity(server, before) == []
    with server.db.read(unscoped="test") as s:
        assert s.scalars(select(OneTimeToken).where(OneTimeToken.userId == hal.id)).all() == []


def test_an_email_change_link_of_a_user_removed_or_switched_off_changes_nothing(server, frozen):
    # S10.1.7: a user switched off can't confirm an address through a link mailed earlier; nor
    # can a removed one (a linked server's user, S10.3.3), though still marked active.
    gone, off = make_user(server, "gon"), make_user(server, "off")
    tokens = [_email_link(server, u, f"{u.username}@new.lan") for u in (gone, off)]
    with server.db.tx(unscoped="test") as s:
        s.get(User, gone.id).mark_deleted(SYSTEM)
        s.get(User, off.id).active = False
    for u, token in zip((gone, off), tokens, strict=True):
        with pytest.raises(Problem) as e, server.db.tx(unscoped="test") as s:
            accounts.confirm_email_change(s, token, server.services)
        assert (e.value.status, e.value.code, e.value.detail) == (
            404,
            "link-not-valid",
            "This link has expired or was already used.",
        ), u.username
        with server.db.read(unscoped="test") as s:
            assert s.get(User, u.id).email == u.email, u.username
    assert mails(server) == []
    assert "user.email-changed" not in kinds(server)


# ---------- switching a user off and on, called directly ----------


def test_switching_a_user_off_ends_their_sessions_alone_and_is_the_admins_doing_about_them(
    server,
):
    # S10.1.7: switched off, the user's sessions end at once, and the ended ones are returned
    # so their pages are told (S10.1.5); no one else's session ends. S10.8: logged as the
    # admin's doing, about the user, theirs and the admins'. Nothing is mailed.
    from moolakata.auth import sessions
    from moolakata.auth.tokens import digest

    jo, kit = make_user(server, "jo"), make_user(server, "kit")
    with server.db.tx(unscoped="test") as s:
        jos = sorted(digest(sessions.create(s, jo.id, False)) for _ in range(2))
        kits = [digest(sessions.create(s, kit.id, False))]
    with server.db.tx(unscoped="test") as s:
        by = accounts.by_login(s, "admin")
        ended = accounts.set_active(s, server.services, by, s.get(User, jo.id), False)
        assert sorted(ended) == jos
        admin_id = by.id
    with server.db.read(unscoped="test") as s:
        assert s.get(User, jo.id).active is False
        assert list(s.scalars(select(Session.tokenHash).where(Session.userId == jo.id))) == []
        assert list(s.scalars(select(Session.tokenHash).where(Session.userId == kit.id))) == kits
        (a,) = s.scalars(select(Activity).where(Activity.kind == "user.deactivated")).all()
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins, a.detail) == (
            admin_id,
            "user",
            jo.id,
            jo.id,
            True,
            "{}",
        )
    assert mails(server) == []


def test_switching_a_user_on_ends_nothing_mails_them_and_is_the_admins_doing_about_them(server):
    # S10.1.7: made active again, their request to be is answered and a user who has joined is
    # told, by name, who did it; nothing ends, so nothing is returned. S10.8: logged as the
    # admin's doing, about the user, theirs and the admins'.
    jo = make_user(server, "jo")
    with server.db.tx(unscoped="test") as s:
        u = s.get(User, jo.id)
        u.active, u.reactivationAskedAt = False, dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    with server.db.tx(unscoped="test") as s:
        by = accounts.by_login(s, "admin")
        assert accounts.set_active(s, server.services, by, s.get(User, jo.id), True) == []
        admin_id = by.id
    with server.db.read(unscoped="test") as s:
        u = s.get(User, jo.id)
        assert (u.active, u.reactivationAskedAt) == (True, None)
        (a,) = s.scalars(select(Activity).where(Activity.kind == "user.reactivated")).all()
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins, a.detail) == (
            admin_id,
            "user",
            jo.id,
            jo.id,
            True,
            "{}",
        )
    (msg,) = mails(server)
    assert (msg["To"], msg["Subject"]) == (
        "jo@home.lan",
        "MoolaKata · Your account is active again",
    )
    assert msg.get_body(("plain",)).get_content() == (
        "Hello Jo,\n\nAda Admin made your account active again. You can sign in as before.\n"
    )


# ---------- a reactivation asked, a rename and an admin's edit, called directly ----------


def _switched_off(server, username: str, joined: bool = True) -> User:
    u = make_user(server, username)
    with server.db.tx(unscoped="test") as s:
        row = s.get(User, u.id)
        row.active = False
        if not joined:
            row.passwordHash = None
    return u


def test_a_reactivation_is_asked_once_a_week_and_is_the_users_own_doing(server, frozen):
    # S10.1.7: a switched-off user with the right password may ask once a week; a request
    # asked a week ago to the second may be asked again. S10.8: logged as the user's own
    # doing, about them, theirs and the admins'.
    jo = _switched_off(server, "jo")
    week = dt.timedelta(days=accounts.REACTIVATION_DAYS)
    entry = (jo.id, "user", jo.id, jo.id, True, "{}")
    for asked_at, entries in (
        (None, [entry]),
        (frozen - week + dt.timedelta(seconds=1), [entry]),
        (frozen - week, [entry, entry]),
    ):
        with server.db.tx(unscoped="test") as s:
            s.get(User, jo.id).reactivationAskedAt = asked_at
        with server.db.tx(unscoped="test") as s:
            assert accounts.ask_reactivation(s, "jo", jo.passwordHash) is True
        with server.db.read(unscoped="test") as s:
            recorded = s.get(User, jo.id).reactivationAskedAt
            rows = s.scalars(select(Activity).where(Activity.kind == "user.reactivation-asked"))
            assert [
                (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins, a.detail)
                for a in rows
            ] == entries, asked_at
        assert recorded == (asked_at if asked_at and asked_at > frozen - week else frozen)


@pytest.mark.parametrize("case", ["unknown", "password changed since", "not joined"])
def test_a_reactivation_asked_without_the_password_found_right_is_refused_and_kept_nowhere(
    server, case
):
    # S10.1.7, S13.7.3: the password must have been found right against the hash held now; a
    # user who hasn't joined has none to find right. Refused (the caller counts it as a failed
    # sign-in), nothing recorded.
    jo = _switched_off(server, "jo", joined=case != "not joined")
    login, checked = {
        "unknown": ("nobody", jo.passwordHash),
        "password changed since": ("jo", passwords.hash_password("an older passphrase")),
        "not joined": ("jo", None),
    }[case]
    with server.db.tx(unscoped="test") as s:
        assert accounts.ask_reactivation(s, login, checked) is False
    with server.db.read(unscoped="test") as s:
        assert s.get(User, jo.id).reactivationAskedAt is None
    assert "user.reactivation-asked" not in kinds(server)


def test_a_rename_to_someone_here_is_refused_with_their_name_unless_birth_years_tell_them_apart(
    server,
):
    # S10.10.3: one person, once: a name already here is refused at the name, saying whose,
    # unless both have birth years and they differ (S10.10.1: the name is the person's).
    from moolakata import people

    eve = make_user(server, "eve", born=1980)
    with server.db.tx(unscoped="test") as s:
        people.make(s, "Zoe Park", "female", birth_year=1990, owner_id=SYSTEM)
        people.make(s, "Max Ray", "male", owner_id=SYSTEM)
    with pytest.raises(Problem) as e, server.db.tx(unscoped="test") as s:
        accounts.rename(s, s.get(User, eve.id), "max ray")
    assert (e.value.status, e.value.code, e.value.detail, e.value.errors) == (
        409,
        "person-exists",
        "Max Ray is already here.",
        [FieldError("displayName", "person-exists", "Max Ray is already here.")],
    )
    with server.db.tx(unscoped="test") as s:
        accounts.rename(s, s.get(User, eve.id), "Zoe Park")
    with server.db.read(unscoped="test") as s:
        assert s.get(User, eve.id).displayName == "Zoe Park"


def test_an_admins_edit_returns_and_logs_the_fields_it_changed_as_the_admins_doing(server):
    # S10.1.3: an admin corrects an invited user's name and address; S10.8: logged as the
    # admin's doing, about the user, theirs and the admins', naming the fields changed, in
    # the order they're checked. Nothing changed, nothing logged.
    eve = _invited(server, "eve")
    with server.db.tx(unscoped="test") as s:
        by = accounts.by_login(s, "admin")
        admin_id = by.id
        fields = accounts.update_user(
            s, server.services, by, s.get(User, eve.id), "Eve Wong", "eve@new.lan"
        )
        assert fields == ["displayName", "email"]
    with server.db.tx(unscoped="test") as s:
        by = accounts.by_login(s, "admin")
        same = accounts.update_user(
            s, server.services, by, s.get(User, eve.id), "Eve Wong", "eve@new.lan"
        )
        assert same == []
    with server.db.read(unscoped="test") as s:
        assert (s.get(User, eve.id).displayName, s.get(User, eve.id).email) == (
            "Eve Wong",
            "eve@new.lan",
        )
        (a,) = s.scalars(select(Activity).where(Activity.kind == "user.updated")).all()
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins, a.detail) == (
            admin_id,
            "user",
            eve.id,
            eve.id,
            True,
            '{"fields": ["displayName", "email"]}',
        )


# ---------- a group made, called directly ----------


def _new_activity(server, before: set[str]) -> list[tuple]:
    """Each activity row written since `before` (the ids then), every field the log reads."""
    with server.db.read(unscoped="test") as s:
        return [
            (a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins, a.detail)
            for a in s.scalars(ordered(select(Activity), "oldest first"))
            if a.id not in before
        ]


def _activity_ids(server) -> set[str]:
    with server.db.read(unscoped="test") as s:
        return set(s.scalars(select(Activity.id)))


def test_a_new_group_takes_its_trimmed_name_its_members_once_and_is_logged_once_as_the_admins(
    server,
):
    # S10.1.8: a group made by an admin; a member named twice is one member. S10.8: one entry,
    # the admin's doing, about the group, for the admins, counting its members; its members
    # aren't logged a second time as a change.
    amy, ben = make_user(server, "amy"), make_user(server, "ben")
    before = _activity_ids(server)
    with server.db.tx(unscoped="test") as s:
        by = accounts.by_login(s, "admin")
        admin_id = by.id
        g = accounts.create_group(
            s, by, "  Family  ", [amy.id, ben.id, amy.id], group_id=ids.new_id("Group")
        )
        group_id = g.id
    with server.db.read(unscoped="test") as s:
        from moolakata.store.entities.users import Group

        assert s.get(Group, group_id).name == "Family"
        assert sorted(accounts.members(s, group_id)) == sorted([amy.id, ben.id])
    assert _new_activity(server, before) == [
        ("group.created", admin_id, "group", group_id, None, True, '{"members": 2}')
    ]


def test_a_group_named_blank_is_refused_at_its_name_and_made_nowhere(server):
    # S10.1.1, R3.11: a blank name is never read as some name; refused at the group's field.
    before = _activity_ids(server)
    with pytest.raises(Problem) as e, server.db.tx(unscoped="test") as s:
        accounts.create_group(
            s, accounts.by_login(s, "admin"), "", [], group_id=ids.new_id("Group")
        )
    assert e.value.errors == [FieldError("name", "name-required", "This field is required.")]
    assert _new_activity(server, before) == []


def test_a_group_name_another_group_holds_in_any_case_is_refused_at_its_name_saying_so(server):
    # S10.1.8: a group's name is its own; one another group holds, whatever its case, is
    # refused at the group's name, saying so (R3.7).
    with server.db.tx(unscoped="test") as s:
        accounts.create_group(
            s, accounts.by_login(s, "admin"), "Family", [], group_id=ids.new_id("Group")
        )
    with pytest.raises(Problem) as e, server.db.tx(unscoped="test") as s:
        accounts.create_group(
            s, accounts.by_login(s, "admin"), "FAMILY", [], group_id=ids.new_id("Group")
        )
    assert (e.value.status, e.value.code, e.value.detail, e.value.errors) == (
        422,
        "name-taken",
        "Already taken: another group has this name.",
        [FieldError("name", "name-taken", "Already taken: another group has this name.")],
    )


def test_a_deleted_groups_name_is_free_for_a_new_group(server):
    # schema.md §4.1: a deleted record is gone from what is checked against; its name clashes
    # with nothing.
    with server.db.tx(unscoped="test") as s:
        by = accounts.by_login(s, "admin")
        accounts.create_group(s, by, "Family", [], group_id=ids.new_id("Group")).mark_deleted(by.id)
    with server.db.tx(unscoped="test") as s:
        g = accounts.create_group(
            s, accounts.by_login(s, "admin"), "family", [], group_id=ids.new_id("Group")
        )
        assert g.name == "family" and not g.deleted


# ---------- a group edited, called directly ----------


@pytest.mark.parametrize(
    ("name", "active", "fields"),
    [
        ("Kin", None, ["name"]),
        (None, False, ["active"]),
        (" Kin ", False, ["name", "active"]),
        (" Family ", True, []),
        (None, None, []),
    ],
)
def test_a_group_edit_logs_the_fields_it_changed_once_as_the_admins_doing(
    server, name, active, fields
):
    # S10.1.8: an admin renames a group or switches it off; a name the same once trimmed, or
    # the flag it has, changes nothing. S10.8: one entry for an edit that changed something,
    # the admin's doing, about the group, for the admins, naming each field it changed; none
    # for an edit that changed nothing.
    with server.db.tx(unscoped="test") as s:
        by = accounts.by_login(s, "admin")
        admin_id = by.id
        group_id = accounts.create_group(s, by, "Family", [], group_id=ids.new_id("Group")).id
    before = _activity_ids(server)
    with server.db.tx(unscoped="test") as s:
        from moolakata.store.entities.users import Group

        g = s.get(Group, group_id)
        accounts.update_group(s, accounts.by_login(s, "admin"), g, name, active, None)
    with server.db.read(unscoped="test") as s:
        g = s.get(Group, group_id)
        assert (g.name, g.active) == (
            "Kin" if "name" in fields else "Family",
            "active" not in fields,
        )
    detail = '{"fields": [' + ", ".join(f'"{f}"' for f in fields) + "]}"
    assert _new_activity(server, before) == (
        [("group.updated", admin_id, "group", group_id, None, True, detail)] if fields else []
    )


# ---------- a group's members set, called directly ----------


def _group(server, name: str, member_ids: list[str]) -> str:
    with server.db.tx(unscoped="test") as s:
        return accounts.create_group(
            s, accounts.by_login(s, "admin"), name, member_ids, group_id=ids.new_id("Group")
        ).id


def _set_members(server, group_id: str, member_ids: list[str]) -> None:
    # As the group save route runs it: through update_group, which records by default.
    from moolakata.store.entities.users import Group

    with server.db.tx(unscoped="test") as s:
        g = s.get(Group, group_id)
        accounts.update_group(s, accounts.by_login(s, "admin"), g, None, None, member_ids)


def _members(server, group_id: str) -> list[str]:
    with server.db.read(unscoped="test") as s:
        return sorted(accounts.members(s, group_id))


@pytest.mark.parametrize(
    ("before", "after", "added", "removed"),
    [
        (["amy"], ["amy", "ben", "cat"], 2, 0),
        (["amy", "ben"], ["amy"], 0, 1),
        (["amy"], ["ben", "cat"], 2, 1),
        (["amy", "ben"], ["ben", "amy"], 0, 0),
    ],
)
def test_a_groups_members_changed_are_logged_once_as_the_admins_doing_counting_each_way(
    server, before, after, added, removed
):
    # S10.1.8: an admin sets a group's members; a member taken out is kept as a deleted
    # membership, the admin's doing (schema.md §4.1). S10.8: one entry for a change, the
    # admin's doing, about the group, for the admins, counting those added and removed; none
    # when the members are the ones it has.
    from moolakata.store.entities.users import UserGroup

    people = {n: make_user(server, n).id for n in ("amy", "ben", "cat")}
    group_id = _group(server, "Family", [people[n] for n in before])
    with server.db.read(unscoped="test") as s:
        admin_id = accounts.by_login(s, "admin").id
    ids_before = _activity_ids(server)
    _set_members(server, group_id, [people[n] for n in after])
    assert _members(server, group_id) == sorted(people[n] for n in after)
    with server.db.read(unscoped="test") as s:
        gone = {
            m.userId: m.deletedById
            for m in s.scalars(select(UserGroup).where(UserGroup.groupId == group_id))
            if m.deleted
        }
    assert gone == {people[n]: admin_id for n in before if n not in after}
    detail = f'{{"added": {added}, "removed": {removed}}}'
    assert _new_activity(server, ids_before) == (
        [("group.members", admin_id, "group", group_id, None, True, detail)]
        if added or removed
        else []
    )


@pytest.mark.parametrize("who", ["removed", "linked", "unknown"])
def test_a_group_member_is_a_live_local_user_or_refused_at_its_field(server, who):
    # S10.1.8: a group holds this server's users; one removed, a linked server's user (S10.3.3,
    # signing in there) or no user at all is refused at the members, saying so (R3.7).
    from moolakata import ids
    from moolakata.store.entities.links import Link

    amy = make_user(server, "amy")
    group_id = _group(server, "Family", [amy.id])
    other = make_user(server, "ben").id
    with server.db.tx(unscoped="test") as s:
        if who == "removed":
            s.get(User, other).mark_deleted(SYSTEM)
        elif who == "linked":
            link = Link(
                createdById=SYSTEM,
                id=ids.new_id("Link"),
                state="active",
                role="joiner",
                peerName="doe-parents",
                householdName="Jeremy & Candace",
                address="https://parents.test",
                peerKey="k" * 43,
            )
            s.add(link)
            s.flush()
            ben = s.get(User, other)
            ben.linkId, ben.remoteId, ben.passwordHash = link.id, "User_x", None
        else:
            other = ids.new_id("User")
    ids_before = _activity_ids(server)
    with pytest.raises(Problem) as e:
        _set_members(server, group_id, [amy.id, other])
    assert (e.value.status, e.value.code, e.value.errors) == (
        422,
        "user-unknown",
        [FieldError("memberIds", "user-unknown", "Must be existing users.")],
    )
    assert _members(server, group_id) == [amy.id]
    assert _new_activity(server, ids_before) == []


@pytest.mark.parametrize("swap", [None, "inactive"])
def test_the_admins_group_keeps_an_active_admin_refused_with_the_words_shown(server, swap):
    # S10.1.8: the last active admin can't be removed from the Admins group, nor swapped for
    # a user who is switched off (S10.1.7); refused at its members, saying so (R3.7).
    with server.db.read(unscoped="test") as s:
        admin_id = accounts.by_login(s, "admin").id
        admins = accounts.admins_group(s).id
    wanted = []
    if swap:
        amy = _switched_off(server, "amy")
        wanted = [amy.id]
    with pytest.raises(Problem) as e:
        _set_members(server, admins, wanted)
    words = "The Admins group must keep at least one active admin."
    assert (e.value.status, e.value.code, e.value.detail, e.value.errors) == (
        409,
        "last-admin",
        words,
        [FieldError("memberIds", "last-admin", words)],
    )
    assert _members(server, admins) == [admin_id]


def test_the_last_admin_may_be_swapped_for_an_active_user_at_once(server):
    # S10.1.8: the Admins group keeps an active admin; one added in the same change counts.
    amy = make_user(server, "amy")
    with server.db.read(unscoped="test") as s:
        admins = accounts.admins_group(s).id
    _set_members(server, admins, [amy.id])
    with server.db.read(unscoped="test") as s:
        assert accounts.admin_ids(s) == [amy.id]


def test_the_only_admin_may_leave_another_group(server):
    # S10.1.8: only the Admins group must keep an admin; the last admin leaving any other
    # group is no loss of an admin.
    amy = make_user(server, "amy")
    with server.db.read(unscoped="test") as s:
        admin_id = accounts.by_login(s, "admin").id
    group_id = _group(server, "Family", [admin_id, amy.id])
    _set_members(server, group_id, [amy.id])
    assert _members(server, group_id) == [amy.id]


def test_a_users_groups_set_from_their_side_keep_each_groups_other_members(server):
    # S10.1.8: a user's groups set from Users changes only that user's place in each group;
    # every other member stays.
    amy, ben = make_user(server, "amy"), make_user(server, "ben")
    family = _group(server, "Family", [amy.id])
    friends = _group(server, "Friends", [amy.id, ben.id])

    def groups_of(ben_groups: list[str]) -> None:
        with server.db.tx(unscoped="test") as s:
            by = accounts.by_login(s, "admin")
            accounts.set_user_groups(s, by, s.get(User, ben.id), ben_groups)

    groups_of([family, friends])
    assert _members(server, family) == sorted([amy.id, ben.id])
    assert _members(server, friends) == sorted([amy.id, ben.id])
    groups_of([])
    assert (_members(server, family), _members(server, friends)) == ([amy.id], [amy.id])
