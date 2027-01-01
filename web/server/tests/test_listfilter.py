"""A list's column filters (S13.8.5.3): every case the grid's own rules are checked on
(web/ui/kit/grid/filter-cases.json), its query run in SQLite to the same answer, and the
documents refused."""

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    event,
    select,
)

from moolakata.errors import Problem
from moolakata.store.sortings import textfold
from moolakata.ui.listfilter import Field, period_range, predicate, text_holds, where

# The kit's cases, found from wherever these tests run (a mutation run copies them elsewhere).
SHARED = next(
    p / "ui/kit/grid/filter-cases.json"
    for p in Path(__file__).resolve().parents
    if (p / "ui/kit/grid/filter-cases.json").is_file()
)
CASES = json.loads(SHARED.read_text(encoding="utf-8"))

meta = MetaData()
rows = Table(
    "rows",
    meta,
    Column("id", Integer, primary_key=True),
    Column("t", String),
    Column("n", Numeric(asdecimal=True)),
    Column("d", Date),
    Column("c", String),
    Column("b", Boolean),
)
many = Table("many", meta, Column("rowId", Integer), Column("v", String))


@pytest.fixture(scope="module")
def db():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _functions(conn, _):
        conn.create_function("textfold", 1, textfold, deterministic=True)

    meta.create_all(engine)
    with engine.connect() as conn:
        yield conn


def _held_elsewhere(kind: str) -> Field:
    """A field of several values a row, kept in a table of their own (tags; a category with
    those above it)."""
    return Field(
        kind,
        holds=lambda vs: rows.c.id.in_(select(many.c.rowId).where(many.c.v.in_(vs))),
        none=lambda: rows.c.id.not_in(select(many.c.rowId)),
    )


def _field(kind: str, value) -> tuple[Field, dict]:
    """The field a case's kind reads, and its row."""
    if kind == "tags" or isinstance(value, list):
        return _held_elsewhere(kind), {}
    column = {"text": "t", "number": "n", "amount": "n", "date": "d", "choice": "c", "bool": "b"}
    name = column[kind]
    if kind == "date" and value is not None:
        value = dt.date.fromisoformat(value)
    return Field(kind, column=rows.c[name]), {name: value}


def _kept(db, fields: dict, row: dict, listed: list, query, today: str) -> bool:
    db.execute(rows.delete())
    db.execute(many.delete())
    db.execute(rows.insert().values(id=1, **row))
    for v in listed:
        db.execute(many.insert().values(rowId=1, v=v))
    cond = where(json.dumps(query), fields, dt.date.fromisoformat(today))
    q = select(rows.c.id) if cond is None else select(rows.c.id).where(cond)
    return db.execute(q).first() is not None


@pytest.mark.parametrize("case", CASES, ids=[f"{c['kind']}: {c['why']}" for c in CASES])
def test_a_case_keeps_its_row_as_the_grid_does(db, case):
    field, row = _field(case["kind"], case["value"])
    value = case["value"]
    listed = value if isinstance(value, list) else []
    got = _kept(db, {"v": field}, row, listed, case["query"], case["today"])
    assert got == case["expect"], case["why"]


def _text(db, query, value="Whole Foods Market") -> bool:
    return _kept(db, {"v": Field("text", column=rows.c.t)}, {"t": value}, [], query, "2026-10-11")


def test_a_value_alone_is_eq_and_several_fields_all_hold(db):
    both = {"t": Field("text", column=rows.c.t), "n": Field("amount", column=rows.c.n)}
    row = {"t": "Shell", "n": -58.4}
    assert _kept(db, both, row, [], {"t": "shell", "n": {"$lt": 0}}, "2026-10-11")
    assert not _kept(db, both, row, [], {"t": "shell", "n": {"$gt": 0}}, "2026-10-11")


def test_logic_and_negation(db):
    assert _text(db, {"$or": [{"v": {"$contains": "x"}}, {"v": {"$startsWith": "whole"}}]})
    assert not _text(db, {"$nor": [{"v": {"$contains": "x"}}, {"v": {"$contains": "foods"}}]})
    assert _text(db, {"$and": [{"v": {"$contains": "foods"}}, {"v": {"$endsWith": "market"}}]})
    assert _text(db, {"v": {"$ne": "shell"}})
    assert _text(db, {"v": {"$nin": ["shell", "bp"]}})
    assert _text(db, {"v": {"$in": ["shell", "whole foods market"]}})
    # No value: kept by $eq null and by those that negate, by nothing else.
    assert _text(db, {"v": {"$eq": None}}, value="")
    assert _text(db, {"v": {"$not": {"$contains": "x"}}}, value=None)
    assert not _text(db, {"v": {"$contains": "x"}}, value=None)
    assert _text(db, {"v": {"$ne": None}})
    assert not _text(db, {"v": {"$ne": None}}, value=None)


def test_exact_case_compares_letters_as_written(db):
    assert _text(db, {"v": {"$in": ["Whole Foods Market"], "$exactCase": True}})
    assert not _text(db, {"v": {"$in": ["whole foods market"], "$exactCase": True}})
    assert _text(db, {"v": {"$endsWith": "Market", "$exactCase": False}})


def test_an_ends_with_longer_than_the_text_is_not_there(db):
    assert not _text(db, {"v": {"$endsWith": "a whole foods market"}})


def test_a_choice_may_be_none_or_one_of_several(db):
    f = {"v": Field("choice", column=rows.c.c)}
    assert _kept(db, f, {"c": None}, [], {"v": {"$in": ["a", None]}}, "2026-10-11")
    assert _kept(db, f, {"c": "a"}, [], {"v": {"$in": ["a", None]}}, "2026-10-11")
    assert not _kept(db, f, {"c": "b"}, [], {"v": {"$in": ["a", None]}}, "2026-10-11")


def test_tags_none_held_and_not_all(db):
    f = {"v": _held_elsewhere("tags")}
    assert _kept(db, f, {}, [], {"v": {"$eq": None}}, "2026-10-11")
    assert not _kept(db, f, {}, ["work"], {"v": {"$eq": None}}, "2026-10-11")
    assert _kept(db, f, {}, ["work"], {"v": {"$not": {"$all": ["work", "tax"]}}}, "2026-10-11")
    assert _kept(db, f, {}, ["work"], {"v": "work"}, "2026-10-11")


def test_a_date_compared_and_a_period_on_the_day_given(db):
    f = {"v": Field("date", column=rows.c.d)}
    row = {"d": dt.date(2026, 2, 28)}
    assert _kept(db, f, row, [], {"v": {"$lt": "2026-03-01"}}, "2026-03-31")
    assert _kept(db, f, row, [], {"v": {"$period": "lastMonth"}}, "2026-03-31")
    assert not _kept(db, f, row, [], {"v": {"$period": "lastMonth"}}, "2026-04-01")


def test_periods_as_the_grid_reckons_them():
    assert period_range("lastMonth", dt.date(2026, 3, 31)) == (
        dt.date(2026, 2, 1),
        dt.date(2026, 2, 28),
    )
    assert period_range("lastMonth", dt.date(2026, 1, 15)) == (
        dt.date(2025, 12, 1),
        dt.date(2025, 12, 31),
    )
    assert period_range("last7Days", dt.date(2026, 3, 3)) == (
        dt.date(2026, 2, 25),
        dt.date(2026, 3, 3),
    )


def test_nothing_sent_is_no_filter():
    assert where(None, {}, dt.date(2026, 1, 1)) is None
    assert where("  ", {}, dt.date(2026, 1, 1)) is None


FIELDS = {
    "payee": Field("text", column=rows.c.t),
    "amount": Field("amount", column=rows.c.n),
    "date": Field("date", column=rows.c.d),
    "tags": _held_elsewhere("tags"),
    "cleared": Field("bool", column=rows.c.b),
}

REFUSED = [
    ("not JSON", "{payee"),
    ("not a document", "[]"),
    ("a field not declared", {"memo": "x"}),
    ("an operator not taken", {"payee": {"$regex": "x"}}),
    ("$where", {"$where": "1"}),
    ("$expr", {"$expr": {}}),
    ("not of its kind", {"payee": {"$gt": "x"}}),
    ("$all of a single value", {"payee": {"$all": ["x"]}}),
    ("$period of a number", {"amount": {"$period": "today"}}),
    ("no such period", {"date": {"$period": "nextWeek"}}),
    ("a day that is not", {"date": {"$eq": "2026-02-30"}}),
    ("a number as text", {"amount": {"$gte": "10"}}),
    ("true as a number", {"amount": {"$gte": True}}),
    ("text that is empty", {"payee": {"$contains": ""}}),
    ("text as a number", {"payee": {"$contains": 5}}),
    ("a yes or no as text", {"cleared": {"$eq": "yes"}}),
    ("null where a value is needed", {"amount": {"$gte": None}}),
    ("$in of no list", {"payee": {"$in": "x"}}),
    ("$in of nothing", {"payee": {"$in": []}}),
    ("$or of no list", {"$or": {"payee": "x"}}),
    ("$and of nothing", {"$and": []}),
    ("no operator", {"payee": {}}),
    ("$not of a value", {"payee": {"$not": "x"}}),
    ("$exactCase alone", {"payee": {"$exactCase": True}}),
    ("$exactCase not true or false", {"payee": {"$contains": "x", "$exactCase": 1}}),
    ("$exactCase of a number", {"amount": {"$eq": 1, "$exactCase": True}}),
    ("nested past four", {"$and": [{"$and": [{"$and": [{"$and": [{"payee": "x"}]}]}]}]}),
    ("$not nested past four", {"payee": {"$not": {"$not": {"$not": {"$not": {"$eq": "x"}}}}}}),
    ("too long", {"$or": [{"payee": "x" * 100}] * 100}),
]


@pytest.mark.parametrize(("why", "doc"), REFUSED, ids=[w for w, _ in REFUSED])
def test_a_document_it_doesnt_take_is_refused(why, doc):
    text = doc if isinstance(doc, str) else json.dumps(doc)
    with pytest.raises(Problem) as e:
        where(text, FIELDS, dt.date(2026, 10, 11))
    assert e.value.status == 400, why
    assert e.value.errors[0].code == "filter-invalid", why
    assert e.value.errors[0].field == "filter", why


def test_four_deep_is_taken():
    doc = {"$and": [{"$and": [{"$and": [{"payee": "x"}]}]}]}
    assert where(json.dumps(doc), FIELDS, dt.date(2026, 10, 11)) is not None


TEXT_CASES = [
    c for c in CASES if c["kind"] == "text" and c["filter"].get("a") and not c["filter"].get("neg")
]


@pytest.mark.parametrize("case", TEXT_CASES, ids=[c["why"] for c in TEXT_CASES])
def test_text_worked_out_in_python_holds_as_sql_does(case):
    """S13.8.5.3: text a list works out as it reads (Activity's Action) by the same rules."""
    ((op, q),) = [(k, v) for k, v in case["query"]["v"].items() if k != "$exactCase"]
    exact = case["query"]["v"].get("$exactCase", False)
    assert text_holds(op, q, exact, case["value"]) == case["expect"], case["why"]
    assert text_holds(op, q, exact, None) is False


def _as_held(kind: str, value):
    """A case's value as a row worked out in Python holds it."""
    if value is None or isinstance(value, (list, bool)):
        return value
    if kind == "date":
        return dt.date.fromisoformat(value)
    if kind in ("number", "amount"):
        return Decimal(str(value))
    return value


@pytest.mark.parametrize("case", CASES, ids=[f"{c['kind']}: {c['why']}" for c in CASES])
def test_a_case_holds_in_python_as_in_sql(case):
    """S13.8.5.3: rows worked out in Python (documents) are filtered by the same rules."""
    field = Field(case["kind"], get=lambda r: r)
    test = predicate(json.dumps(case["query"]), {"v": field}, dt.date.fromisoformat(case["today"]))
    assert test(_as_held(case["kind"], case["value"])) == case["expect"], case["why"]


def test_a_moment_in_python_is_its_day_in_the_time_zone():
    chicago = ZoneInfo("America/Chicago")
    f = {"at": Field("date", get=lambda r: r, zone=chicago)}
    late = dt.datetime(2026, 10, 11, 3, 0, tzinfo=dt.UTC)
    on = predicate('{"at": "2026-10-10"}', f, dt.date(2026, 10, 12))
    assert on(late) and not on(dt.datetime(2026, 10, 12, 3, 0, tzinfo=dt.UTC))
    assert predicate(None, f, dt.date(2026, 10, 12)) is None


@pytest.mark.parametrize(
    ("why", "text"), [("keys-too-long", '{"v": "' + "x" * 8000 + '"}'), ("json", "{not json")]
)
def test_rows_worked_out_in_python_refuse_a_filter_as_sql_does(why, text):
    """S13.8.5.3.4: the Python reader's filter refused alike: too long, or not JSON."""
    with pytest.raises(Problem) as e:
        predicate(text, {"v": Field("text", get=lambda r: r)}, dt.date(2026, 10, 11))
    assert (e.value.status, e.value.errors[0].code) == (400, "filter-invalid")
    assert e.value.errors[0].values["why"] == why
