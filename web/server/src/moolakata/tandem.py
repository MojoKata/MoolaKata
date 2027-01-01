"""The release the server, Courier and the Connector share (requirements S13.6, S18.4.3,
S19.5.4): they are updated in tandem, so each speaks only to its own release. A call and an
answer name their release in `MK-Version`, web/VERSION's string, a `-dev` build counting as its
version. The link protocol spans releases and keeps its number (link-protocol.md §5)."""

from . import paths

HEADER = "MK-Version"


def ours() -> str:
    return paths.version()


def release(version: str | None) -> str:
    """The release a version string names: a `-dev` build is its version's."""
    return (version or "").strip().removesuffix("-dev")


def same(theirs: str | None) -> bool:
    return bool(theirs) and release(theirs) == release(ours())


def _parts(version: str) -> tuple[int, ...]:
    return tuple(int(p) if p.isdigit() else 0 for p in release(version).split("."))


def newer(theirs: str) -> bool:
    """Whether the other side's release is the later one, so this server is the one to update."""
    return _parts(theirs) > _parts(ours())


def values(other: str, theirs: str) -> dict:
    """A refusal's values for another release: the other side's, named `other` (courier,
    connector), this server's, and which of the two is newer, the one the other updates to."""
    return {other: theirs[:40], "server": ours(), "newer": other if newer(theirs) else "server"}
