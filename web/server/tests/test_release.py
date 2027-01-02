"""The release's workflow and scripts (S17.8.2, S17.10.2, docs/RELEASE.md), run against fake
`docker` and `gh` on PATH and a throwaway repository: nothing here reaches GitHub or a registry
(R3.5). The fake registry keeps each tag's digest, so a test reads what a step moved."""

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from moolakata import paths
from moolakata.dev.release import images as image_list
from moolakata.dev.release import manifest
from moolakata.dev.waits import eventually

WORKFLOW = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "release.yml").read_text())
GHCR = "ghcr.io/mojokata"
HUB = "docker.io/mojokata"
# The images a release publishes, from their one list (web/install/images.json).
LISTED = image_list.load()
IMAGES = tuple(LISTED.names)
GUARD = paths.WEB / "tag-guard.sh"

# A registry and a Docker CLI in one: each tag's digest in a JSON file, every call logged with
# the Docker config it ran under. A pushed image's digest is new for each build (FAKE_BUILD),
# as a real rebuild's is; a joined index's is the hash of the index `--dry-run` prints.
FAKE_DOCKER = r"""
import hashlib, json, os, sys

path = os.environ["FAKE_DOCKER"]
state = json.loads(open(path).read())
refs = state["refs"]
args = sys.argv[1:]
config = os.environ.get("DOCKER_CONFIG", "")
plugins = os.path.isdir(os.path.join(config, "cli-plugins")) if config else None
state["log"].append({"args": args, "config": config, "plugins": plugins})
code = 0

def sha(text):
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()

if args[0] == "login":
    if "--password-stdin" in args:
        sys.stdin.read()
elif args[0] == "push":
    ref = args[-1]
    refs[ref] = sha(ref + os.environ.get("FAKE_BUILD", "1"))
elif args[0] in ("tag", "pull"):
    code = 0 if args[0] == "tag" or args[-1] in refs else 1
elif args[:3] == ["buildx", "imagetools", "inspect"]:
    ref, form = args[3], args[args.index("--format") + 1] if "--format" in args else ""
    if ref in state.get("fail", {}):
        print(state["fail"][ref], file=sys.stderr)
        code = 1
    elif ref not in refs:
        print(f"ERROR: {ref}: not found", file=sys.stderr)
        code = 1
    elif "json .Manifest" in form:
        print(json.dumps({"digest": refs[ref]}))
    elif ".Platform" in form:
        print("linux/amd64 linux/arm64 ", end="")
    else:
        print(refs[ref])
elif args[:3] == ["buildx", "imagetools", "create"]:
    rest = [a for a in args[3:] if a != "--dry-run"]
    to = rest[rest.index("-t") + 1]
    sources = [a for i, a in enumerate(rest) if a != "-t" and rest[i - 1] != "-t"]
    if any(s not in refs for s in sources):
        print("ERROR: not found", file=sys.stderr)
        code = 1
    elif len(sources) == 1:
        refs[to] = refs[sources[0]]
    else:
        index = json.dumps({"manifests": [refs[s] for s in sources]}, indent=2)
        if "--dry-run" in args:
            print(index)
        else:
            refs[to] = sha(index)
else:
    print("fake docker: " + " ".join(args), file=sys.stderr)
    code = 99
open(path, "w").write(json.dumps(state))
sys.exit(code)
"""

# `gh` answering from rules: the first whose words all appear in the call. A rule's JSON goes
# through the real jq with the call's --jq, as gh's own does; a call no rule answers fails.
FAKE_GH = r"""
import json, os, subprocess, sys

path = os.environ["FAKE_GH"]
state = json.loads(open(path).read())
args = sys.argv[1:]
state["log"].append(args)
open(path, "w").write(json.dumps(state))
line = " ".join(args)
for rule in state["rules"]:
    if all(word in line for word in rule["when"]):
        if "files" in rule and "-D" in args:
            want = [args[i + 1] for i, a in enumerate(args) if a == "-p"]
            folder = args[args.index("-D") + 1]
            os.makedirs(folder, exist_ok=True)
            for name, text in rule["files"].items():
                if not want or name in want:
                    open(os.path.join(folder, name), "w").write(text)
        if "json" in rule:
            data = json.dumps(rule["json"])
            if "--jq" in args:
                data = subprocess.run(["jq", "-r", args[args.index("--jq") + 1]], input=data,
                                      capture_output=True, text=True, check=True).stdout
            print(data, end="" if data.endswith("\n") else "\n")
        sys.exit(rule.get("exit", 0))
print("fake gh: no rule for " + line, file=sys.stderr)
sys.exit(99)
"""

# `curl` asking Docker Hub's API whether a repository exists, as the copy does: 404 for one the
# fake registry's state names missing, 200 for the rest; every call logged.
FAKE_CURL = r"""
import json, os, sys

path = os.environ["FAKE_DOCKER"]
state = json.loads(open(path).read())
url = sys.argv[-1]
state.setdefault("curl", []).append(url)
open(path, "w").write(json.dumps(state))
prefix = "https://hub.docker.com/v2/repositories/"
if not url.startswith(prefix):
    print("fake curl: " + url, file=sys.stderr)
    sys.exit(99)
print("404" if url[len(prefix):].strip("/") in state.get("missing", []) else "200", end="")
"""

# `gpg` that never runs: release.sh only needs it on PATH, and a real one would start
# keyboxd and gpg-agent in the test's home, which outlive the test. A call is logged, and
# refused.
FAKE_GPG = r"""
import os, sys
open(os.environ["FAKE_GPG"], "a").write(" ".join(sys.argv[1:]) + "\n")
print("fake gpg: the release tests never sign", file=sys.stderr)
sys.exit(2)
"""
# `uv run ... python -m moolakata.dev.release ...`, the script's parts written in Python, which a
# throwaway clone has not got: each call logged, answered with one line and the exit status its
# state gives (a part's status is its number of problems).
FAKE_UV = r"""
import json, os, sys
path = os.environ["FAKE_UV"]
state = json.loads(open(path).read()) if os.path.exists(path) else {"log": [], "exit": 0}
args = sys.argv[1:]
state["log"].append(args)
open(path, "w").write(json.dumps(state))
part = args[args.index("moolakata.dev.release") + 1:] if "moolakata.dev.release" in args else args
print("ok    the fake part " + " ".join(part))
sys.exit(state.get("exit", 0))
"""
# What gpg starts and leaves running in its home.
GPG_DAEMONS = {"keyboxd", "gpg-agent", "dirmngr", "scdaemon"}


def gpg_daemons(under: Path) -> dict[int, str]:
    """The gpg daemons running with an argument under `under`, by PID."""
    found = {}
    for proc in Path("/proc").iterdir():
        try:
            argv = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        if any(Path(a).name in GPG_DAEMONS for a in argv) and any(str(under) in a for a in argv):
            found[int(proc.name)] = " ".join(argv).strip()
    return found


def stop_gpg(under: Path, homes: list[Path]) -> dict[int, str]:
    """Stop every gpg daemon under `under`, by gpgconf for each home and then by PID; what
    was running."""
    running = gpg_daemons(under)
    gpgconf = shutil.which("gpgconf")
    for home in homes:
        if running and gpgconf and home.is_dir():
            subprocess.run(
                [gpgconf, "--homedir", str(home), "--kill", "all"], capture_output=True, timeout=30
            )
    for pid in gpg_daemons(under):
        with contextlib.suppress(ProcessLookupError):  # it ended meanwhile
            os.kill(pid, 15)
    return running


class Fakes:
    """The fake tools' bin directory, their state, and an environment that puts them first."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.docker_state = tmp / "docker.json"
        self.gh_state = tmp / "gh.json"
        self.docker_state.write_text(json.dumps({"refs": {}, "log": []}))
        self.gh_state.write_text(json.dumps({"rules": [], "log": []}))
        self.gpg_log = tmp / "gpg.log"
        self.uv_state = tmp / "uv.json"
        fakes = (("docker", FAKE_DOCKER), ("gh", FAKE_GH), ("gpg", FAKE_GPG), ("curl", FAKE_CURL),
                 ("uv", FAKE_UV))  # fmt: skip
        for name, source in fakes:
            tool = self.bin / name
            tool.write_text(f"#!{sys.executable}\n{source}")
            tool.chmod(0o755)
        home = tmp / "home"
        home.mkdir()
        self.gpg_homes = [tmp / "gnupg", home / ".gnupg"]
        (tmp / "gitconfig").write_text("[init]\n\tdefaultBranch = main\n")
        self.env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "HOME": str(home),
            "LANG": "C.UTF-8",
            "FAKE_DOCKER": str(self.docker_state),
            "FAKE_GH": str(self.gh_state),
            "FAKE_GPG": str(self.gpg_log),
            "FAKE_UV": str(self.uv_state),
            # Any gpg that does run keeps its keys and daemons in the test's own tree.
            "GNUPGHOME": str(self.gpg_homes[0]),
            # A throwaway repository's own identity, apart from anyone's git config.
            "GIT_CONFIG_GLOBAL": str(tmp / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.invalid",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.invalid",
        }

    @property
    def refs(self) -> dict[str, str]:
        return json.loads(self.docker_state.read_text())["refs"]

    @refs.setter
    def refs(self, refs: dict[str, str]):
        state = json.loads(self.docker_state.read_text())
        state["refs"] = refs
        self.docker_state.write_text(json.dumps(state))

    def fail(self, ref: str, error: str):
        """The registry answers this error for ref's inspect."""
        state = json.loads(self.docker_state.read_text())
        state.setdefault("fail", {})[ref] = error
        self.docker_state.write_text(json.dumps(state))

    def docker_calls(self) -> list[dict]:
        return json.loads(self.docker_state.read_text())["log"]

    def missing_on_hub(self, *repositories: str):
        """Docker Hub's API answers 404 for these `owner/name` repositories."""
        state = json.loads(self.docker_state.read_text())
        state["missing"] = list(repositories)
        self.docker_state.write_text(json.dumps(state))

    def hub_asked(self) -> list[str]:
        return json.loads(self.docker_state.read_text()).get("curl", [])

    def gh(self, *rules: dict):
        state = json.loads(self.gh_state.read_text())
        state["rules"] = list(rules)
        self.gh_state.write_text(json.dumps(state))

    def gh_calls(self) -> list[list[str]]:
        return json.loads(self.gh_state.read_text())["log"]

    def parts(self) -> list[list[str]]:
        """The Python parts release.sh ran, each by its arguments after the module."""
        if not self.uv_state.exists():
            return []
        calls = json.loads(self.uv_state.read_text())["log"]
        return [c[c.index("moolakata.dev.release") + 1 :] for c in calls]

    def parts_answer(self, problems: int):
        self.uv_state.write_text(json.dumps({"log": [], "exit": problems}))

    def run(self, args, cwd: Path, stdin: str = "", **env) -> subprocess.CompletedProcess:
        return subprocess.run(
            args, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=60,
            env={**self.env, **env},
        )  # fmt: skip


@pytest.fixture
def fakes(tmp_path):
    """The fakes, and afterwards no gpg daemon left in the test's tree: one that ran fails the
    test, once it is stopped."""
    fake = Fakes(tmp_path)
    yield fake
    left = stop_gpg(tmp_path, fake.gpg_homes)
    eventually(lambda: gpg_daemons(tmp_path) == {}, what="the test's gpg daemons stopped")
    assert left == {}, f"gpg started daemons in the test's home: {left}"


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


# --- release.yml's steps, run as a runner runs them (bash -e, pipefail) -----------------------


def _step(job: str, name: str) -> str:
    (step,) = [s for s in WORKFLOW["jobs"][job]["steps"] if s.get("name", "").startswith(name)]
    return step["run"].replace("${{ matrix.arch }}", "amd64")


def _run_step(fakes: Fakes, job: str, name: str, build: str = "1") -> subprocess.CompletedProcess:
    checkout = fakes.tmp / "checkout"
    (checkout / "web").mkdir(parents=True, exist_ok=True)
    (checkout / "web" / "VERSION").write_text("0.2.0\n")
    shutil.copy(GUARD, checkout / "web")
    (checkout / "web" / "install").mkdir(exist_ok=True)
    shutil.copy(image_list.FILE, checkout / "web" / "install")
    return fakes.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", _step(job, name)],
        cwd=checkout, FAKE_BUILD=build, GITHUB_REF_NAME="v0.2.0",
        GITHUB_REPOSITORY_OWNER="MojoKata", GITHUB_ACTOR="releaser",
        GITHUB_OUTPUT=str(fakes.tmp / "output"), TOKEN="t", HUB_USER="mojokata", HUB_TOKEN="h",
        GITHUB_ACTIONS="true", RUNNER_TEMP=str(fakes.tmp),
    )  # fmt: skip


def _push(fakes, build="1"):
    return _run_step(fakes, "build", "push the smoke-tested images", build)


def _join(fakes):
    return _run_step(fakes, "publish", "join the architectures")


def _copy(fakes):
    return _run_step(fakes, "docker-hub", "copy the images")


def _per_arch(build: str) -> dict[str, str]:
    return {
        f"{GHCR}/{image}:0.2.0-{arch}": _sha(f"{GHCR}/{image}:0.2.0-{arch}{build}")
        for image in IMAGES
        for arch in ("amd64", "arm64")
    }


def test_a_build_pushes_its_architecture_until_the_version_is_joined(fakes):
    """S17.8.2: a failed build's rerun replaces its per-architecture tags; once the version's
    tag exists, a rerun refuses before it pushes anything, so no tag moves (RELEASE §11)."""
    assert _push(fakes, build="1").returncode == 0
    first = fakes.refs
    assert set(first) == {f"{GHCR}/{image}:0.2.0-amd64" for image in IMAGES}
    assert _push(fakes, build="2").returncode == 0, "before the join, a rerun may replace them"
    assert fakes.refs != first
    fakes.refs = {**fakes.refs, f"{GHCR}/moolakata-connector:0.2.0": _sha("joined")}
    before, calls = fakes.refs, len(fakes.docker_calls())
    done = _push(fakes, build="3")
    assert done.returncode == 1
    assert (
        f"::error::{GHCR}/moolakata-connector:0.2.0 is already {_sha('joined')}: a version's tag "
        "never moves"
    ) in done.stdout
    assert fakes.refs == before
    assert [c["args"][0] for c in fakes.docker_calls()[calls:]] == ["login", "buildx", "buildx"]


def test_the_join_writes_the_version_once_and_a_rerun_only_writes_it_again(fakes):
    """The joining job's rerun after a failed attestation joins the same digests and passes;
    per-architecture images that moved since are refused, the version's tag kept."""
    fakes.refs = _per_arch("1")
    assert _join(fakes).returncode == 0
    joined = {image: fakes.refs[f"{GHCR}/{image}:0.2.0"] for image in IMAGES}
    output = (fakes.tmp / "output").read_text()
    assert f"moolakata={joined['moolakata']}" in output
    assert f"moolakata_connector={joined['moolakata-connector']}" in output
    assert f"moolakata_courier={joined['moolakata-courier']}" in output
    again = _join(fakes)
    assert again.returncode == 0, again.stdout + again.stderr
    assert {image: fakes.refs[f"{GHCR}/{image}:0.2.0"] for image in IMAGES} == joined
    fakes.refs = {**fakes.refs, **_per_arch("2")}
    moved = _join(fakes)
    assert moved.returncode == 1
    assert f"{GHCR}/moolakata:0.2.0 is already {joined['moolakata']}" in moved.stdout
    assert {image: fakes.refs[f"{GHCR}/{image}:0.2.0"] for image in IMAGES} == joined


def test_the_docker_hub_copy_never_replaces_another_digest(fakes):
    """The copy is made, made again the same, and refused over a tag with another digest."""
    fakes.refs = {f"{GHCR}/{image}:0.2.0": _sha(image) for image in IMAGES}
    assert _copy(fakes).returncode == 0
    assert all(fakes.refs[f"{HUB}/{image}:0.2.0"] == _sha(image) for image in IMAGES)
    assert _copy(fakes).returncode == 0
    fakes.refs = {**fakes.refs, f"{HUB}/moolakata-connector:0.2.0": _sha("another")}
    refused = _copy(fakes)
    assert refused.returncode == 1
    assert f"{HUB}/moolakata-connector:0.2.0 is already {_sha('another')}" in refused.stdout
    assert fakes.refs[f"{HUB}/moolakata-connector:0.2.0"] == _sha("another")


def test_a_repository_not_on_docker_hub_is_skipped_with_a_warning(fakes):
    """A repository the owner has not made yet on Docker Hub (GENESIS.md §5) is left out, with
    a warning, and the others are copied; the copy never makes one."""
    fakes.refs = {f"{GHCR}/{image}:0.2.0": _sha(image) for image in IMAGES}
    fakes.missing_on_hub("mojokata/moolakata-courier")
    done = _copy(fakes)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        "::warning::docker.io/mojokata/moolakata-courier is not on Docker Hub "
        "(docs/GENESIS.md §5): not copied"
    ) in done.stdout
    assert f"{HUB}/moolakata-courier:0.2.0" not in fakes.refs
    assert all(fakes.refs[f"{HUB}/{i}:0.2.0"] == _sha(i) for i in IMAGES if "courier" not in i)
    assert fakes.hub_asked() == [
        f"https://hub.docker.com/v2/repositories/mojokata/{image}/" for image in IMAGES
    ]
    touched = [c for c in fakes.docker_calls() if "moolakata-courier" in " ".join(c["args"])]
    assert touched == [], "nothing read or written for the repository left out"


def test_each_joined_image_is_attested_by_its_digest():
    """S17.8.2: every image the join writes has an attestation step of its own, naming it and
    the digest the join gave it."""
    steps = WORKFLOW["jobs"]["publish"]["steps"]
    subjects = {
        s["with"]["subject-name"]: s["with"]["subject-digest"]
        for s in steps
        if "attest-build-provenance" in s.get("uses", "") and "subject-name" in s["with"]
    }
    assert subjects == {
        f"${{{{ steps.join.outputs.registry }}}}/{image}": (
            f"${{{{ steps.join.outputs.{image.replace('-', '_')} }}}}"
        )
        for image in IMAGES
    }
    for job, name in (("build", "push the smoke-tested images"), ("publish", "join the"),
                      ("docker-hub", "copy the images")):  # fmt: skip
        assert LIST_READ in _step(job, name) and 'for image in "${images[@]}"; do' in _step(
            job, name
        ), job


def test_an_unset_docker_hub_copies_nothing(fakes):
    step = _step("docker-hub", "copy the images")
    done = fakes.run(
        ["bash", "-eo", "pipefail", "-c", step], cwd=fakes.tmp, HUB_USER="", HUB_TOKEN=""
    )
    assert done.returncode == 0 and "Docker Hub is not set up" in done.stdout
    assert fakes.docker_calls() == []


LIST_READ = "mapfile -t images < <(jq -r '.images[].name' web/install/images.json)"


NOT_FOUND = f"ERROR: {GHCR}/moolakata:0.2.0: not found"
DOWN = 'ERROR: failed to do request: Head "https://ghcr.io/v2/": dial tcp: i/o timeout'
UNKNOWN = "ERROR: denied: permission_denied: the token can't read it"


@pytest.mark.parametrize(
    ("answer", "digest", "ok", "says"),
    [
        (None, "", True, ""),
        (None, _sha("joined"), True, ""),
        (_sha("joined"), _sha("joined"), True, ""),
        (_sha("joined"), "", False, f"is already {_sha('joined')}: a version's tag never moves"),
        (_sha("joined"), _sha("x"), False, f"is already {_sha('joined')}, not {_sha('x')}"),
        (DOWN, "", False, "did not say whether ghcr.io/mojokata/moolakata:0.2.0 exists"),
        (UNKNOWN, _sha("joined"), False, UNKNOWN),
        (f"{DOWN}\n{NOT_FOUND}", "", True, ""),
        (f"{NOT_FOUND}\n{DOWN}", "", False, DOWN),
    ],
    ids=["no tag", "no tag, a digest to write", "the same digest", "a tag that must be absent",
         "another digest", "the registry down", "words it doesn't know",
         "not found, said last", "not found, then an error"],
)  # fmt: skip
def test_the_guard_goes_ahead_only_on_no_tag_or_the_same_digest(fakes, answer, digest, ok, says):
    """S17.8.2, failing closed: only the registry's own "not found" counts as no tag; any
    other answer stops with the command's own words, and the step is run again (§11)."""
    ref = f"{GHCR}/moolakata:0.2.0"
    if answer and answer.startswith("sha256:"):
        fakes.refs = {ref: answer}
    elif answer:
        fakes.fail(ref, answer)
    done = fakes.run(["bash", str(GUARD), ref, *([digest] if digest else [])], fakes.tmp)
    assert (done.returncode == 0) is ok, done.stderr
    assert says in done.stderr and (ok or done.stderr.startswith("tag-guard.sh: "))
    assert fakes.refs == ({ref: answer} if answer and answer.startswith("sha256:") else {})


@pytest.mark.parametrize(
    ("step", "ref", "refs"),
    [
        (_push, f"{GHCR}/moolakata:0.2.0", {}),
        (_join, f"{GHCR}/moolakata:0.2.0", _per_arch("1")),
        (_copy, f"{HUB}/moolakata:0.2.0", {f"{GHCR}/{i}:0.2.0": _sha(i) for i in IMAGES}),
    ],
    ids=["build", "join", "docker hub"],
)
def test_a_registry_that_doesn_t_answer_stops_the_step_before_it_writes(fakes, step, ref, refs):
    fakes.refs = refs
    fakes.fail(ref, DOWN)
    done = step(fakes)
    assert done.returncode == 1
    assert f"::error::the registry did not say whether {ref} exists" in done.stdout
    assert DOWN in done.stdout
    assert fakes.refs == refs, "nothing pushed, joined or copied"


def _copied(dockerfile: Path, context: str) -> set[str]:
    """What a Dockerfile copies from its build context, as paths from the repository's root."""
    found = set()
    for line in dockerfile.read_text().splitlines():
        words = line.split()
        if words[:1] in (["COPY"], ["ADD"]) and not any(w.startswith("--from") for w in words):
            found |= {f"{context}{w}".rstrip("/") for w in words[1:-1] if not w.startswith("--")}
    return found


MESSAGES = "messages/messages.json"


def test_a_pull_request_that_changes_what_goes_into_the_images_builds_them():
    """S17.10.2: the pull-request paths cover each Dockerfile, its smoke run and everything it
    copies, so a break only the image shows fails the pull request that makes it."""
    watched = WORKFLOW[True]["pull_request"]["paths"]  # YAML reads the key `on` as True

    def covered(path: str) -> bool:
        return any(path == p or (p.endswith("/**") and path.startswith(p[:-2])) for p in watched)

    server = _copied(paths.WEB / "install" / "Dockerfile", "")
    # All three from the repository's root, each with the one message file (S17.3.11).
    connector = _copied(paths.ROOT / "connector" / "Dockerfile", "")
    courier = _copied(paths.ROOT / "courier" / "Dockerfile", "")
    assert {"web/server/src", "web/ui", "connector/moolakata_connector"} <= server | connector
    assert {"courier/requirements.txt", "courier/moolakata_courier", MESSAGES} == courier
    assert MESSAGES in server and MESSAGES in connector
    workflow = ".github/workflows/release.yml"
    images = sorted(server | connector | courier)
    for path in [*images, "web/install/smoke.sh", "connector/Dockerfile", "courier/Dockerfile"]:
        assert covered(path) or covered(path + "/x"), f"a change to {path} isn't smoke-run"
    assert covered("web/install/Dockerfile") and covered(workflow)


# --- web/release.sh, in a throwaway clone whose `upstream` is a local MojoKata/MoolaKata ------

INSTALL_FILES = {
    "web/install/compose.yaml": "services: {}\n",
    "web/install/compose.tls.yaml": "services: {tls: {}}\n",
    "web/install/moolakata.toml": "mode = 'proxy'\n",
    "web/install/proxy/Caddyfile": "moolakata.home {}\n",
}


class Clone:
    """A clone with web/release.sh, its main at a release's commit, pushed to `upstream`."""

    def __init__(self, fakes: Fakes):
        self.fakes = fakes
        self.dir = fakes.tmp / "clone"
        upstream = fakes.tmp / "hub" / "MojoKata" / "MoolaKata.git"
        upstream.mkdir(parents=True)
        self.git("init", "-q", "--bare", str(upstream), cwd=upstream)
        self.dir.mkdir()
        self.git("init", "-q")
        for name in ("release.sh", "tag-guard.sh", "uv-path", "install/build-requirements.txt",
                     "install/images.json",
                     "server/src/moolakata/dev/release/manifest.py"):  # fmt: skip
            (self.dir / "web" / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(paths.WEB / name, self.dir / "web" / name)
        (self.dir / "web" / "server").mkdir(exist_ok=True)
        self.commit("Release 0.2.0 (#9)", {"web/VERSION": "0.2.0\n", **INSTALL_FILES})
        self.git("remote", "add", "upstream", str(upstream))
        self.git("push", "-q", "upstream", "main")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        done = self.fakes.run(["git", *args], cwd=cwd or self.dir)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def commit(self, subject: str, files: dict[str, str]) -> str:
        for name, text in files.items():
            (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def release(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        return self.fakes.run(
            ["bash", str(self.dir / "web" / "release.sh"), *args], self.dir, stdin
        )


@pytest.fixture
def clone(fakes) -> Clone:
    return Clone(fakes)


def test_gpg_in_the_release_tests_is_refused_and_starts_nothing(fakes):
    done = fakes.run(["gpg", "--list-keys"], cwd=fakes.tmp)
    assert done.returncode == 2 and "never sign" in done.stderr
    assert fakes.gpg_log.read_text() == "--list-keys\n"
    assert gpg_daemons(fakes.tmp) == {}


def test_a_gpg_daemon_left_in_a_test_s_tree_is_found_and_stopped(tmp_path):
    """The fakes' teardown check, on a stand-in named as gpg's daemon is: found by its name and
    an argument under the tree, and stopped by PID."""
    daemon = tmp_path / "keyboxd"
    daemon.write_text("#!/bin/bash\nread -r -t 60\n")  # a builtin: no child to orphan
    daemon.chmod(0o755)
    other = tmp_path / "not-gpg"
    other.write_text(daemon.read_text())
    other.chmod(0o755)
    home = tmp_path / "home" / ".gnupg"
    procs = [
        subprocess.Popen([str(p), "--homedir", str(home)], stdin=subprocess.PIPE)
        for p in (daemon, other)
    ]
    try:
        eventually(lambda: len(gpg_daemons(tmp_path)) == 1, what="the stand-in seen")
        assert list(gpg_daemons(tmp_path)) == [procs[0].pid]
        assert gpg_daemons(tmp_path / "elsewhere") == {}
        assert list(stop_gpg(tmp_path, [home])) == [procs[0].pid]
        assert procs[0].wait(timeout=30) == -15
        assert gpg_daemons(tmp_path) == {}
    finally:
        for p in procs:
            p.kill()
            p.wait(timeout=30)
            p.stdin.close()


@pytest.mark.skipif(not shutil.which("gpgconf"), reason="no gpg on this machine")
def test_a_real_gpg_s_daemons_in_a_temporary_home_are_found_and_stopped(tmp_path):
    """What the fakes keep from happening: gpg starts its agent (and keyboxd) in its home, and
    they outlive it; the teardown's stop ends them."""
    home = tmp_path / "gnupg"
    home.mkdir(mode=0o700)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GNUPGHOME": str(home)}
    launch = ["gpgconf", "--homedir", str(home), "--launch", "gpg-agent"]
    subprocess.run(launch, env=env, capture_output=True, timeout=60, check=True)
    try:
        eventually(lambda: gpg_daemons(tmp_path) != {}, what="gpg's daemon running")
    finally:
        stop_gpg(tmp_path, [home])
        eventually(lambda: gpg_daemons(tmp_path) == {}, what="gpg's daemons stopped")


def _check_runs(*ids: int) -> dict:
    return {"when": ["run list", "--workflow check", "--branch main"],
            "json": [{"databaseId": i} for i in ids]}  # fmt: skip


def test_sign_shows_main_s_passing_check_and_asks_before_signing(clone):
    """§5: the release's commit on main, its check passed: the commit, the run, and a question;
    answered no, nothing is signed."""
    head = clone.git("rev-parse", "HEAD")
    clone.fakes.gh(_check_runs(4242))
    done = clone.release("sign", "0.2.0", stdin="n\n")
    assert done.returncode == 1 and "nothing done" in done.stderr
    assert f"commit  {head[:7]} Release 0.2.0 (#9)" in done.stdout
    assert "check   passed on main: https://github.com/MojoKata/MoolaKata/actions/runs/4242" in (
        done.stdout
    )
    (call,) = clone.fakes.gh_calls()
    assert call[call.index("--commit") + 1] == head and "success" in call
    assert clone.git("tag", "-l") == ""


def test_sign_refuses_a_commit_that_isn_t_on_main(clone):
    """S17.10.2.1: a tag pushed on a commit no pull request merged would upload it with the tag
    and build code nobody reviewed; refused before gh is asked or anything signed."""
    clone.git("switch", "-q", "-c", "fix")
    commit = clone.commit("an unpushed fix", {"web/server.py": "pass\n"})
    clone.fakes.gh(_check_runs(4242))
    for target in ("HEAD", commit, "fix"):
        done = clone.release("sign", "0.2.0", target, stdin="y\ny\n")
        assert done.returncode == 1
        assert f"{commit[:12]} is not on MojoKata/MoolaKata's main" in done.stderr
    assert clone.fakes.gh_calls() == [] and clone.git("tag", "-l") == ""


def test_sign_refuses_a_commit_main_s_check_hasn_t_passed(clone):
    """release.yml would stop at the screenshots step; sign stops first, before signing."""
    clone.fakes.gh(_check_runs())
    done = clone.release("sign", "0.2.0", stdin="y\ny\n")
    assert done.returncode == 1
    assert "main's check has not passed on" in done.stderr
    assert clone.git("tag", "-l") == ""


def test_sign_takes_an_earlier_commit_of_main(clone):
    """§5 step 1: something merged after the release's pull request; its commit is still on
    main, and is the one shown."""
    release = clone.git("rev-parse", "HEAD")
    clone.commit("Something else (#10)", {"web/other.txt": "x\n"})
    clone.git("push", "-q", "upstream", "main")
    clone.fakes.gh(_check_runs(7))
    done = clone.release("sign", "0.2.0", release[:10], stdin="n\n")
    assert f"commit  {release[:7]} Release 0.2.0 (#9)" in done.stdout
    assert "nothing done" in done.stderr


BUNDLES = {
    f"moolakata-0.2.0-{arch}.bundle.tar{suffix}": f"{arch}{suffix}\n"
    for arch in ("amd64", "arm64")
    for suffix in ("", ".sigstore.json")
}


def _manifest(tmp: Path, version: str = "0.2.0") -> tuple[str, dict[str, str]]:
    """release.json as release.yml writes it from a stub build (manifest.py's own `build`):
    the listed images' digests, and each file it attaches by its SHA-256. Its text, and the
    draft's files (name: SHA-256), the manifest among them."""
    files = {Path(p).name: text for p, text in INSTALL_FILES.items()} | BUNDLES
    at = tmp / "built"
    at.mkdir(exist_ok=True)
    for name, text in files.items():
        (at / name).write_text(text)
    images = json.loads(image_list.FILE.read_text())
    m = manifest.build(version, "a" * 40, images, {i: _sha(i) for i in IMAGES},
                       {n: at / n for n in files})  # fmt: skip
    text = json.dumps(m, indent=2, sort_keys=True) + "\n"
    assets = {n: _sha(x) for n, x in files.items()} | {
        "release.json": _sha(text), "release.json.sigstore.json": _sha("{}"),
    }  # fmt: skip
    return text, assets


def _draft(clone: Clone, change=lambda assets: assets, attested: bool = True,
           version: str = "0.2.0"):  # fmt: skip
    """The tag on upstream, and a draft holding the files of a release's manifest (changed by
    `change`), its manifest attested or not."""
    clone.git("tag", "v0.2.0")
    clone.git("push", "-q", "upstream", "v0.2.0")
    text, assets = _manifest(clone.fakes.tmp, version)
    assets = change(assets)
    downloads = {"release.json": text, "release.json.sigstore.json": "{}"} | BUNDLES | {
        Path(p).name: x for p, x in INSTALL_FILES.items()
    }  # fmt: skip
    clone.fakes.gh(
        {"when": ["release view v0.2.0", "isDraft"], "json": {"isDraft": True}},
        {"when": ["release view v0.2.0", "assets"],
         "json": {"assets": [{"name": n, "digest": d} for n, d in assets.items()]}},
        {"when": ["release edit v0.2.0"]},
        {"when": ["release verify"]},
        {"when": ["release download v0.2.0"], "files": downloads},
        {"when": ["attestation verify", "release.json"], "exit": 0 if attested else 1},
        {"when": ["attestation verify"]},
    )  # fmt: skip
    return assets


def _publish(clone: Clone, typed: str) -> subprocess.CompletedProcess:
    notes = clone.fakes.tmp / "notes-0.2.0.md"
    notes.write_text("For testers.\n")
    return clone.release("publish", "0.2.0", str(notes), stdin=typed)


def _edits(clone: Clone) -> list[list[str]]:
    return [c for c in clone.fakes.gh_calls() if c[:2] == ["release", "edit"]]


def test_publish_takes_a_draft_whose_files_are_its_attested_manifest_s(clone):
    """§8: release.json attested as the tag's release.yml wrote it, and each file of the draft
    its by name and SHA-256; published once typed back, then each file verified by its name."""
    assets = _draft(clone)
    done = _publish(clone, "v0.2.0\n")
    assert done.returncode == 0, done.stderr
    (verify,) = [c for c in clone.fakes.gh_calls() if c[:2] == ["attestation", "verify"]]
    assert verify[2].endswith("/release.json") and "--bundle" in verify
    assert verify[verify.index("--source-ref") + 1] == "refs/tags/v0.2.0"
    assert "--deny-self-hosted-runners" in verify
    (edit,) = _edits(clone)
    assert "--draft=false" in edit and "--prerelease" in edit
    calls = clone.fakes.gh_calls()
    checked = sorted(Path(c[3]).name for c in calls if c[:2] == ["release", "verify-asset"])
    assert checked == sorted(assets)


def test_publish_refuses_a_draft_whose_manifest_is_not_attested(clone):
    """A manifest anyone could have put on the draft is no measure of it: nothing published."""
    _draft(clone, attested=False)
    done = _publish(clone, "v0.2.0\n")
    assert done.returncode == 1 and _edits(clone) == []
    assert "FAIL  release.json: the strict attestation check" in done.stdout
    assert "no verified release.json on the draft: nothing published" in done.stderr


def test_publish_refuses_a_manifest_of_another_version(clone):
    _draft(clone, version="0.2.1")
    done = _publish(clone, "v0.2.0\n")
    assert done.returncode == 1 and _edits(clone) == []
    assert "FAIL  release.json names v0.2.0 (release.json says 0.2.1, not 0.2.0)" in done.stdout


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda a: {**a, "compose.yaml": _sha("pinned elsewhere")},
                     id="a file replaced under its name"),
        pytest.param(lambda a: {n: d for n, d in a.items() if n != "Caddyfile"},
                     id="a file missing"),
        pytest.param(lambda a: {n: d for n, d in a.items() if not n.endswith("arm64.bundle.tar")},
                     id="a bundle missing"),
        pytest.param(lambda a: {**a, "extra.yaml": _sha("x")}, id="a file added"),
        pytest.param(lambda a: {**a, "moolakata.toml": None}, id="a file with no digest"),
    ],
)  # fmt: skip
def test_publish_refuses_a_draft_whose_files_are_not_its_manifest_s(clone, change):
    """CR3-316: a draft's compose.yaml swapped for one of the same name would be locked for
    good by publishing and vouched for by verify-asset; refused before the tag is asked for."""
    _draft(clone, change)
    done = _publish(clone, "v0.2.0\n")
    assert done.returncode == 1
    assert "FAIL  the draft's files are release.json's, by name and SHA-256 (" in done.stdout
    assert "the draft's files are not release.json's: nothing published" in done.stderr
    assert "Type v0.2.0" not in done.stdout + done.stderr
    assert _edits(clone) == []


def test_check_holds_each_registry_s_digest_to_the_manifest_s(clone):
    """§7: each image's digest on both registries is the one release.json names; a Docker Hub
    copy of another digest is named, with what to do."""
    _draft(clone)
    refs = {}
    for image in IMAGES:
        refs[f"{GHCR}/{image}:0.2.0"] = refs[f"{HUB}/{image}:0.2.0"] = _sha(image)
    refs[f"{HUB}/moolakata-courier:0.2.0"] = _sha("another")
    clone.fakes.refs = refs
    done = clone.release("check", "0.2.0")
    lines = done.stdout.splitlines()
    fails = [x for x in lines if x.startswith("FAIL")]
    assert fails == [
        f"FAIL  {HUB}/moolakata-courier:0.2.0 is release.json's {_sha('moolakata-courier')} "
        f"(Docker Hub has {_sha('another')}: web/release.sh copy 0.2.0 (§11), which refuses a tag "
        "of another digest)"
    ], done.stdout + done.stderr
    assert f"ok    {GHCR}/moolakata:0.2.0 is {_sha('moolakata')}, as release.json says" in lines
    assert "ok    the draft holds release.json's" in done.stdout
    assert lines[-1] == "release.sh check: FAILED: 1 problem"


def test_check_without_an_attested_manifest_fails_each_check_it_needs(clone):
    _draft(clone, attested=False)
    clone.fakes.refs = {f"{r}/{i}:0.2.0": _sha(i) for i in IMAGES for r in (GHCR, HUB)}
    done = clone.release("check", "0.2.0")
    assert done.returncode == 1
    assert "FAIL  release.json: the strict attestation check" in done.stdout
    assert done.stdout.count("against release.json (no verified manifest") == len(IMAGES) + 1


@pytest.mark.parametrize("plugins", [True, False], ids=["with buildx in yours", "without"])
def test_copy_signs_in_through_a_throwaway_docker_config(clone, plugins):
    """§11's copy, §12's care: the shared account's sign-in goes to a Docker config made for
    the copy and removed after it, never yours; your plugins (buildx) are still found."""
    yours = Path(clone.fakes.env["HOME"]) / ".docker"
    if plugins:
        (yours / "cli-plugins").mkdir(parents=True)
    clone.fakes.refs = {f"{GHCR}/{image}:0.2.0": _sha(image) for image in IMAGES}
    done = clone.release("copy", "0.2.0")
    assert done.returncode == 0, done.stderr
    assert {i: clone.fakes.refs[f"{HUB}/{i}:0.2.0"] for i in IMAGES} == {i: _sha(i) for i in IMAGES}
    calls = clone.fakes.docker_calls()
    (login,) = [c for c in calls if c["args"][0] == "login"]
    assert login["args"] == ["login", "docker.io", "-u", "mojokata"]
    after = calls[calls.index(login) :]
    assert all(c["config"] == login["config"] for c in after), "the copy runs signed in there"
    assert login["config"] and not login["config"].startswith(str(yours))
    assert login["plugins"] is plugins
    assert not Path(login["config"]).exists(), "removed when the script ends"
    assert not (yours / "config.json").exists()


def test_copy_refuses_a_docker_hub_tag_of_another_digest(clone):
    """S17.8.2: a version's tag never moves; refused before the sign-in is asked for. A copy
    already made the same is made again."""
    clone.fakes.refs = {
        **{f"{GHCR}/{image}:0.2.0": _sha(image) for image in IMAGES},
        f"{HUB}/moolakata:0.2.0": _sha("moolakata"),
        f"{HUB}/moolakata-connector:0.2.0": _sha("another"),
    }
    done = clone.release("copy", "0.2.0")
    assert done.returncode == 1
    assert f"{HUB}/moolakata-connector:0.2.0 is already {_sha('another')}" in done.stderr
    made = [c["args"] for c in clone.fakes.docker_calls()]
    assert not [a for a in made if a[0] == "login" or "create" in a]


def test_copy_stops_when_docker_hub_doesn_t_answer(clone):
    clone.fakes.refs = {f"{GHCR}/{image}:0.2.0": _sha(image) for image in IMAGES}
    clone.fakes.fail(f"{HUB}/moolakata:0.2.0", DOWN)
    done = clone.release("copy", "0.2.0")
    assert done.returncode == 1
    assert DOWN in done.stderr and "nothing copied" in done.stderr
    assert not [c for c in clone.fakes.docker_calls() if c["args"][0] == "login"]


def test_copy_refuses_an_image_ghcr_io_hasn_t_got(clone):
    clone.fakes.refs = {f"{GHCR}/moolakata:0.2.0": _sha("moolakata")}
    done = clone.release("copy", "0.2.0")
    assert done.returncode == 1
    assert "ghcr.io/mojokata/moolakata-connector:0.2.0 is not there to copy" in done.stderr


# --- every command's report: its lines, then one verdict line, which its exit status repeats ----

SCRIPT = (paths.WEB / "release.sh").read_text()


def _commands() -> list[str]:
    """The commands release.sh's dispatch takes, in its order."""
    case = SCRIPT.split('case "$CMD" in', 1)[1]
    found = []
    for words in re.findall(r"^  ([a-z|\- ]+)\)", case, re.M):
        found += [w.strip() for w in words.split("|") if w.strip()]
    return found


def test_every_command_is_listed_by_its_usage_and_in_release_md():
    """docs/RELEASE.md says the release as these calls: each is in the usage and the document."""
    usage = SCRIPT.split("USAGE", 2)[1]
    release = (paths.ROOT / "docs" / "RELEASE.md").read_text()
    for name in _commands():
        assert re.search(rf"^  {re.escape(name)}\b", usage, re.M), f"{name} is not in the usage"
        assert f"web/release.sh {name}" in release, f"RELEASE.md does not say {name}"


def test_every_command_ends_with_its_verdict():
    """Each bash command ends with `verdict`; the rest are the Python parts, which end with
    theirs (moolakata.dev.release.report)."""
    bodies = dict(re.findall(r"^cmd_([a-z]+)\(\) \{\n(.*?)^\}", SCRIPT, re.M | re.S))
    assert bodies
    for name, body in bodies.items():
        last = [x.strip() for x in body.strip().splitlines()][-1]
        assert last == "verdict" or last.startswith("py_release "), f"cmd_{name} ends {last!r}"


def test_a_refusal_is_a_fail_line_then_the_verdict(clone):
    clone.fakes.gh(_check_runs())
    done = clone.release("sign", "0.2.0", stdin="y\ny\n")
    assert done.returncode == 1
    assert done.stderr.startswith("FAIL  main's check has not passed on")
    assert done.stdout.splitlines()[-1] == "release.sh sign: FAILED: 1 problem"


def test_a_version_not_given_is_refused_with_the_verdict(clone):
    done = clone.release("check")
    assert done.returncode == 1
    assert "FAIL  a version like 0.2.0 is required, not ''" in done.stderr
    assert done.stdout.splitlines()[-1] == "release.sh check: FAILED: 1 problem"


def test_copy_reports_each_image_and_its_verdict(clone):
    clone.fakes.refs = {f"{GHCR}/{image}:0.2.0": _sha(image) for image in IMAGES}
    done = clone.release("copy", "0.2.0")
    lines = done.stdout.splitlines()
    for image in IMAGES:
        assert f"ok    {HUB}/{image}:0.2.0: {_sha(image)}" in lines
    assert lines[-1] == "release.sh copy: ok" and done.returncode == 0


@pytest.mark.parametrize("problems", [0, 2])
def test_publish_moves_docker_hub_s_pull_commands_and_counts_their_problems(clone, problems):
    """§8's last step, once manual: check-docker-hub run with the release's version, its lines
    publish's own and its problems in publish's verdict."""
    _draft(clone)
    clone.fakes.parts_answer(problems)
    done = _publish(clone, "v0.2.0\n")
    assert clone.fakes.parts() == [["--part", "check-docker-hub", "0.2.0"]]
    assert "ok    the fake part --part check-docker-hub 0.2.0" in done.stdout
    last = done.stdout.splitlines()[-1]
    if problems:
        assert done.returncode == 1 and last == "release.sh publish: FAILED: 2 problems"
    else:
        assert done.returncode == 0 and last == "release.sh publish: ok"
    assert [c for c in clone.fakes.gh_calls() if c[:2] == ["release", "edit"]], "published first"


def test_setup_watch_and_check_run_the_registry_checks_as_parts():
    """setup checks both registries' repositories; watch and check, ghcr.io's packages (a new
    one starts private, GENESIS.md §4), each as a part of its own report."""
    bodies = dict(re.findall(r"^cmd_([a-z]+)\(\) \{\n(.*?)^\}", SCRIPT, re.M | re.S))
    assert (
        "py_part check-docker-hub\n" in bodies["setup"] and "py_part check-ghcr" in bodies["setup"]
    )
    assert "py_part check-ghcr" in bodies["watch"] and "py_part check-ghcr" in bodies["check"]
    assert 'py_part check-docker-hub "$version"' in bodies["publish"]


# --- publish/truenas/create-pr.sh's pin ---------------------------------------------------------

ATTESTED = [
    "-R", "MojoKata/MoolaKata",
    "--signer-workflow", "MojoKata/MoolaKata/.github/workflows/release.yml",
    "--source-ref", "refs/tags/v0.2.0", "--deny-self-hosted-runners",
]  # fmt: skip


def _pinned(fakes: Fakes, image: str = "moolakata") -> subprocess.CompletedProcess:
    script = paths.ROOT / "publish" / "truenas" / "create-pr.sh"
    return fakes.run(["bash", "-c", f'source "$1" && pinned {image} 0.2.0', "-", script], fakes.tmp)


def test_the_catalog_pins_the_digest_whose_provenance_it_checked(fakes):
    """S17.8.3.5: the tag is resolved once; that digest's provenance is checked, and that
    digest is pinned, so a tag moved meanwhile can't put an unchecked one in the catalog."""
    digest = _sha("the released image")
    fakes.refs = {f"{GHCR}/moolakata:0.2.0": digest}
    fakes.gh({"when": [f"attestation verify oci://{GHCR}/moolakata@{digest} ", *ATTESTED]},
             {"when": ["attestation verify"], "exit": 1})  # fmt: skip
    done = _pinned(fakes)
    assert done.returncode == 0, done.stderr
    assert done.stdout == f"{digest}\n"
    assert fakes.gh_calls() == [
        ["attestation", "verify", f"oci://{GHCR}/moolakata@{digest}", *ATTESTED]
    ]
    resolved = [c["args"] for c in fakes.docker_calls()]
    assert resolved == [["buildx", "imagetools", "inspect", f"{GHCR}/moolakata:0.2.0",
                         "--format", "{{.Manifest.Digest}}"]]  # fmt: skip


@pytest.mark.parametrize(
    ("refs", "verified", "says"),
    [
        ({}, 0, "ghcr.io/mojokata/moolakata:0.2.0 is not on ghcr.io"),
        ({f"{GHCR}/moolakata:0.2.0": "latest"}, 0, "moolakata:0.2.0: no digest (latest)"),
        ({f"{GHCR}/moolakata:0.2.0": _sha("x")}, 1, "provenance does not check out"),
    ],
    ids=["no such tag", "not a digest", "provenance fails"],
)
def test_the_catalog_pins_nothing_unchecked(fakes, refs, verified, says):
    fakes.refs = refs
    fakes.gh({"when": ["attestation verify"], "exit": verified})
    done = _pinned(fakes)
    assert done.returncode == 1 and done.stdout == ""
    assert says in done.stderr
