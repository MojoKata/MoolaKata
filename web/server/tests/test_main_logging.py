"""The server's log (requirements S13.7.8, S13.7.9): what the `moolakata` command's log takes,
with and without `-v`, how each line reads, and the libraries kept out of it."""

import io
import logging
import re
import sys

import pytest

from moolakata import main

# The loggers the server quiets below a warning.
QUIETED = ("httpx", "httpcore", "hpack", "hypercorn.access", "alembic")


@pytest.fixture
def set_up(monkeypatch):
    """Sets the log up as the command does at its start, with none yet, writing to a stderr
    of the test's own, which it returns. The test run's own capture is set aside for it
    (basicConfig sets up only a log with no handler) and kept; after the test the run's
    logging is put back."""
    root = logging.getLogger()
    level = root.level
    levels = {name: logging.getLogger(name).level for name in QUIETED}
    made = []

    def set_up(*argv: str) -> io.StringIO:
        err = io.StringIO()
        monkeypatch.setattr(sys, "stderr", err)
        capture = root.handlers[:]
        root.handlers.clear()
        try:
            main.setup_logging(main.parser().parse_args(list(argv)).verbose)
        finally:
            made.extend(root.handlers)
            root.handlers.extend(capture)
        return err

    try:
        yield set_up
    finally:
        for handler in made:
            root.removeHandler(handler)
        root.setLevel(level)
        for name, was in levels.items():
            logging.getLogger(name).setLevel(was)


def test_the_log_takes_sign_ins_and_up_each_line_with_its_time_level_and_logger(set_up):
    """S13.7.9: sign-ins, failures and admin actions are logged (at info), and S13.7.8 an
    admin finds an error's line by its id: each line is its time, its level, the logger and
    the message. Debug lines are left out without `-v`."""
    stderr = set_up()
    log = logging.getLogger("moolakata.auth")
    log.debug("a detail")
    log.info("User_a signed in")
    assert re.fullmatch(
        r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} INFO moolakata\.auth User_a signed in\n",
        stderr.getvalue(),
    )


def test_with_v_the_log_also_takes_debug_lines(set_up):
    stderr = set_up("-v")
    logging.getLogger("moolakata.auth").debug("a detail")
    assert stderr.getvalue().endswith(" DEBUG moolakata.auth a detail\n")


def test_the_http_libraries_and_the_access_log_write_only_warnings_even_with_v(set_up):
    """S13.7.9, no secrets or tokens in the log: httpx logs each outbound call's URL (a price
    source's key rides in one), httpcore each response's headers, hpack each request header
    it decodes (a session's cookie among them) and an access log each request's path, so
    they stay below the log's level even with `-v`; their warnings still show."""
    stderr = set_up("-v")
    for name in ("httpx", "httpcore", "hpack", "hypercorn.access"):
        logger = logging.getLogger(name)
        logger.debug("GET https://api.example/v2?apiKey=secret")
        logger.info("GET https://api.example/v2?apiKey=secret")
        logger.warning(f"{name} warned")
    lines = stderr.getvalue().splitlines()
    assert [line.split(" ", 2)[2] for line in lines] == [
        "WARNING httpx httpx warned",
        "WARNING httpcore httpcore warned",
        "WARNING hpack hpack warned",
        "WARNING hypercorn.access hypercorn.access warned",
    ]
