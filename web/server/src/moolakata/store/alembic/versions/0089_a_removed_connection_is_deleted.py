"""A removed Connection is deleted with it (requirements S18.6.4, docs/schema.md §5): Remove and
an Unpair do both, so the table refuses a removed one left live, `ck_Connection_removed`. A row
removed and left live, which no save made, is first deleted by the System user (S10.1.10) at the
time it was removed, else its last change.

SQLite can't add a CHECK in place, so the table is rebuilt as 0087 rebuilt its tables: the new
table made from the old one's SQL, the rows copied, the old table dropped, the new one renamed,
its indexes made again. Migrations run with foreign keys off and the views dropped
(store/migrate.py).

Revision: 0089
Follows: 0088
"""

from alembic import op

revision = "0089"
down_revision = "0088"
branch_labels = None
depends_on = None

CHECK = 'CONSTRAINT "ck_Connection_removed" CHECK (state != \'removed\' OR "deletedAt" IS NOT NULL)'
# Deleted by the System user (`User_` and 26 zeros, 0086).
SETTLE = (
    'UPDATE "Connection" SET "deletedAt" = coalesce("removedAt", "updatedAt"), '
    "\"deletedById\" = 'User_00000000000000000000000000' "
    "WHERE state = 'removed' AND \"deletedAt\" IS NULL"
)


def upgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql(SETTLE)
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'Connection'"
    ).scalar_one()
    indexes = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'Connection' "
        "AND sql IS NOT NULL"
    ).fetchall()
    stored = [
        r[1]
        for r in conn.exec_driver_sql('PRAGMA table_xinfo("Connection")').fetchall()
        if r[6] == 0  # stored, not generated
    ]
    head = 'CREATE TABLE "Connection" ('
    end = sql.rindex("\n)")
    if not sql.startswith(head) or "ck_Connection_removed" in sql:
        raise RuntimeError("Connection: unexpected declarations")
    new = sql[:end] + f", \n\t{CHECK}" + sql[end:]
    conn.exec_driver_sql('CREATE TABLE "_new_Connection" (' + new[len(head) :])
    listed = ", ".join(f'"{c}"' for c in stored)
    # The names come from sqlite_master, not from input.
    copy = f'INSERT INTO "_new_Connection" ({listed}) SELECT {listed} FROM "Connection"'  # noqa: S608
    conn.exec_driver_sql(copy)
    conn.exec_driver_sql('DROP TABLE "Connection"')
    conn.exec_driver_sql('ALTER TABLE "_new_Connection" RENAME TO "Connection"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
