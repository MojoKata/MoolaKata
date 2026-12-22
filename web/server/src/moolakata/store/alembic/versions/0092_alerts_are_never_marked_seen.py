"""Alerts are never marked seen (requirements S12.11.4, S12.1.1.1): the Alerts entry's badge
counts the open alerts a person hasn't dismissed, so `AlertState.seenAt` goes.

Revision: 0092
Follows: 0091
"""

from alembic import op

revision = "0092"
down_revision = "0091"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql('ALTER TABLE "AlertState" DROP COLUMN "seenAt"')


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
