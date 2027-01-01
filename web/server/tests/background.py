"""What the server's background work writes (docs/schema.md §2): every write of a session that a
background task, the document reader, the connector or a linked server opens, each field it
sets on a row that was there named with the counter that governs it, and each row it deletes. A
field governed by `version` on a Locked table is one a person's draft is saved against, written
where no person saves: each test's teardown fails on one (conftest.py), so the tables §2 counts
and the fields it leaves unwatched are checked by every test that runs the server's own work. A
row made there is held by no draft yet."""

import re

from sqlalchemy import event, inspect
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from moolakata import paths

# The labels of the write sessions the server's background work opens (`db.tx(unscoped=...)`):
# the tasks of S13.4 (test_races.py's inventory), the document reader (S9.8.4), the connector's
# calls (S18) and a linked server's (S11.4). Every other label is a person's action, an admin's,
# or the server's start: OTHER names them, and a test fails on a label in neither.
BACKGROUND = {
    "alerts: daily summaries",
    "alerts: evaluate",
    "bitcoin.sync: sync account",
    "bitcoin.sync: sync all",
    "connector.files: keep",
    "connector.files: post",
    "connector.manage: answer pair",
    "connector.manage: apply locked",
    "connector.manage: apply report",
    "connector.manage: another release",  # a call refused for its release: what it runs kept
    "connector.manage: credential taken",
    "connector.manage: sign in address",
    "connector.manage: unpair",  # an admin's, or the connector's own `unpaired` call
    # Courier's check every minute (S19.8): its pairing finished, its status, its key handed
    # over (made at the confirmation, an admin's, or read again by the check), its boxes taken.
    # Courier's answers to the outbox (S19.7.3): away, or its daily cap reached; the mail task's
    # (Send Test Email's too, an admin's).
    "courier.mail: Courier away",
    "courier.mail: the daily cap",
    "courier.manage: credential taken",
    "courier.manage: heard",
    "courier.manage: key refused",
    "courier.manage: paired",
    "courier.manage: pairing tried",
    "courier.manage: store key",
    "courier.manage: unheard",
    "courier.manage: unlocked",
    "links.changes: applied",
    "links.changes: apply",
    "links.changes: died",
    "links.changes: enqueue",
    "links.changes: refuse",
    "links.copies: sweep",
    "links.manage: announce certificate",
    "links.manage: answer certificate",
    "links.manage: answer deliver",
    "links.manage: answer end",
    "links.manage: answer exchange",
    "links.manage: answer join",
    "links.manage: call",
    "links.manage: ended by peer",
    "links.manage: exchange",
    "links.manage: refused",
    "links.manage: rest of exchange",
    "links.manage: served",
    "links.manage: taken",
    "links.manage: tell",
    "links.manage: told refused",
    "links.parts: record",
    "links.parts: settle",
    "links.parts: signed",
    "links.receive: files of",
    "links.receive: files removed",
    "links.receive: files unlisted",
    "links.receive: forget",
    "links.receive: lost",
    "links.receive: place arrived",
    "links.receive: take",
    "links.receive: recorded",
    "links.receive: take removals",
    "links.routes: ping",
    "links.serve: removals for",
    "links.serve: sealing",
    "links.workers: start over",
    # The mail task (S16.2): the outbox handed to Courier, its answers kept, and its expiry.
    "mail: an email handed to Courier",
    "mail: a kept email written",
    "mail: the outbox expired",
    "prices.quotes: refresh",
    "prices.refresh: refresh",
    "documents.reading: read one",
    # A release downloaded through Courier, or uploaded by an admin, stored as its entry (S11.10.2).
    "releases.catalog: store",
    # An entry marked as drawing a copy at its first draw in a run, a linked window's GET or
    # a link's exchange (S11.7.5).
    "releases.catalog: drew",
    "runtime: expire options",
    "runtime: prune",
    "runtime: record",
    "runtime: take host events",
}
OTHER = {
    "Activity: a budget's plan saved",
    "a password reset",
    "a password reset asked",
    "a reactivation asked",
    "a sign-up asked",
    "a sign-up confirmed",
    "an email change confirmed",
    "an invitation accepted",
    "connector.manage: accept address",
    "connector.manage: confirm",
    "connector.manage: pair code",
    "courier.manage: confirmed",
    "courier.manage: pair code",
    "courier.manage: seal",
    "courier.manage: unpaired",
    "dev mode: Courier's address",
    "dev mode: the seed",
    "host: backup",
    "host: break glass",
    "links.copies: lock",
    "links.copies: make key",
    "links.copies: reset",
    "links.copies: unlock",
    "links.keys: signing key",
    "links.manage: accept certificate",
    "links.manage: again",  # an admin's Pull now
    "links.manage: approve",
    "links.manage: invite",
    "links.manage: join",
    "links.manage: set state",
    "mcp: call",
    "re-encryption: the secrets",
    "documents: every one read again, for an admin",
    "releases.upload: recorded",
    "runtime: build",
    "runtime: check restored",
    "runtime: record reencryption",
    "runtime: serve",
    "sign-in",
    "sign-in: a two-step code",
    "sign-in: the session ended, rotated or touched",
    "storage: files no record names, removed by an admin",
    "storage: files pruned by an admin",
    "telling a user of the token they made",
    "the welcome: the first admin",
    "the welcome: the key made",
}
# The repository's source, not the package imported: a mutation run imports its copy
# (web/server/mutants/src), every function there beside its changed versions.
SRC = paths.ROOT / "web/server/src/moolakata"


def write_labels() -> set[str]:
    """Every label a write session of the server's own is opened with, in the source."""
    found = set()
    for path in SRC.rglob("*.py"):
        found |= set(re.findall(r'\.tx\(unscoped="([^"]+)"\)', path.read_text()))
    return found


# What the background sessions wrote that a person's draft is saved against: (label, table,
# field), filled while a test runs and emptied by its teardown.
WRONG: list[tuple[str, str, str]] = []
_outer: dict[int, str | None] = {}


def _label(s: Session) -> str | None:
    """The label of the session the write belongs to: the server's work inside another
    session (`scoping.as_server`) is that session's."""
    if isinstance(s.bind, Connection):
        return _outer.get(id(s.bind))
    for v in s.info.values():
        if isinstance(v, dict) and "unscoped" in v:
            return v["unscoped"]
    return None


def _begun(session, transaction, connection) -> None:
    if not isinstance(session.bind, Connection):
        _outer[id(connection)] = _label(session)


def _locked(entity) -> bool:
    from moolakata.store import mapping

    table = inspect(entity).local_table
    return "version" in table.c and entity not in mapping.COUNTED


def _flushed(s: Session, ctx, instances) -> None:
    from moolakata.store.mapping import set_fields
    from moolakata.store.tables._base import counter_of

    label = _label(s)
    if label not in BACKGROUND:
        return
    # A row made there is held by no draft yet: only rows that were there count.
    for o in [*s.dirty, *s.deleted]:
        if not _locked(type(o)):
            continue
        mapper = inspect(type(o))
        table = mapper.local_table.name
        if o in s.deleted:
            WRONG.append((label, table, "the row"))
            continue
        for col in set_fields(mapper, o):
            if counter_of(col) == "version":
                WRONG.append((label, table, col.name))


def _executed(state) -> None:
    from moolakata.store.tables._base import counter_of

    label = _label(state.session)
    if label not in BACKGROUND or not (state.is_update or state.is_delete):
        return
    table = getattr(state.statement, "table", None)
    if table is None or "version" not in table.c:
        return
    from moolakata.store import mapping

    if table.name in {inspect(e).local_table.name for e in mapping.COUNTED}:
        return
    if not state.is_update:
        WRONG.append((label, table.name, "the row"))
        return
    params = state.statement.compile().params
    for col in table.c:
        if col.key in params and counter_of(col) == "version":
            WRONG.append((label, table.name, col.name))


def install() -> None:
    """Listen to every session, once."""
    if event.contains(Session, "before_flush", _flushed):
        return
    event.listen(Session, "after_begin", _begun)
    event.listen(Session, "before_flush", _flushed)
    event.listen(Session, "do_orm_execute", _executed)
