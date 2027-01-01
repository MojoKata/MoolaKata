"""Tax-aware buckets (requirements S6.5): a retirement's money projected as taxable,
tax-deferred and tax-free, by account type, an employer plan's Roth part and a typed amount's
three amounts; its contributions' three amounts; the Draw From order; each person's RMDs from
their required age by the tax tables (taxtables); and the inputs' own refusals. Pure over
data, so the model and its checks are tested without a server."""

import itertools
from dataclasses import dataclass, field
from decimal import Decimal

from ..errors import FieldError
from . import assumptions, engine, taxtables

# An account type's bucket (S6.5): these are tax-deferred, these tax-free (an HSA read as kept
# for medical costs), and every other type taxable.
DEFERRED = ("401k", "403b", "457b", "ira")
FREE = ("roth-ira", "hsa")
# The employer plans whose Roth money is a part of them, its percentage typed (S6.5.1).
ROTH_PLANS = ("401k", "403b", "457b")
ORDER = engine.BUCKETS  # the Draw From order a projection starts with
ORDERS = [list(o) for o in itertools.permutations(ORDER)]
LABELS = {"taxable": "taxable", "deferred": "tax-deferred", "free": "tax-free"}
# A typed amount's three amounts, in a retirement, and its contributions' (S6.5, S6.1.2): a
# blank is none.
TYPED = ("taxable", "deferred", "free")


def bucket_of(account_type: str) -> str:
    if account_type in DEFERRED:
        return "deferred"
    return "free" if account_type in FREE else "taxable"


def periods(tables: dict, birth_year: int, first_year: int, years: int,
            waived: frozenset[int] = frozenset()) -> list[float]:  # fmt: skip
    """A person's RMD distribution period for each year of a projection, 0 in a year before
    their required age and in a year whose RMDs are waived (`waived`), by the tax tables'
    figures (`tables`, S16.11): the age their birth year sets and the Uniform Lifetime Table.
    A projection knows the birth year alone; this year's rules give a half-year age only to
    those born before July 1949, past it already."""
    start = taxtables.rmd_start(tables, birth_year)
    out = []
    for t in range(years):
        year, age = first_year + t, first_year + t - birth_year
        owed = t and year >= start and year not in waived
        out.append((taxtables.rmd_period(tables, age) if owed else None) or 0.0)
    return out


def first_rmd(tables: dict, names: list[str], births: list[int], held: list[float],
              first_year: int, years: int,
              waived: frozenset[int] = frozenset()) -> dict | None:  # fmt: skip
    """The first year an RMD is taken, whose and at what age: the earliest of the people
    holding tax-deferred money to reach their required age within the projection; None when
    none does."""
    found = []
    for name, born, money in zip(names, births, held, strict=True):
        if money <= 0:
            continue
        for t, period in enumerate(periods(tables, born, first_year, years, waived)):
            if period:
                found.append((first_year + t, name, first_year + t - born))
                break
    if not found:
        return None
    year, name, age = min(found, key=lambda x: x[0])
    return {"year": year, "name": name, "age": age}


@dataclass
class Split:
    """What accounts hold, by bucket (S6.5.1): the taxable money and its basis, each person's
    tax-deferred money and the tax-free; and the accounts whose tax-deferred money is counted
    with the first person's, their owner being none of the projection's people."""

    taxable: Decimal
    basis: Decimal
    deferred: list[Decimal]
    free: Decimal
    elsewhere: list[str] = field(default_factory=list)


def split(
    held: list[tuple[str, str, str | None, Decimal, Decimal]],
    people: list[str],
    roth: dict[str, float],
) -> Split:
    """What accounts hold, by bucket (S6.5): `held` is each account's id, type, its owner's
    person, the value the projection grows and the cost basis of that value; `people` the
    projection's people's ids; `roth` an employer plan's Roth part, in percent, by account id
    (a blank one none). A tax-deferred account is its owner's when they are one of the people,
    else the first person's, and named for it when it holds tax-deferred money."""
    out = Split(Decimal(0), Decimal(0), [Decimal(0) for _ in people], Decimal(0))
    for account_id, kind, owner, value, cost in held:
        bucket = bucket_of(kind)
        if bucket == "taxable":
            out.taxable += value
            out.basis += cost
            continue
        if bucket == "free":
            out.free += value
            continue
        # An employer plan's Roth part is tax-free money; the rest is tax-deferred (S6.5).
        given = roth.get(account_id) if kind in ROTH_PLANS else None
        part = Decimal(str(given)) / 100 if given is not None else Decimal(0)
        out.free += value * part
        deferred = value * (1 - part)
        if owner not in people and deferred > 0:
            out.elsewhere.append(account_id)
        out.deferred[people.index(owner) if owner in people else 0] += deferred
    return out


def contribution_split(contribution: dict, people: int) -> tuple[float, list[float], float] | None:
    """A year's contribution as its three amounts share it (S6.1.2), each a blank none: the
    taxable money's, each person's tax-deferred money's, and the tax-free's. The tax-deferred
    part is one person's, the one its Whose names (by their place, the first when none is
    given: a save refuses any other, S6.5.1), never split as the money is today. None when
    nothing is contributed."""
    taxable, dfr, free = (float(contribution.get(k) or 0) for k in TYPED)
    total = taxable + dfr + free
    if total <= 0:
        return None
    whose = int(contribution.get("whose") or 0)
    deferred = [dfr / total if i == whose else 0.0 for i in range(people)]
    return taxable / total, deferred, free / total


def plan_buckets(
    taxable: float,
    basis: float,
    deferred: list[float],
    free: float,
    births: list[int],
    inputs: dict,
    figures: dict,
    tables: dict,
    first_year: int,
    years: int,
    waived: frozenset[int] = frozenset(),
) -> engine.Buckets:
    """The model's buckets for a retirement, from what it starts with, its people's birth
    years and the tax tables' RMD figures (`tables`) with the years they waive (`waived`),
    its contributions' three amounts, its
    Draw From order (the one it starts with when none is given), and the two rates of its
    assumptions after its own (S6.3)."""
    return engine.Buckets(
        taxable=taxable,
        basis=basis,
        deferred=deferred,
        free=free,
        order=tuple(inputs.get("drawFrom") or ORDER),
        income_rate=figures["incomeTaxRate"] / 100,
        gains_rate=figures["gainsTaxRate"] / 100,
        periods=[periods(tables, b, first_year, years, waived) for b in births],
        split=contribution_split(inputs.get("contribution") or {}, len(deferred)),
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
            out.append(FieldError(at, "input-unknown"))
        elif not _number(overrides[k], 0, assumptions.RATE_MOST):
            out.append(FieldError(at, "input-tax-rate-invalid"))
    order = inputs.get("drawFrom")
    if order is not None and order not in ORDERS:
        out.append(FieldError("inputs.drawFrom", "draw-from-invalid"))
    roth = inputs.get("rothPart")
    if roth is None:
        return out
    if not isinstance(roth, dict):
        out.append(FieldError("inputs.rothPart", "input-not-group"))
        return out
    for k, v in roth.items():
        if v is not None and not _number(v, 0, 100):
            out.append(FieldError(f"inputs.rothPart.{k}", "input-percent-invalid"))
    return out


def roth_problems(inputs: dict, plans: set[str], kept=()) -> list[FieldError]:
    """A Roth part is an employer plan's it is built on (S6.5): any other account's is refused
    at it, never kept unread. One it holds already (`kept`) stays, as one of an account deleted
    since does (docs/schema.md §6.4: keeps name), read for no account."""
    roth = inputs.get("rothPart")
    if not isinstance(roth, dict):
        return []
    return [
        FieldError(f"inputs.rothPart.{k}", "roth-part-unknown")
        for k in roth
        if k not in plans and k not in kept
    ]
