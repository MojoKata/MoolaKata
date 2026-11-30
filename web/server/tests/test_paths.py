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


def test_the_checkouts_paths_read_as_they_did_from_fixed_levels():
    assert paths.PACKAGE.parents[3] == paths.ROOT
    assert paths.WEB == paths.PACKAGE.parents[2] == paths.ROOT / "web"
    assert paths.VERSION_FILE.is_file() and (paths.ROOT / ".git").exists()
    assert paths.UI == paths.WEB / "ui" and paths.DEMO.is_file()
    assert Path(paths.__file__).parent == paths.PACKAGE
