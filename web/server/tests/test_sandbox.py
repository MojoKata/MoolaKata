"""What the reader's worker gives up (requirements S9.8.4.2), its parts judged in the test's own
process: the C library it reaches the kernel through, the seccomp program it installs, and the
Landlock version it reads. The sandboxed process itself is tested in test_reading."""

import ctypes
import ctypes.util
import errno
import mmap
import os
import resource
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
        sandbox._prctl(-1, 0)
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


def test_a_prctl_reaches_the_kernel_with_its_pointer_whole_and_its_unused_arguments_zero():
    """prctl's five arguments as the kernel reads them: the option, its argument, a pointer
    whole (64 bits) and the last two zero, which some options insist on. Clearing the ambient
    capabilities (none in a test's process) refuses any but zero in the rest, and is taken; a
    seccomp filter of no instructions is refused for its length (EINVAL), read through its
    pointer, never as a missing one (EFAULT), and installs nothing. A refusal raises the
    kernel's errno and its words."""
    pr_cap_ambient, clear_all = 47, 4
    assert sandbox._prctl(pr_cap_ambient, clear_all) is None

    class Fprog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]

    # In a mapping of its own, so the pointer is past 32 bits, as the kernel's view of a
    # pointer cut short would differ.
    page = mmap.mmap(-1, mmap.PAGESIZE)
    empty = Fprog.from_buffer(page)
    assert ctypes.addressof(empty) >= 1 << 32
    with pytest.raises(OSError) as e:
        sandbox._prctl(sandbox.PR_SET_SECCOMP, sandbox.SECCOMP_MODE_FILTER, ctypes.addressof(empty))
    assert (e.value.errno, e.value.strerror) == (errno.EINVAL, os.strerror(errno.EINVAL))
    del empty
    page.close()


def _libc(monkeypatch, refuse: int = 0) -> list[tuple]:
    """The C library stood in for: each prctl as the kernel would be given it, answered 0, or
    refused with the errno `refuse`."""
    calls = []

    def prctl(*args):
        calls.append(args)
        if refuse:
            ctypes.set_errno(refuse)
            return -1
        return 0

    monkeypatch.setattr(ctypes, "CDLL", lambda name, **kw: SimpleNamespace(prctl=prctl))
    return calls


def test_the_server_gives_up_core_dumps_and_its_memory_to_its_account(monkeypatch):
    """S9.8.4.2 (3): no core dump at all, its hard limit too, and the server non-dumpable, so
    no other process of its account can read its memory; told when the kernel refuses, and off
    Linux nothing is done."""
    limits = []
    monkeypatch.setattr(resource, "setrlimit", lambda which, both: limits.append((which, both)))
    calls = _libc(monkeypatch)
    assert sandbox.not_dumpable() is True
    assert limits == [(resource.RLIMIT_CORE, (0, 0))]
    assert calls == [(sandbox.PR_SET_DUMPABLE, 0, None, 0, 0)]
    _libc(monkeypatch, refuse=errno.EPERM)
    assert sandbox.not_dumpable() is False
    monkeypatch.setattr(sandbox, "sys", SimpleNamespace(platform="darwin"))
    limits.clear()
    assert sandbox.not_dumpable() is False
    assert limits == []


class _Fprog(ctypes.Structure):
    """A seccomp program as the kernel reads it: its length in instructions, and where."""

    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]


def _seccomp_libc(monkeypatch, refuse: int = 0) -> list[tuple]:
    """The C library stood in for, so the test's own process installs no filter: each prctl
    as the kernel would be given it, a seccomp one with the program its pointer points at,
    read during the call; answered 0, or refused with the errno `refuse`."""
    calls = []

    def prctl(option, arg, ptr, a4, a5):
        if option == sandbox.PR_SET_SECCOMP and isinstance(ptr, int):
            prog = _Fprog.from_address(ptr)
            ptr = ctypes.string_at(prog.filter, prog.len * 8) if prog.filter else None
        calls.append((option, arg, ptr, a4, a5))
        if refuse:
            ctypes.set_errno(refuse)
            return -1
        return 0

    monkeypatch.setattr(ctypes, "CDLL", lambda name, **kw: SimpleNamespace(prctl=prctl))
    return calls


@pytest.mark.parametrize("name", ["x86_64", "aarch64"])
def test_the_worker_installs_its_machines_filter_for_itself_for_good(monkeypatch, name):
    """S9.8.4.2 (2): on the machine it runs on, the worker sets no-new-privileges, which a
    filter needs and which nothing it starts can lift, then installs the seccomp program for
    that machine and its own process id, whole; told when the kernel refuses either."""
    import platform

    monkeypatch.setattr(platform, "machine", lambda: name)
    calls = _seccomp_libc(monkeypatch)
    assert sandbox.no_network() is True
    program = sandbox._filter(sandbox.ARCHES[name], os.getpid())
    assert calls == [
        (sandbox.PR_SET_NO_NEW_PRIVS, 1, None, 0, 0),
        (sandbox.PR_SET_SECCOMP, sandbox.SECCOMP_MODE_FILTER, program, 0, 0),
    ]
    _seccomp_libc(monkeypatch, refuse=errno.EINVAL)
    assert sandbox.no_network() is False


def test_no_filter_off_linux_or_on_a_machine_it_has_none_for(monkeypatch):
    """S9.8.4.2: the filter is Linux's, for the machines `ARCHES` knows; elsewhere nothing is
    installed and the worker is told so."""
    import platform

    calls = _seccomp_libc(monkeypatch)
    monkeypatch.setattr(platform, "machine", lambda: "riscv64")
    assert sandbox.no_network() is False
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(sandbox, "sys", SimpleNamespace(platform="darwin"))
    assert sandbox.no_network() is False
    assert calls == []


def _raw(arg, size: int = 0):
    """An argument as the kernel would read it: a pointer's bytes, else the number."""
    if isinstance(arg, ctypes.c_char_p):
        address = ctypes.cast(arg, ctypes.c_void_p).value
        return ctypes.string_at(address, size) if address else None
    return getattr(arg, "value", arg)


class _Landlock:
    """The kernel's Landlock calls stood in for, through the C library, so the test's own
    process gives up nothing: its version is `abi`; a ruleset is a real descriptor (of
    /dev/null, so closing it is closing it) unless `refuse` makes it -1; each rule is read as
    the kernel reads it, its descriptor named by the path it was opened on."""

    def __init__(self, monkeypatch, abi: int = 1, refuse: bool = False, held: bool = True):
        self.abi, self.refuse, self.held = abi, refuse, held
        self.calls: list[tuple] = []
        self.ruleset: int | None = None
        # Functions, as the C library's are: the code sets their argument and result types.
        lib = SimpleNamespace(syscall=lambda *a: self.syscall(*a), prctl=lambda *a: self.prctl(*a))
        monkeypatch.setattr(ctypes, "CDLL", lambda name, **kw: lib)

    def prctl(self, *args):
        self.calls.append(("prctl", *args))
        return 0

    def _fd(self, arg):
        v = _raw(arg)
        return "ruleset" if v is not None and v == self.ruleset else v

    def syscall(self, nr, *args):
        nr = nr.value
        if nr == sandbox.LANDLOCK_CREATE_RULESET:
            if len(args) == 3 and args[0] is None and _raw(args[2]) == 1:
                return self.abi
            size = _raw(args[1]) if len(args) > 1 else 0
            self.calls.append(("ruleset", _raw(args[0], size or 0), *map(_raw, args[1:])))
            if self.refuse:
                return -1
            self.ruleset = os.open(os.devnull, os.O_RDONLY | os.O_CLOEXEC)
            return self.ruleset
        if nr == sandbox.LANDLOCK_ADD_RULE:
            fd, kind, rule, *rest = (*args, None, None, None, None)[:4]
            raw = _raw(rule, 12)
            allowed, path = raw, None
            if isinstance(raw, bytes):
                allowed, pfd = struct.unpack("=Qi", raw)
                path = os.readlink(f"/proc/self/fd/{pfd}")
            self.calls.append(("rule", self._fd(fd), _raw(kind), allowed, path, *map(_raw, rest)))
            return 0
        self.calls.append(("restrict", nr, *map(self._fd, args)))
        return 0 if self.held else -1


def test_the_worker_reads_only_beneath_its_roots_and_never_its_data_directory(
    monkeypatch, tmp_path
):
    """S9.8.4.2 (2): on a kernel with Landlock (its first version or later) the worker makes a
    ruleset handling every right of the first version; each root is readable beneath (a file:
    read and run, never listed), each writable one writable too; a root that is the data
    directory, or holds it, is left out, and so is one that can't be opened, the rest still
    taken in order. A root it may run through but not list is still opened, by its path alone.
    Then no-new-privileges, and the ruleset is put on the process for good."""
    for name in ("usr", "home/data", "locked", "opt", "dev"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "hosts").write_text("")
    data = tmp_path / "home" / "data"
    roots = [tmp_path / n for n in ("usr", "home", "gone", "hosts", "home/data", "locked", "opt")]
    kernel = _Landlock(monkeypatch)
    (tmp_path / "locked").chmod(0o111)
    try:
        assert sandbox.read_only(roots, [tmp_path / "dev"], refuse=data) is True
    finally:
        (tmp_path / "locked").chmod(0o755)
    read, write = sandbox.READ, sandbox.FS_WRITE_FILE
    beneath = sandbox.LANDLOCK_RULE_PATH_BENEATH
    assert kernel.calls == [
        ("ruleset", struct.pack("Q", sandbox.FS_ALL_V1), 8, 0),
        ("rule", "ruleset", beneath, read, str(tmp_path / "usr"), 0),
        ("rule", "ruleset", beneath, sandbox.FS_EXECUTE | sandbox.FS_READ_FILE,
         str(tmp_path / "hosts"), 0),
        ("rule", "ruleset", beneath, read, str(tmp_path / "locked"), 0),
        ("rule", "ruleset", beneath, read, str(tmp_path / "opt"), 0),
        ("rule", "ruleset", beneath, read | write, str(tmp_path / "dev"), 0),
        ("prctl", sandbox.PR_SET_NO_NEW_PRIVS, 1, None, 0, 0),
        ("restrict", sandbox.LANDLOCK_RESTRICT_SELF, "ruleset", 0),
    ]  # fmt: skip
    with pytest.raises(OSError):
        os.fstat(kernel.ruleset)  # closed once put on


def test_without_landlock_or_a_ruleset_the_worker_is_told_it_has_none(monkeypatch, tmp_path):
    """S9.8.4.2: a kernel without Landlock, or one refusing the ruleset, leaves the worker
    reading as it did, and says so; nothing more is asked of it."""
    kernel = _Landlock(monkeypatch, abi=0)
    assert sandbox.read_only([tmp_path]) is False
    assert kernel.calls == []
    kernel = _Landlock(monkeypatch, refuse=True)
    assert sandbox.read_only([tmp_path]) is False
    assert [c[0] for c in kernel.calls] == ["ruleset"]


def test_a_refused_restriction_is_told_and_the_ruleset_still_closed(monkeypatch, tmp_path):
    """S9.8.4.2: when the kernel won't put the ruleset on, the worker is told so."""
    kernel = _Landlock(monkeypatch, held=False)
    assert sandbox.read_only([tmp_path]) is False
    assert [c[0] for c in kernel.calls] == ["ruleset", "rule", "prctl", "restrict"]
    with pytest.raises(OSError):
        os.fstat(kernel.ruleset)
