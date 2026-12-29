"""The lab's VM: QEMU in a container (qemu.Dockerfile), KVM, user-mode networking whose forwards
listen on this machine's loopback alone, the disks in the lab's vm/ folder, and TrueNAS installed
on them unattended by the live ISO's own installer service."""

import contextlib
import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

from ... import paths
from . import (
    ADMIN,
    ADMIN_PASSWORD,
    BOOT_GB,
    CONTAINER,
    CPUS,
    FORWARDS,
    INSTALLER_PORT,
    ISO,
    ISO_URL,
    MEMORY_MB,
    SHA_URL,
    TANK_GB,
    Lab,
)
from .nas import Rpc, RpcError

DOCKERFILE = Path(__file__).with_name("qemu.Dockerfile")
LABEL = "moolakata.truenas-lab"  # the container's label: the lab folder it was started for


def proc(*args: str, cwd: Path | None = None, capture: bool = True):
    """A local command (docker, git, coworker, TrueNAS's renderer) with the lab's own arguments,
    never input from elsewhere; its completed process."""
    return subprocess.run(args, cwd=cwd, capture_output=capture, text=True, check=False)  # noqa: S603


def run(*args: str, check: bool = True, capture: bool = True, cwd: Path | None = None) -> str:
    """A local command's output; one that fails raises, naming what it said."""
    out = proc(*args, cwd=cwd, capture=capture)
    if check and out.returncode:
        raise RuntimeError(f"{' '.join(args)}: {(out.stderr or out.stdout or '').strip()[-2000:]}")
    return (out.stdout or "").strip()


def image_tag(dockerfile: Path = DOCKERFILE) -> str:
    """The QEMU image's tag: the Dockerfile's own hash, so an edit to it is a new image."""
    return "mk-truenas-qemu:" + hashlib.sha256(dockerfile.read_bytes()).hexdigest()[:12]


def qemu_image() -> str:
    tag = image_tag()
    if not run("docker", "image", "ls", "-q", tag):
        print(f"building {tag}", flush=True)
        run("docker", "build", "-q", "-t", tag, "-f", str(DOCKERFILE), str(DOCKERFILE.parent))
    return tag


def claim_name() -> str:
    """The project's name in coworker's claims: its checkout's folder, the main one's even from a
    worktree (the one the git directory they share sits in)."""
    common = run("git", "-C", str(paths.ROOT), "rev-parse", "--path-format=absolute",
                 "--git-common-dir")  # fmt: skip
    return Path(common).parent.name


def downloads() -> Path:
    return Path(os.environ.get("COWORKER_HOME") or Path.home() / "coworker") / "downloads"


def iso() -> Path:
    """The ISO in coworker's downloads, claimed for this project (fetched first if the machine has
    none) and checked against its SHA-256 before it is used (docs/test-plan.md, "Shared ISOs")."""
    tool = str(paths.ROOT / "coworker" / "bin" / "downloads")
    path = downloads() / ISO
    if path.is_file():
        run(tool, "claim", ISO, claim_name())
    else:
        print(f"fetching {ISO} through coworker", flush=True)
        run(tool, "fetch", ISO, claim_name(), ISO_URL, SHA_URL, capture=False)
    if proc("sha256sum", "-c", "--status", f"{ISO}.sha256", cwd=path.parent).returncode:
        raise RuntimeError(f"{path} does not match its SHA-256 ({path}.sha256): not used")
    return path


def qemu_args(install: bool) -> list[str]:
    """QEMU's command line inside the container: the disks and sockets under /vm, the ISO at /iso
    when installing, each forward on 127.0.0.1 alone."""
    fwd = ",".join(f"hostfwd=tcp:127.0.0.1:{h}-:{g}" for h, g in FORWARDS.items())
    args = [
        "qemu-system-x86_64", "-name", CONTAINER, "-machine", "q35,accel=kvm", "-cpu", "host",
        "-smp", str(CPUS), "-m", str(MEMORY_MB),
        # No window, but a VGA card: without one, the ISO's boot menu never counts down.
        "-display", "none", "-vga", "std",
        "-serial", "unix:/vm/serial.sock,server,nowait",
        "-monitor", "unix:/vm/mon.sock,server,nowait",
        "-drive", "file=/vm/boot.qcow2,if=none,id=d0,format=qcow2,cache=writeback,discard=unmap",
        "-device", "virtio-blk-pci,drive=d0,serial=MKBOOT0001,bootindex=1",
        "-drive", "file=/vm/tank.qcow2,if=none,id=d1,format=qcow2,cache=writeback,discard=unmap",
        "-device", "virtio-blk-pci,drive=d1,serial=MKTANK0001",
        "-netdev", f"user,id=n0,{fwd}", "-device", "virtio-net-pci,netdev=n0",
        "-object", "rng-random,id=rng0,filename=/dev/urandom",
        "-device", "virtio-rng-pci,rng=rng0",
    ]  # fmt: skip
    if install:
        args += [
            "-drive", "file=/iso,if=none,id=cd,media=cdrom,readonly=on",
            "-device", "ide-cd,drive=cd,bus=ide.0,bootindex=0",
        ]  # fmt: skip
    return args


def docker_args(lab: Lab, image: str, iso_path: Path | None) -> list[str]:
    """The container: this user's, with /dev/kvm, on the host's network so that QEMU's forwards
    are this machine's loopback ports (it makes no interface of its own)."""
    args = [
        "docker", "run", "-d", "--name", CONTAINER, "--label", f"{LABEL}={lab.dir}",
        "--user", f"{os.getuid()}:{os.getgid()}", "--device", "/dev/kvm", "--network", "host",
        "-v", f"{lab.vm}:/vm",
    ]  # fmt: skip
    if iso_path:
        args += ["-v", f"{iso_path}:/iso:ro"]
    return [*args, image, *qemu_args(install=iso_path is not None)]


def inspect() -> dict | None:
    out = proc("docker", "inspect", CONTAINER)
    return json.loads(out.stdout)[0] if out.returncode == 0 else None


def vm_folder(info: dict) -> Path | None:
    """The folder a container mounts as /vm: where the VM it runs keeps its disks."""
    for m in info.get("Mounts", []):
        if m.get("Destination") == "/vm":
            return Path(m["Source"])
    return None


def is_running(info: dict | None) -> bool:
    return bool(info and info["State"]["Running"])


def monitor(vm_dir: Path, command: str) -> str:
    """One command to the QEMU monitor, its answer."""
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(str(vm_dir / "mon.sock"))
        s.settimeout(2)
        with contextlib.suppress(TimeoutError):
            s.recv(65536)
        s.sendall(command.encode() + b"\n")
        time.sleep(1)
        out = b""
        try:
            while chunk := s.recv(65536):
                out += chunk
        except TimeoutError:
            pass
    return out.decode(errors="replace")


def stop(vm_dir: Path, seconds: float = 300) -> None:
    """The VM shut down as a power button would (TrueNAS stops its apps and its pool), the container
    gone; killed only if it has not stopped within `seconds`."""
    info = inspect()
    if is_running(info):
        try:
            monitor(vm_dir, "system_powerdown")
        except OSError as e:
            print(f"the monitor did not answer ({e}): stopping the container", flush=True)
        end = time.monotonic() + seconds
        while is_running(inspect()) and time.monotonic() < end:
            time.sleep(3)
        if is_running(inspect()):
            print(f"still running after {seconds:.0f}s: stopping the container", flush=True)
            run("docker", "stop", "-t", "30", CONTAINER)
    if inspect():
        run("docker", "rm", CONTAINER)


def make_disks(lab: Lab, image: str) -> None:
    lab.vm.mkdir(parents=True, exist_ok=True)
    for disk, gb in zip(lab.disks, (BOOT_GB, TANK_GB), strict=True):
        if not disk.exists():
            run("docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
                "-v", f"{lab.vm}:/vm", image, "qemu-img", "create", "-q", "-f", "qcow2",
                f"/vm/{disk.name}", f"{gb}G")  # fmt: skip


def start(lab: Lab, install: bool) -> None:
    image = qemu_image()
    make_disks(lab, image)
    if inspect():
        run("docker", "rm", "-f", CONTAINER)
    run(*docker_args(lab, image, iso() if install else None))


def adopt(lab: Lab, src: Path) -> None:
    """A lab's disks moved here from `src` (a VM made before this command, or another checkout's),
    its VM stopped first if it runs from there. Moved, never copied: one VM, one set of disks."""
    src = src.resolve()
    if any(d.exists() for d in lab.disks):
        raise SystemExit(f"{lab.vm} has disks already: `down --wipe` them first, or adopt nothing")
    missing = [d.name for d in lab.disks if not (src / d.name).is_file()]
    if missing:
        raise SystemExit(f"{src} has no {', '.join(missing)}")
    info = inspect()
    if info and vm_folder(info) == src:
        print(f"stopping the VM that runs from {src}", flush=True)
        stop(src)
    elif is_running(info):
        raise SystemExit(f"{CONTAINER} runs from {vm_folder(info)}, not {src}: stop it first")
    lab.vm.mkdir(parents=True, exist_ok=True)
    for d in lab.disks:
        shutil.move(src / d.name, d)
    lab.installed.write_text(f"adopted from {src}\n")
    print(f"adopted {', '.join(d.name for d in lab.disks)} into {lab.vm}", flush=True)


def install(lab: Lab, seconds: float = 1800) -> None:
    """TrueNAS on the boot disk, by the live ISO's installer service (its JSON-RPC on port 8080):
    the 20 GB disk, the lab's admin and password; then the VM shut down, and booted from disk."""
    if lab.installed.exists():
        print("TrueNAS is installed already", flush=True)
        return
    start(lab, install=True)
    url = f"ws://127.0.0.1:{INSTALLER_PORT}/ws"
    end = time.monotonic() + 900
    while True:
        try:
            rpc = Rpc(url, timeout=seconds, seen=_progress)
            break
        except OSError as e:
            if time.monotonic() > end:
                raise RuntimeError(f"the ISO's installer did not answer at {url}: {e}") from e
            time.sleep(5)
    with rpc:
        boot = boot_disk(rpc.call("list_disks"))
        print(f"installing TrueNAS on {boot}", flush=True)
        rpc.call(
            "install",
            {
                "disks": [boot],
                "wipe_disks": [],
                "set_pmbr": False,
                "authentication": {"username": ADMIN, "password": ADMIN_PASSWORD},
            },
        )
        with contextlib.suppress(OSError, RpcError):  # the connection goes with the system
            rpc.call("shutdown")
    end = time.monotonic() + 300
    while is_running(inspect()):
        if time.monotonic() > end:
            raise RuntimeError("the installed system did not shut down within 5 minutes")
        time.sleep(3)
    run("docker", "rm", CONTAINER)
    lab.installed.write_text("installed by web/dev.sh truenas-lab install\n")
    start(lab, install=False)


def boot_disk(disks: list[dict]) -> str:
    """The boot disk among the installer's: the one of the boot disk's size (the pool's differs)."""
    found = [d["name"] for d in disks if d["size"] == BOOT_GB * 2**30]
    if len(found) != 1:
        raise RuntimeError(f"no one disk of {BOOT_GB} GiB among {disks}")
    return found[0]


def _progress(msg: dict) -> None:
    if msg.get("method") == "installation_progress":
        p = msg["params"][0]
        print(f"  {p['progress'] * 100:5.1f}% {p['message']}", flush=True)
