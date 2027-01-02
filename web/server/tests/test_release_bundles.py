"""A release's bundle for linked copies' workers (requirements S11.10, S17.10.2): made, checked
against its attestation (good, tampered, for another architecture, missing, not the release
workflow's), installed whole or not at all, the 12-month floor counted back from today, and
fetching through Courier, which these tests stand in for: nothing here reaches it."""

import base64
import datetime as dt
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from moolakata import clock
from moolakata import words as msg
from moolakata.releases import (
    attest,
    bundle,
    bundle_name,
    catalog,
    published_kind,
    this_arch,
)

VERSION = "1.6.0"
ARCH = this_arch() or "amd64"
LOGGED = dt.datetime(2026, 6, 1, 12, 0, tzinfo=dt.UTC)


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _utf8(text: str) -> bytes:
    raw = text.encode()
    assert len(raw) < 128
    return bytes([0x0C, len(raw)]) + raw


class Signer:
    """A stand-in for Sigstore: its own authority and log, and an attestation made as the
    release workflow makes one."""

    def __init__(self, identity: dict | None = None, *, at: dt.datetime = LOGGED):
        self.ca_key = ec.generate_private_key(ec.SECP384R1())
        self.ca = (
            x509.CertificateBuilder()
            .subject_name(_name("sigstore"))
            .issuer_name(_name("sigstore"))
            .public_key(self.ca_key.public_key())
            .serial_number(1)
            .not_valid_before(dt.datetime(2021, 1, 1, tzinfo=dt.UTC))
            .not_valid_after(dt.datetime(2031, 1, 1, tzinfo=dt.UTC))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(self.ca_key, hashes.SHA384())
        )
        self.log_key = ec.generate_private_key(ec.SECP256R1())
        log_der = self.log_key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.log_id = hashlib.sha256(log_der).digest()
        self.identity = identity or {
            oid.dotted_string: value for oid, value in attest.identity(VERSION).items()
        }
        self.at = at
        self.trust_doc = {
            "certificateAuthorities": [
                {
                    "certChain": {
                        "certificates": [
                            {
                                "rawBytes": base64.b64encode(
                                    self.ca.public_bytes(serialization.Encoding.DER)
                                ).decode()
                            }
                        ]
                    },
                    "validFor": {"start": "2021-01-01T00:00:00Z"},
                }
            ],
            "tlogs": [
                {
                    "publicKey": {"rawBytes": base64.b64encode(log_der).decode()},
                    "logId": {"keyId": base64.b64encode(self.log_id).decode()},
                }
            ],
        }
        self.trust = attest.Trust.from_json(self.trust_doc)

    def leaf(self, key) -> x509.Certificate:
        b = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([]))
            .issuer_name(self.ca.subject)
            .public_key(key.public_key())
            .serial_number(2)
            .not_valid_before(self.at - dt.timedelta(minutes=1))
            .not_valid_after(self.at + dt.timedelta(minutes=9))
        )
        for dotted, value in self.identity.items():
            b = b.add_extension(
                x509.UnrecognizedExtension(x509.ObjectIdentifier(dotted), _utf8(value)),
                critical=False,
            )
        return b.sign(self.ca_key, hashes.SHA384())

    def attest(self, name: str, digest: str, *, logged: dt.datetime | None = None) -> dict:
        key = ec.generate_private_key(ec.SECP256R1())
        cert = self.leaf(key)
        statement = {
            "_type": attest.STATEMENT,
            "predicateType": attest.SLSA,
            "subject": [{"name": name, "digest": {"sha256": digest}}],
            "predicate": {},
        }
        payload = json.dumps(statement).encode()
        sig = key.sign(attest._pae(attest.IN_TOTO, payload), ec.ECDSA(hashes.SHA256()))
        pem = base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode()
        body = base64.b64encode(
            json.dumps(
                {
                    "apiVersion": "0.0.1",
                    "kind": "dsse",
                    "spec": {
                        "payloadHash": {
                            "algorithm": "sha256",
                            "value": hashlib.sha256(payload).hexdigest(),
                        },
                        "signatures": [
                            {"signature": base64.b64encode(sig).decode(), "verifier": pem}
                        ],
                    },
                }
            ).encode()
        ).decode()
        when = int((logged or self.at).timestamp())
        promise = self.log_key.sign(
            attest._canonical(
                {"body": body, "integratedTime": when, "logID": self.log_id.hex(), "logIndex": 7}
            ),
            ec.ECDSA(hashes.SHA256()),
        )
        return {
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {
                "certificate": {
                    "rawBytes": base64.b64encode(
                        cert.public_bytes(serialization.Encoding.DER)
                    ).decode()
                },
                "tlogEntries": [
                    {
                        "logIndex": "7",
                        "logId": {"keyId": base64.b64encode(self.log_id).decode()},
                        "kindVersion": {"kind": "dsse", "version": "0.0.1"},
                        "integratedTime": str(when),
                        "inclusionPromise": {
                            "signedEntryTimestamp": base64.b64encode(promise).decode()
                        },
                        "canonicalizedBody": body,
                    }
                ],
            },
            "dsseEnvelope": {
                "payload": base64.b64encode(payload).decode(),
                "payloadType": attest.IN_TOTO,
                "signatures": [{"sig": base64.b64encode(sig).decode(), "keyid": ""}],
            },
        }


@pytest.fixture(scope="module")
def signer():
    return Signer()


# --- the attestation ---------------------------------------------------------------------------

NAME = bundle_name(VERSION, ARCH)
DIGEST = hashlib.sha256(b"a bundle").hexdigest()


def test_a_bundle_its_release_workflow_attested_checks(signer):
    got = attest.verify(signer.attest(NAME, DIGEST), DIGEST, NAME, VERSION, signer.trust)
    assert got["subject"][0]["name"] == NAME


def test_a_tampered_bundle_fails_its_attestation(signer):
    other = hashlib.sha256(b"a bundle, changed").hexdigest()
    with pytest.raises(attest.AttestError) as e:
        attest.verify(signer.attest(NAME, DIGEST), other, NAME, VERSION, signer.trust)
    assert e.value.code == "reason.attest-other-file"


def test_another_architectures_bundle_fails_under_this_ones_name(signer):
    theirs = bundle_name(VERSION, "arm64" if ARCH == "amd64" else "amd64")
    with pytest.raises(attest.AttestError) as e:
        attest.verify(signer.attest(theirs, DIGEST), DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == "reason.attest-other-file"


@pytest.mark.parametrize("missing", [None, {}, [], "x"])
def test_a_missing_attestation_is_refused(signer, missing):
    with pytest.raises(attest.AttestError):
        attest.verify(missing, DIGEST, NAME, VERSION, signer.trust)


def test_a_statement_altered_after_signing_fails_its_signature(signer):
    b = signer.attest(NAME, DIGEST)
    statement = json.loads(base64.b64decode(b["dsseEnvelope"]["payload"]))
    statement["predicate"] = {"changed": True}
    b["dsseEnvelope"]["payload"] = base64.b64encode(json.dumps(statement).encode()).decode()
    with pytest.raises(attest.AttestError) as e:
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == "reason.attest-signature"


@pytest.mark.parametrize(
    "field,value",
    [
        (
            "1.3.6.1.4.1.57264.1.9",
            "https://github.com/someone/MoolaKata/.github/workflows/release.yml@refs/tags/v1.6.0",
        ),
        ("1.3.6.1.4.1.57264.1.14", "refs/tags/v1.5.0"),
        ("1.3.6.1.4.1.57264.1.11", "self-hosted"),
        ("1.3.6.1.4.1.57264.1.8", "https://accounts.example"),
    ],
)
def test_an_attestation_not_made_by_the_release_workflow_for_the_release_is_refused(field, value):
    s = Signer()
    s.identity = {**s.identity, field: value}
    with pytest.raises(attest.AttestError) as e:
        attest.verify(s.attest(NAME, DIGEST), DIGEST, NAME, VERSION, s.trust)
    assert e.value.code == "reason.attest-workflow"


def test_an_attestation_from_another_authority_or_log_is_refused(signer):
    stranger = Signer()
    with pytest.raises(attest.AttestError) as e:
        attest.verify(stranger.attest(NAME, DIGEST), DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == "reason.attest-log-untrusted"
    # The log trusted, the certificate not: issued by another authority.
    mixed = attest.Trust(signer.trust.authorities, {**stranger.trust.logs})
    with pytest.raises(attest.AttestError) as e:
        attest.verify(stranger.attest(NAME, DIGEST), DIGEST, NAME, VERSION, mixed)
    assert e.value.code == "reason.attest-issuer"


def test_a_log_entry_outside_the_certificates_time_or_altered_is_refused(signer):
    late = signer.attest(NAME, DIGEST, logged=LOGGED + dt.timedelta(hours=1))
    with pytest.raises(attest.AttestError) as e:
        attest.verify(late, DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == "reason.attest-time"
    b = signer.attest(NAME, DIGEST)
    b["verificationMaterial"]["tlogEntries"][0]["logIndex"] = "8"
    with pytest.raises(attest.AttestError) as e:
        attest.verify(b, DIGEST, NAME, VERSION, signer.trust)
    assert e.value.code == "reason.attest-entry-unchecked"


def test_sigstores_own_trust_root_ships_with_the_server():
    trust = attest.sigstore()
    assert trust.authorities and trust.logs


# --- the bundle --------------------------------------------------------------------------------


def _wheel(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


def _inputs(tmp: Path) -> tuple[Path, Path, Path]:
    wheels, ui = tmp / "wheels", tmp / "ui"
    wheels.mkdir()
    (ui / "screens").mkdir(parents=True)
    (ui / "index.html").write_text("<!doctype html>")
    (ui / "screens" / "linked.js").write_text("export {}")
    _wheel(
        wheels / f"moolakata-{VERSION}-py3-none-any.whl",
        {"moolakata/__init__.py": b"", "moolakata/links/worker.py": b"print('hi')"},
    )
    _wheel(
        wheels / "lib-1.0-cp314-cp314-linux.whl",
        {
            "lib/__init__.py": b"",
            "lib-1.0.data/purelib/extra.py": b"",
            "lib-1.0.data/scripts/x": b"",
        },
    )
    lock = tmp / "requirements.txt"
    lock.write_text("lib==1.0 --hash=sha256:00\n")
    return wheels, lock, ui


def test_a_bundle_is_made_and_installed_whole(tmp_path):
    wheels, lock, ui = _inputs(tmp_path)
    path = bundle.make(tmp_path / "out", VERSION, ARCH, wheels, lock, ui)
    assert path.name == NAME
    again = bundle.make(tmp_path / "again", VERSION, ARCH, wheels, lock, ui)
    assert path.read_bytes() == again.read_bytes(), "the same inputs, the same bytes"
    dest = bundle.install(path, tmp_path / "rel" / f"{VERSION}-{ARCH}", VERSION, ARCH)
    assert (dest / "site" / "moolakata" / "links" / "worker.py").is_file()
    assert (dest / "site" / "extra.py").is_file(), "a wheel's purelib data"
    assert not (dest / "site" / "x").exists(), "its scripts are not installed"
    assert (dest / "ui" / "screens" / "linked.js").read_text() == "export {}"
    assert json.loads((dest / "installed.json").read_text())["version"] == VERSION


def test_a_worker_installed_from_its_bundle_imports_in_its_own_layout(tmp_path):
    """S11.10.1: a release's worker runs from its installed folder, its `site/` alone and no
    checkout or image above it: the code finds its root, its version and the one message file
    there, beside `site/` (S17.3.11)."""
    import subprocess
    import sys
    import sysconfig

    from moolakata import paths

    src, wheels, ui = paths.PACKAGE, tmp_path / "wheels", tmp_path / "ui"
    wheels.mkdir()
    ui.mkdir()
    (ui / "index.html").write_text("<!doctype html>")
    # This checkout's own package as the release's wheel, as `uv build` makes it.
    with zipfile.ZipFile(wheels / f"moolakata-{VERSION}-py3-none-any.whl", "w") as z:
        for p in sorted(src.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                z.write(p, f"moolakata/{p.relative_to(src).as_posix()}")
    lock = tmp_path / "requirements.txt"
    lock.write_text("")
    made = bundle.make(tmp_path / "out", VERSION, ARCH, wheels, lock, ui)
    dest = bundle.install(made, tmp_path / "rel" / "entry", VERSION, ARCH)
    assert not any((p / "web" / "VERSION").is_file() for p in tmp_path.parents), "no root above"
    # As workers.command starts it: -I -S, its own site/ first; this checkout's dependencies
    # after it, standing in for the wheels the bundle would hold.
    boot = (
        "import sys; sys.path.insert(0, sys.argv[1]); sys.path.append(sys.argv[2]); "
        "import moolakata.links.worker; from moolakata import paths, words; "
        "print(paths.version(), words.known('notice.inbox-full'))"
    )
    deps = sysconfig.get_paths()["purelib"]
    r = subprocess.run(
        [sys.executable, "-I", "-S", "-c", boot, str(dest / "site"), deps],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
    )
    assert (r.returncode, r.stdout.split()) == (0, [VERSION, "True"]), r.stderr[-2000:]


def test_a_bundle_of_format_1_is_installed_as_it_was_made_and_one_of_2_needs_its_messages(
    tmp_path,
):
    """S11.10.5: a release however old is drawn, so a bundle made before it carried the message
    file (format 1) is installed, its build id checked as it was made; one of format 2 without
    its message file is refused."""
    wheels, lock, ui = _inputs(tmp_path)
    made = bundle.make(tmp_path / "out", VERSION, ARCH, wheels, lock, ui)

    def old(members):
        out = []
        for m, data in members:
            if m.name == bundle.MANIFEST:
                said = json.loads(data)
                said["format"] = 1
                said["build"] = bundle.build_id(said["commit"], lock.read_bytes(), ui)
                data = json.dumps(said).encode()
            if m.name != bundle.MESSAGES:
                out.append((m, data))
        return out

    dest = bundle.install(
        _retar(made, tmp_path / "old.tar", old), tmp_path / "rel" / "old", VERSION, ARCH
    )
    assert (dest / "web" / "VERSION").read_text().strip() == VERSION, "its root, all the same"
    assert not (dest / "messages").exists()
    bare = _retar(
        made, tmp_path / "bare.tar", lambda ms: [(m, d) for m, d in ms if m.name != bundle.MESSAGES]
    )
    with pytest.raises(bundle.BundleError) as e:
        bundle.install(bare, tmp_path / "rel" / "bare", VERSION, ARCH)
    assert e.value.code == "reason.bundle-messages-missing"


def test_a_bundle_needs_moolakatas_own_wheel(tmp_path):
    wheels, lock, ui = _inputs(tmp_path)
    for p in wheels.glob("moolakata-*"):
        p.unlink()
    with pytest.raises(bundle.BundleError) as e:
        bundle.make(tmp_path / "out", VERSION, ARCH, wheels, lock, ui)
    assert e.value.code == "reason.bundle-own-wheel"


def _retar(src: Path, dst: Path, change) -> Path:
    with tarfile.open(src) as t:
        members = [(m, t.extractfile(m).read() if m.isfile() else b"") for m in t.getmembers()]
    members = change(members)
    with tarfile.open(dst, "w") as out:
        for m, data in members:
            m.size = len(data)
            out.addfile(m, io.BytesIO(data))
    return dst


def _manifest_edit(**changes):
    def change(members):
        out = []
        for m, data in members:
            if m.name == bundle.MANIFEST:
                data = json.dumps({**json.loads(data), **changes}).encode()
            out.append((m, data))
        return out

    return change


def _without_moolakata(members):
    """The bundle with MoolaKata's own wheel taken out, its manifest listing the rest alone."""
    out = []
    for m, data in members:
        if m.name.startswith("wheels/moolakata-"):
            continue
        if m.name == bundle.MANIFEST:
            manifest = json.loads(data)
            manifest["wheels"] = [
                w for w in manifest["wheels"] if not w["name"].startswith("moolakata-")
            ]
            data = json.dumps(manifest).encode()
        out.append((m, data))
    return out


@pytest.mark.parametrize(
    "change,why",
    [
        (_manifest_edit(arch="riscv64"), "another architecture"),
        (_manifest_edit(version="1.5.0"), "another release"),
        (_manifest_edit(python="cp312"), "Python"),
        (_manifest_edit(format=9), "is not a release bundle"),
        (
            lambda ms: [(m, b"PK" + d if m.name.startswith("wheels/lib") else d) for m, d in ms],
            "is not the one its manifest lists",
        ),
        (
            lambda ms: [*ms, (tarfile.TarInfo("ui/../../escape"), b"x")],
            "outside its folder",
        ),
        (lambda ms: [*ms, (tarfile.TarInfo("extra/thing"), b"x")], "does not list"),
        (
            lambda ms: [(m, d) for m, d in ms if not m.name.startswith("wheels/lib")],
            "is missing",
        ),
        (_manifest_edit(wheels=[]), "is not a release bundle"),
        (
            lambda ms: [(m, b"{" if m.name == bundle.MANIFEST else d) for m, d in ms],
            "is not a release bundle",
        ),
        (
            lambda ms: [(m, d) for m, d in ms if m.name != bundle.MANIFEST],
            "is not a release bundle",
        ),
        (_without_moolakata, "own wheel is missing"),
    ],
)
def test_a_bundle_that_isnt_its_releases_own_installs_nothing(tmp_path, change, why):
    wheels, lock, ui = _inputs(tmp_path)
    good = bundle.make(tmp_path / "out", VERSION, ARCH, wheels, lock, ui)
    bad = _retar(good, tmp_path / "bad.tar", change)
    dest = tmp_path / "rel" / f"{VERSION}-{ARCH}"
    with pytest.raises(bundle.BundleError, match=why):
        bundle.install(bad, dest, VERSION, ARCH)
    assert not dest.exists() and not dest.with_name(dest.name + ".part").exists()


@pytest.mark.parametrize("limit", ["MAX_MEMBERS", "MAX_BYTES"])
def test_a_bundle_larger_than_one_can_be_installs_nothing(tmp_path, monkeypatch, limit):
    """S11.10.2: a bundle of more files, or more bytes, than a release's can be is refused
    before any of it is unpacked."""
    wheels, lock, ui = _inputs(tmp_path)
    path = bundle.make(tmp_path / "out", VERSION, ARCH, wheels, lock, ui)
    monkeypatch.setattr(bundle, limit, 1)
    dest = tmp_path / "rel" / f"{VERSION}-{ARCH}"
    with pytest.raises(bundle.BundleError) as e:
        bundle.install(path, dest, VERSION, ARCH)
    assert e.value.code == "reason.bundle-too-large"
    assert not dest.exists()


def test_a_file_that_isnt_a_tar_is_no_bundle(tmp_path):
    (tmp_path / "x.tar").write_bytes(b"not a tar at all")
    with pytest.raises(bundle.BundleError):
        bundle.install(tmp_path / "x.tar", tmp_path / "d", VERSION, ARCH)


def test_the_release_workflow_makes_a_bundle_from_its_command_line(tmp_path, capsys):
    wheels, lock, ui = _inputs(tmp_path)
    args = [str(tmp_path / "out"), VERSION, ARCH, str(wheels), str(lock), str(ui)]
    assert bundle.main(["make", *args]) == 0
    assert capsys.readouterr().out.strip().endswith(NAME)


# --- the floor ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "today,floor",
    [
        (dt.date(2026, 12, 23), dt.date(2025, 12, 23)),
        (dt.date(2028, 2, 29), dt.date(2027, 2, 28)),
        (dt.date(2026, 1, 1), dt.date(2025, 1, 1)),
    ],
)
def test_the_floor_is_twelve_months_back_from_today(today, floor):
    assert catalog.floor(today) == floor


def test_a_release_is_too_old_from_the_day_after_its_twelve_months():
    today = dt.date(2026, 12, 23)
    at = lambda d: dt.datetime.combine(d, dt.time(23, 59), dt.UTC)  # noqa: E731
    assert not catalog.too_old(at(dt.date(2025, 12, 23)), today), "twelve months to the day"
    assert catalog.too_old(at(dt.date(2025, 12, 22)), today)
    assert not catalog.too_old(at(today), today)


@pytest.mark.parametrize(
    "version,ok",
    [("1.6.0", True), ("0.2.0-dev", False), ("1.6", False), ("1.6.0.1", False), ("v1.6.0", False)],
)
def test_only_a_released_versions_shape_can_be_published(version, ok):
    assert published_kind(version) is ok


# --- fetching through Courier, stood in for ----------------------------------------------------


class Courier:
    """What Courier passes on for one release (S19.7.4): its bundle and the attestation the
    release workflow made, written where the server reads them; or a refusal."""

    def __init__(self, signer, data: bytes, *, proof=True):
        self.signer, self.data, self.proof = signer, data, proof
        self.attested = data  # what the release workflow attested
        self.refused: str | None = None
        self.asked: list[tuple[str, str]] = []

    def ask(self, srv, version, arch, work: Path):
        self.asked.append((version, arch))
        if self.refused is not None:
            if self.refused == "reason.fetch-unpublished":
                catalog._keep_date(srv.config.data_dir, version, None)
            raise catalog.FetchError(self.refused)
        (work / "bundle").write_bytes(self.data)
        digest = hashlib.sha256(self.attested).hexdigest()
        proof = self.signer.attest(NAME, digest) if self.proof else None
        return work / "bundle", proof


@pytest.fixture
def made(tmp_path):
    wheels, lock, ui = _inputs(tmp_path)
    return bundle.make(tmp_path / "out", VERSION, ARCH, wheels, lock, ui).read_bytes()


@pytest.fixture
def courier(monkeypatch, signer, made):
    c = Courier(signer, made)
    monkeypatch.setattr(catalog, "ask_courier", c.ask)
    clock.fix(dt.datetime(2026, 12, 23, 9, 0, tzinfo=dt.UTC))
    yield c
    clock.fix(None)


def _entry(srv):
    with srv.db.read(unscoped="test") as s:
        return catalog.entry_of(s, VERSION)


def test_a_release_is_fetched_checked_dated_by_its_log_and_installed(
    server, courier, signer, tmp_path
):
    """S11.10.2.1, S11.10.3: a download is an attested entry, dated by its log, its build the
    one its bundle's manifest names."""
    entry_id = catalog.fetch(server, VERSION, signer.trust)
    entry = _entry(server)
    assert (entry.id, entry.attested, entry.source, entry.byId) == (
        entry_id,
        True,
        "download",
        None,
    )
    assert entry.publishedAt == LOGGED, "the transparency log's time"
    (tmp_path / "got.tar").write_bytes(courier.data)
    assert entry.build == bundle.build_of(tmp_path / "got.tar")
    assert (catalog.folder(server.config.data_dir, entry_id) / "installed.json").is_file()
    assert catalog.known_date(server.config.data_dir, VERSION) == (LOGGED, True)
    assert courier.asked == [(VERSION, ARCH)]
    assert catalog.fetch(server, VERSION, signer.trust) == entry_id
    assert courier.asked == [(VERSION, ARCH)], "installed once"


def test_a_fetch_for_another_build_than_the_published_one_keeps_nothing_and_asks_once(
    server, courier, signer, tmp_path
):
    """S11.10.2: a source running another build of a published version is drawn by no
    download: the bundle fetched for it is not kept, its build is known from then on, so
    Courier is not asked again for that source; a source on the published build is drawn."""
    other = "0" * 64
    for _ in range(2):
        with pytest.raises(catalog.FetchError, match=f"another build of {VERSION} than the"):
            catalog.fetch(server, VERSION, signer.trust, build=other)
        assert _entry(server) is None
        assert not list(catalog.root(server.config.data_dir).glob(".fetch-*"))
    assert courier.asked == [(VERSION, ARCH)], "its published build known: not asked again"
    (tmp_path / "got.tar").write_bytes(courier.data)
    published = bundle.build_of(tmp_path / "got.tar")
    assert catalog.known_build(server.config.data_dir, VERSION) == published
    entry_id = catalog.fetch(server, VERSION, signer.trust, build=published)
    assert _entry(server).id == entry_id and _entry(server).build == published


@pytest.mark.parametrize(
    "setup,why",
    [
        (lambda c: setattr(c, "refused", "reason.fetch-unpublished"), "not a published"),
        (lambda c: setattr(c, "proof", False), "missing"),
        (lambda c: setattr(c, "data", c.data + b"tampered"), "another file"),
    ],
)
def test_a_release_that_cant_be_trusted_or_run_isnt_installed(server, courier, signer, setup, why):
    setup(courier)
    with pytest.raises((catalog.FetchError, attest.AttestError, bundle.BundleError), match=why):
        catalog.fetch(server, VERSION, signer.trust)
    assert _entry(server) is None
    assert not list(catalog.root(server.config.data_dir).glob(".fetch-*")), "nothing left behind"


def test_a_release_however_old_is_fetched_and_installed(server, courier):
    old = Signer(at=dt.datetime(2023, 2, 1, 10, 0, tzinfo=dt.UTC))
    courier.signer = old
    catalog.fetch(server, VERSION, old.trust)
    entry = _entry(server)
    assert entry is not None, "no floor: drawn with its notice"
    assert entry.publishedAt.date() == dt.date(2023, 2, 1)


def test_a_version_courier_says_is_not_published_is_asked_again_a_day_later(server, courier):
    courier.refused = "reason.fetch-unpublished"
    for _ in range(2):
        with pytest.raises(catalog.FetchError) as e:
            catalog.fetch(server, VERSION)
        assert e.value.code == "reason.fetch-unpublished"
    assert len(courier.asked) == 1, "a day before asking again"
    clock.fix(dt.datetime(2026, 12, 24, 10, 0, tzinfo=dt.UTC))
    with pytest.raises(catalog.FetchError):
        catalog.fetch(server, VERSION)
    assert len(courier.asked) == 2
    with pytest.raises(catalog.FetchError) as e:
        catalog.fetch(server, "0.2.0-dev")
    assert e.value.code == "reason.fetch-unpublished"
    assert len(courier.asked) == 2, "a dev build is never asked for"


def test_a_background_fetch_runs_once_and_keeps_why_it_failed(server, courier):
    import threading

    courier.refused = "reason.fetch-unpublished"
    done = threading.Event()
    assert catalog.fetch_soon(server, VERSION, done.set)
    assert done.wait(30)
    assert catalog.fetches(server.config.data_dir).failed[VERSION] == msg.entry(
        "reason.fetch-unpublished"
    )


def test_the_build_id_is_the_releases_inputs_the_same_on_every_architecture(tmp_path, capsys):
    """S17.10.2: the SHA-256 of the release's source commit, its lock file, its pages and its
    message file, which every architecture's bundle of one checkout names alike, though their
    wheels differ; any other input makes another. The image built with it records the one its
    bundle names."""
    from moolakata import paths

    wheels, lock, ui = _inputs(tmp_path)
    words = (paths.ROOT / bundle.MESSAGES).read_bytes()
    commit = "c0ffee" * 6 + "abcd"
    amd = bundle.make(tmp_path / "a", VERSION, "amd64", wheels, lock, ui, commit)
    (wheels / "moolakata-1.6.0-py3-none-any.whl").write_bytes(b"another architecture's")
    arm = bundle.make(tmp_path / "b", VERSION, "arm64", wheels, lock, ui, commit)
    assert amd.read_bytes() != arm.read_bytes()
    assert (
        bundle.build_of(amd)
        == bundle.build_of(arm)
        == bundle.build_id(commit, lock.read_bytes(), ui, words)
    )
    assert bundle.manifest_of(amd)["commit"] == commit
    assert bundle.main(["build", str(amd)]) == 0
    assert capsys.readouterr().out.strip() == bundle.build_of(amd)
    assert bundle.main(["make", str(tmp_path / "c"), VERSION, ARCH, str(wheels), str(lock),
                        str(ui), commit]) == 0  # fmt: skip
    capsys.readouterr()
    pages = {
        p.relative_to(ui).as_posix(): bundle.sha256_of(p) for p in ui.rglob("*") if p.is_file()
    }
    same = bundle.build_id(commit, lock.read_bytes(), pages, words)
    assert same == bundle.build_of(amd), "its pages by their hashes, as an install reads them"
    others = {
        bundle.build_id("", lock.read_bytes(), ui, words),
        bundle.build_id(commit, lock.read_bytes() + b"\n", ui, words),
        bundle.build_id(commit, lock.read_bytes(), {**pages, "extra.txt": "0" * 64}, words),
        bundle.build_id(commit, lock.read_bytes(), pages, words + b"\n"),
        bundle.build_id(commit, lock.read_bytes(), pages),
    }
    assert same not in others and len(others) == 5, (
        "another commit, lock, page or message file, or none: another build"
    )
    with pytest.raises(bundle.BundleError) as e:
        bundle.build_id("not a commit", b"", {})
    assert e.value.code == "reason.bundle-commit"


def test_a_bundle_whose_manifest_claims_another_build_is_not_installed(tmp_path):
    """S17.10.2: an install works the build id out again from the bundle's own files, so a
    bundle never names a build it is not."""
    wheels, lock, ui = _inputs(tmp_path)
    good = bundle.make(tmp_path / "out", VERSION, ARCH, wheels, lock, ui)
    with tarfile.open(good) as tar:
        members = [(m, tar.extractfile(m).read()) for m in tar.getmembers()]
    bad = tmp_path / "bad.tar"
    with tarfile.open(bad, "w", format=tarfile.PAX_FORMAT) as tar:
        for m, data in members:
            if m.name == bundle.MANIFEST:
                manifest = json.loads(data)
                manifest["build"] = "f" * 64
                data = json.dumps(manifest).encode()
                m.size = len(data)
            tar.addfile(m, io.BytesIO(data))
    assert bundle.build_of(bad) == "f" * 64, "what it claims"
    with pytest.raises(bundle.BundleError) as e:
        bundle.install(bad, tmp_path / "dest", VERSION, ARCH)
    assert e.value.code == "reason.bundle-build-id"
    assert not (tmp_path / "dest").exists()
    manifest["build"] = "not a build"
    with tarfile.open(tmp_path / "worse.tar", "w") as tar:
        data = json.dumps(manifest).encode()
        info = tarfile.TarInfo(bundle.MANIFEST)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    with pytest.raises(bundle.BundleError) as e:
        bundle.manifest_of(tmp_path / "worse.tar")
    assert e.value.code == "reason.bundle-not-bundle"
