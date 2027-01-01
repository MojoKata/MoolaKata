"""Pairing, reports, credentials and file posts (requirements S18.4–S18.8,
docs/connector/protocol.md). One connector is paired at a time; its reports keep each
Connection's state, and its posts go through the same import as an upload."""

import datetime as dt
import hashlib
import json
import secrets
from urllib.parse import urlsplit

from sqlalchemy import false, select

from .. import activity, clock, ids, said, settings, words
from ..links import keys
from ..store.entities.accounts import Account
from ..store.entities.connector import Connection, Connector
from ..store.entities.users import User
from ..store.sortings import ordered

CODE_HOURS = 24
SILENT_MINUTES = 15  # not heard from for this long: the alert of S18.5.2
VIA = "the connector"


class ConnectorError(Exception):
    # Every code it is made with: the routes answer them, so the OpenAPI document lists them
    # (S13.8.3).
    CODES = ("certificate-unread", "link-address-unset")

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def encode_code(address: str, fp: str, secret: str, cert: str | None = None) -> str:
    """A pairing code (protocol §4.1); `t`, this server's certificate key, only when the
    certificate is its own, for the connector to pin."""
    body = {"a": address, "f": fp, "c": secret, **({"t": cert} if cert else {})}
    raw = json.dumps(body, separators=(",", ":")).encode()
    return "mkp1." + keys.b64(raw)


def decode_code(code: str) -> dict | None:
    """A pairing code's parts, or None for text that isn't one whole: the server reads a code
    only in `answer_pair`, which answers it as one that can't be used (protocol §4.1)."""
    code = "".join(code.split())
    if not code.startswith("mkp1."):
        return None
    try:
        out = json.loads(keys.unb64(code[5:]))
    except ValueError:
        return None
    return (
        out if isinstance(out, dict) and all(isinstance(out.get(k), str) for k in "afc") else None
    )


def current(s) -> Connector | None:
    """The connector paired now, else the pairing whose code can still be used: a replacement
    code out never hides the connector it would replace, and from a code's expiry instant no
    pairing waits for it (S16.18)."""
    return paired(s) or code_out(s)


def code_out(s, now: dt.datetime | None = None) -> Connector | None:
    """The pairing whose code can still be used: until it is, it expires or it is withdrawn."""
    return s.scalars(
        ordered(
            select(Connector).where(
                Connector.deleted == false(),
                Connector.state == "pairing",
                Connector.codeExpiresAt > (now or clock.now()),
            ),
            "default",
        )
    ).first()


def paired(s) -> Connector | None:
    return s.scalars(
        select(Connector).where(Connector.deleted == false(), Connector.state == "paired")
    ).first()


def own_address(s) -> str | None:
    """The address a pairing code carries (S18.4.1): Settings › Connector's own, else the
    public URL."""
    return settings.get(s, "connectorAddress") or settings.get(s, "publicUrl")


def pair_code(srv, by: str) -> tuple[Connector, str]:
    """Settings › Connector › Pair (S18.4.1): a code shown once, valid 24 hours. A code already
    out is withdrawn by the new one."""
    from .. import certs

    try:
        cert = certs.own_key_read(srv, "connector")
    except certs.Unread:
        raise ConnectorError("certificate-unread", certs.UNREAD_CONNECTOR) from None
    with srv.db.tx(unscoped="connector.manage: pair code") as s:
        address = own_address(s)
        if not address:
            raise ConnectorError(
                "link-address-unset",
                "Set the address the connector reaches this server at (Settings › Connector), or "
                "the public URL, first.",
            )
        own = keys.private_key(s, srv.keys.secrets, by)
        fp = keys.fingerprint(keys.raw_public(own.public_key()))
        for old in s.scalars(
            ordered(
                select(Connector).where(Connector.deleted == false(), Connector.state == "pairing"),
                "default",
            )
        ):
            old.state = "ended"
            old.endedAt = clock.now()
            old.endedById = by
        secret = secrets.token_urlsafe(24)
        row = Connector(
            id=ids.new_id("Cnctr"),
            state="pairing",
            codeHash=_hash(secret),
            codeExpiresAt=clock.now() + dt.timedelta(hours=CODE_HOURS),
            pairedById=by,
        )
        s.add(row)
        activity.record(s, "connector.pairing", actor=by, for_admins=True)
        s.flush()
        return row, encode_code(address, fp, secret, cert)


def _end(s, row: Connector, by: str, reason: str, via: str | None = None) -> None:
    """Unpair (S18.4.4), or a replaced pairing: every Connection is removed, as Remove removes
    one (S18.6.4), so its name is free for a new one, and every account's sync turns off."""
    row.state = "ended"
    row.endedAt = clock.now()
    row.endedById = by
    for c in s.scalars(
        ordered(
            select(Connection).where(
                Connection.connectorId == row.id, Connection.deleted == false()
            ),
            "default",
        )
    ):
        # Removed and deleted together, as the table holds them (ck_Connection_removed).
        c.state = "removed"
        c.mark_deleted(by)
        c.removedAt = clock.now()
        c.sealedCredential = None
        c.sealedAt = None
        for a in s.scalars(ordered(select(Account).where(Account.connectionId == c.id), "default")):
            a.connectionId = None
            a.syncAccount = None
    activity.record(s, f"connector.{reason}", actor=by, via=via, for_admins=True)


# What a pairing's keys sign of one another (S18.4.2, S18.4.5): the action key signs the
# sealing key, so a browser seals only to the key of the connector an admin confirmed, and the
# status key; the status key signs the action key. So both are known to be one connector's.
SEALING_LABEL = b"moolakata connector sealing key\x00"
STATUS_LABEL = b"moolakata connector status key\x00"
ACTION_LABEL = b"moolakata connector action key\x00"


def signed_by(signer: bytes, label: bytes, key: bytes, signature: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(signer).verify(signature, label + key)
    except InvalidSignature, ValueError:
        return False
    return True


def _key_field(body: dict, name: str, size: int) -> bytes:
    raw = keys.unb64(str(body.get(name) or ""))
    if len(raw) != size:
        raise ValueError(name)
    return raw


def answer_pair(srv, caller_public: bytes, body: dict, version: str | None):
    """The connector introduces itself with the code (S18.4.2), the call signed by its new
    action key: the code's secret must match the hash kept, within its time; the keys, each
    signed by the other, are then recorded, and a connector paired before is replaced as Unpair
    would."""
    c = decode_code(str(body.get("code") or ""))
    if c is None:
        return {"error": "code-used"}
    try:
        sealing = _key_field(body, "sealingKey", 32)
        status = _key_field(body, "statusKey", 32)
    except ValueError:
        return {"error": "keys-invalid"}
    signatures = {}
    for name in ("sealingSignature", "statusSignature", "actionSignature"):
        try:
            signatures[name] = keys.unb64(str(body.get(name) or ""))
        except ValueError:
            signatures[name] = b""
    if not signed_by(caller_public, SEALING_LABEL, sealing, signatures["sealingSignature"]):
        return {"error": "sealing-unsigned"}
    if status == caller_public or not (
        signed_by(caller_public, STATUS_LABEL, status, signatures["statusSignature"])
        and signed_by(status, ACTION_LABEL, caller_public, signatures["actionSignature"])
    ):
        return {"error": "keys-unsigned"}
    now = clock.now()
    with srv.db.tx(unscoped="connector.manage: answer pair") as s:
        row = s.scalars(
            select(Connector).where(
                Connector.deleted == false(),
                Connector.state == "pairing",
                Connector.codeHash == _hash(c["c"]),
            )
        ).first()
        if row is None or row.codeExpiresAt is None or row.codeExpiresAt <= now:
            return {"error": "code-used"}
        for old in s.scalars(
            ordered(
                select(Connector).where(Connector.deleted == false(), Connector.state == "paired"),
                "default",
            )
        ):
            _end(s, old, row.pairedById, "replaced")
        row.state = "paired"
        row.codeHash = None
        row.codeExpiresAt = None
        row.actionKey = keys.b64(caller_public)
        row.statusKey = keys.b64(status)
        row.sealingKey = keys.b64(sealing)
        row.sealingSignature = keys.b64(signatures["sealingSignature"])
        row.pairedAt = now
        row.lastReportAt = now
        row.connectorVersion = version
        activity.record(
            s,
            "connector.paired",
            actor=row.pairedById,
            for_admins=True,
            detail={"fingerprint": keys.short(keys.fingerprint(caller_public))},
        )
        own = keys.private_key(s, srv.keys.secrets)
        return {
            "fingerprint": keys.fingerprint(keys.raw_public(own.public_key())),
            "connectorFingerprint": keys.fingerprint(caller_public),
            "serverName": settings.get(s, "serverName"),
        }


def confirm(srv, by: str) -> bool:
    """Settings › Connector › Confirm (S18.4.3): an admin compared the fingerprints. Only then
    are sealed credentials handed over and files taken."""
    with srv.db.tx(unscoped="connector.manage: confirm") as s:
        row = paired(s)
        if row is None:
            return False
        if row.confirmedAt is None:
            row.confirmedAt = clock.now()
            row.confirmedById = by
            activity.record(s, "connector.confirmed", actor=by, for_admins=True)
        return True


def accept_address(srv, by: str) -> bool:
    """Settings › Connector › Accept: the address the connector now reports from is its own
    (S18.2.4.4)."""
    with srv.db.tx(unscoped="connector.manage: accept address") as s:
        row = paired(s)
        if row is None:
            return False
        accepted = row.newAddress or row.lastAddress
        row.knownAddress, row.newAddress = accepted, None
        activity.record(
            s,
            "connector.address-accepted",
            actor=by,
            for_admins=True,
            detail={"to": accepted},
        )
        return True


def unpair(srv, by: str | None, reason: str = "unpaired") -> bool:
    """Settings › Connector › Unpair by the admin `by`, or the connector's own `unpaired` call
    (None), which acts as the admin who paired it (S10.8): the paired connector ends, and so
    does any code still out, which a thief could otherwise use (S18.4.4)."""
    with srv.db.tx(unscoped="connector.manage: unpair") as s:
        rows = list(
            s.scalars(
                ordered(
                    select(Connector).where(
                        Connector.deleted == false(), Connector.state.in_(("paired", "pairing"))
                    ),
                    "default",
                )
            )
        )
        if not rows:
            return False
        for row in rows:
            row.newAddress = None
            _end(s, row, by or row.pairedById, reason, None if by else VIA)
        return True


def by_key(s, public: bytes) -> tuple[Connector, str] | None:
    """The paired connector a key is one of, and which: `action` or `status` (S18.4.2)."""
    key = keys.b64(public)
    row = s.scalars(
        select(Connector).where(
            Connector.deleted == false(),
            Connector.state == "paired",
            (Connector.actionKey == key) | (Connector.statusKey == key),
        )
    ).first()
    if row is None:
        return None
    return row, "action" if row.actionKey == key else "status"


STATES = ("new", "ok", "needs-sign-in", "failing")


def _accounts_of(s, c: Connection) -> list[dict]:
    out = []
    for a in s.scalars(
        ordered(
            select(Account).where(Account.connectionId == c.id, Account.deleted == false()),
            "default",
        )
    ):
        out.append(
            {"id": a.id, "syncAccount": a.syncAccount, "formats": ["ofx", "csv", "statement"]}
        )
    return out


def apply_report(
    srv,
    row: Connector,
    body: dict,
    version: str | None,
    address: str | None = None,
):
    """A report (S18.5, protocol §4.2): what the connector says of itself and each Connection,
    answered with what waits for it. Nothing in a report is a credential, an amount or an
    account number beyond its last four digits: what it says is kept as its words."""
    with srv.db.tx(unscoped="connector.manage: apply report") as s:
        row = s.get(Connector, row.id)
        _heard(s, row, version, address)
        # Unlocked only when the report says so in as many words: missing, null or anything
        # else is read as locked, so no sealed box goes out on a report that didn't say.
        row.locked = body.get("locked") is not False
        row.pageAddress = _page(body.get("page"))
        # Every Connection of the pairing removed or deleted (S18.6.4) is listed on every
        # answer while the pairing lasts: how the connector learns to delete its credentials,
        # however long it was locked.
        mine = {
            c.id: c
            for c in s.scalars(
                ordered(select(Connection).where(Connection.connectorId == row.id), "default")
            )
        }
        reps = body.get("connections")
        for rep in reps if isinstance(reps, list) else []:
            if not isinstance(rep, dict):
                continue
            c = mine.get(str(rep.get("id") or ""))
            if c is None or c.deleted:
                continue
            state = rep.get("state")
            if state in STATES:
                c.state = state
            # The connector's code and values, in the server's words for it (S17.3.11).
            said.keep(c, "message", told(rep))
            c.lastRunAt = _when(rep.get("lastRunAt")) or c.lastRunAt
            added = rep.get("lastRunAdded")
            # A count, or unknown: what a column holds and the page shows whole.
            c.lastRunAdded = (
                added
                if isinstance(added, int) and not isinstance(added, bool) and 0 <= added < 2**31
                else None
            )
            found = rep.get("institutionAccounts")
            if isinstance(found, list):
                c.institutionAccounts = json.dumps(
                    [
                        {"name": _short(x.get("name")) or "", "last4": _last4(x.get("last4"))}
                        for x in found
                        if isinstance(x, dict)
                    ][:50]
                )
            # Held to the driver's own sign-in page, as the sign-in call is: a report is no
            # way round that check (S18.7.1).
            address = rep.get("signInAddress")
            c.signInAddress = (
                address
                if isinstance(address, str)
                and len(address) < SIGN_IN_LONGEST
                and sign_in_allowed(c.driver, address)
                else None
            )
        live = []
        removed = []
        for c in mine.values():
            if c.deleted:
                removed.append(c.id)
                continue
            owner = s.get(User, c.ownerId)
            live.append(
                {
                    "id": c.id,
                    "ownerName": owner.displayName,
                    "driver": c.driver,
                    "label": c.label,
                    "settings": json.loads(c.settings),
                    "accounts": _accounts_of(s, c),
                    # A box opens only with the sealing key in the connector's vault, so it
                    # is handed over only to a connector that reports unlocked, and only
                    # once an admin confirmed the pairing (protocol §4.2, S18.4.3).
                    "sealed": (
                        {"ciphertext": c.sealedCredential, "sealedAt": c.sealedAt.isoformat()}
                        if c.sealedCredential and not row.locked and row.confirmedAt
                        else None
                    ),
                }
            )
        # Whether an admin confirmed the pairing, which its page shows (S18.11.3).
        return {"connections": live, "removed": removed, "confirmed": row.confirmedAt is not None}


def heard_version(srv, row: Connector, version: str | None) -> None:
    """The release a call of the paired connector named, one this server refused for being
    another than its own (S18.4.3): Settings › Connector shows it and it is alerted."""
    with srv.db.tx(unscoped="connector.manage: another release") as s:
        row = s.get(Connector, row.id)
        if row is not None and row.connectorVersion != version:
            row.connectorVersion = version
    srv.tasks.run_now("alerts")


def _heard(s, row: Connector, version: str | None, address: str | None):
    """What any report tells, under either key: when, what it runs, and where from."""
    row.lastReportAt = clock.now()
    row.connectorVersion = version
    if address and address != row.lastAddress:
        # A report from somewhere new (S18.2.4.4): the first address is taken as known; a later
        # change is alerted until an admin accepts it.
        if row.lastAddress is None and row.knownAddress is None:
            row.knownAddress = address
        elif address != row.knownAddress:
            row.newAddress = address  # kept until accepted or unpaired
            activity.record(
                s,
                "connector.address-changed",
                # The connector acts as the admin who paired it (S10.8).
                actor=row.pairedById,
                via=VIA,
                for_admins=True,
                detail={"from": row.lastAddress, "to": address},
            )
        row.lastAddress = address


def apply_locked(srv, row: Connector, version: str | None, address: str | None = None) -> dict:
    """A report under the status key (S18.5): the connector is locked, and nothing else is
    taken from it; the answer acknowledges it and carries nothing about a Connection, an owner
    or an account, since a copy of the connector's volume holds this key (S18.2.4.4)."""
    with srv.db.tx(unscoped="connector.manage: apply locked") as s:
        row = s.get(Connector, row.id)
        _heard(s, row, version, address)
        row.locked = True
    return {"ok": True}


# Every state a Connection reports, by the server's code for the connector's (protocol §4.2):
# the `connection.` family's (words.FAMILIES), the connector's words in the server's table, a
# test holding the two alike. A problem the connector reports has no family there, and takes
# this one here; a state it reports is of that family already.
REPORTED = frozenset({
    "connection.credentials-received", "connection.credentials-waited",
    "connection.credentials-host-changed", "connection.box-connector-other",
    "connection.box-server-other", "connection.box-older", "connection.driver-failed",
    "connection.file-refused", "connection.files-waiting", "connection.files-dropped",
    "connection.statements", "connection.statements-left-out",
    "connection.ofx-no-account", "connection.ofx-not-https", "connection.ofx-http-refused",
    "connection.ofx-sign-in-refused", "connection.ofx-second-factor-unsupported",
    "connection.ofx-refused",
    "connection.ofx-statement-refused", "connection.ofx-value-unsendable",
    "connection.ofx-value-not-one-line", "connection.schwab-http-refused",
    "connection.schwab-no-code", "connection.schwab-sign-in-other",
    "connection.schwab-sign-in-expired", "connection.schwab-sign-in-refused",
    "connection.schwab-token-refused", "connection.host-unresolved",
    "connection.host-refused", "connection.host-no-ipv4",
    "connection.host-not-reached", "connection.address-not-https",
    "connection.answer-too-slow", "connection.answer-too-large",
})  # fmt: skip
VALUE_MOST = 300  # a value's text, as a report may carry it: outside words are cut, not refused


def ours_of(code: str) -> str:
    """The server's code for a state the connector reports by its own code."""
    return "connection." + code.removeprefix("connection.")


def told(rep: dict) -> said.Said | None:
    """A Connection's state as its report names it (protocol §4.2): the connector's code and
    values, in the server's words for that code (S17.3.11). None for a code the server does not
    know, or values its words cannot be made from: the state is still kept."""
    code, values = rep.get("messageCode"), rep.get("messageValues")
    ours = ours_of(code) if isinstance(code, str) else None
    if ours not in REPORTED or not isinstance(values, dict) or len(values) > 10:
        return None
    given = {
        str(k)[:40]: (v[:VALUE_MOST] if isinstance(v, str) else v)
        for k, v in values.items()
        if isinstance(v, (str, int)) and not isinstance(v, bool)
    }
    if not words.fits(ours, given):
        return None
    x = said.Said(ours, given)
    try:
        x.plain()
    except ValueError:  # a value of another kind than its words take (a count as text)
        return None
    return x


def _short(v) -> str | None:
    return v.strip()[:200] if isinstance(v, str) and v.strip() else None


def _page(v) -> str | None:
    """The connector's page as it reports it (S18.11.1): an https address of a host and
    port, nothing more, since Settings › Connector links to it."""
    if not isinstance(v, str) or len(v) > 300:
        return None
    try:
        u = urlsplit(v.strip())
        u.port  # noqa: B018 - a port that isn't a number raises here
    except ValueError:
        return None
    if u.scheme != "https" or not u.hostname or u.username or u.password:
        return None
    if u.path not in ("", "/") or u.query or u.fragment:
        return None
    return f"https://{u.netloc}"


def _last4(v) -> str | None:
    v = str(v or "").strip()
    return v[-4:] if v.isdigit() and len(v) >= 4 else None


def _when(v) -> dt.datetime | None:
    """A run's time in UTC, one without an offset read as UTC; None for one that isn't a
    time, or is one before the year 1000, which a timestamp's four-digit year can't keep."""
    if not isinstance(v, str):
        return None
    try:
        t = dt.datetime.fromisoformat(v)
        t = (t if t.tzinfo else t.replace(tzinfo=dt.UTC)).astimezone(dt.UTC)
    except ValueError, OverflowError:
        return None
    return t if t.year >= 1000 else None


def connection_of(s, row: Connector, connection_id: str) -> Connection | None:
    c = s.get(Connection, connection_id)
    if c is None or c.deleted or c.connectorId != row.id:
        return None
    return c


def credential_taken(srv, row: Connector, connection_id: str, at: str | None = None) -> bool:
    """The connector filed the sealed credential in its vault: MoolaKata deletes its copy
    (S18.7.1); the Connection waits for its first run. The call names the box taken by when
    it was sealed (protocol §4.3.2): a newer one sealed since stays for the next report."""
    with srv.db.tx(unscoped="connector.manage: credential taken") as s:
        c = connection_of(s, row, connection_id)
        if c is None:
            return False
        if c.sealedAt is not None and at != c.sealedAt.isoformat():
            return True  # another box waits now; this one was already replaced
        c.sealedCredential = None
        c.sealedAt = None
        c.signInAddress = None
        if c.state in ("new", "needs-sign-in"):
            c.state = "ok"
            said.keep(c, "message", said.Said("connection.credentials"))
        return True


# The host a driver's credentials go to when it has one of its own; a driver without one sends
# them to the server its settings name (S18.7.3, protocol §6).
DRIVER_HOSTS = {"schwab": "api.schwabapi.com"}
ADDRESS = {"ofx-direct": "url"}  # the setting naming that server


def bound_host(driver: str, settings: dict) -> str | None:
    """Where a Connection's credentials go (S18.7.1, S16.18): what the owner sees before
    sealing them, and admins in Settings › Connector."""
    if driver in ADDRESS:
        address = settings.get(ADDRESS[driver])
        try:
            host = urlsplit(address).hostname if isinstance(address, str) else None
        except ValueError:  # its owner's text, which needn't read as an address
            return None
        return host.lower() if host else None
    return DRIVER_HOSTS.get(driver)


# The only sign-in pages a driver may send its owner to (S18.7.1): its institution's own
# OAuth page, so a connector that isn't ours can't phish a password with "Open Schwab's
# sign-in".
SIGN_IN_PAGES = {"schwab": ("api.schwabapi.com", "/v1/oauth/authorize")}
SIGN_IN_LONGEST = 2000  # an address this long or longer is refused, never cut to fit


def sign_in_allowed(driver: str, address: str) -> bool:
    page = SIGN_IN_PAGES.get(driver)
    try:
        u = urlsplit(address)
        u.port  # noqa: B018 - a port that isn't a number raises here
    except ValueError:  # not an address a browser opens
        return False
    return page is not None and u.scheme == "https" and (u.hostname, u.path) == page


def sign_in_address(srv, row: Connector, connection_id: str, address: str) -> bool | None:
    """A driver needs the owner to sign in at the institution's page (S18.7.1): the address is
    shown to the owner under Profile › Connections. None when it isn't the driver's own page."""
    with srv.db.tx(unscoped="connector.manage: sign in address") as s:
        c = connection_of(s, row, connection_id)
        if c is None:
            return False
        if not sign_in_allowed(c.driver, address):
            return None
        c.signInAddress = address
        c.state = "needs-sign-in"
        said.keep(c, "message", said.Said("connection.sign-in"))
        return True


def silent_for(row: Connector, now: dt.datetime | None = None) -> dt.timedelta | None:
    """How long since the connector last reported, once it hasn't been heard from for 15
    minutes: silent from that instant on (S18.5.2)."""
    if row.state != "paired" or row.lastReportAt is None:
        return None
    gap = (now or clock.now()) - row.lastReportAt
    return gap if gap >= dt.timedelta(minutes=SILENT_MINUTES) else None
