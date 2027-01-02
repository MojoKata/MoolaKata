"""The base image's digest (requirements S17.8.5): the three Dockerfiles pin
`python:3.14-slim-bookworm` by digest, which moves with each release and on a Debian or
Python fix. `update` fetches the tag's current digest from Docker Hub, writes it into every
Dockerfile, records the move in web/audit.json and writes it into the register's row
(docs/dependencies.md: the date and what the move picked up). `check` fails when the row and
the record disagree, and warns, without failing, when the recorded move is older than 90 days.

`current` asks Docker Hub whether the pinned digest is still the tag's: what the weekly
workflow (.github/workflows/base-image.yml) and `web/release.sh prepare` ask.

    python -m moolakata.dev.base update [--packages]   --packages: diff Python's version and
                                                      the Debian packages
    python -m moolakata.dev.base check
    python -m moolakata.dev.base current               exit 0: current, 1: the tag moved,
                                                      2: Docker Hub did not answer
"""

import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import urllib.request

from .. import paths
from .audit import AUDIT, record
from .release import images

# Every image's Dockerfile, from the one list of images; the server's first.
DOCKERFILES = tuple(i.dockerfile_path for i in images.load().images)
ARG = re.compile(r"^ARG PYTHON=(?P<image>[\w.-]+:[\w.-]+)@(?P<digest>sha256:[0-9a-f]{64})$", re.M)
WARN_DAYS = 90
REGISTER = paths.ROOT / "docs" / "dependencies.md"
# The register's rows naming the base image: the server's, whose last cell ends with the
# move, and the connector's and Courier's, which follow it.
ROWS = re.compile(
    r"^\| (?P<image>[\w.-]+:[\w.-]+) \| by digest in (the |`(connector|courier)/)Dockerfile", re.M
)
MOVED = re.compile(
    r"^(?P<head>\| (?P<image>[\w.-]+:[\w.-]+) \| by digest in the Dockerfile \|.*)"
    r"Last moved: (?P<date>\d{4}-\d{2}-\d{2})[^|]*\|$",
    re.M,
)
# The packages carrying what S17.8.5 names (OpenSSL, zlib, libjpeg, expat, SQLite), which the
# row names by version; the rest it counts.
SECURITY = re.compile(r"^(openssl|libssl\d|zlib1g|libjpeg|libexpat1|libsqlite3)")


def pinned() -> tuple[str, str]:
    m = ARG.search(DOCKERFILES[0].read_text())
    if not m:
        raise SystemExit("no pinned base image in web/install/Dockerfile")
    return m["image"], m["digest"]


def current_digest(image: str) -> tuple[str, str]:
    """The tag's digest on Docker Hub, and the date it was built."""
    name, tag = image.split(":", 1)
    url = f"https://hub.docker.com/v2/repositories/library/{name}/tags/{tag}"
    with urllib.request.urlopen(url, timeout=30) as r:
        info = json.load(r)
    return info["digest"], str(info.get("last_updated") or "")[:10]


def packages(ref: str) -> dict[str, str]:
    docker = shutil.which("docker") or "docker"
    args = [docker, "run", "--rm", "--entrypoint", "dpkg-query", ref, "-W", "-f"]
    args.append("${Package} ${Version}\\n")
    out = subprocess.run(args, capture_output=True, text=True, check=True).stdout  # noqa: S603
    return dict(line.split(" ", 1) for line in out.splitlines() if " " in line)


def python_version(ref: str) -> str:
    """The image's Python, to the patch: the tag names only its minor version, and Python
    itself is among what a move picks up (S17.8.5)."""
    docker = shutil.which("docker") or "docker"
    code = "import platform; print(platform.python_version())"
    args = [docker, "run", "--rm", "--entrypoint", "python", ref, "-c", code]
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603


def changed(before: dict[str, str], after: dict[str, str]) -> dict[str, tuple[str, str]]:
    return {
        name: (before.get(name, "—"), after.get(name, "—"))
        for name in sorted(set(before) | set(after))
        if before.get(name) != after.get(name)
    }


def picked_up(
    moves: dict[str, tuple[str, str]] | None, python: tuple[str, str] | None = None
) -> str:
    """What a move picked up, as the register's row says it: Python's version, then the
    Debian packages."""
    if moves is None:
        return "the packages not compared"
    was, now = python or ("", "")
    py = f"Python {was} → {now}, " if was != now else f"Python {now}, " if now else ""
    if not moves:
        return f"{py}no Debian package changed"
    named = [f"{n} {a} → {b}" for n, (a, b) in moves.items() if SECURITY.match(n)]
    count = f"{len(moves)} Debian package{'s' if len(moves) != 1 else ''}"
    return f"{py}picked up {count}" + (f", among them {', '.join(named)}" if named else "")


def write_register(text: str, image: str, moved: str, built: str, what: str) -> str:
    """The register with its base image rows naming `image`, and the server's row's last
    move rewritten."""
    m = MOVED.search(text)
    if not m:
        raise SystemExit(f"no base image row with `Last moved:` in {REGISTER.name}")
    was = m["image"]
    tags = f"from {was.split(':', 1)[1]} to {image.split(':', 1)[1]}, " if was != image else ""
    from_hub = f" (Docker Hub's build of {built})" if built else ""
    row = f"{m['head']}Last moved: {moved}, {tags}{what}{from_hub} |"
    text = text[: m.start()] + row + text[m.end() :]
    return ROWS.sub(lambda r: r[0].replace(r["image"], image, 1), text)


def cmd_update(diff_packages: bool) -> int:
    image, old = pinned()
    new, built = current_digest(image)
    rec = record()
    moves, python = None, None
    if new == old:
        print(f"{image} is at the current digest already ({old[:19]}…)")
        if (rec.get("base") or {}).get("digest") == new:
            # Nothing moved, and the move is recorded already: its date stays (S17.8.5).
            return 0
    else:
        for path in DOCKERFILES:
            text = path.read_text()
            path.write_text(ARG.sub(f"ARG PYTHON={image}@{new}", text))
        print(f"{image}: {old[:19]}… → {new[:19]}… in {len(DOCKERFILES)} Dockerfiles")
        if diff_packages:
            python = python_version(f"{image}@{old}"), python_version(f"{image}@{new}")
            print(f"  Python: {python[0]} → {python[1]}")
            moves = changed(packages(f"{image}@{old}"), packages(f"{image}@{new}"))
            for name, (a, b) in moves.items():
                print(f"  {name}: {a} → {b}")
    today = dt.date.today().isoformat()
    rec["base"] = {"image": image, "digest": new, "movedAt": today}
    AUDIT.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
    what = picked_up(moves, python) if new != old else "already the current digest"
    REGISTER.write_text(write_register(REGISTER.read_text(), image, today, built, what))
    print(f"recorded in {AUDIT.relative_to(paths.ROOT)} and {REGISTER.relative_to(paths.ROOT)}")
    return 0


def register_problems(text: str, image: str, moved: str) -> list[str]:
    """Where the register's base image rows disagree with the pinned image and its move."""
    m = MOVED.search(text)
    if not m:
        return ["no base image row with `Last moved:`"]
    out = [
        f"a row names {r['image']}, not {image}" for r in ROWS.finditer(text) if r["image"] != image
    ]
    if m["date"] != moved:
        out.append(f"the row says last moved {m['date']}, web/audit.json {moved}")
    return out


def cmd_check() -> int:
    image, digest = pinned()
    base = record().get("base") or {}
    moved = base.get("movedAt")
    if base.get("digest") != digest or not moved:
        print(
            f"warning: {image}'s digest is not recorded in web/audit.json: "
            "run `web/dev.sh base-update`"
        )
        return 0
    problems = register_problems(REGISTER.read_text(), image, moved)
    if problems:
        print(f"{REGISTER.relative_to(paths.ROOT)} disagrees with web/audit.json:", file=sys.stderr)
        print("\n".join("  " + p for p in problems), file=sys.stderr)
        return 1
    age = (dt.date.today() - dt.date.fromisoformat(moved)).days
    if age > WARN_DAYS:
        print(
            f"warning: {image}'s digest was last moved {age} days ago: run `web/dev.sh base-update`"
        )
    else:
        print(f"{image}: digest moved {age} days ago")
    return 0


def cmd_current() -> int:
    """One line in web/release.sh's form (its report): the pinned digest is the tag's current
    one, or the tag moved, with what moves it."""
    image, pin = pinned()
    try:
        now, built = current_digest(image)
    except (OSError, ValueError, KeyError) as e:
        print(f"FAIL  {image}: Docker Hub did not say its current digest ({e}; ask again)")
        return 2
    if now == pin:
        print(f"ok    {image} is at Docker Hub's current digest ({pin[:19]}…)")
        return 0
    when = f", Docker Hub's build of {built}" if built else ""
    print(
        f"FAIL  {image} moved: pinned {pin[:19]}…, current {now[:19]}…{when} "
        "(merge the weekly base image pull request, or web/dev.sh base-update --packages)"
    )
    return 1


def main(argv: list[str]) -> int:
    what = argv[1] if len(argv) > 1 else "check"
    if what == "update":
        return cmd_update("--packages" in argv)
    if what == "current":
        return cmd_current()
    return cmd_check()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
