"""Profile › Connections and an account's sync (requirements S18.6, S18.7): a user's own
sign-ins kept by the connector, credentials sealed in the browser that MoolaKata can't open,
the account's Sync using MoolaKata Connector switch for its owner alone, and Remove."""

import pytest
from conftest import make_user, sign_in
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from edits import change, edit, make, remove, saved, share
from test_accounts import logged
from test_connector import FakeConnector, connection, pair_code

from moolakata import ids
from moolakata.connector import sealed
from moolakata.ids import SYSTEM
from moolakata.links import keys
from moolakata.store.entities.accounts import Account


@pytest.fixture
def paired(server, admin, client):
    fake = FakeConnector(server, client)
    fake.sealing_private = X25519PrivateKey.generate()
    raw = fake.sealing_private.public_key().public_bytes_raw()
    r = fake.call("/connector/v1/pair", fake.pair_body(pair_code(admin), raw))
    assert r.status_code == 200, r.text
    # The admin compared the fingerprints (S18.4.3).
    assert admin.post("/ui/api/settings/connector/confirm").status_code == 200
    return fake


@pytest.fixture
def admin(server, admin_client):
    from conftest import ORIGIN

    from moolakata import settings

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", ORIGIN, SYSTEM)
    return admin_client


def account(server, owner_id: str, name="Everyday Checking") -> str:
    with server.db.tx(unscoped="test") as s:
        a = Account(id=ids.new_id("Acct"), ownerId=owner_id, name=name, type="checking")
        s.add(a)
        return a.id


def test_a_sealed_box_opens_only_with_the_sealing_key_and_the_connection():
    key = X25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    box = sealed.seal(b'{"username": "jane", "password": "pw"}', public, "Conn_1")
    assert sealed.looks_sealed(box)
    assert sealed.open_box(box, key, "Conn_1") == b'{"username": "jane", "password": "pw"}'
    with pytest.raises(Exception):  # noqa: B017 - any failure to open
        sealed.open_box(box, key, "Conn_2")
    with pytest.raises(Exception):  # noqa: B017
        sealed.open_box(box, X25519PrivateKey.generate(), "Conn_1")
    assert not sealed.looks_sealed("abc")


def test_anyone_can_see_whether_a_connector_is_paired(server, client, paired):
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    info = c.get("/ui/api/connector").json()
    assert info["paired"] is True and info["sealingKey"] and info["fingerprint"]
    assert jane


def test_a_user_makes_a_connection_seals_credentials_and_the_connector_collects_them(
    server, paired
):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    r = make(c, "Conn", driver="schwab", label="My Schwab login", settings={"appKey": "k1"})
    assert r.status_code == 200, r.text
    made = r.json()
    cid = made["id"]
    assert made["state"] == "new" and made["driver"] == "schwab"
    # The same name twice, an unknown driver and missing settings are refused at their field.
    r = make(c, "Conn", driver="schwab", label="My Schwab login", settings={"appKey": "k1"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "label"
    r = make(c, "Conn", driver="plaid", label="x")
    assert r.json()["errors"][0]["field"] == "driver"
    r = make(c, "Conn", driver="ofx-direct", label="CU")
    assert r.json()["errors"][0]["field"] == "settings.url"
    # The credential, sealed to the connector's key, is kept as it is and handed over.
    public = keys.unb64(c.get("/ui/api/connector").json()["sealingKey"])
    box = sealed.seal(b'{"code": "oauth-code"}', public, cid)
    r = c.post(f"/ui/api/profile/connections/{cid}/credential", json={"sealed": box})
    assert r.status_code == 200 and r.json()["credentialWaiting"] is True
    r = c.post(f"/ui/api/profile/connections/{cid}/credential", json={"sealed": "nope"})
    assert r.status_code == 422
    # A locked connector can't open a box (its sealing key is in the vault), so it is not
    # handed one; an unlocked one is (protocol §4.2).
    out = paired.call("/connector/v1/report", {"locked": True, "connections": []}).json()
    assert out["connections"][0]["sealed"] is None
    out = paired.call("/connector/v1/report", {"locked": False, "connections": []}).json()
    (conn,) = out["connections"]
    assert conn["id"] == cid and conn["settings"] == {"appKey": "k1"}
    assert sealed.open_box(conn["sealed"]["ciphertext"], paired.sealing_private, cid) == (
        b'{"code": "oauth-code"}'
    )
    # MoolaKata never shows it back, and it never reaches Activity.
    mine = c.get("/ui/api/profile/connections").json()["items"]
    assert "sealed" not in str(mine) and mine[0]["credentialWaiting"] is True
    acts = c.get("/ui/api/activity").json()
    assert "oauth-code" not in str(acts) and box not in str(acts)
    # Taken, naming the box: it is gone.
    taken = {"sealedAt": conn["sealed"]["sealedAt"]}
    r = paired.call(f"/connector/v1/connections/{cid}/credential/taken", taken)
    assert r.status_code == 200
    assert c.get("/ui/api/profile/connections").json()["items"][0]["credentialWaiting"] is False
    # Change the label and settings; versions apply.
    was = c.get("/ui/api/profile/connections").json()["items"][0]
    now = saved(change(c, "Conn", was, label="Schwab", settings={"appKey": "k2"}))
    assert now["label"] == "Schwab"
    assert change(c, "Conn", was, label="x").status_code == 412
    r = change(c, "Conn", now, driver="ofx-direct")
    assert r.json()["errors"][0]["code"] == "driver-fixed"


def test_only_the_owner_turns_an_accounts_sync_on_naming_their_own_connection(server, paired):
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    cid = make(
        jane,
        "Conn",
        driver="ofx-direct",
        label="Credit union",
        settings={
            "url": "https://ofx.cu.example/ofx",
            "org": "CU",
            "fid": "1",
            "accountType": "CHECKING",
            "accountId": "4417",
        },
    ).json()["id"]
    johns = make(
        john,
        "Conn",
        driver="ofx-direct",
        label="Credit union",
        settings={
            "url": "https://ofx.cu.example/ofx",
            "org": "CU",
            "fid": "1",
            "accountType": "CHECKING",
            "accountId": "4417",
        },
    ).json()["id"]
    aid = account(server, jane.get("/ui/api/session").json()["user"]["id"])
    a = jane.get(f"/ui/api/accounts/{aid}").json()
    assert a["connectionId"] is None
    # John's connection can't be named, nor one without the institution account.
    r = change(jane, "Acct", a, connectionId=johns, syncAccount="x")
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "connectionId"
    r = change(jane, "Acct", a, connectionId=cid)
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "syncAccount"
    out = saved(change(jane, "Acct", a, connectionId=cid, syncAccount="Checking ••4417"))
    assert out["connectionId"] == cid and out["syncAccount"] == "Checking ••4417"
    # The connector's report answer names the account.
    out = paired.call("/connector/v1/report", {"locked": False, "connections": []}).json()
    mine = next(x for x in out["connections"] if x["id"] == cid)
    assert mine["accounts"][0]["id"] == aid
    # Turned off by its owner, and on again: the institution account goes with it.
    off = saved(change(jane, "Acct", jane.get(f"/ui/api/accounts/{aid}").json(), connectionId=None))
    assert (off["connectionId"], off["syncAccount"]) == (None, None)
    saved(change(jane, "Acct", off, connectionId=cid, syncAccount="Checking ••4417"))
    # A write share doesn't see or change it (S18.6.2).
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    r = share(jane, "account", aid, users={john_id: "write"})
    assert r.status_code == 200, r.text
    shown = john.get(f"/ui/api/accounts/{aid}").json()
    assert shown["connectionId"] is None and shown["syncAccount"] is None
    r = change(john, "Acct", shown, connectionId=None, syncAccount="y")
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "owner-only"
    # Remove turns the sync off and the connector is told.
    r = remove(jane, "Conn", jane.get("/ui/api/profile/connections").json()["items"][0])
    assert r.status_code == 200, r.text
    assert jane.get(f"/ui/api/accounts/{aid}").json()["connectionId"] is None
    assert jane.get("/ui/api/profile/connections").json()["items"] == []
    out = paired.call("/connector/v1/report", {"locked": False, "connections": []}).json()
    assert cid in out["removed"] and all(x["id"] != cid for x in out["connections"])


def test_an_accounts_institution_account_changes_alone_and_a_removed_connection_is_never_named(
    server, paired, admin
):
    """S18.6.2: the institution account changed alone keeps its connection, and is never
    emptied while the connection stays; one who writes the account changes its notes, its
    sync kept; each turn of the sync is logged for its owner. A connection ended by unpairing
    (S18.4.4) is named no more."""
    jane, john = make_user(server, "jane").id, make_user(server, "john").id
    c, j = sign_in(server, "jane"), sign_in(server, "john")
    cid = connection(server, jane)
    aid = account(server, jane)
    path = f"/ui/api/accounts/{aid}"
    saved(edit(c, "Acct", path, connectionId=cid, syncAccount="Checking ••4417"))
    out = saved(edit(c, "Acct", path, syncAccount="  Savings ••9001 "))
    assert (out["connectionId"], out["syncAccount"]) == (cid, "Savings ••9001")
    r = edit(c, "Acct", path, syncAccount=None)
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("syncAccount", "sync-account-missing", "Which institution account this is.")
    ]
    assert share(c, "account", aid, users={john: "write"}).status_code == 200
    saved(edit(j, "Acct", path, notes="Bills"))
    out = saved(edit(c, "Acct", path, connectionId=None))
    assert (out["connectionId"], out["syncAccount"]) == (None, None)
    sync = {"fields": ["sync"]}
    assert [(x[0], x[1], x[4]) for x in logged(server, aid)] == [
        ("account.updated", jane, sync),
        ("account.updated", jane, sync),
        ("account.updated", john, {"fields": ["notes"]}),
        ("account.updated", jane, sync),
    ]
    assert admin.post("/ui/api/settings/connector/unpair").status_code == 200
    r = edit(c, "Acct", path, connectionId=cid, syncAccount="Checking ••4417")
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("connectionId", "not-found", "One of your own connections.")
    ]


def test_a_watched_folder_is_no_driver(server, paired):
    """S18.9: what nothing can fetch is downloaded and uploaded by its owner, never watched in
    a folder on the server."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    r = make(c, "Conn", driver="folder", label="Downloads", settings={"path": "in"})
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "driver-invalid"


def test_a_connection_needs_a_paired_connector(server, admin_client):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    assert c.get("/ui/api/connector").json()["paired"] is False
    r = make(
        c,
        "Conn",
        driver="ofx-direct",
        label="Credit union",
        settings={
            "url": "https://ofx.cu.example/ofx",
            "org": "CU",
            "fid": "1",
            "accountType": "CHECKING",
            "accountId": "4417",
        },
    )
    assert r.status_code == 409 and r.json()["errors"][0]["code"] == "no-connector"


def test_an_ofx_connection_may_name_how_many_days_back_each_run_asks_for(server, paired):
    """`days` is one of OFX Direct Connect's settings (protocol §6, S18.9.1)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    base = {
        "url": "https://ofx.cu.example/ofx",
        "org": "CU",
        "fid": "1",
        "accountType": "CHECKING",
        "accountId": "4417",
    }
    for days in (0, 91, "many", True):
        r = make(c, "Conn", driver="ofx-direct", label="CU", settings={**base, "days": days})
        assert r.json()["errors"][0]["field"] == "settings.days", days
    # The server its credentials go to: an https address with its host (S18.9.1, R3.11).
    refused = (
        "ofx.cu.example/ofx",
        "http://ofx.cu.example/ofx",
        "https://",
        "https:///ofx",
        "https://[::1/ofx",
        "https://ofx.cu.example:x/ofx",
        "ftp://ofx.cu.example",
    )
    for url in refused:
        r = make(c, "Conn", driver="ofx-direct", label="CU", settings={**base, "url": url})
        assert r.status_code == 422, url
        e = r.json()["errors"][0]
        assert (e["field"], e["code"], e["message"]) == (
            "settings.url",
            "settings-invalid",
            "An https address.",
        ), url
    for url in ("https://OFX.cu.example:8443/ofx", " https://ofx.cu.example/ofx "):
        r = make(c, "Conn", driver="ofx-direct", label=f"CU {url}", settings={**base, "url": url})
        assert r.status_code == 200, (url, r.text)
        assert r.json()["host"] == "ofx.cu.example" and r.json()["address"] == url.strip()
    # A sign-in in the address is refused, made or changed: it goes in the credentials.
    words = "An https address, without a user name or password: those go in the credentials."
    signed_in = ("https://jane:pw@ofx.cu.example/ofx", "https://jane@ofx.cu.example/ofx",
                 "https://:pw@ofx.cu.example/ofx", "https://@ofx.cu.example/ofx")  # fmt: skip
    for url in signed_in:
        r = make(c, "Conn", driver="ofx-direct", label="CU", settings={**base, "url": url})
        assert r.status_code == 422, url
        e = r.json()["errors"][0]
        assert (e["field"], e["code"], e["message"]) == ("settings.url", "settings-invalid", words)
    made = make(c, "Conn", driver="ofx-direct", label="CU 3", settings=base).json()
    r = change(c, "Conn", made, label="CU 3", settings={**base, "url": signed_in[0]})
    assert r.status_code == 422 and r.json()["errors"][0]["message"] == words
    mine = c.get("/ui/api/profile/connections").json()["items"]
    assert [x["address"] for x in mine if x["id"] == made["id"]] == [base["url"]]
    made = make(c, "Conn", driver="ofx-direct", label="CU", settings={**base, "days": 30}).json()
    out = paired.call("/connector/v1/report", {"locked": False, "connections": []}).json()
    (conn,) = [x for x in out["connections"] if x["id"] == made["id"]]
    assert conn["settings"]["days"] == 30
    other = make(c, "Conn", driver="ofx-direct", label="CU 2", settings=base).json()
    out = paired.call("/connector/v1/report", {"locked": False, "connections": []}).json()
    (conn,) = [x for x in out["connections"] if x["id"] == other["id"]]
    assert "days" not in conn["settings"]


def test_a_connections_name_and_settings_are_refused_at_their_field(server, paired):
    """S18.6, R3.11: a name of 1 to 60 letters; each setting text up to 500 characters, an
    optional one (the routing number) kept only when given, trimmed; each refused at its
    field in its words, when a Connection is made and when it is changed."""
    from conftest import stale

    make_user(server, "jane")
    c = sign_in(server, "jane")
    base = {"url": "https://ofx.cu.example/ofx", "org": "CU", "fid": "1",
            "accountType": "CHECKING", "accountId": "4417"}  # fmt: skip

    def refused(r, field: str, code: str, words: str) -> None:
        assert r.status_code == 422, r.text
        e = r.json()["errors"][0]
        assert (e["field"], e["code"], e["message"]) == (field, code, words)

    for label in ("", "   ", "x" * 61):
        r = make(c, "Conn", driver="ofx-direct", label=label, settings=base)
        refused(r, "label", "label-invalid", "A name to tell it apart: up to 60 letters.")
    for key, value, words in (("org", "x" * 501, "Too long."), ("bankId", "1" * 501, "Too long."),
                              ("bankId", 101000695, "Not text."), ("org", 7, "Needed."),
                              ("org", "  ", "Needed.")):  # fmt: skip
        r = make(c, "Conn", driver="ofx-direct", label="CU", settings={**base, key: value})
        code = "settings-missing" if words == "Needed." else "settings-invalid"
        refused(r, f"settings.{key}", code, words)
    for bank, kept in (("", None), (None, None), ("  101000695 ", "101000695")):
        r = make(c, "Conn", driver="ofx-direct", label=f"CU {bank!r}",
                 settings={**base, "bankId": bank, "org": " CU "})  # fmt: skip
        assert r.status_code == 200, r.text
        assert r.json()["settings"].get("bankId") == kept and r.json()["settings"]["org"] == "CU"
    made = make(c, "Conn", driver="ofx-direct", label="Credit union", settings=base).json()
    cid = made["id"]

    def updates() -> int:
        from moolakata.store.entities.core import Activity

        with server.db.read(unscoped="test") as s:
            return s.query(Activity).filter_by(subjectId=cid, kind="connection.updated").count()

    def now() -> dict:
        mine = c.get("/ui/api/profile/connections").json()["items"]
        return next(x for x in mine if x["id"] == cid)

    r = change(c, "Conn", made, label=" ")
    refused(r, "label", "label-invalid", "A name: up to 60 letters.")
    # Saved as it was: nothing changes and nothing is recorded; the name alone changes alone.
    assert change(c, "Conn", now(), label="Credit union", settings=base).status_code == 200
    assert updates() == 0
    assert change(c, "Conn", now(), label="CU checking", settings=base).status_code == 200
    assert updates() == 1 and now()["label"] == "CU checking"
    # Where its credentials go, changed: the password again (S13.7.2).
    moved = {**base, "url": "https://ofx2.cu.example/ofx"}
    stale(server)
    r = change(c, "Conn", now(), settings=moved)
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required", r.text
    assert now()["address"] == base["url"]
    r = c.post("/ui/api/session/reauth", json={"password": "a long user passphrase"})
    assert r.status_code == 204
    assert change(c, "Conn", now(), settings=moved).status_code == 200
    assert now()["address"] == moved["url"] and now()["host"] == "ofx2.cu.example"
    assert updates() == 2
    # A credential for a Connection that isn't the caller's, or isn't there, or is removed.
    box = sealed.seal(b"{}", b"\x11" * 32, cid)
    make_user(server, "john")
    other = sign_in(server, "john")
    for who, where in ((other, cid), (c, "Conn_nothere")):
        r = who.post(f"/ui/api/profile/connections/{where}/credential", json={"sealed": box})
        assert r.status_code == 404 and r.json()["code"] == "not-found", where
        assert r.json()["detail"] == "No such connection."
    assert remove(c, "Conn", now()).status_code == 200
    r = c.post(f"/ui/api/profile/connections/{cid}/credential", json={"sealed": box})
    assert r.status_code == 404
