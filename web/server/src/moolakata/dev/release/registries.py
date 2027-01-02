"""`web/release.sh check-docker-hub` and `check-ghcr` (docs/RELEASE.md, GENESIS.md §4 and §5):
every image of the list (images.py) has its repository on both registries, public, and on Docker
Hub with the list's short description and overview. What is missing on Docker Hub is made, and
what differs is set, through its API, with a token of the account's that is asked for or read
from DOCKERHUB_TOKEN, never kept or printed. ghcr.io has no API to make a package public, so
there each fix is named: the package's settings page, and the setting's place on it."""

import getpass
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .images import Image, Images
from .report import Report

ORG = "MojoKata"  # the GitHub organization whose packages the images are (GENESIS.md §2)
# The two registries' addresses, another only for the tests' stand-ins.
HUB = os.environ.get("MK_DOCKER_HUB_API", "https://hub.docker.com").rstrip("/")
GHCR = os.environ.get("MK_GHCR", "https://ghcr.io").rstrip("/")
RELEASE = re.compile(r"^\d+\.\d+\.\d+$")
TIMEOUT = 30


class Unanswered(Exception):
    """A registry that did not answer, or answered what it never says: the words to show."""


def _call(method: str, url: str, body: dict | None = None, token: str = "") -> tuple[int, dict]:
    """A JSON call: its status and its body ({} for none). 4xx answers are returned, since they
    are answers (404: no such repository); anything else that fails raises Unanswered."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)  # noqa: S310 - https, or a test's
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 - the registries' own https
            raw = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            raise Unanswered(f"{method} {url} answered {e.code}") from None
        raw, status = e.read(), e.code
    except (OSError, ValueError) as e:
        raise Unanswered(f"{method} {url}: {e}") from None
    try:
        return status, (json.loads(raw) if raw.strip() else {})
    except ValueError:
        return status, {}


def newest(names: list[str]) -> str:
    """The newest release among tag names (`0.2.0`, never `0.2.0-amd64` or `latest`)."""
    found = [n for n in names if RELEASE.match(n)]
    return max(found, key=lambda v: tuple(int(x) for x in v.split("."))) if found else ""


@dataclass
class HubRepo:
    """What Docker Hub shows of one repository to anyone, or None for one it doesn't show."""

    found: dict | None
    tags: list[str]


class DockerHub:
    def __init__(self, owner: str, base: str = HUB):
        self.owner, self.base, self.token = owner, base, ""

    def repo_url(self, name: str) -> str:
        return f"{self.base}/v2/namespaces/{self.owner}/repositories/{name}"

    def read(self, name: str) -> HubRepo:
        status, body = _call("GET", self.repo_url(name), token=self.token)
        if status == 404:
            return HubRepo(None, [])
        if status != 200:
            raise Unanswered(f"Docker Hub answered {status} for {self.owner}/{name}")
        status, tags = _call("GET", self.repo_url(name) + "/tags?page_size=100", token=self.token)
        names = [t.get("name", "") for t in tags.get("results", [])] if status == 200 else []
        return HubRepo(body, names)

    def sign_in(self, secret: str) -> bool:
        """A short-lived bearer for the API from the account's token (Docker's `auth/token`)."""
        status, body = _call(
            "POST", f"{self.base}/v2/auth/token", {"identifier": self.owner, "secret": secret}
        )
        self.token = body.get("access_token", "") if status == 200 else ""
        return bool(self.token)

    def create(self, image: Image, version: str) -> tuple[int, dict]:
        return _call(
            "POST",
            f"{self.base}/v2/namespaces/{self.owner}/repositories",
            {
                "namespace": self.owner,
                "name": image.name,
                "description": image.description,
                "full_description": image.overview(version),
                "registry": "docker.io",
                "is_private": False,
            },
            self.token,
        )

    def describe(self, image: Image, version: str) -> tuple[int, dict]:
        # The route Docker Hub's own pages and the common actions write descriptions through;
        # its published reference names no other.
        return _call(
            "PATCH",
            f"{self.base}/v2/repositories/{self.owner}/{image.name}/",
            {"description": image.description, "full_description": image.overview(version)},
            self.token,
        )


def hub_settings(owner: str, name: str) -> str:
    return f"https://hub.docker.com/repository/docker/{owner}/{name}/settings"


def _wanted_version(repo: HubRepo, given: str, fallback: str) -> str:
    """The release the overview's pull command names: the one given (web/release.sh publish
    gives its own), else the newest the repository holds, else the one being released."""
    return given or newest(repo.tags) or fallback


def _differ(fields: list[str]) -> str:
    return "differs" if len(fields) == 1 else "differ"


def _differences(repo: HubRepo, image: Image, version: str) -> list[str]:
    found = repo.found or {}
    out = []
    if (found.get("description") or "") != image.description:
        out.append("description")
    if (found.get("full_description") or "").rstrip() != image.overview(version).rstrip():
        out.append("overview")
    return out


def _secret(ask: bool) -> str:
    """The account's token: DOCKERHUB_TOKEN, or asked for at a terminal, not shown."""
    secret = os.environ.get("DOCKERHUB_TOKEN", "")
    if not secret and ask:
        secret = getpass.getpass(f"Docker Hub: {TOKEN_NEEDS} (not shown): ")
    return secret.strip()


def _confirm(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


TOKEN_NEEDS = "a token of the account's with Read, Write, Delete"  # noqa: S105 - words, not one


@dataclass
class Change:
    """A repository to make (`create`) or the fields of one to set."""

    image: Image
    version: str
    fields: list[str]

    @property
    def create(self) -> bool:
        return self.fields == ["create"]

    def words(self, owner: str) -> str:
        ref = f"docker.io/{owner}/{self.image.name}"
        if self.create:
            return f"{ref} is not on Docker Hub"
        what = " and ".join(self.fields)
        return f"{ref}: its {what} {_differ(self.fields)} from web/install/images.json"

    def plan(self, owner: str) -> str:
        ref = f"docker.io/{owner}/{self.image.name}"
        what = "to be made, public" if self.create else f"its {' and '.join(self.fields)} to be set"
        return f"{ref}: {what}, its pull command :{self.version}"


def check_docker_hub(
    images: Images,
    report: Report,
    version: str = "",
    fallback: str = "",
    yes: bool = False,
    hub: DockerHub | None = None,
    interactive: bool | None = None,
) -> None:
    """Each image's Docker Hub repository: there, public, described as the list says. What is
    missing or differs is made or set once a token signs in and the change is confirmed."""
    hub = hub or DockerHub(images.owner)
    interactive = sys.stdin.isatty() if interactive is None else interactive
    owner = images.owner
    changes: list[Change] = []
    for image in images.images:
        ref = f"docker.io/{owner}/{image.name}"
        try:
            repo = hub.read(image.name)
        except Unanswered as e:
            report.fail(f"{ref}: Docker Hub did not answer", f"{e}; run it again once it does")
            continue
        want = _wanted_version(repo, version, fallback)
        # Docker Hub shows nobody a private repository: one it doesn't show is read again
        # signed in, once there is a token, to tell the two apart.
        if repo.found is None:
            changes.append(Change(image, want, ["create"]))
            continue
        if repo.found.get("is_private"):
            report.fail(
                f"{ref} is private",
                f"{hub_settings(owner, image.name)}: Visibility settings › Make public",
            )
        else:
            report.ok(f"{ref} is public")
        diff = _differences(repo, image, want)
        if diff:
            changes.append(Change(image, want, diff))
        else:
            report.ok(f"{ref}: its description and overview, its pull command :{want}")
    if not changes:
        return
    for change in changes:
        report.note(change.plan(owner))
    secret = _secret(ask=interactive)
    if not secret:
        for change in changes:
            report.fail(
                change.words(owner),
                f"run web/release.sh check-docker-hub with {TOKEN_NEEDS}, in DOCKERHUB_TOKEN "
                "or typed at a terminal",
            )
        return
    if not hub.sign_in(secret):
        for change in changes:
            report.fail(change.words(owner), f"the token did not sign in as {owner}: {TOKEN_NEEDS}")
        return
    hidden = [c for c in changes if c.create]
    for change in hidden:
        try:
            seen = hub.read(change.image.name)
        except Unanswered as e:
            report.fail(f"docker.io/{owner}/{change.image.name}: Docker Hub did not answer", str(e))
            changes.remove(change)
            continue
        if seen.found is not None:
            changes.remove(change)
            report.fail(
                f"docker.io/{owner}/{change.image.name} is private",
                f"{hub_settings(owner, change.image.name)}: Visibility settings › Make public, "
                "then run this again",
            )
    if not changes:
        return
    asked = f"Make these {len(changes)} changes on Docker Hub as {owner}?"
    if not yes and not (interactive and _confirm(asked)):
        for change in changes:
            report.fail(change.words(owner), "nothing changed: answered no")
        return
    for change in changes:
        _apply(hub, owner, change, report)


def _apply(hub: DockerHub, owner: str, change: Change, report: Report) -> None:
    image, want = change.image, change.version
    ref = f"docker.io/{owner}/{image.name}"
    status, body = hub.create(image, want) if change.create else hub.describe(image, want)
    if status not in (200, 201):
        words = str(body.get("message") or body.get("detail") or body.get("errinfo") or "")
        needs = f"; {TOKEN_NEEDS}" if status in (401, 403) else ""
        report.fail(
            f"{ref}: Docker Hub refused the change ({status})", f"{words}{needs}".strip("; ")
        )
        return
    # Read back as anyone reads it, not as the change's answer says it went.
    token, hub.token = hub.token, ""
    try:
        repo = hub.read(image.name)
    except Unanswered as e:
        report.fail(f"{ref}: changed, but Docker Hub did not answer its reading", str(e))
        return
    finally:
        hub.token = token
    if repo.found is None:
        report.fail(
            f"{ref} is not public once made",
            f"{hub_settings(owner, image.name)}: Visibility settings › Make public",
        )
        return
    left = _differences(repo, image, want)
    if left:
        report.fail(
            f"{ref}: its {' and '.join(left)} still {_differ(left)} once set",
            f"{hub_settings(owner, image.name).removesuffix('/settings')}: Edit, and set them",
        )
        return
    made = "made, public, with " if change.create else ""
    report.ok(f"{ref}: {made}its description and overview, its pull command :{want}")


# ghcr.io --------------------------------------------------------------------------------------


def ghcr_public(owner: str, name: str, base: str = GHCR) -> bool:
    """Whether anyone can read the package's tags: an anonymous pull's token, then its list."""
    scope = urllib.parse.quote(f"repository:{owner}/{name}:pull")
    status, body = _call("GET", f"{base}/token?scope={scope}")
    token = body.get("token", "") if status == 200 else ""
    if not token:
        return False
    status, _ = _call("GET", f"{base}/v2/{owner}/{name}/tags/list", token=token)
    return status == 200


def gh_package(name: str) -> str:
    """What GitHub says of the organization's package: `public`, `private`, `missing`, or
    `unknown` (gh not signed in, or not answering). Without the read:packages scope GitHub
    still answers 404 for a package that isn't there, and 403 for one that is."""
    try:
        done = subprocess.run(  # noqa: S603 - gh, the maintainer's own
            ["gh", "api", f"orgs/{ORG}/packages/container/{name}", "--jq", ".visibility"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=60,
        )
    except OSError, subprocess.TimeoutExpired:
        return "unknown"
    out = (done.stdout + done.stderr).strip()
    if done.returncode == 0 and out in ("public", "private"):
        return out
    if "HTTP 404" in out or "Package not found" in out:
        return "missing"
    if "read:packages" in out or "HTTP 403" in out:
        return "exists"
    return "unknown"


def package_settings(name: str) -> str:
    return f"https://github.com/orgs/{ORG}/packages/container/{name}/settings"


def check_ghcr(images: Images, report: Report, public=ghcr_public, package=gh_package) -> None:
    """Each image's package on ghcr.io is public; where it is missing or private, what to do."""
    make_public = "Danger Zone › Change visibility › Public"
    for image in images.images:
        ref = f"ghcr.io/{images.owner}/{image.name}"
        try:
            if public(images.owner, image.name):
                report.ok(f"{ref} is public")
                continue
        except Unanswered as e:
            report.fail(f"{ref}: ghcr.io did not answer", f"{e}; run it again once it does")
            continue
        seen = package(image.name)
        if seen == "missing":
            report.fail(
                f"{ref} is not on ghcr.io yet",
                "the first release run that builds it makes it, as a private package, "
                f"RELEASE.md §6; then {package_settings(image.name)}: {make_public}",
            )
        elif seen in ("private", "exists"):
            report.fail(f"{ref} is private", f"{package_settings(image.name)}: {make_public}")
        else:
            report.fail(
                f"{ref} is not public, or not there",
                f"if it is there, {package_settings(image.name)}: {make_public}; if not, the "
                "first release run that builds it makes it (gh signed in as a maintainer tells "
                "the two apart)",
            )
