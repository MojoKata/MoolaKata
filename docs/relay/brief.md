# Relay brief: settling mutation survivors, lane 1

Temporary: `docs/relay/` is deleted before this lane's pull request opens. Read this whole
brief, then `docs/relay/progress.md`, then your batch file. Nothing else from earlier agents.

## Goal

H1.29 (#644), the hardening sweep's mutation round. The round's full run left survivors: changes
to the server's code that no test notices (`docs/mutation-testing.md`; the `mutation` skill,
*Settling a survivor*, read it). Five lanes settle the survivors of the areas that ran completely
or nearly so, overnight, while the owner is away; their questions wait for the owner's walk in
the morning. This lane: areas projections, education, assets, giving, loans, options, branch `h1-29-lane-1`, proofs on `donclaudio777/MoolaKata`.

Batches are whole functions, about 40 survivors each, a function with more being a batch of its
own. Your batch is `docs/relay/batch-N.txt` (one survivor a line: name, module, function, line,
the lines it removed and added) and its bare names in `batch-N.names`. Its first lines name
where its items came from. The code at the head of `h1-29-lane-1` is the code they were taken from
(the round's records; `docs/hardening/mutation/survivors/`).

## The rule

For each survivor exactly one outcome:

1. **killed**: a fast test now catches it, shown by the batch's proof (below).
2. **standing**: one of the three kinds `docs/mutation-testing.md` (*Each survivor*) settles the
   same way every time, applied as written there: an access check restating the session's
   scoping (tested with an unscoped session: then it is **killed**), a filter the access view
   also applies (kept, listed as an **equivalent**: name it with "standing: filter"), code run only
   at import (its result tested, the code marked `# pragma: no mutate` with the reason on the
   line above: the only mark you may add).
3. **queued**: anything that is the owner's to decide, changing nothing for it: removing code
   (a line never reached, a parameter never read, a guard restating another), making a data
   shape impossible, any other mark, an equivalent (no output can differ) left unmarked, a test
   that would be slow (over about a second), a function reached only through a started process.
   One line each saying why, with the kind in front (`remove:`, `shape:`, `mark:`, `equivalent:`,
   `slow:`, `process:`).
4. **bug**: the survivor shows the code gives a wrong answer. Change no code. Write the test that
   states the right answer, marked `@pytest.mark.xfail(strict=True, reason="mutation bug: <what>")`
   so it fails on the code as it is, and queue it as `bug:` with what's wrong and the test's name.
   The coordinator files the issue.
5. **still left**: a test was written and the proof still shows it surviving, or you couldn't
   find a test in reason: one line each with why.

Hints:

- One test per rule, not per survivor: a test asserting a function's whole result (a table, a
  refusal's code and text, every field of a record) often kills dozens. Name tests for the rule
  they pin.
- Data that tells the change apart: a value exactly on a bound, two parts of different sizes, a
  rounding remainder, an empty and a one-item list, None beside a value.
- Survivors in log lines' or messages' wording: assert the text where the text is behaviour (an
  error a user sees, a refusal's message); for log or debug text nobody reads, queue it as
  `equivalent:` ("log text") rather than pinning wording.
- Try a test against one change before the proof:
  `web/dev.sh mutate check <name> tests/<file>.py` (seconds; prints killed or survived). If it needs a local run first, or takes more than a few minutes, skip it and rely on the proof.
- A survivor whose function is in `dropped` of its area's `docs/hardening/mutation/baseline-<area>.json`
  may be a dropped test's to catch: check with `mutate check` before writing a new test.

## What you may change

- **Only** test files under `web/server/tests/` (the existing file for the module first; a new
  file only when none fits, named `test_<module>.py` beside its peers), `docs/relay/progress.md`,
  and, for the standing import-time kind only, a `# pragma: no mutate` mark with its reason
  comment in `web/server/src/`. Nothing else in `src/`, not even for a moment to try something.
- Keep the project's test conventions (`web/server/tests/conftest.py`, its fixtures and worlds;
  CLAUDE.md, *Code comments*): fast, isolated, no hard waits or sleeps, plain values where the
  code allows, comments saying why and citing requirement ids where a rule comes from one.
- No new dependencies, no change to `mutation.toml`, workflows, the records or the survivors.

## Checks before you commit (all must pass)

1. Each touched test file run whole:
   `cd web/server && ../dev.sh uv run --frozen pytest -q -n 2 <files>` (never more
   than 2 workers: the machine is shared).
2. No duplicate top-level test names in a touched file:
   `grep -hoE '^(async )?def test_\w+' <file> | sort | uniq -d` prints nothing.
3. `cd web/server && ../dev.sh uv run --frozen ruff format <files> && ../dev.sh uv run --frozen ruff check <files>`;
   if it reformats, run 1 again.
4. **The proof**, the batch's own check, in CI: commit your tests (step 1 below), then push the
   branch to the lane's proof repository and run the proof helper, as a background command
   whose own completion you wait for (never a loop over the process list):
   ```sh
   git push git@github.com:donclaudio777/MoolaKata.git HEAD:h1-29-lane-1        # -c protocol.version=0 if it hangs; fast-forward only, never force
   python3 /tmp/claude-1000/-home-dev-kata-MoolaKata/0b56cdc9-27c1-47be-b3ed-eb9c4ac1977f/scratchpad/lanes/prove.py donclaudio777/MoolaKata h1-29-lane-1 docs/relay/batch-N.names
   ```
   It takes 30 to 60 minutes (CI's test map and mutmut's setup) and prints each change's outcome
   and the counts. Every survivor you count **killed** must show killed (or timeout). If some you
   expected to kill still survive, you may add tests and prove once more; after that they are
   **still left**. If the run fails (not the outcomes: the run), report it with the run's id and
   stop.

## Commit and report

1. Commit on `h1-29-lane-1` (never another branch, never amend or rebase, never push anywhere but
   `donclaudio777/MoolaKata` `h1-29-lane-1` as above), with only your files. Message: the rule the tests pin, as it is
   now (e.g. "A wedding plan's date is its person's wedding, and none without a person"), then a
   blank line, `H1.29 (#644), lane 1 batch N`, a blank line, and
   `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Let git sign it (never set user.*,
   never --no-gpg-sign or commit.gpgsign=false); if signing fails, stop and report.
2. Append to `docs/relay/progress.md`, under `## Batch N`: the files you touched; the counts
   (killed, standing, queued, bug, still left; they sum to the batch's size); each standing,
   queued, bug and still-left item's name and its one line; the proof's run (`donclaudio777/MoolaKata:<id>`) and its
   counts; then your doubts for the coordinator. Commit that too (same message style, subject
   "Lane 1 batch N: progress"), and push it to `donclaudio777/MoolaKata` `h1-29-lane-1`.
3. Your final message to the coordinator: the commit hashes, the counts, the proof run, the
   doubts. Short; the progress file holds the detail.

The machine is shared. Leave no process running when you finish.
