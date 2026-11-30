# Mutation testing

How an area's tests are measured by mutation (requirements S17.5.12), and what to do with what
it finds. Mutation covers the server's Python; the browser app's code has none
([F#690](https://github.com/MojoKata/MoolaKata/issues/690)). Coverage says a line ran; a mutation run says whether any test would notice if the
line were wrong. Its first runs found gaps behind 98% covered files, four bugs among them
(#368, #369, #374, #375), and test data that hid a change by giving the same answer either
way.

## The outcomes, by example

| Outcome | Meaning | What is done |
|---|---|---|
| 🎉 killed | a test noticed the change | nothing: the goal |
| ⏰ timeout | the change made the tests hang | counts as caught |
| 🙁 survived, a gap | the tests miss a real mistake | a test; a walk item if it shows a bug |
| 🙁 survived, an equivalent | the change alters no output | marked, listed, or the code rewritten |
| 🫥 no tests | no chosen test reaches the code | tests written, or the test map looked at |

The rules for each (REVIEW.md §11.8, *Each survivor* below):

1. **Killed** and **timeout** need nothing. A timeout is a change that left a loop running far
   longer than the tests take unchanged, and a bug like it would hang the tests in CI.
2. **A survivor that is a gap** gets a fast test, named for the rule it pins, with data that
   tells the change apart. A test that only catches the survivor, changing nothing the code
   does, is written without asking. One that shows the code is wrong is a bug: it gets an
   issue and goes to the area's walk, as does a test that would be slow.
3. **An equivalent** is marked `# pragma: no mutate` with its reason on the line above, only
   when every change on its statement is equivalent, since a mark silences them all.
   Otherwise it stays unmarked and is listed with the area's results (`record --equivalent`).
   Rewriting the code so the change can't exist is better than either. Equivalents left are
   named at the area's walk.
4. **No tests** is a gap wider than a survivor: nothing reaches the code. Tests are written
   for it; but on the CI baseline, a route module's *no tests* may be the map missing a test
   that reaches it another way (from a process the test starts), so it is looked at first.

Each sweep ends with no survivor unsettled in its area.

### Example 1: killed and survived

```python
# fees.py
def late_fee(balance: float, days_late: int) -> float:
    if days_late > 30:
        return balance * 0.05
    return 0.0

# test_fees.py
def test_late_fee():
    assert late_fee(1000, 45) == 50.0   # late: 5%
    assert late_fee(1000, 10) == 0.0    # not late: nothing
```

mutmut makes one small change at a time (a *mutant*) and runs the tests against each:

| # | Change | `late_fee(1000, 45)` | `late_fee(1000, 10)` | Outcome |
|---|---|---|---|---|
| 1 | `0.05` → `1.05` | 1050 ≠ 50: fails | 0 | 🎉 killed |
| 2 | `*` → `/` | 20000 ≠ 50: fails | 0 | 🎉 killed |
| 3 | `return 0.0` → `return 1.0` | 50 | 1 ≠ 0: fails | 🎉 killed |
| 4 | `> 30` → `>= 30` | 50 | 0 | 🙁 survived |
| 5 | `30` → `31` | 50 | 0 | 🙁 survived |

The function is fully covered, yet nothing checks where the 30-day line is: `>= 30` or `31`
typed by mistake would pass. The two survivors on one line are one gap, the bound, and a test
on each side of it catches both:

```python
    assert late_fee(1000, 30) == 0.0    # day 30: not late yet   (catches #4)
    assert late_fee(1000, 31) == 50.0   # day 31: late           (catches #5)
```

It pins what the code does and changes nothing, so it is written without asking. Had the
requirement said day 30 *is* late, the survivor would have shown a bug, for the walk.

### Example 2: no tests and timeout

```python
# fees.py
def waive(fee: float, reason: str) -> float:      # no test calls this
    if reason == "first-time":
        return 0.0
    return fee

def months_to_pay(balance: float, payment: float) -> int:
    months = 0
    while balance > 0:
        balance -= payment
        months += 1
    return months

# test_fees.py
def test_months_to_pay():
    assert months_to_pay(300, 100) == 3
```

| # | Change | What happens | Outcome |
|---|---|---|---|
| 1 | `"first-time"` → `"XXfirst-timeXX"` | no chosen test calls `waive` | 🫥 no tests |
| 2 | `return 0.0` → `return 1.0` | the same | 🫥 no tests |
| 3 | `balance -= payment` → `balance += payment` | the balance grows and the loop never ends | ⏰ timeout |
| 4 | `months += 1` → `months += 2` | 6 ≠ 3: fails | 🎉 killed |

*No tests*: mutmut doesn't run a test at all, since none reaches `waive`; its lines show as
missed on the coverage site too. *Timeout*: mutmut stops a change once the tests take far
longer than unchanged, and counts it as caught.

### Example 3: an equivalent survivor

```python
# loans.py
def remaining(balance: float, paid: float) -> float:
    left = balance - paid
    if left <= 0:
        return 0.0
    return left

# test_loans.py
def test_remaining():
    assert remaining(1000, 400) == 600.0   # still owed
    assert remaining(1000, 1000) == 0.0    # paid off exactly
    assert remaining(1000, 1200) == 0.0    # overpaid: never negative
```

| # | Change | Outcome |
|---|---|---|
| 1 | `<= 0` → `<= 1` | 🙁 survived, a gap: `assert remaining(1000, 999.5) == 0.5` catches it |
| 2 | `return 0.0` → `return 1.0` | 🎉 killed: the overpaid case gives 1 |
| 3 | `<= 0` → `< 0` | 🙁 survived, and no test can catch it |

Change 3 differs from the code only when `left` is exactly 0: the code returns `0.0` from the
`if`, the change skips it and returns `left`, which is `0.0` too. No output differs for any
input: it is equivalent, not a gap. A mark on the `if` would silence change 1 as well, which a
test catches, so the line stays unmarked and change 3 is listed as an equivalent. Better still,
`return max(balance - paid, 0.0)` gives the same answers with no `<=` to change.

## When

At the end of each area's hardening (a review walk's fix cycle), over the modules the area
owns, once its other tests are in; its first run is the CI baseline's (below), made before the
sweeps. Not in `web/check`: every test that reaches a function
runs once per change to it, so a run takes minutes to hours, not seconds.

## A run

```sh
web/dev.sh mutate run moolakata/valuation.py moolakata/ledger/lots.py moolakata/loans/
```

Modules are paths under `web/server/src`; a folder means every module in it. The command is
the mutation skill's script (`agents/skills/mutation/mutate.py`, its *Scripts* part) with this
project's config, `web/server/mutation.toml`, which holds what is MoolaKata's own: the paths,
the slow tests, the unfit list, the areas and the CI jobs' shape. It:

1. **Tests HEAD, in a worktree of it** (mutmut changes the code it tests, so never the
   checkout): `web/.dev/mutate/tree`, made afresh each run, its submodules worktrees of the
   checkout's own at the commits HEAD pins. It holds what the repository does, so a path a test
   reads reads as in the checkout; the code finds the root by its `web/VERSION`, from
   `web/server/mutants/src` as from `web/server/src`. A run refuses changes not committed to
   the modules it tests or the test files it chooses: commit them first. On CI there is no
   worktree: the runner's checkout is a clean throwaway tree, and mutmut runs in it.
2. **Installs the lock's `mutation` group** in the tree (mutmut, pinned and audited like any
   tool in `uv.lock`; `setup` never installs it), and unpacks the vendored browser libraries
   from their committed tarballs, as `setup` does: git ignores the unpacked ones, which tests
   read.
3. **Chooses the tests**: every fast test file that imports one of the modules, plus any named
   with `--tests` (a test that reaches a module only through the API is named that way). The
   generated worlds, the browser's tests and the audit's are never chosen: run once per
   change, a world takes hours, and a rule is pinned by a fast test. Nor are those on the
   unfit list (*Tests a run can't use*, below).
4. **Collects the tests in `mutants/`**, as mutmut's stats will: a file that fails to collect
   there and collects on the tree is dropped and named; one that fails on the tree too stops
   the run (*Tests a run can't use*).
5. **Writes mutmut's settings** in the tree and **runs it** with `--workers` (6 by default)
   from a fresh `mutants/` folder, so the map of which tests reach which function is built
   from the tests as they are (a rerun reusing the last map never tries tests added since).
   mutmut runs in its forkserver mode: its main process only imports and collects the tests,
   and every session (the stats, the clean run, each change) runs in a fork of it. In its fork
   mode the stats ran in the process every worker is forked from, and the workers inherited
   what the tests left there: the imports' thread pool, its thread gone in the fork, so an
   upload's job never ran.
   Before the changes, mutmut checks that one can fail the tests by making every changed
   function raise, so the tests call none as conftest loads (the records' mapping is a
   session fixture): pytest takes an error while conftest loads for a usage error, which
   mutmut takes for a broken command, and a job changing `store/mapping.py` never ran.
   Each change's tests run in one process, and a test's temporary folder goes when it passes
   (pytest keeps them otherwise, and a session over a well-tested module, a copy of the store
   each test, reaches a gigabyte: enough sessions filled a CI runner's disk).
6. **Watches its memory** as PSS (its workers rename themselves `mutmut: <change>`, and share
   pages) and stops the run past `--limit` (15 GB by default, inside the project's budget of
   about 20 GB; six workers peaked at 7 to 11 GB). A change's worker that writes more than `--worker-limit`
   of its own (3 GB by default, beyond the pages it shares with the process it was forked
   from) is stopped and the change counted killed: such a change keeps allocating, and before
   mutmut's time limit ended it, one grew a worker to 9.3 GB and stopped a whole run.
7. **Prints** the outcomes by file and the survivors by function, and writes each survivor's
   change (its diff, with the unchanged lines around it) to `web/.dev/mutate/survivors.txt`.
   Should mutmut's stats or its clean run fail on a test, the run drops it and runs mutmut
   again (*Tests a run can't use*).
   `web/dev.sh mutate summary` prints them again.

`--only <names or globs>` reruns chosen changes
(`moolakata.ledger.lots.x__consume__mutmut_*` for one function), still with a fresh map.

Each change ends in one of these:

| | Outcome | Meaning |
|---|---|---|
| 🎉 | killed | a test failed: the change is noticed |
| 🙁 | survived | every test passed with the change: a gap, or a change that alters nothing |
| 🫥 | no tests | no selected test reaches the function |
| ⏰ | timeout | far slower than the tests unchanged (usually a loop the change made endless); counts as caught |
| 🤔 | suspicious | ended some other way |
| 🔇 | skipped | mutmut was told not to run it |
| 🧙 | caught by type check | a type checker refused the change (not used here) |

In the tree's `web/server`, `.venv/bin/mutmut show <name>` prints one change and
`.venv/bin/mutmut browse` walks them all.

## The CI baseline

Every server module's run, side by side on GitHub's standard runners, started by hand: the
**mutate** workflow (`.github/workflows/mutate.yml`) in the repository's Actions tab, **Run
workflow** on `main`. Its inputs: the areas (globs, every one by default), the code lines per
job (1000), whether to run modules whose settled run is current too (no), the jobs at once
(14 of the account's 20, leaving room for pull requests' checks), and the jobs to run, by name
(every one; a name only runs an earlier run's job again, which the same tree's plan names the
same, and a split job's part runs its whole job again), or instead the earlier runs whose unrun
changes to run (`rest`).

1. **The test map** (6 jobs): the fast tests run once under coverage, each test's setup, call
   and teardown measured in a context named by its file (the skill's `mutation_testmap`
   plugin, through `web/dev.sh mutate testrun`); `mutate testmap` combines the parts into `map.json`, each
   module's reaching test files. A route module is reached through HTTP, not imported, so the
   files importing it are not enough; `run --map` takes both.
2. **The plan**: first the preflight (below) collects every test file a job may use in
   `mutants/`, and a file that fails to collect fails the run there. Then `mutate plan` packs each area's modules into jobs of about the size, the
   largest first (a module larger than the size is a job of its own), as the coverage site
   draws its areas, leaving out the modules whose settled run is current. Then, so that one
   large module doesn't set the run's length, it makes the jobs' changes in the checkout (mutmut's
   own generation, no test run) and splits each job of more changes than its share (the run's
   changes over the jobs at once, and never under 500) into jobs that each run some of them,
   dealt out so one function's are spread (`loans-1.r0-1`, …: round 0 of its rest, which a
   later `rest` round follows). A job's time follows its changes' count more than mutmut's
   estimates: on the first baseline's runs a change took 10 to 40 seconds of a worker, mostly
   its own test session, so the share is counted in changes. A job no test file reaches is
   never split.
3. **The jobs**: each runs `mutate run <modules> --map map.json --workers 4 --limit 12` (a
   split job's with `--only-file`, its changes; a runner has 4 CPUs and 16 GB), in the
   runner's own checkout, and stops it
   at 5½ hours, before the runner's 6; mutmut saves each outcome as it comes, so what it
   finished is kept, and the rest counts as not run.
   `mutate export` keeps the outcomes, the survivors and the log as the job's artifact
   (`mutation-<area>-<n>`, 90 days).

Then, on this machine:

```sh
web/dev.sh mutate gather <run id>...    # gh run download; one record per area (owner/repo:id for a fork's run)
```

`gather` downloads each run's artifacts to `web/.dev/mutate-ci/<run>`, prints each area's
outcomes, records its first run as `docs/hardening/mutation/baseline-<area>.json` (as `record
--first` does) and its survivors as `docs/hardening/mutation/survivors/<area>.json`: one
change a line, with its module, function, line and the lines it removed and added, in the
module's order (`--no-record` writes them to `web/.dev/mutate-results/baseline/` instead). A
job stopped by its time limit exports its survivors' diffs from its mutants, since it never
reached its summary; for runs exported before that, `gather` makes the missing diffs again
from mutmut's own mutants of the checkout (no test runs: the same code and the same mutmut
name the same changes), for each module whose code is still what the runs mutated. A line is
where the change's unchanged and removed lines are found once in its function, else empty.
The records and the survivors are committed; the area's sweep settles its record with `record baseline-<area> --pr N`
after a full run of its modules. A job that ran out of time leaves changes not run, and the
`rest` input runs them: given the runs (as `gather` takes them), `mutate plan --rest` splits
each job's unrun changes into jobs (`auth-1.r1-1`, …, round 1) that run only those (`run
--only-file`); with the `jobs` input too, only those jobs' (another's may be under way). mutmut runs the quickest changes first, so those left are the slowest, each at
least the slowest one reached; its estimate is a change's worst case (every test run, as for a
survivor), and a job is given twice what 240 minutes of 4 workers allows at that, since a killed
change stops at its first failing test; and, since an estimate is the tests' time alone, no
more than half what the slowest job of the round that left them finished in its time (the first
run's job, then each round's). More time per job isn't to be had (a runner stops at
6 hours). `gather` with every run
takes each change's outcome from whichever job finished it; a round that leaves some unrun again
is followed by another, numbered after it. A job stopped before its
first change (the memory limit, or a test failing on the tree too) is run again by name, with the
`jobs` input, once the cause is fixed; `gather <first run> <rerun>` takes a later run's job over
the earlier one's, and records no area with a job that ran nothing. A fix's run, or a sweep's
once its fixes have changed code its run already settled, takes the `changed` input instead: a
commit, and `mutate plan --changed` makes the changed modules' mutants and keeps those on the
lines written since it (every line a change takes away among them), in jobs of about 100
changes by area (`ledger.c-1`, …) that run only those. A module no test file
reaches (one run only as a subprocess, where coverage doesn't follow) has nothing to run: its
job says so, and `gather` names it for the area's sweep.

Each record keeps every module's content as the runs mutated it (`first_content`, git blob
ids from each run's commit); `gather` records no area whose modules two runs saw differently,
since their outcomes don't add up. `web/dev.sh mutate stale` names the modules changed since
their latest run, which a step's pull request lists (REVIEW.md §11.8), and the hardening page
marks them *baseline, changed since*.

`web/dev.sh mutate baseline` runs the whole loop (start the workflow, wait, `rest` rounds until
nothing is left unrun, then `gather`), and picks up where it stopped. `mutation-baseline.md` is
the procedure step by step, what the first baseline ran into and how each was settled, and how
to make it again, whole or in part.

A pull request that changes the workflow or these tools runs a trial on two small modules,
`duration.py` and `ui/tokens.py` (which no test file imports), with a share small enough (2
jobs at once, at least 20 changes a job) that one of them is split, so the whole chain is
checked before it is merged.

## Tests a run can't use

Some tests fail under mutmut alone: they read a module's source (mutmut runs its rewrite), read a
file the run's tree lacks (one git ignores, or made outside the tests), or start processes that
inherit mutmut's environment. mutmut's stats run every test of a job in one session that stops at
its first failure, so one such test leaves the job nothing run: `test_dev_sh.py`, reading
`web/pins` as it collected, stopped 43 jobs of a run, about 35 minutes each. The skill's rule
(*Tests a run can't use*) is the script's:

1. Before mutmut starts, a run collects its test files in `mutants/` as the stats do (mutmut's
   stats mode, `mutants/`' code ahead of the installed one, the tree's Python and the run's
   pytest arguments), going on past an error, so every such file is found.
2. When mutmut's stats or its clean run fail because a test fails, the run runs every test in
   `mutants/` in that mode, going on past a failure, so every such test is found.
3. Each that failed runs once on the checkout's tree. If it passes there, mutmut is to blame:
   the run drops it (a file, or the one test deselected by its id) and goes on, running
   mutmut again without it. If it fails there too, it is a real failure, and the run stops.
4. Each drop is printed with its error in brief (the test file's line and the exception) and
   an entry suggested for the unfit list, `[unfit]` in `web/server/mutation.toml`, with a
   guess at its kind. The drops are kept as `dropped.txt` in a job's artifact, and `gather` and
   `record` list them in the area's record as `dropped`: each test, its kind, and the job and
   run that dropped it (a run here, `local`).
5. Whoever ran the run settles each drop (for a CI run, whoever records it): the test goes on
   the unfit list with its real reason, or it changes so it no longer depends on mutmut
   (reading a module's source from the tree, say). The test is never deleted, nor what it
   checks weakened. A record is committed only with its `dropped` empty, which
   `test_mutate.py` checks of every committed record (one written before drops were recorded
   lists none).

A file on the unfit list is never a run's test; a test listed by its id is deselected.

## The preflight

```sh
web/dev.sh mutate preflight [<module>...]
```

makes the tree as a run does and collects there, in `mutants/`, as above, every test file a job
may use (the fast tests, not those on the unfit list), with the named modules' changes made
first (none by default: the code as it is). It names each file that fails to collect, as one a
run drops or one that fails on the tree too, with its error, and exits non-zero if there is any.
Like a run, it refuses test files changed and not committed. It takes about 15 seconds once the
tree's environment is installed. It runs:

1. In the **mutate** workflow's plan job, before the jobs are planned, so a test that can't
   collect fails the run before any job starts.
2. In the checks (`check.yml`), as the **mutation preflight** job, on a pull request that
   changes the server's tests, the mutation tools (the `agents` submodule, which holds the
   skill's script, `mutation.toml`, `dev/mutate.py`), the mutate or check workflow, or what the
   run's tree is made from (the server's `pyproject.toml` and `uv.lock`, `paths.py`,
   `dev.sh`), and on every push to `main`.
3. By hand, before starting the workflow.

## Checking one change by hand

```sh
web/dev.sh mutate check moolakata.ledger.performance.x_twr__mutmut_6 tests/test_figures.py
```

runs one test file against one change in the last run's tree, with the changed code ahead of
the installed one (without that, the original code is imported and every change seems to
survive), and says whether it was caught. It copies the test file in from the checkout first,
so a test just written can be tried before it is committed.

## Each survivor

Read every survivor, by function and line, and settle it one of three ways:

1. **A test.** Most survivors are a rule no test states, or test data that hides the change
   (a return of 21% over two steps came out 21% with the first step skipped, too). Write a
   fast test, plain values where the code allows, named for the rule it pins, with data that
   tells the change apart: a value exactly on a bound, two parts of different sizes, a
   rounding remainder.
2. **A change to the code.** A survivor on code that can't matter (a line never reached, a
   parameter never read, a guard that restates another) is a reason to remove the code, not
   to mark it. A survivor in a data shape nothing makes is a reason to make the shape
   impossible (#375: a lot without its transaction).
3. **A mark**, only when no output can differ, said on the line above:

   ```python
   # Ids are unique, so the first four decide: no sort key changes the order.
   events.sort(key=lambda e: e[:4])  # pragma: no mutate
   ```

   mutmut honours a mark only at the end of a statement's first line, never inside brackets,
   and a statement spread over lines takes `# pragma: no mutate start` and `# pragma: no
   mutate end` around it. A mark silences every change on its statement, the caught ones
   too: where a statement's other changes are caught, leave it unmarked and list its
   equivalents with the area's results instead.

Three kinds of survivor are settled the same way every time:

- **An access check that restates the session's scoping** (an `editable` that refuses another
  user's record or a deleted one, when the caller's access view already hides both) is kept
  as a second guard and tested directly, with an unscoped session (`db.read(unscoped=...)`)
  where only the check stands between the caller and the row. Never removed or marked: should
  the scoping ever slip, it is what still refuses.
- **A filter the access view also applies** (`X.deleted == false()`, an owner's id, in a
  query run in the caller's session) is kept, so the query states the rows it wants whatever
  session runs it (server work reads unscoped), and its survivor is listed as an equivalent.
  Never removed or marked.
- **Code run only at import** (a class body's field built by a call, a module constant) can't
  be changed in force: mutmut's workers fork from a process that has already imported it. Its
  result gets a test, and the code a mark saying so, the one mark for code whose output can
  differ.

A survivor that shows a wrong answer is a bug: it gets its issue, and a test that fails on the
code as it was.

## The record

Each area's runs are kept in `docs/hardening/mutation/<name>.json`, for the hardening page
(requirements S17.5.8.6):

```sh
web/dev.sh mutate record taxes --first                           # after the area's first run
web/dev.sh mutate record taxes --pr 38 --found '#411' --equivalent 3   # after the settling run
```

`--from <dir>...` reads the run from directories `export` wrote (a CI job's artifacts)
instead of the last run here.

`--first` keeps the first run's outcomes, in total and by file, and its modules. The second,
after a full run once every survivor is settled (not an `--only` rerun, which holds only the
changes it reran), keeps that run's outcomes and any module it ran that the first skipped as
current, the pull request it is settled in, the review ids
of the bugs it found, the equivalents left, and each module's content as git names it. Both
runs' records list the tests the run dropped (`dropped`), settled before the record is
committed. A
module whose content on `main` differs from it has changed since its run, and its area's
mutation counts as needing another. The records are committed with the area's work.

The area's pull request also carries the run: the outcomes by file, the survivors by function
with what was done about each, a table of what is done and what is left (nothing, at the end),
and the equivalents left unmarked. Each issue it closes names its commit.
