"""Tax-aware buckets (requirements S6.5): the model's three buckets, their RMDs, the Draw From
order and the gross-up, over plain data with no returns unless a test gives them, so each
figure is worked out by hand; and the pure pieces around them (the RMD age and table, which
account is which, the inputs' refusals)."""

from decimal import Decimal

import numpy as np
import pytest

from moolakata import words as msg
from moolakata.projections import buckets, engine, taxtables

FIRST = 2026


def _plan(b: engine.Buckets, years: int = 3, need: float = 0.0, **given) -> engine.Plan:
    """A retirement withdrawing `need` a year from the first year on, no returns, fees,
    inflation or spread unless given."""
    fields = dict(
        start=b.total, weights={"cash": 1.0}, returns={"cash": 0.0}, vols={"cash": 0.0},
        inflation=0.0, fees=0.0, first_year=FIRST, years=years, withdraw_from=1,
        withdrawal={"method": "fixed", "amount": need}, buckets=b,
    )  # fmt: skip
    return engine.Plan(**{**fields, **given})


def _run(plan: engine.Plan, growth: float = 0.0) -> engine.Sim:
    return engine.simulate(plan, np.full((1, plan.years), growth))


def _b(taxable=0.0, basis=None, deferred=(0.0,), free=0.0, **given) -> engine.Buckets:
    return engine.Buckets(
        taxable=taxable,
        basis=taxable if basis is None else basis,
        deferred=list(deferred),
        free=free,
        **given,
    )


def _at(sim: engine.Sim, t: int) -> tuple[float, float, float]:
    return tuple(round(float(sim.by_bucket[k][0, t]), 6) for k in engine.BUCKETS)


# ---------- each bucket alone


def test_tax_free_money_is_drawn_untaxed():
    sim = _run(_plan(_b(free=1000.0), need=100))
    assert _at(sim, 1) == (0.0, 0.0, 900.0) and _at(sim, 2) == (0.0, 0.0, 800.0)
    assert sim.taxes.tolist() == [0.0] and sim.alive.tolist() == [True]


def test_tax_deferred_money_is_grossed_up_at_the_income_rate():
    """A $750 need at 25% takes $1,000: $250 of tax, $750 met."""
    sim = _run(_plan(_b(deferred=[10000.0], income_rate=0.25), years=2, need=750))
    assert _at(sim, 1) == (0.0, 9000.0, 0.0)
    assert sim.taxes.tolist() == [pytest.approx(250.0)]


def test_taxable_money_with_no_gain_is_drawn_untaxed():
    sim = _run(_plan(_b(taxable=1000.0, gains_rate=0.2), years=2, need=100))
    assert _at(sim, 1) == (900.0, 0.0, 0.0) and sim.taxes.tolist() == [0.0]


def test_taxable_money_pays_the_gains_rate_on_its_gains_share():
    """$1,000 held for a $500 basis: half of what is drawn is gain, taxed at 20%, a tax of 10%
    of the draw; a $90 need takes $100."""
    sim = _run(_plan(_b(taxable=1000.0, basis=500.0, gains_rate=0.2), years=2, need=90))
    assert _at(sim, 1) == (900.0, 0.0, 0.0)
    assert sim.taxes.tolist() == [pytest.approx(10.0)]


def test_the_gains_share_grows_with_the_returns():
    """No gain today; a year of 100% growth makes half of the balance gain, so the second
    year's draw pays tax where the first year's did not, before growth."""
    b = _b(taxable=1000.0, gains_rate=0.2)
    grown = _run(_plan(b, years=2, need=90), growth=1.0)
    # $2,000 held for $1,000 paid: a $90 need takes $100, its $50 of gain paying $10.
    assert _at(grown, 1) == (1900.0, 0.0, 0.0)
    assert grown.taxes.tolist() == [pytest.approx(10.0)]


def test_a_loss_counts_no_gain():
    sim = _run(_plan(_b(taxable=1000.0, basis=2000.0, gains_rate=0.2), years=2, need=100))
    assert _at(sim, 1) == (900.0, 0.0, 0.0) and sim.taxes.tolist() == [0.0]


# ---------- mixes, the order and an empty bucket


@pytest.mark.parametrize(
    ("order", "after"),
    [
        (("taxable", "deferred", "free"), (0.0, 1000.0, 1000.0)),
        (("deferred", "taxable", "free"), (1000.0, 0.0, 1000.0)),
        (("free", "deferred", "taxable"), (1000.0, 1000.0, 0.0)),
    ],
)
def test_needs_are_drawn_in_the_draw_from_order(order, after):
    b = _b(taxable=1000.0, deferred=[1000.0], free=1000.0, order=order)
    assert _at(_run(_plan(b, years=2, need=1000)), 1) == after


def test_a_bucket_run_out_passes_to_the_next_grossed_up_there():
    """$300 taxable, then tax-deferred at 25%: the other $600 of a $900 need takes $800."""
    b = _b(taxable=300.0, deferred=[5000.0], income_rate=0.25)
    sim = _run(_plan(b, years=2, need=900))
    assert _at(sim, 1) == (0.0, 4200.0, 0.0)
    assert sim.taxes.tolist() == [pytest.approx(200.0)] and sim.alive.tolist() == [True]


def test_an_empty_bucket_first_in_the_order_passes_at_once():
    b = _b(deferred=[0.0], free=1000.0, order=("deferred", "taxable", "free"))
    assert _at(_run(_plan(b, years=2, need=100)), 1) == (0.0, 0.0, 900.0)


def test_a_need_no_bucket_meets_after_tax_fails_the_run():
    """$1,000 tax-deferred at 25% meets $750: a $760 need is short, by $10."""
    b = _b(deferred=[1000.0], income_rate=0.25)
    assert _run(_plan(b, years=2, need=750)).alive.tolist() == [True]
    assert _run(_plan(b, years=2, need=760)).alive.tolist() == [False]


def test_with_zero_rates_the_buckets_are_the_one_balance():
    """No tax: the total of the buckets is the single balance, year by year, at any returns,
    contributions and withdrawals; nothing taxed."""
    b = _b(taxable=40000.0, basis=10000.0, deferred=[30000.0, 20000.0], free=10000.0)
    given = dict(years=30, need=6000.0, contribution=5000.0, contribute_years=10,
                 withdraw_from=11)  # fmt: skip
    plan = _plan(b, **given)
    rets = np.random.default_rng(3).normal(0.05, 0.1, (50, plan.years))
    sim = engine.simulate(plan, rets)
    one = engine.simulate(engine.Plan(**{**plan.__dict__, "buckets": None}), rets)
    assert np.allclose(sim.path, one.path) and (sim.alive == one.alive).all()
    assert sim.taxes.tolist() == [0.0] * 50


# ---------- contributions


def test_a_contribution_is_split_as_the_money_is_today():
    b = _b(taxable=500.0, deferred=[300.0, 100.0], free=100.0)
    sim = _run(_plan(b, years=2, contribution=1000.0, contribute_years=1, withdraw_from=None))
    assert _at(sim, 1) == (1000.0, 800.0, 200.0)


def test_with_nothing_held_a_contribution_is_taxable_and_its_own_basis():
    b = _b(gains_rate=0.5)
    sim = _run(_plan(b, years=3, contribution=1000.0, contribute_years=1, withdraw_from=2,
                     need=100))  # fmt: skip
    assert _at(sim, 1) == (1000.0, 0.0, 0.0)
    assert _at(sim, 2) == (900.0, 0.0, 0.0) and sim.taxes.tolist() == [0.0]


# ---------- RMDs


def _rmd(birth: int, years: int) -> list[float]:
    return buckets.periods(birth, FIRST, years)


def test_no_rmd_before_the_required_age_and_one_from_it():
    """Born 1953, 73 in 2026: an RMD each year from the first projected (2027, at 74), the
    year-end balance before over the table's period."""
    b = _b(deferred=[26500.0], periods=[_rmd(1953, 3)], income_rate=0.0)
    sim = _run(_plan(b, withdraw_from=None))
    first = 26500.0 / taxtables.UNIFORM_LIFETIME[74]
    assert _at(sim, 1) == (round(first, 6), round(26500.0 - first, 6), 0.0)
    young = _b(deferred=[26500.0], periods=[_rmd(1980, 3)])
    assert _at(_run(_plan(young, withdraw_from=None)), 2) == (0.0, 26500.0, 0.0)


def test_an_rmd_pays_the_need_first_and_its_surplus_after_tax_is_reinvested_taxable():
    """At 80 a $20,200 balance's RMD is $1,000 (period 20.2); taxed 20%, its $800 pays a $500
    need, and $300 goes to taxable money as its own basis: no gain to tax."""
    b = _b(deferred=[20200.0], free=1000.0, periods=[_rmd(FIRST - 79, 2)], income_rate=0.2,
           gains_rate=0.5, order=("free", "taxable", "deferred"))  # fmt: skip
    sim = _run(_plan(b, years=2, need=500))
    assert _at(sim, 1) == (300.0, 19200.0, 1000.0)
    assert sim.taxes.tolist() == [pytest.approx(200.0)]


def test_an_rmd_short_of_the_need_leaves_the_rest_to_the_order():
    b = _b(deferred=[20200.0], free=1000.0, periods=[_rmd(FIRST - 79, 2)], income_rate=0.0,
           order=("free", "taxable", "deferred"))  # fmt: skip
    assert _at(_run(_plan(b, years=2, need=1500)), 1) == (0.0, 19200.0, 500.0)


def test_rmds_are_taken_before_retirement_too():
    b = _b(deferred=[20200.0], periods=[_rmd(FIRST - 79, 2)], income_rate=0.25)
    sim = _run(_plan(b, years=2, withdraw_from=None))
    assert _at(sim, 1) == (750.0, 19200.0, 0.0)


def test_a_couple_takes_each_persons_rmd_from_their_own_age():
    """One past their age, one far from it: only the first's money pays an RMD, and a draw
    beyond it is taken from each as its share of what they hold."""
    b = _b(deferred=[20200.0, 20200.0], periods=[_rmd(FIRST - 79, 2), _rmd(1990, 2)])
    sim = _run(_plan(b, years=2, withdraw_from=None))
    assert _at(sim, 1) == (1000.0, 39400.0, 0.0)
    drawn = _run(_plan(b, years=2, need=3000))
    # The RMD pays $1,000; the other $2,000 comes from both, $19,200 and $20,200 held.
    assert _at(drawn, 1) == (0.0, round(39400.0 - 2000.0, 6), 0.0)


def test_the_rmd_age_follows_the_birth_year():
    assert [taxtables.rmd_age(y) for y in (1945, 1950, 1951, 1959, 1960, 1990)] == [
        72, 72, 73, 73, 75, 75,
    ]  # fmt: skip


def test_the_uniform_lifetime_table_runs_from_72_and_holds_its_last_period_from_120():
    assert taxtables.rmd_period(71) is None and taxtables.rmd_period(72) == 27.4
    assert taxtables.rmd_period(120) == taxtables.rmd_period(130) == 2.0
    periods = [taxtables.UNIFORM_LIFETIME[a] for a in range(72, 121)]
    assert periods == sorted(periods, reverse=True), "each age's period shorter than the last"


def test_periods_are_none_before_the_age_and_never_for_today():
    got = buckets.periods(1960, FIRST, 12)
    # 75 in 2035, index 9.
    assert got[:9] == [0.0] * 9 and got[9:] == [24.6, 23.7, 22.9]
    assert buckets.periods(1940, FIRST, 2)[0] == 0.0


def test_the_first_rmd_is_the_earliest_person_with_tax_deferred_money():
    names, births = ["Jane", "John"], [1979, 1962]
    assert buckets.first_rmd(names, births, [1.0, 1.0], FIRST, 60) == {
        "year": 2037, "name": "John", "age": 75,
    }  # fmt: skip
    assert buckets.first_rmd(names, births, [1.0, 0.0], FIRST, 60)["name"] == "Jane"
    assert buckets.first_rmd(names, births, [0.0, 0.0], FIRST, 60) is None
    assert buckets.first_rmd(names, births, [1.0, 1.0], FIRST, 5) is None, "past the horizon"


# ---------- the median run


def test_the_median_run_is_the_middle_by_final_balance_ties_by_how_long_it_lasted():
    path = np.array([[5, 5, 0], [5, 0, 0], [5, 9, 9], [5, 4, 0], [5, 6, 3]], dtype=float)
    # By final: three at 0 (held 5, 9, 10 over the years), then 3, then 9.
    assert engine.median_run(path) == 0


def test_a_run_gives_the_median_runs_buckets_and_the_median_of_the_taxes():
    b = _b(deferred=[100000.0], income_rate=0.25)
    plan = _plan(b, years=5, need=5000.0, vols={"cash": 0.3}, returns={"cash": 0.05}, runs=9,
                 seed=4)  # fmt: skip
    r = engine.run(plan)
    run = engine.median_run(r.at)
    total = [sum(r.by_bucket[k][t] for k in engine.BUCKETS) for t in range(plan.years)]
    assert total == pytest.approx(r.at[run].tolist())
    assert r.median_taxes == pytest.approx(float(np.median(r.taxes)))
    assert engine.run(_plan(b, buckets=None)).median_taxes is None


# ---------- which money is which


def test_each_account_type_is_its_bucket():
    assert [buckets.bucket_of(t) for t in ("401k", "403b", "457b", "ira")] == ["deferred"] * 4
    assert [buckets.bucket_of(t) for t in ("roth-ira", "hsa")] == ["free"] * 2
    others = ("brokerage", "checking", "crypto-wallet", "precious-metals", "529", "daf")
    assert {buckets.bucket_of(t) for t in others} == {"taxable"}


def test_a_401k_roth_part_is_tax_free_and_deferred_money_is_its_owners():
    D = Decimal
    held = [
        ("a", "brokerage", "Persn_jane", D(1000), D(600)),
        ("b", "401k", "Persn_john", D(1000), D(1000)),
        ("c", "401k", "Persn_jane", D(400), D(400)),
        ("d", "ira", "Persn_sam", D(100), D(100)),  # not one of its people: the first's
        ("e", "roth-ira", "Persn_jane", D(50), D(0)),
    ]
    got = buckets.split(held, ["Persn_jane", "Persn_john"], {"b": 25, "c": None})
    assert got == (D(1000), D(600), [D(500), D(750)], D(300))


def test_the_buckets_a_plan_gets_follow_its_inputs_and_figures():
    figures = {"incomeTaxRate": 22.0, "gainsTaxRate": 15.0}
    got = buckets.plan_buckets(1.0, 1.0, [2.0], 3.0, [1960], {}, figures, FIRST, 3)
    assert (got.order, got.income_rate, got.gains_rate) == (engine.BUCKETS, 0.22, 0.15)
    mine = buckets.plan_buckets(
        1.0,
        1.0,
        [2.0],
        3.0,
        [1960],
        {"drawFrom": ["free", "taxable", "deferred"]},
        figures,
        FIRST,
        3,
    )
    assert mine.order == ("free", "taxable", "deferred")


# ---------- the inputs' refusals


R = "retirement"
ORDER_BAD = [("inputs.drawFrom", "draw-from-invalid")]
ROTH_BAD = [("inputs.rothPart.Acct_a", "input-percent-invalid")]


@pytest.mark.parametrize(
    ("inputs", "goal", "found"),
    [
        ({"drawFrom": ["free", "deferred", "taxable"]}, R, []),
        ({"drawFrom": ["free", "free", "taxable"]}, R, ORDER_BAD),
        ({"drawFrom": "taxable"}, R, ORDER_BAD),
        ({"rothPart": {"Acct_a": 0, "Acct_b": 100, "Acct_c": None}}, R, []),
        ({"rothPart": {"Acct_a": 101}}, R, ROTH_BAD),
        ({"rothPart": {"Acct_a": True}}, R, ROTH_BAD),
        ({"rothPart": [1]}, R, [("inputs.rothPart", "input-not-group")]),
        ({"overrides": {"incomeTaxRate": 0, "gainsTaxRate": 60}}, R, []),
        ({"overrides": {"incomeTaxRate": 61}}, R,
         [("inputs.overrides.incomeTaxRate", "input-tax-rate-invalid")]),
        ({"overrides": {"gainsTaxRate": -1}}, R,
         [("inputs.overrides.gainsTaxRate", "input-tax-rate-invalid")]),
        ({"overrides": {"gainsTaxRate": 10}}, "savings",
         [("inputs.overrides.gainsTaxRate", "input-unknown")]),
    ],
)  # fmt: skip
def test_the_bucket_inputs_are_each_of_their_kind(inputs, goal, found):
    assert [(e.field, e.code) for e in buckets.problems(inputs, goal)] == found


def test_a_roth_part_is_only_a_401k_it_is_built_on():
    inputs = {"rothPart": {"Acct_a": 10, "Acct_x": 10}}
    got = buckets.roth_problems(inputs, {"Acct_a"})
    assert [(e.field, e.code, e.message) for e in got] == [
        ("inputs.rothPart.Acct_x", "roth-part-unknown", msg.text("roth-part-unknown"))
    ]
    assert buckets.roth_problems({}, set()) == []
    # One it holds already stays: a 401(k) deleted since is read for no account.
    assert buckets.roth_problems(inputs, {"Acct_a"}, {"Acct_x": 10}) == []
