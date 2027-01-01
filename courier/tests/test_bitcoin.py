"""Courier's bitcoin job (requirements S19.7.2, S1.6.2): an Esplora, an Electrum server and a
Bitcoin node answered for (the server's mocks, over real sockets on this machine, each typed
host reached at the loopback), each read into one plain shape; the node's password sent only to
the host it is bound to; an Electrum server read only under the certificate an admin confirmed;
dev mode's canned chain; and every malformed or hostile answer refused as the source's failure,
in words that name no address."""

import datetime as dt
import json

import httpx
import pytest
from calling import Server, seal
from moolakata_courier import egress
from moolakata_courier.calls import CALLS
from moolakata_courier.jobs import bitcoin, bitcoin_script, bitcoin_stub

from moolakata.dev.mocks import OTHER, TIP, Mocks


class Loopback(egress.Guard):
    """The household's network on this machine: a job's host reached at the loopback, once
    the job names it, and each asked for recorded with whether an admin typed it."""

    def __init__(self) -> None:
        super().__init__(own=())
        self.asked: list[tuple[str, bool]] = []

    def check(self, host, hosts, typed=frozenset()):
        host = host.lower().rstrip(".")
        if host not in hosts:
            raise egress.Refused("host-not-the-jobs", host=host)
        self.asked.append((host, host in typed))
        return ["127.0.0.1"]


@pytest.fixture
def mocks():
    m = Mocks(0, 0, 0, tls=True).start()
    yield m
    m.stop()


@pytest.fixture
def server(courier):
    """The server's stand-in, paired with Courier and its store open; Courier on the
    household's network."""
    s = Server()
    s.paired(courier)
    courier.guard = Loopback()
    return s


def esplora(port: int) -> dict:
    return {"kind": "esplora", "url": f"http://node.lan:{port}/api"}


def electrum(mocks, certificate: str | None = None, tls: bool = True) -> dict:
    port = mocks.ports()["electrum"]
    return {
        "kind": "electrum",
        "host": "node.lan",
        "port": port,
        "tls": tls,
        "certificate": certificate,
    }


def node(mocks, wallet: str | None = "moolakata-0123456789abcdef", host="node.lan") -> dict:
    port = mocks.ports()["bitcoinNode"]
    return {
        "kind": "bitcoinNode",
        "host": host,
        "port": port,
        "tls": False,
        "user": "mk",
        "wallet": wallet,
    }


def read(server, courier, src: dict, addresses: list[str]):
    status, out, _ = server.call(courier, "bitcoin", {"source": src, "addresses": addresses})
    return status, out


def ids(mocks) -> dict[str, str]:
    """The mock chain's transactions by what they are."""
    c = mocks.chain
    fund, spend = c.by_address[c.first]
    return {"fund": fund, "spend": spend, "later": c.by_address[c.far][0]}


def test_an_esplora_answers_each_address_in_one_plain_shape(server, courier, mocks):
    c, t = mocks.chain, ids(mocks)
    status, out = read(server, courier, esplora(mocks.ports()["esplora"]), [c.first, c.change])
    assert status == 200, out
    assert out["height"] == TIP
    assert out["addresses"] == {c.first: [t["fund"], t["spend"]], c.change: [t["spend"]]}
    spend = out["transactions"][t["spend"]]
    assert spend["inputs"] == [{"address": c.first, "sats": 50_000_000}]
    assert spend["outputs"] == [
        {"address": OTHER, "sats": 20_000_000},
        {"address": c.change, "sats": 29_999_000},
    ]
    assert spend["fee"] == 1_000 and spend["height"] == 900_100
    assert spend["time"] == 1_700_000_000 + 100_100 * 600
    # The household's own instance, typed by an admin, reached over plain HTTP.
    assert set(courier.guard.asked) == {("node.lan", True)}
    # Only what was asked: the other addresses' transactions are not in it.
    assert t["later"] not in out["transactions"]


@pytest.mark.parametrize("kind", ["esplora", "electrum", "bitcoinNode"])
def test_each_mock_source_reads_the_same_chain_to_the_same_effect_on_the_wallet(
    server, courier, mocks, kind
):
    """docs/test-plan.md's mocks, one small chain behind all three: each source read by the
    job, its answer taken by the server, gives the wallet the same transactions, nets, fees
    and depths, and leaves out an address no transaction touched."""
    from moolakata.bitcoin import sources

    c, t = mocks.chain, ids(mocks)
    unused = "bc1qnjg0jd8228aq7egyzacy8cys3knf9xvrerkf9g"  # the wallet's receive 1
    wanted = [c.first, c.change, c.far, unused]
    sha = mocks.electrum.cert_sha256
    src = {
        "esplora": esplora(mocks.ports()["esplora"]),
        "electrum": electrum(mocks, sha),
        "bitcoinNode": node(mocks),
    }[kind]
    if kind == "bitcoinNode":
        file_password(server, courier, "node.lan")
    status, out = read(server, courier, src, wanted)
    assert status == 200, out
    assert unused not in out["addresses"]
    height, txs, used = sources.check(out, wanted)
    assert used == {c.first, c.change, c.far}
    got = {
        x.txid: (x.net, x.fee, x.confirmations) for x in sources.effects(txs, height, set(wanted))
    }
    assert got == {
        t["fund"]: (50_000_000, 0, TIP - 900_000 + 1),
        t["spend"]: (-20_001_000, 1_000, TIP - 900_100 + 1),
        t["later"]: (10_000_000, 0, TIP - 919_390 + 1),
    }
    status, tested, _ = server.call(courier, "bitcoin", {"source": src, "test": True})
    assert status == 200 and tested["height"] == TIP


def test_a_public_explorer_is_reached_over_https_only_and_is_not_typed():
    src = bitcoin.source({"source": {"kind": "esplora", "url": "https://mempool.space/api"}})
    assert src.hosts() == (frozenset({"mempool.space"}), frozenset())
    own = {"source": {"kind": "esplora", "url": "http://umbrel.local:3006/api"}}
    assert CALLS["bitcoin"].hosts(own) == CALLS["bitcoin"].typed(own) == {"umbrel.local"}
    with pytest.raises(bitcoin.Refused) as e:
        bitcoin.source({"source": {"kind": "esplora", "url": "http://mempool.space/api"}})
    assert e.value.code == "explorer-https-only"
    assert CALLS["bitcoin"].hosts({"source": "x"}) == frozenset()
    assert CALLS["bitcoin"].typed({"source": "x"}) == frozenset()


# The codes a bitcoin call that does not name its source and addresses whole is refused with,
# one problem each (courier/protocol.md §7).
INVALID = {"bitcoin-addresses-not-mainnet", "bitcoin-addresses-too-many", "bitcoin-source-missing",
           "certificate-not-sha256", "esplora-address-missing", "explorer-https-only",
           "node-host-missing", "node-port-missing", "node-tls-missing", "node-user-invalid",
           "node-wallet-invalid", "node-wallet-missing", "stub-moment-missing"}  # fmt: skip
ADDRESS = "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"  # the mock wallet's first


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"source": {"kind": "ftp"}},
        {"source": {"kind": "esplora", "url": 3}},
        {"source": {"kind": "esplora", "url": "mempool.space"}},
        {"source": {"kind": "esplora", "url": "https://[bad"}},
        {"source": {"kind": "electrum", "host": "a b", "port": 1, "tls": True}},
        {"source": {"kind": "electrum", "host": "node.lan", "port": 0, "tls": True}},
        {"source": {"kind": "electrum", "host": "node.lan", "port": True, "tls": True}},
        {"source": {"kind": "electrum", "host": "node.lan", "port": 50002, "tls": "yes"}},
        {
            "source": {
                "kind": "electrum",
                "host": "node.lan",
                "port": 1,
                "tls": True,
                "certificate": "AB",
            }
        },
        {
            "source": {
                "kind": "bitcoinNode",
                "host": "node.lan",
                "port": 1,
                "tls": False,
                "user": "",
            }
        },
        {
            "source": {
                "kind": "bitcoinNode",
                "host": "node.lan",
                "port": 1,
                "tls": False,
                "wallet": "../other",
            }
        },
        {"source": {"kind": "stub"}},
        {"source": {"kind": "stub", "at": "2026-10-12T16:00:00"}},
        {"source": {"kind": "stub", "at": "then"}},
        {"source": {"kind": "stub", "at": "2026-10-12T16:00:00+00:00"}, "addresses": "x"},
        {"source": {"kind": "stub", "at": "2026-10-12T16:00:00+00:00"}, "addresses": [3]},
        # A testnet address, and more than one call holds.
        {
            "source": {"kind": "stub", "at": "2026-10-12T16:00:00+00:00"},
            "addresses": ["tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx"],
        },
        {
            "source": {"kind": "stub", "at": "2026-10-12T16:00:00+00:00"},
            "addresses": [ADDRESS] * (bitcoin.MAX_ADDRESSES + 1),
        },
        # A node's read names the account's wallet.
        {
            "source": {"kind": "bitcoinNode", "host": "node.lan", "port": 1, "tls": False},
            "addresses": [ADDRESS],
        },
    ],
)
def test_a_call_that_does_not_name_its_source_and_addresses_whole_is_refused(server, courier, body):
    status, out, _ = server.call(courier, "bitcoin", body)
    assert status == 403 and out["code"] in INVALID, out
    assert courier.guard.asked == []


def test_dev_modes_canned_chain_is_dated_from_the_servers_clock_and_reaches_nothing(
    server, courier
):
    at = "2026-10-12T16:00:00+00:00"
    wanted = [bitcoin_script.segwit_encode(0, bytes([i]) * 20) for i in range(40)]
    status, first = read(server, courier, {"kind": "stub", "at": at}, wanted)
    assert status == 200 and first["height"] == bitcoin_stub.TIP
    assert read(server, courier, {"kind": "stub", "at": at}, wanted)[1] == first
    assert courier.guard.asked == []
    got = [txid for a in wanted for txid in first["addresses"][a]]
    assert got and len(got) == len(first["transactions"])
    noon = dt.datetime(2026, 10, 12, 12, tzinfo=dt.UTC).timestamp()
    for tx in first["transactions"].values():
        assert tx["time"] < noon and tx["height"] <= bitcoin_stub.TIP
        # A block about every ten minutes back from the moment read.
        depth = (dt.datetime.fromisoformat(at).timestamp() - tx["time"]) // 600 + 1
        assert tx["height"] == bitcoin_stub.TIP - depth + 1
        spent = sum(x["sats"] for x in tx["inputs"] if x["sats"] is not None)
        if tx["fee"]:
            assert spent - sum(x["sats"] for x in tx["outputs"]) == tx["fee"]
    status, out, _ = server.call(
        courier, "bitcoin", {"source": {"kind": "stub", "at": at}, "test": True}
    )
    assert status == 200 and out["height"] == bitcoin_stub.TIP


def test_an_electrum_server_is_read_only_under_the_certificate_an_admin_confirmed(
    server, courier, mocks
):
    c, t = mocks.chain, ids(mocks)
    sha = mocks.electrum.cert_sha256
    # Test shows the certificate, to confirm, though none is trusted yet (S1.6.2.4).
    status, out, _ = server.call(courier, "bitcoin", {"source": electrum(mocks), "test": True})
    assert status == 200, out
    assert out == {"height": TIP, "server": "MoolaKata mock Electrum 1.0", "certificate": sha}
    for trusted in (None, "0" * 64):
        status, out = read(server, courier, electrum(mocks, trusted), [c.first])
        code = "certificate-untrusted" if trusted else "certificate-unconfirmed"
        assert (status, out["code"], out["certificate"]) == (403, code, sha)
    status, out = read(server, courier, electrum(mocks, sha), [c.first, c.change, c.far])
    assert status == 200, out
    assert out["addresses"] == {
        c.first: [t["fund"], t["spend"]],
        c.change: [t["spend"]],
        c.far: [t["later"]],
    }
    spend = out["transactions"][t["spend"]]
    assert spend["inputs"] == [{"address": c.first, "sats": 50_000_000}]
    assert spend["fee"] == 1_000
    assert spend["time"] == 1_700_000_000 + 100_100 * 600 and spend["height"] == 900_100
    # The coinbase's input is no one's.
    fund = out["transactions"][t["fund"]]
    assert fund["inputs"] == [{"address": OTHER, "sats": 50 * 100_000_000}]
    assert fund["fee"] == 50 * 100_000_000 - 50_000_000


def test_an_electrum_server_without_tls_and_one_that_answers_another_transaction(server, courier):
    m = Mocks(None, 0, None, tls=False).start()
    try:
        c, t = m.chain, ids(m)
        status, out = read(server, courier, electrum(m, tls=False), [c.far])
        assert status == 200 and out["addresses"] == {c.far: [t["later"]]}
        status, out, _ = server.call(
            courier, "bitcoin", {"source": electrum(m, tls=False), "test": True}
        )
        assert out["certificate"] is None
        # A transaction is what its id says.
        c.raw[t["later"]] = c.raw[t["fund"]]
        status, out = read(server, courier, electrum(m, tls=False), [c.far])
        assert status == 403
        assert (out["code"], out["values"]) == (
            "bitcoin-unread",
            {"error": "ValueError", "kind": "electrum", "host": ""},
        )
    finally:
        m.stop()


def file_password(server, courier, host: str, at: str = "2026-12-27T21:00:00+00:00") -> None:
    sealing = courier.store.sealing().public_key().public_bytes_raw()
    box = seal(sealing, "bitcoinPassword", host, "rpc-pass", at)
    status, out, _ = server.call(
        courier, "credential", {"setting": "bitcoinPassword", "box": box, "sealedAt": at}
    )
    assert status == 200, out


# A box sealed by the browser's own code (web/ui/app/courier-seal.js), to the sealing key whose
# private half is the bytes 0 to 31.
BROWSER_BOX = (
    "TcgJ31MAOoV_Kb5n_R0LK3-Qb_3o7YWn7Xn_NZLVbSuWq_l-0Ont086LhM-NzwNLUERr2jYUvEMNkhFU7WmErQxiNEQ7xSZ"
    "BrGdEZDM-dk7ykXF-fKwj2FUOnhBxTr_Njvs7Ydw3vyLGPKjXxbKX2a1j2hEX8ztq2Aw2pOGPxeBkjnKylT9WV1Ku23yKFOrT"
    "NEmgq75dU5fgATrS9p6x5WiC1jbH1ctKmgCOW9bK6js"
)


def test_a_box_the_browser_sealed_opens_in_courier():
    """S19.6.2: the browser's sealing and Courier's opening are one scheme."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from moolakata_courier.sealed import open_box

    key = X25519PrivateKey.from_private_bytes(bytes(range(32)))
    assert open_box(BROWSER_BOX, key, "bitcoinPassword") == {
        "setting": "bitcoinPassword",
        "host": "node.lan",
        "value": "sealed in a browser",
        "sealedAt": "2026-12-27T21:00:00+00:00",
    }
    with pytest.raises(ValueError):
        open_box(BROWSER_BOX, key, "smtpPassword")


def test_a_node_is_sent_its_password_only_at_the_host_it_is_bound_to(server, courier, mocks):
    c = mocks.chain
    status, out = read(server, courier, node(mocks), [c.first])
    assert (status, out["code"], out["host"], out["bound"]) == (
        403,
        "node-password-unset",
        "node.lan",
        None,
    )
    file_password(server, courier, "old.lan")
    status, out = read(server, courier, node(mocks), [c.first])
    assert out["bound"] == "old.lan"
    assert (out["code"], out["values"]) == (
        "node-password-elsewhere",
        {"host": "node.lan", "bound": "old.lan"},
    )
    assert courier.guard.asked == []  # nothing reached without it


def test_a_node_watches_each_batch_as_addr_descriptors_and_answers_its_transactions(
    server, courier, mocks
):
    c, t = mocks.chain, ids(mocks)
    file_password(server, courier, "node.lan")
    wallets = mocks.node.RequestHandlerClass.wallets
    status, out = read(server, courier, node(mocks), [c.first])
    assert status == 200, out
    imported = wallets["moolakata-0123456789abcdef"]
    assert [d["desc"].split("#")[0] for d in imported] == [f"addr({c.first})"]
    assert imported[0]["timestamp"] == 0 and len(imported[0]["desc"].split("#")[1]) == 8
    assert out["addresses"] == {c.first: [t["fund"], t["spend"]]}
    assert out["transactions"][t["spend"]]["fee"] == 1_000
    # The coins that funded it were someone else's: the node knows neither address nor amount.
    assert out["transactions"][t["fund"]]["inputs"] == [{"address": None, "sats": None}]
    # The next batch: only its own addresses imported, and only what touches them answered.
    status, out = read(server, courier, node(mocks), [c.first, c.change, c.far])
    assert status == 200, out
    assert [d["desc"].split("#")[0] for d in imported] == [
        f"addr({a})" for a in (c.first, c.change, c.far)
    ]
    assert out["addresses"][c.change] == [t["spend"]] and out["addresses"][c.far] == [t["later"]]
    status, out, _ = server.call(courier, "bitcoin", {"source": node(mocks, None), "test": True})
    assert status == 200 and out["height"] == TIP


def test_a_descriptor_carries_the_checksum_bitcoin_core_gives_it():
    # BIP 380's test vector, and the server's own reading of a descriptor's checksum.
    from moolakata.bitcoin import descriptor

    assert bitcoin_script.checksum("raw(deadbeef)") == "89f8spxm"
    desc = bitcoin_script.descriptor(ADDRESS)
    assert desc == f"addr({ADDRESS})#{descriptor.checksum(f'addr({ADDRESS})')}"
    with pytest.raises(ValueError):
        bitcoin_script.checksum("addr(é)")


class Answered(httpx.BaseTransport):
    """The internet beneath the client: each request answered by the test's function."""

    def __init__(self, guard, hosts, typed, answer):
        self.guard, self.hosts, self.typed, self.answer = guard, hosts, typed, answer

    def handle_request(self, request):
        self.guard.check(request.url.host, self.hosts, self.typed)
        return self.answer(request)


@pytest.fixture
def answered(monkeypatch):
    def network(answer):
        monkeypatch.setattr(egress, "network", lambda g, h, t: Answered(g, h, t, answer))

    return network


def tx(**over) -> dict:
    base = {
        "txid": "a" * 64,
        "status": {"confirmed": True, "block_height": 900_000, "block_time": 1_700_000_000},
        "vin": [{"prevout": {"scriptpubkey_address": OTHER, "value": 10_000}}],
        "vout": [{"scriptpubkey_address": ADDRESS, "value": 9_000}],
        "fee": 1_000,
    }
    return {**base, **over}


def explorer(tip="919402", page=None, status=200):
    def answer(r):
        if r.url.path.endswith("/blocks/tip/height"):
            return httpx.Response(200, text=tip)
        body = json.dumps(page if page is not None else [tx()])
        return httpx.Response(status, text=body, headers={"content-type": "application/json"})

    return answer


@pytest.mark.parametrize(
    "answer",
    [
        explorer(tip="nine"),
        explorer(page={"not": "a list"}),
        explorer(page=[tx(txid="zz")]),
        explorer(page=[tx(vout=[{"scriptpubkey_address": ADDRESS, "value": -1}])]),
        explorer(page=[tx(vout=[{"scriptpubkey_address": ADDRESS, "value": True}])]),
        explorer(page=[tx(vout=[{"scriptpubkey_address": ADDRESS, "value": 21 * 10**14 + 1}])]),
        explorer(page=[tx(vout=[{"scriptpubkey_address": ADDRESS, "value": 1.5}])]),
        explorer(page=[tx(vout=[{"scriptpubkey_address": "<script>", "value": 1}])]),
        explorer(
            page=[
                tx(status={"confirmed": True, "block_height": 919_403, "block_time": 1_700_000_000})
            ]
        ),
        explorer(page=[tx(status={"confirmed": True, "block_height": 1, "block_time": 5})]),
        explorer(page=[tx(status="confirmed")]),
        explorer(page=[tx(vin=[{}])]),
        explorer(page=[tx(fee=-1)]),
        explorer(page=["a" * 64]),
        explorer(status=429),
        explorer(status=500),
        lambda r: httpx.Response(302, headers={"location": "https://elsewhere.example/"}),
        lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("down")),
    ],
)
def test_a_malformed_or_hostile_explorer_answer_is_the_sources_failure(
    server, courier, answered, answer
):
    answered(answer)
    src = {"kind": "esplora", "url": "https://mempool.space/api"}
    status, out = read(server, courier, src, [ADDRESS])
    assert status == 403 and out["code"] in bitcoin.SOURCE_FAILED, out
    assert ADDRESS not in out["message"] and "mempool.space" in out["message"]
    assert server.call(courier, "status")[1]["jobs"]["bitcoin"]["outcome"] == out["code"]


def test_a_well_formed_explorer_answer_reads_and_pages_through_confirmed_transactions(
    server, courier, answered
):
    asked = []
    first = [tx(txid=f"{i:064x}") for i in range(25)]

    def answer(r):
        asked.append(r.url.path)
        if r.url.path.endswith("/blocks/tip/height"):
            return httpx.Response(200, text="919402")
        page = (
            [tx(txid="b" * 64, status={"confirmed": False})] if "/chain/" in r.url.path else first
        )
        return httpx.Response(200, json=page)

    answered(answer)
    src = {"kind": "esplora", "url": "https://mempool.space/api"}
    status, out = read(server, courier, src, [ADDRESS.upper()])
    assert status == 200, out
    # Its next page after the last confirmed one; an unconfirmed one has no block yet.
    assert asked[-1].endswith(f"/txs/chain/{24:064x}")
    assert len(out["addresses"][ADDRESS]) == 26
    assert out["transactions"]["b" * 64]["height"] is None
    assert out["transactions"]["b" * 64]["time"] is None
    assert server.call(courier, "status")[1]["jobs"]["bitcoin"]["outcome"] == "ok"


def test_an_explorers_transaction_that_touches_nothing_or_names_no_block_is_read_as_such(
    server, courier, answered
):
    """A transaction listed with no inputs or outputs pays the address nothing, and is left
    out; one confirmed in a block it does not name, or at no time, has neither, so the server
    waits for a read that says them (S1.6.2.6). A fee of 0 is the explorer's, not made up."""
    page = [
        {"txid": "a" * 64, "status": {"confirmed": False}},
        tx(txid="b" * 64, status={"confirmed": True}, fee=0),
        tx(txid="c" * 64, status={"confirmed": True, "block_height": 900_000}),
    ]
    answered(explorer(page=page))
    src = {"kind": "esplora", "url": "https://mempool.space/api/"}
    status, out = read(server, courier, src, [ADDRESS])
    assert status == 200, out
    assert out["addresses"] == {ADDRESS: ["b" * 64, "c" * 64]}
    b, c = out["transactions"]["b" * 64], out["transactions"]["c" * 64]
    assert (b["height"], b["time"], b["fee"]) == (None, None, 0)
    assert (c["height"], c["time"]) == (900_000, None)


def rpc(results: dict, status: int = 200):
    """A node answering each method from the table: a value, or an error."""

    def answer(r):
        call = json.loads(r.content)
        got = results.get(call["method"])
        if isinstance(got, Exception):
            body = {"result": None, "error": {"code": -1, "message": str(got)}, "id": "mk"}
        else:
            body = {"result": got, "error": None, "id": "mk"}
        return httpx.Response(status, json=body)

    return answer


WALLET_TX = {
    "txid": "c" * 64,
    "confirmations": 3,
    "decoded": {
        "txid": "c" * 64,
        "vin": [{"coinbase": "00"}],
        "vout": [{"value": 0.001, "n": 0, "scriptPubKey": {"address": ADDRESS}}],
    },
}
# A node whose wallet watches the address already, with one transaction paying it.
NODE = {
    "listwallets": ["w"],
    "listdescriptors": {"descriptors": [{"desc": f"addr({ADDRESS})#xxxxxxxx"}]},
    "getblockchaininfo": {"chain": "main", "blocks": 919_402},
    "listtransactions": [
        {"txid": "c" * 64, "confirmations": 3, "blockheight": 919_400, "blocktime": 1_700_000_000}
    ],
    "gettransaction": WALLET_TX,
}
NODE_SOURCE = {"kind": "bitcoinNode", "host": "node.lan", "port": 8332, "tls": True, "wallet": "w"}


def test_a_well_formed_node_answer_reads(server, courier, answered):
    file_password(server, courier, "node.lan")
    answered(rpc(NODE))
    status, out = read(server, courier, NODE_SOURCE, [ADDRESS])
    assert status == 200, out
    assert out["transactions"]["c" * 64] == {
        "height": 919_400,
        "time": 1_700_000_000,
        "inputs": [{"address": None, "sats": None}],
        "outputs": [{"address": ADDRESS, "sats": 100_000}],
        "fee": None,
    }


def test_a_nodes_import_waits_for_its_rescan_and_every_other_call_does_not(
    server, courier, answered
):
    """S1.6.2.3: the import of new addresses is answered once the node has rescanned, so it is
    waited on for IMPORT_SECONDS; every other call keeps egress's 20 seconds (S19.3.4)."""
    file_password(server, courier, "node.lan")
    waits = {}
    canned = rpc({**NODE, "listdescriptors": {"descriptors": []},
                  "importdescriptors": [{"success": True}]})  # fmt: skip

    def answer(r):
        waits[json.loads(r.content)["method"]] = r.extensions["timeout"]["read"]
        return canned(r)

    answered(answer)
    status, out = read(server, courier, NODE_SOURCE, [ADDRESS])
    assert status == 200, out
    assert waits.pop("importdescriptors") == bitcoin.IMPORT_SECONDS == 600
    assert set(waits.values()) == {egress.READ_SECONDS}
    assert {"listwallets", "listdescriptors", "listtransactions", "gettransaction"} <= set(waits)


def decoded(**over) -> dict:
    return {**WALLET_TX, "decoded": {**WALLET_TX["decoded"], **over}}


@pytest.mark.parametrize(
    "over, status",
    [
        ({"getblockchaininfo": {"chain": "test", "blocks": 5}}, 200),
        ({"getblockchaininfo": {"chain": "main", "blocks": "many"}}, 200),
        ({}, 401),
        ({"listwallets": RuntimeError("no")}, 200),
        ({"listdescriptors": {"descriptors": []}, "importdescriptors": [{"success": False}]}, 200),
        ({"listtransactions": {"not": "a list"}}, 200),
        ({"listtransactions": [{"txid": "zz", "confirmations": 1}]}, 200),
        ({"gettransaction": RuntimeError("not the wallet's")}, 200),
        # A fraction of a sat, and an amount that is no number.
        (
            {
                "gettransaction": decoded(
                    vout=[{"value": 0.000000001, "n": 0, "scriptPubKey": {"address": ADDRESS}}]
                )
            },
            200,
        ),
        (
            {
                "gettransaction": decoded(
                    vout=[{"value": "1", "n": 0, "scriptPubKey": {"address": ADDRESS}}]
                )
            },
            200,
        ),
        # Another transaction than the one asked for.
        ({"gettransaction": decoded(txid="d" * 64)}, 200),
        ({"gettransaction": {**WALLET_TX, "fee": "x"}}, 200),
    ],
)
def test_a_malformed_or_hostile_node_answer_is_the_sources_failure(
    server, courier, answered, over, status
):
    file_password(server, courier, "node.lan")
    answered(rpc({**NODE, **over}, status))
    st, out = read(server, courier, NODE_SOURCE, [ADDRESS])
    assert st == 403 and out["code"] in bitcoin.SOURCE_FAILED, out
    assert ADDRESS not in out["message"]


def test_a_locked_courier_reads_nothing(server, courier):
    courier.lock()
    at = "2026-10-12T16:00:00+00:00"
    status, out = read(server, courier, {"kind": "stub", "at": at}, [ADDRESS])
    assert (status, out["code"]) == (423, "locked")


# ---------- an Electrum server's wire, line by line


CHANGE = "bc1q8c6fshw2dlwun7ekn9qwf37cu2rn755upcp6el"  # the mock wallet's change 0


def _raw(ins, outs) -> bytes:
    b = (2).to_bytes(4, "little") + b"\x00\x01" + bytes([len(ins)])
    for txid, idx in ins:
        b += bytes.fromhex(txid)[::-1] + idx.to_bytes(4, "little") + b"\x00" + b"\xff" * 4
    b += bytes([len(outs)])
    for script, value in outs:
        b += value.to_bytes(8, "little") + bytes([len(script)]) + script
    return b + b"\x00" * len(ins) + b"\x00" * 4


def _electrum_answers():
    """An Electrum server's answers for a wallet with 0.5 BTC in at its first address, then 0.2
    sent from it, the change at its change address."""
    import hashlib

    first, change = bitcoin_script.script_of(ADDRESS), bitcoin_script.script_of(CHANGE)
    other = bitcoin_script.script_of(OTHER)
    before = _raw([("22" * 32, 0)], [(other, 60_000_000)])
    fund = _raw([(bitcoin_script.txid_of(before), 0)], [(first, 50_000_000)])
    spend = _raw([(bitcoin_script.txid_of(fund), 0)], [(other, 20_000_000), (change, 29_999_000)])
    raws = {bitcoin_script.txid_of(r): r for r in (before, fund, spend)}
    fund_id, spend_id = bitcoin_script.txid_of(fund), bitcoin_script.txid_of(spend)
    header = bytes(68) + (1_780_000_000).to_bytes(4, "little") + bytes(8)
    hist = {
        first: [{"tx_hash": fund_id, "height": 900_000}, {"tx_hash": spend_id, "height": 900_100}],
        change: [{"tx_hash": spend_id, "height": 900_100}],
    }
    by_hash = {hashlib.sha256(s).digest()[::-1].hex(): v for s, v in hist.items()}

    def answer(method, *params):
        if method == "server.version":
            return ["Fulcrum 1.11", "1.4"]
        if method == "blockchain.scripthash.get_history":
            return by_hash.get(params[0], [])
        if method == "blockchain.block.header":
            return header.hex()
        if method == "blockchain.headers.subscribe":
            return {"height": 900_105, "hex": header.hex()}
        if method == "blockchain.transaction.get":
            return raws[params[0]].hex()
        raise AssertionError(method)

    answer.ids = (fund_id, spend_id)
    return answer


class Wire:
    """An Electrum server's end of the connection: each request answered by `answer`, by its
    id, as one line; `before(request)` gives lines sent ahead of the answer, such as a header
    notice, and `reply(request, out)` the answer's own line."""

    def __init__(self, answer, before=None, reply=None, chunk=65536):
        self.answer, self.before, self.reply, self.chunk = answer, before, reply, chunk
        self.out = b""
        self.closed = False

    def sendall(self, data: bytes):
        if self.closed:
            raise OSError(9, "Bad file descriptor")
        req = json.loads(data)
        for line in (self.before or (lambda r: []))(req):
            self.out += json.dumps(line).encode() + b"\n"
        res = {
            "jsonrpc": "2.0",
            "id": req["id"],
            "result": self.answer(req["method"], *req["params"]),
        }
        if self.reply:
            res = self.reply(req, res)
        self.out += (res if isinstance(res, bytes) else json.dumps(res).encode()) + b"\n"

    def recv(self, n: int) -> bytes:
        got, self.out = self.out[: self.chunk], self.out[self.chunk :]
        return got

    def close(self):
        self.closed = True


def _electrum(wire) -> bitcoin.Electrum:
    src = bitcoin.Source("electrum", host="node.lan", port=50001, tls=False)
    e = bitcoin.Electrum(src, Loopback())
    e.sock = wire
    return e


NOTICE = {"jsonrpc": "2.0", "method": "blockchain.headers.subscribe", "params": [{"height": 1}]}


def test_a_header_notice_mid_read_is_never_taken_for_an_answer():
    """S1.6.2.3: a new block found while a wallet is read is noticed, not read as an answer."""
    pushed = []

    def before(req):
        # The tip subscribed, a block is found before the next transaction's answer.
        if req["method"] == "blockchain.transaction.get" and not pushed:
            pushed.append(req["id"])
            return [NOTICE, NOTICE]
        return []

    answer = _electrum_answers()
    wire = Wire(answer, before, chunk=40)
    out = _electrum(wire).read([ADDRESS, CHANGE])
    fund, spend = answer.ids
    assert out["addresses"] == {ADDRESS: [fund, spend], CHANGE: [spend]}
    assert out["transactions"][spend]["fee"] == 1_000 and out["height"] == 900_105
    assert out["transactions"][fund]["inputs"] == [{"address": OTHER, "sats": 60_000_000}]
    assert pushed and wire.closed


@pytest.mark.parametrize(
    "reply, words",
    [
        (lambda req, res: res | {"id": req["id"] + 7}, "answered another request"),
        (lambda req, res: res | {"id": None}, "answered another request"),
        # Only a line without an id is a notice: one with an id answers a request, naming a
        # method or not.
        (
            lambda req, res: res | {"id": req["id"] + 7, "method": "blockchain.headers.subscribe"},
            "answered another request",
        ),
        (lambda req, res: [res], "could not be read"),
        (lambda req, res: b"{not json", "could not be read"),
        (lambda req, res: res | {"result": None}, "is not what was asked"),
        (lambda req, res: res | {"result": {"height": 1}}, "is not what was asked"),
        (lambda req, res: res | {"error": {"message": "no"}}, "refused"),
    ],
)
def test_an_electrum_answer_not_to_the_request_is_refused(reply, words):
    def only_the_transactions(req, res):
        return reply(req, res) if req["method"] == "blockchain.transaction.get" else res

    e = _electrum(Wire(_electrum_answers(), reply=only_the_transactions))
    with pytest.raises(bitcoin.Failed, match=words) as got:
        e.read([ADDRESS, CHANGE])
    assert ADDRESS not in str(got.value)


def test_an_electrum_server_that_closes_or_floods_the_line_fails_the_read(monkeypatch):
    wire = Wire(_electrum_answers())
    wire.recv = lambda n: b""
    with pytest.raises(bitcoin.Failed, match="closed the connection"):
        _electrum(wire).read([ADDRESS])
    monkeypatch.setattr(egress, "MAX_ANSWER", 10)
    wire = Wire(_electrum_answers())
    wire.recv = lambda n: b"x" * 11
    with pytest.raises(bitcoin.Failed, match="must be at most"):
        _electrum(wire).read([ADDRESS])
    wire = Wire(_electrum_answers())
    wire.close()
    with pytest.raises(bitcoin.Failed, match="stopped answering"):
        _electrum(wire).read([ADDRESS])
