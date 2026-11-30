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
