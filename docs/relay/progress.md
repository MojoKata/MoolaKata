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
