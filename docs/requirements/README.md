# MoolaKata: requirements

MoolaKata is a self-hosted **personal finance server** for a
household or a small group of people. It holds their accounts (bank, brokerage, crypto
exchange, self-custody wallets, IRA, Roth IRA, 401(k)), tracks holdings and positions (options
included), charts portfolios, projects future value, keeps budgets and documents, and prepares
the numbers a tax return needs. Several people use one server. They share accounts and
portfolios with each other, at **read** or **write**, and share at **read** with people on
**other MoolaKata servers** on other LANs.

**How the requirements are organized.** This file holds what applies everywhere: the
decisions (R1), the terminology (R2) and the design principles (R3). Each subject has its own
section file, S1 to S19, listed below. A reference names a part by its id and number:
`R1.16` is item 16 of the decisions here, `S9.8.7` item 8.7 of the documents section and `Q8`
an open question. Gaps and later work are GitHub issues, cited by number and linked to the
issue: `[G#n]` a gap, `[F#n]` later work, `[NO#n]` out of scope, `[#n]` any other issue.

1. **Lasting ids.** Section ids (S1, S2, …) and their first-level items (`S1.2`) are never
   renumbered or reused: a new section or first-level item takes the next free number, and
   one that is removed leaves its number unused. Deeper items may be renumbered, with every
   reference updated in the same change. Questions (Q) keep their ids the same way, and an
   issue's number is never reused.
2. **Splitting a section.** A section file that grows past 500 lines moves its first-level
   items to files of their own, named by the item's number (`S1-accounts-02-brokerage.md`
   holds S1.2), and keeps a summary with a table of them in the form of the one below.
   References do not change.
3. **A statement, not a changelog.** The requirements say what MoolaKata is and does, in the
   present tense, and carry no dates, versions or status of their own; git holds their
   history, and the repository's README says where the build stands.

**Mockup:** [`../mockups/MoolaKata-mock.html`](../mockups/MoolaKata-mock.html) is the
clickable mockup. It is one file that opens from disk and sends nothing anywhere. It is
hand-written, and alongside it a second mockup is generated from the app for the screens built
so far (S12.9). Its purple **MOCK** pill jumps to any screen, switches between users, and
opens the dialogs.

## Sections

| Id | Section | What it covers |
|---|---|---|
| **S1** | [Accounts](S1-accounts.md) | Account types, how accounts are kept current (manual entry, CSV, OFX, statements, bitcoin watch), retirement, crypto, 529s, loans, physical assets, transfers and reconciliation |
| **S2** | [Holdings, lots and transactions](S2-holdings-and-lots.md) | Instruments, lots and their cost basis, corporate actions and payee rules |
| **S3** | [Positions and options](S3-positions-and-options.md) | Positions, option contracts and their lifecycle |
| **S4** | [Prices](S4-prices.md) | Free daily prices: the sources per asset class, the daily refresh, stored closes and staleness |
| **S5** | [Portfolios and charts](S5-portfolios-and-charts.md) | Portfolios across accounts, performance, allocation and the charts |
| **S6** | [Projections](S6-projections.md) | Goals (retirement, education, savings), assumptions, the models, scenarios, active plans and the loan payoff planner |
| **S7** | [Budgets, gifts and giving](S7-budgets-gifts-and-giving.md) | Budgets and categories, recurring transactions, people and occasions, gifts and charitable giving |
| **S8** | [Taxes](S8-taxes.md) | Tax books, tax documents, what a return needs, and the tax tables |
| **S9** | [Documents](S9-documents.md) | Upload, encrypted storage, viewing, links, sharing, retention, reading receipts on the server, kinds and filed documents |
| **S10** | [Users, groups and sharing](S10-users-and-sharing.md) | Users, sign-in, groups, what can be shared and how, Activity and the MCP endpoint |
| **S11** | [Linked servers](S11-linked-servers.md) | Read-only sharing between households on separate MoolaKata servers |
| **S12** | [Web UI](S12-web-ui.md) | The frame, navigation, screens, help pane, tours, typed inputs, actions and state, live updates, linked households' windows and Alerts |
| **S13** | [Architecture](S13-architecture.md) | The listener and its modes, background tasks, the egress guard, the refused start, security policies and API conventions |
| **S14** | [Storage and secrets](S14-storage-and-secrets.md) | The database, files, secrets, backups, time zones and retention |
| **S15** | [Encryption and the master key](S15-encryption-and-master-key.md) | The master key and its recovery phrase, the data key, rotation and recovery, for the admin who runs the server |
| **S16** | [Settings (admins)](S16-settings.md) | Every section of the Settings screen |
| **S17** | [Implementation](S17-implementation.md) | The stack, the repository layout, checks, dev mode, the Docker images and where they are published, the milestones, CI and releases |
| **S18** | [MoolaKata Connector](S18-connector.md) | The second service that holds institutions' credentials, fetches with its drivers and pushes into MoolaKata's import |
| **S19** | [MoolaKata Courier](S19-courier.md) | The service that makes the server's calls to the internet (prices, bitcoin, mail, a linked server's release), holds their credentials and parses their answers |

## Gaps, later work and out of scope

Areas named but not yet specified are
[issues labeled `gap`](https://github.com/MojoKata/MoolaKata/issues?q=is%3Aissue+is%3Aopen+label%3Agap),
each ranked High, Medium or Low in its body. Work planned for after the first release is
[issues labeled `future`](https://github.com/MojoKata/MoolaKata/issues?q=is%3Aissue+is%3Aopen+label%3Afuture).
What MoolaKata does not do is
[closed issues labeled `no`](https://github.com/MojoKata/MoolaKata/issues?q=is%3Aissue+label%3Ano).
A section cites one as `[G#n]`, `[F#n]` or `[NO#n]`, linked to the issue.

## Open questions

What waits on a decision ([questions.md](questions.md)), each ranked High, Med or Low. None is
open. A new question takes the next id after Q30.

## Also here

- [Open questions](questions.md): what waits on a decision, listed above.
- [Rejected ideas](rejected-ideas.md): ideas weighed and turned down, with the reason.

# R1. Decisions

The rulings the rest of the requirements apply.

1. **The stack** (S17): a Python server (FastAPI under Hypercorn), SQLite through
   **SQLAlchemy** with **Alembic** migrations, and a browser app with **no build step** (Preact,
   HTM, @preact/signals, preact-iso, vendored and pinned, loaded as plain ES modules under a
   strict CSP). There is **no Node.js anywhere**. Deno type-checks and lints, and Playwright for
   Python runs the browser tests.
2. **A single-page app at `/ui`**, dark-mode first, in one frame: a collapsible
   sidebar, the signed-in user at its foot, the theme button, a DEV pill in dev mode and an
   update pill. It is built for desktop browsers: Chromium's latest release always fully
   supported, Firefox's and Safari's generally, with reasonable effort (S12.21). Phones will get
   a separate, focused PWA later, not the whole web app (S12.8, [F#571](https://github.com/MojoKata/MoolaKata/issues/571)).
3. **Context-sensitive help on every screen**: the F1 help pane, with one Markdown guide per
   screen or panel that follows the focused field (S12.7). A test fails when a field has
   no heading in its guide.
4. **A clickable mockup** in `docs/mockups/`, opened from disk. It shows every screen and
   dialog on sample data, and its MOCK pill drives it (S12.9).
5. **A dev mode, `moolakata dev`**, runs the whole server from a checkout as the current user.
   It uses a self-signed certificate, writes emails to a folder, uses canned price feeds and
   seed data, and keeps every rule as strict as production but the recovery phrase, which a
   dev server keeps in a file of its own so it unlocks itself (S17.7).
6. **Users, groups, invitations, sign-up approval, two-step sign-in and deactivation** (S10.1).
   An admin's extra powers are managing users and groups and the server's Settings. **Admins
   are trusted operators**: the app keeps other users' money off their screens unless it is
   shared with them, but cannot keep out someone who holds the recovery phrase and the host
   (S10.2).
7. **Users own accounts.** Any user can create accounts, portfolios and the other shareable
   kinds (eight in all, S10.3) and share them with users or groups, **read** or **write** (S10).
8. **Linked servers.** Two MoolaKata servers on different LANs can be linked. A link carries
   **read-only** shares of any of the eight shareable kinds (S10.3), each to named people on
   the other server, and the gift plans that name them as readers (S7.8.5), both ways, and is
   never **write** (S11).
9. **Money is never a float.** Amounts and quantities are decimals end to end: `Decimal` in
   Python, exact number literals in JSON (S13.8.2.1), and integers or decimal text in SQLite
   (S14.3).
10. **Prices are delayed, never live.** MoolaKata is not a trading app. It reads end-of-day
    closes from free sources, through pluggable **price sources** (S4).
11. **Read-only by construction toward institutions.** MoolaKata never moves money, places an
    order or signs a transaction. It never stores a self-custody wallet's private key or seed
    phrase, only public addresses or extended public keys (S1.6).
12. **Documents are files on the server**, PDF or image, uploaded from the browser, each of
    one kind (a receipt, a statement, a contract, …), and attached to transactions, accounts,
    people, tax items or nothing (S9).
13. **Everything the server stores is encrypted at rest**: the database
    (SQLCipher), the document files, and each secret on its own. All of it opens with one
    **master key**, which is a **12-word recovery phrase** that is never stored anywhere: a new
    server's welcome shows it once to its first admin, who writes it down, and after every
    start the server is locked until an admin enters the phrase, on its locked screen or on the
    host (S15.4). There is no key file, no separate keys process, and **no Vault
    or other external key service** (S15.2).
14. **Charts: Apache ECharts**, vendored and loaded only by the screens that draw charts
    (S17.4).
15. **The code lives in `web/`**: `web/ui` (the browser app) and `web/server` (the Python
    package `moolakata`). The docs are in `docs/` (S17.1).
16. **MoolaKata informs and does not advise.** Tax reports, projections and gain/loss figures
    are worksheets for the user or their preparer. They are not tax, legal or investment
    advice, and the screens say so where it matters (S8.18).
17. **Receipts are read on the server with RapidOCR**: open source, CPU
    only, models shipped with the app, run as a sandboxed background job. Results are
    suggestions the user confirms (S9.8).
18. **What a link brings in is kept apart and encrypted**. Each link's shared data lives in its own **linked copy**: a SQLCipher
    database plus one encrypted file per document, in a folder of its own, never in the main
    database. It opens with the copy's own **access key**, 12 generated words that the
    receiving household keeps in its password manager, never with the master key. The key
    protects the copy at rest; who sees what is decided by the owner's shares. The copy
    keeps syncing while it is locked, and its key is released after an hour unused by
    default (S11.9, S16.9).
    It is drawn by a worker running the source's own release, so the two servers needn't run
    the same one (S11.10).
19. **Beyond investments**: MoolaKata also covers **529 plans** (S1.8),
    **mortgages and other loans** with payoff and overpayment projections (S1.9, S6.10),
    **physical assets** such as precious metals, collectibles, property and vehicles, with
    notes, purchase dates and cost basis (S1.10), **gifts** to the people in a user's life
    for their birthdays, anniversaries and holidays (S7.7, S7.8), and **charitable giving**
    against a target set as a percentage of income (S7.9).
20. **Schema conventions**: tables are declared with SQLAlchemy Core,
    with no logic beside them, and mapped onto plain dataclasses (S14.1). Table names are
    singular and capitalized, field names camelCase, and primary keys a short prefix plus a
    Crockford-encoded UUIDv7, such as `User_01k7ab4vstfggspkjt3my8wzr2`.
    [`schema.md`](schema.md) holds the conventions and the list of prefixes.
21. **Taxes are kept in tax books**: one per user, or married couple,
    and year. A tax book holds the documents received and one **filing** per return
    (federal, state, local), each with the forms as filed, the tax authority's letters and
    any amendment. Another user can be given write access to help prepare it (S8.14).
    MoolaKata still prepares worksheets only and never files.
22. **Owners choose people on other servers**. Linked servers exchange their lists of active
    users, so an owner shares any of the eight shareable kinds (account, portfolio, budget,
    giving plan, tax book, projection, person, document) with named people on another server, as they do
    with people on their own (S10.3), and a gift plan's givers name its readers there
    (S7.8.5). What a household shares is shown in a **window of its own**, never mixed with
    this household's data (S12.10). This suits household
    servers; a server for more than a household would need users to opt in to being listed
    (out of scope: [NO#598](https://github.com/MojoKata/MoolaKata/issues/598)).
23. **US dollars only.** Every account, price, total and report is in USD. There are no
    foreign accounts and no currency conversion (S4.8, out of scope: [NO#585](https://github.com/MojoKata/MoolaKata/issues/585)).
24. **Records are soft-deleted.** Deleting marks a record deleted, with when and by whom, and
    a view per table works out whether it is deleted through what it belongs to. The few
    exceptions are listed in [`schema.md`](schema.md) (S14.1.5).
25. **Alerts** tell people when something needs them, above all admins when a source has
    failed for longer than the alert threshold, 48 hours by default (S16.16). They show as a
    live count on the **Alerts** screen, and each user chooses to be emailed each one, a daily
    summary, or nothing (S12.11).
26. **Account data comes from files the user brings.** Bank, card, brokerage and exchange
    accounts are kept current from files: OFX/QFX and CSV downloads, PDF statements, and
    photos of statements read on the server. There is no bank-aggregation service (S1.3,
    [rejected ideas](rejected-ideas.md)); the household's own MoolaKata Connector fetches
    such files for the accounts whose owners turn its sync on (S18). **Bitcoin** is the one chain watched, through a public explorer or the household's
    own node; other coins and exchanges' APIs come later (S1.5, S1.6, [F#570](https://github.com/MojoKata/MoolaKata/issues/570)).
27. **MoolaKata Courier makes the calls out.** The server, which holds the household's data,
    reaches only its linked servers and **MoolaKata Courier**, a service of its own beside it
    that fetches prices, reads bitcoin wallets, sends email and downloads a linked server's
    release, holds the credentials those calls need in a SQLCipher store whose key the server
    hands it at its unlock, and parses every answer into a plain shape the server checks
    (S19). The Connector keeps institutions' credentials alone (S18).

# R2. Terminology

1. **Institution:** a bank, broker, exchange, plan administrator or blockchain that holds the
   money. It is a label on an account, not an entity with credentials.
2. **Account:** one place money is held, owned by one user: a checking account, a brokerage
   account, a Roth IRA, a Coinbase account, a Bitcoin wallet. Every account has an **account
   type** (S1.1) that decides its fields, tax treatment and screens.
3. **Holding:** what an account holds of one **instrument** (cash, a stock, a fund, a coin, an
   option contract) at a point in time: its quantity, cost basis and value.
4. **Instrument:** a thing with a price, such as `AAPL`, `VTI`, `BTC`, or `AAPL 2026-12-18
   250 C`. Cash is an instrument with a price of $1.
5. **Lot:** one acquisition of an instrument: date, quantity, cost, and what remains open.
   Gains, holding periods and wash sales are computed per lot.
6. **Transaction:** one dated movement in an account: deposit, withdrawal, purchase, sale,
   dividend, interest, fee, transfer, option open, close, expiry, assignment or exercise. A
   bank transaction has a payee and a budget **category**.
7. **Position:** an instrument held in an account, followed from **open** to **closed**, with
   its realized and unrealized gain or loss. Options are positions (S3).
8. **Portfolio:** a named set of accounts (S5), owned by one user and
   charted as one. *All my accounts* is everyone's implicit first portfolio.
9. **Share:** a grant of one item, of the eight kinds of S10.3, to a user, a group or named
   users of a linked server, at a **level**: `read` or `write` (S10). A share to a linked
   server's users is always `read`.
10. **Linked server (peer):** another MoolaKata server this one has a **link** with (S11).
    What a link brings in is kept in that link's **linked copy**, encrypted under its own
    **access key**: 12 generated words that the receiving household keeps. The copy is
    **locked** until someone it shares with enters the words, and locks again after an hour
    unused by default. It is shown in its own **linked household** window (S11.9, S12.10).
11. **Price source:** an integration that supplies daily prices for one or more instrument
    classes (S4), fetched by its **provider** in MoolaKata Courier (S19.7.1).
12. **Projection:** how money will grow toward a goal (retirement, education or a savings
    target), from contributions, returns and withdrawals over time. An **active** projection
    is the plan being followed, tracked against its baseline (S6).
13. **Budget:** planned amounts per category over chosen accounts, compared month by month
    with the actual transactions, by its **method**: **tracking** or **envelope**. A user
    follows one **active** budget; the others are **scenarios**. A **reserve** is a plan
    line saving toward a **target**; a **move** puts money from one category to another for
    a month (S7).
14. **Document:** an uploaded file (PDF, JPEG, PNG, HEIC, WebP) of one kind, with a date,
    an amount and links to what it supports (S9). A **receipt** is a document of kind
    receipt, the one kind read for its fields and lines (S9.8, S9.9). A **filed** document
    is kept on its own, attached to nothing and out of the inbox (S9.10).
15. **Tax book:** the tax records of one user, or of a married couple filing jointly, for one
    **tax year** (a calendar year): the tax documents they received (W-2s, 1099s), and a
    **filing** per return (federal, state or local) with the forms as filed and what the tax
    authority sent back (S8.14–S8.17). The Taxes screen shows one tax book at a time.
16. **Loan:** a liability account with terms (principal, rate, term, payment) from which
    MoolaKata computes an **amortization schedule**. A **mortgage** is a loan secured by a
    property. An **overpayment** is principal paid beyond the schedule (S1.9).
17. **Physical asset:** a thing of value that is not a security: precious metals,
    collectibles, property, a vehicle. A physical-asset account holds **items**, each with
    its own purchase date, cost basis, valuations and notes (S1.10).
18. **Person:** someone in the household's life: every user is one, and so are children,
    parents and friends who never sign in. A person has a name, sex, birth date and
    **relationships** with other people, from which the family tree is worked out (S10.10).
    A person can be a 529 plan's beneficiary (S1.8).
19. **Gift:** something given to (or received from) a person for an occasion, from idea to
    given, with its cost (S7.8). A **gift plan** is for one occasion: its **givers** (users
    planning together) plan gifts for its **receivers** (the people it is for) against its
    budget (S7.7); a gift is made within a plan or directly to people (S7.8.1). **Giving** means charitable donations, tracked against a
    **giving target** (S7.9).
20. **Words not used:** *Wallet* for anything but a self-custody crypto wallet. *Asset* on
    its own for a security: the UI says holding or instrument, and keeps *asset* for
    *physical asset* (term 17). *Trade* as an entity: a trade is a pair of
    transactions on a position. An **option trade** (S3.9.1) is a position's run from its
    first contract opened to none open: a view of its transactions, not a stored record.
21. **MoolaKata Connector (the connector):** the second service that holds institutions'
    credentials in a vault MoolaKata can't open, fetches with its drivers, and pushes what they
    fetch into MoolaKata's import (S18). It is **paired** with one MoolaKata server.
22. **Driver:** the part of the connector for one institution, which fetches from it (Schwab,
    OFX Direct Connect).
23. **Connection:** one sign-in at one institution, kept by the connector and owned by the
    user whose sign-in it is; an account's sync names a Connection and the institution
    account it is (S18.6).
24. **Relationship:** a dated link between two people: *spouse*, *couple*, *child*,
    *friend*, *colleague* or *family* (S10.10.4).
25. **Strategy:** option legs, and shares, held together as one (a covered call, an iron
    condor), with its combined P/L, max profit and loss and capital at risk; a label over the
    lots, which keep their own gains (S3.5).
26. **Action key, status key, sealing key:** the connector's three key pairs, made at
    pairing. The action key signs its calls and is kept in its vault; the status key sits
    beside the vault and signs only a report that the connector is locked, and `unpaired`; the
    sealing key is what a browser encrypts a credential to (a **sealed box**), its public half
    held by MoolaKata and its private half kept in the vault (S18.4.5).
27. **Backup:** a copy of the data kept to restore from, and making one (**Backup Now**).
    "Back up" is only a direction (back up a level).
28. **MoolaKata Courier (Courier):** the service beside the server that makes its calls to the
    internet: price sources, the bitcoin explorer or node, the SMTP server and GitHub for a
    linked server's release. It keeps their credentials in its **store**, a SQLCipher
    database that opens with a key the server hands it, and answers each **job** in one plain
    shape the server checks (S19). It is **paired** with one MoolaKata server.

# R3. Design principles

1. **One server, on the household's own LAN.** All data stays on hardware its users control.
   The server reaches only its linked servers and MoolaKata Courier (S13.5). Courier, a
   service beside it, reaches the price sources, the bitcoin explorer or node, the SMTP
   server, and GitHub for a linked server's release (S11.10.2), each one an admin set up in
   Settings, and each host it reaches is listed in Settings › Courier (S19.9). The MoolaKata
   Connector, a second service, calls the institutions its Connections name, each
   Connection's host shown in Settings › Connector (S18). No other call goes out.
2. **The ledger is the truth.** Holdings, balances, positions, gains and charts are derived
   from transactions and lots. A **balance snapshot** may stand in for history where none is
   available, such as an opening balance or a 401(k) statement, and it is marked as such.
3. **Exact arithmetic.** Decimals everywhere, with rounding only at display or where the tax
   rules say to round (S14.3).
4. **Least privilege in sharing.** A share grants one item, at one level, to whom it names. It
   is never re-shared. Revoking it ends access on the next request, and on a linked server at
   its next exchange (S11.4).
5. **Safe defaults.** A new account is shared with no one. A new link carries nothing until
   something is shared with it. Price sources and the bitcoin explorer are off until
   configured.
6. **Never hold the keys to the money.** There are no private keys, seed phrases or trading
   permissions, and MoolaKata itself holds no credentials for a bank or an exchange: the
   sign-ins the MoolaKata Connector keeps live only in its own vault, which MoolaKata can
   neither open nor ask for (S18.2).
7. **One store, live on the next request.** There are no caches between the database and a
   request, so a change (a share revoked, a rule edited) applies to the very next one. A record
   is validated as a whole when saved, every change is saved explicitly, and a refusal names
   the field and the reason, which the UI shows at that field.
8. **Audit names fields, never values.** Activity says "Jane changed the
   category of 3 transactions", and amounts stay out of the log.
9. **The contract is generated.** OpenAPI comes from the routes, the UI's JSDoc types come
   from it, and a check fails on drift (S17.5).
10. **History reads as it was.** Past figures are left as they were, so they are recognized
    when looked back on. A record that is **closed** (an account closed, an item sold, a loan
    paid off) changes what comes after the day it closed, never what came before: past budget
    months, returns and taxes keep it, shown by its name and marked *(closed)*. **Deleting**
    is a correction, not a close: the record, and what is deleted with it (an account's
    transactions), leave every figure, past included, and a reviewed month or a filed year
    they change is flagged. A record that only names a deleted one keeps it, marked
    *(deleted)*: a gift keeps a deleted person (`schema.md` §6).
11. **Input means what it says.** A value that looks wrong (a blank, 0, one out of range) is
    refused, never taken to mean all, none or the default. Every rejection, a field's refusal
    or any other (a file that cannot be read, a session that has expired), says what is wrong
    and what is needed, never only what is wanted, in one of two forms. **At its field** a
    refusal speaks of the value, its subject first, and says what a correct one is, since the
    label is beside it: *Value must be a whole number*, *Value must have at most 2 places*,
    *Address must start with https://*; for a relation between values, on the one to change
    (*End date must be on or after the start date*). Away from its field (the info bar, a
    toast, a row's problem) the field's label is its subject (*Trust address must be a git
    repository root URL (ending in .git)*), never a suffix (S12.15.4). **An action** that
    failed or was refused before it started says *thing state: cause (remedy)*: *Type not
    changed: an account keeps its type*, *Upload not finished: it has expired (choose the file
    again)*, the remedy left out where there is none, never a filler such as *(try again
    later)*. It is read whole, as the person sees it, and says plainly why: one statement, with
    no period, its object named before any pronoun refers to it (*Line not removed: it is part
    of the split of Whole Foods, Mar 3*, never *Cannot remove it: …*). A blank or missing value
    is checked first, and that is its one problem: *Value is required*, or, where the value is
    needed only sometimes and the screen does not show why, with what needs it (*Note is
    required to explain a balance adjustment*); a field shown only under its condition says
    *Note is required*. A value given is checked for every problem it has, and each is said
    (*Name must be at most 60 characters* and *Name must not have ›*, both). A limit is named,
    as the field declares it, never what the value is over (*Value must be at least 3*, *Value
    must be at most 500 characters*). A refusal names what is accepted, a character it does not
    take by the ones it does (*Value must have only digits and .*), and never names the
    product. A save that sends a field its chosen kind doesn't have is refused at that field
    (*Field must be one of the kind chosen*), never taken and dropped, and a dialog clears such a field when its kind is switched, so
    switching never trips the refusal. A field with such a value offers it
    as a control that fills the field in, saved like anything typed: inside the field, at its
    end, **×** clears it (shown while it holds something) and leaves the focus in it, set after
    the value and any unit (*30 days ×*) and just left of the field's other controls (a
    password's eye, a list's chevron, a count's step chevrons), never over one; under it, at its right with a small
    gap, a row of small words that read as links, a dot between each, in lower case:
    **min** fills in the least, **default** puts back its default, **max** (an amount) or
    **all** (a count) fills in the most, each named with the value (*Min: $0.00*, *Use the
    default: 30 days*, *All: 2 contracts*), which is its tooltip. Each is a button reached by
    keyboard; while the field already holds its value it is grayed out, and stays in its
    place; a click on one fills the field in and leaves the focus in it. Each kind of value has its own input (S12.18), which takes only that kind's
    characters: a key or a paste outside them is not taken, and the field is marked. What is
    typed is checked when the field is left and at Save, never while it is being typed: a value
    that doesn't read, is past the field's bounds (or not whole, for a count) or past a bound
    another field sets is **marked**, a red border and a tooltip saying why, and any change to
    the field clears the mark. Bounds are words, not icons: an arrow to a line reads as upload
    or download. A blank that is refused is refused when saved, never while the field is being
    chosen or filled. A placeholder says what a blank means, on a field where a blank means
    something (*any*, *none*, *for ever*, *no limit*); where it means nothing, a placeholder may
    give an example of a format or a syntax, marked as one (*ex: 192.168.1.20*, *ex: 1d 4h*), so
    it never reads as a value a blank gets. A plain example (a name, a number), the label again
    or a prompt is no placeholder; a field with no label (a search, a table's cell) keeps one
    naming what it holds.
12. **The screen shows; the guide explains.** Fixed words that explain (what a field is for,
    its units, syntax, limits and implications; what a dialog, a card or a section does) are in
    the guide (S12.7.4), under the heading of what they explain, never on the screen. The
    screen keeps labels, what a blank means (as the placeholder), values the person or the
    server set (*Due Apr 15, 2027*, *Its header shows ••4417*), the page's state (S12.19), and
    a warning of what an action will do, cut to its consequence (*No backup is made first.*).
    Words that explain a value in its situation (why it is so, here) are its field's tooltip,
    never a line on the screen: Keep's on a document says how long its file is kept and what
    sets it (S14.10.3). A warning that matters as the person acts shows by its field only while
    it applies: *A written acknowledgment is needed* once a single gift is $250 or more,
    *Marked basis missing until you add it* while a lot moved in has no cost, *Expires Dec
    2026* by a document's Keep within 90 days of its file's expiry.
13. **Text case.** Title Case for buttons, column, panel and card headers, page headings,
    dialog titles, tabs, the navigation, Settings sections and menu items; Sentence case for
    links, field labels, switch and checkbox labels, a list's choices, placeholders, hints,
    tooltips, toasts, messages and pills. What a control looks like sets its words, whatever
    it is underneath. One that **looks like a button** (a button, a link drawn as one, a
    dialog's **Save**) presents an action: it reads as a command, a verb or a verb and its
    noun, in Title Case and with no article (*Attach…*, *Send Test Email*, *Add
    Donation*). One that **looks like a link** (a link, a button drawn as one) is in sentence
    case, its words freer (*Back to the dashboard*); a screen's name in it keeps its capitals
    (*Change it in Projections*). A dropdown menu's items may keep an article (*Add a
    person…*), and so may the name a screen reader hears. Title
    Case is Chicago's: articles, coordinating conjunctions, prepositions and *as* are lowercase
    unless first or last, or first after a colon, a dot (·) or a chevron (›); a word that
    belongs to its verb is capitalized (*Sign In*, *Tick Off against Statement*); each part
    of a hyphenated word follows the rule but after a prefix (*Two-Step Sign-In*,
    *Re-encrypt Now*); acronyms and names stay as written (*Schwab*, *IRA*). Words are
    changed to the case and no further: a header that reads as a phrase keeps its words. A list
    row's name is in the text's own weight and full color, standing out only from the row's
    other parts, which are dimmed, never competing with its card's heading; one style in the kit
    draws every such row.
14. **Private and inactive keep people out of new choices, never out of records.** A private
    person, or an inactive user, is left out of every list and choice that offers people for
    something new (pickers, the household's people list, suggestions), and a save that names
    one of them anew is refused at that person's field. A record that already refers to them
    keeps the reference: it can be read, used and saved again, and it shows their name.
    Private exists to keep everyone's lists to their own circle, not to hide that someone
    exists. Nothing else of a person not shared with the one looking is shown beyond
    their name; what a record needs of the person it names is used, never shown as their
    details (a college projection's first year of school counts from its beneficiary's birth
    date). A gift for a user is still never shown to that user, nor a gift plan they receive
    in (S7.8.5).
15. **The product does not speak of itself.** No words the app shows name MoolaKata as a
    speaker or a subject: a refusal, an alert's title and text, a status line, a notice, a
    dialog, a pill, a tooltip, Activity's words, a guide and its examples, the connector's and
    Courier's pages and what their commands print. Each says what acts (*this server*, *your
    server*, *the connector*, *Courier*) or what it is: a release is *Version 1.6.0*, never the
    name and the number. The name stays where it names the product as a thing: the browser
    tab's title and the brand beside the logo, the welcome's **Welcome to MoolaKata**, a file,
    command, image, package or repository name, an address, a protocol's field for a
    program's name (an HTTP client's, an MCP server's), a file it writes for others that names
    the program that made it (a TXF's, a Form 8949 CSV's first line, a tax summary's byline),
    and each email's sender and subject, which starts *MoolaKata ·* (S19.7.3). A test reads
    every such word and keeps each exception with its reason.
16. **No contractions.** Every word MoolaKata writes for a person to read is written out whole:
    *cannot*, *is not*, *does not*, *it is*, never the short forms. That holds for the server's,
    the connector's and Courier's words, the browser's, the help guides, the mockup, the
    requirements' quoted words and what our scripts print. A test reads them all, and lists each
    word from outside (a standard's, another program's) that keeps its own form, with its reason.
