# S2. Holdings, lots and transactions

1. **Instruments** are kept once per server: symbol, name, class (`cash`, `equity`, `etf`,
   `mutual-fund`, `money-market`, `bond`, `option`, `crypto`, `metal`, `other`), and for
   options the underlying, right (call/put), strike, expiry and multiplier (100 by default). A
   symbol names one coin and one listed security at most: a coin and a share may share a ticker
   (SOL is Solana and ReneSola), so a file's symbol is looked for among the coins in an
   exchange's or a wallet's account and among the rest elsewhere, a CUSIP first. A security
   known by its symbol alone (typed in a trade, or named so in a CSV or on a statement) is a
   mutual fund when the symbol is five letters ending in X, a listed share when it is any other
   ticker, and a coin in an exchange's or a wallet's account ([G#576](https://github.com/MojoKata/MoolaKata/issues/576): correcting one). An
   option's symbol follows OCC (`AAPL  261218C00250000`); it is stored as people read it, `AAPL
   18DEC26 250 C`, and shown as `AAPL 18 Dec 26 250 C`.
2. **Lots** are created by buys and by transfers in with a cost basis. Every lot is made by
   a transaction: value that arrives comes with what moved it in, so returns count it as money
   in, not growth (S5.2). A transfer in takes its
   lots as they were bought: each with its day bought, quantity and basis, adding up to the
   shares moved in, so a sale's term and gain count from the day bought, not the day they
   arrived. One paired with a transfer out of another of the owner's accounts carries that
   one's lots instead (S1.7.1). A transfer in without its lots (a broker's file says nothing
   of them) is one lot marked *day bought missing* and *basis missing*: its term shows as
   unknown, and Taxes lists it until both are typed (S8.4). What is known of a lot goes with it
   wherever it goes: a sale from it has its term unknown and its Form 8949 date *VARIOUS*, and
   Taxes lists the sale too; a symbol change, spin-off or merger carries the mark to the new
   shares. Editing the transfer's date moves only a lot whose day bought is missing. The
   shares' basis is their lots' together, missing while any lot's is; typed lot by lot, each
   lot takes its own. A buy, a reinvestment or coins received as income make one lot of their
   day; a trade's lots follow it as it changes, its kind among what they follow.
   Lots typed again change in place, in order, each keeping its identity, so a sale's pick of
   one holds (S2.3).
3. **Sales consume lots** by the account's **lot method**: FIFO (the default), LIFO, HIFO,
   specific identification (chosen per sale: its lots picked where the sale is typed, in the
   transaction dialog or the trade dialog, S12.2.5), or **average cost** (mutual funds, and crypto
   where elected: a listed share in an account set to average cost is sold first in). A sale
   picks from any lot it holds that day, those carried in by a paired transfer among them, and
   what it doesn't pick goes by the lot method recorded on it: FIFO, LIFO or HIFO, first in
   under specific identification and for a listed share under average cost. A fund's or coin's
   shares sold at average cost are one pool and take no picks: a sale of them that names a lot
   is refused. A
   change that takes a picked lot away (its trade deleted, its kind changed, its shares typed
   again as fewer lots) or leaves it less than was picked asks first, naming the sale;
   confirmed, the sale's picks go and it takes its lots by its method. The method in force at the sale is recorded on it, however the sale arrives
   (typed, imported or synced); changing an account's method applies to the sales after the
   change, and the wash sales are worked out again (S3.8.4). A sale's transaction lists its
   picks (each lot, when it was bought, its basis and how many it took); a gift of shares'
   (S7.9.3) lists the lot it gave the same way, to read only, since its donation names it.
4. **Corporate actions**: splits, reverse splits, symbol changes, spin-offs (manual basis
   allocation), mergers (cash and/or stock) and return of capital adjust lots, never history.
   Return of capital is spread over every lot of the holding by quantity, a lot without a basis
   keeping its share until its basis is entered; what exceeds a lot's basis is a capital gain.
   1. **Recorded** on Positions with **Add corporate action** (or read from a broker's file, for a
      split), and nowhere else: the holding (for a split, also a stock only whose options
      are held, S3.10.1), the date, and what the action needs. The holdings offered, and the
      shares and options it reaches, are those held at the end of its date, so an action
      recorded late reaches shares sold since. Each lot keeps the day it was acquired and
      any holding period a wash sale tacked to it.
   2. **A split** multiplies every lot's shares by its ratio, the basis unchanged.
   3. **A symbol change** moves every lot whole to the new symbol.
   4. **A spin-off** gives new shares at its ratio for each one held, and moves the share of
      each lot's basis the company states (its Form 8937, typed in percent) to them; the rest
      stays with the shares held.
   5. **A merger** moves every lot to the acquirer at its ratio. Cash paid besides the shares
      is a gain only as far as the lot's gain goes, worked out from the acquirer's price that
      day (IRC §356); the new shares' basis is the old less the cash plus that gain, and the
      gain is a row of Form 8949. A merger paid all in cash is a sale of every lot, by the
      account's lot method as any sale (average cost included, S2.3). The cash
      for each share is asked of every merger, `0` for one paid all in shares (**Min: $0.00**
      fills it in, R3.11): a blank is refused, so cash left out is never read as none.
   6. **A short position** (S3.4) follows the action as a long one does: a symbol change
      moves it whole, a spin-off moves its share of what the short brought in to a short of
      the new shares, a merger moves it at the ratio, and a merger paid all in cash closes it
      at the cash, its gain short-term. What the cash of a merger paid in cash and shares
      counts for on a short is open ([G#577](https://github.com/MojoKata/MoolaKata/issues/577)):
      the short is carried at the ratio.
   7. A move between instruments is a pair of transactions, one on each; deleting either
      deletes both, after asking. Options on the shares are adjusted as S3.10 says. An
      action's transactions keep the figures it made them with: only their memo, category,
      tags and cleared mark change, and a move's two are never let go of each other nor paired
      with another.
   8. **The action is kept** as typed, its transactions made from it: deleting the action, or
      one of its transactions, undoes it whole. One read from a broker's file is its
      transaction alone.
5. **Dividends and interest**: qualified and ordinary dividends, reinvestment (the income
   plus a buy: a sweep's income reinvested is interest, as a bank money market account's is,
   and any other income a dividend, a money market fund's an ordinary one), and capital-gain
   distributions, with the classification the 1099 will use. A
   capital-gain distribution is an investing account's alone: only a fund pays one, into the
   account that holds it.
   1. **A reinvestment's income** is its income row, counted once; the buy carries none.
      Typed, a **Reinvested dividend** is one entry that saves both, the income coming in and
      the buy going out, so its cash nets to none. They are kept as one action, as S2.4.8
      keeps a corporate action: the income's figures are the reinvestment's, changing it
      changes them, the income is never paired as a transfer, and deleting either deletes
      both. One read from a broker's file is its transactions as the file gives them.
6. **Bank transactions** have a payee (normalized by **payee rules**), a category (S7.2), an
   optional split across categories (its parts listed in the order they were added, typed
   or made by **Split by Lines…** from a receipt's lines, S9.8.9.4), a memo, tags, documents,
   and a reimbursable mark (S2.9).
   1. **Tags** are **public** or **private**, on transactions and on documents (S9.6.1) alike: a
      new tag is private unless its maker turns **Private** off as they make it (S12.18.12.1).
      A public tag is the household's: it shows with the transaction or document as one of its
      fields to everyone who can see it, people on a linked server among them (S11.3.1,
      S11.5.1), and anyone who can change the transaction or document adds or removes it, as
      tagging is an edit. A private tag is its user's own: seen and set by them alone, and it
      never crosses a link (S11.5.2). Either kind is put on only what its user can change: one
      who only reads a transaction or document adds neither to it, as a private tag may be made
      public onto it (S2.6.1.1), and takes no public tag off it; they may take their own
      private tags off it. Its tag box then shows their private chips with their × live and
      the rest off (S12.18.12).
      1. **Made public, never private.** A private tag can be made public, never the other
         way. When a public tag of its name is there already, every transaction and document it
         is on, and every rule that sets it, takes that public tag instead and the private one
         goes. Made public, the tag is set publicly on everything it is on, so it is refused
         while it is on any transaction or document its user can no longer change, the refusal
         naming how many: *On 3 transactions you can only read: take it off them first*.
      2. **Names.** A public tag may share its name with users' private tags; a private tag
         isn't made while a public one has its name, case aside.
      3. **Renamed, given another color or deleted** by whoever made it, and by an admin,
         when public; a private one by its user.
      4. **Transactions › Tags** (S12.2.3.3) lists them: the user's private tags and the
         household's public ones, each with its kind, its color and how many transactions and
         documents it is on.
      5. **How a tag looks.** Wherever a tag shows as a chip (a tag box, a list's Tags column,
         a rule, the Tags page), the chip is drawn in the tag's color, its name always beside
         it, so color is never the only sign. A private tag's chip also shows a small padlock,
         its tooltip *Private: only you see it*.
         1. **Its color** is one of the palette's (S12.8.1), the colors charts draw with
            too, so it reads in the dark and the light theme alike. It is stored on the tag, as
            its key, and given when the tag is made: the one it is made with, or, made without
            one, the next in turn: the count of tags its maker sees then (their private tags and the household's public ones), modulo the palette's
            size, so tags made one after another differ. A color that is none of the palette's
            keys is refused, at the color (*Color must be one of the palette's colors*).
         2. **Changed on the Tags page** (S12.2.3.3), with the tag's color picker button
            (S17.3.10.9), by whoever may rename the tag (above): a
            public tag's by its maker or an admin, so everyone sees the color they chose; a
            private one's by its user. Making a private tag public keeps its color, and one
            that takes a public tag of its name instead takes that tag's.
7. **Categorization rules**, which are also the **payee rules** of S2.6: an ordered list per
   user, in **Transactions › Rules**, first match wins.
   1. **What a rule matches**: the payee as the institution wrote it, by text it contains (case
      aside) or, after `re:`, a regular expression (RE2's syntax, with no back-references,
      look-arounds, atomic groups, possessive repeats or conditionals, each refused in those
      words; case aside unless the pattern turns it on with `(?-i)`; at most 200 characters);
      and, when given, an amount range
      (from and to, of the amount without its sign), a direction (money in, money out, or
      either) and one account.
   2. **What it sets**, one or more of: the **category**; the **payee** shown (*Rename to*),
      the institution's text kept beside it; and **tags** (S2.6.1), a public one only on a
      transaction the rule's user can change.
   3. **On import** (a file, a statement or a connector's fetch), the rules of the user who
      imports are applied to each new row that is a bank transaction (not a trade) and not a
      transfer between the owner's accounts (S1.7). A row's category is set only when it has
      none, and a split is never touched.
   4. **On demand**, *Apply to the uncategorized* runs the user's rules over the uncategorized
      transactions in the accounts they can change, and says how many it set; Activity records
      that count, never an amount (S10.8).
   5. **The list**, on the *Rules* tab (S12.2.3.2), shows each rule's conditions and what it
      sets, and adds, edits, deletes and moves a rule up or down; each change is recorded in
      Activity as a rule change. A rule
      whose account or category was deleted shows it as deleted; one whose account went
      matches nothing. Rules are their user's own: never shared, and never across a link
      (S11.5.2).
   6. **From a transaction**: its dialog offers **Make Rule**, which opens **New rule** over
      it (S12.15.7): the *Rules* tab's fields, the payee and category filled in. Its **Save**
      makes the rule, and the transaction's dialog stays as it was.
   7. **The receipt reader** passes the merchant it read through the uploader's rules: a rule
      that renames a payee renames the merchant the same way (S9.8.2.5.3).
8. **Editing history** is allowed. Every derived figure (balances, lots, gains, budgets,
   charts) follows on the next request. A change that moves a closed tax year's realized
   gains asks for confirmation first.
   1. **A closed year**, for an account, is one whose tax book counts the account and has its
      federal return filed or accepted (S8.15). While an amended federal return for that tax
      book is being prepared (not started, in progress or rejected), the year is open again
      and changes ask nothing; once the amended return is filed, the year is closed again.
   2. **Every write is checked**, whatever makes it: a transaction added, changed or deleted, a
      lot picked, a trade of options or its end, a corporate action, a trade in another account
      or a spouse's that makes or ends a wash sale (S3.8), an account deleted, an account added
      to or left out of the tax book, a marriage recorded, a statement or a file imported. Once
      its changes are in, the closed books of the households it touched are worked out as they
      were and as they would be. When it moves a closed year's realized gains, it asks first,
      naming each year's move (*Change the realized gains of 2025 by +$60.00, a year whose
      return is filed? The return may need amending, and the tax book lists the change*), as
      a save's question (S12.15.4, S13.8.11.5), whose answer makes it (a statement's review:
      **Import It**). A change that moves no closed year's gains (a
      memo, a category) asks nothing. A write no one is there to answer (a file read in the
      background, a Connection's file, an option expiring on its own) is kept, and recorded as
      below.
   3. **A change made anyway** is recorded on each tax book that closed the year: the account,
      how much the change moved the year's realized gains, and who made it. The tax book shows
      it until an amended federal return is added or someone chooses *No amendment needed*
      (S8.15).
9. **Reimbursable** spending: a transaction, or one split of it, can be marked as to be paid
   back, with how much (all of it unless said otherwise) and optionally by whom (*Acme Corp*,
   *Sam*). It keeps its category, for taxes and reports. A transaction is marked whole or by
   its parts, never both: a mark on both is refused at the mark (*Must be paid back whole or by its
   parts, never both.*).
   1. **Awaiting**: a mark not yet paid back in full is listed under **Awaiting
      reimbursement** (S7.4) with its age, and budgets don't count the part awaited (S7.3.4).
   2. **Paybacks**: a deposit, not a transfer, within 90 days after the spending, is offered
      to pair with it: one of the amount awaited first, then smaller ones, then larger ones,
      each oldest first; the owner confirms it or picks another, by **Pair Payback…**, its
      row action (S12.20.19), shown off while no deposit is offered (*No deposit to pair it
      with yet*).
      One deposit can pay back several (an expense report). The paired part of a deposit
      doesn't count as income; the rest counts by its category.
   3. **Never paid back**: lowering the amount to what was paid back, or taking the mark off,
      makes the rest count as spending again, in the month it was spent.
   4. **The transaction's own**: the mark is the same in every budget (S7.12.6). Activity
      records marking and pairing, never an amount (S10.8).
