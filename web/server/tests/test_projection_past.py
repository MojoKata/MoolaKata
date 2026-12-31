"""Drawing whole past years (requirements S6.4.2.5): each year of each run one year of the span,
every class that year's return, a class without the year drawn log-normal from its
assumptions, crypto always by its bitcoin model, each year's mix applied to the drawn year, the
deterministic model unchanged and the seed making runs reproducible; the shipped table and the
span's refusals, over plain data; then through the API, a set's Draw Returns and Span of Years,
a projection's own, what is refused, what the answer says under its chart, to its owner and to
one shared it, and Settings › Past Returns (S16.21)."""

import numpy as np
import pytest
from conftest import make_user, sign_in
from edits import change, default_set, saved, share
from test_projection_edges import (
    TYPED_RET,
    _bitcoin,
    _my_assumptions,
    _prepared,
    _retire,
    closes,  # noqa: F401 - the fixture a test below uses
    made,
)
from test_projections import T0

from moolakata import clock
from moolakata import words as msg
from moolakata.projections import assumptions, engine, pastreturns

STOCKS_BONDS = {"usStocks": 0.5, "bonds": 0.5}


def _plan(years: int = 6, weights=None, past=None, **given) -> engine.Plan:
    """No spread, inflation or fees unless given: US stocks at 10%, bonds at 0%, cash at 5%,
    crypto and international stocks at 0%, each held at its share."""
    keys = ("usStocks", "bonds", "cash", "crypto", "intlStocks")
    fields = dict(
        start=1000.0, weights=weights or STOCKS_BONDS,
        returns={"usStocks": 0.1, "bonds": 0.0, "cash": 0.05, "crypto": 0.0, "intlStocks": 0.0},
        vols=dict.fromkeys(keys, 0.0), inflation=0.0, fees=0.0, first_year=2026,
        years=years, runs=200, past=past,
    )  # fmt: skip
    return engine.Plan(**{**fields, **given})


def _rets(plan: engine.Plan) -> np.ndarray:
    return engine._returns(plan, np.random.default_rng(plan.seed), plan.runs)


# ---------- the model (S6.4.2.5)


def test_each_runs_year_takes_every_class_from_one_past_year():
    """Two past years, a boom (stocks +20%, bonds −10%) and a bust (stocks −30%, bonds +10%):
    a 50/50 year is one of them whole, +5% or −10%, never a mix of the two; both are drawn."""
    rets = _rets(_plan(past={"usStocks": [0.2, -0.3], "bonds": [-0.1, 0.1]}))
    assert set(np.round(rets[:, 1:], 9).ravel()) == {0.05, -0.1}


def test_every_year_of_the_span_is_as_likely():
    rets = _rets(_plan(years=101, runs=1000, weights={"usStocks": 1.0},
                       past={"usStocks": [0.0, 1.0]}))  # fmt: skip
    assert 0.48 < rets[:, 1:].mean() < 0.52


def test_a_one_year_span_draws_that_year_every_time():
    rets = _rets(_plan(past={"usStocks": [0.07], "bonds": [0.03]}))
    assert np.allclose(rets[:, 1:], 0.05)


def test_a_class_without_the_drawn_year_draws_it_from_its_assumptions():
    """US stocks have no figure for the first of two years: that year they draw log-normal at
    their 10% and 20% volatility while bonds take the year's 4%; the other year, both take
    theirs (stocks 30%)."""
    plan = _plan(weights={"usStocks": 1.0, "bonds": 0.0}, runs=2000,
                 vols={"usStocks": 0.2, "bonds": 0.0, "cash": 0.0, "crypto": 0.0,
                       "intlStocks": 0.0},
                 past={"usStocks": [None, 0.3], "bonds": [0.04, 0.0]})  # fmt: skip
    rng = np.random.default_rng(plan.seed)
    which = engine.drawn_years(plan, rng, plan.runs)
    rets = engine._returns(plan, np.random.default_rng(plan.seed), plan.runs)
    drawn = rets[which == 1]
    assert np.allclose(drawn, 0.3)
    assumed = rets[which == 0]
    assert len(set(np.round(assumed, 9))) > 100 and 0.08 < assumed.mean() < 0.12


def test_every_class_missing_draws_all_from_the_assumptions():
    plan = _plan(past={"usStocks": [None, None], "bonds": [None, None]})
    assert np.allclose(_rets(plan)[:, 1:], 0.05)  # 50% at 10%, 50% at 0%, no spread


def test_a_class_the_table_has_none_of_draws_from_its_assumptions():
    """International stocks ship no past years: they keep their assumption, at 0% here, while
    US stocks take the drawn year's 20%."""
    plan = _plan(weights={"usStocks": 0.5, "intlStocks": 0.5}, past={"usStocks": [0.2]})
    assert np.allclose(_rets(plan)[:, 1:], 0.1)


def test_crypto_follows_its_bitcoin_model_in_a_past_years_run():
    """S6.4.2.5.2: the model's median growth (×2 a year here, no spread), never a past year."""
    plan = _plan(weights={"usStocks": 0.5, "crypto": 0.5}, crypto_path=[1.0] + [2.0] * 5,
                 past={"usStocks": [0.2], "crypto": [0.9]})  # fmt: skip
    plan.past.pop("crypto")  # the table ships none: crypto is never drawn from it
    assert np.allclose(_rets(plan)[:, 1:], 0.5 * 0.2 + 0.5 * 1.0)


def test_each_years_mix_applies_to_the_drawn_years_returns():
    """S6.4.2.5.3: from all stocks to all bonds by year 4, stocks +10% and bonds 0% in the one
    year drawn: each year's return is its stocks' share of 10%."""
    plan = _plan(weights={"usStocks": 1.0}, glide=[(4.0, {"bonds": 1.0})],
                 past={"usStocks": [0.1], "bonds": [0.0]})  # fmt: skip
    rets = _rets(plan)
    assert np.allclose(rets[:, 1:], [[0.1, 0.075, 0.05, 0.025, 0.0]])


def test_the_deterministic_model_and_expected_path_are_unchanged():
    plain, past = _plan(), _plan(past={"usStocks": [0.5], "bonds": [0.5]})
    assert engine.run(plain).expected == engine.run(past).expected
    assert np.array_equal(engine.expected_rates(plain), engine.expected_rates(past))


def test_the_seed_makes_a_past_years_run_reproducible():
    past = {"usStocks": [0.2, -0.3, 0.1], "bonds": [-0.1, 0.1, 0.0]}
    a, b = engine.run(_plan(past=past, seed=7)), engine.run(_plan(past=past, seed=7))
    assert a.percentiles == b.percentiles
    other = engine.run(_plan(past=past, seed=8))
    assert not np.array_equal(a.at, other.at)


def test_drawing_from_the_assumptions_draws_no_years():
    assert engine.drawn_years(_plan(), np.random.default_rng(0), 3) is None


# ---------- the shipped table (S6.4.2.5, S16.21)


def test_the_table_ships_every_year_of_every_class_from_1928():
    assert pastreturns.FIRST == 1928 and pastreturns.LAST >= 2025
    years = set(range(pastreturns.FIRST, pastreturns.LAST + 1))
    for c in pastreturns.CLASSES:
        assert set(pastreturns.RETURNS[c]) == years
        assert all(-1 < v < 10 for v in pastreturns.RETURNS[c].values())
    assert pastreturns.CLASSES == ["usStocks", "bonds", "cash", "realEstate", "metals"]
    # 1928's S&P 500 with dividends, as the workbook has it.
    assert pastreturns.RETURNS["usStocks"][1928] == pytest.approx(0.4381)


def test_international_stocks_and_crypto_ship_none():
    assert pastreturns.first_last("intlStocks") is None
    assert pastreturns.first_last("crypto") is None
    assert pastreturns.first_last("bonds") == (pastreturns.FIRST, pastreturns.LAST)


def test_a_spans_returns_are_none_for_a_year_not_shipped():
    got = pastreturns.span_returns(1926, 1929)
    assert got["usStocks"][:2] == [None, None] and got["usStocks"][2] == pytest.approx(0.4381)
    assert set(got) == set(pastreturns.CLASSES)


L = pastreturns.LAST


@pytest.mark.parametrize(
    ("cls", "span", "want"),
    [
        ("usStocks", (1928, L), None),
        ("usStocks", (1950, 1950), None),
        ("usStocks", (1920, 1950), {"before": 1928, "after": None}),
        ("usStocks", (1950, L + 3), {"before": None, "after": L}),
        ("usStocks", (1920, L + 3), {"before": 1928, "after": L}),
        ("usStocks", (1900, 1910), {"before": None, "after": None}),
        ("usStocks", (L + 1, L + 9), {"before": None, "after": None}),
        ("intlStocks", (1928, L), {"before": None, "after": None}),
        ("crypto", (1950, 1960), {"before": None, "after": None}),
    ],
)
def test_how_a_class_is_drawn_from_its_assumptions_over_a_span(cls, span, want):
    assert pastreturns.missing(cls, *span) == want


# ---------- the span's refusals (S6.4.2.5.6)


@pytest.mark.parametrize(
    ("span", "own", "want"),
    [
        ((1928, 2000), ("from", "to"), []),
        ((1990, 1990), ("from", "to"), []),
        ((1920, 1930), ("from", "to"), []),
        ((2000, 1990), ("from", "to"), [("to", "span-to-before-from", {"from": 2000})]),
        ((2000, 1990), ("from",), [("from", "span-from-after-to", {"to": 1990})]),
        ((1900, 1920), ("from", "to"), [("to", "span-to-before-shipped", {"first": 1928})]),
        ((1900, 1920), ("from",), [("from", "span-to-before-shipped", {"first": 1928})]),
        ((L + 1, L + 5), ("from", "to"), [("from", "span-from-after-shipped", {"last": L})]),
        ((L + 1, L + 5), ("to",), [("to", "span-from-after-shipped", {"last": L})]),
        ((1928.0, 2000.0), ("from", "to"), []),
        ((1928.5, 2000), ("from", "to"), [("from", "span-year-invalid", {"first": 1928})]),
        (("1928", True), ("from", "to"), [("from", "span-year-invalid", {"first": 1928}),
                                          ("to", "span-year-invalid", {"first": 1928})]),
        ((99, 2000), ("from", "to"), [("from", "span-year-invalid", {"first": 1928})]),
        ((None, 2000), ("to",), []),
    ],
)  # fmt: skip
def test_a_spans_problems(span, own, want):
    assert assumptions.span_problems(*span, own=own) == want


@pytest.mark.parametrize(
    ("figures", "want"),
    [
        ({}, []),
        ({"drawReturns": "pastYears"}, []),
        ({"drawReturns": "bootstrap"}, [("drawReturns", "draw-returns-invalid", {})]),
        ({"drawReturns": None}, [("drawReturns", "draw-returns-invalid", {})]),
        ({"span": None}, [("span", "span-invalid", {})]),
        ({"span": [1928, 2000]}, [("span", "span-invalid", {})]),
        ({"span": {"from": 1928}}, [("span.to", "span-required", {})]),
        ({"span": {"from": 1928, "to": 2000, "by": 1}}, [("span.by", "figure-unknown", {})]),
        ({"span": {"from": 2000, "to": 1990}},
         [("span.to", "span-to-before-from", {"from": 2000})]),
    ],
)  # fmt: skip
def test_a_sets_draw_and_span_are_refused_by_code(figures, want):
    assert assumptions.draw_problems({**assumptions.defaults(), **figures}) == want


def test_the_shipped_set_draws_from_the_assumptions_over_every_year_shipped():
    d = assumptions.defaults()
    assert d["drawReturns"] == "assumptions"
    assert d["span"] == {"from": pastreturns.FIRST, "to": pastreturns.LAST}
    assert assumptions.draw_problems(d) == []


# ---------- through the API


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane", born=1979)
    yield sign_in(server, "jane")
    clock.fix(None)


def refused(r, field: str, code: str, values: dict | None = None) -> None:
    assert r.status_code == 422, r.text
    found = {(e["field"], e["code"]): e for e in r.json()["errors"]}
    assert (field, code) in found, r.text
    if values is not None:
        assert found[field, code]["values"] == values


def _save_set(jane, **figures):
    from edits import new_id

    current = default_set(jane)
    mine = {**current["figures"], **figures}
    if current["id"]:
        return change(jane, "Asmpt", current, figures=mine)
    fields = {"name": "My assumptions", "isDefault": True, "figures": mine}
    op = {"op": "create", "entity": "Asmpt", "id": new_id("Asmpt"), "fields": fields}
    return jane.post("/ui/api/save", json={"ops": [op]})


def test_the_assumptions_name_the_draws_and_the_years_shipped(jane):
    v = jane.get("/ui/api/assumptions").json()
    assert v["draws"] == [["assumptions", "From your assumptions"],
                          ["pastYears", "From past years"]]  # fmt: skip
    assert (v["pastFirst"], v["pastLast"]) == (pastreturns.FIRST, pastreturns.LAST)
    assert v["sets"][0]["figures"]["drawReturns"] == "assumptions"


def test_a_set_draws_from_past_years_over_its_span(server, jane):
    _my_assumptions(jane, drawReturns="pastYears", span={"from": 1950, "to": 2000})
    assert default_set(jane)["figures"]["span"] == {"from": 1950, "to": 2000}
    p = made(_retire(jane, runs=200))
    prep, _ = _prepared(server, p)
    assert prep.plan.past is not None and len(prep.plan.past["usStocks"]) == 51
    assert prep.plan.past["usStocks"][0] == pastreturns.RETURNS["usStocks"][1950]
    res = p["result"]
    assert res["pastYears"] == {"from": 1950, "to": 2000}
    # 60/40 stocks and bonds, both shipped every year of the span: none drawn otherwise.
    assert res["drawnOtherwise"] == []
    assert res["assumptions"]["drawReturns"] == "pastYears"


def test_a_set_drawing_from_its_assumptions_draws_no_past_years(server, jane):
    p = made(_retire(jane, runs=200))
    assert _prepared(server, p)[0].plan.past is None
    assert p["result"]["pastYears"] is None and p["result"]["drawnOtherwise"] == []


@pytest.mark.parametrize(
    ("figures", "field", "code"),
    [
        ({"drawReturns": "both"}, "figures.drawReturns", "draw-returns-invalid"),
        ({"span": {"from": 2000, "to": 1990}}, "figures.span.to", "span-to-before-from"),
        ({"span": {"from": 1900, "to": 1910}}, "figures.span.to", "span-to-before-shipped"),
        ({"span": {"from": 2990, "to": 2999}}, "figures.span.from", "span-from-after-shipped"),
        ({"span": {"from": None, "to": 1990}}, "figures.span.from", "span-required"),
        ({"span": {"from": 1950.5, "to": 1990}}, "figures.span.from", "span-year-invalid"),
        ({"span": "all"}, "figures.span", "span-invalid"),
    ],
)
def test_a_sets_draw_and_span_are_refused_at_save(jane, figures, field, code):
    refused(_save_set(jane, **figures), field, code)


def test_a_refusal_says_its_words_in_the_field_form(jane):
    r = _save_set(jane, span={"from": 2000, "to": 1990})
    [e] = r.json()["errors"]
    assert (e["code"], e["values"]) == ("span-to-before-from", {"from": 2000})
    assert e["message"] == msg.text("span-to-before-from", {"from": 2000})


def test_a_projections_own_draw_and_span_override_its_sets(server, jane):
    """S6.3: its own Draw Returns, and its own From with the set's To."""
    p = made(_retire(jane, runs=200, overrides={"drawReturns": "pastYears",
                                                "span": {"from": 2001}}))  # fmt: skip
    prep, _ = _prepared(server, p)
    assert prep.figures["span"] == {"from": 2001, "to": pastreturns.LAST}
    assert len(prep.plan.past["bonds"]) == pastreturns.LAST - 2001 + 1
    assert p["result"]["pastYears"] == {"from": 2001, "to": pastreturns.LAST}
    # A blank follows the set: none of its own, its set's from-your-assumptions.
    q = saved(change(jane, "Prjct", p, inputs={**p["inputs"], "overrides": {}}))
    assert q["result"]["pastYears"] is None


@pytest.mark.parametrize(
    ("overrides", "field", "code"),
    [
        ({"drawReturns": "both"}, "inputs.overrides.drawReturns", "draw-returns-invalid"),
        ({"span": 1990}, "inputs.overrides.span", "span-invalid"),
        ({"span": {"from": "1990"}}, "inputs.overrides.span.from", "span-year-invalid"),
        ({"span": {"by": 1}}, "inputs.overrides.span.by", "figure-unknown"),
        ({"span": {"from": 1990, "to": 1980}}, "inputs.overrides.span.to",
         "span-to-before-from"),
        ({"span": {"from": 1900, "to": 1920}}, "inputs.overrides.span.to",
         "span-to-before-shipped"),
        ({"span": {"to": 1920}}, "inputs.overrides.span.to", "span-to-before-from"),
        ({"span": {"from": 2990, "to": 2999}}, "inputs.overrides.span.from",
         "span-from-after-shipped"),
        ({"span": {"from": 2990}}, "inputs.overrides.span.from", "span-from-after-to"),
    ],
)  # fmt: skip
def test_a_projections_own_draw_and_span_are_refused_at_save(jane, overrides, field, code):
    refused(_retire(jane, overrides=overrides), field, code)


def test_its_own_from_is_checked_against_its_sets_to(jane):
    _my_assumptions(jane, span={"from": 1950, "to": 1980})
    refused(_retire(jane, overrides={"span": {"from": 1990}}),
            "inputs.overrides.span.from", "span-from-after-to", {"to": 1980})  # fmt: skip


def test_a_span_its_sets_change_leaves_out_of_order_says_so_in_place_of_its_figures(jane):
    p = made(_retire(jane, runs=200, overrides={"drawReturns": "pastYears",
                                                "span": {"from": 1990}}))  # fmt: skip
    assert p["result"]["answer"] is not None
    _my_assumptions(jane, span={"from": 1950, "to": 1980})
    res = jane.get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert res["answer"] is None
    [u] = res["unready"]
    assert (u["field"], u["code"], u["values"]) == (
        "inputs.overrides.span.from", "span-from-after-to", {"to": 1980})  # fmt: skip


@pytest.mark.usefixtures("closes")
def test_the_classes_drawn_otherwise_are_named_in_order(server, jane):
    """International stocks, which ship none; US stocks before 1928 in a span from 1920;
    crypto by its bitcoin model."""
    _bitcoin(server)
    built = {**TYPED_RET, "allocation": {"usStocks": 40, "intlStocks": 30, "crypto": 10,
                                         "bonds": 20}}  # fmt: skip
    p = made(_retire(jane, built, runs=200, bitcoinModel="powerLaw",
                     overrides={"drawReturns": "pastYears", "span": {"from": 1920}}))  # fmt: skip
    got = p["result"]["drawnOtherwise"]
    assert got == [
        {"assetClass": "usStocks", "by": "assumptions", "before": 1928, "after": None},
        {"assetClass": "intlStocks", "by": "assumptions", "before": None, "after": None},
        {"assetClass": "bonds", "by": "assumptions", "before": 1928, "after": None},
        {"assetClass": "crypto", "by": "model", "before": None, "after": None},
    ]


def test_crypto_without_a_model_is_drawn_from_the_assumptions(jane):
    built = {**TYPED_RET, "allocation": {"usStocks": 90, "crypto": 10}}
    p = made(_retire(jane, built, runs=200, overrides={"drawReturns": "pastYears"}))
    assert p["result"]["drawnOtherwise"] == [
        {"assetClass": "crypto", "by": "assumptions", "before": None, "after": None}
    ]


def test_one_shared_it_sees_the_span_not_the_classes_it_holds(server, jane):
    from test_accounts import add, new_account

    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2026-10-01")
    p = made(_retire(jane, {"kind": "accounts", "ids": [brk["id"]]}, runs=200,
                     overrides={"drawReturns": "pastYears", "span": {"from": 1900}}))  # fmt: skip
    assert p["result"]["drawnOtherwise"] != []
    john = make_user(server, "john")
    assert share(jane, "projection", p["id"], users={john.id: "read"}).status_code == 200
    theirs = sign_in(server, "john").get(f"/ui/api/projections/{p['id']}").json()["result"]
    assert theirs["pastYears"] == {"from": 1900, "to": pastreturns.LAST}
    assert theirs["drawnOtherwise"] == []


def test_settings_show_the_past_returns_to_an_admin_only(server, admin_client, jane):
    v = admin_client.get("/ui/api/settings/past-returns").json()
    assert v["taken"] == pastreturns.TAKEN
    by = {c["assetClass"]: c for c in v["classes"]}
    assert [c["assetClass"] for c in v["classes"]] == assumptions.CLASS_KEYS
    assert by["usStocks"]["first"] == 1928 and by["usStocks"]["source"] == pastreturns.SOURCE
    assert by["intlStocks"] == {
        "assetClass": "intlStocks",
        "label": "International stocks",
        "series": None,
        "source": None,
        "first": None,
        "last": None,
    }
    assert v["years"][0] == {"year": 1928, "returns": {
        "usStocks": "43.81", "bonds": "0.84", "cash": "3.08", "realEstate": "1.49",
        "metals": "0.10"}}  # fmt: skip
    assert len(v["years"]) == pastreturns.LAST - 1927
    assert jane.get("/ui/api/settings/past-returns").status_code == 403
