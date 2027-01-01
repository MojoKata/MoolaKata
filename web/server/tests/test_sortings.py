"""Every listing's order is a sorting its table declares, ending on a key (docs/schema.md §9):
the machinery, the declarations' rules, and the code read for any order that goes another way."""

import ast
import datetime as dt

import pytest
from sqlalchemy import (
    Column,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    select,
    text,
)

from moolakata import paths
from moolakata.links import copydb
from moolakata.store import schema_check, sortings
from moolakata.store.db import make_engine
from moolakata.store.entities.accounts import Account, Transaction
from moolakata.store.entities.education import Person
from moolakata.store.sortings import By, Sorting, declare, folded, grouping, ranked, unknown_last
from moolakata.store.tables import metadata

SRC = paths.ROOT / "web" / "server" / "src" / "moolakata"


def _thing(md: MetaData, **sorts) -> Table:
    return Table(
        "Thing",
        md,
        Column("id", Text, primary_key=True),
        Column("name", Text),
        Column("sex", Text),
        Column("born", Integer),
        Column("at", Text),
        info={"sortings": declare(sorts)},
    )


SORTS = {
    "default": (folded("name"), "id"),
    "newest first": ("-at", "-id"),
    "couple": (ranked("sex", "male", "female"), folded("name"), "id"),
    "oldest first": (unknown_last("born"), folded("name"), "id"),
    "youngest first": (unknown_last("-born"), "-id"),
    "names last first": (folded("-name"), "-id"),
    "plain": ("born", "name", "id"),
}
COLUMNS = ("id", "name", "sex", "born", "at")
ROWS = [
    ("t1", "alice", "female", 1970, "2026-01-02"),
    ("t2", "Alice", "male", None, "2026-01-02"),
    ("t3", "Zed", None, 1980, None),
    ("t4", "Émile", "male", 1970, "2026-01-01"),
    ("t5", None, "female", None, "2026-01-03"),
    ("t6", "bob", "other", 1960, None),
]


@pytest.mark.parametrize("name", list(SORTS))
def test_a_query_and_a_sort_in_python_order_rows_alike(tmp_path, name):
    """The same declared sorting in SQL and in Python: nulls where SQLite puts them (first
    ascending, last descending) or last either way when asked; names folded alike (*Émile* by
    its casefold, as the connection's `casefold` has it); known values in their given order,
    any other after; the key last."""
    md = MetaData()
    t = _thing(md, **SORTS)
    engine = make_engine(tmp_path / "s.db", None)
    md.create_all(engine)
    with engine.begin() as c:
        c.execute(
            t.insert(),
            [dict(zip(COLUMNS, r, strict=True)) for r in ROWS],
        )
        # Read without an order both ways round: the sorting alone decides.
        got = []
        for reverse in ("OFF", "ON"):
            c.exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")
            got.append([r.id for r in c.execute(sortings.ordered(select(t), name, model=t))])
        rows = list(c.execute(select(t)))
    engine.dispose()
    assert got[0] == got[1]
    assert [r.id for r in sorted(rows, key=sortings.sort_key(t, name))] == got[0]


class _Mapped:
    """A Core row's stand-in: what `sort_key` reads of a table's row."""

    def __init__(self, d):
        self._mapping = d


def test_what_each_sorting_puts_first():
    """The words of §9.1 on rows a person can read."""
    t = _thing(MetaData(), **SORTS)
    rows = [dict(zip(COLUMNS, r, strict=True)) for r in ROWS]
    order = {
        name: [r["id"] for r in sorted(rows, key=sortings.sort_key(t, name, of=_Mapped))]
        for name in SORTS
    }
    assert order == {
        # No name first, then folded: alice beside Alice, Émile after Zed (by code point).
        "default": ["t5", "t1", "t2", "t6", "t3", "t4"],
        # No time last, descending.
        "newest first": ["t5", "t2", "t1", "t4", "t6", "t3"],
        # Men, then women, then anything else.
        "couple": ["t2", "t4", "t5", "t1", "t6", "t3"],
        # Unknown last whichever the direction.
        "oldest first": ["t6", "t1", "t4", "t3", "t5", "t2"],
        "youngest first": ["t3", "t4", "t1", "t6", "t5", "t2"],
        "names last first": ["t4", "t3", "t6", "t2", "t1", "t5"],
        # Not folded: a capital before a small letter, and both before an accented one.
        "plain": ["t5", "t2", "t6", "t1", "t4", "t3"],
    }


def test_an_entity_sorts_by_its_tables_declaration():
    """An entity's sortings are its table's; `of` reaches the row inside what is sorted."""
    a = Person(id="Persn_b", ownerId="u", name="ann", sex="female")
    b = Person(id="Persn_a", ownerId="u", name="Ann", sex="female")
    c = Person(id="Persn_c", ownerId="u", name="Bo", sex="male", birthDate=dt.date(1990, 1, 1))
    assert sorted([c, a, b], key=sortings.sort_key(Person)) == [b, a, c]
    assert sorted([a, c, b], key=sortings.sort_key(Person, "couple")) == [c, b, a]
    assert sorted([a, c], key=sortings.sort_key(Person, "oldest first")) == [c, a]
    pairs = [(a, 1), (c, 2)]
    assert sorted(pairs, key=sortings.sort_key(Person, "couple", of=lambda p: p[0])) == [
        (c, 2),
        (a, 1),
    ]


def test_a_column_with_unknowns_last_keeps_its_direction():
    """§9.1: `unknown_last` puts unknowns last and keeps the column's direction: `-born` is
    descending."""
    assert unknown_last("-born") == By("born", descending=True, unknown_last=True)
    assert unknown_last("born") == By("born", unknown_last=True)


def test_a_grouping_is_its_columns_in_order_and_why():
    """§9.4: a grouping is a sorting of the columns given, each in its direction, with the
    reason it gathers by a key."""
    assert grouping("each budget's lines together", "budgetId", folded("name"), "-id") == Sorting(
        (By("budgetId"), By("name", folded=True), By("id", descending=True)),
        grouping="each budget's lines together",
    )


def test_a_sorting_not_declared_is_named_with_those_that_are():
    with pytest.raises(KeyError, match=r"Account declares no sorting 'by size'.*'default'"):
        sortings.order_of(Account, "by size")


def test_a_query_of_columns_names_the_model_it_is_sorted_by():
    """Nothing is guessed from a column: the model is the first thing selected, else named."""
    with pytest.raises(ValueError, match="names the model"):
        sortings.ordered(select(Account.id, Account.name), "default")
    q = sortings.ordered(select(Account.id, Account.name), "default", model=Account)
    assert "ORDER BY casefold" in str(q).replace('"', "")
    assert "ORDER BY" in str(sortings.ordered(select(Account), "default"))


def test_a_union_of_tables_rows_lists_by_the_sorting_its_shape_declares(tmp_path):
    """Rows of several tables read as one shape (a link's change, records.STREAM) list by the
    shape's sorting, on the subquery's own columns: oldest first, a blank date before any, then
    key and item; the shape's sorting keeps §9's rules."""
    from sqlalchemy import literal, union_all

    from moolakata.links.records import STREAM

    assert schema_check.check_sortings(STREAM) == []
    rows = [
        ("2026-01-02", "B", "i"),
        ("", "Z", "i"),
        ("2026-01-02", "A", "j"),
        ("2026-01-01", "C", "i"),
    ]
    q = union_all(
        *(
            select(literal(d).label("_d"), literal(k).label("_k"), literal(i).label("_i"))
            for d, k, i in rows
        )
    ).subquery()
    engine = make_engine(tmp_path / "u.db", None)
    with engine.connect() as c:
        got = c.execute(sortings.ordered(select(q), "default", model=STREAM, on=q)).all()
    engine.dispose()
    assert [tuple(r) for r in got] == sorted(rows)


def test_a_soft_deleting_table_finds_its_live_record_first():
    """§9.2: `live first` on every soft-deleting table, ending on its key."""
    for t in metadata.sorted_tables:
        found = sortings.declared(t)
        if t.info.get("softDelete"):
            live = found[sortings.LIVE_FIRST]
            pk = tuple(c.name for c in t.primary_key.columns)
            assert live.columns == ("deleted", "deletedAt", *pk), t.name
            assert [b.descending for b in live.keys] == [False, True] + [True] * len(pk)
        else:
            assert sortings.LIVE_FIRST not in found, t.name


def test_a_sorting_is_written_as_schema_md_writes_it():
    s = Sorting(
        (
            folded("-name"),
            ranked("sex", "male", "female"),
            unknown_last("born"),
            By("id"),
        )
    )
    assert sortings.describe(s) == (
        "`-name` folded, `sex` as male, female, `born` unknown last, `id`"
    )


def _md(sorts: dict, extra=()) -> Table:
    md = MetaData()
    Table("Other", md, Column("id", Text, primary_key=True))
    return Table(
        "Thing",
        md,
        Column("id", Text, primary_key=True),
        Column("name", Text),
        Column("code", Text, unique=True),
        Column("otherId", Text, ForeignKey("Other.id")),
        Column("day", Text),
        *extra,
        info={"sortings": declare(sorts)},
    )


@pytest.mark.parametrize(
    ("sorts", "extra", "said"),
    [
        ({"by name": ("name", "id")}, (), "Thing: its sortings have no 'default' (schema.md §9)"),
        ({"default": ("size", "id")}, (), "Thing sorting 'default': no column size"),
        (
            {"default": ("name",)},
            (),
            "Thing sorting 'default' does not end on a key (schema.md §9)",
        ),
        (
            {"default": ("name", "day")},
            (Index("ux_live", "name", "day", unique=True, sqlite_where=text("NOT deleted")),),
            "Thing sorting 'default' does not end on a key (schema.md §9)",
        ),
        (
            {"default": ("otherId", "id")},
            (),
            "Thing sorting 'default' sorts by otherId, a key to another table: declare it a "
            "grouping, with why (schema.md §9)",
        ),
        (
            {"default": ("id",), "g": grouping("", "otherId", "id")},
            (),
            "Thing sorting 'g': a grouping gathers by a key, and says why",
        ),
        (
            {"default": ("id",), "g": grouping("no key in it", "name", "id")},
            (),
            "Thing sorting 'g': a grouping gathers by a key, and says why",
        ),
    ],
)
def test_each_rule_of_a_sorting_is_named_when_broken(sorts, extra, said):
    assert said in schema_check.check_sortings(_md(sorts=sorts, extra=extra))


@pytest.mark.parametrize(
    "sorts",
    [
        {"default": ("name", "id")},
        {"default": ("-day", "code")},  # a column unique for every row
        {"default": ("day", "name"), "by": ("name", "day")},  # a unique constraint, any order
        {"default": ("id",), "by other": grouping("each other's together", "otherId", "id")},
        {"default": ("day", "otherId", "name")},  # a key it ends on is no grouping
    ],
)
def test_a_sorting_that_ends_on_a_key_and_groups_by_declaration_passes(sorts):
    keys = (UniqueConstraint("name", "day"), UniqueConstraint("otherId", "day", "name"))
    t = _md(sorts=sorts, extra=keys)
    assert schema_check.check_sortings(t) == []


def test_a_many_to_many_table_ends_on_its_two_keys():
    md = MetaData()
    Table("A", md, Column("id", Text, primary_key=True))
    Table("B", md, Column("id", Text, primary_key=True))
    ab = Table(
        "As",
        md,
        Column("aId", Text, ForeignKey("A.id")),
        Column("bId", Text, ForeignKey("B.id")),
        Column("createdAt", Text),
        PrimaryKeyConstraint("aId", "bId"),
        info={"sortings": declare({"default": ("createdAt", "aId", "bId")})},
    )
    assert schema_check.check_sortings(ab) == []
    ab.info["sortings"] = declare({"default": ("aId", "createdAt", "bId")})
    assert schema_check.check_sortings(ab) == [
        "As sorting 'default' does not end on a key (schema.md §9)",
        "As sorting 'default' sorts by aId, a key to another table: declare it a grouping, "
        "with why (schema.md §9)",
    ]


def test_every_sorting_is_checked_past_one_naming_a_column_the_table_lacks():
    """§9: a sorting naming no column of the table is named, and the next still checked."""
    t = _md(sorts={"default": ("size", "id"), "by name": ("name",)})
    assert schema_check.check_sortings(t) == [
        "Thing sorting 'default': no column size",
        "Thing sorting 'by name' does not end on a key (schema.md §9)",
    ]


def test_a_sorting_ends_on_the_shortest_key_its_last_columns_make():
    """§9.3: what comes before the key a sorting ends on is what it sorts by, the shortest key
    its last columns make: ending `b`, `c` on the key `c`, it sorts by `b`, a key to another
    table, which needs a grouping, though `b`, `c` is a key too."""
    md = MetaData()
    Table("Other", md, Column("id", Text, primary_key=True))
    t = Table(
        "Thing",
        md,
        Column("a", Text),
        Column("b", Text, ForeignKey("Other.id")),
        Column("c", Text),
        PrimaryKeyConstraint("b", "c"),
        UniqueConstraint("a"),
        Index("ux_c", "c", unique=True),
        info={"sortings": declare({"default": ("a", "b", "c")})},
    )
    assert schema_check.check_sortings(t) == [
        "Thing sorting 'default' sorts by b, a key to another table: declare it a grouping, "
        "with why (schema.md §9)"
    ]


def test_a_table_without_sortings_is_told_to_declare_them():
    t = Table("Bare", MetaData(), Column("id", Text, primary_key=True))
    assert schema_check.check_sortings(t) == ["Bare: declare its sortings (schema.md §9)"]


def test_every_table_and_the_linked_copys_keep_the_rules():
    """The declarations themselves (§9.1–4), the main database's and a linked copy's."""
    found = [p for t in metadata.sorted_tables for p in schema_check.check_sortings(t)]
    found += [p for t in copydb.metadata.sorted_tables for p in schema_check.check_sortings(t)]
    assert found == []
    groupings = {
        (t.name, n): s.grouping
        for t in metadata.sorted_tables
        for n, s in t.info["sortings"].items()
        if s.grouping
    }
    # §9.4 names them: a new one says why there too.
    assert sorted(groupings) == [
        ("BudgetLine", "by budget"),
        ("BudgetMove", "by budget"),
        ("WalletAddress", "by key"),
    ]


def _doc(*rows: str) -> str:
    head = "| Table | Default |\n|---|---|\n"
    return "## 9. Sortings\n\n" + head + "".join(f"| {r} |\n" for r in rows) + "\n## 10. Next\n"


def test_schema_md_gives_each_tables_default_as_declared():
    """§9's table: a row a table, sorted by name, each the default as declared."""
    md = MetaData()
    _thing(md, default=("name", "id"))
    Table(
        "Abc",
        md,
        Column("id", Text, primary_key=True),
        info={"sortings": declare({"default": ("-id",)})},
    )
    found = schema_check._check_defaults_written(
        md, _doc("Thing | `name`, `id`", "Abc | `id`", "Gone | `id`")
    )
    assert found == [
        "schema.md §9: the tables are not sorted by name",
        "Abc: its default is `-id` but schema.md §9 says `id`",
        "schema.md §9 names Gone, which is not a table",
    ]
    assert schema_check._check_defaults_written(md, _doc("Abc | `-id`")) == [
        "Thing has no row in schema.md §9"
    ]
    assert schema_check.default_rows(_doc("Abc | `-id`") + "| Later | `x` |\n") == {"Abc": "`-id`"}


def test_schema_md_s_sortings_table_is_read_from_its_own_section_alone():
    """§9's rows end at the next heading, whatever sections follow it."""
    text = _doc("Abc | `-id`") + "| Later | `x` |\n## 11. Last\n\n| Last | `y` |\n"
    assert schema_check.default_rows(text) == {"Abc": "`-id`"}


def test_every_table_with_sortings_is_checked_against_schema_md_past_any_without():
    """§9's table: a table declaring no sortings is passed over and the rest still checked; one
    declaring no default is still named when §9 has no row for it (its missing default is
    `check_sortings`' to name)."""
    md = MetaData()
    Table("Aaa", md, Column("id", Text, primary_key=True))
    Table(
        "Bbb",
        md,
        Column("id", Text, primary_key=True),
        info={"sortings": declare({"by id": ("id",)})},
    )
    _thing(md, default=("name", "id"))
    assert schema_check._check_defaults_written(md, _doc()) == [
        "Bbb has no row in schema.md §9",
        "Thing has no row in schema.md §9",
    ]


def test_the_schema_md_table_is_the_declarations():
    assert schema_check._check_defaults_written(metadata, None) == []


# ---- the code, read (§9.5) ----


def _calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            yield (f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)), node


def _modules():
    for path in sorted(SRC.rglob("*.py")):
        if "alembic" in path.parts:
            continue
        yield path.relative_to(SRC).as_posix(), ast.parse(path.read_text())


def _declared_names() -> set[str]:
    names = {sortings.LIVE_FIRST}
    for md in (metadata, copydb.metadata):
        for t in md.sorted_tables:
            names |= set(t.info["sortings"])
    return names


def test_every_ordering_goes_through_a_declared_sorting():
    """No query orders by columns it names itself (only `store/sortings.py` calls `order_by`,
    and `order_by(None)` takes an order away to count); every listing through the access
    helper names its sorting; and every sorting named in the code is one a table declares."""
    wrong = []
    named = set()
    for where, tree in _modules():
        for name, call in _calls(tree):
            line = f"{where}:{call.lineno}"
            if name == "order_by" and where != "store/sortings.py" and not _none(call):
                wrong.append(f"{line}: order_by itself")
            if name == "listing" and not any(k.arg == "sorting" for k in call.keywords):
                wrong.append(f"{line}: a listing without its sorting")
            first = call.args[0] if call.args else None
            if name == "query" and isinstance(first, ast.Name) and first.id[0].isupper():
                wrong.append(f"{line}: a Session.query of its own, never a sorted SELECT")
            if name in ("ordered", "sort_key", "listing"):
                given = [k.value for k in call.keywords if k.arg == "sorting"]
                given += call.args[1:2] if name in ("ordered", "sort_key") else []
                named |= {g.value for g in given if isinstance(g, ast.Constant)}
    assert wrong == []
    assert named - _declared_names() == set()
    # The reading sees the names it checks.
    assert {"default", "oldest first", "by budget", "by key"} <= named


# A read that keeps no order: one row, or rows gathered where order counts for nothing.
ONE_ROW = {"first", "one", "one_or_none", "scalar", "scalar_one", "scalar_one_or_none"}
GATHERED = {"set", "frozenset", "dict", "sum", "len", "any", "all", "max", "min", "sorted"}
NO_ORDER = {"ordered", "order_by", "limit", "group_by", "update", "delete", "insert", "exists"}
TOTALS = {"max", "min", "count", "sum", "total"}


def _unordered_reads(tree) -> list[int]:
    """The lines of each inline SELECT a session lists rows of with no sorting: neither one
    row, nor a total, nor rows gathered into a set, a dict or a sum."""
    parents = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
    out = []
    for name, call in _calls(tree):
        if name not in ("scalars", "execute") or not call.args:
            continue
        arg = call.args[0]
        names = {n for n, _ in _calls(arg)}

        if "select" not in names or names & NO_ORDER or _by_key(arg):
            continue
        if any(
            isinstance(c.func, ast.Attribute) and c.func.attr in TOTALS
            for _, c in _calls(arg)
            if isinstance(c.func, ast.Attribute)
            and isinstance(c.func.value, (ast.Name, ast.Attribute))
            and ast.unparse(c.func.value).endswith("func")
        ):
            continue
        up = parents.get(call)
        if isinstance(up, ast.Attribute) and up.attr in ONE_ROW:
            continue
        if isinstance(up, ast.Call) and getattr(up.func, "id", None) in GATHERED:
            continue
        if isinstance(up, ast.comprehension) and isinstance(
            parents.get(up), (ast.DictComp, ast.SetComp)
        ):
            continue
        out.append(call.lineno)
    return out


def _by_key(arg) -> bool:
    """A read of the row one id names: `X.id == value`, never a join's `X.id == Y.xId`."""
    for x in ast.walk(arg):
        if isinstance(x, ast.Compare) and [type(o) for o in x.ops] == [ast.Eq]:
            left, right = x.left, x.comparators[0]
            if (
                isinstance(left, ast.Attribute)
                and left.attr == "id"
                and not (isinstance(right, ast.Attribute) and ast.unparse(right)[0].isupper())
            ):
                return True
    return False


def test_no_listing_leaves_its_sorting_out():
    """§9.5: a query a session lists rows of names its sorting, whatever is done with them
    after; reading one row, totaling rows or gathering them into a set or a dict needs none.
    (The reading sees a SELECT written in the call; one built beforehand, CI's reversed run.)"""
    wrong = [
        f"{where}:{line}"
        for where, tree in _modules()
        if where.split("/")[0] != "dev"
        for line in _unordered_reads(tree)
    ]
    assert wrong == []


def test_the_reading_tells_a_listing_from_a_read_that_keeps_no_order():
    code = """
a = s.scalars(select(A).where(A.x == 1)).all()
b = s.scalars(select(A)).first()
c = {x.id: x for x in s.scalars(select(A))}
d = set(s.scalars(select(A.id)))
e = s.scalar(select(func.max(A.at)))
f = s.scalars(ordered(select(A), "default")).all()
g = s.execute(select(A.id, func.count(A.id)).group_by(A.id)).all()
for x in s.scalars(select(A)):
    pass
h = s.execute(select(func.count()).select_from(A)).all()
i = s.execute(select(A.name).where(A.id == given)).scalars()
j = s.execute(select(A).join(B, B.id == A.bId)).all()
"""
    assert sorted(_unordered_reads(ast.parse(code))) == [2, 9, 13]


def _none(call: ast.Call) -> bool:
    """`order_by(None)`: an order taken away."""
    first = call.args[0] if len(call.args) == 1 else None
    return isinstance(first, ast.Constant) and first.value is None


def test_the_reading_finds_an_order_by_and_a_listing_left_without_a_sorting():
    code = (
        "q.order_by(A.name)\nq.order_by(None)\naccess.listing(s, A, u)\n"
        "access.listing(s, A, u, sorting='default')\n"
    )
    calls = [(n, c) for n, c in _calls(ast.parse(code)) if n in ("order_by", "listing")]
    assert sorted((n, c.lineno, _none(c)) for n, c in calls) == [
        ("listing", 3, False),
        ("listing", 4, False),
        ("order_by", 1, False),
        ("order_by", 2, True),
    ]


def test_a_transactions_list_asks_for_a_declared_sorting_for_each_order_it_offers():
    """The `sort` a list of transactions takes (S13.8) maps onto Transaction's sortings."""
    from moolakata.ui.transactions import SORTS

    assert set(SORTS) == {f"{d}{f}" for d in ("", "-") for f in ("date", "amount", "payee")}
    declared = sortings.declared(Transaction)
    for want, name in SORTS.items():
        first = declared[name].keys[0]
        assert (first.column, first.descending) == (want.lstrip("-"), want.startswith("-"))


def test_a_name_folds_alike_in_a_query_and_in_python(tmp_path):
    """§9.6: the connection's `casefold` is Python's."""
    engine = make_engine(tmp_path / "f.db", None)
    with engine.connect() as c:
        assert c.exec_driver_sql("SELECT casefold('ÉmiLE'), casefold(NULL)").one() == (
            "émile",
            None,
        )
    engine.dispose()
    assert sortings.casefold("Straße") == "strasse" and sortings.casefold(None) is None


def test_two_days_and_two_moments_compare_in_python_as_stored():
    """A key's values compare in Python as their stored text does: days and UTC moments."""
    a = Transaction(
        id="Txn_a",
        accountId="x",
        date=dt.date(2026, 1, 2),
        kind="deposit",
        amount=1,
        createdById="u",
    )
    b = Transaction(
        id="Txn_b",
        accountId="x",
        date=dt.date(2026, 1, 10),
        kind="deposit",
        amount=1,
        createdById="u",
    )
    a.createdAt = b.createdAt = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    assert sorted([b, a], key=sortings.sort_key(Transaction, "oldest first")) == [a, b]
    assert sorted([a, b], key=sortings.sort_key(Transaction)) == [b, a]
