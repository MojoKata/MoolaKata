import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from ...ids import new_id
from . import Record, SoftDeleted, _now


@dataclass(kw_only=True, eq=False)
class Receipt(Record):
    id: str
    ownerId: str
    fileName: str
    mediaType: str
    size: int
    sha256: str
    fileId: str
    thumbnail: bytes | None = None
    date: dt.date | None = None
    amount: Decimal | None = None
    tax: Decimal | None = None
    payee: str | None = None
    notes: str | None = None
    readStatus: str = "waiting"
    readError: str | None = None
    readMethod: str | None = None
    readEngine: str | None = None
    readAt: dt.datetime | None = None
    text: str | None = None
    suggested: str = "{}"
    filled: str = "[]"
    scanTotal: Decimal | None = None
    totalChecked: bool | None = None
    keep: bool = False
    filePrunedAt: dt.datetime | None = None
    filePrunedById: str | None = None
    versionBackEnd: int = 1  # the reader's writes, counted (schema.md §2)


@dataclass(kw_only=True, eq=False)
class ReceiptLine(Record):
    id: str = field(default_factory=lambda: new_id("RcLin"))
    receiptId: str
    position: int
    description: str
    quantity: Decimal = Decimal(1)
    unitPrice: Decimal | None = None
    amount: Decimal
    fromReading: bool = False
    splitId: str | None = None


@dataclass(kw_only=True, eq=False)
class ReceiptTag(SoftDeleted):
    receiptId: str
    tagId: str
    createdAt: dt.datetime = field(default_factory=_now)


@dataclass(kw_only=True, eq=False)
class ReceiptLink(Record):
    id: str = field(default_factory=lambda: new_id("RcLnk"))
    receiptId: str
    kind: str
    itemId: str
    linkedById: str
    statement: bool = False  # on an account: one of its statements (S14.10.1.2)
