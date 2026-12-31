"""A price provider (requirements S4.2, S19.7.1): Courier's code for one price source, its hosts,
its rate limits, whether it needs a key, and how its answers are read. Every answer is read here,
never by the server, which takes only the plain shape the prices job makes of it.

A provider's calls go through `Fetch`, which holds them to the job's hosts (the guard's client),
to the provider's limits as the store keeps them (so a restart keeps to them, S19.4.1), and to
the job's time, so Courier answers within a minute and never waits on a limit."""

import datetime as dt
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from .. import texts

PROVIDERS: dict[str, type[Provider]] = {}


class SourceError(Exception):
    """A provider's failure, by its code and values, its words Courier's table's (S17.3.11), so
    Settings can show it: never a key, never an amount."""

    def __init__(self, reason: str, **values) -> None:
        self.reason = reason
        self.values = values
        super().__init__(texts.text(reason, values))


class NotListed(SourceError):
    """The source does not list the symbol, so the server asks the next one (S4.2.2)."""


class Limited(Exception):
    """The provider's limits allow no call now: `until`, when they allow one (Unix seconds)."""

    def __init__(self, until: float) -> None:
        super().__init__(until)
        self.until = until


class OutOfTime(Exception):
    """The job's time is spent: what is left is answered as not asked, for the server to ask
    again."""


@dataclass(frozen=True)
class Ref:
    symbol: str
    cls: str


class Fetch:
    """A provider's way out: one GET at a time through the job's client, each counted against
    the provider's limits before it is made, none started once the job's time is spent."""

    def __init__(
        self,
        client,
        take: Callable[[], float | None],
        now: Callable[[], float],
        budget: float,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self._take = take
        self._now = now
        self._monotonic = monotonic
        self._ends = monotonic() + budget

    def now(self) -> dt.datetime:
        return dt.datetime.fromtimestamp(self._now(), dt.UTC)

    def get(self, url: str, headers: dict | None = None) -> tuple[int, bytes]:
        if self._monotonic() >= self._ends:
            raise OutOfTime
        until = self._take()
        if until is not None:
            raise Limited(until)
        r = self.client.get(url, headers=headers or {})
        return r.status_code, r.content


def register(cls: type[Provider]) -> type[Provider]:
    PROVIDERS[cls.name] = cls
    return cls


class Provider:
    """One price source's code. `closes` and, for a source that quotes through the day,
    `quote` read its answers; the job turns them into the plain shape."""

    name: ClassVar[str]
    label: ClassVar[str]
    classes: ClassVar[frozenset[str]]
    hosts: ClassVar[tuple[str, ...]]
    # Calls per window, as (calls, seconds): Tiingo's 50 an hour and 1,000 a day.
    limits: ClassVar[tuple[tuple[int, float], ...]] = ()
    needs_key: ClassVar[bool] = False
    # How many minutes its quotes lag the market; None for one that gives daily closes only.
    quote_delay: ClassVar[int | None] = None

    def __init__(self, fetch: Fetch, key: str | None) -> None:
        self.fetch = fetch
        self.key = key

    @classmethod
    def setting(cls) -> str:
        """The setting its key is filed under, sealed for its host (S19.6)."""
        return f"priceKey:{cls.name}"

    @classmethod
    def key_host(cls) -> str:
        """The host its key is sent to, and bound to (S19.6.3)."""
        return cls.hosts[0]

    def now(self) -> dt.datetime:
        return self.fetch.now()

    def today(self) -> dt.date:
        return self.now().date()

    def closes(self, ref: Ref, start: dt.date, end: dt.date) -> list[tuple[dt.date, Decimal]]:
        """Daily closes from start to end, by market day."""
        raise NotImplementedError

    def latest(self, ref: Ref) -> list[tuple[dt.date, Decimal]]:
        """The latest close, from the last ten days' (S19.7.1)."""
        today = self.today()
        found = self.closes(ref, today - dt.timedelta(days=10), today)
        return found[-1:]

    def quote(self, ref: Ref) -> tuple[Decimal, dt.datetime] | None:
        """The latest price through the day and when it traded, in UTC; None when it has none
        for the symbol."""
        return None

    def get_json(self, url: str, headers: dict | None = None, not_listed: tuple[int, ...] = ()):
        """A JSON answer, its prices as the source wrote them, never through a float (S14.3);
        None for a 404 that does not mean the symbol is not listed."""
        try:
            status, body = self.fetch.get(url, headers)
        except Limited, OutOfTime:
            raise
        except Exception as e:
            raise SourceError(
                "source-unreached", source=self.label, kind=type(e).__name__
            ) from None
        if status in not_listed:
            raise NotListed("source-not-listed", source=self.label)
        if status in (401, 403):
            raise SourceError("source-key-refused", source=self.label, status=status)
        if status == 404:
            return None
        if status == 429:
            raise SourceError("source-limit-reached", source=self.label)
        if status >= 400:
            raise SourceError("source-answered", source=self.label, status=status)
        try:
            return json.loads(body, parse_float=Decimal)
        except ValueError:
            raise SourceError("source-not-json", source=self.label) from None
