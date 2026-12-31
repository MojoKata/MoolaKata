"""The bitcoin models' published figures (requirements S6.3.1, S16.19): kept once, not by tax
year, shipped with MoolaKata and updated with it (a refit of a curve, a new target), which an
admin corrects in Settings › Bitcoin Models if a source publishes a new figure before an update.

Each figure is one value: a coefficient (any number) or a target (an amount above zero), under
its model, which names its source.
"""

import json
import math
from dataclasses import dataclass

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from ..store.entities.projections import ModelFigure
from ..store.sortings import ordered


@dataclass(frozen=True)
class Model:
    key: str
    name: str
    source: str


@dataclass(frozen=True)
class Figure:
    key: str
    label: str
    kind: str  # number (a coefficient) or money (a target)
    model: str


MODELS = [
    Model(
        "powerLaw",
        "Power law",
        "Santostasi's fit: price = A × days since the genesis block ^ n",
    ),
    Model(
        "logRegression",
        "Log regression",
        "The rainbow chart's curve: log10(price) = a × ln(days) − b",
    ),
    Model("stockToFlow", "Stock-to-flow", "PlanB (2019): market value = e^a × SF^b"),
    Model("saylor", "Saylor, 2045", "Michael Saylor, Bitcoin24 (2024)"),
    Model("ark", "ARK, 2030", "ARK Invest, Big Ideas (2025)"),
]

FIGURES = [
    Figure("powerLawA", "A", "number", "powerLaw"),
    Figure("powerLawN", "n", "number", "powerLaw"),
    Figure("logRegressionA", "a", "number", "logRegression"),
    Figure("logRegressionB", "b", "number", "logRegression"),
    Figure("stockToFlowA", "a", "number", "stockToFlow"),
    Figure("stockToFlowB", "b", "number", "stockToFlow"),
    Figure("saylorBear", "Bear", "money", "saylor"),
    Figure("saylorBase", "Base", "money", "saylor"),
    Figure("saylorBull", "Bull", "money", "saylor"),
    Figure("arkBear", "Bear", "money", "ark"),
    Figure("arkBase", "Base", "money", "ark"),
    Figure("arkBull", "Bull", "money", "ark"),
]
BY_KEY = {f.key: f for f in FIGURES}

SHIPPED: dict[str, float] = {
    "powerLawA": 1e-17,
    "powerLawN": 5.8,
    "logRegressionA": 2.66167155,
    "logRegressionB": 17.91837619,
    "stockToFlowA": 14.6,
    "stockToFlowB": 3.3,
    "saylorBear": 3_000_000,
    "saylorBase": 13_000_000,
    "saylorBull": 49_000_000,
    "arkBear": 500_000,
    "arkBase": 1_200_000,
    "arkBull": 2_400_000,
}

# A model's targets, its bear below its base and its base below its bull.
CASES = {
    "saylor": ("saylorBear", "saylorBase", "saylorBull"),
    "ark": ("arkBear", "arkBase", "arkBull"),
}


def _rows(s: Session) -> list[ModelFigure]:
    q = select(ModelFigure).where(ModelFigure.deleted == false())
    return list(s.scalars(ordered(q, "default")))


def figures(s: Session) -> dict[str, float]:
    """Every figure, with any admin's corrections."""
    out = dict(SHIPPED)
    for row in _rows(s):
        if row.key in BY_KEY:
            out[row.key] = json.loads(row.value)
    return out


def corrected(s: Session) -> set[str]:
    return {r.key for r in _rows(s)}


class Invalid(ValueError):
    """A figure's refusal: the code of its words (S17.3.11)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def check(key: str, value) -> float:
    """One figure's own refusal: a coefficient is a number; a target, an amount above zero."""
    f = BY_KEY.get(key)
    if f is None:
        raise Invalid("figure-unknown")
    number = isinstance(value, int | float) and not isinstance(value, bool)
    if f.kind == "money" and not (number and math.isfinite(value) and value > 0):
        raise Invalid("target-invalid")
    if not number or not math.isfinite(value):
        raise Invalid("figure-not-number")
    return value


def out_of_order(values: dict[str, float]) -> list[tuple[str, str]]:
    """The models whose bear is not below their base, or base below their bull: each its name
    and its base's key, the figure a refusal names (S12.15.4)."""
    return [
        (m.name, CASES[m.key][1])
        for m in MODELS
        if m.key in CASES
        and not values[CASES[m.key][0]] < values[CASES[m.key][1]] < values[CASES[m.key][2]]
    ]
