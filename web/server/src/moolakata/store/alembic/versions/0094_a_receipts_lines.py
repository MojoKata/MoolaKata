"""A receipt's lines (requirements S9.8.9) and its tax (S9.8.9.3): each line a record of its
own, read from the receipt or a person's, with the part of a split it went into; and the lines
a gift's cost is made of, with how many of each (S7.8.9).

Revision: 0094
Follows: 0093
"""

from alembic import op

revision = "0094"
down_revision = "0093"
branch_labels = None
depends_on = None

# The receipt's tax, after its amount: the table made again, its rows and indexes kept.
TAX = ("Receipt", "\tamount INTEGER, \n", "\ttax INTEGER, \n")
LINES = """CREATE TABLE "ReceiptLine" (
	id TEXT NOT NULL,
	"receiptId" TEXT NOT NULL,
	position INTEGER NOT NULL,
	description TEXT NOT NULL,
	quantity TEXT DEFAULT '1' NOT NULL,
	"unitPrice" INTEGER,
	amount INTEGER NOT NULL,
	"fromReading" BOOLEAN DEFAULT 0 NOT NULL,
	"splitId" TEXT,
	version INTEGER DEFAULT 1 NOT NULL,
	"createdAt" TEXT NOT NULL,
	"updatedAt" TEXT NOT NULL,
	deleted BOOLEAN GENERATED ALWAYS AS ("deletedAt" IS NOT NULL) VIRTUAL,
	"deletedAt" TEXT,
	"deletedById" TEXT,
	CONSTRAINT "pk_ReceiptLine" PRIMARY KEY (id),
	CONSTRAINT "ck_ReceiptLine_position" CHECK (position >= 0),
	CONSTRAINT "ck_ReceiptLine_deleted_by" CHECK (("deletedAt" IS NULL) = ("deletedById" IS NULL)),
	CONSTRAINT "ck_ReceiptLine_id" CHECK (id GLOB 'RcLin_*' AND length(id) = 32),
	CONSTRAINT "fk_ReceiptLine_receiptId_Receipt" FOREIGN KEY("receiptId") REFERENCES "Receipt" (id) ON DELETE CASCADE,
	CONSTRAINT "fk_ReceiptLine_splitId_Split" FOREIGN KEY("splitId") REFERENCES "Split" (id) ON DELETE SET NULL,
	CONSTRAINT "fk_ReceiptLine_deletedById_User" FOREIGN KEY("deletedById") REFERENCES "User" (id)
)
 WITHOUT ROWID"""
GIFT_LINES = """CREATE TABLE "GiftLine" (
	id TEXT NOT NULL,
	"giftId" TEXT NOT NULL,
	"lineId" TEXT NOT NULL,
	quantity TEXT NOT NULL,
	version INTEGER DEFAULT 1 NOT NULL,
	"createdAt" TEXT NOT NULL,
	"updatedAt" TEXT NOT NULL,
	deleted BOOLEAN GENERATED ALWAYS AS ("deletedAt" IS NOT NULL) VIRTUAL,
	"deletedAt" TEXT,
	"deletedById" TEXT,
	CONSTRAINT "pk_GiftLine" PRIMARY KEY (id),
	CONSTRAINT "ck_GiftLine_deleted_by" CHECK (("deletedAt" IS NULL) = ("deletedById" IS NULL)),
	CONSTRAINT "ck_GiftLine_id" CHECK (id GLOB 'GfLin_*' AND length(id) = 32),
	CONSTRAINT "fk_GiftLine_giftId_Gift" FOREIGN KEY("giftId") REFERENCES "Gift" (id) ON DELETE CASCADE,
	CONSTRAINT "fk_GiftLine_lineId_ReceiptLine" FOREIGN KEY("lineId") REFERENCES "ReceiptLine" (id) ON DELETE CASCADE,
	CONSTRAINT "fk_GiftLine_deletedById_User" FOREIGN KEY("deletedById") REFERENCES "User" (id)
)
 WITHOUT ROWID"""
INDEXES = (
    'CREATE INDEX "ix_ReceiptLine_receiptId" ON "ReceiptLine" ("receiptId", position)',
    'CREATE INDEX "ix_ReceiptLine_splitId" ON "ReceiptLine" ("splitId")',
    'CREATE INDEX "ix_GiftLine_lineId" ON "GiftLine" ("lineId")',
    'CREATE UNIQUE INDEX "ux_GiftLine_giftId_lineId" ON "GiftLine" ("giftId", "lineId") WHERE NOT deleted',
)


def _add_column(conn, table: str, after: str, column: str) -> None:
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).scalar_one()
    if sql.count(after) != 1:
        raise RuntimeError(f"{table}: unexpected declarations")
    stored = [
        r[1] for r in conn.exec_driver_sql(f'PRAGMA table_xinfo("{table}")').fetchall() if r[6] == 0
    ]
    indexes = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL",
        (table,),
    ).fetchall()
    head = f'CREATE TABLE "{table}" ('
    new = sql.replace(after, after + column)
    conn.exec_driver_sql(f'CREATE TABLE "_new_{table}" (' + new[len(head) :])
    listed = ", ".join(f'"{c}"' for c in stored)
    # The names come from sqlite_master, not from input.
    conn.exec_driver_sql(
        f'INSERT INTO "_new_{table}" ({listed}) SELECT {listed} FROM "{table}"'  # noqa: S608
    )
    conn.exec_driver_sql(f'DROP TABLE "{table}"')
    conn.exec_driver_sql(f'ALTER TABLE "_new_{table}" RENAME TO "{table}"')
    for (index_sql,) in indexes:
        conn.exec_driver_sql(index_sql)


def upgrade() -> None:
    conn = op.get_bind()
    _add_column(conn, *TAX)
    conn.exec_driver_sql(LINES)
    conn.exec_driver_sql(GIFT_LINES)
    for sql in INDEXES:
        conn.exec_driver_sql(sql)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
