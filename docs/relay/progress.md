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

## Batch 3

Files: `web/server/tests/test_budgets.py` (eight tests: a transfer's other half read by its id, past the first 500 ids, none deleted and nothing not asked about; each payment to a loan counted whole adds to its category; a split loan payment counts only the parts it has; what still needs a category, by accounts, both end dates, never deleted or left out, none with no accounts; a budget's plan lines, never a deleted one; an account row deleted counts in no month; what a line is compared with, a Decimal 0 when nothing; a line's state, under, near from 90%, over).

Counts: killed 26, standing 0, queued 9, bug 0, still left 0 (35).

- `moolakata.budgets.x_other_halves__mutmut_7`: equivalent: a step of 1 reads overlapping chunks `ids[i:i+500]` that still hold every id, so the same halves are found (only more queries).
- `moolakata.budgets.x_other_halves__mutmut_30`: equivalent: chunks of 501 from steps of 500 overlap by one id, so the same halves are found.
- `moolakata.budgets.x_other_halves__mutmut_16`: equivalent: `.join(Account, None)` infers the same `Account.id == Transaction.accountId` from the one foreign key between them; same query.
- `moolakata.budgets.x_other_halves__mutmut_18`: equivalent: `.join(Account)`, the same inference as 16.
- `moolakata.budgets.x_other_halves__mutmut_36`: equivalent: unread text, the `unscoped=` reason.
- `moolakata.budgets.x_other_halves__mutmut_37`: equivalent: unread text, the `unscoped=` reason.
- `moolakata.budgets.x_month_view__mutmut_3`: equivalent: unread text, `Unscoped`'s message (`None`); the refusal itself is still raised.
- `moolakata.budgets.x_month_view__mutmut_4`: equivalent: unread text, `Unscoped`'s message.
- `moolakata.budgets.x_month_view__mutmut_5`: equivalent: unread text, `Unscoped`'s message.

Also queued, for a survivor counted killed (coordinator's note 3):

- `moolakata.budgets.x__count_loan_payment__mutmut_47`: remove: `and cat` restates the save's check that a split loan names every part's category (S1.9.7.1, `ui/loans._check`), and with no terms the shipped server-named ones; and a part of nothing (`amount` 0) only leaves a 0 entry every caller drops (`unplanned` keeps `amt != 0`, `cash_flow` `v > 0`, a proposal's `total <= 0`). Killed by `amounts` called directly, its whole result asserted.

Batch 1's `moolakata.budgets.x_members__mutmut_9` (`BudgetAccount.deleted == false()`), counted there "standing: filter": a budget's figures are worked out unscoped (`month_view` refuses a user's session), so no access view applies and this filter is the only one. Now killed by `test_an_account_taken_out_by_a_deleted_row_counts_in_no_month` (rows made in an unscoped session, one deleted); its name was added to this batch's proof names (a copy, not the committed `batch-3.names`). Batch 1's counts become killed 18, standing 0.

Proof: `donclaudio777/MoolaKata:46834110993`, killed 27, survived 9: the batch's 26 killed and batch 1's `members_9` killed; the nine queued above survived.

Doubts:
- `_actual_6` (`sum(..., )` with no `ZERO` start) differs only when nothing counts against the line: `int` 0 for `Decimal("-0")`, equal everywhere, and the API's `Money` turns it into a Decimal; only a review's kept text (`_figures`, `str(r.actual)`, "0" for "-0") differs, compared only with text made the same way. Killed by asserting the result is a `Decimal`, as the function's `-> Decimal` and `Row.actual` say; if the owner would rather not pin a type, it is an `equivalent:` instead.
- `other_halves`' test asks about 1000 ids, all but three of them ids no row has, so both chunk bounds (500 and 999) hold a real half; the `in_` filter (13) is killed by an unasked transaction staying out of the result, though through `amounts` (`others.get`) extra halves are never read; the filter keeps the read to the month's transfers, so no `remove:` is queued for it.
- `test_each_payment_to_a_loan_counted_whole_adds_to_its_category` records a second, unscheduled payment (Oct 15) through `loan_payment`; its split is whatever the dialog's endpoint gives, unread while the loan counts whole.

## Batch 4

Files: `web/server/tests/test_budgets.py` (nine tests on `_month_view`: six through the API, a yearly line from January with its moves and never what is left out; a line that stops rolling over, its own overspending, unplanned spending of a dollar; a reserve at nothing is under and names where it is held; a line of its own on Gifts planned by it, not the gift plans, and Giving yearly, not rolled over; an envelope's overspending, projection and a reserve funded at exactly its target; the gift plans' envelope yearly, rolled over, with its move and card spending beyond what it held. Three called directly in an unscoped session on rows made there: every figure a Decimal when nothing counts; a line whose category was deleted shows no row and the lines after it still do; days left only while the month runs).

Counts: killed 46, standing 0, queued 8, bug 0, still left 0 (54).

- `moolakata.budgets.x__month_view__mutmut_34`: equivalent: `env = ""` is as falsy as None, and `env` is read only as `if env` / `… if env else …`.
- `moolakata.budgets.x__month_view__mutmut_177`: equivalent: with no projection, `plan.monthly_contribution(s, None)` is `s.get(Projection, None)`, None (nothing loads for a null key), so the envelope row's projection is None either way.
- `moolakata.budgets.x__month_view__mutmut_351`: equivalent: the same as 177, on a plain line's row.
- `moolakata.budgets.x__month_view__mutmut_183`: equivalent: `or` asks `reserves.reserve` about a monthly line without a target too; `reserve` gives None for a month whose line has no target or isn't monthly, so the line falls through to the same row (only more queries). A yearly line with a target is refused at save (`target-invalid`).
- `moolakata.budgets.x__month_view__mutmut_356`: remove: `planned_cats` is built and added to but never read in `_month_view`: a dead variable (`lines_now` is what the rows count against).
- `moolakata.budgets.x__month_view__mutmut_593`: equivalent: `left`'s first sum without `ZERO`: with no monthly line its int 0 less `sum(..., ZERO)` is a Decimal 0 again; with lines the same sum.
- `moolakata.budgets.x__month_view__mutmut_597`: equivalent: the unplanned sum without `ZERO` is subtracted from a Decimal, so `left` is the same Decimal.
- `moolakata.budgets.x__month_view__mutmut_642`: equivalent: `max(1, …)` is reached only while today is in the month, when `(end − today).days + 1` is at least 1.

Also queued, for a survivor counted killed (coordinator's note 3):

- `moolakata.budgets.x__month_view__mutmut_106`: remove: `if cat_id not in tr.by_id: continue` restates the categories' own rule: the tree holds every category not deleted, and a category a plan line names can't be deleted (`categories.used`; a merge moves its lines), so no line names one missing from the tree. Killed by `test_a_line_whose_category_is_gone_shows_no_row_and_the_lines_after_it_still_do`, a line on a deleted category made directly.

Proof: `donclaudio777/MoolaKata:46843914817`, killed 46, survived 8 (the eight queued above).

Doubts:
- Eight survivors (`_476`, `_489`, `_502`, `_535`, `_575`, `_587`, `_602`, and `_261`, a yearly line's moves) are `sum` without its `ZERO` start: an int 0 when nothing adds up, equal everywhere and turned into "0.00" by the API's `Money` and `_figures`' `:.2f`. Killed by `test_a_months_figures_are_money_even_when_nothing_counts` asserting each is a Decimal, as `Month` and `Row` declare, the same as batch 3's `_actual_6`; if the owner would rather not pin a type, these eight become `equivalent:`. `_593` and `_597`, on `left`, stay a Decimal either way, so they are queued above.
- `_98` (`k not in now or k in tr.by_id`) is killed by a line on Gifts made before a gift plan: the save refuses a Gifts line while a plan sets that year (`planned-elsewhere`), not one made before the plan, so both can stand. The test states the line wins (one Gifts row, monthly, its own amount). If the owner wants the plan to win, or making a plan to ask about the line, that is a code change.
- Days left has no wording in the requirements; the test names it as the Spent card's (S7.3.12).
- The new API tests take 0.5 to 1.1 s each under two workers, like their neighbours (the gift envelope one 1.1 s).
- Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): the 46 killed, the eight queued survived. The scratch copy is deleted. A first try ran the whole suite by mistake (an empty test list) for three minutes; I stopped it and its orphaned browser-test server by PID.

## Batch 5

Files: `web/server/tests/test_budgets.py` (five tests: a line carries in only from the month its plan rolls over and never what is left out, `_month_view` called directly in an unscoped session; a month's cash flow from each income by name to each top category, largest first, only above nothing, and its income and spending money when nothing counts, both `cash_flow` called directly on rows made unscoped; a receiver's cash flow counts only the accounts and loans shared with them too and never what is left out, built through the API, then `cash_flow` called directly with each reader's id; a loan's whole-payment category deleted directly counts in no figure, cash flow and month, and the money around it still does).

Counts: killed 26, standing 0, queued 5, bug 0, still left 0 (31).

- `moolakata.budgets.x__carry__mutmut_8`: equivalent: `start > month` lets start == month through, but `_monthly` then reads no month (its first after its last) and the loop runs none, so ZERO either way.
- `moolakata.budgets.x__carry__mutmut_24`: equivalent: totals read up to the month after; the loop reads only months before `month`, so the same carry (only more queries).
- `moolakata.budgets.x__carry__mutmut_62`: equivalent: `_monthly` gives every month from the line's start to the month before, the only months the loop reads, so `totals.get`'s default is never used.
- `moolakata.budgets.x__carry__mutmut_64`: equivalent: the same as 62, a `None` default never used.
- `moolakata.budgets.x_cash_flow__mutmut_61`: equivalent: with income equal to spending, `Saved` is 0, and uses keep only what is above 0, so it never shows.

Also queued, for survivors counted killed (coordinator's note 3):

- `moolakata.budgets.x__kind__mutmut_4`: remove: `if c` in `_kind` restates the categories' rule: every category a month's totals hold is in the tree (a transaction's or part's only when `_counts`, the shipped Loans and Cash keys, or one a loan names, which `categories.used` keeps from being deleted). Killed by `test_a_category_gone_since_counts_in_no_figure_and_every_other_still_does`, a loan's whole-payment category deleted directly.
- `moolakata.budgets.x_cash_flow__mutmut_37`: remove: `if c is None: continue` in `cash_flow`, the same rule. Killed by the same test.

Proof: `donclaudio777/MoolaKata:46853249658`, killed 26, survived 5 (the five queued above).

Doubts:
- `cash_flow_55` and `_60` (`sum` without `ZERO`) are killed by asserting income and spending are Decimals when nothing counts, as batches 3 and 4 did; if the owner would rather not pin a type, they become `equivalent:`.
- `cash_flow_41`: sources are keyed by name, and names are unique only beside each other, so a top-level income category "Interest" and *Income › Interest* show as one source, their sum. The test pins that; if the owner wants them apart (by path), that is a code change.
- The receiver test takes about 1.2 s run alone (2 s under two workers), like its loan neighbours (`test_a_matched_loan_payment_…` 1.2 s). John is made with `make_user` and never signed in; `cash_flow` is called with each reader's id rather than through the endpoint, which passes the caller's.
- Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): 26 killed, the five queued survived. The copy also needs `web/ui` linked at `<dir>/web/ui`: the app reads `web/ui/index.html` as it starts, so every API test fails on a copy without it. The scratch copy is deleted.

## Batch 6

Files: `web/server/tests/test_budgets.py` (four tests on `trends`, called directly: a receiver's trends count only what is shared with them too, built through the API on `_shared_household`, the world batch 5's receiver cash-flow test now shares; with no category, every monthly expense line against what the expense categories spent, money even in a month with neither; one category's monthly line against its own and its children's without a line, nothing for a yearly line or a category the tree doesn't hold; twelve months by default. The last three in an unscoped session on rows made there), `web/server/tests/test_budget_edges.py` (two cache tests: two databases at one version never share a kept month; Refresh forgets only its own budget's months), `web/server/tests/test_envelope.py` (To Budget's cash is each account's balance at the month's end, none after; with no account a Decimal 0).

Counts: killed 33, standing 0, queued 2, bug 0, still left 0 (35).

- `moolakata.budgets.cache.x_month__mutmut_11`: equivalent: unread text, `Stale`'s message: raised only with `CHECK` on (the tests), and still raised.
- `moolakata.budgets.cache.x_month__mutmut_16`: equivalent: `popitem(last=None)`; None is as false as False, so the oldest is still dropped first.

Also queued, for a survivor counted killed (coordinator's note 3):

- `moolakata.budgets.x_trends__mutmut_1`: remove: `trends`' `months` default (12): every caller passes it (the endpoint's `Query(12, ge=3, le=36)`; links' `budget_trends(..., 12)`). Killed by `test_trends_run_twelve_months_to_the_last_by_default`, a direct call without it.

Proof: `donclaudio777/MoolaKata:46860537675`, killed 33, survived 2 (the two queued above).

Doubts:
- `trends_80` and `_97` (`sum` without `ZERO`) and `_cash_4` (the same in `envelope._cash`) are killed by asserting a Decimal when nothing adds up, as batches 3 to 5 did; `_cash`'s int 0 can't matter through its one caller (`_cash(...) - held - ...`, `held` a Decimal). If the owner would rather not pin a type, these three become `equivalent:`.
- `trends_66` (`if category in tr.by_id`) is killed by a category id the tree doesn't hold, which gives nothing each month: the endpoint passes `category` from the query unchecked, so the guard is what keeps an unknown or deleted id from a 500. No `remove:` queued.
- The receiver trends test takes about 1.9 s under two workers (its world is built through the API, as batch 5's was); batch 5's receiver cash-flow test now builds the same world through `_shared_household`, its assertions unchanged.
- The cache tests use two throwaway in-memory SQLite engines (never connected) for two databases, and monkeypatch `data_version` and `_database` as the existing `test_kept_months_are_dropped_oldest_first_past_the_limit` does: the cache's own boundary, not the module's figures.
- Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): 33 killed, the two queued survived. The scratch copy is deleted.

## Batch 7

Files: `web/server/tests/test_envelope.py` (eight tests on `envelope.month`. One through the API: a line of its own on Gifts, made before the gift plan, assigns its own amount while Giving takes a twelfth of its plan. Seven called directly in an unscoped session on rows made there by a small builder, `_Envelopes`: a budget counts from its first month, a line from before it assigning nothing earlier, and each account from its own, its cash at the month's end; one without a start month counts from its earliest line, else the month asked; a month's moves add up into a category, out of another and into a card's line; a reserve assigns no more than reaches its target; a card charge moves what its envelope still holds after its cash, moves and other cards, the rest owed, not backed, a refund back to the category, a payment to the card from the budget's cash spending from no envelope whatever its category, nothing left out counting, each card owing its balance at the month's end and paid what came in; at a month's end an envelope under "next" carries its cents, and a category out of the plan holds nothing; a day other than a month's first has nothing to budget).

Counts: killed 40, standing 0, queued 5, bug 0, still left 0 (45).

- `moolakata.budgets.envelope.x_month__mutmut_25`: equivalent: `out = ""` is as falsy as None, and `out` is read only as `out or EnvelopeMonth(...)`.
- `moolakata.budgets.envelope.x_month__mutmut_175`: equivalent: `charge <= 0` takes a charge of 0 too, and then `covered = charge` is 0, as `min(max(0, ZERO), …)` is.
- `moolakata.budgets.envelope.x_month__mutmut_211`: equivalent: `end <= 0` sets an end of exactly 0 to ZERO, the same.
- `moolakata.budgets.envelope.x_month__mutmut_268`: equivalent: `held` summed without `ZERO` is an int 0 only when nothing holds a balance, and is only subtracted from `_cash(...)`, a Decimal (its own sum starts at `ZERO`), so To Budget is the same Decimal.
- `moolakata.budgets.envelope.x_month__mutmut_282`: equivalent: the same for the cards' lines' sum.

Also queued, for survivors counted killed (coordinator's note 3):

- `moolakata.budgets.envelope.x_month__mutmut_9`, `_10`, `_11`: shape: `b.startMonth or (every[0].fromMonth if every else target)`: every budget is made with a start month (`_make_budget` and `copy_budget` set `month_of(today)`, the seeds theirs), so no budget reaches the fallback; `Budget.startMonth` could be required, the fallback going with it (and `_month_view`'s `budget.startMonth or month`). Killed by `test_a_budget_without_a_start_month_starts_at_its_first_line_else_the_month_asked`, a budget made directly with none.
- `moolakata.budgets.envelope.x_month__mutmut_304` to `_311`: remove: `out or EnvelopeMonth(target, ZERO, ZERO, ZERO)` (and `out = None`): every caller asks for a month by its first day (`month_of`, `_month`, `add_months`), and the loop steps whole months from a first no later than it, so it always reaches the month and sets `out`. Killed by `test_a_day_other_than_a_months_first_has_nothing_to_budget`.
- `moolakata.budgets.envelope.x_month__mutmut_196`, `_244`, `_285`: remove: `Envelope.categoryId`, `Card.name` and `EnvelopeMonth.month` are read by no caller: `_month_view` finds an envelope by its key in `envelopes` and keeps the month it was asked; the API names a card from `_names` (`NOT_SHARED` for one not shared), never `Card.name`. Killed by the direct tests asserting whole envelopes, cards and months.

Proof: `donclaudio777/MoolaKata:46867212676`, killed 40, survived 5 (the five queued above).

Doubts:
- Which card a category's money covers first follows the cards' order, `every_account`'s, a select with no `order_by` (by id under SQLite). When a category's charges on two cards pass what it holds, which card's line is backed depends on that order; the requirements don't say. The test asserts only the lines' total for that case; if the owner wants an order (the charges' dates, say), that is a code change.
- `test_at_a_months_end_…` pins the code's "Categories that left the plan keep no balance": a category whose line is taken out holds nothing from that month, its money back in To Budget. S7.13.3 says "A category's balance always carries into the next month"; if the owner reads that as holding on after the line is out, it is a code change (a bug); pinned as the code does it.
- A transaction the budget leaves out (S7.3.5) still lowers To Budget's cash, the account's balance, though no envelope spends it: the card test's To Budget (1643) counts the left-out −7, and the Visa's owed counts its left-out −9. As the code is; the owner may want a look.
- `_8` (`and` for `or`) is killed by a line from before the budget's start month (S7.13.1, a real rule: To Budget starts in the budget's first month), not only by the start-month-less budget, so no line is queued for it.
- The API test builds through `test_budgets._envelope_budget`; it takes under a second. The direct tests stub nothing.
- Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): 40 killed, the five queued survived. The scratch copy is deleted.

## Batch 8

Files: `web/server/tests/test_envelope.py` (one test on `envelope._payments`, called directly in an unscoped session on rows made by `_Envelopes`: a card's payments are every transfer into it from the budget's accounts from the month's first day to its last, a dollar included, added up; never one from outside the budget, one deleted from the card, one in the month before or after, a transfer between accounts that aren't cards, or a refund; no cards, nothing), `web/server/tests/test_budget_plan.py` (two tests called directly in an unscoped session on rows made by a small builder, `_Money`: where an account's money came from counts its transfers in by the account each came from, from the day given on, never money out, a transfer of nothing, a deleted one, one from before or a deposit; the main account received the most income over the year to today, spending no income, and an account that received none is never it).

Counts: killed 23, standing 0, queued 6, bug 0, still left 0 (29).

- `moolakata.budgets.envelope.x__payments__mutmut_12`: equivalent: without `transferId.is_not(None)` a card's plain deposits (refunds) are read too, but `other_halves` finds no half for a None id, so `others.get` is None, never in `inside` (only more rows read).
- `moolakata.budgets.envelope.x__payments__mutmut_19`: equivalent: `amount >= 0` lets a transfer of 0 in, which adds a 0 entry to the dict; its one caller reads `payments.get(a.id, ZERO)`, so a 0 entry reads as none.
- `moolakata.budgets.plan.x__transfers_in__mutmut_10`: equivalent: the same as `_payments_12`: a deposit's None `transferId` matches no row in the second query (`Transaction.id.in_`), so nothing is counted for it.
- `moolakata.budgets.plan.x_main_account__mutmut_13`: equivalent: `amounts(..., tr=None)` builds `tree(s)`, the same tree `main_account` built and passed (only another read).
- `moolakata.budgets.plan.x_main_account__mutmut_18`: equivalent: the same as 13, `tr` left out.
- `moolakata.budgets.plan.x_main_account__mutmut_8`: equivalent: `sum` without `ZERO` is an int 0 only when nothing is income, compared `0 > most` the same; the function gives an account id, never the sum.

Proof: `donclaudio777/MoolaKata:46870774718`, killed 23, survived 6 (the six queued above).

Doubts:
- `_transfers_in_15` (`amount >= 0`) is killed by a transfer of 0 into the account, which the code doesn't count as money moved in from its other account; matching never pairs a 0 but pairing by hand allows it (batch 2's doubt). The test states a transfer of nothing brings nothing in; if the owner would rather not pin a 0 transfer, it becomes `equivalent:`-like only in name, since it does change the count `roles` learns from.
- `_payments_11` is killed by a payment deleted from the card's half only, its checking half kept: `other_halves` drops a deleted half, so with both halves deleted the change can't show. `_transfers_in_11` is killed with both halves deleted (its second query reads the other half whatever its state).
- `main_account`'s test avoids a tie between two accounts' income: which one wins a tie is the accounts' order as passed, which no requirement names; `_23` is killed by an account that received no income never being the main one.
- The direct tests stub nothing; each takes well under a second. Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): 23 killed, the six queued survived. The scratch copy is deleted.

## Batch 9

Files: `web/server/tests/test_budget_plan.py` (three tests, and `_Money.account` takes an account type. `roles` called directly in an unscoped session on rows made there: each account's role is its budget's latest live record's choice, else learned from the budget's account that most often transfers into it, else the main account, never itself; another budget's choice and a deleted record count for nothing; a card's chosen paying account wins over its payments. Through the API: a percentage giving plan of a typed gross income plans Giving at that share of it, not of the income transactions. `monthly_contribution` called directly: a retirement plan's yearly contribution a twelfth a month and another goal's monthly, whole dollars rounded half up (S7.2.1), nothing put in is 0, a deleted projection (even active) or an inactive one none).

Counts: killed 18, standing 0, queued 6, bug 0, still left 0 (24).

- `moolakata.budgets.plan.x_planned_elsewhere__mutmut_24`: equivalent: the Gifts sum without `ZERO` runs only `if plans`, so it adds at least one `… or ZERO`, a Decimal; `0 + Decimal` is the same Decimal.
- `moolakata.budgets.plan.x_planned_elsewhere__mutmut_56`: remove: `giving.givers` never reads its session (`s`): it gives `[user_id]` without a plan, else `[plan.ownerId]`; the parameter could go (giving module).
- `moolakata.budgets.plan.x_planned_elsewhere__mutmut_57`: equivalent: `givers(s, None, b.ownerId)` gives `[b.ownerId]`, and the guard above (`plan.ownerId == b.ownerId`) makes the plan's `[plan.ownerId]` the same.
- `moolakata.budgets.plan.x_planned_elsewhere__mutmut_58`: equivalent: `givers(s, plan, None)` reads only `plan.ownerId` for a plan; the same list.
- `moolakata.budgets.plan.x_monthly_contribution__mutmut_13`: remove: `p.inputs or "{}"`: the column is NOT NULL with a server default `'{}'`, and every save writes a dict's JSON (`exactjson.dumps(body.inputs)`), so `inputs` is never empty (coordinator's note 7: not pinned).
- `moolakata.budgets.plan.x_monthly_contribution__mutmut_28`: equivalent: a retirement contribution of 0 (or none) read as 1 a year is a twelfth a month, 0.08, which rounds to 0 either way.

Proof: `donclaudio777/MoolaKata:46878089289`, killed 18, survived 6 (the six queued above).

Doubts:
- `monthly_contribution`'s `or 0` defaults (`contribution.amount`, `monthly`) serve only a missing or null figure, which the projection's save refuses (`READS`, R3.11); `_39` (`or 1`) is still killed by a real projection putting in 0 a month (`0 or 1` is 1). The `or 0` itself could go (`remove:`), not queued as no survivor stands on it.
- `roles_4` (no `order_by`) is killed by Checking's two records kept later month first: SQLite reads them in the order kept (rowid), which the test makes by flushing each row alone. A database reading in another order would still kill it only by chance; the rule pinned (the latest record holds the roles) holds either way.
- `planned_elsewhere_49` is killed through the API (one month view, about 0.5 s); the other two tests are direct and stub nothing. Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): 18 killed, the six queued survived. The scratch copy is deleted.

## Batch 10

Files: `web/server/tests/test_budget_plan.py` (`_Money.txn` takes a payee; a helper `_estimate` makes a budget, with reserves and leave-outs as asked, and calls `estimate` directly in an unscoped session over six months to TODAY; five tests on rows made there: bills looked for three years back and a fortnight in the budget's own accounts' live transactions, a yearly bill from that very day a series, one from a day earlier, from an account outside or deleted none; Gifts, Giving and a transfer category never proposed, by history or bills, and a category after one of them still is; from history monthly where spent in more than half the months, three of six yearly, savings as spending, a dollar proposed, a category refunded more than spent and a left-out transaction never, income first then by name; with reserves a bill's category is its bills plus the rest's average, the bills named alphabetically whatever their case, income a yearly line, an expense's or savings' a twelfth a month toward the bills' total, a split bill's part in a transfer category taken out and never proposed; and the xfail bug test below).

Counts: killed 40, standing 0, queued 3, bug 1, still left 0 (44).

- `moolakata.budgets.plan.x_estimate__mutmut_52`: equivalent: `tr.by_id.get(None)` is None, as the `else None` is: no category is keyed None.
- `moolakata.budgets.plan.x_estimate__mutmut_129`: equivalent: `sum(seen)` without `ZERO`: a category enters `per` only with an amount appended, so `seen` is never empty and the sum is a Decimal either way.
- `moolakata.budgets.plan.x_estimate__mutmut_204`: equivalent: the same for `found`: a category enters `bills` only with a series appended.
- `moolakata.budgets.plan.x_estimate__mutmut_101`: bug: a bill payment the budget leaves out (S7.3.5: "counts nowhere in it") still counts in its series (`estimate` reads transactions without the leave-outs) and is taken out of its category's rest by `_taken`, though `amounts` never counted it. The change differs only where `_taken` holds a category's month `amounts` didn't count, which only a left-out bill payment makes for a category that is proposed. Test: `test_a_bill_payment_left_out_of_the_budget_counts_nowhere_in_its_estimate` (xfail, strict): the code proposes Car cover at $1,860 a year (Geico $1,140 a year, and $60 a month besides: the left-out $1,140 taken out of $1,500 spent besides); the right answer is $250 a month from history alone.

Proof: `donclaudio777/MoolaKata:46885676366`, killed 40, survived 4 (the four above).

Doubts:
- `_220` (`payee.upper()` for `.lower()` in naming the bills) differs only for a payee with one of ``[ \ ] ^ _ ` `` beside a letter; killed by `Ace_Life` and `AceHome Ins` named in that order (S7.1.5 names the bills, no order given; the test states alphabetically whatever their case). If the owner would rather not pin it, it is an `equivalent:`-like queue item instead.
- The bug test pins the strict reading of S7.3.5: a left-out payment makes no series either. A lighter fix (the series kept, the left-out payment only not taken out of the rest) would give $4,140 a year (Geico, and $250 a month besides), and the test would still fail: the owner picks which. A related gap the test does not cover: a series of three left-out payments is still proposed.
- `_105`, `_107` (`got.get(cid, None)`) and `_117`, `_120`, `_121` (the transfer check in the history loop) are killed by a split bill's part in a transfer category: the only case where `_taken` holds a category `amounts` doesn't count without a leave-out. No save check refuses a split part in a transfer category.
- `_124` and `_139` (`break` for `continue`) depend on `per`'s order, the order categories first appear month by month; each test makes its first month hold only the category skipped (Gifts; a refund in Clothes), so the order is fixed, not left to a set's.
- The direct tests stub nothing; each runs well under a second. Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): 40 killed, the four above survived. The scratch copy is deleted.

## Batch 11

Files: `web/server/tests/test_budget_plan.py` (three tests calling `estimate` directly through `_estimate`, in an unscoped session on rows made by `_Money`: each bill payment in the months estimated is taken out of its category's rest, one on the first day of the first month and one on the last day of the last, two in one month both; only a bill's own payments are taken out, an income bill's of cents too, each live part of a split one, never a refund of cents from the bill's payee, a transaction of nothing from it split $50 between two categories, or a split's deleted part; proposed amounts and the bills named whole dollars rounded half up, $2.50 a month $3 and a $40.50 bill $41), `web/server/tests/test_recurring_schedule.py` (two tests on `Schedule.between`: a weekly schedule's dates run to the last day asked, included; days of the month with no months given come every month).

Counts: killed 11, standing 0, queued 5, bug 0, still left 0 (16).

- `moolakata.budgets.plan.x__taken__mutmut_3`: equivalent: `x.usual <= 0` differs only for a usual of 0, and no series has one: `detect` skips a transaction of 0, so its usual, the median of amounts above 0, is never 0.
- `moolakata.budgets.plan.x__taken__mutmut_20`: equivalent: without `Split.transactionId.in_(...)` every live part is read, but `parts` is read only by the ids of `own` (`parts.get(t.id)`), so the same parts count (only more rows read).
- `moolakata.budgets.recurring.xǁScheduleǁbetween__mutmut_22`: equivalent: `(y + anchor.year)` moves `offset` by 24 × the anchor's year, a multiple of every `months` a schedule is made with (`schedule_of`: 1, 3 or 12), so `offset % months` is the same.
- `moolakata.budgets.recurring.xǁScheduleǁfollowing__mutmut_8`: equivalent: `following`'s one caller (`_series`) asks about the series' last payment, the schedule's anchor, and the schedule has a date in that month (or steps from it, weekly), so the date due is at most 30 days off; a date 41 days before is never the nearest nor after it.
- `moolakata.budgets.recurring.xǁScheduleǁfollowing__mutmut_11`: equivalent: the same way the date due is at most 30 days after `day`, and the next one at most a year after that, within 396 days; a date on day 401 is never the first after.

Also queued, for a survivor counted killed (coordinator's note 3):

- `moolakata.budgets.recurring.xǁScheduleǁbetween__mutmut_26`: remove: `self.months or 1`: every schedule without a `step` is made with its `months` (`schedule_of`: 1, 3 or 12), so the fallback is never reached; `months` could default to 1 or be required (shape). Killed by `test_days_of_the_month_with_no_months_given_come_every_month`, a schedule made directly with none.

Proof: `donclaudio777/MoolaKata:46890653198`, killed 11, survived 5 (the five queued above).

Doubts:
- `_taken_9` (`t.amount <= 0`) can show only through a transaction of 0 from a bill's payee whose parts move money between categories (−$50 Car cover, +$50 Repairs): the save allows it (`_parts_add_up` checks only that the parts add up to 0); without parts a $0 one adds only a 0 entry. The test pins that such a transaction is no bill payment. If the owner finds the shape too contrived to pin, it becomes an `equivalent:`-like queue item.
- `_taken_4` and `_taken_10` (`< 1` for `< 0`) show only for amounts under a dollar: an income bill of $0.60 a year (interest) and a $0.99 refund from the bill's payee. The test states the sign rule (a bill's payments are those of its own sign), not a dollar threshold.
- `_round_2` and `_4` (`rounding=None`, the context's HALF_EVEN, S14.3) are killed through `estimate` by S7.1.5's "whole dollars, rounded half up".
- The direct tests stub nothing; each runs well under a second. Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): 11 killed, the five queued survived. The scratch copy is deleted.

## Batch 12

Files: `web/server/tests/test_recurring_schedule.py` (`_t` takes more fields; eight tests through `recurring.detect`, transactions as plain values: payees differing only in reference numbers, however set off (`.COM 8843`, `.COM*9921`, `#1207`), are one series; a weekly series keeps the weekday of its latest payment, every other one a day late; a bill moved from the 10th to the 20th is expected on the 20th, its last six dates counting and a 3–3 tie going to the latest; twice a month keeps both days after a skipped payment; twice a month now paid on the 1st alone comes on the 1st only, not on an older payment's last day; quarterly and yearly series come every quarter and every year; a late payment is expected today through the day before it is missed, and on the day it is missed only the next month's is; with transfers counted (`WithTransfers`) a top-up is a series keeping none and a bill its latest category, and a trade is none).

Counts: killed 20, standing 0, queued 17, bug 0, still left 0 (37).

- `moolakata.budgets.recurring.x_schedule_of__mutmut_4`: equivalent: `days` is one of `INTERVALS`' (7, 14, 15.22, 30.44, 91.3, 365.25), its one caller `_series`, so `days <= 15` reads as `< 15`.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_29`: equivalent: the same, `days <= 20`.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_30`: equivalent: the same, `days < 21`.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_55`: equivalent: the same, `days <= 60`.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_56`: equivalent: the same, `days < 61`.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_60`: equivalent: the same, `days <= 200`.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_61`: equivalent: the same, `days < 201`.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_33`: remove: the twice-a-month `else` branch (`[ranked[0], _day_key(dates[-2])]`) restates `ranked[:2]`: `dates[-2]` is among the six recent dates (a series has three or more), so with one key ranked its key is that key, and the pair is `(ranked[0],)` either way. `pair = ranked[:2]` alone would do.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_35`: remove: the same branch, `>= 1`.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_40`: equivalent: `dates[-3]` is among the recent dates too, so its key is `ranked[0]` in that branch, as `dates[-2]`'s is.
- `moolakata.budgets.recurring.x_schedule_of__mutmut_42`: equivalent: a twice-a-month schedule with `months=None` comes every month, `between` reading `self.months or 1` (batch 11's `remove:` of that fallback would make these matter).
- `moolakata.budgets.recurring.x_schedule_of__mutmut_45`: equivalent: the same, `months` left at its default None.
- `moolakata.budgets.recurring.xǁSeriesǁdue__mutmut_7`: equivalent: a date due today (`d == today`) goes to the `elif`, where `today <= d + tolerance + 2` holds, and appends `today`, the same date.
- `moolakata.budgets.recurring.xǁWithTransfersǁ__init____mutmut_2`: equivalent: `transferId = ""` is as falsy as None, read only by `detect`'s `t.transferId` test.
- `moolakata.budgets.recurring.x_payee_key__mutmut_8`: remove: the first `re.sub` in `payee_key` restates the split after it: every character it takes out (`#`, `*`, digits, `-`, `/`) is outside `[a-z&]`, so the split drops it anyway (`ab12cd` is `ab cd` either way); with the sub never matching, the keys are the same.
- `moolakata.budgets.recurring.x_payee_key__mutmut_9`: equivalent: `"XX XX"` in place of a space: after lowering, an upper-case X is outside `[a-z&]`, so the split drops it as it drops the space (the line `_8` would remove).
- `moolakata.budgets.recurring.x_payee_key__mutmut_12`: equivalent: the key is read only for equality (`detect`'s groups, `plan._taken`'s keys), and joining the words (`[a-z&]+`, never an X or a space) with `"XX XX"` is as one-to-one as with a space, so the same payees share a key.

Also queued, for a survivor counted killed (coordinator's note 3):

- `moolakata.budgets.recurring.xǁWithTransfersǁ__init____mutmut_4`: remove: `WithTransfers.categoryId` is read by no caller: its only users (`alerts` Cash before payday, the dashboard's Upcoming) read a series' payee, dates, amount and schedule, never its category, and `detect` takes `getattr(last, "categoryId", None)` without it. Killed by `test_with_transfers_counted_a_series_keeps_its_latest_category_and_a_trade_is_none`.
- `_37`, `_38`, `_39` (the twice-a-month `else` branch) are killed by `test_twice_a_month_now_paid_on_one_day_a_month_is_expected_on_that_day_only`, the only shape that reaches it; the branch itself is queued `remove:` above (`_33`).

Proof: `donclaudio777/MoolaKata:46895905649`, killed 20, survived 17 (the seventeen queued above).

Doubts:
- `WithTransfers_3` (`instrumentId = None`) is killed by monthly trades with an instrument, wrapped, never being a series. Its callers pass only banking accounts' transactions, and the transaction save refuses a trade there (`kind-not-for-account`); I did not check every other path that sets `instrumentId` (corporate actions, bitcoin sync, options), so no `shape:` is queued for it.
- The seven `days` bounds (`_4`, `_29`, `_30`, `_55`, `_56`, `_60`, `_61`) could instead be a `shape:` (`schedule_of` taking the interval's label, not a float); listed as equivalents.
- The twice-a-month-to-monthly test is the one shape reaching the `else` branch (fifteen-day gaps to June, then the 1st each month: twice a month by its median gap, its six latest all on the 1st). It states the code's outcome, every month on the 1st; the requirements don't name this case.
- The tests stub nothing; the file runs in well under a second. Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): 20 killed, the seventeen queued survived. The scratch copy is deleted.

## Batch 13

Merged main's speed fix first (coordinator's note 8): `git merge --no-edit 53667d31`, a signed merge commit, then `git submodule update --init agents`.

Files: `web/server/tests/test_recurring_schedule.py` (ten tests through `recurring.detect`, transactions as plain values, and one direct on `_fixed`: a transaction of nothing, a transfer, a trade or one without a payee is in no series, and neither they nor a payee seen only twice keep a series after them from being found; money in and money out from one payee are two series however small, a dollar a month of interest money in; every 15 days is twice a month, the interval nearest the gap; every 8 days is weekly, a day off within tolerance; a gap of exactly half again the middle one counts in the average (14, 14, 14, 21 days is twice a month); a monthly bill with a month skipped is still monthly; a weekly payment skipped three weeks in eight, each paid 15 days after the one before, is still weekly; payments averaging a month with two gaps in six near one are no series; amounts exactly half off the usual one are steady; only a fixed price moved 5% or more is changed, exactly 5% included, a varying bill never; a fixed price is amounts within 2%, exactly 2% included, and none without amounts or with a usual of nothing), `web/server/tests/test_reserves.py` (two tests: a budget's moves are its own, never another budget's of the same owner nor a deleted one, rows made in an unscoped session; `net_moves` on plain values, two moves into one category in one month both counting, less what moves out).

Counts: killed 37, standing 0, queued 3, bug 0, still left 0 (40).

- `moolakata.budgets.recurring.x_detect__mutmut_20`: equivalent: `t.amount >= 0` for the sign key differs only for an amount of 0, which the line before skips (`t.amount == 0`).
- `moolakata.budgets.recurring.x__series__mutmut_83`: equivalent: `last.amount >= 0` differs only for an amount of 0, never in a series (`detect` skips it).
- `moolakata.budgets.recurring.x__series__mutmut_115`: equivalent: `usual / sign` for `usual * sign`, `sign` being 1 or −1: the same Decimal, its exponent too.

Also queued, for survivors counted killed (coordinator's note 3):

- `moolakata.budgets.recurring.x__series__mutmut_90`: remove: `Series.days` is read by no caller (`alerts._dips`, the dashboard's Upcoming, the Recurring Payments rows, the plan's bills read payee, dates, every, usual, missed, changed, category, schedule, tolerance). Killed by asserting it beside `every` in the 15-day and 8-day tests.
- `moolakata.budgets.recurring.x__fixed__mutmut_1`, `_4`, `_5`: remove: `_fixed`'s guard (`not amounts or usual == 0`): its one caller, `_series`, passes `amounts[:-1]` of three or more and a usual above 0 (`detect` skips an amount of 0, so the median of the amounts is above 0). Killed by the direct test on `_fixed`.

Proof: `donclaudio777/MoolaKata:46902611287`, killed 37, survived 3 (the three queued above).

Doubts:
- `_series_8` (`g < middle * 1.5`) is pinned by gaps of 14, 14, 14 and 21 days reading as twice a month (not two weeks): the bound being inclusive. The outcome reads oddly for a fortnightly payment once a week late, as any case on this bound does; if the owner would rather not pin it, it is an `equivalent:`-like queue item (no requirement names the bound).
- `detect_9`, `_14`, `_15`, `_16` (the `instrumentId` check) and `_series_114`, `_116`, `_117`, `_119`, `_120` (tolerance, missed) were already caught by batch 12's tests (the trade under `WithTransfers`, the late payment); the new "in no series" test catches the first four too.
- `moves_5` is counted killed, not "standing: filter": `moves` is read in the server's own session (`srv`) and by `month_view` unscoped, and an owner's two budgets are both visible to them anyway, so `budgetId` is the only filter that tells them apart.
- The tests stub nothing; the recurring ones run in milliseconds, the two reserves ones well under a second. Each change was tried before the proof against a scratch copy of the module (coordinator's note 1): 37 killed, the three queued survived. The scratch copy is deleted.

## Batch 14

Files: `web/server/tests/test_reserves.py` (three tests: `reserve` called directly in an unscoped session, the budget's account, lines, transactions and a left-out one made as rows, `members` and `tree` read from them: a month whose line has no target sets the reserve back to nothing and the run after it begins the month after, November putting in 100 with 40 moved in and 15 spent so December starts with 125, December's spending never counting a transaction the budget leaves out, and the month without a target no reserve's; `classify` on plain values: a transfer with one of the budget's accounts in a month it counts is moved, whole, naming the other end, one before the account counts going by its parts; each part goes by its category's line, its own or its parent's, a line with a target making it the reserve's either sign, otherwise money in (a dollar exactly) landed and the rest, a part of nothing included, the account's own, each flow carrying its transaction and date).

Counts: killed 29, standing 0, queued 4, bug 0, still left 0 (33).

- `moolakata.budgets.reserves.x_reserve__mutmut_67`: remove: the `{}` default of `totals.get(m, {})`: `totals` is `_monthly` from `first` to `month`, every month the loop visits, so `totals[m]` would do.
- `moolakata.budgets.reserves.x_reserve__mutmut_69`: remove: the same default (`totals.get(m, )`).
- `moolakata.budgets.reserves.x_classify__mutmut_28`: remove: the guard `if category else None` restates `line_of`, which gives None for a part without a category (None is in no plan, and `tr.by_id` has no None).
- `moolakata.budgets.reserves.x_classify__mutmut_37`: remove: the guard `if line else None` restates `now.get`, the plan having no None key.

Also queued, for survivors counted killed (coordinator's note 3):

- `moolakata.budgets.reserves.x_classify__mutmut_47`, `_48`, `_63`, `_73`, `_74`: remove: a reserve flow's transaction and date, a landed flow's date and an own flow's transaction and date are read by no caller (`held_in` reads a reserve flow's amount and `reserveIn`, lists a landed one by its transaction's own date, never reads an own one; `_pair` reads kind, `reserveIn`, amount and `otherId`). Killed by the direct test asserting each flow whole.

Proof: `donclaudio777/MoolaKata:46912173973`, killed 29, survived 4 (the four queued above).

Doubts:
- `classify_59` (`amount >= 0`) is killed by the direct test (a part of nothing is the account's own, not landed money), but it can't show through `held_in`: a landed flow of 0 has nothing free and is never listed. Neither `remove:` nor `shape:` fits it cleanly, so nothing is queued for it; if the owner would rather not pin it, it is an `equivalent:`.
- `reserve_26` and `_27` can't be told apart by a yearly line with a target (the plan's save refuses a target on any line but a monthly one, `target-invalid`); they are killed instead by a month with a line without a target inside the run, which they read as a reserve's and fail on.
- `reserve_82` (`heldInId` None) is killed by the direct test; month_view's row reads `r.heldInId`, so it is a real field, nothing queued.
- `classify` is tested on plain values (a `Tree` and `Members` made directly, lines as `SimpleNamespace`): it is pure and reads nothing from the session, so no module internals are stubbed. `reserve` runs on real rows with `members` and `tree` read from them; its `moved` is passed as the dict `net_moves` would make. The new tests run in well under a second each. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): 29 killed, the four queued survived. The scratch copy is deleted.

## Batch 15

Files: `web/server/tests/test_reserves.py` (helpers `_in`, `_moved`, `_given`, `_reserves_world`, `_line`; two tests calling `held_in` directly in an unscoped session, every record a row: each account reserves are held in, never a deleted one nor a reserve held nowhere, counts its transactions to the month's last day (a dollar of interest on the 31st listed, a payment in January not), never a deleted one; a transfer in kept as the account's own in two parts takes both off moved in, a dollar kept counts as kept; a split deposit goes by its parts (a reserve's refund and landed money), what is given of it coming off its free; a transfer of nothing is listed nowhere and is no withdrawal; the balance is the account's at the month's end; an account with no transactions has Decimal sums (pinned by type); and a part kept off a transfer later changed to move money out, or nothing, is not taken off: moved in counts it whole).

Counts: killed 25, standing 0, queued 6, bug 0, still left 0 (31).

- `moolakata.budgets.reserves.x_held_in__mutmut_10`: equivalent: with `and`, a reserve held nowhere (a target, no `heldInId`) is grouped under None and `s.get(Account, None)` gives None (an SAWarning only), so it is skipped as now; a line with `heldInId` and no target makes no reserve (`reserve` gives None for a month without a target). Same output.
- `moolakata.budgets.reserves.x_held_in__mutmut_97`: equivalent: `aid` is read in `classify` only by `other != aid`, and a transfer's other half is in another account (the save's `not-a-transfer`, `match_transfer`'s `accountId !=`); the only pairings within one account are a corporate action's and an option adjustment's legs, of 0, and a flow of 0 adds nothing, moved or own (a transfer is listed only above 0).
- `moolakata.budgets.reserves.x_held_in__mutmut_109`: equivalent: `parts.get(t.id, None)`: a transaction without splits gets None in place of [], and `classify` reads `parts or [whole]`, so the same.
- `moolakata.budgets.reserves.x_held_in__mutmut_111`: equivalent: the same, `parts.get(t.id, )`.
- `moolakata.budgets.reserves.x_held_in__mutmut_114`: equivalent: `others` is keyed by transfer ids, so `""` and `"XXXX"` both miss for a transaction without a transfer.
- `moolakata.budgets.reserves.x_held_in__mutmut_196`: equivalent: `rs` is never empty (`by_account` gets an account only by an append), so `total`'s sum never shows its start; it stays a Decimal.

Proof: `donclaudio777/MoolaKata:46921735036`, killed 25, survived 6 (the six queued above).

Doubts:
- `_123` and `_128` (what is kept taken off money moved out, or off a transfer of nothing) are killed by a shape the giving save refuses at the time (`_give_landed`: `t.amount <= 0`), reached by keeping part of a transfer in and then changing its amount. The test pins today's answer (moved in counts it whole, nothing kept off); if the owner would rather call that shape impossible, both become `shape:` and the second test goes.
- `_166`, `_218` (a transfer of nothing listed, counted a withdrawal) are pinned per the walk's decision that a zero-amount transfer counts nowhere; the code already does so.
- `_120`, `_200`, `_207` are killed by asserting the sums' type for an account with no transactions (coordinator's note 9: Decimal results keep their type).
- The tests stub nothing. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): 25 killed, the six queued survived. The scratch copy is deleted.

## Batch 16

Files: `web/server/tests/test_reserves.py` (three tests: `_parts` called directly in an unscoped session, splits made as rows: 502 ids asked about, a split transaction first and another 501st, each part once whichever chunk of 500 holds it, never a deleted part, nothing for a transaction without parts; `_pair` on plain values (`HeldIn` and `Flow` made directly, it is pure): a cross payment given back by its holder net of what it moved back, never more than the payer is short nor the holder ahead, each of the three bounding once, a dollar due given, paid back in full nothing, a holder not listed (its account deleted) skipped and the payer's next still paid, a reserve held in the payer itself, held nowhere, and moved, landed and own flows no cross payment; and the bug test below, through the API), `web/server/tests/test_budgets.py` (one test: `shape` called in an unscoped session over `_members_world`, a card's paying account chosen as Bob's savings: John, the receiver, gets this month's accounts shared with him too, never Bob's savings, and the card's paying account none; Jane gets them all with it; `sharedWith` 1 for the owner, who may share, 0 for a reader).

Counts: killed 33, standing 0, queued 3, bug 1, still left 0 (37).

- `moolakata.budgets.reserves.x__pair__mutmut_5`: equivalent: only a reserve flow carries `reserveIn` (`classify`), so with `or` the other flows go under None, never a listed account, and skipped; a reserve held in the payer itself gives `min(x, short, -short)`, never above 0. Same output.
- `moolakata.budgets.reserves.x__pair__mutmut_6`: equivalent: the same; a reserve flow held nowhere goes under None and is skipped, one held in the payer is never above 0.
- `moolakata.budgets.reserves.x__pair__mutmut_19`: equivalent: `sum(...)` without its `ZERO` start gives int 0 with nothing moved back, and `amount - 0` is the same Decimal; `given_back` is read nowhere else.
- `moolakata.ui.budgets.x__names__mutmut_8`: bug: Where the money is (`where`, ui/budgets.py) asks `_names` only for the budget's accounts that month and the roles' accounts, never the accounts reserves are held in nor a cross payment's ends (as the review's *to move* does: `{h.accountId for h in held} | ends`), so an account taken out of the budget (S7.1.7) while a reserve is still held there is shown to its own owner as *an account not shared*, with no id, its landed money withheld. Test: `test_where_the_money_is_names_the_owners_account_reserves_are_held_in_once_taken_out` (xfail strict). Dropping `_names`' id filter names every account the viewer reads, so the mutant passes it (XPASS) and shows killed in the proof.

`_accounts_of_3`, `shape_15` and `_18` (the viewer dropped from `account_ids`) restate the session's scoping in John's own session; killed with an unscoped session, as the brief's first standing kind says.

Proof: `donclaudio777/MoolaKata:46929253276`, killed 34 (the 33 counted killed and the bug's `_names_8`), survived 3 (the three queued above).

Doubts:
- The bug's right answer is taken as "the owner sees their account by name" (the review view already names held accounts). The owner may rather say a reserve held in an account the budget no longer counts is held nowhere (as Copy as scenario does, S7.12.4); then the xfail test's assertions change, not its shape.
- `_parts_12` and `_14` (the id filter dropped) show only with more than 500 ids asked (every split read once per chunk, so twice); the test asks about 502, 499 of them made up.
- `_pair` is tested on plain values, no session, nothing stubbed. The other tests stub nothing; all run in well under a second each but the API one (about a second). Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): 33 killed and `_names_8` by the xfail test, the three queued survived. The scratch copy is deleted.
- The proof helper said "the run didn't appear" though its dispatch had made run 46929253276 (queued for over five minutes behind lanes 1 and 6); I picked it up with the helper's `--run` and waited on that.

## Batch 17

Files: `web/server/tests/test_budget_refusals.py` (two tests through the API: a budget's name is up to 80 characters, exactly 80 made and changed, 81 refused at the name with its code and words, made or changed; a month is asked as 2026-10 or by a day in it, 2026-09-01 and 2026-09-17 both the whole of September).

Counts: killed 6, standing 0, queued 1, bug 0, still left 0 (7).

- `moolakata.ui.budgets.x__add_accounts__mutmut_9`: remove: `createdAt=now` (and `now = clock.now()`) in `_add_accounts` restates the record's own default (`Kept.createdAt`, `clock.now()` when made); without it the copy's account rows differ only by microseconds, and nothing reads a budget account's `createdAt`. The same at the account record's save (`BudgetAccount(id=..., createdAt=clock.now(), ...)`).

Also queued, for a survivor counted killed (coordinator's note 3):

- `moolakata.ui.budgets.x__month__mutmut_6`: remove: `_month`'s day branch (`... if len(value) == 7 else value`): every caller sends `YYYY-MM` (the screens; S12.2's and S12.17's `?month=YYYY-MM`), and the refusal's words name only that form. Killed by `test_a_month_asked_by_a_day_in_it_is_that_month`; with the branch gone, a day would be refused as `month-invalid` and the test goes.

Proof: `donclaudio777/MoolaKata:46934707038`, killed 6, survived 1 (the one queued above).

Doubts:
- The proof helper's first try printed batch 16's run (46929253276) as its own (the new run wasn't listed yet and the old one was missing from its "before" list), so every name read "not run". I found this batch's run (46934707038, head 07125d50) in the run list and waited on it with `--run`; the helper then printed every name "missing" (its artifact download, run with `check=False`, came back empty). The outcomes above are read by hand from that run's `mutation-budgets.n-1` artifact (`budgets.py.meta`: exit 1 for the six, 0 for `_add_accounts_9`). The helper may want a check on both.
- `_check_11`, `_19` to `_21` (the name refusal's words) survived though `test_a_copy_as_scenario_needs_a_method_and_a_name` asserts the same words: Copy as scenario checks the name itself (`copy_budget`), never through `_check`; only a budget's own save does. The new test asserts the words on a save.
- The name's 80 characters have no requirement id (S7.1 names no length); the test cites none.
- The tests stub nothing; each runs in about a second. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): six killed, `_add_accounts_9` survived. The scratch copy is deleted.

## Batch 18

Files: `web/server/tests/test_budgets.py` (two tests through the API: a user's first budget is the one they follow, and one made after it leaves that as it is (S7.12.1); making a budget is an Activity entry of kind `budget.created`, its maker as actor, about the budget, worded "Jane made the budget Household", beside the accounts' own `budget.updated` entry (S10.8)), `web/server/tests/test_budget_refusals.py` (one direct test of `_make_budget` on plain values: a method other than tracking or envelope is a 422 `method-invalid` "Tracking or envelope." with the one field error at `method`, raised before the session or caller is read).

Counts: killed 37, standing 0, queued 2, bug 0, still left 0 (39).

- `moolakata.ui.budgets.x__make_budget__mutmut_71`: equivalent: `owner=None` on the `budget.created` entry: its owner is its actor (`c.id` both), and Activity's access view lets a user read an entry as its actor or its owner alike (`u."userId" IN (e."actorId", e."ownerId")`, the same `mine`), others reading it by the budget it is about; nothing else reads `Activity.ownerId`. Same output.
- `moolakata.ui.budgets.x__make_budget__mutmut_77`: equivalent: the same, `owner` left out (its default None).

Also queued, for survivors counted killed (coordinator's note 3):

- `moolakata.ui.budgets.x__make_budget__mutmut_6` to `_32` (27 changes: the method guard's status, code, words and field error): remove: `_make_budget`'s method guard restates its one caller's record, `BudgetRecord.method: Literal["tracking", "envelope"]`, which the save refuses first (`test_a_budget_is_renamed_but_keeps_its_method` shows that refusal at `method`); Copy as scenario checks its method itself. Killed by `test_a_budget_is_made_only_as_tracking_or_envelope`; with the guard gone, that test goes.

Proof: `donclaudio777/MoolaKata:46943806127`, killed 37, survived 2 (the two queued above).

Doubts:
- The record's own refusal of a method (the draft's `Literal`) may not carry the guard's code and words (`method-invalid`, "Tracking or envelope."); if the owner keeps the guard to give those words, the `remove:` line goes and the direct test stays as the rule's.
- The Activity test pins the accounts' `budget.updated` entry too (it is in the same list); it changes if making a budget's accounts with it stops being an entry of its own.
- The tests stub nothing; the API ones run in about a second each, the direct one in milliseconds. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): 37 killed, `_71` and `_77` survived. The scratch copy is deleted.

## Batch 19

Files: `web/server/tests/test_budgets.py` (two tests: through the API, Jane's budget shared with John at write, John changing its name, reserves and moves is one `budget.updated` entry by John about the budget, worded "John changed the name, reserves and moves of the budget Home", seen alike by John and by Jane, its owner, who still sees it once she has deleted the budget (S10.8), and a name changed only by spaces around it (" Home ") is no change and no entry; `_change_budget` called directly on plain values with nothing sent changes no field though the body's differ), `web/server/tests/test_budget_refusals.py` (one test through the API: an envelope budget is made with moves on, and turning them off is refused at `moves`, `moves-needed`, "An envelope budget always has moves." (S7.1.4)).

Counts: killed 31, standing 0, queued 0, bug 0, still left 0 (31).

Also queued, for a survivor counted killed (coordinator's note 3):

- `moolakata.ui.budgets.x__change_budget__mutmut_22`: remove: in `_change_budget`'s option loop, `option in sent` and `value != getattr(b, option)` each restate the other: its one caller, `_budget_update`, sends exactly the options whose value differs from the budget's (`_budget_current`). Killed by `test_a_budget_changes_only_the_fields_sent`; with one half gone, that test goes or stays as the other's rule.

Proof: `donclaudio777/MoolaKata:46955394540` (head 40f56cd2), killed 31, survived 0.

Doubts:
- `_63` and `_70` (the entry's owner dropped) show only once the budget is deleted: before, the owner reads the entry through the budget it is about. The test pins that an owner keeps seeing a change made to their budget by a receiver after deleting it, which is what the Activity view's `ownerId` join gives; S10.8 names "the owner" among the people concerned but says nothing of a deleted item, so the owner may call this a side effect and have `_63`, `_70` queued as `equivalent:` instead.
- `_4` (`or` in the name check) is killed through the API by a rename only by spaces (" Home " on "Home"), which the save sends as changed and `_change_budget` strips back to the same name; the direct test kills it too.
- The tests stub nothing; the API ones run in about a second each, the direct one in milliseconds. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): all 31 killed. The scratch copy is deleted. The helper printed this batch's run and outcomes correctly this time.

## Batch 20

Files: `web/server/tests/test_budget_refusals.py` (five tests on `_line_errors`. Four through the API, each a new line refused at its field with its code and words: a line plans zero or more, a cent below refused and 0 made (S7.1.2); Gifts under a gift plan refused at the category, `planned-elsewhere` (S7.3.6); a target refused without reserves, on a yearly line and at 0, a dollar made (S7.10.1); a reserve held in another of the owner's accounts, not the budget's, refused at `heldInId` (S7.10.4). One direct on plain values: a cadence other than monthly or yearly and an overspending other than carried or next, refused at each field, the whole list asserted).

Counts: killed 47, standing 0, queued 0, bug 0, still left 0 (47).

Also queued, for survivors counted killed (coordinator's note 3):

- `moolakata.ui.budgets.x__line_errors__mutmut_39` to `_50` (12 changes: the cadence guard's field, code and words): remove: `_line_errors`' cadence guard restates its one caller's record, `LineIn.cadence: Literal["month", "year"]`, which the save refuses first (`test_a_line_needs_a_category_it_can_count_and_a_projection_of_the_owners` shows that refusal at `cadence`). Killed by `test_a_lines_cadence_is_monthly_or_yearly_and_overspending_carried_or_next`; with the guard gone, its half of that test goes.
- `moolakata.ui.budgets.x__line_errors__mutmut_69` to `_80` (12 changes: the overspending guard's): remove: the same for `LineIn.overspend: Literal["carry", "next"]`, refused first at `overspend`. Killed by the same direct test.

Proof: `donclaudio777/MoolaKata:46966411670` (head 9bf71f86), killed 47, survived 0.

Doubts:
- As batch 18's, the record's own refusal (the draft's `Literal`) may not carry the guards' codes and words (`cadence-invalid`, `overspend-invalid`); if the owner keeps the guards for those words, the two `remove:` lines go and the direct test stays as the rule's.
- `_line_errors`' `at` prefix is passed by no caller (its one caller, `_line_checked`, leaves it ""); no survivor stands on it, so nothing is queued, but it could go (`remove:`).
- `_83` (`and` for the second `or`) and `_89` (`< 0`) are killed by a yearly target and a target of 0 in a budget with reserves; `_90` (`<= 1`) by a target of exactly a dollar, made.
- The tests stub nothing; the API ones run in about a second each, the direct one in milliseconds. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): all 47 killed. The scratch copy is deleted. The helper picked this batch's run and printed its outcomes correctly.

## Batch 21

Files: `web/server/tests/test_plan_save.py` (two tests through the API: a plan line is read with every field as stored, a savings line's projection, rollover and next-month overspending, and a reserve's target and the account it is held in, each line's whole record asserted (S7.1.2, S12.15.1); a line with no target sent with an account is held in none (S7.10.4)), `web/server/tests/test_budgets.py` (two tests through the API: John, writing Jane's budget and a second one, Holiday, with reserves, saves two lines of the one and a reserve's line of the other in one save: it saves, and it is one `budget.planned` entry per budget by John, worded "John changed the plan of the budget Household" (and Holiday), seen alike by John and Jane, who still sees both once she has deleted Household (S10.8); in `_members_world`, a rollover line taken out of the plan asks about the balance the one taking it out sees: John, never counting what Bob's savings (shared with Jane alone) spent, is asked about 300.00, Jane about 200.00 (S7.1.1, S7.10.3)), `web/server/tests/test_budget_refusals.py` (one direct test: `_line_checked` in John's read session, for a budget shared with him to read, refuses 403 `share-read-only` "You can read this budget but not change it.").

Counts: killed 22, standing 0, queued 11, bug 0, still left 0 (33).

- `moolakata.ui.budgets.x__budget_accounts__mutmut_3`: equivalent: `expire=None` for `False` in `as_server`: both falsy (`if expire:`), the user's session left as it is either way.
- `moolakata.ui.budgets.x__budget_accounts__mutmut_7`: equivalent: unread text, the `as_server` reason.
- `moolakata.ui.budgets.x__budget_accounts__mutmut_8`: equivalent: unread text, the `as_server` reason.
- `moolakata.ui.budgets.x__line_checked__mutmut_20`: equivalent: unread text, the `as_server` reason (`why`).
- `moolakata.ui.budgets.x__line_checked__mutmut_21`: equivalent: unread text, the `as_server` reason (`why`).
- `moolakata.ui.budgets.x__line_checked__mutmut_24`: equivalent: `expire=None` for `False`, both falsy.
- `moolakata.ui.budgets.x__planned__mutmut_1`: equivalent: `b.updatedAt = None`: the write hook (`mapping._touch`) stamps `updatedAt` with now whatever was set, and the budget is dirtied either way, so its version moves alike. Only under a stopped clock, in the very moment of the budget's last write, does None move the version where now leaves it (a same value set); a real clock never repeats an instant.
- `moolakata.ui.budgets.x__planned__mutmut_4`: equivalent: unread text, `unscoped=None`: the unit of work only adds an Activity row and reads no table with an access view, so a session naming no reason runs the same.
- `moolakata.ui.budgets.x__planned__mutmut_5`: equivalent: unread text, the `unscoped=` reason.
- `moolakata.ui.budgets.x__planned__mutmut_6`: equivalent: unread text, the `unscoped=` reason.
- `moolakata.ui.budgets.x__planned__mutmut_7`: equivalent: unread text, the `unscoped=` reason.

Also queued, for survivors counted killed (coordinator's note 3):

- `moolakata.ui.budgets.x__line_checked__mutmut_5`, `_9` (the write check asked as read): remove: `_line_checked`'s `"write"` restates the save's own checks: `may_create` asks write of the budget a new line names (the table's `Seen.child("budgetId")`, refused at `budgetId` 403 before the kind's code runs) and `_line_editable` asks it for a change; `_line_checked` could read the budget without asking again. Killed by `test_a_plan_line_is_checked_only_for_one_who_writes_the_budget`; with the check gone, that test goes.

Proof: `donclaudio777/MoolaKata:46979495736` (head 8dc4190b), killed 22, survived 11 (the eleven queued above).

Doubts:
- `_line_checked_27`, `_28` and `_budget_accounts_6`, `_9` (`expire=True`: the user's session expired after the server's work) are a real failure, not an equivalent: in a save whose later op checks a line of another budget, the budget an earlier op saved is left expired and is never read again before the commit, so the after-commit Activity entry (`_planned`'s `record`, reading `b.id`) raises `DetachedInstanceError` and the save answers 500. The test saves Household's lines, then Holiday's reserve line (which also reaches `_budget_accounts`), and asserts the save and both entries. `_3` and `_24` (`None`) are falsy like `False`, so queued as equivalent.
- `_line_checked_5`, `_9` are queued `remove:` because the save already asks for write access first. The owner may rather keep the check as a second guard, like the standing kind for access checks; if so, the `remove:` line goes and the direct test stays.
- `_planned_13`, `_19` (the entry's owner dropped) show only once the budget is deleted, as in batch 19; the same doubt applies (S10.8 says nothing of a deleted item).
- `_planned_1`'s equivalence rests on a real clock; under the tests' stopped clock a plan saved in the very moment of the budget's last write leaves its version where it was (the code as it is), so a test can't tell the stamp from None without pinning that.
- The tests stub nothing. The direct test of `_line_checked` passes a plain namespace as its `ctx` (session and caller only). The API tests run in about a second each, the direct one in well under a second. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): 22 killed, 11 survived, matching the proof. The scratch copy is deleted. The helper picked this batch's run and printed its outcomes correctly.

## Batch 22

Files: `web/server/tests/test_moves.py` (two tests through the API: a month lists its own moves, never September's in October, each whole (from and to, their labels, amount, note, by whom, when, landed or not, version), a move between categories and landed money given to a reserve, in the order made though the first's id, from a browser an hour ahead, sorts after the second's (S7.11, S7.10.5); a move whose category is gone, deleted directly, still shows in its month with its other side named), `web/server/tests/test_budget_refusals.py` (two tests through the API: a category planned twice, a line changed from a month before its own and a line deleted, each refused at its field with its code and words (S7.1.2); John, reading Jane's budget, deleting a line, changing its category or changing it from a stale version, refused 403 `share-read-only` each time, before what the change would break (S7.1.1, S10.3)), `web/server/tests/test_plan_save.py` (two tests through the API: a category taken out from January and planned again from January, the new line holds and the taking out is deleted by Jane, its saver (schema.md §4); a reserve's account named in the record a save answers with and in a stale change's current line (S7.10.4, S13.8.6)).

Counts: killed 36, standing 1, queued 0, bug 0, still left 0 (37).

- `moolakata.ui.budgets.x__moves_out__mutmut_11`: standing: filter. `BudgetMove.deleted == false()`: both callers read in the user's session (the month view's `db.read(user=...)`, the save's `db.tx(user=...)` for `_move_read`), and BudgetMove's access view (`Seen.child("budgetId")`) reads its Effective view, so a deleted move has no row there.

Also queued, for a survivor counted killed (coordinator's note 3):

- `moolakata.ui.budgets.x__moves_out__mutmut_26`: remove: `cat_id in tr.by_id` in `_moves_out`' `label` restates the categories' own rule: a category a live move names can't be deleted (`categories.used` counts moves; a merge moves them onto the other), so no move names one missing from the tree. Killed by `test_a_move_whose_category_is_gone_still_shows_in_its_month`, a category deleted directly; with the check gone, that test goes.

Proof: `donclaudio777/MoolaKata:46993662512` (head 1f53a298), killed 36, survived 1 (the standing filter above).

Doubts:
- `_line_update_56` and `_78` (the balance asked about as the taker sees it, and "it stops being kept") are killed by batch 21's `test_a_line_taken_out_asks_about_the_balance_its_taker_sees`, which saves through this very path; no new test for them.
- `_moves_out_5` (no order) needs a move whose id sorts out of the order made: ids are the browser's (UUIDv7 from its clock) and the table is stored by id, so the test makes the first move with an id from a browser an hour ahead. Under the tests' stopped clock two moves made in one instant tie on `createdAt`; the test moves the clock a minute between them.
- The gone-category test asserts only that the move is listed with its ids and its other side's label; it doesn't pin the gone side's label (today "To Budget"), which nothing should ever show.
- `_line_editable_23`, `_27` (the write check asked as read): `_line_checked` asks write again in an update, so the reader's refusal is told apart only where something answers first: a delete (`plan-line-delete`), a changed category (`line-fixed`) or a stale version (412). Not an access check restating the session's scoping: the reader's session sees the line.
- `_line_create_33` (`deletedById` None) is read by nothing but the row itself; the test reads it unscoped, stating schema.md §4's who-deleted rule.
- The tests stub nothing; the API ones run in about a second each. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): 36 killed, `_moves_out_11` survived. The scratch copy is deleted.

## Batch 23

Files: `web/server/tests/test_budget_refusals.py` (two tests through the API: a move in a budget without moves refused at `moves`, `moves-off` "Turn on moves in the budget's settings."; a move from a category to itself, and in a tracking budget from or to To Budget, refused at `toCategoryId`, `move-invalid`, with its words (S7.1.4, S7.11); a move into a card's line refused at `cardId`, `card-unknown` "One of an envelope budget's cards.", for a tracking budget's card, a card the envelope budget counts only from the month after, a checking account, an account not there, and a card with a category beside it, and made for the card counted that month (S7.13.2)), `web/server/tests/test_moves.py` (one test through the API: John, writing Jane's budget, moves money with no note: the month lists it as his with no note, and it is one `budget.moved` entry by John about the budget, worded "John moved money between categories in the budget Household", seen alike by John and Jane, who still sees it once she has deleted the budget (S7.11, S10.8)).

Counts: killed 42, standing 0, queued 1, bug 0, still left 0 (43).

- `moolakata.ui.budgets.x__move__mutmut_169`: equivalent: `b.updatedAt = None`, as batch 21's `_planned_1`: the write hook (`mapping._touch`) stamps `updatedAt` with now whatever was set, and the budget is dirtied either way, so its version moves alike. Only under a stopped clock, in the very moment of the budget's last write, does None move the version where now leaves it; a real clock never repeats an instant.

Proof: `donclaudio777/MoolaKata:47004241721` (head 30df3f65), killed 42, survived 1 (the equivalent queued above).

Doubts:
- `_155`, `_164` (the move's maker dropped) were already killed by batch 22's `test_a_months_moves_are_listed_whole_in_the_order_made` (`byName` "Jane"); the new Activity test names John's too.
- `_175`, `_181` (the entry's owner dropped) show only once the budget is deleted, as in batches 19 and 21; the same doubt applies (S10.8 says nothing of a deleted item).
- `_60` (`and` for the first `or`) is killed both by a tracking budget's card it counts and by an envelope budget naming an account not there (the change reads `card.type` of None: a 500); `_57` by a card counted only from the month after and by a card with a category beside it.
- `_167` (`"XXXX"` for a missing note) is killed by a move sent with no note; a note of only spaces is None either way.
- The tests stub nothing; the API ones run in about a second each. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): 42 killed, `_169` survived, matching the proof. The scratch copy is deleted. The helper picked this batch's run and printed its outcomes correctly.

## Batch 24

Files: `web/server/tests/test_budgets.py` (one test, `_card_month` called directly in an unscoped session on rows made there, as the Where the money is view reads it: a card's month is what it owes at the month's end (none of November's), what was paid into it by transfer that month, a payment on the first day and one of exactly a dollar, never a refund, and its charges that month, interest on the last day, a fee in no category and a charge in *Fees and charges*, never a purchase or a fee given back; never a deleted transaction or another account's (Checking's own fee); a card with nothing that month owes what it did, paid and charged a Decimal 0 (S7.10.4, S7.1.6)).

Counts: killed 25, standing 0, queued 2, bug 0, still left 0 (27).

- `moolakata.ui.budgets.x__card_month__mutmut_40`: equivalent: `amount >= 0` lets a transfer of 0 into the sum of payments, which adds nothing.
- `moolakata.ui.budgets.x__card_month__mutmut_52`: equivalent: `amount <= 0` lets an interest or fee of 0 into the charges' sum, which adds nothing (and `-Decimal(0)` is `Decimal('0')`).

Proof: `donclaudio777/MoolaKata:47012149898` (head 22e37781), killed 25, survived 2 (the two queued above).

Doubts:
- `_53` (`amount < 1`) is killed by a fee given back (+0.50 in *Fees and charges*): the code counts only money out as charges, so a fee refunded lowers what is owed but not the month's charges. The test pins that; if the owner wants charges net of fees given back, it is a code change.
- `_38` and `_50` (`sum` without its `Decimal(0)` start) are killed by asserting a Decimal when nothing was paid or charged (coordinator's note 9).
- `_9` (no account filter) is killed by Checking's own fee; Checking's halves of the card's payments are money out and never counted as paid either way.
- The test stubs nothing and runs in well under a second. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): 25 killed, `_40` and `_52` survived, matching the proof. The scratch copy is deleted. The helper picked this batch's run and printed its outcomes correctly.

## Batch 25

Files: `web/server/tests/test_budget_refusals.py` (three tests through the API on giving landed money: money in an account the budget doesn't count and a $0 transaction refused at `transactionId`, `not-found`; money landed in Checking, which holds no reserve, and interest left out of the budget refused at `amount`, `amount-invalid`; interest of exactly a dollar given whole (S7.10.5, S7.3.5); what is kept as the account's own is of money landed not yet given or of a transfer in from the budget's accounts that month, kept once, never of interest given in full because another transfer in isn't kept (S7.10.4, S7.10.5); money moved into Ally from Bob's savings, which the budget counts and which is shared with Jane alone, refused to Jane (moved in) and given by John, writing the budget (landed to him) (S7.1.1)), `web/server/tests/test_moves.py` (one test through the API: John, writing Jane's budget and reading Ally, gives landed interest: the month lists the move as his, and it is one `budget.landed` entry by John about the budget, worded "John said where money landed in the budget Household's savings goes", seen alike by John and Jane, who still sees it once she has deleted the budget (S7.10.5, S10.8)), `web/server/tests/test_review.py` (one test through the API: an envelope budget's reviewed October, then a savings transfer and a bonus, names "Income", "Saved" and "To Budget", each then and now (S7.14, S7.13.1)).

Counts: killed 28, standing 0, queued 4, bug 0, still left 0 (32).

- `moolakata.ui.budgets.x__give_landed__mutmut_26`: remove: `reserves.held_in`' `b` is never read (it works from the lines, moves and members it is given), so `held_in(srv, None, ...)` answers alike; the parameter could go.
- `moolakata.ui.budgets.x__give_landed__mutmut_41`: equivalent: the tree's viewer (`None` for `c.id`) sets only `Tree.loans`, which only the reserves' balances read (`amounts`' loan payments); giving landed money reads the unassigned, this month's transfers and the reserves' categories, never a balance. (Or `remove:` the viewer from this call.)
- `moolakata.ui.budgets.x__give_landed__mutmut_44`: equivalent: the same, the viewer left out (its default None).
- `moolakata.ui.budgets.x__figures__mutmut_27`: equivalent: `sum` without its `Decimal(0)` start gives int 0 for no moves, and `f"{0:.2f}"` is "0.00" like `Decimal(0)`'s; with moves the sum is a Decimal either way. The figure is kept as text, so no type shows.

Proof: `MojoKata/MoolaKata:47026422437` (head 92c008b6; moved there from `donclaudio777/MoolaKata:47022768583`, cancelled while queued, at the coordinator's word), killed 28, survived 4 (the four queued above).

Doubts:
- `_171`, `_178` (the move's maker dropped) were already killed by batch 22's `test_a_months_moves_are_listed_whole_in_the_order_made` (`byName` "Jane", landed money given by Jane); the new Activity test names John's too.
- `_185`, `_191` (the entry's owner dropped) show only once the budget is deleted, as in batches 19, 21 and 23; the same doubt applies (S10.8 says nothing of a deleted item).
- `_15`, `_18` (members as the owner counts them): Jane matches the transfer by hand (`transferWithId`), as transfers between two people's accounts are not matched by themselves; Bob shares his savings with her to write so she may. The test pins that a transfer from an account the budget counts but the giver can't see is landed money to the giver (S7.1.1: what Where the money is shows them); the owner may see giving money another person moved in as odd, but it is what the code's comment states.
- `_113` (`if (h) or True`): money landed in an account holding no reserve is refused at `amount` ("No more than is unassigned of it."), not at `transactionId`: the test pins today's field; the owner may prefer `not-found` there.
- `_125` is killed twice: interest given in full then kept (another transfer in not kept) and a transfer in kept twice.
- The tests stub nothing; the API ones run in about a second each. Each change was tried before the proof against a scratch copy of the package (coordinator's note 1): 28 killed, `_26`, `_41`, `_44` and `_figures_27` survived. The scratch copy is deleted.
