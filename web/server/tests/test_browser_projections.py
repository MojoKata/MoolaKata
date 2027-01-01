"""The Projections screen (requirements S6): making one active asks first about each plan it
turns off, by name, for every goal type; Compare sets projections of one goal side by side; the
Inputs form sets what the model reads, each refusal at its field. The records made are taken
away again, so the shared household's other figures stay as they were.
"""

import json
import math
import os
import re

import pytest
from browser import (
    GRID_ROWS,
    choices,
    choose,
    expect_choice,
    grid_headers,
    made,
    pass_on,
    picked,
    signed_in,
    wait,
)
from edits import change, make, remove, saved
from playwright.sync_api import expect

from moolakata import words as msg

pytestmark = pytest.mark.browser

SPENT = {"monthly": 0, "fees": 0.1}
# An education goal's school as the form sends it: from 18, four years, at the public average.
SCHOOLING = {"startAge": 18, "schoolYears": 4, "costBasis": "public"}


def _drop(h, *ps) -> None:
    for p in ps:
        now = h.c.get(f"/ui/api/projections/{p['id']}").json()
        made(remove(h.c, "Prjct", now, confirm=True))


def _active(h, p) -> bool:
    return h.c.get(f"/ui/api/projections/{p['id']}").json()["active"]


def test_making_an_education_plan_active_names_the_one_it_replaces(browser, household):
    """S6.7.1: an education goal's subject is its beneficiary: the dialog names the plan for
    the same one that it turns off, as it does for every goal."""
    h = household
    me = {"kind": "person", "id": h.c.get("/ui/api/profile").json()["personId"]}
    goal = {"goal": "education", "builtOn": {"kind": "typed", "amount": 1000}}
    public = made(make(h.c, "Prjct", name="College public", **goal,
                       inputs={"beneficiary": me, **SCHOOLING, **SPENT}))  # fmt: skip
    private = made(make(h.c, "Prjct", name="College private", **goal,
                        inputs={"beneficiary": me, **SCHOOLING, **SPENT}))  # fmt: skip
    try:
        made(h.c.post(f"/ui/api/projections/{public['id']}/activate"))
        page, problems = signed_in(browser, h, f"/ui/projections/{private['id']}", "#f-fees")
        page.click('.toolbar button:has-text("Make Active")')
        said = "College public is the active plan for the same beneficiary."
        wait(page, f'.dialog:has-text("{said}")', problems)
        assert "Make College private active instead?" in page.locator(".dialog").inner_text()
        page.click('.dialog footer button:has-text("Make Active")')
        wait(page, '.toast:has-text("College private is the active plan")', problems)
        assert not _active(h, public) and _active(h, private)
        assert problems == []
        page.close()
    finally:
        _drop(h, public, private)


def test_a_plan_made_active_while_the_dialog_is_open_is_asked_about_anew(browser, household):
    """S6.7.1, S13.8.11.5: the dialog confirms each plan it named; one made active after it
    opened is never turned off unasked: the dialog names it, and Make Active again confirms
    it."""
    h = household
    on = {"kind": "accounts", "ids": [h.extra["savings"]["id"]]}
    goal = {"target": 50000, "date": "2030-01-01", **SPENT}
    car, trip, house = (
        made(make(h.c, "Prjct", name=n, goal="savings", builtOn=on, inputs=goal))
        for n in ("Race car", "Race trip", "Race house")
    )
    try:
        made(h.c.post(f"/ui/api/projections/{car['id']}/activate"))
        page, problems = signed_in(browser, h, f"/ui/projections/{house['id']}", "#f-fees")
        page.click('.toolbar button:has-text("Make Active")')
        wait(page, '.dialog:has-text("Race car is active on")', problems)
        # Meanwhile, elsewhere, the trip is made active in the car's place.
        confirm = {
            "confirmation": [
                {
                    "recordId": car["id"],
                    "code": "question.active-replaced",
                    "answer": "answer.replace-it",
                }
            ]
        }
        made(h.c.post(f"/ui/api/projections/{trip['id']}/activate", json=confirm))
        page.click('.dialog footer button:has-text("Make Active")')
        wait(page, '.dialog:has-text("Another plan became active meanwhile")', problems)
        wait(page, '.dialog:has-text("Race trip is active on")', problems)
        assert _active(h, trip) and not _active(h, house), "nothing was turned off unasked"
        assert "Race car" not in page.locator(".dialog").inner_text()
        page.click('.dialog footer button:has-text("Make Active")')
        wait(page, '.toast:has-text("Race house is the active plan")', problems)
        assert not _active(h, trip) and _active(h, house)
        # The refusal the browser saw on the way was the question, asked and answered.
        assert [p for p in problems if "409" not in p] == []
        page.close()
    finally:
        _drop(h, car, trip, house)


def _retire(h, name, age):
    inputs = {
        "people": [{"personId": h.c.get("/ui/api/profile").json()["personId"], "retireAge": age}],
        "contribution": {"taxable": 20000, "growth": 0},
        "horizonAge": 95,
        "fees": 0.1,
    }
    return made(make(h.c, "Prjct", name=name, goal="retirement",
                     builtOn={"kind": "typed", "taxable": 400000}, inputs=inputs))  # fmt: skip


def _target(h, name, monthly):
    inputs = {"target": 60000, "date": "2030-06-01", "monthly": monthly, "fees": 0.1}
    return made(make(h.c, "Prjct", name=name, goal="savings",
                     builtOn={"kind": "typed", "amount": 20000}, inputs=inputs))  # fmt: skip


def _pct(x, scale=100) -> int:
    """A share as the screen rounds it: Math.round, a half rounding up, never to even."""
    return math.floor(float(x) * scale + 0.5)


def _rows(page, n: int, cells: int) -> dict[str, list[str]]:
    """Compare's rows, once all `n` are drawn, each with its `cells` figures: never read while
    the table is still being drawn."""
    rows = page.locator(f'.card[data-help="compare"] {GRID_ROWS}')
    expect(rows).to_have_count(n, timeout=30_000)
    for r in rows.all():
        expect(r.get_by_role("gridcell")).to_have_count(1 + cells, timeout=30_000)
    return {
        r.locator("a").inner_text(): r.get_by_role("gridcell").all_inner_texts()[1:]
        for r in rows.all()
    }


def _only(page, h, goal: str, names: set[str]) -> None:
    """Compare's projections of a goal type, all picked at first, narrowed to `names`: the
    shared household holds whatever other tests made, so each other one is left out."""
    theirs = [x["name"] for x in h.c.get("/ui/api/projections").json()["items"]
              if x["goal"] == goal]  # fmt: skip
    chips = page.locator('[aria-label="Projections to compare"] button')
    expect(chips).to_have_count(len(theirs), timeout=30_000)
    for chip in chips.all():
        if chip.inner_text() not in names and chip.get_attribute("aria-pressed") == "true":
            chip.click()
            expect(chip).to_have_attribute("aria-pressed", "false")


# Every table on the page, with the h3 of the card it sits in.
TABLES = """() => [...document.querySelectorAll('table')].map((t) => ({
  card: t.closest('.card')?.querySelector('h3')?.textContent?.trim() ?? null,
  heads: t.querySelectorAll('thead th').length,
  rows: t.querySelectorAll('tbody tr').length,
}))"""


def _say_what_shows(page, card, problems, wanted: str) -> None:
    """Fail saying what the page shows: each card matched and its markup, every table and
    its card, what went wrong on the page, and a screenshot where MK_FAIL_SHOT says."""
    shot = os.environ.get("MK_FAIL_SHOT")
    if shot:
        page.screenshot(path=shot)
    cards = [c.inner_html()[:3000] for c in card.all()]
    pytest.fail(
        f"expected {wanted}; {card.count()} cards matched: {cards}; "
        f"the tables: {page.evaluate(TABLES)}; the page said {problems}"
    )


def _show_table(page, card, problems) -> None:
    """The chart's table shown: its button clicked, and pressed, which says it took."""
    button = card.locator("button", has_text="Show as table")
    expect(button).to_be_enabled(timeout=30_000)
    button.click()
    try:
        expect(card.locator("button", has_text="Show as chart")).to_have_attribute(
            "aria-pressed", "true", timeout=30_000
        )
    except AssertionError:
        _say_what_shows(page, card, problems, "the chart's table button pressed")


def test_compare_sets_projections_of_one_goal_side_by_side(browser, household):
    """S6.6: Compare offers each goal type with two or more projections, all of the first
    chosen; each one's answer in a row, its median path on one chart; two at least. It counts
    only what it made: the household is shared with other tests."""
    h = household
    mine = {"Side by side at 60": 60, "Side by side at 64": 64, "Side by side at 67": 67}
    made_ = {n: _retire(h, n, age) for n, age in mine.items()}
    house, car = _target(h, "Side by side house", 900), _target(h, "Side by side car", 0)
    try:
        page, problems = signed_in(browser, h, "/ui/projections", 'button:has-text("Compare")')
        page.click('button:has-text("Compare")')
        page.wait_for_url("**/ui/projections/compare")
        goals = page.locator('[aria-label="Goal type"] button')
        expect(goals.first).to_have_text("Retirement", timeout=30_000)
        assert {"Retirement", "Savings target"} <= set(goals.all_inner_texts())
        _only(page, h, "retirement", set(mine))
        wait(page, ".card:has(h3:has-text('Median Paths'))", problems)
        expect(page.locator('.card[data-help="compare"] [role=columnheader]').first).to_be_visible()
        heads = grid_headers(page.locator('.card[data-help="compare"] [role=grid]'))
        assert heads == ["Projection", "Chance the Money Lasts", "Median at Retirement"]
        rows = _rows(page, 3, 2)
        assert set(rows) == set(mine)
        for name, p in made_.items():
            a = h.c.get(f"/ui/api/projections/{p['id']}").json()["result"]["answer"]
            assert rows[name][0] == f"{_pct(a['chance'])}% to 95"
            assert rows[name][1].endswith(f"({a['retireYear']})")
        # The chart names each one in its legend, in the table's order.
        card = page.locator(".card", has=page.locator("h3", has_text="Median Paths"))
        legend = card.locator(".legend span")
        expect(legend).to_have_count(len(mine), timeout=30_000)
        assert legend.all_inner_texts() == list(rows), "the table's order"
        # Its table lists each one's median by year.
        _show_table(page, card, problems)
        head = card.locator("thead th")
        try:
            expect(head).to_have_count(1 + len(mine), timeout=30_000)
        except AssertionError:
            _say_what_shows(page, card, problems, f"{1 + len(mine)} table heads")
        chart = head.all_inner_texts()
        assert chart[0] == "Year" and chart[1:] == list(rows), "the table's order"
        # One left out; then one alone is not a comparison.
        chip = page.locator('[aria-label="Projections to compare"] button')
        chip.filter(has_text="Side by side at 64").click()
        assert set(_rows(page, 2, 2)) == {"Side by side at 60", "Side by side at 67"}
        chip.filter(has_text="Side by side at 60").click()
        wait(page, ".empty:has-text('Choose two or more to compare')", problems)
        assert page.locator("h3:has-text('Median Paths')").count() == 0
        # Another goal type: all of its projections picked, with the saving that would reach
        # each; narrowed to the two made here.
        page.click('[aria-label="Goal type"] button:has-text("Savings target")')
        _only(page, h, "savings", {"Side by side house", "Side by side car"})
        wait(
            page,
            ".card[data-help='compare'] [role=columnheader]:has-text('Monthly Saving')",
            problems,
        )
        rows = _rows(page, 2, 3)
        assert set(rows) == {"Side by side house", "Side by side car"}
        a = h.c.get(f"/ui/api/projections/{house['id']}").json()["result"]["answer"]
        assert rows["Side by side house"][0] == f"{_pct(a['chance'])}%"
        assert rows["Side by side house"][1].endswith("(Jun 1, 2030)")
        assert problems == []
        page.close()
    finally:
        _drop(h, *made_.values(), house, car)


def test_compare_shows_an_education_goal_and_a_saving_none_reaches(browser, household):
    """S6.6, S6.2.2, S6.2.3: an education goal compares its funding, its median when school
    starts and the saving that would fund it; a goal no saving reaches says so."""
    h = household
    me = {"kind": "person", "id": h.c.get("/ui/api/profile").json()["personId"]}
    goal = {"goal": "education", "builtOn": {"kind": "typed", "amount": 1000}}
    a, b = (
        made(make(h.c, "Prjct", name=n, **goal, inputs={"beneficiary": me, **SCHOOLING, **SPENT}))
        for n in ("Compare school A", "Compare school B")
    )

    def none_reaches(route):
        got = pass_on(route)
        body = got.json()
        body["result"]["answer"]["neededMonthly"] = None
        route.fulfill(response=got, json=body)

    try:
        page, problems = signed_in(browser, h, "/ui/projections", 'button:has-text("Compare")')
        page.route(f"**/ui/api/projections/{b['id']}", none_reaches)
        page.goto(h.base + "/ui/projections/compare")
        wait(page, '[aria-label="Goal type"] button:has-text("Education")', problems)
        page.click('[aria-label="Goal type"] button:has-text("Education")')
        _only(page, h, "education", {"Compare school A", "Compare school B"})
        wait(page, ".card[data-help='compare'] [role=columnheader]:has-text('Funded')", problems)
        rows = _rows(page, 2, 3)
        x = h.c.get(f"/ui/api/projections/{a['id']}").json()["result"]["answer"]
        assert rows["Compare school A"][0] == f"{_pct(x['funded'], 1)}%"
        assert rows["Compare school A"][1].endswith(f"({x['firstYear']})")
        assert rows["Compare school B"][2] == "none reaches it"
        assert problems == []
        page.close()
    finally:
        _drop(h, a, b)


def test_compare_is_off_saying_why_until_a_goal_has_two(browser, household):
    """S6.6, permissions: with no goal type holding two projections, Compare is shown off
    with its reason; a projection that can't be read shows why in place of the figures."""
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")

    def one_each(route):
        # The shared household holds whatever other tests made: the list as one projection of
        # each goal type, so no goal type has two.
        got = pass_on(route)
        body = got.json()
        seen, items = set(), []
        for x in body["items"]:
            if x["goal"] not in seen:
                seen.add(x["goal"])
                items.append(x)
        route.fulfill(response=got, json={**body, "items": items})

    listed = re.compile(r".*/ui/api/projections(\?.*)?$")
    page.route(listed, one_each)
    page.goto(h.base + "/ui/projections")
    wait(page, 'button:has-text("Compare")', problems)
    button = page.locator('button:has-text("Compare")')
    assert button.get_attribute("aria-disabled") == "true"
    assert button.get_attribute("data-tip") == (
        "Compare needs two or more projections of one goal type."
    )
    page.unroute(listed)
    early = _retire(h, "Compare gone", 60)
    try:
        page.route(
            f"**/ui/api/projections/{early['id']}",
            lambda r: r.fulfill(
                status=404,
                json={"code": "resource-not-found", "detail": msg.text("resource-not-found")},
            ),
        )
        page.goto(h.base + "/ui/projections/compare")
        wait(page, ".card[data-help='compare'] .notice.bad", problems)
        assert page.locator("h3:has-text('Median Paths')").count() == 0
        assert [p for p in problems if "404" not in p] == []
        page.close()
    finally:
        _drop(h, early)


def _run(page, problems, *, refused: str | None = None, values: dict | None = None) -> None:
    """Run, and wait for what it came to: refused at a field by the code given (and its values,
    where given), read from the refusal's element (S17.3.11), else recomputed."""
    page.click('form.card:has(h3:has-text("Inputs")) button:has-text("Run")')
    if refused:
        wait(page, f'form.card .err[data-code~="{refused}"]', problems)
        if values is not None:
            got = page.get_attribute(f'form.card .err[data-code="{refused}"]', "data-values")
            assert json.loads(got or "{}") == values, got
    else:
        wait(page, '.toast:has-text("Recomputed")', problems)


def _inputs(h, p) -> dict:
    return h.c.get(f"/ui/api/projections/{p['id']}").json()["inputs"]


def test_a_retirements_contributions_stop_at_an_age_or_a_date(browser, household):
    """S6.1.2, R3.11: contributions go on until retirement, or stop earlier at one person's
    age or on a date; a blank age or date is refused at its field, and so is one after
    retirement."""
    h = household
    p = _retire(h, "Until at 62", 62)
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-until")
        assert choices(page, "#f-until") == [
            "At retirement", "At Admin's age", "On a date"]  # fmt: skip
        hint = page.locator(".field:has(#f-retirement-age) .hint")
        assert hint.inner_text().startswith("Admin, born Jan 1, 1979")
        assert hint.locator("a").get_attribute("href") == "/ui/profile"
        choose(page, "#f-until", "age:0")
        _run(page, problems, refused="input-age-invalid")
        page.fill("#f-until-age", "63")
        _run(page, problems, refused="until-too-late")
        page.fill("#f-until-age", "55")
        _run(page, problems)
        assert _inputs(h, p)["until"] == {"age": 55, "person": 0}
        choose(page, "#f-until", "date")
        _run(page, problems, refused="date-invalid")
        page.fill("#f-until-date", "2035-07-01")
        _run(page, problems)
        assert _inputs(h, p)["until"] == {"date": "2035-07-01"}
        choose(page, "#f-until", "")
        _run(page, problems)
        assert _inputs(h, p)["until"] is None
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)


def test_other_income_is_rows_added_by_kind_and_removed(browser, household):
    """S6.2.1, S6.5.2, R3.11: other income is a row each, its name, whose, from what age, a
    month, its taxed share and whether it rises with inflation, added by kind, which fills in
    its name and taxed share; a blank age, amount or share is refused at its field."""
    h = household
    p = _retire(h, "Income rows", 62)
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-until")
        assert page.locator('[data-help="income-label"]').count() == 0
        page.click('button:has-text("Add Income")')
        assert page.get_by_role("menuitem").all_inner_texts() == [
            "Social Security", "Pension", "Other Income",
        ]  # fmt: skip
        page.get_by_role("menuitem", name="Pension").click()
        assert page.input_value("#x-income-label-0") == "Pension"
        assert page.input_value("#x-income-taxed-0") == "100"
        page.fill("#x-income-label-0", "Teachers' pension")
        _run(page, problems, refused="input-required")
        page.fill("#x-income-from-0", "60")
        _run(page, problems, refused="input-required")
        page.fill("#x-income-monthly-0", "1850")
        page.fill("#x-income-taxed-0", "")
        _run(page, problems, refused="input-required")
        page.fill("#x-income-taxed-0", "90")
        page.click('[data-help="income-inflates"]')
        _run(page, problems)
        assert _inputs(h, p)["income"] == [{"label": "Teachers' pension", "person": 0,
                                             "fromAge": 60, "monthly": 1850,
                                             "inflates": False, "taxed": 90}]  # fmt: skip
        page.click('button:has-text("Add Income")')
        page.get_by_role("menuitem", name="Social Security").click()
        assert page.input_value("#x-income-label-1") == "Social Security"
        assert page.input_value("#x-income-taxed-1") == "85"
        page.click('button:has-text("Add Income")')
        page.get_by_role("menuitem", name="Other Income").click()
        assert page.input_value("#x-income-label-2") == ""
        assert page.input_value("#x-income-taxed-2") == "100"
        page.click('button[aria-label="Remove this income"]')
        page.click('button[aria-label="Remove Social Security"]')
        page.click('button[aria-label="Remove Teachers\' pension"]')
        _run(page, problems)
        assert _inputs(h, p)["income"] == []
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)


def test_a_projection_overrides_its_owners_assumptions_in_the_fold(browser, household):
    """S6.3: a projection's own return, volatility or inflation in place of its owner's; a
    blank follows the assumptions and shows their figure; one out of range is refused."""
    h = household
    p = _retire(h, "Own figures", 62)
    given = h.c.get(f"/ui/api/projections/{p['id']}").json()["result"]["assumptions"]
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-until")
        page.click('summary:has-text("Assumptions")')
        cell = page.locator('[aria-label="US stocks: return (%)"]')
        us = given["classes"]["usStocks"]["return"]
        assert float(cell.get_attribute("placeholder")) == float(us)
        cell.fill("5")
        page.fill("#f-override-inflation", "21")
        _run(page, problems, refused="input-rate-invalid")
        page.fill("#f-override-inflation", "3")
        _run(page, problems)
        assert _inputs(h, p)["overrides"] == {"classes": {"usStocks": {"return": 5}},
                                              "inflation": 3}  # fmt: skip
        page.click('summary:has-text("Assumptions")') if not page.is_visible(
            '[aria-label="US stocks: return (%)"]'
        ) else None
        page.fill('[aria-label="US stocks: return (%)"]', "")
        page.fill("#f-override-inflation", "")
        _run(page, problems)
        assert "overrides" not in _inputs(h, p)
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)


def test_built_on_several_accounts_ticked(browser, household):
    """S6.1.1: built on chosen accounts, one or several; none ticked is refused."""
    h = household
    p = _target(h, "Several accounts", 100)
    a, b = h.extra["savings"], h.checking
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-built-on")
        choose(page, "#f-built-on", "accounts")
        _run(page, problems, refused="accounts-unknown")
        for acct in (a, b):
            name = h.c.get(f"/ui/api/accounts/{acct['id']}").json()["name"]
            exactly = page.locator("span.grow", has_text=re.compile(f"^{re.escape(name)}$"))
            box = page.locator("label.list-item").filter(has=exactly).locator("input")
            expect(box).to_be_enabled(timeout=30_000)
            box.check()
        _run(page, problems)
        got = h.c.get(f"/ui/api/projections/{p['id']}").json()["builtOn"]
        assert got["kind"] == "accounts" and sorted(got["ids"]) == sorted([a["id"], b["id"]])
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)


def test_a_savings_target_and_an_education_goal_save_until_earlier(browser, household):
    """S6.1.2: a savings target's saving stops by its date or on an earlier one; an education
    goal's when school starts, or at the beneficiary's age or on a date before."""
    h = household
    p = _target(h, "Saving until", 100)
    kid = made(make(h.c, "Persn", name="School kid", sex="female"))
    school = made(make(h.c, "Prjct", name="School until", goal="education",
                       builtOn={"kind": "typed", "amount": 1000},
                       inputs={"beneficiary": {"kind": "person", "id": kid["id"]},
                               **SCHOOLING, "firstYear": 2040, **SPENT}))  # fmt: skip
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-saving-until")
        expect_choice(page, "#f-saving-until", "At Admin's age")
        options = choices(page, "#f-saving-until")
        assert options[0] == "By the target date" and options[-1] == "On a date"
        choose(page, "#f-saving-until", "date")
        page.fill("#f-saving-until-date", "2031-01-01")
        _run(page, problems, refused="until-after-target")
        page.fill("#f-saving-until-date", "2029-01-01")
        _run(page, problems)
        assert _inputs(h, p)["until"] == {"date": "2029-01-01"}
        page.goto(h.base + f"/ui/projections/{school['id']}")
        wait(page, "#f-saving-until", problems)
        options = choices(page, "#f-saving-until")
        assert options[0] == "When school starts" and options[1].endswith("'s age")
        choose(page, "#f-saving-until", "age")
        page.fill("#f-saving-until-age", "10")
        # Their birth date isn't set: an age would be reached in no known year.
        _run(
            page,
            problems,
            refused="date-required-without-birth-date",
            values={"name": "School kid"},
        )
        choose(page, "#f-saving-until", "date")
        page.fill("#f-saving-until-date", "2099-01-01")
        _run(page, problems, refused="until-after-school")
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p, school)
        made(remove(h.c, "Persn", h.c.get(f"/ui/api/persons/{kid['id']}").json(), confirm=True))


def test_a_new_retirement_without_a_birth_date_is_refused_at_who(browser, household):
    """S6.2.1, S10.10, R3.11: a person's birth date is theirs in Profile: a new retirement
    projection for one without it is refused at Who, naming them, never given another's."""
    h = household
    me = h.c.get("/ui/api/profile").json()
    person = h.c.get(f"/ui/api/persons/{me['personId']}").json()
    born = person["birthDate"]
    person = saved(change(h.c, "Persn", person, birthDate=None))
    try:
        page, problems = signed_in(browser, h, "/ui/projections",
                                   'button:has-text("New Projection")')  # fmt: skip
        page.click('button:has-text("New Projection")')
        page.fill(".dialog #f-name", "No birth year")
        page.click('.dialog footer button:has-text("Save")')
        words = msg.text("birth-date-unset", {"name": person["name"], "where": "profile"})
        wait(page, f'.dialog .err:has-text("{words}")', problems)
        names = [x["name"] for x in h.c.get("/ui/api/projections").json()["items"]]
        assert "No birth year" not in names
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        saved(change(h.c, "Persn", person, birthDate=born))


def test_a_birth_date_changed_in_profile_shows_in_the_projections_ages(browser, household):
    """S6.2.1, S10.10: a projection names its people; their birth dates are read from them,
    so one changed shows in its ages without the projection being edited."""
    h = household
    p = _retire(h, "Live ages", 62)
    me = h.c.get("/ui/api/profile").json()["personId"]
    person = h.c.get(f"/ui/api/persons/{me}").json()
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-until")
        hint = page.locator(".field:has(#f-retirement-age) .hint")
        assert ", born Jan 1, 1979" in hint.inner_text()
        assert "(2041)" in page.locator(".kpi").first.inner_text()
        person = saved(change(h.c, "Persn", person, birthDate="1981-01-01"))
        page.reload()
        wait(page, ".field:has(#f-retirement-age) .hint:has-text(', born Jan 1, 1981')", problems)
        assert "(2043)" in page.locator(".kpi").first.inner_text()
        assert _inputs(h, p) == p["inputs"], "the projection itself unchanged"
        assert problems == []
        page.close()
    finally:
        saved(change(h.c, "Persn", person, birthDate="1979-01-01"))
        _drop(h, p)


def test_a_blank_retirement_age_is_refused_and_default_fills_in_65(browser, household):
    """R3.11: a retirement age left blank is refused at its field, never read as 65; its
    **default** link fills 65 in."""
    h = household
    p = _retire(h, "Blank age", 62)
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-until")
        page.fill("#f-retirement-age", "")
        _run(page, problems, refused="input-required")
        assert _inputs(h, p)["people"][0]["retireAge"] == 62, "nothing was saved"
        page.click('button[aria-label="Use the default: 65"]')
        _run(page, problems)
        assert _inputs(h, p)["people"][0]["retireAge"] == 65
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)


def test_a_savings_target_saves_until_a_household_persons_age(browser, household):
    """S6.1.2: a savings target's saving stops at a household person's age (until Lisa is
    10); one without a birth date is refused by name, and an age past the date is refused."""
    h = household
    p = _target(h, "Until Lisa", 100)
    plan = made(make(h.c, "GfPln", name="Until Lisa", sex="female", birthDate="2018-01-01"))
    lisa = plan["receivers"][0]
    sam = made(make(h.c, "Persn", name="Until Sam", sex="male"))
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-saving-until")
        choose(page, "#f-saving-until", f"who:{sam['id']}")
        page.fill("#f-saving-until-age", "50")
        _run(page, problems, refused="date-or-birth-date-required", values={"name": "Until Sam"})
        choose(page, "#f-saving-until", f"who:{lisa}")
        page.fill("#f-saving-until-age", "13")
        _run(page, problems, refused="until-after-target")
        page.fill("#f-saving-until-age", "10")
        _run(page, problems)
        assert _inputs(h, p)["until"] == {"age": 10, "personId": lisa}
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)
        now = h.c.get(f"/ui/api/gift-plans/{plan['id']}").json()
        made(remove(h.c, "GfPln", now, confirm=True))
        made(remove(h.c, "Persn", h.c.get(f"/ui/api/persons/{sam['id']}").json(), confirm=True))


def test_a_retirement_shows_its_buckets_and_saves_its_draw_from_order(browser, household):
    """S6.5: a retirement's answer names its taxes on withdrawals and RMDs and its first RMD
    (Admin, born 1979, at 75); under the fan, Balance by Bucket, its table each bucket by year;
    Draw from saves the order chosen; a typed amount is three, a blank none, and so are its
    contributions (S6.1.2); a tax rate of its own is refused past 60% at its field."""
    h = household
    p = _retire(h, "Buckets", 62)
    on = {"kind": "typed", "taxable": 100000, "deferred": 300000}
    p = saved(change(h.c, "Prjct", p, builtOn=on))
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-draw-from")
        kpi = page.locator(".card.kpi")
        expect(kpi).to_contain_text(
            "Taxes on withdrawals and RMDs (median, today's dollars): $", timeout=30_000
        )
        expect(kpi).to_contain_text("RMDs from 2054 (Admin at 75)")
        card = page.locator('[data-help="balance-by-bucket"]')
        _show_table(page, card, problems)
        heads = card.locator(".chart-table thead th").all_inner_texts()
        assert heads[-3:] == ["Taxable", "Tax-deferred", "Tax-free"]
        assert choices(page, "#f-draw-from") == [
            "Taxable, then tax-deferred, then tax-free",
            "Taxable, then tax-free, then tax-deferred",
            "Tax-deferred, then taxable, then tax-free",
            "Tax-deferred, then tax-free, then taxable",
            "Tax-free, then taxable, then tax-deferred",
            "Tax-free, then tax-deferred, then taxable",
        ]
        choose(page, "#f-draw-from", "free,deferred,taxable")
        page.fill("#f-typed-free", "5000")
        page.fill("#f-typed-deferred", "")
        page.fill("#x-contribution-taxable", "")
        page.fill("#x-contribution-deferred", "15000")
        _run(page, problems)
        assert _inputs(h, p)["drawFrom"] == ["free", "deferred", "taxable"]
        assert _inputs(h, p)["contribution"] == {"taxable": None, "deferred": 15000, "growth": 0}
        built = h.c.get(f"/ui/api/projections/{p['id']}").json()["builtOn"]
        assert built == {"kind": "typed", "taxable": 100000, "free": 5000}
        page.click('summary:has-text("Assumptions")')
        page.fill("#f-income-tax-rate", "61")
        _run(page, problems, refused="input-tax-rate-invalid")
        page.fill("#f-income-tax-rate", "10")
        _run(page, problems)
        assert _inputs(h, p)["overrides"] == {"incomeTaxRate": 10}
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)


def test_a_roth_part_is_typed_kept_with_its_plan_and_dropped_without_it(browser, household):
    """S6.5.1: an employer plan's Roth part (a 403(b)'s here) is typed in the inputs, a blank
    none; the plan unticked, or another base chosen, keeps none."""
    from test_accounts import new_account

    h = household
    plan = new_account(h.c, name="Roth test 403(b)", type="403b")
    brk = new_account(h.c, name="Roth test brokerage", type="brokerage")
    p = _retire(h, "Roth parts", 62)
    p = saved(change(h.c, "Prjct", p, builtOn={"kind": "accounts", "ids": [plan["id"], brk["id"]]}))
    roth = f"#x-roth-part-{plan['id']}"
    tick = f'label.list-item:has-text("{plan["name"]}") input[type=checkbox]'
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", roth)
        page.fill(roth, "25")
        _run(page, problems)
        assert _inputs(h, p)["rothPart"] == {plan["id"]: 25}
        page.fill(roth, "")
        _run(page, problems)
        assert "rothPart" not in _inputs(h, p)
        page.fill(roth, "40")
        page.click(tick)
        expect(page.locator(roth)).to_have_count(0)
        _run(page, problems)
        assert "rothPart" not in _inputs(h, p)
        # Ticked again, its field comes with the result worked out on it.
        page.click(tick)
        _run(page, problems)
        page.fill(roth, "30")
        choose(page, "#f-built-on", "typed")
        _run(page, problems)
        assert "rothPart" not in _inputs(h, p)
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)
        for a in (plan, brk):
            made(remove(h.c, "Acct", h.c.get(f"/ui/api/accounts/{a['id']}").json(), confirm=True))


def test_a_couples_typed_tax_deferred_money_is_whose_it_is_chosen(browser, household):
    """S6.5.1: for a couple, a typed amount's tax-deferred money has a Whose, the first
    person's at first; one person's has none."""
    h = household
    partner = made(make(h.c, "Persn", name="Whose partner", sex="male", birthDate="1975-01-01"))
    p = _retire(h, "Whose", 62)
    me = h.c.get("/ui/api/profile").json()["personId"]
    couple = [{"personId": me, "retireAge": 62}, {"personId": partner["id"], "retireAge": 62}]
    p = saved(change(h.c, "Prjct", p, builtOn={"kind": "typed", "deferred": 300000},
                     inputs={**p["inputs"], "people": couple}))  # fmt: skip
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#x-typed-whose")
        assert choices(page, "#x-typed-whose")[1] == "Whose partner"
        assert picked(page, "#x-typed-whose") == "0"
        choose(page, "#x-typed-whose", "1")
        _run(page, problems)
        built = h.c.get(f"/ui/api/projections/{p['id']}").json()["builtOn"]
        assert built == {"kind": "typed", "deferred": 300000, "whose": 1}
        expect(page.locator(".card.kpi")).to_contain_text("(Whose partner at 75)")
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)
        made(remove(h.c, "Persn", h.c.get(f"/ui/api/persons/{partner['id']}").json(),
                    confirm=True))  # fmt: skip


def test_a_new_projections_typed_amount_follows_the_goal_chosen(browser, household):
    """S6.5.1: a retirement's typed amount is three, another goal's one: moved between them,
    the whole stays, taxable; a base not typed stays as it is."""
    h = household
    page, problems = signed_in(browser, h, "/ui/projections", 'button:has-text("New Projection")')
    page.click('button:has-text("New Projection")')
    dialog = page.locator(".dialog")
    expect(dialog.locator("#f-typed-taxable")).to_have_value(re.compile(r"^100,?000(\.00)?$"))
    dialog.get_by_role("radio", name="Savings target").click()
    expect(dialog.locator("#f-typed-amount")).to_have_value(re.compile(r"^100,?000(\.00)?$"))
    dialog.locator("#f-typed-amount").fill("7500")
    dialog.get_by_role("radio", name="Retirement").click()
    expect(dialog.locator("#f-typed-taxable")).to_have_value(re.compile(r"^7,?500(\.00)?$"))
    # Its picker by its place in the dialog: the projection behind it has one of its own.
    dialog.locator("#f-built-on").click()
    page.get_by_role("option", name="Chosen accounts").click()
    dialog.get_by_role("radio", name="Education").click()
    expect(dialog.locator("legend", has_text="Accounts")).to_have_count(1)
    assert problems == []
    page.close()


def test_a_mix_over_time_is_added_refused_by_row_charted_and_removed(browser, household):
    """S6.4.3: Add Point starts from the mix today (the typed amount's 60/40); a row's shares
    not adding up to 100% are refused under them at Run; saved, Mix by Year shows each class by
    year under the fan; a point at the person's age saves whose it is; removed, it goes, and
    so does the chart."""
    h = household
    p = _retire(h, "Mix over time", 62)
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-fees")
        page.click('button:has-text("Add Point")')
        expect(page.locator("#x-mix-usStocks-0")).to_have_value("60")
        expect(page.locator("#x-mix-bonds-0")).to_have_value("40")
        page.fill("#x-mix-date-0", "2040-01-01")
        page.fill("#x-mix-usStocks-0", "50")
        _run(page, problems, refused="mix-total-invalid")
        page.fill("#x-mix-bonds-0", "50")
        _run(page, problems)
        assert _inputs(h, p)["mixOverTime"] == [
            {"date": "2040-01-01", "mix": {"usStocks": 50, "bonds": 50}}
        ]
        card = page.locator('[data-help="mix-by-year"]')
        _show_table(page, card, problems)
        assert card.locator(".chart-table thead th").all_inner_texts() == [
            "Year", "US stocks", "Bonds"]  # fmt: skip
        assert card.locator(".chart-table tbody tr").first.inner_text().split("\t")[1:] == [
            "60%", "40%"]  # fmt: skip
        choose(page, "#x-mix-when-0", "age:0")
        page.fill("#x-mix-age-0", "70")
        _run(page, problems)
        assert _inputs(h, p)["mixOverTime"] == [
            {"age": 70, "person": 0, "mix": {"usStocks": 50, "bonds": 50}}
        ]
        page.click('button[aria-label="Remove this point"]')
        _run(page, problems)
        assert _inputs(h, p)["mixOverTime"] == []
        expect(page.locator('[data-help="mix-by-year"]')).to_have_count(0)
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _drop(h, p)
