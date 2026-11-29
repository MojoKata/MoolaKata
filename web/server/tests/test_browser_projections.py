"""The Projections screen (requirements S6): making one active asks first about each plan it
turns off, by name, for every goal type. The records made are taken away again, so the shared
household's other figures stay as they were.
"""

import pytest
from browser import made, signed_in, wait
from edits import make, remove

pytestmark = pytest.mark.browser

SPENT = {"monthly": 0, "fees": 0.1}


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
                       inputs={"beneficiary": me, **SPENT}))  # fmt: skip
    private = made(make(h.c, "Prjct", name="College private", **goal,
                        inputs={"beneficiary": me, **SPENT}))  # fmt: skip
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
        confirm = {"confirm": [{"code": "replaces-active", "id": car["id"]}]}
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
        "people": [{"name": "Admin", "birthYear": 1979, "retireAge": age}],
        "contribution": {"amount": 20000, "growth": 0},
        "horizonAge": 95,
        "fees": 0.1,
    }
    return made(make(h.c, "Prjct", name=name, goal="retirement",
                     builtOn={"kind": "typed", "amount": 400000}, inputs=inputs))  # fmt: skip


def _target(h, name, monthly):
    inputs = {"target": 60000, "date": "2030-06-01", "monthly": monthly, "fees": 0.1}
    return made(make(h.c, "Prjct", name=name, goal="savings",
                     builtOn={"kind": "typed", "amount": 20000}, inputs=inputs))  # fmt: skip


def _rows(page) -> dict[str, list[str]]:
    rows = page.locator('.card[data-help="compare"] tbody tr')
    return {r.locator("a").inner_text(): r.locator("td.num").all_inner_texts() for r in rows.all()}


def test_compare_sets_projections_of_one_goal_side_by_side(browser, household):
    """S6.6: Compare offers each goal type with two or more projections, all of the first
    chosen; each one's answer in a row, its median path on one chart; two at least."""
    h = household
    early, late = _retire(h, "Compare at 60", 60), _retire(h, "Compare at 67", 67)
    house, car = _target(h, "Compare house", 900), _target(h, "Compare car", 0)
    try:
        page, problems = signed_in(browser, h, "/ui/projections", 'button:has-text("Compare")')
        page.click('button:has-text("Compare")')
        page.wait_for_url("**/ui/projections/compare")
        wait(page, ".card:has(h3:has-text('Median Paths'))", problems)
        goals = page.locator('[aria-label="Goal type"] button').all_inner_texts()
        assert goals == ["Retirement", "Savings target"], "education has one or none"
        heads = page.locator('.card[data-help="compare"] thead th').all_inner_texts()
        assert heads == ["Projection", "Chance the Money Lasts", "Median at Retirement"]
        rows = _rows(page)
        assert set(rows) == {"Retire at 62", "Compare at 60", "Compare at 67"}
        for p in (early, late):
            a = h.c.get(f"/ui/api/projections/{p['id']}").json()["result"]["answer"]
            got = rows[p["name"]]
            assert got[0] == f"{round(float(a['chance']) * 100)}% to 95"
            assert got[1].endswith(f"({a['retireYear']})")
        # The chart's table lists each one's median by year.
        page.click('.card:has(h3:has-text("Median Paths")) button:has-text("Show as table")')
        chart = page.locator('.card:has(h3:has-text("Median Paths")) thead th').all_inner_texts()
        assert chart[0] == "Year" and chart[1:] == list(rows), "the table's order"
        # One left out; then one alone is not a comparison.
        page.click('[aria-label="Projections to compare"] button:has-text("Retire at 62")')
        wait(page, ".card[data-help='compare'] tbody tr >> nth=1", problems)
        assert set(_rows(page)) == {"Compare at 60", "Compare at 67"}
        page.click('[aria-label="Projections to compare"] button:has-text("Compare at 60")')
        wait(page, ".empty:has-text('Choose two or more to compare')", problems)
        assert page.locator("h3:has-text('Median Paths')").count() == 0
        # Another goal type: all of its projections, with the saving that would reach each.
        page.click('[aria-label="Goal type"] button:has-text("Savings target")')
        wait(page, ".card[data-help='compare'] th:has-text('Monthly Saving')", problems)
        rows = _rows(page)
        assert set(rows) == {"Compare house", "Compare car"}
        a = h.c.get(f"/ui/api/projections/{house['id']}").json()["result"]["answer"]
        assert rows["Compare house"][0] == f"{round(float(a['chance']) * 100)}%"
        assert rows["Compare house"][1].endswith("(Jun 1, 2030)")
        assert problems == []
        page.close()
    finally:
        _drop(h, early, late, house, car)


def test_compare_shows_an_education_goal_and_a_saving_none_reaches(browser, household):
    """S6.6, S6.2.2, S6.2.3: an education goal compares its funding, its median when school
    starts and the saving that would fund it; a goal no saving reaches says so."""
    h = household
    me = {"kind": "person", "id": h.c.get("/ui/api/profile").json()["personId"]}
    goal = {"goal": "education", "builtOn": {"kind": "typed", "amount": 1000}}
    a, b = (
        made(make(h.c, "Prjct", name=n, **goal, inputs={"beneficiary": me, **SPENT}))
        for n in ("Compare school A", "Compare school B")
    )

    def none_reaches(route):
        got = route.fetch()
        body = got.json()
        body["result"]["answer"]["neededMonthly"] = None
        route.fulfill(response=got, json=body)

    try:
        page, problems = signed_in(browser, h, "/ui/projections", 'button:has-text("Compare")')
        page.route(f"**/ui/api/projections/{b['id']}", none_reaches)
        page.goto(h.base + "/ui/projections/compare")
        wait(page, '[aria-label="Goal type"] button:has-text("Education")', problems)
        page.click('[aria-label="Goal type"] button:has-text("Education")')
        wait(page, ".card[data-help='compare'] th:has-text('Funded')", problems)
        rows = _rows(page)
        x = h.c.get(f"/ui/api/projections/{a['id']}").json()["result"]["answer"]
        assert rows["Compare school A"][0] == f"{round(float(x['funded']))}%"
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
    page, problems = signed_in(browser, h, "/ui/projections", 'button:has-text("Compare")')
    button = page.locator('button:has-text("Compare")')
    assert button.get_attribute("aria-disabled") == "true"
    assert button.get_attribute("data-tip") == (
        "Compare needs two or more projections of one goal type."
    )
    early = _retire(h, "Compare gone", 60)
    try:
        page.route(f"**/ui/api/projections/{early['id']}", lambda r: r.fulfill(status=404,
                   json={"code": "not-found", "detail": "Not found"}))  # fmt: skip
        page.goto(h.base + "/ui/projections/compare")
        wait(page, ".card[data-help='compare'] .notice.bad", problems)
        assert page.locator("h3:has-text('Median Paths')").count() == 0
        assert [p for p in problems if "404" not in p] == []
        page.close()
    finally:
        _drop(h, early)
