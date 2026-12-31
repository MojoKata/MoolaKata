# S17.5. Tests and checks

5. **Tests and checks**, all run by `web/check`, with no Node.js: pytest with a throwaway SQLite per test (most of the
   weight: lots, gains, wash sales, option assignment, imports, budgets, projections, sharing,
   links), browser tests in headless Chromium driven by Playwright for Python, Deno
   check/lint/fmt, ruff, OpenAPI and typedef drift, the generated mockup built and opened, the help-guide checks and
   the dependency register's hash check (S17.2.1), and the requirements' own checks: every id
   cited in the documents or the code names an item, the README's tables match the files,
   no section file passes 500 lines, and the schema's prefixes are in order.

   **How tests are written.** The server's tests run across a worker per core
   (`pytest -n auto`, pytest-xdist), so each test makes what it needs (its database, its
   servers, its files under its own temporary folder) and leaves nothing another can see. The
   browser modules run across four workers (`--dist loadgroup`), each worker starting its own
   servers, seeding its own household and driving its own Chromium; a module whose tests share
   one page, one after another, keeps to one worker (its `xdist_group`). A long sweep of
   screens or dialogs is split into parts, each with a page and a session of its own.
   Code is shaped for this: what a route, a task or a call does lives in functions beneath it,
   tested without a running server or a network, and a fake stands where the network or the
   clock begins, never in place of the code above it. A test waits on an event or a
   condition, never for a fixed time, except to see that nothing happens (no dialog opens, a
   card stays open), where the time is what it gives the page to go wrong. Its timeouts are
   generous: a spurious failure costs far more than a real one that is slow to show, so a wait
   long enough on a busy runner is never cut to save seconds on a quiet one. The tests' only
   waits are `moolakata.dev.waits`: `until` (a page) and `eventually` for a condition, 30 s by
   default (Playwright's `expect` waits the same, set by the tests' conftest; a key pressed in
   a dialog as it appears waits, in `browser.press_in_dialog`, for the dialog's `data-ready`,
   set once it listens for keys), and `idle`, which takes a time only with `why` it waits for time written out; a
   convention test fails on any other sleep in the server's, the ui-kit's or the connector's
   tests, and on an `idle` without its reason. A test that waits for time passing moves an
   injected clock. Code that turns on the shape of
   its data has its axes named and a case for each combination, and where they multiply past
   reason the choice of cases is written down. A bug that got past the tests is fixed with the
   test that covers its kind, not just its case.
   The browser app is tested three ways: its modules by `deno test` in `web/ui/tests/`, the
   network stubbed at `fetch`; the ui-kit's pages driven by Playwright (S17.5.13); and the app
   itself against a seeded dev server, Playwright's `page.route` answering for the API where a
   test needs a state the seed doesn't produce (a 409, an empty list, a refusal). A request a
   test passes on to the server and changes the answer of goes through `browser.pass_on`, and
   one a page sends from its own `request` says `max_retries`: each is sent again on a new
   connection when the kept-alive one it went out on is closed under it, as a browser does; a
   convention test fails on a test that sends one otherwise.
   **Golden files**: a fixture portfolio with known
   8949 rows and TXF output, checked byte for byte. **Receipt reading**: the field parser is
   tested on OCR text, and a set of fixture receipts (phone photos, flatbed scans, text-layer
   PDFs; skewed, faded, rotated) runs through the real RapidOCR worker against expected date,
   total and merchant, with an accuracy floor that a change must not drop below.

   **Kinds of test** that each change in their area adds to:
   1. **Browser modules** without a page (`app/draft.js`, `kit/dec.js`, `kit/duration.js`)
      are unit-tested by `deno test`, with the draft's id maker passed in so ids repeat.
   2. **Saved unchanged changes nothing**: every form that edits through a draft is opened in
      Chromium and saved untouched, and the records read back are what they were: one
      table-driven test, a row per form (where to open it, how, and what reads its records),
      over a household each worker seeds once through the API (`tests/browser.py`, which also
      holds the server, the browser and signing in). What every draft form does (the question
      before discarding, Back, a click outside, typed text, questions, a reload after a 412) is
      tested once, on the shared form pieces; a form has a test of its own only for what it
      alone does.
   3. **Workflows** that carry what one use learned or saved into the next (import, correct,
      import the next statement) run end to end through the API.
   4. **Faults one at a time**: a link's or the connector's exchange is made to fail at one
      call or one file, through a fake that stands where the sockets are (`net.network`), so
      the real client's guard, decoding, ceiling and pins run above it; the rest goes
      through, and the failure is recorded and alerted. The client's ceiling is checked on
      every content coding × announced length × way of reading × size
      (`tests/test_net.py`), and over real sockets in `tests/test_core.py`.
   5. **Limits that fit**: every size a setting allows (S16) is checked against every path
      it travels (a request, an answer, a link's file, an upload in flight).
   6. **A hostile worker**: code run under the reader's worker's sandbox (S9.8.4) tries what
      it must not do (a socket of any kind, a local listener of its own account, a signal to
      another process), and each attempt is refused.
   7. **The import corpus**: files shaped as institutions export them (OFX and QFX downloads,
      bank, card, broker and exchange CSVs, bank and plan statements kept as their text and
      drawn into a PDF), each beside a `.toml` that says what the file is like, the account it
      goes into and what MoolaKata makes of it: the import's counts, the coverage, the
      transactions, holdings, cash, balance and holdings checks, and each instrument's class
      and whether a real price source fetches it (dev mode's stub prices every class, so it
      can't show one that none does). The expected results are written by reading the file,
      never from what the code makes of it. In `web/server/tests/fixtures/imports/`, imported
      through the API with every question answered as the import dialog's defaults answer it
      (`tests/corpus.py`, `tests/test_import_corpus.py`):
      1. **Expected results**, compared section by section.
      2. **Invariants** over every file: imported again it adds and changes nothing; its rows
         in the other order, a later download that overlaps it imported before or after it,
         and (for OFX) its times written as evening in a US zone each leave the account as the
         file alone does; a row the owner deleted stays deleted when the file comes again.
      3. **Sequences**: a table of steps (make an account, import a file or a changed copy,
         check a result) for what one import leaves for the next.
      4. **The browser offers what the server takes**: the ways an account is kept and the
         columns a mapping names, read from the browser's lists, against the server's.
      5. **The connector corpus** (S18.9): what a connector driver fetches, shaped as its
         institution's API or server gives it, in `web/server/tests/fixtures/connector/`:
         Schwab Trader API data (an account's positions and balances and its transactions,
         `.json`) run through the Schwab driver, and OFX servers' answers (`.ofx`) run
         through OFX Direct Connect against a server that answers with them; each driver's
         file imported as the connector's post is, and compared as above, with the lots it
         makes (each open position's side and basis, each close's realized gain and how it
         closed) and the strategies Positions proposes (`tests/test_connector_corpus.py`). A
         case for every kind of transaction and asset each driver handles, the four option
         trades and an option's three ends, an order of several legs, and what each driver
         can't do: a Schwab transaction it can't write whole is named, never dropped unsaid;
         an OFX server's refusals give the run's state and words. **Invariant** over every
         entry that leaves nothing out: what the institution reported, its cash and its
         positions, is what MoolaKata works out from the rows, nothing held that it didn't
         report; and the next day's file, the same days fetched again, adds nothing. A
         household's own data joins as [F#568](https://github.com/MojoKata/MoolaKata/issues/568) says.

      A part that waits on a fix is an expected failure named by its claim or question
      (`[xfail]` in the file's `.toml`), strict, so the fix takes the mark away. A change to
      importing adds a file, an expected result or a sequence that fails before it. Real
      exported files join the corpus as [G#574](https://github.com/MojoKata/MoolaKata/issues/574) says.

   8. **Coverage**: what the tests reach, measured on every run of `web/check`, with no
      service outside the repository and its own GitHub Pages site. coverage.py measures lines and branches in every
      Python process the tests start (the server the browser tests run included; the
      reader's worker, started with no environment, is not), and the connector. Each
      pytest-xdist worker saves what it measured before it reports finished, since xdist kills
      a worker that hasn't exited 10 s later. For the
      browser app, `deno test --coverage` and every browser test worker's pages (V8's precise
      coverage through Chromium's DevTools protocol, written in Deno's form) are read
      together by `deno coverage`; a file no test loads counts as not reached.
      `python -m moolakata.dev.coverage report` then gives:
      1. **By area**: line and branch coverage of each server package (its top-level modules
         as one), each directory of the browser app, the ui-kit (`kit`, an area of its own,
         not the browser app's), and the connector. A route module of
         `ui/` counts in the package it serves (`ui/budgets.py` with `budgets/`,
         `ui/positions.py` with `options/`); the routes that serve no package are `server/ui`. A browser file's
         branches count only where its code ran. Each figure falls in a band of how well it
         is tested, whatever its floor: **top** from 95%, **good** from 80%, **fair** from
         60%, **low** under 60%. Where only text is shown each has one mark, ⭐, 🟢, 🟡 or 🔴;
         on the site and the hardening page a bar is green, amber or red, and a top figure's
         bar is green with a gold ★ beside the figure.
      2. **The changed lines**: how many of the lines added or changed since the base (the
         merge base with `main`; in CI, the commit before) the tests reach, and each stretch
         they don't.
      3. **Where it is shown**: the terminal; HTML reports in `web/.dev/coverage/html/`; in
         CI, the job's summary, a notice with the headline and one on each of the nine
         largest unreached stretches of changed lines (shown on those lines in a pull
         request), and the run's `coverage` artifact, kept 30 days: the HTML, and the data to
         query (`server.json`, coverage.py's JSON, and `browser.lcov`: each file's lines and
         branches missed); the run's `coverage-impact` artifact, each area's counts in
         agents' `totals.json` shape with its group (server, browser, kit), from which
         `web/dev.sh coverage-impact PR` makes a pull request's Test coverage impact table by
         agents' `ci/coverage_impact.py`, main's last run against the pull request's; after each
         merge to `main`, the coverage site. The terminal's and the job summary's table gives
         each area's files, its lines and branches as its band's dot, a bar of ten characters
         (each a tenth) and the percentage, the counts reached, and its floor, marking an area below its
         floor; its last rows are the same four sums on every run, each summed from their
         counts: **Server** (the server's areas), **Browser** (the browser app's, without the
         ui-kit), **Kit** (the ui-kit) and **Overall** (every area, the connector's too). A
         pull request that leaves the ui-kit alone skips its tests (S17.10.1), so the kit is
         measured only as far as the app's tests use it: the kit's area, files and floor are
         left out, and Kit and Overall are shown as not run, never as a drop. `files.json` keeps each
         file's counts, and where its line-by-line report is.
      4. **The floor**: `web/coverage-floor.json` holds each area's line and branch floor; an
         area below its floor fails the check. `python -m moolakata.dev.coverage floor`
         raises each to what was measured less a slack in lines and in branches (a count,
         not points: one branch is a point of a one-file area), as a percentage rounded down
         to a tenth, and never lowers one: a lower floor is written by hand, with its reason
         in the commit. The slack is 3 for the server's and the connector's areas, whose
         tests measure the same each run, and 40 for the browser app's and the ui-kit's, whose figures move
         with the browser tests' timing (its components by as much as 32 lines from one run to
         the next with nothing changed). `totals.json` keeps each area's counts for it.
      5. **The coverage site**: the repository's GitHub Pages site
         (`https://mojokata.github.io/MoolaKata/`) holds the HTML reports of the last merge
         to `main` and the history of every merge since the site began. Its page shows:
         1. **The headline**: line and branch coverage of every area as one, with the counts
            behind them, the line coverage of each side (the server, the browser app, the
            ui-kit and the connector), and the number of files.
         2. **By area**: each area's lines and branches as a bar in its band's color with a
            tick at its floor (striped below it), with a key to both, the percentage, the change since the merge before and the counts
            reached; its files and floor; and, last, the rows that sum the areas as the
            job summary does. Clicking an area opens its files, each with the same bars and
            counts and a link to its line-by-line report. Clicking a heading sorts the areas
            and their files by it (name, lines, lines reached, branches, branches taken; a
            count sorts by size), lowest lines first to start. A filter keeps the files
            whose path holds what is typed, opening each area that has one.
         3. **Over the merges**: a chart of each of the four sums, then of each area, with
            each merge's figures on hover; and every merge in a table, with the four sums' line
            and branch coverage.

         `python -m moolakata.dev.coverage site` builds it into `web/.dev/coverage/site/`,
         with `files.json` beside the page:
         4. **The history** is the site's `history.json`, one entry per merge: its commit,
            date, subject, pull request (from the squash merge's subject) and totals by
            area. It lives on the site alone. An area measured under an earlier name
            (`browser/kit`) is read under its name of now, so its chart runs on. Each build reads it back from the published
            site and adds its own entry last; a run done again for the same commit replaces
            that commit's entry.
         5. **Never started over**: a site that answers with no `history.json` starts an
            empty one only while the site itself isn't there. Any other failure to read it
            fails the build in CI, so a bad moment never loses the history.
         6. **Published** by `check.yml` (S17.10.1) after a passing check on `main`. Run
            anywhere else, the build is a preview of what publishing that commit would show,
            and publishes nothing.
      6. **The hardening page** (`hardening.html` on the coverage site, linked from its
         page): how far a hardening sweep has come, area by area, and the path to its end. Its
         findings and steps are the sweep's GitHub issues, labeled `hardening`, read from
         GitHub's API at each build (with CI's token; a build in CI fails when they can't be
         read, a preview goes on without them): each step an issue titled "H<n>.<step> …",
         each finding a sub-issue of its step, in the area its `area:` label names, its
         severity in its body, open (a question with the `question` label), fixed when closed
         as completed, else closed. The sweep began at the first merge the page measured.
         Its headline is the sweep's gains: the findings closed; the server's line and branch
         coverage, each figure in its band's color (the top band's gold), with its gain since
         the sweep began; the mutation score, the share of changes the tests catch (timeouts
         caught, crashed and unrun changes left out) over each module's latest run (its
         settled run's while the module is unchanged since, else its first run's), with its
         gain on the baseline before the sweep (each module's first run: the CI baseline's, or
         an earlier run's where the baseline didn't run it again); and the bugs mutation
         testing found.
         1. **By area**, the coverage page's areas and one for the findings that name no
            code: its line and branch coverage with their change since the sweep began; its findings (closed of all, open, and each open Med one by its
            issue's number); the share of its statements a settled mutation run covers, and the
            share whose module has changed since (S17.5.12's records), the first run's
            catch, the bugs its runs found and the pull requests that worked on it; and the
            path's steps that cover it, and whether it is swept (its findings closed, its
            mutation current, its sweep merged). Clicking an area opens its findings and its
            files, each with its coverage and its mutation run: settled, or the baseline's
            alone (S17.10.4), marked as changed since when its content is no longer what that
            run mutated.
         2. **The path**: every step to the end of the sweep, in order, each a pull request's
            work (its findings, or an area's sweep). A step is checked once its issue is
            closed, and shows what changed in its areas at its pull request's merge (coverage, findings closed, statements
            mutation-tested); above it, the steps done, the areas swept, the findings left
            and the statements left to mutate.
         3. **The mutation runs**, each as recorded: its pull request, modules, changes,
            first catch and the modules changed since.
         4. **Each merge's figures** by area join its entry in `history.json`, and a step's
            result is the difference across its merge.

      `web/dev.sh coverage [pytest arguments]` measures the tests named (all by default) and
      the browser modules' unit tests the same way, and reports them, without the floor, with
      a preview of the coverage site.
   9. **Signed calls**: every route a linked server or the connector calls goes through one
      gate (`links/gate.py`), and the gate is tested on its axes (`tests/test_gate.py`): each
      way a call fails its checks (no signature, a forged one naming a real key, an unknown
      key, a nonce again, a stale time, a body past its size, a body other than the one
      signed) × each protocol × each kind of body (JSON, a document's sealed bytes, a
      multipart file). Each is refused before a byte of its body is read and leaves no trace:
      nothing counted against the key it names, no upload held, no file written, no row
      added. A body whose pieces move the server's clock past a minute is still taken. A test
      reads both routers and fails on a signed route that skips the gate, and a forged call
      naming a real key leaves no trace on any route. While one call's work runs, held on an
      event, another is answered.
   10. **Races**: an operation that writes files or rows in more than one step (a document's
      upload, a pull, a delivered document, an unlock's apply) has named checkpoints
      (`moolakata/checkpoints.py`), and a test runs what could race it at each, every run
      (`tests/test_races.py`): the linked copies' sweep during a pull, a delivery and an apply,
      *Remove orphans* during an upload, a prune while an upload reuses the file, two pulls
      of one link from one server, and two servers pulling each other at once. Its inventory names every background task and what it shares outside one
      transaction, and fails when a task is added without its row.
   11. **Nothing readable on the disk** (S11.9.10, S15.7): one scenario puts distinctive
      strings in the fields that carry a person's data (an owner's name, an account, a payee,
      a memo, an amount, an imported payee, a document's file name), runs what writes files (a
      link and a share with documents, a pull while the copy is locked, an upload, an OFX
      import, a CSV held for its mapping, a backup), and reads every file under the data and
      backups folders, and the logs, for each, as UTF-8, UTF-16 and JSON escapes
      (`tests/test_canaries.py`). None may hold one; and every file must be
      a kind known by its header (a SQLCipher database, a sealed file, a keyring, a backup's
      manifest), so a new kind of file fails before it ever holds data.
   12. **Mutation testing**: an area's tests are measured by changing its code one small way at
      a time (mutmut: an operator, a bound, a constant, an argument dropped, a statement
      emptied) and running the tests that reach it; a change no test notices is a gap, whatever
      the coverage says. It covers the server's Python; the browser app's code has none
      ([F#690](https://github.com/MojoKata/MoolaKata/issues/690)). It is not part of `web/check`, since every reaching test runs once per
      change: it runs in bulk rounds, over every area whose record isn't current at once, with
      the fast tests that reach their modules (the generated worlds are left out: run once per change they take hours, and a
      rule is pinned by a fast test, not by a world). A run tests a commit, in a worktree of it
      (on CI, the runner's checkout). It first collects its test files there as mutmut will: a
      file that fails to collect there and collects on the tree is dropped from the run and
      named, with an entry suggested for the list of tests unfit for a mutation run, and one
      that fails on the tree too stops the run; a test that fails in mutmut's stats or clean
      run is settled the same way, and mutmut runs again without the ones dropped; `web/dev.sh
      mutate preflight` collects every test file a run may use so, before any run. A round ends with every surviving change
      either caught by a fast test that names the rule it pins, or marked `# pragma: no
      mutate` on its statement, with the reason no output can differ on the line above. A mark
      silences every change on its statement, so one whose other changes tests catch stays
      unmarked, and its equivalents are listed with the area's results. Code that only a mark
      would keep (unreachable, never read) is removed instead. Each area's first run of a round and
      its settled run, the round's closing run, are recorded in `docs/hardening/mutation/`
      (outcomes, the pull request, the bugs found, each module's content), for the hardening
      page (S17.5.8.6). Every
      area's first run is made before the sweeps, on CI's runners side by side (the mutate
      workflow, started by hand): the fast tests run once under coverage to map the test files
      that reach each module (a route module is reached through HTTP, not imported) and the
      tests that run each line, so a change runs only the tests that run its lines, mutmut's
      own stats of the tests are made once for the run and handed to every job, the
      modules are packed by area into jobs of about a thousand code lines (a job of more
      changes than its share of the jobs at once split into several), and each job's
      outcomes and survivors are kept for the round, and the next round runs again only the
      modules changed since. How to run it: `docs/mutation-testing.md`.
   13. **The ui-kit's pages** (S17.3.10.4): each component's page is driven in headless
      Chromium by Playwright for Python, through the keyboard and the pointer as a person
      would: the order Tab takes, the keys of S12.18 and of each component, where the focus
      lands after a chip is removed, a list closes or a value is refused, what each control's
      roles and names say (a combobox and its listbox, the option the arrows reach), what a
      paste becomes, and what the page's report line says it gave its caller. A page or
      console error fails the page, and each state is kept as a screenshot in the run's
      artifact. What a control decides without a page (reading a typed date or time, where
      the caret goes after a change, which names a paste adds) is tested by `deno test` with
      the kit's own tests, every case written out. A check holds the kit to S17.3.10.3: a
      module in `kit/` that imports from outside it fails; another fails on a demo drawn
      without its id listed (S17.3.10.4). The data grid's tests wait for a cell's place only
      once the grid has done drawing after a scroll, and pass with the browser's CPU slowed
      (`MK_SLOW_CPU=6`), where keys come quicker than the drawing. They also run in Firefox
      and WebKit (S17.3.8), in Playwright's own Ubuntu image pinned in `web/pins`
      (`web/dev.sh kit-engines`); a test that needs Chromium's own protocol (coverage, the
      slowed CPU, the accessibility tree) runs in Chromium alone and says so. What a screen
      reader is given is checked twice: the roles, names and states Playwright reads from the
      page, in each engine, and the accessibility tree Chromium itself builds.

   Browser tests that need a page drive it with Playwright, setting the page's clock to the
   server's frozen one where a test freezes it. Whenever a test waits for the page, and before
   a page's coverage is taken, the page settles first: none of its requests in flight (and
   none for 150 ms, the time for a screen to start what it fetches next), no Loading
   placeholder showing, and each chart drawn. A test then leaves each screen in the same state
   every run, and what the tests reach doesn't depend on how soon a test moves on. What still
   varies is the order in which a screen's parallel requests answer. The generated mockup's crawl
   (S12.9) waits the same way before each step, and until the page has stayed settled for
   100 ms more, so what a screen starts once it has drawn (a fetch, a dialog's keys) has begun.
