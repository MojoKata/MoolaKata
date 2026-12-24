"""Colours are kept by their key in the palette (requirements S12.8.1), `c1` to `c12`, never a
colour's value, so a theme can change a key's shade without anything kept changing.

1. `Tag.colour`: text, one of the palette's keys, a new tag's on `c1`. Its place in the old
   palette of eight (a number, 0 to 7) becomes the key of the same colour: blue c8, green c5,
   purple c10, yellow c3, teal c6, pink c12, orange c2, and grey olive c4.
2. `LinkColour.colour`: one of the palette's keys.

Each table is made again with its declarations edited and its rows copied, a tag's colour by
the table above and every other column as it is.

Revision: 0098
Follows: 0097
"""

from alembic import op

revision = "0098"
down_revision = "0097"
branch_labels = None
depends_on = None

KEYS = ", ".join(f"'c{n}'" for n in range(1, 13))

# A tag's place in the old palette of eight, 0 to 7, and the key of its colour now.
TAG_KEYS = ("c8", "c5", "c10", "c3", "c6", "c12", "c2", "c4")
TAG_COLOUR = "CASE colour " + " ".join(f"WHEN {n} THEN '{k}'" for n, k in enumerate(TAG_KEYS))

# Each table: its declarations' edits, and the expression its colour is copied by.
TABLES = {
    "Tag": (
        (
            ("\tcolour INTEGER DEFAULT 0 NOT NULL, \n", "\tcolour TEXT DEFAULT 'c1' NOT NULL, \n"),
            ("CHECK (colour BETWEEN 0 AND 7)", f"CHECK (colour IN ({KEYS}))"),
        ),
        TAG_COLOUR + " END",
    ),
    "LinkColour": (
        (
            (
                "CHECK (colour IN ('teal', 'violet', 'amber', 'rose', 'green', 'blue'))",
                f"CHECK (colour IN ({KEYS}))",
            ),
        ),
        '"colour"',
    ),
}


def _rebuilt(conn, table: str, edits, colour: str) -> None:
    """`table` made again with its declarations edited, its rows copied, the colour by
    `colour`, and its indexes as they were."""
    sql = conn.exec_driver_sql(
        f"SELECT sql FROM sqlite_master WHERE type = 'table' AND name = '{table}'"  # noqa: S608
    ).scalar_one()
    for old, new in edits:
        if sql.count(old) != 1:
            raise RuntimeError(f"{table}: unexpected declarations")
        sql = sql.replace(old, new)
    stored = [
        r[1] for r in conn.exec_driver_sql(f'PRAGMA table_xinfo("{table}")').fetchall() if r[6] == 0
    ]
    indexes = conn.exec_driver_sql(
        f"SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = '{table}' "  # noqa: S608
        "AND sql IS NOT NULL"
    ).fetchall()
    head = f'CREATE TABLE "{table}" ('
    conn.exec_driver_sql(f'CREATE TABLE "_new_{table}" (' + sql[len(head) :])
    listed = ", ".join(f'"{c}"' for c in stored)
    taken = ", ".join(colour if c == "colour" else f'"{c}"' for c in stored)
    # The names come from sqlite_master, the expression from this file, not from input.
    conn.exec_driver_sql(f'INSERT INTO "_new_{table}" ({listed}) SELECT {taken} FROM "{table}"')  # noqa: S608
    conn.exec_driver_sql(f'DROP TABLE "{table}"')
    conn.exec_driver_sql(f'ALTER TABLE "_new_{table}" RENAME TO "{table}"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)


def upgrade() -> None:
    conn = op.get_bind()
    for table, (edits, colour) in TABLES.items():
        _rebuilt(conn, table, edits, colour)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
