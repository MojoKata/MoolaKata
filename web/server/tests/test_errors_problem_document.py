"""A problem document (requirements S13, RFC 9457): every field it carries, whatever its
status, so the UI shows its title and detail and an admin finds it by its id."""

import logging

from moolakata.errors import FieldError, problem_body


def test_a_problem_document_carries_its_type_title_status_detail_code_id_and_errors():
    """Every refusal's document has the same fields; `type` names its code's problem."""
    body = problem_body(
        422, "key-too-short", "Too short.", [FieldError("key", "key-too-short", "Too short.")],
        error_id="err_0123456789ab",
    )  # fmt: skip
    assert body == {
        "type": "https://moolakata.invalid/problems/key-too-short",
        "title": "Not accepted",
        "status": 422,
        "detail": "Too short.",
        "code": "key-too-short",
        "errorId": "err_0123456789ab",
        "errors": [{"field": "key", "code": "key-too-short", "message": "Too short."}],
    }


def test_a_status_without_a_title_of_its_own_is_titled_error():
    """A status no title names (410, 423, 428 and 502 are answered too) is titled `Error`,
    never left without one."""
    for status in (410, 423, 428, 502):
        body = problem_body(status, "gone", "It went.", error_id="err_0123456789ab")
        assert (body["title"], body["status"]) == ("Error", status)


def test_a_server_error_is_logged_as_a_warning_and_every_other_problem_as_info(caplog):
    """S13.7.8: every problem is in the log by its id, status and code; a server error (5xx)
    stands out as a warning, a refusal or other problem (up to 499) is info (#838)."""
    caplog.set_level(logging.INFO, logger="moolakata.errors")
    for status in (499, 500):
        problem_body(status, "boom", "It broke.", error_id=f"err_{status}")
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "problem err_499 499 boom"),
        (logging.WARNING, "problem err_500 500 boom"),
    ]
