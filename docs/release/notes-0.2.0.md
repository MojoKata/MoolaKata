For testers. A new install follows [docs/DEPLOY.md](https://github.com/MojoKata/MoolaKata/blob/v0.2.0/docs/DEPLOY.md).
0.2.0 is the first published release.

## Before you upgrade

0.1.0 was withdrawn; 0.2.0 is a new install.

## What's new

0.2.0 is the first release with **MoolaKata Courier** (S19), the service beside the server
that makes its calls to the internet, holds their credentials in a store of its own and parses
every answer: prices, the bitcoin explorer or node, mail from an outbox (at most 200 a day,
fewer if Settings › Email says so), and linked servers' releases. Installed together, the two
pair by themselves; the server can then have its own route out cut (DEPLOY.md §9.3).

Linked servers' copies are drawn by a sandboxed **worker of the source's own release**,
installed from that release's attested **bundle**, one per architecture, which the release
attaches beside its install files. A server downloads them through Courier, or an admin
uploads one with **Upload Release…** in Settings › Linked Servers.

Beside those: every list on one data grid with filters, kept state and icon-only row actions;
receipts read line by line; Budgets › Review covers an overspent line; assumptions kept as
named sets; Taxes › Income by payer; tags public or private with a color; a link that sends
what changed, part by part; every refusal says what is wrong and what is needed; US English
and no contractions throughout; the first hardening sweep (H1), its mutation round and the
bugs it found fixed.

### Retirement taxes and RMDs

- A retirement projection keeps taxable, tax-deferred and tax-free money apart, takes each
  year's RMDs first and meets each need after tax. Its chart shows *Taxes on withdrawals and
  RMDs (median, today's dollars)*, from the first withdrawal or RMD.
- Each tax year ships its own RMD rules, as the law had them that year: the age RMDs start by
  birth date (70½ through 2019; then 72, 73 or 75 by birth year) and its life-expectancy
  table, so a past year's tax book reads its own year's law. 2020's RMDs are waived (the CARES
  Act), and its tax book says so where one would have been due. Each is a figure in
  **Settings › Tax Tables**, corrected there like the others.
- Contributions are an amount per bucket (taxable, tax-deferred, tax-free); a couple's
  tax-deferred contribution and typed tax-deferred amount say whose they are.
- Other income has a **Taxed** share on each row, typed before tax: **Add Income** offers
  Social Security (85%), Pension (100%) and Other Income (100%).
- A 401(k), 403(b) or 457(b) can hold a Roth part.
- A metals item counts by its own cost basis; a holding whose basis is not known counts as all
  gain, and an account owned by neither person counts with the first person's RMDs, each
  named under the chart.

### Messages that say what to change

- A value that is wrong is marked at its field and says what a right one looks like ("Value
  must be at most 10", "Name is required"); every problem is shown at once. An action that
  fails or is refused says what, why, and what can be done about it ("Category not deleted: it
  is in use (an admin can merge it into another category)"). Courier's and the Connector's
  refusals speak the same way, and a linked window's notices say what to do about them.
- A save that needs answers first asks its questions one at a time, each its own dialog.
- Durations read in words ("1 hour 30 minutes"), and a duration field takes them as people
  type them: "90m", "1 hr 30 min", "2 weeks, 3 days".
- Alerts and Activity's entries are worded the same way.
- A screen, tab, dialog or menu that could not load (a dropped connection) says so in its
  place, with **Reload**.
- An account's tabs load when opened, so its page opens sooner.
- "Today" is the user's own, in their time zone: a filing, an account's closing date or a
  balance's date later than that is refused.

### People

- A person has one birth date, optional, and **Notes** of their own, in Profile, the person
  dialog and their page.

### The glide path ([#671](https://github.com/MojoKata/MoolaKata/issues/671))

A projection's mix can move over its run. **Mix over Time**, in its Inputs, takes up to ten
points, each a date or a person's age and the mix wanted then: the mix moves evenly from
today's holdings to each point in turn, and the last one holds after it. Each year grows by
its mix, in the projection and in every Monte Carlo run. A **Mix by Year** chart shows the
path, each point marked on it and on the range of outcomes.

### Past years' returns ([#673](https://github.com/MojoKata/MoolaKata/issues/673))

Monte Carlo can draw whole past years. With **Draw Returns** set to *from past years* (in an
assumption set, or a projection's own Assumptions), each year of each run takes one year from
a **Span of Years** within 1928 to 2025, the same year for every class, so stocks, bonds,
cash, real estate and gold move together as they did. **Settings › Past Returns** lists the
yearly returns, read only, with their source (Aswath Damodaran's historical returns, NYU
Stern) and the date they were taken. International stocks ship no past years and draw from
the assumptions; crypto follows its bitcoin model; the notes under the chart say which.

### The base image
`python:3.14-slim-bookworm` moved to Docker Hub's build of 2026-12-19 (sha256:4d84f2ac464f…):
Python 3.14.8 → 3.14.11, and 24 Debian packages, among them OpenSSL (`libssl3`, `openssl`
3.0.22-1~deb12u1 → 3.0.22-1~deb12u2), glibc (`libc6` 2.36-9+deb12u14 → 2.36-9+deb12u15),
`zlib1g` (1:1.2.13.dfsg-1 → 1:1.2.13.dfsg-1+deb12u1), `libzstd1`, util-linux and its
libraries (2.38.1-5+deb12u4), PAM (1.5.2-6+deb12u3), `login` and `passwd`
(1:4.13.1+dfsg1-0+deb12u1), `apt` (2.6.2), `ca-certificates` (20250419~deb12u2) and `tzdata`
(2026f).

### Every pull request since 0.1.0

- A screen builds no sentences of its own, a percent takes places, and the first screen may reach 180 KB (5 of 5) (#1082)
- A linked window's notices say what to do, durations read in English and parse as people type them, and a linked copy's worker starts from its bundle (4 of 5) (#1081)
- Every program's words come from one message file, the browser's generated from it, and tests read codes, never a log's words (3 of 5) (#1080)
- A person has one birth date and notes, alerts quote by code, and the server, Courier and the Connector speak only to their own release (2 of 5) (#1079)
- A screen's first paint may reach 300 KB, the 73 and 75 RMD ages cite the IRS's 2024 rules, and the mockup draws the RMD card (1 of 5) (#1078)
- Release 0.2.0: the version, the documents checked against what changed, and the past returns matched to their source (15 of 15) (#1077)
- The stack's unreached lines are tested, a save's question is asked once, and a screen whose module didn't load says so (14 of 15) (#1076)
- Each tax year ships its own RMD rules, and says whether its RMDs are waived, as 2020's were (13 of 15) (#1075)
- Every message code takes its kind's shape, agents' new formatter in all four copies, and the account page's tabs load when opened (12 of 15) (#1074)
- A filing dated in the future is refused, Activity's filter finds a retired kind by its words, and two flaky tests are fixed at their cause (11 of 14) (#1073)
- A save's questions are asked one dialog each and answered by code, and the browser's refusals and notes come from its table (10 of 14) (#1072)
- Courier refuses with one code per problem and the Connector reports its states as codes and values, their pages from their own tables (9 of 14) (#1071)
- An email's every sentence comes from Courier's table, and a stored message keeps its code, values and the words made when it was stored (8 of 14) (#1070)
- The server's last errors that carried words are codes and values, and durations and percents are typed values (7 of 14) (#1069)
- An import's, a document's and a link's errors are codes and values, and a stored message keeps its code, values and words (6 of 13) (#1068)
- Courier and the Connector speak from their own tables, amounts in sentences are drawn from parts, and an alert's words are made when it is read (5 of 13) (#1067)
- Every message speaks of its value or its action, as the field and action forms say, each problem its own code (4 of 8) (#1065)
- Monte Carlo can draw whole past years, 1928 to 2025, so asset classes move together (3 of 6) (#1064)
- A projection's mix moves over its run as the user describes it, from today's holdings point by point (2 of 6) (#1063)
- RMD rules are corrected in Settings, contributions and other income are taxed by bucket, and a live stream ends when its browser leaves (1 of 6) (#1062)
- Every message's words come from one table by its code, made in one place, the call sites naming a code and its values (3 of 3) (#1059)
- HTTP/2 keeps a connection through any number of cancelled streams (hypercorn 0.19.2), and each browser test owns the records it names (2 of 3) (#1058)
- A retirement projection keeps taxable, tax-deferred and tax-free money apart, takes RMDs first and meets each need after tax (1 of 3) (#1057)
- A receipt offers an item's cost, a document names everyone it is about across a link, buttons say Attach…, and the first paint is budgeted per part (#1055)
- agents/ at agents#49's rules for messages, the browsers in two tiers, and no contractions as R3.16 (#1052)
- Every list's actions are row actions, a route's first paint loads only what it draws, and a password change holds every tab's requests (7 of 7) (#1050)
- coworker/ at protocol 5.0, the machine's install, so its calls pass the handshake again (#1049)
- Tests reach the stack's changed lines no test reached, and a linked window's alert toast reads this server's alerts (6 of 7) (#1048)
- Every kept file is a document of a kind, filed or attached, shared by kind, with an Everyone group (5 of 6) (#1047)
- Courier's mail is its own templates with the server checking a shared schema, kept mail lives in the outbox, and its stores soft-delete (4 of 6) (#1046)
- A row's actions are icon-only buttons in a fixed last column, off with why, in every grid and list (3 of 6) (#1045)
- Uploads go into the release repository, a copy shows (uploaded) or (missing), and a build id is the same on every architecture (2 of 6) (#1043)
- An IPv6 client counts as one address, Courier's folder is shared only when mounted, and mockup-link follows a shortcut run (1 of 4) (#1042)
- agents/ at agents#45: a stack's questions wait in a list, every later PR stacks, and main goes into the next PR at once (#1041)
- The TrueNAS lab is a project command: web/dev.sh truenas-lab (#1040)
- Tests reach the walk series' changed lines no test reached, and an alert digest's entry refusal says whose it is (8 of 8) (#1039)
- No message names the product, but for the tab titles, the welcome and email subjects; a test holds it (7 of 8) (#1038)
- MoolaKata reaches IPv4 only, trying each address in turn, so Courier pairs on TrueNAS; the catalog apps pass TrueNAS's tools (6 of 8) (#1037)
- Every email is one of Courier's own templates, and Settings › Email can lower the daily cap (5 of 7) (#1036)
- Uploaded releases are an offline repository, each known by its build, and a copy is drawn by its source's build (4 of 7) (#1035)
- Courier pairs by itself beside the server, and on a page of its own when installed apart (3 of 7) (#1034)
- The Connector's vault and Courier's store follow the schema's names and ids, and a price key's shape is checked in Courier (2 of 7) (#1033)
- Courier's and the Connector's documents live in their own folders (1 of 7) (#1032)
- Tests reach the Courier series' changed lines no test reached, and an explorer address IDNA refuses is refused, not a 500 (9 of 9) (#1031)
- Mail goes through Courier from an outbox, at most 200 a day (6 of 9) (#1030)
- Prices come through Courier: its providers fetch, the server checks and stores (4 of 9) (#1029)
- The bitcoin explorer or node is read through Courier; only addresses leave the server (5 of 9) (#1028)
- Release bundles come through Courier, and Upload Release… takes a published release or a dev build (7 of 9) (#1027)
- MoolaKata Courier in deployment: its image, the compose files, the TrueNAS apps, smoke and release (8 of 9) (#1026)
- MoolaKata Courier's core, its store and its pairing with the server (2 of 9) (#1025)
- The Connector's vault is a SQLCipher database, its key derived from the words (3 of 9) (#1024)
- MoolaKata Courier and Upload Release…: the requirements (1 of 9) (#1023)
- A household's own receipt's associated data is its fields each length-prefixed, as a linked file's is (S11.9.6.3) (#1022)
- A code per problem, labels that match words not function words, Birthday's problems one by one, staged files named from their id, the Connector's acknowledgment, and no contractions in the scripts (#1021)
- Tests reach the stack's changed lines no test reached: the linked sync's worker, window, parts and files, and a stand-in lot (#1020)
- No contractions anywhere in MoolaKata's text, and a test holds it (#1019)
- A linked copy's receiving server only checks, keeps the registry and stages; its worker opens, applies and serves everything, files included (#975) (#1018)
- Every rejection names its problem with its object first, a value's every problem is said, and a refusal away from its field names it (#999) (#1017)
- A missing value says "This field is required.", a range names its bound, and a refusal is one statement with its object first (#999) (#1013)
- A linked copy's worker reaches only its database's folder, and an inbox full that its worker couldn't apply is said (#975) (#1012)
- A linked copy's incoming changes are applied by its release's worker, and this server reads none of the copy (#975) (#1011)
- Every refusal says what's wrong and what's needed, never the field or the product's name, and a test holds it (#999) (#1010)
- A page's files no longer wait on a database read for each request, and a screen that draws nothing names what it waited on (#998) (#1009)
- A GET never holds the write lock, "collectible" everywhere, and the spelling test fails on any British word (#1008)
- The last files in US English, and the spelling test's list empty (US English, 5 of 5) (#1007)
- The migrations folded into a new baseline, and our own names in code and the API in US English (US English, 4 of 5) (#1006)
- The requirements and documents are in US English (US English, 3 of 5) (#1005)
- What users read is in US English: screens, guides, the hand mockup and the server's messages (US English, 2 of 5) (#1004)
- A spelling test holds MoolaKata to US English, the files not yet swept listed with their counts (US English, 1 of 5) (#1003)
- The Dec 24 walk's fixes: Real estate in a neutral, links start at teal, tag creates honor their color, keys only across a link, in and out for unshared recurring, a deleted receipt leaves the gallery (#1002)
- Tests for the stack's unreached lines: a gallery's loading cards, a budget built from nothing, and the linked window's unshared accounts (#997)
- A linked budget's lists to sort and of moves are a source reader's, every month crosses, and its window chooses the month (#996)
- A shared budget, portfolio, tax book or projection names the accounts it's built from, and a linked view is what a reader at the source sees (#995)
- A budget's months are worked out in one pass over all their accounts: a cold month 4× faster, Trends 6× (#994)
- Mockup: a linked household's window its release's page couldn't draw (#993)
- One palette of twelve colors, kept by key, folded when a linked server has more (#987) (#992)
- agents bumped to d2cc8f5: agents that don't stop; lanes' worktrees and temp/ scratch ignored (#991)
- A grid's rows carry their record's id, and browser tests find rows by it (#990)
- The release workflow skips its image builds when a passing run built the same tree, as check does (#989)
- agents bumped to 1cd4ca8: the merge loop takes the next PR's tree whole, coverage gaps to a stack's top, every workflow takes the shortcut, a shared machine's rules (#988)
- Tests for the stack's unreached lines, and its dead branches removed (#986)
- Browser tests scroll to the row they look for in a shared list, and name it uniquely (#985)
- A dialog keeps the focus where it was moved, Alt+arrows at a grid's ends stay the grid's, and tests no longer collide in the shared household (#984)
- The household avatar's color is picked from the palette that reads in both themes (#970) (#983)
- A linked window's pages come from the worker's release, as its data does (#974) (#982)
- A linked copy is drawn by a sandboxed worker of its source's release, from an attested bundle; old releases drawn with a notice (#634) (#981)
- Budget totals by month, account and category serve the source's own screens and a linked copy alike (#634) (#980)
- What crosses a link, by kind: every shared kind's rows, receipts' files by changeSeq, a copy holding only what's shared, stand-ins for unshared accounts (#634) (#979)
- Link sync's core: changeSeq on what crosses, changes by have and upTo, parts read from a cursor, nothing sent until confirmed (#634) (#978)
- Tags are public or private, with a color and a padlock; New Tag, Make Public and the Tags page; the color picker button (#634) (#977)
- Link sync's decided details: progress in three bars, the release bundle, tags' color and padlock, receipts' tags, the color picker button (#634) (#976)
- Receipts are read line by line: a Lines grid, Split by Lines… and Cost from Lines… (#628) (#972)
- A reader worker that can't start logs why: its error, exit code, error output's end and how long it took (#703) (#971)
- Screens show, tooltips carry what's situational, guides explain: every secondary line swept, and the test holds it (#684) (#969)
- A screen form keeps its heading, info bar and buttons in view as it scrolls; the kit's data grid has its own class (#694) (#968)
- Budgets › Review: an overspent line is covered with Cover From…, in the month reviewed (#962) (#967)
- A 529 expense has a Year beside its date, within a year of the year paid; a blank follows the date (#892) (#966)
- Controls' words follow their look: commands without articles, links in sentence case, Yes/No questions, dialogs' Discard/Save (#963) (#965)
- The Taxes badge counts a sale with no cost basis, once a sale; the Dashboard's lots without a basis open Positions filtered to them (#964)
- A button that adds a record reads Add and its name: Add Donation, Add Payment, Add Contribution (#682) (#960)
- The navigation's badges: Transactions, Receipts and Taxes; Alerts counts its open ones (#922) (#959)
- Add Trade records stocks, ETFs and crypto as well as options; a sale's unpicked shares follow the lot method (#683) (#958)
- Linked servers' copy size survives a file gone mid-listing; a share transfer let go works the wash sales out again (#917, #952) (#957)
- The reversed reads' run on a pull request only where the server or what runs its tests changed (#956)
- CI's same-tree shortcut answered by the pr-stack skill's script in agents/ (#955)
- CI passes a pull request's run at once when a passing run tested its tree already (#954)
- Receipts attached on Transactions from those uploaded; Day, a holding's dialog and a portfolio's lots (#924, #927) (#951)
- Tax Tables one value a field; Settings › Bitcoin Models (#945) (#950)
- Taxes › Income by payer: each account's figures by box (#946) (#949)
- Assumptions kept as named sets; a projection runs on its own (#944) (#948)
- A switch the one live field; small tables and forms of records on the grid (#932, 3 of 3) (#947)
- Lists of records on the grid; receipts in blocks; long pickers and menus drawn in view (#932, 2 of 3) (#943)
- The kit's picker replaces every dropdown; menus and pickers typed down; lists without a header (#932, 1 of 2) (#942)
- The grid filters in the app: ?filter= on the server, Transactions and Activity, the other grids (#935, step 3) (#941)
- The grid's own filters in the kit: Filter and Filters in its column menu (#935, step 2) (#940)
- Grid filters in the requirements and the hand mockup (#935) (#939)
- The page rules in the app: a page's head stays, a list page's grid fills, others flow (#934) (#938)
- The grid keeps its own state; Reset and Columns in its menu; Reset State on Profile (#933) (#937)
- The page rules: a page's head stays, a list page's grid fills the window (#934, requirements and mockup) (#936)
- Strategies on the data grid, each opening to its legs (#680, step 4: 5 of 5) (#930)
- Positions' Open, Closed, Option Trades and Gains on the data grid (#680, step 4: 4 of 5) (#929)
- Holdings on the data grid, an account's and a portfolio's (#680, step 4: 3 of 4) (#928)
- Activity on the data grid; the pager gone (#680, step 4: 2 of 3) (#926)
- Transactions and an account's Transactions on the data grid (#680, step 4: 1 of 3) (#925)
- A list's result read through a cursor; the reload tool once it is out of date (#680, step 3) (#921)
- The grid's pointer and key edge cases tested; a column moved by keys keeps the keyboard (#920)
- The kit's data grid in Firefox and WebKit, and what a screen reader is given (#680, step 1) (#919)
- The kit's data grid on TanStack Table and Virtual, its requirements (S12.20) and the mockup's lists (#916)
- Setup tries each download again before failing, and never keeps one whose hash doesn't match (#914)
- A port the tests give a server is held until the run ends, so two servers starting side by side never share one (#911)
- The round's settled records: every area's surviving change caught, removed, marked or named with why (closing, 51 of 51) (#908)
- The round's last survivors are each caught by a test, removed, marked or listed with why, and three more bugs are fixed (last survivors, 50 of 51) (#907)
- The round's last survivors are each caught by a test, removed, marked or listed with why, and its last two bugs are fixed (last survivors, 49 of 50) (#902)
- A test that counts its own toasts leaves out an alert's, so a roll proposed for a strategy no longer listed passes or fails the same every run (#898)
- The guide check judges a dialog once its record is drawn, so it passes or fails the same every run (#896)
- The connector's surviving changes, and lane 27's auth, importers and keys ones, are each caught by a test, removed, marked or listed with why (connector, 48 of 50) (#894)
- A balance adjustment is in Activity, a linked change names every item's version and owner, and the round's last blanks and ties are settled (final fixes, 47 of 48) (#891)
- Every listing names a declared sorting that ends on a key (sortings, 45 of 47) (#888)
- What a record can't be, the database refuses: the shapes the area PRs listed (shapes, 44 of 47) (#887)
- A field the chosen kind doesn't have is refused at that field, everywhere (R3.11 sweep, 43 of 47) (#885)
- The round's late bugs are fixed: outside lots keep their wash-sale basis, a delete can't leave a contract both ways, a closed account takes no money, and the dialog-key test waits for its dialog (late fixes, 46 of 47) (#883)
- Every action names who did it, the server's own as System (System user, 42 of 46) (#882)
- Core's surviving changes are each caught by a test, removed, marked or listed with why, its eleven bugs are fixed and the walk's decisions done (core, 41 of 46) (#879)
- Store's surviving changes are each caught by a test, removed, marked or listed with why, its eleven bugs are fixed and one save carries one moment (store, 40 of 46) (#878)
- Taxes' surviving changes are each caught by a test, removed or listed with why, its five bugs are fixed and the walk's decisions done (taxes, 39 of 46) (#870)
- A gift plan is for one occasion, with givers and receivers, and a gift joins one only when chosen (gift plans, 37 of 46) (#869)
- The ledger area's surviving changes are each caught by a test, removed or listed with why, its four bugs are fixed and a closed account moves no money after it closed (ledger, 38 of 46) (#871)
- The link protocol describes a large change's parts by cursor again, as the H1.28 design decided (link protocol, 36 of 46) (#867)
- Links' surviving changes are each caught, removed, marked or listed with why, its thirteen bugs are fixed and the walk's eight decisions done (links, 34 of 45) (#860)
- The ui area's surviving changes are each caught by a test, removed, or listed with why, and its bugs are fixed (ui, 35 of 45) (#859)
- A changes run can put each change in a job of its own, run alone with the whole memory (tooling, 33 of 45) (#828)
- Browser tests' requests survive a dropped connection, a key waits for its dialog to listen, and every wait is 30 s (browser test resets, 32 of 44) (#804)
- S17.1's docs layout names relay/, a relay's folder on its work branch (#802)
- A gift's surviving changes are each caught by a test, removed with dead code, or listed with why, and its seven bugs are fixed (gifts, 30 of 44) (#803)
- Saved assumptions are read as saved, and a loan's schedule loses code no input reaches (projections and loans walk, 28 of 42) (#798)
- A contract is held one way at a time, in whole contracts, and a strategy proposal carries no key (options walk, 26 of 42) (#800)
- A bitcoin fee waits for its own day's price, and a transaction of unknown depth waits for a read that says 6 (bitcoin walk, 27 of 42) (#799)
- A bare keys or db command lists its commands, a tiny PDF page gets a thumbnail, and money a budget gives stays money in (small walk fixes, 29 of 42) (#797)
- A gift to a deleted organization keeps its name, and the side left of a deleted transfer pairs again (late bugs, 25 of 38) (#795)
- Long generated unions and the mockup's MOCK lists are one entry per line, so parallel PRs that add to them merge (merge-friendly lists, 20 of 38) (#791)
- A loan's surviving changes are each caught by a test, removed with dead code, or listed with why, and assumptions are saved only through their save (loans, 23 of 39) (#794)
- An option trade's closes, a contract named by id, a count's places, a lot without a basis and a strategy's zeros are each pinned by a test (#792)
- Keys' surviving changes are each caught by a test, removed with dead code, marked, or listed with why, and a welcome phrase is gone at its hour (keys, 21 of 39) (#790)
- A price's surviving changes are each caught by a test, removed with dead code, or listed with why, and a metal's past spot uses its own year's ounces (prices, 22 of 39) (#789)
- A typed reinvested dividend saves its dividend beside the buy, and a tax book counts a reinvestment's income once (taxes, 19 of 39) (#788)
- Schwab's capital gains, CSV share transfers, bad OFX splits, unnamed positions and refused statements read as the owner decided (H1.29 walk, importers) (#783)
- Auth's surviving changes are each caught by a test, removed with dead code, marked, or listed with why, and its two bugs are fixed (30 of 30, auth) (#772)
- A projection's income says whether it rises, a deleted portfolio is named, and a holding's name and symbol are read apart (H1.29 walk, projections) (#781)
- Profile lists relations and Keep's tooltip names a record in one stated order, and a user's death is an admin's to record (H1.29 walk, people and receipts) (#782)
- A wallet's surviving changes are each caught by a test, removed with dead code, or listed with why, and its three bugs are fixed (30 of 30, bitcoin) (#780)
- A donation's surviving changes are each caught by a test, removed with dead code, or listed with why, and its two bugs are fixed (30 of 30, giving) (#771)
- A projection's surviving changes are each caught by a test, removed with dead code, or listed with why, and its save refuses what it reads left out (30 of 30, projections) (#767)
- Imported files and statements read as written or are refused, and each surviving change is settled (30 of 30, importers) (#768)
- People's surviving changes are each caught by a test, removed with dead code, or listed with why, and its four bugs are fixed (30 of 30, people) (#769)
- A budget's surviving changes are each caught by a test, removed with dead code, or listed with why, and its four bugs are fixed (30 of 30, budgets) (#763)
- Receipts' surviving changes are each caught by a test, removed with dead code, or listed with why, and its three bugs are fixed (30 of 30, receipts) (#761)
- A 529's surviving changes are each caught by a test, removed with dead code, or listed with why (30 of 30, education) (#760)
- Mutation: a memory-hungry module's rest jobs run the workers its memory allows, and a worker's limit is its share of the run's (H1.29) (#757)
- Mutation: a memory-stopped change counts not run, text nothing reads isn't generated, and rest jobs plan 300 minutes (H1.29) (#715)
- Mutation: a run's stats are made once and shared, and a change runs only the tests that run its lines (H1.29, speed part 2) (#706)
- Mutation: a change's tests run catchers first, a change past its cap counts not run, and the mutate workflow runs named changes (H1.29, speed part 1) (#705)
- H1.29: the mutation round's starting records (30 of 30, part 2) (#704)
- The hardening page's headline is the sweep's gains: server coverage since the sweep began, in the key's colors, and the mutation score since the baseline (#702)
- The mutation tooling's trial runs after merge, and a full, rest or jobs run starts only on tooling main's trial passed (#701)
- The tests' parts split by CI's own recent timings, read at run time (#699)
- H1.29: mutation runs through the shared skill, in a worktree, in bulk rounds (30 of 30, part 1) (#698)
- H1.27: the browser/components sweep (29 of 30) (#693)
- H1.26: the browser/screens sweep (28 of 30) (#692)
- H1.25: the dev tooling sweep (27 of 30) (#689)
- H1.24: the requirement and document findings (26 of 30) (#688)
- H1.23: the server/connector and connector sweep (25 of 30) (#687)
- H1.22: the server/importers sweep (24 of 30) (#686)
- H1.21: the server/store sweep (23 of 30) (#685)
- H1.20: the server/taxes and server/options sweep (22 of 30) (#681)
- H1.19: the server/prices sweep (#679)
- H1.18: the server/bitcoin sweep (#678)
- H1.17: the server/ui sweep (#677)
- A note acts on the selection as drawn, even when keys come first (#676)
- H1.16: the server/receipts sweep (#674)
- H1.15: the server/projections sweep (#670)
- H1.14: the server/auth and server/keys sweep (#669)
- H1.13: the server/links sweep (what stands beside the link-sync rebuild) (#666)
- H1.12: the server/core sweep (#662)
- H1.11: gifts, giving, education and people (the sweep of their four areas) (#655)
- H1.9 follow-up: loans' settled-run survivors settled (#652)
- H1.10: budgets' figures, reserves, reviews and sharing (the server/budgets sweep) (#647)
- H1.9: loans' PMI, points and resets; an item's tabs, holding period and residence periods (#630)
- H1.28: a link sends records and what changed, read part by part, drawn by the source's own release (#633)
- H1.8: a short sale's loss is flagged, never washed; the ledger sweep (#599)
- Gaps, later work and out of scope are GitHub issues; H1.8's questions settled (#584)
- Coverage gets a ⭐ band from 95%; the coverage pages are opened in Chromium; the mockup drops its zoom (#554)
- Retire review 3's document: the code cites requirements and issues, not CR3 ids (#553)
- The hardening page reads the sweep's GitHub issues (#129)
- Coverage totals fixed at four; the user tile goes straight to Profile, which holds Sign Out (#68)
- The app's screenshots are made by CI, not committed (#66)
- CI crawls the generated mockup in two parts side by side (#62)
- The navigation keeps Activity, Alerts and the admin's screens at its foot (#65)
- Refactor test and seed data (#61)
- The app's formatting through Formats: useFormats(), the setters retired, bitcoin typed in the person's unit (#60)
- The words: Title Case where the app names things; the screen shows, the guide explains (R3.12, R3.13) (#59)
- The ui-kit: controls and theme on their own, typed as people write, with their pages (#56)
- Read personas: what you can only read is drawn read; a record opens from a pencil or an eye at its row's end (#52)
- The generated mockup built by CI, not committed: a run's artifact, and main's on Pages (#51)
- Actions shown off with their reason, never hidden; state as a line, a pill or a notice (S12.19) (#49)
- Input means what it says: typed inputs, blanks refused or named, placeholders sorted (#33) (#48)
- Find uses of a category: tours, Rules as a tab, dialogs that stack, Save in the leaving question (#47)
- Categories: who adds, renames, changes and deletes one; an admin's merge; Budgets › Categories (CR3-7, CR3-75) (#46)
- Medium findings: a statement's value stale when the next is overdue, tls mode with a given certificate, the Reconcile tab (#45)
- Medium server findings: a rule that froze the server, an invitation left working, a key taken out, Bitcoin's default source, a savings target (#44)
- The mutation baseline made again by one command, and checked for code changed since (#43)
- The CI mutation baseline: each server area's first run, 84,190 changes, none left unrun (#42)
- Mutation baseline fixes: sign_in's clients closed, the copy's root/web, jobs run again by name (#41)
- Mutation baseline on CI: every server module's first run, side by side, before the sweeps (#40)
- Hardening tracker: the path to the end of review 3's sweep, and a page to follow it (#39)
- Review 3: the walk of what was decided while away, and CR3-430 to CR3-438 (#38)
- Coworker protocol 4: the coworker/ submodule at 4.2, .coworker/deps.json, and a uv of our own (#37)
- Review 3: values, tax documents and contributions, options and returns (#32)
- Review 3: filed tax years (#31)
- Review 3: budgets' money moves, and closed vs deleted (#30)
- Review 3: an access group in the API, creation rules, and a share table per kind (#29)
- CI: shorter runs (the mockup crawl and the browser tests side by side) (#28)
- Review 3: access views for every table, then the receipt claims (#27)
- Review 3: the link claims (relinking, signed or nothing, off the event loop) and how tests cover their kinds (#26)
- Review 3: the connector claims (two keys, options from Schwab, signed or nothing) (#25)
- Review 3: the key-storage claims (keys made and rotated in the browser, re-encryption at once) (#24)
- The README links the coverage site (#23)
- The coverage report's bars, counts and totals; the site's areas open to their files (#22)
- The browser tests wait for the page to settle before moving on (#21)
- The coverage floor's slack by side: 3 for the server and connector, 20 for the browser (#20)
- Review 3: the import claims (#19)
- Milestone 11: every form edits a draft, saved through one route (#18)
- CR3-2: the plan dialogs edit a draft of the plan as stored, and saved unchanged change nothing (#17)
- Code review 3, its High fixes, and the drafts dialogs will edit through (#16)
- How a review is run (docs/REVIEW.md), and the requirements' own checks in web/check (#15)
- Milestone 10: budgets as S7 describes them (tracking and envelope, reserves, moves, scenarios, review) (#14)
- Budgets: tracking or envelope, reserves with targets, moves, an active budget and scenarios, and money leaving the budget counted (#13)
- Review 2's §12.5 choices, walked: TXF counts what it leaves out, a 201 names only a Location that reads, stub wallets saved like any other source, a reset email kept an hour (#12)
- TrueNAS's catalog apps, tried and ready to propose; later work L10 and L11; the wash-sale rerun's test (#11)
- How to make a release: signed, immutable, on ghcr.io and Docker Hub (docs/RELEASE.md) (#10)
- The guides' acronyms and IRS forms explained, dialogs leave the guide in reach (#9)
- 0.1.0 is published: DEPLOY.md run with the release itself, and the README's release line (#8)

## Upgrading

A later release upgrades 0.2.0 by its tags (DEPLOY.md §6) and an unlock: at its first unlock,
a release with a migration copies the database
to `data/pre-upgrade/` and migrates it by itself, and an older release cannot open it after
that, so going back means restoring that copy (docs/operations.md §3). The connector and
Courier take the server's version, Courier's tag changed with the server's every time.

## Compatibility

- **Server, Courier and connector**: always the same release, updated together. Each call
  names its release, and one of another release is refused, the refusal naming both and which
  to update. Installed together, the server and Courier pair by themselves at the first
  unlock; a Courier installed apart pairs on its page.
- **Linked servers**: both at 0.2.0 or later (link protocol 1). Each draws the other's copy
  with a worker of the other's published release, downloaded through Courier from that
  release on GitHub or uploaded with Upload Release…; a source on the receiver's own release
  needs no bundle.

## Tried by hand (docs/test-plan.md)

*To be filled after RELEASE.md §10:* Run: T10 on Proxmox VE 9.2 with a Debian 13 guest; T11 on
TrueNAS 25.10.7 (by whom), its first pass the TrueNAS lab (`web/dev.sh truenas-lab test`).
Not run: T1–T9, T12–T15. T15 needs a second published release, so 0.2.0 can only try its
upload and download halves against a `-dev` receiver.

## Images

ghcr.io/mojokata/moolakata:0.2.0, ghcr.io/mojokata/moolakata-connector:0.2.0 and
ghcr.io/mojokata/moolakata-courier:0.2.0, for amd64 and arm64, each with a build-provenance
attestation, and the same digests on Docker Hub as mojokata/moolakata,
mojokata/moolakata-connector and mojokata/moolakata-courier. The workers' bundles,
`moolakata-0.2.0-amd64.bundle.tar` and `moolakata-0.2.0-arm64.bundle.tar`, are attached
here with their attestation beside each (`.sigstore.json`).

```sh
for image in moolakata moolakata-connector moolakata-courier; do
  gh attestation verify oci://ghcr.io/mojokata/$image:0.2.0 -R MojoKata/MoolaKata \
    --signer-workflow MojoKata/MoolaKata/.github/workflows/release.yml \
    --source-ref refs/tags/v0.2.0 --deny-self-hosted-runners
done
```

The documents at this release:
[DEPLOY.md](https://github.com/MojoKata/MoolaKata/blob/v0.2.0/docs/DEPLOY.md),
[operations.md](https://github.com/MojoKata/MoolaKata/blob/v0.2.0/docs/operations.md),
[test-plan.md](https://github.com/MojoKata/MoolaKata/blob/v0.2.0/docs/test-plan.md).
