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
            raise egress.Refused(f"{host} is not a host this job reaches")
        self.asked.append((host, host in typed))
        return "127.0.0.1"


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
    return {"kind": "electrum", "host": "node.lan", "port": port, "tls": tls,
            "certificate": certificate}  # fmt: skip


def node(mocks, wallet: str | None = "moolakata-0123456789abcdef", host="node.lan") -> dict:
    port = mocks.ports()["bitcoinNode"]
    return {"kind": "bitcoinNode", "host": host, "port": port, "tls": False, "user": "mk",
            "wallet": wallet}  # fmt: skip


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


def test_a_public_explorer_is_reached_over_https_only_and_is_not_typed():
    src = bitcoin.source({"source": {"kind": "esplora", "url": "https://mempool.space/api"}})
    assert src.hosts() == (frozenset({"mempool.space"}), frozenset())
    own = {"source": {"kind": "esplora", "url": "http://umbrel.local:3006/api"}}
    assert CALLS["bitcoin"].hosts(own) == CALLS["bitcoin"].typed(own) == {"umbrel.local"}
    with pytest.raises(bitcoin.Refused) as e:
        bitcoin.source({"source": {"kind": "esplora", "url": "http://mempool.space/api"}})
    assert e.value.code == "bitcoin-invalid"
    assert CALLS["bitcoin"].hosts({"source": "x"}) == frozenset()
    assert CALLS["bitcoin"].typed({"source": "x"}) == frozenset()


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
        {"source": {"kind": "electrum", "host": "node.lan", "port": 1, "tls": True,
                    "certificate": "AB"}},  # fmt: skip
        {"source": {"kind": "bitcoinNode", "host": "node.lan", "port": 1, "tls": False,
                    "user": ""}},  # fmt: skip
        {"source": {"kind": "bitcoinNode", "host": "node.lan", "port": 1, "tls": False,
                    "wallet": "../other"}},  # fmt: skip
        {"source": {"kind": "stub"}},
        {"source": {"kind": "stub", "at": "2026-10-12T16:00:00"}},
        {"source": {"kind": "stub", "at": "then"}},
        {"source": {"kind": "stub", "at": "2026-10-12T16:00:00+00:00"}, "addresses": "x"},
        {"source": {"kind": "stub", "at": "2026-10-12T16:00:00+00:00"}, "addresses": [3]},
        # A testnet address, and more than one call holds.
        {"source": {"kind": "stub", "at": "2026-10-12T16:00:00+00:00"},
         "addresses": ["tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx"]},  # fmt: skip
        {"source": {"kind": "stub", "at": "2026-10-12T16:00:00+00:00"},
         "addresses": [ADDRESS] * (bitcoin.MAX_ADDRESSES + 1)},  # fmt: skip
        # A node's read names the account's wallet.
        {"source": {"kind": "bitcoinNode", "host": "node.lan", "port": 1, "tls": False},
         "addresses": [ADDRESS]},  # fmt: skip
    ],
)
def test_a_call_that_does_not_name_its_source_and_addresses_whole_is_refused(
    server, courier, body
):
    status, out, _ = server.call(courier, "bitcoin", body)
    assert (status, out["code"]) == (403, "bitcoin-invalid"), out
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
        assert (status, out["code"], out["certificate"]) == (403, "certificate-changed", sha)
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


def test_an_electrum_server_without_tls_and_one_that_answers_another_transaction(
    server, courier
):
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
        assert (status, out["code"]) == (403, "source-failed")
        assert out["message"] == "The Electrum server's answer could not be read (ValueError)."
    finally:
        m.stop()


def file_password(server, courier, host: str, at: str = "2026-12-27T21:00:00+00:00") -> None:
    sealing = courier.store.sealing().public_key().public_bytes_raw()
    box = seal(sealing, "bitcoinPassword", host, "rpc-pass", at)
    status, out, _ = server.call(
        courier, "credential", {"setting": "bitcoinPassword", "box": box, "sealedAt": at}
    )
    assert status == 200, out


def test_a_node_is_sent_its_password_only_at_the_host_it_is_bound_to(server, courier, mocks):
    c = mocks.chain
    status, out = read(server, courier, node(mocks), [c.first])
    assert (status, out["code"], out["host"], out["bound"]) == (
        403, "needs-credential", "node.lan", None,
    )  # fmt: skip
    file_password(server, courier, "old.lan")
    status, out = read(server, courier, node(mocks), [c.first])
    assert (out["code"], out["bound"]) == ("needs-credential", "old.lan")
    assert out["message"] == (
        "The Bitcoin node's password is set for old.lan: enter it again for node.lan."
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
        explorer(page=[tx(status={"confirmed": True, "block_height": 919_403,
                                  "block_time": 1_700_000_000})]),  # fmt: skip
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
    assert (status, out["code"]) == (403, "source-failed"), out
    assert ADDRESS not in out["message"] and "mempool.space" in out["message"]
    assert server.call(courier, "status")[1]["jobs"]["bitcoin"]["outcome"] == "source-failed"


def test_a_well_formed_explorer_answer_reads_and_pages_through_confirmed_transactions(
    server, courier, answered
):
    asked = []
    first = [tx(txid=f"{i:064x}") for i in range(25)]

    def answer(r):
        asked.append(r.url.path)
        if r.url.path.endswith("/blocks/tip/height"):
            return httpx.Response(200, text="919402")
        page = [tx(txid="b" * 64, status={"confirmed": False})] if "/chain/" in r.url.path else first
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
        ({"gettransaction": decoded(vout=[{"value": 0.000000001, "n": 0,
                                           "scriptPubKey": {"address": ADDRESS}}])}, 200),
        ({"gettransaction": decoded(vout=[{"value": "1", "n": 0,
                                           "scriptPubKey": {"address": ADDRESS}}])}, 200),
        # Another transaction than the one asked for.
        ({"gettransaction": decoded(txid="d" * 64)}, 200),
        ({"gettransaction": {**WALLET_TX, "fee": "x"}}, 200),
    ],
)  # fmt: skip
def test_a_malformed_or_hostile_node_answer_is_the_sources_failure(
    server, courier, answered, over, status
):
    file_password(server, courier, "node.lan")
    answered(rpc({**NODE, **over}, status))
    st, out = read(server, courier, NODE_SOURCE, [ADDRESS])
    assert (st, out["code"]) == (403, "source-failed"), out
    assert ADDRESS not in out["message"]


def test_a_locked_courier_reads_nothing(server, courier):
    courier.lock()
    at = "2026-10-12T16:00:00+00:00"
    status, out = read(server, courier, {"kind": "stub", "at": at}, [ADDRESS])
    assert (status, out["code"]) == (423, "locked")
