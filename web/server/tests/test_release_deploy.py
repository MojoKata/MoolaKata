"""`web/release.sh deploy` (moolakata.dev.release.deploy and hosts, docs/RELEASE.md §10), in its
parts that need no host: the hosts file read with every problem named, DEPLOY.md's YAML filled in
as its reader fills it, the images' tags moved as §6 moves them, DEPLOY.md's paragraph written,
and the notes' Tried by hand lines. Nothing here reaches a host, a registry or GitHub (R3.5)."""

import hashlib
import io
import json
import re
import textwrap

import pytest
import yaml

from moolakata import paths
from moolakata.dev.release import deploy, hosts
from moolakata.dev.release import images as image_list
from moolakata.dev.release.report import Report

LISTED = image_list.load()
DEPLOY = (paths.ROOT / "docs" / "DEPLOY.md").read_text()
TRUENAS = (paths.WEB / "install" / "compose.truenas.yaml").read_text()
CONNECTOR = (paths.WEB / "install" / "compose.connector-truenas.yaml").read_text()
PLAN = (paths.ROOT / "docs" / "test-plan.md").read_text()


def _example() -> str:
    """The hosts file hosts.py's docstring shows, as the owner would copy it."""
    doc = hosts.__doc__
    block = doc.split("    # web/.dev/deploy.toml\n", 1)[1].split("\n\nOnly ", 1)[0]
    return textwrap.dedent(block)


def test_the_documented_hosts_file_reads_as_two_hosts():
    found, problems = hosts.parse(_example())
    assert problems == []
    pve, nas = found
    assert (pve.kind, pve.ssh, pve.upgrade, pve.fresh, pve.port) == (
        "docker",
        "debian@192.168.1.50",
        "~/moolakata",
        "~/moolakata-fresh",
        37383,
    )
    assert pve.base == "https://192.168.1.50:37383" and pve.test == "T10"
    assert (nas.kind, nas.api, nas.pool, nas.password_env) == (
        "truenas",
        "https://192.168.1.20",
        "tank",
        "MK_NAS_PASSWORD",
    )


def test_release_md_shows_the_same_hosts_file():
    """RELEASE.md §10 shows the shape hosts.py reads: every key it names is one deploy reads."""
    text = (paths.ROOT / "docs" / "RELEASE.md").read_text()
    section = text.split("## 10.", 1)[1].split("\n## ", 1)[0]
    (block,) = re.findall(r"```toml\n(.*?)```", section, re.S)
    found, problems = hosts.parse(block)
    assert problems == [] and found
    keys = set(re.findall(r"^(\w+) =", block, re.M))
    assert keys <= hosts.KEYS


# A docker host with nothing wrong, which a case adds to.
A = "[[host]]\nname = 'a'\nkind = 'docker'\naddress = 'h'\non = 'x'\nfresh = 'f'"


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("", "deploy.toml must name at least one [[host]]"),
        ("[host]\nname = 1", "deploy.toml must name at least one [[host]]"),
        (
            "[[host]]\nname = 'a'\nkind = 'docker'\naddress = 'h'\non = 'x'",
            "a: upgrade or fresh is required (or both)",
        ),
        (
            "[[host]]\nkind = 'docker'\naddress = 'h'\non = 'x'\nfresh = 'f'",
            "host 1: name is required",
        ),
        (
            "[[host]]\nname = 'a'\nkind = 'vm'\naddress = 'h'\non = 'x'\nfresh = 'f'",
            "a: kind must be docker or truenas",
        ),
        (
            "[[host]]\nname = 'a'\nkind = 'truenas'\naddress = 'h'\non = 'x'\nfresh = 'f'",
            "a: api is required for a TrueNAS host",
        ),
        (
            "[[host]]\nname = 'a'\nkind = 'truenas'\napi = 'http://h'\nuser = 'u'\n"
            "password_env = 'P'\naddress = 'h'\non = 'x'\nfresh = 'f'",
            "a: api must start with https://",
        ),
        (
            A + "\nport = 0",
            "a: port must be a port from 1 to 65535",
        ),
        (
            A + "\npasword = 'x'",
            "a: pasword is not a setting deploy reads",
        ),
        (
            A + "\ntest = '10'",
            "a: test must be a test plan's id, like T10",
        ),
        (
            A + "\nupgrade = 'u'",
            "a: port must be another than 37373 for a fresh install beside the upgraded one",
        ),
        (
            A + "\nupgrade = 'f'\nport = 2",
            "a: fresh must be another folder or app than upgrade",
        ),
        (
            A + "\npool = 't'",
            "a: pool is a TrueNAS host's setting",
        ),
        (
            A + "\n[[host]]\nname = 'a'\nkind = 'docker'\naddress = 'h'\non = 'x'\nfresh = 'g'",
            "a is named twice",
        ),
        (
            A + "\n[other]\n",
            "deploy.toml: [other] is not a section deploy reads (only [[host]])",
        ),
        ("[[host]\n", "deploy.toml is not TOML"),
    ],
    ids=[
        "empty",
        "not a list",
        "nothing to do",
        "no name",
        "a kind it has not",
        "no api",
        "api not https",
        "port 0",
        "a misspelled key",
        "a test not an id",
        "two on one port",
        "fresh over upgrade",
        "pool on docker",
        "a name twice",
        "another section",
        "not TOML",
    ],
)
def test_a_hosts_file_s_problem_is_named(text, says):
    _, problems = hosts.parse(text, "deploy.toml")
    assert any(p.startswith(says) for p in problems), problems


def test_every_problem_of_a_host_is_named_at_once():
    _, problems = hosts.parse("[[host]]\nkind = 'vm'\nport = 'x'\n")
    assert {
        "host 1: name is required",
        "host 1: address is required",
        "host 1: on is required",
        "host 1: kind must be docker or truenas",
        "host 1: port must be a port from 1 to 65535",
        "host 1: upgrade or fresh is required (or both)",
    } <= set(problems)


def test_no_hosts_file_says_where_it_goes_and_the_lab(tmp_path):
    found, problems = hosts.load(tmp_path / "deploy.toml")
    assert found == [] and "docs/RELEASE.md §10" in problems[0] and "--lab" in problems[0]


def test_the_lab_s_hosts_are_a_docker_host_and_the_truenas_lab():
    docker, nas = hosts.lab_hosts("29.1.3")
    assert docker.on == "a Docker host, Docker Engine 29.1.3" and docker.lab and not docker.ssh
    assert docker.port not in (37373, 37374), "beside a dev server on its own port"
    assert nas.test == "T11" and nas.api == "https://127.0.0.1:38443" and nas.lab
    assert "25.10.7" in nas.on and "(the TrueNAS lab)" in nas.on


# --- what deploy writes and reads ------------------------------------------------------------


def test_section_6_moves_every_listed_image_and_nothing_else():
    compose = (paths.WEB / "install" / "compose.tls.yaml").read_text()
    old = deploy.named_versions(compose, LISTED.names, LISTED.owner)
    assert len(old) == 1
    moved = deploy.move_tags(
        compose + "    image: ghcr.io/other/thing:1.0.0\n", LISTED.names, LISTED.owner, "9.8.7"
    )
    assert deploy.named_versions(moved, LISTED.names, LISTED.owner) == {"9.8.7"}
    assert "ghcr.io/other/thing:1.0.0" in moved
    hubbed = deploy.move_tags(
        "image: mojokata/moolakata-courier:0.1.0", LISTED.names, "mojokata", "0.2.0"
    )
    assert hubbed == "image: mojokata/moolakata-courier:0.2.0", (
        "Docker Hub's names too (DEPLOY.md §2)"
    )


def _host(**kw) -> hosts.Host:
    base = {
        "name": "nas",
        "kind": "truenas",
        "address": "10.1.2.3",
        "on": "TrueNAS",
        "fresh": "moolakata",
        "api": "https://10.1.2.3",
        "user": "u",
        "password_env": "P",
        "pool": "pool1",
    }
    return hosts.Host(**{**base, **kw})


def test_the_release_s_truenas_yaml_is_filled_in_as_its_reader_does():
    host = _host()
    out = yaml.safe_load(deploy.truenas_yaml(TRUENAS, host, "moolakata"))
    server = out["services"]["moolakata"]
    assert 'names = ["10.1.2.3"]' in server["environment"]["MOOLAKATA_CONFIG"]
    assert all(
        v.startswith(("/mnt/pool1/moolakata/", "courier-pairing", "/etc/"))
        for v in server["volumes"]
    )
    assert server["ports"] == ["37373:37373"]


def test_a_new_app_beside_the_upgraded_one_takes_its_own_datasets_port_and_networks():
    host = _host(fresh="mkdeploy", upgrade="moolakata", port=37383)
    text = deploy.truenas_yaml(TRUENAS, host, "mkdeploy")
    out = yaml.safe_load(text)
    assert out["services"]["moolakata"]["ports"] == ["37383:37373"]
    assert "/mnt/pool1/moolakata/" not in text and "/mnt/pool1/mkdeploy/data" in text
    assert "172.30.37." not in text and "172.30.38." not in text
    assert deploy.datasets(text) == [
        "pool1/mkdeploy",
        "pool1/mkdeploy/data",
        "pool1/mkdeploy/backups",
        "pool1/mkdeploy/courier",
    ]


def test_the_release_s_connector_yaml_is_filled_in_beside_the_server_s_datasets():
    host = _host(fresh="mkdeploy", connector_port=37384)
    out = yaml.safe_load(deploy.connector_yaml(CONNECTOR, host, "mkdeploy"))
    c = out["services"]["connector"]
    assert c["environment"]["MOOLAKATA_CONNECTOR_NAMES"] == "10.1.2.3"
    assert c["ports"] == ["37384:37374"]
    assert "/mnt/pool1/mkdeploy/connector:/var/lib/moolakata-connector" in c["volumes"]


def _ran(*rows) -> list[deploy.Ran]:
    out = []
    for name, kind, on, test, upgraded, fresh in rows:
        h = hosts.Host(name=name, kind=kind, address="a", on=on, test=test, fresh="f")
        out.append(deploy.Ran(h, upgraded=upgraded, fresh=fresh))
    return out


def test_deploy_md_s_paragraph_names_the_release_and_the_hosts_it_ran_on():
    ran = _ran(
        ("pve", "docker", "Proxmox VE 9.2 with a Debian 13 guest", "T10", True, True),
        ("nas", "truenas", "TrueNAS Community Edition 25.10.7", "T11", False, True),
        ("down", "docker", "a host not reached", "", False, False),
    )
    out = deploy.run_with(DEPLOY, "0.2.0", ran)
    para = re.search(r"^The steps were run on .*?(?=\n\n)", out, re.M | re.S)[0]
    flat = " ".join(para.split())
    assert flat.startswith(
        "The steps were run on Proxmox VE 9.2 with a Debian 13 guest, and on TrueNAS Community "
        "Edition 25.10.7, each pulling the published 0.2.0 images (§2) and, on the Docker host, "
        "the compose file from the release's tag."
    )
    assert "a host not reached" not in flat
    assert "§5's from a server built from the same source." in flat, "the rest of it kept"
    assert all(len(x) <= 95 for x in para.splitlines())
    assert out.replace(para, "") == DEPLOY.replace(
        re.search(r"^The steps were run on .*?(?=\n\n)", DEPLOY, re.M | re.S)[0], ""
    ), "nothing else changes"


def test_a_deploy_md_without_the_paragraph_is_a_step_that_fails():
    with pytest.raises(deploy.StepFailed, match="no paragraph"):
        deploy.run_with(
            "# Deploying\n\nNothing here.\n\n", "0.2.0", _ran(("a", "docker", "x", "", True, False))
        )


def test_the_notes_lines_name_the_tests_run_and_the_rest_not_run():
    ran = _ran(
        ("pve", "docker", "Proxmox VE 9.2", "T10", True, True),
        ("nas", "truenas", "TrueNAS 25.10.7 (the TrueNAS lab)", "T11", False, True),
        ("box", "docker", "a Docker host", "", False, True),
    )
    lines = deploy.tried_by_hand(ran, "Pat", PLAN)
    assert lines == [
        "Run: T10 on Proxmox VE 9.2, upgraded and installed new; T11 on TrueNAS 25.10.7 (the "
        "TrueNAS lab), installed new (by Pat, web/release.sh deploy).",
        "Also run: DEPLOY.md on a Docker host, installed new (by Pat, web/release.sh deploy).",
        "Not run: T1–T9, T12–T15.",
    ]


@pytest.mark.parametrize(
    ("ids", "said"),
    [([1, 2, 3, 5], "T1–T3, T5"), ([7], "T7"), ([1, 3, 4], "T1, T3–T4"), ([], "")],
)
def test_ids_in_a_row_are_a_range(ids, said):
    assert deploy._ranges(ids) == said


@pytest.mark.parametrize(
    ("path", "said"),
    [
        ("~/moolakata", '"$HOME"/moolakata'),
        ("/srv/mk deploy", "'/srv/mk deploy'"),
        ("~/a b", "\"$HOME\"/'a b'"),
    ],
)
def test_a_folder_is_the_host_s_own_and_quoted(path, said):
    assert deploy.folder(path) == said


def test_a_shell_step_writes_what_it_is_given_and_a_failure_says_its_words(tmp_path):
    sh = deploy.Shell("")
    target = tmp_path / "compose.yaml"
    sh.must(f"cat > {deploy.folder(str(target))}", "not written", "", "image: x\n")
    assert target.read_text() == "image: x\n"
    with pytest.raises(deploy.StepFailed) as e:
        sh.must("echo the words it said >&2; exit 3", "the step", "its fix")
    assert e.value.what == "the step" and e.value.fix == "its fix: the words it said"


def test_a_step_that_fails_is_a_fail_line_and_no_later_step_runs(capsys):
    import io

    from moolakata.dev.release.report import Report

    out = io.StringIO()
    t = deploy.Target()
    t.host, t.version, t.report = _host(name="pve"), "0.2.0", Report("deploy", out)

    def boom():
        raise RuntimeError("the NAS said no")

    assert t.step("a step", lambda: None) is True
    assert t.step("another", boom) is False
    assert (
        t.step("a third", lambda: (_ for _ in ()).throw(deploy.StepFailed("it broke", "fix it")))
        is False
    )
    assert out.getvalue().splitlines() == [
        "ok    pve: a step",
        "FAIL  pve: another (RuntimeError: the NAS said no)",
        "FAIL  pve: it broke (fix it)",
    ]


# --- release.json first, before any host ---------------------------------------------------


def _release(tmp_path, version="0.2.0", files=None):
    """A published release's files as deploy downloads them: release.json from a stub build,
    its attestation beside it, and the TrueNAS files it names."""
    from moolakata.dev.release import manifest

    built = tmp_path / "built"
    built.mkdir()
    files = files or {n: (paths.WEB / "install" / n).read_text() for n in deploy.TRUENAS_FILES}
    for name, text in files.items():
        (built / name).write_text(text)
    images = json.loads(image_list.FILE.read_text())
    digests = {n: "sha256:" + hashlib.sha256(n.encode()).hexdigest() for n in LISTED.names}
    m = manifest.build(version, "a" * 40, images, digests, {n: built / n for n in files})
    served = {"release.json": json.dumps(m), "release.json.sigstore.json": "{}", **files}
    fetched = []

    def download(url, to):
        fetched.append(url)
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text(served[url.rsplit("/", 1)[1]])

    return served, download, fetched, digests


def _start(tmp_path, served_change=None, attested=True, version="0.2.0"):
    served, download, fetched, digests = _release(tmp_path, version)
    if served_change:
        served_change(served)
    out = io.StringIO()
    report = Report("deploy", out)
    checked = []

    def verified(path, v):
        checked.append((path.name, v))
        return attested, "" if attested else "no attestation for this digest"

    m, texts = deploy.release_manifest("0.2.0", report, download, verified, tmp_path / "at")
    return m, texts, out.getvalue().splitlines(), fetched, checked, digests


def test_deploy_starts_from_the_published_release_s_attested_manifest(tmp_path):
    m, texts, lines, fetched, checked, digests = _start(tmp_path)
    base = "https://github.com/MojoKata/MoolaKata/releases/download/v0.2.0/"
    assert fetched == [base + "release.json", base + "release.json.sigstore.json",
                       *[base + n for n in deploy.TRUENAS_FILES]]  # fmt: skip
    assert checked == [("release.json", "0.2.0")]
    assert deploy.digests_of(m) == digests, "the hosts are held to the manifest's digests"
    assert set(texts) == set(deploy.TRUENAS_FILES)
    assert "ok    release.json: written by release.yml from v0.2.0 on GitHub's runners" in lines
    assert all(x.startswith(("ok", "      ")) for x in lines), lines


def test_an_unattested_manifest_stops_deploy_before_anything_else(tmp_path):
    m, _, lines, fetched, _, _ = _start(tmp_path, attested=False)
    assert m is None and len(fetched) == 2, "no other file fetched"
    assert lines == ["FAIL  release.json: the strict attestation check (do not deploy it (§11): "
                     "no attestation for this digest)"]  # fmt: skip


def test_a_manifest_of_another_version_is_refused(tmp_path):
    _, download, _, _ = _release(tmp_path, version="0.2.1")
    out = io.StringIO()
    m, _ = deploy.release_manifest("0.2.0", Report("deploy", out), download,
                                   lambda p, v: (True, ""), tmp_path / "at")  # fmt: skip
    assert m is None
    assert out.getvalue().startswith("FAIL  release.json says 0.2.1, not 0.2.0 (")


def test_a_release_file_whose_sha256_differs_is_named_and_stops_deploy(tmp_path):
    def swap(served):
        served["compose.truenas.yaml"] = served["compose.truenas.yaml"] + "# changed\n"

    m, texts, lines, *_ = _start(tmp_path, swap)
    assert m is None and "compose.truenas.yaml" not in texts
    (fail,) = [x for x in lines if x.startswith("FAIL")]
    assert fail.startswith(
        "FAIL  compose.truenas.yaml is not release.json's (compose.truenas.yaml is sha256:"
    )


def _docker(tmp_path, digests) -> tuple[deploy.Docker, io.StringIO]:
    out = io.StringIO()
    host = hosts.Host(name="box", kind="docker", address="127.0.0.1", on="x", fresh=str(tmp_path))
    m = {"images": {n: {"digest": d} for n, d in digests.items()}, "files": {}}
    return deploy.Docker(host, LISTED, "0.2.0", Report("deploy", out), m), out


def test_a_host_running_another_digest_than_the_manifest_s_fails(tmp_path, monkeypatch):
    digests = {n: "sha256:" + hashlib.sha256(n.encode()).hexdigest() for n in LISTED.names}
    d, out = _docker(tmp_path, digests)
    running = {"moolakata": digests["moolakata"], "courier": "sha256:" + "f" * 64}
    monkeypatch.setattr(d, "running", lambda project, service: running[service])
    images = {"moolakata": "moolakata", "courier": "moolakata-courier"}
    assert d.step("the published images", d.published, "p", images) is False
    assert out.getvalue().startswith(
        "FAIL  box: not the published images (courier runs sha256:ffff"
    )
    running["courier"] = digests["moolakata-courier"]
    assert d.step("the published images", d.published, "p", images) is True


def test_a_compose_file_the_host_fetched_is_held_to_the_manifest(tmp_path):
    from moolakata.dev.release import manifest

    (tmp_path / "compose.yaml").write_text("the release's\n")
    d, _ = _docker(tmp_path, {})
    d.manifest["files"]["compose.tls.yaml"] = manifest.sha256(tmp_path / "compose.yaml")
    d._same_file(deploy.folder(str(tmp_path)), "compose.tls.yaml", "compose.yaml")
    (tmp_path / "compose.yaml").write_text("another\n")
    with pytest.raises(deploy.StepFailed) as e:
        d._same_file(deploy.folder(str(tmp_path)), "compose.tls.yaml", "compose.yaml")
    assert e.value.what == "compose.tls.yaml is not release.json's"
