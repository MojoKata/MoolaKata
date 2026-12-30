"""Charitable giving (requirements S7.9, S12.2.9): the year's plan, target and progress,
donations of every type (shares from a lot, into or from a donor-advised fund), organizations
with their pledges, and the acknowledgments the tax rules need."""

import datetime as dt
import json
from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import false, select

from .. import access, activity, clock, documents, exactjson, giving, ids
from ..access import Perms
from ..errors import FieldError, Problem, not_of_kind, refuse, refuse_all
from ..ledger.lots import long_term as held_long
from ..store.entities.accounts import (
    Account,
    Category,
    Instrument,
    Lot,
    LotPick,
    Split,
    Transaction,
)
from ..store.entities.giving import Donation, GivingPlan, Organization
from ..store.repos import ledger as repo
from ..store.sortings import sort_key
from . import save
from .conventions import (
    Access,
    ExactRoute,
    IdOf,
    Model,
    Money,
    Quantity,
    Ratio,
    SaidText,
)
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["giving"])


# ---- The plan (S7.9.1, S7.9.2) ----


class PlanIn(Model):
    year: int
    targetKind: str = "percent"
    percent: Money | None = Decimal(10)
    amount: Money | None = None
    incomeBasis: str = "take-home"
    income: Money | None = None
    dafCounted: str = "funded"


class PlanOut(Model):
    id: str
    year: int
    targetKind: str
    percent: Money | None
    amount: Money | None
    incomeBasis: str
    income: Money | None
    dafCounted: str
    access: Access
    ownerId: str  # whose accounts a donation added to it is paid from (S7.9.1)
    ownerName: str
    version: int


class Share(Model):
    label: str
    amount: Money


class YearPct(Model):
    year: int
    percent: Ratio | None


class FundOut(Model):
    accountId: str
    name: str
    institution: str | None
    balance: Money
    contributed: Money
    granted: Money


class GivingView(Model):
    year: int
    plan: PlanOut | None  # the plan shown: one's own, or the one chosen of `shared`
    shared: list[PlanOut]  # the year's plans shared with the caller, to choose (S7.9.1)
    income: Money
    target: Money
    given: Money  # counted toward the target
    pace: Money  # the even pace to the target, as of today
    pledged: Money  # pledges still due this year
    projected: Money  # given and pledged
    byMonth: list[Money]
    byOrganization: list[Share]
    byCause: list[Share]
    byKind: list[Share]
    history: list[YearPct]
    funds: list[FundOut]
    missingAcks: int
    notes: list[SaidText]


def _plan_out(s, p: GivingPlan, held: Perms) -> PlanOut:
    from ..store.entities.users import User

    return PlanOut(
        id=p.id,
        year=p.year,
        targetKind=p.targetKind,
        percent=p.percent,
        amount=p.amount,
        incomeBasis=p.incomeBasis,
        income=p.income,
        dafCounted=p.dafCounted,
        access=Access.of(held),
        ownerId=p.ownerId,
        ownerName=s.get(User, p.ownerId).displayName,
        version=p.version,
    )


def _shares(d: dict[str, Decimal]) -> list[Share]:
    return [Share(label=k, amount=v) for k, v in sorted(d.items(), key=lambda x: -x[1]) if v]


def _shown(s, c: Caller, year: int | None, plan_id: str | None):
    """The plan shown: one's own for the year, else the one chosen, which the caller reads
    (S7.9.1)."""
    plan, held = giving.plan_for(s, c.id, year, plan_id)
    if plan_id is not None and plan is None:
        raise Problem(404, "not-found", "Not found")
    return plan, held


@router.get("/giving", response_model=GivingView)
def get_giving(
    request: Request,
    year: int | None = None,
    plan: IdOf("GvPln") | None = None,  # type: ignore[valid-type]
    c: Caller = Depends(caller),
):
    today = clock.today()
    year = year or today.year
    plan_id = plan
    with server(request).db.read(user=c.id) as s:
        plan, held = _shown(s, c, year, plan_id)
        who = giving.givers(plan, c.id)
        gifts = giving.donations(s, who, year)
        counted = [g for g in gifts if giving.counts(plan, g)]
        given = sum((g.amount for g in counted), Decimal(0))
        earned = giving.income(s, plan, who, year)
        goal = giving.target(plan, earned)
        orgs = giving.organizations(s, who)
        by_org: dict[str, Decimal] = {}
        by_cause: dict[str, Decimal] = {}
        by_kind: dict[str, Decimal] = {}
        for g in counted:
            by_org[g.name] = by_org.get(g.name, Decimal(0)) + g.amount
            by_kind[giving.KINDS[g.kind]] = by_kind.get(giving.KINDS[g.kind], Decimal(0)) + g.amount
            causes = (
                ["In the donor-advised fund"]
                if g.kind == "daf-contribution"
                else giving.causes_of(g.organization) or ["No cause"]
            )
            for cause in causes:
                by_cause[cause] = by_cause.get(cause, Decimal(0)) + g.amount / len(causes)
        pledged = (
            giving.pledged_ahead(list(orgs.values()), today, gifts)
            if year == today.year
            else Decimal(0)
        )
        history = []
        for y in range(year - 4, year + 1):
            gs = [g for g in giving.donations(s, who, y) if giving.counts(plan, g)]
            inc = giving.income(s, plan if y == year else None, who, y)
            total = sum((g.amount for g in gs), Decimal(0))
            history.append(
                YearPct(year=y, percent=round(float(total / inc * 100), 1) if inc else None)
            )
        return GivingView(
            year=year,
            plan=_plan_out(s, plan, held) if plan else None,
            shared=[_plan_out(s, p, h) for p, h in giving.shared(s, c.id, year)],
            income=earned,
            target=goal,
            given=given,
            pace=giving.pace(goal, today, year),
            pledged=pledged,
            projected=given + pledged,
            byMonth=giving.by_month(plan, gifts, year),
            byOrganization=_shares(by_org),
            byCause=_shares({k: v.quantize(Decimal("0.01")) for k, v in by_cause.items()}),
            byKind=_shares(by_kind),
            history=[h for h in history if h.percent is not None or h.year == year],
            funds=[
                FundOut(
                    accountId=f.account.id,
                    name=f.account.name,
                    institution=f.account.institution,
                    balance=f.balance,
                    contributed=f.contributed,
                    granted=f.granted,
                )
                for f in giving.funds(s, who, year, gifts)
            ],
            missingAcks=sum(1 for g in gifts if g.needsAck and not g.acknowledged),
            notes=giving.tax_notes(gifts),
        )


def _plan_checked(body: PlanIn) -> dict:
    e = []
    if body.targetKind not in ("percent", "amount"):
        e.append(FieldError("targetKind", "target-invalid", "Must be a percentage or an amount."))
    if body.targetKind == "percent" and not (body.percent and 0 < body.percent <= 100):
        e.append(FieldError("percent", "percent-invalid", "Must be between 0% and 100%."))
    if body.targetKind == "amount" and not (body.amount and body.amount > 0):
        e.append(FieldError("amount", "amount-invalid", "Must be more than zero."))
    if body.incomeBasis not in ("take-home", "gross", "agi"):
        e.append(FieldError("incomeBasis", "basis-invalid", "Must be take-home, gross or AGI."))
    if body.incomeBasis != "take-home" and not (body.income and body.income > 0):
        e.append(FieldError("income", "income-missing", "This field is required."))
    if body.dafCounted not in ("funded", "granted"):
        e.append(FieldError("dafCounted", "daf-invalid", "Must be when funded, or when it grants."))
    # A target is a percentage or an amount, never both; take-home income is the budget's
    # (S7.9.1): what the plan doesn't read is refused at it (R3.11), the percentage when sent,
    # not when it is the default an amount's plan leaves out.
    sent_percent = "percent" in body.model_fields_set
    e += not_of_kind(
        {
            "percent": body.percent if body.targetKind == "amount" and sent_percent else None,
            "amount": body.amount if body.targetKind == "percent" else None,
            "income": body.income if body.incomeBasis == "take-home" else None,
        }
    )
    refuse_all(e)
    return PlanIn.model_validate(body.model_dump(include=set(PlanIn.model_fields))).model_dump()


# ---- Organizations (S7.9.5) ----


class OrganizationIn(Model):
    name: str
    ein: str | None = None
    deductible: bool = True
    causes: list[str] = Field(default_factory=list)
    pledge: Money | None = None
    pledgeEvery: str | None = None
    notes: str | None = None


class OrganizationOut(OrganizationIn):
    id: str
    given: Money  # this year
    access: Access
    version: int


def _given_to(s, owners: list[str]) -> dict[str, Decimal]:
    """What was given to each of the owners' organizations this year."""
    given: dict[str, Decimal] = {}
    for g in giving.donations(s, owners, clock.today().year):
        if g.organization is not None and g.kind != "daf-contribution":
            given[g.organization.id] = given.get(g.organization.id, Decimal(0)) + g.amount
    return given


def _org_out(s, c: Caller, o: Organization, given: dict[str, Decimal]) -> OrganizationOut:
    return OrganizationOut(
        id=o.id,
        name=o.name,
        ein=o.ein,
        deductible=o.deductible,
        causes=json.loads(o.causes),
        pledge=o.pledge,
        pledgeEvery=o.pledgeEvery,
        notes=o.notes,
        given=given.get(o.id, Decimal(0)),
        access=Access.of(access.perms(s, Organization, o.id, c.id) or access.READ),
        version=o.version,
    )


def _orgs_view(s, c: Caller, plan_id: str | None = None) -> list[OrganizationOut]:
    """The organizations of the plan shown: one's own, or those of the plan chosen."""
    plan, _ = _shown(s, c, None if plan_id else clock.today().year, plan_id)
    who = giving.givers(plan, c.id)
    given = _given_to(s, who)
    return [
        _org_out(s, c, o, given)
        for o in sorted(giving.organizations(s, who).values(), key=sort_key(Organization))
    ]


def _org_values(body: OrganizationIn) -> dict:
    e = []
    if not body.name.strip():
        e.append(FieldError("name", "name-missing", "This field is required."))
    if body.ein and not (
        len(body.ein.replace("-", "")) == 9 and body.ein.replace("-", "").isdigit()
    ):
        e.append(FieldError("ein", "ein-invalid", "Must be nine digits, such as 36-2167053."))
    if body.pledge is not None and body.pledge <= 0:
        # A pledge is an amount promised; none is left blank, and 0 is refused (R3.11).
        e.append(FieldError("pledge", "amount-invalid", "Must be more than zero."))
    if body.pledge and body.pledgeEvery not in ("month", "year"):
        e.append(FieldError("pledgeEvery", "every-invalid", "Must be a month or a year."))
    if body.pledge is None:
        # How often is a pledge's alone (R3.11).
        e += not_of_kind({"pledgeEvery": body.pledgeEvery})
    refuse_all(e)
    return {
        "name": body.name.strip(),
        "ein": (body.ein or "").strip() or None,
        "deductible": body.deductible,
        "causes": exactjson.dumps(sorted({x.strip() for x in body.causes if x.strip()})),
        "pledge": body.pledge,
        "pledgeEvery": body.pledgeEvery if body.pledge else None,
        "notes": body.notes or None,
    }


@router.get("/giving/organizations", response_model=list[OrganizationOut])
def list_organizations(
    request: Request,
    plan: IdOf("GvPln") | None = None,  # type: ignore[valid-type]
    c: Caller = Depends(caller),
):
    with server(request).db.read(user=c.id) as s:
        return _orgs_view(s, c, plan)


def _writable_org(s, c: Caller, org_id: str) -> Organization:
    """Its owner's to change, and a writer's of one of the owner's plans (S10.3.2)."""
    return access.need(s, Organization, org_id, c.id, "writable")[0]


# ---- Donations (S7.9.3, S8.9) ----


class DonationIn(Model):
    date: dt.date
    kind: str
    organizationId: str | None = None
    amount: Money | None = None  # for shares, the market value; worked out when left out
    description: str | None = None  # goods given
    transactionId: str | None = None  # a transaction categorized Giving it records
    fromAccountId: str | None = None  # where the money or shares came from
    dafAccountId: str | None = None
    lotId: str | None = None  # shares: the lot they come from
    quantity: Quantity | None = None
    acknowledged: bool = False
    granted: bool | None = None
    notes: str | None = None


class DonationOut(Model):
    id: str | None
    date: dt.date
    kind: str
    kindLabel: str
    name: str
    organizationId: str | None
    amount: Money
    deductible: bool
    counted: bool
    needsAck: bool
    acknowledged: bool
    transactionId: str | None
    description: str | None
    symbol: str | None
    quantity: Quantity | None
    basis: Money | None
    longTerm: bool | None
    granted: bool | None
    notes: str | None
    # A donation's own; for a gift that is only a categorized transaction, its transaction's
    # (making it a donation is a change to it).
    access: Access
    version: int | None  # None for a gift that is only a categorized transaction


def _donation_out(s, c: Caller, plan, g: giving.Gift) -> DonationOut:
    d = g.record
    inst = s.get(Instrument, d.instrumentId) if d is not None and d.instrumentId else None
    return DonationOut(
        id=g.id,
        date=g.date,
        kind=g.kind,
        kindLabel=giving.KINDS[g.kind],
        name=g.name,
        organizationId=g.organization.id if g.organization else None,
        amount=g.amount,
        deductible=g.deductible,
        counted=giving.counts(plan, g),
        needsAck=g.needsAck,
        acknowledged=g.acknowledged,
        transactionId=g.transactionId,
        description=d.description if d else None,
        symbol=inst.symbol if inst else None,
        quantity=d.quantity if d else None,
        basis=d.basis if d else None,
        longTerm=d.longTerm if d else None,
        granted=d.granted if d else None,
        notes=d.notes if d else None,
        access=Access.of(
            (
                access.perms(s, Donation, d.id, c.id)
                if d is not None
                else access.perms(s, Transaction, g.transactionId, c.id)
            )
            or access.READ
        ),
        version=d.version if d else None,
    )


def donations_view(s, c: Caller, year: int, plan_id: str | None = None) -> list[DonationOut]:
    plan, _ = _shown(s, c, year, plan_id)
    who = giving.givers(plan, c.id)
    return [_donation_out(s, c, plan, g) for g in giving.donations(s, who, year)]


@router.get("/giving/donations", response_model=list[DonationOut])
def list_donations(
    request: Request,
    year: int | None = None,
    plan: IdOf("GvPln") | None = None,  # type: ignore[valid-type]
    c: Caller = Depends(caller),
):
    with server(request).db.read(user=c.id) as s:
        return donations_view(s, c, year or clock.today().year, plan)


def _giving_category(s) -> str:
    """The shipped Giving category: added at every start, and never deleted (S7.2)."""
    return s.scalar(select(Category.id).where(Category.builtIn == "giving"))


def _split(s, txn_id: str) -> bool:
    return (
        s.scalars(
            select(Split.id).where(Split.transactionId == txn_id, Split.deleted == false())
        ).first()
        is not None
    )


def _txn(s, c: Caller, account_id: str, day, kind, amount, payee, **kw) -> Transaction:
    # A closed account has no money moving after the day it closed (S1.2).
    repo.within_open(s.get(Account, account_id), day)
    t = Transaction(
        id=ids.new_id("Txn"),
        accountId=account_id,
        date=day,
        kind=kind,
        amount=amount,
        payee=payee,
        createdById=c.id,
        **kw,
    )
    s.add(t)
    s.flush()
    return t


def _paid_from(
    s,
    c: Caller,
    owner: str,
    account_id: str,
    field: str = "fromAccountId",
    words: str = "Must be one of the plan owner's accounts you can change, or none.",
) -> Account:
    """An account a donation draws on (where its money or shares came from, the transaction
    it records, its fund): one the caller may write, and, into another's giving, one of that
    plan owner's (S7.9.1)."""
    if owner == c.id:
        return access.account(s, c.id, account_id, "write")[0]
    a = s.get(Account, account_id)
    held = access.perms(s, Account, account_id, c.id)
    if a is None or a.deleted or a.ownerId != owner or held is None or not held.writable:
        raise refuse(field, "account-not-plans", words)
    return a


def _shares_given(
    s, c: Caller, owner: str, body: DonationIn, to: str, fund: Account | None
) -> dict:
    """Shares from a lot: they leave the account without realizing a gain (S7.9.3), into the
    donor-advised fund for a contribution; held over a year, the deduction is their market
    value, else the lesser of that and their basis."""
    a = _paid_from(s, c, owner, body.fromAccountId or "")
    lot = s.get(Lot, body.lotId)
    if lot is None or lot.accountId != a.id or lot.deleted:
        raise refuse("lotId", "lot-unknown", "Must be a lot in that account.")
    open_lot = next((x for x in repo.load(s, a).replay().open if x.lotId == lot.id), None)
    qty = body.quantity or Decimal(0)
    if open_lot is None or not 0 < qty <= open_lot.quantity:
        raise refuse("quantity", "quantity-invalid", "Too much: at most what the lot still holds.")
    basis = (
        (open_lot.basis * qty / open_lot.quantity).quantize(Decimal("0.01"))
        if open_lot.basis is not None
        else None
    )
    # S3.1's one anniversary rule, from the day a wash sale's replacement is held from (S3.8.3).
    long_term = held_long(open_lot.heldFrom or lot.acquiredOn, body.date)
    value = body.amount
    if value is None:
        from .. import valuation

        owner = s.get(Account, lot.accountId).ownerId  # their own typed prices (S4.10)
        found = valuation.prices(s, [lot.instrumentId], body.date, owner=owner)
        price = found.get(lot.instrumentId)
        if price is None:
            raise refuse("amount", "value-missing", "Must be the shares' market value on the day.")
        value = (price.price * qty).quantize(Decimal("0.01"))
    out = _txn(
        s,
        c,
        a.id,
        body.date,
        "transfer-out",
        Decimal(0),
        to,
        instrumentId=lot.instrumentId,
        quantity=-qty,
        lotMethod="specific",
    )
    s.add(LotPick(saleId=out.id, lotId=lot.id, quantity=qty))
    if fund is not None:
        into = _txn(
            s,
            c,
            fund.id,
            body.date,
            "transfer-in",
            Decimal(0),
            a.name,
            instrumentId=lot.instrumentId,
            quantity=qty,
        )
        s.add(
            Lot(
                id=ids.new_id("Lot"),
                accountId=fund.id,
                instrumentId=lot.instrumentId,
                transactionId=into.id,
                acquiredOn=lot.acquiredOn,
                quantity=qty,
                costBasis=basis,
                basisMissing=basis is None,
            )
        )
        out.transferId, into.transferId = into.id, out.id
    return {
        "instrumentId": lot.instrumentId,
        "quantity": qty,
        "basis": basis,
        "longTerm": long_term,
        # The deduction: the market value held over a year, else the basis.
        "amount": value if long_term or basis is None else min(value, basis),
        "fromAccountId": a.id,
        "transactionId": out.id,
    }


# The fields a kind of donation has beyond those every kind has (S7.9.3): a contribution goes
# to no organization yet; only it and a grant name a fund; goods are given, not paid for, and
# a grant is paid by its fund; shares come from a lot, given or put into the fund; only goods
# are described, and only a grant is paid later (S7.9.2); a transaction recorded elsewhere is
# recorded as cash given (S7.3.1).
KIND_FIELDS = {
    "organizationId": ("cash", "goods", "securities", "qcd", "daf-grant"),
    "dafAccountId": ("daf-contribution", "daf-grant"),
    "fromAccountId": ("cash", "securities", "qcd", "daf-contribution"),
    "transactionId": ("cash",),
    "lotId": ("securities", "daf-contribution"),
    "quantity": ("securities", "daf-contribution"),
    "description": ("goods",),
    "granted": ("daf-grant",),
}


def _not_of_kind(body: DonationIn, kind: str, fields=tuple(KIND_FIELDS)) -> list[FieldError]:
    """Each of `fields` sent that the donation's kind doesn't have: refused at it, never taken
    and dropped (R3.11), when recorded and when changed."""
    if kind not in giving.KINDS:
        return []
    return not_of_kind(
        {f: getattr(body, f) for f in fields},
        [f for f, kinds in KIND_FIELDS.items() if kind in kinds],
    )


def _record(s, c: Caller, body: DonationIn, donation_id: str) -> Donation:
    e = []
    if body.kind not in giving.KINDS:
        e.append(FieldError("kind", "kind-invalid", "Must be one of the kinds of donation."))
    needs_org = body.kind not in ("daf-contribution",)
    if needs_org and not body.organizationId:
        e.append(FieldError("organizationId", "organization-missing", "This field is required."))
    if body.kind in ("daf-contribution", "daf-grant") and not body.dafAccountId:
        e.append(FieldError("dafAccountId", "fund-missing", "This field is required."))
    # Appreciated shares come from a lot (S7.9.3): without one no shares are given.
    if body.kind == "securities" and not body.lotId:
        e.append(FieldError("lotId", "lot-missing", "This field is required."))
    # Shares and a transaction recorded give their own amount when it is left out; anything
    # else is typed, and a blank is never read as $0 (R3.11). An amount sent is more than zero,
    # whatever it is of.
    given = body.lotId or body.transactionId
    if (body.amount is None and not given) or (body.amount is not None and body.amount <= 0):
        e.append(FieldError("amount", "amount-invalid", "Must be more than zero."))
    if body.kind == "goods" and not (body.description or "").strip():
        e.append(FieldError("description", "description-missing", "This field is required."))
    e += _not_of_kind(body, body.kind)
    # Cash recorded from a transaction is paid as that transaction was (S7.3.1).
    if body.kind == "cash" and body.transactionId:
        e += not_of_kind({"fromAccountId": body.fromAccountId})
    refuse_all(e)
    org = None
    owner = _adding_to(s, c, body.planId, body.date.year)
    if body.organizationId:
        org = _org_of(s, owner, body.organizationId)
    fund = None
    if body.dafAccountId:
        fund = _paid_from(
            s,
            c,
            owner,
            body.dafAccountId,
            "dafAccountId",
            "Must be one of the plan owner's donor-advised funds you can change.",
        )
        if fund.type != "daf":
            raise refuse(
                "dafAccountId", "not-a-fund", "Must be a donor-advised fund from the list."
            )
    values = {
        "date": body.date,
        "kind": body.kind,
        "organizationId": org.id if org else None,
        "description": (body.description or "").strip() or None,
        "dafAccountId": fund.id if fund else None,
        "acknowledged": body.acknowledged,
        "granted": body.granted,
        "notes": body.notes or None,
        "amount": body.amount,
    }
    # Every kind names its organization but a contribution, which names its fund.
    to = org.name if org else fund.name
    if body.lotId:
        values.update(_shares_given(s, c, owner, body, to, fund))
    elif body.transactionId:
        t = s.get(Transaction, body.transactionId)
        if t is None or t.deleted:
            raise refuse("transactionId", "not-found", "No such transaction.")
        if t.amount >= 0:
            # What it gives is what left the account: money coming in gives nothing (S7.9.3).
            raise refuse(
                "transactionId", "transaction-not-out", "Must be a transaction of money going out."
            )
        _paid_from(
            s,
            c,
            owner,
            t.accountId,
            "transactionId",
            "Must be a transaction in one of the plan owner's accounts you can change.",
        )
        values["transactionId"] = t.id
        values["amount"] = -t.amount if body.amount is None else body.amount
        # An uncategorized one is filed under Giving; a split one keeps its parts (S7.3.1).
        if not t.categoryId and body.kind == "cash" and not _split(s, t.id):
            t.categoryId = _giving_category(s)
    elif body.fromAccountId:
        # Cash, a QCD or a contribution: only these are paid from an account.
        a = _paid_from(s, c, owner, body.fromAccountId)
        if fund is None:  # cash or a QCD, filed under Giving
            out = _txn(s, c, a.id, body.date, "withdrawal", -values["amount"], to,
                       categoryId=_giving_category(s))  # fmt: skip
        else:  # into the donor-advised fund: a transfer
            out = _txn(s, c, a.id, body.date, "transfer", -values["amount"], to)
            into = _txn(s, c, fund.id, body.date, "transfer", values["amount"], a.name)
            out.transferId, into.transferId = into.id, out.id
        values["transactionId"] = out.id
        values["fromAccountId"] = a.id
    elif body.kind == "daf-grant" and fund is not None:
        out = _txn(s, c, fund.id, body.date, "withdrawal", -values["amount"], to)
        values["transactionId"] = out.id
    d = Donation(id=donation_id, ownerId=owner, **values)
    s.add(d)
    s.flush()
    return d


def _out(s, c: Caller, d: Donation) -> DonationOut:
    """A donation read by its id, counted as the plan it is in counts (S7.9.4)."""
    plan = next(
        (p for p, _ in giving.plans(s, c.id) if p.ownerId == d.ownerId and p.year == d.date.year),
        None,
    )
    return _donation_out(s, c, plan, giving.gift(s, d, giving.organizations(s, [d.ownerId])))


def _writable(s, c: Caller, donation_id: str) -> Donation:
    """Its owner's to change, and a writer's of the owner's plan for its year (S10.3.2)."""
    return access.need(s, Donation, donation_id, c.id, "writable")[0]


def _org_of(s, owner: str, org_id: str) -> Organization:
    """One of the organizations of the giving a donation is in: its owner's (S7.9.1)."""
    o = s.get(Organization, org_id)
    if o is None or o.deleted or o.ownerId != owner:
        raise refuse(
            "organizationId", "organization-unknown", "Must be an organization from the list."
        )
    return o


def _adding_to(s, c: Caller, plan_id: str | None, year: int | None) -> str:
    """Whose giving a donation or organization added goes into: the caller's own, or that of
    the plan shown, chosen from those shared with them, when they may write to it; a write
    share's entries are its owner's (S7.9.1, S10.3)."""
    if plan_id is None:
        return c.id
    plan, held = giving.plan_for(s, c.id, None, plan_id)
    if plan is None:
        raise refuse("planId", "not-found", "Not found", 404)
    if not held.writable:
        raise Problem(
            403, "read-only", "Cannot change this plan: it is shared with you to read only."
        )
    if year is not None and plan.year != year:
        raise refuse("date", "date-outside-plan", f"Must be in {plan.year}, the plan's year.")
    return plan.ownerId


# ---------- the plan, organizations and donations in a dialog's draft (S12.15, S13.8.11) ----------


class GivingPlanRecord(PlanIn):
    """A year's giving plan as a draft saves it (S7.9.1)."""


def _gplan_create(ctx, record_id: str, body: GivingPlanRecord) -> None:
    values = _plan_checked(body)
    p, _ = giving.plan_for(ctx.s, ctx.caller.id, body.year)
    if p is not None:
        raise refuse("year", "plan-exists", "Already set: this year has its plan. Change it.", 409)
    ctx.s.add(GivingPlan(id=record_id, ownerId=ctx.caller.id, **values))


def _gplan_editable(ctx, record_id: str) -> GivingPlan:
    p = ctx.s.get(GivingPlan, record_id)
    held = access.perms(ctx.s, GivingPlan, record_id, ctx.caller.id)
    if p is None or p.deleted or held is None:
        raise Problem(404, "not-found", "Not found")
    if not held.writable:
        raise Problem(
            403, "read-only", "Cannot change this plan: it is shared with you to read only."
        )
    return p


def _gplan_update(ctx, p: GivingPlan, body: GivingPlanRecord) -> None:
    if body.year != p.year:
        raise refuse("year", "plan-fixed", "Cannot change a plan's year.")
    for k, v in _plan_checked(body).items():
        setattr(p, k, v)


def _gplan_read(ctx, record_id: str) -> PlanOut:
    p = ctx.s.get(GivingPlan, record_id)
    held = access.perms(ctx.s, GivingPlan, record_id, ctx.caller.id)
    return _plan_out(ctx.s, p, held or access.OWNER)


class OrganizationRecord(OrganizationIn):
    """An organization as a draft saves it (S7.9.5), added to the plan shown."""

    # One shared with the caller; none, their own (S7.9.1).
    planId: IdOf("GvPln") | None = None  # type: ignore[valid-type]


def _pledge_from(o: Organization | None, values: dict) -> dt.date | None:
    """The period a pledge is counted from (S7.9.5): the one it was set in, kept while its
    amount and period stay as they are; none without a pledge."""
    if not values["pledge"]:
        return None
    if o is not None and (o.pledge, o.pledgeEvery) == (values["pledge"], values["pledgeEvery"]):
        return o.pledgeFrom
    return giving.period_of(values["pledgeEvery"], clock.today())


def _org_create(ctx, record_id: str, body: OrganizationRecord) -> None:
    owner = _adding_to(ctx.s, ctx.caller, body.planId, None)
    values = _org_values(body)
    ctx.s.add(
        Organization(id=record_id, ownerId=owner, pledgeFrom=_pledge_from(None, values), **values)
    )


def _org_read(ctx, record_id: str) -> OrganizationOut:
    o = ctx.s.get(Organization, record_id)
    return _org_out(ctx.s, ctx.caller, o, _given_to(ctx.s, [o.ownerId]))


def _org_update(ctx, o: Organization, body: OrganizationRecord) -> None:
    values = _org_values(body)
    o.pledgeFrom = _pledge_from(o, values)
    for k, v in values.items():
        setattr(o, k, v)


class DonationRecord(DonationIn):
    """A donation as a draft saves it (S7.9.2): recorded whole; afterwards only what changes
    after the fact does, the acknowledgment arriving (its file among `documentIds`), a grant
    paid, the organization, notes."""

    documentIds: list[IdOf("Docmt")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    # The plan shown, to add it to: one shared with the caller; none, their own (S7.9.1).
    planId: IdOf("GvPln") | None = None  # type: ignore[valid-type]


AFTER = ("acknowledged", "granted", "notes", "organizationId", "documentIds")


def _donation_create(ctx, record_id: str, body: DonationRecord) -> None:
    s, c = ctx.s, ctx.caller
    d = _record(s, c, body, record_id)
    if body.documentIds:
        documents.keep_set(s, c.id, "donation", d.id, [], body.documentIds)
    activity.record(s, "donation.recorded", actor=c.id, owner=d.ownerId)


def _donation_current(ctx, d: Donation) -> dict:
    out = {f: getattr(d, f, None) for f in DonationIn.model_fields}
    out["documentIds"] = [r.id for r in documents.of_item(ctx.s, d.id, "donation")]
    out["planId"] = None  # where it was added: nothing to change once it is
    return out


def _donation_update(ctx, d: Donation, body: DonationRecord) -> None:
    s, c = ctx.s, ctx.caller
    current = _donation_current(ctx, d)
    fixed = [
        f
        for f in DonationRecord.model_fields
        if f not in (*AFTER, "planId") and getattr(body, f) != current[f]
    ]
    if fixed:
        raise refuse(
            fixed[0], "donation-fixed", "Recorded, a donation changes only after the fact."
        )
    # The rest is fixed, the transaction it made among it.
    refuse_all(_not_of_kind(body, d.kind, [f for f in KIND_FIELDS if f in AFTER]))
    d.acknowledged = body.acknowledged
    if body.granted is not None:
        d.granted = body.granted
    d.notes = body.notes or None
    if body.organizationId != current["organizationId"]:
        d.organizationId = _org_of(s, d.ownerId, body.organizationId).id
    if body.documentIds != current["documentIds"]:
        documents.keep_set(s, c.id, "donation", d.id, current["documentIds"], body.documentIds)
        if set(body.documentIds) - set(current["documentIds"]):
            d.acknowledged = True  # the acknowledgment's file: it has arrived


save.register(
    save.Kind(
        prefix="GvPln",
        entity=GivingPlan,
        fields=GivingPlanRecord,
        create=_gplan_create,
        editable=_gplan_editable,
        current=lambda ctx, p: {f: getattr(p, f) for f in PlanIn.model_fields},
        update=_gplan_update,
        delete=lambda ctx, p: p.mark_deleted(ctx.caller.id),
        read=_gplan_read,
    )
)
save.register(
    save.Kind(
        prefix="Orgzn",
        entity=Organization,
        fields=OrganizationRecord,
        create=_org_create,
        editable=lambda ctx, record_id: _writable_org(ctx.s, ctx.caller, record_id),
        current=lambda ctx, o: {
            **{f: getattr(o, f) for f in OrganizationIn.model_fields if f != "causes"},
            "causes": json.loads(o.causes or "[]"),
        },
        update=_org_update,
        delete=lambda ctx, o: o.mark_deleted(ctx.caller.id),
        read=_org_read,
    )
)
save.register(
    save.Kind(
        prefix="Dnatn",
        entity=Donation,
        fields=DonationRecord,
        create=_donation_create,
        editable=lambda ctx, record_id: _writable(ctx.s, ctx.caller, record_id),
        current=_donation_current,
        update=_donation_update,
        delete=lambda ctx, d: d.mark_deleted(ctx.caller.id),
        read=lambda ctx, record_id: _out(ctx.s, ctx.caller, ctx.s.get(Donation, record_id)),
    )
)
