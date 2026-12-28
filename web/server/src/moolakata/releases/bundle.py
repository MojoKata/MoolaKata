"""A release's bundle (requirements S17.10.2, S11.10.1): one uncompressed tar per architecture,
holding what a linked copy's worker runs, so it is installed from GitHub alone:

```
manifest.json          its version, architecture and Python, and each wheel's name and SHA-256
requirements.txt       the lock file, exported with hashes: every dependency, pinned
wheels/<name>.whl      MoolaKata's own wheel and every dependency's, for that architecture
ui/…                   the release's pages, as its image serves them
```

The SHA-256 of `manifest.json`'s bytes is the bundle's **build digest** (S11.10.2): what a link
names a release's build by, and the image built with the bundle records as its own.

`make` builds it (the release workflow, through `python -m moolakata.releases.bundle`); `install`
puts a bundle already checked against its attestation (`attest.py`) in a folder of its own:
each wheel unpacked into `site/`, the pages into `ui/`, nothing run on the way in. Every member
is checked first: no path out of the folder, nothing the manifest doesn't list, each wheel by its
hash, and the bundle's architecture and Python this machine's."""

import argparse
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path

MANIFEST = "manifest.json"
LOCK = "requirements.txt"
FORMAT = 1
MAX_MEMBERS = 20_000
MAX_BYTES = 2 * 1024 * 1024 * 1024  # what a bundle unpacks to, at most


class BundleError(Exception):
    """Why a bundle isn't installed, in words safe to show an admin."""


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


def make(out: Path, version: str, arch: str, wheels: Path, lock: Path, ui: Path) -> Path:
    """The bundle for one architecture, from the wheels downloaded for it, the lock they came
    from, and the release's pages; written as `out/<bundle name>`. Every member is written in
    order with no time or owner, so the same inputs make the same bytes."""
    from . import bundle_name

    listed = sorted(wheels.glob("*.whl"))
    if not any(p.name.startswith("moolakata-") for p in listed):
        raise BundleError("MoolaKata's own wheel is missing")
    manifest = {
        "format": FORMAT,
        "version": version,
        "arch": arch,
        "python": python_tag(),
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
    return path


def _safe(name: str) -> bool:
    parts = name.split("/")
    return bool(name) and not name.startswith("/") and ".." not in parts and "" not in parts


def _read_manifest(tar: tarfile.TarFile) -> dict:
    try:
        f = tar.extractfile(MANIFEST)
        manifest = json.loads(f.read(1 << 20)) if f else None
    except KeyError, ValueError:
        manifest = None
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BundleError("it is not a MoolaKata release bundle")
    return manifest


def manifest_of(path: Path) -> dict:
    """A bundle's manifest, read before anything is unpacked, so an upload is refused for the
    release and architecture it names (S11.10.2.3), with its build digest under `build`.
    Raises BundleError."""
    try:
        with tarfile.open(path, "r:") as tar:
            manifest = _read_manifest(tar)
            manifest["build"] = _build(tar)
            return manifest
    except tarfile.TarError:
        raise BundleError("it is not a MoolaKata release bundle") from None


def _build(tar: tarfile.TarFile) -> str:
    """The build digest: the SHA-256 of the manifest's bytes as the bundle holds them, which
    name every wheel by its hash (S17.10.2). The bundle is made the same from the same inputs,
    so the image built with it from one checkout records the same digest."""
    f = tar.extractfile(MANIFEST)
    return hashlib.sha256(f.read(1 << 20) if f else b"").hexdigest()


def build_of(path: Path) -> str:
    """A bundle's build digest. Raises BundleError."""
    return manifest_of(path)["build"]


def _manifest(tar: tarfile.TarFile, version: str, arch: str) -> dict:
    manifest = _read_manifest(tar)
    if manifest.get("version") != version:
        raise BundleError(f"it is the bundle of another release, not {version}")
    if manifest.get("arch") != arch:
        raise BundleError(f"it is for another architecture ({manifest.get('arch')}), not {arch}")
    if manifest.get("python") != python_tag():
        raise BundleError(f"it needs Python {manifest.get('python')}, and this server runs another")
    wheels = manifest.get("wheels")
    if not isinstance(wheels, list) or not wheels:
        raise BundleError("it is not a MoolaKata release bundle")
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
                raise BundleError("a wheel in it names a file outside its folder")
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
                raise BundleError("it is larger than a release bundle can be")
            manifest = _manifest(tar, version, arch)
            wanted = {w.get("name"): w.get("sha256") for w in manifest["wheels"]}
            seen: set[str] = set()
            for m in members:
                if not _safe(m.name) or not (m.isfile() or m.isdir()):
                    raise BundleError("it names a file outside its folder")
                if m.isdir() or m.name in (MANIFEST, LOCK):
                    continue
                top, _, rest = m.name.partition("/")
                f = tar.extractfile(m)
                data = f.read() if f else b""
                if top == "wheels" and rest in wanted:
                    if hashlib.sha256(data).hexdigest() != wanted[rest]:
                        raise BundleError(f"its wheel {rest} is not the one its manifest lists")
                    seen.add(rest)
                    _wheel_into(data, staging / "site")
                elif top == "ui" and rest:
                    target = staging / "ui" / rest
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                else:
                    raise BundleError(f"it holds a file its manifest does not list ({m.name})")
            if seen != set(wanted):
                raise BundleError("a wheel its manifest lists is missing")
            if not (staging / "site" / "moolakata").is_dir():
                raise BundleError("MoolaKata's own wheel is missing")
        (staging / "installed.json").write_text(json.dumps(manifest, sort_keys=True))
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(staging, dest)
    except tarfile.TarError:
        raise BundleError("it is not a MoolaKata release bundle") from None
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return dest


def main(argv: list[str] | None = None) -> int:
    """`python -m moolakata.releases.bundle make OUT VERSION ARCH WHEELS LOCK UI`, as the
    release workflow builds each architecture's bundle; `... build BUNDLE`, its build digest,
    which the Dockerfile writes into the image built with it (S17.10.2)."""
    p = argparse.ArgumentParser(prog="python -m moolakata.releases.bundle")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    for arg in ("out", "version", "arch", "wheels", "lock", "ui"):
        m.add_argument(arg)
    sub.add_parser("build").add_argument("bundle")
    a = p.parse_args(argv)
    if a.cmd == "build":
        print(build_of(Path(a.bundle)))
        return 0
    path = make(Path(a.out), a.version, a.arch, Path(a.wheels), Path(a.lock), Path(a.ui))
    print(path)
    return 0


if __name__ == "__main__":  # pragma: no cover - run by the release workflow
    raise SystemExit(main())
