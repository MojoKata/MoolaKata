"""Profile › Connections (requirements S18.6, S18.7): a user's own sign-ins at institutions,
kept by the MoolaKata Connector. MoolaKata holds each Connection's record and, while the
connector hasn't collected it, a credential sealed in the browser that MoolaKata can't open;
never a credential itself. The connector's public keys are what any user needs to start one."""

import json

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import false, select

from .. import activity, clock
from ..connector import manage, sealed
from ..errors import FieldError, Problem, not_of_kind, refuse, refuse_all, refused_words
from ..links import keys
from ..store.entities.accounts import Account
from ..store.entities.connector import Connection
from ..store.sortings import ordered
from . import save
from .connector import ConnectionOut, connection_out
from .conventions import ExactRoute, Model
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["connections"])

# A watched folder was weighed and turned down (rejected ideas, S18.9): a Connection made
# before keeps the name `folder` in its row, as history, and is never made again.
DRIVERS = ("ofx-direct", "schwab")
# What each driver's settings hold (docs/connector-protocol.md §6), checked here so the
# connector gets what it expects. Values are text the owner typed; none is a credential.
SETTINGS = {
    "ofx-direct": {
        "url": str,
        "org": str,
        "fid": str,
        "accountType": str,
        "accountId": str,
        "bankId": None,  # the routing number, for bank accounts
        "days": int,  # how many days back each run asks for: 1 to 90, 45 when not set
    },
    "schwab": {"appKey": str},
}

# The setting that names the institution's server, for the drivers that have one.
ADDRESS = manage.ADDRESS


class ConnectorInfo(Model):
    """What any user needs to start a Connection: whether a connector is paired, and its keys."""

    paired: bool
    confirmed: bool  # an admin compared the fingerprints (S18.4.3); sealing waits for it
    locked: bool
    fingerprint: str | None  # four groups of four
    sealingKey: str | None  # base64url, for sealing in the browser (S18.7.1)
    # The connector's action key and its signature over the sealing key: the browser checks the
    # one against the other before sealing (S18.4.5).
    actionKey: str | None = None
    sealingSignature: str | None = None


class NewConnection(Model):
    driver: str
    label: str
    settings: dict = Field(default_factory=dict)


class Credential(Model):
    """A credential sealed in the browser to the connector's sealing key: the box as it is."""

    sealed: str


def _info(s) -> ConnectorInfo:
    row = manage.paired(s)
    if row is None:
        return ConnectorInfo(
            paired=False, confirmed=False, locked=True, fingerprint=None, sealingKey=None
        )
    return ConnectorInfo(
        paired=True,
        confirmed=row.confirmedAt is not None,
        locked=row.locked,
        fingerprint=keys.short(keys.fingerprint(keys.unb64(row.actionKey))),
        sealingKey=row.sealingKey,
        actionKey=row.actionKey,
        sealingSignature=row.sealingSignature,
    )


@router.get("/connector", response_model=ConnectorInfo)
def connector_info(request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        return _info(s)


def _address_refused(address: str) -> str | None:
    """Why an institution's server address is refused, or None: where its credentials go,
    over https only (S18.9.1, S18.7.3, R3.11), and never with a sign-in of its own in it."""
    from urllib.parse import urlsplit

    try:
        u = urlsplit(address)
        u.port  # noqa: B018 - a port that isn't a number raises here
    except ValueError:
        return "Must be an https address."
    if u.scheme != "https" or not u.hostname:
        return "Must be an https address."
    if "@" in u.netloc:
        return (
            "Must be an https address, without a user name or password: those "
            "go in the credentials."
        )
    return None


def _check_settings(driver: str, settings: dict) -> dict:
    shape = SETTINGS[driver]
    out = {}
    # A setting the driver doesn't read is refused at it, never kept unread (R3.11): another
    # driver's as not of the kind chosen, one no driver reads as not a field of the record.
    known = set().union(*SETTINGS.values())
    others = [k for k in settings if k not in shape]
    errors = not_of_kind({f"settings.{k}": settings[k] for k in others if k in known})
    errors += [
        FieldError(f"settings.{k}", "invalid-extra-forbidden", refused_words("extra_forbidden"))
        for k in others
        if k not in known
    ]
    for key, kind in shape.items():
        v = settings.get(key)
        if kind is int:  # an optional whole number of days
            # Left out, the connector takes its own (protocol §6); a blank is refused, never
            # read as that default (R3.11).
            if v is None:
                continue
            if isinstance(v, bool) or not str(v).strip().isdigit() or not 1 <= int(v) <= 90:
                errors.append(
                    FieldError(f"settings.{key}", "settings-out-of-range", "Must be 1 to 90 days.")
                )
                continue
            out[key] = int(v)
            continue
        if kind is None:  # optional text
            if v not in (None, "") and not isinstance(v, str):
                errors.append(FieldError(f"settings.{key}", "settings-not-text", "Not text."))
            elif isinstance(v, str) and len(v) > 500:
                errors.append(
                    FieldError(f"settings.{key}", "settings-too-long", "At most 500 characters.")
                )
            elif isinstance(v, str) and v.strip():
                out[key] = v.strip()
            continue
        if not isinstance(v, str) or not v.strip():
            errors.append(
                FieldError(f"settings.{key}", "settings-required", "This field is required.")
            )
            continue
        if len(v) > 500:
            errors.append(
                FieldError(f"settings.{key}", "settings-too-long", "At most 500 characters.")
            )
            continue
        why = _address_refused(v.strip()) if ADDRESS.get(driver) == key else None
        if why:
            errors.append(FieldError(f"settings.{key}", "settings-address-invalid", why))
            continue
        out[key] = v.strip()
    refuse_all(errors)
    return out


def _mine(s, c: Caller, connection_id: str) -> Connection:
    row = s.get(Connection, connection_id)
    if row is None or row.deleted or row.ownerId != c.id:
        raise Problem(404, "not-found", "No such connection.")
    return row


@router.get("/profile/connections", response_model=list[ConnectionOut])
def list_connections(request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        rows = s.scalars(
            ordered(
                select(Connection).where(
                    Connection.ownerId == c.id,
                    Connection.deleted == false(),
                ),
                "oldest first",
            )
        )
        return [connection_out(s, r, mine=True) for r in rows]


def _make(s, c: Caller, body: NewConnection, connection_id: str) -> Connection:
    if body.driver not in DRIVERS:
        raise refuse("driver", "driver-invalid", "Must be Schwab or OFX Direct Connect.")
    label = body.label.strip()
    if not 1 <= len(label) <= 60:
        raise refuse(
            "label", "label-invalid", "Must be a name to tell it apart, of up to 60 letters."
        )
    settings = _check_settings(body.driver, body.settings)
    row = manage.paired(s)
    if row is None:
        raise refuse(None, "no-connector", "Not paired: pair a connector first.", 409)
    twice = s.scalars(
        select(Connection).where(
            Connection.ownerId == c.id,
            Connection.label == label,
            Connection.deleted == false(),
        )
    ).first()
    if twice is not None:
        raise refuse("label", "label-taken", "You already have a connection with that name.")
    conn = Connection(
        id=connection_id,
        ownerId=c.id,
        connectorId=row.id,
        driver=body.driver,
        label=label,
        state="new",
        settings=json.dumps(settings, sort_keys=True),
    )
    s.add(conn)
    s.flush()
    activity.record(
        s,
        "connection.created",
        actor=c.id,
        subject_kind="connection",
        subject_id=conn.id,
        owner=c.id,
        detail={"driver": body.driver, "label": label},
    )
    return conn


@router.post("/profile/connections/{connection_id}/credential", response_model=ConnectionOut)
def put_credential(
    connection_id: str, body: Credential, request: Request, c: Caller = Depends(caller)
):
    """The credential sealed in the browser (S18.7.1): kept as it is until the connector
    collects it on its next report. A secret, replaced outright: an action, with no version
    (S13.8.6). The
    password again (S13.7.2), and only once an admin confirmed the pairing (S18.4.3)."""
    from .deps import recent_auth

    recent_auth(c)
    if not sealed.looks_sealed(body.sealed) or len(body.sealed) > 20000:
        raise refuse("sealed", "sealed-invalid", "Not a sealed credential.")
    with server(request).db.tx(user=c.id) as s:
        paired = manage.paired(s)
        if paired is None or paired.confirmedAt is None:
            raise refuse(
                None,
                "pairing-unconfirmed",
                "An admin must confirm the connector's pairing before a sign-in is sealed.",
                409,
            )
        row = _mine(s, c, connection_id)
        row.sealedCredential = body.sealed
        row.sealedAt = clock.now()
        row.signInAddress = None
        activity.record(
            s,
            "connection.credential",
            actor=c.id,
            subject_kind="connection",
            subject_id=row.id,
            owner=c.id,
        )
        s.flush()
        return connection_out(s, row, mine=True)


class ConnectionRecord(NewConnection):
    """A Connection as a draft saves it (S18.6): its driver chosen when it is made; its name
    and settings its owner's to change, the institution's address only with the password
    again. Its sign-in is never here: it is sealed apart (S18.7)."""


def _connection_current(ctx, row: Connection) -> dict:
    return {"driver": row.driver, "label": row.label, "settings": json.loads(row.settings)}


def _connection_update(ctx, row: Connection, body: ConnectionRecord) -> None:
    c = ctx.caller
    if body.driver != row.driver:
        raise refuse("driver", "driver-fixed", "Cannot change a connection's driver: make another.")
    changed = []
    label = body.label.strip()
    if not 1 <= len(label) <= 60:
        raise refuse("label", "label-invalid", "Must be a name of up to 60 letters.")
    if label != row.label:
        row.label = label
        changed.append("label")
    settings = _check_settings(row.driver, body.settings)
    text = json.dumps(settings, sort_keys=True)
    where = ADDRESS.get(row.driver)
    if where and settings.get(where) != json.loads(row.settings).get(where):
        from .deps import recent_auth

        recent_auth(c)  # where its credentials go: the password again (S13.7.2)
    if text != row.settings:
        row.settings = text
        changed.append("settings")
    if changed:
        activity.record(ctx.s, "connection.updated", actor=c.id, subject_kind="connection",
                        subject_id=row.id, owner=c.id, detail={"fields": changed})  # fmt: skip


def _connection_remove(ctx, row: Connection) -> None:
    """Remove (S18.6.4): its accounts' sync turns off, and the connector deletes its
    credentials at its next report."""
    s, c = ctx.s, ctx.caller
    # Removed and deleted together, as the table holds them (ck_Connection_removed).
    row.state = "removed"
    row.mark_deleted(c.id)
    row.removedAt = clock.now()
    row.sealedCredential = None
    row.sealedAt = None
    for a in s.scalars(ordered(select(Account).where(Account.connectionId == row.id), "default")):
        a.connectionId = None
        a.syncAccount = None
    activity.record(s, "connection.removed", actor=c.id, subject_kind="connection",
                    subject_id=row.id, owner=c.id, detail={"label": row.label})  # fmt: skip


save.register(
    save.Kind(
        prefix="Conn",
        entity=Connection,
        fields=ConnectionRecord,
        create=lambda ctx, record_id, body: _make(ctx.s, ctx.caller, body, record_id),
        editable=lambda ctx, record_id: _mine(ctx.s, ctx.caller, record_id),
        current=_connection_current,
        update=_connection_update,
        delete=_connection_remove,
        read=lambda ctx, record_id: connection_out(
            ctx.s, ctx.s.get(Connection, record_id), mine=True
        ),
    )
)
