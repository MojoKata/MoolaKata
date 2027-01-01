"""Asking the price sources (requirements S4.4, S19.7.1): what the daily refresh and the
Watchlist's quotes have in common. Each instrument has its sources in their order of preference;
they are asked in rounds, each source once a round for every instrument at it, in batches, so a
source Courier fetches is called once for many symbols. An answer moves an instrument on to its
next source or ends it, as the caller decides; what a source's limits hold back waits for them
when they allow more within five minutes, and is set aside for the rest of the run past that
(S4.4); a source whose call fails is failed for the rest of the run."""

import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from time import monotonic

from .. import words
from ..store.entities.prices import PriceSource
from ..tasks import LONGEST_WAIT, RECHECK, Later, Stopping, TaskContext
from .base import SOURCES, Intraday, NotListed, Ref, SourceError, TickerSource

log = logging.getLogger("moolakata.prices")

# Symbols in one call to Courier: a tuning value, well inside what its job takes (S19.7.1).
BATCH = 50  # pragma: no mutate
# A source's answer that could not be read: its words the table's, an entry (S17.3.11).
UNREAD = words.entry("reason.price-unread")


@dataclass(frozen=True)
class Ask:
    """One instrument asked of a source: its id, its symbol and class as the source knows them,
    and for closes the days wanted."""

    key: str
    symbol: str
    cls: str
    start: dt.date | None = None
    end: dt.date | None = None


@dataclass
class Got:
    """A source's answer for one instrument (S19.7.1): `ok` with its closes or its quote;
    `not-listed` or `no-close` (S4.2.2); `limited`, with the seconds until its limits allow more;
    `unasked`, not reached in the call's time; or `failed`, with why: an entry of the table's
    (S17.3.11)."""

    outcome: str
    closes: list[tuple[dt.date, Decimal]] = field(default_factory=list)
    quote: Intraday | None = None
    seconds: float = 0.0
    error: dict | None = None


class LocalAsk:
    """A source that answers here, making no call (dev mode's stub)."""

    def __init__(self, source: TickerSource) -> None:
        self.source = source

    def ask(self, want: str, asks: list[Ask]) -> dict[str, Got]:
        out: dict[str, Got] = {}
        name = self.source.name
        for n, a in enumerate(asks):
            ref = Ref(a.key, a.symbol, a.cls)
            try:
                if want == "quote":
                    q = self.source.intraday(ref)
                    out[a.key] = Got("ok", quote=q) if q is not None else Got("no-close")
                else:
                    assert a.start is not None and a.end is not None
                    closes = self.source.history(ref, a.start, a.end)
                    out[a.key] = Got("ok", closes=closes) if closes else Got("no-close")
            except Stopping:
                raise
            except Later as e:
                # Held back by its limits: this one and the rest of the call, as Courier answers.
                for rest in asks[n:]:
                    out[rest.key] = Got("limited", seconds=e.seconds)
                break
            except NotListed as e:
                out[a.key] = Got("not-listed", error=e.entry)
            except SourceError as e:
                out[a.key] = Got("failed", error=e.entry)
            except Exception as e:
                doing = "to quote" if want == "quote" else "for"
                log.warning("%s failed %s %s: %r", name, doing, a.symbol, e)
                out[a.key] = Got("failed", error=UNREAD)
        return out


def build(server, src: PriceSource):
    """A source ready to ask: Courier's, for one it fetches (S19.7.1), else one that answers
    here."""
    cls = SOURCES[src.name]
    if cls.courier:
        from .courier import CourierAsk

        return CourierAsk(server, cls)
    return LocalAsk(cls())


Answered = Callable[[Ask, PriceSource, Got], bool]


def ask_all(server, ctx: TaskContext | None, want: str,
            items: list[tuple[Ask, list[PriceSource]]], answered: Answered,
            passed: Callable[[Ask, PriceSource], None] = lambda a, s: None,
            later: dict[str, float] | None = None, built: dict | None = None) -> None:  # fmt: skip
    """Each item asked of its sources in turn until `answered` says it is done. `passed` is told
    of a source passed over because it is set aside; `later` holds the sources set aside, with
    the seconds until their limits allow more, for the caller to run again then (S4.4)."""
    later = {} if later is None else later
    built = {} if built is None else built
    at = [0] * len(items)
    left = set(range(len(items)))
    retry: dict[str, float] = {}  # a source's limits allow more at this moment (monotonic)
    failed: dict[str, str] = {}  # a source whose call failed, and why, for the rest of the run
    while left:
        if ctx:
            ctx.check()
        groups: dict[str, list[int]] = {}
        sources: dict[str, PriceSource] = {}
        for i in sorted(left):
            ask, candidates = items[i]
            while at[i] < len(candidates) and candidates[at[i]].id in later:
                passed(ask, candidates[at[i]])
                at[i] += 1
            if at[i] >= len(candidates):
                left.discard(i)
                continue
            src = candidates[at[i]]
            groups.setdefault(src.id, []).append(i)
            sources[src.id] = src
        if not groups:
            return
        now = monotonic()
        ready = [sid for sid in groups if retry.get(sid, 0.0) <= now]
        if not ready:
            # Every source asked waits on its limits, each for less than five minutes.
            assert ctx is not None  # only a task waits
            wait = min(retry[sid] for sid in groups) - now
            if ctx.stop.wait(min(wait, RECHECK)):
                raise Stopping
            continue
        for sid in ready:
            src = sources[sid]
            for first in range(0, len(groups[sid]), BATCH):
                if sid in later or retry.get(sid, 0.0) > monotonic():
                    break  # held back: the rest of its batches wait with it
                if ctx:
                    ctx.check()
                chunk = groups[sid][first : first + BATCH]
                _one_call(server, ctx, want, items, chunk, src, answered, at, left, later,
                          retry, failed, built)  # fmt: skip


def _one_call(server, ctx, want, items, chunk, src, answered, at, left, later, retry, failed,
              built) -> None:  # fmt: skip
    sid = src.id
    got: dict[str, Got] = {}
    if sid not in failed:
        try:
            if sid not in built:
                built[sid] = build(server, src)
            got = built[sid].ask(want, [items[i][0] for i in chunk])
        except Stopping:
            raise
        except SourceError as e:
            failed[sid] = e.entry
        except Exception as e:
            log.warning("%s failed: %r", src.name, e)
            failed[sid] = UNREAD
    held: float | None = None
    moved = False
    for i in chunk:
        ask = items[i][0]
        g = Got("failed", error=failed[sid]) if sid in failed else got.get(ask.key, Got("unasked"))
        if g.outcome == "unasked":
            continue
        if g.outcome == "limited":
            held = g.seconds if held is None else min(held, g.seconds)
            continue
        moved = True
        if answered(ask, src, g):
            left.discard(i)
        else:
            at[i] += 1
    if held is not None:
        # A run that would wait more than five minutes sets the source aside (S4.4); a call
        # outside a task waits for nothing.
        if ctx is None or held > LONGEST_WAIT:
            later[sid] = held
        else:
            retry[sid] = monotonic() + held
    elif not moved:
        # Nothing answered and nothing held back: asked again it would answer the same.
        failed[sid] = "Courier answered none of what it was asked"
