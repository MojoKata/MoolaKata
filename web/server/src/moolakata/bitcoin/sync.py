"""Keeping wallets current (requirements S1.6.2): every hour, and when asked, each wallet's
addresses are read from the explorer or node through MoolaKata Courier (S19.7.2); the addresses
found used extend the derivation to keep the gap limit, and only those derived since are sent
next; and each transaction with 6 confirmations is recorded once (by its txid) as bitcoin
received (a transfer in, its basis to be entered) or sent (a transfer out, with its network fee
as a sale of its own). A recorded one that leaves the chain is marked, never deleted. Nothing is
sent but the addresses: the descriptors and extended public keys never leave the server. With
no Courier paired, no wallet is read (S19.10.3)."""

import datetime as dt
import logging
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import false, select

from .. import clock, ids, settings, user_zones
from ..store.entities.accounts import (
    Account,
    Instrument,
    Transaction,
    TransactionWalletKey,
    WalletAddress,
    WalletKey,
)
from ..store.entities.prices import Price
from ..store.repos import ledger as repo
from ..store.sortings import ordered
from . import sources, wallet
from .sources import SAT, Config, SourceError

log = logging.getLogger("moolakata.bitcoin")
ROUNDS = 10  # derivation rounds a sync extends the gap by, at most


def config(s) -> Config:
    get = lambda k: settings.get(s, k)  # noqa: E731
    return Config(
        kind=get("bitcoinSource"),
        esploraUrl=get("bitcoinEsploraUrl") or sources.DEFAULT_ESPLORA,
        host=get("bitcoinNodeHost"),
        port=get("bitcoinNodePort"),
        tls=get("bitcoinNodeTls"),
        rpcUser=get("bitcoinRpcUser"),
        certSha256=get("bitcoinNodeCert"),
    )


def chosen(s) -> bool:
    """Whether wallets may be read: no wallet is read until an admin saves Settings › Bitcoin,
    so nothing is asked of a public explorer before then (S16.7, R3.5). Dev mode's stub
    source too waits for it; a seeded dev server saves the stub (S17.7)."""
    return settings.saved(s, "bitcoinSource")


def courier_ready(s) -> bool:
    """Whether a Courier is paired and confirmed, which every read goes through (S19.7.2): read
    as the server, as a wallet's owner asks it too, who sees no Courier."""
    from ..store import scoping
    from ..store.entities.courier import Courier

    ready = select(Courier.id).where(
        Courier.deleted == false(), Courier.state == "paired", Courier.confirmedAt.is_not(None)
    )
    return s.scalar(scoping.unscoped(ready.limit(1), "whether Courier reads wallets")) is not None


def source(server, s, account_id: str | None = None):
    """Settings › Bitcoin's source, read through Courier; for a Bitcoin node, the account's
    own wallet on it. The stub is dev mode's (`--stubs`), which Courier answers from its canned
    chain (S17.7)."""
    cfg = config(s)
    if cfg.kind == "stub" and not server.config.stubs:
        raise SourceError("state.bitcoin-stub")
    name = s.get(Account, account_id).bitcoinNodeWallet if account_id else None
    return sources.CourierSource(server, cfg, name)


def hosts(s) -> tuple[list[str], list[str]]:
    """The explorer's or node's host, which Courier reaches once Settings › Bitcoin is saved
    (S19.9)."""
    return config(s).hosts() if chosen(s) else ([], [])


def _scan(src, account_id: str, s) -> tuple[list[sources.Tx], set[str]]:
    node = config(s).kind == "bitcoinNode"
    if node and s.get(Account, account_id).bitcoinNodeWallet is None:
        return [], set()  # never given keys: nothing for the node to watch
    rows = wallet.addresses_of(s, account_id)
    txs = src.history([r.address for r in rows])
    return txs, {a for t in txs for a in t.addresses}


class Recorded(NamedTuple):
    """What a read recorded, and what it left out as dated after the wallet closed (S1.2)."""

    made: int
    afterClosing: int


def sync_account(server, account_id: str) -> Recorded:
    """Read one wallet now; returns what it recorded. Raises SourceError."""
    with server.db.read(unscoped="bitcoin.sync: sync account") as s:
        if not chosen(s):
            raise SourceError("reason.bitcoin-unset")
        if not courier_ready(s):
            raise sources.WaitsForCourier()
        src = source(server, s, account_id)
    txs: dict[str, sources.Tx] = {}
    for _ in range(ROUNDS):
        with server.db.read(unscoped="bitcoin.sync: sync account") as s:
            found, used = _scan(src, account_id, s)
        txs.update({t.txid: t for t in found})
        with server.db.tx(unscoped="bitcoin.sync: sync account") as s:
            now = clock.now()
            counts: dict[str, int] = {}
            for t in txs.values():
                for a in t.addresses:
                    counts[a] = counts.get(a, 0) + 1
            for r in s.scalars(
                ordered(
                    select(WalletAddress).where(WalletAddress.accountId == account_id), "default"
                )
            ):
                r.used = r.used or r.address in used
                r.txCount = counts.get(r.address, 0)
                r.checkedAt = now
            s.flush()
            added = sum(wallet.extend(s, k) for k in wallet.keys_of(s, account_id))
        if not added:
            break
    with server.db.tx(unscoped="bitcoin.sync: sync account") as s:
        made = record(s, account_id, list(txs.values()))
        link_keys(s, account_id, list(txs.values()))
        mark_gone(s, account_id, list(txs.values()))
        a = s.get(Account, account_id)
        from ..bitcoin import transfers as btcmatch

        btcmatch.propose(s, a.ownerId)
        unpriced = (
            made.made
            and not s.scalars(
                select(Price.instrumentId)
                .join(Instrument, Instrument.id == Price.instrumentId)
                .where(Instrument.symbol == "BTC", Instrument.instrumentClass == "crypto")
            ).first()
        )
    if unpriced:
        server.tasks.run_now("prices")  # the first coins held: their price history (S4.4)
    return made


CONFIRMATIONS = 6  # recorded once this deep, about an hour (S1.6.2.6)


def _price(s, btc_id: str, day: dt.date, owner: str) -> Decimal | None:
    """Bitcoin's price on the day itself for its owner: an older one isn't that day's market
    value, so a fee waits for its own (S8.19)."""
    from .. import valuation

    p = valuation.prices(s, [btc_id], day, owner=owner).get(btc_id)
    return p.price if p is not None and p.asOf == day else None


def _fee(s, a, btc, out: Transaction, fee_sats: int, txid: str) -> None:
    """A network fee paid in bitcoin disposes of its sats (S8.19): a sale of them at the day's
    price, taken from the lots like any sale, beside a fee of the same amount, so the cash is
    unchanged. Without that day's price, both wait at 0 for a sync once it has one."""
    qty = Decimal(fee_sats) / SAT
    price = _price(s, btc.id, out.date, a.ownerId)
    value = (qty * price).quantize(Decimal("0.01")) if price is not None else Decimal(0)
    for fit, kind, amount, payee in (
        (f"btcfee:{txid}", "sell", value, "Network fee: its sats sold"),
        (f"btcfeecash:{txid}", "fee", -value, "Bitcoin network fee"),
    ):
        s.add(
            Transaction(
                id=ids.new_id("Txn"),
                accountId=a.id,
                createdById=ids.SYSTEM,  # the wallet's sync (S10.1.10)
                date=out.date,
                kind=kind,
                amount=amount,
                payee=payee,
                instrumentId=btc.id if kind == "sell" else None,
                quantity=qty if kind == "sell" else None,
                price=price if kind == "sell" else None,
                lotMethod=a.lotMethod if kind == "sell" else None,
                optionTransactionId=out.id,
                fitId=fit,
            )
        )


def revalue_fees(s, account_id: str) -> None:
    """Fees recorded before bitcoin had their day's price, valued now that it has one."""
    rows = s.scalars(
        ordered(
            select(Transaction).where(
                Transaction.accountId == account_id,
                Transaction.fitId.like("btcfee:%"),
                Transaction.amount == 0,
                Transaction.deleted == false(),
            ),
            "oldest first",
        )
    ).all()
    for t in rows:
        price = _price(s, t.instrumentId, t.date, s.get(Account, account_id).ownerId)
        if price is None:
            continue
        value = (t.quantity * price).quantize(Decimal("0.01"))
        t.amount, t.price = value, price
        # Its own wallet's cash: two of the owner's wallets may spend in one transaction. Every
        # fee's sale is made beside its cash (`_fee`), and records are never removed.
        cash = s.scalars(
            select(Transaction).where(
                Transaction.accountId == account_id,
                Transaction.fitId == "btcfeecash:" + t.fitId[7:],
            )
        ).one()
        cash.amount = -value


def record(s, account_id: str, txs: list[sources.Tx]) -> Recorded:
    """Each transaction of the read deep enough recorded once, by its txid (S1.6.2.6), dated by
    its moment in the time zone in effect for its owner then (S1.6.2.6.1); a moment kept for
    those recorded without one, and fees valued that waited. One dated after the wallet closed
    is left out and counted: a closed account has no money moving after then (S1.2)."""
    a = s.get(Account, account_id)
    have = set(
        s.scalars(
            select(Transaction.fitId).where(
                Transaction.accountId == account_id, Transaction.fitId.like("btc:%")
            )
        )
    )
    zones = user_zones.Bitcoin(s, a.ownerId)
    btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
    made = late = 0
    for t in sorted(txs, key=lambda x: x.confirmedAt or dt.datetime.max.replace(tzinfo=dt.UTC)):
        if t.confirmedAt is None or not t.net or f"btc:{t.txid}" in have:
            continue
        if t.confirmations is None or t.confirmations < CONFIRMATIONS:
            continue  # waits until a read says it is deep enough (R3.11)
        if repo.after_closing(a, zones.day(t.confirmedAt)):
            late += 1
            continue
        sent = t.net < 0
        # Sent: what left for others; the fee is a sale of its own (S8.19). In a transaction
        # others put inputs into too (a coinjoin), the wallet's share of the fee is at most
        # what it put in net, never the whole transaction's (S1.6.2.6).
        fee = min(t.fee, -t.net) if sent else 0
        sats = abs(t.net) - fee
        share = " (this wallet's share)" if fee < t.fee else ""
        row = Transaction(
            id=ids.new_id("Txn"),
            accountId=a.id,
            createdById=ids.SYSTEM,  # the wallet's sync (S10.1.10)
            date=zones.day(t.confirmedAt),
            kind="transfer-out" if sent else "transfer-in",
            amount=Decimal(0),
            payee=("Sent bitcoin" if sats else "Network fee") if sent else "Received bitcoin",
            memo=f"txid {t.txid}" + (f" · network fee {fee:,} sats{share}" if fee else ""),
            instrumentId=btc.id,
            quantity=Decimal(sats) / SAT,
            lotMethod=a.lotMethod if sent else None,
            fitId=f"btc:{t.txid}",
            confirmedAt=t.confirmedAt,
        )
        s.add(row)
        s.flush()
        if fee:
            _fee(s, a, btc, row, fee, t.txid)
        made += 1
    s.flush()
    _keep_moments(s, account_id, txs)
    revalue_fees(s, account_id)
    return Recorded(made, late)


def _keep_moments(s, account_id: str, txs: list[sources.Tx]) -> None:
    """A transaction recorded without its moment is given it by the next read that has it: its
    date stays, as a correction of a time zone dates again only what has one (S1.6.2.6.1)."""
    moments = {f"btc:{t.txid}": t.confirmedAt for t in txs if t.confirmedAt is not None}
    for r in s.scalars(
        ordered(
            select(Transaction).where(
                Transaction.accountId == account_id,
                Transaction.fitId.in_(moments),
                Transaction.confirmedAt.is_(None),
            ),
            "oldest first",
        )
    ):
        r.confirmedAt = moments[r.fitId]
    s.flush()


def link_keys(s, account_id: str, txs: list[sources.Tx]) -> None:
    """Each recorded transaction of the read linked to the keys whose addresses it touched:
    when it is recorded, and when a key added since sees it too."""
    key_of = {r.address: r.keyId for r in wallet.addresses_of(s, account_id)}
    by_fit = {f"btc:{t.txid}": t for t in txs}
    rows = s.execute(
        ordered(
            select(Transaction.id, Transaction.fitId).where(
                Transaction.accountId == account_id, Transaction.fitId.in_(by_fit)
            ),
            "oldest first",
            model=Transaction,
        )
    ).all()
    have = set(
        s.execute(
            ordered(
                select(TransactionWalletKey.transactionId, TransactionWalletKey.walletKeyId).where(
                    TransactionWalletKey.transactionId.in_([r.id for r in rows])
                ),
                "default",
                model=TransactionWalletKey,
            )
        ).all()
    )
    for txn_id, fit in rows:
        for key_id in sorted({key_of[a] for a in by_fit[fit].addresses if a in key_of}):
            if (txn_id, key_id) not in have:
                s.add(TransactionWalletKey(transactionId=txn_id, walletKeyId=key_id))
    s.flush()


def mark_gone(s, account_id: str, txs: list[sources.Tx]) -> None:
    """A recorded transaction the explorer or node no longer has, after a whole history was
    read, is marked *no longer on the chain* once two reads in a row miss it, never deleted
    (S1.6.2.7); one back on it is unmarked, and one its owner kept stays kept. Only one that
    a key still in the wallet brought is judged: a key taken out stops its addresses being
    read, which is no sign of the chain (S1.6.1.3); one typed in again is read again.
    One with no key at all is judged, so a link missed never hides one the chain dropped."""
    seen = {f"btc:{t.txid}" for t in txs}
    # By the key as entered: one taken out and typed in again is read again.
    live = {k.value for k in wallet.keys_of(s, account_id)}
    # No mutant differs: SQLite's LIKE ignores case, and every fitId is lower case.
    read = Transaction.fitId.like("btc:%")  # pragma: no mutate
    recorded = list(
        s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.accountId == account_id, read, Transaction.deleted == false()
                ),
                "oldest first",
            )
        )
    )
    # No mutant differs: limiting the links to these only spares reading other accounts'.
    these = TransactionWalletKey.transactionId.in_([r.id for r in recorded])  # pragma: no mutate
    keys: dict[str, set[str]] = {}
    for txn_id, value in s.execute(
        ordered(
            select(TransactionWalletKey.transactionId, WalletKey.value)
            .join(WalletKey)
            .where(these & (TransactionWalletKey.deleted == false())),
            "default",
            model=TransactionWalletKey,
        )
    ):
        keys.setdefault(txn_id, set()).add(value)
    now = clock.now()
    for r in recorded:
        if r.fitId in seen:
            r.offChainAt = r.offChainMissedAt = None
        elif r.offChainKeptAt is not None or r.offChainAt is not None:
            continue
        elif r.id in keys and not keys[r.id] & live:
            # No longer read: a miss counted before its key went is no miss of the chain's.
            r.offChainMissedAt = None
        elif r.offChainMissedAt is None:
            r.offChainMissedAt = now  # one miss: a node catching up, or a reorganization
        else:
            r.offChainAt = now


def sync_all(server, ctx=None) -> str | None:
    """Every wallet, for the hourly task; returns the first error, if any. Nothing until
    Settings › Bitcoin is saved and a Courier is paired."""
    with server.db.read(unscoped="bitcoin.sync: sync all") as s:
        # With no Courier, wallets wait for one, which is no failure to alert on (S19.10.3).
        if not chosen(s) or not courier_ready(s):
            return None
        wallets = list(
            s.scalars(
                ordered(
                    select(Account.id).where(
                        Account.type == "crypto-wallet",
                        Account.deleted == false(),
                        Account.closedOn.is_(None),
                    ),
                    "default",
                    model=Account,
                )
            )
        )
    # The first wallet's failure, by its code and values (S17.3.11).
    error: tuple[str, dict] | None = None
    for account_id in wallets:
        if ctx is not None and ctx.stop.is_set():
            break
        try:
            sync_account(server, account_id)
        except sources.CertificateChanged as e:
            # Kept for an admin to confirm, and alerted (S1.6.2.4).
            with server.db.tx(unscoped="bitcoin.sync: sync all") as s:
                settings.put(s, "bitcoinNodeCertOffered", e.sha256, ids.SYSTEM)
            error = error or (e.code, e.values)
            log.warning("bitcoin: %s", e)
        except SourceError as e:
            error = error or (e.code, e.values)
            log.warning("bitcoin: %s", e)
        except Exception:
            # One wallet's failure is its own: the others are still read.
            log.exception("bitcoin: reading wallet %s failed", account_id)
            error = error or ("reason.bitcoin-wallet-unread", {})
    if error:
        raise SourceError(error[0], **error[1])
    return None
