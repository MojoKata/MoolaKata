"""The checks of docs/schema.md §5, run by the test suite against the table declarations, a
database migrated to head, and the Connector's vault and Courier's store as each makes it
(§10)."""

import re
from dataclasses import dataclass

from sqlalchemy import MetaData, Table

from .. import paths
from . import access_views, sortings, views
from .tables._base import COUNTER, DELETED, DELETED_BY, SAID, SAID_BY, Seen

SCHEMA_MD = paths.ROOT / "docs" / "schema.md"
INFRA = {"SchemaRevision"}
CAMEL = re.compile(r"^[a-z][a-zA-Z0-9]*$")
SOFT_FIELDS = {"deleted", "deletedAt", "deletedById"}


@dataclass(frozen=True)
class PrefixRow:
    prefix: str
    table: str


def prefix_rows(text: str | None = None) -> list[PrefixRow]:
    """The rows of schema.md §3's one table of prefixes, each a table's."""
    text = text if text is not None else SCHEMA_MD.read_text()
    section = text.split("## 3. Prefixes", 1)[1].split("\n## ", 1)[0]
    rows = []
    for line in section.splitlines():
        m = re.match(r"^\|\s*([A-Z][A-Za-z]{0,4})\s*\|\s*([A-Za-z]+)\s*\|", line)
        if m:  # never the header: "Prefix" is longer than any prefix
            rows.append(PrefixRow(m.group(1), m.group(2)))
    return rows


KEPT = {"version", "createdAt", "updatedAt"}


def counted_tables(text: str | None = None) -> set[str]:
    """The counted tables schema.md §2 names, whose version counts and never locks."""
    text = text if text is not None else SCHEMA_MD.read_text()
    section = text.split("## 2. Primary keys", 1)[1].split("\n## ", 1)[0]
    item = section.split("**Counted**", 1)[1].split("\n  - ", 1)[0]
    return set(re.findall(r"`([A-Z][A-Za-z]*)`", item.split(".", 1)[0]))


def check_metadata(metadata: MetaData, text: str | None = None) -> list[str]:
    problems: list[str] = []
    rows = prefix_rows(text)
    prefixes = [r.prefix for r in rows]
    if prefixes != sorted(prefixes):
        problems.append("schema.md §3: the prefixes are not sorted by prefix")
    seen: set[str] = set()
    for r in rows:
        if r.prefix in seen:
            problems.append(f"schema.md §3: prefix {r.prefix} is listed twice")
        seen.add(r.prefix)
    documented = {r.table: r.prefix for r in rows}
    exempt = not_said(text)

    for t in metadata.sorted_tables:
        problems += _check_names(t)
        has_id = "id" in t.c
        prefix = t.info.get("prefix")
        if has_id:
            if t.name not in documented:
                problems.append(f"{t.name} has no row in schema.md §3")
            elif documented[t.name] != prefix:
                problems.append(
                    f"{t.name}: prefix {prefix} but schema.md §3 says {documented[t.name]}"
                )
            if t.dialect_options["sqlite"]["with_rowid"]:
                problems.append(f"{t.name} is not WITHOUT ROWID")
            if not _has_id_check(t, prefix):
                problems.append(f"{t.name} lacks the CHECK on its id's form")
            if KEPT - set(t.c.keys()):
                problems.append(f"{t.name} lacks {sorted(KEPT - set(t.c.keys()))} (schema.md §2)")
        problems += _check_soft_delete(t)
        problems += _check_who(t)
        problems += _check_messages(t, exempt)
        problems += _check_seen(t)
        problems += _check_counters(t)
        problems += check_sortings(t)
    elsewhere = other_tables(text)
    theirs = {name for names in elsewhere.values() for name in names}
    for r in rows:
        if r.table not in metadata.tables and r.table not in theirs:
            problems.append(f"schema.md §3 names {r.table}, which is not a table")
    for name in sorted(theirs & set(metadata.tables)):
        problems.append(f"schema.md §10 names {name}, a table of the server's database")
    for name in sorted(theirs):
        if sum(name in names for names in elsewhere.values()) > 1:
            problems.append(f"schema.md §10 names {name} in more than one database")
    for table, column in sorted(exempt):
        t = metadata.tables.get(table)
        if t is None or column not in t.c or {SAID, SAID_BY} & t.c[column].info.keys():
            problems.append(f"schema.md §11 lists {table}.{column}, which holds no words")
    problems += _check_defaults_written(metadata, text)
    return problems


OTHERS = "## 10. The Connector's vault and Courier's store"


def other_tables(text: str | None = None) -> dict[str, set[str]]:
    """schema.md §10's tables of the Connector's vault and Courier's store, by the name of the
    database's file (`vault.db`, `store.db`)."""
    return {db: records | counters for db, (records, counters) in _other_rows(text).items()}


def record_tables(text: str | None = None) -> dict[str, set[str]]:
    """schema.md §10's record tables of each of those databases, which soft-delete (§4); the
    rest are its counters, which prune their rows."""
    return {db: records for db, (records, _) in _other_rows(text).items()}


def _other_rows(text: str | None) -> dict[str, tuple[set[str], set[str]]]:
    text = text if text is not None else SCHEMA_MD.read_text()
    section = text.partition(OTHERS)[2].split("\n## ", 1)[0]
    out: dict[str, tuple[set[str], set[str]]] = {}
    for line in section.splitlines():
        m = re.match(r"^\s*\|\s*`([a-z]+\.db)`\s*\|([^|]*)\|([^|]*)\|\s*$", line)
        if m:
            records, counters = (set(re.findall(r"`([A-Za-z]+)`", g)) for g in m.group(2, 3))
            out[m.group(1)] = (records, counters)
    return out


# The soft delete of a record table of the vault or the store (schema.md §10, §4.1): `deletedAt`,
# when, and `deleted`, generated from it, so nothing writes it.
GENERATED_DELETED = "deleted INTEGER GENERATED ALWAYS AS (deletedAt IS NOT NULL) VIRTUAL"


def _soft_delete_problems(connection, name: str, sql: str, record: bool) -> list[str]:
    """A record table soft-deletes: `deletedAt` a time, `deleted` generated from it, and every
    unique index partial on `NOT deleted` (§4.3); a counter has neither column."""
    cols = {c[1]: c for c in connection.execute(f'PRAGMA table_xinfo("{name}")')}
    if not record:
        if {"deleted", "deletedAt"} & set(cols):
            return [f"{name} is a counter (schema.md §10) and soft-deletes nothing"]
        return []
    problems = []
    if "deletedAt" not in cols or cols["deletedAt"][2].upper() != "TEXT":
        problems.append(f"{name} has no deletedAt TEXT (schema.md §10, §4.1)")
    if "deleted" not in cols or GENERATED_DELETED not in " ".join(sql.split()):
        problems.append(f"{name} has no deleted generated from deletedAt (schema.md §4.1)")
    if re.search(r"\bUNIQUE\b", sql.split("(", 1)[1], re.I):
        problems.append(f"{name} has a UNIQUE column that counts deleted rows (schema.md §4.3)")
    # Those CREATE INDEX made (`c`): a UNIQUE column's own is named above.
    for index in sorted(connection.execute(f'PRAGMA index_list("{name}")'), key=lambda i: i[1]):
        _, iname, unique, origin, partial = index
        if unique and origin == "c":
            where = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = ?", (iname,)
            ).fetchone()
            if not partial or "WHERE NOT DELETED" not in " ".join((where[0] or "").upper().split()):
                problems.append(f"{name}'s unique index {iname} is not WHERE NOT deleted (§4.3)")
    return problems


def check_sqlite(connection, database: str, text: str | None = None) -> list[str]:
    """schema.md §5.7: the tables of the Connector's vault or Courier's store (`database`, its
    file's name), as the service's own code made them in `connection`, held to §1's names,
    §2's id and §3's prefixes, and to §10's list of that database's tables."""
    text = text if text is not None else SCHEMA_MD.read_text()
    named = other_tables(text).get(database, set())
    records = record_tables(text).get(database, set())
    prefixes = {r.table: r.prefix for r in prefix_rows(text)}
    have = dict(
        connection.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    )
    problems = []
    for name in sorted(have):
        sql = have[name]
        cols = list(connection.execute(f'PRAGMA table_info("{name}")'))
        if name not in named:
            problems.append(f"{database}: {name} is not among schema.md §10's tables")
        problems += [f"{database}: {p}" for p in _name_problems(name, [c[1] for c in cols])]
        prefix = prefixes.get(name)
        if prefix is None:
            problems.append(f"{database}: {name} has no row in schema.md §3")
        if [(c[1], c[2].upper()) for c in cols if c[5]] != [("id", "TEXT")]:
            problems.append(f"{database}: {name} has no id TEXT PRIMARY KEY (schema.md §2)")
        if "WITHOUT ROWID" not in sql.upper():
            problems.append(f"{database}: {name} is not WITHOUT ROWID")
        if prefix and f"id GLOB '{prefix}_*' AND length(id) = {len(prefix) + 27}" not in sql:
            problems.append(f"{database}: {name} lacks the CHECK on its id's form")
        problems += [
            f"{database}: {p}"
            for p in _soft_delete_problems(connection, name, sql, name in records)
        ]
    for name in sorted(named - set(have)):
        problems.append(f"schema.md §10 names {name}, which {database} lacks")
    return problems


def default_rows(text: str | None = None) -> dict[str, str]:
    """schema.md §9's table: each table's default sorting, as `sortings.describe` writes it."""
    text = text if text is not None else SCHEMA_MD.read_text()
    section = text.partition("## 9. Sortings")[2].split("\n## ", 1)[0]
    rows = {}
    for line in section.splitlines():
        m = re.match(r"^\|\s*([A-Z][A-Za-z]*)\s*\|\s*(.*?)\s*\|\s*$", line)
        if m and m.group(1) != "Table":
            rows[m.group(1)] = m.group(2)
    return rows


def _check_defaults_written(metadata: MetaData, text: str | None) -> list[str]:
    rows = default_rows(text)
    out = []
    names = list(rows)
    if names != sorted(names):
        out.append("schema.md §9: the tables are not sorted by name")
    for t in metadata.sorted_tables:
        if t.name in INFRA or "sortings" not in t.info:
            continue
        said = sortings.describe(t.info["sortings"].get(sortings.DEFAULT, sortings.Sorting(())))
        if t.name not in rows:
            out.append(f"{t.name} has no row in schema.md §9")
        elif rows[t.name] != said:
            out.append(f"{t.name}: its default is {said} but schema.md §9 says {rows[t.name]}")
    for name in rows:
        if name not in metadata.tables:
            out.append(f"schema.md §9 names {name}, which is not a table")
    return out


def _keys(t: Table) -> list[set[str]]:
    """The column sets a row is known by: its primary key, and each set declared unique for
    every row, deleted ones too (a unique index of live rows alone ties among deleted ones)."""
    out = [{c.name for c in t.primary_key.columns}]
    for c in t.constraints:
        if type(c).__name__ == "UniqueConstraint":
            out.append({x.name for x in c.columns})
    for ix in t.indexes:
        if ix.unique and ix.dialect_options["sqlite"]["where"] is None:
            out.append({x.name for x in ix.columns})
    out += [{c.name} for c in t.columns if c.unique]
    return out


def check_sortings(t: Table) -> list[str]:
    """schema.md §9: a table declares its sortings, a `default` among them; each names its own
    columns and ends on a key, so rows alike in all else still come back one way; a key to
    another table sorts only in a grouping, which says why (or as the key it ends on)."""
    declared = t.info.get("sortings")
    if declared is None:
        return [f"{t.name}: declare its sortings (schema.md §9)"]
    out = []
    if sortings.DEFAULT not in declared:
        out.append(f"{t.name}: its sortings have no {sortings.DEFAULT!r} (schema.md §9)")
    keys = _keys(t)
    fks = {f.parent.name for f in t.foreign_keys}
    for name, sorting in declared.items():
        cols = list(sorting.columns)
        if unknown := [c for c in cols if c not in t.c]:
            out.append(f"{t.name} sorting {name!r}: no column {unknown[0]}")
            continue
        ending = next(
            (len(k) for k in sorted(keys, key=len) if set(cols[len(cols) - len(k) :]) == k), 0
        )
        if not ending:
            out.append(f"{t.name} sorting {name!r} does not end on a key (schema.md §9)")
        grouped = [c for c in cols[: len(cols) - ending] if c in fks]
        if sorting.grouping is None and grouped:
            out.append(
                f"{t.name} sorting {name!r} sorts by {grouped[0]}, a key to another table: "
                "declare it a grouping, with why (schema.md §9)"
            )
        if sorting.grouping is not None and not (grouped and sorting.grouping.strip()):
            out.append(f"{t.name} sorting {name!r}: a grouping gathers by a key, and says why")
    return out


def _check_names(t: Table) -> list[str]:
    return _name_problems(t.name, [c.name for c in t.c], bool(t.info.get("pairs")))


def _name_problems(table: str, columns: list[str], pairs: bool = False) -> list[str]:
    """§1's names, of a table and its columns, in any of the three databases (§10)."""
    out = []
    if not re.match(r"^[A-Z][A-Za-z]*$", table) and table not in INFRA:
        out.append(f"table {table}: names are capitalized words")
    if re.search(r"[A-Z]{3}", table):
        out.append(f"table {table}: write acronyms as words")
    if pairs and not table.endswith("s"):
        out.append(f"table {table}: a many-to-many table's name is plural")
    if not pairs and table.endswith("s") and not table.endswith("ss"):
        out.append(f"table {table}: names are singular")
    for name in columns:
        if not CAMEL.match(name):
            out.append(f"{table}.{name}: field names are camelCase")
        elif re.search(r"[A-Z]{3}", name):
            out.append(f"{table}.{name}: write acronyms as words")
    return out


def _check_counters(t: Table) -> list[str]:
    """Each field governed by a counter of its own table or by none; a counter by none (§2)."""
    out = []
    for c in t.c:
        if "versioned" not in c.info:
            continue
        named = c.info["versioned"]
        if c.name.startswith(COUNTER):
            out.append(f"{t.name}.{c.name}: a counter is never itself governed (schema.md §2)")
        elif named is not None and not (named.startswith(COUNTER) and named in t.c):
            out.append(
                f"{t.name}.{c.name}: versioned names {named}, not a counter of {t.name} "
                "(schema.md §2)"
            )
    return out


def _check_seen(t: Table) -> list[str]:
    """How it is seen (schema.md §7): declared, and a child's key a NOT NULL key to a table
    with a view."""
    how = t.info.get("seen")
    if not isinstance(how, Seen):
        return [f"{t.name}: say how it is seen (schema.md §7)"]
    if t.info.get("pairs") and how.how != "relation":
        return [f"{t.name}: a many-to-many table is a relation"]
    if how.how == "child":
        fk = [f for f in t.foreign_keys if f.parent.name == how.key]
        if not fk or t.c[how.key].nullable:
            return [f"{t.name}.{how.key}: a child's key is a NOT NULL foreign key"]
        if not access_views.has_view(fk[0].column.table):
            return [f"{t.name}.{how.key}: its parent has no access view"]
    if how.how == "share":
        fk = [f for f in t.foreign_keys if f.parent.name == how.key]
        if not fk or t.c[how.key].nullable or not access_views.has_view(fk[0].column.table):
            return [f"{t.name}.{how.key}: a share's item is a NOT NULL key to a shared table"]
    if how.how == "per-user" and how.key not in t.c:
        return [f"{t.name}: no column {how.key} for its user"]
    if how.how == "rule" and t.name not in access_views.WRITTEN:
        return [f"{t.name}: its access view is not written"]
    return []


def _has_id_check(t: Table, prefix: str | None) -> bool:
    want = f"id GLOB '{prefix}_*' AND length(id) = {len(prefix or '') + 27}"
    return any(
        getattr(c, "sqltext", None) is not None and str(c.sqltext) == want for c in t.constraints
    )


def _check_soft_delete(t: Table) -> list[str]:
    if t.info.get("softDelete") is False:
        reason = t.info.get("exception", "")
        return [] if "§4.4" in reason else [f"{t.name}: an exception must cite schema.md §4.4"]
    if t.info.get("softDelete") is not True:
        return [f"{t.name}: say whether it soft-deletes"]
    out = []
    missing = SOFT_FIELDS - set(t.c.keys())
    if missing:
        out.append(f"{t.name} lacks {sorted(missing)}")
    else:
        computed = t.c.deleted.computed
        if computed is None or str(computed.sqltext) != DELETED or computed.persisted:
            out.append(f"{t.name}.deleted is not generated from deletedAt")
        texts = {str(getattr(c, "sqltext", "")) for c in t.constraints}
        if DELETED_BY not in texts:
            out.append(f"{t.name} lacks the soft-delete CHECK")
    return out


# A column whose name says it holds words (schema.md §11).
WORDS_IN = "Error|Message|Reason|Refusal|Resolution|Why|Problem|Text|Words|Reply|Failure"
WORDY = re.compile(f"^(?:{WORDS_IN.lower()})$|[a-z0-9](?:{WORDS_IN})$")
MESSAGES = "## 11. Stored messages"


def not_said(text: str | None = None) -> set[tuple[str, str]]:
    """The columns schema.md §11 lists as named for words yet holding none of MoolaKata's."""
    text = text if text is not None else SCHEMA_MD.read_text()
    section = text.split(MESSAGES, 1)[1].split("\n## ", 1)[0] if MESSAGES in text else ""
    return set(re.findall(r"^\|\s*`([A-Z][A-Za-z]*)\.([a-z][A-Za-z]*)`\s*\|", section, re.M))


def _check_messages(t: Table, exempt: set[tuple[str, str]]) -> list[str]:
    """schema.md §11: words kept beside their code and values, as `said` declares the three,
    or `said_by` the words of a code and values the row has as columns of its own; any other
    column named for words is one §11 lists."""
    out = []
    # Declared by `said`, or the three by their names however declared.
    names = {c.info[SAID] for c in t.columns if SAID in c.info} | {
        c.name.removesuffix("Code")
        for c in t.columns
        if c.name.endswith("Code")
        and {f"{c.name[:-4]}Values", f"{c.name[:-4]}Text"} <= set(t.c.keys())
    }  # fmt: skip
    found = []
    for n in sorted(names):
        code, values, words = (t.c.get(f"{n}{part}") for part in ("Code", "Values", "Text"))
        if any(c is None for c in (code, values, words)):
            out.append(f"{t.name}.{n}: a stored message is {n}Code, {n}Values and {n}Text")
            continue
        found.append((code, values, words))
    for words in (c for c in t.columns if SAID_BY in c.info):
        code, values = (t.c.get(name) for name in words.info[SAID_BY])
        if code is None or values is None:
            out.append(
                f"{t.name}.{words.name}: its code and values are {words.info[SAID_BY]}, "
                "columns of its table"
            )
            continue
        found.append((code, values, words))
    # A column declared part of a message is named once, above, when the message is amiss.
    parts = {c.name for c in t.columns if {SAID, SAID_BY} & c.info.keys()}
    for code, values, words in found:
        parts |= {code.name, values.name, words.name}
        if values.nullable or str(getattr(values.server_default, "arg", "")) != "'{}'":
            out.append(f"{t.name}.{values.name}: NOT NULL, '{{}}' by default")
        elif code.nullable != words.nullable:
            out.append(f"{t.name}.{words.name}: set exactly when {code.name} is")
    for c in t.columns:
        if c.name in parts or (t.name, c.name) in exempt or not WORDY.search(c.name):
            continue
        out.append(f"{t.name}.{c.name} holds words: its code, values and words (schema.md §11)")
    return out


# The columns naming who did something whose names don't end in `ById` (schema.md §2).
WHO_NAMED = {("Activity", "actorId"), ("Person", "ownerId")}


def _check_who(t: Table) -> list[str]:
    """schema.md §2: a column naming who did something (a key to a user ending in `ById`, and
    those named above) is never empty: NOT NULL, or, for an event's, set exactly when its time
    is, by the CHECK `done_by` makes."""
    out = []
    texts = {str(getattr(c, "sqltext", "")) for c in t.constraints}
    for c in t.columns:
        to_user = any(fk.column.table.name == "User" for fk in c.foreign_keys)
        if not to_user or not (c.name.endswith("ById") or (t.name, c.name) in WHO_NAMED):
            continue
        at = c.name.removesuffix("ById") + "At"
        if c.nullable and f'("{at}" IS NULL) = ("{c.name}" IS NULL)' not in texts:
            out.append(f"{t.name}.{c.name} names who did something: NOT NULL, or set with {at}")
    return out


def check_database(connection, metadata: MetaData) -> list[str]:
    """Every soft-deleting table has its Effective view, matching its cascading keys, and every
    table with an access view has it as generated now, with its seven columns (§7)."""
    problems = []
    have = {
        name: sql
        for name, sql in connection.exec_driver_sql(
            "SELECT name, sql FROM sqlite_master WHERE type = 'view'"
        ).fetchall()
    }
    for t in views.soft_tables(metadata):
        name = views.view_name(t.name)
        if name not in have:
            problems.append(f"view {name} is missing")
        elif have[name].strip() != views.view_sql(t).strip():
            problems.append(f"view {name} does not match {t.name}'s cascading keys")
    made = access_views.all_sql(metadata)
    for name, sql in made.items():
        if name not in have:
            problems.append(f"view {name} is missing")
        elif have[name].strip() != sql.strip():
            problems.append(f"view {name} is not as generated now")
        elif name.endswith(access_views.SUFFIX):
            cols = [r[1] for r in connection.exec_driver_sql(f'PRAGMA table_info("{name}")')]
            if cols != ["targetId", "userId", *access_views.COLUMNS]:
                problems.append(f"view {name} has columns {cols}")
    for t in metadata.sorted_tables:
        sql = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (t.name,)
        ).scalar()
        if sql is None:
            problems.append(f"table {t.name} is missing from the database")
        else:
            if "id" in t.c and "WITHOUT ROWID" not in sql.upper():
                problems.append(f"table {t.name} is not WITHOUT ROWID in the database")
            for c in t.constraints:
                check = getattr(c, "sqltext", None)
                if check is not None and str(check) not in sql:
                    problems.append(f"table {t.name} lacks CHECK ({check}) in the database")
    return problems
