"""A problem document (requirements S13, RFC 9457): every field it carries, whatever its
status, so the UI shows its title and detail and an admin finds it by its id. A refusal is
told by its code and values; its words are the message table's (S17.3.11)."""

import logging

from moolakata import words
from moolakata.errors import FieldError, problem_body


def test_a_problem_document_carries_its_type_title_status_detail_code_id_and_errors():
    """Every refusal's document has the same fields; `type` names its code's problem, and the
    words come beside the code and its values, whole and in pieces."""
    body = problem_body(
        422, "name-too-long", {"most": 80}, [FieldError("name", "name-too-long", {"most": 80})],
        error_id="err_0123456789ab",
    )  # fmt: skip
    said = words.text("name-too-long", {"most": 80})
    pieces = words.wire_parts("name-too-long", {"most": 80})
    assert body == {
        "type": "https://moolakata.invalid/problems/name-too-long",
        "title": "Not accepted",
        "status": 422,
        "detail": said,
        "code": "name-too-long",
        "errorId": "err_0123456789ab",
        "values": {"most": 80},
        "parts": pieces,
        "errors": [
            {"field": "name", "code": "name-too-long", "message": said, "values": {"most": 80},
             "parts": pieces}
        ],
    }  # fmt: skip


def test_a_status_without_a_title_of_its_own_is_titled_error():
    """A status no title names (410, 423, 428 and 502 are answered too) is titled `Error`,
    never left without one."""
    for status in (410, 423, 428, 502):
        body = problem_body(status, "gone", said="It went.", error_id="err_0123456789ab")
        assert (body["title"], body["status"]) == ("Error", status)


def test_a_server_error_is_logged_as_a_warning_and_every_other_problem_as_info(caplog):
    """S13.7.8: every problem is in the log by its id, status and code; a server error (5xx)
    stands out as a warning, a refusal or other problem (up to 499) is info (#838)."""
    caplog.set_level(logging.INFO, logger="moolakata.errors")
    for status in (499, 500):
        problem_body(status, "server-error", error_id=f"err_{status}")
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "problem err_499 499 server-error"),
        (logging.WARNING, "problem err_500 500 server-error"),
    ]


def test_a_route_outside_the_save_refuses_its_request_in_moolakatas_own_words():
    """R3.7 (GH #840 item 2): a request model's refusal on any route has the code the save
    keeps for its kind, never the checking library's words; a kind without a code of its own
    is `input.value-invalid`; JSON that doesn't parse is 400."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel, Field

    from moolakata.errors import install

    class Body(BaseModel):
        name: str
        count: int
        size: int = Field(ge=3)
        when: dict

    app = FastAPI()
    install(app)

    @app.post("/x")
    def route(body: Body) -> dict:
        return {}

    c = TestClient(app)
    r = c.post("/x", json={"count": "x", "size": 1, "when": 5})
    assert (r.status_code, r.json()["code"], r.json()["values"]) == (
        422,
        "input.request-invalid",
        {},
    )
    assert [(e["field"], e["code"], e["values"]) for e in r.json()["errors"]] == [
        ("name", "input.value-required", {}),
        ("count", "input.value-not-whole", {}),
        ("size", "input.value-below-minimum", {"ge": 3}),  # its bound named (R3.11)
        ("when", "input.value-invalid", {}),
    ]
    r = c.post("/x", content=b"{", headers={"content-type": "application/json"})
    assert r.status_code == 400 and r.json()["errors"][0]["code"] == "input.body-not-json"
