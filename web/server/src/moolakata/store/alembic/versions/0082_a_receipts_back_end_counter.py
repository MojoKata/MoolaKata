"""A receipt's back-end counter (docs/schema.md §2, requirements S9.8.4): `Receipt.versionBackEnd`
counts the writes of the fields only the reader writes, its reading, so a reading never makes a
person's draft of the receipt stale. Each receipt starts at 1.

Revision: 0082
Follows: 0081
"""

from alembic import op

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None

AFTER = "\tversion INTEGER DEFAULT 1 NOT NULL, \n"
COLUMN = '\t"versionBackEnd" INTEGER DEFAULT 1 NOT NULL, \n'


def upgrade() -> None:
    """The table made again with the counter after its version, its rows and indexes kept."""
    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'Receipt'"
    ).scalar_one()
    if sql.count(AFTER) != 1:
        raise RuntimeError("Receipt: unexpected declarations")
    stored = [
        r[1] for r in conn.exec_driver_sql('PRAGMA table_xinfo("Receipt")').fetchall() if r[6] == 0
    ]
    indexes = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'Receipt' "
        "AND sql IS NOT NULL"
    ).fetchall()
    head = 'CREATE TABLE "Receipt" ('
    new = sql.replace(AFTER, AFTER + COLUMN)
    conn.exec_driver_sql('CREATE TABLE "_new_Receipt" (' + new[len(head) :])
    listed = ", ".join(f'"{c}"' for c in stored)
    # The names come from sqlite_master, not from input.
    conn.exec_driver_sql(
        f'INSERT INTO "_new_Receipt" ({listed}) SELECT {listed} FROM "Receipt"'  # noqa: S608
    )
    conn.exec_driver_sql('DROP TABLE "Receipt"')
    conn.exec_driver_sql('ALTER TABLE "_new_Receipt" RENAME TO "Receipt"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
