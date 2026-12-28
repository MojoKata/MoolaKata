"""Prices (requirements S4, S16.6): the header's refresh status, Refresh prices, Settings ›
Prices for admins, typed prices and an instrument's stored closes. A source's key is sealed in
the browser for MoolaKata Courier, which fetches every source that calls out (S19.6, S19.7.1):
the server keeps only the box, through Settings › Courier's credential route."""

import datetime as dt
import json

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from sqlalchemy import false, select

from .. import access, activity, clock, exactjson, settings
from ..courier import manage as courier_manage
from ..errors import FieldError, Problem, refuse
from ..people import owners
from ..prices import SOURCES
from ..prices import courier as via_courier
from ..prices import refresh as pricing
from ..store.entities.accounts import Instrument, Transaction
from ..store.entities.prices import Price, PriceSource
from ..store.entities.prices import TypedPrice as Typed
from ..store.sortings import ordered
from . import courier as courier_ui
from . import save
from .conventions import ExactRoute, IdOf, Model, Quantity
from .deps import Caller, admin, caller, server
from .imports import JobOut, accepted

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["prices"])


class PriceStatus(Model):
    lastRefresh: dt.datetime | None
    stale: bool
    sources: int
    running: bool


class SourceKind(Model):
    name: str
    label: str
    classes: list[str]
    needsKey: bool
    keyUrl: str | None
    # The host its key is sealed for, and bound to (S19.6.3); none for a source with no key.
    keyHost: str | None
    # Its key is a credential of Courier's, by this setting (S19.6.1).
    keySetting: str | None
    terms: str
    termsChecked: dt.date | None
    fetches: bool
    hosts: list[str]  # what it calls, shown where it is turned on (S12.14.1, R3.1)


class SourceKey(Model):
    """A source's key, sealed for Courier (S19.6.2): the host it is for, whether its box waits
    for Courier, when and by whom it was sealed and set, and Courier's refusal of the last box,
    by its code. Never its value."""

    host: str
    waiting: bool
    sealedAt: dt.datetime
    sealedBy: str
    setAt: dt.datetime | None
    setBy: str | None
    problem: str | None


class SourceRow(SourceKind):
    id: str
    enabled: bool
    preference: dict[str, int]
    key: SourceKey | None
    lastRunAt: dt.datetime | None
    lastOkAt: dt.datetime | None
    lastError: str | None
    version: int


class UnknownSymbol(Model):
    """A held instrument no enabled source knew at the last refresh (S4.2.2)."""

    instrumentId: str
    symbol: str
    instrumentClass: str
    missedAt: dt.datetime


class SourcesView(Model):
    available: list[SourceKind]
    sources: list[SourceRow]
    unknown: list[UnknownSymbol]
    # Those priced for no account the viewer sees: counted, never named (S4.2.3, R1.6).
    unknownElsewhere: int
    refreshTime: str
    refreshZone: str
    # MoolaKata Courier, which fetches every source that calls out (S19.7.1): none paired,
    # paired and not confirmed yet, or ready. Until it is, those sources are not asked and no
    # key can be sealed.
    courier: str


class Close(Model):
    date: dt.date
    close: Quantity
    source: str
    # A price the reader typed (TypedPrice), a record of the save: its id and version.
    id: str | None = None
    version: int = 0


def _kind(cls) -> SourceKind:
    return SourceKind(
        name=cls.name,
        label=cls.label,
        classes=sorted(cls.classes),
        needsKey=cls.needs_key,
        keyUrl=cls.key_url,
        keyHost=cls.key_host(),
        keySetting=cls.setting() if cls.needs_key else None,
        terms=cls.terms,
        termsChecked=cls.terms_checked,
        fetches=cls.fetches,
        hosts=list(cls.hosts),
    )


def _shipped(dev: bool) -> list:
    return [c for c in SOURCES.values() if dev or not c.dev_only]


def _key(s, cls) -> SourceKey | None:
    c = via_courier.credential(s, cls)
    if c is None:
        return None
    return SourceKey(
        host=c.host,
        waiting=c.sealedBox is not None,
        sealedAt=c.sealedAt,
        sealedBy=owners.name(s, c.sealedById),
        setAt=c.setAt,
        setBy=owners.name(s, c.setById) if c.setById else None,
        problem=c.problem,
    )


def _row(s, src: PriceSource) -> SourceRow:
    cls = SOURCES[src.name]
    return SourceRow(
        **_kind(cls).model_dump(),
        id=src.id,
        enabled=src.enabled,
        preference=json.loads(src.preference),
        key=_key(s, cls) if cls.needs_key else None,
        lastRunAt=src.lastRunAt,
        lastOkAt=src.lastOkAt,
        lastError=src.lastError,
        version=src.version,
    )


def courier_state(s) -> str:
    row = courier_manage.paired(s)
    if row is None:
        return "none"
    return "ready" if row.confirmedAt is not None else "unconfirmed"


def _view(s, dev: bool, viewer: str) -> SourcesView:
    rows = s.scalars(
        ordered(select(PriceSource).where(PriceSource.deleted == false()), "default")
    ).all()
    missed = s.scalars(
        ordered(
            select(Instrument).where(
                Instrument.priceMissedAt.is_not(None), Instrument.deleted == false()
            ),
            "default",
        )
    ).all()
    # What an account holds is for those who see it (R1.6): a symbol is named only where the
    # viewer sees an account it is priced for, or it is a benchmark.
    seen = pricing.priced_seen(s, viewer)
    return SourcesView(
        available=[_kind(c) for c in _shipped(dev)],
        sources=[_row(s, r) for r in rows if r.name in SOURCES],
        unknown=[
            UnknownSymbol(
                instrumentId=i.id,
                symbol=i.symbol,
                instrumentClass=i.instrumentClass,
                missedAt=i.priceMissedAt,
            )
            for i in missed
            if i.id in seen
        ],
        unknownElsewhere=sum(i.id not in seen for i in missed),
        refreshTime=settings.get(s, "priceRefreshTime"),
        refreshZone=settings.get(s, "priceRefreshZone"),
        courier=courier_state(s),
    )


def _courier_hosts(s, srv) -> list:
    """Each enabled source Courier fetches, by its hosts, for Settings › Courier (S19.9): its
    last run and how it went."""
    out = []
    for r in pricing.enabled(s, srv.config.dev):
        cls = SOURCES[r.name]
        if not cls.courier:
            continue
        outcome = None
        if r.lastRunAt is not None:
            outcome = "ok" if r.lastOkAt == r.lastRunAt else (r.lastError or "failed")
        for h in cls.hosts:
            out.append(
                courier_ui.CourierHost(
                    host=h,
                    what=cls.label,
                    section="prices",
                    lastAt=r.lastRunAt.isoformat() if r.lastRunAt else None,
                    outcome=outcome,
                )
            )
    return out


courier_ui.HOSTS.append(_courier_hosts)


def apply_egress(srv) -> None:
    """Only the SMTP server, the bitcoin explorer or node, linked servers and Courier may be
    reached (S13.5); a price source is Courier's to reach, never the server's (S19.7.1). The
    SMTP host and a node are ones an admin named, so they may be on this machine: each for its
    own client only, never for a link (S11.2)."""
    from urllib.parse import urlsplit

    from ..bitcoin import sync as bitcoin
    from ..connector.manage import own_address as connector_address
    from ..courier.client import address as courier_address
    from ..courier.client import host_of
    from ..courier.manage import code_out as courier_code_out
    from ..courier.manage import paired as paired_courier
    from ..links.manage import own_address
    from ..links.peers import hosts as link_hosts
    from ..links.workers import hosts as release_hosts

    with srv.db.read(unscoped="the price sources' network settings") as s:
        smtp = [h] if (h := settings.get(s, "smtpHost")) else []
        btc, btc_named = bitcoin.hosts(s)
        peers = link_hosts(s)
        # GitHub, for a linked copy's release, once its admin allowed downloads (S11.10.2).
        github = release_hosts(s)
        # This server's own link and connector addresses, read for its certificate (S11.1.1,
        # S18.4.1).
        own = [
            h for a in (own_address(s), connector_address(s)) if (h := urlsplit(a or "").hostname)
        ]
        # Courier, at the address Settings › Courier names: the one host an admin allows by
        # name, for Courier's client alone (S13.5, S19.9), while one is paired or a code waits
        # for one; with neither, the server has no Courier to reach.
        courier_paired = paired_courier(s) is not None
        wanted = courier_paired or courier_code_out(s) is not None
        courier = [h] if wanted and (h := host_of(courier_address(s))) else []
        srv.guard.allow(
            smtp + btc + peers + own + github + courier,
            # A linked server's address came from the other server: never exempt, except
            # between two dev servers on one machine.
            allowed_by_name={
                "smtp": smtp,
                "bitcoin": btc_named,
                "link": peers if srv.config.dev else [],
                "courier": courier,
            },
        )
    srv.courier_addresses = courier_addresses(srv, courier if courier_paired else [])


def courier_addresses(srv, hosts: list[str]) -> frozenset[str]:
    """The addresses a paired Courier's host resolves to, from which the server answers
    nothing (S19.3.3). Dev mode's Courier shares the machine's loopback with the browser, so
    none; and with no Courier paired, nothing is looked up."""
    import ipaddress
    import socket

    if srv.config.dev or not hosts:
        return frozenset()
    out = set()
    for host in hosts:
        try:
            out |= {
                str(ipaddress.ip_address(i[4][0].split("%")[0]))
                for i in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            }
        except OSError, ValueError:
            continue
    # A Courier on the server's own machine shares its loopback with the host's commands.
    return frozenset(a for a in out if not ipaddress.ip_address(a).is_loopback)


@router.get("/prices/status", response_model=PriceStatus)
def price_status(request: Request, c: Caller = Depends(caller)):
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        st = pricing.status(s, srv.config.dev, c.id)
    running = srv.tasks.status().get("prices", {}).get("running", False)
    return PriceStatus(**st, running=running)


@router.post("/prices/refresh", response_model=JobOut, status_code=202)
def refresh_prices(request: Request, c: Caller = Depends(caller)):
    """Refresh prices: the daily task, now (S4.4), followed as a job (S13.8.7)."""
    srv = server(request)
    job = srv.jobs.create("prices", c.id)
    if not srv.tasks.run_now("prices", srv.jobs.follow(job)):
        raise Problem(503, "not-available", "Prices cannot be refreshed right now.")
    return accepted(job)


@router.get("/price-sources", response_model=SourcesView)
def list_sources(request: Request, c: Caller = Depends(admin)):
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        return _view(s, srv.config.dev, c.id)


def _add(s, srv, c: Caller, name: str, source_id: str) -> PriceSource:
    cls = SOURCES.get(name)
    if cls is None or (cls.dev_only and not srv.config.dev):
        raise refuse("name", "source-unknown", "Must be one of the sources offered.")
    if s.scalars(
        select(PriceSource).where(PriceSource.name == name, PriceSource.deleted == false())
    ).first():
        raise refuse("name", "source-added", f"{cls.label} is already added.", 409)
    taken = {}
    for r in s.scalars(
        ordered(select(PriceSource).where(PriceSource.deleted == false()), "default")
    ):
        for k, v in json.loads(r.preference).items():
            taken[k] = max(taken.get(k, 0), v)
    pref = {k: taken.get(k, 0) + 1 for k in sorted(cls.classes)}
    src = PriceSource(
        id=source_id,
        name=name,
        enabled=not cls.needs_key,
        preference=exactjson.dumps(pref),
        createdById=c.id,
    )
    s.add(src)
    activity.record(s, "prices.source-added", actor=c.id, for_admins=True, detail={"source": name})
    return src


class SourceRecord(Model):
    """A price source as a draft saves it (S4.2): added by name; on or off, and its place for
    each class it serves. Its key is not here: it is sealed in the browser for Courier and sent
    on its own (S19.6.2)."""

    name: str
    enabled: bool = False
    preference: dict[str, int] = Field(default_factory=dict)


def _source_admin(ctx) -> Caller:
    if not ctx.caller.admin:
        raise Problem(403, "admins-only", "Only admins can do this.")
    return ctx.caller


def _source_create(ctx, record_id: str, body: SourceRecord) -> None:
    c = _source_admin(ctx)
    srv = server(ctx.request)
    _add(ctx.s, srv, c, body.name, record_id)


def _source_editable(ctx, record_id: str) -> PriceSource:
    _source_admin(ctx)
    src = ctx.s.get(PriceSource, record_id)
    if src is None or src.deleted or src.name not in SOURCES:
        raise Problem(404, "not-found", "Not found")
    return src


def _source_current(ctx, src: PriceSource) -> dict:
    return {"name": src.name, "enabled": src.enabled, "preference": json.loads(src.preference)}


def _source_update(ctx, src: PriceSource, body: SourceRecord) -> None:
    s, c = ctx.s, _source_admin(ctx)
    cls = SOURCES[src.name]
    if body.name != src.name:
        raise refuse("name", "source-fixed", "Cannot change a source's name: add another.")
    fields = []
    if body.enabled != src.enabled:
        if body.enabled and cls.needs_key and not via_courier.has_key(s, cls):
            raise refuse(
                "enabled", "key-needed", f"Cannot enable {cls.label} without its key: set it first."
            )
        src.enabled = body.enabled
        fields.append("enabled")
    if body.preference != json.loads(src.preference):
        errors = [
            FieldError(f"preference.{k}", "class-not-served", f"{cls.label} does not serve {k}.")
            for k in body.preference
            if k not in cls.classes
        ]
        if errors:
            raise Problem(422, errors[0].code, errors[0].message, errors)
        src.preference = exactjson.dumps({k: int(v) for k, v in body.preference.items()})
        fields.append("preference")
    if fields:
        src.updatedAt = clock.now()
        activity.record(s, "prices.source-changed", actor=c.id, for_admins=True,
                        detail={"source": src.name, "fields": fields})  # fmt: skip


def _source_delete(ctx, src: PriceSource) -> None:
    c = _source_admin(ctx)
    # Its key's box and its record go with it; Courier's copy is replaced by the next key
    # sealed for the source, and is never sent while the source is not added.
    key = via_courier.credential(ctx.s, SOURCES[src.name])
    if key is not None:
        key.sealedBox = None
        key.mark_deleted(c.id)
    src.mark_deleted(c.id)
    activity.record(ctx.s, "prices.source-removed", actor=c.id, for_admins=True,
                    detail={"source": src.name})  # fmt: skip


save.register(
    save.Kind(
        prefix="Src",
        entity=PriceSource,
        fields=SourceRecord,
        create=_source_create,
        editable=_source_editable,
        current=_source_current,
        update=_source_update,
        delete=_source_delete,
        read=lambda ctx, record_id: _row(ctx.s, ctx.s.get(PriceSource, record_id)),
    )
)


def _held_writable(s, user_id: str, instrument_id: str) -> bool:
    """A typed price is for an instrument the user holds in an account they can change, or
    watches there: the underlying of an option traded in it (S4.4), which its value and its
    expiry rest on."""
    from ..store.entities.accounts import OptionContract

    options = s.scalars(
        ordered(
            select(OptionContract.instrumentId).where(
                OptionContract.underlyingId == instrument_id, OptionContract.deleted == false()
            ),
            "default",
            model=OptionContract,
        )
    )
    traded = [instrument_id, *options]
    account_ids = set(
        s.scalars(
            select(Transaction.accountId).where(
                Transaction.instrumentId.in_(traded), Transaction.deleted == false()
            )
        )
    )
    return any(p.writable for a, p in access.accounts(s, user_id) if a.id in account_ids)


class TypedPriceRecord(Model):
    """A price from a statement, or typed, with its date (S4.3), as its dialog's draft saves
    it: its typer's alone, valuing their own accounts and never another user's (S4.10), one a
    day."""

    instrumentId: IdOf("Instr")  # type: ignore[valid-type]
    date: dt.date
    close: Quantity


def _typed_check(ctx, body: TypedPriceRecord) -> None:
    if body.date > clock.today():
        raise refuse("date", "date-in-future", "A price cannot be dated in the future.")
    if body.close < 0:
        raise refuse("close", "price-negative", "A price cannot be negative.")
    inst = ctx.s.get(Instrument, body.instrumentId)
    if inst is None or inst.deleted or not _held_writable(ctx.s, ctx.caller.id, inst.id):
        raise refuse("instrumentId", "not-found", "Must be one of your holdings.", 404)


def _typed_told(ctx, instrument_id: str) -> None:
    srv = server(ctx.request)
    ctx.after(
        f"prices:{instrument_id}",
        lambda: srv.events.publish("prices", {"instrumentId": instrument_id}),
    )


def _typed_create(ctx, record_id: str, body: TypedPriceRecord) -> None:
    _typed_check(ctx, body)
    have = ctx.s.scalars(
        select(Typed).where(
            Typed.instrumentId == body.instrumentId,
            Typed.userId == ctx.caller.id,
            Typed.date == body.date,
            Typed.deleted == false(),
        )
    ).first()
    if have is not None:
        raise refuse(
            "date",
            "price-typed",
            "Already typed: you typed a price for that day. Change it.",
            409,
        )
    ctx.s.add(
        Typed(
            id=record_id,
            instrumentId=body.instrumentId,
            userId=ctx.caller.id,
            date=body.date,
            close=body.close,
        )
    )
    _typed_told(ctx, body.instrumentId)


def _typed_editable(ctx, record_id: str) -> Typed:
    t = ctx.s.get(Typed, record_id)
    if t is None or t.deleted or t.userId != ctx.caller.id:
        raise Problem(404, "not-found", "Not found")
    return t


def _typed_update(ctx, t: Typed, body: TypedPriceRecord) -> None:
    if (body.instrumentId, body.date) != (t.instrumentId, t.date):
        raise refuse("date", "price-fixed", "Cannot change a typed price's day: type another.")
    _typed_check(ctx, body)
    t.close = body.close
    _typed_told(ctx, t.instrumentId)


def _typed_delete(ctx, t: Typed) -> None:
    t.mark_deleted(ctx.caller.id)
    _typed_told(ctx, t.instrumentId)


def _typed_read(ctx, record_id: str) -> Close:
    t = ctx.s.get(Typed, record_id)
    return Close(date=t.date, close=t.close, source="manual", id=t.id, version=t.version)


save.register(
    save.Kind(
        prefix="TyPrc",
        entity=Typed,
        fields=TypedPriceRecord,
        create=_typed_create,
        editable=_typed_editable,
        current=lambda ctx, t: {"instrumentId": t.instrumentId, "date": t.date, "close": t.close},
        update=_typed_update,
        delete=_typed_delete,
        read=_typed_read,
    )
)


@router.get("/instruments/{instrument_id}/prices", response_model=list[Close])
def closes(
    instrument_id: str,
    request: Request,
    c: Caller = Depends(caller),
    start: dt.date | None = Query(None, alias="from"),
    end: dt.date | None = Query(None, alias="to"),
):
    with server(request).db.read(user=c.id) as s:
        inst = s.get(Instrument, instrument_id)
        if inst is None or inst.deleted:
            raise Problem(404, "not-found", "Not found")
        q = select(Price).where(Price.instrumentId == inst.id, Price.deleted == false())
        t = select(Typed).where(
            Typed.instrumentId == inst.id, Typed.userId == c.id, Typed.deleted == false()
        )
        if start:
            q, t = q.where(Price.date >= start), t.where(Typed.date >= start)
        if end:
            q, t = q.where(Price.date <= end), t.where(Typed.date <= end)
        # The closes every account shares, and the prices this user typed, which win their day.
        by_day = {p.date: Close(date=p.date, close=p.close, source=p.source) for p in s.scalars(q)}
        for p in s.scalars(t):
            by_day[p.date] = Close(
                date=p.date, close=p.close, source="manual", id=p.id, version=p.version
            )
        return [by_day[d] for d in sorted(by_day)]
