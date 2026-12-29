"""Courier's store (requirements S19.4): `store.db`, a SQLCipher database whose key is the 256-bit
raw key the server made at the confirmation and hands over at every unlock, never written to
Courier's volume. It holds the sealing key's private half and each credential with the host it
is bound to, who set it and when (S19.6); each price provider's use of its limits (S19.7.1);
and the emails sent in the last day (S19.7.3). A job that keeps more adds its own tables as
further steps of `STEPS`. Its tables follow docs/schema.md as the server's do (§10): each
named in §3 with its prefix, its rows known by an `id` of that prefix (`new_id`); its record
tables soft-delete, a delete clearing the secret the row held, and every read skips deleted
rows, while its counters prune theirs."""

import datetime as dt
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

import sqlcipher3
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

KEY_BYTES = 32
# schema.md §2's id: a prefix, an underscore and a UUIDv7 in 26 Crockford base-32 digits.
ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def new_id(prefix: str) -> str:
    """A new row's id in one of the store's tables, by the table's prefix (schema.md §3)."""
    n = uuid.uuid7().int
    return prefix + "_" + "".join(ALPHABET[(n >> (5 * i)) & 31] for i in range(25, -1, -1))


# The store's schema, one step a version (`PRAGMA user_version`): a later PR appends its step,
# and a store made earlier takes it at its next unlock.
STEPS: list[str] = [
    # The sealing key's private half, one a store (its unique index on a constant), and each
    # credential by its setting, bound to its host (S19.6.3). Both soft-delete (schema.md §10):
    # a delete keeps when, and clears the secret, held exactly while the row is not deleted.
    """
    CREATE TABLE SealingKey (
        id TEXT PRIMARY KEY CHECK (id GLOB 'SlKey_*' AND length(id) = 32),
        private BLOB,
        deletedAt TEXT,
        deleted INTEGER GENERATED ALWAYS AS (deletedAt IS NOT NULL) VIRTUAL,
        CHECK ((private IS NULL) = (deletedAt IS NOT NULL))
    ) WITHOUT ROWID;
    CREATE UNIQUE INDEX SealingKeyOne ON SealingKey ((0)) WHERE NOT deleted;
    CREATE TABLE Credential (
        id TEXT PRIMARY KEY CHECK (id GLOB 'Crdnl_*' AND length(id) = 32),
        setting TEXT NOT NULL,
        host TEXT NOT NULL,
        value TEXT,
        sealedAt TEXT NOT NULL,
        setById TEXT,
        filedAt TEXT NOT NULL,
        deletedAt TEXT,
        deleted INTEGER GENERATED ALWAYS AS (deletedAt IS NOT NULL) VIRTUAL,
        CHECK ((value IS NULL) = (deletedAt IS NOT NULL))
    ) WITHOUT ROWID;
    CREATE UNIQUE INDEX CredentialSetting ON Credential (setting) WHERE NOT deleted;
    """,
    # Each provider's use of its rate limits (S19.4.1, S19.7.1): a call's moment, kept for its
    # longest window, so a restart keeps to them.
    """
    CREATE TABLE ProviderCall (
        id TEXT PRIMARY KEY CHECK (id GLOB 'PvCal_*' AND length(id) = 32),
        provider TEXT NOT NULL,
        at REAL NOT NULL
    ) WITHOUT ROWID;
    CREATE INDEX ProviderCallAt ON ProviderCall (provider, at);
    """,
    # Mail (S19.7.3): each email sent in the last day, by the id the server gave it
    # (`emailId`), so one handed again after a lost answer is not sent twice; the same rows
    # count the daily cap.
    """
    CREATE TABLE MailSent (
        id TEXT PRIMARY KEY CHECK (id GLOB 'MlSnt_*' AND length(id) = 32),
        emailId TEXT NOT NULL UNIQUE,
        sentAt TEXT NOT NULL,
        reply TEXT
    ) WITHOUT ROWID;
    CREATE INDEX MailSentSentAt ON MailSent (sentAt);
    """,
    # Mail (S19.7.3, S19.3.5.1): the server's address its emails' links must be at, held from
    # the first call that names it until Courier is paired again, and the most emails a day the
    # server last asked for, under Courier's own cap: one row a store (its unique index on a
    # constant). It soft-deletes, as the record tables do (schema.md §10).
    """
    CREATE TABLE MailServer (
        id TEXT PRIMARY KEY CHECK (id GLOB 'MlSrv_*' AND length(id) = 32),
        address TEXT,
        addressAt TEXT,
        most INTEGER NOT NULL,
        deletedAt TEXT,
        deleted INTEGER GENERATED ALWAYS AS (deletedAt IS NOT NULL) VIRTUAL
    ) WITHOUT ROWID;
    CREATE UNIQUE INDEX MailServerOne ON MailServer ((0)) WHERE NOT deleted;
    """,
]


class WrongKey(Exception):
    """The key opens no store here: a volume replaced, or a store damaged (S19.4.3)."""


class Missing(Exception):
    """No store, and this unlock is not the one that makes it."""


@dataclass(frozen=True)
class Credential:
    setting: str
    host: str
    value: str
    sealed_at: str
    set_by: str | None
    filed_at: str


class Store:
    """The open store: one connection, used under a lock, closed at `lock`."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._conn: sqlcipher3.Connection | None = None
        self._lock = threading.Lock()

    @property
    def open(self) -> bool:
        return self._conn is not None

    def unlock(self, key: bytes, make: bool = False) -> bytes:
        """Open the store with its key, making it at the first unlock (S19.5.3); answers the
        sealing key's public half. A store that does not open stays shut: WrongKey."""
        if len(key) != KEY_BYTES:
            raise WrongKey("a store key is 32 bytes")
        if not self.path.exists() and not make:
            raise Missing("there is no store")
        conn = sqlcipher3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlcipher3.DatabaseError:
            conn.close()
            raise WrongKey("the store does not open with this key") from None
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = FULL")
        for n, step in enumerate(STEPS[version:], version + 1):
            conn.executescript(f"BEGIN; {step} PRAGMA user_version = {n}; COMMIT;")
        row = conn.execute("SELECT private FROM SealingKey WHERE NOT deleted").fetchone()
        if row is None:
            if not make:
                conn.close()
                raise WrongKey("the store has no sealing key")
            private = X25519PrivateKey.generate().private_bytes_raw()
            conn.execute(
                "INSERT INTO SealingKey (id, private) VALUES (?, ?)", (new_id("SlKey"), private)
            )
        else:
            private = bytes(row[0])
        with self._lock:
            if self._conn is not None:
                self._conn.close()
            self._conn = conn
        return X25519PrivateKey.from_private_bytes(private).public_key().public_bytes_raw()

    def lock(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
            self._conn = None

    def _c(self) -> sqlcipher3.Connection:
        if self._conn is None:
            raise Missing("the store is locked")
        return self._conn

    def sealing(self) -> X25519PrivateKey:
        with self._lock:
            row = self._c().execute("SELECT private FROM SealingKey WHERE NOT deleted").fetchone()
        return X25519PrivateKey.from_private_bytes(bytes(row[0]))

    def credential(self, setting: str) -> Credential | None:
        with self._lock:
            row = (
                self._c()
                .execute(
                    "SELECT setting, host, value, sealedAt, setById, filedAt FROM Credential "
                    "WHERE setting = ? AND NOT deleted",
                    (setting,),
                )
                .fetchone()
            )
        return Credential(*row) if row else None

    def file(self, setting: str, host: str, value: str, sealed_at: str, set_by: str | None):
        """A credential filed bound to its host (S19.6.3), replacing the one held for that
        setting: the same row, changed (schema.md §10)."""
        now = dt.datetime.now(dt.UTC).isoformat()
        with self._lock:
            self._c().execute(
                "INSERT INTO Credential (id, setting, host, value, sealedAt, setById, filedAt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (setting) WHERE NOT deleted "
                "DO UPDATE SET host = "
                "excluded.host, value = excluded.value, sealedAt = excluded.sealedAt, "
                "setById = excluded.setById, filedAt = excluded.filedAt",
                (new_id("Crdnl"), setting, host, value, sealed_at, set_by, now),
            )

    def forget(self, setting: str) -> bool:
        """A setting's credential deleted (S19.6.3): soft, its value cleared, so the row says
        what was held, for which host and when it went, and nothing of the secret (schema.md
        §10)."""
        now = dt.datetime.now(dt.UTC).isoformat()
        with self._lock:
            cur = self._c().execute(
                "UPDATE Credential SET deletedAt = ?, value = NULL "
                "WHERE setting = ? AND NOT deleted",
                (now, setting),
            )
        return cur.rowcount > 0

    def rows(self, sql: str, params: tuple = ()) -> list[tuple]:
        """A job's read of its own table (S19.4.1)."""
        with self._lock:
            return list(self._c().execute(sql, params))

    def write(self, sql: str, params: tuple = ()) -> int:
        """A job's write to its own table, kept before the call is answered; the rows changed."""
        with self._lock:
            return self._c().execute(sql, params).rowcount

    def settings(self) -> list[tuple[str, str, str]]:
        """Each credential held, by its setting, host and when it was sealed: never its value."""
        with self._lock:
            return list(
                self._c().execute(
                    "SELECT setting, host, sealedAt FROM Credential WHERE NOT deleted "
                    "ORDER BY setting"
                )
            )

    def take(
        self, provider: str, limits: tuple[tuple[int, float], ...], now: float
    ) -> float | None:
        """One more call of a provider's, if its limits allow it (as calls per window of so many
        seconds), recorded; else when they allow one, and nothing recorded (S19.7.1)."""
        if not limits:
            return None
        longest = max(seconds for _, seconds in limits)
        with self._lock:
            c = self._c()
            c.execute(
                "DELETE FROM ProviderCall WHERE provider = ? AND at <= ?", (provider, now - longest)
            )
            until = None
            for calls, seconds in limits:
                rows = c.execute(
                    "SELECT at FROM ProviderCall WHERE provider = ? AND at > ? ORDER BY at DESC "
                    "LIMIT ?",
                    (provider, now - seconds, calls),
                ).fetchall()
                if len(rows) >= calls:
                    # The call that leaves the window first makes room: the calls-th latest.
                    free = rows[-1][0] + seconds
                    until = free if until is None else max(until, free)
            if until is not None:
                return until
            c.execute(
                "INSERT INTO ProviderCall (id, provider, at) VALUES (?, ?, ?)",
                (new_id("PvCal"), provider, now),
            )
        return None

    def delete(self) -> None:
        """Unpair (S19.5.5): the store and its journal gone."""
        self.lock()
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(str(self.path) + suffix).unlink(missing_ok=True)
