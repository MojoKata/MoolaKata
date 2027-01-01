"""Activity (requirements S10.8): what happened, who did it and what it is about. Entries are
kept as written, never deleted, and never name an amount (R3.8)."""

from sqlalchemy import Boolean, Column, ForeignKey, Index, Text, text

from ..types import UtcTimestamp
from ._base import Seen, exception, said_by

Activity = exception(
    "Activity",
    "never deleted at all: kept as it was written (§4.4)",
    Column("at", UtcTimestamp, nullable=False),
    Column("actorId", Text, ForeignKey("User.id"), nullable=False),
    Column("via", Text),
    Column("kind", Text, nullable=False),
    Column("subjectKind", Text),
    Column("subjectId", Text),
    Column("ownerId", Text, ForeignKey("User.id")),
    Column("forAdmins", Boolean, nullable=False, server_default=text("0")),
    Column("detail", Text, nullable=False, server_default=text("'{}'")),
    # Its words as made when recorded, in the server's language, read once the table no longer
    # makes them from its kind and detail (S10.8, S17.3.11).
    said_by("kind", "detail", required=True),
    Index("ix_Activity_at", "at"),
    Index("ix_Activity_subject", "subjectId", "at"),
    prefix="Actv",
    seen=Seen.rule(),
    not_figures="a record of what was done; no figure reads it",
    sortings={"default": ("-at", "-id"), "oldest first": ("at", "id")},
)
