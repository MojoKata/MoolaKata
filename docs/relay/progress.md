# Relay progress: settling mutation survivors, lane 13

Lane 5's batches 33 to 35 (docs/relay/batch-N.txt, keeping lane 5's numbers), split off on Dec 3 to run alongside it: area receipts (`receipts/reading.py`, `receipts/retention.py`), whole functions of about 40 survivors, from the round's starting records (PR #704). Branched from main 53667d31 (the speed fix). Its tests go in test files of its own (lane 5 keeps `test_receipts_edges.py` and `test_reading.py`; lane 10 has its own), so the branches merge cleanly. One agent at a time; the coordinator checks each batch before the next starts. Proofs on donclaudio777/MoolaKata.

## Batch 33

Files: `web/server/tests/test_reading_one.py` (new: lane 13's own; `test_reading_edges.py` exists
on main but was left alone so no other lane's later batch meets this one in it).

Counts (45): killed 38, standing 0, queued 7, bug 0, still left 0.

Killed: `xǁReaderǁread_one__mutmut_16`, `_17` (S9.8.4.1: a receipt a stopped server left
*Reading…* is read when it comes round again); `_52`–`_61`, `_153`–`_162` (S12.6: its owner's
streams are told `("receipt", {"id": rid})`, to the owner alone, as the reading starts (before
the file is read, the row already *reading*) and again once it is read); `_38`, `_69`, `_70`,
`_73`, `_81` (S9.8.4.2, S1.3.3.2: the worker reads the receipt's own bytes, of its type, as its
owner's file, a receipt with its total checked, a statement with a statement's pages and time);
`_91`–`_93` (S9.5: one the upload couldn't draw is drawn from the same bytes, type and owner);
`_45` (one the upload drew is never drawn again); `_110` (a picture put on it while it was read,
by another reading of it, is kept, not drawn over); `_122`, `_123`, `_130`, `_131`, `_140`,
`_141` (how it was read and by what, `readMethod` and `readEngine`, kept on a receipt and on a
statement).

Queued:

- `moolakata.receipts.reading.xǁReaderǁread_one__mutmut_3`: equivalent: unread text: the
  `unscoped=` reason.
- `moolakata.receipts.reading.xǁReaderǁread_one__mutmut_4`: equivalent: unread text, as `_3`.
- `moolakata.receipts.reading.xǁReaderǁread_one__mutmut_103`: equivalent: unread text, as `_3`.
- `moolakata.receipts.reading.xǁReaderǁread_one__mutmut_104`: equivalent: unread text, as `_3`.
- `moolakata.receipts.reading.xǁReaderǁread_one__mutmut_98`: equivalent: a file that can't be
  opened is tagged `"error"`, but the tag is never compared: anything but `"ok"` is a failure,
  read for its reason alone, so any other tag fails the receipt alike.
- `moolakata.receipts.reading.xǁReaderǁread_one__mutmut_99`: equivalent: the same tag (`_98`).
- `moolakata.receipts.reading.xǁReaderǁread_one__mutmut_101`: remove: `Reader.last_run` is set
  here and in `__init__` and read nowhere (server, UI or tests), so it could go.

Proof: `donclaudio777/MoolaKata:47076571917`, run success, killed 38, survived 7 (the seven
queued). Local tries (a scratch copy of the package with `web/VERSION`, `docs` and `web/ui`
linked; the unchanged copy passed first; deleted after) gave the same 38 and 7.

Stubbed at a boundary (note 6): the worker process's `read` (a function recording what it is
asked and answering lines), the quick worker's `parsing.thumbnail` (installed after the upload,
recording and drawing a fixed picture), and `server.events.publish` (recording, as
`test_categories.py` and `test_watchlist_quotes.py` do). Receipts, their files, accounts and
rows are real, through uploads and test sessions.

Doubts:

- Bug beside the batch (no survivor's outcome, so not counted): a receipt the upload couldn't
  draw that is pruned while it is read gets a picture of its pruned file back: the draw runs on
  the bytes read before the prune, and `r.thumbnail is None` (which pruning sets) lets it on.
  Pruning clears the picture with the file (`mark_pruned`, S14.10.5). Test:
  `test_a_receipt_pruned_while_it_was_read_is_not_drawn`, xfail strict. For the coordinator to
  file, or drop if the owner reads S14.10.5 otherwise.
- `_110`'s kill rests on two readings of one receipt overlapping (Read again while it is read,
  with two jobs at a time: the second picks it up as *reading*); nothing else writes a picture
  between the two transactions. The test writes the first reading's picture from inside the
  stubbed read.
- `_52`–`_61`, `_153`–`_162`: the event's data, `{"id": rid}`, is read by no screen (the UI
  bumps on the kind alone), but it goes out on the stream, as other lanes' publish kills pin
  theirs; the owner may prefer the data queued as unread.

## Batch 34

Files: `web/server/tests/test_reading_one.py` (lane 13's own; its docstring widened to the
saved reading; batch 33's pruned-while-read xfail now cites #745).

Counts (36): killed 21, standing 0, queued 15, bug 0, still left 0.

Killed: `x__not_before__mutmut_2`, `_3`, `_4`, `_6`, `_7`, `_8`, `x_save_reading__mutmut_4`,
`_7` (S9.8.1: a date on a receipt before the first of its owner's accounts opened is not its
date; another owner's earlier account, and an account with no opening date, set no bound);
`x__payees__mutmut_5`, `_7`, `_8` (S9.8.2.5.3: of payees a merchant names equally, the most
used, the first by name among as many); `x__payees__mutmut_16`, `_17` (a deleted account's or a
deleted transaction's payee names nothing); `x_save_reading__mutmut_47` (a receipt with no
amount on it is read, its amount none); `x_is_statement__mutmut_5`, `_6`, `_7` (S1.3.3: a
statement is a receipt kept on an account, while kept there: not another receipt's link, not a
transaction's, not one taken off); `x_kept_unread__mutmut_4`, `_10`, `_11`, `_12` (S1.3.3.6:
kept without the reader, its method the one given, `text` when none is).

Queued:

- `moolakata.receipts.reading.x__not_before__mutmut_5`: equivalent: dropping `openingDate IS
  NOT NULL` changes nothing, as `min` leaves nulls out.
- `moolakata.receipts.reading.x__payees__mutmut_2`: equivalent: SQLAlchemy's `count(None)` is
  `count(*)`, the same as `count(id)` (an id is never null).
- `moolakata.receipts.reading.x__payees__mutmut_21`: equivalent: the join's condition left out
  is inferred from Transaction's one foreign key to Account: the same SQL (compiled and seen).
- `moolakata.receipts.reading.x__payees__mutmut_23`: equivalent: as `_21`.
- `moolakata.receipts.reading.x__payees__mutmut_18`: remove: `payee IS NOT NULL` restates
  `payee != ''`, which already leaves a null payee out.
- `moolakata.receipts.reading.x__payees__mutmut_19`: equivalent: a `""` payee let into the list
  is never matched (`known_payee` skips a name with no words); a blank payee is saved as none.
- `moolakata.receipts.reading.x__payees__mutmut_30`: equivalent: as `_19`.
- `moolakata.receipts.reading.x__payees__mutmut_6`: equivalent: `ORDER BY count DESC, NULL`:
  SQLite's sorter keeps the GROUP BY's payee order among ties, which is the tiebreak's order
  (tried in sqlite3 with ties inserted in every order); only an engine change could tell it.
- `moolakata.receipts.reading.x_save_reading__mutmut_38`: remove: `r.filled or "[]"`'s
  fallback is never taken: `filled` is NOT NULL, `'[]'` by default, always written as a list.
- `moolakata.receipts.reading.x_save_reading__mutmut_86`: remove: `""` in `(None, "")` is never
  met: a receipt's date, amount and payee are none when blank (the save strips a blank to none,
  R3.11).
- `moolakata.receipts.reading.x_save_reading__mutmut_98`: equivalent: `Decimal(v)` of an amount
  the parser already gives as a `Decimal` (`parser.amounts`); the conversion could go.
- `moolakata.receipts.reading.x_save_reading__mutmut_102`: equivalent: as `_98`.
- `moolakata.receipts.reading.x_save_reading__mutmut_103`: equivalent: as `_98`.
- `moolakata.receipts.reading.x_index__mutmut_7`: equivalent: SQLite's table and column names
  are the same in any case, quoted or not (the search table is SQLite FTS5).
- `moolakata.receipts.reading.x_index__mutmut_19`: equivalent: as `_7`.

Proof: `donclaudio777/MoolaKata:47087536625`, run success, killed 21, survived 15 (the fifteen
queued). Local tries (a scratch copy of the package, `web/VERSION`, `docs` and `web/ui` linked;
the unchanged copy passed first; deleted after) gave the same.

Stubbed at a boundary: nothing; accounts, transactions, receipts and links are real, through
the API and `receipts.attach_account` / `link` / `unlink`; `save_reading`, `is_statement` and
`kept_unread` are called directly.

Doubts:

- `x__payees__mutmut_6` is queued equivalent on SQLite's sorter behaviour rather than on the
  query's meaning: without the name tiebreak, the order among ties is the engine's to choose.
  The owner may prefer it marked or left as is.
- The proof ran on efd5abef; the #745 citation (97d12e3c) changes only an xfail's reason text.

## Batch 35

Files: `web/server/tests/test_retention_records.py` (new: lane 13's own, beside
`test_retention.py`, which was left alone so no other lane's batch meets this one in it), and
`web/server/tests/test_reading_one.py` (lane 13's own; its docstring widened to search and
reading turned on).

Counts (38): killed 21, standing 0, queued 15, bug 0, still left 2.

Killed: `x_search__mutmut_6`, `_7`, `_9` (a search finds every word of its query, quoted or
not, a quote left open too; a word is left out only when it is quotes alone: `XX` is a word);
`x_turned_on__mutmut_3` (S9.8.4.1, S9.8.7: reading turned on queues what came in while off in
the order it came, not its ids'); `x__deleted__mutmut_12`, `_16` (schema.md §6.2, S14.10.2: a
deleted account's statement ends at its deletion when the account was open, at its close when
that came first); `x__transaction__mutmut_10`, `_12` (a deleted buy, its lot gone with it,
ended on its date, not at its deletion nor left open); `_34`, `_35` (a transfer of shares in,
with no transfer pair and a category, has no period: kept for ever); `_37`, `_40`–`_46`, `_48`,
`_60`, `_61` (S14.10.2: a split transaction's period is the longest of its live splits',
named by that split's category; a split taken off and another transaction's splits count for
nothing).

Queued:

- `moolakata.receipts.reading.x_search__mutmut_8`: equivalent: a word of quotes alone let in
  becomes an empty phrase `""`, which SQLite FTS5 matches as nothing alone and ignores beside
  other words (tried): the same ids either way.
- `moolakata.receipts.reading.x_search__mutmut_20`: equivalent: SQLite's table and column
  names are the same in any case (as batch 34's `x_index__mutmut_7`).
- `moolakata.receipts.reading.x_turned_on__mutmut_14`: remove: `read_again`'s `s` is never
  read; the parameter could go.
- `moolakata.receipts.retention.xǁContextǁyears__mutmut_3`: remove: `if category_id else None`
  restates `dict.get(None)`, which is None (no category's id is None).
- `moolakata.receipts.retention.xǁContextǁyears__mutmut_6`: shape: categories have two levels
  (the category save refuses a third, `parent-invalid`), so the walk up takes at most one step
  and the `seen < 5` bound is never met; the loop could be an `if`.
- `moolakata.receipts.retention.xǁContextǁyears__mutmut_12`: shape: as `_6`.
- `moolakata.receipts.retention.xǁContextǁyears__mutmut_13`: shape: as `_6`.
- `moolakata.receipts.retention.xǁContextǁyears__mutmut_16`: shape: as `_6` (endless only on a
  cycle of parents, which two levels rule out).
- `moolakata.receipts.retention.xǁContextǁyears__mutmut_17`: shape: as `_6`.
- `moolakata.receipts.retention.xǁContextǁlot_ends__mutmut_15`: equivalent: an open lot's
  entry is overwritten with None just after, and a disposal with no lot writes a `None` key no
  caller asks for (a Lot's id is never None).
- `moolakata.receipts.retention.xǁContextǁlot_ends__mutmut_23`: equivalent: the replay sorts
  its events by date, so a lot's disposals come in sale order and the last is the latest: the
  running `max` and the last sale agree.
- `moolakata.receipts.retention.x__transaction__mutmut_2`: equivalent: unread text: a missing
  transaction's category name; its period none makes every caller keep the file for ever
  before a name is read.
- `moolakata.receipts.retention.x__transaction__mutmut_36`: equivalent: unread text, as `_2`
  (a transfer's).
- `moolakata.receipts.retention.x__transaction__mutmut_54`: equivalent: unread text, as `_2`
  (an uncategorised split or transaction's).
- `moolakata.receipts.retention.x__transaction__mutmut_63`: remove: `name or ""` is never
  taken: a period comes only with its category's name, which the save refuses blank.

Still left:

- `moolakata.receipts.retention.x__transaction__mutmut_57`: among splits kept equally long,
  the category named is the first split by id (random); the change names the last by name. No
  rule says which a tie names (S14.10.2), so a test would pin an order nothing states: the
  owner's to name a tie's rule (the first by name, say), then a test.
- `moolakata.receipts.retention.x__transaction__mutmut_59`: as `_57`.

Proof: `MojoKata/MoolaKata:47099901116` (commit 3cd54d9c), run success, killed 21, survived 17
(the fifteen queued and the two still left). Local tries (a scratch copy of the package,
`web/VERSION`, `docs` and `web/ui` linked; the unchanged copy passed first; deleted after) gave
the same.

Stubbed at a boundary: nothing. Accounts, transactions, splits, receipts and links are real,
through the API; set directly in the database: categories' periods, a split taken off
(`mark_deleted`), receipts' `createdAt` (to order them against their ids), `readReceipts` off,
a statement's account link (`receipts.attach_account`) and accounts deleted (`mark_deleted`,
as `test_retention.py` does); `search`, `turned_on` and `retention` are called directly.

Doubts:

- `_57`/`_59` are counted still left rather than queued: no queue kind fits a rule the
  requirements don't state. `retention()`'s own `max(found, key=…)` over links has the same
  tie.
- The split test sets the longest period after reading the splits' order (ids are random), so
  it kills `_60` and `_61` on every run rather than half of them.
- The proof ran on MojoKata/MoolaKata (the coordinator's instruction); the branch is also on
  donclaudio777.
