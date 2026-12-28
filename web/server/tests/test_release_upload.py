"""Upload Release… (requirements S11.7.4, S11.10.2.2, S11.10.2.3): a published release's bundle
and attestation, checked exactly as a download is and installed for every copy whose source runs
it; a dev build, after its confirmation and the password again, installed for the copy of its
link alone and removed once that source runs another release; each refused at the file it is
about, every problem said; and Activity, the copy's pill and the window's answer naming who
uploaded it and when."""

import datetime as dt
import hashlib
import json

import pytest
from conftest import stale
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


def _bundle(tmp_path, version: str, arch: str = ARCH) -> bytes:
    where = tmp_path / f"in-{version}-{arch}"
    where.mkdir()
    wheels, lock, ui = _inputs(where)
    return bundle.make(tmp_path / "out", version, arch, wheels, lock, ui).read_bytes()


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
    _set(server, link_id, peerVersion="1.6.0")
    data = _bundle(tmp_path, "1.6.0")
    r = _start(admin, link_id, attestation=_proof(signer, "1.6.0", data))
    assert r.status_code == 201, r.text
    assert r.json()["version"] == "1.6.0"
    r = _send(admin, link_id, r.json()["id"], data)
    assert r.status_code == 200, r.text
    copy = r.json()["linkedCopy"]
    assert (copy["releaseState"], copy["devBuild"]) == ("ready", None)
    record = json.loads(
        (catalog.folder(server.config.data_dir, "1.6.0", ARCH) / "installed.json").read_text()
    )
    assert record["publishedAt"] == LOGGED.isoformat(), "dated by its log, as a download is"
    assert "Ada Admin uploaded MoolaKata 1.6.0 for the linked copy from doe-parents" in _feed(admin)
    assert not list(catalog.root(server.config.data_dir).glob(".upload-*")), "nothing left"
    assert jane.get(f"/ui/api/linked/{link_id}").json()["devBuild"] is None


def test_an_upload_that_does_not_check_against_its_attestation_installs_nothing(
    server,
    setup,  # noqa: F811
    signer,
    tmp_path,
):
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0")
    data = _bundle(tmp_path, "1.6.0")
    r = _upload(admin, link_id, data, attestation=_proof(signer, "1.6.0", data + b"other"))
    assert r.status_code == 422, r.text
    assert _errors(r) == [("attestation", "attestation-refused")]
    assert "another file" in r.json()["errors"][0]["message"]
    assert not catalog.installed(server.config.data_dir, "1.6.0")
    assert not list(catalog.root(server.config.data_dir).glob(".upload-*"))


def test_a_dev_build_is_uploaded_knowingly_for_its_links_copy_alone(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    link_id, admin, jane, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    with server.db.tx(unscoped="test") as s:
        other = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            role="joiner",
            peerName="doe-kids",
            peerVersion="1.6.0-dev",
            address="https://kids.test",
            peerKey="j" * 43,
        )
        s.add(other)
        other_id = other.id
    clock.fix(dt.datetime(2026, 12, 27, 15, 0, tzinfo=dt.UTC))
    try:
        r = _upload(admin, link_id, _bundle(tmp_path, "1.6.0-dev"), dev=True)
    finally:
        clock.fix(None)
    assert r.status_code == 200, r.text
    copy = r.json()["linkedCopy"]
    assert copy["releaseState"] == "ready"
    assert copy["devBuild"] == {"by": "Ada Admin", "at": "2026-12-27T15:00:00Z"}
    st = jane.get(f"/ui/api/linked/{link_id}").json()
    assert st["devBuild"] == copy["devBuild"], "the window's answer names it (S11.10.1.1)"
    assert st["releaseMissing"] is None
    feed = _feed(admin)
    assert (
        "Ada Admin uploaded a dev build of MoolaKata 1.6.0-dev for the linked copy from doe-parents"
        in feed
    )
    assert workers.release(server, _link(server, other_id)).state == workers.UNPUBLISHED, (
        "another server's build of the same version may differ"
    )
    assert workers.command(server, "1.6.0-dev", link_id)[1:3] == ["-I", "-S"]
    assert workers.command(server, "1.6.0-dev", other_id) is None
    assert workers.command(server, "1.6.0-dev") is None, "no published release of it"
    ui = catalog.dev_folder(server.config.data_dir, link_id, "1.6.0-dev", ARCH) / "ui"
    assert workers.pages_of(server, "1.6.0-dev", link_id)["ui"] == str(ui)
    assert workers.worker_key("1.6.0-dev", link_id) != workers.worker_key("1.6.0-dev")
    # Once its source runs another release, the dev build goes (S11.10.2.3).
    pool = workers.workers(server)
    pool.by_release[workers.worker_key("1.6.0-dev", link_id)] = workers.Worker(["true"], {})
    _set(server, link_id, peerVersion="1.6.1-dev")
    workers.ahead(server, _link(server, link_id))
    assert catalog.dev_build(server.config.data_dir, link_id, "1.6.0-dev") is None
    assert workers.worker_key("1.6.0-dev", link_id) not in pool.by_release, "its worker stopped"
    assert workers.release(server, _link(server, link_id)).state == workers.UNPUBLISHED


def test_a_dev_build_takes_the_password_again(server, setup, tmp_path):  # noqa: F811
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    stale(server)
    r = _start(admin, link_id, dev=True)
    assert (r.status_code, r.json()["code"]) == (403, "reauth-required")
    _set(server, link_id, peerVersion="1.6.0")
    r = _start(admin, link_id, attestation='{"mediaType": "application/vnd.dev.sigstore.bundle"}')
    assert r.status_code == 201, "a published release's needs no password again"


def test_a_bundle_for_another_release_or_architecture_is_refused_for_both(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    other = "riscv64" if ARCH != "riscv64" else "amd64"
    r = _upload(admin, link_id, _bundle(tmp_path, "1.5.0-dev", other), dev=True)
    assert r.status_code == 422, r.text
    assert _errors(r) == [("bundle", "bundle-release"), ("bundle", "bundle-arch")]
    words = [e["message"] for e in r.json()["errors"]]
    assert words == [
        "Must be the release doe-parents runs: 1.6.0-dev.",
        f"Must be built for {ARCH}, this server's architecture.",
    ]
    r = _upload(admin, link_id, b"not a tar at all", dev=True)
    assert _errors(r) == [("bundle", "bundle-invalid")]
    assert catalog.dev_build(server.config.data_dir, link_id, "1.6.0-dev") is None


@pytest.mark.parametrize(
    "version,body,status,errors",
    [
        ("1.6.0", {"dev": True}, 422, [("bundle", "release-published")]),
        ("1.6.0-dev", {}, 422, [("dev", "release-not-published")]),
        ("1.6.0", {}, 422, [("attestation", "attestation-missing")]),
        ("1.6.0", {"attestation": "not json"}, 422, [("attestation", "attestation-invalid")]),
        ("1.6.0", {"attestation": "[1]"}, 422, [("attestation", "attestation-invalid")]),
        (None, {"dev": True}, 409, [(None, "release-unknown")]),
        ("own", {"dev": True}, 409, [(None, "own-release")]),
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
    if version == "1.6.0" and body == {"dev": True}:
        words = "Must be uploaded with its attestation: 1.6.0 is a published release."
        assert r.json()["errors"][0]["message"] == words
    if version == "own":
        assert r.json()["detail"] == "Not needed: doe-parents runs this server's own release."


def test_an_upload_is_its_admins_own_for_an_hour_and_one_at_a_time(
    server,
    setup,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    link_id, admin, jane, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    assert _start(jane, link_id, dev=True).status_code == 403, "an admin's"
    up = _start(admin, link_id, dev=True).json()["id"]
    r = _send(admin, link_id, "nope", b"x")
    assert (r.status_code, r.json()["code"]) == (404, "upload-gone")
    monkeypatch.setattr(catalog, "MAX_BUNDLE", 10)
    r = _send(admin, link_id, up, b"x" * 11)
    assert (r.status_code, _errors(r)) == (413, [("bundle", "bundle-too-large")])
    up = _start(admin, link_id, dev=True).json()["id"]
    clock.fix(clock.now() + dt.timedelta(hours=2))
    try:
        r = _send(admin, link_id, up, b"x")
    finally:
        clock.fix(None)
    assert (r.status_code, r.json()["code"]) == (404, "upload-gone")
    from moolakata.releases import upload

    up = _start(admin, link_id, dev=True).json()["id"]
    upload._ARRIVING.add(link_id)
    try:
        assert _start(admin, link_id, dev=True).json()["code"] == "upload-under-way"
        assert _send(admin, link_id, up, b"x").json()["code"] == "upload-under-way"
    finally:
        upload._ARRIVING.discard(link_id)
    _set(server, link_id, state="ended")
    assert _start(admin, link_id, dev=True).status_code == 409
    assert _start(admin, "Link_nope", dev=True).status_code == 404


def test_an_upload_whose_record_is_gone_or_damaged_has_expired(server, setup):  # noqa: F811
    from moolakata.releases import upload

    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    record = upload.staging(server.config.data_dir, link_id) / "upload.json"
    for damage in ("not json", "{}", '{"endsAt": 5}', None):
        up = _start(admin, link_id, dev=True).json()["id"]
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
        r = _upload(admin, link_id, data, dev=True)
    assert (r.status_code, _errors(r)) == (422, [("bundle", "bundle-unusable")])
    assert r.json()["errors"][0]["message"] == (
        "Cannot be installed here: no room left on the data volume."
    )
    # A server of an architecture no release is built for installs none.
    monkeypatch.setattr(upload, "this_arch", lambda: None)
    r = _upload(admin, link_id, data, dev=True)
    assert (r.status_code, _errors(r)) == (422, [("bundle", "no-arch")])
    assert catalog.dev_build(server.config.data_dir, link_id, "1.6.0-dev") is None


@pytest.mark.parametrize(
    "record",
    [
        {"devBuild": True},
        {"devBuild": True, "uploadedAt": "yesterday", "uploadedBy": SYSTEM},
        {"devBuild": True, "uploadedAt": 5, "uploadedBy": SYSTEM},
    ],
)
def test_a_dev_builds_record_that_does_not_say_who_and_when_shows_none(record):
    from moolakata.ui.links import dev_build_out

    assert dev_build_out(None, record) is None


def test_a_source_that_moved_on_meanwhile_is_refused(server, setup, tmp_path):  # noqa: F811
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    up = _start(admin, link_id, dev=True).json()["id"]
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


def test_a_dev_build_goes_with_its_link(server, setup, tmp_path):  # noqa: F811
    """S11.10.2.3: a link ended takes its dev build and that build's worker with it."""
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion="1.6.0-dev")
    assert _upload(admin, link_id, _bundle(tmp_path, "1.6.0-dev"), dev=True).status_code == 200
    pool = workers.workers(server)
    key = workers.worker_key("1.6.0-dev", link_id)
    pool.by_release[key] = workers.Worker(["true"], {})
    assert admin.post(f"/ui/api/settings/links/{link_id}/end").status_code == 200
    assert catalog.dev_build(server.config.data_dir, link_id, "1.6.0-dev") is None
    left = catalog.root(server.config.data_dir) / "dev" / link_id
    assert not left.exists() or not list(left.iterdir()), "its folder gone"
    assert key not in pool.by_release, "its worker stopped"


@pytest.mark.parametrize(
    "state,why,step",
    [
        (
            workers.FAILED,
            "Courier is not paired",
            "it could not be fetched: Courier is not paired; upload MoolaKata 1.6.0 in "
            "Settings › Linked Servers",
        ),
        (
            workers.FAILED,
            None,
            "it could not be fetched; upload MoolaKata 1.6.0 in Settings › Linked Servers",
        ),
        (
            workers.NO_CONSENT,
            None,
            "allow downloads or upload MoolaKata 1.6.0 in Settings › Linked Servers",
        ),
        (workers.UNPUBLISHED, None, "upload MoolaKata 1.6.0 in Settings › Linked Servers"),
        (workers.DOWNLOADING, None, "downloading it"),
    ],
)
def test_the_sync_line_names_upload_as_a_way_to_supply_the_release(state, why, step):
    """S11.9.5.5, S11.10.4: at the inbox's cap, every release that cannot run but one on its
    way names upload, a failed download's reason first."""
    assert workers.Release("1.6.0", state, why).step() == step
