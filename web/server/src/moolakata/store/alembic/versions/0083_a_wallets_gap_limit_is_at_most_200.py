"""A wallet key's gap limit is from 1 to 200 (requirements S1.6.1.2), in the table as in the
form: `WalletKey`'s check said 1 to 1000. The form never took more than 200.

Revision: 0083
Follows: 0082
"""

from alembic import op

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None

WAS = '"gapLimit" BETWEEN 1 AND 1000'
NOW = '"gapLimit" BETWEEN 1 AND 200'


def upgrade() -> None:
    """The table made again with the narrower check, its rows and indexes kept."""
    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'WalletKey'"
    ).scalar_one()
    if sql.count(WAS) != 1:
        raise RuntimeError("WalletKey: unexpected declarations")
    stored = [
        r[1]
        for r in conn.exec_driver_sql('PRAGMA table_xinfo("WalletKey")').fetchall()
        if r[6] == 0
    ]
    indexes = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'WalletKey' "
        "AND sql IS NOT NULL"
    ).fetchall()
    head = 'CREATE TABLE "WalletKey" ('
    new = sql.replace(WAS, NOW)
    conn.exec_driver_sql('CREATE TABLE "_new_WalletKey" (' + new[len(head) :])
    listed = ", ".join(f'"{c}"' for c in stored)
    # The names come from sqlite_master, not from input.
    conn.exec_driver_sql(
        f'INSERT INTO "_new_WalletKey" ({listed}) SELECT {listed} FROM "WalletKey"'  # noqa: S608
    )
    conn.exec_driver_sql('DROP TABLE "WalletKey"')
    conn.exec_driver_sql('ALTER TABLE "_new_WalletKey" RENAME TO "WalletKey"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
