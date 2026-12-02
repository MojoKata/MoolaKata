# Relay progress: settling mutation survivors, lane 1

Areas projections, education, assets, giving, loans, options: 45 batches (docs/relay/batch-N.txt), whole functions of about 40 survivors, from the round's starting records (PR #704) at main 62ab54cb. One agent at a time; the coordinator checks each batch before the next starts. Proofs on donclaudio777/MoolaKata.

## Batch 1

Files: `web/server/tests/test_projection_edges.py` (`test_a_holding_grows_by_its_class`: seven
rows), `web/server/tests/test_projections.py` (`test_built_on_a_portfolio_starts_from_its_accounts_only`,
`test_built_on_several_accounts_is_named_by_their_count`).

Counts (19): killed 11, standing 0, queued 8, bug 0, still left 0.

Queued:

- `moolakata.projections.x_asset_class__mutmut_3`: remove: the symbol's part of `name` matters
  only for a phrase split across symbol and name (symbol "REAL", name "Estate Fund"); every
  other match the symbol's own search makes; drop the symbol from `name`, or pin the split phrase.
- `moolakata.projections.x_asset_class__mutmut_4`: equivalent: a missing symbol read as "XXXX" in `name` matches no pattern.
- `moolakata.projections.x_asset_class__mutmut_6`: equivalent: a missing name read as "XXXX" matches no pattern.
- `moolakata.projections.x_asset_class__mutmut_36`: equivalent: a missing symbol searched as "XXXX" for REIT matches nothing, as "" doesn't.
- `moolakata.projections.x_asset_class__mutmut_44`: equivalent: the same, for BOND.
- `moolakata.projections.x_asset_class__mutmut_51`: equivalent: the same, for INTL.
- `moolakata.projections.x__accounts__mutmut_29`: remove: the `[]` default for `ids` is never read: a save refuses accounts without a non-empty id list (`ui/projections.py` `_check`), and `_backing` passes only accounts or portfolio specs.
- `moolakata.projections.x__accounts__mutmut_31`: remove: the same default, as mutmut_29.

Proof: `donclaudio777/MoolaKata:46821802890`: killed 11, survived 8 (the 8 queued).

Doubts:

- `web/dev.sh mutate check` fails in this worktree: `agents/` (the submodule) isn't checked
  out, so `agents/skills/mutation/mutate.py` is missing. I relied on the proof; a
  `git submodule update --init` in the worktree would bring it back for later batches.
- The six `equivalent:` ones could all go at once with one decision on the `or ''` fallbacks
  (they're only there to keep "None" out of the f-string and the searches).

## Batch 2

Files: `web/server/tests/test_projection_edges.py`: `test_a_typed_amount_grows_by_its_own_mix_60_40_unless_set`,
`test_accounts_grow_by_what_they_hold_and_name_what_they_leave_out` and
`test_accounts_with_nothing_grown_start_from_nothing_held_as_cash` (direct calls of `built_on`,
the accounts path over a stubbed `_accounts`, `repo.load` and `valuation.parts` with plain
`Part`s and `Instrument`s; helper `_built_on_held`), and two lines added to
`test_a_savings_target_on_a_loan_alone_has_nothing_to_track` (its start of nothing goes out as
an exact `0.0`, S13.8.2).

Counts (60): killed 50, standing 0, queued 10, bug 0, still left 0.

Queued:

- `moolakata.projections.x_built_on__mutmut_3`: remove: the `"typed"` default for `kind` is never read: a save refuses a `builtOn` without one of its three kinds (`ui/projections.py` `_check`, built-on-invalid); `_tracking`'s `spec.get("kind", "typed")` is the same dead default.
- `moolakata.projections.x_built_on__mutmut_5`: remove: the same default, as mutmut_3.
- `moolakata.projections.x_built_on__mutmut_8`: remove: the same default, as mutmut_3.
- `moolakata.projections.x_built_on__mutmut_9`: remove: the same default, as mutmut_3.
- `moolakata.projections.x_built_on__mutmut_17`: remove: the `0` default for a typed `amount` is never read: a save refuses a typed amount that is missing (`_amount`, amount-invalid), and R3.11 says a blank is never read as 0, so no test should pin it; `spec["amount"]` would say so.
- `moolakata.projections.x_built_on__mutmut_19`: remove: the same default, as mutmut_17.
- `moolakata.projections.x_built_on__mutmut_22`: remove: the same default, as mutmut_17.
- `moolakata.projections.x_built_on__mutmut_38`: remove: `or 1` on the typed mix's total is never read: `_mix` refuses a mix adding up to nothing and the default adds to 100 (and with every share 0 any divisor gives the same weights).
- `moolakata.projections.x_built_on__mutmut_150`: equivalent: a crypto with no symbol searched as "XXXX" matches BTC no more than "" does.
- `moolakata.projections.x_built_on__mutmut_167`: equivalent: `total` is read only by `if total` and as a divisor once something is positive; with nothing positive, int 0 and `Decimal(0)` are both false.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (laid out as the repository, `src/` imported ahead by `PYTHONPATH`): the 50 killed,
the 10 queued survived.

Proof: `donclaudio777/MoolaKata:46826534066`: killed 50, survived 10 (the 10 queued).

Doubts:

- The accounts-path test stubs `_accounts`, `repo.load` and `valuation.parts` on the
  `projections` module (monkeypatch) rather than building accounts with options, unpriced
  holdings, a zero-valued bond, coins and a fund listed BTC through the API: fast and exact, but
  it trusts `valuation.Part`'s shape (an option's part has kind "option" and a value). Say if a
  world-built version is wanted instead.
- `mutmut_157` (`sum(by_class.values(), )`) is killed through the API only: with nothing grown
  the start was an int 0, written `0` rather than the exact `0.0` (S13.8.2).

## Batch 3

Files: `web/server/tests/test_projection_edges.py`: `test_tracking_follows_only_what_a_projection_grows`
(widened: a brokerage with a priced security and a priced option, a home, a loan with terms;
tracking's point equals the start; helper `_closed`),
`test_tracking_draws_a_point_every_step_of_its_span_and_its_last_day`,
`test_a_couple_with_one_not_worked_out_is_unready_by_that_one`,
`test_a_users_birth_year_not_set_is_set_in_their_profile`, `test_bitcoin_is_kept_as_btc_or_btc_usd`
(`_bitcoin` takes a `symbol`), and `test_a_retirement_reads_its_peoples_birth_years_live` asserts
its answer's people whole; `web/server/tests/test_dashboard.py`:
`test_an_allocation_puts_each_part_in_its_class_and_shares_what_is_held` asserts each part's
`allocation_class` and that a part worth exactly 1 takes its share.

Counts (40): killed 32, standing 0, queued 8, bug 0, still left 0.

Queued:

- `moolakata.projections.x_grows_as__mutmut_15`: remove: `if inst` is never false: a position's instrument is always there (every `instrumentId` it comes from is a non-null foreign key to Instrument); `asset_class(s.get(...))` would say so.
- `moolakata.projections.x_grows_as__mutmut_28`: remove: the `None` default of `getattr(part.item, "metal", None)` is never read: an item's part always carries its Item, which has a `metal` column; `part.item.metal` would say so.
- `moolakata.projections.x_allocation__mutmut_25`: equivalent: an int 0 start differs from `Decimal(0)` only when nothing is held, and then `total` is never read.
- `moolakata.projections.x__grown_series__mutmut_23`: equivalent: `options=None` leaves options out as `False` does (`valuation.series` reads `not options`).
- `moolakata.projections.xǁUnreadyǁ__init____mutmut_1`: equivalent: unread text: the exception's args; `compute` reads `u.errors` only.
- `moolakata.projections.x_person_row__mutmut_27`: equivalent: unread text: the `unscoped=` reason.
- `moolakata.projections.x_person_row__mutmut_30`: equivalent: unread text: the same.
- `moolakata.projections.x_person_row__mutmut_31`: equivalent: unread text: the same.

Also for the owner (coordinator's note 3), killed by a direct test of the rule:

- `moolakata.projections.x_allocation_class__mutmut_2`, `_3`: remove: through `allocation`, its
  only caller, a loan's part is minus what is owed, never more than nothing, so `value > 0`
  already leaves it out; the loan check matters only to a direct caller of `allocation_class`.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (laid out as the repository, `web/ui` linked too, the unchanged copy passing first):
the 32 killed, the 8 queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:46832835503`: killed 32, survived 8 (the 8 queued).

Doubts:

- `test_tracking_follows_only_what_a_projection_grows` takes about 1.1 s (eleven API saves);
  it kills seven of `_grown_series`'s changes at once, so I kept it whole rather than split.
- The step test moves the clock 151 days and signs in again, as
  `test_tracking_against_the_band_and_the_alert_when_behind` does after its month.

## Batch 4

Files: `web/server/tests/test_projection_edges.py`: `test_saving_to_a_date_already_reached_saves_nothing_more`
(new: a direct test of `_until`, an end date on or before today gives no years, a date ahead
its years and the part of its last, never past the default),
`test_a_savings_targets_persons_age_ends_its_saving_for_one_not_shown_them` (new: one shared a
savings target that saves until a private person's age sees the owner's results), and
`test_a_savings_target_saves_until_a_household_persons_age` gains an age already reached
saving nothing more (equal to saving nothing a month); `web/server/tests/test_projections.py`:
`test_one_shared_a_projection_sees_its_results_over_what_it_is_built_on` asserts that, once
shared the portfolio or the account, the reader sees `builtOn` with its id(s).

Counts (11): killed 6, standing 0, queued 5, bug 0, still left 0.

Queued:

- `moolakata.projections.x__until__mutmut_41`: remove: `if years else 1.0` restates the formula: `years` is 0 only when `span` is 0, and then `span - (years - 1)` is 1.0 already; `mine = (years, span - (years - 1))` would say so.
- `moolakata.projections.x__birth_year__mutmut_22`: equivalent: unread text: the `unscoped=` reason.
- `moolakata.projections.x__birth_year__mutmut_23`: equivalent: unread text: the same.
- `moolakata.projections.x_seen_spec__mutmut_19`: remove: the `[]` default for `ids` is never read: a save refuses an accounts `builtOn` without an id list (`ui/projections.py` `_check`); `spec["ids"]` would say so.
- `moolakata.projections.x_seen_spec__mutmut_21`: remove: the same default, as mutmut_19.

Also for the owner (coordinator's note 3), killed by the direct test of `_until`:

- `moolakata.projections.x__until__mutmut_45`: equivalent through the callers: with no years
  of saving the part of the last is never read (`engine._simulate` reads it only for
  `t == contribute_years`, t from 1; a savings target's `contribute_years == target_index`
  never holds at 0); the direct test pins `(0, 1.0)` as `_until`'s answer.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first): the 6 killed, the 5 queued survived. Copy
deleted.

Proof: `donclaudio777/MoolaKata:46838801502`: killed 6, survived 5 (the 5 queued).

Doubts:

- `_birth_year`'s `unscoped=` reason: mutmut_19 (reason `None`) is not unread text, since
  `scoping._scope` takes a falsy reason as scoped and weaves the reader's access in. Killed by a
  reader who doesn't see the person (a private person); 22 and 23 (the wording) are queued.
- A first proof run (`46838460040`) on the first commit was cancelled once the second test
  was added. The proof above ran on the head with both commits.
- `_until`'s date and age past-or-reached rules are pinned by a direct test (the clock would
  have to move past a saved end date to reach them through the API); the age one is also
  pinned through the API (an age reached this year saves the same as saving nothing).
