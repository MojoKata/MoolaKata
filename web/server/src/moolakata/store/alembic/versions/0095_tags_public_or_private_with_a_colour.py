"""A tag is public or private, and has a colour (requirements S2.6.1).

1. `Tag.public`: a public tag is the household's, a private one its user's alone. Every tag
   kept before is a private one, its owner's.
2. `Tag.colour`: its place in the theme's categorical palette of eight (S2.6.1.5.1). A tag
   made from now on takes the count of tags its maker sees then, modulo eight; those kept
   before take their place among their owner's tags by when each was made, the same way.
3. A private tag's name is once its user's (`ux_Tag_ownerId_name`, now over private tags
   alone), and a public one's once the household's (`ux_Tag_name`).

Revision: 0095
Follows: 0093
"""

from alembic import op

revision = "0095"
down_revision = "0093"
branch_labels = None
depends_on = None

TABLE = "Tag"
# The columns after the name, the colour's check after the primary key: each line as SQLite
# keeps it, with or without a space at its end.
EDITS = (
    (
        "\tname TEXT NOT NULL,",
        "\tpublic BOOLEAN DEFAULT 0 NOT NULL, \n\tcolour INTEGER DEFAULT 0 NOT NULL, \n",
    ),
    (
        '\tCONSTRAINT "pk_Tag" PRIMARY KEY (id),',
        '\tCONSTRAINT "ck_Tag_colour" CHECK (colour BETWEEN 0 AND 7), \n',
    ),
)


def _after(sql: str, line: str, added: str) -> str:
    """`added` put after the one line that starts `line`."""
    for end in (" \n", "\n"):
        if sql.count(line + end) == 1:
            return sql.replace(line + end, line + end + added)
    raise RuntimeError(f"{TABLE}: unexpected declarations")


INDEXES = (
    'CREATE UNIQUE INDEX "ux_Tag_ownerId_name" ON "Tag" ("ownerId", name) '
    "WHERE NOT deleted AND NOT public",
    'CREATE UNIQUE INDEX "ux_Tag_name" ON "Tag" (name) WHERE NOT deleted AND public',
)
# Each tag kept before, in turn among its owner's by when it was made.
COLOURS = (
    'UPDATE "Tag" SET colour = (SELECT (count(*) - 1) % 8 FROM "Tag" AS o '
    'WHERE o."ownerId" = "Tag"."ownerId" '
    'AND (o."createdAt" < "Tag"."createdAt" '
    'OR (o."createdAt" = "Tag"."createdAt" AND o.id <= "Tag".id)))'
)


def upgrade() -> None:
    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        f"SELECT sql FROM sqlite_master WHERE type = 'table' AND name = '{TABLE}'"  # noqa: S608
    ).scalar_one()
    new = sql
    for line, added in EDITS:
        new = _after(new, line, added)
    stored = [
        r[1] for r in conn.exec_driver_sql(f'PRAGMA table_xinfo("{TABLE}")').fetchall() if r[6] == 0
    ]
    head = f'CREATE TABLE "{TABLE}" ('
    conn.exec_driver_sql(f'CREATE TABLE "_new_{TABLE}" (' + new[len(head) :])
    listed = ", ".join(f'"{c}"' for c in stored)
    # The names come from sqlite_master, not from input.
    conn.exec_driver_sql(
        f'INSERT INTO "_new_{TABLE}" ({listed}) SELECT {listed} FROM "{TABLE}"'  # noqa: S608
    )
    conn.exec_driver_sql(f'DROP TABLE "{TABLE}"')
    conn.exec_driver_sql(f'ALTER TABLE "_new_{TABLE}" RENAME TO "{TABLE}"')
    for index_sql in INDEXES:
        conn.exec_driver_sql(index_sql)
    conn.exec_driver_sql(COLOURS)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
