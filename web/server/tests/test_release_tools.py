"""The release's own tools (moolakata.dev.release, docs/RELEASE.md): the one list of images and
every place that names an image held to it; the lines and verdict every command reports; Docker
Hub's and ghcr.io's checks against stand-ins of their APIs; and `prepare` on a throwaway tree.
Nothing here reaches a registry or GitHub (R3.5)."""

import io
import json
import re
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from moolakata import paths
from moolakata.dev import base
from moolakata.dev.release import images as image_list
from moolakata.dev.release import prepare as prep
from moolakata.dev.release import registries
from moolakata.dev.release.report import Report, line
from moolakata.dev.truenas_lab import checks as lab_checks

LISTED = image_list.load()
WORKFLOW = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "release.yml").read_text())

# --- the one list ------------------------------------------------------------------------------


def test_the_list_names_each_image_once_with_its_dockerfile_and_docker_hub_texts():
    assert LISTED.owner == "mojokata"
    assert LISTED.names[0] == "moolakata", "the server's first: base.py pins from its Dockerfile"
    assert len(set(LISTED.names)) == len(LISTED.names)
    for image in LISTED.images:
        assert image.dockerfile_path.is_file(), image.dockerfile
        assert f"docker pull mojokata/{image.name}:0.2.0" in image.overview("0.2.0"), image.name
        assert "{version}" not in image.overview("0.2.0")


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda d: d.pop("owner"), "owner is required"),
        (lambda d: d.update(images=[]), "images must be a list of at least one image"),
        (lambda d: d["images"][0].pop("dockerfile"), "moolakata's dockerfile is required"),
        (lambda d: d["images"][1].update(name=""), "image 2's name is required"),
        (lambda d: d["images"].append(dict(d["images"][0])), "moolakata is listed twice"),
        (
            lambda d: d["images"][0].update(description="x" * 101),
            "moolakata's description must be at most 100 characters",
        ),
        (
            lambda d: d["images"][0].update(overview=["no pull command"]),
            "moolakata's overview must show its pull command with :{version}",
        ),
        (
            lambda d: d["images"][0].update(overview="one text"),
            "moolakata's overview must be a list of lines",
        ),
    ],
    ids=[
        "no owner",
        "no images",
        "no dockerfile",
        "a blank name",
        "twice",
        "a long description",
        "no pull command",
        "not lines",
    ],
)
def test_a_list_the_tools_cannot_read_says_each_problem(change, says):
    data = json.loads(image_list.FILE.read_text())
    change(data)
    found = image_list.problems(data)
    assert says in found
    with pytest.raises(ValueError, match=re.escape(says)):
        image_list.parse(json.dumps(data))


def test_every_problem_of_a_list_is_said_at_once():
    data = {"owner": "", "images": [{"name": "a"}, {"name": "a", "title": "t"}]}
    found = image_list.problems(data)
    assert "owner is required" in found and "a is listed twice" in found
    assert "a's title is required" in found and "a's dockerfile is required" in found


def _attested() -> dict[str, str]:
    steps = WORKFLOW["jobs"]["publish"]["steps"]
    return {
        s["with"]["subject-name"].rsplit("/", 1)[-1]: s["with"]["subject-digest"]
        for s in steps
        if "attest-build-provenance" in s.get("uses", "") and "subject-name" in s["with"]
    }


def test_every_place_that_names_the_images_reads_the_list():
    """S17.8.2: another image is one entry in web/install/images.json: release.yml's loops,
    release.sh, smoke.sh, the base image's move and the TrueNAS lab read it, and release.yml's
    one attestation step per image (a job's steps cannot loop) names each of the list's."""
    assert sorted(_attested()) == sorted(LISTED.names), "one attestation step per listed image"
    for name, digest in _attested().items():
        assert digest == f"${{{{ steps.join.outputs.{name.replace('-', '_')} }}}}"
    workflow = (paths.ROOT / ".github" / "workflows" / "release.yml").read_text()
    literal = " ".join(LISTED.names)
    assert literal not in workflow
    assert (
        workflow.count("mapfile -t images < <(jq -r '.images[].name' web/install/images.json)") == 3
    )
    script = (paths.WEB / "release.sh").read_text()
    assert literal not in script and 'LIST="$WEB/install/images.json"' in script
    assert "mapfile -t IMAGES < <(listed images)" in script
    smoke = (paths.WEB / "install" / "smoke.sh").read_text()
    assert '"$ROOT/web/install/images.json"' in smoke
    assert not re.search(r'-f "\$ROOT/(web/install|connector|courier)/Dockerfile"', smoke)
    assert list(base.DOCKERFILES) == [i.dockerfile_path for i in LISTED.images]
    listed = {i.dockerfile_path for i in LISTED.images}
    assert {d for d, _ in lab_checks.DOCKERFILES.values()} <= listed
    assert {c for _, c in lab_checks.DOCKERFILES.values()} == {paths.ROOT}, "the root, as smoke.sh"


def test_the_workflows_image_loops_read_the_list_in_a_shell(tmp_path):
    """The step's own lines, run: the list read into `images`, and a list not read stops it."""
    step = next(
        s for s in WORKFLOW["jobs"]["docker-hub"]["steps"] if s.get("name", "").startswith("copy")
    )["run"]
    head = step.split("mapfile", 1)[0].splitlines()[-1]  # the indent's own line
    lines = [ln for ln in step.splitlines() if "mapfile" in ln or 'test "${#images' in ln]
    script = "\n".join([*lines, 'printf "%s\\n" "${images[@]}"'])
    (tmp_path / "web" / "install").mkdir(parents=True)
    shutil.copy(image_list.FILE, tmp_path / "web" / "install")
    import subprocess

    done = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", script], cwd=tmp_path, capture_output=True, text=True
    )
    assert done.returncode == 0 and done.stdout.split() == LISTED.names, head
    (tmp_path / "web" / "install" / "images.json").write_text('{"owner": "x", "images": []}')
    done = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", script], cwd=tmp_path, capture_output=True, text=True
    )
    assert done.returncode != 0, "no image read: the step stops"


def test_genesis_gives_docker_hub_s_texts_from_the_list():
    """GENESIS.md §5 step 2 points at the list for the descriptions and overviews, rather than
    keeping a copy that could drift from what check-docker-hub sets."""
    text = (paths.ROOT / "docs" / "GENESIS.md").read_text()
    assert "web/install/images.json" in text
    for image in LISTED.images:
        assert image.overview_lines[0] not in text, f"{image.name}'s overview is copied there"


def test_a_dispatched_release_run_builds_and_smoke_runs_and_pushes_nothing():
    """The base image workflow starts release.yml on its branch (S17.8.5): a dispatched run
    builds and smoke-runs, and everything that writes anywhere waits for a tag's push."""
    assert "workflow_dispatch" in WORKFLOW[True]  # YAML reads the key `on` as True
    for job in ("publish", "docker-hub", "draft"):
        assert WORKFLOW["jobs"][job]["if"] == "github.event_name == 'push'", job
    writes = ("docker push", "docker login", "upload-artifact", "gh run download")
    for step in WORKFLOW["jobs"]["build"]["steps"]:
        text = step.get("run", "") + step.get("uses", "")
        if any(w in text for w in writes):
            assert step.get("if") == "github.event_name == 'push'", step.get("name")


def test_the_base_image_workflow_asks_then_moves_and_opens_its_pull_request():
    wf = yaml.safe_load((paths.ROOT / ".github" / "workflows" / "base-image.yml").read_text())
    assert "schedule" in wf[True] and "workflow_dispatch" in wf[True]
    (job,) = wf["jobs"].values()
    assert job["if"] == "github.repository == 'MojoKata/MoolaKata'", "a fork's schedule is off"
    assert job["permissions"] == {
        "contents": "write", "pull-requests": "write", "actions": "write",
    }  # fmt: skip
    runs = "\n".join(s.get("run", "") for s in job["steps"])
    assert "web/dev.sh base-update check || code=$?" in runs
    assert "web/dev.sh base-update --packages" in runs
    assert "gh workflow run check.yml" in runs and "gh workflow run release.yml" in runs
    moved = [s for s in job["steps"] if "base-update --packages" in s.get("run", "")]
    assert all(s["if"] == "steps.moved.outputs.moved == 'true'" for s in moved)


# --- the release's manifest, release.json --------------------------------------------------------

MANIFEST_PY = paths.WEB / "server" / "src" / "moolakata" / "dev" / "release" / "manifest.py"


def _job_step(job: str, name: str) -> dict:
    return next(s for s in WORKFLOW["jobs"][job]["steps"] if s.get("name", "").startswith(name))


def test_the_tag_s_run_writes_the_manifest_from_what_it_built(tmp_path):
    """release.yml's own step, run on a stub build: the join's digests, the tag's install files,
    each bundle with its attestation beside it, gathered under their names, and release.json
    naming each by its SHA-256 (S17.10.2)."""
    import hashlib
    import subprocess

    checkout = tmp_path / "checkout"
    shutil.copytree(paths.WEB / "install", checkout / "web" / "install")
    (checkout / "web" / "VERSION").write_text("0.2.0\n")
    dest = checkout / MANIFEST_PY.relative_to(paths.ROOT)
    dest.parent.mkdir(parents=True)
    shutil.copy(MANIFEST_PY, dest)
    (checkout / "bundles").mkdir()
    for arch in ("amd64", "arm64"):
        (checkout / "bundles" / f"moolakata-0.2.0-{arch}.bundle.tar").write_text(arch)
    attestation = tmp_path / "bundles.sigstore.json"
    attestation.write_text("{}")
    temp = tmp_path / "runner"
    temp.mkdir()
    digest = {n: "sha256:" + hashlib.sha256(n.encode()).hexdigest() for n in LISTED.names}
    (temp / "digests").write_text("".join(f"{n} {d}\n" for n, d in digest.items()))
    step = _job_step("publish", "the release's files and their manifest")["run"]
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step], cwd=checkout,
        capture_output=True, text=True, timeout=60,
        env={"PATH": "/usr/bin:/bin", "RUNNER_TEMP": str(temp), "GITHUB_SHA": "c" * 40,
             "GITHUB_REF_NAME": "v0.2.0", "ATTESTATION": str(attestation)},
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    m = json.loads((temp / "release" / "release.json").read_text())
    assert m["version"] == "0.2.0" and m["commit"] == "c" * 40
    assert {n: i["digest"] for n, i in m["images"].items()} == {n: digest[n] for n in LISTED.names}
    install = sorted(
        p.name for p in (paths.WEB / "install").rglob("*")
        if p.is_file() and (re.fullmatch(r"compose[^/]*\.yaml|moolakata\.toml", p.name)
        or p.parent.name == "proxy")
    )  # fmt: skip
    bundles = [f"moolakata-0.2.0-{a}.bundle.tar{s}" for a in ("amd64", "arm64")
               for s in ("", ".sigstore.json")]  # fmt: skip
    assert sorted(m["files"]) == sorted(install + bundles)
    for name, digest in m["files"].items():
        data = (temp / "release" / name).read_bytes()
        assert digest == "sha256:" + hashlib.sha256(data).hexdigest(), name
    assert sorted(x.name for x in (temp / "release").iterdir()) == sorted(
        [*m["files"], "release.json"]
    )


def test_the_manifest_is_attested_by_the_joining_job_and_the_draft_attaches_what_it_names():
    publish = WORKFLOW["jobs"]["publish"]
    attest = _job_step("publish", "attest the release's manifest")
    assert "attest-build-provenance" in attest["uses"]
    assert attest["with"]["subject-path"].endswith("/release/release.json")
    assert publish["permissions"]["id-token"] == "write", "the one job that attests (S17.10.3)"
    draft = WORKFLOW["jobs"]["draft"]
    (fetched,) = [s for s in draft["steps"] if "download-artifact" in s.get("uses", "")]
    assert fetched["with"]["name"] == "release-files"
    made = _job_step("draft", "draft the release")["run"]
    assert made.rstrip().endswith("release/*"), "exactly the manifest's files, and it"


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda m: m.update(version="0.2"), "its version must be a release like 0.2.0"),
        (lambda m: m.update(commit="abc"), "its commit must be a full commit id"),
        (lambda m: m["images"]["moolakata"].update(digest="latest"),
         "moolakata's digest must be sha256:<64 hex>"),
        (lambda m: m.update(files={"proxy/Caddyfile": "sha256:" + "0" * 64}),
         "proxy/Caddyfile must be a file's name with its sha256:<64 hex>"),
        (lambda m: m.update(manifest=2), "its form must be 1"),
    ],
)  # fmt: skip
def test_a_manifest_that_is_not_what_release_yml_writes_is_refused(tmp_path, change, says):
    from moolakata.dev.release import manifest

    f = tmp_path / "compose.yaml"
    f.write_text("x")
    images = json.loads(image_list.FILE.read_text())
    m = manifest.build("0.2.0", "a" * 40, images, {n: "sha256:" + "a" * 64 for n in LISTED.names},
                       {"compose.yaml": f})  # fmt: skip
    manifest.parse(json.dumps(m))
    change(m)
    with pytest.raises(manifest.Invalid, match=re.escape(says)):
        manifest.parse(json.dumps(m))


def test_the_manifest_refuses_two_files_of_one_name_and_a_missing_digest(tmp_path):
    """A release's files go by name, so proxy/compose.yaml and compose.yaml would stand for
    each other: refused at the tag, before anything is attested."""
    from moolakata.dev.release import manifest

    (tmp_path / "proxy").mkdir()
    for f in ("compose.yaml", "proxy/compose.yaml"):
        (tmp_path / f).write_text(f)
    (tmp_path / "digests").write_text(f"moolakata sha256:{'a' * 64}\n")
    argv = ["--version", "0.2.0", "--commit", "a" * 40, "--images", str(image_list.FILE),
            "--digests", str(tmp_path / "digests"), "--into", str(tmp_path / "out")]  # fmt: skip
    with pytest.raises(manifest.Invalid, match=re.escape("two files are named compose.yaml")):
        manifest.write(
            [*argv, str(tmp_path / "compose.yaml"), str(tmp_path / "proxy/compose.yaml")]
        )
    with pytest.raises(
        manifest.Invalid, match="no digest for moolakata-connector, moolakata-courier"
    ):
        manifest.write([*argv, str(tmp_path / "compose.yaml")])


def test_a_file_is_held_to_the_manifest_by_its_sha256(tmp_path):
    from moolakata.dev.release import manifest

    f = tmp_path / "compose.tls.yaml"
    f.write_text("the release's")
    m = {"files": {"compose.tls.yaml": manifest.sha256(f)}}
    manifest.check_file(m, "compose.tls.yaml", f)
    f.write_text("another")
    with pytest.raises(manifest.Invalid, match=r"compose.tls.yaml is sha256:\w+, not the sha256"):
        manifest.check_file(m, "compose.tls.yaml", f)
    with pytest.raises(manifest.Invalid, match=re.escape("other.yaml is not in release.json")):
        manifest.check_file(m, "other.yaml", f)


# --- the report ----------------------------------------------------------------------------------


def test_each_line_names_its_kind_and_the_verdict_counts_the_failures():
    out = io.StringIO()
    r = Report("setup", out)
    r.ok("immutable releases")
    r.fail("the tag ruleset is active", "GENESIS.md §3 step 2")
    r.todo("a person's step")
    r.note("a value")
    assert r.check(False, "another", "its fix") is False
    assert r.verdict() == 1
    assert out.getvalue().splitlines() == [
        "ok    immutable releases",
        "FAIL  the tag ruleset is active (GENESIS.md §3 step 2)",
        "todo  a person's step",
        "      a value",
        "FAIL  another (its fix)",
        "release.sh setup: FAILED: 2 problems",
    ]


@pytest.mark.parametrize(
    ("fails", "todos", "last"),
    [
        (0, 0, "release.sh deploy: ok"),
        (0, 1, "release.sh deploy: ok, 1 step left to a person (todo)"),
        (0, 2, "release.sh deploy: ok, 2 steps left to a person (todo)"),
        (1, 0, "release.sh deploy: FAILED: 1 problem"),
    ],
)
def test_the_verdict_is_the_last_line_and_the_exit_status(fails, todos, last):
    out = io.StringIO()
    r = Report("deploy", out)
    for n in range(fails):
        r.fail(f"f{n}")
    for n in range(todos):
        r.todo(f"t{n}")
    assert r.verdict() == (1 if fails else 0)
    assert out.getvalue().splitlines()[-1] == last


def test_a_line_without_a_fix_has_no_brackets():
    assert line("FAIL", "x") == "FAIL  x" and line("ok", "y") == "ok    y"


# --- Docker Hub's API, stood in for -----------------------------------------------------------


class Hub:
    """Docker Hub's API as check-docker-hub calls it: repositories kept here, a token that signs
    in, every call logged with whether it was signed in."""

    TOKEN = "dckr_pat_secret-words"

    def __init__(self):
        self.repos: dict[str, dict] = {}
        self.tags: dict[str, list[str]] = {}
        self.private: set[str] = set()
        self.calls: list[tuple[str, str, bool, dict]] = []
        self.refuse: dict[str, int] = {}
        self.down = False
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code: int, body: dict | None = None):
                raw = json.dumps(body or {}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _body(self) -> dict:
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n)) if n else {}

            def _handle(self):
                signed = self.headers.get("Authorization") == "Bearer jwt-1"
                body = self._body()
                hub.calls.append((self.command, self.path, signed, body))
                if hub.down:
                    return self._send(503, {"message": "down"})
                if (self.command, self.path.split("?")[0]) in hub.refuse:
                    return self._send(
                        hub.refuse[(self.command, self.path.split("?")[0])], {"message": "refused"}
                    )
                m = re.fullmatch(
                    r"/v2/namespaces/mojokata/repositories/([\w-]+)(/tags.*)?", self.path
                )
                if self.command == "GET" and m:
                    name = m[1]
                    if name not in hub.repos or (name in hub.private and not signed):
                        return self._send(404, {"message": "not found"})
                    if m[2]:
                        return self._send(
                            200, {"results": [{"name": t} for t in hub.tags.get(name, [])]}
                        )
                    return self._send(200, {**hub.repos[name], "is_private": name in hub.private})
                if self.command == "POST" and self.path == "/v2/auth/token":
                    if body == {"identifier": "mojokata", "secret": Hub.TOKEN}:
                        return self._send(200, {"access_token": "jwt-1"})
                    return self._send(401, {"detail": "bad credentials"})
                if self.command == "POST" and self.path == "/v2/namespaces/mojokata/repositories":
                    if not signed:
                        return self._send(401, {})
                    hub.repos[body["name"]] = {
                        "description": body["description"],
                        "full_description": body["full_description"],
                    }
                    if body.get("is_private"):
                        hub.private.add(body["name"])
                    return self._send(201, {"name": body["name"]})
                m = re.fullmatch(r"/v2/repositories/mojokata/([\w-]+)/", self.path)
                if self.command == "PATCH" and m:
                    if not signed:
                        return self._send(401, {})
                    hub.repos[m[1]].update(body)
                    return self._send(200, {})
                return self._send(404, {"message": f"no route {self.command} {self.path}"})

            do_GET = do_POST = do_PATCH = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def listed(self, *, version: str = "0.1.0", tags=("0.1.0",)):
        """Every listed image there, public, as the list describes it."""
        for image in LISTED.images:
            self.repos[image.name] = {
                "description": image.description,
                "full_description": image.overview(version),
            }
            self.tags[image.name] = list(tags)

    def writes(self) -> list[tuple[str, str, dict]]:
        return [
            (m, p, b) for m, p, _, b in self.calls if m in ("POST", "PATCH") and "auth" not in p
        ]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def hub(monkeypatch):
    h = Hub()
    monkeypatch.delenv("DOCKERHUB_TOKEN", raising=False)
    yield h
    h.close()


def _check(hub, version="", fallback="0.2.0", yes=False, interactive=False, answer=""):
    out = io.StringIO()
    report = Report("check-docker-hub", out)
    asked, real = [], registries._confirm
    registries._confirm = lambda q: asked.append(q) or answer == "y"
    try:
        registries.check_docker_hub(
            LISTED,
            report,
            version,
            fallback,
            yes,
            registries.DockerHub("mojokata", hub.url),
            interactive,
        )
    finally:
        registries._confirm = real
    assert not asked or interactive, "asked only at a terminal"
    code = report.verdict()
    return code, out.getvalue().splitlines()


def test_repositories_as_the_list_says_are_ok_and_nothing_is_written(hub):
    hub.listed()
    code, lines = _check(hub)
    assert code == 0, lines
    for name in LISTED.names:
        assert f"ok    docker.io/mojokata/{name} is public" in lines
        assert (
            f"ok    docker.io/mojokata/{name}: its description and overview, its pull command "
            ":0.1.0" in lines
        )
    assert hub.writes() == [] and not any(signed for *_, signed, _ in hub.calls)
    assert lines[-1] == "release.sh check-docker-hub: ok"


def test_the_pull_command_names_the_newest_release_unless_one_is_given(hub):
    hub.listed(tags=("0.1.0", "0.2.0", "0.2.0-amd64", "latest"))
    code, lines = _check(hub)
    assert code == 1, "the overviews still name 0.1.0, the newest tag is 0.2.0"
    assert all("pull command :0.2.0" in x for x in lines if "to be set" in x)
    code, lines = _check(hub, version="0.1.0")
    assert code == 0, lines


def test_a_missing_repository_without_a_token_fails_with_how_to_make_it(hub):
    hub.listed()
    del hub.repos["moolakata-courier"]
    code, lines = _check(hub)
    assert code == 1
    assert (
        "      docker.io/mojokata/moolakata-courier: to be made, public, its pull command :0.2.0"
        in lines
    )
    (fail,) = [x for x in lines if x.startswith("FAIL")]
    assert fail.startswith("FAIL  docker.io/mojokata/moolakata-courier is not on Docker Hub (run ")
    assert "Read, Write, Delete, in DOCKERHUB_TOKEN or typed at a terminal" in fail
    assert hub.writes() == []
    assert lines[-1] == "release.sh check-docker-hub: FAILED: 1 problem"


def test_a_missing_repository_is_made_public_with_the_list_s_texts_once_confirmed(hub, monkeypatch):
    hub.listed()
    del hub.repos["moolakata-courier"]
    monkeypatch.setenv("DOCKERHUB_TOKEN", Hub.TOKEN)
    code, lines = _check(hub, interactive=True, answer="y")
    assert code == 0, lines
    courier = next(i for i in LISTED.images if i.name == "moolakata-courier")
    ((method, path, body),) = hub.writes()
    assert (method, path) == ("POST", "/v2/namespaces/mojokata/repositories")
    assert body == {
        "namespace": "mojokata",
        "name": "moolakata-courier",
        "description": courier.description,
        "full_description": courier.overview("0.2.0"),
        "registry": "docker.io",
        "is_private": False,
    }
    assert (
        "ok    docker.io/mojokata/moolakata-courier: made, public, with its description and "
        "overview, its pull command :0.2.0"
    ) in lines
    assert not any(Hub.TOKEN in x or "jwt-1" in x for x in lines), "the token is never printed"
    # Read back as anyone reads it, after the change.
    assert hub.calls[-2][:3] == (
        "GET",
        "/v2/namespaces/mojokata/repositories/moolakata-courier",
        False,
    )


def test_an_overview_that_differs_is_set_and_read_back(hub, monkeypatch):
    hub.listed()
    hub.repos["moolakata"]["full_description"] = "typed by hand"
    monkeypatch.setenv("DOCKERHUB_TOKEN", Hub.TOKEN)
    code, lines = _check(hub, yes=True)
    assert code == 0, lines
    ((method, path, body),) = hub.writes()
    assert (method, path) == ("PATCH", "/v2/repositories/mojokata/moolakata/")
    assert body["full_description"] == LISTED.images[0].overview("0.1.0")
    assert hub.repos["moolakata"]["full_description"] == LISTED.images[0].overview("0.1.0")


@pytest.mark.parametrize(
    ("token", "interactive", "answer", "says"),
    [
        ("wrong", False, "", "the token did not sign in as mojokata"),
        (Hub.TOKEN, True, "n", "nothing changed: answered no"),
        (Hub.TOKEN, False, "", "nothing changed: answered no"),
    ],
    ids=["a token that does not sign in", "answered no", "no terminal, no --yes"],
)
def test_nothing_is_written_without_a_token_that_signs_in_and_a_yes(
    hub, monkeypatch, token, interactive, answer, says
):
    hub.listed()
    del hub.repos["moolakata-courier"]
    monkeypatch.setenv("DOCKERHUB_TOKEN", token)
    code, lines = _check(hub, interactive=interactive, answer=answer)
    assert code == 1 and hub.writes() == []
    assert any(
        x.startswith("FAIL  docker.io/mojokata/moolakata-courier") and says in x for x in lines
    ), lines


def test_a_private_repository_is_named_with_where_to_make_it_public(hub, monkeypatch):
    """Docker Hub shows nobody a private repository: read again signed in, it is told apart
    from a missing one, and never made again over it."""
    hub.listed()
    hub.private.add("moolakata-connector")
    monkeypatch.setenv("DOCKERHUB_TOKEN", Hub.TOKEN)
    code, lines = _check(hub, yes=True)
    assert code == 1 and hub.writes() == []
    assert (
        "FAIL  docker.io/mojokata/moolakata-connector is private (https://hub.docker.com/repository/"
        "docker/mojokata/moolakata-connector/settings: Visibility settings › Make public, then run "
        "this again)"
    ) in lines


def test_a_refused_change_says_the_token_needs_delete(hub, monkeypatch):
    hub.listed()
    del hub.repos["moolakata-courier"]
    hub.refuse[("POST", "/v2/namespaces/mojokata/repositories")] = 403
    monkeypatch.setenv("DOCKERHUB_TOKEN", Hub.TOKEN)
    code, lines = _check(hub, yes=True)
    assert code == 1
    assert (
        "FAIL  docker.io/mojokata/moolakata-courier: Docker Hub refused the change (403) "
        "(refused; a token of the account's with Read, Write, Delete)"
    ) in lines


def test_docker_hub_not_answering_is_a_failure_of_each_image(hub):
    hub.down = True
    code, lines = _check(hub)
    assert code == 1
    assert len([x for x in lines if "Docker Hub did not answer" in x]) == len(LISTED.images)


# --- ghcr.io ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("public", "seen", "says"),
    [
        (True, "", "ok    ghcr.io/mojokata/moolakata-courier is public"),
        (
            False,
            "missing",
            "FAIL  ghcr.io/mojokata/moolakata-courier is not on ghcr.io yet (the first "
            "release run that builds it makes it, as a private package, RELEASE.md §6; then "
            "https://github.com/orgs/MojoKata/packages/container/moolakata-courier/settings: "
            "Danger Zone › Change visibility › Public)",
        ),
        (
            False,
            "private",
            "FAIL  ghcr.io/mojokata/moolakata-courier is private (https://github.com/"
            "orgs/MojoKata/packages/container/moolakata-courier/settings: Danger Zone › Change "
            "visibility › Public)",
        ),
        (False, "exists", "FAIL  ghcr.io/mojokata/moolakata-courier is private ("),
        (
            False,
            "unknown",
            "FAIL  ghcr.io/mojokata/moolakata-courier is not public, or not there (",
        ),
    ],
    ids=["public", "missing", "private", "there, visibility unread", "gh not answering"],
)
def test_ghcr_says_what_to_do_for_a_package_missing_or_private(public, seen, says):
    out = io.StringIO()
    report = Report("check-ghcr", out)
    registries.check_ghcr(
        LISTED,
        report,
        public=lambda owner, name: public or name != "moolakata-courier",
        package=lambda name: seen,
    )
    text = out.getvalue()
    assert any(x.startswith(says) for x in text.splitlines()), text
    assert report.verdict() == (0 if public else 1)


def test_ghcr_s_anonymous_check_reads_a_token_then_the_tags(monkeypatch):
    asked = []

    def call(method, url, body=None, token=""):
        asked.append((url, token))
        if "/token?" in url:
            return 200, {"token": "anon"}
        return (200 if "moolakata/tags" in url else 404), {}

    monkeypatch.setattr(registries, "_call", call)
    assert registries.ghcr_public("mojokata", "moolakata", "https://ghcr.example")
    assert asked == [
        ("https://ghcr.example/token?scope=repository%3Amojokata/moolakata%3Apull", ""),
        ("https://ghcr.example/v2/mojokata/moolakata/tags/list", "anon"),
    ]
    assert not registries.ghcr_public("mojokata", "moolakata-courier", "https://ghcr.example")


@pytest.mark.parametrize(
    ("answer", "code", "seen"),
    [
        ("public\n", 0, "public"),
        ("private\n", 0, "private"),
        ('{"message":"Package not found."}gh: Package not found. (HTTP 404)', 1, "missing"),
        ("gh: You need at least read:packages scope to get a package. (HTTP 403)", 1, "exists"),
        ("gh: not signed in", 4, "unknown"),
    ],
)
def test_gh_tells_a_missing_package_from_one_it_may_not_read(monkeypatch, answer, code, seen):
    import subprocess

    def run(argv, **kw):
        assert argv[:3] == ["gh", "api", "orgs/MojoKata/packages/container/moolakata-courier"]
        return subprocess.CompletedProcess(
            argv, code, answer if code == 0 else "", "" if code == 0 else answer
        )

    monkeypatch.setattr(registries.subprocess, "run", run)
    assert registries.gh_package("moolakata-courier") == seen


# --- prepare --------------------------------------------------------------------------------


@pytest.fixture
def tree(tmp_path) -> Path:
    """The files prepare reads and writes, copied, at the -dev version after 0.1.0."""
    names = [
        "web/VERSION",
        "web/install/images.json",
        "web/install/compose.yaml",
        "web/install/compose.tls.yaml",
        "docs/DEPLOY.md",
        "README.md",
        "connector/pyproject.toml",
        "connector/moolakata_connector/__init__.py",
        "courier/pyproject.toml",
        "courier/moolakata_courier/__init__.py",
        "publish/truenas/moolakata/app.yaml",
        "publish/truenas/moolakata/ix_values.yaml",
    ]
    version = paths.version().removesuffix("-dev")
    for name in names:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        text = (paths.ROOT / name).read_text().replace(version, "0.1.0")
        (tmp_path / name).write_text(text)
    for name in prep.OWN:
        path = tmp_path / name
        path.write_text(path.read_text().replace("0.1.0", "0.2.0-dev"))
    (tmp_path / "docs" / "release").mkdir()
    return tmp_path


def _prepare(tree: Path, write=True, base_status=(0, "at the digest")):
    out = io.StringIO()
    report = Report("prepare", out)
    made = []
    prep.prepare(
        "0.2.0",
        report,
        root=tree,
        write=write,
        base_current=lambda: base_status,
        codegen=lambda what: made.append(what) or True,
    )
    return report.verdict(), out.getvalue().splitlines(), made


def test_prepare_sets_the_version_where_it_is_written_by_hand_and_keeps_deploy_s_run(tree):
    """§3 step 2 done by prepare: the -dev versions and the last release's tags move to the
    release's; DEPLOY.md's paragraph naming the release it was run with keeps it (§10)."""
    run_with = prep.RUN_WITH.search((tree / "docs" / "DEPLOY.md").read_text())[0]
    (tree / "docs" / "release" / "notes-0.2.0.md").write_text(
        "## What's new\n\n## Tried by hand (docs/test-plan.md)\n\n## Images\n"
    )
    code, lines, made = _prepare(tree)
    assert code == 0, lines
    assert (
        "ok    set 0.2.0 in web/VERSION" in lines and "ok    set 0.2.0 in docs/DEPLOY.md" in lines
    )
    assert (tree / "web" / "VERSION").read_text() == "0.2.0\n"
    assert 'version = "0.2.0"' in (tree / "courier" / "pyproject.toml").read_text()
    assert "ghcr.io/mojokata/moolakata:0.2.0" in (tree / "web/install/compose.yaml").read_text()
    assert 'tag: "0.2.0"' in (tree / "publish/truenas/moolakata/ix_values.yaml").read_text()
    deploy = (tree / "docs" / "DEPLOY.md").read_text()
    assert run_with in deploy and "0.1.0" not in deploy.replace(run_with, "")
    assert made == ["write", "check"], "the API's document regenerated, then checked"
    again, lines, _ = _prepare(tree)
    assert again == 0 and not any(x.startswith("ok    set") for x in lines), (
        "a second run sets nothing"
    )


def test_prepare_checks_without_writing_and_names_every_file_still_at_another_release(tree):
    code, lines, made = _prepare(tree, write=False, base_status=(1, "python moved"))
    assert code == 1 and made == ["check"]
    fails = [x for x in lines if x.startswith("FAIL")]
    assert any("web/VERSION says 0.2.0-dev" in x and "RELEASE.md §3 step 2" in x for x in fails)
    names = next(x for x in fails if "the install files and documents name 0.2.0" in x)
    assert "web/install/compose.yaml names 0.1.0" in names and "README.md" in names
    assert "docs/DEPLOY.md" in names, "its other lines name 0.1.0 too"
    assert any(x.startswith("FAIL  the base image's digest moved (merge the weekly") for x in fails)
    assert "      python moved" in lines
    assert any(x.startswith("FAIL  docs/release/notes-0.2.0.md is there") for x in fails)
    assert lines[-1] == f"release.sh prepare: FAILED: {len(fails)} problems"


def test_prepare_names_the_notes_sections_missing(tree):
    (tree / "docs" / "release" / "notes-0.2.0.md").write_text("## What's new\n- a thing\n")
    _, lines, _ = _prepare(tree)
    assert (
        "FAIL  docs/release/notes-0.2.0.md has its sections (add ## Tried by hand, ## Images: "
        "RELEASE.md §4)"
    ) in lines


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("image: ghcr.io/mojokata/moolakata:0.1.0", {"0.1.0"}),
        ("docker pull mojokata/moolakata-courier:0.3.1", {"0.3.1"}),
        ("app_version: 0.2.0", {"0.2.0"}),
        ('    tag: "0.2.0"', {"0.2.0"}),
        ("releases/download/v0.1.0/compose.tls.yaml", {"0.1.0"}),
        ("moolakata-0.2.0.tar.gz", {"0.2.0"}),
        ("**Release:** 0.2.0, a pre-release for testers.", {"0.2.0"}),
        ("TrueNAS 25.10.7, Proxmox VE 9.2, Docker Engine 29", set()),
        ("ghcr.io/mojokata/other:1.0.0", set()),
    ],
)
def test_the_releases_a_file_names_are_its_images_tags_and_releases_not_other_numbers(text, found):
    assert prep.release_refs(text, LISTED.names) == found


def test_the_repository_s_release_notes_have_the_sections_prepare_asks_for():
    notes = sorted((paths.ROOT / "docs" / "release").glob("notes-*.md"))
    assert notes
    for path in notes:
        lines = path.read_text().splitlines()
        missing = [s for s in prep.SECTIONS if not any(x.startswith(s) for x in lines)]
        assert missing == [], f"{path.name} lacks {missing}"


def test_the_repository_s_install_files_name_one_release():
    """What prepare's check reads, on the repository itself: one release, the compose file's."""
    seen = set()
    for path in prep._files(paths.ROOT):
        name = str(path.relative_to(paths.ROOT))
        seen |= prep.release_refs(prep.without_run_with(name, path.read_text()), LISTED.names)
    assert seen == {prep.last_release(paths.ROOT, LISTED.owner)}
