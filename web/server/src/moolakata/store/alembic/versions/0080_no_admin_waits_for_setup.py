"""No admin waits for a setup step (requirements S10.1.2): the welcome makes the first admin with
their own password, and nobody signs in before that admin exists, so `User.needsSetup` and the
session's copy of it go. A user still waiting with the once-published password is left with no
password and no session, so that password opens nothing once the setup step is gone.

Revision: 0080
Follows: 0079
"""

from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql(
        'DELETE FROM "Session" WHERE "userId" IN (SELECT id FROM "User" WHERE "needsSetup")'
    )
    conn.exec_driver_sql('UPDATE "User" SET "passwordHash" = NULL WHERE "needsSetup"')
    for table in ("Session", "User"):
        conn.exec_driver_sql(f'ALTER TABLE "{table}" DROP COLUMN "needsSetup"')


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
