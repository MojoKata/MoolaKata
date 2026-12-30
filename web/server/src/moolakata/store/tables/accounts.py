"""Accounts, transactions, categories, instruments, lots, imports and reconciliation
(requirements S1, S2, S7.2)."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Text,
    text,
)

from ... import palette
from ..sortings import folded
from ..types import Cents, Day, Dec, UtcTimestamp
from ._base import AllOf, Seen, Via, done_by, pairs, record, unique_live, versioned

ACCOUNT_TYPES = (
    "checking",
    "savings",
    "money-market",
    "cd",
    "cash",
    "payment-app",
    "credit-card",
    "brokerage",
    "ira",
    "roth-ira",
    "401k",
    "403b",
    "457b",
    "hsa",
    "mortgage",
    "heloc",
    "auto-loan",
    "student-loan",
    "personal-loan",
    "loan",
    "529",
    "daf",
    "crypto-exchange",
    "crypto-wallet",
    "precious-metals",
    "collectibles",
    "real-estate",
    "vehicle",
    "other-asset",
)
LOT_METHODS = ("fifo", "lifo", "hifo", "specific", "average")
TXN_KINDS = (
    "deposit",
    "withdrawal",
    "interest",
    "dividend",
    "fee",
    "transfer",
    "adjustment",
    "buy",
    "sell",
    "reinvest",
    "capital-gain",
    "return-of-capital",
    "transfer-in",
    "transfer-out",
    "split",
    # Options (S3.2): the four opening and closing trades, expiry, assignment and exercise.
    "buy-to-open",
    "sell-to-open",
    "buy-to-close",
    "sell-to-close",
    "expire",
    "assign",
    "exercise",
    # An adjusted contract (S3.10): the lots of one carried to the other, nothing sold. A pair
    # linked by transferId: on the old contract, then on the new with the ratio of contracts.
    "option-adjust",
    # Corporate actions that move lots between instruments (S2.4), pairs in the same way.
    "symbol-change",
    "spin-off",
    "merger",
    # Income kinds (S8.5): foreign tax a fund paid, and crypto received as income.
    "foreign-tax",
    "reward",
)
INSTRUMENT_CLASSES = (
    "cash",
    "equity",
    "etf",
    "mutual-fund",
    "money-market",
    "bond",
    "option",
    "crypto",
    "metal",
    "other",
)


def _in(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    # Run only at import, declaring the tables, so a mutation can't change it in force; what
    # it builds is tested (test_store_tables_accounts.py: each column's values, its CHECK's
    # name, and the database's own).
    listed = ", ".join(f"'{v}'" for v in values)  # pragma: no mutate
    return CheckConstraint(f'"{column}" IN ({listed})', name=name)  # pragma: no mutate


Category = record(
    "Category",
    "Cat",
    Column("parentId", Text, ForeignKey("Category.id")),
    Column("name", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("taxTag", Text),
    # Shipped categories carry a key, so a later release can find and correct them.
    Column("builtIn", Text),
    Column("createdById", Text, ForeignKey("User.id"), nullable=False),
    # Keep documents for so many years after their record ended (S14.10.1.1); none: for ever,
    # or a subcategory takes its parent's.
    Column("keepDocumentsYears", Integer),
    _in("kind", ("expense", "income", "savings", "transfer"), "kind"),
    CheckConstraint(
        '"keepDocumentsYears" IS NULL OR "keepDocumentsYears" >= 1', name="keep_documents_years"
    ),
    seen=Seen.household(creates="anyone"),
    sortings={"default": (folded("name"), "id"), "oldest first": ("createdAt", "id")},
)
unique_live(Category, "parentId", "name")

Account = record(
    "Account",
    "Acct",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("name", Text, nullable=False),
    Column("type", Text, nullable=False),
    Column("institution", Text),
    Column("mask", Text),
    # The day it closed (S1.2): it counts in figures up to that day and stays for history
    # and taxes; none while open. Deleting is a correction, not a close (R3.10).
    Column("closedOn", Day),
    Column("notes", Text),
    Column("keptBy", Text, nullable=False, server_default=text("'[\"manual\"]'")),
    Column("lotMethod", Text, nullable=False, server_default=text("'fifo'")),
    Column("countInNetWorth", Boolean, nullable=False, server_default=text("1")),
    # A typed balance before the first transaction. Without one, the opening balance is worked
    # out from the earliest balance the institution reported, and marked as a stand-in (R3.2).
    Column("openingBalance", Cents),
    Column("openingDate", Day),
    # How often its institution issues statements (S1.11.7); none set: the type's default.
    Column("statementInterval", Text),
    # A learned interval the owner dismissed, so it isn't proposed again.
    Column("statementIntervalDismissed", Text),
    # Sync using MoolaKata Connector (S18.6.2): the owner's Connection that keeps this account
    # current, and which of its institution accounts this is (as the driver names it). The
    # key is cleared when the Connection goes: its sync turns off (schema.md §6.4).
    Column("connectionId", Text, ForeignKey("Connection.id")),
    Column("syncAccount", Text),
    # A savings or money-market account's limit on withdrawals a month, the bank's (S1.2).
    Column("withdrawalsAMonth", Integer),
    # An HSA's coverage, self-only or family, which its yearly limit is (S8.6); none: unset.
    Column("hsaCoverage", Text),
    # A wallet account's watch-only wallet on its Bitcoin node (S1.6.2.3): `moolakata-` and a
    # random name, never the id, which tells when it was made (schema.md §2). Made with its
    # keys, and kept with the account, so the node's wallet is read again under it.
    Column("bitcoinNodeWallet", Text),
    _in("type", ACCOUNT_TYPES, "type"),
    _in("lotMethod", LOT_METHODS, "lot_method"),
    CheckConstraint("mask IS NULL OR (length(mask) = 4 AND mask GLOB '[0-9]*')", name="mask"),
    CheckConstraint(
        '"statementInterval" IS NULL OR '
        "\"statementInterval\" IN ('monthly', 'quarterly', 'yearly', 'none')",
        name="statement_interval",
    ),
    CheckConstraint(
        "\"hsaCoverage\" IS NULL OR \"hsaCoverage\" IN ('self', 'family')", name="hsa_coverage"
    ),
    Index("ix_Account_ownerId", "ownerId"),
    seen=Seen.root(
        "account",
        "AcShr",
        settings=(
            "lotMethod",
            "keptBy",
            "closedOn",
            "countInNetWorth",
            "name",
            "institution",
            "mask",
            "statementInterval",
            "statementIntervalDismissed",
            "connectionId",
            "syncAccount",
            "withdrawalsAMonth",
            "hsaCoverage",
        ),
    ),
    sortings={"default": (folded("name"), "id"), "oldest first": ("createdAt", "id")},
)
# One node wallet per account, deleted ones' too: the node keeps a deleted account's wallet, so
# no other account is ever read under its name (S1.6.2.3).
Index(
    "ux_Account_bitcoinNodeWallet",
    Account.c.bitcoinNodeWallet,
    unique=True,
    sqlite_where=text('"bitcoinNodeWallet" IS NOT NULL'),
)

Instrument = record(
    "Instrument",
    "Instr",
    Column("symbol", Text, nullable=False),
    Column("name", Text),
    Column("instrumentClass", Text, nullable=False),
    Column("cusip", Text),
    # Since when the refreshes have found that every enabled source serving its class, asked
    # for it, answered without a price, while none was stored (S4.2.2); cleared by its first
    # close. The price refresh's own, watched by none (schema.md §2).
    Column("priceMissedAt", UtcTimestamp, info=versioned(None)),
    _in("instrumentClass", INSTRUMENT_CLASSES, "instrument_class"),
    seen=Seen.household(creates="code"),  # as files and typed trades name them
    sortings={"default": ("symbol", "id")},
)
# A coin and a listed share may share a ticker (SOL, LINK): a symbol is one instrument among the
# coins and one among the rest (S2.1).
Index(
    "ux_Instrument_symbol",
    Instrument.c.symbol,
    text("\"instrumentClass\" = 'crypto'"),
    unique=True,
    sqlite_where=text("NOT deleted"),
)

ImportMapping = record(
    "ImportMapping",
    "Map",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("institution", Text, nullable=False),
    Column("columns", Text, nullable=False),
    seen=Seen.rule(),
    sortings={"default": (folded("institution"), "id")},
)
unique_live(ImportMapping, "ownerId", "institution")

# A user's categorization and payee rules (S2.7), in order: what a transaction must match
# (its payee as written, by text or `re:`, and an amount range, a direction and an account
# when given), and what the rule sets (a category, a payee shown, tags).
Rule = record(
    "Rule",
    "Rule",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("position", Integer, nullable=False),
    Column("payeeMatch", Text, nullable=False),
    Column("amountMin", Cents),
    Column("amountMax", Cents),
    Column("direction", Text, nullable=False, server_default=text("'any'")),
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE")),
    Column("categoryId", Text, ForeignKey("Category.id")),
    Column("payee", Text),
    CheckConstraint("direction IN ('any', 'in', 'out')", name="direction"),
    Index("ix_Rule_owner", "ownerId", "position"),
    seen=Seen.per_user("ownerId"),
    sortings={"default": ("position", "createdAt", "id")},
)

# The tags a rule sets on what it matches: its owner's private ones and public ones (Tag).
RuleTags = pairs(
    "RuleTags",
    Column("ruleId", Text, ForeignKey("Rule.id", ondelete="CASCADE"), nullable=False),
    Column("tagId", Text, ForeignKey("Tag.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("ruleId", "tagId"),
    sortings={"default": ("createdAt", "ruleId", "tagId")},
)

# What statement import has learned of one institution's layout (S1.3.3): which section
# heading means money in or out, and descriptions that are never transactions.
StatementLayout = record(
    "StatementLayout",
    "Lyout",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("institution", Text, nullable=False),
    Column("layout", Text, nullable=False, server_default=text("'{}'")),
    seen=Seen.rule(),
    sortings={"default": (folded("institution"), "id")},
)
unique_live(StatementLayout, "ownerId", "institution")

Import = record(
    "Import",
    "Imprt",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("userId", Text, ForeignKey("User.id"), nullable=False),
    Column("format", Text, nullable=False),
    Column("fileName", Text, nullable=False),
    Column("fileHash", Text, nullable=False),
    Column("coveredFrom", Day),
    Column("coveredTo", Day),
    Column("added", Integer, nullable=False, server_default=text("0")),
    Column("matched", Integer, nullable=False, server_default=text("0")),
    Column("changed", Integer, nullable=False, server_default=text("0")),
    # kept: a statement kept without reading (S1.3.3.6), its period recorded, nothing added.
    _in("format", ("ofx", "csv", "statement", "kept"), "format"),
    Index("ix_Import_accountId", "accountId"),
    seen=Seen.child("accountId"),
    sortings={"default": ("-createdAt", "-id"), "oldest first": ("createdAt", "id")},
)

# A loan's row an import left out, dated before the loan starts (S1.9.3), with why: kept until
# it is added, once the start is on or before it, or left out for good (deleted).
ImportLeftOut = record(
    "ImportLeftOut",
    "ImpLO",
    Column("importId", Text, ForeignKey("Import.id", ondelete="CASCADE"), nullable=False),
    Column("date", Day, nullable=False),
    Column("kind", Text, nullable=False),
    Column("amount", Cents, nullable=False),
    Column("payee", Text),
    Column("memo", Text),
    Column("fitId", Text),
    Column("reason", Text, nullable=False),
    Index("ix_ImportLeftOut_importId", "importId"),
    seen=Seen.child("importId"),
    sortings={"default": ("createdAt", "id")},
)

# A corporate action on a holding (S2.4): a split, a symbol change, a spin-off or a merger, as
# typed; the transactions that reshape or move its lots are made from it, and go with it.
CorporateAction = record(
    "CorporateAction",
    "CorpA",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("instrumentId", Text, ForeignKey("Instrument.id"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("date", Day, nullable=False),
    Column("ratio", Dec),  # new shares for each one held
    Column("newSymbol", Text),
    Column("basisShare", Dec),  # a spin-off: the percent of basis that moves
    Column("cashPerShare", Cents),  # a merger's cash for each share held
    Column("newPrice", Dec),  # a new share's price that day, for a merger's cash
    Column("createdById", Text, ForeignKey("User.id"), nullable=False),
    _in("kind", ("split", "symbol-change", "spin-off", "merger"), "kind"),
    Index("ix_CorporateAction_accountId", "accountId"),
    seen=Seen.child("accountId"),
    sortings={"default": ("date", "createdAt", "id")},
)

Transaction = record(
    "Transaction",
    "Txn",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("date", Day, nullable=False),
    Column("kind", Text, nullable=False),
    # The cash effect on the account: + in, − out.
    Column("amount", Cents, nullable=False),
    Column("payee", Text),
    Column("payeeRaw", Text),
    Column("memo", Text),
    Column("categoryId", Text, ForeignKey("Category.id")),
    Column("instrumentId", Text, ForeignKey("Instrument.id")),
    Column("quantity", Dec),
    Column("price", Dec),
    Column("fees", Cents),
    Column("dividendType", Text),
    Column("splitRatio", Dec),
    Column("lotMethod", Text),
    Column("contributionYear", Integer),
    Column("contributionSource", Text),
    # The other half of a matched transfer (S1.7).
    Column("transferId", Text, ForeignKey("Transaction.id")),
    Column("importId", Text, ForeignKey("Import.id")),
    Column("fitId", Text),
    Column("runningBalance", Cents),
    Column("amountWas", Cents),
    Column("duplicateAnswer", Text),
    Column("cleared", Boolean, nullable=False, server_default=text("0")),
    Column("reconciliationId", Text, ForeignKey("Reconciliation.id")),
    # Assignment and exercise (S3.4): a stock sale's proceeds take the option's premium (an
    # assigned call's credit added, an exercised put's premium taken off), and the stock trade
    # names the option's assignment or exercise it came from.
    Column("proceedsAdjustment", Cents),
    Column("optionTransactionId", Text, ForeignKey("Transaction.id")),
    Column("createdById", Text, ForeignKey("User.id"), nullable=False),
    # A bitcoin transaction the explorer or node no longer has (S1.6.2.7): marked once two
    # reads in a row miss it (the first miss is kept), until its owner keeps or deletes it;
    # one kept is never marked again.
    Column("offChainAt", UtcTimestamp),
    Column("offChainMissedAt", UtcTimestamp),
    Column("offChainKeptAt", UtcTimestamp),
    # A bitcoin transaction's moment, its confirming block's time (S1.6.2.6.1), on its transfer
    # row: its date is that moment's day in the time zone in effect for its owner then, and a
    # correction of that time zone dates it again from it.
    Column("confirmedAt", UtcTimestamp),
    # Spending to be paid back (S2.9): how much, and by whom; the paybacks are Reimbursements.
    Column("reimbursable", Cents),
    Column("owedBy", Text),
    # A contribution to a traditional IRA (S8.6): deductible or not, a nullable boolean, null
    # until decided; only such a contribution has one, or each of its splits does.
    Column("deductible", Boolean),
    # The corporate action it was made from (S2.4), deleted with it.
    Column("corporateActionId", Text, ForeignKey("CorporateAction.id")),
    # A typed reinvestment's income row names the reinvestment it came with (S2.4.8, S2.5): it
    # changes with it, and deleting either deletes both.
    Column("reinvestmentId", Text, ForeignKey("Transaction.id")),
    _in("kind", TXN_KINDS, "kind"),
    CheckConstraint(
        '"dividendType" IS NULL OR "dividendType" IN (\'ordinary\', '
        "'qualified', 'capital-gain', 'return-of-capital')",
        name="dividend_type",
    ),
    CheckConstraint(
        "\"lotMethod\" IS NULL OR \"lotMethod\" IN ('fifo', 'lifo', 'hifo', 'specific', 'average')",
        name="lot_method",
    ),
    # A sale, and shares moved out, carry the method in force when made (S2.3).
    CheckConstraint(
        "\"lotMethod\" IS NOT NULL OR kind NOT IN ('sell', 'transfer-out')", name="sale_method"
    ),
    CheckConstraint(
        '"contributionSource" IS NULL OR "contributionSource" IN '
        "('employee', 'employer', 'rollover', 'conversion')",
        name="contribution_source",
    ),
    CheckConstraint(
        '"duplicateAnswer" IS NULL OR "duplicateAnswer" = \'both-real\'', name="duplicate_answer"
    ),
    Index("ix_Transaction_account_date", "accountId", "date"),
    Index("ix_Transaction_corporateActionId", "corporateActionId"),
    Index("ix_Transaction_instrument", "instrumentId"),
    Index("ix_Transaction_reinvestmentId", "reinvestmentId"),
    seen=Seen.child("accountId"),
    sortings={
        "default": ("-date", "-createdAt", "-id"),
        "oldest first": ("date", "createdAt", "id"),
        "by amount": ("amount", "id"),
        "by amount, largest first": ("-amount", "-id"),
        "by payee": (folded("payee"), "id"),
        "by payee, Z to A": (folded("-payee"), "-id"),
        # In the order they were made: an action's (S2.4).
        "as made": ("createdAt", "id"),
        # Deleted ones first, so a live one with the same identity, read after, is the one
        # an import finds (S1.3).
        "deleted first": ("-deleted", "date", "createdAt", "id"),
    },
)
unique_live(Transaction, "accountId", "fitId")

Split = record(
    "Split",
    "Split",
    Column("transactionId", Text, ForeignKey("Transaction.id", ondelete="CASCADE"), nullable=False),
    Column("categoryId", Text, ForeignKey("Category.id")),
    Column("amount", Cents, nullable=False),
    Column("memo", Text),
    Column("reimbursable", Cents),  # as a transaction's (S2.9)
    Column("owedBy", Text),
    Column("deductible", Boolean),  # as a transaction's (S8.6)
    # Where it stands among its transaction's parts: the order they were added in, which a
    # save's parts keep (S2.6), so the parts come back as they were typed.
    Column("position", Integer, nullable=False),
    Index("ix_Split_transactionId", "transactionId"),
    seen=Seen.child("transactionId"),
    # The latest part first: where a document line's description last went (S9.8.9.4.1).
    sortings={"default": ("position", "id"), "latest first": ("-createdAt", "-id")},
)

# A deposit paired with reimbursable spending, or one split of it (S2.9): how much of the
# deposit pays that spending back. One deposit can pay back several.
Reimbursement = record(
    "Reimbursement",
    "Rmbrs",
    Column("spendingId", Text, ForeignKey("Transaction.id", ondelete="CASCADE"), nullable=False),
    Column("splitId", Text, ForeignKey("Split.id", ondelete="CASCADE")),
    Column("paybackId", Text, ForeignKey("Transaction.id", ondelete="CASCADE"), nullable=False),
    Column("amount", Cents, nullable=False),
    Column("createdById", Text, ForeignKey("User.id"), nullable=False),
    CheckConstraint("amount > 0", name="amount"),
    Index("ix_Reimbursement_spendingId", "spendingId"),
    Index("ix_Reimbursement_paybackId", "paybackId"),
    # A side gone, or one the caller can't read, is named at its field (S2.9.2).
    seen=Seen.rule(
        creates=AllOf(
            (
                Via("spendingId", missing=("not-found", "No such transaction.")),
                Via("paybackId", missing=("not-found", "No such deposit.")),
            )
        )
    ),
    sortings={"default": ("createdAt", "id")},
)

# A tag (S2.6.1): public, the household's, or private, its user's alone. `ownerId` is a public
# tag's maker and a private one's user; transactions, documents and the tags a rule sets refer to
# it, so a rename reaches them all. Its color is a key of the palette (S2.6.1.5.1, S12.8.1). A
# private tag's name is once its user's, a public one's once the household's.
Tag = record(
    "Tag",
    "Tag",
    Column("ownerId", Text, ForeignKey("User.id", ondelete="CASCADE"), nullable=False),
    Column("name", Text, nullable=False),
    Column("public", Boolean, nullable=False, server_default=text("0")),
    Column("color", Text, nullable=False, server_default=text("'c1'")),
    CheckConstraint(palette.among("color"), name="color"),
    seen=Seen.rule(creates="anyone"),
    sortings={"default": ("name", "id")},
)
Index(
    "ux_Tag_ownerId_name",
    Tag.c.ownerId,
    Tag.c.name,
    unique=True,
    sqlite_where=text("NOT deleted AND NOT public"),
)
Index("ux_Tag_name", Tag.c.name, unique=True, sqlite_where=text("NOT deleted AND public"))

# A transaction tagged: a public tag seen by all who see it, a private one by its user (S2.6.1).
TransactionTags = pairs(
    "TransactionTags",
    Column("transactionId", Text, ForeignKey("Transaction.id", ondelete="CASCADE"), nullable=False),
    Column("tagId", Text, ForeignKey("Tag.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("transactionId", "tagId"),
    Index("ix_TransactionTags_tag", "tagId"),
    sortings={"default": ("createdAt", "transactionId", "tagId")},
)

Lot = record(
    "Lot",
    "Lot",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("instrumentId", Text, ForeignKey("Instrument.id"), nullable=False),
    # The buy, transfer in or other transaction that made it: value arrives with the money
    # that moved it in (S2.2, S5.2). A lot standing in for missing history is the replay's,
    # from a holding snapshot, never a row.
    Column("transactionId", Text, ForeignKey("Transaction.id", ondelete="CASCADE"), nullable=False),
    Column("acquiredOn", Day, nullable=False),
    Column("quantity", Dec, nullable=False),
    Column("costBasis", Cents),
    # Marked missing exactly when it has no cost (S2.2).
    Column("basisMissing", Boolean, nullable=False, server_default=text("0")),
    # Shares moved in whose day bought isn't known yet: `acquiredOn` is the day they arrived,
    # their term unknown until it is typed (S2.2).
    Column("acquiredMissing", Boolean, nullable=False, server_default=text("0")),
    CheckConstraint('"basisMissing" = ("costBasis" IS NULL)', name="basis"),
    Index("ix_Lot_account_instrument", "accountId", "instrumentId"),
    seen=Seen.child("accountId"),
    sortings={"default": ("acquiredOn", "createdAt", "id")},
)

LotPick = record(
    "LotPick",
    "LotPk",
    Column("saleId", Text, ForeignKey("Transaction.id", ondelete="CASCADE"), nullable=False),
    Column("lotId", Text, ForeignKey("Lot.id", ondelete="CASCADE"), nullable=False),
    Column("quantity", Dec, nullable=False),
    seen=Seen.child("lotId"),
    sortings={"default": ("createdAt", "id")},
)
unique_live(LotPick, "saleId", "lotId")

Holding = record(
    "Holding",
    "Hold",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("instrumentId", Text, ForeignKey("Instrument.id"), nullable=False),
    Column("asOf", Day, nullable=False),
    Column("quantity", Dec, nullable=False),
    Column("marketValue", Cents),
    Column("importId", Text, ForeignKey("Import.id")),
    Index("ix_Holding_account_asOf", "accountId", "asOf"),
    seen=Seen.child("accountId"),
    sortings={"default": ("asOf", "createdAt", "id")},
)

Anchor = record(
    "Anchor",
    "Anchr",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("date", Day, nullable=False),
    Column("balance", Cents, nullable=False),
    Column("source", Text, nullable=False),
    Column("importId", Text, ForeignKey("Import.id")),
    Column("note", Text),
    Column("createdById", Text, ForeignKey("User.id"), nullable=False),
    # statement-value: a brokerage statement's ending value, cash and holdings together,
    # checked against the account's value rather than its cash (S1.3.3.8.1).
    _in("source", ("running-balance", "ofx", "statement", "typed", "statement-value"), "source"),
    Index("ix_Anchor_account_date", "accountId", "date"),
    seen=Seen.child("accountId"),
    sortings={
        "default": ("date", "createdAt", "id"),
        "newest first": ("-date", "-createdAt", "-id"),
    },
)

# A bitcoin transfer out of one of the owner's accounts and in to another, proposed as a pair
# (S1.7.1); once confirmed, the coins arrive with the lots they left with.
TransferMatch = record(
    "TransferMatch",
    "XfrMt",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("outId", Text, ForeignKey("Transaction.id", ondelete="CASCADE"), nullable=False),
    Column("inId", Text, ForeignKey("Transaction.id", ondelete="CASCADE"), nullable=False),
    Column("state", Text, nullable=False, server_default=text("'proposed'")),
    _in("state", ("proposed", "confirmed", "rejected"), "state"),
    Index("ix_TransferMatch_owner", "ownerId", "state"),
    seen=Seen.rule(),
    sortings={"default": ("createdAt", "id")},
)
unique_live(TransferMatch, "outId", "inId")

# A position as a brokerage statement shows it on its last day (S1.3.3.8.2): checked against
# what MoolaKata holds then, never written over the lots.
HoldingCheck = record(
    "HoldingCheck",
    "HdChk",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("importId", Text, ForeignKey("Import.id")),
    Column("asOf", Day, nullable=False),
    Column("instrumentId", Text, ForeignKey("Instrument.id")),  # none: not matched
    Column("label", Text, nullable=False),  # as the statement names it
    Column("quantity", Dec),
    Column("price", Dec),
    Column("marketValue", Cents),
    Column("costBasis", Cents),
    Column("cash", Boolean, nullable=False, server_default=text("0")),
    Index("ix_HoldingCheck_account_asOf", "accountId", "asOf"),
    seen=Seen.child("accountId"),
    sortings={"default": ("asOf", "cash", folded("label"), "id")},
)

Reconciliation = record(
    "Reconciliation",
    "Recon",
    Column("accountId", Text, ForeignKey("Account.id", ondelete="CASCADE"), nullable=False),
    Column("statementDate", Day, nullable=False),
    Column("statementBalance", Cents, nullable=False),
    Column("finishedAt", UtcTimestamp),
    Column("finishedById", Text, ForeignKey("User.id")),
    done_by("finishedAt", "finishedById", "finished_by"),
    seen=Seen.child("accountId"),
    sortings={"default": ("statementDate", "id")},
)
