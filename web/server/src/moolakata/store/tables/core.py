"""Settings, secrets, the background tasks' last runs, and the outbox."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    text,
)

from ..types import UtcTimestamp
from ._base import Seen, exception, record, said, unique_live

# A setting an admin saved (S16): one live row a key; a key with none stands at its default.
Setting = record(
    "Setting",
    "Setng",
    Column("key", Text, nullable=False),
    Column("value", Text, nullable=False),
    Column("updatedById", Text, ForeignKey("User.id"), nullable=False),
    seen=Seen.admin(),
    sortings={"default": ("key", "id")},
)
unique_live(Setting, "key")

Secret = exception(
    "Secret",
    "a secret's old ciphertext is removed when it is replaced or removed (§4.4.2)",
    Column("recordType", Text, nullable=False),
    Column("recordId", Text, nullable=False),
    Column("field", Text, nullable=False),
    Column("ciphertext", LargeBinary, nullable=False),
    Column("nonce", LargeBinary, nullable=False),
    Column("wrappedKey", LargeBinary, nullable=False),
    Column("setAt", UtcTimestamp, nullable=False),
    Column("setById", Text, ForeignKey("User.id"), nullable=False),
    UniqueConstraint("recordType", "recordId", "field"),
    prefix="Secr",
    seen=Seen.server(),
    not_figures="credentials; no figure reads them",
    sortings={"default": ("createdAt", "id")},
)

TaskRun = exception(
    "TaskRun",
    "work state: a background task's last run (§4.4.4)",
    Column("name", Text, primary_key=True),
    Column("startedAt", UtcTimestamp, nullable=False),
    Column("finishedAt", UtcTimestamp),
    Column("error", Text),
    seen=Seen.server(),
    not_figures="the background tasks' work state",
    sortings={"default": ("name",)},
)

# The data version (docs/schema.md §8): one row, moved on by a trigger on every write to a table
# figures are worked out from, inside the writing transaction, so a reader's snapshot holds the
# version of exactly the data it reads. A budget's months are kept under it (S7.3.10).
DataVersion = exception(
    "DataVersion",
    "a counter: one row, never deleted (§4.4.4)",
    Column("name", Text, primary_key=True),
    Column("version", Integer, nullable=False),
    seen=Seen.server(),
    not_figures="the counter itself",
    sortings={"default": ("name",)},
)

# The outbox (S16.2, S19.7.3): every email, in the database, which is encrypted, as the name of
# Courier's template and its values. With an SMTP host, waiting, with its tries, until it is sent
# or fails (refused outright, or its link expired, a day for one with no link); a sent or failed
# one keeps only its recipient, template, when and the SMTP server's reply or the error, and is
# deleted a week after. With none, kept, Courier's whole message beside it once a paired Courier
# wrote it, for Open, and deleted, its message and values cleared, when its link expires. The
# server keeps none of its words: Settings › Email lists it by its template's kind (S19.7.3.4).
QueuedEmail = record(
    "QueuedEmail",
    "Email",
    Column("recipient", Text, nullable=False),
    Column("template", Text, nullable=False),  # Courier's template it is (S19.7.3)
    # its values, in JSON, while it waits; none once sent or failed
    Column("templateValues", Text),
    Column("state", Text, nullable=False, server_default=text("'waiting'")),
    Column("tries", Integer, nullable=False, server_default=text("0")),
    Column("queuedAt", UtcTimestamp, nullable=False),
    Column("expiresAt", UtcTimestamp, nullable=False),  # when its link stops working
    Column("triedAt", UtcTimestamp),  # the last try that failed for a reason that passes
    Column("sentAt", UtcTimestamp),
    Column("failedAt", UtcTimestamp),
    Column("reply", Text),  # the SMTP server's reply to it, as Courier passed it on
    # The last try's error, or why it failed, or why Courier refused it kept (S17.3.11).
    *said("error"),
    # Kept: the message whole (RFC 5322) as Courier wrote it, for Open (S19.7.3.4).
    Column("eml", Text),
    CheckConstraint("state IN ('waiting', 'kept', 'sent', 'failed')", name="state"),
    CheckConstraint("(state = 'sent') = (sentAt IS NOT NULL)", name="sent"),
    CheckConstraint("(state = 'failed') = (failedAt IS NOT NULL)", name="failed"),
    CheckConstraint("tries >= 0", name="tries"),
    Index("ix_QueuedEmail_queuedAt", "queuedAt"),
    seen=Seen.admin(),
    not_figures="the outbox: emails, never figures",
    sortings={"default": ("queuedAt", "id")},
)
