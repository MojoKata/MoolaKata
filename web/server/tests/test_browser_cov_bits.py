"""Smaller pieces driven in headless Chromium: Rules' Apply says how many it set, one or more
(S2.7); a rule's Delete asks first and says why it failed (S12.2.3.2); an account's plans
name each active one's status, or active (S6.8.2); the tour's pane is widened and narrowed by
the arrow keys (S12.17); a tag typed and taken off again before the save is not made
(S12.18.12)."""

import json

import pytest
from browser import drawn_row, made, months_back, pass_on, signed_in, wait
from edits import make
from test_browser_rules import new_rule
from test_budgets import save_plan

from moolakata.dev.waits import until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_bits")]

FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)
RULES = "/ui/transactions/rules"


def answers(page, pattern: str, said: list) -> None:
    """Each request to `pattern` answered by the next of `said`: (status, body)."""
    page.route(
        pattern,
        lambda route: route.fulfill(
            status=said[0][0], content_type="application/json", body=json.dumps(said.pop(0)[1])
        ),
    )


def test_apply_says_how_many_transactions_it_set(browser, household):
    h = household

    def some(route):
        got = pass_on(route)
        route.fulfill(response=got, body=json.dumps({**got.json(), "uncategorised": 4}))

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/rules", some)
    answers(page, "**/ui/api/rules/apply", [(200, {"changed": 1}), (200, {"changed": 3})])
    page.goto(h.base + RULES)
    wait(page, 'button:has-text("Apply to 4 Uncategorised")', problems)
    apply = page.locator("button", has_text="Uncategorised")
    apply.click()
    page.locator(".toast", has_text="Set 1 transaction").wait_for()
    apply.click()
    page.locator(".toast", has_text="Set 3 transactions").wait_for()
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_rules_delete_asks_first_and_says_why_it_failed(browser, household):
    h = household
    r = new_rule(h, "cov delete me")
    page, problems = signed_in(browser, h, f"{RULES}/{r['id']}", ".rule-pane #f-payee-contains")
    ask = page.get_by_role("alertdialog", name="Delete This Rule?")
    page.click('.rule-pane button:has-text("Delete")')
    ask.get_by_role("button", name="No").click()
    wait(page, ".dialog-ask-box", problems, state="detached")
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
    )
    page.click('.rule-pane button:has-text("Delete")')
    ask.get_by_role("button", name="Yes").click()
    page.locator(".toast", has_text="Something broke.").wait_for()
    assert page.url.endswith(r["id"])
    assert any(x["id"] == r["id"] for x in h.c.get("/ui/api/rules").json()["items"])
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


@pytest.mark.parametrize(
    ("status", "shown", "tone"),
    [
        ("on track", "on track", "pill ok"),
        ("untracked", "active", "pill "),
        (None, "active", "pill "),
    ],
)
def test_an_accounts_active_plan_names_its_status(browser, household, status, shown, tone):
    h = household
    a = made(make(h.c, "Acct", name=f"Cov planned {shown} {status}", type="savings"))

    def planned(route):
        got = pass_on(route)
        body = got.json()
        on = {"kind": "accounts", "ids": [a["id"]]}
        row = {"id": "Prjct_cov", "name": "Cov rainy day", "active": True, "status": status,
               "headline": "Reaches its target.", "builtOn": on}  # fmt: skip
        route.fulfill(response=got, body=json.dumps({**body, "items": [*body["items"], row]}))

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/projections*", planned)
    page.goto(h.base + f"/ui/accounts/{a['id']}")
    wait(page, '.card:has(h3:text-is("Plan")) .list-item', problems)
    pill = page.locator('.card:has(h3:text-is("Plan")) .list-item .pill')
    assert (pill.inner_text(), pill.get_attribute("class")) == (shown, tone)
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_the_tours_pane_is_widened_and_narrowed_by_the_arrow_keys(browser, household):
    h = household
    cat = made(make(h.c, "Cat", name="Cov tour toys", kind="expense"))
    made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{months_back(1)}-12",
              amount="-9.00", payee="Cov tour shop", categoryId=cat["id"]))  # fmt: skip
    b = made(make(h.c, "Bdgt", name="Cov tour budget", accountIds=[h.checking["id"]]))
    made(save_plan(h.c, b, f"{months_back(2)}-01", [{"categoryId": cat["id"], "amount": "5.00"}]))
    tab = "/ui/budgets/none/categories"
    tree = "[role=grid][aria-label=Categories]"
    page, problems = signed_in(browser, h, tab, tree)
    # The household's categories grow with every test a worker runs: its row is scrolled to.
    drawn_row(page, tree, "Cov tour toys")
    page.click('button[aria-label="Edit Cov tour toys"]')
    wait(page, ".dialog .in-use", problems)
    page.click('.dialog button:has-text("Find Them")')
    wait(page, "aside.tour .tour-step", problems)
    edge = page.get_by_role("separator", name="Width of the tour")

    def width():
        return round(page.locator("aside.tour").bounding_box()["width"])

    was = width()
    edge.focus()
    page.keyboard.press("ArrowLeft")
    until(page, lambda: width() == was + 20, what="the tour wider by 20")
    page.keyboard.press("ArrowRight")
    until(page, lambda: width() == was, what="the tour back")
    page.keyboard.press("End")
    assert width() == was
    page.get_by_role("button", name="Close the tour").click()
    assert problems == []
    page.close()


def test_a_tag_typed_and_taken_off_before_the_save_is_not_made(browser, household):
    h = household
    a = made(make(h.c, "Acct", name="Cov tagged", type="checking"))
    made(make(h.c, "Txn", accountId=a["id"], date=f"{months_back(1)}-04", amount="-4.00",
              payee="Cov tag cafe"))  # fmt: skip
    tool = ':is(tr, [role=row]):has-text("Cov tag cafe") .row-tool'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/transactions", tool)
    page.click(':is(tr, [role=row]):has-text("Cov tag cafe") .row-tool')
    wait(page, "#f-tags", problems)
    # Each made by New Tag (S12.18.12.1), in the draft until the save.
    new_tag = page.locator(".dialog .tag-slot").get_by_role("button", name="New Tag")
    page.click("#f-tags")
    page.keyboard.type("cov kept")
    new_tag.click()
    page.keyboard.type("cov dropped")
    new_tag.click()
    page.locator('.dialog [aria-label="Remove cov dropped"]').click()
    wait(page, '.dialog .tag[aria-label="cov dropped"]', problems, state="detached")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    names = {t["name"] for t in h.c.get("/ui/api/tags").json()["items"]}
    assert "cov kept" in names and "cov dropped" not in names
    assert problems == []
    page.close()
