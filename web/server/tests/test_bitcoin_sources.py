"""Where a wallet's history comes from (requirements S1.6.2): each source's answers, and each
failure as the wallet's own reported one, which never names an address."""

import base64
import datetime as dt
import hashlib
import io
import json
import ssl

import pytest
from test_wallets import (
    CHANGE,
    ELECTRUM_GOT,
    FIRST,
    NOTICE,
    SECOND,
    XPUB,
    YPUB,
    ZPUB,
    Wire,
    _electrum,
    _electrum_answers,
    _got,
    _raw,
)

from moolakata import clock, net
from moolakata.bitcoin import keys, sources
from moolakata.bitcoin.stub import Stub
from moolakata.store.entities.accounts import WalletKey

httpx = net.httpx


class Http:
    """An explorer's or a node's HTTP answers: `answer` gives a response, or an error raised."""

    def __init__(self, answer):
        self.answer = answer
        self.asked: list = []
        self.bodies: list = []

    def get(self, url):
        self.asked.append(url)
        return self._out(self.answer(url))

    def post(self, url, json):
        self.asked.append((url, json["method"], json["params"]))
        self.bodies.append(json)
        return self._out(self.answer(json["method"], json["params"]))

    @staticmethod
    def _out(r):
        if isinstance(r, Exception):
            raise r
        return r


def _esplora(answer) -> sources.Esplora:
    e = sources.Esplora(sources.Config(), net.Guard())
    e.client = Http(answer)
    return e


def _node(answer, **cfg) -> sources.BitcoinNode:
    cfg = {"host": "node.lan", "port": 8332, "tls": False, **cfg}
    node = sources.BitcoinNode(sources.Config(kind="bitcoinNode", **cfg), net.Guard())
    node.client = Http(answer)
    return node


def _rpc(result) -> httpx.Response:
    return httpx.Response(200, json={"result": result, "error": None, "id": "mk"})


# ---------- choosing a source


def test_each_kind_is_its_own_source_and_a_node_needs_its_host():
    g = net.Guard()
    assert isinstance(sources.make(sources.Config(), g), sources.Esplora)
    node = dict(host="node.lan")
    assert isinstance(sources.make(sources.Config(kind="electrum", **node), g), sources.Electrum)
    assert isinstance(
        sources.make(sources.Config(kind="bitcoinNode", **node), g), sources.BitcoinNode
    )
    with pytest.raises(sources.SourceError, match=r"^Name the Electrum server's host first\.$"):
        sources.make(sources.Config(kind="electrum"), g)
    with pytest.raises(sources.SourceError, match=r"^Name the Bitcoin node's host first\.$"):
        sources.make(sources.Config(kind="bitcoinNode"), g)
    assert sources.Config(esploraUrl="/api").hosts() == ([], [])
    assert sources.Config(kind="bitcoinNode").hosts() == ([], [])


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
    # S13.5: an explorer of the household's own is a named host, which the guard lets reach
    # the LAN; a public one, or any of its subdomains, never is. A host that only ends in a
    # public one's name is another host.
    host = url.split("/")[2].lower()
    assert sources.Config(esploraUrl=url).hosts() == ([host], [host] if named else [])


# ---------- Esplora


def test_esplora_gives_the_tip_as_text_as_mempool_space_does():
    e = _esplora(lambda url: httpx.Response(200, text="919402"))
    assert e.test() == "Esplora answered: block 919,402"


def test_an_explorers_answer_without_a_content_type_is_read_as_text():
    e = _esplora(lambda url: httpx.Response(200, content=b"919402"))
    assert e.test() == "Esplora answered: block 919,402"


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
    e = sources.Esplora(sources.Config(esploraUrl=url), net.Guard())
    e.client = Http(lambda url: httpx.Response(200, text="7"))
    e.test()
    assert e.client.asked == [base + "/blocks/tip/height"]


def _read(t: dict, tip: int = 900_009) -> sources.Tx:
    """The one transaction an explorer lists for FIRST, read by `history`."""

    def answer(url):
        if url.endswith("/blocks/tip/height"):
            return httpx.Response(200, text=str(tip))
        return httpx.Response(200, json=[t])

    (got,) = _esplora(answer).history([FIRST])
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
    t = {"txid": "ab" * 32, "status": {"confirmed": True, "block_height": 900_000}}
    assert sources._esplora_tx(t, {FIRST}, 900_009).confirmations == 10


def test_a_transaction_listed_without_inputs_or_outputs_touches_nothing():
    got = _read({"txid": "ab" * 32, "status": {"confirmed": False}})
    assert (got.net, got.fee, got.addresses) == (0, 0, set())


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
    assert (got.net, got.fee, got.addresses) == (-10_000, 0, {FIRST})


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
    pages = {f"/address/{FIRST}/txs": first, f"/address/{FIRST}/txs/chain/{24:064x}": [tx(25)]}

    def answer(url):
        path = url.removeprefix(sources.DEFAULT_ESPLORA)
        return httpx.Response(200, text="900009") if path.endswith("height") else (
            httpx.Response(200, json=pages[path])
        )  # fmt: skip

    e = _esplora(answer)
    got = e.history([FIRST])
    assert len(got) == 27 and sum(t.net for t in got) == 27_000
    assert {t.confirmations for t in got} == {10, None}, "the unconfirmed one is not counted"


@pytest.mark.parametrize(
    "answer, words",
    [
        (httpx.ConnectTimeout(f"/address/{FIRST}"), " did not answer (ConnectTimeout)."),
        (httpx.Response(429), " asked to slow down (429); it is tried again later."),
        (httpx.Response(400), " answered 400."),
        (httpx.Response(503), " answered 503."),
        (httpx.Response(200, json=[{"status": {}}]), "'s answer could not be read (KeyError)."),
        (httpx.Response(200, json={"txid": FIRST}), "'s answer could not be read (TypeError)."),
    ],
)
def test_an_explorers_failure_says_what_to_fix_without_naming_an_address(answer, words):
    e = _esplora(lambda url: httpx.Response(200, text="1") if url.endswith("height") else answer)
    with pytest.raises(sources.SourceError) as got:
        e.history([FIRST])
    assert str(got.value) == sources.DEFAULT_ESPLORA + words
    assert FIRST not in str(got.value)


# ---------- an Electrum server


class Guard:
    """The egress guard's answer for the node: its address, as checked."""

    def check(self, host, port, use=None):
        # Asked of the host and port an admin named, for the bitcoin client (S13.5).
        assert (host, port, use) == ("node.lan", 50001, "bitcoin")
        return "192.168.1.20"


def _connected(monkeypatch, answer=None, **cfg):
    wires = []

    def connect(address, timeout):
        # To the address the guard checked; a server that never answers is given up on.
        assert (address, timeout) == (("192.168.1.20", 50001), 20)
        wires.append(Wire(answer or _electrum_answers()))
        return wires[-1]

    monkeypatch.setattr(sources.socket, "create_connection", connect)
    named = {"kind": "electrum", "host": "node.lan", "port": 50001, "tls": False}
    return sources.Electrum(sources.Config(**(named | cfg)), Guard()), wires


def test_an_electrum_server_without_tls_is_read_and_tested_on_connections_of_their_own(
    monkeypatch,
):
    e, wires = _connected(monkeypatch)
    assert _got(e.history([FIRST, SECOND, CHANGE])) == ELECTRUM_GOT
    assert e.test() == "Fulcrum 1.11 answered: block 900,105", "no certificate without TLS"
    assert len(wires) == 2 and all(w.closed for w in wires)
    assert wires[0].asked[0] == "server.version"


def test_an_electrum_servers_version_may_be_one_string(monkeypatch):
    answer = _electrum_answers()
    e, _ = _connected(
        monkeypatch, lambda m, *p: "ElectrumX 1.16" if m == "server.version" else answer(m, *p)
    )
    assert e.test() == "ElectrumX 1.16 answered: block 900,105"


def test_a_connection_opens_naming_moolakata_and_the_protocol_version_it_speaks(monkeypatch):
    # The Electrum protocol's handshake: the client's name, and version 1.4, whose methods
    # (a script hash's history, the tip's subscription) are the ones read.
    answer, asked = _electrum_answers(), []

    def recorded(method, *params):
        asked.append((method, *params))
        return answer(method, *params)

    e, _ = _connected(monkeypatch, recorded)
    e.history([FIRST])
    assert asked[0] == ("server.version", "MoolaKata", "1.4")


CERT = b"0\x82 the node's own certificate"  # its DER bytes: only their SHA-256 is read
CERT_SHA = hashlib.sha256(CERT).hexdigest()


def _over_tls(monkeypatch, **cfg):
    """An Electrum server over TLS presenting CERT; `wrapped` holds how each connection was
    wrapped. The handshake is the ssl module's, stood in for here; the context is a real one."""
    wrapped = []

    class Context(ssl.SSLContext):
        def wrap_socket(self, sock, server_hostname=None, **kw):
            wrapped.append((self.check_hostname, self.verify_mode, server_hostname))
            sock.getpeercert = lambda binary_form=False: CERT if binary_form else {}
            return sock

    monkeypatch.setattr(ssl, "create_default_context", lambda: Context(ssl.PROTOCOL_TLS_CLIENT))
    e, wires = _connected(monkeypatch, tls=True, **cfg)
    return e, wires, wrapped


@pytest.mark.parametrize(
    "confirmed, words",
    [
        (None, "Confirm the Electrum server's certificate in Settings › Bitcoin first."),
        (
            "00" * 32,
            "The Electrum server's certificate is not the one trusted: an admin confirms it in "
            "Settings › Bitcoin.",
        ),
    ],
    ids=["none confirmed", "another confirmed"],
)
def test_an_electrum_server_without_its_confirmed_certificate_is_never_read(
    monkeypatch, confirmed, words
):
    # S1.6.2.4: until an admin confirms the certificate it shows, the server is never read; the
    # refusal carries that certificate's fingerprint, for an admin to confirm.
    e, wires, _ = _over_tls(monkeypatch, certSha256=confirmed)
    with pytest.raises(sources.CertificateChanged) as refused:
        e.history([FIRST])
    assert (str(refused.value), refused.value.sha256) == (words, CERT_SHA)
    assert wires[0].closed and wires[0].asked == []


def test_an_electrum_server_presenting_its_confirmed_certificate_is_read(monkeypatch):
    # S1.6.2.4: Electrum servers mostly sign their own certificate, so the fingerprint an admin
    # confirmed is what is checked (in either case), not a chain or the name; the host's name
    # still goes in the handshake, for a server that answers to several.
    e, _, wrapped = _over_tls(monkeypatch, certSha256=CERT_SHA.upper())
    assert _got(e.history([FIRST, SECOND, CHANGE])) == ELECTRUM_GOT
    assert wrapped == [(False, ssl.CERT_NONE, "node.lan")]
    assert e.test() == f"Fulcrum 1.11 answered: block 900,105 · certificate SHA-256 {CERT_SHA}"


def test_lines_that_arrive_in_one_read_are_taken_one_at_a_time():
    # Notices the server pushes and the answer behind them often come in one read (S1.6.2.3):
    # each line is taken alone, the rest kept for the next.
    wire = Wire(_electrum_answers(), lambda req: [NOTICE, NOTICE])
    assert _got(_electrum(wire).history([FIRST, SECOND, CHANGE])) == ELECTRUM_GOT


class Once:
    """A connection that gives `data` in one read, then nothing."""

    def __init__(self, data: bytes):
        self.data = data

    def recv(self, n):
        data, self.data = self.data, b""
        return data


@pytest.mark.parametrize("size", [32, 33])
def test_an_electrum_answer_up_to_the_size_allowed_is_read_and_no_larger(monkeypatch, size):
    monkeypatch.setattr(net, "MAX_RESPONSE", 32)
    e = _electrum(Once(b"x" * (size - 1) + b"\n"))
    if size == 32:
        assert e._line() == b"x" * 31
    else:
        with pytest.raises(sources.SourceError, match=r"^The Electrum server's answer is larger"):
            e._line()


def test_an_unconfirmed_or_coinbase_transaction_is_read_from_the_server(monkeypatch):
    import hashlib

    coinbase = _raw([("00" * 32, 0xFFFFFFFF)], [(keys.script_of(FIRST), 5_000)])
    sh = hashlib.sha256(keys.script_of(FIRST)).digest()[::-1].hex()

    def answer(method, *params):
        if method == "blockchain.scripthash.get_history":
            return [{"tx_hash": "ef" * 32, "height": 0}] if params[0] == sh else []
        if method == "blockchain.transaction.get":
            return coinbase.hex()
        return _electrum_answers()(method, *params)

    e, _ = _connected(monkeypatch, answer)
    (t,) = e.history([FIRST])
    assert (t.net, t.fee, t.confirmations, t.confirmedAt) == (5_000, 0, None, None)


def test_a_raw_transactions_long_counts_are_read():
    # A count of 253 or more takes the 0xFD form and two bytes (the Bitcoin varint).
    raw = (2).to_bytes(4, "little") + b"\x00" + b"\xfd" + (253).to_bytes(2, "little")
    raw += ((1).to_bytes(8, "little") + b"\x00") * 253 + bytes(4)
    ins, outs = sources.parse_tx(raw)
    assert ins == [] and len(outs) == 253 and outs[0] == (b"", 1)


@pytest.mark.parametrize(
    "first, size, n",
    [(b"\xfc", 0, 252), (b"\xfd", 2, 0xFFFF), (b"\xfe", 4, 70_000), (b"\xff", 8, 2**33 + 5)],
)
def test_a_count_takes_the_bitcoin_varints_form_its_first_byte_names(first, size, n):
    # Under 0xFD the byte is the count; 0xFD, 0xFE and 0xFF are followed by it in 2, 4 or 8
    # bytes, little-endian. What follows the count is left to read.
    f = io.BytesIO(first + (n.to_bytes(size, "little") if size else b"") + b"rest")
    assert sources._varint(f) == n and f.read() == b"rest"


def test_a_spend_of_an_output_past_the_first_is_read_by_its_index(monkeypatch):
    # An input names the output it spends by txid and a 4-byte little-endian index.
    import hashlib

    first, other = keys.script_of(FIRST), keys.script_of(CHANGE)
    fund = _raw([("11" * 32, 0)], [(other, 7_000), (first, 50_000)])
    spend = _raw([("ab" * 32, 1)], [(other, 40_000)])
    assert sources.parse_tx(spend)[0] == [("ab" * 32, 1)]
    raws = {"ab" * 32: fund, "cd" * 32: spend, "11" * 32: _raw([("22" * 32, 0)], [(other, 60_000)])}
    sh = hashlib.sha256(first).digest()[::-1].hex()
    hist = [{"tx_hash": "ab" * 32, "height": 0}, {"tx_hash": "cd" * 32, "height": 0}]

    def answer(method, *params):
        if method == "blockchain.scripthash.get_history":
            return hist if params[0] == sh else []
        if method == "blockchain.transaction.get":
            return raws[params[0]].hex()
        return _electrum_answers()(method, *params)

    e, _ = _connected(monkeypatch, answer)
    got = {t.txid: (t.net, t.fee) for t in e.history([FIRST])}
    assert got == {"ab" * 32: (50_000, 0), "cd" * 32: (-50_000, 10_000)}


# Bitcoin's first block's header, 80 bytes: its time, little-endian at bytes 68 to 72, is
# 2009-01-03 18:15:05 UTC, and its bits, never zero, follow at 72 to 76.
GENESIS = (
    "0100000000000000000000000000000000000000000000000000000000000000000000003ba3edfd7a7b12b2"
    "7ac72c3e67768f617fc81bc3888a51323a9fb8aa4b1e5e4a29ab5f49ffff001d1dac2b7c"
)
OTHER = keys.script_of("3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy")  # an address of someone else's


def _server(hist: dict[str, list[tuple[str, int]]], raws: dict[str, bytes], asked: list):
    """An Electrum server's answers: each address's history as (txid, height), the raw
    transactions, GENESIS as every block's header, the tip at 10; `asked` gets each request."""
    by_hash = {
        hashlib.sha256(keys.script_of(a)).digest()[::-1].hex(): [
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
            return {"height": 10, "hex": GENESIS}
        if method == "blockchain.block.header":
            return GENESIS
        assert method == "blockchain.transaction.get"
        return raws[params[0]].hex()

    return answer


def test_a_transaction_is_dated_by_its_blocks_header_asked_once_and_none_while_unconfirmed(
    monkeypatch,
):
    # A block's time is its header's, read little-endian at bytes 68 to 72, and its depth
    # counts from the tip. Each block's header is asked once; none is asked for a transaction
    # in no block yet (height 0, or -1 while it spends another unconfirmed one).
    fund = _raw([("11" * 32, 0)], [(keys.script_of(FIRST), 1_000)])
    raws = dict.fromkeys(("a1" * 32, "a2" * 32, "a3" * 32, "a4" * 32), fund)
    raws["11" * 32] = _raw([("22" * 32, 0)], [(OTHER, 5_000)])
    hist = {FIRST: [("a1" * 32, 1), ("a2" * 32, 1), ("a3" * 32, 0), ("a4" * 32, -1)]}
    asked = []
    e, _ = _connected(monkeypatch, _server(hist, raws, asked))
    got = {t.txid: (t.confirmedAt, t.confirmations) for t in e.history([FIRST])}
    genesis = dt.datetime(2009, 1, 3, 18, 15, 5, tzinfo=dt.UTC)
    assert got == {
        "a1" * 32: (genesis, 10),
        "a2" * 32: (genesis, 10),
        "a3" * 32: (None, None),
        "a4" * 32: (None, None),
    }
    assert [p for m, *p in asked if m == "blockchain.block.header"] == [[1]]


def test_a_wallet_without_transactions_is_read_without_asking_the_tip(monkeypatch):
    # The tip only gives a transaction its depth: a wallet with none asks for its histories alone.
    asked = []
    e, _ = _connected(monkeypatch, _server({}, {}, asked))
    assert e.history([FIRST, CHANGE]) == []
    assert [m for m, *_ in asked] == ["server.version"] + ["blockchain.scripthash.get_history"] * 2


def test_a_spend_from_several_inputs_has_the_whole_fee_and_each_address_it_touched(monkeypatch):
    # The fee is what every input put in, others' too, less what the outputs took (the wallet's
    # share of it is sync's to take, S1.6.2.6); an address is touched by an input spending
    # from it as by an output paying it.
    first, second, change = (keys.script_of(a) for a in (FIRST, SECOND, CHANGE))
    raws = {
        "11" * 32: _raw([("22" * 32, 0)], [(OTHER, 5_000)]),
        "a1" * 32: _raw([("11" * 32, 0)], [(first, 30_000)]),
        "a2" * 32: _raw([("11" * 32, 0)], [(OTHER, 7), (second, 25_000)]),
        "a3" * 32: _raw([("11" * 32, 0)], [(OTHER, 10_000)]),
        "b1" * 32: _raw(
            [("a1" * 32, 0), ("a2" * 32, 1), ("a3" * 32, 0)], [(OTHER, 60_000), (change, 4_000)]
        ),
    }
    hist = {
        FIRST: [("a1" * 32, 0), ("b1" * 32, 0)],
        SECOND: [("a2" * 32, 0), ("b1" * 32, 0)],
        CHANGE: [("b1" * 32, 0)],
    }
    e, _ = _connected(monkeypatch, _server(hist, raws, []))
    got = {t.txid: (t.net, t.fee, t.addresses) for t in e.history([FIRST, SECOND, CHANGE])}
    assert got == {
        "a1" * 32: (30_000, 0, {FIRST}),
        "a2" * 32: (25_000, 0, {SECOND}),
        "b1" * 32: (-51_000, 1_000, {FIRST, SECOND, CHANGE}),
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
    answer = _electrum_answers()
    e, _ = _connected(monkeypatch, lambda m, *p: wrong if m == method else answer(m, *p))
    with pytest.raises(sources.SourceError) as got:
        e.history([FIRST])
    assert str(got.value) == f"The Electrum server's answer to {method} is not what was asked."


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
    wire = Recorded(_electrum_answers())
    _electrum(wire).history([FIRST, SECOND, CHANGE])
    assert {tuple(r) for r in wire.requests} == {("jsonrpc", "id", "method", "params")}
    assert {r["jsonrpc"] for r in wire.requests} == {"2.0"}
    ids = [r["id"] for r in wire.requests]
    assert len(ids) > 1 and len(set(ids)) == len(ids)


def test_a_raw_transaction_is_asked_for_as_hex():
    # blockchain.transaction.get gives the transaction's hex unless `verbose` is true, and an
    # Electrum server refuses a `verbose` that isn't a boolean.
    def as_a_server(req, res):
        if req["method"] != "blockchain.transaction.get":
            return res
        verbose = (req["params"] + [False])[1]
        if not isinstance(verbose, bool):
            error = {"code": 1, "message": '"verbose" must be a boolean'}
            return {"jsonrpc": "2.0", "id": req["id"], "error": error}
        return res | {"result": {"hex": res["result"]}} if verbose else res

    wire = Wire(_electrum_answers(), reply=as_a_server)
    assert _got(_electrum(wire).history([FIRST, SECOND, CHANGE])) == ELECTRUM_GOT


@pytest.mark.parametrize(
    "refused, words",
    [
        (ConnectionRefusedError(111, "Connection refused"), "node.lan:50001 did not answer"),
        (net.EgressRefused("node.lan is not a host"), "node.lan:50001 did not answer"),
    ],
)
def test_an_electrum_server_that_cant_be_reached_says_so(monkeypatch, refused, words):
    def connect(address, timeout):
        raise refused

    monkeypatch.setattr(sources.socket, "create_connection", connect)
    cfg = sources.Config(kind="electrum", host="node.lan", port=50001, tls=False)
    with pytest.raises(sources.SourceError, match=words):
        sources.Electrum(cfg, Guard()).history([FIRST])


class Broken(Wire):
    """A connection that fails as `how` says once the server is asked for a transaction."""

    def __init__(self, how):
        super().__init__(_electrum_answers())
        self.how = how

    def sendall(self, data):
        if b"transaction.get" in data and self.how == "send":
            raise BrokenPipeError(32, "Broken pipe")
        super().sendall(data)
        if b"transaction.get" in data:
            self.out = {"recv": self.out, "closed": b"", "big": b"x" * 64}[self.how]

    def recv(self, n):
        if self.how == "recv" and b"transaction" in str(self.asked[-1:]).encode():
            raise TimeoutError("timed out")
        return super().recv(n)


@pytest.mark.parametrize(
    "how, words",
    [
        ("send", "The Electrum server stopped answering: [Errno 32] Broken pipe"),
        ("recv", "The Electrum server stopped answering: timed out"),
        ("closed", "The Electrum server closed the connection."),
        ("big", "The Electrum server's answer is larger than allowed."),
    ],
)
def test_an_electrum_connection_that_fails_mid_read_says_so(monkeypatch, how, words):
    monkeypatch.setattr(net, "MAX_RESPONSE", 32)
    wire = Broken(how)
    if how != "big":
        monkeypatch.setattr(net, "MAX_RESPONSE", 20 * 1024 * 1024)
    e = _electrum(wire)
    with pytest.raises(sources.SourceError) as got:
        e.history([FIRST])
    assert str(got.value) == words and wire.closed and e.sock is None


def test_an_electrum_servers_refusal_names_what_it_refused():
    def refuse(req, res):
        if req["method"] != "blockchain.transaction.get":
            return res
        return {"jsonrpc": "2.0", "id": req["id"], "error": {"code": 2, "message": "unknown"}}

    with pytest.raises(sources.SourceError, match=r"refused blockchain\.transaction\.get"):
        _electrum(Wire(_electrum_answers(), reply=refuse)).history([FIRST])


# ---------- A Bitcoin node


@pytest.mark.parametrize(
    "answer, words",
    [
        (
            httpx.ConnectError("refused"),
            "The Bitcoin node at http://node.lan:8332 did not answer (ConnectError).",
        ),
        (httpx.Response(401), "The Bitcoin node refused the RPC user or password."),
        (httpx.Response(502, text="<html>Bad gateway</html>"), "The Bitcoin node answered 502."),
        (
            httpx.Response(500, json={"result": None, "error": {"message": "Method not found"}}),
            "The Bitcoin node refused getblockchaininfo: Method not found",
        ),
        (_rpc({"chain": "test", "blocks": 1}), "The Bitcoin node follows test, not mainnet."),
        (_rpc(["main"]), "The Bitcoin node's answer could not be read (AttributeError)."),
        (_rpc({"chain": "main"}), "The Bitcoin node's answer could not be read (KeyError)."),
    ],
)
def test_a_nodes_failure_says_what_to_fix(answer, words):
    with pytest.raises(sources.SourceError) as got:
        _node(lambda method, params: answer).test()
    assert str(got.value).startswith(words)


def test_a_node_over_tls_is_asked_at_its_https_address():
    node = _node(lambda method, params: _rpc({"chain": "main", "blocks": 1}), tls=True)
    node.test()
    assert node.client.asked[0][0] == "https://node.lan:8332/"
    failing = _node(lambda method, params: httpx.ConnectError("refused"), tls=True)
    with pytest.raises(sources.SourceError, match=r"^The Bitcoin node at https://node\.lan:8332 "):
        failing.test()


@pytest.mark.parametrize(
    "user, password, sent",
    [("alice", "rpc-pass-1", "alice:rpc-pass-1"), (None, None, ":"), ("alice", None, "alice:")],
)
def test_a_node_is_sent_the_rpc_user_and_password_and_a_blank_one_as_blank(user, password, sent):
    # A blank RPC user or password is sent empty, never as the word None (S16.7: the
    # password is cleared when the host changes).
    cfg = sources.Config(kind="bitcoinNode", host="node.lan", rpcUser=user, password=password)
    node = sources.BitcoinNode(cfg, net.Guard())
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
        if method == "getdescriptorinfo":
            return _rpc({"descriptor": params[0] + "#chk"})
        if method == "importdescriptors":
            have.extend(params[0])
            return _rpc([{"success": True}])
        raise AssertionError(method)

    node = _node(answer)
    node.wallet("moolakata-0a1b", [(f"addr({FIRST})", None)])
    assert have == [{"desc": f"addr({FIRST})#chk", "timestamp": 0, "watchonly": True}]
    node.wallet("moolakata-0a1b", [(f"addr({FIRST})", None)])
    assert len(have) == 1 and node.client.asked[-1][1] == "getdescriptorinfo"
    assert node.client.asked[0][0] == "http://node.lan:8332/"
    assert node.client.asked[1][0] == "http://node.lan:8332/wallet/moolakata-0a1b"


def test_a_node_lists_a_wallets_transactions_500_at_a_time():
    # Amounts in BTC as the node sends them, read as decimals.
    received = [
        {"txid": f"{i:064x}", "category": "receive", "amount": 0.00001,
         "address": FIRST, "confirmations": 7, "blocktime": 1_780_000_000}
        for i in range(500)
    ]  # fmt: skip
    later = [
        {"txid": "ab" * 32, "category": "send", "amount": -0.2, "fee": -0.00001,
         "address": "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy", "confirmations": 0},
        {"txid": "cd" * 32, "category": "immature", "amount": 6.25, "address": CHANGE},
    ]  # fmt: skip

    def answer(method, params):
        if method == "listtransactions":
            return _rpc(received if params[2] == 0 else later)
        return _rpc([{"address": FIRST}])

    txs, used = _node(answer).history_of("moolakata-0a1b")
    by = {t.txid: t for t in txs}
    assert len(by) == 502 and used == {FIRST}
    assert by[f"{0:064x}"].net == 1_000 and by[f"{0:064x}"].confirmations == 7
    sent = by["ab" * 32]
    assert (sent.net, sent.fee, sent.confirmedAt) == (-20_001_000, 1_000, None)
    assert by["cd" * 32].net == 0 and not by["cd" * 32].addresses, "only receive and send count"


def test_a_descriptor_key_is_given_to_the_node_a_chain_at_a_time():
    raw = keys.b58check_decode(ZPUB)
    xpub = keys.b58check_encode(bytes.fromhex("0488b21e") + raw[4:])
    k = WalletKey(
        id="WKey_d", accountId="a", kind="descriptor", value=f"wpkh({xpub}/<0;1>/*)",
        script="p2wpkh",
    )  # fmt: skip
    (recv, top), (chg, _) = sources.descriptors(k, None)
    assert recv.startswith(f"wpkh({xpub}/0/*)") and chg.startswith(f"wpkh({xpub}/1/*)")
    assert top == 0, "nothing derived yet: the first address"


@pytest.mark.parametrize(
    "value, script, inner",
    [
        (XPUB, "p2pkh", "pkh({})"),
        (YPUB, "p2sh-p2wpkh", "sh(wpkh({}))"),
        (ZPUB, "p2wpkh", "wpkh({})"),
    ],
)
@pytest.mark.parametrize("top, ranged", [(None, 0), (0, 0), (24, 24)])
def test_an_extended_key_is_given_to_the_node_as_its_scripts_two_chains(
    value, script, inner, top, ranged
):
    # The node reads every extended key as an xpub; the script is the descriptor's own.
    xpub = keys.b58check_encode(bytes.fromhex("0488b21e") + keys.b58check_decode(value)[4:])
    k = WalletKey(id="WKey_x", accountId="a", kind="xpub", value=value, script=script)
    assert sources.descriptors(k, top) == [
        (inner.format(f"{xpub}/0/*"), ranged),
        (inner.format(f"{xpub}/1/*"), ranged),
    ]


# Dev mode's stub wallet source, pinned: the same address gives the same made-up history in every
# release, so a dev database's wallets don't shift under it (S17.7). Read mid-afternoon, a day's
# transactions are dated at noon UTC, each as deep as a block every ten minutes since makes it
# (26 days, 3 hours and 37 minutes: 3,766 blocks), so a read records them (S1.6.2.6).
STUB_NOW = dt.datetime(2026, 10, 13, 15, 37, 12, 345678, tzinfo=dt.UTC)


def test_the_stub_gives_an_address_the_same_history_every_time(monkeypatch):
    monkeypatch.setattr(clock, "_fixed", STUB_NOW)
    noon = dict(hour=12, tzinfo=dt.UTC)
    assert Stub().history(["addr27"]) == [
        sources.Tx(
            "10684fb0770b4e1b2f745225a29b1bad98fb0e7cdc86946674eaa29ae56c710e",
            dt.datetime(2023, 9, 9, **noon), 35_986_700, 0, {"addr27"}, 162_742,
        ),
        # Half of what it received is spent later, with a fee of 1,420 sats.
        sources.Tx(
            "f6bfbc6948b21c8e324da64d06a3825320463f8497bb41d8e1da0aabe343d08a",
            dt.datetime(2026, 9, 17, **noon), -17_994_770, 1_420, {"addr27"}, 3_766,
        ),
    ]  # fmt: skip
    assert Stub().history(["addr0"]) == [
        sources.Tx(
            "ad22a7f0a037bbf08d138e0e8c8657e47f9f2549be5e3430fd9f11f902e258f3",
            dt.datetime(2024, 9, 3, **noon), 41_991_300, 0, {"addr0"}, 110_902,
        )
    ]  # fmt: skip
    assert Stub().history(["addr1"]) == [], "most addresses received nothing"
    # Each on a bound of the address's hash: 42 at its first byte receives nothing, and 64 at its
    # fifth received and spent nothing.
    assert Stub().history(["addr264"]) == []
    assert Stub().history(["addr5367"]) == [
        sources.Tx(
            "d1daa1dd4c376fa1912e89d1c52a2c8f29766018085bb9859cf974f43d1adffa",
            dt.datetime(2024, 3, 12, **noon), 40_163_600, 0, {"addr5367"}, 136_102,
        )
    ]  # fmt: skip


def test_the_stubs_history_of_a_thousand_addresses_is_the_same_every_time(monkeypatch):
    # About one address in six received coins, and about one in four of those spent some later.
    monkeypatch.setattr(clock, "_fixed", STUB_NOW)
    txs = Stub().history([f"addr{n}" for n in range(1000)])
    assert (len(txs), sum(t.net < 0 for t in txs)) == (197, 34)
    assert sum(t.net for t in txs) == 3_303_756_020 and sum(t.fee for t in txs) == 34 * 1_420
    assert sum((STUB_NOW - t.confirmedAt).days for t in txs) == 115_827
    assert all(type(t.net) is int for t in txs), "whole sats"


# One fee rule for every source (S1.6.2.6): a transaction has its fee only when the wallet's
# net is below 0. A coinjoin the wallet put an input into but took back as much or more from
# has none, whichever source read it. Each row: the wallet's net, and the fee read.
ONE_FEE_RULE = [(-1, 1_000), (0, 0), (1, 0)]


@pytest.mark.parametrize("net, fee", ONE_FEE_RULE)
def test_an_explorer_gives_a_fee_only_where_the_wallets_net_is_below_0(net, fee):
    t = {
        "txid": "ab" * 32,
        "status": {"confirmed": False},
        "vin": [
            {"prevout": {"scriptpubkey_address": FIRST, "value": 30_000}},
            {"prevout": {"scriptpubkey_address": "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy",
                         "value": 5_000}},
        ],
        "vout": [
            {"scriptpubkey_address": FIRST, "value": 30_000 + net},
            {"scriptpubkey_address": "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy", "value": 4_000 - net},
        ],
        "fee": 1_000,
    }  # fmt: skip
    got = _read(t)
    assert (got.net, got.fee) == (net, fee)


@pytest.mark.parametrize("net, fee", ONE_FEE_RULE)
def test_an_electrum_server_gives_a_fee_only_where_the_wallets_net_is_below_0(
    monkeypatch, net, fee
):
    first, change = keys.script_of(FIRST), keys.script_of(CHANGE)
    raws = {
        "11" * 32: _raw([("22" * 32, 0)], [(OTHER, 5_000)]),
        "a1" * 32: _raw([("11" * 32, 0)], [(first, 30_000)]),
        "12" * 32: _raw([("22" * 32, 0)], [(OTHER, 5_000)]),
        "b1" * 32: _raw(
            [("a1" * 32, 0), ("12" * 32, 0)], [(change, 30_000 + net), (OTHER, 4_000 - net)]
        ),
    }
    hist = {FIRST: [("a1" * 32, 0), ("b1" * 32, 0)], CHANGE: [("b1" * 32, 0)]}
    e, _ = _connected(monkeypatch, _server(hist, raws, []))
    got = {t.txid: (t.net, t.fee) for t in e.history([FIRST, CHANGE])}
    assert got["b1" * 32] == (net, fee)


@pytest.mark.parametrize("net, fee", ONE_FEE_RULE)
def test_a_node_gives_a_fee_only_where_the_wallets_net_is_below_0(net, fee):
    # The node lists what was sent less its fee, and what came back, in BTC.
    came_back = f"{(30_000_000 + 1_000 + net) / 100_000_000:.8f}"
    page = [
        {"txid": "ab" * 32, "category": "send", "amount": -0.3, "fee": -0.00001,
         "address": "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy", "confirmations": 0},
        {"txid": "ab" * 32, "category": "receive", "amount": float(came_back),
         "address": CHANGE, "confirmations": 0},
    ]  # fmt: skip

    def answer(method, params):
        return _rpc(page if method == "listtransactions" else [])

    [t], _ = _node(answer).history_of("moolakata-0a1b")
    assert (t.net, t.fee) == (net, fee)
