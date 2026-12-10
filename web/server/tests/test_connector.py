"""The MoolaKata Connector's side on the server (requirements S18.4–S18.8,
docs/connector-protocol.md): pairing from a one-time code, signed calls and signed answers,
reports and what they are answered with, sealed credentials, file posts through the import,
Settings › Connector, the address ranges of Settings › Network, and the alerts."""

import datetime as dt
import json

import pytest
from conftest import ADMIN_PW, ORIGIN, make_user, new_client, sign_in, stale
from edits import save_settings
from sqlalchemy import select

from moolakata import alerts, clock, exactjson, ids, settings
from moolakata.connector import PROTOCOL, manage
from moolakata.ids import SYSTEM
from moolakata.links import keys, signing
from moolakata.links.signing import Ed25519PrivateKey
from moolakata.store.entities.accounts import Account, Import, Transaction
from moolakata.store.entities.connector import Connection, Connector
from moolakata.store.entities.core import Activity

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
            "MK-Conn-Protocol": str(PROTOCOL),
            "MK-Conn-Version": "0.1.0-test",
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
        return self.call("/connector/v1/pair", self.pair_body(code, signed=signed))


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

    paired.call("/connector/v1/report", {"locked": False, "connections": []})
    view = admin.get("/ui/api/settings/connector").json()
    assert view["lastAddress"] == "127.0.0.1" and view["knownAddress"] == "127.0.0.1"
    moved = FakeConnector(server, TestClient(client.app, base_url=ORIGIN, client=("10.9.9.9", 1)))
    moved.key, moved.fp = paired.key, paired.fp
    assert (
        moved.call("/connector/v1/report", {"locked": False, "connections": []}).status_code == 200
    )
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
    out = fake.call("/connector/v1/report", {"locked": False, "connections": []}).json()
    assert out["connections"][0]["sealed"] is None
    r = fake.call(
        f"/connector/v1/accounts/{aid}/files",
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
    out = fake.call("/connector/v1/report", {"locked": False, "connections": []}).json()
    assert out["connections"][0]["sealed"]["ciphertext"] == "c2VhbGVk"
    assert "connector.confirmed" in [a.kind for a in activity_rows(server)]


def test_a_report_names_its_page_and_the_answer_says_whether_confirmed(server, admin, client):
    """S18.11.1, S18.11.3: the connector's page, from its reports, for Settings › Connector to
    link to (an https host and port, nothing else); the answer says whether an admin confirmed
    the pairing, which its page shows."""
    fake = FakeConnector(server, client)
    assert fake.pair(pair_code(admin)).status_code == 200

    def report(**extra) -> dict:
        r = fake.call("/connector/v1/report", {"locked": True, "connections": [], **extra})
        assert r.status_code == 200, r.text
        return r.json()

    page = "https://connector.doe.home:37374"
    assert report(page=page)["confirmed"] is False
    assert admin.get("/ui/api/settings/connector").json()["page"] == page
    for bad in (
        "http://connector.lan:37374",
        "https://u:p@connector.lan",
        "https://connector.lan/somewhere",
        "https://connector.lan:37374/?next=x",
        "https://connector.lan:port",
        "javascript:alert(1)",
        "https://",
        7,
    ):
        report(page=bad)
        assert admin.get("/ui/api/settings/connector").json()["page"] is None, bad
    assert admin.post("/ui/api/settings/connector/confirm").status_code == 200
    assert report(page=page)["confirmed"] is True
    report()  # a connector that names no page any more
    assert admin.get("/ui/api/settings/connector").json()["page"] is None


def test_pairing_takes_the_code_once_and_records_the_keys(server, admin, client):
    fake = FakeConnector(server, client)
    hello = client.get("/connector/v1/hello").json()
    assert hello["protocol"] == PROTOCOL and hello["fingerprint"] == fake.fp
    assert set(hello) == {"protocol", "fingerprint", "key"}, "unsigned: no release named"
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
    assert view["connectorVersion"] == "0.1.0-test"
    assert view["connectorProtocol"] == 1, "kept and shown beside its version (#839)"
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
        r = fake.call("/connector/v1/pair", {**body, **broken})
        assert r.status_code == 403 and r.json()["code"] == "keys-unsigned", broken
    assert fake.call("/connector/v1/pair", body).status_code == 200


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
    out = paired.call("/connector/v1/report", {"locked": False, "page": "https://c.lan:37374"})
    assert out.json()["connections"][0]["sealed"]["ciphertext"] == "c2VhbGVk"
    lying = {
        "locked": False,
        "page": "https://evil.example:37374",
        "connections": [{"id": cid, "state": "ok", "message": "fine", "signInAddress":
                         "https://api.schwabapi.com/v1/oauth/authorize?x=1"}],
    }  # fmt: skip
    r = paired.call("/connector/v1/report", lying, status=True)
    assert r.status_code == 200
    answer = r.json()
    assert answer["ok"] is True and "connections" not in answer and "removed" not in answer
    assert "Jane" not in r.text and "appKey" not in r.text
    view = admin.get("/ui/api/settings/connector").json()
    assert view["locked"] is True and view["page"] == "https://c.lan:37374"
    with server.db.read(unscoped="test") as s:
        c = s.get(Connection, cid)
        assert c.state == "new" and c.message is None and c.signInAddress is None
    for path, body in (
        (f"/connector/v1/connections/{cid}/credential/taken", {}),
        (f"/connector/v1/connections/{cid}/sign-in",
         {"address": "https://api.schwabapi.com/v1/oauth/authorize"}),
        ("/connector/v1/accounts/Acct_x/files", {}),
    ):  # fmt: skip
        r = paired.call(path, body, status=True)
        assert r.status_code == 403 and r.json()["code"] == "status-key", path
    with server.db.read(unscoped="test") as s:
        assert s.get(Connection, cid).sealedCredential == "c2VhbGVk"
    # `unpaired` is the status key's too: a connector reset for lost words has only it.
    r = paired.call("/connector/v1/unpaired", {}, status=True)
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
            "MoolaKata Connector",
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
        "This server can't read its own certificate at the address the connector reaches it at: "
        "check that address in Settings › Connector."
    )
    with server.db.read(unscoped="test") as s:
        assert manage.current(s) is None


def test_a_pairing_codes_pin_is_read_at_the_connector_address_it_carries(
    server, admin, client, monkeypatch
):
    """S18.4.1: the connector connects to the address the code carries, never the link
    address, so the certificate it pins is the one read there; a report's answer announces
    that one too (connector-protocol.md §1.2). The guard lets both addresses be read (S13.5)."""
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
    r = fake.call("/connector/v1/report", {"locked": True, "connections": []})
    assert r.status_code == 200 and r.json()["certificate"] == at_connector


def test_a_pairing_code_needs_the_address_and_expires(server, admin_client, admin, client):
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", None, SYSTEM)
    r = admin.post("/ui/api/settings/connector/pairings")
    assert r.status_code == 422 and r.json()["code"] == "no-address"
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", ORIGIN, SYSTEM)
    code = pair_code(admin)
    clock.fix(dt.datetime.now(dt.UTC) + dt.timedelta(hours=25))
    try:
        r = FakeConnector(server, client).pair(code)
    finally:
        clock.fix(None)
    assert r.status_code == 403 and r.json()["code"] == "code-used"


def test_the_hello_is_limited_by_address(server):
    # S13.7.5.4: `/connector` follows `/link`'s rules, the hello 60 a minute per address, past
    # them refused `limit`, unsigned (connector-protocol.md §7).
    with new_client(server) as c:
        answers = [c.get("/connector/v1/hello") for _ in range(61)]
    assert [r.status_code for r in answers[:60]] == [200] * 60
    assert answers[60].status_code == 429 and answers[60].json()["code"] == "limit"
    assert answers[60].headers["retry-after"]


def test_calls_are_signed_and_answers_are_signed_back(server, paired, client):
    r = paired.call("/connector/v1/report", {"locked": True, "connections": []})
    assert r.status_code == 200, r.text
    assert r.json() == {"connections": [], "removed": [], "confirmed": True}
    # Unsigned, a stranger's key, and a replay are refused (signed when there is a nonce).
    r = client.post("/connector/v1/report", json={}, headers={"Origin": ORIGIN})
    assert r.status_code == 403 and r.json()["code"] == "unsigned"
    stranger = FakeConnector(server, client)
    r = stranger.call("/connector/v1/report", {})
    assert r.status_code == 403 and r.json()["code"] == "not-paired"
    body = b"{}"
    signed = signing.sign_request(
        paired.key, "POST", "/connector/v1/report", body, paired.fp, scheme=signing.CONN
    )
    h = {**signed.headers, "Content-Type": "application/json", "MK-Conn-Protocol": "1"}
    # The call names the hash its signature covers (protocol §3.1); without it, unsigned.
    r = client.post("/connector/v1/report", content=body, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "unsigned"
    h["MK-Conn-Body-SHA256"] = signed.body_hash
    assert client.post("/connector/v1/report", content=body, headers=h).status_code == 200
    r = client.post("/connector/v1/report", content=body, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "replayed"
    r = paired.call("/connector/v1/report", {}, headers={"MK-Conn-Protocol": "9"})
    assert r.status_code == 426 and "speaks connector protocol 1" in r.json()["message"]
    # A body other than the one signed is refused, signed.
    signed = signing.sign_request(
        paired.key, "POST", "/connector/v1/report", b"{}", paired.fp, scheme=signing.CONN
    )
    h = {**signed.headers, "MK-Conn-Body-SHA256": signed.body_hash, "MK-Conn-Protocol": "1"}
    h["Content-Type"] = "application/json"
    r = client.post("/connector/v1/report", content=b'{"locked":false}', headers=h)
    assert r.status_code == 403 and r.json()["code"] == "bad-signature"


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
    files = "/connector/v1/accounts/Acct_x/files"
    stranger = FakeConnector(server, client)
    r = stranger.call(files, raw=b"x" * 1000, headers={"Content-Type": "multipart/form-data"})
    assert r.status_code == 403 and r.json()["code"] == "not-paired" and read == []
    r = paired.call(files, raw=b"x" * 1000, headers={"Content-Type": "multipart/form-data"},
                    status=True)  # fmt: skip
    assert r.status_code == 403 and r.json()["code"] == "status-key" and read == []
    # A forged signature under the paired key: refused, nothing read.
    signed = signing.sign_request(stranger.key, "POST", files, b"x", paired.fp, scheme=signing.CONN)
    h = {
        **signed.headers,
        "MK-Conn-Key": keys.b64(keys.raw_public(paired.key.public_key())),
        "MK-Conn-Body-SHA256": signed.body_hash,
        "MK-Conn-Protocol": "1",
        "Content-Type": "multipart/form-data",
    }
    r = client.post(files, content=b"x", headers=h)
    assert r.status_code == 403 and r.json()["code"] == "bad-signature" and read == []
    assert paired.call("/connector/v1/report", {}).status_code == 200 and read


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
        "/connector/v1/report",
        {
            "locked": False,
            "connections": [
                {
                    "id": cid,
                    "state": "ok",
                    "message": "14 new",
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
    assert shown["state"] == "ok" and shown["message"] == "14 new" and shown["lastRunAdded"] == 14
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
    r = paired.call(f"/connector/v1/connections/{cid}/credential/taken", {"sealedAt": "older"})
    assert r.status_code == 200
    out = paired.call("/connector/v1/report", {"locked": False, "connections": []}).json()
    assert out["connections"][0]["sealed"]["sealedAt"] == at
    r = paired.call(f"/connector/v1/connections/{cid}/credential/taken", {"sealedAt": at})
    assert r.status_code == 200
    out = paired.call("/connector/v1/report", {"locked": False, "connections": []}).json()
    assert out["connections"][0]["sealed"] is None
    r = paired.call("/connector/v1/connections/Conn_nothere/credential/taken", {})
    assert r.status_code == 404
    # A sign-in address for the owner (S18.7.1): Schwab's own page, and no other.
    page = "https://api.schwabapi.com/v1/oauth/authorize?client_id=KEY&state=s"
    r = paired.call(f"/connector/v1/connections/{cid}/sign-in", {"address": page})
    assert r.status_code == 200
    with server.db.read(unscoped="test") as s:
        c = s.get(Connection, cid)
        assert c.state == "needs-sign-in" and c.signInAddress == page
    r = paired.call(
        f"/connector/v1/connections/{cid}/sign-in", {"address": "https://schwab.evil/oauth"}
    )
    assert r.status_code == 403 and r.json()["code"] == "address-invalid"
    r = paired.call(f"/connector/v1/connections/{cid}/sign-in", {"address": "http://x"})
    assert r.status_code == 403 and r.json()["code"] == "address-invalid"
    # A report is held to the same page; one naming another keeps no address.
    for address, kept in (("https://api.schwabapi.com.example/v1/oauth/authorize", None),
                          ("https://evil.example/schwab-login", None), (page, page)):  # fmt: skip
        rep = {"id": cid, "state": "needs-sign-in", "signInAddress": address}
        paired.call("/connector/v1/report", {"locked": False, "connections": [rep]})
        with server.db.read(unscoped="test") as s:
            assert s.get(Connection, cid).signInAddress == kept, address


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
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == {"added": 1, "matched": 0, "changed": 0}
    with server.db.read(unscoped="test") as s:
        imp = s.query(Import).filter_by(accountId=aid).one()
        [kept] = s.query(ImportLeftOut).filter_by(importId=imp.id).all()
    assert (kept.date, kept.amount, kept.payee) == (dt.date(2025, 12, 15), 500, "SERVICER")
    assert kept.reason == "A loan's payment can't be dated before it starts (Jan 1, 2026)."
    alerts.evaluate(server)
    c = sign_in(server, "jane")
    got = [a for a in c.get("/ui/api/alerts").json()["open"] if a["kind"] == "import-left-out"]
    assert [a["fix"] for a in got] == ["Move the Start"]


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
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert (r.status_code, r.json()["code"], r.json()["message"]) == (
        403, "file-refused", "AAPL 18 Sep 26 150 P sold to open on Aug 3, 2026 while the "
        "account is long 1 of it. Fix the file, or record it on Positions.")  # fmt: skip
    with server.db.read(unscoped="test") as s:
        assert s.query(Transaction).filter_by(accountId=aid).count() == 1
        assert s.query(Import).filter_by(accountId=aid).count() == 0


def test_a_posted_file_goes_through_the_import_once(server, paired):
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    aid = account(server, jane, cid)
    other = account(server, jane, name="Savings")
    body, ctype = _multipart(OFX, {"connectionId": cid, "format": "ofx"})
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"imported": {"added": 2, "matched": 0, "changed": 0}, "kept": False}
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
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
        "via": "MoolaKata Connector (Jane's Schwab login)",
    }
    assert "42.37" not in json.dumps(acts)
    # An account whose sync doesn't name this Connection is refused.
    r = paired.call(
        f"/connector/v1/accounts/{other}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 403 and r.json()["code"] == "account-not-synced"
    # The hash in the meta must match.
    body, ctype = _multipart(OFX, {"connectionId": cid, "sha256": "0" * 64})
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 403 and r.json()["code"] == "file-refused"
    # A CSV with no saved mapping says so.
    body, ctype = _multipart(b"Date,Amount,Payee\n2026-09-01,-1.00,X\n", {"connectionId": cid})
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 403 and r.json()["code"] == "mapping-missing"
    # A file the reader can't make out is refused, signed (paired.call checks the
    # signature), with the reader's words, never an unsigned 500.
    broken = OFX.replace(b"<TRNAMT>-42.37", b"<TRNAMT>lots")
    body, ctype = _multipart(broken, {"connectionId": cid})
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 403 and r.json()["code"] == "file-refused" and r.json()["message"]
    # A file over Settings › Imports' size is `too-large`, signed.
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "importMaxMb", 1, SYSTEM)
    body, ctype = _multipart(OFX + b" " * (1024 * 1024), {"connectionId": cid})
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 413 and r.json()["code"] == "too-large"


def test_a_fault_in_a_connector_route_is_answered_signed(server, paired, monkeypatch):
    """Protocol §7: whatever fails in a route, the answer is a signed `server-error`,
    which the connector can tell from a forgery."""
    from moolakata.connector import manage as mk_manage

    def broken(*a, **k):
        raise RuntimeError("a bug")

    monkeypatch.setattr(mk_manage, "apply_report", broken)
    r = paired.call("/connector/v1/report", {"locked": False})  # checks the signature
    assert r.status_code == 500 and r.json()["code"] == "server-error"
    assert "a bug" not in r.text


def test_a_posted_statement_is_kept_without_reading_once(server, paired):
    jane = make_user(server, "jane").id
    cid = connection(server, jane, driver="ofx-direct")
    aid = account(server, jane, cid)
    pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    body, ctype = _multipart(pdf, {"connectionId": cid}, name="umb-2026-09.pdf")
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"imported": None, "kept": True, "repeated": False}
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.json()["repeated"] is True
    with server.db.read(unscoped="test") as s:
        imps = s.query(Import).filter_by(accountId=aid).all()
        assert len(imps) == 1 and imps[0].format == "kept"
    c = sign_in(server, "jane")
    receipts = c.get("/ui/api/receipts").json()["items"]
    assert len(receipts) == 1 and receipts[0]["payee"].endswith("statement")
    # No text layer to keep, and nothing queued: never *Reading…* until a restart (S1.3.3.6).
    assert receipts[0]["readStatus"] == "off"


def test_a_posted_statement_keeps_its_text_layer_read(server, paired):
    """S1.3.3.6, S9.8.6: a statement kept without its lines read keeps what its text layer
    gave, read and found, as an import's kept statement does; nothing waits to be read."""
    from test_reading import text_pdf

    from moolakata.receipts import reading

    jane = make_user(server, "jane").id
    cid = connection(server, jane, driver="ofx-direct")
    aid = account(server, jane, cid)
    body, ctype = _multipart(text_pdf(["UMB BANK", "QUINCEBALANCE 12.00"]), {"connectionId": cid},
                             name="umb-2026-09.pdf")  # fmt: skip
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 200, r.text
    c = sign_in(server, "jane")
    (got,) = c.get("/ui/api/receipts").json()["items"]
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
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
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
    r = paired.call("/connector/v1/report", {})
    assert r.status_code == 403 and r.json()["code"] == "not-paired"
    assert admin.post("/ui/api/settings/connector/unpair").status_code == 404
    # Pairing another replaces the one paired (S18.4.3).
    first = FakeConnector(server, client)
    assert first.pair(pair_code(admin)).status_code == 200
    second = FakeConnector(server, client)
    assert second.pair(pair_code(admin)).status_code == 200
    assert first.call("/connector/v1/report", {}).status_code == 403
    assert second.call("/connector/v1/report", {}).status_code == 200
    # And the connector's own unpair ends it here.
    assert second.call("/connector/v1/unpaired", {}).json()["state"] == "ended"
    assert admin.get("/ui/api/settings/connector").json()["state"] == "none"
    with server.db.read(unscoped="test") as s:
        assert [r.state for r in s.query(Connector).order_by(Connector.createdAt)] == [
            "ended",
            "ended",
            "ended",
        ]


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
    paired.call("/connector/v1/report", {"locked": True, "connections": []})
    alerts.evaluate(server)
    titles = [a["title"] for a in admin.get("/ui/api/alerts").json()["open"]]
    assert "The MoolaKata Connector is locked" in titles
    paired.call("/connector/v1/report", {"locked": False, "connections": []})
    alerts.evaluate(server)
    open_ = admin.get("/ui/api/alerts").json()["open"]
    assert not any("Connector" in a["title"] for a in open_)
    clock.fix(clock.now() + dt.timedelta(minutes=16))
    alerts.evaluate(server)
    open_ = admin.get("/ui/api/alerts").json()["open"]
    assert any(a["title"] == "The MoolaKata Connector hasn't been heard from" for a in open_)
    view = admin.get("/ui/api/settings/connector").json()
    assert view["silentForSeconds"] and view["silentForSeconds"] >= 60


def test_a_connection_that_needs_a_sign_in_alerts_its_owner_and_admins(server, paired, admin):
    jane = make_user(server, "jane").id
    cid = connection(server, jane)
    paired.call(
        "/connector/v1/report",
        {
            "locked": False,
            "connections": [{"id": cid, "state": "needs-sign-in", "message": "weekly"}],
        },
    )
    alerts.evaluate(server)
    c = sign_in(server, "jane")
    mine = c.get("/ui/api/alerts").json()["open"]
    assert [a["title"] for a in mine] == ["Jane's Schwab login needs a sign-in"]
    assert mine[0]["fix"] == "Sign In Again" and mine[0]["about"] == "Connection · weekly"
    # S12.11.1.1: the admins' copy names whose Connection it is.
    theirs = admin.get("/ui/api/alerts").json()["open"]
    (a,) = [a for a in theirs if a["title"] == "Jane's Schwab login needs a sign-in"]
    assert a["about"] == "Connection · Jane's · weekly"


def test_an_admin_who_owns_the_connection_is_alerted_once(server, paired, admin):
    # S12.11.2: one alert per cause; an admin who owns what failed has the owner's alert, with
    # its own way to fix it, and another admin has the admins' one.
    me = admin.get("/ui/api/session").json()["user"]
    make_user(server, "root2", admin=True)
    cid = connection(server, me["id"])
    paired.call(
        "/connector/v1/report",
        {
            "locked": False,
            "connections": [{"id": cid, "state": "needs-sign-in", "message": "weekly"}],
        },
    )
    opened = alerts.evaluate(server)
    mine = [a for a in admin.get("/ui/api/alerts").json()["open"] if "sign-in" in a["title"]]
    assert [(a["title"], a["fix"]) for a in mine] == [
        ("Jane's Schwab login needs a sign-in", "Sign In Again")
    ]
    other = sign_in(server, "root2")
    theirs = [a for a in other.get("/ui/api/alerts").json()["open"] if "sign-in" in a["title"]]
    assert [a["fix"] for a in theirs] == ["Connector Settings"]
    with server.db.read(unscoped="test") as s:
        told = sorted(u.username for a in opened for u in alerts.recipients(s, a))
    assert told == sorted([me["username"], "root2"])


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
        assert c.get("/connector/v1/hello").status_code == 404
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
    assert admin.get("/ui/api/settings/connector").json()["state"] == "pairing"


def test_unpair_ends_the_pairing_and_any_code_still_out(server, admin, client, paired):
    # After Pair, then Unpair, no connector stays paired and the code can't be used.
    code = pair_code(admin)
    assert admin.post("/ui/api/settings/connector/unpair").status_code == 200
    assert admin.get("/ui/api/settings/connector").json()["state"] in (None, "ended", "none")
    late = FakeConnector(server, client)
    assert late.pair(code).json()["code"] == "code-used"
    assert paired.call("/connector/v1/report", {"locked": False}).json()["code"] == "not-paired"


def test_a_new_address_stays_alerted_until_an_admin_accepts_it(server, admin, paired):
    # The genuine connector reporting again from its own address doesn't clear a
    # thief's (S18.5.4).
    from moolakata import alerts
    from moolakata.connector import manage

    def report(address):
        with server.db.read(unscoped="test") as s:
            row = manage.paired(s)
        manage.apply_report(server, row, {"locked": False}, "0.1.0", 1, address=address)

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
        r = fake.call("/connector/v1/pair", {**body, **broken})
        assert r.status_code == 403 and r.json()["code"] == "code-used", broken
        assert r.json()["message"] == "The pairing code was used, expired or withdrawn."
    for broken in (
        {"sealingKey": keys.b64(b"\x11" * 31)},
        {"sealingKey": "é"},
        {"sealingKey": None},
        {"statusKey": ""},
        {"statusKey": keys.b64(b"\x11" * 33)},
        {"statusKey": 7},
    ):
        r = fake.call("/connector/v1/pair", {**body, **broken})
        assert r.status_code == 403 and r.json()["code"] == "keys-invalid", broken
        assert r.json()["message"] == (
            "The connector's keys can't be read; update the connector and pair again."
        )
    missing = {k: v for k, v in body.items() if k != "statusKey"}
    assert fake.call("/connector/v1/pair", missing).json()["code"] == "keys-invalid"
    for broken, code_ in (
        ({"sealingSignature": "é"}, "sealing-unsigned"),
        ({"sealingSignature": None}, "sealing-unsigned"),
        ({"statusSignature": "é"}, "keys-unsigned"),
        ({"actionSignature": keys.b64(b"\x00" * 10)}, "keys-unsigned"),
    ):
        r = fake.call("/connector/v1/pair", {**body, **broken})
        assert r.status_code == 403 and r.json()["code"] == code_, broken
    assert admin.get("/ui/api/settings/connector").json()["state"] == "pairing"
    # Copied with its lines broken (a terminal's wrap), the code is still the code.
    spread = {**body, "code": code[:20] + "\n  " + code[20:] + " "}
    assert fake.call("/connector/v1/pair", spread).status_code == 200


def test_confirm_and_accept_need_a_paired_connector_and_keep_the_first_confirmation(
    server, admin, client
):
    """S18.4.3, S18.2.4.4: with nothing paired, or only a code out, Confirm and Accept are
    `not-found`; a second Confirm keeps who confirmed first and when."""
    for path in ("confirm", "accept-address"):
        r = admin.post(f"/ui/api/settings/connector/{path}")
        assert r.status_code == 404 and r.json()["code"] == "not-found", path
        assert r.json()["detail"] == "No connector is paired."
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
        r = paired.call("/connector/v1/report", body)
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
    # A sign-in address that isn't one is kept as none.
    for address in ("https://[::1/v1/oauth/authorize", "https://api.schwabapi.com:x/v1/oauth/authorize",
                    "https://api.schwabapi.com/v1/oauth/authorize" + "x" * 2000, 7):  # fmt: skip
        report({"state": "needs-sign-in", "signInAddress": address})
        assert kept().signInAddress is None, address
    # Entries that aren't a Connection's, and a list that isn't one, are passed over.
    for connections in (["x", 5, None, [cid]], 5, "x", {"id": cid}, None):
        r = paired.call("/connector/v1/report", {"locked": False, "connections": connections})
        assert r.status_code == 200, (connections, r.text)
        assert r.json()["connections"][0]["id"] == cid
    assert kept().state == "needs-sign-in"


def test_a_report_is_unlocked_only_when_it_says_locked_false(server, paired, admin):
    """Protocol §4.2, S18.5.1: a sealed box goes only to a connector that reports
    `"locked": false` in as many words; a report without it, or with null or any other
    value, is read as locked, and nothing sealed is handed over."""
    jane = make_user(server, "jane").id
    connection(server, jane)

    def sealed(**body) -> bool:
        r = paired.call("/connector/v1/report", {"connections": [], **body})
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
        r = paired.call("/connector/v1/report", {"locked": False, **body})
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
        r = paired.call("/connector/v1/report", {"locked": True}, status=True)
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
    r = paired.call("/connector/v1/connections/Conn_nothere/sign-in", {"address": page})
    assert r.status_code == 404 and r.json()["code"] == "not-found"
    assert r.json()["message"] == "No such Connection."
    for address in ("https://[::1/v1/oauth/authorize", "https://api.schwabapi.com:x/v1/oauth"):
        r = paired.call(f"/connector/v1/connections/{cid}/sign-in", {"address": address})
        assert r.status_code == 403 and r.json()["code"] == "address-invalid", address
    # One of 2000 characters or more is refused, never cut to fit: cut, it is no address.
    long = page + "&state=" + "s" * (2000 - len(page) - 7)
    r = paired.call(f"/connector/v1/connections/{cid}/sign-in", {"address": long})
    assert r.status_code == 403 and r.json()["code"] == "address-invalid"
    assert r.json()["message"] == "The address must be under 2000 characters."
    r = paired.call(f"/connector/v1/connections/{cid}/sign-in", {"address": long[:-1]})
    assert r.status_code == 200
    with server.db.read(unscoped="test") as s:
        assert s.get(Connection, cid).signInAddress == long[:-1]
    with server.db.tx(unscoped="test") as s:
        s.get(Connection, cid).signInAddress = None
    other = connection(server, jane, label="Jane's UMB", driver="ofx-direct")
    r = paired.call(f"/connector/v1/connections/{other}/sign-in", {"address": page})
    assert r.status_code == 403 and r.json()["code"] == "address-invalid", "no page of its own"
    with server.db.read(unscoped="test") as s:
        assert s.get(Connection, cid).signInAddress is None
        assert s.get(Connection, other).signInAddress is None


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
    files = f"/connector/v1/accounts/{aid}/files"

    def post(body: bytes, ctype: str):
        return paired.call(files, raw=body, headers={"Content-Type": ctype})

    def part(name: str, data: bytes) -> bytes:
        head = f'--b\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
        return head.encode() + data + b"\r\n"

    meta = json.dumps({"connectionId": cid}).encode()
    mp, end = "multipart/form-data; boundary=b", b"--b--\r\n"
    not_both = "A file post carries a file part and a meta part."
    # A post that isn't multipart is refused by the gate before its body is read
    # (connector-protocol.md §1.4).
    for ctype in ("application/x-ofx", ""):
        r = post(OFX, ctype)
        assert (r.status_code, r.json()["code"]) == (415, "type-unsupported"), ctype
    for body, ctype, words in (
        (part("file", OFX) + part("meta", b"{not json") + end, mp, "The meta part isn't JSON."),
        (part("file", OFX) + end, mp, not_both),
        (part("file", OFX) + part("meta", b"[1]") + end, mp, not_both),
        (part("file", b"") + part("meta", meta) + end, mp, not_both),
        (part("meta", meta) + end, mp, not_both),
        (part("file", OFX) + part("meta", meta) + end, "multipart/form-data", not_both),
        (*_multipart(b"\x00\x01\x02 just bytes", {"connectionId": cid}, name="x.bin"),
         "Not a file MoolaKata imports (OFX, QFX, CSV, a statement)."),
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
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 403 and r.json()["code"] == "mapping-missing"
    assert r.json()["message"] == (
        "The account has no saved CSV mapping: import one file by hand first."
    )
    with server.db.tx(unscoped="test") as s:
        s.add(ImportMapping(id=ids.new_id("Map"), ownerId=jane, institution="Credit Union",
                            columns=mapping))  # fmt: skip
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"imported": {"added": 2, "matched": 0, "changed": 0}, "kept": False}
    with server.db.read(unscoped="test") as s:
        (imp,) = s.query(Import).filter_by(accountId=aid).all()
        assert imp.format == "csv" and imp.fileName == "x" * 200


def test_a_posted_photo_is_kept_on_the_account_unread(server, paired):
    """S18.8, S1.3.3.6: a statement as a photo is kept as it is, once, with no text layer to
    read it by."""
    from test_receipts import png

    jane = make_user(server, "jane").id
    cid = connection(server, jane, driver="ofx-direct")
    aid = account(server, jane, cid)
    body, ctype = _multipart(png(), {"connectionId": cid}, name="statement.png")
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"imported": None, "kept": True, "repeated": False}
    r = paired.call(
        f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
    )
    assert r.json()["repeated"] is True
    c = sign_in(server, "jane")
    (got,) = c.get("/ui/api/receipts").json()["items"]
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
            f"/connector/v1/accounts/{aid}/files", raw=body, headers={"Content-Type": ctype}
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
