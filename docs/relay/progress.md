# Relay progress: settling mutation survivors, lane 11

Lane 4's batches 26 to 30 (docs/relay/batch-N.txt, keeping lane 4's numbers), split off on Dec 3 to run alongside it: areas auth (`ui/tokens.py`, `ui/users.py`) and keys (`keys/breakglass.py`, `keys/cli.py`), whole functions of about 40 survivors, from the round's starting records (PR #704). Branched from main 53667d31 (the speed fix). Its tests go in test files of its own (lane 4 keeps `test_users.py` and the files it made), so the two branches merge cleanly. One agent at a time; the coordinator checks each batch before the next starts. Proofs on donclaudio777/MoolaKata.

## Batch 26

Files: `web/server/tests/test_tokens_edges.py` (new, this lane's own: six tests of `ui/tokens.py`'s `_made`, five through the save route as the Profile › Access tokens dialog makes a token (`edits.make`): `test_a_token_name_is_one_to_60_letters_once_trimmed` (60 kept, trimmed; 61 refused), `test_every_field_refused_is_refused_at_once_with_the_words_shown` (name, days and items refused in one answer, each field, code and message), `test_a_token_names_only_items_its_maker_can_see` (another user's account refused at `items` with not-found's words), `test_a_token_for_everything_neither_reads_nor_keeps_items` (scope "all" with items sent, one of them another user's: made, no items kept), `test_a_token_made_is_its_makers_own_doing_named_as_kept` (the `token.created` row's actor, owner and detail, the name trimmed); and one calling `_made` directly, `test_a_refused_tokens_problem_is_its_first_refusal` (the Problem's status, code and detail are its first refusal's), with a `Caller` built from the user's real session row). Nothing stubbed.

Counts (41): killed 41, standing 0, queued 0, bug 0, still left 0.

Killed by the proof: every survivor of `_made` (7, 8: a name of 60 letters kept and 61 refused; 11, 12, 18-22: name-invalid's code and words; 45, 46, 52-55: days-invalid's; 63, 64, 70-74: items-missing's; 76, 77: the problem's own code and detail; 93: items not read for a token for everything; 99, 100, 106-110: not-found's code and words; 133-135, 139-144: the activity's kind, actor, owner and detail).

Also queued, not counted (killed above, by note 3):

- `moolakata.ui.tokens.x__made__mutmut_76`, `_77`: remove: the Problem's own code and detail are never read: `_made`'s only caller is the save (`_token_create`), whose `attempt` keeps only the refusals' fields when there are any; killed by a direct test. `refuse_all(e)` (errors.py) states the same rule in one line, and could replace the `if e: raise Problem(...)`.

Proof: donclaudio777/MoolaKata:47069645492, success: killed 41 (started 2:46 AM, read 3:29 AM). Every change was tried first against a scratch copy of the module (note 1; the unchanged copy passed): all 41 killed there too; the scratch copy is deleted.

Doubts:

- A token for everything (scope "all") sent with items it can't see is made, the items ignored, as the code does: pinned as is (S10.9.1 says chosen items are those the user can see; it says nothing of items sent with "all"). If such a body should rather be refused as invalid input (R3.11), the test changes with the code. `tokens.make` also drops items for any scope but "chosen", so the two guards restate each other for what is kept; only `_made`'s decides what is checked.
