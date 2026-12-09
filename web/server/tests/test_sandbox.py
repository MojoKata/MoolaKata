"""What the reader's worker gives up (requirements S9.8.4.2), its parts judged in the test's own
process: the C library it reaches the kernel through, the seccomp program it installs, and the
Landlock version it reads. The sandboxed process itself is tested in test_reading."""

import ctypes
import ctypes.util
import errno
import struct
from types import SimpleNamespace

import pytest

from moolakata import sandbox

DENY = sandbox.SECCOMP_RET_ERRNO | errno.EPERM
ALLOW = sandbox.SECCOMP_RET_ALLOW
LD, JEQ, JGE, RET = 0x20, 0x15, 0x35, 0x06


def judged(program: bytes, arch: int, nr: int, arg0: int = 0) -> int:
    """What a classic BPF seccomp `program` returns for one call. A load or a return ignores
    its jump offsets, as the kernel does."""
    data = struct.pack("<iIQQ", nr, arch, 0, arg0)
    code = [struct.unpack("HBBI", program[i : i + 8]) for i in range(0, len(program), 8)]
    pc, acc = 0, 0
    while True:
        assert 0 <= pc < len(code), f"jumped out of the program to {pc}"
        op, jt, jf, k = code[pc]
        if op in (JEQ, JGE):
            hit = acc == k if op == JEQ else acc >= k
            pc += jt if hit else jf
        else:
            if op == LD:  # a word of the call's data
                acc = struct.unpack_from("<I", data, k)[0]
            elif op == RET:
                return k
            else:
                raise AssertionError(f"instruction {op:#x}")
        pc += 1


@pytest.mark.parametrize("name", ["x86_64", "aarch64"])
@pytest.mark.parametrize("pid", [77, 41, 198], ids=["pid 77", "pid 41", "pid 198"])
def test_every_refused_call_is_refused_and_a_signal_reaches_only_the_process_itself(name, pid):
    """S9.8.4.2: each refused call is refused whatever its arguments and whatever the process's
    id (one equal to a refused call's number included); each call that sends a signal is
    allowed to the process itself alone; any other call is allowed; and on another
    architecture, every call is refused."""
    machine = sandbox.ARCHES[name]
    program, arch = sandbox._filter(machine, pid), machine["arch"]
    for nr in machine["refused"]:
        assert judged(program, arch, nr) == DENY, nr
        assert judged(program, arch, nr, pid) == DENY, nr
    for nr in machine["own"]:
        assert judged(program, arch, nr, pid) == ALLOW, nr
        assert judged(program, arch, nr, pid + 1) == DENY, nr
    for nr in (0, 1, 3, pid):  # read, write, close, and the process's id as a number
        if nr not in machine["refused"] + machine["own"]:
            assert judged(program, arch, nr) == ALLOW, nr
    assert judged(program, 0x40000003, 0) == DENY, "another architecture's read"


def test_the_c_library_is_the_one_the_system_names_else_libc_so_6(monkeypatch):
    """The kernel is reached through the C library the system names for "c" (musl's, say),
    and through glibc's usual name where none is named."""
    loaded = []
    monkeypatch.setattr(ctypes, "CDLL", lambda name, **kw: loaded.append(name))
    named = {"c": "libc.musl-x86_64.so.1"}
    monkeypatch.setattr(ctypes.util, "find_library", named.get)
    sandbox._libc()
    monkeypatch.setattr(ctypes.util, "find_library", lambda name: None)
    sandbox._libc()
    assert loaded == ["libc.musl-x86_64.so.1", "libc.so.6"]


def test_a_refused_prctl_raises_the_kernel_s_reason():
    """A call the kernel refuses raises its errno, never a bare failure."""
    ctypes.set_errno(0)
    with pytest.raises(OSError) as e:
        sandbox._prctl(-1)
    assert e.value.errno == errno.EINVAL


@pytest.mark.parametrize(("answer", "abi"), [(-1, 0), (0, 0), (1, 1), (4, 4)])
def test_landlock_s_version_is_the_kernel_s_answer_and_0_for_none(monkeypatch, answer, abi):
    """S9.8.4.2: Landlock's version is what the kernel answers, its first version (1)
    included; a refusal (-1, a kernel without Landlock) is 0."""
    libc = SimpleNamespace(syscall=lambda *args: answer)
    monkeypatch.setattr(ctypes, "CDLL", lambda name, **kw: libc)
    assert sandbox.landlock_abi() == abi


def test_no_landlock_off_linux(monkeypatch):
    """Landlock is Linux's: elsewhere its version is 0, and the worker runs without it."""
    monkeypatch.setattr(sandbox, "sys", SimpleNamespace(platform="darwin"))
    assert sandbox.landlock_abi() == 0
