"""Projections (requirements S6.1–S6.9): what a projection is built on and worth today, its
asset mix, the plan the model runs, the answer of each of its goals (retirement, education
for a person, a savings target), and tracking an active one against its baseline.
"""

import datetime as dt
import itertools
import json
import math
import operator
import re
from dataclasses import dataclass, field
from decimal import Context, Decimal
from typing import Any

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from .. import access, clock, valuation, words
from ..errors import Problem, away_from
from ..ledger import types as atypes
from ..said import Said, said
from ..store import scoping
from ..store.entities.accounts import Account, Instrument
from ..store.entities.projections import Projection
from ..store.entities.sharing import Portfolio
from ..store.repos import ledger as repo
from . import (
    assumptions,
    bitcoin,
    buckets,
    engine,
    glide,
    modelfigures,
    pastreturns,
    taxtables,
)

INTL = re.compile(
    r"\b(international|intl|ex-?us|emerging|developed|world ex|foreign|global ex)\b|"
    r"^(VXUS|VEA|VWO|IXUS|EFA|IEFA|IEMG|VTIAX|FTIHX|SWISX)$",
    re.I,
)
BOND = re.compile(
    r"\b(bond|treasury|aggregate|income|fixed)\b|^(BND|AGG|BNDX|SCHZ|VBTLX|FXNAX)$", re.I
)
REIT = re.compile(r"\b(reit|real estate)\b|^(VNQ|SCHH|VGSLX)$", re.I)
SLACK = Decimal("0.02")
CENTS = Decimal("0.01")
MAX_YEARS = 101  # a projection runs at most 100 years on from this one
BTC = re.compile(r"^(BTC|XBT)\b", re.I)
GENESIS = dt.date(2009, 1, 3)


def asset_class(inst: Instrument) -> str | None:
    """The assumption row a holding follows (S6.3), from its class and, for funds, its name or
    its symbol, each read on its own: a phrase split between the two says nothing (S6.4.2.2)."""
    c = inst.instrumentClass
    name, symbol = inst.name or "", inst.symbol or ""
    if c in ("cash", "money-market"):
        return "cash"
    if c == "bond":
        return "bonds"
    if c == "crypto":
        return "crypto"
    if c == "metal":
        return "metals"
    if c == "option":
        return None
    if REIT.search(name) or REIT.search(symbol):
        return "realEstate"
    if BOND.search(name) or BOND.search(symbol):
        return "bonds"
    if INTL.search(name) or INTL.search(symbol):
        return "intlStocks"
    return "usStocks"


@dataclass
class BuiltOn:
    value: Decimal
    weights: dict[str, float]
    accounts: list[Account]
    label: str
    bitcoin: Decimal  # the value held in bitcoin, which a bitcoin model can follow
    # The parts a projection doesn't grow (S6.4.2.2): loans, items other than metals, options;
    # (account id, name, value), named under its chart.
    leftOut: list[tuple[str, str, Decimal]] = field(default_factory=list)
    # Whether the reader is shared every account it is built on, and so sees their mix (S6.1).
    whole: bool = True
    # Built on a portfolio its owner no longer reads (deleted, or no longer shared with them):
    # it waits for them to choose again, never worked out on what is left (docs/schema.md).
    unchosen: bool = False
    # For a retirement's buckets (S6.5): each account's id, type, owner, the value grown and
    # that value's cost basis; or a typed amount's three amounts, and whose its tax-deferred
    # money is (an index into its people).
    held: list[tuple[str, str, str, Decimal, Decimal]] = field(default_factory=list)
    typed: dict[str, Decimal] | None = None
    whose: int = 0
    # The holdings of taxable accounts whose basis is not known, counted as all gain (S6.5.2):
    # (account id, the holding's name, its ticker or None).
    unknown_basis: list[tuple[str, str, str | None]] = field(default_factory=list)
    # A typed amount for a what-if, whose crypto is all bitcoin (S6.3.1).
    what_if: bool = False

    @property
    def bitcoin_share(self) -> float:
        """Bitcoin's part of the crypto: a bitcoin model drives it, the crypto assumption the
        rest (S6.3.1)."""
        crypto = self.weights.get("crypto", 0) * float(self.value) if self.value > 0 else 0
        return min(1.0, float(self.bitcoin) / crypto) if crypto else 0.0


NOT_SHARED = "a portfolio not shared with you"


def _gone(s: Session, spec: dict, reader: str) -> str:
    """A portfolio the reader doesn't read (S6.1.1): a deleted one by its name, marked
    *(deleted)* (docs/schema.md §6.4: keeps name), only to one who read it until then, its
    owner or one it was still shared with, directly or through a group they are in; to anyone
    else unnamed. Deletion never widens who reads a name (R3.14)."""
    from ..store.entities.sharing import SHARE_ENTITIES
    from ..store.entities.users import Group, UserGroup

    share = SHARE_ENTITIES["portfolio"]
    groups = (
        select(UserGroup.groupId)
        .join(Group, Group.id == UserGroup.groupId)
        .where(UserGroup.userId == reader, UserGroup.deletedAt.is_(None))
        .where(Group.deletedAt.is_(None), Group.active)
    )
    # A share deleted only with the portfolio has no deletion of its own; one unshared has.
    shared = select(share.id).where(
        share.targetId == Portfolio.id,
        share.deletedAt.is_(None),
        or_(share.userId == reader, share.groupId.in_(groups)),
    )
    q = select(Portfolio.name).where(
        Portfolio.id == spec["id"],
        Portfolio.deletedAt.is_not(None),
        or_(Portfolio.ownerId == reader, exists(shared)),
    )
    name = s.execute(scoping.unscoped(q, "a deleted portfolio's name, for its projection")).scalar()
    return NOT_SHARED if name is None else f"Portfolio: {name} (deleted)"


def _accounts(s: Session, user_id: str, spec: dict) -> tuple[list[Account], str | None]:
    """The accounts a projection built on accounts or a portfolio is built on, those the user
    sees, and its label; a portfolio they don't read, none and no label."""
    if spec.get("kind") == "portfolio":
        from ..ui.portfolios import seen_accounts

        try:
            p, _ = access.portfolio(s, user_id, spec["id"])
        except Problem:
            return [], None
        return seen_accounts(s, user_id, p), f"Portfolio: {p.name}"
    visible = {a.id: a for a, _ in access.accounts(s, user_id)}
    # Saved with its ids, never without (ui/projections `_check`).
    accounts = [visible[i] for i in spec["ids"] if i in visible]
    label = (
        (accounts[0].name if len(accounts) == 1 else f"{len(accounts)} accounts")
        if accounts
        else "no accounts"
    )
    return accounts, label


# The accounts a projection is built on, as `user_id` reads them, for the checks of its save.
accounts_of = _accounts


def built_on(s: Session, user_id: str, spec: dict) -> BuiltOn:
    """Its accounts' current values and their mix by asset class; or a typed amount with the
    mix the projection gives it. Saved with its kind and a typed amount with its amount, a mix
    of more than nothing (ui/projections `_check`)."""
    if spec["kind"] == "typed":
        # A retirement's is typed as three amounts, one per bucket, a blank none (S6.5);
        # any other goal's as one.
        typed = None
        if "amount" in spec:
            amount = Decimal(str(spec["amount"]))
        else:
            typed = {k: Decimal(str(spec.get(k) or 0)) for k in buckets.TYPED}
            amount = sum(typed.values(), Decimal(0))
        mix = spec.get("allocation") or {"usStocks": 60, "bonds": 40}
        total = sum(mix.values())
        # A what-if names no coins: its crypto is taken as bitcoin, for a bitcoin model.
        crypto = Decimal(str(mix.get("crypto", 0))) / Decimal(str(total))
        return BuiltOn(
            amount,
            {k: v / total for k, v in mix.items()},
            [],
            "an amount typed",
            (amount * crypto).quantize(Decimal("0.01")),
            typed=typed,
            # Built on a typed amount, its tax-deferred money is the person chosen's (S6.5.1).
            whose=int(spec.get("whose") or 0),
            what_if=True,
        )
    accounts, label = _accounts(s, user_id, spec)
    if label is None:
        return BuiltOn(
            Decimal(0), {"cash": 1.0}, [], _gone(s, spec, user_id), Decimal(0), unchosen=True
        )
    by_class: dict[str, Decimal] = {}
    btc = Decimal(0)
    left: dict[tuple[str, str], Decimal] = {}
    options: dict[str, int] = {}
    held = []
    unknown = []
    for a in accounts:
        ledger = repo.load(s, a)
        grown = cost = Decimal(0)
        taxed = buckets.bucket_of(a.type) == "taxable"
        for part in valuation.parts(s, ledger, atypes.investing(a.type)):
            cls = grows_as(s, part)
            if cls is None:
                if part.value:
                    name = "" if part.kind == "option" else part.name
                    if part.kind == "option":
                        options[a.id] = options.get(a.id, 0) + 1
                    left[(a.id, name)] = left.get((a.id, name), Decimal(0)) + part.value
                continue
            if part.value is None:
                continue
            by_class[cls] = by_class.get(cls, Decimal(0)) + part.value
            grown += part.value
            basis = _basis(part)
            if basis is None:
                # Its whole value is gain (S6.5.2), named where the gains tax reads it.
                if taxed:
                    unknown.append((a.id, *holding_named(s, part)))
                basis = Decimal(0)
            cost += basis
            if cls == "crypto" and part.position is not None:
                inst = s.get(Instrument, part.position.instrumentId)
                if inst and BTC.match(inst.symbol or ""):
                    btc += part.value
        held.append((a.id, a.type, a.ownerId, grown, cost))
    value = sum(by_class.values(), Decimal(0))
    positive = {k: v for k, v in by_class.items() if v > 0}
    total = sum(positive.values(), Decimal(0))
    weights = {k: float(v / total) for k, v in positive.items()} if total else {"cash": 1.0}
    left_out = []
    for (aid, name), v in left.items():
        if not name:
            n = options[aid]
            name = f"{n} option position{'s' if n != 1 else ''}"
        left_out.append((aid, name, v))
    return BuiltOn(value, weights, accounts, label, btc, left_out, held=held, unknown_basis=unknown)


def _basis(part) -> Decimal | None:
    """The cost basis of a part a projection grows, for a taxable bucket's gain (S6.5.2): a
    holding's lots' basis (S3), a metals fund's among them; a metals item's own (S1.10); cash
    its value, so none of it is gain. None for a holding whose basis is not known, which then
    counts its whole value as gain."""
    if part.kind == "security":
        return part.position.costBasis
    if part.kind == "item":
        return part.item.costBasis
    return part.value


def holding_named(s: Session, part) -> tuple[str, str | None]:
    """A holding as a note under the chart names it: a security's ticker, its name after it
    when one is recorded (*VTSAX (Vanguard Total Stock Market)*), else its ticker alone; an
    item by its name (S6.5.2)."""
    if part.kind == "security":
        inst = s.get(Instrument, part.position.instrumentId)
        if inst.name and inst.symbol:
            return inst.name, inst.symbol
        return inst.name or inst.symbol or part.name, None
    return part.name, None


def _seen(s: Session, viewer: str) -> set[str]:
    return {a.id for a, _ in access.accounts(s, viewer)}


def grows_as(s: Session, part) -> str | None:
    """The assumption row a part of what a projection is built on grows by (S6.4.2.2), or
    None when the projection leaves it out: a loan, an option, an item other than a precious
    metal (a home or a car isn't drawn on; a metal is, at spot)."""
    if part.kind == "cash":
        return "cash"
    if part.kind == "security":
        # A position's instrument is always there (a key no position is without).
        return asset_class(s.get(Instrument, part.position.instrumentId))
    if part.kind == "item":
        return "metals" if part.item.metal else None
    return None


# The order an allocation lists its classes in (S5.2.4).
ALLOCATION = (
    "usStocks", "intlStocks", "bonds", "cash", "crypto", "realEstate", "metals", "other",
)  # fmt: skip


def allocation_class(s: Session, part) -> str | None:
    """The asset class a part of what is held shows under in an allocation (S5.2.4): the one
    a projection grows it by (`grows_as`); an item of real estate, real estate; any other item
    or an option, other. A loan holds nothing, and has none."""
    if part.kind == "loan":
        return None
    cls = grows_as(s, part)
    if cls is not None:
        return cls
    return "realEstate" if part.accountType == "real-estate" else "other"


def allocation(s: Session, parts) -> list[tuple[str, Decimal, Decimal]]:
    """What the parts hold by asset class (S5.2.4): each class with its value and its share in
    percent, to a tenth, in `ALLOCATION`'s order. What is owed (a loan, a card's balance, a
    short option) holds nothing, and a part with no price counts nothing."""
    held: dict[str, Decimal] = {}
    for part in parts:
        cls = allocation_class(s, part)
        if cls is not None and part.value is not None and part.value > 0:
            held[cls] = held.get(cls, Decimal(0)) + part.value
    total = sum(held.values(), Decimal(0))
    return [
        (k, held[k], (held[k] / total * 100).quantize(Decimal("0.1")))
        for k in ALLOCATION
        if k in held
    ]


def _grown_series(s: Session, a: Account, first: dt.date, last: dt.date, step: int):
    """An account's value over time, of the parts a projection grows (`grows_as`), so tracking
    follows what the start counted: no loan, no option, an item only if it is a metal."""
    from .. import assets, loans

    if loans.is_loan(a.type):
        return []
    if assets.is_physical(a.type):
        return assets.series(s, a, first, last, step, only=lambda it: bool(it.metal))
    return valuation.series(
        s, repo.load(s, a), atypes.investing(a.type), first, last, step, options=False
    )


def _btc(s: Session) -> Instrument | None:
    return s.scalars(select(Instrument).where(Instrument.symbol.in_(("BTC", "BTC-USD")))).first()


def btc_price(s: Session) -> Decimal | None:
    """Bitcoin's latest stored close: none until a price source has fetched one (R3.5), and
    nothing stands in for it (S6.3.1.5)."""
    inst = _btc(s)
    found = valuation.closes(s, [inst.id], clock.today()).get(inst.id) if inst else None
    return found.price if found else None


def btc_history(s: Session) -> list[tuple[dt.date, Decimal]]:
    """Bitcoin's stored daily closes, oldest first: the history behind Compare models
    (S6.3.1.1)."""
    inst = _btc(s)
    if inst is None:
        return []
    return valuation.market_points(s, [inst.id], GENESIS, clock.today())[inst.id]


# The projection screen's names of the fields an Unready names, for its headline said away
# from them (S12.15.4), as the screen's own (screens/projections.js, LABELS).
UNREADY_LABELS = {"builtOn": "Built on", "personId": "Person"}


class Unready(Exception):
    """What keeps a projection from being worked out: a person it names gone, or without a
    birth date (R3.11, S10.10). Each is a field, its code and why, refused at Save and said in
    place of its figures until then; nothing stands in for it."""

    def __init__(self, errors: list[dict]):
        super().__init__(errors)
        self.errors = errors


def unready(field: str, code: str, values: dict | None = None) -> dict:
    """One reason it cannot be worked out, as the result carries it: its field, code and
    values, and its words (S17.3.11)."""
    values = values or {}
    return {
        "field": field,
        "code": code,
        "values": values,
        "message": words.text(code, values),
        "parts": words.wire_parts(code, values),
    }


def span_problems(figures: dict, inputs: dict) -> list[tuple[str, str, dict]]:
    """A projection's own From or To against the other its set (`figures`, before its own are
    put in) gives, each refused at its own field (S6.4.2.5.6); none when it has none of its
    own, as its set's span is checked at the set's save."""
    own = (inputs.get("overrides") or {}).get("span") or {}
    keys = tuple(k for k in assumptions.SPAN_KEYS if k in own)
    if not keys:
        return []
    span = {**figures["span"], **own}
    return assumptions.span_problems(span["from"], span["to"], own=keys)


def drawn_otherwise(prep: Prepared, mix: list[dict[str, float]]) -> list[dict]:
    """Drawing from past years, each class it holds that is not drawn from them in every year
    of its span, in the order the assumptions list them (S6.4.2.5.1, S6.4.2.5.2): crypto by its
    bitcoin model, or any class from the assumptions, `before` its first year and `after` its
    last, each the year or None, both None for every year."""
    span = prep.figures["span"]
    held = {c for m in mix for c, w in m.items() if w > 0}
    out = []
    for c in assumptions.CLASS_KEYS:
        if c not in held:
            continue
        if c == "crypto" and prep.plan.crypto_path is not None:
            out.append({"assetClass": c, "by": "model", "before": None, "after": None})
        elif (gap := pastreturns.missing(c, span["from"], span["to"])) is not None:
            out.append({"assetClass": c, "by": "assumptions", **gap})
    return out


def person_row(s: Session, ident) -> Any:
    """A household person a projection names, read live, seen by the reader or not (as a
    beneficiary is): their id, name and birth date, and whether they are a user here."""
    from ..store.entities.education import Person
    from ..store.entities.users import User

    if not isinstance(ident, str):
        return None
    q = (
        select(Person.id, Person.name, Person.birthDate, User.id.label("userId"))
        .outerjoin(User, User.personId == Person.id)
        .where(Person.id == ident, Person.deletedAt.is_(None))
    )
    return s.execute(scoping.unscoped(q, "a projection's person, for their age")).first()


def no_birth_date(row) -> tuple[str, dict]:
    """Why a person's age can't be worked out, as its code and values: where their birth date
    is set."""
    return "birth-date-unset", {"name": row.name, "where": "profile" if row.userId else "people"}


def people_of(s: Session, inputs: dict) -> list[dict]:
    """Retirement's people, each the household person it names, their name and birth date
    read now (S6.2.1, S10.10), with the retirement age typed for them. A person gone or
    without a birth date is Unready, never stood in for."""
    out, errors = [], []
    for i, p in enumerate(inputs.get("people") or []):
        row = person_row(s, p.get("personId"))
        if row is None:
            # A person gone is none named: the field is blank again (R3.11).
            errors.append(unready(f"inputs.people.{i}.personId", "person-required"))
        elif row.birthDate is None:
            errors.append(unready(f"inputs.people.{i}.birthDate", *no_birth_date(row)))
        else:
            out.append({"personId": row.id, "name": row.name, "birthDate": row.birthDate,
                        "retireAge": int(p["retireAge"])})  # fmt: skip
    if errors or not out:
        raise Unready(errors or [unready("inputs.people", "people-invalid")])
    return out


def _until(until, default: int, part: float, today: dt.date, born: int | None) -> tuple[int, float]:
    """The years contributions are made and the share of the last one saved (S6.1.2): by
    default up to retirement, school's start or the target date (`default`, `part`); or earlier,
    to the year a person reaches an age (`born` the year of their birth), as their retirement would,
    or to a date, part of its year counting. Never past the default."""
    if isinstance(until, dict) and "age" in until and born is not None:
        mine = (max(0, born + int(until["age"]) - today.year - 1), 1.0)
    elif isinstance(until, dict) and "date" in until:
        span = max((dt.date.fromisoformat(until["date"]) - today).days, 0) / 365.25
        years = math.ceil(span)
        mine = (years, span - (years - 1))
    else:
        return default, part
    # The earlier of the two: fewer years, or as many with less of the last one saved.
    return min((default, part), mine)


def _year(born: dt.date | None) -> int | None:
    """The year of a birth date, when there is one: the projection counts ages by year."""
    return born.year if born else None


def _birth_year(s: Session, inputs: dict) -> int | None:
    """The year of birth of the household person a savings target's saving stops at the age
    of (S6.1.2), by their birth date, seen by the reader or not, as a beneficiary's is."""
    from ..store.entities.education import Person

    until = inputs.get("until")
    ident = until.get("personId") if isinstance(until, dict) else None
    if not isinstance(ident, str):
        return None
    q = select(Person.birthDate).where(Person.id == ident)
    born = s.execute(scoping.unscoped(q, "a savings target's person, for their age")).scalar()
    return born.year if born else None


@dataclass
class Prepared:
    plan: engine.Plan
    base: BuiltOn
    figures: dict  # the assumptions used, after overrides
    retire_index: int | None
    target_index: int | None
    people: list[dict]
    model: str
    # Education: the share of the year school starts in that comes before Sep 1, saved too.
    start_part: float = 1.0
    # Today's bitcoin price a model starts from: none on the server, no model (S6.3.1.5).
    btc_now: float | None = None
    # A retirement's first RMD: its year, whose and at what age (S6.5); None when none is.
    rmd: dict | None = None
    # The accounts whose tax-deferred money counts with the first person's RMDs (S6.5.1).
    elsewhere: list[str] = field(default_factory=list)
    # A typed amount holding no crypto today that a point of its Mix over Time brings (S6.4.3).
    crypto_later: bool = False
    # Its Mix over Time's points as the charts mark them (S6.4.3.4).
    marks: list[dict] = field(default_factory=list)

    @property
    def follows_model(self) -> bool:
        held = self.base.bitcoin > 0 or self.crypto_later
        return self.model not in ("assumption", None) and held

    @property
    def no_btc_price(self) -> bool:
        return self.follows_model and self.btc_now is None


def base_of(s: Session, p: Projection, viewer: str) -> BuiltOn:
    """What it is built on today. Its owner reads their own; one it is shared with sees its
    results (S6.1), worked out as the server over the owner's accounts, and the portfolio or
    accounts it is built on by name, shared with them or not (S10.3.4)."""
    spec = json.loads(p.builtOn)
    if viewer == p.ownerId:
        return built_on(s, viewer, spec)
    why = "a projection's base, over its owner's accounts"  # pragma: no mutate
    with scoping.as_server(s, why, expire=False) as srv:  # pragma: no mutate
        base = built_on(srv, p.ownerId, spec)
    kind = spec.get("kind")
    seen = _seen(s, viewer)
    # The mix is what the accounts hold: seen only by one shared them all (S5.1.1).
    base.whole = all(a.id in seen for a in base.accounts)
    # A portfolio its owner no longer reads is named, deleted, only to one who read it until
    # then (R3.14).
    if kind == "portfolio" and base.unchosen:
        base.label = _gone(s, spec, viewer)
    return base


def seen_spec(s: Session, p: Projection, viewer: str) -> dict:
    """What it is built on, as the reader may see it (S6.1): the ids of only the accounts, or
    the portfolio, shared with them."""
    spec = json.loads(p.builtOn)
    if viewer == p.ownerId:
        return spec
    kind = spec.get("kind")
    if kind == "accounts":
        seen = _seen(s, viewer)
        return {**spec, "ids": [i for i in spec["ids"] if i in seen]}
    if kind == "portfolio" and access.perms(s, Portfolio, spec["id"], viewer) is None:
        return {k: v for k, v in spec.items() if k != "id"}
    return spec


def prepare(s: Session, p: Projection, viewer: str) -> Prepared:
    """The model's plan from the projection's inputs, its owner's assumptions and what it is
    built on today."""
    inputs = json.loads(p.inputs)
    # Its owner's assumptions, which one it is shared with sees it worked out on (S6.1, S6.3):
    # read as the server, since a user's own view holds only their own.
    why = "a projection's owner's assumptions"  # pragma: no mutate
    with scoping.as_server(s, why, expire=False) as srv:
        figures = assumptions.load(srv, p.ownerId, inputs.get("assumptionSetId"))
    # Only the classes the assumptions hold: a save refuses any other (S6.3).
    for k, v in (inputs.get("overrides") or {}).get("classes", {}).items():
        figures["classes"][k].update(v)
    for k in ("inflation", *assumptions.RATES, "drawReturns"):
        if (inputs.get("overrides") or {}).get(k) is not None:
            figures[k] = inputs["overrides"][k]
    # Its own From or To, each with the other its set gives: checked as it draws from them,
    # since the set may have changed since its save (S6.4.2.5.6).
    clashes = span_problems(figures, inputs) if figures["drawReturns"] == "pastYears" else []
    span = {**figures["span"], **((inputs.get("overrides") or {}).get("span") or {})}
    # Whole years, a save checked: 1928.0 sent is 1928 (R3.11).
    figures["span"] = {k: int(v) for k, v in span.items()}
    model = inputs.get("bitcoinModel") or figures["bitcoinModel"]
    base = base_of(s, p, viewer)
    if base.unchosen:
        # Its owner chooses again what it is built on, as a save of it asks (R3.11).
        raise Unready([unready("builtOn", "portfolio-required")])
    if clashes:
        raise Unready([unready(f"inputs.overrides.span.{k}", code, values)
                       for k, code, values in clashes])  # fmt: skip
    today = clock.today()
    year = today.year
    retire_index = target_index = None
    start_part = contribute_part = 1.0
    people = []
    # A contribution and its growth, a monthly saving, the fees and the age it runs to are
    # each given: a blank is refused at its field, never read as 0 or a default (R3.11).
    growth = 0.0
    if p.goal == "retirement":
        last_part = 1.0
        people = people_of(s, inputs)
        # Its three amounts, a blank none, sharing the one growth and end (S6.1.2).
        contribution = sum(float(inputs["contribution"].get(k) or 0) for k in buckets.TYPED)
        growth = float(inputs["contribution"]["growth"]) / 100
        horizon = int(inputs["horizonAge"])
        youngest = max(x["birthDate"].year for x in people)
        years = min(MAX_YEARS, max(2, youngest + horizon - year + 1))
        # The household retires when the last of them does: contributions stop and the
        # withdrawals start then.
        retire_year = max(x["birthDate"].year + x["retireAge"] for x in people)
        retire_index = max(1, retire_year - year)
        until = inputs.get("until")
        # An age is one of its people's, `person`; a date names no one (S6.1.2).
        aged = isinstance(until, dict) and "age" in until
        born = people[until["person"]]["birthDate"].year if aged else None
        contribute_years, contribute_part = _until(until, retire_index - 1, 1.0, today, born)
        income = []
        # Whose each income is, the age it starts at, its amount before tax, whether it rises
        # with inflation and the share of it taxed are given (S6.2.1, S6.5.2, R3.11).
        for item in inputs.get("income") or []:
            who = people[item["person"]]
            start = max(1, who["birthDate"].year + int(item["fromAge"]) - year)
            taxed = float(item["taxed"]) / 100
            income.append((start, float(item["monthly"]) * 12, item["inflates"], taxed))
        withdrawal = inputs.get("withdrawal") or {"method": "fourPercent"}
    elif p.goal == "education":
        school = education_school(s, inputs, year)
        # Saving goes on until school starts, on Sep 1 of its first year (S6.2.2): its last
        # year counts the part before then, and the first year's costs are paid at its end.
        days = (dt.date(school["firstYear"], 9, 1) - today).days
        span = max(days, 1) / 365.25
        target_index = max(1, math.ceil(span))
        # School under way: nothing saved from now reaches its start.
        start_part = span - (target_index - 1) if days > 0 else 0.0
        if target_index > MAX_YEARS - school["years"]:
            target_index, start_part = MAX_YEARS - school["years"], 1.0
        years = target_index + school["years"]
        contribution = float(inputs["monthly"]) * 12
        contribute_years, contribute_part = _until(
            inputs.get("until"), target_index, start_part, today, _year(school["birthDate"])
        )
        income = []
        withdrawal = {
            "method": "costs",
            "amount": school["cost"],
            "growth": figures["educationInflation"] / 100,
            "years": school["years"],
        }
        retire_index = target_index
        last_part = 1.0
    else:
        target_date = dt.date.fromisoformat(inputs["date"])  # given: a save refuses none (R3.11)
        span = max((target_date - today).days, 1) / 365.25
        target_index = max(1, math.ceil(span))
        # The last year counts only up to the date: 1.6 years is a year and 0.6 of one.
        last_part = span - (target_index - 1)
        years = target_index + 1
        contribution = float(inputs["monthly"]) * 12
        contribute_years, contribute_part = _until(
            inputs.get("until"), target_index, last_part, today, _birth_year(s, inputs)
        )
        # The date's own year counts only its part already: what is saved of it is the share
        # of that part.
        if contribute_years == target_index:
            contribute_part /= last_part
        income, withdrawal = [], {}
    points, marks = _glide(s, p.goal, inputs, people, today, year, years)
    # A typed amount's crypto is bitcoin (S6.3.1), though it holds none until a point brings it.
    later = base.what_if and base.bitcoin == 0 and any(m.get("crypto") for _, m in points)
    price = btc_price(s)
    btc_now = float(price) if price is not None else None
    crypto_path = None
    # With no price, the crypto assumption grows the bitcoin as it does other coins.
    if model not in ("assumption", None) and (base.bitcoin > 0 or later) and btc_now is not None:
        # A model other than "your assumption", which a save checks is one, has a path.
        prices = bitcoin.median_path(
            model, modelfigures.figures(s), btc_now, list(range(year, year + years))
        )
        crypto_path = engine.growth_by_year(prices)
    c = figures["classes"]
    plan = engine.Plan(
        start=float(base.value),
        weights=base.weights,
        returns={k: v["return"] / 100 for k, v in c.items()},
        vols={k: v["volatility"] / 100 for k, v in c.items()},
        inflation=figures["inflation"] / 100,
        fees=float(inputs["fees"]) / 100,
        first_year=year,
        years=years,
        contribution=contribution,
        contribution_growth=growth,
        contribute_years=contribute_years,
        contribute_part=contribute_part,
        last_part=last_part,
        withdraw_from=retire_index,
        withdrawal=withdrawal,
        income=income,
        crypto_path=crypto_path,
        bitcoin_share=1.0 if later else base.bitcoin_share,
        runs=int(inputs.get("runs", engine.RUNS)),
        seed=engine.seed_of(p.id, inputs, str(base.value)),
        glide=points,
        # Whole past years, each class's over its span (S6.4.2.5); None draws log-normal.
        past=pastreturns.span_returns(figures["span"]["from"], figures["span"]["to"])
        if figures["drawReturns"] == "pastYears"
        else None,
    )
    rmd = None
    elsewhere: list[str] = []
    if p.goal == "retirement":
        plan.buckets, rmd, elsewhere = _buckets(s, base, people, inputs, figures, year, years)
    return Prepared(
        plan,
        base,
        figures,
        retire_index,
        target_index,
        people,
        model,
        start_part,
        btc_now,
        rmd,
        elsewhere,
        later,
        marks,
    )


def _glide(s: Session, goal: str, inputs: dict, people: list[dict], today: dt.date, year: int,
           years: int) -> tuple[list[tuple[float, dict[str, float]]], list[dict]]:  # fmt: skip
    """Its Mix over Time's points as the model reads them, and as the charts mark them
    (S6.4.3): an age is one of a retirement's people's, read now, or an education goal's
    beneficiary's, whose birth date it needs, never stood in for (R3.11)."""
    rows = glide.rows_of(inputs)
    births: list[int | None] = [x["birthDate"].year for x in people]
    names = [x["name"] for x in people]
    if goal == "education" and rows:
        who = beneficiary(s, inputs)
        births, names = [_year(who.birthDate)], [who.name]
        aged = [i for i, r in enumerate(rows) if "age" in r]
        if who.birthDate is None and aged:
            why = no_birth_date(who)
            raise Unready([unready(f"inputs.mixOverTime.{i}.age", *why) for i in aged])
    span = list(range(year, year + years))
    return glide.points(rows, today, births), glide.marks(rows, today, births, names, span)


def _buckets(s: Session, base: BuiltOn, people: list[dict], inputs: dict, figures: dict,
             year: int, years: int) -> tuple[engine.Buckets, dict | None, list[str]]:  # fmt: skip
    """A retirement's money in its three buckets today (S6.5), its first RMD, and the accounts
    whose tax-deferred money counts with the first person's: a typed amount's three amounts,
    its tax-deferred money the person chosen's; or what its accounts hold, by type, an
    employer plan's Roth part tax-free, each tax-deferred account its owner's."""
    from ..store.entities.users import User

    ids = [x["personId"] for x in people]
    if base.typed is not None:
        t = base.typed
        # A save checks the person chosen is one of its people (ui/projections `_check`).
        got = buckets.Split(t["taxable"], t["taxable"], [Decimal(0) for _ in ids], t["free"])
        got.deferred[base.whose] = t["deferred"]
    else:
        owners = {h[2] for h in base.held}
        q = select(User.id, User.personId).where(User.id.in_(owners))
        person = dict(s.execute(scoping.unscoped(q, "the owners of a projection's accounts")).all())
        held = [(i, kind, person.get(o), v, c) for i, kind, o, v, c in base.held]
        got = buckets.split(held, ids, inputs.get("rothPart") or {})
    # What is owed in a bucket (a margin balance) leaves nothing to draw on there.
    money = [max(float(x), 0.0) for x in (got.taxable, got.basis, *got.deferred, got.free)]
    births = [x["birthDate"] for x in people]
    # The RMD rules of the tax tables, this year's: a projection runs past any year they ship.
    tables = taxtables.figures(s, year)
    # A year whose tables waive its RMDs takes none (S6.5.3).
    waived = frozenset(taxtables.waived(s))
    plan = buckets.plan_buckets(
        money[0],
        money[1],
        money[2:-1],
        money[-1],
        births,
        inputs,
        figures,
        tables,
        year,
        years,
        waived,
    )
    names = [x["name"] for x in people]
    first = buckets.first_rmd(tables, names, births, plan.deferred, year, years, waived)
    return plan, first, got.elsewhere


def compute(s: Session, p: Projection, viewer: str) -> dict:
    """The fan, the answer and the assumptions in full (S6.9); or, while it can't be worked
    out, why (`unready`), with no answer and no figures."""
    try:
        prep = prepare(s, p, viewer)
    except Unready as u:
        return {"unready": u.errors, "answer": None, "builtOnLabel": base_of(s, p, viewer).label}
    plan = prep.plan
    result = engine.run(plan)
    inputs = json.loads(p.inputs)
    out = {
        "years": result.years,
        "percentiles": {str(k): v for k, v in result.percentiles.items()},
        "real": {str(k): v for k, v in result.real.items()},
        "expected": result.expected,
        "start": prep.base.value,  # exact, as the tracking figures are (S6.9)
        "builtOnLabel": prep.base.label,
        # Its start is a result; the mix is the accounts', for one shared them all (S6.1).
        "weights": prep.base.weights if prep.base.whole else None,
        # Named for the viewer only where they can see the account (S6.1).
        "leftOut": [
            {"name": name, "value": value}
            for aid, name, value in prep.base.leftOut
            if viewer == p.ownerId or aid in _seen(s, viewer)
        ],
        "assumptions": prep.figures,
        "bitcoinModel": prep.model,
        # Bitcoin's part of the crypto is of their mix too: sent only with it (S6.1).
        "bitcoinShare": plan.bitcoin_share if prep.base.whole else None,
        # Its Mix over Time's points, marked on the charts (S6.4.3.4): of its inputs, which
        # every reader sees.
        "mixPoints": prep.marks,
        # Drawing whole past years, its span, of its inputs, which every reader sees; and the
        # classes it holds drawn otherwise, of its mix, so only with it (S6.4.2.5.5).
        "pastYears": dict(prep.figures["span"]) if plan.past is not None else None,
        "drawnOtherwise": drawn_otherwise(prep, result.mix)
        if plan.past is not None and prep.base.whole
        else [],
        # That a model would follow its bitcoin is of their mix too (S6.3.1.5).
        "noBitcoinPrice": prep.no_btc_price and prep.base.whole,
        "runs": plan.runs,
        "seed": plan.seed,
        "scenarios": {},
    }
    # The cases follow the bitcoin in their mix: one not shared it sees the fan of the same
    # runs in their place (S6.3.1.4).
    cases = prep.model in ("saylor", "ark") and prep.follows_model and prep.base.whole
    if cases and prep.btc_now is not None:
        out["scenarios"] = engine.scenario_paths(
            plan, prep.model, modelfigures.figures(s), prep.btc_now
        )
    # The mix by year, its first year the one it starts from, for a projection with points: of
    # what the accounts hold, so only for one shared them all, as the mix is (S6.4.3.4).
    if plan.glide and prep.base.whole:
        out["mixByYear"] = shares_by_year(result.mix)
    for k in ("percentiles", "real", "scenarios"):
        out[k] = {name: _cents(path) for name, path in out[k].items()}
    out["expected"] = _cents(out["expected"])
    if p.goal == "retirement":
        horizon = int(inputs["horizonAge"])
        out["answer"] = {
            "kind": "retirement",
            "chance": result.lasted,
            "horizonAge": horizon,
            "atRetirement": _cents(result.percentiles[50][min(prep.retire_index, plan.years - 1)]),
            "retireYear": plan.first_year + prep.retire_index,
            # Each birth date as its text: the answer is sent and kept as JSON.
            "people": [{**x, "birthDate": x["birthDate"].isoformat()} for x in prep.people],
            # The median run's taxes on its withdrawals and RMDs, in today's dollars, and its
            # first RMD (S6.5.5).
            "taxes": _cents(result.median_taxes),
            "rmd": prep.rmd,
        }
        # The median run's three buckets are what its accounts hold by type: shown, as its
        # mix is, only to one shared every account it is built on (S6.1).
        if prep.base.whole:
            out["buckets"] = {k: _cents(v) for k, v in result.by_bucket.items()}
        # The employer plans it is built on, each with its Roth part typed in its inputs
        # (S6.5): those the reader sees.
        seen = None if viewer == p.ownerId else _seen(s, viewer)
        out["rothAccounts"] = [
            {"id": a.id, "name": a.name}
            for a in prep.base.accounts
            if a.type in buckets.ROTH_PLANS and (seen is None or a.id in seen)
        ]
        # Named under its chart, each only where the reader sees the account (S6.5.1, S6.5.2):
        # an account of none of its people counted with the first person's RMDs, and a holding
        # whose basis is not known counted as all gain.
        names = {a.id: a.name for a in prep.base.accounts}
        out["rmdElsewhere"] = [
            {"account": names[i], "person": prep.people[0]["name"]}
            for i in prep.elsewhere
            if seen is None or i in seen
        ]
        out["basisUnknown"] = [
            {"holding": h, "ticker": t, "account": names[i]}
            for i, h, t in prep.base.unknown_basis
            if seen is None or i in seen
        ]
    elif p.goal == "education":
        out["answer"] = _education_answer(s, prep, result, inputs)
    else:
        target = float(inputs["target"])  # given: a save refuses none (R3.11)
        idx = prep.target_index
        # Every balance is $0 or more: a target of nothing is reached in every run.
        chance = float((result.at[:, idx] >= target).mean())
        yearly = engine.needed_saving(plan, target, idx)  # no target: none needed, 0
        needed = None if yearly is None else yearly / 12
        out["answer"] = {
            "kind": "savings",
            "chance": chance,
            "target": _cents(target),
            "date": inputs.get("date"),
            # The median by the date, which Compare sets beside another's (S6.6).
            "atTarget": _cents(result.percentiles[50][idx]),
            "monthly": _cents(float(inputs["monthly"])),
            "neededMonthly": _cents(needed),
        }
    return out


def shares_by_year(mix: list[dict[str, float]]) -> dict[str, list[float]]:
    """Each asset class's share of the balance by year, as fractions to six places, in the
    order the assumptions list them (S6.3): a class held in no year left out."""
    held = [c for c in assumptions.CLASS_KEYS if any(m.get(c) for m in mix)]
    return {c: [round(m.get(c, 0.0), 6) for m in mix] for c in held}


# Room for every whole dollar a float holds: a path may run past Decimal's usual 28 places.
_WIDE = Context(prec=400)


def _cents(x):
    """The model's dollars, which it works out in floats, rounded to cents as exact numbers
    (S6.9): a figure, a path of them, or None."""
    if x is None:
        return None
    if isinstance(x, list):
        return [_cents(v) for v in x]
    return Decimal(repr(float(x))).quantize(CENTS, context=_WIDE)


def beneficiary(s: Session, inputs: dict) -> Any:
    """The person an education goal is for, a save checked, seen by the reader or not: their
    name shown, their birth date used for when school starts and for an age of theirs in its
    Mix over Time (R3.14, S6.4.3), and whether they are a user here. A person is only ever
    soft-deleted."""
    from ..store.entities.education import Person
    from ..store.entities.users import User

    q = (
        select(Person.name, Person.birthDate, User.id.label("userId"))
        .outerjoin(User, User.personId == Person.id)
        .where(Person.id == inputs["beneficiary"]["id"])
    )
    return s.execute(scoping.unscoped(q, "an education projection's beneficiary")).one()


def education_school(s: Session, inputs: dict, year: int) -> dict:
    """The beneficiary and their years of school: from their birth date and the age school
    starts, the years of it, and the cost of a year in today's dollars (typed, or a shipped
    average)."""
    row = beneficiary(s, inputs)
    # Each is given, a save refusing one left out (S6.2.2, R3.11); the first year of school
    # is given, or their birth date gives it, never a stand-in for it.
    if inputs.get("firstYear") is not None:
        first = int(inputs["firstYear"])
    elif row.birthDate is None:
        raise Unready([unready("inputs.beneficiary", *no_birth_date(row))])
    else:
        first = row.birthDate.year + int(inputs["startAge"])
    basis = inputs["costBasis"]
    if basis in ("public", "private"):
        figure = "collegePublic" if basis == "public" else "collegePrivate"
        cost = float(taxtables.figures(s, year)[figure])
    else:
        cost = float(inputs["cost"])
    return {
        "name": row.name,
        "birthDate": row.birthDate,
        "firstYear": first,
        "years": int(inputs["schoolYears"]),
        "cost": cost,
        "basis": basis,
    }


def _education_answer(s: Session, prep: Prepared, result, inputs: dict) -> dict:
    """The projected balance when school starts against what its years will cost, the
    percentage funded, and the monthly contribution that would fund it fully (S6.2.2)."""
    plan = prep.plan
    school = education_school(s, inputs, plan.first_year)
    start = prep.target_index
    growth = plan.withdrawal["growth"]
    costs = [school["cost"] * (1 + growth) ** t for t in range(start, start + school["years"])]
    # What the years of school are worth at the start, the balance going on growing at each
    # year's expected return by its mix (S6.4.3.2), the last year's past the run's end.
    rates = engine.expected_rates(plan)
    grown = itertools.accumulate(
        (1 + rates[min(start + k + 1, plan.years - 1)] for k in range(len(costs))),
        operator.mul,
    )
    needed = sum(c / g for c, g in zip(costs, grown, strict=True))
    # The balance on the day school starts: the years before, and the part of its first year
    # before Sep 1, saved and grown; no cost paid yet.
    before = engine.Plan(**{**plan.__dict__, "withdraw_from": None, "years": start + 1,
                            "last_part": prep.start_part, "contribute_part": 1.0})  # fmt: skip
    at_start = engine.run(before).percentiles[50][start]
    funded = min(100.0, at_start / needed * 100) if needed else 100.0
    monthly: float | None = 0.0
    # No mutant differs: with the median exactly at the cost, the search answers 0 as funded.
    if needed and at_start < needed:  # pragma: no mutate
        if not prep.start_part:
            monthly = None  # school under way: nothing saved from now reaches its start
        else:
            yearly = engine.needed_saving(before, needed, start, chance=0.5)
            monthly = None if yearly is None else yearly / 12
    return {
        "kind": "education",
        "name": school["name"],
        "firstYear": school["firstYear"],
        "years": school["years"],
        "costToday": _cents(school["cost"]),
        "costBasis": school["basis"],
        "costs": _cents(costs),
        "atStart": _cents(at_start),
        "needed": _cents(needed),
        "funded": funded,
        "chance": result.lasted,
        "monthly": _cents(float(inputs["monthly"])),
        "neededMonthly": _cents(monthly),
    }


def basis_note(result: dict) -> Said | None:
    """The note under a retirement's chart naming each holding whose basis is not known, counted
    as all gain (S6.5.2); None when there is none."""
    unknown = result.get("basisUnknown") or []
    if not unknown:
        return None
    return said(
        "note.basis-unknown",
        holdings=[
            words.entry("entry.ticker-in", holding=u["holding"], ticker=u["ticker"],
                        account=u["account"])
            if u.get("ticker")
            else words.entry("entry.holding-in", holding=u["holding"], account=u["account"])
            for u in unknown
        ],
    )  # fmt: skip


def rmd_note(result: dict) -> Said | None:
    """The note under a retirement's chart naming each account of none of its people, counted
    with the first person's RMDs (S6.5.1); None when there is none."""
    elsewhere = result.get("rmdElsewhere") or []
    if not elsewhere:
        return None
    return said(
        "entry.notes",
        notes=[
            words.entry("note.rmd-counted", account=x["account"], person=x["person"])
            for x in elsewhere
        ],
    )


def drawn_note(result: dict, mine: bool, owner: str) -> Said | None:
    """The note under the chart naming each class not drawn from whole past years in every year
    of its span, and what it is drawn from then (S6.4.2.5.1, S6.4.2.5.2): its bitcoin model, or
    its owner's assumptions, before the span's first year it has, after its last, or in every
    year; None when there is none."""
    drawn = result.get("drawnOtherwise") or []
    if not drawn:
        return None

    def when(x) -> str:
        if x.get("before") and x.get("after"):
            return "both"
        return "before" if x.get("before") else "after" if x.get("after") else "every"

    return said(
        "entry.notes",
        notes=[
            words.entry(
                "note.drawn-from",
                assetClass=x["assetClass"],
                by=x["by"],
                mine="yes" if mine else "no",
                owner=owner,
                when=when(x),
                before=x.get("before") or "",
                after=x.get("after") or "",
            )
            for x in drawn
        ],
    )


def headline(result: dict) -> Said | str:
    answer = result.get("answer")
    if answer is None:
        # Why it cannot be worked out names no amount: its words, and the field's label when
        # they do not name it, as the screen says them away from it (S12.15.4).
        first = result["unready"][0]
        return away_from(first["field"], first["code"], first["values"], UNREADY_LABELS)
    if answer["kind"] == "education":
        return said(
            "headline.education-funded",
            funded=answer["funded"] / 100,
            name=answer["name"],
            years=answer["years"],
        )
    if answer["kind"] == "retirement":
        return said("headline.retirement-chance", chance=answer["chance"], age=answer["horizonAge"])
    return said(
        "headline.savings-chance",
        chance=answer["chance"],
        target=Decimal(str(answer["target"])),
        date=answer["date"],
    )


# ---------- active projections and tracking (S6.7) ----------


def subject(p: Projection) -> str:
    """A retirement's people, an education goal's beneficiary: at most one active projection
    each (S6.7.1). A savings target is the accounts it is built on, which `replaces` reads."""
    inputs = json.loads(p.inputs)
    if p.goal == "retirement":
        # The household people it names (S6.2.1), whatever order they are listed in.
        people = sorted(str(x.get("personId")) for x in inputs.get("people") or [])
        return f"{p.ownerId}:retirement:{'|'.join(people)}"
    # A beneficiary is always a person (ui/projections `_check_beneficiary`).
    who = inputs.get("beneficiary") or {}
    return f"{p.ownerId}:education:{who.get('id')}"


def _backing(s: Session, user_id: str, p: Projection) -> dict[str, str]:
    """A savings target's accounts, by id with their names; a typed amount's none."""
    spec = json.loads(p.builtOn)
    if spec.get("kind") not in ("accounts", "portfolio"):
        return {}
    return {a.id: a.name for a in _accounts(s, user_id, spec)[0]}


def replaces(s: Session, user_id: str, p: Projection) -> list[tuple[Projection, list[str]]]:
    """The user's own active projections that making `p` active turns off (S6.7.1), each with
    the names of the accounts it shares with `p`: for a savings target, any it shares an
    account with, since tracking counts an account's whole balance toward each (S6.7.3)."""
    found = []
    mine = _backing(s, user_id, p) if p.goal == "savings" else {}
    for other, held in visible(s, user_id):
        if other.id == p.id or not other.active or not held.mine or other.goal != p.goal:
            continue
        if p.goal == "savings":
            shared = [n for i, n in _backing(s, user_id, other).items() if i in mine]
            if shared:
                found.append((other, sorted(shared)))
        elif subject(other) == subject(p):
            found.append((other, []))
    return found


def make_baseline(result: dict) -> dict:
    """Its median and band as of today, kept in cents as they went out (S6.7.2); for a savings
    target, the date its last point falls on."""
    base = {
        "years": result["years"],
        "p10": result["percentiles"]["10"],
        "p50": result["percentiles"]["50"],
        "p90": result["percentiles"]["90"],
    }
    if result["answer"]["kind"] == "savings":
        base["lastOn"] = result["answer"]["date"]
    return base


def _on_baseline(base: dict, start: dt.date, day: dt.date) -> tuple[float, float, float]:
    """The baseline's band on a day: between its points, a straight line. Each point is a year
    (365.25 days) after the one before; a savings target's last is on its date, the part of a
    year before it (S6.4.2.1), as the model counted it from the baseline's day."""
    t = (day - start).days / 365.25
    final = len(base["p50"]) - 2  # the last segment, which runs on past its end
    i = min(int(t), final)
    span = 1.0
    if i == final and "lastOn" in base:
        span = max((dt.date.fromisoformat(base["lastOn"]) - start).days, 1) / 365.25 - i
    f = (t - i) / span
    at = lambda xs: xs[i] + (xs[i + 1] - xs[i]) * f  # noqa: E731
    return at(base["p10"]), at(base["p50"]), at(base["p90"])


def widened(lo: Decimal, mid: Decimal, hi: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """Day-to-day noise isn't a plan going wrong: the band is never narrower than 2% of its
    median either way, a floor on its width, never a margin added to a wide one (S6.7.3)."""
    floor = abs(mid) * SLACK
    return min(lo, mid - floor), mid, max(hi, mid + floor)


def tracking(s: Session, p: Projection, viewer: str, upto: dt.date | None = None) -> dict | None:
    """The actual balance of what it is built on since the baseline, against the band, and
    whether it is on track, ahead or behind (on the last day given: the alert checks it as of
    the end of the last month). A viewer who isn't shared every account it is built on sees
    the status, and the balance of only the accounts shared with them, with no band (S6.1):
    worked out as the server over the owner's accounts."""
    # An active one holds its baseline and when it was set (the table's check).
    if not p.active:
        return None
    with scoping.as_server(s, "a projection's tracking, over its owner's accounts") as srv:
        return _tracking(srv, srv.get(Projection, p.id), viewer, upto)


def _tracking(s: Session, p: Projection, viewer: str, upto: dt.date | None) -> dict | None:
    base = json.loads(p.baseline)
    spec = json.loads(p.builtOn)
    start = p.baselineAt.date()
    today = upto or clock.today()
    untracked = {"status": "untracked", "points": [], "baseline": base, "since": start.isoformat()}
    on = built_on(s, p.ownerId, spec)
    if not on.accounts:
        # A typed amount, or none of its accounts left: there is no balance to compare,
        # never on track with nothing to show it (S6.7.3).
        return untracked
    seen = (
        None
        if viewer == p.ownerId
        else {a.id for a, _ in access.accounts(s, viewer)} & {a.id for a in on.accounts}
    )
    totals: dict[dt.date, Decimal] = {}
    theirs: dict[dt.date, Decimal] = {}
    step = max(1, (today - start).days // 60)
    for a in on.accounts:
        for day, value in _grown_series(s, a, start, today, step):
            totals[day] = totals.get(day, Decimal(0)) + value
            if seen is not None and a.id in seen:
                theirs[day] = theirs.get(day, Decimal(0)) + value
    # The actual balances stay exact (S6.9); the band is the model's, to the cent. Each series
    # starts on the baseline's day, so every point is its day or later.
    points = sorted(totals.items())
    if not points:
        # Built on what a projection leaves out alone (a loan): no balance to track it
        # against, untracked as a typed amount is (S6.7.3, S6.4.2.2).
        return untracked
    # The baseline grows from the balance the day it was set; prices that arrive later that
    # day move the start, so the band is anchored on the first actual balance.
    # A baseline is made of a fan worked out, two years at least.
    first = Decimal(repr(base["p50"][0]))
    scale = points[0][1] / first if first > 0 and points[0][1] > 0 else Decimal(1)
    band = []
    for d, _ in points:
        lo, mid, hi = widened(*(Decimal(repr(v)) * scale for v in _on_baseline(base, start, d)))
        band.append((d, lo.quantize(CENTS), mid.quantize(CENTS), hi.quantize(CENTS)))
    _, lo, _, hi = band[-1]
    value = points[-1][1]
    status = "behind" if value < lo else "ahead" if value > hi else "on track"
    if seen is not None and len(seen) < len(on.accounts):
        return {
            "status": status,
            "points": [(d.isoformat(), theirs[d]) for d in sorted(theirs)],
            "band": [],
            "baseline": base,
            "since": start.isoformat(),
            "partial": True,
        }
    return {
        "status": status,
        "points": [(d.isoformat(), v) for d, v in points],
        "band": [(d.isoformat(), lo, mid, hi) for d, lo, mid, hi in band],
        "baseline": base,
        "since": start.isoformat(),
    }


def visible(s: Session, user_id: str) -> list[tuple[Projection, access.Perms]]:
    """The projections the user reads (ProjectionAccess), by name, with what they hold."""
    return access.listing(s, Projection, user_id, sorting="default")
