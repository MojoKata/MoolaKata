"""The columns and constraints every table carries (docs/schema.md §2, §4, §7).

A record table has a prefixed id with its CHECK, is WITHOUT ROWID, and carries the
soft-delete fields with their CHECK. Every table with an id, a record or not, carries
`version`, `createdAt` and `updatedAt` (schema.md §2). Tables removed outright (schema.md
§4.4) say so in `info["exception"]`. Every table says how it is seen (`Seen`, schema.md §7)
in `info["seen"]`.
"""

from dataclasses import dataclass

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    text,
)

from ..sortings import declare
from ..types import UtcTimestamp


@dataclass(frozen=True)
class Via:
    """Made with a permission on the record a key in its body names (docs/schema.md §7.9):
    a transaction with `writable` on its account."""

    key: str
    permission: str = "writable"
    # The refusal's code at the key's field: without the permission (403), and when the caller
    # can't read it (404); by default the access check's own.
    refused: str | None = None
    missing: str | None = None


@dataclass(frozen=True)
class ByKind:
    """Made with a permission on the record a kind column and a key name together: a document's
    link, on whatever it is attached to. `tables` maps each kind to its table."""

    kind: str
    key: str
    tables: tuple[tuple[str, str], ...]
    permission: str = "writable"
    refused: str | None = None
    missing: str | None = None


@dataclass(frozen=True)
class AllOf:
    """Made only with every one of several: a reimbursement, with both sides writable."""

    rules: tuple[Via | ByKind, ...]


# Who may make a record of a table without a parent to ask: any signed-in user, one's own (a
# per-user table's rows are the caller's), admins, nobody (the server's own), or the route's
# own code, when the rule is one of a kind (a relationship between two people).
CREATORS = ("anyone", "own", "admin", "never", "code")
Creates = Via | ByKind | AllOf | str


@dataclass(frozen=True)
class Seen:
    """How a table's records are seen (docs/schema.md §7), which decides its `<Table>Access`
    view: generated for a root, a child, a per-user table or admin data; written by hand for a
    rule of its own; none for a relation, household data or the server's own."""

    how: str
    share: str | None = None  # a root's share kind, and for a share table its target's
    share_prefix: str | None = None  # the prefix of a root's `<Table>Share` table
    key: str | None = None  # a child's parent key, a per-user table's user column
    configurable: bool = False  # a per-user table whose rows hold secrets (Connection)
    # Changing these asks `configurable`, not `writable` (§7.6): an account's settings.
    settings: tuple[str, ...] = ()
    # What any write of a row asks: `configurable` for what a record covers (its accounts).
    writes: str = "writable"
    # Who may make one (§7.9); None takes its kind's default (`creates_of`).
    creates: Creates | None = None

    @staticmethod
    def root(share: str, share_prefix: str, settings: tuple[str, ...] = ()) -> Seen:
        """One of the shareable kinds, by the plain rule: its owner, and its shares (its
        `<Table>Share` table, made with the prefix given). Anyone signed in makes one."""
        return Seen("root", share=share, share_prefix=share_prefix, settings=settings)

    @staticmethod
    def child(key: str, writes: str = "writable", creates: Creates | None = None) -> Seen:
        """Seen as the record its NOT NULL key names is; made, by default, with what changing
        it asks of that record (`writes`)."""
        return Seen("child", key=key, writes=writes, creates=creates)

    @staticmethod
    def rule(
        share: str | None = None, share_prefix: str | None = None, creates: Creates = "code"
    ) -> Seen:
        """A view written by hand; `share` when it is a shareable kind with rules of its own,
        with the prefix of its `<Table>Share` table."""
        return Seen("rule", share=share, share_prefix=share_prefix, creates=creates)

    @staticmethod
    def shares(kind: str) -> Seen:
        """A `<Table>Share` table: an item of a shareable kind granted to a user or a group
        (§7). Whoever may share the item holds its shares; a grantee reads their own."""
        return Seen("share", share=kind, key="targetId")

    @staticmethod
    def per_user(key: str, configurable: bool = False) -> Seen:
        return Seen("per-user", key=key, configurable=configurable)

    @staticmethod
    def relation() -> Seen:
        """A pure many-to-many table: reached through one of its sides' views."""
        return Seen("relation")

    @staticmethod
    def household(creates: Creates) -> Seen:
        """Read by every signed-in local user; made as `creates` says."""
        return Seen("household", creates=creates)

    @staticmethod
    def admin() -> Seen:
        return Seen("admin")

    @staticmethod
    def server() -> Seen:
        """Read only by the server's own code, never by a user's query."""
        return Seen("server")


NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
metadata = MetaData(naming_convention=NAMING)


DELETED = '"deletedAt" IS NOT NULL'
# Who deleted it is named whenever it is deleted, System for the server's own work (S10.1.10).
DELETED_BY = '("deletedAt" IS NULL) = ("deletedById" IS NULL)'


def done_by(at: str, by: str, name: str) -> CheckConstraint:
    """An event's who beside its when: named exactly when it happened (schema.md §4.1)."""
    return CheckConstraint(f'("{at}" IS NULL) = ("{by}" IS NULL)', name=name)


def soft_delete() -> list:
    """`deleted` is generated from `deletedAt`, so the two can't disagree (schema.md §4.1)."""
    return [
        Column("deleted", Boolean, Computed(DELETED, persisted=False)),
        Column("deletedAt", UtcTimestamp),
        Column("deletedById", Text, ForeignKey("User.id")),
        CheckConstraint(DELETED_BY, name="deleted_by"),
    ]


# A counter column's name starts with it: `version`, the row's own, and any other a table keeps
# for fields its people's drafts don't hold (`versionBackEnd`), schema.md §2.
COUNTER = "version"


def versioned(counter: str | None) -> dict:
    """A field's declaration of the counter that governs it (schema.md §2), for its column's
    `info`: a counter column of its own table, or None for a field nothing watches."""
    return {"versioned": counter}


# A stored message's three columns (schema.md §11) carry its name in their `info`.
SAID = "said"


def said(name: str, *, required: bool = False, info: dict | None = None) -> tuple[Column, ...]:
    """A message a row keeps (schema.md §11): its code of the message table, its values as
    JSON, and the words made when it was stored, read once the table no longer makes them
    (S17.3.11). `required`: a row always has one."""
    tag = {SAID: name, **(info or {})}
    return (
        Column(f"{name}Code", Text, nullable=not required, info=tag),
        Column(f"{name}Values", Text, nullable=False, server_default=text("'{}'"), info=tag),
        Column(f"{name}Text", Text, nullable=not required, info=tag),
    )


# The words of a message whose code and values are other columns of its row carry their names.
SAID_BY = "said by"


def said_by(code: str, values: str, *, required: bool = False, name: str = "text") -> Column:
    """The words of a message a row keeps whose code and values are columns of their own
    (schema.md §11): an Activity entry's kind and detail. The words made when it was stored,
    read once the table no longer makes them from those (S17.3.11). `required`: as the code."""
    return Column(name, Text, nullable=not required, info={SAID_BY: (code, values)})


def counter_of(column: Column) -> str | None:
    """The counter a write of this field moves (schema.md §2): its declaration, else the row's
    `version`. A counter governs and is never governed; a table without one has none."""
    if column.name.startswith(COUNTER):
        return None
    if "versioned" in column.info:
        return column.info["versioned"]
    return COUNTER if COUNTER in column.table.c else None


def _kept(counters: tuple[str, ...] = ()) -> list[Column]:
    """The version, any other counters, and the times every table with an id carries
    (schema.md §2)."""
    return [
        Column("version", Integer, nullable=False, server_default=text("1")),
        *(Column(c, Integer, nullable=False, server_default=text("1")) for c in counters),
        Column("createdAt", UtcTimestamp, nullable=False),
        Column("updatedAt", UtcTimestamp, nullable=False),
    ]


def record(
    name: str,
    prefix: str,
    *columns,
    seen: Seen,
    sortings: dict,
    counters: tuple[str, ...] = (),
    not_figures: str | None = None,
) -> Table:
    """A table of records with a prefixed id (schema.md §2) and soft deletes (§4); `counters`
    are its counters besides `version`, each named for what it counts; `sortings` the orders
    it is listed in, a `default` among them (§9); `not_figures` why no figure is worked out
    from it, so its writes leave the data version where it is (§8)."""
    length = len(prefix) + 1 + 26
    info = {"prefix": prefix, "softDelete": True, "seen": seen, "sortings": declare(sortings)}
    if not_figures:
        info["notFigures"] = not_figures
    return Table(
        name,
        metadata,
        Column("id", Text, primary_key=True),
        *columns,
        *_kept(counters),
        *soft_delete(),
        CheckConstraint(f"id GLOB '{prefix}_*' AND length(id) = {length}", name="id"),
        sqlite_with_rowid=False,
        info=info,
    )


def pairs(name: str, *columns, sortings: dict) -> Table:
    """A many-to-many table: plural name, the pair of keys as its primary key (schema.md §1.2),
    its default sorting ending on them (§9)."""
    return Table(
        name,
        metadata,
        *columns,
        *soft_delete(),
        Column("createdAt", UtcTimestamp, nullable=False),
        info={
            "softDelete": True,
            "pairs": True,
            "seen": Seen.relation(),
            "sortings": declare(sortings),
        },
    )


def exception(
    name: str,
    reason: str,
    *columns,
    seen: Seen,
    sortings: dict,
    prefix: str | None = None,
    not_figures: str | None = None,
    **kw,
) -> Table:
    """A table that schema.md §4.4 removes outright, or never deletes from at all.
    `not_figures` says why no figure is worked out from it, so a write to it leaves the data
    version where it is (schema.md §8)."""
    cols = list(columns)
    info = {"softDelete": False, "exception": reason, "seen": seen, "sortings": declare(sortings)}
    if not_figures:
        info["notFigures"] = not_figures
    if prefix:
        length = len(prefix) + 1 + 26
        cols.insert(0, Column("id", Text, primary_key=True))
        # A table with an id carries its version and times, as a record does (schema.md §2).
        named = {c.name for c in cols if isinstance(c, Column)}
        cols += [c for c in _kept() if c.name not in named]
        cols.append(CheckConstraint(f"id GLOB '{prefix}_*' AND length(id) = {length}", name="id"))
        info["prefix"] = prefix
        kw.setdefault("sqlite_with_rowid", False)
    return Table(name, metadata, *cols, info=info, **kw)


def unique_live(table: Table, *columns: str, name: str | None = None) -> Index:
    """Uniqueness that ignores deleted records (schema.md §4.3)."""
    return Index(
        name or f"ux_{table.name}_{'_'.join(columns)}",
        *(table.c[c] for c in columns),
        unique=True,
        sqlite_where=text("NOT deleted"),
    )


def creates_of(table) -> Creates:
    """Who may make a record of a table (docs/schema.md §7.9): its declaration, else its kind's
    default. A child is made with what changing it asks of its parent; a share with
    `shareable` on its item."""
    how: Seen = table.info["seen"]
    if how.creates is not None:
        return how.creates
    if how.how == "child":
        return Via(how.key, how.writes)  # a child's key is its NOT NULL foreign key
    return {
        "root": "anyone",
        "share": Via("targetId", "shareable"),
        "per-user": "own",
        "admin": "admin",
        "server": "never",
        "relation": "code",
    }.get(how.how, "code")
