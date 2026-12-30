"""Gifts (requirements S7.7, S7.8): gift plans, each for one occasion, with their givers,
receivers, budgets and linked readers; gifts within a plan or direct, from idea to given, and
those received; the occasions coming up; spending by plan, person, occasion and year; and the
gift-tax flag. A plan is its givers' and is shared with no one; no receiver ever sees it."""

import calendar
import datetime as dt
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import false, select

from .. import access, activity, clock, documents, gifts, people, webaddress
from ..errors import REQUIRED, FieldError, Problem, not_of_kind, refuse, refuse_all
from ..gifts import holidays
from ..people import owners, tree
from ..store import scoping
from ..store.entities.accounts import Account, Category, Transaction
from ..store.entities.education import (
    Gift,
    GiftBudget,
    GiftLine,
    GiftPerson,
    GiftPlan,
    GiftPlanGiver,
    GiftPlanGroup,
    GiftPlanReader,
    GiftPlanReceiver,
    GiftReceiver,
    Person,
)
from ..store.entities.users import Group, User, UserGroup
from ..store.sortings import ordered
from . import save
from .conventions import Access, ExactRoute, IdOf, Model, Money
from .deps import Caller, caller, server
from .documents import DocumentRow
from .documents import row as document_row

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["gifts"])


class RemoteUser(Model):
    id: str
    name: str
    server: str


def _remote(s, u: User) -> RemoteUser:
    from ..store.entities.links import Link

    # A linked server's user is offered only while its link holds (S10.3.3), and a link that
    # holds has its peer's address (the table's check).
    link = s.get(Link, u.linkId)
    return RemoteUser(id=u.id, name=u.displayName, server=link.peerName or link.address)


class PersonRef(Model):
    id: str
    name: str
    deleted: bool = False  # kept by name (S7.8.6)
    relation: str | None = None  # to the reader (S10.10.5), as the people list says it


def _relations(s) -> dict[str, str]:
    """Each person's relation to the reader, the words the people list gives (S10.10.5),
    worked out once a request: a record's people carry it with their names, so one no longer
    offered for new choices reads *Bart, son* all the same (R3.14)."""
    got = s.info.get("relation-words")
    if got is None:
        reader = scoping.user_of(s)
        me = s.get(User, reader).personId if reader else None
        words = tree.relation_to(s, me) if me else {}
        got = {**({me: "you"} if me else {}), **{p: r.word for p, r in words.items()}}
        s.info["relation-words"] = got
    return got


def _ref(s, n: gifts.Named) -> PersonRef:
    return PersonRef(id=n.id, name=n.name, deleted=n.deleted, relation=_relations(s).get(n.id))


# ---- Gift plans (S7.7) ----


class NextDate(Model):
    date: dt.date
    days: int
    turns: int | None


class BudgetOut(Model):
    """A budget of the plan, or of one receiver within it, from a year on (S7.7.4)."""

    id: str
    planId: str
    personId: str | None
    year: int
    amount: Money | None
    version: int


class ReceiverBudget(Model):
    personId: str
    amount: Money | None


class GroupLeftOut(Model):
    """A giver group holding a receiver, and the receivers it leaves out (S7.8.5)."""

    groupId: str
    names: list[str]


class GiftPlanRow(Model):
    """A gift plan the caller reads (S7.7): its own fields and sets, and what is worked out
    for it: its name, this year's budgets, its next date and this year's spending."""

    id: str
    occasion: str
    holiday: str | None
    name: str | None
    month: int | None
    day: int | None
    year: int | None
    leadDays: int
    notes: str | None
    includeReceipts: bool
    includeDocuments: bool
    receivers: list[str]
    givers: list[str]
    giverGroups: list[str]
    readers: list[str]
    # Its name by occasion and receivers (S7.7.1), and its people by name: the receivers, or
    # in a past plan those deleted (S7.8.6).
    title: str
    occasionLabel: str
    people: list[PersonRef]
    past: bool
    groupsLeaveOut: list[GroupLeftOut]
    budgets: list[BudgetOut]
    budget: Money | None  # this year's
    receiverBudgets: list[ReceiverBudget]  # this year's
    next: NextDate | None
    spent: Money  # this year
    access: Access
    version: int


class HolidayOut(Model):
    key: str
    label: str
    date: dt.date | None  # this year's


def _left_out(s, x: gifts.Plan) -> list[GroupLeftOut]:
    """Each giver group's members who receive in the plan, by name (S7.8.5)."""
    if not x.groups or not x.receivers:
        return []
    users = {
        u.personId: u
        for u in s.scalars(ordered(select(User).where(User.personId.in_(x.receivers)), "default"))
    }
    out = []
    for gid in x.groups:
        members = set(
            s.scalars(
                select(UserGroup.userId).where(
                    UserGroup.groupId == gid, UserGroup.deleted == false()
                )
            )
        )
        names = [users[p].displayName for p in x.receivers if p in users and users[p].id in members]
        if names:
            out.append(GroupLeftOut(groupId=gid, names=names))
    return out


def plan_row(s, x: gifts.Plan, budgets: list[GiftBudget], spent: Decimal) -> GiftPlanRow:
    today = clock.today()
    gp = x.plan
    whom = gifts.named(s, x.receivers or x.former)
    nxt = gifts.next_date(s, x, today)
    return GiftPlanRow(
        id=gp.id,
        occasion=gp.occasion,
        holiday=gp.holiday,
        name=gp.name,
        month=gp.month,
        day=gp.day,
        year=gp.year,
        leadDays=gp.leadDays,
        notes=gp.notes,
        includeReceipts=gp.includeReceipts,
        includeDocuments=gp.includeDocuments,
        receivers=x.receivers,
        givers=x.givers,
        giverGroups=x.groups,
        readers=x.readers,
        title=gifts.plan_name(gp, [whom[p].shown for p in (x.receivers or x.former)]),
        occasionLabel=gifts.occasion_label(gp),
        people=[_ref(s, whom[p]) for p in (x.receivers or x.former)],
        past=x.past,
        groupsLeaveOut=_left_out(s, x),
        budgets=[_budget_out(b) for b in budgets],
        budget=gifts.budget_in(budgets, today.year),
        receiverBudgets=[
            ReceiverBudget(personId=p, amount=gifts.budget_in(budgets, today.year, p))
            for p in x.receivers
        ],
        next=None
        if nxt is None
        else NextDate(date=nxt.date, days=(nxt.date - today).days, turns=nxt.turns),
        spent=spent,
        access=Access.of(x.perms),
        version=gp.version,
    )


def _budget_out(b: GiftBudget) -> BudgetOut:
    return BudgetOut(
        id=b.id,
        planId=b.planId,
        personId=b.personId,
        year=b.year,
        amount=b.amount,
        version=b.version,
    )


def _spent_this_year(s, c: Caller, plan_ids: list[str]) -> dict[str, Decimal]:
    year = clock.today().year
    out: dict[str, Decimal] = {i: Decimal(0) for i in plan_ids}
    for g, _ in gifts.readable(s, c.id, Gift.planId.in_(plan_ids)):
        if g.status in gifts.SPENT and g.cost and g.occasionYear == year:
            out[g.planId] += g.cost
    return out


def plans_view(s, c: Caller, plans: list[gifts.Plan] | None = None) -> list[GiftPlanRow]:
    plans = gifts.visible_plans(s, c.id) if plans is None else plans
    budgets = gifts.budgets_of(s, [x.id for x in plans])
    spent = _spent_this_year(s, c, [x.id for x in plans])
    rows = [plan_row(s, x, budgets[x.id], spent[x.id]) for x in plans]
    return sorted(rows, key=lambda r: (r.past, r.next.date if r.next else dt.date.max, r.title))


@router.get("/gift-plans", response_model=list[GiftPlanRow])
def list_plans(request: Request, c: Caller = Depends(caller)):
    """The plans the caller gives in (for a linked server's user, those they read), those with
    a date first, then the rest, then the past ones (S7.7)."""
    with server(request).db.read(user=c.id) as s:
        return plans_view(s, c)


class Giver(Model):
    id: str
    name: str
    personId: str  # a receiver's user is never a giver (S7.8.5)


class GiverGroup(Model):
    id: str
    name: str
    memberIds: list[str]


class PlanChoices(Model):
    """Who a plan may name (S7.7.5, S7.8.5): the household's active users and groups as its
    givers, and the active users of linked servers as its readers."""

    users: list[Giver]
    groups: list[GiverGroup]
    linked: list[RemoteUser]


@router.get("/gift-plans/choices", response_model=PlanChoices)
def plan_choices(request: Request, c: Caller = Depends(caller)):
    from ..store.entities.links import Link

    with server(request).db.read(user=c.id) as s:
        users = list(
            s.scalars(ordered(select(User).where(User.deleted == false(), User.active), "default"))
        )
        groups = list(
            s.scalars(
                ordered(select(Group).where(Group.deleted == false(), Group.active), "default")
            )
        )
        members: dict[str, list[str]] = {g.id: [] for g in groups}
        for m in s.scalars(
            ordered(
                select(UserGroup).where(
                    UserGroup.groupId.in_(list(members)), UserGroup.deleted == false()
                ),
                "default",
            )
        ):
            members[m.groupId].append(m.userId)
        # A linked server's users while its link holds (S10.3.3): its name read as the
        # server, as the Share dialog names it, else its address, which a link that holds has
        # (the table's check).
        q = select(Link.id, Link.peerName, Link.address).where(
            Link.deleted == false(), Link.state.in_(("active", "paused"))
        )
        live = {
            r.id: r.peerName or r.address
            for r in s.execute(scoping.unscoped(q, "the linked servers a plan's readers are on"))
        }
        return PlanChoices(
            users=[
                Giver(id=u.id, name=u.displayName, personId=u.personId)
                for u in users
                if u.linkId is None
            ],
            groups=[GiverGroup(id=g.id, name=g.name, memberIds=members[g.id]) for g in groups],
            linked=[
                RemoteUser(id=u.id, name=u.displayName, server=live[u.linkId])
                for u in users
                if u.linkId in live
            ],
        )


@router.get("/gift-plans/{plan_id}", response_model=GiftPlanRow)
def get_plan(plan_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        return plans_view(s, c, [gifts.plan_by_id(s, c.id, plan_id)])[0]


class ReceiverYear(Model):
    person: PersonRef
    spent: Money
    budget: Money | None


class PlanYearOut(Model):
    year: int
    spent: Money
    budget: Money | None
    receivers: list[ReceiverYear]


@router.get("/gift-plans/{plan_id}/years", response_model=list[PlanYearOut])
def plan_years(plan_id: str, request: Request, c: Caller = Depends(caller)):
    """A plan's spending per year against its budget, and each receiver's against theirs
    (S7.8.4)."""
    with server(request).db.read(user=c.id) as s:
        x = gifts.plan_by_id(s, c.id, plan_id)
        years = gifts.plan_years(s, c.id, x)
        whom = gifts.named(s, {p for y in years for p, _, _ in y.receivers})
        return [
            PlanYearOut(
                year=y.year,
                spent=y.spent,
                budget=y.budget,
                receivers=[
                    ReceiverYear(person=_ref(s, whom[p]), spent=a, budget=b)
                    for p, a, b in y.receivers
                ],
            )
            for y in years
        ]


@router.get("/holidays", response_model=list[HolidayOut])
def list_holidays(request: Request, c: Caller = Depends(caller)):
    year = clock.today().year
    return [
        HolidayOut(key=k, label=holidays.label(k), date=holidays.date_of(k, year))
        for k in holidays.HOLIDAYS
    ]


def check_person_fields(body) -> dict:
    """A person's own fields (S10.10.1): name, sex and birthday."""
    e: list[FieldError] = []
    name = (body.name or "").strip()
    e += people.name_problems("name", "name", body.name)
    if body.sex not in people.SEXES:
        e.append(FieldError("sex", "sex-invalid", "Must be female or male."))
    e += people.birthday_problems(body.birthMonth, body.birthDay, body.birthYear)
    year = clock.today().year
    if body.birthYear is not None and not year - 120 <= body.birthYear <= year:
        e.append(FieldError("birthYear", "year-invalid", "Must be a year of birth."))
    died = body.diedOn
    if died is not None and (
        died > clock.today() or (body.birthYear is not None and died.year < body.birthYear)
    ):
        e.append(
            FieldError("diedOn", "died-on-invalid", "Must be a day since their birth, not ahead.")
        )
    refuse_all(e)
    return {
        "name": name,
        "sex": body.sex,
        "birthMonth": body.birthMonth,
        "birthDay": body.birthDay,
        "birthYear": body.birthYear,
        "diedOn": died,
    }


def refuse_clash(s, name: str, birth_year: int | None, exclude=None) -> None:
    """One person, once (S10.10.3): a name already here is refused at the name; the dialog
    asks `/persons/clash` who it is, and shows that person instead."""
    other = people.clash(s, name, birth_year, exclude)
    if other is not None:
        raise refuse("name", "person-exists", f"{other.name} is already here.", 409)


# ---- Gifts (S7.8) ----


class Paid(Model):
    transactionId: str | None  # None when its account isn't shared with the viewer
    date: dt.date
    amount: Money
    payee: str | None
    accountName: str


class GiftOut(Model):
    id: str
    planId: str | None
    planTitle: str | None
    people: list[PersonRef]
    occasion: str | None
    occasionName: str | None
    occasionLabel: str
    occasionYear: int | None
    description: str
    status: str
    cost: Money | None
    paid: Paid | None
    store: str | None
    link: str | None
    notes: str | None
    cash: bool
    thankYou: bool
    receivers: list[str]  # a received gift's users (S7.8.3)
    madeBy: str  # its maker, who alone takes it out of its plan (S7.8.1)
    madeByName: str
    documents: list[DocumentRow]
    access: Access
    version: int


NOT_SHARED = "an account not shared"


def _paid(s, t_id: str | None) -> Paid | None:
    """What a gift was paid with; an account the viewer can't see is named as such, and its
    transaction is left out (S11.5.2): its date and amount read as the server, as the gift
    shows them."""
    t = (
        s.execute(
            scoping.unscoped(
                select(Transaction.date, Transaction.amount, Transaction.accountId).where(
                    Transaction.id == t_id, Transaction.deletedAt.is_(None)
                ),
                "what paid for a gift",
            )
        ).first()
        if t_id
        else None
    )
    if t is None:
        return None
    # A transaction is seen as its account is (schema.md §7), so with it, its account.
    full = s.get(Transaction, t_id)
    if full is None:
        return Paid(
            transactionId=None, date=t.date, amount=t.amount, payee=None, accountName=NOT_SHARED
        )
    return Paid(
        transactionId=t_id,
        date=t.date,
        amount=t.amount,
        payee=full.payee,
        accountName=s.get(Account, t.accountId).name,
    )


def _gift_out(
    s, c: Caller, g: Gift, ps: list[str], plans: dict[str, gifts.Plan], got: list[str]
) -> GiftOut:
    perms = access.perms(s, Gift, g.id, c.id)
    whom = gifts.named(s, ps)
    x = plans.get(g.planId) if g.planId else None
    return GiftOut(
        id=g.id,
        planId=g.planId,
        planTitle=gifts.name_of(s, x) if x is not None else None,
        people=[_ref(s, whom[p]) for p in ps if p in whom],
        occasion=g.occasion,
        occasionName=g.occasionName,
        occasionLabel=gifts.occasion_label(x.plan) if x is not None else gifts.direct_label(g),
        occasionYear=g.occasionYear,
        description=g.description,
        status=g.status,
        cost=g.cost,
        paid=_paid(s, g.transactionId),
        store=g.store,
        link=g.link,
        notes=g.notes,
        cash=g.cash,
        thankYou=g.thankYou,
        receivers=got,
        madeBy=g.ownerId,
        madeByName=owners.name(s, g.ownerId),  # inactive since too (R3.14)
        documents=[
            document_row(s, r, documents.perms_for(s, c.id, r) or access.READ, c.id)
            for r in documents.of_item(s, g.id, "gift")
        ],
        access=Access.of(perms or access.READ),
        version=g.version,
    )


def gifts_view(
    s,
    c: Caller,
    status: str | None = None,
    person: str | None = None,
    plan: str | None = None,
) -> list[GiftOut]:
    where = [Gift.planId == plan] if plan else []
    rows = [
        (g, ps)
        for g, ps in gifts.readable(s, c.id, *where)
        if (not status or g.status == status) and (not person or person in ps)
    ]
    plans = {x.id: x for x in gifts.visible_plans(s, c.id)}
    got = gifts.receivers_of_gifts(s, [g.id for g, _ in rows])
    out = [_gift_out(s, c, g, ps, plans, got[g.id]) for g, ps in rows]
    order = {k: i for i, k in enumerate(gifts.STATUSES)}
    return sorted(out, key=lambda x: (order[x.status], -(x.occasionYear or 9999), x.description))


@router.get("/gifts", response_model=list[GiftOut])
def list_gifts(
    request: Request,
    status: str | None = None,
    person: str | None = None,
    plan: str | None = None,
    c: Caller = Depends(caller),
):
    """The gifts the caller reads: their own, those in the plans they give in, and those they
    received; by status, by a person they are for or from, or by plan."""
    with server(request).db.read(user=c.id) as s:
        return gifts_view(s, c, status, person, plan)


def _gift_for(s, c: Caller, gift_id: str) -> GiftOut:
    found = gifts_view(s, c)
    return next(x for x in found if x.id == gift_id)


class Purchase(Model):
    transactionId: str
    date: dt.date
    amount: Money
    payee: str | None
    accountName: str
    category: str | None


@router.get("/gifts/purchases", response_model=list[Purchase])
def purchases(request: Request, c: Caller = Depends(caller)):
    """Recent spending, to link a gift's cost to its transaction: the last 90 days, in the
    accounts the caller writes to, since linking may recategorize it."""
    with server(request).db.read(user=c.id) as s:
        accts = {a.id: a for a, p in access.accounts(s, c.id) if p.writable}
        if not accts:
            return []
        cats = {x.id: x.name for x in s.scalars(ordered(select(Category), "default"))}
        rows = s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.accountId.in_(list(accts)),
                    Transaction.deleted == false(),
                    Transaction.amount < 0,
                    Transaction.transferId.is_(None),
                    Transaction.instrumentId.is_(None),
                    Transaction.date >= clock.today() - dt.timedelta(days=90),
                ),
                "default",
            ).limit(200)
        )
        return [
            Purchase(
                transactionId=t.id,
                date=t.date,
                amount=t.amount,
                payee=t.payee,
                accountName=accts[t.accountId].name,
                category=cats.get(t.categoryId),
            )
            for t in rows
        ]


# ---- Upcoming and spending ----


class ReceiverDue(Model):
    person: PersonRef
    planned: int
    bought: int
    missing: str


class UpcomingOut(Model):
    planId: str
    title: str
    occasion: str
    date: dt.date
    days: int
    turns: int | None
    inLead: bool
    budget: Money | None
    planned: Money
    missing: str
    receivers: list[ReceiverDue]
    gifts: list[GiftOut]


@router.get("/gifts/upcoming", response_model=list[UpcomingOut])
def list_upcoming(request: Request, c: Caller = Depends(caller)):
    """The plans the caller gives in whose date falls in the next 60 days (S7.7.3)."""
    with server(request).db.read(user=c.id) as s:
        ups = gifts.upcoming(s, c.id, clock.today())
        plans = {u.plan.id: u.plan for u in ups}
        ps = gifts.people_of_gifts(s, [g.id for u in ups for g in u.gifts])
        return [
            UpcomingOut(
                planId=u.plan.id,
                title=u.name,
                occasion=u.occasion,
                date=u.date.date,
                days=u.days,
                turns=u.date.turns,
                inLead=u.inLead,
                budget=u.budget,
                planned=u.planned,
                missing=gifts.what_is_missing(u),
                receivers=[
                    ReceiverDue(
                        person=_ref(s, r.person),
                        planned=r.planned,
                        bought=r.bought,
                        missing=r.missing,
                    )
                    for r in u.receivers
                ],
                gifts=[_gift_out(s, c, g, ps[g.id], plans, []) for g in u.gifts],
            )
            for u in ups
        ]


class PersonSpend(Model):
    person: PersonRef
    spent: Money


class PlanSpend(Model):
    planId: str
    title: str
    spent: Money
    budget: Money | None


class Amount(Model):
    label: str
    amount: Money


class Flag(Model):
    person: PersonRef
    given: Money
    exclusion: Money


class SpendingOut(Model):
    year: int
    byPlan: list[PlanSpend]
    byPerson: list[PersonSpend]
    byOccasion: list[Amount]
    byYear: list[Amount]
    flagged: list[Flag]


@router.get("/gifts/spending", response_model=SpendingOut)
def get_spending(request: Request, year: int | None = None, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        year = year or clock.today().year
        sp = gifts.spending(s, c.id, year)
        plans = gifts.visible_plans(s, c.id)
        budgets = gifts.budgets_of(s, [x.id for x in plans])
        spent: dict[str, Decimal] = {x.id: Decimal(0) for x in plans}
        for g, _ in gifts.readable(s, c.id, Gift.planId.in_(list(spent))):
            if g.status in gifts.SPENT and g.cost and g.occasionYear == year:
                spent[g.planId] += g.cost
        return SpendingOut(
            year=sp.year,
            byPlan=[
                PlanSpend(
                    planId=x.id,
                    title=gifts.name_of(s, x),
                    spent=spent[x.id],
                    budget=gifts.budget_in(budgets[x.id], year),
                )
                for x in plans
                if x.gives
            ],
            byPerson=[PersonSpend(person=_ref(s, p), spent=a) for p, a in sp.byPerson],
            byOccasion=[Amount(label=k, amount=v) for k, v in sp.byOccasion],
            byYear=[Amount(label=str(k), amount=v) for k, v in sp.byYear],
            flagged=[Flag(person=_ref(s, p), given=a, exclusion=x) for p, a, x in sp.flagged],
        )


# ---- Activity (S7.8.8) ----


def _said(value) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else None
    return str(value)


def changes(was: dict, now: dict, words: dict[str, str], amounts=()) -> list[list]:
    """What a change made of each field, in words: its label, what it was and became; an amount
    is named alone (R3.8)."""
    out = []
    for f, label in words.items():
        if was.get(f) == now.get(f):
            continue
        if f in amounts:
            out.append([label, None, None])
        else:
            out.append([label, _said(was.get(f)), _said(now.get(f))])
    return out


def _record(s, kind: str, c: Caller, gp: GiftPlan | None, title: str | None, **detail) -> None:
    """A plan's entries are about the plan, seen by its givers when read; a direct gift's are
    its maker's (S7.8.8)."""
    if gp is not None:
        activity.record(
            s,
            kind,
            actor=c.id,
            subject_kind="gift-plan",
            subject_id=gp.id,
            detail={"plan": title, **detail},
        )
    else:
        activity.record(s, kind, actor=c.id, owner=c.id, detail=detail)


# ---------- gift plans in a dialog's draft (S12.15, S13.8.11) ----------


class PlanRecord(Model):
    """A gift plan as a draft saves it, with the sets it holds (S7.7.1, S7.7.5, S7.8.5)."""

    occasion: Literal["birthday", "wedding", "holiday", "custom"]
    holiday: str | None = None
    name: str | None = None
    month: int | None = None
    day: int | None = None
    year: int | None = None
    leadDays: int = 14
    notes: str | None = None
    includeReceipts: bool = False
    includeDocuments: bool = False
    receivers: list[IdOf("Persn")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    givers: list[IdOf("User")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    giverGroups: list[IdOf("Group")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    readers: list[IdOf("User")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )


PLAN_FIELDS = ("occasion", "holiday", "name", "month", "day", "year", "leadDays", "notes",
               "includeReceipts", "includeDocuments")  # fmt: skip
PLAN_SETS = ("receivers", "givers", "giverGroups", "readers")
PLAN_WORDS = {
    "occasion": "the occasion",
    "holiday": "the holiday",
    "name": "the name",
    "month": "the month",
    "day": "the day",
    "year": "the year it began",
    "leadDays": "the lead time",
    "notes": "the notes",
    "includeReceipts": "Include receipts",
    "includeDocuments": "Include documents",
    "receivers": "the receivers",
    "givers": "the givers",
    "giverGroups": "the giver groups",
    "readers": "the linked readers",
}


def _plan_values(body: PlanRecord) -> dict:
    """A plan's own fields, each refused at itself (R3.11): its occasion's (S7.7.1), and its
    lead time."""
    e: list[FieldError] = []
    kind = body.occasion
    if kind == "holiday" and body.holiday not in holidays.HOLIDAYS:
        e.append(FieldError("holiday", "holiday-invalid", "Must be one of the holidays."))
    name = (body.name or "").strip()
    if kind == "custom":
        # Each blank is missing, and each value given has every problem it has said (R3.11).
        e += people.name_problems("name", "name", name, 60)
        month_ok = False
        if body.month is None:
            e.append(FieldError("month", "month-required", REQUIRED))
        elif not 1 <= body.month <= 12:
            e.append(FieldError("month", "month-invalid", "Must be a month from 1 to 12."))
        else:
            month_ok = True
        if body.day is None:
            e.append(FieldError("day", "day-required", REQUIRED))
        # A day its month has, 29 February among them (2000 is a leap year): R3.11, S7.7.1.
        elif not 1 <= body.day <= (calendar.monthrange(2000, body.month)[1] if month_ok else 31):
            e.append(FieldError("day", "day-not-in-month", "Must be a day its month has."))
        last = clock.today().year + 100  # a graduation's year may be ahead
        if body.year is not None and not 1900 <= body.year <= last:
            e.append(FieldError("year", "year-invalid", f"Must be a year from 1900 to {last}."))
    # What the occasion doesn't have is refused at it, never taken and dropped (R3.11).
    has = {"holiday": ("holiday",), "custom": ("name", "month", "day", "year")}.get(kind, ())
    own = ("holiday", "name", "month", "day", "year")
    e += not_of_kind({f: getattr(body, f) for f in own}, has)
    if not 0 <= body.leadDays <= 120:
        e.append(FieldError("leadDays", "lead-invalid", "Must be 0 to 120 days."))
    refuse_all(e)
    return {
        "occasion": kind,
        "holiday": body.holiday if kind == "holiday" else None,
        "name": name if kind == "custom" else None,
        # Another kind's month, day and year are refused above, so None here.
        "month": body.month,
        "day": body.day,
        "year": body.year,
        "leadDays": body.leadDays,
        "notes": body.notes or None,
        "includeReceipts": body.includeReceipts,
        "includeDocuments": body.includeDocuments,
    }


def _plan_sets(ctx, body: PlanRecord, kept: dict[str, list[str]], plan_id: str | None) -> None:
    """The plan's receivers, givers and linked readers (S7.7.1, S7.7.5, S7.8.5): each refused at
    its field when it doesn't hold."""
    s, c = ctx.s, ctx.caller
    e: list[FieldError] = []
    rec = body.receivers
    # Receivers: people the caller sees, or ones the plan already names (R3.14).
    for pid in rec:
        if pid not in kept.get("receivers", []):
            p = s.get(Person, pid) if people.readable(s, c.id, pid) else None
            if p is None or p.deleted:
                e.append(FieldError("receivers", "not-found", "Someone not here."))
    e += people.unchoosable(s, "receivers", rec, kept.get("receivers", []))
    count = {"birthday": (1, 1), "wedding": (2, 2)}.get(body.occasion, (1, 50))
    if not count[0] <= len(rec) <= count[1]:
        words = {
            "birthday": "Must be one person: whose birthday it is.",
            "wedding": "Must be the couple: two people married to each other.",
        }.get(body.occasion, "Must be who it is for: one or more people, up to 50.")
        e.append(FieldError("receivers", "receivers-count", words))
    elif body.occasion == "wedding" and not _married(s, rec):
        e.append(
            FieldError(
                "receivers",
                "wedding-couple",
                "Must be the couple: two people married to each other.",
            )
        )
    # A receiver taken away who has gifts here keeps them for others first (S7.7.1).
    if plan_id is not None:
        gone = set(kept["receivers"]) - set(rec)
        held = gifts.people_of_gifts(
            s,
            list(
                s.scalars(
                    scoping.unscoped(
                        ordered(
                            select(Gift.id).where(Gift.planId == plan_id, Gift.deletedAt.is_(None)),
                            "default",
                            model=Gift,
                        ),
                        "the gifts in a plan, for its receivers taken away",
                    )
                )
            ),
        )
        busy = sorted({p for ps in held.values() for p in ps} & gone)
        if busy:
            names = gifts.named(s, busy)
            e.append(
                FieldError(
                    "receivers",
                    "receiver-has-gifts",
                    (
                        f"Cannot remove {gifts._and([names[p].name for p in busy])} from this "
                        "plan's receivers: the plan has gifts for them. Move those gifts to "
                        "another receiver first."
                    ),
                )
            )
    # Givers: active local users and groups; never a receiver (S7.8.5).
    receiving = set(rec)
    users = {
        u.id: u
        for u in s.scalars(
            ordered(select(User).where(User.id.in_(body.givers + body.readers)), "default")
        )
    }
    # One the plan names already stays, though it has since gone (R3.14).
    for uid in body.givers:
        u = users.get(uid)
        if uid in kept.get("givers", []) and u is None:
            continue
        if u is None or u.deleted or u.linkId is not None or not u.active:
            e.append(FieldError("givers", "giver-invalid", "Must be a user of this household."))
        elif u.personId in receiving:
            e.append(
                FieldError(
                    "givers",
                    "giver-receives",
                    (
                        f"Cannot give: {u.displayName} receives in this plan, and a receiver "
                        "is never a giver."
                    ),
                )
            )
    for gid in body.giverGroups:
        g = s.get(Group, gid)
        if gid in kept.get("giverGroups", []):
            continue
        if g is None or g.deleted or not g.active:
            e.append(
                FieldError("giverGroups", "group-invalid", "Must be a group of this household.")
            )
    # Linked readers: active users of a linked server, never one where a receiver is a user.
    for uid in body.readers:
        u = users.get(uid)
        if uid in kept.get("readers", []) and u is None:
            continue
        if u is None or u.deleted or u.linkId is None or not u.active:
            e.append(FieldError("readers", "reader-invalid", "Must be a user of a linked server."))
        elif _link_receives(s, u, receiving):
            e.append(
                FieldError(
                    "readers",
                    "reader-receives",
                    (
                        f"Cannot include {u.displayName}: someone this plan is for is a "
                        "user of their server, and a plan never goes there."
                    ),
                )
            )
    refuse_all(e)
    if not _givers_left(s, body.givers, body.giverGroups, receiving):
        raise refuse("givers", "givers-missing", "At least one giver, who is not a receiver.")


def _married(s, rec: list[str]) -> bool:
    return any(
        r.relation == "spouse" and {r.person1Id, r.person2Id} == set(rec)
        for r in people.live_relationships(s, rec[:1])
    )


def _link_receives(s, u: User, receiving: set[str]) -> bool:
    on_link = s.execute(
        scoping.unscoped(
            ordered(
                select(User.personId).where(User.linkId == u.linkId, User.deletedAt.is_(None)),
                "default",
                model=User,
            ),
            "the people a linked server's users are",
        )
    ).scalars()
    return bool(set(on_link) & receiving)


def _givers_left(s, givers: list[str], groups: list[str], receiving: set[str]) -> set[str]:
    """Who would give: the users, and the groups' active members, but the receivers."""
    from ..store.entities.users import UserGroup

    members = set(givers)
    if groups:
        members |= set(
            s.scalars(
                select(UserGroup.userId).where(
                    UserGroup.groupId.in_(groups), UserGroup.deleted == false()
                )
            )
        )
    return {
        u.id
        for u in s.scalars(ordered(select(User).where(User.id.in_(list(members))), "default"))
        if u.active and not u.deleted and u.linkId is None and u.personId not in receiving
    }


def _put_pairs(s, entity, plan_id: str, column: str, want: list[str], by: str) -> None:
    now = clock.now()
    have = {
        getattr(x, column): x
        for x in s.scalars(ordered(select(entity).where(entity.planId == plan_id), "default"))
    }
    for key, x in have.items():
        if key not in want and not x.deleted:
            x.mark_deleted(by, now)
    for key in want:
        x = have.get(key)
        if x is None:
            s.add(entity(planId=plan_id, createdAt=now, **{column: key}))
        elif x.deleted:
            x.restore()


SETS = {
    "receivers": (GiftPlanReceiver, "personId"),
    "givers": (GiftPlanGiver, "userId"),
    "giverGroups": (GiftPlanGroup, "groupId"),
    "readers": (GiftPlanReader, "userId"),
}


def _write_sets(s, plan_id: str, body: PlanRecord, by: str) -> None:
    for f, (entity, column) in SETS.items():
        _put_pairs(s, entity, plan_id, column, getattr(body, f), by)


def _title_of(s, plan_id: str) -> str:
    """A plan's name as an entry names it then (S7.8.8), read as the server."""
    with scoping.as_server(s, "a gift plan's name for Activity", False) as srv:
        x = gifts._plans(srv, [(srv.get(GiftPlan, plan_id), access.READ)])[0]
        return gifts.name_of(srv, x)


def _plan_create(ctx, record_id: str, body: PlanRecord) -> None:
    """A plan its maker gives in (S7.7.5): they are among its givers, directly or through a
    group they are in."""
    s, c = ctx.s, ctx.caller
    values = _plan_values(body)
    _plan_sets(ctx, body, {}, None)
    if c.id not in _givers_left(s, body.givers, body.giverGroups, set(body.receivers)):
        raise refuse(
            "givers", "giver-self", "Must include you: whoever makes a plan is one of its givers."
        )
    gp = GiftPlan(id=record_id, **values)
    s.add(gp)
    s.flush()
    _write_sets(s, gp.id, body, c.id)
    s.flush()
    _record(s, "gift-plan.made", c, gp, _title_of(s, gp.id))


def _plan_editable(ctx, record_id: str) -> GiftPlan:
    return gifts.plan_by_id(ctx.s, ctx.caller.id, record_id, "write").plan


def _plan_current(ctx, gp: GiftPlan) -> dict:
    x = gifts.plan_by_id(ctx.s, ctx.caller.id, gp.id)
    return {
        **{f: getattr(gp, f) for f in PLAN_FIELDS},
        "receivers": x.receivers,
        "givers": x.givers,
        "giverGroups": x.groups,
        "readers": x.readers,
    }


def _plan_update(ctx, gp: GiftPlan, body: PlanRecord) -> None:
    """Any giver changes it, its givers among the rest; the last can't leave (S7.7.5). One who
    leaves loses its gifts, their own among them, asked first: they may take theirs out of the
    plan before (S7.8.1)."""
    s, c = ctx.s, ctx.caller
    was = _plan_current(ctx, gp)
    values = _plan_values(body)
    _plan_sets(ctx, body, was, gp.id)
    if c.id not in _givers_left(s, body.givers, body.giverGroups, set(body.receivers)):
        _ask_leaving(ctx, gp)
    for k, v in values.items():
        setattr(gp, k, v)
    _write_sets(s, gp.id, body, c.id)
    s.flush()
    now = {**values, **{f: getattr(body, f) for f in PLAN_SETS}}
    said = changes(_named_sets(s, was), _named_sets(s, now), PLAN_WORDS)
    if said:
        # The entry is the plan's, seen by its givers then: one who left still made it.
        _record(s, "gift-plan.changed", c, gp, _title_of(s, gp.id), changes=said)


def _ask_leaving(ctx, gp: GiftPlan) -> None:
    """A giver leaving a plan with gifts of their own in it is asked first, naming them: they
    stay with the plan, and the leaver no longer sees them (S7.8.5)."""
    mine = list(
        ctx.s.scalars(
            ordered(
                select(Gift.description).where(
                    Gift.planId == gp.id, Gift.ownerId == ctx.caller.id, Gift.deleted == false()
                ),
                "by description",
                model=Gift,
            )
        )
    )
    if mine:
        them = "them" if len(mine) > 1 else "it"
        stay = "These gifts of yours stay" if len(mine) > 1 else "This gift of yours stays"
        ctx.ask(
            "leave-gifts",
            f"{stay} with the plan, and you no longer see {them}: "
            f"{gifts._and([f'“{d}”' for d in mine])}. Take {them} out of the plan first to "
            f"keep {them}.",
        )


def _named_sets(s, values: dict) -> dict:
    """A plan's sets by name, as Activity names them (S7.8.8): read as the server, since an
    entry names whoever the plan named."""
    out = dict(values)
    # Inactive users and groups too, whom the saver's own session no longer reads (R3.14).
    users = {
        r.id: r.displayName
        for r in s.execute(scoping.unscoped(select(User.id, User.displayName), "plan's users"))
    }
    groups = {
        r.id: r.name
        for r in s.execute(scoping.unscoped(select(Group.id, Group.name), "plan's groups"))
    }
    whom = gifts.named(s, values.get("receivers") or [])
    for f, names in (
        ("receivers", {k: v.name for k, v in whom.items()}),
        ("givers", users),
        ("readers", users),
        ("giverGroups", groups),
    ):
        out[f] = sorted(names[i] for i in values.get(f) or [])
    return out


def _plan_delete(ctx, gp: GiftPlan) -> None:
    """Any giver deletes it, and its gifts go with it, asked first (S7.7.5)."""
    s, c = ctx.s, ctx.caller
    inside = list(
        s.scalars(
            ordered(select(Gift).where(Gift.planId == gp.id, Gift.deleted == false()), "default")
        )
    )
    if inside:
        n = len(inside)
        ctx.ask(
            "plan-gifts",
            f"{n} gift{'s are' if n > 1 else ' is'} in this plan: "
            f"{'they are' if n > 1 else 'it is'} deleted with it.",
        )
    title = _title_of(s, gp.id)
    now = clock.now()
    for g in inside:
        g.mark_deleted(c.id, now)
    gp.mark_deleted(c.id, now)
    _record(s, "gift-plan.deleted", c, gp, title)


def _plan_read(ctx, record_id: str) -> GiftPlanRow:
    """The plan as saved; one its saver just left (S7.7.5) as it stood, read as the server, with
    nothing more theirs to do with it."""
    s, c = ctx.s, ctx.caller
    if access.perms(s, GiftPlan, record_id, c.id) is not None:
        return plans_view(s, c, [gifts.plan_by_id(s, c.id, record_id)])[0]
    with scoping.as_server(s, "a gift plan its saver just left", False) as srv:
        x = gifts._plans(srv, [(srv.get(GiftPlan, record_id), access.READ)])[0]
        return plans_view(srv, c, [x])[0]


save.register(
    save.Kind(
        prefix="GfPln",
        entity=GiftPlan,
        fields=PlanRecord,
        create=_plan_create,
        editable=_plan_editable,
        current=_plan_current,
        update=_plan_update,
        delete=_plan_delete,
        read=_plan_read,
    )
)


# ---------- a plan's budgets in its dialog's draft (S7.7.4) ----------


class GiftBudgetRecord(Model):
    """A plan's budget from a year on, or a receiver's within it (`personId`); an empty amount
    is none from then."""

    planId: IdOf("GfPln")  # type: ignore[valid-type]
    personId: IdOf("Persn") | None = None  # type: ignore[valid-type]
    year: int
    amount: Money | None = None


def _budget_values(ctx, body: GiftBudgetRecord, current: GiftBudget | None = None) -> dict:
    s = ctx.s
    e: list[FieldError] = []
    x = gifts.plan_by_id(s, ctx.caller.id, body.planId, "write")
    if body.personId is not None and body.personId not in x.receivers:
        e.append(FieldError("personId", "not-a-receiver", "Must be one of the plan's receivers."))
    last = clock.today().year + 100
    if not 1900 <= body.year <= last:
        e.append(FieldError("year", "year-invalid", f"Must be a year from 1900 to {last}."))
    if body.amount is not None and body.amount < 0:
        e.append(FieldError("amount", "amount-invalid", "Must be zero or more."))
    refuse_all(e)
    clash = s.scalars(
        select(GiftBudget).where(
            GiftBudget.planId == body.planId,
            GiftBudget.year == body.year,
            GiftBudget.deleted == false(),
            GiftBudget.personId.is_(None)
            if body.personId is None
            else GiftBudget.personId == body.personId,
        )
    ).first()
    if clash is not None and clash is not current:
        raise refuse("year", "budget-twice", "That year's budget is set already.", 409)
    return {"personId": body.personId, "year": body.year, "amount": body.amount}


def _budget_said(ctx, b: GiftBudget) -> None:
    """A budget set, changed or cleared from a year: Activity names whose and from when, never
    the amount (R3.8, S7.8.8)."""
    gp = ctx.s.get(GiftPlan, b.planId)
    whose = "the budget"
    if b.personId:
        whose = f"{gifts.named(ctx.s, [b.personId])[b.personId].name}'s budget"
    _record(
        ctx.s,
        "gift-plan.budget",
        ctx.caller,
        gp,
        _title_of(ctx.s, gp.id),
        budget=f"{whose} from {b.year}",
    )


def _budget_create(ctx, record_id: str, body: GiftBudgetRecord) -> None:
    b = GiftBudget(id=record_id, planId=body.planId, **_budget_values(ctx, body))
    ctx.s.add(b)
    ctx.s.flush()
    _budget_said(ctx, b)


def _budget_editable(ctx, record_id: str) -> GiftBudget:
    b = ctx.s.get(GiftBudget, record_id)
    if b is None or b.deleted:
        raise Problem(404, "not-found", "Not found")
    gifts.plan_by_id(ctx.s, ctx.caller.id, b.planId, "write")
    return b


def _budget_current(ctx, b: GiftBudget) -> dict:
    return {"planId": b.planId, "personId": b.personId, "year": b.year, "amount": b.amount}


def _budget_update(ctx, b: GiftBudget, body: GiftBudgetRecord) -> None:
    if body.planId != b.planId:
        raise refuse("planId", "budget-fixed", "Cannot move a budget to another plan.")
    values = _budget_values(ctx, body, b)
    changed = any(getattr(b, k) != v for k, v in values.items())
    for k, v in values.items():
        setattr(b, k, v)
    if changed:
        _budget_said(ctx, b)


def _budget_delete(ctx, b: GiftBudget) -> None:
    b.mark_deleted(ctx.caller.id)
    _budget_said(ctx, b)


save.register(
    save.Kind(
        prefix="GfBdg",
        entity=GiftBudget,
        fields=GiftBudgetRecord,
        create=_budget_create,
        editable=_budget_editable,
        current=_budget_current,
        update=_budget_update,
        delete=_budget_delete,
        read=lambda ctx, record_id: _budget_out(ctx.s.get(GiftBudget, record_id)),
    )
)


# ---------- gifts in a dialog's draft (S12.15, S13.8.11) ----------


class GiftRecord(Model):
    """A gift as a draft saves it (S7.8): within a plan or direct, with its people as a set,
    a received one's receivers, and the documents kept with it (`documentIds`)."""

    planId: IdOf("GfPln") | None = None  # type: ignore[valid-type]
    people: list[IdOf("Persn")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    occasion: str | None = None  # a direct gift's: birthday, wedding, holiday:<key>, custom
    occasionName: str | None = None  # a custom occasion's
    occasionYear: int | None = None
    description: str
    status: str = "idea"
    cost: Money | None = None
    transactionId: IdOf("Txn") | None = None  # type: ignore[valid-type]
    store: str | None = None
    link: str | None = None
    notes: str | None = None
    cash: bool = False
    thankYou: bool = False
    receivers: list[IdOf("User")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    documentIds: list[IdOf("Docmt")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )


GIFT_FIELDS = ("planId", "occasion", "occasionName", "occasionYear", "description", "status",
               "cost", "transactionId", "store", "link", "notes", "cash", "thankYou")  # fmt: skip
GIFT_WORDS = {
    "description": "the description",
    "status": "the status",
    "occasionYear": "the year",
    "occasion": "the occasion",
    "occasionName": "the occasion's name",
    "people": "who it is for",
    "cost": "the cost",
    "transactionId": "the purchase",
    "store": "where it was bought",
    "link": "the link",
    "notes": "the notes",
    "cash": "Given in money",
    "thankYou": "the thank-you",
    "receivers": "its receivers",
    "documentIds": "its documents",
}
AMOUNTS = ("cost", "transactionId")


def _occasion_ok(body: GiftRecord) -> str | None:
    """A direct gift's occasion: why it isn't one (S7.8.1), or None."""
    o = body.occasion
    if o in ("birthday", "wedding"):
        return None
    if o == "custom":
        name = (body.occasionName or "").strip()
        # A blank is missing, and a name given is checked (R3.11).
        if not name:
            return "This field is required to name the occasion."
        return None if len(name) <= 60 else "At most 60 characters."
    if o and o.startswith("holiday:") and o.partition(":")[2] in holidays.HOLIDAYS:
        return None
    return "Must be a birthday, a wedding anniversary, a holiday, or one named."


def _check_gift(ctx, body: GiftRecord, g: Gift | None, kept: dict) -> dict:
    """A gift's fields (S7.8.1-3), each refused at itself (R3.11); `g` the gift as it is and
    `kept` its sets, when it is changed."""
    s, c = ctx.s, ctx.caller
    e: list[FieldError] = []
    desc = body.description.strip()
    if not desc:
        e.append(FieldError("description", "description-missing", "This field is required."))
    if body.status not in gifts.STATUSES:
        e.append(
            FieldError(
                "status", "status-invalid", "Must be idea, planned, bought, given or received."
            )
        )
    if not body.people:
        e.append(FieldError("people", "people-missing", "This field is required."))
    if body.cost is not None and body.cost < 0:
        e.append(FieldError("cost", "amount-invalid", "Must be zero or more."))
    last = clock.today().year + 100
    # An idea has no year; choosing one makes it planned, and every other status has one
    # (S7.8.2).
    if body.status not in gifts.STATUSES:
        pass
    elif body.status == "idea":
        e += not_of_kind({"occasionYear": body.occasionYear})
    elif body.occasionYear is None:
        e.append(FieldError("occasionYear", "year-missing", "This field is required."))
    elif body.occasionYear is not None and not 1900 <= body.occasionYear <= last:
        e.append(FieldError("occasionYear", "year-invalid", f"Must be a year from 1900 to {last}."))
    if body.status != "received":
        # Only a gift received has a thank-you and receivers (S7.8.2).
        e += not_of_kind({"thankYou": body.thankYou or None, "receivers": body.receivers})
    link = (body.link or "").strip()
    if link and (why := webaddress.why_not(link)):
        e.append(FieldError("link", "link-invalid", why))
    if body.planId:
        # Within a plan: for its receivers, its occasion the plan's, never received (S7.8.1).
        x = _plan_for_gift(ctx, body.planId)
        e += not_of_kind({"occasion": body.occasion, "occasionName": body.occasionName})
        if body.status == "received":
            e.append(
                FieldError(
                    "status",
                    "received-direct",
                    "Must be a direct gift: a gift received is never in a plan.",
                )
            )
        others = [p for p in body.people if p not in x.receivers]
        if others:
            names = gifts.named(s, others)
            e.append(
                FieldError(
                    "people",
                    "not-a-receiver",
                    "Must be this plan's receivers: "
                    f"{gifts._and([names[p].name for p in others if p in names])} "
                    f"{'is' if len(others) == 1 else 'are'} not.",
                )
            )
    else:
        if body.occasion and (why := _occasion_ok(body)):
            e.append(FieldError("occasion", "occasion-invalid", why))
        if body.occasion != "custom":
            e += not_of_kind({"occasionName": body.occasionName})
    refuse_all(e)
    # Moving it: only its maker takes it out of its plan (S7.8.1).
    if g is not None and g.planId and body.planId != g.planId and g.ownerId != c.id:
        raise refuse(
            "planId",
            "maker-only",
            f"Only {owners.name(s, g.ownerId)}, who made it, takes it out of its plan.",
            403,
        )
    # Direct gifts' people: someone the caller sees, or one the gift already names (R3.14).
    if not body.planId:
        for pid in body.people:
            if pid not in kept.get("people", []):
                people.get(s, c.id, pid)
        refuse_all(people.unchoosable(s, "people", body.people, kept.get("people", [])))
    if body.status == "received":
        _check_receivers(ctx, body, g, kept)
    if body.transactionId and body.transactionId != (g.transactionId if g else None):
        # Linking a purchase may recategorize it under Gifts: write on its account.
        t = s.get(Transaction, body.transactionId)
        if t is None or t.deleted:
            raise refuse("transactionId", "not-found", "No such transaction.")
        access.account(s, c.id, t.accountId, "write")
    custom = body.occasion == "custom"
    return {
        "planId": body.planId or None,
        "occasion": None if body.planId else (body.occasion or None),
        # A custom occasion's name is refused blank above (occasion-invalid).
        "occasionName": body.occasionName.strip() if custom else None,
        "occasionYear": body.occasionYear,
        "description": desc,
        "status": body.status,
        "cost": body.cost,
        "transactionId": body.transactionId or None,
        "store": (body.store or "").strip() or None,
        "link": link or None,
        "notes": body.notes or None,
        "cash": body.cash,
        "thankYou": body.thankYou,
    }


def _plan_for_gift(ctx, plan_id: str) -> gifts.Plan:
    """The plan a gift is made in, put into or changed in: one the caller gives in (S7.8.1); a
    local user reads only the plans they give in, and a gift's with them (S7.7.5)."""
    s, c = ctx.s, ctx.caller
    perms = access.perms(s, GiftPlan, plan_id, c.id)
    if perms is None or not perms.writable:
        raise refuse("planId", "not-found", "No such gift plan.", 404)
    return gifts.plan_by_id(s, c.id, plan_id)


def _check_receivers(ctx, body: GiftRecord, g: Gift | None, kept: dict) -> None:
    """A received gift's receivers: its recorder and other local users (S7.8.3)."""
    s = ctx.s
    recorder = g.ownerId if g is not None else ctx.caller.id
    if recorder not in body.receivers:
        raise refuse(
            "receivers",
            "recorder-receives",
            "Must include you: whoever records it is one of them.",
        )
    for uid in body.receivers:
        if uid in kept.get("receivers", []):
            continue
        u = s.get(User, uid)
        if u is None or u.deleted or u.linkId is not None or not u.active:
            raise refuse("receivers", "receiver-invalid", "Must be a user of this household.")


def _set_pairs(s, entity, key: str, g: Gift, column: str, ids_: list[str], by: str) -> None:
    now = clock.now()
    have = {
        getattr(x, column): x
        for x in s.scalars(ordered(select(entity).where(getattr(entity, key) == g.id), "default"))
    }
    for k, x in have.items():
        if k not in ids_ and not x.deleted:
            x.mark_deleted(by, now)
    for k in ids_:
        x = have.get(k)
        if x is None:
            s.add(entity(**{key: g.id, column: k}, createdAt=now))
        elif x.deleted:
            x.restore()


def _categorize(s, t_id: str) -> None:
    """A gift's purchase goes under Gifts in budgets (S7.8.4), unless already categorized."""
    t = s.get(Transaction, t_id)
    if t.categoryId:
        return
    cat = s.scalars(select(Category).where(Category.builtIn == "gifts")).first()
    if cat is not None:
        t.categoryId = cat.id


def _linked(s, c: Caller, before: str | None, after: str | None) -> None:
    """A purchase newly linked to a gift: put under Gifts when uncategorized, and recorded."""
    if not after or after == before:
        return
    _categorize(s, after)
    t = s.get(Transaction, after)
    a = s.get(Account, t.accountId)
    activity.record(
        s,
        "gift.purchase-linked",
        actor=c.id,
        subject_kind="account",
        subject_id=a.id,
        owner=a.ownerId,
    )


def _gift_create(ctx, record_id: str, body: GiftRecord) -> None:
    """Made by whoever saves it: within a plan they give in, or direct (S7.8.1)."""
    s, c = ctx.s, ctx.caller
    values = _check_gift(ctx, body, None, {})
    g = Gift(id=record_id, ownerId=c.id, **values)
    s.add(g)
    s.flush()
    _set_pairs(s, GiftPerson, "giftId", g, "personId", body.people, c.id)
    _set_pairs(s, GiftReceiver, "giftId", g, "userId", body.receivers, c.id)
    documents.keep_set(s, c.id, "gift", g.id, [], body.documentIds)
    _linked(s, c, None, g.transactionId)
    plan = s.get(GiftPlan, g.planId) if g.planId else None
    _record(s, "gift.made", c, plan, _title_of(s, plan.id) if plan else None, gift=g.description)


def _gift_editable(ctx, gift_id: str) -> Gift:
    """A gift the caller may change: its maker, a giver of its plan, or for the thank-you of
    one received, one of its receivers (S7.8.3)."""
    s, c = ctx.s, ctx.caller
    perms = access.perms(s, Gift, gift_id, c.id)
    g = s.get(Gift, gift_id) if perms is not None else None
    # Who reads a gift but neither writes it nor received it is a linked reader, who never
    # saves here.
    if g is None or g.deleted or not (perms.writable or _receiver(s, c, g)):
        raise Problem(404, "not-found", "Not found")
    return g


def _receiver(s, c: Caller, g: Gift) -> bool:
    return g.status == "received" and c.id in gifts.receivers_of_gifts(s, [g.id])[g.id]


def _gift_current(ctx, g: Gift) -> dict:
    s = ctx.s
    return {
        "people": gifts.people_of_gifts(s, [g.id])[g.id],
        "receivers": gifts.receivers_of_gifts(s, [g.id])[g.id],
        "documentIds": [r.id for r in documents.of_item(s, g.id, "gift")],
        **{f: getattr(g, f) for f in GIFT_FIELDS},
    }


def _thank_you(ctx, g: Gift, body: GiftRecord, was: dict) -> None:
    """One of a received gift's receivers, not its recorder, ticks its thank-you and nothing
    else (S7.8.3): written as the server, since the gift is its recorder's to change."""
    asked = {**was, **body.model_dump(include=set(was))}
    other = [f for f in was if f != "thankYou" and asked.get(f) != was.get(f)]
    if other:
        raise refuse(
            other[0], "recorder-only", "Only whoever recorded it changes it; tick the thank-you."
        )
    if body.thankYou == g.thankYou:
        return
    with scoping.as_server(ctx.s, "a received gift's receiver ticks its thank-you") as srv:
        srv.get(Gift, g.id).thankYou = body.thankYou
    activity.record(
        ctx.s,
        "gift.changed",
        actor=ctx.caller.id,
        owner=g.ownerId,
        detail={"gift": g.description, "changes": [["the thank-you", None, None]]},
    )


def _gift_update(ctx, g: Gift, body: GiftRecord) -> None:
    s, c = ctx.s, ctx.caller
    was = _gift_current(ctx, g)
    if not access.perms(s, Gift, g.id, c.id).writable:
        _thank_you(ctx, g, body, was)
        return
    before_plan = g.planId
    values = _check_gift(ctx, body, g, was)
    before = g.transactionId
    for k, v in values.items():
        setattr(g, k, v)
    _set_pairs(s, GiftPerson, "giftId", g, "personId", body.people, c.id)
    _set_pairs(s, GiftReceiver, "giftId", g, "userId", body.receivers, c.id)
    documents.keep_set(s, c.id, "gift", g.id, was["documentIds"], body.documentIds)
    if set(was["documentIds"]) - set(body.documentIds):
        _free_detached(ctx, g.id)
    _linked(s, c, before, g.transactionId)
    s.flush()
    now = _gift_current(ctx, g)
    names = gifts.named(s, set(was["people"]) | set(now["people"]))
    for d in (was, now):
        d["people"] = [names[p].name for p in d["people"] if p in names]
    said = changes(was, now, GIFT_WORDS, AMOUNTS)
    old = s.get(GiftPlan, before_plan) if before_plan else None
    new = s.get(GiftPlan, g.planId) if g.planId else None
    if before_plan != g.planId:
        if old is not None:
            _record(s, "gift.taken-out", c, old, _title_of(s, old.id), gift=g.description)
        if new is not None:
            _record(s, "gift.put-in", c, new, _title_of(s, new.id), gift=g.description)
        if old is None or new is None:
            # Its maker's own entry for the move to or from a direct gift.
            _record(
                s,
                "gift.put-in" if new is not None else "gift.taken-out",
                c,
                None,
                None,
                gift=g.description,
                plan=_title_of(s, (new or old).id),
            )
    if said:
        _record(
            s,
            "gift.changed",
            c,
            new,
            _title_of(s, new.id) if new else None,
            gift=g.description,
            changes=said,
        )


def _gift_delete(ctx, g: Gift) -> None:
    s, c = ctx.s, ctx.caller
    plan = s.get(GiftPlan, g.planId) if g.planId else None
    g.mark_deleted(c.id)
    _record(s, "gift.deleted", c, plan, _title_of(s, plan.id) if plan else None, gift=g.description)


save.register(
    save.Kind(
        prefix="Gift",
        entity=Gift,
        fields=GiftRecord,
        create=_gift_create,
        editable=_gift_editable,
        current=_gift_current,
        update=_gift_update,
        delete=_gift_delete,
        read=lambda ctx, record_id: _gift_for(ctx.s, ctx.caller, record_id),
    )
)


# ---------- the document lines a gift's cost is made of (S7.8.9) ----------


class GiftLineRecord(Model):
    """A line of a document kept with the gift, and how many of it the gift is (S7.8.9.3)."""

    giftId: IdOf("Gift")  # type: ignore[valid-type]
    lineId: IdOf("DcLin")  # type: ignore[valid-type]
    quantity: Decimal


class GiftLineOut(GiftLineRecord):
    id: str
    version: int


def _gift_line_out(gl: GiftLine) -> GiftLineOut:
    return GiftLineOut(
        id=gl.id, version=gl.version, giftId=gl.giftId, lineId=gl.lineId, quantity=gl.quantity
    )


@router.get("/gifts/{gift_id}/lines", response_model=list[GiftLineOut])
def gift_lines(gift_id: str, request: Request, c: Caller = Depends(caller)):
    """The document lines its cost is made of (S7.8.9), each a record of its own."""
    with server(request).db.read(user=c.id) as s:
        if access.perms(s, Gift, gift_id, c.id) is None:
            raise Problem(404, "not-found", "Not found")
        return [
            _gift_line_out(gl)
            for gl in s.scalars(
                ordered(
                    select(GiftLine).where(GiftLine.giftId == gift_id, GiftLine.deleted == false()),
                    "default",
                )
            )
        ]


def _gift_line_checked(ctx, body: GiftLineRecord) -> None:
    """A quantity above none, of a line no more than what is left of it once every other
    gift's is counted, on a document kept with the gift: checked once the save's ops are in,
    so a document attached and lines taken in the same save are counted (S7.8.9)."""
    if body.quantity <= 0:
        raise refuse("quantity", "quantity-invalid", "Must be more than zero.")
    _gift_editable(ctx, body.giftId)
    gift_id, line_id = body.giftId, body.lineId
    ctx.verify(f"gift-line:{gift_id}:{line_id}", lambda: _gift_line_fits(ctx, gift_id, line_id))


def _gift_line_fits(ctx, gift_id: str, line_id: str) -> None:
    from ..documents import lines as document_lines
    from ..store.entities.documents import DocumentLine, DocumentLink

    s = ctx.s
    kept = s.scalar(
        select(DocumentLink.documentId)
        .join(DocumentLine, DocumentLine.documentId == DocumentLink.documentId)
        .where(
            DocumentLine.id == line_id,
            DocumentLine.deleted == false(),
            DocumentLink.kind == "gift",
            DocumentLink.itemId == gift_id,
            DocumentLink.deleted == false(),
        )
    )
    if kept is None:
        raise refuse(
            "lineId", "line-not-kept-with", "Must be a line of a document kept with the gift."
        )
    with scoping.as_server(s, "what is left of a document's line") as srv:
        ln = srv.get(DocumentLine, line_id)
        if document_lines.uses(srv, [ln])[ln.id].given > ln.quantity:
            raise refuse(
                "quantity",
                "quantity-over",
                f"At most {ln.quantity.normalize():f} of it, less what other gifts are.",
            )


def _free_detached(ctx, gift_id: str) -> None:
    """A document detached from the gift takes the gift's lines of it away, once the save's ops
    are in, so a line the same save took away is never taken twice (S7.8.9.3)."""
    from ..documents import lines as document_lines

    ctx.verify(
        f"gift-lines-detached:{gift_id}",
        lambda: document_lines.free_detached(ctx.s, ctx.caller.id, gift_id),
    )


def _gift_line_create(ctx, record_id: str, body: GiftLineRecord) -> None:
    _gift_line_checked(ctx, body)
    ctx.s.add(
        GiftLine(id=record_id, giftId=body.giftId, lineId=body.lineId, quantity=body.quantity)
    )


def _gift_line_editable(ctx, record_id: str) -> GiftLine:
    gl = ctx.s.get(GiftLine, record_id)
    if gl is None or gl.deleted:
        raise Problem(404, "not-found", "Not found")
    _gift_editable(ctx, gl.giftId)
    return gl


def _gift_line_update(ctx, gl: GiftLine, body: GiftLineRecord) -> None:
    if (body.giftId, body.lineId) != (gl.giftId, gl.lineId):
        raise refuse("lineId", "gift-line-fixed", "Cannot move a gift's line to another gift.")
    _gift_line_checked(ctx, body)
    gl.quantity = body.quantity


save.register(
    save.Kind(
        prefix="GfLin",
        entity=GiftLine,
        fields=GiftLineRecord,
        create=_gift_line_create,
        editable=_gift_line_editable,
        current=lambda ctx, gl: {
            "giftId": gl.giftId,
            "lineId": gl.lineId,
            "quantity": gl.quantity,
        },
        update=_gift_line_update,
        delete=lambda ctx, gl: gl.mark_deleted(ctx.caller.id),
        read=lambda ctx, record_id: _gift_line_out(ctx.s.get(GiftLine, record_id)),
    )
)
