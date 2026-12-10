"""What a record can't be, the database refuses: shapes no save makes, refused by the table.

- `Budget.startMonth` is NOT NULL: every budget is made with its start month (S7.13.1).
- A projection is active exactly when it holds its baseline and the time it was set (S6.7).
- A link has its peer's address unless it is an invitation no server answered, waiting or
  ended; an invitation's code lives only while it waits; a waiting invitation is never removed
  (S11.1.1, S11.6).
- A lot is marked basis missing exactly when it has no cost (S2.2).
- A sale, and shares moved out, carry their lot method (S2.3).

SQLite can't change a column's NOT NULL or a CHECK in place, so each table is rebuilt as 0086
rebuilt them: the new table made from the old one's SQL, the rows copied, the old table dropped,
the new one renamed, its indexes made again. A row of a shape no save made is first set to
the nearest one a save makes. Migrations run with foreign keys off and the views dropped
(store/migrate.py).

Revision: 0087
Follows: 0086
"""

from alembic import op

revision = "0087"
down_revision = "0086"
branch_labels = None
depends_on = None

# Each table's column declarations made NOT NULL, and its CHECKs added: (name, condition).
NOT_NULL = {"Budget": ("startMonth",)}
CHECKS = {
    "Projection": (
        ("baseline", 'active = (baseline IS NOT NULL) AND active = ("baselineAt" IS NOT NULL)'),
    ),
    "Link": (
        ("address", "address IS NOT NULL OR (role = 'inviter' AND state IN ('invited', 'ended'))"),
        ("code", "\"codeHash\" IS NULL OR state = 'invited'"),
        ("invited_kept", "state != 'invited' OR \"deletedAt\" IS NULL"),
    ),
    "Lot": (("basis", '"basisMissing" = ("costBasis" IS NULL)'),),
    "Transaction": (
        ("sale_method", "\"lotMethod\" IS NOT NULL OR kind NOT IN ('sell', 'transfer-out')"),
    ),
}
# The rows of a shape no save made, set to the nearest one a save makes before the copy.
SETTLE = (
    # A budget's month: the month it was made in.
    'UPDATE "Budget" SET "startMonth" = substr("createdAt", 1, 8) || \'01\' '
    'WHERE "startMonth" IS NULL',
    # A projection active without its baseline is followed no more, as one turned off.
    'UPDATE "Projection" SET active = 0, baseline = NULL, "baselineAt" = NULL '
    'WHERE NOT active OR baseline IS NULL OR "baselineAt" IS NULL',
    # A link with no address to reach is ended; a code outside a waiting invitation is
    # forgotten, as the join or the end forgets it; a waiting invitation removed is ended.
    "UPDATE \"Link\" SET state = 'ended' WHERE address IS NULL AND state != 'invited'",
    'UPDATE "Link" SET "codeHash" = NULL WHERE state != \'invited\'',
    'UPDATE "Link" SET state = \'ended\', "codeHash" = NULL '
    "WHERE state = 'invited' AND \"deletedAt\" IS NOT NULL",
    'UPDATE "Lot" SET "basisMissing" = ("costBasis" IS NULL)',
    # A sale's method is its account's.
    'UPDATE "Transaction" SET "lotMethod" = (SELECT a."lotMethod" FROM "Account" a WHERE '
    "a.id = \"Transaction\".\"accountId\") WHERE kind IN ('sell', 'transfer-out') AND "
    '"lotMethod" IS NULL',
)


def rebuilt_sql(name: str, sql: str) -> str:
    """The table's CREATE statement under a temporary name, with its new rules."""
    out = sql
    for col in NOT_NULL.get(name, ()):
        was = f'\n\t"{col}" TEXT,'
        n, out = out.count(was), out.replace(was, f'\n\t"{col}" TEXT NOT NULL,')
        if n != 1:
            raise RuntimeError(f"{name}.{col}: unexpected declaration")
    added = [f'CONSTRAINT "ck_{name}_{c}" CHECK ({rule})' for c, rule in CHECKS.get(name, ())]
    if added:
        end = out.rindex("\n)")
        out = out[:end] + "".join(f", \n\t{c}" for c in added) + out[end:]
    head = f'CREATE TABLE "{name}" ('
    if not out.startswith(head) or out == sql:
        raise RuntimeError(f"{name}: unexpected declarations")
    return f'CREATE TABLE "_new_{name}" (' + out[len(head) :]


def upgrade() -> None:
    conn = op.get_bind()
    for statement in SETTLE:
        conn.exec_driver_sql(statement)
    for name in (*NOT_NULL, *CHECKS):
        sql = conn.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).scalar_one()
        indexes = conn.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? "
            "AND sql IS NOT NULL",
            (name,),
        ).fetchall()
        stored = [
            r[1]
            for r in conn.exec_driver_sql(f'PRAGMA table_xinfo("{name}")').fetchall()
            if r[6] == 0  # stored, not generated
        ]
        listed = ", ".join(f'"{c}"' for c in stored)
        conn.exec_driver_sql(rebuilt_sql(name, sql))
        # The names come from sqlite_master, not from input.
        copy = f'INSERT INTO "_new_{name}" ({listed}) SELECT {listed} FROM "{name}"'  # noqa: S608
        conn.exec_driver_sql(copy)
        conn.exec_driver_sql(f'DROP TABLE "{name}"')
        conn.exec_driver_sql(f'ALTER TABLE "_new_{name}" RENAME TO "{name}"')
        for (index_sql,) in indexes:
            conn.exec_driver_sql(index_sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
