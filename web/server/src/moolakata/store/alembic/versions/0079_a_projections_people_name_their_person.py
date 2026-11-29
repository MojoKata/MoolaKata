"""A retirement projection's people name the household person each is (requirements S6.2.1,
S10.10): their name and birth year are read from that person each time, never kept in the
projection. Each entry kept as a name and a birth year takes the id of the one person by that
name and birth year; one that matches none, or more than one, keeps only its retirement age,
for its owner to choose who it is, refused at Save until then.

Revision: 0079
Follows: 0078
"""

import json

from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def named(conn, entry: dict) -> dict:
    """The entry with its person's id in place of their name and birth year, when one person
    is theirs."""
    out = {k: v for k, v in entry.items() if k not in ("name", "birthYear")}
    found = conn.exec_driver_sql(
        'SELECT id FROM "Person" WHERE name = ? AND "birthYear" IS ? AND "deletedAt" IS NULL',
        (entry.get("name") or "", entry.get("birthYear")),
    ).fetchall()
    if len(found) == 1:
        out["personId"] = found[0][0]
    return out


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.exec_driver_sql(
        "SELECT id, inputs FROM \"Projection\" WHERE goal = 'retirement'"
    ).fetchall()
    for pid, raw in rows:
        inputs = json.loads(raw or "{}")
        people = inputs.get("people")
        if not isinstance(people, list):
            continue
        inputs["people"] = [named(conn, p) if isinstance(p, dict) else p for p in people]
        conn.exec_driver_sql(
            'UPDATE "Projection" SET inputs = ? WHERE id = ?', (json.dumps(inputs), pid)
        )


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
