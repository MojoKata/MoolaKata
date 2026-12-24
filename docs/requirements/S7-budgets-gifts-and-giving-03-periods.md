# S7.3. Each period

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
      of the budget's is named all the same (S10.3.4), any other they can't see is named *an
      account not shared*, a payment to a loan they can't see counts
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
       They are worked out in two steps: the counted accounts' **monthly totals**, then the
       month's figures from those totals and the budget's own rows. The totals are kept for
       each month, account and category: the signed total and the first day it was counted
       (which orders a card's charges, S7.13.2); and for each month and account, what moved
       out to or in from accounts the budget doesn't count with no category to count it by
       (S7.3.2), how many of its transactions are uncategorised, and, in an envelope budget,
       its month-end balance and what the budget's own accounts paid to it as a card
       (S7.13.2). A month's figure for a category is the sum over its accounts. A linked copy
       is sent the totals of every month the budget has figures for, from the first
       transaction of an account it counts, and works the figures out with the same second
       step (S11.3.1), so both sides show the same; what is listed to sort and the month's
       moves too, from the transactions and moves the copy holds. A plan from history
       (S7.1.5) is proposed from the
       transactions themselves, at the source alone: a linked copy is read-only.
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
