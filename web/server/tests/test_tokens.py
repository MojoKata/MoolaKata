"""Access tokens (requirements S10.9.1): made in the profile, shown once, kept as a hash,
listed, revoked, and dead once expired or their user is inactive."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import make, remove
from test_accounts import new_account
from told import mails

from moolakata import clock, tokens

# make_user's password, which jane signs in with.
PW = "a long user passphrase"


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def test_a_token_is_shown_once_and_kept_as_a_hash(server, jane):
    r = make(jane, "Token", name="Claude on my laptop")
    assert r.status_code == 200, r.text
    made = r.json()
    secret = made["secret"]
    assert secret.startswith("mkt_") and "." in secret
    assert made["scope"] == "all"
    left = dt.datetime.fromisoformat(made["expiresAt"]) - clock.now()
    assert dt.timedelta(days=89) < left <= dt.timedelta(days=90), "90 days by default"
    listed = jane.get("/ui/api/profile/tokens").json()["items"]
    assert [t["name"] for t in listed] == ["Claude on my laptop"]
    assert secret.split(".")[1] not in str(listed)
    with server.db.read(unscoped="test") as s:
        found = tokens.find(s, secret)
        assert found is not None and found[1].username == "jane"
        assert found[0].secretHash != secret.split(".")[1]
        assert tokens.find(s, secret[:-1] + ("A" if secret[-1] != "A" else "B")) is None
        assert tokens.find(s, "mkt_nonsense") is None


def test_a_token_can_be_limited_to_chosen_items(server, jane):
    a = new_account(jane, name="Brokerage", type="brokerage")
    r = make(
        jane,
        "Token",
        name="Retirement check-ins",
        scope="chosen",
        items=[{"kind": "account", "id": a["id"]}],
        days=30,
    )
    assert r.status_code == 200, r.text
    assert r.json()["items"] == [{"kind": "account", "id": a["id"], "name": "Brokerage"}]
    for body, field in (
        ({"name": "x", "scope": "chosen", "items": []}, "items"),
        ({"name": "x", "days": 7}, "days"),
        ({"name": "  "}, "name"),
        (
            {"name": "x", "scope": "chosen", "items": [{"kind": "account", "id": "Acct_nope"}]},
            "items",
        ),
    ):
        r = make(jane, "Token", **body)
        assert r.status_code == 422 and r.json()["errors"][0]["field"] == field, body


def test_a_token_dies_when_revoked_expired_or_its_user_is_inactive(server, jane):
    def new_token():
        return make(jane, "Token", name="t", days=30).json()

    one = new_token()
    assert remove(jane, "Token", one).status_code == 200
    assert jane.get("/ui/api/profile/tokens").json()["items"] == []
    two = new_token()
    with server.db.read(unscoped="test") as s:
        assert tokens.find(s, one["secret"]) is None
        assert tokens.find(s, two["secret"]) is not None
    from moolakata.store.entities.users import AccessToken

    with server.db.tx(unscoped="test") as s:
        s.get(AccessToken, two["id"]).expiresAt = clock.now() - dt.timedelta(seconds=1)
    with server.db.read(unscoped="test") as s:
        assert tokens.find(s, two["secret"]) is None
    assert jane.get("/ui/api/profile/tokens").json()["items"][0]["expired"] is True
    three = new_token()
    from moolakata.store.entities.users import User

    with server.db.tx(unscoped="test") as s:
        s.get(User, tokens.find(s, three["secret"])[1].id).active = False
    with server.db.read(unscoped="test") as s:
        assert tokens.find(s, three["secret"]) is None


def test_someone_elses_token_cant_be_revoked(server, jane):
    t = make(jane, "Token", name="mine").json()
    make_user(server, "john")
    john = sign_in(server, "john")
    assert remove(john, "Token", t).status_code == 404
    assert john.get("/ui/api/profile/tokens").json()["items"] == []


def test_making_a_token_needs_the_password_again_and_is_emailed(server, jane):
    """S13.7.2 and S10.1.9: someone with a minute at an unlocked browser can't make one."""
    from sqlalchemy import select

    from moolakata.store.entities.users import Session

    with server.db.tx(unscoped="test") as s:
        s.scalars(select(Session)).one().authAt -= dt.timedelta(minutes=11)
    r = make(jane, "Token", name="Stale")
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required"
    assert jane.post("/ui/api/session/reauth", json={"password": PW}).status_code == 204
    assert make(jane, "Token", name="Fresh").status_code == 200
    told = mails(server)[-1]
    assert (
        told["To"] == "jane@home.lan" and told["Subject"] == "MoolaKata · An access token was made"
    )
    assert '"Fresh"' in told.get_body(("plain",)).get_content()


def test_a_password_change_or_reset_stops_every_token(server, jane):
    """S10.9.4: a token outlives neither."""
    secret = make(jane, "Token", name="Laptop").json()["secret"]
    r = jane.post(
        "/ui/api/profile/password",
        json={"currentPassword": PW, "newPassword": "another long passphrase"},
    )
    assert r.status_code in (200, 204), r.text
    with server.db.read(unscoped="test") as s:
        assert tokens.find(s, secret) is None
    assert jane.get("/ui/api/profile/tokens").json()["items"] == []
    assert "access token revoked" in mails(server)[-1].get_body(("plain",)).get_content()


def test_a_chosen_item_its_user_can_no_longer_see_is_listed_unnamed(server, jane):
    """S10.9.1: a token keeps the items chosen for it; one the user can no longer see (here an
    account since removed) is still listed, by kind and id, its name shown as "—"."""
    kept = new_account(jane, name="Brokerage", type="brokerage")
    gone = new_account(jane, name="Old checking", type="checking")
    items = [{"kind": "account", "id": a["id"]} for a in (kept, gone)]
    made = make(jane, "Token", name="Chosen", scope="chosen", items=items)
    assert made.status_code == 200, made.text
    assert remove(jane, "Acct", gone, confirm=True).status_code == 200
    (listed,) = jane.get("/ui/api/profile/tokens").json()["items"]
    assert listed["items"] == [
        {"kind": "account", "id": kept["id"], "name": "Brokerage"},
        {"kind": "account", "id": gone["id"], "name": "—"},
    ]


def test_a_token_is_expired_from_its_expirys_instant_on(server, jane):
    """S10.9.1: every expiry counts from its instant on, so a token is expired at the very
    moment it expires, and not a second before."""
    from moolakata.store.entities.users import AccessToken

    at = clock.now().replace(microsecond=0)
    names = {"at its instant": at, "a second after now": at + dt.timedelta(seconds=1)}
    for name, expires in names.items():
        t = make(jane, "Token", name=name).json()
        with server.db.tx(unscoped="test") as s:
            s.get(AccessToken, t["id"]).expiresAt = expires
    clock.fix(at)
    try:
        listed = jane.get("/ui/api/profile/tokens").json()["items"]
    finally:
        clock.fix(None)
    assert {t["name"]: t["expired"] for t in listed} == {
        "at its instant": True,
        "a second after now": False,
    }
