# S7.1. Budgets

1. **Budgets are per user, or per group** (a household budget a group shares at `write`).
   A budget covers chosen accounts and is monthly, with yearly lines where a category is
   planned by the year.
   1. **Shared like an account** (S10.3): its owner chooses its accounts, shares it, and
      deletes it; a `write` share also changes its plan, its moves and its leave-outs. Its
      actuals count every transaction in its accounts. Its receivers see the figures from the
      owner's own accounts, and from an account shared with the owner only if that account is
      shared with them too, so a budget never passes on an account someone else shared (R3.4).
      An account shared with the owner counts only while it is: once its share ends, it
      leaves every month of the budget, past ones included, its alerts and *Where the money
      is*, on the next request (R3.4), and it counts again if it is shared again. The accounts
      it counts are named to its receivers, by name and id, shared with them or not
      (S10.3.4): as a card's payment line, where a reserve is held, in an alert. Of an
      account not shared with a receiver nothing more is shown: never its transactions'
      payees, dates or ids. What left or entered the budget from it (S7.3.2), landed in it or
      moved into it (S7.10.4), or awaits being paid back in it (S2.9), reads to them as that
      account's name with the amount, its rows in one list added into one
      (what left apart from what entered, what was kept as its own apart from what moved in),
      so every total is the same, and none of it is theirs to sort, give, keep or pair. A
      `write` receiver may cover such a card's line (S7.13.2), and their change to a reserve's
      line keeps where it is held.
   2. **The plan holds from a month on.** A change applies from the month it is made in,
      so past months keep the plan they had; a category taken out of the plan stops from
      that month. A plan line on a parent category counts its children that have no line of
      their own: each transaction counts against one line at most, its category's, else its
      parent's, so no spending is counted twice in either method. **Edit plan**
      and **Estimate from history** show the plan as it holds that month, each line as stored,
      never the month's figures (which add what carried over and the month's moves), so saved
      unchanged they change nothing; a line is taken out by its ✕, from that month (S12.15).
      Taking out is a state of its own, never an amount: a line of $0 stays in the plan, puts
      nothing in, and keeps what it holds (a reserve's balance, a rollover line's remainder,
      an envelope), so $0 pauses a line.
   3. **A method**, chosen when the budget is made: **tracking**, a plan per category
      compared with what is spent, received and saved (S7.3), or **envelope**, where the money
      in the budget's accounts is handed out to categories until none is left to hand out
      (S7.13). A budget keeps its method; **Copy as scenario** (S7.12.4) makes one with the
      other.
   4. **Options**, chosen when the budget is made and turned on or off later in its settings,
      so a budget shows only what it uses: **reserves** (S7.10) and **moves** (S7.11). Its
      owner, or anyone it is shared with at `write`, turns them on or off. An envelope budget
      always has moves. Turning reserves off takes every target off from that
      month on, as if taken off line by line, after the same question naming each reserve's
      balance (S7.10.3); earlier months keep their plan (S7.1.2), and turned on again the
      budget starts with none.
   5. **Estimate from history**: making a budget, or later from its plan, offers a plan line
      per category from its average over the last 3, 6 or 12 months, as the user picks:
      monthly where it was spent in most months, yearly otherwise. The recurring transactions
      of S7.5 are looked for three years back, a yearly bill's payments among them. A category
      with yearly or quarterly bills is proposed at those bills summed plus the average of the
      rest of its spending, monthly bills included, its detail naming each bill (*Housing ›
      Insurance $7,140 a year: Allstate $2,400 a year, Geico $1,140 a year, and $300 a month
      besides*). A bill's payments come out of each category's spending as the budget's figures
      counted them (S7.3), so none is counted twice: a split payment's parts each from its own
      category, a reimbursable one's counted part, a loan payment's parts in the loan's
      categories, and one between two of the budget's accounts from none. With reserves on, an
      expense or savings category with such bills is proposed as a monthly line of a twelfth of
      the year, with the bills' yearly total as its reserve target ($595 a month toward $3,540);
      without reserves, or for income, as a yearly line of the year's total ($7,140 a year).
      Income is never proposed as a reserve (S7.10). Proposed amounts, and the bills a detail names,
      are whole dollars, rounded half up. Each proposed line is kept, changed or dropped before
      the plan is saved.
   6. **Where money comes from**, worked out from the budget's accounts, with nothing to set
      while their history is clear: each card's **paid from** account, learned from its paired
      payments (S1.7) and changed only where the history is mixed; for each account reserves
      are held in, its **moved from** account (S7.10.4), proposed from the account that most
      often transfers into it and changeable; and, until there is history, the budget's
      account receiving the most income. A household with several checking accounts and a
      card for each spouse needs no account named as the main one.
   7. **Its accounts over months** (R3.10): each account counts from a month (or since the
      budget began) to a month (or still). Adding an account, or taking one out, in the
      budget's settings counts from a month chosen, this month unless another is: months
      before it keep the accounts they had. One taken out from the month it began counts in
      none. A closed account counts up to the month it closed (S1.2); a deleted one, a
      correction, in none. Its accounts are listed in the order they began counting toward it.
