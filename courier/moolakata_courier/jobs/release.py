"""A release's files (requirements S19.7.4, S11.10.2.1): for a link whose admin allowed
downloads, the server asks for a release by its version and its architecture. Courier asks
GitHub for the release by its tag, then downloads the bundle's attestation and the bundle from
the release's files (S17.10.2), and passes them to the server as they arrive, the attestation
first, each with the length GitHub lists for it, keeping neither (courier/protocol.md §4.7.4).

Courier is never trusted on whether a bundle is genuine: the server checks the bundle against
its attestation, and the release's date against the transparency log, itself (S11.10.3). What
Courier checks here is only what keeps a call to its hosts and sizes: GitHub's own hosts, at
most three redirects from a release's file to the host that serves it, each checked as the
first, a bundle of at most 1 GB and an attestation of at most 1 MB (S19.3.4)."""

import json
import re
from urllib.parse import urlsplit

import httpx

from .. import egress
from ..calls import Call, Streamed, register
from ..signing import Refused

REPOSITORY = "MojoKata/MoolaKata"
API = f"https://api.github.com/repos/{REPOSITORY}/releases/tags/v{{version}}"
DOWNLOAD = f"https://github.com/{REPOSITORY}/releases/download/v{{version}}/{{name}}"
# GitHub's API for the release, its downloads, and the hosts GitHub sends a download on to.
HOSTS = frozenset(
    {
        "api.github.com",
        "github.com",
        "release-assets.githubusercontent.com",
        "objects.githubusercontent.com",
    }
)
MAX_BUNDLE = 1024 * 1024 * 1024
MAX_ATTESTATION = 1024 * 1024
REDIRECTS = 3
# A published release's version (S17.10.2.2), and the architectures a release is built for.
VERSION = re.compile(r"\d{1,5}\.\d{1,5}\.\d{1,5}")
ARCHES = ("amd64", "arm64")


def bundle_name(version: str, arch: str) -> str:
    return f"moolakata-{version}-{arch}.bundle.tar"


def _failed(message: str) -> Refused:
    return Refused("github-failed", message, 502)


def _get(client: httpx.Client, url: str) -> httpx.Response:
    """GET, read as a stream, following GitHub's redirects from a release's file to the host
    that serves it, at most three, each to one of GitHub's hosts over https (S19.3.4)."""
    for _ in range(REDIRECTS + 1):
        parts = urlsplit(url)
        if parts.scheme != "https" or (parts.hostname or "") not in HOSTS:
            raise _failed(
                "Not followed: GitHub sent the download somewhere other than its own hosts."
            )
        try:
            r = client.send(client.build_request("GET", url), stream=True)
        except egress.Refused as e:
            raise _failed(f"GitHub could not be reached: {e}") from None
        except httpx.HTTPError as e:
            raise _failed(f"GitHub could not be reached: {type(e).__name__}.") from None
        if r.status_code in (301, 302, 303, 307, 308) and "location" in r.headers:
            r.close()
            url = str(httpx.URL(url).join(r.headers["location"]))
            continue
        return r
    raise _failed("GitHub sent the download round too many times.")


def _assets(courier, version: str) -> dict[str, int]:
    """The release's files by name, each with the size GitHub lists: `not-published` when
    GitHub has no published release of that tag."""
    with egress.Client(courier.guard, HOSTS) as client:
        r = _get(client, API.format(version=version))
        try:
            if r.status_code == 404:
                raise Refused("not-published", f"Version {version} is not a published release.")
            if r.status_code != 200:
                raise _failed(f"GitHub did not give the release: it answered {r.status_code}.")
            try:
                doc = json.loads(r.read())
            except (httpx.HTTPError, egress.TooLarge, ValueError) as e:
                raise _failed(f"GitHub's answer for the release cannot be read: {e}") from None
        finally:
            r.close()
    if not isinstance(doc, dict) or not isinstance(doc.get("assets"), list):
        raise _failed("GitHub's answer for the release is not in the shape it gives.")
    if doc.get("draft") is not False or not doc.get("published_at"):
        raise Refused("not-published", f"Version {version} is not a published release.")
    out = {}
    for a in doc["assets"]:
        if isinstance(a, dict) and isinstance(a.get("name"), str):
            size = a.get("size")
            if isinstance(size, int) and not isinstance(size, bool) and size >= 0:
                out[a["name"]] = size
    return out


def _opened(courier, url: str, size: int, limit: int) -> tuple[httpx.Client, httpx.Response]:
    """A file of the release, its answer opened and its length checked against the size GitHub
    listed, before anything of it is passed on."""
    client = egress.Client(courier.guard, HOSTS, max_bytes=limit)
    try:
        r = _get(client, url)
    except Exception:
        client.close()
        raise
    length = r.headers.get("content-length")
    if r.status_code != 200 or (length is not None and length != str(size)):
        r.close()
        client.close()
        if r.status_code != 200:
            raise _failed(f"GitHub did not give the download: it answered {r.status_code}.")
        raise _failed("GitHub's download is not the size its release lists.")
    return client, r


def _exactly(r: httpx.Response, size: int):
    """A file's bytes as they arrive, exactly `size` of them: more or fewer cuts the answer
    off, so the server takes nothing of it."""
    n = 0
    for chunk in r.iter_bytes():
        n += len(chunk)
        if n > size:
            raise ValueError("GitHub's download is longer than its release lists")
        yield chunk
    if n != size:
        raise ValueError("GitHub's download ended before its length")


def _release(courier, call: dict) -> Streamed:
    version, arch = call.get("version"), call.get("arch")
    if not isinstance(version, str) or not VERSION.fullmatch(version) or arch not in ARCHES:
        raise Refused(
            "release-invalid",
            "A release must be asked for by a published version and architecture.",
        )
    name = bundle_name(version, arch)
    proof = name + ".sigstore.json"
    assets = _assets(courier, version)
    if name not in assets:
        raise Refused("not-built", f"Version {version} has no bundle for {arch}.")
    if proof not in assets:
        raise Refused("no-attestation", f"Version {version} has no attestation beside its bundle.")
    if assets[name] > MAX_BUNDLE or assets[proof] > MAX_ATTESTATION:
        raise Refused(
            "release-too-large", "Too large: the release lists a file larger than one can be."
        )
    url = lambda n: DOWNLOAD.format(version=version, name=n)  # noqa: E731
    client, r = _opened(courier, url(proof), assets[proof], MAX_ATTESTATION)
    try:
        attestation = b"".join(_exactly(r, assets[proof]))
    except (httpx.HTTPError, egress.TooLarge, ValueError) as e:
        raise _failed(f"The attestation could not be downloaded: {e}") from None
    finally:
        r.close()
        client.close()
    # The bundle is opened before the answer starts, so a refusal is still a plain answer.
    client, r = _opened(courier, url(name), assets[name], MAX_BUNDLE)

    def parts():
        yield attestation
        yield from _exactly(r, assets[name])

    def close() -> None:
        r.close()
        client.close()

    head = {
        "version": version,
        "arch": arch,
        "files": [
            {"name": "attestation", "length": len(attestation)},
            {"name": "bundle", "length": assets[name]},
        ],
    }
    return Streamed(head, parts(), close)


register(Call("release", _release, job=True, hosts=lambda body: HOSTS))
