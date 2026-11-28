"""The egress audit's no-network run (requirements S17.2.1, moolakata.dev.audit): the test run
under strace in a namespace with no network, and every connect and send of every process it
starts judged by its destination, which is a Unix socket or loopback or fails the run."""

import datetime as dt
import json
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


# The scan (S17.2.1): what each installed package and vendored library names, by host, with
# the URLs that name documentation left out by exact host and path.


def _names(tmp_path, text: str) -> tuple[set[str], bool]:
    f = tmp_path / "lib.py"
    f.write_bytes(text.encode())
    return audit._scan_file(f)


@pytest.mark.parametrize(
    "url",
    [
        "https://api.github.com/repos/o/r/releases/latest",
        "https://raw.githubusercontent.com/o/r/main/model.onnx",
        "https://objects.githubusercontent.com/github-production-release-asset/1",
        "https://token.actions.githubusercontent.com",
        "https://github.com/o/r/releases/download/v1.0/model.onnx",
        "https://github.com/o/r/archive/refs/tags/v1.tar.gz",
        "https://github.com/o/r/raw/main/x.bin",
        "https://github.com/o/r/blob/main/x.bin?raw=true",
        "https://github.com/login/oauth/access_token",
        "https://github.com/login/oauth",
        "https://github.com/Login/oauth",
        "https://www.python.org/ftp/python/3.14.0/Python-3.14.0.tgz",
        "https://docs.python.org/3/archives/python-3.14-docs-html.zip",
        "https://zlib.net/zlib-1.3.tar.gz",
        "https://www.sqlite.org/2024/sqlite-autoconf-3450000.tar.gz",
        "https://www.openssl.org/source/openssl-3.0.15.tar.gz?x=1",
        "https://unicode.org/Public/UNIDATA/UnicodeData.txt",
        "https://gist.githubusercontent.com/u/0123abcd/raw/x.py",
        "https://gist.github.com/u/0123abcd/raw/x.py",
        "https://pypi.org/pypi/rapidocr/json",
        "https://pypi.org/simple/",
        "https://test.pypi.org/simple/",
        "https://storage.googleapis.com/models/x.tar.gz",
        "https://www.googleapis.com/auth/cloud-platform",
        "https://fonts.googleapis.com/css?family=Roboto",
        "https://accounts.google.com/o/oauth2/token",
        "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js",
        "https://cdnjs.cloudflare.com/ajax/libs/firacode/6.2.0/woff/FiraCode-Bold.woff",
        "https://unpkg.com/preact@10",
        "https://registry.npmjs.org/preact",
        "https://data.iana.org/TLD/tlds-alpha-by-domain.txt",
        "https://download.savannah.gnu.org/releases/freetype/",
        "https://downloads.sourceforge.net/project/x/x.tar.gz",
        "https://gitlab.com/o/r/-/archive/v1/r.tar.gz",
        "https://nodejs.org/dist/v20.0.0/node.tar.gz",
        "http://update.vendor.com:8080/check",
        "https://docs.python.org.evil.com/x",
        "https://notreadthedocs.io/x",
    ],
)
def test_an_api_or_download_url_is_a_finding(url, tmp_path):
    host = url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0]
    assert _names(tmp_path, f'X = "{url}"\n') == ({host}, False)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com",
        "https://github.com/",
        "https://github.com/o",
        "https://github.com/o/r",
        "https://github.com/o/r.git",
        "https://github.com/o/r#readme",
        "https://github.com/o/r/issues/1",
        "https://github.com/o/r/pull/2#issuecomment-3",
        "https://github.com/o/r/blob/main/src/x.py#L1-L9",
        "https://github.com/o/r/tree/v1.0",
        "https://github.com/o/r/releases/tag/v1.0",
        "https://github.com/o/r/wiki/Syntax",
        "https://gist.github.com/u/0123abcd",
        "https://pypi.org/project/segno/",
        "https://docs.python.org/3/library/ssl.html",
        "https://www.w3.org/TR/xml/",
        "https://datatracker.ietf.org/doc/html/rfc9110",
        "https://www.sqlite.org/datatype3.html#affinity",
        "https://www.openssl.org/docs/man3.0/man3/SSL_get_error.html",
        "https://www.python.org/downloads/",
        "https://docs.python.org/3/library/ssl.html.",
        "https://www.iana.org/assignments/special-use-domain-names/special-use-domain-names.txt",
        "https://bugzilla.mozilla.org/show_bug.cgi?id=169091",
        "https://zlib.net",
        "https://www.unicode.org/reports/tr44/#Property_Values",
        "https://www.apache.org/licenses/LICENSE-2.0.txt",
        "https://www.rfc-editor.org/rfc/rfc9110.txt",
        "https://urllib3.readthedocs.io/en/stable/",
        "https://example.com/x",
        "https://prod.example.com/x",
        "https://ofx.umb.example/ofx",
        "https://money.parents.test",
    ],
)
def test_a_url_naming_documentation_is_noise(url, tmp_path):
    assert _names(tmp_path, f'X = "{url}"\n') == (set(), False)


def test_a_binary_s_url_ends_where_its_bytes_do(tmp_path):
    """In a shared library a URL runs into the next string: its path ends at the NUL."""
    f = tmp_path / "lib.so"
    f.write_bytes(
        b"\x00https://github.com/o/r/issues/1\x00\x00static\x00https://cdn.vendor.io/a\xff\x00"
    )
    assert audit._scan_file(f) == ({"cdn.vendor.io"}, False)


def test_telemetry_words_are_named_and_an_unreadable_file_names_nothing(tmp_path):
    assert _names(tmp_path, "send_TELEMETRY()\n") == (set(), True)
    assert audit._scan_file(tmp_path / "gone.py") == (set(), False)


LOCK = """
[[package]]
name = "moolakata"
dependencies = [{ name = "shipped" }, { name = "ghost" }]

[[package]]
name = "shipped"
dependencies = [{ name = "deep" }, { name = "shipped" }]
optional-dependencies = { fast = [{ name = "extra" }] }

[[package]]
name = "deep"

[[package]]
name = "extra"

[[package]]
name = "devtool"
"""


class Dist:
    """An installed distribution as importlib.metadata gives it: a name and its files."""

    def __init__(self, root, name, files):
        self.root, self.metadata, self.files = root, {"Name": name}, files

    def locate_file(self, f):
        if f == "odd":
            raise ValueError(f)
        return self.root / f


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """A lock, a site-packages of fake distributions and a vendored library, nothing real."""
    site = tmp_path / "site"
    files = {
        "shipped/api.py": 'URL = "https://api.vendor.io/v1/check"\nDOC = "https://docs.python.org/3/"\n',
        "shipped/_native.so": b"\x00https://dl.vendor.io/model.bin\x00crash_report\x00",
        "shipped/data.json": '{"home": "https://github.com/o/shipped"}',
        "shipped/logo.png": "https://not.scanned.io/x",
        "shipped/tests/test_x.py": "https://not.scanned.io/x",
        "devtool/cli.py": 'U = "https://pypi.org/pypi/devtool/json"  # check_for_update\n',
        "quiet/x.py": "nothing here\n",
    }
    for rel, body in files.items():
        p = site / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body if isinstance(body, bytes) else body.encode())
    dists = [
        Dist(site, "Shipped", [f for f in files if f.startswith("shipped/")] + ["odd", "gone.py"]),
        Dist(site, "devtool", ["devtool/cli.py"]),
        Dist(site, "quiet", ["quiet/x.py"]),
        Dist(site, None, ["shipped/api.py"]),
        Dist(site, "nofiles", None),
    ]
    monkeypatch.setattr(audit.metadata, "distributions", lambda: dists)
    vendor = tmp_path / "vendor"
    for rel, body in {
        "lib/lib.js": 'fetch("https://cdn.vendor.io/lib.js");send("analytics")',
        "lib/LICENSE": "https://opensource.org/licenses/MIT",
        "lib/sub/map.mjs": "https://tiles.vendor.io/{z}",
        "lib/icon.svg": "https://not.scanned.io/x",
        "lib/__pycache__/x": "https://not.scanned.io/x",
        "plain/x.js": "nothing",
    }.items():
        p = vendor / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    manifest = vendor / "manifest.json"
    packages = {"lib": {"dir": "lib"}, "plain": {}, "missing": {}}
    manifest.write_text(json.dumps({"packages": packages}))
    (tmp_path / "uv.lock").write_text(LOCK)
    monkeypatch.setattr(audit, "MANIFEST", manifest)
    monkeypatch.setattr(audit, "LOCK", tmp_path / "uv.lock")
    monkeypatch.setattr(audit, "AUDIT", tmp_path / "audit.json")
    monkeypatch.setattr(audit.paths, "ROOT", tmp_path)
    return tmp_path


FOUND = {
    "devtool": {"hosts": ["pypi.org"], "words": ["cli.py"], "inImage": False},
    "npm:lib": {
        "hosts": ["cdn.vendor.io", "tiles.vendor.io"],
        "words": ["lib.js"],
        "inImage": True,
    },
    "shipped": {
        "hosts": ["api.vendor.io", "dl.vendor.io"],
        "words": ["_native.so"],
        "inImage": True,
    },
}


def test_the_image_carries_what_the_lock_reaches_from_the_project(installed):
    assert audit.production() == {"shipped", "deep", "extra"}


def test_the_scan_names_each_package_s_hosts_and_telemetry_words(installed):
    assert audit.scan() == FOUND


def test_a_scan_with_no_vendored_libraries_names_the_wheels_only(installed):
    audit.MANIFEST.unlink()
    assert audit.scan() == {k: v for k, v in FOUND.items() if not k.startswith("npm:")}


def test_the_scan_says_what_is_new_since_the_register_accepted(installed, capsys):
    accepted = {
        "shipped": {"hosts": ["api.vendor.io"], "words": ["_native.so"]},
        "npm:lib": FOUND["npm:lib"],
        "dropped": {"hosts": ["old.vendor.io"], "words": []},
    }
    audit.AUDIT.write_text(json.dumps({"findings": accepted}))
    assert audit.main(["audit", "scan"]) == 1
    out = capsys.readouterr().out
    assert out.startswith(
        "New since the register last accepted (docs/dependencies.md; then `accept`):\n"
        "  devtool (dev only): pypi.org, words in cli.py\n"
        "  shipped: dl.vendor.io\n"
        "  dropped: gone\n"
    )
    assert "2 packages in the image name a host or a telemetry word (1 more are dev only)" in out
    assert "  shipped: api.vendor.io, dl.vendor.io  [words: _native.so]\n" in out
    assert "  npm:lib: cdn.vendor.io, tiles.vendor.io  [words: lib.js]\n" in out


def test_accept_records_the_scan_and_the_hashes_and_keeps_the_rest(installed, capsys):
    audit.AUDIT.write_text(json.dumps({"base": {"digest": "sha256:x"}}))
    assert audit.main(["audit", "accept"]) == 0
    rec = json.loads(audit.AUDIT.read_text())
    assert rec["findings"] == FOUND
    assert rec["base"] == {"digest": "sha256:x"}
    assert rec["hashes"] == audit.hashes()
    assert rec["auditedAt"] == dt.date.today().isoformat()
    assert capsys.readouterr().out == "recorded in audit.json\n"
    # What it accepted is what the scan then finds nothing new against.
    assert audit.main(["audit", "scan"]) == 0
    assert capsys.readouterr().out.startswith("Nothing new since the register last accepted.\n")


@pytest.mark.parametrize("changed", [None, "uv.lock", "manifest.json"])
def test_check_fails_once_the_lock_or_the_manifest_moved_since_the_audit(
    installed, changed, capsys
):
    audit.AUDIT.write_text(json.dumps({"hashes": audit.hashes()}))
    if changed:
        f = audit.LOCK if changed == "uv.lock" else audit.MANIFEST
        f.write_text(f.read_text() + "\n")
    assert audit.main(["audit", "check"]) == (1 if changed else 0)
    err = capsys.readouterr().err
    assert (f"{changed} changed since the dependency register was audited" in err) == bool(changed)


@pytest.mark.parametrize("text", [None, "not json"])
def test_a_missing_or_unreadable_record_is_empty(installed, text):
    if text is not None:
        audit.AUDIT.write_text(text)
    assert audit.record() == {}
