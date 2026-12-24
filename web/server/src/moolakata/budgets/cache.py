"""A budget's month figures and monthly totals, kept once worked out (requirements S7.3.10),
under the data version they were worked out from (docs/schema.md §8). The version is read in
the same transaction as the figures' data, so a month is never kept under a version newer than
its data; any write to what figures come from moves the version on, and a month worked out
before it is worked out again. Only a read's figures are kept: a write's could still be rolled
back. Refresh forgets a budget's months at once.

`CHECK` (on in the tests) works a month out again on every hit and fails if the kept figures
differ, so every test that reads a month also proves the cache returns what the data says.
"""

import itertools
import threading
import weakref
from collections import OrderedDict

from sqlalchemy.orm import Session

from ..store import data_version

KEEP = 512  # months kept, the least recently used dropped first
# A month's totals, one for each budget, viewer and month: a month's figures read every month
# of its lines before it.
KEEP_TOTALS = 4096
CHECK = False

_lock = threading.Lock()
_months: OrderedDict = OrderedDict()
_totals: OrderedDict = OrderedDict()
# Each database opened in this process, numbered as first seen, so two never share a key even
# when their versions agree.
_opened: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_numbers = itertools.count(1)


class Stale(AssertionError):
    """A kept month differs from the one its data gives (CHECK)."""


def _database(s: Session) -> int:
    engine = s.get_bind().engine
    with _lock:
        n = _opened.get(engine)
        if n is None:
            n = _opened[engine] = next(_numbers)
        return n


def month(s: Session, key: tuple, work):
    """The month `key` names: kept, or worked out by `work()` and kept when the session is a
    read."""
    return _kept(s, _months, KEEP, [key], lambda _: [work()])[0]


def totals(s: Session, keys: list[tuple], work) -> list:
    """Months' totals (`totals.py`), each kept as a month's figures are, the budget's id first
    in its key: those not kept worked out together by `work(missing)`, which gives one for each
    key it is given, in their order."""
    return _kept(s, _totals, KEEP_TOTALS, keys, work)


def _kept(s: Session, store: OrderedDict, most: int, keys: list[tuple], work) -> list:
    """What `keys` name: the kept, and the rest worked out together by `work`, kept when the
    session is a read. With `CHECK`, each kept one is worked out again on its own, so one worked
    out with others is proved the same as one alone."""
    version = (_database(s), data_version.read(s))
    out: dict[tuple, object] = {}
    with _lock:
        for key in keys:
            hit = store.get((*version, *key))
            if hit is not None:
                store.move_to_end((*version, *key))
                out[key] = hit
    if CHECK:
        for key, hit in out.items():
            if work([key])[0] != hit:
                raise Stale(f"the kept {key} differs from its data")
    missing = [k for k in keys if k not in out]
    if missing:
        got = work(missing)
        out.update(zip(missing, got, strict=True))
        if data_version.read_only(s):
            with _lock:
                for key, value in zip(missing, got, strict=True):
                    store[(*version, *key)] = value
                while len(store) > most:
                    store.popitem(last=False)
    return [out[k] for k in keys]


def forget(budget_id: str) -> None:
    """Refresh: the budget's months and totals are worked out again on their next read."""
    with _lock:
        for store in (_months, _totals):
            for k in [k for k in store if k[2] == budget_id]:
                del store[k]


def clear() -> None:
    with _lock:
        _months.clear()
        _totals.clear()
