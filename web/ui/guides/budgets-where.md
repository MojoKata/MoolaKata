# Where the Money Is

For each account reserves are held in: what they hold, what was moved there, and what is to move
there or back. And for each card in the budget, what it owes and how it is paid: spending counts when
charged, and paying the card moves nothing in a tracking budget.

![Budgets: Where the Money Is](shots/budgets-where.png)

A scenario is marked **scenario**: the figures are its own, and only the active budget says what to move.

## Month

The month whose figures are shown.

## Budget

Which budget's reserves and cards.

## Refresh

Works the month's figures out again at once; they are kept once worked out, and worked out again
on their own when anything they come from changes.

## Keep as Account's Own {#keep-own}

A transfer into the account from the budget's accounts counts as money moved in for the reserves.
When it is savings of the account's own instead, keep it as the account's own: it then does not count
for the reserves, and **to move** no longer asks for it back. It is off on an account not shared
with you: only someone it is shared with keeps what moved into it.

## Unassigned

Money that landed in the account other than by a transfer from the budget's accounts: its interest,
a paycheck split into it, a transfer from an account the budget does not count. A refund in a
reserve's category is not among it: it is the reserve's own already. **Assign** gives it
to the reserves held there or keeps it as the account's own. Given to a reserve, it counts as moved
in, so nothing more is asked to move for it. On an account not shared with you, what landed there is
one amount, and **Assign** is off: only someone it is shared with gives it.

## Shortfall

The account holds less than its reserves' total: their balances say more is set aside there than it
has. The shortfall is the account's, not any one reserve's: each keeps its balance, and money moved
into the account covers them all.

## To move

What the reserves gained since they began, less what the account holds for them: what was moved in
from the budget's other accounts, what was spent or refunded in a reserve's category from this
account itself, and the landed money given to them. A repair paid straight from the account leaves
it backed. When the reserves are ahead, move the difference there from the account it is moved from;
after a repair paid from checking or a card, it goes back, summed into one transfer for the month.
When this account paid for a reserve another account holds, that one gives it straight here (*$200
to move from Marcus Savings to Ally Savings*). MoolaKata moves no money: make the transfer at the bank, and once it is
imported and paired the account reads **backed**. Money of the account's own does not count, and a
warning shows before a move back would go past its **Withdrawals allowed a month**.
