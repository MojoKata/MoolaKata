"""Gifts (requirements S7.7, S7.8): gift plans, each for one occasion, whose givers plan gifts
for its receivers against its budget; gifts within a plan or direct; what each user may see
(a plan's givers, a gift's maker, a received gift's receivers, never a receiver); the
occasions coming up in the plans a user gives in; spending by plan, person, occasion and year;
and the gift-tax flag."""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from sqlalchemy import false, select, update
from sqlalchemy.orm import Session

from .. import access, people
from ..projections import taxtables
from ..store import scoping
from ..store.entities.education import (
    Gift,
    GiftBudget,
    GiftPerson,
    GiftPlan,
    GiftPlanGiver,
    GiftPlanGroup,
    GiftPlanReader,
    GiftPlanReceiver,
    GiftReceiver,
    Person,
)
from ..store.entities.users import User
from ..store.sortings import ordered, sort_key
from . import holidays

ZERO = Decimal(0)
UPCOMING_DAYS = 60
OCCASIONS = ("birthday", "wedding", "holiday", "custom")
STATUSES = ("idea", "planned", "bought", "given", "received")
SPENT = ("bought", "given")
NOT_YET = ("idea", "planned")


# ---- A plan and the sets it holds (S7.7.1, S7.7.5) ----


def _pairs(s: Session, entity, column: str, plan_ids: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {i: [] for i in plan_ids}
    if not plan_ids:
        return out
    for x in s.scalars(
        ordered(
            select(entity).where(entity.planId.in_(plan_ids), entity.deleted == false()), "default"
        )
    ):
        out[x.planId].append(getattr(x, column))
    return out


def receivers_of(s: Session, plan_ids: list[str]) -> dict[str, list[str]]:
    """Each plan's receivers, their person ids, live ones only: a deleted person has left."""
    return _pairs(s, GiftPlanReceiver, "personId", plan_ids)


def givers_of(s: Session, plan_ids: list[str]) -> dict[str, list[str]]:
    """The users each plan names as its givers."""
    return _pairs(s, GiftPlanGiver, "userId", plan_ids)


def groups_of(s: Session, plan_ids: list[str]) -> dict[str, list[str]]:
    """The groups each plan names as its givers."""
    return _pairs(s, GiftPlanGroup, "groupId", plan_ids)


def readers_of(s: Session, plan_ids: list[str]) -> dict[str, list[str]]:
    """The users of linked servers each plan names as its readers (S7.8.5)."""
    return _pairs(s, GiftPlanReader, "userId", plan_ids)


def former_of(s: Session, plan_ids: list[str]) -> dict[str, list[str]]:
    """Each plan's receivers who were deleted (S7.8.6): kept by name, read as the server."""
    out: dict[str, list[str]] = {i: [] for i in plan_ids}
    if not plan_ids:
        return out
    q = ordered(
        select(GiftPlanReceiver.planId, GiftPlanReceiver.personId)
        .join(Person, Person.id == GiftPlanReceiver.personId)
        .where(GiftPlanReceiver.planId.in_(plan_ids), Person.deletedAt.is_not(None)),
        "default",
        model=GiftPlanReceiver,
    )
    # One row per plan and person (the pair is the key).
    for plan_id, pid in s.execute(scoping.unscoped(q, "a past plan's deleted receivers")):
        out[plan_id].append(pid)
    return out


@dataclass
class Plan:
    """A gift plan the user reads, with what they hold of it and the sets it holds."""

    plan: GiftPlan
    perms: access.Perms
    receivers: list[str]
    givers: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    readers: list[str] = field(default_factory=list)
    former: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.plan.id

    @property
    def gives(self) -> bool:
        """The reader is one of its givers, not one of its linked readers."""
        return self.perms.writable

    @property
    def past(self) -> bool:
        """No receiver left: its history stays, and it has no more dates (S7.8.6)."""
        return not self.receivers


def _in_order(s: Session, gp: GiftPlan, person_ids: list[str]) -> list[str]:
    """A plan's people in the order they are named: by name, and a couple by (sex, name), men
    first (S10.10.7). Read as the server, since a plan names whoever it names (R3.14)."""
    if len(person_ids) < 2:
        return person_ids
    q = select(Person.id, Person.name, Person.sex).where(Person.id.in_(person_ids))
    rows = s.execute(scoping.unscoped(q, "the order a gift plan names its people in")).all()
    couple = gp.occasion == "wedding"
    key = {r.id: ((r.sex != "male") if couple else False, r.name, r.id) for r in rows}
    return sorted(person_ids, key=lambda p: key[p])  # every receiver is a Person row


def _plans(s: Session, rows: list[tuple[GiftPlan, access.Perms]]) -> list[Plan]:
    ids_ = [gp.id for gp, _ in rows]
    rec, giv, grp, rdr = (f(s, ids_) for f in (receivers_of, givers_of, groups_of, readers_of))
    former = former_of(s, [i for i in ids_ if not rec[i]])
    for gp, _ in rows:
        rec[gp.id] = _in_order(s, gp, rec[gp.id])
        if gp.id in former:
            former[gp.id] = _in_order(s, gp, former[gp.id])
    return [
        Plan(gp, perms, rec[gp.id], giv[gp.id], grp[gp.id], rdr[gp.id], former.get(gp.id, []))
        for gp, perms in rows
    ]


def visible_plans(s: Session, user_id: str) -> list[Plan]:
    """The plans the user gives in, and for a linked server's user those they read."""
    return _plans(s, access.listing(s, GiftPlan, user_id, sorting="default"))


def plan_by_id(
    s: Session, user_id: str, plan_id: str, need: Literal["read", "write"] = "read"
) -> Plan:
    """A plan the user reads, and gives in when they `need` to change it: a local user reads
    only the plans they give in, so one they don't is not found (S7.7.5)."""
    from ..errors import Problem

    perms = access.perms(s, GiftPlan, plan_id, user_id)
    gp = s.get(GiftPlan, plan_id) if perms is not None else None
    if gp is None or (need == "write" and not perms.writable):
        raise Problem(404, "not-found", "Not found")
    return _plans(s, [(gp, perms)])[0]


def giving_users(s: Session, plan_id: str) -> set[str]:
    """Who gives in a plan now: its users and its groups' members, never a receiver (S7.8.5),
    as its access view holds them."""
    return {u for u, p in access.holders_of(s, GiftPlan, plan_id).items() if p.writable}


# ---- Its occasion and its date (S7.7.1) ----


@dataclass
class Date:
    date: dt.date
    turns: int | None = None  # a birthday's age, an anniversary's count


def _safe(year: int, month: int, day: int) -> dt.date:
    try:
        return dt.date(year, month, day)
    except ValueError:  # 29 February
        return dt.date(year, month, 28)


def marriage_of(s: Session, a: str, b: str) -> dt.date | None:
    """The day two people's marriage began, while it holds (S7.7.1)."""
    for r in people.live_relationships(s, [a]):
        if (
            r.relation == "spouse"
            and {r.person1Id, r.person2Id} == {a, b}
            and r.fromDate
            and people.holds_on(s, r, people.today())
        ):
            return r.fromDate
    return None


def wedding_of(s: Session, person_id: str) -> dt.date | None:
    """The start of the person's marriage, while it holds: what Gifts' People shows of them."""
    for r in people.live_relationships(s, [person_id]):
        if r.relation == "spouse" and r.fromDate and people.holds_on(s, r, people.today()):
            return r.fromDate
    return None


def date_in(s: Session, x: Plan, year: int) -> Date | None:
    """A plan's date in a year, if it has one: a birthday's and a wedding's from its people, a
    holiday's from the shipped list, a custom one's its own from the year it began. A plan with
    no receiver left has none."""
    gp = x.plan
    if x.past:
        return None
    if gp.occasion == "birthday":
        p = s.get(Person, x.receivers[0])
        if p is None or not (p.birthMonth and p.birthDay) or p.diedOn:
            return None
        return Date(
            _safe(year, p.birthMonth, p.birthDay), year - p.birthYear if p.birthYear else None
        )
    if gp.occasion == "wedding":
        began = marriage_of(s, *x.receivers[:2]) if len(x.receivers) == 2 else None
        if began is None or year <= began.year:
            return None
        return Date(_safe(year, began.month, began.day), year - began.year)
    if gp.occasion == "holiday":
        day = holidays.date_of(gp.holiday, year)
        return Date(day) if day is not None else None
    if gp.year and year < gp.year:
        return None  # dated from the year it began (S7.7.1)
    return Date(_safe(year, gp.month, gp.day), year - gp.year if gp.year else None)


def next_date(s: Session, x: Plan, today: dt.date) -> Date | None:
    for y in (today.year, today.year + 1):
        d = date_in(s, x, y)
        if d is not None and d.date >= today:
            return d
    if x.plan.occasion == "custom" and x.plan.year and x.plan.year > today.year:
        return date_in(s, x, x.plan.year)
    return None


def occasion_label(gp: GiftPlan) -> str:
    """The occasion alone: Birthday, Wedding anniversary, a holiday's name, a custom one's."""
    if gp.occasion == "holiday":
        return holidays.label(gp.holiday)
    if gp.occasion == "custom":
        return gp.name  # required at Save (S7.7.1)
    return {"birthday": "Birthday", "wedding": "Wedding anniversary"}[gp.occasion]


def _and(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def plan_name(gp: GiftPlan, names: list[str]) -> str:
    """A plan by its occasion and receivers (S7.7.1): *Lisa's birthday*, *John and Jane's
    wedding anniversary*, *Christmas: Emma and Jack*."""
    if not names:
        return occasion_label(gp)
    if gp.occasion == "birthday":
        return f"{names[0]}'s birthday"
    if gp.occasion == "wedding":
        return f"{_and(names)}'s wedding anniversary"
    return f"{occasion_label(gp)}: {_and(names)}"


@dataclass(frozen=True)
class Named:
    """A person a record names, by name: deleted ones too (S7.8.6), and ones the reader can't
    see (R3.14)."""

    id: str
    name: str
    deleted: bool

    @property
    def shown(self) -> str:
        return f"{self.name} (deleted)" if self.deleted else self.name


def named(s: Session, person_ids) -> dict[str, Named]:
    """The people records name, by name, deleted ones too: read as the server, since a record
    the reader sees names whoever it names (R3.14)."""
    ids_ = list(person_ids)
    if not ids_:
        return {}
    q = select(Person.id, Person.name, Person.deletedAt).where(Person.id.in_(ids_))
    rows = s.execute(scoping.unscoped(q, "the people gift records name"))
    return {r.id: Named(r.id, r.name, r.deletedAt is not None) for r in rows}


def name_of(s: Session, x: Plan) -> str:
    whom = named(s, x.receivers or x.former)
    return plan_name(x.plan, [whom[p].shown for p in (x.receivers or x.former) if p in whom])


# ---- Its budget (S7.7.4) ----


def budgets_of(s: Session, plan_ids: list[str]) -> dict[str, list[GiftBudget]]:
    out: dict[str, list[GiftBudget]] = {i: [] for i in plan_ids}
    if not plan_ids:
        return out
    for b in s.scalars(
        ordered(
            select(GiftBudget).where(
                GiftBudget.planId.in_(plan_ids), GiftBudget.deleted == false()
            ),
            "default",
        )
    ):
        out[b.planId].append(b)
    return out


def budget_in(rows: list[GiftBudget], year: int, person_id: str | None = None) -> Decimal | None:
    """The plan's budget for a year (or a receiver's, `person_id`): the latest set in that year
    or before, which holds until changed; none when none was set, or the latest is empty."""
    held = [b for b in rows if b.personId == person_id and b.year <= year]
    return max(held, key=sort_key(GiftBudget)).amount if held else None


# ---- Gifts (S7.8) ----


def people_of_gifts(s: Session, gift_ids: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {i: [] for i in gift_ids}
    if not gift_ids:
        return out
    for gp in s.scalars(
        ordered(
            select(GiftPerson).where(
                GiftPerson.giftId.in_(gift_ids), GiftPerson.deleted == false()
            ),
            "default",
        )
    ):
        out[gp.giftId].append(gp.personId)
    return out


def receivers_of_gifts(s: Session, gift_ids: list[str]) -> dict[str, list[str]]:
    """The users each received gift came to (S7.8.3)."""
    out: dict[str, list[str]] = {i: [] for i in gift_ids}
    if not gift_ids:
        return out
    for r in s.scalars(
        ordered(
            select(GiftReceiver).where(
                GiftReceiver.giftId.in_(gift_ids), GiftReceiver.deleted == false()
            ),
            "default",
        )
    ):
        out[r.giftId].append(r.userId)
    return out


def readable(s: Session, user_id: str, *where) -> list[tuple[Gift, list[str]]]:
    """The gifts the user reads, with their people (GiftAccess)."""
    rows = [g for g, _ in access.listing(s, Gift, user_id, *where, sorting="default")]
    whom = people_of_gifts(s, [g.id for g in rows])
    return [(g, whom[g.id]) for g in rows]


def direct_label(g: Gift) -> str:
    """A direct gift's occasion, or none: an idea with none is *An idea*."""
    if not g.occasion:
        return "No occasion"
    if g.occasion == "birthday":
        return "Birthday"
    if g.occasion == "wedding":
        return "Wedding anniversary"
    if g.occasion == "custom":
        return g.occasionName  # required at Save (S7.8.1)
    key = g.occasion.partition(":")[2]
    return holidays.label(key) if key in holidays.HOLIDAYS else "An occasion"


# ---- Upcoming occasions (S7.7.3) ----


@dataclass
class ForReceiver:
    person: Named
    planned: int  # gifts planned, bought or given for them
    bought: int  # bought or given

    @property
    def missing(self) -> str:
        if self.bought:
            return f"{self.bought} bought"
        if self.planned:
            return f"{self.planned} planned, nothing bought"
        return "no gift yet"


@dataclass
class Upcoming:
    plan: Plan
    name: str
    occasion: str
    date: Date
    days: int
    inLead: bool
    budget: Decimal | None
    gifts: list[Gift] = field(default_factory=list)
    planned: Decimal = ZERO  # what its gifts for that year cost so far
    receivers: list[ForReceiver] = field(default_factory=list)

    @property
    def due(self) -> bool:
        """Inside its lead time with a receiver nothing is bought for yet: an alert and a line
        on the Dashboard (S7.7.3)."""
        return self.inLead and any(not r.bought for r in self.receivers)


def what_is_missing(u: Upcoming) -> str:
    """'no gift yet', or for several receivers each one's ('Emma: 1 bought · Jack: no gift
    yet')."""
    if len(u.receivers) == 1:
        return u.receivers[0].missing
    return " · ".join(f"{r.person.name}: {r.missing}" for r in u.receivers)


def title(u: Upcoming) -> str:
    """'Lisa's birthday in 9 days', 'Christmas: Emma and Jack tomorrow'."""
    when = "today" if u.days == 0 else "tomorrow" if u.days == 1 else f"in {u.days} days"
    return f"{u.name} {when}"


def upcoming(s: Session, user_id: str, today: dt.date, days: int = UPCOMING_DAYS) -> list[Upcoming]:
    """The plans the user gives in whose date falls in the next 60 days, each with its budget,
    its gifts for that year and what each receiver still lacks (S7.7.3)."""
    plans = [x for x in visible_plans(s, user_id) if x.gives and not x.past]
    end = today + dt.timedelta(days=days)
    budgets = budgets_of(s, [x.id for x in plans])
    gifts = readable(s, user_id, Gift.planId.in_([x.id for x in plans]))
    whom = named(s, {p for x in plans for p in x.receivers})
    out = []
    for x in plans:
        for year in sorted({today.year, end.year}):
            d = date_in(s, x, year)
            if d is None or not today <= d.date <= end:
                continue
            left = (d.date - today).days
            mine = [
                (g, ps)
                for g, ps in gifts
                if g.planId == x.id and g.occasionYear == year and g.status != "idea"
            ]
            out.append(
                Upcoming(
                    x,
                    plan_name(x.plan, [whom[p].name for p in x.receivers]),
                    occasion_label(x.plan),
                    d,
                    left,
                    left <= x.plan.leadDays,
                    budget_in(budgets[x.id], year),
                    [g for g, _ in mine],
                    sum((g.cost or ZERO for g, _ in mine), ZERO),
                    [
                        ForReceiver(
                            whom[p],
                            sum(1 for _, ps in mine if p in ps),
                            sum(1 for g, ps in mine if p in ps and g.status in SPENT),
                        )
                        for p in x.receivers
                    ],
                )
            )
    return sorted(out, key=lambda u: (u.date.date, u.name))


# ---- Spending, history and the gift-tax flag (S7.8.4, S7.8.7) ----


@dataclass
class Spending:
    year: int
    byPerson: list[tuple[Named, Decimal]]
    byOccasion: list[tuple[str, Decimal]]
    byYear: list[tuple[int, Decimal]]
    flagged: list[tuple[Named, Decimal, Decimal]]  # given in money above the exclusion


def spending(s: Session, user_id: str, year: int) -> Spending:
    """What the user's readable gifts cost: by person (a gift's cost split among its people),
    by occasion and by year; and the people the user gave money to above the annual exclusion
    (their own cash gifts, within plans or direct, and their 529 contributions)."""
    me = s.get(User, user_id)
    by_person: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_occasion: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_year: dict[int, Decimal] = defaultdict(lambda: ZERO)
    money: dict[str, Decimal] = defaultdict(lambda: ZERO)
    plans = {x.id: x for x in visible_plans(s, user_id)}
    for g, ps in readable(s, user_id):
        if g.status not in SPENT or not g.cost:
            continue
        by_year[g.occasionYear] += g.cost
        if g.occasionYear != year:
            continue
        share = g.cost / max(len(ps), 1)
        for pid in ps:
            by_person[pid] += share
        x = plans.get(g.planId) if g.planId else None
        if x is not None:
            label = occasion_label(x.plan)
        else:
            label = direct_label(g) if g.occasion else "Other"
        by_occasion[label] += g.cost
    for pid, amount in _cash_given(s, user_id, year).items():
        money[pid] += amount
    # 529 contributions to the person are gifts to them too (S1.8.2, S7.8.7).
    from .. import education
    from ..store.entities.accounts import Account
    from ..store.entities.education import EducationPlan

    # Every 529 of the user's counts; a five-year election is a fifth of it in each of its
    # five years.
    for plan in s.scalars(
        ordered(
            select(EducationPlan)
            .join(Account, Account.id == EducationPlan.accountId)
            # A 529's plan is never deleted alone: it goes with its account.
            .where(Account.ownerId == user_id, Account.deleted == false()),
            "default",
        )
    ):
        if me is not None and plan.beneficiaryId == me.personId:
            continue
        a = s.get(Account, plan.accountId)
        for r in education.contributions(s, a):
            if r.contributor == "owner":
                money[plan.beneficiaryId] += education.counted_years(s, r).get(year, ZERO)
    limit = Decimal(str(taxtables.figures(s, year)["giftExclusion"]))
    whom = named(s, set(by_person) | set(money))
    # People by name, folded as every name order is (#778).
    by_name = sort_key(Person, of=lambda x: x[0])
    return Spending(
        year=year,
        byPerson=sorted(
            ((whom[pid], amt) for pid, amt in by_person.items()),
            key=by_name,
        ),
        byOccasion=sorted(by_occasion.items(), key=lambda x: (-x[1], x[0])),
        byYear=sorted(by_year.items()),
        flagged=sorted(
            ((whom[pid], amt, limit) for pid, amt in money.items() if amt > limit),
            key=by_name,
        ),
    )


def _cash_given(s: Session, user_id: str, year: int) -> dict[str, Decimal]:
    """The cash a user gave each person in a year (S7.8.7): every cash gift bought or given
    that they made, or that was paid from an account of theirs, shared out among its people;
    whether or not they still see it (a plan they left), so read as the server; never another
    giver's money."""
    from ..store.entities.accounts import Account, Transaction

    payer = (
        select(Account.ownerId)
        .join(Transaction, Transaction.accountId == Account.id)
        .where(Transaction.id == Gift.transactionId, Transaction.deletedAt.is_(None))
        .scalar_subquery()
    )
    q = (
        select(Gift.id, Gift.cost, Gift.ownerId, payer.label("payer"))
        .outerjoin(GiftPlan, GiftPlan.id == Gift.planId)
        .where(
            Gift.deletedAt.is_(None),
            GiftPlan.deletedAt.is_(None),
            Gift.cash,
            Gift.status.in_(SPENT),
            Gift.cost.is_not(None),
            Gift.occasionYear == year,
        )
    )
    rows = [
        r
        for r in s.execute(scoping.unscoped(q, "the cash a user gave, seen by them or not"))
        if (r.payer or r.ownerId) == user_id
    ]
    whom = people_of_gifts(s, [r.id for r in rows])
    out: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for r in rows:
        for pid in whom[r.id]:
            out[pid] += r.cost / max(len(whom[r.id]), 1)
    return out


@dataclass
class PlanYear:
    year: int
    spent: Decimal
    budget: Decimal | None
    receivers: list[tuple[str, Decimal, Decimal | None]]  # person id, spent, budget


def plan_years(s: Session, user_id: str, x: Plan) -> list[PlanYear]:
    """A plan's spending per year against its budget, and each receiver's against theirs
    (S7.8.4): every year it spent in or set a budget for, and this one."""
    gifts = readable(s, user_id, Gift.planId == x.id)
    budgets = budgets_of(s, [x.id])[x.id]
    years = {g.occasionYear for g, _ in gifts if g.status in SPENT and g.cost} | {
        b.year for b in budgets
    }
    years.add(people.today().year)
    whom = list(dict.fromkeys([*x.receivers, *x.former, *(p for _, ps in gifts for p in ps)]))
    out = []
    for y in sorted(years):
        spent = ZERO
        each: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for g, ps in gifts:
            if g.occasionYear != y or g.status not in SPENT or not g.cost:
                continue
            spent += g.cost
            for p in ps:
                each[p] += g.cost / max(len(ps), 1)
        out.append(
            PlanYear(
                y,
                spent,
                budget_in(budgets, y),
                [
                    (p, each.get(p, ZERO), budget_in(budgets, y, p))
                    for p in whom
                    if p in x.receivers or p in each
                ],
            )
        )
    return out


# ---- A deleted person (S7.8.6) ----


def delete_person(s: Session, p: Person, by: str) -> None:
    """Deleting a person (S7.8.6): they leave every plan's receivers, ideas and planned gifts
    for them alone are deleted, one for others too loses only them, and every other gift keeps
    them by name. Every user's, read and marked as the server: the deleter's session reads only
    what they see."""
    from .. import clock

    now = clock.now()
    p.mark_deleted(by, now)
    s.execute(
        update(GiftPlanReceiver)
        .where(GiftPlanReceiver.personId == p.id, GiftPlanReceiver.deletedAt.is_(None))
        .values(deletedAt=now, deletedById=by)
        .execution_options(synchronize_session=False)
    )
    s.execute(
        update(GiftBudget)
        .where(GiftBudget.personId == p.id, GiftBudget.deletedAt.is_(None))
        .values(deletedAt=now, deletedById=by, version=GiftBudget.version + 1, updatedAt=now)
        .execution_options(synchronize_session=False)
    )
    links = list(
        s.scalars(
            ordered(
                select(GiftPerson).where(
                    GiftPerson.personId == p.id, GiftPerson.deleted == false()
                ),
                "default",
            )
        )
    )
    whom = people_of_gifts(s, [x.giftId for x in links])
    q = select(Gift.id).where(
        Gift.id.in_(list(whom)), Gift.deletedAt.is_(None), Gift.status.in_(NOT_YET)
    )
    going = set(s.scalars(scoping.unscoped(q, "every user's gifts for a deleted person")))
    alone = [g for g in going if whom[g] == [p.id]]
    s.execute(
        update(Gift)
        .where(Gift.id.in_(alone))
        .values(deletedAt=now, deletedById=by, version=Gift.version + 1, updatedAt=now)
        .execution_options(synchronize_session=False)
    )
    for x in links:
        if x.giftId in going and x.giftId not in alone:
            x.mark_deleted(by, now)
