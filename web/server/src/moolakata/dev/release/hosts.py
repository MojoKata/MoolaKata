"""The hosts `web/release.sh deploy` runs DEPLOY.md on (docs/RELEASE.md §10): the owner's own, in a
file of theirs that git ignores (web/.dev/deploy.toml, or the one --hosts names), or the lab's
two (--lab): this machine's Docker and the TrueNAS lab's VM (docs/test-plan.md).

    # web/.dev/deploy.toml
    [[host]]
    name = "pve"                  # how the report names it
    kind = "docker"               # a Docker host, DEPLOY.md §3 (its VM and Docker already there)
    ssh = "debian@192.168.1.50"   # ssh's destination, with a key that signs in unasked;
                                  # left out: this machine
    address = "192.168.1.50"      # the address browsers use
    on = "Proxmox VE 9.2 with a Debian 13 guest and Docker Engine 29"   # DEPLOY.md's words
    test = "T10"                  # the test plan's item the run counts as, if any
    upgrade = "~/moolakata"       # a server at the last release, upgraded as §6 says
    phrase = "~/.config/moolakata/pve.phrase"        # its recovery phrase (asked when left out)
    words = "~/.config/moolakata/pve.words"          # its connector's words (asked when left out)
    fresh = "~/moolakata-fresh"   # a folder for a new install as §3.3 says; deploy's own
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

Only `name`, `kind`, `address`, `on`, and `upgrade` or `fresh` (or both) are needed; a TrueNAS
host needs `api`, `user` and `password_env` too. Secrets are never in the file: a phrase, words
or a password is in a file of its own, the environment, or asked for."""

import os
import re
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from ... import paths

FILE = paths.WEB / ".dev" / "deploy.toml"
KINDS = ("docker", "truenas")
SERVER_PORT, CONNECTOR_PORT = 37373, 37374


@dataclass(frozen=True)
class Host:
    name: str
    kind: str
    address: str
    on: str
    test: str = ""
    ssh: str = ""
    upgrade: str = ""
    fresh: str = ""
    port: int = SERVER_PORT
    connector_port: int = CONNECTOR_PORT
    phrase: str = ""
    words: str = ""
    api: str = ""
    user: str = ""
    password_env: str = ""
    pool: str = "tank"
    # The lab's own: its NAS's images are the lab's builds until removed, its apps its own.
    lab: bool = field(default=False, compare=False)

    @property
    def base(self) -> str:
        return f"https://{self.address}:{self.port}"

    @property
    def connector_base(self) -> str:
        return f"https://{self.address}:{self.connector_port}"


KEYS = {f.name for f in fields(Host)} - {"lab"}
TEXT = KEYS - {"port", "connector_port"}
REQUIRED = ("name", "kind", "address", "on")


def parse(text: str, where: str = "deploy.toml") -> tuple[list[Host], list[str]]:
    """The hosts, and every problem with the file, each its own line (none stops the others
    from being found)."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        return [], [f"{where} is not TOML: {e}"]
    rows = data.get("host")
    extra = sorted(set(data) - {"host"})
    problems = [f"{where}: [{k}] is not a section deploy reads (only [[host]])" for k in extra]
    if not isinstance(rows, list) or not rows:
        return [], [*problems, f"{where} must name at least one [[host]]"]
    hosts, seen = [], set()
    for n, row in enumerate(rows, 1):
        label = (
            row.get("name") if isinstance(row.get("name"), str) and row.get("name") else f"host {n}"
        )
        found = []
        for key in sorted(set(row) - KEYS):
            found.append(f"{label}: {key} is not a setting deploy reads")
        for key in REQUIRED:
            if not isinstance(row.get(key), str) or not row[key].strip():
                found.append(f"{label}: {key} is required")
        for key in TEXT & set(row):
            if not isinstance(row[key], str):
                found.append(f"{label}: {key} must be text")
        for key in ("port", "connector_port"):
            if key in row and (not isinstance(row[key], int) or not 1 <= row[key] <= 65535):
                found.append(f"{label}: {key} must be a port from 1 to 65535")
        kind = row.get("kind")
        if isinstance(kind, str) and kind and kind not in KINDS:
            found.append(f"{label}: kind must be docker or truenas")
        if not row.get("upgrade") and not row.get("fresh"):
            found.append(f"{label}: upgrade or fresh is required (or both)")
        if kind == "truenas":
            for key in ("api", "user", "password_env"):
                if not isinstance(row.get(key), str) or not row.get(key):
                    found.append(f"{label}: {key} is required for a TrueNAS host")
            if (
                isinstance(row.get("api"), str)
                and row["api"]
                and not row["api"].startswith("https://")
            ):
                found.append(f"{label}: api must start with https://")
        if kind == "docker" and row.get("pool"):
            found.append(f"{label}: pool is a TrueNAS host's setting")
        test = row.get("test", "")
        if isinstance(test, str) and test and not re.fullmatch(r"T\d+", test):
            found.append(f"{label}: test must be a test plan's id, like T10")
        if label in seen:
            found.append(f"{label} is named twice")
        seen.add(label)
        same = row.get("upgrade") and row.get("upgrade") == row.get("fresh")
        if same:
            found.append(f"{label}: fresh must be another folder or app than upgrade")
        if row.get("upgrade") and row.get("fresh") and row.get("port", SERVER_PORT) == SERVER_PORT:
            found.append(
                f"{label}: port must be another than {SERVER_PORT} for a fresh install beside "
                "the upgraded one"
            )
        problems += found
        if not found:
            hosts.append(Host(**{k: v for k, v in row.items() if k in KEYS}))
    return hosts, problems


def load(path: Path = FILE) -> tuple[list[Host], list[str]]:
    if not path.is_file():
        return [], [
            f"no hosts: {path} is not there (write it in docs/RELEASE.md §10's shape, or run "
            "deploy with --lab)"
        ]
    return parse(path.read_text(), str(path))


def expand(path: str) -> Path:
    """A file on this machine that the hosts file names (a phrase's, words')."""
    return Path(os.path.expanduser(path))


def lab_hosts(docker_version: str) -> list[Host]:
    """The lab's two: this machine's Docker, on ports of its own, and the TrueNAS lab's VM,
    reached on this machine's loopback (docs/test-plan.md, "The TrueNAS lab")."""
    from ..truenas_lab import ADMIN, APART_PORT, API_PORT, ISO, YAML_PORT

    truenas = re.sub(r"^TrueNAS-SCALE-|\.iso$", "", ISO)
    return [
        Host(
            name="lab-docker",
            kind="docker",
            address="127.0.0.1",
            on=f"a Docker host, Docker Engine {docker_version}"
            if docker_version
            else "a Docker host",
            fresh=str(paths.WEB / ".dev" / "deploy" / "lab-docker"),
            port=37393,
            connector_port=37394,
            lab=True,
        ),
        Host(
            name="lab-truenas",
            kind="truenas",
            address="127.0.0.1",
            on=f"TrueNAS Community Edition {truenas} (the TrueNAS lab)",
            test="T11",
            fresh="moolakata",
            port=YAML_PORT,
            connector_port=APART_PORT,
            api=f"https://127.0.0.1:{API_PORT}",
            user=ADMIN,
            password_env="",
            lab=True,
        ),
    ]
