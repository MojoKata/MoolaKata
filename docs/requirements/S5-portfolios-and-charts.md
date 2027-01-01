# S5. Portfolios and charts

1. **A portfolio** is a named set of accounts, owned by a user and shareable like an account
   (S10). A portfolio may include an account shared with its owner at `read`.
   1. **Viewers see the figures of only the accounts in it that are shared with them.** It
      names every account it is built from, by name, kind and id, to everyone it is shared
      with (S10.3.4): its value's count of accounts counts them all, and its returns by period
      list each, one not shared with the viewer marked *not shared*, with no figures. Such an
      account is left out of every figure, chart and holding the viewer sees, so the
      portfolio's value is the value of what is shared with them. Another's account shared
      with the owner is named only to one it is shared with too (R3.4). This holds across a
      link too (S11.3).
   2. **Sharing a portfolio** whose accounts are not all shared with the people chosen: the
      Share dialog names the accounts each of them sees by name alone, by the group or person the
      portfolio is shared with (a group by its name, not its members), and offers **Share these
      accounts too** (at read, and only for accounts the owner may share), each with the
      group or person the portfolio is shared with, so a group's members hold the accounts
      while they are in it (S10.5); a person gets a share of their own only for what no group
      of theirs gets. Declining keeps their figures from those people.
   3. A portfolio never includes an account from a linked server: linked data is shown only
      in its own window (S12.10).
2. **Charts each portfolio has:**
   1. **Value over time** (line or area; 1M, 3M, YTD, 1Y, 5Y, All, and a range brush), with
      contributions shown apart from growth, against a **benchmark** (SPY, VT, or a 60/40 mix of VT and BND rebalanced daily).
      A contribution is money that came in or left from outside, valued as the chart values
      it that day: cash, shares moved in or out, an item added or sold (at what its sale
      brought), a loan's opening balance and its draws; a move between two of the portfolio's
      accounts is none;
   2. **Performance**: time-weighted and money-weighted (IRR) returns per period, per account
      and per portfolio, the year to date's from the value on the last day of the year before,
      so January 1 has a return of its own; a period that begins before the history does
      (the year to date included) shows a dash, never a shorter period's return under its
      name, and so does a period with no money in it at any point, never 0.00%, its tooltip
      saying nothing was invested in the period;
   3. **Holdings**: what the portfolio holds, by account and by instrument, with each loan
      (what is still owed) and each item (what it is worth, S1.10) on a row of its own; its
      total is the portfolio's value. A weight is a share of what is held, cash and items
      included; a loan takes none. A holding shows its quantity, price (its source and day in
      its tooltip), **Day**, value, cost basis and gain, as an account's Holdings tab shows
      them:
      1. **Day** is the change on the price's own day against the close or typed price before
         it, when that one is at most 7 days older, so a gap in the closes never passes for a
         day's move; the cell's tooltip names the day (*Change on Fri, Dec 18*). A statement's
         value or a last trade shows a dash, and a cash or money-market fund's fixed $1 shows
         0.00%. The Total has no Day.
      2. A holding opens to its lots: an account's, or a portfolio's across its accounts, each
         lot naming its account.
      3. **The holding's dialog**, from the 👁 at its row's end, read only: its name, its
         price with its source and day, Day, value, cost basis and gain; a chart of its closes
         and the user's typed prices over the past two years, the buys ▲ and sells ▼ of the
         accounts in view marked on it, each mark's tooltip its day, quantity, price and
         account; and its lots (Acquired, Quantity, Cost/Share, Gain, Term, and Account in a
         portfolio);
   4. **Allocation**: what is held by asset class, at market value, as a donut with each
      class's share: cash, bonds, US stocks, international stocks, real estate, crypto and
      metals, each holding in the class a projection grows it by (S6.4.2.2); a home or land
      is real estate, a metal item metals, and any other item (a car, a collectible) or an
      option is *other*. What is owed (a loan, a card's balance, a short option) holds
      nothing and takes no share. It shows on the Holdings tab, and on the Dashboard
      over the user's net-worth accounts, where **Details** opens *All my accounts*.

   A portfolio of chosen holdings, allocation against a target with its drift and rebalancing,
   allocation by account type, sector, region or holding, income by month, and a holding's chart in candles come later ([F#561](https://github.com/MojoKata/MoolaKata/issues/561)).
3. **Net worth** on the Dashboard: assets minus liabilities over time, with the composition
   stacked by account group.
4. **Charts are drawn in the browser** from series the server computes (`GET
   /ui/api/portfolios/{id}/series?metric=value&range=1Y`). The server does the money
   arithmetic and the browser only draws.
