"""A typed reinvestment's income row (requirements S2.4.8, S2.5): `Transaction.reinvestmentId`
names the reinvestment it came with, indexed. The reinvestments typed before have no income
row and keep standing on their own.

Revision: 0084
Follows: 0083
"""

from alembic import op

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None

# The table made again with the column and its key added, its rows and indexes kept.
EDITS = (
    ('\t"corporateActionId" TEXT, \n', '\t"corporateActionId" TEXT, \n\t"reinvestmentId" TEXT, \n'),
    (
        '\tCONSTRAINT "fk_Transaction_corporateActionId_CorporateAction" FOREIGN KEY'
        '("corporateActionId") REFERENCES "CorporateAction" (id)\n',
        '\tCONSTRAINT "fk_Transaction_corporateActionId_CorporateAction" FOREIGN KEY'
        '("corporateActionId") REFERENCES "CorporateAction" (id), \n\tCONSTRAINT '
        '"fk_Transaction_reinvestmentId_Transaction" FOREIGN KEY("reinvestmentId") '
        'REFERENCES "Transaction" (id)\n',
    ),
)
INDEX = 'CREATE INDEX "ix_Transaction_reinvestmentId" ON "Transaction" ("reinvestmentId")'


def upgrade() -> None:
    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'Transaction'"
    ).scalar_one()
    stored = [
        r[1]
        for r in conn.exec_driver_sql('PRAGMA table_xinfo("Transaction")').fetchall()
        if r[6] == 0
    ]
    indexes = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'Transaction' "
        "AND sql IS NOT NULL"
    ).fetchall()
    new = sql
    for old, replacement in EDITS:
        if new.count(old) != 1:
            raise RuntimeError("Transaction: unexpected declarations")
        new = new.replace(old, replacement)
    head = 'CREATE TABLE "Transaction" ('
    conn.exec_driver_sql('CREATE TABLE "_new_Transaction" (' + new[len(head) :])
    listed = ", ".join(f'"{c}"' for c in stored)
    # The names come from sqlite_master, not from input.
    conn.exec_driver_sql(
        f'INSERT INTO "_new_Transaction" ({listed}) SELECT {listed} FROM "Transaction"'  # noqa: S608
    )
    conn.exec_driver_sql('DROP TABLE "Transaction"')
    conn.exec_driver_sql('ALTER TABLE "_new_Transaction" RENAME TO "Transaction"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)
    conn.exec_driver_sql(INDEX)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
