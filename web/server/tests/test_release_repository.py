"""The repository of releases (requirements S11.7.5, S11.10.2, S12.11.1): one entry per version
and build, listed in Settings › Linked Servers' Releases grid with the links whose copy
each draws; kept until an admin removes it, which is refused while a link uses it; and an
alert to admins while an entry draws no copy."""

from test_copies import setup  # noqa: F401 - the fixture
from test_release_upload import _build, _bundle, _entry, _feed, _other, _set, _upload

from moolakata import alerts
from moolakata.links import workers
from moolakata.releases import catalog


def _grid(admin) -> list[dict]:
    r = admin.get("/ui/api/settings/releases")
    assert r.status_code == 200, r.text
    return r.json()["items"]


def _remove(admin, entry, version=None):
    return admin.delete(
        f"/ui/api/settings/releases/{entry.id}",
        headers={"If-Match": str(entry.version if version is None else version)},
    )


def _unused(server) -> list[str]:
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
    assert _unused(server) == [], "drawing its link's copy"
    r = _remove(admin, entry)
    assert (r.status_code, r.json()["code"]) == (409, "release-in-use")
    assert r.json()["detail"] == "Must be unused: the copy from doe-parents is drawn by it."
    pool = workers.workers(server)
    pool.by_release[entry.id] = workers.Worker(["true"], {})
    # Its source moves on: the entry stays, unused, and admins are told (S12.11.1).
    _set(server, link_id, peerVersion="1.7.0-dev", peerBuild="c" * 64)
    assert _entry(server, "1.6.0-dev").id == entry.id
    words = f"Version 1.6.0-dev build {entry.build[:8]} draws no linked copy"
    assert _unused(server) == [words]
    r = _remove(admin, entry, entry.version + 1)
    assert (r.status_code, r.json()["code"]) == (412, "stale"), "made against its version"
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
    assert (r.status_code, r.json()["code"]) == (404, "not-found")


def test_an_entry_stays_when_the_link_it_drew_ends(server, setup, tmp_path):  # noqa: F811
    """S11.7.5: kept until an admin removes it, whatever happens to its links."""
    link_id, admin, _, _ = setup
    data = _bundle(tmp_path, "1.6.0-dev")
    _set(server, link_id, peerVersion="1.6.0-dev", peerBuild=_build(tmp_path, data))
    assert _upload(admin, data, unattested=True).status_code == 200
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
    assert catalog.in_use(["doe-parents", "doe-kids"]) == (
        "Must be unused: the copies from doe-parents and doe-kids are drawn by it."
    )
