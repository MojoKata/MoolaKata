"""The release's workflow and scripts (S17.8.2, S17.10.2, docs/RELEASE.md), run against fake
`docker` and `gh` on PATH and a throwaway repository: nothing here reaches GitHub or a registry
(R3.5). The fake registry keeps each tag's digest, so a test reads what a step moved."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from moolakata import paths

WORKFLOW = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "release.yml").read_text())
GHCR = "ghcr.io/mojokata"
HUB = "docker.io/mojokata"
IMAGES = ("moolakata", "moolakata-connector")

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
    if ref not in refs:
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
        for name, source in (("docker", FAKE_DOCKER), ("gh", FAKE_GH)):
            tool = self.bin / name
            tool.write_text(f"#!{sys.executable}\n{source}")
            tool.chmod(0o755)
        home = tmp / "home"
        home.mkdir()
        (tmp / "gitconfig").write_text("[init]\n\tdefaultBranch = main\n")
        self.env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "HOME": str(home),
            "LANG": "C.UTF-8",
            "FAKE_DOCKER": str(self.docker_state),
            "FAKE_GH": str(self.gh_state),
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

    def docker_calls(self) -> list[dict]:
        return json.loads(self.docker_state.read_text())["log"]

    def gh(self, *rules: dict):
        state = json.loads(self.gh_state.read_text())
        state["rules"] = list(rules)
        self.gh_state.write_text(json.dumps(state))

    def gh_calls(self) -> list[list[str]]:
        return json.loads(self.gh_state.read_text())["log"]

    def run(self, args, cwd: Path, stdin: str = "", **env) -> subprocess.CompletedProcess:
        return subprocess.run(
            args, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=60,
            env={**self.env, **env},
        )  # fmt: skip


@pytest.fixture
def fakes(tmp_path) -> Fakes:
    return Fakes(tmp_path)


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
    return fakes.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", _step(job, name)],
        cwd=checkout, FAKE_BUILD=build, GITHUB_REF_NAME="v0.2.0",
        GITHUB_REPOSITORY_OWNER="MojoKata", GITHUB_ACTOR="releaser",
        GITHUB_OUTPUT=str(fakes.tmp / "output"), TOKEN="t", HUB_USER="mojokata", HUB_TOKEN="h",
    )  # fmt: skip


def _push(fakes, build="1"):
    return _run_step(fakes, "build", "push the smoke-tested images", build)


def _join(fakes):
    return _run_step(fakes, "publish", "join the architectures")


def _copy(fakes):
    return _run_step(fakes, "docker-hub", "copy both images")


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
    assert "ghcr.io/mojokata/moolakata-connector:0.2.0 exists" in done.stdout
    assert "never run again" in done.stdout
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


def test_an_unset_docker_hub_copies_nothing(fakes):
    done = fakes.run(["bash", "-eo", "pipefail", "-c", _step("docker-hub", "copy both images")],
                     cwd=fakes.tmp, HUB_USER="", HUB_TOKEN="")  # fmt: skip
    assert done.returncode == 0 and "Docker Hub isn't set up" in done.stdout
    assert fakes.docker_calls() == []


def _copied(dockerfile: Path, context: str) -> set[str]:
    """What a Dockerfile copies from its build context, as paths from the repository's root."""
    found = set()
    for line in dockerfile.read_text().splitlines():
        words = line.split()
        if words[:1] in (["COPY"], ["ADD"]) and not any(w.startswith("--from") for w in words):
            found |= {f"{context}{w}".rstrip("/") for w in words[1:-1] if not w.startswith("--")}
    return found


def test_a_pull_request_that_changes_what_goes_into_the_images_builds_them():
    """S17.10.2: the pull-request paths cover each Dockerfile, its smoke run and everything it
    copies, so a break only the image shows fails the pull request that makes it."""
    watched = WORKFLOW[True]["pull_request"]["paths"]  # YAML reads the key `on` as True

    def covered(path: str) -> bool:
        return any(path == p or (p.endswith("/**") and path.startswith(p[:-2])) for p in watched)

    server = _copied(paths.WEB / "install" / "Dockerfile", "")
    connector = _copied(paths.ROOT / "connector" / "Dockerfile", "connector/")
    assert {"web/server/src", "web/ui", "connector/moolakata_connector"} <= server | connector
    workflow = ".github/workflows/release.yml"
    for path in [*sorted(server | connector), "web/install/smoke.sh", "connector/Dockerfile"]:
        assert covered(path) or covered(path + "/x"), f"a change to {path} isn't smoke-run"
    assert covered("web/install/Dockerfile") and covered(workflow)
