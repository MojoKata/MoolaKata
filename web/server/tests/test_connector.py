"""The MoolaKata Connector's side on the server (requirements S18.4–S18.8,
docs/connector/protocol.md): pairing from a one-time code, signed calls and signed answers,
reports and what they are answered with, sealed credentials, file posts through the import,
Settings › Connector, the address ranges of Settings › Network, and the alerts."""

import datetime as dt
import hashlib
import json
import time

import pytest
from conftest import ADMIN_PW, NUDGES, ORIGIN, make_user, new_client, sign_in, stale
from edits import save_settings
from kept_words import told
from sqlalchemy import select

from moolakata import alerts, clock, exactjson, ids, said, settings, tandem
from moolakata import words as msg
from moolakata.connector import manage
from moolakata.ids import SYSTEM
from moolakata.links import keys, signing
from moolakata.links.signing import Ed25519PrivateKey
from moolakata.store.entities.accounts import Account, Import, Transaction
from moolakata.store.entities.connector import Connection, Connector
from moolakata.store.entities.core import Activity

# A Connection's state as a report names it (protocol §4.2): the connector's code and values.
WEEKLY = {"messageCode": "schwab-sign-in-expired", "messageValues": {}}
STATEMENTS = {"messageCode": "connection.statements", "messageValues": {"n": 2}}

OFX = b"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS><DTSERVER>20261001
<LANGUAGE>ENG</SONRS></SIGNONMSGSRSV1><BANKMSGSRSV1><STMTTRNRS><TRNUID>1<STATUS><CODE>0
<SEVERITY>INFO</STATUS><STMTRS><CURDEF>USD<BANKACCTFROM><BANKID>101000695<ACCTID>4417
<ACCTTYPE>CHECKING</BANKACCTFROM><BANKTRANLIST><DTSTART>20260901<DTEND>20260930
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260912<TRNAMT>-42.37<FITID>f1<NAME>SHELL</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260915<TRNAMT>2500.00<FITID>f2<NAME>PAYROLL</STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>3457.63<DTASOF>20260930</LEDGERBAL></STMTRS></STMTTRNRS>
</BANKMSGSRSV1></OFX>
"""


class FakeConnector:
    """A connector as the protocol describes it: its action key and its status key, signed
    calls to the server's app, and answers checked against the server's link key."""

    def __init__(self, server, client):
        self.key = Ed25519PrivateKey.generate()  # the action key
        self.status = Ed25519PrivateKey.generate()
        self.sealing = Ed25519PrivateKey.generate()  # any 32 raw bytes serve as a sealing key
        self.client = client
        with server.db.tx(unscoped="test") as s:
            self.server_key = keys.public_of(s, server.keys.secrets)
        self.fp = keys.fingerprint(self.server_key)

    def call(
        self,
        path: str,
        data: dict | None = None,
        *,
        raw: bytes | None = None,
        headers=None,
        status: bool = False,
    ):
        """Signed with the action key, or with `status` the status key."""
        key = self.status if status else self.key
        body = raw if raw is not None else exactjson.dumps(data or {}).encode()
        signed = signing.sign_request(key, "POST", path, body, self.fp, scheme=signing.CONN)
        h = {
            **signed.headers,
            "Content-Type": "application/json",
            "MK-Version": tandem.ours(),
            "MK-Conn-Body-SHA256": signed.body_hash,
            **(headers or {}),
        }
        r = self.client.post(path, content=body, headers=h)
        # The answer names the key that called and this call (protocol §3.3).
        me = keys.fingerprint(keys.raw_public(key.public_key()))
        asked = signing.Asked(signed.nonce, me, signed.body_hash)
        signing.verify_answer(
            self.server_key, r.status_code, r.content, asked, r.headers, scheme=signing.CONN
        )
        return r

    def pair_body(self, code: str, sealing: bytes = b"\x11" * 32, signed: bool = True) -> dict:
        """The pairing call's body (protocol §4.1): the sealing and status keys signed by the
        action key, and the action key by the status key."""
        from moolakata.connector.manage import ACTION_LABEL, SEALING_LABEL, STATUS_LABEL

        action = keys.raw_public(self.key.public_key())
        status = keys.raw_public(self.status.public_key())
        signature = self.key.sign(SEALING_LABEL + sealing) if signed else b"\x00" * 64
        return {
            "code": code,
            "sealingKey": keys.b64(sealing),
            "sealingSignature": keys.b64(signature),
            "statusKey": keys.b64(status),
            "statusSignature": keys.b64(self.key.sign(STATUS_LABEL + status)),
            "actionSignature": keys.b64(self.status.sign(ACTION_LABEL + action)),
            "version": "0.1.0-test",
        }

    def pair(self, code: str, signed: bool = True):
        return self.call("/connector/pair", self.pair_body(code, signed=signed))


@pytest.fixture
def admin(server, admin_client):
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", ORIGIN, SYSTEM)
    return admin_client


def pair_code(admin) -> str:
    r = admin.post("/ui/api/settings/connector/pairings")
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["code"].startswith("mkp1.") and "moolakata-connector pair mkp1." in out["command"]
    return out["code"]


@pytest.fixture
def paired(server, admin, client):
    fake = FakeConnector(server, client)
    r = fake.pair(pair_code(admin))
    assert r.status_code == 200, r.text
    # The admin compared the fingerprints (S18.4.3): only then are credentials and files taken.
    assert admin.post("/ui/api/settings/connector/confirm").status_code == 200
    return fake


def test_a_connector_reporting_from_a_new_address_is_alerted_until_accepted(
    server, paired, admin, client
):
    """S18.2.4.4: the first address its reports come from is known; a change alerts admins,
    who accept it (the connector moved) or unpair (its host was lost)."""
    from conftest import ORIGIN
    from fastapi.testclient import TestClient

    from moolakata import alerts

    paired.call("/connector/report", {"locked": False, "connections": []})
    view = admin.get("/ui/api/settings/connector").json()
    assert view["lastAddress"] == "127.0.0.1" and view["knownAddress"] == "127.0.0.1"
    moved = FakeConnector(server, TestClient(client.app, base_url=ORIGIN, client=("10.9.9.9", 1)))
    moved.key, moved.fp = paired.key, paired.fp
    assert moved.call("/connector/report", {"locked": False, "connections": []}).status_code == 200
    view = admin.get("/ui/api/settings/connector").json()
    assert view["lastAddress"] == "10.9.9.9" and view["knownAddress"] == "127.0.0.1"
    alerts.evaluate(server)
    kinds_open = [a["kind"] for a in admin.get("/ui/api/alerts").json()["open"]]
    assert "connector-moved" in kinds_open
    # Accepting it needs the password again (S13.7.2).
    stale(server)
    r = admin.post("/ui/api/settings/connector/accept-address")
    assert r.status_code == 403 and r.json()["code"] == "reauth-required"
    assert admin.post("/ui/api/session/reauth", json={"password": ADMIN_PW}).status_code == 204
    assert admin.post("/ui/api/settings/connector/accept-address").status_code == 200
    view = admin.get("/ui/api/settings/connector").json()
    assert view["knownAddress"] == "10.9.9.9"
    alerts.evaluate(server)
    kinds_open = [a["kind"] for a in admin.get("/ui/api/alerts").json()["open"]]
    assert "connector-moved" not in kinds_open
    assert "connector.address-changed" in [a.kind for a in activity_rows(server)]


def test_an_unconfirmed_pairing_gets_no_credential_and_posts_no_file(server, admin, client):
    """S18.4.3: paired but not confirmed, the connector reports and is answered, but a sealed
    credential is withheld, a file is refused, and no sign-in can be sealed for it."""
    fake = FakeConnector(server, client)
    assert fake.pair(pair_code(admin)).status_code == 200
    view = admin.get("/ui/api/settings/connector").json()
    assert view["state"] == "paired" and view["confirmedAt"] is None
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid)
    out = fake.call("/connector/report", {"locked": False, "connections": []}).json()
    assert out["connections"][0]["sealed"] is None
    r = fake.call(
        f"/connector/accounts/{aid}/files",
        raw=b"--x\r\n",
        headers={"Content-Type": "multipart/form-data; boundary=x"},
    )
    assert r.status_code == 403 and r.json()["code"] == "not-confirmed"
    c = sign_in(server, "jane")
    assert c.get("/ui/api/connector").json()["confirmed"] is False
    r = c.post(f"/ui/api/profile/connections/{cid}/credential", json={"sealed": "x" * 100})
    assert r.status_code == 409 and r.json()["code"] == "pairing-unconfirmed"
    assert admin.post("/ui/api/settings/connector/confirm").status_code == 200
    view = admin.get("/ui/api/settings/connector").json()
    assert view["confirmedAt"] and view["confirmedBy"]
    out = fake.call("/connector/report", {"locked": False, "connections": []}).json()
    assert out["connections"][0]["sealed"]["ciphertext"] == "c2VhbGVk"
    assert "connector.confirmed" in [a.kind for a in activity_rows(server)]


def test_a_report_names_its_page_and_the_answer_says_whether_confirmed(server, admin, client):
    """S18.11.1, S18.11.3: the connector's page, from its reports, for Settings › Connector to
    link to (an https host and port, nothing else); the answer says whether an admin confirmed
    the pairing, which its page shows."""
    fake = FakeConnector(server, client)
    assert fake.pair(pair_code(admin)).status_code == 200

    def report(**extra) -> dict:
        r = fake.call("/connector/report", {"locked": True, "connections": [], **extra})
        assert r.status_code == 200, r.text
        return r.json()

    page = "https://connector.doe.home:37374"
    assert report(page=page)["confirmed"] is False
    assert admin.get("/ui/api/settings/connector").json()["page"] == page
    for bad in (
        "http://connector.lan:37374",
        "https://u:p@connector.lan",
        "https://u@connector.lan",
        f"https://{'c' * 287}:37374",  # 301 characters
        "https://connector.lan/somewhere",
        "https://connector.lan:37374/?next=x",
        "https://connector.lan:port",
        "javascript:alert(1)",
        "https://",
        7,
    ):
        report(page=bad)
        assert admin.get("/ui/api/settings/connector").json()["page"] is None, bad
    # Its root path is the page too, and an address of up to 300 characters is read.
    for good, shown in ((page + "/", page), (f"https://{'c' * 286}:37374",) * 2):
        report(page=good)
        assert admin.get("/ui/api/settings/connector").json()["page"] == shown, good
    assert admin.post("/ui/api/settings/connector/confirm").status_code == 200
    assert report(page=page)["confirmed"] is True
    report()  # a connector that names no page any more
    assert admin.get("/ui/api/settings/connector").json()["page"] is None


def test_pairing_takes_the_code_once_and_records_the_keys(server, admin, client):
    fake = FakeConnector(server, client)
    hello = client.get("/connector/hello").json()
    assert hello["fingerprint"] == fake.fp
    assert set(hello) == {"fingerprint", "key"}, "unsigned: no release named (S13.6)"
    code = pair_code(admin)
    view = admin.get("/ui/api/settings/connector").json()
    assert view["state"] == "pairing" and view["codeExpiresAt"]
    r = fake.pair(code)
    out = r.json()
    assert out["fingerprint"] == fake.fp
    assert out["connectorFingerprint"] == keys.fingerprint(keys.raw_public(fake.key.public_key()))
    view = admin.get("/ui/api/settings/connector").json()
    assert view["state"] == "paired" and view["locked"] is True
    assert view["fingerprint"] == keys.short(out["connectorFingerprint"])
    assert view["sealingKey"] == keys.b64(b"\x11" * 32)
    assert (view["connectorVersion"], view["versionOther"]) == (tandem.ours(), None)
    # The code worked once.
    again = FakeConnector(server, client).pair(code)
    assert again.status_code == 403 and again.json()["code"] == "code-used"
    with server.db.read(unscoped="test") as s:
        row = manage.paired(s)
        assert row.codeHash is None and row.actionKey == keys.b64(
            keys.raw_public(fake.key.public_key())
        )
        assert row.statusKey == keys.b64(keys.raw_public(fake.status.public_key()))


def test_a_pairing_whose_keys_dont_sign_each_other_is_refused(server, admin, client):
    """S18.4.2: the action key signs the status key and the status key the action key, so both
    are one connector's; a status key that is the action key itself is refused too."""
    fake = FakeConnector(server, client)
    code = pair_code(admin)
    body = fake.pair_body(code)
    for broken in (
        {"actionSignature": body["statusSignature"]},
        {"statusSignature": keys.b64(b"\x00" * 64)},
        {"statusKey": keys.b64(keys.raw_public(fake.key.public_key()))},
    ):
        r = fake.call("/connector/pair", {**body, **broken})
        assert r.status_code == 403 and r.json()["code"] == "keys-unsigned", broken
        assert r.json()["message"] == msg.text("keys-unsigned")
    assert fake.call("/connector/pair", body).status_code == 200


def test_a_pairing_records_its_keys_and_when_for_admins_and_answers_with_this_server(
    server, admin, client, frozen_clock
):
    """S18.4.2, protocol §4.1: a pairing keeps the connector's keys and the sealing key's
    signature, which browsers check before they seal (S18.4.5); when it paired, which counts as
    its first report (S18.5.2), and its version and protocol. It is recorded for admins, by the
    admin who made the code, with the connector's fingerprint. The answer names this server's
    fingerprint, the connector's and this server's name. Nothing was paired before, so nothing
    is replaced."""
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "serverName", "Home books", SYSTEM)
    by = _admin_id(server)
    fake = FakeConnector(server, client)
    body = fake.pair_body(pair_code(admin))
    r = fake.call("/connector/pair", body)
    assert r.status_code == 200, r.text
    action = keys.raw_public(fake.key.public_key())
    assert r.json() == {
        "fingerprint": fake.fp,
        "connectorFingerprint": keys.fingerprint(action),
        "serverName": "Home books",
    }
    with server.db.read(unscoped="test") as s:
        (row,) = s.query(Connector).all()
        assert (row.state, row.pairedById) == ("paired", by)
        assert (row.sealingKey, row.sealingSignature) == (
            body["sealingKey"],
            body["sealingSignature"],
        )
        assert (row.pairedAt, row.lastReportAt) == (clock.now(), clock.now())
        assert row.connectorVersion == tandem.ours()
        assert (row.codeHash, row.codeExpiresAt, row.endedAt, row.endedById) == (None,) * 4
    recorded = [
        (a.kind, a.actorId, a.forAdmins, json.loads(a.detail))
        for a in activity_rows(server)
        if a.kind.startswith("connector.") and a.kind != "connector.pairing"
    ]
    fp = keys.short(keys.fingerprint(action))
    assert recorded == [("connector.paired", by, True, {"fingerprint": fp})]


def test_a_pairing_code_pairs_only_by_its_own_secret_while_its_pairing_is_live(
    server, admin, client
):
    """Protocol §4.1: only the secret's hash is kept, so a code pairs only the pairing whose
    hash its secret matches; a code naming another secret, or a deleted pairing's code
    (schema.md §4: a deleted record is gone), is refused as one that can't be used. The lookup
    is unscoped, so it leaves the deleted pairing out itself."""
    fake = FakeConnector(server, client)
    code = pair_code(admin)
    c = manage.decode_code(code)
    other = manage.encode_code(c["a"], c["f"], c["c"] + "x")
    r = fake.call("/connector/pair", fake.pair_body(other))
    assert r.status_code == 403 and r.json()["code"] == "code-used"
    assert r.json()["message"] == msg.text("code-used")
    with server.db.tx(unscoped="test") as s:
        (waiting,) = s.query(Connector).filter_by(state="pairing").all()
        waiting.mark_deleted(SYSTEM)
    r = fake.pair(code)
    assert r.status_code == 403 and r.json()["code"] == "code-used"
    with server.db.read(unscoped="test") as s:
        assert s.query(Connector).filter_by(state="paired").count() == 0


def test_a_pairing_code_is_refused_from_its_expiry_on(server, admin, client, frozen_clock):
    """Protocol §4.1: a code is good for 24 hours; from the instant it expires it is refused,
    as a link code, a sign-in link and an invitation are. Called directly, so the clock stands
    still between the expiry set and the pairing."""
    row, code = manage.pair_code(server, _admin_id(server))
    with server.db.tx(unscoped="test") as s:
        s.get(Connector, row.id).codeExpiresAt = clock.now()
    fake = FakeConnector(server, client)
    action = keys.raw_public(fake.key.public_key())
    out = manage.answer_pair(server, action, fake.pair_body(code), None)
    assert out == {"error": "code-used"}


def test_a_replacement_ends_the_live_paired_connector_and_not_a_deleted_one(
    server, admin, client, paired
):
    """S18.4.3: a new pairing replaces the connector paired before; a deleted one is gone
    (schema.md §4), so it is left as it was. The lookup is unscoped, so it leaves the deleted
    connector out itself."""
    with server.db.tx(unscoped="test") as s:
        gone = manage.paired(s)
        gone.mark_deleted(SYSTEM)
        gone_id = gone.id
    assert FakeConnector(server, client).pair(pair_code(admin)).status_code == 200
    with server.db.read(unscoped="test") as s:
        row = s.get(Connector, gone_id)
        assert (row.state, row.endedAt, row.endedById) == ("paired", None, None)
    assert not [a for a in activity_rows(server) if a.kind == "connector.replaced"]


def test_the_status_key_says_only_that_the_connector_is_locked(server, paired, admin):
    """S18.4.2, S18.2.4.4: the status key, kept outside the vault, reports *locked*
    and is answered with nothing about a Connection; its report sets no page, state or
    sign-in address; every other call but `unpaired` is refused under it."""
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        row = manage.paired(s)
        c = Connection(id=ids.new_id("Conn"), ownerId=jane.id, connectorId=row.id,
                       driver="schwab", label="Jane's Schwab", state="new",
                       settings='{"appKey": "k"}', sealedCredential="c2VhbGVk",
                       sealedAt=clock.now())  # fmt: skip
        s.add(c)
        cid = c.id
    out = paired.call("/connector/report", {"locked": False, "page": "https://c.lan:37374"})
    assert out.json()["connections"][0]["sealed"]["ciphertext"] == "c2VhbGVk"
    lying = {
        "locked": False,
        "page": "https://evil.example:37374",
        "connections": [{"id": cid, "state": "ok", **STATEMENTS, "signInAddress":
                         "https://api.schwabapi.com/v1/oauth/authorize?x=1"}],
    }  # fmt: skip
    r = paired.call("/connector/report", lying, status=True)
    assert r.status_code == 200
    answer = r.json()
    assert answer["ok"] is True and "connections" not in answer and "removed" not in answer
    assert "Jane" not in r.text and "appKey" not in r.text
    view = admin.get("/ui/api/settings/connector").json()
    assert view["locked"] is True and view["page"] == "https://c.lan:37374"
    with server.db.read(unscoped="test") as s:
        c = s.get(Connection, cid)
        assert c.state == "new" and c.messageCode is None and c.signInAddress is None
    for path, body in (
        (f"/connector/connections/{cid}/credential/taken", {}),
        (f"/connector/connections/{cid}/sign-in",
         {"address": "https://api.schwabapi.com/v1/oauth/authorize"}),
        ("/connector/accounts/Acct_x/files", {}),
    ):  # fmt: skip
        r = paired.call(path, body, status=True)
        assert r.status_code == 403 and r.json()["code"] == "call-action-key-needed", path
    with server.db.read(unscoped="test") as s:
        assert s.get(Connection, cid).sealedCredential == "c2VhbGVk"
    # `unpaired` is the status key's too: a connector reset for lost words has only it.
    r = paired.call("/connector/unpaired", {}, status=True)
    assert r.status_code == 200
    with server.db.read(unscoped="test") as s:
        assert manage.paired(s) is None
        # The connector's own unpair acts as the admin who paired it (S10.1.10.2).
        (row,) = s.scalars(select(Connector).where(Connector.state == "ended"))
        (entry,) = s.scalars(
            select(Activity).where(Activity.kind == "connector.unpaired-by-connector")
        )
        assert (row.endedById, entry.actorId, entry.via) == (
            row.pairedById,
            row.pairedById,
            "the connector",
        )


def test_no_pairing_code_while_this_servers_own_certificate_cant_be_read(
    server, admin, monkeypatch
):
    """S18.4.1: a pairing code carries this server's certificate key when the certificate is
    its own, so none is made while that certificate can't be read, and the dialog says why."""
    from moolakata import certs

    def unread(guard, address):
        raise certs.Unread

    monkeypatch.setattr(certs, "_probe", unread)
    monkeypatch.setattr(certs, "_cached", {})
    r = admin.post("/ui/api/settings/connector/pairings")
    assert r.status_code == 422 and r.json()["code"] == "certificate-unread"
    assert r.json()["detail"] == (
        "This server cannot read its own certificate at the address the connector reaches it at: "
        "check that address in Settings › Connector."
    )
    with server.db.read(unscoped="test") as s:
        assert manage.current(s) is None


def test_a_pairing_codes_pin_is_read_at_the_connector_address_it_carries(
    server, admin, client, monkeypatch
):
    """S18.4.1: the connector connects to the address the code carries, never the link
    address, so the certificate it pins is the one read there; a report's answer announces
    that one too (connector/protocol.md §1.2). The guard lets both addresses be read (S13.5)."""
    from moolakata import certs
    from moolakata.ui.prices import apply_egress

    at_link, at_connector = "aa" * 32, "bb" * 32
    served = {"https://link.test": at_link, "https://money.lan:37373": at_connector}
    monkeypatch.setattr(certs, "_probe", lambda guard, address: served[address])
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "linkAddress", "https://link.test", SYSTEM)
        settings.put(s, "connectorAddress", "https://money.lan:37373", SYSTEM)
    apply_egress(server)
    assert {"link.test", "money.lan"} <= server.guard.snapshot()[0]
    code = pair_code(admin)
    assert manage.decode_code(code)["a"] == "https://money.lan:37373"
    assert manage.decode_code(code)["t"] == at_connector
    fake = FakeConnector(server, client)
    assert fake.pair(code).status_code == 200
    r = fake.call("/connector/report", {"locked": True, "connections": []})
    assert r.status_code == 200 and r.json()["certificate"] == at_connector


def test_a_pairing_code_needs_the_address_and_expires(server, admin_client, admin, client):
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", None, SYSTEM)
    r = admin.post("/ui/api/settings/connector/pairings")
    assert r.status_code == 422 and r.json()["code"] == "link-address-unset"
    assert r.json()["detail"] == (
        "Set the address the connector reaches this server at (Settings › Connector), or the "
        "public URL, first."
    )
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", ORIGIN, SYSTEM)
    code = pair_code(admin)
    clock.fix(dt.datetime.now(dt.UTC) + dt.timedelta(hours=25))
    try:
        r = FakeConnector(server, client).pair(code)
    finally:
        clock.fix(None)
    assert r.status_code == 403 and r.json()["code"] == "code-used"


def test_a_pairing_code_is_compact_json_carrying_t_only_for_its_own_certificate():
    """S18.4.1, connector/protocol.md §4.1: a pairing code is `mkp1.` and unpadded base64url
    of the address, fingerprint and secret as JSON without spaces, as a link code is, so it is
    as short to carry as it can be; `t`, the certificate key's fingerprint, only when the
    certificate is MoolaKata's own."""
    fp, cert = "ab" * 32, "cd" * 32
    body = f'{{"a":"https://money.lan","f":"{fp}","c":"s3cret"'
    assert manage.encode_code("https://money.lan", fp, "s3cret") == "mkp1." + keys.b64(
        (body + "}").encode()
    )
    assert manage.encode_code("https://money.lan", fp, "s3cret", cert) == "mkp1." + keys.b64(
        (body + f',"t":"{cert}"}}').encode()
    )


def test_a_replacement_code_shows_beside_the_paired_connector_while_it_can_be_used(
    server, admin, paired, frozen_clock
):
    """S18.4.1, S16.18 (#707): Pair Replacement makes a code while a connector is paired;
    Settings › Connector still shows the paired connector, its fingerprint and Connections,
    with the replacement code's expiry beside it while the code can be used."""
    before = admin.get("/ui/api/settings/connector").json()
    pair_code(admin)
    view = admin.get("/ui/api/settings/connector").json()
    with server.db.read(unscoped="test") as s:
        (waiting,) = s.query(Connector).filter_by(state="pairing").all()
        expires = waiting.codeExpiresAt
    assert (view["state"], view["fingerprint"]) == ("paired", before["fingerprint"])
    assert expires and _when(view["codeExpiresAt"]) == expires
    assert {k: v for k, v in view.items() if k != "codeExpiresAt"} == {
        k: v for k, v in before.items() if k != "codeExpiresAt"
    }


def test_an_expired_replacement_code_leaves_the_paired_connector_shown(server, admin, paired):
    """S18.4.1, S16.18 (#707): a code is valid 24 hours; from the instant a replacement code
    expires no pairing waits for it, so Settings › Connector shows the connector still paired,
    its lock, its reports and its Connections, and no code beside it."""
    pair_code(admin)
    with server.db.tx(unscoped="test") as s:
        (waiting,) = s.query(Connector).filter_by(state="pairing").all()
        at, wid = clock.now(), waiting.id
        waiting.codeExpiresAt = at
    view = admin.get("/ui/api/settings/connector").json()
    assert (view["state"], view["codeExpiresAt"]) == ("paired", None)
    with server.db.read(unscoped="test") as s:
        assert manage.current(s).state == "paired"
        assert manage.code_out(s, at - dt.timedelta(microseconds=1)).id == wid
        assert manage.code_out(s, at) is None


def test_a_code_is_out_only_while_its_pairing_waits_undeleted(server, admin, paired):
    """S18.4.1, S18.4.4: a code can be used only while its pairing waits for it. Unpair ends the
    pairing and leaves its expiry as it was, and a deleted pairing is gone (schema.md §4): no
    code is out for either, though the expiry is still ahead. The lookup reads unscoped, where
    no access view leaves a deleted row out."""
    pair_code(admin)
    with server.db.tx(unscoped="test") as s:
        waiting = manage.code_out(s)
        assert waiting is not None and waiting.state == "pairing"
        waiting.mark_deleted(SYSTEM)
        deleted = waiting.id
    with server.db.read(unscoped="test") as s:
        assert s.get(Connector, deleted).codeExpiresAt > clock.now()
        assert manage.code_out(s) is None
    pair_code(admin)
    assert admin.post("/ui/api/settings/connector/unpair").status_code == 200
    with server.db.read(unscoped="test") as s:
        (ended,) = s.query(Connector).filter(
            Connector.id != deleted, Connector.codeHash.is_not(None)
        )
        assert (ended.state, ended.codeExpiresAt > clock.now()) == ("ended", True)
        assert manage.code_out(s) is None


def test_from_its_codes_expiry_a_lone_pairing_shows_no_connector(server, admin):
    """S18.4.1, S16.18: a code is valid 24 hours, and every expiry counts from its instant on.
    From the instant the code of a pairing with no connector paired beside it expires, no
    pairing waits for it, as for a replacement code: Settings › Connector shows no connector
    paired and no code out, not a code that "expires" at a time gone by."""
    pair_code(admin)
    with server.db.tx(unscoped="test") as s:
        (waiting,) = s.query(Connector).filter_by(state="pairing").all()
        waiting.codeExpiresAt = clock.now()
    view = admin.get("/ui/api/settings/connector").json()
    assert (view["state"], view["codeExpiresAt"]) == ("none", None)


def test_a_deleted_connector_is_neither_paired_nor_current_in_any_session(server, paired):
    """schema.md §4: a deleted record is gone. The lookups leave a deleted connector out
    themselves, since the server's own work reads them unscoped, where no access view does."""
    with server.db.tx(unscoped="test") as s:
        row = manage.paired(s)
        assert manage.current(s) is row
        row.mark_deleted(SYSTEM)
    with server.db.read(unscoped="test") as s:
        assert manage.paired(s) is None and manage.current(s) is None


def test_a_deleted_connector_is_neither_heard_nor_unpaired(server, admin, paired):
    """schema.md §4: a deleted connector is gone. Its keys find no pairing, and Unpair finds
    nothing to end; both look it up unscoped, where no access view leaves it out."""
    with server.db.tx(unscoped="test") as s:
        row = manage.paired(s)
        row.mark_deleted(SYSTEM)
        gone = row.id
    r = paired.call("/connector/report", {"locked": False})
    assert r.status_code == 403 and r.json()["code"] == "not-paired"
    assert admin.post("/ui/api/settings/connector/unpair").status_code == 404
    with server.db.read(unscoped="test") as s:
        row = s.get(Connector, gone)
        assert (row.state, row.endedAt, row.endedById) == ("paired", None, None)


def test_a_paired_connectors_key_is_found_as_its_action_or_its_status_key(server, paired):
    """S18.4.2: a call's key is the paired connector's action key or its status key, and which
    one decides what the call may do; any other key finds no pairing."""
    action = keys.raw_public(paired.key.public_key())
    status = keys.raw_public(paired.status.public_key())
    with server.db.read(unscoped="test") as s:
        row = manage.paired(s)
        assert manage.by_key(s, action) == (row, "action")
        assert manage.by_key(s, status) == (row, "status")
        assert manage.by_key(s, b"\x00" * 32) is None


def test_a_paired_only_calls_finder_takes_the_status_key_only_where_its_route_allows(
    server, paired
):
    """S18.4.2: a route only the paired connector calls finds that connector by the call's
    key, and takes its status key only where the route says so (a report, `unpaired`): any
    other call under it is refused `call-action-key-needed`, telling the connector to unlock; a
    key of no pairing is refused `not-paired`. The finder is made when the routes are, so it is
    called here as each route makes it."""
    from moolakata.connector import routes

    action = keys.raw_public(paired.key.public_key())
    status = keys.raw_public(paired.status.public_key())
    with server.db.read(unscoped="test") as s:
        row_id = manage.paired(s).id

    def found(find, public):
        (row, which), key = find(server, signing.Caller(public, "n"))
        return row.id, which, key

    only_action, either = routes.paired(), routes.paired(status=True)
    assert found(only_action, action) == (row_id, "action", keys.b64(action))
    assert found(either, action) == (row_id, "action", keys.b64(action))
    assert found(either, status) == (row_id, "status", keys.b64(status))
    with pytest.raises(signing.Refused) as e:
        only_action(server, signing.Caller(status, "n"))
    assert (e.value.code, e.value.message) == (
        "call-action-key-needed",
        msg.text("call-action-key-needed"),
    )
    for find in (only_action, either):
        with pytest.raises(signing.Refused) as e:
            find(server, signing.Caller(b"\x00" * 32, "n"))
        assert (e.value.code, e.value.reason) == ("not-paired", "connector-unknown")


def _admin_id(server) -> str:
    from moolakata.store.entities.users import User

    with server.db.read(unscoped="test") as s:
        return s.query(User).filter_by(username="admin").one().id


def test_a_new_pairing_code_withdraws_the_one_out_and_no_other_connector(
    server, admin, paired, frozen_clock
):
    """S18.4.1: a code already out is withdrawn by the new one, ended by the admin who made the
    new one and when; the paired connector stays paired until the new code is used, and a
    deleted pairing is gone (schema.md §4), so it is left as it was. Each Pair is recorded for
    admins, by the admin who made it."""
    by = _admin_id(server)
    gone, _ = manage.pair_code(server, by)
    with server.db.tx(unscoped="test") as s:
        s.get(Connector, gone.id).mark_deleted(SYSTEM)
    first, _ = manage.pair_code(server, by)
    second, code = manage.pair_code(server, by)
    with server.db.read(unscoped="test") as s:
        rows = {r.id: r for r in s.query(Connector)}
        assert manage.paired(s).state == "paired"
    assert (rows[gone.id].state, rows[gone.id].endedAt, rows[gone.id].endedById) == (
        "pairing",
        None,
        None,
    )
    assert (rows[first.id].state, rows[first.id].endedAt, rows[first.id].endedById) == (
        "ended",
        clock.now(),
        by,
    )
    assert (rows[second.id].state, rows[second.id].pairedById) == ("pairing", by)
    assert rows[second.id].codeExpiresAt == clock.now() + dt.timedelta(hours=24)
    # The secret is 24 random bytes, 32 characters in the code (protocol §4.1); only its hash
    # is kept.
    secret = manage.decode_code(code)["c"]
    assert len(secret) == 32 and len(keys.unb64(secret)) == 24
    assert rows[second.id].codeHash == hashlib.sha256(secret.encode()).hexdigest()
    made = [
        (a.actorId, a.forAdmins, a.subjectKind, a.ownerId)
        for a in activity_rows(server)
        if a.kind == "connector.pairing"
    ]
    assert made == [(by, True, None, None)] * 4, "the paired fixture's Pair, then these three"


def test_the_first_pairing_code_makes_the_link_key_set_by_its_admin(server, admin):
    """connector/protocol.md §2.2: a server without a link yet makes its link key at the first
    pairing; the sealed key records the admin who set it (S14.4)."""
    from moolakata.store.entities.core import Secret

    by = _admin_id(server)
    with server.db.read(unscoped="test") as s:
        assert s.query(Secret).filter_by(recordId="link").count() == 0
    manage.pair_code(server, by)
    with server.db.read(unscoped="test") as s:
        (key,) = s.query(Secret).filter_by(recordType="Setting", recordId="link").all()
    assert (key.field, key.setById) == ("privateKey", by)


def test_the_hello_is_limited_by_address(server):
    # S13.7.5.4: `/connector` follows `/link`'s rules, the hello 60 a minute per address, past
    # them refused `limit`, unsigned (connector/protocol.md §7).
    with new_client(server) as c:
        answers = [c.get("/connector/hello") for _ in range(61)]
    assert [r.status_code for r in answers[:60]] == [200] * 60
    assert answers[60].status_code == 429 and answers[60].json()["code"] == "limit"
    assert answers[60].headers["retry-after"]


def test_calls_are_signed_and_answers_are_signed_back(server, paired, client):
    r = paired.call("/connector/report", {"locked": True, "connections": []})
    assert r.status_code == 200, r.text
    assert r.json() == {"connections": [], "removed": [], "confirmed": True}
    # Unsigned, a stranger's key, and a replay are refused (signed when there is a nonce).
    r = client.post("/connector/report", json={}, headers={"Origin": ORIGIN})
    assert r.status_code == 403 and r.json()["code"] == "unsigned"
    stranger = FakeConnector(server, client)
    r = stranger.call("/connector/report", {})
    assert r.status_code == 403 and r.json()["code"] == "not-paired"
    body = b"{}"
    signed = signing.sign_request(
        paired.key, "POST", "/connector/report", body, paired.fp, scheme=signing.CONN
    )
    h = {**signed.headers, "Content-Type": "application/json", "MK-Version": tandem.ours()}
    # The call names the hash its signature covers (protocol §3.1); without it, unsigned.
    r = client.post("/connector/report", content=body, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "unsigned"
    h["MK-Conn-Body-SHA256"] = signed.body_hash
    assert client.post("/connector/report", content=body, headers=h).status_code == 200
    r = client.post("/connector/report", content=body, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "replayed"
    # A body other than the one signed is refused, signed.
    signed = signing.sign_request(
        paired.key, "POST", "/connector/report", b"{}", paired.fp, scheme=signing.CONN
    )
    h = {**signed.headers, "MK-Conn-Body-SHA256": signed.body_hash, "MK-Version": tandem.ours()}
    h["Content-Type"] = "application/json"
    r = client.post("/connector/report", content=b'{"locked":false}', headers=h)
    assert r.status_code == 403 and r.json()["code"] == "bad-signature"


@pytest.mark.parametrize("theirs", ["0.0.1", "99.0.0", "99.0.0-dev"])
def test_a_connector_of_another_release_is_refused_shown_and_alerted(
    server, paired, admin, client, theirs
):
    """S18.4.3, protocol §5: the server speaks only to its own release. A paired connector's
    call naming another is refused, signed, naming both and which to update; what it runs is
    kept, so Settings › Connector says so, and admins are alerted."""
    r = paired.call("/connector/report", {}, headers={"MK-Version": theirs})
    assert (r.status_code, r.json()["code"]) == (426, "version-other")
    assert r.headers["MK-Version"] == tandem.ours(), "the answer names this server's release"
    newer = "connector" if theirs.startswith("99") else "server"
    said = {"connector": theirs, "server": tandem.ours(), "newer": newer}
    assert (r.json()["reason"], r.json()["values"]) == ("connector-version-other", said)
    view = admin.get("/ui/api/settings/connector").json()
    assert view["connectorVersion"] == theirs
    assert told(view["versionOther"]) == ("connector-version-other", said)
    alerts.evaluate(server)
    opened = [
        a for a in admin.get("/ui/api/alerts").json()["open"] if a["kind"] == "connector-version"
    ]
    assert [told(a["title"]) for a in opened] == [("alert.connector-version-title", {})]
    # Of its own release again, a `-dev` build its version's: taken, and nothing alerted.
    again = paired.call(
        "/connector/report",
        {"locked": True},
        headers={"MK-Version": f"{tandem.release(tandem.ours())}-dev"},
    )
    assert again.status_code == 200
    alerts.evaluate(server)
    assert not [
        a for a in admin.get("/ui/api/alerts").json()["open"] if a["kind"] == "connector-version"
    ]


def test_a_call_naming_no_release_is_refused(paired):
    r = paired.call("/connector/report", {}, headers={"MK-Version": ""})
    assert (r.status_code, r.json()["code"], r.json()["reason"]) == (
        403,
        "unsigned",
        "call-version-unnamed",
    )


def test_a_call_is_refused_before_its_body_is_read(server, paired, client, monkeypatch):
    """Protocol §3.2: the signature, against the hash the call names, and the key, the
    paired connector's, are checked before a byte of the body is read."""
    from starlette.requests import Request

    read = []
    stream = Request.stream

    async def watched(self):
        read.append(self.url.path)
        async for chunk in stream(self):
            yield chunk

    monkeypatch.setattr(Request, "stream", watched)
    files = "/connector/accounts/Acct_x/files"
    stranger = FakeConnector(server, client)
    r = stranger.call(files, raw=b"x" * 1000, headers={"Content-Type": "multipart/form-data"})
    assert r.status_code == 403 and r.json()["code"] == "not-paired" and read == []
    r = paired.call(files, raw=b"x" * 1000, headers={"Content-Type": "multipart/form-data"},
                    status=True)  # fmt: skip
    assert r.status_code == 403 and r.json()["code"] == "call-action-key-needed" and read == []
    # A forged signature under the paired key: refused, nothing read.
    signed = signing.sign_request(stranger.key, "POST", files, b"x", paired.fp, scheme=signing.CONN)
    h = {
        **signed.headers,
        "MK-Conn-Key": keys.b64(keys.raw_public(paired.key.public_key())),
        "MK-Conn-Body-SHA256": signed.body_hash,
        "MK-Version": tandem.ours(),
        "Content-Type": "multipart/form-data",
    }
    r = client.post(files, content=b"x", headers=h)
    assert r.status_code == 403 and r.json()["code"] == "bad-signature" and read == []
    assert paired.call("/connector/report", {}).status_code == 200 and read


def connection(server, owner_id: str, label="Jane's Schwab login", driver="schwab") -> str:
    with server.db.tx(unscoped="test") as s:
        row = manage.paired(s)
        c = Connection(
            id=ids.new_id("Conn"),
            ownerId=owner_id,
            connectorId=row.id,
            driver=driver,
            label=label,
            state="new",
            sealedCredential="c2VhbGVk",
            sealedAt=clock.now(),
        )
        s.add(c)
        return c.id


def account(server, owner_id: str, connection_id: str | None = None, **kw) -> str:
    with server.db.tx(unscoped="test") as s:
        a = Account(
            id=ids.new_id("Acct"),
            ownerId=owner_id,
            name=kw.get("name", "Everyday Checking"),
            type=kw.get("type", "checking"),
            institution=kw.get("institution", "UMB"),
            connectionId=connection_id,
            syncAccount="Checking ••4417" if connection_id else None,
        )
        s.add(a)
        return a.id


def test_a_report_updates_connections_and_answers_with_the_work_waiting(server, paired, admin):
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid)
    r = paired.call(
        "/connector/report",
        {
            "locked": False,
            "connections": [
                {
                    "id": cid,
                    "state": "ok",
                    "messageCode": "connection.statements",
                    "messageValues": {"n": 2},
                    "lastRunAt": "2026-10-15T05:40:12Z",
                    "lastRunAdded": 14,
                    "institutionAccounts": [
                        {"name": "Individual", "last4": "4417"},
                        {"name": "Rollover IRA", "last4": "123456780921"},
                        {"name": "x", "last4": "ab"},
                    ],
                },
                {"id": "Conn_unknown", "state": "ok"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["removed"] == []
    (c,) = out["connections"]
    assert c["id"] == cid and c["ownerName"] == "Jane" and c["driver"] == "schwab"
    assert c["accounts"] == [
        {"id": aid, "syncAccount": "Checking ••4417", "formats": ["ofx", "csv", "statement"]}
    ]
    assert c["sealed"]["ciphertext"] == "c2VhbGVk"
    view = admin.get("/ui/api/settings/connector").json()
    assert view["locked"] is False and view["lastReportAt"]
    (shown,) = view["connections"]
    assert shown["state"] == "ok" and shown["lastRunAdded"] == 14
    assert told(shown["message"]) == ("connection.statements", {"n": 2})
    assert shown["institutionAccounts"] == [
        {"name": "Individual", "last4": "4417"},
        {"name": "Rollover IRA", "last4": "0921"},
        {"name": "x", "last4": None},
    ]
    assert (
        shown["credentialWaiting"] is True and shown["accounts"][0]["name"] == "Everyday Checking"
    )
    # Taken: MoolaKata deletes its copy of the sealed credential, the box the call names
    # (protocol §4.3.2); naming another leaves the one waiting.
    at = c["sealed"]["sealedAt"]
    r = paired.call(f"/connector/connections/{cid}/credential/taken", {"sealedAt": "older"})
    assert r.status_code == 200
    out = paired.call("/connector/report", {"locked": False, "connections": []}).json()
    assert out["connections"][0]["sealed"]["sealedAt"] == at
    r = paired.call(f"/connector/connections/{cid}/credential/taken", {"sealedAt": at})
    assert r.status_code == 200
    out = paired.call("/connector/report", {"locked": False, "connections": []}).json()
    assert out["connections"][0]["sealed"] is None
    r = paired.call("/connector/connections/Conn_nothere/credential/taken", {})
    assert r.status_code == 404
    # A sign-in address for the owner (S18.7.1): Schwab's own page, and no other.
    page = "https://api.schwabapi.com/v1/oauth/authorize?client_id=KEY&state=s"
    r = paired.call(f"/connector/connections/{cid}/sign-in", {"address": page})
    assert r.status_code == 200
    with server.db.read(unscoped="test") as s:
        c = s.get(Connection, cid)
        assert c.state == "needs-sign-in" and c.signInAddress == page
    r = paired.call(
        f"/connector/connections/{cid}/sign-in", {"address": "https://schwab.evil/oauth"}
    )
    assert r.status_code == 403 and r.json()["code"] == "address-invalid"
    r = paired.call(f"/connector/connections/{cid}/sign-in", {"address": "http://x"})
    assert r.status_code == 403 and r.json()["code"] == "address-invalid"
    # A report is held to the same page; one naming another keeps no address.
    for address, kept in (("https://api.schwabapi.com.example/v1/oauth/authorize", None),
                          ("https://evil.example/schwab-login", None), (page, page)):  # fmt: skip
        rep = {"id": cid, "state": "needs-sign-in", "signInAddress": address}
        paired.call("/connector/report", {"locked": False, "connections": [rep]})
        with server.db.read(unscoped="test") as s:
            assert s.get(Connection, cid).signInAddress == kept, address


def test_a_reports_answer_lists_each_connections_own_live_accounts(server, paired):
    """S18.5, protocol §4.2: each Connection is answered with the accounts it keeps current
    and no other: not another Connection's, not one kept by hand, not a deleted one. The
    report is read unscoped, where no access view leaves a deleted account out."""
    jane = make_user(server, "jane").id
    first = connection(server, jane)
    second = connection(server, jane, label="Jane's other Schwab login")
    mine = account(server, jane, first)
    theirs = account(server, jane, second, name="Brokerage")
    account(server, jane, name="By hand")
    deleted = account(server, jane, first, name="Old Checking")
    with server.db.tx(unscoped="test") as s:
        s.get(Account, deleted).mark_deleted(SYSTEM)
    out = paired.call("/connector/report", {"locked": False}).json()
    got = {c["id"]: [a["id"] for a in c["accounts"]] for c in out["connections"]}
    assert got == {first: [mine], second: [theirs]}


def test_settings_connector_without_one_shows_none_locked_and_this_servers_fingerprint(
    server, admin
):
    """S16.18: with no connector paired or waiting, Settings › Connector shows none, locked
    (nothing has said otherwise), this server's fingerprint and nothing of a connector's."""
    view = admin.get("/ui/api/settings/connector").json()
    with server.db.read(unscoped="test") as s:
        own = keys.short(keys.fingerprint(keys.public_of(s, server.keys.secrets)))
    assert view == {
        "state": "none",
        "fingerprint": None,
        "serverFingerprint": own,
        "sealingKey": None,
        "locked": True,
        "pairedAt": None,
        "pairedBy": None,
        "confirmedAt": None,
        "confirmedBy": None,
        "lastAddress": None,
        "knownAddress": None,
        "newAddress": None,
        "lastReportAt": None,
        "page": None,
        "silentForSeconds": None,
        "connectorVersion": None,
        "versionOther": None,
        "codeExpiresAt": None,
        "connections": [],
    }


def _when(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text)


def test_settings_connector_shows_who_paired_it_and_its_live_connections_whole_in_order_made(
    server, paired, admin
):
    """S16.18: Settings › Connector names who paired the connector and when, and lists the
    paired connector's own live Connections, oldest first, each with its owner, state, last
    run, the institution's accounts, the accounts it keeps current by name (not a deleted
    one), its sign-in page and its host, never its settings or credentials."""
    jane = make_user(server, "jane").id
    later = connection(server, jane)
    first = connection(server, jane, label="Jane's UMB login")
    gone = connection(server, jane, label="Jane's old login")
    elsewhere = connection(server, jane, label="Jane's login on an ended connector")
    with server.db.tx(unscoped="test") as s:
        # Made first, so only the order by when each was made puts it second.
        s.get(Connection, later).createdAt = s.get(Connection, first).createdAt + dt.timedelta(
            minutes=1
        )
        # Removed, and deleted with it, as an Unpair leaves its own (S18.4.4).
        s.get(Connection, gone).state = "removed"
        s.get(Connection, gone).mark_deleted(jane)
        ended = Connector(id=ids.new_id("Cnctr"), pairedById=SYSTEM, state="ended")
        s.add(ended)
        s.flush()
        s.get(Connection, elsewhere).connectorId = ended.id
    zeta = account(server, jane, later, name="Zeta Savings")
    alpha = account(server, jane, later, name="Alpha Checking")
    deleted = account(server, jane, later, name="Old Checking")
    with server.db.tx(unscoped="test") as s:
        s.get(Account, deleted).mark_deleted(SYSTEM)
        s.get(Account, zeta).syncAccount = "Savings ••0921"
    page = "https://api.schwabapi.com/v1/oauth/authorize?client_id=KEY&state=s"
    rep = {
        "id": later,
        "state": "needs-sign-in",
        **WEEKLY,
        "lastRunAt": "2026-10-15T05:40:12Z",
        "lastRunAdded": 3,
        "institutionAccounts": [{"name": "Individual", "last4": "4417"}],
        "signInAddress": page,
    }
    r = paired.call("/connector/report", {"locked": True, "connections": [rep]})
    assert r.status_code == 200, r.text
    view = admin.get("/ui/api/settings/connector").json()
    with server.db.read(unscoped="test") as s:
        row = manage.paired(s)
        made = {cid: s.get(Connection, cid).createdAt for cid in (first, later)}
        assert view["state"] == "paired"
        assert (_when(view["pairedAt"]), view["pairedBy"]) == (row.pairedAt, "Ada Admin")
        assert view["confirmedBy"] == "Ada Admin" and view["codeExpiresAt"] is None
    assert [c["id"] for c in view["connections"]] == [first, later]
    shown = view["connections"][1]
    assert _when(shown.pop("createdAt")) == made[later]
    assert shown.pop("version") >= 1
    assert _when(shown.pop("lastRunAt")) == dt.datetime(2026, 10, 15, 5, 40, 12, tzinfo=dt.UTC)
    assert told(shown.pop("message")) == ("connection.schwab-sign-in-expired", {})
    assert shown == {
        "id": later,
        "ownerId": jane,
        "ownerName": "Jane",
        "driver": "schwab",
        "label": "Jane's Schwab login",
        "state": "needs-sign-in",
        "lastRunAdded": 3,
        "institutionAccounts": [{"name": "Individual", "last4": "4417"}],
        "accounts": [
            {"id": alpha, "name": "Alpha Checking", "syncAccount": "Checking ••4417"},
            {"id": zeta, "name": "Zeta Savings", "syncAccount": "Savings ••0921"},
        ],
        "credentialWaiting": True,
        "signInAddress": page,
        "signInHost": "api.schwabapi.com",
        "host": "api.schwabapi.com",
        "address": None,
        "settings": None,
    }


def _multipart(file: bytes, meta: dict, name="schwab.ofx") -> tuple[bytes, str]:
    boundary = "mk-boundary"
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="meta"\r\n'
            f"Content-Type: application/json\r\n\r\n{json.dumps(meta)}\r\n"
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        + file
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return body, f"multipart/form-data; boundary={boundary}"


def _request(ctype: str | None):
    """A request carrying only its Content-Type, as `files.parts` reads it."""
    from starlette.requests import Request

    headers = [] if ctype is None else [(b"content-type", ctype.encode("latin-1"))]
    return Request({"type": "http", "headers": headers})


def test_a_file_post_refusal_carries_its_code_and_words():
    """Protocol §7: a refusal is its code and the words the connector shows; the upload limit's
    wait is whole seconds rounded up, never under one (S13.7.5.3)."""
    from moolakata.connector import files

    e = files.Refused("too-large", "file-too-large", most=1)
    assert (e.code, e.reason, e.values, e.said) == (
        "too-large",
        "file-too-large",
        {"most": 1},
        None,
    )
    waits = {}
    for wait in (0.0, 0.2, 1.0, 1.01, 59.5):
        e = files.Limit(wait)
        assert (e.code, e.reason) == ("limit", "upload-limit-exceeded")
        waits[wait] = e.retry_after
    assert waits == {0.0: "1", 0.2: "1", 1.0: "1", 1.01: "2", 59.5: "60"}


def test_a_file_post_without_a_content_type_is_refused_as_not_multipart():
    from moolakata.connector import files

    body, _ = _multipart(OFX, {"connectionId": "Conn_x"})
    for ctype in (None, "", "application/octet-stream"):
        with pytest.raises(ValueError) as refused:
            files.parts(_request(ctype), body)
        # The words the connector shows with its `file-refused` (protocol §7).
        assert str(refused.value) == "file-post-not-multipart"  # the code of its words


def test_a_file_posts_parts_are_read_through_their_transfer_encoding():
    """A part sent base64 (RFC 2045) is read as the bytes it encodes, the meta's JSON too."""
    import base64

    from moolakata.connector import files

    meta = {"connectionId": "Conn_x", "fileName": "schwab.ofx"}
    boundary = "mk-boundary"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="meta"\r\n'
        "Content-Type: application/json\r\nContent-Transfer-Encoding: base64\r\n\r\n"
        f"{base64.b64encode(json.dumps(meta).encode()).decode()}\r\n"
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="schwab.ofx"\r\n'
        "Content-Type: application/octet-stream\r\nContent-Transfer-Encoding: base64\r\n\r\n"
        f"{base64.b64encode(OFX).decode()}\r\n--{boundary}--\r\n"
    ).encode()
    got = files.parts(_request(f"multipart/form-data; boundary={boundary}"), body)
    assert got == (OFX, meta)


def _posting(server, owner: str):
    """A Connection as `files.post` reads it (its owner and label) and the owner's account the
    file is for: the route has already matched the two, so no pairing is needed here."""
    c = Connection(id=ids.new_id("Conn"), ownerId=owner, connectorId="Cntr_x", driver="schwab",
                   label="Jane's Schwab login", state="new")  # fmt: skip
    with server.db.read(unscoped="test") as s:
        a = s.get(Account, account(server, owner))
    return c, a


def test_a_file_posts_refusals_say_the_size_the_hash_and_the_readers_words(server):
    """Protocol §7, S18.8: a file is held to Settings › Imports' size (S16.8), a file of exactly
    that size taken, and the refusal names the size in whole MB; a meta's hash that isn't the
    file's, and a file the reader can't make out, are refused in words the connector shows."""
    from moolakata.connector import files

    jane = make_user(server, "jane").id
    c, a = _posting(server, jane)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "importMaxMb", 1, SYSTEM)
    limit = 1024 * 1024
    exact = OFX + b" " * (limit - len(OFX))
    assert files.post(server, c, a, exact, {})["imported"]["added"] == 2
    broken = OFX.replace(b"<TRNAMT>-42.37", b"<TRNAMT>lots")
    for data, meta, code, reason, values in (
        (exact + b" ", {}, "too-large", "file-too-large", {"most": 1}),
        (OFX, {"sha256": "0" * 64}, "file-refused", "file-hash-other", {}),
        (broken, {}, "file-refused", "file-ofx-unread", {}),
    ):
        with pytest.raises(files.Refused) as e:
            files.post(server, c, a, data, meta)
        assert (e.value.code, e.value.reason, e.value.values) == (code, reason, values)


def test_a_posted_files_import_is_named_recorded_and_told_to_its_owner(
    server, monkeypatch, frozen_clock
):
    """S18.8, S12.6: a posted file keeps its name to 200 characters, imported or kept as a
    statement (S1.3.3.6); Activity records each on its account and for its owner, by the
    owner via the Connection (S10.8), with what it added and matched and when, and only the
    owner's streams are told the account changed."""
    from moolakata.connector import files

    jane = make_user(server, "jane").id
    c, a = _posting(server, jane)
    told = []
    monkeypatch.setattr(
        server.events,
        "publish",
        lambda *args, **kw: args[0] in NUDGES or told.append((args, kw)),
    )
    files.post(server, c, a, OFX, {"fileName": "n" * 201})
    assert told == [(("import", {"accountId": a.id}), {"users": [jane]})]
    with server.db.read(unscoped="test") as s:
        (imp,) = s.query(Import).filter_by(accountId=a.id).all()
    assert imp.fileName == "n" * 200
    pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    assert files.post(server, c, a, pdf, {"fileName": "s" * 201})["kept"] is True
    with server.db.read(unscoped="test") as s:
        (kept,) = s.query(Import).filter_by(accountId=a.id, format="kept").all()
    assert kept.fileName == "s" * 200
    acts = {r.kind: r for r in activity_rows(server) if r.via}
    assert sorted(acts) == ["import.import", "import.kept"]
    at = {"connection": "Jane's Schwab login", "at": "2026-10-15T12:00:00+00:00"}
    for act, detail in (
        (acts["import.import"], {"added": 2, "matched": 0, **at}),
        (acts["import.kept"], at),
    ):
        assert (act.actorId, act.subjectKind, act.subjectId, act.ownerId, act.via) == (
            jane,
            "account",
            a.id,
            jane,
            "the connector (Jane's Schwab login)",
        )
        assert json.loads(act.detail) == detail


def test_a_posted_loan_file_leaves_out_and_keeps_rows_before_the_loan_starts(server, paired):
    """S18.8, S1.9.3: the connector's file goes through the same import, so a loan's row dated
    before the loan starts is left out, kept on the import with why, and alerted to its owner."""
    from test_loans_routes import loan_ofx

    from moolakata.store.entities.accounts import ImportLeftOut, Loan

    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid, name="Home", type="mortgage")
    with server.db.tx(unscoped="test") as s:
        s.add(Loan(id=ids.new_id("Loan"), accountId=aid, principal=300000,
                   startDate=dt.date(2026, 1, 1), termMonths=360, rate=6))  # fmt: skip
    data = loan_ofx(("20251215", "500.00", "p1"), ("20260101", "1798.65", "p2"))
    body, ctype = _multipart(data, {"connectionId": cid, "format": "ofx"})
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == {"added": 1, "matched": 0, "changed": 0}
    with server.db.read(unscoped="test") as s:
        imp = s.query(Import).filter_by(accountId=aid).one()
        [kept] = s.query(ImportLeftOut).filter_by(importId=imp.id).all()
    assert (kept.date, kept.amount, kept.payee) == (dt.date(2025, 12, 15), 500, "SERVICER")
    assert told(said.read(kept, "reason")) == (
        "date-before-loan", {"what": "payment", "start": "2026-01-01"}
    )  # fmt: skip
    alerts.evaluate(server)
    c = sign_in(server, "jane")
    got = [a for a in c.get("/ui/api/alerts").json()["open"] if a["kind"] == "import-left-out"]
    assert [a["fix"] for a in got] == ["Move Start"]


def test_a_posted_file_the_import_refuses_is_refused_signed_and_adds_nothing(server, paired):
    """S18.8, S3.2: a file whose put sold to open meets the account long that put is refused
    with the import's words, signed, never an unsigned 500, and nothing of it is kept."""
    from pathlib import Path

    from edits import option_trade

    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid, name="Brokerage", type="brokerage")
    r = option_trade(sign_in(server, "jane"), aid, "2026-08-02", "buy-to-open", "aapl", "put",
                     "150", "2026-09-18", "1", "2.00", "0")  # fmt: skip
    assert r.status_code == 200, r.text
    data = (Path(__file__).parent / "fixtures" / "options.ofx").read_bytes()
    body, ctype = _multipart(data, {"connectionId": cid, "format": "ofx"})
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    values = {"symbol": "AAPL 18 Sep 26 150 P", "did": "sold", "date": "2026-08-03",
              "side": "long", "count": "1"}  # fmt: skip
    assert (r.status_code, r.json()["code"], r.json()["message"]) == (
        403, "file-refused", msg.text("import-trade-side-other", values))  # fmt: skip
    with server.db.read(unscoped="test") as s:
        assert s.query(Transaction).filter_by(accountId=aid).count() == 1
        assert s.query(Import).filter_by(accountId=aid).count() == 0


def test_a_posted_file_goes_through_the_import_once(server, paired):
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid)
    other = account(server, jane, name="Savings")
    body, ctype = _multipart(OFX, {"connectionId": cid, "format": "ofx"})
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 200, r.text
    assert r.json() == {"imported": {"added": 2, "matched": 0, "changed": 0}, "kept": False}
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.json()["imported"] == {"added": 0, "matched": 2, "changed": 0}, "idempotent"
    with server.db.read(unscoped="test") as s:
        assert s.query(Transaction).filter_by(accountId=aid).count() == 2
        imp = s.query(Import).filter_by(accountId=aid).first()
        assert imp.userId == jane and imp.format == "ofx"
    # Activity names the Connection's owner, via the connector and the Connection (S18.8,
    # S10.1.10.2): no service user, never System, and never an amount.
    c = sign_in(server, "jane")
    acts = c.get("/ui/api/activity").json()["items"]
    mine = [a for a in acts if a.get("via")]
    assert mine and {k: mine[0][k] for k in ("actorId", "actorName", "system", "via")} == {
        "actorId": jane,
        "actorName": "Jane",
        "system": False,
        "via": "the connector (Jane's Schwab login)",
    }
    assert "42.37" not in json.dumps(acts)
    # An account whose sync doesn't name this Connection is refused.
    r = paired.call(f"/connector/accounts/{other}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 403 and r.json()["code"] == "account-not-synced"
    # The hash in the meta must match.
    body, ctype = _multipart(OFX, {"connectionId": cid, "sha256": "0" * 64})
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 403 and r.json()["code"] == "file-refused"
    # A CSV with no saved mapping says so.
    body, ctype = _multipart(b"Date,Amount,Payee\n2026-09-01,-1.00,X\n", {"connectionId": cid})
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 403 and r.json()["code"] == "mapping-missing"
    # A file the reader can't make out is refused, signed (paired.call checks the
    # signature), with the reader's words, never an unsigned 500.
    broken = OFX.replace(b"<TRNAMT>-42.37", b"<TRNAMT>lots")
    body, ctype = _multipart(broken, {"connectionId": cid})
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 403 and r.json()["code"] == "file-refused" and r.json()["message"]
    # A file over Settings › Imports' size is `too-large`, signed.
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "importMaxMb", 1, SYSTEM)
    body, ctype = _multipart(OFX + b" " * (1024 * 1024), {"connectionId": cid})
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 413 and r.json()["code"] == "too-large"


def test_a_fault_in_a_connector_route_is_answered_signed(server, paired, monkeypatch):
    """Protocol §7: whatever fails in a route, the answer is a signed `server-error`,
    which the connector can tell from a forgery."""
    from moolakata.connector import manage as mk_manage

    def broken(*a, **k):
        raise RuntimeError("a bug")

    monkeypatch.setattr(mk_manage, "apply_report", broken)
    r = paired.call("/connector/report", {"locked": False})  # checks the signature
    assert r.status_code == 500 and r.json()["code"] == "server-error"
    assert "a bug" not in r.text


def test_a_posted_statement_is_kept_without_reading_once(server, paired):
    jane = make_user(server, "jane").id
    cid = connection(server, jane, driver="ofx-direct")
    aid = account(server, jane, cid)
    pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    body, ctype = _multipart(pdf, {"connectionId": cid}, name="umb-2026-09.pdf")
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 200, r.text
    assert r.json() == {"imported": None, "kept": True, "repeated": False}
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.json()["repeated"] is True
    with server.db.read(unscoped="test") as s:
        imps = s.query(Import).filter_by(accountId=aid).all()
        assert len(imps) == 1 and imps[0].format == "kept"
    c = sign_in(server, "jane")
    documents = c.get("/ui/api/documents").json()["items"]
    assert len(documents) == 1 and documents[0]["payee"].endswith("statement")
    # No text layer to keep, and nothing queued: never *Reading…* until a restart (S1.3.3.6).
    assert documents[0]["readStatus"] == "off"


def test_a_posted_statement_keeps_its_text_layer_read(server, paired):
    """S1.3.3.6, S9.8.6: a statement kept without its lines read keeps what its text layer
    gave, read and found, as an import's kept statement does; nothing waits to be read."""
    from test_reading import text_pdf

    from moolakata.documents import reading

    jane = make_user(server, "jane").id
    cid = connection(server, jane, driver="ofx-direct")
    aid = account(server, jane, cid)
    body, ctype = _multipart(text_pdf(["UMB BANK", "QUINCEBALANCE 12.00"]), {"connectionId": cid},
                             name="umb-2026-09.pdf")  # fmt: skip
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 200, r.text
    c = sign_in(server, "jane")
    (got,) = c.get("/ui/api/documents").json()["items"]
    assert got["readStatus"] == "read" and got["amount"] is None
    with server.db.read(unscoped="test") as s:
        assert reading.search(s, "quincebalance") == {got["id"]}


def test_the_owners_upload_limit_counts_the_connectors_posts(server, paired):
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid)
    for _ in range(60):
        server.upload_rate.hit(jane)
    body, ctype = _multipart(OFX, {"connectionId": cid})
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 429 and r.json()["code"] == "limit" and r.headers["Retry-After"]


def test_unpair_stops_every_connection_and_turns_sync_off(server, paired, admin, client):
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid)
    r = admin.post("/ui/api/settings/connector/unpair")
    assert r.status_code == 200 and r.json()["state"] == "none"
    with server.db.read(unscoped="test") as s:
        assert s.get(Connection, cid).state == "removed"
        assert s.get(Account, aid).connectionId is None
    r = paired.call("/connector/report", {})
    assert r.status_code == 403 and r.json()["code"] == "not-paired"
    assert admin.post("/ui/api/settings/connector/unpair").status_code == 404
    # Pairing another replaces the one paired (S18.4.3).
    first = FakeConnector(server, client)
    assert first.pair(pair_code(admin)).status_code == 200
    second = FakeConnector(server, client)
    assert second.pair(pair_code(admin)).status_code == 200
    assert first.call("/connector/report", {}).status_code == 403
    assert second.call("/connector/report", {}).status_code == 200
    # And the connector's own unpair ends it here.
    assert second.call("/connector/unpaired", {}).json()["state"] == "ended"
    assert admin.get("/ui/api/settings/connector").json()["state"] == "none"
    with server.db.read(unscoped="test") as s:
        assert [r.state for r in s.query(Connector).order_by(Connector.createdAt)] == [
            "ended",
            "ended",
            "ended",
        ]


def test_an_ended_pairing_ends_its_own_connections_when_and_by_whom_it_ended(
    server, admin, client, paired, frozen_clock
):
    """S18.4.3, S18.4.4: a replaced pairing and an Unpair each end the connector, by the admin
    and when, and every live Connection of that connector: removed then, its credential gone,
    its accounts' sync off with no institution account named. A Connection already removed,
    of this connector or an earlier one, keeps when it was removed. Each end is recorded for
    admins, by the admin who ended it."""
    from edits import remove

    by = _admin_id(server)
    jane = make_user(server, "jane").id
    with server.db.read(unscoped="test") as s:
        first_id = manage.paired(s).id
    kept = connection(server, jane)
    synced = account(server, jane, kept)
    gone = connection(server, jane, label="Gone")
    c = sign_in(server, "jane")
    (row,) = [x for x in c.get("/ui/api/profile/connections").json()["items"] if x["id"] == gone]
    assert remove(c, "Conn", row).status_code == 200
    removed_at = clock.now()

    def later() -> dt.datetime:
        clock.fix(clock.now() + dt.timedelta(hours=1))
        return clock.now()

    code = manage.pair_code(server, by)[1]
    replaced_at = later()
    second = FakeConnector(server, client)
    assert second.pair(code).status_code == 200
    with server.db.read(unscoped="test") as s:
        first = s.get(Connector, first_id)
        assert (first.state, first.endedAt, first.endedById) == ("ended", replaced_at, by)
        ended = s.get(Connection, kept)
        assert (ended.state, ended.removedAt) == ("removed", replaced_at)
        assert (ended.sealedCredential, ended.sealedAt) == (None, None)
        a = s.get(Account, synced)
        assert (a.connectionId, a.syncAccount) == (None, None)
        assert s.get(Connection, gone).removedAt == removed_at, "removed before: kept as it was"
        second_id = manage.paired(s).id
    mine = connection(server, jane, label="On the second")
    unpaired_at = later()
    assert manage.unpair(server, by)
    with server.db.read(unscoped="test") as s:
        row = s.get(Connector, second_id)
        assert (row.state, row.endedAt, row.endedById) == ("ended", unpaired_at, by)
        assert (s.get(Connection, mine).state, s.get(Connection, mine).removedAt) == (
            "removed",
            unpaired_at,
        )
        assert s.get(Connection, kept).removedAt == replaced_at, "the first connector's"
        assert s.get(Connection, gone).removedAt == removed_at
    ends = sorted(
        (a.kind, a.actorId, a.via, a.forAdmins)
        for a in activity_rows(server)
        if a.kind in ("connector.replaced", "connector.unpaired")
    )
    # An admin's own Unpair is theirs alone, not done through the connector (S10.8).
    assert ends == [("connector.replaced", by, None, True), ("connector.unpaired", by, None, True)]


def test_pairing_and_unpairing_need_the_password_again(server, admin, monkeypatch):
    from moolakata.ui import deps

    monkeypatch.setattr(deps, "REAUTH_MINUTES", 0)
    clock.fix(dt.datetime.now(dt.UTC) + dt.timedelta(minutes=1))
    try:
        r = admin.post("/ui/api/settings/connector/pairings")
    finally:
        clock.fix(None)
    assert r.status_code == 403 and r.json()["code"] == "reauth-required"


def test_the_connector_alerts_admins_when_locked_or_silent(server, paired, admin, frozen_clock):
    paired.call("/connector/report", {"locked": True, "connections": []})
    alerts.evaluate(server)
    titles = [told(a["title"]) for a in admin.get("/ui/api/alerts").json()["open"]]
    assert ("alert.connector-locked-title", {}) in titles
    paired.call("/connector/report", {"locked": False, "connections": []})
    alerts.evaluate(server)
    open_ = admin.get("/ui/api/alerts").json()["open"]
    assert not any(a["title"]["code"].startswith("alert.connector-") for a in open_)
    clock.fix(clock.now() + dt.timedelta(minutes=16))
    alerts.evaluate(server)
    open_ = admin.get("/ui/api/alerts").json()["open"]
    assert ("alert.connector-silent-title", {}) in [told(a["title"]) for a in open_]
    view = admin.get("/ui/api/settings/connector").json()
    assert view["silentForSeconds"] and view["silentForSeconds"] >= 60


# The alert of Jane's Connection needing a sign-in, by its title's code and values (S12.11).
NEEDS_SIGN_IN = ("alert.connection-title", {"label": "Jane's Schwab login", "needs": "yes"})


def test_a_connection_that_needs_a_sign_in_alerts_its_owner_and_admins(server, paired, admin):
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    paired.call(
        "/connector/report",
        {
            "locked": False,
            "connections": [{"id": cid, "state": "needs-sign-in", **WEEKLY}],
        },
    )
    alerts.evaluate(server)
    c = sign_in(server, "jane")
    mine = c.get("/ui/api/alerts").json()["open"]
    expired = {"why": [msg.entry("connection.schwab-sign-in-expired")]}

    def quoting(x):  # an answer's words by code and values, a quoted list's entries too
        code, values = told(x)
        entries = lambda v: [msg.entry(e["code"], **e["values"]) for e in v]  # noqa: E731
        return code, {k: entries(v) if isinstance(v, list) else v for k, v in values.items()}

    assert [told(a["title"]) for a in mine] == [NEEDS_SIGN_IN]
    assert mine[0]["fix"] == "Sign In Again"
    assert quoting(mine[0]["about"]) == ("alert.connection-about", expired)
    # S12.11.1.1: the admins' copy names whose Connection it is.
    theirs = admin.get("/ui/api/alerts").json()["open"]
    (a,) = [a for a in theirs if told(a["title"]) == NEEDS_SIGN_IN]
    assert quoting(a["about"]) == ("alert.connection-admins-about", {"owner": "Jane", **expired})


def test_an_admin_who_owns_the_connection_is_alerted_once(server, paired, admin):
    # S12.11.2: one alert per cause; an admin who owns what failed has the owner's alert, with
    # its own way to fix it, and another admin has the admins' one.
    me = admin.get("/ui/api/session").json()["user"]
    make_user(server, "root2", admin=True)
    cid = connection(server, me["id"])
    paired.call(
        "/connector/report",
        {
            "locked": False,
            "connections": [{"id": cid, "state": "needs-sign-in", **WEEKLY}],
        },
    )
    opened = alerts.evaluate(server)

    def sign_ins(alerts_):
        return [a for a in alerts_ if told(a["title"]) == NEEDS_SIGN_IN]

    mine = sign_ins(admin.get("/ui/api/alerts").json()["open"])
    assert [a["fix"] for a in mine] == ["Sign In Again"]
    other = sign_in(server, "root2")
    theirs = sign_ins(other.get("/ui/api/alerts").json()["open"])
    assert [a["fix"] for a in theirs] == ["Connector Settings"]
    with server.db.read(unscoped="test") as s:
        reached = sorted(u.username for a in opened for u in alerts.recipients(s, a))
    assert reached == sorted([me["username"], "root2"])


@pytest.fixture
def frozen_clock():
    clock.fix(dt.datetime(2026, 10, 15, 12, 0, tzinfo=dt.UTC))
    yield
    clock.fix(None)


def test_network_ranges_decide_who_reaches_each_path(server, admin):
    r = save_settings(admin, {"networkAppRanges": ["10.0.0.0/8", "bad"]})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "networkAppRanges"
    r = save_settings(
        admin,
        {"networkLinkRanges": ["10.0.0.0/8"], "networkConnectorRanges": ["192.168.1.7"]},
    )
    assert r.status_code == 200, r.text
    values = admin.get("/ui/api/settings").json()["values"]
    assert values["networkConnectorRanges"] == ["192.168.1.7/32"]
    # The test client calls from testclient (not an address), which no range allows; the app's
    # own ranges stay empty, so /ui still answers.
    assert admin.get("/ui/api/settings").status_code == 200
    with new_client(server) as c:
        assert c.get("/link/v1/hello").status_code == 404
        assert c.get("/connector/hello").status_code == 404
        assert c.get("/healthz").status_code == 200
    from moolakata.middleware import AddressRanges

    assert AddressRanges._allowed("192.168.1.7", ["192.168.1.7/32"])
    assert AddressRanges._allowed("::ffff:192.168.1.7", ["192.168.1.0/24"])
    assert not AddressRanges._allowed("192.168.2.7", ["192.168.1.0/24"])
    assert AddressRanges._allowed("anything", [])
    assert AddressRanges._allowed("100.100.1.1", settings.LAN_AND_OVERLAY)
    assert not AddressRanges._allowed("8.8.8.8", settings.LAN_AND_OVERLAY)


def test_an_address_outside_the_ranges_gets_its_404_with_the_headers_and_a_log_line(
    server, admin, caplog
):
    """S13.7.7, S13.7.9: the refusal of an address Settings › Network leaves out carries the
    headers every response does, and is logged as every request is."""
    assert save_settings(admin, {"networkLinkRanges": ["10.0.0.0/8"]}).status_code == 200
    with new_client(server) as c, caplog.at_level("INFO", logger="moolakata.access"):
        r = c.get("/link/v1/hello")
    assert r.status_code == 404
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert any(
        rec.name == "moolakata.access" and rec.getMessage().startswith("GET /link/v1/hello 404")
        for rec in caplog.records
    ), caplog.text


def activity_rows(server):
    from moolakata.store.entities.core import Activity

    with server.db.read(unscoped="test") as s:
        return list(s.query(Activity))


def test_a_sealing_key_its_identity_key_didnt_sign_is_refused(server, admin, client):
    # Browsers seal only to the key of the connector an admin confirmed (S18.4.5).
    fake = FakeConnector(server, client)
    r = fake.pair(pair_code(admin), signed=False)
    assert r.status_code == 403 and r.json()["code"] == "sealing-unsigned"
    assert r.json()["message"] == msg.text("sealing-unsigned")
    assert admin.get("/ui/api/settings/connector").json()["state"] == "pairing"


def test_unpair_ends_the_pairing_and_any_code_still_out(server, admin, client, paired):
    # After Pair, then Unpair, no connector stays paired and the code can't be used.
    code = pair_code(admin)
    assert admin.post("/ui/api/settings/connector/unpair").status_code == 200
    assert admin.get("/ui/api/settings/connector").json()["state"] in (None, "ended", "none")
    late = FakeConnector(server, client)
    assert late.pair(code).json()["code"] == "code-used"
    assert paired.call("/connector/report", {"locked": False}).json()["code"] == "not-paired"


def test_unpair_ends_every_live_pairing_and_drops_the_address_awaiting_accept(
    server, admin, paired
):
    """S18.4.4, S18.5.4: Unpair ends the paired connector and the code still out; the new
    address the paired one reported from, waiting on an admin's Accept, ends with it."""
    with server.db.read(unscoped="test") as s:
        first = manage.paired(s).id

    def report(address):
        with server.db.read(unscoped="test") as s:
            row = manage.paired(s)
        manage.apply_report(server, row, {"locked": False}, "0.1.0", address=address)

    report("192.0.2.10")
    report("198.51.100.7")
    pair_code(admin)
    with server.db.read(unscoped="test") as s:
        assert s.get(Connector, first).newAddress == "198.51.100.7"
    assert admin.post("/ui/api/settings/connector/unpair").status_code == 200
    with server.db.read(unscoped="test") as s:
        rows = list(s.query(Connector))
    assert [(r.state, r.newAddress) for r in rows] == [("ended", None)] * 2
    assert [r.knownAddress for r in rows if r.id == first] == ["192.0.2.10"]


def test_a_new_address_stays_alerted_until_an_admin_accepts_it(server, admin, paired):
    # The genuine connector reporting again from its own address doesn't clear a
    # thief's (S18.5.4).
    from moolakata import alerts
    from moolakata.connector import manage

    def report(address):
        with server.db.read(unscoped="test") as s:
            row = manage.paired(s)
        manage.apply_report(server, row, {"locked": False}, "0.1.0", address=address)

    def moved() -> bool:
        from moolakata.store.entities.alerts import Alert

        alerts.evaluate(server)
        with server.db.read(unscoped="test") as s:
            return (
                s.query(Alert).filter_by(kind="connector-moved", resolvedAt=None).first()
                is not None
            )

    report("192.0.2.10")
    report("198.51.100.7")  # from somewhere else
    report("192.0.2.10")  # and the known one again
    assert moved()
    assert admin.get("/ui/api/settings/connector").json()["newAddress"] == "198.51.100.7"
    assert admin.post("/ui/api/settings/connector/accept-address").status_code == 200
    view = admin.get("/ui/api/settings/connector").json()
    assert view["knownAddress"] == "198.51.100.7" and view["newAddress"] is None
    assert not moved()


def test_confirm_and_accept_are_recorded_for_admins_by_the_admin_who_did_them(
    server, admin, paired
):
    """S18.4.3, S18.2.4.4: Confirm and Accept are each recorded for admins, by the admin who
    did it; Accept's record names the address it took as the connector's own."""
    by = _admin_id(server)

    def report(address):
        with server.db.read(unscoped="test") as s:
            row = manage.paired(s)
        manage.apply_report(server, row, {"locked": False}, "0.1.0", address=address)

    report("192.0.2.10")
    report("198.51.100.7")
    assert admin.post("/ui/api/settings/connector/accept-address").status_code == 200
    done = sorted(
        (a.kind, a.actorId, a.forAdmins, json.loads(a.detail))
        for a in activity_rows(server)
        if a.kind in ("connector.confirmed", "connector.address-accepted")
    )
    assert done == [
        ("connector.address-accepted", by, True, {"to": "198.51.100.7"}),
        ("connector.confirmed", by, True, {}),
    ]


def test_a_report_under_either_key_records_what_the_connector_runs_and_where_from(server, paired):
    """S18.5, S18.2.4.4: every report, under the action key or the status key, records the
    connector's version and the address it came from; one from no address keeps
    the last, and only a move away from the known address is recorded, once, for admins, from
    where to where, by the admin who paired the connector, via the connector (S10.8)."""
    by = _admin_id(server)

    def heard(locked: bool, version: str, address: str | None) -> tuple:
        with server.db.read(unscoped="test") as s:
            row = manage.paired(s)
        if locked:
            manage.apply_locked(server, row, version, address=address)
        else:
            manage.apply_report(server, row, {"locked": False}, version, address)
        with server.db.read(unscoped="test") as s:
            row = manage.paired(s)
            return (row.connectorVersion, row.locked,
                    row.lastAddress, row.knownAddress, row.newAddress)  # fmt: skip

    def moves() -> list:
        return [
            (a.actorId, a.via, a.forAdmins, json.loads(a.detail))
            for a in activity_rows(server)
            if a.kind == "connector.address-changed"
        ]

    first, second = "192.0.2.10", "198.51.100.7"
    assert heard(False, "0.2.0", first) == ("0.2.0", False, first, first, None)
    assert heard(False, "0.2.1", None) == ("0.2.1", False, first, first, None)
    assert moves() == []
    assert heard(True, "0.2.2", second) == ("0.2.2", True, second, first, second)
    assert heard(True, "0.2.3", second) == ("0.2.3", True, second, first, second)
    assert moves() == [(by, manage.VIA, True, {"from": first, "to": second})]


def test_the_pairing_code_carries_the_connectors_own_address_else_the_public_url(server, admin):
    """S18.4.1: Settings › Connector's address, else the public URL, and never
    the link address, whose proxy may pass only /link/."""

    def carried() -> str:
        code = pair_code(admin)
        return manage.decode_code(code)["a"]

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "linkAddress", "https://links.example.net", SYSTEM)
    assert carried() == ORIGIN
    r = save_settings(admin, {"connectorAddress": "money.lan"})
    assert r.status_code == 422
    assert save_settings(admin, {"connectorAddress": "https://money.lan:37373"}).status_code == 200
    assert carried() == "https://money.lan:37373"


def test_a_pairing_call_with_a_damaged_code_or_key_is_refused_at_its_part(server, admin, client):
    """Protocol §4.1, S18.4.2: a code that isn't one, or is damaged, or names no secret, is
    refused as a code that can't be used; a key missing, not base64url or of the wrong size,
    as keys that can't be read; a signature that isn't base64url is no signature. None of them
    uses the code, which still pairs once."""
    fake = FakeConnector(server, client)
    code = pair_code(admin)
    body = fake.pair_body(code)

    def code_of(raw: bytes) -> str:
        return "mkp1." + keys.b64(raw)

    for broken in (
        {"code": ""},
        {"code": "abc." + code[5:]},  # not a pairing code: it starts mkp1.
        {"code": "mkp1.!!!!"},  # damaged
        {"code": code_of(b"\xff\xfe")},  # not text
        {"code": code_of(b"[1, 2]")},  # not an object
        {"code": code_of(b'{"a": "https://x", "f": "y"}')},  # no secret
        {"code": code_of(b'{"a": "https://x", "f": "y", "c": 5}')},  # a secret that isn't text
        {"code": code_of(b'{"a": "https://x", "f": "y", "c": null}')},
    ):
        r = fake.call("/connector/pair", {**body, **broken})
        assert r.status_code == 403 and r.json()["code"] == "code-used", broken
        assert r.json()["message"] == msg.text("code-used")
    for broken in (
        {"sealingKey": keys.b64(b"\x11" * 31)},
        {"sealingKey": "é"},
        {"sealingKey": None},
        {"statusKey": ""},
        {"statusKey": keys.b64(b"\x11" * 33)},
        {"statusKey": 7},
    ):
        r = fake.call("/connector/pair", {**body, **broken})
        assert r.status_code == 403 and r.json()["code"] == "keys-invalid", broken
        assert r.json()["message"] == msg.text("keys-invalid")
    missing = {k: v for k, v in body.items() if k != "statusKey"}
    assert fake.call("/connector/pair", missing).json()["code"] == "keys-invalid"
    for broken, code_ in (
        ({"sealingSignature": "é"}, "sealing-unsigned"),
        ({"sealingSignature": None}, "sealing-unsigned"),
        ({"statusSignature": "é"}, "keys-unsigned"),
        ({"actionSignature": keys.b64(b"\x00" * 10)}, "keys-unsigned"),
    ):
        r = fake.call("/connector/pair", {**body, **broken})
        assert r.status_code == 403 and r.json()["code"] == code_, broken
    assert admin.get("/ui/api/settings/connector").json()["state"] == "pairing"
    # Copied with its lines broken (a terminal's wrap), the code is still the code.
    spread = {**body, "code": code[:20] + "\n  " + code[20:] + " "}
    assert fake.call("/connector/pair", spread).status_code == 200


def test_confirm_and_accept_need_a_paired_connector_and_keep_the_first_confirmation(
    server, admin, client
):
    """S18.4.3, S18.2.4.4: with nothing paired, or only a code out, Confirm and Accept are
    `resource-not-found`; a second Confirm keeps who confirmed first and when."""
    for path in ("confirm", "accept-address"):
        r = admin.post(f"/ui/api/settings/connector/{path}")
        assert r.status_code == 404 and r.json()["code"] == "connector-not-paired", path
        assert r.json()["detail"] == msg.text("connector-not-paired")
    code = pair_code(admin)
    for path in ("confirm", "accept-address"):
        assert admin.post(f"/ui/api/settings/connector/{path}").status_code == 404, path
    fake = FakeConnector(server, client)
    assert fake.pair(code).status_code == 200
    first = admin.post("/ui/api/settings/connector/confirm").json()
    make_user(server, "root2", admin=True)
    other = sign_in(server, "root2")
    again = other.post("/ui/api/settings/connector/confirm")
    assert again.status_code == 200
    assert (again.json()["confirmedAt"], again.json()["confirmedBy"]) == (
        first["confirmedAt"],
        first["confirmedBy"],
    )
    kinds = [a.kind for a in activity_rows(server)]
    assert kinds.count("connector.confirmed") == 1


def test_a_report_keeps_only_what_each_field_can_hold(server, paired, admin):
    """S18.5, protocol §4.2: a report's parts are each taken only in their own shape; one
    that isn't keeps what was there (a state, a run's time) or is kept as unknown (a count),
    and never fails the report, so the rest of it and its answer still count."""
    jane = make_user(server, "jane").id
    cid = connection(server, jane)

    def report(rep: dict | None = None, **body) -> dict:
        body = {"locked": False, "connections": [{"id": cid, **(rep or {})}], **body}
        r = paired.call("/connector/report", body)
        assert r.status_code == 200, r.text
        return r.json()

    def kept() -> Connection:
        with server.db.read(unscoped="test") as s:
            return s.get(Connection, cid)

    report({"state": "ok", "lastRunAt": "2026-10-15T05:40:12Z", "lastRunAdded": 3})
    for rep in ({"state": "bogus"}, {"state": None}, {"state": 1}, {"state": "removed"}):
        report(rep)
        assert kept().state == "ok", rep
    # A run's time: an offset is kept as the moment it names, none is read as UTC, and one
    # that isn't a time, or isn't one that can be kept, leaves the last run's.
    report({"lastRunAt": "2026-10-16T01:00:00-05:00"})
    assert kept().lastRunAt == dt.datetime(2026, 10, 16, 6, 0, tzinfo=dt.UTC)
    report({"lastRunAt": "2026-10-17T05:00:00"})
    assert kept().lastRunAt == dt.datetime(2026, 10, 17, 5, 0, tzinfo=dt.UTC)
    for when in ("yesterday", "2026-13-01T00:00:00Z", 1760000000, "0001-01-01T00:00:00+14:00",
                 "0005-01-01T00:00:00Z"):  # fmt: skip
        report({"lastRunAt": when})
        assert kept().lastRunAt == dt.datetime(2026, 10, 17, 5, 0, tzinfo=dt.UTC), when
    assert admin.get("/ui/api/settings/connector").status_code == 200
    # How many rows the last run added: a count, or unknown.
    for added, shown in ((0, 0), (2**31 - 1, 2**31 - 1), (-1, None), (2**31, None),
                         (10**20, None), (True, None), ("14", None), (1.5, None)):  # fmt: skip
        report({"lastRunAdded": added})
        assert kept().lastRunAdded == shown, added
    # The accounts the institution has: a list of objects, up to 50, each name text.
    report({"institutionAccounts": [{"name": 7, "last4": 4417}, "x", None]})
    assert json.loads(kept().institutionAccounts) == [{"name": "", "last4": "4417"}]
    report({"institutionAccounts": "Individual 4417"})
    assert json.loads(kept().institutionAccounts) == [{"name": "", "last4": "4417"}]
    report({"institutionAccounts": [{"name": f"A{n}", "last4": "1234"} for n in range(60)]})
    assert len(json.loads(kept().institutionAccounts)) == 50
    # Last four digits only where the number has four digits or more.
    found = [
        {"name": "A", "last4": "12"},
        {"name": "B", "last4": "abcd"},
        {"name": "C", "last4": " 51234 "},
    ]
    report({"institutionAccounts": found})
    assert [x["last4"] for x in json.loads(kept().institutionAccounts)] == [None, None, "1234"]
    # A sign-in address that isn't one is kept as none.
    for address in ("https://[::1/v1/oauth/authorize", "https://api.schwabapi.com:x/v1/oauth/authorize",
                    "https://api.schwabapi.com/v1/oauth/authorize" + "x" * 2000, 7):  # fmt: skip
        report({"state": "needs-sign-in", "signInAddress": address})
        assert kept().signInAddress is None, address
    # Entries that aren't a Connection's, and a list that isn't one, are passed over.
    for connections in (["x", 5, None, [cid]], 5, "x", {"id": cid}, None):
        r = paired.call("/connector/report", {"locked": False, "connections": connections})
        assert r.status_code == 200, (connections, r.text)
        assert r.json()["connections"][0]["id"] == cid
    assert kept().state == "needs-sign-in"


def test_a_reports_entries_are_each_read_on_their_own_and_each_live_one_answered_whole(
    server, paired
):
    """Protocol §4.2, S18.6.4: a report's entries are read one by one: one that isn't a
    Connection's, or is a removed one's, is passed over and the rest still count. A removed
    Connection, deleted with it, is unchanged and named removed; each live one is
    answered with its owner's name, driver, label, settings, accounts and sealed box."""
    jane = make_user(server, "jane").id
    live = connection(server, jane)
    gone = connection(server, jane, label="Jane's old Schwab login")
    with server.db.tx(unscoped="test") as s:
        s.get(Connection, live).settings = '{"appKey": "k"}'
        s.get(Connection, gone).state = "removed"
        s.get(Connection, gone).mark_deleted(jane)
    refused = {"messageCode": "ofx-refused", "messageValues": {"code": "2000"}}
    reps = ["x", {"id": gone, "state": "ok"}, {"id": live, "state": "failing", **refused}]
    out = paired.call("/connector/report", {"locked": False, "connections": reps}).json()
    with server.db.read(unscoped="test") as s:
        c = s.get(Connection, live)
        assert (c.state, told(said.read(c, "message"))) == (
            "failing",
            ("connection.ofx-refused", {"code": "2000"}),
        )
        at = c.sealedAt.isoformat()
        assert s.get(Connection, gone).state == "removed"
    assert out == {
        "connections": [
            {
                "id": live,
                "ownerName": "Jane",
                "driver": "schwab",
                "label": "Jane's Schwab login",
                "settings": {"appKey": "k"},
                "accounts": [],
                "sealed": {"ciphertext": "c2VhbGVk", "sealedAt": at},
            }
        ],
        "removed": [gone],
        "confirmed": True,
    }


def test_a_reported_state_keeps_a_value_to_300_characters_and_a_sign_in_address_under_2000(
    server, paired
):
    """Protocol §4.2, §7: a Connection's state is kept by its code and values, a value of
    outside words cut to its first 300 characters, and a reported sign-in address only while
    under 2000 characters, as the sign-in call takes it."""
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    page = "https://api.schwabapi.com/v1/oauth/authorize?state="
    for length, kept in ((1999, True), (2000, False)):
        address = page + "s" * (length - len(page))
        values = {"kind": "OSError", "why": "w" * 300 + "!"}
        rep = {"id": cid, "messageCode": "driver-failed", "messageValues": values,
               "signInAddress": address}  # fmt: skip
        paired.call("/connector/report", {"locked": False, "connections": [rep]})
        with server.db.read(unscoped="test") as s:
            c = s.get(Connection, cid)
            assert told(said.read(c, "message")) == (
                "connection.driver-failed",
                {"kind": "OSError", "why": "w" * manage.VALUE_MOST},
            )
            assert c.signInAddress == (address if kept else None), length


def test_a_report_is_unlocked_only_when_it_says_locked_false(server, paired, admin):
    """Protocol §4.2, S18.5.1: a sealed box goes only to a connector that reports
    `"locked": false` in as many words; a report without it, or with null or any other
    value, is read as locked, and nothing sealed is handed over."""
    jane = make_user(server, "jane").id
    connection(server, jane)

    def sealed(**body) -> bool:
        r = paired.call("/connector/report", {"connections": [], **body})
        assert r.status_code == 200, r.text
        (c,) = r.json()["connections"]
        locked = admin.get("/ui/api/settings/connector").json()["locked"]
        assert locked is (c["sealed"] is None), body
        return c["sealed"] is not None

    assert sealed(locked=False)
    for body in ({}, {"locked": None}, {"locked": True}, {"locked": 0}, {"locked": "false"},
                 {"locked": "no"}, {"locked": []}):  # fmt: skip
        assert not sealed(**body), body
    assert sealed(locked=False)


def test_a_removed_or_deleted_connection_is_named_removed_for_the_pairings_life(
    server, paired, frozen_clock
):
    """Protocol §4.2, S18.6.4: `removed` names every Connection of the pairing removed or
    deleted, on every answer while the pairing lasts, whatever the connector reported and
    however long it was locked; that is how it learns to delete their credentials."""
    from edits import remove

    jane = make_user(server, "jane").id
    kept, gone, deleted = (connection(server, jane, label=n) for n in ("Kept", "Gone", "Deleted"))
    c = sign_in(server, "jane")
    mine = c.get("/ui/api/profile/connections").json()["items"]
    (row,) = [x for x in mine if x["id"] == gone]
    assert remove(c, "Conn", row).status_code == 200
    with server.db.tx(unscoped="test") as s:
        s.get(Connection, deleted).mark_deleted(jane)

    def answer(**body) -> dict:
        r = paired.call("/connector/report", {"locked": False, **body})
        assert r.status_code == 200, r.text
        return r.json()

    both = [{"id": gone, "state": "ok"}, {"id": deleted, "state": "ok"}]
    for body in ({}, {"connections": [{"id": kept, "state": "ok"}]}, {"connections": both}):
        out = answer(**body)
        assert sorted(out["removed"]) == sorted([gone, deleted]), body
        assert [x["id"] for x in out["connections"]] == [kept]
    # Locked for weeks: the status key's reports are answered with nothing of a Connection,
    # and the first unlocked report after still names both.
    for _ in range(3):
        clock.fix(clock.now() + dt.timedelta(days=15))
        r = paired.call("/connector/report", {"locked": True}, status=True)
        assert r.status_code == 200 and "removed" not in r.json()
    assert sorted(answer()["removed"]) == sorted([gone, deleted])
    with server.db.read(unscoped="test") as s:
        assert s.get(Connection, gone).state == "removed"
        assert s.get(Connection, deleted).state == "new", "a report changes nothing removed"


def test_a_sign_in_address_is_for_a_connection_of_this_connector(server, paired):
    """S18.7.1: the sign-in call names a Connection of the paired connector, and an address
    that is the driver's own page; one that can't be read is refused as one that isn't."""
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    page = "https://api.schwabapi.com/v1/oauth/authorize?client_id=KEY"
    r = paired.call("/connector/connections/Conn_nothere/sign-in", {"address": page})
    assert r.status_code == 404 and r.json()["code"] == "resource-not-found"
    assert r.json()["message"] == msg.text("connection-unknown")
    for address in ("https://[::1/v1/oauth/authorize", "https://api.schwabapi.com:x/v1/oauth"):
        r = paired.call(f"/connector/connections/{cid}/sign-in", {"address": address})
        assert r.status_code == 403 and r.json()["code"] == "address-invalid", address
    # One of 2000 characters or more is refused, never cut to fit: cut, it is no address.
    long = page + "&state=" + "s" * (2000 - len(page) - 7)
    r = paired.call(f"/connector/connections/{cid}/sign-in", {"address": long})
    assert r.status_code == 403 and r.json()["code"] == "address-invalid"
    assert (r.json()["reason"], r.json()["values"]) == ("sign-in-too-long", {"most": 1999})
    r = paired.call(f"/connector/connections/{cid}/sign-in", {"address": long[:-1]})
    assert r.status_code == 200
    with server.db.read(unscoped="test") as s:
        assert s.get(Connection, cid).signInAddress == long[:-1]
    with server.db.tx(unscoped="test") as s:
        s.get(Connection, cid).signInAddress = None
    other = connection(server, jane, label="Jane's UMB", driver="ofx-direct")
    r = paired.call(f"/connector/connections/{other}/sign-in", {"address": page})
    assert r.status_code == 403 and r.json()["code"] == "address-invalid", "no page of its own"
    with server.db.read(unscoped="test") as s:
        assert s.get(Connection, cid).signInAddress is None
        assert s.get(Connection, other).signInAddress is None


def test_credentials_taken_drop_the_box_and_a_connection_waiting_on_them_is_ok(server, paired):
    """S18.7.1, protocol §4.3.2: a sign-in address puts its Connection in need of a sign-in,
    saying where. Once the connector files a sealed credential, MoolaKata deletes its copy and
    any sign-in address, and a Connection that waited on it (new, or needing a sign-in) is ok,
    with credentials received; one in any other state keeps its state and words."""
    jane = make_user(server, "jane").id
    new, waiting, failing = (connection(server, jane, label=n) for n in ("A", "B", "C"))
    page = "https://api.schwabapi.com/v1/oauth/authorize?client_id=KEY"
    r = paired.call(f"/connector/connections/{waiting}/sign-in", {"address": page})
    assert r.status_code == 200, r.text
    with server.db.tx(unscoped="test") as s:
        c = s.get(Connection, failing)
        c.state = "failing"
        said.keep(c, "message", said.given("bad password"))

    def kept(cid: str) -> tuple:
        with server.db.read(unscoped="test") as s:
            c = s.get(Connection, cid)
            message = told(said.read(c, "message"))
            return c.state, message, c.sealedCredential, c.sealedAt, c.signInAddress

    state, message, _, at, address = kept(waiting)
    assert (state, message, address) == ("needs-sign-in", ("connection.sign-in", {}), page)
    for cid in (new, waiting, failing):
        at = kept(cid)[3].isoformat()
        r = paired.call(f"/connector/connections/{cid}/credential/taken", {"sealedAt": at})
        assert r.status_code == 200 and r.json() == {"ok": True}, r.text
    received = ("connection.credentials", {})
    assert kept(new) == ("ok", received, None, None, None)
    assert kept(waiting) == ("ok", received, None, None, None)
    assert kept(failing) == (
        "failing",
        ("entry.words", {"words": "bad password"}),
        None,
        None,
        None,
    )


def test_a_connector_reaches_only_its_own_live_connections(server, paired):
    """S18.6.4, S18.7.1: the credential and sign-in calls name a Connection of this connector
    that is neither removed nor deleted; any other is no such Connection, and is left as it
    was. Read unscoped, where no access view leaves the others out."""
    jane = make_user(server, "jane").id
    removed, deleted = (connection(server, jane, label=n) for n in ("Removed", "Deleted"))
    with server.db.tx(unscoped="test") as s:
        s.get(Connection, removed).state = "removed"
        s.get(Connection, removed).mark_deleted(jane)
        s.get(Connection, deleted).mark_deleted(jane)
    page = "https://api.schwabapi.com/v1/oauth/authorize?client_id=KEY"
    for cid in (removed, deleted):
        for call, body in (("credential/taken", {}), ("sign-in", {"address": page})):
            r = paired.call(f"/connector/connections/{cid}/{call}", body)
            assert r.status_code == 404, call
            assert r.json()["message"] == msg.text("connection-unknown"), call
        with server.db.read(unscoped="test") as s:
            c = s.get(Connection, cid)
            assert (c.sealedCredential, c.signInAddress) == ("c2VhbGVk", None)
    # Another connector's Connection isn't this one's, whatever its state.
    mine = connection(server, jane)
    with server.db.read(unscoped="test") as s:
        assert manage.connection_of(s, manage.paired(s), mine).id == mine
        other = Connector(id=ids.new_id("Cnctr"), pairedById=SYSTEM, state="paired")
        assert manage.connection_of(s, other, mine) is None


def test_only_a_paired_connector_heard_from_is_silent_and_from_15_minutes_on():
    """S18.5.2, protocol §4.2: a paired connector not heard from for 15 minutes is silent from
    that instant on (#708), for as long as it has been; one not paired, or not heard from yet,
    never is."""
    heard = dt.datetime(2026, 10, 15, 12, 0, tzinfo=dt.UTC)
    row = Connector(id="Cnctr_a", pairedById=SYSTEM, state="paired", lastReportAt=heard)
    allowed = dt.timedelta(minutes=15)
    assert manage.silent_for(row, heard + allowed - dt.timedelta(microseconds=1)) is None
    assert manage.silent_for(row, heard + allowed) == allowed
    late = allowed + dt.timedelta(microseconds=1)
    assert manage.silent_for(row, heard + late) == late
    hour = heard + dt.timedelta(hours=1)
    for state in ("pairing", "ended"):
        assert (
            manage.silent_for(
                Connector(id="Cnctr_a", pairedById=SYSTEM, state=state, lastReportAt=heard), hour
            )
            is None
        )
    assert (
        manage.silent_for(Connector(id="Cnctr_a", pairedById=SYSTEM, state="paired"), hour) is None
    )


@pytest.fixture
def host_in_chicago(monkeypatch):
    """The host's own time zone hours behind UTC, so a time read in it rather than UTC shows."""
    monkeypatch.setenv("TZ", "America/Chicago")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_a_runs_time_is_kept_in_utc_whatever_the_hosts_time_zone(host_in_chicago):
    """Protocol §4.2: a run's time with an offset is the moment it names and one without is
    read as UTC, never in the host's own time zone; either is kept in UTC. The year 1000 is
    the first a timestamp's four-digit year keeps."""
    for text, kept in (
        ("2026-10-17T05:00:00", dt.datetime(2026, 10, 17, 5, 0, tzinfo=dt.UTC)),
        ("2026-10-16T01:00:00-05:00", dt.datetime(2026, 10, 16, 6, 0, tzinfo=dt.UTC)),
        ("1000-01-01T00:00:00Z", dt.datetime(1000, 1, 1, tzinfo=dt.UTC)),
    ):
        t = manage._when(text)
        assert t == kept and t.utcoffset() == dt.timedelta(0), text
    assert manage._when("0999-12-31T23:59:59Z") is None


def test_where_a_connections_credentials_go_is_its_drivers_host_or_its_servers(
    server, paired, admin
):
    """S18.7.1, S18.7.3: Schwab's credentials go to Schwab's API; OFX Direct Connect's to the
    server its settings name, by host, lower case; an address with no host, or one that
    can't be read, names none, and Settings › Connector still shows the rest."""
    jane = make_user(server, "jane").id
    made = []
    for driver, url in (("schwab", None), ("ofx-direct", "https://OFX.UMB.com:443/ofx"),
                        ("ofx-direct", "ofx.umb.com"), ("ofx-direct", "https://[::1/ofx"),
                        ("ofx-direct", 7), ("folder", "https://x.test")):  # fmt: skip
        cid = connection(server, jane, label=f"{driver} {url}", driver=driver)
        with server.db.tx(unscoped="test") as s:
            s.get(Connection, cid).settings = json.dumps({"url": url} if url else {})
        made.append(cid)
    r = admin.get("/ui/api/settings/connector")
    assert r.status_code == 200, r.text
    hosts = {c["id"]: c["host"] for c in r.json()["connections"]}
    assert [hosts[c] for c in made] == ["api.schwabapi.com", "ofx.umb.com", None, None, None, None]
    assert all(c["settings"] is None and c["address"] is None for c in r.json()["connections"])


def test_a_file_post_is_refused_at_its_parts_in_their_words(server, paired):
    """Protocol §4.4, S18.8: a post is multipart, with a `file` part and a `meta` part that is
    a JSON object; a body that isn't, and a file of no kind MoolaKata imports, are refused
    `file-refused` with what is wrong, and add nothing. Parts of other names are passed over."""
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid)
    files = f"/connector/accounts/{aid}/files"

    def post(body: bytes, ctype: str):
        return paired.call(files, raw=body, headers={"Content-Type": ctype})

    def part(name: str, data: bytes) -> bytes:
        head = f'--b\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
        return head.encode() + data + b"\r\n"

    meta = json.dumps({"connectionId": cid}).encode()
    mp, end = "multipart/form-data; boundary=b", b"--b--\r\n"
    not_both = msg.text("file-post-parts-missing")
    # A post that isn't multipart is refused by the gate before its body is read
    # (connector/protocol.md §1.4).
    for ctype in ("application/x-ofx", ""):
        r = post(OFX, ctype)
        assert (r.status_code, r.json()["code"]) == (415, "type-unsupported"), ctype
    for body, ctype, words in (
        (part("file", OFX) + part("meta", b"{not json") + end, mp, msg.text("file-meta-not-json")),
        (part("file", OFX) + end, mp, not_both),
        (part("file", OFX) + part("meta", b"[1]") + end, mp, not_both),
        (part("file", b"") + part("meta", meta) + end, mp, not_both),
        (part("meta", meta) + end, mp, not_both),
        (part("file", OFX) + part("meta", meta) + end, "multipart/form-data", not_both),
        (*_multipart(b"\x00\x01\x02 just bytes", {"connectionId": cid}, name="x.bin"),
         msg.text("file-kind-unsupported")),
    ):  # fmt: skip
        r = post(body, ctype)
        assert r.status_code == 403 and r.json()["code"] == "file-refused", (ctype, body[:60])
        assert r.json()["message"] == words, body[:60]
    # A meta part that names nothing is no Connection's post; parts besides the two are
    # passed over.
    r = post(part("file", OFX) + part("meta", b"") + end, mp)
    assert r.status_code == 403 and r.json()["code"] == "account-not-synced"
    r = post(part("note", b"hello") + part("meta", meta) + part("file", OFX) + end, mp)
    assert r.status_code == 200 and r.json()["imported"]["added"] == 2, r.text
    with server.db.read(unscoped="test") as s:
        (imp,) = s.query(Import).filter_by(accountId=aid).all()
        assert imp.fileName == "file", "a post that names no file is called file"


def test_a_posted_csv_is_read_with_the_owners_saved_mapping(server, paired):
    """S18.8, S1.3.2: a CSV is read with the mapping its owner saved for the account's
    institution, as their own upload is; another institution's mapping isn't it."""
    from moolakata.importers import csvfile
    from moolakata.store.entities.accounts import ImportMapping

    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid, institution="Credit Union")
    data = b"Date,Description,Amount\n2026-09-01,Pay,100.00\n2026-09-02,Shop,-10.00\n"
    mapping = exactjson.dumps(csvfile.propose(data)["mapping"])
    with server.db.tx(unscoped="test") as s:
        s.add(ImportMapping(id=ids.new_id("Map"), ownerId=jane, institution="UMB",
                            columns=mapping))  # fmt: skip
    body, ctype = _multipart(data, {"connectionId": cid, "fileName": "x" * 300}, name="cu.csv")
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 403 and r.json()["code"] == "mapping-missing"
    assert r.json()["message"] == msg.text("mapping-missing")
    with server.db.tx(unscoped="test") as s:
        s.add(ImportMapping(id=ids.new_id("Map"), ownerId=jane, institution="Credit Union",
                            columns=mapping))  # fmt: skip
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 200, r.text
    assert r.json() == {"imported": {"added": 2, "matched": 0, "changed": 0}, "kept": False}
    with server.db.read(unscoped="test") as s:
        (imp,) = s.query(Import).filter_by(accountId=aid).all()
        assert imp.format == "csv" and imp.fileName == "x" * 200


def _reading(monkeypatch) -> list:
    """The reader's jobs as they are asked for, each answered with a refusal: what is read, and
    whose file it is, is what these tests look at, not the reading."""
    from moolakata import parsing

    jobs = []

    def call(op, data, user=None, **params):
        jobs.append((op, user, params.get("mapping")))
        return {"error": "read"}

    monkeypatch.setattr(parsing, "_call", call)
    return jobs


def test_a_posted_file_is_read_as_its_account_owners_file(server, monkeypatch):
    """S9.8.4.2, S18.8: a connector's OFX or CSV file is read in the worker as the file of the
    account's owner, so the worker is started fresh between one user's file and another's."""
    from moolakata.connector import files
    from moolakata.importers.parsed import ReadError
    from moolakata.store.entities.accounts import ImportMapping

    jane = make_user(server, "jane").id
    _, a = _posting(server, jane)
    jobs = _reading(monkeypatch)
    csv = b"Date,Description,Amount\n2026-09-01,Pay,100.00\n"
    with server.db.tx(unscoped="test") as s:
        s.add(ImportMapping(id=ids.new_id("Map"), ownerId=jane, institution="UMB",
                            columns='{"date": 0}'))  # fmt: skip
    for data in (OFX, csv):
        with pytest.raises(ReadError):
            files._read(server, a, data)
    assert jobs == [("ofx", jane, None), ("csv", jane, {"date": 0})]


def test_a_posted_csvs_mapping_is_its_owners_live_one_for_a_blank_institution_too(
    server, monkeypatch
):
    """S18.8, S1.3.2: the mapping a posted CSV is read with is its owner's, not another user's
    for the same institution, and not one deleted; an account with no institution takes the
    mapping saved with none."""
    from moolakata.connector import files
    from moolakata.importers.parsed import ReadError
    from moolakata.store.entities.accounts import ImportMapping

    jane, bob = make_user(server, "jane").id, make_user(server, "bob").id
    with server.db.read(unscoped="test") as s:
        a = s.get(Account, account(server, jane, institution=None))
    jobs = _reading(monkeypatch)
    csv = b"Date,Description,Amount\n2026-09-01,Pay,100.00\n"

    def save(owner: str, columns: str, **kw) -> None:
        with server.db.tx(unscoped="test") as s:
            s.add(ImportMapping(id=ids.new_id("Map"), ownerId=owner, institution="",
                                columns=columns, **kw))  # fmt: skip

    for owner, columns, kw in (
        (bob, '{"bob": 1}', {}),
        (jane, '{"deleted": 1}', {"deletedAt": clock.now(), "deletedById": SYSTEM}),
    ):
        save(owner, columns, **kw)
        with pytest.raises(files.Refused) as e:
            files._read(server, a, csv)
        assert e.value.code == "mapping-missing", columns
    save(jane, '{"jane": 1}')
    with pytest.raises(ReadError):
        files._read(server, a, csv)
    assert jobs == [("csv", jane, {"jane": 1})]


STATEMENT = ["UMB Bank, N.A.", "Statement Period: Sep 1 - Sep 30, 2026", "Ending balance 12.00"]


def _text_layer(monkeypatch) -> list:
    """The reader's jobs as they are asked for: a PDF's text layer answered with `STATEMENT`,
    anything else (its thumbnail) as one that can't be drawn."""
    from moolakata import parsing

    jobs = []

    def call(op, data, user=None, **params):
        jobs.append((op, user))
        return {"lines": STATEMENT} if op == "text" else {"error": "draw"}

    monkeypatch.setattr(parsing, "_call", call)
    return jobs


def test_a_kept_statement_is_named_dated_and_covered_by_its_period(server, monkeypatch):
    """S1.3.3.6, S18.8: a posted PDF statement is read for its text layer and drawn as the
    account owner's file (S9.8.4.2); kept as a document dated its period's end and named by its
    institution and period, with the text layer's lines kept as read; recorded as a kept import
    covering the period, by the Connection, and only the owner's streams are told."""
    from moolakata.connector import files
    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.documents import Document

    jane = make_user(server, "jane").id
    c, a = _posting(server, jane)
    jobs = _text_layer(monkeypatch)
    told = []
    monkeypatch.setattr(
        server.events,
        "publish",
        lambda *args, **kw: args[0] in NUDGES or told.append((args, kw)),
    )
    pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    got = files.post(server, c, a, pdf, {"fileName": "umb.pdf"})
    assert got == {"imported": None, "kept": True, "repeated": False}
    assert sorted(set(jobs)) == [("text", jane), ("thumbnail", jane)]
    assert told == [(("import", {"accountId": a.id}), {"users": [jane]})]
    with server.db.read(unscoped="test") as s:
        (r,) = s.query(Document).all()
        (imp,) = s.query(Import).filter_by(accountId=a.id).all()
        (act,) = s.query(Activity).filter(Activity.via.is_not(None)).all()
    assert (r.date, r.payee) == (
        dt.date(2026, 9, 30),
        "UMB Bank, N.A. statement, Sep 1 – Sep 30, 2026",
    )
    assert (r.readStatus, r.readMethod, r.text) == ("read", "text", "\n".join(STATEMENT))
    assert (imp.format, imp.coveredFrom, imp.coveredTo) == (
        "kept",
        dt.date(2026, 9, 1),
        dt.date(2026, 9, 30),
    )
    assert (act.kind, act.subjectId, act.ownerId) == ("import.kept", a.id, jane)


def test_a_statement_is_kept_once_per_account_while_its_import_is_live(server, monkeypatch):
    """S1.3.3.6, S18.8: a statement is kept once on an account: the same file again adds
    nothing and tells no one; a different file, the same file on another account, and the
    same file after its import was deleted are each kept."""
    from moolakata.connector import files

    jane = make_user(server, "jane").id
    c, a = _posting(server, jane)
    with server.db.read(unscoped="test") as s:
        b = s.get(Account, account(server, jane, name="Savings"))
    _text_layer(monkeypatch)
    told = []
    monkeypatch.setattr(
        server.events, "publish", lambda *args, **kw: args[0] in NUDGES or told.append(args)
    )
    pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    other = pdf + b"% another statement\n"
    kept = {"imported": None, "kept": True, "repeated": False}
    assert files.post(server, c, a, pdf, {}) == kept
    assert files.post(server, c, a, pdf, {}) == {"imported": None, "kept": True, "repeated": True}
    assert len(told) == 1
    assert files.post(server, c, a, other, {}) == kept
    assert files.post(server, c, b, pdf, {}) == kept
    with server.db.tx(unscoped="test") as s:
        digest = hashlib.sha256(pdf).hexdigest()
        (first,) = s.query(Import).filter_by(accountId=a.id, fileHash=digest).all()
        first.mark_deleted(SYSTEM)
    assert files.post(server, c, a, pdf, {}) == kept
    with server.db.read(unscoped="test") as s:
        live = s.query(Import).filter(Import.deletedAt.is_(None)).all()
    assert sorted((i.accountId == a.id, i.fileHash) for i in live) == sorted(
        (on_a, hashlib.sha256(data).hexdigest())
        for on_a, data in ((True, pdf), (True, other), (False, pdf))
    )


def test_a_posted_photo_is_kept_on_the_account_unread(server, paired):
    """S18.8, S1.3.3.6: a statement as a photo is kept as it is, once, with no text layer to
    read it by."""
    from test_documents import png

    jane = make_user(server, "jane").id
    cid = connection(server, jane, driver="ofx-direct")
    aid = account(server, jane, cid)
    body, ctype = _multipart(png(), {"connectionId": cid}, name="statement.png")
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.status_code == 200, r.text
    assert r.json() == {"imported": None, "kept": True, "repeated": False}
    r = paired.call(f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype})
    assert r.json()["repeated"] is True
    c = sign_in(server, "jane")
    (got,) = c.get("/ui/api/documents").json()["items"]
    assert got["mediaType"] == "image/png" and got["readStatus"] == "off"
    assert got["date"] is None and got["payee"].endswith("statement")


def test_a_posted_file_that_moves_a_filed_years_gains_is_kept_and_listed(server, paired):
    """S2.8, S18.8: no one is there to ask, as for an upload read in the background: a sale
    the file brings into a filed year is kept, and the book lists the move since filing."""
    from test_filed_years import OFX as MISSED
    from test_filed_years import World

    try:
        w = World(server)
        w.state("filed")
        before = w.gains()
        jane = w.a.get("/ui/api/session").json()["user"]["id"]
        cid = connection(server, jane)
        aid = w.acct["Second"]["id"]
        with server.db.tx(unscoped="test") as s:
            s.get(Account, aid).connectionId = cid
        body, ctype = _multipart(MISSED.encode(), {"connectionId": cid}, name="missed.ofx")
        r = paired.call(
            f"/connector/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
        )
        assert r.status_code == 200, r.text
        assert r.json()["imported"]["added"] == 2
        assert w.gains() - before == 300 and w.listed() == 300
        # Recorded on the book as made by the Connection's owner, not System (S10.1.10.2).
        from moolakata.store.entities.taxes import TaxBookChange

        with server.db.read(unscoped="test") as s:
            assert {c.madeById for c in s.scalars(select(TaxBookChange))} == {jane}
    finally:
        clock.fix(None)


def test_a_sealed_box_opens_only_whole_and_for_its_connection(server):
    """S18.7.1, protocol §4.3: the box opens with the sealing key for the Connection it was
    sealed for; one too short to be a box, or another Connection's, doesn't open, and the
    Profile refuses as no sealed credential what can't be one, base64url or not."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    from moolakata.connector import sealed

    key = X25519PrivateKey.generate()
    box = sealed.seal(b"pw", key.public_key().public_bytes_raw(), "Conn_1")
    assert sealed.looks_sealed(box) and sealed.open_box(box, key, "Conn_1") == b"pw"
    with pytest.raises(InvalidTag):
        sealed.open_box(box, key, "Conn_2")
    short = keys.b64(b"\x00" * 59)
    assert not sealed.looks_sealed(short)
    with pytest.raises(ValueError, match="not a sealed box"):
        sealed.open_box(short, key, "Conn_1")
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    for bad in ("é" * 100, keys.b64(b"\x00" * 59), "", box + "A" * 20000):
        r = c.post(f"/ui/api/profile/connections/Conn_{jane.id}/credential", json={"sealed": bad})
        assert r.status_code == 422 and r.json()["code"] == "sealed-invalid", bad[:20]
        assert r.json()["errors"][0]["field"] == "sealed"


def test_unpairing_ends_only_its_own_connectors_connections(server, admin, paired):
    """S18.4.4: Unpair removes every live Connection of the connector it ends, and no other
    connector's. Only one connector's Connections are ever live (an end removes its own), so
    another's live one is made by hand."""
    jane = make_user(server, "jane").id
    mine = connection(server, jane)
    other = connection(server, jane, label="Jane's login on another connector")
    with server.db.tx(unscoped="test") as s:
        elsewhere = Connector(id=ids.new_id("Cnctr"), pairedById=SYSTEM, state="ended")
        s.add(elsewhere)
        s.flush()
        s.get(Connection, other).connectorId = elsewhere.id
    assert manage.unpair(server, _admin_id(server))
    with server.db.read(unscoped="test") as s:
        assert (s.get(Connection, mine).state, s.get(Connection, mine).deleted) == (
            "removed",
            True,
        )
        kept = s.get(Connection, other)
        assert (kept.state, kept.removedAt, kept.deleted) == ("new", None, False)


def test_a_report_from_an_address_other_than_the_accepted_one_is_alerted(server, paired):
    """S18.2.4.4: the first address a connector reports from is taken as known only when none
    is known yet; once an admin accepted one, a report from anywhere else is alerted, even
    with no last address kept. The two are set together, so that row is made by hand."""
    with server.db.tx(unscoped="test") as s:
        row = manage.paired(s)
        row.knownAddress, row.lastAddress, row.newAddress = "192.0.2.10", None, None
        manage._heard(s, row, "0.1.0", "198.51.100.7")
        assert (row.knownAddress, row.newAddress, row.lastAddress) == (
            "192.0.2.10",
            "198.51.100.7",
            "198.51.100.7",
        )


@pytest.mark.parametrize(
    ("rep", "said"),
    [
        ({"messageCode": "connection.statements", "messageValues": {"n": 2}},
         ("connection.statements", {"n": 2})),
        ({"messageCode": "box-older", "messageValues": {}}, ("connection.box-older", {})),
        # A value of outside words is cut, never the state refused.
        ({"messageCode": "driver-failed", "messageValues": {"kind": "E", "why": "w" * 400}},
         ("connection.driver-failed", {"kind": "E", "why": "w" * manage.VALUE_MOST})),
        # A code the server does not know, no code, or values its words cannot be made from.
        ({"messageCode": "something-new", "messageValues": {}}, None),
        ({"messageCode": None, "messageValues": {}}, None),
        ({"messageCode": "connection.statements"}, None),
        ({"messageCode": "connection.statements", "messageValues": {}}, None),
        ({"messageCode": "connection.statements", "messageValues": {"n": "two"}}, None),
        ({"messageCode": "connection.statements", "messageValues": {"n": True}}, None),
        ({"messageCode": "box-older", "messageValues": dict.fromkeys("abcdefghijk", 1)}, None),
        ({"message": "14 new"}, None),
    ],
)  # fmt: skip
def test_a_reported_state_is_said_in_the_servers_words_by_its_code(rep, said):
    """Protocol §4.2, S17.3.11: a Connection's state comes as the connector's code and values
    and is said by the server's `connection.` code; words never come, and a code or
    values it cannot say keep no message."""
    got = manage.told(rep)
    assert (None if got is None else (got.code, got.values)) == said


def test_the_states_the_server_says_are_the_ones_the_connector_reports():
    import sys

    from moolakata import paths

    if str(paths.ROOT / "connector") not in sys.path:
        sys.path.insert(0, str(paths.ROOT / "connector"))
    from moolakata_connector import texts

    assert {manage.ours_of(c) for c in texts.REPORTED} == manage.REPORTED
