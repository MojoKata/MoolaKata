# Mutation testing

How the server's tests are measured by mutation (requirements S17.5.12). Coverage says a line
ran; a mutation run says whether any test would notice if the line were wrong. Mutation covers
the server's Python; the browser app's code has none
([F#690](https://github.com/MojoKata/MoolaKata/issues/690)). Its first runs found gaps behind
98% covered files, four bugs among them (#368, #369, #374, #375), and test data that hid a
change by giving the same answer either way.

The process is the shared `mutation` skill's
([`agents/skills/mutation/SKILL.md`](../agents/skills/mutation/SKILL.md)): the outcomes, the
runs, the baseline and its records, tests a run can't use, staleness, how a survivor is
settled and who decides, the bulk round, its report and when an area is done. This document
holds what is MoolaKata's own: its commands (`web/dev.sh mutate`, the skill's script with this
project's config, `web/server/mutation.toml`), where its records live, its areas, and the
cases it always settles one way.

## The outcomes, by example

What follows each outcome, and how a survivor is settled, is the skill's (*The outcomes*,
*Settling a survivor*); the outcomes as a run here prints them are under *A run*. Three
examples show them on small code.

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
requirement said day 30 *is* late, the survivor would have shown a bug, for the round's walk.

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

In bulk rounds (the skill's *The bulk round*), never at the end of each pull request. An
area's sweep (REVIEW.md §11.6) fixes its findings and coverage; its mutation work joins the
next round. The areas are the coverage site's, as `mutation.toml` maps modules to them.
Between rounds, a fix's run takes only the lines it changed (`plan --changed`, *The CI
baseline*). The first round starts from the CI baseline (below). Not in
`web/check`: every test that reaches a function runs once per change to it, so a run takes
minutes to hours, not seconds.

A round here:

1. **The full run**: `web/dev.sh mutate baseline` (*The CI baseline*) over every area whose
   record isn't current (the plan leaves out modules whose settled run is current), with its
   `rest` rounds (`mutate plan --rest`) until nothing is unrun, then `gather`, which records
   each area's run as `docs/hardening/mutation/baseline-<area>.json` and its survivors in
   `docs/hardening/mutation/survivors/`. A fork's run (`--repo`, `--ref`) may take the fork's
   20 jobs at once; on MojoKata/MoolaKata, 14. These starting records land in a pull request
   of their own, the records and the survivors and nothing else, merged before any lane
   starts.
2. **The lanes**: each batch is proven by `web/dev.sh mutate run <its modules> --only-file
   <the batch's names>`, a fresh map, or on CI by the workflow's `changes` input (*The CI
   baseline*), and queues its questions in the relay's progress file.
3. **The walk**: one, once every lane is done.
4. **The final round's pull requests**: groups of the coverage site's areas, a large area
   alone, each with its areas' lane tests and answers. Each lists the modules it makes stale
   (`web/dev.sh mutate stale`).
5. **The closing run**: once they all merge, the same loop on `main` over the round's areas.
   One closing pull request records each area's settled run from it, with the closing pull
   request's number (*The record*), and settles the survivors it still finds. It may change
   code and tests: a leftover that needs the code changed is asked in a short walk thru and
   changed there, without running again. Its record names each module it changes as stale on
   purpose, with why, and those modules join the next round.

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
   about 20 GB; six workers peaked at 7 to 11 GB). A change's worker that writes more than its
   own limit (beyond the pages it shares with the process it was forked from) is stopped, so it
   can't stop the whole run (one grew a worker to 9.3 GB before mutmut's time limit ended it),
   and the change counts not run, never killed: its worker's growth stopped it, not a test (a
   middleware change passed 3 GB after 36 minutes with every test passing). The limit is the
   worker's share of `--limit` less 2 GB, or `worker_gb` (3 GB) if more: 3 GB at 4 workers and
   12 GB, 5 GB at 2, 10 GB for a change run alone; `--worker-limit` sets it outright. Each job
   records its workers and the memory they used, and a `rest` round runs a module's changes left
   unrun, those stopped for their memory among them, with as many workers as allow each more than
   a worker of its jobs was seen to use, down to one, with more changes each; a change stopped
   with a worker alone is left not run.
7. **Prints** the outcomes by file and the survivors by function, and writes each survivor's
   change (its diff, with the unchanged lines around it) to `web/.dev/mutate/survivors.txt`.
   Should mutmut's stats or its clean run fail on a test, the run drops it and runs mutmut
   again (*Tests a run can't use*).
   `web/dev.sh mutate summary` prints them again.

`--only <names or globs>` reruns chosen changes
(`moolakata.ledger.lots.x__consume__mutmut_*` for one function), still with a fresh map.

A change to text nothing reads is not generated: one whose only difference is in the reason given
to an unscoped read (`db.read(unscoped="...")`), or anywhere in the arguments of a log call
(`log.info(...)`, and `logger.` and `logging.`'s `debug`, `info`, `warning`, `error` and
`exception`: its message, its values, `exc_info=`, `extra=`, any argument), as `mutation.toml`'s
`unread_text` names them. Log calls are diagnostics, and no test is meant to tell such a change from
the code, so it is dropped once mutmut has made the changes, before any runs: never run, never a
survivor, and in no total (the skill's *Text nothing reads*).

Each change ends in one of these:

| | Outcome | Meaning |
|---|---|---|
| 🎉 | killed | a test failed: the change is noticed |
| 🙁 | survived | every test passed with the change: a gap, or a change that alters nothing |
| 🫥 | no tests | no selected test reaches the function, or, on CI, none runs the lines the change makes |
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
changes to run (`rest`), the commit whose lines written since to run (`changed`), or the
changes to run, by mutmut's names (`changes`). A full, `rest` or `jobs` run starts only on
tooling whose latest trial on `main` passed (*The tools' own trial*, below).

1. **The test map** (6 jobs): the fast tests run once under coverage, each test's setup, call
   and teardown measured in a context of its own, and a fixture shared between tests (a
   session's, a module's) apart (the skill's `mutation_testmap` plugin, through `web/dev.sh
   mutate testrun`); `mutate testmap` combines the parts into `map.json`, each module's
   reaching test files, and `lines/`, the tests that ran each line. A route module is reached
   through HTTP, not imported, so the files importing it are not enough; `run --map` takes
   both. With the lines, each change's session runs only the tests that run the statements it
   changes, and any test the map didn't measure or whose path varies (Hypothesis's); a change
   on a line a shared fixture or the import ran, in its function's signature or decorators, or
   in a cached function or one that keeps state between calls runs every test of its function,
   and a change whose lines no test runs comes out "no tests" (the skill's *Tests by line*).
2. **The stats** (12 jobs, beside the map): mutmut's own stats (each test's time and the
   functions it reaches), made once for the run instead of by every job: `mutate stats --part
   k/12`, every module mutated so every function is traced, each part the tests CI's own split
   gives it (`MK_TEST_PART`, `part_env` in `mutation.toml`); the plan merges them (`mutate
   stats-merge`) for the jobs. A job lays them into its `mutants/`, where mutmut loads them and
   only lists its tests, and skips mutmut's clean run, which would rerun what the stats ran on
   the same commit (the skill's *Stats once per run*). A part takes 5 to 15 minutes; one that
   fails or passes its 50 minutes (a test hung) leaves the run without the stage's stats, and
   each job makes its own, with its clean run, as it would without the stage.
3. **The plan**: first the preflight (below) collects every test file a job may use in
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
4. **The jobs**: each runs `mutate run <modules> --map map.json --stats <the stats> --workers 4
   --limit 12` (a split job's with `--only-file`, its changes, a rest job's with the workers its
   memory allows; a runner has 4 CPUs and 16 GB),
   in the runner's own checkout, and stops it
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
module's order (`--no-record` writes them to `web/.dev/mutate-results/baseline/` instead).
With or without it, the jobs' catchers (each caught change's first failing test) go into
`docs/hardening/mutation/catchers/<area>.json`, which a later run reads to put first, in each
change's session, the tests that caught other changes of its function (the skill's *The
order*); a change whose tests run past the skill's cap (its default of 20 minutes; `mutation.toml` sets none of its own) counts
not run, and a `rest` round gives it a job of its own, uncapped. A
job stopped by its time limit exports its survivors' diffs from its mutants, since it never
reached its summary; for runs exported before that, `gather` makes the missing diffs again
from mutmut's own mutants of the checkout (no test runs: the same code and the same mutmut
name the same changes), for each module whose code is still what the runs mutated. A line is
where the change's unchanged and removed lines are found once in its function, else empty.
The records and the survivors are committed in a pull request of their own, the round's
starting records (*When*); the round's closing pull request records each area's settled run,
from the closing run, with its own number. A job that ran out of time leaves changes not run, and the
`rest` input runs them: given the runs (as `gather` takes them), `mutate plan --rest` splits
each job's unrun changes into jobs (`auth-1.r1-1`, …, round 1) that run only those (`run
--only-file`); with the `jobs` input too, only those jobs' (another's may be under way). mutmut runs the quickest changes first, so those left are the slowest, each at
least the slowest one reached; its estimate is a change's worst case (every test run, as for a
survivor), and a job is given twice what 300 minutes of 4 workers allows at that, since a killed
change stops at its first failing test; and, since an estimate is the tests' time alone, no
more than half what the slowest job of the round that left them finished in its time (the first
run's job, then each round's). More time per job isn't to be had (a runner stops at
6 hours). `gather` with every run
takes each change's outcome from whichever job finished it; a round that leaves some unrun again
is followed by another, numbered after it. A job stopped before its
first change (the memory limit, or a test failing on the tree too) is run again by name, with the
`jobs` input, once the cause is fixed; `gather <first run> <rerun>` takes a later run's job over
the earlier one's, and records no area with a job that ran nothing. A fix's run between rounds takes the `changed` input instead: a
commit, and `mutate plan --changed` makes the changed modules' mutants and keeps those on the
lines written since it (every line a change takes away among them), in jobs of about 100
changes by area (`ledger.c-1`, …) that run only those. A lane's batch on CI takes the
`changes` input: mutmut's names of the changes (`moolakata.taxes.books.x_expected__mutmut_278`,
a function's as a glob, separated by spaces or commas), and the plan
(`python -m moolakata.dev.mutate changes`) puts each module's in jobs of about 100 changes
(`taxes.n-1`, …) that run only those, with that module's tests; a name of no module refuses the
run. A module no test file
reaches (one run only as a subprocess, where coverage doesn't follow) has nothing to run: its
job says so, and `gather` names it for the round.

Each record keeps every module's content as the runs mutated it (`first_content`, git blob
ids from each run's commit); `gather` records no area whose modules two runs saw differently,
since their outcomes don't add up. `web/dev.sh mutate stale` names the modules changed since
their latest run, which a step's pull request lists (REVIEW.md §11.8), and the hardening page
marks them *baseline, changed since*.

`web/dev.sh mutate baseline` runs the whole loop (start the workflow, wait, `rest` rounds until
nothing is left unrun, then `gather`), and picks up where it stopped. `mutation-baseline.md` is
the procedure step by step, what the first baseline ran into and how each was settled, and how
to make it again, whole or in part.

## The tools' own trial

The trial runs the workflow's whole chain (the test map, the stats, the plan with its preflight,
the jobs and their artifacts) on two small modules, `duration.py` and `ui/tokens.py` (which no test file
imports), with a share small enough (2 jobs at once, at least 20 changes a job) that one of them
is split. It takes about 40 minutes, and its result matters only when a run starts, so it runs
after merge, not on pull requests:

1. **On a push to `main` that changes the tooling**: the workflow, `mutation.toml`, MoolaKata's
   entry (`dev/mutate.py`), or the skill's folder (`skills/mutation`) between the `agents`
   submodule's old pin and its new one. A repin that changes only other skills runs none, and
   a fork's `main`, synced, runs none: the gate reads MojoKata/MoolaKata's trials alone.
2. **By hand**: Run workflow with **trial** ticked, or `gh workflow run mutate.yml -R
   MojoKata/MoolaKata --ref main -f trial=true`. A trial takes no other input.

The workflow's first job, `tooling` (`python -m moolakata.dev.mutate start`), names the tooling
by one hash of those four parts as the commit holds them (the skill's folder by its tree in the
pinned commit, the rest by their blobs), decides whether a push runs the trial, and keeps a
trial's parts as its artifact, `trial-tooling-<hash>` (90 days).

**The gate**: a full run, a `rest` run or a `jobs` run goes ahead only when main's latest
finished trial of its tooling (the newest run on `main` holding that artifact, a cancelled one
passed over) passed. Otherwise the `tooling` job fails before any other job starts, saying
which trial to run, or that one is under way. The run's ref doesn't matter, only its tooling: a
run on a fork's branch goes ahead when main's latest trial of the same tooling passed. A trial,
a `changed` run (a fix's few changes) and a `changes` run (a lane's batch) are not gated: a job
or two, which broken tooling costs little, and the only way a branch that changes the tooling
can try it on CI before it reaches `main`.
Pull requests keep the **mutation preflight** (below) and the tools' own tests.

## Tests a run can't use

Some tests fail under mutmut alone (the skill's *Tests a run can't use*, which its script
does as its *Scripts* part says). mutmut's stats run every test of a job in one session that
stops at its first failure, so one such test leaves the job nothing run: `test_dev_sh.py`,
reading `web/pins` as it collected, stopped 43 jobs of a run, about 35 minutes each. Here:

1. The unfit list is `[unfit]` in `web/server/mutation.toml`. A file on it is never a run's
   test; a test listed by its id is deselected.
2. A run prints each test it drops with its error in brief and an `[unfit]` entry suggested
   with a guess at its kind. A CI job keeps its drops as `dropped.txt` in its artifact, and
   `gather` and `record` list them in the area's record as `dropped`: each test, its kind, and
   the job and run that dropped it (a run here, `local`).
3. Whoever ran the run settles each drop (for a CI run, whoever records it), as the skill
   says: the test goes on the unfit list with its real reason, or changes so it no longer
   depends on mutmut (reading a module's source from the tree, say). A round's starting
   records keep the drops their runs made, so a lane knows a survivor there may be a dropped
   test's to catch; a settled record is committed only with its `dropped` empty, which
   `test_mutate.py` checks of every committed settled record.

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

Each survivor is settled as the `mutation` skill says (*Settling a survivor*): a test, with
data that tells the change apart (a return of 21% over two steps came out 21% with the first
step skipped, too); a change to the code (#375: a lot without its transaction, made
impossible); or a mark, `# pragma: no mutate`, with its reason on the line above.

Three kinds of survivor are settled the same way every time, so the lanes apply them as written and
queue no question for them:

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
code as it was, and is an item of its own in the round's walk.

## The record

Each area's runs are kept in `docs/hardening/mutation/<name>.json`, for the hardening page
(requirements S17.5.8.6):

```sh
web/dev.sh mutate record taxes --first                           # after the round's full run
web/dev.sh mutate record taxes --pr 38 --found '#411' --equivalent 3   # a settled run, in pull request #38
```

`--from <dir>...` reads the run from directories `export` wrote (a CI job's artifacts)
instead of the last run here.

`--first` keeps the first run's outcomes, in total and by file, and its modules (`gather`
writes it for every area of a CI run). The second, from the round's closing run (a full run on
`main`, not an `--only` rerun, which holds only the changes it reran), keeps that run's
outcomes and any module it ran that the first skipped as current, the closing pull request's
number, the review ids of the bugs the round found, the equivalents left, and each module's
content as git names it. Both runs' records list the tests the run dropped (`dropped`); the
drops are settled before the next run, and a settled record lists none. A module whose content on `main` differs from it has
changed since its run, and its area's mutation counts as needing another. The first records are
committed in the round's starting pull request, the settled ones in the closing pull request,
which names each module it changes after the closing run as stale on purpose, with why.

The final round's pull requests and the closing one carry the round's report, as the skill
lists it (*The round's report, and done*). Each issue they close names its commit.
