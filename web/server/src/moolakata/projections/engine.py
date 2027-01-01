"""The projection models (requirements S6.4, S6.9): deterministic and Monte Carlo, run on the
server with NumPy, seeded so the same inputs give the same figures, returning percentiles per
year and the goal's answer. A model, not a forecast.

Each year: the balance grows by that year's mix of its asset classes' returns (the mix it
starts from, moving along its Mix over Time's points, S6.4.3), less fees; before
retirement (or until the target date) contributions are added, rising each year by their
growth; after retirement the withdrawal is taken, less what other income (Social Security, a
pension) covers. A class's yearly return is drawn log-normal from its expected return and
volatility, independently of the others; or, drawing from past years, every class of a run's
year takes what it returned in one whole past year of the span, a class without that year
drawn log-normal (S6.4.2.5). The bitcoin in a projection can follow a published
model instead: the model sets its median growth year by year and the crypto volatility spreads
it; a model with bear, base and bull cases gives those three paths in place of a fan.

A retirement's money is projected in three buckets by how it is taxed (S6.5): taxable,
tax-deferred and tax-free, with RMDs taken first and each year's need grossed up so it is met
after tax (`Buckets`).
"""

import hashlib
import itertools
import json
from dataclasses import dataclass, field

import numpy as np

from . import bitcoin

PERCENTILES = (10, 25, 50, 75, 90)
RUNS = 1000
# The three buckets a retirement's money is projected in, by how it is taxed (S6.5), and the
# Draw From order a projection starts with.
BUCKETS = ("taxable", "deferred", "free")
CENT = 0.005  # half a cent: a need short by less is paid in full (S6.4.2.1)


@dataclass
class Buckets:
    """A retirement's money by how it is taxed (S6.5), in today's dollars: the taxable money
    and its cost basis, each person's tax-deferred money (whose age sets its RMDs), and the
    tax-free money; the order needs are drawn from; the user's two rates, as fractions; each
    person's RMD distribution period for each year, 0 in a year they take none; and the share
    of each year's contribution that goes to the taxable money, each person's tax-deferred
    money and the tax-free (S6.1.2), all of it taxable unless given."""

    taxable: float
    basis: float
    deferred: list[float]
    free: float
    order: tuple[str, ...] = BUCKETS
    income_rate: float = 0.0
    gains_rate: float = 0.0
    periods: list[list[float]] = field(default_factory=list)
    split: tuple[float, list[float], float] | None = None

    @property
    def total(self) -> float:
        return self.taxable + sum(self.deferred) + self.free

    def shares(self) -> tuple[float, list[float], float]:
        """How a year's contribution is split among the buckets: as given, all of it taxable
        when nothing is."""
        if self.split is None:
            return 1.0, [0.0 for _ in self.deferred], 0.0
        return self.split


@dataclass
class Plan:
    """What one run of the model needs, every amount in today's dollars, yearly."""

    start: float
    weights: dict[str, float]  # asset class → share of the balance, summing to 1
    returns: dict[str, float]  # expected yearly return, as a fraction
    vols: dict[str, float]
    inflation: float
    fees: float
    first_year: int
    years: int  # how many years to run, the first being this one
    contribution: float = 0.0  # a year, in the first year
    contribution_growth: float = 0.0
    contribute_years: int = 0  # years contributions are made
    # The share of the last of those years that is saved, when saving stops mid-year (school
    # starts on Sep 1): its contribution is that share of a year's.
    contribute_part: float = 1.0
    last_part: float = 1.0  # the share of the last year that counts, for a date mid-year
    withdraw_from: int | None = None  # the year index withdrawals start, if any
    withdrawal: dict = field(default_factory=dict)  # method, amount (a year) or percent
    # (from index, a year before tax, inflates, the share of it taxed at the income rate)
    income: list[tuple[int, float, bool, float]] = field(default_factory=list)
    # A bitcoin model's growth into each year, as `growth_by_year` gives it (index 0 today's);
    # None for a year after a target's, which the crypto assumption grows (S6.3.1.6).
    crypto_path: list[float | None] | None = None
    bitcoin_share: float = 1.0  # of the crypto, the part the model drives
    runs: int = RUNS
    seed: int = 0
    # A retirement's money in its three buckets (S6.5); None projects one balance, before tax.
    buckets: Buckets | None = None
    # Its Mix over Time (S6.4.3): each point's time in years from today and its mix, as
    # `weights` is; none keeps `weights` for the whole run.
    glide: list[tuple[float, dict[str, float]]] = field(default_factory=list)
    # Drawing from past years (S6.4.2.5): each class's return in each year of the span, as
    # `pastreturns.span_returns` gives them; None draws every class log-normal.
    past: dict[str, list[float | None]] | None = None


@dataclass
class Result:
    years: list[int]
    percentiles: dict[int, list[float]]  # nominal
    real: dict[int, list[float]]  # in today's dollars
    lasted: float  # share of runs never running out
    final: np.ndarray  # each run's final balance (nominal)
    at: np.ndarray  # runs × years balances (nominal)
    expected: list[float]  # the deterministic path at expected returns
    # With buckets (S6.5): each run's taxes over the years (nominal), the median run's balance
    # in each bucket by year, and the median run's taxes on its withdrawals and RMDs over the
    # years in today's dollars, the figure the answer names.
    taxes: np.ndarray | None = None
    by_bucket: dict[str, list[float]] | None = None
    median_taxes: float | None = None
    # The mix held each year (S6.4.3.4), index 0 the one it starts from: every run's alike, as
    # each year's growth is by the plan's mix, never by how a run's classes drifted.
    mix: list[dict[str, float]] = field(default_factory=list)


@dataclass
class Sim:
    """What a simulation gives: the total balance by run and year, whether each run lasted,
    and with buckets each run's taxes (nominal, and in today's dollars) and its balance in each
    bucket by year."""

    path: np.ndarray
    alive: np.ndarray
    taxes: np.ndarray | None = None
    by_bucket: dict[str, np.ndarray] | None = None
    taxes_real: np.ndarray | None = None


def seed_of(*parts) -> int:
    return int.from_bytes(
        hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).digest()[:4],
        "big",
    )


def growth_by_year(prices: list[float | None]) -> list[float | None]:
    """A model's price each year, from this one, as the growth that brings the balance to
    that year: index t is year t's over year t − 1's, as the simulation grows year t, and
    index 0 is 1, today's balance not grown (S6.4.2.3). None for a year the model has no price
    for, past a target's year (S6.3.1.6)."""
    return [
        1.0,
        *(None if a is None or b is None else b / a for a, b in itertools.pairwise(prices)),
    ]


def _followed(path: list[float | None], years: int) -> tuple[np.ndarray, np.ndarray]:
    """A model's growth for each year, 1 where it has none, and which years it has one."""
    given = [g is not None for g in path[:years]]
    return np.array([g if g is not None else 1.0 for g in path[:years]]), np.array(given)


def _lognormal(rng, mean: float, vol: float, shape) -> np.ndarray:
    """Yearly returns with this arithmetic mean and volatility, never below −100%."""
    if vol <= 0:
        return np.full(shape, mean)
    s2 = np.log(1 + (vol / (1 + mean)) ** 2)
    m = np.log(1 + mean) - s2 / 2
    return np.exp(rng.normal(m, np.sqrt(s2), shape)) - 1


def mix_at(start: dict[str, float], points: list[tuple[float, dict[str, float]]],
           when: float) -> dict[str, float]:  # fmt: skip
    """The mix `when` years from today, 0 or more (S6.4.3.1): from the mix it starts from,
    evenly to the first point by its time, then from point to point; past the last, the last
    holds. A point passed (before today) is left behind, the path starting from `start` toward
    the next; with every point passed, the last holds from today. A point today sets the start.
    Points come in their order (a save refuses any other); two at one time, the later one holds
    from it."""
    ahead = [(t, m) for t, m in points if t >= 0]
    if not ahead:
        return dict(points[-1][1]) if points else dict(start)
    knots = [(0.0, start), *ahead]
    # The last knot at or before `when`: a point today stands in for the start.
    k = max(i for i, (t, _) in enumerate(knots) if t <= when)
    if k == len(knots) - 1:
        return dict(knots[k][1])
    (t0, a), (t1, b) = knots[k], knots[k + 1]
    f = (when - t0) / (t1 - t0)
    classes = [*a, *(c for c in b if c not in a)]
    return {c: a.get(c, 0.0) * (1 - f) + b.get(c, 0.0) * f for c in classes}


def mix_by_year(plan: Plan) -> list[dict[str, float]]:
    """The mix held each year, index t the one t years from today, which year t + 1 grows by
    (S6.4.3.2): index 0 is the mix it starts from, or a point today's."""
    return [mix_at(plan.weights, plan.glide, float(t)) for t in range(plan.years)]


def _class_weights(plan: Plan) -> dict[str, np.ndarray]:
    """Each asset class's share of the balance as each year grows (S6.4.3.2), by year index as
    `_returns` draws them: year t by the mix held at its start, t − 1 years from today (index 0,
    today's balance, is not grown). The classes in the order the start lists them, then any a
    point brings, so a projection with no points draws its returns as it always has; a class
    held in no year draws none."""
    if not plan.glide:
        return {c: np.full(plan.years, w) for c, w in plan.weights.items()}
    held = mix_by_year(plan)
    order = list(plan.weights)
    for _, m in plan.glide:
        order += [c for c in m if c not in order]
    at_start = [held[max(t - 1, 0)] for t in range(plan.years)]
    return {c: np.array([m.get(c, 0.0) for m in at_start]) for c in order}


def drawn_years(plan: Plan, rng, runs: int) -> np.ndarray | None:
    """Drawing from past years (S6.4.2.5): for each run and year, the index of the year of the
    span it draws, each as likely; None drawing log-normal. Drawn before any class's returns,
    so every class of a run's year takes the same one."""
    if plan.past is None:
        return None
    span = max(len(v) for v in plan.past.values())
    return rng.integers(0, span, (runs, plan.years))


def _past(plan: Plan, cls: str, which: np.ndarray, rng, runs: int) -> np.ndarray:
    """A class's returns from the drawn years: a year it has none of drawn log-normal from its
    assumptions, as the others take that year (S6.4.2.5.1)."""
    col = np.array([np.nan if v is None else v for v in plan.past[cls]])
    got = col[which]
    gaps = np.isnan(got)
    if gaps.any():
        assumed = _lognormal(rng, plan.returns[cls], plan.vols[cls], (runs, plan.years))
        got = np.where(gaps, assumed, got)
    return got


def _returns(plan: Plan, rng, runs: int) -> np.ndarray:
    total = np.zeros((runs, plan.years))
    which = drawn_years(plan, rng, runs)
    for cls, w in _class_weights(plan).items():
        if (w <= 0).all():
            continue
        # Every class is one the assumptions hold a return and a volatility for (S6.3).
        mean, vol = plan.returns[cls], plan.vols[cls]
        if which is not None and cls in plan.past:
            # A whole past year, each year's mix applied to it (S6.4.2.5, S6.4.2.5.3).
            drawn = _past(plan, cls, which, rng, runs)
        elif cls == "crypto" and plan.crypto_path is not None:
            # The bitcoin: the model's median growth each year, spread by the crypto
            # volatility; other coins keep the crypto assumption (S6.3.1).
            ratios, followed = _followed(plan.crypto_path, plan.years)
            s2 = np.log(1 + vol**2)
            noise = np.exp(rng.normal(-s2 / 2, np.sqrt(s2), (runs, plan.years)))
            share = plan.bitcoin_share
            drawn = share * (ratios[None, :] * noise - 1)
            if share < 1 or not followed.all():
                # Other coins, and every coin after a target's year, by the crypto assumption.
                assumed = _lognormal(rng, mean, vol, (runs, plan.years))
                drawn = np.where(followed[None, :], drawn + (1 - share) * assumed, assumed)
        else:
            drawn = _lognormal(rng, mean, vol, (runs, plan.years))
        total += w[None, :] * drawn
    return total


def expected_rates(plan: Plan) -> np.ndarray:
    """Each year's expected return by its mix (S6.4.3.2), less fees, by year index as the
    growth is: the assumptions' returns alone, no bitcoin model."""
    out = np.zeros(plan.years)
    for cls, w in _class_weights(plan).items():
        out += w * plan.returns[cls]
    return out - plan.fees


def _expected_return(plan: Plan) -> np.ndarray:
    out = np.zeros(plan.years)
    for cls, w in _class_weights(plan).items():
        if cls == "crypto" and plan.crypto_path is not None:
            share, mean = plan.bitcoin_share, plan.returns[cls]
            ratios, followed = _followed(plan.crypto_path, plan.years)
            out += w * np.where(followed, share * (ratios - 1) + (1 - share) * mean, mean)
        else:
            out += w * plan.returns[cls]
    return out


def _growth(plan: Plan, rets: np.ndarray, t: int) -> np.ndarray:
    """Year t's growth of each run's balance: its return less fees, the last year counting its
    part. The returns are drawn by year (`_returns`), so a mix that changes by year changes
    only them."""
    part = plan.last_part if t == plan.years - 1 else 1.0
    return (1 + rets[:, t] * part) * (1 - plan.fees * part)


def _contribution(plan: Plan, t: int) -> float:
    """Year t's contribution: rising by its growth, the last year of saving counting its share
    of the year, and a date mid-year its part (S6.1.2, S6.4.2.1)."""
    if t > plan.contribute_years:
        return 0.0
    part = plan.last_part if t == plan.years - 1 else 1.0
    share = part * (plan.contribute_part if t == plan.contribute_years else 1.0)
    return plan.contribution * (1 + plan.contribution_growth) ** (t - 1) * share


def _need(plan: Plan, t: int, bal: np.ndarray, kept: dict) -> np.ndarray:
    """A retirement's need in year t (S6.2.1), less what other income covers after its tax:
    the 4% rule's 4% of the balance at retirement, then rising with prices; a fixed amount
    rising with them; or a percentage of the year's balance. An income's taxed share pays the
    income rate (S6.5.2). `kept` holds the first year's amount."""
    prices = (1 + plan.inflation) ** t
    method = plan.withdrawal["method"]
    if method == "percent":
        need = bal * plan.withdrawal["percent"] / 100
    else:
        if "first" not in kept:
            kept["first"] = (
                bal * 0.04 / prices
                if method == "fourPercent"
                else np.full(bal.shape, float(plan.withdrawal["amount"]))
            )
        need = kept["first"] * prices
    rate = plan.buckets.income_rate if plan.buckets is not None else 0.0
    income = sum(
        (
            amt * (prices if inflates else 1) * (1 - taxed * rate)
            for start, amt, inflates, taxed in plan.income
            if t >= start
        ),
        0.0,
    )
    return np.maximum(0, need - income)


def _withdrawing(plan: Plan, t: int) -> bool:
    return plan.withdraw_from is not None and t >= plan.withdraw_from


def _simulate(plan: Plan, rets: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Index 0 is today's balance; index t the balance t years on, after that year's growth,
    fees, contribution and withdrawal."""
    sim = simulate(plan, rets)
    return sim.path, sim.alive


def simulate(plan: Plan, rets: np.ndarray) -> Sim:
    """The runs, year by year: one balance, or a retirement's three buckets (S6.5)."""
    if plan.buckets is not None:
        return _simulate_buckets(plan, plan.buckets, rets)
    runs = rets.shape[0]
    bal = np.full(runs, plan.start, dtype=float)
    path = np.zeros((runs, plan.years))
    path[:, 0] = bal
    # A run lasts while it pays each year's need in full, to the cent, whatever is left after:
    # one with nothing to pay lasts, whatever it holds (S6.4.2.1).
    alive = np.ones(runs, dtype=bool)
    kept: dict = {}
    for t in range(1, plan.years):
        bal = bal * _growth(plan, rets, t) + _contribution(plan, t)
        if _withdrawing(plan, t):
            if plan.withdrawal["method"] == "costs":
                # An education goal: each year of school's cost, rising with its own
                # inflation, until school ends; whatever is left over stays.
                if t < plan.withdraw_from + plan.withdrawal["years"]:
                    cost = plan.withdrawal["amount"] * (1 + plan.withdrawal["growth"]) ** t
                    bal = bal - cost
                    alive &= bal >= -CENT
            else:
                bal = bal - _need(plan, t, bal, kept)
                alive &= bal >= -CENT
        bal = np.maximum(bal, 0.0)
        path[:, t] = bal
    return Sim(path, alive)


def _ratio(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """a over b, run by run, 0 where b holds nothing."""
    return np.divide(a, b, out=np.zeros_like(a), where=b > 0)


def _simulate_buckets(plan: Plan, b: Buckets, rets: np.ndarray) -> Sim:
    """A retirement's three buckets, apart (S6.5). Each grows by the year's return less fees;
    a contribution is split among them as given. From a person's RMD age, their RMD comes
    out of their tax-deferred money first, its tax at the income rate, what is left paying the
    year's need, and any more reinvested in the taxable bucket. The rest of the need is drawn
    from the buckets in the Draw From order, each grossed up so the need is met after tax:
    tax-deferred money at the income rate; taxable money at the gains rate on its gain's
    share, which starts from today's unrealized gain and grows with the returns; tax-free
    money untaxed. A bucket with nothing left passes to the next."""
    runs = rets.shape[0]
    people = len(b.deferred)
    taxable = np.full(runs, b.taxable, dtype=float)
    basis = np.full(runs, b.basis, dtype=float)
    deferred = np.array([np.full(runs, d, dtype=float) for d in b.deferred]).reshape(people, runs)
    free = np.full(runs, b.free, dtype=float)
    share_t, share_d, share_f = b.shares()
    paths = {k: np.zeros((runs, plan.years)) for k in BUCKETS}
    taxes = np.zeros(runs)
    real = np.zeros(runs)
    alive = np.ones(runs, dtype=bool)
    kept: dict = {}

    def record(t: int) -> None:
        paths["taxable"][:, t] = taxable
        paths["deferred"][:, t] = deferred.sum(axis=0)
        paths["free"][:, t] = free

    record(0)
    for t in range(1, plan.years):
        # An RMD is of the balance at the end of the year before (S6.5).
        prior = deferred.copy()
        g = _growth(plan, rets, t)
        taxable, deferred, free = taxable * g, deferred * g, free * g
        c = _contribution(plan, t)
        taxable, basis, free = taxable + c * share_t, basis + c * share_t, free + c * share_f
        for k in range(people):
            deferred[k] += c * share_d[k]
        need = (
            _need(plan, t, taxable + deferred.sum(axis=0) + free, kept)
            if _withdrawing(plan, t)
            else np.zeros(runs)
        )
        rmd = np.zeros(runs)
        for k in range(people):
            period = b.periods[k][t] if k < len(b.periods) and t < len(b.periods[k]) else 0.0
            if period > 0:
                taken = np.minimum(prior[k] / period, deferred[k])
                deferred[k] -= taken
                rmd += taken
        tax = rmd * b.income_rate
        cash = rmd - tax
        paid = np.minimum(cash, need)
        left = need - paid
        # An RMD beyond the year's need, after its tax, is reinvested in taxable money.
        taxable, basis = taxable + cash - paid, basis + cash - paid
        for bucket in b.order:
            if bucket == "taxable":
                # Its gain's share: none at a loss, or with nothing held.
                held_basis = _ratio(basis, taxable)
                gain = np.where(taxable > 0, np.clip(1 - held_basis, 0, 1), 0)
                rate = b.gains_rate * gain
                take = np.minimum(left / (1 - rate), taxable)
                basis = basis - take * held_basis
                taxable = taxable - take
                tax, left = tax + take * rate, left - take * (1 - rate)
            elif bucket == "deferred":
                held = deferred.sum(axis=0)
                take = np.minimum(left / (1 - b.income_rate), held)
                # Each person's tax-deferred money gives its share of what is taken.
                for k in range(people):
                    deferred[k] -= take * _ratio(deferred[k], held)
                tax, left = tax + take * b.income_rate, left - take * (1 - b.income_rate)
            else:
                take = np.minimum(left, free)
                free, left = free - take, left - take
        alive &= left <= CENT
        taxes += tax
        real += tax / (1 + plan.inflation) ** t
        taxable, basis = np.maximum(taxable, 0.0), np.maximum(basis, 0.0)
        deferred, free = np.maximum(deferred, 0.0), np.maximum(free, 0.0)
        record(t)
    path = paths["taxable"] + paths["deferred"] + paths["free"]
    return Sim(path, alive, taxes, paths, real)


def run(plan: Plan) -> Result:
    rng = np.random.default_rng(plan.seed)
    rets = _returns(plan, rng, plan.runs)
    sim = simulate(plan, rets)
    path, alive = sim.path, sim.alive
    exp_path, _ = _simulate(plan, _expected_return(plan)[None, :].repeat(1, axis=0))
    years = [plan.first_year + t for t in range(plan.years)]
    deflate = np.array([(1 + plan.inflation) ** t for t in range(plan.years)])
    pct = {p: np.percentile(path, p, axis=0).tolist() for p in PERCENTILES}
    real = {p: (np.array(v) / deflate).tolist() for p, v in pct.items()}
    by_bucket = median_taxes = None
    if sim.by_bucket is not None:
        # The one middle run, whose buckets and taxes are shown together (S6.5.5).
        median = median_run(path)
        by_bucket = {k: v[median].tolist() for k, v in sim.by_bucket.items()}
        median_taxes = float(sim.taxes_real[median])
    return Result(
        years=years,
        percentiles=pct,
        real=real,
        lasted=float(alive.mean()),
        final=path[:, -1],
        at=path,
        expected=exp_path[0].tolist(),
        taxes=sim.taxes,
        by_bucket=by_bucket,
        median_taxes=median_taxes,
        mix=mix_by_year(plan),
    )


def median_run(path: np.ndarray) -> int:
    """The median run (S6.5): the middle one by its final balance, runs that end alike (at $0)
    ranked by how much they held over the years, so one that lasted longer ranks higher."""
    order = np.lexsort((path.sum(axis=1), path[:, -1]))
    return int(order[len(order) // 2])


def scenario_paths(plan: Plan, model: str, figures: dict, btc_now: float) -> dict[str, list]:
    """For a model with bear, base and bull cases: the three paths, each at expected returns
    for everything else."""
    found = bitcoin.scenarios(model, figures)
    if found is None:
        return {}
    year, targets = found
    out = {}
    years = [plan.first_year + t for t in range(plan.years)]
    for name, target in zip(("bear", "base", "bull"), targets, strict=True):
        prices = [bitcoin.toward(btc_now, plan.first_year, target, year, y) for y in years]
        p = Plan(**{**plan.__dict__, "crypto_path": growth_by_year(prices)})
        path, _ = _simulate(p, _expected_return(p)[None, :])
        out[name] = path[0].tolist()
    return out


DOUBLINGS = 40  # how far the search for a saving that is enough goes: 2**40 times the target
PRECISION = 1.0  # a year's saving, to the dollar


def needed_saving(plan: Plan, target: float, at_index: int, chance: float = 0.9) -> float | None:
    """The yearly saving that reaches the target by its date with this chance, to the dollar,
    on a smaller number of runs from the same seed; None when no saving does: a date of today,
    or more than the search goes to. The bound is doubled until it is enough, then
    halved toward the least that is: a bound assumed enough was wrong for a date under a
    year away, where a year's saving counts only its part."""
    if at_index < 1:
        return None  # today's balance: no saving changes it
    trial = Plan(**{**plan.__dict__, "runs": 400})
    rng = np.random.default_rng(plan.seed)
    rets = _returns(trial, rng, trial.runs)

    def reaches(saving: float) -> bool:
        path, _ = _simulate(Plan(**{**trial.__dict__, "contribution": saving}), rets)
        return bool((path[:, at_index] >= target).mean() >= chance)

    if reaches(0.0):
        return 0.0  # so the target is above every balance, and above 0
    lo, hi = 0.0, target
    for _ in range(DOUBLINGS):
        if reaches(hi):
            break
        lo, hi = hi, hi * 2
    else:
        return None
    # No mutant differs: >= halves once more, and hi still reaches it, within the precision.
    while hi - lo > PRECISION:  # pragma: no mutate
        mid = (lo + hi) / 2
        if reaches(mid):
            hi = mid
        else:
            lo = mid
    return hi
