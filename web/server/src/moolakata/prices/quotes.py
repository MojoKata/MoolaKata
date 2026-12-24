"""Intraday quotes, for the Watchlist alone (requirements S4.4).

Through the day, every so often (Settings › Prices), each instrument on a Watchlist is quoted by
the enabled sources that quote with no key: CBOE's delayed quotes for stocks and ETFs while the
market is open on a trading day, and once more after it closes, Coinbase for coins at any hour.
A quote is the latest price only, replacing the one before, never kept as history or as a
close: holdings, net worth and charts stay on daily closes (S4.1). A quote that can't be taken
leaves the one before, which turns stale. A day the market never opens (a holiday) is learned
from the shares' quotes, and no share is asked again that day (S4.4.1).
"""

import datetime as dt
import logging
from zoneinfo import ZoneInfo

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from .. import clock, settings
from ..store.entities.accounts import Instrument
from ..store.entities.prices import PriceSource, Quote, WatchedInstrument
from ..store.entities.users import User
from ..store.sortings import ordered
from ..tasks import Later, Stopping, TaskContext
from . import refresh as pricing
from .base import SOURCES, Intraday, Ref, SourceError

log = logging.getLogger("moolakata.prices")
EASTERN = ZoneInfo("America/New_York")
OPENS, CLOSES = dt.time(9, 30), dt.time(16, 0)
# What is quoted: listed shares on the market's hours, coins at any hour. A mutual fund has a
# daily NAV only, and an option or a bond no quote here.
LISTED = frozenset({"equity", "etf"})
QUOTED = LISTED | {"crypto"}
# A share's first trade can come some minutes after the open: until then, its quote's earlier
# day's trade doesn't show the market shut.
FIRST_TRADES = dt.timedelta(minutes=15)
# The fund asked before the market counts as shut for a day (S4.4.1): traded so heavily that a
# quote with no trade today means the market never opened, not a share halted or thin.
REFERENCE = "SPY"


def market_open(at: dt.datetime) -> bool:
    """Whether the US market is open: 9:30 AM to 4:00 PM Eastern, Monday to Friday."""
    t = at.astimezone(EASTERN)
    return t.weekday() < 5 and OPENS <= t.time() < CLOSES


def market_time(start: dt.datetime, end: dt.datetime) -> dt.timedelta:
    """How much of the time from start to end the market was open."""
    out = dt.timedelta(0)
    if end <= start:
        return out
    day = start.astimezone(EASTERN).date()
    last = end.astimezone(EASTERN).date()
    while day <= last:
        if day.weekday() < 5:
            lo = max(start, dt.datetime.combine(day, OPENS, EASTERN))
            hi = min(end, dt.datetime.combine(day, CLOSES, EASTERN))
            if hi > lo:
                out += hi - lo
        day += dt.timedelta(days=1)
    return out


def day_of(cls: str, at: dt.datetime) -> dt.date:
    """The market day a quote belongs to, as its closes are dated: a coin's in UTC, as its
    daily candles close (S4.3); a share's in Eastern time."""
    return at.astimezone(dt.UTC if cls == "crypto" else EASTERN).date()


def opened(at: dt.datetime, delay: int) -> dt.datetime:
    """When a share's delayed quote, taken on at's day, carries that day's trades if the market
    opened: its open, the source's delay, and a while for a share's first trade."""
    day = at.astimezone(EASTERN).date()
    return dt.datetime.combine(day, OPENS, EASTERN) + dt.timedelta(minutes=delay) + FIRST_TRADES


def shows_closed(q: Quote) -> bool:
    """Whether a share's quote shows the market never opened on the day it was taken (a holiday,
    an unplanned close): taken on a weekday once that day's trades would show, it carries a
    trade from an earlier day."""
    taken = q.fetchedAt.astimezone(EASTERN)
    return (
        taken.weekday() < 5
        and q.fetchedAt >= opened(q.fetchedAt, q.delayMinutes)
        and day_of("equity", q.quotedAt) < taken.date()
    )


def closed_on(kept: list[Quote], day: dt.date) -> bool:
    """Whether the shares' quotes taken on a day show the market shut all of it: one carries an
    earlier day's trade and none that day's, so that a share that hasn't traded (a halt)
    doesn't shut it for the rest."""
    taken = [q for q in kept if day_of("equity", q.fetchedAt) == day]
    return any(shows_closed(q) for q in taken) and not any(
        day_of("equity", q.quotedAt) == day for q in taken
    )


def shut_days(s: Session, words: dict[dt.date, bool | None]) -> set[dt.date]:
    """The days the share market counts as shut, from every share's quote kept: SPY's word
    where it was asked (`reference`), else what the watched shares' quotes show (`closed_on`)."""
    kept = list(
        s.scalars(
            ordered(
                select(Quote)
                .join(Instrument, Instrument.id == Quote.instrumentId)
                .where(Instrument.instrumentClass.in_(LISTED)),
                "default",
            )
        )
    )
    days = {day_of("equity", q.fetchedAt) for q in kept if shows_closed(q)}
    return {
        d for d in days if words.get(d) is True or (words.get(d) is None and closed_on(kept, d))
    }


def is_stale(
    cls: str, q: Quote, now: dt.datetime, every: dt.timedelta, shut: set[dt.date] | None = None
) -> bool:
    """A quote is stale once older than the interval it is taken at, and its source's delay: a
    coin's by the clock, a share's by the market's open hours alone, as none is taken while it
    is closed (S4.7). It is as current as when it was taken, less that delay: a share that
    hasn't traded since, as after an early close, is no older for it; and a day the market was
    shut (`shut_days`; without them, a day its own quote shows shut) counts for none."""
    delay = dt.timedelta(minutes=q.delayMinutes)
    since = max(q.quotedAt, q.fetchedAt - delay)
    if cls == "crypto":
        return now - since > every + delay
    day = q.fetchedAt.astimezone(EASTERN).date()
    if shows_closed(q) and (shut is None or day in shut):
        since = max(since, dt.datetime.combine(day, CLOSES, EASTERN))
    return market_time(since, now) > every + delay


def due(cls: str, q: Quote | None, now: dt.datetime, closed: bool = False) -> bool:
    """Whether an instrument is quoted on this run: a coin always; a share while the market is
    open, and once after it closes for the day's last price, when its source's delay has
    reached the close; neither on a day the quotes show the market shut."""
    if cls == "crypto":
        return True
    if closed:
        return False
    if market_open(now):
        return True
    t = now.astimezone(EASTERN)
    shut = dt.datetime.combine(t.date(), CLOSES, EASTERN)
    if t.weekday() >= 5 or now < shut:
        return False
    return q is None or q.fetchedAt < shut + dt.timedelta(minutes=q.delayMinutes)


def quoting(sources: list[PriceSource], cls: str) -> list[PriceSource]:
    """The enabled sources that quote a class through the day with no key, in its order of
    preference (S4.2.3)."""
    return [
        r
        for r in pricing.for_class(sources, cls)
        if SOURCES[r.name].quote_delay is not None and not SOURCES[r.name].needs_key
    ]


def watched(s: Session) -> dict[str, set[str]]:
    """Each instrument on a live Watchlist of a live user, and who watches it."""
    out: dict[str, set[str]] = {}
    rows = s.execute(
        ordered(
            select(WatchedInstrument.instrumentId, WatchedInstrument.userId)
            .join(User, User.id == WatchedInstrument.userId)
            .join(Instrument, Instrument.id == WatchedInstrument.instrumentId)
            .where(
                WatchedInstrument.deleted == false(),
                User.deleted == false(),
                Instrument.deleted == false(),
            ),
            "default",
            model=WatchedInstrument,
        )
    )
    for iid, uid in rows:
        out.setdefault(iid, set()).add(uid)
    return out


def interval(s: Session) -> dt.timedelta:
    return settings.span(s, "watchlistQuoteMinutes")


def reference(
    server, sources, built: dict, later: set, now: dt.datetime, spy, ctx
) -> tuple[bool | None, tuple[Intraday, str, int] | None]:
    """SPY's word on whether the share market is shut today (S4.4.1), asked once a day of the
    first enabled source that quotes a fund with no key (CBOE's delayed quotes), and kept in
    memory: True when its quote carries an earlier day's trade, False when today's, None when
    it couldn't be had. Also the quote it gave, with its source and delay."""
    words = server.market_days
    today = day_of("equity", now)
    if today in words:
        return words[today], None
    words.clear()  # only today's word is kept
    word, got = None, None
    for src in quoting(sources, "etf")[:1]:
        try:
            # Asked before any instrument of the run: nothing is built or set aside yet.
            built[src.id] = pricing.build(server, src, ctx)
            q = built[src.id].intraday(Ref(spy.id if spy else "", REFERENCE, "etf"))
        except Stopping:
            raise
        except Later:
            later.add(src.id)
            q = None
        except Exception as e:
            if not isinstance(e, SourceError):
                log.warning("%s failed to quote %s: %r", src.name, REFERENCE, e)
            q = None
        if q is not None:
            delay = SOURCES[src.name].quote_delay
            assert delay is not None  # only a source with a delay quotes
            seen = Quote(instrumentId="", price=q.price, quotedAt=q.at, source=src.name,
                         delayMinutes=delay, fetchedAt=now)  # fmt: skip
            word, got = shows_closed(seen), (q, src.name, delay)
    words[today] = word
    return word, got


def refresh(server, ctx: TaskContext | None = None) -> dict:
    """Quote what the Watchlists hold that is due, replacing each quote taken; a quote nobody
    watches any more goes."""
    now = clock.now()
    with server.db.read(unscoped="prices.quotes: refresh") as s:
        sources = pricing.enabled(s, server.config.dev)
        watchers = watched(s)
        insts = list(
            s.scalars(
                ordered(select(Instrument).where(Instrument.id.in_(list(watchers))), "default")
            )
        )
        have = {q.instrumentId: q for q in s.scalars(ordered(select(Quote), "default"))}
    listed = {i.id for i in insts if i.instrumentClass in LISTED}
    taken: dict[str, tuple[Intraday, str, int]] = {}
    built: dict = {}
    # Sources whose limits allow no call now: set aside for the rest of the run.
    later: set[str] = set()
    # A day the market never opens is learned from the shares' quotes, and SPY's (S4.4.1): no
    # share is asked again that day. Without SPY's word, the shares' decide.
    closed = closed_on([q for iid, q in have.items() if iid in listed], day_of("equity", now))
    if closed:
        spy = next((i for i in insts if i.symbol == REFERENCE and i.instrumentClass == "etf"), None)
        word, got = reference(server, sources, built, later, now, spy, ctx)
        closed = word is not False
        if got is not None and spy is not None:
            taken[spy.id] = got  # kept only as a Watchlist's own quote of SPY
    for inst in insts:
        if ctx:
            ctx.check()
        cls = inst.instrumentClass
        if inst.id in taken or cls not in QUOTED or not due(cls, have.get(inst.id), now, closed):
            continue
        ref = Ref(inst.id, inst.symbol, cls)
        for src in quoting(sources, cls):
            if src.id in later:
                continue
            try:
                if src.id not in built:
                    built[src.id] = pricing.build(server, src, ctx)
                q = built[src.id].intraday(ref)
            except Stopping:
                raise
            except Later:
                later.add(src.id)
                continue
            except Exception as e:
                # A failed quote leaves the one before, which turns stale (S4.7).
                if not isinstance(e, SourceError):
                    log.warning("%s failed to quote %s: %r", src.name, inst.symbol, e)
                continue
            if q is not None:
                delay = SOURCES[src.name].quote_delay
                assert delay is not None  # only a source with a delay quotes
                taken[inst.id] = (q, src.name, delay)
                break
    with server.db.tx(unscoped="prices.quotes: refresh") as s:
        rows = {q.instrumentId: q for q in s.scalars(ordered(select(Quote), "default"))}
        for iid, (q, source, delay) in taken.items():
            row = rows.get(iid)
            if row is None:
                s.add(
                    Quote(
                        instrumentId=iid, price=q.price, quotedAt=q.at, source=source,
                        delayMinutes=delay, fetchedAt=now,
                    )
                )  # fmt: skip
            else:
                row.price, row.quotedAt, row.source = q.price, q.at, source
                row.delayMinutes, row.fetchedAt, row.updatedAt = delay, now, now
        gone = [iid for iid in rows if iid not in watchers]
        for iid in gone:
            s.delete(rows[iid])
    told = sorted({u for iid in taken for u in watchers[iid]})
    if told:
        # To the watchers alone: a quote is nobody else's concern (S12.6).
        server.events.publish("quotes", {"taken": len(taken)}, users=told)
    return {"quoted": len(taken), "removed": len(gone)}


def stored(s: Session, instrument_ids: list[str]) -> dict[str, Quote]:
    """The quote kept for each instrument that has one."""
    if not instrument_ids:
        return {}
    return {
        q.instrumentId: q
        for q in s.scalars(
            ordered(select(Quote).where(Quote.instrumentId.in_(instrument_ids)), "default")
        )
    }
