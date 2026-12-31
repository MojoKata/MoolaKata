"""The break-glass code (requirements S15.5.2): the way to rotate when the recovery phrase is
lost while the server runs. `moolakata keys break-glass`, run inside the server's container,
asks the running, unlocked server over its Unix socket for a code; an admin types it into
Settings › Key Storage › Rotate in place of the current phrase. The code lasts 15 minutes and
is used once; only its hash is held, in memory, so a restart voids it. Whoever reaches the
socket of an unlocked server can already read its data key from memory, so the code gives
them nothing new (S15.7.1); it keeps the new phrase off the host's terminal and its logs."""

import datetime as dt
import hashlib
import hmac
import secrets
import threading
import time

from .. import clock

LIFE = 15 * 60
# Crockford's base32: no I, L, O or U to misread.
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


BODY = 8


def _normal(code: str) -> str:
    # The `BG` in front is dropped only when it is there: by the length, since a body may itself
    # start with BG (S15.5.2).
    s = "".join(ch for ch in code.upper() if ch.isalnum())
    return s[2:] if len(s) == BODY + 2 and s.startswith("BG") else s


def _hash(code: str) -> bytes:
    return hashlib.sha256(b"moolakata break-glass|" + _normal(code).encode()).digest()


class BreakGlass:
    """At most one code at a time: a new one replaces the last."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hash: bytes | None = None
        self._until = 0.0

    def issue(self) -> tuple[str, dt.datetime]:
        body = "".join(secrets.choice(ALPHABET) for _ in range(BODY))
        code = f"BG-{body[:4]}-{body[4:]}"
        with self._lock:
            self._hash, self._until = _hash(code), time.monotonic() + LIFE
        return code, clock.now() + dt.timedelta(seconds=LIFE)

    def use(self, code: str) -> bool:
        """Whether the code is the one on issue and unexpired; a right one is used up."""
        with self._lock:
            ok = (
                self._hash is not None
                and time.monotonic() < self._until
                and hmac.compare_digest(self._hash, _hash(code))
            )
            if ok:
                self._hash = None
            return ok
