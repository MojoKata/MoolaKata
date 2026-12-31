"""Categories' dialogs driven in headless Chromium (requirements S7.2.3, S7.2.4): a category's
fields locked for one who isn't an admin, each with why; a delete asked, kept on No, kept
when it fails; Find Them asking before it drops changes; and a merge that maps its
categories, names the budgets whose plans change, is asked first, and says why the server
refused it. What a non-admin is shown is the server's answer, changed."""

import json

import pytest
from browser import choose, drawn_row, made, months_back, pass_on, row_by_id, signed_in, wait
from edits import make
from test_budgets import save_plan

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_categories")]

TAB = "/ui/budgets/none/categories"
TREE = "[role=grid][aria-label=Categories]"
CELL = f"{TREE} [role=gridcell]"  # the tree on the grid (#932)
FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)
ASK = ".dialog-ask-box"


def press(page, tool: str, cat: dict) -> None:
    """A category's row tool pressed: the household's categories grow with every test a worker
    runs, so its row is scrolled to first."""
    row_by_id(page, TREE, cat["id"])
    page.click(f'button[aria-label="{tool} {cat["name"]}…"]')


def new(h, name: str, **kw) -> dict:
    return made(make(h.c, "Cat", name=name, kind=kw.pop("kind", "expense"), **kw))


def as_seen(page, name: str, **shape) -> None:
    """The categories list with `name`'s row changed to `shape`."""

    def fulfill(route):
        got = pass_on(route)
        body = got.json()
        for c in body["items"]:
            if c["name"] == name:
                allowed = {**c["allowed"], **shape.pop("allowed", {})} if shape else c["allowed"]
                c.update(shape, allowed=allowed)
                shape["allowed"] = allowed
        route.fulfill(response=got, body=json.dumps(body))

    page.route("**/ui/api/categories", fulfill)


@pytest.mark.parametrize(
    ("shape", "why"),
    [
        ({"serverNamed": True}, "This category is counted by its own rules"),
        ({"shipped": True}, "Only admins change a shipped category’s parent, kind and tax tag."),
        ({"createdById": "User_other"}, "Only admins change another user’s category’s parent"),
        ({}, "It is in use now: only admins change its parent, kind and tax tag."),
    ],
)
def test_a_category_locked_for_the_reader_says_why(browser, household, shape, why):
    h = household
    name = f"Cov locked {len(shape)}{next(iter(shape), 'inuse')}"
    cat = new(h, name)
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    allowed = {"change": False, "delete": False, "merge": False}
    as_seen(page, name, allowed=allowed, **shape)
    page.goto(h.base + TAB)
    press(page, "Edit", cat)
    wait(page, ".dialog #f-under", problems)
    assert page.locator(".dialog #f-under").is_disabled()
    # Why it is off is its label's tooltip, never a line (R3.12, S12.19.1).
    tip = page.locator(".dialog .field:has(#f-under) label [data-tip]").get_attribute("data-tip")
    assert tip.startswith(why), tip
    assert not page.locator(".dialog .field:has(#f-under) .hint").count()
    if not shape.get("serverNamed"):
        danger = page.locator(".dialog footer .btn.danger")
        tip = danger.get_attribute("data-tip")
        assert tip == (
            "Only admins delete a shipped category"
            if shape.get("shipped")
            else "Only admins delete another user’s category"
        )
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_delete_is_asked_kept_on_no_and_kept_when_it_fails(browser, household):
    h = household
    doomed = new(h, "Cov doomed category")
    page, problems = signed_in(browser, h, TAB, TREE)
    press(page, "Edit", doomed)
    wait(page, ".dialog footer .btn.danger", problems)
    page.click(".dialog footer .btn.danger")
    page.click(f'{ASK} button:text-is("No")')
    wait(page, ASK, problems, state="detached")
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
    )
    page.click(".dialog footer .btn.danger")
    page.click(f'{ASK} button:text-is("Yes")')
    wait(page, ".dialog .info-bar", problems)
    assert page.locator(".dialog").count() == 1
    page.unroute("**/ui/api/save")
    page.keyboard.press("Escape")
    wait(page, ".dialog", problems, state="detached")
    assert any(
        c["name"] == "Cov doomed category" for c in h.c.get("/ui/api/categories").json()["items"]
    )
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


def test_find_them_asks_before_dropping_changes(browser, household):
    """S12.2.6: changed, Find Them asks first; Keep Editing stays in the dialog. One who can't
    merge is told an admin can."""
    h = household
    cat = new(h, "Cov found")
    made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{months_back(1)}-09",
              amount="-3.00", payee="Cov found shop", categoryId=cat["id"]))  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    as_seen(page, "Cov found", allowed={"merge": False})
    page.goto(h.base + TAB)
    press(page, "Edit", cat)
    wait(page, '.dialog button:has-text("Find Them")', problems)
    assert "An admin can merge it into another category." in page.inner_text(".dialog .in-use")
    page.fill(".dialog #f-name", "Cov found again")
    page.click('.dialog button:has-text("Find Them")')
    wait(page, '.dialog:has-text("Save Your Changes?")', problems)
    page.click('.dialog:has-text("Save Your Changes?") button:has-text("Keep")')
    wait(page, '.dialog:has-text("Save Your Changes?")', problems, state="detached")
    assert page.input_value(".dialog #f-name") == "Cov found again"
    assert page.locator("aside.tour").count() == 0
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_merge_maps_names_the_budgets_is_asked_and_says_why_it_was_refused(browser, household):
    """S7.2.4: its categories are mapped, one moved by hand; the budgets whose plans change are
    named; it is asked first, and No keeps it; refused at a field, it says so there; a
    preview that fails says why, and Merge waits."""
    h = household
    pet = new(h, "Cov pet")
    dog = new(h, "Cov dog", parentId=pet["id"])
    pets = new(h, "Cov pets two")
    hound = new(h, "Hound", parentId=pets["id"])
    b = made(make(h.c, "Bdgt", name="Cov pet budget", accountIds=[h.checking["id"]]))
    made(save_plan(h.c, b, f"{months_back(1)}-01", [{"categoryId": pet["id"], "amount": "9.00"}]))
    page, problems = signed_in(browser, h, TAB, TREE)
    press(page, "Merge", pet)
    wait(page, ".dialog #f-merge-into", problems)
    choose(page, ".dialog #f-merge-into", label="Cov pets two")
    pick = f".dialog #x-merge-child-{dog['id']}"
    wait(page, pick, problems)
    choose(page, pick, hound["id"])
    wait(page, '.dialog [data-help="merge-budgets"]:has-text("Cov pet budget")', problems)
    said = " ".join(page.inner_text('.dialog [data-help="merge-budgets"]').split())
    assert said.startswith("The plans of Cov pet budget change")
    page.click(".dialog footer button.danger")
    page.click(f'{ASK} button:text-is("No")')
    wait(page, ASK, problems, state="detached")
    at_into = {"field": "into", "code": "into-invalid", "message": "Not that one."}
    refused = {"status": 422, "code": "invalid", "detail": "Not merged.", "errors": [at_into]}
    page.route(
        "**/ui/api/categories/*/merge",
        lambda route: route.fulfill(
            status=422, content_type="application/problem+json", body=json.dumps(refused)
        ),
    )
    page.click(".dialog footer button.danger")
    page.click(f'{ASK} button:text-is("Yes")')
    wait(page, '.dialog .field:has(#f-merge-into) .err:has-text("Not that one.")', problems)
    assert page.locator(".dialog .notice.bad").count() == 0
    page.route(
        "**/ui/api/categories/*/merge-preview",
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
    )
    choose(page, pick, dog["id"])
    wait(page, '.dialog .notice.bad:has-text("Something broke.")', problems)
    assert page.locator(".dialog footer button.danger").is_disabled()
    assert [p for p in problems if "500 for" not in p and "422 for" not in p] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_two_categories_added_in_one_visit_both_show(browser, household):
    """S7.2.3: each added shows in the list at once, before the server's word of it comes, or
    with none: the page reads its own lists again."""
    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/events", lambda route: route.abort())
    page.goto(h.base + TAB)
    wait(page, 'main button:has-text("Add Category")', problems)
    for name in ("Cov first added", "Cov second added"):
        page.click('main button:has-text("Add Category")')
        wait(page, ".dialog #f-name", problems)
        page.fill(".dialog #f-name", name)
        page.click(".dialog footer button.primary")
        wait(page, ".dialog", problems, state="detached")
        drawn_row(page, TREE, name)
        wait(page, f'{CELL}:has-text("{name}")', problems)
    assert problems == []
    page.close()
