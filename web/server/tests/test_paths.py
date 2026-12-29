"""Where the app's own files are (`moolakata.paths`): the repository's root is found by what it
holds, so the code finds it from any folder it runs in: a checkout, the image, and a mutation
run's mutants/ (docs/mutation-testing.md), where the code sits a level deeper than in the
checkout."""

from pathlib import Path

import pytest

from moolakata import paths


def test_the_root_is_the_nearest_folder_above_the_package_holding_web_version(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "VERSION").write_text("1.0.0\n")
    checkout = tmp_path / "web" / "server" / "src" / "moolakata"
    mutants = tmp_path / "web" / "server" / "mutants" / "src" / "moolakata"
    image = tmp_path / "opt" / "moolakata" / "web" / "server" / "src" / "moolakata"
    (image.parents[2] / "VERSION").parent.mkdir(parents=True)
    (image.parents[2] / "VERSION").write_text("1.0.0\n")
    assert paths.root_of(checkout) == tmp_path
    assert paths.root_of(mutants) == tmp_path
    assert paths.root_of(image) == tmp_path / "opt" / "moolakata"


def test_a_package_in_no_repository_is_refused(tmp_path):
    with pytest.raises(RuntimeError, match="web/VERSION"):
        paths.root_of(tmp_path / "src" / "moolakata")


def test_the_paths_read_from_the_root_the_package_sits_below():
    """In a checkout the package is web/server/src/moolakata, the root three levels above it, as
    fixed levels read it; in a mutation run's mutants/, a level deeper, the same root."""
    below = paths.PACKAGE.relative_to(paths.ROOT).as_posix()
    assert below in ("web/server/src/moolakata", "web/server/mutants/src/moolakata")
    assert paths.WEB == paths.ROOT / "web" and paths.VERSION_FILE == paths.WEB / "VERSION"
    assert paths.VERSION_FILE.is_file() and (paths.ROOT / ".git").exists()
    assert paths.UI == paths.WEB / "ui" and paths.DEMO.is_file()
    assert Path(paths.__file__).parent == paths.PACKAGE


def test_the_build_digest_is_read_from_its_file_and_only_a_digest_taken(tmp_path, monkeypatch):
    """S11.10.2: the release image's build digest, written beside web/VERSION; a server built
    otherwise (no file, or one that holds no digest) reports none."""
    f = tmp_path / "BUILD"
    monkeypatch.setattr(paths, "BUILD_FILE", f)
    assert paths.build() is None, "none written"
    digest = "0123456789abcdef" * 4
    f.write_text(digest + "\n")
    assert paths.build() == digest
    for other in ("0123456789ABCDEF" * 4, digest[:-1], digest + "0", "g" * 64, ""):
        f.write_text(other)
        assert paths.build() is None, other
