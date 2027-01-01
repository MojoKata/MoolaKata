// Generated from the API's OpenAPI document by `web/dev.sh codegen`.
// Do not edit: web/check fails when this file differs from what the routes give.

/**
 * One whom a person's document is about (S11.5.1.2): a user of its server by name, and
 * the person they are here.
 * @typedef {Object} AboutPerson
 * @property {string} name
 * @property {(string | null)} personId
 */

/**
 * What the reader may do with a record, and whether it is theirs (docs/schema.md §7), as
 * its access view says. It travels only from the server: no request body has it.
 * @typedef {Object} Access
 * @property {boolean} mine
 * @property {boolean} writable
 * @property {boolean} deletable
 * @property {boolean} shareable
 * @property {boolean} configurable
 */

/**
 * @typedef {Object} AccountDetail
 * @property {string} id
 * @property {string} name
 * @property {string} type
 * @property {string} typeLabel
 * @property {string} group
 * @property {(string | null)} institution
 * @property {(string | null)} mask
 * @property {(string | null)} closedOn
 * @property {string} ownerId
 * @property {string} ownerName
 * @property {boolean} ownerActive
 * @property {Access} access
 * @property {number} sharedWith
 * @property {(string | null)} ownerAvatar
 * @property {boolean} counted
 * @property {import('../kit/dec.js').Dec} balance
 * @property {(import('../kit/dec.js').Dec | null)} change
 * @property {(string | null)} lastUpdated
 * @property {boolean} needsAnchor
 * @property {boolean} mismatch
 * @property {boolean} countInNetWorth
 * @property {boolean} investing
 * @property {boolean} reconcilable
 * @property {number} version
 * @property {(string | null)} notes
 * @property {Array<string>} keptBy
 * @property {string} lotMethod
 * @property {(import('../kit/dec.js').Dec | null)} openingBalance
 * @property {(string | null)} openingDate
 * @property {import('../kit/dec.js').Dec} openingWorkedOut
 * @property {boolean} openingStandIn
 * @property {(string | null)} tax
 * @property {(string | null)} statementInterval
 * @property {string} statementIntervalDefault
 * @property {(string | null)} statementIntervalProposal
 * @property {(string | null)} statementIntervalDismissed
 * @property {(number | null)} withdrawalsAMonth
 * @property {(string | null)} hsaCoverage
 * @property {(import('../kit/dec.js').Dec | null)} optionsValue
 * @property {(import('../kit/dec.js').Dec | null)} capitalAtRisk
 * @property {boolean} [capitalAtRiskUnlimited]
 * @property {(string | null)} connectionId
 * @property {(string | null)} syncAccount
 * @property {(string | null)} [walletKeys]
 * @property {number} [gapLimit]
 * @property {(string | null)} [countedId]
 * @property {number} [countedVersion]
 */

/**
 * @typedef {Object} AccountName
 * @property {string} id
 * @property {string} name
 * @property {boolean} yours
 */

/**
 * An account as a draft saves it (S12.15): its type is chosen when it is made; its
 * settings are its owner's (S10.3).
 * @typedef {Object} AccountRecord
 * @property {string} name
 * @property {string} type
 * @property {(string | null)} [institution]
 * @property {(string | null)} [mask]
 * @property {(string | null)} [notes]
 * @property {Array<string>} [keptBy]
 * @property {string} [lotMethod]
 * @property {(import('../kit/dec.js').Dec | null)} [openingBalance]
 * @property {(string | null)} [openingDate]
 * @property {(boolean | null)} [countInNetWorth]
 * @property {(string | null)} [closedOn]
 * @property {(string | null)} [statementInterval]
 * @property {(string | null)} [statementIntervalDismissed]
 * @property {(number | null)} [withdrawalsAMonth]
 * @property {(string | null)} [hsaCoverage]
 * @property {(string | null)} [connectionId]
 * @property {(string | null)} [syncAccount]
 * @property {(string | null)} [walletKeys]
 * @property {number} [gapLimit]
 */

/**
 * @typedef {Object} AccountRef
 * @property {string} id
 * @property {string} name
 * @property {string} type
 * @property {string} ownerName
 * @property {(string | null)} [rowId]
 * @property {number} [rowVersion]
 */

/**
 * @typedef {Object} AccountRow
 * @property {string} id
 * @property {string} name
 * @property {string} type
 * @property {string} typeLabel
 * @property {string} group
 * @property {(string | null)} institution
 * @property {(string | null)} mask
 * @property {(string | null)} closedOn
 * @property {string} ownerId
 * @property {string} ownerName
 * @property {boolean} ownerActive
 * @property {Access} access
 * @property {number} sharedWith
 * @property {(string | null)} ownerAvatar
 * @property {boolean} counted
 * @property {import('../kit/dec.js').Dec} balance
 * @property {(import('../kit/dec.js').Dec | null)} change
 * @property {(string | null)} lastUpdated
 * @property {boolean} needsAnchor
 * @property {boolean} mismatch
 * @property {boolean} countInNetWorth
 * @property {boolean} investing
 * @property {boolean} reconcilable
 * @property {number} version
 */

/**
 * A grant as the share dialog's draft saves it (S10.4): an item shared with one user or
 * one group, at Read or Write; with a linked server's person, at Read, with Include receipts
 * their images and text cross too (S11.5.1). It stays with its item and its grantee. Each
 * shareable kind saves its own (`AccountShareRecord`, …), its item a `targetId` of that kind.
 * @typedef {Object} AccountShareRecord
 * @property {string} targetId
 * @property {(string | null)} [userId]
 * @property {(string | null)} [groupId]
 * @property {("read" | "write")} allow
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 */

/**
 * @typedef {Object} Activated
 * @property {Array<string>} replaced
 */

/**
 * @typedef {Object} ActivityIn
 * @property {string} date
 * @property {string} description
 * @property {import('../kit/dec.js').Dec} amount
 * @property {string} kind
 * @property {boolean} [include]
 * @property {(string | null)} [symbol]
 */

/**
 * @typedef {Object} ActivityItem
 * @property {string} id
 * @property {string} at
 * @property {string} kind
 * @property {string} actorId
 * @property {string} actorName
 * @property {(string | null)} actorAvatar
 * @property {boolean} system
 * @property {(string | null)} via
 * @property {(string | null)} subjectKind
 * @property {(string | null)} subjectId
 * @property {(string | null)} subjectName
 * @property {string} text
 */

/**
 * What an entry the reader sees is about: its kind and its own, as Affected names it.
 * @typedef {Object} ActivitySubject
 * @property {string} kind
 * @property {string} id
 * @property {string} name
 */

/**
 * @typedef {Object} Adjustable
 * @property {string} underlying
 * @property {string} underlyingId
 * @property {Array<OpenContract>} contracts
 */

/**
 * @typedef {Object} Adjusted
 * @property {number} contracts
 * @property {number} accounts
 */

/**
 * @typedef {Object} Adjustment
 * @property {string} date
 * @property {Array<ContractAdjustment>} contracts
 */

/**
 * @typedef {Object} AlertList
 * @property {Array<AlertRow>} open
 * @property {Array<AlertRow>} resolved
 * @property {string} emails
 */

/**
 * @typedef {Object} AlertRow
 * @property {string} id
 * @property {string} kind
 * @property {(string | SaidOut)} title
 * @property {(string | SaidOut | null)} about
 * @property {(string | null)} link
 * @property {(string | null)} fix
 * @property {(string | null)} act
 * @property {(string | null)} actPath
 * @property {string} icon
 * @property {string} openedAt
 * @property {(string | null)} resolvedAt
 * @property {(string | SaidOut | null)} resolution
 * @property {boolean} forAdmins
 */

/**
 * One asset class of the allocation (S5.2.4): its value and its share in percent.
 * @typedef {Object} AllocationSlice
 * @property {string} assetClass
 * @property {import('../kit/dec.js').Dec} value
 * @property {import('../kit/dec.js').Dec} weight
 */

/**
 * What the reader may do with a category now (S7.2.3).
 * @typedef {Object} Allowed
 * @property {boolean} rename
 * @property {boolean} change
 * @property {boolean} delete
 * @property {boolean} merge
 */

/**
 * @typedef {Object} Amount
 * @property {string} label
 * @property {import('../kit/dec.js').Dec} amount
 */

/**
 * A balance typed from the institution's site (S1.11.2), as its dialog's draft saves it.
 * @typedef {Object} AnchorRecord
 * @property {string} accountId
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} balance
 * @property {(string | null)} [note]
 */

/**
 * @typedef {Object} Applied
 * @property {number} changed
 */

/**
 * @typedef {Object} Approval
 * @property {Array<string>} [groupIds]
 */

/**
 * @typedef {Object} Asked
 * @property {boolean} asked
 */

/**
 * One of a user's assumption sets as a draft saves it (S6.3, S6.3.2): its name, whether it
 * is their default, and every figure, checked together.
 * @typedef {Object} AssumptionsRecord
 * @property {string} name
 * @property {boolean} [isDefault]
 * @property {Object<string, unknown>} figures
 */

/**
 * @typedef {Object} AssumptionsView
 * @property {Array<SetView>} sets
 * @property {Array<Array<unknown>>} classes
 * @property {Array<Array<unknown>>} bitcoinModels
 * @property {Array<Array<unknown>>} draws
 * @property {number} pastFirst
 * @property {number} pastLast
 */

/**
 * Documents already uploaded, attached to the rows ticked (S12.2.3, S9.3).
 * @typedef {Object} Attach
 * @property {Array<string>} [ids]
 * @property {(TxnResult | null)} [result]
 * @property {Array<string>} documentIds
 */

/**
 * @typedef {Object} Attention
 * @property {string} kind
 * @property {number} count
 * @property {(string | SaidOut)} text
 * @property {string} link
 */

/**
 * @typedef {Object} AwaitingRow
 * @property {(string | null)} spendingId
 * @property {(string | null)} splitId
 * @property {(string | null)} date
 * @property {(string | null)} payee
 * @property {string} accountName
 * @property {(string | null)} category
 * @property {(string | null)} owedBy
 * @property {import('../kit/dec.js').Dec} reimbursable
 * @property {import('../kit/dec.js').Dec} paidBack
 * @property {import('../kit/dec.js').Dec} awaited
 * @property {(number | null)} ageDays
 * @property {Array<Offer>} offers
 */

/**
 * @typedef {Object} BackupOut
 * @property {string} name
 * @property {string} made
 * @property {number} bytes
 * @property {number} files
 * @property {string} masterKey
 */

/**
 * @typedef {Object} Backups
 * @property {string} directory
 * @property {string} time
 * @property {number} copies
 * @property {Array<BackupOut>} backups
 * @property {(string | null)} lastRun
 * @property {(string | null)} lastError
 * @property {(string | null)} nextRun
 * @property {boolean} running
 */

/**
 * A filer's Form 8606 basis (S8.6): carried from last year, none until typed, and this
 * year's nondeductible contributions, with how many are still to decide.
 * @typedef {Object} BasisOut
 * @property {string} owner
 * @property {(import('../kit/dec.js').Dec | null)} carried
 * @property {import('../kit/dec.js').Dec} nondeductible
 * @property {number} undecided
 */

/**
 * @typedef {Object} BeneficiaryOut
 * @property {string} kind
 * @property {string} id
 * @property {string} name
 * @property {(number | null)} birthYear
 * @property {boolean} [deleted]
 */

/**
 * @typedef {Object} BetweenOut
 * @property {(string | null)} fromId
 * @property {string} fromName
 * @property {(string | null)} toId
 * @property {string} toName
 * @property {import('../kit/dec.js').Dec} amount
 */

/**
 * @typedef {Object} BitcoinTest
 * @property {string} answer
 */

/**
 * @typedef {Object} BitcoinView
 * @property {boolean} courier
 * @property {number} wallets
 * @property {(string | null)} lastRun
 * @property {(string | null)} lastError
 * @property {(string | null)} certificate
 * @property {(string | null)} certificateOffered
 */

/**
 * @typedef {Object} Body_keep_upload_ui_api_accounts__account_id__statements_keep_post
 * @property {string} file
 */

/**
 * @typedef {Object} Body_upload_ui_api_accounts__account_id__imports_post
 * @property {string} file
 */

/**
 * @typedef {Object} Body_upload_ui_api_documents_post
 * @property {string} file
 * @property {boolean} [receipt]
 * @property {(
 *   | (
 *       | "receipt"
 *       | "statement"
 *       | "contract"
 *       | "correspondence"
 *       | "appraisal"
 *       | "certificate"
 *       | "photo"
 *       | "tax-form"
 *       | "other"
 *     )
 *   | null
 * )} [kind]
 * @property {boolean} [filed]
 */

/**
 * An account a tax book counts or leaves out beyond what its filers' own say (S8.14.2):
 * one the caller can see added (a custodial account in a child's name), or one of the
 * filers' own left out. Deleted, the book counts it as its filers' accounts say.
 * @typedef {Object} BookAccountRecord
 * @property {string} bookId
 * @property {string} accountId
 * @property {boolean} counted
 */

/**
 * @typedef {Object} BookDetail
 * @property {string} id
 * @property {number} year
 * @property {Array<Filer>} filers
 * @property {Access} access
 * @property {string} label
 * @property {number} version
 * @property {string} bitcoinFees
 * @property {boolean} fromLastYear
 * @property {(import('../kit/dec.js').Dec | null)} carryoverShareShort
 * @property {(import('../kit/dec.js').Dec | null)} carryoverShareLong
 * @property {(import('../kit/dec.js').Dec | null)} magi
 * @property {Array<DependentOut>} dependents
 * @property {Array<string>} dependentsLeftOut
 * @property {Array<Form8615Out>} form8615
 * @property {Array<string>} claimedElsewhere
 * @property {Array<AccountRef>} accounts
 * @property {Array<AccountRef>} leftOut
 * @property {Array<AccountRef>} addable
 * @property {Array<FilingOut>} filings
 * @property {Array<ExpectedOut>} expected
 * @property {Array<DocumentOut>} received
 * @property {Array<LastYear>} lastYear
 * @property {string} federalDue
 * @property {string} federalExtendedDue
 */

/**
 * A tax book as a draft saves it (S8.14): its year and filers are chosen when it is made;
 * how it reads bitcoin network fees may change (S8.19).
 * @typedef {Object} BookRecord
 * @property {number} year
 * @property {Array<string>} [filers]
 * @property {boolean} [fromLastYear]
 * @property {("sale" | "not-taxed")} [bitcoinFees]
 * @property {(import('../kit/dec.js').Dec | null)} [carryoverShareShort]
 * @property {(import('../kit/dec.js').Dec | null)} [carryoverShareLong]
 * @property {(import('../kit/dec.js').Dec | null)} [magi]
 */

/**
 * @typedef {Object} BookRow
 * @property {string} id
 * @property {number} year
 * @property {Array<Filer>} filers
 * @property {Access} access
 * @property {string} label
 * @property {number} version
 */

/**
 * @typedef {Object} BooksView
 * @property {Array<BookRow>} books
 * @property {Array<WaitingBook>} waiting
 */

/**
 * @typedef {Object} BoxTotal
 * @property {string} box
 * @property {import('../kit/dec.js').Dec} proceeds
 * @property {import('../kit/dec.js').Dec} basis
 * @property {import('../kit/dec.js').Dec} adjustment
 * @property {import('../kit/dec.js').Dec} gain
 */

/**
 * @typedef {Object} BrokerageIn
 * @property {string} periodStart
 * @property {string} periodEnd
 * @property {(import('../kit/dec.js').Dec | null)} [endingValue]
 * @property {Array<PositionIn>} [positions]
 * @property {Array<ActivityIn>} [rows]
 * @property {Array<string>} [remember]
 * @property {Array<string>} [forget]
 */

/**
 * @typedef {Object} BudgetAccountOut
 * @property {string} budgetId
 * @property {string} accountId
 * @property {(string | null)} [fromMonth]
 * @property {(string | null)} [untilMonth]
 * @property {(string | null)} [paidFromId]
 * @property {(string | null)} [movedFromId]
 * @property {string} id
 * @property {number} version
 */

/**
 * An account a budget counts, over months (S7.1.7): from `fromMonth` (none: since the
 * budget began) to `untilMonth` (none: still counted). Taking it out sets its last month, so
 * earlier months keep it (R3.10); counting it again is a new record. Its roles: a card's
 * paying account, or where money for reserves held in it moves from, chosen (none: as the
 * history says, S7.1.6). Only the budget's owner chooses its accounts.
 * @typedef {Object} BudgetAccountRecord
 * @property {string} budgetId
 * @property {string} accountId
 * @property {(string | null)} [fromMonth]
 * @property {(string | null)} [untilMonth]
 * @property {(string | null)} [paidFromId]
 * @property {(string | null)} [movedFromId]
 */

/**
 * The active budget's month (S7.12, S12.2.1).
 * @typedef {Object} BudgetCard
 * @property {string} id
 * @property {string} name
 * @property {string} month
 * @property {import('../kit/dec.js').Dec} spent
 * @property {import('../kit/dec.js').Dec} available
 * @property {import('../kit/dec.js').Dec} left
 * @property {import('../kit/dec.js').Dec} unbacked
 * @property {number} daysLeft
 */

/**
 * A budget of the plan, or of one receiver within it, from a year on (S7.7.4).
 * @typedef {Object} BudgetOut
 * @property {string} id
 * @property {string} planId
 * @property {(string | null)} personId
 * @property {number} year
 * @property {(import('../kit/dec.js').Dec | null)} amount
 * @property {number} version
 */

/**
 * A budget as a draft saves it (S7.1): its method chosen when it is made. Its accounts are
 * records of their own (`BudgetAccountRecord`), saved with it.
 * @typedef {Object} BudgetRecord
 * @property {string} name
 * @property {("tracking" | "envelope")} [method]
 * @property {boolean} [reserves]
 * @property {boolean} [moves]
 */

/**
 * @typedef {Object} BudgetRow
 * @property {string} id
 * @property {string} name
 * @property {string} ownerId
 * @property {string} ownerName
 * @property {Access} access
 * @property {Array<string>} accountIds
 * @property {number} sharedWith
 * @property {string} method
 * @property {boolean} reserves
 * @property {boolean} moves
 * @property {string} startMonth
 * @property {Array<RoleOut>} roles
 * @property {boolean} active
 * @property {number} version
 */

/**
 * A grant as the share dialog's draft saves it (S10.4): an item shared with one user or
 * one group, at Read or Write; with a linked server's person, at Read, with Include receipts
 * their images and text cross too (S11.5.1). It stays with its item and its grantee. Each
 * shareable kind saves its own (`AccountShareRecord`, …), its item a `targetId` of that kind.
 * @typedef {Object} BudgetShareRecord
 * @property {string} targetId
 * @property {(string | null)} [userId]
 * @property {(string | null)} [groupId]
 * @property {("read" | "write")} allow
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 */

/**
 * An account a portfolio is built from, named to everyone it is shared with (S10.3.4); its
 * figures count only when it is shared with the viewer too (`shared`, S5.1.1).
 * @typedef {Object} BuiltFrom
 * @property {string} id
 * @property {string} name
 * @property {string} type
 * @property {string} typeLabel
 * @property {boolean} shared
 */

/**
 * @typedef {Object} Candidate
 * @property {string} transactionId
 * @property {string} accountName
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} payee
 * @property {(PairWith | null)} [pairWith]
 */

/**
 * @typedef {Object} CandidateOut
 * @property {string} personId
 * @property {string} name
 * @property {(string | null)} relation
 * @property {(number | null)} age
 * @property {string} suggest
 * @property {string} suggestIfStudent
 */

/**
 * A card's payment line in an envelope budget (S7.13.2).
 * @typedef {Object} CardLine
 * @property {(string | null)} accountId
 * @property {string} name
 * @property {import('../kit/dec.js').Dec} setAside
 * @property {import('../kit/dec.js').Dec} owed
 * @property {import('../kit/dec.js').Dec} paid
 * @property {import('../kit/dec.js').Dec} notBacked
 */

/**
 * @typedef {Object} CardOut
 * @property {(string | null)} accountId
 * @property {string} accountName
 * @property {(string | null)} paidFromId
 * @property {(string | null)} paidFromName
 * @property {import('../kit/dec.js').Dec} owed
 * @property {import('../kit/dec.js').Dec} paid
 * @property {import('../kit/dec.js').Dec} charges
 */

/**
 * @typedef {Object} Carried
 * @property {(import('../kit/dec.js').Dec | null)} [agi]
 * @property {(import('../kit/dec.js').Dec | null)} [totalTax]
 * @property {(import('../kit/dec.js').Dec | null)} [overpaymentApplied]
 * @property {(import('../kit/dec.js').Dec | null)} [capitalLossShort]
 * @property {(import('../kit/dec.js').Dec | null)} [capitalLossLong]
 * @property {(Object<string, unknown> | null)} [basis8606]
 * @property {(import('../kit/dec.js').Dec | null)} [charitableCarryover]
 */

/**
 * @typedef {Object} CarriedView
 * @property {(import('../kit/dec.js').Dec | null)} [agi]
 * @property {(import('../kit/dec.js').Dec | null)} [totalTax]
 * @property {(import('../kit/dec.js').Dec | null)} [overpaymentApplied]
 * @property {(import('../kit/dec.js').Dec | null)} [capitalLossShort]
 * @property {(import('../kit/dec.js').Dec | null)} [capitalLossLong]
 * @property {(Object<string, import('../kit/dec.js').Dec> | null)} [basis8606]
 * @property {(import('../kit/dec.js').Dec | null)} [charitableCarryover]
 */

/**
 * @typedef {Object} CashFlow
 * @property {string} month
 * @property {Array<Flow>} sources
 * @property {Array<Flow>} uses
 * @property {import('../kit/dec.js').Dec} income
 * @property {import('../kit/dec.js').Dec} spending
 */

/**
 * @typedef {Object} Categorize
 * @property {Array<string>} [ids]
 * @property {(TxnResult | null)} [result]
 * @property {(string | null)} categoryId
 */

/**
 * @typedef {Object} CategoryOut
 * @property {string} id
 * @property {string} name
 * @property {string} kind
 * @property {(string | null)} parentId
 * @property {(string | null)} taxTag
 * @property {string} path
 * @property {(number | null)} keepDocumentsYears
 * @property {boolean} shipped
 * @property {(string | null)} builtIn
 * @property {boolean} serverNamed
 * @property {string} createdById
 * @property {string} createdByName
 * @property {boolean} inUse
 * @property {Allowed} allowed
 * @property {number} version
 */

/**
 * A category as a draft saves it (S2.5): its name, kind, parent and tax tag, and how long
 * documents in it are kept, an admin's, since it decides what file pruning may remove
 * (S14.10.1.1).
 * @typedef {Object} CategoryRecord
 * @property {string} name
 * @property {string} kind
 * @property {(string | null)} [parentId]
 * @property {(string | null)} [taxTag]
 * @property {(number | null)} [keepDocumentsYears]
 */

/**
 * @typedef {Object} CategorySize
 * @property {number} files
 * @property {number} bytes
 * @property {string} category
 */

/**
 * @typedef {Object} Change
 * @property {(import('../kit/dec.js').Dec | null)} day
 * @property {(import('../kit/dec.js').Dec | null)} month
 * @property {(import('../kit/dec.js').Dec | null)} year
 */

/**
 * @typedef {Object} CheckOut
 * @property {string} name
 * @property {boolean} ok
 * @property {string} detail
 */

/**
 * @typedef {Object} CheckRow
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} reported
 * @property {import('../kit/dec.js').Dec} computed
 * @property {import('../kit/dec.js').Dec} difference
 * @property {string} source
 * @property {boolean} ok
 * @property {(string | null)} windowFrom
 * @property {(Suspects | null)} suspects
 */

/**
 * Someone already here by a name (S10.10.3): who, whether the caller sees them, and who
 * added them, to use them or ask them to be shared.
 * @typedef {Object} Clash
 * @property {string} id
 * @property {string} name
 * @property {boolean} visible
 * @property {boolean} private
 * @property {string} createdBy
 */

/**
 * @typedef {Object} Close
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} close
 * @property {string} source
 * @property {(string | null)} [id]
 * @property {number} [version]
 */

/**
 * @typedef {Object} ClosedRow
 * @property {(string | null)} saleId
 * @property {string} accountId
 * @property {string} accountName
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {string} instrumentClass
 * @property {string} side
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(string | null)} opened
 * @property {string} closed
 * @property {string} how
 * @property {import('../kit/dec.js').Dec} proceeds
 * @property {(import('../kit/dec.js').Dec | null)} cost
 * @property {(import('../kit/dec.js').Dec | null)} realized
 * @property {import('../kit/dec.js').Dec} washDisallowed
 * @property {string} term
 */

/**
 * The color of a linked household's window, for its chooser (S12.10.3.2).
 * @typedef {Object} ColorRecord
 * @property {string} linkId
 * @property {string} color
 */

/**
 * @typedef {Object} CompareRow
 * @property {string} categoryId
 * @property {string} label
 * @property {(import('../kit/dec.js').Dec | null)} available
 * @property {(import('../kit/dec.js').Dec | null)} spent
 * @property {(import('../kit/dec.js').Dec | null)} otherAvailable
 * @property {(import('../kit/dec.js').Dec | null)} otherSpent
 * @property {(import('../kit/dec.js').Dec | null)} balance
 * @property {(import('../kit/dec.js').Dec | null)} otherBalance
 */

/**
 * The active budget and one scenario side by side (S7.12.3).
 * @typedef {Object} CompareView
 * @property {string} budgetId
 * @property {string} otherId
 * @property {string} first
 * @property {string} last
 * @property {Array<CompareRow>} rows
 * @property {(import('../kit/dec.js').Dec | null)} toBudget
 * @property {(import('../kit/dec.js').Dec | null)} otherToBudget
 */

/**
 * A question answered (S13.8.11.5): its record, its code and the answer's code.
 * @typedef {Object} Confirmation_Input
 * @property {string} recordId
 * @property {string} code
 * @property {string} answer
 */

/**
 * @typedef {Object} Confirmation_Output
 * @property {string} at
 * @property {string} fingerprint
 * @property {boolean} matched
 * @property {string} [how]
 */

/**
 * @typedef {Object} ConnectionOut
 * @property {string} id
 * @property {string} ownerId
 * @property {string} ownerName
 * @property {string} driver
 * @property {string} label
 * @property {string} state
 * @property {(string | SaidOut | null)} message
 * @property {(string | null)} lastRunAt
 * @property {(number | null)} lastRunAdded
 * @property {Array<InstitutionAccount>} institutionAccounts
 * @property {Array<SyncedAccount>} accounts
 * @property {boolean} credentialWaiting
 * @property {(string | null)} signInAddress
 * @property {(string | null)} [signInHost]
 * @property {(string | null)} [host]
 * @property {(string | null)} [address]
 * @property {(Object<string, unknown> | null)} [settings]
 * @property {string} createdAt
 * @property {number} version
 */

/**
 * A Connection as a draft saves it (S18.6): its driver chosen when it is made; its name
 * and settings its owner's to change, the institution's address only with the password
 * again. Its sign-in is never here: it is sealed apart (S18.7).
 * @typedef {Object} ConnectionRecord
 * @property {string} driver
 * @property {string} label
 * @property {Object<string, unknown>} [settings]
 */

/**
 * What any user needs to start a Connection: whether a connector is paired, and its keys.
 * @typedef {Object} ConnectorInfo
 * @property {boolean} paired
 * @property {boolean} confirmed
 * @property {boolean} locked
 * @property {(string | null)} fingerprint
 * @property {(string | null)} sealingKey
 * @property {(string | null)} [actionKey]
 * @property {(string | null)} [sealingSignature]
 */

/**
 * @typedef {Object} ConnectorOut
 * @property {string} state
 * @property {(string | null)} fingerprint
 * @property {string} serverFingerprint
 * @property {(string | null)} sealingKey
 * @property {boolean} locked
 * @property {(string | null)} pairedAt
 * @property {(string | null)} pairedBy
 * @property {(string | null)} confirmedAt
 * @property {(string | null)} confirmedBy
 * @property {(string | null)} lastAddress
 * @property {(string | null)} knownAddress
 * @property {(string | null)} newAddress
 * @property {(string | null)} lastReportAt
 * @property {(string | null)} page
 * @property {(number | null)} silentForSeconds
 * @property {(string | null)} connectorVersion
 * @property {(number | null)} [connectorProtocol]
 * @property {(string | null)} codeExpiresAt
 * @property {Array<ConnectionOut>} connections
 */

/**
 * @typedef {Object} ContractAdjustment
 * @property {string} instrumentId
 * @property {string} root
 * @property {import('../kit/dec.js').Dec} strike
 * @property {Array<DeliverablePart>} deliverable
 * @property {import('../kit/dec.js').Dec} [cash]
 */

/**
 * A contribution's tag as a draft saves it (S1.8.2): who made a deposit into the 529 and
 * whether it is a five-year election. Made for a deposit already there (an imported one), or
 * with the deposit it records, from a bank account with both halves.
 * @typedef {Object} ContributionRecord
 * @property {string} accountId
 * @property {(string | null)} [transactionId]
 * @property {(string | null)} [date]
 * @property {(import('../kit/dec.js').Dec | null)} [amount]
 * @property {(string | null)} [fromAccountId]
 * @property {string} [contributor]
 * @property {boolean} [fiveYear]
 */

/**
 * @typedef {Object} ContributionsView
 * @property {Array<moolakata__ui__education__ContributionOut>} rows
 * @property {Array<GiftYearOut>} years
 */

/**
 * @typedef {Object} CopiesIn
 * @property {number} copies
 * @property {(string | null)} [phrase]
 */

/**
 * @typedef {Object} CopiesOut
 * @property {Array<moolakata__ui__settings__CopyOut>} copies
 * @property {string} note
 */

/**
 * @typedef {Object} CopyIn
 * @property {string} name
 * @property {string} method
 * @property {boolean} [withMoves]
 */

/**
 * @typedef {Object} CopyState
 * @property {moolakata__ui__linked__Household} household
 * @property {boolean} hasKey
 * @property {number} waiting
 * @property {(string | null)} pulledAt
 * @property {(string | null)} unlockedBy
 * @property {(string | null)} unlockedAt
 * @property {(number | null)} locksInSeconds
 * @property {(string | null)} [release]
 * @property {(string | null)} [releaseMark]
 * @property {(string | null)} [releaseMissing]
 * @property {(string | null)} [releaseNotice]
 * @property {(string | null)} [inboxFull]
 * @property {(DevBuildOut | null)} [devBuild]
 */

/**
 * A corporate action as its dialog's draft saves it (S2.4).
 * @typedef {Object} CorporateActionRecord
 * @property {string} accountId
 * @property {string} instrumentId
 * @property {string} kind
 * @property {string} date
 * @property {(import('../kit/dec.js').Dec | null)} [ratio]
 * @property {(string | null)} [newSymbol]
 * @property {(import('../kit/dec.js').Dec | null)} [basisShare]
 * @property {(import('../kit/dec.js').Dec | null)} [cashPerShare]
 * @property {(import('../kit/dec.js').Dec | null)} [newPrice]
 */

/**
 * A receiver's Count in my totals on an account shared with them (S10.7), off until they
 * tick it; their own, as its record of the save.
 * @typedef {Object} CountedRecord
 * @property {string} accountId
 * @property {boolean} counted
 */

/**
 * A credential sealed in the browser for Courier (S19.6.2): the box, the host it was
 * sealed for, and when, which names the box.
 * @typedef {Object} CourierCredentialIn
 * @property {string} box
 * @property {string} host
 * @property {string} sealedAt
 */

/**
 * A credential sealed for Courier (S19.6.2): its setting and host, whether its box waits,
 * when and by whom it was set. Never its value.
 * @typedef {Object} CourierCredentialOut
 * @property {string} setting
 * @property {string} host
 * @property {boolean} waiting
 * @property {string} sealedAt
 * @property {string} sealedBy
 * @property {(string | null)} setAt
 * @property {(string | null)} setBy
 * @property {(string | null)} problem
 */

/**
 * A host Courier reaches (S19.9): gathered from the section that sets it.
 * @typedef {Object} CourierHost
 * @property {string} host
 * @property {string} what
 * @property {string} section
 * @property {(string | null)} lastAt
 * @property {(string | null)} outcome
 */

/**
 * @typedef {Object} CourierJob
 * @property {string} name
 * @property {string} lastAt
 * @property {string} outcome
 */

/**
 * @typedef {Object} CourierOut
 * @property {string} state
 * @property {(string | null)} via
 * @property {string} address
 * @property {(string | null)} fingerprint
 * @property {string} serverFingerprint
 * @property {(string | null)} courierKey
 * @property {(string | null)} sealingKey
 * @property {(string | null)} sealingSignature
 * @property {(string | null)} pinnedAddress
 * @property {boolean} addressMoved
 * @property {boolean} locked
 * @property {boolean} wrongKey
 * @property {boolean} lockedAlert
 * @property {(string | null)} pairedAt
 * @property {(string | null)} pairedBy
 * @property {(string | null)} confirmedAt
 * @property {(string | null)} confirmedBy
 * @property {(string | null)} lastHeardAt
 * @property {(number | null)} silentForSeconds
 * @property {(string | null)} lastFailure
 * @property {(string | SaidOut | null)} lastError
 * @property {(string | null)} courierVersion
 * @property {(number | null)} protocol
 * @property {(string | null)} codeExpiresAt
 * @property {Array<CourierJob>} jobs
 * @property {Array<CourierHost>} hosts
 * @property {Array<CourierCredentialOut>} credentials
 */

/**
 * @typedef {Object} CourierPairingOut
 * @property {(string | null)} code
 * @property {string} expiresAt
 * @property {string} via
 */

/**
 * A credential sealed in the browser to the connector's sealing key: the box as it is.
 * @typedef {Object} Credential
 * @property {string} sealed
 */

/**
 * @typedef {Object} Dashboard
 * @property {import('../kit/dec.js').Dec} netWorth
 * @property {Change} change
 * @property {import('../kit/dec.js').Dec} investments
 * @property {(import('../kit/dec.js').Dec | null)} investmentsDay
 * @property {import('../kit/dec.js').Dec} cash
 * @property {number} cashAccounts
 * @property {(string | null)} lastUpdated
 * @property {Array<GroupTotal>} groups
 * @property {Array<AllocationSlice>} allocation
 * @property {Array<Attention>} attention
 * @property {Array<Upcoming>} upcoming
 * @property {(BudgetCard | null)} budget
 */

/**
 * Every DELETE's answer (S13.8.1): what went, and what it belonged to as it now stands,
 * or null for a record that belonged to nothing.
 * @typedef {Object} Deleted
 * @property {Gone} deleted
 * @property {(unknown | null)} [parent]
 */

/**
 * @typedef {Object} DeliverablePart
 * @property {string} symbol
 * @property {import('../kit/dec.js').Dec} shares
 */

/**
 * @typedef {Object} DependentAge
 * @property {string} name
 * @property {(string | null)} relation
 * @property {(number | null)} age
 * @property {boolean} under17
 * @property {boolean} under13
 * @property {Array<string>} agesOut
 */

/**
 * @typedef {Object} DependentOut
 * @property {string} id
 * @property {string} personId
 * @property {string} name
 * @property {(string | null)} relation
 * @property {string} claimedAs
 * @property {number} months
 * @property {boolean} student
 * @property {(number | null)} age
 * @property {boolean} under17
 * @property {boolean} under13
 * @property {Array<string>} agesOut
 * @property {boolean} claimedElsewhere
 * @property {Array<string>} accountIds
 * @property {number} version
 */

/**
 * A dependent of a book (S8.14.5), with the accounts in their name it counts.
 * @typedef {Object} DependentRecord
 * @property {string} personId
 * @property {string} [claimedAs]
 * @property {number} [months]
 * @property {boolean} [student]
 * @property {Array<string>} [accountIds]
 * @property {string} bookId
 */

/**
 * The unattested build an admin uploaded that draws a linked copy (S11.10.2.3), shown
 * with its **dev** pill: who uploaded it, when, and whether its version is a published
 * version number (an unattested build of it) or a `-dev` build's.
 * @typedef {Object} DevBuildOut
 * @property {string} by
 * @property {string} at
 * @property {boolean} [published]
 */

/**
 * @typedef {Object} DocumentDetail
 * @property {string} id
 * @property {(
 *   | "receipt"
 *   | "statement"
 *   | "contract"
 *   | "correspondence"
 *   | "appraisal"
 *   | "certificate"
 *   | "photo"
 *   | "tax-form"
 *   | "other"
 * )} kind
 * @property {boolean} filed
 * @property {string} fileName
 * @property {string} mediaType
 * @property {number} size
 * @property {string} uploadedAt
 * @property {string} ownerId
 * @property {string} ownerName
 * @property {Access} access
 * @property {(string | null)} date
 * @property {(import('../kit/dec.js').Dec | null)} amount
 * @property {(import('../kit/dec.js').Dec | null)} tax
 * @property {(string | null)} payee
 * @property {(string | null)} notes
 * @property {(boolean | null)} linesAddUp
 * @property {Array<string>} tags
 * @property {Array<string>} tagIds
 * @property {Array<moolakata__ui__documents__LinkOut>} links
 * @property {number} alsoKeptWith
 * @property {boolean} hasThumbnail
 * @property {string} readStatus
 * @property {(string | SaidOut | null)} readError
 * @property {Array<string>} filled
 * @property {boolean} keep
 * @property {(string | null)} filePrunedAt
 * @property {number} version
 * @property {number} versionBackEnd
 * @property {Array<Suggestion>} matches
 * @property {(string | null)} text
 * @property {Object<string, Suggested>} suggested
 * @property {(import('../kit/dec.js').Dec | null)} scanTotal
 * @property {(boolean | null)} totalChecked
 * @property {(string | null)} readMethod
 * @property {(string | null)} readEngine
 * @property {(string | null)} readAt
 * @property {string} kept
 * @property {string} keptState
 * @property {(string | null)} keptUntil
 * @property {boolean} keptSoon
 * @property {(string | null)} keptWhy
 * @property {(string | null)} keptWarn
 */

/**
 * @typedef {Object} DocumentLineOut
 * @property {string} documentId
 * @property {number} position
 * @property {string} description
 * @property {string} [quantity]
 * @property {(import('../kit/dec.js').Dec | null)} [unitPrice]
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} [splitId]
 * @property {string} id
 * @property {number} version
 * @property {Access} access
 * @property {boolean} fromReading
 * @property {(string | null)} usedBy
 * @property {string} given
 * @property {(string | null)} usualCategoryId
 */

/**
 * One line of a document (S9.8.9.1), as a draft saves it: typed or corrected in the
 * document's dialog, or the part of a split it goes into, set by Split by Lines…
 * (S9.8.9.4).
 * @typedef {Object} DocumentLineRecord
 * @property {string} documentId
 * @property {number} position
 * @property {string} description
 * @property {(number | string)} [quantity]
 * @property {(import('../kit/dec.js').Dec | null)} [unitPrice]
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} [splitId]
 */

/**
 * What a document is attached to, as a draft makes or takes it away (S9.3): a record of
 * its own, never changed. `itemId` names a record of the kind's table.
 * @typedef {Object} DocumentLinkRecord
 * @property {string} documentId
 * @property {(
 *   | "transaction"
 *   | "account"
 *   | "person"
 *   | "item"
 *   | "expense"
 *   | "gift"
 *   | "donation"
 * )} kind
 * @property {string} itemId
 */

/**
 * @typedef {Object} DocumentOut
 * @property {string} id
 * @property {string} direction
 * @property {string} form
 * @property {(string | null)} issuer
 * @property {(string | null)} accountId
 * @property {(string | null)} accountName
 * @property {(string | null)} filingId
 * @property {(string | null)} documentId
 * @property {(string | null)} fileName
 * @property {(string | null)} fileKind
 * @property {(string | null)} notes
 * @property {number} version
 */

/**
 * A document as a draft saves it (S9.8): what was read from it, or typed, and whether it is
 * kept for ever. It is made by uploading its file; what it is attached to are pairs of their
 * own (S13.8.6).
 * @typedef {Object} DocumentRecord
 * @property {(
 *   | "receipt"
 *   | "statement"
 *   | "contract"
 *   | "correspondence"
 *   | "appraisal"
 *   | "certificate"
 *   | "photo"
 *   | "tax-form"
 *   | "other"
 * )} [kind]
 * @property {boolean} [filed]
 * @property {(string | null)} [date]
 * @property {(import('../kit/dec.js').Dec | null)} [amount]
 * @property {(import('../kit/dec.js').Dec | null)} [tax]
 * @property {(string | null)} [payee]
 * @property {(string | null)} [notes]
 * @property {Array<string>} [tagIds]
 * @property {boolean} [keep]
 * @property {(boolean | null)} [totalChecked]
 */

/**
 * @typedef {Object} DocumentRow
 * @property {string} id
 * @property {(
 *   | "receipt"
 *   | "statement"
 *   | "contract"
 *   | "correspondence"
 *   | "appraisal"
 *   | "certificate"
 *   | "photo"
 *   | "tax-form"
 *   | "other"
 * )} kind
 * @property {boolean} filed
 * @property {string} fileName
 * @property {string} mediaType
 * @property {number} size
 * @property {string} uploadedAt
 * @property {string} ownerId
 * @property {string} ownerName
 * @property {Access} access
 * @property {(string | null)} date
 * @property {(import('../kit/dec.js').Dec | null)} amount
 * @property {(import('../kit/dec.js').Dec | null)} tax
 * @property {(string | null)} payee
 * @property {(string | null)} notes
 * @property {(boolean | null)} linesAddUp
 * @property {Array<string>} tags
 * @property {Array<string>} tagIds
 * @property {Array<moolakata__ui__documents__LinkOut>} links
 * @property {number} alsoKeptWith
 * @property {boolean} hasThumbnail
 * @property {string} readStatus
 * @property {(string | SaidOut | null)} readError
 * @property {Array<string>} filled
 * @property {boolean} keep
 * @property {(string | null)} filePrunedAt
 * @property {number} version
 * @property {number} versionBackEnd
 */

/**
 * A grant as the share dialog's draft saves it (S10.4): an item shared with one user or
 * one group, at Read or Write; with a linked server's person, at Read, with Include receipts
 * their images and text cross too (S11.5.1). It stays with its item and its grantee. Each
 * shareable kind saves its own (`AccountShareRecord`, …), its item a `targetId` of that kind.
 * @typedef {Object} DocumentShareRecord
 * @property {string} targetId
 * @property {(string | null)} [userId]
 * @property {(string | null)} [groupId]
 * @property {("read" | "write")} allow
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 */

/**
 * @typedef {Object} DonationOut
 * @property {(string | null)} id
 * @property {string} date
 * @property {string} kind
 * @property {string} kindLabel
 * @property {string} name
 * @property {(string | null)} organizationId
 * @property {import('../kit/dec.js').Dec} amount
 * @property {boolean} deductible
 * @property {boolean} counted
 * @property {boolean} needsAck
 * @property {boolean} acknowledged
 * @property {(string | null)} transactionId
 * @property {(string | null)} description
 * @property {(string | null)} symbol
 * @property {(import('../kit/dec.js').Dec | null)} quantity
 * @property {(import('../kit/dec.js').Dec | null)} basis
 * @property {(boolean | null)} longTerm
 * @property {(boolean | null)} granted
 * @property {(string | null)} notes
 * @property {Access} access
 * @property {(number | null)} version
 */

/**
 * A donation as a draft saves it (S7.9.2): recorded whole; afterwards only what changes
 * after the fact does, the acknowledgment arriving (its file among `documentIds`), a grant
 * paid, the organization, notes.
 * @typedef {Object} DonationRecord
 * @property {string} date
 * @property {string} kind
 * @property {(string | null)} [organizationId]
 * @property {(import('../kit/dec.js').Dec | null)} [amount]
 * @property {(string | null)} [description]
 * @property {(string | null)} [transactionId]
 * @property {(string | null)} [fromAccountId]
 * @property {(string | null)} [dafAccountId]
 * @property {(string | null)} [lotId]
 * @property {(import('../kit/dec.js').Dec | null)} [quantity]
 * @property {boolean} [acknowledged]
 * @property {(boolean | null)} [granted]
 * @property {(string | null)} [notes]
 * @property {Array<string>} [documentIds]
 * @property {(string | null)} [planId]
 */

/**
 * @typedef {Object} DonationRow
 * @property {string} date
 * @property {string} name
 * @property {string} kindLabel
 * @property {import('../kit/dec.js').Dec} amount
 * @property {boolean} deductible
 * @property {boolean} needsAck
 * @property {boolean} acknowledged
 */

/**
 * @typedef {Object} Done
 * @property {number} changed
 */

/**
 * @typedef {Object} EducationOut
 * @property {string} account
 * @property {string} beneficiary
 * @property {Array<Amount>} contributions
 * @property {(import('../kit/dec.js').Dec | null)} stateDeduction
 * @property {import('../kit/dec.js').Dec} distributions
 * @property {import('../kit/dec.js').Dec} expenses
 * @property {import('../kit/dec.js').Dec} rolledOver
 * @property {import('../kit/dec.js').Dec} notCovered
 */

/**
 * A 529's plan as a draft saves it (S1.8.1): made with the account or on its Settings.
 * @typedef {Object} EducationPlanRecord
 * @property {string} accountId
 * @property {(string | null)} [planState]
 * @property {(string | null)} [planName]
 * @property {(string | null)} [beneficiaryId]
 * @property {(string | null)} [openedOn]
 * @property {(import('../kit/dec.js').Dec | null)} [stateDeduction]
 */

/**
 * @typedef {Object} EmailChange
 * @property {string} email
 */

/**
 * @typedef {Object} EmailView
 * @property {(SealedFor | null)} password
 * @property {boolean} sealable
 * @property {(string | SaidOut | null)} courier
 * @property {Array<OutboxEmail>} outbox
 */

/**
 * What the loan is secured by, and the borrower's stake in it (S1.9.5).
 * @typedef {Object} Equity
 * @property {string} itemId
 * @property {string} itemName
 * @property {string} accountId
 * @property {import('../kit/dec.js').Dec} value
 * @property {import('../kit/dec.js').Dec} owed
 * @property {import('../kit/dec.js').Dec} equity
 * @property {import('../kit/dec.js').Dec} ltv
 * @property {(string | null)} pmiRequest
 * @property {(string | null)} pmiEnds
 */

/**
 * @typedef {Object} ExpectedOut
 * @property {string} form
 * @property {(string | null)} issuer
 * @property {(string | null)} accountId
 * @property {(string | SaidOut)} why
 * @property {(DocumentOut | null)} document
 */

/**
 * @typedef {Object} ExpenseOut
 * @property {string} id
 * @property {string} date
 * @property {(number | null)} year
 * @property {string} kind
 * @property {string} kindLabel
 * @property {(string | null)} description
 * @property {import('../kit/dec.js').Dec} amount
 * @property {Array<DocumentRow>} documents
 * @property {number} version
 */

/**
 * A qualified expense as a draft saves it (S1.8.3), in its 529's account.
 * @typedef {Object} ExpenseRecord
 * @property {string} date
 * @property {(number | null)} [year]
 * @property {string} kind
 * @property {(string | null)} [description]
 * @property {import('../kit/dec.js').Dec} amount
 * @property {string} accountId
 */

/**
 * @typedef {Object} Expiring
 * @property {string} symbol
 * @property {number} days
 * @property {(boolean | null)} inTheMoney
 */

/**
 * An admin's correction of one shipped tax-table figure for a year (S16.11), as the tax
 * tables' draft saves it; the shipped value again deletes it.
 * @typedef {Object} FigureRecord
 * @property {number} year
 * @property {string} key
 * @property {unknown} value
 */

/**
 * @typedef {Object} Filer
 * @property {string} id
 * @property {string} name
 * @property {boolean} accepted
 */

/**
 * @typedef {Object} FilingOut
 * @property {string} id
 * @property {string} jurisdiction
 * @property {(string | null)} place
 * @property {string} form
 * @property {string} label
 * @property {(string | null)} amendsId
 * @property {(string | null)} filingStatus
 * @property {(string | null)} preparedBy
 * @property {(string | null)} sentBy
 * @property {string} progress
 * @property {(string | null)} dueDate
 * @property {(string | null)} extensionFiledOn
 * @property {(string | null)} extendedDue
 * @property {(string | null)} filedOn
 * @property {(string | null)} confirmation
 * @property {(string | null)} resultKind
 * @property {(import('../kit/dec.js').Dec | null)} resultAmount
 * @property {(string | null)} resultTransactionId
 * @property {(string | null)} resultPaid
 * @property {boolean} overdue
 * @property {Array<PaymentView>} payments
 * @property {CarriedView} carried
 * @property {Array<DocumentOut>} documents
 * @property {number} version
 */

/**
 * A filing as a draft saves it: its estimated payments are records of their own
 * (`EstPy`), so each keeps its matched transaction.
 * @typedef {Object} FilingRecord
 * @property {string} bookId
 * @property {("federal" | "state" | "local")} [jurisdiction]
 * @property {(string | null)} [place]
 * @property {string} [form]
 * @property {(string | null)} [amendsId]
 * @property {(string | null)} [filingStatus]
 * @property {(string | null)} [preparedBy]
 * @property {(string | null)} [sentBy]
 * @property {string} [progress]
 * @property {(string | null)} [dueDate]
 * @property {(string | null)} [extensionFiledOn]
 * @property {(string | null)} [extendedDue]
 * @property {(string | null)} [filedOn]
 * @property {(string | null)} [confirmation]
 * @property {(string | null)} [resultKind]
 * @property {(import('../kit/dec.js').Dec | null)} [resultAmount]
 * @property {(string | null)} [resultTransactionId]
 * @property {Carried} [carried]
 */

/**
 * @typedef {Object} FirstAdmin
 * @property {string} displayName
 * @property {string} sex
 * @property {string} email
 * @property {string} password
 */

/**
 * @typedef {Object} Flag
 * @property {PersonRef} person
 * @property {import('../kit/dec.js').Dec} given
 * @property {import('../kit/dec.js').Dec} exclusion
 */

/**
 * @typedef {Object} Flow
 * @property {string} name
 * @property {import('../kit/dec.js').Dec} amount
 */

/**
 * @typedef {Object} FollowIn
 * @property {boolean} following
 */

/**
 * @typedef {Object} Following
 * @property {string} planId
 * @property {string} name
 * @property {string} since
 * @property {import('../kit/dec.js').Dec} expected
 * @property {import('../kit/dec.js').Dec} actual
 * @property {import('../kit/dec.js').Dec} ahead
 */

/**
 * @typedef {Object} Form8615Out
 * @property {string} name
 * @property {import('../kit/dec.js').Dec} unearned
 * @property {import('../kit/dec.js').Dec} threshold
 * @property {Array<string>} accounts
 */

/**
 * @typedef {Object} Forms
 * @property {Array<string>} received
 * @property {Array<string>} filed
 * @property {Array<string>} statuses
 */

/**
 * Where type down's next match is (S13.8.5.4): its place in the list, or none.
 * @typedef {Object} Found
 * @property {(number | null)} at
 */

/**
 * @typedef {Object} FundOut
 * @property {string} accountId
 * @property {string} name
 * @property {(string | null)} institution
 * @property {import('../kit/dec.js').Dec} balance
 * @property {import('../kit/dec.js').Dec} contributed
 * @property {import('../kit/dec.js').Dec} granted
 */

/**
 * @typedef {Object} GainGroup
 * @property {string} key
 * @property {string} label
 * @property {import('../kit/dec.js').Dec} shortTerm
 * @property {import('../kit/dec.js').Dec} longTerm
 * @property {import('../kit/dec.js').Dec} total
 * @property {(import('../kit/dec.js').Dec | null)} [unknownTerm]
 */

/**
 * @typedef {Object} GainsView
 * @property {string} by
 * @property {(number | null)} year
 * @property {Array<GainGroup>} realized
 * @property {Array<GainGroup>} unrealized
 * @property {Array<NoBasis>} leftOut
 */

/**
 * A plan's budget from a year on, or a receiver's within it (`personId`); an empty amount
 * is none from then.
 * @typedef {Object} GiftBudgetRecord
 * @property {string} planId
 * @property {(string | null)} [personId]
 * @property {number} year
 * @property {(import('../kit/dec.js').Dec | null)} [amount]
 */

/**
 * @typedef {Object} GiftLineOut
 * @property {string} giftId
 * @property {string} lineId
 * @property {string} quantity
 * @property {string} id
 * @property {number} version
 */

/**
 * A line of a document kept with the gift, and how many of it the gift is (S7.8.9.3).
 * @typedef {Object} GiftLineRecord
 * @property {string} giftId
 * @property {string} lineId
 * @property {(number | string)} quantity
 */

/**
 * @typedef {Object} GiftOut
 * @property {string} id
 * @property {(string | null)} planId
 * @property {(string | null)} planTitle
 * @property {Array<PersonRef>} people
 * @property {(string | null)} occasion
 * @property {(string | null)} occasionName
 * @property {string} occasionLabel
 * @property {(number | null)} occasionYear
 * @property {string} description
 * @property {string} status
 * @property {(import('../kit/dec.js').Dec | null)} cost
 * @property {(Paid | null)} paid
 * @property {(string | null)} store
 * @property {(string | null)} link
 * @property {(string | null)} notes
 * @property {boolean} cash
 * @property {boolean} thankYou
 * @property {Array<string>} receivers
 * @property {string} madeBy
 * @property {string} madeByName
 * @property {Array<DocumentRow>} documents
 * @property {Access} access
 * @property {number} version
 */

/**
 * A gift plan the caller reads (S7.7): its own fields and sets, and what is worked out
 * for it: its name, this year's budgets, its next date and this year's spending.
 * @typedef {Object} GiftPlanRow
 * @property {string} id
 * @property {string} occasion
 * @property {(string | null)} holiday
 * @property {(string | null)} name
 * @property {(number | null)} month
 * @property {(number | null)} day
 * @property {(number | null)} year
 * @property {number} leadDays
 * @property {(string | null)} notes
 * @property {boolean} includeReceipts
 * @property {boolean} includeDocuments
 * @property {Array<string>} receivers
 * @property {Array<string>} givers
 * @property {Array<string>} giverGroups
 * @property {Array<string>} readers
 * @property {string} title
 * @property {string} occasionLabel
 * @property {Array<PersonRef>} people
 * @property {boolean} past
 * @property {Array<GroupLeftOut>} groupsLeaveOut
 * @property {Array<BudgetOut>} budgets
 * @property {(import('../kit/dec.js').Dec | null)} budget
 * @property {Array<ReceiverBudget>} receiverBudgets
 * @property {(NextDate | null)} next
 * @property {import('../kit/dec.js').Dec} spent
 * @property {Access} access
 * @property {number} version
 */

/**
 * A gift as a draft saves it (S7.8): within a plan or direct, with its people as a set,
 * a received one's receivers, and the documents kept with it (`documentIds`).
 * @typedef {Object} GiftRecord
 * @property {(string | null)} [planId]
 * @property {Array<string>} [people]
 * @property {(string | null)} [occasion]
 * @property {(string | null)} [occasionName]
 * @property {(number | null)} [occasionYear]
 * @property {string} description
 * @property {string} [status]
 * @property {(import('../kit/dec.js').Dec | null)} [cost]
 * @property {(string | null)} [transactionId]
 * @property {(string | null)} [store]
 * @property {(string | null)} [link]
 * @property {(string | null)} [notes]
 * @property {boolean} [cash]
 * @property {boolean} [thankYou]
 * @property {Array<string>} [receivers]
 * @property {Array<string>} [documentIds]
 */

/**
 * @typedef {Object} GiftTaxOut
 * @property {string} giver
 * @property {string} person
 * @property {import('../kit/dec.js').Dec} given
 * @property {import('../kit/dec.js').Dec} exclusion
 */

/**
 * @typedef {Object} GiftYearOut
 * @property {string} contributor
 * @property {string} name
 * @property {number} year
 * @property {import('../kit/dec.js').Dec} counted
 * @property {import('../kit/dec.js').Dec} exclusion
 * @property {boolean} over
 * @property {(number | null)} fromElection
 */

/**
 * @typedef {Object} Giver
 * @property {string} id
 * @property {string} name
 * @property {string} personId
 */

/**
 * @typedef {Object} GiverGroup
 * @property {string} id
 * @property {string} name
 * @property {Array<string>} memberIds
 */

/**
 * @typedef {Object} GivingOut
 * @property {Array<DonationRow>} deductible
 * @property {Array<DonationRow>} apart
 * @property {import('../kit/dec.js').Dec} deductibleTotal
 * @property {number} missingAcks
 * @property {Array<(string | SaidOut)>} notes
 */

/**
 * A year's giving plan as a draft saves it (S7.9.1).
 * @typedef {Object} GivingPlanRecord
 * @property {number} year
 * @property {string} [targetKind]
 * @property {(import('../kit/dec.js').Dec | null)} [percent]
 * @property {(import('../kit/dec.js').Dec | null)} [amount]
 * @property {string} [incomeBasis]
 * @property {(import('../kit/dec.js').Dec | null)} [income]
 * @property {string} [dafCounted]
 */

/**
 * A grant as the share dialog's draft saves it (S10.4): an item shared with one user or
 * one group, at Read or Write; with a linked server's person, at Read, with Include receipts
 * their images and text cross too (S11.5.1). It stays with its item and its grantee. Each
 * shareable kind saves its own (`AccountShareRecord`, …), its item a `targetId` of that kind.
 * @typedef {Object} GivingPlanShareRecord
 * @property {string} targetId
 * @property {(string | null)} [userId]
 * @property {(string | null)} [groupId]
 * @property {("read" | "write")} allow
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 */

/**
 * @typedef {Object} GivingView
 * @property {number} year
 * @property {(moolakata__ui__giving__PlanOut | null)} plan
 * @property {Array<moolakata__ui__giving__PlanOut>} shared
 * @property {import('../kit/dec.js').Dec} income
 * @property {import('../kit/dec.js').Dec} target
 * @property {import('../kit/dec.js').Dec} given
 * @property {import('../kit/dec.js').Dec} pace
 * @property {import('../kit/dec.js').Dec} pledged
 * @property {import('../kit/dec.js').Dec} projected
 * @property {Array<import('../kit/dec.js').Dec>} byMonth
 * @property {Array<Share>} byOrganization
 * @property {Array<Share>} byCause
 * @property {Array<Share>} byKind
 * @property {Array<YearPct>} history
 * @property {Array<FundOut>} funds
 * @property {number} missingAcks
 * @property {Array<(string | SaidOut)>} notes
 */

/**
 * @typedef {Object} GoalView
 * @property {(BeneficiaryOut | null)} beneficiary
 * @property {(ProjectionDetail | null)} projection
 * @property {number} others
 */

/**
 * What a DELETE took away (S13.8.1): its id (for a pair, its two keys joined by a slash),
 * when, and the version it had.
 * @typedef {Object} Gone
 * @property {string} id
 * @property {(string | null)} [deletedAt]
 * @property {(number | null)} [version]
 */

/**
 * @typedef {Object} Grantees
 * @property {Array<UserGrant>} users
 * @property {Array<GroupGrant>} groups
 * @property {Array<LinkedPeople>} links
 */

/**
 * @typedef {Object} GroupGrant
 * @property {string} id
 * @property {string} name
 * @property {("none" | "read" | "write")} allow
 * @property {number} members
 * @property {(string | null)} [shareId]
 * @property {number} [version]
 */

/**
 * A giver group holding a receiver, and the receivers it leaves out (S7.8.5).
 * @typedef {Object} GroupLeftOut
 * @property {string} groupId
 * @property {Array<string>} names
 */

/**
 * @typedef {Object} GroupPoint
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} total
 * @property {Object<string, import('../kit/dec.js').Dec>} groups
 */

/**
 * A group as an admin's draft saves it (S10.2): the built-in admins keep their name.
 * @typedef {Object} GroupRecord
 * @property {string} name
 * @property {boolean} [active]
 * @property {Array<string>} [memberIds]
 */

/**
 * @typedef {Object} GroupRow
 * @property {string} id
 * @property {string} name
 * @property {boolean} active
 * @property {(string | null)} builtIn
 * @property {Array<string>} memberIds
 * @property {string} createdAt
 * @property {number} version
 */

/**
 * @typedef {Object} GroupTotal
 * @property {string} group
 * @property {import('../kit/dec.js').Dec} total
 * @property {Array<string>} accounts
 * @property {boolean} inNetWorth
 */

/**
 * An account reserves are held in, and what is to move there (S7.10.4).
 * @typedef {Object} HeldInOut
 * @property {(string | null)} accountId
 * @property {string} accountName
 * @property {(string | null)} movedFromId
 * @property {(string | null)} movedFromName
 * @property {Array<ReserveHeld>} reserves
 * @property {import('../kit/dec.js').Dec} total
 * @property {import('../kit/dec.js').Dec} movedIn
 * @property {import('../kit/dec.js').Dec} reservesFlow
 * @property {import('../kit/dec.js').Dec} given
 * @property {import('../kit/dec.js').Dec} balance
 * @property {import('../kit/dec.js').Dec} toMove
 * @property {Array<BetweenOut>} between
 * @property {number} withdrawals
 * @property {(number | null)} limit
 * @property {boolean} overLimit
 * @property {Array<LandedOut>} unassigned
 * @property {Array<TransferIn>} transfers
 */

/**
 * A holding as it stood on a day, that a corporate action may be recorded on.
 * @typedef {Object} HeldOn
 * @property {string} accountId
 * @property {string} accountName
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {string} instrumentClass
 * @property {string} side
 * @property {(string | null)} [underlyingId]
 * @property {(string | null)} [underlyingSymbol]
 */

/**
 * @typedef {Object} HoldingCheckRow
 * @property {string} label
 * @property {(string | null)} instrumentId
 * @property {(string | null)} symbol
 * @property {(import('../kit/dec.js').Dec | null)} statement
 * @property {(import('../kit/dec.js').Dec | null)} held
 * @property {(import('../kit/dec.js').Dec | null)} difference
 * @property {(import('../kit/dec.js').Dec | null)} statementBasis
 * @property {(import('../kit/dec.js').Dec | null)} heldBasis
 * @property {boolean} cash
 * @property {boolean} ok
 */

/**
 * @typedef {Object} HoldingRow
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {(string | null)} name
 * @property {string} instrumentClass
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(import('../kit/dec.js').Dec | null)} costBasis
 * @property {(import('../kit/dec.js').Dec | null)} price
 * @property {(string | null)} priceAsOf
 * @property {(string | null)} priceSource
 * @property {boolean} stale
 * @property {boolean} unknownSymbol
 * @property {(import('../kit/dec.js').Dec | null)} value
 * @property {(import('../kit/dec.js').Dec | null)} gain
 * @property {(import('../kit/dec.js').Dec | null)} [day]
 * @property {Array<LotRow>} lots
 */

/**
 * @typedef {Object} HoldingTotal
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {(string | null)} name
 * @property {string} instrumentClass
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(import('../kit/dec.js').Dec | null)} price
 * @property {(string | null)} priceAsOf
 * @property {(string | null)} priceSource
 * @property {boolean} stale
 * @property {(import('../kit/dec.js').Dec | null)} value
 * @property {(import('../kit/dec.js').Dec | null)} costBasis
 * @property {(import('../kit/dec.js').Dec | null)} gain
 * @property {(import('../kit/dec.js').Dec | null)} weight
 * @property {Array<string>} accounts
 * @property {(import('../kit/dec.js').Dec | null)} [day]
 * @property {Array<PortfolioLot>} [lots]
 */

/**
 * @typedef {Object} Holdings
 * @property {import('../kit/dec.js').Dec} cash
 * @property {import('../kit/dec.js').Dec} total
 * @property {Array<HoldingRow>} holdings
 * @property {Array<Object<string, unknown>>} problems
 */

/**
 * @typedef {Object} HolidayOut
 * @property {string} key
 * @property {string} label
 * @property {(string | null)} date
 */

/**
 * @typedef {Object} IgnoredLine
 * @property {string} institution
 * @property {("bank" | "brokerage")} kind
 * @property {string} start
 */

/**
 * @typedef {Object} ImportRow
 * @property {string} id
 * @property {string} format
 * @property {string} fileName
 * @property {(string | null)} coveredFrom
 * @property {(string | null)} coveredTo
 * @property {number} added
 * @property {number} matched
 * @property {number} changed
 * @property {number} leftOutRows
 * @property {string} userName
 * @property {string} createdAt
 */

/**
 * @typedef {Object} ImprovementOut
 * @property {string} id
 * @property {string} date
 * @property {string} description
 * @property {import('../kit/dec.js').Dec} amount
 * @property {number} version
 */

/**
 * @typedef {Object} ImprovementRecord
 * @property {string} date
 * @property {string} description
 * @property {import('../kit/dec.js').Dec} amount
 * @property {string} itemId
 */

/**
 * A budget counting a transaction, what it counts as there, and its leave-out (S7.3.5).
 * @typedef {Object} InBudget
 * @property {string} budgetId
 * @property {string} name
 * @property {(string | null)} countsAs
 * @property {boolean} leftOut
 * @property {Access} access
 */

/**
 * @typedef {Object} IncomeOut
 * @property {Array<PayerOut>} payers
 * @property {import('../kit/dec.js').Dec} interestTotal
 * @property {import('../kit/dec.js').Dec} ordinary
 * @property {import('../kit/dec.js').Dec} qualified
 * @property {import('../kit/dec.js').Dec} capitalGainDistributions
 * @property {import('../kit/dec.js').Dec} returnOfCapital
 * @property {Array<Amount>} foreignTax
 * @property {Array<Amount>} cryptoIncome
 */

/**
 * A share crossing the link, either way, as an admin here sees it (S11.3, S11.7): its
 * kind, owner, date and who it names, never its name or figures.
 * @typedef {Object} Incoming
 * @property {string} kind
 * @property {string} ownerName
 * @property {string} sharedAt
 * @property {Array<string>} names
 * @property {boolean} includeReceipts
 * @property {boolean} includeDocuments
 */

/**
 * @typedef {Object} InstitutionAccount
 * @property {string} name
 * @property {(string | null)} last4
 */

/**
 * @typedef {Object} InvestedOut
 * @property {string} assetClass
 * @property {string} setName
 * @property {import('../kit/dec.js').Dec} rate
 * @property {import('../kit/dec.js').Dec} contributed
 * @property {import('../kit/dec.js').Dec} value
 * @property {import('../kit/dec.js').Dec} gain
 */

/**
 * @typedef {Object} Invitation
 * @property {string} code
 * @property {moolakata__ui__links__LinkOut} link
 */

/**
 * @typedef {Object} InvitationInfo
 * @property {string} username
 * @property {string} displayName
 * @property {string} household
 */

/**
 * @typedef {Object} IssueOut
 * @property {string} kind
 * @property {(string | SaidOut)} text
 * @property {(string | null)} link
 */

/**
 * @typedef {Object} ItemDetail
 * @property {string} id
 * @property {string} accountId
 * @property {string} name
 * @property {(string | null)} category
 * @property {string} acquiredOn
 * @property {string} acquiredHow
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {string} valuation
 * @property {(string | null)} metal
 * @property {(import('../kit/dec.js').Dec | null)} fineOunces
 * @property {import('../kit/dec.js').Dec} basis
 * @property {import('../kit/dec.js').Dec} value
 * @property {import('../kit/dec.js').Dec} gain
 * @property {import('../kit/dec.js').Dec} years
 * @property {(ValuationOut | null)} latest
 * @property {boolean} stale
 * @property {(Sale | null)} sale
 * @property {Array<SecuredLoan>} loans
 * @property {(import('../kit/dec.js').Dec | null)} equity
 * @property {number} version
 * @property {(string | null)} heldFrom
 * @property {(string | null)} description
 * @property {import('../kit/dec.js').Dec} costBasis
 * @property {(string | null)} location
 * @property {(string | null)} serial
 * @property {(string | null)} condition
 * @property {(import('../kit/dec.js').Dec | null)} insuredValue
 * @property {(string | null)} policy
 * @property {(string | null)} notes
 * @property {(import('../kit/dec.js').Dec | null)} unitWeight
 * @property {(string | null)} weightUnit
 * @property {(import('../kit/dec.js').Dec | null)} purity
 * @property {import('../kit/dec.js').Dec} sellPremium
 * @property {(import('../kit/dec.js').Dec | null)} depreciationRate
 * @property {(string | null)} address
 * @property {(import('../kit/dec.js').Dec | null)} closingCosts
 * @property {boolean} personalUse
 * @property {(import('../kit/dec.js').Dec | null)} spot
 * @property {(string | null)} spotAsOf
 * @property {Array<ValuationOut>} valuations
 * @property {Array<ImprovementOut>} improvements
 * @property {Array<PeriodOut>} residencePeriods
 * @property {Array<DocumentRow>} documents
 * @property {Access} access
 */

/**
 * An item's value at each month's end, and today's or its sale's: one series, not rows.
 * @typedef {Object} ItemHistory
 * @property {Array<Array<unknown>>} points
 */

/**
 * An item as a draft saves it, with its sale (S1.10.5) and the photos and documents kept
 * with it (`documentIds`, a set of uploaded documents). Its valuations and improvements are
 * records of their own.
 * @typedef {Object} ItemRecord
 * @property {string} name
 * @property {(string | null)} [category]
 * @property {(string | null)} [description]
 * @property {string} acquiredOn
 * @property {string} [acquiredHow]
 * @property {(string | null)} [heldFrom]
 * @property {import('../kit/dec.js').Dec} costBasis
 * @property {import('../kit/dec.js').Dec} [quantity]
 * @property {(string | null)} [location]
 * @property {(string | null)} [serial]
 * @property {(string | null)} [condition]
 * @property {(import('../kit/dec.js').Dec | null)} [insuredValue]
 * @property {(string | null)} [policy]
 * @property {(string | null)} [notes]
 * @property {string} [valuation]
 * @property {(string | null)} [metal]
 * @property {(import('../kit/dec.js').Dec | null)} [unitWeight]
 * @property {(string | null)} [weightUnit]
 * @property {(string | null)} [purity]
 * @property {import('../kit/dec.js').Dec} [sellPremium]
 * @property {(import('../kit/dec.js').Dec | null)} [depreciationRate]
 * @property {(string | null)} [address]
 * @property {(import('../kit/dec.js').Dec | null)} [closingCosts]
 * @property {boolean} [personalUse]
 * @property {string} accountId
 * @property {(string | null)} [soldOn]
 * @property {(import('../kit/dec.js').Dec | null)} [proceeds]
 * @property {(import('../kit/dec.js').Dec | null)} [saleFees]
 * @property {Array<string>} [documentIds]
 */

/**
 * @typedef {Object} ItemRow
 * @property {string} id
 * @property {string} accountId
 * @property {string} name
 * @property {(string | null)} category
 * @property {string} acquiredOn
 * @property {string} acquiredHow
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {string} valuation
 * @property {(string | null)} metal
 * @property {(import('../kit/dec.js').Dec | null)} fineOunces
 * @property {import('../kit/dec.js').Dec} basis
 * @property {import('../kit/dec.js').Dec} value
 * @property {import('../kit/dec.js').Dec} gain
 * @property {import('../kit/dec.js').Dec} years
 * @property {(ValuationOut | null)} latest
 * @property {boolean} stale
 * @property {(Sale | null)} sale
 * @property {Array<SecuredLoan>} loans
 * @property {(import('../kit/dec.js').Dec | null)} equity
 * @property {number} version
 */

/**
 * @typedef {Object} ItemsView
 * @property {Array<ItemRow>} items
 * @property {Array<MetalOut>} metals
 * @property {import('../kit/dec.js').Dec} value
 * @property {import('../kit/dec.js').Dec} basis
 * @property {import('../kit/dec.js').Dec} gain
 */

/**
 * @typedef {Object} JobOut
 * @property {string} id
 * @property {string} kind
 * @property {string} state
 * @property {import('../kit/dec.js').Dec} progress
 * @property {(Object<string, unknown> | null)} result
 * @property {(Object<string, unknown> | null)} error
 */

/**
 * @typedef {Object} KeepIn
 * @property {(string | null)} [periodStart]
 * @property {(string | null)} [periodEnd]
 */

/**
 * @typedef {Object} KeyStorage
 * @property {string} fingerprint
 * @property {string} created
 * @property {number} ageDays
 * @property {number} reminderMonths
 * @property {boolean} reminderDue
 * @property {string} dataKeyCreated
 * @property {Array<PreviousKeyOut>} previous
 * @property {Array<Confirmation_Output>} confirmations
 * @property {number} databaseBytes
 * @property {number} secrets
 * @property {number} documents
 * @property {(ReencryptScheduled | null)} [scheduled]
 * @property {(ReencryptReport | null)} [lastReencryption]
 * @property {(RestoreReport | null)} [lastRestore]
 */

/**
 * @typedef {Object} KeyTest
 * @property {boolean} ok
 * @property {Array<CheckOut>} checks
 */

/**
 * @typedef {Object} LandedOut
 * @property {(string | null)} transactionId
 * @property {(string | null)} date
 * @property {(string | null)} payee
 * @property {import('../kit/dec.js').Dec} amount
 * @property {import('../kit/dec.js').Dec} free
 */

/**
 * @typedef {Object} LastYear
 * @property {string} filing
 * @property {CarriedView} figures
 * @property {string} filers
 * @property {boolean} joint
 * @property {Object<string, string>} names
 * @property {(string | null)} resultKind
 * @property {(import('../kit/dec.js').Dec | null)} resultAmount
 */

/**
 * An account the budget doesn't count that often receives transfers from its accounts.
 * @typedef {Object} LeftOut
 * @property {string} accountId
 * @property {string} name
 * @property {number} transfers
 */

/**
 * @typedef {Object} LeftOutIn
 * @property {Array<string>} rows
 */

/**
 * A loan's row an import left out, dated before the loan starts (S1.9.3), as a draft takes
 * it away (Leave Them Out): kept by its import, never made or changed here.
 * @typedef {Object} LeftOutRecord
 * @property {string} importId
 * @property {string} date
 * @property {string} kind
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} [payee]
 * @property {(string | SaidOut)} reason
 */

/**
 * @typedef {Object} LeftOutRow
 * @property {string} importId
 * @property {string} date
 * @property {string} kind
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} [payee]
 * @property {(string | SaidOut)} reason
 * @property {string} id
 * @property {number} version
 * @property {boolean} fits
 * @property {Access} access
 */

/**
 * @typedef {Object} LegIn
 * @property {string} instrumentId
 * @property {(import('../kit/dec.js').Dec | null)} [quantity]
 */

/**
 * @typedef {Object} LegOut
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {string} kind
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {import('../kit/dec.js').Dec} cost
 * @property {(import('../kit/dec.js').Dec | null)} value
 * @property {(import('../kit/dec.js').Dec | null)} strike
 * @property {(string | null)} expiry
 * @property {import('../kit/dec.js').Dec} realized
 * @property {(string | null)} addedOn
 * @property {(string | null)} closedOn
 */

/**
 * A plan line as a draft saves it: the line holds from `fromMonth` on, earlier months
 * keeping the plan they had (S7.1.2).
 * @typedef {Object} LineIn
 * @property {string} budgetId
 * @property {string} categoryId
 * @property {string} fromMonth
 * @property {import('../kit/dec.js').Dec} amount
 * @property {boolean} [out]
 * @property {("month" | "year")} [cadence]
 * @property {boolean} [rollover]
 * @property {("carry" | "next")} [overspend]
 * @property {(string | null)} [projectionId]
 * @property {(import('../kit/dec.js').Dec | null)} [target]
 * @property {(string | null)} [heldInId]
 */

/**
 * A plan line as it is stored (S7.1.2), which a dialog's draft starts from (S12.15.1).
 * @typedef {Object} LineOut
 * @property {string} id
 * @property {number} version
 * @property {string} budgetId
 * @property {string} categoryId
 * @property {string} fromMonth
 * @property {import('../kit/dec.js').Dec} amount
 * @property {string} cadence
 * @property {boolean} rollover
 * @property {string} overspend
 * @property {(string | null)} projectionId
 * @property {(import('../kit/dec.js').Dec | null)} target
 * @property {(string | null)} heldInId
 */

/**
 * @typedef {Object} LinkedFile
 * @property {string} id
 * @property {string} itemId
 * @property {string} contentType
 * @property {number} length
 * @property {(string | null)} thumbnail
 * @property {Object<string, unknown>} meta
 * @property {boolean} [arrived]
 * @property {Array<AboutPerson>} [about]
 */

/**
 * @typedef {Object} LinkedPeople
 * @property {string} linkId
 * @property {string} serverName
 * @property {(string | null)} householdName
 * @property {boolean} includeReceipts
 * @property {boolean} includeDocuments
 * @property {Array<UserGrant>} users
 */

/**
 * A linked server's documents about a person here, one link's (S11.5.1.2): its files,
 * none when it shares no document with the reader, or none while its copy is locked.
 * @typedef {Object} LinkedPersonFiles
 * @property {string} linkId
 * @property {string} serverName
 * @property {boolean} locked
 * @property {Array<LinkedFile>} files
 */

/**
 * @typedef {Object} LinkedRow
 * @property {string} id
 * @property {string} kind
 * @property {string} name
 * @property {string} ownerName
 * @property {string} asOf
 * @property {(Object<string, unknown> | null)} row
 */

/**
 * @typedef {Object} LinksView
 * @property {string} fingerprint
 * @property {(string | null)} address
 * @property {(string | null)} [certificate]
 * @property {Array<moolakata__ui__links__LinkOut>} links
 */

/**
 * How the listener runs, read only, as `moolakata.toml` sets it (S13.3, S16.14).
 * @typedef {Object} Listener
 * @property {string} mode
 * @property {number} port
 * @property {Array<string>} trustedProxies
 * @property {(string | null)} certificate
 */

/**
 * @typedef {Object} LivedInOut
 * @property {string} name
 * @property {import('../kit/dec.js').Dec} years
 */

/**
 * @typedef {Object} LoanOut
 * @property {string} account
 * @property {string} form
 * @property {import('../kit/dec.js').Dec} interest
 * @property {import('../kit/dec.js').Dec} pmi
 * @property {import('../kit/dec.js').Dec} propertyTax
 * @property {(string | null)} securedBy
 * @property {import('../kit/dec.js').Dec} points
 * @property {(string | null)} pointsPurpose
 */

/**
 * A loan's terms as a draft saves them: set when the loan is made, corrected later (an
 * ARM's resets, a recast).
 * @typedef {Object} LoanRecord
 * @property {import('../kit/dec.js').Dec} principal
 * @property {string} startDate
 * @property {number} termMonths
 * @property {import('../kit/dec.js').Dec} rate
 * @property {string} [method]
 * @property {(import('../kit/dec.js').Dec | null)} [payment]
 * @property {(import('../kit/dec.js').Dec | null)} [escrowTax]
 * @property {(import('../kit/dec.js').Dec | null)} [escrowInsurance]
 * @property {(import('../kit/dec.js').Dec | null)} [pmi]
 * @property {(number | null)} [drawMonths]
 * @property {Array<Reset>} [resets]
 * @property {Array<Recast>} [recasts]
 * @property {(import('../kit/dec.js').Dec | null)} [originalValue]
 * @property {(import('../kit/dec.js').Dec | null)} [points]
 * @property {(string | null)} [pointsPaidOn]
 * @property {(string | null)} [pointsPurpose]
 * @property {(string | null)} [securedById]
 * @property {string} [budgetCounting]
 * @property {(string | null)} [budgetCategoryId]
 * @property {(string | null)} [interestCategoryId]
 * @property {(string | null)} [escrowCategoryId]
 * @property {(string | null)} [pmiCategoryId]
 * @property {(string | null)} [feesCategoryId]
 * @property {(string | null)} [principalCategoryId]
 * @property {(string | null)} [paymentsMode]
 * @property {string} accountId
 */

/**
 * @typedef {Object} LoanView
 * @property {(TermsOut | null)} terms
 * @property {import('../kit/dec.js').Dec} balance
 * @property {import('../kit/dec.js').Dec} rate
 * @property {import('../kit/dec.js').Dec} payment
 * @property {import('../kit/dec.js').Dec} total
 * @property {(string | null)} nextDate
 * @property {(string | null)} payoffDate
 * @property {(string | null)} originalPayoff
 * @property {import('../kit/dec.js').Dec} interestPaid
 * @property {import('../kit/dec.js').Dec} interestAhead
 * @property {import('../kit/dec.js').Dec} principalThisYear
 * @property {import('../kit/dec.js').Dec} overpaid
 * @property {(string | null)} [interestOnlyUntil]
 * @property {(string | null)} [paymentsResolved]
 * @property {(string | null)} [paymentsAutomatic]
 * @property {number} missed
 * @property {import('../kit/dec.js').Dec} overdue
 * @property {Array<moolakata__ui__loans__RowOut>} rows
 * @property {(ServicerCheck | null)} servicer
 * @property {(Equity | null)} [equity]
 * @property {(Following | null)} [following]
 * @property {number} [version]
 */

/**
 * @typedef {Object} LockState
 * @property {boolean} locked
 * @property {boolean} [uninitialized]
 * @property {boolean} [needsAdmin]
 * @property {(string | null)} fingerprint
 * @property {string} version
 * @property {(Reencrypting | null)} [reencrypting]
 * @property {(string | null)} [error]
 */

/**
 * @typedef {Object} Login
 * @property {string} login
 */

/**
 * An open lot a sale may pick from, as held on the sale's day (S2.3).
 * @typedef {Object} LotChoice
 * @property {string} lotId
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {string} acquiredOn
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(import('../kit/dec.js').Dec | null)} basis
 * @property {boolean} longTerm
 * @property {("fifo" | "lifo" | "hifo" | "first-in" | "average")} restBy
 */

/**
 * @typedef {Object} LotOut
 * @property {string} acquiredOn
 * @property {(string | null)} heldFrom
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(import('../kit/dec.js').Dec | null)} basis
 * @property {number} days
 * @property {(boolean | null)} longTerm
 */

/**
 * How much of a lot a sale takes, picked (S2.3, specific identification), as a draft
 * saves it: a record of its own, kept with the sale.
 * @typedef {Object} LotPickRecord
 * @property {string} saleId
 * @property {string} lotId
 * @property {import('../kit/dec.js').Dec} quantity
 */

/**
 * @typedef {Object} LotRow
 * @property {(string | null)} lotId
 * @property {string} acquiredOn
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(import('../kit/dec.js').Dec | null)} basis
 * @property {boolean} basisMissing
 * @property {boolean} standIn
 * @property {(boolean | null)} longTerm
 * @property {boolean} [acquiredMissing]
 */

/**
 * @typedef {Object} Lump
 * @property {(string | null)} [date]
 * @property {(import('../kit/dec.js').Dec | null)} [amount]
 */

/**
 * @typedef {Object} LumpView
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} amount
 */

/**
 * @typedef {Object} MappingIn
 * @property {Object<string, unknown>} mapping
 * @property {boolean} [save]
 */

/**
 * @typedef {Object} Me
 * @property {string} id
 * @property {string} username
 * @property {string} displayName
 * @property {(string | null)} email
 * @property {(string | null)} avatar
 * @property {boolean} admin
 * @property {string} timeZone
 * @property {string} zone
 * @property {string} bitcoinUnit
 */

/**
 * @typedef {Object} MergeIn
 * @property {string} into
 * @property {Object<string, string>} [children]
 */

/**
 * @typedef {Object} MergeOut
 * @property {CategoryOut} into
 */

/**
 * The budgets the reader sees whose plans the merge changes.
 * @typedef {Object} MergePreview
 * @property {Array<string>} budgets
 */

/**
 * @typedef {Object} MetalOut
 * @property {string} metal
 * @property {import('../kit/dec.js').Dec} ounces
 * @property {import('../kit/dec.js').Dec} cost
 * @property {(import('../kit/dec.js').Dec | null)} averageCost
 * @property {(import('../kit/dec.js').Dec | null)} spot
 * @property {(string | null)} spotAsOf
 * @property {import('../kit/dec.js').Dec} value
 * @property {import('../kit/dec.js').Dec} gain
 */

/**
 * An admin's correction of one bitcoin model's shipped figure (S16.19), as the section's
 * draft saves it; the shipped value again deletes it.
 * @typedef {Object} ModelFigureRecord
 * @property {string} key
 * @property {unknown} value
 */

/**
 * @typedef {Object} ModelFigureRow
 * @property {string} key
 * @property {string} label
 * @property {string} kind
 * @property {string} model
 * @property {number} value
 * @property {number} shipped
 * @property {boolean} corrected
 * @property {(string | null)} [figureId]
 * @property {number} [version]
 */

/**
 * @typedef {Object} ModelHead
 * @property {string} key
 * @property {string} name
 * @property {string} source
 */

/**
 * @typedef {Object} ModelRow
 * @property {string} model
 * @property {Array<Array<unknown>>} path
 * @property {Object<string, (number | null)>} at
 * @property {string} record
 */

/**
 * @typedef {Object} ModelTables
 * @property {Array<ModelHead>} models
 * @property {Array<ModelFigureRow>} rows
 */

/**
 * @typedef {Object} ModelsView
 * @property {(import('../kit/dec.js').Dec | null)} price
 * @property {Array<ModelRow>} rows
 * @property {Array<Array<unknown>>} history
 */

/**
 * @typedef {Object} MonthRow
 * @property {string} categoryId
 * @property {string} label
 * @property {string} kind
 * @property {string} cadence
 * @property {boolean} rollover
 * @property {import('../kit/dec.js').Dec} planned
 * @property {import('../kit/dec.js').Dec} carried
 * @property {import('../kit/dec.js').Dec} actual
 * @property {import('../kit/dec.js').Dec} remaining
 * @property {string} state
 * @property {(string | null)} fromPlan
 * @property {string} overspend
 * @property {(string | null)} projectionId
 * @property {(string | null)} projectionName
 * @property {(import('../kit/dec.js').Dec | null)} projectionMonthly
 * @property {import('../kit/dec.js').Dec} moved
 * @property {(import('../kit/dec.js').Dec | null)} target
 * @property {(string | null)} heldInId
 * @property {(import('../kit/dec.js').Dec | null)} balance
 * @property {import('../kit/dec.js').Dec} putIn
 * @property {import('../kit/dec.js').Dec} unbacked
 */

/**
 * @typedef {Object} MonthView
 * @property {string} month
 * @property {Array<MonthRow>} rows
 * @property {Array<Unplanned>} unplanned
 * @property {import('../kit/dec.js').Dec} income
 * @property {import('../kit/dec.js').Dec} expectedIncome
 * @property {import('../kit/dec.js').Dec} spent
 * @property {import('../kit/dec.js').Dec} saved
 * @property {Array<MovedRow>} moved
 * @property {Array<MoveOut>} moves
 * @property {(import('../kit/dec.js').Dec | null)} toBudget
 * @property {(import('../kit/dec.js').Dec | null)} assigned
 * @property {(import('../kit/dec.js').Dec | null)} assignedByMoves
 * @property {Array<CardLine>} cards
 * @property {import('../kit/dec.js').Dec} available
 * @property {import('../kit/dec.js').Dec} left
 * @property {import('../kit/dec.js').Dec} unbacked
 * @property {import('../kit/dec.js').Dec} yearlySpent
 * @property {number} uncategorized
 * @property {number} daysLeft
 * @property {number} version
 */

/**
 * An amount put from one category to another for the month (S7.11).
 * @typedef {Object} MoveOut
 * @property {string} id
 * @property {(string | null)} fromCategoryId
 * @property {string} fromLabel
 * @property {(string | null)} toCategoryId
 * @property {string} toLabel
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} note
 * @property {string} byName
 * @property {string} createdAt
 * @property {boolean} landed
 * @property {number} version
 */

/**
 * A move as a draft makes it (S7.11): made, or deleted to undo it. With a transaction,
 * landed money given to a reserve held where it landed, or to no category: kept as the
 * account's own (S7.10.5); its month is the one it is given in, never before it landed.
 * @typedef {Object} MoveRecord
 * @property {string} month
 * @property {(string | null)} [fromCategoryId]
 * @property {(string | null)} [toCategoryId]
 * @property {(string | null)} [cardId]
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} [note]
 * @property {string} budgetId
 * @property {(string | null)} [transactionId]
 */

/**
 * A transfer between one of the budget's accounts and one it doesn't count, with no
 * category: it counts nowhere until sorted (S7.3.2). One in an account not shared with the
 * viewer has no transaction id, date, payee or other account: that account's rows that left
 * the budget are added into one, and those that entered it into another (S7.1.1).
 * @typedef {Object} MovedRow
 * @property {(string | null)} transactionId
 * @property {(string | null)} date
 * @property {string} accountName
 * @property {(string | null)} otherAccountName
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} payee
 */

/**
 * A rollover, or a conversion to Roth with its taxed part by Form 8606 (S8.6).
 * @typedef {Object} MovementOut
 * @property {string} date
 * @property {string} fromAccount
 * @property {string} toAccount
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(import('../kit/dec.js').Dec | null)} taxable
 * @property {(string | null)} waiting
 */

/**
 * @typedef {Object} Named
 * @property {string} id
 * @property {string} name
 * @property {boolean} deleted
 */

/**
 * @typedef {Object} NetWorthSeries
 * @property {Array<GroupPoint>} points
 * @property {Array<string>} groups
 */

/**
 * @typedef {Object} NextDate
 * @property {string} date
 * @property {number} days
 * @property {(number | null)} turns
 */

/**
 * An instrument with lots open whose cost basis is missing: left out of the unrealized
 * gains, and named under them as the table groups them (S3.9): by instrument, or within each
 * account (`accountId` and `accountName` then, None by instrument).
 * @typedef {Object} NoBasis
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {number} lots
 * @property {(string | null)} [accountId]
 * @property {(string | null)} [accountName]
 */

/**
 * @typedef {Object} Offer
 * @property {string} transactionId
 * @property {string} date
 * @property {(string | null)} payee
 * @property {string} accountName
 * @property {import('../kit/dec.js').Dec} free
 */

/**
 * @typedef {Object} Offered
 * @property {string} token
 * @property {Array<string>} words
 * @property {string} fingerprint
 * @property {string} serverName
 * @property {string} made
 * @property {Array<number>} check
 */

/**
 * @typedef {Object} Op
 * @property {("create" | "update" | "delete")} op
 * @property {string} entity
 * @property {string} id
 * @property {(number | null)} [version]
 * @property {Object<string, unknown>} [fields]
 */

/**
 * @typedef {Object} OpenContract
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {string} right
 * @property {import('../kit/dec.js').Dec} strike
 * @property {string} expiry
 * @property {(string | null)} root
 * @property {Array<string>} held
 */

/**
 * @typedef {Object} OpenRow
 * @property {string} accountId
 * @property {string} accountName
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {(string | null)} name
 * @property {string} instrumentClass
 * @property {string} side
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(import('../kit/dec.js').Dec | null)} cost
 * @property {(import('../kit/dec.js').Dec | null)} averageCost
 * @property {(import('../kit/dec.js').Dec | null)} value
 * @property {(string | null)} priceSource
 * @property {(string | null)} priceAsOf
 * @property {boolean} stale
 * @property {boolean} unknownSymbol
 * @property {(import('../kit/dec.js').Dec | null)} unrealized
 * @property {(import('../kit/dec.js').Dec | null)} unrealizedPct
 * @property {import('../kit/dec.js').Dec} realized
 * @property {string} term
 * @property {number} days
 * @property {Array<LotOut>} lots
 * @property {(string | null)} [expiry]
 * @property {(number | null)} [daysToExpiry]
 * @property {(boolean | null)} [inTheMoney]
 * @property {(string | null)} [underlyingId]
 * @property {(string | null)} [underlyingSymbol]
 */

/**
 * @typedef {Object} OpenedEmail
 * @property {string} id
 * @property {string} text
 */

/**
 * @typedef {Object} OptionTradeRow
 * @property {string} accountId
 * @property {string} accountName
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {string} side
 * @property {import('../kit/dec.js').Dec} contracts
 * @property {string} opened
 * @property {(string | null)} closed
 * @property {(string | null)} how
 * @property {import('../kit/dec.js').Dec} premiumIn
 * @property {import('../kit/dec.js').Dec} premiumOut
 * @property {(import('../kit/dec.js').Dec | null)} value
 * @property {(import('../kit/dec.js').Dec | null)} pl
 * @property {import('../kit/dec.js').Dec} capitalRequired
 * @property {(import('../kit/dec.js').Dec | null)} returnPct
 * @property {(string | null)} [adjustedFrom]
 * @property {(string | null)} [adjustedOn]
 */

/**
 * @typedef {Object} OrganizationOut
 * @property {string} name
 * @property {(string | null)} [ein]
 * @property {boolean} [deductible]
 * @property {Array<string>} [causes]
 * @property {(import('../kit/dec.js').Dec | null)} [pledge]
 * @property {(string | null)} [pledgeEvery]
 * @property {(string | null)} [notes]
 * @property {string} id
 * @property {import('../kit/dec.js').Dec} given
 * @property {Access} access
 * @property {number} version
 */

/**
 * An organization as a draft saves it (S7.9.5), added to the plan shown.
 * @typedef {Object} OrganizationRecord
 * @property {string} name
 * @property {(string | null)} [ein]
 * @property {boolean} [deductible]
 * @property {Array<string>} [causes]
 * @property {(import('../kit/dec.js').Dec | null)} [pledge]
 * @property {(string | null)} [pledgeEvery]
 * @property {(string | null)} [notes]
 * @property {(string | null)} [planId]
 */

/**
 * A part that isn't a security (S5.2.3): what a loan owes (negative) or an item.
 * @typedef {Object} OtherHolding
 * @property {string} kind
 * @property {string} name
 * @property {string} account
 * @property {string} accountId
 * @property {string} accountType
 * @property {import('../kit/dec.js').Dec} value
 * @property {(import('../kit/dec.js').Dec | null)} weight
 */

/**
 * Whether a result is out of date: a row its query keeps arrived after its first read.
 * @typedef {Object} OutOfDate
 * @property {boolean} outOfDate
 */

/**
 * An email in the outbox (S16.2), by its recipient, its kind and when it was queued, never
 * its words, which are Courier's alone (S19.7.3.4): waiting, with its tries, the last one's
 * error and when it is tried next; sent, with when and the SMTP server's reply; or failed,
 * with when and why.
 * @typedef {Object} OutboxEmail
 * @property {string} id
 * @property {string} recipient
 * @property {string} kind
 * @property {boolean} written
 * @property {string} queuedAt
 * @property {string} state
 * @property {number} tries
 * @property {(string | null)} triedAt
 * @property {(string | null)} nextAt
 * @property {(string | null)} sentAt
 * @property {(string | null)} failedAt
 * @property {(string | null)} reply
 * @property {(string | SaidOut | null)} error
 */

/**
 * @typedef {Object} OutcomeOut
 * @property {(string | null)} payoffDate
 * @property {number} months
 * @property {import('../kit/dec.js').Dec} interest
 * @property {import('../kit/dec.js').Dec} paid
 * @property {import('../kit/dec.js').Dec} payment
 * @property {import('../kit/dec.js').Dec} paymentAfter
 * @property {import('../kit/dec.js').Dec} fees
 * @property {number} monthsSaved
 * @property {import('../kit/dec.js').Dec} interestSaved
 * @property {Array<moolakata__ui__loans__Point>} balances
 */

/**
 * @typedef {Object} Overspent
 * @property {string} categoryId
 * @property {string} label
 * @property {import('../kit/dec.js').Dec} over
 */

/**
 * @typedef {Object} Page_AccountRow_
 * @property {Array<AccountRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_ActivityItem_
 * @property {Array<ActivityItem>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_ActivitySubject_
 * @property {Array<ActivitySubject>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_Adjustable_
 * @property {Array<Adjustable>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_AwaitingRow_
 * @property {Array<AwaitingRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_BudgetAccountOut_
 * @property {Array<BudgetAccountOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_BudgetRow_
 * @property {Array<BudgetRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_CandidateOut_
 * @property {Array<CandidateOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_Candidate_
 * @property {Array<Candidate>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_CategoryOut_
 * @property {Array<CategoryOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_Close_
 * @property {Array<Close>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_ConnectionOut_
 * @property {Array<ConnectionOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_DocumentLineOut_
 * @property {Array<DocumentLineOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_DocumentRow_
 * @property {Array<DocumentRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_DonationOut_
 * @property {Array<DonationOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_GiftLineOut_
 * @property {Array<GiftLineOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_GiftOut_
 * @property {Array<GiftOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_GiftPlanRow_
 * @property {Array<GiftPlanRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_GroupRow_
 * @property {Array<GroupRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_HeldOn_
 * @property {Array<HeldOn>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_HolidayOut_
 * @property {Array<HolidayOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_Household_
 * @property {Array<moolakata__ui__linked__Household>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_IgnoredLine_
 * @property {Array<IgnoredLine>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_ImportRow_
 * @property {Array<ImportRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_InBudget_
 * @property {Array<InBudget>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_LeftOutRow_
 * @property {Array<LeftOutRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_LeftOut_
 * @property {Array<LeftOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_LinkedFile_
 * @property {Array<LinkedFile>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_LinkedPersonFiles_
 * @property {Array<LinkedPersonFiles>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_LinkedRow_
 * @property {Array<LinkedRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_LotChoice_
 * @property {Array<LotChoice>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_OptionTradeRow_
 * @property {Array<OptionTradeRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_OrganizationOut_
 * @property {Array<OrganizationOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_PersonRow_
 * @property {Array<PersonRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_PlanYearOut_
 * @property {Array<PlanYearOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_Plan_
 * @property {Array<Plan>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_PortfolioRow_
 * @property {Array<PortfolioRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_ProjectionRow_
 * @property {Array<ProjectionRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_Proposal_
 * @property {Array<Proposal>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_Purchase_
 * @property {Array<Purchase>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_RecurringRow_
 * @property {Array<RecurringRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_RelationOut_
 * @property {Array<RelationOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_RelationshipOut_
 * @property {Array<RelationshipOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_ReleaseOut_
 * @property {Array<ReleaseOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_Replaced_
 * @property {Array<Replaced>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_ReturnRow_
 * @property {Array<ReturnRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_SavedPlan_
 * @property {Array<SavedPlan>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_Securable_
 * @property {Array<Securable>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_SignupRow_
 * @property {Array<SignupRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_TagOut_
 * @property {Array<moolakata__ui__tags__TagOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_TokenOut_
 * @property {Array<TokenOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_TradeMark_
 * @property {Array<TradeMark>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_TransferPair_
 * @property {Array<TransferPair>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_TrendPoint_
 * @property {Array<TrendPoint>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_TxnOut_
 * @property {Array<TxnOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_UpcomingOut_
 * @property {Array<UpcomingOut>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Page_UserRow_
 * @property {Array<UserRow>} items
 * @property {number} total
 * @property {number} offset
 * @property {number} limit
 * @property {(string | null)} [cursorToken]
 */

/**
 * @typedef {Object} Paid
 * @property {(string | null)} transactionId
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} payee
 * @property {string} accountName
 */

/**
 * @typedef {Object} PairIn
 * @property {string} spendingId
 * @property {(string | null)} [splitId]
 * @property {string} paybackId
 * @property {import('../kit/dec.js').Dec} amount
 */

/**
 * A payment already on the loan that a bank transaction is the other half of (S1.7).
 * @typedef {Object} PairWith
 * @property {string} id
 * @property {number} version
 * @property {string} date
 */

/**
 * @typedef {Object} PairingOut
 * @property {string} code
 * @property {string} expiresAt
 * @property {string} command
 */

/**
 * @typedef {Object} Panels
 * @property {number} year
 * @property {Array<moolakata__ui__taxpanels__RowOut>} rows
 * @property {Array<WashOut>} washes
 * @property {ScheduleDOut} scheduleD
 * @property {IncomeOut} income
 * @property {RetirementOut} retirement
 * @property {Array<moolakata__ui__taxpanels__TagOut>} deductions
 * @property {Array<DependentAge>} dependents
 * @property {Array<Quarter>} estimated
 * @property {(import('../kit/dec.js').Dec | null)} lastYearTax
 * @property {GivingOut} giving
 * @property {Array<EducationOut>} education
 * @property {Array<StudentOut>} students
 * @property {Array<GiftTaxOut>} giftTax
 * @property {Array<(string | SaidOut)>} elections
 * @property {Array<LoanOut>} loans
 * @property {Array<ResidenceOut>} residences
 * @property {Array<IssueOut>} issues
 * @property {Array<string>} leftOut
 * @property {TxfLeftOut} txfLeftOut
 * @property {string} covers
 */

/**
 * Who the user is married to today, as the household person they are, a user here or not
 * (S10.10.4): whom a couple's retirement projection names (S6.2.1), birth year and all.
 * @typedef {Object} Partner
 * @property {string} personId
 * @property {string} name
 * @property {(number | null)} birthYear
 */

/**
 * @typedef {Object} Password
 * @property {string} password
 */

/**
 * @typedef {Object} PasswordChange
 * @property {string} currentPassword
 * @property {string} newPassword
 */

/**
 * @typedef {Object} PastReturns
 * @property {string} taken
 * @property {Array<PastSeries>} classes
 * @property {Array<PastYear>} years
 */

/**
 * One asset class's past returns as shipped (S16.21): its series, source and first and
 * last year; all none for a class that ships none, drawn from its assumptions.
 * @typedef {Object} PastSeries
 * @property {string} assetClass
 * @property {string} label
 * @property {(string | null)} [series]
 * @property {(string | null)} [source]
 * @property {(number | null)} [first]
 * @property {(number | null)} [last]
 */

/**
 * @typedef {Object} PastYear
 * @property {number} year
 * @property {Object<string, string>} returns
 */

/**
 * @typedef {Object} PauseIn
 * @property {(string | null)} [for]
 */

/**
 * An account's income by its 1099's boxes (S8.5).
 * @typedef {Object} PayerOut
 * @property {string} label
 * @property {string} form
 * @property {import('../kit/dec.js').Dec} interest
 * @property {import('../kit/dec.js').Dec} ordinary
 * @property {import('../kit/dec.js').Dec} qualified
 * @property {import('../kit/dec.js').Dec} capitalGain
 * @property {import('../kit/dec.js').Dec} returnOfCapital
 */

/**
 * An estimated tax payment of a filing (S8.15), matched to its transaction.
 * @typedef {Object} PaymentRecord
 * @property {string} filingId
 * @property {number} quarter
 * @property {(string | null)} [dueDate]
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} [paidOn]
 * @property {(string | null)} [transactionId]
 */

/**
 * A payment as shown; its own model, so the contract has one schema each way.
 * @typedef {Object} PaymentView
 * @property {(string | null)} id
 * @property {number} version
 * @property {number} quarter
 * @property {(string | null)} dueDate
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} paidOn
 * @property {(string | null)} transactionId
 */

/**
 * @typedef {Object} PayoffOut
 * @property {OutcomeOut} schedule
 * @property {OutcomeOut} plan
 * @property {(OutcomeOut | null)} recast
 * @property {InvestedOut} invested
 * @property {Array<moolakata__ui__loans__RowOut>} planRows
 * @property {Array<moolakata__ui__loans__RowOut>} recastRows
 * @property {Array<ResetView>} assumedRates
 */

/**
 * A saved overpayment plan as a draft saves it (S1.9.6).
 * @typedef {Object} PayoffRecord
 * @property {string} name
 * @property {PlanIn} inputs
 * @property {string} accountId
 */

/**
 * @typedef {Object} PeriodOut
 * @property {string} id
 * @property {string} personId
 * @property {string} personName
 * @property {string} fromDate
 * @property {(string | null)} toDate
 * @property {number} version
 */

/**
 * A residence period (S1.10.4): one person's span of a home as their main home; no end,
 * lived in still, or until the sale.
 * @typedef {Object} PeriodRecord
 * @property {string} itemId
 * @property {string} personId
 * @property {string} fromDate
 * @property {(string | null)} [toDate]
 */

/**
 * @typedef {Object} PeriodRow
 * @property {string} start
 * @property {string} end
 * @property {Array<string>} importIds
 */

/**
 * A person as a draft saves them. `differentPerson`, on a new one, says a name already
 * here is someone else, told apart by birth year (S10.10.3).
 * @typedef {Object} PersonRecord
 * @property {string} name
 * @property {(string | null)} [sex]
 * @property {(number | null)} [birthMonth]
 * @property {(number | null)} [birthDay]
 * @property {(number | null)} [birthYear]
 * @property {(string | null)} [diedOn]
 * @property {boolean} [private]
 * @property {boolean} [differentPerson]
 */

/**
 * @typedef {Object} PersonRef
 * @property {string} id
 * @property {string} name
 * @property {boolean} [deleted]
 * @property {(string | null)} [relation]
 */

/**
 * @typedef {Object} PersonRow
 * @property {string} id
 * @property {string} name
 * @property {string} sex
 * @property {(number | null)} birthMonth
 * @property {(number | null)} birthDay
 * @property {(number | null)} birthYear
 * @property {(string | null)} diedOn
 * @property {boolean} private
 * @property {(string | null)} userId
 * @property {(string | null)} relation
 * @property {(string | null)} wedding
 * @property {boolean} canMakePrivate
 * @property {Array<moolakata__ui__gifts__RemoteUser>} sameAs
 * @property {Access} access
 * @property {(string | null)} createdBy
 * @property {number} version
 */

/**
 * A grant as the share dialog's draft saves it (S10.4): an item shared with one user or
 * one group, at Read or Write; with a linked server's person, at Read, with Include receipts
 * their images and text cross too (S11.5.1). It stays with its item and its grantee. Each
 * shareable kind saves its own (`AccountShareRecord`, …), its item a `targetId` of that kind.
 * @typedef {Object} PersonShareRecord
 * @property {string} targetId
 * @property {(string | null)} [userId]
 * @property {(string | null)} [groupId]
 * @property {("read" | "write")} allow
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 */

/**
 * @typedef {Object} PersonSpend
 * @property {PersonRef} person
 * @property {import('../kit/dec.js').Dec} spent
 */

/**
 * @typedef {Object} Phrase
 * @property {string} phrase
 */

/**
 * @typedef {Object} PhraseIn
 * @property {string} phrase
 */

/**
 * How much of a lot a sale takes, picked (S2.3).
 * @typedef {Object} PickOut
 * @property {string} id
 * @property {string} lotId
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {number} version
 */

/**
 * @typedef {Object} Plan
 * @property {string} id
 * @property {string} name
 * @property {string} goal
 * @property {(string | null)} status
 * @property {(string | SaidOut)} headline
 * @property {Array<Array<unknown>>} actual
 * @property {Array<Array<unknown>>} baseline
 * @property {(string | null)} sharedBy
 * @property {Object<string, unknown>} builtOn
 */

/**
 * Who a plan may name (S7.7.5, S7.8.5): the household's active users and groups as its
 * givers, and the active users of linked servers as its readers.
 * @typedef {Object} PlanChoices
 * @property {Array<Giver>} users
 * @property {Array<GiverGroup>} groups
 * @property {Array<moolakata__ui__gifts__RemoteUser>} linked
 */

/**
 * @typedef {Object} PlanIn
 * @property {import('../kit/dec.js').Dec} [monthly]
 * @property {(string | null)} [monthlyFrom]
 * @property {(string | null)} [monthlyUntil]
 * @property {import('../kit/dec.js').Dec} [yearly]
 * @property {number} [yearlyMonth]
 * @property {Array<Lump>} [lumps]
 * @property {boolean} [biweekly]
 * @property {import('../kit/dec.js').Dec} [roundTo]
 * @property {boolean} [recast]
 * @property {import('../kit/dec.js').Dec} [recastFee]
 * @property {string} [investClass]
 */

/**
 * A gift plan as a draft saves it, with the sets it holds (S7.7.1, S7.7.5, S7.8.5).
 * @typedef {Object} PlanRecord
 * @property {("birthday" | "wedding" | "holiday" | "custom")} occasion
 * @property {(string | null)} [holiday]
 * @property {(string | null)} [name]
 * @property {(number | null)} [month]
 * @property {(number | null)} [day]
 * @property {(number | null)} [year]
 * @property {number} [leadDays]
 * @property {(string | null)} [notes]
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 * @property {Array<string>} [receivers]
 * @property {Array<string>} [givers]
 * @property {Array<string>} [giverGroups]
 * @property {Array<string>} [readers]
 */

/**
 * @typedef {Object} PlanSpend
 * @property {string} planId
 * @property {string} title
 * @property {import('../kit/dec.js').Dec} spent
 * @property {(import('../kit/dec.js').Dec | null)} budget
 */

/**
 * The inputs as saved; its own models, so the contract has one schema for each direction.
 * @typedef {Object} PlanView
 * @property {import('../kit/dec.js').Dec} monthly
 * @property {(string | null)} monthlyFrom
 * @property {(string | null)} monthlyUntil
 * @property {import('../kit/dec.js').Dec} yearly
 * @property {number} yearlyMonth
 * @property {Array<LumpView>} lumps
 * @property {boolean} biweekly
 * @property {import('../kit/dec.js').Dec} roundTo
 * @property {boolean} recast
 * @property {import('../kit/dec.js').Dec} recastFee
 * @property {string} investClass
 */

/**
 * @typedef {Object} PlanYearOut
 * @property {number} year
 * @property {import('../kit/dec.js').Dec} spent
 * @property {(import('../kit/dec.js').Dec | null)} budget
 * @property {Array<ReceiverYear>} receivers
 */

/**
 * @typedef {Object} PortfolioHoldings
 * @property {Array<HoldingTotal>} holdings
 * @property {Array<OtherHolding>} others
 * @property {import('../kit/dec.js').Dec} cash
 * @property {import('../kit/dec.js').Dec} total
 * @property {(import('../kit/dec.js').Dec | null)} optionsValue
 * @property {(import('../kit/dec.js').Dec | null)} capitalAtRisk
 * @property {boolean} [capitalAtRiskUnlimited]
 * @property {Array<AllocationSlice>} allocation
 */

/**
 * A lot of a portfolio's holding, in one of its accounts (S5.2.3.2).
 * @typedef {Object} PortfolioLot
 * @property {(string | null)} lotId
 * @property {string} acquiredOn
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(import('../kit/dec.js').Dec | null)} basis
 * @property {boolean} basisMissing
 * @property {boolean} standIn
 * @property {(boolean | null)} longTerm
 * @property {boolean} [acquiredMissing]
 * @property {string} accountId
 * @property {string} account
 */

/**
 * A portfolio as a draft saves it (S5.1): its accounts are its owner's choice.
 * @typedef {Object} PortfolioRecord
 * @property {string} name
 * @property {Array<string>} [accountIds]
 * @property {string} [benchmark]
 * @property {(string | null)} [notes]
 */

/**
 * @typedef {Object} PortfolioRow
 * @property {string} id
 * @property {string} name
 * @property {boolean} implicit
 * @property {string} ownerId
 * @property {string} ownerName
 * @property {(string | null)} ownerAvatar
 * @property {Access} access
 * @property {string} benchmark
 * @property {Array<string>} accountIds
 * @property {Array<BuiltFrom>} builtFrom
 * @property {import('../kit/dec.js').Dec} value
 * @property {number} sharedWith
 * @property {(string | null)} notes
 * @property {number} version
 */

/**
 * @typedef {Object} PortfolioSeries
 * @property {Array<SeriesPoint>} points
 * @property {string} benchmark
 * @property {(string | null)} twr
 * @property {(string | null)} irr
 * @property {import('../kit/dec.js').Dec} contributed
 * @property {import('../kit/dec.js').Dec} growth
 * @property {import('../kit/dec.js').Dec} start
 * @property {import('../kit/dec.js').Dec} end
 */

/**
 * A grant as the share dialog's draft saves it (S10.4): an item shared with one user or
 * one group, at Read or Write; with a linked server's person, at Read, with Include receipts
 * their images and text cross too (S11.5.1). It stays with its item and its grantee. Each
 * shareable kind saves its own (`AccountShareRecord`, …), its item a `targetId` of that kind.
 * @typedef {Object} PortfolioShareRecord
 * @property {string} targetId
 * @property {(string | null)} [userId]
 * @property {(string | null)} [groupId]
 * @property {("read" | "write")} allow
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 */

/**
 * @typedef {Object} PositionIn
 * @property {string} label
 * @property {(string | null)} [instrumentId]
 * @property {(string | null)} [symbol]
 * @property {(import('../kit/dec.js').Dec | null)} [quantity]
 * @property {(import('../kit/dec.js').Dec | null)} [price]
 * @property {(import('../kit/dec.js').Dec | null)} [marketValue]
 * @property {(import('../kit/dec.js').Dec | null)} [costBasis]
 * @property {boolean} [cash]
 */

/**
 * @typedef {Object} PositionsView
 * @property {Summary} summary
 * @property {Array<OpenRow>} open
 * @property {Array<ClosedRow>} closed
 */

/**
 * @typedef {Object} PreviousKeyOut
 * @property {string} fingerprint
 * @property {(string | null)} removableAfter
 */

/**
 * @typedef {Object} PriceStatus
 * @property {(string | null)} lastRefresh
 * @property {boolean} stale
 * @property {number} sources
 * @property {boolean} running
 */

/**
 * A refusal (S13.8.3): its code is one of those listed, and stable.
 * @typedef {Object} Problem
 * @property {string} type
 * @property {string} title
 * @property {number} status
 * @property {string} detail
 * @property {Object<string, unknown>} [values]
 * @property {Array<unknown>} [parts]
 * @property {(
 *   | "account-chosen-already"
 *   | "account-disabled"
 *   | "account-fixed"
 *   | "account-in-book"
 *   | "account-missing"
 *   | "account-not-529"
 *   | "account-not-changeable"
 *   | "account-not-counted"
 *   | "account-not-loan"
 *   | "account-not-physical"
 *   | "account-not-plans"
 *   | "account-not-synced"
 *   | "account-not-wallet"
 *   | "account-owner-only"
 *   | "account-unknown"
 *   | "account-unshared"
 *   | "accounts-unknown"
 *   | "action-fixed"
 *   | "address-calls-too-many"
 *   | "address-has-credentials"
 *   | "address-invalid"
 *   | "address-version-unsupported"
 *   | "admin-exists"
 *   | "admin-is-last"
 *   | "admins-group-admin-needed"
 *   | "admins-group-built-in"
 *   | "admins-only"
 *   | "admins-only-in-use"
 *   | "alert.not-open"
 *   | "allocation-invalid"
 *   | "already-linked"
 *   | "amended-filing-is-itself"
 *   | "amount-given-in-budget"
 *   | "amount-has-sign"
 *   | "amount-invalid"
 *   | "amount-mismatch"
 *   | "amount-negative"
 *   | "amount-not-above-zero"
 *   | "amount-not-amount"
 *   | "amount-not-negative"
 *   | "amount-not-positive"
 *   | "amount-over-awaited"
 *   | "amount-over-unassigned"
 *   | "amount-required"
 *   | "amount-signed-twice"
 *   | "amount-text-unread"
 *   | "anchor-fixed"
 *   | "answer-clock-off"
 *   | "answer-forged"
 *   | "answer-invalid"
 *   | "answer-not-signed"
 *   | "answer-unsigned"
 *   | "attach-read-only"
 *   | "attestation-invalid"
 *   | "attestation-missing"
 *   | "attestation-refused"
 *   | "avatar-invalid"
 *   | "backups-not-available"
 *   | "bad-signature"
 *   | "balance-from-file-fixed"
 *   | "basis-invalid"
 *   | "basis-not-on-lots"
 *   | "benchmark-invalid"
 *   | "beneficiary-invalid"
 *   | "beneficiary-required"
 *   | "birth-year-invalid"
 *   | "birth-year-not-distinct"
 *   | "birth-year-unset"
 *   | "birthday-month-invalid"
 *   | "birthday-no-day"
 *   | "birthday-no-month"
 *   | "birthday-not-in-month"
 *   | "bitcoin-address-invalid"
 *   | "bitcoin-not-set"
 *   | "book-accounts-filers-only"
 *   | "book-fixed"
 *   | "box-invalid"
 *   | "brokerage-photo-unsupported"
 *   | "budget-fixed"
 *   | "budget-not-counting"
 *   | "budget-required"
 *   | "budget-twice"
 *   | "budget-unknown"
 *   | "built-on-invalid"
 *   | "bundle-arch-other"
 *   | "bundle-invalid"
 *   | "bundle-is-own-release"
 *   | "bundle-too-large"
 *   | "bundle-unusable"
 *   | "busy"
 *   | "cadence-invalid"
 *   | "call-action-key-needed"
 *   | "call-body-forged"
 *   | "call-body-too-large"
 *   | "call-body-type-unsupported"
 *   | "call-clock-off"
 *   | "call-digest-unnamed"
 *   | "call-failed"
 *   | "call-forged"
 *   | "call-not-signed"
 *   | "call-protocol-unnamed"
 *   | "call-protocol-unsupported"
 *   | "call-replayed"
 *   | "calls-too-many"
 *   | "cant-show"
 *   | "capital-gain-needs-investing"
 *   | "card-unknown"
 *   | "cash-negative"
 *   | "cash-not-positive"
 *   | "cash-required"
 *   | "category-delete-in-use"
 *   | "category-in-use"
 *   | "category-kept"
 *   | "category-merge-admins-only"
 *   | "category-merge-in-use"
 *   | "category-merge-moves-kept"
 *   | "category-missing"
 *   | "category-name-taken"
 *   | "category-not-savings"
 *   | "category-others-admins-only"
 *   | "category-shipped-admins-only"
 *   | "category-stale"
 *   | "category-twice"
 *   | "category-unknown"
 *   | "certificate-changed"
 *   | "certificate-mismatch"
 *   | "certificate-not-waiting"
 *   | "certificate-unread"
 *   | "change-empty"
 *   | "change-failed"
 *   | "change-fetch-invalid"
 *   | "change-item-kind-missing"
 *   | "change-item-owner-missing"
 *   | "change-item-write-failed"
 *   | "change-key-other"
 *   | "change-order-invalid"
 *   | "change-paused-refused"
 *   | "change-reach-missing"
 *   | "change-read-time-missing"
 *   | "change-refused"
 *   | "change-removed-id-missing"
 *   | "change-shape-invalid"
 *   | "change-unopened"
 *   | "change-unsigned"
 *   | "change-worker-refused"
 *   | "change-worker-stopped"
 *   | "change-worker-unexplained"
 *   | "change-write-failed"
 *   | "choice-invalid"
 *   | "claimed-as-invalid"
 *   | "class-invalid"
 *   | "class-not-served"
 *   | "class-unknown"
 *   | "clock-skew"
 *   | "close-contracts-not-held"
 *   | "closed-before-transaction"
 *   | "closed-in-future"
 *   | "code-invalid"
 *   | "code-used"
 *   | "code-wrong"
 *   | "color-chosen-already"
 *   | "color-fixed"
 *   | "color-invalid"
 *   | "computer-clock-off"
 *   | "confirmation-needed"
 *   | "connection-label-invalid"
 *   | "connection-not-found"
 *   | "connection-not-own"
 *   | "connection-unknown"
 *   | "connector-not-confirmed"
 *   | "connector-not-paired"
 *   | "connector-unknown"
 *   | "connector-unpaired"
 *   | "contract-not-open"
 *   | "contracts-above-held"
 *   | "contracts-missing"
 *   | "contracts-not-positive"
 *   | "contracts-not-whole"
 *   | "contracts-required"
 *   | "contracts-too-many"
 *   | "contribution-fixed"
 *   | "contribution-not-found"
 *   | "contribution-source-invalid"
 *   | "contributor-invalid"
 *   | "copy-access-key-unset"
 *   | "copy-choice-invalid"
 *   | "copy-key-exists"
 *   | "copy-key-missing"
 *   | "copy-later"
 *   | "copy-link-inactive"
 *   | "copy-locked"
 *   | "copy-not-found"
 *   | "copy-tries-above-maximum"
 *   | "copy-tries-too-many"
 *   | "copy-unknown"
 *   | "copy-unshared"
 *   | "copy-words-wrong"
 *   | "corporate-action-kind-invalid"
 *   | "correction-figure-fixed"
 *   | "count-mismatch"
 *   | "counted-fixed"
 *   | "counting-invalid"
 *   | "courier-answer-cut"
 *   | "courier-answer-key-other"
 *   | "courier-answer-not-object"
 *   | "courier-answer-other"
 *   | "courier-answer-secret-other"
 *   | "courier-answer-unsigned"
 *   | "courier-box-invalid"
 *   | "courier-certificate-mismatch"
 *   | "courier-credential-unknown"
 *   | "courier-files-other"
 *   | "courier-files-unsigned"
 *   | "courier-host-changed"
 *   | "courier-key-unread"
 *   | "courier-not-courier"
 *   | "courier-not-paired"
 *   | "courier-sealing-other"
 *   | "courier-sealing-unsigned"
 *   | "courier-unconfirmed"
 *   | "courier-unpaired"
 *   | "courier-unreached"
 *   | "coverage-invalid"
 *   | "cursor-invalid"
 *   | "daf-invalid"
 *   | "date-after-closing"
 *   | "date-after-sold"
 *   | "date-before-acquired"
 *   | "date-before-loan"
 *   | "date-in-future"
 *   | "date-in-past"
 *   | "date-invalid"
 *   | "date-missing"
 *   | "date-or-birth-year-required"
 *   | "date-outside-plan"
 *   | "date-price-typed-already"
 *   | "date-required"
 *   | "date-required-without-birth-year"
 *   | "date-today-or-earlier-required"
 *   | "date-too-far"
 *   | "date-unreadable"
 *   | "dates-invalid"
 *   | "day-not-in-month"
 *   | "day-required"
 *   | "days-invalid"
 *   | "deductible-not-on-parts"
 *   | "default-kept"
 *   | "default-set-delete-refused"
 *   | "delete-admins-only"
 *   | "deliverable-invalid"
 *   | "deliverable-missing"
 *   | "demo-not-installed"
 *   | "dependent-fixed"
 *   | "dependent-is-filer"
 *   | "dependent-twice"
 *   | "deposit-not-found"
 *   | "description-missing"
 *   | "description-too-long"
 *   | "descriptor-character-invalid"
 *   | "descriptor-checksum-mismatch"
 *   | "descriptor-ending-invalid"
 *   | "descriptor-key-not-xpub"
 *   | "descriptor-key-unread"
 *   | "descriptor-kind-unsupported"
 *   | "descriptor-multisig-invalid"
 *   | "descriptor-outer-unsupported"
 *   | "descriptor-sh-unsupported"
 *   | "descriptor-taproot-key-invalid"
 *   | "descriptor-tr-scripts-unsupported"
 *   | "descriptor-wsh-unsupported"
 *   | "detach-read-only"
 *   | "died-on-invalid"
 *   | "direction-invalid"
 *   | "document-attached-already"
 *   | "document-file-pruned"
 *   | "document-file-unread"
 *   | "document-fixed"
 *   | "document-in-use"
 *   | "document-line-fixed"
 *   | "document-notes-too-long"
 *   | "document-owner-only"
 *   | "document-read-only"
 *   | "document-unreadable"
 *   | "document-upload-needed"
 *   | "donation-fixed"
 *   | "donation-kind-invalid"
 *   | "draw-from-invalid"
 *   | "draw-invalid"
 *   | "draw-returns-invalid"
 *   | "driver-fixed"
 *   | "driver-invalid"
 *   | "due-date-missing"
 *   | "due-day-invalid"
 *   | "due-day-not-in-month"
 *   | "due-month-invalid"
 *   | "duration-missing"
 *   | "duration-required"
 *   | "duration-too-long"
 *   | "duration-too-short"
 *   | "duration-unit-twice"
 *   | "duration-unit-unknown"
 *   | "duration-units-out-of-order"
 *   | "duration-unread"
 *   | "ein-invalid"
 *   | "email-code-wrong"
 *   | "email-domain-other"
 *   | "email-invalid"
 *   | "email-joined-user-only"
 *   | "email-not-found"
 *   | "email-taken"
 *   | "end-before-start"
 *   | "entity-unknown"
 *   | "every-invalid"
 *   | "expense-fixed"
 *   | "expense-kind-invalid"
 *   | "expense-not-found"
 *   | "expiry-required"
 *   | "extended-due-missing"
 *   | "extension-filed-in-future"
 *   | "fees-negative"
 *   | "fees-required"
 *   | "field-not-of-kind"
 *   | "figure-corrected-already"
 *   | "figure-fixed"
 *   | "figure-not-number"
 *   | "figure-not-of-year"
 *   | "figure-number-invalid"
 *   | "figure-percent-invalid"
 *   | "figure-shipped-unchanged"
 *   | "figure-unknown"
 *   | "figure-yesno-invalid"
 *   | "file-accounts-too-many"
 *   | "file-column-missing"
 *   | "file-copy-key-missing"
 *   | "file-damaged"
 *   | "file-empty"
 *   | "file-fetch-failed"
 *   | "file-hash-other"
 *   | "file-kind-unsupported"
 *   | "file-meta-not-json"
 *   | "file-not-kept"
 *   | "file-ofx-unread"
 *   | "file-pdf-unread"
 *   | "file-post-not-multipart"
 *   | "file-post-parts-missing"
 *   | "file-pruned"
 *   | "file-refused"
 *   | "file-rows-missing"
 *   | "file-rows-under-header-missing"
 *   | "file-statement-missing"
 *   | "file-text-missing"
 *   | "file-text-unread"
 *   | "file-too-large"
 *   | "file-type"
 *   | "file-type-unsupported"
 *   | "file-unkept"
 *   | "file-unreadable"
 *   | "file-unsigned"
 *   | "filed-after-amendment"
 *   | "filed-before-original"
 *   | "filed-in-future"
 *   | "filed-on-missing"
 *   | "filer-has-a-book"
 *   | "filer-unknown"
 *   | "filers-invalid"
 *   | "filers-not-married"
 *   | "filers-only"
 *   | "filers-without-you"
 *   | "filing-fixed"
 *   | "filing-missing"
 *   | "filing-status-invalid"
 *   | "filing-unknown"
 *   | "filter-invalid"
 *   | "fingerprint-invalid"
 *   | "fingerprint-mismatch"
 *   | "form-direction-invalid"
 *   | "form-missing"
 *   | "from-month-before-line"
 *   | "from-spouse-overlap"
 *   | "fund-missing"
 *   | "fund-not-donor-advised"
 *   | "fund-not-plans"
 *   | "gap-invalid"
 *   | "gift-line-fixed"
 *   | "gift-plan-not-found"
 *   | "giver-invalid"
 *   | "giver-is-receiver"
 *   | "givers-missing"
 *   | "givers-without-you"
 *   | "giving-plan-exists"
 *   | "goal-fixed"
 *   | "goal-invalid"
 *   | "grantee-missing"
 *   | "grantee-shared-already"
 *   | "group-built-in"
 *   | "group-delete-refused"
 *   | "group-inactive"
 *   | "group-invalid"
 *   | "group-is-admins"
 *   | "group-name-taken"
 *   | "group-not-listed"
 *   | "group-unknown"
 *   | "halves-differ"
 *   | "held-from-after"
 *   | "held-not-enough"
 *   | "holding-not-listed"
 *   | "holding-not-own"
 *   | "holiday-invalid"
 *   | "host-changed"
 *   | "household-unshared"
 *   | "how-invalid"
 *   | "id-invalid"
 *   | "id-repeated"
 *   | "id-taken"
 *   | "image-pixels-above-maximum"
 *   | "image-too-large"
 *   | "image-unread"
 *   | "import-failed"
 *   | "import-trade-side-other"
 *   | "improvement-fixed"
 *   | "income-missing"
 *   | "income-too-many"
 *   | "input-age-invalid"
 *   | "input-fees-invalid"
 *   | "input-flag-invalid"
 *   | "input-growth-invalid"
 *   | "input-horizon-invalid"
 *   | "input-invalid"
 *   | "input-model-invalid"
 *   | "input-negative"
 *   | "input-not-group"
 *   | "input-not-whole"
 *   | "input-percent-invalid"
 *   | "input-person-invalid"
 *   | "input-rate-invalid"
 *   | "input-required"
 *   | "input-retire-age-invalid"
 *   | "input-retirement-invalid"
 *   | "input-return-invalid"
 *   | "input-rule-invalid"
 *   | "input-runs-invalid"
 *   | "input-school-years-invalid"
 *   | "input-source-invalid"
 *   | "input-start-age-invalid"
 *   | "input-tax-rate-invalid"
 *   | "input-text-invalid"
 *   | "input-unknown"
 *   | "input-volatility-invalid"
 *   | "input-year-invalid"
 *   | "input.body-not-json"
 *   | "input.field-unknown"
 *   | "input.list-too-long"
 *   | "input.list-too-short"
 *   | "input.request-invalid"
 *   | "input.value-above-maximum"
 *   | "input.value-below-minimum"
 *   | "input.value-invalid"
 *   | "input.value-not-above"
 *   | "input.value-not-below"
 *   | "input.value-not-bool"
 *   | "input.value-not-date"
 *   | "input.value-not-datetime"
 *   | "input.value-not-list"
 *   | "input.value-not-number"
 *   | "input.value-not-offered"
 *   | "input.value-not-text"
 *   | "input.value-not-whole"
 *   | "input.value-pattern-mismatch"
 *   | "input.value-required"
 *   | "input.value-too-long"
 *   | "input.value-too-short"
 *   | "instrument-not-held"
 *   | "instrument-not-listed"
 *   | "instrument-not-open"
 *   | "instrument-unknown"
 *   | "interest-method-invalid"
 *   | "interval-invalid"
 *   | "invitation-joined-already"
 *   | "item-fixed"
 *   | "item-not-found"
 *   | "item-not-home"
 *   | "items-missing"
 *   | "kept-by-invalid"
 *   | "key-needed"
 *   | "keys-invalid"
 *   | "keys-not-mainnet"
 *   | "keys-not-public"
 *   | "keys-too-long"
 *   | "keys-unsigned"
 *   | "kind-corporate-elsewhere"
 *   | "kind-invalid"
 *   | "kind-item-elsewhere"
 *   | "kind-needs-investing"
 *   | "kind-needs-investing-actions"
 *   | "kind-needs-investing-trades"
 *   | "kind-option-elsewhere"
 *   | "label-invalid"
 *   | "label-taken"
 *   | "landing-not-found"
 *   | "lead-invalid"
 *   | "left-out-kept"
 *   | "left-out-unchanged"
 *   | "leg-not-held"
 *   | "legs-differ"
 *   | "legs-grouped-already"
 *   | "legs-missing"
 *   | "legs-option-missing"
 *   | "legs-twice"
 *   | "limit"
 *   | "limit-invalid"
 *   | "line-amount-signed-twice"
 *   | "line-date-after-closing"
 *   | "line-fixed"
 *   | "line-not-kept-with"
 *   | "line-unknown"
 *   | "line-used"
 *   | "link-active"
 *   | "link-address-invalid"
 *   | "link-address-unset"
 *   | "link-cannot-be"
 *   | "link-cannot-take"
 *   | "link-clocks-differ"
 *   | "link-code-damaged"
 *   | "link-code-not-one"
 *   | "link-directory-refused"
 *   | "link-ended"
 *   | "link-exchange-failed"
 *   | "link-file-unnamed"
 *   | "link-file-unopened"
 *   | "link-in-state"
 *   | "link-invalid"
 *   | "link-invited"
 *   | "link-not-active"
 *   | "link-not-found"
 *   | "link-not-json"
 *   | "link-not-requested"
 *   | "link-not-valid"
 *   | "link-paused"
 *   | "link-peer-gone"
 *   | "link-peer-protocol-other"
 *   | "link-peer-state-refused"
 *   | "link-pending"
 *   | "link-requested"
 *   | "link-too-long"
 *   | "link-unchanged"
 *   | "link-unknown"
 *   | "link-unreached"
 *   | "linked-server-not-moolakata"
 *   | "linked-user-read-only"
 *   | "loan-exists"
 *   | "loan-fixed"
 *   | "loan-month-invalid"
 *   | "loan-plan-fixed"
 *   | "loan-rate-invalid"
 *   | "loan-terms-delete-refused"
 *   | "loan-terms-unset"
 *   | "locked"
 *   | "login-missing"
 *   | "long-option-assign-refused"
 *   | "loss-carried-negative"
 *   | "lot-invalid"
 *   | "lot-method-invalid"
 *   | "lot-missing"
 *   | "lot-not-of-holding"
 *   | "lot-pick-unsupported"
 *   | "lot-unknown"
 *   | "lots-unbalanced"
 *   | "lump-incomplete"
 *   | "mail-count-invalid"
 *   | "mail-courier-refused"
 *   | "mail-day-invalid"
 *   | "mail-entries-above-maximum"
 *   | "mail-entries-invalid"
 *   | "mail-link-above-maximum"
 *   | "mail-link-address-other"
 *   | "mail-link-address-unset"
 *   | "mail-link-invalid"
 *   | "mail-template-unknown"
 *   | "mail-text-above-maximum"
 *   | "mail-text-invalid"
 *   | "mail-text-not-one-line"
 *   | "mail-time-ran-out"
 *   | "mail-time-ran-out-after"
 *   | "mail-unwritten"
 *   | "mail-values-extra"
 *   | "mail-values-invalid"
 *   | "mail-values-missing"
 *   | "maker-only"
 *   | "mapping-missing"
 *   | "mapping-no-amount"
 *   | "mapping-no-date"
 *   | "mapping-no-date-format"
 *   | "mapping-no-payee"
 *   | "margin-invalid"
 *   | "mask-invalid"
 *   | "merge-child-unknown"
 *   | "merge-children-not-placed"
 *   | "merge-levels-too-many"
 *   | "merge-name-taken"
 *   | "merge-target-is-itself"
 *   | "merge-target-kind-other"
 *   | "metal-invalid"
 *   | "method-fixed"
 *   | "method-invalid"
 *   | "method-not-allowed"
 *   | "mix-age-below-least"
 *   | "mix-point-out-of-order"
 *   | "mix-point-time-invalid"
 *   | "mix-points-invalid"
 *   | "mix-total-invalid"
 *   | "month-invalid"
 *   | "month-not-first-day"
 *   | "month-number-invalid"
 *   | "month-required"
 *   | "months-invalid"
 *   | "months-out-of-order"
 *   | "months-overlap"
 *   | "move-fixed"
 *   | "move-invalid"
 *   | "move-month-invalid"
 *   | "move-not-found"
 *   | "move-source-invalid"
 *   | "moves-needed"
 *   | "moves-off"
 *   | "multiplier-invalid"
 *   | "name-has-chevron"
 *   | "name-invalid"
 *   | "name-missing"
 *   | "name-not-one-line"
 *   | "name-required"
 *   | "name-taken"
 *   | "name-too-long"
 *   | "new-symbol-required"
 *   | "not-arrived"
 *   | "not-confirmed"
 *   | "not-linked"
 *   | "not-moolakata-courier"
 *   | "not-shared"
 *   | "note-required"
 *   | "note-too-long"
 *   | "notes-too-long"
 *   | "occasion-invalid"
 *   | "occasion-name-required"
 *   | "occasion-name-too-long"
 *   | "ocr-model-mismatch"
 *   | "ocr-model-missing"
 *   | "opening-incomplete"
 *   | "option-close-invalid"
 *   | "option-contracts-partial"
 *   | "option-expired"
 *   | "option-fees-required"
 *   | "option-multiplier-missing"
 *   | "option-not-found"
 *   | "organization-missing"
 *   | "organization-unknown"
 *   | "origin-refused"
 *   | "overspend-invalid"
 *   | "owed-by-too-long"
 *   | "own-accounts-choice-fixed"
 *   | "owner-only"
 *   | "page-origin-refused"
 *   | "page-release-stale"
 *   | "page-version-stale"
 *   | "paid-on-required"
 *   | "pairing-fixed"
 *   | "pairing-not-found"
 *   | "pairing-unconfirmed"
 *   | "parent-has-children"
 *   | "parent-not-top"
 *   | "part-unknown"
 *   | "password-is-default"
 *   | "password-needed"
 *   | "password-too-common"
 *   | "password-too-long"
 *   | "password-too-short"
 *   | "password-wrong"
 *   | "pattern-flags-unsupported"
 *   | "pattern-invalid"
 *   | "pattern-no-atomic"
 *   | "pattern-no-lookaround"
 *   | "pattern-re-empty"
 *   | "pattern-required"
 *   | "pattern-too-long"
 *   | "payee-too-long"
 *   | "payment-fixed"
 *   | "payments-mode-invalid"
 *   | "peer-refused"
 *   | "people-invalid"
 *   | "people-missing"
 *   | "percent-invalid"
 *   | "period-backwards"
 *   | "period-fixed"
 *   | "period-missing"
 *   | "period-reconciled-fixed"
 *   | "periods-outside"
 *   | "periods-overlap"
 *   | "person-exists"
 *   | "person-inactive"
 *   | "person-invalid"
 *   | "person-is-own-ancestor"
 *   | "person-is-same"
 *   | "person-is-user"
 *   | "person-is-user-delete"
 *   | "person-not-listed"
 *   | "person-not-of-household"
 *   | "person-not-of-projection"
 *   | "person-read-only"
 *   | "person-repeated"
 *   | "person-required"
 *   | "person-unknown"
 *   | "phase-out-end-below-start"
 *   | "photo-unread"
 *   | "phrase-gone"
 *   | "phrase-invalid"
 *   | "phrase-needed"
 *   | "phrase-tries-too-many"
 *   | "phrase-wrong"
 *   | "pick-fixed"
 *   | "pick-not-a-sale"
 *   | "pick-over"
 *   | "picks-over"
 *   | "place-missing"
 *   | "plan-delete-refused"
 *   | "plan-exists"
 *   | "plan-fixed"
 *   | "plan-line-delete-refused"
 *   | "plan-not-found"
 *   | "plan-year-fixed"
 *   | "planned-elsewhere"
 *   | "points-day-invalid"
 *   | "points-missing"
 *   | "points-purpose-invalid"
 *   | "portfolio-required"
 *   | "position-unnamed"
 *   | "positions-each-unnamed"
 *   | "premium-invalid"
 *   | "premium-negative"
 *   | "premium-required"
 *   | "previous-key-not-found"
 *   | "price-date-in-future"
 *   | "price-fixed"
 *   | "price-key-invalid"
 *   | "price-negative"
 *   | "price-not-positive"
 *   | "price-required"
 *   | "prices-refresh-not-available"
 *   | "principal-negative"
 *   | "principal-not-positive"
 *   | "private-not-creator"
 *   | "proceeds-required"
 *   | "profile-email-unset"
 *   | "profile-user-only"
 *   | "profile-year-invalid"
 *   | "progress-invalid"
 *   | "projection-beneficiary-unset"
 *   | "projection-owner-only"
 *   | "projection-unknown"
 *   | "projection-unshared"
 *   | "projections-is-own"
 *   | "protocol-unsupported"
 *   | "prune-categories-missing"
 *   | "public-url-needed"
 *   | "purity-invalid"
 *   | "quantity-invalid"
 *   | "quantity-not-positive"
 *   | "quantity-over"
 *   | "quantity-over-lot"
 *   | "quantity-required"
 *   | "quarter-invalid"
 *   | "range-invalid"
 *   | "rate-invalid"
 *   | "rate-limited"
 *   | "ratio-not-positive"
 *   | "ratio-required"
 *   | "read-only"
 *   | "reader-answer-invalid"
 *   | "reader-failed"
 *   | "reader-invalid"
 *   | "reader-is-receiver"
 *   | "reader-job-unknown"
 *   | "reader-memory-exceeded"
 *   | "reader-stopped"
 *   | "reader-time-exceeded"
 *   | "reader-unstarted"
 *   | "reading-off"
 *   | "reauth-required"
 *   | "receipts-reading-off"
 *   | "received-gift-in-plan"
 *   | "receiver-has-gifts"
 *   | "receiver-invalid"
 *   | "receiver-not-in-plan"
 *   | "receivers-count-invalid"
 *   | "receivers-not-couple"
 *   | "receivers-not-of-plan"
 *   | "receivers-without-recorder"
 *   | "reconciliation-fixed"
 *   | "reconciliation-not-balanced"
 *   | "record-not-found"
 *   | "record-not-there"
 *   | "record-owner-only"
 *   | "record-version-stale"
 *   | "recorder-only"
 *   | "reencrypt-key-pending"
 *   | "reencrypt-pending"
 *   | "reference-missing"
 *   | "refused"
 *   | "reimbursable-invalid"
 *   | "reimbursable-twice"
 *   | "reinvestment-amount-not-negative"
 *   | "relation-invalid"
 *   | "relationship-change-not-yours"
 *   | "relationship-confirm-not-yours"
 *   | "relationship-exists"
 *   | "relationship-not-marriage"
 *   | "relationship-not-yours"
 *   | "release-attested-already"
 *   | "release-in-use"
 *   | "release-not-found"
 *   | "release-not-offered"
 *   | "release-not-published"
 *   | "release-stale"
 *   | "release-unknown"
 *   | "release-upload-gone"
 *   | "replayed"
 *   | "request-http-failed"
 *   | "request-not-signed-in"
 *   | "request-not-waiting"
 *   | "request-username-taken"
 *   | "reserve-unknown"
 *   | "resource-not-found"
 *   | "result-invalid"
 *   | "right-invalid"
 *   | "rmd-age-invalid"
 *   | "rmd-divisor-invalid"
 *   | "roll-underlying-differs"
 *   | "root-invalid"
 *   | "roth-part-unknown"
 *   | "row-action-unread"
 *   | "row-amount-missing"
 *   | "row-amount-unread"
 *   | "row-contracts-partial"
 *   | "row-date-unread"
 *   | "row-from-reinvestment-fixed"
 *   | "row-not-cash"
 *   | "row-option-action-unread"
 *   | "row-unknown"
 *   | "rows-missing"
 *   | "rows-or-result-not-both"
 *   | "rows-too-many"
 *   | "rule-action-missing"
 *   | "rule-not-found"
 *   | "rules-too-many"
 *   | "said-rmd-waived"
 *   | "sale-fees-required"
 *   | "sats-choice-invalid"
 *   | "save-ops-too-many"
 *   | "save-refused"
 *   | "scenarios-out-of-order"
 *   | "scope-invalid"
 *   | "sealed-invalid"
 *   | "sealing-unsigned"
 *   | "secret-refused"
 *   | "security-id-missing"
 *   | "sent-invalid"
 *   | "server-cannot-unlock"
 *   | "server-error"
 *   | "server-not-started"
 *   | "server-only"
 *   | "server-re-encrypting-busy"
 *   | "session-expired"
 *   | "set-unknown"
 *   | "setting-avatar-image-invalid"
 *   | "setting-avatar-kind-invalid"
 *   | "setting-choice-invalid"
 *   | "setting-color-invalid"
 *   | "setting-domain-invalid"
 *   | "setting-domains-invalid"
 *   | "setting-duration-invalid"
 *   | "setting-duration-not-in-steps"
 *   | "setting-duration-too-large"
 *   | "setting-duration-too-small"
 *   | "setting-email-invalid"
 *   | "setting-fixed"
 *   | "setting-host-invalid"
 *   | "setting-initials-invalid"
 *   | "setting-internal-fixed"
 *   | "setting-key-unknown"
 *   | "setting-link-url-invalid"
 *   | "setting-no-ipv6"
 *   | "setting-not-found"
 *   | "setting-not-in-steps"
 *   | "setting-not-whole"
 *   | "setting-on-off"
 *   | "setting-range-invalid"
 *   | "setting-ranges-invalid"
 *   | "setting-required"
 *   | "setting-saved-already"
 *   | "setting-text-invalid"
 *   | "setting-time-invalid"
 *   | "setting-time-zone-invalid"
 *   | "setting-too-large"
 *   | "setting-too-long"
 *   | "setting-too-small"
 *   | "setting-unknown"
 *   | "setting-url-invalid"
 *   | "settings-address-invalid"
 *   | "settings-not-text"
 *   | "settings-out-of-range"
 *   | "settings-required"
 *   | "settings-too-long"
 *   | "setup-key-exists"
 *   | "sex-invalid"
 *   | "share-fixed"
 *   | "share-out-of-range"
 *   | "share-read-only"
 *   | "share-required"
 *   | "sharing-owner-only"
 *   | "short-option-exercise-refused"
 *   | "side-held-other"
 *   | "sign-in-code-wrong"
 *   | "sign-in-credentials-wrong"
 *   | "sign-in-elsewhere"
 *   | "sign-in-needs-tls"
 *   | "sign-in-not-https"
 *   | "sign-in-password-wrong"
 *   | "sign-in-too-long"
 *   | "signup-needs-email"
 *   | "signup-off"
 *   | "since-in-future"
 *   | "since-invalid"
 *   | "since-required"
 *   | "smtp-failed"
 *   | "smtp-not-set"
 *   | "sold-before-bought"
 *   | "someone-not-here"
 *   | "source-added-already"
 *   | "source-failed"
 *   | "source-fixed"
 *   | "source-invalid"
 *   | "source-needs-stubs"
 *   | "source-unknown"
 *   | "span-from-after-shipped"
 *   | "span-from-after-to"
 *   | "span-invalid"
 *   | "span-required"
 *   | "span-to-before-from"
 *   | "span-to-before-shipped"
 *   | "span-year-invalid"
 *   | "spending-not-reimbursable"
 *   | "split-fixed"
 *   | "split-not-kept-with"
 *   | "split-ratio-invalid"
 *   | "split-security-missing"
 *   | "split-transaction-is-trade"
 *   | "splits-unbalanced"
 *   | "start-after-payment"
 *   | "state-invalid"
 *   | "statement-does-not-add-up"
 *   | "statement-empty"
 *   | "statement-interval-invalid"
 *   | "statement-kept-already"
 *   | "statement-type-unsupported"
 *   | "statements-off"
 *   | "status-invalid"
 *   | "strategy-fixed"
 *   | "strike-not-above-zero"
 *   | "strike-not-positive"
 *   | "strike-required"
 *   | "symbol-invalid"
 *   | "symbol-letters-invalid"
 *   | "symbol-missing"
 *   | "symbol-required"
 *   | "symbol-too-long"
 *   | "symbol-unwatchable"
 *   | "symbol-watched-already"
 *   | "sync-account-missing"
 *   | "tag-has-comma"
 *   | "tag-not-yours"
 *   | "tag-on-read-only"
 *   | "tag-private-fixed"
 *   | "tag-public-already"
 *   | "tag-public-fixed"
 *   | "tag-public-taken"
 *   | "tag-required"
 *   | "tag-stale"
 *   | "tag-taken"
 *   | "tag-too-long"
 *   | "tag-unknown"
 *   | "tags-invalid"
 *   | "target-invalid"
 *   | "target-kind-invalid"
 *   | "tax-book-account-fixed"
 *   | "tax-book-read-only"
 *   | "tax-tag-invalid"
 *   | "tax-year-invalid"
 *   | "term-invalid"
 *   | "test-email-failed"
 *   | "thumbnail-missing"
 *   | "time-zone-kept"
 *   | "token-account-unread"
 *   | "token-fixed"
 *   | "token-not-found"
 *   | "token-portfolio-unread"
 *   | "token-refused"
 *   | "token-scope-unseen"
 *   | "too-large"
 *   | "total-check-blank"
 *   | "total-check-fixed"
 *   | "trade-from-assignment-fixed"
 *   | "trade-from-ending-fixed"
 *   | "trade-symbol-required"
 *   | "transaction-fixed"
 *   | "transaction-from-action-fixed"
 *   | "transaction-kind-invalid"
 *   | "transaction-not-deposit"
 *   | "transaction-not-found"
 *   | "transaction-not-out"
 *   | "transaction-not-plans"
 *   | "transaction-not-transfer"
 *   | "transaction-on-chain-fixed"
 *   | "transaction-part-not-found"
 *   | "transaction-reserve-not-held"
 *   | "transaction-tagged-already"
 *   | "transaction-unknown"
 *   | "transfer-taken"
 *   | "two-step-already-off"
 *   | "two-step-expired"
 *   | "two-step-not-started"
 *   | "two-step-off"
 *   | "two-step-on-already"
 *   | "type-fixed"
 *   | "type-invalid"
 *   | "type-not-allowed"
 *   | "unit-invalid"
 *   | "unlocked-already"
 *   | "unreachable"
 *   | "unsigned"
 *   | "until-after-school"
 *   | "until-after-target"
 *   | "until-before-from"
 *   | "until-invalid"
 *   | "until-too-late"
 *   | "upload-gone"
 *   | "upload-limit-exceeded"
 *   | "upload-started-already"
 *   | "uploads-busy"
 *   | "uploads-in-flight"
 *   | "user-cannot-join"
 *   | "user-delete-refused"
 *   | "user-email-taken"
 *   | "user-inactive"
 *   | "user-not-listed"
 *   | "user-unknown"
 *   | "username-fixed"
 *   | "username-invalid"
 *   | "username-taken"
 *   | "valuation-fixed"
 *   | "valuation-invalid"
 *   | "value-invalid"
 *   | "value-missing"
 *   | "value-not-option"
 *   | "version-required"
 *   | "wallet-entries-too-many"
 *   | "wallet-key-invalid"
 *   | "wallet-key-not-public"
 *   | "wallet-key-unread"
 *   | "watch-fixed"
 *   | "weight-not-positive"
 *   | "weight-required"
 *   | "window-answer-unread"
 *   | "window-copy-too-new"
 *   | "window-copy-unopened"
 *   | "window-undrawn"
 *   | "word-wrong"
 *   | "words-wrong"
 *   | "write-refused"
 *   | "year-invalid"
 *   | "year-missing"
 *   | "year-not-year"
 *   | "year-too-far"
 *   | "year-unknown"
 *   | "years-invalid"
 *   | "zone-invalid"
 * )} code
 * @property {string} errorId
 * @property {Array<ProblemFieldError>} errors
 */

/**
 * @typedef {Object} ProblemFieldError
 * @property {unknown} field
 * @property {string} [id]
 * @property {(
 *   | (
 *       | "account-chosen-already"
 *       | "account-disabled"
 *       | "account-fixed"
 *       | "account-in-book"
 *       | "account-missing"
 *       | "account-not-529"
 *       | "account-not-changeable"
 *       | "account-not-counted"
 *       | "account-not-loan"
 *       | "account-not-physical"
 *       | "account-not-plans"
 *       | "account-not-synced"
 *       | "account-not-wallet"
 *       | "account-owner-only"
 *       | "account-unknown"
 *       | "account-unshared"
 *       | "accounts-unknown"
 *       | "action-fixed"
 *       | "address-calls-too-many"
 *       | "address-has-credentials"
 *       | "address-invalid"
 *       | "address-version-unsupported"
 *       | "admin-exists"
 *       | "admin-is-last"
 *       | "admins-group-admin-needed"
 *       | "admins-group-built-in"
 *       | "admins-only"
 *       | "admins-only-in-use"
 *       | "alert.not-open"
 *       | "allocation-invalid"
 *       | "already-linked"
 *       | "amended-filing-is-itself"
 *       | "amount-given-in-budget"
 *       | "amount-has-sign"
 *       | "amount-invalid"
 *       | "amount-mismatch"
 *       | "amount-negative"
 *       | "amount-not-above-zero"
 *       | "amount-not-amount"
 *       | "amount-not-negative"
 *       | "amount-not-positive"
 *       | "amount-over-awaited"
 *       | "amount-over-unassigned"
 *       | "amount-required"
 *       | "amount-signed-twice"
 *       | "amount-text-unread"
 *       | "anchor-fixed"
 *       | "answer-clock-off"
 *       | "answer-forged"
 *       | "answer-invalid"
 *       | "answer-not-signed"
 *       | "answer-unsigned"
 *       | "attach-read-only"
 *       | "attestation-invalid"
 *       | "attestation-missing"
 *       | "attestation-refused"
 *       | "avatar-invalid"
 *       | "backups-not-available"
 *       | "bad-signature"
 *       | "balance-from-file-fixed"
 *       | "basis-invalid"
 *       | "basis-not-on-lots"
 *       | "benchmark-invalid"
 *       | "beneficiary-invalid"
 *       | "beneficiary-required"
 *       | "birth-year-invalid"
 *       | "birth-year-not-distinct"
 *       | "birth-year-unset"
 *       | "birthday-month-invalid"
 *       | "birthday-no-day"
 *       | "birthday-no-month"
 *       | "birthday-not-in-month"
 *       | "bitcoin-address-invalid"
 *       | "bitcoin-not-set"
 *       | "book-accounts-filers-only"
 *       | "book-fixed"
 *       | "box-invalid"
 *       | "brokerage-photo-unsupported"
 *       | "budget-fixed"
 *       | "budget-not-counting"
 *       | "budget-required"
 *       | "budget-twice"
 *       | "budget-unknown"
 *       | "built-on-invalid"
 *       | "bundle-arch-other"
 *       | "bundle-invalid"
 *       | "bundle-is-own-release"
 *       | "bundle-too-large"
 *       | "bundle-unusable"
 *       | "busy"
 *       | "cadence-invalid"
 *       | "call-action-key-needed"
 *       | "call-body-forged"
 *       | "call-body-too-large"
 *       | "call-body-type-unsupported"
 *       | "call-clock-off"
 *       | "call-digest-unnamed"
 *       | "call-failed"
 *       | "call-forged"
 *       | "call-not-signed"
 *       | "call-protocol-unnamed"
 *       | "call-protocol-unsupported"
 *       | "call-replayed"
 *       | "calls-too-many"
 *       | "cant-show"
 *       | "capital-gain-needs-investing"
 *       | "card-unknown"
 *       | "cash-negative"
 *       | "cash-not-positive"
 *       | "cash-required"
 *       | "category-delete-in-use"
 *       | "category-in-use"
 *       | "category-kept"
 *       | "category-merge-admins-only"
 *       | "category-merge-in-use"
 *       | "category-merge-moves-kept"
 *       | "category-missing"
 *       | "category-name-taken"
 *       | "category-not-savings"
 *       | "category-others-admins-only"
 *       | "category-shipped-admins-only"
 *       | "category-stale"
 *       | "category-twice"
 *       | "category-unknown"
 *       | "certificate-changed"
 *       | "certificate-mismatch"
 *       | "certificate-not-waiting"
 *       | "certificate-unread"
 *       | "change-empty"
 *       | "change-failed"
 *       | "change-fetch-invalid"
 *       | "change-item-kind-missing"
 *       | "change-item-owner-missing"
 *       | "change-item-write-failed"
 *       | "change-key-other"
 *       | "change-order-invalid"
 *       | "change-paused-refused"
 *       | "change-reach-missing"
 *       | "change-read-time-missing"
 *       | "change-refused"
 *       | "change-removed-id-missing"
 *       | "change-shape-invalid"
 *       | "change-unopened"
 *       | "change-unsigned"
 *       | "change-worker-refused"
 *       | "change-worker-stopped"
 *       | "change-worker-unexplained"
 *       | "change-write-failed"
 *       | "choice-invalid"
 *       | "claimed-as-invalid"
 *       | "class-invalid"
 *       | "class-not-served"
 *       | "class-unknown"
 *       | "clock-skew"
 *       | "close-contracts-not-held"
 *       | "closed-before-transaction"
 *       | "closed-in-future"
 *       | "code-invalid"
 *       | "code-used"
 *       | "code-wrong"
 *       | "color-chosen-already"
 *       | "color-fixed"
 *       | "color-invalid"
 *       | "computer-clock-off"
 *       | "confirmation-needed"
 *       | "connection-label-invalid"
 *       | "connection-not-found"
 *       | "connection-not-own"
 *       | "connection-unknown"
 *       | "connector-not-confirmed"
 *       | "connector-not-paired"
 *       | "connector-unknown"
 *       | "connector-unpaired"
 *       | "contract-not-open"
 *       | "contracts-above-held"
 *       | "contracts-missing"
 *       | "contracts-not-positive"
 *       | "contracts-not-whole"
 *       | "contracts-required"
 *       | "contracts-too-many"
 *       | "contribution-fixed"
 *       | "contribution-not-found"
 *       | "contribution-source-invalid"
 *       | "contributor-invalid"
 *       | "copy-access-key-unset"
 *       | "copy-choice-invalid"
 *       | "copy-key-exists"
 *       | "copy-key-missing"
 *       | "copy-later"
 *       | "copy-link-inactive"
 *       | "copy-locked"
 *       | "copy-not-found"
 *       | "copy-tries-above-maximum"
 *       | "copy-tries-too-many"
 *       | "copy-unknown"
 *       | "copy-unshared"
 *       | "copy-words-wrong"
 *       | "corporate-action-kind-invalid"
 *       | "correction-figure-fixed"
 *       | "count-mismatch"
 *       | "counted-fixed"
 *       | "counting-invalid"
 *       | "courier-answer-cut"
 *       | "courier-answer-key-other"
 *       | "courier-answer-not-object"
 *       | "courier-answer-other"
 *       | "courier-answer-secret-other"
 *       | "courier-answer-unsigned"
 *       | "courier-box-invalid"
 *       | "courier-certificate-mismatch"
 *       | "courier-credential-unknown"
 *       | "courier-files-other"
 *       | "courier-files-unsigned"
 *       | "courier-host-changed"
 *       | "courier-key-unread"
 *       | "courier-not-courier"
 *       | "courier-not-paired"
 *       | "courier-sealing-other"
 *       | "courier-sealing-unsigned"
 *       | "courier-unconfirmed"
 *       | "courier-unpaired"
 *       | "courier-unreached"
 *       | "coverage-invalid"
 *       | "cursor-invalid"
 *       | "daf-invalid"
 *       | "date-after-closing"
 *       | "date-after-sold"
 *       | "date-before-acquired"
 *       | "date-before-loan"
 *       | "date-in-future"
 *       | "date-in-past"
 *       | "date-invalid"
 *       | "date-missing"
 *       | "date-or-birth-year-required"
 *       | "date-outside-plan"
 *       | "date-price-typed-already"
 *       | "date-required"
 *       | "date-required-without-birth-year"
 *       | "date-today-or-earlier-required"
 *       | "date-too-far"
 *       | "date-unreadable"
 *       | "dates-invalid"
 *       | "day-not-in-month"
 *       | "day-required"
 *       | "days-invalid"
 *       | "deductible-not-on-parts"
 *       | "default-kept"
 *       | "default-set-delete-refused"
 *       | "delete-admins-only"
 *       | "deliverable-invalid"
 *       | "deliverable-missing"
 *       | "demo-not-installed"
 *       | "dependent-fixed"
 *       | "dependent-is-filer"
 *       | "dependent-twice"
 *       | "deposit-not-found"
 *       | "description-missing"
 *       | "description-too-long"
 *       | "descriptor-character-invalid"
 *       | "descriptor-checksum-mismatch"
 *       | "descriptor-ending-invalid"
 *       | "descriptor-key-not-xpub"
 *       | "descriptor-key-unread"
 *       | "descriptor-kind-unsupported"
 *       | "descriptor-multisig-invalid"
 *       | "descriptor-outer-unsupported"
 *       | "descriptor-sh-unsupported"
 *       | "descriptor-taproot-key-invalid"
 *       | "descriptor-tr-scripts-unsupported"
 *       | "descriptor-wsh-unsupported"
 *       | "detach-read-only"
 *       | "died-on-invalid"
 *       | "direction-invalid"
 *       | "document-attached-already"
 *       | "document-file-pruned"
 *       | "document-file-unread"
 *       | "document-fixed"
 *       | "document-in-use"
 *       | "document-line-fixed"
 *       | "document-notes-too-long"
 *       | "document-owner-only"
 *       | "document-read-only"
 *       | "document-unreadable"
 *       | "document-upload-needed"
 *       | "donation-fixed"
 *       | "donation-kind-invalid"
 *       | "draw-from-invalid"
 *       | "draw-invalid"
 *       | "draw-returns-invalid"
 *       | "driver-fixed"
 *       | "driver-invalid"
 *       | "due-date-missing"
 *       | "due-day-invalid"
 *       | "due-day-not-in-month"
 *       | "due-month-invalid"
 *       | "duration-missing"
 *       | "duration-required"
 *       | "duration-too-long"
 *       | "duration-too-short"
 *       | "duration-unit-twice"
 *       | "duration-unit-unknown"
 *       | "duration-units-out-of-order"
 *       | "duration-unread"
 *       | "ein-invalid"
 *       | "email-code-wrong"
 *       | "email-domain-other"
 *       | "email-invalid"
 *       | "email-joined-user-only"
 *       | "email-not-found"
 *       | "email-taken"
 *       | "end-before-start"
 *       | "entity-unknown"
 *       | "every-invalid"
 *       | "expense-fixed"
 *       | "expense-kind-invalid"
 *       | "expense-not-found"
 *       | "expiry-required"
 *       | "extended-due-missing"
 *       | "extension-filed-in-future"
 *       | "fees-negative"
 *       | "fees-required"
 *       | "field-not-of-kind"
 *       | "figure-corrected-already"
 *       | "figure-fixed"
 *       | "figure-not-number"
 *       | "figure-not-of-year"
 *       | "figure-number-invalid"
 *       | "figure-percent-invalid"
 *       | "figure-shipped-unchanged"
 *       | "figure-unknown"
 *       | "figure-yesno-invalid"
 *       | "file-accounts-too-many"
 *       | "file-column-missing"
 *       | "file-copy-key-missing"
 *       | "file-damaged"
 *       | "file-empty"
 *       | "file-fetch-failed"
 *       | "file-hash-other"
 *       | "file-kind-unsupported"
 *       | "file-meta-not-json"
 *       | "file-not-kept"
 *       | "file-ofx-unread"
 *       | "file-pdf-unread"
 *       | "file-post-not-multipart"
 *       | "file-post-parts-missing"
 *       | "file-pruned"
 *       | "file-refused"
 *       | "file-rows-missing"
 *       | "file-rows-under-header-missing"
 *       | "file-statement-missing"
 *       | "file-text-missing"
 *       | "file-text-unread"
 *       | "file-too-large"
 *       | "file-type"
 *       | "file-type-unsupported"
 *       | "file-unkept"
 *       | "file-unreadable"
 *       | "file-unsigned"
 *       | "filed-after-amendment"
 *       | "filed-before-original"
 *       | "filed-in-future"
 *       | "filed-on-missing"
 *       | "filer-has-a-book"
 *       | "filer-unknown"
 *       | "filers-invalid"
 *       | "filers-not-married"
 *       | "filers-only"
 *       | "filers-without-you"
 *       | "filing-fixed"
 *       | "filing-missing"
 *       | "filing-status-invalid"
 *       | "filing-unknown"
 *       | "filter-invalid"
 *       | "fingerprint-invalid"
 *       | "fingerprint-mismatch"
 *       | "form-direction-invalid"
 *       | "form-missing"
 *       | "from-month-before-line"
 *       | "from-spouse-overlap"
 *       | "fund-missing"
 *       | "fund-not-donor-advised"
 *       | "fund-not-plans"
 *       | "gap-invalid"
 *       | "gift-line-fixed"
 *       | "gift-plan-not-found"
 *       | "giver-invalid"
 *       | "giver-is-receiver"
 *       | "givers-missing"
 *       | "givers-without-you"
 *       | "giving-plan-exists"
 *       | "goal-fixed"
 *       | "goal-invalid"
 *       | "grantee-missing"
 *       | "grantee-shared-already"
 *       | "group-built-in"
 *       | "group-delete-refused"
 *       | "group-inactive"
 *       | "group-invalid"
 *       | "group-is-admins"
 *       | "group-name-taken"
 *       | "group-not-listed"
 *       | "group-unknown"
 *       | "halves-differ"
 *       | "held-from-after"
 *       | "held-not-enough"
 *       | "holding-not-listed"
 *       | "holding-not-own"
 *       | "holiday-invalid"
 *       | "host-changed"
 *       | "household-unshared"
 *       | "how-invalid"
 *       | "id-invalid"
 *       | "id-repeated"
 *       | "id-taken"
 *       | "image-pixels-above-maximum"
 *       | "image-too-large"
 *       | "image-unread"
 *       | "import-failed"
 *       | "import-trade-side-other"
 *       | "improvement-fixed"
 *       | "income-missing"
 *       | "income-too-many"
 *       | "input-age-invalid"
 *       | "input-fees-invalid"
 *       | "input-flag-invalid"
 *       | "input-growth-invalid"
 *       | "input-horizon-invalid"
 *       | "input-invalid"
 *       | "input-model-invalid"
 *       | "input-negative"
 *       | "input-not-group"
 *       | "input-not-whole"
 *       | "input-percent-invalid"
 *       | "input-person-invalid"
 *       | "input-rate-invalid"
 *       | "input-required"
 *       | "input-retire-age-invalid"
 *       | "input-retirement-invalid"
 *       | "input-return-invalid"
 *       | "input-rule-invalid"
 *       | "input-runs-invalid"
 *       | "input-school-years-invalid"
 *       | "input-source-invalid"
 *       | "input-start-age-invalid"
 *       | "input-tax-rate-invalid"
 *       | "input-text-invalid"
 *       | "input-unknown"
 *       | "input-volatility-invalid"
 *       | "input-year-invalid"
 *       | "input.body-not-json"
 *       | "input.field-unknown"
 *       | "input.list-too-long"
 *       | "input.list-too-short"
 *       | "input.request-invalid"
 *       | "input.value-above-maximum"
 *       | "input.value-below-minimum"
 *       | "input.value-invalid"
 *       | "input.value-not-above"
 *       | "input.value-not-below"
 *       | "input.value-not-bool"
 *       | "input.value-not-date"
 *       | "input.value-not-datetime"
 *       | "input.value-not-list"
 *       | "input.value-not-number"
 *       | "input.value-not-offered"
 *       | "input.value-not-text"
 *       | "input.value-not-whole"
 *       | "input.value-pattern-mismatch"
 *       | "input.value-required"
 *       | "input.value-too-long"
 *       | "input.value-too-short"
 *       | "instrument-not-held"
 *       | "instrument-not-listed"
 *       | "instrument-not-open"
 *       | "instrument-unknown"
 *       | "interest-method-invalid"
 *       | "interval-invalid"
 *       | "invitation-joined-already"
 *       | "item-fixed"
 *       | "item-not-found"
 *       | "item-not-home"
 *       | "items-missing"
 *       | "kept-by-invalid"
 *       | "key-needed"
 *       | "keys-invalid"
 *       | "keys-not-mainnet"
 *       | "keys-not-public"
 *       | "keys-too-long"
 *       | "keys-unsigned"
 *       | "kind-corporate-elsewhere"
 *       | "kind-invalid"
 *       | "kind-item-elsewhere"
 *       | "kind-needs-investing"
 *       | "kind-needs-investing-actions"
 *       | "kind-needs-investing-trades"
 *       | "kind-option-elsewhere"
 *       | "label-invalid"
 *       | "label-taken"
 *       | "landing-not-found"
 *       | "lead-invalid"
 *       | "left-out-kept"
 *       | "left-out-unchanged"
 *       | "leg-not-held"
 *       | "legs-differ"
 *       | "legs-grouped-already"
 *       | "legs-missing"
 *       | "legs-option-missing"
 *       | "legs-twice"
 *       | "limit"
 *       | "limit-invalid"
 *       | "line-amount-signed-twice"
 *       | "line-date-after-closing"
 *       | "line-fixed"
 *       | "line-not-kept-with"
 *       | "line-unknown"
 *       | "line-used"
 *       | "link-active"
 *       | "link-address-invalid"
 *       | "link-address-unset"
 *       | "link-cannot-be"
 *       | "link-cannot-take"
 *       | "link-clocks-differ"
 *       | "link-code-damaged"
 *       | "link-code-not-one"
 *       | "link-directory-refused"
 *       | "link-ended"
 *       | "link-exchange-failed"
 *       | "link-file-unnamed"
 *       | "link-file-unopened"
 *       | "link-in-state"
 *       | "link-invalid"
 *       | "link-invited"
 *       | "link-not-active"
 *       | "link-not-found"
 *       | "link-not-json"
 *       | "link-not-requested"
 *       | "link-not-valid"
 *       | "link-paused"
 *       | "link-peer-gone"
 *       | "link-peer-protocol-other"
 *       | "link-peer-state-refused"
 *       | "link-pending"
 *       | "link-requested"
 *       | "link-too-long"
 *       | "link-unchanged"
 *       | "link-unknown"
 *       | "link-unreached"
 *       | "linked-server-not-moolakata"
 *       | "linked-user-read-only"
 *       | "loan-exists"
 *       | "loan-fixed"
 *       | "loan-month-invalid"
 *       | "loan-plan-fixed"
 *       | "loan-rate-invalid"
 *       | "loan-terms-delete-refused"
 *       | "loan-terms-unset"
 *       | "locked"
 *       | "login-missing"
 *       | "long-option-assign-refused"
 *       | "loss-carried-negative"
 *       | "lot-invalid"
 *       | "lot-method-invalid"
 *       | "lot-missing"
 *       | "lot-not-of-holding"
 *       | "lot-pick-unsupported"
 *       | "lot-unknown"
 *       | "lots-unbalanced"
 *       | "lump-incomplete"
 *       | "mail-count-invalid"
 *       | "mail-courier-refused"
 *       | "mail-day-invalid"
 *       | "mail-entries-above-maximum"
 *       | "mail-entries-invalid"
 *       | "mail-link-above-maximum"
 *       | "mail-link-address-other"
 *       | "mail-link-address-unset"
 *       | "mail-link-invalid"
 *       | "mail-template-unknown"
 *       | "mail-text-above-maximum"
 *       | "mail-text-invalid"
 *       | "mail-text-not-one-line"
 *       | "mail-time-ran-out"
 *       | "mail-time-ran-out-after"
 *       | "mail-unwritten"
 *       | "mail-values-extra"
 *       | "mail-values-invalid"
 *       | "mail-values-missing"
 *       | "maker-only"
 *       | "mapping-missing"
 *       | "mapping-no-amount"
 *       | "mapping-no-date"
 *       | "mapping-no-date-format"
 *       | "mapping-no-payee"
 *       | "margin-invalid"
 *       | "mask-invalid"
 *       | "merge-child-unknown"
 *       | "merge-children-not-placed"
 *       | "merge-levels-too-many"
 *       | "merge-name-taken"
 *       | "merge-target-is-itself"
 *       | "merge-target-kind-other"
 *       | "metal-invalid"
 *       | "method-fixed"
 *       | "method-invalid"
 *       | "method-not-allowed"
 *       | "mix-age-below-least"
 *       | "mix-point-out-of-order"
 *       | "mix-point-time-invalid"
 *       | "mix-points-invalid"
 *       | "mix-total-invalid"
 *       | "month-invalid"
 *       | "month-not-first-day"
 *       | "month-number-invalid"
 *       | "month-required"
 *       | "months-invalid"
 *       | "months-out-of-order"
 *       | "months-overlap"
 *       | "move-fixed"
 *       | "move-invalid"
 *       | "move-month-invalid"
 *       | "move-not-found"
 *       | "move-source-invalid"
 *       | "moves-needed"
 *       | "moves-off"
 *       | "multiplier-invalid"
 *       | "name-has-chevron"
 *       | "name-invalid"
 *       | "name-missing"
 *       | "name-not-one-line"
 *       | "name-required"
 *       | "name-taken"
 *       | "name-too-long"
 *       | "new-symbol-required"
 *       | "not-arrived"
 *       | "not-confirmed"
 *       | "not-linked"
 *       | "not-moolakata-courier"
 *       | "not-shared"
 *       | "note-required"
 *       | "note-too-long"
 *       | "notes-too-long"
 *       | "occasion-invalid"
 *       | "occasion-name-required"
 *       | "occasion-name-too-long"
 *       | "ocr-model-mismatch"
 *       | "ocr-model-missing"
 *       | "opening-incomplete"
 *       | "option-close-invalid"
 *       | "option-contracts-partial"
 *       | "option-expired"
 *       | "option-fees-required"
 *       | "option-multiplier-missing"
 *       | "option-not-found"
 *       | "organization-missing"
 *       | "organization-unknown"
 *       | "origin-refused"
 *       | "overspend-invalid"
 *       | "owed-by-too-long"
 *       | "own-accounts-choice-fixed"
 *       | "owner-only"
 *       | "page-origin-refused"
 *       | "page-release-stale"
 *       | "page-version-stale"
 *       | "paid-on-required"
 *       | "pairing-fixed"
 *       | "pairing-not-found"
 *       | "pairing-unconfirmed"
 *       | "parent-has-children"
 *       | "parent-not-top"
 *       | "part-unknown"
 *       | "password-is-default"
 *       | "password-needed"
 *       | "password-too-common"
 *       | "password-too-long"
 *       | "password-too-short"
 *       | "password-wrong"
 *       | "pattern-flags-unsupported"
 *       | "pattern-invalid"
 *       | "pattern-no-atomic"
 *       | "pattern-no-lookaround"
 *       | "pattern-re-empty"
 *       | "pattern-required"
 *       | "pattern-too-long"
 *       | "payee-too-long"
 *       | "payment-fixed"
 *       | "payments-mode-invalid"
 *       | "peer-refused"
 *       | "people-invalid"
 *       | "people-missing"
 *       | "percent-invalid"
 *       | "period-backwards"
 *       | "period-fixed"
 *       | "period-missing"
 *       | "period-reconciled-fixed"
 *       | "periods-outside"
 *       | "periods-overlap"
 *       | "person-exists"
 *       | "person-inactive"
 *       | "person-invalid"
 *       | "person-is-own-ancestor"
 *       | "person-is-same"
 *       | "person-is-user"
 *       | "person-is-user-delete"
 *       | "person-not-listed"
 *       | "person-not-of-household"
 *       | "person-not-of-projection"
 *       | "person-read-only"
 *       | "person-repeated"
 *       | "person-required"
 *       | "person-unknown"
 *       | "phase-out-end-below-start"
 *       | "photo-unread"
 *       | "phrase-gone"
 *       | "phrase-invalid"
 *       | "phrase-needed"
 *       | "phrase-tries-too-many"
 *       | "phrase-wrong"
 *       | "pick-fixed"
 *       | "pick-not-a-sale"
 *       | "pick-over"
 *       | "picks-over"
 *       | "place-missing"
 *       | "plan-delete-refused"
 *       | "plan-exists"
 *       | "plan-fixed"
 *       | "plan-line-delete-refused"
 *       | "plan-not-found"
 *       | "plan-year-fixed"
 *       | "planned-elsewhere"
 *       | "points-day-invalid"
 *       | "points-missing"
 *       | "points-purpose-invalid"
 *       | "portfolio-required"
 *       | "position-unnamed"
 *       | "positions-each-unnamed"
 *       | "premium-invalid"
 *       | "premium-negative"
 *       | "premium-required"
 *       | "previous-key-not-found"
 *       | "price-date-in-future"
 *       | "price-fixed"
 *       | "price-key-invalid"
 *       | "price-negative"
 *       | "price-not-positive"
 *       | "price-required"
 *       | "prices-refresh-not-available"
 *       | "principal-negative"
 *       | "principal-not-positive"
 *       | "private-not-creator"
 *       | "proceeds-required"
 *       | "profile-email-unset"
 *       | "profile-user-only"
 *       | "profile-year-invalid"
 *       | "progress-invalid"
 *       | "projection-beneficiary-unset"
 *       | "projection-owner-only"
 *       | "projection-unknown"
 *       | "projection-unshared"
 *       | "projections-is-own"
 *       | "protocol-unsupported"
 *       | "prune-categories-missing"
 *       | "public-url-needed"
 *       | "purity-invalid"
 *       | "quantity-invalid"
 *       | "quantity-not-positive"
 *       | "quantity-over"
 *       | "quantity-over-lot"
 *       | "quantity-required"
 *       | "quarter-invalid"
 *       | "range-invalid"
 *       | "rate-invalid"
 *       | "rate-limited"
 *       | "ratio-not-positive"
 *       | "ratio-required"
 *       | "read-only"
 *       | "reader-answer-invalid"
 *       | "reader-failed"
 *       | "reader-invalid"
 *       | "reader-is-receiver"
 *       | "reader-job-unknown"
 *       | "reader-memory-exceeded"
 *       | "reader-stopped"
 *       | "reader-time-exceeded"
 *       | "reader-unstarted"
 *       | "reading-off"
 *       | "reauth-required"
 *       | "receipts-reading-off"
 *       | "received-gift-in-plan"
 *       | "receiver-has-gifts"
 *       | "receiver-invalid"
 *       | "receiver-not-in-plan"
 *       | "receivers-count-invalid"
 *       | "receivers-not-couple"
 *       | "receivers-not-of-plan"
 *       | "receivers-without-recorder"
 *       | "reconciliation-fixed"
 *       | "reconciliation-not-balanced"
 *       | "record-not-found"
 *       | "record-not-there"
 *       | "record-owner-only"
 *       | "record-version-stale"
 *       | "recorder-only"
 *       | "reencrypt-key-pending"
 *       | "reencrypt-pending"
 *       | "reference-missing"
 *       | "refused"
 *       | "reimbursable-invalid"
 *       | "reimbursable-twice"
 *       | "reinvestment-amount-not-negative"
 *       | "relation-invalid"
 *       | "relationship-change-not-yours"
 *       | "relationship-confirm-not-yours"
 *       | "relationship-exists"
 *       | "relationship-not-marriage"
 *       | "relationship-not-yours"
 *       | "release-attested-already"
 *       | "release-in-use"
 *       | "release-not-found"
 *       | "release-not-offered"
 *       | "release-not-published"
 *       | "release-stale"
 *       | "release-unknown"
 *       | "release-upload-gone"
 *       | "replayed"
 *       | "request-http-failed"
 *       | "request-not-signed-in"
 *       | "request-not-waiting"
 *       | "request-username-taken"
 *       | "reserve-unknown"
 *       | "resource-not-found"
 *       | "result-invalid"
 *       | "right-invalid"
 *       | "rmd-age-invalid"
 *       | "rmd-divisor-invalid"
 *       | "roll-underlying-differs"
 *       | "root-invalid"
 *       | "roth-part-unknown"
 *       | "row-action-unread"
 *       | "row-amount-missing"
 *       | "row-amount-unread"
 *       | "row-contracts-partial"
 *       | "row-date-unread"
 *       | "row-from-reinvestment-fixed"
 *       | "row-not-cash"
 *       | "row-option-action-unread"
 *       | "row-unknown"
 *       | "rows-missing"
 *       | "rows-or-result-not-both"
 *       | "rows-too-many"
 *       | "rule-action-missing"
 *       | "rule-not-found"
 *       | "rules-too-many"
 *       | "said-rmd-waived"
 *       | "sale-fees-required"
 *       | "sats-choice-invalid"
 *       | "save-ops-too-many"
 *       | "save-refused"
 *       | "scenarios-out-of-order"
 *       | "scope-invalid"
 *       | "sealed-invalid"
 *       | "sealing-unsigned"
 *       | "secret-refused"
 *       | "security-id-missing"
 *       | "sent-invalid"
 *       | "server-cannot-unlock"
 *       | "server-error"
 *       | "server-not-started"
 *       | "server-only"
 *       | "server-re-encrypting-busy"
 *       | "session-expired"
 *       | "set-unknown"
 *       | "setting-avatar-image-invalid"
 *       | "setting-avatar-kind-invalid"
 *       | "setting-choice-invalid"
 *       | "setting-color-invalid"
 *       | "setting-domain-invalid"
 *       | "setting-domains-invalid"
 *       | "setting-duration-invalid"
 *       | "setting-duration-not-in-steps"
 *       | "setting-duration-too-large"
 *       | "setting-duration-too-small"
 *       | "setting-email-invalid"
 *       | "setting-fixed"
 *       | "setting-host-invalid"
 *       | "setting-initials-invalid"
 *       | "setting-internal-fixed"
 *       | "setting-key-unknown"
 *       | "setting-link-url-invalid"
 *       | "setting-no-ipv6"
 *       | "setting-not-found"
 *       | "setting-not-in-steps"
 *       | "setting-not-whole"
 *       | "setting-on-off"
 *       | "setting-range-invalid"
 *       | "setting-ranges-invalid"
 *       | "setting-required"
 *       | "setting-saved-already"
 *       | "setting-text-invalid"
 *       | "setting-time-invalid"
 *       | "setting-time-zone-invalid"
 *       | "setting-too-large"
 *       | "setting-too-long"
 *       | "setting-too-small"
 *       | "setting-unknown"
 *       | "setting-url-invalid"
 *       | "settings-address-invalid"
 *       | "settings-not-text"
 *       | "settings-out-of-range"
 *       | "settings-required"
 *       | "settings-too-long"
 *       | "setup-key-exists"
 *       | "sex-invalid"
 *       | "share-fixed"
 *       | "share-out-of-range"
 *       | "share-read-only"
 *       | "share-required"
 *       | "sharing-owner-only"
 *       | "short-option-exercise-refused"
 *       | "side-held-other"
 *       | "sign-in-code-wrong"
 *       | "sign-in-credentials-wrong"
 *       | "sign-in-elsewhere"
 *       | "sign-in-needs-tls"
 *       | "sign-in-not-https"
 *       | "sign-in-password-wrong"
 *       | "sign-in-too-long"
 *       | "signup-needs-email"
 *       | "signup-off"
 *       | "since-in-future"
 *       | "since-invalid"
 *       | "since-required"
 *       | "smtp-failed"
 *       | "smtp-not-set"
 *       | "sold-before-bought"
 *       | "someone-not-here"
 *       | "source-added-already"
 *       | "source-failed"
 *       | "source-fixed"
 *       | "source-invalid"
 *       | "source-needs-stubs"
 *       | "source-unknown"
 *       | "span-from-after-shipped"
 *       | "span-from-after-to"
 *       | "span-invalid"
 *       | "span-required"
 *       | "span-to-before-from"
 *       | "span-to-before-shipped"
 *       | "span-year-invalid"
 *       | "spending-not-reimbursable"
 *       | "split-fixed"
 *       | "split-not-kept-with"
 *       | "split-ratio-invalid"
 *       | "split-security-missing"
 *       | "split-transaction-is-trade"
 *       | "splits-unbalanced"
 *       | "start-after-payment"
 *       | "state-invalid"
 *       | "statement-does-not-add-up"
 *       | "statement-empty"
 *       | "statement-interval-invalid"
 *       | "statement-kept-already"
 *       | "statement-type-unsupported"
 *       | "statements-off"
 *       | "status-invalid"
 *       | "strategy-fixed"
 *       | "strike-not-above-zero"
 *       | "strike-not-positive"
 *       | "strike-required"
 *       | "symbol-invalid"
 *       | "symbol-letters-invalid"
 *       | "symbol-missing"
 *       | "symbol-required"
 *       | "symbol-too-long"
 *       | "symbol-unwatchable"
 *       | "symbol-watched-already"
 *       | "sync-account-missing"
 *       | "tag-has-comma"
 *       | "tag-not-yours"
 *       | "tag-on-read-only"
 *       | "tag-private-fixed"
 *       | "tag-public-already"
 *       | "tag-public-fixed"
 *       | "tag-public-taken"
 *       | "tag-required"
 *       | "tag-stale"
 *       | "tag-taken"
 *       | "tag-too-long"
 *       | "tag-unknown"
 *       | "tags-invalid"
 *       | "target-invalid"
 *       | "target-kind-invalid"
 *       | "tax-book-account-fixed"
 *       | "tax-book-read-only"
 *       | "tax-tag-invalid"
 *       | "tax-year-invalid"
 *       | "term-invalid"
 *       | "test-email-failed"
 *       | "thumbnail-missing"
 *       | "time-zone-kept"
 *       | "token-account-unread"
 *       | "token-fixed"
 *       | "token-not-found"
 *       | "token-portfolio-unread"
 *       | "token-refused"
 *       | "token-scope-unseen"
 *       | "too-large"
 *       | "total-check-blank"
 *       | "total-check-fixed"
 *       | "trade-from-assignment-fixed"
 *       | "trade-from-ending-fixed"
 *       | "trade-symbol-required"
 *       | "transaction-fixed"
 *       | "transaction-from-action-fixed"
 *       | "transaction-kind-invalid"
 *       | "transaction-not-deposit"
 *       | "transaction-not-found"
 *       | "transaction-not-out"
 *       | "transaction-not-plans"
 *       | "transaction-not-transfer"
 *       | "transaction-on-chain-fixed"
 *       | "transaction-part-not-found"
 *       | "transaction-reserve-not-held"
 *       | "transaction-tagged-already"
 *       | "transaction-unknown"
 *       | "transfer-taken"
 *       | "two-step-already-off"
 *       | "two-step-expired"
 *       | "two-step-not-started"
 *       | "two-step-off"
 *       | "two-step-on-already"
 *       | "type-fixed"
 *       | "type-invalid"
 *       | "type-not-allowed"
 *       | "unit-invalid"
 *       | "unlocked-already"
 *       | "unreachable"
 *       | "unsigned"
 *       | "until-after-school"
 *       | "until-after-target"
 *       | "until-before-from"
 *       | "until-invalid"
 *       | "until-too-late"
 *       | "upload-gone"
 *       | "upload-limit-exceeded"
 *       | "upload-started-already"
 *       | "uploads-busy"
 *       | "uploads-in-flight"
 *       | "user-cannot-join"
 *       | "user-delete-refused"
 *       | "user-email-taken"
 *       | "user-inactive"
 *       | "user-not-listed"
 *       | "user-unknown"
 *       | "username-fixed"
 *       | "username-invalid"
 *       | "username-taken"
 *       | "valuation-fixed"
 *       | "valuation-invalid"
 *       | "value-invalid"
 *       | "value-missing"
 *       | "value-not-option"
 *       | "version-required"
 *       | "wallet-entries-too-many"
 *       | "wallet-key-invalid"
 *       | "wallet-key-not-public"
 *       | "wallet-key-unread"
 *       | "watch-fixed"
 *       | "weight-not-positive"
 *       | "weight-required"
 *       | "window-answer-unread"
 *       | "window-copy-too-new"
 *       | "window-copy-unopened"
 *       | "window-undrawn"
 *       | "word-wrong"
 *       | "words-wrong"
 *       | "write-refused"
 *       | "year-invalid"
 *       | "year-missing"
 *       | "year-not-year"
 *       | "year-too-far"
 *       | "year-unknown"
 *       | "years-invalid"
 *       | "zone-invalid"
 *     )
 *   | string
 * )} code
 * @property {string} message
 * @property {Object<string, unknown>} [values]
 * @property {Array<unknown>} [parts]
 */

/**
 * @typedef {Object} Profile
 * @property {string} id
 * @property {string} username
 * @property {string} displayName
 * @property {(string | null)} email
 * @property {(string | null)} pendingEmail
 * @property {(string | null)} avatar
 * @property {string} timeZone
 * @property {string} zone
 * @property {string} personId
 * @property {string} sex
 * @property {(number | null)} birthMonth
 * @property {(number | null)} birthDay
 * @property {(number | null)} birthYear
 * @property {string} alertEmails
 * @property {string} bitcoinUnit
 * @property {Array<string>} shownProjectionIds
 * @property {(string | null)} activeBudgetId
 * @property {TwoStep} twoStep
 * @property {Array<Relation>} relations
 * @property {(Spouse | null)} spouse
 * @property {(Partner | null)} partner
 * @property {number} version
 */

/**
 * @typedef {Object} ProjectionDetail
 * @property {string} id
 * @property {string} name
 * @property {string} goal
 * @property {boolean} active
 * @property {Access} access
 * @property {string} ownerName
 * @property {Object<string, unknown>} builtOn
 * @property {string} builtOnLabel
 * @property {(string | SaidOut)} headline
 * @property {(string | null)} status
 * @property {boolean} shown
 * @property {number} sharedWith
 * @property {number} version
 * @property {Object<string, unknown>} inputs
 * @property {string} assumptionSet
 * @property {Object<string, unknown>} result
 * @property {(string | SaidOut | null)} basisNote
 * @property {(string | SaidOut | null)} rmdNote
 * @property {(string | SaidOut | null)} drawnNote
 * @property {(Object<string, unknown> | null)} tracking
 * @property {(string | null)} baselineAt
 */

/**
 * A projection as a draft saves it (S6.6): its goal chosen when it is made. An active
 * one's new inputs become its baseline only when `rebaseline` asks it (S6.7.4); it is an
 * instruction, never kept.
 * @typedef {Object} ProjectionRecord
 * @property {string} name
 * @property {string} goal
 * @property {Object<string, unknown>} builtOn
 * @property {Object<string, unknown>} [inputs]
 * @property {boolean} [rebaseline]
 */

/**
 * @typedef {Object} ProjectionRow
 * @property {string} id
 * @property {string} name
 * @property {string} goal
 * @property {boolean} active
 * @property {Access} access
 * @property {string} ownerName
 * @property {Object<string, unknown>} builtOn
 * @property {string} builtOnLabel
 * @property {(string | SaidOut)} headline
 * @property {(string | null)} status
 * @property {boolean} shown
 * @property {number} sharedWith
 * @property {number} version
 */

/**
 * A grant as the share dialog's draft saves it (S10.4): an item shared with one user or
 * one group, at Read or Write; with a linked server's person, at Read, with Include receipts
 * their images and text cross too (S11.5.1). It stays with its item and its grantee. Each
 * shareable kind saves its own (`AccountShareRecord`, …), its item a `targetId` of that kind.
 * @typedef {Object} ProjectionShareRecord
 * @property {string} targetId
 * @property {(string | null)} [userId]
 * @property {(string | null)} [groupId]
 * @property {("read" | "write")} allow
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 */

/**
 * A plan line estimated from history (S7.1.5).
 * @typedef {Object} Proposal
 * @property {string} categoryId
 * @property {string} label
 * @property {import('../kit/dec.js').Dec} amount
 * @property {string} cadence
 * @property {string} source
 * @property {(string | SaidOut)} detail
 * @property {(import('../kit/dec.js').Dec | null)} target
 */

/**
 * @typedef {Object} ProposalLeg
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {(import('../kit/dec.js').Dec | null)} quantity
 */

/**
 * @typedef {Object} ProposalOut
 * @property {string} kind
 * @property {string} accountId
 * @property {string} accountName
 * @property {string} underlying
 * @property {string} openedOn
 * @property {string} shape
 * @property {Array<ProposalLeg>} legs
 * @property {(string | null)} strategyId
 */

/**
 * @typedef {Object} PruneIn
 * @property {Array<string>} categories
 * @property {boolean} deleted
 * @property {number} count
 */

/**
 * @typedef {Object} PruneOut
 * @property {number} files
 * @property {number} bytes
 */

/**
 * @typedef {Object} Purchase
 * @property {string} transactionId
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} payee
 * @property {string} accountName
 * @property {(string | null)} category
 */

/**
 * @typedef {Object} Quarter
 * @property {string} jurisdiction
 * @property {number} quarter
 * @property {import('../kit/dec.js').Dec} amount
 */

/**
 * @typedef {Object} ReadingQueue
 * @property {number} waiting
 * @property {number} reading
 * @property {number} failed
 * @property {number} read
 * @property {(string | null)} lastRun
 * @property {(boolean | null)} [fileSandbox]
 */

/**
 * @typedef {Object} Recast
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} [fee]
 */

/**
 * @typedef {Object} RecastView
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} fee
 */

/**
 * @typedef {Object} ReceiverBudget
 * @property {string} personId
 * @property {(import('../kit/dec.js').Dec | null)} amount
 */

/**
 * @typedef {Object} ReceiverDue
 * @property {PersonRef} person
 * @property {number} planned
 * @property {number} bought
 * @property {string} missing
 */

/**
 * @typedef {Object} ReceiverYear
 * @property {PersonRef} person
 * @property {import('../kit/dec.js').Dec} spent
 * @property {(import('../kit/dec.js').Dec | null)} budget
 */

/**
 * @typedef {Object} ReconcileView
 * @property {Array<PeriodRow>} periods
 * @property {Array<Array<string>>} gaps
 * @property {Array<Array<string>>} overlaps
 * @property {Array<CheckRow>} checks
 * @property {Array<ValueCheckRow>} valueChecks
 * @property {(string | null)} holdingChecksAsOf
 * @property {Array<HoldingCheckRow>} holdingChecks
 * @property {boolean} needsAnchor
 * @property {boolean} openingStandIn
 * @property {Array<ReconciliationRow>} reconciliations
 */

/**
 * Ticking off against a statement (S1.11.6), as its dialog's draft saves it: made with the
 * statement's closing date and balance; `finished` once the ticked transactions leave no
 * difference, which marks them reconciled. A finished one stays; an unfinished one may go.
 * @typedef {Object} ReconciliationRecord
 * @property {string} statementDate
 * @property {import('../kit/dec.js').Dec} statementBalance
 * @property {string} accountId
 * @property {boolean} [finished]
 */

/**
 * @typedef {Object} ReconciliationRow
 * @property {string} id
 * @property {string} statementDate
 * @property {import('../kit/dec.js').Dec} statementBalance
 * @property {import('../kit/dec.js').Dec} cleared
 * @property {import('../kit/dec.js').Dec} difference
 * @property {(string | null)} finishedAt
 * @property {number} version
 */

/**
 * Shown once: only their hashes are kept.
 * @typedef {Object} RecoveryCodes
 * @property {Array<string>} codes
 */

/**
 * A recurring series (S7.5), or, for an account not shared with the viewer, an entry of
 * what its series of money in, or of money out, come to a month, by its name alone: no
 * payee, date, count or flag (S7.5.3, S10.3.4).
 * @typedef {Object} RecurringRow
 * @property {(string | null)} payee
 * @property {(string | null)} accountId
 * @property {string} accountName
 * @property {string} every
 * @property {(string | null)} last
 * @property {(string | null)} next
 * @property {import('../kit/dec.js').Dec} usual
 * @property {(import('../kit/dec.js').Dec | null)} lastAmount
 * @property {(number | null)} count
 * @property {boolean} missed
 * @property {boolean} changed
 */

/**
 * @typedef {Object} ReencryptIn
 * @property {Object<string, string>} [copies]
 */

/**
 * @typedef {Object} ReencryptReport
 * @property {string} finishedAt
 * @property {(string | null)} why
 * @property {Array<string>} documentsSetAside
 * @property {Array<string>} secretsSetAside
 * @property {Object<string, string>} copies
 * @property {(string | null)} [rotationUnfinished]
 */

/**
 * @typedef {Object} ReencryptScheduled
 * @property {string} at
 * @property {string} why
 * @property {Object<string, string>} copies
 * @property {boolean} started
 */

/**
 * @typedef {Object} Reencrypting
 * @property {string} stage
 * @property {number} done
 * @property {number} total
 */

/**
 * Someone the user is related to (S10.10.6): stored, or worked out from those.
 * @typedef {Object} Relation
 * @property {string} personId
 * @property {string} name
 * @property {string} word
 * @property {boolean} stored
 */

/**
 * @typedef {Object} RelationOut
 * @property {string} personId
 * @property {string} name
 * @property {string} key
 * @property {string} word
 * @property {boolean} stored
 * @property {(string | null)} label
 */

/**
 * @typedef {Object} RelationshipOut
 * @property {string} id
 * @property {Named} person1
 * @property {Named} person2
 * @property {string} relation
 * @property {(string | null)} label
 * @property {(string | null)} fromDate
 * @property {(string | null)} toDate
 * @property {(string | null)} endsOn
 * @property {(boolean | null)} confirmed
 * @property {Array<Named>} waitingFor
 * @property {boolean} canConfirm
 * @property {Access} access
 * @property {number} version
 */

/**
 * A relationship as a draft saves it (S10.10.4): a marriage changed in any way is
 * confirmed again, by whoever changed it for the sides they may confirm.
 * @typedef {Object} RelationshipRecord
 * @property {string} person1Id
 * @property {string} person2Id
 * @property {string} relation
 * @property {(string | null)} [label]
 * @property {(string | null)} [fromDate]
 * @property {(string | null)} [toDate]
 */

/**
 * An uploaded entry a copy may be drawn by (S11.7.3): the (missing) dropdown's item.
 * @typedef {Object} ReleaseChoice
 * @property {string} id
 * @property {string} release
 * @property {string} build
 * @property {boolean} attested
 * @property {string} by
 * @property {string} at
 */

/**
 * The source's release where its copy is named (S11.7.3): in its rows in Settings › Linked
 * Servers, and while its link waits to be approved. `mark` follows the version: *uploaded*
 * when an upload draws it (who, when), *missing* when nothing here draws it and it cannot be
 * fetched, with the uploaded entries it may be drawn by (`choices`, the same version, and the
 * same build when the source reports one) and, on an architecture no release is built for,
 * why (`noArch`); none for a download or this server's own release. A source that reports no
 * build is drawn by the one an admin chose (`picked`: who, when).
 * @typedef {Object} ReleaseLine
 * @property {string} version
 * @property {(string | null)} [build]
 * @property {(string | null)} [mark]
 * @property {(string | null)} [uploadedBy]
 * @property {(string | null)} [uploadedAt]
 * @property {(string | null)} [pickedBy]
 * @property {(string | null)} [pickedAt]
 * @property {Array<ReleaseChoice>} [choices]
 * @property {(string | null)} [noArch]
 */

/**
 * An entry of the repository of releases (S11.7.5, S11.10.2): its version, the
 * architecture it was built for (this server's) and its build id, whether it is attested
 * (its date then, when its attestation entered the transparency log), who uploaded it and
 * when, or that it was downloaded, and the links whose copy it draws, by the peer's name.
 * Removable only while none uses it. `release` is its
 * version (1.6.0), `version` the row's, which Remove is made against (S13.8.6).
 * @typedef {Object} ReleaseOut
 * @property {string} id
 * @property {number} version
 * @property {string} release
 * @property {string} arch
 * @property {string} build
 * @property {boolean} attested
 * @property {(string | null)} publishedAt
 * @property {string} source
 * @property {(string | null)} by
 * @property {string} at
 * @property {Array<string>} links
 */

/**
 * @typedef {Object} ReleasePickIn
 * @property {string} releaseId
 */

/**
 * Upload Release… begun (S11.7.5): a build with no attestation, of any version, or a
 * published release's attestation, the text of its `.sigstore.json` file.
 * @typedef {Object} ReleaseUploadIn
 * @property {boolean} [unattested]
 * @property {(string | null)} [attestation]
 */

/**
 * @typedef {Object} ReleaseUploadOut
 * @property {string} id
 * @property {string} expiresAt
 */

/**
 * An active projection that making another active turns off, and the accounts the two
 * share (a savings target's; S6.7.1).
 * @typedef {Object} Replaced
 * @property {string} id
 * @property {string} name
 * @property {Array<string>} accounts
 */

/**
 * @typedef {Object} ReserveHeld
 * @property {string} categoryId
 * @property {string} label
 * @property {import('../kit/dec.js').Dec} balance
 */

/**
 * @typedef {Object} Reset
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} rate
 */

/**
 * @typedef {Object} ResetView
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} rate
 */

/**
 * @typedef {Object} ResidenceOut
 * @property {string} name
 * @property {string} sold
 * @property {import('../kit/dec.js').Dec} gain
 * @property {import('../kit/dec.js').Dec} yearsOwned
 * @property {Array<LivedInOut>} livedIn
 */

/**
 * A re-encryption or a rotation scheduled, and the server restarting for it (S15.7.2):
 * the browser waits for the locked screen, where the phrase starts it.
 * @typedef {Object} Restarting
 * @property {boolean} restarting
 * @property {string} why
 * @property {string} fingerprint
 * @property {Object<string, string>} [copies]
 */

/**
 * @typedef {Object} RestoreReport
 * @property {(string | null)} at
 * @property {(string | null)} source
 * @property {Array<string>} documentsSetAside
 * @property {Array<string>} documentsUnopened
 * @property {Array<string>} secretsUnopened
 */

/**
 * @typedef {Object} RetirementOut
 * @property {Array<moolakata__ui__taxpanels__ContributionOut>} contributions
 * @property {Array<Amount>} distributions
 * @property {Array<RmdOut>} rmds
 * @property {(string | SaidOut | null)} [rmdWaived]
 * @property {Array<BasisOut>} bases
 * @property {Array<MovementOut>} conversions
 * @property {Array<MovementOut>} rollovers
 */

/**
 * @typedef {Object} ReturnRow
 * @property {string} id
 * @property {string} name
 * @property {Object<string, (string | null)>} periods
 * @property {Array<string>} empty
 */

/**
 * @typedef {Object} ReviewIn
 * @property {string} month
 */

/**
 * The month's review (S7.14): its loose ends, each with its action, and whether it was
 * reviewed and has changed since.
 * @typedef {Object} ReviewView
 * @property {string} month
 * @property {Array<Overspent>} overspent
 * @property {Array<ToMoveOut>} toMove
 * @property {number} uncategorized
 * @property {number} moved
 * @property {(import('../kit/dec.js').Dec | null)} toBudget
 * @property {(ReviewedOut | null)} reviewed
 * @property {Array<ReviewedOut>} history
 */

/**
 * @typedef {Object} ReviewedOut
 * @property {string} month
 * @property {string} at
 * @property {string} byName
 * @property {Array<string>} changes
 */

/**
 * @typedef {Object} RmdOut
 * @property {string} account
 * @property {string} owner
 * @property {number} age
 * @property {import('../kit/dec.js').Dec} balance
 * @property {import('../kit/dec.js').Dec} factor
 * @property {import('../kit/dec.js').Dec} due
 */

/**
 * Where an account's money comes from (S7.1.6), worked out unless chosen.
 * @typedef {Object} RoleOut
 * @property {string} accountId
 * @property {(string | null)} paidFromId
 * @property {boolean} paidFromLearned
 * @property {(string | null)} movedFromId
 * @property {boolean} movedFromProposed
 */

/**
 * @typedef {Object} Rolled
 * @property {Array<LegIn>} [roll]
 * @property {Array<string>} [declineRoll]
 */

/**
 * @typedef {Object} RolloverOut
 * @property {(string | null)} possibleFrom
 * @property {import('../kit/dec.js').Dec} limit
 * @property {import('../kit/dec.js').Dec} used
 * @property {import('../kit/dec.js').Dec} eligible
 * @property {import('../kit/dec.js').Dec} available
 */

/**
 * @typedef {Object} RotateIn
 * @property {string} token
 * @property {Object<string, string>} [words]
 * @property {(string | null)} [phrase]
 * @property {(string | null)} [code]
 * @property {Object<string, string>} [copies]
 */

/**
 * @typedef {Object} RuleList
 * @property {Array<RuleOut>} items
 * @property {number} uncategorized
 */

/**
 * @typedef {Object} RuleOut
 * @property {string} id
 * @property {number} position
 * @property {string} payeeMatch
 * @property {(import('../kit/dec.js').Dec | null)} amountMin
 * @property {(import('../kit/dec.js').Dec | null)} amountMax
 * @property {string} direction
 * @property {(string | null)} accountId
 * @property {(string | null)} accountName
 * @property {(string | null)} categoryId
 * @property {(string | null)} categoryPath
 * @property {boolean} categoryDeleted
 * @property {(string | null)} payee
 * @property {Array<string>} tags
 * @property {Array<string>} tagIds
 * @property {number} version
 */

/**
 * A rule as a draft saves it (S2.7): a new one goes last in the list, and one moved goes
 * to its `position` (from 0), the others closing up around it; the tags it sets are its
 * owner's.
 * @typedef {Object} RuleRecord
 * @property {string} payeeMatch
 * @property {(import('../kit/dec.js').Dec | null)} [amountMin]
 * @property {(import('../kit/dec.js').Dec | null)} [amountMax]
 * @property {string} [direction]
 * @property {(string | null)} [accountId]
 * @property {(string | null)} [categoryId]
 * @property {(string | null)} [payee]
 * @property {Array<string>} [tagIds]
 * @property {(number | null)} [position]
 */

/**
 * Words of the message table that name amounts (S12.3, S17.3.11): their code and values,
 * the words as one text, and in pieces, each amount its own, which the browser draws as an
 * amount; an amount is sent as its digits, never a float.
 * @typedef {Object} SaidOut
 * @property {string} text
 * @property {string} code
 * @property {Object<string, unknown>} values
 * @property {Array<unknown>} parts
 */

/**
 * @typedef {Object} Sale
 * @property {string} soldOn
 * @property {import('../kit/dec.js').Dec} proceeds
 * @property {import('../kit/dec.js').Dec} fees
 * @property {import('../kit/dec.js').Dec} gain
 * @property {boolean} collectible
 * @property {boolean} deductible
 */

/**
 * @typedef {Object} SaveIn
 * @property {Array<Op>} ops
 * @property {Array<Confirmation_Input>} [confirmation]
 */

/**
 * @typedef {Object} SaveOut
 * @property {Array<Saved>} saved
 */

/**
 * A record the save touched: its new version and the record as read, or what went.
 * @typedef {Object} Saved
 * @property {string} entity
 * @property {string} id
 * @property {(number | null)} [version]
 * @property {(Object<string, unknown> | null)} [record]
 * @property {(Gone | null)} [deleted]
 */

/**
 * @typedef {Object} SavedPlan
 * @property {string} id
 * @property {string} name
 * @property {PlanView} inputs
 * @property {boolean} following
 * @property {(string | null)} followingSince
 * @property {string} createdAt
 * @property {number} version
 * @property {(string | SaidOut)} headline
 */

/**
 * @typedef {Object} ScheduleDOut
 * @property {Array<BoxTotal>} boxes
 * @property {import('../kit/dec.js').Dec} shortTerm
 * @property {import('../kit/dec.js').Dec} longTerm
 * @property {import('../kit/dec.js').Dec} collectibles
 * @property {import('../kit/dec.js').Dec} carryoverShort
 * @property {import('../kit/dec.js').Dec} carryoverLong
 * @property {import('../kit/dec.js').Dec} net
 */

/**
 * The SMTP password as Courier holds it (S19.6.2): the host it is bound to, whether its box
 * still waits for Courier, when and by whom it was set, and Courier's refusal of the last box.
 * Never its value.
 * @typedef {Object} SealedFor
 * @property {string} host
 * @property {boolean} waiting
 * @property {string} sealedAt
 * @property {(string | null)} setAt
 * @property {(string | null)} setBy
 * @property {(string | null)} problem
 */

/**
 * @typedef {Object} Securable
 * @property {string} id
 * @property {string} name
 * @property {string} accountId
 * @property {string} accountName
 */

/**
 * @typedef {Object} SecuredLoan
 * @property {string} accountId
 * @property {string} name
 * @property {import('../kit/dec.js').Dec} owed
 */

/**
 * @typedef {Object} Series
 * @property {Array<moolakata__ui__accounts__Point>} points
 * @property {string} asOf
 */

/**
 * @typedef {Object} SeriesPoint
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} value
 * @property {import('../kit/dec.js').Dec} contributions
 * @property {(import('../kit/dec.js').Dec | null)} benchmark
 */

/**
 * @typedef {Object} ServicerCheck
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} servicer
 * @property {import('../kit/dec.js').Dec} computed
 * @property {import('../kit/dec.js').Dec} difference
 */

/**
 * @typedef {Object} SessionInfo
 * @property {Me} user
 * @property {moolakata__ui__session__Household} household
 * @property {string} version
 * @property {boolean} dev
 * @property {string} serverName
 */

/**
 * One of a user's assumption sets (S6.3.2): no id for the one they started with, until
 * their first save makes it.
 * @typedef {Object} SetView
 * @property {string} name
 * @property {boolean} isDefault
 * @property {Object<string, unknown>} figures
 * @property {(string | null)} [id]
 * @property {number} [version]
 * @property {Array<string>} [usedBy]
 */

/**
 * A setting as a section's draft saves it (S16): its key, and a value its definition
 * checks; a password's value is written and never read back, null removing it.
 * @typedef {Object} SettingRecord
 * @property {string} key
 * @property {unknown} [value]
 */

/**
 * A saved setting's record: its id and version (S13.8.6).
 * @typedef {Object} SettingRef
 * @property {string} id
 * @property {number} version
 */

/**
 * @typedef {Object} SettingsView
 * @property {Object<string, unknown>} values
 * @property {Object<string, Array<string>>} sections
 * @property {string} serverZone
 * @property {Object<string, SettingRef>} records
 */

/**
 * @typedef {Object} Settle
 * @property {string} how
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} [contracts]
 */

/**
 * @typedef {Object} Share
 * @property {string} label
 * @property {import('../kit/dec.js').Dec} amount
 */

/**
 * Who Share these accounts too shares accounts with: a group, or a person (S5.1.2).
 * @typedef {Object} ShareToo
 * @property {(string | null)} [groupId]
 * @property {(string | null)} [userId]
 * @property {Array<string>} accountIds
 */

/**
 * @typedef {Object} ShareView
 * @property {string} kind
 * @property {string} itemId
 * @property {string} itemName
 * @property {Array<UserGrant>} users
 * @property {Array<GroupGrant>} groups
 * @property {Array<LinkedPeople>} links
 * @property {Object<string, Array<string>>} hidden
 * @property {Array<ShareToo>} shareToo
 * @property {Array<AccountName>} accounts
 */

/**
 * @typedef {Object} SignIn
 * @property {string} login
 * @property {string} password
 */

/**
 * A sign-up's link, with another username when the one asked for was taken.
 * @typedef {Object} SignupConfirmation
 * @property {string} token
 * @property {(string | null)} [username]
 */

/**
 * @typedef {Object} SignupConfirmed
 * @property {string} displayName
 * @property {string} household
 */

/**
 * @typedef {Object} SignupForm
 * @property {string} displayName
 * @property {string} username
 * @property {string} email
 * @property {string} password
 * @property {(string | null)} [sex]
 */

/**
 * Whether the sign-in screen offers Sign up, and to which email domains.
 * @typedef {Object} SignupOpen
 * @property {boolean} open
 * @property {Array<string>} domains
 */

/**
 * @typedef {Object} SignupRow
 * @property {string} id
 * @property {string} displayName
 * @property {string} username
 * @property {string} email
 * @property {(string | null)} confirmedAt
 */

/**
 * @typedef {Object} Size
 * @property {number} files
 * @property {number} bytes
 */

/**
 * A source's key, sealed for Courier (S19.6.2): the host it is for, whether its box waits
 * for Courier, when and by whom it was sealed and set, and Courier's refusal of the last box,
 * by its code. Never its value.
 * @typedef {Object} SourceKey
 * @property {string} host
 * @property {boolean} waiting
 * @property {string} sealedAt
 * @property {string} sealedBy
 * @property {(string | null)} setAt
 * @property {(string | null)} setBy
 * @property {(string | null)} problem
 */

/**
 * @typedef {Object} SourceKind
 * @property {string} name
 * @property {string} label
 * @property {Array<string>} classes
 * @property {boolean} needsKey
 * @property {(string | null)} keyUrl
 * @property {(string | null)} keyHost
 * @property {(string | null)} keySetting
 * @property {string} terms
 * @property {(string | null)} termsChecked
 * @property {boolean} fetches
 * @property {Array<string>} hosts
 */

/**
 * A price source as a draft saves it (S4.2): added by name; on or off, and its place for
 * each class it serves. Its key is not here: it is sealed in the browser for Courier and sent
 * on its own (S19.6.2).
 * @typedef {Object} SourceRecord
 * @property {string} name
 * @property {boolean} [enabled]
 * @property {Object<string, number>} [preference]
 */

/**
 * @typedef {Object} SourceRow
 * @property {string} name
 * @property {string} label
 * @property {Array<string>} classes
 * @property {boolean} needsKey
 * @property {(string | null)} keyUrl
 * @property {(string | null)} keyHost
 * @property {(string | null)} keySetting
 * @property {string} terms
 * @property {(string | null)} termsChecked
 * @property {boolean} fetches
 * @property {Array<string>} hosts
 * @property {string} id
 * @property {boolean} enabled
 * @property {Object<string, number>} preference
 * @property {(SourceKey | null)} key
 * @property {(string | null)} lastRunAt
 * @property {(string | null)} lastOkAt
 * @property {(string | null)} lastError
 * @property {number} version
 */

/**
 * @typedef {Object} SourcesView
 * @property {Array<SourceKind>} available
 * @property {Array<SourceRow>} sources
 * @property {Array<UnknownSymbol>} unknown
 * @property {number} unknownElsewhere
 * @property {string} refreshTime
 * @property {string} refreshZone
 * @property {string} courier
 */

/**
 * @typedef {Object} SpendingOut
 * @property {number} year
 * @property {Array<PlanSpend>} byPlan
 * @property {Array<PersonSpend>} byPerson
 * @property {Array<Amount>} byOccasion
 * @property {Array<Amount>} byYear
 * @property {Array<Flag>} flagged
 */

/**
 * A part of a transaction's amount with its own category (S2.6), as a draft saves it.
 * @typedef {Object} SplitRecord
 * @property {string} transactionId
 * @property {(string | null)} [categoryId]
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} [memo]
 * @property {(import('../kit/dec.js').Dec | null)} [reimbursable]
 * @property {(string | null)} [owedBy]
 * @property {(boolean | null)} [deductible]
 */

/**
 * Who the user is married to today, when they are a user here (S10.10.4.3).
 * @typedef {Object} Spouse
 * @property {string} id
 * @property {string} displayName
 * @property {(number | null)} birthYear
 */

/**
 * @typedef {Object} StatementIn
 * @property {string} periodStart
 * @property {string} periodEnd
 * @property {import('../kit/dec.js').Dec} opening
 * @property {import('../kit/dec.js').Dec} closing
 * @property {Array<StatementRowIn>} rows
 * @property {boolean} [acceptDifference]
 * @property {(number | null)} [part]
 * @property {(string | null)} [accountId]
 * @property {boolean} [leftOut]
 * @property {Array<string>} [remember]
 * @property {Array<string>} [forget]
 */

/**
 * @typedef {Object} StatementRowIn
 * @property {string} date
 * @property {string} description
 * @property {import('../kit/dec.js').Dec} amount
 * @property {boolean} [include]
 * @property {(number | null)} [line]
 */

/**
 * @typedef {Object} StorageOut
 * @property {number} databaseBytes
 * @property {number} documentsBytes
 * @property {Size} expired
 * @property {Size} later
 * @property {Size} forever
 * @property {number} pruned
 * @property {Array<YearSizes>} byYear
 * @property {Array<CategorySize>} expiredBy
 * @property {(number | null)} keepStatementsYears
 * @property {Size} orphans
 * @property {Size} deleted
 */

/**
 * @typedef {Object} StrategiesView
 * @property {Array<StrategyOut>} strategies
 * @property {Array<ProposalOut>} proposals
 */

/**
 * @typedef {Object} StrategyOut
 * @property {string} id
 * @property {string} accountId
 * @property {string} accountName
 * @property {string} name
 * @property {string} shape
 * @property {string} underlying
 * @property {string} openedOn
 * @property {(string | null)} closedOn
 * @property {Array<LegOut>} legs
 * @property {import('../kit/dec.js').Dec} credit
 * @property {(import('../kit/dec.js').Dec | null)} unrealized
 * @property {import('../kit/dec.js').Dec} realized
 * @property {(import('../kit/dec.js').Dec | null)} pl
 * @property {(import('../kit/dec.js').Dec | null)} maxProfit
 * @property {(import('../kit/dec.js').Dec | null)} maxLoss
 * @property {Array<import('../kit/dec.js').Dec>} breakevens
 * @property {boolean} expiryKnown
 * @property {boolean} priced
 * @property {(import('../kit/dec.js').Dec | null)} capitalAtRiskNow
 * @property {(import('../kit/dec.js').Dec | null)} capitalAtRiskAtOpen
 * @property {(import('../kit/dec.js').Dec | null)} returnPct
 * @property {boolean} cashSecured
 * @property {(import('../kit/dec.js').Dec | null)} marginRequirement
 * @property {Access} access
 * @property {number} version
 */

/**
 * A strategy as a draft saves it (S3.5): grouped from legs held in its account, by hand or
 * as proposed, or a proposal turned down (`dismissed`, kept so it isn't proposed again); then
 * its name, cash-secured tick and margin. Undone by deleting it, its legs standing on their
 * own again.
 * @typedef {Object} StrategyRecord
 * @property {string} accountId
 * @property {Array<LegIn>} [legs]
 * @property {boolean} [dismissed]
 * @property {(string | null)} [name]
 * @property {boolean} [cashSecured]
 * @property {(import('../kit/dec.js').Dec | null)} [marginRequirement]
 */

/**
 * @typedef {Object} StudentOut
 * @property {string} name
 * @property {boolean} received1098T
 * @property {import('../kit/dec.js').Dec} withdrawals529
 */

/**
 * A field read from the receipt, with how sure the reader was (0–100).
 * @typedef {Object} Suggested
 * @property {string} value
 * @property {number} confidence
 */

/**
 * @typedef {Object} Suggestion
 * @property {string} transactionId
 * @property {string} accountName
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} payee
 */

/**
 * @typedef {Object} Summary
 * @property {import('../kit/dec.js').Dec} unrealized
 * @property {Array<Expiring>} expiringSoon
 * @property {import('../kit/dec.js').Dec} realizedThisYear
 * @property {import('../kit/dec.js').Dec} realizedShort
 * @property {import('../kit/dec.js').Dec} realizedLong
 */

/**
 * @typedef {Object} Suspects
 * @property {Array<Array<string>>} duplicates
 * @property {Array<string>} changed
 * @property {Array<Array<string>>} gaps
 * @property {(string | null)} firstParting
 */

/**
 * @typedef {Object} SyncOut
 * @property {number} recorded
 * @property {number} afterClosing
 * @property {WalletView} wallet
 */

/**
 * @typedef {Object} SyncedAccount
 * @property {string} id
 * @property {string} name
 * @property {(string | null)} syncAccount
 */

/**
 * A tag as a draft saves it: its name, lower case; whether it is public, chosen as it is
 * made; and its color, a key of the palette, the one chosen or else the next in turn when it
 * is made (S2.6.1.5.1), changed after.
 * @typedef {Object} TagRecord
 * @property {string} name
 * @property {boolean} [public]
 * @property {(string | null)} [color]
 */

/**
 * A grant as the share dialog's draft saves it (S10.4): an item shared with one user or
 * one group, at Read or Write; with a linked server's person, at Read, with Include receipts
 * their images and text cross too (S11.5.1). It stays with its item and its grantee. Each
 * shareable kind saves its own (`AccountShareRecord`, …), its item a `targetId` of that kind.
 * @typedef {Object} TaxBookShareRecord
 * @property {string} targetId
 * @property {(string | null)} [userId]
 * @property {(string | null)} [groupId]
 * @property {("read" | "write")} allow
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 */

/**
 * A tax document of a book (S8.16), received or filed, with its file.
 * @typedef {Object} TaxDocumentRecord
 * @property {string} [direction]
 * @property {string} form
 * @property {(string | null)} [issuer]
 * @property {(string | null)} [accountId]
 * @property {(string | null)} [filingId]
 * @property {(string | null)} [documentId]
 * @property {(string | null)} [notes]
 * @property {string} bookId
 */

/**
 * @typedef {Object} TaxRow
 * @property {string} key
 * @property {string} label
 * @property {string} kind
 * @property {string} group
 * @property {string} source
 * @property {unknown} value
 * @property {unknown} shipped
 * @property {boolean} corrected
 * @property {(string | null)} [figureId]
 * @property {number} [version]
 */

/**
 * @typedef {Object} TaxTables
 * @property {number} year
 * @property {Array<number>} years
 * @property {Array<TaxRow>} rows
 */

/**
 * @typedef {Object} TermsOut
 * @property {import('../kit/dec.js').Dec} principal
 * @property {string} startDate
 * @property {number} termMonths
 * @property {import('../kit/dec.js').Dec} rate
 * @property {string} method
 * @property {(import('../kit/dec.js').Dec | null)} payment
 * @property {(import('../kit/dec.js').Dec | null)} escrowTax
 * @property {(import('../kit/dec.js').Dec | null)} escrowInsurance
 * @property {(import('../kit/dec.js').Dec | null)} pmi
 * @property {(number | null)} drawMonths
 * @property {Array<ResetView>} resets
 * @property {Array<RecastView>} recasts
 * @property {(import('../kit/dec.js').Dec | null)} originalValue
 * @property {(import('../kit/dec.js').Dec | null)} points
 * @property {(string | null)} pointsPaidOn
 * @property {(string | null)} pointsPurpose
 * @property {(string | null)} securedById
 * @property {string} budgetCounting
 * @property {(string | null)} budgetCategoryId
 * @property {(string | null)} interestCategoryId
 * @property {(string | null)} escrowCategoryId
 * @property {(string | null)} pmiCategoryId
 * @property {(string | null)} feesCategoryId
 * @property {(string | null)} principalCategoryId
 * @property {(string | null)} paymentsMode
 * @property {import('../kit/dec.js').Dec} computedPayment
 * @property {string} id
 * @property {number} version
 */

/**
 * @typedef {Object} TestEmail
 * @property {string} to
 */

/**
 * A time zone in effect from a date, as Profile's save makes it (S14.9.2): today's date
 * for a move, an earlier one for a correction. Made, never changed: another replaces it.
 * @typedef {Object} TimeZoneRecord
 * @property {string} timeZone
 * @property {(string | null)} [since]
 */

/**
 * @typedef {Object} ToMoveOut
 * @property {string} accountName
 * @property {import('../kit/dec.js').Dec} toMove
 * @property {(string | null)} [fromName]
 */

/**
 * @typedef {Object} Token
 * @property {string} token
 */

/**
 * @typedef {Object} TokenItem
 * @property {string} kind
 * @property {string} id
 */

/**
 * @typedef {Object} TokenItemOut
 * @property {string} kind
 * @property {string} id
 * @property {string} name
 */

/**
 * @typedef {Object} TokenOut
 * @property {string} id
 * @property {string} name
 * @property {string} scope
 * @property {Array<TokenItemOut>} items
 * @property {string} createdAt
 * @property {string} expiresAt
 * @property {(string | null)} lastUsedAt
 * @property {boolean} expired
 * @property {number} version
 */

/**
 * @typedef {Object} TokenPassword
 * @property {string} token
 * @property {string} password
 */

/**
 * A token as a draft makes it (S10.9): made once, its secret in the save's answer alone;
 * never changed; revoked by deleting it.
 * @typedef {Object} TokenRecord
 * @property {string} name
 * @property {string} [scope]
 * @property {Array<TokenItem>} [items]
 * @property {number} [days]
 */

/**
 * A buy or a sell of a holding, marked on its chart (S5.2.3.3).
 * @typedef {Object} TradeMark
 * @property {string} transactionId
 * @property {string} date
 * @property {("buy" | "sell")} side
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(import('../kit/dec.js').Dec | null)} price
 * @property {string} accountId
 * @property {string} account
 */

/**
 * @typedef {Object} TransferAnswer
 * @property {boolean} confirm
 */

/**
 * A transfer in from the budget's accounts this month: the reserves' unless kept.
 * @typedef {Object} TransferIn
 * @property {(string | null)} transactionId
 * @property {(string | null)} date
 * @property {(string | null)} payee
 * @property {import('../kit/dec.js').Dec} amount
 * @property {boolean} kept
 */

/**
 * One lot shares moved in arrive as (S2.2): when it was bought, and its basis.
 * @typedef {Object} TransferLot
 * @property {string} acquiredOn
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {(import('../kit/dec.js').Dec | null)} [costBasis]
 */

/**
 * @typedef {Object} TransferPair
 * @property {string} id
 * @property {string} fromAccount
 * @property {string} toAccount
 * @property {string} fromDate
 * @property {string} toDate
 * @property {number} sats
 * @property {string} symbol
 * @property {import('../kit/dec.js').Dec} quantity
 * @property {number} version
 */

/**
 * @typedef {Object} TrendPoint
 * @property {string} month
 * @property {import('../kit/dec.js').Dec} planned
 * @property {import('../kit/dec.js').Dec} actual
 */

/**
 * @typedef {Object} TrustCertificate
 * @property {string} sha256
 */

/**
 * @typedef {Object} TwoStep
 * @property {boolean} on
 * @property {(string | null)} since
 * @property {number} recoveryCodesLeft
 */

/**
 * @typedef {Object} TwoStepCode
 * @property {string} token
 * @property {string} code
 */

/**
 * @typedef {Object} TwoStepConfirm
 * @property {string} code
 */

/**
 * The password was right and two-step sign-in is on: the code comes next (S10.1.6).
 * @typedef {Object} TwoStepNeeded
 * @property {string} twoStepToken
 */

/**
 * What an authenticator app needs: the QR code, or the key typed by hand.
 * @typedef {Object} TwoStepSetup
 * @property {string} secret
 * @property {string} uri
 * @property {string} qrImage
 */

/**
 * The sales the TXF file leaves out, by why, to be entered from the CSV (S8.2).
 * @typedef {Object} TxfLeftOut
 * @property {number} digital
 * @property {number} collectible
 * @property {number} noLot
 * @property {number} noBasis
 * @property {number} personalUse
 */

/**
 * @typedef {Object} TxnOut
 * @property {string} id
 * @property {string} accountId
 * @property {string} accountName
 * @property {string} date
 * @property {string} kind
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} payee
 * @property {(string | null)} payeeRaw
 * @property {(string | null)} memo
 * @property {(string | null)} categoryId
 * @property {(string | null)} instrumentId
 * @property {(string | null)} symbol
 * @property {(import('../kit/dec.js').Dec | null)} quantity
 * @property {(import('../kit/dec.js').Dec | null)} price
 * @property {(import('../kit/dec.js').Dec | null)} fees
 * @property {(string | null)} dividendType
 * @property {(number | null)} contributionYear
 * @property {(string | null)} contributionSource
 * @property {(string | null)} transferId
 * @property {(string | null)} transferAccountName
 * @property {boolean} [transferPaired]
 * @property {boolean} imported
 * @property {boolean} cleared
 * @property {boolean} reconciled
 * @property {(import('../kit/dec.js').Dec | null)} amountWas
 * @property {(string | null)} offChainAt
 * @property {(import('../kit/dec.js').Dec | null)} reimbursable
 * @property {(string | null)} owedBy
 * @property {(boolean | null)} [deductible]
 * @property {import('../kit/dec.js').Dec} paidBack
 * @property {(import('../kit/dec.js').Dec | null)} [costBasis]
 * @property {(Array<TransferLot> | null)} [transferLots]
 * @property {(Array<string> | null)} [leftOutOf]
 * @property {Array<moolakata__ui__transactions__SplitOut>} splits
 * @property {Array<PickOut>} [picks]
 * @property {Array<string>} tags
 * @property {Array<string>} tagIds
 * @property {number} documents
 * @property {Access} access
 * @property {(string | null)} [figuresFixed]
 * @property {(string | null)} [reinvestmentId]
 * @property {number} version
 */

/**
 * A transaction as a draft saves it: its splits are records of their own (`Split`), so
 * each keeps its id, and with it what pays it back (S2.9). `symbol` names a new trade's
 * instrument; `leftOutOf` lists the budgets it is left out of (S7.3.5).
 * @typedef {Object} TxnRecord
 * @property {string} accountId
 * @property {string} date
 * @property {string} [kind]
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} [payee]
 * @property {(string | null)} [memo]
 * @property {(string | null)} [categoryId]
 * @property {(string | null)} [symbol]
 * @property {(string | null)} [instrumentId]
 * @property {(import('../kit/dec.js').Dec | null)} [quantity]
 * @property {(import('../kit/dec.js').Dec | null)} [price]
 * @property {(import('../kit/dec.js').Dec | null)} [fees]
 * @property {(string | null)} [dividendType]
 * @property {(number | null)} [contributionYear]
 * @property {(string | null)} [contributionSource]
 * @property {(import('../kit/dec.js').Dec | null)} [costBasis]
 * @property {(Array<TransferLot> | null)} [transferLots]
 * @property {(import('../kit/dec.js').Dec | null)} [reimbursable]
 * @property {(string | null)} [owedBy]
 * @property {(boolean | null)} [deductible]
 * @property {boolean} [cleared]
 * @property {Array<string>} [tagIds]
 * @property {Array<string>} [leftOutOf]
 * @property {(import('../kit/dec.js').Dec | null)} [splitRatio]
 * @property {(string | null)} [right]
 * @property {(import('../kit/dec.js').Dec | null)} [strike]
 * @property {(string | null)} [expiry]
 * @property {(number | null)} [multiplier]
 * @property {(string | null)} [transferWithId]
 */

/**
 * A list of transactions as read (S12.20.10): its filters, as the list took them, the
 * cursor its first block gave, and the rows unticked since the header's box ticked them
 * all.
 * @typedef {Object} TxnResult
 * @property {Array<string>} [account]
 * @property {(string | null)} [payee]
 * @property {(string | null)} [filter]
 * @property {string} cursorToken
 * @property {Array<string>} [unticked]
 */

/**
 * A price from a statement, or typed, with its date (S4.3), as its dialog's draft saves
 * it: its typer's alone, valuing their own accounts and never another user's (S4.10), one a
 * day.
 * @typedef {Object} TypedPriceRecord
 * @property {string} instrumentId
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} close
 */

/**
 * A held instrument no enabled source knew at the last refresh (S4.2.2).
 * @typedef {Object} UnknownSymbol
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {string} instrumentClass
 * @property {string} missedAt
 */

/**
 * @typedef {Object} Unlock
 * @property {string} words
 */

/**
 * @typedef {Object} Unplanned
 * @property {string} categoryId
 * @property {string} label
 * @property {import('../kit/dec.js').Dec} spent
 */

/**
 * A recurring transaction's next date (S7.5), on the Dashboard's Upcoming card.
 * @typedef {Object} Upcoming
 * @property {string} payee
 * @property {string} date
 * @property {string} every
 * @property {import('../kit/dec.js').Dec} amount
 */

/**
 * @typedef {Object} UpcomingOut
 * @property {string} planId
 * @property {string} title
 * @property {string} occasion
 * @property {string} date
 * @property {number} days
 * @property {(number | null)} turns
 * @property {boolean} inLead
 * @property {(import('../kit/dec.js').Dec | null)} budget
 * @property {import('../kit/dec.js').Dec} planned
 * @property {string} missing
 * @property {Array<ReceiverDue>} receivers
 * @property {Array<GiftOut>} gifts
 */

/**
 * @typedef {Object} UseChild
 * @property {string} id
 * @property {string} name
 */

/**
 * @typedef {Object} UseInBudget
 * @property {string} budgetId
 * @property {string} budgetName
 * @property {string} month
 */

/**
 * @typedef {Object} UseLoan
 * @property {string} accountId
 * @property {string} name
 */

/**
 * @typedef {Object} UseRule
 * @property {string} id
 * @property {string} payeeMatch
 * @property {number} position
 */

/**
 * @typedef {Object} UserGrant
 * @property {string} id
 * @property {string} displayName
 * @property {(string | null)} avatar
 * @property {("none" | "read" | "write")} allow
 * @property {Array<Via>} via
 * @property {(string | null)} [shareId]
 * @property {number} [version]
 * @property {boolean} [includeReceipts]
 * @property {boolean} [includeDocuments]
 */

/**
 * A user as a draft saves them: an admin's (S10.1), invited when made, their email
 * changed only while the invitation is pending; and the user's own Profile (S12.2.16),
 * theirs alone, their sex and birthday their person's (S10.10.1).
 * @typedef {Object} UserRecord
 * @property {string} displayName
 * @property {string} username
 * @property {(string | null)} [email]
 * @property {(string | null)} [sex]
 * @property {boolean} [active]
 * @property {Array<string>} [groupIds]
 * @property {(string | null)} [avatar]
 * @property {(number | null)} [birthMonth]
 * @property {(number | null)} [birthDay]
 * @property {(number | null)} [birthYear]
 * @property {string} [alertEmails]
 * @property {string} [bitcoinUnit]
 * @property {Array<string>} [shownProjectionIds]
 * @property {(string | null)} [activeBudgetId]
 */

/**
 * @typedef {Object} UserRow
 * @property {string} id
 * @property {string} username
 * @property {string} displayName
 * @property {(string | null)} email
 * @property {(string | null)} avatar
 * @property {boolean} active
 * @property {boolean} admin
 * @property {boolean} invited
 * @property {boolean} invitationLive
 * @property {boolean} twoStep
 * @property {Array<string>} groupIds
 * @property {(string | null)} lastSignInAt
 * @property {(string | null)} reactivationAskedAt
 * @property {string} createdAt
 * @property {number} version
 */

/**
 * What names a category that the reader can see, by kind, and how many uses they can't;
 * for one deleted (or merged away) since, `gone` and nothing more.
 * @typedef {Object} UsesOut
 * @property {boolean} [gone]
 * @property {number} seen
 * @property {number} unseen
 * @property {number} transactions
 * @property {Array<UseRule>} rules
 * @property {Array<UseInBudget>} planLines
 * @property {Array<UseInBudget>} moves
 * @property {Array<UseLoan>} loans
 * @property {Array<UseChild>} categories
 */

/**
 * @typedef {Object} ValuationOut
 * @property {string} id
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} value
 * @property {string} source
 * @property {(string | null)} note
 * @property {number} version
 */

/**
 * @typedef {Object} ValuationRecord
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} value
 * @property {string} [source]
 * @property {(string | null)} [note]
 * @property {string} itemId
 */

/**
 * @typedef {Object} ValueCheckRow
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} reported
 * @property {import('../kit/dec.js').Dec} computed
 * @property {import('../kit/dec.js').Dec} difference
 * @property {boolean} ok
 */

/**
 * @typedef {Object} Verified
 * @property {string} fingerprint
 * @property {string} at
 */

/**
 * @typedef {Object} Via
 * @property {string} groupId
 * @property {string} groupName
 * @property {("read" | "write")} allow
 */

/**
 * A book the user is named in as a filer and hasn't accepted (S8.14.1): its year and
 * filers, to accept, and nothing more. They read no row of it, so it carries no access.
 * @typedef {Object} WaitingBook
 * @property {string} id
 * @property {number} year
 * @property {Array<Filer>} filers
 * @property {string} label
 */

/**
 * @typedef {Object} WalletAddressOut
 * @property {string} address
 * @property {string} keyId
 * @property {(number | null)} chain
 * @property {(number | null)} index
 * @property {boolean} used
 * @property {number} txCount
 * @property {number} balanceSats
 * @property {(string | null)} checkedAt
 */

/**
 * @typedef {Object} WalletKeyOut
 * @property {string} id
 * @property {string} kind
 * @property {string} value
 * @property {string} script
 * @property {(number | null)} threshold
 * @property {(number | null)} keyCount
 * @property {number} gapLimit
 * @property {number} addresses
 * @property {number} used
 */

/**
 * @typedef {Object} WalletView
 * @property {Array<WalletKeyOut>} keys
 * @property {Array<WalletAddressOut>} addresses
 * @property {number} watched
 * @property {number} used
 * @property {number} balanceSats
 * @property {(string | null)} checkedAt
 * @property {boolean} waitsForCourier
 * @property {number} version
 */

/**
 * @typedef {Object} WashOut
 * @property {string} sold
 * @property {string} symbol
 * @property {string} account
 * @property {import('../kit/dec.js').Dec} loss
 * @property {import('../kit/dec.js').Dec} disallowed
 * @property {string} replacedOn
 * @property {string} replacementAccount
 * @property {import('../kit/dec.js').Dec} replacementQty
 * @property {(import('../kit/dec.js').Dec | null)} adjustedBasis
 * @property {boolean} review
 * @property {Array<string>} rules
 */

/**
 * An entry as the Watchlist's Add makes it: a symbol, and whether it names a coin (a coin
 * and a listed share may share a ticker, S2.1).
 * @typedef {Object} WatchRecord
 * @property {string} symbol
 * @property {boolean} [coin]
 */

/**
 * @typedef {Object} WatchedOut
 * @property {string} id
 * @property {number} version
 * @property {string} instrumentId
 * @property {string} symbol
 * @property {(string | null)} name
 * @property {string} instrumentClass
 * @property {(("quote" | "close") | null)} priceKind
 * @property {(import('../kit/dec.js').Dec | null)} price
 * @property {(string | null)} quotedAt
 * @property {(number | null)} delayMinutes
 * @property {(string | null)} closeDate
 * @property {(string | null)} source
 * @property {boolean} stale
 * @property {(import('../kit/dec.js').Dec | null)} dayChange
 * @property {(import('../kit/dec.js').Dec | null)} yearChange
 * @property {Array<import('../kit/dec.js').Dec>} spark
 * @property {boolean} unknownSymbol
 */

/**
 * @typedef {Object} WatchlistView
 * @property {Array<WatchedOut>} items
 * @property {number} quoteMinutes
 * @property {boolean} quoting
 */

/**
 * @typedef {Object} WhereView
 * @property {string} month
 * @property {boolean} sayToMove
 * @property {Array<HeldInOut>} heldIn
 * @property {Array<CardOut>} cards
 */

/**
 * @typedef {Object} WithdrawalYearOut
 * @property {number} year
 * @property {import('../kit/dec.js').Dec} distributions
 * @property {import('../kit/dec.js').Dec} expenses
 * @property {import('../kit/dec.js').Dec} rolledOver
 * @property {import('../kit/dec.js').Dec} notCovered
 */

/**
 * @typedef {Object} WithdrawalsView
 * @property {Array<WithdrawalYearOut>} years
 * @property {Array<ExpenseOut>} expenses
 * @property {Array<Array<unknown>>} kinds
 */

/**
 * @typedef {Object} Words
 * @property {Array<string>} words
 */

/**
 * @typedef {Object} YearPct
 * @property {number} year
 * @property {(import('../kit/dec.js').Dec | null)} percent
 */

/**
 * @typedef {Object} YearSizes
 * @property {number} year
 * @property {Array<CategorySize>} categories
 */

/**
 * @typedef {Object} Zones
 * @property {string} server
 * @property {Array<string>} zones
 */

/**
 * @typedef {Object} moolakata__ui__accounts__Point
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} value
 */

/**
 * The lines in force in a month, each as stored; a line of 0 is none.
 * @typedef {Object} moolakata__ui__budgets__PlanOut
 * @property {string} month
 * @property {Array<LineOut>} lines
 */

/**
 * A transaction it supports, the account it is kept on (a statement), or what else it is
 * kept with: a person, an item, a qualified expense, a gift, a donation, a tax document. `id`
 * and `version` are the link's own (`DocumentLink`); a tax document's file has none.
 * @typedef {Object} moolakata__ui__documents__LinkOut
 * @property {(string | null)} id
 * @property {(number | null)} version
 * @property {string} kind
 * @property {string} itemId
 * @property {(string | null)} transactionId
 * @property {(string | null)} accountId
 * @property {(string | null)} accountName
 * @property {(string | null)} date
 * @property {(import('../kit/dec.js').Dec | null)} amount
 * @property {(string | null)} payee
 * @property {string} label
 * @property {boolean} [statement]
 * @property {(Access | null)} [access]
 */

/**
 * @typedef {Object} moolakata__ui__education__ContributionOut
 * @property {(string | null)} [id]
 * @property {string} transactionId
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} amount
 * @property {string} contributor
 * @property {string} name
 * @property {(string | null)} relationship
 * @property {boolean} fiveYear
 * @property {number} [version]
 */

/**
 * @typedef {Object} moolakata__ui__education__PlanOut
 * @property {(string | null)} planState
 * @property {(string | null)} planName
 * @property {(BeneficiaryOut | null)} beneficiary
 * @property {(string | null)} openedOn
 * @property {(import('../kit/dec.js').Dec | null)} stateDeduction
 * @property {import('../kit/dec.js').Dec} contributedThisYear
 * @property {RolloverOut} rollover
 * @property {Access} access
 * @property {(string | null)} [id]
 * @property {(string | null)} [beneficiaryId]
 * @property {number} [version]
 */

/**
 * @typedef {Object} moolakata__ui__gifts__RemoteUser
 * @property {string} id
 * @property {string} name
 * @property {string} server
 */

/**
 * @typedef {Object} moolakata__ui__giving__PlanOut
 * @property {string} id
 * @property {number} year
 * @property {string} targetKind
 * @property {(import('../kit/dec.js').Dec | null)} percent
 * @property {(import('../kit/dec.js').Dec | null)} amount
 * @property {string} incomeBasis
 * @property {(import('../kit/dec.js').Dec | null)} income
 * @property {string} dafCounted
 * @property {Access} access
 * @property {string} ownerId
 * @property {string} ownerName
 * @property {number} version
 */

/**
 * @typedef {Object} moolakata__ui__linked__Household
 * @property {string} linkId
 * @property {string} color
 * @property {(string | null)} [colorId]
 * @property {number} [colorVersion]
 * @property {(string | null)} serverName
 * @property {(string | null)} name
 * @property {(Object<string, unknown> | null)} avatar
 * @property {number} items
 * @property {(string | null)} syncedAt
 * @property {boolean} locked
 */

/**
 * The link's copy (S11.7): its access key, size, and whether it is unlocked.
 * @typedef {Object} moolakata__ui__links__CopyOut
 * @property {(string | null)} keyMadeAt
 * @property {(string | null)} keyMadeBy
 * @property {number} sizeBytes
 * @property {number} documents
 * @property {number} [workerBytes]
 * @property {boolean} [workerLarge]
 * @property {number} items
 * @property {number} waiting
 * @property {boolean} unlocked
 * @property {(string | null)} unlockedBy
 * @property {(string | null)} unlockedAt
 * @property {(number | null)} locksInSeconds
 * @property {(string | null)} [release]
 * @property {string} [releaseState]
 * @property {(string | null)} [releaseMissing]
 * @property {(string | null)} [releaseNotice]
 * @property {(DevBuildOut | null)} [devBuild]
 * @property {(string | null)} [inboxFull]
 */

/**
 * @typedef {Object} moolakata__ui__links__JoinIn
 * @property {string} code
 */

/**
 * @typedef {Object} moolakata__ui__links__LinkOut
 * @property {string} id
 * @property {string} state
 * @property {string} role
 * @property {(string | null)} peerName
 * @property {(string | null)} householdName
 * @property {(Object<string, unknown> | null)} householdAvatar
 * @property {(string | null)} address
 * @property {(string | null)} fingerprint
 * @property {(string | null)} peerVersion
 * @property {(ReleaseLine | null)} [release]
 * @property {(number | null)} [peerProtocol]
 * @property {(string | null)} codeExpiresAt
 * @property {(string | null)} lastOkAt
 * @property {(string | SaidOut | null)} lastError
 * @property {(string | null)} failingSince
 * @property {(string | SaidOut | null)} [refusal]
 * @property {(string | null)} [peerRefusal]
 * @property {string} createdAt
 * @property {(string | null)} endedAt
 * @property {(string | null)} pausedUntil
 * @property {(string | null)} [syncFrom]
 * @property {(string | null)} syncThrough
 * @property {(number | null)} syncRecords
 * @property {(number | null)} syncRecordsTotal
 * @property {(number | null)} [syncFileBytes]
 * @property {(number | null)} [syncFileBytesTotal]
 * @property {Array<moolakata__ui__links__RemoteUser>} users
 * @property {(string | null)} [certificate]
 * @property {(string | null)} [certificateOffered]
 * @property {(string | null)} [brokenAt]
 * @property {(moolakata__ui__links__CopyOut | null)} [linkedCopy]
 * @property {Array<Incoming>} [incoming]
 * @property {Array<Incoming>} [outgoing]
 */

/**
 * @typedef {Object} moolakata__ui__links__RemoteUser
 * @property {string} id
 * @property {string} username
 * @property {string} displayName
 * @property {(string | null)} email
 */

/**
 * @typedef {Object} moolakata__ui__loans__Point
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} balance
 */

/**
 * @typedef {Object} moolakata__ui__loans__RowOut
 * @property {string} date
 * @property {import('../kit/dec.js').Dec} payment
 * @property {import('../kit/dec.js').Dec} principal
 * @property {import('../kit/dec.js').Dec} interest
 * @property {import('../kit/dec.js').Dec} escrow
 * @property {import('../kit/dec.js').Dec} pmi
 * @property {import('../kit/dec.js').Dec} balance
 * @property {boolean} past
 * @property {import('../kit/dec.js').Dec} overpayment
 * @property {string} status
 */

/**
 * How the schedule splits a payment (S1.9.3), and the category each part is recorded in;
 * the overpayment is principal beyond the schedule's, part of `principal`.
 * @typedef {Object} moolakata__ui__loans__SplitOut
 * @property {import('../kit/dec.js').Dec} principal
 * @property {import('../kit/dec.js').Dec} interest
 * @property {import('../kit/dec.js').Dec} escrowTax
 * @property {import('../kit/dec.js').Dec} escrowInsurance
 * @property {import('../kit/dec.js').Dec} pmi
 * @property {import('../kit/dec.js').Dec} fees
 * @property {import('../kit/dec.js').Dec} overpayment
 * @property {Object<string, string>} categories
 */

/**
 * @typedef {Object} moolakata__ui__people__JoinIn
 * @property {string} userId
 */

/**
 * The questions a step asks first, answered (S13.8.11.5): each `{recordId, code, answer}`.
 * @typedef {Object} moolakata__ui__projections__Confirm
 * @property {Array<Confirmation_Input>} [confirmation]
 */

/**
 * @typedef {Object} moolakata__ui__session__Household
 * @property {string} name
 * @property {Object<string, unknown>} avatar
 */

/**
 * @typedef {Object} moolakata__ui__settings__CopyOut
 * @property {string} name
 * @property {string} kind
 * @property {string} what
 * @property {string} made
 * @property {number} bytes
 * @property {(string | null)} masterKey
 * @property {string} opens
 */

/**
 * @typedef {Object} moolakata__ui__tags__TagOut
 * @property {string} id
 * @property {string} name
 * @property {number} version
 * @property {boolean} public
 * @property {string} color
 * @property {string} ownerId
 * @property {string} ownerName
 * @property {Access} access
 * @property {number} [uses]
 * @property {number} [transactions]
 * @property {number} [documents]
 */

/**
 * @typedef {Object} moolakata__ui__taxpanels__ContributionOut
 * @property {string} account
 * @property {string} kind
 * @property {string} owner
 * @property {import('../kit/dec.js').Dec} contributed
 * @property {(import('../kit/dec.js').Dec | null)} limit
 * @property {import('../kit/dec.js').Dec} personTotal
 * @property {(string | null)} across
 * @property {boolean} over
 * @property {(string | SaidOut)} note
 * @property {(import('../kit/dec.js').Dec | null)} [rothAllowed]
 * @property {boolean} [rothOver]
 */

/**
 * @typedef {Object} moolakata__ui__taxpanels__RowOut
 * @property {string} description
 * @property {(string | null)} acquired
 * @property {string} sold
 * @property {import('../kit/dec.js').Dec} proceeds
 * @property {(import('../kit/dec.js').Dec | null)} basis
 * @property {string} code
 * @property {import('../kit/dec.js').Dec} adjustment
 * @property {(import('../kit/dec.js').Dec | null)} gain
 * @property {boolean} longTerm
 * @property {string} box
 * @property {string} account
 * @property {boolean} collectible
 * @property {("holding" | "return-of-capital" | "option" | "item")} kind
 * @property {boolean} lotMissing
 * @property {boolean} inherited
 */

/**
 * @typedef {Object} moolakata__ui__taxpanels__TagOut
 * @property {string} tag
 * @property {string} label
 * @property {import('../kit/dec.js').Dec} total
 * @property {number} count
 * @property {number} withDocuments
 */

/**
 * @typedef {Object} moolakata__ui__transactions__SplitOut
 * @property {(string | null)} [categoryId]
 * @property {import('../kit/dec.js').Dec} amount
 * @property {(string | null)} [memo]
 * @property {(import('../kit/dec.js').Dec | null)} [reimbursable]
 * @property {(string | null)} [owedBy]
 * @property {(boolean | null)} [deductible]
 * @property {string} id
 * @property {number} version
 */

/**
 * @typedef {Object} moolakata__ui__welcome__Confirm
 * @property {string} token
 * @property {Object<string, string>} [words]
 */

export {};
