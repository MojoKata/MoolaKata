"""How a release serves its browser app's files (requirements S17.3.5, S11.10.1): which of
web/ui's folders the browser may load, their types and caching, and its page, index.html,
templated with where its files are. This server serves its own pages by these rules
(`static.py`), and a linked copy's worker serves its release's pages by its own release's
(`links/window.py`): so this module reads no path of the server's, which an installed release
doesn't have."""

import re
from pathlib import Path

# The directories of web/ui the browser may load; tests, the mockup builder and the vendored
# tarballs stay on the server.
SERVED_DIRS = frozenset(
    {
        "kit",
        "app",
        "api",
        "store",
        "screens",
        "components",
        "charts",
        "account-types",
        "styles",
        "assets",
        "guides",
        "vendor",
    }
)
# The ui-kit's own tests and pages (S17.3.10.4) are for its checks and the Pages site, not the app.
KIT_NOT_SERVED = frozenset({"tests", "pages"})
TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".png": "image/png",
    ".md": "text/markdown; charset=utf-8",
    ".json": "application/json",
}
YEAR = "public, max-age=31536000, immutable"
# A release's version, three numbers: only its files are kept a year (S17.3.5, S17.10.2.2).
RELEASE = re.compile(r"\d+\.\d+\.\d+")


def fill(template: str, *, version: str, base: str, nonce: str, dev: bool, shots: bool) -> str:
    """index.html for one page: its release, where that release's files are, the import map's
    nonce, and the dev and screenshot marks."""
    return (
        template.replace("{{base}}", base)
        .replace("{{version}}", version)
        .replace("{{nonce}}", nonce)
        .replace("{{dev}}", "1" if dev else "")
        .replace("{{shots}}", "1" if shots else "")
    )


def has_shots(ui: Path) -> bool:
    """Whether the help guides' screenshots are here: a release has them from CI, a checkout
    only once made or downloaded (S12.7.5); without them a guide shows none."""
    return any((ui / "guides" / "shots").glob("*.png"))


def served(ui: Path, rel: str) -> Path | None:
    """The file `rel` names under `ui` when the browser may load it, else None."""
    parts = rel.split("/")
    if not parts or parts[0] not in SERVED_DIRS or any(p in ("", ".", "..") for p in parts):
        return None
    if parts[0] == "vendor" and len(parts) < 3:
        # Only what vendor.py unpacked: not the tarballs, the manifest or the script.
        return None
    if parts[0] == "kit" and len(parts) > 2 and parts[1] in KIT_NOT_SERVED:
        return None
    target = (ui / rel).resolve()
    if not target.is_relative_to(ui) or not target.is_file() or target.suffix not in TYPES:
        return None
    return target


def cache(version: str, dev: bool) -> str:
    """A release's files are kept a year; a -dev build's and the dev server's change under one
    version, so they are asked for again each time."""
    return YEAR if RELEASE.fullmatch(version) and not dev else "no-cache"
