# Rejected ideas

Ideas that were weighed and turned down, kept so they are not raised again without a new
reason.

1. **A separate keys process** that alone holds the data key and wraps and unwraps keys over a
   Unix socket. A compromised web process could then not copy the key, but it costs a second
   account and a socket, and the web process can already read everything the key protects while
   it runs. The phrase is held only during an unlock, and the data key in the server's memory
   (S15.4.3).
2. **External key services** (HashiCorp Vault, cloud KMSs, HSMs, TPM sealing): another service
   to run, secure and keep backups of, for little gain over a phrase entered at each start with its
   copies kept offline (S15.2).
3. **Leaving the financial data unencrypted** and relying on disk encryption and encrypted
   backups. Backups leave the house, so the database and documents are encrypted by MoolaKata
   (S15.1).
4. **The master key written as base32** on a recovery sheet. Twelve BIP39 words are easier
   to write down, read back and type, and catch typos better (S15.6.1).
5. **A personal access key per user for linked copies**, with the copy key sealed to each
   user (by a passphrase of their own, or by their password). The owner's shares already
   decide who sees what, so the key only has to protect the copy at rest. One key per copy,
   unlocked for the server, is simpler and recovers more easily (S11.9.3).
6. **The receiving admin choosing who sees each linked share.** Servers exchange their user
   lists, so the owner names the people (S11.3).
7. **Linked accounts shown among this household's own**, as locked rows, in totals or inside
   local portfolios. Another household's data is a world of its own and opens in its own
   window (S12.10).
8. **SQLModel** for the tables. It merges the table, the API model and the entity into one
   class. Tables are declared with SQLAlchemy Core and mapped onto plain dataclasses, so the
   schema carries no logic (S14.1).
9. **A portfolio showing an account its viewer can't see** as one line with its value. It
   still discloses a figure the owner didn't share; viewers see such an account by its name
   alone (S10.3.4), and the Share dialog offers to share the rest (S5.1).
10. **Write access for agents.** An agent reads through a token and can never change
    anything, whatever shares its user holds (S10.9).
11. **An RPM** with its own Python, beside or in place of the Docker image. A home server is
    far more often a NAS, a Raspberry Pi or a container host than a RHEL machine (S17.8).
12. **Barchart** for prices. Its website's terms forbid robots, data mining and applications
    built on it without written consent, and its API (OnDemand) is a paid commercial
    product (S4.1).
13. **Stooq** as the no-key source for daily prices and metals spot. Since 2026 its downloads
    need a key obtained through a captcha, with a daily quota, which a server can't keep up
    (S4.3).
14. **Yahoo Finance** (unofficial). It has no API terms and breaks without notice.
15. **Bank aggregation** (SimpleFIN Bridge and the like). It costs each user a subscription
    and gives a third party standing read access to their accounts. Statements and exports
    the user downloads cover the same ground (S1.3).
16. **Pruning records** from the database, leaving yearly or monthly summaries in their
    place. A household's rows grow by about 10 MB a year, while its document and statement
    files grow 50 to 100 times faster; removing rows saves little, loses history that
    can't be brought back once backups age out, and makes every report add summaries to
    what survived. Only files are pruned, by their retention (S14.10).
17. **A key per backup**, or any way to close a copy already made, after a master-key leak:
    re-wrapping each backup's keyring under a key the leaked phrase does not open. Whoever
    holds the leaked phrase and a copy of the backup as it was already has its data key; a
    later re-wrap changes only the copy MoolaKata still holds, not theirs. A copy opens with
    the keys of its day for as long as it exists, so the answer to a leak is to delete the
    copies, not to re-key them (S15.7.3, S15.8).
18. **A master key file on the host**, read by the server's account at start, mounted read
    only from a directory kept out of every backup. It gives unattended restarts, and it
    costs the one thing on the host that must never be snapshotted, replicated or kept in a
    backup with the rest: a chore at every install, and a mistake waiting in every snapshot. The
    recovery phrase already is the key; entering it after each start keeps nothing on disk
    and lets a backup be made of the whole host as it is (S15.4).
19. **An automatic unlock** of the server or the connector after a restart, from a file or
    a script on the host. It is a key file by another name: whatever can unlock without a
    person is on the disk, in the snapshots and in the replicas. A restart needs a person,
    with the phrase or the vault's words (S15.4.1, S18.3.2).
20. **An unlock passphrase beside the recovery phrase**: the data key wrapped a second time,
    under a key stretched from a passphrase an admin chooses, so that restarts use the
    passphrase and the phrase stays offline. A leaked passphrase plus a copy opens everything,
    as a leaked phrase does, so a leak costs the same; and every copy of the keyring becomes an
    offline guessing target only as strong as the passphrase, where today a stolen copy is
    nothing without 128 random bits. The phrase stays the one secret, typed at the locked
    screen or on the host, kept out of logs, and in a browser only where S15.3.1 lists it.
21. **A watched folder for the connector**: a downloads folder mounted into the connector, its
    new files posted to accounts by name. A driver's job is to push what it fetches from an
    institution; where nothing can be fetched, the owner downloads on their own desktop, not on
    the server, and uploads by hand (S1.3, S18.9). A shared folder also hands one user's
    statements to another's rules.
22. **Re-encrypting while the server keeps serving**: every document read would need to try two
    keys while the pass runs, and requests would race the rewrite. A re-encryption runs at an
    unlock, before the server serves, or on the host with the server stopped; a few minutes of
    downtime at a planned restart suit a household server (S15.7.2).
23. **Keeping admins out of other users' accounts**, by limiting what Settings › Email can
    open, showing every admin action on an account to its user at sign-in, or asking a second
    admin to approve a reset. An admin holds the recovery phrase and the host, so no rule in
    the app keeps out one who sets out to look; a household with one admin couldn't use a
    second approval. Admins are trusted operators, and the app keeps others' money off their
    screens by default (S10.2).
24. **One polymorphic access view for every kind**, `ItemAccess(kind, targetId, userId, …)`,
    in place of a view per table: every join would have to carry the kind, a child's view
    couldn't chain to its parent's by name, and the view's name would no longer say whose
    records it holds ([`schema.md`](schema.md) §7).
25. **Visibility checked per route in Python**, each route asking a level function before
    it reads: every route had to remember, and one that read a related record without asking
    (a document's other links) leaked it. Every read and write goes through the
    tables' access views instead ([`schema.md`](schema.md) §7).
26. **A component library taken whole** for the controls: Web Awesome (Lit web components), Tom
    Select, or preact-components as its package. Web Awesome is 17 MB unpacked with thirteen
    dependencies and no provenance, styles through a shadow DOM beside the theme's tokens, and
    has no free-entry tag box. Tom Select takes over the DOM of the `<select>` it is given, out
    of Preact's hands, and covers one control. preact-components' package is TSX on JSR with no
    provenance, renders Tailwind classes that need a CSS build beside the app's own, and its
    major version moves every few days. The ui-kit (S17.3.10) holds the controls instead, with
    what it adapts from such a project copied in with its license (S17.3.10.5), so each control
    fits the drafts, the read persona and the refusals, and nothing new runs in the browser that
    the repository doesn't hold.
27. **The browser's own date and time inputs** (`type="date"`, `type="time"`): typing steps
    through month, day and year segments one at a time, the calendar's look can't follow the
    theme, and each browser lays the segments out its own way. `DateInput` and `TimeInput`
    take a date or a time typed as people write them, with the kit's calendar (S12.18.10,
    S12.18.11).
28. **uPlot** for the charts: the smallest and fastest (about 20 KB, millions of points), but it
    draws no donut, treemap or Sankey, which would be a few hundred lines of SVG of our own to
    write and keep, and it has no accessibility support. ECharts draws every chart in S5–S7
    (S17.4).
29. **Lightweight Charts** (TradingView) for the charts, or beside ECharts for a holding's price
    chart: it draws financial time series only (no donut, treemap, Sankey or fan) and requires a
    TradingView attribution link on the chart (S17.4).
30. **Chart.js** for the charts: treemap and Sankey only through plugins, its time axis needs a
    separate date-adapter dependency, and its ES module build imports a further package. It
    offers less than ECharts for little size saved (S17.4).
31. **A data grid library taken whole** (AG Grid Community, Vaadin Grid, SlickGrid, Simple
    Table, Tabulator, RevoGrid, a React or MUI grid) for the lists (S12.20): each was weighed,
    and the first three prototyped on Positions › Open over 50,000 rows, on
    [#680](https://github.com/MojoKata/MoolaKata/issues/680). What the lists need falls in
    paid editions (AG Grid's row grouping, master/detail and cell ranges; Vaadin's in-cell
    editing), outside the CSP (a style nonce, inline style attributes) or the vendoring
    rules (packages without provenance), or isn't there (fetching the rows in view, not
    only more at the bottom); a paid edition can't ship in a GPLv3 app. The kit draws its
    own grid on TanStack Table and TanStack Virtual (S17.3.10.6).
