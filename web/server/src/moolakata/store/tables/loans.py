"""Loans (requirements S1.9): a loan account's terms, from which its schedule is computed, and
the payoff planner's saved plans (S6.10)."""

from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, Integer, Text, text

from ..types import Cents, Day, Dec
from ._base import Seen, record, unique_live

Loan = record(
    "Loan",
    "Loan",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("principal", Cents, nullable=False),
    Column("startDate", Day, nullable=False),
    Column("termMonths", Integer, nullable=False),
    Column("rate", Dec, nullable=False),  # yearly, in percent
    # monthly amortization, or simple interest accrued daily (most car loans)
    Column("method", Text, nullable=False, server_default=text("'amortized'")),
    # Typed when the servicer's differs from the computed one.
    Column("payment", Cents),
    Column("escrowTax", Cents),  # a month, in the payment
    Column("escrowInsurance", Cents),
    Column("pmi", Cents),
    # A HELOC's draw period, paying interest only.
    Column("drawMonths", Integer),
    # An ARM's resets [{date, rate}], recasts [{date, fee}], each typed when known.
    Column("resets", Text, nullable=False, server_default=text("'[]'")),
    Column("recasts", Text, nullable=False, server_default=text("'[]'")),
    # For a mortgage, the original value of the home (for when PMI can go).
    Column("originalValue", Cents),
    # A mortgage's points paid at closing, the day paid, and whether they bought the home or
    # refinanced it, which sets the year they are deducted in (S1.9.6, S8.12).
    Column("points", Cents),
    Column("pointsPaidOn", Day),
    Column("pointsPurpose", Text),
    # The property or vehicle it is secured by, for equity and loan-to-value (S1.9.5).
    Column("securedById", Text, ForeignKey("Item.id", ondelete="SET NULL")),
    # How its payments count in budgets (S1.9.7): split by the schedule, each part in the
    # category the loan names for it (the shipped Loan payments ones when the loan is made), or
    # whole in one category. The parts' categories are kept while it counts whole.
    Column("budgetCounting", Text, nullable=False, server_default=text("'split'")),
    Column("budgetCategoryId", Text, ForeignKey("Category.id")),
    Column("interestCategoryId", Text, ForeignKey("Category.id")),
    Column("escrowCategoryId", Text, ForeignKey("Category.id")),
    Column("pmiCategoryId", Text, ForeignKey("Category.id")),
    Column("feesCategoryId", Text, ForeignKey("Category.id")),
    Column("principalCategoryId", Text, ForeignKey("Category.id")),
    # How a payment day with no payment recorded reads (S1.9.3): every payment is recorded
    # here, so one not recorded is missed; or they are made elsewhere, so it counts as paid as
    # scheduled. None: Automatic, recorded here once the loan has a payment or a connection.
    Column("paymentsMode", Text),
    CheckConstraint("method IN ('amortized', 'daily')", name="method"),
    CheckConstraint("\"budgetCounting\" IN ('split', 'whole')", name="budget_counting"),
    CheckConstraint(
        "\"paymentsMode\" IS NULL OR \"paymentsMode\" IN ('recorded', 'assumed')",
        name="payments_mode",
    ),
    CheckConstraint('"termMonths" > 0', name="term"),
    CheckConstraint(
        "\"pointsPurpose\" IS NULL OR \"pointsPurpose\" IN ('purchase', 'refinance')",
        name="points_purpose",
    ),
    CheckConstraint(
        '(points IS NULL) = ("pointsPaidOn" IS NULL) '
        'AND (points IS NULL) = ("pointsPurpose" IS NULL)',
        name="points",
    ),
    seen=Seen.child("accountId"),
    sortings={"default": ("createdAt", "id")},
)
unique_live(Loan, "accountId")

# A saved overpayment plan for one loan; at most one is the plan being followed, tracked from
# the day it was chosen.
PayoffPlan = record(
    "PayoffPlan",
    "Pyoff",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("name", Text, nullable=False),
    Column("inputs", Text, nullable=False),  # JSON: the plan's overpayments
    Column("following", Boolean, nullable=False, server_default=text("0")),
    Column("followingSince", Day),
    Column("createdById", Text, ForeignKey("User.id"), nullable=False),
    seen=Seen.child("accountId"),
    sortings={"default": ("createdAt", "id")},
)
