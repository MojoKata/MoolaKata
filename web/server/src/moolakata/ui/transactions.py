"""Transactions (requirements S2.6, S12.2.3): every visible account's transactions together,
filtered and paged; manual entry and edits; bulk categorize; splits, tags and transfers."""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from sqlalchemy import false, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from .. import (
    access,
    activity,
    categories,
    clock,
    documents,
    ids,
    loans,
    options,
    reimbursements,
    tags,
    user_zones,
    washes,
)
from ..access import Perms
from ..errors import FieldError, Problem, not_of_kind, refuse, refuse_all, text_problems
from ..ledger import lots
from ..ledger import types as atypes
from ..store import scoping
from ..store.entities.accounts import (
    Account,
    Category,
    CorporateAction,
    Instrument,
    Lot,
    LotPick,
    Reconciliation,
    Split,
    Tag,
    Transaction,
    TransactionTag,
)
from ..store.entities.documents import DocumentLink
from ..store.repos import ledger as repo
from ..store.rows import by_key
from ..store.sortings import ordered, sort_key
from ..store.tables.accounts import TXN_KINDS
from . import listfilter, save
from .conventions import (
    Access,
    ExactRoute,
    Found,
    IdOf,
    Model,
    Money,
    OutOfDate,
    Page,
    Paging,
    Quantity,
    find_after,
    held,
    if_match,
    out_of_date,
    stale,
)
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["transactions"])
INSTRUMENT_KINDS = (
    "buy",
    "sell",
    "reinvest",
    "transfer-in",
    "transfer-out",
    "split",
    "return-of-capital",
    "reward",  # coins received as income, at the day's price (S8.5)
)
# Made only with what they need: a corporate action's pairs, and an option contract's
# adjustment, from the action (S2.4, S3.10); an option trade with its contract (S3.2, a create
# that names it), and an option's end by settling it.
CORPORATE_KINDS = ("split", "symbol-change", "spin-off", "merger", "option-adjust")
OPTION_KINDS = (
    "buy-to-open",
    "sell-to-open",
    "buy-to-close",
    "sell-to-close",
    "expire",
    "assign",
    "exercise",
)


class SplitIn(Model):
    categoryId: str | None = None
    amount: Money
    memo: str | None = None
    reimbursable: Money | None = None  # to be paid back (S2.9)
    owedBy: str | None = None
    deductible: bool | None = None  # a traditional IRA contribution's part (S8.6)


class SplitOut(SplitIn):
    id: str
    version: int


class PickOut(Model):
    """How much of a lot a sale takes, picked (S2.3)."""

    id: str
    lotId: str
    quantity: Quantity
    version: int


class TxnOut(Model):
    id: str
    accountId: str
    accountName: str
    date: dt.date
    kind: str
    amount: Money
    payee: str | None
    payeeRaw: str | None
    memo: str | None
    categoryId: str | None
    instrumentId: str | None
    symbol: str | None
    quantity: Quantity | None
    price: Quantity | None
    fees: Money | None
    dividendType: str | None
    contributionYear: int | None
    contributionSource: str | None
    transferId: str | None
    transferAccountName: str | None
    transferPaired: bool = False  # paired, the other half seen or not (S1.7)
    imported: bool
    cleared: bool
    reconciled: bool
    amountWas: Money | None
    offChainAt: dt.datetime | None  # bitcoin no longer on the chain, to keep or delete (S1.6.2.7)
    reimbursable: Money | None  # to be paid back, and by whom (S2.9)
    owedBy: str | None
    # A traditional IRA contribution's (S8.6): a nullable boolean, null until decided.
    deductible: bool | None = None
    paidBack: Money  # what paired deposits have paid back of it and its splits
    costBasis: Money | None = None  # a transfer-in's, as typed with it (S2.6)
    transferLots: list[TransferLot] | None = None  # a transfer-in's, lot by lot (S2.2)
    leftOutOf: list[str] | None = None  # the budgets it is left out of: on one read alone
    splits: list[SplitOut]
    # A sale's lots, picked (S2.3), or a gift of shares' lots, given (S7.9.3).
    picks: list[PickOut] = Field(default_factory=list)
    tags: list[str]  # those the reader sees, by name (S2.6.1)
    tagIds: list[str]
    documents: int
    access: Access
    # Why its kind, amount, shares, price, day and payee are fixed, for what a corporate
    # action, an assignment or an exercise made (S2.4.7, S3.4); none for any other.
    figuresFixed: str | None = None
    # The typed reinvestment an income row came with (S2.4.8, S2.5): deleting either deletes
    # both.
    reinvestmentId: str | None = None
    version: int


class TxnResult(Model):
    """A list of transactions as read (S12.20.10): its filters, as the list took them, the
    cursor its first block gave, and the rows unticked since the header's box ticked them
    all."""

    account: list[str] = Field(default_factory=list)
    payee: str | None = None
    filter: str | None = Field(None, max_length=listfilter.MAX_LENGTH)
    cursorToken: str = Field(..., max_length=64)
    unticked: list[str] = Field(default_factory=list)

    def filters(self) -> TxnFilters:
        return TxnFilters(account=self.account, payee=self.payee, filter=self.filter)


class Ticked(Model):
    """The rows ticked one by one (`ids`), or every row of a result but those unticked
    (`result`): one of the two (S12.20.10)."""

    ids: list[str] = Field(default_factory=list)
    result: TxnResult | None = None


class Categorize(Ticked):
    categoryId: str | None


class Attach(Ticked):
    """Documents already uploaded, attached to the rows ticked (S12.2.3, S9.3)."""

    documentIds: list[IdOf("Docmt")] = Field(..., min_length=1, max_length=50)  # type: ignore[valid-type]


class Done(Model):
    changed: int


# ---------- reading ----------


# Where money into a retirement account came from (S8.6), when it isn't told by its transfer.
SOURCES = ("employee", "employer", "rollover", "conversion")


def _tags(s: Session, user_id: str, txn_ids: list[str]) -> dict[str, list]:
    """The tags a user sees on transactions: the public ones and their private ones (S2.6.1)."""
    return tags.of(s, "transaction", user_id, txn_ids)


def shape(
    s: Session, user_id: str, rows: list[Transaction], held: dict[str, Perms]
) -> list[TxnOut]:
    """Transactions as the API answers them; `held` is what the reader holds of each one's
    account, from which each transaction's own access follows (a child's, schema.md §7)."""
    ids_ = [t.id for t in rows]
    accounts = {
        a.id: a
        for a in s.scalars(
            ordered(
                select(Account).where(
                    Account.id.in_(
                        {t.accountId for t in rows}
                        | {
                            t2.accountId
                            for t2 in s.scalars(
                                ordered(
                                    select(Transaction).where(
                                        Transaction.id.in_(
                                            [t.transferId for t in rows if t.transferId]
                                        )
                                    ),
                                    "oldest first",
                                )
                            )
                        }
                    )
                ),
                "default",
            )
        )
    }
    other_acct = {
        t.id: t.accountId
        for t in s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.id.in_([t.transferId for t in rows if t.transferId])
                ),
                "oldest first",
            )
        )
    }
    insts = {
        i.id: i
        for i in s.scalars(
            ordered(
                select(Instrument).where(
                    Instrument.id.in_({t.instrumentId for t in rows if t.instrumentId})
                ),
                "default",
            )
        )
    }
    splits: dict[str, list[Split]] = {}
    if ids_:
        for sp in s.scalars(
            ordered(
                select(Split).where(Split.transactionId.in_(ids_), Split.deleted == false()),
                "default",
            )
        ):
            splits.setdefault(sp.transactionId, []).append(sp)
    # A sale's lots picked, and a gift of shares' lots given (S2.3, S7.9.3), in the order picked.
    picked: dict[str, list[LotPick]] = {}
    if ids_:
        for p in s.scalars(
            ordered(
                select(LotPick).where(LotPick.saleId.in_(ids_), LotPick.deleted == false()),
                "default",
            )
        ):
            picked.setdefault(p.saleId, []).append(p)
    tagged = _tags(s, user_id, ids_)
    paid = reimbursements.paid_back(s, ids_)
    moved_in = [t.id for t in rows if t.kind == "transfer-in"]
    # Shares moved in: their basis is their lots' together, missing while any lot's is, and
    # their lots as typed, which the dialog edits (S2.2).
    by_move: dict[str, list[Lot]] = {}
    for lot in s.scalars(
        ordered(
            select(Lot).where(Lot.transactionId.in_(moved_in), Lot.deleted == false()), "default"
        )
    ):
        by_move.setdefault(lot.transactionId, []).append(lot)
    bases = {
        k: None if any(x.costBasis is None for x in v) else sum(x.costBasis for x in v)
        for k, v in by_move.items()
    }
    from .. import documents as document_store

    attached = document_store.documents_of(s, ids_)
    finished = {
        r.id
        for r in s.scalars(
            ordered(select(Reconciliation).where(Reconciliation.finishedAt.is_not(None)), "default")
        )
    }
    out = []
    for t in rows:
        other = accounts.get(other_acct.get(t.transferId, ""))
        # One who doesn't read the other half's account sees that it is paired, never where
        # to, nor the other half's id: no answer names what its reader can't read (S1.7).
        if other is not None and access.perms(s, Account, other.id, user_id) is None:
            other = None
        out.append(
            TxnOut(
                id=t.id,
                accountId=t.accountId,
                accountName=accounts[t.accountId].name,
                date=t.date,
                kind=t.kind,
                amount=t.amount,
                payee=t.payee,
                payeeRaw=t.payeeRaw,
                memo=t.memo,
                categoryId=t.categoryId,
                instrumentId=t.instrumentId,
                symbol=insts[t.instrumentId].symbol if t.instrumentId else None,
                quantity=t.quantity,
                price=t.price,
                fees=t.fees,
                dividendType=t.dividendType,
                contributionYear=t.contributionYear,
                contributionSource=t.contributionSource,
                transferId=t.transferId if other is not None else None,
                transferPaired=t.transferId is not None,
                transferAccountName=other.name if other is not None else None,
                imported=t.importId is not None,
                cleared=t.cleared,
                reconciled=t.reconciliationId in finished,
                amountWas=t.amountWas,
                offChainAt=t.offChainAt,
                reimbursable=t.reimbursable,
                owedBy=t.owedBy,
                deductible=t.deductible,
                paidBack=paid.get(t.id, Decimal(0)),
                costBasis=bases.get(t.id),
                transferLots=_typed_lots(by_move.get(t.id, [])),
                splits=[_split_read(x) for x in splits.get(t.id, [])],
                picks=[_pick_read(x) for x in picked.get(t.id, [])],
                tags=[x.name for x in tagged.get(t.id, [])],
                tagIds=[x.id for x in tagged.get(t.id, [])],
                documents=len(attached.get(t.id, [])),
                access=Access.of(held[t.accountId].child()),
                figuresFixed=_fixed_by_action(s, t),
                reinvestmentId=t.reinvestmentId,
                version=t.version,
            )
        )
    return out


# The orders a list of transactions is asked for in, each a declared sorting (docs/schema.md §9).
SORTS = {
    "-date": "default",
    "date": "oldest first",
    "amount": "by amount",
    "-amount": "by amount, largest first",
    "payee": "by payee",
    "-payee": "by payee, Z to A",
}


class TxnFilters:
    """What a list of transactions is read with (S12.2.3): the accounts it is of (an account's
    own tab), the search over payee and memo, and its grid's column filters (`?filter=`,
    S13.8.5.3). Its list and its out-of-date check take the same, so the check counts only what
    the list would show."""

    def __init__(
        self,
        account: list[str] = Query(default_factory=list),
        payee: str | None = Query(None, description="searched for in the payee and the memo"),
        filter: str | None = Query(
            None,
            max_length=listfilter.MAX_LENGTH,
            description="the grid's column filters, a query document (S13.8.5.3)",
        ),
    ):
        self.account = account
        self.payee = payee
        self.filter = filter

    def query(self, s, c: Caller, visible: dict):
        """The caller's transactions these filters keep, unordered."""
        wanted = [a for a in self.account if a in visible] if self.account else list(visible)
        q = select(Transaction).where(
            Transaction.accountId.in_(wanted), Transaction.deleted == false()
        )
        cond = listfilter.where(self.filter, _fields(c), user_zones.today_of(s, c.id))
        if cond is not None:
            q = q.where(cond)
        if self.payee:
            like = f"%{self.payee.strip().lower()}%"
            q = q.where(
                or_(
                    func.lower(Transaction.payee).like(like),
                    func.lower(Transaction.memo).like(like),
                )
            )
        return q


def _fields(c: Caller) -> dict[str, listfilter.Field]:
    """The columns Transactions' grid filters by (S12.2.3): a category holds its
    subcategories' rows and those split to it, and no category is one still needing one, as
    the budget's uncategorized count reads it (S7.3.1); tags are those the caller sees (S2.6.1)."""
    live_tags = (
        select(TransactionTag.transactionId)
        .join(Tag, Tag.id == TransactionTag.tagId)
        .where(tags.visible(c.id), Tag.deleted == false(), TransactionTag.deleted == false())
    )

    def in_categories(vs: list) -> ColumnElement:
        cats = select(Category.id).where(or_(Category.id.in_(vs), Category.parentId.in_(vs)))
        split = select(Split.transactionId).where(
            Split.categoryId.in_(cats), Split.deleted == false()
        )
        return or_(Transaction.categoryId.in_(cats), Transaction.id.in_(split))

    return {
        "date": listfilter.Field("date", column=Transaction.date),
        "payee": listfilter.Field("text", column=Transaction.payee),
        "category": listfilter.Field("choice", holds=in_categories, none=categories.needs_category),
        "account": listfilter.Field("choice", column=Transaction.accountId),
        "tags": listfilter.Field(
            "tags",
            holds=lambda vs: Transaction.id.in_(live_tags.where(Tag.id.in_(vs))),
            none=lambda: Transaction.id.not_in(live_tags),
        ),
        "amount": listfilter.Field("amount", column=Transaction.amount),
    }


@router.get("/transactions", response_model=Page[TxnOut])
def list_transactions(
    request: Request,
    c: Caller = Depends(caller),
    paging: Paging = Depends(),
    f: TxnFilters = Depends(),
    sort: str = Query("-date", pattern="^-?(date|amount|payee)$"),
):
    with server(request).db.read(user=c.id) as s:
        visible = {a.id: p for a, p in access.accounts(s, c.id)}
        rows, total = paging.query(s, ordered(f.query(s, c, visible), SORTS[sort]))
        return paging.wrap(shape(s, c.id, rows, visible), total)


@router.get("/transactions/find", response_model=Found)
def find_transaction(
    request: Request,
    c: Caller = Depends(caller),
    f: TxnFilters = Depends(),
    sort: str = Query("-date", pattern="^-?(date|amount|payee)$"),
    prefix: str = Query(..., min_length=1, max_length=200),
    after: int = Query(-1, ge=-1),
    cursorToken: str = Query(..., max_length=64),
):
    """Type down in a picker over the transactions (S13.8.5.4): the place of the next one,
    after `after` in the list's order, whose payee starts with what was typed."""
    with server(request).db.read(user=c.id) as s:
        visible = {a.id: p for a, p in access.accounts(s, c.id)}
        q = ordered(f.query(s, c, visible), SORTS[sort])
        return find_after(s, q, Transaction.payee, prefix, after, cursorToken)


@router.get("/transactions/newer", response_model=OutOfDate)
def newer_transactions(
    request: Request,
    c: Caller = Depends(caller),
    f: TxnFilters = Depends(),
    cursorToken: str = Query(..., max_length=64),
):
    """Whether transactions the list's filters keep arrived after its result was first read:
    the reload tool over the list (S12.20.1.1)."""
    with server(request).db.read(user=c.id) as s:
        visible = {a.id: p for a, p in access.accounts(s, c.id)}
        return out_of_date(s, f.query(s, c, visible), cursorToken)


# ---------- writing ----------


# Trades of shares or coins: each names what it trades and how much (S2.2, R3.11).
QUANTITY_KINDS = ("buy", "sell", "reinvest", "transfer-in", "transfer-out", "reward")

# The fields only some kinds have (S2.2, S2.5, S8.6): a trade's shares, price and fees; shares
# moved in, their lots and basis; a dividend's type; money paid in, its contribution's year
# and source. An option's contract is an option trade's, made with it (S3.2), and a split's
# ratio a corporate action's (S2.4.1): no kind saved here has them.
KIND_FIELDS = {
    "quantity": QUANTITY_KINDS,
    "price": QUANTITY_KINDS,
    "fees": lots.FEE_KINDS,
    "costBasis": ("transfer-in",),
    "transferLots": ("transfer-in",),
    "dividendType": ("dividend", "reinvest"),
    "contributionYear": ("deposit", "transfer"),
    "contributionSource": ("deposit", "transfer"),
    "splitRatio": (),
    "right": (),
    "strike": (),
    "expiry": (),
    "multiplier": (),
}


def _check(
    s: Session,
    body,
    kind: str,
    account_type: str,
    fees_sent: bool = True,
    trade_sent: bool = True,
    kind_sent: bool = True,
    sent: set[str] | None = None,
) -> list[FieldError]:
    """What's wrong with a transaction made or changed, as it would be: `fees_sent` when its
    fees or kind are typed (a change that leaves them keeps a trade imported without fees as
    it is), `trade_sent` when its kind or quantity is, `kind_sent` when its kind is (where a
    kind may be, checked only when it is chosen); `sent` the fields a change sets, none for a
    new one's every field."""
    errors = []
    investing = atypes.investing(account_type)
    if kind not in TXN_KINDS:
        errors.append(FieldError("kind", "kind-invalid", "Must be a kind of transaction."))
    elif kind == "adjustment" and not (body.memo or "").strip():
        # A difference accepted as an adjustment says why (S1.11.4).
        errors.append(
            FieldError(
                "memo", "note-required", "This field is required to explain a balance adjustment."
            )
        )
    elif kind_sent and kind in CORPORATE_KINDS:
        errors.append(
            FieldError(
                "kind",
                "corporate-kind",
                "Not here: record it as a corporate action on Positions.",
            )
        )
    elif kind_sent and kind in OPTION_KINDS:
        errors.append(
            FieldError(
                "kind",
                "option-kind",
                "Not here: add the trade from the account's Holdings or Positions, with Add Trade.",
            )
        )
    if kind_sent:
        if (kind in INSTRUMENT_KINDS or kind == "foreign-tax") and not investing:
            errors.append(
                FieldError(
                    "kind",
                    "kind-needs-investing",
                    "Must be an investing account: trades belong in one.",
                )
            )
        elif kind == "capital-gain" and not investing:
            # Only a fund pays one, into the account that holds it (S2.5).
            errors.append(
                FieldError(
                    "kind",
                    "capital-gain-needs-investing",
                    "Must be an investing account: a capital-gain distribution belongs in one.",
                )
            )
        elif kind != "transfer" and atypes.GROUPS[account_type] == "physical-assets":
            # An item carries its purchase, improvements and sale; the account takes only the
            # transfers that pay for or are paid by them (S1.10).
            errors.append(
                FieldError(
                    "kind",
                    "kind-on-item",
                    "Not here: record a purchase, improvement or sale on the item.",
                )
            )
    if trade_sent and kind in QUANTITY_KINDS:
        # Each missing is refused at its own field, both when both are (R3.11, S12.15.4); a
        # symbol typed blank is the symbol's own refusal (`_instrument`), not a gap here.
        if not (body.instrumentId or body.symbol is not None):
            errors.append(
                FieldError("symbol", "symbol-required", "This field is required for a trade.")
            )
        if body.quantity is None:
            errors.append(
                FieldError("quantity", "quantity-required", "This field is required for a trade.")
            )
        elif body.quantity <= 0:
            # A count of shares: the kind says which way they go.
            errors.append(
                FieldError("quantity", "quantity-not-positive", "Must be more than none.")
            )
    # A field its kind doesn't have is refused at it, never taken and dropped (R3.11); a
    # change's when it sets it or the kind, so one an import gave stays while the kind does.
    if kind in TXN_KINDS:
        every = sent is None or "kind" in sent
        errors += not_of_kind(
            {f: getattr(body, f) for f in KIND_FIELDS if every or f in sent},
            [f for f, kinds in KIND_FIELDS.items() if kind in kinds],
        )
    if kind == "foreign-tax" and body.amount is not None and body.amount > 0:
        errors.append(
            FieldError("amount", "amount-sign", "Must be negative: foreign tax paid is money out.")
        )
    if body.categoryId:
        cat = s.get(Category, body.categoryId)
        if cat is None or cat.deleted:
            errors.append(
                FieldError("categoryId", "category-unknown", "Must be a category from the list.")
            )
    # A trade's fees are typed with it, 0 for none: a blank is refused (R3.11).
    fees = body.fees
    if fees_sent and kind in lots.FEE_KINDS and fees is None:
        errors.append(FieldError("fees", "fees-required", "This field is required for a trade."))
    elif fees is not None and fees < 0:
        errors.append(FieldError("fees", "fees-negative", "Must be zero or more."))
    errors += _check_reimbursable(body)
    if body.payee and len(body.payee) > 200:
        errors.append(FieldError("payee", "payee-too-long", "At most 200 characters."))
    if body.contributionSource and body.contributionSource not in SOURCES:
        errors.append(
            FieldError(
                "contributionSource",
                "choice-invalid",
                "Must be employee, employer, rollover or conversion.",
            )
        )
    if body.contributionYear is not None and not 1970 <= body.contributionYear <= 2100:
        errors.append(FieldError("contributionYear", "year-invalid", "Must be a year."))
    return errors


def _check_reimbursable(body: TxnRecord | SplitRecord) -> list[FieldError]:
    """Spending marked to be paid back, a transaction's or a part's: no more than was spent
    (S2.9)."""
    errors = []
    r, amount = body.reimbursable, body.amount
    if r is not None and not 0 < r <= -amount:
        errors.append(
            FieldError(
                "reimbursable", "reimbursable-invalid", "Spending only, and no more than was spent."
            )
        )
    if body.owedBy is not None and len(body.owedBy) > 80:
        errors.append(FieldError("owedBy", "owed-by-too-long", "At most 80 characters."))
    if r is None:
        # Who owes it is spending's to be paid back (S2.9).
        errors += not_of_kind({"owedBy": body.owedBy})
    return errors


def _instrument(s: Session, body: TxnRecord, account: Account) -> str | None:
    if body.instrumentId:
        inst = s.get(Instrument, body.instrumentId)
        if inst is None or inst.deleted:
            raise refuse(
                "instrumentId", "instrument-unknown", "Must be an instrument from the list."
            )
        return inst.id
    if body.symbol:
        symbol = body.symbol.strip().upper()
        refuse_all(text_problems("symbol", "symbol", symbol, 32))
        # A coin typed in a crypto account is crypto, with the 8949 boxes of its own (S8.1); a
        # fund is known by its symbol's shape, as in a file (S2.1).
        return repo.instrument(s, symbol, None, repo.class_named(symbol, account.type)).id
    return None


@dataclass(frozen=True)
class LotsSent:
    """A transfer in's lots as a change types them (S2.2): what `_transfer_rows` reads of a
    new transaction's record."""

    transferLots: list | None
    quantity: Decimal
    date: dt.date
    costBasis: Decimal | None = None


# A lot as a trade makes it: the day bought, the shares, the basis, whether the day bought
# is missing.
LotRow = tuple[dt.date, Decimal, Decimal | None, bool]


def _transfer_rows(body: LotsSent) -> list[LotRow]:
    """The lots shares moved in arrive as (S2.2): those typed, each with the day it was
    bought and its basis, adding up to the shares; none typed, one lot of the day they arrived,
    marked as not knowing when they were bought (its term unknown until it is)."""
    lots_in = body.transferLots
    if not lots_in:
        return [(body.date, abs(body.quantity), body.costBasis, True)]
    if sum(x.quantity for x in lots_in) != abs(body.quantity):
        raise refuse("transferLots", "lots-unbalanced", "Must add up to the shares moved in.")
    if any(x.acquiredOn > body.date or x.quantity <= 0 for x in lots_in):
        raise refuse("transferLots", "lot-invalid", "Must be bought by the day it moved in.")
    return [(x.acquiredOn, x.quantity, x.costBasis, False) for x in lots_in]


def _made_rows(s: Session, t: Transaction, a: Account, typed: LotsSent) -> list[LotRow]:
    """The lots a trade of its kind is made with (S2.2): a buy's or a reinvestment's one lot
    of its day, its cost what it paid; coins received as income one at their value that day
    (S8.5); shares moved in, `typed`'s lots; any other kind none."""
    if not t.instrumentId:
        return []
    if t.kind == "transfer-in":
        return _transfer_rows(typed)
    if t.kind in ("buy", "reinvest"):
        return [(t.date, t.quantity, -t.amount, False)]
    if t.kind == "reward":
        return [(t.date, t.quantity, _reward_basis(s, t, t.instrumentId, a.ownerId), False)]
    return []


def _write_lots(ctx, t: Transaction, rows: list[LotRow]) -> None:
    """The trade's lots as `rows` say, in order: a lot it has keeps its id and takes the row's
    day, shares and basis, so a sale's pick of it holds (S2.3); a row more is a lot made, a
    lot more is deleted. A pick a lot no longer holds is asked about first (`_picks_dropped`),
    while the lot is still there to read it by."""
    s = ctx.s
    have = _live_lots(s, t)
    _picks_dropped(
        ctx,
        {lot.id: row[1] for lot, row in zip(have, rows, strict=False)},
        {lot.id for lot in have[len(rows) :]},
        t,
    )
    for i, (acquired, qty, basis, missing) in enumerate(rows):
        if i < len(have):
            lot = have[i]
            lot.acquiredOn, lot.quantity, lot.costBasis = acquired, qty, basis
            lot.basisMissing, lot.acquiredMissing = basis is None, missing
            continue
        s.add(
            Lot(
                id=ids.new_id("Lot"),
                accountId=t.accountId,
                instrumentId=t.instrumentId,
                transactionId=t.id,
                acquiredOn=acquired,
                quantity=qty,
                costBasis=basis,
                basisMissing=basis is None,
                acquiredMissing=missing,
            )
        )
    for lot in have[len(rows) :]:
        lot.mark_deleted(ctx.caller.id)


# A sale's method as its question says it (S2.3); specific identification with nothing picked
# goes first in.
METHOD_WORDS = {"fifo": "first in, first out", "lifo": "last in, first out",
                "hifo": "highest cost first", "average": "at their average cost",
                "specific": "first in, first out"}  # fmt: skip


def _picks_dropped(ctx, held: dict[str, Decimal], gone: set[str], t: Transaction) -> None:
    """Sales' picks of the trade's lots that a change can't keep, a lot `gone` or holding
    less than was picked (`held`, its shares to come): asked first, naming the sale and what
    it takes its lots by once its picks go (S2.3); confirmed, they are deleted, before their
    lot is."""
    picks = ctx.s.scalars(
        ordered(
            select(LotPick)
            .join(Lot, Lot.id == LotPick.lotId)
            .where(Lot.transactionId == t.id, Lot.deleted == false(), LotPick.deleted == false()),
            "default",
        )
    )
    dropped = [p for p in picks if p.lotId in gone or p.quantity > held[p.lotId]]
    if not dropped:
        return
    sale = ctx.s.get(Transaction, dropped[0].saleId)
    inst = ctx.s.get(Instrument, sale.instrumentId)
    when = f"{sale.date:%b} {sale.date.day}, {sale.date.year}"
    method = METHOD_WORDS[sale.lotMethod]  # a sale carries its method (the table's check)
    ctx.ask(
        "picks-dropped",
        f"The sale of {abs(sale.quantity).normalize():f} {options.shown(inst.symbol)} on {when} "
        "picks lots of"
        f" this trade: its picks go, and it takes its lots {method}.",
    )
    for p in dropped:
        p.mark_deleted(ctx.caller.id)


def _reward_basis(s: Session, body, inst_id: str, owner: str) -> Decimal | None:
    """Coins received as income: their value that day is their basis and the income (S8.5),
    at the price typed with them, else the owner's price for the day; none known, missing."""
    from .. import valuation

    price = body.price
    if price is None:
        found = valuation.prices(s, [inst_id], body.date, owner=owner).get(inst_id)
        price = found.price if found is not None else None
    return (abs(body.quantity) * price).quantize(Decimal("0.01")) if price else None


def _match(s: Session, t: Transaction, owner_id: str) -> None:
    """A free transaction paired as it now stands (S1.7): cash linked with its other half in
    another of the owner's accounts; shares or coins moved, offered as a pair (S1.7.1).
    Run whenever one is made, or comes to match: its amount, day, kind or quantity changed, or
    its other half gone."""
    if t.transferId or t.deleted:
        return
    if t.instrumentId and t.kind in ("transfer-in", "transfer-out"):
        from ..bitcoin import transfers as pairs

        s.flush()
        pairs.propose(s, owner_id)
    else:
        repo.match_transfer(s, t, owner_id)


def _make(ctx, body: TxnRecord, txn_id: str):
    """A transaction made, with its lot, splits and tags; the save asks the closed-year
    question (S2.8) for it, as for every op."""
    s, c = ctx.s, ctx.caller
    a, held = access.account(s, c.id, body.accountId, "write")
    refuse_all(_check(s, body, body.kind, a.type))
    inst_id = _instrument(s, body, a)
    t = Transaction(
        id=txn_id,
        accountId=a.id,
        date=body.date,
        kind=body.kind,
        amount=body.amount,
        payee=(body.payee or "").strip() or None,
        payeeRaw=(body.payee or "").strip() or None,
        memo=body.memo,
        categoryId=body.categoryId,
        instrumentId=inst_id,
        quantity=body.quantity,
        price=body.price,
        fees=body.fees,
        dividendType=body.dividendType,
        lotMethod=a.lotMethod if body.kind in lots.DISPOSALS else None,
        contributionYear=body.contributionYear
        if body.contributionYear
        else (body.date.year if body.kind == "deposit" and atypes.retirement(a.type) else None),
        contributionSource=body.contributionSource,
        reimbursable=body.reimbursable,
        owedBy=(body.owedBy or "").strip() or None,
        deductible=body.deductible,
        cleared=body.cleared,
        createdById=c.id,
    )
    s.add(t)
    s.flush()
    typed = LotsSent(body.transferLots, body.quantity, body.date, body.costBasis)
    _write_lots(ctx, t, _made_rows(s, t, a, typed))
    _reinvested(ctx, t)
    if body.tagIds:
        tags.usable(s, c.id, body.tagIds)
        tags.set_on(s, "transaction", t.id, c.id, body.tagIds, c.id)
    _match(s, t, a.ownerId)
    s.flush()
    if inst_id:
        washes.recompute(s, a.ownerId)
    return t, a, held


def _editable(s: Session, c: Caller, txn_id: str, version: int) -> tuple[Transaction, Account, str]:
    """A transaction the caller writes, at the version they read."""
    t = s.get(Transaction, txn_id)
    if t is None or t.deleted:
        raise Problem(404, "not-found", "Not found")
    a, held = access.account(s, c.id, t.accountId, "write")
    if t.version != version:
        raise stale(shape(s, c.id, [t], {a.id: held})[0])
    return t, a, held


@router.get("/transactions/{txn_id}", response_model=TxnOut)
def get_transaction(txn_id: str, request: Request, c: Caller = Depends(caller)):
    """One transaction the caller can see: where a new one's Location leads (S13.8.4)."""
    with server(request).db.read(user=c.id) as s:
        t = s.get(Transaction, txn_id)
        if t is None or t.deleted:
            raise Problem(404, "not-found", "Not found")
        return _read_one(s, c, t)


def _read_one(s: Session, c: Caller, t: Transaction) -> TxnOut:
    """A transaction as one read gives it, with the budgets it is left out of: what a dialog's
    draft starts from (S12.15.1)."""
    a, held = access.account(s, c.id, t.accountId)
    out = shape(s, c.id, [t], {a.id: held})[0]
    out.leftOutOf = _left_out_of(s, c, t)
    return out


# The fields a change sets on the transaction itself.
CHANGED = (
    "date",
    "kind",
    "amount",
    "payee",
    "memo",
    "categoryId",
    "quantity",
    "price",
    "fees",
    "dividendType",
    "contributionYear",
    "contributionSource",
    "cleared",
    "reimbursable",
    "owedBy",
    "deductible",
)


# What a transaction an action made may still change: its notes, never its figures, which
# follow from the action (S2.4, S3.4).
NOTE_FIELDS = frozenset({"memo", "categoryId", "tagIds", "cleared"})


def _fixed_by_action(s: Session, t: Transaction) -> str | None:
    """Why a transaction a corporate action, an assignment or an exercise made keeps its
    figures, as its turned-off fields' tooltip says it (S9.8.9.2); None for one typed or read
    from a file as it is."""
    if t.kind in CORPORATE_KINDS:
        return "A corporate action's transaction changes only its memo, category, tags and mark."
    if t.reinvestmentId:
        return _reinvested_with(s, t)
    end = s.get(Transaction, t.optionTransactionId) if t.optionTransactionId else None
    if end is not None and end.kind in ("assign", "exercise"):
        return _made_by(s, end, "change")
    return None


def _fixed_refusal(s: Session, t: Transaction, what: str) -> str | None:
    """A change to `what` (its figures, its pairing) refused, as one statement: what can't be
    changed, of what, then why (R3.11); None for a transaction typed or read as it is."""
    if t.kind in CORPORATE_KINDS:
        return (
            f"Cannot change this transaction's {what}: a corporate action made it, so only its "
            "memo, category, tags and mark change."
        )
    if t.reinvestmentId:
        # The income row, named as the row the person sees: a dividend, or a sweep's interest
        # (`_reinvested`).
        row = "interest payment" if t.kind == "interest" else "dividend"
        return (
            f"Cannot change this {row}'s {what}: it came with {_reinvestment(s, t)}. Change the "
            f"reinvestment, and this {row} changes with it."
        )
    end = s.get(Transaction, t.optionTransactionId) if t.optionTransactionId else None
    if end is not None and end.kind in ("assign", "exercise"):
        return (
            f"Cannot change this trade's {what}: it came with {_ending(s, end)}. Change that "
            "instead."
        )
    return None


def _live_lots(s: Session, t: Transaction) -> list[Lot]:
    return list(
        s.scalars(
            ordered(select(Lot).where(Lot.transactionId == t.id, Lot.deleted == false()), "default")
        )
    )


def _change(ctx, t: Transaction, a: Account, body: TxnRecord, sent: set[str]) -> list[str]:
    """The fields `sent` set on a transaction, its lots following its trade; what changed."""
    s, c = ctx.s, ctx.caller
    fixed = _fixed_refusal(s, t, "figures")
    if fixed is not None and sent - NOTE_FIELDS:
        raise refuse(None, "made-by-an-action", fixed)
    # The record is the stored one with what was sent over it: a field not sent is as stored.
    kind = body.kind  # a blank kind is refused, never kept
    # An option trade is changed only from its contract, whatever is sent (S3.2).
    kind_sent = "kind" in sent or t.kind in OPTION_KINDS
    refuse_all(
        _check(
            s,
            body,
            kind,
            a.type,
            bool({"fees", "kind"} & sent),
            bool({"kind", "quantity"} & sent),
            kind_sent,
            sent,
        )
    )
    changed = []
    for f in CHANGED:
        if f in sent:
            value = getattr(body, f)
            if getattr(t, f) != value:
                setattr(t, f, value)
                changed.append(f)
    if "kind" in changed:
        # Made a sale: the account's method now is the one in force for it (S2.3).
        t.lotMethod = (t.lotMethod or a.lotMethod) if t.kind in lots.DISPOSALS else None
    freed = None
    if "amount" in changed or "date" in changed:
        freed = s.get(Transaction, t.transferId) if t.transferId else None
        repo.unlink_transfer(s, t)
        t.amountWas = None
    if {"amount", "date", "kind", "quantity"} & set(changed):
        # Changed to match another half, it is paired as one made so is (S1.7), shares moved by
        # their quantity (S1.7.1); the half it leaves, free again, too.
        _match(s, t, a.ownerId)
        if freed is not None:
            _match(s, freed, s.get(Account, freed.accountId).ownerId)
    typed = "transferLots" in sent and t.kind == "transfer-in"
    if (
        "kind" in changed
        or typed
        or (
            t.kind in ("buy", "reinvest", "reward")
            and {"quantity", "amount", "date", "price"} & set(changed)
        )
    ):
        # The lots follow the trade, its kind among what they follow: written as a new trade
        # of its kind would make them, keeping each lot's id where it has one (S2.2, S2.3).
        # Written from the record as it stands: lots sent as none arrive as one lot with the
        # basis the record still reads.
        typed_now = LotsSent(body.transferLots, t.quantity, t.date, body.costBasis)
        rows = _made_rows(s, t, a, typed_now)
        _write_lots(ctx, t, rows)
        if typed:
            changed.append("transferLots")
    elif t.kind == "transfer-in":
        live = _live_lots(s, t)
        # A lot whose day bought is known keeps it; one still missing it follows the day the
        # shares arrived.
        for lot in live:
            if lot.acquiredMissing:
                lot.quantity, lot.acquiredOn = abs(t.quantity), t.date
        if "costBasis" in sent:
            # Its basis is its lots' (S2.2): typed one by one, each takes its own.
            if len(live) != 1 or not live[0].acquiredMissing:
                raise refuse("costBasis", "basis-on-lots", "Must have the basis typed on each lot.")
            live[0].costBasis, live[0].basisMissing = body.costBasis, body.costBasis is None
            changed.append("costBasis")
    if {"kind", "amount", "date", "dividendType"} & set(changed):
        _reinvested(ctx, t)
    if "tagIds" in sent:
        tags.usable(s, c.id, body.tagIds)
        tags.set_on(s, "transaction", t.id, c.id, body.tagIds, c.id)
    return changed


def _changed(s: Session, c: Caller, a: Account, fields: list[str]) -> None:
    if fields and fields != ["cleared"]:
        activity.record(
            s,
            "transaction.updated",
            actor=c.id,
            subject_kind="account",
            subject_id=a.id,
            owner=a.ownerId,
            detail={"fields": fields, "count": 1},
        )


def _made_by(s: Session, end: Transaction, what: str) -> str:
    """Why a trade an assignment or exercise made isn't changed alone, as its tooltip says it
    (S3.4, S9.8.9.2)."""
    end_ = ", and this goes with it." if what == "delete" else "."
    return f"This trade came with {_ending(s, end)}: {what} that{end_}"


def _ending(s: Session, end: Transaction) -> str:
    """The assignment or exercise a trade came with, by its contract and day, so it is found
    in the register (S3.4): "the assignment of MSFT 16 Oct 26 480 P on Oct 1, 2026"."""
    inst = s.get(Instrument, end.instrumentId)
    word = "assignment" if end.kind == "assign" else "exercise"
    when = f"{end.date:%b} {end.date.day}, {end.date.year}"
    return f"the {word} of {options.shown(inst.symbol)} on {when}"


def delete_txn(ctx, t: Transaction, a: Account) -> None:
    """A transaction deleted, with what goes with it: an assignment's stock trades, a split's
    or a corporate action's adjustments undone, the action it was made from. One that would
    leave a later trade to open meeting its contract held the other way is refused (S3.2)."""
    from .options import kept_one_way

    s, c = ctx.s, ctx.caller
    kept_one_way(ctx, t)
    if t.kind in ("split", "option-adjust"):
        from ..options import adjust

        adjust.undo(s, c.id, t)
    if t.kind in ("symbol-change", "spin-off", "merger"):
        from .. import corporate

        corporate.undo(s, c.id, t)
    if t.corporateActionId:
        # The action it was made from goes with it (S2.4).
        action = s.get(CorporateAction, t.corporateActionId)
        if action is not None and not action.deleted:
            action.mark_deleted(c.id)
    end = s.get(Transaction, t.optionTransactionId) if t.optionTransactionId else None
    if end is not None and end.kind in ("assign", "exercise") and not end.deleted:
        raise refuse(
            None,
            "made-by-an-assignment",
            f"Cannot delete this trade: it came with {_ending(s, end)}; delete that, and this "
            "goes with it.",
        )
    if t.kind in ("assign", "exercise"):
        # Its stock trades and the deliverable's cash go with it (S3.4); the dialog asks.
        for leg in s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.optionTransactionId == t.id, Transaction.deleted == false()
                ),
                "oldest first",
            )
        ):
            repo.unlink_transfer(s, leg)
            leg.mark_deleted(c.id)
    freed = s.get(Transaction, t.transferId) if t.transferId else None
    repo.unlink_transfer(s, t)
    t.mark_deleted(c.id)
    if freed is not None:
        # The other half, free again, pairs with another that matches it (S1.7).
        s.flush()
        _match(s, freed, s.get(Account, freed.accountId).ownerId)
    elif t.instrumentId and t.kind in ("transfer-in", "transfer-out"):
        # A pair proposed goes with either side, and the side left is proposed with another
        # that matches it, as it would have been had this one never been (S1.7.1).
        from ..bitcoin import transfers as pairs

        s.flush()
        pairs.propose(s, a.ownerId)
    if t.instrumentId:
        s.flush()
        washes.recompute(s, a.ownerId)
    activity.record(
        s,
        "transaction.deleted",
        actor=c.id,
        subject_kind="account",
        subject_id=a.id,
        owner=a.ownerId,
        detail={"count": 1},
    )


def _checked(body: Ticked) -> None:
    if body.result is not None and body.ids:
        raise refuse("ids", "ids-or-result", "The rows ticked, or a result: not both.", 400)
    if len(body.ids) > 1000:
        raise refuse("ids", "too-many", "At most 1,000 at a time.")


def _ticked(s: Session, c: Caller, body: Ticked):
    """The rows ticked, each with its account, oldest first: every row a result held that the
    caller may change but those unticked, or the rows named, each refused unless the caller
    may change it."""
    if body.result is not None:
        r = body.result
        writable = {a.id: p for a, p in access.accounts(s, c.id) if p.writable}
        q = held(r.filters().query(s, c, writable), r.cursorToken)
        if r.unticked:
            q = q.where(Transaction.id.not_in(r.unticked))
    else:
        q = select(Transaction).where(Transaction.id.in_(body.ids), Transaction.deleted == false())
    for t in s.scalars(ordered(q, "oldest first")):
        a, _ = access.account(s, c.id, t.accountId, "write")
        yield t, a


@router.post("/transactions/categorize", response_model=Done)
def categorize(body: Categorize, request: Request, c: Caller = Depends(caller)):
    """Bulk categorize (S12.2.3): the rows ticked, or every row of a result but those unticked
    (S12.20.10), of those the caller may change; Activity says how many, never which amounts."""
    _checked(body)
    srv = server(request)
    with srv.db.tx(user=c.id) as s:
        if body.categoryId:
            cat = s.get(Category, body.categoryId)
            if cat is None or cat.deleted:
                raise refuse("categoryId", "category-unknown", "Must be a category from the list.")
        per_account: dict[str, int] = {}
        for t, a in _ticked(s, c, body):
            if t.categoryId != body.categoryId:
                t.categoryId = body.categoryId
                per_account[a.id] = per_account.get(a.id, 0) + 1
        for aid, n in per_account.items():
            a = s.get(Account, aid)
            activity.record(
                s,
                "transaction.categorized",
                actor=c.id,
                subject_kind="account",
                subject_id=aid,
                owner=a.ownerId,
                detail={"fields": ["category"], "count": n},
            )
    if per_account:
        srv.events.publish("saved", users=[c.id])  # as a save does (S12.6)
    return Done(changed=sum(per_account.values()))


@router.post("/transactions/attach", response_model=Done)
def attach(body: Attach, request: Request, c: Caller = Depends(caller)):
    """Documents already uploaded, attached to the rows ticked, or every row of a result but
    those unticked, of those the caller may change (S12.2.3, S9.3): Transactions upload none.
    A document on a row already is left as it is; `changed` counts the rows given one, and
    Activity says how many documents went on how many rows, per account."""
    _checked(body)
    srv = server(request)
    with srv.db.tx(user=c.id) as s:
        chosen = [
            documents.to_attach(s, c.id, rid, "documentIds")
            for rid in dict.fromkeys(body.documentIds)
        ]
        per_account: dict[str, int] = {}
        for t, a in _ticked(s, c, body):
            made = 0
            for r in chosen:
                have = by_key(s, DocumentLink, documentId=r.id, kind="transaction", itemId=t.id)
                if have is None or have.deleted:
                    documents.link(s, c.id, r, "transaction", t.id, ids.new_id("DcLnk"))
                    made += 1
            if made:
                per_account[a.id] = per_account.get(a.id, 0) + 1
        for aid, n in per_account.items():
            a = s.get(Account, aid)
            activity.record(
                s,
                "documents.attached",
                actor=c.id,
                subject_kind="account",
                subject_id=aid,
                owner=a.ownerId,
                detail={"documents": len(chosen), "count": n},
            )
    if per_account:
        srv.events.publish("saved", users=[c.id])  # as a save does (S12.6)
        for r in chosen:
            srv.events.publish("document", {"id": r.id}, users=[c.id])
    return Done(changed=sum(per_account.values()))


@router.post("/transactions/{txn_id}/both-real", response_model=TxnOut)
def both_real(txn_id: str, request: Request, c: Caller = Depends(caller)):
    """Two identical rows on one day, or two a file gave one id: the answer *both real* is
    kept (S1.11.5), on the rows of each group of possible duplicates the row is in, as the
    reconcile view groups them, and no others."""
    from ..ledger import reconcile

    with server(request).db.tx(user=c.id) as s:
        t = s.get(Transaction, txn_id)
        if t is None or t.deleted:
            raise Problem(404, "not-found", "Not found")
        a, held = access.account(s, c.id, t.accountId, "write")
        txns = list(
            s.scalars(
                ordered(
                    select(Transaction).where(
                        Transaction.accountId == t.accountId, Transaction.deleted == false()
                    ),
                    "oldest first",
                )
            )
        )
        twins = {i for group in reconcile.duplicates(txns) if t.id in group for i in group}
        for x in txns:
            if x.id in twins:
                x.duplicateAnswer = "both-real"
        s.flush()
        return shape(s, c.id, [t], {a.id: held})[0]


@router.post("/transactions/{txn_id}/keep", response_model=TxnOut)
def keep_off_chain(
    txn_id: str, request: Request, c: Caller = Depends(caller), version: int = Depends(if_match)
):
    """Keep a bitcoin transaction the explorer or node no longer has: its mark is cleared
    (S1.6.2.7). Deleting it is the usual delete."""
    with server(request).db.tx(user=c.id) as s:
        # Keeping it changes no figure, so a reconciled period isn't asked about.
        t, a, held = _editable(s, c, txn_id, version)
        if t.offChainAt is None:
            raise refuse(None, "on-chain", "Not off the chain: it is still on it.")
        t.offChainAt, t.offChainMissedAt, t.offChainKeptAt = None, None, clock.now()
        s.flush()
        return shape(s, c.id, [t], {a.id: held})[0]


# ---------- transactions and their splits in a dialog's draft (S12.15, S13.8.11) ----------


def _set_of():
    """A set held by the record, sent as what to add and take away (S13.8.11.1)."""
    # Runs at import, in `TxnRecord`'s body: mutmut can't put a change of it in force;
    # `test_a_records_sets_are_lists_of_distinct_ids_none_by_default` holds what it builds.
    return Field(default_factory=list, json_schema_extra={"uniqueItems": True})  # pragma: no mutate


class TransferLot(Model):
    """One lot shares moved in arrive as (S2.2): when it was bought, and its basis."""

    acquiredOn: dt.date
    quantity: Quantity
    costBasis: Money | None = None


class TxnRecord(Model):
    """A transaction as a draft saves it: its splits are records of their own (`Split`), so
    each keeps its id, and with it what pays it back (S2.9). `symbol` names a new trade's
    instrument; `leftOutOf` lists the budgets it is left out of (S7.3.5)."""

    accountId: IdOf("Acct")  # type: ignore[valid-type]
    date: dt.date
    kind: str = "withdrawal"
    amount: Money
    payee: str | None = None
    memo: str | None = None
    categoryId: IdOf("Cat") | None = None  # type: ignore[valid-type]
    symbol: str | None = None
    instrumentId: IdOf("Instr") | None = None  # type: ignore[valid-type]
    quantity: Quantity | None = None
    price: Quantity | None = None
    fees: Money | None = None
    dividendType: str | None = None
    contributionYear: int | None = None
    contributionSource: str | None = None
    costBasis: Money | None = None
    # Shares moved in, lot by lot, each with the day it was bought (S2.2); none given, one lot
    # whose day bought is missing until it is.
    transferLots: list[TransferLot] | None = None
    reimbursable: Money | None = None
    owedBy: str | None = None
    # A contribution to a traditional IRA (S8.6): deductible or not, null until decided; with
    # splits, each part's instead.
    deductible: bool | None = None
    cleared: bool = False
    tagIds: list[IdOf("Tag")] = _set_of()  # type: ignore[valid-type]  # those the saver sees (S2.6.1)
    leftOutOf: list[IdOf("Bdgt")] = _set_of()  # type: ignore[valid-type]
    splitRatio: Quantity | None = None  # a split's new shares for each one held (S2.4)
    # An option trade's contract (S3.2), `symbol` its underlying: made with the trade.
    right: str | None = None  # call or put
    strike: Quantity | None = None
    expiry: dt.date | None = None
    multiplier: int | None = None  # shares a contract: 100 unless typed
    # The other half of a transfer (S1.7): one of the same save, or a free one already
    # recorded, such as a loan payment's bank transaction (S1.9.3); changed, a match made by
    # hand, or none to undo one.
    transferWithId: IdOf("Txn") | None = None  # type: ignore[valid-type]


class SplitRecord(Model):
    """A part of a transaction's amount with its own category (S2.6), as a draft saves it."""

    transactionId: IdOf("Txn")  # type: ignore[valid-type]
    categoryId: IdOf("Cat") | None = None  # type: ignore[valid-type]
    amount: Money
    memo: str | None = None
    reimbursable: Money | None = None  # to be paid back (S2.9)
    owedBy: str | None = None
    deductible: bool | None = None  # a traditional IRA contribution's part (S8.6)


class LotPickRecord(Model):
    """How much of a lot a sale takes, picked (S2.3, specific identification), as a draft
    saves it: a record of its own, kept with the sale."""

    saleId: IdOf("Txn")  # type: ignore[valid-type]
    lotId: IdOf("Lot")  # type: ignore[valid-type]
    quantity: Quantity


def _left_out_of(s: Session, c: Caller, t: Transaction) -> list[str]:
    """The budgets the caller sees that leave the transaction out."""
    from ..store.entities.budgets import Budget, BudgetLeaveOut

    seen = {b.id for b, _ in access.listing(s, Budget, c.id, sorting="default")}
    return sorted(
        x.budgetId
        for x in s.scalars(
            ordered(
                select(BudgetLeaveOut).where(
                    BudgetLeaveOut.transactionId == t.id, BudgetLeaveOut.deleted == false()
                ),
                "default",
            )
        )
        if x.budgetId in seen
    )


def _set_left_out(s: Session, c: Caller, t: Transaction, was: list[str], now: list[str]):
    """Leave the transaction out of budgets, or count it again: each a budget the caller
    writes that counts its account (S7.3.5)."""
    from .. import budgets
    from ..store.entities.budgets import BudgetLeaveOut

    errors = []
    for budget_id in sorted(set(was) ^ set(now)):
        out = budget_id in now
        try:
            b, _ = access.budget(s, c.id, budget_id, "write")
        except Problem:
            errors.append(FieldError("leftOutOf", "budget-unknown", "Not a budget you can change."))
            continue
        if t.accountId not in budgets.account_ids(s, b, c.id, t.date):
            errors.append(FieldError("leftOutOf", "not-in-budget", f"{b.name} does not count it."))
            continue
        row = s.get(BudgetLeaveOut, (b.id, t.id))
        if out and row is None:
            s.add(BudgetLeaveOut(budgetId=b.id, transactionId=t.id, createdAt=clock.now()))
        elif out and row.deleted:
            row.restore()
        elif not out and row is not None and not row.deleted:
            row.mark_deleted(c.id)
        activity.record(
            s,
            "budget.left-out" if out else "budget.counted-again",
            actor=c.id,
            subject_kind="budget",
            subject_id=b.id,
            owner=b.ownerId,
        )
    refuse_all(errors)


def _reconciled(ctx, t: Transaction) -> None:
    """A transaction in a reconciled period changes only once that is confirmed (S2.7)."""
    r = ctx.s.get(Reconciliation, t.reconciliationId) if t.reconciliationId else None
    if r is not None and r.finishedAt is not None:
        a = ctx.s.get(Account, t.accountId)
        when = f"{r.statementDate:%b} {r.statementDate.day}, {r.statementDate.year}"
        ctx.ask(
            "reconciled-period",
            f"It is in a reconciled period of {a.name} (statement of {when}).",
        )


def _parts_add_up(ctx, t: Transaction) -> None:
    """Once every op is in: a split transaction's parts add up to it, and it has no category
    of its own (S2.6); it is marked to be paid back whole or by its parts, never both (S2.9);
    a deductible mark is on a traditional IRA contribution, on its parts when it has them
    (S8.6)."""

    def check() -> None:
        if t.deleted:
            return
        parts = list(
            ctx.s.scalars(
                ordered(
                    select(Split).where(Split.transactionId == t.id, Split.deleted == false()),
                    "default",
                )
            )
        )
        _deductible_fits(ctx.s, t, parts)
        if not parts:
            return
        if t.reimbursable is not None and any(x.reimbursable is not None for x in parts):
            raise refuse(
                "reimbursable",
                "reimbursable-twice",
                "Must be paid back whole or by its parts, never both.",
            )
        if sum((x.amount for x in parts), Decimal(0)) != t.amount:
            raise refuse(
                "splits", "splits-unbalanced", "The parts must add up to the transaction's amount."
            )
        t.categoryId = None

    ctx.verify(f"splits:{t.id}", check)


def _deductible_fits(s: Session, t: Transaction, parts: list[Split]) -> None:
    """Only the owner's own contribution to a traditional IRA is deductible or not (S8.6), and
    a split one is marked part by part."""
    from ..taxes import retirement as moves

    marked = [t.deductible, *(x.deductible for x in parts)]
    if all(m is None for m in marked):
        return
    a = s.get(Account, t.accountId)
    if a.type != "ira" or moves.classify(s, t, a) != "employee":
        refuse_all(not_of_kind({"deductible": True}))
    if parts and t.deductible is not None:
        raise refuse(
            "deductible", "deductible-on-parts", "Not here: split, each part is marked instead."
        )


def _txn_create(ctx, record_id: str, body: TxnRecord) -> None:
    if body.kind in options.ACTIONS:
        from .options import make_trade

        t = make_trade(ctx, record_id, body)
    else:
        from .options import moved

        t, a, _ = _make(ctx, body, record_id)
        moved(ctx, t)
        if t.kind == "adjustment":
            # A difference accepted as an adjustment shows as such in Activity, with its note
            # and never its amount (S1.11.4, R3.8).
            activity.record(
                ctx.s,
                "account.balance-adjusted",
                actor=ctx.caller.id,
                subject_kind="account",
                subject_id=a.id,
                owner=a.ownerId,
                detail={"note": t.memo.strip()},  # required of an adjustment
            )
    ctx.notes.setdefault("transactions-made", set()).add(t.id)
    if body.leftOutOf:
        _set_left_out(ctx.s, ctx.caller, t, [], body.leftOutOf)
    if body.transferWithId:
        _transfer_with(ctx, t, body.transferWithId)
    _parts_add_up(ctx, t)
    _within_loan(ctx, t)
    _within_open(ctx, t)


def _within_loan(ctx, t: Transaction) -> None:
    """Once every op is in: a loan's payment or draw dated before the loan starts is a date
    mistyped, refused rather than read as anything (S1.9.3)."""

    def check() -> None:
        a = ctx.s.get(Account, t.accountId)
        row = loans.loan_of(ctx.s, a) if a is not None and loans.is_loan(a.type) else None
        if row is None or t.deleted or t.amount == 0 or t.date >= row.startDate:
            return
        what = "payment" if t.amount > 0 else "draw"
        raise refuse("date", "date-before-loan", loans.before_start(what, row.startDate))

    ctx.verify(f"within-loan:{t.id}", check)


def _within_open(ctx, t: Transaction) -> None:
    """Once every op is in: a closed account has no money moving after the day it closed, so
    a transaction dated later is refused at its date (S1.2)."""

    def check() -> None:
        closed = ctx.s.get(Account, t.accountId).closedOn
        if t.deleted or closed is None or t.date <= closed:
            return
        raise refuse("date", "date-after-closing", repo.closed_after(closed))

    ctx.verify(f"within-open:{t.id}", check)


def _stays_given(ctx, t: Transaction) -> None:
    """Once every op is in: money in that a budget gives to a reserve or keeps as the account's
    own stays money in while any of it is, as giving it needs it to be (S7.10.4, S7.10.5)."""

    def check() -> None:
        if t.deleted or t.amount > 0:
            return
        from ..budgets import reserves

        with scoping.as_server(ctx.s, "whether a budget gives any of it (S7.10.5)", False) as srv:
            given = reserves.given_of(srv, t.id)
        if given:
            raise refuse(
                "amount", "amount-given", "Must stay money in: part of it is given in a budget."
            )

    ctx.verify(f"stays-given:{t.id}", check)


def _transfer_with(ctx, t: Transaction, other_id: str) -> None:
    """Once every op is in: the transaction paired with the other half it names, in place of
    any match made by itself (S1.7). The other is one of this save's, or free: a transfer
    already matched elsewhere stays as it is."""

    def pair() -> None:
        made = ctx.notes.get("transactions-made", set())
        other = ctx.s.get(Transaction, other_id)
        if other is None or other.deleted or other.id == t.id:
            raise refuse("transferWithId", "transaction-unknown", "No such transaction.")
        access.account(ctx.s, ctx.caller.id, other.accountId, "write")
        if other.transferId not in (None, t.id) and other.id not in made:
            raise refuse("transferWithId", "transfer-taken", "That transaction is not free.")
        if other.accountId == t.accountId or other.instrumentId or t.instrumentId:
            raise refuse("transferWithId", "not-a-transfer", "Must be between two accounts.")
        if other.amount != -t.amount:
            raise refuse(
                "amount",
                "amount-mismatch",
                "Must have amounts that match: the two halves differ.",
            )
        repo.unlink_transfer(ctx.s, t)
        repo.unlink_transfer(ctx.s, other)
        t.transferId, other.transferId = other.id, t.id

    ctx.verify(f"transfer:{t.id}", pair)


def _txn_editable(ctx, record_id: str) -> Transaction:
    """Read for a change: one who only sees the account may still leave it out of a budget
    they write; anything else needs the account's write (checked by the update)."""
    t = ctx.s.get(Transaction, record_id)
    if t is None or t.deleted:
        raise Problem(404, "not-found", "Not found")
    access.account(ctx.s, ctx.caller.id, t.accountId)
    return t


def _lots_of(s: Session, t: Transaction) -> list[TransferLot] | None:
    """A transfer-in's lots as typed; none while its day bought is missing."""
    return _typed_lots(
        s.scalars(
            ordered(select(Lot).where(Lot.transactionId == t.id, Lot.deleted == false()), "default")
        )
    )


def _typed_lots(rows) -> list[TransferLot] | None:
    """Shares moved in, lot by lot as typed (S2.2), oldest first and then in the order made;
    none while their day bought is missing (none typed)."""
    rows = list(rows)
    if not rows or any(x.acquiredMissing for x in rows):
        return None
    return [TransferLot(acquiredOn=x.acquiredOn, quantity=x.quantity, costBasis=x.costBasis)
            for x in sorted(rows, key=sort_key(Lot))]  # fmt: skip


def _basis_moved_in(s: Session, t: Transaction) -> Decimal | None:
    """Shares moved in: their basis, their lots' together; missing while any lot's is."""
    bases = [x.costBasis for x in _live_lots(s, t)]
    return None if not bases or None in bases else sum(bases)


def _txn_current(ctx, t: Transaction) -> dict:
    inst = ctx.s.get(Instrument, t.instrumentId) if t.instrumentId else None
    return {
        "accountId": t.accountId,
        "symbol": inst.symbol if inst else None,
        "instrumentId": t.instrumentId,
        "costBasis": _basis_moved_in(ctx.s, t) if t.kind == "transfer-in" else None,
        "transferLots": _lots_of(ctx.s, t) if t.kind == "transfer-in" else None,
        "tagIds": tags.ids_of(ctx.s, "transaction", ctx.caller.id, t.id),
        "leftOutOf": _left_out_of(ctx.s, ctx.caller, t),
        "transferWithId": t.transferId,
        "splitRatio": t.splitRatio,
        **{f: getattr(t, f) for f in CHANGED},
    }


def _txn_update(ctx, t: Transaction, body: TxnRecord) -> None:
    current = _txn_current(ctx, t)
    sent = {f for f in TxnRecord.model_fields if getattr(body, f) != current.get(f)}
    # One who only reads it may take their own private tags off it, and nothing more of its
    # tags (S2.6.1); any other change still needs the account's write, below.
    if "tagIds" in sent and tags.own_taken_off(
        ctx.s, ctx.caller.id, current["tagIds"], body.tagIds
    ):
        held = access.perms(ctx.s, Transaction, t.id, ctx.caller.id)
        if held is not None and not held.writable:
            tags.set_on(ctx.s, "transaction", t.id, ctx.caller.id, body.tagIds, ctx.caller.id)
            sent.discard("tagIds")
    fixed_fields = ("accountId", "symbol", "instrumentId", "splitRatio", "right", "strike",
                    "expiry", "multiplier")  # fmt: skip
    for fixed in fixed_fields:
        if fixed in sent:
            raise refuse(
                fixed, "transaction-fixed", "Cannot change a transaction's account or holding."
            )
    if "transferWithId" in sent:
        # What an action made keeps its pairing as it keeps its figures: a corporate action's
        # legs are never let go of each other, and none of it is paired with another (S2.4.7,
        # S2.5.1, S3.4).
        fixed = _fixed_refusal(ctx.s, t, "pairing")
        if fixed is not None:
            raise refuse("transferWithId", "made-by-an-action", fixed)
        access.account(ctx.s, ctx.caller.id, t.accountId, "write")
        # Paired or let go, each half counts as a transfer or not: a reconciled period of
        # either asks first (S1.11.6).
        for half_id in (t.id, t.transferId, body.transferWithId):
            half = ctx.s.get(Transaction, half_id) if half_id else None
            if half is not None and not half.deleted:
                _reconciled(ctx, half)
        if body.transferWithId:
            _transfer_with(ctx, t, body.transferWithId)
        else:
            # Sent as none, it was paired: `sent` holds only what differs from the stored pair.
            halves = (t, ctx.s.get(Transaction, t.transferId))
            repo.unlink_transfer(ctx.s, t)
            if t.instrumentId:
                # Shares moved in kind carry their lots, and the wash sales resting on them,
                # across the pair (S3.8.4): let go, each half's household works its wash sales
                # out again, as deleting a half does (#952).
                ctx.s.flush()
                for owner in dict.fromkeys(ctx.s.get(Account, h.accountId).ownerId for h in halves):
                    washes.recompute(ctx.s, owner)
    if sent - {"leftOutOf", "transferWithId"}:
        a, _ = access.account(ctx.s, ctx.caller.id, t.accountId, "write")
        _reconciled(ctx, t)
        changed = _change(ctx, t, a, body, sent)
        if {"kind", "quantity", "date"} & set(changed):
            from .options import moved

            moved(ctx, t)
        _changed(ctx.s, ctx.caller, a, changed)
        ctx.s.flush()
        if t.instrumentId:
            washes.recompute(ctx.s, a.ownerId)
    if "leftOutOf" in sent:
        _set_left_out(ctx.s, ctx.caller, t, current["leftOutOf"], body.leftOutOf)
    _parts_add_up(ctx, t)
    if "date" in sent or "amount" in sent:
        _within_loan(ctx, t)
    if "date" in sent:
        _within_open(ctx, t)
    if "amount" in sent:
        _stays_given(ctx, t)


def _txn_delete(ctx, t: Transaction) -> None:
    a, _ = access.account(ctx.s, ctx.caller.id, t.accountId, "write")
    # A typed reinvestment and its income row are one action: deleting either deletes both
    # (S2.4.8).
    both = [t, *_reinvestment_half(ctx.s, t)]
    for x in both:
        _reconciled(ctx, x)
        _picks_dropped(ctx, {}, {lot.id for lot in _live_lots(ctx.s, x)}, x)
    for x in both:
        delete_txn(ctx, x, a)


def _income_of(s: Session, t: Transaction) -> Transaction | None:
    """A typed reinvestment's income row, while it has one."""
    return s.scalars(
        select(Transaction).where(
            Transaction.reinvestmentId == t.id, Transaction.deleted == false()
        )
    ).first()


def _reinvestment_half(s: Session, t: Transaction) -> list[Transaction]:
    """The other half of a typed reinvestment, from either half; none for any other."""
    if t.reinvestmentId:
        other = s.get(Transaction, t.reinvestmentId)
        return [other] if other is not None and not other.deleted else []
    income = _income_of(s, t) if t.kind == "reinvest" else None
    return [income] if income is not None else []


def _reinvested(ctx, t: Transaction) -> None:
    """A typed reinvestment is its income plus the buy (S2.5), kept as the one action typed
    (S2.4.8): its income row, cash in, of its day, holding and dividend type, made with it and
    changed with it, so its cash nets to none; gone once it is no longer a reinvestment.
    A sweep's income reinvested is interest; a money market fund's, as any other fund's, a
    dividend. One read from a broker's file is its transaction alone: the file brings its
    income."""
    s = ctx.s
    income = _income_of(s, t)
    if t.kind != "reinvest" or t.importId is not None:
        if income is not None:
            _reconciled(ctx, income)
            income.mark_deleted(ctx.caller.id)
        return
    if t.amount > 0:
        # The buy is money out, and the income what it spent: a reinvestment bringing cash in
        # would be income below none (R3.11).
        raise refuse("amount", "amount-sign", "Must be negative: a reinvestment is money out.")
    inst = s.get(Instrument, t.instrumentId) if t.instrumentId else None
    interest = inst is not None and inst.instrumentClass == "cash"
    kind = "interest" if interest else "dividend"
    if income is None:
        income = Transaction(
            id=ids.new_id("Txn"),
            accountId=t.accountId,
            reinvestmentId=t.id,
            payee=t.payee,
            payeeRaw=t.payeeRaw,
            memo=t.memo,
            cleared=t.cleared,
            createdById=ctx.caller.id,
            date=t.date,
            kind=kind,
            amount=-t.amount,
        )
        s.add(income)
    else:
        _reconciled(ctx, income)
        income.date, income.kind, income.amount = t.date, kind, -t.amount
    income.instrumentId = t.instrumentId
    income.dividendType = None if interest else t.dividendType
    s.flush()


def _reinvested_with(s: Session, income: Transaction) -> str:
    """Why a reinvestment's income row keeps its figures: they are the reinvestment's, as its
    tooltip says it (S9.8.9.2)."""
    return f"This came with {_reinvestment(s, income)}: change that, and this changes with it."


def _reinvestment(s: Session, income: Transaction) -> str:
    """The reinvestment an income row came with: "the reinvestment of VXUS on Sep 4, 2026"."""
    buy = s.get(Transaction, income.reinvestmentId)
    inst = s.get(Instrument, buy.instrumentId) if buy is not None and buy.instrumentId else None
    what = f" of {options.shown(inst.symbol)}" if inst is not None else ""
    when = f" on {buy.date:%b} {buy.date.day}, {buy.date.year}" if buy is not None else ""
    return f"the reinvestment{what}{when}"


def _split_txn(ctx, txn_id: str) -> tuple[Transaction, Account]:
    """The split's transaction, written by the caller and not a trade. The save has found it,
    live and seen by the caller, before a part's record is read (S13.8.11)."""
    t = ctx.s.get(Transaction, txn_id)
    a, _ = access.account(ctx.s, ctx.caller.id, t.accountId, "write")
    if t.instrumentId:
        raise refuse("transactionId", "split-trade", "A trade is not split across categories.")
    return t, a


def _split_checked(ctx, body: SplitRecord) -> tuple[Transaction, Account]:
    t, a = _split_txn(ctx, body.transactionId)
    errors = _check_reimbursable(body)
    if body.categoryId:
        cat = ctx.s.get(Category, body.categoryId)
        if cat is None or cat.deleted:
            errors.append(
                FieldError("categoryId", "category-unknown", "Must be a category from the list.")
            )
    refuse_all(errors)
    return t, a


def _split_values(body: SplitRecord) -> dict:
    return {
        "categoryId": body.categoryId,
        "amount": body.amount,
        "memo": body.memo,
        "reimbursable": body.reimbursable,
        "owedBy": (body.owedBy or "").strip() or None,
        "deductible": body.deductible,
    }


def _split_create(ctx, record_id: str, body: SplitRecord) -> None:
    t, _ = _split_checked(ctx, body)
    _reconciled(ctx, t)
    # After every part the transaction has had, so a save's parts keep the order they came in
    # (S2.6): its creates are made in the order the browser sent them.
    last = ctx.s.scalar(select(func.max(Split.position)).where(Split.transactionId == t.id))
    position = 0 if last is None else last + 1
    ctx.s.add(Split(id=record_id, transactionId=t.id, position=position, **_split_values(body)))
    _parts_add_up(ctx, t)


def _split_editable(ctx, record_id: str) -> Split:
    sp = ctx.s.get(Split, record_id)
    if sp is None or sp.deleted:
        raise Problem(404, "not-found", "Not found")
    _split_txn(ctx, sp.transactionId)
    return sp


SPLIT_FIELDS = ("categoryId", "amount", "memo", "reimbursable", "owedBy", "deductible")


def _split_current(ctx, sp: Split) -> dict:
    return {"transactionId": sp.transactionId, **{f: getattr(sp, f) for f in SPLIT_FIELDS}}


def _split_update(ctx, sp: Split, body: SplitRecord) -> None:
    """In place, so what pays the part back stays paired with it (S2.9)."""
    if body.transactionId != sp.transactionId:
        raise refuse("transactionId", "split-fixed", "Cannot move a part to another transaction.")
    t, _ = _split_checked(ctx, body)
    _reconciled(ctx, t)
    for f, v in _split_values(body).items():
        setattr(sp, f, v)
    _parts_add_up(ctx, t)


def _split_read(sp: Split) -> SplitOut:
    return SplitOut(id=sp.id, version=sp.version, **{f: getattr(sp, f) for f in SPLIT_FIELDS})


def _split_delete(ctx, sp: Split) -> None:
    """Its pairings go with it (schema.md §4)."""
    t, _ = _split_txn(ctx, sp.transactionId)
    _reconciled(ctx, t)
    sp.mark_deleted(ctx.caller.id)
    _parts_add_up(ctx, t)


# ---- a sale's lots, picked (S2.3) ----


def _pick_sale(ctx, sale_id: str) -> tuple[Transaction, Account]:
    """The pick's sale, written by the caller."""
    t = ctx.s.get(Transaction, sale_id)
    if t is None or t.deleted:
        raise refuse("saleId", "transaction-unknown", "No such transaction.")
    a, _ = access.account(ctx.s, ctx.caller.id, t.accountId, "write")
    if t.kind != "sell" or not t.instrumentId:
        raise refuse("saleId", "pick-not-a-sale", "Not a sale: lots are picked for a sale.")
    return t, a


def _pick_checked(ctx, body: LotPickRecord) -> tuple[Transaction, Account]:
    t, a = _pick_sale(ctx, body.saleId)
    lot = ctx.s.get(Lot, body.lotId)
    # A lot of the sale's account, or one its shares carried in from another (S1.7.1): held
    # here on the sale's day either way.
    if (
        lot is None
        or lot.deleted
        or lot.instrumentId != t.instrumentId
        or (
            lot.accountId != t.accountId
            and lot.id not in {x.lotId for x in lot_choices(ctx.s, a, t.date, t.id)}
        )
    ):
        raise refuse("lotId", "lot-unknown", "Must be a lot of this holding.")
    if body.quantity <= 0:
        raise refuse("quantity", "quantity-not-positive", "Must be more than none.")
    _picks_fit(ctx, t, a)
    return t, a


def _picks_fit(ctx, t: Transaction, a: Account) -> None:
    """Once every op is in: the lots picked come to no more than the sale, each to no more
    than the lot held that day; then the household's wash sales are worked out again."""

    def check() -> None:
        if t.deleted:
            return
        picks = list(
            ctx.s.scalars(
                ordered(
                    select(LotPick).where(LotPick.saleId == t.id, LotPick.deleted == false()),
                    "default",
                )
            )
        )
        if picks and _rest_by(t.lotMethod, ctx.s.get(Instrument, t.instrumentId)) == "average":
            # A fund's or coin's shares sold at average cost are one pool: none to pick (S2.3).
            raise refuse("lotId", "picks-averaged", "Sold at average cost: no lots to pick.")
        if sum((p.quantity for p in picks), Decimal(0)) > abs(t.quantity or 0):
            raise refuse(
                "quantity", "picks-over", "Too much: the lots picked come to more than the sale."
            )
        held = {c.lotId: c.quantity for c in lot_choices(ctx.s, a, t.date, t.id)}
        for p in picks:
            if p.quantity > held.get(p.lotId, Decimal(0)):
                raise refuse("quantity", "pick-over", "Too much: more than the lot held that day.")
        washes.recompute(ctx.s, a.ownerId)

    ctx.verify(f"picks:{t.id}", check)


def _pick_create(ctx, record_id: str, body: LotPickRecord) -> None:
    _pick_checked(ctx, body)
    ctx.s.add(
        LotPick(
            id=record_id,
            saleId=body.saleId,
            lotId=body.lotId,
            quantity=body.quantity,
            createdAt=clock.now(),
        )
    )


def _pick_editable(ctx, record_id: str) -> LotPick:
    p = ctx.s.get(LotPick, record_id)
    if p is None or p.deleted:
        raise Problem(404, "not-found", "Not found")
    _pick_sale(ctx, p.saleId)
    return p


def _pick_current(ctx, p: LotPick) -> dict:
    return {"saleId": p.saleId, "lotId": p.lotId, "quantity": p.quantity}


def _pick_update(ctx, p: LotPick, body: LotPickRecord) -> None:
    if body.saleId != p.saleId or body.lotId != p.lotId:
        raise refuse("lotId", "pick-fixed", "Cannot change a pick's sale or lot.")
    _pick_checked(ctx, body)
    p.quantity = body.quantity


def _pick_read(p: LotPick) -> PickOut:
    return PickOut(id=p.id, lotId=p.lotId, quantity=p.quantity, version=p.version)


def _pick_delete(ctx, p: LotPick) -> None:
    t, a = _pick_sale(ctx, p.saleId)
    p.mark_deleted(ctx.caller.id)
    _picks_fit(ctx, t, a)


class LotChoice(Model):
    """An open lot a sale may pick from, as held on the sale's day (S2.3)."""

    lotId: str
    instrumentId: str
    symbol: str
    acquiredOn: dt.date
    quantity: Quantity
    basis: Money | None
    longTerm: bool  # if sold that day
    # How what isn't picked is taken (S2.3): the account's FIFO, LIFO or HIFO (the sale's
    # own method, edited); `first-in` under specific identification and for a listed share
    # under average cost; `average` for a fund's or coin's shares under average cost, which
    # take no picks.
    restBy: Literal["fifo", "lifo", "hifo", "first-in", "average"]


def _rest_by(method: str, inst: Instrument) -> str:
    """How a sale under `method` takes what isn't picked of `inst` (S2.3): average cost only
    for funds and coins, a listed share first in, as is specific identification's rest."""
    if method in ("fifo", "lifo", "hifo"):
        return method
    return (
        "average" if method == "average" and inst.instrumentClass in lots.AVERAGED else "first-in"
    )


def lot_choices(
    s: Session, a: Account, day: dt.date, sale_id: str | None = None
) -> list[LotChoice]:
    """The account's open lots at a sale on `day`, before it: what it held from trades up to
    the day, the sale itself left out; a lot a wash sale split shown whole, as a pick takes
    every part of it."""
    sale = s.get(Transaction, sale_id) if sale_id else None
    method = (sale.lotMethod if sale is not None else None) or a.lotMethod
    led = repo.load(s, a)
    led.transactions = [t for t in led.transactions if t.date <= day and t.id != sale_id]
    kept = {t.id for t in led.transactions}
    led.lots = [x for x in led.lots if x.transactionId is None or x.transactionId in kept]
    led.picks = [p for p in led.picks if p.saleId in kept]
    # Wash sales whose loss sale is past by then, this sale's own left out.
    led.washes = [
        w
        for w in led.washes
        if w.saleId != sale_id
        and (w.saleId in kept or (w.saleId in led.sale_at and led.sale_at[w.saleId][0] <= day))
    ]
    whole: dict[str, list] = {}
    for lot in led.replay().open:
        if lot.lotId and lot.quantity > 0:
            whole.setdefault(lot.lotId, []).append(lot)
    instruments = {
        i.id: i
        for i in s.scalars(
            ordered(
                select(Instrument).where(
                    Instrument.id.in_({p[0].instrumentId for p in whole.values()})
                ),
                "default",
            )
        )
    }
    out = []
    for lot_id, parts in whole.items():
        first = parts[0]
        basis = None if any(p.basis is None for p in parts) else sum(p.basis for p in parts)
        out.append(
            LotChoice(
                lotId=lot_id,
                instrumentId=first.instrumentId,
                symbol=instruments[first.instrumentId].symbol,
                acquiredOn=first.acquiredOn,
                quantity=sum(p.quantity for p in parts),
                basis=basis,
                longTerm=all(lots.long_term(p.heldFrom or p.acquiredOn, day) for p in parts),
                restBy=_rest_by(method, instruments[first.instrumentId]),
            )
        )
    return sorted(out, key=lambda c: (c.symbol, c.acquiredOn, c.lotId))


@router.get("/accounts/{account_id}/lots", response_model=list[LotChoice])
def get_lots(
    account_id: str,
    request: Request,
    date: dt.date,
    saleId: str | None = None,
    c: Caller = Depends(caller),
):
    """The lots a sale on `date` may pick from (S2.3): `saleId` leaves an edited sale out."""
    with server(request).db.read(user=c.id) as s:
        a, _ = access.account(s, c.id, account_id)
        return lot_choices(s, a, date, saleId)


save.register(
    save.Kind(
        prefix="Txn",
        entity=Transaction,
        fields=TxnRecord,
        create=_txn_create,
        editable=_txn_editable,
        current=_txn_current,
        update=_txn_update,
        delete=_txn_delete,
        read=lambda ctx, record_id: _read_one(ctx.s, ctx.caller, ctx.s.get(Transaction, record_id)),
    )
)
save.register(
    save.Kind(
        prefix="Split",
        entity=Split,
        fields=SplitRecord,
        create=_split_create,
        editable=_split_editable,
        current=_split_current,
        update=_split_update,
        delete=_split_delete,
        read=lambda ctx, record_id: _split_read(ctx.s.get(Split, record_id)),
    )
)
save.register(
    save.Kind(
        prefix="LotPk",
        entity=LotPick,
        fields=LotPickRecord,
        create=_pick_create,
        editable=_pick_editable,
        current=_pick_current,
        update=_pick_update,
        delete=_pick_delete,
        read=lambda ctx, record_id: _pick_read(ctx.s.get(LotPick, record_id)),
    )
)
