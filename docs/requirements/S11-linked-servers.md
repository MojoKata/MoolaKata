# S11. Linked servers

Two households, each with its own MoolaKata on its own LAN, share read-only views with each
other: a parent and an adult child, partners who keep separate servers, or a client and their
preparer.

1. **A link joins two servers**, made by admins on both sides:
   1. Admin A creates an **invitation** on server A: a one-time **link code** (valid 24 hours,
      `mkl1.…`) that holds A's link address, the fingerprint of A's link key, a one-time
      secret, of which A keeps only a hash, and, when A's certificate is its own rather than a
      public one, the fingerprint of the certificate's key. **Withdraw** ends an invitation
      sooner. The certificate is read at A's link address, where B will connect; when A
      can't reach that address (a router with no NAT hairpinning) and serves TLS itself, it is
      the one A's listener serves. When neither is known, no invitation is made, since its code
      would carry no key to pin: the dialog says so.
   2. Admin B enters the code on server B, which connects to A, checks A's key against the
      fingerprint, and sends the code, B's own address and key, and, when B's certificate is
      its own, the fingerprint of the certificate's key, which A checks B's certificate
      against when it calls B, all signed with B's key: no user list crosses before A's admin
      approves. A's admin sees the request with B's fingerprint,
      compares it with B's admin, and approves or rejects it. B's link waits for the approval,
      which reaches it at once or at its next exchange.
   3. Each server then holds the other's **Ed25519 public key**. Every call between them is
      signed with the sender's key over the method, path, body hash, a timestamp and a nonce,
      and names its body's hash in a header, so all of it is checked before a byte of the body
      is read. The receiver refuses a bad signature, a timestamp more than 60 seconds off when
      the call arrives, and a nonce it has seen; a body that then takes minutes to arrive (a
      large receipt over a slow line) is no clock problem, and an answer's time is held to
      when its headers arrived the same way. A refusal for the clock is named as such on the link, since the fix is NTP
      on one host, not the network (S12.11.1.1). The code's one-time secret crosses once, in
      the join; what makes the link is the key each side records and the fingerprint the admins
      compare, and no secret is shared after that. The connection itself is TLS that each side
      verifies: a public certificate against the system's roots, a certificate of the server's
      own against the fingerprint its link code carried; a server whose certificate's key
      changes announces the new one to its peers, signed with its link key, before its next
      exchange, and a key a peer wasn't told of waits for its admin to accept it. A signed answer names the caller and the request it answers, so it can't be replayed
      to another. The protocol is specified in `docs/link-protocol.md`.
2. **Reachability**: links are HTTPS between the servers' **link addresses**: the path
   `/link/` on the server's own address, with no port or address of its own, which a reverse
   proxy can expose apart from `/ui` (`docs/operations.md` shows how). Two LANs need one of:
   1. one side reachable from the other (a forwarded port or a reverse proxy). That side
      **serves** and the other **pulls**;
   2. both on one overlay network, such as **Tailscale**, **WireGuard** or ZeroTier. This is
      the recommended setup and needs no open port.

   A link works when **either** side can reach the other: each exchange carries both
   directions, receipts included (the side that calls sends its own receipts' bytes in it), so
   whichever side can reach the other makes it. A link address is `https`, with no query or
   fragment, and never a loopback, link-local or cloud metadata address, whoever names it
   (S13.5). Each server's **link address** is set in Settings › Linked Servers (its public URL
   when not set), and the link listener answers under `/link/`.
3. **What a link carries**: only what a user on one server has shared with named people on the
   other (S10.3.3), and the gift plans that name them as linked readers (S7.8.5), always
   **read**, never write. The shares travel with the data, and the
   receiving server shows each item only to the people it names. **A linked view of a shared
   item is what a user on its source sees of it with the same shares at Read**: the same
   figures and names, and anything refused to that user there is absent here. The equivalence
   tests hold it, comparing the copy with the source for one viewer (`test_link_kinds`' and
   `test_budget_totals`' copy-and-source comparisons). The receiving admin does not
   choose who sees what. They see each share only as its kind, its owner's display name, who it
   names and the date it was shared: its name and figures stay inside the encrypted linked copy
   (S11.9). A linked share cannot be re-shared on the other side, not even with another link.
   Each server also sends the other its **list of active users** (display name, username,
   email, sex and stable id) and its **household name and avatar** (S16.1), at every exchange
   from the first one after the link is approved. The receiving server keeps each remote user
   as a record, updated by its id: a new user is added, a changed name, username, email or
   active flag is updated in place, and a user no longer on the list is soft-deleted, and
   restored if they return. When the link ends, its users are soft-deleted. Shares that name a
   remote user keep pointing at the same record throughout. Each remote user is a person here
   too, for gifts (S10.10.1).
   1. **Each item travels as what the source's own release needs to draw it.** A linked copy
      is drawn by a worker running the source's exact release (S11.10), so what crosses is the
      source's own data, by kind:
      1. **As records**, the source's rows as its schema keeps them:
         1. **an account**: the account and its type's own rows (a loan's terms and payoff
            plans; a physical-asset account's items, valuations, improvements and residence
            periods; a 529's plan, contributions and qualified expenses), its transactions,
            splits, reimbursements and transfer pairs, lots, picks and corporate actions,
            stated holdings and holding checks, option contracts and strategies, statement
            balances and reconciliations, the instruments it holds or trades, the categories
            its transactions use (their names and parents), its transactions' **public**
            tags (S2.6.1), and its owner's typed prices for what it holds (S4.10). A
            self-custody wallet crosses as its balance, transactions and holdings, never its
            keys or addresses: either would let the other side watch it on-chain for good,
            share removed or not;
         2. **a person**: their row, and each relationship between two people both shared
            with the viewer. Relations worked out from those (a grandparent, an in-law) are
            worked out on the receiving side, so one that runs through a person not shared
            isn't shown;
         3. **a gift plan**, to the linked readers it names (S7.8.5): the plan, its receivers
            and givers by name, and its gifts, with a gift's documents when **Include
            receipts** is ticked for them (S11.5.1);
         4. **a portfolio**: the portfolio and which accounts it holds. It counts only the
            accounts its viewer can see (S5.1.1), and those cross as accounts of their own;
         5. **prices**: the source's daily closes for what its shared accounts hold or watch,
            and for each shared portfolio's benchmark (S5.2.1) from the earliest day of its
            accounts, so a holding is valued at the source's prices.
      2. **A budget** as its own rows (the budget, the accounts it counts by month, the
         transactions it leaves out, its plan lines, moves and reviews, and the categories they
         name) and **monthly totals** of the accounts it counts, which may not be shared
         themselves (S7.3.10), every month it has figures for, from the first transaction of
         an account it counts to this month, each sent once and again only when it changes:
         for each month, account and category, the signed total and the
         first day it was counted; for each month and account, what moved out to or in from
         accounts the budget doesn't count, how many of its transactions are uncategorized,
         and in an envelope budget its month-end balance and what was paid to it as a card;
         for each month, what is listed to sort as the viewer sees it there: a transfer of an
         account shared with them by its transaction, which the copy holds with that account,
         and of any other account one sum each way, in the source's order (S7.1.1);
         who made its moves, by name;
         the accounts it is built from, by id, name and kind (S10.3.4); the categories they
         name, with their parents; each year's Gifts and Giving amounts
         (S7.3.6) and its savings lines' projections, named only when the viewer may read
         them (S7.2.1); and for each recurring series, its payee, amount and schedule (S7.5), but
         of an account not shared with the viewer only its name and what its series of money in,
         and of money out, come to a month, an entry each (S7.5.3).
         The source's own screens are worked out from the same
         totals, so both sides show the same figures, and the linked window draws the month's
         lists to sort and of moves as a reader there sees them. A plan from history (S7.1.5) is
         proposed at the source alone, and a linked copy shows none.
      3. **A tax book** as its own rows (the book, its filers, the accounts it counts, its
         dependents and their accounts, filings, changes, estimated payments and documents)
         and **each panel as the source works it out** (S8).
      4. **A giving plan** as its own rows (the plan, its organizations and donations) and
         **the year's giving and its donations as the source works them out** (S7.9).
      5. **A projection as the source works it out**: its answer, its fan and the balance by
         age (S6.4), so the figures shown are the source's own.

      The accounts an item is built from (a budget's, a portfolio's, a tax book's and its
      dependents', a projection's) cross by their ids and are named as the source names them
      (S10.3.4); of another's account shared with the owner, only one that crosses as an item
      of its own (R3.4). Any other account a row or figure names, by name or id, is named
      only when it is shared with the same people, and otherwise says *an account not shared*: an entry's
      account, a transfer's other half, a gift's transaction. None of the transactions of
      an account not shared with the same people crosses: a budget's own rows name one by a
      stand-in of their own (a move of landed money), and a row whose key is the pair (a
      transaction a budget leaves out) doesn't cross. An account shared as well arrives as its
      own item. The receiving server shows what arrived, drawn by the source's release, with
      its age.
4. **How data moves**: the receiving server **pulls what changed** in each linked share every
   hour, and on demand (*Pull now*), **one pull of a link at a time**: a second
   pull of a link waits for the one under way, and a server answering the peer's pull while
   its own pull of that link runs refuses it as busy, never waiting on the peer, so two
   servers pulling each other at once never hold each other up; the refused side asks again
   at its next exchange, unalerted. A pull brings each shared item as S11.3.1 says, and
   receipts and documents when the share includes them, and only what changed travels:
   1. **What changed** is found by the write it came from. Every record carries the number of
      the last write that touched it (`changeSeq`, schema.md §8). Each change says how far it
      reaches, and the receiver sends back the last one it took, so the next change holds
      each shared row written after it: one new transaction sends that transaction, not its
      account's history. A deletion crosses as the change to its row. An item newly shared,
      naming other people than it did, or whose share's Include receipts changed, sends its
      rows whole, and the copy drops the rows it held of it first, so it keeps only what is
      shared; so does every shared person, gift plan, budget and tax book when any of that
      changes, since what they send hangs on the other items (a relationship, an account named
      only when it is shared). A budget's monthly totals and the
      documents the source works out are worked out again only when something has been
      written since they were, or the day has turned, and cross only when they differ.
   2. **Nothing counts as sent** until the receiver says it has it, in its next pull. A pull
      that fails part-way is asked for again from the same point.

   Each change is **sealed by the source to the receiving copy's public key** (S11.9.2.2),
   which the receiver sends with each exchange, so it crosses unreadable to anyone but that
   copy, whatever the transport; beside it, signed, travels what the receiving server keeps
   while the copy is locked (S11.9.1). A **first full pull**, or a large change, travels
   **oldest to newest** across every shared item together, so the copy fills from its
   earliest records and is usable, up to a date, while the rest arrives: a change over about
   **4 MB** comes in parts, each whole records up to a date (a day whose records are larger
   than a part is cut between them, by date then id), which the receiver fetches one after
   another and applies as each arrives. The source reads each part when it is asked
   for and holds nothing between them, so a long history costs it one part's memory, and a
   restart on either side carries on from the last part taken. Each change, and
   each part, is **signed by the source's link key**, so the receiver can check it again when
   it applies it later. The receiver keeps its last copy in the link's encrypted **linked
   copy** (S11.9) and shows its age (*as of 2 hours ago*). Pulls run whether or not anyone has
   unlocked the copy. A receipt that doesn't come with its change never holds the change back:
   the change is applied without it, the receipt shows as *not arrived*, and it is asked for
   again at each exchange (`docs/link-protocol.md` §4.3.5). Whatever fails in an exchange is
   recorded on the link and alerted (S12.11.1): a peer that doesn't answer as *unreachable*,
   one that answers but whose data is refused here as *refusing*, and one that refuses what
   this server sent as *refused by* it (S11.7). When the source
   is unreachable, the copy stays, marked stale. When the
   share or the link is removed, the other side learns at its next exchange and deletes the
   copy, or the receiving admin does at once. A **Pause** (S11.7.2) stops data and files, in
   both directions, never a removal, a narrowing or an end: a paused link still pulls both
   ways, but brings only its removals and narrowings, the shares taken back and the people
   taken off a share still shared, who then no longer see it in the copy. The pulls of a copy
   that can't take data (its inbox at its cap, S11.9.5.4) bring only what is shared and
   removed; a copy with no worker yet for its source's release still takes everything into
   its inbox until then (S11.10.4). Either way a removal or an end still takes effect, and the
   first full pull after it catches up from what the copy holds.
5. **What crosses a link, and what never does**:
   1. **Receipts** cross only when the owner ticks **Include receipts** on the share to that
      link, or a gift plan's giver ticks it for its linked readers (off by default). Receipts
      are large and personal, so sending them is a choice made per share. They then travel
      with their dates, amounts, payees, public tags (S9.6.1) and the text read from them (S9.8),
      so the receiving side never runs OCR on them. Without the tick, the other side sees only
      how many receipts a transaction has, and a gift's documents (their file names, notes and
      links) stay home too. A tax book shared with the tick sends its document files
      the same way (a W-2, a 1099), each named by its form and issuer, opened from the linked
      book's **Documents** tab; without it they stay home, and the tab lists the documents
      alone.
   2. **Never**: secrets, categorization rules, imports and their mappings and layouts,
      groups, private tags (S2.6.1), a self-custody wallet's keys and addresses, a gift plan
      for a person who is a user of that server, and one to anyone there it doesn't name as a
      linked reader (S7.8.5), the accounts behind a shared item's figures, beyond their names,
      kinds and ids (S10.3.4), unless they are shared too, and
      anything not shared with someone on that server. Of the source's users, only the
      active-user list (S11.3) crosses. Prices travel as the source's own stored closes
      (S11.3.1.1.5), never fetched for the other side (S4.9).
6. **Ending a link**: either admin ends it on their own side. The other side learns at its next
   call and deletes its copies. Only the peer's signed `link-ended` ends a link there: a
   `not-linked` answer (a peer restored from an older backup, say) marks the link broken and
   alerts admins, who end it or link again. Ending a link deletes nothing on the source.
   **Linking again** is a new link code and join, from either side: the old link with that
   server, ended or broken, makes way for the new one (a broken one is ended first, its copy
   deleted), and the new link pulls everything afresh. A link that is neither is the one the
   two servers have, and a second join with it is refused. The states and what moves a link
   between them are `docs/link-protocol.md` §4.6.
7. **Settings › Linked Servers** lists each link: the peer's name and address, its
   fingerprint, its MoolaKata version and the link protocol it speaks, state (invited, requested, pending, active, paused, unreachable, refusing,
   refused by *<peer's server name>*, broken, ended; until when a pause lasts, since when it
   is unreachable, and what was refused and why in the state's tooltip), the last pull, and
   what flows each way, with *Pull now*, *Pause* and *End link*. **Unreachable** is a peer
   that doesn't answer; **refusing** is one that answers but whose data this server refuses:
   a directory that doesn't fit (`docs/link-protocol.md` §4.2), a change that doesn't check,
   a paused link's change holding more than removals and narrowings, or an exchange failing
   here on something unexpected. It lasts until an exchange takes all the peer sends.
   **Refused by** the peer is the other way round: it refused a change this server sent,
   whichever side called (`change-refused`, `docs/link-protocol.md` §4.3.5), its reason in the
   tooltip and alert (its HTML tags stripped, one printable line of up to 200 characters; any
   other reason isn't shown, and *it gave no reason this server shows* is said instead), and
   it lasts until the peer takes a change this server sends, or has all of it. *Pull now*
   says each the same way its alert does (S12.11.1.1).
   1. **Progress**: while a pull is under way, how far it has come, in **three thin bars**
      under a line that says the same: *Up to Jul 1, 2024 · 412,300 of 1,904,112 records ·
      47 MB of 1.2 GB of files*.
      1. **By date**: from the oldest record the change holds to today, filled to the newest
         day the parts taken so far reach.
      2. **By records**: the records taken so far of the change's whole, an exact count the
         source makes as it reads the change's first part (`docs/link-protocol.md` §4.4).
      3. **By file bytes**: the bytes of the change's receipts and documents that have arrived
         of all it sends, exact, the source counting them at the first part too. It shows only
         while files are due: not for a change that sends none, and gone once they have all
         arrived, or once the change is taken and those still missing wait as *not arrived*
         (S11.4); a later exchange that sends files shows it again.
   2. **Pause** stops data and files crossing the link, both ways, for a **duration** the
      admin types (S12.13), at most 52 weeks, after which the link resumes on its own; a longer
      stop is what *End link* is for. A paused link still pulls, and answers the peer's pulls,
      for its removals and narrowings alone, so a share taken back, or someone taken off one,
      still crosses, as an end does (S11.4). The field starts empty, its **default** fills in
      `1d` and its **max** `52w` (R3.11); a blank is refused. *Resume now* ends it early. A paused link shows when it resumes, and isn't alerted as unreachable.
   3. **The linked copy**: the changes waiting to be applied (*inbox full* at the inbox's
      cap, with what applying them needs: an unlock or a worker for the source's release, or
      that its worker couldn't apply them, S11.9.5.4), when its access key was made and by
      whom, whether it is unlocked (by whom, and when it will lock), and the source's release
      with whether this server can draw it (*MoolaKata 1.6 · ready*, or what's missing, and
      the notice for a release more than 12 months old, S11.10.4, S11.10.5), with *Create the
      access key* (S11.9.2), **Allow downloads** (S11.10.2), *Lock now* and *Reset copy*
      (S11.9.8). The section also sets **Release linked keys after** (S11.9.4), one hour
      unused by default.
8. **Audit**: a link's records go to this household's Activity, where admins see them, a link
   being an admin's matter (S11.7), as each person sees what they did (S10.8). They name a share by its kind, its owner and the people it
   names, with counts, never by an item's name, which stays inside the linked copy (S11.3):
   *doe-parents sent 2 changed items: Candace Doe's account for Jane Doe*. Each names its link,
   by the peer's server name (*Jane unlocked the linked copy from doe-parents*). Each pull is
   recorded on both sides (who, when, which shares, how much changed), and each pause and
   resume on the side that made it. The receiving side records who viewed linked data, and
   every unlock (who), failed unlock, release (unused, Lock now or restart), access key made,
   and reset of a linked copy.
9. **Linked copies: kept apart and encrypted**. What a link brings in is someone else's
   money. A copy of it should not sit readable on this server's disk or in its backups, or be
   readable by malware on this server while nobody is using it. Its access key protects it
   at rest. Who sees what in it is decided by the owner's shares, not by the key.
   1. **The linked copy.** Each link's received shares live in one folder under the data
      directory, `links/<random name>/`, never in the main database:

      ```
      links/<random name>/        named at random, never by the link's id (schema.md §2)
        database/shared.db        SQLCipher: the shared items' rows in the source's own
                                  schema (S11.3.1), budgets' monthly totals, the documents
                                  worked out at the source, receipt records, the text read
                                  from receipts, thumbnails, and what has been applied;
                                  only what is shared now: an item sent whole drops the
                                  rows it held before (S11.4.1)
        receipts/<random-id>.mkr  one encrypted file per receipt (S11.9.6)
        inbox/<sequence>.mks      sealed changes waiting to be applied (S11.9.5)
      ```

      The main database holds only what is needed while the copy is locked: the link, the
      shared items' ids, kinds, owner's display name and the people they name (not their
      names or values), the household's name and avatar, the copy's public key, the copy's
      folder name, the source's release and schema revision, the inbox's length and
      newest `as_of`, and each receipt's file name, type, length and hash, from which this
      server serves it (S11.9.6.4). File and folder names are
      random, so the folder shows no names, payees or dates, and not even when the link was
      made. A change waiting in the inbox is kept as it came, sealed, beside what is needed to
      check and apply it (its registry, which the source's signature covers with it, and the
      random names its receipts were kept under), sealed to the copy's public key too: the
      inbox shows only random names, sizes and file times.
   2. **The access key.** Each linked copy has a random 128-bit **copy key**, shown once as
      **12 words** from the BIP39 English word list (the last word carries a checksum). The
      words are the copy's **access key**.
      1. **Made by the receiving admin**, when the link's first share arrives: Settings ›
         Linked Servers › **Create Access Key**, on an active or a paused link. The server makes the copy key, shows the
         words once, and asks the admin to confirm they have saved them, typically in the
         household's password manager, where the people the shares name can reach them. The
         receiving admin is trusted with the copy: holding the words, they could open it, as
         anyone with the words could (S11.9.10).
         Pulls into the copy begin then.
      2. Separate keys are derived from the copy key with HKDF-SHA256, each under its own
         label: the **database key**, which SQLCipher uses as its raw key (`PRAGMA key =
         "x'…'"`), and the **copy's private key** (X25519), whose public half is stored in
         the main database.
      3. The copy key is **never stored**, in any form. The server holds it only in memory
         while the copy is unlocked. There is **no master-key slot**: the master key (S15)
         cannot open a linked copy.
   3. **Unlocking.** The copy is unlocked for the whole server, not per user.
      1. When someone the copy's shares name opens its window (S12.10) while it is locked,
         the server asks them for the 12 words. It checks the checksum and that the words
         derive the copy's stored public key, then holds the copy key in memory and hands
         the database key to the copy's worker (S11.10.1), which holds it in memory alone.
         Nothing about it reaches the browser.
      2. While it is unlocked, **the owner's shares alone decide who sees what** (S11.3):
         each user sees only the items that name them. Anyone named can open the window
         without the words until the copy locks again. Knowing the words without a share
         opens nothing.
      3. **Wrong words**: five in a row make that user wait 15 minutes, and the copy
         accepts at most 20 attempts an hour from all users together.
   4. **Locking.**
      1. The key is **released after it goes unused** for the time set in Settings › Linked
         servers (S11.7), one hour by default. *Used* means a read made for a person: a
         screen or export in the linked household's window. Background work, such as
         applying a pull, does not count.
      2. A sweeper task checks every minute and locks each copy past its time. Locking closes
         the copy's SQLCipher connections, which wipes SQLCipher's own copy of the key, and
         overwrites the server's copy of the key bytes, which each new connection reads, so
         none opens after the release; the copy's worker closes its connections and
         overwrites its key the same way. Python cannot promise that no other copy lingers in
         memory until it is reclaimed, so this is a release, overwritten where possible, not a
         guaranteed erasure.
      3. It also locks at **Lock now** (in the linked household's window, and in Settings ›
         Linked Servers for admins), which anyone the copy shares with can press, and when
         the server restarts.
      4. While a copy is locked, its window asks for the words. Nothing from it appears
         anywhere else at any time (S12.10).
      5. The window's header says who unlocked it and when it will lock: *unlocked by Jane
         at 14:05 · locks after an hour unused*. Every unlock, failure and release is
         recorded (S11.8).
   5. **Staying in sync while locked.** Pulls (S11.4) never wait for an unlock.
      1. Each change arrives **sealed** by the source to the copy's public key (S11.4) and is
         written to `inbox/` as it came, as the next numbered file. Sealing needs only the
         public key, so the receiving server never holds a change in the clear.
      2. Receipts arrive sealed the same way and are written straight into `receipts/`. They
         never wait in the inbox; one that arrives after its change (S11.4) reaches the copy
         once that is applied and the copy open to its worker. One whose record in the copy
         already holds its file counts as arrived, and isn't asked for again.
      3. The inbox is **applied** in order, in one transaction, as soon as the copy is
         unlocked and a worker can run its release (S11.10.4): this server checks each
         change's signature, opens it with the copy's key, which never leaves it, checks its
         order and types its receipts; the worker writes it into the copy in its release's
         schema and records it applied (S11.10.1). Where it starts is in its registry, which
         the signature covers and which waits beside it sealed to the copy's key (S11.9.1),
         and must be where the last one applied reached (S11.4); where it reaches is named in
         its sealed part's associated data, so the sealed part opens only as the change the
         registry says. An older change put back is therefore refused; a change that fails
         (its signature, its sequence or its shape, or as the worker writes it) is set aside
         and reported, and the copy asks the source for everything; a worker that can't start
         or open the copy leaves the inbox waiting, tried again at each exchange. Applied
         files are deleted. While both hold, new pulls are applied as they arrive.
      4. When the inbox reaches 1,000 changes or 500 MB, the server takes no more data for
         that link and keeps what it has: its pulls bring only what is shared and removed
         (S11.4), and the link shows *inbox full*, with what applying it needs. Once it is
         applied, the next pull carries on from the last change it received, so nothing is
         discarded or sent twice.
      5. A copy shows its sync state from the main database: *synced 5 minutes ago · 12
         changes waiting · locked*, or at the cap *synced 2 days ago · waiting for an unlock*,
         *… · inbox full:* and what's missing for its release (S11.10.4, S12.10.6), or, for an
         unlocked copy whose release is ready, *… · inbox full: its worker couldn't apply it*.
   6. **Encrypted files** (receipts and inbox changes) use one streaming format, so a 25 MB
      receipt is never held whole in memory. A household's own receipts use it too (S9.2),
      under the receipts key (S15.3.2.2) in place of the copy's key.
      1. **Header**: magic and version (`MKR1`), a one-time X25519 public key, a random 32-byte
         salt, a 7-byte nonce prefix, and the chunk size (64 KiB).
      2. **Key**: HKDF-SHA256 over the X25519 exchange between the one-time key and the copy's
         key, with the salt, under a label for what the file is: `moolakata link receipt`,
         `moolakata link change`, or `moolakata link inbox entry` for what a locked copy's
         inbox keeps beside a change (S11.9.1); a household's own receipt, under the receipts
         key, takes `moolakata receipt`. Every file therefore has its own key.
      3. **Chunks**: each 64 KiB chunk is sealed with AES-256-GCM. Its nonce is the prefix, a
         4-byte chunk counter and a last-chunk flag, so a chunk cannot be reordered, dropped or
         cut off unnoticed. The associated data names the link, the receipt or change, and the
         chunk's number; a household's own receipt's names its file's id and the chunk's
         number. So a file renamed or copied onto another receipt fails to open.
      4. This server keeps each receipt's file name, type, length and plaintext SHA-256 (the
         last two signed at the source) in its main database (S11.9.1), and serves it from
         them, never reading the copy. The hash is checked as the file is shown, before its
         last part is sent, so an older copy swapped in is caught.
      5. **Showing a receipt** streams it through decryption into the response, with the type
         checked from its bytes when it arrived (S9.4) and the headers of S13.7.7, as a local
         receipt is. **Plaintext never touches the disk**: there are no temporary files, and
         thumbnails are kept in `shared.db`.
      6. **Writing**: each file is written under a temporary name, synced to disk and renamed
         before its row is committed. A sweeper removes files that no row names, left behind
         after a crash, by the one rule every receipts folder has: never while a pull or an
         apply is under way or changes wait (their receipts are named only in what they hold,
         or in the inbox, until their rows are written), never a file a delivered or a late
         receipt waits in, and only once a file is half an hour old. The same sweep takes a file a
         stopped server left on its way in or out: a receipt the peer delivers, written as it
         streams in, and one of this server's, sealed to the peer before it is sent, once half
         an hour old. A change whose receipt's file is gone by the time it is applied, whatever
         took it, keeps that receipt as not arrived, asked for again (S11.4).
      7. This is the AES-GCM-HKDF streaming construction (the one Tink uses), built on the
         `cryptography` library. It needs no further dependency.
   7. **Who can open what.** The owner's shares decide what each user sees (S11.3), and the
      words decide whether the copy can be opened at all. A share removed at the source
      reaches the copy at its next exchange (S11.4), which then hides the item from that user,
      with no re-keying. New words are needed only if they reach someone who could also read
      this server's disk (S11.9.10).
   8. **Lost words.** **Reset copy** (Settings › Linked Servers, admins) deletes the folder,
      makes a new copy key with new words, and, once they are saved (S11.9.2.1), pulls
      everything again from the source. Nothing is lost: the linked copy is only a copy,
      and the source keeps the data. The master key has a recovery phrase because it is the
      only way into this server's own data (S15.6); a copy key does not need one.
   9. **Backups** leave linked copies out (S14.6); the host's own backup of the data
      directory carries them, encrypted under their access keys. After a restore, which sets
      them aside, the admin makes a new access key for each link, and each copy is pulled in
      full from its source.
   10. **What this protects against, and what it does not.** A stolen disk, a backup that
       leaves the house, and root reading files while the copy is locked reveal nothing of a
       linked copy beyond its size, its number of receipts and when changes arrived, unless
       they also have the words, which the receiving admin makes and holds (S11.9.2.1, S10.2).
       It does **not** protect against root, or malware running as the server, while the copy
       is unlocked: the key is then in the server's memory, and no design changes that.
       Releasing the key after an hour unused keeps that window short. Nor does it protect
       against someone with the words reading the copy's files outside the app. The source's
       owner is trusting the people they name and the household that keeps the words.
   11. **The engine**: SQLCipher through the `sqlcipher3` wheel, which bundles SQLCipher,
       opened by the copy's worker alone (S11.10.1). The copy's schema is the source's, at
       the revision its last change was read at: a change from a later revision is applied by
       that release's worker once its open has migrated the copy with the release's own
       revisions (as Alembic does for the main database, S14.1), and one from an earlier
       revision than the copy's asks for everything.
10. **Drawn by the source's own release.** A linked copy is read and drawn by a **worker**
    running the exact MoolaKata release its source runs, so a copy is only ever shown by the
    code that wrote it, whichever releases the two servers run and as they move on.
    1. **The worker** is a sandboxed process, as the receipt reader is (S9.8.4): that
       release's server and pages, with no network and nothing on disk but its copies'
       `database/` folders (S11.9.1), so a copy's receipts and inbox are out of its reach. It
       is installed from the release's **bundle** (S17.10.2), one per architecture, which
       holds MoolaKata's wheel and every dependency's and is attested as the release's images
       are, so a worker is installed from GitHub alone; the bundle is checked against its
       attestation before it is installed. It serves the linked window (S12.10), through this
       server, to the people the copy's shares name, and applies the copy's incoming changes,
       which this server has checked and opened (S11.9.5.3); the copy's database is its
       alone. It holds the copy's database key only while the copy is unlocked (S11.9.3).
       One worker serves every link whose source runs that release; it starts when one of its
       copies is viewed or has changes to apply, and stops when none of its copies is open.
       1. **Its pages**: while the copy is unlocked, the window's page and every file it loads
          come from the worker too, from the release's own pages, under a path of that release
          (`/ui/linked/<link-id>/v/<version>/`) and a policy that loads no script, style or font
          from anywhere else (S17.3.3), so a browser never mixes this server's files with the
          release's. The page asks this server only for what is this server's: who is signed
          in, the copy's lock and unlock, and the color chosen for the window; those answers
          keep their shape from release to release, gaining fields only, as the link protocol's
          messages do (link-protocol.md §5.2).
       2. **This server's own pages** draw the rest: signing in, the request for the access key
          (S12.10.4), what's missing (S12.10.6), and every window of a source on this server's
          own release (S11.10.5). Once the copy opens, the window asks for its page again and
          gets the release's; if this server's own comes back again, the window says so, *MoolaKata
          1.6 couldn't draw this window: reload the page*, and reads nothing of the copy.
    2. **Consent**: fetching a release from GitHub is a call out (R3.1), which the receiving
       admin allows once per link with **Allow downloads** (Settings › Linked Servers,
       S11.7.3). It covers that server's later releases until the link ends.
    3. **Across time**: each change names the source's release and schema revision (S11.4).
       When the source runs a release this server doesn't have, it is fetched at once, so its
       worker is ready before the first change in the new schema is applied. The bundle comes
       from the release on GitHub with its attestation beside it, and is installed only once
       the attestation names it, by its file's name and SHA-256, as built by MoolaKata's release
       workflow from that release's tag on GitHub's own runners, signed through Sigstore and in
       its transparency log; its date is GitHub's for the release. Its worker runs that
       release's own packages alone, not this server's.
    4. **When no worker can run**: the source runs a release that wasn't published (a
       development build), or its release isn't yet allowed, downloaded or checked (a download
       that failed). Its pulls still bring everything (S11.4) into the inbox, applied by that
       release's worker once one can run. At the inbox's cap the link pulls only what is shared
       and removed, as a locked copy's does, and carries on from the last change it took once
       the inbox is applied (S11.9.5.4), its sync state naming what's missing: *synced 2 days
       ago · inbox full: allow downloads in Settings › Linked Servers*. Its window says what's
       missing (S12.10.6): *doe-parents runs MoolaKata 1.6, which this server can't show yet:
       allow downloads in Settings › Linked Servers*, *…: downloading it*, *…: it isn't a
       published release*, or *…: it couldn't be fetched*, with why. It shows as soon as a
       worker can run.
    5. **An old release**: any published, attested release is drawn in its sandbox, however
       old. One that GitHub dates more than 12 months before today, counted back from the day
       this server checks, whatever release it runs itself, is still shown, with a notice in
       the window and on the copy's row in Settings › Linked Servers: *doe-parents runs
       MoolaKata 1.2 from March 2025: ask them to update*.
       A source running this server's own release, published or not, needs none of this: its
       worker runs this server's own code, which this server runs anyway, with nothing fetched.
