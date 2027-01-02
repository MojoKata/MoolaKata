#!/usr/bin/env bash
# The steps of docs/RELEASE.md, one command each. Run alone to list them. Each prints a line for
# what it checks or does, `ok` or `FAIL` with how to fix it, and ends with one verdict line,
# `release.sh <command>: ok` or `release.sh <command>: FAILED: <n> problems`, which its exit
# status repeats.
set -euo pipefail

WEB="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$WEB")"
# shellcheck source=uv-path
source "$WEB/uv-path"
REPO=MojoKata/MoolaKata
# The images a release publishes, from their one list (web/install/images.json), so another
# image is one entry there.
LIST="$WEB/install/images.json"
listed() {
  python3 -c 'import json, sys
d = json.load(open(sys.argv[1]))
print(d["owner"]) if sys.argv[2] == "owner" else [print(i["name"]) for i in d["images"]]' "$LIST" "$1"
}
OWNER="$(listed owner)"
mapfile -t IMAGES < <(listed images)
# Each architecture's bundle, which a linked server's worker installs (S17.10.2, S11.10.1).
ARCHS=(amd64 arm64)
SIGNER="$REPO/.github/workflows/release.yml"
# A release's manifest, release.json, read by its own script (standard library alone).
MANIFEST_PY="$WEB/server/src/moolakata/dev/release/manifest.py"
# gh reads docker.io as index.docker.io; registry-1.docker.io is the registry itself, which
# serves the same images and is the one some networks let through.
HUB_API=registry-1.docker.io
# A command's scratch directory, removed when the script ends.
TMP=""
trap '[[ -z $TMP ]] || rm -rf "$TMP"' EXIT

usage() {
  cat <<'USAGE'
web/release.sh <command> [arguments]

The steps of docs/RELEASE.md, in their order. Each checks what it can first, asks before
anything that cannot be taken back, prints ok or FAIL (with how to fix it) for each thing it
checks or does, and ends with one verdict line.

  prepare VERSION
               §3: the release's pull request made ready: the version set where it is
               written by hand, then checked, with the base image's digest, the generated
               code, the release's notes and Docker Hub's repositories
  sign VERSION [COMMIT]
               §5: sign the tag vVERSION on MojoKata's main (or COMMIT, one on main
               whose check passed) with your GPG key, check the signature, then push
               it, which starts release.yml
  watch VERSION
               §6: follow the tag's release.yml run, list the draft's files, and check
               every image's package on ghcr.io is public
  check VERSION
               §7: the release's manifest, release.json, attested; the images on both
               registries: both platforms, the digests release.json names, the strict
               attestation check; the draft's files release.json's, by name and SHA-256;
               each bundle against its attestation; and a pull without signing in
  publish VERSION NOTES [--households]
               §8: once release.json is attested and the draft's files are its, by name
               and SHA-256, publish it with the notes file, as a pre-release unless
               --households; verify the release and each of its files; move Docker Hub's
               pull commands to VERSION
  next VERSION
               §9: once web/VERSION's release is published, move web/VERSION and the
               connector and Courier to VERSION-dev, and regenerate the API's document
  deploy VERSION [--lab] [--hosts FILE] [--only NAME,...] [--no-record]
               §10: release.json downloaded and attested, then DEPLOY.md run with the
               published images it names, its files checked by it: a server upgraded, one
               installed new, each unlocked and saying VERSION, photographed; then
               DEPLOY.md's record on a branch and its pull request, and the notes'
               Tried by hand lines. The hosts are web/.dev/deploy.toml's, or the lab's
  copy VERSION
               §11: copy the images to Docker Hub, digests unchanged, when release.yml's
               copy cannot; signed in through a throwaway Docker config
  attach VERSION
               §11: add the tag's install files to a release that can still take them:
               a draft, or one published before immutability
  check-docker-hub [VERSION] [--yes]
               §12: each image's Docker Hub repository there, public, with the short
               description and overview of web/install/images.json; what is missing is
               made and what differs is set, with a token of the account's (asked for,
               or DOCKERHUB_TOKEN), once you say so (or --yes)
  check-ghcr   §12: each image's package on ghcr.io public; for one missing or private,
               its settings page and what to choose there
  token        §12: check a new Docker Hub token, then store it as the docker-hub
               environment's secret
  setup        §12: check the setup done once (docs/GENESIS.md): immutable releases,
               the rulesets on tags and main, the docker-hub environment, and both
               registries (check-docker-hub, check-ghcr)

Needs git, gh signed in as a maintainer, Docker with buildx, and a checkout set up with
web/dev.sh setup. VERSION is like 0.2.0.
USAGE
}

# The report (docs/RELEASE.md): one line for each check or step, then one verdict line. The
# same forms as the Python commands' (moolakata.dev.release.report).
CMD=""
FAILED=0
ok() { printf 'ok    %s\n' "$1"; }
# fail WHAT [HOW TO FIX]
fail() {
  FAILED=$((FAILED + 1))
  if [[ -n ${2:-} ]]; then
    printf 'FAIL  %s (%s)\n' "$1" "$2"
  else
    printf 'FAIL  %s\n' "$1"
  fi
}
note() { printf '      %s\n' "$1"; }
verdict() {
  if ((FAILED == 0)); then
    echo "release.sh $CMD: ok"
    exit 0
  fi
  echo "release.sh $CMD: FAILED: $FAILED problem$( ((FAILED == 1)) || echo s)"
  exit 1
}
# A refusal that stops the command before it goes on: its line, on standard error, then the
# verdict.
die() {
  FAILED=$((FAILED + 1))
  printf 'FAIL  %s\n' "$*" >&2
  verdict
}

confirm() {
  local answer
  read -r -p "$1 [y/N] " answer || true
  [[ $answer == [yY] || $answer == [yY][eE][sS] ]]
}

need() {
  local tool
  for tool in "$@"; do
    command -v "$tool" >/dev/null || die "needs $tool on PATH"
  done
}

version_arg() {
  [[ ${1:-} =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "a version like 0.2.0 is required, not '${1:-}'"
}

# The parts written in Python (moolakata.dev.release), run in the checkout's environment.
# Their own lines and verdict are the command's.
py_release() {
  need uv
  (cd "$WEB/server" && uv run --frozen --quiet python -m moolakata.dev.release "$@")
}

# A Python part run inside another command (setup, watch, check, publish): its lines are that
# command's, with no verdict of its own, and its exit status, the number of its problems, is
# added to the command's count.
py_part() {
  local code=0
  py_release --part "$@" || code=$?
  FAILED=$((FAILED + code))
}

# The remote that points at MojoKata/MoolaKata: `upstream` in a fork, `origin` in a clone.
remote() {
  local name
  for name in $(git -C "$ROOT" remote); do
    case "$(git -C "$ROOT" remote get-url "$name")" in
      *[:/]MojoKata/MoolaKata | *[:/]MojoKata/MoolaKata.git)
        echo "$name"
        return
        ;;
    esac
  done
  die "no remote points at github.com/$REPO"
}

fetch_tag() {
  git -C "$ROOT" fetch -q "$(remote)" tag "v$1" || die "no tag v$1 on $REPO"
}

# The tag's install files, as a release attaches them (§6), for attach: a release's own list of
# them is its manifest, release.json.
install_files() {
  git -C "$ROOT" ls-tree -r --name-only "v$1" -- web/install |
    grep -E '^web/install/(compose[^/]*\.yaml|moolakata\.toml|proxy/[^/]+)$'
}

digest() {
  docker buildx imagetools inspect "$1" --format '{{.Manifest.Digest}}'
}

platforms() {
  docker buildx imagetools inspect "$1" \
    --format '{{range .Manifest.Manifests}}{{.Platform.OS}}/{{.Platform.Architecture}} {{end}}'
}

verify_image() {
  gh attestation verify "oci://$1" -R "$REPO" --signer-workflow "$SIGNER" \
    --source-ref "refs/tags/v$2" --deny-self-hosted-runners >/dev/null
}

cmd_prepare() {
  version_arg "${1:-}"
  py_release prepare "$1"
}

cmd_sign() {
  version_arg "${1:-}"
  need git gpg gh
  local version=$1 up commit run tagger key
  up=$(remote)
  git -C "$ROOT" fetch -q "$up"
  commit=$(git -C "$ROOT" rev-parse --verify "${2:-$up/main}^{commit}") || die "no commit ${2:-$up/main}"
  # A release is a tag on main (§5): a commit no pull request merged would be uploaded by
  # the tag's push and built from code nobody reviewed.
  git -C "$ROOT" merge-base --is-ancestor "$commit" "$up/main" ||
    die "${commit:0:12} is not on $REPO's main: tag the release's merged commit (§5)"
  [[ "$(git -C "$ROOT" show "$commit:web/VERSION")" == "$version" ]] ||
    die "web/VERSION at ${commit:0:12} says $(git -C "$ROOT" show "$commit:web/VERSION"), not $version (§3)"
  [[ -z "$(git -C "$ROOT" ls-remote --tags "$up" "refs/tags/v$version")" ]] ||
    die "v$version is already on $REPO (§11 says how to delete a wrong one)"
  ! git -C "$ROOT" rev-parse -q --verify "refs/tags/v$version" >/dev/null ||
    die "v$version is already a tag here, never pushed (git tag -d v$version to start again)"
  # The same question release.yml asks before it builds (§6), asked before anything is signed.
  run=$(gh run list -R "$REPO" --workflow check --branch main --commit "$commit" \
    --status success --limit 1 --json databaseId --jq '.[0].databaseId // empty')
  [[ -n $run ]] || die "main's check has not passed on ${commit:0:12}, so release.yml would refuse it (§6)"
  ok "${commit:0:12} is on $REPO's main, web/VERSION says $version, and no v$version exists"
  tagger=$(git -C "$ROOT" var GIT_COMMITTER_IDENT | sed -E 's/ [0-9]+ [-+][0-9]{4}$//')
  key=$(git -C "$ROOT" config user.signingkey || echo "gpg's default key")
  echo "commit  $(git -C "$ROOT" log -1 --format='%h %s' "$commit")"
  echo "check   passed on main: https://github.com/$REPO/actions/runs/$run"
  echo "tagger  $tagger"
  echo "key     $key"
  echo "GitHub shows the tag Verified only if that key is on your account and the email is"
  echo "one of its verified addresses (§5)."
  confirm "Sign v$version on that commit?" || die "nothing done: answered no"
  git -C "$ROOT" tag -s "v$version" -m "MoolaKata $version" "$commit" || die "the tag not signed (gpg's words above)"
  git -C "$ROOT" tag -v "v$version" || die "v$version's signature does not check (gpg's words above)"
  ok "v$version signed, its signature checked"
  confirm "Push v$version to $up? This starts release.yml." ||
    die "v$version is signed here, not pushed (git push $up v$version, or git tag -d v$version)"
  git -C "$ROOT" push "$up" "refs/tags/v$version" || die "v$version not pushed (git's words above)"
  ok "v$version pushed to $up: release.yml starts"
  note "next: web/release.sh watch $version"
  verdict
}

cmd_watch() {
  version_arg "${1:-}"
  need gh
  local version=$1 run
  run=$(gh run list -R "$REPO" --workflow release.yml --branch "v$version" --limit 1 \
    --json databaseId --jq '.[0].databaseId // empty')
  [[ -n $run ]] || die "no release.yml run for v$version yet (web/release.sh sign pushes the tag)"
  if gh run watch -R "$REPO" --exit-status "$run"; then
    ok "release.yml's run of v$version passed: https://github.com/$REPO/actions/runs/$run"
  else
    fail "release.yml's run of v$version failed: https://github.com/$REPO/actions/runs/$run" \
      "its annotations say which step, and §11 what to do"
    gh run view -R "$REPO" "$run" --json jobs \
      --jq '.jobs[] | select(.conclusion == "failure") | "      \(.name): \(.url)"'
  fi
  echo "== the release's files"
  gh release view "v$version" -R "$REPO" --json isDraft,assets \
    --jq '"      draft: \(.isDraft)", (.assets[] | "      \(.name)")' ||
    fail "no draft release for v$version" "the run's drafting job makes it (§6)"
  # A package's first push makes it private (GENESIS.md §4): said now, before check's pulls.
  echo "== the packages on ghcr.io"
  py_part check-ghcr
  ((FAILED)) || note "next: web/release.sh check $version"
  verdict
}

cmd_check() {
  version_arg "${1:-}"
  need gh docker python3
  local version=$1 image from to ref found want ghcr hub wanted got
  TMP=$(mktemp -d)
  echo "== the release's manifest"
  manifest "$version" || true
  for image in "${IMAGES[@]}"; do
    from="ghcr.io/$OWNER/$image:$version" to="docker.io/$OWNER/$image:$version"
    echo "== $image"
    for ref in "$from" "$to"; do
      found=$(platforms "$ref" || true)
      if [[ $found == *linux/amd64* && $found == *linux/arm64* ]]; then
        ok "$ref: linux/amd64 and linux/arm64"
      else
        fail "$ref: both platforms" "found ${found:-nothing}: §11"
      fi
    done
    # Each registry's digest against the one the manifest names: the Docker Hub copy keeps the
    # join's (S17.8.2).
    want=$([[ -n $MANIFEST ]] && manifest_digest "$image" || true)
    ghcr=$(digest "$from" || true) hub=$(digest "$to" || true)
    if [[ -z $MANIFEST ]]; then
      fail "$image's digests against release.json" "no verified manifest: the lines above"
    elif [[ -z $want ]]; then
      fail "$image is in release.json" "the release was built before the image was listed: §11"
    else
      if [[ $ghcr == "$want" ]]; then
        ok "$from is $want, as release.json says"
      else
        fail "$from is release.json's $want" "ghcr.io has ${ghcr:-none}: do not publish (§11)"
      fi
      if [[ $hub == "$want" ]]; then
        ok "$to is $want, as release.json says"
      else
        fail "$to is release.json's $want" \
          "Docker Hub has ${hub:-none}: web/release.sh copy $version (§11), which refuses a tag of another digest"
      fi
    fi
    for ref in "ghcr.io/$OWNER/$image:$version" "$HUB_API/$OWNER/$image:$version"; do
      if verify_image "$ref" "$version"; then
        ok "$ref: built by release.yml from v$version on GitHub's runners"
      else
        fail "$ref: the strict attestation check" "gh attestation verify's words above: §11"
      fi
    done
  done
  echo "== the draft's files against release.json"
  if [[ -n $MANIFEST ]]; then
    draft_files "$version"
  else
    fail "the draft's files against release.json" "no verified manifest: the lines above"
  fi
  # Each bundle as a linked server checks it before installing it (S11.10.1): attested by
  # release.yml from the tag, on GitHub's runners, and by the attestation beside it.
  echo "== the workers' bundles"
  local arch name
  for arch in "${ARCHS[@]}"; do
    name="moolakata-$version-$arch.bundle.tar"
    if ! gh release download "v$version" -R "$REPO" -p "$name" -p "$name.sigstore.json" \
      -D "$TMP" --clobber >/dev/null 2>&1; then
      fail "$name is on the release" "the drafting job attaches it (§6, §11)"
    elif gh attestation verify "$TMP/$name" -R "$REPO" --bundle "$TMP/$name.sigstore.json" \
      --signer-workflow "$SIGNER" --source-ref "refs/tags/v$version" \
      --deny-self-hosted-runners >/dev/null; then
      ok "$name: built by release.yml from v$version on GitHub's runners"
    else
      fail "$name: the strict attestation check" "gh attestation verify's words above: §11"
    fi
  done
  # An empty Docker config signs in nowhere, so these pulls are what anyone gets.
  echo "== pulls without signing in"
  mkdir -p "$TMP/docker"
  for ref in "ghcr.io/$OWNER/moolakata:$version" "docker.io/$OWNER/moolakata:$version"; do
    if DOCKER_CONFIG="$TMP/docker" docker pull -q "$ref" >/dev/null; then
      ok "$ref"
    else
      fail "$ref pulled without signing in" "its registry's repository must be public: check-ghcr, check-docker-hub"
    fi
  done
  echo "== the packages on ghcr.io"
  py_part check-ghcr
  if ((FAILED)); then
    note "do not publish the release (§11)"
  else
    note "next: web/release.sh publish $version docs/release/notes-$version.md"
  fi
  verdict
}

# The release's manifest, release.json (§6), from its draft or its release: attested by
# release.yml from the tag on GitHub's runners, and naming the version. Sets MANIFEST to its
# file once it is, else leaves it empty; a line either way.
MANIFEST=""
manifest() {
  local version=$1 dir="$TMP/manifest" why
  MANIFEST=""
  mkdir -p "$dir"
  if ! gh release download "v$version" -R "$REPO" -p release.json -p release.json.sigstore.json \
    -D "$dir" --clobber >/dev/null 2>&1; then
    fail "release.json is on v$version's release" "the joining job writes it and the drafting job attaches it (§6, §11)"
    return 1
  fi
  if ! gh attestation verify "$dir/release.json" -R "$REPO" --bundle "$dir/release.json.sigstore.json" \
    --signer-workflow "$SIGNER" --source-ref "refs/tags/v$version" --deny-self-hosted-runners >/dev/null; then
    fail "release.json: the strict attestation check" "it was not written by release.yml from v$version: do not publish (§11)"
    return 1
  fi
  if ! why=$(python3 "$MANIFEST_PY" check "$dir/release.json" "$version" 2>&1); then
    fail "release.json names v$version" "$why"
    return 1
  fi
  ok "release.json: written by release.yml from v$version on GitHub's runners, naming $version"
  MANIFEST="$dir/release.json"
}

manifest_digest() {
  python3 "$MANIFEST_PY" digests "$MANIFEST" | awk -v i="$1" '$1 == i { print $2 }'
}

# The draft's files, by name and SHA-256, against the manifest's: the manifest and its
# attestation beside them, nothing more and nothing less. A line for the difference.
draft_files() {
  local wanted got
  wanted=$( (python3 "$MANIFEST_PY" files "$MANIFEST" && echo "release.json $(sha256 "$MANIFEST")") | sort)
  got=$(gh release view "v$1" -R "$REPO" --json assets --jq '.assets[] | "\(.name) \(.digest)"' |
    grep -v '^release\.json\.sigstore\.json ' | sort || true)
  if [[ $got == "$wanted" ]]; then
    ok "the draft holds release.json's $(wc -l <<<"$wanted") files, each by its name and SHA-256"
    return 0
  fi
  fail "the draft's files are release.json's, by name and SHA-256" \
    "$(diff <(echo "$wanted") <(echo "$got") | grep '^[<>]' | sed 's/^</release.json:/; s/^>/the draft:/' | paste -sd ';' -)"
  return 1
}

sha256() {
  echo "sha256:$(sha256sum "$1" | cut -d' ' -f1)"
}

cmd_publish() {
  version_arg "${1:-}"
  need git gh python3
  local version=$1 notes=${2:-} households=${3:-} name typed
  [[ -s $notes ]] || die "the release notes' file (§4) is missing or empty: '$notes'"
  [[ -z $households || $households == --households ]] || die "unknown option '$households' (only --households)"
  [[ "$(gh release view "v$version" -R "$REPO" --json isDraft --jq .isDraft)" == true ]] ||
    die "v$version has no draft release to publish (web/release.sh watch $version)"
  TMP=$(mktemp -d)
  # What the draft must hold comes from its manifest alone, once that is attested (§8): a file
  # replaced on the draft under the same name would be locked for good by publishing, and
  # verify-asset would then vouch for it.
  manifest "$version" || die "no verified release.json on the draft: nothing published (§6, §11)"
  draft_files "$version" || die "the draft's files are not release.json's: nothing published (§11)"
  if [[ -n $households ]]; then
    echo "v$version will be published for households: not a pre-release."
  else
    echo "v$version will be published as a pre-release, for testers."
  fi
  echo "Once published, its tag and files are locked for good (§8)."
  read -r -p "Type v$version to publish it: " typed || true
  [[ $typed == "v$version" ]] || die "nothing done: v$version was not typed"
  if [[ -n $households ]]; then
    gh release edit "v$version" -R "$REPO" --draft=false --prerelease=false --notes-file "$notes" ||
      die "v$version not published (gh's words above)"
  else
    gh release edit "v$version" -R "$REPO" --draft=false --prerelease --notes-file "$notes" ||
      die "v$version not published (gh's words above)"
  fi
  ok "v$version published"
  if gh release verify "v$version" -R "$REPO"; then
    ok "the release's attestation, signed by GitHub"
  else
    fail "the release's attestation" "gh release verify's words above: is immutability on? (web/release.sh setup)"
  fi
  mkdir -p "$TMP/files"
  gh release download "v$version" -R "$REPO" -D "$TMP/files" || fail "the release's files downloaded" "gh's words above"
  for name in $(python3 "$MANIFEST_PY" files "$MANIFEST" | cut -d' ' -f1) release.json release.json.sigstore.json; do
    if gh release verify-asset "v$version" "$TMP/files/$name" -R "$REPO" >/dev/null; then
      ok "$name verified against the release"
    else
      fail "$name verified against the release" "gh release verify-asset's words above"
    fi
  done
  # Each Docker Hub overview's pull command, which nothing else moves (§8).
  echo "== Docker Hub's overviews, their pull command :$version"
  py_part check-docker-hub "$version"
  local major minor
  IFS=. read -r major minor _ <<<"$version"
  note "next: web/release.sh next $major.$((minor + 1)).0 (§9), then web/release.sh deploy $version (§10)"
  verdict
}

cmd_next() {
  version_arg "${1:-}"
  need gh uv
  local version=$1 current dev file
  current=$(cat "$WEB/VERSION")
  [[ $current =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "web/VERSION says $current, not a release"
  # A failed build is tagged again under the same version (§11), so main keeps it until then.
  [[ "$(gh release view "v$current" -R "$REPO" --json isDraft --jq .isDraft 2>/dev/null)" == false ]] ||
    die "v$current is not published yet (§8)"
  [[ $version != "$current" && "$(printf '%s\n' "$current" "$version" | sort -V | tail -1)" == "$version" ]] ||
    die "$version does not come after $current"
  dev="$version-dev"
  echo "$dev" >"$WEB/VERSION"
  # The connector and Courier carry the server's version (S18.1, S19.1).
  for name in connector courier; do
    sed -i "s/^version = \"${current//./\\.}\"$/version = \"$dev\"/" "$ROOT/$name/pyproject.toml"
    sed -i "s/^VERSION = \"${current//./\\.}\"$/VERSION = \"$dev\"/" "$ROOT/$name/moolakata_$name/__init__.py"
    for file in "$name/pyproject.toml" "$name/moolakata_$name/__init__.py"; do
      if grep -qF "\"$dev\"" "$ROOT/$file"; then
        ok "$file says $dev"
      else
        fail "$file says $dev" "it did not say $current: set $dev there by hand"
      fi
    done
  done
  ok "web/VERSION says $dev"
  if (cd "$WEB/server" && uv run --frozen python -m moolakata.contract write); then
    ok "the API's document regenerated"
  else
    fail "the API's document regenerated" "web/dev.sh codegen"
  fi
  git -C "$ROOT" diff --stat
  note "next: web/check, then the pull request Open $dev (§9)"
  verdict
}

cmd_deploy() {
  version_arg "${1:-}"
  need docker uv
  py_release deploy "$@"
}

cmd_attach() {
  version_arg "${1:-}"
  need git gh tar
  local version=$1 files=()
  gh release view "v$version" -R "$REPO" --json isDraft,isImmutable,assets \
    --jq '"draft: \(.isDraft)  immutable: \(.isImmutable)", "attached: \([.assets[].name] | join(" "))"' ||
    die "no release for v$version"
  [[ "$(gh release view "v$version" -R "$REPO" --json isImmutable --jq .isImmutable)" == false ]] ||
    die "v$version is immutable: nothing can be attached (§11)"
  fetch_tag "$version"
  TMP=$(mktemp -d)
  git -C "$ROOT" archive "v$version" web/install | tar -x -C "$TMP"
  mapfile -t files < <(install_files "$version")
  printf '  %s\n' "${files[@]#web/install/}"
  confirm "Attach these ${#files[@]} files from v$version, replacing any of the same name?" ||
    die "nothing done: answered no"
  gh release upload "v$version" -R "$REPO" --clobber "${files[@]/#/$TMP/}" || die "not attached (gh's words above)"
  ok "attached: $(gh release view "v$version" -R "$REPO" --json assets --jq '[.assets[].name] | join(" ")')"
  verdict
}

cmd_copy() {
  version_arg "${1:-}"
  need docker
  local version=$1 image from to yours
  for image in "${IMAGES[@]}"; do
    from="ghcr.io/$OWNER/$image:$version" to="docker.io/$OWNER/$image:$version"
    docker buildx imagetools inspect "$from" >/dev/null || die "$from is not there to copy"
    # A version's tag never moves (S17.8.2): only a copy that is missing, or the same, is made;
    # a registry that doesn't answer stops it too.
    "$WEB/tag-guard.sh" "$to" "$(digest "$from")" || die "nothing copied (tag-guard.sh's words above)"
  done
  # A throwaway Docker config, as token's: the shared account's sign-in is left nowhere (§12).
  # Your Docker's plugins, buildx among them, are still found where they are.
  yours="${DOCKER_CONFIG:-$HOME/.docker}"
  TMP=$(mktemp -d)
  [[ ! -d $yours/cli-plugins ]] || ln -s "$yours/cli-plugins" "$TMP/cli-plugins"
  export DOCKER_CONFIG="$TMP"
  echo "Sign in to Docker Hub as $OWNER (its password, or a token with Read & Write):"
  docker login docker.io -u "$OWNER" || die "not signed in to Docker Hub as $OWNER"
  for image in "${IMAGES[@]}"; do
    from="ghcr.io/$OWNER/$image:$version" to="docker.io/$OWNER/$image:$version"
    docker buildx imagetools create -t "$to" "$from" || die "$to not copied (Docker's words above)"
    [[ "$(digest "$to")" == "$(digest "$from")" ]] || die "$to's digest is not $from's"
    ok "$to: $(digest "$to")"
  done
  note "next: web/release.sh check $version"
  verdict
}

cmd_token() {
  need gh docker
  local token
  echo "Make the token first (§12): Docker Home › Account settings › Personal access tokens."
  read -r -s -p "The new token (not shown): " token || true
  echo
  [[ -n $token ]] || die "no token given"
  # A throwaway Docker config: the check signs in there, not in yours.
  TMP=$(mktemp -d)
  printf '%s' "$token" | DOCKER_CONFIG="$TMP" docker login docker.io -u "$OWNER" --password-stdin >/dev/null ||
    die "the token does not sign in to Docker Hub as $OWNER"
  ok "it signs in as $OWNER"
  printf '%s' "$token" | gh secret set DOCKERHUB_TOKEN --env docker-hub -R "$REPO" ||
    die "the token not stored (needs a maintainer's gh login)"
  ok "stored as the docker-hub environment's DOCKERHUB_TOKEN"
  gh secret list --env docker-hub -R "$REPO"
  note "Now revoke the old token in Docker Home, and move the renewal reminder (§12)."
  verdict
}

cmd_setup() {
  need gh curl
  local got ruleset enforcement include rules bypass checks
  # One line per check: ok, or FAIL with what was found and where it is set.
  report() {
    if [[ $2 == ok ]]; then
      ok "$1"
    else
      fail "$1" "$2"
    fi
  }
  # gh prints an error's body on standard output, so a failed read is replaced whole.
  got=$(gh api "repos/$REPO/immutable-releases" --jq .enabled 2>/dev/null) || got=unreadable
  report "immutable releases" "$([[ $got == true ]] && echo ok || echo "$got: needs a maintainer's gh login, or the setting is off, GENESIS.md §3 step 3")"
  ruleset=$(gh api "repos/$REPO/rulesets" --jq '[.[] | select(.target == "tag")][0].id // empty' 2>/dev/null) ||
    ruleset=""
  if [[ -z $ruleset ]]; then
    report "a tag ruleset" "none found: GENESIS.md §3 step 2"
  else
    got=$(gh api "repos/$REPO/rulesets/$ruleset" --jq \
      '[.enforcement, (.conditions.ref_name.include | join(",")), ([.rules[].type] | sort | join(",")), (.bypass_actors // [] | length)] | join(" ")' 2>/dev/null) ||
      got="unreadable"
    read -r enforcement include rules bypass <<<"$got"
    report "the tag ruleset is active" "$([[ $enforcement == active ]] && echo ok || echo "$enforcement: GENESIS.md §3 step 2")"
    report "it covers v* tags" "$([[ $include == refs/tags/v\* ]] && echo ok || echo "$include: GENESIS.md §3 step 2")"
    report "it restricts creating, updating and deleting them" \
      "$([[ $rules == *creation* && $rules == *update* && $rules == *deletion* ]] && echo ok || echo "$rules: GENESIS.md §3 step 2")"
    report "maintainers can bypass it" "$([[ ${bypass:-0} -gt 0 ]] && echo ok || echo "no bypass list visible: needs a maintainer's gh login")"
  fi
  ruleset=$(gh api "repos/$REPO/rulesets" --jq '[.[] | select(.target == "branch")][0].id // empty' 2>/dev/null) ||
    ruleset=""
  if [[ -z $ruleset ]]; then
    report "a ruleset on main" "none found: GENESIS.md §3 step 5"
  else
    got=$(gh api "repos/$REPO/rulesets/$ruleset" --jq \
      '[.enforcement, (.conditions.ref_name.include | join(",")), ([.rules[].type] | sort | join(",")), ([.rules[] | select(.type == "required_status_checks") | .parameters.required_status_checks[].context] | join(","))] | join(" ")' 2>/dev/null) ||
      got="unreadable"
    read -r enforcement include rules checks <<<"$got"
    report "main's ruleset is active" "$([[ $enforcement == active ]] && echo ok || echo "$enforcement: GENESIS.md §3 step 5")"
    report "it covers main" "$([[ $include == *~DEFAULT_BRANCH* || $include == *refs/heads/main* ]] && echo ok || echo "$include: GENESIS.md §3 step 5")"
    report "it takes pull requests only, once check passed" \
      "$([[ $rules == *pull_request* && $rules == *required_status_checks* && ,$checks, == *,check,* ]] && echo ok || echo "$rules, checks: ${checks:-none}: GENESIS.md §3 step 5")"
  fi
  # The weekly base image workflow opens its pull request with its own token (RELEASE.md §3).
  got=$(gh api "repos/$REPO/actions/permissions/workflow" --jq .can_approve_pull_request_reviews 2>/dev/null) ||
    got=unreadable
  report "GitHub Actions may create pull requests" "$([[ $got == true ]] && echo ok || echo "$got: needs a maintainer's gh login, or Workflow permissions' Allow GitHub Actions to create and approve pull requests, GENESIS.md §3 step 1")"
  got=$(gh api "repos/$REPO/environments/docker-hub/deployment-branch-policies" \
    --jq '[.branch_policies[] | "\(.type):\(.name)"] | join(",")' 2>/dev/null) || got=missing
  report "the docker-hub environment admits only v* tags" "$([[ $got == "tag:v*" ]] && echo ok || echo "$got: GENESIS.md §5 step 4")"
  got=$(gh secret list --env docker-hub -R "$REPO" --json name,updatedAt \
    --jq '.[] | select(.name == "DOCKERHUB_TOKEN") | .updatedAt' 2>/dev/null) || got=unreadable
  if [[ $got == unreadable || -z $got ]]; then
    report "DOCKERHUB_TOKEN" "${got:-missing}: needs a maintainer's gh login, else web/release.sh token"
  else
    report "DOCKERHUB_TOKEN, set ${got%%T*}" ok
    if (($(date +%s) - $(date -d "$got" +%s) > 330 * 86400)); then
      note "it was set over 11 months ago: renew it before it expires (§12, web/release.sh token)"
    fi
  fi
  got=$(gh variable get DOCKERHUB_USERNAME --env docker-hub -R "$REPO" 2>/dev/null) ||
    got="unreadable: needs a maintainer's gh login"
  report "DOCKERHUB_USERNAME is $OWNER" "$([[ $got == "$OWNER" ]] && echo ok || echo "$got: GENESIS.md §5 step 4")"
  echo "== Docker Hub's repositories"
  py_part check-docker-hub
  echo "== the packages on ghcr.io"
  py_part check-ghcr
  verdict
}

CMD="${1:-}"
[[ $# -gt 0 ]] && shift
case "$CMD" in
  prepare) cmd_prepare "$@" ;;
  sign) cmd_sign "$@" ;;
  watch) cmd_watch "$@" ;;
  check) cmd_check "$@" ;;
  publish) cmd_publish "$@" ;;
  next) cmd_next "$@" ;;
  deploy) cmd_deploy "$@" ;;
  attach) cmd_attach "$@" ;;
  copy) cmd_copy "$@" ;;
  check-docker-hub | check-ghcr) py_release "$CMD" "$@" ;;
  token) cmd_token ;;
  setup) cmd_setup ;;
  "" | help | -h | --help) usage ;;
  *)
    usage >&2
    exit 1
    ;;
esac
