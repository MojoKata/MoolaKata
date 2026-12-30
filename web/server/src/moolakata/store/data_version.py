"""The data version (docs/schema.md §8): one number in the database that every write to a table
figures are worked out from moves on, by a trigger, inside the writing transaction.

A reader reads it in its own transaction, so it is the version of exactly the data the reader
sees (SQLite gives a transaction one snapshot): a write that hasn't committed hasn't moved it
for anyone else, and one that has is in the reader's data and its version alike. Figures kept
under it (a budget's months, S7.3.10) are never older than the data they say they are from.

Every table is an input unless it declares why it isn't (`not_figures` on `exception()`), so a
table added later is watched without anyone remembering to: leaving one out costs only speed.
The triggers are generated from the declarations and made again at every start and migration,
as the views are.

Every table that crosses a link (`CROSSES`, requirements S11.3.1) also carries `changeSeq`: the
version its row's last write moved it to, set by the same triggers in the same transaction, so a
link finds what changed by it (schema.md §8.6, S11.4.1).
"""

from sqlalchemy import Column, Connection, Index, Integer, MetaData, Table, text
from sqlalchemy.orm import Session

TABLE = "DataVersion"
ROW = "figures"
PREFIX = "dataVersion_"
OPS = ("INSERT", "UPDATE", "DELETE")


STAMP = "changeSeq"

# The tables whose rows cross a link (requirements S11.3.1, link-protocol.md §6), each stamped
# with `changeSeq`. A table no kind sends needs none; one listed that a kind doesn't send costs
# only its index. Never a wallet's keys or addresses, rules, imports or connections (S11.5.2).
CROSSES = frozenset(
    {
        # an account and what it holds (link-protocol.md §6, `account`)
        "Account",
        "Anchor",
        "Category",
        "Contribution",
        "CorporateAction",
        "EducationPlan",
        "Holding",
        "HoldingCheck",
        "Improvement",
        "Instrument",
        "Item",
        "ItemValuation",
        "Loan",
        "Lot",
        "LotPick",
        "OptionContract",
        "PayoffPlan",
        "Price",
        "QualifiedExpense",
        "Reconciliation",
        "Reimbursement",
        "ResidencePeriod",
        "Split",
        "Strategy",
        "StrategyLeg",
        "Tag",
        "Transaction",
        "TransactionTags",
        "TransferMatch",
        "TypedPrice",
        # documents and their tags (S11.5.1, S9.6.1)
        "Document",
        "DocumentLink",
        "DocumentTags",
        # a person (`person`)
        "Person",
        "Relationship",
        # a gift plan (`gift-plan`)
        "Gift",
        "GiftBudget",
        "GiftPersons",
        "GiftPlan",
        "GiftPlanGivers",
        "GiftPlanReceivers",
        "GiftReceivers",
        # a portfolio (`portfolio`)
        "Portfolio",
        "PortfolioAccounts",
        # a budget (`budget`)
        "Budget",
        "BudgetAccount",
        "BudgetLeaveOuts",
        "BudgetLine",
        "BudgetMove",
        "BudgetReview",
        # a tax book (`tax-book`)
        "EstimatedPayment",
        "Filing",
        "TaxBook",
        "TaxBookAccount",
        "TaxBookChange",
        "TaxBookDependent",
        "TaxBookFiler",
        "TaxDependentAccounts",
        "TaxDocument",
        # a giving plan (`giving-plan`)
        "Donation",
        "GivingPlan",
        "Organization",
    }
)


def stamp_columns(metadata: MetaData) -> None:
    """`changeSeq` and its index on each table that crosses a link (schema.md §8.6): never
    shown, and set by the triggers alone, so no field's counter watches it (schema.md §2)."""
    for name in sorted(CROSSES):
        t = metadata.tables[name]
        if STAMP in t.c:
            continue
        col = Column(STAMP, Integer, nullable=False, server_default=text("0"))
        col.info["versioned"] = None
        t.append_column(col)
        Index(f"ix_{name}_{STAMP}", t.c[STAMP])


def stamped(metadata: MetaData) -> list[Table]:
    """The tables whose rows carry `changeSeq`."""
    return [t for t in inputs(metadata) if STAMP in t.c]


def inputs(metadata: MetaData) -> list[Table]:
    """The tables a write to which moves the version on: all but those declared otherwise."""
    return [t for t in metadata.sorted_tables if not t.info.get("notFigures")]


def trigger_name(table: str, op: str) -> str:
    return f"{PREFIX}{table}_{op.lower()}"


MOVE = f"UPDATE \"{TABLE}\" SET version = version + 1 WHERE name = '{ROW}';"


def _trigger(t: Table, op: str) -> str:
    """A table's trigger for one kind of write: the version moved on, and, on a table that
    crosses a link, the row written stamped with it (schema.md §8.6). The stamp is a write of
    `changeSeq` alone, which the update trigger doesn't watch (`UPDATE OF` every other
    column), so it moves nothing again."""
    head = f'CREATE TRIGGER "{trigger_name(t.name, op)}" AFTER {op}'
    stamps = STAMP in t.c and op != "DELETE"
    if stamps and op == "UPDATE":
        watched = ", ".join(f'"{c.name}"' for c in t.c if c.name != STAMP and not c.computed)
        head += f" OF {watched}"
    body = MOVE
    if stamps:
        match = " AND ".join(f'"{c.name}" = NEW."{c.name}"' for c in t.primary_key.columns)
        body += (
            f' UPDATE "{t.name}" SET "{STAMP}" = (SELECT version FROM "{TABLE}" '
            f"WHERE name = '{ROW}') WHERE {match};"
        )
    return f'{head} ON "{t.name}" BEGIN {body} END'


def create_all_sql(metadata: MetaData) -> list[str]:
    return [_trigger(t, op) for t in inputs(metadata) for op in OPS]


def drop_all_sql(connection: Connection) -> list[str]:
    rows = connection.exec_driver_sql(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE ? ESCAPE '\\'",
        (PREFIX.replace("_", "\\_") + "%",),
    ).fetchall()
    return [f'DROP TRIGGER IF EXISTS "{r[0]}"' for r in rows]


def sync(connection: Connection, metadata: MetaData) -> None:
    """Drop every generated trigger and make them again from the declarations; the row is made
    the first time."""
    for sql in drop_all_sql(connection):
        connection.exec_driver_sql(sql)
    for sql in create_all_sql(metadata):
        connection.exec_driver_sql(sql)
    connection.exec_driver_sql(
        f"INSERT OR IGNORE INTO \"{TABLE}\" (name, version) VALUES ('{ROW}', 0)"
    )


def read(s: Session) -> int:
    """The version of the data this session's transaction reads."""
    return s.execute(text(f"SELECT version FROM \"{TABLE}\" WHERE name = '{ROW}'")).scalar_one()


def read_only(s: Session) -> bool:
    """Whether the session's transaction is a read (`Database.read`): only a read's figures may
    be kept, since a write's could still be rolled back after its version was taken."""
    return s.connection().get_execution_options().get("mk_mode") == "read"
