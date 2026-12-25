"""Portfolios (requirements S5.1): named sets of accounts, owned by a user and shared like an
account. A viewer sees every account it is built from by name, and every figure counts only
those shared with them (S5.1.1, S10.3.4). *All my accounts* is everyone's implicit first
portfolio."""

import datetime as dt
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from sqlalchemy import false, or_, select

from .. import access, activity, clock, figures, valuation
from ..access import Perms
from ..errors import FieldError, refuse, refuse_all
from ..ledger import performance as perf
from ..ledger import types as atypes
from ..options import strategies as strat
from ..store import scoping
from ..store.entities.accounts import Account
from ..store.entities.sharing import Portfolio, PortfolioAccount
from ..store.entities.users import User
from ..store.repos import ledger as repo
from ..store.sortings import ordered
from . import save
from .accounts import LotRow, TradeMark, lot_rows, trade_marks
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

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["portfolios"])
ALL = "all"
BENCHMARKS = ("VT", "SPY", "60-40")


class BuiltFrom(Model):
    """An account a portfolio is built from, named to everyone it is shared with (S10.3.4); its
    figures count only when it is shared with the viewer too (`shared`, S5.1.1)."""

    id: str
    name: str
    type: str
    typeLabel: str
    shared: bool


class PortfolioRow(Model):
    id: str
    name: str
    implicit: bool
    ownerId: str
    ownerName: str
    ownerAvatar: str | None
    access: Access
    benchmark: str
    accountIds: list[str]  # those whose figures the viewer sees (S5.1.1)
    builtFrom: list[BuiltFrom]
    value: Money
    sharedWith: int
    notes: str | None
    version: int


def member_ids(s, portfolio_id: str) -> list[str]:
    return list(
        s.scalars(
            ordered(
                select(PortfolioAccount.accountId).where(
                    PortfolioAccount.portfolioId == portfolio_id,
                    PortfolioAccount.deleted == false(),
                ),
                "default",
                model=PortfolioAccount,
            )
        )
    )


def all_mine(s, user_id: str) -> list[Account]:
    """My own accounts, and those shared with me that I count in my totals (S10.7)."""
    counted = counted_for(s, user_id)
    return [a for a, _ in access.accounts(s, user_id) if a.ownerId == user_id or a.id in counted]


def seen_accounts(s, user_id: str, p: Portfolio | None) -> list[Account]:
    """The portfolio's accounts this user can see (S5.1.1)."""
    if p is None:
        return all_mine(s, user_id)
    ids = member_ids(s, p.id)
    return [a for a, _ in access.accounts(s, user_id, Account.id.in_(ids))]


def value_of(s, accounts: list[Account], day: dt.date | None = None) -> Decimal:
    total = Decimal(0)
    valuation.price_ahead(s, [repo.load(s, a) for a in accounts if atypes.investing(a.type)], day)
    for a in accounts:
        total += valuation.account_value(s, repo.load(s, a), atypes.investing(a.type), day)
    return total


def _named(a: Account, shared: bool) -> BuiltFrom:
    return BuiltFrom(id=a.id, name=a.name, type=a.type, typeLabel=atypes.LABELS[a.type],
                     shared=shared)  # fmt: skip


def built_from(s, p: Portfolio, seen: list[Account]) -> list[BuiltFrom]:
    """Every account a portfolio is built from, by name, kind and id, shared with its viewer
    or not (S10.3.4): its owner's own, and another's shared with the owner only when it is
    shared with the viewer too (R3.4)."""
    shown = {a.id for a in seen}
    ids = member_ids(s, p.id)
    with scoping.as_server(s, "the accounts a portfolio is built from, by name", False) as srv:
        return [
            _named(a, a.id in shown)
            for a in srv.scalars(
                ordered(
                    select(Account).where(
                        Account.id.in_(ids),
                        Account.deleted == false(),
                        or_(Account.ownerId == p.ownerId, Account.id.in_(shown)),
                    ),
                    "default",
                )
            )
        ]


# "All my accounts": the reader's own, made of their accounts, never changed, shared or
# deleted (S5.1).
IMPLICIT = Perms(False, False, False, False, True)


def shape(s, user: User, p: Portfolio | None, held: Perms) -> PortfolioRow:
    seen = seen_accounts(s, user.id, p)
    if p is None:
        return PortfolioRow(
            id=ALL,
            name="All my accounts",
            implicit=True,
            ownerId=user.id,
            ownerName=user.displayName,
            ownerAvatar=user.avatar,
            access=Access.of(IMPLICIT),
            benchmark="VT",
            accountIds=[a.id for a in seen],
            builtFrom=[_named(a, True) for a in seen],
            value=value_of(s, seen),
            sharedWith=0,
            notes=None,
            version=1,
        )
    owner = s.get(User, p.ownerId)
    shared = len(access.holders_of(s, Portfolio, p.id)) - 1 if held.shareable else 0
    return PortfolioRow(
        id=p.id,
        name=p.name,
        implicit=False,
        ownerId=p.ownerId,
        ownerName=owner.displayName,
        ownerAvatar=owner.avatar,
        access=Access.of(held),
        benchmark=p.benchmark,
        accountIds=[a.id for a in seen],
        builtFrom=built_from(s, p, seen),
        value=value_of(s, seen),
        sharedWith=shared,
        notes=p.notes,
        version=p.version,
    )


def _check(s, user_id: str, body) -> list[FieldError]:
    errors = []
    if not body.name.strip() or len(body.name) > 80:
        errors.append(FieldError("name", "name-invalid", "Must be a name of 1 to 80 characters."))
    if body.benchmark not in BENCHMARKS:
        errors.append(
            FieldError(
                "benchmark",
                "benchmark-invalid",
                "Must be a benchmark such as VT, SPY or a 60/40 mix.",
            )
        )
    mine = {a.id for a, _ in access.accounts(s, user_id)}
    if any(a not in mine for a in body.accountIds):
        errors.append(
            FieldError(
                "accountIds",
                "account-unknown",
                "Must be accounts you own or that are shared with you.",
            )
        )
    return errors


def _set_members(s, p: Portfolio, wanted: list[str], by: str) -> None:
    current = {
        m.accountId: m
        for m in s.scalars(
            ordered(select(PortfolioAccount).where(PortfolioAccount.portfolioId == p.id), "default")
        )
    }
    now = clock.now()
    for aid in dict.fromkeys(wanted):
        m = current.get(aid)
        if m is None:
            s.add(PortfolioAccount(portfolioId=p.id, accountId=aid, createdAt=now))
        elif m.deleted:
            m.restore()
    for aid, m in current.items():
        if aid not in wanted and not m.deleted:
            m.mark_deleted(by, now)


@router.get("/portfolios", response_model=list[PortfolioRow])
def list_portfolios(request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        return [shape(s, c.user, None, IMPLICIT)] + [
            shape(s, c.user, p, perms)
            for p, perms in access.listing(s, Portfolio, c.id, sorting="default")
        ]


@router.get("/portfolios/{portfolio_id}", response_model=PortfolioRow)
def get_portfolio(portfolio_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        if portfolio_id == ALL:
            return shape(s, c.user, None, IMPLICIT)
        p, held = access.portfolio(s, c.id, portfolio_id)
        return shape(s, c.user, p, held)


class PortfolioRecord(Model):
    """A portfolio as a draft saves it (S5.1): its accounts are its owner's choice."""

    name: str
    accountIds: list[IdOf("Acct")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    benchmark: str = "VT"
    notes: str | None = None


def _portfolio_create(ctx, record_id: str, body: PortfolioRecord) -> None:
    s, c = ctx.s, ctx.caller
    refuse_all(_check(s, c.id, body))
    p = Portfolio(id=record_id, ownerId=c.id, name=body.name.strip(), benchmark=body.benchmark,
                  notes=body.notes)  # fmt: skip
    s.add(p)
    s.flush()
    _set_members(s, p, body.accountIds, c.id)
    activity.record(s, "portfolio.created", actor=c.id, subject_kind="portfolio",
                    subject_id=p.id, owner=c.id)  # fmt: skip


def _portfolio_editable(ctx, record_id: str) -> Portfolio:
    return access.portfolio(ctx.s, ctx.caller.id, record_id, "write")[0]


def _portfolio_current(ctx, p: Portfolio) -> dict:
    return {"name": p.name, "accountIds": member_ids(ctx.s, p.id), "benchmark": p.benchmark,
            "notes": p.notes}  # fmt: skip


def _portfolio_update(ctx, p: Portfolio, body: PortfolioRecord) -> None:
    s, c = ctx.s, ctx.caller
    _, held = access.portfolio(s, c.id, p.id, "write")
    moved = set(body.accountIds) != set(member_ids(s, p.id))
    # The accounts are judged only when they change: a writer may not see them all (S5.1.1),
    # and the session reads what the caller sees, so unchanged ones would read as unknown.
    refuse_all([e for e in _check(s, p.ownerId, body) if moved or e.field != "accountIds"])
    fields = []
    for f in ("name", "benchmark", "notes"):
        value = getattr(body, f)
        if value != getattr(p, f):
            setattr(p, f, value.strip() if isinstance(value, str) and f == "name" else value)
            fields.append(f)
    if moved:
        if not held.configurable:
            raise refuse("accountIds", "owner-only", "Only the owner chooses the accounts.", 403)
        _set_members(s, p, body.accountIds, c.id)
        # Its accounts are rows of their own, so its stamp is set by hand and its version moves
        # with them. A stamp set to the instant it already holds (a fixed clock, S12.9) moves
        # nothing, so then, with nothing else of it changed, the version is moved by hand.
        now = clock.now()
        if not fields and p.updatedAt == now:
            p.version += 1
        p.updatedAt = now
        fields.append("accounts")
    if fields:
        activity.record(s, "portfolio.updated", actor=c.id, subject_kind="portfolio",
                        subject_id=p.id, owner=p.ownerId, detail={"fields": fields})  # fmt: skip


def _portfolio_delete(ctx, p: Portfolio) -> None:
    s, c = ctx.s, ctx.caller
    access.portfolio(s, c.id, p.id, "deletable")
    p.mark_deleted(c.id)
    activity.record(s, "portfolio.deleted", actor=c.id, subject_kind="portfolio",
                    subject_id=p.id, owner=p.ownerId)  # fmt: skip


def _portfolio_read(ctx, record_id: str) -> PortfolioRow:
    p, held = access.portfolio(ctx.s, ctx.caller.id, record_id)
    return shape(ctx.s, ctx.caller.user, p, held)


save.register(
    save.Kind(
        prefix="Portf",
        entity=Portfolio,
        fields=PortfolioRecord,
        create=_portfolio_create,
        editable=_portfolio_editable,
        current=_portfolio_current,
        update=_portfolio_update,
        delete=_portfolio_delete,
        read=_portfolio_read,
    )
)


# ---------- performance and holdings (S5.2) ----------


class SeriesPoint(Model):
    date: dt.date
    value: Money
    contributions: Money
    benchmark: Money | None


class PortfolioSeries(Model):
    points: list[SeriesPoint]
    benchmark: str
    twr: str | None
    irr: str | None
    contributed: Money
    growth: Money
    start: Money
    end: Money


class ReturnRow(Model):
    id: str
    name: str
    periods: dict[str, str | None]
    # The periods with no money in them at any point: a dash that says so (S5.2.2).
    empty: list[str]


class PortfolioLot(LotRow):
    """A lot of a portfolio's holding, in one of its accounts (S5.2.3.2)."""

    accountId: str
    account: str


class HoldingTotal(Model):
    instrumentId: str
    symbol: str
    name: str | None
    instrumentClass: str
    quantity: Quantity
    price: Quantity | None
    priceAsOf: dt.date | None
    priceSource: str | None
    stale: bool
    value: Money | None
    costBasis: Money | None
    gain: Money | None
    weight: Ratio | None
    accounts: list[str]
    day: Ratio | None = None  # the change on the price's own day (S5.2.3.1)
    lots: list[PortfolioLot] = Field(default_factory=list)  # across its accounts, oldest first


class OtherHolding(Model):
    """A part that isn't a security (S5.2.3): what a loan owes (negative) or an item."""

    kind: str  # "loan" or "item"
    name: str
    account: str
    accountId: str
    accountType: str
    value: Money
    weight: Ratio | None


class AllocationSlice(Model):
    """One asset class of the allocation (S5.2.4): its value and its share in percent."""

    assetClass: str
    value: Money
    weight: Ratio


class PortfolioHoldings(Model):
    holdings: list[HoldingTotal]
    others: list[OtherHolding]  # loans and items, each its own row
    cash: Money
    total: Money  # the portfolio's value: cash, holdings, items, less what loans owe
    optionsValue: Money | None  # its options' market value
    capitalAtRisk: Money | None  # beside it (S3.5.6)
    capitalAtRiskUnlimited: bool = False  # an open strategy's risk is unlimited
    allocation: list[AllocationSlice]  # by asset class (S5.2.4)


def _target(s, c: Caller, portfolio_id: str) -> tuple[Portfolio | None, list[Account], str]:
    if portfolio_id == ALL:
        return None, all_mine(s, c.id), "VT"
    p, _ = access.portfolio(s, c.id, portfolio_id)
    return p, seen_accounts(s, c.id, p), p.benchmark


@router.get("/portfolios/{portfolio_id}/series", response_model=PortfolioSeries)
def portfolio_series(
    portfolio_id: str,
    request: Request,
    c: Caller = Depends(caller),
    metric: str = Query("value", pattern="^value$"),
    range: str = Query("1Y", pattern="^(1M|3M|YTD|1Y|5Y|All)$"),
):
    """Value over time with contributions apart from growth, against the benchmark, and the
    period's time- and money-weighted returns (S5.2.1, S5.2.3)."""
    today = figures.today()
    with server(request).db.read(user=c.id) as s:
        _, accounts, bench = _target(s, c, portfolio_id)
        with scoping.as_server(
            s, "a portfolio's figures, over the accounts its viewer reads"
        ) as srv:
            accounts = [srv.get(Account, a.id) for a in accounts]
            first = figures.first_day(range, today, figures.earliest(srv, accounts))
            comb = figures.combine(srv, accounts, first, today, figures.step_for(first, today))
            values = comb.values
            contrib = figures.contributions(values, comb.flow)
            index = figures.benchmark_index(srv, bench, first, today)
            bench_values = dict(perf.benchmark(values, comb.flow, index))
            start = values[0][1] if values else Decimal(0)
            end = values[-1][1] if values else Decimal(0)
            put_in = (contrib[-1][1] - start) if contrib else Decimal(0)
            rate = perf.irr(values[0][0], start, comb.flow, values[-1][0], end) if values else None
            return PortfolioSeries(
                points=[
                    SeriesPoint(date=d, value=v, contributions=cv, benchmark=bench_values.get(d))
                    for (d, v), (_, cv) in zip(values, contrib, strict=True)
                ],
                benchmark=bench,
                twr=figures.fmt_rate(perf.twr(values, comb.flow)),
                irr=figures.fmt_rate(rate),
                contributed=put_in,
                growth=end - start - put_in,
                start=start,
                end=end,
            )


@router.get("/portfolios/{portfolio_id}/returns", response_model=list[ReturnRow])
def portfolio_returns(portfolio_id: str, request: Request, c: Caller = Depends(caller)):
    """Time-weighted returns per period, per account and for the portfolio (S5.2.3)."""
    today = figures.today()
    with server(request).db.read(user=c.id) as s:
        p, accounts, _ = _target(s, c, portfolio_id)
        with scoping.as_server(
            s, "a portfolio's returns, over the accounts its viewer reads"
        ) as srv:
            accounts = [srv.get(Account, a.id) for a in accounts]
            first = today - dt.timedelta(days=figures.RANGE_DAYS["5Y"])
            step = 7
            rows = []
            # A closed account counts up to the day it closed; a deleted one, a correction, not at
            # all (R3.10).
            total = figures.combine(srv, accounts, first, today, step)
            for a in accounts:
                led = repo.load(srv, a)
                flow = valuation.flows(srv, led, atypes.investing(a.type), first, today)
                rows.append(_return_row(a.id, a.name, total.byAccount[a.id], flow, today))
            name = p.name if p else "All my accounts"
            rows.append(_return_row(portfolio_id, name, total.values, total.flow, today))
            return rows


def _return_row(row_id: str, name: str, values, flow, today: dt.date) -> ReturnRow:
    returns = figures.period_returns(values, flow, today)
    return ReturnRow(
        id=row_id,
        name=name,
        periods={k: figures.fmt_rate(v) for k, v in returns.items()},
        empty=figures.empty_periods(values, flow, today),
    )


@router.get(
    "/portfolios/{portfolio_id}/holdings/{instrument_id}/trades", response_model=list[TradeMark]
)
def portfolio_holding_trades(
    portfolio_id: str, instrument_id: str, request: Request, c: Caller = Depends(caller)
):
    """A holding's buys and sells in the portfolio's accounts its viewer reads (S5.2.3.3)."""
    with server(request).db.read(user=c.id) as s:
        _, accounts, _ = _target(s, c, portfolio_id)
        return trade_marks(s, accounts, instrument_id)


@router.get("/portfolios/{portfolio_id}/holdings", response_model=PortfolioHoldings)
def portfolio_holdings(portfolio_id: str, request: Request, c: Caller = Depends(caller)):
    """What the portfolio's visible accounts hold, added up by instrument."""
    from .. import projections
    from ..store.entities.accounts import Instrument

    with server(request).db.read(user=c.id) as s:
        _, accounts, _ = _target(s, c, portfolio_id)
        every: list[valuation.Part] = []
        by: dict[str, dict] = {}
        others: list[tuple[valuation.Part, Account]] = []
        cash = Decimal(0)
        opts = Decimal(0)
        risk: Decimal | None = Decimal(0)
        any_open = False
        valuation.price_ahead(s, [repo.load(s, a) for a in accounts if atypes.investing(a.type)])
        for a in accounts:
            led = repo.load(s, a)
            investing = atypes.investing(a.type)
            open_lots = led.replay().open if investing else []
            if investing:
                v, r, held = strat.risk_of_account(s, led)
                opts, any_open = opts + v, any_open or held
                risk = None if risk is None or r is None else risk + r
            for part in valuation.parts(s, led, investing):
                every.append(part)
                if part.kind == "cash":
                    cash += part.value
                    continue
                if part.kind in ("loan", "item"):
                    others.append((part, a))
                    continue
                pos = part.position
                h = by.setdefault(
                    pos.instrumentId,
                    {
                        "qty": Decimal(0),
                        "value": Decimal(0),
                        "basis": Decimal(0),
                        "known": True,
                        "priced": True,
                        "price": pos.price,
                        "owner": a.ownerId,
                        "accounts": [],
                        "lots": [],
                    },
                )
                h["lots"] += [
                    PortfolioLot(**x.model_dump(), accountId=a.id, account=a.name)
                    for x in lot_rows(open_lots, pos.instrumentId)
                ]
                h["qty"] += pos.quantity
                if pos.value is None:
                    h["priced"] = False
                else:
                    h["value"] += pos.value
                if pos.costBasis is None:
                    h["known"] = False
                else:
                    h["basis"] += pos.costBasis
                h["accounts"].append(a.name)
        insts = {
            i.id: i
            for i in s.scalars(ordered(select(Instrument).where(Instrument.id.in_(by)), "default"))
        }
        held = sum((h["value"] for h in by.values()), Decimal(0))
        owed = sum((p.value for p, _ in others if p.kind == "loan"), Decimal(0))
        items = sum((p.value for p, _ in others if p.kind == "item"), Decimal(0))
        total = cash + held + items + owed
        # A weight is a share of what is held, so what a loan owes takes none and moves none.
        gross = cash + held + items

        def weight(v: Decimal | None) -> Decimal | None:
            return (v / gross * 100).quantize(Decimal("0.1")) if v is not None and gross else None

        # Each holding's Day is its price's, for the owner whose price it is (S4.10).
        days: dict[str, Decimal] = {}
        for owner in {h["owner"] for h in by.values()}:
            mine = {i: h["price"] for i, h in by.items() if h["owner"] == owner and h["price"]}
            days |= valuation.day_changes(s, mine, owner=owner)
        out = []
        for iid, h in sorted(by.items(), key=lambda kv: -kv[1]["value"]):
            inst = insts[iid]
            value = h["value"] if h["priced"] else None
            basis = h["basis"] if h["known"] else None
            price = h["price"]
            out.append(
                HoldingTotal(
                    instrumentId=iid,
                    symbol=inst.symbol,
                    name=inst.name,
                    instrumentClass=inst.instrumentClass,
                    quantity=h["qty"],
                    price=price.price if price else None,
                    priceAsOf=price.asOf if price else None,
                    priceSource=price.source if price else None,
                    stale=bool(price and price.stale),
                    value=value,
                    costBasis=basis,
                    gain=value - basis if value is not None and basis is not None else None,
                    weight=weight(value),
                    accounts=sorted(set(h["accounts"])),
                    day=days.get(iid),
                    lots=sorted(h["lots"], key=lambda x: (x.acquiredOn, x.account)),
                )
            )
        return PortfolioHoldings(
            holdings=out,
            others=[
                OtherHolding(
                    kind=p.kind,
                    name=p.name,
                    account=a.name,
                    accountId=a.id,
                    accountType=a.type,
                    value=p.value,
                    weight=None if p.kind == "loan" else weight(p.value),
                )
                for p, a in sorted(others, key=lambda pa: (pa[0].kind, -pa[0].value))
            ],
            cash=cash,
            total=total,
            optionsValue=opts if any_open else None,
            capitalAtRisk=risk if any_open else None,
            capitalAtRiskUnlimited=any_open and risk is None,
            allocation=[
                AllocationSlice(assetClass=k, value=v, weight=w)
                for k, v, w in projections.allocation(s, every)
            ],
        )
