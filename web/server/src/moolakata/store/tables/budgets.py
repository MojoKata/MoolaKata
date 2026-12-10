"""Budgets (requirements S7): a user's plan per category over chosen accounts, by its method,
shared with a group at write for a household budget."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    Text,
    text,
)

from ..sortings import folded, grouping
from ..types import Cents, Day
from ._base import Seen, pairs, record, unique_live

# Why a sorting gathers rows by their budget (docs/schema.md §9).
_EVERY_BUDGET = "a category's uses list every budget's lines and moves, each budget's together"

Budget = record(
    "Budget",
    "Bdgt",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("name", Text, nullable=False),
    # Tracking or envelope, chosen when it is made (S7.1.3); its options (S7.1.4).
    Column("method", Text, nullable=False, server_default=text("'tracking'")),
    Column("reserves", Boolean, nullable=False, server_default=text("0")),
    Column("moves", Boolean, nullable=False, server_default=text("0")),
    # The month it starts in: an envelope budget's first To Budget is that day's cash (S7.13.1).
    # Every budget is made with one.
    Column("startMonth", Day, nullable=False),
    CheckConstraint("method IN ('tracking', 'envelope')", name="method"),
    Index("ix_Budget_ownerId", "ownerId"),
    seen=Seen.root("budget", "BdShr"),
    sortings={"default": (folded("name"), "id")},
)

BudgetAccount = record(
    "BudgetAccount",
    "BdgAc",
    Column("budgetId", Text, ForeignKey("Budget.id", ondelete="CASCADE"), nullable=False),
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    # Where money comes from (S7.1.6): for an account reserves are held in, the account to move
    # from; for a card, the account paying it when its payments' history is mixed. Each is
    # worked out when not set.
    Column("movedFromId", Text, ForeignKey("Account.id")),
    Column("paidFromId", Text, ForeignKey("Account.id")),
    # The months it counts in (S7.1.7, R3.10): from its first, none for since the budget began,
    # to its last, none while it still counts. Taking an account out ends its last month, so
    # earlier months keep it; an account counted again is a row of its own. Two of one
    # account's rows never share a month (checked when saved).
    Column("fromMonth", Day),
    Column("untilMonth", Day),
    CheckConstraint(
        "(\"fromMonth\" IS NULL OR strftime('%d', \"fromMonth\") = '01') AND "
        "(\"untilMonth\" IS NULL OR strftime('%d', \"untilMonth\") = '01') AND "
        '("fromMonth" IS NULL OR "untilMonth" IS NULL OR "untilMonth" >= "fromMonth")',
        name="months",
    ),
    seen=Seen.child("budgetId", writes="configurable"),
    sortings={"default": ("fromMonth", "id")},
)

# One category's plan from a month on. A change to the plan starts a new line from the month
# it is made in, so past months keep the plan they had. A line `out` takes the category out of
# the plan from its month (S7.1.2); any amount, 0 included, keeps it in.
BudgetLine = record(
    "BudgetLine",
    "BdgLn",
    Column("budgetId", Text, ForeignKey("Budget.id", ondelete="CASCADE"), nullable=False),
    Column("categoryId", Text, ForeignKey("Category.id"), nullable=False),
    Column("fromMonth", Day, nullable=False),
    Column("amount", Cents, nullable=False),
    Column("out", Boolean, nullable=False, server_default=text("0")),
    Column("cadence", Text, nullable=False, server_default=text("'month'")),
    Column("rollover", Boolean, nullable=False, server_default=text("0")),
    # In an envelope budget, what an overspent line does at the month's end (S7.13.3).
    Column("overspend", Text, nullable=False, server_default=text("'carry'")),
    # A savings line's active projection, its monthly contribution shown beside (S7.2.1).
    Column("projectionId", Text, ForeignKey("Projection.id")),
    # A reserve's target, and the account its money is held in (S7.10).
    Column("target", Cents),
    Column("heldInId", Text, ForeignKey("Account.id")),
    CheckConstraint("cadence IN ('month', 'year')", name="cadence"),
    CheckConstraint("overspend IN ('carry', 'next')", name="overspend"),
    CheckConstraint("strftime('%d', \"fromMonth\") = '01'", name="from_month"),
    Index("ix_BudgetLine_budgetId", "budgetId"),
    seen=Seen.child("budgetId"),
    sortings={
        "default": ("fromMonth", "id"),
        "by budget": grouping(_EVERY_BUDGET, "budgetId", "fromMonth", "id"),
    },
)
unique_live(BudgetLine, "budgetId", "categoryId", "fromMonth")

# A budget's month marked reviewed (S7.14): by whom and when, for everyone it is shared with.
BudgetReview = record(
    "BudgetReview",
    "BdgRv",
    Column("budgetId", Text, ForeignKey("Budget.id", ondelete="CASCADE"), nullable=False),
    Column("month", Day, nullable=False),
    Column("reviewedById", Text, ForeignKey("User.id"), nullable=False),
    CheckConstraint("strftime('%d', month) = '01'", name="month"),
    seen=Seen.child("budgetId"),
    sortings={"default": ("month", "id")},
)
unique_live(BudgetReview, "budgetId", "month")

# A reviewed month's figures as one person it was shared with saw them then, so a later change
# is flagged to each in their own figures; theirs alone, as they may see accounts others don't
# (S7.14, S7.1.1).
BudgetReviewViewer = record(
    "BudgetReviewViewer",
    "BdgVw",
    Column("reviewId", Text, ForeignKey("BudgetReview.id", ondelete="CASCADE"), nullable=False),
    Column("userId", Text, ForeignKey("User.id"), nullable=False),
    Column("figures", Text, nullable=False),
    seen=Seen.per_user("userId"),
    sortings={"default": ("createdAt", "id")},
)
unique_live(BudgetReviewViewer, "reviewId", "userId")

# A transaction a budget leaves out (S7.3.5): a one-off it counts nowhere, the budget's choice.
BudgetLeaveOuts = pairs(
    "BudgetLeaveOuts",
    Column("budgetId", Text, ForeignKey("Budget.id", ondelete="CASCADE"), nullable=False),
    Column("transactionId", Text, ForeignKey("Transaction.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("budgetId", "transactionId"),
    sortings={"default": ("createdAt", "budgetId", "transactionId")},
)

# An amount put into a category for one month (S7.11): from another category, a reserve among
# them; from or to To Budget in an envelope budget (a category left empty); or landed money, a
# deposit in an account reserves are held in, given to one of them or kept as the account's own
# (S7.10.5).
BudgetMove = record(
    "BudgetMove",
    "BdgMv",
    Column("budgetId", Text, ForeignKey("Budget.id", ondelete="CASCADE"), nullable=False),
    Column("month", Day, nullable=False),
    Column("fromCategoryId", Text, ForeignKey("Category.id")),
    Column("toCategoryId", Text, ForeignKey("Category.id")),
    Column("amount", Cents, nullable=False),
    Column("note", Text),
    Column("transactionId", Text, ForeignKey("Transaction.id", ondelete="CASCADE")),
    # In an envelope budget, a card whose payment line the move puts money into (S7.13.2).
    Column("cardId", Text, ForeignKey("Account.id")),
    Column("createdById", Text, ForeignKey("User.id"), nullable=False),
    CheckConstraint("amount > 0", name="amount"),
    CheckConstraint("strftime('%d', month) = '01'", name="month"),
    CheckConstraint(
        '"fromCategoryId" IS NOT NULL OR "toCategoryId" IS NOT NULL OR "transactionId" IS NOT NULL'
        ' OR "cardId" IS NOT NULL',
        name="somewhere",
    ),
    Index("ix_BudgetMove_budgetId", "budgetId"),
    seen=Seen.child("budgetId"),
    sortings={
        "default": ("month", "createdAt", "id"),
        "by budget": grouping(_EVERY_BUDGET, "budgetId", "month", "createdAt", "id"),
    },
)
