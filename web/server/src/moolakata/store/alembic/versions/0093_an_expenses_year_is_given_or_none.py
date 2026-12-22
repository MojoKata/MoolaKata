"""A qualified education expense's year is given only when it isn't the year paid (requirements
S1.8.3): `QualifiedExpense.year` is null for one that counts in the year paid, so it follows a
later change of the date, and a given year is the year before or after the one paid.

A blank was written as the date's year before, which reads the same as one given equal to it:
both become null. A year further off could be written only through the API, and is not one an
expense can count in: it is cleared too, the expense counting in its year paid.

Revision: 0093
Follows: 0092
"""

from alembic import op

revision = "0093"
down_revision = "0092"
branch_labels = None
depends_on = None

TABLE = "QualifiedExpense"
EDITS = (
    ("\tyear INTEGER NOT NULL, \n", "\tyear INTEGER, \n"),
    (
        '\tCONSTRAINT "ck_QualifiedExpense_amount" CHECK (amount > 0), \n',
        '\tCONSTRAINT "ck_QualifiedExpense_amount" CHECK (amount > 0), \n'
        '\tCONSTRAINT "ck_QualifiedExpense_year" CHECK (year IS NULL OR '
        "abs(year - CAST(substr(date, 1, 4) AS INTEGER)) <= 1), \n",
    ),
)


def upgrade() -> None:
    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        f"SELECT sql FROM sqlite_master WHERE type = 'table' AND name = '{TABLE}'"  # noqa: S608
    ).scalar_one()
    new = sql
    for old, replacement in EDITS:
        if new.count(old) != 1:
            raise RuntimeError(f"{TABLE}: unexpected declarations")
        new = new.replace(old, replacement)
    stored = [
        r[1] for r in conn.exec_driver_sql(f'PRAGMA table_xinfo("{TABLE}")').fetchall() if r[6] == 0
    ]
    indexes = conn.exec_driver_sql(
        f"SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = '{TABLE}' "  # noqa: S608
        "AND sql IS NOT NULL"
    ).fetchall()
    head = f'CREATE TABLE "{TABLE}" ('
    conn.exec_driver_sql(f'CREATE TABLE "_new_{TABLE}" (' + new[len(head) :])
    listed = ", ".join(f'"{c}"' for c in stored)
    picked = ", ".join(
        # Only a year one either side of the year paid is kept as given.
        "CASE WHEN abs(year - CAST(substr(date, 1, 4) AS INTEGER)) = 1 THEN year END"
        if c == "year"
        else f'"{c}"'
        for c in stored
    )
    # The names come from sqlite_master, not from input.
    conn.exec_driver_sql(f'INSERT INTO "_new_{TABLE}" ({listed}) SELECT {picked} FROM "{TABLE}"')  # noqa: S608
    conn.exec_driver_sql(f'DROP TABLE "{TABLE}"')
    conn.exec_driver_sql(f'ALTER TABLE "_new_{TABLE}" RENAME TO "{TABLE}"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
