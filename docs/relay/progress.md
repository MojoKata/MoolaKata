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
