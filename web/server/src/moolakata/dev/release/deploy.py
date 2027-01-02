"""`web/release.sh deploy VERSION` (docs/RELEASE.md §10): DEPLOY.md run with the published images
on the hosts it is given (hosts.py), each step its own line:

1. before any host, the release's manifest, release.json (manifest.py), downloaded from the
   published release, its attestation checked and its version the one given: its digests are
   the ones every host must end up running, and each release file deploy reads (a host's
   compose file, TrueNAS's YAML) must be its by SHA-256;
2. on each host: a server at the last release upgraded as DEPLOY.md §6 says and unlocked, and a
   new one installed as §3.3 (a Docker host) or §4 and §8.2 (TrueNAS) say, its welcome gone
   through; each then says VERSION, as the sidebar, the connector's page and Courier's status
   show it;
3. the sidebar's and the connector's page's version photographed (docs/release/version-app.png
   and version-connector.png), from the first new install;
4. DEPLOY.md's second paragraph, naming the release and the hosts, written on a branch of main,
   and the record's pull request opened, once asked;
5. the release notes' "Tried by hand" lines for the test plan's items it ran.

What it cannot do alone is a `todo` line naming the step: a host's making (DEPLOY.md §3.1, §3.2,
§4.1's pool), a phrase or words nobody gave it, a NAS it may not run a root command on."""

import getpass
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ... import paths
from . import images as image_list
from . import manifest
from .hosts import Host, expand
from .report import Report

REPO = "MojoKata/MoolaKata"
DEPLOY = "docs/DEPLOY.md"
TEST_PLAN = paths.ROOT / "docs" / "test-plan.md"
SHOTS = ("version-app.png", "version-connector.png")
OUT = paths.WEB / ".dev" / "deploy"  # what a run keeps: a new install's sign-in, its screenshots
WAIT_UP, WAIT_PAIRED = 300, 240  # seconds: a server's first start, Courier's pairing (S19.5.2)


class StepFailed(Exception):
    """A step that failed: what, and how to fix it."""

    def __init__(self, what: str, fix: str = ""):
        super().__init__(what)
        self.what, self.fix = what, fix


@dataclass
class Ran:
    """What one host's run did, for the record and the notes."""

    host: Host
    upgraded: bool = False
    fresh: bool = False
    shots: dict[str, Path] = field(default_factory=dict)


def cmd(*argv: str, stdin: str | None = None, seconds: float = 600) -> subprocess.CompletedProcess:
    """A command of this machine's (git, gh, docker, ssh), its output kept, never a shell's."""
    try:
        return subprocess.run(  # noqa: S603 - the tools' own arguments, never a shell line
            list(argv), input=stdin, capture_output=True, text=True, timeout=seconds
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            list(argv), 124, "", f"still running after {seconds:.0f}s"
        )


def git(*args: str, at: Path = paths.ROOT) -> subprocess.CompletedProcess:
    return cmd("git", "-C", str(at), *args)


# --- the pieces every host shares ---------------------------------------------------------


def http():
    import httpx

    return httpx.Client(verify=False, timeout=60)  # noqa: S501 - a test server's own certificate


def health(client, base: str) -> str:
    try:
        return client.get(base + "/healthz").json().get("status", "")
    except Exception:
        return ""


def until(what: str, check, seconds: float, every: float = 3):
    """check() until it returns something true, at most `seconds`; the wait names what it waited
    for when it runs out."""
    end = time.monotonic() + seconds
    while True:
        got = check()
        if got:
            return got
        if time.monotonic() > end:
            raise StepFailed(f"{what} not within {seconds:.0f}s")
        time.sleep(every)


def server_version(client, base: str) -> str:
    r = client.get(base + "/ui/api/unlock")
    return r.json().get("version", "") if r.status_code == 200 else ""


def unlock(client, base: str, phrase: str) -> None:
    r = client.post(base + "/ui/api/unlock", json={"phrase": phrase}, headers={"Origin": base})
    if r.status_code != 200:
        raise StepFailed(f"the unlock answered {r.status_code}", "check the phrase given")


def welcome(client, base: str) -> tuple[str, str]:
    """The welcome as a browser goes through it (DEPLOY.md §5): the phrase, three words back, the
    first admin. Returns the phrase and the admin's password."""
    until(f"{base} new and answering", lambda: health(client, base) == "uninitialized", WAIT_UP)
    head = {"Origin": base}
    offer = client.post(base + "/ui/api/welcome/phrase", headers=head).json()
    back = {
        "token": offer["token"],
        "words": {str(n): offer["words"][n - 1] for n in offer["check"]},
    }
    r = client.post(base + "/ui/api/welcome/key", json=back, headers=head)
    if r.status_code != 200:
        raise StepFailed(f"the welcome's key answered {r.status_code}")
    until(f"{base} open once its key is made", lambda: health(client, base) == "ok", 120)
    password = secrets.token_urlsafe(18)
    admin = {
        "displayName": "Release Check",
        "sex": "female",
        "email": "release@example.org",
        "password": password,
    }
    r = client.post(base + "/ui/api/welcome/admin", json=admin, headers=head)
    if r.status_code != 200:
        raise StepFailed(f"the welcome's first admin answered {r.status_code}")
    return " ".join(offer["words"]), password


def sign_in(client, base: str, password: str) -> None:
    r = client.post(
        base + "/ui/api/session",
        json={"login": "admin", "password": password},
        headers={"Origin": base},
    )
    if r.status_code != 200:
        raise StepFailed(f"the sign-in answered {r.status_code}")


def courier_paired(client, base: str, version: str) -> dict:
    """Settings › Courier once Courier is paired beside the server and unlocked (DEPLOY.md §9.2),
    at the version."""

    def seen():
        v = client.get(base + "/ui/api/settings/courier").json()
        ok = v.get("state") == "paired" and not v.get("locked") and v.get("courierVersion")
        return v if ok else None

    v = until("Courier paired beside the server (DEPLOY.md §9.2)", seen, WAIT_PAIRED, every=5)
    if v.get("courierVersion") != version:
        raise StepFailed(f"Courier says {v.get('courierVersion')}, not {version}")
    return v


def connector_welcome(client, base: str) -> str:
    """The connector's welcome on its page (DEPLOY.md §8.1 step 2): its words, then three back."""
    head = {"Origin": base}
    until(f"the connector's page at {base}", lambda: _page(client, base), WAIT_UP)
    text = client.post(base + "/welcome", data={}, headers=head).text
    token = re.search(r'name="token" value="([^"]+)"', text)
    words = (
        re.findall(r"<b>([a-z]+)</b>", text.split('class="words"')[1].split("</div></div>")[0])
        if 'class="words"' in text
        else []
    )
    if not token or len(words) != 12:
        raise StepFailed("the connector's page showed no welcome", "is its vault made already?")
    text = client.post(
        base + "/welcome/check", data={"token": token[1], "kept": "yes"}, headers=head
    ).text
    picks = [int(n) for n in re.findall(r'name="word(\d+)"', text)]
    form = {"token": token[1], **{f"word{n}": words[n - 1] for n in picks}}
    r = client.post(base + "/welcome/vault", data=form, headers=head, follow_redirects=False)
    if r.status_code != 303:
        raise StepFailed(f"the connector's vault answered {r.status_code}")
    return " ".join(words)


def _page(client, base: str) -> str:
    try:
        r = client.get(base + "/")
    except Exception:
        return ""
    return r.text if r.status_code == 200 else ""


def connector_version(client, base: str) -> str:
    """The version the connector's page shows beside its name."""
    m = re.search(r"· ([0-9][\w.-]*)</div>", _page(client, base))
    return m[1] if m else ""


def shots(host: Host, password: str, out: Path) -> dict[str, Path]:
    """The sidebar's version and the connector page's, at 1440×900, as PNGs of 256 colors."""
    from playwright.sync_api import sync_playwright

    from ..truenas_lab.browser import VIEW, save

    out.mkdir(parents=True, exist_ok=True)
    made = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            ctx = browser.new_context(viewport=VIEW, ignore_https_errors=True)
            r = ctx.request.post(
                host.base + "/ui/api/session",
                headers={"Origin": host.base},
                data={"login": "admin", "password": password},
            )
            if r.status != 200:
                raise StepFailed(f"the browser's sign-in answered {r.status}")
            page = ctx.new_page()
            page.goto(host.base + "/ui/", wait_until="networkidle")
            made[SHOTS[0]] = _element(page, ".brand", out / SHOTS[0], save)
            page = ctx.new_page()
            page.goto(host.connector_base + "/", wait_until="networkidle")
            made[SHOTS[1]] = _element(page, ".acct-row", out / SHOTS[1], save)
        finally:
            browser.close()
    return made


def _element(page, selector: str, out: Path, save) -> Path:
    """The element's box and a margin, from a screenshot of the whole page."""
    from PIL import Image

    box = page.locator(selector).first.bounding_box()
    if not box:
        raise StepFailed(f"no {selector} on {page.url}")
    save(page, out)
    pad = 16
    with Image.open(out) as whole:
        cut = whole.crop(
            (
                max(0, int(box["x"]) - pad),
                max(0, int(box["y"]) - pad),
                int(box["x"] + box["width"]) + pad * 6,
                int(box["y"] + box["height"]) + pad,
            )
        )
        cut.save(out)
    return out


def secret(what: str, file: str, report: Report, host: Host) -> str:
    """A phrase or words: from the file the hosts file names, else asked at a terminal; none is
    a step left to a person."""
    if file:
        path = expand(file)
        try:
            return path.read_text().strip()
        except OSError as e:
            raise StepFailed(f"{host.name}: {what} not read from {path}", str(e)) from None
    if sys.stdin.isatty():
        return getpass.getpass(f"{host.name}: {what} (not shown): ").strip()
    return ""


def keep(host: Host, version: str, name: str, text: str) -> Path:
    """What a new install needs later (its phrase, its admin's password, its words), kept in
    git-ignored web/.dev/deploy/, readable by this account alone."""
    d = OUT / version / host.name
    d.mkdir(parents=True, exist_ok=True)
    path = d / name
    path.write_text(text + "\n")
    path.chmod(0o600)
    return path


def move_tags(compose: str, names: list[str], owner: str, version: str) -> str:
    """DEPLOY.md §6 step 1: each image line of the list's images moved to the version."""

    def moved(m: re.Match) -> str:
        return f"{m[1]}:{version}" if (m[2], m[3]) in listed else m[0]

    listed = {(owner, n) for n in names}
    return re.sub(
        r"(image:\s*(?:ghcr\.io/|docker\.io/)?([\w.-]+)/([\w.-]+)):[\w.-]+", moved, compose
    )


def named_versions(compose: str, names: list[str], owner: str) -> set[str]:
    found = re.findall(r"([\w.-]+)/([\w.-]+):([\w.-]+)", compose)
    return {v for o, n, v in found if o == owner and n in names}


# --- a Docker host, DEPLOY.md §3.3 and §6 ---------------------------------------------------


class Shell:
    """Commands on a Docker host: over SSH, or on this machine."""

    def __init__(self, ssh: str):
        self.ssh = ssh

    def run(self, command: str, stdin: str = "", seconds: float = 900) -> tuple[int, str]:
        argv = (
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", self.ssh, command]
            if self.ssh
            else ["bash", "-c", command]
        )
        done = cmd(*argv, stdin=stdin, seconds=seconds)
        return done.returncode, (done.stdout + done.stderr).strip()

    def must(
        self, command: str, what: str, fix: str = "", stdin: str = "", seconds: float = 900
    ) -> str:
        code, out = self.run(command, stdin, seconds)
        if code:
            raise StepFailed(what, f"{fix + ': ' if fix else ''}{out[-600:]}")
        return out


def folder(path: str) -> str:
    """A folder for a remote shell: `~/x` stays the host's own home."""
    return '"$HOME"/' + shlex.quote(path[2:]) if path.startswith("~/") else shlex.quote(path)


class Target:
    """What both kinds of host share: their steps' reporting, and the checks made over HTTPS."""

    host: Host
    version: str
    report: Report

    def step(self, what: str, fn, *args) -> bool:
        """One step: `ok` and what it did, or `FAIL` and how to fix it; the caller runs no later
        step of that install after a failure."""
        try:
            fn(*args)
        except StepFailed as e:
            self.report.fail(f"{self.host.name}: {e.what}", e.fix)
            return False
        except Exception as e:
            self.report.fail(f"{self.host.name}: {what}", f"{type(e).__name__}: {str(e)[-600:]}")
            return False
        self.report.ok(f"{self.host.name}: {what}")
        return True

    def _unlock(self, client, base: str, phrase: str) -> None:
        until(f"{base} locked after the upgrade", lambda: health(client, base) == "locked", WAIT_UP)
        unlock(client, base, phrase)
        until(f"{base} open after its unlock", lambda: health(client, base) == "ok", 300)

    def _says(self, client, base: str) -> None:
        got = server_version(client, base)
        if got != self.version:
            raise StepFailed(f"the server says {got or 'nothing'}, not {self.version}")

    def _page_says(self, client) -> None:
        got = connector_version(client, self.host.connector_base)
        if got != self.version:
            raise StepFailed(
                f"the connector's page shows {got or 'no version'}, not {self.version}"
            )

    def _photograph(self, ran: Ran, password: str) -> None:
        h = self.host
        if self.step(
            "the sidebar's and the connector page's version photographed",
            lambda: ran.shots.update(shots(h, password, OUT / self.version / h.name)),
        ):
            self.report.note(f"in {OUT / self.version / h.name}")


class Docker(Target):
    def __init__(self, host: Host, listed, version: str, report: Report, manifest: dict):
        self.host, self.listed, self.version, self.report = host, listed, version, report
        self.sh, self.manifest, self.digests = Shell(host.ssh), manifest, digests_of(manifest)
        self.owner, self.names = listed.owner, listed.names

    def reach(self) -> bool:
        where = self.host.ssh or "this machine"
        code, out = self.sh.run("docker version --format '{{.Server.Version}}'", seconds=60)
        if code:
            fix = f"ssh {self.host.ssh} docker version must answer" if self.host.ssh else "Docker"
            self.report.fail(
                f"{self.host.name}: Docker not reached on {where}", f"{fix}: {out[-300:]}"
            )
            return False
        self.report.ok(f"{self.host.name}: Docker Engine {out} on {where}")
        if not self.host.lab:
            self.report.todo(
                f"{self.host.name}: DEPLOY.md §3.1 and §3.2 (the VM and Docker) are the host's "
                "making, done before deploy runs"
            )
        return True

    def running(self, project: str, service: str) -> str:
        """The image a compose service's container runs, by the digest it was pulled by."""
        out = self.sh.must(
            f"cd {project} && docker inspect --format '{{{{index .RepoDigests 0}}}}' "
            f"$(docker compose images -q {service} | head -1)",
            f"the image {service} runs not read",
        )
        return out.rsplit("@", 1)[-1]

    def published(self, project: str, services: dict[str, str]) -> str:
        """Each service runs the published image: the same digest as ghcr.io's (§1)."""
        wrong = []
        for service, image in services.items():
            got = self.running(project, service)
            if got != self.digests.get(image):
                wrong.append(
                    f"{service} runs {got[:19]}…, ghcr.io has {self.digests.get(image, '')[:19]}…"
                )
        if wrong:
            raise StepFailed("not the published images", "; ".join(wrong))
        return f"{', '.join(services)} run the published images"

    # DEPLOY.md §6: the last release's server moved to this one.

    def upgrade(self) -> bool:
        h, project = self.host, folder(self.host.upgrade)
        compose = self.sh.run(f"cat {project}/compose.yaml")[1]
        before = named_versions(compose, self.names, self.owner)
        if not before:
            self.report.fail(
                f"{h.name}: {h.upgrade}/compose.yaml names none of the images",
                "upgrade must be the folder of a server installed as DEPLOY.md §3.3",
            )
            return False
        services = self.sh.run(f"cd {project} && docker compose ps --services --status running")[
            1
        ].split()
        moved = move_tags(compose, self.names, self.owner, self.version)
        if not self.step(
            f"§6 step 1: {h.upgrade}/compose.yaml moved from {', '.join(sorted(before))} "
            f"to {self.version}",
            self.sh.must,
            f"cat > {project}/compose.yaml",
            "compose.yaml not written",
            "",
            moved,
        ):
            return False
        if not self.step(
            "§6 step 1: docker compose up -d moolakata courier",
            self.sh.must,
            f"cd {project} && docker compose up -d moolakata courier",
            "the server and Courier not started",
            "docker compose logs moolakata",
        ):
            return False
        base = self._published_base(project)
        phrase = secret("the upgraded server's recovery phrase", h.phrase, self.report, h)
        client = http()
        if not phrase:
            self.report.todo(
                f"{h.name}: §6 step 2, unlock {base} with its phrase (DEPLOY.md §5); "
                "deploy was given none (phrase in the hosts file)"
            )
            return False
        ok = self.step("§6 step 2: unlocked with its phrase", self._unlock, client, base, phrase)
        ok = ok and self.step(f"its version is {self.version}", self._says, client, base)
        ok = ok and self.step(
            f"Courier unlocked by the server, at {self.version}", self._courier_unlocked, project
        )
        image = {"moolakata": "moolakata", "courier": "moolakata-courier"}
        ok = ok and self.step("the published images", self.published, project, image)
        if ok and "connector" in services:
            ok = self._connector_upgrade(project)
        return bool(ok)

    def _published_base(self, project: str) -> str:
        out = self.sh.run(f"cd {project} && docker compose port moolakata 37373")[1]
        port = out.rsplit(":", 1)[-1].strip() if out else str(self.host.port)
        return f"https://{self.host.address}:{port}"

    def _courier_unlocked(self, project: str) -> str:
        def seen():
            code, out = self.sh.run(
                f"cd {project} && docker compose exec -T courier moolakata-courier status --json"
            )
            try:
                v = json.loads(out) if code == 0 else {}
            except ValueError:
                v = {}
            return v if v.get("state") == "paired" and v.get("locked") is False else None

        v = until("Courier unlocked by the server (S19.4.2)", seen, 180, every=5)
        if v.get("version") != self.version:
            raise StepFailed(f"Courier says {v.get('version')}, not {self.version}")
        return ""

    def _connector_upgrade(self, project: str) -> bool:
        h = self.host
        if not self.step(
            "§6 step 3: docker compose up -d connector",
            self.sh.must,
            f"cd {project} && docker compose up -d connector",
            "the connector not started",
        ):
            return False
        words = secret("the upgraded connector's words", h.words, self.report, h)
        if not words:
            self.report.todo(
                f"{h.name}: §6 step 3, unlock the connector on its page with its words"
            )
            return True
        ok = self.step(
            "§6 step 3: the connector unlocked with its words",
            self.sh.must,
            f"cd {project} && docker compose exec -T connector moolakata-connector unlock",
            "the connector's unlock refused",
            "check the words given",
            words,
        )
        return bool(
            ok and self.step(f"the connector runs {self.version}", self._connector_says, project)
        )

    def _connector_says(self, project: str) -> str:
        out = self.sh.must(
            f"cd {project} && docker compose exec -T connector moolakata-connector status --json",
            "the connector's status not read",
        )
        got = json.loads(out).get("version")
        if got != self.version:
            raise StepFailed(f"the connector says {got}, not {self.version}")
        return ""

    # DEPLOY.md §3.3 and §8.1: a new install of this release.

    def fresh(self, ran: Ran) -> bool:
        h, project = self.host, folder(self.host.fresh)
        mark = ".mk-deploy"
        code, _ = self.sh.run(f"test -e {project}")
        if code == 0 and self.sh.run(f"test -e {project}/{mark}")[0]:
            self.report.fail(
                f"{h.name}: {h.fresh} is there and is not deploy's own",
                "fresh must name a folder deploy makes (or made before)",
            )
            return False
        if code == 0:
            self.step(f"an earlier deploy's {h.fresh} removed", self._remove, project)
        url = f"https://github.com/{REPO}/releases/download/v{self.version}/compose.tls.yaml"
        toml = (
            '[server]\nname = "moolakata"\nmode = "tls"\nport = 37373\n\n[paths]\n'
            'data = "/var/lib/moolakata"\nbackups = "/var/backups/moolakata"\n\n'
            f'[tls]\nnames = ["{h.address}"]\n'
        )
        own = f"ghcr.io/{self.owner}/moolakata:{self.version}"
        steps = [
            (
                f"§3.3 step 1: {h.fresh}, the release's compose.tls.yaml",
                self.sh.must,
                f"mkdir -p {project} && touch {project}/{mark} && cd {project} && "
                f"curl -fsSLo compose.yaml {shlex.quote(url)}",
                "the release's compose file not fetched",
                f"{url} must answer",
            ),
            (
                "compose.tls.yaml is release.json's, by its SHA-256",
                self._same_file,
                project,
                "compose.tls.yaml",
                "compose.yaml",
            ),
            (
                "§3.3 step 1: data and backups, given to the server's account",
                self.sh.must,
                f"cd {project} && mkdir -p data backups && "
                f'docker run --rm --user 0:0 -v "$PWD":/w --entrypoint chown {own} '
                "10001:10001 /w/data /w/backups",
                "data and backups not made",
            ),
            (
                "§3.3 step 2: moolakata-tls.toml names the host's address",
                self.sh.must,
                f"cat > {project}/moolakata-tls.toml",
                "moolakata-tls.toml not written",
                "",
                toml,
            ),
        ]
        if h.port != 37373 or h.connector_port != 37374:
            steps.append(
                (
                    f"its ports {h.port} and {h.connector_port}, beside the upgraded server's",
                    self.sh.must,
                    f'cd {project} && sed -i -e \'s/"37373:37373"/"{h.port}:37373"/\' '
                    f'-e \'s/"37374:37374"/"{h.connector_port}:37374"/\' compose.yaml',
                    "its ports not set",
                )
            )
        steps.append(
            (
                "§3.3 step 3: docker compose up -d moolakata courier",
                self.sh.must,
                f"cd {project} && docker compose up -d moolakata courier",
                "the server and Courier not started",
                "docker compose logs moolakata",
            )
        )
        for what, fn, *args in steps:
            if not self.step(what, fn, *args):
                return False
        client = http()
        try:
            phrase, password = welcome(client, h.base)
        except StepFailed as e:
            self.report.fail(f"{h.name}: §5, the welcome: {e.what}", e.fix)
            return False
        kept = keep(h, self.version, "server.txt", f"{h.base}\nadmin\n{password}\n{phrase}")
        self.report.ok(f"{h.name}: §5, the welcome made the key and the admin (kept in {kept})")
        ok = self.step(f"its version is {self.version}", self._says, client, h.base)
        ok = ok and self.step("signed in", sign_in, client, h.base, password)
        ok = ok and self.step(
            f"§9.2: Courier paired beside it by itself, at {self.version}",
            lambda: courier_paired(client, h.base, self.version),
        )
        image = {"moolakata": "moolakata", "courier": "moolakata-courier"}
        ok = ok and self.step("the published images", self.published, project, image)
        if not ok:
            return False
        key = "MOOLAKATA_CONNECTOR_NAMES"
        names = f'sed -i \'s/{key}: ""/{key}: "{h.address}"/\' compose.yaml'
        if not self.step(
            "§8.1 step 1: the connector started, its page naming the address",
            self.sh.must,
            f"cd {project} && {names} && docker compose up -d connector",
            "the connector not started",
        ):
            return False
        try:
            words = connector_welcome(client, h.connector_base)
        except StepFailed as e:
            self.report.fail(f"{h.name}: §8.1 step 2: {e.what}", e.fix)
            return False
        keep(h, self.version, "connector.txt", f"{h.connector_base}\n{words}")
        self.report.ok(f"{h.name}: §8.1 step 2: its page made the vault")
        ok = self.step(f"the connector's page shows {self.version}", self._page_says, client)
        ok = ok and self.step(
            "the connector runs the published image",
            self.published,
            project,
            {"connector": "moolakata-connector"},
        )
        ran.fresh = bool(ok)
        if ok:
            self._photograph(ran, password)
        return bool(ok)

    def _same_file(self, project: str, name: str, there: str) -> None:
        """A release's file as the host fetched it, by its SHA-256 against the manifest's."""
        out = self.sh.must(f"sha256sum {project}/{there}", f"{name} not read on the host")
        got = "sha256:" + out.split()[0]
        want = self.manifest["files"].get(name)
        if got != want:
            raise StepFailed(
                f"{name} is not release.json's",
                f"the host fetched {got}, release.json names {want}: do not install it (§11)",
            )

    def _remove(self, project: str) -> str:
        self.sh.must(
            f"cd {project} && docker compose down -v --remove-orphans >/dev/null 2>&1; "
            f"docker run --rm --user 0:0 -v {project}:/w --entrypoint sh "
            f"ghcr.io/{self.owner}/moolakata:{self.version} -c 'rm -rf /w/data /w/backups' ; "
            f"rm -rf {project}",
            "the earlier install not removed",
        )
        return ""


# --- TrueNAS, DEPLOY.md §4, §6 and §8.2 -------------------------------------------------------


def truenas_yaml(text: str, host: Host, app: str) -> str:
    """The release's compose.truenas.yaml, which DEPLOY.md §4.2 shows to paste, as its reader
    fills it in: the NAS's address as the certificate's name, the pool's name; for an app
    beside the upgraded one, its own datasets, port and networks (two apps' ranges may not
    overlap)."""
    out = text
    out = out.replace('names = ["192.168.1.20"]', f'names = ["{host.address}"]')
    out = out.replace("/mnt/tank/", f"/mnt/{host.pool}/")
    if app != "moolakata":
        out = out.replace(f"/mnt/{host.pool}/moolakata/", f"/mnt/{host.pool}/{app}/")
        out = out.replace("172.30.37.", "172.30.57.").replace("172.30.38.", "172.30.58.")
    return out.replace('"37373:37373"', f'"{host.port}:37373"')


def connector_yaml(text: str, host: Host, app: str) -> str:
    """The release's compose.connector-truenas.yaml (DEPLOY.md §8.2), filled in the same way,
    its dataset beside the server's."""
    out = text
    out = out.replace(
        'MOOLAKATA_CONNECTOR_NAMES: "192.168.1.20"', f'MOOLAKATA_CONNECTOR_NAMES: "{host.address}"'
    )
    out = out.replace("/mnt/tank/moolakata/", f"/mnt/{host.pool}/{app}/")
    return out.replace('"37374:37374"', f'"{host.connector_port}:37374"')


def datasets(compose: str) -> list[str]:
    from ..truenas_lab.apps import datasets as found

    return found(compose)


class TrueNas(Target):
    def __init__(
        self,
        host: Host,
        listed,
        version: str,
        report: Report,
        manifest: dict,
        files: dict[str, str],
    ):
        self.host, self.listed, self.version, self.report = host, listed, version, report
        self.manifest, self.files, self.nas = manifest, files, None
        self.digests = digests_of(manifest)

    def reach(self) -> bool:
        from ..truenas_lab.nas import Nas

        h = self.host
        password = os.environ.get(h.password_env, "") if h.password_env else ""
        if h.lab:
            from ..truenas_lab import ADMIN_PASSWORD

            password = ADMIN_PASSWORD
        if not password and sys.stdin.isatty():
            password = getpass.getpass(f"{h.name}: {h.user}'s password (not shown): ")
        if not password:
            self.report.fail(f"{h.name}: no password for {h.user}", f"set {h.password_env}")
            return False
        try:
            self.nas = Nas(timeout=60, base=h.api, user=h.user, password=password)
            info = self.nas.call("system.info")
        except Exception as e:
            fix = (
                "web/dev.sh truenas-lab up"
                if h.lab
                else f"{h.api} must answer, and {h.user} sign in"
            )
            self.report.fail(f"{h.name}: TrueNAS's API not reached at {h.api}", f"{fix}: {e}")
            return False
        self.report.ok(f"{h.name}: TrueNAS {info.get('version')} at {h.api}")
        if not self.nas.call("pool.query", [["name", "=", h.pool]]):
            self.report.todo(f"{h.name}: DEPLOY.md §4.1, the pool {h.pool} and Apps on it")
            return False
        return True

    def _app(self, name: str) -> dict | None:
        found = self.nas.call("app.query", [["name", "=", name]])
        return found[0] if found else None

    def _wait_running(self, name: str) -> str:
        until(
            f"the app {name} Running",
            lambda: (self._app(name) or {}).get("state") == "RUNNING",
            900,
            5,
        )
        return ""

    def _published(self, app: str, services: dict[str, str]) -> str:
        """Each container's image by its digest: on the lab's NAS alone, whose root commands
        are the lab's own."""
        wrong = []
        for service, image in services.items():
            code, out = self.nas.root(
                f"docker inspect --format '{{{{index .RepoDigests 0}}}}' "
                f"$(docker inspect --format '{{{{.Image}}}}' ix-{app}-{service}-1)"
            )
            got = out.strip().rsplit("@", 1)[-1]
            if code or got != self.digests.get(image):
                wrong.append(f"{service} runs {got[:19] or 'no digest'}")
        if wrong:
            raise StepFailed("not the published images", "; ".join(wrong))
        return f"{', '.join(services)} run the published images"

    def upgrade(self) -> bool:
        h = self.host
        app = self._app(h.upgrade)
        if not app:
            self.report.fail(
                f"{h.name}: no app {h.upgrade} to upgrade",
                "upgrade must name the app of DEPLOY.md §4.2",
            )
            return False
        conf = self.nas.call("app.config", h.upgrade)
        text = yaml.safe_dump(conf, sort_keys=True)
        before = named_versions(text, self.listed.names, self.listed.owner)
        moved = move_tags(text, self.listed.names, self.listed.owner, self.version)
        ok = self.step(
            f"§6 step 1: {h.upgrade}'s YAML moved from {', '.join(sorted(before))} to "
            f"{self.version}, saved",
            lambda: self.nas.job("app.update", h.upgrade, {"custom_compose_config_string": moved}),
        )
        ok = ok and self.step("the app Running again", self._wait_running, h.upgrade)
        if not ok:
            return False
        port = _port(conf) or h.port
        base = f"https://{h.address}:{port}"
        phrase = secret("the upgraded server's recovery phrase", h.phrase, self.report, h)
        if not phrase:
            self.report.todo(f"{h.name}: §6 step 2, unlock {base} with its phrase (DEPLOY.md §5)")
            return False
        client = http()
        ok = self.step("§6 step 2: unlocked with its phrase", self._unlock, client, base, phrase)
        ok = ok and self.step(f"its version is {self.version}", self._says, client, base)
        if ok and not h.lab:
            self.report.todo(
                f"{h.name}: Settings › Courier shows Courier unlocked at {self.version} "
                "(deploy has no sign-in for an upgraded server)"
            )
        return bool(ok)

    def fresh(self, ran: Ran) -> bool:
        h, app = self.host, self.host.fresh
        if h.lab:
            self._lab_clean(app)
        elif self._app(app):
            self.report.fail(
                f"{h.name}: the app {app} is there already",
                "fresh must name an app deploy makes: delete it, or name another",
            )
            return False
        compose = truenas_yaml(self.files["compose.truenas.yaml"], h, app)
        if h.lab:
            # The lab's NAS keeps images the lab built under the release's names: gone, so the
            # install pulls the published ones.
            refs = " ".join(
                f"ghcr.io/{self.listed.owner}/{n}:{self.version}" for n in self.listed.names
            )
            self.nas.root(f"docker rmi {refs} >/dev/null 2>&1; true")
        ok = self.step(
            f"§4.1: the datasets {', '.join(datasets(compose))}", self._datasets, compose
        )
        ok = ok and self.step(
            f"§4.2: {app} installed from DEPLOY.md's YAML (Install via YAML)",
            lambda: self.nas.job(
                "app.create",
                {"app_name": app, "custom_app": True, "custom_compose_config_string": compose},
            ),
        )
        ok = ok and self.step("the app Running", self._wait_running, app)
        if not ok:
            return False
        client = http()
        try:
            phrase, password = welcome(client, h.base)
        except StepFailed as e:
            self.report.fail(f"{h.name}: §5, the welcome: {e.what}", e.fix)
            return False
        kept = keep(h, self.version, "server.txt", f"{h.base}\nadmin\n{password}\n{phrase}")
        self.report.ok(f"{h.name}: §5, the welcome made the key and the admin (kept in {kept})")
        ok = self.step(f"its version is {self.version}", self._says, client, h.base)
        ok = ok and self.step("signed in", sign_in, client, h.base, password)
        ok = ok and self.step(
            f"§9.2: Courier paired beside it by itself, at {self.version}",
            lambda: courier_paired(client, h.base, self.version),
        )
        if ok and h.lab:
            ok = self.step(
                "the published images",
                self._published,
                app,
                {"moolakata": "moolakata", "courier": "moolakata-courier"},
            )
        if not ok:
            return False
        capp = f"{app}-connector"
        cyaml = connector_yaml(self.files["compose.connector-truenas.yaml"], h, app)
        ok = self.step(
            f"§8.2: {capp} installed from DEPLOY.md's YAML",
            lambda: (
                (
                    self._datasets(cyaml),
                    self.nas.job(
                        "app.create",
                        {
                            "app_name": capp,
                            "custom_app": True,
                            "custom_compose_config_string": cyaml,
                        },
                    ),
                )
            ),
        )
        ok = ok and self.step("the connector's app Running", self._wait_running, capp)
        try:
            words = connector_welcome(client, h.connector_base) if ok else ""
        except StepFailed as e:
            self.report.fail(f"{h.name}: §8.2 step 3: {e.what}", e.fix)
            return False
        if not ok:
            return False
        keep(h, self.version, "connector.txt", f"{h.connector_base}\n{words}")
        self.report.ok(f"{h.name}: §8.2 step 3: its page made the vault")
        ok = self.step(f"the connector's page shows {self.version}", self._page_says, client)
        ran.fresh = bool(ok)
        if ok:
            self._photograph(ran, password)
        return bool(ok)

    def _datasets(self, compose: str) -> str:
        for ds in datasets(compose):
            if not self.nas.call("pool.dataset.query", [["id", "=", ds]]):
                self.nas.call("pool.dataset.create", {"name": ds, "share_type": "GENERIC"})
        return ""

    def _lab_clean(self, app: str) -> None:
        for name in (app, f"{app}-connector"):
            if self._app(name):
                self.nas.job(
                    "app.delete", name, {"remove_images": False, "remove_ix_volumes": True}
                )
        self.nas.root(
            f"d=/mnt/{self.host.pool}/{app}; [ -d $d ] && find $d -mindepth 2 -delete; true"
        )
        self.report.ok(f"{self.host.name}: the lab's earlier {app} apps removed")


def _port(conf: dict) -> int:
    for p in conf.get("services", {}).get("moolakata", {}).get("ports") or []:
        text = str(p.get("published") if isinstance(p, dict) else p.split(":", 1)[0])
        if text.isdigit():
            return int(text)
    return 0


# --- the run ----------------------------------------------------------------------------------


def digests_of(manifest: dict) -> dict[str, str]:
    return {name: i["digest"] for name, i in manifest["images"].items()}


def _download(url: str, to: Path) -> None:
    """A file of the published release, as anyone downloads it (DEPLOY.md §3.3's curl)."""
    import urllib.request

    to.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as r:  # noqa: S310 - the release's own https
        to.write_bytes(r.read())


def _verified(path: Path, version: str) -> tuple[bool, str]:
    """`gh attestation verify` of a release's file, as check verifies the images: built by this
    repository's release.yml from the version's tag, on GitHub's own runners."""
    done = cmd(
        "gh", "attestation", "verify", str(path), "--bundle", f"{path}.sigstore.json", "-R", REPO,
        "--signer-workflow", f"{REPO}/.github/workflows/release.yml",
        "--source-ref", f"refs/tags/v{version}", "--deny-self-hosted-runners",
    )  # fmt: skip
    return done.returncode == 0, (done.stderr or done.stdout).strip()[-400:]


# What a TrueNAS install reads from the release, beside what a Docker host fetches itself.
TRUENAS_FILES = ("compose.truenas.yaml", "compose.connector-truenas.yaml")


def release_manifest(version: str, report: Report, download=None, verified=None,
                     at: Path | None = None) -> tuple[dict | None, dict[str, str]]:  # fmt: skip
    """§10's start, before any host: release.json downloaded from the published release and
    its attestation checked, its version the one given, and each file deploy reads itself held
    to it by its SHA-256. The manifest and those files' texts, or None once a line failed."""
    download, verified = download or _download, verified or _verified
    d = at or OUT / version / "release"
    base = f"https://github.com/{REPO}/releases/download/v{version}/"
    try:
        for name in (manifest.NAME, f"{manifest.NAME}.sigstore.json"):
            download(base + name, d / name)
    except Exception as e:
        report.fail(f"release.json downloaded from {base}", f"is v{version} published (§8)? {e}")
        return None, {}
    ok, said = verified(d / manifest.NAME, version)
    if not ok:
        report.fail("release.json: the strict attestation check", f"do not deploy it (§11): {said}")
        return None, {}
    try:
        m = manifest.parse((d / manifest.NAME).read_text())
        manifest.check(m, version)
    except manifest.Invalid as e:
        report.fail(str(e), "deploy the version the release names, or fix the release (§11)")
        return None, {}
    report.ok(f"release.json: written by release.yml from v{version} on GitHub's runners")
    for name, digest in digests_of(m).items():
        report.ok(f"{name}: {digest[:19]}…, as release.json says")
    texts, good = {}, True
    for name in TRUENAS_FILES:
        try:
            download(base + name, d / name)
            manifest.check_file(m, name, d / name)
        except manifest.Invalid as e:
            report.fail(f"{name} is not release.json's", f"{e}: do not install it (§11)")
            good = False
            continue
        except Exception as e:
            report.fail(f"{name} downloaded from {base}", str(e))
            good = False
            continue
        texts[name] = (d / name).read_text()
        report.ok(f"{name}: release.json's, by its SHA-256")
    return (m if good else None), texts


def _remote() -> str:
    """The remote that points at MojoKata/MoolaKata, as release.sh finds it."""
    names = git("remote", "-v").stdout
    for line in names.splitlines():
        name, url, *_ = line.split()
        if url.removesuffix(".git").endswith((f"/{REPO}", f":{REPO}")):
            return name
    return "origin"


def run_with(text: str, version: str, ran: list[Ran]) -> str:
    """DEPLOY.md with its second paragraph's first sentence naming this release and the hosts it
    was run on; the rest of the paragraph (its screenshots' sentence) is kept."""
    hosts = [r.host for r in ran if r.upgraded or r.fresh]
    on = ", and on ".join(h.on for h in hosts)
    docker = [h for h in hosts if h.kind == "docker"]
    where = "the Docker host" if len(docker) == 1 else "each Docker host"
    sentence = f"The steps were run on {on}, each pulling the published {version} images (§2)"
    sentence += f" and, on {where}, the compose file from the release's tag." if docker else "."
    m = re.search(r"^The steps were run on .*?(?=\n\n)", text, re.M | re.S)
    if not m:
        raise StepFailed("DEPLOY.md has no paragraph saying what its steps were run on")
    first = re.match(r".*?(?:release's tag\.|\(§2\)\.)", m[0], re.S)
    rest = m[0][first.end() :] if first else ""
    return text[: m.start()] + _wrap(sentence + rest) + text[m.end() :]


def _wrap(paragraph: str) -> str:
    """A paragraph wrapped at 95 columns, as DEPLOY.md's are."""
    words, lines, line = paragraph.split(), [], ""
    for w in words:
        if line and len(line) + 1 + len(w) > 95:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    lines.append(line)
    return "\n".join(lines)


def _ranges(ids: list[int]) -> str:
    """T1, T2, T3, T5 as `T1–T3, T5`."""
    out, i = [], 0
    while i < len(ids):
        j = i
        while j + 1 < len(ids) and ids[j + 1] == ids[j] + 1:
            j += 1
        out.append(f"T{ids[i]}" if i == j else f"T{ids[i]}–T{ids[j]}")
        i = j + 1
    return ", ".join(out)


def tried_by_hand(ran: list[Ran], who: str, plan: str) -> list[str]:
    """The notes' lines for the test plan's items the run counts as (RELEASE.md §4)."""
    ids = sorted({int(m) for m in re.findall(r"^\| T(\d+) \|", plan, re.M)})
    done: dict[int, list[str]] = {}
    others = []
    for r in ran:
        if not (r.upgraded or r.fresh):
            continue
        how = " and ".join(
            x for x, y in (("upgraded", r.upgraded), ("installed new", r.fresh)) if y
        )
        words = f"{r.host.on}, {how}"
        if r.host.test:
            done.setdefault(int(r.host.test[1:]), []).append(words)
        else:
            others.append(words)
    run = "; ".join(f"T{n} on {', '.join(w)}" for n, w in sorted(done.items()))
    lines = []
    if run:
        lines.append(f"Run: {run} (by {who}, web/release.sh deploy).")
    if others:
        lines.append(
            f"Also run: DEPLOY.md on {'; '.join(others)} (by {who}, web/release.sh deploy)."
        )
    rest = [n for n in ids if n not in done]
    if rest:
        lines.append(f"Not run: {_ranges(rest)}.")
    return lines


def record(version: str, ran: list[Ran], report: Report, ask: bool) -> None:
    """§10 step 2: DEPLOY.md's paragraph and the two screenshots on a branch of MojoKata's main,
    committed, pushed and its pull request opened, each outward step asked first."""
    shot = next((r.shots for r in ran if len(r.shots) == len(SHOTS)), {})
    remote = _remote()
    branch = f"deployed-{version}"
    work = OUT / version / "record"

    def g(*args: str, at: Path = paths.ROOT) -> subprocess.CompletedProcess:
        return git(*args, at=at)

    done = g("fetch", "-q", remote, "main")
    if done.returncode:
        report.fail(f"MojoKata's main not fetched from {remote}", done.stderr.strip())
        return
    if work.exists():
        g("worktree", "remove", "--force", str(work))
    done = g("worktree", "add", "-q", "-B", branch, str(work), f"{remote}/main")
    if done.returncode:
        report.fail(f"the branch {branch} not made", done.stderr.strip())
        return
    path = work / DEPLOY
    try:
        path.write_text(run_with(path.read_text(), version, ran))
    except StepFailed as e:
        report.fail(e.what, e.fix)
        return
    for name, source in shot.items():
        (work / "docs" / "release" / name).write_bytes(source.read_bytes())
    g("add", DEPLOY, *[f"docs/release/{n}" for n in shot], at=work)
    title = f"{version} is published: DEPLOY.md run with the release itself"
    done = g("commit", "-q", "-m", title, at=work)
    if done.returncode:
        report.fail(f"the record not committed on {branch}", done.stderr.strip()[-400:])
        return
    both = " and the two screenshots" if shot else ""
    report.ok(f"DEPLOY.md's paragraph{both} committed on {branch} ({work})")
    if not shot:
        report.todo(f"docs/release/{SHOTS[0]} and {SHOTS[1]}: no new install was photographed")
    fork = _fork_remote(remote)
    if not (ask and _confirm(f"Push {branch} to {fork} and open its pull request on {REPO}?")):
        report.todo(
            f"push {branch} and open its pull request: git -C {work} push {fork} {branch}, "
            f"then gh pr create -R {REPO} --base main --head {branch}"
        )
        return
    done = g("push", "-q", "-u", fork, f"{branch}:{branch}", at=work)
    if done.returncode:
        report.fail(f"{branch} not pushed to {fork}", done.stderr.strip()[-400:])
        return
    owner = _owner_of(fork)
    body = (
        f"RELEASE.md §10: DEPLOY.md's steps run with the published {version} images by "
        "`web/release.sh deploy`."
    )
    pr = cmd(
        "gh",
        "pr",
        "create",
        "-R",
        REPO,
        "--base",
        "main",
        "--head",
        f"{owner}:{branch}",
        "--title",
        title,
        "--body",
        body,
    )
    if pr.returncode:
        report.fail("the record's pull request not opened", pr.stderr.strip()[-400:])
    else:
        report.ok(f"the record's pull request: {pr.stdout.strip()}")


def _fork_remote(upstream: str) -> str:
    names = git("remote").stdout.split()
    others = [n for n in names if n != upstream]
    return "origin" if "origin" in others else (others[0] if others else upstream)


def _owner_of(remote: str) -> str:
    url = git("remote", "get-url", remote).stdout.strip()
    m = re.search(r"[:/]([^/:]+)/[^/]+?(?:\.git)?$", url)
    return m[1] if m else REPO.split("/")[0]


def _confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def deploy(version: str, hosts: list[Host], report: Report, record_it: bool = True) -> list[Ran]:
    listed = image_list.load()
    m, files = release_manifest(version, report)
    if m is None:
        return []
    missing = [n for n in listed.names if n not in m["images"]]
    if missing:
        report.fail(
            f"release.json names no {', '.join(missing)}", "the release lacks a listed image"
        )
        return []
    ran = []
    for host in hosts:
        r = Ran(host)
        target = (
            Docker(host, listed, version, report, m)
            if host.kind == "docker"
            else TrueNas(host, listed, version, report, m, files)
        )
        if not target.reach():
            ran.append(r)
            continue
        if host.upgrade:
            r.upgraded = target.upgrade()
        if host.fresh:
            target.fresh(r)
        ran.append(r)
    who = git("config", "user.name").stdout.strip() or "the maintainer"
    if not any(r.upgraded or r.fresh for r in ran):
        report.fail("DEPLOY.md was run on no host", "the lines above say why")
        return ran
    if record_it:
        record(version, ran, report, ask=sys.stdin.isatty())
    report.note(
        "The notes' Tried by hand (RELEASE.md §4), for docs/release/notes-" + version + ".md:"
    )
    for line in tried_by_hand(ran, who, TEST_PLAN.read_text()):
        report.note(line)
    return ran
