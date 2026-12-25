"""Who is calling (S13.2, S13.7.1): the session behind the cookie, noted as used, rotated at a
change of privilege, ended or refused, counted against the API's limit, and the admin and
re-authentication checks a route adds (S13.7.2). Sessions are real ones made by signing in;
the clock is fixed where a span decides."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import change, saved
from sqlalchemy import select
from starlette.requests import Request

from moolakata import clock, settings
from moolakata.auth import sessions
from moolakata.auth import users as accounts
from moolakata.errors import Problem
from moolakata.ids import SYSTEM
from moolakata.store.entities.users import Session, User
from moolakata.ui import deps

T0 = dt.datetime(2026, 3, 2, 9, 0, tzinfo=dt.UTC)


@pytest.fixture
def at():
    """Sets the server's clock; released after the test."""
    clock.fix(T0)
    yield clock.fix
    clock.fix(None)


def problem(r, status: int, code: str, detail: str) -> None:
    assert r.status_code == status, r.text
    assert (r.json()["code"], r.json()["detail"]) == (code, detail)


def _session(server) -> Session:
    with server.db.read(unscoped="test") as s:
        return s.scalars(select(Session)).one()


def _sessions(server) -> int:
    with server.db.read(unscoped="test") as s:
        return len(list(s.scalars(select(Session))))


def _request(server, token: str) -> Request:
    """A request carrying the session cookie, as a route's dependency is given it."""
    app = type("App", (), {"state": type("State", (), {"server": server})()})()
    cookie = f"{sessions.COOKIE}={token}".encode()
    return Request({"type": "http", "app": app, "headers": [(b"cookie", cookie)], "state": {}})


def test_a_request_notes_its_sessions_use_and_keeps_its_token(server, at):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    token = c.cookies.get(sessions.COOKIE)
    later = T0 + dt.timedelta(minutes=5)
    at(later)
    r = c.get("/ui/api/session")
    assert r.status_code == 200, r.text
    # Noted as used (its idle lifetime runs from now), the same token kept: no new cookie.
    assert _session(server).lastSeenAt == later
    assert "set-cookie" not in r.headers
    assert c.cookies.get(sessions.COOKIE) == token
    assert c.get("/ui/api/session").status_code == 200


def test_the_access_log_line_names_the_requests_user(server, caplog):
    # S13.7.9: a log line holds user ids, record ids, routes and outcomes; a signed-in
    # request's line names who made it.
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    with caplog.at_level("INFO", logger="moolakata.access"):
        assert c.get("/ui/api/session").status_code == 200
    lines = [r.getMessage() for r in caplog.records if r.name == "moolakata.access"]
    assert any(m.startswith(f"GET /ui/api/session 200 {jane.id} ") for m in lines), lines


def test_the_live_stream_never_extends_its_session(server, at):
    # S12.6: the live stream reads who is calling without noting the session's use; any
    # other request notes it.
    make_user(server, "jane")
    token = sign_in(server, "jane").cookies.get(sessions.COOKIE)
    at(T0 + dt.timedelta(minutes=5))
    quiet = deps.caller_quiet(_request(server, token))
    assert quiet.user.username == "jane"
    assert _session(server).lastSeenAt == T0
    deps.caller(_request(server, token))
    assert _session(server).lastSeenAt == T0 + dt.timedelta(minutes=5)


def test_a_change_of_privilege_hands_over_a_new_token_that_works(server, admin_client):
    john = make_user(server, "john")
    c = sign_in(server, "john")
    before = c.cookies.get(sessions.COOKIE)
    with server.db.read(unscoped="test") as s:
        admins = accounts.admins_group(s)
    g = next(g for g in admin_client.get("/ui/api/groups").json()["items"] if g["id"] == admins.id)
    saved(change(admin_client, "Group", g, memberIds={"add": [john.id], "remove": []}))
    r = c.get("/ui/api/session")
    assert r.status_code == 200 and r.json()["user"]["admin"] is True
    new = c.cookies.get(sessions.COOKIE)
    assert new and new != before
    assert f"{sessions.COOKIE}={new};" in r.headers["set-cookie"]
    # The new token is the session from now on.
    r = c.get("/ui/api/session")
    assert r.status_code == 200 and r.json()["user"]["admin"] is True
    assert "set-cookie" not in r.headers


def test_signing_out_clears_the_cookie(server):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    r = c.delete("/ui/api/session")
    assert r.status_code == 204
    assert r.headers["set-cookie"] == (
        f"{sessions.COOKIE}=; Path=/ui; Max-Age=0; HttpOnly; Secure; SameSite=Strict"
    )


def test_an_ended_session_is_refused_saying_so(server, at):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    with server.db.read(unscoped="test") as s:
        idle = s.scalars(select(Session)).one().lastSeenAt + settings.span(s, "sessionIdleMinutes")
    at(idle)
    problem(
        c.get("/ui/api/session"), 401, "session-expired", "Your session has expired: sign in again."
    )
    assert _sessions(server) == 0


def test_a_deleted_user_is_disabled_though_still_active(server):
    # A second guard beside `active`: a user is made inactive, never deleted, so the row is
    # made by hand.
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    with server.db.tx(unscoped="test") as s:
        u = s.get(User, jane.id)
        u.mark_deleted(SYSTEM, clock.now())
        assert u.active
    problem(
        c.get("/ui/api/session"),
        401,
        "account-disabled",
        "This account is disabled: ask an admin to enable it.",
    )
    assert _sessions(server) == 0


def test_a_session_ended_by_another_request_meanwhile_is_not_brought_back(server, at, monkeypatch):
    # Signed out elsewhere between this request's read of its session and its write noting
    # the use: the request is answered as begun, the write finds no session and notes nothing,
    # and the next request is refused (#840 item 1).
    make_user(server, "jane")
    c = sign_in(server, "jane")
    at(T0 + dt.timedelta(minutes=5))
    tx = server.db.tx
    raced = []

    def racing(*args, **kwargs):
        if not raced:
            raced.append(True)
            with tx(unscoped="test") as s:
                sessions.end_all(s, _session(server).userId)
        return tx(*args, **kwargs)

    monkeypatch.setattr(server.db, "tx", racing)
    r = c.get("/ui/api/session")
    assert raced and r.status_code == 200, r.text
    monkeypatch.undo()
    assert _sessions(server) == 0
    assert c.get("/ui/api/session").status_code == 401


def test_the_api_limit_counts_each_sessions_requests_alone(server):
    # S13.7.5: 600 requests a minute per session.
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    with server.db.read(unscoped="test") as s:
        janes = s.scalars(select(Session).join(User, User.id == Session.userId)
                          .where(User.username == "jane")).one().tokenHash  # fmt: skip
    for _ in range(599):
        assert server.api_limit.hit(janes) == 0
    assert jane.get("/ui/api/session").status_code == 200
    r = jane.get("/ui/api/session")
    problem(r, 429, "rate-limited", "Too many requests. Try again in a moment.")
    assert int(r.headers["retry-after"]) >= 1
    assert john.get("/ui/api/session").status_code == 200


def test_an_admins_route_refuses_anyone_else(server):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    problem(c.get("/ui/api/settings/links"), 403, "admins-only", "Only admins can do this.")


def test_the_password_is_asked_again_once_more_than_ten_minutes_have_passed(server, at):
    # S13.7.2: "more than 10 minutes ago": exactly 10 is still recent.
    make_user(server, "jane")
    sign_in(server, "jane")
    row = _session(server)
    with server.db.read(unscoped="test") as s:
        c = deps.Caller(s.get(User, row.userId), row, admin=False)
    at(row.authAt + dt.timedelta(minutes=10))
    assert deps.recent_auth(c) is None
    at(row.authAt + dt.timedelta(minutes=10, microseconds=1))
    with pytest.raises(Problem) as e:
        deps.recent_auth(c)
    assert (e.value.status, e.value.code, e.value.detail) == (
        403,
        "reauth-required",
        "Your password is required again to do this.",
    )
