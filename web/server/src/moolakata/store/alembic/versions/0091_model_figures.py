"""The bitcoin models' figures kept once, apart from the tax tables (requirements S16.19, #945):
an admin's correction of one is a `ModelFigure`, by its key, no year. A tax-table field holds one
value (S16.11): the Roth IRA phase-outs and the federal due date each became two figures, and
the models' left the tax tables.

A correction of a figure that is no longer one (a phase-out's pair, the due date's, a model's)
is deleted, not carried over: no install holds one yet, and the figure stands as shipped.

Revision: 0091
Follows: 0090
"""

from alembic import op

revision = "0091"
down_revision = "0090"
branch_labels = None
depends_on = None

TABLE = """CREATE TABLE "ModelFigure" (
\tid TEXT NOT NULL,
\t"key" TEXT NOT NULL,
\tvalue TEXT NOT NULL,
\t"changedById" TEXT NOT NULL,
\tversion INTEGER DEFAULT 1 NOT NULL,
\t"createdAt" TEXT NOT NULL,
\t"updatedAt" TEXT NOT NULL,
\tdeleted BOOLEAN GENERATED ALWAYS AS ("deletedAt" IS NOT NULL) VIRTUAL,
\t"deletedAt" TEXT,
\t"deletedById" TEXT,
\tCONSTRAINT "pk_ModelFigure" PRIMARY KEY (id),
\tCONSTRAINT "ck_ModelFigure_deleted_by" CHECK (("deletedAt" IS NULL) = ("deletedById" IS NULL)),
\tCONSTRAINT "ck_ModelFigure_id" CHECK (id GLOB 'MdlFg_*' AND length(id) = 32),
\tCONSTRAINT "fk_ModelFigure_changedById_User" FOREIGN KEY("changedById") REFERENCES "User" (id),
\tCONSTRAINT "fk_ModelFigure_deletedById_User" FOREIGN KEY("deletedById") REFERENCES "User" (id)
)
 WITHOUT ROWID"""
INDEX = 'CREATE UNIQUE INDEX "ux_ModelFigure_key" ON "ModelFigure" ("key") WHERE NOT deleted'
GONE = (
    "rothPhaseOutSingle",
    "rothPhaseOutJoint",
    "rothPhaseOutSeparate",
    "federalDue",
    "btcPowerLaw",
    "btcLogRegression",
    "btcStockToFlow",
    "btcSaylor2045",
    "btcArk2030",
)


def upgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql(TABLE)
    conn.exec_driver_sql(INDEX)
    marks = ", ".join("?" for _ in GONE)
    conn.exec_driver_sql(f'DELETE FROM "TaxFigure" WHERE "key" IN ({marks})', GONE)  # noqa: S608


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
