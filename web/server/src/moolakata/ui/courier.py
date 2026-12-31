"""Settings › Courier (requirements S19.9, S19.5): pairing with MoolaKata Courier, its state,
when it was last heard from, what it runs and the hosts it reaches; and the credentials sealed
for it in the sections that set them (S19.6.2), never their values."""

import datetime as dt
import json

from fastapi import APIRouter, Depends, Request
from sqlalchemy import false, select

from .. import said
from ..courier import client, manage
from ..courier.client import CourierError
from ..errors import Problem, passed_on, refuse
from ..links import keys
from ..people import owners
from ..store.entities.courier import CourierCredential
from ..store.sortings import ordered
from .conventions import ExactRoute, Model, SaidText
from .deps import Caller, admin, recent_auth, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["courier"])


class CourierJob(Model):
    name: str
    lastAt: str  # when Courier last made the job's call, as it says it
    outcome: str  # ok, or the code of its refusal


class CourierHost(Model):
    """A host Courier reaches (S19.9): gathered from the section that sets it."""

    host: str
    what: str  # what reaches it: a price source's name, Email (SMTP), …
    section: str  # the Settings section that sets it, by its address
    lastAt: str | None
    outcome: str | None


class CourierCredentialOut(Model):
    """A credential sealed for Courier (S19.6.2): its setting and host, whether its box waits,
    when and by whom it was set. Never its value."""

    setting: str
    host: str
    waiting: bool  # sealed, not yet taken by Courier
    sealedAt: dt.datetime
    sealedBy: str
    setAt: dt.datetime | None
    setBy: str | None
    problem: str | None  # Courier's refusal of the last box, by its code


class CourierOut(Model):
    state: str  # none, pairing, paired
    # How the pairing's code reaches Courier (S19.5.2): folder, beside this server, confirmed
    # here; page, typed on Courier's page, which an admin confirms. None with none.
    via: str | None
    address: str  # where the server reaches Courier: the setting, else the compose files'
    fingerprint: str | None  # Courier's, four groups of four
    serverFingerprint: str  # this server's link key's
    # Its keys, base64url, for a browser to seal to once it checked the signature (S19.6.2).
    courierKey: str | None
    sealingKey: str | None
    sealingSignature: str | None
    # The server's address the pairing carried, which Courier pins its emails' links to, and
    # whether the public address is another now: Courier beside this server is paired again by
    # itself, one on its own needs a code (S19.7.3.2).
    pinnedAddress: str | None
    addressMoved: bool
    locked: bool
    wrongKey: bool  # its store did not open with the key this server holds (S19.4.3)
    lockedAlert: bool  # locked as the alert of S19.8.1 says
    pairedAt: dt.datetime | None
    pairedBy: str | None
    confirmedAt: dt.datetime | None
    confirmedBy: str | None
    lastHeardAt: dt.datetime | None
    silentForSeconds: int | None  # from 15 minutes unheard on (S19.8.2)
    lastFailure: str | None  # how the last call failed, by the protocol's code (S19.9)
    # Why: for a refusal Courier's words, as it said them, for the refused pill's tooltip
    # (S19.9), else the table's (S17.3.11).
    lastError: SaidText | None
    courierVersion: str | None
    protocol: int | None
    # While a pairing code is out: the one waiting, or a replacement beside the paired one.
    codeExpiresAt: dt.datetime | None
    jobs: list[CourierJob]
    hosts: list[CourierHost]
    credentials: list[CourierCredentialOut]


class CourierPairingOut(Model):
    # Shown while it can be used, for Courier's page; None when it was left for the Courier
    # beside this server, in the folder they share, and is never shown (S19.5.2).
    code: str | None
    expiresAt: dt.datetime
    via: str  # folder or page


class CourierCredentialIn(Model):
    """A credential sealed in the browser for Courier (S19.6.2): the box, the host it was
    sealed for, and when, which names the box."""

    box: str
    host: str
    sealedAt: dt.datetime


def _smtp(s, srv) -> list[CourierHost]:
    """The SMTP host, from Settings › Email, with the mail job's last call (S19.7.3)."""
    from .. import settings

    host = settings.get(s, "smtpHost")
    if not host:
        return []
    row = manage.paired(s)
    last = json.loads(row.jobs or "{}").get("mail", {}) if row is not None else {}
    return [
        CourierHost(
            host=f"{host}:{settings.get(s, 'smtpPort')}",
            what="Email (SMTP)",
            section="email",
            lastAt=last.get("at"),
            outcome=last.get("outcome"),
        )
    ]


# The hosts Courier reaches, each from the section that sets it (S19.9): each job's change adds
# its own source, which answers its hosts from the settings.
HOSTS: list = [_smtp]


def last_call(s, job: str) -> tuple[str | None, str | None]:
    """A job's last call and its outcome, as Courier's status said them, for its hosts'
    rows (S19.9)."""
    row = manage.paired(s)
    told = json.loads(row.jobs or "{}").get(job) if row is not None else None
    return (told["at"], told["outcome"]) if told else (None, None)


def _releases(s, srv) -> list[CourierHost]:
    """GitHub's, while any link allows downloads (S11.10.2.1)."""
    from ..links.workers import courier_hosts

    return courier_hosts(s, srv)


HOSTS.append(_releases)


def _jobs(row) -> list[CourierJob]:
    told = json.loads(row.jobs or "{}")
    return [
        CourierJob(name=k, lastAt=v["at"], outcome=v["outcome"]) for k, v in sorted(told.items())
    ]


def _credentials(s, row) -> list[CourierCredentialOut]:
    out = []
    for c in s.scalars(
        ordered(
            select(CourierCredential).where(
                CourierCredential.courierId == row.id, CourierCredential.deleted == false()
            ),
            "default",
        )
    ):
        out.append(
            CourierCredentialOut(
                setting=c.setting,
                host=c.host,
                waiting=c.sealedBox is not None,
                sealedAt=c.sealedAt,
                sealedBy=owners.name(s, c.sealedById),
                setAt=c.setAt,
                setBy=owners.name(s, c.setById) if c.setById else None,
                problem=c.problem,
            )
        )
    return out


def view(s, srv) -> CourierOut:
    row = manage.current(s)
    own = keys.short(keys.own_public(srv)[1])
    code = manage.code_out(s)
    base = {
        "address": client.address(s),
        "serverFingerprint": own,
        "codeExpiresAt": code.codeExpiresAt if code else None,
        "hosts": [h for source in HOSTS for h in source(s, srv)],
    }
    if row is None or row.state != "paired":
        return CourierOut(
            state="pairing" if row is not None else "none",
            via=row.via if row is not None else None,
            fingerprint=None,
            courierKey=None,
            sealingKey=None,
            sealingSignature=None,
            pinnedAddress=None,
            addressMoved=False,
            locked=True,
            wrongKey=False,
            lockedAlert=False,
            pairedAt=None,
            pairedBy=None,
            confirmedAt=None,
            confirmedBy=None,
            lastHeardAt=None,
            silentForSeconds=None,
            # A waiting pairing's last call to Courier, failed, by its code (S19.9).
            lastFailure=row.lastFailure if row is not None else None,
            lastError=said.read(row, "lastError") if row is not None else None,
            courierVersion=None,
            protocol=None,
            jobs=[],
            credentials=[],
            **base,
        )
    silent = manage.silent_for(row)
    return CourierOut(
        state="paired",
        via=row.via,
        fingerprint=keys.short(keys.fingerprint(keys.unb64(row.courierKey))),
        courierKey=row.courierKey,
        sealingKey=row.sealingKey,
        sealingSignature=row.sealingSignature,
        pinnedAddress=row.pinnedAddress,
        addressMoved=manage.address_moved(s, srv, row),
        locked=row.locked,
        wrongKey=row.wrongKey,
        lockedAlert=manage.locked_alert(row),
        pairedAt=row.pairedAt,
        pairedBy=owners.name(s, row.pairedById),
        confirmedAt=row.confirmedAt,
        confirmedBy=owners.name(s, row.confirmedById) if row.confirmedById else None,
        lastHeardAt=row.lastHeardAt,
        silentForSeconds=int(silent.total_seconds()) if silent else None,
        lastFailure=row.lastFailure,
        lastError=said.read(row, "lastError"),
        courierVersion=row.courierVersion,
        protocol=row.protocol,
        jobs=_jobs(row),
        credentials=_credentials(s, row),
        **base,
    )


STATUS = {"not-found": 404, "not-confirmed": 409, "host-changed": 422, "box-invalid": 422}
# Courier's refusals of what a box holds, at the dialog's field that typed it: a price source's
# key (S4.2.3), in the words of the browser's own check (`keyProblem`).
AT_FIELD = {"key-invalid": "apiKey"}


def _problem(e: CourierError) -> Problem:
    """The server's own codes as they are; a refusal of Courier's own, which its protocol
    names (courier/protocol.md §7), as `courier-refused` with Courier's words."""
    if e.code in CourierError.CODES or e.code == "not-found" or e.parts is not None:
        # The server's own, or Courier's with the values and pieces it made them from.
        return passed_on(None, e, STATUS.get(e.code, 502))
    return refuse(None, "courier-refused", 502, why=e.message)


@router.get("/settings/courier", response_model=CourierOut)
def get_courier(request: Request, c: Caller = Depends(admin)):
    srv = server(request)
    with srv.db.read(user=c.id) as s:
        return view(s, srv)


@router.post("/settings/courier/pairings", response_model=CourierPairingOut, status_code=201)
def pair(request: Request, c: Caller = Depends(admin)):
    """Pair (S19.5.1): a one-time code, valid 24 hours, left for the Courier beside this server
    in the folder they share, or shown for Courier's page (S19.5.2); the server then calls
    Courier's address every 15 seconds until Courier answers with it. The password again
    (S13.7.2)."""
    recent_auth(c)
    srv = server(request)
    row, code = manage.pair_code(srv, c.id)
    srv.tasks.run_now("courier")
    return CourierPairingOut(
        code=code,
        expiresAt=row.codeExpiresAt,
        via=row.via,
    )


@router.post("/settings/courier/confirm", response_model=CourierOut)
def confirm(request: Request, c: Caller = Depends(admin)):
    """Confirm (S19.5.2, S19.5.3): the admin compared the fingerprints; the store key is made
    and handed to Courier, which makes its store. The password again (S13.7.2)."""
    recent_auth(c)
    srv = server(request)
    try:
        if not manage.confirm(srv, c.id):
            raise Problem(404, "courier-unpaired")
    except CourierError as e:
        raise _problem(e) from None
    with srv.db.read(user=c.id) as s:
        return view(s, srv)


@router.post("/settings/courier/unpair", response_model=CourierOut)
def unpair(request: Request, c: Caller = Depends(admin)):
    """Unpair (S19.5.5): Courier told to delete its store, keys and pairing; the server forgets
    its keys and the store key, and the boxes waiting. The password again (S13.7.2)."""
    recent_auth(c)
    srv = server(request)
    if manage.unpair(srv, c.id) is None:
        raise Problem(404, "courier-unpaired")
    from .prices import apply_egress

    apply_egress(srv)
    srv.tasks.run_now("alerts")
    with srv.db.read(user=c.id) as s:
        return view(s, srv)


@router.post("/settings/courier/credentials/{setting}", response_model=CourierOut)
def seal_credential(
    setting: str, body: CourierCredentialIn, request: Request, c: Caller = Depends(admin)
):
    """A credential typed in its section, sealed in the browser for Courier (S19.6.2): stored
    as a box the server cannot open, handed to an unlocked Courier at once (else at its next
    check), so a key Courier refuses is refused here, at its field. The password again
    (S13.7.2). An action, as sealing a Connection's credential is (S18.7.1): no draft is saved
    against a credential, and a newer box wins by when it was sealed, not by a version."""
    recent_auth(c)
    srv = server(request)
    try:
        problem = manage.seal(
            srv, setting, body.host, body.box, body.sealedAt.astimezone(dt.UTC), c.id
        )
    except CourierError as e:
        raise _problem(e) from None
    if problem in AT_FIELD:
        # Courier opened it and refused what it holds: said at the dialog's field, in the
        # words the browser's own check uses (S4.2.3), never Courier's.
        raise refuse(AT_FIELD[problem], problem)
    with srv.db.read(user=c.id) as s:
        return view(s, srv)
