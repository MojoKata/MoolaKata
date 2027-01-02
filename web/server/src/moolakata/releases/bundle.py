"""A release's bundle (requirements S17.10.2, S11.10.1): one uncompressed tar per architecture,
holding what a linked copy's worker runs, so it is installed from GitHub alone:

```
manifest.json          its version, architecture, Python, source commit and build id, and each
                       wheel's name and SHA-256
requirements.txt       the lock file, exported with hashes: every dependency, pinned
wheels/<name>.whl      MoolaKata's own wheel and every dependency's, for that architecture
ui/…                   the release's pages, as its image serves them
messages/messages.json the one message file its code words everything by (S17.3.11)
```

The release's **build id** (S11.10.2, S17.10.2) is the SHA-256 of its inputs, which are the same
on every architecture: its source commit, its lock file, its pages and its message file
(`build_id`). It is what
a link names a release's build by, written into every architecture's bundle and image, so a
source on arm64 and a server on amd64 name one release's build alike. A bundle's own files hold
all of its inputs but the commit, which its manifest names, so `install` works the id out again
and refuses a bundle whose manifest claims another.

`make` builds it (the release workflow, through `python -m moolakata.releases.bundle`); `install`
puts a bundle already checked against its attestation (`attest.py`) in a folder of its own:
each wheel unpacked into `site/`, the pages into `ui/`, the message file into `messages/` and the
release's version into `web/VERSION`, the repository's layout that the code finds its root by
(`paths.root_of`), nothing run on the way in. A bundle of format 1, made before it carried the
message file, is installed and its build id checked as it was made. Every member
is checked first: no path out of the folder, nothing the manifest doesn't list, each wheel by its
hash, the build id by its inputs, and the bundle's architecture and Python this machine's."""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path

from ..said import Reason

MANIFEST = "manifest.json"
LOCK = "requirements.txt"
MESSAGES = "messages/messages.json"
# 2: the bundle carries the message file, one of its build id's inputs. 1, a release's before it,
# is still installed (S11.10.5: however old).
FORMAT = 2
FORMATS = (1, 2)
MAX_MEMBERS = 20_000
MAX_BYTES = 2 * 1024 * 1024 * 1024  # what a bundle unpacks to, at most


class BundleError(Reason):
    """Why a bundle isn't installed: a reason of the table's, by its code and values
    (S17.3.11)."""


def python_tag() -> str:
    return f"cp{sys.version_info.major}{sys.version_info.minor}"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mtime, info.mode = len(data), 0, 0o644
    tar.addfile(info, io.BytesIO(data))


COMMIT = re.compile(r"[0-9a-f]{0,64}")  # a git commit's id, or none for a build that knows none


def build_id(
    commit: str, lock: bytes, pages: dict[str, str] | Path, messages: bytes | None = None
) -> str:
    """A release's build id (S17.10.2): the SHA-256 of its inputs, its source `commit`, its
    `lock` file's bytes, its pages (a folder, or each page's SHA-256 by its path in it) and its
    message file's bytes (none for a bundle of format 1), each named in a fixed order, so every
    architecture's build of one checkout names the same id and any other checkout another."""
    if not COMMIT.fullmatch(commit):
        raise BundleError("reason.bundle-commit")
    if isinstance(pages, Path):
        pages = {
            p.relative_to(pages).as_posix(): sha256_of(p) for p in pages.rglob("*") if p.is_file()
        }
    h = hashlib.sha256(b"moolakata build 1\n")
    h.update(f"commit {commit}\n".encode())
    h.update(f"lock {hashlib.sha256(lock).hexdigest()}\n".encode())
    for name in sorted(pages):
        h.update(f"page {pages[name]} {name}\n".encode())
    if messages is not None:
        h.update(f"messages {hashlib.sha256(messages).hexdigest()}\n".encode())
    return h.hexdigest()


def make(
    out: Path,
    version: str,
    arch: str,
    wheels: Path,
    lock: Path,
    ui: Path,
    commit: str = "",
    messages: Path | None = None,
) -> Path:
    """The bundle for one architecture, from the wheels downloaded for it, the lock they came
    from, the release's pages, its message file (this checkout's unless given) and the commit
    they were built from, its build id worked out from those (`build_id`); written as
    `out/<bundle name>`. Every member is written in order with no time or owner, so the same
    inputs make the same bytes."""
    from .. import paths
    from . import bundle_name

    words = (messages or paths.ROOT / MESSAGES).read_bytes()

    listed = sorted(wheels.glob("*.whl"))
    if not any(p.name.startswith("moolakata-") for p in listed):
        raise BundleError("reason.bundle-own-wheel")
    manifest = {
        "format": FORMAT,
        "version": version,
        "arch": arch,
        "python": python_tag(),
        "commit": commit,
        "build": build_id(commit, lock.read_bytes(), ui, words),
        "wheels": [{"name": p.name, "sha256": sha256_of(p)} for p in listed],
    }
    out.mkdir(parents=True, exist_ok=True)
    path = out / bundle_name(version, arch)
    with tarfile.open(path, "w", format=tarfile.PAX_FORMAT) as tar:
        _add(tar, MANIFEST, json.dumps(manifest, indent=1, sort_keys=True).encode())
        _add(tar, LOCK, lock.read_bytes())
        for p in listed:
            _add(tar, f"wheels/{p.name}", p.read_bytes())
        for p in sorted(ui.rglob("*")):
            if p.is_file():
                _add(tar, f"ui/{p.relative_to(ui).as_posix()}", p.read_bytes())
        _add(tar, MESSAGES, words)
    return path


def _safe(name: str) -> bool:
    parts = name.split("/")
    return bool(name) and not name.startswith("/") and ".." not in parts and "" not in parts


def _read_manifest(tar: tarfile.TarFile) -> dict:
    from . import build_named

    try:
        f = tar.extractfile(MANIFEST)
        manifest = json.loads(f.read(1 << 20)) if f else None
    except KeyError, ValueError:
        manifest = None
    if (
        not isinstance(manifest, dict)
        or manifest.get("format") not in FORMATS
        or build_named(manifest.get("build")) is None
        or not isinstance(manifest.get("commit"), str)
    ):
        raise BundleError("reason.bundle-not-bundle")
    return manifest


def manifest_of(path: Path) -> dict:
    """A bundle's manifest, read before anything is unpacked, so an upload is refused for the
    release, architecture and build it names (S11.10.2.3); `install` checks its build id
    against its inputs. Raises BundleError."""
    try:
        with tarfile.open(path, "r:") as tar:
            return _read_manifest(tar)
    except tarfile.TarError:
        raise BundleError("reason.bundle-not-bundle") from None


def build_of(path: Path) -> str:
    """A bundle's build id, as its manifest names it. Raises BundleError."""
    return manifest_of(path)["build"]


def _manifest(tar: tarfile.TarFile, version: str, arch: str) -> dict:
    manifest = _read_manifest(tar)
    if manifest.get("version") != version:
        raise BundleError("reason.bundle-other-release", version=version)
    if manifest.get("arch") != arch:
        raise BundleError("reason.bundle-other-arch", arch=str(manifest.get("arch")), want=arch)
    if manifest.get("python") != python_tag():
        raise BundleError("reason.bundle-python", python=str(manifest.get("python")))
    wheels = manifest.get("wheels")
    if not isinstance(wheels, list) or not wheels:
        raise BundleError("reason.bundle-not-bundle")
    return manifest


def _wheel_into(data: bytes, site: Path) -> None:
    """A wheel unpacked as an installer would: its packages into `site`, the `purelib` and
    `platlib` parts of its `.data` folder too; its scripts and other data left out, as nothing
    runs them."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            name = info.filename
            if info.is_dir():
                continue
            if not _safe(name):
                raise BundleError("reason.bundle-wheel-outside")
            parts = name.split("/")
            if parts[0].endswith(".data"):
                if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
                    continue
                parts = parts[2:]
            target = site.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            if info.external_attr >> 16 & 0o111:
                target.chmod(0o755)


def install(path: Path, dest: Path, version: str, arch: str) -> Path:
    """Install a checked bundle into `dest` (its release's own folder), whole or not at all:
    unpacked beside it first, then renamed into place."""
    staging = dest.with_name(dest.name + ".part")
    shutil.rmtree(staging, ignore_errors=True)
    try:
        with tarfile.open(path, "r:") as tar:
            members = tar.getmembers()
            if len(members) > MAX_MEMBERS or sum(m.size for m in members) > MAX_BYTES:
                raise BundleError("reason.bundle-too-large")
            manifest = _manifest(tar, version, arch)
            wanted = {w.get("name"): w.get("sha256") for w in manifest["wheels"]}
            seen: set[str] = set()
            lock, pages, words = b"", {}, None
            carries = manifest["format"] >= 2  # the message file (FORMAT)
            for m in members:
                if not _safe(m.name) or not (m.isfile() or m.isdir()):
                    raise BundleError("reason.bundle-outside")
                if m.isdir() or m.name == MANIFEST:
                    continue
                top, _, rest = m.name.partition("/")
                f = tar.extractfile(m)
                data = f.read() if f else b""
                if m.name == LOCK:
                    lock = data
                elif m.name == MESSAGES and carries:
                    words = data
                    target = staging / MESSAGES
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                elif top == "wheels" and rest in wanted:
                    if hashlib.sha256(data).hexdigest() != wanted[rest]:
                        raise BundleError("reason.bundle-wheel-other", wheel=rest)
                    seen.add(rest)
                    _wheel_into(data, staging / "site")
                elif top == "ui" and rest:
                    target = staging / "ui" / rest
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    pages[rest] = hashlib.sha256(data).hexdigest()
                else:
                    raise BundleError("reason.bundle-unlisted", file=m.name)
            if seen != set(wanted):
                raise BundleError("reason.bundle-wheel-missing")
            if carries and words is None:
                raise BundleError("reason.bundle-messages-missing")
            # The build id its manifest claims, from the inputs it holds (S17.10.2): a link
            # matches a source by it, so a bundle never names another build's.
            if build_id(manifest["commit"], lock, pages, words) != manifest["build"]:
                raise BundleError("reason.bundle-build-id")
            if not (staging / "site" / "moolakata").is_dir():
                raise BundleError("reason.bundle-own-wheel")
        # Its root, as the code finds it (paths.root_of): the folder holding web/VERSION.
        (staging / "web").mkdir(parents=True, exist_ok=True)
        (staging / "web" / "VERSION").write_text(f"{manifest['version']}\n")
        (staging / "installed.json").write_text(json.dumps(manifest, sort_keys=True))
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(staging, dest)
    except tarfile.TarError:
        raise BundleError("reason.bundle-not-bundle") from None
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return dest


def main(argv: list[str] | None = None) -> int:
    """`python -m moolakata.releases.bundle make OUT VERSION ARCH WHEELS LOCK UI [COMMIT]`, as
    the release workflow builds each architecture's bundle from the commit it checked out; `...
    build BUNDLE`, its build id, which the Dockerfile writes into the image built with it
    (S17.10.2)."""
    p = argparse.ArgumentParser(prog="python -m moolakata.releases.bundle")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    for arg in ("out", "version", "arch", "wheels", "lock", "ui"):
        m.add_argument(arg)
    m.add_argument("commit", nargs="?", default="")
    sub.add_parser("build").add_argument("bundle")
    a = p.parse_args(argv)
    if a.cmd == "build":
        print(build_of(Path(a.bundle)))
        return 0
    path = make(Path(a.out), a.version, a.arch, Path(a.wheels), Path(a.lock), Path(a.ui), a.commit)
    print(path)
    return 0


if __name__ == "__main__":  # pragma: no cover - run by the release workflow
    raise SystemExit(main())
