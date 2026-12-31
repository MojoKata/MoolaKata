"""Making, approving, pausing and ending links (requirements S11.1, S11.6), and the directory
each side sends the other at every exchange: its active users and its household (S11.3).

A link code is `mkl1.` and base64url JSON: the inviting server's link address (`a`), its key's
fingerprint (`f`) and a one-time secret (`c`). The inviting side keeps only the secret's hash,
and the code works once, for 24 hours."""

import contextlib
import datetime as dt
import functools
import hashlib
import json
import logging
import re
import secrets
import threading

from sqlalchemy import false, or_, select

from .. import activity, clock, ids, people, settings, words
from ..checkpoints import checkpoint
from ..releases import build_named, own_build
from ..store.entities.education import Person
from ..store.entities.links import Link
from ..store.entities.users import User
from ..store.sortings import ordered
from . import client, keys, lifecycle
from .changes import ChangeError
from .client import LinkError

log = logging.getLogger("moolakata.links")

CODE_HOURS = 24


def own_address(s) -> str | None:
    return settings.get(s, "linkAddress") or settings.get(s, "publicUrl")


def household(s) -> dict:
    return {
        "serverName": settings.get(s, "serverName"),
        "name": settings.get(s, "householdName"),
        "avatar": settings.get(s, "householdAvatar"),
    }


def directory(s) -> dict:
    """What this server tells a peer about itself at every exchange (S11.3)."""
    users = s.scalars(
        ordered(
            select(User).where(
                User.deleted == false(),
                User.active,
                User.linkId.is_(None),
                User.id != ids.SYSTEM,  # no one's to choose (S10.1.10)
            ),
            "default",
        )
    )
    return {
        "household": household(s),
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "displayName": u.displayName,
                "email": u.email,
                "sex": people.of_user(s, u.id).sex,
            }
            for u in users
        ],
    }


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


# A code's JSON written compact: only its length differs, a choice no requirement names (it
# decodes the same either way).
_COMPACT = functools.partial(json.dumps, separators=(",", ":"))  # pragma: no mutate


def encode_code(address: str, fp: str, secret: str, cert: str | None = None) -> str:
    """A link code (link-protocol.md §4.1); `t`, the fingerprint of this server's certificate
    key, only when that certificate is its own."""
    body = {"a": address, "f": fp, "c": secret, **({"t": cert} if cert else {})}
    raw = _COMPACT(body).encode()
    return "mkl1." + keys.b64(raw)


FINGERPRINT = re.compile(r"[0-9a-f]{64}")


def _cert(value) -> str | None:
    """A certificate key's fingerprint as a code or a peer sends it; anything else is none."""
    return value if isinstance(value, str) and FINGERPRINT.fullmatch(value) else None


def pins(link: Link) -> frozenset[str] | None:
    """The certificate keys a peer whose certificate is its own may present: the pinned one
    and the next it announced. None: a public certificate, verified against the system's
    roots."""
    have = {x for x in (link.peerCert, link.peerCertNext) if x}
    return frozenset(have) if have else None


def decode_code(code: str) -> dict:
    code = "".join(code.split())
    if not code.startswith("mkl1."):
        raise LinkError("code-invalid", "That is not a link code: it starts mkl1.")
    try:
        out = json.loads(keys.unb64(code[5:]))
        assert isinstance(out, dict) and {"a", "f", "c"} <= set(out)
    except ValueError, AssertionError:
        raise LinkError("code-invalid", "The link code is damaged: copy it again whole.") from None
    return out


def call(srv, link_id: str, path: str, data: dict | None = None) -> dict:
    """A signed call to a linked server, its TLS checked against the certificate keys pinned
    for it. One it announced, once presented, becomes the one pinned; one it didn't is kept
    for an admin to accept, and the link says so (link-protocol.md §4.5)."""
    with srv.db.read(unscoped="links.manage: call") as s:
        link = _get(s, link_id)
        address, peer, pinned = link.address, keys.unb64(link.peerKey), pins(link)
        announced = link.peerCertNext
    seen: list[str] = []
    try:
        out = client.call(srv, address, peer, path, data, pins=pinned, seen=seen)
    except LinkError as e:
        if e.code == "certificate-changed" and e.offered:
            with srv.db.tx(unscoped="links.manage: call") as s:
                row = _get(s, link_id)
                row.peerCertOffered = e.offered
                row.lastError = e.message
                row.failingSince = row.failingSince or clock.now()
        elif e.code == "link-ended" and path != "/link/v1/end":
            ended_by_peer(srv, link_id)
        elif e.code == "not-linked":
            # A peer restored from an older backup, say: broken, for an admin to end or link
            # again, never ended by an answer that isn't the peer's `link-ended` (S11.6).
            with srv.db.tx(unscoped="links.manage: call") as s:
                row = _get(s, link_id)
                with contextlib.suppress(LinkError):  # an ended or new link takes no mark
                    lifecycle.apply(row, "not-linked")
                row.lastError = "The other server has no link with this one: end it, or link again."
                row.failingSince = row.failingSince or clock.now()
        raise
    if seen and announced and seen[0] == announced:
        with srv.db.tx(unscoped="links.manage: call") as s:
            row = _get(s, link_id)
            row.peerCert, row.peerCertNext = row.peerCertNext, None
    return out


def ended_by_peer(srv, link_id: str) -> None:
    """The peer's signed `link-ended`: the link ends here too, its copy, shares and remote
    users with it (S11.6)."""
    from . import receive

    with srv.db.tx(unscoped="links.manage: ended by peer") as s:
        row = _get(s, link_id)
        if not lifecycle.apply(row, "link-ended").ended:
            return
        row.pausedUntil = None  # a link not paused has no pause end, as set_state leaves it
        end_users(s, row, ids.SYSTEM)
        activity.record(s, "link.ended-by-peer", actor=ids.SYSTEM, **activity.about_link(row.id))
    receive.forget(srv, link_id)


def accept_certificate(srv, link_id: str, by: str) -> Link:
    """An admin accepts the certificate key a peer presented unannounced, once they have
    compared it with the peer's admin (link-protocol.md §4.5)."""
    with srv.db.tx(unscoped="links.manage: accept certificate") as s:
        link = _get(s, link_id)
        if not link.peerCertOffered:
            raise LinkError("no-certificate", "No other certificate is waiting to be accepted.")
        link.peerCert, link.peerCertNext = link.peerCertOffered, None
        link.peerCertOffered = None
        link.lastError = link.failingSince = None
        activity.record(s, "link.certificate-accepted", actor=by, **activity.about_link(link.id))
        return link


def announce_certificate(srv) -> int:
    """This server's own certificate key, told, signed, to each active or paused link that
    hasn't confirmed it yet, at every run until it has (link-protocol.md §4.5). Returns how
    many were told."""
    from .. import certs

    try:
        key = certs.own_key_read(srv)
    except certs.Unread:
        return 0  # unread is not public: nothing changed that the peers can be told
    if key is None:
        # A public certificate: checked against the system's roots, so there is nothing to
        # pin, and the key last told stays for a later one of this server's own.
        return 0
    with srv.db.read(unscoped="links.manage: announce certificate") as s:
        ids_ = list(
            s.scalars(
                ordered(
                    select(Link.id).where(
                        Link.deleted == false(),
                        Link.state.in_(("active", "paused")),
                        or_(Link.ownCertTold.is_(None), Link.ownCertTold != key),
                    ),
                    "default",
                    model=Link,
                )
            )
        )
    n = 0
    for link_id in ids_:
        try:
            call(srv, link_id, "/link/v1/certificate", {"fingerprint": key})
        except LinkError:
            continue  # told again at the next run
        with srv.db.tx(unscoped="links.manage: announce certificate") as s:
            _get(s, link_id).ownCertTold = key
        n += 1
    return n


def answer_certificate(srv, link: Link, body: dict) -> dict:
    """A peer announces its next certificate key; either is accepted until it is in use."""
    key = _cert(body.get("fingerprint"))
    with srv.db.tx(unscoped="links.manage: answer certificate") as s:
        row = _get(s, link.id)
        if key and key != row.peerCert:
            row.peerCertNext = key
            if row.peerCertOffered == key:  # presented early: the announcement vouches for it
                row.peerCert, row.peerCertNext, row.peerCertOffered = key, None, None
                row.lastError = row.failingSince = None
    return {"ok": True}


def invite(srv, by: str) -> tuple[Link, str]:
    """An invitation: a link waiting for the other server, and the code shown once."""
    from .. import certs

    try:
        cert = certs.own_key_read(srv)
    except certs.Unread:
        raise LinkError("certificate-unread", certs.UNREAD) from None
    with srv.db.tx(unscoped="links.manage: invite") as s:
        address = own_address(s)
        if not address:
            raise LinkError(
                "no-address",
                "Set this server's link address (or its public URL) first, so the other server "
                "can reach it.",
            )
        own = keys.private_key(s, srv.keys.secrets, by)
        fp = keys.fingerprint(keys.raw_public(own.public_key()))
        # A one-time secret (S11.1.1, link-protocol.md §4.1): its size no requirement names, and
        # any of these is as good a secret, so tuning.
        secret = secrets.token_urlsafe(24)  # pragma: no mutate
        link = Link(
            id=ids.new_id("Link"),
            state=lifecycle.start("invite"),
            role="inviter",
            codeHash=_hash(secret),
            codeExpiresAt=clock.now() + dt.timedelta(hours=CODE_HOURS),
            createdById=by,
        )
        s.add(link)
        activity.record(s, "link.invited", actor=by, **activity.about_link(link.id))
        s.flush()
        return link, encode_code(address, fp, secret, cert)


def join(srv, code: str, by: str) -> Link:
    """Answer an invitation: check the inviting server's key against the code, then ask it to
    link. The link waits for that server's admin to approve it."""
    from .. import certs

    c = decode_code(code)
    theirs = _cert(c.get("t"))
    pinned = frozenset([theirs]) if theirs else None
    hi = client.hello(srv, c["a"], pinned)
    peer = keys.unb64(hi.get("key", ""))
    if keys.fingerprint(peer) != c["f"]:
        raise LinkError(
            "fingerprint-mismatch",
            "The server at that address does not have the key the code names: nothing was sent.",
        )
    with srv.db.tx(unscoped="links.manage: join") as s:
        address = own_address(s)
        if not address:
            raise LinkError(
                "no-address",
                "Set this server's link address (or its public URL) first, so the other server "
                "can reach it.",
            )
        old = _with_key(s, peer)
        if old is not None:
            lifecycle.step(old.state, old.brokenAt is not None, "link-again")  # or refused
    # No directory crosses before the other side's admin approves (link-protocol.md §4.1).
    mine = certs.own_key(srv)
    body = {"code": c["c"], "address": address, **({"t": mine} if mine else {})}
    answer = client.call(srv, c["a"], peer, "/link/v1/join", body, pins=pinned)
    with srv.db.tx(unscoped="links.manage: join") as s:
        gone = _link_again(s, peer, by)
        link = Link(
            id=ids.new_id("Link"),
            state=lifecycle.start("join-here"),
            role="joiner",
            address=client.checked_address(c["a"]),
            peerKey=keys.b64(peer),
            peerCert=theirs,
            peerVersion=answer.get("version"),
            peerBuild=build_named(answer.get("build")),
            peerProtocol=hi.get("protocol"),
            createdById=by,
            lastOkAt=clock.now(),
        )
        s.add(link)
        s.flush()
        activity.record(s, "link.requested", actor=by, **activity.about_link(link.id))
    if gone:
        from . import receive

        receive.forget(srv, gone)
    return link


def answer_join(srv, caller_key: bytes, body: dict, protocol: int | None = None) -> dict:
    """The inviting side: a live code turns its invitation into a request from that key, which
    speaks `protocol`."""
    code = body.get("code") or ""
    with srv.db.tx(unscoped="links.manage: answer join") as s:
        # Only a waiting invitation holds a code, and none is removed (the table's checks).
        link = s.scalars(select(Link).where(Link.codeHash == _hash(code))).first()
        if link is None or link.codeExpiresAt <= clock.now():
            return {"error": ("code-used", "That link code was used, expired or withdrawn.")}
        try:
            address = client.checked_address(str(body.get("address") or ""))
            gone = _link_again(s, caller_key, ids.SYSTEM)  # the peer asked: the server acts
        except LinkError as e:
            return {"error": (e.code, e.message)}
        lifecycle.apply(link, "join-arrives")
        link.codeHash = None
        link.peerKey = keys.b64(caller_key)
        link.address = address
        link.peerCert = _cert(body.get("t"))
        link.peerProtocol = protocol
        link.lastOkAt = clock.now()
        s.flush()
        activity.record(
            s, "link.request-received", actor=ids.SYSTEM, **activity.about_link(link.id)
        )
    if gone:
        from . import receive

        receive.forget(srv, gone)
    # Nothing of either household crosses until the admin approves (S10.10.1).
    return {}


# The most users a peer's directory lists (link-protocol.md §4.2): more is refused whole.
MAX_USERS = 200


class BadDirectory(ValueError):
    """A peer's directory that doesn't fit link-protocol.md §4.2: none of it is kept."""


def _text(v, field: str, most: int, cut: bool = False, least: int = 0) -> str | None:
    """A directory's text field: absent (or empty, where it may be), or text of `least` to
    `most` characters (or cut at `most`)."""
    if v is None:
        return None
    if not isinstance(v, str):
        raise BadDirectory(f"{field} is not text")
    if len(v) < least:
        raise BadDirectory(f"{field} is empty")
    if len(v) > most and not cut:
        raise BadDirectory(f"{field} is longer than {most} characters")
    return v[:most] or None


def _name(v, field: str, most: int, cut: bool = False) -> str | None:
    """A name from a peer's directory, as `_text` takes it, on one line: a control character
    becomes a space, as a name typed here can't hold one (S10.1.1, §4.2)."""
    v = _text(v, field, most, cut)
    if v is None:
        return None
    return people.one_line(v) or None


def _checked(payload: dict) -> tuple[dict | None, list[dict] | None]:
    """The household and users a peer's directory sends, each field checked against §4.2's
    bounds before anything is kept, since a peer's data is checked before it is kept: a
    directory that doesn't fit is refused whole."""
    h = payload.get("household")
    if h is not None:
        if not isinstance(h, dict):
            raise BadDirectory("its household is not an object")
        avatar = h.get("avatar")
        if avatar is not None:
            try:
                avatar = settings.avatar(avatar)
            except settings.Invalid as e:
                raise BadDirectory(
                    f"its household's avatar is refused: {words.text(e.code, e.values)}"
                ) from e
        h = {
            "serverName": _name(h.get("serverName"), "its server name", 60),
            "name": _name(h.get("name"), "its household's name", 60),
            "avatar": avatar,
        }
    users = payload.get("users")
    if users is not None:
        if not isinstance(users, list) or not all(isinstance(r, dict) for r in users):
            raise BadDirectory("its users are not a list of objects")
        if len(users) > MAX_USERS:
            raise BadDirectory(f"its directory lists {len(users)} users, more than {MAX_USERS}")
        users = [
            {
                "id": _text(r.get("id"), "a user's id", 64),
                "username": _name(r.get("username"), "a username", 64, cut=True),
                "displayName": _name(r.get("displayName"), "a display name", 120, cut=True),
                "email": _text(r.get("email"), "an email", 254, least=1),
                "sex": r.get("sex") if r.get("sex") in people.SEXES else "male",
            }
            for r in users
        ]
        if not all(r["id"] for r in users):
            raise BadDirectory("a user has no id")
        if not all(r["username"] and r["displayName"] for r in users):
            raise BadDirectory("a user has no username or no display name")
    return h, users


def apply_directory(s, link: Link, payload: dict) -> None:
    """The peer's household and active users, kept as remote users by their id there: added,
    updated in place, soft-deleted when gone, and restored when they return (S11.3). Raises
    `BadDirectory`, having kept nothing, for one that doesn't fit link-protocol.md §4.2."""
    h, users = _checked(payload)
    if h is not None:
        link.peerName = h["serverName"] or link.peerName
        link.householdName = h["name"] or link.householdName
        if h["avatar"] is not None:
            link.householdAvatar = json.dumps(h["avatar"])
    seen = set()
    now = clock.now()
    have = {
        u.remoteId: u
        for u in s.scalars(ordered(select(User).where(User.linkId == link.id), "default"))
    }
    for r in users or []:
        rid = r["id"]
        if rid in seen:
            continue
        seen.add(rid)
        u = have.get(rid)
        name = r["displayName"]
        # A remote user's person is its own, filled from its server, for gifts; it is joined
        # to a person here only when someone who may change that one confirms it (S10.10.1).
        sex = r["sex"]
        if u is None:
            u = User(
                id=ids.new_id("User"),
                personId=people.make(s, name, sex, ids.SYSTEM).id,
                username=r["username"],
                displayName=name,
                email=r["email"],
                linkId=link.id,
                remoteId=rid,
                alertEmails="none",
            )
            s.add(u)
            continue
        u.username, u.displayName = r["username"], name
        p = s.get(Person, u.personId)
        # Its own person, made with it by System, never one joined to it here.
        if p is not None and p.ownerId == ids.SYSTEM:
            people.change(s, p, {"name": u.displayName, "sex": sex})
        u.email = r["email"]
        u.active = True
        if u.deleted:
            u.restore()
    for rid, u in have.items():
        if rid not in seen and not u.deleted:
            u.mark_deleted(ids.SYSTEM, now)
    s.flush()


def _take_directory(s, link: Link, payload: dict) -> None:
    """The peer's directory at an exchange, either side; one that doesn't fit is refused and
    the link shows refusing (S11.7), and the exchange goes on with the directory kept before."""
    try:
        apply_directory(s, link, payload)
    except BadDirectory as e:
        link.refusal = f"{e}, so the household and users kept before stay"


# The most of a refusal's reason a link keeps: a bound no requirement names (S11.7 and the
# protocol say only that the link shows why), so tuning.
REFUSAL_MOST = 500  # pragma: no mutate


def refused(srv, link_id: str, why: str) -> None:
    """What the peer sent, refused here: it answered, so the link shows refusing with the
    reason, never unreachable (S11.7), and admins are alerted (S12.11.1.1)."""
    with srv.db.tx(unscoped="links.manage: refused") as s:
        _get(s, link_id).refusal = why[:REFUSAL_MOST]


def end_users(s, link: Link, by: str) -> None:
    """A link ended by `by`, System when the peer ended it: its users are removed here, with
    the shares that name them (S10.3.3)."""
    from ..sharing import remove_link_shares

    remove_link_shares(s, link.id, by)
    now = clock.now()
    for u in s.scalars(
        ordered(select(User).where(User.linkId == link.id, User.deleted == false()), "default")
    ):
        u.mark_deleted(by, now)


def _get(s, link_id: str) -> Link:
    link = s.get(Link, link_id)
    if link is None or link.deleted:
        raise LinkError("not-found", "No such link.")
    return link


def _with_key(s, peer: bytes) -> Link | None:
    """The link this server has with the server whose key this is: at most one is live."""
    return s.scalars(
        select(Link).where(Link.peerKey == keys.b64(peer), Link.deleted == false())
    ).first()


def _link_again(s, peer: bytes, by: str) -> str | None:
    """Linking again with a server this one already had a link with (S11.6): an ended link is
    put aside for the new one, a broken one ended first, its copy deleted (the id returned,
    for the caller to forget once the transaction is done); any other is the link the two
    already have, refused."""
    old = _with_key(s, peer)
    if old is None:
        return None
    got = lifecycle.apply(old, "link-again", by)
    if got.ended:
        end_users(s, old, by)
        activity.record(s, "link.ended", actor=by, **activity.about_link(old.id))
    s.flush()  # put aside before the new link takes its key
    return old.id if got.ended else None


def approve(srv, link_id: str, by: str) -> Link:
    with srv.db.tx(unscoped="links.manage: approve") as s:
        link = _get(s, link_id)
        lifecycle.apply(link, "approve")
        link.approvedById = by
        link.approvedAt = clock.now()
        activity.record(s, "link.approved", actor=by, **activity.about_link(link.id))
    with contextlib.suppress(LinkError):  # else the other side learns at its next exchange
        exchange(srv, link_id)  # tells the other side at once when it can be reached
    return link


def set_state(srv, link_id: str, by: str, state: str, until: dt.datetime | None = None) -> Link:
    """Reject a request, pause (until a time), resume or end a link on this side."""
    with srv.db.tx(unscoped="links.manage: set state") as s:
        link = _get(s, link_id)
        was = link.state
        event = {"paused": "pause", "active": "resume", "ended": "end-here"}[state]
        try:
            lifecycle.apply(link, event)
        except LinkError:
            raise LinkError(
                "state-invalid", f"A link that is {link.state} cannot be {state}."
            ) from None
        link.pausedUntil = until if state == "paused" else None
        if state == "ended":
            link.codeHash = None
            end_users(s, link, by)
        kind = {"paused": "link.paused", "active": "link.resumed", "ended": "link.ended"}[state]
        activity.record(s, kind, actor=by, **activity.about_link(link.id))
        peer = link.peerKey
    if state == "ended":
        from . import receive

        receive.forget(srv, link_id)
    if state == "ended" and was in ("requested", "pending", "active", "paused") and peer:
        with contextlib.suppress(LinkError):  # else the other side learns at its next call
            call(srv, link_id, "/link/v1/end")
    return link


class Pulls:
    """One pull of a link at a time (S11.4): this server's own pulls of a link wait
    their turn; answering the peer's, a server never waits, and refuses `busy` while its own
    pull of that link runs, so two servers pulling each other at once can't wait on each other."""

    def __init__(self):
        self._lock = threading.Lock()
        self._links: dict[str, threading.RLock] = {}

    def _of(self, link_id: str) -> threading.RLock:
        with self._lock:
            return self._links.setdefault(link_id, threading.RLock())

    @contextlib.contextmanager
    def pulling(self, link_id: str):
        with self._of(link_id):
            yield

    @contextlib.contextmanager
    def answering(self, link_id: str):
        lock = self._of(link_id)
        if not lock.acquire(blocking=False):
            raise LinkError("busy", "This server is pulling from yours: ask at the next exchange.")
        try:
            yield
        finally:
            lock.release()


PULLS = Pulls()
# Refused for the moment, never a failing link: asked again at the next exchange, unalerted.
FOR_NOW = ("link-paused", "busy")
# Said on a link whose peer has paused it (S11.7.2): not a failure, so no one is alerted.
PEER_PAUSED = client.refusal("link-paused", 403)


def exchange(srv, link_id: str) -> None:
    """One exchange with the peer (S11.2–S11.4), made by whichever side can reach the other:
    each side's directory and copy key for the other's, the peer's change for this side in its
    answer, and then this side's change for the peer, its documents sent ahead of it. A link
    paused on either side exchanges its removals alone (link-protocol.md §4.3.6). Only a
    signed `link-ended` ends the link here (S11.6). One at a time per link (`PULLS`). Whatever
    else fails is recorded as refused (S11.7), the hourly run and Pull now alike, and raised as
    `refused`."""
    with PULLS.pulling(link_id):
        try:
            _exchange(srv, link_id)
        except LinkError:
            raise
        except Exception as e:
            log.exception("exchanging with link %s failed", link_id)
            # Its words may quote what the peer sent, so only as `shown` keeps them (S13.7.9).
            said = client.shown(str(e), "")
            why = f"the exchange failed here: {type(e).__name__}" + (f": {said}" if said else "")
            refused(srv, link_id, why)
            raise LinkError("refused", why) from e


def _exchange(srv, link_id: str) -> None:
    from ..ui.prices import apply_egress
    from . import receive, workers

    # A copy its worker refused as a later release's starts over now, so this exchange asks
    # for everything (S11.9.11).
    workers.started_over(srv, link_id)
    with srv.db.read(unscoped="links.manage: exchange") as s:
        link = _get(s, link_id)
        if link.state not in ("active", "pending", "paused"):
            return
    # A peer's host joins the egress guard's list when its request arrives; make sure the
    # guard knows it before calling (S13.5).
    apply_egress(srv)
    with srv.db.read(unscoped="links.manage: exchange") as s:
        link = _get(s, link_id)
        pending = link.state == "pending"
        paused = link.state == "paused"
        # A copy whose inbox is at its cap takes no data: it asks for the registry alone
        # (link-protocol.md §4.3.2, S11.9.5.4) until its inbox is applied, which needs an
        # unlock and a worker for its release (S11.10.4).
        from . import workers

        blocked = workers.blocked(srv, link) is not None
        # A link not yet approved over there gets no directory (link-protocol.md §4.1), and
        # a paused one sends none (§4.3.6).
        mine = {
            **({} if pending or paused else directory(s)),
            "have": link.gotUpTo,
            "wantFull": link.needsFull,
            **({"registryOnly": True} if paused or blocked else {}),
            **({"copyKey": link.copyPublicKey} if link.copyPublicKey else {}),
            # The change under way from the peer, carried on where it stopped (§4.4.3).
            **(
                {"cursor": going}
                if not paused and (going := receive.under_way_of(link)) is not None
                else {}
            ),
        }
    try:
        out = call(srv, link_id, "/link/v1/exchange", mine)
        checkpoint("exchange.called")
    except LinkError as e:
        if e.code in ("link-requested", "link-ended"):
            return  # not approved there yet; or ended, here too now
        if e.code in ("not-linked", "certificate-changed"):
            raise  # recorded on the link as it is (S11.6, link-protocol.md §4.5)
        with srv.db.tx(unscoped="links.manage: exchange") as s:
            link = _get(s, link_id)
            if e.code in FOR_NOW:
                # Paused on the other side, or it is pulling from this one: waits, and isn't
                # alerted (S11.7.2).
                link.lastError = e.message
            else:
                # A clock more than a minute off is named as such (S12.11.1.1): the fix is
                # NTP on one host, not the network.
                link.lastError = (
                    f"the clocks disagree: {e.message}" if e.code == "clock-skew" else e.message
                )
                link.failingSince = link.failingSince or clock.now()
        raise
    with srv.db.tx(unscoped="links.manage: exchange") as s:
        link = _get(s, link_id)
        # Paused here or there: removals alone, and no directory either way (§4.3.6); a peer
        # whose copy can't take data sends its directory and gets the registry alone (§4.4.6).
        removals = link.state == "paused" or paused_there(out)
        if out.get("state") in ("active", "paused") and link.state != "paused":
            lifecycle.apply(link, "peer-active")  # a paused peer has approved the link too
        lifecycle.apply(link, "good-call")
        link.lastOkAt, link.failingSince = clock.now(), None
        link.lastError = PEER_PAUSED if out.get("state") == "paused" else None
        unrefused(link)  # until something it sends now is refused
        if out.get("version"):
            # The version and the build it names together (S11.10.2).
            link.peerVersion, link.peerBuild = out["version"], build_named(out.get("build"))
        released(link)
        link.peerProtocol = _spoken(out.get("protocol")) or link.peerProtocol
        link.peerCopyKey = _copy_key(out.get("copyKey"))
        if not removals:
            _take_directory(s, link, out)
        live = link.state in ("active", "paused")
        # The peer's release fetched at once when it is new here (S11.10.3).
        workers.ahead(srv, link)
    if not live:
        return
    if pending:
        # Approved there: this side's directory goes now, with the first exchange proper.
        return _exchange(srv, link_id)
    # A change the copy's worker refused is told to its source first, so its admin sees why
    # even when what this exchange brings is applied (S11.9.5.3).
    _tell_worker_refusal(srv, link_id)
    try:
        if removals:
            _removals_exchanged(srv, link_id, out)
        else:
            _rest_of_exchange(srv, link_id, out)
        # The peer's word that it refused what this side sent: taken last, so this side's own
        # change, taken just now, doesn't undo it (link-protocol.md §4.3.5).
        told_refused(srv, link_id, out.get("refused"))
    except ChangeError as e:
        # A change the peer sent, refused here: it answered, so the link shows refusing
        # (S11.7), never unreachable; and the peer is told, so it shows refused by this side
        # whichever side called (link-protocol.md §4.3.5).
        refused(srv, link_id, str(e))
        _tell_refused(srv, link_id, str(e))
        raise LinkError("change-failed", str(e)) from e
    except LinkError as e:
        with srv.db.tx(unscoped="links.manage: exchange") as s:
            link = _get(s, link_id)
            if e.code == "change-refused":
                # The peer refused what this side sent: it answered, so the link shows refused
                # by it, with its reason, never unreachable (S11.7).
                link.peerRefusal = e.reason
            else:
                # A call after the first that got no answer is recorded on the link like a
                # failed call, so a link that keeps failing is alerted (S12.11.1), never left
                # showing a good exchange.
                link.lastError = e.message
                if e.code not in FOR_NOW:
                    link.failingSince = link.failingSince or clock.now()
        raise
    # What still waits in the inbox, a worker for it having failed to start before, is tried
    # again at each exchange, as an inbox at its cap brings no change that would (S11.10.4).
    from .changes import apply_waiting

    apply_waiting(srv, link_id)


def _rest_of_exchange(srv, link_id: str, out: dict) -> None:
    """After the exchange call: the peer's change taken, part by part, each read when `next`
    asks for it from the cursor the last carried; the documents not yet arrived asked for
    again; then this side's change sent, a part at a time, each of its documents ahead of it."""
    from . import parts, receive
    from .copies import file_store

    tried: set[str] = set()
    # The pull's files are moved in before their records name them: the copy's sweep waits
    # for it (filestore.py).
    with file_store(srv, link_id).busy():
        change = out.get("change")
        with srv.db.read(unscoped="links.manage: rest of exchange") as s:
            going = receive.under_way_of(_get(s, link_id))
        # The part the cursor this side sent named: the change under way carries on.
        continuing = bool(
            change
            and going is not None
            and not change.get("full")
            and (change.get("upTo"), change.get("from")) == (going.get("upTo"), going.get("from"))
        )
        while change:
            tried |= receive.take(srv, link_id, change, continuing=continuing)
            # The rest of a large change, part by part, oldest first (S11.4).
            with srv.db.read(unscoped="links.manage: rest of exchange") as s:
                link = _get(s, link_id)
                got, going = link.gotUpTo, receive.under_way_of(link)
            if going is None:
                break
            change = call(srv, link_id, "/link/v1/next", {"have": got, "cursor": going}).get(
                "change"
            )
            continuing = True
            if not change:
                with srv.db.tx(unscoped="links.manage: rest of exchange") as s:
                    receive._given_up(_get(s, link_id))
        receive.fetch_missing(srv, link_id, tried)
    part = parts.change_for(
        srv,
        link_id,
        out.get("have"),
        bool(out.get("wantFull")),
        out.get("cursor"),
        registry_only=out.get("registryOnly") is True,
    )
    first, taken = part, part is None
    while part is not None:
        for f in part.get("fetch") or []:
            try:
                _deliver_file(srv, link_id, f["id"])
            except LinkError as e:
                # The peer fetches what it lacks, and keeps any it can't as not arrived: one
                # document never holds the change back (S11.4).
                log.info("delivering a document to link %s failed: %s", link_id, e.code)
        answer = call(srv, link_id, "/link/v1/deliver", {"change": part})
        if not part.get("cursor"):
            # The last part: the peer has the change once its `have` reaches it.
            taken = answer.get("have") == part.get("upTo")
            break
        part = parts.next_part(srv, link_id, out.get("have"), part["cursor"])
    if taken:  # it took the change, or has all this side has
        _taken(srv, link_id)
    if first is not None and taken:
        # Its first part names the change's items (S11.8).
        _served(srv, link_id, first)


def _tell_refused(srv, link_id: str, why: str) -> bool:
    """The peer's change refused here, sent in its answer or refused by the copy's worker since:
    told to it in a `deliver` of its own, as a `change-refused` answer tells this side
    (link-protocol.md §4.3.5). A call that fails is the exchange's failure already recorded:
    it is told at the next one. Returns whether it was told."""
    try:
        call(srv, link_id, "/link/v1/deliver", {"refused": {"message": why}})
    except LinkError as e:
        log.info("telling link %s of a refused change failed: %s", link_id, e.code)
        return False
    return True


def _tell_worker_refusal(srv, link_id: str) -> None:
    """The copy's worker's refusal of one of the peer's changes, told to it while it stands,
    and marked told (S11.9.5.3, link-protocol.md §4.3.5)."""
    with srv.db.read(unscoped="links.manage: tell") as s:
        link = _get(s, link_id)
        tell = link.refusal if link.refusedRelease is not None else None
    if tell and _tell_refused(srv, link_id, tell):
        with srv.db.tx(unscoped="links.manage: tell") as s:
            _get(s, link_id).refusedTold = True


def unrefused(link: Link) -> None:
    """An exchange that took what the peer sent: no longer refusing, unless the copy's worker
    refused one of its changes, which stands until a change is applied (S11.9.5.3)."""
    if link.refusedRelease is None:
        link.refusal = None


def released(link: Link) -> None:
    """The peer runs another release than the one whose change the copy refused, and refused
    again: everything is asked for once more (S11.9.5.3)."""
    if link.refusedStuck and (link.peerVersion or "") != link.refusedRelease:
        link.needsFull, link.refusedStuck = True, False
        link.refusedRelease = link.peerVersion or ""


def again(srv, link_id: str) -> None:
    """Pull now on a copy that refused its source and refused what it asked for after: it asks
    for everything once more (S11.9.5.3, S11.7)."""
    with srv.db.tx(unscoped="links.manage: again") as s:
        link = _get(s, link_id)
        if link.refusedStuck:
            link.needsFull, link.refusedStuck = True, False


def told_refused(srv, link_id: str, told) -> None:
    """The peer's word, in its answer, that it refused a change this side sent (its copy's
    worker refused it since): refused by it, with its reason (S11.7)."""
    if not isinstance(told, dict):
        return
    with srv.db.tx(unscoped="links.manage: told refused") as s:
        _get(s, link_id).peerRefusal = client.shown(told.get("message"))


def _taken(srv, link_id: str) -> None:
    """The peer took what this side sent, or has all of it: no longer refused by it (S11.7)."""
    with srv.db.tx(unscoped="links.manage: taken") as s:
        link = _get(s, link_id)
        if link.peerRefusal is not None:
            link.peerRefusal = None


def _removals_exchanged(srv, link_id: str, out: dict) -> None:
    """After the exchange call on a link paused on either side (S11.4, link-protocol.md
    §4.3.6): the peer's removals taken, and this side's sent, nothing else either way; no
    further parts, and no documents delivered or fetched."""
    from . import receive, serve

    if out.get("change"):
        receive.take(srv, link_id, out["change"], registry_only=True)
    mine, newly = serve.removals_for(srv, link_id)
    if mine is not None:
        call(srv, link_id, "/link/v1/deliver", {"change": mine, "registryOnly": True})
    _taken(srv, link_id)  # sent and not refused, or nothing to send
    if newly:
        _served(srv, link_id, {"removed": newly})


def paused_there(body: dict) -> bool:
    """Whether the other side's exchange, or its answer, is a paused link's: `registryOnly` and
    no directory (link-protocol.md §4.3.6). `registryOnly` with its directory is a side whose
    copy can't take data, which gets the registry alone (§4.4.6)."""
    return body.get("registryOnly") is True and not ({"users", "household"} & set(body))


def _spoken(value) -> int | None:
    """The protocol a peer's answer says it speaks (link-protocol.md §5.4): a whole number, or
    none."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _copy_key(value) -> str | None:
    """A peer's copy key as it sends it: 32 bytes, base64url, an X25519 key a file can be
    sealed to (a trial exchange: one of low order is refused, S11.9.6); anything else is
    none."""
    from . import sealed

    try:
        raw = keys.unb64(value) if isinstance(value, str) else b""
    except ValueError:
        return None
    return value if len(raw) == 32 and sealed.usable_public(raw) else None


def _deliver_file(srv, link_id: str, file_id: str) -> None:
    """One of this side's documents, sealed to the peer's copy key, sent ahead of the change
    that names it (link-protocol.md §4.3)."""
    from . import serve

    path, digest = serve.sealed_document(srv, link_id, file_id)
    with srv.db.read(unscoped="links.manage: deliver file") as s:
        link = _get(s, link_id)
        address, peer, pinned = link.address, keys.unb64(link.peerKey), pins(link)
    try:
        client.send_file(srv, address, peer, file_id, path, digest, pinned)
    finally:
        path.unlink(missing_ok=True)


def _served(srv, link_id: str, change: dict) -> None:
    from .receive import shares_of

    with srv.db.tx(unscoped="links.manage: served") as s:
        activity.record(
            s,
            "link.served",
            actor=ids.SYSTEM,
            subject_kind="link",
            subject_id=link_id,
            for_admins=True,
            detail={
                "count": len(change.get("items") or []) + len(change.get("removed") or []),
                "shares": shares_of(s, link_id, change, here=False),
            },
        )


def answer_exchange(
    srv,
    link: Link,
    body: dict,
    version: str | None,
    protocol: int | None = None,
    build: str | None = None,
) -> dict:
    """The peer's exchange (link-protocol.md §4.3): its directory and copy key kept, and its
    MoolaKata version and the protocol it spoke; answered with this side's, and its change."""
    from . import PROTOCOL, parts, receive, serve, workers
    from .routes import DELIVERED

    # Documents the peer delivered ahead of a part that never came wait no longer: its new
    # exchange reads that change again and delivers them again (link-protocol.md §4.3.4); the
    # sweep takes their files (S11.9.6.6).
    DELIVERED.take(link.id)
    workers.started_over(srv, link.id)  # a copy refused as a later release's (S11.9.11)
    with srv.db.tx(unscoped="links.manage: answer exchange") as s:
        row = _get(s, link.id)
        have, last = body.get("have"), row.pendingUpTo
        # It took the change this side answered with last, or has all of this side's: no longer
        # refused by it (S11.7, link-protocol.md §4.3.5).
        whole = isinstance(have, int) and not isinstance(have, bool)
        if whole and have == (last if last is not None else row.sentUpTo):
            row.peerRefusal = None
        # Paused here or there: removals alone, and no directory either way (§4.3.6); a caller
        # whose copy can't take data sends its directory and gets the registry alone (§4.4.6).
        asked = paused_there(body)
        removals = row.state == "paused" or asked
        blocked = body.get("registryOnly") is True and not removals
        if row.state != "paused":
            lifecycle.apply(row, "peer-active")  # only an approved link calls this way
        lifecycle.apply(row, "good-call")
        row.lastOkAt, row.failingSince = clock.now(), None
        row.lastError = PEER_PAUSED if asked else None
        unrefused(row)  # until something it sends now is refused
        if version:
            row.peerVersion, row.peerBuild = version, build
        released(row)
        row.peerProtocol = protocol or row.peerProtocol
        row.peerCopyKey = _copy_key(body.get("copyKey"))
        if not removals:
            _take_directory(s, row, body)
        out = {
            **({} if removals else directory(s)),
            "state": row.state,
            "version": srv.version,
            **own_build(srv),
            "protocol": protocol or PROTOCOL,
            "have": row.gotUpTo,
            "wantFull": row.needsFull,
            # Also when this side's copy can't take data (§4.3.3, S11.9.5.4).
            **({"registryOnly": True} if removals or workers.blocked(srv, row) else {}),
            **({"copyKey": row.copyPublicKey} if row.copyPublicKey else {}),
            # The change under way from the caller, which it carries on delivering (§4.4.3).
            **(
                {"cursor": going}
                if not removals and (going := receive.under_way_of(row)) is not None
                else {}
            ),
            # A change of the caller's that this side's copy refused since (§4.3.5).
            **(
                {"refused": {"message": row.refusal}}
                if row.refusedRelease is not None and row.refusal
                else {}
            ),
        }
        if "refused" in out:
            row.refusedTold = True
        active = row.state == "active"
        workers.ahead(srv, row)  # the peer's release fetched at once (S11.10.3)
    if removals:
        change, newly = serve.removals_for(srv, link.id)
        if change is not None:
            out["change"] = change
        if newly:
            _served(srv, link.id, {"removed": newly})
    elif active:
        part = parts.change_for(
            srv,
            link.id,
            body.get("have"),
            bool(body.get("wantFull")),
            body.get("cursor"),
            registry_only=blocked,
        )
        if part is not None:
            out["change"] = part
            if part.get("items") or part.get("removed"):
                _served(srv, link.id, part)
    return out


def answer_next(srv, link: Link, body: dict) -> dict:
    """The part of a large change the peer is pulling that its cursor names, read now, in a
    read transaction of its own (link-protocol.md §4.4.3); none when its `have` isn't the one
    the change starts from, or the cursor isn't one this server's parts carry, and its next
    exchange starts again."""
    from . import parts

    try:
        part = parts.next_part(srv, link.id, body.get("have"), body.get("cursor"))
    except parts.CursorError:
        part = None
    return {"change": part}


def answer_deliver(srv, link: Link, body: dict) -> dict:
    from . import receive
    from .copies import file_store
    from .routes import DELIVERED

    change = body.get("change")
    told = body.get("refused")
    if isinstance(told, dict):
        # The peer refused the change this side answered its exchange with: refused by it, as
        # a `change-refused` answer to this side's `deliver` is (link-protocol.md §4.3.5).
        with srv.db.tx(unscoped="links.manage: answer deliver") as s:
            _get(s, link.id).peerRefusal = client.shown(told.get("message"))
    try:
        if change and (link.state == "paused" or body.get("registryOnly") is True):
            # A paused link's change: its removals and narrowings alone (link-protocol.md
            # §4.3.6).
            receive.take(srv, link.id, change, registry_only=True)
        elif change:
            with file_store(srv, link.id).busy():
                receive.take(srv, link.id, change, DELIVERED.take(link.id))
    except ChangeError as e:
        refused(srv, link.id, str(e))  # the peer called: refused here all the same (S11.7)
        raise
    with srv.db.read(unscoped="links.manage: answer deliver") as s:
        return {"have": _get(s, link.id).gotUpTo}


def answer_end(srv, link: Link) -> None:
    from . import receive

    with srv.db.tx(unscoped="links.manage: answer end") as s:
        row = _get(s, link.id)
        if lifecycle.apply(row, "link-ended").ended:
            row.pausedUntil = None  # a link not paused has no pause end, as set_state leaves it
            end_users(s, row, ids.SYSTEM)
            activity.record(
                s, "link.ended-by-peer", actor=ids.SYSTEM, **activity.about_link(row.id)
            )
    receive.forget(srv, link.id)


def resume_due(srv) -> int:
    """Links whose pause has run out resume on their own (S11.7.2)."""
    with srv.db.read(unscoped="links.manage: resume due") as s:
        due = list(
            s.scalars(
                ordered(
                    select(Link.id).where(
                        Link.deleted == false(),
                        Link.state == "paused",
                        Link.pausedUntil.is_not(None),
                        Link.pausedUntil <= clock.now(),
                    ),
                    "default",
                    model=Link,
                )
            )
        )
    for link_id in due:
        set_state(srv, link_id, ids.SYSTEM, "active")
    return len(due)


def exchange_all(srv, ctx=None) -> None:
    """Every link that exchanges: active ones, paused ones for their removals (S11.4), and
    joined ones waiting for approval; a pause that has run out ends first."""
    resume_due(srv)
    with srv.db.read(unscoped="links.manage: exchange all") as s:
        wanted = list(
            s.scalars(
                ordered(
                    select(Link.id).where(
                        Link.deleted == false(), Link.state.in_(("active", "paused", "pending"))
                    ),
                    "default",
                    model=Link,
                )
            )
        )
    for link_id in wanted:
        if ctx is not None and ctx.stop.is_set():
            break
        # Whatever fails is recorded on that link, and alerts follow it; it never stops the
        # exchanges of the links after it (link-protocol.md §4.3, S11.9.5.3).
        with contextlib.suppress(LinkError):
            exchange(srv, link_id)
