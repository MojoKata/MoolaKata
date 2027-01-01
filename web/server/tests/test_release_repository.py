"""The repository of releases (requirements S11.7.5, S11.10.2, S12.11.1): one entry per version
and build, listed in Settings › Linked Servers' Releases grid with the links whose copy
each draws; kept until an admin removes it, which is refused while a link uses it; and an
alert to admins while an entry draws no copy."""

import pytest
from test_copies import setup  # noqa: F401 - the fixture
from test_release_bundles import LOGGED
from test_release_upload import _build, _bundle, _entry, _feed, _link, _other, _set, _upload

from moolakata import alerts
from moolakata import words as msg
from moolakata.links import workers
from moolakata.releases import catalog
from moolakata.said import Said


def _grid(admin) -> list[dict]:
    r = admin.get("/ui/api/settings/releases")
    assert r.status_code == 200, r.text
    return r.json()["items"]


def _remove(admin, entry, version=None):
    return admin.delete(
        f"/ui/api/settings/releases/{entry.id}",
        headers={"If-Match": str(entry.version if version is None else version)},
    )


def _unused(server) -> list[Said]:
    with server.db.read(unscoped="test") as s:
        return [c.title for c in alerts.releases_unused(s, server)]


def test_the_releases_grid_lists_each_entry_with_the_links_it_draws(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    link_id, admin, jane, _ = setup
    data = _bundle(tmp_path, "1.6.0-dev")
    build = _build(tmp_path, data)
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=build)
    _other(server, "doe-kids", "1.6.0-dev", build)
    assert _upload(admin, data, unattested=True).status_code == 200
    [row] = _grid(admin)
    entry = _entry(server, "1.6.0-dev")
    assert row["id"] == entry.id
    assert (row["release"], row["arch"], row["build"]) == ("1.6.0-dev", entry.arch, build)
    assert row["version"] == entry.version, "the row's, which Remove is made against"
    assert (row["attested"], row["publishedAt"], row["source"]) == (False, None, "upload")
    assert row["by"] == "Ada Admin"
    assert row["links"] == ["doe-kids", "doe-parents"], "each by its name, as links sort"
    assert jane.get("/ui/api/settings/releases").status_code == 403, "an admin's"


def test_an_entry_in_use_is_not_removed_and_one_unused_is_alerted_until_removed(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0-dev")
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=_build(tmp_path, data))
    assert _upload(admin, data, unattested=True).status_code == 200
    entry = _entry(server, "1.6.0-dev")
    catalog.drew(server, entry.id)  # as its worker opens the copy (S11.7.5)
    entry = _entry(server, "1.6.0-dev")
    assert _unused(server) == [], "drawing its link's copy"
    r = _remove(admin, entry)
    assert (r.status_code, r.json()["code"]) == (409, "release-in-use")
    assert (r.json()["code"], r.json()["values"]["n"]) == ("release-in-use", 1)
    assert r.json()["detail"] == msg.text("release-in-use", r.json()["values"])
    pool = workers.workers(server)
    pool.by_release[entry.id] = workers.Worker(["true"], {})
    # Its source moves on: the entry stays, unused, and admins are told (S12.11.1).
    _set(server, link_id, peerVersion="1.7.0-dev", peerBuild="c" * 64)
    assert _entry(server, "1.6.0-dev").id == entry.id
    said = {"release": "1.6.0-dev", "build": entry.build[:8]}
    assert _unused(server) == [Said("alert.release-unused-title", said)]
    r = _remove(admin, entry, entry.version + 1)
    assert (r.status_code, r.json()["code"]) == (412, "release-stale"), "made against its version"
    r = _remove(admin, entry)
    assert r.status_code == 200, r.text
    assert r.json()["deleted"]["id"] == entry.id and r.json()["parent"] is None
    assert _entry(server, "1.6.0-dev") is None
    assert not catalog.folder(server.config.data_dir, entry.id).exists(), "its files gone"
    assert entry.id not in pool.by_release, "its worker stopped"
    assert _unused(server) == [], "resolved with it"
    removed = f"Ada Admin removed version 1.6.0-dev build {entry.build[:8]} (not attested) "
    removed += "from the releases"
    assert removed in _feed(admin)
    r = _remove(admin, entry)
    assert (r.status_code, r.json()["code"]) == (404, "release-not-found")


def test_an_entry_stays_when_the_link_it_drew_ends(server, setup, tmp_path):  # noqa: F811
    """S11.7.5: kept until an admin removes it, whatever happens to its links."""
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0-dev")
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=_build(tmp_path, data))
    assert _upload(admin, data, unattested=True).status_code == 200
    catalog.drew(server, _entry(server, "1.6.0-dev").id)  # its worker opened the copy
    entry = _entry(server, "1.6.0-dev")
    assert admin.post(f"/ui/api/settings/links/{link_id}/end").status_code == 200
    assert _entry(server, "1.6.0-dev").id == entry.id
    assert (catalog.folder(server.config.data_dir, entry.id) / "installed.json").is_file()
    assert _grid(admin)[0]["links"] == []
    assert len(_unused(server)) == 1


def test_a_link_on_this_servers_own_release_uses_no_entry(server, setup):  # noqa: F811
    link_id, admin, _, _ = setup
    _set(server, link_id, peerVersion=server.version, peerBuild=server.build)
    with server.db.read(unscoped="test") as s:
        assert catalog.uses(server, s) == {}
    assert _grid(admin) == []


def test_an_entry_is_named_by_its_version_and_whether_it_is_attested():
    assert catalog.named("1.6.0", True) == "version 1.6.0 (attested)"
    assert catalog.named("1.6.0-dev", False) == "version 1.6.0-dev (not attested)"
    assert catalog.named("1.6.0", False, "ab" * 32) == "version 1.6.0 build abababab (not attested)"
    values = catalog.in_use(["doe-parents", "doe-kids"])
    assert msg.text("release-in-use", values) == (
        "Release not removed: the copies from doe-parents and doe-kids are drawn by it"
    )


def test_an_entry_that_never_drew_a_copy_raises_no_alert(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    """S11.7.5, S12.11.1: an upload waiting to be chosen, or one made ahead of a source's
    upgrade, raises nothing: the grid's count shows it unused. An entry counts as having drawn
    a copy once its worker opened one (`test_linked_pages`), and the alerts' evaluation marks
    nothing itself."""
    link_id, admin, _, _ = setup
    # Waiting to be chosen: a source that names no build.
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=None)
    assert _upload(admin, _bundle(tmp_path, "1.6.0-dev"), unattested=True).status_code == 200
    assert _entry(server, "1.6.0-dev").drewAt is None
    assert _unused(server) == [], "never drew a copy"
    # Made ahead of the source's upgrade: its build, before the source runs it.
    ahead = _bundle(tmp_path, "1.7.0-dev")
    _set(server, link_id, peerVersion="1.6.0", peerBuild="c" * 64)
    assert _upload(admin, ahead, unattested=True).status_code == 200
    _set(server, link_id, peerVersion="1.7.0-dev", peerBuild=_build(tmp_path, ahead))
    assert workers.release(server, _link(server, link_id)).ready
    alerts.evaluate(server)
    assert _entry(server, "1.7.0-dev").drewAt is None, "no copy opened in its worker yet"
    _set(server, link_id, peerVersion="1.8.0-dev", peerBuild="d" * 64)
    assert _unused(server) == []
    # Marked once, its first time: a later draw keeps the first.
    catalog.drew(server, _entry(server, "1.7.0-dev").id)
    first = _entry(server, "1.7.0-dev").drewAt
    catalog.drew(server, _entry(server, "1.7.0-dev").id)
    assert _entry(server, "1.7.0-dev").drewAt == first
    catalog.drew(server, "Rels_none")  # gone meanwhile: nothing to mark
    said = {"release": "1.7.0-dev", "build": _entry(server, "1.7.0-dev").build[:8]}
    assert _unused(server) == [Said("alert.release-unused-title", said)]


def test_an_attested_entry_replacing_one_that_drew_a_copy_keeps_that_it_drew(
    server,
    setup,  # noqa: F811
    tmp_path,
):
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0")
    _set(server, link_id, peerVersion="1.6.0", peerBuild=_build(tmp_path, data))
    assert _upload(admin, data, unattested=True).status_code == 200
    assert _entry(server, "1.6.0").drewAt is None, "no copy opened in its worker yet"
    catalog.drew(server, _entry(server, "1.6.0").id)
    path = tmp_path / "again.tar"
    path.write_bytes(data)
    _set(server, link_id, peerVersion="1.6.1", peerBuild="e" * 64)
    catalog.store(server, path, "1.6.0", _entry(server, "1.6.0").arch, published=LOGGED, by=None)
    now = _entry(server, "1.6.0")
    assert now.attested and now.drewAt is not None
    assert len(_unused(server)) == 1


def test_a_drawn_entry_not_written_is_written_at_the_next_draw(
    server,
    setup,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    """S11.7.5: the draw's write that fails fails its draw, and the next draw writes it; one
    written is not written again in the same run."""
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0-dev")
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=_build(tmp_path, data))
    assert _upload(admin, data, unattested=True).status_code == 200
    entry_id = _entry(server, "1.6.0-dev").id

    def locked(*a, **kw):
        raise RuntimeError("database is locked")

    with monkeypatch.context() as m:
        m.setattr(server.db, "tx", locked)
        with pytest.raises(RuntimeError):
            catalog.drew(server, entry_id)
    assert entry_id not in catalog.drawn_of(server.config.data_dir).seen
    assert _entry(server, "1.6.0-dev").drewAt is None
    catalog.drew(server, entry_id)
    assert entry_id in catalog.drawn_of(server.config.data_dir).seen
    assert _entry(server, "1.6.0-dev").drewAt is not None
    with monkeypatch.context() as m:
        m.setattr(server.db, "tx", locked)
        catalog.drew(server, entry_id)  # written in this run: no write is opened
