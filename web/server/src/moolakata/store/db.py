"""The database connection (requirements S14.1.4): SQLCipher through SQLAlchemy, WAL, foreign
keys on, a 10-second busy timeout. A unit of work is `Database.tx()` (BEGIN IMMEDIATE) or
`Database.read()` (PRAGMA query_only, which refuses any write)."""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import sqlcipher3
from sqlalchemy import Engine, and_, create_engine, event, false, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from .. import clock
from . import commit_checks, scoping, sortings, views, written  # noqa: F401 (its listener)

log = logging.getLogger(__name__)

BUSY_MS = 10_000
# How many connections the pool keeps open: a size chosen here, which no requirement names;
# with its overflow it lends more than the server has worker threads (40).
POOL_SIZE = 16  # pragma: no mutate
# How many more it lends past that when every one is out: a size chosen here too.
POOL_OVERFLOW = 32  # pragma: no mutate


class WrongKey(Exception):
    """The database does not open with this key."""


class Locked(Exception):
    """The database is held locked by another process past the busy timeout, so whether the
    key opens it is not known."""


def connect(path: Path, key: str | None) -> sqlcipher3.Connection:
    """One raw connection, keyed before anything else is read. A key of None opens a plain
    SQLite file (dev tools only, never the server's database)."""
    conn = sqlcipher3.connect(
        str(path), timeout=BUSY_MS / 1000, check_same_thread=False, isolation_level=None
    )
    if key is not None:
        conn.execute(f'PRAGMA key = "{key}"')
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlcipher3.DatabaseError as e:
        conn.close()
        if e.sqlite_errorcode in (sqlcipher3.SQLITE_BUSY, sqlcipher3.SQLITE_LOCKED):
            raise Locked(f"{path.name} is locked by another process") from None
        raise WrongKey(f"{path.name} does not open with this key") from None
    conn.execute(f"PRAGMA busy_timeout = {BUSY_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    # A name sorts by its case-folded text, the same in a query as in Python (schema.md §9).
    conn.create_function("casefold", 1, sortings.casefold, deterministic=True)
    # A filter's text compares as read, case and accents ignored (S13.8.5.3).
    conn.create_function("textfold", 1, sortings.textfold, deterministic=True)
    return conn


class HeldKey:
    """A database key a release overwrites: each new connection reads it, and once it is
    overwritten none can open (S11.9.4)."""

    def __init__(self, raw: bytes) -> None:
        self._raw = bytearray(raw)
        self.released = False

    def text(self) -> str:
        if self.released:
            raise WrongKey("the copy was locked: its key is gone")
        return f"x'{self._raw.hex()}'"

    def release(self) -> None:
        for i in range(len(self._raw)):
            self._raw[i] = 0
        self.released = True


def make_engine(path: Path, key: str | HeldKey | None) -> Engine:
    # The URL names no file (the creator opens it with its key), which SQLAlchemy would take for
    # an in-memory database and give a SingletonThreadPool; that pool closes connections other
    # threads still use. A QueuePool keeps one connection per checkout.
    engine = create_engine(
        "sqlite://",
        creator=lambda: connect(path, key.text() if isinstance(key, HeldKey) else key),
        module=sqlcipher3,
        poolclass=QueuePool,
        # More connections than the server has worker threads (40), so a thread never waits
        # for one; SQLite in WAL mode serves many readers at once.
        pool_size=POOL_SIZE,
        max_overflow=POOL_OVERFLOW,
        # A failed statement's error names no value it was given, so the log holds none
        # (S13.7.9).
        hide_parameters=True,
    )

    @event.listens_for(engine, "checkin")
    def checkin(dbapi_connection, record):
        # A connection goes back to the pool writable: a read leaves PRAGMA query_only on,
        # and a raw connection taken later (a backup's export) runs no BEGIN to reset it.
        dbapi_connection.execute("PRAGMA query_only = OFF")

    @event.listens_for(engine, "begin")
    def begin(conn):
        mode = conn.get_execution_options().get("mk_mode", "write")
        if mode == "read":
            conn.exec_driver_sql("PRAGMA query_only = ON")
            conn.exec_driver_sql("BEGIN")
        else:
            conn.exec_driver_sql("PRAGMA query_only = OFF")
            conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


class Database:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        # Told, after each write commits, what it touched (written.py): the server tells the
        # people who read it on the live stream (S12.6).
        self.on_commit: Callable[[dict], None] | None = None
        # A connection of its own that only asks the data version (`version`), made on first use.
        self._watch = None
        self._watch_lock = threading.Lock()

    def version(self) -> int:
        """A number that moves once any connection, this process's or another's, has committed
        a write: SQLite's data_version, asked on a connection that never writes. Asked in
        microseconds, with no transaction, so what is read for every request is read again
        only once a write has committed, and still live on the next request (R3.7)."""
        with self._watch_lock:
            if self._watch is None:
                self._watch = self.engine.raw_connection()
            return self._watch.driver_connection.execute("PRAGMA data_version").fetchone()[0]

    @staticmethod
    def _scope(s: Session, user: str | None, unscoped: str | None) -> None:
        """A user's request reads only what their access views give them; the server's own
        work names why it reads everything (schema.md §7.6). A session that names neither is
        refused at its opening, so its writes, which a table checked only on read lets
        through (an Activity entry, §7.7), go nowhere unnoticed."""
        if user is not None:
            scoping.scope_user(s, user)
        elif unscoped is not None:
            scoping.scope_server(s, unscoped)
        else:
            raise scoping.Unscoped(
                "a session reads for a user (db.read(user=…)) or names why it reads as the "
                "server (db.read(unscoped=…))"
            )

    @contextmanager
    def tx(self, user: str | None = None, unscoped: str | None = None) -> Iterator[Session]:
        """A write: BEGIN IMMEDIATE, committed on leaving, rolled back on an exception. Its
        stamps all read one moment, the one it began at (schema.md §2)."""
        with clock.one_moment(), Session(self.engine, expire_on_commit=False, autoflush=True) as s:
            self._scope(s, user, unscoped)
            s.connection(execution_options={"mk_mode": "write"})
            commit_checks.reset(s)
            try:
                yield s
                commit_checks.run(s)
                s.commit()
            except BaseException:
                s.rollback()
                raise
            touched = s.info.pop("written", None)
            if touched and self.on_commit is not None:
                # Committed: a listener that fails can't undo it, so it is logged, not raised.
                try:
                    self.on_commit(touched)
                except Exception:
                    log.exception("telling who reads what a write touched")

    @contextmanager
    def read(self, user: str | None = None, unscoped: str | None = None) -> Iterator[Session]:
        """A read under PRAGMA query_only: any write in it fails."""
        with Session(self.engine, expire_on_commit=False, autoflush=False) as s:
            self._scope(s, user, unscoped)
            s.connection(execution_options={"mk_mode": "read"})
            # Nothing changes under it, so what it has read may be kept for its life: an
            # account's ledger, an option's contract (`read_once`).
            s.info["read_only"] = True
            # Leaving the block closes the session: the pool rolls the connection back, and
            # what was read stays loaded (a rollback here would expire it).
            yield s

    def dispose(self) -> None:
        with self._watch_lock:
            if self._watch is not None:
                # Checked out for good: back to the pool, for the engine's dispose to close.
                self._watch.close()
                self._watch = None
        self.engine.dispose()


def live(entity, table, *, include_deleted: bool = False):
    """SELECT entity, leaving out what is effectively deleted (schema.md §4.2): through its
    Effective view where it is deleted with something, else by its own `deleted`."""
    stmt = select(entity)
    if include_deleted:
        return stmt
    if not views.parents(table):
        return stmt.where(table.c.deleted == false())
    view = views.view_table(table)
    on = and_(*(table.c[c.name] == view.c[c.name] for c in table.primary_key.columns))
    return stmt.join(view, on).where(view.c.effectiveDeleted == false())


def read_once(s, what: str) -> dict | None:
    """A read session's store for what it has read already, by kind (an account's ledger, an
    option's contract, an owner's prices on a day); None in a session that may write, where
    what was read can change."""
    if not s.info.get("read_only"):
        return None
    return s.info.setdefault(what, {})
