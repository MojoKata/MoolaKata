"""Pairing, the store key, the minute's status check and the credentials sealed for Courier
(requirements S19.4, S19.5, S19.6, S19.8; docs/courier/protocol.md). One Courier is paired at a
time. The server calls Courier, and Courier answers; nothing here takes a call from it."""

import datetime as dt
import hashlib
import json
import logging
import os
import secrets
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import false, select

from .. import activity, clock, ids, settings
from ..links import keys
from ..store.entities.courier import Courier, CourierCredential
from ..store.repos import secrets as secret_repo
from ..store.sortings import ordered
from . import client
from .client import CourierError, Peer

log = logging.getLogger("moolakata.courier")

CODE_HOURS = 24
POLL_SECONDS = 15  # while a code waits, Courier's address is called this often (S19.5.2)
SILENT_MINUTES = 15  # not heard from for this long: the alert of S19.8.2
LOCKED_MINUTES = 5  # still locked this long after the key was handed over: S19.8.1
STORE_KEY = "storeKey"  # the store key's secret, on the Courier's row (S14.4)
# What the Courier key signs of the sealing key (S19.6.2), as Courier signs it.
SEALING_LABEL = b"moolakata courier sealing key\x00"
# Courier's refusals of a box that end it, one problem each (courier/protocol.md §7): one
# sealed for another Courier, one older than the credential Courier holds, one that names no
# setting, no box or no time, or holds another credential than it is sent as (S19.6.2), and a
# price source's key not in the shape a source gives one (S4.2.3).
BOX_ENDED = ("box-unopened", "credential-older", "credential-unnamed", "credential-unsealed",
             "credential-other", "price-key-invalid")  # fmt: skip
# The store does not open with the key (S19.4.3).
NO_STORE = ("store-key-wrong", "store-missing")

# The settings whose credentials Courier keeps (S19.6.1) and the credentials route takes, each
# with the host its section names now, which a box must be sealed for: each job's change adds
# its own (a price source's key).
CREDENTIALS: dict[str, Callable] = {}
# Those sealed inside their own section's save instead, their host a field of the same section
# (S19.6.2): the route refuses them, as their host and their box change together.
IN_SAVE: dict[str, Callable] = {
    # The SMTP password, bound to Settings › Email's host (S16.2).
    "smtpPassword": lambda s: settings.get(s, "smtpHost"),
}


# The codes of a call that did not get Courier's own answer (S19.9): nothing answered, or what
# answered is not the Courier paired. Any other is Courier's own refusal, its words kept for
# Settings › Courier's refused pill.
NOT_ITS_OWN = ("unreachable", "not-moolakata-courier", "certificate-mismatch", "answer-unsigned",
               "answer-invalid")  # fmt: skip
REFUSAL_TEXT = 500  # the most of Courier's words kept


def failed(row: Courier, e: CourierError | None) -> None:
    """The last call's failure on the row (None: it answered): its code, and why, by the
    table's code and values, or for a refusal Courier's own words, as they came (S17.3.11)."""
    from .. import said

    row.lastFailure = e.code if e is not None else None
    why = said.of(e) if e is not None else None
    if why is not None and why.code == said.GIVEN:
        why = said.given(why.values["words"][:REFUSAL_TEXT])
    said.keep(row, "lastError", why)


def named_host(s, setting: str) -> str | None:
    """The host a setting's credential is bound to as its section names it now, or None."""
    f = CREDENTIALS.get(setting) or IN_SAVE.get(setting)
    return f(s) if f is not None else None


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def encode_code(fp: str, secret: str) -> str:
    """A pairing code (S19.5.1): `mkc1.` and base64url of the server's link-key fingerprint and
    a one-time secret, in the form of a link code."""
    raw = json.dumps({"f": fp, "c": secret}, separators=(",", ":")).encode()
    return "mkc1." + keys.b64(raw)


def code_out(s, now: dt.datetime | None = None) -> Courier | None:
    """The pairing whose code can still be used, until it is, expires or is withdrawn."""
    return s.scalars(
        ordered(
            select(Courier).where(
                Courier.deleted == false(),
                Courier.state == "pairing",
                Courier.codeExpiresAt > (now or clock.now()),
            ),
            "default",
        )
    ).first()


def paired(s) -> Courier | None:
    return s.scalars(
        select(Courier).where(Courier.deleted == false(), Courier.state == "paired")
    ).first()


def current(s) -> Courier | None:
    """The Courier paired now, else the pairing whose code can still be used."""
    return paired(s) or code_out(s)


def peer(s, row: Courier) -> Peer:
    return Peer(client.address(s), keys.unb64(row.courierKey), row.certificate)


# The file in the folder shared with the Courier beside the server where a code waits for it,
# as Courier reads it (S19.5.2).
CODE_FILE = "code"


def folder(srv) -> Path | None:
    """The folder this server shares with the Courier installed beside it (S19.5.2), when it is
    there and this account can write to it; None for a Courier installed on its own."""
    at = srv.config.pairing_dir
    if at is None or not at.is_dir():
        return None
    if not os.access(at, os.W_OK | os.X_OK):
        log.warning("the folder shared with Courier, %s, cannot be written: pair on its page", at)
        return None
    return at


def _leave(at: Path, code: str) -> None:
    """The code left for the Courier beside the server: whole or not at all, readable by its
    account, and by no one the folder does not let in (S19.5.2)."""
    tmp = at / f".{CODE_FILE}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w") as f:
        f.write(code + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, at / CODE_FILE)


def withdraw(srv) -> None:
    """The code left for the Courier beside the server taken away: once it paired, or once the
    code expired or was withdrawn, so neither side pairs with it again (S19.5.2)."""
    at = folder(srv)
    if at is not None:
        (at / CODE_FILE).unlink(missing_ok=True)


def pair_code(srv, by: str) -> tuple[Courier, str | None]:
    """Settings › Courier › Pair (S19.5.1): a code valid 24 hours, of which only the secret's
    hash is kept, a code already out withdrawn by the new one. With the folder shared with the
    Courier beside the server, it is left there and never shown (None), and the pairing it
    makes is confirmed here (S19.5.2); else it is shown, for Courier's page."""
    at = folder(srv)
    with srv.db.tx(unscoped="courier.manage: pair code") as s:
        own = keys.private_key(s, srv.keys.secrets, by)
        fp = keys.fingerprint(keys.raw_public(own.public_key()))
        for old in s.scalars(
            ordered(
                select(Courier).where(Courier.deleted == false(), Courier.state == "pairing"),
                "default",
            )
        ):
            old.state, old.endedAt, old.endedById = "ended", clock.now(), by
        secret = secrets.token_urlsafe(24)
        row = Courier(
            id=ids.new_id("Cour"),
            state="pairing",
            codeHash=_hash(secret),
            codeExpiresAt=clock.now() + dt.timedelta(hours=CODE_HOURS),
            via="folder" if at is not None else "page",
            pairedById=by,
        )
        s.add(row)
        activity.record(s, "courier.pairing", actor=by, for_admins=True)
        s.flush()
    code = encode_code(fp, secret)
    if at is not None:
        _leave(at, code)
    # Courier's address may be reached from now on, while the code waits (S13.5).
    from ..ui.prices import apply_egress

    apply_egress(srv)
    return row, None if at is not None else code


def pair_at_install(srv) -> bool:
    """A Courier installed beside the server is paired at the first start (S19.5.2): once the
    server is unlocked with no Courier ever paired, a code is left in the folder they share,
    and again when one left there expired unanswered. An admin's Unpair ends that: pairing
    again is Settings › Courier › Pair. True when a code was left."""
    if folder(srv) is None:
        return False
    with srv.db.read(unscoped="courier.manage: pair at install") as s:
        rows = list(
            s.scalars(ordered(select(Courier).where(Courier.deleted == false()), "default"))
        )
        # Only codes this server left itself, none ever answered, none ended by an admin.
        mine = (r.via == "folder" and r.pairedAt is None and r.pairedById == ids.SYSTEM
                and r.endedById in (None, ids.SYSTEM) for r in rows)  # fmt: skip
        if not all(mine) or code_out(s) is not None:
            return False
    pair_code(srv, ids.SYSTEM)
    log.info("left a pairing code for the Courier beside this server")
    return True


def _end(s, row: Courier, by: str, reason: str) -> None:
    """Unpair (S19.5.5), or a pairing replaced: the store key forgotten, the boxes still
    waiting deleted, and every credential shown as not set."""
    row.state, row.endedAt, row.endedById = "ended", clock.now(), by
    row.codeHash = row.codeExpiresAt = None
    secret_repo.remove(s, "Courier", row.id, STORE_KEY)
    for c in s.scalars(
        ordered(
            select(CourierCredential).where(
                CourierCredential.courierId == row.id, CourierCredential.deleted == false()
            ),
            "default",
        )
    ):
        c.sealedBox = None
        c.mark_deleted(by)
    activity.record(s, f"courier.{reason}", actor=by, for_admins=True)


def poll_pairing(srv) -> bool:
    """While a code waits (S19.5.2): `hello`, then `pair` with the HMAC under the code's
    secret. Courier's answer, signed by the key `hello` named and under the same HMAC, names its
    certificate, which must be the one it was served over. True once paired."""
    from ..mail import address as public_address

    with srv.db.read(unscoped="courier.manage: poll pairing") as s:
        row = code_out(s)
        if row is None:
            return False
        row_id, code_key, where = row.id, bytes.fromhex(row.codeHash), client.address(s)
        # The server's address, signed with the call: Courier pins its emails' links to it
        # (S19.3.5.1).
        pinned = public_address(s, srv.config)
    from .. import net

    said, _ = client.hello(srv, Peer(where, None, net.ANY_KEY))
    if said.get("state") != "waiting" or not isinstance(said.get("key"), str):
        return False
    try:
        public = keys.unb64(said["key"])
    except ValueError:
        public = b""
    if len(public) != 32:
        raise CourierError("answer-invalid", reason="courier-key-unread")
    out, shown = client.call(
        srv,
        Peer(where, public, net.ANY_KEY),
        "pair",
        {"version": srv.version, "address": pinned},
        code_key,
    )
    if out.get("key") != said["key"] or not shown or out.get("certificate") != shown:
        raise CourierError("certificate-mismatch", reason="courier-answer-key-other")
    now = clock.now()
    with srv.db.tx(unscoped="courier.manage: paired") as s:
        row = s.get(Courier, row_id)
        if row is None or row.state != "pairing" or row.codeExpiresAt <= now:
            return False
        for old in s.scalars(
            ordered(
                select(Courier).where(Courier.deleted == false(), Courier.state == "paired"),
                "default",
            )
        ):
            _end(s, old, row.pairedById, "replaced")
        row.state = "paired"
        row.codeHash = row.codeExpiresAt = None
        row.courierKey = keys.b64(public)
        row.certificate = shown
        row.pinnedAddress = pinned
        row.pairedAt = row.lastHeardAt = now
        failed(row, None)  # it answered
        row.courierVersion = out.get("version") if isinstance(out.get("version"), str) else None
        row.protocol = out.get("protocol") if isinstance(out.get("protocol"), int) else None
        row.locked = True
        activity.record(
            s,
            "courier.paired",
            actor=row.pairedById,
            for_admins=True,
            detail={"fingerprint": keys.short(keys.fingerprint(public))},
        )
        via, by = row.via, row.pairedById
    if via == "folder":
        # The code went only through the folder the two share, never shown: no one else can
        # have answered it, so no fingerprints wait to be compared (S19.5.2).
        withdraw(srv)
        try:
            confirm(srv, by)
        except CourierError as e:
            log.info("Courier beside this server did not take its store key yet (%s)", e.code)
    return True


def _store_key(srv, row_id: str, by: str) -> str:
    """The store key (S19.4.1): made at the confirmation and kept as a secret, or the one kept."""
    with srv.db.tx(unscoped="courier.manage: store key") as s:
        held = secret_repo.use(s, srv.keys.secrets, "Courier", row_id, STORE_KEY)
        if held is None:
            held = keys.b64(secrets.token_bytes(32))
            secret_repo.put(s, srv.keys.secrets, "Courier", row_id, STORE_KEY, held, by)
        return held


def signed_by(signer: bytes, label: bytes, key: bytes, signature: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(signer).verify(signature, label + key)
    except InvalidSignature, ValueError:
        return False
    return True


def _unlock(srv, row: Courier, by: str) -> dict:
    """`unlock` with the store key, making the store at the confirmation (S19.5.3); the sealing
    key it answers must be signed by the Courier key."""
    with srv.db.read(unscoped="courier.manage: unlock") as s:
        where = peer(s, row)
    key = _store_key(srv, row.id, by)
    out, _ = client.call(srv, where, "unlock", {"key": key, "make": row.sealingKey is None})
    try:
        sealing = keys.unb64(str(out.get("sealingKey") or ""))
        signature = keys.unb64(str(out.get("sealingSignature") or ""))
    except ValueError:
        sealing = signature = b""
    if len(sealing) != 32 or not signed_by(where.public, SEALING_LABEL, sealing, signature):
        raise CourierError("answer-invalid", reason="courier-sealing-unsigned")
    if row.sealingKey is not None and keys.b64(sealing) != row.sealingKey:
        raise CourierError("answer-invalid", reason="courier-sealing-other")
    return {"sealingKey": keys.b64(sealing), "sealingSignature": keys.b64(signature)}


def confirm(srv, by: str) -> bool:
    """Settings › Courier › Confirm (S19.5.2, S19.5.3): an admin compared the fingerprints. The
    store key is made and handed over, and Courier makes its store and sealing key. False when
    no Courier is paired; CourierError when it cannot be reached."""
    with srv.db.read(unscoped="courier.manage: confirm") as s:
        row = paired(s)
    if row is None:
        return False
    if row.confirmedAt is not None:
        return True
    sealing = _unlock(srv, row, by)
    with srv.db.tx(unscoped="courier.manage: confirmed") as s:
        row = s.get(Courier, row.id)
        row.confirmedAt, row.confirmedById = clock.now(), by
        row.sealingKey, row.sealingSignature = sealing["sealingKey"], sealing["sealingSignature"]
        row.locked, row.wrongKey, row.keyHandedAt = False, False, None
        failed(row, None)
        row.lastHeardAt = clock.now()
        activity.record(s, "courier.confirmed", actor=by, for_admins=True)
    return True


def unpair(srv, by: str) -> bool | None:
    """Settings › Courier › Unpair (S19.5.5): Courier told to delete its store, keys and
    pairing, and the pairing ended here whether or not it could be. None when there was
    nothing to unpair; else whether Courier was told."""
    with srv.db.read(unscoped="courier.manage: unpair") as s:
        rows = list(
            s.scalars(
                ordered(
                    select(Courier).where(
                        Courier.deleted == false(), Courier.state.in_(("paired", "pairing"))
                    ),
                    "default",
                )
            )
        )
        told_to = [peer(s, r) for r in rows if r.state == "paired" and r.courierKey]
    if not rows:
        return None
    told = False
    for where in told_to:
        try:
            client.call(srv, where, "unpair", {})
            told = True
        except CourierError as e:
            log.info("Courier could not be told to unpair: %s", e.code)
    with srv.db.tx(unscoped="courier.manage: unpaired") as s:
        for r in rows:
            r = s.get(Courier, r.id)
            if r.state != "ended":
                _end(s, r, by, "unpaired")
    withdraw(srv)
    return told


def _jobs(v) -> str:
    """Each job's last call and outcome as Courier said them, kept only in their shape."""
    out = {}
    if isinstance(v, dict):
        for name, last in list(v.items())[:50]:
            if isinstance(name, str) and isinstance(last, dict):
                at, outcome = last.get("at"), last.get("outcome")
                if isinstance(at, str) and isinstance(outcome, str):
                    out[name[:40]] = {"at": at[:40], "outcome": outcome[:40]}
    return json.dumps(out, sort_keys=True)


def check(srv, ctx=None) -> None:
    """The minute's task (S19.8): a waiting pairing finished, Courier's status read, a locked
    Courier handed its store key at once (S19.4.2), and the boxes waiting handed over
    (S19.6.2). Admins' alerts are looked at again when what they rest on changes."""
    pair_at_install(srv)
    with srv.db.read(unscoped="courier.manage: check") as s:
        out = code_out(s)
        waiting, admin_waits = out is not None, out is not None and out.pairedById != ids.SYSTEM
    if not waiting:
        withdraw(srv)  # a code left in the folder that expired, or was withdrawn
    if waiting:
        try:
            if poll_pairing(srv):
                # Its addresses, from which the server answers nothing (S19.3.3).
                from ..ui.prices import apply_egress

                apply_egress(srv)
            else:
                _pairing_error(srv, None)
        except CourierError as e:
            log.info("Courier did not finish the pairing yet: %s", e.code)
            _pairing_error(srv, e)
        # An admin waits on a code they made; one this server left itself is looked at on
        # the minute.
        if ctx is not None and admin_waits:
            ctx.again(POLL_SECONDS)
    with srv.db.read(unscoped="courier.manage: check") as s:
        row = paired(s)
        if row is None:
            return
        where = peer(s, row)
    repair_moved(srv)
    if row.via == "folder" and row.confirmedAt is None:
        # Confirmed here (S19.5.2), once its store key reaches it.
        try:
            confirm(srv, row.pairedById)
        except CourierError as e:
            log.info("Courier beside this server did not take its store key yet (%s)", e.code)
        with srv.db.read(unscoped="courier.manage: check") as s:
            row = s.get(Courier, row.id)
    before = alerting(row)
    try:
        said, _ = client.call(srv, where, "status", {})
    except CourierError as e:
        with srv.db.tx(unscoped="courier.manage: unheard") as s:
            failed(s.get(Courier, row.id), e)
        _alerts_moved(srv, row.id, before)
        return
    locked = said.get("locked") is not False
    with srv.db.tx(unscoped="courier.manage: heard") as s:
        row = s.get(Courier, row.id)
        row.lastHeardAt, row.locked = clock.now(), locked
        failed(row, None)
        row.courierVersion = said.get("version") if isinstance(said.get("version"), str) else None
        row.protocol = said.get("protocol") if isinstance(said.get("protocol"), int) else None
        row.jobs = _jobs(said.get("jobs"))
        if not locked:
            row.keyHandedAt, row.wrongKey = None, False
            row.capReachedAt = _cap(said, row.capReachedAt)
    if row.confirmedAt is not None and locked:
        _hand_key(srv, row)
    with srv.db.read(unscoped="courier.manage: check") as s:
        row = s.get(Courier, row.id)
    if row.confirmedAt is not None and not row.locked:
        handed = hand_credentials(srv, row)
        forget_unnamed(srv, row, said.get("credentials"), handed)
    _alerts_moved(srv, row.id, before)


def address_moved(s, srv, row: Courier | None) -> bool:
    """Whether the server's address is another than the one Courier was paired with, which it
    pins its emails' links to (S19.7.3.2)."""
    from ..mail import address as public_address

    return (
        row is not None
        and row.state == "paired"
        and row.pinnedAddress != public_address(s, srv.config)
    )


def repair_moved(srv) -> bool:
    """A public address changed since the pairing pairs Courier again by itself (S19.7.3.2): a
    Courier beside the server through the folder they share, as Pair does, the new pairing
    carrying the new address; one on its own needs a code given on its page, which Settings ›
    Courier says. True when a code was left."""
    if folder(srv) is None:
        return False
    with srv.db.read(unscoped="courier.manage: address moved") as s:
        row = paired(s)
        if not address_moved(s, srv, row) or row.via != "folder" or code_out(s) is not None:
            return False
    pair_code(srv, ids.SYSTEM)
    log.info("the server's address changed: left a code to pair the Courier beside it again")
    return True


def _pairing_error(srv, e: CourierError | None) -> None:
    """A waiting pairing's last call to Courier, failed or answered (None), for Settings ›
    Courier to show while it cannot reach Courier (S19.9)."""
    with srv.db.tx(unscoped="courier.manage: pairing tried") as s:
        row = code_out(s)
        if row is not None and row.lastFailure != (e.code if e is not None else None):
            failed(row, e)


def _cap(said: dict, since: dt.datetime | None) -> dt.datetime | None:
    """When mail's daily send cap was reached, while Courier's status says it is (S19.8.3)."""
    limits = said.get("limits")
    mail = limits.get("mail") if isinstance(limits, dict) else None
    if not isinstance(mail, dict) or mail.get("capped") is not True:
        return None
    return since or clock.now()


def forget_unnamed(srv, row: Courier, held, handed: frozenset = frozenset()) -> None:
    """Courier holds a setting's credential only while its section names the host it is bound
    to and the server knows it set: one whose host changed in Settings, or that was cleared, is
    forgotten (`credential` with `forget`, S19.6.3). `held` is the status's `{setting: host}`."""
    if not isinstance(held, dict) or not held:
        return
    with srv.db.read(unscoped="courier.manage: credentials held") as s:
        where = peer(s, row)
        live = {
            c.setting: c.host
            for c in s.scalars(
                ordered(
                    select(CourierCredential).where(
                        CourierCredential.courierId == row.id,
                        CourierCredential.deleted == false(),
                        CourierCredential.setAt.is_not(None),
                    ),
                    "default",
                )
            )
        }
        named = {k: (named_host(s, k) or "").lower() for k in {*CREDENTIALS, *IN_SAVE}}
    said = sorted((k, v) for k, v in held.items() if isinstance(k, str) and isinstance(v, str))
    for setting, host in said:
        if setting in handed or (live.get(setting) == host and named.get(setting) == host):
            continue
        try:
            client.call(srv, where, "credential", {"setting": setting, "forget": True})
        except CourierError as e:
            log.info("Courier did not forget a credential: %s", e.code)
            return
        log.info("Courier forgot the credential %s, bound to a host no section names", setting)


def _hand_key(srv, row: Courier) -> None:
    """A locked Courier given its store key at once (S19.4.2); one whose store does not open
    with it is marked so, for the alert (S19.4.3)."""
    try:
        _unlock(srv, row, ids.SYSTEM)
    except CourierError as e:
        with srv.db.tx(unscoped="courier.manage: key refused") as s:
            r = s.get(Courier, row.id)
            r.keyHandedAt = r.keyHandedAt or clock.now()
            r.wrongKey = e.code in NO_STORE
            failed(r, e)
        return
    with srv.db.tx(unscoped="courier.manage: unlocked") as s:
        r = s.get(Courier, row.id)
        r.locked, r.wrongKey, r.keyHandedAt = False, False, None
        failed(r, None)
    log.info("Courier was locked: unlocked it")


def _alerts_moved(srv, row_id: str, before: tuple) -> None:
    with srv.db.read(unscoped="courier.manage: alerts") as s:
        row = s.get(Courier, row_id)
    if row is not None and alerting(row) != before:
        srv.tasks.run_now("alerts")


def hand_credentials(srv, row: Courier) -> frozenset[str]:
    """Each box waiting, handed to the unlocked Courier (`credential`); deleted once it is
    taken, or once Courier refused it for good, which the section then says (S19.6.2)."""
    with srv.db.read(unscoped="courier.manage: credentials") as s:
        where = peer(s, row)
        boxes = [
            (c.id, c.setting, c.sealedBox, c.sealedAt, c.sealedById)
            for c in s.scalars(
                ordered(
                    select(CourierCredential).where(
                        CourierCredential.courierId == row.id,
                        CourierCredential.deleted == false(),
                        CourierCredential.sealedBox.is_not(None),
                    ),
                    "default",
                )
            )
        ]
    handed: set[str] = set()
    for cid, setting, box, sealed_at, by in boxes:
        at = sealed_at.isoformat()
        handed.add(setting)
        try:
            out, _ = client.call(
                srv, where, "credential", {"setting": setting, "box": box, "sealedAt": at, "by": by}
            )
        except CourierError as e:
            if e.code not in BOX_ENDED:
                return frozenset(handed)  # locked or out of reach: it waits for the next check
            out = {"problem": e.code}
        with srv.db.tx(unscoped="courier.manage: credential taken") as s:
            c = s.get(CourierCredential, cid)
            # A box sealed since this one went out stays for the next check.
            if c is None or c.deleted or c.sealedAt != sealed_at:
                continue
            c.sealedBox = None
            if "problem" in out:
                c.problem = out["problem"]
                continue
            if out.get("filed") is not True or out.get("sealedAt") != at:
                c.problem = "answer-invalid"
                continue
            c.setAt, c.setById, c.problem = clock.now(), by, None
            if isinstance(out.get("host"), str):
                c.host = out["host"][:253]
    return frozenset(handed)


def seal(srv, setting: str, host: str, box: str, sealed_at: dt.datetime, by: str) -> str | None:
    """A credential bound to a host its section does not change (a price source's key), typed
    there and sealed in the browser for Courier (S19.6.2): kept as a box the server cannot open,
    and handed to an unlocked Courier at once, so what Courier refuses of it is said by the
    dialog that set it (a key not in a key's shape, S4.2.3); a Courier locked or away takes it
    at its next check. Answers the code Courier refused this box with, or None."""
    with srv.db.tx(unscoped="courier.manage: seal") as s:
        _confirmed(s)
        if setting not in CREDENTIALS:
            raise CourierError(
                "resource-not-found", reason="courier-credential-unknown", setting=setting
            )
        keep_box(s, setting, CREDENTIALS[setting](s), host, box, sealed_at, by)
    with srv.db.read(unscoped="courier.manage: seal") as s:
        row = paired(s)
    if row is None or row.locked:
        srv.tasks.run_now("courier")
        return None
    hand_credentials(srv, row)
    with srv.db.read(unscoped="courier.manage: sealed") as s:
        c = credential(s, setting)
        if c is None or c.sealedBox is not None or c.sealedAt != sealed_at:
            return None
        return c.problem


def _confirmed(s) -> Courier:
    """The Courier paired and confirmed, which a box is sealed for; CourierError else."""
    row = paired(s)
    if row is None or row.confirmedAt is None or row.sealingKey is None:
        raise CourierError("not-confirmed", reason="courier-unconfirmed")
    return row


def keep_box(s, setting: str, named: str | None, host: str, box: str, sealed_at: dt.datetime,
             by: str) -> None:  # fmt: skip
    """A box kept for Courier in this session, sealed for `host`, which must be `named`, the
    host its section names: by the credentials route, or inside the section's own save when its
    host is a field of it (S19.6.2). Raises CourierError."""
    from ..connector.sealed import looks_sealed

    row = _confirmed(s)
    if not named or named.lower() != host.lower():
        raise CourierError("host-changed", reason="courier-host-changed", host=named or "none")
    if not looks_sealed(box):
        raise CourierError("box-invalid", reason="courier-box-invalid")
    c = s.scalars(
        select(CourierCredential).where(
            CourierCredential.courierId == row.id,
            CourierCredential.setting == setting,
            CourierCredential.deleted == false(),
        )
    ).first()
    if c is None:
        c = CourierCredential(
            id=ids.new_id("CrCrd"),
            courierId=row.id,
            setting=setting,
            host=host.lower(),
            sealedAt=sealed_at,
            sealedById=by,
        )
        s.add(c)
    c.host, c.sealedBox, c.sealedAt, c.sealedById, c.problem = (
        host.lower(),
        box,
        sealed_at,
        by,
        None,
    )
    activity.record(
        s, "courier.credential-sealed", actor=by, for_admins=True,
        detail={"setting": setting, "host": host.lower()},
    )  # fmt: skip


def clear(s, setting: str, by: str) -> bool:
    """A credential's host changed in its section (S19.6.3): the server's record of it, and any
    box waiting, gone, so the section asks for it again for the new host. False when none was
    set. Courier is told after the save (`forget`)."""
    row = paired(s)
    if row is None:
        return False
    c = s.scalars(
        select(CourierCredential).where(
            CourierCredential.courierId == row.id,
            CourierCredential.setting == setting,
            CourierCredential.deleted == false(),
        )
    ).first()
    if c is None:
        return False
    c.sealedBox = None
    c.mark_deleted(by)
    return True


def credential(s, setting: str) -> CourierCredential | None:
    """The paired Courier's credential for a setting, set or its box waiting, whatever host it
    is bound to."""
    row = paired(s)
    if row is None:
        return None
    return s.scalars(
        select(CourierCredential).where(
            CourierCredential.courierId == row.id,
            CourierCredential.setting == setting,
            CourierCredential.deleted == false(),
        )
    ).first()


def bound_here(s, setting: str) -> bool:
    """Whether a credential is set or waits for the host its section names now (S19.6.3)."""
    c = credential(s, setting)
    named = named_host(s, setting)
    return (
        c is not None
        and bool(named)
        and c.host == named.lower()
        and (c.setAt is not None or c.sealedBox is not None)
    )


def forget(srv, setting: str) -> None:
    """Courier told to delete the credential it holds for a setting whose host changed. Best
    effort: one Courier still holds is bound to the old host, so it is sent nowhere new
    (S19.6.3)."""
    with srv.db.read(unscoped="courier.manage: forget") as s:
        row = paired(s)
        if row is None or row.confirmedAt is None:
            return
        where = peer(s, row)
    try:
        client.call(srv, where, "credential", {"setting": setting, "forget": True})
    except CourierError as e:
        log.info("Courier was not told to forget %s: %s", setting, e.code)


def silent_for(row: Courier, now: dt.datetime | None = None) -> dt.timedelta | None:
    """How long since Courier was last heard from, once that is 15 minutes (S19.8.2)."""
    if row.state != "paired":
        return None
    since = row.lastHeardAt or row.pairedAt
    if since is None:
        return None
    gap = (now or clock.now()) - since
    return gap if gap >= dt.timedelta(minutes=SILENT_MINUTES) else None


def locked_alert(row: Courier, now: dt.datetime | None = None) -> bool:
    """Courier is locked for the alert (S19.8.1): its store did not open with its key, or it
    is still locked five minutes after the key was handed over."""
    if row.state != "paired" or row.confirmedAt is None:
        return False
    if row.wrongKey:
        return True
    handed = row.keyHandedAt
    return bool(
        row.locked
        and handed is not None
        and (now or clock.now()) - handed >= dt.timedelta(minutes=LOCKED_MINUTES)
    )


def alerting(row: Courier) -> tuple:
    return (locked_alert(row), silent_for(row) is not None, row.capReachedAt is not None)
