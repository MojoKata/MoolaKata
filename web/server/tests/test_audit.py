"""The egress audit's no-network run (requirements S17.2.1, moolakata.dev.audit): the test run
under strace in a namespace with no network, and every connect and send of every process it
starts judged by its destination, which is a Unix socket or loopback or fails the run."""

import subprocess
import sys

import pytest

from moolakata.dev import audit

V4 = '{{sa_family=AF_INET, sin_port=htons({port}), sin_addr=inet_addr("{ip}")}}'
V6 = (
    "{{sa_family=AF_INET6, sin6_port=htons({port}), sin6_flowinfo=htonl(0), "
    'inet_pton(AF_INET6, "{ip}", &sin6_addr), sin6_scope_id=0}}'
)
UNREACH = "= -1 ENETUNREACH (Network is unreachable)"
# The test's own connect, which shows the trace is of the run (tests/test_no_network.py).
CANARY = f"7 connect(3, {V4.format(port=9, ip='127.0.0.1')}, 16) {UNREACH}"


def _connect(addr: str, pid: int = 41) -> str:
    return f"{pid} connect(5, {addr}, 16) {UNREACH}"


def _judge(*lines: str) -> list[str]:
    return audit.trace_problems("\n".join([CANARY, *lines]) + "\n")


@pytest.mark.parametrize(
    "line",
    [
        _connect('{sa_family=AF_UNIX, sun_path="/run/x.sock"}'),
        _connect('{sa_family=AF_UNIX, sun_path=@"abstract"}'),
        _connect('{sa_family=AF_UNSPEC, sa_data="\\0\\0"}'),
        _connect(V4.format(port=5432, ip="127.0.0.1")),
        _connect(V4.format(port=80, ip="127.8.9.10")),
        _connect(V6.format(port=80, ip="::1")),
        _connect(V6.format(port=80, ip="::ffff:127.0.0.1")),
        '41 sendto(17, "\\0", 1, 0, NULL, 0)  = 1',
        '41 sendmsg(4, {msg_name=NULL, msg_namelen=0, msg_iov=[{iov_base="x", iov_len=1}]}, 0) = 1',
        "41 <... connect resumed>) = 0",
        "",
    ],
)
def test_a_unix_socket_loopback_or_no_destination_passes(line):
    assert _judge(line) == []


@pytest.mark.parametrize(
    ("line", "found"),
    [
        (_connect(V4.format(port=443, ip="1.1.1.1")), "41 connect to 1.1.1.1:443"),
        (_connect(V4.format(port=53, ip="10.10.10.1"), pid=9), "9 connect to 10.10.10.1:53"),
        (_connect(V6.format(port=443, ip="2606:4700::1111")), "41 connect to 2606:4700::1111:443"),
        (_connect(V6.format(port=80, ip="::ffff:1.1.1.1")), "41 connect to ::ffff:1.1.1.1:80"),
        # Loopback only by its look: 0.0.0.0 reaches this host, but is no loopback address.
        (_connect(V4.format(port=80, ip="0.0.0.0")), "41 connect to 0.0.0.0:80"),
        (_connect(V6.format(port=80, ip="::")), "41 connect to :::80"),
        (_connect(V6.format(port=80, ip="::127.0.0.1")), "41 connect to ::127.0.0.1:80"),
        (
            f'41 sendto(4, "x", 1, 0, {V4.format(port=53, ip="8.8.8.8")}, 16) {UNREACH}',
            "41 sendto to 8.8.8.8:53",
        ),
        (
            f"41 sendmsg(4, {{msg_name={V4.format(port=123, ip='9.9.9.9')}, msg_namelen=16, "
            f'msg_iov=[{{iov_base="x", iov_len=1}}], msg_iovlen=1}}, 0) {UNREACH}',
            "41 sendmsg to 9.9.9.9:123",
        ),
        (
            f"41 connect(5, {V4.format(port=443, ip='1.1.1.1')}, 16 <unfinished ...>",
            "41 connect to 1.1.1.1:443",
        ),
        (
            "41 sendto(3, {len=20, type=RTM_GETADDR}, 20, 0, {sa_family=AF_NETLINK, nl_pid=0, "
            "nl_groups=00000000}, 12) = 20",
            "41 sendto to AF_NETLINK",
        ),
        # A form the judge can't read is a call out, never a pass.
        (
            _connect('{sa_family=AF_INET, sin_port=htons(1), sin_addr="odd"}'),
            "41 connect to AF_INET",
        ),
        (_connect(V4.format(port=1, ip="1.2.3")), "41 connect to AF_INET 1.2.3:1"),
        (
            _connect("{sa_family=AF_PACKET, sll_protocol=htons(ETH_P_ALL)}"),
            "41 connect to AF_PACKET",
        ),
    ],
)
def test_any_other_destination_fails_the_run(line, found):
    assert _judge(line) == [found]


def test_each_destination_of_a_batch_send_is_judged():
    """sendmmsg sends several messages, each to its own address."""
    near, far = V4.format(port=53, ip="127.0.0.53"), V6.format(port=53, ip="2001:db8::1")
    line = (
        f"41 sendmmsg(4, [{{msg_hdr={{msg_name={near}}}}}, {{msg_hdr={{msg_name={far}}}}}], 2, 0)"
    )
    assert _judge(line) == ["41 sendmmsg to 2001:db8::1:53"]


def test_every_call_out_is_named_once_in_the_order_seen():
    far = _connect(V4.format(port=443, ip="1.1.1.1"))
    assert _judge(far, far, _connect(V4.format(port=80, ip="8.8.8.8"))) == [
        "41 connect to 1.1.1.1:443",
        "41 connect to 8.8.8.8:80",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "",
        _connect(V4.format(port=443, ip="127.0.0.1")),
        _connect(V4.format(port=9, ip="127.0.0.2")),
        f'7 sendto(3, "x", 1, 0, {V4.format(port=9, ip="127.0.0.1")}, 16) = 1',
    ],
)
def test_a_trace_without_the_tests_own_connect_is_not_of_the_run(text):
    """Empty, or another process's trace, it would pass by seeing nothing."""
    assert audit.trace_problems(text) == [
        "the trace has no connect to 127.0.0.1:9 from tests/test_no_network.py: not of its run"
    ]


def test_the_run_is_the_no_network_test_under_strace_in_a_namespace_with_no_network(tmp_path):
    trace = tmp_path / "trace.txt"
    cmd = audit.run_command("/usr/bin/strace", trace)
    assert cmd[:3] == ["unshare", "-U", "-n"]
    assert cmd[3:13] == [
        "/usr/bin/strace", "-f", "-qq", "-e", "trace=connect,sendto,sendmsg,sendmmsg",
        "-e", "signal=none", "-o", str(trace), sys.executable,
    ]  # fmt: skip
    assert cmd[13:] == ["-m", "pytest", "-q", "-m", "audit", "tests/test_no_network.py"]


class Runs:
    """subprocess.run as the run sees it: the command, and what the traced run leaves."""

    def __init__(self, trace: str | None, code: int = 0):
        self.trace, self.code, self.calls = trace, code, []

    def __call__(self, cmd, cwd):
        self.calls.append((cmd, cwd))
        if self.trace is not None:
            out = cmd[cmd.index("-o") + 1]
            with open(out, "w") as f:
                f.write(self.trace)
        return subprocess.CompletedProcess(cmd, self.code)


@pytest.fixture
def trace_at(tmp_path, monkeypatch):
    path = tmp_path / "dev" / "audit-trace.txt"
    monkeypatch.setattr(audit, "TRACE", path)
    return path


def _tools(*have: str):
    return lambda name: f"/usr/bin/{name}" if name in have else None


@pytest.mark.parametrize("missing", ["strace", "unshare"])
def test_the_run_needs_strace_and_unshare_and_says_so(missing, trace_at, capsys):
    runs = Runs(CANARY)
    have = {"strace", "unshare"} - {missing}
    assert audit.cmd_run(which=_tools(*have), run=runs) == 1
    assert runs.calls == []
    assert f"needs {missing}" in capsys.readouterr().err


def test_a_clean_run_passes_and_says_what_it_saw(trace_at, capsys):
    trace_at.parent.mkdir()
    trace_at.write_text("a trace left from before\n")
    runs = Runs(CANARY + "\n" + _connect('{sa_family=AF_UNIX, sun_path="/x"}') + "\n")
    assert audit.cmd_run(which=_tools("strace", "unshare"), run=runs) == 0
    [(cmd, cwd)] = runs.calls
    assert cmd == audit.run_command("/usr/bin/strace", trace_at)
    assert cwd == audit.paths.WEB / "server"
    assert "2 calls traced, none to an address outside" in capsys.readouterr().out


def test_a_call_out_fails_the_run_and_is_named(trace_at, capsys):
    runs = Runs(CANARY + "\n" + _connect(V4.format(port=443, ip="1.1.1.1")) + "\n")
    assert audit.cmd_run(which=_tools("strace", "unshare"), run=runs) == 1
    err = capsys.readouterr().err
    assert "reached outside with no network" in err
    assert "  41 connect to 1.1.1.1:443" in err


@pytest.mark.parametrize(("trace", "code"), [(None, 0), (CANARY, 1), (None, 1)])
def test_a_failed_test_or_a_missing_trace_fails_the_run(trace, code, trace_at, capsys):
    assert audit.cmd_run(which=_tools("strace", "unshare"), run=Runs(trace, code)) == 1
    err = capsys.readouterr().err
    assert ("no trace at" in err) == (trace is None)
    assert ("the no-network test failed" in err) == (code != 0)


def test_main_runs_each_command_by_its_name(monkeypatch):
    for name in ("scan", "accept", "check", "run"):
        monkeypatch.setattr(audit, f"cmd_{name}", lambda name=name: len(name))
    assert [audit.main(["audit", n]) for n in ("scan", "accept", "check", "run")] == [4, 6, 5, 3]
    assert audit.main(["audit"]) == 4
