"""Where the app's own files are: the server runs from the repository's layout, in a checkout
and in the image alike (/opt/moolakata mirrors it)."""

from pathlib import Path

PACKAGE = Path(__file__).resolve().parent


def root_of(package: Path) -> Path:
    """The repository's root (or the image's): the nearest folder above the package holding
    web/VERSION. Found by what it holds, not a fixed number of levels up, since a mutation run
    imports the code from web/server/mutants/src (docs/mutation-testing.md)."""
    for at in package.parents:
        if (at / "web" / "VERSION").is_file():
            return at
    raise RuntimeError(f"no folder above {package} holds web/VERSION")


ROOT = root_of(PACKAGE)
WEB = ROOT / "web"
UI = WEB / "ui"
VERSION_FILE = WEB / "VERSION"
DEMO = ROOT / "docs" / "mockups" / "MoolaKata-mock.html"


def version() -> str:
    return VERSION_FILE.read_text().strip()


# The release image's own build digest (S17.10.2): the SHA-256 of the manifest of the bundle
# built with it from one checkout, written beside web/VERSION by the Dockerfile.
BUILD_FILE = WEB / "BUILD"


def build() -> str | None:
    """This server's build digest, or None for one built outside the release workflow's
    Dockerfile (dev mode, a checkout), which reports none (S11.10.2)."""
    try:
        text = BUILD_FILE.read_text().strip()
    except OSError:
        return None
    return text if len(text) == 64 and all(c in "0123456789abcdef" for c in text) else None
