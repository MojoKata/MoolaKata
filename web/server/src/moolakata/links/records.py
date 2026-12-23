"""The records a shared item sends a link (link-protocol.md §4.4.1, §6): for each kind, the tables
whose rows cross, each row found by its `changeSeq` (docs/schema.md §8.6) and ordered by the
date it belongs to, so a change travels oldest to newest across every item together (S11.4).

A source is one table's rows for the items of one kind: the column that names the item, the
date the row is ordered by (none: it comes first, before every dated record), and the tables it
is reached through. Each row crosses whole, in this server's schema, with its `changeSeq`."""

import base64
import datetime as dt
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import Column, MetaData, Table, Text, cast, func, literal, or_, select, tuple_

from ..store.data_version import STAMP
from ..store.sortings import declare, ordered
from ..store.tables import metadata

# How many rows one query of a source reads at a time: tuning, so a part holds no more than a
# few of these besides its own records.
CHUNK = 200  # pragma: no mutate

# The rows a change streams, a source's records: no table's, each read as a date (`_d`, blank
# for none), a key (`_k`) and the item it is sent for (`_i`), listed oldest first, then by key
# (docs/schema.md §9), as each part's `after` pages through them.
STREAM = Table(
    "ChangeRow",
    MetaData(),
    Column("_d", Text),
    Column("_k", Text, primary_key=True),
    Column("_i", Text, primary_key=True),
    info={"sortings": declare({"default": ("_d", "_k", "_i")})},
)


@dataclass(frozen=True)
class Source:
    """One table's rows for an item of `kind`: `item` the column naming it (on the table, or on
    `via`, the table it is reached through by `on`), `date` the column it is ordered by."""

    kind: str
    table: str
    item: str
    date: str | None = None
    via: str | None = None
    on: tuple[str, str] | None = None  # (this table's column, `via`'s)

    @property
    def t(self):
        return metadata.tables[self.table]

    def _of(self):
        """The table holding the item and date columns."""
        return metadata.tables[self.via] if self.via else self.t

    def item_col(self):
        return self._of().c[self.item]

    def date_col(self):
        """The row's date as text ("" for none), so every source sorts alike."""
        if self.date is None:
            return literal("")
        return func.coalesce(cast(self._of().c[self.date], Text), "")

    def key_col(self):
        """A row's key: its id, or, for a table with none, its table and its primary key."""
        t = self.t
        if "id" in t.c:
            return t.c.id
        parts = [cast(c, Text) for c in t.primary_key.columns]
        out = literal(f"{t.name}:")
        for i, p in enumerate(parts):
            out = out + (literal("|") + p if i else p)
        return out

    def base(self, *cols):
        q = select(*cols)
        if self.via:
            v = metadata.tables[self.via]
            q = q.select_from(self.t.join(v, self.t.c[self.on[0]] == v.c[self.on[1]]))
        return q

    def within(self, whole: list[str], changed: list[str], since: int | None, up_to: int):
        """The rows of the change: every one up to `upTo` of an item sent whole, and those
        written after `from` of the rest."""
        seq = self.t.c[STAMP]
        terms = []
        if whole:
            terms.append(self.item_col().in_(whole) & (seq <= up_to))
        if changed:
            terms.append(self.item_col().in_(changed) & (seq > (since or 0)) & (seq <= up_to))
        return or_(*terms) if terms else literal(False)


# What each kind sends as records. The kinds' own lists are filled in by what crosses for each
# (link-protocol.md §6); an account's records start with the account, its transactions and
# their splits.
SOURCES: tuple[Source, ...] = (
    Source("account", "Account", "id"),
    Source("account", "Transaction", "accountId", "date"),
    Source("account", "Split", "accountId", "date", via="Transaction", on=("transactionId", "id")),
)


def sources(kinds: set[str]) -> list[Source]:
    return [s for s in SOURCES if s.kind in kinds]


def plain(v):
    """A column's value as JSON carries it, exactly: a date or time as ISO text, a number with
    a fraction as its digits, bytes as base64."""
    if isinstance(v, dt.datetime | dt.date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, bytes):
        return base64.b64encode(v).decode()
    return v


@dataclass(frozen=True)
class Record:
    date: str
    key: str
    item: str
    table: str
    row: dict

    @property
    def at(self) -> tuple[str, str, str]:
        return (self.date, self.key, self.item)

    def entry(self) -> dict:
        return {"table": self.table, "itemId": self.item, "key": self.key, "row": self.row}


def read(
    s,
    src: Source,
    whole: list[str],
    changed: list[str],
    since: int | None,
    up_to: int,
    after: tuple[str, str, str] | None,
) -> Iterator[Record]:
    """A source's rows in the change, after `after` (date, key, item), oldest first, read a
    chunk at a time."""
    cols = [c for c in src.t.c if not c.computed]
    q = (
        src.base(
            src.date_col().label("_d"), src.key_col().label("_k"), src.item_col().label("_i"), *cols
        )
        .where(src.within(whole, changed, since, up_to))
        .subquery()
    )
    at = tuple_(q.c._d, q.c._k, q.c._i)
    while True:
        page = select(q)
        if after is not None:
            page = page.where(at > tuple_(*after))
        rows = s.execute(ordered(page, "default", model=STREAM, on=q).limit(CHUNK)).all()
        for r in rows:
            m = r._mapping
            row = {c.name: plain(m[c.name]) for c in cols}
            yield Record(m["_d"], m["_k"], m["_i"], src.table, row)
        if len(rows) < CHUNK:
            return
        after = (rows[-1][0], rows[-1][1], rows[-1][2])


def count(s, src: Source, whole, changed, since, up_to) -> tuple[int, str | None]:
    """How many rows of the source the change holds, and the oldest date among them."""
    d = src.date_col()
    q = src.base(func.count(), func.min(func.nullif(d, ""))).where(
        src.within(whole, changed, since, up_to)
    )
    n, oldest = s.execute(q).one()
    return int(n or 0), oldest


def per_item(s, src: Source, whole, changed, since, up_to) -> set[str]:
    """The items the source has rows of in the change."""
    i = src.item_col()
    q = src.base(i).where(src.within(whole, changed, since, up_to)).distinct()
    return set(s.execute(q).scalars())
