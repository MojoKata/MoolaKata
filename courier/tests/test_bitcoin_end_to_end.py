"""Wallets read through Courier from a real MoolaKata (requirements S1.6.2, S19.7.2, S19.10.3):
the server derives each wallet's addresses and sends them in batches until the gap limit, the
descriptor never leaving it; Courier reads the server's mock Esplora, Electrum server and Bitcoin
node over real sockets on this machine; the node's password is sealed for Courier, bound to its
host and cleared when the host changes; an Electrum server is read only under the certificate an
admin confirmed; and with no Courier, no wallet is read and every screen that reads one says so."""

import datetime as dt

import pytest
from calling import seal
from edits import make, save_settings, wallet
from moolakata_courier import keys as courier_keys
from moolakata_courier.jobs import bitcoin as job
from test_bitcoin import Loopback
from test_end_to_end import at, paired  # noqa: F401

from moolakata import settings
from moolakata.bitcoin import sync
from moolakata.courier import manage
from moolakata.dev.mocks import Mocks
from moolakata.dev.seed_wallets import TEST_ZPUB
from moolakata.ids import SYSTEM


@pytest.fixture
def mocks():
    m = Mocks(0, 0, 0, tls=True).start()
    yield m
    m.stop()


@pytest.fixture
def jane(server):
    from server_conftest import make_user, sign_in

    make_user(server, "jane")
    return sign_in(server, "jane")


def _wallet(jane) -> str:
    wid = make(jane, "Acct", name="Cold storage", type="crypto-wallet").json()["id"]
    assert wallet(jane, wid, TEST_ZPUB).status_code == 200
    return wid


@pytest.fixture
def reads(courier, paired, monkeypatch):  # noqa: F811
    """Courier on the household's network, each batch it is asked for kept."""
    courier.guard = Loopback()
    batches: list[list[str]] = []
    run = job.run

    def kept(c, body):
        if not body.get("test"):
            batches.append(list(body.get("addresses") or []))
        return run(c, body)

    from moolakata_courier.calls import CALLS, Call

    entry = CALLS["bitcoin"]
    monkeypatch.setitem(CALLS, "bitcoin", Call("bitcoin", kept, job=True, hosts=entry.hosts,
                                                 typed=entry.typed))  # fmt: skip
    return batches


def _holds(jane, wid: str) -> str:
    held = jane.get(f"/ui/api/accounts/{wid}/holdings").json()["holdings"]
    assert [h["symbol"] for h in held] == ["BTC"]
    return str(held[0]["quantity"])


def test_a_wallet_is_read_from_an_esplora_in_batches_until_the_gap_limit(
    server, admin_client, jane, mocks, reads
):
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "bitcoinSource", "esplora", SYSTEM)
        url = f"http://node.lan:{mocks.ports()['esplora']}/api"
        settings.put(s, "bitcoinEsploraUrl", url, SYSTEM)
    wid = _wallet(jane)
    r = jane.post(f"/ui/api/accounts/{wid}/wallet/sync")
    assert r.status_code == 200, r.text
    assert r.json()["recorded"] == 3 and r.json()["wallet"]["waitsForCourier"] is False
    assert _holds(jane, wid) == "0.39999"
    # The gap on both chains first; then only what the used ones derived past it: receive 19
    # used, 20 more; change 0 used, one more. Nothing used past those: no third batch.
    assert [len(b) for b in reads] == [40, 21]
    assert not set(reads[0]) & set(reads[1])
    c = mocks.chain
    assert {c.first, c.change, c.far} <= set(reads[0])
    # Only addresses: no key, no descriptor, no derivation.
    assert not any("pub" in a or "/" in a for b in reads for a in b)
    # Settings › Courier names the explorer, with the job's last call as its status says it.
    manage.check(server)
    hosts = admin_client.get("/ui/api/settings/courier").json()["hosts"]
    row = next(h for h in hosts if h["host"] == "node.lan")
    assert row["section"] == "/ui/settings/bitcoin" and row["outcome"] == "ok"


def _sealed(admin_client, host: str, value="rpc-pass", minute=0) -> dict:
    """The node's password as Settings › Bitcoin's save carries it: sealed in the browser for
    Courier and `host` (S19.6.2)."""
    view = admin_client.get("/ui/api/settings/courier").json()
    sealing = courier_keys.unb64(view["sealingKey"])
    sealed_at = dt.datetime(2026, 12, 27, 21, minute, tzinfo=dt.UTC).isoformat()
    box = seal(sealing, "bitcoinPassword", host, value, sealed_at)
    return {"box": box, "host": host, "sealedAt": sealed_at}


def test_a_wallet_is_read_from_a_node_with_its_password_sealed_for_courier(
    server, admin_client, jane, courier, mocks, reads
):
    node = {
        "bitcoinSource": "bitcoinNode",
        "bitcoinNodeHost": "node.lan",
        "bitcoinNodePort": mocks.ports()["bitcoinNode"],
        "bitcoinNodeTls": False,
        "bitcoinRpcUser": "mk",
    }
    assert save_settings(admin_client, node).status_code == 200
    wid = _wallet(jane)
    # Without its password, the node is not asked, and the wallet's read says what to do.
    r = jane.post(f"/ui/api/accounts/{wid}/wallet/sync")
    assert (r.status_code, r.json()["code"]) == (502, "source-failed")
    assert "password is not set" in r.json()["detail"]
    # Sealed for another host than the save names: the whole save refused, at the password.
    r = save_settings(admin_client, {"bitcoinRpcUser": "other", "bitcoinPassword":
                                     _sealed(admin_client, "other.lan")})  # fmt: skip
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
        ("bitcoinPassword", "host-changed")
    ]
    with server.db.read(unscoped="test") as s:
        assert settings.get(s, "bitcoinRpcUser") == "mk", "all or nothing"
    for bad in ("rpc-pass", {"box": "x"}, {"box": "x", "host": "node.lan", "sealedAt": "then"}):
        r = save_settings(admin_client, {"bitcoinPassword": bad})
        assert r.json()["errors"][0]["code"] == "box-invalid", bad
    # The route for a credential bound to a fixed host takes none whose host is a field.
    url = "/ui/api/settings/courier/credentials/bitcoinPassword"
    assert admin_client.post(url, json=_sealed(admin_client, "node.lan")).status_code == 404
    r = save_settings(admin_client, {"bitcoinPassword": _sealed(admin_client, "node.lan")})
    assert r.status_code == 200, r.text
    assert "rpc-pass" not in r.text and "box" not in r.text
    manage.check(server)
    assert courier.store.credential("bitcoinPassword").host == "node.lan"
    assert jane.post(f"/ui/api/accounts/{wid}/wallet/sync").json()["recorded"] == 3
    assert _holds(jane, wid) == "0.39999"
    # The node's own wallet watches the addresses sent, as addr() descriptors.
    with server.db.read(unscoped="test") as s:
        from moolakata.store.entities.accounts import Account

        name = s.get(Account, wid).bitcoinNodeWallet
    watched = mocks.node.RequestHandlerClass.wallets[name]
    assert len(watched) == 61 and all(d["desc"].startswith("addr(") for d in watched)
    # A new host and its password in one save: both taken, the password bound to the new host.
    r = save_settings(admin_client, {"bitcoinNodeHost": "node2.lan",
                                     "bitcoinPassword": _sealed(admin_client, "node2.lan",
                                                                "pw-2", 1)})  # fmt: skip
    assert r.status_code == 200, r.text
    manage.check(server)
    held = courier.store.credential("bitcoinPassword")
    assert (held.host, held.value) == ("node2.lan", "pw-2")
    # A new host alone clears the password, here and in Courier, so it is typed again for it.
    assert save_settings(admin_client, {"bitcoinNodeHost": "node3.lan"}).status_code == 200
    creds = admin_client.get("/ui/api/settings/courier").json()["credentials"]
    assert [c for c in creds if c["setting"] == "bitcoinPassword"] == []
    assert courier.store.credential("bitcoinPassword") is None
    # Saved as none, it is cleared too.
    r = save_settings(admin_client, {"bitcoinNodeHost": "node.lan",
                                     "bitcoinPassword": _sealed(admin_client, "node.lan",
                                                                "pw-3", 2)})  # fmt: skip
    assert r.status_code == 200
    manage.check(server)
    assert courier.store.credential("bitcoinPassword").value == "pw-3"
    assert save_settings(admin_client, {"bitcoinPassword": None}).status_code == 200
    assert courier.store.credential("bitcoinPassword") is None


def test_an_electrum_server_is_read_once_its_certificate_is_confirmed(
    server, admin_client, jane, mocks, reads
):
    assert save_settings(admin_client, {
        "bitcoinSource": "electrum",
        "bitcoinNodeHost": "node.lan",
        "bitcoinNodePort": mocks.ports()["electrum"],
        "bitcoinNodeTls": True,
    }).status_code == 200  # fmt: skip
    wid = _wallet(jane)
    sha = mocks.electrum.cert_sha256
    r = admin_client.post("/ui/api/settings/bitcoin/test")
    assert r.status_code == 200, r.text
    assert r.json()["answer"] == (
        f"MoolaKata mock Electrum 1.0 answered: block 919,402 · certificate SHA-256 {sha} "
        "(not trusted yet: confirm it)"
    )
    # Not read until an admin confirms it; the hourly read keeps the one it showed.
    with pytest.raises(sync.SourceError, match="confirm the Electrum server's certificate"):
        sync.sync_all(server)
    assert admin_client.get("/ui/api/settings/bitcoin").json()["certificateOffered"] == sha
    r = admin_client.post("/ui/api/settings/bitcoin/certificate", json={"sha256": sha})
    assert r.status_code == 200
    assert jane.post(f"/ui/api/accounts/{wid}/wallet/sync").json()["recorded"] == 3


def test_with_no_courier_no_wallet_is_read_and_each_screen_says_so(server, admin_client, jane):
    """S19.10.3: no Courier paired, no wallet is read: Check Now is refused saying why, the
    hourly read waits without failing, and Settings › Bitcoin and the wallet say it waits."""
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "bitcoinSource", "esplora", SYSTEM)
    wid = _wallet(jane)
    assert jane.get(f"/ui/api/accounts/{wid}/wallet").json()["waitsForCourier"] is True
    r = jane.post(f"/ui/api/accounts/{wid}/wallet/sync")
    assert (r.status_code, r.json()["code"]) == (409, "courier-not-paired")
    assert r.json()["detail"] == "Courier is not paired: pair it in Settings › Courier."
    assert sync.sync_all(server) is None
    assert admin_client.get("/ui/api/settings/bitcoin").json()["courier"] is False
    r = admin_client.post("/ui/api/settings/bitcoin/test")
    assert (r.status_code, r.json()["code"]) == (409, "courier-not-paired")


def test_a_courier_out_of_reach_is_the_wallets_failure_naming_courier(
    server,
    jane,
    listening,
    paired,  # noqa: F811
):
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "bitcoinSource", "esplora", SYSTEM)
    wid = _wallet(jane)
    listening.stop()
    r = jane.post(f"/ui/api/accounts/{wid}/wallet/sync")
    assert (r.status_code, r.json()["code"]) == (502, "source-failed")
    assert r.json()["detail"].startswith("Courier could not be reached")
