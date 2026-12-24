"""Budgets (requirements S7.1–S7.4): per category, the planned amount, the actual from
categorised transactions in the budget's accounts, and what remains, with the unspent or
overspent remainder rolled over to the next period where the plan says so.

A plan line holds from its month on; a change to the plan starts a new line in the month it is
made, so past months keep the plan they had. A line marked out takes a category out of the
plan; any amount, 0 included, keeps it in.
Monthly lines compare with the month; yearly ones with the year to date.

Amounts follow the transactions' signs: spending is shown as a positive amount spent, income
as received, savings as saved; a refund lowers its category's spending in the month it lands.
A transaction with splits counts through its splits. Transfer categories never count, nor do
matched transfers between two of the budget's accounts (S1.7). A matched transfer between one
of them and an account the budget doesn't count is money leaving or entering it, counted by
its category, or listed to sort when it has none (S7.3.2); a loan payment counts at the bank as
its loan says, split by the schedule or whole (S1.9.7, S7.3.3). Imports bring posted
transactions only, so nothing pending is counted.
"""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from ..store.entities.accounts import Account, Category, Split, Transaction
from ..store.entities.budgets import Budget, BudgetAccount, BudgetLine
from ..store.sortings import ordered

ZERO = Decimal(0)
WARN_AT = Decimal("0.9")


def month_of(day: dt.date) -> dt.date:
    return day.replace(day=1)


def add_months(month: dt.date, n: int) -> dt.date:
    y, m = divmod(month.month - 1 + n, 12)
    return dt.date(month.year + y, m + 1, 1)


def month_end(month: dt.date) -> dt.date:
    return add_months(month, 1) - dt.timedelta(days=1)


@dataclass(frozen=True)
class Span:
    """An account counted from its first month to its last, either open-ended."""

    accountId: str
    first: dt.date | None
    last: dt.date | None

    def holds(self, month: dt.date) -> bool:
        return (self.first is None or self.first <= month) and (
            self.last is None or month <= self.last
        )


@dataclass(frozen=True)
class Members:
    """The accounts a budget counts, month by month, for one viewer (S7.1.7, R3.10): a past
    month keeps the accounts it had, a closed account counts up to the month it closed, and a
    deleted one, a correction, counts in none."""

    spans: tuple[Span, ...]

    def at(self, month: dt.date) -> list[str]:
        return list(dict.fromkeys(x.accountId for x in self.spans if x.holds(month)))

    def ever(self) -> list[str]:
        return list(dict.fromkeys(x.accountId for x in self.spans))

    def counts(self, account_id: str, day: dt.date) -> bool:
        m = month_of(day)
        return any(x.accountId == account_id and x.holds(m) for x in self.spans)


def members(s: Session, budget: Budget, viewer: str | None = None) -> Members:
    """The budget's accounts by month, less any loan: a loan's payments are counted at the
    bank. Only while the owner can still see one: a share taken back ends it on the next
    request (R3.4), and it counts again if shared again. For a receiver (`viewer`), the owner's
    own accounts, and one shared with the owner only if it is shared with them too, so a
    budget never passes on an account someone else shared (S7.1.1)."""
    from .. import access
    from ..loans import TYPES

    rows = s.execute(
        ordered(
            select(BudgetAccount, Account)
            .join(Account, BudgetAccount.accountId == Account.id)
            .where(
                BudgetAccount.budgetId == budget.id,
                BudgetAccount.deleted == false(),
                Account.deleted == false(),
                Account.type.not_in(TYPES),
            ),
            "default",
        )
    ).all()
    others = [a.id for _, a in rows if a.ownerId != budget.ownerId]
    if others:
        held = {a.id for a, _ in access.accounts(s, budget.ownerId, Account.id.in_(others))}
        rows = [(m, a) for m, a in rows if a.ownerId == budget.ownerId or a.id in held]
    if viewer is not None and viewer != budget.ownerId:
        ids = [a.id for _, a in rows]
        theirs = {a.id for a, _ in access.accounts(s, viewer, Account.id.in_(ids))}
        rows = [(m, a) for m, a in rows if a.ownerId == budget.ownerId or a.id in theirs]
    spans = []
    for m, a in rows:
        last = m.untilMonth
        if a.closedOn is not None:
            closed = month_of(a.closedOn)
            last = closed if last is None else min(last, closed)
        spans.append(Span(a.id, m.fromMonth, last))
    return Members(tuple(spans))


def named(s: Session, budget: Budget) -> dict[str, Account]:
    """The accounts a budget is built from, which it names, with their kinds and ids, to everyone
    it is shared with, shared with them or not (S10.3.4): the owner's own that its rows name,
    the accounts it counts, what pays or feeds one, where a reserve is held and a card a move
    pays. None of their transactions comes with them. Read as the server (`s`). Another's account
    shared with the owner is named only to one it is shared with too, as any account is (R3.4)."""
    from ..store.entities.budgets import BudgetMove

    live = BudgetAccount.budgetId == budget.id, BudgetAccount.deleted == false()
    wanted: set[str | None] = set()
    for col in (BudgetAccount.accountId, BudgetAccount.paidFromId, BudgetAccount.movedFromId):
        wanted |= set(s.scalars(select(col).where(*live)))
    wanted |= {ln.heldInId for ln in lines(s, budget)}
    wanted |= set(
        s.scalars(
            select(BudgetMove.cardId).where(
                BudgetMove.budgetId == budget.id, BudgetMove.deleted == false()
            )
        )
    )
    wanted.discard(None)
    if not wanted:
        return {}
    return {
        a.id: a
        for a in s.scalars(
            select(Account).where(
                Account.id.in_(wanted),
                Account.ownerId == budget.ownerId,
                Account.deleted == false(),
            )
        )
    }


def account_ids(s: Session, budget: Budget, viewer: str | None, month: dt.date) -> list[str]:
    """The accounts the budget counts in a month, for a viewer."""
    return members(s, budget, viewer).at(month_of(month))


def active_id(s: Session, user_id: str) -> str | None:
    """The budget a user follows (S7.12), if they can still see it."""
    from .. import access
    from ..store.entities.users import User

    u = s.get(User, user_id)
    if u is None or not u.activeBudgetId:
        return None
    b = s.get(Budget, u.activeBudgetId)
    if b is None or b.deleted:
        return None
    try:
        access.budget(s, user_id, b.id)
    except Exception:  # no longer shared with them
        return None
    return b.id


@dataclass
class Tree:
    """The categories, each with its parent and kind; and, while one budget's figures are
    worked out, the transactions it leaves out (S7.3.5) and the loans its viewer can see: a
    payment to another counts whole, so its split never shows (S7.3.2). None: every loan."""

    by_id: dict[str, Category]
    skip: frozenset[str] = frozenset()
    loans: frozenset[str] | None = None

    def key(self, builtin: str) -> str | None:
        """A shipped category's id, by its key."""
        return next((c.id for c in self.by_id.values() if c.builtIn == builtin), None)

    def top(self, cat_id: str) -> Category:
        c = self.by_id[cat_id]
        return self.by_id[c.parentId] if c.parentId and c.parentId in self.by_id else c

    def label(self, cat_id: str) -> str:
        c = self.by_id[cat_id]
        if c.parentId and c.parentId in self.by_id:
            return f"{self.by_id[c.parentId].name} › {c.name}"
        return c.name


def tree(s: Session, budget: Budget | None = None, viewer: str | None = None) -> Tree:
    """The categories; for a budget, with the transactions it leaves out and the loans its
    viewer (else its owner) can see."""
    from .. import access
    from ..store.entities.budgets import BudgetLeaveOut

    skip, loans = frozenset(), None
    if budget is not None:
        skip = frozenset(
            s.scalars(
                select(BudgetLeaveOut.transactionId).where(
                    BudgetLeaveOut.budgetId == budget.id, BudgetLeaveOut.deleted == false()
                )
            )
        )
        who = viewer or budget.ownerId
        loans = frozenset(a.id for a, _ in access.accounts(s, who, Account.type.in_(_loan_types())))
    return Tree(
        {
            c.id: c
            for c in s.scalars(
                ordered(select(Category).where(Category.deleted == false()), "default")
            )
        },
        skip,
        loans,
    )


@dataclass
class Moved:
    """A matched transfer between one of the budget's accounts and one it doesn't count, with
    no category to count it by: listed to sort (S7.3.2)."""

    transactionId: str
    date: dt.date
    accountId: str
    otherAccountId: str
    amount: Decimal  # − left the budget, + entered it
    payee: str | None
    otherDeleted: bool = False  # the other account was deleted since


# A loan payment's parts, by the loan's field naming the category each counts in when split
# (S1.9.7.1).
LOAN_PARTS = {
    "interest": "interestCategoryId",
    "escrowTax": "escrowCategoryId",
    "escrowInsurance": "escrowCategoryId",
    "pmi": "pmiCategoryId",
    "fees": "feesCategoryId",
    "principal": "principalCategoryId",
}


def amounts(
    s: Session,
    accounts: list[str],
    start: dt.date,
    end: dt.date,
    moved: list[Moved] | None = None,
    *,
    tr: Tree,
    inside: set[str] | None = None,
    first: dict[str, dt.date] | None = None,
    by_txn: dict[str, dict[str, Decimal]] | None = None,
) -> dict[str, Decimal]:
    """The signed total per category over the accounts, between two dates inclusive. Transfers
    that leave or enter the accounts with no category to count them by go to `moved`.
    `inside`: every account the budget counts then, when `accounts` are only some of them (an
    envelope budget's cards, each on its own): a transfer to another moves no money (S7.3.2).
    `tr`: the budget's tree, with what it leaves out and the loans its viewer sees. `first`,
    when given, takes the first day each category was counted on (a card's first charge to it,
    S7.13.2). `by_txn`, when given, takes what each transaction put in each category."""
    if not accounts:
        return {}
    inside = set(accounts) | (inside or set())
    out = _Totals(first, by_txn)
    _count(s, _read(s, accounts, start, end), tr, lambda t: (out, moved, inside))
    return dict(out)


@dataclass
class Counted:
    """One part's amounts (`amounts_by`): the signed total per category, the first day each
    was counted on, and the transfers to sort."""

    totals: dict[str, Decimal] = field(default_factory=dict)
    first: dict[str, dt.date] = field(default_factory=dict)
    moved: list[Moved] = field(default_factory=list)


def amounts_by(
    s: Session, accounts: list[str], start: dt.date, end: dt.date, part, *, tr: Tree
) -> dict:
    """`amounts` in parts, the accounts' transactions between two dates read once: `part(t)`
    names a transaction's part and every account the budget counts with it then (`inside`,
    S7.3.2), or gives None to pass it by. A part has what `amounts` gives for its transactions
    alone."""
    parts: dict = {}

    def place(t):
        got = part(t)
        if got is None:
            return None
        k, inside = got
        if k not in parts:
            c = Counted()
            parts[k] = (c, _Totals(c.first))
        c, out = parts[k]
        return out, c.moved, inside

    _count(s, _read(s, accounts, start, end), tr, place)
    for c, out in parts.values():
        c.totals = dict(out)
    return {k: c for k, (c, _) in parts.items()}


def _read(s: Session, accounts: list[str], start: dt.date, end: dt.date) -> list[Transaction]:
    return s.scalars(
        ordered(
            select(Transaction).where(
                Transaction.accountId.in_(accounts),
                Transaction.deleted == false(),
                Transaction.date >= start,
                Transaction.date <= end,
            ),
            "oldest first",
        )
    ).all()


def _count(s: Session, txns: list[Transaction], tr: Tree, place) -> None:
    """Each transaction counted into the totals `place(t)` gives it with the transfers to sort
    and every account counted with it (`inside`), or passed by when it gives None."""
    placed = [(t, at) for t in txns if (at := place(t)) is not None]
    txns = [t for t, _ in placed]
    others = other_halves(s, [t.transferId for t in txns if t.transferId])
    ids = [t.id for t in txns]
    splits: dict[str, list[Split]] = defaultdict(list)
    for chunk in range(0, len(ids), 500):
        for sp in s.scalars(
            ordered(
                select(Split).where(
                    Split.transactionId.in_(ids[chunk : chunk + 500]), Split.deleted == false()
                ),
                "default",
            )
        ):
            splits[sp.transactionId].append(sp)
    from .. import reimbursements

    # Spending awaited or paid back isn't counted, nor the part of a deposit that paid it (S2.9).
    paying = reimbursements.paired_out(s, ids)
    loans_seen: dict[str, dict] = {}
    for t, (out, moved, inside) in placed:
        out.day, out.txn = t.date, t.id
        if t.id in tr.skip:
            continue  # left out of this budget (S7.3.5)
        other = others.get(t.transferId)
        if other is not None and other.accountId in inside:
            continue  # between two of the budget's accounts: no money moved in or out
        if other is not None and not t.amount:
            continue  # a transfer of nothing moves no money: never a payment, nor to sort
        # Only money out to a loan is a payment (S7.3.3); a draw or an escrow refund in from
        # one is money entering the budget (S7.3.2).
        if other is not None and other.type in _loan_types() and not other.deleted and t.amount < 0:
            seen = tr.loans is None or other.accountId in tr.loans
            loan_account = s.get(Account, other.accountId) if seen else None
            if loan_account is not None:
                _count_loan_payment(s, tr, out, t, (other, loan_account), loans_seen)
                continue
            # A loan the viewer can't see counts whole, so its split never shows (S7.1.1).
            cat = t.categoryId if t.categoryId and _counts(tr, t.categoryId) else tr.key("loans")
            if cat:
                out[cat] += t.amount
                continue
        parts = splits.get(t.id)
        counted = False
        if parts:
            for sp in parts:
                if sp.categoryId and _counts(tr, sp.categoryId):
                    out[sp.categoryId] += _counted(sp.amount, sp.reimbursable)
                    counted = True
        elif t.categoryId and _counts(tr, t.categoryId):
            out[t.categoryId] += _counted(t.amount, t.reimbursable) - paying.get(t.id, ZERO)
            counted = True
        if other is not None and not counted and other.type == "cash" and tr.key("cash"):
            # Cash taken out to a cash account the budget doesn't count is spent (S7.3.2).
            out[tr.key("cash")] += t.amount
            counted = True
        if other is not None and not counted and moved is not None:
            moved.append(
                Moved(t.id, t.date, t.accountId, other.accountId, t.amount, t.payee, other.deleted)
            )


class _Totals(defaultdict):
    """Totals per category, from nothing; with `first` given, it takes the first day each was
    counted on: the day of the transaction being counted when it is set (`day`); with `by_txn`
    given, what that transaction (`txn`) put in each category."""

    def __init__(
        self, first: dict[str, dt.date] | None, by_txn: dict[str, dict[str, Decimal]] | None = None
    ) -> None:
        super().__init__(lambda: ZERO)
        self.first, self.by_txn = first, by_txn
        self.day: dt.date | None = None
        self.txn: str | None = None

    def __setitem__(self, key, value) -> None:
        if self.by_txn is not None and self.txn is not None:
            mine = self.by_txn.setdefault(self.txn, {})
            mine[key] = mine.get(key, ZERO) + value - self.get(key, ZERO)
        super().__setitem__(key, value)
        day, first = self.day, self.first
        if first is not None and day is not None and (key not in first or day < first[key]):
            first[key] = day


def _counted(amount: Decimal, reimbursable: Decimal | None) -> Decimal:
    """Spending less what is to be paid back of it."""
    if reimbursable and amount < 0:
        return amount + min(reimbursable, -amount)
    return amount


def _counts(tr: Tree, cat_id: str) -> bool:
    c = tr.by_id.get(cat_id)
    return c is not None and c.kind != "transfer"


def _loan_types() -> tuple[str, ...]:
    from ..loans import TYPES

    return TYPES


@dataclass(frozen=True)
class OtherHalf:
    """A matched transfer's other half: which account it is in, whatever the viewer can see,
    and whether that account was deleted since (R3.10)."""

    id: str
    accountId: str
    type: str
    deleted: bool


def other_halves(s: Session, transfer_ids: list[str]) -> dict[str, OtherHalf]:
    """Each matched transfer's other half, by its id. Read as the server, as columns only: the
    figures need to know whether the money stayed in the budget's accounts, deleted or hidden
    from the viewer or not, and the viewer is shown nothing of that account but this (S7.1.1).
    A half deleted on its own is no half: the transfer is money in or out."""
    from ..store.scoping import unscoped

    out: dict[str, OtherHalf] = {}
    for chunk in range(0, len(transfer_ids), 500):
        stmt = (
            select(Transaction.id, Transaction.accountId, Account.type, Account.deletedAt)
            .join(Account, Account.id == Transaction.accountId)
            .where(
                Transaction.id.in_(transfer_ids[chunk : chunk + 500]),
                Transaction.deletedAt.is_(None),
            )
        )
        for tid, aid, kind, gone in s.execute(unscoped(stmt, "a budget's transfers")):
            out[tid] = OtherHalf(tid, aid, kind, gone is not None)
    return out


def _count_loan_payment(s, tr, out, t, other, loans_seen) -> None:
    """A payment to a loan, as the loan says: split by the schedule, each part in the category
    the loan names for it, or whole in the one it names (S1.9.7). `t` is the bank's half,
    `other` the loan's."""
    from .. import loans

    o, loan_account = other
    if loan_account.id not in loans_seen:
        row = loans.loan_of(s, loan_account)
        payments = {
            p.transactionId: p for p in loans.history(s, loan_account)[0] if p.transactionId
        }
        loans_seen[loan_account.id] = {"row": row, "payments": payments}
    seen = loans_seen[loan_account.id]
    row = seen["row"]
    if row is not None and row.budgetCounting == "whole":
        # Whole names its category: a blank is refused at the save (R3.11).
        out[row.budgetCategoryId] += t.amount
        return
    # Every payment of the loan's is in its history, its parts adding up to it: a payment past
    # the balance puts the excess in its fees (S1.9.3).
    p = seen["payments"][o.id]
    for part, named in LOAN_PARTS.items():
        amount = getattr(p, part)
        # A loan with no terms yet names none: its parts count in the shipped ones.
        cat = getattr(row, named) if row is not None else tr.key(loans.BUDGET_PARTS[named])
        if amount and cat:
            out[cat] -= amount


def uncategorised(
    s: Session,
    accounts: list[str],
    start: dt.date,
    end: dt.date,
    skip: frozenset[str] = frozenset(),
) -> dict[tuple[str, dt.date], int]:
    """The transactions in the accounts between two dates that still need a category, less
    those the budget leaves out (`skip`, S7.3.5), counted by account and month."""
    from ..categories import needs_category

    if not accounts:
        return {}
    rows = s.execute(
        ordered(
            select(Transaction.accountId, Transaction.date, Transaction.id).where(
                Transaction.accountId.in_(accounts),
                Transaction.deleted == false(),
                Transaction.date >= start,
                Transaction.date <= end,
                needs_category(),
            ),
            "oldest first",
            model=Transaction,
        )
    )
    out: dict[tuple[str, dt.date], int] = defaultdict(int)
    for account_id, day, txn_id in rows:
        if txn_id not in skip:
            out[(account_id, month_of(day))] += 1
    return dict(out)


def lines(s: Session, budget: Budget) -> list[BudgetLine]:
    return list(
        s.scalars(
            ordered(
                select(BudgetLine).where(
                    BudgetLine.budgetId == budget.id, BudgetLine.deleted == false()
                ),
                "default",
            )
        )
    )


def in_force(all_lines: list[BudgetLine], month: dt.date) -> dict[str, BudgetLine]:
    """Per category, the line that holds in a month: none once a line takes it out of the plan
    (S7.1.2). A line of 0 is in the plan and puts nothing in."""
    found: dict[str, BudgetLine] = {}
    for ln in all_lines:
        if ln.fromMonth <= month:
            found[ln.categoryId] = ln
    return {k: v for k, v in found.items() if not v.out}


@dataclass
class Row:
    """A line's month, the same parts for every kind of line (S7.3.11): what it carried in, put
    in and was moved, spent, and what remains, always remaining = carried + putIn + moved −
    actual; `planned` is what was available, carried + putIn + moved."""

    categoryId: str
    label: str
    kind: str
    cadence: str
    rollover: bool
    planned: Decimal  # available: carried + putIn + moved
    carried: Decimal  # what came in from the month before
    actual: Decimal  # spent, or received for income
    remaining: Decimal
    state: str  # under, near (90% or more), over
    fromPlan: str | None = None  # gifts or giving: planned by those plans (S7.3.6)
    overspend: str = "carry"
    projectionId: str | None = None
    projection: tuple[str, Decimal] | None = None  # an active projection's name and monthly
    moved: Decimal = ZERO  # moves in, less moves out, this month (S7.11)
    target: Decimal | None = None  # a reserve's (S7.10)
    heldInId: str | None = None
    balance: Decimal | None = None  # a reserve's, at the month's end
    putIn: Decimal = ZERO  # this month's own: its plan, what was assigned, a reserve's deposit
    # An envelope's spending on a card beyond what it held: owed on the card, not backed, and
    # never out of the envelope (S7.13.2); its row's spending and this are the category's.
    unbacked: Decimal = ZERO


@dataclass
class Month:
    month: dt.date
    rows: list[Row]
    unplanned: list[tuple[str, str, Decimal]]  # (categoryId, label, spent) not in the plan
    income: Decimal
    expectedIncome: Decimal
    spent: Decimal
    saved: Decimal
    moved: list[Moved]
    # The Spent card's (S7.3.12): what the monthly spending lines had available, reserves
    # included, and what they leave less the spending outside the plan and the envelopes' card
    # spending they didn't hold; spending against yearly lines is compared with their year, so
    # it is apart.
    available: Decimal
    left: Decimal
    yearlySpent: Decimal
    uncategorised: int
    daysLeft: int
    unbacked: Decimal = ZERO  # the envelopes' card spending beyond what they held (S7.13.2)
    toBudget: Decimal | None = None  # an envelope budget's (S7.13)
    assigned: Decimal | None = None  # by its plan this month
    assignedByMoves: Decimal | None = None  # from To Budget by moves
    cards: list = field(default_factory=list)  # its cards' payment lines


def line_of(tree_: Tree, planned: set[str] | dict, cat_id: str) -> str | None:
    """The line a category's money counts against (S7.1.2): its own, else its parent's, else
    none (not in the plan). Every transaction counts against one line at most, so no spending
    is counted twice, in either method."""
    if cat_id in planned:
        return cat_id
    c = tree_.by_id.get(cat_id)
    if c is not None and c.parentId and c.parentId in planned:
        return c.parentId
    return None


def _actual(
    tree_: Tree, totals: dict[str, Decimal], cat_id: str, planned: set[str] | dict
) -> Decimal:
    """What a line is compared with: the money of the categories that count against it
    (`line_of`), spending and saving as positive."""
    c = tree_.by_id[cat_id]
    raw = sum((v for k, v in totals.items() if line_of(tree_, planned, k) == cat_id), ZERO)
    return -raw if c.kind in ("expense", "savings") else raw


def _state(planned: Decimal, actual: Decimal) -> str:
    if planned <= 0:
        return "over" if actual > 0 else "under"
    if actual > planned:
        return "over"
    return "near" if actual >= planned * WARN_AT else "under"


def month_view(
    s: Session, budget: Budget, month: dt.date, today: dt.date, viewer: str | None = None
) -> Month:
    """A month's figures, kept once worked out until what they come from changes (S7.3.10).
    Worked out as the server reads them, the viewer choosing only which accounts count
    (`members`, S7.1.1), so what is kept under the viewer is the same whoever's session asks."""
    from ..store import scoping
    from . import cache

    if scoping.user_of(s) is not None:
        raise scoping.Unscoped("a budget's figures are worked out as the server reads them")
    return cache.month(
        s, (budget.id, month, today, viewer), lambda: _month_view(s, budget, month, today, viewer)
    )


def _month_view(
    s: Session, budget: Budget, month: dt.date, today: dt.date, viewer: str | None = None
) -> Month:
    from .totals import Source

    return figures(Source(s, budget, viewer), month, today)


def figures(basis, month: dt.date, today: dt.date) -> Month:
    """A month's figures from its budget's rows and monthly totals (`totals.Basis`), the second
    step of S7.3.10, the same at the source and in a linked copy (S11.3.1.2)."""
    from . import reserves

    budget, tr, every, move_rows = basis.budget, basis.tree, basis.lines, basis.moves
    now = in_force(every, month)
    moved_by = reserves.net_moves(move_rows)
    env = None
    # An envelope budget has no To Budget before the month it starts in (S7.13.1).
    if budget.method == "envelope" and month >= budget.startMonth:
        from . import envelope

        env = envelope.month(basis, month)
    this = basis.month(month)
    totals = this.summed()
    moved = this.moved()
    year_start = month.replace(month=1)
    ytd = _summed(basis.monthly(year_start, month))
    rows: list[Row] = []
    # Gifts and Giving are planned by the owner's gift and giving plans, a year at a time.
    elsewhere = {
        k: v for k, v in basis.elsewhere(month.year).items() if k not in now and k in tr.by_id
    }
    # The lines that hold this month, each category's money counted against one (S7.1.2).
    lines_now = set(now) | set(elsewhere)
    for cat_id, ln in now.items():
        if cat_id not in tr.by_id:
            continue
        kind = tr.by_id[cat_id].kind
        mv = moved_by.get((month, cat_id), ZERO)
        e = env.envelopes.get(cat_id) if env else None
        if e is not None:
            available = e.start + e.assigned + e.moved
            rows.append(
                Row(
                    categoryId=cat_id,
                    label=tr.label(cat_id),
                    kind=kind,
                    cadence=ln.cadence,
                    rollover=True,
                    planned=available,
                    carried=e.start,
                    actual=e.spent,
                    remaining=e.balance,
                    state=_state(available, e.spent)
                    if ln.target is None or e.balance < ln.target
                    else "funded",
                    overspend=ln.overspend,
                    moved=e.moved,
                    target=ln.target,
                    heldInId=ln.heldInId,
                    balance=e.balance if ln.target is not None else None,
                    putIn=e.assigned,
                    unbacked=e.unbacked,
                    projectionId=ln.projectionId,
                    projection=basis.contribution(ln.projectionId) if ln.projectionId else None,
                )
            )
            continue
        if ln.target is not None and ln.cadence == "month":
            r = reserves.reserve(basis, moved_by, cat_id, month)
            if r is not None:
                rows.append(
                    Row(
                        categoryId=cat_id,
                        label=tr.label(cat_id),
                        kind=kind,
                        cadence="month",
                        rollover=True,
                        planned=r.start + r.putIn + mv,
                        carried=r.start,
                        actual=r.spent,
                        remaining=r.balance,
                        state="funded" if r.funded else "over" if r.balance < 0 else "under",
                        moved=mv,
                        target=r.target,
                        heldInId=r.heldInId,
                        balance=r.balance,
                        putIn=r.putIn,
                    )
                )
                continue
        if ln.cadence == "year":
            # Compared with the year to date, its moves the year's so far too.
            mv = sum(
                (v for (m, k), v in moved_by.items() if k == cat_id and year_start <= m <= month),
                ZERO,
            )
            planned, carried = ln.amount + mv, ZERO
            actual = _actual(tr, ytd, cat_id, lines_now)
        else:
            carried = _carry(basis, cat_id, month, moved_by) if ln.rollover else ZERO
            planned = ln.amount + carried + mv
            actual = _actual(tr, totals, cat_id, lines_now)
        rows.append(
            Row(
                categoryId=cat_id,
                label=tr.label(cat_id),
                kind=kind,
                cadence=ln.cadence,
                rollover=ln.rollover,
                planned=planned,
                carried=carried,
                actual=actual,
                remaining=planned - actual,
                state=_state(planned, actual) if kind == "expense" else "under",
                overspend=ln.overspend,
                moved=mv,
                putIn=ln.amount,
                projectionId=ln.projectionId,
                projection=basis.contribution(ln.projectionId) if ln.projectionId else None,
            )
        )
    for cat_id, amount in elsewhere.items():
        e = env.envelopes.get(cat_id) if env else None
        if e is not None:  # an envelope, assigned a twelfth of the year a month (S7.13.1)
            available = e.start + e.assigned + e.moved
            rows.append(
                Row(
                    categoryId=cat_id,
                    label=tr.label(cat_id),
                    kind=tr.by_id[cat_id].kind,
                    cadence="year",
                    rollover=True,
                    planned=available,
                    carried=e.start,
                    actual=e.spent,
                    remaining=e.balance,
                    state=_state(available, e.spent),
                    fromPlan=tr.by_id[cat_id].builtIn,
                    moved=e.moved,
                    putIn=e.assigned,
                    unbacked=e.unbacked,
                )
            )
            continue
        actual = _actual(tr, ytd, cat_id, lines_now)
        rows.append(
            Row(
                categoryId=cat_id,
                label=tr.label(cat_id),
                kind=tr.by_id[cat_id].kind,
                cadence="year",
                rollover=False,
                planned=amount,
                carried=ZERO,
                actual=actual,
                remaining=amount - actual,
                state=_state(amount, actual),
                fromPlan=tr.by_id[cat_id].builtIn,
                putIn=amount,
            )
        )
    rows.sort(key=lambda r: (r.kind != "income", r.label))
    # Spending counted against no line: no plan of its own, nor under a planned parent.
    unplanned: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for cid, amt in totals.items():
        c = tr.by_id.get(cid)
        if c is None or c.kind != "expense" or line_of(tr, lines_now, cid) is not None:
            continue
        unplanned[cid] -= amt
    income = sum((amt for cid, amt in totals.items() if _kind(tr, cid) == "income"), ZERO)
    spent = -sum((amt for cid, amt in totals.items() if _kind(tr, cid) == "expense"), ZERO)
    saved = -sum((amt for cid, amt in totals.items() if _kind(tr, cid) == "savings"), ZERO)
    end = month_end(month)
    monthly = [r for r in rows if r.kind == "expense" and r.cadence == "month"]
    unplanned_rows = sorted(
        ((cid, tr.label(cid), amt) for cid, amt in unplanned.items() if amt != 0),
        key=lambda x: -x[2],
    )
    unbacked = sum((r.unbacked for r in monthly), ZERO)
    return Month(
        month=month,
        rows=rows,
        unplanned=unplanned_rows,
        income=income,
        expectedIncome=sum((r.planned for r in rows if r.kind == "income"), ZERO),
        spent=spent,
        saved=saved,
        moved=sorted(moved, key=lambda x: (x.date, x.transactionId)),
        available=sum((r.planned for r in monthly), ZERO),
        left=sum((r.remaining for r in monthly), ZERO)
        - sum((x[2] for x in unplanned_rows), ZERO)
        - unbacked,
        unbacked=unbacked,
        yearlySpent=sum(
            (
                _actual(tr, totals, r.categoryId, lines_now)
                for r in rows
                if r.kind == "expense" and r.cadence == "year"
            ),
            ZERO,
        ),
        uncategorised=this.uncategorised(),
        toBudget=env.toBudget if env else None,
        assigned=env.assigned if env else None,
        assignedByMoves=env.movedIn if env else None,
        cards=env.cards if env else [],
        daysLeft=max(0, (end - today).days + 1) if month <= today <= end else 0,
    )


def _kind(tr: Tree, cat_id: str) -> str | None:
    c = tr.by_id.get(cat_id)
    return c.kind if c else None


def _carry(basis, cat_id: str, month: dt.date, moved: dict | None = None) -> Decimal:
    """What rolls into a month: each earlier month's plan and moves less its actual, carried on
    while the category's plan rolls over."""
    tr, every = basis.tree, basis.lines
    moved = moved or {}
    mine = [ln for ln in every if ln.categoryId == cat_id]
    if not mine:
        return ZERO
    start = mine[0].fromMonth
    if start >= month:
        return ZERO
    totals = basis.monthly(start, add_months(month, -1))
    carry = ZERO
    m = start
    while m < month:
        ln = in_force(mine, m).get(cat_id)
        # A reserve's months are its own (S7.10.1): a line without a target that follows one
        # carries only what came after (S7.10.3).
        if ln is None or not ln.rollover or ln.cadence != "month" or ln.target is not None:
            carry = ZERO
        else:
            carry = (
                ln.amount
                + carry
                + moved.get((m, cat_id), ZERO)
                - _actual(tr, totals.get(m, {}), cat_id, in_force(every, m))
            )
        m = add_months(m, 1)
    return carry


def _summed(by_month: dict[dt.date, dict[str, Decimal]]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for totals in by_month.values():
        for k, v in totals.items():
            out[k] += v
    return dict(out)


# ---------- the other tabs (S7.4) ----------


def cash_flow(s: Session, budget: Budget, month: dt.date, viewer: str | None = None) -> dict:
    from .totals import Source

    return cash_flow_of(Source(s, budget, viewer), month)


def cash_flow_of(basis, month: dt.date) -> dict:
    """Income by category into spending by top-level category, and what was left: the
    month's Sankey. Each is a category, never a name: one named like another is shown by its
    place in the tree (*Income › Interest* beside a top-level *Interest*)."""
    tr = basis.tree
    totals = basis.month(month_of(month)).summed()
    sources: dict[str, Decimal] = {}
    uses: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for cid, amt in totals.items():
        c = tr.by_id.get(cid)
        if c is None:
            continue
        if c.kind == "income":
            sources[cid] = amt
        elif c.kind in ("expense", "savings"):
            uses[tr.top(cid).id] -= amt
    income = sum(sources.values(), ZERO)
    spending = sum(uses.values(), ZERO)
    names = [tr.by_id[k].name for k, v in sources.items() if v > 0]
    flows = [
        (tr.label(k) if names.count(tr.by_id[k].name) > 1 else tr.by_id[k].name, v)
        for k, v in sources.items()
        if v > 0
    ]
    spent = [(tr.by_id[k].name, v) for k, v in uses.items() if v > 0]
    if income > spending:
        spent.append(("Saved", income - spending))
    return {
        "sources": sorted(flows, key=lambda x: -x[1]),
        "uses": sorted(spent, key=lambda x: -x[1]),
        "income": income,
        "spending": spending,
    }


def trends(
    s: Session,
    budget: Budget,
    last_month: dt.date,
    category: str | None,
    months: int,
    viewer: str | None = None,
) -> list[tuple[dt.date, Decimal, Decimal]]:
    from .totals import Source

    return trends_of(Source(s, budget, viewer), last_month, category, months)


def trends_of(
    basis, last_month: dt.date, category: str | None, months: int
) -> list[tuple[dt.date, Decimal, Decimal]]:
    """For each of the last months: planned and actual spending, for one category (with its
    children) or every expense category."""
    tr, every = basis.tree, basis.lines
    out = []
    first = add_months(last_month, -(months - 1))
    totals = basis.monthly(first, last_month)
    for i in range(months):
        m = add_months(first, i)
        plan = in_force(every, m)
        if category:
            ln = plan.get(category)
            planned = ln.amount if ln and ln.cadence == "month" else ZERO
            # The category's own money, and its children's that have no line that month.
            mine = set(plan) | {category}
            actual = _actual(tr, totals[m], category, mine) if category in tr.by_id else ZERO
        else:
            planned = sum(
                (
                    ln.amount
                    for cid, ln in plan.items()
                    if ln.cadence == "month" and _kind(tr, cid) == "expense"
                ),
                ZERO,
            )
            actual = -sum(
                (amt for cid, amt in totals[m].items() if _kind(tr, cid) == "expense"), ZERO
            )
        out.append((m, planned, actual))
    return out
