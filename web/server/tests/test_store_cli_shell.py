"""`moolakata db shell` (requirements S14.7, S15.4.7), run in-process on the data folder its
`--config` names: as a one-off container's first process it asks before going on, since
Docker's log keeps what it shows; under `exec` it opens at once."""

import argparse
import os

import pytest

from moolakata.store import cli as db_cli
from moolakata.store import maintenance

ASKED = (
    "Docker's log will keep what this shows (run with `docker compose exec` to keep it out); "
    "go on? [y/N] "
)


@pytest.fixture
def named(keyed_config, master_key, tmp_path, monkeypatch):
    """A config file naming the data folder, given as `--config`, and the phrase as typed. The
    shell itself, an interactive SQL prompt, is the boundary: it records what it was opened on."""
    path = tmp_path / "moolakata.toml"
    path.write_text(
        '[server]\nname = "test"\n'
        f'[paths]\ndata = "{keyed_config.data_dir}"\nbackups = "{keyed_config.backup_dir}"\n'
        f'socket = "{keyed_config.socket_path}"\n'
    )
    monkeypatch.delenv("MOOLAKATA_CONFIG", raising=False)
    monkeypatch.setattr(db_cli, "read_phrase", lambda prompt=None: master_key)
    opened: list[tuple] = []
    monkeypatch.setattr(
        maintenance, "shell", lambda config, key: opened.append((config.path, key)) or 0
    )
    return argparse.Namespace(config=str(path)), opened


def _queued(config) -> list[tuple[str, dict]]:
    taken = maintenance.take_host_events(config)
    maintenance.host_events_taken(config)
    return [(e["kind"], e["detail"]) for e in taken]


def _first_process(monkeypatch, answer: str) -> list:
    """Run as the container's first process, answering `answer`; returns the questions."""
    asked: list = []
    monkeypatch.setattr(os, "getpid", lambda: 1)
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or answer)
    return asked


@pytest.mark.parametrize("answer", ["y", " Y ", "yes", "YES"])
def test_db_shell_as_the_containers_first_process_goes_on_once_told(
    named, keyed_config, master_key, monkeypatch, answer
):
    """y or yes, in any case and with spaces around it, goes on: the shell opens on the
    database the named config's data folder holds, and Activity hears of it."""
    args, opened = named
    asked = _first_process(monkeypatch, answer)
    assert db_cli._shell(args) == 0
    assert asked == [ASKED]
    assert opened == [(keyed_config.data_dir.parent / "moolakata.toml", master_key)]
    assert _queued(keyed_config) == [("db.shell", {})]


@pytest.mark.parametrize("answer", ["", "n", "no", "yy"])
def test_db_shell_as_the_containers_first_process_stops_on_anything_else(
    named, keyed_config, monkeypatch, answer
):
    """No is the default: anything but y or yes stops it, opening nothing and queuing nothing."""
    args, opened = named
    asked = _first_process(monkeypatch, answer)
    assert db_cli._shell(args) == 1
    assert asked == [ASKED]
    assert opened == []
    assert _queued(keyed_config) == []
