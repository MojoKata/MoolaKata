"""Errors as application/problem+json (requirements S13.8.3), each with an id that is also in
the log (S13.7.8). An error never carries a stack trace, SQL, a host path or a secret.

A problem names its code and its values, never words: the words are made from the message
table where a problem becomes its answer (`problem_body`, S17.3.11), and the answer carries
them beside the code and the values."""

import logging
import re
import secrets
from collections.abc import Collection
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import exactjson, words

log = logging.getLogger("moolakata.errors")

PROBLEM = "application/problem+json"

# A problem document's title by its status (RFC 9457): the protocol's, beside its words.
TITLES = {
    400: "Bad request",
    401: "Not signed in",
    403: "Not allowed",
    404: "Not found",
    405: "Method not allowed",
    409: "Conflict",
    412: "Changed since you loaded it",
    413: "Too large",
    415: "Unsupported type",
    422: "Not accepted",
    429: "Too many requests",
    500: "Server error",
    503: "Not available yet",
}


@dataclass
class FieldError:
    field: str | None
    code: str
    values: dict[str, Any] = field(default_factory=dict)
    id: str | None = None  # the record, in a save's refusals (S13.8.11.4)
    # Words another program made (a linked server, Courier, the connector), said as they came:
    # its code may be none of the table's; its values and pieces, when it sent them, passed on.
    said: str | None = None
    parts: list | None = None

    @property
    def message(self) -> str:
        """The words, for what reads them as one text (a log, a headline)."""
        return _words(self.code, self.values, self.said)


def _words(code: str, values: dict, said: str | None) -> str:
    """The words of a code and its values, or those said elsewhere; a code from elsewhere with
    nothing said (another program's answer that came with no words) has none."""
    if said is not None:
        return said
    return words.text(code, values) if words.known(code) else ""


@dataclass
class Problem(Exception):
    """Raised anywhere in a request to answer with a problem document."""

    status: int
    code: str
    values: dict[str, Any] = field(default_factory=dict)
    errors: list[FieldError] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    extra: dict = field(default_factory=dict)
    error_id: str | None = None  # one already in the log with the detail behind it
    said: str | None = None  # as a FieldError's: words another program made
    parts: list | None = None  # and their pieces, as that program sent them

    @property
    def detail(self) -> str:
        """The words of the problem's code, as at its field."""
        return _words(self.code, self.values, self.said)

    @property
    def away(self) -> str:
        """The problem's words standing alone, as its answer's `detail` (S12.15.4): a refusal at
        a field says the field's label as its subject."""
        e = self.errors[0] if self.errors else None
        if e is not None and e.field and e.code == self.code and self.said is None:
            return away_from(e.field, self.code, self.values)
        return self.detail


def refuse(field_name: str | None, code: str, status: int = 422, /, **values: Any) -> Problem:
    """One refusal at one field: the UI shows it at that field (requirements R3.7). Its words
    are the code's, with these values (S17.3.11); an amount among them is sent as data
    (S12.3)."""
    return Problem(status, code, values, [FieldError(field_name, code, values)])


def relay(
    field_name: str | None,
    code: str,
    said: str,
    status: int = 422,
    values: dict[str, Any] | None = None,
    parts: list | None = None,
) -> Problem:
    """A refusal another program made (a linked server, Courier, the connector), its code and
    its words as they came, with the values and the words in pieces when it sent them, made
    from its own table (S17.3.11)."""
    values = values or {}
    e = FieldError(field_name, code, values, said=said, parts=parts)
    return Problem(status, code, values, [e], said=said, parts=parts)


def reasoned(status: int, code: str, reason: str, values: dict[str, Any] | None = None) -> Problem:
    """An answer by its route's own code, which an interface names (S13.8.3), whose words are
    a reason's: the table's, by the reason's code and values, sent with them and in pieces
    (S17.3.11)."""
    values = values or {}
    return Problem(
        status,
        code,
        words.wire(reason, values),
        said=words.text(reason, values),
        parts=words.wire_parts(reason, values),
    )


def passed_on(field_name: str | None, e: Exception, status: int = 422) -> Problem:
    """An error of a part that speaks to another program (this server's Courier and link
    clients, the connector's routes) answered with its code, which an interface names: its words
    the table's, by their own code (`reason`) and values, or another program's, said as they
    came with the values and pieces it sent (S17.3.11)."""
    code = e.code  # type: ignore[attr-defined]
    said, parts = getattr(e, "said", None), getattr(e, "parts", None)
    reason, values = getattr(e, "reason", None), dict(getattr(e, "values", None) or {})
    if said is None and reason is not None and words.known(reason):
        said, parts = words.text(reason, values), words.wire_parts(reason, values)
        values = words.wire(reason, values)
    elif said is None:
        said = getattr(e, "message", "") or ""
    return relay(field_name, code, said, status, values, parts)


# The kinds of refusal of the request model with words of their own (R3.7), each the code of the
# `input.` family its problem is said by: the same for every field, a save's or any other route's,
# MoolaKata's own and never the checking library's, and one code for kinds that are one problem
# to the reader (a whole number typed as text or as a fraction); any other kind is
# `input.value-invalid`. A bound the model declares is named, as a form names it (R3.11, S12.18).
REFUSED = {
    "missing": "input.value-required",
    "extra_forbidden": "input.field-unknown",
    "string_type": "input.value-not-text",
    "string_too_short": "input.value-too-short",
    "string_too_long": "input.value-too-long",
    "string_pattern_mismatch": "input.value-pattern-mismatch",
    "int_type": "input.value-not-whole",
    "int_parsing": "input.value-not-whole",
    "int_from_float": "input.value-not-whole",
    "bool_type": "input.value-not-bool",
    "bool_parsing": "input.value-not-bool",
    "literal_error": "input.value-not-offered",
    "enum": "input.value-not-offered",
    "date_type": "input.value-not-date",
    "date_from_datetime_parsing": "input.value-not-date",
    "date_from_datetime_inexact": "input.value-not-date",
    "datetime_type": "input.value-not-datetime",
    "datetime_parsing": "input.value-not-datetime",
    "datetime_from_date_parsing": "input.value-not-datetime",
    "decimal_type": "input.value-not-number",
    "decimal_parsing": "input.value-not-number",
    "greater_than": "input.value-not-above",
    "greater_than_equal": "input.value-below-minimum",
    "less_than": "input.value-not-below",
    "less_than_equal": "input.value-above-maximum",
    "list_type": "input.value-not-list",
    "too_short": "input.list-too-short",
    "too_long": "input.list-too-long",
    "json_invalid": "input.body-not-json",
}
# The bounds a kind of refusal names, each from the checking library's `ctx`.
BOUNDS = ("min_length", "max_length", "gt", "ge", "lt", "le")


def refused_code(kind: str) -> str:
    """The code a kind of the request model's refusal is answered with."""
    return REFUSED.get(kind, "input.value-invalid")


def model_refusal(
    field_name: str | None, kind: str, ctx: dict[str, Any] | None = None, record_id=None
) -> FieldError:
    """A refusal of the request model at its field: its code by its kind, its bound a value
    (a number as a form shows a count: grouped, no trailing zeros)."""
    code = refused_code(kind)
    values = {}
    for k in BOUNDS:
        v = (ctx or {}).get(k)
        if isinstance(v, Decimal):
            values[k] = v.normalize()
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            values[k] = v
        elif v is not None:  # a bound that is no number: said as any other refusal
            return FieldError(field_name, "input.value-invalid", id=record_id)
    if not words.MESSAGES.names(code) <= values.keys():  # a bound its words name, not given
        return FieldError(field_name, "input.value-invalid", id=record_id)
    return FieldError(field_name, code, values, id=record_id)


def not_of_kind(sent: dict[str, Any], has: Collection[str] = ()) -> list[FieldError]:
    """Each field in `sent` that isn't one of `has`, the fields the record's chosen kind has
    (none: every one sent is another kind's), refused at it, never taken and dropped (R3.11).
    A field left out, null, "" or an empty list isn't sent: an update's draft holds another
    kind's fields so."""
    return [
        FieldError(f, "field-not-of-kind")
        for f, v in sent.items()
        if f not in has and v is not None and v != "" and v != []
    ]


# The codes `text_problems` gives, each after its subject (`name-required`): a code names one
# problem (S13.8.3), so a text's missing value and its length are told apart by code too.
TEXT_CODES = ("required", "too-long")


def text_problems(
    field: str,
    subject: str,
    text: str | None,
    most: int,
    without: dict[str, str] | None = None,
) -> list[FieldError]:
    """Every problem a typed text has, each a refusal at its field with a code of its own
    (R3.11, S12.15.4, S13.8.3): a blank is missing (`<subject>-required`), its one problem;
    one given is checked for each of the rest, its length (`<subject>-too-long`, the most a
    value `most`) and each character it may not have (`without`, each with its code), and all
    are said."""
    t = (text or "").strip()
    if not t:
        return [FieldError(field, f"{subject}-required")]
    e = []
    if len(t) > most:
        e.append(FieldError(field, f"{subject}-too-long", {"most": most}))
    for ch, code in (without or {}).items():
        if ch in t:
            e.append(FieldError(field, code))
    return e


def field_words(name: str) -> list[str]:
    """A field name's words, lowercase: split at a capital, a hyphen, an underscore, a dot and
    the digits, an id's "id" or "ids" left out ("inputs.people.0.personId" is inputs, people,
    person), as the browser's `fieldWords`."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return [
        w.lower() for w in re.split(r"[\s._\-\d]+", spaced) if w and w.lower() not in ("id", "ids")
    ]


def label_of(field_name: str, labels: dict[str, str] | None = None) -> str:
    """A field's label as a message away from it says it: the screen's own name, by field or
    its last part, else the last part's words ("toDate" is "To date"), as the browser's."""
    parts = [p for p in field_name.split(".") if not p.isdigit()] or [field_name]
    last = parts[-1]
    labels = labels or {}
    named = labels.get(field_name) or labels.get(last) or " ".join(field_words(last))
    return words.sentence(named or last)


def away_from(
    field_name: str | None,
    code: str,
    values: dict[str, Any] | None = None,
    labels: dict[str, str] | None = None,
) -> str:
    """A refusal said away from its field (a projection's headline, a problem's detail): a
    field's message with the field's label as its subject, as the browser says it (S12.15.4);
    any other as it is."""
    if field_name is None or not words.known(code):
        return _words(code, values or {}, None)
    return words.detached(code, values, label_of(field_name, labels))


def refuse_all(errors: list[FieldError]) -> None:
    """Every refusal found at once, each at its field (R3.7); none, nothing raised. The
    problem's own code and words are the first refusal's, for a caller that reads them."""
    if errors:
        first = errors[0]
        raise Problem(422, first.code, first.values, errors, said=first.said, parts=first.parts)


def new_error_id() -> str:
    # Six random bytes tell a log's errors apart: a size no requirement names.
    return "err_" + secrets.token_hex(6)  # pragma: no mutate


class ProblemResponse(JSONResponse):
    """A problem's JSON, its exact numbers (a stale record's `current`, S13.8.6) written as
    numbers: it is answered by the exception handlers, past the routes' own unmarking."""

    def render(self, content) -> bytes:
        return exactjson.unmark_bytes(super().render(exactjson.marked(content)))


def problem_body(
    status: int,
    code: str,
    values: dict[str, Any] | None = None,
    errors=(),
    extra=None,
    error_id: str | None = None,
    said: str | None = None,
    parts: list | None = None,
) -> dict:
    """A problem document, its id in the log: the one way every problem is made, a route's
    or the middleware's (S13.8.3), and the one place its words are made (S17.3.11)."""
    error_id = error_id or new_error_id()
    # Every problem is in the log by its id, with its status and code, refusals included, so
    # an admin can find what a user saw (S13.7.8); never its detail, which may name a value.
    log.log(
        logging.WARNING if status >= 500 else logging.INFO,
        "problem %s %s %s",
        error_id,
        status,
        code,
    )
    # The problem's words stand alone, away from any field: a refusal at one says its field's
    # label as its subject (S12.15.4).
    errors = list(errors)
    at = errors[0].field if errors and errors[0].code == code and said is None else None
    label = label_of(at) if at else None
    body = {
        "type": f"https://moolakata.invalid/problems/{code}",
        "title": TITLES.get(status, "Error"),
        "status": status,
        "detail": away_from(at, code, values)
        if at and words.known(code)
        else _words(code, values or {}, said),
        "code": code,
        "errorId": error_id,
        "errors": [_field_error(e) for e in errors],
    }
    # The values beside the words, so a screen makes them from the table and draws each value
    # its own way (S12.3); none when the words came from elsewhere, said as they came.
    if said is None and words.known(code):
        body["values"] = words.wire(code, values)
        body["parts"] = (
            words.detached_parts(code, values, label) if label else words.wire_parts(code, values)
        )
    elif said is not None and parts is not None:
        # Another program's words, with the values and pieces it made them from its own table.
        body["values"] = dict(values or {})
        body["parts"] = parts
    if extra:
        body.update(extra)
    return body


def problem_response(
    status: int,
    code: str,
    values: dict[str, Any] | None = None,
    errors=(),
    headers=None,
    extra=None,
    error_id: str | None = None,
    said: str | None = None,
    parts: list | None = None,
) -> JSONResponse:
    body = problem_body(status, code, values, errors, extra, error_id, said, parts)
    return ProblemResponse(body, status_code=status, headers=headers or {}, media_type=PROBLEM)


def _field_error(e: FieldError) -> dict:
    out = {"field": e.field, "code": e.code, "message": e.message}
    if e.id is not None:
        out["id"] = e.id
    if e.said is None and words.known(e.code):
        out["values"] = words.wire(e.code, e.values)
        out["parts"] = words.wire_parts(e.code, e.values)
    elif e.said is not None and e.parts is not None:
        out["values"] = dict(e.values)
        out["parts"] = e.parts
    return out


def install(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    async def on_problem(request: Request, exc: Problem):
        return problem_response(
            exc.status,
            exc.code,
            exc.values,
            exc.errors,
            exc.headers,
            exc.extra,
            exc.error_id,
            exc.said,
            exc.parts,
        )

    @app.exception_handler(RequestValidationError)
    async def on_validation(request: Request, exc: RequestValidationError):
        errors = []
        for e in exc.errors():
            loc = [str(x) for x in e.get("loc", ()) if x not in ("body", "query", "path")]
            errors.append(
                model_refusal(".".join(loc) or None, str(e.get("type", "")), e.get("ctx"))
            )
        malformed = any(e.code == "input.body-not-json" for e in errors)
        status = 400 if malformed else 422
        return problem_response(status, "input.request-invalid", {}, errors)

    @app.exception_handler(StarletteHTTPException)
    async def on_http(request: Request, exc: StarletteHTTPException):
        code = {404: "resource-not-found", 405: "method-not-allowed"}.get(
            exc.status_code, "request-http-failed"
        )
        return problem_response(
            exc.status_code,
            code,
            {"status": exc.status_code} if code == "request-http-failed" else {},
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def on_error(request: Request, exc: Exception):
        error_id = new_error_id()
        log.exception("unhandled error %s on %s %s", error_id, request.method, request.url.path)
        return problem_response(500, "server-error", error_id=error_id)
