"""The workers that draw and migrate a linked copy with its source's own release (requirements
S11.10, S11.9.11). A seam: the apply calls `migrate` before a change from a later revision than
the copy's, and the worker's own module fills it in (See GH #634)."""


def migrate(srv, link, release) -> None:
    """Bring the copy to `release` (its `version` and schema `revision`) with that release's
    own revisions, before a change from it is applied (S11.9.11). Filled in with the workers
    (See GH #634)."""
