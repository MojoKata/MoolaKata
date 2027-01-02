"""A release's manifest, `release.json` (docs/RELEASE.md §6, requirements S17.10.2): what the
release is, written by release.yml at the tag from what it just built and attested like the
bundles, so every later step checks against it rather than working its expectations out again:

    {"manifest": 1, "version": "0.2.0", "commit": "<the tag's commit>",
     "images": {"moolakata": {"digest": "sha256:...", "registries": ["ghcr.io/mojokata/moolakata",
                "docker.io/mojokata/moolakata"]}, ...},
     "files": {"compose.yaml": "sha256:...", ..., "moolakata-0.2.0-amd64.bundle.tar": "sha256:..."}}

Each image has one digest: the join's on ghcr.io, which the Docker Hub copy keeps (S17.8.2), so
the copy is checked against the same digest. `files` names every file the release attaches but
the manifest and its own attestation, each by the name it is attached under.

Standard library alone, so a runner's Python and web/release.sh run it as a file, with no
environment set up:

    manifest.py write --version V --commit SHA --images images.json --digests FILE --into DIR
                      [NAME=]PATH...   copies each file into DIR under its name, and writes
                                       DIR/release.json naming them
    manifest.py check MANIFEST VERSION  the manifest read, its version VERSION; exit 1 with why
    manifest.py files MANIFEST          `<name> sha256:<hex>` for each file, sorted
    manifest.py digests MANIFEST        `<image> sha256:<hex>` for each image, in the list's order
    manifest.py file MANIFEST NAME PATH  PATH is NAME's file, by its SHA-256; exit 1 with why
"""

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

NAME = "release.json"
FORM = 1
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
RELEASE = re.compile(r"^\d+\.\d+\.\d+$")


class Invalid(ValueError):
    """A manifest, or a file against it, that is not what the release says: the words why."""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return "sha256:" + h.hexdigest()


def build(version: str, commit: str, images: dict, digests: dict[str, str],
          files: dict[str, Path]) -> dict:  # fmt: skip
    """The manifest of a release: each listed image with the digest the join gave it, and each
    file by the name it is attached under."""
    owner = images["owner"]
    missing = [i["name"] for i in images["images"] if i["name"] not in digests]
    if missing:
        raise Invalid(f"no digest for {', '.join(missing)}")
    return {
        "manifest": FORM,
        "version": version,
        "commit": commit,
        "images": {
            i["name"]: {
                "digest": digests[i["name"]],
                "registries": [f"ghcr.io/{owner}/{i['name']}", f"docker.io/{owner}/{i['name']}"],
            }
            for i in images["images"]
        },
        "files": {name: sha256(path) for name, path in sorted(files.items())},
    }


def parse(text: str) -> dict:
    """The manifest, once every part of it is what release.yml writes; else Invalid, naming
    each problem."""
    try:
        m = json.loads(text)
    except ValueError as e:
        raise Invalid(f"{NAME} is not JSON: {e}") from None
    if not isinstance(m, dict):
        raise Invalid(f"{NAME} must be an object")
    problems = []
    if m.get("manifest") != FORM:
        problems.append(f"its form must be {FORM}")
    if not isinstance(m.get("version"), str) or not RELEASE.match(m["version"]):
        problems.append("its version must be a release like 0.2.0")
    if not isinstance(m.get("commit"), str) or not re.fullmatch(r"[0-9a-f]{40}", m["commit"]):
        problems.append("its commit must be a full commit id")
    images = m.get("images")
    if not isinstance(images, dict) or not images:
        problems.append("it must name at least one image")
    else:
        for name, i in images.items():
            if not isinstance(i, dict) or not DIGEST.match(str(i.get("digest", ""))):
                problems.append(f"{name}'s digest must be sha256:<64 hex>")
    files = m.get("files")
    if not isinstance(files, dict) or not files:
        problems.append("it must name at least one file")
    else:
        for name, digest in files.items():
            if "/" in name or not DIGEST.match(str(digest)):
                problems.append(f"{name} must be a file's name with its sha256:<64 hex>")
    if problems:
        raise Invalid(f"{NAME}: " + "; ".join(problems))
    return m


def check(m: dict, version: str) -> None:
    if m["version"] != version:
        raise Invalid(f"{NAME} says {m['version']}, not {version}")


def check_file(m: dict, name: str, path: Path) -> None:
    want = m["files"].get(name)
    if want is None:
        raise Invalid(f"{name} is not in {NAME}")
    got = sha256(path)
    if got != want:
        raise Invalid(f"{name} is {got}, not the {want} {NAME} names")


def write(argv: list[str]) -> int:
    args: dict[str, str] = {}
    paths: dict[str, Path] = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            args[a[2:]] = argv[i + 1]
            i += 2
            continue
        name, _, path = a.rpartition("=") if "=" in a else (Path(a).name, "", a)
        if name in paths:
            raise Invalid(f"two files are named {name}: {paths[name]} and {path}")
        paths[name] = Path(path)
        i += 1
    if NAME in paths or f"{NAME}.sigstore.json" in paths:
        raise Invalid(f"a file may not be named {NAME}")
    into = Path(args["into"])
    into.mkdir(parents=True, exist_ok=True)
    digests = {}
    for line in Path(args["digests"]).read_text().splitlines():
        if line.strip():
            image, digest = line.split()
            digests[image] = digest
    images = json.loads(Path(args["images"]).read_text())
    for name, path in paths.items():
        shutil.copyfile(path, into / name)
    m = build(args["version"], args["commit"], images, digests, {n: into / n for n in paths})
    parse(json.dumps(m))  # what it wrote reads back
    (into / NAME).write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")
    print(f"{NAME}: {args['version']}, {len(m['images'])} images, {len(m['files'])} files")
    return 0


def main(argv: list[str]) -> int:
    what, rest = (argv[1], argv[2:]) if len(argv) > 1 else ("", [])
    try:
        if what == "write":
            return write(rest)
        m = parse(Path(rest[0]).read_text())
        if what == "check":
            check(m, rest[1])
        elif what == "files":
            for name, digest in sorted(m["files"].items()):
                print(name, digest)
        elif what == "digests":
            for name, i in m["images"].items():
                print(name, i["digest"])
        elif what == "file":
            check_file(m, rest[1], Path(rest[2]))
        else:
            print(__doc__.strip(), file=sys.stderr)
            return 2
    except (Invalid, OSError, KeyError, IndexError) as e:
        print(f"{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
