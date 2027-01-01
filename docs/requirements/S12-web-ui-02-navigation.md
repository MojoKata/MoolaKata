# S12.2. Navigation

2. **Navigation** (in this order):
   1. **Dashboard**: net worth and its change (day, month, year), the net-worth chart,
      allocation by asset class (S5.2.4), accounts by group with balances, the active
      budget's month (S7.12), upcoming recurring transactions (those due in the next 30 days,
      at most five), occasions inside their reminder time (S7.7.3), giving against its
      target, the **Plans** card of active projections (S6.8), and transactions to
      categorize, documents in the inbox (opening Documents on its Inbox), lots still held,
      whole or in part, without a cost basis (opening Positions on them, S12.2.5; one sold
      is its sale's, on the Taxes badge, S12.1.1.1), stale prices, stale valuations, or
      sources and imports that need attention;
   2. **Accounts**: every account the user owns or holds a share of, grouped (Banking,
      Investing, Retirement, Education, Crypto, Giving, Liabilities, Physical assets), each with its type icon,
      institution, balance, change, when it was last updated (its newest import, even one
      that added nothing, or transaction), and sharing marks. **New account** offers a
      type picker, then the account form. An **account page** has the tabs *Overview*
      (balance chart), *Holdings* (investing only; a data grid, S12.20, each holding opening to
      its lots and its 👁 to the holding's dialog, Cash and Total at its foot, S5.2.3, and
      **Add trade**, the trade dialog of S12.2.5 on that account), *Positions* (investing, but
      not a 529 or a DAF: the Positions screen's open and closed positions, of this account
      alone),
      *Transactions*, *Reconcile* (every account kept from files or statements: banking,
      card, brokerage, retirement, plan, 529, HSA, DAF and exchange accounts, S1.11; a loan
      is checked on its Overview instead, S1.9.4),
      *Documents* (those kept with the account, its statements among them, or with its
      transactions or what it holds, newest first, with upload as on the Documents screen),
      and its Overview's **Documents** card (what is kept on the account itself but its
      statements: each opens its dialog and is detached by its ✕; **Add Document**
      uploads, asking *Receipt(s)?* (S9.1.1), and **Attach from the inbox** attaches one
      uploaded already),
      *Sharing* and *Settings* (how it is kept current, lot method, import mappings).
      Some types add tabs: a loan *Schedule* and *Payoff* (S1.9, S6.10); a 529
      *Contributions*, *Withdrawals* and *Goal* (S1.8); a physical-asset account *Items*
      (S1.10);
   3. **Transactions**, with the tabs *Transactions*, *Rules* and *Tags*:
      1. *Transactions* (`/ui/transactions`): every account's transactions together, searched
         by payee or memo above the grid and filtered by its columns (S12.20.17): Date, Payee,
         Category, Account, Tags and Amount, with bulk categorize, split, attach document, and
         **Import**; `?category=<id>` opens it with the Category column filtered to it. The
         list is a data grid (S12.20): Date, Payee, Category, Account, Tags (each a chip,
         S2.6.1.5), Document, Amount, and each
         row's ✎ (👁 on a row read through a share) at its end; sorted by Date, Payee or Amount.
         Rows ticked, every row of the list included (S12.20.10), are categorized together by
         **Categorize…**, the count ticked beside it. A row's category changes in its cell
         (S12.20.13): a split, a trade or a transfer has none to change. The Document column
         shows a clip where documents are attached, the count its tooltip, and on a row the
         person may change, a dim clip that attaches one. **Attach…**, beside
         **Categorize…**, attaches documents to the rows ticked, every row included, those the
         person may change, and Activity says how many transactions they went on. These and
         a transaction's dialog attach documents already uploaded (S9.3), and never upload one:
         the **document picker**, titled **Attach Document**, opens from a button that says
         **Attach…**, with no noun, since the picker's **Kind** chooses what it attaches. It
         is the Documents list in small, its search, its **Kind**
         filter on Receipt (any other kind, or Any kind, chosen there) and its **Inbox** /
         **All** switch on Inbox, the documents ticked attached; with nothing in the inbox of
         that kind it says so and links to Documents. A transaction's dialog lists what is
         attached to it under **Receipts**. An account's
         *Transactions* tab is the same grid without the Account column. A
         transaction's dialog marks it reimbursable (S2.9), and its **In budgets** line names
         each budget counting it, what it counts as there, and that budget's **Leave out**
         switch (S7.3.5).
      2. *Rules* (`/ui/transactions/rules`): the user's categorization rules (S2.7), in two
         parts. On the left, **Add rule**, and beside it, while any transaction in the
         accounts the user can change is uncategorized, **Apply to N uncategorized**, which
         runs the saved rules (S2.7.4); under them the rules in order, each with its number,
         its conditions, what it sets, and **↑** and **↓**. On the right, the rule chosen
         (`/ui/transactions/rules/<id>`): its fields, which edit a draft (S12.15), and
         **Delete**; with none chosen, a line saying to choose a rule or add one.
         1. **Discard** and **Save** show while the rule holds changes, and go when it is put
            back as it was (S12.15.1). **Discard** puts it back; **Save** saves it.
         2. **Add rule** puts a new rule at the end of the list, chosen, its fields as a new
            rule has them, with **Discard** and **Save** showing; **Discard** takes it out of
            the list. Saved, it takes its own address.
         3. **Leaving a rule with changes**: choosing another rule, **Add rule**, the other
            tab, moving elsewhere in the app or the browser's Back asks first (S12.15.6).
         4. While the rule chosen holds changes, what acts on the saved rules (**↑**, **↓**,
            **Apply to N uncategorized**) is disabled, its tooltip saying *Save changes
            first*;
      3. *Tags* (`/ui/transactions/tags`): the user's private tags and the household's public
         ones (S2.6.1), by name, each as its chip (S2.6.1.5) with its kind (*public* or
         *private*), its color, and how many of the transactions and documents the user sees
         it is on, and what may be done with it, its row actions (S12.20.19) but for its color:
         1. **Make Public…**, on a private tag (shown off on a public one, *It is public
            already*), asks first and says it can't be undone; when a
            public tag has its name, it says the private tag's transactions and documents take
            that one and the private tag goes.
         2. **Rename…** and **Delete…**, on a tag the user may change: a private tag is its
            user's, a public one its maker's and an admin's. Another's public tag shows them
            off, the tooltip naming who may (*Only Jane or an admin renames it*). Delete asks
            first, naming how many transactions and documents it comes off; a public tag comes
            off everyone's.
         3. **Color**: the tag's color picker button (S17.3.10.9), a small swatch of its
            color, whose menu holds the palette's twelve colors (S12.8.1), the tag's own
            marked; a click on one sets it (S2.6.1.5.2). On a tag the user may not change, the
            button is off,
            its tooltip naming who may (*Only Jane or an admin changes its color*).
   4. **Portfolios**: the user's portfolios and those shared with them; a portfolio page with
      the charts of S5.2, its holdings (a data grid, S12.20: each instrument, loan and item a row,
      with its weight; a holding opening to its lots across the portfolio's accounts and its 👁
      to the holding's dialog, S5.2.3; Cash, Total and its options' capital at risk at its
      foot), and its
      *Projections*;
   5. **Positions**: open and closed positions across accounts, with stocks, options and
      crypto as filters, and P/L per S3.9. Its tabs are data grids (S12.20): an open position
      opens to its lots, what it has realized so far, its **Close…** and an option's other
      actions, and legs ticked are grouped as a strategy; a strategy opens to its legs, a closed
      one dim, the open ones' P/L and capital at risk at the foot; the Closed tab totals what its
      trades realized at its foot. `?basis=none` opens the Open tab with its Cost column
      filtered to no value, the positions with a lot missing its cost basis, and no other
      filter, as `?category=` does for Transactions (S12.2.3). **Add trade** opens the trade
      dialog, which records every kind of trade:
      1. **Its kind** is chosen in the dialog by its chips, *Stock / ETF*, *Option* and
         *Crypto*, never taken from the screen's filters (a filter isn't a choice). Positions'
         **Add trade** opens on *Option*; an account's own (its *Holdings*) on the kind the
         account holds, *Crypto* for a crypto exchange or a self-custody wallet and *Stock / ETF*
         for any other. Each kind keeps a draft of its own, so what was typed under one is still
         there when it is chosen again; **Record** records the kind shown.
      2. **A stock, ETF or fund, or coins**: its account, symbol, action (*Buy* or *Sell*),
         quantity (bitcoin in the person's unit, S1.6.4), price, fees (0 to start, S3.2) and
         date, and the cash paid or received once the quantity and price are given, fees
         included. A sale lists the lots held on its date to pick (S2.3), as the transaction
         dialog's does, naming under them what is not picked goes by (*What is not picked goes by
         the account's method: HIFO*); a fund's or coin's shares sold at average cost show
         *Average cost: no lots to pick* in its place. The accounts offered are those that hold
         the kind: for a stock, ETF or fund an investing account that holds securities, for
         coins a crypto exchange or a self-custody wallet.
      3. **An option**: its contract (underlying, call or put, strike and expiry), the trade
         (buy or sell, to open or to close), contracts, premium and fees (S3.2), and the cash
         paid or received, in any investing account.
      4. **Close…** on an open position opens the dialog on that holding, of its kind, named
         for it (*Close VTI*), in its account, with the trade that closes it: for shares or
         coins a sale of all held (a buy of all a short position owes); for an option its
         contract itself, buying to close a short one and selling to close a long one, all its
         contracts (S3.2);
   6. **Budgets**: the list of budgets, the active one first and then the scenarios, with
      **New budget** (its method and options, and **Estimate from history**, S7.1); for one
      budget, the month view with its reserves and moves (a month list of next month and the
      twelve before it, and `?month=YYYY-MM` in its address opening any month), **Where the
      money is**, the
      month's review, **Compare**, cash flow, trends, **Awaiting reimbursement**, recurring
      transactions and rules (S7.4). Beside the list, **Categories**: the household's tree,
      each with its kind, tax tag and who added it, with **Add category**, and for each its
      row actions (S12.20.19): **Merge…**, an admin's (S7.2.4), shown off on a category
      counted by its own rules (S7.2.3), and **Edit** (its name, parent, kind and tax tag;
      what the reader may not change shown locked, with why), whose dialog holds **Delete** as
      S7.2.3 allows. A category
      in use says in its dialog how many of its uses the reader can see and how many they
      cannot (*47 uses you can see, and 22 you cannot*; a transaction counts once, whatever
      its parts), and the refused delete says the same; **Find them**, while there are any
      the reader can see, closes the dialog (asking first if it holds changes, S12.15.6)
      and starts the *Find uses* tour (S12.17.6). Every list
      of categories to choose from (a transaction's and its parts', bulk categorize, a
      rule's, a plan line's, a loan's) ends with **New category…**, which opens **New
      category** over the dialog (S12.15.7) and chooses the one it makes;
   7. **Projections**: active projections first, with their tracking, then the scenarios;
      each with its inputs and the fan chart (S6);
   8. **Gifts**: *Upcoming* occasions, *Plans* (the gift plans the user gives in, then *Past
      plans*), *People*, *Gifts* (ideas to given, and received), and *Spending* by person,
      occasion and year (S7.7, S7.8). A plan's page holds its receivers, givers, gifts and
      spending per year against its budget; a person's page their details, their notes while
      there are any, the plans they receive in, the ideas for them, what was given to them over the years, and a
      **Documents** card as an account's (S12.2.2, S9.3), its documents seen as the person
      is (S9.6); and for a person who is a linked server's user, a read-only **Documents**
      card a link, under its server's name, of the documents it shares with the reader
      about them, each opening its file, saying the copy is locked, or that nothing is shared
      about them (S11.5.1.2.1);
   9. **Giving**: the year's target and progress, donations, organizations and the DAF
      (S7.9);
   10. **Taxes**: the tax-book picker (year and filers), **New tax book** and **Share**, then
       the panels of S8, with *Filings* and *Documents* (received and filed, S8.14–S8.17);
   11. **Documents**: **Show** as **Inbox** (`?show=inbox` opens on it), **Filed**
       (`?show=filed`, S9.10) or **All**, and **Kind** (any, or one kind of S9.9), with
       **Upload** and files dropped on the screen asking first *Receipt(s)?* and *Shared
       with* (the upload dialog, S9.1.1); searched, as **Cards** (a
       gallery, each document's picture with its payee, date, amount and what it is attached to)
       or as **Rows** (the data grid, S12.20: Picture, Kind, Date, Payee, Amount, Attached To, Tags
       (each a chip, S2.6.1.5) and Uploaded), the switch beside the search and kept in the
       browser. Both are one list read a block at a time (S13.8.5): the gallery wraps the
       cards into rows as the width holds and draws only those in view, its scrollbar covering
       every document. The rows filter by their columns on the server (S12.20.17), and those
       filters hold in the gallery too, which says how many beside the switch and clears them.
       An account's Documents tab is the same, of that account's;
   12. **Watchlist** *(small)*: instruments the user follows without holding them, theirs
       alone (S12.10.3.4). **Symbol** and **Add** put one at the end of the list, with
       **Coin** for a coin's ticker (S2.1); a symbol on the list already, or one with no price
       of its own (cash, a money-market fund), is refused at its field. Each shows its symbol,
       name, price (its quote through the day where it has one, else its last close, S4.4.1),
       the day's change against the last close before it, the year's change, its last 30 days
       as a line, and its source with the quote's delay and time or the close's day, *stale*
       when it is (S4.7); its **Remove** (×) asks first (S12.16). The toolbar says how often
       quotes are taken, or *Daily closes* while no enabled source quotes. With none, a line
       says nothing is on it yet;
   13. **Activity**: the changes of S10.8, newest first, in a data grid (S12.20): When,
       Affected (what the change is about, as it is named now: an account, a person, a group;
       — for none), Action (the change in words) and Who (the user or System, what they acted
       through under them). It is filtered by its columns (S12.20.17), on the server: When by
       the day in the reader's time zone; Affected by what the reader's entries are about, its
       checks grouped by kind (Accounts, People, Groups and the rest), a kind's check holding
       all of it; Action by text, matched against its kind of change's own words and the name
       of what it is about, not its details (a count, a field's values), and a change of a
       kind the message table does not hold (S17.3.11) against the words it was recorded with;
       Who is not filtered;
   14. **Alerts**: what needs the user's attention, with a live count on its badge (S12.11);
   15. **Users and Groups**, **Settings** (admins);
   16. the user tile's avatar and name are an entry of the navigation like the others (no
       menu, no underline), opening **Profile** (name, sex, birth date, notes, relationships (S10.10),
       email, avatar, password, two-step, alert emails, time zone (S14.9), the bitcoin unit
       (S1.6.4), assumptions for projections (S6.3), Connections (S18.6.4), access tokens, and
       **This Browser**: its **Reset State** forgets, after asking, all this browser keeps for
       MoolaKata (each grid's sort and columns, S12.20.4, the theme, the sidebar folded), and
       the page starts again from the defaults; the sign-in stays). Profile's top bar holds **Sign Out**, where every
       other screen shows the prices' age.
