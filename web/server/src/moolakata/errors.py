"""Errors as application/problem+json (requirements S13.8.3), each with an id that is also in
the log (S13.7.8). An error never carries a stack trace, SQL, a host path or a secret."""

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

from . import exactjson, money
from .said import Said, words

log = logging.getLogger("moolakata.errors")

PROBLEM = "application/problem+json"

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
    message: str
    id: str | None = None  # the record, in a save's refusals (S13.8.11.4)
    # The amounts its words name, each at its `{n}` (S12.3), drawn by the browser.
    amounts: list[Decimal] = field(default_factory=list)


@dataclass
class Problem(Exception):
    """Raised anywhere in a request to answer with a problem document."""

    status: int
    code: str
    detail: str
    errors: list[FieldError] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    extra: dict = field(default_factory=dict)
    error_id: str | None = None  # one already in the log with the detail behind it


def refuse(field_name: str | None, code: str, message: str | Said, status: int = 422) -> Problem:
    """One refusal at one field: the UI shows it at that field (requirements R3.7). Words
    that name an amount come as Said, the amount sent as data (S12.3)."""
    w = words(message)
    error = FieldError(field_name, code, w.text, amounts=list(w.amounts))
    return Problem(status, code, w.plain(), [error])


# The words a field the request model refuses shows, by the kind of refusal (R3.7): the same
# for every field, a save's or any other route's, MoolaKata's own and never the checking
# library's; any other kind of refusal is "Not accepted." (`refused_words`). A bound the model
# declares is named, `{…}` its value, as a form names it (R3.11, S12.18).
REFUSED = {
    "missing": "This field is required.",
    "extra_forbidden": "Not a field of this record.",
    "string_type": "Must be text.",
    "string_too_short": "At least {min_length} characters.",
    "string_too_long": "At most {max_length} characters.",
    "string_pattern_mismatch": "Not in the form this takes.",
    "int_type": "Must be a whole number.",
    "int_parsing": "Must be a whole number.",
    "int_from_float": "Must be a whole number.",
    "bool_type": "Must be yes or no.",
    "bool_parsing": "Must be yes or no.",
    "literal_error": "Must be one of those offered.",
    "enum": "Must be one of those offered.",
    "date_type": "Must be a date.",
    "date_from_datetime_parsing": "Must be a date.",
    "date_from_datetime_inexact": "Must be a date.",
    "datetime_type": "Must be a date and time.",
    "datetime_parsing": "Must be a date and time.",
    "datetime_from_date_parsing": "Must be a date and time.",
    "decimal_type": "Must be a number.",
    "decimal_parsing": "Must be a number.",
    "greater_than": "Must be more than {gt}.",
    "greater_than_equal": "At least {ge}.",
    "less_than": "Must be less than {lt}.",
    "less_than_equal": "At most {le}.",
    "list_type": "Must be a list.",
    "too_short": "At least {min_length}.",
    "too_long": "At most {max_length}.",
    # A field the record's chosen kind doesn't have (R3.11), refused at it by the kind's own
    # checks (`not_of_kind`).
    "not-of-kind": "Not a field of the kind chosen.",
}


def refused_words(kind: str, ctx: dict[str, Any] | None = None) -> str:
    """The words for a kind of refusal, the bound in `ctx` (the checking library's) put in."""
    words = REFUSED.get(kind, "Not accepted.")
    return words.format_map({k: _bound(v) for k, v in (ctx or {}).items()})


def _bound(v: Any) -> str:
    """A declared bound as a form shows a count: grouped, no trailing zeros."""
    if not isinstance(v, (int, float, Decimal)):
        return str(v)
    if isinstance(v, Decimal):
        return f"{v.normalize():,f}"
    return f"{v:,}" if isinstance(v, int) else f"{v:,g}"


def not_of_kind(sent: dict[str, Any], has: Collection[str] = ()) -> list[FieldError]:
    """Each field in `sent` that isn't one of `has`, the fields the record's chosen kind has
    (none: every one sent is another kind's), refused at it, never taken and dropped (R3.11).
    A field left out, null, "" or an empty list isn't sent: an update's draft holds another
    kind's fields so."""
    return [
        FieldError(f, "not-of-kind", REFUSED["not-of-kind"])
        for f, v in sent.items()
        if f not in has and v is not None and v != "" and v != []
    ]


# A missing value's one problem (R3.11): checked first, and nothing else is said of it.
REQUIRED = "This field is required."

# The codes `text_problems` gives, each after its subject (`name-required`): a code names one
# problem (S13.8.3), so a text's missing value and its length are told apart by code too.
TEXT_CODES = ("required", "too-long")


def text_problems(
    field: str,
    subject: str,
    text: str | None,
    most: int,
    without: dict[str, tuple[str, str]] | None = None,
) -> list[FieldError]:
    """Every problem a typed text has, each a refusal at its field with a code of its own
    (R3.11, S12.15.4, S13.8.3): a blank is missing (`<subject>-required`), its one problem;
    one given is checked for each of the rest, its length (`<subject>-too-long`) and each
    character it may not have (`without`, each with its code and its words), and all are
    said."""
    t = (text or "").strip()
    if not t:
        return [FieldError(field, f"{subject}-required", REQUIRED)]
    e = []
    if len(t) > most:
        e.append(FieldError(field, f"{subject}-too-long", f"At most {most:,} characters."))
    for ch, (code, said) in (without or {}).items():
        if ch in t:
            e.append(FieldError(field, code, said))
    return e


# Short words that name no field, left out when a refusal's words are matched to its field's:
# "Must be on or after the start." names no field "builtOn", though both have "on" (S12.15.4).
# The browser's `awayFrom` (kit/amount.js) leaves out the same.
FUNCTION_WORDS = frozenset(
    ("on", "to", "at", "of", "in", "by", "for", "from", "the", "a", "an", "is", "and", "or")
)


def field_words(name: str) -> list[str]:
    """A field name's words, lowercase: split at a capital, a hyphen, an underscore, a dot and
    the digits, an id's "id" or "ids" left out ("inputs.people.0.personId" is inputs, people,
    person), as the browser's `fieldWords`."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return [
        w.lower() for w in re.split(r"[\s._\-\d]+", spaced) if w and w.lower() not in ("id", "ids")
    ]


def _stem(w: str) -> str:
    """A word without its plural ending, so "categories" matches "category"."""
    w = re.sub(r"ies$", "y", w.lower())
    return re.sub(r"s$", "", re.sub(r"(s|x|z|ch|sh)es$", r"\1", w))


def away_from(field_name: str | None, message: str, labels: dict[str, str] | None = None) -> str:
    """A refusal said away from its field (a projection's headline): its words, then the
    field's label in brackets when none of the field's own words are in them, as the browser
    says it (S12.15.4). `labels` are the screen's own names, by field or its last part."""
    if field_name is None:
        return message
    said = {_stem(w) for w in re.findall(r"[A-Za-z]+", message)}
    named = [w for w in field_words(field_name) if w not in FUNCTION_WORDS]
    if any(_stem(w) in said for w in named):
        return message
    last = [p for p in field_name.split(".") if not p.isdigit()][-1]
    labels = labels or {}
    label = labels.get(field_name) or labels.get(last) or " ".join(field_words(last))
    return f"{message} [{label}]"


def refuse_all(errors: list[FieldError]) -> None:
    """Every refusal found at once, each at its field (R3.7); none, nothing raised. The
    problem's own code and words are the first refusal's, for a caller that reads them."""
    if errors:
        raise Problem(422, errors[0].code, errors[0].message, errors)


def new_error_id() -> str:
    # Six random bytes tell a log's errors apart: a size no requirement names.
    return "err_" + secrets.token_hex(6)  # pragma: no mutate


class ProblemResponse(JSONResponse):
    """A problem's JSON, its exact numbers (a stale record's `current`, S13.8.6) written as
    numbers: it is answered by the exception handlers, past the routes' own unmarking."""

    def render(self, content) -> bytes:
        return exactjson.unmark_bytes(super().render(exactjson.marked(content)))


def problem_body(
    status: int, code: str, detail: str, errors=(), extra=None, error_id: str | None = None
) -> dict:
    """A problem document, its id in the log: the one way every problem is made, a route's
    or the middleware's (S13.8.3)."""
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
    body = {
        "type": f"https://moolakata.invalid/problems/{code}",
        "title": TITLES.get(status, "Error"),
        "status": status,
        "detail": detail,
        "code": code,
        "errorId": error_id,
        "errors": [_field_error(e) for e in errors],
    }
    if extra:
        body.update(extra)
    return body


def problem_response(
    status: int,
    code: str,
    detail: str,
    errors=(),
    headers=None,
    extra=None,
    error_id: str | None = None,
) -> JSONResponse:
    body = problem_body(status, code, detail, errors, extra, error_id)
    return ProblemResponse(body, status_code=status, headers=headers or {}, media_type=PROBLEM)


def _field_error(e: FieldError) -> dict:
    out = {"field": e.field, "code": e.code, "message": e.message}
    if e.id is not None:
        out["id"] = e.id
    if e.amounts:
        out["amounts"] = [money.to_cent(a) for a in e.amounts]
    return out


def install(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    async def on_problem(request: Request, exc: Problem):
        return problem_response(
            exc.status, exc.code, exc.detail, exc.errors, exc.headers, exc.extra, exc.error_id
        )

    @app.exception_handler(RequestValidationError)
    async def on_validation(request: Request, exc: RequestValidationError):
        errors = []
        for e in exc.errors():
            loc = [str(x) for x in e.get("loc", ()) if x not in ("body", "query", "path")]
            code = "invalid-" + str(e.get("type", "value")).replace("_", "-")
            words = refused_words(str(e.get("type", "")), e.get("ctx"))
            errors.append(FieldError(".".join(loc) or None, code, words))
        malformed = any(e.code in ("invalid-json-invalid",) for e in errors)
        status = 400 if malformed else 422
        return problem_response(status, "invalid-request", "Some fields were not accepted.", errors)

    @app.exception_handler(StarletteHTTPException)
    async def on_http(request: Request, exc: StarletteHTTPException):
        code = {404: "not-found", 405: "method-not-allowed"}.get(exc.status_code, "http-error")
        return problem_response(
            exc.status_code,
            code,
            TITLES.get(exc.status_code, "Error"),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def on_error(request: Request, exc: Exception):
        error_id = new_error_id()
        log.exception("unhandled error %s on %s %s", error_id, request.method, request.url.path)
        return problem_response(
            500,
            "server-error",
            "Something went wrong. An admin can find it in the log by its error id.",
            error_id=error_id,
        )
