"""A split's parts in the order they were added (requirements S2.6, docs/schema.md §9):
`Split.position`, where a part stands among its transaction's. The parts made before are
numbered in the order they were made, by their time and then their id, from 0.

SQLite adds a NOT NULL column only with a default, so the table is made again with the column
after `deductible`, its rows copied with their numbers, and its indexes made again. Migrations
run with foreign keys off and the views dropped (store/migrate.py).

Revision: 0088
Follows: 0087
"""

from alembic import op

revision = "0088"
down_revision = "0087"
branch_labels = None
depends_on = None

AFTER = "\tdeductible BOOLEAN, \n"
COLUMN = "\tposition INTEGER NOT NULL, \n"


def upgrade() -> None:
    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'Split'"
    ).scalar_one()
    if sql.count(AFTER) != 1:
        raise RuntimeError("Split: unexpected declarations")
    stored = [
        r[1] for r in conn.exec_driver_sql('PRAGMA table_xinfo("Split")').fetchall() if r[6] == 0
    ]
    indexes = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'Split' "
        "AND sql IS NOT NULL"
    ).fetchall()
    head = 'CREATE TABLE "Split" ('
    conn.exec_driver_sql(
        'CREATE TABLE "_new_Split" (' + sql.replace(AFTER, AFTER + COLUMN)[len(head) :]
    )
    listed = ", ".join(f'"{c}"' for c in stored)
    # The names come from sqlite_master, not from input.
    conn.exec_driver_sql(
        f'INSERT INTO "_new_Split" ({listed}, position) SELECT {listed}, '  # noqa: S608
        'ROW_NUMBER() OVER (PARTITION BY "transactionId" ORDER BY "createdAt", id) - 1 '
        'FROM "Split"'
    )
    conn.exec_driver_sql('DROP TABLE "Split"')
    conn.exec_driver_sql('ALTER TABLE "_new_Split" RENAME TO "Split"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
