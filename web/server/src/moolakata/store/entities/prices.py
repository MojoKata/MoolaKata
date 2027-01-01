import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from ...ids import new_id
from . import Kept, Record, _now


@dataclass(kw_only=True, eq=False)
class PriceSource(Record):
    id: str
    name: str
    enabled: bool = False
    preference: str = "{}"
    lastRunAt: dt.datetime | None = None
    lastOkAt: dt.datetime | None = None
    # Its last failure, a stored message (S17.3.11): code, values, the words made then.
    lastErrorCode: str | None = None
    lastErrorValues: str = "{}"
    lastErrorText: str | None = None
    createdById: str


@dataclass(kw_only=True, eq=False)
class Price(Record):
    id: str = field(default_factory=lambda: new_id("Price"))
    instrumentId: str
    date: dt.date
    close: Decimal
    source: str
    fetchedAt: dt.datetime = field(default_factory=_now)


@dataclass(kw_only=True, eq=False)
class TypedPrice(Record):
    id: str = field(default_factory=lambda: new_id("TyPrc"))
    instrumentId: str
    userId: str
    date: dt.date
    close: Decimal


@dataclass(kw_only=True, eq=False)
class WatchedInstrument(Record):
    id: str = field(default_factory=lambda: new_id("Watch"))
    userId: str
    instrumentId: str


@dataclass(kw_only=True, eq=False)
class Quote(Kept):
    id: str = field(default_factory=lambda: new_id("Quote"))
    instrumentId: str
    price: Decimal
    quotedAt: dt.datetime
    source: str
    delayMinutes: int
    fetchedAt: dt.datetime = field(default_factory=_now)
