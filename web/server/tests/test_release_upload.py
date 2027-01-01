"""Upload Release… (requirements S11.7.5, S11.10.2.2, S11.10.2.3): a release's bundle, with its
attestation, checked exactly as a download is, or without one, after its confirmation and the
password again, for any version; stored as its build's entry in the repository of releases,
for no link of its own, which draws every copy whose source runs that build; each refused at
the file it is about, every problem said; and Activity, the copy's (uploaded) or dev pill and
the window's answer naming who uploaded it and when."""

import datetime as dt
import hashlib
import json

import pytest
from conftest import put_release, stale
from test_copies import setup  # noqa: F401 - the fixture
from test_release_bundles import LOGGED, Signer, _inputs

from moolakata import clock, ids, releases
from moolakata import words as msg
from moolakata.ids import SYSTEM
from moolakata.links import workers
from moolakata.middleware import RELEASE_BUNDLE_LIMIT, BodyLimit
from moolakata.releases import attest, bundle, bundle_name, catalog, machine_arch
from moolakata.said import text_of
from moolakata.store.entities.links import Link

ARCH = machine_arch()
OCTETS = {"content-type": "application/octet-stream"}
UPLOADS = "/ui/api/settings/releases/uploads"


@pytest.fixture
def signer(monkeypatch):
    s = Signer()
    monkeypatch.setattr(attest, "sigstore", lambda: s.trust)
    return s


def _bundle(tmp_path, version: str, arch: str = ARCH, extra: str = "") -> bytes:
    where = tmp_path / f"in-{version}-{arch}{extra}"
    where.mkdir()
    wheels, lock, ui = _inputs(where)
    if extra:
        (ui / "extra.txt").write_text(extra)  # another build of the same version
    out = tmp_path / f"out-{version}-{arch}{extra}"
    return bundle.make(out, version, arch, wheels, lock, ui).read_bytes()


def _build(tmp_path, data: bytes) -> str:
    path = tmp_path / "measured.tar"
    path.write_bytes(data)
    return bundle.build_of(path)


def _proof(signer, version: str, data: bytes) -> str:
    digest = hashlib.sha256(data).hexdigest()
    return json.dumps(signer.attest(bundle_name(version, ARCH), digest))


def _set(server, link_id, **values) -> None:
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        for k, v in values.items():
            setattr(row, k, v)


def _link(server, link_id) -> Link:
    with server.db.read(unscoped="test") as s:
        return s.get(Link, link_id)


def _other(server, name: str, version: str, build: str | None) -> str:
    with server.db.tx(unscoped="test") as s:
        other = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            role="joiner",
            peerName=name,
            peerVersion=version,
            peerBuild=build,
            address=f"https://{name}.test",
            peerKey=name[0] * 43,
        )
        s.add(other)
        return other.id


def _entry(server, version: str, build: str | None = None):
    with server.db.read(unscoped="test") as s:
        return catalog.entry_of(s, version, build)


def _start(admin, **body):
    return admin.post(UPLOADS, json=body)


def _send(admin, upload_id, data: bytes):
    return admin.post(f"{UPLOADS}/{upload_id}/bundle", content=data, headers=OCTETS)


def _upload(admin, data: bytes, **body):
    r = _start(admin, **body)
    assert r.status_code == 201, r.text
    return _send(admin, r.json()["id"], data)


def _shown(admin, link_id) -> dict:
    """The link as Settings › Linked Servers shows it."""
    links = admin.get("/ui/api/settings/links").json()["links"]
    return next(x for x in links if x["id"] == link_id)


def _feed(admin) -> list[str]:
    return [x["text"] for x in admin.get("/ui/api/activity").json()["items"]]


def _errors(r) -> list[tuple[str, str]]:
    return [(e["field"], e["code"]) for e in r.json()["errors"]]


def test_a_published_release_uploaded_is_checked_as_a_download_and_installed(
    server,
    setup,  # noqa: F811
    signer,
    tmp_path,
):
    link_id, admin, jane, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    build = _build(tmp_path, data)
    _set(server, link_id, peerVersion="1.6.0", peerBuild=build)
    assert _shown(admin, link_id)["release"]["mark"] is None, "on its way: downloads are on"
    r = _start(admin, attestation=_proof(signer, "1.6.0", data))
    assert r.status_code == 201, r.text
    r = _send(admin, r.json()["id"], data)
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["release"], got["build"], got["attested"], got["source"]) == (
        "1.6.0",
        build,
        True,
        "upload",
    )
    assert got["links"] == ["doe-parents"], "it draws the copy whose source runs its build"
    shown = _shown(admin, link_id)
    copy = shown["linkedCopy"]
    assert (copy["releaseState"], copy["devBuild"]) == ("ready", None)
    line = shown["release"]
    assert (line["mark"], line["uploadedBy"], line["choices"]) == ("uploaded", "Ada Admin", [])
    entry = _entry(server, "1.6.0")
    assert (entry.attested, entry.source) == (True, "upload")
    assert entry.publishedAt == LOGGED, "dated by its log, as a download is"
    feed = _feed(admin)
    assert f"Ada Admin uploaded version 1.6.0 build {build[:8]} (attested) into the releases" in (
        feed
    )
    assert not list(catalog.root(server.config.data_dir).glob(".upload-*")), "nothing left"
    st = jane.get(f"/ui/api/linked/{link_id}").json()
    assert (st["devBuild"], st["releaseMark"]) == (None, "uploaded")


def test_an_upload_that_does_not_check_against_its_attestation_installs_nothing(
    server,
    setup,  # noqa: F811
    signer,
    tmp_path,
):
    _, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    r = _upload(admin, data, attestation=_proof(signer, "1.6.0", data + b"other"))
    assert r.status_code == 422, r.text
    assert _errors(r) == [("attestation", "attestation-refused")]
    assert "another file" in r.json()["errors"][0]["message"]
    assert _entry(server, "1.6.0") is None
    assert not list(catalog.root(server.config.data_dir).glob(".upload-*"))


def test_an_unattested_build_draws_every_copy_whose_source_runs_that_build(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    """S11.10.2.3: uploaded into the repository, it serves each source on the same build, and
    no other build of its version."""
    link_id, admin, jane, _ = setup
    data = _bundle(tmp_path, "1.6.0-dev")
    build = _build(tmp_path, data)
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=build)
    same = _other(server, "doe-kids", "1.6.0-dev", build)
    other = _other(server, "oak-street", "1.6.0-dev", "f" * 64)
    clock.fix(dt.datetime(2026, 12, 27, 15, 0, tzinfo=dt.UTC))
    try:
        r = _upload(admin, data, unattested=True)
    finally:
        clock.fix(None)
    assert r.status_code == 200, r.text
    assert r.json()["links"] == ["doe-kids", "doe-parents"]
    copy = _shown(admin, link_id)["linkedCopy"]
    assert copy["releaseState"] == "ready"
    dev = {"by": "Ada Admin", "at": "2026-12-27T15:00:00Z", "published": False}
    assert copy["devBuild"] == dev
    st = jane.get(f"/ui/api/linked/{link_id}").json()
    assert st["devBuild"] == dev, "the window's answer names it (S11.10.1.1)"
    assert st["releaseMissing"] is None
    feed = _feed(admin)
    words = f"Ada Admin uploaded version 1.6.0-dev build {build[:8]} (not attested) into the "
    assert words + "releases" in feed
    r = workers.release(server, _link(server, same))
    assert (r.state, r.dev["published"]) == (workers.READY, False), "the same build, drawn"
    assert workers.release(server, _link(server, other)).state == workers.UNPUBLISHED, (
        "another server's build of the same version may differ"
    )
    entry = _entry(server, "1.6.0-dev")
    assert (entry.attested, entry.build, entry.byId is not None) == (False, build, True)
    assert workers.command(server, "1.6.0-dev", entry.id)[1:3] == ["-I", "-S"]
    assert workers.command(server, "1.6.0-dev", "Rels_none") is None, "no such entry here"
    ui = catalog.folder(server.config.data_dir, entry.id) / "ui"
    assert workers.pages_of(server, "1.6.0-dev", entry.id)["ui"] == str(ui)
    assert workers.worker_key("1.6.0-dev", entry.id) != workers.worker_key("1.6.0-dev")
    # Its source moving on leaves it in the repository until an admin removes it (S11.7.3).
    _set(server, link_id, peerVersion="1.6.1-dev", peerBuild="e" * 64)
    workers.ahead(server, _link(server, link_id))
    assert _entry(server, "1.6.0-dev").id == entry.id
    assert workers.release(server, _link(server, link_id)).state == workers.UNPUBLISHED


def test_a_source_on_another_architecture_is_drawn_by_this_architectures_bundle_of_its_release(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    """S17.10.2: a source on arm64 names its build by its release's inputs, as the bundle built
    for amd64 from the same checkout does, so a copy across architectures is drawn."""
    link_id, admin, _, _ = setup
    wheels, lock, ui = _inputs(tmp_path)
    there = "arm64" if ARCH != "arm64" else "amd64"
    theirs = bundle.make(tmp_path / "theirs", "1.6.0-dev", there, wheels, lock, ui, "ab" * 20)
    ours = bundle.make(tmp_path / "ours", "1.6.0-dev", ARCH, wheels, lock, ui, "ab" * 20)
    assert ours.read_bytes() != theirs.read_bytes(), "each names its own architecture"
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=bundle.build_of(theirs))
    assert _upload(admin, ours.read_bytes(), unattested=True).status_code == 200
    r = workers.release(server, _link(server, link_id))
    assert r.ready and r.entry == _entry(server, "1.6.0-dev").id


def test_builds_of_one_version_sit_side_by_side(server, setup, tmp_path):  # noqa: F811
    """S11.10.2: an entry is keyed by its version and its build, so two sources on two builds
    of one version are each drawn by their own."""
    link_id, admin, _, _ = setup
    one, two = _bundle(tmp_path, "1.6.0-dev"), _bundle(tmp_path, "1.6.0-dev", extra="two")
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=_build(tmp_path, one))
    other = _other(server, "doe-kids", "1.6.0-dev", _build(tmp_path, two))
    assert _upload(admin, one, unattested=True).status_code == 200
    assert _upload(admin, two, unattested=True).status_code == 200
    listed = admin.get("/ui/api/settings/releases").json()["items"]
    assert sorted(x["links"][0] for x in listed) == ["doe-kids", "doe-parents"]
    assert workers.release(server, _link(server, link_id)).entry != (
        workers.release(server, _link(server, other)).entry
    )


def test_a_published_versions_build_may_be_uploaded_without_attestation(
    server,
    setup,  # noqa: F811
    tmp_path,
    signer,
):
    """S11.10.2: the attestation is optional for any version, its pill saying it is an
    unattested build of a published version number; an attested upload of the same build
    replaces it."""
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    _set(server, link_id, peerVersion="1.6.0", peerBuild=_build(tmp_path, data))
    r = _upload(admin, data, unattested=True)
    assert r.status_code == 200, r.text
    assert _shown(admin, link_id)["linkedCopy"]["devBuild"]["published"] is True
    first = _entry(server, "1.6.0")
    pool = workers.workers(server)
    pool.by_release[first.id] = workers.Worker(["true"], {})
    r = _upload(admin, data, attestation=_proof(signer, "1.6.0", data))
    assert r.status_code == 200, r.text
    assert _shown(admin, link_id)["linkedCopy"]["devBuild"] is None
    now = _entry(server, "1.6.0")
    assert now.attested and now.id != first.id, "the attested entry replaces it"
    assert first.id not in pool.by_release, "its worker stopped"
    assert not catalog.folder(server.config.data_dir, first.id).exists(), "its files gone"
    # Never the other way round: an unattested upload of its build is refused.
    r = _upload(admin, data, unattested=True)
    assert (r.status_code, _errors(r)) == (422, [("unattested", "release-attested-already")])
    assert (r.json()["errors"][0]["code"], r.json()["errors"][0]["values"]) == (
        "release-attested-already",
        {"version": "1.6.0"},
    )
    # Another build of the version is no replacement of it: it sits beside it.
    r = _upload(admin, _bundle(tmp_path, "1.6.0", extra="local"), unattested=True)
    assert r.status_code == 200, r.text
    assert _entry(server, "1.6.0", now.build).id == now.id


def test_an_unattested_upload_is_refused_once_an_attested_one_arrived_meanwhile(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    _, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    up = _start(admin, unattested=True).json()["id"]
    # An attested entry of its build arrives meanwhile, a download say (S11.10.2).
    put_release(server, "1.6.0", build=_build(tmp_path, data), published=LOGGED)
    r = _send(admin, up, data)
    assert (r.status_code, _errors(r)) == (422, [("unattested", "release-attested-already")])
    path = tmp_path / "again.tar"
    path.write_bytes(data)
    with pytest.raises(catalog.Refused, match="already uploaded"):
        catalog.store(server, path, "1.6.0", ARCH, published=None, by=SYSTEM)


def test_an_unattested_upload_is_refused_when_an_attested_one_arrives_while_it_is_read(
    server,
    setup,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    """S11.10.2: past the upload's own look, the repository's store looks again before it
    installs: an attested entry that arrived while the bundle was read is refused at the
    attestation's choice, as one there before it is, and nothing is installed."""
    _, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    build = _build(tmp_path, data)
    up = _start(admin, unattested=True).json()["id"]
    read, arrived = bundle.manifest_of, []

    def meanwhile(path):
        got = read(path)
        if not arrived:
            arrived.append(put_release(server, "1.6.0", build=build, published=LOGGED))
        return got

    monkeypatch.setattr(bundle, "manifest_of", meanwhile)
    r = _send(admin, up, data)
    assert (r.status_code, _errors(r)) == (422, [("unattested", "release-attested-already")])
    assert (r.json()["errors"][0]["code"], r.json()["errors"][0]["values"]) == (
        "release-attested-already",
        {"version": "1.6.0"},
    )
    assert _entry(server, "1.6.0").id == arrived[0]
    assert sorted(p.name for p in catalog.root(server.config.data_dir).iterdir()) == arrived


def test_an_unattested_entry_installed_as_an_attested_one_arrived_is_removed_again(
    server, tmp_path, monkeypatch
):
    """S11.10.2: the store looks a last time as it records the entry: an attested one of its
    build that arrived while the bundle was installed stays, and the files just installed are
    removed."""
    path = tmp_path / "b.tar"
    path.write_bytes(_bundle(tmp_path, "1.6.0"))
    build = bundle.build_of(path)
    install, arrived = bundle.install, []

    def meanwhile(*a):
        dest = install(*a)
        arrived.append(put_release(server, "1.6.0", build=build, published=LOGGED))
        return dest

    monkeypatch.setattr(bundle, "install", meanwhile)
    with pytest.raises(catalog.Refused) as e:
        catalog.store(server, path, "1.6.0", ARCH, published=None, by=SYSTEM)
    assert (e.value.code, e.value.values) == (
        "release-attested-already",
        {"version": "1.6.0"},
    )
    assert _entry(server, "1.6.0").id == arrived[0]
    assert sorted(p.name for p in catalog.root(server.config.data_dir).iterdir()) == arrived


def test_a_server_of_an_architecture_no_release_is_built_for_takes_an_upload_built_for_it(
    server,
    setup,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    """S11.10.2.3: no download runs there, so its copy is missing, the dropdown's tooltip saying
    why; an unattested upload built for that architecture with the source's build draws it.
    This server's own release is its own code's, which still draws it."""
    link_id, admin, _, _ = setup
    monkeypatch.setattr(releases.platform, "machine", lambda: "riscv64")
    data = _bundle(tmp_path, "1.6.0", arch="riscv64")
    _set(server, link_id, peerVersion="1.6.0", peerBuild=_build(tmp_path, data))
    r = workers.release(server, _link(server, link_id))
    assert (r.state, r.mark) == (workers.NO_ARCH, "missing")
    assert r.missing("doe-parents").plain() == (
        "doe-parents runs version 1.6.0, and no release is built for riscv64, this server's "
        "architecture: upload a build made for it in Settings › Linked Servers."
    )
    assert workers.ahead(server, _link(server, link_id)) is False, "nothing to download for it"
    line = _shown(admin, link_id)["release"]
    assert line["noArch"] == (
        "No release is built for riscv64, this server's architecture: upload a build made for it."
    )
    assert _upload(admin, data, unattested=True).status_code == 200
    assert workers.release(server, _link(server, link_id)).ready
    assert _shown(admin, link_id)["release"]["noArch"] is None
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
    assert workers.release(server, _link(server, link_id)).ready


def test_a_source_that_reports_no_build_is_drawn_by_the_upload_an_admin_chose(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    """S11.10.2: nothing says which build such a source runs, so only the uploaded entry of its
    version an admin chose from the (missing) dropdown draws it, recorded with who and when;
    a published release is never fetched for it."""
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=None)
    other = _other(server, "doe-kids", "1.6.0-dev", None)
    assert _upload(admin, _bundle(tmp_path, "1.6.0-dev"), unattested=True).status_code == 200
    entry = _entry(server, "1.6.0-dev")
    r = workers.release(server, _link(server, link_id))
    assert (r.state, r.mark) == (workers.NO_BUILD, "missing"), "not drawn until it is chosen"
    line = _shown(admin, link_id)["release"]
    assert [c["id"] for c in line["choices"]] == [entry.id]
    assert line["choices"][0]["build"] == entry.build[:8]
    r = admin.post(f"/ui/api/settings/links/{link_id}/release-pick", json={"releaseId": "nope"})
    assert (r.status_code, _errors(r)) == (422, [("releaseId", "release-not-offered")])
    assert r.json()["errors"][0]["message"] == msg.text(
        "release-not-offered", {"peerVersion": "1.6.0-dev"}
    )
    r = admin.post(f"/ui/api/settings/links/{link_id}/release-pick", json={"releaseId": entry.id})
    assert r.status_code == 200, r.text
    line = r.json()["release"]
    assert (line["mark"], line["pickedBy"]) == (None, "Ada Admin"), "unattested: its dev pill"
    assert r.json()["linkedCopy"]["releaseState"] == "ready"
    feed = _feed(admin)
    assert (
        "Ada Admin chose version 1.6.0-dev (not attested) for the linked copy from doe-parents"
        in feed
    )
    assert workers.release(server, _link(server, other)).state == workers.NO_BUILD, (
        "each link's own choice"
    )
    listed = admin.get("/ui/api/settings/releases").json()["items"]
    assert listed[0]["links"] == ["doe-parents"]
    # The source moving on to another version leaves its choice behind.
    _set(server, link_id, peerVersion="1.6.1-dev")
    r = workers.release(server, _link(server, link_id))
    assert r.state == workers.NO_BUILD
    assert r.missing("doe-parents").plain() == (
        "doe-parents reports no build: upload its build in Releases and choose it from its "
        "version's (missing) menu."
    )
    assert r.step().plain() == (
        "it reports no build: upload its build in Releases and choose it from its version's "
        "(missing) menu"
    )
    assert workers.ahead(server, _link(server, link_id)) is False, "nothing to fetch for it"
    # Removed, its choice goes with it.
    held = _entry(server, "1.6.0-dev").version  # its row's, which its choice's mark moved
    r = admin.delete(f"/ui/api/settings/releases/{entry.id}", headers={"If-Match": f'"{held}"'})
    assert r.status_code == 200, r.text
    assert _link(server, link_id).releasePickId is None


def test_a_choice_follows_its_build_when_an_attested_entry_replaces_it(
    server,
    setup,  # noqa: F811
    tmp_path,
    signer,
):
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    _set(server, link_id, peerVersion="1.6.0", peerBuild=None)
    assert _upload(admin, data, unattested=True).status_code == 200
    first = _entry(server, "1.6.0")
    admin.post(f"/ui/api/settings/links/{link_id}/release-pick", json={"releaseId": first.id})
    assert _upload(admin, data, attestation=_proof(signer, "1.6.0", data)).status_code == 200
    now = _entry(server, "1.6.0")
    assert now.id != first.id
    assert _link(server, link_id).releasePickId == now.id
    assert workers.release(server, _link(server, link_id)).ready


def test_the_choice_is_refused_for_a_link_gone_or_a_release_not_yet_known(
    server,
    setup,  # noqa: F811
):
    link_id, admin, _, _ = setup
    pick = f"/ui/api/settings/links/{link_id}/release-pick"
    r = admin.post(pick, json={"releaseId": "Rels_x"})
    assert (r.status_code, _errors(r)) == (422, [("releaseId", "release-unknown")])
    r = admin.post("/ui/api/settings/links/Link_nope/release-pick", json={"releaseId": "x"})
    assert r.status_code == 404


def test_an_unattested_build_takes_the_password_again(server, setup):  # noqa: F811
    _, admin, _, _ = setup
    stale(server)
    r = _start(admin, unattested=True)
    assert (r.status_code, r.json()["code"]) == (403, "reauth-required")
    r = _start(admin, attestation='{"mediaType": "application/vnd.dev.sigstore.bundle"}')
    assert r.status_code == 201, "an attested release's needs no password again"


def test_a_bundle_for_another_architecture_this_servers_own_or_unpublished_is_refused(
    server,
    setup,  # noqa: F811
    tmp_path,
    signer,
):
    """S11.10.2.3: every problem of the file said at once, each where it is about."""
    _, admin, _, _ = setup
    other = "riscv64" if ARCH != "riscv64" else "amd64"
    data = _bundle(tmp_path, "1.5.0-dev", other)
    r = _upload(admin, data, attestation=_proof(signer, "1.5.0-dev", data))
    assert r.status_code == 422, r.text
    assert _errors(r) == [("bundle", "bundle-arch-other"), ("unattested", "release-not-published")]
    words = [e["message"] for e in r.json()["errors"]]
    assert words == [
        msg.text("bundle-arch-other", {"arch": ARCH}),
        msg.text("release-not-published", {"version": "1.5.0-dev"}),
    ]
    r = _upload(admin, b"not a tar at all", unattested=True)
    assert _errors(r) == [("bundle", "bundle-invalid")]
    assert _entry(server, "1.5.0-dev") is None


def test_this_servers_own_release_is_never_uploaded(server, setup, tmp_path):  # noqa: F811
    """S11.10.2.4: its own code draws a source on it."""
    _, admin, _, _ = setup
    data = _bundle(tmp_path, server.version)
    server.build = _build(tmp_path, data)
    try:
        r = _upload(admin, data, unattested=True)
    finally:
        server.build = None
    assert (r.status_code, _errors(r)) == (422, [("bundle", "bundle-is-own-release")])
    assert r.json()["errors"][0]["message"] == msg.text("bundle-is-own-release")


@pytest.mark.parametrize(
    "body,errors",
    [
        ({}, [("attestation", "attestation-missing")]),
        ({"attestation": "not json"}, [("attestation", "attestation-invalid")]),
        ({"attestation": "[1]"}, [("attestation", "attestation-invalid")]),
    ],
)
def test_an_attestation_of_the_wrong_kind_is_refused_before_its_bundle(
    server,
    setup,  # noqa: F811
    body,
    errors,
):
    _, admin, _, _ = setup
    r = _start(admin, **body)
    assert r.status_code == 422, r.text
    assert _errors(r) == errors


def test_this_servers_own_version_of_another_build_is_not_its_own_release(server):
    """S11.10.2.4: the same version and the same build, both reported; a server that reports
    none is never taken for another."""
    from types import SimpleNamespace

    srv = SimpleNamespace(version="1.6.0", build="a" * 64)
    assert workers.own_release(srv, "1.6.0", "a" * 64)
    assert not workers.own_release(srv, "1.6.0", "b" * 64)
    assert not workers.own_release(srv, "1.6.0", None)
    assert not workers.own_release(srv, "1.6.1", "a" * 64)
    assert not workers.own_release(srv, None, None)
    assert not workers.own_release(SimpleNamespace(version="1.6.0", build=None), "1.6.0", None)
    # Dev mode's own seeded link and other checkouts (S17.7): none reports a build.
    dev = SimpleNamespace(version="1.6.0", build=None, config=SimpleNamespace(dev=True))
    assert workers.own_release(dev, "1.6.0", None)
    assert not workers.own_release(dev, "1.6.0", "b" * 64)


def test_an_upload_is_its_admins_own_for_an_hour_and_one_at_a_time(
    server,
    setup,  # noqa: F811
    monkeypatch,
):
    from moolakata.releases import upload

    _, admin, jane, _ = setup
    assert _start(jane, unattested=True).status_code == 403, "an admin's"
    up = _start(admin, unattested=True).json()["id"]
    r = _send(admin, "nope", b"x")
    assert (r.status_code, r.json()["code"]) == (404, "release-upload-gone")
    r = _send(admin, "../x", b"x")
    assert r.status_code == 404
    # An id no upload is given (not of a token's letters): refused before any folder is read.
    for bad in ("x.y", f"{up}..", "a~b"):
        r = _send(admin, bad, b"x")
        assert (r.status_code, r.json()["code"]) == (404, "release-upload-gone"), bad
    monkeypatch.setattr(catalog, "MAX_BUNDLE", 10)
    r = _send(admin, up, b"x" * 11)
    assert (r.status_code, _errors(r)) == (413, [("bundle", "bundle-too-large")])
    up = _start(admin, unattested=True).json()["id"]
    left = _start(admin, unattested=True).json()["id"]
    clock.fix(clock.now() + dt.timedelta(hours=2))
    try:
        r = _send(admin, up, b"x")
        assert (r.status_code, r.json()["code"]) == (404, "release-upload-gone")
        # An attested one asks no password again, which two hours on would be asked.
        _start(admin, attestation=json.dumps({"mediaType": "application/vnd.dev.sigstore.bundle"}))
    finally:
        clock.fix(None)
    assert not upload.staging(server.config.data_dir, left).exists(), "an hour on, swept away"
    up = _start(admin, unattested=True).json()["id"]
    upload._ARRIVING.add(up)
    try:
        assert _send(admin, up, b"x").json()["code"] == "upload-started-already"
    finally:
        upload._ARRIVING.discard(up)


def test_an_upload_whose_record_is_gone_or_damaged_has_expired(server, setup):  # noqa: F811
    from moolakata.releases import upload

    _, admin, _, _ = setup
    for damage in ("not json", "{}", '{"endsAt": 5}', None):
        up = _start(admin, unattested=True).json()["id"]
        record = upload.staging(server.config.data_dir, up) / "upload.json"
        if damage is None:
            record.unlink()
        else:
            record.write_text(damage)
        r = _send(admin, up, b"x")
        assert (r.status_code, r.json()["code"]) == (404, "release-upload-gone"), damage


def test_a_bundle_this_server_cannot_install_is_refused_at_the_bundle(
    server,
    setup,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    _, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0-dev")

    def no_room(*a, **kw):
        raise bundle.BundleError("entry.words", words="no room left")

    monkeypatch.setattr(bundle, "install", no_room)
    r = _upload(admin, data, unattested=True)
    assert (r.status_code, _errors(r)) == (422, [("bundle", "bundle-unusable")])
    assert r.json()["errors"][0]["message"] == (
        msg.text("bundle-unusable", {"why": [msg.entry("entry.words", words="no room left")]})
    )
    assert _entry(server, "1.6.0-dev") is None


def test_a_dev_builds_record_that_does_not_say_who_shows_none():
    from moolakata.ui.links import dev_build_out

    assert dev_build_out(None, None) is None
    assert dev_build_out(None, {"by": None, "at": clock.now(), "published": False}) is None


def test_a_bundles_body_is_up_to_a_bundles_size_and_never_counted_in_memory():
    """S13.7.6: written to disk as it arrives, the bundle is no in-memory upload."""
    limit = BodyLimit(None, upload_limit=lambda: 25 * 1024 * 1024)
    path = f"{UPLOADS}/abc/bundle"
    assert limit.limit_for(path, "application/octet-stream") == (RELEASE_BUNDLE_LIMIT, False)
    assert limit.limit_for(path, "application/json")[0] == 1024 * 1024
    assert limit.limit_for(UPLOADS, "x")[0] == 1024 * 1024


@pytest.mark.parametrize(
    "state,why,step",
    [
        (
            workers.FAILED,
            msg.entry("state.courier-unpaired"),
            "version 1.6.0 could not be fetched (Courier is not paired): upload it in Settings › "
            "Linked Servers",
        ),
        (
            workers.FAILED,
            None,
            "version 1.6.0 could not be fetched: upload it in Settings › Linked Servers",
        ),
        (
            workers.DOWNLOADS_OFF,
            None,
            "version 1.6.0 is not here: upload it, or turn on downloads, in Settings › Linked "
            "Servers",
        ),
        (
            workers.UNPUBLISHED,
            None,
            "version 1.6.0 is not a published release: upload its build in Settings › Linked "
            "Servers",
        ),
        (
            workers.OTHER_BUILD,
            None,
            "its build of version 1.6.0 is not here: upload that build in Settings › Linked "
            "Servers",
        ),
        (workers.DOWNLOADING, None, "downloading version 1.6.0"),
    ],
)
def test_the_sync_line_names_upload_as_a_way_to_supply_the_release(state, why, step):
    """S11.9.5.5, S11.10.4: at the inbox's cap, every release that cannot run but one on its
    way names upload, a failed download's reason first, and never the product's name."""
    assert text_of(workers.Release("1.6.0", state, why).step()) == step


def test_a_releases_mark_is_uploaded_missing_or_none():
    """S11.7.3: *uploaded* for an upload that draws it, *missing* for one nothing here draws
    and none can fetch, nothing for a download or one on its way."""
    assert workers.Release("1.6.0", workers.READY, uploaded={"by": "x"}).mark == "uploaded"
    unattested = workers.Release("1.6.0", workers.READY, uploaded={"by": "x"}, dev={"by": "x"})
    assert unattested.mark is None, "an unattested upload: its dev pill alone (S11.10.2.3)"
    assert workers.Release("1.6.0", workers.READY).mark is None
    assert workers.Release("1.6.0", workers.DOWNLOADING).mark is None
    for state in (workers.DOWNLOADS_OFF, workers.FAILED, workers.NO_BUILD, workers.OTHER_BUILD):
        assert workers.Release("1.6.0", state).mark == "missing", state


@pytest.mark.parametrize(
    "state,why,said",
    [
        (workers.READY, None, None),
        (
            workers.DOWNLOADS_OFF,
            None,
            "doe-parents runs version 1.6.0, which this server does not have: upload it, or turn "
            "on downloads, in Settings › Linked Servers.",
        ),
        (
            workers.UNPUBLISHED,
            None,
            "doe-parents runs version 1.6.0, which is not a published release: upload its build "
            "in Settings › Linked Servers.",
        ),
        (
            workers.OTHER_BUILD,
            None,
            "doe-parents runs a build of version 1.6.0 this server does not have: upload that "
            "build in Settings › Linked Servers.",
        ),
        (
            workers.FAILED,
            msg.entry("state.courier-unpaired"),
            "doe-parents runs version 1.6.0, which could not be fetched (Courier is not paired): "
            "upload it in Settings › Linked Servers.",
        ),
    ],
)
def test_the_window_says_one_problem_and_its_action(state, why, said):
    """S12.10.6: whole, as the window shows it, never the product's name."""
    assert text_of(workers.Release("1.6.0", state, why).missing("doe-parents")) == said
    if said:
        assert (
            workers.Release("1.6.0", state, why).missing().plain().startswith("The linked server ")
        )
