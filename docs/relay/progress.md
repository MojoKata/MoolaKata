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

## Batch 27

Files: `web/server/tests/test_tokens_edges.py` (six tests added, one of them a strict xfail) and `web/server/tests/test_users_edges.py` (new, this lane's own, five tests; lane 4 keeps `test_users.py`).

- Tokens, through the save as the Profile › Access tokens dialog makes and revokes them: `test_each_token_one_save_makes_is_emailed_to_its_maker` (two tokens made in one save are two mails, one naming each: S10.1.9), `test_a_token_not_there_is_refused_as_not_found_in_its_words` (404, not-found, "No such token.", at the record), `test_a_token_revoked_is_its_makers_own_doing_named_as_kept` (the row's `deletedById` and the `token.revoked` row's actor, owner and detail).
- Tokens, direct: `test_only_its_makers_live_token_is_theirs_to_revoke` (`_token_editable` in an unscoped session, where it alone refuses another user's token and a revoked one: the standing access-check kind, tested so, hence killed), `test_a_token_read_carries_its_secret_only_on_the_save_that_made_it` (`_token_read` with and without its create's note). Both build a real `save.Ctx` (request None) with a `Caller` from the user's session row; nothing stubbed.
- Users, through the API: `test_a_users_row_shows_their_avatar_admin_and_last_sign_in` (avatar set by the user's own Profile save), `test_a_groups_row_names_the_built_in_admins`, `test_a_linked_servers_user_is_not_one_an_admin_manages` (resend invitation and two-step reset of a linked server's user: 404 not-found; the linked user made in the database as `test_sharing.py` makes one), `test_a_group_not_there_is_refused_as_not_found_in_its_words` ("Not found" at the record), `test_only_a_change_of_who_is_an_admin_asks_the_password_again` (a stale admin adds a group to an admin who stays one: saved; takes Admins away: reauth-required).

Counts (34): killed 32, standing 0, queued 2, bug 0, still left 0.

Queued:

- `moolakata.ui.tokens.x__token_create__mutmut_14`, `_15`: equivalent: unread text: the `unscoped=` reason of the session that emails a new token.

Also found, not counted (`_token_read`'s survivor 17 is killed by the direct test above):

- bug: a stale revoke of a token (a delete sent with an old version) answers 500, not 412: `_token_read` returns `model_dump()` in Python mode, and `conventions.stale` puts that dict in the Problem's extra as is, so its datetimes (`createdAt`, …) can't be written as JSON (every other kind's read returns a model, dumped in JSON mode). Test: `test_a_stale_revoke_answers_with_the_token_as_it_is_now` (strict xfail, "mutation bug: …"); a likely fix is `model_dump(mode="json")` in `_token_read`, or `stale()` dumping a dict through `jsonable_encoder`.

Proof: donclaudio777/MoolaKata:47078112789, success: killed 32, survived 2 (the two queued) (started 3:38 AM, read 4:51 AM). Every change was tried first against a scratch copy of the module (note 1; the unchanged copy passed): the same 32 killed there; the scratch copy is deleted.

Doubts:

- `_token_read`'s survivor shows only on the stale path, which is the bug above; through the API it can't be told apart today, so the direct test is what kills it. Once the bug is fixed, the xfail test kills it through the API too and the direct test could go.
- `_user`'s `u.deleted` restates the admins' access view (they read no deleted user, and local users are never deleted); its `linkId` half doesn't (admins read linked users), and that half is what the linked-user test pins.

## Batch 28

Files: `web/server/tests/test_users_edges.py` (five tests added) and `web/server/tests/test_tokens_edges.py` (the stale-revoke xfail's reason now cites its issue, "(See GH #746)").

- `test_only_an_admin_puts_a_user_in_a_group_their_own_profile_included`: a user's own record (from their Profile) with `groupIds` changed is refused 403 `(None, "admins-only", "Only admins can do this.")`, their groups unchanged (`_admin_ctx`'s refusal; `_user_update`'s own-Profile branch knowing `groupIds`).
- `test_an_admin_is_refused_another_users_profile_at_its_first_field_sent`: an admin sending `birthYear` and `sex` for another user is refused 403 `("birthYear", "own-profile", "A user's profile is theirs to change.")`.
- `test_each_user_switched_off_in_one_save_has_their_pages_told`: two signed-in users switched off in one save each get a `session` event `{"state": "disabled"}` addressed to them alone. The live stream's `server.events.publish` is the boundary recorded (monkeypatched to a list); `events.end_user` is the real one.
- `test_only_a_change_of_the_admins_members_asks_the_password_again`: a stale admin changes Household's members (saved), then the Admins' (reauth-required).
- `test_the_admins_keep_their_name_and_stay_active_whatever_the_password`: a stale admin renaming the Admins or switching them off is refused 422 `("name", "group-built-in", "The admins keep their name and stay active.")`, not asked the password.

Counts (43): killed 38, standing 0, queued 5, bug 0, still left 0.

Killed by the proof: `_admin_ctx` 3, 4, 9-13; `_user_update` 36-38, 55, 57, 60, 62, 70-72, 90, 94 (by batch 27's `test_only_a_change_of_who_is_an_admin_asks_the_password_again`), 144, 148-150, 153, 154; `_group_update` 10, 14-18, 24, 26, 30, 31, 34-36.

Queued:

- `moolakata.ui.users.x__user_update__mutmut_80`: remove: `groups = ... if set(...) != set(current["groupIds"]) else None` restates its callees: with the same groups, `_admin_change` finds no change of admin and `set_user_groups` changes only the symmetric difference (none), and every group a user is in exists (groups are never deleted).
- `moolakata.ui.users.x__user_update__mutmut_97`: remove: the email guard restates `accounts.update_user`'s own `email.strip().lower() != user.email`; every stored address is already trimmed and lowercased (invite, sign-up, first admin, email change).
- `moolakata.ui.users.x__user_update__mutmut_103`: remove: the name guard restates `update_user`'s own `display_name.strip() != user.displayName`; every stored name is already trimmed.
- `moolakata.ui.users.x__group_update__mutmut_39`: remove: the name guard restates `accounts.update_group`'s own `name.strip() != g.name` (stored names trimmed).
- `moolakata.ui.users.x__group_update__mutmut_43`: remove: the active guard restates `update_group`'s own `active != g.active`.

Proof: donclaudio777/MoolaKata:47091766759, success: killed 38, survived 5 (the five queued) (started 5:00 AM, read 5:51 AM). Every change was tried first against a scratch copy of the module (note 1; the unchanged copy passed): the same 38 killed there; the scratch copy is deleted.

Doubts:

- An admin sending a user's name with another part of their profile is refused at `displayName`, the one profile field they may change: the field named is the first sent in alphabetical order (`sorted(sent & PROFILE_FIELDS)[0]`), not the first they may not change. The test sends no name, so it pins the rule as it reads either way; naming the first of `sent & (PROFILE_FIELDS - {"displayName"})` would point the refusal at the right field.
- Switching the Admins off is refused at field `name` too (one refusal for both); pinned as is. If the dialog should show it at Active, the test changes with the code.

## Batch 29

Files: `web/server/tests/test_keys_edges.py` (new, this lane's own, eight tests; `test_keys.py` left as it is).

- The break-glass code (S15.5.2), direct on `BreakGlass`: `test_a_break_glass_code_is_taken_with_or_without_its_bg_in_front` (typed without `BG-`, lower case, with and without dashes), `test_a_break_glass_code_is_told_to_expire_15_minutes_after_it_is_issued` (the clock frozen through `clock._fixed`, by monkeypatch), `test_a_break_glass_code_is_expired_from_its_15th_minute_on` (refused at exactly `LIFE`, taken just before: the walk's `<=` rule, which the code already keeps; `time.monotonic` stubbed).
- `test_keys_break_glass_shows_the_code_and_the_minute_it_ends_in_utc`: the whole message, the minute from `expiresAt`, the path asked and a 30-second wait. The host socket (`host.client`) is the boundary stubbed, as in `test_keys.py`.
- The phrase asked by name: `test_the_phrase_is_asked_for_by_name_with_echo_off` (`read_phrase()`'s default through `_hidden`, `getpass.getpass` stubbed as the terminal), `test_keys_verify_asks_for_the_phrase_by_name`.
- `test_a_copys_choice_is_the_first_letter_of_the_answer` ("Delete", " leave ", "re-encrypt").
- `test_keys_reencrypt_names_the_phrase_a_copy_is_under`: two real backups on the host, one under an earlier phrase (its fingerprint shown) and one with an unreadable keyring (listed, naming none); the phrase prompt. `reencrypt.at_once` is stubbed (the run itself takes over two seconds and is tested in `test_keys.py`; only what is asked and said before it is in question).

Counts (33): killed 29, standing 0, queued 4, bug 0, still left 0. Seven of the 29 are proof pending (below).

Killed by the proof: `_hidden` 1; `read_phrase` 1, 2, 4; `verify` 5-7; `ask_copies` 49; `reencrypt_offline` 3, 6, 7, 36-40; `break_glass` 2, 5, 24-27 (22).

Proof pending (MojoKata/MoolaKata:47100874252, job "mutate keys.n-1 (9 changes)", still running at 7:30 AM): `_normal` 2, 4-7; `BreakGlass.issue` 13; `BreakGlass.use` 5. All seven killed on the scratch copy; the same job holds `_hash` 3, 4, expected to survive (queued).

Queued:

- `moolakata.keys.breakglass.x__hash__mutmut_3`, `_4`: equivalent: the hash's prefix text: the hash is held only in memory and compared only with another made by the same function, so no outcome can differ.
- `moolakata.keys.cli.x_reencrypt_offline__mutmut_5`: remove: the prompt passed to `read_phrase` restates its default, word for word.
- `moolakata.keys.cli.x_break_glass__mutmut_4`: remove: `timeout=30` restates `host.client`'s default.

Proof: MojoKata/MoolaKata:47100874252, in progress at 7:30 AM (dispatched 5:57 AM; about an hour queued for runners): job "mutate keys.n-2 (24 changes)" done, killed 22, survived 2 (the two cli ones queued); job "mutate keys.n-1 (9 changes)" running since 6:59 AM. Every change was tried first against a scratch copy of the module (note 1; the unchanged copy passed): 29 killed, the 4 queued survived; the scratch copy is deleted.

Doubts:

- Pinning `break_glass`'s 30-second wait states a value no requirement names; it is there because `None` (wait forever) is a real difference. Drop it to a `mark:` if the owner would rather not pin it.
- The breakglass job running 30 minutes for 9 changes is long for a module whose tests take under a second. A change may be making a test somewhere hang (e.g. `use` 5 or `_normal` 4 with a test that waits for a code); its outcome will say.
