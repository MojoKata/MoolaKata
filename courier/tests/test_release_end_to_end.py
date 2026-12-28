"""A release fetched through Courier for a real MoolaKata (requirements S19.7.4, S11.10.2.1,
S11.10.3): the server asks Courier, whose listener passes the bundle and its attestation on in
chunks as GitHub (stood in for here) sends them, and the server writes them to its own folder,
checks the Courier key's signature over every byte, then the attestation itself, and installs
the bundle as the release's attested entry in the repository of releases (S11.10.2), dated by
the transparency log. Courier is never trusted on whether a bundle is
genuine: a bundle that does not check against its attestation is refused whatever Courier
says, and an answer cut off part-way installs nothing."""

import hashlib
import json

import httpx
import pytest
from moolakata_courier import egress
from moolakata_courier.jobs import release as courier_release
from test_end_to_end import paired  # noqa: F401 - the fixture
from test_release_bundles import LOGGED, VERSION, Signer, _inputs

from moolakata.releases import attest, bundle, bundle_name, catalog, this_arch

ARCH = this_arch() or "amd64"
NAME = bundle_name(VERSION, ARCH)


class GitHub(httpx.BaseTransport):
    """GitHub, as Courier's sockets would reach it: the release, then its files."""

    def __init__(self, files: dict[str, bytes], published: bool = True, cut: bool = False):
        self.files, self.published, self.cut = files, published, cut

    def handle_request(self, request):
        url = str(request.url)
        if url.startswith("https://api.github.com/"):
            if not self.published:
                return httpx.Response(404)
            assets = [{"name": n, "size": len(b)} for n, b in self.files.items()]
            body = {
                "draft": False,
                "published_at": "2026-11-02T10:00:00Z",
                "assets": assets,
            }
            return httpx.Response(200, json=body)
        name = url.rsplit("/", 1)[1]
        if request.url.host == "github.com":
            to = f"https://release-assets.githubusercontent.com/{name}"
            return httpx.Response(302, headers={"location": to})
        data = self.files[name]
        if self.cut and name == NAME:
            return httpx.Response(200, content=iter([data[: len(data) // 2]]))
        return httpx.Response(200, content=data)


@pytest.fixture
def made(tmp_path):
    wheels, lock, ui = _inputs(tmp_path)
    return bundle.make(tmp_path / "out", VERSION, ARCH, wheels, lock, ui).read_bytes()


@pytest.fixture
def signer():
    return Signer()


def stand_in(monkeypatch, courier, gh: GitHub) -> None:
    monkeypatch.setattr(egress, "network", lambda guard, hosts, typed: gh)
    courier.guard = egress.Guard(lambda host: ["140.82.112.3"], own=())


def files(made: bytes, signer, attested: bytes | None = None) -> dict[str, bytes]:
    digest = hashlib.sha256(attested if attested is not None else made).hexdigest()
    proof = json.dumps(signer.attest(NAME, digest)).encode()
    return {NAME: made, NAME + ".sigstore.json": proof}


def test_a_release_is_fetched_through_courier_checked_dated_and_installed(
    server,
    paired,  # noqa: F811
    courier,
    monkeypatch,
    made,
    signer,
):
    stand_in(monkeypatch, courier, GitHub(files(made, signer)))
    entry_id = catalog.fetch(server, VERSION, signer.trust)
    with server.db.read(unscoped="test") as s:
        entry = catalog.entry_of(s, VERSION, ARCH)
        assert (entry.id, entry.attested, entry.source) == (entry_id, True, "download")
        assert entry.publishedAt == LOGGED, "dated by the log, not by GitHub"
    dest = catalog.folder(server.config.data_dir, entry_id)
    assert catalog.known_date(server.config.data_dir, VERSION)[0] == LOGGED
    assert (dest / "site" / "moolakata" / "links" / "worker.py").is_file()
    assert courier.last["release"]["outcome"] == "ok"
    assert not list(catalog.root(server.config.data_dir).glob(".fetch-*")), "nothing left behind"
    assert "github.com" not in server.guard.snapshot()[0], "the server reaches no GitHub host"


def test_a_bundle_courier_carries_that_does_not_check_is_refused(
    server,
    paired,  # noqa: F811
    courier,
    monkeypatch,
    made,
    signer,
):
    stand_in(monkeypatch, courier, GitHub(files(made, signer, attested=made + b"other")))
    with pytest.raises(attest.AttestError, match="another file"):
        catalog.fetch(server, VERSION, signer.trust)
    assert not catalog.has_attested(server, VERSION)


def test_an_answer_cut_off_part_way_installs_nothing(
    server,
    paired,  # noqa: F811
    courier,
    monkeypatch,
    made,
    signer,
):
    stand_in(monkeypatch, courier, GitHub(files(made, signer), cut=True))
    with pytest.raises(catalog.FetchError, match="cut off"):
        catalog.fetch(server, VERSION, signer.trust)
    assert not catalog.has_attested(server, VERSION)
    assert not list(catalog.root(server.config.data_dir).glob(".fetch-*"))
    assert courier.last["release"]["outcome"] == "failed"


def test_a_release_github_never_published_is_said_and_not_asked_again_that_day(
    server,
    paired,  # noqa: F811
    courier,
    monkeypatch,
    made,
    signer,
):
    gh = GitHub(files(made, signer), published=False)
    stand_in(monkeypatch, courier, gh)
    with pytest.raises(catalog.FetchError, match="not a published release"):
        catalog.fetch(server, VERSION, signer.trust)
    assert catalog.known_date(server.config.data_dir, VERSION) == (None, True)
    gh.published = True
    courier.last.clear()
    with pytest.raises(catalog.FetchError, match="not a published release"):
        catalog.fetch(server, VERSION, signer.trust)
    assert courier.last == {}, "Courier not asked again within the day"


def test_a_bundle_past_a_bundles_ceiling_is_refused_by_courier(
    server,
    paired,  # noqa: F811
    courier,
    monkeypatch,
    made,
    signer,
):
    stand_in(monkeypatch, courier, GitHub(files(made, signer)))
    monkeypatch.setattr(courier_release, "MAX_BUNDLE", 10)
    with pytest.raises(catalog.FetchError, match="larger than one can be"):
        catalog.fetch(server, VERSION, signer.trust)


def test_no_courier_paired_fetches_nothing(server):
    with pytest.raises(catalog.FetchError, match="Courier is not paired"):
        catalog.fetch(server, VERSION)
