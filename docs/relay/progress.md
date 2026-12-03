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

## Batch 5

Files: `web/server/tests/test_projection_edges.py`: direct calls of `prepare` on projections
saved through the API (helpers `_prepared`, `_my_assumptions`; nothing stubbed):
`test_a_couples_retirement_plan_is_read_from_its_people_and_inputs` (the whole `Plan` of a
couple's retirement on the owner's own assumptions: an until age of the second person, two
incomes, one not inflating and one with `inflates` left out, no withdrawal, runs 200, the seed),
`test_a_retirement_saves_until_the_year_before_it_and_runs_two_years_at_least` (retired long
since, retiring in two years, in fifteen), `test_a_retirement_saving_until_a_date_reads_no_ones_age`,
`test_an_education_plan_pays_schools_costs_from_its_start`,
`test_a_savings_target_a_day_away_counts_that_day_of_its_year`,
`test_a_bitcoin_model_draws_a_path_only_for_bitcoin_held` (a dollar of bitcoin, half crypto,
no crypto, your assumption), and the bug's
`test_an_income_missing_whose_it_is_its_age_or_its_amount_is_refused` (xfail, strict).

Counts (103): killed 82, standing 0, queued 12, bug 9, still left 0.

Queued:

- `moolakata.projections.x_prepare__mutmut_4`: remove: `p.inputs or "{}"` never reads its fallback: `inputs` is a non-null column a save always writes as a JSON object; `json.loads(p.inputs)` would say so (`compute` has the same).
- `moolakata.projections.x_prepare__mutmut_133`: equivalent: the `0` default of an until's `person` is read only for an until date, and `_until` reads no birth year for a date.
- `moolakata.projections.x_prepare__mutmut_134`: equivalent: with no until, `_until` returns the default and reads no birth year, so whose it is can't matter.
- `moolakata.projections.x_prepare__mutmut_147`: remove: `if retire_index > 1 else 0` restates `max(1, ...)`: `retire_index` is 1 at least, and `1 - 1` is 0 already; `retire_index - 1` would say so.
- `moolakata.projections.x_prepare__mutmut_150`: remove: the same, as mutmut_147.
- `moolakata.projections.x_prepare__mutmut_182`: remove: `min(..., len(people) - 1)` on an income's person restates the save's check (`_check_inputs`: person 0 to the people listed less one, and `people_of` gives every one or raises Unready); `people[int(item["person"])]` would say so.
- `moolakata.projections.x_prepare__mutmut_338`: remove: an education goal's `last_part = 1.0` in its branch restates the `if p.goal in ("retirement", "education")` after the branches; keep one.
- `moolakata.projections.x_prepare__mutmut_339`: remove: the same, as mutmut_338.
- `moolakata.projections.x_prepare__mutmut_398`: remove: the same: "education" in the later tuple restates its branch's own `last_part = 1.0`.
- `moolakata.projections.x_prepare__mutmut_399`: remove: the same, as mutmut_398.
- `moolakata.projections.x_prepare__mutmut_428`: remove: `taxtables.figures(s, year)` passes what `figures` takes for none, `clock.today().year`; `taxtables.figures(s)` would say so (or keep it, and mark).
- `moolakata.projections.x_prepare__mutmut_430`: remove: the same, as mutmut_428.

Bug (one, nine survivors): the save takes an income row with its `person`, `fromAge` or
`monthly` left out (`_check_inputs` refuses each blank, `required=True`, but not missing:
`asked` isn't set for them), and `prepare` reads the missing one as person 0, age 67 or $0 a
month, against R3.11. Test: `test_an_income_missing_whose_it_is_its_age_or_its_amount_is_refused`
(xfail strict, one case per key). Once refused, these defaults are never read: `remove:`.

- `moolakata.projections.x_prepare__mutmut_176`: bug: an income's missing `person` read as 0 (here `None`, a TypeError).
- `moolakata.projections.x_prepare__mutmut_178`: bug: the same, as mutmut_176.
- `moolakata.projections.x_prepare__mutmut_181`: bug: the same, read as person 1.
- `moolakata.projections.x_prepare__mutmut_197`: bug: an income's missing `fromAge` read as 67 (here `None`).
- `moolakata.projections.x_prepare__mutmut_199`: bug: the same, as mutmut_197.
- `moolakata.projections.x_prepare__mutmut_203`: bug: the same, read as 68.
- `moolakata.projections.x_prepare__mutmut_208`: bug: an income's missing `monthly` read as $0 (here `None`).
- `moolakata.projections.x_prepare__mutmut_210`: bug: the same, as mutmut_208.
- `moolakata.projections.x_prepare__mutmut_213`: bug: the same, read as $1.

Also for the owner (coordinator's note 3), killed by a direct test of `prepare`'s result:

- `moolakata.projections.x_prepare__mutmut_53`, `_54`, `_55`: remove: through `compute`, its
  only caller, the starting `start_part`, `contribute_part` and `people` are never read:
  `contribute_part` is set in every branch, `start_part` is read only for education, which
  sets its own, and `people` only for retirement, which sets its own. Killed by the savings
  test asserting a savings target names no people and keeps a whole year's start part.
- `moolakata.projections.x_prepare__mutmut_159`: shape: killed by an until date with a
  `person` past the people (`{"date": ..., "person": 1}` for one person), which the save takes
  unchecked and nothing reads; `min(..., len(people) - 1)` keeps it from an IndexError. Refusing
  a `person` beside a date (the KEYS rule: no input kept unread) would make the clamp a
  `remove:` and drop `test_a_retirement_saving_until_a_date_reads_no_ones_age`.

Tried each change before the proof against the new tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first): the 82 killed, the 21 others survived. Copy
deleted.

Proof: `donclaudio777/MoolaKata:46845944906`: killed 82, survived 21 (the 12 queued and the 9 of the bug).

Doubts:

- The couple's test compares `Plan.__dict__` whole with literal figures (fees by
  `pytest.approx`, `0.1 / 100` not being exactly `0.001`); the seed is checked as
  `engine.seed_of(id, stored inputs, str(start))`, which restates the call but is what fixes
  a projection's fan.
- The bug's fix is in `ui/projections.py` (`asked=True` on the three income keys, or a
  missing key refused as a blank one is), not in `prepare`.

## Batch 6

Files: `web/server/tests/test_projection_edges.py`, a new section "what `compute` sends":
`test_an_unready_projection_is_still_named_by_what_it_is_built_on` (built on an account, its
person's birth year cleared), `test_one_shared_a_projection_is_named_only_the_left_out_accounts_shared_with_them`
(a house and a loan left out; the reader shared the house's account only),
`test_a_savings_answer_counts_a_target_met_exactly_as_reached` (the savings answer whole, on
cash overridden to 0% return and 0 volatility at no fees, so every run ends exactly at the
target; the fan's percentile keys, its runs and its seed),
`test_a_savings_target_of_nothing_is_certain`, `test_a_model_with_cases_draws_its_bear_base_and_bull`
(Saylor and ARK), `test_a_retirement_past_its_horizon_gives_the_median_at_the_horizon`, and
`test_a_figure_however_large_goes_out_to_the_cent` (a direct test of `_cents`). Nothing stubbed.

Counts (32): killed 27, standing 0, queued 5, bug 0, still left 0.

Queued:

- `moolakata.projections.x_compute__mutmut_27`: remove: `p.inputs or "{}"` never reads its fallback: `inputs` is a non-null column a save always writes as a JSON object (as `prepare`'s mutmut_4, batch 5); `json.loads(p.inputs)` would say so.
- `moolakata.projections.x_compute__mutmut_104`: remove: `taxtables.figures(s, plan.first_year)` passes what `figures` takes for none: `first_year` is `clock.today().year` (`prepare`); as `prepare`'s mutmut_428 (batch 5).
- `moolakata.projections.x_compute__mutmut_106`: remove: the same, as mutmut_104.
- `moolakata.projections.x_compute__mutmut_165`: remove: `_education_answer` never reads its `p` parameter; drop it.
- `moolakata.projections.x_compute__mutmut_181`: remove: `if target else 1.0` restates the comparison: a target is read at year 1 at least (`target_index = max(1, ...)`) and every balance from year 1 on is 0 or more (`engine._simulate`'s `np.maximum`), so with a target of 0 the share of runs at or above it is 1.0 already.

Tried each change before the proof against the new tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first): the 27 killed, the 5 queued survived. Copy
deleted.

Proof: `donclaudio777/MoolaKata:46857565822`: killed 27, survived 5 (the 5 queued).

Doubts:

- `test_a_retirement_past_its_horizon_gives_the_median_at_the_horizon` pins the code's clamp
  (kills mutmut_150, _151): a save takes a horizon age (60) before the retirement age (62),
  and the answer's "at retirement" is then the median at the horizon, its retire year still
  2041. Whether a horizon before retirement should be refused instead is a `shape:` question
  for the owner; if refused, the clamp becomes a `remove:` and the test goes.
- The left-out test takes about 1.5 s (five API saves and two shares), as its peers do.

## Batch 7

Files: `web/server/tests/test_projection_edges.py`, a new section "an education plan's
school": `test_an_education_plan_pays_for_its_years_of_school_at_their_cost` (a direct call of
`education_school` for a person made through the API, its whole result, every input given:
a start age of 20 and one year of school at the public average; a first year given and the
private average; a typed cost; nothing stubbed), and the bugs'
`test_a_typed_cost_per_year_left_out_or_blank_is_refused` and
`test_a_beneficiary_with_no_birth_year_needs_a_first_year_of_school` (xfail, strict).

Counts (27): killed 16, standing 0, queued 8, bug 3, still left 0.

Queued:

- `moolakata.projections.x_education_school__mutmut_18`: equivalent: unread text: the `unscoped=` reason.
- `moolakata.projections.x_education_school__mutmut_19`: equivalent: unread text: the same.
- `moolakata.projections.x_education_school__mutmut_27`: shape: a start age left out or blank is saved and read as 18 (`_check_inputs` neither asks for it nor refuses a blank); keep 18 as the model's age school starts (S6.2.2 names none, the mockup has no field for it), or refuse it missing and blank as `test_a_blank_the_model_would_read_as_0_or_its_default_is_refused` does education's monthly and fees (R3.11), and then `remove:` the default.
- `moolakata.projections.x_education_school__mutmut_47`: shape: a cost basis left out is saved and read as the public average, and a `cost` typed beside it is kept unread; keep the default, or refuse a missing basis (R3.11; KEYS: no input kept unread), and then `remove:` the default.
- `moolakata.projections.x_education_school__mutmut_48`: shape: the same, as mutmut_47.
- `moolakata.projections.x_education_school__mutmut_69`: remove: `taxtables.figures(s, year)` passes what `figures` takes for none: every caller's `year` is `clock.today().year`; as `prepare`'s mutmut_428 (batch 5).
- `moolakata.projections.x_education_school__mutmut_71`: remove: the same, as mutmut_69.
- `moolakata.projections.x_education_school__mutmut_100`: shape: years of school left out or blank are saved and read as 4 (S6.2.2: "the user sets the years of school"); keep the default, or refuse them missing and blank (R3.11), and then `remove:` the default.

Bugs (two, three survivors):

- `moolakata.projections.x_education_school__mutmut_39`: bug: an education plan for a beneficiary with no birth year and no first year of school is saved, and its school starts eight years on (`birth or year - 10`, plus 18), its figures shown as worked out, against R3.11 (the code's own "nothing stands in"); `_check_school_until` reads the same stand-in. Test: `test_a_beneficiary_with_no_birth_year_needs_a_first_year_of_school` (xfail strict: refused at Save naming them; a birth year cleared after a save would want the unready answer retirement gives). Once refused, the fallback is a `remove:`.
- `moolakata.projections.x_education_school__mutmut_40`: bug: the same, as mutmut_39.
- `moolakata.projections.x_education_school__mutmut_78`: bug: a typed cost basis with its cost left out or blank is saved (`_num(inputs, "cost", ...)`, neither required nor asked) and read as $0 a year, every year of school paid for already, against R3.11. Test: `test_a_typed_cost_per_year_left_out_or_blank_is_refused` (xfail strict, missing and null). The fix is in `ui/projections.py` (`cost` refused missing and blank when the basis is typed); then the `or 0` is a `remove:`.

Also for the owner (coordinator's note 3), killed by the one-year case:

- `moolakata.projections.x_education_school__mutmut_93`: remove: `max(1, ...)` on the years of
  school restates the save's bound (`schoolYears` 1 to 12; a 0 or blank never reaches it, and
  a missing one is read as 4); `int(inputs.get("schoolYears") or 4)` would say so.

Tried each change before the proof against the new test and the education tests beside it,
on a copy of `src/` in the scratchpad (the unchanged copy passing first): the 16 killed, the
11 others survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:46865719925`: killed 16, survived 11 (the 8 queued and the 3 of the bugs).

Doubts:

- The three defaults (start age 18, four years, the public average) are queued `shape:`
  rather than pinned, as note 7 leans: `test_a_blank_the_model_would_read_as_0_or_its_default_is_refused`
  states the rule they break, but lists only education's monthly and fees, so the code's
  author may have meant them as defaults. The killing test gives every input, so it pins none
  of them; only the first year's coming from the birth year (S6.2.2) is pinned.
- The birth-year bug's test asserts only a 422 and the person named in an error, not its
  field (`inputs.firstYear` or `inputs.beneficiary`): that's the fix's to choose.

## Batch 8

Files: `web/server/tests/test_projection_edges.py`: `test_a_baseline_is_its_fans_years_median_and_band_as_made_active`
(the tracking's baseline whole, against the result's years and fan, through the API),
`test_a_savings_target_replaces_only_savings_targets_on_its_accounts` (an active retirement
built on the account a savings target is built on is neither asked about nor turned off),
`test_an_education_answer_weighs_schools_costs_against_the_balance_at_its_start` and
`test_a_school_that_costs_nothing_is_funded_whole` (helper `_college`: $1,000 in cash at a sure
5% with no volatility, 1% fees, the owner's education inflation 0, two years from 2028 at a
typed cost; the answer whole but for `atStart`, `funded` checked against it, and
`neededMonthly`, a search's answer, above nothing), and
`test_a_headline_gives_its_answers_chance_or_funding_as_a_whole_percent` (a direct call of
`headline` for each kind). Nothing stubbed.

Counts (32): killed 22, standing 0, queued 10, bug 0, still left 0.

Queued:

- `moolakata.projections.x__education_answer__mutmut_18`: remove: the `0.0` default of `plan.returns.get(c, 0.0)` is never read: every class a mix holds is one of `CLASS_KEYS` (a typed mix's are checked, `_mix`; `grows_as` gives no other) and the assumptions carry a return for each (`assumptions.py` fills every class); `plan.returns[c]` would say so.
- `moolakata.projections.x__education_answer__mutmut_20`: remove: the same, as mutmut_18.
- `moolakata.projections.x__education_answer__mutmut_21`: remove: the same, as mutmut_18.
- `moolakata.projections.x_subject__mutmut_4`: remove: `p.inputs or "{}"` never reads its fallback: `inputs` is a non-null column a save always writes as a JSON object (as `prepare`'s mutmut_4, batch 5); `json.loads(p.inputs)` would say so.
- `moolakata.projections.x_subject__mutmut_20`: equivalent: a subject is only ever compared with another's (`replaces`), and person ids hold no `|`, so "XX|XX" keeps different people apart and the same together exactly as "|" does.
- `moolakata.projections.x_subject__mutmut_26`: remove: a beneficiary's `kind` is always "person" (a user is refused, `test_an_education_goal_is_for_a_person_never_a_user`), and its id carries its table's prefix anyway; `{who.get('id')}` alone would say so.
- `moolakata.projections.x_subject__mutmut_27`: remove: the same, as mutmut_26.
- `moolakata.projections.x_subject__mutmut_28`: remove: the same, as mutmut_26.
- `moolakata.projections.x__backing__mutmut_4`: remove: `p.builtOn or "{}"` never reads its fallback: `builtOn` is a non-null column a save always writes as a JSON object; `json.loads(p.builtOn)` would say so.
- `moolakata.projections.x_replaces__mutmut_4`: equivalent: `mine` is read only in the savings branch, so working it out for another goal changes no answer (only the work done).

Also for the owner (coordinator's note 3), killed through the API:

- `moolakata.projections.x_make_baseline__mutmut_1`, `_2`: remove: a baseline's `years` goes
  out in the tracking's `baseline`, but nothing reads it: `_on_baseline` counts from the
  baseline's day, and the UI draws the tracking's `band` and points, not `baseline.years`.
  Killed by pinning the baseline the API sends whole (S6.7.2); dropping `years` would drop
  that line of the test.

Tried each change before the proof against the new tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first): the 22 killed, the 10 queued survived. Copy
deleted.

Proof: `donclaudio777/MoolaKata:46872491343`: killed 22, survived 10 (the 10 queued).

Doubts:

- The education answer test checks `funded` against the answer's own `atStart` (rounded to
  cents, so `pytest.approx` at 1e-4) rather than a literal, the engine's growth over a part
  year being its own rule; `needed` is a literal (10,000 / 1.04 + 10,000 / 1.04²).
- The headline test calls `headline(None, ...)`: `headline` never reads its `p` parameter
  (no survivor of this batch says so, but it is a `remove:` candidate beside `_education_answer`'s
  `p`, batch 6).

## Batch 9

Files: `web/server/tests/test_projection_edges.py`, beside the tracking tests:
`test_the_baselines_band_on_a_day_is_a_straight_line_between_its_yearly_points` (a direct
call of `_on_baseline`, coordinator's note 2: points that double each year, on the baseline's
day, 548 and 1,278 days on, and four years to the day, a leap day among them) and
`test_falling_behind_is_checked_as_of_the_last_months_end` (through the API and
`alerts.evaluate`: behind on Oct 31 and back inside since alerts on Nov 3; behind since Nov 2
doesn't, though tracking shows it behind). Nothing stubbed.

Counts (14): killed 10, standing 0, queued 4, bug 0, still left 0.

Queued:

- `moolakata.projections.x_tracking__mutmut_1`: shape: `active`, `baseline` and `baselineAt` are only ever written together (activate sets all three; turning off and being replaced clear all three; `NewProjection` takes none), so an active projection missing just one of the two never exists and only there does `and` differ from `or` (it would then fail on `json.loads(None)` or `None.date()`); a check that the three are set or cleared together would make it impossible, and then the guard is `not p.active` alone (`remove:` the other two).
- `moolakata.projections.x_tracking__mutmut_2`: shape: the same; this one differs only for an inactive projection keeping its baseline and day, which turning off and replacing never leave.
- `moolakata.projections.x_tracking__mutmut_10`: equivalent: unread text: the `as_server` reason.
- `moolakata.projections.x_tracking__mutmut_11`: equivalent: unread text: the same.

Tried each change before the proof against the two new tests and
`test_tracking_against_the_band_and_the_alert_when_behind`, on a copy of `src/` in the
scratchpad (the unchanged copy passing first): the 10 killed, the 4 queued survived. Copy
deleted.

Proof: `donclaudio777/MoolaKata:46878726616`: killed 10, survived 4 (the 4 queued).

Doubts:

- A possible bug beside this batch, not shown by any of its survivors, so not tested: a
  savings target's last fan point is at its date, a part year after the one before
  (`last_part`, engine: "the last counts only the part up to the target date"), but
  `_on_baseline` places every point a whole year apart. Between the last whole year and the
  date the band runs too slowly, and on the date itself its median is short of the baseline's
  median there (made Oct 13, 2026 for Jul 1, 2027: on Jul 1 the band reads
  `p50[0] + 0.71 × (p50[1] − p50[0])`, not `p50[1]`). Retirement and education run whole years
  (`last_part` 1), so the test above pins the rule for whole years only. Whether to file it is
  the coordinator's.
- The straight-line test extrapolates nowhere: past the last point (a target date gone by) the
  band runs on along the last segment; no survivor needed it pinned.

## Batch 10

Files: `web/server/tests/test_projection_edges.py`, beside the tracking tests (nothing stubbed,
all through the API): `test_tracking_draws_a_point_every_step_of_its_span_and_its_last_day`
parametrized over spans of 3, 120 and 151 days (a step of 1, 2 and 2: `// 60`, a day at least);
`test_tracking_is_on_track_inside_its_band_and_on_its_edges` (helper `_held_still`: cash at 0%
return and volatility, no fees, nothing saved, so the baseline stays at $1,000 and the band is
its floor, $980 to $1,020; a day on, a balance exactly on either edge is on track, a cent past
behind or ahead; the tracking whole); `test_tracking_anchors_its_band_on_its_first_days_balance`
($1.00 halved the day it is made active halves the band; all of $1,000 spent that day leaves the
band as made, behind; one made active on nothing, $100 in that day, band of nothing, ahead);
`test_a_viewer_sees_the_sum_of_the_accounts_shared_with_them_and_shared_all_the_whole` (two of
three accounts shared: their sum, partial, the tracking whole; the third shared: the owner's
tracking); and `test_a_baseline_is_its_fans_years_median_and_band_as_made_active` (batch 8)
asserts an untracked tracking whole, with its `since`.

Counts (42): killed 31, standing 0, queued 11, bug 0, still left 0.

Queued:

- `moolakata.projections.x__tracking__mutmut_20`: remove: the `"typed"` default for `kind` is never read: a save refuses a `builtOn` without one of its three kinds (as `built_on`'s mutmut_3, batch 2); `spec["kind"]` would say so.
- `moolakata.projections.x__tracking__mutmut_22`: remove: the same default, as mutmut_20.
- `moolakata.projections.x__tracking__mutmut_25`: remove: the same default, as mutmut_20.
- `moolakata.projections.x__tracking__mutmut_26`: remove: the same default, as mutmut_20.
- `moolakata.projections.x__tracking__mutmut_21`: remove: the typed check restates `if not on.accounts`: `built_on` gives a typed amount no accounts, so it is untracked by the next guard anyway (only the work of `built_on` differs); drop the typed check, or keep it as the shortcut and mark.
- `moolakata.projections.x__tracking__mutmut_28`: remove: the same, as mutmut_21.
- `moolakata.projections.x__tracking__mutmut_29`: remove: the same, as mutmut_21.
- `moolakata.projections.x__tracking__mutmut_39`: equivalent: the owner's `seen` would be every account it is built on (`_accounts` and `seen_accounts` keep only those the owner sees, through the same `access.accounts`), so `len(seen) < len(on.accounts)` never holds for them; working it out changes no answer (only the work done).
- `moolakata.projections.x__tracking__mutmut_92`: remove: `if base["p50"] else Decimal(0)` is never false: a baseline is made only from a worked-out fan (activation refuses an unready one) and every fan has two years at least (retirement `max(2, ...)`, a savings target `target_index + 1`, education `target_index` plus a year of school at least); `_on_baseline` needs two points too.
- `moolakata.projections.x__tracking__mutmut_100`: remove: the same, the `Decimal(0)` of the branch never taken.
- `moolakata.projections.x__tracking__mutmut_101`: remove: the same, as mutmut_100.

Killed already by earlier batches' tests (kept in the count; the proof shows them):
`mutmut_15`, `_16` (the untracked `baseline` key, batch 8's baseline test) and `mutmut_55`
(`/ 60` gives a float step, which `valuation.series` can't slice by: batch 3's 151-day test).

Tried each change before the proof against the tracking tests of `test_projection_edges.py` and
`test_projections.py`, on a copy of `src/` in the scratchpad (the unchanged copy passing
first): the 31 killed, the 11 queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:46885861782`: killed 31, survived 11 (the 11 queued).

Doubts:

- The tracking's `baseline` goes out in all three shapes and `since` in the untracked one,
  but the UI reads neither there: the Tracking card shows `since` only when tracked
  (`projections.js`, `linked.js`), and nothing reads a tracking's `baseline` (batch 8 pinned
  it as S6.7.2 sends it, so these follow). Dropping them from the untracked answer, or
  `baseline` from all, would be a `remove:` for the owner.
- `mutmut_109` (`first >= 0`) is killed by a 500: a projection made active on nothing, money
  in the same day, divides by a zero start. The test pins the answer (ahead of a band of
  nothing), not the error.
- A projection made active on nothing can't be anchored (no ratio to a start of nothing):
  money in later that day stays above its band, "ahead", until re-baselined. That is the
  code's rule as it stands (the test pins it); whether the band should then shift by the
  first day's balance instead of scaling is the owner's.

## Batch 11

Files: `web/server/tests/test_projections.py`: two rows added to
`test_each_assumption_is_refused_at_its_field` (a return of 100.5, an inflation of 20.5);
`test_each_assumption_on_its_bounds_is_taken_and_read_back_as_saved` (every bound taken, the
whole figures read back, education inflation and the bitcoin model among them; helper
`_my_assumptions`); `test_assumptions_leaving_out_a_class_are_refused_at_its_figures` (no
`classes`, a class left out); `test_a_class_that_isnt_figures_leaves_the_rest_checked`;
`test_a_viewers_own_assumptions_never_work_out_anothers_projection`;
`test_projections_are_listed_by_name`; and the bug's
`test_one_shared_a_projection_sees_it_worked_out_on_its_owners_assumptions` (xfail, strict).
`web/server/tests/test_projection_edges.py`:
`test_the_power_law_and_log_regression_price_a_year_at_its_middle` (a direct test of
`bitcoin.days_since_genesis`, `power_law` and `log_regression` at the shipped fits). Nothing
stubbed.

Counts (34): killed 26, standing 1, queued 7, bug 0, still left 0.

Standing:

- `moolakata.projections.assumptions.x_row_of__mutmut_5`: standing: filter: `AssumptionSet.deleted == false()`; every caller runs `row_of` in a user's session, whose per-user view hides a deleted set.

Queued:

- `moolakata.projections.assumptions.x_load__mutmut_11`: remove: the `{}` default of `saved.get("classes", {})` is never read: a save refuses figures without `classes` (`check`, each class refused at its figures) and the only other writer, `save`, is called by tests alone; `saved["classes"]` would say so.
- `moolakata.projections.assumptions.x_load__mutmut_13`: remove: the same default, as mutmut_11.
- `moolakata.projections.assumptions.x_save__mutmut_8`: remove: `assumptions.save` is called by no server code (the save route writes the row itself, `_assumptions_create` and `_assumptions_update` in `ui/projections.py`), only by tests, and the stored text's key order can't change what `load` reads; drop `save` (tests then write through the route).
- `moolakata.projections.assumptions.x_save__mutmut_10`: remove: the same, as mutmut_8.
- `moolakata.projections.assumptions.x_save__mutmut_11`: remove: the same, as mutmut_8.
- `moolakata.projections.assumptions.x_check__mutmut_19`: equivalent: the stand-in classes for `classes` that isn't a group only keep the loop from a second error per class; any figures in range (a return or volatility of 1 as of 0) give the same answer.
- `moolakata.projections.assumptions.x_check__mutmut_22`: equivalent: the same, as mutmut_19.

Bug (found beside the batch, no survivor of its own; for the coordinator to file):

- A viewer sees a shared projection worked out on the shipped assumptions, not its owner's
  (S6.1: "a viewer sees its results"; `prepare`: "its owner's assumptions"). `prepare` calls
  `assumptions.load(s, p.ownerId)` in the viewer's session, whose per-user view hides the
  owner's AssumptionSet, so `row_of` finds none: the owner with inflation 4% sees 4%, the viewer
  2.5%, and their fans differ. Test:
  `test_one_shared_a_projection_sees_it_worked_out_on_its_owners_assumptions` (xfail strict;
  the owner gave up one set before keeping this one, and the viewer has their own, so the fix
  keeps both of `row_of`'s filters: read as the server, the owner filter and the deleted filter
  are then what pick the row, and mutmut_5 above becomes killable).

Tried each change before the proof against the new tests and the assumption tests beside them,
on a copy of `src/` in the scratchpad (the unchanged copy passing first): the 26 killed, the 8
others survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:46893656582`: killed 26, survived 8 (the standing one and the 7 queued).

Doubts:

- `row_of`'s owner filter (mutmut_4) isn't the standing filter kind: in a viewer's session the
  view's user is the viewer and the filter's is the owner, so dropping it gave the viewer their
  own figures. Killed by a viewer with their own assumptions reading a projection whose owner
  keeps the shipped ones (a right answer today and after the bug's fix).
- `check` with `classes` left out refuses every class's return and volatility (14 errors), not
  one at `classes`; the tests pin that, as each class left out is refused at its figures. If
  the owner would rather a missing `classes` be refused once, "A group of figures.", the
  code changes to what mutmut_4 does, and that parametrized row with it.
- `test_projections_are_listed_by_name` pins the `/ui/api/projections` order (`visible`'s
  docstring, "by name"); the requirements name no order for the Projections list.

## Batch 12

Files: `web/server/tests/test_projection_edges.py`, beside the bitcoin model tests (direct
calls, coordinator's note 2, nothing stubbed):
`test_stock_to_flow_prices_a_year_by_its_supply_over_its_issuance` (2026, 2030 and 2040 at the
shipped fit: no halving, one, four with the supply at its cap);
`test_a_targets_path_is_a_straight_line_on_a_log_scale_reaching_it_in_its_year` (four years,
one year away, this year); `test_the_same_inputs_give_the_same_seed_in_every_process` (fixed
values, S6.9; keys in any order; another projection another seed; a Decimal and a date by their
text); `test_a_models_growth_into_each_year_starts_from_today_not_grown`;
`test_a_models_growth_followed_is_1_where_it_has_none`;
`test_a_class_draws_its_mean_and_volatility_never_below_minus_100_percent` (a million seeded
draws at 8% and 65%); `test_a_class_with_no_volatility_returns_its_mean_exactly_and_draws_nothing`.
Beside the tracking tests, the batch 9 follow-up's
`test_a_savings_targets_band_reaches_its_last_point_on_its_date` (xfail, strict; through the
API).

Counts (31): killed 27, standing 0, queued 4, bug 0, still left 0.

Queued:

- `moolakata.projections.bitcoin.x_compare__mutmut_83`: equivalent: `strict=True` only checks the lengths, and `median_path` gives every model one price a year for the years it is given; no output can differ.
- `moolakata.projections.bitcoin.x_compare__mutmut_86`: equivalent: the same, as mutmut_83.
- `moolakata.projections.bitcoin.x_compare__mutmut_87`: equivalent: the same, as mutmut_83.
- `moolakata.projections.engine.x_seed_of__mutmut_4`: equivalent: `int.from_bytes` reads big-endian by default since Python 3.11, and the server requires 3.14 (`requires-python`); dropping `"big"` changes nothing (or keep it as the explicit word and mark).

Also for the owner (coordinator's note 3), killed by a direct test of the rule:

- `moolakata.projections.engine.x_seed_of__mutmut_8`, `_11`: remove: `default=str` is never used through `prepare`, its only caller, which passes the projection's id, its inputs as `json.loads` read them and `str(base.value)`, all JSON already; it matters only to a direct caller with a Decimal or a date.
- `moolakata.projections.engine.x_growth_by_year__mutmut_1`: remove: index 0's 1 is never read: `_simulate` grows from year 1 (`range(1, plan.years)`), so `_returns`' and `_expected_return`'s year 0 are never used.
- `moolakata.projections.engine.x__followed__mutmut_7`: remove: the 1 filled in where a model has no growth is never read: `_returns` and `_expected_return` take the crypto assumption wherever `followed` is false (`np.where`).

Tried each change before the proof against the new tests and the two bitcoin model tests
through the API, on a copy of `src/` in the scratchpad (laid out as the repository, `docs` and
`web/ui` linked, the unchanged copy passing first): the 27 killed, the 4 queued survived. Copy
deleted.

Proof: `donclaudio777/MoolaKata:46900828222`: killed 27, survived 4 (the 4 queued).

Batch 9 follow-up: a bug. A savings target's fan has its last point on its date, a part year
after the one before (`prepare`: `years = target_index + 1`, the engine's last year counting
`last_part` of one), but `_on_baseline` places every point a whole 365.25 days apart, so after
the last whole year the band runs on the wrong line and on the date falls short of the last
point. Made active Oct 13, 2026 for Jul 1, 2027 (261 days), cash at 10% without spread, $1,000:
the last point is $1,071.46, yet on Jul 1 the band's median is $1,051.06 (0.715 of the way)
and on Jun 30 $1,050.87, where the line to the date gives $1,071.46 and $1,071.18. Test:
`test_a_savings_targets_band_reaches_its_last_point_on_its_date` (xfail strict, both days,
through the API so a fix that changes `_on_baseline`'s arguments still runs it; the band to a
cent). Retirement and education run whole years (`last_part` 1) and are right; a savings target
with `last_part` 1 (its date a whole number of years on) too. For the coordinator to file.

Doubts:

- `test_the_same_inputs_give_the_same_seed_in_every_process` pins two seeds as fixed numbers
  (what kills mutmut_13, `[:5]`): S6.9 asks reproducible figures, and only a fixed value tells
  a stable hash from a process's own. A change to how seeds are made (a new hash, more bytes)
  would then change this test, as it changes every projection's figures.
- `_lognormal`'s vol-0 test also pins that a fixed class draws nothing from the seed (with
  `vol < 0` it still draws, at a spread of 0, and its return is `exp(log(1.03)) - 1`, a hair off
  3%); the exact mean alone would kill it too, the draw check states why it matters.

## Batch 13

Files: `web/server/tests/test_projection_edges.py`, beside the `_lognormal` tests (direct
calls to `engine.run` and `_returns`, coordinator's note 2, nothing stubbed):
`test_a_class_held_at_nothing_changes_nothing` (a typed mix's 0% class, S6.4.2.2, listed
first: the fan is the one without it);
`test_the_bitcoin_following_a_model_grows_by_it_on_average_spread_by_the_crypto_volatility`
(a million runs at 65%: a doubling year 100% on average spread 130 points, a flat year 0 and
65); `test_a_models_path_is_followed_for_the_years_run_only` (a path a year longer than the
run, by its runs and its expected path);
`test_the_expected_path_grows_each_class_by_its_expected_return` (stocks before the crypto,
half the crypto bitcoin, the model's last price before the last year);
`test_following_a_model_throughout_draws_from_the_seed_as_the_assumption_does`.

Counts (31): killed 19, standing 0, queued 12, bug 0, still left 0.

Queued (all one reason: `assumptions.load` starts from `defaults()`, which has every class's
return and volatility, a saved set or an override only updates them and `check` refuses one
that isn't a figure; every class a projection weighs is one of `CLASS_KEYS` (`_mix` refuses
another in a typed mix, `asset_class` returns only them); so `.get(cls, <default>)` never
reads its default, and `plan.returns[cls]` / `plan.vols[cls]` would say so):

- `moolakata.projections.engine.x__returns__mutmut_8`: remove: the 0.0 a class's return defaults to is never read (above).
- `moolakata.projections.engine.x__returns__mutmut_10`: remove: the same, as mutmut_8.
- `moolakata.projections.engine.x__returns__mutmut_11`: remove: the same, as mutmut_8.
- `moolakata.projections.engine.x__returns__mutmut_13`: remove: the 0.0 a class's volatility defaults to is never read (above).
- `moolakata.projections.engine.x__returns__mutmut_15`: remove: the same, as mutmut_13.
- `moolakata.projections.engine.x__returns__mutmut_16`: remove: the same, as mutmut_13.
- `moolakata.projections.engine.x__expected_return__mutmut_10`: remove: the 0.0 the crypto's return defaults to is never read (above).
- `moolakata.projections.engine.x__expected_return__mutmut_12`: remove: the same, as mutmut_10.
- `moolakata.projections.engine.x__expected_return__mutmut_13`: remove: the same, as mutmut_10.
- `moolakata.projections.engine.x__expected_return__mutmut_39`: remove: the 0.0 a class's return defaults to is never read (above).
- `moolakata.projections.engine.x__expected_return__mutmut_41`: remove: the same, as mutmut_39.
- `moolakata.projections.engine.x__expected_return__mutmut_42`: remove: the same, as mutmut_39.

Also for the owner (coordinator's note 3), killed by a direct test of the rule:

- `moolakata.projections.engine.x__returns__mutmut_24`, `x__expected_return__mutmut_16`: shape: a model's path is always exactly `years` long (`prepare` and `scenario_paths` price `range(year, year + years)`), so `_followed`'s `[:years]` cut never cuts; only a direct caller with a longer path tells it apart.

Tried each change before the proof against the new tests and the engine tests beside them,
on a copy of `src/` in the scratchpad (laid out as the repository, `docs` and `web/ui`
linked, the unchanged copy passing first): the 19 killed, the 12 queued survived. Copy
deleted.

Proof: `donclaudio777/MoolaKata:46910048452`: killed 19, survived 12 (the 12 queued).

Doubts:

- `test_following_a_model_throughout_draws_from_the_seed_as_the_assumption_does` (what kills
  mutmut_52 and _53, `share <= 1` / `share < 2`, which draw the other coins' assumption with
  none to draw) pins how many seeded draws the crypto takes, as batch 12's `_lognormal` vol-0
  test does: no figure is wrong under either change, only drawn from other seeded numbers.
  It holds only for the bitcoin all of the crypto and the model priced every year: with
  `share < 1` or past a target's year the assumption is drawn as well, and the classes after
  the crypto draw other numbers than under the assumption. If the owner would rather not pin
  draws, both become `equivalent:` and the test goes.
- The 12 queued defaults are one choice: `plan.returns[cls]` / `plan.vols[cls]` in `_returns`
  and `_expected_return` (a missing class then a KeyError, never a 0% class), in line with the
  walk's "any field a projection reads is refused when missing, never defaulted".

## Batch 14

Files: `web/server/tests/test_projection_edges.py`. Beside the batch 13 engine tests (direct
calls to `engine.run` over sure cash through a new helper `_sure_cash`, coordinator's note 2,
nothing stubbed): `test_fees_come_off_after_each_years_growth_and_a_part_year_pays_its_part`;
`test_a_percentage_withdrawal_takes_that_share_of_each_years_balance` (10%: the existing 4%
rule test gives `percent: 4`, the default's own figure);
`test_a_fixed_withdrawal_rises_with_prices_less_other_income_from_the_year_it_starts` (two
incomes, one inflating from the first year, one not from the second);
`test_schools_costs_rise_by_their_inflation_from_today_until_school_ends`;
`test_a_run_pays_every_year_of_school_in_full_or_has_run_out` (to the cent, a cent short, the
second year short); `test_a_retirement_lasts_while_it_pays_each_years_spending_in_full` (50
cents left, a cent short, and the bug's case to the cent, xfail strict). Through the API:
`test_a_school_that_costs_nothing_is_funded_whole` parametrized (`_college` takes `held`):
$1,000 held saving to school (as before), $1 held saving stopped, nothing held saving to next
June, and the bug's case nothing held saving stopped (xfail strict); beside the income bug,
`test_a_withdrawal_missing_its_rule_or_its_percent_is_refused` (xfail strict, both cases).

Counts (41): killed 19, standing 0, queued 11, bug 11, still left 0.

Queued:

- `moolakata.projections.engine.x__simulate__mutmut_6`: equivalent: `dtype=float` restates the start's kind: `prepare` gives `float(base.value)`, and the plans made from it copy it; `np.full` of a float is float64 already.
- `moolakata.projections.engine.x__simulate__mutmut_9`: equivalent: the same, as mutmut_6.
- `moolakata.projections.engine.x__simulate__mutmut_93`: remove: the 4 years of school a `costs` withdrawal defaults to is never read: `prepare` always gives its `years` (`school["years"]`), and a save refuses a rule other than `fourPercent`, `fixed` or `percent`; `plan.withdrawal["years"]` would say so.
- `moolakata.projections.engine.x__simulate__mutmut_95`: remove: the same, as mutmut_93.
- `moolakata.projections.engine.x__simulate__mutmut_98`: remove: the same, as mutmut_93.
- `moolakata.projections.engine.x__simulate__mutmut_112`: mark: `>= -0.005` is a tolerance for float noise around a cost paid to the cent; `>` differs only at exactly the float -0.005 (itself a hair over half a cent short, so a cents rounding would call it short), where no rule says which; mark it.
- `moolakata.projections.engine.x__simulate__mutmut_154`: remove: a fixed withdrawal's `amount` default of 0 is never read: a save refuses a fixed withdrawal with its amount missing or blank (`_check_inputs`), and R3.11 says a blank is never 0 (note 7); `plan.withdrawal["amount"]` would say so.
- `moolakata.projections.engine.x__simulate__mutmut_156`: remove: the same, as mutmut_154.
- `moolakata.projections.engine.x__simulate__mutmut_159`: remove: the same, as mutmut_154.
- `moolakata.projections.engine.x__simulate__mutmut_166`: equivalent: `sum`'s start 0.0 or 0 gives the same figures (an int 0 plus a float is the float; with no income, `need - 0` is `need`).
- `moolakata.projections.engine.x__simulate__mutmut_181`: equivalent: `alive = bal > 0` in place of `&=`: once a run's balance is spent it stays 0 (nothing is saved after retirement, `contribute_years` ends before `withdraw_from`, and 0 grows to 0), so the last year's balance above 0 says every year's was; a run with nothing from the start has 0 throughout.

Bugs (four, eleven survivors; the coordinator files them):

1. A school that costs nothing, with nothing held and saving stopped (an until age passed),
   has a chance of 0 beside 100% funded: `alive` starts false for a plan with no start and no
   contributing year, and a cost of 0 never sets it. The existing test's own rule (S6.2.2)
   says every run pays every year. Test: `test_a_school_that_costs_nothing_is_funded_whole[nothing-held-saving-stopped]`
   (xfail strict). The start value of `alive` is read only here (a retirement with nothing has
   0 throughout and `bal > 0` refuses it in its first withdrawal year), so the fix may be
   `alive = np.ones(...)`; then mutmut_110 is an equivalent (as mutmut_181). The proof shows
   these four killed: the change is the fix's own answer, so the strict xfail passes under it.
   - `moolakata.projections.engine.x__simulate__mutmut_16`: bug: always alive gives the right chance, 1, where the code gives 0 (above).
   - `moolakata.projections.engine.x__simulate__mutmut_21`: bug: the same, as mutmut_16 (`start >= 0`).
   - `moolakata.projections.engine.x__simulate__mutmut_29`: bug: the same, as mutmut_16 (`contribute_years >= 0`).
   - `moolakata.projections.engine.x__simulate__mutmut_110`: bug: the same, as mutmut_16 (`alive =` the last year's check, true with nothing to pay).
2. A retirement that pays its last year's spending to the cent, leaving exactly $0, counts as
   running out (`alive &= bal > 0`), where an education goal's last year paid to the cent
   counts as paid (`bal >= -0.005`). Test: `test_a_retirement_lasts_while_it_pays_each_years_spending_in_full[to-the-cent]`
   (xfail strict: $3,000 at 0%, $1,000 a year for three years). The proof shows it killed, as above.
   - `moolakata.projections.engine.x__simulate__mutmut_183`: bug: `bal >= 0` gives the right answer, lasted (above).
3. A withdrawal saved without its rule (`{"amount": 70000}`: `_check_inputs` checks the rule
   only when given) is read as the 4% rule, its amount unread, against R3.11 and the walk's
   "never defaulted". Test: `test_a_withdrawal_missing_its_rule_or_its_percent_is_refused[rule]`
   (xfail strict, refused at `inputs.withdrawal.method`). Once refused, the default is a `remove:`.
   No withdrawal at all stays the 4% rule (`_shape`, `prepare`).
   - `moolakata.projections.engine.x__simulate__mutmut_78`: bug: a missing rule read as the 4% rule (here None: a fixed $0).
   - `moolakata.projections.engine.x__simulate__mutmut_80`: bug: the same, as mutmut_78.
   - `moolakata.projections.engine.x__simulate__mutmut_83`: bug: the same, read as another rule.
   - `moolakata.projections.engine.x__simulate__mutmut_84`: bug: the same, as mutmut_83.
   - `moolakata.projections.engine.x__simulate__mutmut_85`: bug: the same, as mutmut_83.
4. A percentage withdrawal saved without its percent is read as 4% (`_num(..., required=True)`
   refuses a blank but not a missing one, as batch 5's incomes). Test:
   `test_a_withdrawal_missing_its_rule_or_its_percent_is_refused[percent]` (xfail strict).
   The fix is `asked=True` (or a missing one refused) in `ui/projections.py`; then the default is a `remove:`.
   - `moolakata.projections.engine.x__simulate__mutmut_135`: bug: a missing percent read as 4% (here 5%).

Tried each change before the proof against the new tests and the 4% rule test, on a copy of
`src/` in the scratchpad (laid out as the repository, `docs` and `web/ui` linked, the
unchanged copy passing first): the 19 killed and the 5 bugs above killed, the 11 queued and
the 6 bugs of 3 and 4 survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:46922879402`: killed 24, survived 17. The killed are the 19
killed and the 5 bugs of 1 and 2 (the change gives the right answer, so the strict xfail
passes); the survived are the 11 queued and the 6 bugs of 3 and 4. (The helper first gave up
on "the run didn't appear": the run was only queued late. It was read with `--run`.)

Doubts:

- Bugs 1 and 2 are a judgement on what "the chance the money lasts" means at its edge: I took
  it as every year's need paid in full (so nothing to pay is paid, and $0 left after the last
  year has lasted), as the education branch does with `>= -0.005`. If the owner holds that a
  plan holding nothing has no chance, and that $0 left has run out, the two xfail cases flip
  into ordinary tests and the 5 changes are killed as they are now, by the opposite assertion.
  Retirement's degenerate case then reads the same way: nothing held, the 4% rule's 4% of
  nothing.
- Bug 3: `_check_inputs` lets a withdrawal without a rule through on purpose (`w is not
  None`), and no withdrawal at all is the 4% rule (`_shape`'s comment). If a group without its
  rule is meant to be the 4% rule too, the test turns into one that pins it, killing the 5
  changes, and `amount` or `percent` beside it is kept unread (against KEYS' "no input kept
  unread").
- `_sure_cash` passes `return` through `**{"return": ...}` (a keyword). It reads oddly but
  keeps one helper for every engine test here.

## Batch 15

Files: `web/server/tests/test_projection_edges.py`: `test_a_runs_real_figures_are_its_nominal_ones_in_todays_dollars`
(new: `engine.run`'s whole result on a plan growing as fast as prices rise, 3 runs),
`test_a_year_outside_the_tables_takes_the_nearest_shipped` (new: `_year` direct, a year before
the tables the earliest), `test_a_figure_a_past_year_doesnt_ship_is_the_earliest_years_that_has_it`
(new: 2020's figures take 2025's college cost and silver per share, not 2026's),
`test_a_federal_due_date_is_a_month_and_a_day` gains `[inf, 15]`, `[True, 15]` and `415`,
`test_a_roth_phase_out_is_two_amounts_the_end_above_the_start` asserts its message whole (the
admin reads it at the field), `test_a_correction_is_of_its_figures_kind` asserts an amount of 0 is
taken; `web/server/tests/test_projections.py`: `test_tax_tables_ship_and_can_be_corrected` reads
2025's table after a 2026 correction (not corrected, 7000) and the shipped value back after the
correction is deleted; `web/server/src/moolakata/projections/taxtables.py`: `_roth` marked
`# pragma: no mutate start`/`end` with its reason (import-time).

Counts (39): killed 18, standing 12, queued 9, bug 0, still left 0.

Standing (import-time, marked; its result tested by `test_every_year_ships_its_roth_phase_outs`):

- `moolakata.projections.taxtables.x__roth__mutmut_1` to `_12`: `_roth` runs only while
  `SHIPPED` is built at import; mutmut 3.8.0's own mutation of the marked file makes no `_roth`
  change (141 changes, was 153), checked locally.

Queued:

- `moolakata.projections.engine.x_run__mutmut_25`: equivalent: the expected path is one row; `repeat(2)` doubles it and only `exp_path[0]` is read.
- `moolakata.projections.engine.x_run__mutmut_26`: equivalent: `repeat(1, axis=1)` repeats each year once, as along axis 0.
- `moolakata.projections.engine.x_scenario_paths__mutmut_14`: equivalent: `strict=True` only checks lengths, and a model's cases are always three: `check` refuses a correction of `btcArk2030` or `btcSaylor2045` that isn't (as `bitcoin.compare`'s, batch 12).
- `moolakata.projections.engine.x_scenario_paths__mutmut_17`: equivalent: the same, as mutmut_14.
- `moolakata.projections.engine.x_scenario_paths__mutmut_24`: equivalent: the same, as mutmut_14.
- `moolakata.projections.taxtables.x__year__mutmut_9`: equivalent: a year equal to the latest shipped is in `SHIPPED`, so `>=` and `>` part the rest alike.
- `moolakata.projections.taxtables.x__year__mutmut_10`: equivalent: the shipped years run unbroken (2016 to 2026), so a year not shipped is above 2017 exactly when above 2026.
- `moolakata.projections.taxtables.x__year__mutmut_11`: equivalent: the same, above 2025.
- `moolakata.projections.taxtables.x__month_day__mutmut_21`: equivalent: 2001 and 2002 are both common years, so the same month-days are dates in each.

Also for the owner (coordinator's note 3), killed by the direct test of `engine.run`:

- `moolakata.projections.engine.x_run__mutmut_51`, `_62`, `_63`: remove: `Result.final` is read by
  no server code (`compute` reads `at`, `percentiles`, `real`, `expected`, `lasted`); drop the
  field, or keep it as `at[:, -1]`'s name.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first): the 18 killed, the 9 queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:46932469277`: killed 18, survived 9 (the 9 queued). It ran the 27
unmarked names only (a names file without `_roth`'s): the 12 marked changes no longer exist, and
the helper fails on a name with no outcome.

Doubts:

- The proof ran a trimmed names file, not `batch-15.names` (above); `_roth`'s 12 were checked by
  mutmut 3.8.0's own `mutate_file_contents` on the marked file, which makes none of them.
- `figures` taking the earliest year's value for a figure a past year doesn't ship (2020's college
  cost is 2025's) follows its docstring; say if the latest's was meant, then it's a bug, not a test.
- `TaxFigure` is a household table with no access view, so `figures`' `deleted == false()` is the
  only thing keeping a deleted correction out: killed through the API, not the standing filter kind.
- The helper said "the run didn't appear" though the dispatch had worked; the run was listed some
  minutes later and I waited on it with `--run`.

## Batch 16

Files: `web/server/tests/test_projection_edges.py`: `test_a_savings_target_names_every_account_it_shares`
parametrized over two accounts ("A and B") and three; `test_a_projection_not_there_is_not_found_and_only_its_owner_turns_it_off`
asserts each refusal's words, and that one there but not shared with the caller is not found
too; new: `test_a_projection_not_shared_is_not_found_whatever_the_session_shows` (`_get` direct,
in an unscoped session), `test_a_projections_row_says_what_its_page_says_and_who_has_it` (the
owner's list row against its page: label, headline, status, owner's name, shared with 2; a
reader shared it at Read: 0), `test_a_projection_of_an_owner_made_inactive_stays_shared` and
the bug's `test_a_projection_of_an_owner_made_inactive_is_still_named_as_theirs` (xfail,
strict; helper `_owner_made_inactive`). Nothing stubbed.

Counts (27): killed 23, standing 0, queued 3, bug 1, still left 0.

Killed by the standing access-check kind (brief: counted killed): `moolakata.ui.projections.x__get__mutmut_14`
(`perms is not None or True`): the scoped session hides a projection not shared, so only an
unscoped session shows `_get`'s own check refusing it.

Queued:

- `moolakata.ui.projections.x_row__mutmut_11`: remove: `if p.active` restates `projections.tracking`'s own first line (`if not p.active ...: return None`); `track = projections.tracking(s, p, c_id)` would say so.
- `moolakata.ui.projections.x_row__mutmut_14`: equivalent: a row reads only the tracking's `status`, which is worked out over the owner's accounts whoever the viewer is; the viewer shapes only the points and the band (S6.1), which a row doesn't send.
- `moolakata.ui.projections.x_row__mutmut_62`: remove: `projections.headline` never reads its `p` parameter; drop it (`headline(result)`).

Bug (one survivor):

- `moolakata.ui.projections.x_row__mutmut_52`: bug: a projection whose owner is made inactive is listed and read by one it is shared with with `ownerName` "" (the scoped `s.get(User, p.ownerId)` is None: the household no longer reads an inactive user), against S10.1.7 ("named as theirs and marked *inactive*"), which accounts keep (`ownerName`, `ownerActive`, `test_an_account_of_an_owner_made_inactive_is_still_named_as_theirs`). Test: `test_a_projection_of_an_owner_made_inactive_is_still_named_as_theirs` (xfail strict). The fix reads the owner as accounts do (and likely sends `ownerActive` too, the owner's call); then `if owner else ""` is a `remove:`.

Also for the owner (coordinator's note 3): `moolakata.ui.projections.x_row__mutmut_51`
(`owner or True`) is killed by `test_a_projection_of_an_owner_made_inactive_stays_shared` (the
reader's list a 500 with it), only while the bug stands; once the owner is always read, it is
`remove:` with mutmut_52.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first): the 23 killed, the 4 others survived. Copy
deleted.

Proof: `donclaudio777/MoolaKata:46941083833`: killed 23, survived 4 (the 3 queued and the bug's).

Doubts:

- The bug goes past this batch's function: any other screen that names a projection's owner
  by a scoped `s.get(User, ...)` would show the same "" for an owner made inactive; I didn't
  look further (the Dashboard's Plans card reads rows of its own).
- `x_row__mutmut_51` is counted killed, but only because an inactive owner's `s.get` is None
  today; the bug's fix makes it unreachable again (`remove:` beside mutmut_52).
- The proof took about 55 minutes from the push (12:30 PM to 1:25 PM), not the minutes note 8
  expected.

## Batch 17

Files: `web/server/tests/test_projection_edges.py`: new
`test_a_projections_name_goal_and_backing_are_refused_at_their_field_saying_what_to_give`
(each of `_check`'s own refusals whole: field, code and words; a blank and an 81-character
name, a goal, a kind, a typed amount, a mix, a portfolio id that isn't text and one not there,
no accounts), `test_a_projections_name_is_up_to_80_characters`,
`test_a_person_a_retirement_names_stays_though_its_owner_no_longer_sees_them` (John adds Jim,
Jane names him, John makes him private, Jane renames it: R3.14's `kept_people`);
`test_a_savings_target_is_an_amount_by_a_date_given` gains a case (a target date that isn't
one beside an end at a person's age: refused at the date, never a 500) and names its people
through `_named`. Nothing stubbed.

Counts (56): killed 44, standing 0, queued 12, bug 0, still left 0.

Queued:

- `moolakata.ui.projections.x__check__mutmut_117`: equivalent: the `Problem` raised for a portfolio id that isn't text is caught on the spot by `except Problem`, which adds `portfolio-unknown`; its status, code and words are never read (a plain `if not isinstance(...)` beside the `try` would say so).
- `moolakata.ui.projections.x__check__mutmut_118`: equivalent: the same, as mutmut_117.
- `moolakata.ui.projections.x__check__mutmut_119`: equivalent: the same, as mutmut_117.
- `moolakata.ui.projections.x__check__mutmut_123`: equivalent: the same, as mutmut_117.
- `moolakata.ui.projections.x__check__mutmut_124`: equivalent: the same, as mutmut_117.
- `moolakata.ui.projections.x__check__mutmut_125`: equivalent: the same, as mutmut_117.
- `moolakata.ui.projections.x__check__mutmut_126`: equivalent: the same, as mutmut_117.
- `moolakata.ui.projections.x__check__mutmut_127`: equivalent: the same, as mutmut_117.
- `moolakata.ui.projections.x__check__mutmut_128`: equivalent: the same, as mutmut_117.
- `moolakata.ui.projections.x__check__mutmut_216`: equivalent: `errors = _check_people(...)` in place of `+=`: it runs only when `not errors`, so the list is empty and both give the people's errors alone.
- `moolakata.ui.projections.x__check__mutmut_231`: equivalent: the same, for `_check_school_until`.
- `moolakata.ui.projections.x__check__mutmut_242`: equivalent: the same, for `_check_saving_until`.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first): the 44 killed, the 12 queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:46954313475`: killed 44, survived 12 (the 12 queued).

Doubts:

- The three `=`/`+=` equivalents (216, 231, 242) go with one choice: write the last three
  steps as `+=` with the guard, or as `elif`s returning early; either way nothing can differ.
- `test_a_person_a_retirement_names_stays_though_its_owner_no_longer_sees_them` reaches
  `kept_people` by the only way I found for an owner to lose sight of a person they named:
  whoever added the person makes them private (S10.10.2). Say if that path is meant to be
  closed; then `kept_people` matters only to a writer, whom `_check` doesn't read (it checks as
  the owner), and it would be a `remove:`.
- The proof took about 50 minutes from the push (1:38 PM to 2:31 PM).

## Batch 18

Files: `web/server/tests/test_projection_edges.py`: `test_each_refusal_says_why_at_its_field`
gains five rows (a contribution that isn't a group and a person that isn't one: "A group of
figures."; a person not there: "Choose who this is."; an end of saving at an age or on a date
after Jane's retirement: "Before retirement."); `test_a_savings_target_saves_until_a_household_persons_age`
takes an age reached in the target date's own year; `test_an_education_goal_is_for_a_person_never_a_user`
refuses a beneficiary id given in a list, though it names her, with its words; new:
`test_a_person_its_owner_doesnt_see_is_refused_at_who_it_is` (Jane's private person named by
John), `test_no_withdrawal_given_is_the_4_percent_rule_and_taken`,
`test_a_typed_mix_is_shares_of_the_whole_so_any_share_held_is_all_of_it` (shares 1 and 0.5),
`test_a_figures_path_reads_a_groups_key_and_a_lists_place_never_past_its_end` (`_num` direct),
`test_an_education_plans_saving_stops_before_its_own_school_start` (start age 20: 19 taken, 20
refused; 2027-08-31 taken, 2027-09-01 refused). Nothing stubbed.

Counts (35): killed 35, standing 0, queued 0, bug 0, still left 0.

Also for the owner (coordinator's note 3), killed by the direct test of `_num`:

- `moolakata.ui.projections.x__num__mutmut_9`, `_11`: shape: no caller passes a path with a
  digit part into a group, a word into a list, or a place past a list's end (each path is built
  over the list itself, `_shape` having made every item a group), so through the API neither can
  differ; the direct test states `_num`'s own rule.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first, the copy confirmed as the one imported): all 35
killed. Copy deleted.

Proof: `donclaudio777/MoolaKata:46966508879`: killed 35.

Doubts:

- Found while probing `_num`, not a survivor of this batch: a retirement whose `people` is a
  group, not a list (`"people": {"a": 1}`), is a server error (`KeyError: 0` at
  `listed[i].get(...)` in `_check_inputs`, `ui/projections.py` line 510), never refused at
  `inputs.people` with "One person, or a couple." (S13.8.3, R3.11). No test written (not this
  batch's bug kind); likely an issue to file.
- An age reached in a savings target's date's own year is taken (`>` by year), as the code is;
  the test pins it. Say if "before the date" was meant strictly; then it is a bug.
- The proof took about 65 minutes from the push (2:43 PM to 3:48 PM).

## Batch 19

Files: `web/server/tests/test_projection_edges.py`: new
`test_each_override_past_its_bounds_is_refused_at_its_field_saying_its_bounds` (one overrides
group, the whole error list: field, code and words for an inflation of 20.5, a key not
overridden, a class MoolaKata has none of followed by two classes still checked, a return of
−50.5 and of 100.5, a volatility of 200.5, a figure a class has none of) and
`test_each_override_on_its_bounds_is_taken` (inflation 0 and 20, return −50 and 100, volatility
0 and 200). Nothing stubbed.

Counts (28): killed 28, standing 0, queued 0, bug 0, still left 0.

Tried each change before the proof against the new tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first, the copy confirmed as the one imported): all 28
killed. Copy deleted.

Proof: `donclaudio777/MoolaKata:46979443414`: killed 28.

Doubts:

- None on the outcomes. The proof took about 63 minutes from the push (3:54 PM to 4:57 PM).

## Batch 20

Files: `web/server/tests/test_projection_edges.py`: `test_each_refusal_says_why_at_its_field`
gains four rows (an end of saving that isn't a group, `["age"]`: "An age or a date."; an age
of −1 and of 121: "Between 0 and 120."; a person past the people: "One of the people.");
`test_an_until_date_is_a_date_in_the_future` is a table asserting each refusal whole (field,
code, words: "A date.", "A date in the future.", "A date within 100 years." for 2127 and
2200); `test_a_savings_target_is_an_amount_by_a_date_given` gains two rows (an end of saving
on a date beside a target date missing, and one that is a number: refused at `inputs.date`
alone); new `test_an_until_date_100_years_on_is_taken` (a savings target to 2126-12-31 saving
until 2126-01-01) and `test_an_until_age_of_0_is_taken` (a retirement). Nothing stubbed.

Counts (22): killed 22, standing 0, queued 0, bug 0, still left 0.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first, the copy confirmed as the one imported): all 22
killed. Copy deleted.

Proof: `donclaudio777/MoolaKata:46991712398`: killed 22.

Doubts:

- None on the outcomes; the proof took about 57 minutes from the push (5:07 PM to 6:04 PM). mutmut_11 (`or True` on the group test) and mutmut_169 (`or` in place
  of `and` for the savings goal) were server errors under the change (a `TypeError` indexing a
  list; a `KeyError`/`TypeError` parsing a target date missing or a number); the rows pin the
  refusal the code gives.

## Batch 21

Files: `web/server/tests/test_projection_edges.py`: `test_each_refusal_says_why_at_its_field`
gains 30 rows, each figure just past a bound of its own (contribution amount 10,000,001, growth
−21 and 51, horizon age 121, fees 6, runs 5,001, retirement age 91 and 90.5, 30.5 "A whole
number of years.", a couple's second retirement age missing, a person with a birth year, a
person id that isn't text, the same person twice, an income's person blank, from age 121, of
1,000,001 a month, inflating "no", labelled 5, a fixed withdrawal blank and of 10,000,001, a
percent of 101, a bitcoin model unknown, a monthly saving of 1,000,001, a target date in 2127,
school from 41, for 13 years, at 1,000,001, a first year of 2024 and 2127), each asserting
field, code and words; the table now picks the goal by the keys a row gives (`SCHOOL` for an
education goal; `date` or `monthly` a savings target, on `SAVING`). New:
`test_each_figure_on_its_bounds_is_taken` (retirement at 30 run to 60, 100 runs, ten incomes
from age 0 of nothing, a 0% withdrawal; a target of 0; school from age 3 for a year,
private; a typed cost of 0), `test_people_that_arent_a_list_are_refused_at_people_never_a_server_error`
(people "Jo"), and the bug test below. Nothing stubbed.

Counts (149): killed 147, standing 0, queued 2, bug 0, still left 0.

Queued:

- `moolakata.ui.projections.x__check_inputs__mutmut_232`: equivalent: `30 < age` for `30 <= age`
  in the whole-years check differs only at an age of exactly 30, which is whole, so never refused there either way.
- `moolakata.ui.projections.x__check_inputs__mutmut_233`: equivalent: `age < 90` for `age <= 90`,
  the same at exactly 90.

Also for the owner, found through mutmut_224 (killed by the people-"Jo" test):

- bug (#710): people that aren't a list are refused at `inputs.people` ("One person, or a couple.")
  but also at `people.0.retireAge` and `people.1.retireAge` for text ("Jo", one per
  character), and a group (`{"a": 1}`) is a server error (`KeyError: 0` at `listed[i]` in
  `_check_inputs`, batch 18's doubt). Test:
  `test_people_that_arent_a_list_are_refused_whole_at_people` (xfail strict, text and group).
  Its fix also makes `isinstance(listed[i], dict)` (line 510) a guard restating `_shape`'s
  (remove:), once the people are known to be a list before they are read.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first, the copy confirmed as the one imported): 147
killed, 232 and 233 survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47004590574`: killed 147, survived 2 (the 2 queued).

Doubts:

- The bug test isn't a batch survivor's outcome, so it is outside the counts; it needs an issue.
- The proof took about 85 minutes from the push (6:35 PM to 8:00 PM); the two mutate jobs ran
  most of it.

## Batch 22

Files: `web/server/tests/test_projection_edges.py`. New tests:
`test_a_projection_made_is_logged_as_its_makers_about_it_for_them` (its activity row: kind,
actor, subject kind and id, owner, detail), `test_a_change_keeps_an_active_plans_baseline_unless_it_asks`
(an active plan's inputs changed five minutes on keep its `baselineAt`, and the change logs
`fields: ["inputs"]` only), `test_a_writer_choosing_without_a_kind_is_refused_though_its_accounts_are_theirs`,
`test_only_accounts_it_was_built_on_stay_for_a_writer_who_moves_it_onto_accounts` and
`test_its_owners_save_is_built_on_what_they_chose_never_an_account_kept_unseen` (what it is
stored as built on, read from its row), with the helpers `_writer_of_jointly_built`,
`_stored_built_on` and `_logged`. Nothing stubbed. Also batch 21's bug test now cites its
issue in its reason (GH #710), and its bug line above says #710.

Counts (20): killed 14, standing 0, queued 6, bug 0, still left 0.

Queued:

- `moolakata.ui.projections.x__projection_current__mutmut_10`: remove: the `or "null"` for
  `builtOn` is never read: a projection's `builtOn` is always the stored text of a group (the
  column's default "{}"; every save stores the group the model requires), never empty.
- `moolakata.ui.projections.x__projection_current__mutmut_11`: remove: the same, as mutmut_10.
- `moolakata.ui.projections.x__projection_current__mutmut_16`: remove: the same for `inputs`'s `or "{}"`.
- `moolakata.ui.projections.x__unseen__mutmut_4`: remove: the same for `builtOn`'s `or "{}"` in `_unseen`.
- `moolakata.ui.projections.x__unseen__mutmut_30`: remove: the `[]` default for the old `ids`
  is never read: one built on accounts is saved only with a non-empty id list (`_check`), as
  batch 1's `_accounts` mutmut_29.
- `moolakata.ui.projections.x__unseen__mutmut_32`: remove: the same default, as mutmut_30.

Also for the owner (note 3), from mutmut_7 (killed):

- shape: a typed or portfolio spec is saved with keys not its kind's (`_check` reads only
  its own); mutmut_7 differs only when an old typed spec carries a stray `ids`, which the test
  sets up. Refusing keys not the kind's would make mutmut_7 equivalent and the test's setup impossible.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first, the copy confirmed as the one imported): 14
killed, the 6 queued survived. Copy deleted.

Proof: `MojoKata/MoolaKata:47026410984`: killed 14, survived 6 (the 6 queued). The first
proof, `donclaudio777/MoolaKata:47017590922`, sat queued over an hour behind the rest round
and was cancelled at the coordinator's word; the branch was pushed to MojoKata/MoolaKata as
`h1-29-lane-1` and proved there.

Doubts:

- mutmut_6 (dropping `built.get("kind") != "accounts"` from the guard, in effect) was killed
  by the kind-less writer test, as mutmut_5 was; its own clause, `not isinstance(built, dict)`,
  restates the model (`builtOn` is `Loose`, always a group) and could go (remove:), though no
  survivor of this batch is that clause alone.
- The proof took about 53 minutes on MojoKata (9:16 PM to 10:09 PM).

## Batch 23

Files: `web/server/tests/test_projection_edges.py`. New tests:
`test_a_rebaseline_keeps_the_fan_as_saved_and_is_logged_as_its_changers` (an active plan saved
with new inputs and `rebaseline`: tracking's baseline is the saved fan, `baselineAt` the save's
instant, and its activity row whole: kind, actor, subject kind and id, owner,
`{"fields": ["inputs", "baseline"]}`), `test_a_projection_keeps_its_goal_refused_at_its_goal_saying_so`
(field, code and words), `test_a_writer_chooses_only_among_the_accounts_shared_with_them`
(naming only an account they aren't shared is refused, "Choose accounts."; naming one beside
an account shared with them saves theirs and keeps the unshared one),
`test_its_owner_sending_a_portfolio_without_its_id_is_refused`,
`test_one_built_on_a_portfolio_since_deleted_is_refused_till_another_is_chosen` (saved as made,
refused "Choose a portfolio."; moved onto a typed amount, built on it), with the helper
`_on_my_portfolio`, and the bug test below. Nothing stubbed. The kept-people changes (25-32,
97) are killed by `test_a_person_a_retirement_names_stays_though_its_owner_no_longer_sees_them`,
added earlier in this relay; 121 by batch 22's baseline test.

Counts (46): killed 43, standing 0, queued 3, bug 0, still left 0.

Queued:

- `moolakata.ui.projections.x__projection_update__mutmut_19`: remove: the `or "{}"` for
  `inputs` is never read: a projection's inputs are always the stored text of a group, as
  batch 22's `_projection_current` mutmut_16.
- `moolakata.ui.projections.x__projection_update__mutmut_99`: remove: `_projection_current`
  never reads its `ctx` (a parameter never read).
- `moolakata.ui.projections.x__projection_update__mutmut_127`: equivalent: `compute`'s viewer
  reaches only `base_of`, whose values are worked out over the owner's accounts whoever views;
  a viewer other than the owner changes only what of the base is shown (`whole`, the label),
  never the fan a re-baseline keeps.

Also for the owner, found through mutmut_50/58/59 (killed):

- bug: a projection built on a portfolio its owner no longer reads (deleted, or no longer
  shared with them) is a 404 to its owner, and so is their whole projections list
  (`GET /ui/api/projections`), though docs/schema.md says what it is built on "waits for its
  owner to choose again". A save of it as made is still refused at `builtOn` ("Choose a
  portfolio.", pinned). Test: `test_its_owner_reads_one_built_on_a_portfolio_they_no_longer_read`
  (xfail strict, deleted and unshared). Needs an issue.

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first, the copy confirmed as the one imported): 43
killed, the 3 queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47034748424`: killed 43, survived 3 (the 3 queued).

Doubts:

- The writer test names an account they aren't shared (sent in a crafted save: they are never
  sent its id); that's the only data telling mutmut_76/77 apart, since the writer's scoped
  session hides that account from `_check` either way.
- An owner whose own accounts-built projection names an account since taken back from them
  reads it (built on "no accounts", start 0), and saving it unchanged is refused "Choose
  accounts." S6.1's "those that aren't [shared] stay as they are" may be read as covering an
  owner too; not pinned here (no survivor needs it).
- The proof took about 46 minutes (10:22 PM to 11:08 PM).

## Batch 24

Files: `web/server/tests/test_projection_edges.py`: new `test_a_writer_never_deletes_a_projection`
(a writer's delete refused 403 at no field, "owner-only", its words; it stays) and
`test_a_projection_deleted_is_marked_and_logged_as_its_owners` (`deletedById` read from its row;
its activity whole, created then deleted); batch 23's bug test now cites its issue (GH #740).
`web/server/tests/test_projections.py`: `test_assumptions_are_each_users_and_checked` pins the
view's `(id, version)` as `(None, 0)` while the shipped figures stand, before and after, and a
change once deleted is 404; `test_ones_own_assumptions_are_made_once_and_only_by_them` asserts
the 409's and the 404's field, code and words; new
`test_anothers_assumptions_are_not_found_whatever_the_session_shows` (`_assumptions_editable`
direct, in an unscoped session: another user's and one's own deleted are 404 "not-found", "Not
found"), `test_assumptions_refused_are_refused_whole_in_their_first_figures_words`
(`_assumptions_check` direct: the Problem's status, code and words, and every field's error) and
`test_ones_assumptions_made_and_changed_are_logged_as_theirs` (both activity rows: kind, actor,
no subject, owner). Nothing stubbed.

Counts (39): killed 36, standing 0, queued 3, bug 0, still left 0.

Killed by the standing access-check kind (brief: counted killed):
`moolakata.ui.projections.x__assumptions_editable__mutmut_6` (`row.deleted and row.ownerId != ...`):
the scoped session hides another user's figures, so only an unscoped session shows the
function's own check refusing them.

Queued:

- `moolakata.ui.projections.x__assumptions_create__mutmut_23`: equivalent: `sort_keys` changes
  only the stored text's key order; every reader parses it (`assumptions.load` lays it over the
  shipped figures in their own order; `current` gives a group to merge), so no answer differs.
- `moolakata.ui.projections.x__assumptions_create__mutmut_25`: equivalent: the same, as mutmut_23.
- `moolakata.ui.projections.x__assumptions_create__mutmut_26`: equivalent: the same, as mutmut_23.

Also for the owner (note 3), killed by the direct test of `_assumptions_check` (mutmut_13, 14,
21, 22): a save keeps only a refusal's field errors (`save._Outcome.attempt` reads `p.errors`
when there are any), so the Problem's own code and words never reach an answer; the direct test
pins them as the refusal's summary.

Tried each change before the proof against the new and changed tests, on a copy of `src/` in
the scratchpad (the unchanged copy passing first, the copy confirmed as the one imported): 36
killed, the 3 queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47041377928`: killed 36, survived 3 (the 3 queued).

Doubts:

- The view's `version` of 0 while no figures of one's own exist is pinned as an answer the API
  gives (the model's own default); no client reads it to tell anything apart, since the id is
  None then and a save makes the record. If the owner sees it as unread, mutmut_24 would be
  `equivalent:` instead.
- The assumptions activity test finds its rows by a kind starting "profile." (they name no
  subject), so a renamed kind outside that prefix shows as a missing row rather than a wrong one.
- The proof took about 51 minutes (11:16 PM to 12:07 AM).

## Batch 25

Files: `web/server/tests/test_projections.py`: new
`test_a_correction_is_of_a_figure_its_year_ships_and_never_its_shipped_value` (both refusals
whole: field, code, words) and `test_a_years_tax_table_rows_are_its_shipped_figures_and_its_own_corrections`
(every 2026 row's `shipped` is that year's shipped figure; the iraLimit row whole, `figureId`
none and `version` 0 while it stands as shipped; a 2025 correction shows in 2025's row, value,
shipped, corrected and its record, and in none of 2026's; deleted, 2025's row is as shipped
again with no record), with the helper `_row`. Nothing stubbed. The five activity changes of
`_assumptions_update` (10, 11, 15, 16, 17) are killed by batch 24's
`test_ones_assumptions_made_and_changed_are_logged_as_theirs`.

Counts (30): killed 25, standing 0, queued 5, bug 0, still left 0.

Queued:

- `moolakata.ui.projections.x__assumptions_update__mutmut_4`: equivalent: `sort_keys` changes
  only the stored text's key order; every reader parses it, as batch 24's `_assumptions_create` mutmut_23.
- `moolakata.ui.projections.x__assumptions_update__mutmut_6`: equivalent: the same, as mutmut_4.
- `moolakata.ui.projections.x__assumptions_update__mutmut_7`: equivalent: the same, as mutmut_4.
- `moolakata.ui.projections.x__tables__mutmut_13`: remove: the `{}` default of
  `SHIPPED.get(year, {})` is never read: `_tables` is given only a shipped year (the GET falls
  back to the latest; a correction's read uses its year, saved only when shipped, `_figure_check`).
- `moolakata.ui.projections.x__tables__mutmut_15`: remove: the same, as mutmut_13.

Tried each change before the proof against the new tests, batch 24's activity test and the
two older tax and assumptions tests, on a copy of `src/` in the scratchpad (the unchanged copy
passing first, the copy confirmed as the one imported): 25 killed, the 5 queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47048372078`: killed 25, survived 5 (the 5 queued).

Doubts:

- `version` 0 on a row with no correction is pinned as an answer the API gives (the model's
  default), as batch 24 pinned the assumptions view's; the client sends a create, not a change,
  while `figureId` is none, so if the owner sees it as unread, mutmut_60 is `equivalent:` instead.
- Should a later release drop a year that has a stored correction, its read (`_tables` of that
  year) would list the nearest year's figures (`of_year`, `figures` fall back) beside a `shipped`
  of none for every row; no release drops a year today, so mutmut_13/15 are queued `remove:`.
- The proof took about 48 minutes (12:13 AM to 1:01 AM).

## Split

On Dec 3 the coordinator split this lane: batches 33 to 43 (giving, loans) moved to lane 9 (branch `h1-29-lane-9`, proofs on EpiphanySoft). This lane does 25 to 32, then 44 and 45 (options), skipping 33 to 43.

## Batch 26

Files: `web/server/tests/test_projections.py`: new
`test_a_save_of_tax_corrections_is_one_admins_entry_a_year_naming_its_figures` (one save of
three corrections over 2025 and 2026: one entry a year, kind, actor, for admins, no subject or
owner, detail `{"fields": sorted keys, "year"}`; a deletion is an entry of its own),
`test_a_tax_correction_keeps_the_admin_who_made_it_and_who_deleted_it` (`changedById` and
`deletedById` read from the row) and `test_a_tax_correction_never_made_or_deleted_is_not_found`
(change of an id never made, change and delete of a deleted one: 404 at no field, "not-found",
"Not found"), with the helper `_tax_activity`. Nothing stubbed.

Counts (30): killed 24, standing 0, queued 6, bug 0, still left 0.

Queued:

- `moolakata.ui.projections.x__figure_noted__mutmut_2`: equivalent: the key of the save's notes
  under which the corrected figures gather is private to `_figure_noted`; no other kind uses
  None, "XXtax-tablesXX" or "TAX-TABLES" (the others use their own names or record ids), so every
  figure op of a save still gathers in one place.
- `moolakata.ui.projections.x__figure_noted__mutmut_6`: equivalent: the same, as mutmut_2.
- `moolakata.ui.projections.x__figure_noted__mutmut_7`: equivalent: the same, as mutmut_2.
- `moolakata.ui.projections.x__figure_noted__mutmut_31`: equivalent: the `ctx.verify` key only
  makes the save run the entries once whatever the number of figure ops; no other kind uses
  None or either other spelling, and the checks run in the order asked whatever their keys.
- `moolakata.ui.projections.x__figure_noted__mutmut_35`: equivalent: the same, as mutmut_31.
- `moolakata.ui.projections.x__figure_noted__mutmut_36`: equivalent: the same, as mutmut_31.

Tried each change before the proof against the three new tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first, the copy confirmed as the one imported): 24
killed, the 6 queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47055118429`: killed 24, survived 6 (the 6 queued).

Doubts:

- `changedById` is read by nothing but the row (no API or screen shows who corrected a
  figure); it is pinned as the record the schema keeps of who saved it (schema.md's rulings
  keep such who-keys), as batch 24 pinned `deletedById`. If the owner sees it as unread,
  `_figure_create` mutmut_30 and 35 are `remove:` (or the column is) instead.
- The six equivalents could go at once with one decision: the notes and verify keys are both
  the literal "tax-tables"; a shared constant wouldn't kill them either (any unique key works).
- The proof took about 37 minutes (1:05 AM to 1:42 AM).

## Batch 27

Files: `web/server/tests/test_education_edges.py`, a new section "what a 529's lists count, and
in what order": `test_a_529s_contributions_are_its_cash_deposits_by_day_with_who_and_their_relation`
(the whole list: the owner's with relationship "owner", Jane's mother by her word, an unrelated
person with none; money out, a $0 line and shares moved in with an amount are left out, a $1.00
deposit is in), `test_gift_years_run_newest_first_each_against_its_own_years_exclusion` (an
admin's correction of 2025's exclusion to 18,000; the whole list of years in order, each with
its exclusion and flag), `test_withdrawals_are_the_529s_own_cash_outflows_newest_year_first`
(two years, two expenses in one; a fee, shares moved out, a $0 line, a $0.50 deposit and a
checking account's withdrawal are no distribution), `test_a_529_read_as_the_server_counts_nothing_deleted`
(direct calls of `contributions`, `withdrawals`, `beneficiary` and `plan_of` in an unscoped
session, as the tax book's panels read them, S8.14.2: a deleted deposit, withdrawal and tag, a
deleted beneficiary) and `test_a_deleted_beneficiary_is_named_as_deleted` (the API, Jane's
session, which reaches the beneficiary by the unscoped name read); helpers `_me`, `_relate`.
Everything built through the API; nothing stubbed.

Counts (40): killed 33, standing 1, queued 6, bug 0, still left 0.

Standing:

- `moolakata.education.x_plan_of__mutmut_5`: standing: filter: `EducationPlan.deleted == false()`;
  a user's session hides a deleted plan, and no plan is ever deleted (its delete is refused,
  `plan-delete`; the account is deleted instead, and no tax book counts a deleted account).

Queued:

- `moolakata.education.x_beneficiary__mutmut_35`: equivalent: unread text: the `unscoped=` reason.
- `moolakata.education.x_beneficiary__mutmut_36`: equivalent: unread text: the same.
- `moolakata.education.x_beneficiary__mutmut_37`: equivalent: unread text: the same.
- `moolakata.education.x_contributions__mutmut_8`: equivalent: without `.order_by(Transaction.date)`
  SQLite reads the deposits through `ix_Transaction_account_date` (accountId, date) and returns
  them in day order anyway (tried: deposits made out of their days' order still list in order);
  the order_by states what the list needs whatever plan the database picks.
- `moolakata.education.x_contributions__mutmut_29`: equivalent: without
  `Contribution.transactionId.in_(...)` the tags read are every tag the session sees, but each
  deposit looks up only its own (`tags.get(t.id)`), and the extra people's names `people.names`
  reads are never looked up; the filter only keeps the read small.
- `moolakata.education.x_contributions__mutmut_59`: remove: the `s.get(Person, pid) is not None`
  guard restates the graph: `tree.relation_to` reads people in the same session (live ones
  only), so one the session can't see is never in `words`; `words.get(pid)` alone would say so.

Tried each change before the proof against the five new tests, on a copy of `src/` in the
scratchpad (the unchanged copy passing first, the copy confirmed as the one imported): 33
killed, the 7 listed above survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47061558369`: killed 33, survived 7 (the standing one and the 6 queued).

Doubts:

- `contributions` mutmut_8 rests on SQLite's plan, not on the code: should the planner ever
  read another index (or none) the order would differ, and the order_by is what holds it. No
  test can force another plan in reason; if the owner wants it pinned anyway, it would take
  dropping the index in a test, which I didn't do.
- The transfer-in and transfer-out "shares moved" lines carry an amount of $500 (the API
  accepts it on those kinds; an imported one has $0), so the instrument filters are told apart;
  with $0 they'd be left out by the amount filters already.
- `test_a_529_read_as_the_server_counts_nothing_deleted` calls the module directly in an
  unscoped session rather than through a tax book's Education panel (which reads as the
  server, `ui/taxpanels.build`); the panel would need a filed-for book around the 529.
- The proof took about 41 minutes (1:52 AM to 2:33 AM).

## Batch 28

Files: `web/server/tests/test_education_edges.py`. Batch 27's `test_a_529_read_as_the_server_counts_nothing_deleted`
now also has a kept and a deleted qualified expense: the year's expenses and what they leave
uncovered count the kept one alone. A new section, "a 529's plan view, its expenses and goal, and the Roth IRA
rollover": `test_a_529_without_its_plan_has_nothing_set_and_version_0`,
`test_a_plan_saved_without_its_state_or_name_has_none`,
`test_contributed_this_year_counts_this_years_deposits_alone` (Dec 31 and Jan 1 on either
side of the bound), `test_a_529s_qualified_expenses_are_its_own_newest_first` (made out of
order; another 529's expense neither listed nor counted),
`test_the_goal_projection_is_built_on_the_beneficiarys_529s` (two 529s for Lisa, one for Max:
`builtOn` ids), `test_the_529s_for_a_beneficiary_are_among_the_accounts_given` (direct
`accounts_for`, unscoped session), `test_a_person_the_caller_cant_see_is_no_one_to_them_read_as_the_server`
(direct `_person_of`, unscoped session, the caller as a `SimpleNamespace` with its id),
`test_a_contribution_made_five_years_ago_to_the_day_can_roll_over`,
`test_a_contribution_made_today_stays_out_as_it_went_in`,
`test_each_recent_contribution_is_grown_from_its_own_day` (interest the day after),
`test_a_529s_holdings_count_at_their_price_in_what_can_roll_over` (buys at 100 and 150 and
10 shares moved in), `test_the_rollover_limit_is_the_figure_of_the_year_asked` (direct
`rollover`, an admin's correction of 2025's `rothFrom529`) and
`test_nothing_rolled_over_is_a_decimal_zero` (direct `rollover`, the `Decimal` type pinned per
note 9); helpers `_rollover`, `_rollover_on`. Everything built through the API; nothing stubbed.
`_beneficiary_out` mutmut_11 was already killed by batch 27's `test_a_deleted_beneficiary_is_named_as_deleted`.

Counts (35): killed 32, standing 1, queued 2, bug 0, still left 0.

Standing:

- `moolakata.education.x_accounts_for__mutmut_7`: standing: filter: `EducationPlan.deleted == false()`;
  `accounts_for`'s only caller (the Goal tab's Start) reads in the user's session, which hides a
  deleted plan; a plan is deleted only with its account (schema.md, deleted with), and
  the caller's accounts given to it are live ones.

Queued:

- `moolakata.ui.education.x_plan_view__mutmut_61`: equivalent: an int 0 start, when nothing
  was paid in this year, becomes `Decimal("0")` in `PlanOut.contributedThisYear` (a `Money`
  field parses it), so the view and its JSON are the same.
- `moolakata.ui.education.x__person_of__mutmut_13`: equivalent: a user who isn't there stands for
  the person id "" or "XXXX"; no person has either (ids are prefixed, `Persn_…`), so
  `s.get(Person, …)` is None both ways and the contributor is refused.

Also for the owner (coordinator's note 3), killed by a direct test of the rule:

- `moolakata.education.x_rollover__mutmut_5`, `_7`: remove: `rollover`'s only caller,
  `plan_view`, passes `clock.today()`, and `taxtables.figures` defaults to that year, so
  through the API `today.year` only restates the default. The direct test asks for another day.
- `moolakata.education.x_rollover__mutmut_15`: the int start matters only to a direct caller:
  the API's `Money` field parses it (as `plan_view` mutmut_61). Killed by pinning `Decimal`, per note 9.
- `moolakata.education.x_accounts_for__mutmut_5`, `_8`: the `accountId.in_` filter restates the
  session's scoping (a plan is seen as its account is, and the ids given are the accounts the
  caller reads); killed in an unscoped session, as the brief's access-check kind.
- `moolakata.ui.education.x__person_of__mutmut_25`: `people.readable` restates the session's
  scoping for `Person`; killed in an unscoped session, as the same kind.

Tried each change before the proof against the edges file, on a copy of `src/` in the
scratchpad (laid out as the repository, `docs` and `web/ui` linked, the unchanged copy passing
first, the copy confirmed as the one imported): 32 killed, the 3 listed above survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47070737315`: killed 32, survived 3 (the standing one and the 2 queued).

Doubts:

- `accounts_for` mutmut_4 (`None` in place of the deleted filter) was killed, not standing like
  mutmut_7: SQLAlchemy refuses a `None` criterion, so the Goal tab's Start fails.
- The holdings test relies on trade prices (no stored closes in the test server). Should a
  close source ever be set in the test server, its 24,850 would follow that source's VTI
  prices instead.
- The proof took about 59 minutes (2:53 AM to 3:52 AM).

## Batch 29

Files: `web/server/tests/test_education_edges.py`. `test_a_529s_plan_is_changed_by_its_writers_only`
now also has John, shared to read, refused his delete of the plan for his access (403,
"share-read-only"), not told "plan-delete". A new section, "who changed a 529's plan, and a
deposit tagged, untagged and tagged again": `test_a_plans_save_is_an_entry_on_its_account_by_whoever_saved_it`
(Jane sets the plan, John, shared to write, changes it: two "account.updated" entries on the
account, each by its saver, the owner Jane's, detail `{"fields": ["plan"]}`; read from the
Activity rows unscoped, helper `_account_activity`) and
`test_a_deposit_untagged_lists_as_the_owners_and_can_be_tagged_again` (a deposit never
tagged lists with no id, version 0, as the owner's; tagged, its tag's id and version; its tag
deleted, untagged again; then tagged afresh). Everything built through the API; nothing stubbed.

Counts (28): killed 22, standing 2, queued 4, bug 0, still left 0.

Standing:

- `moolakata.ui.education.x__tag_of__mutmut_5`: standing: filter: `Contribution.deleted == false()`;
  `_tag_of`'s only caller, a contribution's create, reads in the saver's session, whose
  access view (Contribution is seen as its parent's) holds live tags only, so a deleted tag
  never refuses a deposit's new one (the test tags afresh after deleting).
- `moolakata.ui.education.x_contributions_view__mutmut_11`: standing: filter: the same,
  in the view's tags; its callers (the Contributions list and a tag's read after a save) read
  in the user's session.

Queued:

- `moolakata.ui.education.x__plan_update__mutmut_20`: remove: the `"write"` of `_account` in
  `_plan_update` restates `_plan_editable`'s, which the save runs first for the same account
  (a changed `accountId` is refused before it); `_account(ctx.s, ctx.caller, plan.accountId)`
  would say so (the account is still needed for the activity entry).
- `moolakata.ui.education.x__plan_update__mutmut_24`: remove: the same, as mutmut_20.
- `moolakata.ui.education.x__contributor__mutmut_6`: equivalent: `partition` and
  `rpartition` split a key with one colon alike; with more, neither gives a person or user
  that exists (`rpartition`'s kind is then neither "person" nor "user", `partition`'s id has
  a colon, which no id has), and both refuse "contributor-invalid".
- `moolakata.ui.education.x_contributions_view__mutmut_10`: equivalent: without
  `Contribution.transactionId.in_(...)` the tags read are every tag the session sees, but each
  row looks up its own transaction's only (a deposit has one live tag at most: a second is
  refused "tagged"); the filter only keeps the read small (as batch 27's `contributions` mutmut_29).

Tried each change before the proof against the touched tests, on a copy of `src/` in the
scratchpad (laid out as the repository, `docs` and `web/ui` linked, the unchanged copy passing
first, the copy confirmed as the one imported): 22 killed, the 6 listed above survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47081641478`: killed 22, survived 6 (the 2 standing and the 4 queued).

Doubts:

- The plan's activity entries are read from the Activity rows in an unscoped session, as
  batch 26's tax-table entries were; the account's own "account.created" and "share.given"
  entries are left out of the comparison by kind.
- The reader's delete test pins which refusal comes first (access before "plan-delete"); that is
  what kills `_plan_editable`'s two changes, since `_plan_update` checks write again on a change.
- The proof took about 70 minutes (4:00 AM to 5:10 AM).

## Batch 30

Files: `web/server/tests/test_education_edges.py`, a new section "a deposit paid into a 529:
its two halves, its entry, and who may tag it":
`test_a_new_deposit_is_paid_in_by_whoever_saved_it_with_an_entry_on_the_529` (John, shared to
write, pays in $1.00 and $250.00 from his own checking: every transaction of both accounts as
its fields, kind, amount, payee "Contribution" or the 529's name, `createdById`, the other half's
account; and the two "529.contribution" entries on the 529, by John, Jane's, detail `{}`; rows
read unscoped, helper `_txns`, plus batch 29's `_account_activity`),
`test_a_deposit_is_paid_and_tagged_by_writers_of_its_accounts_only` (John, shared to read,
refused "share-read-only" paying in, changing a tag and deleting it; shared to write, refused
paying in from Jane's checking that he only reads; the tag unchanged),
`test_a_deposit_of_a_dollar_is_tagged_and_one_of_nothing_is_not` (a $1.00 line on the bound is
tagged; a $0.00 line refused "not-found", "No such contribution."),
`test_an_owners_tag_changed_to_no_one_is_refused` ("person:None" and "OWNER" refused
"contributor-invalid"; "owner" sent again with fiveYear is saved) and
`test_a_deleted_or_missing_deposit_is_no_contribution_read_as_the_server` (direct
`_contribution_create` in an unscoped session, the caller a `SimpleNamespace`: a deleted
deposit and an id never made are refused at transactionId). Everything built through the API;
nothing stubbed.

Counts (38): killed 36, standing 0, queued 1, bug 0, still left 1.

Queued:

- `moolakata.ui.education.x__contribution_create__mutmut_17`: remove: `_contributor`'s
  `owner_id` parameter is never read (both callers pass `a.ownerId`); `_contributor(s, c, key)`
  would say so.

Still left:

- `moolakata.ui.education.x__contribution_current__mutmut_26`: the current form's "owner" is
  read only to compare with a change's contributor; any other spelling sent ("OWNER", killing
  mutmut_27) is checked as a key and refused, so only a change sending the mutant's own text
  "XXownerXX" tells it apart: no test in reason.

Also for the owner (coordinator's note 3), killed by a direct test of the rule:

- `moolakata.ui.education.x__contribution_create__mutmut_39`: remove: the `txn is None or
  txn.deleted` part restates the save's own check: `may_create` refuses a transaction the
  caller doesn't read (one never made or deleted) with 404 "Not found" before the create runs,
  so through the API it is never reached. The direct test reads as the server.

Tried each change before the proof against the five new tests, on a copy of `src/` in the
scratchpad (laid out as the repository, `docs` and `web/ui` linked, the unchanged copy passing
first, the copy confirmed as the one imported): 36 killed, the 2 listed above survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47094839898`: killed 36, survived 2 (the queued one and the still-left one).

Doubts:

- `Transaction.createdById` is read by no API or screen; it is pinned from the row as the
  record the schema keeps of who made it (as batches 24 and 26 pinned `deletedById` and
  `changedById`). If the owner sees it as unread, `_new_deposit` mutmut_50, 57, 73 and 80 are
  `remove:` (or the column is) instead.
- mutmut_25 ("person:None" for the owner's tag) and 27 are killed by changes sending
  contributors that name no one; they pin that a change's contributor is checked whenever it
  differs from the current one as text. Comparing what the keys mean (owner vs a person) in
  `_contribution_update` would make mutmut_26 matter no more; that is a code change for the
  owner.
- The proof took about 57 minutes (5:19 AM to 6:16 AM).

## Batch 30 follow-up

The coordinator settled batch 30's still-left `moolakata.ui.education.x__contribution_current__mutmut_26`:

- `moolakata.ui.education.x__contribution_current__mutmut_26`: equivalent: the current form's
  "owner" read as the mutant's own text "XXownerXX" differs only for a change whose contributor
  is that text, and no contributor key the app writes can equal it, as with the other "XXXX"
  sentinels.

Batch 30's counts, corrected (38): killed 36, standing 0, queued 2, bug 0, still left 0.

## Batch 31

Files: `web/server/tests/test_education_edges.py`, a new section "a tag's deposit and
contributor, an expense's documents and writers, the goal":
`test_a_tags_deposit_is_changed_on_the_transactions_tab_each_refused_at_its_field` (a tag sent
with another transactionId, date or amount is refused at that field, "contribution-fixed",
"Change the deposit on the Transactions tab."),
`test_an_owners_tag_is_changed_to_a_person_or_a_user_the_writer_sees` (the owner's tag changed
to Lisa, then to John's user, names Lisa Doe, then John's person),
`test_a_qualified_expense_of_a_dollar_keeps_its_description_trimmed_or_none` (a $1 expense on
the bound is kept, its description none; "  Calculus text " listed trimmed),
`test_an_expense_is_changed_and_deleted_by_writers_of_its_529_only` (John, shared to read,
refused "share-read-only" changing and deleting an expense; shared to write, changes it),
`test_an_expenses_document_reads_as_it_does_among_the_readers_receipts` (a receipt attached to
an expense and tagged "school" by Jane: the withdrawals list's document, and the expense save's
record's, equal her `/ui/api/receipts` row, its access and its link's access included) and
`test_the_goal_is_the_active_education_projection_for_the_beneficiary_else_the_first` (a
retirement projection named to list first, two education ones for Lisa made a minute apart in
the opposite order to their names: the first made is shown with 1 other, and once the second
is activated it is). Everything built through the API; nothing stubbed. The import
`edit, attach, tag` from `edits` added.

Counts (20): killed 18, standing 0, queued 2, bug 0, still left 0.

Queued:

- `moolakata.ui.education.x__contribution_update__mutmut_49`: remove: `_contributor`'s
  `owner_id` parameter is never read (as batch 30's `_contribution_create__mutmut_17`);
  `_contributor(s, c, key)` would say so.
- `moolakata.ui.education.x__goals__mutmut_15`: remove: `p.inputs or "{}"` never reads its
  fallback: `inputs` is a non-null column a save always writes as a JSON object (as
  `prepare`'s mutmut_4, batch 5); `json.loads(p.inputs)` would say so.

Tried each change before the proof against the six new tests, on a copy of `src/` in the
scratchpad (laid out as the repository, `docs` and `web/ui` linked, the unchanged copy passing
first, the copy confirmed as the one imported): 18 killed, the 2 queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47105383711`: killed 18, survived 2 (the 2 queued).

Doubts:

- The document test compares the expense's document with the reader's own `/ui/api/receipts`
  row as a whole, which pins that the two read alike (access, link access, tags); a later
  field added to one row and not the other would fail it, which is the rule it states.
- The goal test moves the clock a minute between the two education projections so "the first
  made" is told apart from name order (`createdAt` from the clock); the `jane` fixture resets it.
- The proof took about 39 minutes (6:24 AM to 7:03 AM).

## Batch 32

Files: none. No test was written: every survivor of the batch is a filter the access view
also applies or a change no output can tell apart (each shown below). Tried before the proof,
on a copy of `src/` in the scratchpad (laid out as the repository, `docs` and `web/ui` linked,
a deliberately breaking change killed and the unchanged copy passing first): `periods_of`
mutmut_4, 6 and 10, `years_lived_in` mutmut_26, `basis` mutmut_7, `metals` mutmut_24,
`_secured` mutmut_5, 9 and 11, `view` mutmut_15 and `_item_current` mutmut_7 all survive
`test_assets_edges.py`, `test_items_rules.py` and the period-deleting
`test_a_homes_dates_are_refused_where_a_period_falls_outside_them`, the existing tests that
reach them. The joins' SQL was compared as text (identical). Copy deleted.

Counts (25): killed 0, standing 2, queued 23, bug 0, still left 0.

Standing:

- `moolakata.assets.x_periods_of__mutmut_10`: standing: filter: `ResidencePeriod.deleted ==
  false()`; every caller reads in a user's session (an item's page, a save's
  `_periods_owned` and `_item_update`, a tax book's Residences panel), whose view hides a
  deleted period (tried: a period deleted in the same save as the sale moved is neither checked
  nor listed, without the filter too).
- `moolakata.ui.items.x__secured__mutmut_9`: standing: filter: `Account.deleted == false()`;
  `_secured`'s callers (the items list and an item's page) read in the user's session, which
  hides a deleted loan account and its terms (tried:
  `test_an_items_page_owes_its_loans_today_and_leaves_out_one_whose_account_is_gone` passes
  without it).

Queued:

- `moolakata.assets.x_periods_of__mutmut_4`: equivalent: without the `ResidencePeriod.id`
  tie-break SQLite reads a home's periods through `ix_ResidencePeriod_item` (itemId, fromDate)
  of a WITHOUT ROWID table, whose entries hold the id last, so two periods starting on one day
  come in id order anyway (tried: ids made opposite to the order added still list by id); the
  order_by states the order whatever plan the database picks (as batch 27's
  `x_contributions__mutmut_8`).
- `moolakata.assets.x_periods_of__mutmut_6`: equivalent: the same (the tie-break left out).
- `moolakata.assets.x_years_lived_in__mutmut_26`: equivalent: `hi >= lo` adds 0 days for an
  empty span and moves `edge` to `lo`, which is the period's start or the edge already; later
  periods start no earlier (sorted by start), so their `lo` is the same either way.
- `moolakata.assets.x_basis__mutmut_7`: equivalent: with no improvements by the day the sum is
  the int 0, and the cost (a `Decimal`) plus 0 is the same `Decimal`, its places kept.
- `moolakata.assets.x_metals__mutmut_24`: equivalent: a metal is summed only when something of
  it is held (`if not held: continue`), so the sum of `Decimal`s from the int 0 is the same
  `Decimal`.
- `moolakata.assets.x_metals__mutmut_30`: equivalent: the same, for the cost.
- `moolakata.assets.x_metals__mutmut_41`: equivalent: the same, for the worth.
- `moolakata.ui.items.x__secured__mutmut_11`: equivalent: `.join(Account, None)` infers the
  join from `Loan`'s one key to `Account`; the SQL is the same text.
- `moolakata.ui.items.x__secured__mutmut_13`: equivalent: the same (no onclause).
- `moolakata.ui.items.x__secured__mutmut_5`: equivalent: without `.order_by(Loan.id)` SQLite
  reads `Loan` (WITHOUT ROWID, no index on `securedById`) in id order anyway (tried: the
  existing test makes the loans' ids opposite to their accounts' and passes); the order_by
  states the order whatever plan the database picks.
- `moolakata.ui.items.x_view__mutmut_15`: equivalent: `spots(..., None)` reaches
  `valuation.prices`, which reads a day of None as `clock.today()`, the day `view` passes.
- `moolakata.ui.items.x_detail__mutmut_11`: equivalent: the same, in an item's page.
- `moolakata.ui.items.x__item_current__mutmut_7`: equivalent: the word "None" for an item with
  no purity reaches only an update's merged record (`save._merged`; a stale answer is
  `_item_read`'s); `_values` reads purity only at spot, and an item moved to spot without one
  is refused "purity-invalid" for None and for "None" alike (`parse_purity`).
- `moolakata.ui.items.x__touched__mutmut_1`: equivalent: the save's note is read and written
  only through `_touched`, so any key it uses is the same set; no other note of an item save
  shares a key (`ui/taxes.py` keys its notes by record id).
- `moolakata.ui.items.x__touched__mutmut_5`: equivalent: the same ("XXperiods-touchedXX").
- `moolakata.ui.items.x__touched__mutmut_6`: equivalent: the same ("PERIODS-TOUCHED").
- `moolakata.ui.items.x__person_alone__mutmut_13`: equivalent: `.join(Item, None)` infers the
  join from `ResidencePeriod.itemId`; the SQL is the same text.
- `moolakata.ui.items.x__person_alone__mutmut_15`: equivalent: the same (no onclause).
- `moolakata.ui.items.x__person_alone__mutmut_3`: equivalent: without the id tie-break SQLite
  reads a person's periods through `ix_ResidencePeriod_person` (personId, fromDate), the id
  last, so periods starting on one day come in id order anyway (as `periods_of` mutmut_4).
- `moolakata.ui.items.x__person_alone__mutmut_5`: equivalent: the same (the tie-break left out).
- `moolakata.ui.items.x__person_alone__mutmut_39`: equivalent: unread text: the `unscoped=`
  reason.
- `moolakata.ui.items.x__person_alone__mutmut_40`: equivalent: unread text: the same.
- `moolakata.ui.items.x__person_alone__mutmut_41`: equivalent: unread text: the same.

Proof: `MojoKata/MoolaKata:47113245901` (started 7:12 AM): job `mutate assets.n-2` (17
changes, all of `ui/items.py`) finished: survived 17, as expected. Job `mutate assets.n-1` (the
8 of `assets/__init__.py`) was still running at 8:50 AM (98 minutes in) and was left running:
`periods_of` mutmut_10, 4 and 6, `years_lived_in` mutmut_26, `basis` mutmut_7 and `metals`
mutmut_24, 30 and 41 are proof pending (MojoKata/MoolaKata:47113245901, mutate assets.n-1);
expected to survive (the local tries above showed each but `metals` 30 and 41 surviving, and
those two are the same change to the next two sums). No change is counted killed, so the
counts don't wait on it.

Doubts:

- The four tie-break survivors (`periods_of` 4 and 6, `_person_alone` 3 and 5) and `_secured`
  mutmut_5 rest on SQLite's plan reading in index then id order; a test can't tell them apart
  while the indexes hold the id last. Only `_person_alone`'s order can show at all: two periods
  of one person starting the same day on two homes, both made in one save, name the lower id's
  home as "the other".

## Batch 44

Files: `web/server/tests/test_options.py`:
`test_a_trade_in_a_contract_named_by_id_is_refused_for_anything_else` (a trade naming a stock
held, and an id never made, by `instrumentId`: refused there, "not-an-option", "That isn't an
option.") and `test_a_count_of_contracts_takes_a_quantitys_places_and_no_more` (settling with a
count of one more place than `money.QUANTITY_PLACES` is refused "contracts-invalid", on the
bound it settles); `web/server/tests/test_positions.py`:
`test_a_lot_without_a_basis_leaves_the_lots_after_it_counted` (AAPL moved in without a basis,
then bought at $80 and $100: the Gains tab counts the $20, the first lot left out);
`web/server/tests/test_strategies.py`, in its plain-values sections (the file's own stand-in
`Book` and `world` fixture, which stub `contract_of`, `of_account` and `legs_of`):
`test_a_contract_delivering_none_of_its_underlying_delivers_a_decimal_zero_of_it`,
`test_nothing_open_pays_nothing_at_expiry`,
`test_a_leg_not_closed_since_its_strategy_opened_has_realized_nothing`,
`test_other_companies_shares_are_worth_each_at_its_own_price_together`,
`test_a_strategy_with_every_leg_closed_has_no_credit_or_unrealized_pl_left` (each zero pinned
as a `Decimal`, R1.9), `test_a_short_call_delivering_one_share_is_proposed_covered_by_one` and
`test_a_call_delivering_cash_alone_is_never_proposed_covered`. The API tests build everything
through the API; nothing stubbed there.

Counts (38): killed 17, standing 0, queued 21, bug 0, still left 0.

Queued:

- `moolakata.options.x_contract_of__mutmut_3`: equivalent: `read_once`'s key names only this
  store of contracts; no other read uses "contracts" (prices, positions, points, ledgers), so
  any key (None here) keeps the same set.
- `moolakata.options.x_contract_of__mutmut_6`: equivalent: the same ("XXcontractsXX").
- `moolakata.options.x_contract_of__mutmut_7`: equivalent: the same ("CONTRACTS").
- `moolakata.options.x_settle__mutmut_72`: equivalent: `held` is never 0 here (refused
  "nothing-open" just before), so `held >= 0` is `held > 0`.
- `moolakata.options.x_deliverable__mutmut_42`: equivalent: the parts' worth adds to 0 only
  when every part is 0 (a part's shares are refused at 0 or less, `check_deliverable`; prices
  are never below 0), and 0 over any divisor is 0.
- `moolakata.options.x_expire_due__mutmut_9`: equivalent: only investing accounts hold
  instruments (a trade elsewhere is refused "kind-not-for-account", and an account keeps its
  type, "type-fixed"), so the other accounts' replays have no contract to expire; the filter
  spares reading them.
- `moolakata.options.strategies.x_shape__mutmut_243`: equivalent: equal strikes have returned
  "Iron butterfly" on the line before, so `<=` is `<` here.
- `moolakata.options.strategies.x_figures__mutmut_46`: equivalent: the slope is only compared
  with 0 and divides only when it isn't 0; int 0 and `Decimal(0)` compare alike, so with no call
  or stock nothing output differs.
- `moolakata.options.strategies.x_capital_at_risk__mutmut_10`: equivalent: the debit is
  returned only when above 0, so from something open; with nothing open `figures` has a max
  loss of 0 and it returns before.
- `moolakata.options.strategies.x_view__mutmut_91`: equivalent: a strategy has at least one
  leg (and `view` of one without would fail at `max` first), each leg's realized a `Decimal`,
  so the sum from int 0 is the same `Decimal`.
- `moolakata.options.strategies.x_proposal_key__mutmut_3`: equivalent: the key is compared only
  with keys made the same way, in the same read (turned-down proposals are keyed afresh from
  their legs, not stored), and ids hold no "|"; the screen doesn't read `key`.
- `moolakata.options.strategies.x_proposal_key__mutmut_5`: equivalent: the same; 17 characters
  for 16 changes no comparison.
- `moolakata.options.strategies.x_proposals__mutmut_160`: equivalent: a group's shape reads no
  leg's `addedOn` (`shape` reads open, kind, side, size, strike and expiry), and its legs are
  all options, whose `addedOn` only goes into the leg.
- `moolakata.ui.options.x__made_from__mutmut_3`: equivalent: without `.order_by(Transaction.id)`
  SQLite reads the action's transactions through `ix_Transaction_corporateActionId` of a WITHOUT
  ROWID table, the id last, so they come in id order anyway (as batch 32's tie-breaks).
- `moolakata.ui.positions.x_gather__mutmut_93`: equivalent: `per_share(..., None, ...)` reaches
  `valuation.prices`, which reads a day of None as `clock.today()`, the day `gather` passes.
- `moolakata.ui.positions.x_gather__mutmut_175`: equivalent: a quantity of 0 has been passed
  over (`if not qty: continue`), so `qty <= 0` is `qty < 0`.
- `moolakata.ui.positions.x_gather__mutmut_229`: equivalent: a sale's group has at least one
  disposal and `known` is used only when it holds all of them, so the sum of `Decimal`s from
  int 0 is the same `Decimal`.
- `moolakata.ui.positions.x_gather__mutmut_235`: equivalent: the same, for the proceeds.
- `moolakata.ui.positions.x_gather__mutmut_285`: equivalent: the same, for the quantity.
- `moolakata.ui.positions.x_gather__mutmut_296`: equivalent: the same, for the realized gain.
- `moolakata.ui.positions.x_gather__mutmut_301`: equivalent: the same, for the wash sale's
  disallowed loss.

Also for the owner (coordinator's note 3), killed by a direct test of the rule:

- `moolakata.options.strategies.x_payoff__mutmut_4`: shape: `payoff` is asked only with an open
  leg (`figures` returns before with none), so its sum of nothing never shows through it; the
  direct test pins that nothing open pays an exact 0.
- `moolakata.options.strategies.x_proposals__mutmut_190`: shape: a call delivering none of its
  underlying's shares and nothing else (cash alone) is made by no adjustment: a memo's
  deliverable needs a part with shares above 0 (`check_deliverable`, "deliverable-missing"),
  and one with none of the underlying's has another company's, passed over by `others` first.
  The direct test (a contract delivering `[]` and cash) pins the code's own comment.

Tried each change before the proof against the ten new tests and the two expiry tests, on a
copy of `src/` in the scratchpad (laid out as the repository, `docs` and `web/ui` linked, the
unchanged copy passing first, the copy confirmed as the one imported): the 17 killed, the 21
queued survived. Copy deleted.

Proof: `donclaudio777/MoolaKata:47136450419`: killed 17, survived 21 (the 21 queued). It took
about 75 minutes (9:15 AM to 10:30 AM).

Doubts:

- `make_trade` mutmut_17 (`inst is not None or not inst.deleted`) is killed by the id never
  made (None has no `deleted`), not by a deleted instrument: no code deletes an `Instrument`,
  so the `not inst.deleted` half guards a state nothing makes (a `remove:` for the owner if
  wanted).
- `ProposalOut.key` is read by no screen (`components/strategies.js` never reads it); if the
  owner sees it as unread, the key could leave the API.
- The `Decimal` pins in `test_strategies.py` use the file's stand-in `Book` and stubs of
  `contract_of`, `of_account` and `legs_of`, as its neighbouring tests do; the API rounds an int
  0 to the same "0.00", so only a direct read can tell these sums apart.

## Batch 45

Files: `web/server/tests/test_positions_rules.py` (one test,
`test_a_buy_to_close_adds_to_the_trade_and_a_sale_to_close_takes_from_it_either_way_held`).

Counts: killed 4, standing 0, queued 11, bug 0, still left 0 (15).

Killed: `moolakata.ui.positions.x__account_trades__mutmut_65`, `_66`, `_73`, `_74` (a buy to
close or a sale to close falling through to "toward none"): a trade recorded late, before the
closes, leaves each contract held both ways, so the close's own side and "toward none" differ;
the test pins both trades open on the late one's side, as Positions holds them.

Queued:

- `moolakata.ui.positions.x__account_trades__mutmut_13`: equivalent: each half of an
  adjustment names the other (`options/adjust.py` `carry`), and no other option row names a
  transaction of the account (a cash transfer is linked only without an instrument:
  `match_transfer`, `_transfer_with` "not-a-transfer"), so joining through any row naming one
  in `by_id` joins the same pairs.
- `moolakata.ui.positions.x__account_trades__mutmut_14`: equivalent: the same; the old half's
  `transferId` is its new half, so it joins the same two contracts.
- `moolakata.ui.positions.x__account_trades__mutmut_18`: equivalent: the same, joining through
  the old halves only; the joins are a union, in any order.
- `moolakata.ui.positions.x__account_trades__mutmut_94`: shape: an end or contracts moved out
  meet a net of 0 in the trade only on data the forms don't make in order (an end refuses
  "nothing-open", a close "nothing-to-close"): an imported end or move of a contract not held,
  or contracts moved out with nothing held or held both ways (a move isn't checked against what
  is held). Then "toward none" has no side; the owner may refuse such rows instead.
- `moolakata.ui.positions.x__account_trades__mutmut_106`: shape: a trade's first row of 0
  contracts: the forms refuse 0 (`contracts-invalid` for a trade or an end, `trade-incomplete`
  for a move) and an adjustment carries what is held, so only an import of 0 units can make
  one (OFX `abs(t.units)` unchecked); the owner may refuse it at import.
- `moolakata.ui.positions.x__account_trades__mutmut_107`: shape: a trade opened by a fraction
  of a contract (`step < 1`): a trade is refused unless whole ("A whole number of contracts",
  `ui/options.py`), but a move of contracts in and an import take any quantity above 0; the
  owner may refuse fractions there rather than pin the side half a contract opens.
- `moolakata.ui.positions.x__account_trades__mutmut_120`: equivalent: a row of $0 (an
  adjustment's half, an end, a move) adds 0 to the premium in or out alike; both stay
  `Decimal`, and the P/L is their difference.
- `moolakata.ui.positions.x__account_trades__mutmut_176`: equivalent: an open trade holds at
  least one contract (`held[-1]` is read next), each value a `Decimal`, so the sum from int 0
  is the same `Decimal`.
- `moolakata.ui.strategies.x_account_view__mutmut_65`: equivalent: a proposal's symbols are
  made from its legs one for one (`options/strategies.py` `proposals`, its last loop), so the
  two lists are always as long and `strict` never fires.
- `moolakata.ui.strategies.x_account_view__mutmut_68`: equivalent: the same.
- `moolakata.ui.strategies.x_account_view__mutmut_69`: equivalent: the same.

Tried before the proof on a copy of `src/` in the scratchpad (laid out as the repository,
`docs` and `web/ui` linked, the unchanged copy passing first and confirmed as the one
imported): `_65` and `_73` fail the new test. Copy deleted.

Proof: `donclaudio777/MoolaKata:47152829891`: killed 4, survived 11 (the 11 queued). It took
about 59 minutes (10:37 AM to 11:36 AM).

Doubts:

- The kill needs a trade recorded late, before the closes (as the "held both ways" test does
  for Positions): in order, a close's own check keeps it on the trade's side, where the fall
  through gives the same step. If the owner sees holding a contract both ways as a shape to
  refuse, these four become `shape:` and the test goes with it.
- Moves of contracts take fractions and aren't checked against what is held (`_check` refuses
  only none or below 0); `_94` and `_107` hang on that, and an import's 0 units on `_106`.
