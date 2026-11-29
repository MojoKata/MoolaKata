"""A user's Watchlist and its quotes (requirements S12.2.12, S4.4): the instruments each user
follows without holding them, theirs alone, and each watched instrument's latest intraday
quote, one per instrument, replaced by the next and never kept as history.

Revision: 0081
Follows: 0080
"""

import sqlalchemy as sa
from alembic import op

import moolakata.store.types

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "Quote",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("instrumentId", sa.Text(), nullable=False),
        sa.Column("price", moolakata.store.types.Dec(), nullable=False),
        sa.Column("quotedAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("delayMinutes", sa.Integer(), nullable=False),
        sa.Column("fetchedAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("createdAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.Column("updatedAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.CheckConstraint("id GLOB 'Quote_*' AND length(id) = 32", name=op.f("ck_Quote_id")),
        sa.ForeignKeyConstraint(
            ["instrumentId"], ["Instrument.id"], name=op.f("fk_Quote_instrumentId_Instrument")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_Quote")),
        sa.UniqueConstraint("instrumentId", name=op.f("uq_Quote_instrumentId")),
        info={"prefix": "Quote", "softDelete": False},
        sqlite_with_rowid=False,
    )
    op.create_table(
        "WatchedInstrument",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("userId", sa.Text(), nullable=False),
        sa.Column("instrumentId", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("createdAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.Column("updatedAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.Column(
            "deleted",
            sa.Boolean(),
            sa.Computed('"deletedAt" IS NOT NULL', persisted=False),
            nullable=True,
        ),
        sa.Column("deletedAt", moolakata.store.types.UtcTimestamp(), nullable=True),
        sa.Column("deletedById", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "id GLOB 'Watch_*' AND length(id) = 32", name=op.f("ck_WatchedInstrument_id")
        ),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL',
            name=op.f("ck_WatchedInstrument_deleted_by"),
        ),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_WatchedInstrument_deletedById_User")
        ),
        sa.ForeignKeyConstraint(
            ["instrumentId"],
            ["Instrument.id"],
            name=op.f("fk_WatchedInstrument_instrumentId_Instrument"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["userId"],
            ["User.id"],
            name=op.f("fk_WatchedInstrument_userId_User"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_WatchedInstrument")),
        info={"prefix": "Watch", "softDelete": True},
        sqlite_with_rowid=False,
    )
    with op.batch_alter_table("WatchedInstrument", schema=None) as batch_op:
        batch_op.create_index(
            "ux_WatchedInstrument_userId_instrumentId",
            ["userId", "instrumentId"],
            unique=True,
            sqlite_where=sa.text("NOT deleted"),
        )


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
