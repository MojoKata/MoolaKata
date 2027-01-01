"""The release the connector and MoolaKata share (requirements S18.4.3, connector/protocol.md
§5): they are updated in tandem, so each speaks only to its own release. A call and an answer
name their release in `MK-Version`, the version string, a `-dev` build counting as its
version."""

HEADER = "MK-Version"


def release(version: str | None) -> str:
    """The release a version string names: a `-dev` build is its version's."""
    return (version or "").strip().removesuffix("-dev")


def same(theirs: str | None, ours: str) -> bool:
    return bool(theirs) and release(theirs) == release(ours)


def _parts(version: str) -> tuple[int, ...]:
    return tuple(int(p) if p.isdigit() else 0 for p in release(version).split("."))


def newer(theirs: str, ours: str) -> bool:
    """Whether the other side's release is the later one, so this side is the one to update."""
    return _parts(theirs) > _parts(ours)
