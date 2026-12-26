"""Corporate actions (requirements S2.4): a split, a symbol change, a spin-off or a merger,
each recorded as transactions that move or reshape lots, never as a sale and a buy. A move
between instruments is a pair linked by the new leg's transferId: the old instrument's first,
then the new one's with its ratio."""

import datetime as dt
from decimal import Decimal

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from . import ids
from .errors import FieldError, not_of_kind, refuse_all
from .ledger import lots
from .store.entities.accounts import Account, Instrument, Transaction
from .store.repos import ledger as repo
from .store.sortings import ordered

KINDS = ("split", "symbol-change", "spin-off", "merger")
WORDS = {
    "split": "Split",
    "symbol-change": "Symbol change",
    "spin-off": "Spin-off",
    "merger": "Merger",
}
# A field only some kinds need, missing: said with the kind that needs it (R3.11).
RATIO_REQUIRED = {
    "split": "This field is required for a split.",
    "spin-off": "This field is required for a spin-off.",
    "merger": "This field is required for a merger paid in shares.",
}
SYMBOL_REQUIRED = {
    "symbol-change": "This field is required for a symbol change.",
    "spin-off": "This field is required for a spin-off.",
}


def _options_on(s: Session, account: Account, inst: Instrument, day: dt.date) -> bool:
    from .options import adjust

    return bool(adjust.open_contracts(s, account, inst.id, day))


def record(
    s: Session,
    user_id: str,
    account: Account,
    inst: Instrument,
    kind: str,
    day: dt.date,
    ratio: Decimal | None,
    new_symbol: str | None,
    basis_share: Decimal | None = None,
    cash_per_share: Decimal | None = None,
    new_price: Decimal | None = None,
) -> list[Transaction]:
    """The transactions a corporate action makes, checked first; refused field by field."""
    e: list[FieldError] = []
    # Held long, or short (an assignment with none held, S3.4): the action reaches either. As
    # held on its day, so one recorded late reaches what was sold since (S2.4.1, S2.8).
    held = repo.load(s, account).replay(day).quantity(inst.id)
    if held == 0 and not (kind == "split" and _options_on(s, account, inst, day)):
        # A split reaches the options on the stock too, held without its shares (S3.10.1).
        e.append(
            FieldError("instrumentId", "nothing-held", "Not held: nothing of it is held here.")
        )
    new_symbol = (new_symbol or "").strip().upper() or None
    all_cash = kind == "merger" and new_symbol is None
    needs_ratio = kind in ("split", "spin-off") or (kind == "merger" and not all_cash)
    if needs_ratio and ratio is None:
        e.append(FieldError("ratio", "ratio-required", RATIO_REQUIRED[kind]))
    elif needs_ratio and ratio <= 0:
        e.append(FieldError("ratio", "ratio-not-positive", "Must be more than zero."))
    if kind in ("symbol-change", "spin-off") and new_symbol is None:
        e.append(FieldError("newSymbol", "symbol-required", SYMBOL_REQUIRED[kind]))
    if new_symbol and (len(new_symbol) > 12 or new_symbol == inst.symbol):
        e.append(FieldError("newSymbol", "symbol-invalid", "Must be another instrument's symbol."))
    if kind == "spin-off" and basis_share is None:
        e.append(
            FieldError("basisShare", "share-required", "This field is required for a spin-off.")
        )
    elif kind == "spin-off" and not 0 < basis_share < 100:
        e.append(
            FieldError(
                "basisShare", "share-out-of-range", "Must be more than 0% and less than 100%."
            )
        )
    # A field the kind doesn't have is refused at it, never taken and dropped (R3.11): only a
    # merger pays cash, and only one paid in cash and shares asks a new share's price; a
    # symbol change and an all-cash merger give no ratio; a spin-off alone moves basis.
    has = {"ratio", "newSymbol", "basisShare", "cashPerShare", "newPrice"}
    if kind != "merger":
        has -= {"cashPerShare", "newPrice"}
    elif all_cash or not cash_per_share:
        has.discard("newPrice")
    if kind == "symbol-change" or all_cash:
        has.discard("ratio")
    if kind != "spin-off":
        has.discard("basisShare")
    if kind == "split":
        has.discard("newSymbol")
    sent = {"ratio": ratio, "newSymbol": new_symbol, "basisShare": basis_share,
            "cashPerShare": cash_per_share, "newPrice": new_price}  # fmt: skip
    e += not_of_kind(sent, has)
    if kind == "merger":
        # Asked of every merger, so cash left out is never read as none (R3.11).
        if cash_per_share is None:
            e.append(
                FieldError(
                    "cashPerShare",
                    "cash-required",
                    "This field is required for a merger paid in cash."
                    if all_cash
                    else "This field is required for a merger (0 when it was paid all in shares).",
                )
            )
        elif cash_per_share < 0:
            e.append(FieldError("cashPerShare", "cash-negative", "Must be zero or more."))
        elif all_cash and not cash_per_share:
            e.append(
                FieldError(
                    "cashPerShare",
                    "cash-not-positive",
                    "Must be more than zero for a merger paid all in cash.",
                )
            )
        if cash_per_share and not all_cash and new_price is None:
            e.append(
                FieldError(
                    "newPrice",
                    "price-required",
                    "This field is required for a merger paid in cash and shares.",
                )
            )
        elif cash_per_share and not all_cash and new_price <= 0:
            e.append(FieldError("newPrice", "price-not-positive", "Must be more than zero."))
    if repo.after_closing(account, day):
        # A closed account has no money moving after the day it closed (S1.2).
        e.append(FieldError("date", "date-after-closing", repo.closed_after(account.closedOn)))
    refuse_all(e)
    word = WORDS[kind]
    if kind == "split":
        t = _txn(account, user_id, day, "split", inst.id, f"{word} {ratio.normalize():f} for 1")
        t.splitRatio = ratio
        s.add(t)
        s.flush()
        from .options import adjust

        adjust.with_split(s, user_id, account, t)
        return [t]
    cash = ((cash_per_share or Decimal(0)) * held).quantize(Decimal("0.01"))
    old = _txn(account, user_id, day, kind, inst.id, f"{word}: {inst.symbol}")
    old.quantity = held
    old.amount = cash  # only a merger's is any: another kind's cash is refused above (R3.11)
    if kind == "spin-off":
        old.splitRatio = basis_share / 100
    s.add(old)
    s.flush()
    if all_cash:
        old.lotMethod = account.lotMethod
        return [old]
    new = repo.instrument(s, new_symbol, None, inst.instrumentClass)
    leg = _txn(account, user_id, day, kind, new.id, f"{word}: {inst.symbol} to {new.symbol}")
    leg.transferId = old.id
    leg.quantity = held * (ratio or Decimal(1))
    leg.splitRatio = ratio or Decimal(1)
    leg.price = new_price
    s.add(leg)
    s.flush()
    return [old, leg]


def _txn(account, user_id, day, kind, inst_id, payee) -> Transaction:
    return Transaction(
        id=ids.new_id("Txn"),
        accountId=account.id,
        date=day,
        kind=kind,
        amount=Decimal(0),
        payee=payee,
        instrumentId=inst_id,
        createdById=user_id,
    )


def undo(s: Session, by: str, txn: Transaction) -> None:
    """Deleting either leg of a pair deletes the other: the two are only ever deleted together,
    so the other is never deleted already."""
    others = list(
        s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.transferId == txn.id,
                    Transaction.kind.in_(lots.CORPORATE),
                    Transaction.deleted == false(),
                ),
                "oldest first",
            )
        )
    )
    if txn.transferId:
        others.append(s.get(Transaction, txn.transferId))
    for o in others:
        o.mark_deleted(by)
