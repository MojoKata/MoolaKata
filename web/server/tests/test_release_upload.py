"""Upload Release… (requirements S11.7.4, S11.10.2.2, S11.10.2.3): a release's bundle, with its
attestation, checked exactly as a download is, or without one, after its confirmation and the
password again, for any version; stored as the release's entry in the repository of releases,
which draws every copy whose source runs that build; each refused at the file it is about,
every problem said; and Activity, the copy's dev pill and the window's answer naming who
uploaded it and when."""

import datetime as dt
import hashlib
import json

import pytest
from conftest import put_release, stale
from test_copies import setup  # noqa: F401 - the fixture
from test_release_bundles import LOGGED, Signer, _inputs

from moolakata import clock, ids
from moolakata.ids import SYSTEM
from moolakata.links import workers
from moolakata.middleware import RELEASE_BUNDLE_LIMIT, BodyLimit
from moolakata.releases import attest, bundle, bundle_name, catalog, this_arch
from moolakata.store.entities.links import Link

ARCH = this_arch() or "amd64"
OCTETS = {"content-type": "application/octet-stream"}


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
    return bundle.make(tmp_path / f"out{extra}", version, arch, wheels, lock, ui).read_bytes()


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


def _entry(server, version: str):
    with server.db.read(unscoped="test") as s:
        return catalog.entry_of(s, version)


def _start(admin, link_id, **body):
    return admin.post(f"/ui/api/settings/links/{link_id}/release-uploads", json=body)


def _send(admin, link_id, upload_id, data: bytes):
    return admin.post(
        f"/ui/api/settings/links/{link_id}/release-uploads/{upload_id}/bundle",
        content=data,
        headers=OCTETS,
    )


def _upload(admin, link_id, data: bytes, **body):
    r = _start(admin, link_id, **body)
    assert r.status_code == 201, r.text
    return _send(admin, link_id, r.json()["id"], data)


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
    _set(server, link_id, peerVersion="1.6.0", peerBuild=_build(tmp_path, data))
    r = _start(admin, link_id, attestation=_proof(signer, "1.6.0", data))
    assert r.status_code == 201, r.text
    assert r.json()["version"] == "1.6.0"
    r = _send(admin, link_id, r.json()["id"], data)
    assert r.status_code == 200, r.text
    copy = r.json()["linkedCopy"]
    assert (copy["releaseState"], copy["devBuild"]) == ("ready", None)
    entry = _entry(server, "1.6.0")
    assert (entry.attested, entry.source, entry.linkId) == (True, "upload", link_id)
    assert entry.publishedAt == LOGGED, "dated by its log, as a download is"
    feed = _feed(admin)
    assert (
        "Ada Admin uploaded version 1.6.0 (attested) for the linked copy from doe-parents" in feed
    )
    assert not list(catalog.root(server.config.data_dir).glob(".upload-*")), "nothing left"
    assert jane.get(f"/ui/api/linked/{link_id}").json()["devBuild"] is None


def test_an_upload_that_does_not_check_against_its_attestation_installs_nothing(
    server,
    setup,  # noqa: F811
    signer,
    tmp_path,
):
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    _set(server, link_id, peerVersion="1.6.0", peerBuild=_build(tmp_path, data))
    r = _upload(admin, link_id, data, attestation=_proof(signer, "1.6.0", data + b"other"))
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
    """S11.10.2.3: uploaded knowingly for one link, it serves each source on the same build,
    and no other build of its version."""
    link_id, admin, jane, _ = setup
    data = _bundle(tmp_path, "1.6.0-dev")
    build = _build(tmp_path, data)
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=build)
    same = _other(server, "doe-kids", "1.6.0-dev", build)
    other = _other(server, "oak-street", "1.6.0-dev", "f" * 64)
    clock.fix(dt.datetime(2026, 12, 27, 15, 0, tzinfo=dt.UTC))
    try:
        r = _upload(admin, link_id, data, unattested=True)
    finally:
        clock.fix(None)
    assert r.status_code == 200, r.text
    copy = r.json()["linkedCopy"]
    assert copy["releaseState"] == "ready"
    dev = {"by": "Ada Admin", "at": "2026-12-27T15:00:00Z", "published": False}
    assert copy["devBuild"] == dev
    st = jane.get(f"/ui/api/linked/{link_id}").json()
    assert st["devBuild"] == dev, "the window's answer names it (S11.10.1.1)"
    assert st["releaseMissing"] is None
    feed = _feed(admin)
    assert (
        "Ada Admin uploaded version 1.6.0-dev (not attested) for the linked copy from doe-parents"
        in feed
    )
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


def test_a_published_versions_build_may_be_uploaded_without_attestation(
    server,
    setup,  # noqa: F811
    tmp_path,
    signer,
):
    """S11.10.2: the attestation is optional for any version, its pill saying it is an
    unattested build of a published version number; an attested upload replaces it."""
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    _set(server, link_id, peerVersion="1.6.0", peerBuild=_build(tmp_path, data))
    r = _upload(admin, link_id, data, unattested=True)
    assert r.status_code == 200, r.text
    assert r.json()["linkedCopy"]["devBuild"]["published"] is True
    first = _entry(server, "1.6.0")
    pool = workers.workers(server)
    pool.by_release[first.id] = workers.Worker(["true"], {})
    r = _upload(admin, link_id, data, attestation=_proof(signer, "1.6.0", data))
    assert r.status_code == 200, r.text
    assert r.json()["linkedCopy"]["devBuild"] is None
    now = _entry(server, "1.6.0")
    assert now.attested and now.id != first.id, "the attested entry replaces it"
    assert first.id not in pool.by_release, "its worker stopped"
    assert not catalog.folder(server.config.data_dir, first.id).exists(), "its files gone"
    # Never the other way round: an unattested upload is refused while an attested one is here.
    r = _start(admin, link_id, unattested=True)
    assert (r.status_code, _errors(r)) == (422, [("unattested", "release-attested")])
    assert r.json()["errors"][0]["message"] == "Version 1.6.0 (attested) is already uploaded."


def test_an_unattested_upload_is_refused_once_an_attested_one_arrived_meanwhile(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    _set(server, link_id, peerVersion="1.6.0", peerBuild=_build(tmp_path, data))
    up = _start(admin, link_id, unattested=True).json()["id"]
    # An attested entry of it arrives meanwhile, a download say (S11.10.2).
    put_release(server, "1.6.0", build=_build(tmp_path, data), published=LOGGED)
    r = _send(admin, link_id, up, data)
    assert (r.status_code, _errors(r)) == (422, [("unattested", "release-attested")])
    path = tmp_path / "again.tar"
    path.write_bytes(data)
    with pytest.raises(catalog.Refused, match="already uploaded"):
        catalog.store(server, path, "1.6.0", ARCH, published=None, by=SYSTEM, link_id=None)


def test_an_unattested_upload_is_refused_when_an_attested_one_arrives_while_it_is_read(
    server,
    setup,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    """S11.10.2: past the upload's own look, the repository's store looks again before it
    installs: an attested entry that arrived while the bundle was read is refused at the
    attestation's choice, as one there before it is, and nothing is installed."""
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    _set(server, link_id, peerVersion="1.6.0", peerBuild=_build(tmp_path, data))
    up = _start(admin, link_id, unattested=True).json()["id"]
    read, arrived = bundle.manifest_of, []

    def meanwhile(path):
        if not arrived:
            arrived.append(put_release(server, "1.6.0", published=LOGGED))
        return read(path)

    monkeypatch.setattr(bundle, "manifest_of", meanwhile)
    r = _send(admin, link_id, up, data)
    assert (r.status_code, _errors(r)) == (422, [("unattested", "release-attested")])
    assert r.json()["errors"][0]["message"] == "Version 1.6.0 (attested) is already uploaded."
    assert _entry(server, "1.6.0").id == arrived[0]
    assert sorted(p.name for p in catalog.root(server.config.data_dir).iterdir()) == arrived


def test_an_unattested_entry_installed_as_an_attested_one_arrived_is_removed_again(
    server, tmp_path, monkeypatch
):
    """S11.10.2: the store looks a last time as it records the entry: an attested one that
    arrived while the bundle was installed stays, and the files just installed are removed."""
    path = tmp_path / "b.tar"
    path.write_bytes(_bundle(tmp_path, "1.6.0"))
    install, arrived = bundle.install, []

    def meanwhile(*a):
        dest = install(*a)
        arrived.append(put_release(server, "1.6.0", published=LOGGED))
        return dest

    monkeypatch.setattr(bundle, "install", meanwhile)
    with pytest.raises(catalog.Refused) as e:
        catalog.store(server, path, "1.6.0", ARCH, published=None, by=SYSTEM, link_id=None)
    assert (e.value.code, e.value.message) == (
        "release-attested",
        "Version 1.6.0 (attested) is already uploaded.",
    )
    assert _entry(server, "1.6.0").id == arrived[0]
    assert sorted(p.name for p in catalog.root(server.config.data_dir).iterdir()) == arrived


def test_a_server_of_an_architecture_no_release_is_built_for_draws_no_copy_by_an_entry(
    server,
    setup,  # noqa: F811
    monkeypatch,
):
    """S11.10.4: a worker runs only a release built for this server's architecture: none runs
    on another, the source's entry notwithstanding; this server's own release is its own
    code's, which still draws it."""
    from conftest import BUILD

    link_id, _, _, _ = setup
    put_release(server, "1.6.0", published=LOGGED)
    _set(server, link_id, peerVersion="1.6.0", peerBuild=BUILD)
    assert workers.release(server, _link(server, link_id)).ready
    monkeypatch.setattr(workers, "this_arch", lambda: None)
    assert workers.release(server, _link(server, link_id)).state == workers.UNPUBLISHED
    _set(server, link_id, peerVersion=server.version, peerBuild=None)
    assert workers.release(server, _link(server, link_id)).ready


def test_a_source_that_reports_no_build_is_drawn_by_its_own_links_upload_alone(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    """S11.10.2: nothing says which build such a source runs, so only the build uploaded for
    its link draws it; a published release is never fetched for it."""
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=None)
    other = _other(server, "doe-kids", "1.6.0-dev", None)
    assert (
        _upload(admin, link_id, _bundle(tmp_path, "1.6.0-dev"), unattested=True).status_code == 200
    )
    assert workers.release(server, _link(server, link_id)).ready
    assert workers.release(server, _link(server, other)).state == workers.UNPUBLISHED
    _set(
        server,
        link_id,
        peerVersion="1.6.0",
        downloadsAllowedAt=clock.now(),
        downloadsAllowedById=SYSTEM,
    )
    r = workers.release(server, _link(server, link_id))
    assert r.state == workers.OTHER_BUILD
    assert r.missing() == (
        "it runs a build this server does not have: upload that build in Settings › Linked Servers"
    )
    assert workers.ahead(server, _link(server, link_id)) is False, "nothing to fetch for it"


def test_a_bundle_of_another_build_than_its_sources_is_refused(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild="a" * 64)
    r = _upload(admin, link_id, _bundle(tmp_path, "1.6.0-dev"), unattested=True)
    assert (r.status_code, _errors(r)) == (422, [("bundle", "bundle-build")])
    assert r.json()["errors"][0]["message"] == (
        "Must be the build doe-parents runs: this is another build of 1.6.0-dev."
    )
    assert _entry(server, "1.6.0-dev") is None


def test_an_unattested_build_takes_the_password_again(server, setup, tmp_path):  # noqa: F811
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    stale(server)
    r = _start(admin, link_id, unattested=True)
    assert (r.status_code, r.json()["code"]) == (403, "reauth-required")
    _set(server, link_id, peerVersion="1.6.0")
    r = _start(admin, link_id, attestation='{"mediaType": "application/vnd.dev.sigstore.bundle"}')
    assert r.status_code == 201, "an attested release's needs no password again"


def test_a_bundle_for_another_release_or_architecture_is_refused_for_both(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    other = "riscv64" if ARCH != "riscv64" else "amd64"
    r = _upload(admin, link_id, _bundle(tmp_path, "1.5.0-dev", other), unattested=True)
    assert r.status_code == 422, r.text
    assert _errors(r) == [("bundle", "bundle-release"), ("bundle", "bundle-arch")]
    words = [e["message"] for e in r.json()["errors"]]
    assert words == [
        "Must be the release doe-parents runs: 1.6.0-dev.",
        f"Must be built for {ARCH}, this server's architecture.",
    ]
    r = _upload(admin, link_id, b"not a tar at all", unattested=True)
    assert _errors(r) == [("bundle", "bundle-invalid")]
    assert _entry(server, "1.6.0-dev") is None


@pytest.mark.parametrize(
    "version,body,status,errors",
    [
        ("1.6.0-dev", {}, 422, [("unattested", "release-not-published")]),
        ("1.6.0", {}, 422, [("attestation", "attestation-missing")]),
        ("1.6.0", {"attestation": "not json"}, 422, [("attestation", "attestation-invalid")]),
        ("1.6.0", {"attestation": "[1]"}, 422, [("attestation", "attestation-invalid")]),
        (None, {"unattested": True}, 409, [(None, "release-unknown")]),
        ("own", {"unattested": True}, 409, [(None, "own-release")]),
    ],
)
def test_an_upload_of_the_wrong_kind_is_refused_before_its_bundle(
    server,
    setup,  # noqa: F811
    version,
    body,
    status,
    errors,
):
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion=server.version if version == "own" else version)
    r = _start(admin, link_id, **body)
    assert r.status_code == status, r.text
    assert _errors(r) == errors
    if version == "1.6.0-dev":
        words = "1.6.0-dev is not a published release: upload its build without attestation."
        assert r.json()["errors"][0]["message"] == words
    if version == "own":
        assert r.json()["detail"] == "Not needed: doe-parents runs this server's own release."


def test_this_servers_own_version_of_another_build_is_not_its_own_release(server):
    """S11.10.2: the same version and the same build where both report one; a server that
    reports none is taken as running its version's one build."""
    from types import SimpleNamespace

    srv = SimpleNamespace(version="1.6.0", build="a" * 64)
    assert workers.own_release(srv, "1.6.0", "a" * 64)
    assert not workers.own_release(srv, "1.6.0", "b" * 64)
    assert workers.own_release(srv, "1.6.0", None)
    assert not workers.own_release(srv, "1.6.1", "a" * 64)
    assert not workers.own_release(srv, None, None)
    assert workers.own_release(SimpleNamespace(version="1.6.0", build=None), "1.6.0", "b" * 64)


def test_an_upload_is_its_admins_own_for_an_hour_and_one_at_a_time(
    server,
    setup,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    link_id, admin, jane, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    assert _start(jane, link_id, unattested=True).status_code == 403, "an admin's"
    up = _start(admin, link_id, unattested=True).json()["id"]
    r = _send(admin, link_id, "nope", b"x")
    assert (r.status_code, r.json()["code"]) == (404, "upload-gone")
    monkeypatch.setattr(catalog, "MAX_BUNDLE", 10)
    r = _send(admin, link_id, up, b"x" * 11)
    assert (r.status_code, _errors(r)) == (413, [("bundle", "bundle-too-large")])
    up = _start(admin, link_id, unattested=True).json()["id"]
    clock.fix(clock.now() + dt.timedelta(hours=2))
    try:
        r = _send(admin, link_id, up, b"x")
    finally:
        clock.fix(None)
    assert (r.status_code, r.json()["code"]) == (404, "upload-gone")
    from moolakata.releases import upload

    up = _start(admin, link_id, unattested=True).json()["id"]
    upload._ARRIVING.add(link_id)
    try:
        assert _start(admin, link_id, unattested=True).json()["code"] == "upload-under-way"
        assert _send(admin, link_id, up, b"x").json()["code"] == "upload-under-way"
    finally:
        upload._ARRIVING.discard(link_id)
    _set(server, link_id, state="ended")
    assert _start(admin, link_id, unattested=True).status_code == 409
    assert _start(admin, "Link_nope", unattested=True).status_code == 404


def test_an_upload_whose_record_is_gone_or_damaged_has_expired(server, setup):  # noqa: F811
    from moolakata.releases import upload

    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    record = upload.staging(server.config.data_dir, link_id) / "upload.json"
    for damage in ("not json", "{}", '{"endsAt": 5}', None):
        up = _start(admin, link_id, unattested=True).json()["id"]
        if damage is None:
            record.unlink()
        else:
            record.write_text(damage)
        r = _send(admin, link_id, up, b"x")
        assert (r.status_code, r.json()["code"]) == (404, "upload-gone"), damage


def test_a_bundle_this_server_cannot_install_is_refused_at_the_bundle(
    server,
    setup,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    from moolakata.releases import upload

    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    data = _bundle(tmp_path, "1.6.0-dev")

    def no_room(*a, **kw):
        raise bundle.BundleError("no room left on the data volume")

    with monkeypatch.context() as m:
        m.setattr(bundle, "install", no_room)
        r = _upload(admin, link_id, data, unattested=True)
    assert (r.status_code, _errors(r)) == (422, [("bundle", "bundle-unusable")])
    assert r.json()["errors"][0]["message"] == (
        "Cannot be installed here: no room left on the data volume."
    )
    # A server of an architecture no release is built for installs none.
    monkeypatch.setattr(upload, "this_arch", lambda: None)
    r = _upload(admin, link_id, data, unattested=True)
    assert (r.status_code, _errors(r)) == (422, [("bundle", "no-arch")])
    assert _entry(server, "1.6.0-dev") is None


def test_a_dev_builds_record_that_does_not_say_who_shows_none():
    from moolakata.ui.links import dev_build_out

    assert dev_build_out(None, None) is None
    assert dev_build_out(None, {"by": None, "at": clock.now(), "published": False}) is None


def test_a_source_that_moved_on_meanwhile_is_refused(server, setup, tmp_path):  # noqa: F811
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    up = _start(admin, link_id, unattested=True).json()["id"]
    _set(server, link_id, peerVersion="1.6.1-dev")
    r = _send(admin, link_id, up, _bundle(tmp_path, "1.6.0-dev"))
    assert (r.status_code, _errors(r)) == (409, [("bundle", "release-moved")])


def test_a_bundles_body_is_up_to_a_bundles_size_and_never_counted_in_memory():
    """S13.7.6: written to disk as it arrives, the bundle is no in-memory upload."""
    limit = BodyLimit(None, upload_limit=lambda: 25 * 1024 * 1024)
    path = "/ui/api/settings/links/Link_1/release-uploads/abc/bundle"
    assert limit.limit_for(path, "application/octet-stream") == (RELEASE_BUNDLE_LIMIT, False)
    assert limit.limit_for(path, "application/json")[0] == 1024 * 1024
    assert limit.limit_for("/ui/api/settings/links/Link_1/release-uploads", "x")[0] == 1024 * 1024


@pytest.mark.parametrize(
    "state,why,step",
    [
        (
            workers.FAILED,
            "Courier is not paired",
            "it could not be fetched: Courier is not paired; upload version 1.6.0 in "
            "Settings › Linked Servers",
        ),
        (
            workers.FAILED,
            None,
            "it could not be fetched; upload version 1.6.0 in Settings › Linked Servers",
        ),
        (
            workers.NO_CONSENT,
            None,
            "allow downloads or upload version 1.6.0 in Settings › Linked Servers",
        ),
        (workers.UNPUBLISHED, None, "upload version 1.6.0 in Settings › Linked Servers"),
        (workers.OTHER_BUILD, None, "upload version 1.6.0 in Settings › Linked Servers"),
        (workers.DOWNLOADING, None, "downloading it"),
    ],
)
def test_the_sync_line_names_upload_as_a_way_to_supply_the_release(state, why, step):
    """S11.9.5.5, S11.10.4: at the inbox's cap, every release that cannot run but one on its
    way names upload, a failed download's reason first, and never the product's name."""
    assert workers.Release("1.6.0", state, why).step() == step
