"""Users, sessions, Profile, tokens and two-step at their rarer edges (S10.1, S10.2, S10.9,
S13.7): each refusal at its field (or status), with its code and words, and the paths few
requests take."""

import datetime as dt
import json
import re

import pytest
from conftest import make_user, new_client, sign_in
from devmode import dev_services, set_public_url
from edits import change, make, remove, saved
from sqlalchemy import select
from told import kinds, mails

from moolakata import clock, ids, settings, timezones
from moolakata import words as table
from moolakata.auth import passwords, sessions, signup
from moolakata.auth import users as accounts
from moolakata.auth.tokens import digest, new_token
from moolakata.errors import Problem
from moolakata.ids import SYSTEM
from moolakata.store.entities.core import Activity
from moolakata.store.entities.education import Person
from moolakata.store.entities.users import SignupRequest, User, UserGroup

PW = "a long user passphrase"
NEW_PW = "another long passphrase"


def refused(r, status: int, field, code: str, message: str) -> None:
    """The answer refuses at `field` (None: the whole request), with that code and words."""
    assert r.status_code == status, r.text
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"], e["message"]) == (field, code, message)


def save_refused(r, status: int, field, code: str, message: str) -> None:
    """A save refused, nothing of it kept: the refusal at `field` of its record."""
    assert r.status_code == status and r.json()["code"] == "save-refused", r.text
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"], e["message"]) == (field, code, message)


def problem(r, status: int, code: str, detail: str) -> None:
    assert r.status_code == status, r.text
    assert (r.json()["code"], r.json()["detail"]) == (code, detail)


def _token(server, user_id: str, purpose: str, data: str | None = None, hours: float = 1):
    with server.db.tx(unscoped="test") as s:
        return accounts._issue(
            s, s.get(User, user_id), purpose, dt.timedelta(hours=hours), data=data
        )


def _set(server, user_id: str, **fields) -> None:
    with server.db.tx(unscoped="test") as s:
        u = s.get(User, user_id)
        for k, v in fields.items():
            setattr(u, k, v)


def _row(admin_client, user_id: str) -> dict:
    return next(u for u in admin_client.get("/ui/api/users").json()["items"] if u["id"] == user_id)


def _group_row(admin_client, group_id: str) -> dict:
    return next(
        g for g in admin_client.get("/ui/api/groups").json()["items"] if g["id"] == group_id
    )


LINK_GONE = "This link has expired or was already used."


# ---------- one-time links (S10.1.3, S10.1.5) ----------


def test_a_link_for_someone_made_inactive_meanwhile_is_gone(client, server):
    """An invitation, a reset or an email change for a user switched off since it was sent
    works no more, and is answered as a used link is, whatever it carries."""
    u = make_user(server, "ina")
    invited = _token(server, u.id, "invitation")
    reset = _token(server, u.id, "reset")
    moved = _token(server, u.id, "email-change", data="ina@new.lan")
    _set(server, u.id, active=False)
    r = client.post("/ui/api/invitations/accept", json={"token": invited, "password": NEW_PW})
    problem(r, 404, "link-not-valid", LINK_GONE)
    r = client.post("/ui/api/password-reset/confirm", json={"token": reset, "password": NEW_PW})
    problem(r, 404, "link-not-valid", LINK_GONE)
    r = client.post("/ui/api/email-change/confirm", json={"token": moved})
    problem(r, 404, "link-not-valid", LINK_GONE)


def test_an_expired_link_is_refused(client, server):
    """Answered as a used link is; the hourly prune removes it (S13.7.1)."""
    u = make_user(server, "exa")
    token = _token(server, u.id, "reset", hours=-1)
    r = client.post("/ui/api/password-reset/confirm", json={"token": token, "password": NEW_PW})
    problem(r, 404, "link-not-valid", LINK_GONE)
    assert sign_in(server, "exa")  # the password stands


def test_a_reset_checks_the_new_password_and_mails_only_an_address(client, server):
    u = make_user(server, "rae")
    token = _token(server, u.id, "reset")
    r = client.post("/ui/api/password-reset/confirm", json={"token": token, "password": "short"})
    refused(r, 422, "password", "password-too-short", "Must be at least 12 characters.")
    _set(server, u.id, email=None)
    sent = len(mails(server))
    r = client.post("/ui/api/password-reset/confirm", json={"token": token, "password": NEW_PW})
    assert r.status_code == 204, "the link is still good after a refusal"
    assert len(mails(server)) == sent, "no address, no mail"
    assert kinds(server)[-1] == "user.password-reset"


def test_a_change_of_password_refuses_a_poor_new_one_at_its_field(server):
    make_user(server, "pat")
    c = sign_in(server, "pat")
    body = {"currentPassword": PW, "newPassword": "password1234"}
    refused(
        c.post("/ui/api/profile/password", json=body),
        422,
        "newPassword",
        "password-too-common",
        "Too common: this password is on the list of the most common ones. Choose another.",
    )
    assert sign_in(server, "pat")  # the password stands


def test_a_new_password_past_1024_characters_is_refused(server):
    """S13.7.3: at most 1,024 characters, at the field that took it."""
    make_user(server, "lon")
    c = sign_in(server, "lon")
    body = {"currentPassword": PW, "newPassword": "x" * 1025}
    refused(
        c.post("/ui/api/profile/password", json=body),
        422,
        "newPassword",
        "password-too-long",
        "Must be at most 1,024 characters.",
    )
    body["newPassword"] = "x" * 1024
    assert c.post("/ui/api/profile/password", json=body).status_code == 204


# ---------- the first admin (S10.1.2) ----------


def test_the_first_admins_name_is_one_line(store, keyed_config):
    from moolakata.app import Server

    srv = Server(config=keyed_config, store=store, ready=True)
    first = {"sex": "female", "email": "pat@home.lan", "password": NEW_PW}
    with new_client(srv) as c:
        r = c.post("/ui/api/welcome/admin", json={**first, "displayName": "Pat\nTester"})
    refused(r, 422, "displayName", "name-not-one-line", table.text("name-not-one-line"))


# ---------- signing in (S10.1, S13.7.5) ----------


def test_a_blank_login_matches_nobody(client, server):
    """A password reset asked for by a blank finds nobody; a sign-in refuses it (R3.11)."""
    with server.db.read(unscoped="test") as s:
        assert accounts.by_login(s, "   ") is None
    r = client.post("/ui/api/session", json={"login": "  ", "password": PW})
    refused(r, 422, "login", "login-missing", "This field is required.")


def test_too_many_password_asks_from_an_address_are_slowed_to_a_stop(client, server):
    """The throttle in front of the password-asking forms (S13.7.5)."""
    server.password_asks.hit = lambda key: 7.0
    r = client.post("/ui/api/password-reset/confirm", json={"token": "x", "password": NEW_PW})
    assert r.status_code == 429 and r.headers["retry-after"] == "7"


def test_password_asks_count_against_the_address_they_come_from_with_the_words_shown(
    client, server
):
    """S13.7.5: the asks are counted by the client's address (the test client calls from
    127.0.0.1); once its window is full, the next ask is refused with the words the person sees
    and when to try again."""
    asks = server.password_asks
    for _ in range(asks.limit):
        asks.hit("127.0.0.1")
    r = client.post("/ui/api/password-reset/confirm", json={"token": "x", "password": NEW_PW})
    problem(r, 429, "rate-limited", "Too many attempts. Try again in a moment.")
    assert asks.seconds - 10 < int(r.headers["retry-after"]) <= asks.seconds
    assert asks.count("127.0.0.1") == asks.limit, "a refused ask is not counted"


def test_an_address_that_isnt_one_is_not_remembered(server):
    """S10.1.9: a sign-in through a test client or a socket has no address to keep."""
    from moolakata.ui import session

    u = make_user(server, "nia")
    import json

    with server.db.tx(unscoped="test") as s:
        row = s.get(User, u.id)
        had = row.recentAddresses
        session._note_address(s, row, "testclient", None, before=True)
        assert row.recentAddresses == had
        row.recentAddresses = "not json"  # kept by an older release, or damaged
        session._note_address(s, row, "10.0.0.9", None, before=False)
        assert list(json.loads(row.recentAddresses)) == ["10.0.0.9"]


def test_an_address_is_forgotten_from_the_instant_30_days_after_it_was_last_seen(server):
    """S10.1.9: the addresses are kept 30 days; one last seen 30 days ago to the instant is
    forgotten then, so a sign-in from it is from a new address, while one seen a moment later
    is still kept."""
    from moolakata.ui import session

    u = make_user(server, "ola")
    clock.fix(T0)
    try:
        days = dt.timedelta(days=30)
        old, kept = "198.51.100.7", "203.0.113.9"
        seen = {
            old: (T0 - days).isoformat(),
            kept: (T0 - days + dt.timedelta(microseconds=1)).isoformat(),
        }
        with server.db.tx(unscoped="test") as s:
            row = s.get(User, u.id)
            row.recentAddresses = json.dumps(seen)
            session._note_address(s, row, old, None, before=True)
            assert json.loads(row.recentAddresses) == {old: T0.isoformat(), kept: seen[kept]}
    finally:
        clock.fix(None)
    assert _entries(server, "signin.new-address") == [
        ("signin.new-address", u.id, "user", u.id, u.id, False)
    ]


def _from(client, address: str):
    """A client calling from `address`, on the app `client` started."""
    from conftest import ORIGIN
    from fastapi.testclient import TestClient

    return TestClient(
        client.app, base_url=ORIGIN, headers={"Origin": ORIGIN}, client=(address, 50000)
    )


def _entries(server, *kinds_: str) -> list[tuple]:
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(Activity).where(Activity.kind.in_(kinds_)).order_by(Activity.at))
        return [
            (a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins) for a in rows
        ]


def test_a_sign_in_from_a_new_address_is_the_users_own_doing_recorded_and_emailed(client, server):
    """S10.1.9: each session records the address it signed in from; a sign-in from one not
    seen in 30 days, once the user has signed in before, is logged about the user as their own
    doing, for them rather than the admins, and emailed to them in these words."""
    from moolakata.store.entities.users import Session

    gil = make_user(server, "gil")
    for address in ("198.51.100.7", "203.0.113.9"):
        r = _from(client, address).post("/ui/api/session", json={"login": "gil", "password": PW})
        assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        made = s.scalars(
            select(Session).where(Session.userId == gil.id).order_by(Session.createdAt)
        )
        assert [x.address for x in made] == ["198.51.100.7", "203.0.113.9"]
    own = (gil.id, "user", gil.id, gil.id, False)
    assert _entries(server, "signin", "signin.new-address") == [
        ("signin", *own),
        ("signin", *own),
        ("signin.new-address", *own),
    ]
    [m] = mails(server)
    assert (m["To"], m["Subject"]) == ("gil@home.lan", "MoolaKata · A sign-in from a new address")
    assert m.get_body(("plain",)).get_content() == (
        "Hello Gil,\n\nSomeone signed in as gil from 203.0.113.9, an address not used in the last "
        "30 days. If it was you, there is nothing to do. If it was not, change your password now "
        "and tell an admin.\n"
    )


def test_a_sign_in_from_a_new_address_by_a_user_without_an_email_sends_nothing(client, server):
    """S10.1.9: the notice goes to the user's own address; with none, the sign-in is logged
    and nothing is sent."""
    nell = make_user(server, "nell")
    with server.db.tx(unscoped="test") as s:
        s.get(User, nell.id).email = None
    for address in ("198.51.100.7", "203.0.113.9"):
        r = _from(client, address).post("/ui/api/session", json={"login": "nell", "password": PW})
        assert r.status_code == 200, r.text
    assert "signin.new-address" in kinds(server)
    assert mails(server) == []


def test_a_request_with_no_client_address_counts_as_a_dash():
    """An ASGI server need not give a request's client address: one without is counted and
    logged as "-", never refused."""
    from starlette.requests import Request

    from moolakata.ui import session

    assert session._address(Request({"type": "http", "headers": []})) == "-"
    assert (
        session._address(Request({"type": "http", "headers": [], "client": ("10.0.0.9", 1)}))
        == "10.0.0.9"
    )


# ---------- the second step (S10.1.6) ----------


def _two_step_pending(server, username: str):
    """A user with two-step on, a client and its sign-in waiting for the code."""
    from test_twostep import turn_on

    make_user(server, username)
    seed, codes = turn_on(sign_in(server, username))
    b = new_client(server)
    b.__enter__()
    r = b.post("/ui/api/session", json={"login": username, "password": PW})
    assert r.status_code == 202
    return b, r.json()["twoStepToken"], seed, codes


def test_a_code_for_someone_made_inactive_meanwhile_is_refused(server):
    from test_twostep import code

    b, token, seed, _ = _two_step_pending(server, "oda")
    with server.db.tx(unscoped="test") as s:
        s.scalars(select(User).where(User.username == "oda")).one().active = False
    r = b.post("/ui/api/session/two-step", json={"token": token, "code": code(seed)})
    problem(r, 403, "account-disabled", "This account is disabled: ask an admin to enable it.")
    b.__exit__(None, None, None)


def test_a_code_from_a_locked_address_or_one_already_being_checked_waits(server):
    from moolakata.auth.tokens import digest

    b, token, _, _ = _two_step_pending(server, "pia")
    assert server.sign_in.checking(digest(token))  # another request has it in hand
    r = b.post("/ui/api/session/two-step", json={"token": token, "code": "123456"})
    assert r.status_code == 429 and r.headers["retry-after"] == "1"
    server.sign_in.checked(digest(token))
    for _ in range(10):
        server.sign_in.failed("someone", "127.0.0.1", threshold=10, lock_minutes=15)
    r = b.post("/ui/api/session/two-step", json={"token": token, "code": "123456"})
    assert r.status_code == 429 and 14 * 60 < int(r.headers["retry-after"]) <= 15 * 60 + 1
    b.__exit__(None, None, None)


def test_a_code_after_an_admins_reset_is_only_a_recovery_code(server, admin_client):
    """Two-step reset by an admin while a sign-in waited for its code: no seed is left, and
    no recovery code either, so the code is wrong."""

    b, token, _, codes = _two_step_pending(server, "quin")
    with server.db.read(unscoped="test") as s:
        uid = s.scalars(select(User.id).where(User.username == "quin")).one()
    assert admin_client.post(f"/ui/api/users/{uid}/two-step/reset").status_code == 200
    r = b.post("/ui/api/session/two-step", json={"token": token, "code": codes[0]})
    assert r.status_code == 401 and r.json()["errors"][0]["field"] == "code"
    b.__exit__(None, None, None)


def test_two_step_refuses_steps_out_of_order(server):
    from test_twostep import turn_on

    u = make_user(server, "ray")
    c = sign_in(server, "ray")
    refused(
        c.post("/ui/api/profile/two-step/recovery-codes"),
        409,
        None,
        "two-step-off",
        "Cannot make new codes: two-step sign-in is off.",
    )
    refused(
        c.post("/ui/api/profile/two-step/confirm", json={"code": "123456"}),
        409,
        None,
        "two-step-not-started",
        "Cannot confirm yet: start setting up two-step sign-in first.",
    )
    _set(server, u.id, email=None)
    sent = len(mails(server))
    turn_on(c)
    assert len(mails(server)) == sent, "no address, no mail"
    refused(
        c.post("/ui/api/profile/two-step"),
        409,
        None,
        "two-step-on",
        "Two-step sign-in is already on.",
    )


def test_an_admin_resets_their_own_two_step_and_stays_signed_in(server, admin_client):
    from test_twostep import turn_on

    turn_on(admin_client)
    me = admin_client.get("/ui/api/session").json()["user"]["id"]
    r = admin_client.post(f"/ui/api/users/{me}/two-step/reset")
    assert r.status_code == 200 and r.json()["twoStep"] is False
    assert admin_client.get("/ui/api/session").status_code == 200


# ---------- the live stream's end (S12.6) ----------


@pytest.mark.parametrize("how", ["signed-out", "expired", "disabled"])
def test_the_stream_ends_saying_why_the_session_did(server, monkeypatch, how):
    from moolakata.store.entities.users import Session

    u = make_user(server, "sam")
    c = sign_in(server, "sam")
    server.stream_seconds = 0.2
    real = server.events.subscribe

    def subscribe(user_id, token_hash, token=None):
        sub = real(user_id, token_hash, token)
        with server.db.tx(unscoped="test") as s:
            row = s.scalars(select(Session).where(Session.tokenHash == token_hash)).one()
            if how == "signed-out":
                s.delete(row)
            elif how == "expired":
                row.expiresAt = row.expiresAt - dt.timedelta(days=365)
            else:
                s.get(User, u.id).active = False
        return sub

    monkeypatch.setattr(server.events, "subscribe", subscribe)
    with c.stream("GET", "/ui/api/events") as r:
        body = "".join(r.iter_text())
    assert "event: session" in body and f'"state": "{how}"' in body.replace('":"', '": "')


# ---------- users and groups, an admin's (S10.1, S10.2) ----------


def test_a_username_is_its_shape_and_stays(admin_client, server):
    set_public_url(server)
    r = make(admin_client, "User", displayName="Uma", username="-uma", email="u@home.lan",
             sex="female")  # fmt: skip
    refused(
        r,
        422,
        "username",
        "username-invalid",
        "Must be 2 to 32 lowercase letters, digits, dots, dashes or underscores, starting with "
        "a letter or digit.",
    )
    u = make_user(server, "uma")
    refused(
        change(admin_client, "User", _row(admin_client, u.id), username="uma2"),
        422,
        "username",
        "username-fixed",
        "Cannot change a user's username.",
    )


def test_a_joined_users_email_is_theirs_to_change(admin_client, server):
    u = make_user(server, "val")
    save_refused(
        change(admin_client, "User", _row(admin_client, u.id), email="val@else.lan"),
        409,
        "email",
        "email-change-by-user",
        "Cannot change this user's email address here: once a user has joined, only they "
        "change it.",
    )


def test_a_user_and_a_group_stay_made_inactive_not_deleted(admin_client, server):
    u = make_user(server, "wes")
    r = remove(admin_client, "User", _row(admin_client, u.id))
    refused(r, 422, None, "user-delete", "Cannot delete a user: make them inactive.")
    g = make(admin_client, "Group", name="Lodgers", memberIds=[], active=False).json()
    assert g["active"] is False, "made inactive at once"
    r = remove(admin_client, "Group", g)
    refused(r, 422, None, "group-delete", "Cannot delete a group: make it inactive.")


def test_an_admin_sets_a_users_groups_from_their_row(admin_client, server):
    set_public_url(server)
    u = make_user(server, "xia")
    family = make(admin_client, "Group", name="Family", memberIds=[]).json()
    lodgers = make(admin_client, "Group", name="Lodgers", memberIds=[u.id]).json()
    row = saved(change(admin_client, "User", _row(admin_client, u.id),
                       groupIds={"add": [family["id"]], "remove": [lodgers["id"]]}))  # fmt: skip
    assert row["groupIds"] == [family["id"]]
    assert _group_row(admin_client, lodgers["id"])["memberIds"] == []
    # Back in the group they left: their membership taken up again.
    row = saved(change(admin_client, "User", row, groupIds={"add": [lodgers["id"]], "remove": []}))
    assert sorted(row["groupIds"]) == sorted([family["id"], lodgers["id"]])
    with server.db.read(unscoped="test") as s:
        kept = s.scalars(
            select(UserGroup).where(UserGroup.userId == u.id, UserGroup.groupId == lodgers["id"])
        ).all()
    assert len(kept) == 1 and not kept[0].deleted


def test_an_invited_admin_gets_each_alert_by_email(admin_client, server):
    """S12.11.5: an admin starts on an email for each alert."""
    set_public_url(server)
    with server.db.read(unscoped="test") as s:
        admins = accounts.admins_group(s).id
    r = make(admin_client, "User", displayName="Yan", username="yan", email="yan@home.lan",
             sex="male", groupIds=[admins, admins])  # fmt: skip
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        u = s.scalars(select(User).where(User.username == "yan")).one()
        assert u.alertEmails == "each" and accounts.group_ids(s, u.id) == [admins]


def test_an_admin_leaves_the_admins_while_another_stays(admin_client, server):
    with server.db.read(unscoped="test") as s:
        admins = accounts.admins_group(s).id
        me = s.scalars(select(User.id).where(User.username == "admin")).one()
    other = make_user(server, "abe", admin=True)
    g = _group_row(admin_client, admins)
    out = saved(change(admin_client, "Group", g, memberIds={"add": [], "remove": [other.id]}))
    assert out["memberIds"] == [me]


def test_a_users_groups_are_groups_here(admin_client, server):
    u = make_user(server, "cal")
    r = change(admin_client, "User", _row(admin_client, u.id),
               groupIds={"add": ["Group_00000000000000000000000001"], "remove": []})  # fmt: skip
    save_refused(r, 422, "groupIds", "group-unknown", "Must be existing groups.")


def test_a_group_of_someone_unknown_is_refused(admin_client):
    r = make(admin_client, "Group", name="Ghosts", memberIds=["User_00000000000000000000000000"])
    refused(r, 422, "memberIds", "user-unknown", "Must be existing users.")


def test_reactivation_tells_the_user_by_email(admin_client, server):
    """S10.1.7: made active again, a user who has joined is told."""
    u = make_user(server, "zed")
    row = saved(change(admin_client, "User", _row(admin_client, u.id), active=False))
    _set(server, u.id, reactivationAskedAt=dt.datetime(2026, 1, 1, tzinfo=dt.UTC))
    row = saved(change(admin_client, "User", _row(admin_client, u.id), active=True))
    assert row["active"] is True and row["reactivationAskedAt"] is None
    msg = mails(server)[-1]
    assert (msg["To"], msg["Subject"]) == (
        "zed@home.lan",
        "MoolaKata · Your account is active again",
    )
    assert "Ada Admin made your account active again" in msg.get_body(("plain",)).get_content()
    assert kinds(server)[-1] == "user.reactivated"
    # One invited who never joined has nothing to sign in with: no mail.
    ivy = make_user(server, "ivy")
    _set(server, ivy.id, passwordHash=None)
    saved(change(admin_client, "User", _row(admin_client, ivy.id), active=False))
    sent = len(mails(server))
    saved(change(admin_client, "User", _row(admin_client, ivy.id), active=True))
    assert len(mails(server)) == sent and kinds(server)[-1] == "user.reactivated"


def test_a_user_or_group_that_isnt_here_is_not_found(admin_client):
    nobody = "User_00000000000000000000000000"
    problem(admin_client.post(f"/ui/api/users/{nobody}/invitation"), 404, "not-found", "Not found")
    r = change(admin_client, "Group", {"id": "Group_00000000000000000000000001", "version": 1},
               name="Gone")  # fmt: skip
    assert r.status_code == 404 and r.json()["errors"][0]["code"] == "not-found"


# ---------- sign-up's approval (S10.1.4) ----------


def _waiting(server, username: str, email: str) -> str:
    """A sign-up request confirmed and waiting for the admins (S10.1.4.1)."""
    from moolakata import ids
    from moolakata.store.entities.users import SignupRequest

    with server.db.tx(unscoped="test") as s:
        req = SignupRequest(
            id=ids.new_id("Sgnup"),
            displayName=username.title(),
            username=username,
            email=email,
            passwordHash=passwords.hash_password(PW),
            sex="female",
            status="waiting",
            confirmedAt=dt.datetime.now(dt.UTC),
            confirmTokenHash=f"x-{username}",
            confirmBy=dt.datetime.now(dt.UTC) + dt.timedelta(hours=1),
        )
        s.add(req)
        return req.id


def test_an_approval_after_the_address_joined_otherwise_is_refused(admin_client, server):
    rid = _waiting(server, "erin", "erin@shaw.family")
    r = admin_client.post(f"/ui/api/signup-requests/{rid}/approve", json={"groupIds": ["Group_0"]})
    refused(r, 422, "groupIds", "group-unknown", "Must be existing groups.")
    make_user(server, "erin2", email="erin@shaw.family")
    r = admin_client.post(f"/ui/api/signup-requests/{rid}/approve", json={"groupIds": []})
    refused(r, 409, None, "email-taken", "erin@shaw.family already has an account.")


def test_a_request_approved_into_the_admins_gets_each_alert_by_email(admin_client, server):
    """S12.11.5, as for an admin invited."""
    set_public_url(server)
    with server.db.read(unscoped="test") as s:
        admins = accounts.admins_group(s).id
    rid = _waiting(server, "fay", "fay@shaw.family")
    r = admin_client.post(f"/ui/api/signup-requests/{rid}/approve", json={"groupIds": [admins]})
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        u = s.scalars(select(User).where(User.username == "fay")).one()
        assert u.alertEmails == "each" and accounts.group_ids(s, u.id) == [admins]


def _request_hash(server, rid: str):
    from moolakata.store.entities.users import SignupRequest

    with server.db.read(unscoped="test") as s:
        return s.get(SignupRequest, rid).passwordHash


def test_an_approved_request_hands_its_password_hash_to_the_user_and_keeps_none(
    admin_client, server
):
    """The request stays as the record of it, without the password (S10.1.4.2, schema.md
    §4.4.1)."""
    set_public_url(server)
    rid = _waiting(server, "gail", "gail@shaw.family")
    assert _request_hash(server, rid) is not None
    r = admin_client.post(f"/ui/api/signup-requests/{rid}/approve", json={"groupIds": []})
    assert r.status_code == 200, r.text
    assert _request_hash(server, rid) is None
    with server.db.read(unscoped="test") as s:
        u = s.scalars(select(User).where(User.username == "gail")).one()
        assert passwords.verify(u.passwordHash, PW)


def test_a_rejected_request_keeps_no_password_hash(admin_client, server):
    set_public_url(server)
    rid = _waiting(server, "hal", "hal@shaw.family")
    assert admin_client.post(f"/ui/api/signup-requests/{rid}/reject").status_code == 204
    assert _request_hash(server, rid) is None


# ---------- tokens (S10.9) ----------


def test_a_tokens_scope_is_one_of_two_and_a_token_is_never_changed(server):
    make_user(server, "tia")
    c = sign_in(server, "tia")
    r = make(c, "Token", name="Claude", scope="some", days=30)
    save_refused(
        r, 422, "scope", "scope-invalid", "Must be everything you can see, or chosen items."
    )
    t = make(c, "Token", name="Claude", scope="all", days=30).json()
    save_refused(
        change(c, "Token", t, name="Other"),
        422,
        None,
        "token-fixed",
        "A token is not changed: revoke it and make another.",
    )


# ---------- Profile's refusals (S12.2.16) ----------


@pytest.mark.parametrize(
    ("fields", "field", "code", "message"),
    [
        ({"displayName": "x" * 81}, "displayName", "name-too-long",
         "At most 80 characters."),
        ({"sex": "other"}, "sex", "sex-invalid", "Must be female or male."),
        ({"birthMonth": 4, "birthDay": None}, "birthDay", "birthday-no-day",
         "Must have a day."),
        ({"birthMonth": None, "birthDay": 4}, "birthMonth", "birthday-no-month",
         "Must have a month."),
        ({"birthMonth": 13, "birthDay": 1}, "birthMonth", "birthday-month-invalid",
         "Must be a month, 1 to 12."),
        ({"birthMonth": 2, "birthDay": 0}, "birthDay", "birthday-not-in-month",
         "Must be a day that month has."),
        ({"birthMonth": 2, "birthDay": 30}, "birthDay", "birthday-not-in-month",
         "Must be a day that month has."),
        ({"alertEmails": "hourly"}, "alertEmails", "choice-invalid",
         "Must be each alert, a daily summary or none."),
        ({"bitcoinUnit": "mbtc"}, "bitcoinUnit", "sats-choice-invalid", "Must be BTC or sats."),
        ({"avatar": "data:image/png;base64," + "A" * 300_000}, "avatar", "avatar-invalid",
         "Must be a PNG, JPEG or WebP image of up to 192 KB."),
    ],
)  # fmt: skip
def test_profile_refuses_each_field_at_its_own(server, fields, field, code, message):
    make_user(server, "una")
    c = sign_in(server, "una")
    refused(change(c, "User", c.get("/ui/api/profile").json(), **fields), 422, field, code, message)


def test_profile_keeps_what_it_takes(server):
    make_user(server, "vic", sex="female")
    c = sign_in(server, "vic")
    avatar = "data:image/png;base64,iVBORw0KGgo="
    fields = {"sex": "male", "birthMonth": 4, "birthDay": 12, "alertEmails": "none",
              "bitcoinUnit": "sats", "avatar": avatar}  # fmt: skip
    out = saved(change(c, "User", c.get("/ui/api/profile").json(), **fields))
    assert {k: out[k] for k in fields} == fields
    out = saved(change(c, "User", out, avatar=None))
    assert out["avatar"] is None


def test_a_session_that_outlives_its_users_access_is_refused_and_ended(server):
    """Making a user inactive ends their sessions in the same change; should one outlive it
    all the same, its next request is refused (401, account-disabled) and every session of
    theirs ended, so the one after is not signed in."""
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    other = sign_in(server, "jane")
    with server.db.tx(unscoped="test") as s:
        s.get(User, jane.id).active = False
    problem(
        c.get("/ui/api/profile"),
        401,
        "account-disabled",
        "This account is disabled: ask an admin to enable it.",
    )
    for x in (c, other):
        problem(
            x.get("/ui/api/profile"),
            401,
            "not-signed-in",
            "You are not signed in: sign in to continue.",
        )


# ---------- passwords, sessions and sign-up's own rules, called directly ----------

T0 = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


@pytest.mark.parametrize("password", ["sunflower", "SunfloweR"])
def test_a_common_password_is_refused_in_any_case(password):
    """S13.7.3: the list's passwords are refused; it holds "sunflower" but neither
    "SunfloweR" nor "SUNFLOWER"."""
    assert passwords.problem(password, 1) == (
        "password-too-common",
        {},
    )


def test_a_new_token_for_a_change_of_privilege_keeps_when_the_password_was_given(server):
    """S13.7.1, S13.7.2: the new token is not a new giving of the password, so the next
    re-authentication still counts from the old one's."""
    dan = make_user(server, "dan")
    given = clock.now() - dt.timedelta(minutes=30)
    with server.db.tx(unscoped="test") as s:
        old_token = sessions.create(s, dan.id, False, auth_at=given)
        token = sessions.rotate(s, sessions.by_hash(s, digest(old_token)), True)
        row = sessions.by_hash(s, digest(token))
        assert (row.userId, row.admin, row.authAt) == (dan.id, True, given)
        assert sessions.by_hash(s, digest(old_token)) is None


def test_ending_a_users_sessions_ends_theirs_alone_and_names_each(server):
    """S13.7.1: signing out ends every session of that user, and no one else's."""
    dan, eve = make_user(server, "dan"), make_user(server, "eve")
    with server.db.tx(unscoped="test") as s:
        dans = sorted(digest(sessions.create(s, dan.id, False)) for _ in range(2))
        eves = digest(sessions.create(s, eve.id, False))
        assert sorted(sessions.end_all(s, dan.id)) == dans
        assert [sessions.by_hash(s, h) for h in dans] == [None, None]
        assert sessions.by_hash(s, eves) is not None


def test_the_prune_removes_the_sessions_sign_in_calls_expired_and_counts_them(server, frozen):
    """A session is expired from the very end of either lifetime (S13.7.1, `sessions.find`),
    and the prune removes it from then (schema.md §4.4.1)."""
    dan = make_user(server, "dan")
    with server.db.tx(unscoped="test") as s:
        idle = settings.span(s, "sessionIdleMinutes")
        tokens = [sessions.create(s, dan.id, False) for _ in range(3)]
        rows = [sessions.by_hash(s, digest(t)) for t in tokens]
        rows[0].expiresAt = T0
        rows[1].lastSeenAt = T0 - idle
        assert [sessions.find(s, t).ended for t in tokens] == ["expired", "expired", None]
        assert sessions.prune(s) == 2
        assert sessions.by_hash(s, digest(tokens[2])) is rows[2]
        assert sessions.prune(s) == 0


def test_a_session_token_of_up_to_100_characters_is_looked_up_and_a_longer_one_never(server):
    """A cookie's token is read only up to 100 characters: a longer one names no session, even
    one whose hash it would match."""
    dan = make_user(server, "dan")
    with server.db.tx(unscoped="test") as s:
        for size in (100, 101):
            sessions.by_hash(s, digest(sessions.create(s, dan.id, False))).tokenHash = digest(
                "a" * size
            )
        s.flush()
        assert sessions.find(s, "a" * 100).session.userId == dan.id
        assert sessions.find(s, "a" * 101) is None


def test_a_token_is_256_random_bits_in_43_url_safe_characters_kept_as_its_sha_256():
    """S13.7.1, S14.4: 256 random bits, as URL-safe base64 without padding, and the hash to
    store is the token's SHA-256 in hex."""
    import base64
    import hashlib

    token, token_hash = new_token()
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
    assert len(base64.urlsafe_b64decode(token + "=")) == 32
    assert token_hash == hashlib.sha256(token.encode()).hexdigest()


def test_sign_up_is_open_only_on_and_ready_and_names_its_domains_only_then(server):
    """S10.1.4: on, with SMTP and the public URL its links are built from, or in dev mode,
    which writes its emails to the folder; its domains only while it is open."""
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "signupDomains", ["shaw.family"], SYSTEM)
        assert signup.open_to(s, dev=True) == (False, []), "off"
        settings.put(s, "signupEnabled", True, SYSTEM)
        assert signup.open_to(s, dev=True) == (True, ["shaw.family"])
        settings.put(s, "smtpHost", "mail.home.lan", SYSTEM)
        assert signup.open_to(s, dev=False) == (False, []), "no public URL"
        settings.put(s, "publicUrl", "https://mk.home.lan", SYSTEM)
        assert signup.open_to(s, dev=False) == (True, ["shaw.family"])


def test_a_sign_up_while_it_is_closed_is_refused_and_dev_mode_needs_no_mail(server):
    """S10.1.4: a request while sign-up is closed is refused with the words the person sees;
    in dev mode it is open without SMTP, so the request gets its domains."""
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "signupDomains", ["shaw.family"], SYSTEM)
        with pytest.raises(Problem) as closed:
            signup.must_be_open(s, dev=True)
        assert (closed.value.status, closed.value.code, closed.value.detail) == (
            403,
            "signup-off",
            "Sign-up is not open on this server.",
        )
        settings.put(s, "signupEnabled", True, SYSTEM)
        assert signup.must_be_open(s, dev=True) == ["shaw.family"]


def _request(s, email: str, status: str, confirm_by: dt.datetime, deleted=False):
    req = SignupRequest(
        id=ids.new_id("Sgnup"),
        displayName="Erin Shaw",
        username="erin",
        email=email,
        passwordHash="a hash",
        sex="female",
        status=status,
        confirmBy=confirm_by,
        deletedAt=T0 if deleted else None,
        deletedById=SYSTEM if deleted else None,
    )
    s.add(req)
    s.flush()
    return req


@pytest.mark.parametrize(
    ("email", "status", "confirm_by", "deleted", "waits"),
    [
        ("erin@shaw.family", "waiting", T0 - dt.timedelta(hours=1), False, True),
        ("erin@shaw.family", "confirming", T0 + dt.timedelta(seconds=1), False, True),
        ("erin@shaw.family", "confirming", T0, False, False),
        ("erin@shaw.family", "rejected", T0 + dt.timedelta(hours=1), False, False),
        ("erin@shaw.family", "waiting", T0 - dt.timedelta(hours=1), True, False),
        ("fay@shaw.family", "waiting", T0 - dt.timedelta(hours=1), False, False),
    ],
)
def test_an_address_has_a_sign_up_waiting_while_admins_or_its_live_link_wait(
    server, frozen, email, status, confirm_by, deleted, waits
):
    """S10.1.4.1: a second sign-up for an address is answered the same and sent nothing while
    its request waits for the admins or its link still works (to its very end, as
    `signup.confirm` reads it); a request decided, lapsed, deleted or another address's
    doesn't hold it."""
    with server.db.tx(unscoped="test") as s:
        _request(s, email, status, confirm_by, deleted)
        assert signup._waiting_for(s, SignupRequest.email, "erin@shaw.family") is waits


def test_a_lapsed_sign_up_link_keeps_no_password_hash_from_its_very_end(server, frozen):
    """The hourly prune (schema.md §4.4.1) counts a request once, when it drops its hash."""
    with server.db.tx(unscoped="test") as s:
        ended = _request(s, "erin@shaw.family", "confirming", T0)
        live = _request(s, "fay@shaw.family", "confirming", T0 + dt.timedelta(seconds=1))
        assert signup.prune(s) == 1
        assert (ended.passwordHash, live.passwordHash) == (None, "a hash")
        assert signup.prune(s) == 0


def _sign_up(s, svc, **fields) -> None:
    form = {
        "display_name": "Erin Shaw",
        "username": "erin",
        "email": "erin@shaw.family",
        "password": passwords.Chosen(None, "a hash"),
        "sex": "female",
    } | fields
    signup.request(s, svc, **form)


USERNAME_SHAPE = (
    "Must be 2 to 32 lowercase letters, digits, dots, dashes or underscores, starting with a "
    "letter or digit."
)


@pytest.mark.parametrize(
    ("fields", "errors"),
    [
        (
            {"email": "erin.shaw.family"},
            [("email", "email-invalid", "Must be an email address.")],
        ),
        (
            {"username": "", "email": "erin@elsewhere.lan", "sex": "other"},
            [
                ("username", "username-invalid", USERNAME_SHAPE),
                (
                    "email",
                    "email-domain",
                    "Must be an address at shaw.family, home.lan: sign-up is open to those only.",
                ),
                ("sex", "sex-invalid", "Must be female or male."),
            ],
        ),
    ],
)
def test_a_sign_up_refuses_each_field_at_its_own_with_the_words_shown(server, fields, errors):
    """S10.1.4, R3.7: every refusal at once, each at its field; a blank username is refused,
    never read as another, and the domains are named as Settings has them."""
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "signupEnabled", True, SYSTEM)
        settings.put(s, "signupDomains", ["shaw.family", "home.lan"], SYSTEM)
        with pytest.raises(Problem) as refused:
            _sign_up(s, dev_services(server), **fields)
    assert refused.value.status == 422
    assert [(e.field, e.code, e.message) for e in refused.value.errors] == errors


def test_a_sign_up_mails_its_link_once_while_its_request_waits(server, frozen):
    """S10.1.4.1: a new address gets a link to confirm it, good for a day, in the household's
    name; asking again while that request waits is answered the same and sends nothing."""
    svc = dev_services(server)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "signupEnabled", True, SYSTEM)
        settings.put(s, "householdName", "Shaw", SYSTEM)
        _sign_up(s, svc)
    with server.db.tx(unscoped="test") as s:
        _sign_up(s, svc, email=" Erin@Shaw.Family ")
        (req,) = s.scalars(select(SignupRequest)).all()
        assert (req.email, req.status, req.confirmBy) == (
            "erin@shaw.family",
            "confirming",
            T0 + dt.timedelta(hours=24),
        )
        token_hash = req.confirmTokenHash
    (msg,) = mails(server)
    body = msg.get_body(("plain",)).get_content()
    url = re.search(r"https://\S+", body).group(0)
    token = url.partition("#")[2]
    assert digest(token) == token_hash
    assert url == f"https://localhost:{server.config.port}/ui/signup/confirm#{token}"
    assert (msg["To"], msg["Subject"], msg["X-MoolaKata-Expires"]) == (
        "erin@shaw.family",
        "MoolaKata · Confirm your email",
        (T0 + dt.timedelta(hours=24)).isoformat(),
    )
    assert body == (
        "Hello Erin Shaw,\n\nYou asked for an account on Shaw's server. Confirm this "
        f"address here:\n\n{url}\n\nThe link works once, for a day. An admin then approves "
        "or rejects the request, and you will get an email either way. If you did not ask, ignore "
        "this email.\n"
    )


def _link(s, req: SignupRequest) -> str:
    """A live link for `req`: its token, the request keeping only the token's hash."""
    token, req.confirmTokenHash = new_token()
    s.flush()
    return token


@pytest.mark.parametrize(
    ("other", "taken"),
    [
        ({}, True),
        ({"itself": True}, False),
        ({"deleted": True}, False),
        ({"status": "confirming"}, False),
    ],
    ids=["another-waiting", "the-request-itself", "deleted", "unconfirmed"],
)
def test_a_username_is_taken_by_another_request_waiting_for_the_admins(
    server, frozen, other, taken
):
    """S10.1.4.1: once the address is confirmed, a username another request already put before
    the admins is refused; a deleted request, one whose address is unconfirmed, or the request
    itself doesn't hold it. Called directly: the link's confirmation reads unscoped, so this
    query is all that tells them apart."""
    with server.db.tx(unscoped="test") as s:
        held = _request(
            s,
            "fay@shaw.family",
            other.get("status", "waiting"),
            T0 + dt.timedelta(hours=1),
            other.get("deleted", False),
        )
        asking = held if other.get("itself") else _request(s, "erin@shaw.family", "confirming", T0)
        assert signup._username_taken(s, "erin", asking) is taken


def test_a_sign_up_link_confirms_its_address_once_and_tells_the_admins(server, frozen):
    """S10.1.4.1: the link puts the request before the admins, confirmed now, and keeps no
    hash of its token, so it works once; the activity tells the admins alone who asked."""
    with server.db.tx(unscoped="test") as s:
        req = _request(s, "erin@shaw.family", "confirming", T0 + dt.timedelta(seconds=1))
        assert signup.confirm(s, _link(s, req)) is req
        assert (req.status, req.confirmedAt, req.confirmTokenHash) == ("waiting", T0, None)
        s.flush()
        (a,) = s.scalars(select(Activity).where(Activity.kind == "signup.requested")).all()
        assert (a.kind, a.actorId, a.forAdmins, json.loads(a.detail)) == (
            "signup.requested",
            SYSTEM,  # no user asked: the person isn't one yet (S10.1.10.1)
            True,
            {"name": "Erin Shaw"},
        )


@pytest.mark.parametrize(
    ("confirm_by", "deleted", "token"),
    [
        (T0, False, None),
        (T0 + dt.timedelta(hours=1), True, None),
        (T0 + dt.timedelta(hours=1), False, "not-a-token"),
    ],
    ids=["lapsed-at-its-very-end", "deleted", "unknown"],
)
def test_a_sign_up_link_lapsed_deleted_or_unknown_is_refused_with_the_words_shown(
    server, frozen, confirm_by, deleted, token
):
    """S10.1.4.1: a link works until its very end (as the prune and `_waiting_for` read it),
    never for a deleted request; the refusal is the one the person sees, and the request is
    left as it was."""
    with server.db.tx(unscoped="test") as s:
        req = _request(s, "erin@shaw.family", "confirming", confirm_by, deleted)
        live = _link(s, req)
        with pytest.raises(Problem) as gone:
            signup.confirm(s, token or live)
        assert (gone.value.status, gone.value.code, gone.value.detail) == (
            404,
            "link-not-valid",
            LINK_GONE,
        )
        assert (req.status, req.confirmTokenHash) == ("confirming", digest(live))


def test_a_taken_username_is_refused_at_its_field_with_the_words_shown(server, frozen):
    """S10.1.4.1: the person is asked for another username, and the link stays good."""
    make_user(server, "erin")
    with server.db.tx(unscoped="test") as s:
        req = _request(s, "erin@shaw.family", "confirming", T0 + dt.timedelta(hours=1))
        token = _link(s, req)
        with pytest.raises(Problem) as taken:
            signup.confirm(s, token)
        assert taken.value.status == 422
        assert [(e.field, e.code, e.message) for e in taken.value.errors] == [
            ("username", "username-taken", "Already taken: choose another username.")
        ]
        assert (req.status, req.confirmTokenHash) == ("confirming", digest(token))


def test_the_requests_waiting_for_the_admins_come_in_the_order_confirmed(server, frozen):
    """S10.1.4: the admins' list and the navigation's count, which reads unscoped, hold the
    requests waiting, the first confirmed first; not a deleted or unconfirmed one. Made last
    confirmed first, so neither the order made nor the ids' order is the order confirmed."""
    with server.db.tx(unscoped="test") as s:
        made = {}
        for email, status, deleted, hours in (
            ("fay@shaw.family", "waiting", False, 1),
            ("erin@shaw.family", "waiting", False, 2),
            ("gus@shaw.family", "waiting", True, 3),
            ("hal@shaw.family", "confirming", False, 4),
        ):
            made[email] = _request(s, email, status, T0 + dt.timedelta(hours=1), deleted)
            made[email].confirmedAt = T0 - dt.timedelta(hours=hours)
        s.flush()
        assert signup.waiting(s) == [made["erin@shaw.family"], made["fay@shaw.family"]]


@pytest.mark.parametrize(
    ("status", "deleted"),
    [(None, False), ("waiting", True), ("confirming", False), ("rejected", False)],
    ids=["unknown", "deleted", "unconfirmed", "decided"],
)
def test_a_request_not_waiting_for_a_decision_is_not_found_with_the_words_shown(
    server, frozen, status, deleted
):
    """S10.1.4: only a request waiting can be approved or rejected; called directly, so the
    check alone refuses a deleted one."""
    with server.db.tx(unscoped="test") as s:
        waiting = _request(s, "fay@shaw.family", "waiting", T0)
        assert signup._waiting_request(s, waiting.id) is waiting
        rid = (
            _request(s, "erin@shaw.family", status, T0, deleted).id
            if status
            else "Sgnup_00000000000000000000000000"
        )
        with pytest.raises(Problem) as missing:
            signup._waiting_request(s, rid)
        assert (missing.value.status, missing.value.code, missing.value.detail) == (
            404,
            "request-not-waiting",
            "That request is not waiting for a decision.",
        )


def _deciding(s) -> User:
    """The first admin, who decides the requests."""
    return accounts.by_login(s, "admin")


def test_an_approved_request_becomes_a_user_who_is_told_where_to_sign_in(server, frozen):
    """S10.1.4.2: the request becomes a user whose password is set now, with a person the
    approving admin added (S10.10.2); the activity is about the new user, theirs and the
    admins'; the email names who approved and links to sign-in, built from the config (dev
    mode: localhost, no public URL)."""
    with server.db.tx(unscoped="test") as s:
        by = _deciding(s)
        req = _request(s, "erin@shaw.family", "waiting", T0)
        u = signup.approve(s, dev_services(server), by, req.id, [])
        s.flush()
        assert u.passwordChangedAt == T0
        assert s.get(Person, u.personId).ownerId == by.id
        (a,) = s.scalars(select(Activity).where(Activity.kind == "signup.approved")).all()
        assert (a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins) == (
            by.id,
            "user",
            u.id,
            u.id,
            True,
        )
    (msg,) = mails(server)
    assert (msg["To"], msg["Subject"]) == ("erin@shaw.family", "MoolaKata · Your account is ready")
    assert msg.get_body(("plain",)).get_content() == (
        "Hello Erin Shaw,\n\nAda Admin approved your request. Sign in as erin with the password "
        f"you chose:\n\nhttps://localhost:{server.config.port}/ui/signin\n"
    )


def test_a_username_taken_since_the_request_is_refused_with_the_words_shown(server, frozen):
    """S10.1.4.2: the admin is told to reject it, and nothing is made."""
    make_user(server, "erin")
    with server.db.tx(unscoped="test") as s:
        req = _request(s, "erin@shaw.family", "waiting", T0)
        with pytest.raises(Problem) as taken:
            signup.approve(s, dev_services(server), _deciding(s), req.id, [])
        words = (
            "Already taken: the username erin was taken since the request was made. Reject it, "
            "and ask them to choose another."
        )
        assert (taken.value.status, taken.value.code, taken.value.detail) == (
            409,
            "username-taken-since",
            words,
        )
        assert [(e.field, e.code, e.message) for e in taken.value.errors] == [
            (None, "username-taken-since", words)
        ]
        assert req.status == "waiting"
    assert mails(server) == []


def test_a_rejected_request_tells_the_admins_and_the_person_in_the_households_name(server, frozen):
    """S10.1.4.2: the request is decided now by the admin; the activity, the admins' alone,
    names who asked; the email says the household's MoolaKata did not approve it."""
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "householdName", "Shaw", SYSTEM)
        by = _deciding(s)
        req = _request(s, "erin@shaw.family", "waiting", T0)
        signup.reject(s, dev_services(server), by, req.id)
        assert (req.status, req.decidedAt, req.decidedById) == ("rejected", T0, by.id)
        s.flush()
        (a,) = s.scalars(select(Activity).where(Activity.kind == "signup.rejected")).all()
        assert (a.actorId, a.forAdmins, json.loads(a.detail)) == (
            by.id,
            True,
            {"name": "Erin Shaw"},
        )
    (msg,) = mails(server)
    assert (msg["To"], msg["Subject"]) == ("erin@shaw.family", "MoolaKata · Your request")
    assert msg.get_body(("plain",)).get_content() == (
        "Hello Erin Shaw,\n\nYour request for an account on Shaw's server was not approved.\n"
    )


# ---------- Profile as its user reads it (S12.2.16), whom they are married to (S10.10.4) ----------


@pytest.mark.parametrize(
    ("links", "pending"),
    [
        ([("vic", "email-change", 1)], "vic@new.lan"),
        ([("vic", "email-change", 0)], None),  # at its very end: lapsed
        ([("wes", "email-change", 1)], None),  # another user's
        ([("vic", "reset", 1), ("vic", "email-change", 1)], "vic@new.lan"),
        ([("vic", "email-change", 1), ("vic", "reset", 1)], "vic@new.lan"),
    ],
)
def test_a_profile_shows_its_users_own_email_change_while_its_link_is_live(
    server, frozen, links, pending
):
    """S10.1.9: Profile shows the address an email change waits to confirm, the user's own,
    until its link's very end; a reset link beside it, which carries no address, hides
    nothing."""
    users = {"vic": make_user(server, "vic"), "wes": make_user(server, "wes")}
    for who, purpose, hours in links:
        data = f"{who}@new.lan" if purpose == "email-change" else None
        _token(server, users[who].id, purpose, data=data, hours=hours)
    assert sign_in(server, "vic").get("/ui/api/profile").json()["pendingEmail"] == pending


def test_a_profile_shows_its_users_zone_birth_year_and_when_two_step_went_on(server):
    """S14.9.2: the zone is the user's own choice when they made one; S10.1.6: two-step's
    date is when it went on."""
    zone = "Pacific/Chatham"
    assert timezones.host_zone() != zone
    vic = make_user(server, "vic", born=1980)
    c = sign_in(server, "vic")  # before two-step is on, so no code is asked
    _set(server, vic.id, timeZone=zone, twoStepAt=T0)
    got = c.get("/ui/api/profile").json()
    assert (got["timeZone"], got["zone"], got["birthYear"]) == (zone, zone, 1980)
    assert got["twoStep"] == {"on": True, "since": "2026-10-13T12:00:00Z", "recoveryCodesLeft": 0}


@pytest.mark.parametrize("whom", ["john, confirmed", "john, unconfirmed", "max", "nobody"])
def test_a_profile_names_its_partner_and_its_spouse_only_when_a_user_confirmed(
    server, admin_client, frozen, whom
):
    """S10.10.4: the partner is whoever the user is married to today, a user here or not, as
    their household person; the spouse is that person's user, by a marriage confirmed
    (S10.10.4.3): one an admin recorded between two users waits for either to confirm it.
    Birth years come with both (S6.2.1)."""
    make_user(server, "jane", born=1980)
    john_user = make_user(server, "john", sex="male", born=1978)
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    mine = jane.get("/ui/api/profile").json()["personId"]
    if whom == "max":
        r = make(jane, "Persn", name="Max", sex="male", birthYear=1975)
        assert r.status_code == 200, r.text
        other, name, born = r.json()["id"], "Max", 1975
    else:
        other, name, born = john_user.personId, "John", 1978
    if whom != "nobody":
        by = admin_client if whom == "john, unconfirmed" else jane
        r = make(by, "Rltn", person1Id=mine, person2Id=other, relation="spouse",
                 fromDate="2009-06-14")  # fmt: skip
        assert r.status_code == 200, r.text
    if whom == "john, confirmed":
        assert john.post(f"/ui/api/relationships/{r.json()['id']}/confirm").status_code == 200
    got = jane.get("/ui/api/profile").json()
    partner = {"personId": other, "name": name, "birthYear": born}
    assert got["partner"] == (None if whom == "nobody" else partner)
    spouse = {"id": john_user.id, "displayName": "John", "birthYear": 1978}
    assert got["spouse"] == (spouse if whom == "john, confirmed" else None)


def test_a_partner_their_user_cant_read_is_not_named(server):
    """S10.10.2: a private person someone else added is not the user's to read, married to
    them or not. Called directly in an unscoped session, where nothing else hides them."""
    from moolakata import people
    from moolakata.store.entities.education import Relationship
    from moolakata.ui import profile

    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        admin = s.scalars(select(User.id).where(User.username == "admin")).one()
        max_ = people.make(s, "Max", "male", owner_id=admin, birth_year=1975)
        max_.private = True
        s.add(Relationship(id=ids.new_id("Rltn"), person1Id=jane.personId, person2Id=max_.id,
                           relation="spouse"))  # fmt: skip
        s.flush()
        assert profile._partner(s, jane.id, jane.personId) is None
        max_.private = False
        s.flush()
        assert profile._partner(s, jane.id, jane.personId) == profile.Partner(
            personId=max_.id, name="Max", birthYear=1975
        )


# ---------- Profile's own fields saved, called directly (S12.2.16) ----------

PNG = "data:image/png;base64,"


def _profile_change(server, user_id: str, sent, **values) -> list[tuple]:
    """`profile.change` as the user's own save calls it: the fields `sent`, the body their
    profile as it is with `values` in it. The activity rows it wrote, every field the log
    reads."""
    from types import SimpleNamespace

    from moolakata.ui import profile

    with server.db.tx(unscoped="test") as s:
        u = s.get(User, user_id)
        body = SimpleNamespace(**{**profile.current(s, u), **values})
        before = set(s.scalars(select(Activity.id)))
        profile.change(s, u, body, set(sent))
        s.flush()
        return [
            (a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins, a.detail)
            for a in s.scalars(select(Activity))
            if a.id not in before
        ]


def _profile(server, user_id: str) -> dict:
    from moolakata.ui import profile

    with server.db.read(unscoped="test") as s:
        return profile.current(s, s.get(User, user_id))


EVERY = {"displayName": "Vicky", "avatar": PNG + "iVBORw0KGgo=", "sex": "male",
         "birthMonth": 4, "birthDay": 12, "birthYear": 1980, "alertEmails": "none",
         "bitcoinUnit": "sats"}  # fmt: skip


@pytest.mark.parametrize(
    ("sent", "values", "fields"),
    [
        (EVERY, EVERY,
         ["displayName", "avatar", "sex", "birthday", "alertEmails", "bitcoinUnit"]),
        ({"sex"}, {"sex": "male", "birthMonth": 4, "birthDay": 12}, ["sex"]),
        ({"birthDay"}, {"birthMonth": 4, "birthDay": 12}, ["birthday"]),  # the day alone
        (set(), EVERY, []),
    ],
)  # fmt: skip
def test_a_profile_change_is_logged_once_as_the_users_own_naming_the_fields_sent(
    server, sent, values, fields
):
    """S12.2.16: each field sent is checked and kept, and the save is logged once, as the
    user's doing about themselves, naming the fields in the profile's order (the birthday as
    one); a field not sent is left as it is, and nothing sent logs nothing."""
    vic = make_user(server, "vic")
    _profile_change(server, vic.id, {"birthMonth", "birthDay"}, birthMonth=4, birthDay=11)
    was = _profile(server, vic.id)
    rows = _profile_change(server, vic.id, sent, **values)
    detail = json.dumps({"fields": fields})
    assert rows == ([("profile.updated", vic.id, "user", vic.id, vic.id, False, detail)]
                    if fields else [])  # fmt: skip
    kept = {k: values[k] for k in sent}
    assert _profile(server, vic.id) == {**was, **kept}


@pytest.mark.parametrize(
    "values",
    [
        {"displayName": "x" * 80},
        {"avatar": PNG + "A" * (settings.AVATAR_MAX - len(PNG))},
        {"birthMonth": 1, "birthDay": 1},
        {"birthMonth": 12, "birthDay": 31},
        {"birthYear": 1900},
        {"birthYear": 2100},
        {"alertEmails": "each"},
        {"alertEmails": "daily"},
        {"bitcoinUnit": "btc"},
    ],
)
def test_a_profile_takes_each_value_on_its_bounds(server, values):
    """S12.2.16: a name of up to 80 characters, an avatar of up to its size, any day of the
    year, a birth year from 1900 to 2100, and each choice offered, all taken."""
    vic = make_user(server, "vic")
    _profile_change(server, vic.id, values, **values)
    got = _profile(server, vic.id)
    assert {k: got[k] for k in values} == values


@pytest.mark.parametrize(
    ("values", "field", "code", "message"),
    [
        ({"displayName": "Vic\tB"}, "displayName", "name-not-one-line",
         "Must be a name on one line, without tabs or control characters."),
        ({"birthMonth": 1, "birthDay": 32}, "birthDay", "birthday-not-in-month",
         "Must be a day that month has."),
        ({"birthYear": 1899}, "birthYear", "profile-year-invalid", "Must be a year, such as 1979."),
        ({"birthYear": 2101}, "birthYear", "profile-year-invalid", "Must be a year, such as 1979."),
        ({"activeBudgetId": None}, "activeBudgetId", "budget-required",
         "This field is required."),
    ],
)  # fmt: skip
def test_a_profile_refuses_a_value_past_its_bounds_at_its_field_with_the_words_shown(
    server, values, field, code, message
):
    """S12.2.16, R3.11: a name on more than one line, a day past the 31st, a year outside
    1900 to 2100 and no budget to follow are each refused at their field."""
    from moolakata.errors import FieldError

    vic = make_user(server, "vic")
    with pytest.raises(Problem) as e:
        _profile_change(server, vic.id, values, **values)
    assert e.value.errors == [FieldError(field, code)]
    assert e.value.errors[0].message == message


def test_a_budget_followed_is_logged_as_the_users_doing_about_that_budget(server):
    """S7.12.1: the budget a user follows is theirs to choose, and the choice is logged
    about that budget, as their doing; it is no field of the profile's log."""
    vic = make_user(server, "vic")
    c = sign_in(server, "vic")
    b = make(c, "Bdgt", name="Household")
    assert b.status_code == 200, b.text
    bid = b.json()["id"]
    rows = _profile_change(server, vic.id, {"activeBudgetId"}, activeBudgetId=bid)
    assert rows == [("budget.activated", vic.id, "budget", bid, vic.id, False, "{}")]
    assert _profile(server, vic.id)["activeBudgetId"] == bid
