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
