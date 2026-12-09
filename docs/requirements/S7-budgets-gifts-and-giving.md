# S7. Budgets, gifts and giving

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
      is*, on the next request (R3.4), and it counts again if it is shared again. An account
      not shared with a receiver is never named to them, nor its id given, nor its
      transactions' payees, dates or ids: not as a card's payment line, nor as where a reserve
      is held, which a `write` receiver's change to the line keeps (S11.3.1). What left or
      entered the budget from it (S7.3.2), landed in it or moved into it (S7.10.4), or awaits
      being paid back in it (S2.9), reads to them as *an account not shared* with the amount,
      its rows in one list added into one
      (what left apart from what entered, what was kept as its own apart from what moved in),
      so every total is the same.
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
      of S7.5 are looked for three years back, so a yearly bill has the three payments a
      series needs. A category with yearly or quarterly bills is proposed at those bills
      summed plus the average of the rest of its spending, monthly bills included, its detail
      naming each bill (*Housing › Insurance $7,140 a year: Allstate $2,400 a year, Geico
      $1,140 a year, and $300 a month besides*). With reserves on, an expense or savings
      category with such bills is proposed as a monthly line of a twelfth of the year, with
      the bills' yearly total as its reserve target ($595 a month toward $3,540); without
      reserves, or for income, as a yearly line of the year's total ($7,140 a year). Income
      is never proposed as a reserve (S7.10). Proposed amounts, and the bills a detail names,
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
2. **Categories** form a two-level tree (*Housing › Rent*). Each is an **expense**,
   **income**, **savings** or **transfer** category. A default set ships, and each category
   may carry a **tax tag** (charitable, medical, business, childcare, education, loan
   interest, property tax, retirement) that feeds Taxes (S8.7), and **Keep receipts for** a
   number of years, empty for ever (S14.10.1). The tree is the server's: one for the
   household, which every user reads, so a transaction's category means the same to everyone
   who sees it, in every budget (S7.12.6). No item owns a category, and none is shared.
   1. **Savings** is money put away rather than spent: a transfer into an account the budget
      doesn't count (S7.3.2), or a loan's principal (S1.9.7). A plan line in a savings
      category can name an active projection (S6.7) and shows its monthly contribution, in
      whole dollars rounded half up, beside the plan (*Retirement: $500 planned, your plan
      assumes $650*).
   2. **Shipped with the rest**: *Cash* (expense: cash taken out and spent, S7.3.2),
      *Savings* (savings: *Emergency fund*, *Retirement*, *Investing*, *Education*), and
      *Loan payments* (*Interest*, *Escrow*, *PMI*, *Fees* as expenses, *Principal* as
      savings, S1.9.7).
   3. **Who changes what.** Any user adds a category, at the top level or under one, with
      any kind and tax tag, and renames any category. Its parent, kind and tax tag are its
      maker's to change while nothing uses it (no transaction, split, rule, plan line, move,
      loan or category of its own names it; one deleted, or deleted with its account, its
      transaction or its budget, names nothing); after that, and for a shipped category or
      another user's, an admin's. **Keep receipts for** is an admin's (S14.10.1.1). A
      category nothing uses is deleted by its maker or an admin, a shipped one by an admin
      alone; one in use is merged instead (S7.2.4). Names are up to 60 characters, without
      *›*, and two beside each other differ by more than case. A category with categories of
      its own stays at the top. The shipped categories MoolaKata counts in by its own rules
      (*Gifts* and *Giving*, S7.7; *Cash* and *Fees and charges*; *Loan payments* and the
      categories a loan payment's parts count and are split in, S1.9.7) are renamed like any
      other, but keep their kind and are never deleted or merged away.
   4. **Merging** a category into another, of the same kind, is an admin's: everything
      that names it (transactions, splits, rules, plan lines, moves, a loan's whole-payment
      category) moves to the other, and it is deleted, in one change. A category with
      categories of its own merges into another top-level one, each of its own either moving
      across as it is or merging into one of the other's (of the same kind; one moving
      across can't keep a name the other's already have). Where a budget plans both, its plan
      becomes, month by month, past months too, one line with both amounts (a yearly one as
      a twelfth a month, to the cent, or a monthly one twelve times a year, as the
      surviving line is planned), on the surviving line's terms; what that line leaves unset
      (rollover, a reserve's target and account, a projection) the merged line gives, and two
      reserves' targets add up. A move between the two goes. A month marked reviewed shows
      what changed (S7.14). Before it merges, the dialog names the budgets the admin sees
      whose plans change.
   5. Every change to a category is recorded in Activity, with who made it and what it
      was and became, for every user (S10.8).
3. **Each period** has, per category, the **planned** amount, the **actual**, and what
   remains.
   1. **What counts**: the transactions in the budget's accounts, by their categories:
      spending as spent, income as received, savings as saved. A split transaction counts
      through its splits. A transaction is **uncategorised** while it has neither a category
      nor splits, or a split of it has none: the Transactions screen's *Uncategorised* filter
      lists those, and a month's count of them (S7.4) leaves out what the budget leaves out
      (S7.3.5). A refund in an expense category lowers its spending, in the month it lands.
      A pending transaction doesn't count until it posts. Matched transfers between
      two of the budget's accounts, and transfer categories, never count (S1.7).
   2. **Money leaving or entering the budget**: a matched transfer between one of the
      budget's accounts and an account it doesn't count counts like any transaction, by the
      category of its side in the budget: out to a brokerage account as *Savings ›
      Investing*, in from a savings account as income. One to or from a `cash` account counts
      as *Cash* unless given another category, so cash spent counts whether or not the cash
      account is in the budget. One with no category, or a transfer category, is listed under
      **Left the budget** or **Entered the budget** to sort, and counts nowhere until it is.
      A transfer of nothing moves no money: it counts nowhere, is never listed to sort, and is
      never money moved in (S7.1.6, S7.10.4).
      Whether the other side is one of the budget's accounts is judged by the accounts the
      budget counted that month (S7.1.7), whether or not the viewer can see that account: one
      they can't is named *an account not shared*, a payment to a loan they can't see counts
      whole in its category, and one whose account was deleted since still left the budget
      (*a deleted account*).
      Making or editing a budget names the accounts it leaves out that often receive transfers
      from its accounts (*Cash gets transfers from UMB Checking: include it?*).
   3. **Loan payments** count at the bank account they come from, as their loan says
      (S1.9.7): split by the schedule into the categories of its parts, or whole in one
      category. A loan account is never one of a budget's accounts. Only money out to a loan
      is a payment: a draw (a HELOC's) or an escrow refund into one of the budget's accounts
      is money entering the budget (S7.3.2).
   4. **Reimbursable** spending (S2.9) counts only the part neither awaited nor paid back;
      a payback paired with it doesn't count as income.
   5. **Left out**: a transaction left out of a budget (a car bought outright) counts nowhere
      in it, save in its account's balance: an envelope budget's cash for *To Budget*, and
      what a card owes, are the accounts' balances, which it still moves (S7.13). The switch
      is the budget's own, in the transaction's *In budgets* line (S12.2.3), and Activity
      records it.
   6. **Gifts and Giving** take their plans from the gift and giving plans, never typed
      twice: *Gifts* is a yearly line of the year's budgets of the gift plans the owner gives
      in (S7.7.4), and *Giving* a yearly line of the owner's giving plan's target (S7.9.1),
      each with a link to its plans.
   7. **Rollover** carries a monthly line's remainder into the next month when the line says
      so: what is unspent adds to it, what is overspent comes off it. Without rollover the
      remainder is forgotten at the month's end. A yearly line compares with the year to
      date and does not roll over.
   8. **Overspending** is covered within the month by a move (S7.11), or left at the month's
      end, where rollover carries it negative and no rollover forgets it; an envelope budget
      can take it from the next month's *To Budget* instead (S7.13.3).
   9. **Not in the plan**: spending in a category with no plan line is listed as such.
   10. **Kept once worked out**: a month's figures are kept, and worked out again when
       anything they come from changes (a transaction, a plan line, a move, a leave-out, in
       that month or one before it). **Refresh** on a month works them out again at once.
       They are worked out in two steps: the counted accounts' **monthly totals** (for each
       month and category, the signed total, what moved out and how many are
       uncategorised; for each month and account, its month-end balance and a card's amount
       owed; each recurring series), then the month's figures from those totals and the
       budget's own rows. A linked copy is sent the totals and works the figures out with the
       same second step (S11.3.1), so both sides show the same.
   11. **One reading of a line's month**, whatever its kind (a tracking line, a reserve, an
       envelope): what it **carried** in, what it **put in** (its plan, what was assigned, a
       reserve's deposit), what was **moved** in or out, what was **spent**, and what
       **remains**, always remains = carried + put in + moved − spent; what was **available**
       is carried + put in + moved. A yearly line's moves are the year's so far. An envelope's
       row also says what was charged to a card beyond what it held (**unbacked**, owed on
       the card, S7.13.2), so its spending and that are the category's spending.
   12. **The month's Spent card** (on the budget and the Dashboard): what was spent against
       the monthly lines and outside the plan, *of* what those lines had **available**,
       reserves included, and what is **left** (their remains less the spending outside the
       plan and an envelope budget's **unbacked** card spending), so a repair a reserve covers
       is never shown as over (S7.10.2). Unbacked card spending counts as spent and is named
       beside (*$310 on cards, not backed*), so the card holds every dollar spent against those
       lines even while a card's balance isn't backed (S7.13.2). Spending against a yearly line
       is compared with its year, and named beside (*and $1,140 against yearly lines*). An
       envelope budget's own month shows *To Budget* in the card's place (S7.13.1); its Spent
       card is the Dashboard's.
4. **Screens** (S12.2.6): the **Budgets** list, the active budget first (S7.12), then the
   scenarios, each with its method, accounts and owner. For one budget: the month's
   categories as progress bars (green, then amber at 90%, red over; a reserve as its
   balance against its target, S7.10), income against spending and saving, cash flow (a
   Sankey from each income category to the top-level categories spent or saved in, and what
   was left; one named like another is shown by its place in the tree, *Income › Interest*),
   trends of a category over 12 months, what is
   uncategorised and what left or entered the budget, to sort, **Awaiting reimbursement**
   (S2.9), the month's moves, **Where the money is** (S7.10.4), the month's review (S7.14),
   and **Compare** (S7.12.3). Reports and charts are on these screens; budgets have no
   export.
5. **Recurring** transactions (rent, subscriptions, salary) are detected from history and
   listed with their next expected date and amount. A missed or changed one is flagged.
   1. **A series** is three or more transactions in one account with the same payee (its
      reference numbers aside) and sign, at a weekly, two-weekly, twice-monthly, monthly,
      quarterly or yearly interval, give or take a few days, with amounts within half of
      the usual one. They are found in the last 15 months each time the list is shown. A series
      has a **schedule on the calendar**, found from its history: a weekday every one or two
      weeks, or the days of the month it mostly falls on (*the 1st and the 15th*, *the 15th
      and the last day*) every month, quarter or year, a day past a short month's end falling
      on its last day. Its next expected date, and any after it, come from the schedule, so a
      salary on the 15th is expected on the 15th.
   2. **Missed**: the next one is more than a few days late. **Changed**: the last amount
      moved 5% or more from the usual, flagged only where the amounts are otherwise fixed
      (a subscription, rent), since a utility bill varies anyway.
6. **Budget alerts** come from a user's active budget only (S7.12), raised as alerts to each
   user whose active budget it is, its owner or one it is shared with (S12.11):
   1. **Cash before payday**, for each checking account in the budget with recurring payments
      out (S7.5): when its balance, less the recurring payments expected from it before its
      next expected money in (income landing there, or a regular transfer in), would fall
      below zero, an alert names the account (*an account not shared* to a follower it isn't
      shared with, S7.1.1) and the day (*John's Checking dips below zero on the
      26th, before the transfer from Joint on the 1st*). It resolves when the figures no
      longer say so. The balance is carried day by day: every payment the schedules expect
      before the money comes in is taken off on its day (a weekly one each week), payments out
      before money in on the same day; one due today, or a few days late but within its
      series' tolerance, is expected today, and one later still is *missed* and not expected,
      for payments and money in alike. With no money in expected, the next 31 days count.
   2. Later ([F#572](https://github.com/MojoKata/MoolaKata/issues/572)): a category passing a threshold, a large transaction.
7. **Gift plans and occasions.** People are the household's (S10.10). On the Gifts screen
   users plan gifts together in **gift plans**, one for each occasion they give for: a
   Christmas plan, a birthday plan and an anniversary plan may all name the same people, each
   with its own budget and gifts.
   1. **A gift plan is for one occasion**, which sets its date:
      1. a **birthday**: exactly one receiver, whose birthday it is;
      2. a **wedding anniversary**: the couple, two people married to each other (a *spouse*
         relationship, S10.10.4), on the day their marriage began;
      3. a **holiday** from the shipped list (S7.7.2): one or more receivers;
      4. a **custom** occasion (a graduation, a housewarming, an anniversary other than a
         wedding): its name, its own date (a day its month has, 29 February among them), the
         year it began when known (it is no date of theirs before that year), and one or more
         receivers.

      Dates come from the person, their marriage or the holiday table, never typed, but a
      custom plan's: a birthday plan whose person has no birthday, or a wedding plan whose
      marriage has no start, has no date until it has one. A plan also has its **givers**
      (S7.7.5), its **receivers** (the people it is for), its **budget** (S7.7.4), a
      reminder **lead time** (14 days by default, 0 to 120), notes (sizes, likes, what they
      already have), and the people on linked servers who may read it (S7.8.5). It is named
      by its occasion and receivers (*Christmas: Emma and Jack*, *Lisa's birthday*), with
      each receiver's relation to the reader (*your granddaughter*, S10.10.5). Adding a
      receiver who is new here adds the person first, as S10.10.3 says. Changing a plan's
      occasion or receivers keeps its gifts; a receiver taken away who has gifts in it is
      refused until those gifts are for the others alone.
   2. **Holidays** ship as a list with their dates computed per year: fixed dates
      (Christmas, Valentine's Day), rule-based ones (Mother's Day, Father's Day,
      Thanksgiving), and lunar or lunisolar ones (Hanukkah, Diwali, Lunar New Year, Eid
      al-Fitr) from shipped tables. Any other occasion is a custom plan's (S7.7.1).
   3. **Upcoming occasions** come from plans: each plan the reader gives in whose date falls
      in the next 60 days, with its budget, the gifts planned so far, and what is planned and
      still missing for each receiver. As its date enters its lead time, a plan alerts each of
      its givers (S12.11), and the occasion shows on their Dashboard (*Lisa's birthday in 9
      days, no gift yet*). A plan with no receiver left (S7.8.6) has no more dates. Direct
      gifts (S7.8.1) and people without a plan raise nothing.
   4. **A plan's budget** is for the year, with optional amounts per receiver within it;
      spending shows against both, and either may be unset. A budget set in a year holds for
      the years after it until it is changed. *Gifts* in a budget is the yearly line of the
      budgets of the plans its owner gives in (S7.3.6). Making a gift plan asks whether to take
      the *Gifts* line out of the maker's active budget (S7.12) when it has one of its own, so
      the plans set it from that month.
   5. **Givers** are local users or groups (a group's members while they are in it). Every
      giver reads and changes the plan and its gifts; any giver adds or removes givers and
      deletes the plan, which deletes its gifts with it after asking. Whoever makes a plan is
      its first giver, and the last giver can't leave. Givers take the place of sharing: a
      gift plan has no Share dialog (S10.3). A receiver is never a giver (S7.8.5).
8. **Gifts.**
   1. **A gift** is for one or more people: a description, a **status** (*idea*, *planned*,
      *bought*, *given*, or *received* for a gift to the user, S7.8.3), its year (from 1900 to
      a hundred years on), its cost, where it was bought, a link (a web address, `http://` or
      `https://` and a host, up to 2,000 characters), notes, and receipts (S9). A cost is
      linked to its transaction, which needs write on its account and is recorded in
      Activity, or typed. One purchase can be split across several gifts. A gift is made one
      of two ways:
      1. **within a plan**: for one or more of the plan's receivers, never anyone else, and
         its occasion is the plan's; the plan's givers see it (S7.8.5);
      2. **directly**: for any people, and any occasion or none (a birthday, a wedding
         anniversary, a holiday, or one named); only its maker sees it.

      A gift is in a plan only when someone puts it there: whoever makes a gift may make it
      within a plan they give in, and its maker may put a direct gift into such a plan, whose
      dialog says the plan's givers will see it. Only its maker takes a gift out of its plan,
      to none or to another they give in. The server never moves a gift.
   2. **Ideas**: an idea is a gift with the status *idea* and no year, direct (its maker's) or
      within a plan (for some of its receivers, seen by its givers). Choosing it for a year
      gives it that year and makes it *planned*; every other status has a year. A person's
      page lists every idea the reader can see for them.
   3. **Gifts received** are always direct, with the status *received*: its people are whom
      it came from, with an occasion and its year, a **thank-you sent** tick, which no other
      status has, and its **receivers**: the user who records it and any other local users
      who got it with them (a couple). All of its receivers see it and tick the thank-you;
      only its recorder changes the rest.
   4. **History**: a person's page shows what was given to them over the years, from every
      plan and direct gift the reader can see, so it isn't given twice. A plan's page shows
      its spending per year against its budget, and each receiver's against theirs. A gift
      counts in its own year, the same for whoever reads it; linking its purchase offers that
      purchase's year. Per year: gift spending by person, everyone it was spent on with a
      row, and by occasion. Gift transactions are categorised *Gifts* in budgets (S7.2).
   5. **Who sees what**: a gift plan and the gifts in it are its givers'. A gift's maker
      keeps it, a direct gift is its maker's alone, and a received one its receivers'. **A
      receiver is never a giver**: a receiver's own user chosen as a giver is refused, and a
      giver group holding a receiver counts only its other members, which the Givers field
      says (*Family (not Mom, who receives)*). So no user ever sees a plan they receive in, or
      a gift for them before it is received, nor anything kept with it (a receipt, S9.6),
      however a group they are in is chosen. A plan may name **people on linked servers** who
      may read it, under their own heading in its dialog, never a receiver: a linked user
      whose person is one of its receivers is refused. It is sent to their server with its
      gifts as S11.5 says, a gift's documents only when **Include receipts** is ticked for
      them, and nothing of it reaches anyone else there.
   6. **A deleted person** leaves every plan's receivers. Gifts bought, given or received
      for them stay, still count in past spending, and show the person as *Lisa (deleted)*
      (R3.10). Ideas and planned gifts for that person alone are deleted with them, whoever's
      they are; one for others too loses only that person. A plan whose last receiver is
      deleted keeps its gifts and history, raises no more occasions, and shows under **Past
      plans**.
   7. **Gift-tax flag**: money a user gives one person in a year, across plans and direct
      gifts (the cash gifts they make, and contributions to any of the user's 529s, a
      five-year election counted as S1.8.2 spreads it), above the annual exclusion is flagged
      for Form 709 (S8.11). It stays per person, whichever plans the gifts were in.
   8. **Activity** records every change to a plan, its givers and its gifts (made, changed,
      put into or taken out of a plan, deleted) with who did it, what it was and what it
      became, its amounts never named (R3.8). A plan's entries, its gifts' among them, are
      seen by its givers at the time it is read; a direct gift's entries are its maker's.
      Receivers never see any.
9. **Charitable giving.**
   1. **A giving plan** per year, per user or per group (as budgets are): a **target** as a
      **percentage of income** (10% by default when one is set), or a fixed amount. It counts
      its owner's accounts only: sharing it shows them, and never reads the accounts of those
      it is shared with. A user may keep their own plan in any year, whatever is shared with
      them: the Giving screen shows their own giving and plan, and beside the year a choice of
      the plans shared with them that year. A donation or organisation added goes into the plan
      shown: one's own, or one shared to write, whose entries are its owner's and which its
      writers change and delete as its owner does (S10.3.2); to one shared to read, adding is
      shown off (S10.3.1). A donation added to another's plan draws only on its owner's
      accounts the writer may change: it is paid from one of them or from none (recorded
      without a transaction), records a transaction in one of them, and names one of them as
      its donor-advised fund; any other account is refused.
   2. **Income**, for the percentage, is one of: the year's transactions in *Income*
      categories (take-home pay, the default), a typed **gross income** (from a W-2 or a pay
      stub), or a typed estimate of AGI. The plan says which it uses.
   3. **Donations** come from transactions categorised with the tax tag *charitable* (S7.2;
      *Giving* and its sub-categories carry it), wherever the category sits, as Taxes counts
      them (S8.9), each split part a donation of its own with its transaction's date and payee
      (S7.3.1), or are recorded directly: the organisation, date, amount, and **type**: cash
      (card, cheque, transfer), **goods** (with their fair market value), **appreciated
      securities** (shares from a lot, S2.2: no gain is realized, and the deduction is the
      market value when held over a year, otherwise the lesser of the market value and the
      basis), a **qualified charitable distribution** from an IRA (from age 70½, up to the
      year's limit in the tax tables; checking the age, the limit and that it came from an IRA
      comes later, [F#563](https://github.com/MojoKata/MoolaKata/issues/563)), a **contribution to a donor-advised fund**
      (to no organisation yet, and named by its fund: a deleted one keeps its name, marked
      *(deleted)*), or a **grant** from one. Each type takes its own details alone (R3.11):
      shares name the lot they come from; cash, a QCD, shares and a contribution may name the
      account they were paid from, while goods are given and a grant is paid by its fund; only
      a contribution and a grant name a fund, only goods are described, and only a grant is
      marked paid later.
   4. **What counts toward the target**: everything that left the user's hands, with a DAF
      counted when it is funded (the default) or when it grants, as the plan chooses. A DAF
      contribution is never counted twice.
   5. **Organisations**: the name, EIN (optional), whether gifts to it are **deductible**
      (a 501(c)(3) charity, or not, such as a political campaign or a person), causes (tags),
      and **pledges** (an amount a month or a year, shown as expected donations). A pledge
      is counted from the month or year it was set in: each month's is **due** from its 25th,
      a yearly one's from December 1, and is met by what has been given to the organisation
      since (S7.9.3), a late gift meeting the oldest period first. A due pledge raises an
      alert to its owner (S12.11.1.3) that stays until what is due has been given. Changing
      the pledge's amount or period counts it again from the period it is changed in, and
      clearing it ends its alert: a period missed is forgiven only by the user's change.
      Deleting an organisation keeps the gifts made to it, which keep its name, marked
      *(deleted)*, and whether they are deductible.
   6. **The Giving screen**: given against the target and against the pace to date, the
      projected year end (what is given, and the pledges still expected: a monthly one's for
      this month less what was given to it this month, and for each month after; a yearly
      one's less what was given to it this year), giving by organisation, cause and type, the DAF's balance and its
      grants, the percentage of income over past years, and the donations missing an
      acknowledgement that the tax rules require (S8.9).
10. **Reserves** (a budget's option, S7.1.4): money set aside in a category month by month
    toward a **target**, for a cost that comes now and then (car repairs, a roof, a
    holiday).
    1. **A reserve** is a monthly plan line with a target. Each month it puts in its planned
       amount, but never more than reaches the target, and spending in its category takes
       from it. Its **balance** is worked out, never stored: last month's balance, plus what
       was put in and moved in, less what was spent and moved out. At the target it is
       **Funded** and puts in nothing; once spending draws it below, it puts in again. A
       target changes from a month on, as the plan does.
    2. **Shown** as its balance against its target (*$3,200 of $5,000, 64%*), with spending
       as a withdrawal (*−$700 Midas*), never as overspending while the balance covers it.
       Spending beyond the balance leaves it negative, carried until money is put back or
       moved in.
    3. **Kept**: a reserve always rolls over. Taking its category out of the plan, or its
       target off, asks first and names its balance; turning reserves off (S7.1.4) asks once,
       naming every reserve's balance, and plan lines set for later months lose their targets
       too. In a tracking budget that balance stops
       being kept: it is never carried into a line without a target, which carries only its
       own months. In an envelope budget it is money set aside: with the target off it stays
       in the envelope, now an ordinary line (*$300 stays in the envelope*, S7.13.3), and with
       the category out of the plan it goes back to *To Budget*. Set to $0 a month, it puts nothing in and keeps
       its balance. Taking out a rollover line or an envelope that holds money asks the same
       way.
    4. **Held in**: a reserve can name the account its money is kept in (*Ally Savings*), one
       of the budget's accounts, and different reserves can be held in different accounts (an
       emergency fund and the roof at Ally, the rest elsewhere). **Where the money is** shows,
       for each account reserves are held in, each reserve held there with its balance, their
       total, the account's balance, its withdrawals this month against **Withdrawals allowed
       a month** (S1.2), and **to move**: what the reserves held there have gained since each
       began (put in and moved in, less spent and moved out), less what the account holds for
       them. That is worked out from the account's own transactions since its reserves began,
       each in exactly one class: **moved** (a transfer to or from one of the budget's
       accounts that month), the **reserves' own** (spending or a refund, either sign, in a
       reserve's category, paid from this account), **landed** (S7.10.5) or the **account's
       own** (a fee, other spending, a transfer out of the budget). What it holds for them is
       what was moved in, net of what moved out, plus the reserves' own flows paid here, plus
       the landed money given to them. Which checking account a transfer came from doesn't
       matter. A repair paid from the account a reserve is held in is the reserve's own: the
       account stays backed, with nothing to move. A transfer in that is savings of the
       account's own, not the reserves', is listed there too and can be **kept as the account's
       own**, after which it doesn't count as moved in. When the reserves are ahead, the
       difference is to move from the account's **moved from** account (S7.1.6; *$345 to move
       from UMB Checking to Ally Savings*); when they are behind, after a repair paid from
       checking or a card, it goes back to it, summed into one transfer for the month (*$700
       to move from Ally Savings to UMB Checking*), with a warning when that transfer would go
       past the withdrawals allowed (*This would be the 7th withdrawal from Ally this month;
       it allows 6*); when they agree, the account is **backed**. When one account reserves
       are held in pays for a reserve held in another, the one holding it gives that much
       straight to the one that paid (*$200 to move from Marcus Savings to Ally Savings*), net
       of what it has given since and never more than either is out. An account whose balance is
       below its reserves' total shows the **shortfall**. A difference belongs to the account,
       never to one reserve, since one transfer covers several.
       MoolaKata moves no money: the transfer made at the bank arrives with an import and
       pairs by S1.7, and the account reads backed. A savings account with sub-accounts can
       give each reserve its own, exact. A reserve held nowhere reads *in the budget's
       accounts*. Each of the budget's cards shows there what it owes at the month's end, what
       was paid into it that month, and its interest and fees, net of what of them is given
       back in the month it is given back, so below nothing when more is given back than
       charged. Only the active budget says what to move (S7.12.2); a scenario shows its own
       figures.
    5. **Landed money**: money that arrives in an account reserves are held in other than by
       a transfer from the budget's accounts, and not in a reserve's category (its interest, a
       paycheck split into it, a transfer from an account the budget doesn't count; a refund in
       a reserve's category is the reserve's own, never landed) is listed under **Where the money
       is** as **unassigned** in every month until the user gives it, with a line for each
       reserve held there and one for the account's own (*not set aside*): the lines start
       spread among the reserves by balance, any may change, and what no line takes stays
       unassigned. Each line given something is a move (S7.11) of the month it is given in,
       the month it landed or a later one (a month before it is refused), saved together:
       $40 of November's interest given from December is December's, and
       November still shows it unassigned (R3.10). Money given to a reserve
       counts as moved in, so *to move* never asks for it again. While any of it is given, or
       any of a transfer in is kept as the account's own (S7.10.4), it stays money in: a change
       of its amount to money out or to nothing is refused at the amount, as giving it would
       be. In the budget it counts as it always does: interest as income, a transfer by S7.3.2.
11. **Moves** (a budget's option, always on in an envelope budget): a **move** puts an
    amount from one category to another, a reserve among them, for one month (*$40 from Entertainment to Dining,
    March*), and each one's available amount that month changes by it. Where the line rolls
    over, or is a reserve, the move carries on with its remainder. In an envelope budget a
    move can also come from or go to *To Budget* (*$50 more to Gifts this December*), or go
    into a card's payment line (S7.13.2).
    1. **Made by hand**, never on its own: an overspent row offers **Cover from…**, listing
       the categories and reserves with money left that month, the most first, so an
       emergency fund covers a hospital bill in *Health*; any row offers **Move**.
       A move has its amount, its month and an optional note.
    2. **Listed** in its month (**Moves**) and on both rows (*+$40 from Entertainment*,
       *−$40 to Dining*), and recorded in Activity. Deleting a move undoes it. A move in a
       past month changes that month and what carries after it, as any edit of history does
       (S2.8), and flags the month if it was reviewed (S7.14).
    3. **The budget's own**: two budgets over the same accounts keep their own moves. The
       owner and a `write` share make them; a `read` share sees them.
12. **The active budget and scenarios.** Each user follows at most one **active** budget,
    among those they own or that are shared with them. The others are **scenarios**, to try
    another method or plan beside it.
    1. **Make active** asks before turning off the one it replaces. It rewrites nothing:
       each budget keeps its months and its decisions, and Activity records the change. A
       user's first budget is made active.
    2. **Only the active budget** feeds the Dashboard's card (S12.2.1), raises budget alerts
       (S7.6) and says what to move (S7.10.4). A scenario shows a banner (*Scenario: not the
       budget you follow*) with **Make active** and **Compare**.
    3. **Compare** shows the active budget and one scenario side by side for a month or a
       range of months: per category, what is available, spent and remaining, the reserves'
       balances, and *To Budget* for an envelope budget, with the totals and where the two
       part. Over a range, a line's available is what it carried into its first month in the
       range plus what each month put in and moved (S7.3.11), so a carry is counted once and
       what remains is what its last month leaves.
    4. **Copy as scenario…** makes a budget with the same accounts and plan, in the method
       chosen (a tracking line becomes the same amount assigned each month, and an envelope
       line the same amount planned), with this month's moves when asked. It counts the
       accounts its maker can see, and a reserve held in one it doesn't count is held nowhere
       (S7.10.4), its target kept. A move comes along only as it is, never rewritten: one
       from or to *To Budget* or into a card's payment line into an envelope copy (a card's
       only while the copy counts the card), and landed money given or kept (S7.10.5) into
       either method while the copy counts the account it landed in.
    5. **Each user's own choice**: a household budget shared at `write` can be active for
       both, while one of them tries a scenario of their own; a scenario is shared as any
       budget is. A linked household's budgets are seen in its window, never made active
       here.
    6. **The same in every budget**: a transaction's category, splits, tags and reimbursable
       mark are the transaction's, and changing one says it changes every budget that counts
       it. A budget's own decisions are its plan, its moves and its leave-outs.
13. **Envelope budgets.** The money in the budget's accounts is handed out to categories
    each month until none is left to hand out.
    1. **To Budget** is the cash in the budget's accounts, less what its categories hold and
       what is set aside for its cards (S7.13.2). It starts in the budget's first month, from
       those accounts' balances that day, and there is none in the months before. Each month the
       plan's lines assign their amounts (a yearly line a twelfth of its amount; *Gifts* and
       *Giving*, the gift and giving plans' yearly lines (S7.3.6), a twelfth of their plans'
       year), a move from or
       to *To Budget* assigns more or less, and income adds to it as it lands. Landed money
       given to a reserve (S7.10.5) is assigned from *To Budget* into the reserve's envelope;
       what is kept as the account's own stays in *To Budget*.
       Below zero it shows red: more is assigned than there is.
    2. **Cards**: each card among the budget's accounts has a **payment** line, worked out,
       never stored. A charge to the card from a category with money in it moves that much
       from the category to the payment line, and a payment to the card takes from it. A
       part payment leaves the rest on the line, its cash still in the account that pays
       the card (S7.1.6) and not offered again by *To Budget*. A charge beyond what its
       category held leaves the category at nothing rather than below it, so the debt never
       adds to *To Budget*; that part, and a balance owed when the budget began, are **owed,
       not backed**, shown on the card's line until a move into the line covers them (from a
       category, *To Budget*, or a *Card payoff* reserve whose target is the amount owed).
       Interest and fees are spending in their category.
    3. **A category's balance** always carries into the next month. One overspent at the
       month's end is carried negative (the default), or taken from the next month's *To
       Budget* when its line says so.
    4. **Money leaving** the budget's accounts (S7.3.2) leaves *To Budget*'s cash with it.
14. **The month's review**, offered from the 1st for the month before: what was overspent,
    what is to move (S7.10.4), what is left in *To Budget*, and what is uncategorised or left
    or entered the budget, to sort, each with its action. **Mark reviewed** records who and
    when, for everyone the budget is shared with, and keeps the month's figures as each of
    them sees them (S7.1.1). A reviewed month whose figures later change (a late transaction,
    a recategorised one, a move in it) is flagged *changed* to each person whose own figures
    changed, with what changed, until it is reviewed again; one it is shared with after the
    review sees who reviewed it, with nothing changed, until it is marked again. What changed:
    a planned line's spending or plan, spending in a category outside the plan, each named,
    the count uncategorised, what left or entered the budget to sort, and each of the month's
    totals (spent, income, saved, *To Budget*) that changed. Months are never locked, since history can be edited (S2.8).
