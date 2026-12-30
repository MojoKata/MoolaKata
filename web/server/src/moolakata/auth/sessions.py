"""Sessions (requirements S13.2, S13.7.1): a 256-bit token in the mk_session cookie, stored
as its SHA-256, with idle and absolute lifetimes from Settings. A new token at sign-in and at
every change of privilege; signing out, a password change and deactivation end every session
of that user."""

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session as Db

from .. import clock, settings
from ..store.entities.users import Session
from ..store.sortings import ordered
from .tokens import digest, new_token

COOKIE = "mk_session"


def now() -> dt.datetime:
    return clock.now()


def create(
    s: Db,
    user_id: str,
    admin: bool,
    auth_at: dt.datetime | None = None,
    address: str | None = None,
) -> str:
    token, token_hash = new_token()
    t = now()
    longest = settings.span(s, "sessionAbsoluteMinutes")
    s.add(
        Session(
            tokenHash=token_hash,
            userId=user_id,
            createdAt=t,
            lastSeenAt=t,
            expiresAt=t + longest,
            address=address,
            authAt=auth_at or t,
            admin=admin,
        )
    )
    s.flush()
    return token


@dataclass
class Found:
    session: Session
    ended: str | None  # why it is no longer good: "expired"


def by_hash(s: Db, token_hash: str) -> Session | None:
    """The session its token's hash names: the token itself is never stored."""
    return s.scalars(select(Session).where(Session.tokenHash == token_hash)).first()


def find(s: Db, token: str | None) -> Found | None:
    if not token or len(token) > 100:
        return None
    row = by_hash(s, digest(token))
    if row is None:
        return None
    t = now()
    idle = settings.span(s, "sessionIdleMinutes")
    if t >= row.expiresAt or t - row.lastSeenAt >= idle:
        return Found(row, "expired")
    return Found(row, None)


# How long a session replaced by a fresh one still answers: a request its browser sent
# before the fresh cookie reached it (a list read again at a stream's word) is still its own,
# never refused as signed out; nothing sent after needs it (S13.7.1).
REPLACED_SECONDS = 10


def ending_soon(s: Db, token_hash: str) -> None:
    """A session replaced by a fresh one ends on its own a few seconds from now."""
    row = by_hash(s, token_hash)
    if row is not None:
        row.expiresAt = min(row.expiresAt, now() + dt.timedelta(seconds=REPLACED_SECONDS))


def rotate(s: Db, old: Session, admin: bool) -> str:
    """A new token for a change of privilege: the old one stops working."""
    token = create(s, old.userId, admin, auth_at=old.authAt)
    s.delete(old)
    return token


def end(s: Db, token_hash: str) -> None:
    s.execute(delete(Session).where(Session.tokenHash == token_hash))


def end_all(s: Db, user_id: str, keep: str | None = None) -> list[str]:
    """Every session of the user ended but `keep`'s, which its caller ends itself."""
    mine = (Session.userId == user_id) & (Session.tokenHash != (keep or ""))
    hashes = list(
        s.scalars(ordered(select(Session.tokenHash).where(mine), "default", model=Session))
    )
    s.execute(delete(Session).where(mine))
    return hashes


def prune(s: Db) -> int:
    """Expired sessions are removed outright (schema.md §4.4.1)."""
    t = now()
    idle = settings.span(s, "sessionIdleMinutes")
    result = s.execute(
        delete(Session).where((Session.expiresAt <= t) | (Session.lastSeenAt <= t - idle))
    )
    return result.rowcount or 0
