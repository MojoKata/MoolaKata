"""Price sources, stored daily closes, and the Watchlist with its quotes (requirements S4)."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)

from ..types import Day, Dec, UtcTimestamp
from ._base import Seen, exception, record, unique_live

PriceSource = record(
    "PriceSource",
    "Src",
    # The module that serves it (prices/<name>.py).
    Column("name", Text, nullable=False),
    Column("enabled", Boolean, nullable=False, server_default=text("0")),
    # Its place in the order of preference for each class it serves: {"equity": 1, ...}.
    Column("preference", Text, nullable=False, server_default=text("'{}'")),
    Column("lastRunAt", UtcTimestamp),
    Column("lastOkAt", UtcTimestamp),
    # Its last failure, kept as a stored message: its code, its values, and the words made
    # when it failed, read while the table no longer makes them (S17.3.11).
    Column("lastErrorCode", Text),
    Column("lastErrorValues", Text, nullable=False, server_default=text("'{}'")),
    Column("lastErrorText", Text),
    Column("createdById", Text, ForeignKey("User.id"), nullable=False),
    seen=Seen.admin(),
    sortings={"default": ("createdAt", "id")},
)
unique_live(PriceSource, "name")

# One close per instrument and market day, kept for ever (S4.6), from a source that fetches.
# Typed prices are kept apart, each its typer's (TypedPrice): the Manual source fetches
# nothing, so no close is its.
Price = record(
    "Price",
    "Price",
    Column("instrumentId", Text, ForeignKey("Instrument.id"), nullable=False),
    Column("date", Day, nullable=False),
    Column("close", Dec, nullable=False),
    Column("source", Text, nullable=False),
    Column("fetchedAt", UtcTimestamp, nullable=False),
    CheckConstraint("source <> 'manual'", name="source"),
    Index("ix_Price_date", "date"),
    seen=Seen.household(creates="never"),  # the price sources' closes
    sortings={"default": ("date", "id")},
)
unique_live(Price, "instrumentId", "date")

# A price a user typed (S4.10), with its date: it values their own accounts, and never another
# user's; kept for ever, as closes are.
TypedPrice = record(
    "TypedPrice",
    "TyPrc",
    Column("instrumentId", Text, ForeignKey("Instrument.id"), nullable=False),
    Column("userId", Text, ForeignKey("User.id"), nullable=False),
    Column("date", Day, nullable=False),
    Column("close", Dec, nullable=False),
    seen=Seen.per_user("userId"),
    sortings={"default": ("date", "id")},
)
unique_live(TypedPrice, "userId", "instrumentId", "date")

# An instrument on a user's Watchlist (S12.2.12), followed without being held: its user's
# alone, and never sent to a linked server (S12.10.3.4).
WatchedInstrument = record(
    "WatchedInstrument",
    "Watch",
    Column("userId", Text, ForeignKey("User.id", ondelete="CASCADE"), nullable=False),
    Column("instrumentId", Text, ForeignKey("Instrument.id", ondelete="CASCADE"), nullable=False),
    seen=Seen.per_user("userId"),
    sortings={"default": ("createdAt", "id")},
)
unique_live(WatchedInstrument, "userId", "instrumentId")

# A watched instrument's latest intraday quote (S4.4): one per instrument, replaced by the
# next, never kept as history nor as a close, and removed once no Watchlist holds it.
Quote = exception(
    "Quote",
    "the latest quote only: replaced by the next, removed once nobody watches it (§4.4.6)",
    Column("instrumentId", Text, ForeignKey("Instrument.id"), nullable=False),
    Column("price", Dec, nullable=False),
    Column("quotedAt", UtcTimestamp, nullable=False),
    Column("source", Text, nullable=False),
    # How far the source's quotes lag the market, in minutes: CBOE's 15, Coinbase's none.
    Column("delayMinutes", Integer, nullable=False),
    Column("fetchedAt", UtcTimestamp, nullable=False),
    UniqueConstraint("instrumentId"),
    prefix="Quote",
    seen=Seen.household(creates="never"),  # the quote task's
    not_figures="a Watchlist's quote: nothing is valued by it (S4.1)",
    sortings={"default": ("quotedAt", "id")},
)
