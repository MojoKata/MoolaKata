#!/usr/bin/env bash
# MoolaKata's developer front door. Run alone to list the commands.
set -euo pipefail

WEB="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$WEB")"
SERVER="$WEB/server"
TOOLS="$WEB/.tools"
# shellcheck source=pins
source "$WEB/pins"
# shellcheck source=uv-path
source "$WEB/uv-path"
unset VIRTUAL_ENV

usage() {
  cat <<'USAGE'
web/dev.sh <command>

  setup        install the pinned uv (web/.tools), the Python environment, Deno and
               Playwright's Chromium, and unpack the vendored browser libraries
  run [args]   run the dev server (moolakata dev): https://localhost:37373
               --seed  seed users and a year of data    --stubs  stub price source
               --peer  a second server on another port, for links
               --listen ADDR  --hostname NAME  --port N  --data DIR
                       for testing from another machine: see web/dev.md
  test [args]  run pytest (arguments pass through)
  coverage [args]
               pytest (arguments pass through) and the browser modules' tests,
               measured: coverage by area and of the changed lines, with HTML
               and a preview of the coverage site, in web/.dev/coverage/
  check        run every check: what CI runs (web/check)
  mocks        fake bitcoin backends (Esplora, Electrum, Bitcoin node) on local ports
  audit [--accept]
               the egress audit after a dependency change: the scan, the
               no-network run under strace; --accept records it
               (docs/dependencies.md)
  base-update [--packages] | check
               move the base image's digest to the current one; check: whether it
               moved (exit 1) or is current (0), without changing anything
  codegen      regenerate the generated code: the OpenAPI document, the browser's
               types and its drafts' fields (web/ui/api/), from the routes, and its
               message codes (web/ui/kit/messages.json), from messages/messages.json
  first-screen [report]
               write web/ui/first-screen.json, the first paints' parts (S17.3.4), which
               test_first_screen holds them to; with report, each part's size and change
  mockup       build docs/mockups/MoolaKata-app.html from the app, to open from disk
               (CI builds it on every run; main's is on the Pages site, S12.9)
  mockup-link PR [hand]
               the address of the generated mockup a pull request's latest CI run built;
               with hand, of the hand-written mockup it kept; for a run passed by the
               shortcut, which keeps none, the run whose tree it matched
  kit-link PR  the address of the ui-kit's pages (kit.html) a pull request's latest CI run
               kept, the same way
  kit-pack OUT pack the ui-kit's pages into OUT/kit.html, a file that opens on its own
  kit-engines [firefox|webkit ...] [-- pytest args]
               the ui-kit's data grid driven in Firefox and WebKit (both unless named), in
               Playwright's pinned Ubuntu image (Docker), with no network
  ci-times [RUN | --pr N]
               a CI run's job times against the budget, and how evenly its parts split
  ci-durations [RUN...] [--pr N] [--last K]
               what each test took in CI runs (by default main's last 5), averaged into
               tests/durations.json (the parts' split when main's runs' cannot be had)
  coverage-impact PR [--area NAME ...]
               a pull request's Test coverage impact table, by agents' coverage_impact.py
               from CI's coverage-impact artifacts: main's last run against the PR's
  mutate       a mutation run over modules, in a worktree of HEAD in web/.dev/mutate (run,
               preflight, summary, check, record; the CI baseline: testrun, testmap, plan,
               export, gather, baseline, stale)
  make-screenshots [--set guides|readme|truenas] [--out DIR] [--check] [key ...]
               the app's screenshots from the generated mockup (CI makes them on every run)
  download-screenshots
               main's help screenshots from the Pages site, for the help pane here
  pr-screenshots PR FILE... [--note TEXT]
               show images in a pull request's conversation (the fork's pr-shots branch)
  deno [args]  run the pinned Deno
  uv [args]    run the pinned uv in web/server
  truenas-lab up [--adopt DIR] | install | setup | test [--only N,N] [--no-build] | status
              | down [--wipe]
               a TrueNAS VM on this machine (QEMU under KVM, in Docker) and the five checks of
               the server and Courier installed on it from this checkout, evidence in
               web/.dev/truenas-lab/runs/ (docs/test-plan.md, "The TrueNAS lab")
  vendor add NAME VERSION [--young REASON]
               adopt a browser library's version: cooldown, registry hash and
               provenance checked, diff of the served files written for review
USAGE
}

# Setup's downloads meet a refusal, a dropped connection or a corrupted body now and then: each
# is tried this many times, the pause growing by this many seconds a try, before setup fails
# (S17.6). Plain variables, so the tests that source this file can set them.
SETUP_TRIES=4 SETUP_PAUSE=5

# retry WHAT COMMAND...: COMMAND until it succeeds, SETUP_TRIES times at most. COMMAND may set
# `why` to say what went wrong; otherwise its exit status is named.
retry() {
  local what="$1" try status
  shift
  for ((try = 1; ; try++)); do
    why=""
    if "$@"; then return 0; else status=$?; fi
    why="${why:-exit status $status}"
    if ((try >= SETUP_TRIES)); then
      echo "web/dev.sh: $what failed $try times; the last: $why" >&2
      return 1
    fi
    echo "$what failed (try $try of $SETUP_TRIES: $why); trying again in $((SETUP_PAUSE * try))s" >&2
    sleep $((SETUP_PAUSE * try))
  done
}

# fetch URL FILE SHA256: FILE holds what URL serves, and only if its SHA-256 is the pinned one;
# a file of any other hash is deleted and fetched again, never kept.
fetch() {
  retry "the download of $1" fetch_once "$@"
}

fetch_once() {
  local url="$1" file="$2" want="$3" got status
  rm -f "$file"
  if curl -fsSL -o "$file" "$url"; then status=0; else status=$?; fi
  if ((status)); then
    rm -f "$file"
    why="curl exit status $status"
    return 1
  fi
  got="$(sha256sum "$file" | cut -d' ' -f1)"
  if [[ $got != "$want" ]]; then
    rm -f "$file"
    why="its SHA-256 is $got, not the pinned $want (deleted)"
    return 1
  fi
}

# The pinned uv, by the hashes in install/build-requirements.txt (pip refuses any other). No
# cache, so a corrupted wheel is fetched afresh on the next try rather than read back.
setup_uv() {
  [[ -x "$UV_HOME/bin/uv" ]] && return 0
  python3 -m venv "$UV_HOME"
  retry "uv $UV_VERSION's install from PyPI (by the hashes in web/install/build-requirements.txt)" \
    "$UV_HOME/bin/pip" install --quiet --disable-pip-version-check --no-cache-dir \
    --require-hashes -r "$WEB/install/build-requirements.txt"
}

# The Python environment: uv fetches Python and the wheels uv.lock pins, checking each hash.
setup_env() {
  retry "the Python environment (uv sync --frozen)" sync_env
}

sync_env() { (cd "$SERVER" && uv sync --frozen); }

deno_bin() { echo "$TOOLS/deno-$DENO_VERSION/deno"; }

setup_deno() {
  local bin arch sum zip
  bin="$(deno_bin)"
  [[ -x "$bin" ]] && return 0
  arch="$(uname -m)"
  case "$arch" in
    x86_64) sum="$DENO_SHA256_x86_64" ;;
    aarch64 | arm64) arch=aarch64; sum="$DENO_SHA256_aarch64" ;;
    *) echo "no pinned Deno for $arch" >&2; return 1 ;;
  esac
  mkdir -p "$(dirname "$bin")"
  zip="$(dirname "$bin")/deno.zip"
  fetch "https://github.com/denoland/deno/releases/download/v$DENO_VERSION/deno-$arch-unknown-linux-gnu.zip" \
    "$zip" "$sum" || return 1
  python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extract("deno", sys.argv[2])' \
    "$zip" "$(dirname "$bin")"
  chmod 0755 "$bin"
  rm -f "$zip"
}

# Playwright's headless Chromium, fetched here rather than by `playwright install`, so its
# archive is checked against web/pins before anything unpacks or runs it (S17.6), then put where
# Playwright looks for the revision it runs.
setup_playwright() {
  local runs want dir part zip
  runs="$(cd "$SERVER" && uv run --frozen python -c 'import json, pathlib, playwright
p = pathlib.Path(playwright.__file__).parent / "driver/package/browsers.json"
(b,) = [b for b in json.loads(p.read_text())["browsers"] if b["name"] == "chromium-headless-shell"]
print(b["revision"], b["browserVersion"])')"
  if [[ $runs != "$PLAYWRIGHT_CHROMIUM_REVISION $PLAYWRIGHT_CHROMIUM_VERSION" ]]; then
    echo "Playwright runs Chromium $runs (revision, version); web/pins names" \
      "$PLAYWRIGHT_CHROMIUM_REVISION $PLAYWRIGHT_CHROMIUM_VERSION: move its three" \
      "PLAYWRIGHT_CHROMIUM_ pins together" >&2
    return 1
  fi
  case "$(uname -m)" in
    x86_64) want="$PLAYWRIGHT_CHROMIUM_SHA256_x86_64" ;;
    *) echo "no pinned Chromium for $(uname -m): web/pins holds amd64's" >&2; return 1 ;;
  esac
  dir="${PLAYWRIGHT_BROWSERS_PATH:-${XDG_CACHE_HOME:-$HOME/.cache}/ms-playwright}"
  dir="$dir/chromium_headless_shell-$PLAYWRIGHT_CHROMIUM_REVISION"
  # The archive's checked hash, kept beside what it unpacked: a copy that didn't come from
  # here (an earlier `playwright install`) is replaced.
  [[ "$(cat "$dir/SHA256" 2>/dev/null)" == "$want" ]] && return 0
  part="$dir.part"
  rm -rf "$part" && mkdir -p "$part"
  zip="$part/chrome-headless-shell-linux64.zip"
  if ! fetch "https://cdn.playwright.dev/builds/cft/$PLAYWRIGHT_CHROMIUM_VERSION/linux64/chrome-headless-shell-linux64.zip" \
    "$zip" "$want"; then
    echo "the headless Chromium: nothing unpacked" >&2
    rm -rf "$part"
    return 1
  fi
  # zipfile sets no file modes, so each file takes the archive's own (the browser runs).
  python3 -c 'import os, sys, zipfile
for f in (z := zipfile.ZipFile(sys.argv[1])).infolist():
    path, mode = z.extract(f, sys.argv[2]), f.external_attr >> 16 & 0o777
    if mode and not f.is_dir():
        os.chmod(path, mode)' "$zip" "$part"
  rm -f "$zip"
  echo "$want" >"$part/SHA256"
  touch "$part/INSTALLATION_COMPLETE"
  rm -rf "$dir" && mv "$part" "$dir"
}

# Sourced (by the tests), it only defines its functions.
[[ ${BASH_SOURCE[0]} == "$0" ]] || return 0

cmd="${1:-}"
[[ $# -gt 0 ]] && shift
case "$cmd" in
  setup)
    setup_uv
    setup_env
    python3 "$WEB/ui/vendor/vendor.py" extract
    setup_deno
    setup_playwright
    echo "ready: web/dev.sh run --seed --stubs"
    ;;
  run)
    python3 "$WEB/ui/vendor/vendor.py" extract
    # The server runs from web/server, so a --data path is made absolute from here first.
    args=()
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --data) args+=(--data "$(realpath -m -- "$2")"); shift 2 ;;
        --data=*) args+=(--data "$(realpath -m -- "${1#--data=}")"); shift ;;
        *) args+=("$1"); shift ;;
      esac
    done
    cd "$SERVER" && exec uv run --frozen moolakata dev "${args[@]}"
    ;;
  test)
    cd "$SERVER" && exec uv run --frozen pytest "$@"
    ;;
  coverage)
    # What the tests reach (S17.5.8), as web/check measures it, for the tests named.
    out="$WEB/.dev/coverage"
    rm -rf "$out" && mkdir -p "$out/server" "$out/js"
    "$WEB/dev.sh" deno test --quiet --no-check --config "$WEB/ui/deno.json" \
      --import-map "$WEB/ui/tests/import_map.json" --coverage="$out/js" "$WEB/ui/tests/" >/dev/null
    cd "$SERVER"
    COVERAGE_FILE="$out/server/.coverage" COVERAGE_CORE=sysmon MK_JS_COVERAGE="$out/js" \
      uv run --frozen coverage run -m pytest "$@" || true
    uv run --frozen python -m moolakata.dev.coverage report
    exec uv run --frozen python -m moolakata.dev.coverage site
    ;;
  mocks)
    # Fake bitcoin backends on local ports (docs/test-plan.md); point Settings › Bitcoin at them.
    cd "$SERVER" && exec uv run --frozen python -m moolakata.dev.mocks "$@"
    ;;
  audit)
    # The egress audit (S17.2.1): what the wheels and vendored files could reach, and the
    # server run with no network, traced by strace and judged by every destination it tried.
    # --accept records the scan and the files' hashes.
    cd "$SERVER"
    if [[ "${1:-}" == "--accept" ]]; then
      exec uv run --frozen python -m moolakata.dev.audit accept
    fi
    uv run --frozen python -m moolakata.dev.audit scan || true
    echo
    echo "== the server with no network (unshare -U -n), traced"
    exec uv run --frozen python -m moolakata.dev.audit run
    ;;
  base-update)
    # Move the base image's digest to the current one (S17.8.5); --packages diffs Debian's.
    # `check` only asks whether it moved: the weekly workflow's question (base-image.yml).
    if [[ "${1:-}" == check ]]; then
      cd "$SERVER" && exec uv run --frozen python -m moolakata.dev.base current
    fi
    cd "$SERVER" && exec uv run --frozen python -m moolakata.dev.base update "$@"
    ;;
  check)
    exec "$WEB/check" "$@"
    ;;
  codegen)
    # The generated code (S17.6): the OpenAPI document, the browser's types and its drafts'
    # fields, from the routes and the kinds the save takes. A few seconds; web/check fails
    # when any is out of date. The generated mockup and help shots have their own commands.
    cd "$SERVER" && exec uv run --frozen python -m moolakata.contract write
    ;;
  ci-times)
    # A CI run's times, checked before a hardening step is signed off (REVIEW.md §11.7).
    cd "$SERVER" && exec uv run --frozen python -m moolakata.dev.citimes "$@"
    ;;
  coverage-impact)
    # A pull request's "Test coverage impact" table (S17.5.8), made by agents' own script from
    # the totals CI's coverage job keeps in agents' shape, each area with its group.
    cd "$SERVER" && exec uv run --frozen python -m moolakata.dev.impact "$@"
    ;;
  ci-durations)
    # What each test took in CI runs, averaged into the times its parts split by when main's last
    # runs' can't be had (tests/parts.py, S17.10.1).
    cd "$SERVER" && exec uv run --frozen python -m moolakata.dev.citimes durations "$@"
    ;;
  mutate)
    # A mutation run (S17.5.12, docs/mutation-testing.md): the mutation skill's script with this
    # project's config, under the server's environment (its area function imports from it).
    cd "$SERVER" && exec uv run --frozen python "$ROOT/agents/skills/mutation/mutate.py" \
      --config "$SERVER/mutation.toml" "$@"
    ;;
  first-screen)
    # The first paints' parts (S17.3.4): written in the change that adds to one, so the
    # growth shows in the file's diff; report prints each part's size, change and backstop.
    cd "$SERVER" && exec uv run --frozen python -m moolakata.dev.firstscreen "$@"
    ;;
  mockup)
    cd "$SERVER" && exec uv run --frozen python "$WEB/ui/mockup/build.py"
    ;;
  mockup-link | kit-link)
    # The generated mockup a pull request's latest CI run built (S12.9), or with `hand` the
    # hand-written one it kept; `kit-link`, the ui-kit's pages packed into one file (S17.3.10.4):
    # its artifact, uploaded as the file itself, for the pull request; for a run passed by the
    # shortcut (S17.10.1), which keeps none, the run it matched.
    cd "$SERVER" && exec uv run --frozen python -m moolakata.dev.cilink "$cmd" "$@"
    ;;
  make-screenshots | download-screenshots | pr-screenshots)
    # Paths as given, from here, before moving to the server's directory.
    args=() prev=
    for a in "$@"; do
      if [[ -e "$a" || $prev == --out ]]; then args+=("$(realpath -m -- "$a")"); else args+=("$a"); fi
      prev="$a"
    done
    case "$cmd" in
      make-screenshots) set -- python "$WEB/ui/mockup/screenshots.py" ;;
      download-screenshots) set -- python "$WEB/ui/mockup/screenshots.py" --download ;;
      pr-screenshots) set -- python -m moolakata.dev.prshots ;;
    esac
    cd "$SERVER" && exec uv run --frozen "$@" "${args[@]}"
    ;;
  kit-pack)
    # The ui-kit's pages packed into one file that opens on its own (S17.3.10.4): OUT/kit.html.
    out="${1:?usage: web/dev.sh kit-pack OUT}"
    exec python3 "$WEB/ui/kit/pages/pack.py" "$out"
    ;;
  kit-engines)
    # The kit's page tests in Firefox and WebKit (S17.3.8, S17.5.13). Their builds need Ubuntu's
    # libraries, so they run in Playwright's image of the version uv.lock pins, the checkout and
    # its environment mounted at their own paths; Chromium's run is web/check kit's.
    engines=()
    while [[ $# -gt 0 && $1 != -- ]]; do
      case "$1" in
        firefox | webkit) engines+=("$1") ;;
        *) echo "kit-engines: firefox or webkit, not $1" >&2; exit 2 ;;
      esac
      shift
    done
    [[ ${1:-} == -- ]] && shift
    [[ ${#engines[@]} -gt 0 ]] || engines=(firefox webkit)
    [[ $# -gt 0 ]] || set -- -n auto "$WEB/ui/kit/tests/test_grid.py"
    setup_uv
    setup_env
    python3 "$WEB/ui/vendor/vendor.py" extract
    runs="$(cd "$SERVER" && uv run --frozen python -c \
      'from importlib.metadata import version; print(version("playwright"))')"
    tag="${PLAYWRIGHT_IMAGE#*:v}"
    if [[ ${tag%%-*} != "$runs" ]]; then
      echo "uv.lock's playwright is $runs; web/pins' PLAYWRIGHT_IMAGE is v${tag%%-*}:" \
        "move it with playwright" >&2
      exit 1
    fi
    # The venv's interpreter lives outside the checkout, in uv's folder of Pythons, reached
    # through a link there: that folder is mounted whole, read only.
    python="$(sed -n 's/^home = //p' "$SERVER/.venv/pyvenv.cfg")"
    python="$(dirname "$(dirname "$python")")"
    docker image inspect "$PLAYWRIGHT_IMAGE" >/dev/null 2>&1 || docker pull -q "$PLAYWRIGHT_IMAGE"
    status=0
    for engine in "${engines[@]}"; do
      echo "== the ui-kit's pages in $engine"
      docker run --rm --init --network none --user "$(id -u):$(id -g)" \
        -v "$ROOT:$ROOT" -v "$python:$python:ro" -w "$SERVER" \
        -e HOME=/tmp -e PLAYWRIGHT_BROWSERS_PATH=/ms-playwright -e MK_KIT_ENGINE="$engine" \
        "$PLAYWRIGHT_IMAGE" .venv/bin/python -m pytest -p no:cacheprovider "$@" || status=1
    done
    exit "$status"
    ;;
  vendor)
    cd "$SERVER" && exec uv run --frozen python "$WEB/ui/vendor/vendor.py" "$@"
    ;;
  truenas-lab)
    # The TrueNAS lab (docs/test-plan.md): a folder given to --adopt is made absolute from here
    # first, before moving to the server's directory.
    args=() prev=
    for a in "$@"; do
      if [[ $prev == --adopt ]]; then args+=("$(realpath -m -- "$a")"); else args+=("$a"); fi
      prev="$a"
    done
    cd "$SERVER" && exec uv run --frozen python -m moolakata.dev.truenas_lab "${args[@]}"
    ;;
  deno)
    setup_deno
    exec "$(deno_bin)" "$@"
    ;;
  uv)
    setup_uv
    cd "$SERVER" && exec uv "$@"
    ;;
  *)
    usage
    ;;
esac
