"""Projections (requirements S6), assumptions (S6.3), the bitcoin models' comparison (S6.3.1),
the Dashboard's Plans card (S6.8) and Settings › Tax Tables (S16.11)."""

import datetime as dt
import json
from collections.abc import Collection
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import false, select

from .. import access, activity, clock, exactjson, ids, projections, questions, words
from ..access import Perms
from ..errors import (
    FieldError,
    Problem,
    not_of_kind,
    refuse,
    refuse_all,
    text_problems,
)
from ..projections import (
    assumptions,
    bitcoin,
    buckets,
    glide,
    modelfigures,
    pastreturns,
    taxtables,
)
from ..store import scoping
from ..store.entities.projections import (
    AssumptionSet,
    ModelFigure,
    Projection,
    ShownProjection,
    TaxFigure,
)
from ..store.entities.users import User
from ..store.sortings import ordered
from . import save
from .conventions import (
    Access,
    ExactRoute,
    Loose,
    Model,
    Money,
    Ratio,
    SaidText,
)
from .deps import Caller, admin, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["projections"])
GOALS = ("retirement", "savings", "education")
MOST = 1e10  # the largest amount a projection is built on or aims at


class ProjectionRow(Model):
    id: str
    name: str
    goal: str
    active: bool
    access: Access
    ownerName: str
    builtOn: dict
    builtOnLabel: str
    headline: SaidText
    status: str | None
    shown: bool
    sharedWith: int
    version: int


class ProjectionDetail(ProjectionRow):
    inputs: dict
    assumptionSet: str  # the name of the set it runs on (S6.3.2.3)
    result: dict
    # The notes under its chart, made from the table: the holdings counted as all gain
    # (S6.5.2), the accounts counted with the first person's RMDs (S6.5.1), and the classes not
    # drawn from past years in every year of the span (S6.4.2.5).
    basisNote: SaidText | None
    rmdNote: SaidText | None
    drawnNote: SaidText | None
    tracking: dict | None
    baselineAt: dt.datetime | None


class NewProjection(Model):
    name: str
    goal: str
    builtOn: Loose
    inputs: Loose = Field(default_factory=dict)


class Activated(Model):
    replaced: list[str]


class Confirm(Model):
    """The questions a step asks first, answered (S13.8.11.5): each `{recordId, code, answer}`."""

    confirmation: list[save.Confirmation] = Field(default_factory=list)


REPLACES = "question.active-replaced"


def _replacing(other: Projection, shared: list[str], goal: str) -> dict:
    """What making another active asks about one it turns off (S6.7.1): the accounts a savings
    target shares with it, or that it is the plan for the same people or beneficiary."""
    return {
        "name": other.name,
        "shared": "yes" if shared else "no",
        "accounts": [words.entry("entry.name", name=x) for x in shared],
        "goal": goal,
    }


class Replaced(Model):
    """An active projection that making another active turns off, and the accounts the two
    share (a savings target's; S6.7.1)."""

    id: str
    name: str
    accounts: list[str]


def _shown(s, user_id: str, projection_id: str) -> bool:
    row = s.get(ShownProjection, (user_id, projection_id))
    return row is not None and not row.deleted


def row(s, c_id: str, p: Projection, held: Perms, result: dict | None = None) -> ProjectionRow:
    result = result or projections.compute(s, p, c_id)
    track = projections.tracking(s, p, c_id)
    owner = s.get(User, p.ownerId)
    return ProjectionRow(
        id=p.id,
        name=p.name,
        goal=p.goal,
        active=p.active,
        access=Access.of(held),
        ownerName=owner.displayName if owner else "",
        builtOn=projections.seen_spec(s, p, c_id),
        builtOnLabel=result["builtOnLabel"],
        headline=projections.headline(result),
        status=track["status"] if track else None,
        shown=held.mine or _shown(s, c_id, p.id),
        sharedWith=len(access.holders_of(s, Projection, p.id)) - 1 if held.shareable else 0,
        version=p.version,
    )


def detail(s, c_id: str, p: Projection, held: Perms) -> ProjectionDetail:
    result = projections.compute(s, p, c_id)
    base = row(s, c_id, p, held, result)
    inputs = json.loads(p.inputs)
    why = "a projection's owner's assumption set"  # pragma: no mutate
    with scoping.as_server(s, why, expire=False) as srv:
        named = assumptions.name_of(srv, p.ownerId, inputs.get("assumptionSetId"))
    return ProjectionDetail(
        **base.model_dump(),
        inputs=inputs,
        assumptionSet=named,
        result=exactjson.marked(result),
        basisNote=projections.basis_note(result),
        rmdNote=projections.rmd_note(result),
        drawnNote=projections.drawn_note(result, p.ownerId == c_id, base.ownerName),
        tracking=exactjson.marked(projections.tracking(s, p, c_id)),
        baselineAt=p.baselineAt,
    )


def _get(s, user_id: str, pid: str, need: str = "read") -> tuple[Projection, Perms]:
    """`need`: *read*, *write*, or a permission's name (which one is active: *configurable*;
    deleting it: *deletable*)."""
    perms = access.perms(s, Projection, pid, user_id)
    p = s.get(Projection, pid) if perms is not None else None
    if p is None:
        raise Problem(404, "resource-not-found")
    want = {"read": None, "write": "writable"}.get(need, need)
    if want is not None and not getattr(perms, want):
        raise Problem(403, "projection-owner-only")
    return p, perms


# What each kind of base reads (S6.1.1).
BUILT_ON = {"accounts": {"ids"}, "portfolio": {"id"}, "typed": {"amount", "allocation"}}
# A retirement's typed amount is three, one per bucket, in place of one, and whose its
# tax-deferred money is (S6.5).
TYPED_BUCKETS = {*buckets.TYPED, "whose"}


def _built_reads(kind, goal) -> set[str]:
    if kind == "typed" and goal == "retirement":
        return TYPED_BUCKETS | {"allocation"}
    return BUILT_ON.get(kind, set())


def _whose(built, inputs: dict) -> list[FieldError]:
    """Whose a retirement's typed tax-deferred money is (S6.5.1): one of its people, by their
    place, the first when none is given."""
    if not isinstance(built, dict) or built.get("kind") != "typed":
        return []
    return _person_at(built, "whose", inputs.get("people"), "builtOn.whose")


def _person_at(given: dict, key: str, people, field: str) -> list[FieldError]:
    """A Whose (S6.5.1): one of a retirement's people by their place, when it is given."""
    if key not in given:
        return []
    who = given[key]
    count = len(people) if isinstance(people, list) else 0
    if isinstance(who, bool) or not isinstance(who, int) or not 0 <= who < max(1, count):
        return [FieldError(field, "person-not-of-projection")]
    return []


def _typed_buckets(built: dict) -> list[FieldError]:
    """A retirement's typed amount, one per bucket (S6.5): each an amount when given, a blank
    none."""
    return [
        FieldError(f"builtOn.{k}", "amount-not-amount")
        for k in buckets.TYPED
        if built.get(k) not in (None, "") and not _amount(built[k])
    ]


def _roth_problems(s, owner_id: str, spec, inputs: dict, errors: list, kept=()) -> list[FieldError]:
    """A Roth part is an employer plan's it is built on (S6.5), as its owner's accounts read:
    one saving it who isn't shared every account sends back the parts they don't see. Read
    once what it is built on is itself accepted."""
    if not isinstance(inputs.get("rothPart"), dict) or any(
        (x.field or "").startswith("builtOn") for x in errors
    ):
        return []
    plans: set[str] = set()
    if isinstance(spec, dict) and spec.get("kind") in ("accounts", "portfolio"):
        why = "a projection's employer plans, for their Roth parts"  # pragma: no mutate
        with scoping.as_server(s, why, expire=False) as srv:
            accounts, _ = projections.accounts_of(srv, owner_id, spec)
        plans = {a.id for a in accounts if a.type in buckets.ROTH_PLANS}
    return buckets.roth_problems(inputs, plans, kept)


def _extra(field: str, others: Collection[str] = ()) -> FieldError:
    """A field the input's kind doesn't read, refused at it, never kept unread (R3.11): one of
    `others`, the fields its other kinds read, as not of the kind chosen; any other as the save
    refuses one its model doesn't know."""
    if field.rsplit(".", 1)[-1] in others:
        return not_of_kind({field: True})[0]
    return FieldError(field, "input.field-unknown")


def _check_set(s, owner_id: str, set_id) -> list[FieldError]:
    """A projection's set (S6.3.2.3): none, which follows its owner's default, or one of its
    owner's sets by id, read as the server, since one who may change it but isn't its owner
    sees none of them and sends back the one it names."""
    if set_id is None:
        return []
    why = "a projection's owner's assumption sets"  # pragma: no mutate
    with scoping.as_server(s, why, expire=False) as srv:
        mine = {r.id for r in assumptions.rows_of(srv, owner_id)}
    if not isinstance(set_id, str) or set_id not in mine:
        return [FieldError("inputs.assumptionSetId", "set-unknown")]
    return []


def _check_span(s, owner_id: str, inputs: dict) -> list[FieldError]:
    """Its own From or To, each a year, against the other its owner's set gives (S6.4.2.5.6),
    read as the server as `_check_set` reads the set."""
    why = "a projection's owner's span of years"  # pragma: no mutate
    with scoping.as_server(s, why, expire=False) as srv:
        figures = assumptions.load(srv, owner_id, inputs.get("assumptionSetId"))
    return [FieldError(f"inputs.overrides.span.{k}", code, values)
            for k, code, values in projections.span_problems(figures, inputs)]  # fmt: skip


def _check(
    s, user_id: str, name, goal, built, inputs, kept=None, kept_people=()
) -> list[FieldError]:
    """`kept`: the beneficiary the projection already names, if any; `kept_people`, the people
    it already names, who stay though the user no longer sees them (R3.14)."""
    errors = []
    if name is not None:
        errors += text_problems("name", "name", str(name), 80)
    if goal is not None and goal not in GOALS:
        errors.append(FieldError("goal", "goal-invalid"))
    if built is not None:
        kind = built.get("kind")
        reads = _built_reads(kind, goal)
        if kind in BUILT_ON:
            # A field its kind doesn't have is refused at it, never kept unread (R3.11).
            errors += [
                _extra(f"builtOn.{k}", set().union(*BUILT_ON.values(), TYPED_BUCKETS))
                for k in sorted(built.keys() - {"kind"} - reads)
            ]
        if kind not in BUILT_ON:
            errors.append(FieldError("builtOn", "built-on-invalid"))
        elif kind == "typed":
            if goal == "retirement":
                errors += _typed_buckets(built) + _whose(built, inputs)
            elif not _amount(built.get("amount")):
                errors.append(FieldError("builtOn.amount", "amount-not-amount"))
            if "allocation" in built and not _mix(built["allocation"]):
                errors.append(FieldError("builtOn.allocation", "allocation-invalid"))
        elif kind == "portfolio":
            try:
                if not isinstance(built.get("id"), str):
                    raise Problem(404, "resource-not-found")
                access.portfolio(s, user_id, built["id"])
            except Problem:
                # A portfolio gone is none named: the field is blank again (R3.11).
                errors.append(FieldError("builtOn", "portfolio-required"))
        else:
            mine = {a.id for a, _ in access.accounts(s, user_id)}
            ids = built.get("ids")
            if (
                not ids
                or not isinstance(ids, list)
                or any(not isinstance(i, str) or i not in mine for i in ids)
            ):
                errors.append(FieldError("builtOn", "accounts-unknown"))
    # The inputs are always a group of figures (Loose), an empty one when none are sent.
    errors += _check_inputs(inputs, goal)
    errors += _check_set(s, user_id, inputs.get("assumptionSetId"))
    who = inputs.get("beneficiary")
    # The one it already names stays, seen by the user or not (R3.14).
    if (goal == "education" or who is not None) and not (who and who == kept):
        errors += _check_beneficiary(s, user_id, who)
    if goal == "education" and inputs.get("firstYear") is None and isinstance(who, dict):
        # Without a first year of school given, their birth date gives it; one not set is
        # refused by name, never stood in for (S6.2.2, R3.11).
        row = projections.person_row(s, who.get("id"))
        if row is not None and row.birthDate is None:
            errors.append(FieldError("inputs.beneficiary", *projections.no_birth_date(row)))
    # What reads the people themselves, once the inputs are each of their kind.
    if goal == "retirement" and not errors:
        errors += _check_people(s, user_id, inputs, kept_people)
    if goal == "education" and not errors:
        errors += _check_school_until(s, inputs)
    if goal == "savings" and not errors:
        errors += _check_saving_until(s, user_id, inputs, kept_people)
    if not errors:
        errors += _check_mix(s, inputs, goal)
    if not errors:
        errors += _check_span(s, user_id, inputs)
    return errors


def _check_mix(s, inputs: dict, goal) -> list[FieldError]:
    """Where its Mix over Time's points fall, once the rest is accepted (S6.4.3.3): an age is
    of one of its people, a retirement's people or an education goal's beneficiary, read live
    with their birth dates, as the model reads them; a savings target's points are dates."""
    rows = glide.rows_of(inputs)
    if not rows:
        return []
    found = []
    if goal == "retirement":
        found = [projections.person_row(s, p["personId"]) for p in inputs["people"]]
    elif goal == "education":
        found = [projections.beneficiary(s, inputs)]
    births = [r.birthDate.year if r.birthDate else None for r in found]
    unset = {i: projections.no_birth_date(r) for i, r in enumerate(found) if r.birthDate is None}
    return glide.order_problems(rows, clock.today(), births, unset)


def _check_people(s, user_id: str, inputs: dict, kept_people=()) -> list[FieldError]:
    """Retirement's people (S6.2.1, S10.10): each a household person the user sees, or one it
    named already; each birth date set, never stood in for (R3.11). Then its horizon and its
    end of saving, which their birth dates place: the horizon at or after retirement, the end
    of saving before it (S6.2.1, S6.1.2)."""
    from .. import people

    errors, rows = [], []
    for i, p in enumerate(inputs.get("people") or []):
        row = projections.person_row(s, p["personId"])
        if row is None:
            # A person gone is no person named: the field is blank again (R3.11).
            errors.append(FieldError(f"inputs.people.{i}.personId", "person-required"))
        elif p["personId"] not in kept_people and not people.readable(s, user_id, row.id):
            errors.append(FieldError(f"inputs.people.{i}.personId", "person-unknown"))  # fmt: skip
        elif gone := people.unchoosable(s, f"inputs.people.{i}.personId", [row.id],
                                        kept_people):  # fmt: skip
            errors += gone
        elif row.birthDate is None:
            errors.append(
                FieldError(f"inputs.people.{i}.birthDate", *projections.no_birth_date(row))
            )
        else:
            rows.append({"birthYear": row.birthDate.year, "retireAge": p.get("retireAge")})
    if errors:
        return errors
    # The household retires when the last of them does (S6.4.2.1); the inputs' check has
    # made each age a whole number, an until's person one of them, its date a date.
    retire = max(r["birthYear"] + int(r["retireAge"]) for r in rows)
    # Its horizon is the youngest's age (S6.2.1), never before the household retires.
    if max(r["birthYear"] for r in rows) + int(inputs["horizonAge"]) < retire:
        errors.append(FieldError("inputs.horizonAge", "input-invalid"))
    until = inputs.get("until")
    if not isinstance(until, dict):
        return errors
    if "age" in until:
        if rows[until["person"]]["birthYear"] + until["age"] > retire:
            errors.append(FieldError("inputs.until.age", "until-too-late"))
    elif dt.date.fromisoformat(until["date"]).year >= retire:
        errors.append(FieldError("inputs.until.date", "until-too-late"))
    return errors


def _check_saving_until(s, user_id: str, inputs: dict, kept_people=()) -> list[FieldError]:
    """A savings target's saving stops by its date, or earlier at a household person's age
    (S6.1.2): one the user sees and may choose, whose birth date is set, reaching it before
    the date; one it named already stays though no longer offered (R3.14)."""
    from .. import people
    from ..store.entities.education import Person

    until = inputs.get("until")
    if not isinstance(until, dict) or "personId" not in until:
        return []
    p = s.get(Person, until["personId"])
    kept = p is not None and p.id in kept_people
    if p is None or not (kept or people.readable(s, user_id, p.id)):
        return [FieldError("inputs.until.personId", "person-unknown")]
    if gone := people.unchoosable(s, "inputs.until.personId", [p.id], kept_people):
        return gone
    if p.birthDate is None:
        # An age is reached in a year only a birth date gives; nothing stands in (R3.11).
        return [
            FieldError("inputs.until.personId", "date-or-birth-date-required", {"name": p.name})
        ]
    # The target date is a date by now: the inputs' check refuses one that isn't.
    if p.birthDate.year + until["age"] > dt.date.fromisoformat(inputs["date"]).year:
        return [FieldError("inputs.until.age", "until-after-target")]
    return []


def _check_school_until(s, inputs: dict) -> list[FieldError]:
    """An education goal's contributions end when school starts, or earlier (S6.1.2): at an
    age of the beneficiary's before the age school starts, or on a date before its Sep 1."""
    until = inputs.get("until")
    if not isinstance(until, dict):
        return []
    year = clock.today().year
    school = projections.education_school(s, inputs, year)
    # An age or a date, each of its kind: the inputs' check refuses any other.
    if "age" in until:
        if school["birthDate"] is None:
            # An age is reached in a year only a birth date gives; nothing stands in (R3.11).
            return [
                FieldError(
                    "inputs.until.age", "date-required-without-birth-date", {"name": school["name"]}
                )
            ]
        if until["age"] >= int(inputs["startAge"]):
            return [FieldError("inputs.until.age", "until-after-school")]
    elif dt.date.fromisoformat(until["date"]) >= dt.date(school["firstYear"], 9, 1):
        return [FieldError("inputs.until.date", "until-after-school")]
    return []


def _check_beneficiary(s, user_id: str, who) -> list[FieldError]:
    """An education goal is for a person the user can see (S6.2.2, S10.10): a person, never
    a user, whose own person may be private or a linked server's."""
    from .. import people
    from ..store.entities.education import Person

    bad = [FieldError("inputs.beneficiary", "beneficiary-required")]
    if not isinstance(who, dict) or who.get("kind") != "person":
        return bad
    ident = who.get("id")
    p = s.get(Person, ident) if isinstance(ident, str) else None
    if p is None or not people.readable(s, user_id, p.id):
        return bad
    # Asked only of one named anew: the one it names already stays (R3.14).
    return people.unchoosable(s, "inputs.beneficiary", [p.id])


def _number(v, lo: float, hi: float) -> bool:
    """A number within its bounds: never a string, a yes or no, NaN or an infinity (R3.11)."""
    return not isinstance(v, bool) and isinstance(v, int | float) and lo <= v <= hi


def _amount(v) -> bool:
    """A typed amount: a number, or one spelled as a decimal string as money is (R1.9), of 0
    or more within its bound."""
    if isinstance(v, str):
        try:
            v = float(Decimal(v))
        except InvalidOperation:
            return False
    return _number(v, 0, MOST)


def _mix(mix) -> bool:
    """A typed amount's own mix (S6.4.2.2): each asset class's share from 0 to 100, adding up
    to more than nothing, so no share is negative and levers another."""
    return (
        isinstance(mix, dict)
        and all(k in assumptions.CLASS_KEYS and _number(v, 0, 100) for k, v in mix.items())
        and sum(mix.values()) > 0
    )


# The figures each goal's model reads with nothing standing in for them: a blank, missing or
# null, is refused at its field, never read as 0 or a default (R3.11).
READS = {
    "retirement": ("contribution.growth", "horizonAge", "fees"),
    "savings": ("target", "monthly", "fees"),
    "education": ("monthly", "fees"),
}


def _num(
    inputs: dict,
    path: str,
    lo: float,
    hi: float,
    errors: list,
    code: str,
    required=False,
    asked=False,
) -> None:
    """The figure at `path`, a number within its bounds when given. `required`: the model
    reads it as it is (no default stands in for a blank), so a blank is refused too. `asked`:
    its goal's model reads it, so it is refused missing as well."""
    v: Any = inputs
    there = True
    for part in path.split("."):
        if isinstance(v, list) and part.isdigit() and int(part) < len(v):
            v = v[int(part)]
        elif isinstance(v, dict) and part in v:
            v = v[part]
        else:
            v, there = None, False
    if (v is None or v == "") and ((there and required) or asked):
        # A missing value's one problem (R3.11), a blank's as one left out.
        errors.append(FieldError(f"inputs.{path}", "input-required"))
    elif v is not None and not _number(v, lo, hi):
        errors.append(FieldError(f"inputs.{path}", code))


def _shape(inputs: dict, e: list) -> bool:
    """The parts the model reads into are each of their kind: a group of figures an object, a
    list a list of objects. False when one isn't, and the figures in it aren't read."""
    for key in ("contribution", "withdrawal", "overrides"):
        # No withdrawal is the 4% rule (S6.2.1); no other group may be blank.
        if (
            key in inputs
            and not isinstance(inputs[key], dict)
            and (key != "withdrawal" or inputs[key] is not None)
        ):
            e.append(FieldError(f"inputs.{key}", "input-not-group"))
    for key in ("people", "income"):
        items = inputs.get(key)
        for i, item in enumerate(items if isinstance(items, list) else []):
            if not isinstance(item, dict):
                e.append(FieldError(f"inputs.{key}.{i}", "input-not-group"))
    return not e


def _check_overrides(overrides: dict, e: list) -> None:
    """A projection's own figures in place of the owner's assumptions (S6.3), each as the
    assumptions check theirs."""
    for k, v in overrides.items():
        at = f"inputs.overrides.{k}"
        if k in assumptions.RATES:
            continue  # a retirement's tax rates, which `buckets.problems` checks (S6.5)
        if k == "inflation":
            if not _number(v, 0, 20):
                e.append(FieldError(at, "input-rate-invalid"))
        elif k == "drawReturns":
            # A blank follows the set: sent as none at all (S6.3).
            if v not in assumptions.DRAW_KEYS:
                e.append(FieldError(at, "draw-returns-invalid"))
        elif k == "span":
            if not isinstance(v, dict):
                e.append(FieldError(at, "span-invalid"))
                continue
            e += [FieldError(f"{at}.{name}", "figure-unknown")
                  for name in sorted(v.keys() - set(assumptions.SPAN_KEYS))]  # fmt: skip
            e += [FieldError(f"{at}.{name}", "span-year-invalid", {"first": pastreturns.FIRST})
                  for name in assumptions.SPAN_KEYS
                  if name in v and not assumptions.whole_year(v[name])]  # fmt: skip
        elif k != "classes":
            e.append(FieldError(at, "input-unknown"))
        elif not isinstance(v, dict):
            e.append(FieldError(at, "input-not-group"))
        else:
            for cls, figures in v.items():
                where = f"{at}.{cls}"
                if cls not in assumptions.CLASS_KEYS or not isinstance(figures, dict):
                    e.append(FieldError(where, "class-unknown"))
                    continue
                for name, (lo, hi, code) in {
                    "return": (-50, 100, "input-return-invalid"),
                    "volatility": (0, 200, "input-volatility-invalid"),
                }.items():
                    if name in figures and not _number(figures[name], lo, hi):
                        e.append(FieldError(f"{where}.{name}", code))
                for name in figures.keys() - {"return", "volatility"}:
                    e.append(FieldError(f"{where}.{name}", "figure-unknown"))


def _check_until(inputs: dict, goal, people: list, e: list) -> None:
    """When contributions end (S6.1.2): by default at retirement, school's start or the target
    date; or earlier, at an age (one of retirement's people, an education goal's beneficiary,
    or for a savings target a household person named by `personId`) or on a date. Never after
    the default."""
    until = inputs.get("until")
    at = "inputs.until"
    if until is None:
        return
    keys = {"age", "date"} & set(until) if isinstance(until, dict) else set()
    allowed = {
        "retirement": {"age", "person", "date"},
        "savings": {"age", "personId", "date"},
    }.get(goal, {"age", "date"})
    if len(keys) != 1 or set(until) - allowed:
        e.append(FieldError(at, "until-invalid"))
        return
    if "date" in until:
        # A date names no one: whose age is read only beside an age (R3.11).
        e += [_extra(f"{at}.{k}", allowed) for k in sorted(set(until) - {"date"})]
    year = clock.today().year
    if "age" in until:
        age = until["age"]
        if not _number(age, 0, 120) or not isinstance(age, int):
            e.append(FieldError(f"{at}.age", "input-age-invalid"))
            return
        if goal == "savings" and not isinstance(until.get("personId"), str):
            e.append(FieldError(f"{at}.personId", "person-required"))
            return
        if goal != "retirement":
            return
        who = until.get("person")
        if isinstance(who, bool) or not isinstance(who, int) or not 0 <= who < max(1, len(people)):
            e.append(FieldError(f"{at}.person", "person-not-of-projection"))
            return
        return
    try:
        if not isinstance(until["date"], str):
            raise ValueError
        when = dt.date.fromisoformat(until["date"])
    except ValueError:
        e.append(FieldError(f"{at}.date", "date-invalid"))
        return
    if when <= clock.today():
        e.append(FieldError(f"{at}.date", "date-in-past"))
    elif goal == "savings" and isinstance(inputs.get("date"), str):
        try:
            target = dt.date.fromisoformat(inputs["date"])
        except ValueError:
            return
        if when >= target:
            e.append(FieldError(f"{at}.date", "until-after-target"))
    if when.year > year + 100:
        e.append(FieldError(f"{at}.date", "date-too-far"))


# What each rule of withdrawal reads beside its name (S6.2.1).
WITHDRAWALS = {"fourPercent": set(), "fixed": {"amount"}, "percent": {"percent"}}

# What each goal type reads of its inputs (S6.1, S6.2, S6.3): any other key is refused, as the
# API's models refuse a field they don't know, never kept unread.
COMMON = {"fees", "bitcoinModel", "overrides", "runs", "until", "assumptionSetId", "mixOverTime"}
KEYS = {
    "retirement": COMMON | {"people", "contribution", "withdrawal", "income", "horizonAge",
                            "drawFrom", "rothPart"},
    "savings": COMMON | {"target", "date", "monthly"},
    "education": COMMON | {"beneficiary", "firstYear", "startAge", "schoolYears", "costBasis",
                           "cost", "monthly"},
}  # fmt: skip


def _check_inputs(inputs: dict, goal=None) -> list[FieldError]:
    unread = [k for k in inputs if goal in KEYS and k not in KEYS[goal]]
    extra = [_extra(f"inputs.{k}", set().union(*KEYS.values())) for k in unread]
    # Refused whole: what an unread key holds isn't judged too.
    inputs = {k: v for k, v in inputs.items() if k not in unread}
    e: list[FieldError] = []
    if not _shape(inputs, e):
        return extra + e
    reads = READS.get(goal, ())
    # A retirement's contributions are three amounts, a blank none, the one growth they share
    # (S6.1.2) and whose the tax-deferred one is (S6.5.1); no other figure is read.
    contribution = inputs.get("contribution")
    if isinstance(contribution, dict):
        given = contribution.keys() - {*buckets.TYPED, "growth", "whose"}
        e += [_extra(f"inputs.contribution.{k}") for k in sorted(given)]
        e += _person_at(contribution, "whose", inputs.get("people"), "inputs.contribution.whose")
    for k in buckets.TYPED:
        _num(inputs, f"contribution.{k}", 0, 10_000_000, e, "input-negative")
    for path, lo, hi, code in (
        ("contribution.growth", -20, 50, "input-growth-invalid"),
        ("monthly", 0, 1_000_000, "input-negative"),
        ("horizonAge", 60, 120, "input-horizon-invalid"),
        ("fees", 0, 5, "input-fees-invalid"),
    ):
        _num(inputs, path, lo, hi, e, code, asked=path in reads)
    _num(inputs, "target", 0, MOST, e, "input-negative", asked="target" in reads)
    # An education goal's school is the age it starts, its years and the cost of a year, each
    # given (S6.2.2): one left out is refused, never read as 18, 4 or the public average.
    school = goal == "education"
    _num(inputs, "startAge", 3, 40, e, "input-start-age-invalid", asked=school)
    _num(inputs, "schoolYears", 1, 12, e, "input-school-years-invalid", asked=school)
    basis = inputs.get("costBasis")
    if school and basis in (None, ""):
        e.append(FieldError("inputs.costBasis", "input-required"))
    elif basis is not None and basis not in ("public", "private", "typed"):
        e.append(FieldError("inputs.costBasis", "input-source-invalid"))
    if basis in ("public", "private") and "cost" in inputs:
        # A shipped average reads no typed cost (R3.11).
        e.append(_extra("inputs.cost", {"cost"}))
    else:
        _num(inputs, "cost", 0, 1_000_000, e, "input-negative", asked=basis == "typed")
    # People that aren't a list are refused whole below, nothing in them read; each in a list
    # is a group (`_shape`).
    listed = inputs["people"] if isinstance(inputs.get("people"), list) else []
    for i, person in enumerate(listed):
        # Each person's retirement age is read as given: a blank is refused, never read as 65
        # (R3.11); the field's default link fills that in. More than a couple is refused whole.
        _num(inputs, f"people.{i}.retireAge", 30, 90, e, "input-retire-age-invalid",
             asked=goal == "retirement" and len(listed) <= 2)  # fmt: skip
        age = person.get("retireAge")
        if isinstance(age, float) and 30 <= age <= 90 and not age.is_integer():
            e.append(FieldError(f"inputs.people.{i}.retireAge", "input-not-whole"))  # fmt: skip
    _num(inputs, "runs", 100, 5000, e, "input-runs-invalid", required=True)
    if goal == "savings" and not inputs.get("date"):
        e.append(FieldError("inputs.date", "date-required"))
    elif inputs.get("date"):
        try:
            if not isinstance(inputs["date"], str):
                raise ValueError
            when = dt.date.fromisoformat(inputs["date"])
            if when <= clock.today():
                e.append(FieldError("inputs.date", "date-in-past"))
            elif when.year > clock.today().year + 100:
                e.append(FieldError("inputs.date", "date-too-far"))
        except ValueError:
            e.append(FieldError("inputs.date", "date-invalid"))
    # The years a projection runs are bounded: a birth date within the last 120 years, a date
    # or first year of school within the next 100 (S6.4).
    year = clock.today().year
    people = inputs.get("people") or []
    # Who retires is given: one person or a couple, each with their own birth date and
    # retirement age; none listed is refused, never read as the owner retiring at 65 (R3.11).
    if not isinstance(people, list) or len(people) > 2 or (goal == "retirement" and not people):
        e.append(FieldError("inputs.people", "people-invalid"))
        people = []
    # Each names a household person, whose name and birth date are read from them, never
    # copied here (S6.2.1, S10.10): only who and their retirement age are kept.
    for i, p in enumerate(people):
        if set(p) - {"personId", "retireAge"}:
            e.append(FieldError(f"inputs.people.{i}", "input-retirement-invalid"))  # fmt: skip
        elif not isinstance(p.get("personId"), str):
            e.append(FieldError(f"inputs.people.{i}.personId", "person-required"))
    named = [p.get("personId") for p in people]
    if len(named) == 2 and named[0] == named[1] and isinstance(named[0], str):
        e.append(FieldError("inputs.people.1.personId", "person-repeated"))  # fmt: skip
    _num(inputs, "firstYear", year - 1, year + 100, e, "input-year-invalid")
    income = inputs.get("income") or []
    if not isinstance(income, list) or len(income) > 10:
        e.append(FieldError("inputs.income", "income-too-many"))
    else:
        # Whose age an income starts at: one of the people, the owner when none are listed.
        whose = max(1, len(people))
        for i, item in enumerate(income):
            at = f"income.{i}"
            # Whose it is, the age it starts at, its amount a month and whether it rises with
            # inflation are each given (S6.2.1): one left out is refused, never read as a
            # default (R3.11).
            _num(inputs, f"{at}.person", 0, whose - 1, e, "input-person-invalid", asked=True)
            _num(inputs, f"{at}.fromAge", 0, 120, e, "input-age-invalid", asked=True)
            _num(inputs, f"{at}.monthly", 0, 1_000_000, e, "input-negative", asked=True)
            # The share of it taxed at the income rate (S6.5.2), given: never read as all of it.
            _num(inputs, f"{at}.taxed", 0, 100, e, "input-percent-invalid", asked=True)
            if item.get("inflates") is None:
                e.append(FieldError(f"inputs.{at}.inflates", "input-required"))
            elif not isinstance(item["inflates"], bool):
                e.append(FieldError(f"inputs.{at}.inflates", "input-flag-invalid"))
            if not isinstance(item.get("label", ""), str):
                e.append(FieldError(f"inputs.{at}.label", "input-text-invalid"))
    # No withdrawal is the 4% rule (S6.2.1). One given is its rule and what that rule reads,
    # each given, never read as the 4% rule or as 4%; any other figure is refused (R3.11).
    withdrawal = inputs.get("withdrawal")
    if withdrawal is not None:
        w = withdrawal.get("method")
        if w in (None, ""):
            e.append(FieldError("inputs.withdrawal.method", "input-required"))
        elif w not in WITHDRAWALS:
            e.append(FieldError("inputs.withdrawal.method", "input-rule-invalid"))
        else:
            e += [_extra(f"inputs.withdrawal.{k}", set().union(*WITHDRAWALS.values()))
                  for k in sorted(withdrawal.keys() - {"method"} - WITHDRAWALS[w])]  # fmt: skip
        if w == "fixed":
            _num(inputs, "withdrawal.amount", 0, 10_000_000, e, "input-negative", asked=True)
        elif w == "percent":
            _num(inputs, "withdrawal.percent", 0, 100, e, "input-percent-invalid", asked=True)
    _check_overrides(inputs.get("overrides") or {}, e)
    e += buckets.problems(inputs, goal)
    e += glide.problems(inputs, goal, clock.today())
    _check_until(inputs, goal, people, e)
    if inputs.get("bitcoinModel") not in (None, "", *(m for m, _ in assumptions.BITCOIN_MODELS)):
        e.append(FieldError("inputs.bitcoinModel", "input-model-invalid"))
    return extra + e


@router.get("/projections", response_model=list[ProjectionRow])
def list_projections(request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        return [row(s, c.id, p, held) for p, held in projections.visible(s, c.id)]


@router.get("/projections/{projection_id}", response_model=ProjectionDetail)
def get_projection(projection_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        p, held = _get(s, c.id, projection_id)
        return detail(s, c.id, p, held)


@router.get("/projections/{projection_id}/replaces", response_model=list[Replaced])
def replaces(projection_id: str, request: Request, c: Caller = Depends(caller)):
    """What making it active turns off, for the dialog to ask about first (S6.7.1)."""
    with server(request).db.read(user=c.id) as s:
        p, _ = _get(s, c.id, projection_id, "configurable")
        return [
            Replaced(id=o.id, name=o.name, accounts=shared)
            for o, shared in projections.replaces(s, c.id, p)
        ]


@router.post("/projections/{projection_id}/activate", response_model=Activated)
def activate(
    projection_id: str,
    request: Request,
    body: Confirm | None = None,
    c: Caller = Depends(caller),
):
    """At most one active per subject (S6.7.1): those it replaces go back to being scenarios,
    each asked about first as a question (S13.8.11.5) and turned off only once confirmed. Its
    median path and 10th–90th band as of today become its baseline (S6.7.2)."""
    given = save.answered(body.confirmation if body else [])
    with server(request).db.tx(user=c.id) as s:
        p, _ = _get(s, c.id, projection_id, "configurable")
        others = projections.replaces(s, c.id, p)
        asks = [
            questions.asked(o.id, REPLACES, _replacing(o, shared, p.goal))
            for o, shared in others
            if questions.answer(given, o.id, REPLACES) is None
        ]
        if asks:
            raise Problem(409, "confirmation-needed", {"of": "projection"}, extra={"confirm": asks})
        replaced = []
        for other, _shared in others:
            other.active, other.baseline, other.baselineAt = False, None, None
            replaced.append(other.name)
        result = projections.compute(s, p, c.id)
        # Nothing to follow while it can't be worked out: each reason at its field (R3.11).
        refuse_all([FieldError(x["field"], x["code"], x["values"])
                    for x in result.get("unready", [])])  # fmt: skip
        p.active = True
        p.baseline = exactjson.dumps(projections.make_baseline(result))
        p.baselineAt = clock.now()
        activity.record(
            s,
            "projection.activated",
            actor=c.id,
            subject_kind="projection",
            subject_id=p.id,
            owner=p.ownerId,
        )
    return Activated(replaced=replaced)


@router.post("/projections/{projection_id}/deactivate", status_code=204)
def deactivate(projection_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.tx(user=c.id) as s:
        p, _ = _get(s, c.id, projection_id, "configurable")
        p.active, p.baseline, p.baselineAt = False, None, None
    return Response(status_code=204)


class ProjectionRecord(NewProjection):
    """A projection as a draft saves it (S6.6): its goal chosen when it is made. An active
    one's new inputs become its baseline only when `rebaseline` asks it (S6.7.4); it is an
    instruction, never kept."""

    rebaseline: bool = False


def _projection_create(ctx, record_id: str, body: ProjectionRecord) -> None:
    """It starts as a scenario; making it active is a step of its own (S6.7)."""
    s, c = ctx.s, ctx.caller
    errors = _check(s, c.id, body.name, body.goal, body.builtOn, body.inputs)
    refuse_all(errors + _roth_problems(s, c.id, body.builtOn, body.inputs, errors))
    p = Projection(
        id=record_id,
        ownerId=c.id,
        name=body.name.strip(),
        goal=body.goal,
        builtOn=exactjson.dumps(body.builtOn),
        inputs=exactjson.dumps(body.inputs),
    )
    s.add(p)
    s.flush()
    activity.record(s, "projection.created", actor=c.id, subject_kind="projection",
                    subject_id=p.id, owner=c.id)  # fmt: skip


def _projection_current(ctx, p: Projection) -> dict:
    return {"name": p.name, "goal": p.goal, "builtOn": json.loads(p.builtOn),
            "inputs": json.loads(p.inputs), "rebaseline": False}  # fmt: skip


def _unseen(s, user_id: str, p: Projection, built) -> list[str]:
    """The accounts it is built on that one saving `built` isn't shared, its owner too: they
    neither see nor choose them, and they stay as they were (S6.1)."""
    old = json.loads(p.builtOn)
    if (
        old.get("kind") != "accounts"
        or not isinstance(built, dict)
        or built.get("kind") != "accounts"
        or not isinstance(built.get("ids"), list)
    ):
        return []
    seen = {a.id for a, _ in access.accounts(s, user_id)}
    return [i for i in old["ids"] if i not in seen]


def _projection_update(ctx, p: Projection, body: ProjectionRecord) -> None:
    s, c = ctx.s, ctx.caller
    if body.goal != p.goal:
        raise refuse("goal", "goal-fixed")
    before = json.loads(p.inputs)
    kept = before.get("beneficiary")
    kept_people = [x.get("personId") for x in before.get("people") or [] if isinstance(x, dict)]
    if isinstance(until := before.get("until"), dict) and "personId" in until:
        kept_people.append(until["personId"])
    built, unseen = body.builtOn, _unseen(s, c.id, p, body.builtOn)
    seen, stored = projections.seen_spec(s, p, c.id), json.loads(p.builtOn)
    if seen.get("kind") == "portfolio" and "id" not in seen and body.builtOn in (seen, stored):
        # A portfolio not shared with a writer is sent them without its id; sent back so, or
        # left as it is, it stays, never refused as one they didn't choose (S6.1).
        built, body.builtOn = None, stored
    elif unseen:
        # What they chose is checked, a blank refused; those they aren't shared are added back
        # as they were. What they see of it unchanged, it stays as it is, checked when saved.
        old = json.loads(p.builtOn)
        chosen = [i for i in built["ids"] if i not in unseen]
        if set(chosen) == {i for i in old["ids"] if i not in unseen}:
            built, body.builtOn = None, old
        else:
            built = {**built, "ids": chosen}
            body.builtOn = {**body.builtOn, "ids": [*chosen, *unseen]}
    errors = _check(s, p.ownerId, body.name, p.goal, built, body.inputs, kept, kept_people)
    kept_roth = before.get("rothPart") if isinstance(before.get("rothPart"), dict) else {}
    refuse_all(errors + _roth_problems(s, p.ownerId, body.builtOn, body.inputs, errors, kept_roth))
    current = _projection_current(ctx, p)
    fields = [f for f in ("name", "builtOn", "inputs") if getattr(body, f) != current[f]]
    p.name = body.name.strip()
    p.builtOn = exactjson.dumps(body.builtOn)
    p.inputs = exactjson.dumps(body.inputs)
    if p.active and body.rebaseline:
        s.flush()
        p.baseline = exactjson.dumps(projections.make_baseline(projections.compute(s, p, c.id)))
        p.baselineAt = clock.now()
        fields.append("baseline")
    if fields:
        activity.record(s, "projection.updated", actor=c.id, subject_kind="projection",
                        subject_id=p.id, owner=p.ownerId, detail={"fields": fields})  # fmt: skip


def _projection_delete(ctx, p: Projection) -> None:
    s, c = ctx.s, ctx.caller
    _get(s, c.id, p.id, "deletable")
    p.mark_deleted(c.id)
    activity.record(s, "projection.deleted", actor=c.id, subject_kind="projection",
                    subject_id=p.id, owner=c.id)  # fmt: skip


def _projection_read(ctx, record_id: str) -> ProjectionDetail:
    p, held = _get(ctx.s, ctx.caller.id, record_id)
    return detail(ctx.s, ctx.caller.id, p, held)


save.register(
    save.Kind(
        prefix="Prjct",
        entity=Projection,
        fields=ProjectionRecord,
        create=_projection_create,
        editable=lambda ctx, record_id: _get(ctx.s, ctx.caller.id, record_id, "write")[0],
        current=_projection_current,
        update=_projection_update,
        delete=_projection_delete,
        read=_projection_read,
    )
)


# ---------- the Dashboard's Plans card (S6.8.1) ----------


class Plan(Model):
    id: str
    name: str
    goal: str
    status: str | None
    headline: SaidText
    actual: list[tuple[str, Money]]  # exact, as the tracking is (S6.9)
    baseline: list[tuple[str, Money]]
    sharedBy: str | None
    builtOn: dict


@router.get("/dashboard/plans", response_model=list[Plan])
def plans(request: Request, c: Caller = Depends(caller)):
    out = []
    with server(request).db.read(user=c.id) as s:
        for p, held in projections.visible(s, c.id):
            if not p.active or (not held.mine and not _shown(s, c.id, p.id)):
                continue
            result = projections.compute(s, p, c.id)
            track = projections.tracking(s, p, c.id) or {}
            owner = s.get(User, p.ownerId)
            out.append(
                Plan(
                    id=p.id,
                    name=p.name,
                    goal=p.goal,
                    status=track.get("status"),
                    headline=projections.headline(result),
                    actual=track.get("points", []),
                    baseline=[(d, mid) for d, _, mid, _ in track.get("band", [])],
                    sharedBy=None if held.mine else owner.displayName,
                    builtOn=projections.seen_spec(s, p, c.id),
                )
            )
    return out


# ---------- assumptions (S6.3) ----------


class SetView(Model):
    """One of a user's assumption sets (S6.3.2): no id for the one they started with, until
    their first save makes it."""

    name: str
    isDefault: bool
    figures: dict
    id: str | None = None
    version: int = 0
    # The user's projections that name it, which follow the default once it is deleted.
    usedBy: list[str] = Field(default_factory=list)


class AssumptionsView(Model):
    sets: list[SetView]  # by name, the default among them
    classes: list[tuple[str, str]]
    bitcoinModels: list[tuple[str, str]]
    # How a run draws its returns, and the years of past returns shipped (S6.4.2.5).
    draws: list[tuple[str, str]]
    pastFirst: int
    pastLast: int


def _naming(s, user_id: str) -> dict[str, list[str]]:
    """Each of the user's sets by id, the names of their projections that name it (S6.3.2.3)."""
    out: dict[str, list[str]] = {}
    q = select(Projection).where(Projection.ownerId == user_id, Projection.deleted == false())
    for p in s.scalars(ordered(q, "default")):
        set_id = json.loads(p.inputs).get("assumptionSetId")
        if set_id:
            out.setdefault(set_id, []).append(p.name)
    return {k: sorted(v) for k, v in out.items()}


def assumptions_view(s, user_id: str) -> AssumptionsView:
    rows = assumptions.rows_of(s, user_id)
    naming = _naming(s, user_id)
    first = SetView(name=assumptions.FIRST, isDefault=True, figures=assumptions.defaults())
    sets = [
        SetView(
            id=r.id,
            name=r.name,
            isDefault=r.isDefault,
            figures=json.loads(r.figures),
            version=r.version,
            usedBy=naming.get(r.id, []),
        )
        for r in rows
    ] or [first]
    return AssumptionsView(
        sets=sets,
        classes=[(k, label) for k, label, _, _ in assumptions.CLASSES],
        bitcoinModels=assumptions.BITCOIN_MODELS,
        draws=assumptions.DRAWS,
        pastFirst=pastreturns.FIRST,
        pastLast=pastreturns.LAST,
    )


@router.get("/assumptions", response_model=AssumptionsView)
def get_assumptions(request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        return assumptions_view(s, c.id)


class AssumptionsRecord(Model):
    """One of a user's assumption sets as a draft saves it (S6.3, S6.3.2): its name, whether it
    is their default, and every figure, checked together."""

    name: str
    isDefault: bool = False
    figures: Loose


def _figures_check(figures: dict) -> None:
    """Every figure of a set, checked together, refused at the first (S6.3, R3.11)."""
    problems = [FieldError(f"figures.{f}", code) for f, code in assumptions.check(figures)]
    # Its Draw Returns and Span of Years, each by its code (S6.4.2.5.6).
    problems += [FieldError(f"figures.{f}", code, values)
                 for f, code, values in assumptions.draw_problems(figures)]  # fmt: skip
    if problems:
        refuse_all(problems)


def _assumptions_check(s, user_id: str, body: AssumptionsRecord, record_id: str) -> None:
    """A set's name, the user's own and never blank (S6.3.2.4); then its figures."""
    name = body.name.strip()
    if not name:
        raise refuse("name", "name-required")
    if any(r.name == name and r.id != record_id for r in assumptions.rows_of(s, user_id)):
        raise refuse("name", "name-taken")
    _figures_check(body.figures)


def _make_default(s, user_id: str, row: AssumptionSet) -> None:
    """`row` the user's default, in place of the one that was (S6.3.2.2)."""
    for r in assumptions.rows_of(s, user_id):
        if r.isDefault and r is not row:
            r.isDefault = False
    s.flush()
    row.isDefault = True


def _assumptions_create(ctx, record_id: str, body: AssumptionsRecord) -> None:
    """A set saved for the first time: the one they started with, or a new one (New Set…), a
    copy of the set shown. One not their default made while they have saved none makes the one
    they started with too, as it stands, so they keep a default (S6.3.2)."""
    s, c = ctx.s, ctx.caller
    _assumptions_check(s, c.id, body, record_id)
    if not assumptions.rows_of(s, c.id) and not body.isDefault:
        if body.name.strip() == assumptions.FIRST:
            raise refuse("name", "name-taken")
        first = AssumptionSet(
            id=ids.new_id("Asmpt"),
            ownerId=c.id,
            name=assumptions.FIRST,
            isDefault=True,
            figures=json.dumps(assumptions.defaults(), sort_keys=True),
        )
        s.add(first)
    row = AssumptionSet(
        id=record_id,
        ownerId=c.id,
        name=body.name.strip(),
        figures=json.dumps(body.figures, sort_keys=True),
    )
    s.add(row)
    s.flush()
    if body.isDefault:
        _make_default(s, c.id, row)
    activity.record(s, "profile.assumptions", actor=c.id, owner=c.id)


def _assumptions_editable(ctx, record_id: str) -> AssumptionSet:
    row = ctx.s.get(AssumptionSet, record_id)
    if row is None or row.deleted or row.ownerId != ctx.caller.id:
        raise Problem(404, "resource-not-found")
    return row


def _assumptions_update(ctx, row: AssumptionSet, body: AssumptionsRecord) -> None:
    s, c = ctx.s, ctx.caller
    _assumptions_check(s, c.id, body, row.id)
    if row.isDefault and not body.isDefault:
        raise refuse("isDefault", "default-kept", 409)
    row.name = body.name.strip()
    row.figures = json.dumps(body.figures, sort_keys=True)
    if body.isDefault and not row.isDefault:
        _make_default(s, c.id, row)
    activity.record(s, "profile.assumptions", actor=c.id, owner=c.id)


def _assumptions_delete(ctx, row: AssumptionSet) -> None:
    """Never the default; asked first while projections name it, which then follow the
    default (S6.3.2.3)."""
    s, c = ctx.s, ctx.caller
    if row.isDefault:
        raise refuse(None, "default-set-delete-refused", 409)
    q = select(Projection).where(Projection.ownerId == c.id, Projection.deleted == false())
    using = [
        p
        for p in s.scalars(ordered(q, "default"))
        if json.loads(p.inputs).get("assumptionSetId") == row.id
    ]
    if using:
        ctx.ask(
            "question.set-deleted",
            set=row.name,
            n=len(using),
            names=[words.entry("entry.name", name=x) for x in sorted(p.name for p in using)],
            default=assumptions.name_of(s, c.id),
        )
        for p in using:
            inputs = json.loads(p.inputs)
            inputs.pop("assumptionSetId")
            p.inputs = exactjson.dumps(inputs)
    row.mark_deleted(c.id)
    activity.record(s, "profile.assumptions", actor=c.id, owner=c.id)


save.register(
    save.Kind(
        prefix="Asmpt",
        entity=AssumptionSet,
        fields=AssumptionsRecord,
        create=_assumptions_create,
        editable=_assumptions_editable,
        current=lambda ctx, row: {
            "name": row.name,
            "isDefault": row.isDefault,
            "figures": json.loads(row.figures or "{}"),
        },
        update=_assumptions_update,
        delete=_assumptions_delete,
        # The set saved, as the view lists it.
        read=lambda ctx, record_id: next(
            x for x in assumptions_view(ctx.s, ctx.caller.id).sets if x.id == record_id
        ),
    )
)


class ModelRow(Model):
    model: str
    path: list[tuple[int, int]]
    at: dict[int, int | None]  # none after a target's year (S6.3.1.6)
    record: str


class ModelsView(Model):
    price: Ratio | None
    rows: list[ModelRow]
    # Bitcoin's stored daily closes, oldest first, drawn behind the paths (S6.3.1.1).
    history: list[tuple[dt.date, Ratio]]


@router.get("/bitcoin-models", response_model=ModelsView)
def bitcoin_models(request: Request, c: Caller = Depends(caller)):
    """Compare models: each one's median path from today's price and its figures for 2030,
    2035 and 2045, with the price history behind them; with no price, none (S6.3.1.5)."""
    with server(request).db.read(user=c.id) as s:
        price = projections.btc_price(s)
        rows = (
            bitcoin.compare(modelfigures.figures(s), float(price), clock.today())
            if price is not None
            else []
        )
        history = projections.btc_history(s)
    return ModelsView(price=price, rows=[ModelRow(**r) for r in rows], history=history)


# ---------- Settings › Tax Tables (S16.11) ----------


class TaxRow(Model):
    key: str
    label: str
    kind: str
    group: str
    source: str
    value: Any
    shipped: Any
    corrected: bool
    # Its correction, a record of the save: none while it stands as shipped.
    figureId: str | None = None
    version: int = 0


class TaxTables(Model):
    year: int
    years: list[int]
    rows: list[TaxRow]


def _tables(s, year: int) -> TaxTables:
    vals = taxtables.figures(s, year)
    changed = taxtables.corrected(s, year)
    shipped = taxtables.SHIPPED[year]  # a year read is one that ships
    rows = {
        r.key: r
        for r in s.scalars(
            ordered(
                select(TaxFigure).where(TaxFigure.year == year, TaxFigure.deleted == false()),
                "default",
            )
        )
    }
    return TaxTables(
        year=year,
        years=taxtables.years(),
        rows=[
            TaxRow(
                key=f.key,
                label=f.label,
                kind=f.kind,
                group=f.group,
                source=f.source,
                value=vals.get(f.key),
                shipped=shipped.get(f.key),
                corrected=f.key in changed,
                figureId=rows[f.key].id if f.key in rows else None,
                version=rows[f.key].version if f.key in rows else 0,
            )
            for f in taxtables.of_year(year)
        ],
    )


@router.get("/settings/tax-tables", response_model=TaxTables)
def get_tax_tables(request: Request, c: Caller = Depends(admin), year: int | None = None):
    with server(request).db.read(user=c.id) as s:
        y = year if year in taxtables.SHIPPED else taxtables.years()[-1]
        return _tables(s, y)


class FigureRecord(Model):
    """An admin's correction of one shipped tax-table figure for a year (S16.11), as the tax
    tables' draft saves it; the shipped value again deletes it."""

    year: int
    key: str
    value: Any


def _figure_check(body: FigureRecord):
    if body.year not in taxtables.SHIPPED:
        raise refuse("year", "year-unknown")
    if body.key not in taxtables.SHIPPED[body.year]:
        raise refuse("key", "figure-not-of-year")
    try:
        value = taxtables.check(body.key, body.value)
    except taxtables.Invalid as e:
        raise refuse(body.key, e.code) from None
    if value == taxtables.SHIPPED[body.year].get(body.key):
        raise refuse(body.key, "figure-shipped-unchanged")
    return value


def _figure_noted(ctx, row: TaxFigure) -> None:
    """One Activity entry a save, naming the figures it corrected and their year; and the
    year's figures that go together checked together once every op is done (S16.11)."""
    years = ctx.notes.setdefault("tax-tables", {})
    years.setdefault(row.year, set()).add(row.key)
    year = row.year

    def fit() -> None:
        for key, code in taxtables.clashes(taxtables.figures(ctx.s, year)).items():
            raise refuse(key, code, label=taxtables.BY_KEY[key].label)

    ctx.verify(f"tax-tables-{year}", fit)

    def record() -> None:
        for year, keys in years.items():
            activity.record(
                ctx.s,
                "settings.tax-tables",
                actor=ctx.caller.id,
                for_admins=True,
                detail={"fields": sorted(keys), "year": year},
            )

    ctx.verify("tax-tables", record)


def _figure_admin(ctx) -> None:
    if not ctx.caller.admin:
        raise Problem(403, "admins-only")


def _figure_create(ctx, record_id: str, body: FigureRecord) -> None:
    _figure_admin(ctx)
    value = _figure_check(body)
    if body.key in taxtables.corrected(ctx.s, body.year):
        raise refuse("key", "figure-corrected-already", 409)
    row = TaxFigure(
        id=record_id,
        year=body.year,
        key=body.key,
        value=exactjson.dumps(value),
        changedById=ctx.caller.id,
    )
    ctx.s.add(row)
    _figure_noted(ctx, row)


def _figure_editable(ctx, record_id: str) -> TaxFigure:
    _figure_admin(ctx)
    row = ctx.s.get(TaxFigure, record_id)
    if row is None or row.deleted:
        raise Problem(404, "resource-not-found")
    return row


def _figure_update(ctx, row: TaxFigure, body: FigureRecord) -> None:
    if (body.year, body.key) != (row.year, row.key):
        raise refuse("key", "figure-fixed")
    value = _figure_check(body)
    row.value, row.changedById = exactjson.dumps(value), ctx.caller.id
    _figure_noted(ctx, row)


def _figure_delete(ctx, row: TaxFigure) -> None:
    """The figure as shipped again."""
    _figure_admin(ctx)
    row.mark_deleted(ctx.caller.id)
    _figure_noted(ctx, row)


def _figure_current(ctx, row: TaxFigure) -> dict:
    return {"year": row.year, "key": row.key, "value": json.loads(row.value)}


save.register(
    save.Kind(
        prefix="TaxFg",
        entity=TaxFigure,
        fields=FigureRecord,
        create=_figure_create,
        editable=_figure_editable,
        current=_figure_current,
        update=_figure_update,
        delete=_figure_delete,
        read=lambda ctx, record_id: _tables(ctx.s, ctx.s.get(TaxFigure, record_id).year),
    )
)


# ---------- Settings › Bitcoin Models (S16.19) ----------


class ModelHead(Model):
    key: str
    name: str
    source: str


class ModelFigureRow(Model):
    key: str
    label: str
    kind: str  # number (a coefficient) or money (a target)
    model: str
    value: int | float
    shipped: int | float
    corrected: bool
    # Its correction, a record of the save: none while it stands as shipped.
    figureId: str | None = None
    version: int = 0


class ModelTables(Model):
    models: list[ModelHead]
    rows: list[ModelFigureRow]


def _model_tables(s) -> ModelTables:
    vals = modelfigures.figures(s)
    rows = {
        r.key: r
        for r in s.scalars(
            ordered(select(ModelFigure).where(ModelFigure.deleted == false()), "default")
        )
    }
    return ModelTables(
        models=[ModelHead(key=m.key, name=m.name, source=m.source) for m in modelfigures.MODELS],
        rows=[
            ModelFigureRow(
                key=f.key,
                label=f.label,
                kind=f.kind,
                model=f.model,
                value=vals[f.key],
                shipped=modelfigures.SHIPPED[f.key],
                corrected=f.key in rows,
                figureId=rows[f.key].id if f.key in rows else None,
                version=rows[f.key].version if f.key in rows else 0,
            )
            for f in modelfigures.FIGURES
        ],
    )


@router.get("/settings/bitcoin-models", response_model=ModelTables)
def get_bitcoin_models(request: Request, c: Caller = Depends(admin)):
    with server(request).db.read(user=c.id) as s:
        return _model_tables(s)


class PastSeries(Model):
    """One asset class's past returns as shipped (S16.21): its series, source and first and
    last year; all none for a class that ships none, drawn from its assumptions."""

    assetClass: str
    label: str
    series: str | None = None
    source: str | None = None
    first: int | None = None
    last: int | None = None


class PastYear(Model):
    year: int
    returns: dict[str, Decimal]  # by class, in percent, exact as shipped


class PastReturns(Model):
    taken: dt.date  # the date the figures were taken
    classes: list[PastSeries]  # every class, in the assumptions' order
    years: list[PastYear]  # the oldest first


@router.get("/settings/past-returns", response_model=PastReturns)
def get_past_returns(c: Caller = Depends(admin)):
    """The yearly returns a projection draws whole past years from, read only (S16.21)."""
    by = {x.asset_class: x for x in pastreturns.SERIES}
    classes = []
    for key, label, _, _ in assumptions.CLASSES:
        x, years = by.get(key), pastreturns.first_last(key)
        classes.append(
            PastSeries(assetClass=key, label=label)
            if x is None or years is None
            else PastSeries(
                assetClass=key,
                label=label,
                series=x.series,
                source=x.source,
                first=years[0],
                last=years[1],
            )
        )
    rows = [
        PastYear(
            year=y,
            returns={
                k: Decimal(f"{v[y] * 100:.2f}") for k, v in pastreturns.RETURNS.items() if y in v
            },
        )
        for y in range(pastreturns.FIRST, pastreturns.LAST + 1)
    ]
    return PastReturns(taken=dt.date.fromisoformat(pastreturns.TAKEN), classes=classes, years=rows)


class ModelFigureRecord(Model):
    """An admin's correction of one bitcoin model's shipped figure (S16.19), as the section's
    draft saves it; the shipped value again deletes it."""

    key: str
    value: Any


def _model_figure_check(body: ModelFigureRecord) -> float:
    try:
        value = modelfigures.check(body.key, body.value)
    except modelfigures.Invalid as e:
        raise refuse(body.key, e.code) from None
    if value == modelfigures.SHIPPED[body.key]:
        raise refuse(body.key, "figure-shipped-unchanged")
    return value


def _model_figure_noted(ctx, row: ModelFigure) -> None:
    """One Activity entry a save, naming the figures it corrected; and each model's targets
    checked in order once every op is done (S16.19)."""
    keys = ctx.notes.setdefault("bitcoin-models", set())
    keys.add(row.key)

    def record() -> None:
        activity.record(
            ctx.s,
            "settings.bitcoin-models",
            actor=ctx.caller.id,
            for_admins=True,
            detail={"fields": sorted(keys)},
        )

    def fit() -> None:
        for name, key in modelfigures.out_of_order(modelfigures.figures(ctx.s)):
            raise refuse(key, "scenarios-out-of-order", name=name)

    ctx.verify("bitcoin-models", record)
    ctx.verify("bitcoin-models-order", fit)


def _model_figure_create(ctx, record_id: str, body: ModelFigureRecord) -> None:
    _figure_admin(ctx)
    value = _model_figure_check(body)
    if body.key in modelfigures.corrected(ctx.s):
        raise refuse("key", "figure-corrected-already", 409)
    row = ModelFigure(
        id=record_id, key=body.key, value=exactjson.dumps(value), changedById=ctx.caller.id
    )
    ctx.s.add(row)
    _model_figure_noted(ctx, row)


def _model_figure_editable(ctx, record_id: str) -> ModelFigure:
    _figure_admin(ctx)
    row = ctx.s.get(ModelFigure, record_id)
    if row is None or row.deleted:
        raise Problem(404, "resource-not-found")
    return row


def _model_figure_update(ctx, row: ModelFigure, body: ModelFigureRecord) -> None:
    if body.key != row.key:
        raise refuse("key", "correction-figure-fixed")
    value = _model_figure_check(body)
    row.value, row.changedById = exactjson.dumps(value), ctx.caller.id
    _model_figure_noted(ctx, row)


def _model_figure_delete(ctx, row: ModelFigure) -> None:
    """The figure as shipped again."""
    _figure_admin(ctx)
    row.mark_deleted(ctx.caller.id)
    _model_figure_noted(ctx, row)


save.register(
    save.Kind(
        prefix="MdlFg",
        entity=ModelFigure,
        fields=ModelFigureRecord,
        create=_model_figure_create,
        editable=_model_figure_editable,
        current=lambda ctx, row: {"key": row.key, "value": json.loads(row.value)},
        update=_model_figure_update,
        delete=_model_figure_delete,
        read=lambda ctx, record_id: _model_tables(ctx.s),
    )
)
