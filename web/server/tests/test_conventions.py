"""The API conventions every route keeps (requirements S13.8), checked on the routes themselves
so a new route can't drift from them."""

import datetime as dt
import json
import re

import pytest
from fastapi.routing import APIRoute

from moolakata.app import Server, create_app
from moolakata.ids import SYSTEM
from moolakata.ui.conventions import Deleted, if_match

# Changes to what has no version of its own (S13.8.6): the key files outside the database
# (S15). Signing out ends a session, not a record.
NO_VERSION = {
    ("DELETE", "/ui/api/settings/keys/reencrypt"): "a key file: the scheduled re-encryption",
    ("DELETE", "/ui/api/settings/keys/copies/{name}"): "a key file: a copy, by password and phrase",
    ("DELETE", "/ui/api/settings/keys/previous/{fingerprint}"): "a key file: the keyring's list",
    ("DELETE", "/ui/api/session"): "signing out",
    ("DELETE", "/ui/api/imports/{upload_id}"): "an upload held in memory, let go",
}


def api_routes(routes):
    """Every APIRoute, those of included routers too: FastAPI keeps an included router as one
    entry of the app's routes, holding its own."""
    for r in routes:
        inner = getattr(r, "original_router", None)
        if inner is not None:
            yield from api_routes(inner.routes)
        elif isinstance(r, APIRoute):
            yield r


def _routes(store, keyed_config):
    app = create_app(Server(config=keyed_config, store=store, ready=True))
    for r in api_routes(app.routes):
        if r.path.startswith("/ui/api") and r.path != "/ui/api/{rest:path}":  # not found
            for m in r.methods & {"PATCH", "PUT", "DELETE"}:
                yield m, r


def _calls(dep) -> set:
    out = {dep.call}
    for d in dep.dependencies:
        out |= _calls(d)
    return out


def test_every_change_sends_the_version_it_was_made_against(store, keyed_config):
    """Every PATCH, PUT and DELETE requires If-Match (S13.8.6), but for the few with no
    version, each listed with why."""
    missing, needless = [], []
    walked = list(_routes(store, keyed_config))
    # Every route comes from an included router; the save took the rest (S13.8.1).
    assert walked, "the app's routes, those of included routers too"
    for method, r in walked:
        has = if_match in _calls(r.dependant)
        exempt = (method, r.path) in NO_VERSION
        if not has and not exempt:
            missing.append(f"{method} {r.path}")
        if has and exempt:
            needless.append(f"{method} {r.path}")
    assert missing == [] and needless == []


def test_every_delete_answers_what_went_and_its_parent(store, keyed_config):
    """Every DELETE answers {deleted, parent} (S13.8.1), signing out and cancelling the
    scheduled re-encryption aside, which answers the key storage it changed."""
    wrong = []
    for method, r in _routes(store, keyed_config):
        if method != "DELETE" or r.path in (
            "/ui/api/session",
            "/ui/api/settings/keys/reencrypt",
        ):
            continue
        model = r.response_model
        if not (isinstance(model, type) and issubclass(model, Deleted)):
            wrong.append(r.path)
    assert wrong == []


def test_every_list_is_paged(store, keyed_config):
    """Every GET that answers a list takes offset and limit and answers a Page (S13.8.5)."""
    app = create_app(Server(config=keyed_config, store=store, ready=True))
    doc = app.openapi() if app.openapi_url else None
    from moolakata import contract

    doc = doc or contract.openapi_document()
    bare = [
        p
        for p, ops in doc["paths"].items()
        for m, op in ops.items()
        if m == "get"
        and op.get("responses", {})
        .get("200", {})
        .get("content", {})
        .get("application/json", {})
        .get("schema", {})
        .get("type")
        == "array"
    ]
    assert bare == []


def test_the_document_lists_the_problems_and_their_codes():
    # The problem document and its stable codes are in the OpenAPI document (S13.8.3).
    from moolakata import contract

    doc = contract.openapi_document()
    codes = doc["components"]["schemas"]["Problem"]["properties"]["code"]["enum"]
    for code in ("closed-year", "version-required", "rule-sets-nothing", "uploads-in-flight"):
        assert code in codes, code
    for path, ops in doc["paths"].items():
        for method, op in ops.items():
            assert op["responses"]["default"] == {"$ref": "#/components/responses/Problem"}, (
                method,
                path,
            )


def test_the_codes_an_error_carries_are_in_the_openapi_document():
    # S13.8.3: a code a route passes on from an error (a link's, a copy's, a wallet key's, the
    # connector's, a merge's) or the locked gate answers is listed as the literal ones are.
    from moolakata import categories, contract
    from moolakata.bitcoin import keys
    from moolakata.connector.manage import ConnectorError
    from moolakata.links import lifecycle
    from moolakata.links.client import REFUSALS, UNSIGNED, LinkError
    from moolakata.links.copy import CopyError
    from moolakata.middleware import Locked

    codes = set(contract.problem_codes())  # the document's enum
    for cls in (LinkError, CopyError, ConnectorError, keys.Refused, categories.Refused):
        assert set(cls.CODES) <= codes, cls
    assert set(Locked.ANSWERS) <= codes
    links = {f"link-{s}" for s in lifecycle.STATES} | set(REFUSALS) | set(UNSIGNED.values())
    links |= {code for code, _ in lifecycle.REFUSED.values()}
    assert links <= set(LinkError.CODES)
    assert {"not-moolakata", "unreachable", "certificate-changed", "words-wrong"} <= codes


@pytest.mark.parametrize(
    "cls, where, arg",
    [
        ("LinkError", "links/", 0),
        ("CopyError", "links/", 0),
        ("ConnectorError", "connector/", 0),
        ("Refused", "bitcoin/", 0),
        ("Refused", "categories.py", 1),
        ("Invalid", "ledger/rules.py", 1),
        ("Invalid", "settings.py", 2),
    ],
)
def test_an_error_is_made_only_with_a_code_it_declares(cls, where, arg):
    """Each literal code an error is made with is in its CODES, so the document lists it."""
    import ast

    from moolakata import paths

    # The repository's source, not the package imported: a mutation run imports its copy
    # (web/server/mutants/src), whose changed versions make errors with other codes.
    root = paths.ROOT / "web/server/src/moolakata"
    declared, used = None, set()
    for path in root.rglob("*.py"):
        if not str(path.relative_to(root)).startswith(where):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ClassDef) and node.name == cls:
                for item in node.body:
                    if isinstance(item, ast.Assign) and item.targets[0].id == "CODES":
                        declared = set(ast.literal_eval(item.value))
            f = getattr(node, "func", None)
            name = getattr(f, "id", None) or getattr(f, "attr", None)
            if isinstance(node, ast.Call) and name == cls and len(node.args) > arg:
                a = node.args[arg]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    used.add(a.value)
    assert declared is not None and used and used <= declared, used - (declared or set())


def _required(n) -> bool:
    """Words that say a value is missing (R3.11): REQUIRED, "This field is required …", or a
    dict of them by case (`RATIO_REQUIRED[kind]`), through a ternary."""
    import ast

    if isinstance(n, ast.IfExp):
        return _required(n.body) and _required(n.orelse)
    if isinstance(n, ast.Name):
        return n.id == "REQUIRED"
    if isinstance(n, ast.Subscript):
        return isinstance(n.value, ast.Name) and n.value.id.endswith("_REQUIRED")
    return isinstance(n, ast.Constant) and str(n.value).startswith("This field is required")


def _refusals_by_code():
    """(file, the function it is in, its field, code, words) of each refusal the server makes
    with a literal code: refuse(field, code, words), FieldError(field, code, words) and
    Problem(status, code, detail), the function's own line telling apart two of one name."""
    import ast

    from moolakata import paths

    root = paths.ROOT / "web/server/src/moolakata"
    for path in sorted(root.rglob("*.py")):

        def walk(n, fn):
            for ch in ast.iter_child_nodes(n):
                inner = ch if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
                yield inner, ch
                yield from walk(ch, inner)

        for fn, node in walk(ast.parse(path.read_text()), None):
            if not isinstance(node, ast.Call) or len(node.args) < 3:
                continue
            f = node.func
            name = getattr(f, "id", None) or getattr(f, "attr", None)
            code = node.args[1]
            if name not in ("refuse", "FieldError", "Problem") or not (
                isinstance(code, ast.Constant) and isinstance(code.value, str)
            ):
                continue
            where = (fn.name, fn.lineno) if fn is not None else None
            field = ast.unparse(node.args[0])
            yield path.relative_to(root), where, field, code.value, node.args[2]


def test_a_code_names_one_problem():
    """A code is the problem's, never shared by two (S13.8.3): a missing value's code is said
    of nothing else, and each problem a check finds at one field has a code of its own."""
    import ast

    missing, given, at = {}, {}, {}
    for path, fn, field, code, words in _refusals_by_code():
        (missing if _required(words) else given).setdefault(code, f"{path}:{words.lineno}")
        at.setdefault((path, fn, field, code), set()).add(ast.unparse(words))
    both = {c: (missing[c], given[c]) for c in missing.keys() & given.keys()}
    assert not both, f"a missing value's code said of a value given too: {both}"
    shared = {k: v for k, v in at.items() if len(v) > 1}
    assert not shared, f"several problems at one field with one code: {shared}"


# Names that say no field, a refusal at one of them is labeled "[value]" away from it, which
# names nothing on the screen (S12.15.4).
GENERIC = {"value", "field", "item"}


def test_a_refusal_names_its_real_field_never_a_generic_one():
    """A refusal is at its real field (S12.15.4): never a bare `value`, `field` or `item`,
    unless that is the record's own field, one of the model the check reads that has no key
    naming it (a valuation's value); a setting's or a figure's is at its key."""
    import ast

    from moolakata import paths

    root = paths.ROOT / "web/server/src/moolakata"
    trees = {p: ast.parse(p.read_text()) for p in sorted(root.rglob("*.py"))}
    classes = {
        c.name: c for t in trees.values() for c in ast.walk(t) if isinstance(c, ast.ClassDef)
    }

    def fields_of(name: str, depth: int = 0) -> set[str]:
        """A model's fields, its bases' among them."""
        c = classes.get(name)
        if c is None or depth > 5:
            return set()
        own = {a.target.id for a in c.body if isinstance(a, ast.AnnAssign)}
        bases = [b.id for b in c.bases if isinstance(b, ast.Name)]
        return own.union(*(fields_of(b, depth + 1) for b in bases))

    models = {name: fields_of(name) for name in classes}
    wrong = []
    for path, _fn, field, _code, words in _refusals_by_code():
        node = ast.parse(field, mode="eval").body
        name = node.value if isinstance(node, ast.Constant) else None
        if name not in GENERIC:
            continue
        fn = next(
            (
                f
                for f in ast.walk(trees[root / path])
                if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                and _fn == (f.name, f.lineno)
            ),
            None,
        )
        reads = (
            []
            if fn is None
            else [
                models.get(a.annotation.id, set())
                for a in fn.args.args
                if isinstance(a.annotation, ast.Name)
            ]
        )
        if not any(name in m and "key" not in m for m in reads):
            wrong.append(f"{path}:{words.lineno} at {name!r}")
    assert not wrong, "refusals at a generic field, to name the real one:\n" + "\n".join(wrong)


def test_a_typed_text_has_a_code_for_each_problem():
    # R3.11, S13.8.3: a blank, a length and each character refused are told apart by code.
    from moolakata import errors, people

    assert [e.code for e in errors.text_problems("name", "name", " ", 5)] == ["name-required"]
    long = errors.text_problems("name", "tag", "a,bcdef", 5, without={",": ("tag-comma", "No.")})
    assert [e.code for e in long] == ["tag-too-long", "tag-comma"]
    named = people.name_problems("name", "name", "a\tb" * 30)
    assert [e.code for e in named] == ["name-too-long", "name-not-one-line"]


@pytest.mark.parametrize(
    ("field", "message", "labels", "want"),
    [
        ("description", "At most 2,000 characters.", None,
         "At most 2,000 characters. [description]"),
        ("toDate", "Must be after the start.", None, "Must be after the start. [to date]"),
        ("builtOn", "This field is required.", {"builtOn": "Built on"},
         "This field is required. [Built on]"),
        ("builtOn", "Must be on or after the start.", None,
         "Must be on or after the start. [built on]"),
        ("inputs.people.0.personId", "This field is required.", {"personId": "Person"},
         "This field is required. [Person]"),
        ("groupIds", "Must be a group from the list.", None, "Must be a group from the list."),
        ("category", "No such categories.", None, "No such categories."),
        (None, "Shared with you to read only.", None, "Shared with you to read only."),
    ],
)  # fmt: skip
def test_a_refusal_away_from_its_field_names_it_as_the_browser_does(field, message, labels, want):
    # S12.15.4: the server's headline says it as the browser's `awayFrom`, the short function
    # words left out of the match.
    from moolakata import errors

    assert errors.away_from(field, message, labels) == want


def test_each_function_word_is_left_out_of_the_match():
    from moolakata import errors

    for w in errors.FUNCTION_WORDS:
        got = errors.away_from(f"{w}Field", f"Must be {w} the list.")
        assert got == f"Must be {w} the list. [{w} field]", w


def test_the_codes_a_typed_text_gives_are_in_the_openapi_document():
    # S13.8.3: the codes made after a subject are listed as the literal ones are.
    from moolakata import contract

    codes = set(contract.problem_codes())
    assert {"name-required", "name-too-long", "name-not-one-line", "name-has-chevron"} <= codes
    assert {"tag-required", "tag-too-long", "tag-has-comma", "symbol-required"} <= codes


def test_what_the_reader_may_do_never_travels_back():
    """`access` (the reader's permissions and whether a record is theirs) goes only from the server:
    no request body, nor anything one refers to, has it."""
    from moolakata import contract

    doc = contract.openapi_document()
    schemas = doc["components"]["schemas"]
    sent = {n for n, sc in schemas.items() if "x-entity" in sc}
    for ops in doc["paths"].values():
        for op in ops.values():
            for media in op.get("requestBody", {}).get("content", {}).values():
                ref = media.get("schema", {}).get("$ref", "")
                if ref:
                    sent.add(ref.rsplit("/", 1)[1])
    todo, seen = list(sent), set()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        props = schemas.get(name, {}).get("properties", {})
        assert "access" not in props and name != "Access", name
        todo += [m for m in re.findall(r'"#/components/schemas/([^"]+)"', json.dumps(props))]


def test_every_201_names_what_it_made_and_every_202_is_a_job(store, keyed_config):
    """S13.8.4, S13.8.7: Location on every 201 (the document says so, and the server adds it
    where a route doesn't), and a job resource for every 202."""
    from moolakata import contract
    from moolakata.ui.imports import JobOut

    app = create_app(Server(config=keyed_config, store=store, ready=True))
    routes = list(api_routes(app.routes))
    assert len(routes) > 200, "the app's routes, those of included routers too"
    not_jobs = [r.path for r in routes if r.status_code == 202 and r.response_model is not JobOut]
    assert not_jobs == []
    doc = contract.openapi_document()
    assert doc["info"]["version"] == app.version, "the document states the release (S13.8.9)"
    for path, ops in doc["paths"].items():
        for method, op in ops.items():
            if "201" in op["responses"]:
                assert "Location" in op["responses"]["201"].get("headers", {}), (method, path)


def test_a_201_without_its_own_location_is_given_one():
    from moolakata.middleware import location_of

    assert location_of("/ui/api/rules", b'{"items": []}') == "/ui/api/rules"
    assert location_of("/ui/api/persons", b'{"id": "Prsn_1"}') == "/ui/api/persons/Prsn_1"
    book = b'{"id": "TxBk_1", "filings": []}'
    assert location_of("/ui/api/tax-books/TxBk_1/filings", book) == "/ui/api/tax-books/TxBk_1"


def test_every_problem_code_and_every_422_is_in_the_openapi_document():
    # S13.8.3: the codes the error handlers answer are listed too, a field's own codes by
    # their pattern, and a 422 is a problem document, never FastAPI's shape.
    from moolakata import contract

    doc = contract.openapi_document()
    codes = set(doc["components"]["schemas"]["Problem"]["properties"]["code"]["enum"])
    assert {"invalid-request", "server-error", "method-not-allowed", "http-error"} <= codes
    assert "HTTPValidationError" not in doc["components"]["schemas"]
    for ops in doc["paths"].values():
        for op in ops.values():
            if isinstance(op, dict) and "422" in op.get("responses", {}):
                assert op["responses"]["422"] == {"$ref": "#/components/responses/Problem"}


def test_a_change_without_its_version_or_with_one_not_a_number_is_refused(server):
    """S13.8.6: If-Match missing is 428, not a whole number 400, before anything is read."""
    from conftest import make_user, sign_in

    make_user(server, "jane")
    c = sign_in(server, "jane")
    path = "/ui/api/transactions/Txn_00000000000000000000000000/keep"
    for headers, status in (({}, 428), ({"If-Match": '"two"'}, 400)):
        r = c.post(path, headers=headers)
        assert r.status_code == status, r.text
        assert (r.json()["code"], r.json()["detail"]) == (
            "version-required", "The record's version is required in If-Match."
        )  # fmt: skip


@pytest.mark.parametrize(("kind", "words"), [("Quantity", "quantities"), ("Rate", "rates")])
def test_a_quantity_or_a_rate_is_never_taken_through_a_float(kind, words):
    """R1.9: an exact number is never a float: one made in the server refuses it."""
    from decimal import Decimal

    from pydantic import TypeAdapter, ValidationError

    from moolakata.ui import conventions

    t = TypeAdapter(getattr(conventions, kind))
    with pytest.raises(ValidationError, match=f"{words} are exact"):
        t.validate_python(2.5)
    assert t.validate_python(Decimal("2.5")) == Decimal("2.5")


def test_a_requests_exact_body_is_read_once():
    import asyncio

    from moolakata.ui.conventions import ExactRequest, Sent

    sent = [{"type": "http.request", "body": b'{"amount": 1234.50}', "more_body": False}]

    async def receive():
        return sent.pop(0)

    async def scenario():
        r = ExactRequest({"type": "http", "method": "POST", "headers": []}, receive)
        return await r.json(), await r.json()

    first, again = asyncio.run(scenario())
    assert first is again and isinstance(first["amount"], Sent)
    assert str(first["amount"]) == "1234.50"


def test_an_idempotency_key_is_forgotten_after_a_day():
    """S13.8.8: a repeat within 24 hours gets the first answer; after, none."""
    from moolakata.ui.conventions import Idempotency

    # Kept from an instant past the clock's start, as a monotonic clock's are: the day runs
    # from when it was kept.
    now = [1000.0]
    seen = Idempotency(clock=lambda: now[0])
    seen.remember("User_a", "k1", 201, {"id": "x"}, {})
    now[0] = 1000 + Idempotency.TTL
    assert seen.lookup("User_a", "k1") == (201, {"id": "x"}, {})
    now[0] = 1000 + Idempotency.TTL + 1
    assert seen.lookup("User_a", "k1") is None


def test_a_quantity_keeps_up_to_eighteen_places():
    """S13.8.2: a quantity (shares, coins) is exact to 18 places; one more is refused."""
    from decimal import Decimal

    from pydantic import TypeAdapter, ValidationError

    from moolakata.ui.conventions import Quantity

    t = TypeAdapter(Quantity)
    assert t.validate_python("0.000000000000000001") == Decimal("1e-18")
    with pytest.raises(ValidationError, match="at most 18 decimal places"):
        t.validate_python("0.0000000000000000001")


def test_an_id_field_documents_its_table_and_its_one_spelling():
    """schema.md §2, S17.3.9.2: an id field's schema is a string of its table's prefix and an
    id's one spelling, and names the prefix (`x-prefix`) for the browser's fields."""
    from pydantic import TypeAdapter

    from moolakata import ids
    from moolakata.ui.conventions import IdOf

    schema = TypeAdapter(IdOf("Orgzn")).json_schema()
    assert set(schema) == {"type", "pattern", "x-prefix"}
    assert (schema["type"], schema["x-prefix"]) == ("string", "Orgzn")
    good = ids.new_id("Orgzn")
    assert re.fullmatch(schema["pattern"], good)
    tail = good.split("_", 1)[1]
    for wrong in (
        ids.new_id("Dnatn"),  # another table's
        f"Orgzn_8{tail[1:]}",  # more than 128 bits
        f"Orgzn_{tail[:-1]}u",  # a letter an id never spells
        f"Orgzn_{tail[:-1]}",  # one short
        f"Orgzn_{tail}0",  # one long
    ):
        assert not re.fullmatch(schema["pattern"], wrong), wrong


def test_an_id_field_takes_an_id_of_its_table_alone():
    """schema.md §2: an id field takes an id of its own table in its one spelling, refusing
    another table's and any other spelling, in its words."""
    from pydantic import TypeAdapter, ValidationError

    from moolakata import ids
    from moolakata.ui.conventions import IdOf

    field = TypeAdapter(IdOf("Orgzn"))
    good = ids.new_id("Orgzn")
    assert field.validate_python(good) == good
    for wrong in (ids.new_id("Dnatn"), good[:-1], "Orgzn"):
        with pytest.raises(ValidationError) as e:
            field.validate_python(wrong)
        assert [x["msg"] for x in e.value.errors()] == ["Value error, not an id of Orgzn"]


def test_a_rate_as_sent_keeps_to_its_places_and_one_worked_out_is_taken_as_it_is():
    """S1.9.1, R1.9: a loan's rate as a request sends it, a number or its text, is taken to
    three places, an ARM's reset rate to four, one place more refused; a rate the server
    worked out is taken as it is; a float never, in its words. The fields are built at
    import, so their check is also built here, where a test reaches it."""
    from decimal import Decimal
    from typing import Annotated

    from pydantic import BeforeValidator, TypeAdapter, ValidationError

    from moolakata.ui import conventions
    from moolakata.ui.conventions import Sent

    def rate_of(places):
        return TypeAdapter(Annotated[Decimal, BeforeValidator(conventions._rate_in(places))])

    for rate, reset in (
        (TypeAdapter(conventions.Rate), TypeAdapter(conventions.ResetRate)),
        (rate_of(3), rate_of(4)),
    ):
        assert rate.validate_python(Sent("6.875")) == Decimal("6.875")
        assert rate.validate_python("6.875") == Decimal("6.875")
        assert reset.validate_python(Sent("7.3125")) == Decimal("7.3125")
        worked = Decimal("6.87512")
        assert rate.validate_python(worked) == worked
        for t, v, places in ((rate, "6.8755", 3), (reset, "7.31255", 4)):
            with pytest.raises(ValidationError) as e:
                t.validate_python(Sent(v))
            assert [x["msg"] for x in e.value.errors()] == [
                f"Value error, at most {places} decimal places"
            ]
        with pytest.raises(ValidationError) as e:
            rate.validate_python(6.875)
        assert [x["msg"] for x in e.value.errors()] == [
            "Value error, rates are exact: send the number as written, never through a float"
        ]


def test_a_list_answered_to_a_get_is_paged_and_no_other_list_is():
    """S13.8.5: every GET that answers a list takes ?offset= and ?limit= and answers a Page,
    a path's own parameters kept; a list answered to anything but a GET is answered whole."""
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from moolakata.ui.conventions import ExactRoute, Page

    router = APIRouter(route_class=ExactRoute)

    @router.get("/rows", response_model=list[int])
    def rows():
        return [1, 2, 3]

    @router.get("/upto/{n}", response_model=list[int])
    def upto(n: int):
        return list(range(n))

    @router.post("/rows", response_model=list[int])
    def made():
        return [1, 2, 3]

    def plain():
        return [4, 5]

    # A route added with no methods named is a GET.
    router.add_api_route("/plain", plain, response_model=list[int])
    app = FastAPI()
    app.include_router(router)
    models = {(r.path, *sorted(r.methods)): r.response_model for r in router.routes}
    assert models == {
        ("/rows", "GET"): Page[int],
        ("/upto/{n}", "GET"): Page[int],
        ("/rows", "POST"): list[int],
        ("/plain", "GET"): Page[int],
    }
    c = TestClient(app)
    # A list held whole comes in no blocks: it has no cursor.
    page = {"items": [2], "total": 3, "offset": 1, "limit": 1, "cursorToken": None}
    assert c.get("/rows", params={"offset": 1, "limit": 1}).json() == page
    assert c.get("/upto/4", params={"offset": 2}).json()["items"] == [2, 3]
    assert c.get("/plain").json()["items"] == [4, 5]
    assert c.post("/rows").json() == [1, 2, 3]


def test_words_written_out_for_a_printed_export():
    """S12.3: words that name no amount are written out as they are; words that name amounts
    with the amounts written in."""
    from decimal import Decimal

    from moolakata.ui.conventions import SaidOut, plain

    assert plain("Rent") == "Rent"
    out = SaidOut(text="{0} left", amounts=[Decimal("5.00")])
    assert plain(out) == out.plain() != out.text


def test_a_page_of_a_select_counts_every_row_and_none_is_zero(server):
    """S13.8.5: a page of a SELECT holds its part of the rows, in order, and how many there
    are in all; a SELECT with none counts 0."""
    from conftest import make_user
    from sqlalchemy import false, select

    from moolakata.store.entities.users import User
    from moolakata.ui.conventions import Paging

    make_user(server, "jane")
    make_user(server, "john")
    with server.db.read(unscoped="test") as s:
        everyone = s.scalars(select(User).order_by(User.id)).all()
        q = select(User).order_by(User.id)
        assert Paging(offset=1, limit=1).query(s, q) == ([everyone[1]], len(everyone))
        assert Paging(offset=0, limit=5).query(s, q.where(false())) == ([], 0)
        # A list's cursor is an id of its model: a query that lists columns first has none.
        with pytest.raises(ValueError, match="selects its model first"):
            Paging(offset=0, limit=5).query(s, select(User.id))


def test_everything_is_a_whole_list_from_its_first_row():
    """A list route called by the server itself (MCP, a linked server) takes the whole list."""
    from moolakata.ui.conventions import MAX_LIMIT, everything

    assert everything().page([1, 2, 3]) == {
        "items": [1, 2, 3], "total": 3, "offset": 0, "limit": MAX_LIMIT
    }  # fmt: skip


def _if_match(value: str | None) -> int:
    from starlette.requests import Request

    headers = [] if value is None else [(b"if-match", value.encode())]
    return if_match(Request({"type": "http", "headers": headers}))


def test_if_match_reads_an_entity_tag_strong_or_weak_and_refuses_one_not_a_number():
    """S13.8.6: If-Match carries the version as an entity tag, quoted as the browser sends it,
    weak (`W/"3"`) or bare; missing is 428, not a whole number 400."""
    from moolakata.errors import Problem

    for value, version in (('"3"', 3), ('W/"3"', 3), ("3", 3), (' "12" ', 12), ('"0"', 0)):
        assert _if_match(value) == version, value
    for value, status in ((None, 428), ("", 428), ('""', 428), ('"two"', 400), ('w/"3"', 400)):
        with pytest.raises(Problem) as got:
            _if_match(value)
        assert (got.value.status, got.value.code) == (status, "version-required"), value


def test_a_stale_change_is_answered_with_the_record_as_it_is_and_its_version():
    """S13.8.6: a change made against another version is refused 412 `stale-version`, carrying
    the record as it is now (`current`) and its version; a create (version 0) matches only
    when there is no record yet."""
    from types import SimpleNamespace

    from moolakata.errors import Problem
    from moolakata.ui.conventions import check

    def refused(record, version, current) -> dict:
        with pytest.raises(Problem) as got:
            check(record, version, current)
        assert (got.value.status, got.value.code) == (412, "stale-version")
        return got.value.extra

    record = SimpleNamespace(version=3)
    check(record, 3, None)
    check(None, 0, None)
    # The record's own version, whatever the answer holds; `current` given or made.
    assert refused(record, 2, lambda: {"id": "Acct_1"}) == {
        "current": {"id": "Acct_1"}, "version": 3
    }  # fmt: skip
    assert refused(record, 0, "as it is") == {"current": "as it is", "version": 3}
    # Made against a version where there is no record: none now, at version 0.
    assert refused(None, 2, None) == {"current": None, "version": 0}


def test_a_stale_answer_carries_the_version_given_else_the_records_own():
    """S13.8.6: `stale` answers with the record as it is now and the version to make the
    change again against: the one given, else the record's own, else none at all."""
    from moolakata.ui.conventions import Gone, stale

    def extra(*args) -> dict:
        p = stale(*args)
        assert (p.status, p.code) == (412, "stale-version")
        return p.extra

    assert extra({"id": "Acct_1", "version": 4}) == {
        "current": {"id": "Acct_1", "version": 4}, "version": 4
    }  # fmt: skip
    assert extra({"id": "Acct_1", "version": 4}, 5) == {
        "current": {"id": "Acct_1", "version": 4}, "version": 5
    }  # fmt: skip
    assert extra({"id": "Acct_1"}, 3) == {"current": {"id": "Acct_1"}, "version": 3}
    assert extra({"id": "Acct_1"}) == {"current": {"id": "Acct_1"}}
    assert extra(["Acct_1"]) == {"current": ["Acct_1"]}
    assert extra(Gone(id="Acct_1", version=2)) == {
        "current": {"id": "Acct_1", "deletedAt": None, "version": 2}, "version": 2
    }  # fmt: skip


def test_the_version_of_records_replaced_together_sums_them_deleted_ones_too(server):
    """S13.8.6: the version of what is made of many records is the sum of theirs, deleted
    ones counted though the reader can't see them; of none, 0 (what a create sends)."""
    from conftest import make_user, sign_in
    from test_accounts import new_account

    from moolakata.store.entities.accounts import Account
    from moolakata.ui.conventions import version_of

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    kept, gone = new_account(c, name="Kept"), new_account(c, name="Gone")
    with server.db.tx(unscoped="test") as s:
        s.get(Account, kept["id"]).version = 4
        s.get(Account, gone["id"]).version = 7
        s.get(Account, gone["id"]).mark_deleted(SYSTEM, dt.datetime(2026, 9, 1, tzinfo=dt.UTC))
    with server.db.read(unscoped="test") as s:
        versions = [s.get(Account, a["id"]).version for a in (kept, gone)]
    with server.db.read(user=jane.id) as s:
        assert s.get(Account, gone["id"]) is None  # not the reader's to see
        assert version_of(s, Account, Account.ownerId == jane.id) == sum(versions) > versions[0]
        assert version_of(s, Account, Account.ownerId == "User_nobody") == 0


def test_a_request_without_a_body_has_no_json():
    """An empty body reads as no JSON (None), never as a refusal to parse it."""
    import asyncio

    from moolakata.ui.conventions import ExactRequest

    sent = [{"type": "http.request", "body": b"", "more_body": False}]

    async def receive():
        return sent.pop(0)

    async def scenario():
        return await ExactRequest({"type": "http", "method": "POST", "headers": []}, receive).json()

    assert asyncio.run(scenario()) is None


def _exact_app(route):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from moolakata.ui.conventions import ExactRoute

    router = APIRouter(route_class=ExactRoute)
    route(router)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_an_exact_answer_declares_the_length_of_its_body_as_sent():
    """S13.8.2: an amount is written as a number literal, the mark that carried it taken off;
    the answer's Content-Length is that of the body sent, or a client reads it short."""
    from decimal import Decimal

    from moolakata.ui.conventions import Model, Money, Quantity

    class Out(Model):
        amount: Money
        shares: Quantity

    def route(router):
        @router.get("/one", response_model=Out)
        def one():
            return Out(amount=Decimal("1234.5"), shares=Decimal("2.125"))

    r = _exact_app(route).get("/one")
    assert r.content == b'{"amount":1234.50,"shares":2.125}'
    assert r.headers.get_list("content-length") == [str(len(r.content))]


def test_a_streamed_answer_passes_through_whatever_its_type():
    """A streamed answer has no body to take marks off, JSON or not: it is sent as it is."""
    from fastapi.responses import StreamingResponse

    def route(router):
        @router.get("/stream", response_class=StreamingResponse)
        def stream():
            return StreamingResponse(iter([b'{"amount": 1.50}']), media_type="application/json")

    r = _exact_app(route).get("/stream")
    assert (r.status_code, r.content) == (200, b'{"amount": 1.50}')
