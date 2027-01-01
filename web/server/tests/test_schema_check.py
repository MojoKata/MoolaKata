"""The schema checks of docs/schema.md §5 (store/schema_check.py): each break a table declaration,
schema.md's tables or a migrated database can have is named, in its words."""

import pytest
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    ForeignKey,
    MetaData,
    Table,
    Text,
    text,
)

from moolakata.store import access_views, schema_check, views
from moolakata.store.tables import metadata
from moolakata.store.tables._base import DELETED, DELETED_BY, SAID, Seen, said, said_by

SERVER = {"softDelete": False, "exception": "§4.4", "seen": Seen.server()}


def _prefixes(*rows: str) -> str:
    """schema.md §3 with these rows, each a table's."""
    used = "\n".join(f"| {r} |" for r in rows)
    return f"## 3. Prefixes\n\n| Prefix | Table |\n|---|---|\n{used}\n\n## 4. Soft deletes\n"


def _problems(md: MetaData, text: str = _prefixes()) -> list[str]:
    """What the checks find, but for the sortings (§9), whose checks have tests of their own:
    the tables here declare none."""
    return [p for p in schema_check.check_metadata(md, text) if "sorting" not in p]


def _soft(name: str, md: MetaData, *columns, **info) -> Table:
    """A soft-deleting table with its fields and CHECK, seen as the server's own."""
    return Table(
        name,
        md,
        *columns,
        Column("deleted", Boolean, Computed(DELETED)),
        Column("deletedAt", Text),
        Column("deletedById", Text),
        CheckConstraint(DELETED_BY),
        info={"softDelete": True, "seen": Seen.server(), **info},
    )


def test_schema_md_s_prefix_table_is_sorted_and_each_prefix_listed_once():
    """§5.2: §3 sorted by prefix, no prefix twice, and every row a table's."""
    text = _prefixes("Zeta | Zeta", "Alpha | Alpha", "Alpha | Ant")
    assert _problems(MetaData(), text) == [
        "schema.md §3: the prefixes are not sorted by prefix",
        "schema.md §3: prefix Alpha is listed twice",
        "schema.md §3 names Zeta, which is not a table",
        "schema.md §3 names Alpha, which is not a table",
        "schema.md §3 names Ant, which is not a table",
    ]


def test_a_tables_prefix_is_the_one_its_row_gives():
    """§5.2: a table with an id has its row in §3, with its own prefix."""
    md = MetaData()
    for name in ("Thing", "Spare"):
        Table(name, md, Column("id", Text, primary_key=True), sqlite_with_rowid=False,
              info={**SERVER, "prefix": "Thng"})  # fmt: skip
    found = _problems(md, _prefixes("Thg | Thing"))
    assert "Thing: prefix Thng but schema.md §3 says Thg" in found
    assert "Spare has no row in schema.md §3" in found
    assert "Thing lacks the CHECK on its id's form" in found


def test_a_row_is_a_tables_wherever_it_sits_in_s3_and_nothing_past_s3_is_read():
    """§3 is one table of prefixes, each a table's: no heading in it sets rows apart, and a
    table further on (§6's rulings) holds no prefix rows."""
    md = MetaData()
    Table("Spare", md, Column("id", Text, primary_key=True), sqlite_with_rowid=False,
          info={**SERVER, "prefix": "Spare"})  # fmt: skip
    text = _prefixes("Spare | Spare").replace("| Prefix", "### Reserved\n\n| Prefix")
    found = _problems(md, text + "\n| Zzz | Zzz |\n")
    assert [p for p in found if "§3" in p] == []


@pytest.mark.parametrize(
    ("name", "column", "pairs", "said"),
    [
        ("thing_x", "id", False, "table thing_x: names are capitalized words"),
        ("HTMLPage", "id", False, "table HTMLPage: write acronyms as words"),
        ("ThingTag", "id", True, "table ThingTag: a many-to-many table's name is plural"),
        ("Things", "id", False, "table Things: names are singular"),
        ("Thing", "Bad_Name", False, "Thing.Bad_Name: field names are camelCase"),
        ("Thing", "theHTMLText", False, "Thing.theHTMLText: write acronyms as words"),
    ],
)
def test_each_naming_rule_is_named_when_broken(name, column, pairs, said):
    """§5.1: tables are singular capitalized words (many-to-many ones plural), fields
    camelCase, acronyms written as words."""
    md = MetaData()
    seen = Seen.relation() if pairs else Seen.server()
    Table(name, md, Column(column, Text), info={**SERVER, "seen": seen, "pairs": pairs})
    assert said in _problems(md)


def test_a_class_name_ending_ss_is_singular():
    md = MetaData()
    Table("Class", md, Column("name", Text), info=SERVER)
    assert _problems(md) == []


@pytest.mark.parametrize(
    ("build", "said"),
    [
        (
            lambda md: Table("Things", md, Column("a", Text), info={**SERVER, "pairs": True,
                                                                  "seen": Seen.server()}),
            "Things: a many-to-many table is a relation",
        ),
        (
            lambda md: Table("Part", md, Column("thingId", Text),
                             info={**SERVER, "seen": Seen.child("thingId")}),
            "Part.thingId: a child's key is a NOT NULL foreign key",
        ),
        (
            lambda md: (
                Table("Thing", md, Column("id", Text, primary_key=True), info=SERVER),
                Table("Part", md, Column("thingId", Text, ForeignKey("Thing.id"), nullable=False),
                      info={**SERVER, "seen": Seen.child("thingId")}),
            ),
            "Part.thingId: its parent has no access view",
        ),
        (
            lambda md: Table("ThingShare", md, Column("targetId", Text),
                             info={**SERVER, "seen": Seen.shares("thing")}),
            "ThingShare.targetId: a share's item is a NOT NULL key to a shared table",
        ),
        (
            lambda md: Table("Note", md, Column("text", Text),
                             info={**SERVER, "seen": Seen.per_user("userId")}),
            "Note: no column userId for its user",
        ),
        (
            lambda md: Table("Note", md, Column("text", Text),
                             info={**SERVER, "seen": Seen.rule()}),
            "Note: its access view is not written",
        ),
    ],
)  # fmt: skip
def test_how_a_table_is_seen_holds_together(build, said):
    """§5.5: a relation for a many-to-many table; a child's or a share's key a NOT NULL key to
    a table with an access view; a per-user table's user column there; a rule's view
    written."""
    md = MetaData()
    build(md)
    assert said in _problems(md)


def test_a_tables_soft_delete_is_declared_and_whole():
    """§5.4: a table says whether it soft-deletes; an exception cites §4.4; a soft-deleting
    one has `deleted` generated, virtual, from `deletedAt` and the CHECK on who deleted it."""
    md = MetaData()
    Table("Plain", md, Column("a", Text), info={"seen": Seen.server()})
    Table("Gone", md, Column("a", Text), info={"softDelete": False, "seen": Seen.server()})
    Table("Typed", md, Column("deleted", Boolean), Column("deletedAt", Text),
          Column("deletedById", Text), CheckConstraint(DELETED_BY),
          info={"softDelete": True, "seen": Seen.server()})  # fmt: skip
    Table("Stored", md, Column("deleted", Boolean, Computed(DELETED, persisted=True)),
          Column("deletedAt", Text), Column("deletedById", Text), CheckConstraint(DELETED_BY),
          info={"softDelete": True, "seen": Seen.server()})  # fmt: skip
    _soft("Whole", md)
    Table("Unchecked", md, Column("deleted", Boolean, Computed(DELETED)),
          Column("deletedAt", Text), Column("deletedById", Text),
          info={"softDelete": True, "seen": Seen.server()})  # fmt: skip
    assert set(_problems(md)) == {
        "Plain: say whether it soft-deletes",
        "Gone: an exception must cite schema.md §4.4",
        "Typed.deleted is not generated from deletedAt",
        "Stored.deleted is not generated from deletedAt",
        "Unchecked lacks the soft-delete CHECK",
    }


def _with(db, *sql: str) -> list[str]:
    """What the checks find in the migrated database once `sql` has run, in a transaction left
    undone."""
    with db.engine.connect() as conn:
        raw = conn.connection.dbapi_connection
        raw.execute("PRAGMA foreign_keys = OFF")
        conn.exec_driver_sql("SAVEPOINT broken")
        try:
            for statement in sql:
                conn.exec_driver_sql(statement)
            return schema_check.check_database(conn, metadata)
        finally:
            conn.exec_driver_sql("ROLLBACK TO broken")
            conn.rollback()
            raw.execute("PRAGMA foreign_keys = ON")


def test_a_view_missing_or_changed_is_named(db, monkeypatch):
    """§5.4, §5.5: every Effective and access view there, as generated now, an access view
    with its seven columns. The declarations are made to want what the database lacks, so no
    view another reads is touched."""
    real_tables, real_sql, real_made = views.soft_tables, views.view_sql, access_views.all_sql
    ghost = Table("Ghost", MetaData(), Column("id", Text))
    monkeypatch.setattr(views, "soft_tables", lambda md: [*real_tables(md), ghost])
    monkeypatch.setattr(
        views, "view_sql", lambda t: "SELECT 1" if t.name == "Account" else real_sql(t)
    )
    odd = 'CREATE VIEW "OddAccess" AS SELECT 1 AS "targetId", 2 AS "userId"'
    made = real_made(metadata)
    leaf = next(n for n in made if n.endswith(access_views.SUFFIX))
    monkeypatch.setattr(
        access_views,
        "all_sql",
        lambda md: {**made, "NoneAccess": "x", leaf: "CREATE VIEW x AS SELECT 2", "OddAccess": odd},
    )
    assert _with(db, odd) == [
        "view AccountEffective does not match Account's cascading keys",
        "view GhostEffective is missing",
        f"view {leaf} is not as generated now",
        "view NoneAccess is missing",
        "view OddAccess has columns ['targetId', 'userId']",
    ]


def test_a_table_missing_or_unlike_its_declaration_is_named(db):
    """§5.3: every table there, WITHOUT ROWID with an id, with each CHECK it declares."""
    assert _with(db, 'ALTER TABLE "TaskRun" RENAME TO "Gone"') == [
        "table TaskRun is missing from the database"
    ]
    rebuilt = (
        'CREATE TABLE "Setting" (id TEXT PRIMARY KEY, key TEXT, value TEXT, "updatedById" TEXT, '
        'version INTEGER, "createdAt" TEXT, "updatedAt" TEXT, deleted BOOLEAN, '
        '"deletedAt" TEXT, "deletedById" TEXT)'
    )
    found = _with(db, 'ALTER TABLE "Setting" RENAME TO "Old"', rebuilt)
    assert "table Setting is not WITHOUT ROWID in the database" in found
    assert any(p.startswith("table Setting lacks CHECK (") for p in found)


def test_a_field_is_governed_by_a_counter_of_its_own_table_or_by_none():
    """§2: a field's `versioned` names a counter of its own table (a column named with the
    `version` prefix) or none; a counter is never itself governed."""
    from sqlalchemy import Integer

    md = MetaData()
    Table(
        "Thing",
        md,
        Column("version", Integer, nullable=False),
        Column("versionBackEnd", Integer, nullable=False, info={"versioned": "version"}),
        Column("read", Text, info={"versioned": "versionBackEnd"}),
        Column("seen", Text, info={"versioned": None}),
        Column("lost", Text, info={"versioned": "versionLost"}),
        Column("odd", Text, info={"versioned": "read"}),
        info=SERVER,
    )
    Table("Pair", md, Column("note", Text, info={"versioned": "version"}), info=SERVER)
    found = [p for p in _problems(md) if "(schema.md §2)" in p]
    assert found == [
        "Pair.note: versioned names version, not a counter of Pair (schema.md §2)",
        "Thing.versionBackEnd: a counter is never itself governed (schema.md §2)",
        "Thing.lost: versioned names versionLost, not a counter of Thing (schema.md §2)",
        "Thing.odd: versioned names read, not a counter of Thing (schema.md §2)",
    ]


def test_s3s_rows_run_from_its_heading_to_the_next_whatever_they_name():
    """§3's rows are every row from its heading to the next heading: text in it that repeats
    the heading's words cuts nothing, nothing before or past it is read, and a row is a
    table's whatever the table is called."""
    text = (
        "## 2. Primary keys\n\n| Ab | Before |\n\n"
        "## 3. Prefixes\n\n| Prefix | Table |\n|---|---|\n| Aa | Alpha |\n"
        "A note on ## 3. Prefixes: rows stay sorted.\n| Bb | Prefix |\n\n"
        "## 4. Soft deletes\n\n| Cc | Gamma |\n\n## 5. Checks\n\n| Dd | Delta |\n"
    )
    assert schema_check.prefix_rows(text) == [
        schema_check.PrefixRow("Aa", "Alpha"),
        schema_check.PrefixRow("Bb", "Prefix"),
    ]


def test_the_counted_tables_are_the_first_sentence_of_s2s_counted_item():
    """§2: the counted tables are those named in its **Counted** item's first sentence, read
    from the text given: the sentence ends at its first full stop, at the item's end or at
    the section's end, and the heading's or the item's words repeated elsewhere cut nothing."""
    repeated = (
        "## 2. Primary keys\n\n  - **Locked** are the rest; see ## 2. Primary keys\n"
        "  - **Counted** are `Alpha` and, also **Counted**, `Beta`. Never `Gamma`.\n"
        "  - **Kept** are `Delta`.\n\n## 3. Prefixes\n\nAs ## 2. Primary keys says, `Zeta`.\n"
    )
    assert schema_check.counted_tables(repeated) == {"Alpha", "Beta"}
    last_in_section = (
        "## 2. Primary keys\n\n  - **Counted** are `Alpha`, `Beta`\n\n"
        "## Appendix\n\n`Zeta`\n\n## Index\n\n`Eta`\n"
    )
    assert schema_check.counted_tables(last_in_section) == {"Alpha", "Beta"}
    item_without_a_stop = (
        "## 2. Primary keys\n\n  - **Counted** are `Alpha`\n  - **Kept** are `Delta`\n"
        "  - **Last** is `Eta`\n"
    )
    assert schema_check.counted_tables(item_without_a_stop) == {"Alpha"}


def test_a_childs_or_a_shares_key_is_judged_by_that_key_alone():
    """§5.5: a child's key and a share's item are each a NOT NULL foreign key to a table with
    an access view; a key that is any one of these passes, and one missing any is named."""
    md = MetaData()
    Table("Thing", md, Column("id", Text, primary_key=True),
          info={**SERVER, "seen": Seen.root("thing", "ThgSh")})  # fmt: skip
    Table("Plain", md, Column("id", Text, primary_key=True), info=SERVER)
    Table("Part", md, Column("thingId", Text, ForeignKey("Thing.id"), nullable=True),
          info={**SERVER, "seen": Seen.child("thingId")})  # fmt: skip
    Table("ThingShare", md, Column("targetId", Text, ForeignKey("Thing.id"), nullable=False),
          info={**SERVER, "seen": Seen.shares("thing")})  # fmt: skip
    Table("PlainShare", md, Column("targetId", Text, ForeignKey("Plain.id"), nullable=False),
          info={**SERVER, "seen": Seen.shares("plain")})  # fmt: skip
    Table("LooseShare", md, Column("targetId", Text, ForeignKey("Thing.id"), nullable=True),
          info={**SERVER, "seen": Seen.shares("thing")})  # fmt: skip
    share = "a share's item is a NOT NULL key to a shared table"
    assert {t.name: schema_check._check_seen(t) for t in md.sorted_tables} == {
        "Thing": [],
        "Plain": [],
        "Part": ["Part.thingId: a child's key is a NOT NULL foreign key"],
        "ThingShare": [],
        "PlainShare": [f"PlainShare.targetId: {share}"],
        "LooseShare": [f"LooseShare.targetId: {share}"],
    }


def _others(*rows: str) -> str:
    """schema.md §10 with these rows, each a database's file, its record tables and its
    counters."""
    used = "\n".join(f"   | {r} |" for r in rows)
    head = "   | Database | Record tables | Counters |"
    return f"{schema_check.OTHERS}\n\n3. **Their tables**:\n\n{head}\n{used}\n"


def test_s10s_tables_are_read_by_database_and_nothing_past_s10():
    text = _others("`vault.db` | `Alpha`, `Beta` | ", "`store.db` | `Gamma` | `Epsilon`") + (
        "\n## 11. Later\n\n| `later.db` | `Delta` | |\n"
    )
    assert schema_check.other_tables(text) == {
        "vault.db": {"Alpha", "Beta"},
        "store.db": {"Gamma", "Epsilon"},
    }
    assert schema_check.record_tables(text) == {"vault.db": {"Alpha", "Beta"},
                                                "store.db": {"Gamma"}}  # fmt: skip
    assert schema_check.other_tables(_prefixes()) == {}


def test_s3s_rows_may_name_the_vaults_and_the_stores_tables_but_none_of_the_servers():
    """§10: the vault's and the store's tables have their rows in §3 beside the server's, and a
    name is one table's across the three databases."""
    md = MetaData()
    Table("Spare", md, Column("id", Text, primary_key=True),
          CheckConstraint("id GLOB 'Spare_*' AND length(id) = 32"), sqlite_with_rowid=False,
          info={**SERVER, "prefix": "Spare"})  # fmt: skip
    text = _prefixes("Away | Away", "Spare | Spare", "Twice | Twice") + _others(
        "`vault.db` | `Away`, `Spare` | `Twice`", "`store.db` | | `Twice`"
    )
    found = [p for p in _problems(md, text) if "§3" in p or "§10" in p]
    assert found == [
        "schema.md §10 names Spare, a table of the server's database",
        "schema.md §10 names Twice in more than one database",
    ]


def _db(*sql: str):
    import sqlite3

    db = sqlite3.connect(":memory:")
    for s in sql:
        db.execute(s)
    return db


ID = "id TEXT PRIMARY KEY CHECK (id GLOB '{}_*' AND length(id) = {})"


def test_a_vaults_or_a_stores_table_is_held_to_s1_s2_and_s3():
    """§5.7: as its service makes it, each table of the vault or the store has §1's names,
    §2's id in its form and WITHOUT ROWID, its row in §3, and is one of §10's for its
    database; §10's tables it lacks are named."""
    text = _prefixes("Good | Good", "Mine | Mine", "Other | Other", "Rowd | Rowed") + _others(
        "`vault.db` | | `Good`, `Gone`, `Mine`, `Rowed`, `Things`", "`store.db` | | `Other`"
    )
    db = _db(
        f"CREATE TABLE Good ({ID.format('Good', 31)}, connectionId TEXT UNIQUE) WITHOUT ROWID",
        f"CREATE TABLE Mine ({ID.format('Mien', 31)}, bad_name TEXT) WITHOUT ROWID",
        f"CREATE TABLE Rowed ({ID.format('Rowd', 31)})",
        "CREATE TABLE Things (n INTEGER PRIMARY KEY)",
        f"CREATE TABLE Other ({ID.format('Other', 32)}) WITHOUT ROWID",
    )
    assert schema_check.check_sqlite(db, "vault.db", text) == [
        "vault.db: Mine.bad_name: field names are camelCase",
        "vault.db: Mine lacks the CHECK on its id's form",
        "vault.db: Other is not among schema.md §10's tables",
        "vault.db: Rowed is not WITHOUT ROWID",
        "vault.db: table Things: names are singular",
        "vault.db: Things has no row in schema.md §3",
        "vault.db: Things has no id TEXT PRIMARY KEY (schema.md §2)",
        "vault.db: Things is not WITHOUT ROWID",
        "schema.md §10 names Gone, which vault.db lacks",
    ]
    good = _db(f"CREATE TABLE Other ({ID.format('Other', 32)}) WITHOUT ROWID")
    assert schema_check.check_sqlite(good, "store.db", text) == []


SOFT = "deletedAt TEXT, deleted INTEGER GENERATED ALWAYS AS (deletedAt IS NOT NULL) VIRTUAL"


def test_a_record_table_soft_deletes_and_a_counter_does_not():
    """§10, §4: a record table of the vault or the store has deletedAt, a time, and deleted
    generated from it, and each of its unique indexes leaves deleted rows out; a counter prunes
    its rows and has neither column."""
    text = _prefixes(
        "Kept | Kept", "Bare | Bare", "Uniq | Uniq", "Idx | Idx", "Tally | Tally", "Plain | Plain"
    ) + _others("`store.db` | `Kept`, `Bare`, `Uniq`, `Idx` | `Tally`, `Plain`")
    db = _db(
        f"CREATE TABLE Kept ({ID.format('Kept', 31)}, name TEXT, {SOFT}) WITHOUT ROWID",
        "CREATE UNIQUE INDEX KeptName ON Kept (name) WHERE NOT deleted",
        "CREATE UNIQUE INDEX KeptOne ON Kept ((0)) WHERE NOT deleted",
        f"CREATE TABLE Bare ({ID.format('Bare', 31)}, deletedAt REAL, deleted INTEGER)"
        " WITHOUT ROWID",
        f"CREATE TABLE Uniq ({ID.format('Uniq', 31)}, name TEXT UNIQUE, {SOFT}) WITHOUT ROWID",
        f"CREATE TABLE Idx ({ID.format('Idx', 30)}, name TEXT, {SOFT}) WITHOUT ROWID",
        "CREATE UNIQUE INDEX IdxName ON Idx (name)",
        "CREATE UNIQUE INDEX IdxOther ON Idx (name, id) WHERE name IS NOT NULL",
        f"CREATE TABLE Tally ({ID.format('Tally', 32)}, {SOFT}) WITHOUT ROWID",
        f"CREATE TABLE Plain ({ID.format('Plain', 32)}, at REAL) WITHOUT ROWID",
    )
    assert schema_check.check_sqlite(db, "store.db", text) == [
        "store.db: Bare has no deletedAt TEXT (schema.md §10, §4.1)",
        "store.db: Bare has no deleted generated from deletedAt (schema.md §4.1)",
        "store.db: Idx's unique index IdxName is not WHERE NOT deleted (§4.3)",
        "store.db: Idx's unique index IdxOther is not WHERE NOT deleted (§4.3)",
        "store.db: Tally is a counter (schema.md §10) and soft-deletes nothing",
        "store.db: Uniq has a UNIQUE column that counts deleted rows (schema.md §4.3)",
    ]


def _listed(*columns: str) -> str:
    """schema.md §3, empty, and §11's list of these columns, each with a reason."""
    rows = "\n".join(f"| `{c}` | a reason |" for c in columns)
    return _prefixes() + f"\n## 11. Stored messages\n\n| Column | Why |\n|---|---|\n{rows}\n"


def test_a_stored_message_is_its_code_its_values_and_its_words():
    """§5.8: `said` declares the three columns, or they are named so however declared; one
    missing, values that may be empty or have another default, or words not set exactly when
    the code is, is named."""
    md = MetaData()
    Table("Whole", md, *said("why"), *said("title", required=True), info=SERVER)
    Table("Named", md, Column("whyCode", Text), Column("whyText", Text),
          Column("whyValues", Text, nullable=False, server_default=text("'{}'")),
          info=SERVER)  # fmt: skip
    Table("Half", md, *said("why")[:2], info=SERVER)
    tag = {SAID: "why"}
    Table("Open", md, Column("whyCode", Text, info=tag), Column("whyValues", Text, info=tag),
          Column("whyText", Text, info=tag), info=SERVER)  # fmt: skip
    Table("Uneven", md, Column("whyCode", Text, nullable=False, info=tag),
          *said("why")[1:], info=SERVER)  # fmt: skip
    assert _problems(md) == [
        "Half.why: a stored message is whyCode, whyValues and whyText",
        "Open.whyValues: NOT NULL, '{}' by default",
        "Uneven.whyText: set exactly when whyCode is",
    ]


def test_a_stored_messages_words_may_take_its_code_and_values_from_columns_of_their_own():
    """§5.8: `said_by` declares words whose code and values are other columns of the row (an
    Activity entry's kind and detail); a column it names missing, values that may be empty or
    have another default, or words not set exactly when the code is, is named."""
    md = MetaData()
    values = Column("detail", Text, nullable=False, server_default=text("'{}'"))
    Table("Whole", md, Column("kind", Text, nullable=False), values,
          said_by("kind", "detail", required=True), info=SERVER)  # fmt: skip
    Table("Gone", md, Column("kind", Text), said_by("kind", "detail"), info=SERVER)
    Table("Open", md, Column("kind", Text), Column("detail", Text), said_by("kind", "detail"),
          info=SERVER)  # fmt: skip
    Table("Uneven", md, Column("kind", Text, nullable=False),
          Column("detail", Text, nullable=False, server_default=text("'{}'")),
          said_by("kind", "detail"), info=SERVER)  # fmt: skip
    assert _problems(md) == [
        "Gone.text: its code and values are ('kind', 'detail'), columns of its table",
        "Open.detail: NOT NULL, '{}' by default",
        "Uneven.text: set exactly when kind is",
    ]


@pytest.mark.parametrize(
    ("column", "wordy"),
    [("error", True), ("lastError", True), ("message", True), ("reason", True),
     ("refusal", True), ("peerRefusal", True), ("resolution", True), ("text", True),
     ("readErrorText", True), ("why", True), ("reply", True), ("lastFailure", True),
     ("ciphertext", False), ("errors", False), ("reasonable", False), ("note", False),
     ("context", False), ("textId", False)],
)  # fmt: skip
def test_a_column_named_for_words_is_a_stored_message_or_listed(column, wordy):
    """§11: a column whose name says it holds words is one of a message's three, or listed in
    §11 with why; one listed that holds no words, or no longer is, is named too."""
    md = MetaData()
    Table("Thing", md, Column(column, Text), info=SERVER)
    named = [f"Thing.{column} holds words: its code, values and words (schema.md §11)"]
    assert _problems(md) == (named if wordy else [])
    assert _problems(md, _listed(f"Thing.{column}")) == [], "listed, with why: held to nothing"


def test_s11_lists_only_columns_that_are_there_and_hold_no_stored_message():
    md = MetaData()
    Table("Thing", md, Column("error", Text), *said("why"), info=SERVER)
    assert _problems(md, _listed("Thing.error", "Thing.whyText", "Thing.gone", "Other.why")) == [
        "schema.md §11 lists Other.why, which holds no words",
        "schema.md §11 lists Thing.gone, which holds no words",
        "schema.md §11 lists Thing.whyText, which holds no words",
    ]
    assert schema_check.not_said(_prefixes()) == set(), "no §11: nothing listed"


def test_the_servers_listed_columns_are_s11s_own():
    """The real §11 names the columns it lists and nothing past its table."""
    assert schema_check.not_said() == {
        ("Courier", "lastFailure"),
        ("CourierCredential", "problem"),
        ("Document", "text"),
        ("Link", "peerRefusal"),
        ("QueuedEmail", "reply"),
        ("TaskRun", "error"),
    }
