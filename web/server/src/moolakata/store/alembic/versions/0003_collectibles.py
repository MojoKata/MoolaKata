"""The physical-asset account type of a collector's items is `collectibles` (S1.1): the Account
table is rebuilt with it in its type's CHECK, and an account of the type as 0001 named it
(`collectables`) is copied with the new one.

SQLite can't change a CHECK in place, so the table is rebuilt as 0002 rebuilds one: the new
table made from the old one's SQL, the rows copied, the old table dropped, the new one renamed,
its indexes made again. Migrations run with foreign keys off and the Effective views dropped
(store/migrate.py).

Revision: 0003
Follows: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

OLD, NEW = "collectables", "collectibles"


def upgrade() -> None:
    conn = op.get_bind()
    (sql,) = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'Account'"
    ).one()
    head = 'CREATE TABLE "Account" ('
    if sql.count(f"'{OLD}'") != 1 or not sql.startswith(head):
        raise RuntimeError("Account: an unexpected type CHECK")
    indexes = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'Account' "
        "AND sql IS NOT NULL"
    ).fetchall()
    columns = [
        r[1]
        for r in conn.exec_driver_sql('PRAGMA table_xinfo("Account")').fetchall()
        if r[6] == 0  # stored columns only: a generated one is made, not copied
    ]
    conn.exec_driver_sql(
        'CREATE TABLE "_new_Account" (' + sql[len(head) :].replace(f"'{OLD}'", f"'{NEW}'")
    )
    listed = ", ".join(f'"{c}"' for c in columns)
    taken = ", ".join(
        f"CASE WHEN type = '{OLD}' THEN '{NEW}' ELSE type END" if c == "type" else f'"{c}"'
        for c in columns
    )
    # The names come from sqlite_master and this revision, not from input.
    conn.exec_driver_sql(f'INSERT INTO "_new_Account" ({listed}) SELECT {taken} FROM "Account"')  # noqa: S608
    conn.exec_driver_sql('DROP TABLE "Account"')
    conn.exec_driver_sql('ALTER TABLE "_new_Account" RENAME TO "Account"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
