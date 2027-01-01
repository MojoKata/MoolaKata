"""The TrueNAS lab's own logic, with no VM (docs/test-plan.md, "The TrueNAS lab"): its WebSocket
frames and JSON-RPC, a root command's output read back, QEMU's and Docker's command lines (every
forward on the loopback alone, the ISO only while installing), the disks adopted and wiped, the
arguments, and what it installs, made from the repository's own files: DEPLOY.md §4.2's YAML as
written, the same with no Courier (S19.5.6), the catalog app's form and its train entry."""

import io
import json
import re
import tarfile
from pathlib import Path

import pytest
import yaml

from moolakata import paths
from moolakata.dev import truenas_lab as lab
from moolakata.dev.truenas_lab import __main__ as cli
from moolakata.dev.truenas_lab import apps, checks, nas, vm, ws

DEPLOY = (paths.ROOT / "docs" / "DEPLOY.md").read_text()
# The release the install files name: compose.yaml's, which test_install holds to web/VERSION on a
# release's commit and to an earlier release between them (RELEASE.md §2), so no release moves it.
INSTALLED = re.search(
    r"ghcr\.io/mojokata/moolakata:(\d+\.\d+\.\d+)$",
    (paths.WEB / "install" / "compose.yaml").read_text(),
    re.MULTILINE,
)[1]


# The WebSocket client.


def test_the_handshake_answer_is_rfc_6455s():
    # RFC 6455 §1.3's own example.
    assert ws.accept_of("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


@pytest.mark.parametrize("size", [0, 5, 125, 126, 300, 65535, 65536, 70000])
def test_a_frame_of_each_length_form_reads_back(size):
    payload = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
    frame = ws.encode_frame(ws.TEXT, payload, b"\x01\x02\x03\x04")
    buf = io.BytesIO(frame)
    fin, opcode, got = ws.decode_frame(buf.read)
    assert (fin, opcode, got) == (True, ws.TEXT, payload)
    assert buf.read() == b""
    assert frame[1] & 0x80, "a client masks what it sends"


class FakeSock:
    def __init__(self):
        self.sent = b""

    def sendall(self, data):
        self.sent += data

    def recv(self, n):
        return b""

    def close(self):
        pass


def server_frame(opcode: int, payload: bytes, fin: bool = True) -> bytes:
    """A frame as a server sends it: unmasked."""
    return bytes([(0x80 if fin else 0) | opcode, len(payload)]) + payload


def test_a_ping_is_answered_and_a_message_in_pieces_is_joined():
    sock = FakeSock()
    frames = (
        server_frame(ws.PING, b"hi")
        + server_frame(ws.TEXT, b'{"a":', fin=False)
        + server_frame(ws.CONTINUATION, b"1}")
    )
    w = ws.WebSocket(sock, frames)
    assert w.recv_text() == '{"a":1}'
    _, opcode, payload = ws.decode_frame(io.BytesIO(sock.sent).read)
    assert (opcode, payload) == (ws.PONG, b"hi")


def test_a_close_ends_the_connection():
    w = ws.WebSocket(FakeSock(), server_frame(ws.CLOSE, b""))
    with pytest.raises(ws.WebSocketError, match="closed"):
        w.recv_text()


# JSON-RPC and the NAS.


class Peer:
    """A WebSocket whose answers are given."""

    def __init__(self, answers):
        self.answers = [json.dumps(a) for a in answers]
        self.sent = []

    def send_text(self, text):
        self.sent.append(json.loads(text))

    def recv_text(self):
        return self.answers.pop(0)


def rpc_with(answers, seen=None):
    r = object.__new__(nas.Rpc)
    r.ws = Peer(answers)
    r.ids = iter(range(1, 100))
    r.seen = seen or (lambda m: None)
    return r


def test_a_call_waits_for_its_own_answer_and_passes_notifications_on():
    seen = []
    r = rpc_with(
        [{"jsonrpc": "2.0", "method": "progress", "params": [1]}, {"id": 1, "result": [7]}],
        seen.append,
    )
    assert r.call("pool.query", [["name", "=", "tank"]]) == [7]
    assert r.ws.sent == [{"jsonrpc": "2.0", "id": 1, "method": "pool.query",
                          "params": [[["name", "=", "tank"]]]}]  # fmt: skip
    assert seen == [{"jsonrpc": "2.0", "method": "progress", "params": [1]}]


def test_an_error_answer_raises_naming_the_method():
    r = rpc_with([{"id": 1, "error": {"message": "no such pool"}}])
    with pytest.raises(nas.RpcError, match=r"pool\.query: .*no such pool"):
        r.call("pool.query")


def test_a_call_on_a_connection_the_nas_closed_is_made_again(monkeypatch):
    answers = [ws.WebSocketError("the connection closed"), [1]]

    def call(self, method, *params):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(nas.Rpc, "call", call)
    n = object.__new__(nas.Nas)
    n.ws = ws.WebSocket(FakeSock())
    connects = []
    n._connect = lambda: connects.append(1)
    assert n.call("pool.query") == [1]
    assert connects == [1]


def test_a_root_commands_output_and_exit_status_are_read_back(monkeypatch):
    calls = []
    n = object.__new__(nas.Nas)

    def call(method, *params):
        calls.append(method)
        return {"cronjob.query": [], "cronjob.create": {"id": 4}}.get(method)

    n.call = call
    n.job = lambda method, *p, seconds=0: calls.append(method)
    n.download = lambda remote: b"line one\nline two\nexit 3\n"
    assert n.root("false") == (3, "line one\nline two")
    assert calls == ["cronjob.query", "cronjob.create", "cronjob.run", "cronjob.delete"]
    assert (
        nas.wrapped("echo hi", "/o") == '( echo hi ) > /o 2>&1; echo "exit $?" >> /o; chmod 644 /o'
    )


# The VM's command lines.


def test_every_forward_listens_on_the_loopback_alone():
    args = vm.qemu_args(install=False)
    net = next(a for a in args if a.startswith("user,"))
    fwds = re.findall(r"hostfwd=tcp:([^:]*):(\d+)-:(\d+)", net)
    assert {h for h, _, _ in fwds} == {"127.0.0.1"}
    assert {int(p) for _, p, _ in fwds} == set(lab.FORWARDS)
    assert ("38443", "443") in {(p, g) for _, p, g in fwds}


def test_the_iso_is_attached_only_while_installing(tmp_path):
    the = lab.Lab(tmp_path)
    plain = vm.docker_args(the, "img", None)
    installing = vm.docker_args(the, "img", Path("/d/t.iso"))
    assert "/d/t.iso:/iso:ro" in installing and not any("/iso" in a for a in plain)
    assert "media=cdrom" in " ".join(installing) and "media=cdrom" not in " ".join(plain)
    for args in (plain, installing):
        assert args[args.index("--network") + 1] == "host"
        assert args[args.index("--device") + 1] == "/dev/kvm"
        assert f"{the.vm}:/vm" in args
        assert args[args.index("-m") + 1] == str(lab.MEMORY_MB)
        assert args[args.index("-smp") + 1] == str(lab.CPUS)


def test_the_qemu_image_is_pinned_and_tagged_by_its_dockerfile(tmp_path):
    text = vm.DOCKERFILE.read_text()
    assert re.search(r"^FROM ubuntu:24\.04@sha256:[0-9a-f]{64}$", text, re.M)
    other = tmp_path / "Dockerfile"
    other.write_text(text + "\n")
    assert vm.image_tag() != vm.image_tag(other)
    assert vm.image_tag().startswith("mk-truenas-qemu:")


def test_the_boot_disk_is_the_one_of_its_size():
    disks = [{"name": "vda", "size": 20 * 2**30}, {"name": "vdb", "size": 24 * 2**30}]
    assert vm.boot_disk(disks) == "vda"
    with pytest.raises(RuntimeError, match="no one disk"):
        vm.boot_disk([{"name": "vda", "size": 20 * 2**30}, {"name": "vdb", "size": 20 * 2**30}])


# Adopting, wiping and the arguments.


def test_a_labs_disks_are_moved_here_never_copied(tmp_path, monkeypatch):
    monkeypatch.setattr(vm, "inspect", lambda: None)
    src = tmp_path / "old"
    src.mkdir()
    for name in ("boot.qcow2", "tank.qcow2"):
        (src / name).write_text(name)
    the = lab.Lab(tmp_path / "lab")
    vm.adopt(the, src)
    assert [d.read_text() for d in the.disks] == ["boot.qcow2", "tank.qcow2"]
    assert not list(src.glob("*.qcow2"))
    assert the.installed.exists()
    with pytest.raises(SystemExit, match="has disks already"):
        vm.adopt(the, src)


def test_adopting_a_folder_with_no_disks_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(vm, "inspect", lambda: None)
    (tmp_path / "old").mkdir()
    with pytest.raises(SystemExit, match=r"has no boot\.qcow2, tank\.qcow2"):
        vm.adopt(lab.Lab(tmp_path / "lab"), tmp_path / "old")


def test_a_vm_running_from_elsewhere_is_left_alone(tmp_path, monkeypatch):
    info = {"State": {"Running": True, "Status": "running"},
            "Mounts": [{"Destination": "/vm", "Source": str(tmp_path / "other")}]}  # fmt: skip
    monkeypatch.setattr(vm, "inspect", lambda: info)
    the = lab.Lab(tmp_path / "lab")
    with pytest.raises(SystemExit, match="--adopt"):
        cli.up(the, None)
    with pytest.raises(SystemExit, match="left alone"):
        cli.down(the, wipe=True)


def test_down_wipe_deletes_the_disks(tmp_path, monkeypatch):
    monkeypatch.setattr(vm, "inspect", lambda: None)
    the = lab.Lab(tmp_path)
    the.vm.mkdir()
    for f in (*the.disks, the.installed):
        f.write_text("x")
    cli.down(the, wipe=False)
    assert all(d.exists() for d in the.disks)
    cli.down(the, wipe=True)
    assert not any(f.exists() for f in (*the.disks, the.installed))


def test_the_checks_are_chosen_by_number():
    assert cli.checks_list("1,3") == {1, 3}
    for bad in ("7", "x", "", "1,,9"):
        with pytest.raises(Exception, match="must be"):
            cli.checks_list(bad)
    with pytest.raises(SystemExit):
        cli.main(["test", "--only", "6"])
    with pytest.raises(SystemExit):
        cli.main(["nothing"])


def test_the_lab_folder_can_be_named(monkeypatch, tmp_path):
    monkeypatch.delenv("MK_TRUENAS_LAB", raising=False)
    assert lab.lab().dir == paths.WEB / ".dev" / "truenas-lab"
    monkeypatch.setenv("MK_TRUENAS_LAB", str(tmp_path))
    assert lab.lab().vm == tmp_path / "vm"


# What it installs.


def test_the_yaml_is_deploys_as_written():
    text = apps.deploy_yaml(DEPLOY)
    assert text in DEPLOY
    d = yaml.safe_load(text)
    assert {"moolakata", "courier", "permissions", "courier-permissions"} <= set(d["services"])
    assert apps.images(text) == [
        f"ghcr.io/mojokata/moolakata:{INSTALLED}",
        f"ghcr.io/mojokata/moolakata-courier:{INSTALLED}",
    ]
    assert apps.datasets(text) == [
        "tank/moolakata", "tank/moolakata/data", "tank/moolakata/backups", "tank/moolakata/courier",
    ]  # fmt: skip


def test_a_server_with_no_courier_beside_it():
    d = yaml.safe_load(apps.apart_yaml(DEPLOY))
    assert set(d["services"]) == {"permissions", "moolakata"}
    m = d["services"]["moolakata"]
    assert m["ports"] == [f"{lab.APART_PORT}:37373"]
    assert set(m["networks"]) == {"default"}
    assert m["networks"]["default"]["ipv4_address"].startswith("172.30.47.")
    assert all(v.startswith(("/mnt/tank/mkapart/", "/etc/")) for v in m["volumes"])
    assert "volumes" not in d and set(d["networks"]) == {"default"}


def test_a_courier_on_its_own_is_deploys_yaml_with_the_nas_addresses_as_its_names():
    d = yaml.safe_load(apps.courier_yaml(DEPLOY, "10.0.2.15,127.0.0.1"))
    written = yaml.safe_load((paths.WEB / "install" / "compose.courier.yaml").read_text())
    c = d["services"]["courier"]
    assert c["environment"] == {"MOOLAKATA_COURIER_NAMES": "10.0.2.15,127.0.0.1"}
    c["environment"] = written["services"]["courier"]["environment"]
    assert d == written, "DEPLOY.md §9.2's YAML, the names alone changed"
    assert c["ports"] == [f"{lab.COURIER_PORT}:37376"]
    assert checks.APART_COURIER.startswith(f"ix-{apps.COURIER_APP}-courier-")
    assert apps.COURIER_APP in apps.LAB_APPS
    with pytest.raises(ValueError, match="no YAML block"):
        apps.courier_yaml("### 9.2 Pairing\nno block\n### 9.3 Next\n```yaml\na: 1\n```", "x")


def test_the_catalog_form_names_only_its_questions():
    questions = yaml.safe_load((apps.CATALOG_APP / "questions.yaml").read_text())
    asked = {q["variable"] for q in questions["questions"]}
    for host_network in (False, True):
        values = apps.catalog_values(host_network)
        assert set(values) <= asked
        assert values["network"]["host_network"] is host_network
        assert values["network"]["web_port"]["port_number"] == lab.CATALOG_PORT


def test_the_train_entry_holds_the_app_its_versions_and_its_catalog_lines():
    data = apps.train_entry(apps.CATALOG_APP)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        names = t.getnames()
        ours = json.load(t.extractfile("ours.json"))
        versions = json.load(t.extractfile("trains/community/moolakata/app_versions.json"))
    meta = yaml.safe_load((apps.CATALOG_APP / "app.yaml").read_text())
    top = f"trains/community/moolakata/{meta['version']}"
    assert f"{top}/app.yaml" in names and f"{top}/templates/docker-compose.yaml" in names
    assert "trains/community/moolakata/item.yaml" in names
    assert not [n for n in names if "test_values" in n or n == f"{top}/item.yaml"]
    assert ours["community"]["moolakata"]["latest_version"] == meta["version"]
    assert versions[meta["version"]]["location"].endswith(top)


def test_both_images_are_tagged_under_every_name_the_install_files_give():
    run = object.__new__(checks.Run)
    names = run.names()
    assert names["server"] == [f"ghcr.io/mojokata/moolakata:{INSTALLED}"]
    assert names["courier"] == [f"ghcr.io/mojokata/moolakata-courier:{INSTALLED}"]


def test_the_cleanup_removes_what_an_earlier_lab_ran_by_hand():
    """A container an earlier lab ran with `docker run` (the Courier on its own, `mk-courier-apart`,
    which held port 37376) is no app, so deleting the lab's apps leaves it: the cleanup removes
    every `mk-` container and volume as well, before the apps are installed again."""
    run = object.__new__(checks.Run)
    sent, logged = [], []
    run.nas = type("N", (), {"call": lambda self, *a: [], "job": lambda self, *a: None})()
    run.sh = lambda command, seconds=900, ok=True: sent.append(command) or ""
    run.log = logged.append
    run.clean()
    (command,) = sent
    assert "docker ps -aq --filter name=^mk-" in command and "docker rm -f" in command
    assert "docker volume ls -q --filter name=^mk-" in command
    assert command.index("name=^mk-") < command.index("iptables")
