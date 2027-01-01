"""Where a wallet's history comes from (requirements S1.6.2, S19.7.2): the explorer or node an
admin sets in Settings › Bitcoin (a public Esplora, or the household's own Esplora, Electrum
server or Bitcoin node), read by MoolaKata Courier. The server reaches none of them itself
(S13.5).

The server derives each wallet's addresses (S1.6.1) and sends them to Courier in batches, as
the `bitcoin` call (docs/courier/protocol.md §4.7); the descriptors, the extended public keys
and the derivation never leave the server. Courier answers each address's transactions in one
plain shape, which is checked here before anything in it is used: only the addresses asked for,
each transaction listed under an address it touches, txids of 64 hex digits, whole sats of at
most 21 million bitcoin, heights no greater than the chain's and times from the first block's
to now. A transaction read in two batches must say the same in both, but where one of them knew
what the other did not (a node learns an input's address once the address paying it is
watched). Each transaction's effect on the wallet and its confirmations are worked out here
(S1.6.2.6)."""

import datetime as dt
import re
from dataclasses import dataclass, field

import httpx

from .. import clock, words
from ..said import Reason, Said, entry_of
from ..tasks import TaskError

SAT = 100_000_000
MAX_SATS = 21_000_000 * SAT
DEFAULT_ESPLORA = "https://mempool.space/api"
PUBLIC_EXPLORERS = ("mempool.space", "blockstream.info")
KINDS = ("esplora", "electrum", "bitcoinNode")
# Addresses in one call to Courier: a wallet's first read is its gap on both chains, 40 at the
# default, so most wallets are one batch; a long-used one, a few.
BATCH = 100
GENESIS = 1_231_006_505  # the first block's time
# How long a node's read through Courier may take: Courier's wait on the node's import of new
# addresses, which rescans the chain (courier/moolakata_courier/jobs/bitcoin.py,
# IMPORT_SECONDS), and a minute more for the rest of the read.
NODE_READ_SECONDS = 600.0 + 60.0
TXID = re.compile(r"[0-9a-f]{64}")
FINGERPRINT = re.compile(r"[0-9a-f]{64}")
# The node's password (S1.6.2.2): a setting whose credential Courier keeps (S19.6.1).
CREDENTIAL = "bitcoinPassword"


class SourceError(Reason, TaskError):
    """The explorer or node, or Courier, couldn't answer: the message says what to fix, and
    never names an address or an amount; a reason of the table's, by its code and values
    (S17.3.11)."""


class CertificateChanged(SourceError):
    """An Electrum server presented a certificate other than the one trusted (S1.6.2.4), or
    none is trusted yet: refused until an admin confirms the one it shows."""

    def __init__(self, sha256: str, code: str = "state.bitcoin-certificate-changed", **values):
        super().__init__(code, **values)
        self.sha256 = sha256


class WaitsForCourier(SourceError):
    """No Courier is paired and confirmed: wallets are not read, and say they wait for it
    (S19.10.3)."""

    def __init__(self) -> None:
        super().__init__("state.bitcoin-courier-unpaired")


@dataclass
class Tx:
    """A transaction's effect on one wallet, worked out from Courier's answer."""

    txid: str
    confirmedAt: dt.datetime | None  # None while unconfirmed
    net: int = 0  # sats, + into the addresses, − out of them
    # Sats, the whole transaction's, when the wallet's net is below 0: one rule for every
    # source, so a coinjoin it put in no more than it took back has none (S1.6.2.6).
    fee: int = 0
    addresses: set[str] = field(default_factory=set)  # ours it touched
    confirmations: int | None = None  # None: not known, so it waits (S1.6.2.6)


@dataclass
class Config:
    """Settings › Bitcoin's source, as the server holds it: no password, which Courier keeps
    (S19.6)."""

    kind: str = "esplora"
    esploraUrl: str = DEFAULT_ESPLORA
    host: str | None = None
    port: int = 50002
    tls: bool = True
    rpcUser: str | None = None
    certSha256: str | None = None  # an Electrum server's certificate, trusted on first use

    def hosts(self) -> tuple[list[str], list[str]]:
        """The hosts Courier reaches for it, and those named by an admin (a node on the LAN,
        S19.3.4)."""
        if self.kind == "esplora":
            host = (httpx.URL(self.esploraUrl).host or "").lower()
            if not host:
                return [], []
            public = any(host == p or host.endswith("." + p) for p in PUBLIC_EXPLORERS)
            return [host], [] if public else [host]
        if self.kind == "stub":
            return [], []
        return ([self.host], [self.host]) if self.host else ([], [])

    def body(self, wallet: str | None = None) -> dict:
        """The source as Courier's `bitcoin` call names it (courier/protocol.md §4.7)."""
        if self.kind == "esplora":
            return {"kind": "esplora", "url": self.esploraUrl}
        if self.kind == "stub":
            # Dev mode's canned chain is dated from this server's clock (S17.7).
            return {"kind": "stub", "at": clock.now().isoformat()}
        out = {"kind": self.kind, "host": self.host, "port": self.port, "tls": self.tls}
        if self.kind == "electrum":
            out["certificate"] = (self.certSha256 or "").lower() or None
        else:
            out["user"] = self.rpcUser
            out["wallet"] = wallet
        return out


def norm(address: str) -> str:
    """An address as Courier answers it: a bech32 one in lower case, as it may be typed in
    either (S1.6.1.1)."""
    return address.lower() if address[:3].lower() == "bc1" else address


# ---------- Courier's answer, checked


def _invalid(code: str, **values) -> SourceError:
    """Courier's answer that fails a check, the check's reason an entry of the table's."""
    return SourceError("state.bitcoin-answer-unusable", why=[words.entry(code, **values)])


def _int(v, low: int, high: int, code: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise _invalid(code)
    return v


def _side(items, what: str, inputs: bool) -> list[tuple[str | None, int | None]]:
    if not isinstance(items, list) or len(items) > 100_000:
        raise _invalid("reason.bitcoin-side-not-list", side=what)
    out = []
    for x in items:
        if not isinstance(x, dict):
            raise _invalid("reason.bitcoin-side-not-list", side=what)
        a, sats = x.get("address"), x.get("sats")
        if a is not None and not (isinstance(a, str) and 0 < len(a) <= 100):
            raise _invalid("reason.bitcoin-address-not-text")
        if sats is None and (not inputs or a is not None):
            # An output always says its amount; an input that names its address does too.
            raise _invalid("reason.bitcoin-amount-missing")
        if sats is not None:
            _int(sats, 0, MAX_SATS, "reason.bitcoin-amount")
        out.append((norm(a) if a is not None else None, sats))
    return out


@dataclass
class Read:
    """One transaction as Courier answered it."""

    height: int | None
    time: int | None
    inputs: list[tuple[str | None, int | None]]
    outputs: list[tuple[str | None, int | None]]
    fee: int | None

    def names(self) -> set[str]:
        return {a for a, _ in self.inputs + self.outputs if a is not None}

    def merged(self, later: Read) -> Read:
        """The same transaction read again: what one read knew and the other did not is
        kept; what they disagree on fails the answer."""

        def side(a: list, b: list) -> list:
            if len(a) != len(b):
                raise _invalid("reason.bitcoin-read-twice")
            out = []
            for (x_addr, x_sats), (y_addr, y_sats) in zip(a, b, strict=True):
                if None not in (x_addr, y_addr) and x_addr != y_addr:
                    raise _invalid("reason.bitcoin-read-twice")
                if None not in (x_sats, y_sats) and x_sats != y_sats:
                    raise _invalid("reason.bitcoin-read-twice")
                out.append((x_addr or y_addr, x_sats if x_sats is not None else y_sats))
            return out

        fee = later.fee if later.fee is not None else self.fee
        # The later read's place in the chain: a block that came since, or a reorganization.
        return Read(
            later.height,
            later.time,
            side(self.inputs, later.inputs),
            side(self.outputs, later.outputs),
            fee,
        )


def check(answer: dict, asked: list[str]) -> tuple[int, dict[str, Read], set[str]]:
    """Courier's answer to one batch, checked field by field (S19.7.2): the chain's height,
    each transaction by its txid, and the addresses asked that it found used."""
    if not isinstance(answer, dict):
        raise _invalid("reason.bitcoin-not-object")
    height = _int(answer.get("height"), 0, 10**8, "reason.bitcoin-height")
    by_address, txs = answer.get("addresses"), answer.get("transactions")
    if not isinstance(by_address, dict) or not isinstance(txs, dict):
        raise _invalid("reason.bitcoin-unlisted")
    wanted = {norm(a) for a in asked}
    latest = clock.now().timestamp() + 2 * 3600
    out: dict[str, Read] = {}
    for txid, t in txs.items():
        if not isinstance(txid, str) or not TXID.fullmatch(txid) or not isinstance(t, dict):
            raise _invalid("reason.bitcoin-txid")
        h, when = t.get("height"), t.get("time")
        if h is not None:
            h = _int(h, 0, height, "reason.bitcoin-block-past")
        if when is not None:
            when = _int(when, GENESIS, int(latest), "reason.bitcoin-block-time")
        fee = t.get("fee")
        if fee is not None:
            fee = _int(fee, 0, MAX_SATS, "reason.bitcoin-fee")
        out[txid] = Read(
            h,
            when,
            _side(t.get("inputs"), "inputs", True),
            _side(t.get("outputs"), "outputs", False),
            fee,
        )
    listed: set[str] = set()
    used: set[str] = set()
    for a, ids in by_address.items():
        if not isinstance(a, str) or norm(a) not in wanted:
            raise _invalid("reason.bitcoin-address-unasked")
        if not isinstance(ids, list):
            raise _invalid("reason.bitcoin-address-txs")
        for txid in ids:
            if txid not in out or norm(a) not in out[txid].names():
                raise _invalid("reason.bitcoin-tx-untouched")
            listed.add(txid)
            used.add(norm(a))
    if set(out) - listed:
        raise _invalid("reason.bitcoin-tx-unlisted")
    return height, out, used


def effects(txs: dict[str, Read], tip: int, mine: set[str]) -> list[Tx]:
    """Each transaction's effect on the wallet whose addresses are `mine`."""
    mine = {norm(a) for a in mine}
    out = []
    for txid, r in txs.items():
        ours_in = [s for a, s in r.inputs if a in mine]
        ours_out = [s for a, s in r.outputs if a in mine]
        if not ours_in and not ours_out:
            continue
        t = Tx(
            txid,
            dt.datetime.fromtimestamp(r.time, dt.UTC)
            if r.height is not None and r.time is not None
            else None,
        )
        t.net = sum(ours_out) - sum(ours_in)
        t.addresses = r.names() & mine
        if r.height is not None:
            t.confirmations = tip - r.height + 1
        if t.net < 0:
            fee = r.fee
            if fee is None and all(s is not None for _, s in r.inputs):
                fee = max(0, sum(s for _, s in r.inputs) - sum(s for _, s in r.outputs))
            t.fee = fee or 0
        out.append(t)
    return out


# ---------- through Courier


class CourierSource:
    """Settings › Bitcoin's source, read through the paired Courier: each address sent once per
    sync, in batches, its answers merged, so the gap limit's next round asks only for the
    addresses it derived (S1.6.1.2)."""

    def __init__(self, server, cfg: Config, wallet: str | None = None) -> None:
        self.server, self.cfg, self.wallet = server, cfg, wallet
        self.sent: set[str] = set()
        self.txs: dict[str, Read] = {}
        self.tip = 0

    def _call(self, body: dict, read_seconds: float | None = None) -> dict:
        from ..courier import client, manage
        from ..courier.client import CourierError

        with self.server.db.read(unscoped="bitcoin: Courier's address") as s:
            row = manage.paired(s)
            if row is None or row.confirmedAt is None:
                raise WaitsForCourier()
            peer = manage.peer(s, row)
        try:
            out, _ = client.call(self.server, peer, "bitcoin", body, read_seconds=read_seconds)
        except CourierError as e:
            raise _refused(e) from None
        return out

    def test(self) -> Said:
        """Settings › Bitcoin's **Test**: the chain's height, and an Electrum server's
        certificate (S1.6.2.4, S1.6.2.5), in the table's words (S17.3.11)."""
        out = self._call({"source": self.cfg.body(self.wallet), "test": True})
        if not isinstance(out, dict):
            raise _invalid("reason.bitcoin-not-object")
        height = _int(out.get("height"), 0, 10**8, "reason.bitcoin-height")
        kind = {"electrum": "electrum", "esplora": "esplora", "bitcoinNode": "node"}
        values = {"server": kind.get(self.cfg.kind, "stub"), "height": height, "named": "no",
                  "name": "", "certificate": "none", "sha": ""}  # fmt: skip
        if self.cfg.kind == "electrum":
            name = out.get("server")
            if isinstance(name, str) and name.isprintable() and name[:100]:
                values |= {"named": "yes", "name": name[:100]}  # as it names itself
            seen = out.get("certificate")
            if self.cfg.tls and isinstance(seen, str) and FINGERPRINT.fullmatch(seen):
                trusted = seen == (self.cfg.certSha256 or "").lower()
                values |= {"certificate": "trusted" if trusted else "untrusted", "sha": seen}
        return Said("state.bitcoin-answered", values)

    def history(self, addresses: list[str]) -> list[Tx]:
        """The transactions of a wallet whose addresses are these: those not yet sent are
        sent, a batch at a time, and every answer so far is the history."""
        new = [a for a in dict.fromkeys(addresses) if a not in self.sent]
        for i in range(0, len(new), BATCH):
            batch = new[i : i + BATCH]
            body = {"source": self.cfg.body(self.wallet), "addresses": batch}
            wait = NODE_READ_SECONDS if self.cfg.kind == "bitcoinNode" else None
            height, txs, _ = check(self._call(body, wait), batch)
            self.tip = max(self.tip, height)
            for txid, r in txs.items():
                self.txs[txid] = self.txs[txid].merged(r) if txid in self.txs else r
            self.sent.update(batch)
        return effects(self.txs, self.tip, set(addresses))


# Courier's refusals of a read, one problem each (courier/protocol.md §7): an Electrum server
# presenting a certificate other than the one confirmed, or none confirmed yet; the node's
# password not held, or held for another host; and the source's own failure, what it answered
# or did not, and the guard's refusal of where it is (Courier's `bitcoin.SOURCE_FAILED`, which a
# test holds this to).
CERTIFICATE_CHANGED = ("certificate-untrusted", "certificate-unconfirmed")
NEEDS_PASSWORD = ("node-password-unset", "node-password-elsewhere")
SOURCE_FAILED = frozenset({
    "bitcoin-unread", "bitcoin-batch-too-many", "source-address-too-many", "source-silent",
    "source-limited", "bitcoin-source-http-refused", "node-silent", "electrum-closed",
    "electrum-not-asked",
    "electrum-request-other", "electrum-refused", "electrum-stopped", "electrum-too-large",
    "electrum-unread", "rpc-not-imported", "rpc-not-mainnet", "rpc-refused",
    "rpc-sign-in-refused", "rpc-silent", "rpc-http-refused", "rpc-unread", "rpc-wallet-too-many",
    "host-not-the-jobs", "host-is-ipv6", "host-no-ipv4", "host-refused", "scheme-refused",
    "encoding-refused", "answer-too-large",
})  # fmt: skip


def _refused(e) -> SourceError:
    """Courier's refusal of a read, or its not answering, in the wallet's words: naming Courier
    when it is Courier that could not be reached (S19.8)."""
    detail = getattr(e, "detail", None) or {}
    if e.code in CERTIFICATE_CHANGED:
        seen = detail.get("certificate")
        seen = seen if isinstance(seen, str) and FINGERPRINT.fullmatch(seen) else ""
        if e.message[:300]:
            return CertificateChanged(seen, "entry.words", words=e.message[:300])
        return CertificateChanged(seen)
    if e.code in SOURCE_FAILED:
        if e.message[:300]:
            return SourceError("entry.words", words=e.message[:300])
        return SourceError("state.bitcoin-no-answer")
    if e.code in NEEDS_PASSWORD:
        return SourceError("state.bitcoin-password-unset")
    if e.code == "locked":
        return SourceError("state.bitcoin-courier-locked")
    if e.code in ("unreachable", "certificate-mismatch", "answer-unsigned", "answer-invalid"):
        return SourceError("state.bitcoin-courier-unreached", why=[entry_of(e)])
    return SourceError("state.bitcoin-courier-refused", code=e.code, why=[entry_of(e)])
