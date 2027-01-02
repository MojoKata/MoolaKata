"""`web/release.sh prepare VERSION` (docs/RELEASE.md §3): the release's pull request made
ready. It sets the version where it is written by hand, as §3 step 2 says, if the tree does
not say it yet (web/VERSION and the connector's and Courier's from the -dev version; the install
files and documents from the last release), then checks, each its own line: those versions, the
base image's digest current (S17.8.5), the generated code current, the release's notes there
(§4), and Docker Hub's repositories (registries.py)."""

import re
import subprocess
import sys
from pathlib import Path

from ... import paths
from . import images as image_list
from .report import Report

RELEASE = re.compile(r"^\d+\.\d+\.\d+$")
# Where the version is written by hand (§3 step 2): the server's, the connector's and Courier's.
OWN = {
    "web/VERSION": re.compile(r"^(?P<v>[^\s]+)$"),
    "connector/pyproject.toml": re.compile(r'^version = "(?P<v>[^"]+)"$', re.M),
    "connector/moolakata_connector/__init__.py": re.compile(r'^VERSION = "(?P<v>[^"]+)"$', re.M),
    "courier/pyproject.toml": re.compile(r'^version = "(?P<v>[^"]+)"$', re.M),
    "courier/moolakata_courier/__init__.py": re.compile(r'^VERSION = "(?P<v>[^"]+)"$', re.M),
}
# The files that name the release they install (§2, §3 step 2).
INSTALLS = ("web/install", "publish/truenas", "docs/DEPLOY.md", "docs/operations.md", "README.md")
# DEPLOY.md's paragraph naming the release its steps were run with, which `deploy` writes
# (§10): it keeps the last release until then.
RUN_WITH = re.compile(r"^The steps were run on .*?(?=\n\n)", re.M | re.S)
# A release's number where the text has one, whole: 0.1.0, never the 0.1.0 of 10.1.0 or 0.1.01.
NUMBER = re.compile(r"(?<![\d.])\d+\.\d+\.\d+(?!\d)")
# The notes' sections every release has (§4).
SECTIONS = ("## What's new", "## Tried by hand", "## Images")


def _files(root: Path) -> list[Path]:
    out = []
    for name in INSTALLS:
        at = root / name
        if at.is_dir():
            out += sorted(p for p in at.rglob("*") if p.is_file() and p.suffix != ".png")
        elif at.is_file():
            out.append(at)
    return out


def release_refs(text: str, names: list[str]) -> set[str]:
    """The releases a file names: its images' tags, the catalog apps' versions and image tags,
    a release's tag (`v0.2.0`), an image archive's name and the README's **Release** line."""
    found = {v for n, v in re.findall(r"mojokata/([\w.-]+):(\d+\.\d+\.\d+)\b", text) if n in names}
    found |= set(re.findall(r"^app_version: (\S+)$", text, re.M))
    found |= set(re.findall(r'^\s+tag: "?(\d+\.\d+\.\d+)"?$', text, re.M))
    found |= set(re.findall(r"(?<![\w.])v(\d+\.\d+\.\d+)\b", text))
    found |= set(re.findall(r"\bmoolakata-(\d+\.\d+\.\d+)\.tar", text))
    found |= set(re.findall(r"^\*\*Release:\*\* (\d+\.\d+\.\d+)\b", text, re.M))
    return found


def without_run_with(name: str, text: str) -> str:
    return RUN_WITH.sub("", text, count=1) if name == "docs/DEPLOY.md" else text


def last_release(root: Path, owner: str) -> str:
    """The release the install files name until this one's pull request (§2)."""
    text = (root / "web" / "install" / "compose.yaml").read_text()
    found = re.findall(r"ghcr\.io/([\w.-]+)/moolakata:(\d+\.\d+\.\d+)$", text, re.M)
    return next((v for o, v in found if o == owner), "")


def set_version(root: Path, version: str, names: list[str], owner: str) -> list[str]:
    """§3 step 2: the version written where it is written by hand. Returns what it changed."""
    changed = []
    current = (root / "web" / "VERSION").read_text().strip()
    if current != version:
        if current != f"{version}-dev" and not current.endswith("-dev"):
            raise ValueError(f"web/VERSION says {current}, not a -dev version to move to {version}")
        for name, pattern in OWN.items():
            path = root / name
            text = path.read_text()
            new = pattern.sub(lambda m: m[0].replace(m["v"], version), text, count=1)
            if new != text:
                path.write_text(new)
                changed.append(name)
    old = last_release(root, owner)
    if old and old != version:
        for path in _files(root):
            name = str(path.relative_to(root))
            text = path.read_text()
            if old not in release_refs(without_run_with(name, text), names):
                continue
            keep = RUN_WITH.search(text) if name == "docs/DEPLOY.md" else None
            # The run's paragraph keeps the release it was run with; the rest moves.
            parts = [text[: keep.start()], keep[0], text[keep.end() :]] if keep else [text]
            moved = [NUMBER.sub(lambda m: version if m[0] == old else m[0], p) for p in parts]
            if keep:
                moved[1] = parts[1]
            new = "".join(moved)
            if new != text:
                path.write_text(new)
                changed.append(name)
    return changed


def own_versions(root: Path) -> dict[str, str]:
    out = {}
    for name, pattern in OWN.items():
        text = (root / name).read_text()
        m = pattern.search(text.strip() if name == "web/VERSION" else text)
        out[name] = m["v"] if m else ""
    return out


def _python(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - this environment's own Python
        [sys.executable, "-m", *args],
        capture_output=True,
        text=True,
        cwd=paths.WEB / "server",
        timeout=600,
    )


def prepare(
    version: str,
    report: Report,
    root: Path = paths.ROOT,
    write: bool = True,
    hub=None,
    base_current=None,
    codegen=None,
) -> None:
    """Each check a release's pull request needs, in RELEASE.md §3's order."""
    listed = image_list.load(root / "web" / "install" / "images.json")
    names = listed.names
    if write:
        try:
            changed = set_version(root, version, names, listed.owner)
        except ValueError as e:
            report.fail("the version not set", f"{e}: RELEASE.md §3 step 2")
            changed = []
        for name in changed:
            report.ok(f"set {version} in {name}")
        if changed:
            made = (codegen or _codegen)("write")
            report.check(
                made, "the API's document regenerated for the version", "web/dev.sh codegen"
            )
    found = own_versions(root)
    wrong = {n: v for n, v in found.items() if v != version}
    report.check(
        not wrong,
        f"web/VERSION, the connector's and Courier's versions say {version}",
        "; ".join(f"{n} says {v or 'nothing'}" for n, v in wrong.items())
        + ": RELEASE.md §3 step 2",
    )
    others = {}
    for path in _files(root):
        name = str(path.relative_to(root))
        seen = release_refs(without_run_with(name, path.read_text()), names) - {version}
        if seen:
            others[name] = sorted(seen)
    report.check(
        not others,
        f"the install files and documents name {version}",
        "; ".join(f"{n} names {', '.join(v)}" for n, v in others.items())
        + ": RELEASE.md §3 step 2",
    )
    status, said = (base_current or _base_current)()
    if status == 0:
        report.ok("the base image's digest is Docker Hub's current one")
    elif status == 1:
        report.fail(
            "the base image's digest moved",
            "merge the weekly base image pull request, or web/dev.sh base-update --packages: "
            "RELEASE.md §3 step 3",
        )
    else:
        report.fail("Docker Hub did not say the base image's current digest", "run prepare again")
    if said:
        report.note(said)
    report.check(
        (codegen or _codegen)("check"),
        "the generated code is current (the API's document, the browser's types and messages)",
        "web/dev.sh codegen: RELEASE.md §3 step 4",
    )
    notes = root / "docs" / "release" / f"notes-{version}.md"
    text = notes.read_text() if notes.is_file() else ""
    # A heading may say more after its words: "## Tried by hand (docs/test-plan.md)".
    missing = [s for s in SECTIONS if not any(x.startswith(s) for x in text.splitlines())]
    rel = notes.relative_to(root)
    if not text.strip():
        report.fail(f"{rel} is there", "write it from RELEASE.md §4's starting point")
    else:
        report.check(
            not missing, f"{rel} has its sections", f"add {', '.join(missing)}: RELEASE.md §4"
        )
    if hub:
        hub(listed, report)


def _base_current() -> tuple[int, str]:
    """base.py's `current`: its exit status, and its line without its word (ok, FAIL)."""
    done = _python("moolakata.dev.base", "current")
    said = (done.stdout.strip().splitlines() or [done.stderr.strip()])[-1:]
    return done.returncode, re.sub(r"^(ok|FAIL)\s+", "", said[0]) if said else ""


def _codegen(what: str) -> bool:
    return _python("moolakata.contract", what).returncode == 0
