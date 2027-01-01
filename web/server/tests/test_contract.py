"""The code generator (R3.9, S17.5), in-process: the JSDoc types and the drafts' fields from a
small OpenAPI document, and `write` and `check` on a temporary copy. `web/check static` runs it
as a process on the real routes; these run its branches where the tests measure them."""

import json

import pytest

from moolakata import contract, errors

T = contract._js_type
F = contract._field


@pytest.mark.parametrize(
    ("schema", "js"),
    [
        ({"$ref": "#/components/schemas/A-b.c"}, "A_b_c"),
        ({"const": "x"}, '"x"'),
        ({"enum": ["a", 1]}, '("a" | 1)'),
        ({"anyOf": [{"type": "string"}, {"type": "null"}]}, "(string | null)"),
        # The same type twice is named once, and one alone needs no brackets.
        ({"oneOf": [{"type": "string"}, {"type": "string"}]}, "string"),
        ({"allOf": [{"type": "boolean"}]}, "boolean"),
        ({"type": "number", "format": "money"}, "import('../kit/dec.js').Dec"),
        ({"type": "number", "format": "decimal"}, "import('../kit/dec.js').Dec"),
        ({"type": "number"}, "number"),
        ({"type": "integer"}, "number"),
        ({"type": "null"}, "null"),
        ({"type": "array", "items": {"type": "integer"}}, "Array<number>"),
        ({"type": "array"}, "Array<unknown>"),
        ({"type": "object", "additionalProperties": {"type": "string"}}, "Object<string, string>"),
        ({"type": "object", "additionalProperties": True}, "Object<string, unknown>"),
        ({"type": "object"}, "Object<string, unknown>"),
        # Two of allOf aren't merged: the type is left unknown.
        ({"allOf": [{"type": "string"}, {"type": "integer"}]}, "unknown"),
        ({}, "unknown"),
    ],
)
def test_a_schema_is_typed_for_jsdoc(schema, js):
    assert T(schema) == js


def test_a_long_union_is_one_member_per_line_so_additions_merge():
    # One member per line, each led by its `|`, so two changes that each add one touch
    # different lines (#777); a union that fits stays on its line.
    assert contract._js_lines({"enum": ["a", "b"]}, 11) == ['("a" | "b")']
    assert contract._js_lines({"enum": ["a", "b"]}, 10) == ["(", '  | "a"', '  | "b"', ")"]
    nested = {"anyOf": [{"enum": ["a", "b"]}, {"type": "string"}, {"type": "string"}]}
    assert contract._js_lines({"allOf": [nested]}, 12) == [
        "(",
        "  | (",
        '      | "a"',
        '      | "b"',
        "    )",
        "  | string",
        ")",
    ]
    # Not a union, left on its line; a union of one once repeats are dropped, broken as its type.
    long_array = {"type": "array", "items": {"enum": ["a", "b"]}}
    assert contract._js_lines(long_array, 4) == ['Array<("a" | "b")>']
    assert contract._js_lines({"oneOf": [{"enum": ["a", "b"]}] * 2}, 4) == [
        "(",
        '  | "a"',
        '  | "b"',
        ")",
    ]


def test_the_types_write_a_long_union_one_member_per_line():
    codes = [f"code-{n:02}" for n in range(12)]
    doc = {
        "paths": {},
        "components": {
            "schemas": {
                "Problem": {"type": "object", "properties": {"code": {"enum": codes}}},
                "Code": {"enum": codes},
            }
        },
    }
    js = contract.types_js(doc)
    members = "".join(f' *   | "{c}"\n' for c in codes)
    assert f" * @property {{(\n{members} * )}} [code]\n" in js
    assert f" * @typedef {{(\n{members} * )}} Code\n" in js
    assert max(len(line) for line in js.splitlines()) <= contract.WIDTH


SCHEMAS = {"Color": {"enum": ["red", "blue"]}, "Thing": {"type": "object"}}


@pytest.mark.parametrize(
    ("schema", "spec"),
    [
        ({"anyOf": [{"type": "string"}, {"type": "null"}]}, {"type": "text", "nullable": True}),
        ({"oneOf": [{"type": "integer"}]}, {"type": "int"}),
        # Two types besides null are a value the draft keeps as it is.
        ({"anyOf": [{"type": "string"}, {"type": "integer"}]}, {"type": "json"}),
        ({"allOf": [{"type": "boolean"}]}, {"type": "bool"}),
        (
            {"allOf": [{"$ref": "#/components/schemas/Color"}]},
            {"type": "choice", "choices": ["red", "blue"]},
        ),
        # A reference to an enumeration is its choices; to anything else, its schema's name.
        ({"$ref": "#/components/schemas/Color"}, {"type": "choice", "choices": ["red", "blue"]}),
        ({"$ref": "#/components/schemas/Thing"}, {"type": "json", "schema": "Thing"}),
        ({"$ref": "#/components/schemas/Missing"}, {"type": "json", "schema": "Missing"}),
        ({"const": "only"}, {"type": "choice", "choices": ["only"]}),
        ({"x-kind": "percent", "type": "number"}, {"type": "percent"}),
        ({"type": "string", "x-prefix": "acc"}, {"type": "ref", "prefix": "acc"}),
        ({"type": "string", "format": "date"}, {"type": "date"}),
        ({"type": "string", "format": "date-time"}, {"type": "timestamp"}),
        ({"type": "string", "format": "email"}, {"type": "text"}),
        ({"type": "number", "format": "money"}, {"type": "money"}),
        ({"type": "number", "format": "decimal"}, {"type": "quantity"}),
        (
            {"type": "array", "items": {"type": "integer"}},
            {"type": "list", "items": {"type": "int"}},
        ),
        (
            {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
            {"type": "list", "items": {"type": "text"}, "set": True},
        ),
        ({"type": "array"}, {"type": "list", "items": {"type": "json"}}),
        ({"type": "object"}, {"type": "json"}),
    ],
)
def test_a_field_is_typed_for_the_drafts(schema, spec):
    assert F(schema, SCHEMAS) == spec


def test_refs_are_found_however_deep():
    found: set[str] = set()
    contract._refs(
        {"a": [{"$ref": "#/x/One"}, {"b": {"$ref": "#/x/Two"}}], "$ref": 3, "c": [[1, "s"]]},
        found,
    )
    assert found == {"One", "Two"}


def _doc() -> dict:
    """A small document: one kind of record the save takes, the schemas it refers to (one of
    them only through another), and one nothing refers to."""
    return {
        "paths": {
            "/x": {
                "parameters": [{"name": "id"}],  # not an operation: left alone
                "summary": "a path's own summary",
                "get": {"responses": {"200": {}}},
                "post": {"responses": {"201": {}}},
                "put": {"summary": "no responses"},
            }
        },
        "components": {
            "schemas": {
                "AccountFields": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {
                        "name": {"type": "string"},
                        "kind": {"$ref": "#/components/schemas/Kind"},
                        "two-words": {"$ref": "#/components/schemas/Nested"},
                    },
                    "x-entity": "acc",
                    "x-creates": {"who": "admin"},
                },
                "Kind": {"enum": ["a", "b"], "description": "A kind.\n\nOf account.  "},
                "Nested": {"type": "object", "properties": {"deep": {"$ref": "#/x/Deeper"}}},
                "Deeper": {"type": "object"},
                "Unused": {"type": "object", "properties": {"z": {"type": "integer"}}},
            }
        },
    }


def test_the_types_list_every_schema_with_its_properties():
    js = contract.types_js(_doc())
    assert js.startswith("// Generated from the API's OpenAPI document")
    assert " * @typedef {Object} AccountFields\n * @property {string} name\n" in js
    assert " * @property {Kind} [kind]\n * @property {Nested} [two-words]\n" in js
    # A description's lines, each with no trailing space; a schema with no properties is typed.
    assert '/**\n * A kind.\n *\n * Of account.\n * @typedef {("a" | "b")} Kind\n */' in js
    assert " * @typedef {Object} Deeper\n" in js
    assert js.endswith("export {};\n")


def test_a_schema_with_properties_and_no_type_is_typed_as_an_object():
    doc = {
        "paths": {},
        "components": {"schemas": {"Loose": {"properties": {"a": {"type": "integer"}}}}},
    }
    assert " * @typedef {Object} Loose\n * @property {number} [a]\n" in contract.types_js(doc)


def test_the_fields_are_the_kinds_and_what_they_refer_to_however_deep():
    js = contract.fields_js(_doc())
    assert "  AccountFields: {\n    name: " in js
    # A property that isn't a JavaScript name is quoted.
    assert '    "two-words": {"type": "json", "schema": "Nested"},' in js
    assert "  Nested: {\n    deep: " in js
    # Deeper is wanted but has no properties; Unused is referred to by no kind.
    assert "Deeper:" not in js and "Unused" not in js
    assert '  acc: {"who": "admin"},\n};\n' in js


def test_the_fields_follow_references_two_deep_skip_a_missing_one_and_keep_text_as_it_is():
    # S17.3.9.2: what a kind's fields refer to through another is typed too; a reference to a
    # schema the document lacks gives no fields of its own (as `_field` types it: json, by its
    # name); a choice is written as it is, as the OpenAPI file is.
    ref = "#/components/schemas/"
    doc = {
        "paths": {},
        "components": {
            "schemas": {
                "ThingFields": {
                    "type": "object",
                    "properties": {
                        "next": {"$ref": ref + "Mid"},
                        "gone": {"$ref": ref + "Missing"},
                        "color": {"enum": ["rouge", "écarlate"]},
                    },
                    "x-entity": "Thg",
                    "x-creates": {"who": "anyone"},
                },
                "Mid": {"type": "object", "properties": {"deep": {"$ref": ref + "Deep"}}},
                "Deep": {"type": "object", "properties": {"n": {"type": "integer"}}},
            }
        },
    }
    js = contract.fields_js(doc)
    assert '    color: {"type": "choice", "choices": ["rouge", "écarlate"]},' in js
    assert '    gone: {"type": "json", "schema": "Missing"},' in js
    assert '  Mid: {\n    deep: {"type": "json", "schema": "Deep"},\n  },' in js
    assert '  Deep: {\n    n: {"type": "int"},\n  },' in js
    assert "Missing: {" not in js


def test_a_document_with_no_schemas_gives_empty_files():
    empty = {"paths": {}}  # an empty dict would be read as none given, and the routes' taken
    assert contract.types_js(empty).endswith("the routes give.\n\nexport {};\n")
    assert "export const FIELDS = {\n};" in contract.fields_js(empty)
    assert "export const CREATES = {\n};" in contract.fields_js(empty)


def test_the_problems_skip_what_isnt_an_operation_and_a_201_names_its_location():
    doc = _doc()
    contract._problems(doc)
    contract._created(doc)
    ops = doc["paths"]["/x"]
    assert ops["parameters"] == [{"name": "id"}] and ops["summary"] == "a path's own summary"
    assert "responses" not in ops["put"]
    assert ops["get"]["responses"]["default"] == {"$ref": "#/components/responses/Problem"}
    assert "Location" in ops["post"]["responses"]["201"]["headers"]
    assert "headers" not in ops["get"]["responses"]["200"]


def test_the_openapi_json_is_sorted_and_ends_with_a_line():
    assert contract.openapi_json({"b": 1, "a": "é"}) == '{\n  "a": "é",\n  "b": 1\n}\n'


def test_the_document_names_the_api_as_the_committed_contract_does():
    # The contract is web/ui/api/openapi.json (R3.9, docs/api.md): the document built from the
    # routes carries the same title and description, and states the release (S13.8.9). The
    # whole files are compared by `web/check static`.
    info = contract.openapi_document()["info"]
    assert info == json.loads(contract.OPENAPI_FILE.read_text())["info"]
    assert info["title"] == "MoolaKata" and info["version"] == contract.paths.version()


def test_a_refusal_is_the_problem_document_the_committed_contract_describes():
    # S13.8.3 (RFC 9457): every refusal, a request's refused fields included, is the problem
    # document the contract (web/ui/api/openapi.json, R3.9) describes, its codes those the
    # server names; FastAPI's own validation shapes are never described.
    # Built within the test, never by a shared fixture: a mutation run maps a change to
    # the tests that reach its function, and a fixture made once is reached by one alone.
    doc = contract.openapi_document()
    committed = json.loads(contract.OPENAPI_FILE.read_text())["components"]
    schemas = doc["components"]["schemas"]
    # The codes are read from the source as it is, so they're compared as such; the rest of
    # each schema is the committed one's.
    codes = contract.problem_codes()
    assert schemas["Problem"]["properties"]["code"]["enum"] == codes
    assert schemas["ProblemFieldError"]["properties"]["code"]["anyOf"][0]["enum"] == codes
    want = committed["schemas"]
    want["Problem"]["properties"]["code"]["enum"] = codes
    want["ProblemFieldError"]["properties"]["code"]["anyOf"][0]["enum"] = codes
    assert schemas["Problem"] == want["Problem"]
    assert schemas["ProblemFieldError"] == want["ProblemFieldError"]
    assert doc["components"]["responses"] == committed["responses"]
    assert {"HTTPValidationError", "ValidationError"}.isdisjoint(schemas)


def test_a_201_names_where_what_it_made_is_read_as_the_committed_contract_does():
    # S13.8.4: a 201 names what it made in `Location`, described as the contract
    # (web/ui/api/openapi.json, R3.9) describes it; a document with no paths yet is left be.
    committed = json.loads(contract.OPENAPI_FILE.read_text())["paths"]
    locations = [
        op["responses"]["201"]["headers"]["Location"]
        for ops in committed.values()
        for op in ops.values()
        if isinstance(op, dict) and "201" in op.get("responses", {})
    ]
    assert locations
    doc = _doc()
    contract._created(doc)
    made = doc["paths"]["/x"]["post"]["responses"]["201"]["headers"]["Location"]
    assert all(location == made for location in locations)
    empty: dict = {}
    contract._created(empty)
    assert empty == {}


def test_the_generated_files_are_the_committed_ones():
    # R3.9, S17.5: the JSDoc types and the drafts' fields the routes give are the committed
    # files, as `web/check static` compares them. The problem codes are read from the source
    # as it is, so the committed ones stand in for them here (the problem test compares them).
    doc = contract.openapi_document()
    committed = json.loads(contract.OPENAPI_FILE.read_text())["components"]["schemas"]
    codes = committed["Problem"]["properties"]["code"]["enum"]
    schemas = doc["components"]["schemas"]
    schemas["Problem"]["properties"]["code"]["enum"] = codes
    schemas["ProblemFieldError"]["properties"]["code"]["anyOf"][0]["enum"] = codes
    assert contract.types_js(doc) == contract.TYPES_FILE.read_text()
    assert contract.fields_js(doc) == contract.FIELDS_FILE.read_text()


def test_a_jsdoc_tag_breaks_its_union_only_when_the_whole_line_passes_the_width():
    # A tag's line is at most WIDTH (100) with its tag and name (#777): " * @property {} n" is
    # 17 of them, so a type of 83 fits on the line and one of 84 is broken a member a line.
    fits = {"enum": ["a" * 73, "b"]}
    assert contract._jsdoc_tag("@property", fits, "n") == [
        f' * @property {{("{"a" * 73}" | "b")}} n'
    ]
    assert len(contract._jsdoc_tag("@property", fits, "n")[0]) == contract.WIDTH
    assert contract._jsdoc_tag("@property", {"enum": ["a" * 74, "b"]}, "n") == [
        " * @property {(",
        f' *   | "{"a" * 74}"',
        ' *   | "b"',
        " * )} n",
    ]


def test_a_union_inside_a_union_keeps_to_its_line_when_it_fits_its_indent():
    # A member is written after "  | ", so a member union has four less than its parent; one
    # exactly that long stays on its line.
    nested = {"anyOf": [{"enum": ["a", "b"]}, {"type": "string"}]}
    assert contract._js_lines(nested, 15) == ["(", '  | ("a" | "b")', "  | string", ")"]
    assert contract._js_lines(nested, 14) == [
        "(",
        "  | (",
        '      | "a"',
        '      | "b"',
        "    )",
        "  | string",
        ")",
    ]


def test_the_problems_fill_a_document_with_no_schemas_or_paths_yet():
    doc: dict = {}
    contract._problems(doc)
    assert set(doc["components"]["schemas"]) == {"Problem", "ProblemFieldError"}
    assert set(doc["components"]["responses"]) == {"Problem"}


def test_the_problem_codes_are_every_code_its_calls_and_error_classes_name(tmp_path, monkeypatch):
    # S13.8.3: a code is the second argument of a problem's call, by its bare name or as a
    # module's attribute, with or without words after it, or one of an error class's CODES;
    # a code held in a variable, another call's second argument or a call without one isn't.
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "routes.py").write_text(
        "from . import errors\n"
        "class Refused(Exception):\n"
        "    CODES = ('declared-a', 'declared-b')\n"
        "Problem(409, 'two-arguments')\n"
        "errors.Problem(400, 'by-attribute', 'Its words.')\n"
        "refuse(e, 'refused', 'Its words.')\n"
        "FieldError('name', 'field-code')\n"
        "errors.problem_response(403, 'by-attribute-two')\n"
        "other(400, 'not-a-problem')\n"
        "Problem(400)\n"
        "Problem(400, code)\n"
        "CALLS[0](400, 'not-named')\n"
    )
    monkeypatch.setattr(contract.paths, "PACKAGE", tmp_path)
    assert contract.problem_codes() == sorted(
        {
            "declared-a",
            "declared-b",
            "two-arguments",
            "by-attribute",
            "refused",
            "field-code",
            "by-attribute-two",
            *contract.HANDLER_CODES,
            # the request model's, by its kinds (S17.3.11)
            *(errors.refused_code(k) for k in errors.REFUSED),
            "input.value-invalid",
        }
    )


@pytest.fixture
def kinds(config):
    """Every kind of record the save takes, registered as the app's routes are imported."""
    from moolakata.app import Server, create_app
    from moolakata.ui import save

    create_app(Server(config=config))
    return save.KINDS


def test_each_kind_the_save_takes_is_a_schema_marked_with_its_prefix_and_who_may_make_one(kinds):
    # S13.8.11, S17.3.9.2: the drafts' fields and `draft.canAdd` read these schemas by their
    # marks; a document that has no schemas yet gets them all the same.
    doc = {}
    contract._saved(doc)
    schemas = doc["components"]["schemas"]
    for prefix, kind in kinds.items():
        schema = schemas[kind.fields.__name__]
        assert schema["x-entity"] == prefix
        assert schema["x-creates"] == contract.creates_json(kind.entity)
        assert "$defs" not in schema
    # What a kind's fields refer to (an enum, a nested record) is a schema of its own beside
    # it, referred to where the document keeps its schemas.
    refs: list[str] = []

    def collect(node) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("$ref"), str):
                refs.append(node["$ref"])
            for v in node.values():
                collect(v)
        elif isinstance(node, list):
            for v in node:
                collect(v)

    collect(schemas)
    assert "#/components/schemas/TransferLot" in refs  # a transfer's lots
    for ref in refs:
        assert ref.startswith("#/components/schemas/") and ref.rsplit("/", 1)[-1] in schemas
    assert None not in schemas


def test_who_may_make_a_record_is_its_rule_as_the_browser_reads_it(kinds):
    # docs/schema.md §7.9: a parent's permission named by a key, by a kind column and a key,
    # every one of several, or who; `draft.canAdd` reads these keys.
    creates = {p: contract.creates_json(kinds[p].entity) for p in ("Acct", "Setng", "Txn", "DcLnk")}
    assert creates == {
        "Acct": {"who": "anyone"},
        "Setng": {"who": "admin"},
        "Txn": {"via": "accountId", "needs": "writable"},
        "DcLnk": {
            "allOf": [
                {"via": "documentId", "needs": "writable"},
                {"via": "itemId", "byKind": "kind", "needs": "writable"},
            ]
        },
    }


@pytest.fixture
def generated(tmp_path, monkeypatch):
    """The generator writing to a temporary copy of the repository's layout."""
    monkeypatch.setattr(contract, "openapi_document", _doc)
    monkeypatch.setattr(contract.paths, "ROOT", tmp_path)
    files = {
        name: tmp_path / "web" / "ui" / "api" / f"{name}"
        for name in ("openapi.json", "types.js", "fields.js")
    }
    monkeypatch.setattr(contract, "OPENAPI_FILE", files["openapi.json"])
    monkeypatch.setattr(contract, "TYPES_FILE", files["types.js"])
    monkeypatch.setattr(contract, "FIELDS_FILE", files["fields.js"])
    return files


def test_write_makes_the_files_and_check_then_passes(generated, capsys):
    assert contract.main(["contract", "check"]) == 1  # none there yet
    err = capsys.readouterr().err
    assert "web/ui/api/openapi.json is out of date: run `web/dev.sh codegen`" in err
    assert contract.main(["contract", "write"]) == 0
    assert json.loads(generated["openapi.json"].read_text()) == _doc()
    assert generated["types.js"].read_text() == contract.types_js(_doc())
    assert contract.main(["contract", "check"]) == 0
    assert capsys.readouterr().err == ""


def test_check_names_only_the_file_that_differs(generated, capsys):
    contract.main(["contract", "write"])
    generated["fields.js"].write_text("// edited by hand\n")
    assert contract.main(["contract", "check"]) == 1
    assert capsys.readouterr().err.splitlines() == [
        "web/ui/api/fields.js is out of date: run `web/dev.sh codegen`"
    ]


@pytest.mark.parametrize("argv", [["contract"], ["contract", "wrte"]])
def test_no_command_or_an_unknown_one_prints_the_usage(generated, capsys, argv):
    assert contract.main(argv) == 2
    assert "python -m moolakata.contract check" in capsys.readouterr().out
    assert not generated["openapi.json"].exists()
