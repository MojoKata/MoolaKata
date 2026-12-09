"""The shipped categories (store/repos/ledger.py `ensure_categories`, S7.2): each one a
database lacks is added, found by its key, under its parent, and counted; one it has is left
as it is."""

from sqlalchemy import select

from moolakata.store.entities.accounts import Category
from moolakata.store.repos import ledger

# Shipped categories an older database lacks: children of parents it has, a parent with its
# children, a parent with none, one with a tax tag and one of another kind than its parent's.
GONE = (
    "income.refunds",
    "housing.property-tax",
    "food",
    "food.groceries",
    "food.dining",
    "giving",
    "loans.principal",
)


def _shipped(s) -> dict[str, Category]:
    return {c.builtIn: c for c in s.scalars(select(Category).where(Category.builtIn.is_not(None)))}


def test_only_the_shipped_categories_a_database_lacks_are_added(unscoped):
    """S7.2: a database with every shipped category gets none; one lacking some (deleted by
    hand here, as an older release's lacks those shipped since) gets each with its name, kind,
    tax tag and parent, the others kept as they are; again, none."""
    s, _ = unscoped
    have = _shipped(s)
    ledger.ensure_categories(s)
    assert _shipped(s) == have
    # Children first: a child names its parent.
    for key in sorted(GONE, key=lambda k: -k.count(".")):
        s.delete(have[key])
        s.flush()
    ledger.ensure_categories(s)
    now = _shipped(s)
    assert {k: c.id for k, c in now.items() if k not in GONE} == {
        k: c.id for k, c in have.items() if k not in GONE
    }
    parent = {c.id: c.builtIn for c in now.values()}
    assert {
        k: (now[k].name, now[k].kind, now[k].taxTag, parent.get(now[k].parentId)) for k in GONE
    } == {
        "income.refunds": ("Refunds", "income", None, "income"),
        "housing.property-tax": ("Property tax", "expense", "property-tax", "housing"),
        "food": ("Food", "expense", None, None),
        "food.groceries": ("Groceries", "expense", None, "food"),
        "food.dining": ("Dining out", "expense", None, "food"),
        "giving": ("Giving", "expense", "charitable", None),
        "loans.principal": ("Principal", "savings", None, "loans"),
    }
    ledger.ensure_categories(s)
    assert {k: c.id for k, c in _shipped(s).items()} == {k: c.id for k, c in now.items()}
