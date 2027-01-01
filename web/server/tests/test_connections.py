"""Profile › Connections and an account's sync (requirements S18.6, S18.7): a user's own
sign-ins kept by the connector, credentials sealed in the browser that MoolaKata can't open,
the account's Sync using the connector switch for its owner alone, and Remove."""

import pytest
from conftest import make_user, sign_in
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from edits import change, edit, make, remove, saved, share
from test_accounts import logged
from test_connector import FakeConnector, connection, pair_code

from moolakata import ids
from moolakata import words as msg
from moolakata.connector import sealed
from moolakata.ids import SYSTEM
from moolakata.links import keys
from moolakata.store.entities.accounts import Account


@pytest.fixture
def paired(server, admin, client):
    fake = FakeConnector(server, client)
    fake.sealing_private = X25519PrivateKey.generate()
    raw = fake.sealing_private.public_key().public_bytes_raw()
    r = fake.call("/connector/v2/pair", fake.pair_body(pair_code(admin), raw))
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


def test_a_sealed_box_is_the_protocols_construction_both_ways():
    """Protocol §4.3 (S18.7.1): the browser seals and the connector opens, each on its own, so
    the box is the construction written there, built here by hand: HKDF-SHA256 with the label
    `moolakata connector credential` and the Connection's id as salt, AES-256-GCM, the box the
    ephemeral key, the nonce and the ciphertext. What `seal` makes opens that way, and what is
    made that way `open_box` opens."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def aes_key(shared: bytes, cid: str) -> bytes:
        label = b"moolakata connector credential"
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=cid.encode(), info=label).derive(
            shared
        )

    key = X25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    raw = keys.unb64(sealed.seal(b'{"password": "pw"}', public, "Conn_1"))
    shared = key.exchange(X25519PublicKey.from_public_bytes(raw[:32]))
    opened = AESGCM(aes_key(shared, "Conn_1")).decrypt(raw[32:44], raw[44:], None)
    assert opened == b'{"password": "pw"}'

    once = X25519PrivateKey.generate()
    nonce = b"\x07" * 12
    shut = AESGCM(aes_key(once.exchange(key.public_key()), "Conn_1")).encrypt(
        nonce, b'{"password": "pw"}', None
    )
    box = keys.b64(once.public_key().public_bytes_raw() + nonce + shut)
    assert sealed.open_box(box, key, "Conn_1") == b'{"password": "pw"}'


def test_a_sealed_box_is_at_least_its_key_its_nonce_and_its_tag():
    """Protocol §4.3: a box is the ephemeral key (32), the nonce (12) and the ciphertext,
    which is at least its 16-byte tag, so a box of an empty credential is 60 bytes and still
    one; a byte less is none, refused before anything is tried."""
    key = X25519PrivateKey.generate()
    box = sealed.seal(b"", key.public_key().public_bytes_raw(), "Conn_1")
    raw = keys.unb64(box)
    assert len(raw) == 60
    assert sealed.looks_sealed(box) and sealed.open_box(box, key, "Conn_1") == b""
    short = keys.b64(raw[:59])
    assert not sealed.looks_sealed(short)
    with pytest.raises(ValueError):
        sealed.open_box(short, key, "Conn_1")


def test_anyone_can_see_whether_a_connector_is_paired(server, client, paired):
    """S18.4.5, S18.7.1: any user is shown the paired connector's fingerprint, its sealing key
    and its action key with the action key's signature over the sealing key, which the
    browser checks before it seals."""
    from moolakata.connector.manage import SEALING_LABEL

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    action = keys.raw_public(paired.key.public_key())
    sealing = paired.sealing_private.public_key().public_bytes_raw()
    assert c.get("/ui/api/connector").json() == {
        "paired": True,
        "confirmed": True,
        "locked": True,
        "fingerprint": keys.short(keys.fingerprint(action)),
        "sealingKey": keys.b64(sealing),
        "actionKey": keys.b64(action),
        "sealingSignature": keys.b64(paired.key.sign(SEALING_LABEL + sealing)),
    }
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
    out = paired.call("/connector/v2/report", {"locked": True, "connections": []}).json()
    assert out["connections"][0]["sealed"] is None
    out = paired.call("/connector/v2/report", {"locked": False, "connections": []}).json()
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
    r = paired.call(f"/connector/v2/connections/{cid}/credential/taken", taken)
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
    out = paired.call("/connector/v2/report", {"locked": False, "connections": []}).json()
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
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "account-owner-only"
    # Remove turns the sync off and the connector is told.
    r = remove(jane, "Conn", jane.get("/ui/api/profile/connections").json()["items"][0])
    assert r.status_code == 200, r.text
    assert jane.get(f"/ui/api/accounts/{aid}").json()["connectionId"] is None
    assert jane.get("/ui/api/profile/connections").json()["items"] == []
    out = paired.call("/connector/v2/report", {"locked": False, "connections": []}).json()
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
        ("syncAccount", "sync-account-missing", msg.text("sync-account-missing"))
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
        ("connectionId", "connection-not-own", msg.text("connection-not-own"))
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
    # No connector: nothing to seal to, shown locked and unconfirmed (S18.7.1).
    assert c.get("/ui/api/connector").json() == {
        "paired": False,
        "confirmed": False,
        "locked": True,
        "fingerprint": None,
        "sealingKey": None,
        "actionKey": None,
        "sealingSignature": None,
    }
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
    assert r.status_code == 409, r.text
    e = r.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (
        None,
        "connector-unpaired",
        msg.text("connector-unpaired"),
    )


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
            "settings-address-invalid",
            msg.text("settings-address-invalid"),
        ), url
    for url in ("https://OFX.cu.example:8443/ofx", " https://ofx.cu.example/ofx "):
        r = make(c, "Conn", driver="ofx-direct", label=f"CU {url}", settings={**base, "url": url})
        assert r.status_code == 200, (url, r.text)
        assert r.json()["host"] == "ofx.cu.example" and r.json()["address"] == url.strip()
    # A sign-in in the address is refused, made or changed: it goes in the credentials.
    words = msg.text("address-has-credentials")
    signed_in = ("https://jane:pw@ofx.cu.example/ofx", "https://jane@ofx.cu.example/ofx",
                 "https://:pw@ofx.cu.example/ofx", "https://@ofx.cu.example/ofx")  # fmt: skip
    for url in signed_in:
        r = make(c, "Conn", driver="ofx-direct", label="CU", settings={**base, "url": url})
        assert r.status_code == 422, url
        e = r.json()["errors"][0]
        assert (e["field"], e["code"], e["message"]) == (
            "settings.url",
            "address-has-credentials",
            words,
        )
    made = make(c, "Conn", driver="ofx-direct", label="CU 3", settings=base).json()
    r = change(c, "Conn", made, label="CU 3", settings={**base, "url": signed_in[0]})
    assert r.status_code == 422 and r.json()["errors"][0]["message"] == words
    mine = c.get("/ui/api/profile/connections").json()["items"]
    assert [x["address"] for x in mine if x["id"] == made["id"]] == [base["url"]]
    made = make(c, "Conn", driver="ofx-direct", label="CU", settings={**base, "days": 30}).json()
    out = paired.call("/connector/v2/report", {"locked": False, "connections": []}).json()
    (conn,) = [x for x in out["connections"] if x["id"] == made["id"]]
    assert conn["settings"]["days"] == 30
    other = make(c, "Conn", driver="ofx-direct", label="CU 2", settings=base).json()
    out = paired.call("/connector/v2/report", {"locked": False, "connections": []}).json()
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
        refused(r, "label", "label-invalid", msg.text("label-invalid"))
    long, blank = msg.text("settings-too-long"), msg.text("settings-required")
    for key, value, words in (("org", "x" * 501, long), ("bankId", "1" * 501, long),
                              ("bankId", 101000695, msg.text("settings-not-text")),
                              ("org", 7, blank),
                              ("org", "  ", blank)):  # fmt: skip
        r = make(c, "Conn", driver="ofx-direct", label="CU", settings={**base, key: value})
        code = {blank: "settings-required", long: "settings-too-long"}.get(
            words, "settings-not-text"
        )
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
    refused(r, "label", "connection-label-invalid", msg.text("connection-label-invalid"))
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
        assert r.status_code == 404 and r.json()["code"] == "connection-not-found", where
        assert r.json()["detail"] == msg.text("connection-not-found")
    assert remove(c, "Conn", now()).status_code == 200
    r = c.post(f"/ui/api/profile/connections/{cid}/credential", json={"sealed": box})
    assert r.status_code == 404


def test_a_setting_the_driver_doesnt_read_is_refused_at_it_in_the_words_the_form_shows(
    server, paired
):
    """R3.11 (#755): a setting the chosen driver doesn't read is refused at it, never kept
    unread: another driver's as not of the kind chosen, one no driver reads as not a field of
    the record, each in the words the form shows beside it."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    settings = {"appKey": "k", "url": "https://ofx.cu.example/ofx", "color": "red"}
    r = make(c, "Conn", driver="schwab", label="Schwab", settings=settings)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("settings.url", "field-not-of-kind", msg.text("field-not-of-kind")),
        ("settings.color", "input.field-unknown", msg.text("input.field-unknown")),
    ]


def test_an_ofx_connections_days_are_1_to_90_and_its_settings_refused_all_at_once(server, paired):
    """Protocol §6, S18.9.1: `days` is 1 to 90, both ends taken; each setting text up to 500
    characters, 500 taken; every setting refused is refused at its field in one answer (R3.7),
    the answer's own code and words the first refusal's."""
    from moolakata.errors import Problem
    from moolakata.ui.connections import _check_settings

    make_user(server, "jane")
    c = sign_in(server, "jane")
    base = {"url": "https://ofx.cu.example/ofx", "org": "CU", "fid": "1",
            "accountType": "CHECKING", "accountId": "4417"}  # fmt: skip
    for days in (1, 90, " 45 "):
        r = make(
            c, "Conn", driver="ofx-direct", label=f"CU {days}", settings={**base, "days": days}
        )
        assert r.status_code == 200, r.text
        assert r.json()["settings"]["days"] == int(days)
    longest = {**base, "org": "x" * 500, "bankId": "1" * 500}
    r = make(c, "Conn", driver="ofx-direct", label="CU long", settings=longest)
    assert r.status_code == 200, r.text
    assert (r.json()["settings"]["org"], r.json()["settings"]["bankId"]) == ("x" * 500, "1" * 500)
    wrong = {"url": "http://ofx.cu.example/ofx", "fid": "1" * 501, "accountType": "CHECKING",
             "accountId": "x" * 501, "bankId": 7, "days": 0}  # fmt: skip
    r = make(c, "Conn", driver="ofx-direct", label="CU", settings=wrong)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("settings.url", "settings-address-invalid", msg.text("settings-address-invalid")),
        ("settings.org", "settings-required", msg.text("settings-required")),
        ("settings.fid", "settings-too-long", msg.text("settings-too-long")),
        ("settings.accountId", "settings-too-long", msg.text("settings-too-long")),
        ("settings.bankId", "settings-not-text", msg.text("settings-not-text")),
        ("settings.days", "settings-out-of-range", msg.text("settings-out-of-range")),
    ]
    # The save reads the refusals; the problem's own code and words are the first one's, for a
    # caller that reads those (as `errors.refuse_all` makes them).
    for settings, first in ((wrong, ("settings-address-invalid",
     msg.text("settings-address-invalid"))),
                            ({**base, "org": None}, ("settings-required",
                             msg.text("settings-required")))):  # fmt: skip
        with pytest.raises(Problem) as e:
            _check_settings("ofx-direct", settings)
        assert (e.value.status, e.value.code, e.value.detail) == (422, *first)


def test_a_blank_number_of_days_is_refused_not_read_as_the_default(server, paired):
    """R3.11: a blank is refused, never taken to mean the default; `days` not given at all is
    the connector's 45 (protocol §6)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    base = {"url": "https://ofx.cu.example/ofx", "org": "CU", "fid": "1",
            "accountType": "CHECKING", "accountId": "4417"}  # fmt: skip
    r = make(c, "Conn", driver="ofx-direct", label="CU", settings={**base, "days": ""})
    assert [(e["field"], e["code"], e["message"]) for e in r.json().get("errors", [])] == [
        ("settings.days", "settings-out-of-range", msg.text("settings-out-of-range"))
    ]


def test_a_connection_is_its_callers_own_only_while_it_is_live(server, paired):
    """S18.6: a user changes, seals to or removes only a Connection of their own that isn't
    deleted (a removed one is deleted with it, ck_Connection_removed). The routes read in the
    caller's own scope, which hides another's (schema.md §7, per-user); the check holds by
    itself in a session that doesn't."""
    from moolakata.store.entities.connector import Connection
    from moolakata.store.entities.users import User
    from moolakata.ui.connections import _mine
    from moolakata.ui.deps import Caller

    jane, john = make_user(server, "jane").id, make_user(server, "john").id
    cid = connection(server, jane)

    def mine(who: str) -> bool:
        from moolakata.errors import Problem

        with server.db.tx(unscoped="test") as s:
            try:
                return _mine(s, Caller(s.get(User, who), None, False), cid).id == cid
            except Problem as e:
                assert (e.status, e.code, e.detail) == (
                    404,
                    "connection-not-found",
                    msg.text("connection-not-found"),
                )
                return False

    def setting(state: str, deleted: bool = False) -> None:
        with server.db.tx(unscoped="test") as s:
            row = s.get(Connection, cid)
            row.state = state
            if deleted:
                row.mark_deleted(jane)

    assert (mine(jane), mine(john)) == (True, False)
    # Deleted, whatever its state: refused.
    setting("new", deleted=True)
    assert mine(jane) is False


def test_a_connection_is_made_with_a_known_driver_a_name_of_1_to_60_letters_and_recorded(
    server, paired
):
    """S18.6, R3.7: a Connection's driver is Schwab or OFX Direct Connect and its name, trimmed,
    1 to 60 letters, both ends taken, and one name once among its owner's; each refusal at its
    field in its words. Making one is recorded in Activity (S10.8), naming its driver and name."""
    import json

    from moolakata.store.entities.core import Activity

    jane = make_user(server, "jane").id
    c = sign_in(server, "jane")
    schwab = {"appKey": "k1"}

    def refused(r, field: str, code: str, words: str) -> None:
        assert r.status_code == 422, r.text
        e = r.json()["errors"][0]
        assert (e["field"], e["code"], e["message"]) == (field, code, words)

    r = make(c, "Conn", driver="plaid", label="Plaid", settings=schwab)
    refused(r, "driver", "driver-invalid", msg.text("driver-invalid"))
    made = make(c, "Conn", driver="schwab", label=" J ", settings=schwab)
    assert made.status_code == 200, made.text
    assert made.json()["label"] == "J"
    longest = make(c, "Conn", driver="schwab", label="x" * 60, settings=schwab)
    assert longest.status_code == 200, longest.text
    r = make(c, "Conn", driver="schwab", label="J", settings=schwab)
    refused(r, "label", "label-taken", msg.text("label-taken"))
    cid = made.json()["id"]
    with server.db.read(unscoped="test") as s:
        (entry,) = s.query(Activity).filter_by(subjectId=cid).all()
        assert (entry.kind, entry.actorId, entry.subjectKind, entry.ownerId) == (
            "connection.created",
            jane,
            "connection",
            jane,
        )
        assert json.loads(entry.detail) == {"driver": "schwab", "label": "J"}


def test_a_connections_name_is_taken_only_by_its_owners_live_connection(server, paired):
    """S18.6: a name is refused only while a live Connection of the same owner holds it;
    another user's of that name, or a deleted one, leaves it free."""
    from moolakata.store.entities.connector import Connection

    jane, john = make_user(server, "jane").id, make_user(server, "john").id
    c = sign_in(server, "jane")
    schwab = {"appKey": "k1"}
    connection(server, john, label="Shared name")
    connection(server, jane, label="Live")
    gone = connection(server, jane, label="Deleted")
    # Deleted but not removed (Remove does both): the deletion alone frees the name.
    with server.db.tx(unscoped="test") as s:
        s.get(Connection, gone).mark_deleted(jane)
    for label in ("Shared name", "Deleted"):
        r = make(c, "Conn", driver="schwab", label=label, settings=schwab)
        assert r.status_code == 200, (label, r.text)
    r = make(c, "Conn", driver="schwab", label="Live", settings=schwab)
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "label-taken", r.text


def test_a_removed_connection_is_named_by_no_account(server, paired):
    """S18.6.2, S18.6.4: a removed Connection, deleted with it as Remove does, is no longer its
    owner's to sync an account with."""
    from moolakata.store.entities.connector import Connection

    jane = make_user(server, "jane").id
    c = sign_in(server, "jane")
    gone = connection(server, jane, label="Removed")
    with server.db.tx(unscoped="test") as s:
        s.get(Connection, gone).state = "removed"
        s.get(Connection, gone).mark_deleted(jane)
    aid = account(server, jane)
    r = edit(c, "Acct", f"/ui/api/accounts/{aid}", connectionId=gone, syncAccount="Checking")
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("connectionId", "connection-not-own", msg.text("connection-not-own"))
    ]


def test_a_connection_named_as_one_an_unpair_ended_can_be_made(server, admin, client, paired):
    """S18.4.4, S18.6: Unpair stops every Connection, which then is listed nowhere; once a
    connector is paired again, its owner makes a Connection of the same name as one it ended,
    never refused as a record that doesn't exist."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    schwab = {"appKey": "k1"}
    assert make(c, "Conn", driver="schwab", label="Mine", settings=schwab).status_code == 200
    assert admin.post("/ui/api/settings/connector/unpair").status_code == 200
    assert FakeConnector(server, client).pair(pair_code(admin)).status_code == 200
    r = make(c, "Conn", driver="schwab", label="Mine", settings=schwab)
    assert r.status_code == 200, r.text


def test_a_connections_change_keeps_its_driver_and_settings_and_records_the_fields_it_changed(
    server, paired
):
    """S18.6, R3.7: a Connection keeps its driver; its name, trimmed, is 1 to 60 letters, both
    ends taken, each refusal at its field in its words; a change that leaves its settings out
    keeps them as they are. Only a changed address asks for the password again (S13.7.2). Each
    change is recorded in Activity (S10.8), naming the fields it changed, and none when nothing
    did."""
    import json

    from conftest import stale

    from moolakata.store.entities.core import Activity

    jane = make_user(server, "jane").id
    c = sign_in(server, "jane")
    schwab = {"appKey": "k1"}
    ofx = {"url": "https://ofx.cu.example/ofx", "org": "CU", "fid": "1",
           "accountType": "CHECKING", "accountId": "4417"}  # fmt: skip

    def refused(r, field: str, code: str, words: str) -> None:
        assert r.status_code == 422, r.text
        e = r.json()["errors"][0]
        assert (e["field"], e["code"], e["message"]) == (field, code, words)

    made = make(c, "Conn", driver="schwab", label="Schwab", settings=schwab).json()
    cid = made["id"]
    r = change(c, "Conn", made, driver="ofx-direct", settings=ofx)
    refused(r, "driver", "driver-fixed", msg.text("driver-fixed"))
    r = change(c, "Conn", made, label="x" * 61)
    refused(r, "label", "connection-label-invalid", msg.text("connection-label-invalid"))
    # The name alone, its settings left out: they stay as they were.
    made = saved(change(c, "Conn", made, label=" J "))
    assert (made["label"], made["settings"]) == ("J", schwab)
    made = saved(change(c, "Conn", made, label="x" * 60))
    made = saved(change(c, "Conn", made, settings={"appKey": "k2"}))
    made = saved(change(c, "Conn", made, label="Schwab", settings={"appKey": "k3"}))
    assert (made["label"], made["settings"]) == ("Schwab", {"appKey": "k3"})
    with server.db.read(unscoped="test") as s:
        entries = s.query(Activity).filter_by(subjectId=cid, kind="connection.updated").all()
        got = sorted(
            (e.actorId, e.subjectKind, e.ownerId, json.loads(e.detail)["fields"]) for e in entries
        )
    assert got == sorted(
        (jane, "connection", jane, fields)
        for fields in (["label"], ["label"], ["settings"], ["label", "settings"])
    )
    # An OFX Connection's name or other settings change without the password again; only its
    # address asks for it.
    bank = make(c, "Conn", driver="ofx-direct", label="CU", settings=ofx).json()
    stale(server)
    bank = saved(change(c, "Conn", bank, label="CU checking"))
    bank = saved(change(c, "Conn", bank, settings={**ofx, "org": "CU2"}))
    assert (bank["label"], bank["settings"]["org"]) == ("CU checking", "CU2")
    r = change(c, "Conn", bank, settings={**ofx, "url": "https://ofx2.cu.example/ofx"})
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required", r.text


def test_a_removed_connection_ends_then_its_credential_and_its_accounts_sync_gone_and_recorded(
    server, paired
):
    """S18.6.4: Remove ends a Connection then, by its owner: its sealed credential gone, its
    accounts' sync off with no institution account named, and it is recorded in Activity
    (S10.8) for its owner, naming it."""
    import datetime as dt
    import json

    from moolakata import clock
    from moolakata.store.entities.connector import Connection
    from moolakata.store.entities.core import Activity

    jane = make_user(server, "jane").id
    c = sign_in(server, "jane")
    cid = connection(server, jane, label="Schwab login")
    aid = account(server, jane)
    saved(edit(c, "Acct", f"/ui/api/accounts/{aid}", connectionId=cid, syncAccount="Checking"))
    (row,) = c.get("/ui/api/profile/connections").json()["items"]
    at = dt.datetime(2026, 10, 15, 12, 0, tzinfo=dt.UTC)
    clock.fix(at)
    try:
        assert remove(c, "Conn", row).status_code == 200
    finally:
        clock.fix(None)
    with server.db.read(unscoped="test") as s:
        gone = s.get(Connection, cid)
        assert (gone.state, gone.removedAt, gone.deletedById) == ("removed", at, jane)
        assert (gone.sealedCredential, gone.sealedAt) == (None, None)
        a = s.get(Account, aid)
        assert (a.connectionId, a.syncAccount) == (None, None)
        entries = s.query(Activity).filter_by(kind="connection.removed").all()
        got = [(e.actorId, e.subjectKind, e.subjectId, e.ownerId, json.loads(e.detail))
               for e in entries]  # fmt: skip
    assert got == [(jane, "connection", cid, jane, {"label": "Schwab login"})]


def test_a_connections_sign_in_host_is_its_sign_in_addresss_and_none_without_one(server, paired):
    """S18.7.1: the owner is shown the host of the page the connector asks them to sign in at,
    beside the address, so they see where it goes; none while there is no such page."""
    jane = make_user(server, "jane").id
    c = sign_in(server, "jane")
    cid = connection(server, jane)

    def shown() -> tuple:
        (row,) = c.get("/ui/api/profile/connections").json()["items"]
        return row["signInAddress"], row["signInHost"]

    assert shown() == (None, None)
    page = "https://api.schwabapi.com/v1/oauth/authorize?client_id=KEY&state=s"
    r = paired.call(f"/connector/v2/connections/{cid}/sign-in", {"address": page})
    assert r.status_code == 200, r.text
    assert shown() == (page, "api.schwabapi.com")
