"""The bitcoin job (requirements S19.7.2, S1.6.2): the explorer or node Settings › Bitcoin names,
asked about a batch of a wallet's addresses, and answered in one plain shape. The server derives
the addresses and sends them; the descriptors and extended public keys never reach Courier.

1. **Esplora** (mempool.space, Blockstream, or the household's own) over HTTPS, or plain HTTP to
   one an admin typed: each address's transactions, with every input's previous output.
2. **An Electrum server** (Fulcrum, electrs) over TCP, TLS by default, its certificate checked
   against the fingerprint an admin confirmed (S1.6.2.4): each address's history by its script
   hash, and the raw transactions, parsed here.
3. **A Bitcoin node** (Bitcoin Core, or a fork that keeps its RPC) over JSON-RPC, with the
   password sealed for Courier and bound to the node's host (S19.6.3): the batch imported into
   the account's watch-only wallet as `addr()` descriptors, then its transactions listed.
4. **The stub**, dev mode's canned chain (S17.7, S19.10.2): made up from each address, reaching
   nothing.

The call is `{source, addresses}`, or `{source, test: true}` for Settings › Bitcoin's **Test**
(the chain's height and, for an Electrum server, its certificate). A read answers `{height,
addresses: {address: [txid, …]}, transactions: {txid: {height, time, inputs, outputs, fee}}}`:
each input and output an `{address, sats}`, an address null where its script pays none, an
input's sats null where the source does not say. Every answer of the source's is read here and
checked as it is read; what does not read is the source's failure, refused by the code of the
one problem it is, in words that never name an address or an amount (docs/courier/protocol.md
§4.7)."""

import base64
import datetime as dt
import hashlib
import json
import re
import ssl
from dataclasses import dataclass
from decimal import Decimal

import httpx

from .. import egress, texts
from ..calls import Call, register
from ..signing import Refused
from . import bitcoin_script as bs

SAT = 100_000_000
MAX_SATS = 21_000_000 * SAT
MAX_ADDRESSES = 1000  # in one call: the server sends its batches smaller
MAX_TRANSACTIONS = 20_000  # in one answer, past which a batch is too large to read at once
PAGES = 400  # of an address's transactions on Esplora, 25 to a page
# A node's import of new addresses rescans the chain from its start (S1.6.2.3), which Bitcoin
# Core answers only once done: with block filters a few minutes, without them far longer. Ten
# minutes lets a first read finish on a node that keeps its filters, and keeps one hourly read
# well inside its hour; a rescan past it goes on in the node, and the next read finds the
# addresses held and reads on. Every other call keeps egress's 20 seconds (S19.3.4).
IMPORT_SECONDS = 600.0
KINDS = ("esplora", "electrum", "bitcoinNode", "stub")
PUBLIC_EXPLORERS = ("mempool.space", "blockstream.info")
CREDENTIAL = "bitcoinPassword"  # the node's password, a setting of the server's (S19.6.1)
WALLET = re.compile(r"[A-Za-z0-9_.-]{1,64}")
HOST = re.compile(r"[A-Za-z0-9.:\[\]-]{1,253}")
CERTIFICATE = re.compile(r"[0-9a-f]{64}")
TXID = re.compile(r"[0-9a-f]{64}")
# An address as a source names it, whosever it is: checked only for its form.
ADDRESS = re.compile(r"[A-Za-z0-9]{14,90}")
GENESIS = 1_231_006_505  # the first block's time: none is earlier


class Failed(Exception):
    """The source did not answer, refused, or answered what does not read: the code of its
    words and their values (S17.3.11), which name the source and the kind of failure, never an
    address or an amount."""

    def __init__(self, code: str, **values) -> None:
        self.code = code
        self.values = values
        super().__init__(texts.text(code, values))


# Every code the source's failure is refused with, one problem each (courier/protocol.md §7):
# what it answered or did not, and the guard's refusal of where it is. The server reads these
# as the source's failure (S19.7.2), and a test holds the two lists alike.
SOURCE_FAILED = frozenset({
    "bitcoin-unread", "bitcoin-batch-too-many", "source-address-too-many", "source-silent",
    "source-limited", "bitcoin-source-http-refused", "node-silent", "electrum-closed",
    "electrum-not-asked",
    "electrum-request-other", "electrum-refused", "electrum-stopped", "electrum-too-large",
    "electrum-unread", "rpc-not-imported", "rpc-not-mainnet", "rpc-refused",
    "rpc-sign-in-refused", "rpc-silent", "rpc-http-refused", "rpc-unread", "rpc-wallet-too-many",
    *egress.CODES,
})  # fmt: skip


@dataclass(frozen=True)
class Source:
    kind: str
    url: str | None = None  # Esplora's
    host: str | None = None  # an Electrum server's or a node's
    port: int | None = None
    tls: bool = True
    certificate: str | None = None  # an Electrum server's, as an admin confirmed it
    user: str | None = None  # a node's RPC user
    wallet: str | None = None  # a node's wallet for the account
    at: dt.datetime | None = None  # the stub's moment: the server's clock

    def said(self) -> dict:
        """The source, as a failure's words name it: its kind, and an explorer by its host."""
        return {"kind": self.kind, "host": httpx.URL(self.url).host if self.url else ""}

    def hosts(self) -> tuple[frozenset[str], frozenset[str]]:
        """The host it reaches, and whether an admin typed it (which may be a private address,
        S19.3.4): a public explorer is not typed."""
        if self.kind == "esplora":
            host = (httpx.URL(self.url).host or "").lower()
            public = any(host == p or host.endswith("." + p) for p in PUBLIC_EXPLORERS)
            return frozenset({host}), frozenset() if public else frozenset({host})
        if self.kind in ("electrum", "bitcoinNode"):
            return frozenset({self.host}), frozenset({self.host})
        return frozenset(), frozenset()


def _invalid(code: str, **values) -> Refused:
    return Refused(code, **values)


def source(body: dict) -> Source:
    """The call's source, every field checked: refused by the field's own code otherwise."""
    src = body.get("source")
    if not isinstance(src, dict) or src.get("kind") not in KINDS:
        raise _invalid("bitcoin-source-missing")
    kind = src["kind"]
    if kind == "esplora":
        url = src.get("url")
        if not isinstance(url, str) or len(url) > 500:
            raise _invalid("esplora-address-missing")
        try:
            parsed = httpx.URL(url)
            host = parsed.host  # read here: a host IDNA refuses (`xn--`) raises as it is read
        except httpx.InvalidURL, UnicodeError:
            raise _invalid("esplora-address-missing") from None
        if parsed.scheme not in ("https", "http") or not host:
            raise _invalid("esplora-address-missing")
        out = Source(kind, url=url.rstrip("/"))
        if parsed.scheme == "http" and not out.hosts()[1]:
            raise _invalid("explorer-https-only")
        return out
    if kind == "stub":
        at = src.get("at")
        try:
            when = dt.datetime.fromisoformat(at) if isinstance(at, str) else None
        except ValueError:
            when = None
        if when is None or when.tzinfo is None:
            raise _invalid("stub-moment-missing")
        return Source(kind, at=when)
    host, port, tls = src.get("host"), src.get("port"), src.get("tls")
    if not isinstance(host, str) or not HOST.fullmatch(host):
        raise _invalid("node-host-missing")
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise _invalid("node-port-missing")
    if not isinstance(tls, bool):
        raise _invalid("node-tls-missing")
    cert = src.get("certificate")
    if cert is not None and not (isinstance(cert, str) and CERTIFICATE.fullmatch(cert)):
        raise _invalid("certificate-not-sha256")
    user, wallet = src.get("user"), src.get("wallet")
    if user is not None and not (isinstance(user, str) and 0 < len(user) <= 200):
        raise _invalid("node-user-invalid")
    if wallet is not None and not (isinstance(wallet, str) and WALLET.fullmatch(wallet)):
        raise _invalid("node-wallet-invalid")
    return Source(
        kind,
        host=host.lower().rstrip("."),
        port=port,
        tls=tls,
        certificate=cert,
        user=user,
        wallet=wallet,
    )


def addresses(body: dict) -> list[str]:
    a = body.get("addresses")
    if not isinstance(a, list) or len(a) > MAX_ADDRESSES:
        raise _invalid("bitcoin-addresses-too-many", most=MAX_ADDRESSES)
    out = []
    for x in a:
        if not isinstance(x, str) or not bs.is_address(x):
            raise _invalid("bitcoin-addresses-not-mainnet")
        # A bech32 address in lower case, as every source writes it, whichever case it was
        # typed in: the answer names it so.
        x = x.lower() if x[:3].lower() == "bc1" else x
        if x not in out:
            out.append(x)
    return out


# ---------- what every source's answer is read as


def _sats(v, what: str = "an amount") -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAX_SATS:
        raise ValueError(f"{what} out of range")
    return v


def _btc(v) -> int:
    """A node's amount in bitcoin, read as a decimal, as whole sats: a fraction of a sat is no
    amount (S1.6.4)."""
    if isinstance(v, bool) or not isinstance(v, (int, Decimal)):
        raise ValueError("an amount is not a number")
    # The answer's JSON gives finite numbers only (a float read as a decimal, or an int), so
    # this raises nothing but Overflow past the decimal's range: the answer not read.
    sats = Decimal(v) * SAT
    if sats != sats.to_integral_value():
        raise ValueError("an amount is not whole sats")
    return int(sats)


def _int(v, low: int = 0, high: int = 10**9) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise ValueError("a number out of range")
    return v


def _txid(v) -> str:
    if not isinstance(v, str) or not TXID.fullmatch(v):
        raise ValueError("not a txid")
    return v


def _address(v) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str) or not ADDRESS.fullmatch(v):
        raise ValueError("not an address")
    return v


def _time(v) -> int:
    t = _int(v, GENESIS, 2**40)
    return t


class Answer:
    """A read's plain shape, built as the source is read: each address asked with its txids,
    and each transaction once."""

    def __init__(self, height: int) -> None:
        self.height = _int(height, 0, 10**8)
        self.by_address: dict[str, list[str]] = {}
        self.txs: dict[str, dict] = {}

    def add(self, address: str, txid: str, tx: dict) -> None:
        if not _touches(tx, address):
            return  # listed for it, but paying it nothing and spending nothing of it
        if txid not in self.txs:
            if len(self.txs) >= MAX_TRANSACTIONS:
                raise Failed("bitcoin-batch-too-many", most=MAX_TRANSACTIONS)
            h = tx["height"]
            if h is not None and h > self.height:
                raise ValueError("a block past the chain's height")
            self.txs[txid] = tx
        mine = self.by_address.setdefault(address, [])
        if txid not in mine:
            mine.append(txid)

    def out(self) -> dict:
        return {"height": self.height, "addresses": self.by_address, "transactions": self.txs}


def _tx(height, time, inputs: list, outputs: list, fee) -> dict:
    return {
        "height": height,
        "time": time,
        "inputs": [{"address": a, "sats": s} for a, s in inputs],
        "outputs": [{"address": a, "sats": s} for a, s in outputs],
        "fee": fee,
    }


def _fee(inputs: list, outputs: list) -> int | None:
    """What a transaction paid, when every input's amount is known."""
    if not inputs or any(s is None for _, s in inputs):
        return None
    paid = sum(s for _, s in inputs) - sum(s for _, s in outputs)
    return paid if paid >= 0 else None


def _touches(tx: dict, address: str) -> bool:
    return any(x["address"] == address for x in tx["inputs"] + tx["outputs"])


# ---------- Esplora


class Esplora:
    def __init__(self, src: Source, guard: egress.Guard) -> None:
        self.src = src
        hosts, typed = src.hosts()
        plain = typed if httpx.URL(src.url).scheme == "http" else frozenset()
        self.client = egress.Client(guard, hosts, typed, plain=plain)

    def _get(self, path: str):
        try:
            r = self.client.get(self.src.url + path)
        except egress.Coded:
            # The guard's refusal, or an answer past its ceiling or in an encoding Courier does
            # not read: passed on by its own code, never as the source's silence (S17.3.11).
            raise
        except httpx.HTTPError as e:
            # The error's kind only: its text may carry the URL, which names an address.
            raise Failed("source-silent", error=type(e).__name__, **self.src.said()) from None
        if r.status_code == 429:
            raise Failed("source-limited", **self.src.said())
        if r.status_code >= 400:
            raise Failed("bitcoin-source-http-refused", status=r.status_code, **self.src.said())
        if "json" in r.headers.get("content-type", ""):
            return json.loads(r.text, parse_float=Decimal)
        return r.text

    def _tip(self) -> int:
        text = self._get("/blocks/tip/height")
        if not isinstance(text, str) or not text.strip().isdigit():
            raise ValueError("the tip is not a number")
        return int(text.strip())

    def test(self) -> dict:
        return {"height": self._tip(), "server": None, "certificate": None}

    def read(self, wanted: list[str]) -> dict:
        out = Answer(self._tip())
        for a in wanted:
            page = self._get(f"/address/{a}/txs")
            for _ in range(PAGES):
                if not isinstance(page, list):
                    raise ValueError("a page of transactions is not a list")
                for t in page:
                    txid, tx = _esplora_tx(t)
                    out.add(a, txid, tx)
                confirmed = [t for t in page if t["status"].get("confirmed")]
                if len(confirmed) < 25:
                    break
                page = self._get(f"/address/{a}/txs/chain/{_txid(confirmed[-1]['txid'])}")
            else:
                raise Failed("source-address-too-many", **self.src.said())
        return out.out()


def _esplora_tx(t) -> tuple[str, dict]:
    if not isinstance(t, dict):
        raise ValueError("a transaction is not an object")
    txid = _txid(t["txid"])
    st = t.get("status")
    if not isinstance(st, dict):
        raise ValueError("a transaction has no status")
    # A block it does not name, or its time, is not known: the server waits for a read that
    # says it (S1.6.2.6), and dates nothing in its place.
    confirmed = st.get("confirmed") is True
    h, when = st.get("block_height"), st.get("block_time")
    height = _int(h, 0, 10**8) if confirmed and h is not None else None
    when = _time(when) if confirmed and when is not None else None
    inputs = []
    for i in t.get("vin") or []:
        if i.get("is_coinbase"):
            inputs.append((None, None))
            continue
        p = i["prevout"]
        inputs.append((_address(p.get("scriptpubkey_address")), _sats(p["value"])))
    outputs = [
        (_address(o.get("scriptpubkey_address")), _sats(o["value"])) for o in t.get("vout") or []
    ]
    fee = t.get("fee")
    fee = _sats(fee) if fee is not None else _fee(inputs, outputs)
    return txid, _tx(height, when, inputs, outputs, fee)


# ---------- Electrum


class Electrum:
    def __init__(self, src: Source, guard: egress.Guard) -> None:
        self.src, self.guard = src, guard
        self.sock = None
        self.buf = b""
        self.n = 0
        self.raw: dict[str, bytes] = {}
        self.seen: str | None = None  # the certificate's SHA-256, once connected
        self.testing = False

    def _connect(self) -> None:
        hosts, typed = self.src.hosts()
        try:
            s = egress.connect(self.guard, self.src.host, self.src.port, hosts, typed)
        except egress.Coded as e:
            raise Failed(e.code, **e.values) from None
        except (OSError, httpx.HTTPError) as e:
            raise Failed(
                "node-silent", host=self.src.host, port=self.src.port, error=type(e).__name__
            ) from None
        if self.src.tls:
            # Electrum servers mostly use a certificate they made themselves: trusted by the
            # fingerprint an admin confirmed, never by the system's roots (S19.3.4, S1.6.2.4).
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            try:
                s = ctx.wrap_socket(s, server_hostname=self.src.host)
            except OSError as e:
                s.close()
                # TLS's own reason (WRONG_VERSION_NUMBER) says what to fix: a port not TLS's.
                why = getattr(e, "reason", None) or str(e) or type(e).__name__
                raise Failed(
                    "node-silent", host=self.src.host, port=self.src.port, error=why
                ) from None
            self.seen = hashlib.sha256(s.getpeercert(binary_form=True) or b"").hexdigest()
            if not self.testing and self.seen != self.src.certificate:
                s.close()
                raise Refused(
                    "certificate-untrusted" if self.src.certificate else "certificate-unconfirmed",
                    extra={"certificate": self.seen},
                )
        self.sock = s

    def _line(self) -> bytes:
        try:
            while b"\n" not in self.buf:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise Failed("electrum-closed")
                self.buf += chunk
                if len(self.buf) > egress.MAX_ANSWER:
                    raise Failed("electrum-too-large", most=egress.MAX_ANSWER >> 20)
        except OSError as e:
            raise Failed("electrum-stopped", error=type(e).__name__) from None
        line, self.buf = self.buf.split(b"\n", 1)
        return line

    def call(self, method: str, *params, want: type | None = None):
        """One request's answer, matched to it by its id: a notice the server pushes, such as
        a new block once the tip is subscribed, is no answer."""
        if self.sock is None:
            self._connect()
            self.call("server.version", "MoolaKata", "1.4")
        self.n += 1
        msg = json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        try:
            self.sock.sendall(msg.encode() + b"\n")
        except OSError as e:
            raise Failed("electrum-stopped", error=type(e).__name__) from None
        while True:
            try:
                out = json.loads(self._line(), parse_float=Decimal)
            except ValueError:
                out = None
            if not isinstance(out, dict):
                raise Failed("electrum-unread", method=method)
            if out.get("id") is None and "method" in out:
                continue
            if out.get("id") != self.n:
                raise Failed("electrum-request-other", method=method)
            break
        if out.get("error"):
            raise Failed("electrum-refused", method=method)
        result = out.get("result")
        if want is not None and not isinstance(result, want):
            raise Failed("electrum-not-asked", method=method)
        return result

    def close(self) -> None:
        if self.sock is not None:
            self.sock.close()
        self.sock, self.buf = None, b""

    def test(self) -> dict:
        self.testing = True
        try:
            ver = self.call("server.version", "MoolaKata", "1.4")
            tip = self.call("blockchain.headers.subscribe", want=dict)
        finally:
            self.close()
        name = ver[0] if isinstance(ver, list) and ver else ver
        name = name if isinstance(name, str) else None
        if name is not None:
            name = "".join(ch for ch in name if ch.isprintable())[:100] or None
        return {
            "height": _int(tip["height"], 0, 10**8),
            "server": name,
            "certificate": self.seen if self.src.tls else None,
        }

    def _tx(self, txid: str) -> bytes:
        if txid not in self.raw:
            raw = bytes.fromhex(self.call("blockchain.transaction.get", txid, False, want=str))
            # A transaction is what its id says: one another id names is no answer.
            if bs.txid_of(raw) != txid:
                raise ValueError("a transaction is not the one asked for")
            self.raw[txid] = raw
        return self.raw[txid]

    def read(self, wanted: list[str]) -> dict:
        try:
            return self._read(wanted)
        finally:
            self.close()

    def _read(self, wanted: list[str]) -> dict:
        history: dict[str, list[tuple[str, int]]] = {}
        for a in wanted:
            sh = hashlib.sha256(bs.script_of(a)).digest()[::-1].hex()
            got = self.call("blockchain.scripthash.get_history", sh, want=list)
            history[a] = [(_txid(h["tx_hash"]), _int(h["height"], -1, 10**8)) for h in got]
        # The tip only gives a transaction its depth: a batch with none asks for its histories
        # alone, and answers the chain's height as 0, which no depth is counted from.
        any_tx = any(history.values())
        tip = self.call("blockchain.headers.subscribe", want=dict)["height"] if any_tx else 0
        out = Answer(tip)
        times: dict[int, int] = {}
        made: dict[str, dict] = {}
        for a, entries in history.items():
            for txid, height in entries:
                if txid not in made:
                    if height > 0 and height not in times:
                        header = bytes.fromhex(
                            self.call("blockchain.block.header", height, want=str)
                        )
                        if len(header) != 80:
                            raise ValueError("a block header is not 80 bytes")
                        times[height] = _time(int.from_bytes(header[68:72], "little"))
                    made[txid] = self._made(txid, height, times.get(height))
                out.add(a, txid, made[txid])
        return out.out()

    def _made(self, txid: str, height: int, when: int | None) -> dict:
        ins, outs = bs.parse_tx(self._tx(txid))
        inputs = []
        for ptxid, idx in ins:
            if ptxid == "00" * 32:
                inputs.append((None, None))
                continue
            _, pouts = bs.parse_tx(self._tx(ptxid))
            script, value = pouts[idx]
            inputs.append((bs.address_of_script(script), _sats(value)))
        outputs = [(bs.address_of_script(s), _sats(v)) for s, v in outs]
        confirmed = height > 0
        return _tx(
            height if confirmed else None,
            when if confirmed else None,
            inputs,
            outputs,
            _fee(inputs, outputs),
        )


# ---------- A Bitcoin node


class BitcoinNode:
    def __init__(self, src: Source, guard: egress.Guard, password: str) -> None:
        self.src = src
        scheme = "https" if src.tls else "http"
        self.url = f"{scheme}://{src.host}:{src.port}"
        hosts, typed = src.hosts()
        auth = base64.b64encode(f"{src.user or ''}:{password}".encode()).decode()
        self.client = egress.Client(
            guard,
            hosts,
            typed,
            plain=frozenset() if src.tls else typed,
            headers={"Authorization": "Basic " + auth},
        )

    def call(self, method: str, *params, wallet: str | None = None, quiet: bool = False,
             wait: float | None = None):  # fmt: skip
        """One RPC; `wait`, a longer read than egress's for a call the node answers only once
        its work is done."""
        url = self.url + (f"/wallet/{wallet}" if wallet else "/")
        body = {"jsonrpc": "1.0", "id": "mk", "method": method, "params": list(params)}
        timeout = (
            egress.TIMEOUT if wait is None else httpx.Timeout(wait, connect=egress.CONNECT_SECONDS)
        )
        try:
            r = self.client.post(url, json=body, timeout=timeout)
        except egress.Coded:  # by its own code, as an explorer's (`_get`)
            raise
        except httpx.HTTPError as e:
            raise Failed("rpc-silent", error=type(e).__name__) from None
        if r.status_code == 401:
            raise Failed("rpc-sign-in-refused")
        try:
            # Amounts in BTC, read as decimals: a float would lose a sat (S1.6.4).
            out = json.loads(r.text, parse_float=Decimal)
        except ValueError:
            raise Failed("rpc-http-refused", status=r.status_code) from None
        if not isinstance(out, dict):
            raise Failed("rpc-unread", method=method)
        if out.get("error"):
            if quiet:
                return None
            raise Failed("rpc-refused", method=method)
        return out.get("result")

    def _tip(self) -> int:
        info = self.call("getblockchaininfo")
        if info.get("chain") != "main":
            raise Failed("rpc-not-mainnet")
        return _int(info["blocks"], 0, 10**8)

    def test(self) -> dict:
        return {"height": self._tip(), "server": None, "certificate": None}

    def _wallet(self, name: str, wanted: list[str]) -> None:
        """The account's watch-only wallet, made or loaded, with the batch's addresses
        imported as `addr()` descriptors, rescanned from the start (S1.6.2.3)."""
        loaded = name in self.call("listwallets")
        if not loaded and self.call("loadwallet", name, quiet=True) is None:
            # Watch-only and blank, a descriptor wallet: it holds no key (S1.6.2.2).
            self.call("createwallet", name, True, True, "", False, True)
        have = set()
        for d in self.call("listdescriptors", wallet=name)["descriptors"]:
            if isinstance(d, dict) and isinstance(d.get("desc"), str):
                have.add(d["desc"].split("#")[0])
        new = [
            {"desc": bs.descriptor(a), "timestamp": 0} for a in wanted if f"addr({a})" not in have
        ]
        if new:
            done = self.call("importdescriptors", new, wallet=name, wait=IMPORT_SECONDS)
            if not isinstance(done, list) or not all(
                isinstance(x, dict) and x.get("success") is True for x in done
            ):
                raise Failed("rpc-not-imported")

    def read(self, wanted: list[str]) -> dict:
        name = self.src.wallet
        self._wallet(name, wanted)
        out = Answer(self._tip())
        seen: dict[str, tuple[int | None, int | None]] = {}
        skip = 0
        for _ in range(PAGES):
            page = self.call("listtransactions", "*", 500, skip, True, wallet=name)
            if not isinstance(page, list):
                raise ValueError("the transactions are not a list")
            for e in page:
                txid = _txid(e["txid"])
                depth = _int(e.get("confirmations") or 0, -(10**8), 10**8)
                height = _int(e["blockheight"], 0, 10**8) if depth > 0 else None
                when = _time(e["blocktime"]) if depth > 0 else None
                seen[txid] = (height, when)
            if len(page) < 500:
                break
            skip += 500
        else:
            raise Failed("rpc-wallet-too-many")
        prevs: dict[str, dict | None] = {}
        for txid, (height, when) in seen.items():
            tx = self._made(name, txid, height, when, prevs)
            for a in wanted:
                if _touches(tx, a):
                    out.add(a, txid, tx)
        return out.out()

    def _decoded(self, name: str, txid: str, prevs: dict) -> dict | None:
        """A wallet transaction, decoded; None for one the wallet does not hold."""
        if txid not in prevs:
            got = self.call("gettransaction", txid, True, True, wallet=name, quiet=True)
            prevs[txid] = got if isinstance(got, dict) else None
        return prevs[txid]

    def _made(self, name: str, txid: str, height, when, prevs: dict) -> dict:
        got = self._decoded(name, txid, prevs)
        if got is None:
            raise ValueError("a listed transaction is not the wallet's")
        d = got["decoded"]
        if _txid(d["txid"]) != txid:
            raise ValueError("a transaction is not the one asked for")
        inputs = []
        for i in d["vin"]:
            if "coinbase" in i:
                inputs.append((None, None))
                continue
            prev = self._decoded(name, _txid(i["txid"]), prevs)
            if prev is None:
                # Someone else's coins: the wallet knows neither their address nor amount.
                inputs.append((None, None))
                continue
            o = prev["decoded"]["vout"][_int(i["vout"], 0, bs.MAX_COUNT)]
            inputs.append((_node_address(o), _btc(o["value"])))
        outputs = [(_node_address(o), _btc(o["value"])) for o in d["vout"]]
        fee = got.get("fee")
        # The node names a fee only when every input was the wallet's, negative (sent).
        fee = -_btc(fee) if fee is not None and fee <= 0 else _fee(inputs, outputs)
        return _tx(height, when, inputs, outputs, _sats(fee, "a fee") if fee is not None else None)


def _node_address(o: dict) -> str | None:
    spk = o.get("scriptPubKey") or {}
    if "address" in spk:
        return _address(spk["address"])
    many = spk.get("addresses")
    return _address(many[0]) if isinstance(many, list) and len(many) == 1 else None


def _node_password(courier, src: Source) -> str:
    """The node's password, sent only to the host it is bound to (S19.6.3)."""
    held = courier.store.credential(CREDENTIAL)
    if held is None:
        raise Refused(
            "node-password-unset",
            extra={"host": src.host, "bound": None},
            host=src.host,
        )
    if held.host != src.host:
        raise Refused(
            "node-password-elsewhere",
            extra={"host": src.host, "bound": held.host},
            host=src.host,
            bound=held.host,
        )
    return held.value


def reader(courier, src: Source):
    if src.kind == "esplora":
        return Esplora(src, courier.guard)
    if src.kind == "electrum":
        return Electrum(src, courier.guard)
    if src.kind == "bitcoinNode":
        return BitcoinNode(src, courier.guard, _node_password(courier, src))
    from .bitcoin_stub import Stub

    return Stub(src)


def run(courier, body: dict) -> dict:
    src = source(body)
    test = body.get("test") is True
    wanted = [] if test else addresses(body)
    if not test and src.kind == "bitcoinNode" and src.wallet is None:
        raise _invalid("node-wallet-missing")
    r = reader(courier, src)
    try:
        return r.test() if test else r.read(wanted)
    except Failed as e:
        raise Refused(e.code, **e.values) from None
    except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError) as e:
        # By the error's kind alone, as its text may name an address.
        raise Refused("bitcoin-unread", error=type(e).__name__, **src.said()) from None
    except egress.Coded as e:
        raise Refused(e.code, **e.values) from None


def _hosts(body: dict) -> frozenset[str]:
    try:
        return source(body).hosts()[0]
    except Refused:
        return frozenset()


def _typed(body: dict) -> frozenset[str]:
    try:
        return source(body).hosts()[1]
    except Refused:
        return frozenset()


register(Call("bitcoin", run, job=True, hosts=_hosts, typed=_typed))
