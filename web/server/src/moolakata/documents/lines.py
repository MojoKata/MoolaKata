"""A receipt's lines (requirements S9.8.9): whether they add up, what uses each one (a part of a
split, gifts' costs), the category a description last went to at a merchant, and what a
re-reading replaces (S9.8.6)."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import false, func, select
from sqlalchemy.orm import Session

from .. import clock
from ..ids import SYSTEM
from ..store.entities.accounts import Split, Transaction
from ..store.entities.documents import Document, DocumentLine
from ..store.entities.education import Gift, GiftLine
from ..store.sortings import ordered
from .parser import Line


def adds_up(amounts: Iterable[Decimal], tax: Decimal | None, total: Decimal | None) -> bool | None:
    """Whether the lines and the tax add up to the document's amount (S9.8.9.3): none without
    lines, as a document with none has no flag; not without an amount to add up to."""
    amounts = list(amounts)
    if not amounts:
        return None
    return total is not None and sum(amounts, Decimal(0)) + (tax or Decimal(0)) == total


def of(s: Session, document_id: str) -> list[DocumentLine]:
    """A document's live lines, in their places on it."""
    return list(
        s.scalars(
            ordered(
                select(DocumentLine).where(
                    DocumentLine.documentId == document_id, DocumentLine.deleted == false()
                ),
                "default",
            )
        )
    )


@dataclass
class Use:
    """What uses a line: the live part of a split it went into, and the live gifts whose cost
    it is part of, with how many of it each."""

    split: Split | None = None
    gifts: list[tuple[Gift, Decimal]] = field(default_factory=list)

    @property
    def any(self) -> bool:
        return self.split is not None or bool(self.gifts)

    @property
    def given(self) -> Decimal:
        """How many of it gifts use."""
        return sum((q for _, q in self.gifts), Decimal(0))


def uses(s: Session, lines: list[DocumentLine]) -> dict[str, Use]:
    """Per line, what uses it: a part deleted, or of a deleted transaction, frees its lines,
    as a deleted gift does (schema.md §6.4). `s` reads as the server, so a use the reader
    can't see still counts (what is left of a line is the same for everyone)."""
    out = {ln.id: Use() for ln in lines}
    splits = {ln.splitId for ln in lines if ln.splitId}
    if splits:
        live = {
            sp.id: sp
            for sp in s.scalars(
                select(Split)
                .join(Transaction, Transaction.id == Split.transactionId)
                .where(
                    Split.id.in_(splits), Split.deleted == false(), Transaction.deleted == false()
                )
            )
        }
        for ln in lines:
            if ln.splitId in live:
                out[ln.id].split = live[ln.splitId]
    if lines:
        for gl, g in s.execute(
            ordered(
                select(GiftLine, Gift)
                .join(Gift, Gift.id == GiftLine.giftId)
                .where(
                    GiftLine.lineId.in_(list(out)),
                    GiftLine.deleted == false(),
                    Gift.deleted == false(),
                ),
                "default",
                model=GiftLine,
            )
        ):
            out[gl.lineId].gifts.append((g, gl.quantity))
    return out


def free_detached(s: Session, user_id: str, gift_id: str) -> None:
    """A gift's lines of a document no longer kept with it are taken away with the document, so
    other gifts are offered them and a re-reading may replace them; the gift's cost stays as it
    was entered (S7.8.9.3)."""
    from ..store.entities.documents import DocumentLink

    kept = select(DocumentLink.documentId).where(
        DocumentLink.kind == "gift", DocumentLink.itemId == gift_id, DocumentLink.deleted == false()
    )
    for gl in s.scalars(
        ordered(
            select(GiftLine)
            .join(DocumentLine, DocumentLine.id == GiftLine.lineId)
            .where(
                GiftLine.giftId == gift_id,
                GiftLine.deleted == false(),
                DocumentLine.documentId.not_in(kept),
            ),
            "default",
            model=GiftLine,
        )
    ):
        gl.mark_deleted(user_id, clock.now())


def usual_category(s: Session, document: Document, description: str) -> str | None:
    """The category a line of this description last went to at this merchant (S9.8.9.4.1):
    a line of the same description, case aside, on another document of the same payee, by the
    category of the live part it went into, the latest part first."""
    if not document.payee:
        return None
    return s.scalar(
        ordered(
            select(Split.categoryId)
            .join(DocumentLine, DocumentLine.splitId == Split.id)
            .join(Document, Document.id == DocumentLine.documentId)
            .join(Transaction, Transaction.id == Split.transactionId)
            .where(
                func.lower(DocumentLine.description) == description.lower(),
                func.lower(Document.payee) == document.payee.lower(),
                DocumentLine.documentId != document.id,
                DocumentLine.deleted == false(),
                Document.deleted == false(),
                Split.deleted == false(),
                Transaction.deleted == false(),
                Split.categoryId.is_not(None),
            ),
            "latest first",
            model=Split,
        ).limit(1)
    )


def read_again(s: Session, r: Document, found: list[Line]) -> None:
    """A reading's lines (S9.8.6): a line still read from the receipt and used by nothing is
    replaced; one a person changed or added, or one in use, stays, and the reading's line at
    its place is left out."""
    have = of(s, r.id)
    used = uses(s, have)
    kept = set()
    for ln in have:
        if ln.fromReading and not used[ln.id].any:
            ln.mark_deleted(SYSTEM, clock.now())
        else:
            kept.add(ln.position)
    for place, line in enumerate(found):
        if place in kept:
            continue
        s.add(
            DocumentLine(
                documentId=r.id,
                position=place,
                description=line.description,
                quantity=line.quantity,
                unitPrice=line.unitPrice,
                amount=line.amount,
                fromReading=True,
            )
        )
