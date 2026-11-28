"""The egress audit (requirements S17.2.1, docs/dependencies.md): every change to the Python
lock or the vendor manifest is followed by a scan of what the installed wheels and the
vendored files could reach (URLs and the words of telemetry and update checks), diffed
against what the register last accepted, and by a run of the server with no network
(tests/test_no_network.py under `unshare -U -n`), traced by strace through every process it
starts. `web/audit.json` records what was accepted and the hashes of the files it was audited
against; `web/check` only checks those still match, which costs nothing.

    python -m moolakata.dev.audit scan      what each package could reach, and what is new
    python -m moolakata.dev.audit accept    record the scan and the files' hashes as audited
    python -m moolakata.dev.audit check     the hashes still match (what web/check runs)
    python -m moolakata.dev.audit run       the no-network run, traced and judged
"""

import hashlib
import ipaddress
import json
import re
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from .. import paths

AUDIT = paths.WEB / "audit.json"
LOCK = paths.WEB / "server" / "uv.lock"
MANIFEST = paths.UI / "vendor" / "manifest.json"
# A URL's host and path; the path stops at what can't be in one (a quote, a space, a byte a
# binary puts after it).
URL = re.compile(
    rb"https?://([A-Za-z0-9][A-Za-z0-9.-]+\.[A-Za-z]{2,})(?::\d+)?"
    rb"(/[^\s\"'<>\\`)\]}\x00-\x1f\x7f-\xff]*)?"
)
WORDS = re.compile(rb"telemetry|analytics|crash[_ -]?report|check[_ -]?for[_ -]?update", re.I)
SKIP = re.compile(r"\.(dist-info|egg-info)$|/(tests?|testing|__pycache__)/|\.pyc$")
ANY = re.compile(r".*", re.S)
# A page: no file at the end of its path but an HTML one, and no query, so a site's own
# downloads (`/ftp/python/3.14.0/Python-3.14.0.tgz`, `/zlib-1.3.tar.gz`) are findings.
PAGE = re.compile(r"(/([^/?#]*/)*([^/.?#]*|[^/?#]*\.x?html?))?(#.*)?", re.S)
# A repository's own pages on GitHub (an owner, a repository and what a reader opens there), not
# its downloads (`/releases/download/`, `/archive/`, `/raw/`) or GitHub's own routes.
GITHUB_PAGE = re.compile(
    r"(/(?!(?i:login|session|settings|apps|orgs)\b)[\w.-]+"
    r"(/[\w.-]+(/(issues|pull|pulls|blob|tree|commit|commits|wiki|discussions|security|compare|"
    r"blame|tags|releases/tag|milestone)(/[^#?]*)?)?)?)?/?(#.*)?",
    re.S,
)
# What a library names for its own documentation, licence or bug reports, by exact host: any
# path on a host that serves only pages and texts (a specification, a licence, a bug tracker),
# only its pages on one that serves downloads or an API too. Never an endpoint: every other
# host is a finding the register accepts once (S17.2.1).
NOISE = {
    "github.com": GITHUB_PAGE,
    "gist.github.com": re.compile(r"(/[\w.-]+)?/[0-9a-f]+/?(#.*)?", re.S),
    "pypi.org": re.compile(r"/project/[^?]*", re.S),
    **dict.fromkeys(
        (
            "python.org", "www.python.org", "docs.python.org", "unicode.org", "www.unicode.org",
            "llvm.org", "gcc.gnu.org", "sqlite.org", "www.sqlite.org", "www.zetetic.net",
            "www.openssl.org", "zlib.net",
        ),
        PAGE,
    ),
    **dict.fromkeys(
        (
            "bugs.python.org", "discuss.python.org", "hg.python.org", "legacy.python.org",
            "mail.python.org", "packaging.python.org", "peps.python.org", "typing.python.org",
            "wiki.python.org", "docs.github.com", "github.github.com",
            "w3.org", "www.w3.org", "html.spec.whatwg.org", "url.spec.whatwg.org",
            "datatracker.ietf.org", "tools.ietf.org", "svn.tools.ietf.org", "www.ietf.org",
            "www.rfc-editor.org", "www.iana.org", "json-schema.org", "www.json.org",
            "www.ecma-international.org", "developer.mozilla.org", "bugzilla.mozilla.org",
            "en.wikipedia.org", "en.m.wikipedia.org", "fr.wikipedia.org", "stackoverflow.com",
            "opensource.org", "www.opensource.org", "www.apache.org", "www.gnu.org",
            "creativecommons.org", "docs.rs", "www.rust-lang.org", "doc.rust-lang.org",
            "www.chromium.org", "bugs.chromium.org", "issues.chromium.org",
        ),
        ANY,
    ),
}  # fmt: skip
# Matched by domain, not by exact host, as the rest are: every name under readthedocs.io (or
# .org) is a project's built documentation and nothing else, and the names reserved for
# examples (RFC 2606, RFC 6761) never resolve to anyone's endpoint.
NOISE_DOMAINS = re.compile(
    r"(^|\.)(readthedocs\.(io|org)|example\.(com|org|net)|example|test|invalid|localhost)$"
)


def noise(host: str, path: str) -> bool:
    """Whether a URL names documentation rather than something a library could call."""
    if NOISE_DOMAINS.search(host):
        return True
    page = NOISE.get(host)
    # A link in prose takes the sentence's stop with it.
    return page is not None and page.fullmatch(path.rstrip(".,:;")) is not None


def _hash(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _scan_file(path: Path) -> tuple[set[str], bool]:
    try:
        data = path.read_bytes()
    except OSError:
        return set(), False
    hosts = set()
    for h, p in URL.findall(data):
        host, path = h.decode("latin-1").lower(), p.decode("latin-1")
        if not noise(host, path):
            hosts.add(host)
    return hosts, bool(WORDS.search(data))


def _scan_tree(root: Path) -> tuple[set[str], list[str]]:
    hosts, words = set(), []
    for p in root.rglob("*"):
        if not p.is_file() or SKIP.search(str(p)):
            continue
        if p.suffix not in (
            ".py",
            ".so",
            ".pyd",
            ".js",
            ".mjs",
            ".json",
            ".txt",
            ".yaml",
            ".yml",
            "",
        ):
            continue
        h, w = _scan_file(p)
        hosts |= h
        if w:
            words.append(str(p.relative_to(root)))
    return hosts, words


def _locate(dist, f) -> Path | None:
    try:
        return Path(dist.locate_file(f))
    except Exception:  # a file the metadata names oddly: nothing to scan
        return None


def production() -> set[str]:
    """The packages the image carries: what the lock reaches from the project without its
    dev groups (uv.lock's own graph, markers ignored)."""
    import tomllib

    lock = tomllib.loads(LOCK.read_text())
    by_name = {p["name"]: p for p in lock["package"]}
    root = by_name.get("moolakata") or {}
    todo = [d["name"] for d in root.get("dependencies", [])]
    out: set[str] = set()
    while todo:
        name = todo.pop()
        if name in out or name not in by_name:
            continue
        out.add(name)
        todo += [d["name"] for d in by_name[name].get("dependencies", [])]
        for extra in by_name[name].get("optional-dependencies", {}).values():
            todo += [d["name"] for d in extra]
    return out


def scan() -> dict:
    """What each installed package and vendored library could reach, by host, and the files
    naming telemetry or update checks."""
    out: dict[str, dict] = {}
    shipped = production()
    for dist in metadata.distributions():
        name = (dist.metadata["Name"] or "").lower()
        if not name or dist.files is None:
            continue
        roots = set()
        for f in dist.files:
            full = _locate(dist, f)
            if (
                full is not None
                and full.suffix in (".py", ".so", ".pyd", ".json", ".txt")
                and not SKIP.search(str(full))
            ):
                roots.add(full)
        hosts, words = set(), []
        for p in sorted(roots):
            h, w = _scan_file(p)
            hosts |= h
            if w:
                words.append(p.name)
        if hosts or words:
            out[name] = {
                "hosts": sorted(hosts),
                "words": sorted(set(words))[:20],
                "inImage": name in shipped,
            }
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {"packages": {}}
    for name, pkg in manifest.get("packages", {}).items():
        folder = MANIFEST.parent / pkg.get("dir", name)
        if folder.is_dir():
            hosts, words = _scan_tree(folder)
            if hosts or words:
                out[f"npm:{name}"] = {
                    "hosts": sorted(hosts),
                    "words": sorted(set(words))[:20],
                    "inImage": True,
                }
    return dict(sorted(out.items()))


def record() -> dict:
    try:
        return json.loads(AUDIT.read_text())
    except OSError, ValueError:
        return {}


def hashes() -> dict[str, str]:
    return {"uv.lock": _hash(LOCK), "manifest.json": _hash(MANIFEST)}


def diff(found: dict, accepted: dict) -> list[str]:
    lines = []
    for name, f in found.items():
        was = accepted.get(name) or {"hosts": [], "words": []}
        new_hosts = sorted(set(f["hosts"]) - set(was["hosts"]))
        new_words = sorted(set(f["words"]) - set(was["words"]))
        if new_hosts or new_words:
            tag = "" if f.get("inImage", True) else " (dev only)"
            lines.append(
                f"{name}{tag}: " + ", ".join(new_hosts + [f"words in {w}" for w in new_words])
            )
    for name in sorted(set(accepted) - set(found)):
        lines.append(f"{name}: gone")
    return lines


def cmd_scan() -> int:
    found = scan()
    rec = record()
    lines = diff(found, rec.get("findings", {}))
    if lines:
        print("New since the register last accepted (docs/dependencies.md; then `accept`):")
        print("\n".join("  " + x for x in lines))
    else:
        print("Nothing new since the register last accepted.")
    shipped = [n for n, f in found.items() if f.get("inImage")]
    print(
        f"\n{len(shipped)} packages in the image name a host or a telemetry word "
        f"({len(found) - len(shipped)} more are dev only); the image's in full:"
    )
    for name in shipped:
        f = found[name]
        print(
            f"  {name}: {', '.join(f['hosts'])}"
            + (f"  [words: {', '.join(f['words'])}]" if f["words"] else "")
        )
    return 1 if lines else 0


def cmd_accept() -> int:
    import datetime as dt

    rec = record()
    rec.update(
        {
            "auditedAt": dt.date.today().isoformat(),
            "hashes": hashes(),
            "findings": scan(),
        }
    )
    AUDIT.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
    print(f"recorded in {AUDIT.relative_to(paths.ROOT)}")
    return 0


def cmd_check() -> int:
    rec = record()
    have = hashes()
    stale = [k for k, v in have.items() if rec.get("hashes", {}).get(k) != v]
    if stale:
        print(
            f"{', '.join(stale)} changed since the dependency register was audited: run "
            "`web/dev.sh audit`, review docs/dependencies.md, then `web/dev.sh audit --accept`",
            file=sys.stderr,
        )
        return 1
    return 0


# The no-network run (S17.2.1). In a namespace with no interface a call out fails at once and
# leaves nothing behind to find, so every process's connects and sends are traced as they are
# made, and each destination is judged: a Unix socket, loopback or none (a connected socket's
# send, a disconnect) passes; any other, native or Python, TCP, UDP or netlink, fails the run.
TRACE = paths.WEB / ".dev" / "audit-trace.txt"
TRACED = "connect,sendto,sendmsg,sendmmsg"
CALL = re.compile(r"^(\d+) +(connect|sendto|sendmsg|sendmmsg)\(")
FAMILY = re.compile(r"sa_family=(AF_\w+)([^}]*)")
INET = re.compile(r'sin6?_port=htons\((\d+)\).*?(?:inet_addr\(|inet_pton\(AF_INET6, )"([^"]+)"')
# The test's own connect, which only a trace of its run holds (tests/test_no_network.py).
CANARY = ("127.0.0.1", 9)


def run_command(strace: str, trace: Path) -> list[str]:
    test = ["-m", "pytest", "-q", "-m", "audit", "tests/test_no_network.py"]
    tracer = [strace, "-f", "-qq", "-e", f"trace={TRACED}", "-e", "signal=none", "-o", str(trace)]
    return ["unshare", "-U", "-n", *tracer, sys.executable, *test]


def _outside(family: str, rest: str) -> str | None:
    """The destination named, unless it is a Unix socket, loopback or none."""
    if family in ("AF_UNIX", "AF_UNSPEC"):
        return None
    m = INET.search(rest)
    if family not in ("AF_INET", "AF_INET6") or not m:
        return family
    port, given = m.groups()
    try:
        ip = ipaddress.ip_address(given)
    except ValueError:
        return f"{family} {given}:{port}"
    mapped = getattr(ip, "ipv4_mapped", None)
    if ip.is_loopback or (mapped is not None and mapped.is_loopback):
        return None
    return f"{given}:{port}"


def trace_problems(text: str) -> list[str]:
    """Each call out an strace log of the run holds, once, in the order seen; and the log's own
    fault when it holds no sign of being the run's."""
    found: list[str] = []
    canary = False
    for line in text.splitlines():
        call = CALL.match(line)
        if not call:
            continue
        for family, rest in FAMILY.findall(line):
            m = INET.search(rest)
            if call.group(2) == "connect" and family == "AF_INET" and m:
                canary |= (m.group(2), int(m.group(1))) == CANARY
            where = _outside(family, rest)
            what = f"{call.group(1)} {call.group(2)} to {where}"
            if where and what not in found:
                found.append(what)
    if not canary:
        host, port = CANARY
        test = "tests/test_no_network.py"
        found.append(f"the trace has no connect to {host}:{port} from {test}: not of its run")
    return found


def cmd_run(which=shutil.which, run=subprocess.run) -> int:
    tools = {name: which(name) for name in ("strace", "unshare")}
    for name, at in tools.items():
        if not at:
            print(f"the no-network run needs {name} (dnf or apt install {name})", file=sys.stderr)
            return 1
    TRACE.parent.mkdir(parents=True, exist_ok=True)
    TRACE.unlink(missing_ok=True)
    code = run(run_command(str(tools["strace"]), TRACE), cwd=paths.WEB / "server").returncode
    if code:
        print(f"the no-network test failed (exit {code})", file=sys.stderr)
    if not TRACE.exists():
        print(f"no trace at {TRACE}", file=sys.stderr)
        return 1
    text = TRACE.read_text()
    problems = trace_problems(text)
    if problems:
        print(f"the run reached outside with no network ({TRACE}):", file=sys.stderr)
        print("\n".join("  " + p for p in problems), file=sys.stderr)
        return 1
    calls = sum(1 for line in text.splitlines() if CALL.match(line))
    print(f"{calls} calls traced, none to an address outside")
    return 1 if code else 0


def main(argv: list[str]) -> int:
    what = argv[1] if len(argv) > 1 else "scan"
    commands = {"scan": cmd_scan, "accept": cmd_accept, "check": cmd_check, "run": cmd_run}
    return commands.get(what, cmd_scan)()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
