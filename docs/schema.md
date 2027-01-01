# MoolaKata: database schema conventions

These conventions apply to the main database and to every linked copy (requirements S11.9,
S14.1). The tables are declared with SQLAlchemy Core in
`web/server/src/moolakata/store/tables/` (requirements S17.1). The Connector's vault and
Courier's store follow them too, as one system of schemas with the server's (§10).

## 1. Naming

1. **Tables** have a capitalized, singular name: `User`, not `Users`.
2. **Tables for many-to-many relationships** have plural names: `UserGroups`,
   `TaxBookFiler`.
   Their primary key is the pair of foreign keys (`userId`, `groupId`). They have no `id`
   column and no prefix.
3. **Field names** are camelCase and start with a lowercase letter.
   1. Acronyms of 3 or more characters are written as words.
   2. For example, `encodeHtml` or `htmlEncode`, not `encodeHTML` or `HTMLEncode`.
4. **Primary keys** are named `id`. A foreign key to a table ends with `Id`: `userId`.
   1. A primary key is the table's prefix, an underscore, and a Crockford-encoded UUIDv7
      (§2): `User_01k7ab4vstfggspkjt3my8wzr2`.
   2. The alphabet is in ascending byte order, so sorting the strings gives the same order
      as sorting the UUIDs. The first 10 characters (`01k7ab4vst`) are the 48-bit
      millisecond timestamp, since 10 × 5 = 50 bits covers the 48-bit time plus the 2
      padding bits.
5. **Prefixes** are tracked in the table in §3, sorted by prefix in byte order (`A`–`Z` before
   `a`–`z`). Each row gives:
   1. the prefix (slug),
   2. the table's name,
   3. a description of the table.

The same names are used in Python and in the API's JSON. A table's columns, the attributes
of its entity dataclass and the fields the browser receives all have the same spelling, so
there's no layer that translates names. `/mcp` is the one place a name is spelled otherwise:
its tools' names and arguments are snake_case, as MCP tools' are (`account_id`), and its
answers keep the API's camelCase fields.

## 2. Primary keys

- **The prefix** is at most 5 characters, starts with a capital letter, and is unique
  across all tables. With the underscore, it takes up to 6 characters.
- **The UUIDv7** is encoded as one 128-bit number in base 32, most significant digit first,
  in exactly 26 lowercase characters from the alphabet `0123456789abcdefghjkmnpqrstvwxyz`.
  The letters `i`, `l`, `o` and `u` are not used.
  - The first character is always `0`–`7`, because 26 × 5 = 130 bits.
  - The decoder rejects uppercase letters and the letters left out of the alphabet, so each
    ID has exactly one spelling.
- **Column:** `id TEXT PRIMARY KEY`. Each table with an `id` is a `WITHOUT ROWID` table and
  has a `CHECK` constraint on the ID's form:
  ```sql
  CHECK (id GLOB 'User_*' AND length(id) = 31)
  ```
  The length is the prefix's length + 1 + 26.
- **Record fields.** Each table with an `id` also has `version`, an integer that starts at 1
  and goes up with every save of a field it governs (below), `createdAt` and `updatedAt`.
  **One save, one moment**: every stamp one save (`db.tx`) writes, a row's `createdAt`,
  `updatedAt` and `deletedAt`, its Activity entry's time, any time its code reads, is the
  moment the save began. What the version does depends on who writes the table:
  - **Locked** are the tables written only within a person's save: what a person edits
    through a draft (requirements S12.15, S13.8.11), what the server works out with it, and
    what a person's own action writes, such as an access token they make: every table with
    an `id` not named below. The version is the lock: a save names the version it was read at
    (`If-Match`, requirements S13.8.6), and one made against an older version is refused as
    stale.
  - **Counted** are the tables the server writes in the background, outside a person's save
    (a scheduled task, a sync, a worker, a refresh), whatever else writes them too:
    `Account`, `AccountShare`, `Activity`, `Alert`, `AlertState`, `Anchor`, `BudgetShare`,
    `Connection`, `Connector`, `Courier`, `CourierCredential`, `Document`, `DocumentLine`,
    `DocumentLink`, `DocumentShare`, `GivingPlanShare`, `Holding`, `HoldingCheck`,
    `Import`, `ImportLeftOut`, `Instrument`, `Link`, `LinkFile`, `LinkSent`,
    `LinkedItem`, `Lot`, `OneTimeToken`, `OptionContract`, `Person`, `PersonShare`,
    `PortfolioShare`, `Price`, `PriceSource`, `ProjectionShare`, `QueuedEmail`, `Quote`,
    `RecoveryCode`, `Release`, `Secret`, `Session`, `Setting`,
    `SignupRequest`, `TaxBookChange`, `TaxBookShare`, `Transaction`, `TransferMatch`,
    `User`, `WalletAddress`, `WashSale`. The version
    only counts their saves, each one adding 1 in the database, and locks nothing: a write is
    never refused for it.
  - **Each field names the counter that governs it**: `versioned` in its column's `info`, a
    counter column of its own table or none. The counters are the columns named with the
    `version` prefix: `version`, the row's own, which a person's draft is saved against, and any
    other a table keeps for fields its people's drafts don't hold, named for what it counts: a
    document's `versionBackEnd` counts the writes of its reading (its status, text, suggestions
    and scan's total, requirements S9.8.4), and its API returns it, read only, so a screen sees
    a reading come without the draft being made stale. A field that declares nothing is governed
    by `version`; a counter is never itself governed. A field nothing watches declares none
    (`versioned=None`): a user's last daily summary of alerts (requirements S12.11.5), what
    signing in keeps on them (when, the addresses they came from, the last code step, a password
    hash made again, S10.1), the time zone they have now, kept from their time zones' records
    (S14.9.2), a return's gains as filed (S2.8), an instrument's missed prices (S4.2.2). A write
    that sets a field, to the value it had or not, stamps `updatedAt` and adds 1 to each counter
    governing a field it sets, and to no other, so a handler needn't; a counter moves only when
    the write changes a field it governs or the stamp, so a same value set in the moment of the
    last save moves none. A person's save is checked only against the counter governing what it
    writes (S13.8.6), so the server's writes of the other fields never make it stale.
- **Made in the browser.** A record a browser dialog creates (requirements S12.15.3) takes
  an ID the browser makes the same way: the UUIDv7 from its clock and `crypto.getRandomValues`,
  with the table's prefix. The server accepts it only in exactly this form, with the prefix of
  the table it goes in, a time within a day of the server's clock, and not already taken
  (requirements S13.8.11.2); `createdAt` is the server's time. Every other ID is made by the server.
- **System's ID** is the `User` prefix followed by 26 zeros, `User_00000000000000000000000000`:
  it fits the form, and sorts before every other user. Every database has the System user from
  its making (requirements S10.1.10).
- **Who did it.** A column that names who did something (a key to a user ending in `ById`, such
  as `createdById`, `deletedById` and `linkedById`, an Activity entry's `actorId`, and a
  person's `ownerId`) always names a user: System for what the server does on its own, and the
  user a connector or an access token acts for (requirements S10.1.10). One set with its record
  is `NOT NULL`; one of an event (`deletedById`, `confirmedById`, `endedById`, …) is set
  exactly when the event's time is (`deletedAt`, `confirmedAt`, `endedAt`), by a `CHECK`. No
  reader treats one as empty.
- **IDs reveal when a row was created.** File names and anything else visible on disk,
  such as document files, a linked copy's files (requirements S11.9) and a wallet account's
  Bitcoin node wallet (`Account.bitcoinNodeWallet`, S1.6.2.3), use separate random names and never
  an ID.

```
UUIDv7 (hex):   0199d4b2-6f3a-7c21-9b4e-5a1d3c8e7f02
Crockford:      01k7ab4vstfggspkjt3my8wzr2
Transaction ID: Txn_01k7ab4vstfggspkjt3my8wzr2
```

## 3. Prefixes

Each row is a table's: its prefix, its name and what it holds. Tables for many-to-many
relationships have no prefix (§1.2), so they are not listed. The table is sorted by prefix,
and each prefix is unique. The Connector's vault's and Courier's store's tables are listed
here too (§10), each description naming its database, so a prefix is unique across all three
and any id names its table and the database it is in.

| Prefix | Table            | Description                                                                                           |
|--------|------------------|-------------------------------------------------------------------------------------------------------|
| AcCls  | AccessClass      | What a share grants beyond reading: `read` or `write`, as the access views' four permissions.         |
| AcShr  | AccountShare     | A grant of an account to a user or a group, at an access class.                                       |
| Acct   | Account          | One place money is held, owned by one user, with an account type.                                     |
| Actv   | Activity         | A change worth showing: who made it and what it is about, never an amount.                            |
| AlSt   | AlertState       | One person's state of an alert: when they dismissed it, were emailed it.                              |
| Alert  | Alert            | Something that needs a user's attention, one per cause, open until the cause clears.                  |
| Anchr  | Anchor           | A balance the institution reported on a date, that the account's balance is checked against.          |
| Asmpt  | AssumptionSet    | A user's named set of expected returns, volatility and inflation for projections, one their default.  |
| BdShr  | BudgetShare      | A grant of a budget to a user or a group, at an access class.                                         |
| BdgAc  | BudgetAccount    | An account a budget covers, and where its money comes from: a card's payer, reserves' source.         |
| BdgLn  | BudgetLine       | One category's planned amount in a budget, from a month on, monthly or yearly.                        |
| BdgMv  | BudgetMove       | An amount put into a category for a month: from another, *To Budget* or landed money. |
| BdgRv  | BudgetReview     | A budget's month marked reviewed: by whom and when.                                  |
| BdgVw  | BudgetReviewViewer | A reviewed month's figures as one person the budget is shared with saw them then.   |
| Bdgt   | Budget           | A user's plan per category over chosen accounts; shared with a group for a household.                 |
| Cat    | Category         | A budget category given to bank transactions.                                                         |
| CnCrd  | ConnectionCredential | In the Connector's vault: a Connection's credentials, the host they are bound to, when sealed (S18.7). |
| Cnctr  | Connector        | The MoolaKata Connector paired with this server: its public keys, its reports' state (S18.4).         |
| CntAc  | CountedAccount   | Whether a user counts an account shared with them in their own totals.                                |
| Cntrb  | Contribution     | Who a deposit into a 529 came from, and whether it is a five-year election.                           |
| Conn   | Connection       | One sign-in at one institution, kept by the connector and owned by a user (S18.6).                    |
| CorpA  | CorporateAction  | A split, symbol change, spin-off or merger of a holding, the transactions it makes named by it.       |
| Cour   | Courier          | The MoolaKata Courier paired with this server: its public keys, certificate pin and status (S19.5).   |
| CrCrd  | CourierCredential | A credential for Courier: its setting, bound host, and its sealed box until Courier takes it (S19.6). |
| Crdnl  | Credential       | In Courier's store: a credential by its setting, the host it is bound to, who set it and when (S19.6). |
| DcLin  | DocumentLine     | One line of a receipt: what it is, how many, at what price, its amount; read or a person's.             |
| DcLnk  | DocumentLink     | What a document is attached to: a transaction, an account, a person, an item, a gift, a donation.     |
| DcShr  | DocumentShare    | A grant of a document to a user or a group, at an access class.                                       |
| Dnatn  | Donation         | One charitable gift to an organization, into a donor-advised fund, or a grant from one.               |
| Docmt  | Document         | An uploaded file of a kind, encrypted on disk, with a date, an amount and what it is attached to.     |
| EdPln  | EducationPlan    | A 529 account's plan: its state, name, beneficiary and opening date.                                  |
| Email  | QueuedEmail      | An email in the outbox (S16.2), as Courier's template and its values (S19.7.3): waiting, with its tries, until Courier sends it (sent) or it is refused or its link expires, or, with no link, a day passes (failed); sent and failed ones are kept a week, without their values. |
| EstPy  | EstimatedPayment | A filing's estimated tax payment for a quarter, matched to its transaction.                           |
| Filng  | Filing           | One return in a tax book (federal, state or local), with its progress and result.                     |
| GfBdg  | GiftBudget       | A gift plan's budget, or one receiver's within it, from a year until a later one.                     |
| GfLin  | GiftLine         | A receipt's line a gift's cost is made of, with how many of it (requirements S7.8.9).                   |
| GfPln  | GiftPlan         | A gift plan for one occasion: its date, lead time and notes; its givers plan for its receivers.       |
| Gift   | Gift             | A gift to or from people, from idea to given: within a gift plan, or direct.                          |
| Group  | Group            | A named set of users that shares are granted to.                                                      |
| GvPln  | GivingPlan       | A user's giving target for a year: a percentage of income, or an amount.                              |
| GvShr  | GivingPlanShare  | A grant of a giving plan to a user or a group, at an access class.                                    |
| HdChk  | HoldingCheck     | A position a brokerage statement or file shows on a day, checked against what is held then.          |
| Hold   | Holding          | What an account holds of one instrument at a point in time.                                           |
| ImpLO  | ImportLeftOut    | A loan's row an import left out, dated before the loan starts, with why: kept until added or deleted. |
| Imprt  | Import           | One file imported into an account, with the dates it covers.                                          |
| Imprv  | Improvement      | An improvement to a property, added to its cost basis.                                                |
| Instr  | Instrument       | A thing with a price: a stock, fund, coin, option contract or currency.                               |
| Item   | Item             | A physical asset: metals, a collectible, a property or a vehicle, with how it is valued.              |
| LItem  | LinkedItem       | An item a link brings in, as the main database knows it: kind, owner and who it names.                |
| Link   | Link             | A link with another MoolaKata server: its state, address and key.                                     |
| LkCol  | LinkColor        | The color a user chose for a linked household's window.                                               |
| LkFil  | LinkFile         | A linked copy's file as this server fetches it: its name, sealed length and hash, and its arrival.    |
| LkSnt  | LinkSent         | What this server last sent a linked server of a shared item, as a hash: a cache.                      |
| Loan   | Loan             | A loan account's terms: principal, rate, term, escrow, PMI, resets and recasts.                       |
| Lot    | Lot              | One acquisition of an instrument, and what remains open.                                              |
| LotPk  | LotPick          | How much of a lot a sale took, when the lots were picked.                                             |
| Lyout  | StatementLayout  | What statement import learned of an institution's layout: section signs, lines to skip.               |
| Map    | ImportMapping    | A saved column mapping for one institution's CSV files.                                               |
| MdlFg  | ModelFigure      | An admin's correction of a bitcoin model's shipped figure, kept once (S16.19).                        |
| MlSnt  | MailSent         | In Courier's store: an email sent in the last day, by the server's id of it, with its reply (S19.7.3). |
| MlSrv  | MailServer       | In Courier's store, one row: the server's address its emails' links are held to, and its most emails a day (S19.7.3). |
| OTTkn  | OneTimeToken     | An emailed link's token, as its hash: an invitation, a reset, an email change.                        |
| OptCt  | OptionContract   | An option's contract: underlying, call or put, strike, expiry, multiplier, root and deliverable.      |
| Orgzn  | Organization     | An organization given to: its EIN, whether gifts to it are deductible, causes, pledges.               |
| Persn  | Person           | Someone in the household's life, with birth date and notes: every user, and people who never sign in. |
| PfShr  | PortfolioShare   | A grant of a portfolio to a user or a group, at an access class.                                      |
| PjShr  | ProjectionShare  | A grant of a projection to a user or a group, at an access class.                                     |
| PnShr  | PersonShare      | A grant of a private person to a user or a group, at an access class.                                 |
| Portf  | Portfolio        | A named set of accounts, or parts of them, charted as one.                                            |
| PrKey  | PairingKey       | In the Connector's vault: the private half of the pairing's action key or sealing key (S18.4).        |
| Price  | Price            | One instrument's close on one market day, from a source, kept for ever.                               |
| Prjct  | Projection       | How money will grow toward a goal; an active one is tracked against its baseline.                     |
| PvCal  | ProviderCall     | In Courier's store: one call a price provider made, kept for its longest limit's window (S19.7.1).    |
| Pyoff  | PayoffPlan       | A saved overpayment plan for a loan; one may be the plan being followed.                              |
| QExpn  | QualifiedExpense | A qualified education expense a 529's withdrawals are matched with.                                   |
| Quote  | Quote            | A watched instrument's latest intraday quote, with its time and delay: replaced by the next.          |
| RCode  | RecoveryCode     | A two-step recovery code, as its hash, usable once.                                                   |
| Recon  | Reconciliation   | A statement's closing date and balance, ticked off against the transactions.                          |
| Rels   | Release          | A release a linked copy's worker runs: its version and build id (one entry per pair), the architecture it was built for, whether attested, and its upload or download. |
| Rltn   | Relationship     | A dated link between two people: spouse, couple, child, friend, colleague, family.                    |
| Rmbrs  | Reimbursement    | A deposit paired with reimbursable spending: how much of it pays that spending back.                 |
| RsPrd  | ResidencePeriod  | One person's span of a home as their main home, for each person's years lived in at its sale.         |
| Rule   | Rule             | One of a user's categorization and payee rules: what a transaction matches and what the rule sets.    |
| Secr   | Secret           | A secret sealed on its own: an API key, a password or a private key.                                  |
| Sessn  | Session          | A signed-in browser's session, its token kept as a hash.                                              |
| Setng  | Setting          | One setting an admin saved, by its key; a key with none stands at its default.                        |
| Sgnup  | SignupRequest    | A person's request for an account, from confirming the email to an admin's decision.                  |
| SlKey  | SealingKey       | In Courier's store: the sealing key's private half, the one thing that opens a sealed box (S19.6).    |
| Split  | Split            | A part of a transaction's amount given its own category.                                              |
| Src    | PriceSource      | A source of daily prices: its name, whether it is on, and its order per class.                        |
| StLeg  | StrategyLeg      | An instrument held as part of a strategy: an option leg, or shares with their quantity.               |
| Strat  | Strategy         | Option legs and shares held together as one, or a proposal turned down (S3.5).                       |
| Tag    | Tag              | A tag, public or private, by name, with its `color`: on transactions, documents and what rules set.    |
| TaxBk  | TaxBook          | One user's, or a married couple's, tax records for one tax year.                                      |
| TaxFg  | TaxFigure        | An admin's correction of a shipped tax-table figure for one year.                                     |
| TbShr  | TaxBookShare     | A grant of a tax book to a user or a group, at an access class.                                       |
| Token  | AccessToken      | A user's read-only token for the MCP endpoint, kept as a hash of its secret.                          |
| TxBkA  | TaxBookAccount   | An account a tax book counts or leaves out, and who added it.                                         |
| TxBkF  | TaxBookFiler     | A filer of a tax book, and when they accepted it.                                                     |
| TxChg  | TaxBookChange    | An edit made anyway to a year whose federal return was filed, and how it was settled.                 |
| TxDep  | TaxBookDependent | A person a tax book's filers claim for the year: how claimed, months lived with them, student.        |
| TxDoc  | TaxDocument      | A tax document received (W-2, 1099) or filed (a return, a notice), with its file.                     |
| Txn    | Transaction      | One dated movement in an account.                                                                     |
| TyPrc  | TypedPrice       | A price a user typed for an instrument on a day: it values their own accounts only.                   |
| User   | User             | A person who signs in here, a user of a linked server (with `linkId`), or System, the server's own.   |
| UsrTz  | UserTimeZone     | A time zone in effect for a user from a date: their bitcoin is dated in the one in effect then.       |
| Valtn  | ItemValuation    | A dated value of an item, with its source.                                                            |
| WAddr  | WalletAddress    | An address a bitcoin wallet watches, typed or derived from its key; worked out again.                 |
| WKey   | WalletKey        | An extended public key or an address a bitcoin wallet account holds, as entered.                      |
| WashS  | WashSale         | A loss disallowed as a wash sale, moved to its replacement's basis; worked out again from the trades. |
| Watch  | WatchedInstrument | An instrument on a user's Watchlist, followed without being held.                                    |
| XfrMt  | TransferMatch    | A bitcoin transfer out of one of the owner's accounts and in to another, proposed as a pair.          |

## 4. Soft deletes

Records are never removed from the database: they are marked deleted. The exceptions are in
§4.4.

1. **Fields.** Every table, many-to-many tables included, has:

   | Field         | Type      | Meaning                                                  |
   |---------------|-----------|----------------------------------------------------------|
   | `deleted`     | boolean   | the record itself was deleted: `deletedAt IS NOT NULL`   |
   | `deletedAt`   | timestamp | when; null while the record is not deleted               |
   | `deletedById` | `User` FK | who; System when the server deleted it (a sync, a job)   |

   `deletedAt` is the fact; `deleted` is a virtual generated column computed from it, so the
   two can't disagree and nothing writes `deleted`. It is there for reading: the
   `<Table>Effective` views and the partial unique indexes (§4.3) use it. A `CHECK` keeps
   `deletedById` set exactly while `deletedAt` is (§2). Restoring a record clears `deletedAt` and
   `deletedById`. Re-adding a row that a many-to-many table already holds as deleted restores
   it. A copy of rows between tables names its columns and leaves `deleted` out, since a
   generated column takes no value.
2. **Effective deletion.** A record is also deleted when something it is *deleted with* is
   (§6.3): a transaction when its account is. *Deleted with* is a foreign key declared
   `ondelete="CASCADE"` to a soft-deletable table. Each table has a view, named
   `<Table>Effective` (`TransactionEffective`), with every column of the table plus:
   1. `effectiveDeleted`: the record's own `deleted`, or the `effectiveDeleted` of any record
      it is deleted with;
   2. `effectiveDeletedAt`: the earliest `deletedAt` along that chain.

   The views are generated from the table declarations, chaining each parent's view, so a
   new cascading foreign key changes the view with it. Code reads through the views and
   leaves out effectively deleted records unless it asks for them.
3. **Uniqueness** ignores deleted records: a unique index is partial, `WHERE NOT deleted`, so
   a deleted name or username can be used again.
4. **Exceptions**, removed outright:
   1. **sessions and one-time tokens** (invitation, sign-up confirmation, reset, email
      change, a sign-in waiting for its two-step code), when used or expired, and two-step
      recovery codes when used or replaced; and a sign-up request's password hash (the field,
      not the request) once the request is approved, rejected or its link lapses unopened;
   2. **a secret's old ciphertext** when the secret is replaced or removed, so an old API key
      or token can't be recovered from the database or a later backup;
   3. **linked copies**: another household's data, removed with the share or link it came
      by, at **Reset copy**, an inbox change once it is applied (requirements S11.9), and
      this server's record of a file of the copy, its fetch bookkeeping, with the file or the
      full change that no longer names it (`LinkFile`, S11.9.5.2);
   4. **work queues and counters**: document-reading jobs, an outbox email's values and kept
      message (the fields, not the record: `QueuedEmail.templateValues` and `eml`), once it is
      sent, fails or its link expires, the email itself soft-deleted a week after it was sent or
      failed, or when a kept one's link expires (requirements S16.2, S19.7.3.4), a credential's
      box sealed for Courier (`CourierCredential.sealedBox`, the field, not the record) once
      Courier takes or refuses it, or its pairing ends (requirements S19.6.2), the background tasks' last runs, the data version (§8), and
      the live stream's state. Attempt counters, of sign-ins and access keys among them, are no
      table's: they are held in memory (requirements S13.7.5.5);
   5. **caches**, rebuilt from the records: thumbnails, computed series kept for speed, and
      wash sales, worked out again from the trades whenever they change, and a bitcoin
      wallet's addresses, derived again from its keys and its explorer or node, a budget's
      month figures, worked out again when what they come from changes (requirements
      S7.3.10), and what a link brings in, replaced from each pull;
   6. **quotes**: a watched instrument's latest intraday quote (requirements S4.4), replaced by
      the next, and removed once no Watchlist holds its instrument.

   Activity entries and alerts are never deleted at all: Activity is kept as it was
   written, and alerts are resolved, then age out of the list
   (requirements S12.11).

## 5. Checks

What a record can't be, the database refuses. A column every save sets is `NOT NULL`
(`Budget.startMonth`), and columns a save sets together, or a value only some records hold,
are tied by a `CHECK` named for the rule: `ck_Projection_baseline` (a projection is active
exactly when it holds its baseline and when it was set), `ck_Lot_basis` (a lot is marked
basis missing exactly when it has no cost), `ck_Transaction_sale_method` (a sale and shares
moved out carry their lot method), `ck_Connection_removed` (a removed Connection is deleted),
and `ck_Link_address`, `ck_Link_code` and `ck_Link_invited_kept` (a link has its peer's address
unless it is an invitation no server answered; only a waiting invitation holds a code; none is
removed). Code reading a record
relies on these and guards no shape its table refuses; a rule a `CHECK` can't state (between
two rows, or of what a file holds) is kept where the records are made.

A test fails when:

1. a table or field name breaks §1;
2. a table with an `id` has no row in §3, a row in §3 names no table, a prefix is listed
   twice, or §3 is not sorted by prefix;
3. a table with an `id` lacks the `WITHOUT ROWID` option or the ID's `CHECK` constraint.
4. a table outside the exceptions of §4.4 lacks the fields of §4.1 or their `CHECK`, or its
   `<Table>Effective` view is missing or does not match its cascading foreign keys; or a
   column naming who did something may be empty: neither `NOT NULL` nor set with its time
   (§2);
5. a table doesn't say how it is seen (§7), a child's key is not a `NOT NULL` foreign key to
   a table with an access view, a table needing an access view has none or one that differs
   from what its declaration makes now, or an access view lacks the seven columns of §7.2.
6. a table neither carries the data version's three triggers (§8) as its declaration makes
   them nor declares why it is not an input, or a trigger is left that no declaration makes.
7. a table of the Connector's vault or Courier's store, as its own code makes it, breaks §1,
   lacks §2's `id` (its `TEXT PRIMARY KEY`, `WITHOUT ROWID` and the `CHECK` on its form),
   has no row in §3 or another prefix than its row's, or is not among §10's tables for its
   database; a record table of §10 lacks `deletedAt` or `deleted` generated from it, or has a
   unique column or index that counts its deleted rows, or a counter has either column; or
   §10 names a table its database lacks, or one the server's database has.
8. a stored message lacks one of its three columns, its values may be empty or are not `'{}'`
   by default, or its words are not set exactly when its code is; or a column named for words
   is none of the three and not one of §11's (§11).

## 6. Ended records

Records are never removed, but for the exceptions of §4.4 (requirements S14.10). When a
record ended decides when the files attached to it (documents, statements) expire under their
retention, and so when file pruning may remove them. When a record ended is worked out, never stored, so it follows the records
as they change.

1. **`endedAt`**: for each table a file can be attached to (`Transaction`, `Account`,
   `Item`, `QualifiedExpense`, `Gift`, `Donation`), when the record stopped being needed for
   anything ongoing, or none while it still is. It is worked out by the server's retention
   rules (`documents/retention.py`) from the rules below, and only file pruning and a file's
   *Kept until* ask for it, so its cost never falls on everyday queries.
   *Ended* covers both closing and deletion: a record no longer needed for anything ongoing,
   either way. It serves retention only; no figure reads it (R3.10's *closed* and *deleted*
   are told apart in the figures, §6.3).
2. **Its own end**: declared with the table, as an expression over its own row and the
   rows it is deleted with. A deleted record's own end is the earlier of its declared end and
   its `effectiveDeletedAt`. Without a declared end, a record ends only when it is effectively
   deleted.

   | Its own end | Tables |
   |---|---|
   | never | `Instrument`, `Price` (requirements S4.6), `TypedPrice`, `TaxFigure`, `ModelFigure`, `Setting` while set; `TaxBook` and with it `Filing`, `EstimatedPayment`, `TaxDocument`, `TaxBookDependent`, `TaxBookFiler`, `TaxBookAccount`, `TaxDependentAccounts`; `User` (users are made inactive, not deleted, S10.2) |
   | its date | `Transaction`, `Anchor`, `Holding` (as of), `HoldingCheck` (as of), `Reconciliation` (the statement's), `Donation`, `QualifiedExpense`; `Document` (its own date, or when it was uploaded) |
   | an event | `Account`: deleted, or closed (`closedOn`) with nothing in it still open; `Lot`: the sale of its last share; `Import`: its latest transaction's end; `BudgetLine`: the month before a later line for its category starts; `Gift`, given or received: the later of its year's end and its purchase; `GivingPlan`: the end of its year; `Item`: its sale; `AccessToken`: expiry or revoking; `SignupRequest`: decided, or expired unconfirmed; `Link`: unlinked; `Connector`: unpaired or replaced; `Courier`: unpaired or replaced; `Connection`: removed; `Relationship`: its `to` date; `Strategy`: its last option leg closed |
   | when deleted | `TransferMatch`, `Budget`, `Portfolio`, `Projection`, `AssumptionSet`, `UserTimeZone`, `Person`, `GiftPlan`, a `Gift` still an idea or planned, `Organization`, `PayoffPlan`, `Group`, the share tables (`AccountShare`, …), `PriceSource`, `ImportMapping`, `StatementLayout`, `Rule`; a remote `User` with its link |
   | its parent's | `CourierCredential`, `BudgetMove`, `BudgetReview`, `BudgetReviewViewer`, `BudgetLeaveOuts`, `Reimbursement`, `Split`, `LotPick`, `StrategyLeg`, `TransactionTags`, `RuleTags`, `DocumentTags`, `WalletKey`, `TransactionWalletKeys`, `OptionContract`, `BudgetAccount`, `PortfolioAccounts`, `CountedAccount`, `ShownProjections`, `GiftPersons`, `GiftReceivers`, `GiftBudget`, `GiftPlanGivers`, `GiftPlanGroups`, `GiftPlanReceivers`, `GiftPlanReaders`, `GiftLine`, `DocumentLine`, `DocumentLink`, `EducationPlan`, `Contribution`, `Loan`, `ItemValuation`, `Improvement`, `UserGroups`, `LinkColor`, `WatchedInstrument` |
   | `Activity` | when it was written |

3. **What a foreign key does**: each foreign key is declared with one of these, for when
   the record it points at (the parent) is deleted and for when each one ends. A key may be
   both **deleted with** and **keeps ref**, marked *(also keeps ref)* in §6.4: the record is
   deleted with its parent, and its parent ends no earlier than it.

   | Ruling             | When the parent is deleted                       | Ending |
   |--------------------|--------------------------------------------------|--------|
   | **deleted with**   | the record is deleted with it (`ondelete="CASCADE"`, §4.2) | it ends with its parent, which ends no earlier than it |
   | **keeps ref**      | the record stays and shows the parent, marked deleted | the parent ends no earlier than the record |
   | **keeps name**     | the record stays and shows the parent's name as it was, marked deleted or closed | each ends on its own; the parent's row stays, deleted, so its name is read from it |
   | **nullifies**      | the record stays and the key is cleared          | each ends on its own |
   | **prevents delete**| deleting the parent is refused while the record exists | each ends on its own |

   A record's `endedAt` is the latest of its own end and the `endedAt` of every record that
   keeps a ref to it, or is deleted with it; if any of those is null, so is its own.

   Figures don't read `endedAt`. A **closed** record still counts in figures before the day it
   closed (requirements R3.10): a budget or portfolio counts an account up to its `closedOn`,
   and shows it after as *UMB Checking (closed)*. A **deleted** record is a correction: it,
   and what is deleted with it, leave every figure, past included.
4. **The rulings.** A key to a user or person that is not listed (`ownerId`, `createdById`,
   `enteredById`, `decidedById`, `updatedById`, …) keeps name.

   | Ruling | Keys |
   |---|---|
   | **deleted with** | `accountId` of `Transaction`, `Anchor`, `Holding`, `HoldingCheck`, `Lot`, `Import`, `Reconciliation`, `WalletKey`, `EducationPlan`, `QualifiedExpense`, `Loan`, `PayoffPlan`, `Item`, `Rule`; `Split.transactionId`; `Lot.transactionId` (also keeps ref); `LotPick.lotId`, `LotPick.saleId` (also keeps ref); `TransactionTags`, `RuleTags`, `DocumentTags`, `TransactionWalletKeys` both keys; `Strategy.accountId`, `StrategyLeg.strategyId`; `CorporateAction.accountId`; `TransferMatch.outId`, `TransferMatch.inId`; `OptionContract.instrumentId`; `Price.instrumentId`, `TypedPrice.instrumentId`; `BudgetLine.budgetId`; `BudgetAccount.budgetId`; `BudgetMove.budgetId`, `BudgetMove.transactionId` (the landed money it gives); `BudgetReview.budgetId`; `BudgetReviewViewer.reviewId`; `BudgetLeaveOuts` both keys; `Reimbursement.spendingId`, `splitId` and `paybackId`; `PortfolioAccounts.portfolioId`; `CountedAccount`, `ShownProjections`, `UserGroups`, `LinkColor`, `WatchedInstrument` both keys; `Gift.planId` (deleting a gift plan deletes its gifts, after asking: requirements S7.7.5); `GiftBudget.planId`; `GiftPlanGivers`, `GiftPlanGroups`, `GiftPlanReaders` and `GiftPlanReceivers` both keys, and `GiftBudget.personId` (a deleted person leaves every plan's receivers, S7.8.6); `GiftPersons.giftId`, `GiftReceivers.giftId`; `GiftLine.giftId` and `GiftLine.lineId`; `DocumentLink.documentId`, `DocumentLine.documentId`; `TaxBookFiler.bookId`, `TaxBookAccount.bookId`, `Filing.bookId`, `EstimatedPayment.filingId`, `TaxDocument.bookId`, `TaxDocument.filingId`, `TaxBookDependent.bookId`; `TaxDependentAccounts` both keys; `Contribution.transactionId`; `ItemValuation.itemId`, `Improvement.itemId`, `ResidencePeriod.itemId`, `ResidencePeriod.personId`; each share table's `targetId`, `userId` and `groupId`; `AccessToken.userId`; `User.linkId`; `Connection.ownerId` (a user's sign-ins go with them); `CourierCredential.courierId` (a pairing's credentials end with it) |
   | **keeps ref** | `Transaction.importId`, `instrumentId`, `reconciliationId`; `Transaction.transferId` and `optionTransactionId`, both ways; `Transaction.corporateActionId` (deleting the action deletes its transactions); `Transaction.reinvestmentId` (a typed reinvestment and its income row, deleted together); `CorporateAction.instrumentId`; `Lot.transactionId`, `Lot.instrumentId`; `LotPick.saleId`; `Holding.instrumentId`; `HoldingCheck.importId`, `HoldingCheck.instrumentId`; `OptionContract.underlyingId`; `Strategy.underlyingId`, `StrategyLeg.instrumentId`; `Gift.transactionId`; `Donation.transactionId`, `Donation.instrumentId`; `DocumentLink.itemId` (the document ends no earlier than what it is linked to); `TaxDocument.documentId`; `QualifiedExpense.transactionId`; `Loan.securedById`; `User.personId`; `Connection.connectorId` (a Connection outlives a replaced pairing only as history) |
   | **keeps name** | `categoryId` of `Transaction`, `Split`, `BudgetLine`, `Rule`; `BudgetMove.fromCategoryId`, `toCategoryId`, `cardId`; a `Loan`'s budget categories; `BudgetAccount.movedFromId`, `paidFromId`; `BudgetLine.heldInId`, `BudgetLine.projectionId`; `BudgetAccount.accountId`, `PortfolioAccounts.accountId`; what a `Projection` is built on (it waits for its owner to choose again before recomputing); the people a retirement `Projection` names (`inputs.people[].personId`, each read live for their name and birth date; one deleted waits for its owner to choose again); `GiftPersons.personId`; `Donation.organizationId`, `fromAccountId`, `dafAccountId`; `TaxBookAccount.accountId`, `TaxDocument.accountId`, `TaxBookDependent.personId`; `Filing.resultTransactionId`, `EstimatedPayment.transactionId`; `EducationPlan.beneficiaryId`; `Contribution.fromPersonId`; `Relationship.person1Id`, `person2Id`; every key to a user or person not listed elsewhere |
   | **nullifies** | `Anchor.importId`, `Holding.importId`; `DocumentLine.splitId` (a deleted part leaves its lines free again, requirements S9.8.9); `User.activeBudgetId` (the user then follows none until they choose); an account's `connectionId` (its sync turns off, requirements S18.6.4) |
   | **prevents delete** | `Category.parentId`; `Filing.amendsId` |

   **One exception**: deleting a person deletes the gifts still ideas or planned for that
   person alone, and takes them off the others; gifts bought, given or received keep the
   person's name (requirements S7.8.6).
5. **Prices** never end (requirements S4.6), and the exceptions of §4.4 are removed on
   their own schedules.

## 7. Access views

Who reads a record, and what more they may do with it, is decided in the database, once per
table, by a view named `<Table>Access` (`AccountAccess`). Every query a user's request makes
joins the views of the tables it reads (requirements S10.3), so nothing a user can't see is
ever read for them.

1. **How a table is seen.** Each table declares it with its columns (`Seen` in
   `store/tables/_base.py`):

   | Declared | Tables | Its view |
   |---|---|---|
   | root (its share kind, its share table's prefix) | `Account`, `Portfolio`, `Budget`, `GivingPlan`, `Projection` | generated: its owner holds everything; a share (S10.3) gives what its access class allows, directly or through an active group |
   | child (its key) | the records of one record: `Transaction` (`accountId`), `Split` (`transactionId`), `DocumentLine` (`documentId`), `GiftLine` (`giftId`), `BudgetLine` (`budgetId`), `Filing` (`bookId`), `GiftBudget` (`planId`), `ImportLeftOut` (`importId`), … | generated: seen as the record its `NOT NULL` key names is; `writable` and `deletable` are that record's `writable`, `configurable` its `configurable`, never `shareable` |
   | share (its share kind) | each shareable kind's share table, `<Table>Share` (`AccountShare`, …), made from its root's declaration | generated: whoever holds `shareable` on its item reads and changes it; its grantee reads it, directly or through a group |
   | rule (its share kind, for a root) | `TaxBook`, `Person`, `Document` (roots with rules of their own); `GiftPlan`, `DocumentLink`, `Tag`, `Gift`, `Donation`, `Organization`, `Reimbursement`, `TransferMatch`, `Relationship`, `WashSale`, `Alert`, `ImportMapping`, `StatementLayout`, `TaxBookFiler`, `Activity`, `User`, `Group`, `LinkedItem` | written by hand in `store/access_views.py`, one function each, citing its requirement |
   | per-user (its user column) | `AccessToken`, `AlertState`, `BudgetReviewViewer`, `CountedAccount`, `LinkColor`, `TypedPrice`, `WatchedInstrument`, `Rule`, `AssumptionSet`, `UserTimeZone`, `Connection` | generated: its user's alone, `writable` and `deletable`; `Connection` also `configurable` (its credentials) |
   | admin | `Setting`, `PriceSource`, `Connector`, `Courier`, `CourierCredential`, `Link`, `LinkFile`, `LinkSent`, `QueuedEmail`, `Release`, `SignupRequest` | generated: every admin holds everything; no one else reads it |
   | relation | the many-to-many tables (§1.2) | none: a query asks for one side's records and joins that side's view, and the other side's when it returns both |
   | household | `Category`, `Instrument`, `ModelFigure`, `OptionContract`, `Price`, `Quote`, `TaxFigure` | none: every signed-in user reads it |
   | server | `Secret`, `TaskRun`, `DataVersion`, `Session`, `RecoveryCode`, `OneTimeToken` | none: only the server's own code reads it |

2. **Columns.** One row per live record and user who reads it:

   | Column | Meaning |
   |---|---|
   | `targetId` | the record's `id` |
   | `userId` | the user who reads it |
   | `writable` | changes what it holds (S10.3.2) |
   | `deletable` | deletes it |
   | `shareable` | changes its sharing, and sees who holds it |
   | `configurable` | changes its settings and what it covers, and sees and changes its secrets |
   | `mine` | the record is the user's own |

   All are 0 or 1. Each permission implies `writable`. Several ways to a record (its owner, a
   share, a group's share, a tax book's filers) collapse to one row with the highest of each.
   `mine` is no permission, and nothing is allowed by it: it is the fact that a record is one's
   own (its `ownerId`, or its parent's; a tax book's accepted filers; one's own person, or one
   added and not yet joined; never an admin's for being an admin), worked out in the view so
   it is written once. A share's row is never `mine`.
3. **Who holds anything.** Only active, live users (S10.1.7) and live memberships of active
   groups (S10.5); being an admin is a live membership of the active Admins group (S10.1.8). A
   linked server's user only ever reads, and only what is shared with them (S10.3.3).
4. **Live records only.** The views read the `<Table>Effective` views (§4.2): a deleted
   record has no rows, and seeing deleted records is the server's alone.
5. **Kept current** as the Effective views are: dropped before a migration and made again
   after it, at every start, each after the views it reads, from the declarations. They are
   no migration's business.
6. **Scoped sessions.** A session opened for a user's request names the user
   (`db.read(user=…)`, `db.tx(user=…)`), and every ORM query in it reads only what the user's
   views give them: each table with a view that a select reads, joined or aliased, gets
   `EXISTS (SELECT 1 FROM <Table>Access WHERE targetId = id AND userId = :user)` beside
   whatever that select asks (on the optional side of an outer join, or none there); lists, a
   record fetched by its id and joined tables alike. This holds for every select in the
   statement, wherever it sits and to any depth: a union's, intersect's or except's parts, a
   subquery in FROM, in WHERE (`IN`, `EXISTS`, a scalar subquery) and in the column list, so
   nothing nested reads or counts a row the user can't. A session that names neither a user
   nor why is refused at its opening, before it reads or writes anything (a session made
   outside the store refuses a table with a view read anywhere in the statement). Reloading
   a record already in the session is not scoped again.
   Code that needs the permissions joins the view itself.
   The server's own work opens a session unscoped, naming why (`db.tx(unscoped="…")`): a
   sweep, a job, sign-in, a link's pull. Inside a user's session, one statement may read as
   the server, naming why (`scoping.unscoped`), when what it reads serves the server (a
   setting's value, whether a file is kept already) and is never handed to the user; such a
   statement selects columns, never records, so a user's session holds only records they
   read. Work that must read across users inside a user's request, once the user's access is
   checked (an item's figures over the accounts its own rules count, wash sales across
   spouses, an import matching the rows the owner deleted), runs in a second session on the
   same connection, unscoped and named (`scoping.as_server`), in a savepoint of the same
   transaction; the user's session reads afresh what it changed. A budget's figures are
   worked out this way for whoever reads them, the reader deciding only which accounts count
   (requirements S7.1.1), so figures kept for a reader are the same whichever session asks;
   what names or ids an account is read in the reader's own session.
7. **Writes are checked too.** In a user's session, changing a record needs `writable` on it,
   `configurable` when one of its declared settings changes (an account's name, method and
   connection; which projection is active), and `deletable` to delete it, asked of its view
   as it stands before the change; a record made in the transaction needs `writable` on
   itself when the transaction commits, so with everything made with it (a child its
   parent's; a share its item's `shareable`; a budget's or tax book's accounts the record's
   `configurable`). A refusal answers 403 and undoes the whole transaction. The routes keep
   their own checks, with their own messages; this one stops a write they missed. Activity's
   entries, alerts and emails waiting are the server's on everyone's behalf and aren't
   checked; neither is a session the server reads in.
8. **Shares.** A share grants one item to one user or one group, at an access class
   (`AccessClass`: `read` or `write`, fixed rows holding the four permissions). Each shareable
   kind keeps its shares in a table of its own, made from the kind's declaration, so the item
   is a real key: `targetId`, then `userId` or `groupId` (exactly one), `accessClassId`,
   `includeReceipts` (a linked server's user, S11.5.1) and `createdById`, one live share per
   item and grantee. A root's view gives each grantee the permissions of their share's class.
   Code that reads shares of every kind goes through the registry of share tables.
9. **Who may make a record.** Each table declares it beside how it is seen (`creates` on
   `Seen`), and the save asks it before a kind's own code runs:
   - *through a key*: that permission on the record a key of the new one names, by default a
     child's key and what changing it asks (`writes`); a share asks `shareable` on its item;
   - *all of* several: a reimbursement, both its transactions `writable`;
   - *by kind*: a kind column picks the table its key names (a document's link);
   - *anyone* signed in (roots, documents, categories), *own* (per-user tables: the row is the
     caller's), *admin*, *never* (the server's own), or *code*: a rule of its own, in the
     kind's code (a relationship, a person, a user).

   A parent the caller can't read answers 404, never saying whether it exists; one they read
   without the permission, 403, at the key's field. Until it is saved, a new record is the
   caller's to fill in. The API document carries each kind's rule (`x-creates`), so the browser
   offers Add from the parent's `access` as the save will judge it.

## 8. The data version

One number, in the one row of `DataVersion`, that every write to a table figures are worked
out from moves on (`store/data_version.py`). Figures kept for speed (a budget's months,
requirements S7.3.10) are kept under it, and a write makes them unreachable.

1. **Moved by the database.** Each table has a trigger for each of insert, update and delete
   that adds 1 to the version, inside the writing transaction. Any write moves it: through the
   ORM or not, in a migration, from a link's pull.
2. **Read with the data.** A reader reads the version in its own transaction, and SQLite gives
   a transaction one snapshot, so the version is that of exactly the data it reads: a write
   that hasn't committed has moved it for no one else. Only a read's figures are kept; a
   write's could still be rolled back.
3. **Every table is an input** unless it says why it isn't (`not_figures` on `exception()`:
   sign-ins, Activity, alerts, the email queue, secrets, the background tasks' runs, a link's
   own state and what it brought in, what a link sent or still has to send, so an exchange
   moves the version only by the data it writes; Courier's pairing and the credentials sealed
   for it, which its minute's status check writes, `not_figures` on `record()`). A table added later is watched without
   anyone remembering to; leaving one out costs only speed.
4. **Kept current** as the views are (§7.5): the triggers are generated from the declarations,
   dropped before a migration and made again after it and at every start; the row is made the
   first time.
5. **One database, one series.** Kept figures are keyed by the database they were read from as
   well, so a copy opened in the same process never meets another's.
6. **Stamped on each record.** Every table that crosses a link (requirements S11.3.1) has
   `changeSeq`, an integer: the version its row's last write moved it to, written by the same
   triggers in the same transaction. Nothing else sets it, and it is never shown. A link finds
   what changed by it: the rows of its shared items with a `changeSeq` above the version the
   receiver last took (S11.4), so each such table has an index on it. A soft delete (§4) is a
   write like any other, so a deletion crosses as its row's change; the tables §4.4 lets
   remove rows outright never cross.

## 9. Sortings

Rows a query lists come back in an order their table declares, never in whatever order the
database happens to read them.

1. **Declared.** Each table declares its `sortings` (`sortings=` on `record()`, `pairs()` and
   `exception()`): named orders, each a list of its columns, ascending or descending
   (`-date`). A name sorts by its case-folded text (*alice* beside *Alice*, not after *Zed*);
   a column of a few known values in the order given (`sex` as male, female, requirements
   S10.10.7); and a column's unknown values (null) first ascending and last descending, as
   SQLite has them, or last either way where that is wanted.
2. **A default.** Every table has a `default`: the order a person expects, by name for named
   things, newest first for events, by position for ordered lists, the id last. A many-to-many
   table's ends on its two keys. Every soft-deleting table has `live first` too, for the
   record its unique keys name (§4.3): the live one, else the one deleted last.
3. **Ends on a key.** Each sorting ends on the primary key or on columns declared unique for
   every row, so rows alike in all else still come back one way every time. A unique index of
   live rows alone (§4.3) doesn't count: deleted rows may share its values.
4. **A key to another table** sorts only in a sorting declared a *grouping*, which says why
   (`grouping(reason, ...)`), or as the key a sorting ends on. Today: a category's uses read
   every budget's lines and moves, each budget's together (`BudgetLine` and `BudgetMove`,
   `by budget`); a wallet's addresses, each key's together in the order it derives them
   (`WalletAddress`, `by key`).
5. **Named by every listing.** A query that lists rows names its sorting:
   `ordered(select(Account), "default")`, and the access helper's
   `listing(..., sorting="default")`. No query passes columns to `order_by` itself. Rows of
   several tables read as one shape, such as the records and files a link's change streams
   (link-protocol.md §4.4), list by a sorting that shape declares, on the subquery's own
   columns: `ordered(q, "default", model=STREAM, on=sub)`, oldest first, then key. A query
   reading one row, or totaling rows (`max`, `count`), needs none. A sort of rows in Python
   sorts by the same: `sorted(rows, key=sort_key(Person, "oldest first"))`. A test reads the
   code for any ordering that goes another way and any listing that names none (rows
   gathered into a set or a dict keep no order, and need none), and another checks each
   declaration against these rules and its default against the table below.
6. **Folded the same everywhere.** A name's case-folded text is Python's `str.casefold`, in a
   query too: each connection has it as the SQL function `casefold`.
7. **Checked with the order turned round.** CI runs the server's tests a second time with
   SQLite's `PRAGMA reverse_unordered_selects` on (`MK_REVERSED_READS=1`), so an order that
   rests on how the rows came back comes out the other way and fails its test.

Each table's default, by the table's name:

| Table                 | Default                                     |
|-----------------------|---------------------------------------------|
| AccessClass           | `name` folded, `id`                         |
| AccessToken           | `-createdAt`, `-id`                         |
| Account               | `name` folded, `id`                         |
| AccountShare          | `createdAt`, `id`                           |
| Activity              | `-at`, `-id`                                |
| Alert                 | `-openedAt`, `-id`                          |
| AlertState            | `createdAt`, `id`                           |
| Anchor                | `date`, `createdAt`, `id`                   |
| AssumptionSet         | `createdAt`, `id`                           |
| Budget                | `name` folded, `id`                         |
| BudgetAccount         | `fromMonth`, `id`                           |
| BudgetLeaveOuts       | `createdAt`, `budgetId`, `transactionId`    |
| BudgetLine            | `fromMonth`, `id`                           |
| BudgetMove            | `month`, `createdAt`, `id`                  |
| BudgetReview          | `month`, `id`                               |
| BudgetReviewViewer    | `createdAt`, `id`                           |
| BudgetShare           | `createdAt`, `id`                           |
| Category              | `name` folded, `id`                         |
| Connection            | `label` folded, `id`                        |
| Connector             | `-createdAt`, `-id`                         |
| Contribution          | `createdAt`, `id`                           |
| CorporateAction       | `date`, `createdAt`, `id`                   |
| CountedAccount        | `createdAt`, `id`                           |
| Courier               | `-createdAt`, `-id`                         |
| CourierCredential     | `setting`, `id`                             |
| DataVersion           | `name`                                      |
| Document               | `-createdAt`, `-id`                         |
| DocumentLine           | `position`, `createdAt`, `id`               |
| DocumentLink           | `createdAt`, `id`                           |
| DocumentShare          | `createdAt`, `id`                           |
| DocumentTags           | `createdAt`, `documentId`, `tagId`           |
| Donation              | `-date`, `-createdAt`, `-id`                |
| EducationPlan         | `createdAt`, `id`                           |
| EstimatedPayment      | `quarter`, `id`                             |
| Filing                | `jurisdiction`, `createdAt`, `id`           |
| Gift                  | `createdAt`, `id`                           |
| GiftBudget            | `year`, `createdAt`, `id`                   |
| GiftLine              | `createdAt`, `id`                           |
| GiftPersons           | `createdAt`, `giftId`, `personId`           |
| GiftPlan              | `createdAt`, `id`                           |
| GiftPlanGivers        | `createdAt`, `planId`, `userId`             |
| GiftPlanGroups        | `createdAt`, `planId`, `groupId`            |
| GiftPlanReaders       | `createdAt`, `planId`, `userId`             |
| GiftPlanReceivers     | `createdAt`, `planId`, `personId`           |
| GiftReceivers         | `createdAt`, `giftId`, `userId`             |
| GivingPlan            | `-year`, `-createdAt`, `-id`                |
| GivingPlanShare       | `createdAt`, `id`                           |
| Group                 | `name` folded, `id`                         |
| Holding               | `asOf`, `createdAt`, `id`                   |
| HoldingCheck          | `asOf`, `cash`, `label` folded, `id`        |
| Import                | `-createdAt`, `-id`                         |
| ImportLeftOut         | `createdAt`, `id`                           |
| ImportMapping         | `institution` folded, `id`                  |
| Improvement           | `date`, `createdAt`, `id`                   |
| Instrument            | `symbol`, `id`                              |
| Item                  | `name` folded, `id`                         |
| ItemValuation         | `date`, `createdAt`, `id`                   |
| Link                  | `peerName` folded, `id`                     |
| LinkColor             | `createdAt`, `id`                           |
| LinkFile              | `missedAt`, `id`                            |
| LinkSent              | `linkId`, `itemId`, `path`, `viewer`        |
| LinkedItem            | `sharedAt`, `id`                            |
| Loan                  | `createdAt`, `id`                           |
| Lot                   | `acquiredOn`, `createdAt`, `id`             |
| LotPick               | `createdAt`, `id`                           |
| ModelFigure           | `key`, `id`                                 |
| OneTimeToken          | `createdAt`, `id`                           |
| OptionContract        | `expiry`, `strike`, `id`                    |
| Organization          | `name` folded, `id`                         |
| PayoffPlan            | `createdAt`, `id`                           |
| Person                | `name` folded, `id`                         |
| PersonShare           | `createdAt`, `id`                           |
| Portfolio             | `name` folded, `id`                         |
| PortfolioAccounts     | `createdAt`, `portfolioId`, `accountId`     |
| PortfolioShare        | `createdAt`, `id`                           |
| Price                 | `date`, `id`                                |
| PriceSource           | `createdAt`, `id`                           |
| Projection            | `name` folded, `id`                         |
| ProjectionShare       | `createdAt`, `id`                           |
| QualifiedExpense      | `-date`, `-createdAt`, `-id`                |
| QueuedEmail           | `queuedAt`, `id`                            |
| Quote                 | `quotedAt`, `id`                            |
| Reconciliation        | `statementDate`, `id`                       |
| RecoveryCode          | `createdAt`, `id`                           |
| Reimbursement         | `createdAt`, `id`                           |
| Relationship          | `relation`, `fromDate`, `id`                |
| Release               | `-createdAt`, `-id`                         |
| ResidencePeriod       | `fromDate`, `id`                            |
| Rule                  | `position`, `createdAt`, `id`               |
| RuleTags              | `createdAt`, `ruleId`, `tagId`              |
| Secret                | `createdAt`, `id`                           |
| Session               | `-lastSeenAt`, `-id`                        |
| Setting               | `key`, `id`                                 |
| ShownProjections      | `createdAt`, `userId`, `projectionId`       |
| SignupRequest         | `confirmedAt`, `id`                         |
| Split                 | `position`, `id`                            |
| StatementLayout       | `institution` folded, `id`                  |
| Strategy              | `openedOn`, `createdAt`, `id`               |
| StrategyLeg           | `createdAt`, `id`                           |
| Tag                   | `name`, `id`                                |
| TaskRun               | `name`                                      |
| TaxBook               | `-year`, `createdAt`, `id`                  |
| TaxBookAccount        | `createdAt`, `id`                           |
| TaxBookChange         | `createdAt`, `id`                           |
| TaxBookDependent      | `createdAt`, `id`                           |
| TaxBookFiler          | `createdAt`, `id`                           |
| TaxBookShare          | `createdAt`, `id`                           |
| TaxDependentAccounts  | `createdAt`, `dependentId`, `accountId`     |
| TaxDocument           | `createdAt`, `id`                           |
| TaxFigure             | `year`, `key`, `id`                         |
| Transaction           | `-date`, `-createdAt`, `-id`                |
| TransactionTags       | `createdAt`, `transactionId`, `tagId`       |
| TransactionWalletKeys | `createdAt`, `transactionId`, `walletKeyId` |
| TransferMatch         | `createdAt`, `id`                           |
| TypedPrice            | `date`, `id`                                |
| User                  | `displayName` folded, `id`                  |
| UserGroups            | `createdAt`, `userId`, `groupId`            |
| UserTimeZone          | `since`, `id`                               |
| WalletAddress         | `chain`, `idx`, `id`                        |
| WalletKey             | `createdAt`, `id`                           |
| WashSale              | `createdAt`, `id`                           |
| WatchedInstrument     | `createdAt`, `id`                           |

## 10. The Connector's vault and Courier's store

Two more databases follow these conventions, as one system of schemas with the server's: the
Connector's vault (`vault.db`, requirements S18.3), whose tables `docs/connector/protocol.md`
§8 describes, and Courier's store (`store.db`, S19.4), whose tables `docs/courier/protocol.md`
§9 describes. Each is a SQLCipher database its own service makes, in steps of SQL numbered by
`PRAGMA user_version`.

1. **What holds.** §1's names; §2's `id`, `TEXT PRIMARY KEY` in a `WITHOUT ROWID` table with
   the `CHECK` on its form, made by the service itself, which imports nothing of the server's;
   and §3's prefixes, unique across the three databases. A key the code looks a row up by (a
   Connection's id, a setting, an email's id, a provider) is a column of its own beside the
   `id`, `UNIQUE` where it names one row. A column naming a row of the server's ends in `Id`
   as a foreign key does (`connectionId`, `emailId`, `setById`), with no constraint: the row
   is in another database.
2. **Soft deletes, in the record tables.** A record table (below) soft-deletes, for
   auditability, as §4.1 has it but for who: `deletedAt`, a time (ISO 8601 text, in UTC), and
   `deleted`, a virtual column generated from it (`deletedAt IS NOT NULL`), which nothing
   writes. There is no `deletedById`: the service knows no user. A delete sets `deletedAt` and
   **clears the secret the row held** (a credential's value, a private key), a `CHECK` holding
   the secret there exactly while the row is not deleted, so nothing forgotten is kept, as a
   secret's old ciphertext is not (§4.4.2); only the row's facts stay (its setting or
   Connection, its host, when it was sealed, filed and deleted). Every query skips deleted rows,
   and every unique index is partial, `WHERE NOT deleted` (§4.3). A credential replaced by a new
   one for the same setting or Connection is the same row, changed. The **counters** (what a
   provider's limits and the daily send cap count) prune their rows instead (§4.4.4): a row is a
   moment counted, which no audit needs once its window has passed, and the emails sent are
   logged apart, on Courier's host, for 30 days (S19.7.3).
3. **What does not.** The rest is the server's alone. Their rows carry no record fields (§2's
   `version`, `createdAt` and `updatedAt`), only the times their requirements name (`sealedAt`,
   `filedAt`, `sentAt`, `deletedAt`). Only their own service reads them, so they have no access
   views (§7) and no data version (§8); a query that lists rows names its order, ending on a
   unique column (§9.3).
4. **Their tables**, each name unique across the three databases:

   | Database | Record tables (soft-deleted) | Counters (pruned) |
   |---|---|---|
   | `vault.db` | `ConnectionCredential`, `PairingKey` | |
   | `store.db` | `Credential`, `MailServer`, `SealingKey` | `MailSent`, `ProviderCall` |

   Each service's tests open a new vault or store and hold its tables to this section (§5.7):
   a record table to its two columns and its partial unique indexes, a counter to neither
   column.

## 11. Stored messages

A table never stores MoolaKata's words except beside their code and values (requirements
S17.3.11). A message a row keeps (why a link's last exchange failed, an alert's title, why an
email failed) is three columns, named so, which `said(name)` in `store/tables/_base.py`
declares:

1. `<name>Code`, a code of the message table;
2. `<name>Values`, its values as JSON, `NOT NULL` and `'{}'` by default: a value no JSON holds
   (a date, an amount) as its text, as the formatter takes it;
3. `<name>Text`, the words made when it was stored, set exactly when the code is.

It is read from its code and values while the table has the code and the values give every name
its template takes (`words.fits`), so the words follow the table as it is now; else from the
words stored, so a code retired from the table, or a template that takes values the row does not
have, still reads as it did. A table's code leaves it once the code no longer raises it: no code
stays for the rows' sake. Words from outside the table (a linked server's, Courier's, the
Connector's, a library's) are one value of `entry.words`, kept as they came.

A message that quotes another row's stored message (an alert naming a price source's, a link's
or a Connection's last failure) keeps it as a value of one list entry, that message's code and
values, a snapshot taken when it was written, made into words when read; the quoted message's
kept words, as one `entry.words`, where it had no code (`{error, list}`, `alerts._quoted`).

A row whose own columns already are a message's code and values keeps only its words beside them,
declared by `said_by(code, values)`, held to the same rules: an `Activity` entry's words are its
`text`, made from its `kind` (the code `activity.<kind>`) and the values worked out from its
`detail` and what it names, in the server's language, as it is recorded (S10.8).

A column whose name says it holds words (`error`, `message`, `reason`, `refusal`, `resolution`,
`text`, `why`, … or one ending so: `lastError`) is one of the three, or one of these, which hold
no words of MoolaKata's:

| Column | Why |
|---|---|
| `Courier.lastFailure` | the failed call's code by the protocol (S19.9), never words |
| `CourierCredential.problem` | the code of Courier's refusal of a box (S19.6.2) |
| `Document.text` | the text read off the document itself (S9.3) |
| `Link.peerRefusal` | the linked server's own reason, as it is shown (S13.7.9) |
| `QueuedEmail.reply` | the SMTP server's own reply, as Courier passed it on (S16.2) |
| `TaskRun.error` | a failed run's exception type, never its words (S13.7.9) |
