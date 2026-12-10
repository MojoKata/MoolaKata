"""Projections and assumptions (requirements S6), and the tax tables' corrections (S16.11)."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Text,
    text,
)

from ..sortings import folded
from ..types import UtcTimestamp
from ._base import Seen, pairs, record, unique_live

# A user's expected returns and volatility per asset class, inflation and bitcoin model (S6.3).
AssumptionSet = record(
    "AssumptionSet",
    "Asmpt",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("figures", Text, nullable=False, server_default=text("'{}'")),
    seen=Seen.per_user("ownerId"),
    sortings={"default": ("createdAt", "id")},
)
unique_live(AssumptionSet, "ownerId")

# How money will grow toward a goal (S6.1). Its inputs and what it is built on are JSON; an
# active one keeps the baseline it is tracked against (S6.7).
Projection = record(
    "Projection",
    "Prjct",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("name", Text, nullable=False),
    Column("goal", Text, nullable=False),
    Column("builtOn", Text, nullable=False, server_default=text("'{}'")),
    Column("inputs", Text, nullable=False, server_default=text("'{}'")),
    Column("active", Boolean, nullable=False, server_default=text("0")),
    Column("baseline", Text),
    Column("baselineAt", UtcTimestamp),
    CheckConstraint("goal IN ('retirement', 'savings', 'education')", name="goal"),
    # Made active, it takes its baseline and the time it was set; turned off or replaced, it
    # drops both (S6.7).
    CheckConstraint(
        'active = (baseline IS NOT NULL) AND active = ("baselineAt" IS NOT NULL)', name="baseline"
    ),
    Index("ix_Projection_ownerId", "ownerId"),
    seen=Seen.root("projection", "PjShr", settings=("active", "baseline", "baselineAt")),
    sortings={"default": (folded("name"), "id"), "active first": ("-active", "createdAt", "id")},
)

# A receiver's "Show on my Dashboard" on an active projection shared with them (S6.8.3).
ShownProjections = pairs(
    "ShownProjections",
    Column("userId", Text, ForeignKey("User.id", ondelete="CASCADE"), nullable=False),
    Column("projectionId", Text, ForeignKey("Projection.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("userId", "projectionId"),
    sortings={"default": ("createdAt", "userId", "projectionId")},
)

# An admin's correction of a shipped tax-table figure for a year (S16.11).
TaxFigure = record(
    "TaxFigure",
    "TaxFg",
    Column("year", Integer, nullable=False),
    Column("key", Text, nullable=False),
    Column("value", Text, nullable=False),
    Column("changedById", Text, ForeignKey("User.id"), nullable=False),
    seen=Seen.household(creates="admin"),
    sortings={"default": ("year", "key", "id")},
)
unique_live(TaxFigure, "year", "key")
