"""The orders rows are listed in (docs/schema.md §9): each table declares its sortings, named
orders with a `default`, each ending on a key, so rows alike in everything else still come back
one way every time, however the database happens to read them. A query names the one it lists
by (`ordered`), and a sort of rows in Python sorts by the same (`sort_key`)."""

import functools
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Table, case, func, inspect

DEFAULT = "default"
# Every soft-deleting table's, for reading the one record its unique keys name (schema.md §4.3):
# the live one, else the one deleted last.
LIVE_FIRST = "live first"


@dataclass(frozen=True)
class By:
    """One column of a sorting: its values ascending, or descending; a name by its case-folded
    text; a column of a few known values in the order `ranks` gives them, any other after.
    An unknown value (null) comes first ascending and last descending, as SQLite has it, or
    last either way with `unknown_last`."""

    column: str
    descending: bool = False
    folded: bool = False
    unknown_last: bool = False
    ranks: tuple[str, ...] = ()


@dataclass(frozen=True)
class Sorting:
    """A declared order: its columns, and, when it gathers rows by a key to another table (a
    budget's lines by budget), why (schema.md §9)."""

    keys: tuple[By, ...]
    grouping: str | None = None

    @property
    def columns(self) -> tuple[str, ...]:
        return tuple(b.column for b in self.keys)


def by(spec: str | By) -> By:
    """A column of a sorting as declared: `name`, `-date` for descending, or a `By`."""
    if isinstance(spec, By):
        return spec
    return By(spec.removeprefix("-"), descending=spec.startswith("-"))


def folded(spec: str) -> By:
    """A name, by its case-folded text: *alice* beside *Alice*, not after *Zed*."""
    b = by(spec)
    return By(b.column, b.descending, folded=True)


def unknown_last(spec: str) -> By:
    """A column whose unknown values come after every known one."""
    b = by(spec)
    return By(b.column, b.descending, unknown_last=True)


def ranked(column: str, *ranks: str) -> By:
    """A column of known values, in the order given: *male* before *female* (S10.10.7)."""
    return By(column, ranks=ranks)


def grouping(reason: str, *keys: str | By) -> Sorting:
    """A sorting that gathers rows by a key to another table, with why (schema.md §9)."""
    return Sorting(tuple(by(k) for k in keys), grouping=reason)


def declare(sortings: dict[str, Any]) -> dict[str, Sorting]:
    """A table's declared sortings, each a tuple of columns or a `grouping`."""
    return {
        name: s if isinstance(s, Sorting) else Sorting(tuple(by(k) for k in s))
        for name, s in sortings.items()
    }


def describe(sorting: Sorting) -> str:
    """A sorting as docs/schema.md §9 writes it: `` `name` folded, `id` ``."""
    out = []
    for b in sorting.keys:
        text = f"`{'-' if b.descending else ''}{b.column}`"
        if b.folded:
            text += " folded"
        if b.ranks:
            text += " as " + ", ".join(b.ranks)
        if b.unknown_last:
            text += " unknown last"
        out.append(text)
    return ", ".join(out)


def _table(model) -> Table:
    return model if isinstance(model, Table) else inspect(model).local_table


def declared(model) -> dict[str, Sorting]:
    """A model's sortings, a soft-deleting table's `live first` among them."""
    t = _table(model)
    out = dict(t.info["sortings"])
    if t.info.get("softDelete"):
        pk = tuple(By(c.name, descending=True) for c in t.primary_key.columns)
        out[LIVE_FIRST] = Sorting((By("deleted"), By("deletedAt", descending=True), *pk))
    return out


def sorting_of(model, sorting: str) -> Sorting:
    found = declared(model)
    if sorting not in found:
        raise KeyError(f"{_table(model).name} declares no sorting {sorting!r}: {sorted(found)}")
    return found[sorting]


def textfold(value: str | None) -> str | None:
    """Text as a filter compares it unless asked for exact case (S13.8.5.3): case and accents
    ignored, `cafe` finding `Café`; the same in SQL (the `textfold` function each connection
    has, store/db.py) as in Python."""
    if value is None:
        return None
    return "".join(
        ch for ch in unicodedata.normalize("NFD", value) if not unicodedata.combining(ch)
    ).casefold()


def casefold(value: str | None) -> str | None:
    """A name's case-folded text, the same in SQL (the `casefold` function each connection
    has, store/db.py) as in Python."""
    return None if value is None else value.casefold()


def order_of(model, sorting: str, on=None) -> list:
    """The ORDER BY of a declared sorting, on the model's columns, or on the columns of the same
    names of `on`, a subquery of the model's rows (a union of several tables' rows of one shape,
    docs/schema.md §9)."""
    t = _table(model)
    out = []
    for b in sorting_of(model, sorting).keys:
        if on is not None:
            col = on.c[b.column]
        else:
            col = t.c[b.column] if model is t else getattr(model, b.column)
        expr: Any = col
        if b.ranks:
            expr = case({v: i for i, v in enumerate(b.ranks)}, value=col, else_=len(b.ranks))
        elif b.folded:
            expr = func.casefold(col)
        expr = expr.desc() if b.descending else expr.asc()
        if b.unknown_last and not b.descending:
            expr = expr.nulls_last()
        out.append(expr)
    return out


def ordered(q, sorting: str, model=None, on=None):
    """A SELECT listed by one of its model's declared sortings; the model is the first one
    the query selects unless it names another, and its columns are those `on` names (a
    subquery of the model's rows) when it is given."""
    if model is None:
        first = q.column_descriptions[0]
        if first["entity"] is None or first["expr"] is not first["entity"]:
            raise ValueError("a query that selects columns first names the model it is sorted by")
        model = first["entity"]
    return q.order_by(*order_of(model, sorting, on))


@functools.total_ordering
class _Reversed:
    """A value that sorts the other way round, for a descending column in Python."""

    __slots__ = ("v",)

    def __init__(self, v) -> None:
        self.v = v

    def __eq__(self, other) -> bool:
        return self.v == other.v

    def __lt__(self, other) -> bool:
        return other.v < self.v


def _part(b: By, v) -> tuple:
    if b.ranks:
        v = b.ranks.index(v) if v in b.ranks else len(b.ranks)
    elif b.folded:
        v = casefold(v)
    if v is None:
        return (2,) if b.unknown_last or b.descending else (0,)
    return (1, _Reversed(v) if b.descending else v)


def sort_key(model, sorting: str = DEFAULT, of: Callable[[Any], Any] | None = None):
    """A key for `sorted` that orders rows as the database lists them by the sorting: nulls
    where SQLite puts them, names folded as `casefold` folds them. `of` reaches the row from
    what is sorted (a pair whose first is the row)."""
    keys = sorting_of(model, sorting).keys
    mapping = isinstance(model, Table)

    def key(x) -> tuple:
        row = of(x) if of else x
        get = row._mapping.__getitem__ if mapping else row.__getattribute__
        return tuple(_part(b, get(b.column)) for b in keys)

    return key
