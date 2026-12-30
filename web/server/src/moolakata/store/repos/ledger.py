"""Loading an account's ledger, the shipped categories, instruments, and applying an import
(requirements S1.3, S1.7, S2)."""

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import false, func, select
from sqlalchemy.orm import Session

from ... import activity, ids, money
from ...importers.parsed import ParsedFile, ReadError
from ...ledger import balances, lots, transfers
from ...ledger import types as atypes
from ...ledger.categories import DEFAULTS
from ...money import CENT
from .. import scoping
from ..db import live, read_once
from ..entities.accounts import (
    Account,
    Anchor,
    Category,
    Holding,
    HoldingCheck,
    Import,
    ImportLeftOut,
    Instrument,
    Lot,
    LotPick,
    Transaction,
    WashSale,
)
from ..sortings import ordered
from ..tables import accounts as t


@dataclass
class Ledger:
    """Everything an account's figures are worked out from."""

    account: Account
    transactions: list[Transaction]
    lots: list[Lot]
    picks: list[LotPick]
    snapshots: list[Holding]
    anchors: list[Anchor]
    imports: list[Import]
    washes: list = field(default_factory=list)  # wash sales touching its trades (S3.8)
    # The instruments average cost can apply to, funds and coins (S2.3): a share in an
    # account set to average cost goes first in.
    averaged: frozenset = frozenset()
    # Each wash sale's loss sale, by id: its day and making, so its replacement settles right
    # after it.
    sale_at: dict = field(default_factory=dict)
    # A transfer in paired with a transfer out of another account: the lots that one took, by
    # the transfer in's id, carried whole.
    carried_in: dict = field(default_factory=dict)

    def opening(self) -> balances.Opening:
        return balances.opening(self.account, self.transactions, self.anchors)

    def balance(self, day: dt.date | None = None) -> Decimal:
        day = day or dt.date.max
        return balances.balance_on(day, self.opening(), self.transactions)

    def replay(self, day: dt.date | None = None) -> lots.Replay:
        """The account's lots replayed; with a day, as they stood at its end: the
        trades, lots and snapshots up to it, the wash sales whose loss sale had happened."""
        if day is None:
            return lots.replay(
                self.transactions,
                self.lots,
                self.picks,
                self.snapshots,
                self.washes,
                basis_added=lots.adds_basis(self.account.type),
                averaged=self.averaged,
                sale_at=self.sale_at,
                carried_in=self.carried_in,
            )
        txns = [t for t in self.transactions if t.date <= day]
        used = {t.id for t in txns}
        return lots.replay(
            txns,
            [x for x in self.lots if x.transactionId in used],
            [p for p in self.picks if p.saleId in used],
            [h for h in self.snapshots if h.asOf <= day],
            [w for w in self.washes if self.sale_at[w.saleId][0] <= day],
            # Kept by snapshots or not, as the whole account is.
            by_snapshots=lots.kept_by_snapshots(self.transactions),
            basis_added=lots.adds_basis(self.account.type),
            averaged=self.averaged,
            sale_at=self.sale_at,
            carried_in=self.carried_in,
        )


def load(s: Session, account: Account, raw: bool = False, _depth: int = 0) -> Ledger:
    """The account's ledger; raw leaves out the wash sales, for working them out. A read
    loads each once (a request over many accounts reads one several times)."""
    kept = read_once(s, "ledgers")
    key = (account.id, raw, _depth)
    if kept is not None and key in kept:
        return kept[key]
    ledger = _load(s, account, raw, _depth)
    if kept is not None:
        kept[key] = ledger
    return ledger


def _load(s: Session, account: Account, raw: bool, _depth: int) -> Ledger:
    aid = account.id
    txns = s.scalars(
        ordered(
            select(Transaction).where(Transaction.accountId == aid, Transaction.deleted == false()),
            "oldest first",
        )
    ).all()
    if account.deletedAt is None:
        lot_rows = s.scalars(live(Lot, t.Lot).where(Lot.accountId == aid)).all()
    else:
        # A deleted account's ledger as it stood when it was deleted (how long its documents
        # are kept, schema.md §6.2): the lots deleted with it, of the transactions it kept.
        kept = {x.id for x in txns}
        lot_rows = [
            x
            for x in s.scalars(
                ordered(select(Lot).where(Lot.accountId == aid, Lot.deleted == false()), "default")
            )
            if x.transactionId in kept
        ]
    # A pick is its sale's: the lot it names may be one carried in from another account
    # (S2.3, S1.7.1).
    sale_ids = [x.id for x in txns if x.kind in lots.DISPOSALS]
    picks = (
        s.scalars(
            ordered(
                select(LotPick).where(LotPick.saleId.in_(sale_ids), LotPick.deleted == false()),
                "default",
            )
        ).all()
        if sale_ids
        else []
    )
    snaps = s.scalars(
        ordered(
            select(Holding).where(Holding.accountId == aid, Holding.deleted == false()), "default"
        )
    ).all()
    anchors = s.scalars(
        ordered(select(Anchor).where(Anchor.accountId == aid, Anchor.deleted == false()), "default")
    ).all()
    imports = s.scalars(
        ordered(
            select(Import).where(Import.accountId == aid, Import.deleted == false()), "oldest first"
        )
    ).all()
    ids_ = [x.id for x in txns]
    washes = (
        s.scalars(
            ordered(
                select(WashSale).where(
                    (WashSale.saleId.in_(ids_)) | (WashSale.replacementId.in_(ids_))
                ),
                "default",
            )
        ).all()
        if ids_ and not raw
        else []
    )
    sale_at: dict = {}
    if washes:
        wanted = list({w.saleId for w in washes})
        sale_at = {
            i: (d, c)
            for i, d, c in s.execute(
                ordered(
                    select(Transaction.id, Transaction.date, Transaction.createdAt).where(
                        Transaction.id.in_(wanted)
                    ),
                    "oldest first",
                    model=Transaction,
                )
            )
        }
    averaged: frozenset = frozenset()
    if account.lotMethod == "average" or any(x.lotMethod == "average" for x in txns):
        held = {x.instrumentId for x in txns if x.instrumentId}
        averaged = frozenset(
            s.scalars(
                select(Instrument.id).where(
                    Instrument.id.in_(held), Instrument.instrumentClass.in_(lots.AVERAGED)
                )
            )
        )
    return Ledger(
        account,
        list(txns),
        list(lot_rows),
        list(picks),
        list(snaps),
        list(anchors),
        list(imports),
        list(washes),
        averaged,
        sale_at,
        _carried_in(s, account, txns, raw, _depth),
    )


def _carried_in(s: Session, account: Account, txns, raw: bool, depth: int) -> dict:
    """For each transfer in paired with a transfer out of the same instrument in another
    account, the lots that one took, worked out by replaying its account: days held,
    basis and wash-sale adjustments go with the shares, as bitcoin's pairs and corporate
    actions carry them. Chains of pairs are followed a few accounts deep. Raw stops at the
    household's edge: an account outside it keeps the wash sales its own household's were
    worked out with (S3.8.4)."""
    ins = {t.transferId: t for t in txns if t.kind == "transfer-in" and t.transferId}
    if not ins:
        return {}
    # How many accounts deep a chain of pairs is followed is a limit chosen here, against a
    # cycle, which no requirement names.
    if depth > 4:  # pragma: no mutate
        return {}
    deeper = depth + 1  # pragma: no mutate
    outs = s.scalars(
        ordered(
            select(Transaction).where(
                Transaction.id.in_(list(ins)),
                Transaction.deleted == false(),
                Transaction.kind == "transfer-out",
            ),
            "oldest first",
        )
    ).all()
    out: dict = {}
    by_account: dict[str, list] = {}
    for o in outs:
        if o.instrumentId == ins[o.id].instrumentId and o.accountId != ins[o.id].accountId:
            by_account.setdefault(o.accountId, []).append(o)
    household: list[str] | None = None
    for account_id, pairs in by_account.items():
        src = s.get(Account, account_id)
        if src is None or src.deleted:
            continue
        src_raw = raw
        if raw and src.ownerId != account.ownerId:
            from ... import washes  # washes reads ledgers through this module

            if household is None:
                household = washes.household(s, account.ownerId)
            src_raw = src.ownerId in household
        moved = load(s, src, src_raw, deeper).replay().moved
        for o in pairs:
            if o.id in moved:
                out[ins[o.id].id] = moved[o.id]
    return out


# ---------- categories ----------


def ensure_categories(s: Session) -> None:
    """Add any shipped category this database lacks, found by its key."""
    have = {
        c.builtIn: c
        for c in s.scalars(
            ordered(select(Category).where(Category.builtIn.is_not(None)), "default")
        )
    }
    for key, name, kind, tag, children in DEFAULTS:
        parent = have.get(key)
        if parent is None:
            parent = Category(
                id=ids.new_id("Cat"),
                name=name,
                kind=kind,
                taxTag=tag,
                builtIn=key,
                createdById=ids.SYSTEM,  # shipped (S10.1.10)
            )
            s.add(parent)
        for ckey, cname, ctag, *ckind in children:
            if ckey not in have:
                s.add(
                    Category(
                        id=ids.new_id("Cat"),
                        name=cname,
                        kind=ckind[0] if ckind else kind,
                        taxTag=ctag,
                        builtIn=ckey,
                        parentId=parent.id,
                        createdById=ids.SYSTEM,
                    )
                )
    s.flush()


# ---------- instruments ----------

# A US fund's symbol is five letters ending in X (FXAIX, VTSAX, SWVXX); any other ticker is a
# listed share, an ETF among them, which the price sources fetch the same way.
FUND_SYMBOL = re.compile(r"[A-Z]{4}X")
TICKER = re.compile(r"[A-Z][A-Z0-9]{0,4}(?:[.-][A-Z])?")


def class_by_symbol(symbol: str | None) -> str:
    """What a security named only by its symbol most likely is: a fund, a listed share, or
    not known."""
    s = (symbol or "").strip().upper()
    if FUND_SYMBOL.fullmatch(s):
        return "mutual-fund"
    return "equity" if TICKER.fullmatch(s) else "other"


def class_named(symbol: str, account_type: str) -> str:
    """The class of a security named by its symbol alone, typed or on a statement (S2.1): a
    coin in an exchange's or a wallet's account, else by the symbol's shape."""
    if atypes.GROUPS.get(account_type) == "crypto":
        return "crypto"
    return class_by_symbol(symbol)


def instrument(
    s: Session, symbol: str | None, name: str | None, cls: str, cusip: str | None = None
) -> Instrument:
    """The instrument with this CUSIP or symbol, made if MoolaKata doesn't know it yet. A
    symbol is looked for among the coins for a coin and among the rest otherwise: a coin and a
    listed share may share a ticker (S2.1)."""
    found = None
    if cusip:
        found = s.scalars(
            select(Instrument).where(Instrument.cusip == cusip, Instrument.deleted == false())
        ).first()
    # One known only by its CUSIP or name is kept under it as its symbol, and found by it.
    wanted = symbol or cusip or name
    if found is None and wanted:
        coin = Instrument.instrumentClass == "crypto"
        found = s.scalars(
            select(Instrument).where(
                Instrument.symbol == wanted.upper(),
                Instrument.deleted == false(),
                coin if cls == "crypto" else ~coin,
            )
        ).first()
    if found is not None:
        if cusip and not found.cusip:
            found.cusip = cusip
        if name and not found.name:
            found.name = name
        return found
    inst = Instrument(
        id=ids.new_id("Instr"),
        symbol=(symbol or cusip or name or "?").upper(),
        name=name,
        instrumentClass=cls,
        cusip=cusip,
    )
    s.add(inst)
    s.flush()
    return inst


# ---------- what a file or statement reports on a day ----------


def keep_anchor(
    s: Session,
    account_id: str,
    day: dt.date,
    balance: Decimal,
    source: str,
    import_id: str | None,
    created_by: str,
) -> None:
    """A balance a file or statement reports, kept once for its account, day and source: the
    same file again adds nothing, and a balance that differs replaces the one kept."""
    found = s.scalars(
        select(Anchor).where(
            Anchor.accountId == account_id,
            Anchor.date == day,
            Anchor.source == source,
            Anchor.deleted == false(),
        )
    ).first()
    if found is None:
        s.add(
            Anchor(
                id=ids.new_id("Anchr"),
                accountId=account_id,
                date=day,
                balance=balance,
                source=source,
                importId=import_id,
                createdById=created_by,
            )
        )
    elif found.balance != balance:
        found.balance = balance


def keep_position(
    s: Session,
    account_id: str,
    import_id: str | None,
    day: dt.date,
    instrument_id: str | None,
    label: str,
    *,
    check: bool,
    **figures,
) -> None:
    """A position a file or statement reports, kept once for its account, day and instrument
    (or its label, for one MoolaKata doesn't know): as a holdings check when `check`, and, for a
    known instrument, as the day's holding, which is the holdings of an account kept by
    snapshots and the statement price of an instrument no source prices (S1.3.2). The same file
    again adds nothing; figures that differ replace the ones kept."""
    if check:
        found = s.scalars(
            select(HoldingCheck).where(
                HoldingCheck.accountId == account_id,
                HoldingCheck.asOf == day,
                HoldingCheck.instrumentId == instrument_id
                if instrument_id
                else (HoldingCheck.instrumentId.is_(None) & (HoldingCheck.label == label)),
                HoldingCheck.deleted == false(),
            )
        ).first()
        if found is None:
            s.add(
                HoldingCheck(
                    id=ids.new_id("HdChk"),
                    accountId=account_id,
                    importId=import_id,
                    asOf=day,
                    instrumentId=instrument_id,
                    label=label,
                    **figures,
                )
            )
        else:
            for k, v in figures.items():
                setattr(found, k, v)
    quantity, value = figures.get("quantity"), figures.get("marketValue")
    if instrument_id is None or figures.get("cash") or not quantity:
        return
    held = s.scalars(
        select(Holding).where(
            Holding.accountId == account_id,
            Holding.instrumentId == instrument_id,
            Holding.asOf == day,
            Holding.deleted == false(),
        )
    ).first()
    if held is None:
        s.add(
            Holding(
                id=ids.new_id("Hold"),
                accountId=account_id,
                instrumentId=instrument_id,
                asOf=day,
                quantity=quantity,
                marketValue=value,
                importId=import_id,
            )
        )
    else:
        held.quantity, held.marketValue = quantity, value


# ---------- transfers (S1.7) ----------


def match_transfer(s: Session, txn: Transaction, owner_id: str) -> Transaction | None:
    """Link a transaction to its other half in another of the owner's accounts."""
    if txn.transferId or txn.amount == 0 or txn.instrumentId:
        return None
    lo, hi = transfers.window(txn)
    others = s.scalars(
        ordered(
            select(Transaction)
            .join(Account, Account.id == Transaction.accountId)
            .where(
                Account.ownerId == owner_id,
                Account.deleted == false(),
                Transaction.deleted == false(),
                Transaction.accountId != txn.accountId,
                Transaction.transferId.is_(None),
                Transaction.instrumentId.is_(None),
                Transaction.amount == -txn.amount,
                Transaction.date >= lo,
                Transaction.date <= hi,
            ),
            "oldest first",
        )
    ).all()
    other = transfers.best(txn, list(others))
    if other is not None:
        txn.transferId, other.transferId = other.id, txn.id
    return other


def unlink_transfer(s: Session, txn: Transaction) -> None:
    if txn.transferId:
        other = s.get(Transaction, txn.transferId)
        if other is not None and other.transferId == txn.id:
            other.transferId = None
        txn.transferId = None


# ---------- imports (S1.3.2) ----------


@dataclass
class Applied:
    importId: str
    added: int = 0
    matched: int = 0
    changed: int = 0
    transfers: int = 0
    categorized: int = 0  # set by the importer's rules (S2.7)
    coveredFrom: dt.date | None = None
    coveredTo: dt.date | None = None
    warnings: list[str] = field(default_factory=list)
    # A loan's rows left out, dated before it starts, kept on the import (S1.9.3).
    leftOut: list[dict] = field(default_factory=list)


def _option(s: Session, account: Account, sec, result) -> Instrument | None:
    """An option the file names by its OCC ticker, made a contract (S3.2). A root ending in a
    digit is an adjusted contract (S3.10.3): linked to the adjusted contract already here, or,
    when the account still holds the contract it adjusts, named in a warning to adjust it."""
    from ...options import adjust, contract, contract_of, shown, symbol

    for text in (sec.symbol, sec.name, sec.key):
        occ = adjust.parse_occ(text or "")
        if occ is not None:
            break
    else:
        return None
    root, expiry, right, strike = occ
    if not adjust.ADJUSTED_ROOT.match(root):
        inst, _ = contract(s, root, right, strike, expiry, sec.multiplier or 100)
        return inst
    name = symbol(root, expiry, right, strike)
    here = s.scalars(
        select(Instrument).where(Instrument.symbol == name, Instrument.deleted == false())
    ).first()
    if here is not None and contract_of(s, here.id) is not None:
        return here
    base = root.rstrip("0123456789")
    held = load(s, account).replay().positions()
    for iid in held:
        c = contract_of(s, iid)
        if c is None or c.right != right or c.expiry != expiry or (c.root or "") == root:
            continue
        under = s.get(Instrument, c.underlyingId)
        if under is not None and under.symbol == base:
            result.warnings.append(
                f"{shown(name)} looks like an adjustment of "
                f"{shown(s.get(Instrument, iid).symbol)}: "
                "adjust it on Positions › Strategies, from the OCC's memo, so its lots carry over"
            )
            break
    return None


def apply_import(
    s: Session, account: Account, user_id: str, parsed: ParsedFile, file_name: str, file_hash: str
) -> Applied:
    """Add what is new: rows are matched by the file's transaction id (an OFX FITID), or by
    date, amount and payee. A re-imported file adds nothing; an amount that changed between
    imports is updated and kept for the reconciliation's suspects (S1.11.3). The server's work
    on an account the importer may change, checked before: it matches the rows the owner
    deleted too, which no one's view holds (S1.3.2)."""
    with scoping.as_server(s, "an import into an account its importer may change") as srv:
        return _apply_import(
            srv, srv.get(Account, account.id), user_id, parsed, file_name, file_hash
        )


def _apply_import(
    s: Session, account: Account, user_id: str, parsed: ParsedFile, file_name: str, file_hash: str
) -> Applied:
    imp = Import(
        id=ids.new_id("Imprt"),
        accountId=account.id,
        userId=user_id,
        format=parsed.format,
        fileName=file_name[:200],
        fileHash=file_hash,
        coveredFrom=parsed.coveredFrom,
        coveredTo=parsed.coveredTo,
    )
    s.add(imp)
    s.flush()
    result = Applied(imp.id, coveredFrom=parsed.coveredFrom, coveredTo=parsed.coveredTo)
    instruments: dict[str, Instrument] = {}
    crypto = atypes.GROUPS.get(account.type) == "crypto"
    for key, sec in parsed.securities.items():
        found = _option(s, account, sec, result) if sec.instrumentClass == "option" else None
        # What an exchange's or a wallet's file trades is crypto, whatever the file calls it;
        # a CSV names a security by its symbol alone, so its shape says what it is.
        cls = "crypto" if crypto and sec.instrumentClass == "other" else sec.instrumentClass
        if cls == "other" and parsed.format == "csv":
            cls = class_by_symbol(sec.symbol)
        instruments[key] = found or instrument(s, sec.symbol, sec.name, cls, sec.cusip)

    # Deleted rows first, so a live row with the same identity is the one found.
    existing = s.scalars(
        ordered(select(Transaction).where(Transaction.accountId == account.id), "deleted first")
    ).all()
    # What is here already, by the file's id, and by date, amount and payee for the rows
    # without one; rows the owner deleted too, so a file never brings one back (S1.3.2). A
    # FITID a file repeats is another row, kept as its second (`id#2`), and both are duplicate
    # suspects (S1.11.5).
    by_fit = {x.fitId: x for x in existing if x.fitId}
    before = {x.fitId for x in existing if x.fitId and not x.deleted}
    seen: dict[str, int] = {}
    loose: dict[tuple, list[Transaction]] = {}
    for x in reversed(existing):
        if not x.fitId:
            loose.setdefault(_loose_key(x.date, x.amount, x.payeeRaw), []).append(x)
    # A transfer's half typed by hand (a loan payment recorded from this account, a move to
    # savings) is the row the bank's file brings later, under the bank's payee and its own
    # day: the same amount within S1.7's days.
    typed_halves = [x for x in existing if not x.fitId and not x.deleted and x.transferId]
    # A loan's payment or draw dated before it starts is left out and kept with why, as the
    # transaction save refuses it (S1.9.3); one an earlier import keeps already is that row.
    start = loan_start(s, account)
    kept_out = Counter(_left_key(x) for x in _keeping(s, account.id))

    # An option's end in the file is settled after the trades that opened it, and the stock
    # trade the broker reports with an assignment or exercise is the one settling makes.
    legs = _stock_legs(s, parsed.rows, instruments)
    held_back = {id(r) for r in legs.values()}
    ends: list = []
    added: list[Transaction] = []
    for row in parsed.rows:
        inst = instruments.get(row.security) if row.security else None
        if row.fitId:
            seen[row.fitId] = seen.get(row.fitId, 0) + 1
            if seen[row.fitId] > 1:
                row.fitId = f"{row.fitId}#{seen[row.fitId]}"
        found = by_fit.get(row.fitId) if row.fitId else None
        if found is None:
            # A row typed by hand or brought by a file without ids is the same row.
            bucket = loose.get(_loose_key(row.date, row.amount, row.payee))
            found = bucket.pop(0) if bucket else None
            if found is None:
                found = _typed_half(typed_halves, row)
            if found is not None and found in typed_halves:
                typed_halves.remove(found)
            if found is not None and row.fitId:
                found.fitId = row.fitId
        if found is not None and found.deleted:
            # Deleted by its owner: matched, and left deleted as it was.
            result.matched += 1
            continue
        if found is not None:
            # Compared in cents, as stored: a file's sub-cent digits change nothing.
            if money.to_cents(found.amount) != money.to_cents(row.amount):
                found.amountWas, found.amount = found.amount, row.amount
                result.changed += 1
            else:
                result.matched += 1
            if row.runningBalance is not None:
                found.runningBalance = row.runningBalance
            continue
        if account.closedOn is not None and row.date > account.closedOn:
            # A closed account has no money moving after the day it closed: a new line dated
            # later refuses the file, as the transaction save refuses it (S1.2, S1.3.2).
            raise ReadError(
                f"A line dated {row.date:%b %-d, %Y} cannot be after the day the account closed "
                f"({account.closedOn:%b %-d, %Y}): fix the file, or the day it closed."
            )
        if row.kind in OPTION_ENDS:
            ends.append(row)
            continue
        if id(row) in held_back:
            continue
        if start is not None and row.amount != 0 and row.date < start:
            out = left_out(imp, row, start)
            if kept_out[_left_key(out)]:
                kept_out[_left_key(out)] -= 1
                result.matched += 1
            else:
                s.add(out)
                result.leftOut.append(left_shown(out))
            continue
        added.append(_add_row(s, account, user_id, imp, row, inst))
    s.flush()
    _held_one_way(s, account, added)
    from ...options import shown

    for row in ends:
        leg = legs.get(id(row))
        if leg is not None and leg.fitId in before:
            # Its stock trade came in with an earlier file, so settling would make it twice.
            result.warnings.append(
                f"{shown(instruments[row.security].symbol)} on {row.date:%b %-d, %Y}: its stock "
                "trade was imported before. Delete that trade, then settle the option on Positions."
            )
            continue
        added += _settle(s, account, user_id, imp, row, instruments, leg, result)
    result.added = len(added)
    s.flush()
    # A whole-number split imported takes the account's open options with it (S3.10.1).
    # Of a file's rows, only a split carries a ratio (`parsed.from_json`).
    splits = [t for t in added if t.instrumentId and t.splitRatio]
    if splits:
        from ...options import adjust

        for t in splits:
            adjust.with_split(s, user_id, account, t)
        s.flush()

    # A balance the file reports: an OFX file's, or a statement's opening and closing.
    source = "statement" if parsed.format == "statement" else "ofx"
    for day, balance in parsed.balances:
        if day:
            keep_anchor(s, account.id, day, balance, source, imp.id, user_id)
    # The file's positions: the holdings of an account kept by snapshots, and otherwise a
    # holdings check on Reconcile, the lots changing only through transactions (S1.3.3.8.2).
    s.flush()
    checked = parsed.positions and not lots.kept_by_snapshots(
        s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.accountId == account.id, Transaction.deleted == false()
                ),
                "oldest first",
            )
        ).all(),
    )
    for pos in parsed.positions:
        inst = instruments.get(pos.security)
        if inst is None:
            result.warnings.append("a position names a security the file does not describe")
            continue
        keep_position(
            s,
            account.id,
            imp.id,
            pos.asOf,
            inst.id,
            inst.symbol[:200],
            check=bool(checked),
            quantity=pos.quantity,
            marketValue=pos.marketValue,
        )
    for txn in added:
        if match_transfer(s, txn, account.ownerId):
            result.transfers += 1
    # The importer's rules, on the new bank rows that aren't transfers (S2.7.3).
    from .rules import Rules

    rules = Rules(s, user_id)
    if rules:
        result.categorized = sum(rules.apply(txn) for txn in added)
    imp.added, imp.matched, imp.changed = result.added, result.matched, result.changed
    activity.record(
        s,
        "account.imported",
        actor=user_id,
        subject_kind="account",
        subject_id=account.id,
        owner=account.ownerId,
        detail={
            "added": result.added,
            "matched": result.matched,
            "changed": result.changed,
            "format": parsed.format,
        },
    )
    if any(t.instrumentId for t in added):
        from ... import washes

        s.flush()
        washes.recompute(s, account.ownerId)
    # Shares or coins it moved between the owner's accounts, offered as pairs.
    from ...bitcoin import transfers as pairs

    pairs.propose(s, account.ownerId)
    return result


OPTION_ENDS = ("expire", "assign", "exercise")


def after_closing(account: Account, day: dt.date) -> bool:
    """Whether a transaction dated `day` would move money in its account after the day the
    account closed, which a closed account never has (S1.2)."""
    return account.closedOn is not None and day > account.closedOn


def closed_after(closed: dt.date) -> str:
    """The words refusing a transaction dated after its account closed (S1.2)."""
    return f"A closed account's transaction cannot be dated after it closed ({closed:%b %-d, %Y})."


def within_open(account: Account, day: dt.date, field: str = "date") -> None:
    """A transaction a path would make dated after its account closed, refused at `field` in
    the transaction save's words (S1.2)."""
    if after_closing(account, day):
        from ...errors import refuse

        raise refuse(field, "date-after-closing", closed_after(account.closedOn))


def loan_start(s: Session, account: Account) -> dt.date | None:
    """The day a loan starts, before which it has no payment or draw (S1.9.3); None for an
    account that isn't a loan, or a loan without terms yet."""
    from ... import loans

    row = loans.loan_of(s, account) if loans.is_loan(account.type) else None
    return row.startDate if row is not None else None


def _before_start(amount: Decimal, start: dt.date) -> str:
    from ... import loans

    return loans.before_start("payment" if amount > 0 else "draw", start)


def left_out(imp: Import, row, start: dt.date) -> ImportLeftOut:
    """A row kept on its import, left out for being dated before the loan starts, with why in
    the words the transaction save refuses it in (S1.9.3)."""
    return ImportLeftOut(
        id=ids.new_id("ImpLO"),
        importId=imp.id,
        date=row.date,
        kind=row.kind,
        amount=row.amount,
        payee=row.payee,
        memo=row.memo,
        fitId=row.fitId,
        reason=_before_start(row.amount, start),
    )


def left_shown(x: ImportLeftOut) -> dict:
    """A kept row as an import's result names it, its amount written exactly (R1.9)."""
    return {
        "id": x.id,
        "date": x.date.isoformat(),
        "kind": x.kind,
        "amount": str(x.amount),
        "payee": x.payee,
        "reason": x.reason,
    }


def _left_key(x):
    """A kept row is the same row again by the file's id, else by date, amount and payee."""
    return x.fitId or (x.date, money.to_cents(x.amount), x.payee)


def left_out_of(s: Session, import_ids: list[str]) -> list[ImportLeftOut]:
    """The live rows these imports keep left out, in the order they were kept."""
    return list(
        s.scalars(
            ordered(
                select(ImportLeftOut).where(
                    ImportLeftOut.importId.in_(import_ids), ImportLeftOut.deleted == false()
                ),
                "default",
            )
        )
    )


def _keeping(s: Session, account_id: str) -> list[ImportLeftOut]:
    """The rows the account's live imports keep left out."""
    others = select(Import.id).where(Import.accountId == account_id, Import.deleted == false())
    return list(
        s.scalars(
            ordered(
                select(ImportLeftOut).where(
                    ImportLeftOut.importId.in_(others), ImportLeftOut.deleted == false()
                ),
                "default",
            )
        )
    )


def add_left_out(s: Session, account: Account, user_id: str, imp: Import, which: list[str]) -> int:
    """The rows `which` names of those an import left out, added now that the loan starts on or
    before each, and gone from what it keeps (S1.9.3); one still before the start is refused at
    its place in `which`, in the transaction save's words. The server's work on an account the
    caller may change, checked before."""
    from ...errors import refuse
    from ...importers.parsed import Row

    why = "rows an import left out, added by who may change the account"
    with scoping.as_server(s, why) as srv:
        account, imp = srv.get(Account, account.id), srv.get(Import, imp.id)
        kept = {x.id: x for x in left_out_of(srv, [imp.id])}
        start = loan_start(srv, account)
        for n, i in enumerate(which):
            if i not in kept or i in which[:n]:
                raise refuse(
                    f"rows.{n}", "row-unknown", f"Must be one of the {len(kept)} rows left out."
                )
        for n, i in enumerate(which):
            if start is not None and kept[i].date < start:
                raise refuse(f"rows.{n}", "date-before-loan", _before_start(kept[i].amount, start))
            within_open(account, kept[i].date, f"rows.{n}")
        added = []
        for i in which:
            x = kept[i]
            row = Row(
                date=x.date, kind=x.kind, amount=x.amount, fitId=x.fitId, payee=x.payee, memo=x.memo
            )
            added.append(_add_row(srv, account, user_id, imp, row, None))
            x.mark_deleted(user_id)
        imp.added += len(added)
        for txn in added:
            match_transfer(srv, txn, account.ownerId)
        from .rules import Rules

        rules = Rules(srv, user_id)
        for txn in added if rules else ():
            rules.apply(txn)
        activity.record(
            srv,
            "account.imported",
            actor=user_id,
            subject_kind="account",
            subject_id=account.id,
            owner=account.ownerId,
            detail={"added": len(added), "matched": 0, "changed": 0, "format": imp.format},
        )
        return len(added)


def _add_row(s: Session, account: Account, user_id: str, imp: Import, row, inst) -> Transaction:
    txn = Transaction(
        id=ids.new_id("Txn"),
        accountId=account.id,
        date=row.date,
        kind=row.kind,
        amount=row.amount,
        payee=_payee(row.payee),
        payeeRaw=row.payee,
        memo=row.memo,
        instrumentId=inst.id if inst else None,
        quantity=row.quantity,
        price=row.price,
        # A file that gives a trade no fees says it had none (R3.11: a trade's fees are 0, never
        # blank).
        fees=row.fees if row.fees is not None or row.kind not in lots.FEE_KINDS else Decimal(0),
        dividendType=row.dividendType,
        splitRatio=row.splitRatio,
        importId=imp.id,
        fitId=row.fitId,
        runningBalance=row.runningBalance,
        createdById=user_id,
        lotMethod=account.lotMethod if row.kind in lots.DISPOSALS else None,
        contributionYear=row.date.year if row.kind == "deposit" and _retirement(account) else None,
    )
    s.add(txn)
    s.flush()
    if inst and row.kind in ("buy", "reinvest", "transfer-in", "reward") and row.quantity:
        if row.kind == "reward":
            # Income received in coins: their basis is their value that day (S8.5).
            basis = (abs(row.quantity) * row.price).quantize(CENT) if row.price else None
        else:
            basis = -row.amount if row.kind != "transfer-in" else None
        s.add(
            Lot(
                id=ids.new_id("Lot"),
                accountId=account.id,
                instrumentId=inst.id,
                transactionId=txn.id,
                acquiredOn=row.date,
                quantity=row.quantity,
                costBasis=basis,
                basisMissing=basis is None,
                # A file's shares moved in say nothing of when they were bought.
                acquiredMissing=row.kind == "transfer-in",
            )
        )
    return txn


def _held_one_way(s: Session, account: Account, added: list[Transaction]) -> None:
    """A file's rows leave each contract held one way at a time (S3.2): a trade to open
    meeting it held the other way, the file's or one they leave meeting it so, refuses the
    file, naming that trade."""
    from ...options import against_words, contract_of, opened_against, shown

    made = frozenset(
        x.id for x in added if x.instrumentId and contract_of(s, x.instrumentId) is not None
    )
    if not made:
        return
    led = load(s, account)
    now = opened_against(led)
    was = opened_against(led, made) if now else {}
    new = [(i, held) for i, held in now.items() if i not in was]
    if not new:
        return
    tid, held = new[0]
    x = next(x for x in led.transactions if x.id == tid)
    count, side = against_words(held)
    did = "bought" if x.kind == "buy-to-open" else "sold"
    raise ReadError(
        f"{shown(s.get(Instrument, x.instrumentId).symbol)} cannot be {did} to open on "
        f"{x.date:%b %-d, %Y} while the account is {side} {count} of it: fix the file, or "
        "record it on Positions."
    )


def _stock_legs(s: Session, rows: list, instruments: dict) -> dict[int, object]:
    """For each assignment or exercise in a file, the stock trade the broker reports with it:
    the one its RELFITID names, or else a buy or sell of the underlying that day, of the
    contracts' shares, on the side the option's end makes."""
    from ...options import contract_of

    trades = [r for r in rows if r.kind in ("buy", "sell") and r.security]
    by_fit = {r.fitId: r for r in trades if r.fitId}
    out: dict[int, object] = {}
    taken: set[int] = set()
    for row in rows:
        if row.kind not in ("assign", "exercise"):
            continue
        leg = by_fit.get(row.relFitId) if row.relFitId else None
        inst = instruments.get(row.security) if row.security else None
        c = contract_of(s, inst.id) if inst is not None else None
        if leg is None and c is not None and row.quantity:
            buys = (row.kind == "exercise") == (c.right == "call")
            leg = next(
                (
                    r
                    for r in trades
                    if id(r) not in taken
                    and r.date == row.date
                    and r.kind == ("buy" if buys else "sell")
                    and instruments[r.security].id == c.underlyingId
                    and r.quantity == row.quantity * c.multiplier
                ),
                None,
            )
        if leg is not None and id(leg) not in taken:
            out[id(row)] = leg
            taken.add(id(leg))
    return out


def _settle(s, account, user_id, imp, row, instruments, leg, result) -> list[Transaction]:
    """An option's end from a file, settled as Positions settles one (S3.4): the premium goes
    into the stock's basis or proceeds, and the broker's own stock trade, when the file has
    it, gives its cash and its id. One that can't be settled is named in a warning."""
    from ...errors import Problem
    from ...options import settle, shown

    inst = instruments.get(row.security) if row.security else None
    word = {"expire": "expired", "assign": "assigned", "exercise": "exercised"}[row.kind]
    why = "The file does not describe the option." if inst is None else None
    if inst is not None:
        try:
            made = settle(
                s,
                user_id,
                account,
                inst,
                "expired" if row.kind == "expire" else row.kind,
                row.date,
                row.quantity,
            )
        except Problem as e:
            why = e.detail
    if why is not None:
        name = shown(inst.symbol) if inst is not None else "An option"
        result.warnings.append(
            f"{name} {word} on {row.date:%b %-d, %Y} was not recorded: {why} "
            "Settle it on Positions."
        )
        if leg is None:
            return []
        return [_add_row(s, account, user_id, imp, leg, instruments.get(leg.security))]
    end = made[0]
    end.fitId, end.memo = row.fitId, row.memo
    for x in made:  # what the file's end brought is the import's, its stock trade too (S1.3)
        x.importId = imp.id
    stock = next((t for t in made[1:] if t.kind in ("buy", "sell")), None)
    if leg is not None and stock is not None:
        # The broker's cash, fees included, in place of the strike's: a buy's fees go into
        # the lot's basis; a sale's come off its proceeds through its amount.
        diff = leg.amount - stock.amount
        stock.amount, stock.fitId = leg.amount, leg.fitId
        stock.fees = leg.fees if leg.fees is not None else Decimal(0)
        if stock.kind == "buy" and diff:
            # Settling a buy always makes its lot, with a basis.
            lot = s.scalars(select(Lot).where(Lot.transactionId == stock.id)).one()
            lot.costBasis -= diff
    s.flush()
    return made


def _typed_half(halves: list[Transaction], row) -> Transaction | None:
    """The transfer half typed by hand that a file's row is: the same amount in
    cents, within S1.7's days, the closest; none when two are as close."""
    cents = money.to_cents(row.amount)
    near = sorted(
        (
            x
            for x in halves
            if money.to_cents(x.amount) == cents and abs((x.date - row.date).days) <= transfers.DAYS
        ),
        key=lambda x: abs((x.date - row.date).days),
    )
    gap = [abs((x.date - row.date).days) for x in near[:2]]
    if not near or (len(gap) > 1 and gap[0] == gap[1]):
        return None
    return near[0]


def _loose_key(day: dt.date, amount: Decimal, payee: str | None) -> tuple:
    """A row without a file's id, by date, amount and payee, the payee's case aside in full
    (ß is SS), as a duplicate's is (S1.3.2, S1.11.5)."""
    return (day, money.to_cents(amount), (payee or "").strip().casefold())


def _payee(raw: str | None) -> str | None:
    return " ".join(raw.split()) if raw else None


def _retirement(account: Account) -> bool:
    from ...ledger.types import retirement

    return retirement(account.type)


def latest_activity(s: Session, account_ids: list[str]) -> dict[str, dt.datetime]:
    """When each account was last updated: its newest import or transaction."""
    if not account_ids:
        return {}
    out: dict[str, dt.datetime] = {}
    # An import that added nothing (every row here already) still brought the account up to
    # date (S12.2.2).
    for entity, at in ((Transaction, Transaction.updatedAt), (Import, Import.createdAt)):
        for aid, when in s.execute(
            select(entity.accountId, func.max(at))
            .where(entity.accountId.in_(account_ids), entity.deleted == false())
            .group_by(entity.accountId)
        ):
            out[aid] = max(out.get(aid, when), when)
    return out
