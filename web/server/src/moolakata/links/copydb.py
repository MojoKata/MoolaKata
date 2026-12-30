"""The linked copy's own database (requirements S11.9.1, S11.9.11): what a link brought in,
under the copy's key. It keeps its own history of revisions, applied when the copy is opened."""

from sqlalchemy import (
    Column,
    Engine,
    Integer,
    MetaData,
    Table,
    Text,
)

from ..store.sortings import declare, folded

metadata = MetaData()

# Each shared item as it arrived: its kind, owner, the people here it names, and its version.
Item = Table(
    "Item",
    metadata,
    Column("id", Text, primary_key=True),  # the item's id at its source
    Column("kind", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("ownerName", Text, nullable=False),
    Column("viewers", Text, nullable=False),  # JSON: local user ids it names
    Column("version", Integer, nullable=False),
    Column("asOf", Text, nullable=False),
    info={"sortings": declare({"default": ("kind", folded("name"), "id")})},
)

# What its screens show, worked out at its source (S11.3.1): one document a screen request, as
# the person it was worked out for sees it.
Doc = Table(
    "Doc",
    metadata,
    Column("itemId", Text, primary_key=True),
    Column("path", Text, primary_key=True),  # the screen's API path, with its query
    Column("viewer", Text, primary_key=True),  # the local user it was worked out for
    Column("body", Text, nullable=False),  # JSON, as the source's API answered it
    info={"sortings": declare({"default": ("itemId", "path", "viewer")})},
)

# A budget's monthly totals (S11.3.1.2, link-protocol.md §6), as its source worked them out
# for one person: a month's, `plan` or `recurring`, by key.
Totals = Table(
    "Totals",
    metadata,
    Column("itemId", Text, primary_key=True),
    Column("viewer", Text, primary_key=True),  # the local user they were worked out for
    Column("key", Text, primary_key=True),
    Column("figures", Text, nullable=False),  # JSON
    info={"sortings": declare({"default": ("itemId", "viewer", "key")})},
)

# A document or a tax book's document file that crossed (S11.9.6): its staged blob's name, as the
# server in front placed it under the hand-off's files/ ("" while it hasn't arrived), the type
# found from its bytes, and the length and hash of its plain bytes, as signed at the source.
File = Table(
    "File",
    metadata,
    Column("id", Text, primary_key=True),  # its id at the source
    Column("itemId", Text, nullable=False),
    Column("fileName", Text, nullable=False),  # random, under the hand-off's files/
    Column("contentType", Text, nullable=False),
    Column("length", Integer, nullable=False),
    Column("sha256", Text, nullable=False),
    Column("thumbnail", Text),  # data URL
    Column("meta", Text, nullable=False),  # JSON: date, amount, payee, text read
    info={"sortings": declare({"default": ("id",)})},
)

# The changes applied, in order (S11.9.5).
# The records a shared item brought, each as its source wrote it, with the `changeSeq` of its
# last write there (link-protocol.md §4.4): a row is kept per item it came for.
Row = Table(
    "Row",
    metadata,
    Column("itemId", Text, primary_key=True),
    Column("tbl", Text, primary_key=True),  # its table at the source
    Column("key", Text, primary_key=True),  # its id there, or its table and primary key
    Column("changeSeq", Integer, nullable=False),
    Column("body", Text, nullable=False),  # JSON: the row whole, in the source's schema
    info={"sortings": declare({"default": ("itemId", "tbl", "key")})},
)

# The changes applied, in order (S11.9.5): each part's `upTo` and `from`, whether more parts
# of its change follow it, the source's schema revision it was read at (S11.9.11), and its
# signature's hash, so one staged again after a stop is taken as applied, never twice.
Applied = Table(
    "Applied",
    metadata,
    Column("n", Integer, primary_key=True, autoincrement=True),
    Column("upTo", Integer, nullable=False),
    Column("since", Integer),
    Column("more", Integer, nullable=False),
    Column("appliedAt", Text, nullable=False),
    Column("revision", Text),
    Column("sig", Text),
    info={"sortings": declare({"default": ("n",), "newest first": ("-n",)})},
)

Revision = Table(
    "Revision",
    metadata,
    Column("n", Integer, primary_key=True),
    info={"sortings": declare({"default": ("n",)})},
)


def _by_up_to(conn) -> None:
    """Changes by `upTo` (link-protocol.md §4.4): the records a copy holds, and the changes
    applied by how far they reach. A copy that recorded them by the source's sequence starts its
    record again."""
    had = [r[1] for r in conn.exec_driver_sql('PRAGMA table_info("Applied")').fetchall()]
    if had and "upTo" not in had:
        conn.exec_driver_sql('DROP TABLE "Applied"')
    metadata.create_all(conn)


def _with_revision(conn) -> None:
    """Each change applied names the source's revision it was read at, so a change from a later
    one migrates the copy first (S11.9.11)."""
    had = [r[1] for r in conn.exec_driver_sql('PRAGMA table_info("Applied")').fetchall()]
    if "revision" not in had:
        conn.exec_driver_sql('ALTER TABLE "Applied" ADD COLUMN revision TEXT')


def _with_totals(conn) -> None:
    """A budget's monthly totals, from which the copy works its figures out (S7.3.10)."""
    Totals.create(conn, checkfirst=True)


def _with_signature(conn) -> None:
    """Each change applied names its signature's hash (S11.9.5.3)."""
    had = [r[1] for r in conn.exec_driver_sql('PRAGMA table_info("Applied")').fetchall()]
    if "sig" not in had:
        conn.exec_driver_sql('ALTER TABLE "Applied" ADD COLUMN sig TEXT')


# Each revision of the copy's schema, in order; the copy records the last one applied.
REVISIONS = [
    lambda conn: metadata.create_all(conn),
    _by_up_to,
    _with_revision,
    _with_totals,
    _with_signature,
]


def upgrade(engine: Engine) -> int:
    with engine.begin() as conn:
        Revision.create(conn, checkfirst=True)
        have = conn.exec_driver_sql('SELECT max(n) FROM "Revision"').scalar() or 0
        for n, step in enumerate(REVISIONS[have:], start=have + 1):
            step(conn)
            conn.execute(Revision.insert().values(n=n))
        return len(REVISIONS)
