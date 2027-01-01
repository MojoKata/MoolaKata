"""A projection's Mix over Time (requirements S6.4.3): the path from the mix it starts from
through its points, each year grown by the mix it starts with in the deterministic model and
every Monte Carlo run, its buckets and a bitcoin model alike; the points as the model reads and
the charts mark them; and the inputs' refusals by row, over plain data; then through the API,
what is saved and refused and what the answer and its chart say, to its owner and to one
shared it."""

import datetime as dt

import numpy as np
import pytest
from conftest import make_user, sign_in
from edits import change, make, saved
from test_projection_edges import (
    TYPED,
    TYPED_RET,
    _bitcoin,
    _prepared,
    _retire,
    closes,  # noqa: F401 - the fixture a test below uses
    made,
)
from test_projections import T0

from moolakata import clock
from moolakata.projections import engine, glide

TODAY = dt.date(2026, 10, 13)
STOCKS, BONDS, CASH = {"usStocks": 1.0}, {"bonds": 1.0}, {"cash": 1.0}


def _plan(years: int = 6, weights=None, glide_=(), **given) -> engine.Plan:
    """No spread, inflation or fees unless given: US stocks at 10%, bonds at 0%, cash at 5%,
    crypto at 0%, each held at its share."""
    fields = dict(
        start=1000.0, weights=weights or STOCKS,
        returns={"usStocks": 0.1, "bonds": 0.0, "cash": 0.05, "crypto": 0.0},
        vols={"usStocks": 0.0, "bonds": 0.0, "cash": 0.0, "crypto": 0.0},
        inflation=0.0, fees=0.0, first_year=2026, years=years, runs=3, glide=list(glide_),
    )  # fmt: skip
    return engine.Plan(**{**fields, **given})


def _shares(mix: list[dict], cls: str) -> list[float]:
    return [round(m.get(cls, 0.0), 6) for m in mix]


# ---------- the path (S6.4.3.1)


def test_no_points_hold_the_mix_it_starts_from_for_the_whole_run():
    mix = engine.mix_by_year(_plan(weights={"usStocks": 0.6, "bonds": 0.4}))
    assert mix == [{"usStocks": 0.6, "bonds": 0.4}] * 6


def test_one_point_is_reached_evenly_by_its_time_and_then_held():
    mix = engine.mix_by_year(_plan(glide_=[(4.0, BONDS)]))
    assert _shares(mix, "usStocks") == [1.0, 0.75, 0.5, 0.25, 0.0, 0.0]
    assert _shares(mix, "bonds") == [0.0, 0.25, 0.5, 0.75, 1.0, 1.0]


def test_several_points_are_reached_one_after_another():
    mix = engine.mix_by_year(_plan(years=7, glide_=[(2.0, BONDS), (4.0, CASH)]))
    assert _shares(mix, "bonds") == [0.0, 0.5, 1.0, 0.5, 0.0, 0.0, 0.0]
    assert _shares(mix, "cash") == [0.0, 0.0, 0.0, 0.5, 1.0, 1.0, 1.0]


def test_a_point_today_sets_the_mix_it_starts_from():
    mix = engine.mix_by_year(_plan(years=3, glide_=[(0.0, BONDS), (2.0, CASH)]))
    assert _shares(mix, "bonds") == [1.0, 0.5, 0.0] and _shares(mix, "usStocks") == [0, 0, 0]


def test_a_point_past_the_horizon_is_only_part_reached():
    mix = engine.mix_by_year(_plan(years=3, glide_=[(10.0, BONDS)]))
    assert _shares(mix, "bonds") == [0.0, 0.1, 0.2]


def test_a_date_part_way_through_a_year_is_reached_part_way():
    mix = engine.mix_by_year(_plan(years=4, glide_=[(2.5, BONDS)]))
    assert _shares(mix, "bonds") == [0.0, 0.4, 0.8, 1.0]


def test_a_passed_point_is_left_behind_and_the_path_starts_from_the_holdings():
    mix = engine.mix_by_year(_plan(years=3, glide_=[(-1.0, CASH), (2.0, BONDS)]))
    assert _shares(mix, "bonds") == [0.0, 0.5, 1.0] and _shares(mix, "cash") == [0, 0, 0]


def test_with_every_point_passed_the_last_holds_from_today():
    mix = engine.mix_by_year(_plan(years=2, glide_=[(-2.0, CASH), (-1.0, BONDS)]))
    assert mix == [BONDS, BONDS]


def test_two_points_at_one_time_the_later_holds_from_it():
    mix = engine.mix_by_year(_plan(years=4, glide_=[(2.0, BONDS), (2.0, CASH)]))
    assert _shares(mix, "bonds") == [0.0, 0.5, 0.0, 0.0]
    assert _shares(mix, "cash") == [0.0, 0.0, 1.0, 1.0]


def test_every_year_s_shares_add_up_to_the_whole():
    points = [(1.5, {"bonds": 0.5, "cash": 0.5}), (5.0, {"crypto": 0.1, "cash": 0.9})]
    plan = _plan(years=9, weights={"usStocks": 0.7, "bonds": 0.3}, glide_=points)
    assert all(sum(m.values()) == pytest.approx(1.0) for m in engine.mix_by_year(plan))


# ---------- each year's growth (S6.4.3.2)


def test_each_year_grows_by_the_mix_it_starts_with():
    """Stocks at 10% today, cash at 5% from a year on: the first year grows 10%, the next 5%."""
    r = engine.run(_plan(years=3, glide_=[(1.0, CASH)]))
    assert r.expected == pytest.approx([1000.0, 1100.0, 1155.0])
    assert r.percentiles[50] == pytest.approx([1000.0, 1100.0, 1155.0])
    assert _shares(r.mix, "cash") == [0.0, 1.0, 1.0]


def test_a_point_like_the_start_changes_no_figure():
    """The classes are drawn in the order the start lists them: a point holding the same mix
    draws every run as none does."""
    vols = {"usStocks": 0.2, "bonds": 0.06, "cash": 0.01, "crypto": 0.6}
    weights = {"usStocks": 0.6, "bonds": 0.4}
    alone = engine.run(_plan(weights=weights, vols=vols, runs=50, seed=7))
    pointed = engine.run(_plan(weights=weights, vols=vols, runs=50, seed=7,
                               glide_=[(3.0, {"bonds": 0.4, "usStocks": 0.6})]))  # fmt: skip
    assert np.array_equal(alone.at, pointed.at) and alone.expected == pointed.expected


def test_monte_carlo_runs_follow_the_mix_each_year():
    """From volatile stocks to cash with no spread: every run's later years grow alike."""
    vols = {"usStocks": 0.2, "bonds": 0.0, "cash": 0.0, "crypto": 0.0}
    r = engine.run(_plan(years=4, vols=vols, runs=40, seed=3, glide_=[(1.0, CASH)]))
    first = r.at[:, 1] / r.at[:, 0]
    assert len(set(np.round(first, 9))) > 1  # the first year still holds stocks
    assert r.at[:, 3] / r.at[:, 2] == pytest.approx(np.full(40, 1.05))
    assert r.at[:, 2] / r.at[:, 1] == pytest.approx(np.full(40, 1.05))


def test_each_bucket_grows_by_the_years_mix():
    b = engine.Buckets(taxable=100.0, basis=100.0, deferred=[200.0], free=300.0)
    r = engine.run(_plan(years=3, start=600.0, buckets=b, glide_=[(1.0, CASH)]))
    assert [r.by_bucket[k][2] for k in engine.BUCKETS] == pytest.approx(
        [100 * 1.1 * 1.05, 200 * 1.1 * 1.05, 300 * 1.1 * 1.05]
    )


def test_a_bitcoin_model_drives_the_crypto_share_as_it_moves():
    """No crypto today, all of it in two years, the model doubling bitcoin each year: the
    first year grows nothing, the second half of the doubling, the third all of it."""
    plan = _plan(years=4, weights=BONDS, glide_=[(2.0, {"crypto": 1.0})],
                 crypto_path=[1.0, 2.0, 2.0, 2.0], bitcoin_share=1.0)  # fmt: skip
    r = engine.run(plan)
    assert r.expected == pytest.approx([1000.0, 1000.0, 1500.0, 3000.0])
    assert r.percentiles[50] == pytest.approx([1000.0, 1000.0, 1500.0, 3000.0])


def test_the_expected_rates_follow_the_mix_less_fees():
    rates = engine.expected_rates(_plan(years=3, fees=0.01, glide_=[(1.0, CASH)]))
    assert rates.tolist() == pytest.approx([0.09, 0.09, 0.04])


# ---------- the points read and marked


def test_a_points_time_is_its_dates_part_of_a_year_or_the_year_an_age_is_reached():
    assert glide.when({"date": "2027-10-13"}, TODAY, []) == pytest.approx(365 / 365.25)
    assert glide.when({"age": 65, "person": 1}, TODAY, [1979, 1980]) == 2045 - 2026
    assert glide.when({"age": 18}, TODAY, [2015]) == 2033 - 2026


def test_the_points_are_shares_a_blank_and_zero_left_out():
    rows = [{"date": "2030-01-01", "mix": {"usStocks": 50, "bonds": 50.0, "cash": 0,
                                           "crypto": None}}]  # fmt: skip
    [(t, mix)] = glide.points(rows, TODAY, [])
    assert mix == {"usStocks": 0.5, "bonds": 0.5} and t == pytest.approx(3.22, abs=0.01)


def test_the_marks_are_each_points_year_within_the_run():
    rows = [
        {"date": "2030-06-01", "mix": {}},
        {"age": 65, "person": 1, "mix": {}},
        {"age": 95, "person": 0, "mix": {}},  # 2074, past the run's last year
        {"age": 40, "person": 0, "mix": {}},  # passed
    ]
    years = list(range(2026, 2060))
    assert glide.marks(rows, TODAY, [1979, 1980], ["Jane", "Jim"], years) == [
        {"year": 2030, "date": "2030-06-01"},
        {"year": 2045, "name": "Jim", "age": 65},
    ]


# ---------- the inputs' refusals (S6.4.3.3)

MIX = {"usStocks": 60, "bonds": 40}
LATER = "2030-01-01"


def _codes(rows, goal="retirement", people=1):
    inputs = {"mixOverTime": rows, "people": [{}] * people}
    return [(e.field.removeprefix("inputs.mixOverTime"), e.code)
            for e in glide.problems(inputs, goal, TODAY)]  # fmt: skip


@pytest.mark.parametrize(
    ("rows", "goal", "found"),
    [
        (None, "retirement", []),
        ([], "savings", []),
        ([{"date": LATER, "mix": MIX}], "savings", []),
        ([{"age": 65, "person": 0, "mix": MIX}], "retirement", []),
        ([{"age": 10, "mix": MIX}], "education", []),
        ("2030", "retirement", [("", "mix-points-invalid")]),
        ([{"date": LATER, "mix": MIX}] * 11, "retirement", [("", "mix-points-invalid")]),
        (["2030"], "retirement", [(".0", "input-not-group")]),
        ([{"mix": MIX}], "retirement", [(".0", "mix-point-time-invalid")]),
        ([{"date": LATER, "age": 60, "person": 0, "mix": MIX}], "retirement",
         [(".0", "mix-point-time-invalid")]),
        ([{"age": 60, "mix": MIX}], "savings", [(".0.age", "field-not-of-kind"),
                                                (".0", "mix-point-time-invalid")]),
        ([{"age": 10, "person": 0, "mix": MIX}], "education", [(".0.person", "field-not-of-kind")]),
        ([{"date": LATER, "person": 0, "mix": MIX}], "retirement",
         [(".0.person", "field-not-of-kind")]),
        ([{"date": LATER, "when": 1, "mix": MIX}], "retirement",
         [(".0.when", "input.field-unknown")]),
        ([{"date": "", "mix": MIX}], "retirement", [(".0.date", "input-required")]),
        ([{"date": "soon", "mix": MIX}], "retirement", [(".0.date", "date-invalid")]),
        ([{"date": 2030, "mix": MIX}], "retirement", [(".0.date", "date-invalid")]),
        ([{"date": "2026-10-13", "mix": MIX}], "retirement", [(".0.date", "date-in-past")]),
        ([{"date": "2127-01-01", "mix": MIX}], "retirement", [(".0.date", "date-too-far")]),
        ([{"age": None, "person": 0, "mix": MIX}], "retirement", [(".0.age", "input-required")]),
        ([{"age": 65.5, "person": 0, "mix": MIX}], "retirement",
         [(".0.age", "input-age-invalid")]),
        ([{"age": 121, "person": 0, "mix": MIX}], "retirement", [(".0.age", "input-age-invalid")]),
        ([{"age": "65", "person": 0, "mix": MIX}], "retirement",
         [(".0.age", "input-age-invalid")]),
        ([{"age": 65, "mix": MIX}], "retirement", [(".0.person", "input-required")]),
        ([{"age": 65, "person": 1, "mix": MIX}], "retirement",
         [(".0.person", "person-not-of-projection")]),
        ([{"age": 65, "person": True, "mix": MIX}], "retirement",
         [(".0.person", "person-not-of-projection")]),
        ([{"date": LATER}], "retirement", [(".0.mix", "mix-total-invalid")]),
        ([{"date": LATER, "mix": [60, 40]}], "retirement", [(".0.mix", "input-not-group")]),
        ([{"date": LATER, "mix": {"stocks": 100}}], "retirement",
         [(".0.mix.stocks", "class-unknown")]),
        ([{"date": LATER, "mix": {"usStocks": 101, "bonds": -1}}], "retirement",
         [(".0.mix.usStocks", "input-percent-invalid"), (".0.mix.bonds", "input-percent-invalid")]),
        ([{"date": LATER, "mix": {"usStocks": "100"}}], "retirement",
         [(".0.mix.usStocks", "input-percent-invalid")]),
        ([{"date": LATER, "mix": {"usStocks": True}}], "retirement",
         [(".0.mix.usStocks", "input-percent-invalid")]),
        ([{"date": LATER, "mix": {"usStocks": float("nan")}}], "retirement",
         [(".0.mix.usStocks", "input-percent-invalid")]),
        ([{"date": LATER, "mix": {"usStocks": 60, "bonds": 39}}], "retirement",
         [(".0.mix", "mix-total-invalid")]),
        ([{"date": LATER, "mix": {"usStocks": 33.3, "bonds": 33.3, "cash": 33.4,
                                  "crypto": None}}], "retirement", []),
        ([{"date": LATER, "mix": MIX}, {"date": "", "mix": {}}], "retirement",
         [(".1.date", "input-required"), (".1.mix", "mix-total-invalid")]),
    ],
)  # fmt: skip
def test_each_point_is_of_its_kind(rows, goal, found):
    assert _codes(rows, goal) == found


def test_a_couples_points_may_be_either_persons_age():
    assert _codes([{"age": 65, "person": 1, "mix": MIX}], people=2) == []


def _order(rows, births=(1979,), unset=None):
    return [(e.field.removeprefix("inputs.mixOverTime"), e.code, e.values)
            for e in glide.order_problems(rows, TODAY, list(births), unset or {})]  # fmt: skip


def test_points_in_order_are_accepted_a_date_and_an_age_compared_by_their_years():
    rows = [{"date": "2030-01-01"}, {"age": 60, "person": 0}, {"date": "2040-01-01"},
            {"age": 65, "person": 1}]  # fmt: skip
    # 2030, 2039 (Jane at 60), 2040, 2045 (Jim at 65).
    assert _order(rows, births=(1979, 1980)) == []


def test_a_point_not_after_the_one_before_it_is_refused_at_its_time():
    rows = [{"date": "2035-01-01"}, {"date": "2035-01-01"}, {"age": 50, "person": 0},
            {"date": "2031-01-01"}]  # fmt: skip
    # 2035, 2035 again, 2029 (Jane at 50), then 2031: after 2029, so it stands.
    assert _order(rows) == [
        (".1.date", "mix-point-out-of-order", {"at": "date"}),
        (".2.age", "mix-point-out-of-order", {"at": "age"}),
    ]


def test_an_age_this_year_is_a_point_today_and_an_earlier_one_refused():
    assert _order([{"age": 47, "person": 0}]) == []
    assert _order([{"age": 46, "person": 0}]) == [(".0.age", "mix-age-below-least", {"least": 47})]


def test_an_age_needs_its_persons_birth_date():
    unset = {0: ("birth-date-unset", {"name": "Lisa", "where": "people"})}
    rows = [{"age": 10}, {"date": "2030-01-01"}]
    assert _order(rows, births=(None,), unset=unset) == [
        (".0.age", "birth-date-unset", {"name": "Lisa", "where": "people"}),
    ]


def test_a_refused_point_is_not_compared_with_the_next():
    rows = [{"age": 40, "person": 0}, {"date": "2027-01-01"}]
    assert _order(rows) == [(".0.age", "mix-age-below-least", {"least": 47})]


# ---------- through the API


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane", born=1979)
    yield sign_in(server, "jane")
    clock.fix(None)


def refused(r, field: str, code: str) -> None:
    assert r.status_code == 422, r.text
    assert (field, code) in [(e["field"], e["code"]) for e in r.json()["errors"]], r.text


GLIDE = [
    {"date": "2031-01-01", "mix": {"usStocks": 50, "bonds": 50}},
    {"age": 65, "person": 0, "mix": {"bonds": 70, "cash": 30}},
]


def test_a_retirement_follows_its_mix_over_time_and_charts_it(server, jane):
    """S6.4.3: from the typed amount's 60/40 to 50/50 by 2031, then 70/30 bonds and cash by
    Jane's 65 (2044); the chart's mix by year starts from 60/40, and both points are marked."""
    p = made(_retire(jane, mixOverTime=GLIDE))
    prep, _ = _prepared(server, p)
    [(t0, m0), (t1, m1)] = prep.plan.glide
    assert t0 == pytest.approx((dt.date(2031, 1, 1) - TODAY).days / 365.25)
    assert m0 == {"usStocks": 0.5, "bonds": 0.5}
    assert (t1, m1) == (2044 - 2026, {"bonds": 0.7, "cash": 0.3})
    res = p["result"]
    mix = res["mixByYear"]
    assert list(mix) == ["usStocks", "bonds", "cash"]
    assert (mix["usStocks"][0], mix["bonds"][0], mix["cash"][0]) == (0.6, 0.4, 0)
    at = res["years"].index(2044)
    assert (mix["usStocks"][at], mix["bonds"][at], mix["cash"][at]) == (0, 0.7, 0.3)
    assert res["mixPoints"] == [
        {"year": 2031, "date": "2031-01-01"},
        {"year": 2044, "name": prep.people[0]["name"], "age": 65},
    ]
    alone = made(_retire(jane))["result"]
    assert "mixByYear" not in alone and alone["mixPoints"] == []
    assert alone["percentiles"]["50"][-1] != res["percentiles"]["50"][-1]


def test_a_mix_over_time_is_saved_and_changed_with_the_inputs(jane):
    p = made(_retire(jane, mixOverTime=GLIDE[:1]))
    assert p["inputs"]["mixOverTime"] == GLIDE[:1]
    inputs = {**p["inputs"], "mixOverTime": []}
    q = saved(change(jane, "Prjct", p, inputs=inputs))
    assert q["inputs"]["mixOverTime"] == [] and "mixByYear" not in q["result"]


def test_a_mix_over_time_is_refused_at_save_by_row(jane):
    refused(_retire(jane, mixOverTime=[{"date": "2031-01-01", "mix": {"usStocks": 90}}]),
            "inputs.mixOverTime.0.mix", "mix-total-invalid")  # fmt: skip
    refused(_retire(jane, mixOverTime=[GLIDE[1], GLIDE[0]]),
            "inputs.mixOverTime.1.date", "mix-point-out-of-order")  # fmt: skip
    refused(_retire(jane, mixOverTime=[{**GLIDE[1], "age": 40}]),
            "inputs.mixOverTime.0.age", "mix-age-below-least")  # fmt: skip
    r = _retire(jane, mixOverTime=[{**GLIDE[1], "age": 40}])
    assert {k: r.json()["errors"][0][k] for k in ("code", "values")} == {
        "code": "mix-age-below-least",
        "values": {"least": 47},
    }


def test_a_savings_targets_points_are_dates(jane):
    inputs = {"target": 1000, "date": "2035-01-01", "monthly": 10, "fees": 0.1,
              "mixOverTime": [{"date": "2030-01-01", "mix": {"cash": 100}}]}  # fmt: skip
    p = made(make(jane, "Prjct", name="Car", goal="savings", builtOn=TYPED, inputs=inputs))
    assert p["result"]["mixByYear"]["cash"][-1] == 1
    aged = {**inputs, "mixOverTime": [{"age": 60, "mix": {"cash": 100}}]}
    refused(make(jane, "Prjct", name="Car", goal="savings", builtOn=TYPED, inputs=aged),
            "inputs.mixOverTime.0.age", "field-not-of-kind")  # fmt: skip


def _lisa(jane, born) -> str:
    body = {"name": "Lisa", "sex": "female"} | ({"birthDate": f"{born}-01-01"} if born else {})
    return made(make(jane, "Persn", **body))["id"]


def _education(jane, kid: str, **inputs):
    return make(jane, "Prjct", name="College", goal="education", builtOn=TYPED,
                inputs={"beneficiary": {"kind": "person", "id": kid}, "startAge": 18,
                        "schoolYears": 4, "costBasis": "typed", "cost": 30000, "monthly": 100,
                        "fees": 0.1, **inputs})  # fmt: skip


def test_an_education_goals_ages_are_its_beneficiarys(server, jane):
    """Lisa, born 2015, at 16 (2031): the need when school starts is discounted by the bonds
    the years of school hold, a lower return than the 60/40 mix's, so more is needed then."""
    kid = _lisa(jane, 2015)
    p = made(_education(jane, kid, mixOverTime=[{"age": 16, "mix": {"bonds": 100}}]))
    plain = made(_education(jane, kid))
    assert p["result"]["mixPoints"] == [{"year": 2031, "name": "Lisa", "age": 16}]
    assert p["result"]["answer"]["needed"] > plain["result"]["answer"]["needed"]


def test_an_education_goals_age_is_unworked_once_the_beneficiarys_birth_year_is_cleared(jane):
    """S6.4.3, R3.11: a projection saved with an age point stays saved when its beneficiary's
    birth date is cleared later, and is not worked out until it is set again, saying so at
    each age point, never standing a year in for it."""
    from edits import change

    kid = _lisa(jane, 2015)
    rows = [{"age": 16, "mix": {"bonds": 100}}, {"age": 18, "mix": {"cash": 100}}]
    p = made(_education(jane, kid, firstYear=2034, mixOverTime=rows))
    assert p["result"]["answer"] is not None
    lisa = jane.get(f"/ui/api/persons/{kid}").json()
    saved(change(jane, "Persn", lisa, birthDate=None))
    res = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert res["answer"] is None
    assert [(u["field"], u["code"]) for u in res["unready"]] == [
        ("inputs.mixOverTime.0.age", "birth-date-unset"),
        ("inputs.mixOverTime.1.age", "birth-date-unset"),
    ]


def test_an_education_goals_age_needs_the_beneficiarys_birth_date(server, jane):
    kid = _lisa(jane, None)
    rows = [{"age": 16, "mix": {"bonds": 100}}]
    r = _education(jane, kid, firstYear=2034, mixOverTime=rows)
    refused(r, "inputs.mixOverTime.0.age", "birth-date-unset")
    on = [{"date": "2030-01-01", "mix": {"bonds": 100}}]
    dated = made(_education(jane, kid, firstYear=2034, mixOverTime=on))
    assert dated["result"]["answer"] is not None


@pytest.mark.usefixtures("closes")
def test_a_typed_amounts_crypto_from_a_point_follows_the_bitcoin_model(server, jane):
    _bitcoin(server)
    rows = [{"date": "2031-01-01", "mix": {"usStocks": 80, "crypto": 20}}]
    p = made(_retire(jane, mixOverTime=rows, bitcoinModel="powerLaw"))
    prep, _ = _prepared(server, p)
    assert prep.plan.crypto_path is not None and prep.plan.bitcoin_share == 1.0
    assert prep.follows_model and p["result"]["bitcoinShare"] == 1.0
    none = made(_retire(jane, bitcoinModel="powerLaw"))
    assert _prepared(server, none)[0].plan.crypto_path is None


def test_one_shared_a_projection_but_not_its_accounts_sees_the_marks_not_the_mix(server, jane):
    from edits import share
    from test_accounts import add, new_account

    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2026-10-01")
    p = made(_retire(jane, {"kind": "accounts", "ids": [brk["id"]]}, mixOverTime=GLIDE))
    assert "mixByYear" in p["result"]
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    theirs = sign_in(server, "john").get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert "mixByYear" not in theirs and theirs["mixPoints"] == p["result"]["mixPoints"]


def test_a_couples_point_is_at_either_persons_age(server, jane):
    people = [{"personId": "@me", "retireAge": 62}, {"personId": "@jim", "retireAge": 60}]
    rows = [{"age": 70, "person": 1, "mix": {"bonds": 100}}]
    p = made(_retire(jane, TYPED_RET, people=people, mixOverTime=rows))
    assert p["result"]["mixPoints"] == [{"year": 2050, "name": "Jim", "age": 70}]
