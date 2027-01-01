"""The TickerSource interface (requirements S4.2.1, S4.2.2): what the server knows of each price
source, by what it declares, and how it is asked. A source fetched from the internet is MoolaKata
Courier's (`courier`): its code, its limits and its key live there, and the server asks Courier
for it (S19.7.1, `prices.courier`). A source that makes no call (typed prices, dev mode's stub)
answers here, through `history` and `intraday`."""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from ..said import Reason
from ..tasks import TaskError

SOURCES: dict[str, type[TickerSource]] = {}


class SourceError(Reason, TaskError):
    """A source's failure, said so Settings can show it (no keys, names or amounts): a reason
    of the table's, by its code and values (S17.3.11)."""


class NotListed(SourceError):
    """A source's answer that it does not know a symbol: the next source for the class is asked,
    and one no source knows is recorded so (S4.2.2)."""


@dataclass(frozen=True)
class Quote:
    price: Decimal
    asOf: dt.date


@dataclass(frozen=True)
class Intraday:
    """A quote through the day, for the Watchlist alone (S4.4): the latest price and when it
    traded, never kept as a close."""

    price: Decimal
    at: dt.datetime


@dataclass(frozen=True)
class Ref:
    """What a source needs to know about an instrument."""

    id: str
    symbol: str
    instrumentClass: str


class TickerSource:
    """A source of free, daily prices. It declares what it serves and under which terms."""

    name: ClassVar[str]
    label: ClassVar[str]
    classes: ClassVar[frozenset[str]]
    needs_key: ClassVar[bool] = False
    key_url: ClassVar[str | None] = None
    hosts: ClassVar[tuple[str, ...]] = ()
    terms: ClassVar[str] = ""
    terms_checked: ClassVar[dt.date | None] = None
    fetches: ClassVar[bool] = True  # false for sources that are typed, not fetched
    # Fetched by MoolaKata Courier, whose provider of the same name reads its answers (S19.7.1).
    courier: ClassVar[bool] = False
    # A source that quotes through the day with no key, and how many minutes its quotes lag
    # the market (S4.4); None for one that gives daily closes only.
    quote_delay: ClassVar[int | None] = None
    dev_only: ClassVar[bool] = False

    @classmethod
    def setting(cls) -> str:
        """The credential its key is sealed for Courier as (S19.6.1)."""
        return f"priceKey:{cls.name}"

    @classmethod
    def key_host(cls) -> str | None:
        """The host its key is sealed for, and bound to (S19.6.3): its first."""
        return cls.hosts[0] if cls.needs_key and cls.hosts else None

    def history(self, ref: Ref, start: dt.date, end: dt.date) -> list[tuple[dt.date, Decimal]]:
        """Daily closes from start to end, by market day: a source that answers here."""
        return []

    def intraday(self, ref: Ref) -> Intraday | None:
        """The latest price through the day, for a source with a `quote_delay`; None when it
        has none for the instrument."""
        return None


def register(cls: type[TickerSource]) -> type[TickerSource]:
    SOURCES[cls.name] = cls
    return cls
