"""A projection's Mix over Time (requirements S6.4.3): its points, each a date or an age of one
of its people and the mix then, as the model reads them (`points`) and the chart marks them
(`marks`); and the inputs' own refusals, by row (R3.11): their shape (`problems`), then, once
the people's birth years are read, where each falls and their order (`order_problems`). Pure
over data, so the path and its checks are tested without a server; the path itself is the
engine's (`engine.mix_at`)."""

import datetime as dt
import math
from decimal import Decimal

from ..errors import FieldError, not_of_kind
from . import assumptions

MOST = 10  # points a projection's Mix over Time holds at most
FIELD = "inputs.mixOverTime"
# What a point reads beside its mix, by goal: a retirement's age is one of its people's (by
# their place), an education goal's its beneficiary's; a savings target has no people, so its
# points are dates (S6.4.3).
READS = {
    "retirement": {"date", "age", "person"},
    "education": {"date", "age"},
    "savings": {"date"},
}
OTHERS = {"date", "age", "person"}


def rows_of(inputs: dict) -> list[dict]:
    """Its points as saved: none when it has none."""
    return inputs.get("mixOverTime") or []


def when(row: dict, today: dt.date, births: list[int | None]) -> float:
    """A point's time in years from today: a date's, part of a year counting; an age's, the
    year the person reaches it (S6.4.3), whose birth year is given."""
    if "date" in row:
        return (dt.date.fromisoformat(row["date"]) - today).days / 365.25
    born = births[int(row.get("person") or 0)]
    return float(born + int(row["age"]) - today.year)


def points(rows: list[dict], today: dt.date,
           births: list[int | None]) -> list[tuple[float, dict[str, float]]]:  # fmt: skip
    """The points as the model reads them: each one's time and its mix as shares of the
    balance, a blank none, and a class at 0% left out."""
    return [(when(r, today, births), {k: v / 100 for k, v in r["mix"].items() if v}) for r in rows]


def marks(rows: list[dict], today: dt.date, births: list[int | None], names: list[str],
          years: list[int]) -> list[dict]:  # fmt: skip
    """Each point within the chart's years, as the charts mark it (S6.4.3.4): its year and its
    date, or whose age it is; one passed, or past the horizon, is not on them."""
    out = []
    for r in rows:
        if "date" in r:
            year = dt.date.fromisoformat(r["date"]).year
            mark = {"year": year, "date": r["date"]}
        else:
            k = int(r.get("person") or 0)
            year = births[k] + int(r["age"])
            mark = {"year": year, "name": names[k], "age": int(r["age"])}
        if when(r, today, births) >= 0 and years[0] <= year <= years[-1]:
            out.append(mark)
    return out


def _number(v, lo: float, hi: float) -> bool:
    """A number within its bounds: never a string, a yes or no, NaN or an infinity (R3.11)."""
    return (
        not isinstance(v, bool)
        and isinstance(v, int | float)
        and math.isfinite(v)
        and lo <= v <= hi
    )


def _mix(at: str, mix) -> list[FieldError]:
    """A point's mix: a percentage per asset class, a blank none, adding up to 100%: one left
    out adds up to nothing."""
    if mix is None:
        mix = {}
    if not isinstance(mix, dict):
        return [FieldError(f"{at}.mix", "input-not-group")]
    out = []
    for k, v in mix.items():
        if k not in assumptions.CLASS_KEYS:
            out.append(FieldError(f"{at}.mix.{k}", "class-unknown"))
        elif v is not None and not _number(v, 0, 100):
            out.append(FieldError(f"{at}.mix.{k}", "input-percent-invalid"))
    if out:
        return out
    # Added as decimals, so shares such as 33.3, 33.3 and 33.4 make 100 exactly.
    total = sum((Decimal(repr(v)) for v in mix.values() if v is not None), Decimal(0))
    return [] if total == 100 else [FieldError(f"{at}.mix", "mix-total-invalid")]


def _date(at: str, v, today: dt.date) -> list[FieldError]:
    if v in (None, ""):
        return [FieldError(f"{at}.date", "input-required")]
    try:
        if not isinstance(v, str):
            raise ValueError
        d = dt.date.fromisoformat(v)
    except ValueError:
        return [FieldError(f"{at}.date", "date-invalid")]
    if d <= today:
        return [FieldError(f"{at}.date", "date-in-past")]
    if d.year > today.year + 100:
        return [FieldError(f"{at}.date", "date-too-far")]
    return []


def _age(at: str, row: dict, goal, people: int) -> list[FieldError]:
    age = row["age"]
    out = []
    if age in (None, ""):
        out.append(FieldError(f"{at}.age", "input-required"))
    elif not _number(age, 0, 120) or not float(age).is_integer():
        out.append(FieldError(f"{at}.age", "input-age-invalid"))
    if goal == "retirement":
        # Whose age it is, given: never read as the first person's (R3.11).
        who = row.get("person")
        if who is None:
            out.append(FieldError(f"{at}.person", "input-required"))
        elif isinstance(who, bool) or not isinstance(who, int) or not 0 <= who < people:
            out.append(FieldError(f"{at}.person", "person-not-of-projection"))
    return out


def problems(inputs: dict, goal, today: dt.date) -> list[FieldError]:
    """Its points, each of its kind (S6.4.3.3): at most `MOST`, in a list; each a group with a
    date or an age (whose, for a retirement), never both, and its mix; any other field refused
    at it, never kept unread."""
    rows = inputs.get("mixOverTime")
    if rows is None:
        return []
    if not isinstance(rows, list) or len(rows) > MOST:
        return [FieldError(FIELD, "mix-points-invalid", {"most": MOST})]
    reads = READS.get(goal, OTHERS)
    people = inputs.get("people")
    count = max(1, len(people)) if isinstance(people, list) else 1
    out: list[FieldError] = []
    for i, row in enumerate(rows):
        at = f"{FIELD}.{i}"
        if not isinstance(row, dict):
            out.append(FieldError(at, "input-not-group"))
            continue
        keys = set(row) - {"mix"}
        # Another goal's field is not of this one's kind; any other, not a field at all.
        out += not_of_kind({f"{at}.{k}": row[k] for k in sorted(keys & (OTHERS - reads))})
        out += [FieldError(f"{at}.{k}", "input.field-unknown") for k in sorted(keys - OTHERS)]
        given = {"date", "age"} & keys & reads
        if len(given) != 1:
            out.append(FieldError(at, "mix-point-time-invalid"))
        elif "date" in given:
            if "person" in row:
                # A date names no one: whose age is read only beside an age (R3.11).
                out += not_of_kind({f"{at}.person": row["person"]})
            out += _date(at, row["date"], today)
        else:
            out += _age(at, row, goal, count)
        out += _mix(at, row.get("mix"))
    return out


def order_problems(rows: list[dict], today: dt.date, births: list[int | None],
                   unset: dict[int, tuple[str, dict]]) -> list[FieldError]:  # fmt: skip
    """Where each point falls, once the rows are each of their kind and the people's birth
    years read (S6.4.3.3): an age needs its person's birth year (`unset` holds the code and
    values of each person without one, by place) and is one they reach this year or later;
    and each point comes after the one before it."""
    out = []
    last = None
    for i, row in enumerate(rows):
        at = f"{FIELD}.{i}"
        if "age" in row:
            k = int(row.get("person") or 0)
            if births[k] is None:
                out.append(FieldError(f"{at}.age", *unset[k]))
                last = None
                continue
            least = today.year - births[k]
            if row["age"] < least:
                out.append(FieldError(f"{at}.age", "mix-age-below-least", {"least": least}))
                last = None
                continue
        t = when(row, today, births)
        if last is not None and t <= last:
            kind = "date" if "date" in row else "age"
            out.append(FieldError(f"{at}.{kind}", "mix-point-out-of-order", {"at": kind}))
        last = t
    return out
