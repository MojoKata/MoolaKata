"""web/dev.sh truenas-lab: the TrueNAS lab's commands (the package's docstring says each)."""

import argparse
import json
import sys
from pathlib import Path

from . import API_PORT, CONTAINER, Lab, lab, vm
from .nas import Nas, RpcError


def setup(nas: Nas) -> None:
    """The pool `tank` on the disk the install left unused, and Apps on it (DEPLOY.md §4.1)."""
    if not nas.call("pool.query", [["name", "=", "tank"]]):
        try:
            unused = nas.call("disk.details")["unused"]
        except RpcError:  # a release before disk.details
            unused = nas.call("disk.get_unused")
        names = [d["name"] for d in unused]
        if len(names) != 1:
            raise SystemExit(f"expected one unused disk for the pool, found {names}")
        nas.job(
            "pool.create",
            {"name": "tank", "topology": {"data": [{"type": "STRIPE", "disks": names}]}},
        )
        print(f"made the pool tank on {names[0]}", flush=True)
    if nas.call("docker.config").get("pool") != "tank":
        nas.job("docker.update", {"pool": "tank"})
        print("Apps run on tank", flush=True)
    (pool,) = nas.call("pool.query", [["name", "=", "tank"]])
    print(f"pool tank: {pool['status']}; Apps: {nas.call('docker.status')['status']}", flush=True)


def up(the: Lab, adopt: Path | None) -> None:
    if adopt:
        vm.adopt(the, adopt)
    info = vm.inspect()
    if vm.is_running(info):
        at = vm.vm_folder(info)
        if at != the.vm:
            raise SystemExit(
                f"{CONTAINER} runs from {at}, not {the.vm}: `up --adopt {at}` moves it here"
            )
        print(f"the VM runs already, from {the.vm}", flush=True)
    elif the.installed.exists():
        vm.start(the, install=False)
        print(f"started the VM from {the.vm}", flush=True)
    else:
        vm.install(the)
    with Nas.wait(900) as nas:
        setup(nas)
    print(f"ready: https://127.0.0.1:{API_PORT} (the NAS's UI and API)", flush=True)


def status(the: Lab) -> int:
    info = vm.inspect()
    disks = {d.name: f"{d.stat().st_blocks * 512 >> 20} MiB used" for d in the.disks if d.exists()}
    print(f"lab: {the.dir}")
    print(f"disks: {json.dumps(disks) if disks else 'none'}; installed: {the.installed.exists()}")
    if not info:
        print(f"VM: no container {CONTAINER}")
        return 1
    at = vm.vm_folder(info)
    print(f"VM: {CONTAINER} {info['State']['Status']}, from {at}")
    if at != the.vm:
        print(f"   not this lab's: `up --adopt {at}` moves its disks here")
    if not vm.is_running(info):
        return 1
    try:
        with Nas(timeout=20) as nas:
            i = nas.call("system.info")
            pools = [f"{p['name']} {p['status']}" for p in nas.call("pool.query")]
            running = [f"{a['name']} {a['state']}" for a in nas.call("app.query")]
    except (OSError, RpcError) as e:
        print(f"API: not answering at https://127.0.0.1:{API_PORT} ({e})")
        return 1
    print(
        f"API: TrueNAS {i['version']}, up {i['uptime_seconds'] / 3600:.1f} h; "
        f"pools: {pools or 'none'}"
    )
    print(f"apps: {running or 'none'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="web/dev.sh truenas-lab", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("up", help="start the VM, installing TrueNAS and its pool first when new")
    u.add_argument(
        "--adopt", type=Path, metavar="DIR", help="move a lab's disks from DIR here first"
    )
    sub.add_parser("install", help="install TrueNAS on new disks, unattended")
    sub.add_parser("setup", help="the pool tank, and Apps on it")
    t = sub.add_parser("test", help="the five checks, against images built from this checkout")
    t.add_argument(
        "--only",
        type=checks_list,
        default=set(),
        metavar="N,N",
        help="these checks alone (3 and 5 run 1 first)",
    )
    t.add_argument("--no-build", action="store_true", help="the images the last test built")
    sub.add_parser("status", help="the VM, its disks and what its API says")
    d = sub.add_parser("down", help="stop the VM")
    d.add_argument("--wipe", action="store_true", help="and delete its disks")
    a = p.parse_args(argv)
    the = lab()
    if a.cmd == "up":
        up(the, a.adopt)
    elif a.cmd == "install":
        vm.install(the)
    elif a.cmd == "setup":
        with Nas.wait(900) as nas:
            setup(nas)
    elif a.cmd == "test":
        return test(the, a.only, a.no_build)
    elif a.cmd == "status":
        return status(the)
    elif a.cmd == "down":
        down(the, a.wipe)
    return 0


def test(the: Lab, only: set[int], no_build: bool) -> int:
    from .checks import Run

    run = Run(the, only)
    tarball = the.dir / "images.tar.gz"
    if not no_build or not tarball.exists():
        tarball = run.build()
    return 0 if run.run(tarball) else 1


def down(the: Lab, wipe: bool) -> None:
    info = vm.inspect()
    if info:
        at = vm.vm_folder(info) or the.vm
        if at != the.vm:
            raise SystemExit(f"{CONTAINER} runs from {at}, not this lab's {the.vm}: left alone")
        vm.stop(at)
        print("the VM is stopped", flush=True)
    if wipe:
        for f in (*the.disks, the.installed):
            f.unlink(missing_ok=True)
        print(f"deleted the disks in {the.vm}", flush=True)


def checks_list(text: str) -> set[int]:
    """`--only`'s value: check numbers, comma separated, each one of the five."""
    from .checks import CHECKS

    try:
        out = {int(n) for n in text.split(",") if n.strip()}
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"must be check numbers, comma separated: {text}"
        ) from None
    if not out or out - set(CHECKS):
        raise argparse.ArgumentTypeError(f"must be among {sorted(CHECKS)}: {text}")
    return out


if __name__ == "__main__":
    sys.exit(main())
