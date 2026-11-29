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
