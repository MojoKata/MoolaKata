"""Envelope budgets (requirements S7.13): the money in the budget's accounts is handed out to
categories each month until none is left to hand out.

- **To Budget** is the cash in the budget's accounts, less what its categories hold and what is
  set aside for its cards. Income adds to the cash, spending takes from cash and category
  alike, so only assigning money moves it out of To Budget.
- **A category's balance** carries from month to month: what it held, plus what the plan and
  moves assign, less what is spent. Overspent at the month's end, it is carried negative, or
  set back to nothing when its line takes the shortfall from the next month's To Budget.
- **A card's payment line**: a charge from a category with money in it moves that much from the
  category to the line, and a payment to the card takes from it. A charge beyond what its
  category held leaves the category at nothing and is owed, not backed: debt no category set
  aside for, shown on the card until a move into its line covers it.
- A yearly line assigns a twelfth of its amount each month, as do the gift and giving plans' years.
  Gifts and Giving are envelopes like any other.
"""

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from ..store.entities.accounts import Account, Transaction
from ..store.entities.budgets import Budget, BudgetLine, BudgetMove
from ..store.sortings import ordered, sort_key
from . import (
    ZERO,
    Members,
    Tree,
    _actual,
    add_months,
    amounts,
    in_force,
    line_of,
    month_end,
    other_halves,
)

CARD = "credit-card"


@dataclass
class Card:
    accountId: str
    setAside: Decimal  # the payment line
    owed: Decimal  # what the card owes at the month's end
    paid: Decimal  # payments to it this month

    @property
    def notBacked(self) -> Decimal:
        return max(self.owed - self.setAside, ZERO)


@dataclass
class Envelope:
    start: Decimal  # the balance the month began with
    assigned: Decimal  # by the plan
    moved: Decimal  # by moves, To Budget's among them
    spent: Decimal
    # Charged to a card beyond what the envelope held: owed on the card, not backed, and never
    # out of the envelope, which stops at nothing (S7.13.2).
    unbacked: Decimal = ZERO

    @property
    def balance(self) -> Decimal:
        return self.start + self.assigned + self.moved - self.spent


@dataclass
class EnvelopeMonth:
    toBudget: Decimal
    assigned: Decimal  # by the plan, this month
    movedIn: Decimal  # from To Budget by moves, this month
    envelopes: dict[str, Envelope] = field(default_factory=dict)
    cards: list[Card] = field(default_factory=list)


@dataclass(frozen=True)
class _Yearly:
    """The gift or giving plan's year (S7.3.6), assigned as a yearly line is (S7.13.1)."""

    amount: Decimal
    cadence: str = "year"
    target: Decimal | None = None
    overspend: str = "carry"


def _cash(s: Session, accounts: list[Account], day: dt.date) -> Decimal:
    from ..store.repos import ledger

    return sum((ledger.load(s, a).balance(day) for a in accounts), ZERO)


def month(
    s: Session,
    b: Budget,
    mem: Members,
    tr: Tree,
    every: list[BudgetLine],
    moves: list[BudgetMove],
    target: dt.date,
) -> EnvelopeMonth:
    from .plan import planned_elsewhere

    every_account = list(
        s.scalars(ordered(select(Account).where(Account.id.in_(mem.ever())), "default"))
    )
    first = min(b.startMonth, target)
    bal: dict[str, Decimal] = defaultdict(lambda: ZERO)
    line: dict[str, Decimal] = defaultdict(lambda: ZERO)
    elsewhere: dict[int, dict[str, Decimal]] = {}
    m = first
    out = None
    while m <= target:
        # The accounts the budget counted that month (S7.1.7).
        now = set(mem.at(m))
        rows = [a for a in every_account if a.id in now]
        cards = [a for a in rows if a.type == CARD]
        cash_accts = [a for a in rows if a.type != CARD]
        cash_ids, card_ids = [a.id for a in cash_accts], [a.id for a in cards]
        plan: dict = in_force(every, m)
        # Gifts and Giving are the year's lines of their plans, assigned like any yearly line.
        if m.year not in elsewhere:
            elsewhere[m.year] = planned_elsewhere(s, b, tr, m.year)
        for cat_id, amount in elsewhere[m.year].items():
            if cat_id not in plan and cat_id in tr.by_id:
                plan[cat_id] = _Yearly(amount)
        cash_spend = amounts(s, cash_ids, m, month_end(m), tr=tr, inside=now)
        first: dict[str, dict[str, dt.date]] = {cid: {} for cid in card_ids}
        per_card = {
            cid: amounts(s, [cid], m, month_end(m), tr=tr, inside=now, first=first[cid])
            for cid in card_ids
        }
        mv: dict[str, Decimal] = defaultdict(lambda: ZERO)
        to_card: dict[str, Decimal] = defaultdict(lambda: ZERO)
        from_tb = ZERO
        for x in moves:
            # Landed money given to a reserve is money from To Budget's cash into its envelope;
            # kept as the account's own, it is in no envelope and moves nothing (S7.10.5).
            if x.month != m or (x.transactionId and not x.toCategoryId):
                continue
            if x.toCategoryId:
                mv[x.toCategoryId] += x.amount
            if x.fromCategoryId:
                mv[x.fromCategoryId] -= x.amount
            if x.cardId:
                to_card[x.cardId] += x.amount
            if x.fromCategoryId is None:
                from_tb += x.amount
        envs: dict[str, Envelope] = {}
        assigned_total = ZERO
        for cat_id, ln in plan.items():
            if cat_id not in tr.by_id or tr.by_id[cat_id].kind == "income":
                continue
            assigned = (
                ln.amount if ln.cadence == "month" else (ln.amount / 12).quantize(Decimal("0.01"))
            )
            start = bal[cat_id]
            if ln.target is not None:  # a reserve assigns no more than reaches its target
                assigned = min(assigned, max(ln.target - start, ZERO))
            assigned_total += assigned
            available = start + assigned + mv[cat_id] - _actual(tr, cash_spend, cat_id, plan)
            charged = unbacked = ZERO
            for cid in _covered_first(tr, plan, cards, first, cat_id):
                charge = _actual(tr, per_card[cid], cat_id, plan)
                covered = min(max(charge, ZERO), max(available - charged, ZERO))
                if charge < 0:  # a refund to the card comes back to the category
                    covered = charge
                line[cid] += covered
                charged += covered
                unbacked += charge - covered
            spent = _actual(tr, cash_spend, cat_id, plan) + charged
            env = Envelope(start, assigned, mv[cat_id], spent, unbacked)
            envs[cat_id] = env
            end = env.balance
            if end < 0 and ln.overspend == "next":
                end = ZERO  # the shortfall comes from next month's To Budget
            bal[cat_id] = end
        # Categories that left the plan keep no balance.
        for cat_id in list(bal):
            if cat_id not in plan:
                bal[cat_id] = ZERO
        payments = _payments(s, card_ids, now, m)
        card_rows = []
        for a in cards:
            line[a.id] = max(line[a.id] + to_card[a.id] - payments.get(a.id, ZERO), ZERO)
            from ..store.repos import ledger

            card_rows.append(
                Card(
                    accountId=a.id,
                    setAside=line[a.id],
                    owed=-ledger.load(s, a).balance(month_end(m)),
                    paid=payments.get(a.id, ZERO),
                )
            )
        held = sum(bal.values(), ZERO)
        to_budget = _cash(s, cash_accts, month_end(m)) - held - sum(line.values(), ZERO)
        if m == target:
            out = EnvelopeMonth(to_budget, assigned_total, from_tb, envs, card_rows)
        m = add_months(m, 1)
    return out or EnvelopeMonth(ZERO, ZERO, ZERO)


def _covered_first(
    tr: Tree, plan: dict, cards: list[Account], first: dict[str, dict[str, dt.date]], cat_id: str
) -> list[str]:
    """The cards in the order a category's money covers their charges to it (S7.13.2): the one
    charged first in the month first, then by the card's name, as Account sorts them."""
    by_name = sort_key(Account)

    def charged(a: Account) -> tuple:
        days = [d for k, d in first[a.id].items() if line_of(tr, plan, k) == cat_id]
        return (not days, min(days, default=None) or dt.date.min, by_name(a))

    return [a.id for a in sorted(cards, key=charged)]


def _payments(s: Session, card_ids: list[str], inside: set[str], m: dt.date) -> dict[str, Decimal]:
    """Payments to each card in the month: transfers in from the budget's other accounts."""
    if not card_ids:
        return {}
    ins = s.scalars(
        ordered(
            select(Transaction).where(
                Transaction.accountId.in_(card_ids),
                Transaction.deleted == false(),
                Transaction.transferId.is_not(None),
                Transaction.amount > 0,
                Transaction.date >= m,
                Transaction.date <= month_end(m),
            ),
            "oldest first",
        )
    ).all()
    others = {k: o.accountId for k, o in other_halves(s, [t.transferId for t in ins]).items()}
    out: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for t in ins:
        if others.get(t.transferId) in inside:
            out[t.accountId] += t.amount
    return dict(out)
