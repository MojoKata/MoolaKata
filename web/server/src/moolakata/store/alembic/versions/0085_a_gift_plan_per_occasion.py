"""A gift plan for one occasion, with givers and receivers (requirements S7.7, S7.8): the old
plans (one user's for one person, with their occasions and shares) and their gifts go, since no
one runs MoolaKata yet; `GiftPlan` is made again with its occasion, `GiftBudget` holds its
budgets by year and receiver, `GiftPlanGivers`, `GiftPlanGroups`, `GiftPlanReceivers` and
`GiftPlanReaders` its sets, and `Gift` its plan, with `GiftReceivers` for a received gift.

Revision: 0085
Follows: 0084
"""

import sqlalchemy as sa
from alembic import op

import moolakata.store.types

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None

GONE = ("GiftPlanShare", "Occasion", "GiftPersons", "Gift", "GiftPlan")
BUDGET_INDEX = (
    'CREATE UNIQUE INDEX "ux_GiftBudget_planId_person_year" ON "GiftBudget" '
    '("planId", coalesce("personId", \'\'), year) WHERE NOT deleted'
)


def upgrade() -> None:
    for name in GONE:
        op.drop_table(name)
    op.create_table(
        "GiftPlan",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("occasion", sa.Text(), nullable=False),
        sa.Column("holiday", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("month", sa.Integer(), nullable=True),
        sa.Column("day", sa.Integer(), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("leadDays", sa.Integer(), server_default=sa.text("14"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("includeReceipts", sa.Boolean(), server_default=sa.text("0"), nullable=False),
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
            "(occasion = 'custom') = (name IS NOT NULL)", name=op.f("ck_GiftPlan_name")
        ),
        sa.CheckConstraint(
            "(occasion = 'holiday') = (holiday IS NOT NULL)", name=op.f("ck_GiftPlan_holiday")
        ),
        sa.CheckConstraint(
            "CASE WHEN occasion = 'custom' THEN month BETWEEN 1 AND 12 AND day BETWEEN 1 AND 31 ELSE month IS NULL AND day IS NULL AND year IS NULL END",
            name=op.f("ck_GiftPlan_date"),
        ),
        sa.CheckConstraint("id GLOB 'GfPln_*' AND length(id) = 32", name=op.f("ck_GiftPlan_id")),
        sa.CheckConstraint(
            "occasion IN ('birthday', 'wedding', 'holiday', 'custom')",
            name=op.f("ck_GiftPlan_occasion"),
        ),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL', name=op.f("ck_GiftPlan_deleted_by")
        ),
        sa.CheckConstraint('"leadDays" BETWEEN 0 AND 120', name=op.f("ck_GiftPlan_lead_days")),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_GiftPlan_deletedById_User")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_GiftPlan")),
        info={"prefix": "GfPln", "softDelete": True},
        sqlite_with_rowid=False,
    )
    op.create_table(
        "GiftBudget",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("planId", sa.Text(), nullable=False),
        sa.Column("personId", sa.Text(), nullable=True),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("amount", moolakata.store.types.Cents(), nullable=True),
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
        sa.CheckConstraint("id GLOB 'GfBdg_*' AND length(id) = 32", name=op.f("ck_GiftBudget_id")),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL',
            name=op.f("ck_GiftBudget_deleted_by"),
        ),
        sa.CheckConstraint("amount IS NULL OR amount >= 0", name=op.f("ck_GiftBudget_amount")),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_GiftBudget_deletedById_User")
        ),
        sa.ForeignKeyConstraint(
            ["personId"],
            ["Person.id"],
            name=op.f("fk_GiftBudget_personId_Person"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["planId"],
            ["GiftPlan.id"],
            name=op.f("fk_GiftBudget_planId_GiftPlan"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_GiftBudget")),
        info={"prefix": "GfBdg", "softDelete": True},
        sqlite_with_rowid=False,
    )
    op.create_index("ix_GiftBudget_personId", "GiftBudget", ["personId"], unique=False)
    op.create_index("ix_GiftBudget_planId", "GiftBudget", ["planId"], unique=False)
    op.create_table(
        "GiftPlanGivers",
        sa.Column("planId", sa.Text(), nullable=False),
        sa.Column("userId", sa.Text(), nullable=False),
        sa.Column(
            "deleted",
            sa.Boolean(),
            sa.Computed('"deletedAt" IS NOT NULL', persisted=False),
            nullable=True,
        ),
        sa.Column("deletedAt", moolakata.store.types.UtcTimestamp(), nullable=True),
        sa.Column("deletedById", sa.Text(), nullable=True),
        sa.Column("createdAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL',
            name=op.f("ck_GiftPlanGivers_deleted_by"),
        ),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_GiftPlanGivers_deletedById_User")
        ),
        sa.ForeignKeyConstraint(
            ["planId"],
            ["GiftPlan.id"],
            name=op.f("fk_GiftPlanGivers_planId_GiftPlan"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["userId"], ["User.id"], name=op.f("fk_GiftPlanGivers_userId_User"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("planId", "userId", name=op.f("pk_GiftPlanGivers")),
        info={"softDelete": True},
    )
    op.create_index("ix_GiftPlanGivers_userId", "GiftPlanGivers", ["userId"], unique=False)
    op.create_table(
        "GiftPlanGroups",
        sa.Column("planId", sa.Text(), nullable=False),
        sa.Column("groupId", sa.Text(), nullable=False),
        sa.Column(
            "deleted",
            sa.Boolean(),
            sa.Computed('"deletedAt" IS NOT NULL', persisted=False),
            nullable=True,
        ),
        sa.Column("deletedAt", moolakata.store.types.UtcTimestamp(), nullable=True),
        sa.Column("deletedById", sa.Text(), nullable=True),
        sa.Column("createdAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL',
            name=op.f("ck_GiftPlanGroups_deleted_by"),
        ),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_GiftPlanGroups_deletedById_User")
        ),
        sa.ForeignKeyConstraint(
            ["groupId"],
            ["Group.id"],
            name=op.f("fk_GiftPlanGroups_groupId_Group"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["planId"],
            ["GiftPlan.id"],
            name=op.f("fk_GiftPlanGroups_planId_GiftPlan"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("planId", "groupId", name=op.f("pk_GiftPlanGroups")),
        info={"softDelete": True},
    )
    op.create_index("ix_GiftPlanGroups_groupId", "GiftPlanGroups", ["groupId"], unique=False)
    op.create_table(
        "GiftPlanReaders",
        sa.Column("planId", sa.Text(), nullable=False),
        sa.Column("userId", sa.Text(), nullable=False),
        sa.Column(
            "deleted",
            sa.Boolean(),
            sa.Computed('"deletedAt" IS NOT NULL', persisted=False),
            nullable=True,
        ),
        sa.Column("deletedAt", moolakata.store.types.UtcTimestamp(), nullable=True),
        sa.Column("deletedById", sa.Text(), nullable=True),
        sa.Column("createdAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL',
            name=op.f("ck_GiftPlanReaders_deleted_by"),
        ),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_GiftPlanReaders_deletedById_User")
        ),
        sa.ForeignKeyConstraint(
            ["planId"],
            ["GiftPlan.id"],
            name=op.f("fk_GiftPlanReaders_planId_GiftPlan"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["userId"], ["User.id"], name=op.f("fk_GiftPlanReaders_userId_User"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("planId", "userId", name=op.f("pk_GiftPlanReaders")),
        info={"softDelete": True},
    )
    op.create_index("ix_GiftPlanReaders_userId", "GiftPlanReaders", ["userId"], unique=False)
    op.create_table(
        "GiftPlanReceivers",
        sa.Column("planId", sa.Text(), nullable=False),
        sa.Column("personId", sa.Text(), nullable=False),
        sa.Column(
            "deleted",
            sa.Boolean(),
            sa.Computed('"deletedAt" IS NOT NULL', persisted=False),
            nullable=True,
        ),
        sa.Column("deletedAt", moolakata.store.types.UtcTimestamp(), nullable=True),
        sa.Column("deletedById", sa.Text(), nullable=True),
        sa.Column("createdAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL',
            name=op.f("ck_GiftPlanReceivers_deleted_by"),
        ),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_GiftPlanReceivers_deletedById_User")
        ),
        sa.ForeignKeyConstraint(
            ["personId"],
            ["Person.id"],
            name=op.f("fk_GiftPlanReceivers_personId_Person"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["planId"],
            ["GiftPlan.id"],
            name=op.f("fk_GiftPlanReceivers_planId_GiftPlan"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("planId", "personId", name=op.f("pk_GiftPlanReceivers")),
        info={"softDelete": True},
    )
    op.create_index(
        "ix_GiftPlanReceivers_personId", "GiftPlanReceivers", ["personId"], unique=False
    )
    op.create_table(
        "Gift",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("ownerId", sa.Text(), nullable=False),
        sa.Column("planId", sa.Text(), nullable=True),
        sa.Column("occasion", sa.Text(), nullable=True),
        sa.Column("occasionName", sa.Text(), nullable=True),
        sa.Column("occasionYear", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'idea'"), nullable=False),
        sa.Column("cost", moolakata.store.types.Cents(), nullable=True),
        sa.Column("transactionId", sa.Text(), nullable=True),
        sa.Column("store", sa.Text(), nullable=True),
        sa.Column("link", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("cash", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("thankYou", sa.Boolean(), server_default=sa.text("0"), nullable=False),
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
        sa.CheckConstraint("id GLOB 'Gift_*' AND length(id) = 31", name=op.f("ck_Gift_id")),
        sa.CheckConstraint(
            "status IN ('idea', 'planned', 'bought', 'given', 'received')",
            name=op.f("ck_Gift_status"),
        ),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL', name=op.f("ck_Gift_deleted_by")
        ),
        sa.CheckConstraint(
            "\"planId\" IS NULL OR (occasion IS NULL AND status <> 'received')",
            name=op.f("ck_Gift_plan"),
        ),
        sa.CheckConstraint(
            "(coalesce(occasion, '') = 'custom') = (\"occasionName\" IS NOT NULL)",
            name=op.f("ck_Gift_occasion_name"),
        ),
        sa.CheckConstraint(
            "(status = 'idea') = (\"occasionYear\" IS NULL)", name=op.f("ck_Gift_year")
        ),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_Gift_deletedById_User")
        ),
        sa.ForeignKeyConstraint(["ownerId"], ["User.id"], name=op.f("fk_Gift_ownerId_User")),
        sa.ForeignKeyConstraint(
            ["planId"], ["GiftPlan.id"], name=op.f("fk_Gift_planId_GiftPlan"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["transactionId"],
            ["Transaction.id"],
            name=op.f("fk_Gift_transactionId_Transaction"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_Gift")),
        info={"prefix": "Gift", "softDelete": True},
        sqlite_with_rowid=False,
    )
    op.create_index("ix_Gift_ownerId", "Gift", ["ownerId"], unique=False)
    op.create_index("ix_Gift_planId", "Gift", ["planId"], unique=False)
    op.create_table(
        "GiftPersons",
        sa.Column("giftId", sa.Text(), nullable=False),
        sa.Column("personId", sa.Text(), nullable=False),
        sa.Column(
            "deleted",
            sa.Boolean(),
            sa.Computed('"deletedAt" IS NOT NULL', persisted=False),
            nullable=True,
        ),
        sa.Column("deletedAt", moolakata.store.types.UtcTimestamp(), nullable=True),
        sa.Column("deletedById", sa.Text(), nullable=True),
        sa.Column("createdAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL',
            name=op.f("ck_GiftPersons_deleted_by"),
        ),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_GiftPersons_deletedById_User")
        ),
        sa.ForeignKeyConstraint(
            ["giftId"], ["Gift.id"], name=op.f("fk_GiftPersons_giftId_Gift"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["personId"], ["Person.id"], name=op.f("fk_GiftPersons_personId_Person")
        ),
        sa.PrimaryKeyConstraint("giftId", "personId", name=op.f("pk_GiftPersons")),
        info={"softDelete": True},
    )
    op.create_index("ix_GiftPersons_personId", "GiftPersons", ["personId"], unique=False)
    op.create_table(
        "GiftReceivers",
        sa.Column("giftId", sa.Text(), nullable=False),
        sa.Column("userId", sa.Text(), nullable=False),
        sa.Column(
            "deleted",
            sa.Boolean(),
            sa.Computed('"deletedAt" IS NOT NULL', persisted=False),
            nullable=True,
        ),
        sa.Column("deletedAt", moolakata.store.types.UtcTimestamp(), nullable=True),
        sa.Column("deletedById", sa.Text(), nullable=True),
        sa.Column("createdAt", moolakata.store.types.UtcTimestamp(), nullable=False),
        sa.CheckConstraint(
            '"deletedAt" IS NOT NULL OR "deletedById" IS NULL',
            name=op.f("ck_GiftReceivers_deleted_by"),
        ),
        sa.ForeignKeyConstraint(
            ["deletedById"], ["User.id"], name=op.f("fk_GiftReceivers_deletedById_User")
        ),
        sa.ForeignKeyConstraint(
            ["giftId"], ["Gift.id"], name=op.f("fk_GiftReceivers_giftId_Gift"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["userId"], ["User.id"], name=op.f("fk_GiftReceivers_userId_User")),
        sa.PrimaryKeyConstraint("giftId", "userId", name=op.f("pk_GiftReceivers")),
        info={"softDelete": True},
    )
    op.create_index("ix_GiftReceivers_userId", "GiftReceivers", ["userId"], unique=False)
    op.execute(BUDGET_INDEX)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
