"""The Watchlist (requirements S12.2.12): the instruments a user follows without holding them,
their own alone, each with its price (a quote through the day where a source gives one with no
key, else its last close, S4.4), its day's and year's change and its last 30 days. An entry is
a record of the save (`Watch`), added by its symbol and removed; it is never changed."""

import datetime as dt
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Request
from sqlalchemy import false, select

from .. import clock, settings, valuation
from ..errors import Problem, refuse
from ..prices import SOURCES
from ..prices import quotes as quoting
from ..prices import refresh as pricing
from ..store.entities.accounts import Instrument
from ..store.entities.prices import Price, WatchedInstrument
from ..store.repos import ledger as repo
from ..store.sortings import ordered
from . import save
from .conventions import ExactRoute, Model, Quantity, Ratio
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["watchlist"])

# What may be watched: what has a price of its own. Cash and money-market funds are held at
# $1.00, an option is watched through its underlying (S4.4).
WATCHABLE = frozenset({"equity", "etf", "mutual-fund", "crypto", "metal"})
SPARK_DAYS = 30
CENT = Decimal("0.01")
# How far before a year back the close history reaches to find the close a year back (S4.3):
# a window chosen here, no requirement's.
CLOSE_REACH = dt.timedelta(days=10)


class WatchedOut(Model):
    id: str
    version: int
    instrumentId: str
    symbol: str
    name: str | None
    instrumentClass: str
    # What the row's price is: a quote through the day, the last close, or none yet.
    priceKind: Literal["quote", "close"] | None
    price: Quantity | None
    # A quote's time and its source's delay in minutes; a close's market day.
    quotedAt: dt.datetime | None
    delayMinutes: int | None
    closeDate: dt.date | None
    source: str | None  # the source's label
    stale: bool
    # Percent, to the hundredth: the price against the last close before its day, and against
    # the close a year back.
    dayChange: Ratio | None
    yearChange: Ratio | None
    # The last 30 days' closes, oldest first, and the quote after them.
    spark: list[Quantity]
    # No enabled source knew its symbol at the last daily refresh (S4.2.2).
    unknownSymbol: bool


class WatchlistView(Model):
    items: list[WatchedOut]
    # How often quotes are taken (Settings › Prices), in minutes; whether any enabled source
    # quotes with no key, so that the Watchlist has quotes at all.
    quoteMinutes: int
    quoting: bool


class WatchRecord(Model):
    """An entry as the Watchlist's Add makes it: a symbol, and whether it names a coin (a coin
    and a listed share may share a ticker, S2.1)."""

    symbol: str
    coin: bool = False


def _change(price: Decimal, base: Decimal | None) -> Decimal | None:
    if base is None or base <= 0:
        return None
    return ((price - base) / base * 100).quantize(CENT)


def _label(name: str | None) -> str | None:
    return SOURCES[name].label if name in SOURCES else name


def rows(s, user_id: str, words: dict) -> list[WatchedOut]:
    """The user's Watchlist in the order it was added, each entry with its figures; `words`
    is SPY's word on the days the market may have been shut (prices.quotes.reference)."""
    entries = list(
        s.scalars(
            ordered(
                select(WatchedInstrument).where(
                    WatchedInstrument.userId == user_id, WatchedInstrument.deleted == false()
                ),
                "default",
            )
        )
    )
    ids = [w.instrumentId for w in entries]
    insts = {
        i.id: i
        for i in s.scalars(ordered(select(Instrument).where(Instrument.id.in_(ids)), "default"))
    }
    now, today = clock.now(), clock.today()
    year_ago = today - dt.timedelta(days=365)
    history = pricing.close_history(s, ids, year_ago - CLOSE_REACH, today)
    kept = quoting.stored(s, ids)
    every = quoting.interval(s)
    shut = quoting.shut_days(s, words)
    out = []
    for w in entries:
        inst = insts[w.instrumentId]
        cls = inst.instrumentClass
        closes = history.get(inst.id, [])
        last = closes[-1] if closes else None
        q = kept.get(inst.id)
        # A quote shows until its day's close is stored, which replaces it (S4.4).
        quoted = q is not None and (last is None or quoting.day_of(cls, q.quotedAt) > last[0])
        price = base = None
        source = None
        stale = False
        if quoted:
            assert q is not None
            price, base = q.price, (last[1] if last else None)
            source = _label(q.source)
            stale = quoting.is_stale(cls, q, now, every, shut)
        elif last is not None:
            price, base = last[1], (closes[-2][1] if len(closes) > 1 else None)
            source = _label(
                s.scalars(
                    select(Price.source).where(
                        Price.instrumentId == inst.id,
                        Price.date == last[0],
                        Price.deleted == false(),
                    )
                ).first()
            )
            stale = valuation.is_stale(cls, last[0], today)
        before = [c for d, c in closes if d <= year_ago]
        spark = [c for d, c in closes if d > today - dt.timedelta(days=SPARK_DAYS)]
        out.append(
            WatchedOut(
                id=w.id,
                version=w.version,
                instrumentId=inst.id,
                symbol=inst.symbol,
                name=inst.name,
                instrumentClass=cls,
                priceKind="quote" if quoted else "close" if last else None,
                price=price,
                quotedAt=q.quotedAt if quoted and q else None,
                delayMinutes=q.delayMinutes if quoted and q else None,
                closeDate=last[0] if last and not quoted else None,
                source=source,
                stale=stale,
                dayChange=_change(price, base) if price is not None else None,
                yearChange=_change(price, before[-1] if before else None)
                if price is not None
                else None,
                spark=spark + ([q.price] if quoted and q else []),
                unknownSymbol=inst.priceMissedAt is not None and price is None,
            )
        )
    return out


@router.get("/watchlist", response_model=WatchlistView)
def watchlist(request: Request, c: Caller = Depends(caller)):
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        sources = pricing.enabled(s, srv.config.dev)
        return WatchlistView(
            items=rows(s, c.id, srv.market_days),
            quoteMinutes=settings.get(s, "watchlistQuoteMinutes"),
            quoting=any(quoting.quoting(sources, k) for k in quoting.QUOTED),
        )


# ---------- an entry in a draft (S12.15, S13.8.11) ----------


def _create(ctx, record_id: str, body: WatchRecord) -> None:
    symbol = body.symbol.strip().upper()
    if not symbol:
        raise refuse("symbol", "symbol-missing", "Must be filled in: type a symbol, such as AAPL.")
    if not repo.TICKER.fullmatch(symbol):
        raise refuse("symbol", "symbol-invalid", "Must be letters, such as AAPL or BRK.B.")
    cls = "crypto" if body.coin else repo.class_by_symbol(symbol)
    inst = repo.instrument(ctx.s, symbol, None, cls)
    if inst.instrumentClass not in WATCHABLE:
        raise refuse("symbol", "symbol-unwatchable", f"{symbol} has no price of its own to watch.")
    taken = ctx.s.scalars(
        select(WatchedInstrument.id).where(
            WatchedInstrument.userId == ctx.caller.id,
            WatchedInstrument.instrumentId == inst.id,
            WatchedInstrument.deleted == false(),
        )
    ).first()
    if taken is not None:
        raise refuse("symbol", "symbol-watched", f"Already on your Watchlist: {symbol}.", 409)
    ctx.s.add(WatchedInstrument(id=record_id, userId=ctx.caller.id, instrumentId=inst.id))
    srv = server(ctx.request)
    # Its closes and its quote come at once, from the sources an admin enabled (R3.5).
    ctx.after("watchlist.prices", lambda: srv.tasks.run_now("prices"))
    ctx.after("watchlist.quotes", lambda: srv.tasks.run_now("quotes"))


def _editable(ctx, record_id: str) -> WatchedInstrument:
    w = ctx.s.get(WatchedInstrument, record_id)
    if w is None or w.deleted or w.userId != ctx.caller.id:
        raise Problem(404, "not-found", "Not found")
    return w


def _update(ctx, w: WatchedInstrument, body: WatchRecord) -> None:
    raise refuse(None, "watch-fixed", "An entry isn't changed: remove it and add another.")


def _delete(ctx, w: WatchedInstrument) -> None:
    w.mark_deleted(ctx.caller.id)


def _read(ctx, record_id: str) -> WatchedOut:
    words = server(ctx.request).market_days
    return next(r for r in rows(ctx.s, ctx.caller.id, words) if r.id == record_id)


save.register(
    save.Kind(
        prefix="Watch",
        entity=WatchedInstrument,
        fields=WatchRecord,
        create=_create,
        editable=_editable,
        current=lambda ctx, w: {"symbol": ctx.s.get(Instrument, w.instrumentId).symbol},
        update=_update,
        delete=_delete,
        read=_read,
    )
)
