# S12.10. Linked households

10. **Linked households.** What another household shares is a world of its own, so it is
    never shown together with this household's data. It opens in a **window of its own**.
    1. **Where to find them**: a click on the household's avatar at the top of the sidebar
       opens a menu of the linked households, with no title. A **Linked households** card on
       Accounts lists them too. Each entry shows the household's avatar and name, how many
       items it shares with you, and when it last synced, and no names or amounts. A
       household that shares nothing with you is not listed. With none, the avatar opens no
       menu.
    2. **Opening one** follows a plain link to `/ui/linked/<link-id>/` with
       `target="mk-linked-<link-id>"`, so a pop-up blocker doesn't stop it, a second click
       goes to the window already open, and it can be bookmarked. Whether it opens as a
       window or a tab is the browser's choice. It uses the same sign-in, so signing out in
       either ends both.
    3. **The window** is the same frame, read only, drawn by the source's own release, its
       pages and its reads alike, which a worker on this server runs (S11.10, S11.10.1.1):
       1. the household's **avatar and name** in place of this household's, always as the
          source server sets them (S16.1), the avatar's color on this server's palette; a
          color that is no key here never stops the link (S12.8.1.3, S12.8.1.4);
       2. the sidebar tinted with **a color each user chooses** for that household, from the
          palette (S12.8.1), which a household's avatar takes its color from too (S16.1.1),
          kept as its key, with the palette button in the user tile: the color picker button
          (S17.3.10.9), whose menu holds the palette's colors, that household's marked, and a
          click on one tints the window at once. A new household gets the first color, from teal
          (`c6`) on through `c12` and round from `c1` to `c5`, that none of the user's other
          households has; once all are taken, the next in turn in that order. The name, avatar and a header strip always show as well,
          so color is never the only sign;
       3. a **header strip**: *doe-parents · read only · synced 41 min ago · unlocked by
          Jane at 14:05 · Lock now*, naming the release as *version 1.6.0 (uploaded)* while an
          attested upload draws the copy (S11.7.3), with a **dev** pill alone while the copy is
          drawn by an
          unattested build an admin uploaded (S11.10.2.3), its tooltip saying what it is and
          naming who and when (*A dev build, not a published release: uploaded by Jane on Dec
          27*, or *Not attested, though 1.6.0 is a published version: uploaded by Jane on Dec
          27*). The strip is drawn by the release's own pages, from this server's answer about
          the copy (S11.10.1.1), which names the upload;
       4. the screens for the kinds shared with you, **every screen and tab of each**, as its
          owner sees them but read only: Dashboard (only what is shared with you), Accounts,
          Portfolios, Positions (an account's holdings), Transactions, Projections (with their
          charts), Budgets (with cash flow and recurring payments, and the month list its
          source has, `?month=YYYY-MM` opening one further back, S12.2.6), Gifts, Giving (with its
          months and organizations), Taxes and Documents. The source sends what each screen
          needs (S11.3.1). **Documents** is read only: the documents that crossed (S11.5.1),
          by kind, each opening its file and naming what it is kept with in the copy, else
          *not shared with you*, and a person's document shared on its own whom it is
          about, those this server knows (*about Jane Doe and John Doe*, S11.5.1.2); it has no inbox, no upload and no reading, since the copy
          runs no OCR (what the source read crosses with it). The documents cards of the
          copy's records (an account's, a person's, a gift's) list what crossed for them, and
          are not drawn when nothing could (the share ticks neither Include receipts nor
          Include documents). A document still on its way (S11.4) is listed, *not arrived*,
          with what came with it (its kind, date, amount and payee), and opens once it has.
          A document opens from the copy's worker, as everything else in the window does
          (S11.10.1); this server is the window's reverse proxy, with a guard: for each read it
          checks that the person is signed in, the copy is unlocked and this server's own
          records of the shares name them (S11.9.7), names them to the worker, and on the way
          back passes only the headers it allows and adds its own rules for the browser: its
          page policy, and for a file a sandbox and `nosniff`, shown in the page only as an
          image or a PDF, any other file a download. Positions with their gains and option trades, a loan's view and a
          physical-asset account's items come later ([F#562](https://github.com/MojoKata/MoolaKata/issues/562)). The
          navigation lists only the kinds you have something from. There is no Settings,
          Profile, Watchlist, import, sharing or editing;
       5. the user tile shows you, the local user, *viewing doe-parents*.
    4. **Locked**: the window shows only the household's name and avatar and the request for
       the access key (S11.9.3), drawn by this server's own pages until it opens
       (S11.10.1.2). If the copy locks while the window is open, the window returns to that
       request.
    5. **Never mixed**: nothing from a linked household appears in this household's lists,
       totals, charts, search, portfolios, budgets, taxes or Activity, but for S11.8's records
       of the link, which name kinds, owners and counts, never an item's name.
    6. **Can't show yet**: while no worker can run the source's release (S11.10.4), the
       window shows only the household's name and avatar, its sync line (at the inbox's cap,
       *synced 2 days ago · inbox full: version 1.6.0 is not here (upload it, or turn on
       downloads, in Settings › Linked Servers)*, S11.9.5.5) and what is missing, whole, one
       problem and its one action: *Copy not drawn: doe-parents runs version 1.6.0, which this
       server does not have (upload it, or turn on downloads, in Settings › Linked Servers)*,
       or another of S11.10.4's (*Copy not drawn: doe-parents reports no build (upload its
       build in Releases and choose it from its version's (missing) menu)*). A source on a
       release more than 12 months old is shown, with a notice under the header strip: *Copy
       drawn by an old release: doe-parents runs version 1.2 from March 2025 (ask them to
       update)* (S11.10.5).
