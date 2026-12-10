# S7.9. Charitable giving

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
      marked paid later. Its amount is more than zero; one recorded from a transaction already
      here gives what left the account, so a transaction of money coming in, or of nothing,
      is refused.
   4. **What counts toward the target**: everything that left the user's hands, with a DAF
      counted when it is funded (the default) or when it grants, as the plan chooses. A DAF
      contribution is never counted twice.
   5. **Organisations**: the name, EIN (optional), whether gifts to it are **deductible**
      (a 501(c)(3) charity, or not, such as a political campaign or a person), causes (tags),
      and **pledges** (an amount, more than zero, a month or a year, shown as expected
      donations). A pledge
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
