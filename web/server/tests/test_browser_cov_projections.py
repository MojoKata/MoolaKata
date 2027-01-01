"""Projections driven in headless Chromium (requirements S6): an active plan's Share and Stop
Following, its re-baseline question closed unanswered, an education scenario's typed cost and
what it is built on, a rule of withdrawal's own figure, a projection shared with a user
shown on their Dashboard or not, and its mix and returns listed in the classes' stated
order. What
a test changes in the household's retirement plan is put back after it."""

import re

import pytest
from browser import (
    PASSWORD,
    RESET_RETRIES,
    SAVED_TOAST,
    choices,
    choose,
    client,
    made,
    open_page,
    press_in_dialog,
    signed_in,
    wait,
)
from edits import change, make, remove, saved, share
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_projections")]

NOOR_PW = "a long passphrase for noor"


def projection(h, pid: str) -> dict:
    return h.c.get(f"/ui/api/projections/{pid}").json()


def test_a_new_projection_opens_within_the_app(browser, household):
    """S12.2, S6.2.1: New Projection, created, opens the projection made, in the page it was
    made from, as every screen's new record opens; a retirement's Social Security row rises
    with inflation, said so, since a save refuses an income that doesn't say (R3.11)."""
    h = household
    page, problems = signed_in(browser, h, "/ui/projections", "text=Retire at 62")
    page.evaluate("() => { window.cov_stayed = true; }")
    page.get_by_role("button", name="New Projection").first.click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-name", problems)
    dialog.locator("#f-name").fill("Cov new plan")
    dialog.get_by_role("button", name="Save", exact=True).click()
    page.wait_for_url(re.compile(r".*/ui/projections/Prjct_\w+$"))
    pid = page.url.rsplit("/", 1)[1]
    try:
        page.locator(".toolbar b", has_text="Cov new plan").wait_for()
        assert page.evaluate("() => window.cov_stayed === true"), "the page was loaded afresh"
        assert projection(h, pid)["inputs"]["income"] == [
            {"label": "Social Security", "person": 0, "fromAge": 67, "monthly": 2500,
             "inflates": True, "taxed": 85}
        ]  # fmt: skip
    finally:
        made(remove(h.c, "Prjct", projection(h, pid), confirm=True))
    assert problems == []
    page.close()


def test_share_opens_the_projections_sharing(browser, household):
    h = household
    retire = h.extra["retire"]
    page, problems = signed_in(browser, h, f"/ui/projections/{retire['id']}", "text=Retire at 62")
    page.get_by_role("button", name="Share", exact=True).click()
    wait(page, ".dialog", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_stop_following_makes_an_active_plan_a_scenario_again(browser, household):
    """S6.7: Stop Following ends the plan's tracking; it stays as a scenario."""
    h = household
    retire = h.extra["retire"]
    page, problems = signed_in(browser, h, f"/ui/projections/{retire['id']}", "text=Retire at 62")
    try:
        page.get_by_role("button", name="Stop Following").click()
        page.locator(SAVED_TOAST, has_text="It is a scenario again").wait_for()
        page.get_by_role("button", name="Make Active").wait_for()
        assert projection(h, retire["id"])["active"] is False
    finally:
        made(h.c.post(f"/ui/api/projections/{retire['id']}/activate"))
    assert problems == []
    page.close()


def test_make_active_refused_for_another_reason_says_why_and_stays_open(browser, household):
    """S6.7.1: Make Active refused for a reason other than a plan made active meanwhile (the
    scenario deleted elsewhere while its dialog was open): the dialog says the server's
    words and stays open, and nothing is made active."""
    h = household
    on = {"kind": "accounts", "ids": [h.extra["savings"]["id"]]}
    goal = {"target": 50000, "date": "2030-01-01", "monthly": 0, "fees": 0.1}
    p = made(make(h.c, "Prjct", name="Cov plan deleted meanwhile", goal="savings", builtOn=on,
                  inputs=goal))  # fmt: skip
    page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-fees")
    page.click('.toolbar button:has-text("Make Active")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    made(remove(h.c, "Prjct", projection(h, p["id"]), confirm=True))
    refused = h.c.post(f"/ui/api/projections/{p['id']}/activate")
    assert refused.status_code == 404, refused.text
    page.click('.dialog footer button:has-text("Make Active")')
    wait(page, f'.dialog:has-text("{refused.json()["detail"]}")', problems)
    expect(page.locator(".dialog")).to_have_count(1)
    assert [x for x in problems if "404" not in x] == []
    page.close()


def test_the_rebaseline_question_closed_unanswered_runs_nothing(browser, household):
    """S6.7.4: an active plan's inputs changed ask whether its baseline moves; closing the
    question unanswered leaves the plan as it was."""
    h = household
    retire = h.extra["retire"]
    before = projection(h, retire["id"])
    page, problems = signed_in(browser, h, f"/ui/projections/{retire['id']}", "#f-horizon-age")
    page.locator("#f-horizon-age").fill("94")
    page.get_by_role("button", name="Run", exact=True).click()
    ask = page.locator(".dialog", has=page.locator("#dialog-title", has_text="Re-baseline?"))
    ask.wait_for()
    assert "Retire at 62 is active." in ask.inner_text()
    press_in_dialog(page, "Escape")
    ask.wait_for(state="detached")
    assert projection(h, retire["id"])["version"] == before["version"]
    assert problems == []
    page.close()


def test_an_education_scenarios_cost_typed_and_what_it_is_built_on(browser, household):
    """S6.4: Cost per year typed asks for the cost; Built on a typed amount asks for it, and
    a portfolio chosen in its place asks for none; For names a household person."""
    h = household
    lisa = h.extra["lisa"]["personId"]
    plan = made(make(h.c, "Prjct", name="Cov college", goal="education",
                     builtOn={"kind": "typed", "amount": 5000},
                     inputs={"beneficiary": {"kind": "person", "id": lisa}, "startAge": 18,
                             "schoolYears": 4, "costBasis": "public", "monthly": 200,
                             "fees": 0.1}))  # fmt: skip
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{plan['id']}", "#f-cost-basis")
        assert page.locator("#f-cost").count() == 0
        choose(page.locator("#f-cost-basis"), None, "typed")
        page.locator("#f-cost").fill("31000")
        expect(page.locator("#f-typed-amount")).to_have_value(re.compile(r"^5,?000(\.00)?$"))
        page.locator("#f-typed-amount").fill("7500")
        portfolio = f"portfolio:{h.extra['portfolio']['id']}"
        choose(page.locator("#f-built-on"), None, portfolio)
        page.locator("#f-typed-amount").wait_for(state="detached")
        choose(page.locator("#f-built-on"), None, "typed")
        page.locator("#f-typed-amount").wait_for()
        who = page.locator("#f-beneficiary")
        options = choices(who, values=True)
        assert f"person:{lisa}" in options
        other = next(o for o in options if o != f"person:{lisa}")
        choose(who, None, other)
        choose(who, None, f"person:{lisa}")
        page.get_by_role("button", name="Run", exact=True).click()
        page.locator(SAVED_TOAST).first.wait_for()
        saved = projection(h, plan["id"])
        assert saved["inputs"]["costBasis"] == "typed"
        assert str(saved["inputs"]["cost"]) in ("31000", "31000.0", "31000.00")
        assert saved["builtOn"]["kind"] == "typed"
        page.locator(SAVED_TOAST).first.wait_for(state="detached", timeout=30_000)
        # A shipped average reads no typed cost: chosen, the cost goes with the typed one (R3.11).
        choose(page.locator("#f-cost-basis"), None, "private")
        page.locator("#f-cost").wait_for(state="detached")
        page.get_by_role("button", name="Run", exact=True).click()
        page.locator(SAVED_TOAST).first.wait_for()
        saved = projection(h, plan["id"])["inputs"]
        assert saved["costBasis"] == "private" and "cost" not in saved
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Prjct", projection(h, plan["id"]), confirm=True))


def test_a_withdrawal_rule_chosen_keeps_only_its_own_figure(browser, household):
    """S6.2.1, R3.11: a rule of withdrawal holds only its own figure: a percentage chosen starts
    at 4%, and a fixed amount chosen in its place asks for the amount, never keeping the
    percentage beside it."""
    h = household
    inputs = {**projection(h, h.extra["retire"]["id"])["inputs"]}
    plan = made(make(h.c, "Prjct", name="Cov withdrawal", goal="retirement",
                     builtOn={"kind": "typed", "taxable": 5000}, inputs=inputs))  # fmt: skip
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{plan['id']}", "#f-withdrawal")
        choose(page.locator("#f-withdrawal"), None, "percent")
        expect(page.locator("#f-withdrawal-percent")).to_have_value(re.compile(r"^4(\.0+)?$"))
        page.get_by_role("button", name="Run", exact=True).click()
        page.locator(SAVED_TOAST).first.wait_for()
        page.locator(SAVED_TOAST).first.wait_for(state="detached", timeout=30_000)
        assert projection(h, plan["id"])["inputs"]["withdrawal"] == {
            "method": "percent",
            "percent": 4,
        }
        choose(page.locator("#f-withdrawal"), None, "fixed")
        expect(page.locator("#f-withdrawal-amount")).to_have_value("")
        page.locator("#f-withdrawal-amount").fill("55000")
        page.get_by_role("button", name="Run", exact=True).click()
        page.locator(SAVED_TOAST).first.wait_for()
        got = projection(h, plan["id"])["inputs"]["withdrawal"]
        assert got["method"] == "fixed" and "percent" not in got
        assert str(got["amount"]) in ("55000", "55000.0", "55000.00")
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Prjct", projection(h, plan["id"]), confirm=True))


@pytest.fixture(scope="module")
def noor(household):
    """Noor, who has joined, with the household's retirement plan shared to read."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    user = made(make(h.c, "User", displayName="Noor Aziz", username="noor",
                     email="noor@home.lan", sex="female"))  # fmt: skip
    written = [m for m in h.c.get("/ui/api/settings/email").json()["outbox"]
               if m["state"] == "kept"]  # fmt: skip
    [mail] = [m for m in written if "noor@home.lan" in m["recipient"]]
    text = h.c.get(f"/ui/api/settings/email/outbox/{mail['id']}").json()["text"]
    token = re.search(r"https?://\S+#(\S+)", text).group(1)
    with client(h.base) as anon:
        made(anon.post("/ui/api/invitations/accept", json={"token": token, "password": NOOR_PW}))
    pid = h.extra["retire"]["id"]
    made(share(h.c, "projection", pid, users={user["id"]: "read"}))
    yield user
    made(share(h.c, "projection", pid, users={user["id"]: "none"}))


def test_a_projection_shared_with_me_is_shown_on_my_dashboard_or_not(browser, household, noor):
    """S6.8.3: a shared active plan is shown on the receiver's Dashboard by their own choice,
    a record of theirs, and taken off again."""
    h = household
    pid = h.extra["retire"]["id"]
    page, problems = open_page(browser, h.base + "/ui/")
    r = page.request.post(h.base + "/ui/api/session", data={"login": "noor", "password": NOOR_PW},
                          headers={"Origin": h.base}, max_retries=RESET_RETRIES)  # fmt: skip
    assert r.ok, r.text()
    page.goto(h.base + f"/ui/projections/{pid}")
    box = page.locator("#f-show-on-dashboard")
    wait(page, "#f-show-on-dashboard", problems)
    was = box.is_checked()
    box.click()
    # A switch (S12.18.17): its state is aria-checked.
    on = "#f-show-on-dashboard[aria-checked=true]"
    off = "#f-show-on-dashboard[aria-checked=false]"
    wait(page, off if was else on, problems)
    box.click()
    wait(page, on if was else off, problems)
    assert problems == []
    page.close()


def test_a_shared_projections_returns_list_the_classes_in_their_stated_order(
    browser, household, noor
):
    """S6.3, #778: one shared a projection but not its mix sees its owner's assumptions class by
    class in the order Profile › Assumptions lists them, whatever order the owner's saved
    figures are kept in."""
    h = household
    pid = h.extra["retire"]["id"]
    view = h.c.get("/ui/api/assumptions").json()
    before = next(x for x in view["sets"] if x["isDefault"])
    figures = {**before["figures"], "inflation": 3.1}
    if before["id"]:
        mine = saved(change(h.c, "Asmpt", before, figures=figures))
    else:
        mine = made(make(h.c, "Asmpt", name=before["name"], isDefault=True, figures=figures))
    try:
        page, problems = open_page(browser, h.base + "/ui/")
        r = page.request.post(h.base + "/ui/api/session",
                              data={"login": "noor", "password": NOOR_PW},
                              headers={"Origin": h.base}, max_retries=RESET_RETRIES)  # fmt: skip
        assert r.ok, r.text()
        page.goto(h.base + f"/ui/projections/{pid}")
        line = page.locator("[data-help=projected-value] div", has_text="assumptions): ")
        wait(page, "[data-help=projected-value]:has-text('Inflation: 3.1%')", problems)
        assert "its mix: not shared with you" in page.inner_text("[data-help=projected-value]")
        shown = line.inner_text().split("assumptions): ", 1)[1].split(", ")
        labels = [re.sub(r" -?[\d.]+% ± [\d.]+%$", "", x).lower() for x in shown]
        assert labels == [label.lower() for _, label in view["classes"]]
        assert problems == []
        page.close()
    finally:
        # Its figures as they were: a default stays (S6.3.2.2).
        saved(change(h.c, "Asmpt", mine, figures=before["figures"]))


def _listed(page, starts: str) -> list[str]:
    """The asset classes a line of the projected value lists, by label, in its order."""
    line = page.locator("[data-help=projected-value] div", has_text=starts).inner_text()
    inside = line.split(" (", 1)[1].rstrip(")") if starts == "Starts from" else line
    inside = inside.split("assumptions): ", 1)[-1]
    return [re.sub(r" -?[\d.]+%( ± [\d.]+%)?$", "", x).lower() for x in inside.split(", ")]


def test_a_mix_and_its_returns_list_the_classes_in_their_stated_order(browser, household):
    """S6.3, #778: built on a mix that names bonds before US stocks, the mix it starts from
    and the returns are listed in the order Profile › Assumptions lists the classes, never the
    order the mix named them in."""
    h = household
    inputs = {
        "people": [{"personId": h.c.get("/ui/api/profile").json()["personId"], "retireAge": 62}],
        "contribution": {"taxable": 20000, "growth": 0},
        "horizonAge": 95,
        "fees": 0.1,
    }
    on = {"kind": "typed", "taxable": 400000, "allocation": {"bonds": 40, "usStocks": 60}}
    p = made(make(h.c, "Prjct", name="Mixed order", goal="retirement", builtOn=on,
                  inputs=inputs))  # fmt: skip
    try:
        weights = h.c.get(f"/ui/api/projections/{p['id']}").json()["result"]["weights"]
        assert list(weights) == ["bonds", "usStocks"]
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-until")
        wait(page, "[data-help=projected-value]", problems)
        stated = [label.lower() for _, label in h.c.get("/ui/api/assumptions").json()["classes"]]
        want = [x for x in stated if x in ("us stocks", "bonds")]
        assert _listed(page, "Starts from") == want
        assert _listed(page, "assumptions): ") == want
        assert problems == []
        page.close()
    finally:
        now = h.c.get(f"/ui/api/projections/{p['id']}").json()
        made(remove(h.c, "Prjct", now, confirm=True))
