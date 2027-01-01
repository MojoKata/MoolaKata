"""The /connector listener (requirements S18.4.3, docs/connector/protocol.md): what the
paired MoolaKata Connector calls. Everything but `hello` is signed by one of the connector's
keys: its action key, or, for a report that it is locked and `unpaired` only, its status key
(S18.4.2), checked by the gate before a byte of the body is read; every answer is signed back
by this server's link key (`links/gate.py`)."""

import math

from fastapi import APIRouter, Request
from sqlalchemy import false, select

from .. import ratelimit
from ..links import keys, signing
from ..links.gate import MULTIPART, Call, Gate, Kind, Unsigned
from ..links.routes import own
from ..store.entities.accounts import Account
from . import manage

# No protocol number: the connector of a release speaks to its own alone, each call naming
# it in `MK-Version` (protocol §5, S18.4.3).
KIND = Kind(
    scheme=signing.CONN,
    name="connector protocol",
    protocol=None,
    supported=(),
    nonces=lambda srv: srv.conn_nonces,
    limit=lambda srv: srv.conn_limit,
    unknown=lambda srv: srv.conn_unknown,
    release="connector",
    heard=lambda srv, found, version: manage.heard_version(srv, found[0], version),
)
gate = Gate(KIND)
router = APIRouter(prefix="/connector", include_in_schema=False)

# A pairing's body is a code and the connector's keys: a few kilobytes.
PAIR_BODY = 64 * 1024


def paired(status: bool = False):
    """The finder for a route only the paired connector calls, and which of its keys it signs
    with: the status key only where `status` allows it, since it can say no more than that the
    connector is locked, or unpaired (S18.4.2). Its calls count against that connector."""

    def find(srv, caller: signing.Caller):
        with srv.db.read(unscoped="connector.routes: find") as s:
            got = manage.by_key(s, caller.public)
        if got is None:
            raise signing.Refused("not-paired", reason="connector-unknown")
        if got[1] == "status" and not status:
            raise signing.Refused("call-action-key-needed")
        return got, keys.b64(caller.public)

    return find


@router.get("/hello")
def hello(request: Request):
    """Unsigned: this server's key and its fingerprint, so a connector can check it against
    the pairing code before sending anything. No release: that rides on
    signed answers alone (S13.6). 60 a minute from one address, as `/link`'s hello
    (S13.7.5.4), past them refused `limit` as the gate refuses an address."""
    srv = request.app.state.server
    host = request.client.host if request.client else None
    wait = srv.conn_unknown.hit(ratelimit.address_key(host))
    if wait:
        seconds = math.ceil(wait)
        refused = Unsigned("limit", wait, reason="address-calls-too-many", seconds=seconds)
        return gate.refusal(request, refused)
    k, fp = own(srv)
    return {
        "fingerprint": fp,
        "key": keys.b64(keys.raw_public(k.public_key())),
    }


@router.post("/pair")
@gate.route(max_body=PAIR_BODY)
def pair(call: Call):
    """The connector introduces itself with a pairing code, signed by its new action key,
    which the code vouches for (protocol §4.1)."""
    out = manage.answer_pair(call.srv, call.caller.public, call.json(), call.header("mk-version"))
    if "error" in out:
        raise signing.Refused(out["error"])
    return out


@router.post("/report")
@gate.route(paired(status=True))
def report(call: Call):
    srv, (row, which) = call.srv, call.found
    version = call.header("mk-version")
    if which == "status":
        # The status key's report: locked, and nothing more is taken or told (S18.5).
        out = manage.apply_locked(srv, row, version, call.address)
    else:
        out = manage.apply_report(srv, row, call.json(), version, call.address)
    srv.tasks.run_now("alerts")
    from .. import certs

    # This server's own certificate key, in every answer, so a key the connector hasn't pinned
    # is announced, signed, before it is in use (protocol §1.2): read at the address the
    # connector reaches this server at, as its pairing code's was (S18.4.1).
    if key := certs.own_key(srv, "connector"):
        out = {**out, "certificate": key}
    return out


@router.post("/connections/{connection_id}/credential/taken")
@gate.route(paired())
def credential_taken(call: Call, connection_id: str):
    row, _ = call.found
    at = call.json().get("sealedAt")
    if not manage.credential_taken(
        call.srv, row, connection_id, at if isinstance(at, str) else None
    ):
        raise signing.Refused("resource-not-found", reason="connection-unknown")
    return {"ok": True}


@router.post("/connections/{connection_id}/sign-in")
@gate.route(paired())
def sign_in(call: Call, connection_id: str):
    row, _ = call.found
    address = str(call.json().get("address") or "")
    if not address.startswith("https://"):
        raise signing.Refused("address-invalid", reason="sign-in-not-https")
    if len(address) >= manage.SIGN_IN_LONGEST:
        most = manage.SIGN_IN_LONGEST - 1
        raise signing.Refused("address-invalid", reason="sign-in-too-long", most=most)
    took = manage.sign_in_address(call.srv, row, connection_id, address)
    if took is None:
        raise signing.Refused("address-invalid", reason="sign-in-elsewhere")
    if not took:
        raise signing.Refused("resource-not-found", reason="connection-unknown")
    call.srv.tasks.run_now("alerts")
    return {"ok": True}


@router.post("/unpaired")
@gate.route(paired(status=True))
def unpaired(call: Call):
    """`moolakata-connector unpair` on the connector's host: this side ends the pairing as
    Unpair would (S18.4.4). Either key may say so: a locked connector, or one reset because its
    words were lost, has only its status key."""
    manage.unpair(call.srv, None, "unpaired-by-connector")
    return {"state": "ended"}


@router.post("/accounts/{account_id}/files")
@gate.route(paired(), body=(MULTIPART,))
def post_file(call: Call, account_id: str):
    """A driver's file for one account, through the same import as an upload (S18.8,
    protocol §4.4): multipart, one `file` part and a `meta` part."""
    from . import files

    srv, (row, _) = call.srv, call.found
    if row.confirmedAt is None:
        raise signing.Refused("not-confirmed", reason="connector-not-confirmed")
    try:
        data, meta = files.parts(call.request, call.body)
    except ValueError as e:
        raise signing.Refused("file-refused", reason=str(e)) from None
    connection_id = str(meta.get("connectionId") or "")
    with srv.db.read(unscoped="connector.routes: post file") as s:
        c = manage.connection_of(s, row, connection_id)
        a = s.scalars(
            select(Account).where(Account.id == account_id, Account.deleted == false())
        ).first()
        if c is None or a is None or a.connectionId != c.id or a.ownerId != c.ownerId:
            raise signing.Refused("account-not-synced")
    try:
        return files.post(srv, c, a, data, meta)
    except files.Limit as e:
        raise signing.Refused(e.code, float(e.retry_after), reason=e.reason) from None
    except files.Refused as e:
        raise signing.Refused(e.code, reason=e.reason, said=e.said, **e.values) from None
