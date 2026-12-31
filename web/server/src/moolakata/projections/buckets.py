"""Tax-aware buckets (requirements S6.5): a retirement's money projected as taxable,
tax-deferred and tax-free, by account type, a 401(k)'s Roth part and a typed amount's three
amounts; the Draw From order; each person's RMDs from their required age by the shipped table
(taxtables); and the inputs' own refusals. Pure over data, so the model and its checks are
tested without a server."""

import itertools
from decimal import Decimal

from ..errors import FieldError
from . import assumptions, engine, taxtables

# An account type's bucket (S6.5): these are tax-deferred, these tax-free (an HSA read as kept
# for medical costs), and every other type taxable.
DEFERRED = ("401k", "403b", "457b", "ira")
FREE = ("roth-ira", "hsa")
ROTH_PART = "401k"  # the one type whose Roth money is a part of it, its percentage typed
ORDER = engine.BUCKETS  # the Draw From order a projection starts with
ORDERS = [list(o) for o in itertools.permutations(ORDER)]
LABELS = {"taxable": "taxable", "deferred": "tax-deferred", "free": "tax-free"}


def bucket_of(account_type: str) -> str:
    if account_type in DEFERRED:
        return "deferred"
    return "free" if account_type in FREE else "taxable"


def periods(birth_year: int, first_year: int, years: int) -> list[float]:
    """A person's RMD distribution period for each year of a projection, 0 in a year before
    their required age (taxtables.rmd_age), from the Uniform Lifetime Table."""
    start = taxtables.rmd_age(birth_year)
    out = []
    for t in range(years):
        age = first_year + t - birth_year
        period = taxtables.rmd_period(age) if t and age >= start else None
        out.append(period or 0.0)
    return out


def first_rmd(names: list[str], births: list[int], held: list[float], first_year: int,
              years: int) -> dict | None:  # fmt: skip
    """The first year an RMD is taken, whose and at what age: the earliest of the people
    holding tax-deferred money to reach their required age within the projection; None when
    none does."""
    found = []
    for name, born, money in zip(names, births, held, strict=True):
        if money <= 0:
            continue
        for t, period in enumerate(periods(born, first_year, years)):
            if period:
                found.append((first_year + t, name, first_year + t - born))
                break
    if not found:
        return None
    year, name, age = min(found, key=lambda x: x[0])
    return {"year": year, "name": name, "age": age}


def split(
    held: list[tuple[str, str, str | None, Decimal, Decimal]],
    people: list[str],
    roth: dict[str, float],
) -> tuple[Decimal, Decimal, list[Decimal], Decimal]:
    """What accounts hold, by bucket (S6.5): `held` is each account's id, type, its owner's
    person, the value the projection grows and the cost basis of that value; `people` the
    projection's people's ids; `roth` a 401(k)'s Roth part, in percent, by account id (a blank
    one none). A tax-deferred account is its owner's when they are one of the people, else the
    first person's. Returns the taxable money, its basis, each person's tax-deferred money and
    the tax-free."""
    taxable = basis = free = Decimal(0)
    deferred = [Decimal(0) for _ in people]
    for account_id, kind, owner, value, cost in held:
        bucket = bucket_of(kind)
        if bucket == "taxable":
            taxable += value
            basis += cost
            continue
        if bucket == "free":
            free += value
            continue
        # A 401(k)'s Roth part is tax-free money; the rest is tax-deferred (S6.5).
        given = roth.get(account_id) if kind == ROTH_PART else None
        part = Decimal(str(given)) / 100 if given is not None else Decimal(0)
        free += value * part
        deferred[people.index(owner) if owner in people else 0] += value * (1 - part)
    return taxable, basis, deferred, free


def plan_buckets(
    taxable: float,
    basis: float,
    deferred: list[float],
    free: float,
    births: list[int],
    inputs: dict,
    figures: dict,
    first_year: int,
    years: int,
) -> engine.Buckets:
    """The model's buckets for a retirement, from what it starts with, its people's birth
    years, its Draw From order (the one it starts with when none is given), and the two rates
    of its assumptions after its own (S6.3)."""
    return engine.Buckets(
        taxable=taxable,
        basis=basis,
        deferred=deferred,
        free=free,
        order=tuple(inputs.get("drawFrom") or ORDER),
        income_rate=figures["incomeTaxRate"] / 100,
        gains_rate=figures["gainsTaxRate"] / 100,
        periods=[periods(b, first_year, years) for b in births],
    )


def _number(v, lo: float, hi: float) -> bool:
    """A number within its bounds: never a string, a yes or no, NaN or an infinity (R3.11)."""
    return not isinstance(v, bool) and isinstance(v, int | float) and lo <= v <= hi


def problems(inputs: dict, goal) -> list[FieldError]:
    """A retirement's Draw From order, Roth parts and own tax rates, each of its kind (R3.11):
    the order the three buckets, each once; a Roth part a percentage, from 0 to 100, by
    account id (which accounts may have one is `roth_problems`'); a rate as its assumption
    set's is checked. Another goal's money is not taxed apart, so it has no rates of its own."""
    out = []
    overrides = inputs.get("overrides")
    for k in assumptions.RATES:
        if not isinstance(overrides, dict) or overrides.get(k) is None:
            continue
        at = f"inputs.overrides.{k}"
        if goal != "retirement":
            out.append(FieldError(at, "input-unknown", "Not a figure a projection overrides."))
        elif not _number(overrides[k], 0, assumptions.RATE_MOST):
            out.append(FieldError(at, "input-invalid", assumptions.RATE_WORDS))
    order = inputs.get("drawFrom")
    if order is not None and order not in ORDERS:
        out.append(FieldError("inputs.drawFrom", "draw-from-invalid",
                              "Must be an order of the three buckets, each once."))  # fmt: skip
    roth = inputs.get("rothPart")
    if roth is None:
        return out
    if not isinstance(roth, dict):
        out.append(FieldError("inputs.rothPart", "input-not-group", "Must be a group of figures."))
        return out
    for k, v in roth.items():
        if v is not None and not _number(v, 0, 100):
            out.append(FieldError(f"inputs.rothPart.{k}", "input-invalid",
                                  "Must be between 0% and 100%."))  # fmt: skip
    return out


def roth_problems(inputs: dict, k401s: set[str], kept=()) -> list[FieldError]:
    """A Roth part is a 401(k)'s it is built on (S6.5): any other account's is refused at it,
    never kept unread. One it holds already (`kept`) stays, as one of an account deleted since
    does (docs/schema.md §6.4: keeps name), read for no account."""
    roth = inputs.get("rothPart")
    if not isinstance(roth, dict):
        return []
    return [
        FieldError(f"inputs.rothPart.{k}", "roth-part-unknown", "Must be a 401(k) it is built on.")
        for k in roth
        if k not in k401s and k not in kept
    ]


# A typed amount's three amounts, in a retirement (S6.5): a blank is none.
TYPED = ("taxable", "deferred", "free")
