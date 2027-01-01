"""The save (requirements S13.8.11): a draft's ops applied in one transaction or not at all.
No kind of record is registered for the save yet, so these tests register two of their own on
the giving tables: an organization, and a donation that refers to one."""

import dataclasses
import datetime as dt
import enum
import json
import os
import uuid
from decimal import Decimal
from typing import Annotated, Literal

import pytest
from pydantic import Field, ValidationError, create_model

from moolakata import clock, errors, ids, words
from moolakata import words as table
from moolakata.errors import Problem, refuse
from moolakata.ids import SYSTEM
from moolakata.store.entities.giving import Donation, Organization
from moolakata.ui import save
from moolakata.ui.conventions import IdOf, Model, Money

AFTER: list[str] = []
# Real questions the test kinds ask (S13.8.11.5).
ASK = "question.plan-gifts-deleted"
MORE = "question.reconciled-changed"


class OrgIn(Model):
    name: str
    notes: str | None = None
    causes: list[str] = []  # noqa: RUF012


class DonIn(Model):
    date: dt.date
    kind: Literal["cash", "goods"]
    amount: Money
    organizationId: IdOf("Orgzn") | None = None  # type: ignore[valid-type]


def _mine(ctx, entity, record_id):
    r = ctx.s.get(entity, record_id)
    if r is None or r.deleted or r.ownerId != ctx.caller.id:
        raise Problem(404, "resource-not-found", {}, said="Not found.")
    return r


def _org_values(ctx, body: OrgIn) -> dict:
    if not body.name.strip():
        raise refuse("name", "name-required")
    if body.name == "Ask":
        ctx.ask(ASK, n=1)
    if body.name == "Ask twice":
        ctx.verify("test-ask-twice", lambda: ctx.ask(ASK, n=2))
        ctx.ask(ASK, n=1)
    if body.name == "Ask then more":
        # A question its first answer brings: a second round asks only this one.
        ctx.ask(ASK, n=1)
        ctx.ask(MORE, account="Checking", statement=dt.date(2026, 10, 31))
    if body.name == "Verify":
        ctx.verify("test-verify", lambda: AFTER.append("verify"))
    if body.name == "Verify and ask":
        ctx.verify("test-verify-ask", lambda: ctx.ask(ASK, n=1))
    return {"name": body.name, "notes": body.notes, "causes": json.dumps(body.causes)}


def _org_create(ctx, record_id, body):
    ctx.s.add(Organization(id=record_id, ownerId=ctx.caller.id, **_org_values(ctx, body)))
    ctx.after("orgs", lambda: AFTER.append("orgs"))


def _org_update(ctx, r, body):
    for k, v in _org_values(ctx, body).items():
        setattr(r, k, v)
    ctx.after("orgs", lambda: AFTER.append("orgs"))


def _org_read(ctx, record_id):
    r = ctx.s.get(Organization, record_id)
    return {
        "id": r.id,
        "version": r.version,
        "name": r.name,
        "notes": r.notes,
        "causes": json.loads(r.causes),
    }


def _don_create(ctx, record_id, body):
    ctx.s.add(Donation(id=record_id, ownerId=ctx.caller.id, **body.model_dump()))


def _don_update(ctx, r, body):
    for k, v in body.model_dump().items():
        setattr(r, k, v)


def _don_read(ctx, record_id):
    r = ctx.s.get(Donation, record_id)
    return {
        "id": r.id,
        "version": r.version,
        "amount": r.amount,
        "organizationId": r.organizationId,
    }


ORG = save.Kind(
    prefix="Orgzn",
    entity=Organization,
    fields=OrgIn,
    create=_org_create,
    editable=lambda ctx, i: _mine(ctx, Organization, i),
    current=lambda ctx, r: {"name": r.name, "notes": r.notes, "causes": json.loads(r.causes)},
    update=_org_update,
    delete=lambda ctx, r: r.mark_deleted(ctx.caller.id),
    read=_org_read,
)
DON = save.Kind(
    prefix="Dnatn",
    entity=Donation,
    fields=DonIn,
    create=_don_create,
    editable=lambda ctx, i: _mine(ctx, Donation, i),
    current=lambda ctx, r: {
        "date": r.date.isoformat(),
        "kind": r.kind,
        "amount": r.amount,
        "organizationId": r.organizationId,
    },
    update=_don_update,
    delete=lambda ctx, r: r.mark_deleted(ctx.caller.id),
    read=_don_read,
)


@pytest.fixture(autouse=True)
def kinds(monkeypatch):
    # The routes' kinds register as their modules load: every one first, so none registers
    # into the stand-ins below and is lost to the tests after.
    import importlib
    import pkgutil

    from moolakata import ui

    for m in pkgutil.iter_modules(ui.__path__):
        importlib.import_module(f"moolakata.ui.{m.name}")
    monkeypatch.setattr(save, "KINDS", {"Orgzn": ORG, "Dnatn": DON})
    AFTER.clear()


def made_at(prefix: str, when: dt.datetime) -> str:
    """An id as the browser makes one: a UUIDv7 from its clock (schema.md §2)."""
    ms = int(when.timestamp() * 1000)
    rand = int.from_bytes(os.urandom(10)) & ((1 << 74) - 1)
    value = (
        (ms << 80) | (0x7 << 76) | ((rand >> 62) << 64) | (0b10 << 62) | (rand & ((1 << 62) - 1))
    )
    return f"{prefix}_{ids.encode(uuid.UUID(int=value))}"


def new(prefix: str) -> str:
    return made_at(prefix, clock.now())


def create(entity, record_id, **fields):
    return {"op": "create", "entity": entity, "id": record_id, "fields": fields}


def post(c, ops, confirm=(), **kw):
    return c.post("/ui/api/save", json={"ops": ops, "confirmation": list(confirm)}, **kw)


def count(server, entity) -> int:
    from sqlalchemy import func, select

    with server.db.read(unscoped="test") as s:
        return s.scalar(select(func.count()).select_from(entity).where(entity.deleted.is_(False)))


CASH = {"date": "2026-10-01", "kind": "cash", "amount": "25.00"}


def test_a_donation_and_its_new_organization_save_together(admin_client, server):
    org, don = new("Orgzn"), new("Dnatn")
    # The donation comes first: its reference is checked at the commit, not as it is made.
    r = post(
        admin_client,
        [
            create(
                "Dnatn", don, date="2026-10-01", kind="cash", amount="25.00", organizationId=org
            ),
            create("Orgzn", org, name="Food bank", causes=["hunger"]),
        ],
    )
    assert r.status_code == 200, r.text
    saved = {x["id"]: x for x in r.json()["saved"]}
    assert saved[org]["record"]["name"] == "Food bank" and saved[org]["version"] == 1
    assert saved[don]["record"]["organizationId"] == org
    assert str(saved[don]["record"]["amount"]) == "25.00"
    assert AFTER == ["orgs"]


def test_an_update_sends_only_what_changed(admin_client):
    org = new("Orgzn")
    assert post(
        admin_client, [create("Orgzn", org, name="Library", notes="x", causes=["a"])]
    ).is_success
    r = post(
        admin_client,
        [
            {
                "op": "update",
                "entity": "Orgzn",
                "id": org,
                "version": 1,
                "fields": {"notes": "read more", "causes": {"add": ["b"], "remove": ["a"]}},
            }
        ],
    )
    assert r.status_code == 200, r.text
    rec = r.json()["saved"][0]
    assert rec["version"] == 2
    assert rec["record"] == {
        "id": org,
        "version": 2,
        "name": "Library",
        "notes": "read more",
        "causes": ["b"],
    }


def test_one_refusal_saves_nothing_and_every_refusal_is_named(admin_client, server):
    good, bad1, bad2 = new("Orgzn"), new("Orgzn"), new("Dnatn")
    r = post(
        admin_client,
        [
            create("Orgzn", good, name="Fine"),
            create("Orgzn", bad1, name="  "),
            create("Dnatn", bad2, date="2026-10-01", kind="crypto", amount="1.00"),
        ],
    )
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "save-refused"
    got = {(e["id"], e["field"], e["code"]) for e in body["errors"]}
    assert (bad1, "name", "name-required") in got
    assert any(e[0] == bad2 and e[1] == "kind" for e in got)
    assert all(e[0] != good for e in got)
    assert count(server, Organization) == 0


def test_a_stale_version_refuses_the_whole_save(admin_client, server):
    org, other = new("Orgzn"), new("Orgzn")
    assert post(admin_client, [create("Orgzn", org, name="One")]).is_success
    up = {"op": "update", "entity": "Orgzn", "id": org, "fields": {"notes": "n"}}
    assert post(admin_client, [{**up, "version": 1}]).is_success
    r = post(admin_client, [create("Orgzn", other, name="Two"), {**up, "version": 1}])
    assert r.status_code == 412, r.text
    (current,) = r.json()["current"]
    assert current["id"] == org and current["version"] == 2
    assert count(server, Organization) == 1


def test_after_a_stale_or_refused_op_nothing_is_checked_across_records(admin_client, monkeypatch):
    """The checks that span records and the filed year's question run once every op has gone
    in cleanly; after a stale version or a refusal they would only add noise (S13.8.11.5)."""
    from moolakata.taxes import closed

    monkeypatch.setattr(closed, "check", lambda s: AFTER.append("closed"))
    org = new("Orgzn")
    assert post(admin_client, [create("Orgzn", org, name="One")]).is_success
    up = {"op": "update", "entity": "Orgzn", "id": org, "fields": {"notes": "n"}}
    assert post(admin_client, [{**up, "version": 1}]).is_success
    AFTER.clear()
    stale = [create("Orgzn", new("Orgzn"), name="Verify"), {**up, "version": 1}]
    assert post(admin_client, stale).status_code == 412
    refused = [create("Orgzn", new(x), name=n) for x, n in (("Orgzn", "Verify"), ("Orgzn", " "))]
    assert post(admin_client, refused).status_code == 422
    assert [x for x in AFTER if x != "orgs"] == []
    assert post(admin_client, [create("Orgzn", new("Orgzn"), name="Verify")]).is_success
    assert [x for x in AFTER if x != "orgs"] == ["verify", "closed"]


def _answer(record_id: str, code: str = "", answer: str = "answer.delete-them") -> dict:
    return {"recordId": record_id, "code": code or ASK, "answer": answer}


def test_questions_are_asked_together_and_confirmed_by_name(admin_client):
    """S13.8.11.5: each question by its record and code, its values and words in pieces, and
    the answers it offers by code; the server keeps nothing between rounds."""
    a, b = new("Orgzn"), new("Orgzn")
    ops = [create("Orgzn", a, name="Ask"), create("Orgzn", b, name="Ask")]
    r = post(admin_client, ops)
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "confirmation-needed"
    assert {(x["code"], x["recordId"]) for x in r.json()["confirm"]} == {(ASK, a), (ASK, b)}
    first = r.json()["confirm"][0]
    assert first["values"] == {"n": 1}
    assert first["answers"] == [{"code": "answer.delete-them", "text": "Delete Them"}]
    assert (
        first["text"]
        == words.text(ASK, {"n": 1})
        == "".join(x if isinstance(x, str) else x["text"] for x in first["parts"])
    )
    # Confirming one leaves the other asked again.
    r = post(admin_client, ops, confirm=[_answer(a)])
    assert r.status_code == 409
    assert [x["recordId"] for x in r.json()["confirm"]] == [b]
    r = post(admin_client, ops, confirm=[_answer(x) for x in (a, b)])
    assert r.status_code == 200, r.text


def test_an_answer_the_question_does_not_offer_leaves_it_asked(admin_client):
    a = new("Orgzn")
    ops = [create("Orgzn", a, name="Ask")]
    for wrong in (
        _answer(a, answer="answer.change-it"),
        _answer(a, code=MORE),
        _answer(new("Orgzn")),
    ):
        r = post(admin_client, ops, confirm=[wrong])
        assert r.status_code == 409, r.text
        assert [(x["recordId"], x["code"]) for x in r.json()["confirm"]] == [(a, ASK)]


def test_a_record_is_asked_each_question_once_in_a_save(admin_client):
    """One question per code per record per save, however many times its ops raise it."""
    a = new("Orgzn")
    r = post(admin_client, [create("Orgzn", a, name="Ask twice")])
    assert r.status_code == 409, r.text
    assert [(x["recordId"], x["code"]) for x in r.json()["confirm"]] == [(a, ASK)]


def test_a_second_round_asks_only_the_question_the_first_answer_brought(admin_client):
    a = new("Orgzn")
    ops = [create("Orgzn", a, name="Ask then more")]
    r = post(admin_client, ops)
    assert [x["code"] for x in r.json()["confirm"]] == [ASK]
    r = post(admin_client, ops, confirm=[_answer(a)])
    assert r.status_code == 409, r.text
    (more,) = r.json()["confirm"]
    assert (more["code"], more["values"]) == (
        MORE,
        {"account": "Checking", "statement": "2026-10-31"},
    )
    r = post(admin_client, ops, confirm=[_answer(a), _answer(a, MORE, "answer.change-it")])
    assert r.status_code == 200, r.text


def test_a_check_across_records_asks_for_the_record_that_asked_for_it(admin_client):
    """S13.8.11.5: a question a check that spans records raises is named by the record whose op
    asked for the check, not by whichever op went in last, and is confirmed by that name."""
    asker, last = new("Orgzn"), new("Orgzn")
    ops = [create("Orgzn", asker, name="Verify and ask"), create("Orgzn", last, name="Plain")]
    r = post(admin_client, ops)
    assert r.status_code == 409, r.text
    assert [(x["code"], x["recordId"]) for x in r.json()["confirm"]] == [(ASK, asker)]
    r = post(admin_client, ops, confirm=[_answer(asker)])
    assert r.status_code == 200, r.text


def test_ids_made_in_the_browser_are_checked(admin_client):
    """S13.8.11.2: each refusal of a browser-made id at the id, with the words it shows."""

    def code_of(r):
        return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]

    invalid = [("id", "id-invalid", table.text("id-invalid", {"kind": "Orgzn"}))]
    r = post(admin_client, [create("Orgzn", new("Dnatn"), name="Wrong table")])
    assert code_of(r) == invalid
    r = post(admin_client, [create("Orgzn", "Orgzn_not-an-id", name="Bad form")])
    assert code_of(r) == invalid
    off = made_at("Orgzn", clock.now() - dt.timedelta(days=2))
    r = post(admin_client, [create("Orgzn", off, name="Old clock")])
    assert code_of(r) == [("id", "computer-clock-off", table.text("computer-clock-off"))]
    org = new("Orgzn")
    assert post(admin_client, [create("Orgzn", org, name="First")]).is_success
    r = post(admin_client, [create("Orgzn", org, name="Again")])
    assert r.status_code == 409
    assert code_of(r) == [("id", "id-taken", table.text("id-taken"))]


def _model_words(model, values) -> dict[str, str]:
    """Each refusal's words as the request model itself words them, by its field's path."""
    with pytest.raises(ValidationError) as e:
        model.model_validate(values)
    return {".".join(str(x) for x in err["loc"]): err["msg"] for err in e.value.errors()}


def test_a_field_not_accepted_is_refused_at_its_path_with_words(admin_client):
    """R3.7: a value the request model refuses is refused at its field, a list's item at the
    item (`causes.1`), coded by the refusal's kind, with words to show there."""
    org = new("Orgzn")
    r = post(admin_client, [create("Orgzn", org, name=5, causes=["a", 7])])
    assert r.status_code == 422, r.text
    errors = r.json()["errors"]
    assert [(e["id"], e["field"], e["code"]) for e in errors] == [
        (org, "name", "input.value-not-text"),
        (org, "causes.1", "input.value-not-text"),
    ]
    assert all(isinstance(e["message"], str) and e["message"] for e in errors)


def test_a_field_not_accepted_is_refused_in_moolakatas_words_never_the_models(admin_client):
    """R3.7 (GH #840 item 2): a field the request model refuses is said in MoolaKata's words,
    the same for every refusal of its kind, never in the words of the library that checks it."""
    org = new("Orgzn")
    values = {"name": 5, "causes": ["a", 7]}
    words = _model_words(OrgIn, values)
    r = post(admin_client, [create("Orgzn", org, **values)])
    assert r.status_code == 422, r.text
    said = {e["field"]: e["message"] for e in r.json()["errors"]}
    assert set(said) == {"name", "causes.1"}
    assert all(said[f] != words[f] for f in said), said


class _Pick(enum.Enum):
    one = "one"


# A field of each kind of refusal the save words, the value it refuses, and that kind.
KINDS_REFUSED = [
    (str, ..., "missing"),
    (str, 5, "string_type"),
    (Annotated[str, Field(min_length=2)], "a", "string_too_short"),
    (Annotated[str, Field(max_length=2)], "abc", "string_too_long"),
    (Annotated[str, Field(pattern="^a$")], "b", "string_pattern_mismatch"),
    (int, [1], "int_type"),
    (int, "x", "int_parsing"),
    (int, 1.5, "int_from_float"),
    (bool, [1], "bool_type"),
    (bool, "maybe", "bool_parsing"),
    (Literal["a"], "b", "literal_error"),
    (_Pick, "two", "enum"),
    (dt.date, [1], "date_type"),
    (dt.date, "2026-02-30", "date_from_datetime_parsing"),
    (dt.date, "2026-01-01T10:00:00", "date_from_datetime_inexact"),
    (dt.datetime, [1], "datetime_type"),
    (dt.datetime, 1e20, "datetime_parsing"),
    (dt.datetime, "2026-02-30", "datetime_from_date_parsing"),
    (Decimal, [1], "decimal_type"),
    (Decimal, "x", "decimal_parsing"),
    (Annotated[int, Field(gt=1000)], 1, "greater_than"),
    (Annotated[int, Field(ge=1)], 0, "greater_than_equal"),
    (Annotated[Decimal, Field(lt=Decimal("2.50"))], 3, "less_than"),
    (Annotated[float, Field(le=0.5)], 2, "less_than_equal"),
    (list[str], "x", "list_type"),
    (Annotated[list[str], Field(min_length=1)], [], "too_short"),
    (Annotated[list[str], Field(max_length=1)], ["a", "b"], "too_long"),
]


# The bound a kind names, the model's own (R3.11), as a value: an int, a decimal and a float
# without trailing zeros.
BOUND_NAMED = {
    "string_too_short": {"min_length": 2},
    "string_too_long": {"max_length": 2},
    "greater_than": {"gt": 1000},
    "greater_than_equal": {"ge": 1},
    "less_than": {"lt": Decimal("2.5")},
    "less_than_equal": {"le": 0.5},
    "too_short": {"min_length": 1},
    "too_long": {"max_length": 1},
}


@pytest.mark.parametrize(("kind", "value", "refusal"), KINDS_REFUSED)
def test_each_kind_of_refusal_has_its_own_words_at_its_field(kind, value, refusal):
    """R3.7 (GH #840 item 2): each kind of refusal is coded by its kind, at the field, named by
    its record; a bound, named as a value (R3.11)."""
    model = create_model("Field", __base__=Model, value=(kind, ...))
    values = {} if value is ... else {"value": value}
    with pytest.raises(Problem) as e:
        save._fields(dataclasses.replace(ORG, fields=model), values, "Orgzn_rec")
    code = errors.REFUSED[refusal]
    assert (e.value.status, e.value.code) == (422, code)
    assert [(x.field, x.code, x.values, x.id) for x in e.value.errors] == [
        ("value", code, BOUND_NAMED.get(refusal, {}), "Orgzn_rec")
    ]


def test_every_kind_of_refusal_with_words_is_tried():
    """Each kind the save words is one a test here tries (a field not in the record, below),
    so none goes unchecked."""
    tried = [k for _, _, k in KINDS_REFUSED] + ["extra_forbidden"]
    named = {k for k in errors.REFUSED if words.MESSAGES.names(errors.refused_code(k))}
    assert named == set(BOUND_NAMED)
    # JSON that does not parse is refused before any field is read (test_errors_problem_document).
    assert sorted(set(errors.REFUSED) - {"json_invalid"}) == sorted(tried)


def test_a_field_not_in_the_record_and_any_other_kind_of_refusal_say_their_words():
    """R3.7: a field the record doesn't have is refused at it; a refusal of a kind the save
    keeps no words for says "Not accepted.", and one about the record as a whole is at no
    field."""
    model = create_model("Field", __base__=Model, value=(dict, ...))
    kind = dataclasses.replace(ORG, fields=model)
    with pytest.raises(Problem) as e:
        save._fields(kind, {"value": "x", "other": 1}, "Orgzn_rec")
    assert [(x.field, x.code, x.values) for x in e.value.errors] == [
        ("value", "input.value-invalid", {}),
        ("other", "input.field-unknown", {}),
    ]
    with pytest.raises(Problem) as e:
        save._fields(kind, "x", "Orgzn_rec")  # type: ignore[arg-type]
    assert [(x.field, x.code, x.message) for x in e.value.errors] == [
        (None, "input.value-invalid", table.text("input.value-invalid"))
    ]


def test_a_models_refusals_are_each_named_by_their_record():
    """S13.8.11.4: every refusal of a save is named by the record it is about."""
    with pytest.raises(Problem) as e:
        save._fields(ORG, {"name": None}, "Orgzn_rec")
    assert [(x.field, x.code, x.id) for x in e.value.errors] == [
        ("name", "input.value-not-text", "Orgzn_rec")
    ]


def test_a_reference_is_checked_for_its_table_and_at_the_commit(admin_client, server):
    don = new("Dnatn")
    fields = {"date": "2026-10-01", "kind": "cash", "amount": "5.00"}
    r = post(admin_client, [create("Dnatn", don, **fields, organizationId=new("Dnatn"))])
    assert r.status_code == 422
    assert r.json()["errors"][0]["field"] == "organizationId"
    r = post(admin_client, [create("Dnatn", don, **fields, organizationId=new("Orgzn"))])
    assert r.status_code == 422 and r.json()["code"] == "reference-missing"
    assert count(server, Donation) == 0


def test_a_repeat_with_the_same_key_gets_the_first_answer(admin_client, server):
    org = new("Orgzn")
    ops = [create("Orgzn", org, name="Once")]
    first = post(admin_client, ops, headers={"Idempotency-Key": "k1"})
    again = post(admin_client, ops, headers={"Idempotency-Key": "k1"})
    assert first.status_code == again.status_code == 200
    assert first.json() == again.json()
    assert count(server, Organization) == 1


def test_a_delete_answers_what_went(admin_client, server, monkeypatch):
    """S13.8.11.7, S13.8.1.1: a delete answers what went: its id, when it went and the version
    it went at, and no record."""
    at = clock.now()
    monkeypatch.setattr(clock, "_fixed", at)
    org = new("Orgzn")
    assert post(admin_client, [create("Orgzn", org, name="Gone soon")]).is_success
    r = post(admin_client, [{"op": "delete", "entity": "Orgzn", "id": org, "version": 1}])
    assert r.status_code == 200, r.text
    (went,) = r.json()["saved"]
    gone = went.pop("deleted")
    assert went == {"entity": "Orgzn", "id": org, "version": None, "record": None}
    assert (gone["id"], gone["version"]) == (org, 2)
    assert dt.datetime.fromisoformat(gone["deletedAt"]) == at
    assert count(server, Organization) == 0


def test_another_users_record_isnt_found(admin_client, server):
    from conftest import make_user, sign_in

    org = new("Orgzn")
    assert post(admin_client, [create("Orgzn", org, name="Mine")]).is_success
    make_user(server, "john")
    john = sign_in(server, "john")
    r = post(
        john,
        [
            {
                "op": "update",
                "entity": "Orgzn",
                "id": org,
                "version": 1,
                "fields": {"name": "John's"},
            }
        ],
    )
    assert r.status_code == 404
    assert r.json()["errors"][0]["id"] == org


def test_one_change_per_record_and_known_kinds_only(admin_client):
    """S13.8.11.4: a second change to one record, or a kind no dialog saves, is refused at its
    field, named by its record, as a refusal (422)."""

    def refusals(r):
        return [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]]

    org = new("Orgzn")
    r = post(admin_client, [create("Orgzn", org, name="A"), create("Orgzn", org, name="B")])
    assert r.status_code == 422, r.text
    assert refusals(r) == [("id", "id-repeated", table.text("id-repeated"), org)]
    r = post(admin_client, [create("Xyz", "Xyz_x", name="?")])
    assert r.status_code == 422, r.text
    assert refusals(r) == [("entity", "entity-unknown", table.text("entity-unknown"), "Xyz_x")]


def test_a_refusal_before_the_ops_checks_leaves_the_ops_after_it_checked(admin_client):
    """S13.8.11.4: every op is checked and every refusal gathered: a kind no dialog saves and a
    second change to one record are refused each on its own, and the ops after them are still
    checked."""
    org, blank = new("Orgzn"), new("Orgzn")
    ops = [
        create("Xyz", "Xyz_x", name="?"),
        create("Orgzn", org, name="A"),
        create("Orgzn", org, name="B"),
        create("Orgzn", blank, name=" "),
    ]
    r = post(admin_client, ops)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["id"]) for e in r.json()["errors"]] == [
        ("entity", "entity-unknown", "Xyz_x"),
        ("id", "id-repeated", org),
        ("name", "name-required", blank),
    ]


def test_a_kind_registers_only_under_a_prefix_of_five():
    """schema.md §2: a kind's prefix is an id's, five letters and digits."""
    import dataclasses

    with pytest.raises(ValueError, match="bad prefix 'org'"):
        save.register(dataclasses.replace(ORG, prefix="org"))
    assert "org" not in save.KINDS


def test_a_record_only_the_server_makes_is_refused(admin_client, monkeypatch):
    """schema.md §7: a table whose rows only MoolaKata makes (a price close) is refused at a
    save, even an admin's."""
    import dataclasses

    from moolakata.store.entities.prices import Price

    kind = dataclasses.replace(ORG, prefix="Price", entity=Price)
    monkeypatch.setitem(save.KINDS, "Price", kind)
    r = post(admin_client, [create("Price", new("Price"), name="A close")])
    assert r.status_code == 403
    assert r.json()["errors"][0]["code"] == "server-only"
    assert r.json()["errors"][0]["message"] == table.text("server-only")


def test_a_record_only_admins_make_is_refused_to_anyone_else(admin_client, server, monkeypatch):
    """schema.md §7.9: a table only admins make (a correction of a tax-table figure, S16.11)
    is refused at a save to anyone else, named by its record, and made by an admin."""
    import dataclasses

    from conftest import make_user, sign_in

    from moolakata.store.entities.projections import TaxFigure

    def made(ctx, record_id, body):
        row = TaxFigure(id=record_id, year=2026, key=body.name, value="1", changedById=SYSTEM)
        ctx.s.add(row)

    def read(ctx, record_id):
        return {"id": record_id, "version": ctx.s.get(TaxFigure, record_id).version}

    kind = dataclasses.replace(ORG, prefix="TaxFg", entity=TaxFigure, create=made, read=read)
    monkeypatch.setitem(save.KINDS, "TaxFg", kind)
    make_user(server, "john")
    john = sign_in(server, "john")
    rec = new("TaxFg")
    r = post(john, [create("TaxFg", rec, name="A figure")])
    assert r.status_code == 403, r.text
    got = [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]]
    assert got == [(None, "admins-only", table.text("admins-only"), rec)]
    r = post(admin_client, [create("TaxFg", new("TaxFg"), name="A figure")])
    assert r.status_code == 200, r.text


def test_a_kind_of_no_table_is_left_to_the_records_own_checks():
    """schema.md §7.9: a document's link names what it is attached to by a kind and an id; a
    kind of none of its tables names no record to ask about, so the create's check lets it by
    for the record's own checks to refuse, rather than failing the save."""
    import dataclasses

    from moolakata.store.entities.documents import DocumentLink

    kind = dataclasses.replace(ORG, entity=DocumentLink)
    # No document is named, so only the kind's rule is asked; neither needs the caller.
    assert save.may_create(None, kind, {"kind": "nonsense", "itemId": new("Txn")}) is None


def test_an_ops_own_refusals_are_named_by_its_record(server):
    """S13.8.11.4: a create's or an update's fields its model refuses are named by that
    record, by the op itself, whoever runs it."""
    from types import SimpleNamespace

    from conftest import make_user

    jane = make_user(server, "jane")
    org, other = new("Orgzn"), new("Orgzn")
    with server.db.tx(user=jane.id) as s:
        ctx = save.Ctx(s, SimpleNamespace(id=jane.id, admin=False), None, frozenset())
        save._apply(ctx, save.Op(op="create", entity="Orgzn", id=org, fields={"name": "M"}), ORG)
        s.flush()
        ops = [
            save.Op(op="create", entity="Orgzn", id=other, fields={"name": 5}),
            save.Op(op="update", entity="Orgzn", id=org, version=1, fields={"name": 5}),
        ]
        for op in ops:
            with pytest.raises(Problem) as e:
                save._apply(ctx, op, ORG)
            assert [(x.field, x.code, x.id) for x in e.value.errors] == [
                ("name", "input.value-not-text", op.id)
            ]


def test_a_change_names_its_record_by_its_id_and_version(admin_client):
    """S13.8.11: an update or a delete names a record of its kind, and the version it was read
    at."""
    org = new("Orgzn")
    assert post(admin_client, [create("Orgzn", org, name="Mine")]).is_success
    upd = {"op": "update", "entity": "Orgzn", "fields": {"name": "B"}}
    r = post(admin_client, [{**upd, "id": new("Dnatn"), "version": 1}])
    assert r.status_code == 422
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"], e["message"]) == (
        "id",
        "id-invalid",
        table.text("id-invalid", {"kind": "Orgzn"}),
    )
    r = post(admin_client, [{**upd, "id": org}])
    assert r.status_code == 428
    got = [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]]
    words = table.text("version-required", {"where": "save"})
    assert got == [(None, "version-required", words, org)]


def test_a_save_holds_at_most_a_thousand_changes(admin_client):
    """S13.8.11.1: a save holds at most 1000 ops: a thousand are taken, one more is not."""
    ops = [create("Orgzn", new("Orgzn"), name=f"O{i}") for i in range(save.MAX_OPS + 1)]
    r = post(admin_client, ops)
    assert r.status_code == 413 and r.json()["code"] == "save-ops-too-many"
    assert r.json()["detail"] == table.text("save-ops-too-many", {"most": 1000})
    # Exactly a thousand go in, each refused only for its own kind; changes of a kind no dialog
    # saves stop at their kind, so the thousand cost no records.
    ops = [
        {"op": "update", "entity": "Xyz", "id": f"Xyz_{i}", "version": 1, "fields": {}}
        for i in range(save.MAX_OPS)
    ]
    r = post(admin_client, ops)
    assert r.status_code == 422, r.text
    assert [e["code"] for e in r.json()["errors"]] == ["entity-unknown"] * save.MAX_OPS


def test_a_filed_years_check_that_fails_otherwise_fails_the_save(admin_client, monkeypatch):
    """S2.8: only the filed year's own question is asked; anything else its check raises
    answers the save as it is."""
    from moolakata.taxes import closed

    def broken(s):
        raise Problem(409, "something-else", {}, said="Not a filed year's question.")

    monkeypatch.setattr(closed, "check", broken)
    r = post(admin_client, [create("Orgzn", new("Orgzn"), name="Mine")])
    assert r.status_code == 409 and r.json()["code"] == "something-else"


def test_the_time_of_an_id():
    when = dt.datetime(2026, 10, 28, 14, 5, tzinfo=dt.UTC)
    assert ids.time_of(made_at("Orgzn", when)) == when


@pytest.mark.parametrize(
    ("table", "words"),
    [("Account", "account"), ("GiftPlan", "gift plan"), ("TaxBookFiler", "tax book filer")],
)
def test_a_refused_record_is_named_in_words(table, words):
    """A refusal names a record's kind as words, never its table's name run together."""
    assert save._in_words(table) == words


def test_an_id_made_a_day_off_the_servers_clock_is_taken_and_one_further_refused(admin_client):
    """S13.8.11.2, schema.md §2: a browser's id may be made up to a day either side of the
    server's clock, a day exactly included; a millisecond further is refused at the id."""
    at = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)
    day, ms = dt.timedelta(days=1), dt.timedelta(milliseconds=1)
    clock.fix(at)
    try:
        for when in (at - day, at + day):
            r = post(admin_client, [create("Orgzn", made_at("Orgzn", when), name=f"At {when}")])
            assert r.status_code == 200, r.text
        r = post(admin_client, [create("Orgzn", made_at("Orgzn", at - day - ms), name="Old")])
    finally:
        clock.fix(None)
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [("id", "computer-clock-off")]
