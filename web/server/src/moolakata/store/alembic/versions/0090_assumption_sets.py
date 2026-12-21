"""Assumptions kept as named sets (requirements S6.3.2, #944): a set has its name and whether it
is its owner's default; a user may have several, each name their own, one of theirs the default.
A user's one set before this is their default, named *My assumptions*.

The two columns are added, then the table is rebuilt as 0089 rebuilt Connection, for its CHECK
on the name: the new table made from the old one's SQL, the rows copied, the old table dropped,
the new one renamed, its indexes made again, but for the one that kept a user to one set, which
gives way to a name of their own and one default. Migrations run with foreign keys off and the
views dropped (store/migrate.py).

Revision: 0090
Follows: 0089
"""

from alembic import op

revision = "0090"
down_revision = "0089"
branch_labels = None
depends_on = None

CHECK = "CONSTRAINT \"ck_AssumptionSet_name\" CHECK (trim(name) != '')"
OLD_INDEX = "ux_AssumptionSet_ownerId"
INDEXES = [
    'CREATE UNIQUE INDEX "ux_AssumptionSet_ownerId_name" ON "AssumptionSet" ("ownerId", name) '
    "WHERE NOT deleted",
    'CREATE UNIQUE INDEX "ux_AssumptionSet_default" ON "AssumptionSet" ("ownerId") '
    'WHERE "isDefault" AND NOT deleted',
]


def upgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql(
        "ALTER TABLE \"AssumptionSet\" ADD COLUMN name TEXT NOT NULL DEFAULT 'My assumptions'"
    )
    conn.exec_driver_sql(
        'ALTER TABLE "AssumptionSet" ADD COLUMN "isDefault" BOOLEAN NOT NULL DEFAULT 0'
    )
    # A user's one live set is their default.
    conn.exec_driver_sql('UPDATE "AssumptionSet" SET "isDefault" = 1 WHERE NOT deleted')
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'AssumptionSet'"
    ).scalar_one()
    indexes = conn.exec_driver_sql(
        "SELECT name, sql FROM sqlite_master WHERE type = 'index' "
        "AND tbl_name = 'AssumptionSet' AND sql IS NOT NULL"
    ).fetchall()
    stored = [
        r[1]
        for r in conn.exec_driver_sql('PRAGMA table_xinfo("AssumptionSet")').fetchall()
        if r[6] == 0  # stored, not generated
    ]
    head = 'CREATE TABLE "AssumptionSet" ('
    end = sql.rindex(")")
    if not sql.startswith(head) or "ck_AssumptionSet_name" in sql:
        raise RuntimeError("AssumptionSet: unexpected declarations")
    new = sql[:end] + f", \n\t{CHECK}" + sql[end:]
    conn.exec_driver_sql('CREATE TABLE "_new_AssumptionSet" (' + new[len(head) :])
    listed = ", ".join(f'"{c}"' for c in stored)
    # The names come from sqlite_master, not from input.
    copy = f'INSERT INTO "_new_AssumptionSet" ({listed}) SELECT {listed} FROM "AssumptionSet"'  # noqa: S608
    conn.exec_driver_sql(copy)
    conn.exec_driver_sql('DROP TABLE "AssumptionSet"')
    conn.exec_driver_sql('ALTER TABLE "_new_AssumptionSet" RENAME TO "AssumptionSet"')
    for name, index_sql in indexes:
        if name != OLD_INDEX:
            conn.exec_driver_sql(index_sql)
    for index_sql in INDEXES:
        conn.exec_driver_sql(index_sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
