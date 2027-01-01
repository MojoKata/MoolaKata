import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from ...ids import new_id
from . import Kept, Record, SoftDeleted, _now


@dataclass(kw_only=True, eq=False)
class Category(Record):
    id: str
    name: str
    kind: str
    parentId: str | None = None
    taxTag: str | None = None
    builtIn: str | None = None
    createdById: str
    keepDocumentsYears: int | None = None


@dataclass(kw_only=True, eq=False)
class Account(Record):
    id: str
    ownerId: str
    name: str
    type: str
    institution: str | None = None
    mask: str | None = None
    closedOn: dt.date | None = None
    notes: str | None = None
    keptBy: str = '["manual"]'
    lotMethod: str = "fifo"
    countInNetWorth: bool = True
    openingBalance: Decimal | None = None
    openingDate: dt.date | None = None
    statementInterval: str | None = None
    statementIntervalDismissed: str | None = None
    connectionId: str | None = None
    syncAccount: str | None = None
    withdrawalsAMonth: int | None = None
    hsaCoverage: str | None = None  # an HSA's: self or family (S8.6)
    bitcoinNodeWallet: str | None = None  # a wallet account's Bitcoin node wallet (S1.6.2.3)


@dataclass(kw_only=True, eq=False)
class Instrument(Record):
    id: str
    symbol: str
    instrumentClass: str
    name: str | None = None
    cusip: str | None = None
    priceMissedAt: dt.datetime | None = None


@dataclass(kw_only=True, eq=False)
class ImportMapping(Record):
    id: str
    ownerId: str
    institution: str
    columns: str


@dataclass(kw_only=True, eq=False)
class Rule(Record):
    id: str
    ownerId: str
    position: int
    payeeMatch: str
    amountMin: Decimal | None = None
    amountMax: Decimal | None = None
    direction: str = "any"
    accountId: str | None = None
    categoryId: str | None = None
    payee: str | None = None


@dataclass(kw_only=True, eq=False)
class StatementLayout(Record):
    id: str
    ownerId: str
    institution: str
    layout: str = "{}"


@dataclass(kw_only=True, eq=False)
class Import(Record):
    id: str
    accountId: str
    userId: str
    format: str
    fileName: str
    fileHash: str
    coveredFrom: dt.date | None = None
    coveredTo: dt.date | None = None
    added: int = 0
    matched: int = 0
    changed: int = 0


@dataclass(kw_only=True, eq=False)
class ImportLeftOut(Record):
    """A loan's row an import left out, dated before the loan starts (S1.9.3)."""

    id: str
    importId: str
    date: dt.date
    kind: str
    amount: Decimal
    reasonCode: str
    reasonText: str
    payee: str | None = None
    reasonValues: str = "{}"
    memo: str | None = None
    fitId: str | None = None


@dataclass(kw_only=True, eq=False)
class Transaction(Record):
    id: str
    accountId: str
    date: dt.date
    kind: str
    amount: Decimal
    payee: str | None = None
    payeeRaw: str | None = None
    memo: str | None = None
    categoryId: str | None = None
    instrumentId: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    fees: Decimal | None = None
    dividendType: str | None = None
    splitRatio: Decimal | None = None
    lotMethod: str | None = None
    contributionYear: int | None = None
    contributionSource: str | None = None
    transferId: str | None = None
    importId: str | None = None
    fitId: str | None = None
    runningBalance: Decimal | None = None
    amountWas: Decimal | None = None
    duplicateAnswer: str | None = None
    cleared: bool = False
    reconciliationId: str | None = None
    proceedsAdjustment: Decimal | None = None
    optionTransactionId: str | None = None
    createdById: str
    offChainAt: dt.datetime | None = None
    offChainMissedAt: dt.datetime | None = None
    offChainKeptAt: dt.datetime | None = None
    confirmedAt: dt.datetime | None = None  # a bitcoin transfer's moment (S1.6.2.6.1)
    reimbursable: Decimal | None = None
    owedBy: str | None = None
    deductible: bool | None = None  # a traditional IRA contribution's (S8.6); null: undecided
    corporateActionId: str | None = None
    reinvestmentId: str | None = None  # a typed reinvestment's income row's (S2.5)


@dataclass(kw_only=True, eq=False)
class CorporateAction(Record):
    id: str
    accountId: str
    instrumentId: str
    kind: str
    date: dt.date
    ratio: Decimal | None = None
    newSymbol: str | None = None
    basisShare: Decimal | None = None
    cashPerShare: Decimal | None = None
    newPrice: Decimal | None = None
    createdById: str


@dataclass(kw_only=True, eq=False)
class Split(Record):
    id: str
    transactionId: str
    amount: Decimal
    categoryId: str | None = None
    memo: str | None = None
    reimbursable: Decimal | None = None
    owedBy: str | None = None
    deductible: bool | None = None  # as a transaction's (S8.6)
    position: int = 0


@dataclass(kw_only=True, eq=False)
class Reimbursement(Record):
    id: str
    spendingId: str
    paybackId: str
    amount: Decimal
    splitId: str | None = None
    createdById: str


@dataclass(kw_only=True, eq=False)
class Tag(Record):
    """A tag (S2.6.1), public or private: transactions, documents and rules refer to it by its
    id. `ownerId` is a public tag's maker, a private one's user; `color` its key in the
    palette (S12.8.1)."""

    id: str
    ownerId: str
    name: str
    public: bool = False
    color: str = "c1"


@dataclass(kw_only=True, eq=False)
class TransactionTag(SoftDeleted):
    transactionId: str
    tagId: str
    createdAt: dt.datetime = field(default_factory=_now)
    deletedAt: dt.datetime | None = None
    deletedById: str | None = None


@dataclass(kw_only=True, eq=False)
class Lot(Record):
    id: str
    accountId: str
    instrumentId: str
    acquiredOn: dt.date
    quantity: Decimal
    transactionId: str  # the transaction that made it (S2.2): a lot never stands alone
    costBasis: Decimal | None = None
    basisMissing: bool = False
    acquiredMissing: bool = False  # shares moved in, the day bought not known yet (S2.2)


@dataclass(kw_only=True, eq=False)
class RuleTag(SoftDeleted):
    ruleId: str
    tagId: str
    createdAt: dt.datetime = field(default_factory=_now)


@dataclass(kw_only=True, eq=False)
class LotPick(Record):
    id: str = field(default_factory=lambda: new_id("LotPk"))
    saleId: str
    lotId: str
    quantity: Decimal


@dataclass(kw_only=True, eq=False)
class Holding(Record):
    id: str
    accountId: str
    instrumentId: str
    asOf: dt.date
    quantity: Decimal
    marketValue: Decimal | None = None
    importId: str | None = None


@dataclass(kw_only=True, eq=False)
class TransferMatch(Record):
    id: str
    ownerId: str
    outId: str
    inId: str
    state: str = "proposed"


@dataclass(kw_only=True, eq=False)
class HoldingCheck(Record):
    id: str
    accountId: str
    asOf: dt.date
    label: str
    importId: str | None = None
    instrumentId: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    marketValue: Decimal | None = None
    costBasis: Decimal | None = None
    cash: bool = False


@dataclass(kw_only=True, eq=False)
class Anchor(Record):
    id: str
    accountId: str
    date: dt.date
    balance: Decimal
    source: str
    importId: str | None = None
    note: str | None = None
    createdById: str


@dataclass(kw_only=True, eq=False)
class Reconciliation(Record):
    id: str
    accountId: str
    statementDate: dt.date
    statementBalance: Decimal
    finishedAt: dt.datetime | None = None
    finishedById: str | None = None


@dataclass(kw_only=True, eq=False)
class Loan(Record):
    id: str
    accountId: str
    principal: Decimal
    startDate: dt.date
    termMonths: int
    rate: Decimal
    method: str = "amortized"
    payment: Decimal | None = None
    escrowTax: Decimal | None = None
    escrowInsurance: Decimal | None = None
    pmi: Decimal | None = None
    drawMonths: int | None = None
    resets: str = "[]"
    recasts: str = "[]"
    originalValue: Decimal | None = None
    points: Decimal | None = None  # a mortgage's, with their day and purpose (S1.9.1)
    pointsPaidOn: dt.date | None = None
    pointsPurpose: str | None = None
    securedById: str | None = None
    budgetCounting: str = "split"
    budgetCategoryId: str | None = None
    # The categories a split payment's parts count in (S1.9.7.1).
    interestCategoryId: str | None = None
    escrowCategoryId: str | None = None
    pmiCategoryId: str | None = None
    feesCategoryId: str | None = None
    principalCategoryId: str | None = None
    paymentsMode: str | None = None  # None: Automatic (S1.9.3)


@dataclass(kw_only=True, eq=False)
class PayoffPlan(Record):
    id: str
    accountId: str
    name: str
    inputs: str
    following: bool = False
    followingSince: dt.date | None = None
    createdById: str


@dataclass(kw_only=True, eq=False)
class OptionContract(Record):
    id: str
    instrumentId: str
    underlyingId: str
    right: str
    strike: Decimal
    expiry: dt.date
    multiplier: int = 100
    root: str | None = None
    deliverable: str | None = None
    deliverableCash: Decimal | None = None


@dataclass(kw_only=True, eq=False)
class Strategy(Record):
    id: str
    accountId: str
    underlyingId: str
    openedOn: dt.date
    name: str | None = None
    cashSecured: bool = False
    marginRequirement: Decimal | None = None
    dismissed: bool = False


@dataclass(kw_only=True, eq=False)
class StrategyLeg(Record):
    id: str = field(default_factory=lambda: new_id("StLeg"))
    strategyId: str
    instrumentId: str
    addedOn: dt.date
    quantity: Decimal | None = None


@dataclass(kw_only=True, eq=False)
class WashSale(Kept):
    id: str
    ownerId: str
    saleId: str
    replacementId: str
    quantity: Decimal
    disallowed: Decimal
    heldFrom: dt.date
    createdAt: dt.datetime
    lotId: str | None = None  # the sold lot whose loss it disallows


@dataclass(kw_only=True, eq=False)
class WalletKey(Record):
    id: str
    accountId: str
    kind: str
    value: str
    script: str
    gapLimit: int = 20


@dataclass(kw_only=True, eq=False)
class TransactionWalletKey(SoftDeleted):
    """A wallet key whose addresses a recorded bitcoin transaction touched."""

    transactionId: str
    walletKeyId: str
    createdAt: dt.datetime = field(default_factory=_now)
    deletedAt: dt.datetime | None = None
    deletedById: str | None = None


@dataclass(kw_only=True, eq=False)
class WalletAddress(Kept):
    id: str
    accountId: str
    keyId: str
    address: str
    chain: int | None
    idx: int | None
    createdAt: dt.datetime
    used: bool = False
    txCount: int = 0
    balanceSats: int = 0
    checkedAt: dt.datetime | None = None
