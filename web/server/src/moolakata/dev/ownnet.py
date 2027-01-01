"""A browser test run in a network namespace of its own (requirements S17.5.8).

Chromium fails the requests it has in flight, to 127.0.0.1 too, with `net::ERR_NETWORK_CHANGED`
whenever the machine's network interfaces change: another session's container or VM starting or
stopping on a shared machine. A page then misses a fetch, or a module its screen imports, and the
test fails on nothing of its own. In a namespace of its own, with only its loopback, a run sees
no such change: the session's first process runs itself again there, the servers it starts and
Chromium with it, where the machine lets a user make one (a user namespace, then a network one,
`unshare -rn`). Where it does not (some CI hosts), the run goes on as it is.

Only a session that runs browser tests is moved: a server test that reaches a name outside
would find none in the namespace."""

import os
import re
import shutil
import subprocess
import sys

# Set in the namespace: the run is there, or was not moved; its workers and servers inherit it.
MARK = "MK_OWN_NET"
# Loopback up (as the namespace's root), then the run itself, as it was started, as the user
# again, holding no capability: a file it may not read stays so.
_ENTER = 'ip link set lo up && exec unshare --user --map-user="$0" --map-group="$1" "${@:2}"'


def wanted(args: list[str], markexpr: str) -> bool:
    """Whether the session runs browser tests: its marker expression asks for them, or a file
    it names holds them."""
    if re.search(r"(?<!not )\bbrowser\b", markexpr or ""):
        return True
    for a in args:
        path = a.split("::", 1)[0]
        if path.endswith(".py") and os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                if "mark.browser" in f.read():
                    return True
    return False


def possible() -> bool:
    """Whether this machine lets the user make a network namespace and bring its loopback up."""
    if not (shutil.which("unshare") and shutil.which("ip")):
        return False
    probe = ["unshare", "-rn", "bash", "-c", _ENTER, str(os.getuid()), str(os.getgid()), "true"]
    return subprocess.run(probe, capture_output=True, timeout=30).returncode == 0  # noqa: S603


def enter(config, always: bool = False) -> None:
    """Run this session again in a namespace of its own, once, when it runs browser tests
    (`always`: every test of the folder drives a page, the ui-kit's) and the machine allows it
    (pytest_configure of the session's first process)."""
    if os.environ.get(MARK) or hasattr(config, "workerinput"):
        return
    os.environ[MARK] = "outside"
    if not (always or wanted(list(config.args), config.option.markexpr)) or not possible():
        return
    os.environ[MARK] = "own"
    # Before the run starts again: its output back on the terminal, not in the capture's files.
    capture = config.pluginmanager.getplugin("capturemanager")
    if capture is not None:
        capture.stop_global_capturing()
    sys.stdout.flush()
    sys.stderr.flush()
    ids = [str(os.getuid()), str(os.getgid())]
    unshare = shutil.which("unshare") or "unshare"
    argv = [unshare, "-rn", "bash", "-c", _ENTER, *ids, sys.executable, *sys.orig_argv[1:]]
    os.execv(unshare, argv)  # noqa: S606 - the run itself, as it was started
