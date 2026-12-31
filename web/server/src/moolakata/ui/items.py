"""Physical assets (requirements S1.10): a physical-asset account's items, each valued at spot,
from dated valuations or by depreciation; a property's improvements; photos and documents kept
as documents; selling an item; and precious metals summarized by metal."""

import datetime as dt
import itertools
from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import false, select

from .. import access, activity, assets, clock, documents, loans, people, valuation
from ..access import Perms
from ..errors import FieldError, Problem, not_of_kind, refuse, refuse_all, text_problems
from ..store import scoping, views
from ..store.entities.accounts import Account, Loan
from ..store.entities.assets import Improvement, Item, ItemValuation, ResidencePeriod
from ..store.entities.education import Person
from ..store.sortings import ordered
from ..store.tables import assets as asset_tables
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
from .documents import DocumentRow
from .documents import row as document_row

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["items"])

HOW = ("bought", "gift", "inherited")
VALUATIONS = ("spot", "valuations", "depreciation")
SOURCES = ("appraisal", "sale", "guide", "estimate")


class ItemIn(Model):
    name: str
    category: str | None = None
    description: str | None = None
    acquiredOn: dt.date
    acquiredHow: str = "bought"
    # A gift at the giver's basis: the day the giver's holding began; none is `acquiredOn`.
    heldFrom: dt.date | None = None
    costBasis: Money
    quantity: Quantity = Decimal(1)
    location: str | None = None
    serial: str | None = None
    condition: str | None = None
    insuredValue: Money | None = None
    policy: str | None = None
    notes: str | None = None
    valuation: str = "valuations"
    metal: str | None = None
    unitWeight: Quantity | None = None
    weightUnit: str | None = None
    purity: str | None = None  # ".9999", ".925", "22k"
    sellPremium: Money = Decimal(0)
    depreciationRate: Money | None = None
    address: str | None = None
    closingCosts: Money | None = None
    personalUse: bool = False


class ValuationOut(Model):
    id: str
    date: dt.date
    value: Money
    source: str
    note: str | None
    version: int


class ImprovementOut(Model):
    id: str
    date: dt.date
    description: str
    amount: Money
    version: int


class PeriodOut(Model):
    id: str
    personId: str
    personName: str  # shared with the reader or not (R3.14)
    fromDate: dt.date
    toDate: dt.date | None
    version: int


class SecuredLoan(Model):
    accountId: str
    name: str
    owed: Money


class Sale(Model):
    soldOn: dt.date
    proceeds: Money
    fees: Money
    gain: Money
    collectible: bool  # taxed at the collectibles rate (S1.10.5)
    deductible: bool  # a loss on personal-use property is not (S8.13)


class ItemRow(Model):
    id: str
    accountId: str
    name: str
    category: str | None
    acquiredOn: dt.date
    acquiredHow: str
    quantity: Quantity
    valuation: str
    metal: str | None
    fineOunces: Quantity | None
    basis: Money
    value: Money
    gain: Money
    years: Ratio  # how long it has been held
    latest: ValuationOut | None
    stale: bool
    sale: Sale | None
    loans: list[SecuredLoan]
    equity: Money | None
    version: int


class ItemDetail(ItemRow):
    heldFrom: dt.date | None
    description: str | None
    costBasis: Money
    location: str | None
    serial: str | None
    condition: str | None
    insuredValue: Money | None
    policy: str | None
    notes: str | None
    unitWeight: Quantity | None
    weightUnit: str | None
    purity: Quantity | None
    sellPremium: Money
    depreciationRate: Money | None
    address: str | None
    closingCosts: Money | None
    personalUse: bool
    spot: Money | None
    spotAsOf: dt.date | None
    valuations: list[ValuationOut]
    improvements: list[ImprovementOut]
    # A home's residence periods: each one person's span of it as their main home (S1.10.4).
    residencePeriods: list[PeriodOut]
    documents: list[DocumentRow]
    access: Access


class MetalOut(Model):
    metal: str
    ounces: Quantity
    cost: Money
    averageCost: Money | None
    spot: Money | None
    spotAsOf: dt.date | None
    value: Money
    gain: Money


class ItemsView(Model):
    items: list[ItemRow]
    metals: list[MetalOut]
    value: Money
    basis: Money
    gain: Money


class ValuationIn(Model):
    date: dt.date
    value: Money
    source: str = "estimate"
    note: str | None = None


class ImprovementIn(Model):
    date: dt.date
    description: str
    amount: Money


def _account(s, c: Caller, account_id: str, need: str = "read") -> tuple[Account, Perms]:
    a, held = access.account(s, c.id, account_id, need)
    if not assets.is_physical(a.type):
        raise Problem(409, "not-physical", "This account does not hold items.")
    return a, held


def _item(s, c: Caller, item_id: str, need: str = "read") -> tuple[Item, Account, Perms]:
    it = s.get(Item, item_id)
    if it is None or it.deleted:
        raise Problem(404, "not-found", "No such item.")
    a, held = _account(s, c, it.accountId, need)
    return it, a, held


def _secured(s, item_ids: list[str], day: dt.date) -> dict[str, list[SecuredLoan]]:
    """The live loans secured by each item, with what is owed on them."""
    out: dict[str, list[SecuredLoan]] = {i: [] for i in item_ids}
    if not item_ids:
        return out
    # A loan's terms are never deleted on their own (`_loan_delete` refuses): only with its
    # account, so a live account's are live. In the order they were made.
    rows = s.execute(
        ordered(
            select(Loan, Account)
            .join(Account, Account.id == Loan.accountId)
            .where(Loan.securedById.in_(item_ids), Account.deleted == false()),
            "default",
        )
    )
    for row, a in rows:
        owed = -loans.value(s, a, day)
        out[row.securedById].append(SecuredLoan(accountId=a.id, name=a.name, owed=owed))
    return out


def _valuation_out(v: ItemValuation) -> ValuationOut:
    return ValuationOut(
        id=v.id, date=v.date, value=v.value, source=v.source, note=v.note, version=v.version
    )


def _period_out(p: ResidencePeriod, names: dict[str, str]) -> PeriodOut:
    return PeriodOut(
        id=p.id,
        personId=p.personId,
        personName=names[p.personId],
        fromDate=p.fromDate,
        toDate=p.toDate,
        version=p.version,
    )


def _period_read(s, record_id: str) -> PeriodOut:
    p = s.get(ResidencePeriod, record_id)
    return _period_out(p, people.names(s, [p.personId]))


def _improvement_out(m: Improvement) -> ImprovementOut:
    return ImprovementOut(
        id=m.id, date=m.date, description=m.description, amount=m.amount, version=m.version
    )


def _sale(a: Account, it: Item, d: assets.Detail) -> Sale | None:
    g = assets.gain(it, d)
    if g is None:
        return None
    return Sale(
        soldOn=it.soldOn,
        proceeds=it.proceeds,
        fees=it.saleFees or Decimal(0),
        gain=g,
        collectible=assets.is_collectible(a.type, it),
        deductible=not (g < 0 and it.personalUse),
    )


def _row(a: Account, it: Item, d: assets.Detail, spot, secured, today) -> ItemRow:
    value = assets.value_on(it, d, today, spot)
    basis = assets.basis(it, d, today)  # the day the value is taken on
    latest = assets.latest_valuation(d, today)
    end = it.soldOn or today
    sale = _sale(a, it, d)
    return ItemRow(
        id=it.id,
        accountId=a.id,
        name=it.name,
        category=it.category,
        acquiredOn=it.acquiredOn,
        acquiredHow=it.acquiredHow,
        quantity=it.quantity,
        valuation=it.valuation,
        metal=it.metal,
        fineOunces=assets.fine_ounces(it).quantize(Decimal("0.0001"))
        if it.valuation == "spot"
        else None,
        basis=basis,
        value=value,
        gain=sale.gain if sale else value - basis,
        years=round((end - it.acquiredOn).days / 365.25, 1),
        latest=_valuation_out(latest) if latest else None,
        stale=assets.is_stale(it, d, today),
        sale=sale,
        loans=secured,
        equity=value - sum(x.owed for x in secured) if secured and sale is None else None,
        version=it.version,
    )


def view(s, a: Account) -> ItemsView:
    today = clock.today()
    items = assets.items_of(s, a)
    ds = assets.details(s, items)
    sp = assets.spots(s, items, today)
    sec = _secured(s, [i.id for i in items], today)
    rows = [
        _row(a, i, ds[i.id], sp[i.metal].price if i.metal in sp else None, sec[i.id], today)
        for i in items
    ]
    held = [r for r in rows if r.sale is None]
    return ItemsView(
        items=rows,
        metals=[MetalOut(**m.__dict__) for m in assets.metals(s, items, today)],
        # Nothing held, each is 0 (the model's Decimal).
        value=sum(r.value for r in held),
        basis=sum(r.basis for r in held),
        gain=sum(r.gain for r in held),
    )


def detail(s, c: Caller, it: Item, a: Account, held: Perms) -> ItemDetail:
    """An item; `held` is the reader's on its account, the item its child."""
    today = clock.today()
    d = assets.details(s, [it])[it.id]
    # A metal is only an item's at spot, and one at spot always has one (the save's rules):
    # without one, no spot.
    sp = assets.spots(s, [it], today).get(it.metal)
    sec = _secured(s, [it.id], today)[it.id]
    base = _row(a, it, d, sp.price if sp else None, sec, today)
    periods = assets.periods_of(s, it.id)
    names = people.names(s, [p.personId for p in periods])
    return ItemDetail(
        **base.model_dump(),
        heldFrom=it.heldFrom,
        description=it.description,
        costBasis=it.costBasis,
        location=it.location,
        serial=it.serial,
        condition=it.condition,
        insuredValue=it.insuredValue,
        policy=it.policy,
        notes=it.notes,
        unitWeight=it.unitWeight,
        weightUnit=it.weightUnit,
        purity=it.purity,
        sellPremium=it.sellPremium,
        depreciationRate=it.depreciationRate,
        address=it.address,
        closingCosts=it.closingCosts,
        personalUse=it.personalUse,
        spot=sp.price if sp else None,
        spotAsOf=sp.asOf if sp else None,
        valuations=[_valuation_out(v) for v in reversed(d.valuations)],
        improvements=[_improvement_out(m) for m in reversed(d.improvements)],
        residencePeriods=[_period_out(p, names) for p in periods],
        documents=[
            document_row(s, r, documents.perms_for(s, c.id, r) or access.READ, c.id)
            for r in documents.of_item(s, it.id)
        ],
        access=Access.of(held.child()),
    )


def history(s, it: Item, a: Account) -> list[tuple[dt.date, Decimal]]:
    """Its value at each month's end since it was acquired, and today's or the sale's, for the
    chart on its Valuation tab (S1.10.6): acquired by today and sold no earlier (the save's
    rules), its first month ends on or after the day acquired."""
    today = clock.today()
    d = assets.details(s, [it])[it.id]
    first = it.acquiredOn
    end = it.soldOn or today
    out = []
    pts = []
    inst = assets.find_metal(s, it.metal) if it.metal else None
    if inst is not None:
        pts = valuation.price_points(s, [inst.id], first, today, owner=a.ownerId)[inst.id]
    k = 0
    current = None
    # Each month by its count from year 0, so the months walked are known before the walk.
    for n in range(first.year * 12 + first.month - 1, end.year * 12 + end.month):
        year, month = divmod(n + 1, 12)  # the next month's, the day before whose first is the end
        day = min(dt.date(year, month + 1, 1) - dt.timedelta(days=1), end)
        while k < len(pts) and pts[k][0] <= day:
            current = pts[k][1]
            k += 1
        out.append((day, assets.value_on(it, d, day, current)))
    return out


def _clean(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


# The fields only some items have (`_values`).
KIND_FIELDS = ("heldFrom", "metal", "unitWeight", "weightUnit", "purity", "sellPremium",
               "depreciationRate", "address", "closingCosts")  # fmt: skip


def _values(body: ItemIn, account_type: str) -> dict:
    """The item's columns from the form, or every refusal at once."""
    e: list[FieldError] = []
    name = body.name.strip()
    e += text_problems("name", "name", name, 120)
    if body.acquiredHow not in HOW:
        e.append(FieldError("acquiredHow", "how-invalid", "Must be bought, a gift or inherited."))
    if body.acquiredOn > clock.today():
        e.append(FieldError("acquiredOn", "date-ahead", "Not after today."))
    # The giver's holding counts only for a gift, and began before it was given (S1.10.1).
    if body.heldFrom is not None and body.acquiredHow == "gift" and body.heldFrom > body.acquiredOn:
        e.append(
            FieldError("heldFrom", "held-from-after", "Must be on or before the day acquired.")
        )
    if body.costBasis < 0:
        e.append(FieldError("costBasis", "amount-invalid", "Must be zero or more."))
    if body.quantity <= 0:
        e.append(FieldError("quantity", "quantity-invalid", "Must be more than zero."))
    if body.valuation not in VALUATIONS:
        e.append(
            FieldError(
                "valuation", "valuation-invalid", "Must be spot, valuations or depreciation."
            )
        )
    # Closing costs are a property's (`has` below): another's are refused as not of its kind.
    for f in (
        ("insuredValue", "closingCosts") if account_type == "real-estate" else ("insuredValue",)
    ):
        v = getattr(body, f)
        if v is not None and v < 0:
            e.append(FieldError(f, "amount-invalid", "Must be zero or more."))
    purity = None
    if body.valuation == "spot":
        if body.metal not in assets.METAL_SYMBOLS:
            e.append(
                FieldError("metal", "metal-invalid", "Must be gold, silver, platinum or palladium.")
            )
        if body.unitWeight is None:
            e.append(FieldError("unitWeight", "weight-required", "This field is required."))
        elif body.unitWeight <= 0:
            e.append(FieldError("unitWeight", "weight-not-positive", "Must be more than zero."))
        if body.weightUnit not in assets.OUNCES:
            e.append(
                FieldError("weightUnit", "unit-invalid", "Must be troy ounces, grams or kilograms.")
            )
        try:
            purity = assets.parse_purity(body.purity)
        except ValueError:
            e.append(
                FieldError(
                    "purity", "purity-invalid", "Must be a fineness such as .9999, .925 or 22k."
                )
            )
        if not -50 <= body.sellPremium <= 100:
            e.append(FieldError("sellPremium", "premium-invalid", "Must be between −50% and 100%."))
    # As an account's notes are (S1.10.1).
    if body.notes and len(body.notes) > 20000:
        e.append(FieldError("notes", "notes-too-long", "At most 20,000 characters."))
    if body.valuation == "depreciation" and not (
        body.depreciationRate is not None and 0 < body.depreciationRate < 100
    ):
        e.append(FieldError("depreciationRate", "rate-invalid", "Must be a yearly percentage."))
    # What its acquisition, valuation and account don't have is refused at it (R3.11): a
    # giver's holding is a gift's (S1.10.1), a metal's weight and purity are valued at spot, a
    # rate is a depreciation's (S1.10.2), an address and closing costs a property's.
    spot = body.valuation == "spot"
    has = {"heldFrom"} if body.acquiredHow == "gift" else set()
    if spot:
        has |= {"metal", "unitWeight", "weightUnit", "purity", "sellPremium"}
    if body.valuation == "depreciation":
        has.add("depreciationRate")
    if account_type == "real-estate":
        has |= {"address", "closingCosts"}
    sent = {f: getattr(body, f) for f in KIND_FIELDS}
    sent["sellPremium"] = body.sellPremium or None  # 0 is no premium: what any item has
    e += not_of_kind(sent, has)
    refuse_all(e)
    return {
        "name": name,
        "category": _clean(body.category),
        "description": _clean(body.description),
        "acquiredOn": body.acquiredOn,
        "acquiredHow": body.acquiredHow,
        "heldFrom": body.heldFrom,
        "costBasis": body.costBasis,
        "quantity": body.quantity,
        "location": _clean(body.location),
        "serial": _clean(body.serial),
        "condition": _clean(body.condition),
        "insuredValue": body.insuredValue,
        "policy": _clean(body.policy),
        "notes": body.notes or None,
        "valuation": body.valuation,
        "metal": body.metal,
        "unitWeight": body.unitWeight,
        "weightUnit": body.weightUnit,
        "purity": purity,
        "sellPremium": body.sellPremium,
        "depreciationRate": body.depreciationRate,
        "address": _clean(body.address),
        "closingCosts": body.closingCosts,
        "personalUse": body.personalUse,
    }


def _record(s, kind: str, c: Caller, a: Account) -> None:
    activity.record(s, kind, actor=c.id, subject_kind="account", subject_id=a.id, owner=a.ownerId)


@router.get("/accounts/{account_id}/items", response_model=ItemsView)
def list_items(account_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        a, _ = _account(s, c, account_id)
        return view(s, a)


@router.get("/items/{item_id}", response_model=ItemDetail)
def get_item(item_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        it, a, held = _item(s, c, item_id)
        return detail(s, c, it, a, held)


class ItemHistory(Model):
    """An item's value at each month's end, and today's or its sale's: one series, not rows."""

    points: list[tuple[dt.date, Money]]


@router.get("/items/{item_id}/history", response_model=ItemHistory)
def get_history(item_id: str, request: Request, c: Caller = Depends(caller)):
    """Asked only when the item's Valuation tab opens, never with the item (S1.10.6)."""
    with server(request).db.read(user=c.id) as s:
        it, a, _ = _item(s, c, item_id)
        return ItemHistory(points=history(s, it, a))


class Securable(Model):
    id: str
    name: str
    accountId: str
    accountName: str


@router.get("/items", response_model=list[Securable])
def securable(request: Request, c: Caller = Depends(caller)):
    """Items a loan can be secured by: unsold property, vehicles and other assets the caller
    can see (S1.9.5)."""
    with server(request).db.read(user=c.id) as s:
        accts = {
            a.id: a
            for a, _ in access.accounts(s, c.id)
            if a.type in ("real-estate", "vehicle", "other-asset")
        }
        if not accts:
            return []
        rows = s.scalars(
            ordered(
                select(Item).where(
                    Item.accountId.in_(list(accts)), Item.deleted == false(), Item.soldOn.is_(None)
                ),
                "default",
            )
        )
        return [
            Securable(
                id=i.id, name=i.name, accountId=i.accountId, accountName=accts[i.accountId].name
            )
            for i in rows
        ]


# ---------- items, their valuations and improvements in a draft (S12.15, S13.8.11) ----------


class ItemRecord(ItemIn):
    """An item as a draft saves it, with its sale (S1.10.5) and the photos and documents kept
    with it (`documentIds`, a set of uploaded documents). Its valuations and improvements are
    records of their own."""

    accountId: IdOf("Acct")  # type: ignore[valid-type]
    soldOn: dt.date | None = None
    proceeds: Money | None = None
    saleFees: Money | None = None
    documentIds: list[IdOf("Docmt")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )


class ValuationRecord(ValuationIn):
    itemId: IdOf("Item")  # type: ignore[valid-type]


class ImprovementRecord(ImprovementIn):
    itemId: IdOf("Item")  # type: ignore[valid-type]


class PeriodRecord(Model):
    """A residence period (S1.10.4): one person's span of a home as their main home; no end,
    lived in still, or until the sale."""

    itemId: IdOf("Item")  # type: ignore[valid-type]
    personId: IdOf("Persn")  # type: ignore[valid-type]
    fromDate: dt.date
    toDate: dt.date | None = None


ITEM_FIELDS = tuple(f for f in ItemIn.model_fields if f != "purity")


def _sale_values(body: ItemRecord) -> dict:
    """Recorded, the gain or loss is realized and the item leaves the account's value from
    that day (S1.10.5); taken away, it is held again."""
    if body.soldOn is None:
        # Proceeds and fees are a sale's (S1.10.5): sent with none, refused at them (R3.11).
        refuse_all(not_of_kind({"proceeds": body.proceeds, "saleFees": body.saleFees}))
        return {"soldOn": None, "proceeds": None, "saleFees": None}
    # A sale records its proceeds and fees (S1.10.5): a blank is refused, never read as 0
    # (R3.11).
    sale = "This field is required to record a sale."
    e = []
    if body.proceeds is None:
        e.append(FieldError("proceeds", "proceeds-required", sale))
    if body.saleFees is None:
        e.append(FieldError("saleFees", "sale-fees-required", sale))
    refuse_all(e)
    proceeds, fees = body.proceeds, body.saleFees
    if proceeds < 0 or fees < 0:
        raise refuse(
            "proceeds" if proceeds < 0 else "saleFees", "amount-invalid", "Must be zero or more."
        )
    if body.soldOn < body.acquiredOn:
        raise refuse("soldOn", "sold-before-bought", "Must be on or after the day it was acquired.")
    if body.soldOn > clock.today():
        raise refuse("soldOn", "date-ahead", "Not after today.")
    return {"soldOn": body.soldOn, "proceeds": proceeds, "saleFees": fees}


def _attach_documents(s, c: Caller, it: Item, was: list[str], now: list[str]) -> None:
    for document_id in sorted(set(now) - set(was)):
        documents.attach_item(s, c.id, documents.to_attach(s, c.id, document_id, "documentIds"), it)
    for document_id in sorted(set(was) - set(now)):
        r, _ = documents.get(s, c.id, document_id)
        documents.detach_item(s, c.id, r, it)


def _attached(s, it: Item) -> list[str]:
    return sorted(r.id for r in documents.of_item(s, it.id))


def _item_create(ctx, record_id: str, body: ItemRecord) -> None:
    s, c = ctx.s, ctx.caller
    a, _ = _account(s, c, body.accountId)
    it = Item(id=record_id, accountId=a.id, createdById=c.id, **_values(body, a.type))
    s.add(it)
    if it.metal:
        assets.metal_instrument(s, it.metal)  # so the refresh prices its spot
    s.flush()
    for k, v in _sale_values(body).items():
        setattr(it, k, v)
    _attach_documents(s, c, it, [], body.documentIds)
    _record(s, "item.added", c, a)


def _item_editable(ctx, record_id: str) -> Item:
    return _item(ctx.s, ctx.caller, record_id, "write")[0]


def _item_current(ctx, it: Item) -> dict:
    return {
        "accountId": it.accountId,
        "purity": str(it.purity) if it.purity is not None else None,
        "soldOn": it.soldOn,
        "proceeds": it.proceeds,
        "saleFees": it.saleFees,
        "documentIds": _attached(ctx.s, it),
        **{f: getattr(it, f) for f in ITEM_FIELDS},
    }


def _item_update(ctx, it: Item, body: ItemRecord) -> None:
    s, c = ctx.s, ctx.caller
    if body.accountId != it.accountId:
        raise refuse("accountId", "item-fixed", "Cannot move an item to another account.")
    a = s.get(Account, it.accountId)  # written by the caller: `_item_editable` asked
    sold = it.soldOn
    owned = (it.acquiredOn, it.soldOn)
    for k, v in {**_values(body, a.type), **_sale_values(body)}.items():
        setattr(it, k, v)
    if (it.acquiredOn, it.soldOn) != owned:
        ctx.verify(f"periods-owned:{it.id}", lambda: _periods_owned(ctx, it))
    if it.soldOn != owned[1]:
        # A later sale, or none, runs its open periods on: into another home's, perhaps.
        for who in sorted({p.personId for p in assets.periods_of(s, it.id)}):
            ctx.verify(f"sold-alone:{it.id}:{who}", lambda who=who: _person_alone(ctx, who, it.id))
    if it.metal:
        assets.metal_instrument(s, it.metal)
    _attach_documents(s, c, it, _attached(s, it), body.documentIds)
    _record(s, "item.sold" if it.soldOn and not sold else "item.changed", c, a)


def _item_delete(ctx, it: Item) -> None:
    """Its valuations and improvements go with it (schema.md §4)."""
    a = ctx.s.get(Account, it.accountId)  # written by the caller: `_item_editable` asked
    it.mark_deleted(ctx.caller.id)
    _record(ctx.s, "item.deleted", ctx.caller, a)


def _item_read(ctx, record_id: str) -> ItemDetail:
    it, a, held = _item(ctx.s, ctx.caller, record_id)
    return detail(ctx.s, ctx.caller, it, a, held)


def _valuation_checked(body: ValuationRecord) -> None:
    """A valuation, made or changed: zero or more, from a known source, on a day not ahead."""
    if body.value < 0:
        raise refuse("value", "amount-invalid", "Must be zero or more.")
    if body.source not in SOURCES:
        raise refuse("source", "source-invalid", "Must be appraisal, sale, guide or estimate.")
    if body.date > clock.today():
        raise refuse("date", "date-ahead", "Not after today.")


def _valuation_create(ctx, record_id: str, body: ValuationRecord) -> None:
    _valuation_checked(body)
    it, _, _ = _item(ctx.s, ctx.caller, body.itemId)
    ctx.s.add(
        ItemValuation(
            id=record_id,
            itemId=it.id,
            date=body.date,
            value=body.value,
            source=body.source,
            note=_clean(body.note),
            createdById=ctx.caller.id,
        )
    )


def _part_of_item(ctx, entity, what: str, record_id: str):
    """Read for a change: a valuation or an improvement, its item written by the caller."""
    x = ctx.s.get(entity, record_id)
    if x is None or x.deleted:
        raise Problem(404, "not-found", f"No such {what}.")
    _item(ctx.s, ctx.caller, x.itemId, "write")
    return x


def _valuation_update(ctx, v: ItemValuation, body: ValuationRecord) -> None:
    if body.itemId != v.itemId:
        raise refuse("itemId", "valuation-fixed", "Cannot move a valuation to another item.")
    _valuation_checked(body)
    v.date, v.value, v.source, v.note = body.date, body.value, body.source, _clean(body.note)


def _improvement_checked(body: ImprovementRecord) -> None:
    """An improvement, made or changed: what was done, for more than nothing, on a day not
    ahead (a cost not yet paid isn't basis)."""
    if not body.description.strip():
        raise refuse("description", "description-missing", "This field is required.")
    if body.amount <= 0:
        raise refuse("amount", "amount-invalid", "Must be more than zero.")
    if body.date > clock.today():
        raise refuse("date", "date-ahead", "Not after today.")


def _improvement_create(ctx, record_id: str, body: ImprovementRecord) -> None:
    _improvement_checked(body)
    it, _, _ = _item(ctx.s, ctx.caller, body.itemId)
    ctx.s.add(
        Improvement(
            id=record_id,
            itemId=it.id,
            date=body.date,
            description=body.description.strip(),
            amount=body.amount,
            createdById=ctx.caller.id,
        )
    )


def _improvement_update(ctx, m: Improvement, body: ImprovementRecord) -> None:
    if body.itemId != m.itemId:
        raise refuse("itemId", "improvement-fixed", "Cannot move an improvement to another item.")
    _improvement_checked(body)
    m.date, m.description, m.amount = body.date, body.description.strip(), body.amount


def _day(d: dt.date) -> str:
    return f"{d:%b %-d, %Y}"


def _touched(ctx) -> set[str]:
    """The residence periods this save makes or changes: each is checked against its home's
    days owned on its own, so the home's dates aren't refused for them too."""
    return ctx.notes.setdefault("periods-touched", set())


def _outside(it: Item, p) -> list[tuple[str, str]]:
    """Every way a residence period falls outside its home's days owned, as the field of the
    period and the word for it: both its ends at once, so one save says all of it."""
    out = []
    if p.fromDate < it.acquiredOn:
        out.append(("fromDate", "starts before"))
    if it.soldOn is not None and p.fromDate > it.soldOn:
        out.append(("fromDate", "starts after"))
    if it.soldOn is not None and p.toDate is not None and p.toDate > it.soldOn:
        out.append(("toDate", "ends after"))
    return out


def _periods_owned(ctx, it: Item) -> None:
    """A home's date acquired or sale day changed: every residence period the save leaves as
    it was still falls within the days owned (S1.10.4), refused at the date it falls outside."""
    e: list[FieldError] = []
    for p in assets.periods_of(ctx.s, it.id):
        if p.id in _touched(ctx):
            continue
        for _, word in _outside(it, p):
            field = "acquiredOn" if word == "starts before" else "soldOn"
            if any(x.field == field for x in e):
                continue
            e.append(
                FieldError(
                    field,
                    "periods-outside",
                    f"Must not overlap: the residence period from {_day(p.fromDate)} {word} this.",
                )
            )
    refuse_all(e)


def _period_owned(ctx, period_id: str) -> None:
    """A residence period made or changed falls within its home's days owned, as they are once
    the whole save has gone in (S1.10.4)."""
    # The period its op made or changed is there and live once the save is in.
    p = ctx.s.get(ResidencePeriod, period_id)
    it = ctx.s.get(Item, p.itemId)
    if it is None or it.deleted:
        return
    message = {
        "starts before": "Must be on or after the day acquired.",
        "starts after": "Not after the sale.",
        "ends after": "Not after the sale.",
    }
    refuse_all(
        [
            FieldError(
                field, "after-sold" if word != "starts before" else "before-acquired", message[word]
            )
            for field, word in _outside(it, p)
        ]
    )


def _person_alone(ctx, person_id: str, sold: str | None = None) -> None:
    """One main home at a time: a person's residence periods, across every home of the
    household, shared with the saver or not, never overlap (S1.10.4); different people's may.
    Refused at the period's start, or at the sale day of the home `sold` when its sale moved its
    open periods on into another, naming the other home (R3.14). A period goes with its home
    and the home's account (schema.md §4.2): a home deleted, or in an account deleted, is no
    longer the household's, so no one's main home."""
    live = views.view_table(asset_tables.ResidencePeriod)
    stmt = ordered(
        select(
            ResidencePeriod.id,
            ResidencePeriod.itemId,
            ResidencePeriod.fromDate,
            ResidencePeriod.toDate,
            Item.name,
            Item.soldOn,
        )
        .join(Item, Item.id == ResidencePeriod.itemId)
        .join(live, live.c.id == ResidencePeriod.id)
        .where(ResidencePeriod.personId == person_id, live.c.effectiveDeleted == false()),
        "default",
        model=ResidencePeriod,
    )
    rows = list(ctx.s.execute(scoping.unscoped(stmt, "a person's main homes (S1.10.4)")))
    for p, q in itertools.pairwise(rows):
        # In order of their start: one overlaps the next when it hasn't ended by then. Open
        # periods run to the sale, or for good while the home is held.
        end = p.toDate or p.soldOn
        if end is not None and end < q.fromDate:
            continue
        # Named by the period the save didn't touch, or not on the home sold: "the other".
        q_mine = q.id in _touched(ctx) or q.itemId == sold
        other, mine = (p, q) if q_mine else (q, p)
        name = people.names(ctx.s, [person_id])[person_id]
        where = "this home, in another period" if other.itemId == mine.itemId else other.name
        raise refuse(
            "soldOn" if sold else "fromDate",
            "periods-overlap",
            f"Must not overlap: {name}'s main home then was {where} (from {_day(other.fromDate)}).",
        )


def _period_checked(ctx, body: PeriodRecord, period_id: str, kept: str | None = None) -> Item:
    """A residence period, made or changed: on a home, for one of the household's people the
    saver sees and may choose, or the one it names already (`kept`, R3.14), from a day not
    ahead to one not before it nor ahead (S1.10.4). Its home's days owned and the person's
    other periods are checked once the whole save is in."""
    it, a, _ = _item(ctx.s, ctx.caller, body.itemId, "write")
    if a.type != "real-estate":
        raise refuse("itemId", "not-a-home", "Only for a home.")
    e: list[FieldError] = []
    who = ctx.s.get(Person, body.personId)
    unknown = who is None or who.deleted
    if unknown or (who.id != kept and not people.readable(ctx.s, ctx.caller.id, who.id)):
        e.append(FieldError("personId", "person-invalid", "Must be one of the household's people."))
    else:
        e += people.unchoosable(ctx.s, "personId", [who.id], [kept])
    if body.fromDate > clock.today():
        e.append(FieldError("fromDate", "date-ahead", "Not after today."))
    if body.toDate is not None and body.toDate < body.fromDate:
        e.append(FieldError("toDate", "dates-invalid", "Must be on or after the day it began."))
    elif body.toDate is not None and body.toDate > clock.today():
        e.append(FieldError("toDate", "date-ahead", "Not after today."))
    refuse_all(e)
    _touched(ctx).add(period_id)
    ctx.verify(f"period-owned:{period_id}", lambda: _period_owned(ctx, period_id))
    ctx.verify(f"person-alone:{body.personId}", lambda: _person_alone(ctx, body.personId))
    return it


def _period_create(ctx, record_id: str, body: PeriodRecord) -> None:
    it = _period_checked(ctx, body, record_id)
    ctx.s.add(
        ResidencePeriod(
            id=record_id,
            itemId=it.id,
            personId=body.personId,
            fromDate=body.fromDate,
            toDate=body.toDate,
            createdById=ctx.caller.id,
        )
    )


def _period_update(ctx, p: ResidencePeriod, body: PeriodRecord) -> None:
    if body.itemId != p.itemId:
        raise refuse("itemId", "period-fixed", "Cannot move a period to another home.")
    _period_checked(ctx, body, p.id, p.personId)
    p.personId, p.fromDate, p.toDate = body.personId, body.fromDate, body.toDate


save.register(
    save.Kind(
        prefix="Item",
        entity=Item,
        fields=ItemRecord,
        create=_item_create,
        editable=_item_editable,
        current=_item_current,
        update=_item_update,
        delete=_item_delete,
        read=_item_read,
    )
)
save.register(
    save.Kind(
        prefix="Valtn",
        entity=ItemValuation,
        fields=ValuationRecord,
        create=_valuation_create,
        editable=lambda ctx, record_id: _part_of_item(ctx, ItemValuation, "valuation", record_id),
        current=lambda ctx, v: {
            "itemId": v.itemId,
            "date": v.date,
            "value": v.value,
            "source": v.source,
            "note": v.note,
        },
        update=_valuation_update,
        delete=lambda ctx, v: v.mark_deleted(ctx.caller.id),
        read=lambda ctx, record_id: _valuation_out(ctx.s.get(ItemValuation, record_id)),
    )
)
save.register(
    save.Kind(
        prefix="Imprv",
        entity=Improvement,
        fields=ImprovementRecord,
        create=_improvement_create,
        editable=lambda ctx, record_id: _part_of_item(ctx, Improvement, "improvement", record_id),
        current=lambda ctx, m: {
            "itemId": m.itemId,
            "date": m.date,
            "description": m.description,
            "amount": m.amount,
        },
        update=_improvement_update,
        delete=lambda ctx, m: m.mark_deleted(ctx.caller.id),
        read=lambda ctx, record_id: _improvement_out(ctx.s.get(Improvement, record_id)),
    )
)
save.register(
    save.Kind(
        prefix="RsPrd",
        entity=ResidencePeriod,
        fields=PeriodRecord,
        create=_period_create,
        editable=lambda ctx, record_id: _part_of_item(ctx, ResidencePeriod, "period", record_id),
        current=lambda ctx, p: {
            "itemId": p.itemId,
            "personId": p.personId,
            "fromDate": p.fromDate,
            "toDate": p.toDate,
        },
        update=_period_update,
        delete=lambda ctx, p: p.mark_deleted(ctx.caller.id),
        read=lambda ctx, record_id: _period_read(ctx.s, record_id),
    )
)
