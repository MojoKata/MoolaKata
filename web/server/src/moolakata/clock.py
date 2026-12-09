"""The server's idea of now. Code asks here instead of the datetime module, so the generated
mockup (requirements S12.9) can be built on a fixed day and come out the same every time.

Within a save (`store.db.Database.tx`) now is the save's one moment: every stamp it writes,
created, updated, deleted and its Activity, reads the moment the save began (schema.md §2)."""

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_fixed: dt.datetime | None = None
_moment: ContextVar[dt.datetime | None] = ContextVar("moment", default=None)


def _read() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def now() -> dt.datetime:
    # A fixed clock is one moment already, and holds even inside a save begun before it.
    if _fixed is not None:
        return _fixed
    held = _moment.get()
    return held if held is not None else _read()


@contextmanager
def one_moment() -> Iterator[dt.datetime]:
    """Now held at one moment for what runs inside: a save's (one save, one moment)."""
    token = _moment.set(now())
    try:
        yield _moment.get()
    finally:
        _moment.reset(token)


def today() -> dt.date:
    """Today in UTC; a user's today follows their zone (S14.9.5) where it matters."""
    return now().date()


def frozen() -> bool:
    return _fixed is not None


def fix(at: dt.datetime | None) -> None:
    """Freeze the clock (the mockup's build), or release it with None."""
    global _fixed
    _fixed = at
