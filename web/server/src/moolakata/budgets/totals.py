"""A budget's monthly totals (requirements S7.3.10): the first of the two steps its figures are
worked out in, kept for each month, account and category, and the same whichever side works
the figures out from them, its own screens or a linked copy's (S11.3.1).

- For each month, account and category: the signed total and the first day it was counted,
  which orders a card's charges (S7.13.2).
- For each month and account: what moved out to or in from accounts the budget doesn't count
  with no category (S7.3.2), how many of its transactions are uncategorised, and in an envelope
  budget its month-end balance and what the budget's own accounts paid it as a card.

Each account is counted with every other the budget counts that month, so a transfer between
two of them moves no money (S7.3.2), and a month's figure for a category is the sum over its
accounts. A month's totals are kept as `cache.py` keeps a month's figures, under the data
version they were worked out from.

`Basis` is what the second step reads: the budget's own rows and these totals. `Source` reads
them here; `Copy` from what a link brought (S11.3.1.2), each account by its id, as the budget
names the accounts it is built from to everyone it is shared with (S10.3.4)."""

import datetime as dt
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import (
    ZERO,
    Members,
    Moved,
    Tree,
    add_months,
    amounts,
    lines,
    members,
    month_end,
    tree,
    uncategorised,
)

CARD = "credit-card"


@dataclass(frozen=True)
class AccountMonth:
    """One account's month in a budget. `moved` lists each transfer to sort, at the source
    alone: what crosses is its sums (`movedOut`, `movedIn`)."""

    accountId: str
    card: bool
    order: int  # its place among the budget's accounts by name, as Account sorts them
    totals: dict[str, Decimal]
    first: dict[str, dt.date]
    movedOut: Decimal
    movedIn: Decimal
    uncategorised: int
    balance: Decimal | None = None  # at the month's end, in an envelope budget
    paid: Decimal = ZERO  # a card's payments from the budget's own accounts
    moved: tuple[Moved, ...] | None = None


@dataclass(frozen=True)
class MonthTotals:
    month: dt.date
    accounts: tuple[AccountMonth, ...]
    # What is listed to sort, as a link brought it for its viewer (S11.3.1.2); None at the
    # source, which lists it from `accounts`.
    listed: tuple[Moved, ...] | None = None

    def ids(self) -> list[str]:
        return [a.accountId for a in self.accounts]

    def summed(self, accounts=None) -> dict[str, Decimal]:
        """Per category, the sum over the accounts (all of them by default), each category in
        the order it was first counted."""
        accts = self.accounts if accounts is None else accounts
        firsts: dict[str, tuple] = {}
        out: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for n, a in enumerate(accts):
            for i, (k, v) in enumerate(a.totals.items()):
                out[k] += v
                at = (a.first.get(k) or dt.date.max, n, i)
                if k not in firsts or at < firsts[k]:
                    firsts[k] = at
        return {k: out[k] for k in sorted(out, key=lambda k: firsts[k])}

    def moved(self) -> list[Moved]:
        """What is listed to sort, by day: each transfer at the source; in a linked copy, those
        of the accounts shared with its viewer, and of each other account one sum each way,
        where its first one stood at the source (S7.1.1, S11.3)."""
        if self.listed is not None:
            return list(self.listed)
        out: list[Moved] = []
        for a in self.accounts:
            if a.moved is not None:
                out += a.moved
                continue
            for amount in (a.movedOut, a.movedIn):
                if amount:
                    out.append(Moved("", self.month, a.accountId, "", amount, None))
        return sorted(out, key=lambda x: (x.date, x.transactionId))

    def uncategorised(self) -> int:
        return sum(a.uncategorised for a in self.accounts)


def work_out(
    s: Session, tr: Tree, mem: Members, accounts: list, month: dt.date, envelope: bool
) -> MonthTotals:
    """The month's totals over the accounts the budget counts in it (`accounts`: every one it
    ever counts, in their order by name)."""
    from ..store.repos import ledger
    from .envelope import _payments

    now = set(mem.at(month))
    end = month_end(month)
    out = []
    for n, a in enumerate(accounts):
        if a.id not in now:
            continue
        moved: list[Moved] = []
        first: dict[str, dt.date] = {}
        got = amounts(s, [a.id], month, end, moved, tr=tr, inside=now, first=first)
        card = a.type == CARD
        out.append(
            AccountMonth(
                accountId=a.id,
                card=card,
                order=n,
                totals=got,
                first=first,
                movedOut=sum((x.amount for x in moved if x.amount < 0), ZERO),
                movedIn=sum((x.amount for x in moved if x.amount > 0), ZERO),
                uncategorised=uncategorised(s, [a.id], month, end, tr.skip),
                balance=ledger.load(s, a).balance(end) if envelope else None,
                paid=_payments(s, [a.id], now, month).get(a.id, ZERO)
                if envelope and card
                else ZERO,
                moved=tuple(moved),
            )
        )
    return MonthTotals(month, tuple(out))


class Basis(ABC):
    """What a budget's figures are worked out from (S7.3.10): its own rows (`budget`, `tree`,
    `lines`, `moves`) and its monthly totals."""

    budget: object
    tree: Tree
    lines: list
    moves: list

    @abstractmethod
    def month(self, month: dt.date) -> MonthTotals:
        """The month's totals, by account and category."""

    @abstractmethod
    def elsewhere(self, year: int) -> dict[str, Decimal]:
        """The year's Gifts and Giving amounts, as the owner's plans set them (S7.3.6)."""

    @abstractmethod
    def contribution(self, projection_id: str) -> tuple[str, Decimal] | None:
        """A savings line's projection: its name and what it puts in a month (S7.2.1)."""

    def monthly(self, first: dt.date, last: dt.date) -> dict[dt.date, dict[str, Decimal]]:
        """Each month's totals per category, over the accounts counted that month."""
        out = {}
        m = first
        while m <= last:
            out[m] = self.month(m).summed()
            m = add_months(m, 1)
        return out


class Source(Basis):
    """A budget's own rows and totals, read here as the server, for one viewer (S7.1.1)."""

    def __init__(self, s: Session, budget, viewer: str | None = None, lines_=None, moves=None):
        from ..store.entities.accounts import Account
        from ..store.sortings import sort_key
        from . import reserves

        self.s, self.budget, self.viewer = s, budget, viewer
        self.tree = tree(s, budget, viewer)
        self.mem = members(s, budget, viewer)
        # `lines_` and `moves`, when given, stand for the budget's own (a test's, unsaved).
        self.lines = lines(s, budget) if lines_ is None else lines_
        self.moves = reserves.moves(s, budget) if moves is None else moves
        ids = set(self.mem.ever())
        self.accounts = sorted(
            (a for a in (s.get(Account, i) for i in ids) if a is not None), key=sort_key(Account)
        )
        self._months: dict[dt.date, MonthTotals] = {}
        self._elsewhere: dict[int, dict[str, Decimal]] = {}

    def month(self, month: dt.date) -> MonthTotals:
        from . import cache

        if month not in self._months:
            envelope = self.budget.method == "envelope"
            self._months[month] = cache.totals(
                self.s,
                (self.budget.id, self.viewer, month),
                lambda: work_out(self.s, self.tree, self.mem, self.accounts, month, envelope),
            )
        return self._months[month]

    def elsewhere(self, year: int) -> dict[str, Decimal]:
        from .plan import planned_elsewhere

        if year not in self._elsewhere:
            self._elsewhere[year] = planned_elsewhere(self.s, self.budget, self.tree, year)
        return self._elsewhere[year]

    def contribution(self, projection_id: str) -> tuple[str, Decimal] | None:
        from .plan import monthly_contribution

        return monthly_contribution(self.s, projection_id)

    def built_from(self) -> dict:
        """The accounts the budget names to its viewer, by id: those it counts for them and
        the owner's own its rows name (S10.3.4)."""
        from . import named

        return {a.id: a for a in self.accounts} | named(self.s, self.budget)

    def first_day(self) -> dt.date | None:
        """The day of the first transaction of an account it counts."""
        from sqlalchemy import false, func

        from ..store.entities.accounts import Transaction

        ids = [a.id for a in self.accounts]
        if not ids:
            return None
        return self.s.scalar(
            select(func.min(Transaction.date)).where(
                Transaction.accountId.in_(ids), Transaction.deleted == false()
            )
        )


# ---------- crossing a link (S11.3.1.2, link-protocol.md §6) ----------


def _d(x) -> str | None:
    return None if x is None else str(x)


def _listed(mt: MonthTotals, seen: frozenset[str], named: frozenset[str]) -> list[dict]:
    """What is listed to sort as it crosses for a viewer, in its order at the source: a
    transfer of an account shared with them by its transaction, which their copy holds, and
    the other account only when it is one they may see named (`named`); of any other account,
    its transfers each way as one sum, standing where its first one does, with no transaction,
    day or payee (S7.1.1, S11.3)."""
    out: list[dict] = []
    at: dict[tuple[str, bool], int] = {}
    for x in mt.moved():
        if x.accountId in seen and x.transactionId:
            out.append(
                {
                    "transaction": x.transactionId,
                    "account": x.accountId,
                    "other": x.otherAccountId if x.otherAccountId in named else None,
                    "otherDeleted": x.otherDeleted,
                }
            )
            continue
        key = (x.accountId, x.amount < 0)
        if key in at:
            got = out[at[key]]
            got["amount"] = str(Decimal(got["amount"]) + x.amount)
        else:
            at[key] = len(out)
            out.append({"account": x.accountId, "amount": str(x.amount)})
    return out


def crossing(
    mt: MonthTotals, seen: frozenset[str] = frozenset(), named: frozenset[str] = frozenset()
) -> dict:
    """A month's totals as they cross for a viewer: each account by its id (S10.3.4); what is
    listed to sort as `_listed` gives it, `seen` the accounts shared with them and `named`
    those they may see named."""
    return {
        "month": mt.month.isoformat(),
        "moved": _listed(mt, seen, named | seen),
        "accounts": [
            {
                "account": a.accountId,
                "card": a.card,
                "order": a.order,
                "categories": [
                    [k, str(v), a.first[k].isoformat() if k in a.first else None]
                    for k, v in a.totals.items()
                ],
                "movedOut": str(a.movedOut),
                "movedIn": str(a.movedIn),
                "uncategorised": a.uncategorised,
                "balance": _d(a.balance),
                "paid": str(a.paid),
            }
            for a in mt.accounts
        ],
    }


def _moved(x: dict, month: dt.date, transactions: dict[str, dict]) -> Moved | None:
    """One entry of what is listed to sort, as a link brought it: a transfer read from the
    transaction the copy holds (none while it hasn't arrived), or a sum."""
    if "transaction" not in x:
        return Moved("", month, x["account"], "", Decimal(x["amount"]), None)
    t = transactions.get(x["transaction"])
    if t is None:
        return None
    return Moved(
        t["id"],
        dt.date.fromisoformat(t["date"]),
        x["account"],
        x["other"] or "",
        Decimal(str(t["amount"])),
        t.get("payee"),
        bool(x["otherDeleted"]),
    )


def arrived(d: dict, transactions: dict[str, dict] | None = None) -> MonthTotals:
    """A month's totals as a link brought them; `transactions`, the rows the copy holds of
    those it lists to sort, by id."""
    month = dt.date.fromisoformat(d["month"])
    listed = None
    if "moved" in d:
        got = (_moved(x, month, transactions or {}) for x in d["moved"])
        listed = tuple(x for x in got if x is not None)
    return MonthTotals(
        month,
        tuple(
            AccountMonth(
                accountId=a["account"],
                card=bool(a["card"]),
                order=int(a["order"]),
                totals={k: Decimal(v) for k, v, _ in a["categories"]},
                first={k: dt.date.fromisoformat(f) for k, _, f in a["categories"] if f},
                movedOut=Decimal(a["movedOut"]),
                movedIn=Decimal(a["movedIn"]),
                uncategorised=int(a["uncategorised"]),
                balance=None if a["balance"] is None else Decimal(a["balance"]),
                paid=Decimal(a["paid"]),
            )
            for a in d["accounts"]
        ),
        listed,
    )


def listed_transactions(totals: dict[str, dict]) -> set[str]:
    """The transactions a budget's totals list to sort: those the copy reads them from."""
    return {
        x["transaction"]
        for k, v in totals.items()
        if k.startswith("month:")
        for x in v.get("moved") or []
        if "transaction" in x
    }


def plan_crossing(src: Source, months: list[dt.date], readable: set[str]) -> dict:
    """What else the figures read at the source (link-protocol.md §6): the accounts the budget
    is built from, by id, name and kind, shared with the viewer or not (S10.3.4); the categories
    the totals name with their parents, each year's Gifts and Giving, and the savings lines'
    projections the viewer may read (S7.2.1)."""
    from ..store.entities.accounts import Account
    from ..store.entities.users import User
    from ..store.sortings import sort_key

    built = src.built_from()
    # Who made each move, named as the source names them (R3.14).
    makers = {mv.createdById for mv in src.moves}
    users = (
        {u.id: u.displayName for u in src.s.scalars(select(User).where(User.id.in_(makers)))}
        if makers
        else {}
    )
    named: set[str] = set()
    years = sorted({m.year for m in months})
    elsewhere = {str(y): {k: str(v) for k, v in src.elsewhere(y).items()} for y in years}
    for m in months:
        named |= set(src.month(m).summed())
    for y in years:
        named |= set(src.elsewhere(y))
    by_id = src.tree.by_id
    named = {k for k in named if k in by_id}
    named |= {by_id[k].parentId for k in named if by_id[k].parentId in by_id}
    projections = {}
    for ln in src.lines:
        if ln.projectionId and ln.projectionId in readable:
            got = src.contribution(ln.projectionId)
            if got is not None:
                projections[ln.projectionId] = [got[0], str(got[1])]
    return {
        "accounts": [
            {"id": a.id, "name": a.name, "type": a.type}
            for a in sorted(built.values(), key=sort_key(Account))
        ],
        "categories": [
            {
                "id": c.id,
                "parentId": c.parentId,
                "name": c.name,
                "kind": c.kind,
                "builtIn": c.builtIn,
            }
            for c in by_id.values()
            if c.id in named
        ],
        "elsewhere": elsewhere,
        "projections": projections,
        "users": users,
    }


def months_of(src: Basis, today: dt.date) -> list[dt.date]:
    """The months a budget's totals cross for, every month it has figures for: from the first
    transaction of an account it counts, its first line, move or start, and the year before
    this month at the latest, to this month (S11.3.1.2)."""
    from . import month_of

    this = month_of(today)
    starts = [add_months(this, -11)]
    first = src.first_day() if isinstance(src, Source) else None
    if first is not None:
        starts.append(month_of(first))
    starts += [ln.fromMonth for ln in src.lines]
    starts += [mv.month for mv in src.moves]
    if src.budget.method == "envelope" and src.budget.startMonth:
        starts.append(src.budget.startMonth)
    m, out = min(starts), []
    while m <= this:
        out.append(m)
        m = add_months(m, 1)
    return out


def typed(table: str, body: dict) -> SimpleNamespace:
    """A row a link brought, each column its own type again: a day a date, money a Decimal,
    a yes or no a bool."""
    from sqlalchemy import Boolean

    from ..store.tables import metadata
    from ..store.types import Cents, Day, Dec, UtcTimestamp

    out = {}
    for c in metadata.tables[table].c:
        v = body.get(c.name)
        if v is not None:
            if isinstance(c.type, Day):
                v = dt.date.fromisoformat(v)
            elif isinstance(c.type, Cents | Dec):
                v = Decimal(str(v))
            elif isinstance(c.type, UtcTimestamp):
                v = dt.datetime.fromisoformat(v)
            elif isinstance(c.type, Boolean):
                v = bool(v)
        out[c.name] = v
    return SimpleNamespace(**out)


def _by(table: str):
    """A key ordering rows a link brought as their table's default sorting orders them here."""
    from ..store.sortings import sort_key
    from ..store.tables import metadata

    return sort_key(metadata.tables[table], of=lambda x: SimpleNamespace(_mapping=vars(x)))


@dataclass
class Copy(Basis):
    """A budget as a linked copy holds it (S11.3.1.2): its own rows, and the totals and the
    rest its source worked out for the viewer."""

    budget: object
    tree: Tree
    lines: list
    moves: list
    months: dict[dt.date, MonthTotals]
    years: dict[int, dict[str, Decimal]] = field(default_factory=dict)
    projections: dict[str, tuple[str, Decimal]] = field(default_factory=dict)
    # The accounts the budget is built from, by id: their names (S10.3.4).
    accounts: dict[str, str] = field(default_factory=dict)
    # Who made its moves, by id: their names.
    users: dict[str, str] = field(default_factory=dict)

    @classmethod
    def of(
        cls,
        rows: dict[str, list[dict]],
        totals: dict[str, dict],
        transactions: dict[str, dict] | None = None,
    ) -> Copy:
        """From the item's rows by table and its totals by key; `transactions`, the rows the
        copy holds of those its totals list to sort, by id (`listed_transactions`)."""
        budget = typed("Budget", rows["Budget"][0])
        plan = totals.get("plan") or {}
        cats = {r["id"]: r for r in rows.get("Category", []) if not r.get("deleted")}
        for c in plan.get("categories") or []:
            cats.setdefault(c["id"], c)
        by_id = {
            c.id: c
            for c in sorted(
                (
                    SimpleNamespace(
                        id=r["id"],
                        parentId=r.get("parentId"),
                        name=r["name"],
                        kind=r["kind"],
                        builtIn=r.get("builtIn"),
                    )
                    for r in cats.values()
                ),
                key=_by("Category"),
            )
        }
        skip = frozenset(
            r["transactionId"] for r in rows.get("BudgetLeaveOuts", []) if not r.get("deleted")
        )
        live = [typed("BudgetLine", r) for r in rows.get("BudgetLine", [])]
        moves = [typed("BudgetMove", r) for r in rows.get("BudgetMove", [])]
        months = {}
        for k, v in totals.items():
            if k.startswith("month:"):
                mt = arrived(v, transactions)
                months[mt.month] = mt
        return cls(
            budget=budget,
            tree=Tree(by_id, skip, frozenset()),
            lines=sorted((x for x in live if not x.deleted), key=_by("BudgetLine")),
            moves=sorted((x for x in moves if not x.deleted), key=_by("BudgetMove")),
            months=months,
            years={
                int(y): {k: Decimal(v) for k, v in got.items()}
                for y, got in (plan.get("elsewhere") or {}).items()
            },
            projections={
                k: (name, Decimal(monthly))
                for k, (name, monthly) in (plan.get("projections") or {}).items()
            },
            accounts={a["id"]: a["name"] for a in plan.get("accounts") or []},
            users=dict(plan.get("users") or {}),
        )

    def month(self, month: dt.date) -> MonthTotals:
        return self.months.get(month) or MonthTotals(month, ())

    def elsewhere(self, year: int) -> dict[str, Decimal]:
        return dict(self.years.get(year, {}))

    def contribution(self, projection_id: str) -> tuple[str, Decimal] | None:
        return self.projections.get(projection_id)
