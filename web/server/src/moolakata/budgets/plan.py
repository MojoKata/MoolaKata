"""A budget's plan beyond its own lines (requirements S7.1.5, S7.1.6, S7.2.1, S7.3.6): where
its money comes from, the Gifts and Giving lines its owner's plans set, a savings line's
projection, and a plan estimated from history."""

import datetime as dt
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from ..said import Said, esc, said
from ..store.entities.accounts import Account, Transaction
from ..store.entities.budgets import Budget, BudgetAccount
from ..store.sortings import ordered
from . import ZERO, Tree, add_months, amounts, month_end, month_of, recurring

YEAR = dt.timedelta(days=365)
CARDS = ("credit-card",)


# ---------- where money comes from (S7.1.6) ----------


@dataclass
class Role:
    accountId: str
    paidFromId: str | None  # a card's paying account
    paidFromLearned: bool  # from its payments, not chosen
    movedFromId: str | None  # where money for reserves held here moves from
    movedFromProposed: bool


def _transfers_in(s: Session, account_id: str, since: dt.date) -> Counter:
    """Where an account's matched transfers in came from, by account, over a year."""
    ins = s.scalars(
        ordered(
            select(Transaction).where(
                Transaction.accountId == account_id,
                Transaction.amount > 0,
                Transaction.transferId.is_not(None),
                Transaction.deleted == false(),
                Transaction.date >= since,
            ),
            "oldest first",
        )
    ).all()
    out: Counter = Counter()
    for o in s.scalars(
        ordered(
            select(Transaction).where(Transaction.id.in_([t.transferId for t in ins])),
            "oldest first",
        )
    ):
        out[o.accountId] += 1
    return out


def main_account(
    s: Session, b: Budget, accounts: list[str], today: dt.date, viewer: str | None = None
) -> str | None:
    """The budget's account receiving the most income over the last 12 months, this one among
    them, read from its monthly totals (S7.3.10): the default until its history says
    otherwise."""
    from ..store import scoping
    from . import month_of
    from .totals import Source

    if scoping.user_of(s) is not None:
        # The totals are the budget's, worked out as the server reads them (S7.1.1).
        with scoping.as_server(s, "a budget's main account", False) as srv:
            return main_account(srv, srv.get(Budget, b.id), accounts, today, viewer)
    basis = Source(s, b, viewer)
    got: dict[str, Decimal] = defaultdict(lambda: ZERO)
    last = month_of(today)
    for mt in basis.span(add_months(last, -11), last).values():
        for a in mt.accounts:
            for cid, amt in a.totals.items():
                c = basis.tree.by_id.get(cid)
                if c is not None and c.kind == "income":
                    got[a.accountId] += amt
    best, most = None, ZERO
    for a in accounts:
        if got[a] > most:
            best, most = a, got[a]
    return best


def roles(
    s: Session, b: Budget, accounts: list[Account], today: dt.date, viewer: str | None = None
) -> list[Role]:
    """Each card's paying account, learned from its payments unless one was chosen; and for
    each other account, where money moved into it comes from, proposed from its transfers in.
    Nothing to set while the history is clear."""
    ids = [a.id for a in accounts]
    chosen = {
        m.accountId: m
        for m in s.scalars(
            ordered(
                select(BudgetAccount).where(
                    BudgetAccount.budgetId == b.id, BudgetAccount.deleted == false()
                ),
                "default",
            )
        )
    }
    fallback = main_account(s, b, ids, today, viewer)
    out = []
    for a in accounts:
        came = _transfers_in(s, a.id, today - YEAR)
        inside = [(k, n) for k, n in came.most_common() if k in ids and k != a.id]
        learned = inside[0][0] if inside else (fallback if fallback != a.id else None)
        m = chosen.get(a.id)
        if a.type in CARDS:
            pick = m.paidFromId if m and m.paidFromId else learned
            out.append(Role(a.id, pick, not (m and m.paidFromId), None, False))
        else:
            pick = m.movedFromId if m and m.movedFromId else learned
            out.append(Role(a.id, None, False, pick, not (m and m.movedFromId)))
    return out


# ---------- Gifts and Giving (S7.3.6) ----------


def planned_elsewhere(s: Session, b: Budget, tr: Tree, year: int) -> dict[str, Decimal]:
    """The yearly amounts the gift plans the owner gives in and their giving plan set, by
    category id (S7.3.6, S7.7.4)."""
    from .. import giving
    from ..gifts import budget_in, budgets_of, visible_plans

    out: dict[str, Decimal] = {}
    gifts_cat, giving_cat = tr.key("gifts"), tr.key("giving")
    if gifts_cat:
        plans = [x for x in visible_plans(s, b.ownerId) if x.gives]
        budgets = budgets_of(s, [x.id for x in plans])
        if plans:
            out[gifts_cat] = sum((budget_in(budgets[x.id], year) or ZERO for x in plans), ZERO)
    if giving_cat:
        plan, _ = giving.plan_for(s, b.ownerId, year)
        if plan is not None and plan.ownerId == b.ownerId:
            earned = giving.income(s, plan, giving.givers(plan, b.ownerId), year)
            out[giving_cat] = giving.target(plan, earned)
    return out


# ---------- a savings line's projection (S7.2.1) ----------


def monthly_contribution(s: Session, projection_id: str) -> tuple[str, Decimal] | None:
    """An active projection's name and what it assumes is put in a month."""
    from ..store.entities.projections import Projection

    p = s.get(Projection, projection_id)
    if p is None or p.deleted or not p.active:
        return None
    inputs = json.loads(p.inputs)
    if p.goal == "retirement":
        # A year's contributions are its three amounts together, a blank none (S6.1.2).
        from ..projections.buckets import TYPED

        given = inputs.get("contribution") or {}
        yearly = sum((Decimal(str(given.get(k) or 0)) for k in TYPED), Decimal(0))
        monthly = yearly / 12
    else:
        monthly = Decimal(str(inputs.get("monthly") or 0))
    return p.name, monthly.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


# ---------- a plan from history (S7.1.5) ----------


@dataclass
class Proposal:
    categoryId: str
    amount: Decimal  # a month's, or a year's for a yearly line
    cadence: str
    source: str  # history, recurring
    detail: Said | str  # its bills' amounts as data (S12.3)
    target: Decimal | None = None  # a yearly cost proposed as a reserve


def estimate(
    s: Session, b: Budget, accounts: list[str], tr: Tree, months: int, today: dt.date
) -> list[Proposal]:
    """A line per category from its average over the last complete months: monthly where it
    was spent in most of them, yearly otherwise; a category with yearly or quarterly bills at
    those bills plus the average of the rest, a reserve toward the bills when the budget has
    reserves. Gifts and Giving are planned by their own plans, so never proposed."""
    last = add_months(month_of(today), -1)
    first = add_months(last, -(months - 1))
    skip = {tr.key("gifts"), tr.key("giving")}
    txns = [
        t
        for t in s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.accountId.in_(accounts),
                    Transaction.deleted == false(),
                    # Three years back: a yearly bill needs three payments to be a series.
                    Transaction.date >= today - dt.timedelta(days=3 * 366 + 15),
                ),
                "oldest first",
            )
        )
        # One the budget leaves out counts nowhere in it, a bill's series included (S7.3.5).
        if t.id not in tr.skip
    ]
    bills: dict[str, list[recurring.Series]] = defaultdict(list)
    for x in recurring.detect(txns, today):
        cid = x.categoryId
        c = tr.by_id.get(cid) if cid else None
        if c is None or c.kind == "transfer" or cid in skip or x.every not in ("quarter", "year"):
            continue
        bills[cid].append(x)
    own = _own(txns, [x for found in bills.values() for x in found])
    per: dict[str, list[Decimal]] = defaultdict(list)
    for i in range(months):
        m = add_months(first, i)
        counted: dict[str, dict[str, Decimal]] = {}
        got = amounts(s, accounts, m, month_end(m), tr=tr, by_txn=counted)
        # What the bills' own payments put in each category, as the month's figures counted
        # them (a split one's parts each in its own, one between two of the budget's accounts
        # in none, S7.3.2): taken out of the rest of its spending, so none is counted twice.
        taken: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for tid in own & counted.keys():
            for cid, amount in counted[tid].items():
                taken[cid] += amount
        for cid, amount in got.items():
            per[cid].append(amount - taken[cid])
    out: dict[str, Proposal] = {}
    for cid, seen in per.items():
        c = tr.by_id.get(cid)
        if c is None or c.kind == "transfer" or cid in skip or cid in bills:
            continue
        total = sum(seen, ZERO)
        if c.kind in ("expense", "savings"):
            total = -total
        if total <= 0:
            continue
        spent_in = sum(1 for x in seen if x)
        if spent_in * 2 > months:
            amount, cadence = (total / months), "month"
            detail = f"spent in {spent_in} of {months} months"
        else:
            amount, cadence = (total * 12 / months), "year"
            detail = f"spent in {spent_in} of {months} months"
        out[cid] = Proposal(cid, _round(amount), cadence, "history", detail)
    # One line per category (S7.1.2): its yearly and quarterly bills summed, plus the average of
    # the rest of its spending, monthly bills included, each bill named (S7.1.5).
    for cid, found in bills.items():
        c = tr.by_id[cid]
        sign = -1 if c.kind in ("expense", "savings") else 1
        rest = sign * sum(per.get(cid, []), ZERO)
        monthly = max(rest, ZERO) / months
        yearly = sum((abs(x.usual) * (4 if x.every == "quarter" else 1) for x in found), ZERO)
        each = sorted(found, key=lambda x: x.payee.lower())
        named = ", ".join(f"{esc(x.payee)} {{{i}:0}} a {x.every}" for i, x in enumerate(each))
        figures_ = [_round(abs(x.usual)) for x in each]
        besides = ""
        if _round(monthly):
            besides = f", and {{{len(figures_)}:0}} a month besides"
            figures_.append(_round(monthly))
        total = yearly + monthly * 12
        # A reserve is for a cost that comes now and then, never income (S7.10).
        reserve = b.reserves and c.kind in ("expense", "savings")
        out[cid] = Proposal(
            cid,
            _round(total / 12 if reserve else total),
            "month" if reserve else "year",
            "recurring",
            said(f"recurring: {named}{besides}", *figures_),
            target=_round(yearly) if reserve else None,
        )
    return sorted(
        out.values(),
        key=lambda p: (tr.by_id[p.categoryId].kind != "income", tr.label(p.categoryId)),
    )


def _own(txns, series: list[recurring.Series]) -> set[str]:
    """The ids of the series' own transactions: those of a series' account, payee and side."""
    keys = {(x.accountId, recurring.payee_key(x.payee), x.usual < 0) for x in series}
    return {
        t.id
        for t in txns
        if t.payee and (t.accountId, recurring.payee_key(t.payee), t.amount < 0) in keys
    }


def _round(x: Decimal) -> Decimal:
    return x.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
