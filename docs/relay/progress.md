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
