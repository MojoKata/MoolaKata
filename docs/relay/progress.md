# Relay progress: settling mutation survivors, lane 2

Areas budgets, prices, people: 48 batches (docs/relay/batch-N.txt), whole functions of about 40 survivors, from the round's starting records (PR #704) at main 62ab54cb. One agent at a time; the coordinator checks each batch before the next starts. Proofs on donclaudio777/MoolaKata.

## Batch 1

Files: `web/server/tests/test_budgets.py` (six tests: Span/Members bounds, members' order less loans, a receiver's accounts, taken out then closed, an unknown user's active budget, a tree without a category's parent).

Counts: killed 17, standing 1, queued 3, bug 0, still left 0 (21).

- `moolakata.budgets.x_members__mutmut_9`: standing: filter. `BudgetAccount.deleted == false()`; the BudgetAccount access view reads its Effective view (NOT effectiveDeleted), so a scoped session hides a deleted row too.
- `moolakata.budgets.x_members__mutmut_33`: equivalent: `held` without `Account.id.in_(others)` is a superset of the owner's accounts, but it is only asked about rows in `others`, so the kept rows are the same (only the query's size differs).
- `moolakata.budgets.x_members__mutmut_49`: equivalent: same for `theirs` without `Account.id.in_(ids)`: only ids in `ids` are looked up in it.
- `moolakata.budgets.x_tree__mutmut_22`: equivalent: `Tree.loans` without the loan-type filter holds the viewer's other accounts too, but it is read only for a transfer's other half whose type is a loan type (`_actuals`, `other.type in _loan_types()` before `other.accountId in tr.loans`), so the same loans are found.

Proof: `donclaudio777/MoolaKata:46821967532`, killed 17, survived 4 (the four above).

Doubts:
- The three equivalents are each a filter narrowing a lookup set whose extra members are never asked about: the owner may prefer removing the filter (`remove:`) or keeping it for the query's size; listed as plain equivalents.
- `members_3` (order by fromMonth) is killed by pinning `ever()`'s order (accounts in the order they began counting); no requirement names that order, so the test states it as the budget's listing order.
- `agents` submodule was not initialised in the worktree; I ran `git submodule update --init agents` there to reach `mutate check`, which then needed a local run, so I tried the `members` changes with a throwaway test that rebuilt the function from its source (deleted, never committed).

## Batch 2

Files: `web/server/tests/test_budgets.py` (eight tests on `amounts`, `_counted` and `_counts`, called directly in an unscoped session on rows made there: both end dates and no deleted transaction or part; more than 500 transactions, each one's parts once, with no tree given; a payment to a loan the viewer can't see, whole by its category else in Loans; only money out to a loan is a payment; a split by its parts and a transfer category never; cash taken out adds up in Cash; spending less what is paid back; which categories count).

Counts: killed 28, standing 0, queued 3, bug 0, still left 0 (31).

- `moolakata.budgets.x_amounts__mutmut_64`: remove: the `if t.transferId else None` guard restates `others.get`: no half is keyed None, so `others.get(None)` is None anyway.
- `moolakata.budgets.x_amounts__mutmut_119`: equivalent: `counted = None` for `False`; `counted` is read only as `not counted`, so both read alike.
- `moolakata.budgets.x__counted__mutmut_2`: equivalent: `amount <= 0` lets a 0 amount in, but 0 + min(r, 0) is 0 for any positive r, and a reimbursable figure is refused unless 0 < r <= −amount (S2.9, `_check_reimbursable`), so a 0 amount carries none.

Also queued, for survivors counted killed (coordinator's note 3):

- `moolakata.budgets.x_amounts__mutmut_4`: remove: `amounts`' `tr` default (`tr or tree(s)`): every caller passes its budget's tree (`_month_view`, `_monthly`, `cash_flow`, envelope, plan); a tree without the budget would drop its leave-outs and see every loan. Killed by a direct call with none.
- `moolakata.budgets.x__counted__mutmut_3`: remove: `and amount < 0` in `_counted` restates the save's check that only spending carries a reimbursable figure (S2.9); killed by a direct call with money in.

Proof: `donclaudio777/MoolaKata:46828503219`, killed 28, survived 3 (the three above).

Doubts:
- `Transaction.deleted == false()` (19) and `Split.deleted == false()` (47) are counted killed, not "standing: filter": a budget's figures are always worked out unscoped (`month` refuses a user's session), so no access view applies and these filters are the only ones; a test with deleted rows in an unscoped session catches both. Batch 1's `BudgetAccount.deleted` (members_9), in the same unscoped path, might be killed the same way.
- `test_only_money_out_to_a_loan_is_a_payment` pins a 0-amount transfer to a loan, uncategorised, as listed to sort. Matching never pairs a 0 (`ledger.transfers.best`), but pairing by hand (`transferWithId`) allows it; if the owner would rather a 0 transfer never be listed, that is a code change, and mutant 76 then needs another look.
- The 500-transaction test makes 501 transactions and splits directly (about 0.3 s).
