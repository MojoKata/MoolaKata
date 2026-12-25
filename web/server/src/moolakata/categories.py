"""Categories (requirements S7.2): one two-level tree for the household, the server's, which every
user reads. Who may change what (S7.2.3): anyone adds a category, at either level, and renames
any; its parent, kind and tax tag are its maker's while nothing uses it, else an admin's; a
category nothing uses is deleted by its maker or an admin (a shipped one by an admin); one in
use is merged into another of its kind, by an admin, everything that names it moving to that
one (S7.2.4). The shipped categories the server counts in by their key are never deleted or
merged away, and keep their kind.

`merge_lines` is the plan's part of a merge, a function of two line histories alone."""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass, fields, replace
from decimal import ROUND_HALF_EVEN, Decimal

from sqlalchemy import and_, false, func, or_, select, update
from sqlalchemy.orm import Session

from . import clock, ids
from .loans import BUDGET_PARTS, PARTS
from .store.db import live as live_rows
from .store.entities.accounts import Category, Loan, Rule, Split, Transaction
from .store.entities.budgets import BudgetLine, BudgetMove
from .store.sortings import ordered, sort_key
from .store.tables import accounts as ta
from .store.tables import budgets as tb
from .store.tables import loans as tl
from .taxes.panels import TAG_LABELS

KINDS = ("expense", "income", "savings", "transfer")
TAX_TAGS = tuple(TAG_LABELS)
NAME_MAX = 60
# The shipped categories the server's own code finds by their key: a gift plan's and a giving
# plan's spending, cash spent, a card's fees, a loan payment's parts as budgets count them
# (S1.9.7) and as its transaction is split. Merged away or deleted, what counts in them would
# have nowhere to go; their kind is what those rules assume.
SERVER_KEYS = frozenset(
    {"gifts", "giving", "cash", "fees", "loans", *BUDGET_PARTS.values(), *PARTS.values()}
)
# A loan's fields naming a category its payments count in (S1.9.7).
LOAN_CATEGORIES = ("budgetCategoryId", *BUDGET_PARTS)


def loan_parts(s: Session) -> dict[str, str | None]:
    """The shipped categories a new loan's split parts start in, by the loan's field
    (S1.9.7.1)."""
    keys = set(BUDGET_PARTS.values())
    found = {
        c.builtIn: c.id
        for c in s.scalars(
            ordered(
                select(Category).where(Category.builtIn.in_(keys), Category.deleted == false()),
                "default",
            )
        )
    }
    return {f: found.get(k) for f, k in BUDGET_PARTS.items()}


def server_named(c: Category) -> bool:
    return c.builtIn in SERVER_KEYS


# What the server counts in each of SERVER_KEYS, as a refusal that keeps one says it: the
# reason a person can act on, never "its own rules" (R3.11, S7.2).
COUNTED_IN = {
    "gifts": "a gift plan's spending",
    "giving": "a giving plan's spending",
    "cash": "cash taken out and spent",
    "fees": "a card's fees",
    "loans": "a loan payment",
    "loans.interest": "a loan payment's interest",
    "loans.escrow": "a loan payment's escrow",
    "loans.pmi": "a loan payment's PMI",
    "loans.fees": "a loan payment's fees",
    "loans.principal": "a loan payment's principal",
    "transfer.loan": "a loan payment's principal",
    "housing.property-tax": "a loan payment's escrow for property tax",
    "housing.insurance": "a loan payment's escrow for insurance",
}


def counted_in(c: Category) -> str:
    """What the server counts in a category it keeps (`server_named`)."""
    return COUNTED_IN[c.builtIn]


def paths(cats: Iterable[Category]) -> dict[str, str]:
    """Each category's path, *Parent › Child*."""
    by = {x.id: x for x in cats}
    return {
        x.id: f"{by[x.parentId].name} › {x.name}" if x.parentId in by else x.name
        for x in by.values()
    }


def needs_category():
    """A transaction still to be given a category (S7.3.1): one with neither a category nor
    live splits, or with a live split that has none. A matched transfer and an investment trade
    never need one. The budget's *uncategorized* count and the Transactions screen's filter
    both read this, so the pill's list holds what it counts."""
    live_split = select(Split.transactionId).where(Split.deleted == false())
    return and_(
        Transaction.transferId.is_(None),
        Transaction.instrumentId.is_(None),
        or_(
            and_(Transaction.categoryId.is_(None), ~Transaction.id.in_(live_split)),
            Transaction.id.in_(live_split.where(Split.categoryId.is_(None))),
        ),
    )


def to_categorize(s: Session, account_ids: list[str]) -> int:
    """How many live transactions of these accounts need a category: the Dashboard's line and
    the Transactions entry's badge (S12.2.1, S12.1.1.1), of the accounts the reader may change."""
    if not account_ids:
        return 0
    return s.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(
            Transaction.accountId.in_(account_ids),
            Transaction.deleted == false(),
            needs_category(),
        )
    )


def live(s: Session) -> list[Category]:
    return list(s.scalars(ordered(select(Category).where(Category.deleted == false()), "default")))


def children(s: Session, cat_id: str) -> list[Category]:
    return list(
        s.scalars(
            ordered(
                select(Category).where(Category.parentId == cat_id, Category.deleted == false()),
                "default",
            )
        )
    )


def _rows(what, table):
    """SELECT `what` (a record, or one of its columns) of what still is: not deleted, nor
    deleted with what it belongs to (a transaction's account, a part's transaction, a line's
    budget; schema.md §4.2). A deleted account can't come back on its own, so what it held
    names nothing."""
    return live_rows(what, table)


def used(s: Session, cat_ids: Iterable[str]) -> set[str]:
    """Which of these categories something names: a transaction, a split, a rule, a budget's
    plan line or move, a loan's whole-payment category, or a child. Asked of a session that
    reads as the server (`scoping.as_server`): a use is a use whoever can see it. The same
    uses `uses` lists and counts."""
    want = set(cat_ids)
    if not want:
        return set()
    out: set[str] = set()
    probes = [
        _rows(Transaction.categoryId, ta.Transaction),
        _rows(Split.categoryId, ta.Split),
        _rows(Rule.categoryId, ta.Rule),
        _rows(BudgetLine.categoryId, tb.BudgetLine),
        _rows(BudgetMove.fromCategoryId, tb.BudgetMove),
        _rows(BudgetMove.toCategoryId, tb.BudgetMove),
        *(_rows(getattr(Loan, f), tl.Loan) for f in LOAN_CATEGORIES),
        _rows(Category.parentId, ta.Category),
    ]
    for rows in probes:
        col = rows.selected_columns[0]
        # Only the categories asked about, for speed: what else is found isn't asked.
        found = rows.where(col.in_(want)).distinct()  # pragma: no mutate
        out |= set(s.scalars(found))
    return out


@dataclass(frozen=True)
class Uses:
    """What names a category, as the session reading it sees (S12.2.6): transactions counted
    once whatever their parts, and every other use listed."""

    transactions: int
    rules: list[Rule]
    lines: list[BudgetLine]
    moves: list[BudgetMove]
    loans: list[Loan]
    children: list[Category]

    @property
    def count(self) -> int:
        return self.transactions + sum(
            len(x) for x in (self.rules, self.lines, self.moves, self.loans, self.children)
        )


def uses(s: Session, cat_id: str) -> Uses:
    """A category's uses as `s` sees them: the reader's session lists what they can see, the
    server's counts them all, so the difference is what the reader can't."""
    in_parts = _rows(Split.transactionId, ta.Split).where(Split.categoryId == cat_id)
    named = _rows(Transaction.id, ta.Transaction).where(
        or_(Transaction.categoryId == cat_id, Transaction.id.in_(in_parts))
    )
    # A user's rules come in their list's order by their index (ownerId, position) as it is:
    # the order is said all the same, and no test can tell it from none.
    rules = ordered(_rows(Rule, ta.Rule), "default")  # pragma: no mutate
    return Uses(
        transactions=len(set(s.scalars(named))),  # each once, by its id
        rules=list(
            # A reader's session sees their own rules alone: in their list's order.
            s.scalars(rules.where(Rule.categoryId == cat_id))
        ),
        lines=list(
            s.scalars(
                ordered(
                    _rows(BudgetLine, tb.BudgetLine).where(BudgetLine.categoryId == cat_id),
                    "by budget",
                )
            )
        ),
        moves=list(
            s.scalars(
                ordered(
                    _rows(BudgetMove, tb.BudgetMove).where(
                        or_(BudgetMove.fromCategoryId == cat_id, BudgetMove.toCategoryId == cat_id)
                    ),
                    "by budget",
                )
            )
        ),
        loans=list(
            s.scalars(
                _rows(Loan, tl.Loan).where(
                    or_(*(getattr(Loan, f) == cat_id for f in LOAN_CATEGORIES))
                )
            )
        ),
        children=sorted(children(s, cat_id), key=sort_key(Category)),
    )


# ---------- a merge's plan lines ----------


@dataclass(frozen=True)
class Line:
    """A plan line's terms from its month on (S7.1.2), as `merge_lines` reads and writes them."""

    fromMonth: dt.date
    amount: Decimal
    out: bool = False
    cadence: str = "month"
    rollover: bool = False
    overspend: str = "carry"
    projectionId: str | None = None
    target: Decimal | None = None
    heldInId: str | None = None

    @staticmethod
    def of(x: BudgetLine) -> Line:
        return Line(**{f.name: getattr(x, f.name) for f in fields(Line)})

    def same_terms(self, other: Line) -> bool:
        """Whether two lines plan the same, whatever month each starts."""
        return replace(self, fromMonth=other.fromMonth) == other


CENT = Decimal("0.01")


def per(amount: Decimal, cadence: str, to: str) -> Decimal:
    """An amount planned every `cadence` as one planned every `to`: a year's is a twelfth of it
    a month, to the cent; a month's, twelve times it a year."""
    if cadence == to:
        return amount
    if cadence == "year":
        return (amount / 12).quantize(CENT, rounding=ROUND_HALF_EVEN)  # pragma: no mutate
    return amount * 12


def _in_force(lines: list[Line], month: dt.date) -> Line | None:
    found = None
    for x in lines:
        if x.fromMonth <= month:
            found = x
    return found


def _both(t: Line, s: Line, month: dt.date) -> Line:
    """Both categories planned in a month: one line with both amounts, on the target's terms;
    what the target's line leaves unset the source's gives, so a reserve or a carry the source
    built goes on (S7.2.4)."""
    if t.target is not None and s.target is not None:
        target = t.target + s.target
    else:
        target = t.target if t.target is not None else s.target
    return Line(
        fromMonth=month,
        amount=t.amount + per(s.amount, s.cadence, t.cadence),
        cadence=t.cadence,
        rollover=t.rollover or s.rollover,
        overspend=t.overspend,
        projectionId=t.projectionId or s.projectionId,
        target=target,
        heldInId=t.heldInId or s.heldInId,
    )


def merge_lines(target: list[Line], source: list[Line]) -> list[Line]:
    """One budget's plan for the target category once the source is merged into it (S7.2.4):
    month by month, what both planned, so every month, past ones too, plans what it did for
    the two. Where only one was in the plan, its line; where neither, out of the plan from
    there, once either had been in it. Lines that change nothing are left out."""
    t = sorted(target, key=lambda x: x.fromMonth)
    s = sorted(source, key=lambda x: x.fromMonth)
    out: list[Line] = []
    for month in sorted({x.fromMonth for x in t} | {x.fromMonth for x in s}):
        a, b = _in_force(t, month), _in_force(s, month)
        a_in, b_in = a is not None and not a.out, b is not None and not b.out
        if a_in and b_in:
            line = _both(a, b, month)
        elif a_in:
            line = replace(a, fromMonth=month)
        elif b_in:
            line = replace(b, fromMonth=month)
        elif out:
            line = replace(out[-1], fromMonth=month, out=True, amount=Decimal(0))
        else:
            continue
        if not out or not out[-1].same_terms(line):
            out.append(line)
    return out


# ---------- the merge ----------


@dataclass
class Plan:
    """A merge worked out and checked: each category that goes, with where its uses go, and
    the children that move under the target as they are."""

    source: Category
    target: Category
    pairs: list[tuple[Category, Category]]  # (merged away, into)
    moved: list[Category]  # the source's children kept, now the target's


class Refused(Exception):
    """A merge refused: the field at fault (or none), its code, and the words to show."""

    # Every code it is made with: the merge route answers them, so the OpenAPI document lists
    # them (S13.8.3).
    CODES = (
        "category-kept",
        "merge-children",
        "merge-itself",
        "merge-kind",
        "merge-level",
        "name-taken",
    )

    def __init__(self, field: str | None, code: str, message: str) -> None:
        super().__init__(field, code, message)
        self.field, self.code, self.message = field, code, message


def plan(s: Session, source: Category, target: Category, mapping: dict[str, str]) -> Plan:
    """Check a merge of `source` into `target`, `mapping` giving each of the source's children
    its place: itself (it moves under the target) or one of the target's children (it merges
    into that one). The target is a live category; the source's children can't be it, as one
    with children merges only into a top-level category. Raises `Refused` naming what is
    wrong, at the first child (in the order they were made) for a child's."""
    if target.id == source.id:
        raise Refused(
            "into", "merge-itself", "Must be another category: it cannot be merged into itself."
        )
    if target.kind != source.kind:
        raise Refused("into", "merge-kind", f"Must be another {source.kind} category.")
    if server_named(source):
        raise Refused(
            None,
            "category-kept",
            f"Cannot merge this category: {counted_in(source)} is counted in it, so it is kept.",
        )
    kids = sorted(children(s, source.id), key=sort_key(Category, "oldest first"))
    if kids and target.parentId:
        raise Refused(
            "into",
            "merge-level",
            "Cannot merge this category into a subcategory: it has categories of its own, and "
            "there are only two levels. Merge it into a top-level category.",
        )
    theirs = {c.id: c for c in children(s, target.id)}
    if set(mapping) != {c.id for c in kids}:
        raise Refused("children", "merge-children", "Must say where each of its categories goes.")
    pairs: list[tuple[Category, Category]] = [(source, target)]
    moved: list[Category] = []
    names = {c.name.lower() for c in theirs.values()}
    for c in kids:
        to = mapping[c.id]
        if to == c.id:
            if c.name.lower() in names:
                raise Refused(
                    f"children.{c.id}",
                    "name-taken",
                    f"{target.name} has a {c.name} already: merge {c.name} into it.",
                )
            moved.append(c)
            continue
        into = theirs.get(to)
        if into is None:
            raise Refused(
                f"children.{c.id}", "merge-children", f"Must be one of {target.name}'s categories."
            )
        if into.kind != c.kind:
            raise Refused(f"children.{c.id}", "merge-kind", f"Must be another {c.kind} category.")
        if server_named(c):
            raise Refused(
                f"children.{c.id}",
                "category-kept",
                f"Cannot merge {c.name} into another category: {counted_in(c)} is counted in it, "
                "so it moves across as it is.",
            )
        pairs.append((c, into))
    return Plan(source=source, target=target, pairs=pairs, moved=moved)


def apply(s: Session, p: Plan, actor: str) -> None:
    """Carry out a checked merge in `s`, a session that reads and writes as the server: every
    record that names a category merged away names the one it goes into, deleted ones too (so
    one restored later finds a live category), plan lines are merged per budget, children kept
    move under the target, and the merged categories are deleted."""
    now = clock.now()
    for c in p.moved:
        c.parentId = p.target.id
    for gone, into in p.pairs:
        for entity in (Transaction, Split, Rule):
            s.execute(
                update(entity)
                .where(entity.categoryId == gone.id)
                .values(categoryId=into.id, version=entity.version + 1, updatedAt=now)
            )
        for f in LOAN_CATEGORIES:
            s.execute(
                update(Loan)
                .where(getattr(Loan, f) == gone.id)
                .values({f: into.id, "version": Loan.version + 1, "updatedAt": now})
            )
        for col in (BudgetMove.fromCategoryId, BudgetMove.toCategoryId):
            s.execute(
                update(BudgetMove)
                .where(col == gone.id)
                .values({col.key: into.id, "version": BudgetMove.version + 1, "updatedAt": now})
            )
        # A live move between the two is a move within one category now: it moves nothing.
        # Its time is the merge's already, from being moved onto `into` just above.
        s.execute(
            update(BudgetMove)
            .where(
                BudgetMove.fromCategoryId == into.id,
                BudgetMove.toCategoryId == into.id,
                BudgetMove.deleted == false(),
            )
            .values(deletedAt=now, deletedById=actor, version=BudgetMove.version + 1)
        )
        _merge_plans(s, gone.id, into.id, actor)
        gone.mark_deleted(actor)
    s.flush()


def _merge_plans(s: Session, gone: str, into: str, actor: str) -> None:
    """Each budget that plans `gone`: its plan for the two as one, on `into` (`merge_lines`)."""
    rows = s.scalars(
        ordered(
            select(BudgetLine).where(
                BudgetLine.categoryId.in_((gone, into)), BudgetLine.deleted == false()
            ),
            "default",
        )
    )
    by_budget: dict[str, tuple[list[BudgetLine], list[BudgetLine]]] = {}
    for x in rows:
        theirs, mine = by_budget.setdefault(x.budgetId, ([], []))
        (theirs if x.categoryId == into else mine).append(x)
    for budget_id, (theirs, mine) in by_budget.items():
        if not mine:
            continue
        merged = merge_lines([Line.of(x) for x in theirs], [Line.of(x) for x in mine])
        for x in theirs + mine:
            x.mark_deleted(actor)
        s.flush()
        for line in merged:
            s.add(
                BudgetLine(
                    id=ids.new_id("BdgLn"), budgetId=budget_id, categoryId=into, **vars(line)
                )
            )


def name_taken(s: Session, name: str, parent_id: str | None, but: str | None = None) -> bool:
    """Whether a live category under `parent_id` (the top level when None) has this name, in
    any case, other than `but`."""
    q = select(Category.id).where(
        Category.deleted == false(),
        func.lower(Category.name) == name.lower(),
        Category.parentId == parent_id,  # IS NULL when None
    )
    if but:
        q = q.where(Category.id != but)
    return s.scalars(q).first() is not None
