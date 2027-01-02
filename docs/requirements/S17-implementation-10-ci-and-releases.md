# S17.10. Continuous integration and releases

10. **Continuous integration and releases**, on GitHub Actions, whose standard runners are
    free for a public repository.
    1. **Checks**: `.github/workflows/check.yml` runs `web/check` on every pull request and
       every push to `main`, after `web/dev.sh setup` (which installs uv from
       `install/build-requirements.txt` by its hashes, into a venv of its own), and with the `coworker` submodule
       checked out and its `status` run unattended (`COWORKER_UNATTENDED=1`), so a need
       missing from `.coworker/deps.json` shows on a runner as it would on a developer's
       machine. It runs with `--no-network`: a runner's egress is open, so the hosts the
       project downloads from (the installer ISOs among them) aren't probed, and one that is
       slow or down fails only a step that uses it. It runs `web/check`'s parts as jobs
       side by side (the server's tests in nine parts (`MK_TEST_PART`), the first with the
       static checks and the last with the connector's tests; the server's tests a second time
       in eight parts, unmeasured, with every read the code leaves unordered turned round
       (`MK_REVERSED_READS`, docs/schema.md §9.7), so an order that rests on how the rows came
       back fails; the browser tests in eight parts
       the same way; the parts split by measured time, each test weighing the mean of what it
       took in `main`'s last five passing runs (the times each part keeps as its run's
       artifact; a failed run's timed-out tests would skew the mean), which a first job gathers and hands every part of the run alike, so each makes
       the same split; when those can't be had (no runs yet, their artifacts gone, a token that
       can't read them), the committed `web/server/tests/durations.json` (which
       `web/dev.sh ci-durations` gathers the same way), and each part's log says which times it
       split by and from which runs; the number of parts is set in the workflow, and
       `web/dev.sh ci-times` flags a part past its budget or parts uneven; the static checks
       and the connector's tests counting in their parts' share, the longest first, each to
       the part with the least so far, a module whose tests run one after another kept whole; the generated mockup, crawled in two parts side by side and joined as one crawl keeps its answers, then opened and kept as the run's artifact; the hand-written mockup's screens, opened and kept as the run's artifact too; the ui-kit's pages and tests, S17.5.13, kept with their screenshots as the run's artifact; beside it, the data grid's page in Firefox and WebKit, `web/dev.sh kit-engines`, its screenshots kept too),
       then the coverage of the test jobs together, from their measurements passed on as
       artifacts; the `check` job, the status the rulesets require, passes when every part
       does. The ui-kit's two jobs run on a pull request only when it changes the kit (or the
       workflow or the vendored libraries), as a first job works out from the files the pull
       request changes, and on every push to `main`; the `check` job takes their being skipped
       as passing. The mutation preflight's job (`web/dev.sh mutate preflight`, S17.5.12) runs
       the same way: on a pull request only when it changes the server's tests, the mutation
       tools or what their tree is made from, and on every push to `main`; and so does the
       server's run with every unordered read reversed, on a pull request only when it changes
       the server (`web/server/`) or what runs its tests (`web/check`, `web/dev.sh`,
       `web/pins`, `web/install/`, the workflow), since nothing else changes the order its
       answers may rest on. A pull request's run
       whose tree (the pull request merged into its base) a passing run already tested passes at
       once, every other part skipped: each passing run of a pull request keeps the tree it
       tested as its `tested-tree` artifact, and the first job looks for this run's tree among
       the passing runs of the head commit and its parents (the `pr-stack` skill's
       `same_tree.py`, in `agents/`), so main
       merged into a pull request stacked on one just squashed, which brings the same changes,
       costs no second run; any doubt (no such run, its artifact gone, the API refusing) runs
       every part. A run passed this way keeps no pages, and its `tested-tree` holds `run`
       beside `tree`, the run whose tree it matched, which the links to a pull request's
       mockups and ui-kit pages (`web/dev.sh mockup-link`, `kit-link`) follow to the pages
       that tree's run kept. Each job fetches the commit before as well, for the coverage of the changed
       lines, and the coverage reports (S17.5.8) are kept as the
       run's artifact. A newer push to a pull request cancels its older run; on `main`,
       runs queue instead, and after a passing check the `coverage site` job publishes the
       coverage site (S17.5.8.5), with the mockups and the ui-kit's pages, to the repository's GitHub Pages, through the
       `github-pages` environment, which takes `main` alone.
    2. **Releases**: `.github/workflows/release.yml`, on a `v<version>` tag matching
       `web/VERSION`, builds both images on an amd64 and an arm64 runner, runs
       `smoke.sh` on each (S17.8.1), pushes the images that passed to `ghcr.io/mojokata`
       under per-architecture tags, joins them under the version's tag, and attests each
       (GitHub's build provenance, signed through Sigstore's public instance and recorded in
       its transparency log, and kept in GitHub's attestation store, not in the registry).
       Then it copies both joined images to Docker Hub with their digests unchanged
       (S17.8.2), and drafts the GitHub release with the tag's install files attached: the
       compose files, the example `moolakata.toml` and the proxy examples, and, for each
       architecture, the **bundle** a linked server's worker runs (S11.10.1): the server's
       wheel with its pages, every dependency's wheel, the lock file and the one message file
       (S17.3.11), attested as the images are, so a worker is installed from GitHub alone;
       and the release's **manifest**, `release.json`, attested the same way: the version
       (`web/VERSION`), each image's digest (the join's on ghcr.io, which the Docker Hub copy
       keeps) and each attached file's name and SHA-256. The release is checked against it
       before it is published (`web/release.sh check`, `publish`), and its documented install
       starts from it (`deploy`), so no step works its expectations out another way. The bundle
       installs in the repository's layout, the message file and the release's version
       (`web/VERSION`) beside the packages, so its code finds its own files as it does in a
       checkout or the image. The bundle is built from the same checkout as the server's
       image, by the Dockerfile's `bundle` stage, and the same inputs make the same bytes. The
       release's **build id** is the SHA-256 of its inputs, the same on every architecture:
       its source commit (the workflow's checkout, passed to the Dockerfile as
       `SOURCE_COMMIT`), its lock file, its pages and its message file. Every architecture's
       bundle manifest names it, with the commit, and the image records it as its own
       (`web/BUILD`) and names it to linked servers beside its version (S11.10.2). A bundle
       holds all of its inputs but the commit, so a server works the id out again as it
       installs one and refuses a bundle that claims another. The run checks that each
       image's id is its bundle's before anything is pushed, and that both architectures'
       bundles name one id before they are attested. A build of the Dockerfile from a
       checkout, outside the workflow, works its id out the same way, from the commit given
       it, or none. On a pull request that touches what goes into the images, it builds and
       smoke-runs both and pushes nothing, with the same shortcut as `check` (S17.10.1) among
       its own runs: each passing pull-request run keeps the tree it built as its
       `tested-tree` artifact, and a first job looks for this run's tree among the passing
       release runs of the head commit and its parents (`same_tree.py --workflow
       .github/workflows/release.yml`); when one built it, both builds are skipped and the run
       passes, keeping the tree again for the next head. A tag's run never looks: it always
       builds.
       1. **Tags and releases**: the maintainer who makes a release signs its tag with their
          own GPG key and pushes it. Once the published images check out, the same
          maintainer publishes the draft with its notes (`docs/RELEASE.md`; `web/release.sh`
          runs these steps from a terminal, one command each, each printing a line for each
          thing it checks or does, `ok` or `FAIL` with how to fix it, and one verdict line
          that its exit status repeats). Releases are immutable
          (GitHub's setting, with a ruleset on `v*` tags): once a release is published, its
          tag and files can't change, and GitHub attests the release.
       2. **The version between releases**: `web/VERSION`, which the server, the app and
          the API's document read, and the connector's own version name a release only on
          that release's commit. Once a release is published, `main` moves to the next minor
          release with `-dev` (after 1.4.2, `1.5.0-dev`), so a build from `main` never
          carries a released version. The next release's pull request gives it the number that
          release takes, whether patch, minor or major. The compose files and the install guide
          keep naming the last release meanwhile, since that is what they install.
    3. **Their own dependencies**: the actions are GitHub's own (`actions/checkout`,
       `actions/attest-build-provenance`), pinned by commit and listed in the register
       (S17.2.1). Everything else is the repository's own scripts and the runners' own
       `gh`. Each job's token has only the permissions it needs: `contents: read`
       everywhere, `packages: write` to push, `id-token` and `attestations: write` for the
       attestation alone, and `contents: write` only to draft the release and, with
       `pull-requests: write` and `actions: write`, for the base image's weekly pull request
       (S17.8.5), which it opens and whose checks it starts on its branch. The one secret,
       Docker Hub's token, lives in an environment (`docker-hub`) that only runs for `v*`
       tags can read.
    4. **The mutation baseline**: `.github/workflows/mutate.yml`, started by hand on `main`,
       runs every server module's mutation run (S17.5.12) on the standard runners side by
       side: the fast tests once in six parts under coverage, for the map of the test files
       that reach each module; the mutation preflight, which fails the run before any job
       starts when a test file a job may use fails to collect in the copy; then one job per
       group of an area's modules, a group of more
       changes than its share of the jobs at once split into jobs that each run some of them
       (so one large module doesn't set the run's length), each stopped
       before the runner's six hours with what it finished kept, and its outcomes and
       survivors kept as the run's artifacts for 90 days. It runs at most as many jobs at once
       as its input says (14 by default), leaving the rest of the account's runners to pull
       requests' checks. Named jobs can be run again on their own, and their outcomes taken
       over the earlier run's; the changes earlier runs left unrun can be run on their own,
       in jobs sized by mutmut's estimates, each change's outcome taken from whichever job
       finished it. Each area's record keeps every module's content as the runs mutated it,
       its survivors are committed beside it (each with its module, function, line and diff),
       and an area whose modules two runs saw differently is not recorded. `web/dev.sh mutate
       baseline` runs the loop to its end (the run, the rounds for what it left, the records)
       and `mutate stale` names the modules changed since their latest run. Its trial, the
       whole chain on two small modules, runs on a push to `main` that changes the workflow or
       its tools (an `agents` repin only when the mutation skill's folder changed), and by
       hand, never on a pull request; a full run, or a run of named jobs or of what earlier
       runs left, starts only when main's latest finished trial of the same tooling passed,
       and otherwise is refused before any job, naming the trial to run.
