# S11.3. What a link carries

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
   too, for gifts and for the documents its server shares about them (S10.10.1, S11.5.1.2).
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
            receipts** (a receipt) or **Include documents** (any other kind) is ticked for
            them (S11.5.1);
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
