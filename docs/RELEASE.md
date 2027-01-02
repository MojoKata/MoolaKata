# Making a release

How a new version of MoolaKata reaches testers and households. A release is a `v<version>` tag
on `main` and a GitHub release that names it. The tag starts `.github/workflows/release.yml`
(requirements S17.10.2). It builds the three images, the server's, the connector's and
Courier's, on an amd64 and an arm64 runner and runs
`web/install/smoke.sh` on each, which is the release gate (S17.8.1), and builds each
architecture's **bundle**, what a linked server's worker installs to show a copy from a server
on this release (S11.10.1). It then pushes the images to `ghcr.io/mojokata`, joins each image's
two architectures under the version's tag, and attests each image and both bundles (S17.8.2,
S17.10.2). Everything before the tag happens in an ordinary pull request.
Everything after it is checking what was published.

The steps were written from 0.1.0's release. Every release from then on has a tag its
maintainer signs (§5).

## The release in calls

A release is these calls to `web/release.sh`, in this order, from a checkout of the repository
set up for development (§1). Run alone, the script lists them.

```sh
web/release.sh setup                                    # §12: the one-time setup still holds
web/release.sh prepare 0.2.0                            # §3: the release's pull request made ready
web/release.sh sign 0.2.0                               # §5: the tag signed and pushed
web/release.sh watch 0.2.0                              # §6: the release run followed
web/release.sh check 0.2.0                              # §7: what it published checked
web/release.sh publish 0.2.0 docs/release/notes-0.2.0.md  # §8: the release published
web/release.sh next 0.3.0                               # §9: main moved to 0.3.0-dev
web/release.sh deploy 0.2.0                             # §10: DEPLOY.md run with the release
```

Each call prints one line for each thing it checks or does, then one verdict line, and its
exit status repeats the verdict:

```text
ok    ghcr.io/mojokata/moolakata is public
FAIL  ghcr.io/mojokata/moolakata-courier is private (https://github.com/orgs/MojoKata/packages/container/moolakata-courier/settings: Danger Zone › Change visibility › Public)
release.sh check: FAILED: 1 problem
```

A `FAIL` line says what failed and, in brackets, how to fix it; each section below has a table
of its call's failures and what to do about each. A `todo` line names a step the call cannot
do alone, for a person to do. A call that refuses before it starts (a version not given, a
question answered no) prints its `FAIL` line on standard error, then the verdict.

Between the calls, some steps stay a person's: the release's documents brought up to date (§3
step 5), its notes (§4), each pull request merged, a new image's package made public on
ghcr.io once (§6), the tests of the test plan no host runs by itself (§10), and the upkeep
(§12). The calls that come in only when something needs them are `copy` and `attach` (§11),
and `check-docker-hub`, `check-ghcr` and `token` (§12).

## 1. Before you start

Settings, plans, limits and commands on GitHub and Docker Hub change over time. Each one
below links to the page it comes from, so recheck that page when a step stops matching what
you see.

- **Write access to `MojoKata/MoolaKata`.** The release and its tag are made there; a fork
  can open the release's pull request but not tag it.
- **A GPG key on your GitHub account** (**Settings › SSH and GPG keys**), to sign the tag
  (§5). See GitHub's [signing tags](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-tags)
  and [signature verification](https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification).
- **[`gh`](https://cli.github.com/)**, GitHub's command line. Get it from
  [cli.github.com](https://cli.github.com/) (for Linux, its
  [install page](https://github.com/cli/cli/blob/trunk/docs/install_linux.md) adds GitHub's
  package repository), and sign in once with `gh auth login`. `gh release verify` (§8) needs
  [version 2.81](https://github.com/cli/cli/releases/tag/v2.81.0) or later.
- **Docker** with buildx, to check what was published (§7).
- **A checkout set up for development** (`web/dev.sh setup`, `DEVELOP.md`), for the regenerated
  files and `web/check`. Its remote for MojoKata/MoolaKata is called `upstream` below. In a
  clone of MojoKata/MoolaKata itself, that remote is `origin`. `web/release.sh` finds that
  remote by its address, whatever it is called.
- **The setup done once**, recorded in [`GENESIS.md`](GENESIS.md) with the steps and what was
  chosen. That covers the organization's package creation setting, the Actions settings,
  the rulesets on release tags and on `main`, immutable releases, the packages made public
  on ghcr.io, and Docker Hub's account, repositories, token and `docker-hub` environment.
  `web/release.sh setup` checks it (§12).
- **A Docker Hub token of `mojokata`'s with Read, Write, Delete**, kept in the maintainers'
  password manager, for the calls that make or describe Docker Hub's repositories (`prepare`,
  `publish` and `setup` run `check-docker-hub`, §12). It is asked for when one of them has
  something to change, or read from `DOCKERHUB_TOKEN`, and never kept or printed. It is not the
  `docker-hub` environment's token, which `release.yml` copies images with and which has no
  Delete (GENESIS.md §5 step 3).

## 2. Pick the version

MoolaKata uses [semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH` (`1.4.2`),
tagged `v` and the same numbers (`v1.4.2`). `release.yml` refuses a tag that isn't `v`
followed by `web/VERSION`'s text.

1. **MAJOR**: the upgrade needs something from the people who run or use the server, beyond
   changing the tag and unlocking. Examples are a migration that needs a step by hand or a
   guide, a configuration key to edit, a new mount, re-pairing the connector, and linked
   servers that must upgrade together. The release ships with its guide, and its notes open
   with it (§4).
2. **MINOR**: new features.
3. **PATCH**: fixes.

Any of them can carry a migration that the server runs by itself at the unlock. Once that
migration has run, an older release refuses the database. Going back then means restoring the
copy made before the upgrade (`operations.md` §3), and the notes' **Upgrading** section says
so. This lists the migrations since the last release. Read each one to decide whether any of
them needs something from people:

```sh
git fetch upstream --tags
last=$(git describe --tags --abbrev=0 --match 'v[0-9]*' upstream/main)   # the last release's tag
git diff --stat "$last"..upstream/main -- web/server/src/moolakata/store/alembic/versions/
```

**The last release** is the one the compose files name between releases (below), and `$last`,
here and in §3 and §4, is its tag (`v0.2.0` once 0.2.0 is out). 0.1.0's release and tag were
deleted (GENESIS.md §6), so for 0.2.0, with no earlier release published, `git describe` finds
nothing and `$last` is the commit 0.1.0 was built from instead: `last=38397b7c75ad`.

The rule holds from 0.2.0 on, with no exception for 0.x. 0.1.0 was withdrawn, and 0.2.0 is a
new install: 0.1.0's revisions were folded into 0.2.0's first one. The first upgrade that
needs a guide
is 1.0.0, unless 1.0.0 is released earlier by choice. What marks a release for testers is
being a pre-release on GitHub (§8) and the README's **Release** line, not its number.

**Tags.** Each image gets exactly its version's tag on both registries (`0.2.0`), the one
installs name. ghcr.io also holds the build's own per-architecture tags (`0.2.0-amd64`,
`0.2.0-arm64`), which the version's tag is joined from (§6) and no install names. A build run
again after a failure replaces them only until `0.2.0` exists (§11). There is no `latest`, and
once the version's tag exists no tag moves. A server starts locked after every update (S15.4), so an automatic update
would leave it waiting for its phrase. Every upgrade should be someone's decision.

A version is never reused. Browsers keep the app's files for a year under `/ui/v/<version>/`,
and testers may already have pulled the images under that tag. A second build under the same
version would be served stale to the first group and silently replaced for the second.

**Between releases.** As soon as a release is published, `main` moves to the next minor
release with `-dev` (§9): once 0.2.0 is out, `web/VERSION` and the connector's version say
`0.3.0-dev`, so no build from `main` carries a released version. A `-dev` build's files
change under one version, so the server sends them without the year's cache (S17.3.5). The
next release's pull request gives the version the number this section picks, which may be a
patch or a major instead (§3 step 2). Until then the compose files, `DEPLOY.md` and
`operations.md` name the last release, since that is what they install. The tests check that
the compose files and `DEPLOY.md` name one release: `web/VERSION`'s on a release's commit, and
an earlier one between releases.

## 3. The release's pull request

1. **Branch from an up-to-date `main`**: `git switch -c release-0.2.0 main` once `main`
   matches MojoKata's.
2. **`web/release.sh prepare 0.2.0`** makes the branch ready, then checks it. It first sets
   the version everywhere it is written by hand, when the tree does not say it yet:
   `web/VERSION` (the server's version, which the app, the API's document and the release
   workflow all read), the connector's `connector/pyproject.toml` and
   `connector/moolakata_connector/__init__.py`, and Courier's `courier/pyproject.toml` and
   `courier/moolakata_courier/__init__.py` go from the `-dev` version (§9) to the release's.
   The image tags in every `web/install/compose*.yaml` file, the two TrueNAS catalog apps'
   `ix_values.yaml` and `app_version`s in `publish/truenas/`, `docs/DEPLOY.md`,
   `docs/operations.md` and the README's **Release** line go from the last release to this
   one. The last release is read from the compose file, which names it until this step (§2),
   so no tag is needed for it. `DEPLOY.md`'s second paragraph, which says the release its
   steps were run with, keeps the last one until `deploy` runs them with this one (§10). Then
   it regenerates the API's OpenAPI document (S13.8.9), which carries the version. A second run
   sets nothing and only checks. Each of these is a line:

   | Line | What it checks | On `FAIL` |
   |---|---|---|
   | `set 0.2.0 in <file>` | a file it moved to the release | (never fails) |
   | the version not set | `web/VERSION` is a `-dev` version to move from | set `web/VERSION` to the release's `-dev` version (§9), or the release's, by hand |
   | the versions say 0.2.0 | the five files above | set the version in each file it names |
   | the install files and documents name 0.2.0 | every image tag, release tag and catalog version in the install files and documents | change each file it names to the release |
   | the base image's digest | the pinned digest is Docker Hub's current one (S17.8.5) | merge the open pull request *The base image moves to its current digest*, which the weekly base image workflow opens whenever the digest moves; or run `web/dev.sh base-update --packages` on this branch and commit what it writes |
   | the generated code is current | the API's document, the browser's types and its messages | `web/dev.sh codegen`, and commit what it writes |
   | `docs/release/notes-0.2.0.md` | the notes are there, with *What's new*, *Tried by hand* and *Images* | write them from §4's starting point |
   | `docker.io/mojokata/<image>` | each image's Docker Hub repository (§12's `check-docker-hub`) | its own bracket says; a repository that is missing is made once a token of the account's is given (§1) |

   Then read the diff for the lines that need a person's judgment. The README's **Release**
   line still says *a pre-release for testers*: keep that unless this release is meant for
   households to rely on. The `0.1.0`s left in the dev seed (`seed_connector.py`), in the tests
   and in the hand-written mockup are sample data, and stay as they are.
3. **The base image** (S17.8.5). The three Dockerfiles pin `python:3.14-slim-bookworm` by
   digest. Each week `.github/workflows/base-image.yml` asks Docker Hub whether the tag moved
   (`web/dev.sh base-update check`). When it has, the workflow moves it (`web/dev.sh
   base-update --packages`), which writes the new digest into each Dockerfile, records the
   move in `web/audit.json` and rewrites the base image's row in `docs/dependencies.md` (the
   date it last moved and what the move picked up; `web/check` fails when the two disagree),
   and opens a pull request whose description lists the Debian packages that changed, for
   the release notes. `prepare` refuses a release whose digest is not current (step 2).
4. **The generated code.** `prepare` regenerates the API's document when it sets the version,
   and checks it after (step 2). (The generated mockup isn't committed: CI builds it, with the
   version, on the release's pull request.)
5. **Bring every document that goes with the release up to date**, in this same pull
   request. Its documents describe the release from the moment it is tagged. Start from
   what changed since the last release, `git log --oneline "$last"..upstream/main` (§2), and
   check each document against it:
   1. **README**: the **Release** line; **`DEVELOP.md`**: the
      **Status** paragraph.
   2. **`docs/DEPLOY.md`**: every step the release changed (a setting, a screen, a port, a
      file), and new screenshots of the screens that now look different. Its second
      paragraph waits for §10.
   3. **`docs/operations.md`**: the runbook for anything the release changed, such as
      upgrading, commands, configuration keys and backups.
   4. **`docs/test-plan.md`**: a test for anything new that the build can't try by itself.
   5. **The app's guides** (`web/ui/guides/`), which ship inside the image. Each screen the
      release changed must still read true. Their screenshots are main's CI's, taken into the
      image from main's check run of the tagged commit; nothing to retake.
   6. **`docs/api.md`, `docs/connector/protocol.md`, `docs/courier/protocol.md` and
      `docs/link-protocol.md`**: every change to the API, the connector's or Courier's
      protocol or the link protocol since the last release. The release notes say what each
      change means for a server and a connector or Courier, or for two linked servers, that
      are at different releases (§4).
   7. **`docs/dependencies.md`**: the base image's row (step 3), and any library whose
      **Revisit** has come due.
   8. **`docs/requirements/`**: they carry no versions, so nothing changes for the release
      itself. Check that the README's tables of gaps and open questions match what this
      release leaves open.
6. **Run every check**: `web/check`, which takes about 20 minutes, and look for its last line,
   `all checks passed`. A compose file or a `DEPLOY.md` tag left at the old version fails
   `test_install.py`.
   The generated mockup's crawl sometimes fails: a Playwright route-handler error, or a
   screen that *drew nothing in 20 s*. When that is the only failure, run it again alone,
   `web/check app-mockup`.
7. **Commit and open the pull request** against `MojoKata/MoolaKata`'s `main`, titled
   `Release 0.2.0`. Because it touches `web/install/`, two workflows run on it: `check`
   (`web/check`, about half an hour) and `release`, which builds the three images and smoke-runs
   them on both architectures without pushing anything. A green pull request means the tag
   will build.
8. **Squash-merge it.** Nothing else should merge between this and the tag. If something
   does, the tag goes on the release's commit rather than on `main`'s head (§5).

## 4. The release notes

The notes tell a tester what changed, how to upgrade, and what was tried by hand. Write them
before tagging, so the release page is complete the moment it appears. They are kept in the
repository too, as `docs/release/notes-<version>.md` (`notes-0.2.0.md`), committed before the
tag and completed there as the release's last pull requests land, so the notes never live only
on one disk or on the release page. A starting point:

```markdown
For testers. A new install follows docs/DEPLOY.md; a server you already run upgrades with
DEPLOY.md §6, then unlocks.

## Before you upgrade
(A major release only: what the upgrade needs from you, step by step.)

## What's new
- (one line for each pull request merged since the last release)

## Upgrading
(A release with a migration:) At its first unlock the server copies its database to
data/pre-upgrade/ and migrates it by itself; an older release can't open it after that, so
going back means restoring that copy (docs/operations.md §3). (A release without one:) Going
back is setting the old tag again. The connector and Courier take the same version.

## Compatibility
(What a server at this release and a connector or linked server at the last one do
together, or that both must be upgraded.)

## Tried by hand (docs/test-plan.md)
Run: T10 on Proxmox VE 9.2 with a Debian 13 guest; T11 on TrueNAS 25.10.7 (by whom).
Not run: T1–T9, T12–T15.

## Images
ghcr.io/mojokata/moolakata:0.2.0, ghcr.io/mojokata/moolakata-connector:0.2.0 and
ghcr.io/mojokata/moolakata-courier:0.2.0, for amd64 and arm64, each with a build-provenance
attestation:
gh attestation verify oci://ghcr.io/mojokata/moolakata:0.2.0 -R MojoKata/MoolaKata \
  --signer-workflow MojoKata/MoolaKata/.github/workflows/release.yml \
  --source-ref refs/tags/v0.2.0 --deny-self-hosted-runners
```

- **Before you upgrade**: a major release's guide (§2), placed first so that nobody
  upgrades without reading it. Leave the section out of any other release.
- **What's new**: list the pull requests since the last release with
  `git log --format='- %s' "$last"..upstream/main` (§2). Each squash commit's subject ends in
  its number, and GitHub links `(#9)` to the pull request. GitHub's own list, with authors,
  comes from `gh api repos/MojoKata/MoolaKata/releases/generate-notes -f tag_name=v0.2.0
  -f previous_tag_name="$last" --jq .body`
  ([generate release notes](https://docs.github.com/en/rest/releases/releases#generate-release-notes-content-for-a-release))
  once the last release has a tag. With none, as for 0.2.0, GitHub has no release to start
  from, so use the `git log` list.
  Add the base image's move from §3 step 3, naming the Debian packages it picked up.
- **Compatibility**: comes from the protocol changes found in §3 step 5.
- **Tried by hand**: the manual test plan requires every release to say which of its tests
  were run, by whom and on what, and which were not ([`test-plan.md`](test-plan.md)). That includes T7, the arm64
  image on household hardware, which no runner replaces.
- Link to the documents at the tag (`https://github.com/MojoKata/MoolaKata/blob/v0.2.0/docs/DEPLOY.md`),
  so a later change on `main` doesn't move the instructions under an old release.

## 5. Tag the release

The tag and the release are made separately, about five minutes apart:

1. The maintainer signs the tag by hand with their own GPG key and pushes it (this section).
2. The push starts `release.yml`. It builds the three images, smoke-runs them, publishes them to
   ghcr.io, and joins and attests each one. It writes the release's manifest, `release.json`
   (the version, each image's digest, each file's SHA-256), and attests it. It then copies the
   images to Docker Hub with the same digests, and drafts the GitHub release with the tag's
   install files and the manifest attached (§6).
3. The maintainer checks the published images (§7).
4. Only then does the maintainer publish the draft with its notes, using `gh release edit`
   (§8).

Until that last step there is only a draft, which only people with write access can see.
Testers see nothing, never a release page without its images. A failed build can be fixed
and tagged again under the same version (§11). Once published, the release is immutable
(GENESIS.md §3 step 3). Its tag and files are locked for good, and only its title and notes
can still change. GitHub's **Draft a new release** form isn't used at any point, because a
tag it makes carries no signature.

`web/release.sh sign 0.2.0` does the three steps below. It tags the head of MojoKata's
`main`, or the commit given after the version (`web/release.sh sign 0.2.0 <commit>`, step 1).
It checks that the commit is on `main` and that `main`'s `check` passed on it, as
`release.yml` does before it builds, that `web/VERSION` says `0.2.0` there, and that no
`v0.2.0` exists yet. It shows the commit, its check run, the tagger and the key, and asks
before signing and again before pushing. Run it where your own GPG key and your own push
access are, since the tag carries the signature of whoever runs it.

1. **Find the release's commit**:

   ```sh
   git fetch upstream
   git log --oneline -1 upstream/main       # Release 0.2.0 (#NN)
   ```

   If something merged after the release's pull request, tag that pull request's commit
   instead of `upstream/main`.
2. **Sign the tag**, and check its signature:

   ```sh
   git tag -s v0.2.0 -m "MoolaKata 0.2.0" upstream/main
   git tag -v v0.2.0                        # gpg: Good signature from …
   ```

   GitHub shows the tag as **Verified** when two things hold. The key must be on your GitHub
   account. The tagger's email (`git config user.email`) must be one of the key's addresses,
   verified on that account
   ([signature verification](https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification)).
3. **Push the tag.** The push starts `release.yml` (§6):

   ```sh
   git push upstream v0.2.0
   ```

| `FAIL` | What to do |
|---|---|
| `<commit> is not on MojoKata/MoolaKata's main` | tag the release's merged commit: its pull request's squash commit on `main` |
| `web/VERSION at <commit> says …` | the release's pull request did not set the version: `prepare` it again (§3) and merge that |
| `v0.2.0 is already on MojoKata/MoolaKata` | the version is tagged; a wrong tag is deleted as §11 says |
| `v0.2.0 is already a tag here, never pushed` | `git tag -d v0.2.0`, then sign again |
| `main's check has not passed on <commit>` | wait for `main`'s `check` on that commit, or rerun it; `release.yml` would refuse the tag |
| `the tag not signed` or `its signature does not check` | gpg's words say why: a key that expired, or no `user.signingkey` (§12) |
| `nothing done: answered no` | nothing was signed; run it again to sign |
| `v0.2.0 is signed here, not pushed` | `git push upstream v0.2.0`, or `git tag -d v0.2.0` |

## 6. Watch the workflow

**Actions › release** shows the tag's run. `web/release.sh watch 0.2.0` follows it in the
terminal, names any job that failed, then lists the draft's files, and last checks that each
image's package on ghcr.io is public (§12's `check-ghcr`). It runs:

```sh
gh run watch -R MojoKata/MoolaKata "$(gh run list -R MojoKata/MoolaKata --workflow release.yml \
  --branch v0.2.0 --limit 1 --json databaseId --jq '.[0].databaseId')"
```

Five jobs, after **changes**, which on a tag only reads the commit's tree and lets the builds
run (a pull request's run skips its builds when a passing run built the same tree,
S17.10.2; a tag's never does). One more, **the tree it built, kept**, runs on a pull
request only, so it shows as skipped. The first three took about two minutes in all at 0.1.0:

1. **build and smoke (amd64)** and **build and smoke (arm64)**, side by side, on runners
   of their own architecture. Each first checks that the tag names `web/VERSION`, then runs
   `smoke.sh`, then builds its architecture's bundle, then pushes its images as `0.2.0-amd64`
   or `0.2.0-arm64`. It refuses to push once `0.2.0` exists on ghcr.io, since a rebuild would
   move it to new digests. The bundle, `moolakata-0.2.0-<arch>.bundle.tar`, is the Dockerfile's
   `bundle` stage: the server's wheel, every dependency's wheel for that architecture, fetched
   by the lock's hashes, the lock itself (`requirements.txt`), the pages as the image serves
   them, and a `manifest.json` naming the version, architecture, Python and each wheel's
   SHA-256. It is kept as the run's artifact for a day, for the next two jobs.
2. **one tag per image, attested**, once both have passed. It joins each image's two
   architectures under `0.2.0` and attests each joined image, then makes one attestation that
   names both bundles, each by its file's name and SHA-256. It refuses when `0.2.0` already
   names another index than the one the two builds make. Last, it gathers what the release
   attaches under the names it is attached by, and writes **the release's manifest**,
   `release.json` (S17.10.2), from what it just built and `web/install/images.json`:

   ```json
   {"manifest": 1, "version": "0.2.0", "commit": "<the tag's commit>",
    "images": {"moolakata": {"digest": "sha256:…",
                             "registries": ["ghcr.io/mojokata/moolakata", "docker.io/mojokata/moolakata"]}, …},
    "files": {"compose.yaml": "sha256:…", …, "moolakata-0.2.0-amd64.bundle.tar": "sha256:…", …}}
   ```

   `version` is `web/VERSION`'s text, each image's digest is the join's on ghcr.io, which the
   Docker Hub copy keeps, and `files` names every file the release attaches but the manifest
   and its attestation. It refuses two files of one name. It attests the manifest as it does the
   bundles, and its attestation goes beside it as `release.json.sigstore.json`. `check`,
   `publish` and `deploy` hold the release to the manifest, rather than working out what it
   should be each their own way. Its writer is
   `web/server/src/moolakata/dev/release/manifest.py`, which needs Python alone.
3. **the images copied to Docker Hub**, after that. It copies the three joined images to
   `docker.io/mojokata/…:0.2.0` as they are, and checks that each copy's digest is the
   original's. It refuses a Docker Hub tag that already names another digest. The
   attestations were made for those digests, so they verify the copies too. It runs in the
   `docker-hub` environment, the only place Docker Hub's token can be read (GENESIS.md §5).
   If Docker Hub is not set up yet, the job copies nothing and leaves a warning on the run;
   an image whose repository is not on Docker Hub yet (GENESIS.md §5 step 2) is left out the
   same way, with a warning naming it, and the others are copied. `web/release.sh
   check-docker-hub` makes the repository (§12), then
   `web/release.sh copy 0.2.0` (§11).
4. **the release drafted, with the tag's install files**, beside the copy. It drafts the
   release *MoolaKata 0.2.0* and attaches exactly what the manifest names, from the tagged
   commit and the run, with the manifest:
   1. the `compose*.yaml` files;
   2. the example `moolakata.toml`;
   3. the proxy examples (`Caddyfile`, `nginx.conf`, `haproxy.cfg`);
   4. each architecture's bundle, with the bundles' attestation beside it as
      `moolakata-0.2.0-<arch>.bundle.tar.sigstore.json`. A linked server fetches both from the
      release and checks the one against the other before it installs anything (S11.10.1),
      so a worker is installed from GitHub alone;
   5. `release.json` and its attestation, `release.json.sigstore.json`.

   This is the only job whose token can write to the repository. The ruleset (GENESIS.md §3
   step 2) still keeps it from creating or moving a release tag. The draft shows under
   **Releases** to people with write access, or with `gh release list -R MojoKata/MoolaKata`.

![0.1.0's run of release.yml: the two builds, then the joining and attesting](release/release-run.png)

The picture is 0.1.0's run, which had only the first three jobs. From 0.2.0 on, the Docker Hub
copy and the draft follow the joining job.

A failure says which step failed in the run's annotations (the job's page, or
`gh api repos/MojoKata/MoolaKata/check-runs/<job id>/annotations`). §11 says what to do next.

| `FAIL` | What to do |
|---|---|
| `no release.yml run for v0.2.0 yet` | the tag was not pushed: `sign` pushes it (§5) |
| `release.yml's run of v0.2.0 failed` | each failed job is listed below the line with its page; §11 says what to do for each job |
| `no draft release for v0.2.0` | the drafting job did not finish: §11 |
| `ghcr.io/mojokata/<image> is private` | an image's first release run makes its package private (GENESIS.md §4): on the package's settings page the line names, **Danger Zone › Change visibility › Public**, then run `watch` or `check` again. For 0.2.0 this is Courier's package, the first time |
| `ghcr.io/mojokata/<image> is not on ghcr.io yet` | the run did not push it: its build job failed (§11) |

## 7. Check what was published

`web/release.sh check 0.2.0` runs these checks and prints a line for each, `ok` or `FAIL`,
for every image of `web/install/images.json`, and checks last that each package on ghcr.io
is public. It first downloads the draft's `release.json` and verifies it as the images are
verified: written by this repository's `release.yml` from the tag `v0.2.0`, on GitHub's own
runners. Then each image's digest on both registries must be the one the manifest names, and
the draft's files must be the manifest's, each by its name and SHA-256, nothing missing and
nothing more. If anything fails, don't publish the release (§11). It checks the Docker Hub copies'
attestations at `registry-1.docker.io`, the address Docker Hub's registry answers on, because
`gh` reads `docker.io` as `index.docker.io`, which some networks block. Its pulls use an empty
Docker configuration, so they sign in nowhere and leave your own logins as they are. By hand:

```sh
for registry in ghcr.io docker.io; do
  for image in moolakata moolakata-connector moolakata-courier; do
    docker buildx imagetools inspect $registry/mojokata/$image:0.2.0                # linux/amd64 and linux/arm64
    gh attestation verify oci://$registry/mojokata/$image:0.2.0 -R MojoKata/MoolaKata \
      --signer-workflow MojoKata/MoolaKata/.github/workflows/release.yml \
      --source-ref refs/tags/v0.2.0 --deny-self-hosted-runners
  done
done
docker logout ghcr.io && docker pull ghcr.io/mojokata/moolakata:0.2.0            # pulls without signing in
docker logout docker.io && docker pull docker.io/mojokata/moolakata:0.2.0
```

1. Each `inspect` lists both platforms under one index, and shows the same digest on both
   registries.
2. Each `verify` passes only for an image that this repository's `release.yml` built from the
   tag `v0.2.0`, on GitHub's own runners
   ([`gh attestation verify`](https://cli.github.com/manual/gh_attestation_verify)). The
   image's attestation was signed through Sigstore by the workflow's own identity, so no key
   is kept anywhere. It is kept in GitHub's attestation store, where `gh attestation verify`
   finds it by the image's digest, rather than as a tag beside the image: on ghcr.io such a
   tag (`sha256-<digest>`) would show as the package's newest version. Docker's own signing,
   Content Trust, isn't used: Docker is
   [retiring it](https://www.docker.com/blog/docker-content-trust-retirement-and-migration-guidance/).
3. The anonymous pulls prove both registries serve the images to anyone.
4. Each bundle on the draft verifies against the attestation beside it, as built by
   `release.yml` from the tag on GitHub's own runners, which is what a linked server checks
   before it installs one:

   ```sh
   gh release download v0.2.0 -R MojoKata/MoolaKata -p 'moolakata-0.2.0-*.bundle.tar*' -D /tmp/v0.2.0
   for arch in amd64 arm64; do
     f=/tmp/v0.2.0/moolakata-0.2.0-$arch.bundle.tar
     gh attestation verify "$f" --bundle "$f.sigstore.json" -R MojoKata/MoolaKata \
       --signer-workflow MojoKata/MoolaKata/.github/workflows/release.yml \
       --source-ref refs/tags/v0.2.0 --deny-self-hosted-runners
   done
   ```

| `FAIL` | What to do |
|---|---|
| `<ref>: both platforms` | the join did not make the index, or the copy is missing: §11's joining job or Docker Hub job |
| `the same digest on both registries` | the Docker Hub copy is missing or another: `web/release.sh copy 0.2.0` (§11), which refuses a tag of another digest |
| `<ref>: the strict attestation check` | the image was not built by this release's run: do not publish; §11's *something wrong with the joined images* |
| `<bundle> is on the release` or its attestation check | the drafting job did not attach it, or attached another: §11's drafting job |
| `<ref> pulled without signing in` | its repository is not public: `check-ghcr`, `check-docker-hub` (§12) |
| `ghcr.io/mojokata/<image> is private` | as in §6 |

## 8. Publish the release

Once §7's checks pass, publish the draft that §6 made, with the notes from §4 saved as
`notes-0.2.0.md`. Then check what GitHub attested. `web/release.sh publish 0.2.0
notes-0.2.0.md` does all of it: it first verifies the draft's `release.json` as `check`
does (§7), and refuses a draft without one that verifies. Then it checks that the draft holds
exactly the files the manifest names, each by its name and its SHA-256, so a file replaced on
the draft under the same name is caught before publishing locks it. It then asks for the tag
to be typed back before publishing, and verifies the release and each of its files
afterwards, the manifest among them. By hand:

```sh
gh release edit v0.2.0 -R MojoKata/MoolaKata --draft=false --prerelease \
  --notes-file notes-0.2.0.md
gh release verify v0.2.0 -R MojoKata/MoolaKata                   # the release attestation GitHub signed
gh release download v0.2.0 -R MojoKata/MoolaKata -p compose.yaml -D /tmp/v0.2.0
gh release verify-asset v0.2.0 /tmp/v0.2.0/compose.yaml -R MojoKata/MoolaKata   # one of its files
```

Keep `--prerelease` while releases are for testers (0.1.0 was one), and leave it out for a
release meant for households (`web/release.sh publish 0.2.0 notes-0.2.0.md --households`).

![0.1.0's release page: a pre-release, its tag and commit, its notes and its files](release/release-page.png)

This is 0.1.0 (its release since deleted), published through GitHub's web form before
releases were drafted with their files; its eight install files were attached afterwards
(`web/release.sh attach`). It shows the pre-release badge, the tag and the commit, the notes,
and under **Assets** the eight files, each with its SHA-256, beside the two source archives
GitHub adds to every release. From 0.2.0 on, the **Assets** also list the two bundles with
their attestations, and `release.json` with its own.

Publishing makes the release immutable. From then on its tag can't be moved or deleted,
nothing can be attached to it or removed from it, and deleting the release would retire its
version for good
([immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)).
Its title and notes can still be edited, with `gh release edit` or the release page's
**Edit**
([managing releases](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)).
The commands are in `gh`'s manual: [`release edit`](https://cli.github.com/manual/gh_release_edit),
[`release verify`](https://cli.github.com/manual/gh_release_verify) and
[`release verify-asset`](https://cli.github.com/manual/gh_release_verify-asset). GitHub's
[verifying release integrity](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/secure-your-dependencies/verify-release-integrity)
explains what they check.

Last, `publish` **moves Docker Hub's pull commands to the new tag.** Each repository's overview
on Docker Hub shows `docker pull mojokata/<image>:<version>` (GENESIS.md §5 step 2), and
nothing else updates it. `publish` runs `check-docker-hub 0.2.0` (§12), which sets each
overview to `web/install/images.json`'s with its pull command naming `0.2.0`, once the
account's token with Read, Write, Delete is given (§1) and the change is confirmed. A
**Status** line the release changes (from *alpha*, say) is changed in that file first, in the
release's pull request.

| `FAIL` | What to do |
|---|---|
| `the release notes' file (§4) is missing or empty` | name the notes' file: `docs/release/notes-0.2.0.md` (§4) |
| `v0.2.0 has no draft release to publish` | `watch` says why (§6); a release published already is not published again |
| `release.json is on v0.2.0's release` | the joining job did not write it or the drafting job did not attach it: §11 |
| `release.json: the strict attestation check` | the manifest was not written by `release.yml` from the tag: do not publish; delete the draft and run the release again (§11) |
| `release.json names v0.2.0` | the manifest says another version: the tag was made on the wrong commit (§11) |
| `the draft's files are release.json's, by name and SHA-256` | its bracket lists each difference, the manifest's side and the draft's: a file replaced or added on the draft is removed (`gh release delete-asset`), and the drafting job is run again for one missing (§11) |
| `nothing done: v0.2.0 was not typed` | nothing was published; run it again |
| `the release's attestation` | immutable releases are off (`setup` says so): turn them on (GENESIS.md §3 step 3), then `gh release verify v0.2.0` |
| `<file> verified against the release` | the file on the release is not the one GitHub attested: do not announce the release; §11's *something wrong after the release is published* |
| `docker.io/mojokata/<image>: its overview differs` | give the token when asked, or set `DOCKERHUB_TOKEN`, and run `web/release.sh check-docker-hub 0.2.0` |

## 9. Open the next version

As soon as the release is published, `main` moves on to the next minor version with `-dev`
(`0.3.0-dev` after 0.2.0), so that nothing merged from then on builds under the release's
number (§2). It waits until the release is published because a failed build is tagged again
under the same version (§11). The next release's pull request gives the version the number
it really takes (§3 step 2).

1. **Branch from an up-to-date `main`**: `git switch -c next-0.3.0 upstream/main`.
2. **Set the version**: `web/release.sh next 0.3.0`. It checks that `web/VERSION` names a
   published release and that `0.3.0` comes after it. It then writes `0.3.0-dev` into
   `web/VERSION`, `connector/pyproject.toml`, `connector/moolakata_connector/__init__.py`,
   `courier/pyproject.toml` and `courier/moolakata_courier/__init__.py`, and regenerates the
   API's document, `web/ui/api/openapi.json`.
3. **Run every check** (`web/check`), then commit and open the pull request, titled
   `Open 0.3.0-dev`, and squash-merge it. The compose files and the documents still name
   the published release, which is what they install.

| `FAIL` | What to do |
|---|---|
| `web/VERSION says …, not a release` | `next` runs once, from the release's commit: `main` is at a `-dev` version already |
| `v0.2.0 is not published yet (§8)` | publish it first; a failed build is tagged again under the same version (§11) |
| `0.3.0 does not come after 0.2.0` | give the next version |
| `<file> says 0.3.0-dev` | the file did not say the release: set `0.3.0-dev` there by hand |
| `the API's document regenerated` | `web/dev.sh codegen` |

## 10. Run DEPLOY.md with the release

The release isn't finished until its documented install has been run with the published
images. `web/release.sh deploy 0.2.0` runs it:

1. Before it touches any host, it downloads the published release's `release.json` from
   `https://github.com/MojoKata/MoolaKata/releases/download/v0.2.0/`, verifies it as `check`
   does (§7), and checks that its `version` is `0.2.0`. Its digests are what every host must
   end up running; each install file deploy reads itself (`compose.truenas.yaml` and
   `compose.connector-truenas.yaml`, which DEPLOY.md §4.2 and §8.2 show to paste), and each
   `compose.tls.yaml` a Docker host fetches, must be the manifest's by its SHA-256.
2. On each host, it **upgrades a test server** at the last release as `DEPLOY.md` §6 says
   (its images' tags moved, the server and Courier started again, unlocked with the phrase,
   the connector started and unlocked with its words), and **installs one fresh** as §3.3
   (a Docker host) or §4 and §8.2 (TrueNAS, through its API) say, its welcome and its
   connector's welcome gone through (§5, §8.1). Each server then says `0.2.0`, Courier pairs
   beside the new one by itself and says `0.2.0` (§9.2), the connector's page shows `0.2.0`,
   and each container runs the digest the manifest names.
3. It photographs the app's sidebar, which shows the version under the household's name, and
   the connector's page, which shows it beside its name, from the first fresh install:

   ![The version in MoolaKata's sidebar](release/version-app.png)

   ![The version on the connector's page](release/version-connector.png)

4. It **records the run**: on a branch `deployed-0.2.0` of MojoKata's `main` (a worktree in
   `web/.dev/deploy/0.2.0/record`), it writes `DEPLOY.md`'s second paragraph, naming this
   release and the hosts it was run on, puts the two screenshots in `docs/release/`, and
   commits them. Once asked, it pushes the branch to your fork (or MojoKata's repository, with
   no fork) and opens the pull request *0.2.0 is published: DEPLOY.md run with the release
   itself*. Every other document already went with the release (§3 step 5), so the only other
   changes are fixes the run found.
5. It prints the notes' **Tried by hand** lines for the test plan's items it ran (T10, T11),
   and the ones not run. Add them, with any test run by hand, to `notes-0.2.0.md`, then
   `gh release edit v0.2.0 -R MojoKata/MoolaKata --notes-file notes-0.2.0.md`.

The hosts are the ones in `web/.dev/deploy.toml` (or the file `--hosts` names), a file of your
own that git ignores, which holds no secret: a phrase, words or a password is in a file of its
own, in the environment, or asked for. Each `[[host]]` is a Docker host reached over SSH with
a key that signs in unasked (or this machine), or a TrueNAS reached through its API:

```toml
[[host]]
name = "pve"                  # how the report names it
kind = "docker"               # a Docker host, DEPLOY.md §3 (its VM and Docker already there)
ssh = "debian@192.168.1.50"   # ssh's destination; left out: this machine
address = "192.168.1.50"      # the address browsers use
on = "Proxmox VE 9.2 with a Debian 13 guest and Docker Engine 29"   # DEPLOY.md's words
test = "T10"                  # the test plan's item the run counts as, if any
upgrade = "~/moolakata"       # a server at the last release, upgraded as §6 says
phrase = "~/.config/moolakata/pve.phrase"   # its recovery phrase (asked when left out)
words = "~/.config/moolakata/pve.words"     # its connector's words (asked when left out)
fresh = "~/moolakata-fresh"   # a folder for a new install as §3.3 says, deploy's own
port = 37383                  # the new install's port, beside the upgraded one's
connector_port = 37384

[[host]]
name = "nas"
kind = "truenas"              # DEPLOY.md §4 and §8.2, through TrueNAS's API
api = "https://192.168.1.20"  # its web UI's address
user = "truenas_admin"
password_env = "MK_NAS_PASSWORD"   # the environment variable holding the password
address = "192.168.1.20"
on = "TrueNAS Community Edition 25.10.7"
test = "T11"
pool = "tank"
upgrade = "moolakata"         # the custom app installed from DEPLOY.md §4.2's YAML
fresh = "mkdeploy"            # a new custom app, with its own datasets under the pool
port = 37383
connector_port = 37384
```

A host needs `name`, `kind`, `address`, `on`, and `upgrade` or `fresh` or both; a TrueNAS host
needs `api`, `user` and `password_env` too. A fresh install beside an upgraded one takes ports
of its own, and on TrueNAS its own datasets and networks. `deploy` reads the whole file first
and names every problem in it at once. `--only pve` runs the hosts named; `--no-record` leaves
the branch and the pull request out. `--lab` runs on the lab's two hosts instead: this
machine's Docker, on ports 37393 and 37394, and the TrueNAS lab's VM (`web/dev.sh truenas-lab
up` first, test-plan.md), whose images the lab built are removed first so that it pulls the
published ones. A new install's sign-in, phrase and connector words are kept in
`web/.dev/deploy/0.2.0/<host>/`, readable by your account alone, so the test server can be
opened later.

What `deploy` cannot do alone is a `todo` line naming the step: making the VM and installing
Docker (DEPLOY.md §3.1, §3.2), TrueNAS's pool and Apps (§4.1), an unlock whose phrase or words
it was not given, Settings › Courier of an upgraded TrueNAS server (it has no sign-in there),
and the record's push when not asked at a terminal.

| `FAIL` | What to do |
|---|---|
| `no hosts: web/.dev/deploy.toml is not there` | write it in the shape above, or run with `--lab` |
| `<host>: <setting> …` | the hosts file's problem, each named: fix the file |
| `release.json downloaded from …` | the release is not published yet (§8), or this machine cannot reach `github.com` and `release-assets.githubusercontent.com` |
| `release.json: the strict attestation check` | the manifest on the release was not written by `release.yml` from the tag: do not deploy it; §11 |
| `release.json says 0.2.1, not 0.2.0` | deploy the version the release names |
| `<file> is not release.json's` | the file served is not the one the release attested: do not install it; §11 |
| `<host>: Docker not reached` | `ssh <destination> docker version` must answer without a password or a question |
| `<host>: TrueNAS's API not reached` | the address and the admin's password; for the lab, `web/dev.sh truenas-lab up` |
| `<host>: <upgrade>/compose.yaml names none of the images` | `upgrade` must name the folder of a server installed as §3.3 |
| `<host>: <fresh> is there and is not deploy's own` | `fresh` names a folder deploy makes: name another, or empty it |
| `<host>: the release's compose file not fetched` | the release is not published yet (§8), or the host cannot reach `github.com` |
| `<host>: the unlock answered …` | the phrase given is not the server's |
| `<host>: the server says …, not 0.2.0` | the host runs another image: its compose file's or app's tags |
| `<host>: not the published images` | a container runs an image of the same name built elsewhere: remove it on the host (`docker rmi`) and run `deploy` again |
| `<host>: Courier paired beside the server … not within …` | DEPLOY.md §9.2 did not hold: its logs (`docker compose logs courier`), then fix the release (§11) |
| `<host>: the screenshots` | the browser's words; `web/dev.sh setup` installs its Chromium |
| `the branch deployed-0.2.0 not made` or `not pushed` | git's words; a branch of that name on your fork is replaced only by hand |
| `DEPLOY.md was run on no host` | the lines above say why for each host |

## 11. When something goes wrong

Before §8 there is only a draft, so a version can still be tagged again. The next run's
draft replaces any draft an earlier run made. **Re-run failed jobs** is for a run that
failed; a run that finished is never run again. Its builds refuse once the version's tag
exists, and nothing a rerun makes may move that tag (§2). Before writing a version's tag, the
build, the join and the Docker Hub copy (and `web/release.sh copy`) ask the registry whether
it exists (`web/tag-guard.sh`). Only the registry's own *not found* lets them write a new one:
any other answer, such as the registry down or a sign-in refused, stops the step with the
registry's words and writes nothing. Once the registry answers again, use **Re-run failed
jobs**. A wrong tag is deleted by a maintainer, because the ruleset (GENESIS.md §3 step 2)
lets only them:

```sh
git push upstream :refs/tags/v0.2.0      # GitHub's tag
git tag -d v0.2.0                        # your own copy
```

- **The tag doesn't name the version** (*the tag names this version* fails): nothing was
  pushed. Delete the tag and repeat §5 on the right commit.
- **A build or smoke run fails.** No `0.2.0` exists on ghcr.io yet, at most the other
  architecture's `0.2.0-<arch>`. If the cause is outside the code (a runner, the network),
  use **Re-run failed jobs** on the run. If the code is at fault, delete the tag, fix the
  code in a pull request, and tag the same version again (§5). The next run overwrites the
  per-architecture tags.
- **The joining or attesting job fails**: **Re-run failed jobs**. It reads only the
  per-architecture images the builds pushed, so it can run again on its own.
- **The Docker Hub job fails** (Docker Hub down, or the token expired): renew the token if
  it has expired (§12), then **Re-run failed jobs**. The copy can run again on its own, and
  ghcr.io and the draft don't depend on it. If it still can't run, `web/release.sh copy
  0.2.0` makes the same copy from your terminal. It signs in to Docker Hub as `mojokata` in a
  throwaway Docker configuration, removed afterwards, so the shared account's sign-in isn't
  left in yours. Like the job, it refuses a tag that already names another digest.
- **The drafting job fails**: **Re-run failed jobs**. It deletes any draft for the tag before
  making its own, so a rerun never leaves two. A draft that ends up without all its files
  takes them from the tag with `web/release.sh attach 0.2.0`.
- **§7 finds something wrong with the joined images**: `0.2.0` is on ghcr.io, and anyone may
  have pulled it. Don't publish its release and don't move its image. Fix forward with a new
  patch (`0.2.1`), whose notes say that 0.2.0 was skipped and why.
- **Something is wrong after the release is published**: the release is immutable. Fix
  forward with a new patch (`0.2.1`), and say in `0.2.0`'s notes what is wrong with it.

## 12. Upkeep

What keeps releases working between them. `web/release.sh setup` checks everything
`GENESIS.md` set up: immutable releases, the tag ruleset and its bypass list, the `main`
branch's ruleset, the `docker-hub` environment with its secret and variable, and both
registries' repositories (GENESIS.md §7), by running `check-docker-hub` and `check-ghcr`.
Some of these only an admin can read, so run it signed in to `gh` as a maintainer: before each
release, and after any change below.

| `FAIL` of `setup` | What to do |
|---|---|
| `immutable releases` | sign in to `gh` as a maintainer; if it still fails, turn the setting on (GENESIS.md §3 step 3) |
| `a tag ruleset`, `the tag ruleset is active`, `it covers v* tags`, `it restricts …` | the tag ruleset as GENESIS.md §3 step 2 sets it |
| `maintainers can bypass it` | sign in as a maintainer, who can read the bypass list; else add them to it |
| `a ruleset on main` and its lines | the `main` ruleset as GENESIS.md §3 step 5 sets it |
| `GitHub Actions may create pull requests` | the Actions setting of GENESIS.md §3 step 1 item 4, for the base image workflow |
| `the docker-hub environment admits only v* tags`, `DOCKERHUB_USERNAME is mojokata` | the environment as GENESIS.md §5 step 4 sets it |
| `DOCKERHUB_TOKEN` | `web/release.sh token` (below) |
| `docker.io/mojokata/<image> …`, `ghcr.io/mojokata/<image> …` | as `check-docker-hub` and `check-ghcr` below |

**`web/release.sh check-docker-hub [VERSION]`** reads each image's Docker Hub repository as
anyone reads it: there, public, and with the short description and the overview that
`web/install/images.json` gives it, its pull command naming the version given (or, with none,
the newest release the repository holds, else the one being released). What is missing is
made, public, with those texts, and a description or overview that differs is set, through
Docker Hub's API
([Docker Hub API](https://docs.docker.com/reference/api/hub/latest/)). It lists what it would
change, signs in with a token of the account's with **Read, Write, Delete** (Docker's
permission that manages repositories,
[access token permissions](https://docs.docker.com/security/access-tokens/reference/)), read
from `DOCKERHUB_TOKEN` or asked for at the terminal and never kept or printed, asks before it
changes anything (or takes `--yes`), then reads each back. `prepare` runs it with the release's
version as the fallback, `publish` with the version it published, and `setup` with none.

| `FAIL` | What to do |
|---|---|
| `docker.io/mojokata/<image> is not on Docker Hub` or `its … differ` | run it at a terminal with the token, or with `DOCKERHUB_TOKEN` set |
| `the token did not sign in as mojokata` | a token of `mojokata`'s with Read, Write, Delete (Docker Home › Account settings › Personal access tokens) |
| `Docker Hub refused the change (401 or 403)` | the token lacks Delete: make one with Read, Write, Delete |
| `docker.io/mojokata/<image> is private` | on its settings page, **Visibility settings › Make public**: Docker Hub's API has no call for it |
| `Docker Hub did not answer` | run it again once it does |

**`web/release.sh check-ghcr`** reads each image's package on ghcr.io as anyone reads it. A
package that is not public is told apart, through `gh`, as missing or private. GitHub has no
API to make a package public, so the line names the package's settings page and the setting:
**Danger Zone › Change visibility › Public**
([package visibility](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility#configuring-visibility-of-packages-for-an-organization)).
A package that is missing is made private by the first release run that builds its image
(GENESIS.md §4), so before that release it fails, and after its run `watch` says to make it
public.

- **Docker Hub's token, every year.** The token stops working on the expiry date set in
  GENESIS.md §5 step 3, and then only the Docker Hub copy fails (§11). Before that date, make
  a new token the same way (Repo Read & Write, at most a year), then run `web/release.sh
  token`. It checks that the token signs in as `mojokata`, without touching your own Docker
  logins, and stores it as the `docker-hub` environment's secret `DOCKERHUB_TOKEN`. Then
  revoke the old token in Docker Home (**Account settings › Personal access tokens**), set
  the next reminder, and write the new expiry date into GENESIS.md §5 step 3. `setup` warns
  once the secret was set more than 11 months ago. The maintainers' own token with Read, Write,
  Delete (§1) is renewed the same way, kept in the password manager, never in GitHub.

  | `FAIL` of `token` | What to do |
  |---|---|
  | `no token given` | paste it when asked |
  | `the token does not sign in to Docker Hub as mojokata` | a token of `mojokata`'s, not of another account |
  | `the token not stored` | sign in to `gh` as a maintainer |
- **A token that may have leaked** (in a log, a screenshot, a lost laptop): revoke it in
  Docker Home at once, then make and store a new one as above. Run `web/release.sh check`
  for each release since the token was made: a Docker Hub copy whose digest isn't ghcr.io's
  wasn't made by `release.yml`, and `web/release.sh copy` puts the right one back. See
  Docker's
  [personal access tokens](https://docs.docker.com/security/access-tokens/personal-access-tokens/).
- **The open-source program, every year, once joined.** A Docker-Sponsored Open Source
  membership lasts a year (GENESIS.md §5 step 5, which says whether the namespace has one).
  Renew it when Docker asks, through the same
  [program](https://docs.docker.com/docker-hub/repos/manage/trusted-content/dsos-program/).
  If it lapses, anyone not signed in is held to the pull limit again.
- **The Docker Hub account.** Two-factor authentication stays on, and the password and
  recovery codes stay in the maintainers' password manager. Update them there whenever they
  change.
- **Your GPG key.** A key that has expired can't sign the next tag. Before it expires,
  extend it (`gpg --quick-set-expire <fingerprint> 1y`) and add the updated public key to
  your GitHub account again
  ([adding a GPG key](https://docs.github.com/en/authentication/managing-commit-signature-verification/adding-a-gpg-key-to-your-github-account)).
- **Another maintainer.** They need write access to MojoKata/MoolaKata, a GPG key on their
  own GitHub account (§1), and a place in the tag ruleset's bypass list (**Settings › Rules
  › Rulesets**), unless they are an admin of the MojoKata organization, which the list
  already holds. For Docker Hub they share the `mojokata` sign-in from the password manager,
  or the account is converted into an organization so that each has their own (GENESIS.md
  §5 step 1). The `docker-hub` environment and its token stay as they are.
- **Settings that stay on.** Immutable releases and the tag ruleset (GENESIS.md §3) are what
  make a published release trustworthy. Don't turn either off, not even to mend a release:
  §11 fixes forward instead. `setup` reports either one off.
- **The base image's weekly pull request.** `.github/workflows/base-image.yml` opens it when
  the digest moves (§3 step 3), with its token, which needs the Actions setting that lets
  GitHub Actions create pull requests (GENESIS.md §3 step 1). A pull request that token opens
  starts no workflow by itself, so the workflow starts `check` and `release`'s build and
  smoke run on its branch. Merge it like any other; a release's `prepare` fails while one is
  open and not merged.
- **Another image** (as Courier's was the third). It is one entry in
  `web/install/images.json`: its name, its Dockerfile, and its Docker Hub description and
  overview. `release.yml`'s builds, joins and copies, `smoke.sh`'s build, `web/release.sh`, the
  base image's move and the TrueNAS lab read the list. Beside the entry it needs one
  attestation step in `release.yml`'s joining job, since a job's steps cannot loop
  (`test_release_tools.py` asks for it), and its own checks in `smoke.sh`. Then
  `check-docker-hub` makes its Docker Hub repository, and after the first release run that
  builds it, `watch` says to make its ghcr.io package public (GENESIS.md §4 step 2).
- **TrueNAS's catalog** (S17.8.3.1). Proposing the two apps is the maintainer's decision,
  made once: open an [issue](https://github.com/truenas/apps/issues) there first, as their
  pull request template asks, and fork `truenas/apps` under your account (`gh repo fork
  truenas/apps --clone=false`). Then, after a published release, run
  `publish/truenas/create-pr.sh`. It runs `publish/truenas/check.sh`, pins each app's images
  (MoolaKata's runs Courier's beside its own) by digest once their provenance checks out, and
  leaves a branch and the request's text in `web/.dev/`. Read both, then run it again with
  `--open`, which pushes the branch to your fork and opens the pull request as a draft, or
  updates the open one. Once the apps are in the catalog, TrueNAS's update bot moves their
  images to each new release by itself; run `create-pr.sh --open` again only for a release
  that changes either app's form or template.
- **A step that no longer matches** what GitHub or Docker Hub shows: fix this document,
  `GENESIS.md` and `web/release.sh` together, in a pull request.
