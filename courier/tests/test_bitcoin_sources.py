"""Each explorer's and node's answers, read by Courier's bitcoin job (requirements S1.6.2,
S19.7.2), case by case, as the server read them before the job was Courier's: what each source
says is read into the plain shape, every failure is the source's own in words that never name an
address, and the plain shape gives the server the same effect on a wallet (its net, fee, depth,
date and the addresses it touched) as each source's reading did. The effect is the server's own
work (`moolakata.bitcoin.sources.effects`), run here on Courier's answer."""

import base64
import datetime as dt
import hashlib
import io
import json
import ssl
from decimal import Decimal

import httpx
import pytest
from moolakata_courier import egress
from moolakata_courier.calls import CALLS
from moolakata_courier.jobs import bitcoin, bitcoin_script
from moolakata_courier.jobs.bitcoin import Failed, Source
from moolakata_courier.jobs.bitcoin_stub import Stub
from moolakata_courier.signing import Refused
from test_bitcoin import NOTICE, Wire

from moolakata.bitcoin import sources as server

FIRST = "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"  # receive 0
SECOND = "bc1qnjg0jd8228aq7egyzacy8cys3knf9xvrerkf9g"  # receive 1
CHANGE = "bc1q8c6fshw2dlwun7ekn9qwf37cu2rn755upcp6el"  # change 0
SOMEONE = "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"  # an address of someone else's
OTHER = bitcoin_script.script_of(SOMEONE)


def effects(out: dict, mine) -> dict[str, server.Tx]:
    """Courier's answer as the server takes it: checked, then each transaction's effect on the
    wallet whose addresses are `mine`."""
    height, txs, _ = server.check(out, list(mine))
    return {t.txid: t for t in server.effects(txs, height, set(mine))}


class Http:
    """An explorer's or a node's HTTP answers: `answer` gives a response, or an error raised."""

    def __init__(self, answer):
        self.answer = answer
        self.asked: list = []
        self.bodies: list = []
        self.headers: dict = {}

    def get(self, url):
        self.asked.append(url)
        return self._out(self.answer(url))

    def post(self, url, json, timeout=None):
        self.asked.append((url, json["method"], json["params"]))
        self.bodies.append(json)
        return self._out(self.answer(json["method"], json["params"]))

    @staticmethod
    def _out(r):
        if isinstance(r, Exception):
            raise r
        return r


def _esplora(answer, url="https://mempool.space/api") -> bitcoin.Esplora:
    e = bitcoin.Esplora(bitcoin.source({"source": {"kind": "esplora", "url": url}}), None)
    e.client = Http(answer)
    return e


def _node(answer, password="pw", **src) -> bitcoin.BitcoinNode:  # noqa: S107 - a test's
    s = {"host": "node.lan", "port": 8332, "tls": False, "wallet": "moolakata-0a1b", **src}
    node = bitcoin.BitcoinNode(Source("bitcoinNode", **s), egress.Guard(own=()), password)
    node.client = Http(answer)
    return node


def _rpc(result) -> httpx.Response:
    return httpx.Response(200, json={"result": result, "error": None, "id": "mk"})


# ---------- choosing a source


def test_each_kind_is_its_own_reader_and_an_own_node_needs_its_host():
    from moolakata_courier.jobs import bitcoin_stub

    class Stand:
        guard = egress.Guard(own=())

    assert isinstance(bitcoin.reader(Stand, Source("esplora", url="https://x.example")),
                      bitcoin.Esplora)  # fmt: skip
    assert isinstance(bitcoin.reader(Stand, Source("electrum", host="node.lan", port=1)),
                      bitcoin.Electrum)  # fmt: skip
    stub = Source("stub", at=dt.datetime.now(dt.UTC))
    assert isinstance(bitcoin.reader(Stand, stub), bitcoin_stub.Stub)
    # Dev mode's stub reaches no host at all, and names itself so in a failure's words.
    assert stub.hosts() == (frozenset(), frozenset()) and stub.said() == {
        "kind": "stub",
        "host": "",
    }
    body = {"source": {"kind": "stub", "at": "2026-10-12T16:00:00+00:00"}}
    assert CALLS["bitcoin"].hosts(body) == CALLS["bitcoin"].typed(body) == set()
    for kind in ("electrum", "bitcoinNode"):
        with pytest.raises(Refused) as e:
            bitcoin.source({"source": {"kind": kind, "port": 1, "tls": True}})
        assert e.value.code == "node-host-missing"
    # The server's side: no host, nothing to reach.
    assert server.Config(esploraUrl="/api").hosts() == ([], [])
    assert server.Config(kind="bitcoinNode").hosts() == ([], [])


@pytest.mark.parametrize(
    "url, named",
    [
        ("https://mempool.space/api", False),
        ("https://API.Mempool.space/api", False),
        ("https://api.blockstream.info/api", False),
        ("https://mymempool.space/api", True),
        ("https://esplora.lan/api", True),
    ],
)
def test_a_public_explorer_or_its_own_subdomain_is_no_host_an_admin_named(url, named):
    # S19.3.4: an explorer of the household's own is a typed host, which the guard lets reach
    # the LAN; a public one, or any of its subdomains, never is. A host that only ends in a
    # public one's name is another host.
    host = url.split("/")[2].lower()
    hosts, typed = bitcoin.source({"source": {"kind": "esplora", "url": url}}).hosts()
    assert (hosts, typed) == ({host}, {host} if named else set())
    assert server.Config(esploraUrl=url).hosts() == ([host], [host] if named else [])


@pytest.mark.parametrize(
    "url",
    [
        "https://[::1",  # a port that is no number
        "https://\x00/",  # a character no address holds
        "https://xn--/",  # a host IDNA refuses
        "ftp://esplora.lan/api",
        "https:///api",
    ],
)
def test_an_explorers_address_that_does_not_parse_is_refused(url):
    with pytest.raises(Refused) as e:
        bitcoin.source({"source": {"kind": "esplora", "url": url}})
    assert e.value.code == "esplora-address-missing"


@pytest.mark.parametrize(
    "value, sats",
    [
        (Decimal("0.001"), 100_000),
        (1, 100_000_000),
        (Decimal("0"), 0),
        (Decimal("20999999.9769"), 2_099_999_997_690_000),
        (Decimal("0.000000001"), ValueError),  # a fraction of a sat
        (True, ValueError),
        ("1", ValueError),
        (0.001, ValueError),  # a float, which would lose a sat: never read so
        (Decimal("1E+999999999"), ArithmeticError),  # past the decimal's range
    ],
)
def test_a_nodes_amount_in_bitcoin_is_read_as_whole_sats(value, sats):
    # S1.6.4: a node's amounts are BTC, read from its JSON as decimals.
    if isinstance(sats, type):
        with pytest.raises(sats):
            bitcoin._btc(value)
    else:
        assert bitcoin._btc(value) == sats


@pytest.mark.parametrize(
    "spk, address",
    [
        ({"address": FIRST}, FIRST),
        ({"addresses": [FIRST]}, FIRST),  # as Bitcoin Core before 22 names it
        ({"addresses": [FIRST, SECOND]}, None),  # bare multisig: no one address
        ({"addresses": FIRST}, None),
        ({"type": "nulldata"}, None),  # OP_RETURN
        (None, None),
    ],
)
def test_a_nodes_output_names_its_address_in_either_form_bitcoin_core_wrote(spk, address):
    assert bitcoin._node_address({"value": 0, "scriptPubKey": spk}) == address


# ---------- Esplora


def test_esplora_gives_the_tip_as_text_as_mempool_space_does():
    e = _esplora(lambda url: httpx.Response(200, text="919402"))
    assert e.test() == {"height": 919_402, "server": None, "certificate": None}


def test_an_explorers_answer_without_a_content_type_is_read_as_text():
    e = _esplora(lambda url: httpx.Response(200, content=b"919402"))
    assert e.test()["height"] == 919_402


@pytest.mark.parametrize(
    "url, base",
    [
        ("https://esplora.lan/api/", "https://esplora.lan/api"),
        ("https://esplora.lan/api//", "https://esplora.lan/api"),
        ("http://192.168.1.20:3002/", "http://192.168.1.20:3002"),
        ("https://esplora.lan/BOX/", "https://esplora.lan/BOX"),
    ],
)
def test_an_explorers_address_is_asked_without_its_trailing_slashes(url, base):
    e = _esplora(lambda url: httpx.Response(200, text="7"), url)
    e.test()
    assert e.client.asked == [base + "/blocks/tip/height"]


def _read(t: dict, tip: int = 900_009) -> server.Tx:
    """The one transaction an explorer lists for FIRST, read by Courier and taken by the
    server."""

    def answer(url):
        if url.endswith("/blocks/tip/height"):
            return httpx.Response(200, text=str(tip))
        return httpx.Response(200, json=[t])

    (got,) = effects(_esplora(answer).read([FIRST]), [FIRST, CHANGE]).values()
    return got


@pytest.mark.parametrize(
    "status",
    [
        {"confirmed": False, "block_time": 1_780_000_000},
        {"confirmed": True, "block_height": 900_000},
    ],
)
def test_a_transaction_is_dated_only_when_confirmed_with_its_blocks_time(status):
    t = {"txid": "ab" * 32, "status": status, "vout": [{"scriptpubkey_address": FIRST, "value": 5}]}
    assert _read(t).confirmedAt is None


def test_a_transactions_depth_counts_its_own_block_up_to_the_tip():
    t = {
        "txid": "ab" * 32,
        "status": {"confirmed": True, "block_height": 900_000, "block_time": 1_780_000_000},
        "vout": [{"scriptpubkey_address": FIRST, "value": 5}],
    }
    got = _read(t)
    assert got.confirmations == 10
    assert got.confirmedAt == dt.datetime.fromtimestamp(1_780_000_000, dt.UTC)


def test_a_transaction_listed_without_inputs_or_outputs_touches_nothing():
    def answer(url):
        if url.endswith("height"):
            return httpx.Response(200, text="1")
        return httpx.Response(200, json=[{"txid": "ab" * 32, "status": {"confirmed": False}}])

    out = _esplora(answer).read([FIRST])
    assert out["transactions"] == {} and out["addresses"] == {}


def test_a_transaction_paid_from_the_addresses_has_the_explorers_fee_even_none():
    # A miner may take a transaction that pays no fee: its fee is 0, not made up.
    t = {
        "txid": "ab" * 32,
        "status": {"confirmed": False},
        "vin": [{"prevout": {"scriptpubkey_address": FIRST, "value": 10_000}}],
        "vout": [{"scriptpubkey_address": CHANGE, "value": 10_000}],
        "fee": 0,
    }
    got = _read(t)
    assert (got.net, got.fee, got.addresses) == (0, 0, {FIRST, CHANGE})
    alone = effects(
        _esplora(
            lambda url: (
                httpx.Response(200, text="1")
                if url.endswith("height")
                else httpx.Response(200, json=[t])
            )
        ).read([FIRST]),
        [FIRST],
    )
    (t1,) = alone.values()
    assert (t1.net, t1.fee, t1.addresses) == (-10_000, 0, {FIRST})


def test_esplora_pages_an_addresses_confirmed_transactions_25_at_a_time():
    def tx(i, confirmed=True):
        status = {"confirmed": True, "block_height": 900_000, "block_time": 1_780_000_000}
        return {
            "txid": f"{i:064x}",
            "status": status if confirmed else {"confirmed": False},
            "vin": [],
            "vout": [{"scriptpubkey_address": FIRST, "value": 1_000}],
        }

    first = [tx(99, confirmed=False)] + [tx(i) for i in range(25)]
    base = "https://mempool.space/api"
    pages = {f"/address/{FIRST}/txs": first, f"/address/{FIRST}/txs/chain/{24:064x}": [tx(25)]}

    def answer(url):
        path = url.removeprefix(base)
        if path.endswith("height"):
            return httpx.Response(200, text="900009")
        return httpx.Response(200, json=pages[path])

    got = effects(_esplora(answer).read([FIRST]), [FIRST]).values()
    assert len(got) == 27 and sum(t.net for t in got) == 27_000
    assert {t.confirmations for t in got} == {10, None}, "the unconfirmed one is not counted"


def _full_pages(url):
    """An explorer whose every page of FIRST's transactions is a full one of 25 confirmed."""
    if url.endswith("height"):
        return httpx.Response(200, text="900009")
    start = int(url.rsplit("/", 1)[1], 16) + 1 if "/chain/" in url else 0
    status = {"confirmed": True, "block_height": 900_000, "block_time": 1_780_000_000}
    page = [
        {"txid": f"{i:064x}", "status": status,
         "vout": [{"scriptpubkey_address": FIRST, "value": 1}]}
        for i in range(start, start + 25)
    ]  # fmt: skip
    return httpx.Response(200, json=page)


def test_an_address_with_more_pages_than_an_explorer_is_read_for_or_a_batch_too_large_fails(
    monkeypatch,
):
    # PAGES of 25 at most an address, and MAX_TRANSACTIONS a batch: past either the read
    # fails as the source's, rather than answering part of a wallet.
    monkeypatch.setattr(bitcoin, "PAGES", 2)
    with pytest.raises(Refused) as got:
        _run_with(_esplora(_full_pages), [FIRST])
    assert (got.value.code, got.value.values) == (
        "source-address-too-many",
        {"kind": "esplora", "host": "mempool.space"},
    )
    # The 31st transaction, on the second page, is one past the batch's.
    monkeypatch.setattr(bitcoin, "MAX_TRANSACTIONS", 30)
    with pytest.raises(Refused) as got:
        _run_with(_esplora(_full_pages), [FIRST])
    assert (got.value.code, got.value.values) == ("bitcoin-batch-too-many", {"most": 30})


def test_a_coinbase_input_and_an_output_paying_no_address_are_read_as_no_address():
    # A miner's coinbase spends no earlier output, and an OP_RETURN output pays no address:
    # neither has an address, and the coinbase's amount is not known.
    t = {
        "txid": "ab" * 32,
        "status": {"confirmed": False},
        "vin": [{"is_coinbase": True, "prevout": None}],
        "vout": [
            {"scriptpubkey_address": FIRST, "value": 625_000_000},
            {"scriptpubkey_type": "op_return", "value": 0},
        ],
    }

    def answer(url):
        return (
            httpx.Response(200, text="1")
            if url.endswith("height")
            else httpx.Response(200, json=[t])
        )

    got = _esplora(answer).read([FIRST])["transactions"]["ab" * 32]
    assert got["inputs"] == [{"address": None, "sats": None}]
    assert got["outputs"] == [
        {"address": FIRST, "sats": 625_000_000},
        {"address": None, "sats": 0},
    ]
    assert got["fee"] is None


@pytest.mark.parametrize(
    "answer, reason, values",
    [
        (httpx.ConnectTimeout(f"/address/{FIRST}"), "source-silent", {"error": "ConnectTimeout"}),
        (httpx.Response(429), "source-limited", {}),
        (httpx.Response(400), "bitcoin-source-http-refused", {"status": 400}),
        (httpx.Response(503), "bitcoin-source-http-refused", {"status": 503}),
        (httpx.Response(200, json=[{"status": {}}]), "bitcoin-unread", {"error": "KeyError"}),
        (httpx.Response(200, json={"txid": FIRST}), "bitcoin-unread", {"error": "ValueError"}),
    ],
)
def test_an_explorers_failure_says_what_to_fix_without_naming_an_address(answer, reason, values):
    e = _esplora(lambda url: httpx.Response(200, text="1") if url.endswith("height") else answer)
    with pytest.raises(Refused) as got:
        _run_with(e, [FIRST])
    explorer = {"kind": "esplora", "host": "mempool.space"}
    assert (got.value.code, got.value.values) == (reason, {**values, **explorer})
    assert FIRST not in got.value.message


@pytest.mark.parametrize(
    "answer",
    [
        egress.TooLarge("answer-too-large", host="mempool.space", most=egress.MAX_ANSWER),
        egress.EncodingRefused("encoding-refused", host="mempool.space", coding="br"),
    ],
)
def test_an_explorers_answer_courier_does_not_read_is_said_by_its_own_code(answer):
    """S17.3.11: past its ceiling, or in an encoding Courier does not read: the explorer
    answered, so never said as its silence."""
    e = _esplora(lambda url: httpx.Response(200, text="1") if url.endswith("height") else answer)
    with pytest.raises(Refused) as got:
        _run_with(e, [FIRST])
    assert (got.value.code, got.value.values) == (answer.code, answer.values)


def test_the_guards_refusal_is_passed_on_as_it_is():
    """Never read as the explorer's silence: the guard's own words, by its code."""
    refused = egress.Refused("host-refused", host="mempool.space", kind="private")
    e = _esplora(lambda url: httpx.Response(200, text="1") if url.endswith("height") else refused)
    with pytest.raises(Refused) as got:
        _run_with(e, [FIRST])
    assert (got.value.code, got.value.values) == (
        "host-refused",
        {"host": "mempool.space", "kind": "private"},
    )


def _run_with(reader, wanted):
    """A read as the job runs it: its failures answered as the source's (`run`)."""
    import unittest.mock

    src = reader.src
    with unittest.mock.patch.object(bitcoin, "reader", lambda c, s: reader):
        return bitcoin.run(None, {"source": _body(src), "addresses": wanted})


def _body(src: Source) -> dict:
    if src.kind == "esplora":
        return {"kind": "esplora", "url": src.url}
    return {"kind": src.kind, "host": src.host, "port": src.port, "tls": src.tls,
            "certificate": src.certificate, "wallet": src.wallet}  # fmt: skip


# ---------- an Electrum server


def chain(*spec):
    """Raw transactions with their real ids, made in order: each `(inputs, outputs)`, an input
    `(n, index)` spending the n-th made before it (or a txid as text), an output `(script,
    sats)`. Answers the ids and the raw transactions by id."""
    ids, raws = [], {}
    for ins, outs in spec:
        made = []
        for ref, idx in ins:
            made.append((ids[ref] if isinstance(ref, int) else ref, idx))
        raw = _raw(made, outs)
        txid = bitcoin_script.txid_of(raw)
        ids.append(txid)
        raws[txid] = raw
    return ids, raws


def _raw(ins, outs) -> bytes:
    b = (2).to_bytes(4, "little") + b"\x00\x01" + bytes([len(ins)])
    for txid, idx in ins:
        b += bytes.fromhex(txid)[::-1] + idx.to_bytes(4, "little") + b"\x00" + b"\xff" * 4
    b += bytes([len(outs)])
    for script, value in outs:
        b += value.to_bytes(8, "little") + bytes([len(script)]) + script
    return b + b"\x00" * len(ins) + b"\x00" * 4


# Bitcoin's first block's header, 80 bytes: its time, little-endian at bytes 68 to 72, is
# 2009-01-03 18:15:05 UTC, and its bits, never zero, follow at 72 to 76.
GENESIS = (
    "0100000000000000000000000000000000000000000000000000000000000000000000003ba3edfd7a7b12b2"
    "7ac72c3e67768f617fc81bc3888a51323a9fb8aa4b1e5e4a29ab5f49ffff001d1dac2b7c"
)


def _server(hist: dict[str, list[tuple[str, int]]], raws: dict[str, bytes], asked: list,
            tip: int = 10, header: str = GENESIS):  # fmt: skip
    """An Electrum server's answers: each address's history as (txid, height), the raw
    transactions, `header` as every block's header, the tip at `tip`; `asked` gets each
    request."""
    by_hash = {
        hashlib.sha256(bitcoin_script.script_of(a)).digest()[::-1].hex(): [
            {"tx_hash": t, "height": h} for t, h in v
        ]
        for a, v in hist.items()
    }

    def answer(method, *params):
        asked.append((method, *params))
        if method == "server.version":
            return ["Fulcrum 1.11", "1.4"]
        if method == "blockchain.scripthash.get_history":
            return by_hash.get(params[0], [])
        if method == "blockchain.headers.subscribe":
            return {"height": tip, "hex": header}
        if method == "blockchain.block.header":
            return header
        assert method == "blockchain.transaction.get"
        return raws[params[0]].hex()

    return answer


def _wallet_chain():
    """0.5 BTC in at FIRST, then 0.2 sent from it to someone else, the change at CHANGE."""
    ids, raws = chain(
        ([("22" * 32, 0)], [(OTHER, 60_000_000)]),
        ([(0, 0)], [(bitcoin_script.script_of(FIRST), 50_000_000)]),
        ([(1, 0)], [(OTHER, 20_000_000), (bitcoin_script.script_of(CHANGE), 29_999_000)]),
    )
    hist = {FIRST: [(ids[1], 900_000), (ids[2], 900_100)], CHANGE: [(ids[2], 900_100)]}
    return ids, raws, hist


def _answers(asked=None):
    ids, raws, hist = _wallet_chain()
    header = bytes(68) + (1_780_000_000).to_bytes(4, "little") + bytes(8)
    return _server(hist, raws, asked if asked is not None else [], 900_105, header.hex()), ids


def _got(out: dict, ids) -> dict:
    by = effects(out, [FIRST, SECOND, CHANGE])
    named = zip(("fund", "spend"), ids[1:], strict=True)
    return {k: (by[t].net, by[t].fee, by[t].confirmations) for k, t in named}


WALLET_GOT = {"fund": (50_000_000, 0, 106), "spend": (-20_001_000, 1_000, 6)}


def _connected(monkeypatch, answer=None, **src):
    """An Electrum server at node.lan:50001 over connections of its own, each a Wire."""
    wires = []
    answer = answer or _answers()[0]

    def connect(guard, host, port, hosts, typed=frozenset()):
        # The host and port an admin named, a typed host this job alone reaches (S19.3.4).
        assert (host, port, hosts, typed) == ("node.lan", 50001, {"node.lan"}, {"node.lan"})
        wires.append(Wire(answer))
        return wires[-1]

    monkeypatch.setattr(egress, "connect", connect)
    s = {"host": "node.lan", "port": 50001, "tls": False, **src}
    return bitcoin.Electrum(Source("electrum", **s), egress.Guard(own=())), wires


def _electrum(wire) -> bitcoin.Electrum:
    e = bitcoin.Electrum(Source("electrum", host="node.lan", port=50001, tls=False), None)
    e.sock = wire
    return e


def test_an_electrum_server_without_tls_is_read_and_tested_on_connections_of_their_own(
    monkeypatch,
):
    e, wires = _connected(monkeypatch)
    ids = _answers()[1]
    assert _got(e.read([FIRST, SECOND, CHANGE]), ids) == WALLET_GOT
    assert e.test() == {"height": 900_105, "server": "Fulcrum 1.11", "certificate": None}
    assert len(wires) == 2 and all(w.closed for w in wires)
    cfg = server.Config(kind="electrum", host="node.lan", tls=False)
    said = {"height": 900_105, "server": "Fulcrum 1.11", "certificate": None}
    monkeypatch.setattr(server.CourierSource, "_call", lambda s, body, *a: said)
    got = server.CourierSource(None, cfg).test()
    assert (got.code, got.values) == (
        "state.bitcoin-answered",
        {"server": "electrum", "height": 900_105, "named": "yes", "name": "Fulcrum 1.11",
         "certificate": "none", "sha": ""},
    )  # fmt: skip


def test_an_electrum_servers_version_may_be_one_string(monkeypatch):
    answer = _answers()[0]
    e, _ = _connected(
        monkeypatch, lambda m, *p: "ElectrumX 1.16" if m == "server.version" else answer(m, *p)
    )
    assert e.test()["server"] == "ElectrumX 1.16"


def test_a_connection_opens_naming_moolakata_and_the_protocol_version_it_speaks(monkeypatch):
    # The Electrum protocol's handshake: the client's name, and version 1.4, whose methods
    # (a script hash's history, the tip's subscription) are the ones read.
    asked = []
    answer = _answers(asked)[0]
    e, _ = _connected(monkeypatch, answer)
    e.read([FIRST])
    assert asked[0] == ("server.version", "MoolaKata", "1.4")


CERT = b"0\x82 the node's own certificate"  # its DER bytes: only their SHA-256 is read
CERT_SHA = hashlib.sha256(CERT).hexdigest()


def _over_tls(monkeypatch, **src):
    """An Electrum server over TLS presenting CERT; `wrapped` holds how each connection was
    wrapped. The handshake is the ssl module's, stood in for here; the context is a real one."""
    wrapped = []

    class Context(ssl.SSLContext):
        def wrap_socket(self, sock, server_hostname=None, **kw):
            wrapped.append((self.check_hostname, self.verify_mode, server_hostname))
            sock.getpeercert = lambda binary_form=False: CERT if binary_form else {}
            return sock

    monkeypatch.setattr(bitcoin.ssl, "create_default_context",
                        lambda: Context(ssl.PROTOCOL_TLS_CLIENT))  # fmt: skip
    e, wires = _connected(monkeypatch, tls=True, **src)
    return e, wires, wrapped


@pytest.mark.parametrize(
    "confirmed, words",
    [(None, "certificate-unconfirmed"), ("00" * 32, "certificate-untrusted")],
    ids=["none confirmed", "another confirmed"],
)
def test_an_electrum_server_without_its_confirmed_certificate_is_never_read(
    monkeypatch, confirmed, words
):
    # S1.6.2.4: until an admin confirms the certificate it shows, the server is never read; the
    # refusal carries that certificate's fingerprint, for an admin to confirm.
    e, wires, _ = _over_tls(monkeypatch, certificate=confirmed)
    with pytest.raises(Refused) as refused:
        e.read([FIRST])
    assert (refused.value.code, refused.value.extra["certificate"]) == (words, CERT_SHA)
    assert wires[0].closed and wires[0].out == b""


def test_an_electrum_server_presenting_its_confirmed_certificate_is_read(monkeypatch):
    # S1.6.2.4: Electrum servers mostly sign their own certificate, so the fingerprint an admin
    # confirmed is what is checked, not a chain or the name; the host's name still goes in the
    # handshake, for a server that answers to several. The server sends the fingerprint in
    # lower case, however it was confirmed.
    confirmed = server.Config(kind="electrum", host="node.lan", certSha256=CERT_SHA.upper())
    e, _, wrapped = _over_tls(monkeypatch, certificate=confirmed.body()["certificate"])
    ids = _answers()[1]
    assert _got(e.read([FIRST, SECOND, CHANGE]), ids) == WALLET_GOT
    assert wrapped == [(False, ssl.CERT_NONE, "node.lan")]
    assert e.test()["certificate"] == CERT_SHA


def test_an_electrum_server_whose_tls_handshake_fails_says_so_and_is_let_go(monkeypatch):
    class Context(ssl.SSLContext):
        def wrap_socket(self, sock, server_hostname=None, **kw):
            raise ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] wrong version number")

    monkeypatch.setattr(bitcoin.ssl, "create_default_context",
                        lambda: Context(ssl.PROTOCOL_TLS_CLIENT))  # fmt: skip
    e, wires = _connected(monkeypatch, tls=True, certificate=CERT_SHA)
    with pytest.raises(Failed) as got:
        e.read([FIRST])
    said = got.value.values
    assert got.value.code == "node-silent" and (said["host"], said["port"]) == ("node.lan", 50001)
    assert "WRONG_VERSION_NUMBER" in said["error"]  # TLS's own words: what to fix
    assert wires[0].closed and wires[0].out == b""


def test_lines_that_arrive_in_one_read_are_taken_one_at_a_time():
    # Notices the server pushes and the answer behind them often come in one read (S1.6.2.3):
    # each line is taken alone, the rest kept for the next.
    answer, ids = _answers()
    wire = Wire(answer, lambda req: [NOTICE, NOTICE])
    assert _got(_electrum(wire).read([FIRST, SECOND, CHANGE]), ids) == WALLET_GOT


class Once:
    """A connection that gives `data` in one read, then nothing."""

    def __init__(self, data: bytes):
        self.data = data

    def recv(self, n):
        data, self.data = self.data, b""
        return data


@pytest.mark.parametrize("size", [32, 33])
def test_an_electrum_answer_up_to_the_size_allowed_is_read_and_no_larger(monkeypatch, size):
    monkeypatch.setattr(egress, "MAX_ANSWER", 32)
    e = _electrum(Once(b"x" * (size - 1) + b"\n"))
    if size == 32:
        assert e._line() == b"x" * 31
    else:
        with pytest.raises(Failed) as got:
            e._line()
        assert got.value.code == "electrum-too-large"


def test_an_unconfirmed_or_coinbase_transaction_is_read_from_the_server(monkeypatch):
    ids, raws = chain(([("00" * 32, 0xFFFFFFFF)], [(bitcoin_script.script_of(FIRST), 5_000)]))
    e, _ = _connected(monkeypatch, _server({FIRST: [(ids[0], 0)]}, raws, []))
    out = e.read([FIRST])
    assert out["transactions"][ids[0]]["inputs"] == [{"address": None, "sats": None}]
    (t,) = effects(out, [FIRST]).values()
    assert (t.net, t.fee, t.confirmations, t.confirmedAt) == (5_000, 0, None, None)


def test_a_raw_transactions_long_counts_are_read():
    # A count of 253 or more takes the 0xFD form and two bytes (the Bitcoin varint).
    raw = (2).to_bytes(4, "little") + b"\x00" + b"\xfd" + (253).to_bytes(2, "little")
    raw += ((1).to_bytes(8, "little") + b"\x00") * 253 + bytes(4)
    ins, outs = bitcoin_script.parse_tx(raw)
    assert ins == [] and len(outs) == 253 and outs[0] == (b"", 1)


@pytest.mark.parametrize(
    "first, size, n",
    [(b"\xfc", 0, 252), (b"\xfd", 2, 0xFFFF), (b"\xfe", 4, 70_000), (b"\xff", 8, 2**33 + 5)],
)
def test_a_count_takes_the_bitcoin_varints_form_its_first_byte_names(first, size, n):
    # Under 0xFD the byte is the count; 0xFD, 0xFE and 0xFF are followed by it in 2, 4 or 8
    # bytes, little-endian. What follows the count is left to read.
    f = io.BytesIO(first + (n.to_bytes(size, "little") if size else b"") + b"rest")
    assert bitcoin_script._varint(f) == n and f.read() == b"rest"


# Mainnet addresses and the output scripts they pay, in every form (BIP 173 and BIP 350's
# vectors): base58check P2PKH and P2SH, bech32 for version 0, bech32m past it.
ADDRESSES = [
    ("1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2", "76a91477bff20c60e522dfaa3350c39b030a5d004e839a88ac"),
    (SOMEONE, "a914b472a266d0bd89c13706a4132ccfb16f7c3b9fcb87"),
    ("bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4", "0014751e76e8199196d454941c45d1b3a323f1433bd6"),
    (
        "bc1qrp33g0q5c5txsp9arysrx4k6zdkfs4nce4xj0gdcccefvpysxf3qccfmv3",
        "00201863143c14c5166804bd19203356da136c985678cd4d27a1b8c6329604903262",
    ),
    (
        "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0",
        "512079be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798",
    ),
    ("bc1zw508d6qejxtdg4y5r3zarvaryvaxxpcs", "5210751e76e8199196d454941c45d1b3a323"),
    ("bc1sw50qgdz25j", "6002751e"),
]


@pytest.mark.parametrize("address, script", ADDRESSES)
def test_an_address_and_the_script_it_pays_are_read_both_ways(address, script):
    assert bitcoin_script.script_of(address).hex() == script
    if address.startswith("bc1"):  # bech32 in either case, never mixed
        assert bitcoin_script.script_of(address.upper()).hex() == script
        assert not bitcoin_script.is_address(address[:3] + address[3].upper() + address[4:])
    assert bitcoin_script.address_of_script(bytes.fromhex(script)) == address


@pytest.mark.parametrize(
    "address",
    [
        "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN3",  # its checksum off by one character
        "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN0",  # a character base58 leaves out
        "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t5",  # its checksum off
        "bc1p38j9r5y49hruaue7wxjce0updqjuyyx0kh56v8s25huc6995vvpql3jow4",  # an `o`
        "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqh2y7hd",  # v1 in bech32
        "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kemeawh",  # v0 in bech32m
        "BC130XLXVLHEMJA6C4DQV22UAPCTQUPFHLXM9H8Z3K2E72Q4K9HCZ7VQ7ZWS8R",  # version 17
        "bc1pw5dgrnzv",  # a program of one byte
        "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7v8n0nx0muaewav253zgeav",  # 41
        "BC1QR508D6QEJXTDG4Y5R3ZARVARYV98GJ9P",  # v0 of 16 bytes
        "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7v07qwwzcrf",  # 5 bits of padding
        "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vpggkg4j",  # padding not zero
        "bc1gmk9yu",  # no data
        "tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx",  # testnet
    ],
)
def test_text_that_is_no_mainnet_address_has_no_script(address):
    assert not bitcoin_script.is_address(address)
    with pytest.raises(ValueError):
        bitcoin_script.script_of(address)


@pytest.mark.parametrize(
    "script",
    [
        "6a0461626364",  # OP_RETURN: data, no payee
        "0010" + "00" * 16,  # version 0 of a length no address has
        "4104" + "11" * 65 + "ac",  # pay to a public key, the way early coins were paid
        "",
    ],
)
def test_an_output_script_no_address_pays_is_read_as_none(script):
    assert bitcoin_script.address_of_script(bytes.fromhex(script)) is None


def test_a_transaction_without_a_witness_has_the_id_of_all_its_bytes():
    # Bitcoin's first transaction, the genesis block's coinbase: no segwit marker.
    raw = bytes.fromhex(
        "01000000010000000000000000000000000000000000000000000000000000000000000000ffffffff4d04"
        "ffff001d0104455468652054696d65732030332f4a616e2f32303039204368616e63656c6c6f72206f6e"
        "206272696e6b206f66207365636f6e64206261696c6f757420666f722062616e6b73ffffffff0100f205"
        "2a01000000434104678afdb0fe5548271967f1a67130b7105cd6a828e03909a67962e0ea1f61deb649f6"
        "bc3f4cef38c4f35504e51ec112de5c384df7ba0b8d578a4c702b6bf11d5fac00000000"
    )
    assert bitcoin_script.txid_of(raw) == (
        "4a5e1e4baab89f3a32518a88c31bc87f618f76673e2cc77ab2127b7afdeda33b"
    )
    ins, outs = bitcoin_script.parse_tx(raw)
    assert ins == [("00" * 32, 0xFFFFFFFF)] and outs[0][1] == 50 * 10**8
    assert bitcoin_script.address_of_script(outs[0][0]) is None


def test_a_count_past_any_transactions_or_bytes_that_end_early_are_no_transaction():
    big = (2).to_bytes(4, "little") + b"\x00" + b"\xfe" + (200_000).to_bytes(4, "little")
    many_in = (2).to_bytes(4, "little") + b"\xfe" + (200_000).to_bytes(4, "little")
    for raw, words in (
        (big, "too many outputs"),
        (many_in, "too many inputs"),
        (b"\x02\x00", "ends early"),
        ((2).to_bytes(4, "little") + b"\x01" + b"\x00" * 10, "ends early"),
    ):
        with pytest.raises(ValueError, match=words):
            bitcoin_script.parse_tx(raw)


def test_a_spend_of_an_output_past_the_first_is_read_by_its_index(monkeypatch):
    # An input names the output it spends by txid and a 4-byte little-endian index.
    first, other = bitcoin_script.script_of(FIRST), bitcoin_script.script_of(CHANGE)
    ids, raws = chain(
        ([("22" * 32, 0)], [(OTHER, 60_000)]),
        ([(0, 0)], [(other, 7_000), (first, 50_000)]),
        ([(1, 1)], [(other, 40_000)]),
    )
    assert bitcoin_script.parse_tx(raws[ids[2]])[0] == [(ids[1], 1)]
    e, _ = _connected(monkeypatch, _server({FIRST: [(ids[1], 0), (ids[2], 0)]}, raws, []))
    got = {t.txid: (t.net, t.fee) for t in effects(e.read([FIRST]), [FIRST]).values()}
    assert got == {ids[1]: (50_000, 0), ids[2]: (-50_000, 10_000)}


def test_a_transaction_is_dated_by_its_blocks_header_asked_once_and_none_while_unconfirmed(
    monkeypatch,
):
    # A block's time is its header's, read little-endian at bytes 68 to 72, and its depth
    # counts from the tip. Each block's header is asked once; none is asked for a transaction
    # in no block yet (height 0, or -1 while it spends another unconfirmed one).
    first = bitcoin_script.script_of(FIRST)
    ids, raws = chain(
        ([("22" * 32, 0)], [(OTHER, 5_000)]),
        *[([(0, 0)], [(first, 1_000 + i)]) for i in range(4)],
    )
    hist = {FIRST: [(ids[1], 1), (ids[2], 1), (ids[3], 0), (ids[4], -1)]}
    asked = []
    e, _ = _connected(monkeypatch, _server(hist, raws, asked))
    by = effects(e.read([FIRST]), [FIRST])
    got = {t: (by[t].confirmedAt, by[t].confirmations) for t in ids[1:]}
    genesis = dt.datetime(2009, 1, 3, 18, 15, 5, tzinfo=dt.UTC)
    assert got == {
        ids[1]: (genesis, 10),
        ids[2]: (genesis, 10),
        ids[3]: (None, None),
        ids[4]: (None, None),
    }
    assert [p for m, *p in asked if m == "blockchain.block.header"] == [[1]]


def test_a_header_that_is_not_80_bytes_is_no_answer(monkeypatch):
    ids, raws = chain(([("22" * 32, 0)], [(bitcoin_script.script_of(FIRST), 1)]))
    e, _ = _connected(monkeypatch, _server({FIRST: [(ids[0], 1)]}, raws, [], header="00" * 79))
    with pytest.raises(ValueError, match="80 bytes"):
        e.read([FIRST])


def test_a_wallet_without_transactions_is_read_without_asking_the_tip(monkeypatch):
    # The tip only gives a transaction its depth: a wallet with none asks for its histories alone.
    asked = []
    e, _ = _connected(monkeypatch, _server({}, {}, asked))
    assert e.read([FIRST, CHANGE]) == {"height": 0, "addresses": {}, "transactions": {}}
    assert [m for m, *_ in asked] == ["server.version"] + ["blockchain.scripthash.get_history"] * 2


def test_a_spend_from_several_inputs_has_the_whole_fee_and_each_address_it_touched(monkeypatch):
    # The fee is what every input put in, others' too, less what the outputs took (the wallet's
    # share of it is the server's to take, S1.6.2.6); an address is touched by an input
    # spending from it as by an output paying it.
    first, second, change = (bitcoin_script.script_of(a) for a in (FIRST, SECOND, CHANGE))
    ids, raws = chain(
        ([("22" * 32, 0)], [(OTHER, 5_000)]),
        ([(0, 0)], [(first, 30_000)]),
        ([(0, 0)], [(OTHER, 7), (second, 25_000)]),
        ([(0, 0)], [(OTHER, 10_000)]),
        ([(1, 0), (2, 1), (3, 0)], [(OTHER, 60_000), (change, 4_000)]),
    )
    a1, a2, b1 = ids[1], ids[2], ids[4]
    hist = {FIRST: [(a1, 0), (b1, 0)], SECOND: [(a2, 0), (b1, 0)], CHANGE: [(b1, 0)]}
    e, _ = _connected(monkeypatch, _server(hist, raws, []))
    out = e.read([FIRST, SECOND, CHANGE])
    assert out["transactions"][b1]["fee"] == 1_000
    by = effects(out, [FIRST, SECOND, CHANGE])
    got = {t: (by[t].net, by[t].fee, by[t].addresses) for t in by}
    assert got == {
        a1: (30_000, 0, {FIRST}),
        a2: (25_000, 0, {SECOND}),
        b1: (-51_000, 1_000, {FIRST, SECOND, CHANGE}),
    }


@pytest.mark.parametrize(
    "method, wrong",
    [
        ("blockchain.scripthash.get_history", {"tx_hash": "ab" * 32, "height": 900_000}),
        ("blockchain.headers.subscribe", [900_105]),
        ("blockchain.block.header", 900_000),
    ],
)
def test_an_electrum_answer_of_another_kind_than_asked_is_refused_naming_its_request(
    monkeypatch, method, wrong
):
    answer = _answers()[0]
    e, _ = _connected(monkeypatch, lambda m, *p: wrong if m == method else answer(m, *p))
    with pytest.raises(Failed) as got:
        e.read([FIRST])
    assert (got.value.code, got.value.values) == ("electrum-not-asked", {"method": method})


class Recorded(Wire):
    """A Wire that keeps each request as it was sent."""

    def __init__(self, answer, **kw):
        super().__init__(answer, **kw)
        self.requests: list[dict] = []

    def sendall(self, data: bytes):
        self.requests.append(json.loads(data))
        super().sendall(data)


def test_each_request_is_json_rpc_2_with_an_id_of_its_own():
    # Electrum servers speak JSON-RPC 2.0, and an answer is matched to its request by its id
    # (S1.6.2.3), so no two requests share one.
    wire = Recorded(_answers()[0])
    _electrum(wire).read([FIRST, SECOND, CHANGE])
    assert {tuple(r) for r in wire.requests} == {("jsonrpc", "id", "method", "params")}
    assert {r["jsonrpc"] for r in wire.requests} == {"2.0"}
    ids = [r["id"] for r in wire.requests]
    assert len(ids) > 1 and len(set(ids)) == len(ids)


def test_a_raw_transaction_is_asked_for_as_hex():
    # blockchain.transaction.get gives the transaction's hex unless `verbose` is true, and an
    # Electrum server refuses a `verbose` that is not a boolean.
    def as_a_server(req, res):
        if req["method"] != "blockchain.transaction.get":
            return res
        verbose = (req["params"] + [False])[1]
        if not isinstance(verbose, bool):
            error = {"code": 1, "message": '"verbose" must be a boolean'}
            return {"jsonrpc": "2.0", "id": req["id"], "error": error}
        return res | {"result": {"hex": res["result"]}} if verbose else res

    answer, ids = _answers()
    wire = Wire(answer, reply=as_a_server)
    assert _got(_electrum(wire).read([FIRST, SECOND, CHANGE]), ids) == WALLET_GOT


@pytest.mark.parametrize(
    "refused, reason, values",
    [
        (
            ConnectionRefusedError(111, "Connection refused"),
            "node-silent",
            {"host": "node.lan", "port": 50001, "error": "ConnectionRefusedError"},
        ),
        (
            egress.Refused("host-not-the-jobs", host="node.lan"),
            "host-not-the-jobs",
            {"host": "node.lan"},
        ),
    ],
)
def test_an_electrum_server_that_cant_be_reached_says_so(monkeypatch, refused, reason, values):
    def connect(*a, **kw):
        raise refused

    monkeypatch.setattr(egress, "connect", connect)
    e = bitcoin.Electrum(Source("electrum", host="node.lan", port=50001, tls=False), None)
    with pytest.raises(Failed) as got:
        e.read([FIRST])
    assert (got.value.code, got.value.values) == (reason, values)


class Broken(Wire):
    """A connection that fails as `how` says once the server is asked for a transaction."""

    def __init__(self, how):
        super().__init__(_answers()[0])
        self.how = how
        self.asked_tx = False

    def sendall(self, data):
        if b"transaction.get" in data and self.how == "send":
            raise BrokenPipeError(32, "Broken pipe")
        super().sendall(data)
        if b"transaction.get" in data:
            self.asked_tx = True
            self.out = {"recv": self.out, "closed": b"", "big": b"x" * 64}[self.how]

    def recv(self, n):
        if self.how == "recv" and self.asked_tx:
            raise TimeoutError("timed out")
        return super().recv(n)


@pytest.mark.parametrize(
    "how, reason, values",
    [
        ("send", "electrum-stopped", {"error": "BrokenPipeError"}),
        ("recv", "electrum-stopped", {"error": "TimeoutError"}),
        ("closed", "electrum-closed", {}),
        ("big", "electrum-too-large", {"most": 0}),
    ],
)
def test_an_electrum_connection_that_fails_mid_read_says_so(monkeypatch, how, reason, values):
    if how == "big":
        monkeypatch.setattr(egress, "MAX_ANSWER", 32)
    wire = Broken(how)
    e = _electrum(wire)
    with pytest.raises(Failed) as got:
        e.read([FIRST])
    assert (got.value.code, got.value.values) == (reason, values)
    assert wire.closed and e.sock is None


def test_an_electrum_servers_refusal_names_what_it_refused():
    def refuse(req, res):
        if req["method"] != "blockchain.transaction.get":
            return res
        return {"jsonrpc": "2.0", "id": req["id"], "error": {"code": 2, "message": "unknown"}}

    with pytest.raises(Failed) as got:
        _electrum(Wire(_answers()[0], reply=refuse)).read([FIRST])
    assert (got.value.code, got.value.values) == (
        "electrum-refused",
        {"method": "blockchain.transaction.get"},
    )


# ---------- A Bitcoin node


@pytest.mark.parametrize(
    "answer, reason, values",
    [
        (httpx.ConnectError("refused"), "rpc-silent", {"error": "ConnectError"}),
        (httpx.Response(401), "rpc-sign-in-refused", {}),
        (httpx.Response(502, text="<html>Bad gateway</html>"), "rpc-http-refused", {"status": 502}),
        (
            httpx.Response(500, json={"result": None, "error": {"message": "Method not found"}}),
            "rpc-refused",
            {"method": "getblockchaininfo"},
        ),
        (httpx.Response(200, json=[1]), "rpc-unread", {"method": "getblockchaininfo"}),
        (_rpc({"chain": "test", "blocks": 1}), "rpc-not-mainnet", {}),
        (
            _rpc(["main"]),
            "bitcoin-unread",
            {"error": "AttributeError", "kind": "bitcoinNode", "host": ""},
        ),
        (
            _rpc({"chain": "main"}),
            "bitcoin-unread",
            {"error": "KeyError", "kind": "bitcoinNode", "host": ""},
        ),
        (
            egress.Refused("host-refused", host="node.lan", kind="own"),
            "host-refused",
            {"host": "node.lan", "kind": "own"},
        ),
        # An answer it gave that Courier does not read, never said as its silence.
        (
            egress.TooLarge("answer-too-large", host="node.lan", most=egress.MAX_ANSWER),
            "answer-too-large",
            {"host": "node.lan", "most": egress.MAX_ANSWER},
        ),
    ],
)
def test_a_nodes_failure_says_what_to_fix(answer, reason, values):
    node = _node(lambda method, params: answer)
    with pytest.raises(Refused) as got:
        import unittest.mock

        with unittest.mock.patch.object(bitcoin, "reader", lambda c, s: node):
            bitcoin.run(None, {"source": _body(node.src), "test": True})
    assert (got.value.code, got.value.values) == (reason, values)


def test_a_node_over_tls_is_asked_at_its_https_address():
    node = _node(lambda method, params: _rpc({"chain": "main", "blocks": 1}), tls=True)
    node.test()
    assert node.client.asked[0][0] == "https://node.lan:8332/"
    plain = _node(lambda method, params: _rpc({"chain": "main", "blocks": 1}))
    plain.test()
    assert plain.client.asked[0][0] == "http://node.lan:8332/"


@pytest.mark.parametrize(
    "user, password, sent",
    [("alice", "rpc-pass-1", "alice:rpc-pass-1"), (None, "pw", ":pw"), ("alice", "", "alice:")],
)
def test_a_node_is_sent_the_rpc_user_and_password_and_a_blank_one_as_blank(user, password, sent):
    # A blank RPC user or password is sent empty, never as the word None.
    src = Source("bitcoinNode", host="node.lan", port=8332, tls=False, user=user)
    node = bitcoin.BitcoinNode(src, egress.Guard(own=()), password)
    assert (
        node.client.headers["Authorization"] == "Basic " + base64.b64encode(sent.encode()).decode()
    )


def test_each_request_to_a_node_is_json_rpc_1_as_bitcoin_core_reads_it():
    # Bitcoin Core takes "1.0" as its legacy form and refuses any version but 1.0 and 2.0.
    node = _node(lambda method, params: _rpc({"chain": "main", "blocks": 1}))
    node.test()
    assert node.client.bodies == [
        {"jsonrpc": "1.0", "id": "mk", "method": "getblockchaininfo", "params": []}
    ]


def test_a_node_watches_a_typed_address_whole_and_imports_it_once():
    have: list[dict] = []

    def answer(method, params):
        if method == "listwallets":
            return _rpc(["moolakata-0a1b"])
        if method == "listdescriptors":
            return _rpc({"descriptors": have})
        if method == "importdescriptors":
            have.extend(params[0])
            return _rpc([{"success": True}])
        raise AssertionError(method)

    node = _node(answer)
    node._wallet("moolakata-0a1b", [FIRST])
    assert have == [{"desc": bitcoin_script.descriptor(FIRST), "timestamp": 0}]
    node._wallet("moolakata-0a1b", [FIRST])
    assert len(have) == 1 and node.client.asked[-1][1] == "listdescriptors"
    assert node.client.asked[0][0] == "http://node.lan:8332/"
    assert node.client.asked[1][0] == "http://node.lan:8332/wallet/moolakata-0a1b"


def test_a_wallet_the_node_does_not_have_is_loaded_or_made_watch_only():
    made = []

    def answer(method, params):
        made.append((method, params))
        if method == "listwallets":
            return _rpc([])
        if method == "loadwallet":
            return httpx.Response(500, json={"result": None, "error": {"code": -18}})
        if method == "listdescriptors":
            return _rpc({"descriptors": []})
        return _rpc({"name": params[0]} if method == "createwallet" else [{"success": True}])

    _node(answer)._wallet("moolakata-0a1b", [])
    # Watch-only and blank, a descriptor wallet: it holds no key.
    assert ("createwallet", ["moolakata-0a1b", True, True, "", False, True]) in made


def _wallet_tx(txid, vin, vout, depth=7, fee=None, height=919_396):
    out = {
        "txid": txid,
        "confirmations": depth,
        "blockheight": height,
        "blocktime": 1_780_000_000,
        "decoded": {"txid": txid, "vin": vin, "vout": vout},
    }
    return out | ({"fee": fee} if fee is not None else {})


def _vout(address, btc, n=0):
    return {"value": btc, "n": n, "scriptPubKey": {"address": address}}


def test_a_node_lists_a_wallets_transactions_500_at_a_time():
    # Amounts in BTC as the node sends them, read as decimals.
    received = [
        {"txid": f"{i:064x}", "confirmations": 7, "blockheight": 919_396,
         "blocktime": 1_780_000_000}
        for i in range(500)
    ]  # fmt: skip
    later = [{"txid": "ab" * 32, "confirmations": 0}]
    txs = {
        f"{i:064x}": _wallet_tx(f"{i:064x}", [{"coinbase": "00"}], [_vout(FIRST, 0.00001)])
        for i in range(500)
    }
    txs["cd" * 32] = _wallet_tx("cd" * 32, [{"coinbase": "00"}], [_vout(FIRST, 0.2001)])
    txs["ab" * 32] = _wallet_tx(
        "ab" * 32,
        [{"txid": "cd" * 32, "vout": 0}],
        [_vout(SOMEONE, 0.2)],
        depth=0,
        fee=-0.00001,
    )
    pages = []

    def answer(method, params):
        if method == "listwallets":
            return _rpc(["moolakata-0a1b"])
        if method == "listdescriptors":
            return _rpc({"descriptors": [{"desc": f"addr({FIRST})"}]})
        if method == "getblockchaininfo":
            return _rpc({"chain": "main", "blocks": 919_402})
        if method == "listtransactions":
            pages.append(params)
            return _rpc(received if params[2] == 0 else later)
        assert method == "gettransaction"
        return _rpc(txs[params[0]])

    out = _node(answer).read([FIRST])
    assert pages == [["*", 500, 0, True], ["*", 500, 500, True]]
    by = effects(out, [FIRST])
    assert len(by) == 501
    assert by[f"{0:064x}"].net == 1_000 and by[f"{0:064x}"].confirmations == 7
    sent = by["ab" * 32]
    assert (sent.net, sent.fee, sent.confirmedAt) == (-20_010_000, 1_000, None)
    assert out["transactions"]["ab" * 32]["inputs"] == [{"address": FIRST, "sats": 20_010_000}]


def test_a_wallet_with_more_pages_than_a_node_is_read_for_fails_as_the_sources(monkeypatch):
    full = [{"txid": f"{i:064x}", "confirmations": 0} for i in range(500)]

    def answer(method, params):
        if method == "listwallets":
            return _rpc(["moolakata-0a1b"])
        if method == "listdescriptors":
            return _rpc({"descriptors": [{"desc": f"addr({FIRST})"}]})
        if method == "getblockchaininfo":
            return _rpc({"chain": "main", "blocks": 919_402})
        assert method == "listtransactions"
        return _rpc(full)

    monkeypatch.setattr(bitcoin, "PAGES", 2)
    node = _node(answer)
    with pytest.raises(Refused) as got:
        _run_with(node, [FIRST])
    assert got.value.code == "rpc-wallet-too-many"
    assert [a[2][2] for a in node.client.asked if a[1] == "listtransactions"] == [0, 500]


# Dev mode's stub wallet source, pinned: the same address gives the same made-up history in every
# release, so a dev database's wallets do not shift under it (S17.7). Read mid-afternoon, a
# day's transactions are dated at noon UTC, each as deep as a block every ten minutes since makes
# it (26 days, 3 hours and 37 minutes: 3,766 blocks), so a read records them (S1.6.2.6).
STUB_NOW = dt.datetime(2026, 10, 13, 15, 37, 12, 345678, tzinfo=dt.UTC)


def _stub(addresses: list[str]) -> list[server.Tx]:
    out = Stub(Source("stub", at=STUB_NOW)).read(addresses)
    by_address = {a: out["addresses"][a] for a in addresses if out["addresses"].get(a)}
    txs = {}
    for tx_id, t in out["transactions"].items():
        ins = [(x["address"], x["sats"]) for x in t["inputs"]]
        outs = [(x["address"], x["sats"]) for x in t["outputs"]]
        txs[tx_id] = server.Read(t["height"], t["time"], ins, outs, t["fee"])
    assert set(txs) == {t for ids in by_address.values() for t in ids}
    return sorted(server.effects(txs, out["height"], set(addresses)), key=lambda t: t.confirmedAt)


def test_the_stub_gives_an_address_the_same_history_every_time():
    noon = dict(hour=12, tzinfo=dt.UTC)
    assert _stub(["addr27"]) == [
        server.Tx(
            "10684fb0770b4e1b2f745225a29b1bad98fb0e7cdc86946674eaa29ae56c710e",
            dt.datetime(2023, 9, 9, **noon), 35_986_700, 0, {"addr27"}, 162_742,
        ),
        # Half of what it received is spent later, with a fee of 1,420 sats.
        server.Tx(
            "f6bfbc6948b21c8e324da64d06a3825320463f8497bb41d8e1da0aabe343d08a",
            dt.datetime(2026, 9, 17, **noon), -17_994_770, 1_420, {"addr27"}, 3_766,
        ),
    ]  # fmt: skip
    assert _stub(["addr0"]) == [
        server.Tx(
            "ad22a7f0a037bbf08d138e0e8c8657e47f9f2549be5e3430fd9f11f902e258f3",
            dt.datetime(2024, 9, 3, **noon), 41_991_300, 0, {"addr0"}, 110_902,
        )
    ]  # fmt: skip
    assert _stub(["addr1"]) == [], "most addresses received nothing"
    # Each on a bound of the address's hash: 42 at its first byte receives nothing, and 64 at its
    # fifth received and spent nothing.
    assert _stub(["addr264"]) == []
    assert _stub(["addr5367"]) == [
        server.Tx(
            "d1daa1dd4c376fa1912e89d1c52a2c8f29766018085bb9859cf974f43d1adffa",
            dt.datetime(2024, 3, 12, **noon), 40_163_600, 0, {"addr5367"}, 136_102,
        )
    ]  # fmt: skip


def test_the_stubs_history_of_a_thousand_addresses_is_the_same_every_time():
    # About one address in six received coins, and about one in four of those spent some later.
    txs = _stub([f"addr{n}" for n in range(1000)])
    assert (len(txs), sum(t.net < 0 for t in txs)) == (197, 34)
    assert sum(t.net for t in txs) == 3_303_756_020 and sum(t.fee for t in txs) == 34 * 1_420
    assert sum((STUB_NOW - t.confirmedAt).days for t in txs) == 115_827
    assert all(type(t.net) is int for t in txs), "whole sats"


# One fee rule for every source (S1.6.2.6): a transaction has its fee only when the wallet's
# net is below 0. A coinjoin the wallet put an input into but took back as much or more from
# has none, whichever source read it. Each row: the wallet's net, and the fee taken.
ONE_FEE_RULE = [(-1, 1_000), (0, 0), (1, 0)]


@pytest.mark.parametrize("net, fee", ONE_FEE_RULE)
def test_an_explorer_gives_a_fee_only_where_the_wallets_net_is_below_0(net, fee):
    t = {
        "txid": "ab" * 32,
        "status": {"confirmed": False},
        "vin": [
            {"prevout": {"scriptpubkey_address": FIRST, "value": 30_000}},
            {"prevout": {"scriptpubkey_address": SOMEONE, "value": 5_000}},
        ],
        "vout": [
            {"scriptpubkey_address": FIRST, "value": 30_000 + net},
            {"scriptpubkey_address": SOMEONE, "value": 4_000 - net},
        ],
        "fee": 1_000,
    }
    got = _read(t)
    assert (got.net, got.fee) == (net, fee)


@pytest.mark.parametrize("net, fee", ONE_FEE_RULE)
def test_an_electrum_server_gives_a_fee_only_where_the_wallets_net_is_below_0(
    monkeypatch, net, fee
):
    first, change = bitcoin_script.script_of(FIRST), bitcoin_script.script_of(CHANGE)
    ids, raws = chain(
        ([("22" * 32, 0)], [(OTHER, 5_000)]),
        ([(0, 0)], [(first, 30_000)]),
        ([("33" * 32, 0)], [(OTHER, 5_000)]),
        ([(1, 0), (2, 0)], [(change, 30_000 + net), (OTHER, 4_000 - net)]),
    )
    hist = {FIRST: [(ids[1], 0), (ids[3], 0)], CHANGE: [(ids[3], 0)]}
    e, _ = _connected(monkeypatch, _server(hist, raws, []))
    by = effects(e.read([FIRST, CHANGE]), [FIRST, CHANGE])
    assert (by[ids[3]].net, by[ids[3]].fee) == (net, fee)


@pytest.mark.parametrize("net, fee", ONE_FEE_RULE)
def test_a_node_gives_a_fee_only_where_the_wallets_net_is_below_0(net, fee):
    # A coinjoin: the wallet's input and someone else's, the node naming the fee it knows; what
    # came back to the wallet sets its net, and the fee is taken only when it is below 0.
    txs = {
        "cd" * 32: _wallet_tx("cd" * 32, [{"coinbase": "00"}], [_vout(FIRST, 0.0003)]),
        "ab" * 32: _wallet_tx(
            "ab" * 32,
            [{"txid": "cd" * 32, "vout": 0}, {"txid": "ee" * 32, "vout": 0}],
            [_vout(CHANGE, (30_000 + net) / 1e8), _vout(SOMEONE, (4_000 - net) / 1e8, 1)],
            depth=0,
            fee=-0.00001,
        ),
    }
    entries = [{"txid": t, "confirmations": 0} for t in txs]

    def answer(method, params):
        if method == "listwallets":
            return _rpc(["moolakata-0a1b"])
        if method == "listdescriptors":
            return _rpc({"descriptors": [{"desc": f"addr({a})"} for a in (FIRST, CHANGE)]})
        if method == "getblockchaininfo":
            return _rpc({"chain": "main", "blocks": 919_402})
        if method == "listtransactions":
            return _rpc(entries)
        if params[0] not in txs:
            return httpx.Response(500, json={"result": None, "error": {"code": -5}})
        return _rpc(txs[params[0]])

    out = _node(answer).read([FIRST, CHANGE])
    # Someone else's coins: the wallet knows neither their address nor their amount.
    assert out["transactions"]["ab" * 32]["inputs"][1] == {"address": None, "sats": None}
    t = effects(out, [FIRST, CHANGE])["ab" * 32]
    assert (t.net, t.fee) == (net, fee)
