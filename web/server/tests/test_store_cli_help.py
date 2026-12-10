"""`moolakata db --help` (requirements S14.7, S15.4.7): the host's operator learns the `db`
commands from it, each listed with what it does, and each path argument with what it takes."""

import pytest

from moolakata.main import parser


@pytest.fixture
def shown(monkeypatch, capsys):
    """What `moolakata <argv> --help` prints, as one line however argparse wraps it, and
    without colour codes."""
    monkeypatch.setenv("NO_COLOR", "1")

    def show(*argv: str) -> str:
        with pytest.raises(SystemExit):
            parser().parse_args([*argv, "--help"])
        return " ".join(capsys.readouterr().out.split())

    return show


def test_db_help_says_what_each_command_and_its_path_does(shown):
    assert "db the database" in shown()
    listed = shown("db")
    for line in (
        "shell SQL against the encrypted database (on the host)",
        "backup make a verified backup now",
        "verify-backup check a backup is whole and opens with the phrase (the newest by default)",
        "restore restore a backup, with the server stopped",
    ):
        assert line in listed
    assert "path a backup folder" in shown("db", "verify-backup")
    assert "path the backup folder to restore, or a pre-upgrade/ copy's .db file" in shown(
        "db", "restore"
    )
