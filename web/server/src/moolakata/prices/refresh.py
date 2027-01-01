"""The daily refresh and stored closes (requirements S4.4–S4.7).

Once a day after the US close (Settings › Prices), and on demand, every held or watched
instrument's close is loaded; history is backfilled when an instrument is first held, or a
year of it when first on a Watchlist. The server decides what is priced and when, and asks
MoolaKata Courier for a source it fetches, checking its answer before it stores anything
(S19.7.1); with no Courier confirmed, those sources are not asked. A source that fails falls
back to the next one for that class. Charts and screens read only the stored closes, through
`stored_closes`, never a source during a request.
"""

import datetime as dt
import json
import logging
import math
from decimal import Decimal

from sqlalchemy import and_, false, func, insert, select, update
from sqlalchemy.orm import Session

from .. import clock, ids, options, valuation, words
from ..projections import taxtables
from ..said import Said, kept, stored
from ..store.entities.accounts import Account, Holding, Instrument, OptionContract, Transaction
from ..store.entities.assets import Item
from ..store.entities.prices import Price, PriceSource, WatchedInstrument
from ..store.entities.users import User
from ..store.sortings import ordered, sort_key
from ..store.tables import prices as prices_table
from ..tasks import TaskContext
from . import asking
from . import courier as via_courier
from .base import SOURCES, SourceError

log = logging.getLogger("moolakata.prices")
BENCHMARKS = ("SPY", "VT", "BND")
BACKFILL_DAYS = 5 * 366
# A Watchlist's instrument has a year of closes, for its year's change (S12.2.12).
WATCHED_DAYS = 366


def stored_closes(
    s: Session, instrument_ids: list[str], day: dt.date
) -> dict[str, valuation.Price]:
    """The latest stored close on or before the day for each instrument."""
    if not instrument_ids:
        return {}
    latest = (
        select(Price.instrumentId, func.max(Price.date).label("d"))
        .where(Price.instrumentId.in_(instrument_ids), Price.date <= day, Price.deleted == false())
        .group_by(Price.instrumentId)
        .subquery()
    )
    rows = s.execute(
        ordered(
            select(Price, Instrument.instrumentClass)
            .join(
                latest, and_(latest.c.instrumentId == Price.instrumentId, latest.c.d == Price.date)
            )
            .join(Instrument),
            "default",
        )
    ).all()
    today = clock.today()
    return {
        p.instrumentId: valuation.Price(
            p.close,
            p.date,
            "close",
            valuation.is_stale(cls, p.date, min(day, today)),
        )
        for p, cls in rows
    }


def close_history(
    s: Session, instrument_ids: list[str], first: dt.date, last: dt.date
) -> dict[str, list[tuple[dt.date, Decimal]]]:
    out: dict[str, list[tuple[dt.date, Decimal]]] = {}
    for p in s.scalars(
        ordered(
            select(Price).where(
                Price.instrumentId.in_(instrument_ids),
                Price.date > first,
                Price.date <= last,
                Price.deleted == false(),
            ),
            "default",
        )
    ):
        out.setdefault(p.instrumentId, []).append((p.date, p.close))
    return out


# Metal spot (instruments XAU, XAG, XPT, XPD), when no source serves metals itself: a proxy's
# symbol, its class, and the tax-table figure of metal per share (none: one ounce a token).
METAL_PROXIES = {
    "XAU": ("PAXG", "crypto", None),
    "XAG": ("SLV", "etf", "slvOzPerShare"),
    "XPT": ("PPLT", "etf", "ppltOzPerShare"),
    "XPD": ("PALL", "etf", "pallOzPerShare"),
}


def install() -> None:
    valuation.use_closes(stored_closes, close_history)


# ---------- the sources in use ----------


def preference(src: PriceSource) -> dict[str, int]:
    return json.loads(src.preference)


def enabled(s: Session, dev: bool) -> list[PriceSource]:
    rows = s.scalars(
        ordered(
            select(PriceSource).where(PriceSource.deleted == false(), PriceSource.enabled),
            "default",
        )
    ).all()
    return [r for r in rows if r.name in SOURCES and (dev or not SOURCES[r.name].dev_only)]


def asked(s: Session, dev: bool) -> list[PriceSource]:
    """The enabled sources a refresh asks: those Courier fetches only while a Courier is paired
    and confirmed (S19.7.1, S19.10.3)."""
    rows = enabled(s, dev)
    if any(SOURCES[r.name].courier for r in rows) and not via_courier.ready(s):
        return [r for r in rows if not SOURCES[r.name].courier]
    return rows


def for_class(sources: list[PriceSource], cls: str) -> list[PriceSource]:
    """The sources that serve a class, in its order of preference: those not ranked for it
    after every one ranked, oldest first."""
    serving = [r for r in sources if cls in SOURCES[r.name].classes and SOURCES[r.name].fetches]
    oldest = sort_key(PriceSource)
    return sorted(serving, key=lambda r: (preference(r).get(cls, math.inf), oldest(r)))


# ---------- what needs a price ----------


def held(s: Session) -> set[str]:
    """The instruments an open lot holds, long or short, in a live account (S4.4): one sold
    or expired is no longer fetched."""
    from ..store.repos import ledger as repo

    accounts = s.scalars(
        ordered(
            select(Account).where(
                Account.deleted == false(),
                Account.id.in_(
                    select(Transaction.accountId).where(
                        Transaction.instrumentId.is_not(None), Transaction.deleted == false()
                    )
                )
                | Account.id.in_(select(Holding.accountId).where(Holding.deleted == false())),
            ),
            "default",
        )
    ).all()
    return {
        lot.instrumentId for a in accounts for lot in repo.load(s, a).replay().open if lot.quantity
    }


def on_watchlists(s: Session, user_id: str | None = None) -> set[str]:
    """The instruments on a live user's Watchlist, or on one user's alone."""
    q = (
        select(WatchedInstrument.instrumentId)
        .join(User, User.id == WatchedInstrument.userId)
        .where(WatchedInstrument.deleted == false(), User.deleted == false())
    )
    if user_id is not None:
        q = q.where(WatchedInstrument.userId == user_id)
    return set(s.scalars(q))


def priced_seen(s: Session, viewer: str) -> set[str]:
    """What the refresh prices for the accounts the viewer can see, as `priced` reads them:
    their open lots, an open option's underlying or deliverable parts and a spot metal's
    spot; the viewer's own Watchlist; and the benchmarks, which are everyone's (S4.2.3)."""
    from .. import access
    from ..assets import METAL_SYMBOLS
    from ..store.repos import ledger as repo

    accounts = [a for a, _ in access.accounts(s, viewer)]
    out = {
        lot.instrumentId for a in accounts for lot in repo.load(s, a).replay().open if lot.quantity
    }
    for c in s.scalars(
        ordered(
            select(OptionContract).where(
                OptionContract.instrumentId.in_(out), OptionContract.deleted == false()
            ),
            "default",
        )
    ):
        out.update(_parts(c))
    metals = s.scalars(
        ordered(
            select(Item.metal).where(
                Item.accountId.in_([a.id for a in accounts]),
                Item.valuation == "spot",
                Item.deleted == false(),
            ),
            "default",
            model=Item,
        )
    ).all()
    symbols = [METAL_SYMBOLS[m] for m in set(metals)] + list(BENCHMARKS)
    out.update(on_watchlists(s, viewer))
    out.update(
        s.scalars(
            ordered(
                select(Instrument.id).where(
                    Instrument.symbol.in_(symbols), Instrument.deleted == false()
                ),
                "default",
                model=Instrument,
            )
        )
    )
    return out


def _parts(c: OptionContract) -> list[str]:
    """What an option needs priced: its underlying, or an adjusted contract's deliverable
    parts."""
    parts = [x["instrumentId"] for x in json.loads(c.deliverable)] if c.deliverable else []
    return parts or [c.underlyingId]


def _held_by(s: Session, viewer: str) -> dict[str, list[str]]:
    """What the accounts the viewer can see hold, but cash, by each account's owner: whose
    prices value it (S4.10)."""
    from .. import access
    from ..store.repos import ledger as repo

    by: dict[str, set[str]] = {}
    for a, _ in access.accounts(s, viewer):
        held = {lot.instrumentId for lot in repo.load(s, a).replay().open if lot.quantity}
        if held:
            by.setdefault(a.ownerId, set()).update(held)
    if not by:
        return {}
    cash = set(
        s.scalars(
            select(Instrument.id).where(
                Instrument.id.in_(set().union(*by.values())),
                Instrument.instrumentClass.in_(("cash", "money-market")),
            )
        )
    )
    return {owner: sorted(ids - cash) for owner, ids in by.items() if ids - cash}


def priced(s: Session) -> list[tuple[Instrument, dt.date]]:
    """Every instrument held in a live account, on a Watchlist, or used as a benchmark, with
    the first day its history is wanted."""
    holding = held(s)
    firsts: dict[str, dt.date] = {}
    for iid, day in s.execute(
        select(Transaction.instrumentId, func.min(Transaction.date))
        .join(Account)
        .where(Transaction.deleted == false(), Account.deleted == false())
        .group_by(Transaction.instrumentId)
    ):
        # Cash moves, of no instrument, come as one row of none: never held.
        if iid in holding:
            firsts[iid] = day
    for iid, day in s.execute(
        select(Holding.instrumentId, func.min(Holding.asOf))
        .join(Account)
        .where(Holding.deleted == false(), Account.deleted == false())
        .group_by(Holding.instrumentId)
    ):
        if iid in holding:
            firsts[iid] = min(day, firsts.get(iid, day))
    # What an open option needs priced (S4.4's "watched"): its underlying, or an
    # adjusted contract's deliverable parts, from the option's first trade, so its expiry is
    # decided by a close and its intrinsic value has one, held or not.
    for c in s.scalars(
        ordered(
            select(OptionContract).where(
                OptionContract.instrumentId.in_([i for i in holding if i in firsts]),
                OptionContract.deleted == false(),
            ),
            "default",
        )
    ):
        day = firsts[c.instrumentId]
        for iid in _parts(c):
            firsts[iid] = min(day, firsts.get(iid, day))
    # Metals valued at spot (S1.10.2): their metal's spot, from the first one acquired.
    from ..assets import METAL_SYMBOLS

    for metal, day in s.execute(
        select(Item.metal, func.min(Item.acquiredOn))
        .join(Account)
        .where(Item.valuation == "spot", Item.deleted == false(), Account.deleted == false())
        .group_by(Item.metal)
    ):
        inst = s.scalars(
            select(Instrument).where(
                Instrument.symbol == METAL_SYMBOLS[metal], Instrument.deleted == false()
            )
        ).first()
        if inst is not None:
            firsts[inst.id] = min(day, firsts.get(inst.id, day))
    today = clock.today()
    # A Watchlist's instruments (S4.4's "watched"): a year back, held or not.
    for iid in on_watchlists(s):
        day = today - dt.timedelta(days=WATCHED_DAYS)
        firsts[iid] = min(day, firsts.get(iid, day))
    for inst in s.scalars(
        ordered(
            select(Instrument).where(
                Instrument.symbol.in_(BENCHMARKS), Instrument.deleted == false()
            ),
            "default",
        )
    ):
        firsts.setdefault(inst.id, today - dt.timedelta(days=BACKFILL_DAYS))
    # Every id here is an instrument's: a key, or a contract's part, and none is ever removed.
    insts = {
        i.id: i
        for i in s.scalars(ordered(select(Instrument).where(Instrument.id.in_(firsts)), "default"))
    }
    return [
        (insts[i], firsts[i])
        for i in firsts
        if insts[i].instrumentClass not in ("cash", "money-market")
    ]


def last_stored(s: Session) -> dict[str, dt.date]:
    return dict(
        s.execute(
            select(Price.instrumentId, func.max(Price.date))
            .where(Price.deleted == false())
            .group_by(Price.instrumentId)
        ).all()
    )


def store(
    s: Session, instrument_id: str, closes: list[tuple[dt.date, Decimal]], source: str
) -> int:
    """New closes are inserted in bulk; a fetched close that changed replaces the old one, but
    never a typed price."""
    if not closes:
        return 0
    have = {
        p.date: p
        for p in s.scalars(
            ordered(
                select(Price).where(
                    Price.instrumentId == instrument_id, Price.date.in_([d for d, _ in closes])
                ),
                "default",
            )
        )
    }
    now = clock.now()
    fresh = [
        {
            "id": ids.new_id("Price"),
            "instrumentId": instrument_id,
            "date": day,
            "close": close,
            "source": source,
            "fetchedAt": now,
            "createdAt": now,
            "updatedAt": now,
        }
        for day, close in closes
        if day not in have
    ]
    if fresh:
        s.execute(insert(prices_table.Price), fresh)
    n = len(fresh)
    for day, close in closes:
        old = have.get(day)
        if old is not None and old.close != close:
            old.close, old.source, old.fetchedAt = close, source, now
            n += 1
    return n


# ---------- the refresh ----------


def spot(server, figure: str | None, closes: list[tuple[dt.date, Decimal]]) -> list:
    """Metal spot from a proxy's closes, to the cent (S4.3): each close divided by the metal a
    share held in its own year, which shrinks a little each year by the fund's fee; a proxy
    with no figure is one ounce a token."""
    ounces = dict.fromkeys({d.year for d, _ in closes}, Decimal(1))
    if figure:
        # Tax figures have no access view: named or not, the reason changes nothing read.
        with server.db.read(unscoped="prices.refresh: spot") as s:  # pragma: no mutate
            ounces = {y: Decimal(str(taxtables.figures(s, y)[figure])) for y in ounces}
    return [(d, (c / ounces[d.year]).quantize(Decimal("0.01"))) for d, c in closes]


def refresh(server, ctx: TaskContext | None = None) -> dict:
    """Load what is missing up to today for every priced instrument."""
    dev = server.config.dev
    today = clock.today()
    with server.db.read(unscoped="prices.refresh: refresh") as s:
        sources = asked(s, dev)
        wanted = priced(s)
        last = last_stored(s)
    # A source tried either answers ("ok") or fails, and then has its "error".
    runs: dict[str, dict] = {r.id: {"ok": False, "used": False} for r in sources}
    # Sources whose limits would hold the refresh too long, with the seconds until they allow
    # a call: set aside for the rest of it, and a run once they allow picks up (S4.4).
    later: dict[str, float] = {}
    missing = 0
    items: list[tuple[asking.Ask, list[PriceSource]]] = []
    # Each instrument asked: its metal's proxy, if any (S4.3: its figure of metal per share);
    # whether a source gave a close; whether every one asked said it does not know the symbol,
    # or knew no close of it.
    proxies: dict[str, tuple] = {}
    known: dict[str, bool] = {}
    unknown: dict[str, bool] = {}
    for inst, first in wanted:
        if ctx:
            ctx.check()
        start = (
            last[inst.id] + dt.timedelta(days=1)
            if inst.id in last
            else max(first - dt.timedelta(days=7), today - dt.timedelta(days=BACKFILL_DAYS))
        )
        if start > today:
            continue
        candidates = for_class(sources, inst.instrumentClass)
        ask = asking.Ask(inst.id, inst.symbol, inst.instrumentClass, start, today)
        if inst.instrumentClass == "option":
            # An option is fetched by its OCC ticker, and only until it expires (S4.4); one a
            # file named without a contract MoolaKata could read is not fetched at all.
            # Contracts and instruments have no access view: named or not, the reason changes
            # nothing read.
            with server.db.read(unscoped="prices.refresh: refresh") as s:  # pragma: no mutate
                c = options.contract_of(s, inst.id)
                root = (c.root or s.get(Instrument, c.underlyingId).symbol) if c else None
            if c is None or c.expiry < start:
                continue
            ask = asking.Ask(inst.id, options.occ(root, c), "option", start, min(today, c.expiry))
        if not candidates and inst.symbol in METAL_PROXIES:
            proxies[inst.id] = proxy = METAL_PROXIES[inst.symbol]
            symbol, cls, _ = proxy
            candidates = for_class(sources, cls)
            ask = asking.Ask(inst.id, symbol, cls, start, today)
        if not candidates:
            missing += 1
            continue
        known[inst.id], unknown[inst.id] = False, True
        items.append((ask, candidates))
    stored = 0

    def passed(ask: asking.Ask, src: PriceSource) -> None:
        # Not asked: whether it knows the symbol is still unknown (S4.2.2).
        unknown[ask.key] = False

    def answered(ask: asking.Ask, src: PriceSource, got: asking.Got) -> bool:
        nonlocal stored
        run = runs[src.id]
        run["used"] = True
        if got.outcome in ("failed", "not-listed"):
            # A bad answer fails that source for this instrument, never the refresh (S4.4).
            listed = words.entry(
                "said-price-not-listed", label=SOURCES[src.name].label, symbol=ask.symbol
            )
            run["error"] = got.error or listed
            unknown[ask.key] = unknown[ask.key] and got.outcome == "not-listed"
            return False
        run["ok"] = True
        closes = got.closes
        known[ask.key] = bool(closes)
        unknown[ask.key] = unknown[ask.key] and not closes
        if ask.key in proxies:
            closes = spot(server, proxies[ask.key][2], closes)
        # Closes have no access view: named or not, the reason changes nothing written.
        with server.db.tx(unscoped="prices.refresh: refresh") as s:  # pragma: no mutate
            stored += store(s, ask.key, closes, src.name)
        return True

    asking.ask_all(server, ctx, "closes", items, answered, passed, later)
    # A symbol someone typed that no source knows (S4.2.2): an option's ticker and a metal's
    # proxy are MoolaKata's own, and one with a close stored, then or before, is known.
    # Instruments no source knows (S4.2.2), and those a failure leaves unknown either way.
    misses: set[str] = set()
    unsure: set[str] = set()
    for a, _ in items:
        if a.cls == "option" or a.key in proxies or known[a.key] or a.key in last:
            continue
        (misses if unknown[a.key] else unsure).add(a.key)
    now = clock.now()
    with server.db.tx(unscoped="prices.refresh: refresh") as s:
        for src in s.scalars(
            ordered(select(PriceSource).where(PriceSource.id.in_(list(runs))), "default")
        ):
            run = runs[src.id]
            if not run["used"]:
                continue
            src.lastRunAt = now
            if run["ok"]:
                src.lastOkAt = now
            keep_error(src, None if run["ok"] else run.get("error"))
        # A miss is kept from the first refresh of a run of them: cleared by a close, by its
        # being no longer held, or by a refresh with no source to ask; one a failure left
        # unknown keeps what it had.
        s.execute(
            update(Instrument)
            .where(Instrument.id.in_(misses), Instrument.priceMissedAt.is_(None))
            .values(priceMissedAt=now)
            .execution_options(synchronize_session=False)
        )
        s.execute(
            update(Instrument)
            .where(Instrument.priceMissedAt.is_not(None), Instrument.id.not_in(misses | unsure))
            .values(priceMissedAt=None)
            .execution_options(synchronize_session=False)
        )
    server.events.publish("prices", {"asOf": now.isoformat(), "stored": stored})
    if later and ctx:
        ctx.again(min(later.values()))
    used = [r for r in runs.values() if r["used"]]
    if used and not any(r["ok"] for r in used):
        first = next(r["error"] for r in used if r.get("error"))
        raise SourceError(first["code"], **first["values"])
    return {"stored": stored, "unpriced": missing, "unknown": len(misses)}


def keep_error(src: PriceSource, error: dict | None) -> None:
    """A source's last failure kept as a stored message: its code, its values and the words
    made now (S17.3.11); none once it answers."""
    said = Said(error["code"], error["values"]) if error else None
    src.lastErrorCode, src.lastErrorValues, src.lastErrorText = kept(said)


def last_error(src: PriceSource) -> str | None:
    """A source's last failure in words: made again from its code while the table makes
    them, else the words kept with it (S17.3.11)."""
    x = stored(src.lastErrorCode, src.lastErrorValues, src.lastErrorText)
    return x.plain() if isinstance(x, Said) else x


def status(s: Session, dev: bool, viewer: str) -> dict:
    """The header's last refresh, how many enabled sources fetch prices (none: the header says
    so, S4.2.3), and whether held prices are stale (S12.5): each holding the
    viewer can see judged by the price that values it for its account's owner (S4.10), stale by
    that price's own rule (S4.3, S4.7), an option at intrinsic value by its underlying's (S3.7).
    Held prices only: the benchmarks every server watches leave a new server, which holds
    nothing, with nothing to be stale."""
    rows = enabled(s, dev)
    last = max((r.lastOkAt for r in rows if r.lastOkAt), default=None)
    today = clock.today()
    stale = False
    for owner, held_ids in _held_by(s, viewer).items():
        found = valuation.prices(s, held_ids, today, owner=owner)
        for iid in held_ids:
            p = found.get(iid) or valuation.intrinsic(s, iid, today, owner)
            # One held with no price at all is stale too.
            stale = stale or p is None or p.stale
    fetching = sum(1 for r in rows if SOURCES[r.name].fetches)
    return {"lastRefresh": last, "stale": stale, "sources": fetching}
