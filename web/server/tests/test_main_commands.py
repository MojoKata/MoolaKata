"""The `moolakata` command line: what each command runs, and what `--help` tells the host's
operator (the image's health check, S13.6; dev mode, S17.7)."""

import logging

import pytest

from moolakata import main, runtime
from moolakata.config import CONFIG_ENV, DEFAULT_CONFIG


def shown(capsys, monkeypatch, *argv: str) -> str:
    """`moolakata <argv> --help` as one line, however it wraps, and plain wherever it runs."""
    monkeypatch.setenv("NO_COLOR", "1")
    with pytest.raises(SystemExit) as done:
        main.parser().parse_args([*argv, "--help"])
    assert done.value.code == 0
    return " ".join(capsys.readouterr().out.split())


def test_each_command_runs_its_own_work():
    """`moolakata health` is the image's health check (S13.6, the Dockerfile's HEALTHCHECK);
    `serve`, `dev` and `openapi` each run theirs."""
    run = {
        "serve": main.cmd_serve,
        "dev": main.cmd_dev,
        "health": main.cmd_health,
        "openapi": main.cmd_openapi,
    }
    for name, func in run.items():
        args = main.parser().parse_args([name])
        assert (args.command, args.func) == (name, func)


def test_moolakata_help_names_itself_and_lists_its_commands_and_options(capsys, monkeypatch):
    """The operator learns the commands from `moolakata --help`: it is called `moolakata`
    however it was started (here, by pytest), and each command and option says what it is."""
    text = shown(capsys, monkeypatch)
    assert text.startswith("usage: moolakata [-h] [--config CONFIG] [-v] {serve,dev,health,")
    for line in (
        " MoolaKata server ",
        " serve run the server (the default) ",
        " dev run the server from a checkout, for development ",
        " health check that the running server answers ",
        " openapi print the API's OpenAPI document ",
        f" --config CONFIG the config file (default: the TOML in {CONFIG_ENV}, else "
        f"{DEFAULT_CONFIG}) ",
    ):
        assert line in text, line
    assert text.endswith(" -v, --verbose")


def test_moolakata_dev_help_says_what_each_option_takes_and_does(capsys, monkeypatch):
    """S17.7: `moolakata dev --help` names what each option takes and says what it does."""
    text = shown(capsys, monkeypatch, "dev")
    assert text.startswith(
        "usage: moolakata dev [-h] [--seed] [--stubs] [--peer] [--port PORT] [--data DATA] "
        "[--listen ADDR] [--hostname NAME] [--frozen WHEN] "
    )
    for line in (
        " --seed seed users and a year of data ",
        " --stubs use the stub price source ",
        " --peer a second server, for links ",
        " --port PORT --data ",
        " --data DATA where dev mode keeps its data (default web/.dev) ",
        " --listen ADDR the address to listen on (default 127.0.0.1; 0.0.0.0 for every interface) ",
        " --hostname NAME a name or address the certificate also covers, such as "
        "moolakata.loco (repeatable) ",
    ):
        assert line in text, line
    assert text.endswith(
        " --frozen WHEN a fixed clock and repeatable ids, for the generated mockup (an ISO time "
        "with zone)"
    )


@pytest.fixture
def moolakata(monkeypatch, tmp_path):
    """`moolakata <argv>` run whole, as its console script runs it (`main.main`), with a config
    file of a proxy server named `home`. What it would start is stood in for (`runtime.start`,
    the running server) and recorded by name. Its log is set up on a root with no handler, as
    at a start, the test run's own handlers set aside meanwhile; after the test the run's
    logging is put back."""
    toml = tmp_path / "moolakata.toml"
    toml.write_text(
        f'[server]\nname = "home"\nmode = "proxy"\n'
        f'[paths]\ndata = "{tmp_path}/d"\nbackups = "{tmp_path}/b"\n'
    )
    started = []

    async def start(config, seed=False):
        started.append(config.name)
        return 0

    monkeypatch.setattr(runtime, "start", start)
    root = logging.getLogger()
    level = root.level
    quieted = ("httpx", "httpcore", "hpack", "hypercorn.access", "alembic")
    levels = {name: logging.getLogger(name).level for name in quieted}
    made = []

    def run(*argv: str) -> int:
        capture = root.handlers[:]
        root.handlers.clear()
        try:
            return main.main([a.replace("CONFIG", str(toml)) for a in argv])
        finally:
            made.extend(root.handlers)
            root.handlers.extend(capture)

    run.started = started
    try:
        yield run
    finally:
        for handler in made:
            root.removeHandler(handler)
        root.setLevel(level)
        for name, was in levels.items():
            logging.getLogger(name).setLevel(was)


def test_moolakata_with_no_command_runs_the_server(moolakata):
    """`serve` is the default (its help says so): `moolakata` alone starts the server."""
    assert moolakata("--config", "CONFIG") == 0
    assert moolakata.started == ["home"]


def test_with_v_the_commands_log_takes_debug_lines(moolakata, capsys):
    """S13.7.9: `-v` adds debug lines to the log of whichever command it starts."""
    assert moolakata("-v", "--config", "CONFIG", "serve") == 0
    logging.getLogger("moolakata.auth").debug("a detail")
    assert capsys.readouterr().err.endswith(" DEBUG moolakata.auth a detail\n")


def test_a_refused_server_says_it_refuses_to_start_and_a_refused_command_that_it_refused(
    moolakata, capsys, tmp_path
):
    """A refusal is printed on stderr after what was refused, and the command exits with
    EX_CONFIG (78), which a service manager reads as a configuration it won't retry: the server,
    by `serve`, `dev` or no command at all, refuses to start; a one-off command (keys, db) is
    refused. The words after it are the refusal's own."""
    missing = tmp_path / "none.toml"
    said = f"config file {missing} does not exist"
    data = "/var/lib/moolakata/dev"
    for argv, printed in (
        (["--config", str(missing)], f"refusing to start: {said}"),
        (["--config", str(missing), "serve"], f"refusing to start: {said}"),
        (
            ["dev", "--data", data],
            "refusing to start: dev mode does not run on an installed server's data directory",
        ),
        (["--config", str(missing), "keys", "fingerprint"], f"refused: {said}"),
    ):
        assert moolakata(*argv) == main.EX_CONFIG == 78, argv
        assert capsys.readouterr() == ("", printed + "\n"), argv
    assert moolakata.started == []
