#!/usr/bin/env bash
# web/tag-guard.sh REF [DIGEST]: goes ahead (exit 0) when the registry has no REF, or REF already
# names DIGEST; refuses (exit 1) when REF names anything else, since a version's tag never moves
# (requirements S17.8.2). release.yml's build, join and Docker Hub copy, and release.sh copy,
# ask it before they write a version's tag (docs/RELEASE.md §6, §11).
#
# It fails closed: only the registry's own "not found" answer counts as no tag. Any other
# failure (the registry down, a sign-in refused, words this doesn't know) stops with the
# command's own message, because reading it as "no tag" would let a rerun move a published
# one. The step is then run again (RELEASE.md §11).
set -euo pipefail

ref=${1:?usage: web/tag-guard.sh REF [DIGEST]}
want=${2:-}

say() {
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    echo "::error::$*"
  else
    echo "tag-guard.sh: $*" >&2
  fi
}

err=$(mktemp)
trap 'rm -f "$err"' EXIT
if have=$(docker buildx imagetools inspect "$ref" --format '{{.Manifest.Digest}}' 2>"$err"); then
  if [[ -n $want && $have == "$want" ]]; then
    exit 0
  fi
  say "$ref is already $have${want:+, not $want}: a version's tag never moves (docs/RELEASE.md §11)"
  exit 1
fi
# buildx's answer for a tag the registry hasn't got: "ERROR: <ref>: not found".
if [[ $(tail -n 1 "$err") =~ ^ERROR:\ .*:\ not\ found$ ]]; then
  exit 0
fi
say "the registry did not say whether $ref exists, so nothing is written: $(cat "$err")"
exit 1
