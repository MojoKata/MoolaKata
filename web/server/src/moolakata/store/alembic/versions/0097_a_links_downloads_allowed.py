"""Allow downloads, once per link (requirements S11.10.2): `Link.downloadsAllowedAt` and
`downloadsAllowedById`, when and by whom this server may fetch the peer's MoolaKata releases
from GitHub for its linked copy's worker. A link made before has none: its admin allows them.

Revision: 0097
Follows: 0093
"""

from alembic import op

revision = "0097"
down_revision = "0093"
branch_labels = None
depends_on = None

TABLE = "Link"
EDITS = (
    (
        '\t"peerRefusal" TEXT, \n',
        '\t"peerRefusal" TEXT, \n\t"downloadsAllowedAt" TEXT, \n\t"downloadsAllowedById" TEXT, \n',
    ),
    (
        '\tCONSTRAINT "ck_Link_copy_key_by" CHECK (("copyKeyAt" IS NULL) = ("copyKeyById" IS NULL)), \n',
        '\tCONSTRAINT "ck_Link_copy_key_by" CHECK (("copyKeyAt" IS NULL) = ("copyKeyById" IS NULL)), \n'
        '\tCONSTRAINT "ck_Link_downloads_allowed_by" CHECK (("downloadsAllowedAt" IS NULL) = '
        '("downloadsAllowedById" IS NULL)), \n',
    ),
    (
        '\tCONSTRAINT "fk_Link_copyKeyById_User" FOREIGN KEY("copyKeyById") REFERENCES "User" (id), \n',
        '\tCONSTRAINT "fk_Link_copyKeyById_User" FOREIGN KEY("copyKeyById") REFERENCES "User" (id), \n'
        '\tCONSTRAINT "fk_Link_downloadsAllowedById_User" FOREIGN KEY("downloadsAllowedById") '
        'REFERENCES "User" (id), \n',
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
    # The names come from sqlite_master, not from input.
    conn.exec_driver_sql(f'INSERT INTO "_new_{TABLE}" ({listed}) SELECT {listed} FROM "{TABLE}"')  # noqa: S608
    conn.exec_driver_sql(f'DROP TABLE "{TABLE}"')
    conn.exec_driver_sql(f'ALTER TABLE "_new_{TABLE}" RENAME TO "{TABLE}"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
