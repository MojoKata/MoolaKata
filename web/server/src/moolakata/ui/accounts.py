"""Accounts (requirements S1, S12.2.2): the list, an account's page, its holdings, its
balance chart and its reconciliation."""

import datetime as dt
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from sqlalchemy import false, func, select

from .. import access, activity, clock, exactjson, valuation
from ..access import Perms
from ..errors import FieldError, Problem, not_of_kind, refuse, refuse_all
from ..ledger import expected, holdingcheck, reconcile
from ..ledger import types as atypes
from ..ledger.lots import long_term
from ..people import owners
from ..store.entities.accounts import (
    Account,
    Anchor,
    HoldingCheck,
    Import,
    Instrument,
    Reconciliation,
    Transaction,
)
from ..store.repos import ledger as repo
from ..store.sortings import ordered
from ..store.tables.accounts import ACCOUNT_TYPES, LOT_METHODS
from . import save
from .conventions import (
    Access,
    ExactRoute,
    IdOf,
    Model,
    Money,
    Quantity,
    Ratio,
)
from .deps import Caller, caller, server
from .sharing import counted_for

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["accounts"])
# How an account is kept current (S1.3): by imports (files and statements alike), by hand, or
# by its wallet. It sets only whether statements are expected (S1.11.7); what its positions are
# is told by its transactions (R3.2).
KEPT_BY = ("manual", "file", "bitcoin")
RANGES = {"1M": 31, "3M": 92, "1Y": 366, "5Y": 1827}


class AccountRow(Model):
    id: str
    name: str
    type: str
    typeLabel: str
    group: str
    institution: str | None
    mask: str | None
    closedOn: dt.date | None  # the day it closed (S1.2); none while open
    ownerId: str
    ownerName: str
    ownerActive: bool  # an owner made inactive is still named, marked so (S10.1.7)
    access: Access
    sharedWith: int
    ownerAvatar: str | None
    counted: bool
    balance: Money
    change: Money | None
    lastUpdated: dt.datetime | None
    needsAnchor: bool
    mismatch: bool
    countInNetWorth: bool
    investing: bool
    reconcilable: bool
    version: int


class AccountDetail(AccountRow):
    notes: str | None
    keptBy: list[str]
    lotMethod: str
    openingBalance: Money | None
    openingDate: dt.date | None
    openingWorkedOut: Money
    openingStandIn: bool
    tax: str | None
    statementInterval: str | None  # set; none set follows the type (S1.11.7)
    statementIntervalDefault: str  # the type's
    statementIntervalProposal: str | None  # learned from what arrives, not yet accepted
    statementIntervalDismissed: str | None  # a proposal set aside
    withdrawalsAMonth: int | None  # a savings account's limit, the bank's (S1.2)
    hsaCoverage: str | None  # an HSA's: self or family (S8.6)
    optionsValue: Money | None  # an investing account's options' market value
    capitalAtRisk: Money | None  # beside it (S3.5.6)
    capitalAtRiskUnlimited: bool = False
    # Sync using MoolaKata Connector (S18.6.2): the owner's Connection and which of its
    # institution accounts this is; shown to the owner only.
    connectionId: str | None
    syncAccount: str | None
    # A self-custody wallet's keys and addresses, one a line, and its gap limit (S1.6.1).
    walletKeys: str | None = None
    gapLimit: int = 20
    # A receiver's Count in my totals, a record of the save (CountedAccount): none until set.
    countedId: str | None = None
    countedVersion: int = 0


class AccountRecord(Model):
    """An account as a draft saves it (S12.15): its type is chosen when it is made; its
    settings are its owner's (S10.3)."""

    name: str
    type: str
    institution: str | None = None
    mask: str | None = None
    notes: str | None = None
    keptBy: list[str] = Field(default_factory=lambda: ["manual"])
    lotMethod: str = "fifo"
    openingBalance: Money | None = None
    openingDate: dt.date | None = None
    countInNetWorth: bool | None = None  # a donor-advised fund counts in no one's unless said
    closedOn: dt.date | None = None  # the day it closed (S1.2); none while open
    statementInterval: str | None = None  # null: the type's default (S1.11.7)
    # The interval learned from what arrives, set aside until another is learned.
    statementIntervalDismissed: str | None = None
    withdrawalsAMonth: int | None = None  # a savings account's limit, the bank's (S1.2)
    hsaCoverage: str | None = None  # an HSA's: self or family (S8.6)
    # Sync using MoolaKata Connector (S18.6.2), the owner's alone: a Connection of theirs and
    # the institution account; null turns it off.
    connectionId: IdOf("Conn") | None = None  # type: ignore[valid-type]
    syncAccount: str | None = None
    # A self-custody wallet's extended public keys, descriptors and addresses, one a line, and
    # how far past the last address used it looks (S1.6.1): public data only.
    walletKeys: str | None = None
    gapLimit: int = 20


WALLET_FIELDS = ("walletKeys", "gapLimit")


class Point(Model):
    date: dt.date
    value: Money


class Series(Model):
    points: list[Point]
    asOf: dt.date


class LotRow(Model):
    lotId: str | None
    acquiredOn: dt.date
    quantity: Quantity
    basis: Money | None
    basisMissing: bool
    standIn: bool
    longTerm: bool | None  # None: the day bought is missing, the term unknown
    acquiredMissing: bool = False


def lot_rows(open_lots, instrument_id: str) -> list[LotRow]:
    """A holding's open lots, oldest first (S3.1)."""
    return [
        LotRow(
            lotId=x.lotId,
            acquiredOn=x.acquiredOn,
            quantity=x.quantity,
            basis=x.basis,
            basisMissing=x.basisMissing,
            standIn=x.standIn,
            longTerm=None
            if x.acquiredMissing
            else long_term(x.heldFrom or x.acquiredOn, clock.today()),
            acquiredMissing=x.acquiredMissing,
        )
        for x in sorted(
            (x for x in open_lots if x.instrumentId == instrument_id), key=lambda x: x.acquiredOn
        )
    ]


class TradeMark(Model):
    """A buy or a sell of a holding, marked on its chart (S5.2.3.3)."""

    transactionId: str
    date: dt.date
    side: Literal["buy", "sell"]
    quantity: Quantity
    price: Quantity | None
    accountId: str
    account: str


# The trades a holding's chart marks, by the side each takes (S5.2.3.3).
SIDES = {
    "buy": "buy",
    "reinvest": "buy",
    "buy-to-open": "buy",
    "buy-to-close": "buy",
    "sell": "sell",
    "sell-to-open": "sell",
    "sell-to-close": "sell",
}


def trade_marks(s, accounts: list[Account], instrument_id: str) -> list[TradeMark]:
    """The buys and sells of an instrument in these accounts, oldest first."""
    named = {a.id: a for a in accounts}
    if not named:
        return []
    q = select(Transaction).where(
        Transaction.accountId.in_(named),
        Transaction.instrumentId == instrument_id,
        Transaction.kind.in_(SIDES),
        Transaction.deleted == false(),
    )
    return [
        TradeMark(
            transactionId=t.id,
            date=t.date,
            side=SIDES[t.kind],
            quantity=abs(t.quantity or Decimal(0)),
            price=t.price,
            accountId=t.accountId,
            account=named[t.accountId].name,
        )
        for t in s.scalars(ordered(q, "oldest first"))
    ]


class HoldingRow(Model):
    instrumentId: str
    symbol: str
    name: str | None
    instrumentClass: str
    quantity: Quantity
    costBasis: Money | None
    price: Quantity | None
    priceAsOf: dt.date | None
    priceSource: str | None
    stale: bool  # the price is past its source's threshold (S4.3, S4.7)
    unknownSymbol: bool  # no enabled price source knows its symbol (S4.2.2)
    value: Money | None
    gain: Money | None
    day: Ratio | None = None  # the change on the price's own day (S5.2.3.1)
    lots: list[LotRow]


class Holdings(Model):
    cash: Money
    total: Money
    holdings: list[HoldingRow]
    problems: list[dict]


class Suspects(Model):
    duplicates: list[list[str]]
    changed: list[str]
    gaps: list[list[dt.date]]
    firstParting: str | None


class CheckRow(Model):
    date: dt.date
    reported: Money
    computed: Money
    difference: Money
    source: str
    ok: bool
    windowFrom: dt.date | None
    suspects: Suspects | None


class PeriodRow(Model):
    start: dt.date
    end: dt.date
    importIds: list[str]


class ReconciliationRow(Model):
    id: str
    statementDate: dt.date
    statementBalance: Money
    cleared: Money
    difference: Money
    finishedAt: dt.datetime | None
    version: int


class ValueCheckRow(Model):
    date: dt.date
    reported: Money  # a statement's ending value
    computed: Money  # what the account was worth that day
    difference: Money
    ok: bool


class HoldingCheckRow(Model):
    label: str
    instrumentId: str | None
    symbol: str | None
    statement: Quantity | None  # its quantity, or the cash
    held: Quantity | None  # MoolaKata's that day
    difference: Quantity | None
    statementBasis: Money | None
    heldBasis: Money | None
    cash: bool
    ok: bool


class ReconcileView(Model):
    periods: list[PeriodRow]
    gaps: list[list[dt.date]]
    overlaps: list[list[dt.date]]
    checks: list[CheckRow]
    valueChecks: list[ValueCheckRow]  # brokerage statements' ending values (S1.3.3.8.1)
    holdingChecksAsOf: dt.date | None
    holdingChecks: list[HoldingCheckRow]  # the latest statement's positions (S1.3.3.8.2)
    needsAnchor: bool
    openingStandIn: bool
    reconciliations: list[ReconciliationRow]


class NewReconciliation(Model):
    statementDate: dt.date
    statementBalance: Money


# ---------- shaping ----------


def _check(body: AccountRecord, sent: set[str] | None = None) -> list[FieldError]:
    """A record's refusals: every field of a new account (`sent` None); of one changed, its
    values, with its name and opening balance only when the change touches them."""
    errors = []
    new = sent is None
    named = new or "name" in sent
    if named and (not (body.name or "").strip() or len(body.name or "") > 80):
        errors.append(FieldError("name", "name-invalid", "Must be a name of 1 to 80 characters."))
    if new and body.type not in ACCOUNT_TYPES:
        errors.append(FieldError("type", "type-invalid", "Must be an account type."))
    if body.mask and not (len(body.mask) == 4 and body.mask.isdigit()):
        errors.append(
            FieldError("mask", "mask-invalid", "Must be the last four digits, such as 4821.")
        )
    if body.lotMethod is not None and body.lotMethod not in LOT_METHODS:
        errors.append(
            FieldError(
                "lotMethod",
                "lot-method-invalid",
                "Must be FIFO, LIFO, HIFO, specific identification or average cost.",
            )
        )
    if body.keptBy is not None and (not body.keptBy or any(k not in KEPT_BY for k in body.keptBy)):
        errors.append(
            FieldError("keptBy", "kept-by-invalid", "Must be imports, manual or bitcoin.")
        )
    closed = body.closedOn
    if closed is not None and closed > clock.today():
        errors.append(FieldError("closedOn", "closed-in-future", "Must be today or earlier."))
    every = body.statementInterval
    if every is not None and every not in expected.INTERVALS:
        errors.append(
            FieldError(
                "statementInterval",
                "statement-interval-invalid",
                "Must be monthly, quarterly, yearly or none.",
            )
        )
    if body.notes and len(body.notes) > 20000:
        errors.append(FieldError("notes", "notes-too-long", "At most 20,000 characters."))
    # What only some types have, sent with another, is refused at it (R3.11): a savings
    # account's withdrawal limit (S1.2), an HSA's coverage (S8.6), a self-custody wallet's keys
    # and gap limit (S1.6.1).
    has = {"withdrawalsAMonth"} if body.type in ("savings", "money-market") else set()
    if body.type == "hsa":
        has.add("hsaCoverage")
    if body.type == "crypto-wallet":
        has |= set(WALLET_FIELDS)
    kinds = {
        "withdrawalsAMonth": body.withdrawalsAMonth,
        "hsaCoverage": body.hsaCoverage,
        "walletKeys": body.walletKeys,
        "gapLimit": None if body.gapLimit == 20 else body.gapLimit,
    }
    errors += not_of_kind({f: v for f, v in kinds.items() if new or f in sent}, has)
    if (body.openingBalance is None) != (body.openingDate is None) and (
        new or {"openingBalance", "openingDate"} & sent
    ):
        errors.append(
            FieldError(
                "openingDate",
                "opening-incomplete",
                "Must have both: an opening balance needs its date, and a date its balance.",
            )
        )
    return errors


@dataclass
class Context:
    """What every row of one caller's list shares."""

    userId: str
    owners: dict[str, owners.Owner]
    updated: dict
    today: dt.date
    counted: set[str]


def context(s, user_id: str, account_ids: list[str]) -> Context:
    owner_ids = set(s.scalars(select(Account.ownerId).where(Account.id.in_(account_ids))))
    return Context(
        user_id,
        owners.of(s, owner_ids),
        repo.latest_activity(s, account_ids),
        clock.today(),
        counted_for(s, user_id),
    )


def row(s, a: Account, p: Perms, ctx: Context, detail: bool = False) -> AccountRow | AccountDetail:
    from . import wallets

    today = ctx.today
    owner = ctx.owners[a.ownerId]
    ledger = repo.load(s, a)
    investing = atypes.investing(a.type)
    value = valuation.account_value(s, ledger, investing)
    month_ago = valuation.account_value(s, ledger, investing, today - dt.timedelta(days=30))
    start = ledger.opening()
    base = dict(
        id=a.id,
        name=a.name,
        type=a.type,
        typeLabel=atypes.LABELS[a.type],
        group=atypes.GROUPS[a.type],
        institution=a.institution,
        mask=a.mask,
        closedOn=a.closedOn,
        ownerId=a.ownerId,
        ownerName=owner.name,
        ownerAvatar=owner.avatar,
        ownerActive=owner.active,
        access=Access.of(p),
        sharedWith=len(access.holders_of(s, Account, a.id)) - 1 if p.shareable else 0,
        counted=a.countInNetWorth if p.mine else a.id in ctx.counted,
        balance=value,
        change=value - month_ago if ledger.transactions else None,
        lastUpdated=ctx.updated.get(a.id),
        countInNetWorth=a.countInNetWorth,
        needsAnchor=atypes.reconcilable(a.type)
        and a.closedOn is None
        and reconcile.needs_anchor(a, ledger.imports, today),
        # As the Dashboard and the alerts have it (S1.11.4): a loan by its servicer's balance.
        mismatch=reconcile.checked(a.type) and reconcile.mismatch(s, a, ledger) is not None,
        investing=investing,
        reconcilable=atypes.reconcilable(a.type),
        version=a.version,
    )
    if not detail:
        return AccountRow(**base)
    return AccountDetail(
        **base,
        notes=a.notes,
        keptBy=json.loads(a.keptBy),
        lotMethod=a.lotMethod,
        openingBalance=a.openingBalance,
        openingDate=a.openingDate,
        openingWorkedOut=start.balance,
        openingStandIn=start.standIn,
        tax=atypes.TAX[a.type],
        statementInterval=a.statementInterval,
        connectionId=a.connectionId if p.configurable else None,
        syncAccount=a.syncAccount if p.configurable else None,
        statementIntervalDefault=expected.default_interval(a.type, json.loads(a.keptBy)),
        statementIntervalProposal=expected.proposal(a, imports_of(s, a.id)),
        statementIntervalDismissed=a.statementIntervalDismissed,
        withdrawalsAMonth=a.withdrawalsAMonth,
        hsaCoverage=a.hsaCoverage,
        **_options_risk(s, a, ledger),
        **wallets.current(s, a),
        **_counted_ref(s, ctx.userId, a, p),
    )


def _counted_ref(s, user_id: str, a: Account, p: Perms) -> dict:
    if p.mine:
        return {}
    from ..store.entities.sharing import CountedAccount
    from ..store.rows import by_key

    row = by_key(s, CountedAccount, userId=user_id, accountId=a.id)
    if row is None or row.deleted:
        return {}
    return {"countedId": row.id, "countedVersion": row.version}


def _options_risk(s, a, ledger) -> dict:
    if not atypes.investing(a.type):
        return {"optionsValue": None, "capitalAtRisk": None, "capitalAtRiskUnlimited": False}
    from ..options import strategies as strat

    value, risk, any_open = strat.risk_of_account(s, ledger)
    if not any_open:
        return {"optionsValue": None, "capitalAtRisk": None, "capitalAtRiskUnlimited": False}
    # Unlimited (a naked call with no margin typed) is said so, never left out (S3.5.5).
    return {"optionsValue": value, "capitalAtRisk": risk, "capitalAtRiskUnlimited": risk is None}


def imports_of(s, account_id: str) -> list[Import]:
    return list(
        s.scalars(
            ordered(
                select(Import).where(Import.accountId == account_id, Import.deleted == false()),
                "default",
            )
        )
    )


# ---------- routes ----------


@router.get("/accounts", response_model=list[AccountRow])
def list_accounts(request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        visible = access.accounts(s, c.id)
        ctx = context(s, c.id, [a.id for a, _ in visible])
        return [row(s, a, p, ctx) for a, p in visible]


# What a new account is made with; the rest of `AccountRecord` follows as a change (the
# wallet's keys apart, kept by `wallets`).
MADE_FIELDS = frozenset(
    {
        "name",
        "type",
        "institution",
        "mask",
        "notes",
        "keptBy",
        "lotMethod",
        "openingBalance",
        "openingDate",
        "countInNetWorth",
        *WALLET_FIELDS,
    }
)


def _make(s, c: Caller, body, account_id: str) -> Account:
    a = Account(
        id=account_id,
        ownerId=c.id,
        name=body.name.strip(),
        type=body.type,
        institution=(body.institution or "").strip() or None,
        mask=body.mask or None,
        notes=body.notes,
        keptBy=exactjson.dumps(body.keptBy),
        lotMethod=body.lotMethod,
        openingBalance=body.openingBalance,
        openingDate=body.openingDate,
        countInNetWorth=(
            body.countInNetWorth if body.countInNetWorth is not None else body.type != "daf"
        ),
    )
    s.add(a)
    s.flush()
    activity.record(
        s, "account.created", actor=c.id, subject_kind="account", subject_id=a.id, owner=c.id
    )
    return a


@router.get("/accounts/{account_id}", response_model=AccountDetail)
def get_account(account_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        a, p = access.account(s, c.id, account_id)
        return row(s, a, p, context(s, c.id, [a.id]), detail=True)


ACCOUNT_FIELDS = (
    "name",
    "institution",
    "mask",
    "notes",
    "lotMethod",
    "openingBalance",
    "openingDate",
    "countInNetWorth",
    "closedOn",
)


def _change(s, c: Caller, a: Account, p: Perms, body: AccountRecord, sent: set[str]) -> None:
    """The fields `sent` set on an account: its settings with `configurable` (S10.3)."""
    settings_fields = {
        "lotMethod",
        "keptBy",
        "closedOn",
        "countInNetWorth",
        "name",
        "institution",
        "mask",
        "statementInterval",
        "statementIntervalDismissed",
        "connectionId",
        "syncAccount",
        "withdrawalsAMonth",
        "hsaCoverage",
        # Where its history starts: it moves every past balance, reconciled periods and filed
        # years included (S10.3.2).
        "openingBalance",
        "openingDate",
    }
    if not p.configurable and sent & settings_fields:
        raise Problem(403, "owner-only", "Only the account's owner changes its settings.")
    changed = []
    for f in ACCOUNT_FIELDS:
        if f in sent:
            value = getattr(body, f)
            if isinstance(value, str):
                value = value.strip() or None  # a name is never blank: `_check` refuses it
            if getattr(a, f) != value:
                setattr(a, f, value)
                changed.append(f)
    if "keptBy" in sent and body.keptBy is not None:
        a.keptBy = exactjson.dumps(body.keptBy)
        changed.append("keptBy")
    if "withdrawalsAMonth" in sent and a.withdrawalsAMonth != body.withdrawalsAMonth:
        if body.withdrawalsAMonth is not None and not 1 <= body.withdrawalsAMonth <= 99:
            raise refuse(
                "withdrawalsAMonth",
                "limit-invalid",
                "Must be 1 to 99, or empty.",
            )
        a.withdrawalsAMonth = body.withdrawalsAMonth
        changed.append("withdrawalsAMonth")
    if "hsaCoverage" in sent and a.hsaCoverage != body.hsaCoverage:
        if body.hsaCoverage is not None and body.hsaCoverage not in ("self", "family"):
            raise refuse("hsaCoverage", "coverage-invalid", "Must be self-only or family.")
        a.hsaCoverage = body.hsaCoverage
        changed.append("hsaCoverage")
    if "statementInterval" in sent and a.statementInterval != body.statementInterval:
        a.statementInterval = body.statementInterval
        changed.append("statementInterval")
    dismissed = body.statementIntervalDismissed
    if "statementIntervalDismissed" in sent and a.statementIntervalDismissed != dismissed:
        if dismissed is not None and dismissed not in expected.INTERVALS:
            raise refuse(
                "statementIntervalDismissed", "statement-interval-invalid", "Must be an interval."
            )
        # Not in `changed`: a proposal set aside is the owner's answer to a suggestion, not a
        # change to the account worth showing in Activity (S10.8).
        a.statementIntervalDismissed = dismissed
    if "connectionId" in sent or "syncAccount" in sent:
        from ..store.entities.connector import Connection

        cid = body.connectionId if "connectionId" in sent else a.connectionId
        if cid is not None:
            conn = s.get(Connection, cid)
            if conn is None or conn.deleted or conn.ownerId != c.id:
                raise refuse("connectionId", "not-found", "Must be one of your own connections.")
            which = (body.syncAccount or "").strip() if "syncAccount" in sent else a.syncAccount
            if not which:
                raise refuse(
                    "syncAccount",
                    "sync-account-missing",
                    "Must name which institution account this is.",
                )
            if (a.connectionId, a.syncAccount) != (cid, which):
                a.connectionId, a.syncAccount = cid, which
                changed.append("sync")
        elif a.connectionId is not None:
            a.connectionId, a.syncAccount = None, None
            changed.append("sync")
    if changed:
        kind = (
            "account.closed"
            if "closedOn" in changed and a.closedOn is not None
            else ("account.reopened" if "closedOn" in changed else "account.updated")
        )
        activity.record(
            s,
            kind,
            actor=c.id,
            subject_kind="account",
            subject_id=a.id,
            owner=a.ownerId,
            detail={"fields": changed},
        )
    s.flush()
    if "lotMethod" in changed:
        # Sales keep the method recorded on them; the wash sales are worked out again (S2.3).
        from .. import washes

        washes.recompute(s, a.ownerId)


@router.get("/accounts/{account_id}/series", response_model=Series)
def account_series(
    account_id: str,
    request: Request,
    c: Caller = Depends(caller),
    range: str = Query("1Y", pattern="^(1M|3M|YTD|1Y|5Y|All)$"),
):
    today = clock.today()
    with server(request).db.read(user=c.id) as s:
        a, _ = access.account(s, c.id, account_id)
        ledger = repo.load(s, a)
        if range == "YTD":
            first = dt.date(today.year, 1, 1)
        elif range == "All":
            first = min([t.date for t in ledger.transactions], default=today)
        else:
            first = today - dt.timedelta(days=RANGES[range])
        investing = atypes.investing(a.type)
        days = (today - first).days
        step = 1 if days <= 400 else max(1, days // 365)
        pts = valuation.series(s, ledger, investing, first, today, step)
        return Series(points=[Point(date=d, value=v) for d, v in pts], asOf=today)


@router.get("/accounts/{account_id}/holdings", response_model=Holdings)
def account_holdings(account_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        a, _ = access.account(s, c.id, account_id)
        ledger = repo.load(s, a)
        replay = ledger.replay()
        # The account's parts (S5.2.3): a loan's or an item account's total is what it owes or
        # its items are worth, never its ledger's balance.
        parts = valuation.parts(s, ledger, atypes.investing(a.type))
        positions = [x.position for x in parts if x.position is not None]
        insts = {
            i.id: i
            for i in s.scalars(
                ordered(
                    select(Instrument).where(
                        Instrument.id.in_([p.instrumentId for p in positions])
                    ),
                    "default",
                )
            )
        }
        days = valuation.day_changes(
            s, {p.instrumentId: p.price for p in positions if p.price}, owner=a.ownerId
        )
        rows = []
        for p in sorted(positions, key=lambda p: -(p.value or Decimal(0))):
            inst = insts[p.instrumentId]
            rows.append(
                HoldingRow(
                    instrumentId=inst.id,
                    symbol=inst.symbol,
                    name=inst.name,
                    instrumentClass=inst.instrumentClass,
                    quantity=p.quantity,
                    costBasis=p.costBasis,
                    price=p.price.price if p.price else None,
                    priceAsOf=p.price.asOf if p.price else None,
                    priceSource=p.price.source if p.price else None,
                    stale=bool(p.price and p.price.stale),
                    unknownSymbol=inst.priceMissedAt is not None,
                    value=p.value,
                    gain=p.gain,
                    day=days.get(p.instrumentId),
                    lots=lot_rows(replay.open, p.instrumentId),
                )
            )
        cash = sum((x.value for x in parts if x.kind == "cash"), Decimal(0))
        total = sum((x.value or Decimal(0) for x in parts), Decimal(0))
        problems = [
            {
                "kind": p.kind,
                "instrumentId": p.instrumentId,
                "date": p.date.isoformat(),
                "transactionId": p.transactionId,
            }
            for p in replay.problems
        ]
        return Holdings(cash=cash, total=total, holdings=rows, problems=problems)


@router.get(
    "/accounts/{account_id}/holdings/{instrument_id}/trades", response_model=list[TradeMark]
)
def account_holding_trades(
    account_id: str, instrument_id: str, request: Request, c: Caller = Depends(caller)
):
    """A holding's buys and sells in the account, for its chart (S5.2.3.3)."""
    with server(request).db.read(user=c.id) as s:
        a, _ = access.account(s, c.id, account_id)
        return trade_marks(s, [a], instrument_id)


def _reconciliation_row(s, r: Reconciliation) -> ReconciliationRow:
    cleared = sum(
        (
            t.amount
            for t in s.scalars(
                ordered(
                    select(Transaction).where(
                        Transaction.accountId == r.accountId,
                        Transaction.deleted == false(),
                        Transaction.date <= r.statementDate,
                        (Transaction.cleared) | (Transaction.reconciliationId.is_not(None)),
                    ),
                    "oldest first",
                )
            )
        ),
        Decimal(0),
    )
    a = s.get(Account, r.accountId)
    opening = repo.load(s, a).opening().balance
    total = opening + cleared
    return ReconciliationRow(
        id=r.id,
        statementDate=r.statementDate,
        statementBalance=r.statementBalance,
        cleared=total,
        difference=r.statementBalance - total,
        finishedAt=r.finishedAt,
        version=r.version,
    )


@router.get("/accounts/{account_id}/reconcile", response_model=ReconcileView)
def account_reconcile(account_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        a, _ = access.account(s, c.id, account_id)
        ledger = repo.load(s, a)
        cover = reconcile.coverage(ledger.imports)
        start = ledger.opening()
        checks = reconcile.checks(start, ledger.transactions, ledger.anchors, cover)
        recs = s.scalars(
            ordered(
                select(Reconciliation).where(
                    Reconciliation.accountId == a.id, Reconciliation.deleted == false()
                ),
                "default",
            )
        ).all()
        asof = s.scalar(
            select(func.max(HoldingCheck.asOf)).where(
                HoldingCheck.accountId == a.id, HoldingCheck.deleted == false()
            )
        )
        rows = (
            s.scalars(
                ordered(
                    select(HoldingCheck).where(
                        HoldingCheck.accountId == a.id,
                        HoldingCheck.deleted == false(),
                        HoldingCheck.asOf == asof,
                    ),
                    "default",
                )
            ).all()
            if asof
            else []
        )
        held_lines = holdingcheck.compare(ledger, asof, rows) if asof else []
        symbols = {
            i.id: i.symbol
            for i in s.scalars(
                ordered(
                    select(Instrument).where(Instrument.id.in_([r.instrumentId for r in rows])),
                    "default",
                )
            )
        }
        return ReconcileView(
            periods=[
                PeriodRow(start=p.start, end=p.end, importIds=p.importIds) for p in cover.periods
            ],
            gaps=[list(g) for g in cover.gaps],
            overlaps=[list(o) for o in cover.overlaps],
            checks=[
                CheckRow(
                    date=k.date,
                    reported=k.reported,
                    computed=k.computed,
                    difference=k.difference,
                    source=k.source,
                    ok=k.ok,
                    windowFrom=k.windowFrom,
                    suspects=Suspects(
                        duplicates=k.suspects.duplicates,
                        changed=k.suspects.changed,
                        gaps=[list(g) for g in k.suspects.gaps],
                        firstParting=k.suspects.firstParting,
                    )
                    if k.suspects
                    else None,
                )
                for k in checks
            ],
            valueChecks=[
                ValueCheckRow(
                    date=v.date,
                    reported=v.reported,
                    computed=v.computed,
                    difference=v.difference,
                    ok=v.ok,
                )
                for v in reconcile.value_checks(s, ledger, ledger.anchors)
            ],
            holdingChecksAsOf=asof,
            holdingChecks=[
                HoldingCheckRow(
                    label=x.label,
                    instrumentId=x.instrumentId,
                    symbol=symbols.get(x.instrumentId),
                    statement=x.statement,
                    held=x.held,
                    difference=x.difference,
                    statementBasis=x.statementBasis,
                    heldBasis=x.heldBasis,
                    cash=x.cash,
                    ok=x.ok,
                )
                for x in held_lines
            ],
            needsAnchor=reconcile.needs_anchor(a, ledger.imports, clock.today()),
            openingStandIn=start.standIn,
            reconciliations=[_reconciliation_row(s, r) for r in recs],
        )


class AnchorRecord(Model):
    """A balance typed from the institution's site (S1.11.2), as its dialog's draft saves it."""

    accountId: IdOf("Acct")  # type: ignore[valid-type]
    date: dt.date
    balance: Money
    note: str | None = None


class AnchorOut(AnchorRecord):
    id: str
    source: str  # typed, or the import or statement it came from
    version: int


def _anchor_check(body: AnchorRecord) -> None:
    if body.date > clock.today():
        raise refuse("date", "date-in-future", "A reported balance can't be in the future.")


def _anchor_create(ctx, record_id: str, body: AnchorRecord) -> None:
    s, c = ctx.s, ctx.caller
    _anchor_check(body)
    a, _ = access.account(s, c.id, body.accountId)
    s.add(
        Anchor(
            id=record_id,
            accountId=a.id,
            date=body.date,
            balance=body.balance,
            source="typed",
            note=(body.note or "").strip() or None,
            createdById=c.id,
        )
    )
    activity.record(
        s,
        "account.balance-typed",
        actor=c.id,
        subject_kind="account",
        subject_id=a.id,
        owner=a.ownerId,
    )


def _anchor_editable(ctx, record_id: str) -> Anchor:
    an = ctx.s.get(Anchor, record_id)
    if an is None or an.deleted:
        raise Problem(404, "not-found", "Not found")
    access.account(ctx.s, ctx.caller.id, an.accountId, "write")
    if an.source != "typed":
        raise refuse(
            None,
            "anchor-imported",
            "Can't change it: a balance from a file changes with the file.",
        )
    return an


def _anchor_update(ctx, an: Anchor, body: AnchorRecord) -> None:
    if body.accountId != an.accountId:
        raise refuse("accountId", "anchor-fixed", "Can't move a balance to another account.")
    _anchor_check(body)
    an.date, an.balance = body.date, body.balance
    an.note = (body.note or "").strip() or None


def _anchor_read(ctx, record_id: str) -> AnchorOut:
    an = ctx.s.get(Anchor, record_id)
    return AnchorOut(
        id=an.id,
        accountId=an.accountId,
        date=an.date,
        balance=an.balance,
        note=an.note,
        source=an.source,
        version=an.version,
    )


save.register(
    save.Kind(
        prefix="Anchr",
        entity=Anchor,
        fields=AnchorRecord,
        create=_anchor_create,
        editable=_anchor_editable,
        current=lambda ctx, an: {
            "accountId": an.accountId,
            "date": an.date,
            "balance": an.balance,
            "note": an.note,
        },
        update=_anchor_update,
        delete=lambda ctx, an: an.mark_deleted(ctx.caller.id),
        read=_anchor_read,
    )
)


class ReconciliationRecord(NewReconciliation):
    """Ticking off against a statement (S1.11.6), as its dialog's draft saves it: made with the
    statement's closing date and balance; `finished` once the ticked transactions leave no
    difference, which marks them reconciled. A finished one stays; an unfinished one may go."""

    accountId: IdOf("Acct")  # type: ignore[valid-type]
    finished: bool = False


def _recon_create(ctx, record_id: str, body: ReconciliationRecord) -> None:
    s, c = ctx.s, ctx.caller
    a, _ = access.account(s, c.id, body.accountId)
    r = Reconciliation(id=record_id, accountId=a.id, statementDate=body.statementDate,
                       statementBalance=body.statementBalance)  # fmt: skip
    s.add(r)
    s.flush()
    if body.finished:
        _finish(ctx, r)


def _recon_editable(ctx, record_id: str) -> Reconciliation:
    r = ctx.s.get(Reconciliation, record_id)
    if r is None or r.deleted:
        raise Problem(404, "not-found", "Not found")
    access.account(ctx.s, ctx.caller.id, r.accountId, "write")
    return r


def _recon_current(ctx, r: Reconciliation) -> dict:
    return {
        "accountId": r.accountId,
        "statementDate": r.statementDate,
        "statementBalance": r.statementBalance,
        "finished": r.finishedAt is not None,
    }


def _finish(ctx, r: Reconciliation) -> None:
    """The ticked transactions up to the statement's date are reconciled with it."""
    s, c = ctx.s, ctx.caller
    if _reconciliation_row(s, r).difference != 0:
        raise refuse(
            "finished",
            "not-balanced",
            "Not reconciled yet: tick transactions until the difference is zero.",
        )
    for t in s.scalars(
        ordered(
            select(Transaction).where(
                Transaction.accountId == r.accountId,
                Transaction.deleted == false(),
                Transaction.cleared,
                Transaction.date <= r.statementDate,
                Transaction.reconciliationId.is_(None),
            ),
            "oldest first",
        )
    ):
        t.reconciliationId = r.id
    r.finishedAt, r.finishedById = clock.now(), c.id
    a = s.get(Account, r.accountId)
    activity.record(s, "account.reconciled", actor=c.id, subject_kind="account",
                    subject_id=a.id, owner=a.ownerId)  # fmt: skip


def _recon_update(ctx, r: Reconciliation, body: ReconciliationRecord) -> None:
    current = _recon_current(ctx, r)
    if current["finished"]:
        raise refuse(
            None, "reconciled", "Can't change a reconciled period: it stays as it was reconciled."
        )
    if body.accountId != r.accountId:
        raise refuse("accountId", "reconciliation-fixed", "Can't move it to another account.")
    r.statementDate, r.statementBalance = body.statementDate, body.statementBalance
    ctx.s.flush()
    if body.finished:
        _finish(ctx, r)


def _recon_delete(ctx, r: Reconciliation) -> None:
    if r.finishedAt is not None:
        raise refuse(
            None, "reconciled", "Can't change a reconciled period: it stays as it was reconciled."
        )
    r.mark_deleted(ctx.caller.id)


save.register(
    save.Kind(
        prefix="Recon",
        entity=Reconciliation,
        fields=ReconciliationRecord,
        create=_recon_create,
        editable=_recon_editable,
        current=_recon_current,
        update=_recon_update,
        delete=_recon_delete,
        read=lambda ctx, record_id: _reconciliation_row(
            ctx.s, ctx.s.get(Reconciliation, record_id)
        ),
    )
)


# ---------- an account in a dialog's or a screen's draft (S12.15, S13.8.11) ----------


def _account_create(ctx, record_id: str, body: AccountRecord) -> None:
    refuse_all(_check(body))
    a = _make(ctx.s, ctx.caller, body, record_id)
    # Every field `_make` doesn't set goes through the change's checks, so none sent is dropped.
    later = {
        f
        for f in set(AccountRecord.model_fields) - MADE_FIELDS
        if getattr(body, f) != AccountRecord.model_fields[f].default
    }
    if later:
        _change(ctx.s, ctx.caller, a, access.OWNER, body, later)
    if body.walletKeys:
        from . import wallets

        wallets.replace(ctx, a, body.walletKeys, body.gapLimit)


def _account_editable(ctx, record_id: str) -> Account:
    return access.account(ctx.s, ctx.caller.id, record_id, "write")[0]


def _account_current(ctx, a: Account) -> dict:
    from . import wallets

    return {
        "type": a.type,
        "keptBy": json.loads(a.keptBy),
        "statementInterval": a.statementInterval,
        "statementIntervalDismissed": a.statementIntervalDismissed,
        "withdrawalsAMonth": a.withdrawalsAMonth,
        "hsaCoverage": a.hsaCoverage,
        "connectionId": a.connectionId,
        "syncAccount": a.syncAccount,
        **{f: getattr(a, f) for f in ACCOUNT_FIELDS},
        **wallets.current(ctx.s, a),
    }


def _account_update(ctx, a: Account, body: AccountRecord) -> None:
    from . import wallets

    current = _account_current(ctx, a)
    version = a.version
    sent = {f for f in AccountRecord.model_fields if getattr(body, f) != current[f]}
    if "type" in sent:
        raise refuse("type", "type-fixed", "Can't change an account's type.")
    refuse_all(_check(body, sent))
    p = access.account(ctx.s, ctx.caller.id, a.id, "write")[1]
    _change(ctx.s, ctx.caller, a, p, body, sent - set(WALLET_FIELDS))
    if "closedOn" in sent and body.closedOn is not None:
        _closed_after_its_transactions(ctx, a)
    if sent & set(WALLET_FIELDS):
        wallets.replace(ctx, a, body.walletKeys, body.gapLimit)
        # Its keys are the account's, rows of their own: with nothing of the account itself
        # changed (its node wallet named, a field sent), its stamp is set by hand so its
        # version moves with them. A stamp set to the instant it already holds (a stopped
        # clock, S12.9) moves nothing, so then the version is moved by hand.
        ctx.s.flush()
        if a.version == version:
            now = clock.now()
            if a.updatedAt == now:
                a.version += 1
            a.updatedAt = now


def _closed_after_its_transactions(ctx, a: Account) -> None:
    """Once every op is in: a closed account has no money moving after the day it closed, so
    a closing day before its latest live transaction is refused, naming that one's date
    (S1.2)."""

    def check() -> None:
        latest = ctx.s.scalar(
            select(func.max(Transaction.date)).where(
                Transaction.accountId == a.id, Transaction.deleted == false()
            )
        )
        if a.closedOn is not None and latest is not None and latest > a.closedOn:
            raise refuse(
                "closedOn",
                "closed-before-transaction",
                f"Must be on or after its latest transaction ({latest:%b %-d, %Y}).",
            )

    ctx.verify(f"closed-after:{a.id}", check)


def _account_delete(ctx, a: Account) -> None:
    """Soft-deleted with everything that belongs to it (schema.md §4); only by its owner."""
    access.account(ctx.s, ctx.caller.id, a.id, "deletable")
    a.mark_deleted(ctx.caller.id)
    activity.record(
        ctx.s,
        "account.deleted",
        actor=ctx.caller.id,
        subject_kind="account",
        subject_id=a.id,
        owner=a.ownerId,
    )


def _account_read(ctx, record_id: str) -> AccountDetail:
    a, p = access.account(ctx.s, ctx.caller.id, record_id)
    return row(ctx.s, a, p, context(ctx.s, ctx.caller.id, [a.id]), detail=True)


save.register(
    save.Kind(
        prefix="Acct",
        entity=Account,
        fields=AccountRecord,
        create=_account_create,
        editable=_account_editable,
        current=_account_current,
        update=_account_update,
        delete=_account_delete,
        read=_account_read,
    )
)
