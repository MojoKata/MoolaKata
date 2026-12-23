"""Link sync's core (requirements S11.4, S11.7.1; docs/schema.md §8.6; link-protocol.md §4.4).

Every table that crosses a link gets `changeSeq`, the data version its row's last write moved
it to, and an index on it; the rows already there take the version as it stands, so the first
change after it sends them. The triggers that stamp it are made after every migration.

Revision: 0096
Follows: 0095
"""

from alembic import op

revision = "0096"
down_revision = "0095"
branch_labels = None
depends_on = None

STAMPED = (
    "Account", "Anchor", "Budget", "BudgetAccount", "BudgetLeaveOuts", "BudgetLine",
    "BudgetMove", "BudgetReview", "Category", "Contribution", "CorporateAction", "Donation",
    "EducationPlan", "EstimatedPayment", "Filing", "Gift", "GiftBudget", "GiftPersons",
    "GiftPlan", "GiftPlanGivers", "GiftPlanReceivers", "GiftReceivers", "GivingPlan", "Holding",
    "HoldingCheck", "Improvement", "Instrument", "Item", "ItemValuation", "Loan", "Lot",
    "LotPick", "OptionContract", "Organisation", "PayoffPlan", "Person", "Portfolio",
    "PortfolioAccounts", "Price", "QualifiedExpense", "Receipt", "ReceiptLink", "ReceiptTags",
    "Reconciliation", "Reimbursement", "Relationship", "ResidencePeriod", "Split", "Strategy",
    "StrategyLeg", "Tag", "TaxBook", "TaxBookAccount", "TaxBookChange", "TaxBookDependent",
    "TaxBookFiler", "TaxDependentAccounts", "TaxDocument", "Transaction", "TransactionTags",
    "TransferMatch", "TypedPrice",
)  # fmt: skip


STAMP = '"changeSeq" INTEGER DEFAULT 0 NOT NULL'
LINK = (
    '"pendingUpTo" INTEGER',
    '"pullCursor" TEXT',
    '"syncFrom" TEXT',
    '"syncFileBytes" INTEGER',
    '"syncFileBytesTotal" INTEGER',
)
SENT = (
    "stamp INTEGER",
    "day TEXT",
    '"pendingHash" TEXT',
    '"pendingStamp" INTEGER',
    '"pendingDay" TEXT',
    '"pendingUpTo" INTEGER',
)


def _add_columns(conn, table: str, columns: tuple[str, ...]) -> None:
    """The table made again with `columns` after its last column, as the declarations write
    them, its rows and indexes kept."""
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).scalar_one()
    at = "\n\tCONSTRAINT"
    if at not in sql:
        raise RuntimeError(f"{table}: unexpected declarations")
    stored = [
        r[1] for r in conn.exec_driver_sql(f'PRAGMA table_xinfo("{table}")').fetchall() if r[6] == 0
    ]
    indexes = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL",
        (table,),
    ).fetchall()
    head = f'CREATE TABLE "{table}" ('
    added = "".join(f"\n\t{c}, " for c in columns)
    new = sql.replace(at, added + at, 1)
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
    now = conn.exec_driver_sql(
        "SELECT version FROM \"DataVersion\" WHERE name = 'figures'"
    ).scalar()
    for t in STAMPED:
        _add_columns(conn, t, (STAMP,))
        if now:
            conn.exec_driver_sql(f'UPDATE "{t}" SET "changeSeq" = ?', (now,))  # noqa: S608
        conn.exec_driver_sql(f'CREATE INDEX "ix_{t}_changeSeq" ON "{t}" ("changeSeq")')
    link_columns(conn)


def link_columns(conn) -> None:
    """What a link keeps of a change either way (link-protocol.md §4.4): as the sender, the
    `upTo` the peer last took and the one waiting for it to say it has it; as the receiver, the
    `upTo` it last took whole and the cursor of a change under way, so a restart carries on
    from it; and how far a change has come, in records and file bytes beside its dates
    (S11.7.1). What was sent of each document, total and file keeps its stamp, and what waits
    to count as sent until the peer has it (link-protocol.md §4.4.5); what was sent before is
    sent again."""
    for sql in (
        'ALTER TABLE "Link" RENAME COLUMN "sentSeq" TO "sentUpTo"',
        'ALTER TABLE "Link" RENAME COLUMN "gotSeq" TO "gotUpTo"',
        'ALTER TABLE "Link" RENAME COLUMN "syncBytes" TO "syncRecords"',
        'ALTER TABLE "Link" RENAME COLUMN "syncTotal" TO "syncRecordsTotal"',
        'UPDATE "Link" SET "sentUpTo" = 0, "gotUpTo" = 0, "needsFull" = 1',
        'DELETE FROM "LinkSent"',
    ):
        conn.exec_driver_sql(sql)
    _add_columns(conn, "Link", LINK)
    _add_columns(conn, "LinkSent", SENT)


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
