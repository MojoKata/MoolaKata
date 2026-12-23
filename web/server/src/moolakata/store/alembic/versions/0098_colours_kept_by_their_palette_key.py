"""Colours are kept by their key in the palette (requirements S12.8.1), `c1` to `c12`, never a
colour's value, so a theme can change a key's shade without anything kept changing.

1. `Tag.colour`: its place in the old palette of eight (a number, 0 to 7) becomes the key of the
   colour nearest it: blue c8, green c5, purple c10, yellow c3, teal c6, pink c12, orange c2,
   and grey, which the palette has none of, olive c4.
2. `LinkColour.colour`: the household palette's names become their nearest keys: teal c6,
   violet c10, amber c3, rose c12, green c5, blue c8.
3. The household's avatar (`Setting` `householdAvatar`), and each linked household's
   (`Link.householdAvatar`, as its peer last sent it): a colour from the household palette
   becomes its key as above; any other colour, green, c5. A peer's is sent again, as a key, at
   its next directory.

Revision: 0098
Follows: 0097
"""

import json

from alembic import op

revision = "0098"
down_revision = "0097"
branch_labels = None
depends_on = None

KEYS = ", ".join(f"'c{n}'" for n in range(1, 13))
TAG_KEYS = ("c8", "c5", "c10", "c3", "c6", "c12", "c2", "c4")
NAMED = {"teal": "c6", "violet": "c10", "amber": "c3", "rose": "c12", "green": "c5", "blue": "c8"}
HEX = {
    "#4fc6d6": "c6",
    "#a98bff": "c10",
    "#e0a93a": "c3",
    "#e9799f": "c12",
    "#5fbf86": "c5",
    "#6f9cf2": "c8",
}


def _case(column: str, keys: dict) -> str:
    """SQL taking each old value of `column` to its key; the names and keys are this file's."""
    whens = " ".join(f"WHEN {old!r} THEN '{key}'" for old, key in keys.items())
    return f"CASE {column} {whens} END"


# Each table: its declarations' edits, and the expression its colour is copied by.
TABLES = {
    "Tag": (
        (
            ("\tcolour INTEGER DEFAULT 0 NOT NULL, \n", "\tcolour TEXT DEFAULT 'c1' NOT NULL, \n"),
            ("CHECK (colour BETWEEN 0 AND 7)", f"CHECK (colour IN ({KEYS}))"),
        ),
        _case("colour", dict(enumerate(TAG_KEYS))),
    ),
    "LinkColour": (
        (
            (
                "CHECK (colour IN ('teal', 'violet', 'amber', 'rose', 'green', 'blue'))",
                f"CHECK (colour IN ({KEYS}))",
            ),
        ),
        _case("colour", NAMED),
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


def _avatar(raw: str) -> str:
    """An avatar's initials on the key of its colour; an image as it was."""
    avatar = json.loads(raw)
    if isinstance(avatar, dict) and avatar.get("kind") == "initials":
        colour = avatar.get("color")
        avatar["color"] = HEX.get(colour.lower(), "c5") if isinstance(colour, str) else "c5"
    return json.dumps(avatar)


def upgrade() -> None:
    conn = op.get_bind()
    for table, (edits, colour) in TABLES.items():
        _rebuilt(conn, table, edits, colour)
    q = conn.exec_driver_sql
    for rid, raw in q("SELECT id, value FROM \"Setting\" WHERE key = 'householdAvatar'").all():
        q('UPDATE "Setting" SET value = ? WHERE id = ?', (_avatar(raw), rid))
    linked = q('SELECT id, "householdAvatar" FROM "Link" WHERE "householdAvatar" IS NOT NULL')
    for rid, raw in linked.all():
        q('UPDATE "Link" SET "householdAvatar" = ? WHERE id = ?', (_avatar(raw), rid))


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
