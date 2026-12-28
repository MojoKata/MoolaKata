"""MoolaKata's own releases, as a linked copy's worker runs them (requirements S11.10, S17.10.2):
each release's bundle, one per architecture, attested by the release workflow, fetched from
GitHub with the receiving admin's consent, checked against its attestation and installed apart
from this server's own code."""

import platform

REPOSITORY = "MojoKata/MoolaKata"
WORKFLOW = ".github/workflows/release.yml"
# The architectures a release is built for (S17.8), by the names the images and bundles use.
ARCHES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


def this_arch() -> str | None:
    """This machine's architecture as a bundle names it; None where no release is built."""
    return ARCHES.get(platform.machine().lower())


def bundle_name(version: str, arch: str) -> str:
    """The bundle's file on the release (S17.10.2), the name its attestation's subject carries."""
    return f"moolakata-{version}-{arch}.bundle.tar"


def attestation_name(version: str, arch: str) -> str:
    """The bundle's attestation beside it on the release: a Sigstore bundle."""
    return bundle_name(version, arch) + ".sigstore.json"


def build_named(value) -> str | None:
    """A build digest as a peer names it (link-protocol.md §3.1): 64 lowercase hex digits, the
    SHA-256 of its bundle's manifest; anything else is no build at all."""
    if isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value):
        return value
    return None


def own_build(srv) -> dict:
    """This server's build, as its calls and answers name it beside its version: none for one
    built outside the release workflow (S11.10.2)."""
    build = getattr(srv, "build", None)
    return {"build": build} if build else {}


def published_kind(version: str) -> bool:
    """A version a release can have: `MAJOR.MINOR.PATCH`, never a `-dev` build's (S17.10.2.2)."""
    parts = version.split(".")
    return len(parts) == 3 and all(p.isdigit() and len(p) < 6 for p in parts)
