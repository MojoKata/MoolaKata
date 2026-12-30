"""Documents (requirements S9): each file encrypted on disk, written once; the database holds
what is known about it, its thumbnail, and what it is attached to."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    PrimaryKeyConstraint,
    Text,
    text,
)

from ..types import Cents, Day, Dec, UtcTimestamp
from ._base import AllOf, ByKind, Seen, Via, done_by, pairs, record, unique_live, versioned

BACK_END = versioned("versionBackEnd")

# A document's kinds (S9.9), in the order they are offered. Only a receipt is read for its
# fields and lines (S9.8); the kind decides which of a share's ticks sends it (S11.5.1).
KINDS = (
    "receipt",
    "statement",
    "contract",
    "correspondence",
    "appraisal",
    "certificate",
    "photo",
    "tax-form",
    "other",
)

Document = record(
    "Document",
    "Docmt",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("fileName", Text, nullable=False),
    Column("mediaType", Text, nullable=False),
    Column("size", Integer, nullable=False),
    # The plaintext's SHA-256: identical files are stored once, found by it, never by name.
    Column("sha256", Text, nullable=False),
    # documents/<fileId>.mkr: shared by every document with the same hash.
    Column("fileId", Text, nullable=False),
    # What it is (S9.9): set at upload, guessed there for one uploaded with Receipt(s)? off
    # (S9.9.1), changed by whoever changes the document.
    Column("kind", Text, nullable=False, server_default=text("'receipt'")),
    # Uploaded with Receipt(s)? off and no kind given: its first reading guesses its kind
    # (S9.9.1). A kind an upload names (an item's picker, S1.10.1) is kept, Other too.
    Column("guessKind", Boolean, nullable=False, server_default=text("0"), info=BACK_END),
    # Kept on its own, out of the inbox, seen by its owner and its shares (S9.10).
    Column("filed", Boolean, nullable=False, server_default=text("0")),
    Column("thumbnail", LargeBinary, info=BACK_END),
    Column("date", Day),
    Column("amount", Cents),
    # The tax it shows, which its lines and tax add up to its amount with (S9.8.9.3).
    Column("tax", Cents),
    Column("payee", Text),
    Column("notes", Text),
    # Reading it (S9.8): where it stands, how and with what it was read, the full text (also
    # in DocumentSearch for search), the suggested fields with their confidences, and which of
    # its fields still hold a suggestion rather than what a person typed. The reader's, which no
    # draft holds: counted by `versionBackEnd` (schema.md §2).
    Column("readStatus", Text, nullable=False, server_default=text("'waiting'"), info=BACK_END),
    Column("readError", Text, info=BACK_END),
    Column("readMethod", Text, info=BACK_END),
    Column("readEngine", Text, info=BACK_END),
    Column("readAt", UtcTimestamp, info=BACK_END),
    Column("text", Text, info=BACK_END),
    Column("suggested", Text, nullable=False, server_default=text("'{}'"), info=BACK_END),
    Column("filled", Text, nullable=False, server_default=text("'[]'"), info=BACK_END),
    # Its total checked against the scan of its page (S9.8.2.1.1): the scan's reading when it
    # disagrees with the text layer's (none when the scan reads no total), and whether a person
    # has confirmed the amount: none with nothing to check, false while waiting for them. The
    # scan's reading is the reader's; whether it is confirmed is the person's too, by `version`.
    Column("scanTotal", Cents, info=BACK_END),
    Column("totalChecked", Boolean),
    # Kept for ever, whatever its retention (S14.10.1.3).
    Column("keep", Boolean, nullable=False, server_default=text("0")),
    # Its file removed by file pruning (S14.10.5); the row and its links stay.
    Column("filePrunedAt", UtcTimestamp),
    Column("filePrunedById", Text, ForeignKey("User.id")),
    CheckConstraint(
        "\"readStatus\" IN ('off', 'waiting', 'reading', 'read', 'failed')", name="read_status"
    ),
    CheckConstraint('"scanTotal" IS NULL OR "totalChecked" IS NOT NULL', name="scan_total"),
    CheckConstraint("kind IN (" + ", ".join(f"'{k}'" for k in KINDS) + ")", name="kind"),
    done_by("filePrunedAt", "filePrunedById", "file_pruned_by"),
    CheckConstraint(
        "\"mediaType\" IN ('application/pdf', 'image/jpeg', 'image/png', 'image/webp', "
        "'image/heic')",
        name="media_type",
    ),
    Index("ix_Document_ownerId", "ownerId"),
    Index("ix_Document_sha256", "sha256"),
    # Shared as any item is (S9.6, S10.3), beside what it is kept with.
    seen=Seen.rule("document", "DcShr", creates="anyone"),
    # Moved by the reader's writes, so a person's draft saved against `version` isn't made
    # stale by a reading that keeps what they typed (S9.8.4, S13.8.6).
    counters=("versionBackEnd",),
    sortings={"default": ("-createdAt", "-id"), "oldest first": ("createdAt", "id")},
)

# A document's tags (S9.6.1): public ones the household's, private ones their user's (Tag).
DocumentTags = pairs(
    "DocumentTags",
    Column("documentId", Text, ForeignKey("Document.id", ondelete="CASCADE"), nullable=False),
    Column("tagId", Text, ForeignKey("Tag.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("documentId", "tagId"),
    sortings={"default": ("createdAt", "documentId", "tagId")},
)

# What a document is attached to (S9.3): transactions, an account (a statement kept as a
# document, S1.3.3, or another document of the account, `statement` telling them apart), a
# person (S10.10), a physical-asset item's photos and documents (S1.10.1), a 529's qualified
# expenses (S1.8.3), gifts (S7.8.1) and donations' acknowledgments (S8.9).
DocumentLink = record(
    "DocumentLink",
    "DcLnk",
    Column("documentId", Text, ForeignKey("Document.id", ondelete="CASCADE"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("itemId", Text, nullable=False),
    Column("linkedById", Text, ForeignKey("User.id"), nullable=False),
    # On an account: one of its statements, which an import or the connector keeps there, or
    # another document (a loan's closing disclosure), kept until the account closes
    # (S14.10.1.2).
    Column("statement", Boolean, nullable=False, server_default=text("0")),
    CheckConstraint(
        "kind IN ('transaction', 'account', 'person', 'item', 'expense', 'gift', 'donation')",
        name="kind",
    ),
    CheckConstraint("NOT statement OR kind = 'account'", name="statement"),
    Index("ix_DocumentLink_item", "kind", "itemId"),
    seen=Seen.rule(
        creates=AllOf(
            (
                Via(
                    "documentId",
                    refused=(
                        "document-read-only",
                        "That document is shared with you to read: it cannot be attached to "
                        "anything else.",
                    ),
                ),
                ByKind(
                    "kind",
                    "itemId",
                    (
                        ("transaction", "Transaction"),
                        ("account", "Account"),
                        ("person", "Person"),
                        ("item", "Item"),
                        ("expense", "QualifiedExpense"),
                        ("gift", "Gift"),
                        ("donation", "Donation"),
                    ),
                    refused=(
                        "read-only",
                        "Cannot attach a document to a record shared with you to read only.",
                    ),
                    missing=("not-found", "That is not there."),
                ),
            )
        )
    ),
    sortings={"default": ("createdAt", "id")},
)
unique_live(DocumentLink, "documentId", "kind", "itemId")

# A receipt's lines (S9.8.9): what it lists, one record each, read from it or a person's, and
# the part of a split each went into, which a re-reading leaves as it is (S9.8.6). The reader
# writes them in the background: counted (schema.md §2).
DocumentLine = record(
    "DocumentLine",
    "DcLin",
    Column("documentId", Text, ForeignKey("Document.id", ondelete="CASCADE"), nullable=False),
    # Its place on the document, in reading order: a re-reading's line at the place of one kept
    # is left out (S9.8.6).
    Column("position", Integer, nullable=False),
    Column("description", Text, nullable=False),
    Column("quantity", Dec, nullable=False, server_default=text("'1'")),
    Column("unitPrice", Cents),  # none where none is printed
    Column("amount", Cents, nullable=False),  # negative for a discount
    # Still as read from the receipt, rather than changed or added by a person.
    Column("fromReading", Boolean, nullable=False, server_default=text("0")),
    # The part of a split it went into (S9.8.9.4); a deleted part leaves it free again.
    Column("splitId", Text, ForeignKey("Split.id", ondelete="SET NULL")),
    CheckConstraint("position >= 0", name="position"),
    Index("ix_DocumentLine_documentId", "documentId", "position"),
    Index("ix_DocumentLine_splitId", "splitId"),
    seen=Seen.child("documentId"),
    sortings={"default": ("position", "createdAt", "id")},
)

# The full-text index of what was read (SQLite FTS5), kept by the reader, searched by the
# Documents screen. A virtual table, made by revision 0001 rather than declared here.
SEARCH = "DocumentSearch"


def is_search_table(name: str) -> bool:
    """FTS5's table and the shadow tables it keeps beside it."""
    return name == SEARCH or name.startswith(SEARCH + "_")
