"""Assumptions (requirements S6.3), kept per user in Profile › Assumptions as named sets
(S6.3.2): each its expected return and volatility per asset class, general and education
inflation, and its bitcoin model. Every projection uses its set, the user's default unless it
names another, overriding a figure where it has its own, so a user's projections agree.

A user who has saved none has one, *My assumptions*, the shipped figures, their default, kept as
no row (`FIRST`): their first save makes it, and from then on exactly one of their sets is the
default."""

import json

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from ..store.entities.projections import AssumptionSet
from ..store.sortings import ordered

# (key, label, expected return %, volatility %): long-run figures a household might use, not
# a forecast; each user sets their own.
CLASSES = [
    ("usStocks", "US stocks", 7.0, 16.0),
    ("intlStocks", "International stocks", 6.5, 17.0),
    ("bonds", "Bonds", 4.0, 6.0),
    ("cash", "Cash", 3.0, 1.0),
    ("crypto", "Crypto", 8.0, 65.0),
    ("realEstate", "Real estate", 5.0, 12.0),
    ("metals", "Metals", 4.0, 15.0),
]
CLASS_KEYS = [c[0] for c in CLASSES]
BITCOIN_MODELS = [
    ("assumption", "Your assumption (the crypto row)"),
    ("powerLaw", "Power law"),
    ("logRegression", "Log regression"),
    ("stockToFlow", "Stock-to-flow"),
    ("saylor", "Saylor, Bitcoin24 (bear, base, bull)"),
    ("ark", "ARK Invest 2030 (bear, base, bull)"),
]


def defaults() -> dict:
    return {
        "classes": {k: {"return": r, "volatility": v} for k, _, r, v in CLASSES},
        "inflation": 2.5,
        "educationInflation": 5.0,
        # The two tax rates a retirement's withdrawals pay (S6.5): the user's own figures,
        # never worked out from the tax tables; these stand until they save their own.
        "incomeTaxRate": 22.0,
        "gainsTaxRate": 15.0,
        "bitcoinModel": "assumption",
    }


# The tax rates' bounds, in percent (S6.5): a rate of 100% would leave nothing to spend.
RATES = ("incomeTaxRate", "gainsTaxRate")
RATE_MOST = 60
RATE_WORDS = "Must be between 0% and 60%."


# The set a user starts with, the shipped figures, before they save one (S6.3.2).
FIRST = "My assumptions"


def rows_of(s: Session, user_id: str) -> list[AssumptionSet]:
    """The user's sets, by name: none while they keep the one they started with."""
    q = select(AssumptionSet).where(
        AssumptionSet.ownerId == user_id, AssumptionSet.deleted == false()
    )
    return list(s.scalars(ordered(q, "by name")))


def row_of(s: Session, user_id: str, set_id: str | None = None) -> AssumptionSet | None:
    """The set named, if it is the user's and live; else their default; None while they keep
    the one they started with."""
    rows = rows_of(s, user_id)
    named = next((r for r in rows if set_id is not None and r.id == set_id), None)
    return named or next((r for r in rows if r.isDefault), None)


def load(s: Session, user_id: str, set_id: str | None = None) -> dict:
    """A set's figures (`row_of`): the shipped ones while the user has saved none; their own read
    as the save wrote them, which is every figure (`check`), never filled in from the shipped
    ones (S6.3, R3.11)."""
    row = row_of(s, user_id, set_id)
    return defaults() if row is None else json.loads(row.figures)


def name_of(s: Session, user_id: str, set_id: str | None = None) -> str:
    """The name of the set `load` reads."""
    row = row_of(s, user_id, set_id)
    return FIRST if row is None else row.name


def _figure(v, lo: float, hi: float) -> bool:
    """A number within its bounds: never a yes or no, NaN or an infinity (R3.11)."""
    return isinstance(v, int | float) and not isinstance(v, bool) and lo <= v <= hi


def check(figures: dict) -> list[tuple[str, str]]:
    """Problems as (field, message): returns from −50% to 100%, volatility 0 to 200%,
    inflation 0 to 20%."""
    problems = []
    # Each class a group of its figures, never read as none: refused at its field, as a
    # projection's overrides refuse one (S6.3, R3.11).
    classes = figures.get("classes", {})
    if not isinstance(classes, dict):
        problems.append(("classes", "Must be a group of figures."))
        classes = {k: {"return": 0, "volatility": 0} for k in CLASS_KEYS}
    for k in CLASS_KEYS:
        c = classes.get(k, {})
        if not isinstance(c, dict):
            problems.append((f"classes.{k}", "Must be an asset class's figures."))
            continue
        r, v = c.get("return"), c.get("volatility")
        if not _figure(r, -50, 100):
            problems.append((f"classes.{k}.return", "Must be between −50% and 100%."))
        if not _figure(v, 0, 200):
            problems.append((f"classes.{k}.volatility", "Must be between 0% and 200%."))
        # A figure a class has none of is refused, as a projection's overrides refuse one.
        for name in c.keys() - {"return", "volatility"}:
            problems.append((f"classes.{k}.{name}", "Not a figure."))
    # So is a class MoolaKata has none of (S6.3).
    for k in classes.keys() - set(CLASS_KEYS):
        problems.append((f"classes.{k}", "Must be an asset class's figures."))
    for k in ("inflation", "educationInflation"):
        v = figures.get(k)
        if not _figure(v, 0, 20):
            problems.append((k, "Must be between 0% and 20%."))
    for k in RATES:
        if not _figure(figures.get(k), 0, RATE_MOST):
            problems.append((k, RATE_WORDS))
    if figures.get("bitcoinModel") not in [m for m, _ in BITCOIN_MODELS]:
        problems.append(("bitcoinModel", "Must be a model from the list."))
    return problems
