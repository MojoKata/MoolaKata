"""The vault (requirements S18.3): every Connection's credentials, each bound to the host it
may be sent to (S18.7.3), the sealing key that credentials are sealed to (S18.4.5), and the
action key that signs the connector's calls but a locked report (S18.4.2). It is a SQLCipher
database, `vault.db`, whose raw key HKDF-SHA256 derives from the 12 words, with its fingerprint
in the clear beside it, `vault.id` (S18.3.1). It opens only with the words, which are never
stored: while the connector is unlocked the key is held by the open database alone, and a lock
or a restart closes it. Wrong words make no one wait: the key is 128 random bits, which no
guessing reaches (S18.3.3); its page limits how often one address may try."""

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path

import sqlcipher3
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import texts, words

NAME = "vault.db"
KEY_LABEL = b"moolakata connector vault key"
FINGERPRINT = re.compile(r"[0-9a-f]{16}")
# The words match the fingerprint beside the vault, so the database itself is what is wrong:
# the code of its words.
DAMAGED = "vault-damaged"

# The vault's schema, made by the connector's own migrations: the vault keeps the number of
# the last one it ran (SQLite's user_version), and an unlock runs any after it (S18.3.1).
# Its tables follow docs/schema.md as the server's do (§10): each named in §3 with its prefix,
# its rows known by an `id` of that prefix (`_new_id`), the server's id of a Connection a
# column beside it.
MIGRATIONS = (
    # 1: each Connection's credentials, the host they are bound to (none for a driver whose
    # hosts are fixed) and when its owner sealed them; and the pairing's private keys. Both
    # soft-delete (schema.md §10): a delete keeps when, and clears the secret, held exactly while
    # the row is not deleted.
    """
    CREATE TABLE ConnectionCredential (
        id TEXT PRIMARY KEY CHECK (id GLOB 'CnCrd_*' AND length(id) = 32),
        connectionId TEXT NOT NULL,
        credentials TEXT,
        host TEXT,
        sealedAt REAL NOT NULL DEFAULT 0,
        deletedAt TEXT,
        deleted INTEGER GENERATED ALWAYS AS (deletedAt IS NOT NULL) VIRTUAL,
        CHECK ((credentials IS NULL) = (deletedAt IS NOT NULL))
    ) WITHOUT ROWID;
    CREATE UNIQUE INDEX ConnectionCredentialConnectionId ON ConnectionCredential (connectionId)
        WHERE NOT deleted;
    CREATE TABLE PairingKey (
        id TEXT PRIMARY KEY CHECK (id GLOB 'PrKey_*' AND length(id) = 32),
        name TEXT NOT NULL CHECK (name IN ('action', 'sealing')),
        raw BLOB,
        deletedAt TEXT,
        deleted INTEGER GENERATED ALWAYS AS (deletedAt IS NOT NULL) VIRTUAL,
        CHECK ((raw IS NULL) = (deletedAt IS NOT NULL))
    ) WITHOUT ROWID;
    CREATE UNIQUE INDEX PairingKeyName ON PairingKey (name) WHERE NOT deleted;
    """,
)
# schema.md §2's id: a prefix, an underscore and a UUIDv7 in 26 Crockford base-32 digits.
ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def _new_id(prefix: str) -> str:
    n = uuid.uuid7().int
    return prefix + "_" + "".join(ALPHABET[(n >> (5 * i)) & 31] for i in range(25, -1, -1))


class VaultError(Exception):
    """`kind` says what was wrong without the words: what a log may keep (S18.3.1); `code`, the
    table's code of the one problem, when it has one."""

    def __init__(self, message: str, kind: str = "refused", code: str | None = None):
        # A message that is a code of the table is said in its words (S17.3.11).
        if message in texts.TABLE:
            code, message = message, texts.text(message)
        super().__init__(message)
        self.kind = kind
        self.code = code


def fingerprint(key: bytes) -> str:
    return hashlib.sha256(b"moolakata connector vault" + key).hexdigest()[:16]


def raw_key(key: bytes) -> bytes:
    """The database's 256-bit key from the words' 128 bits. The words are a random key, not a
    password, so nothing stretches them, and SQLCipher is given this raw key with none of its
    own derivation (S18.3.1)."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=KEY_LABEL).derive(key)


def _connect(path: Path, key: bytes) -> sqlcipher3.Connection:
    """The database keyed before anything is read, every page checked against its HMAC, so a
    file changed since it was written is told at the unlock (S18.3.1), never at its first use;
    and migrated to this connector's schema."""
    db = sqlcipher3.connect(str(path), isolation_level=None, check_same_thread=False)
    try:
        db.execute(f"PRAGMA key = \"x'{raw_key(key).hex()}'\"")
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        if db.execute("PRAGMA cipher_integrity_check").fetchall():
            raise sqlcipher3.DatabaseError("a page fails its check")
        # What SQLite sets aside while it works stays in memory, never in a file of its own
        # outside the volume: the image's root is read only.
        db.execute("PRAGMA temp_store = MEMORY")
        done = db.execute("PRAGMA user_version").fetchone()[0]
        if done > len(MIGRATIONS):
            raise VaultError(
                f"the vault was made by a newer connector (its schema is {done}, this one "
                f"knows {len(MIGRATIONS)}): run that version",
                "newer",
            )
        for n in range(done, len(MIGRATIONS)):
            # Each migration and its number in one transaction: one interrupted leaves the
            # vault as it was.
            db.executescript(
                f"BEGIN IMMEDIATE; {MIGRATIONS[n]} PRAGMA user_version = {n + 1}; COMMIT;"
            )
    except sqlcipher3.DatabaseError:
        db.close()
        raise VaultError(DAMAGED, "damaged") from None
    except BaseException:
        db.close()
        raise
    return db


class Vault:
    """The database on disk (`path`), its fingerprint beside it (`id_path`), and the open
    database while unlocked. Every read and change goes through one connection, one thread at
    a time; a change writes only its own rows, in a transaction (S18.3.1)."""

    def __init__(self, path: Path):
        self.path = path
        self.id_path = path.with_suffix(".id")
        self._db: sqlcipher3.Connection | None = None
        self._fp: str | None = None  # the open vault's, from its key
        self._mutex = threading.RLock()

    # ----- making and opening -----

    def exists(self) -> bool:
        return self.path.exists()

    def create(self, key: bytes | None = None) -> list[str]:
        """A new key (random, or the one the words typed at `reset` give), the vault made empty
        under it and left open; the words shown once. The database is made under another name
        and moved into place last, its fingerprint beside it first, so a vault that is there
        is whole."""
        with self._mutex:
            if self.path.exists():
                raise VaultError(texts.text("vault-exists", {"path": str(self.path)}))
            key = key or os.urandom(16)
            making = self.path.with_name(self.path.name + ".new")
            _remove(making)
            # Made empty with the volume's mode for secrets before SQLCipher writes a page: a
            # SQLite file's own default mode lets others read it.
            os.close(os.open(making, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            _connect(making, key).close()
            fp = fingerprint(key)
            tmp = self.id_path.with_name(self.id_path.name + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(fp + "\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.id_path)
            os.replace(making, self.path)
            self._open(key)
            return words.to_words(key)

    def reset(self, phrase: str | None = None) -> list[str]:
        """Lost words (S18.3.4): the vault deleted, a new one made under new words."""
        key = words.from_words(phrase) if phrase else None
        with self._mutex:
            self.lock()
            _remove(self.path)
            self.id_path.unlink(missing_ok=True)
            return self.create(key)

    @property
    def locked(self) -> bool:
        return self._db is None

    def unlock(self, phrase: str) -> None:
        """The words are this vault's, and the database opens under them, every page checked:
        a file changed since it was written is told now (S18.3.1), never at its first use."""
        key = self._key_of(phrase)
        with self._mutex:
            self.lock()
            self._open(key)

    def _open(self, key: bytes) -> None:
        """The database, there beside the fingerprint the key matched (`_stored`), opened."""
        if self.path.stat().st_size == 0:
            # SQLite takes an empty file for a new database; a vault is never one (`create`
            # moves it into place made), so this one lost what it held.
            raise VaultError(DAMAGED, "damaged")
        self._db = _connect(self.path, key)
        self._fp = fingerprint(key)

    def check(self, phrase: str) -> None:
        """Whether these are the vault's words, changing nothing: what each action on the page
        asks first (S18.11.4)."""
        self._key_of(phrase)

    def _key_of(self, phrase: str) -> bytes:
        try:
            key = words.from_words(phrase)
        except words.PhraseError as e:
            # The message may name a mistyped word, for the person typing; the kind never does.
            raise VaultError(str(e), "not a valid phrase", e.code) from None
        # Open, the vault's own fingerprint is the one its key gave; locked, the one beside it.
        held = self._fp or self._stored()
        if held != fingerprint(key):
            raise VaultError("words-vault-other", "another vault's")
        return key

    def lock(self) -> None:
        """The database closed, and with it the only copy of its key (S18.3.2)."""
        with self._mutex:
            if self._db is not None:
                self._db.close()
            self._db = self._fp = None

    def fingerprint(self) -> str | None:
        if self._fp:
            return self._fp
        try:
            return self._stored()
        except VaultError:
            return None

    def _stored(self) -> str:
        """The fingerprint kept beside the vault: what `status` and the health check read,
        which never fails on a file damaged or replaced (S18.3.2)."""
        if not self.path.exists():
            raise VaultError("vault-missing")
        try:
            fp = self.id_path.read_text().strip()
        except OSError, UnicodeDecodeError:
            fp = ""
        if not FINGERPRINT.fullmatch(fp):
            raise VaultError(texts.text("fingerprint-unread", {"path": str(self.id_path)}))
        return fp

    @contextlib.contextmanager
    def _use(self, write: bool = False) -> Iterator[sqlcipher3.Connection]:
        with self._mutex:
            if self._db is None:
                raise VaultError("vault-locked")
            if not write:
                yield self._db
                return
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    # ----- the credentials -----

    def get(self, connection_id: str) -> dict | None:
        """The credentials, or None."""
        with self._use() as db:
            row = db.execute(
                "SELECT credentials FROM ConnectionCredential WHERE connectionId = ? "
                "AND NOT deleted",
                (connection_id,),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def host(self, connection_id: str) -> str | None:
        """The host the credentials were bound to when filed (S18.7.3)."""
        with self._use() as db:
            row = db.execute(
                "SELECT host FROM ConnectionCredential WHERE connectionId = ? AND NOT deleted",
                (connection_id,),
            ).fetchone()
        return row[0] if row else None

    def put(self, connection_id: str, credentials: dict, host: str | None = None, at=None) -> None:
        """File credentials, bound to the host they may be sent to: a driver with a host of
        its own binds none. `at`: when the owner sealed them, kept to refuse an older box;
        without it, the time already held stays."""
        with self._use(write=True) as db:
            db.execute(
                "INSERT INTO ConnectionCredential (id, connectionId, credentials, host, sealedAt)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT (connectionId) WHERE NOT deleted DO UPDATE SET"
                " credentials = excluded.credentials, host = excluded.host,"
                " sealedAt = CASE WHEN ? THEN excluded.sealedAt ELSE sealedAt END",
                (_new_id("CnCrd"), connection_id, json.dumps(credentials), host, at or 0, bool(at)),
            )

    def sealed_at(self, connection_id: str) -> float:
        with self._use() as db:
            row = db.execute(
                "SELECT sealedAt FROM ConnectionCredential WHERE connectionId = ? AND NOT deleted",
                (connection_id,),
            ).fetchone()
        return row[0] if row else 0

    def delete(self, connection_id: str) -> None:
        """A Connection's credentials deleted: soft, the secret cleared, so the row says which
        Connection's were held, for which host and when they went, and nothing of them
        (schema.md §10)."""
        with self._use(write=True) as db:
            db.execute(
                "UPDATE ConnectionCredential SET deletedAt = ?, credentials = NULL "
                "WHERE connectionId = ? AND NOT deleted",
                (_now(), connection_id),
            )

    def ids(self) -> list[str]:
        with self._use() as db:
            return [
                r[0]
                for r in db.execute(
                    "SELECT connectionId FROM ConnectionCredential WHERE NOT deleted ORDER BY 1"
                )
            ]

    # ----- the pairing's keys -----

    def _pairing_key(self, name: str) -> bytes | None:
        with self._use() as db:
            row = db.execute(
                "SELECT raw FROM PairingKey WHERE name = ? AND NOT deleted", (name,)
            ).fetchone()
        return bytes(row[0]) if row else None

    def sealing_key(self) -> bytes | None:
        """The raw private sealing key, kept in the vault so a stolen volume cannot open the
        boxes sealed to it (S18.4.5); None until a pairing made one."""
        return self._pairing_key("sealing")

    def action_key(self) -> bytes | None:
        """The raw private action key, which signs every call but a locked report and
        `unpaired`: kept here, so a copy of the volume can do no more than say the connector is
        locked (S18.2.4.4); None until a pairing made one."""
        return self._pairing_key("action")

    def keep_keys(self, sealing: bytes, action: bytes) -> None:
        """A pairing's private keys, kept together; empty ones forget them (S18.4.4). Those
        they replace are deleted, soft, their keys cleared (schema.md §10)."""
        with self._use(write=True) as db:
            db.execute(
                "UPDATE PairingKey SET deletedAt = ?, raw = NULL WHERE NOT deleted", (_now(),)
            )
            if sealing and action:
                db.executemany(
                    "INSERT INTO PairingKey (id, name, raw) VALUES (?, ?, ?)",
                    ((_new_id("PrKey"), "sealing", sealing), (_new_id("PrKey"), "action", action)),
                )


def _now() -> str:
    """A soft delete's time, as schema.md §10 has it: ISO 8601, in UTC."""
    return dt.datetime.now(dt.UTC).isoformat()


def _remove(path: Path) -> None:
    """A database and the journal SQLite may leave beside it."""
    for p in (path, path.with_name(path.name + "-journal")):
        p.unlink(missing_ok=True)
