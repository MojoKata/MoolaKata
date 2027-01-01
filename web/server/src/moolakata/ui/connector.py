"""Settings › Connector (requirements S16.18, S18.4): pairing with the MoolaKata Connector,
whether it is locked, its last report, and every Connection's state, owner and accounts, never
their credentials."""

import datetime as dt
import json

from fastapi import APIRouter, Depends, Request
from sqlalchemy import false, select

from .. import said, tandem
from ..connector import manage
from ..connector.manage import ConnectorError
from ..errors import Problem, passed_on
from ..links import keys
from ..people import owners
from ..store import scoping
from ..store.entities.accounts import Account
from ..store.entities.connector import Connection
from ..store.entities.users import User
from ..store.sortings import ordered
from .conventions import ExactRoute, Model, SaidText
from .deps import Caller, admin, recent_auth, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["connector"])


class InstitutionAccount(Model):
    name: str
    last4: str | None


class SyncedAccount(Model):
    id: str
    name: str
    syncAccount: str | None


class ConnectionOut(Model):
    id: str
    ownerId: str
    ownerName: str
    driver: str
    label: str
    state: str  # new, ok, needs-sign-in, failing, removed
    message: SaidText | None  # what its state means (S17.3.11)
    lastRunAt: dt.datetime | None
    lastRunAdded: int | None
    institutionAccounts: list[InstitutionAccount]
    accounts: list[SyncedAccount]
    credentialWaiting: bool  # sealed for the connector, not yet collected
    signInAddress: str | None
    signInHost: str | None = None  # shown on the button, so the page is known (S18.7.1)
    # Where its credentials go: the host they are sealed for (S18.7.1, S18.7.3), and for a
    # driver whose server its owner names, that address (the owner's own view only).
    host: str | None = None
    address: str | None = None
    # Its settings, for its owner's draft; never in Settings › Connector's list for admins.
    settings: dict | None = None
    createdAt: dt.datetime
    version: int


class ConnectorOut(Model):
    state: str  # none, pairing, paired
    fingerprint: str | None  # the connector's, four groups of four
    serverFingerprint: str  # this server's link key's
    sealingKey: str | None  # base64url, for the browser to seal credentials to (S18.7.1)
    locked: bool
    pairedAt: dt.datetime | None
    pairedBy: str | None
    confirmedAt: dt.datetime | None  # an admin compared the fingerprints (S18.4.3)
    confirmedBy: str | None
    lastAddress: str | None  # where its reports come from (S18.2.4.4)
    knownAddress: str | None  # the address admins accepted; a difference is alerted
    newAddress: str | None  # one it reported from that no admin has accepted (S18.5.4)
    lastReportAt: dt.datetime | None
    page: str | None  # the connector's own page, from its reports (S18.11.1)
    silentForSeconds: int | None  # from 15 minutes unheard on (S18.5.2)
    connectorVersion: str | None
    # While it runs another release than this server's, which it speaks to alone (S18.4.3):
    # both, and which to update.
    versionOther: SaidText | None = None
    # While a pairing code is out: the one waiting, or a replacement beside the paired one.
    codeExpiresAt: dt.datetime | None
    connections: list[ConnectionOut]


class PairingOut(Model):
    code: str  # shown once
    expiresAt: dt.datetime
    command: str  # what to run on the connector's host


def _host(address: str | None) -> str | None:
    from urllib.parse import urlsplit

    return urlsplit(address).hostname if address else None


def connection_out(s, c: Connection, mine: bool = False) -> ConnectionOut:
    """`mine`: for its owner, with its settings and the address they name."""
    owner = s.get(User, c.ownerId)
    settings = json.loads(c.settings)
    address = settings.get(manage.ADDRESS.get(c.driver, ""))
    return ConnectionOut(
        id=c.id,
        ownerId=c.ownerId,
        ownerName=owner.displayName,
        driver=c.driver,
        label=c.label,
        state=c.state,
        message=said.read(c, "message"),
        lastRunAt=c.lastRunAt,
        lastRunAdded=c.lastRunAdded,
        institutionAccounts=[
            InstitutionAccount(name=x["name"], last4=x.get("last4"))
            for x in json.loads(c.institutionAccounts)
        ],
        # What the connection keeps current, by name, as the connector's page shows it to
        # admins as well as its owner (S16.2): read as the server.
        accounts=[
            SyncedAccount(id=a.id, name=a.name, syncAccount=a.syncAccount)
            for a in s.execute(
                scoping.unscoped(
                    ordered(
                        select(Account.id, Account.name, Account.syncAccount).where(
                            Account.connectionId == c.id, Account.deleted == false()
                        ),
                        "default",
                        model=Account,
                    ),
                    "the accounts a connection keeps current",
                )
            )
        ],
        credentialWaiting=bool(c.sealedCredential),
        signInAddress=c.signInAddress,
        signInHost=_host(c.signInAddress),
        host=manage.bound_host(c.driver, settings),
        address=address if mine and isinstance(address, str) else None,
        settings=settings if mine else None,
        createdAt=c.createdAt,
        version=c.version,
    )


def view(s, srv) -> ConnectorOut:
    row = manage.current(s)
    own = keys.short(keys.own_public(srv)[1])
    if row is None:
        return ConnectorOut(
            state="none",
            fingerprint=None,
            serverFingerprint=own,
            sealingKey=None,
            locked=True,
            pairedAt=None,
            pairedBy=None,
            confirmedAt=None,
            confirmedBy=None,
            lastAddress=None,
            knownAddress=None,
            newAddress=None,
            lastReportAt=None,
            page=None,
            silentForSeconds=None,
            connectorVersion=None,
            codeExpiresAt=None,
            connections=[],
        )
    confirmed_by = owners.name(s, row.confirmedById) if row.confirmedById else None
    silent = manage.silent_for(row)
    # Beside the paired connector, a replacement code while it can be used (S16.18).
    code = manage.code_out(s)
    connections = s.scalars(
        ordered(
            select(Connection).where(
                Connection.connectorId == row.id,
                Connection.deleted == false(),
            ),
            "oldest first",
        )
    ).all()
    return ConnectorOut(
        state=row.state,
        fingerprint=keys.short(keys.fingerprint(keys.unb64(row.actionKey)))
        if row.actionKey
        else None,
        serverFingerprint=own,
        sealingKey=row.sealingKey,
        locked=row.locked,
        pairedAt=row.pairedAt,
        pairedBy=owners.name(s, row.pairedById),
        confirmedAt=row.confirmedAt,
        confirmedBy=confirmed_by,
        lastAddress=row.lastAddress,
        knownAddress=row.knownAddress,
        newAddress=row.newAddress,
        lastReportAt=row.lastReportAt,
        page=row.pageAddress,
        silentForSeconds=int(silent.total_seconds()) if silent else None,
        connectorVersion=row.connectorVersion,
        versionOther=version_other(row.connectorVersion),
        codeExpiresAt=code.codeExpiresAt if code else None,
        connections=[connection_out(s, c) for c in connections],
    )


def version_other(version: str | None) -> said.Said | None:
    """The connector's release when it is another than this server's (S18.4.3), in words."""
    if version is None or tandem.same(version):
        return None
    return said.Said("connector-version-other", tandem.values("connector", version))


@router.get("/settings/connector", response_model=ConnectorOut)
def get_connector(request: Request, c: Caller = Depends(admin)):
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        return view(s, srv)


@router.post("/settings/connector/pairings", response_model=PairingOut, status_code=201)
def pair(request: Request, c: Caller = Depends(admin)):
    """Pair (S18.4.1): a one-time code, valid 24 hours, shown once; the password again if given
    over 10 minutes ago (S13.7.2)."""
    recent_auth(c)
    srv = server(request)
    try:
        row, code = manage.pair_code(srv, c.id)
    except ConnectorError as e:
        raise passed_on(None, e) from None
    return PairingOut(
        code=code,
        expiresAt=row.codeExpiresAt,
        command=f"docker compose exec connector moolakata-connector pair {code}",
    )


@router.post("/settings/connector/confirm", response_model=ConnectorOut)
def confirm(request: Request, c: Caller = Depends(admin)):
    """Confirm (S18.4.3): the admin compared the fingerprint both sides show. Until then the
    connector gets no sealed credential and posts no file. The password again (S13.7.2)."""
    recent_auth(c)
    srv = server(request)
    if not manage.confirm(srv, c.id):
        raise Problem(404, "connector-not-paired")
    with srv.db.read(user=c.id) as s:
        return view(s, srv)


@router.post("/settings/connector/accept-address", response_model=ConnectorOut)
def accept_address(request: Request, c: Caller = Depends(admin)):
    """Accept (S18.2.4.4): the address the connector now reports from is its own. The
    password again (S13.7.2)."""
    recent_auth(c)
    srv = server(request)
    if not manage.accept_address(srv, c.id):
        raise Problem(404, "connector-not-paired")
    srv.tasks.run_now("alerts")
    with srv.db.read(user=c.id) as s:
        return view(s, srv)


@router.post("/settings/connector/unpair", response_model=ConnectorOut)
def unpair(request: Request, c: Caller = Depends(admin)):
    """Unpair (S18.4.4): the connector's key is refused from then on, every Connection stops
    and every account's sync turns off."""
    recent_auth(c)
    srv = server(request)
    if not manage.unpair(srv, c.id):
        raise Problem(404, "connector-not-paired")
    with srv.db.read(user=c.id) as s:
        return view(s, srv)
