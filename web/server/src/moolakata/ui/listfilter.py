"""A list's column filters (requirements S13.8.5.3): `?filter=`, a query document in JSON, a
strict subset of MongoDB's, read against the fields the list declares and made one SQL
condition. The grid's own filters (S12.20.17) send it; their rules and these are checked on the
same cases (web/ui/kit/grid/filter-cases.json).

Every condition made here is true or false, never NULL: a row with no value fails every
operator but `$eq: null`, and so is kept by those that negate (`$not`, `$ne`, `$nin`, `$nor`)."""

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import tzinfo
from decimal import Decimal
from typing import Any

from fastapi import Query
from sqlalchemy import and_, false, func, not_, or_, true
from sqlalchemy.sql.elements import ColumnElement

from ..errors import refuse
from ..store.sortings import textfold

KINDS = ("text", "number", "amount", "date", "choice", "tags", "bool")

# A document nested deeper than this is refused: the grid's go three deep (S13.8.5.3).
DEPTH = 4

# The longest `?filter=` taken: a grid's, with a long list of choices checked, is far shorter.
MAX_LENGTH = 8000

COMPARE = ("$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$in", "$nin")
TEXT = ("$contains", "$startsWith", "$endsWith")

# The operators each kind of field takes, `$not` beside them all.
OPERATORS = {
    "text": ("$eq", "$ne", "$in", "$nin", *TEXT),
    "number": COMPARE,
    "amount": COMPARE,
    "date": (*COMPARE, "$period"),
    "choice": ("$eq", "$ne", "$in", "$nin"),
    "tags": ("$eq", "$ne", "$in", "$nin", "$all"),
    "bool": ("$eq", "$ne", "$in", "$nin"),
}

LOGIC = ("$and", "$or", "$nor")

# A list's `?filter=`: its grid's column filters, a query document.
FILTER = Query(
    None,
    max_length=MAX_LENGTH,
    description="the grid's column filters, a query document (S13.8.5.3)",
)

PERIODS = ("today", "last7Days", "last30Days", "thisMonth", "lastMonth", "thisYear", "lastYear")


@dataclass(frozen=True)
class Field:
    """A field a list may be filtered by: its kind, and either the column it reads or, for one
    held elsewhere, the condition that a row holds none (`none`) and that it holds any of some
    values (`holds`: a transaction's tags, a category with its subcategories and splits) or,
    for text worked out as it is read, that it matches (`match(op, text, exact)`). A date of
    a moment (`zone`) is the day it falls on in that time zone."""

    kind: str
    column: Any = None
    holds: Callable[[list], ColumnElement] | None = None
    none: Callable[[], ColumnElement] | None = None
    match: Callable[[str, str, bool], ColumnElement] | None = None
    zone: tzinfo | None = None
    # A row worked out in Python (a document's): its value, read by `predicate` (a list, of
    # several; a moment, by its day in `zone`).
    get: Callable[[Any], Any] | None = None

    def __post_init__(self) -> None:
        assert self.kind in KINDS, self.kind
        elsewhere = self.holds is not None or self.match is not None
        if self.get is None:
            assert (self.column is None) == (elsewhere and self.none is not None)
        assert self.zone is None or self.kind == "date"


def invalid(code: str, values: dict | None = None):
    return refuse("filter", code, 400, **(values or {}))


def period_range(period: str, today: dt.date) -> tuple[dt.date, dt.date]:
    """The first and last day a period holds on `today`, as the grid reckons it (S12.20.17.4)."""
    first = today.replace(day=1)
    last_month_end = first - dt.timedelta(days=1)
    return {
        "today": (today, today),
        "last7Days": (today - dt.timedelta(days=6), today),
        "last30Days": (today - dt.timedelta(days=29), today),
        "thisMonth": (first, today),
        "lastMonth": (last_month_end.replace(day=1), last_month_end),
        "thisYear": (today.replace(month=1, day=1), today),
        "lastYear": (dt.date(today.year - 1, 1, 1), dt.date(today.year - 1, 12, 31)),
    }[period]


def where(text: str | None, fields: dict[str, Field], today: dt.date) -> ColumnElement | None:
    """The condition `?filter=` asks for, or None with none sent; refused (400
    `filter-invalid`) where it is not a document this list takes."""
    if text is None or text.strip() == "":
        return None
    if len(text) > MAX_LENGTH:
        raise invalid("filter-invalid")
    try:
        doc = json.loads(text, parse_float=Decimal)
    except ValueError:
        raise invalid("filter-invalid-json") from None
    return _Reader(fields, today, _Sql()).document(doc, 1)


def predicate(text: str | None, fields: dict[str, Field], today: dt.date):
    """`where`'s rules for rows already worked out in Python (a list whose rows aren't one
    table's, documents): a test of a row, or None with no filter sent; refused alike."""
    if text is None or text.strip() == "":
        return None
    if len(text) > MAX_LENGTH:
        raise invalid("filter-invalid")
    try:
        doc = json.loads(text, parse_float=Decimal)
    except ValueError:
        raise invalid("filter-invalid-json") from None
    return _Reader(fields, today, _Py()).document(doc, 1)


class _Reader:
    """Reads a query document, checking it, into what a builder makes of it: a SQL condition
    (`_Sql`) or a test of a row in hand (`_Py`), by the same rules."""

    def __init__(self, fields: dict[str, Field], today: dt.date, b) -> None:
        self.fields = fields
        self.today = today
        self.b = b

    def document(self, doc: Any, depth: int) -> ColumnElement:
        if not isinstance(doc, dict):
            raise invalid("filter-invalid-document")
        if depth > DEPTH:
            raise invalid("filter-invalid-nests-most", {"DEPTH": DEPTH})
        held = []
        for key, value in doc.items():
            if key in LOGIC:
                if not isinstance(value, list) or not value:
                    raise invalid("filter-invalid-take-list", {"key": key})
                parts = [self.document(d, depth + 1) for d in value]
                b = self.b
                held.append(
                    b.all(*parts)
                    if key == "$and"
                    else b.any(*parts)
                    if key == "$or"
                    else b.neg(b.any(*parts))
                )
            elif key.startswith("$"):
                raise invalid("filter-invalid-operator-takes", {"key": key})
            else:
                held.append(self.field(key, value, depth))
        return self.b.all(*held)

    def field(self, name: str, ops: Any, depth: int) -> ColumnElement:
        f = self.fields.get(name)
        if f is None:
            raise invalid("filter-invalid-field-list", {"name": name})
        if not isinstance(ops, dict):
            return self.operator(f, name, "$eq", ops, False)
        return self.operators(f, name, ops, depth)

    def operators(self, f: Field, name: str, ops: dict, depth: int) -> ColumnElement:
        # A $not counts as a level, so no document nests past what SQLite takes.
        if depth > DEPTH:
            raise invalid("filter-invalid-nests-most", {"DEPTH": DEPTH})
        if not ops:
            raise invalid("filter-invalid-no-operator", {"name": name})
        exact = ops.get("$exactCase", False)
        if "$exactCase" in ops:
            if f.kind != "text" or not isinstance(exact, bool):
                raise invalid("filter-invalid-exactcase-true", {"name": name})
            if len(ops) == 1:
                raise invalid("filter-invalid-exactcase-beside", {"name": name})
        held = []
        for op, value in ops.items():
            if op == "$exactCase":
                continue
            if op == "$not":
                if not isinstance(value, dict):
                    raise invalid("filter-invalid-takes-field", {"name": name})
                held.append(self.b.neg(self.operators(f, name, value, depth + 1)))
            else:
                held.append(self.operator(f, name, op, value, exact))
        return self.b.all(*held)

    # ---------- one operator ----------

    def operator(self, f: Field, name: str, op: str, value: Any, exact: bool) -> ColumnElement:
        if op not in OPERATORS[f.kind]:
            raise invalid("filter-invalid-operator-kind", {"name": name, "op": op})
        b = self.b
        if op in ("$ne", "$nin"):
            return b.neg(self.operator(f, name, "$eq" if op == "$ne" else "$in", value, exact))
        if op == "$period":
            if value not in PERIODS:
                raise invalid("filter-invalid-period", {"name": name})
            lo, hi = period_range(value, self.today)
            return b.all(b.compare(f, ">=", lo), b.compare(f, "<=", hi))
        if op in ("$in", "$all"):
            if not isinstance(value, list) or not value:
                raise invalid("filter-invalid-values-list", {"name": name, "op": op})
            values = [self.value(f, name, v, op) for v in value]
            if op == "$all":
                return b.all(*(b.any_of(f, [v]) for v in values))
            return b.any_of(f, values, exact)
        v = self.value(f, name, value, op)
        if op == "$eq":
            return b.any_of(f, [v], exact)
        if op in TEXT:
            return b.text(f, op, v, exact)
        return b.compare(f, {"$gt": ">", "$gte": ">=", "$lt": "<", "$lte": "<="}[op], v)

    def value(self, f: Field, name: str, v: Any, op: str) -> Any:
        """A value as its field's kind holds it; null (no value) only where it may stand."""
        if v is None:
            if op in ("$eq", "$in"):
                return None
            raise invalid("filter-invalid-takes-value", {"name": name, "op": op})
        kind = f.kind
        if kind in ("text", "choice", "tags"):
            if isinstance(v, str) and v != "":
                return v
        elif kind in ("number", "amount"):
            if isinstance(v, (int, Decimal)) and not isinstance(v, bool):
                d = Decimal(v)
                if d.is_finite():
                    return d
        elif kind == "date":
            if isinstance(v, str):
                try:
                    return dt.date.fromisoformat(v)
                except ValueError:
                    pass
        elif isinstance(v, bool):
            return v
        raise invalid(
            "filter-invalid-value-kind", {"name": name, "dumps": json.dumps(v, default=str)}
        )


def _start_of(f: Field, day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(), f.zone)


class _Sql:
    """A query document as one SQL condition: true or false, never NULL."""

    def all(self, *parts):
        return and_(true(), *parts)

    def any(self, *parts):
        return or_(false(), *parts)

    def neg(self, part):
        return not_(part)

    def blank(self, f: Field) -> ColumnElement:
        """No value: nothing, an empty text; for a field held elsewhere, none held."""
        if f.none is not None:
            return f.none()
        if f.kind == "text":
            return or_(f.column.is_(None), f.column == "")
        return f.column.is_(None)

    def any_of(self, f: Field, values: list, exact: bool = False) -> ColumnElement:
        """One of the values, or no value where null is among them."""
        given = [v for v in values if v is not None]
        parts = [self.blank(f)] if None in values else []
        if given:
            if f.holds is not None:
                parts.append(f.holds(given))
            elif f.kind == "text":
                parts.extend(self.text(f, "$eq", v, exact) for v in given)
            elif f.zone is not None:
                parts.extend(self.compare(f, ">=", d) & self.compare(f, "<=", d) for d in given)
            else:
                parts.append(and_(f.column.is_not(None), f.column.in_(given)))
        return or_(false(), *parts)

    def compare(self, f: Field, how: str, v: Any) -> ColumnElement:
        col = f.column
        if f.zone is not None:
            # A day of moments: from its start, in the time zone, to the next day's.
            start = _start_of
            how, v = {
                ">": (">=", start(f, v + dt.timedelta(days=1))),
                ">=": (">=", start(f, v)),
                "<": ("<", start(f, v)),
                "<=": ("<", start(f, v + dt.timedelta(days=1))),
            }[how]
        made = {">": col > v, ">=": col >= v, "<": col < v, "<=": col <= v}[how]
        return and_(col.is_not(None), made)

    def text(self, f: Field, op: str, q: str, exact: bool) -> ColumnElement:
        if f.match is not None:
            return f.match(op, q, exact)
        return text_sql(f.column, op, q, exact)


class _Py:
    """A query document as a test of a row in hand, by the rules `_Sql` makes in SQL: a row
    with no value fails every operator but `$eq: null` and those that negate."""

    def all(self, *parts):
        return lambda r: all(p(r) for p in parts)

    def any(self, *parts):
        return lambda r: any(p(r) for p in parts)

    def neg(self, part):
        return lambda r: not part(r)

    @staticmethod
    def _value(f: Field, r):
        v = f.get(r)
        # A moment is the day it falls on in the time zone (S13.8.5.3).
        if f.zone is not None and isinstance(v, dt.datetime):
            return v.astimezone(f.zone).date()
        return v

    def blank(self, f: Field):
        return lambda r: (v := self._value(f, r)) is None or v == "" or v == []

    def any_of(self, f: Field, values: list, exact: bool = False):
        given = [v for v in values if v is not None]
        blank = self.blank(f)

        def held(r) -> bool:
            if None in values and blank(r):
                return True
            v = self._value(f, r)
            if v is None or not given:
                return False
            if isinstance(v, list):
                return any(x in v for x in given)
            if f.kind == "text":
                return any(text_holds("$eq", g, exact, v) for g in given)
            return v in given

        return held

    def compare(self, f: Field, how: str, v: Any):
        import operator

        op = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le}[how]
        return lambda r: (x := self._value(f, r)) is not None and op(x, v)

    def text(self, f: Field, op: str, q: str, exact: bool):
        return lambda r: text_holds(op, q, exact, self._value(f, r))


def text_sql(col: Any, op: str, q: str, exact: bool) -> ColumnElement:
    """A text operator on a column or an expression: true or false, never NULL."""
    x, q = (col, q) if exact else (func.textfold(col), textfold(q))
    n = len(q)
    made = {
        "$eq": x == q,
        "$contains": func.instr(x, q) > 0,
        "$startsWith": func.substr(x, 1, n) == q,
        "$endsWith": and_(func.length(x) >= n, func.substr(x, -n) == q),
    }[op]
    return and_(col.is_not(None), made)


def text_holds(op: str, q: str, exact: bool, text: str | None) -> bool:
    """Whether text worked out in Python holds to a text operator, by the rules SQL's do."""
    if text is None:
        return False
    x, q = (text, q) if exact else (textfold(text) or "", textfold(q) or "")
    return {
        "$eq": x == q,
        "$contains": q in x,
        "$startsWith": x.startswith(q),
        "$endsWith": x.endswith(q),
    }[op]
