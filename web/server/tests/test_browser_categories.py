"""The household's categories in the browser (requirements S7.2.3, S7.2.4, S12.2.6), in headless
Chromium: Budgets › Categories lists the tree and adds one; a category's dialog renames it and
shows what is locked, with why; New category… at the end of a transaction's list makes one in
the same save, and in a row's list in a dialog of its own; and an admin's merge maps each of the
category's own categories, starting from the names they share. Settings › Storage's dialog for
a category warns while its documents are kept under 7 years, and its Prune offers the expired
files by category and the deleted documents' files apart."""

import pytest
from browser import (
    CHECKING_TXNS,
    GRID_ROWS,
    Household,
    choose,
    drawn_row,
    made,
    months_back,
    pass_on,
    press_in_dialog,
    row_by_id,
    scrolled_to,
    signed_in,
    value_of,
    wait,
)
from edits import make
from playwright.sync_api import expect

from moolakata.dev.waits import until

pytestmark = pytest.mark.browser

TAB = "/ui/budgets/none/categories"
TREE = "[role=grid][aria-label=Categories]"
CELL = f"{TREE} [role=gridcell]"  # the tree on the grid (#932)
# The tree drawn: a row is scrolled to before it is looked for (`drawn_row`).
ROWS = f"{TREE} {GRID_ROWS}"


def cats(h: Household) -> dict[str, dict]:
    return {x["path"]: x for x in h.c.get("/ui/api/categories").json()["items"]}


def new(h: Household, name: str, **kw) -> dict:
    return made(make(h.c, "Cat", name=name, kind=kw.pop("kind", "expense"), **kw))


def test_the_tab_lists_the_tree_and_adds_a_category(browser, household):
    h = household
    page, problems = signed_in(browser, h, TAB, ROWS)
    drawn_row(page, TREE, "Groceries")
    wait(page, f'{CELL}:has-text("Groceries")', problems)
    assert page.locator("[role=tab][aria-selected=true]").inner_text().strip() == "Categories"
    page.click('main button:has-text("Add Category")')
    wait(page, ".dialog #f-name", problems)
    page.fill(".dialog #f-name", "Browser pets")
    choose(page, ".dialog #f-tax-tag", "medical")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    drawn_row(page, TREE, "Browser pets")
    wait(page, f'{CELL}:has-text("Browser pets")', problems)
    got = cats(h)["Browser pets"]
    assert got["taxTag"] == "medical" and got["parentId"] is None and not got["shipped"]
    row = page.locator(f'{TREE} [role=row]:has-text("Browser pets")')
    assert "you" in row.inner_text()
    assert problems == []
    page.close()


def test_a_category_is_renamed_and_what_stays_is_locked(browser, household):
    h = household
    page, problems = signed_in(browser, h, TAB, ROWS)
    drawn_row(page, TREE, "Gifts")
    wait(page, f'{CELL}:has-text("Gifts")', problems)
    # The server counts in Gifts by its own rules: its kind stays, even for an admin.
    page.click('button[aria-label="Edit Gifts…"]')
    wait(page, ".dialog #f-name", problems)
    assert page.is_disabled(".dialog #f-kind") and not page.is_disabled(".dialog #f-under")
    assert page.locator('.dialog button:has-text("Delete")').count() == 0
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    mine = new(h, "Browser hobbies")
    page.reload()
    wait(page, ROWS, problems)
    row_by_id(page, TREE, mine["id"])
    wait(page, 'button[aria-label="Edit Browser hobbies…"]', problems)
    page.click('button[aria-label="Edit Browser hobbies…"]')
    wait(page, ".dialog #f-name", problems)
    page.fill(".dialog #f-name", "Browser crafts")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    drawn_row(page, TREE, "Browser crafts")
    wait(page, f'{CELL}:has-text("Browser crafts")', problems)
    assert cats(h)["Browser crafts"]["id"] == mine["id"]
    assert problems == []
    page.close()


def test_a_category_nothing_uses_is_deleted_from_its_dialog(browser, household):
    h = household
    spare = new(h, "Browser spare")
    page, problems = signed_in(browser, h, TAB, ROWS)
    row_by_id(page, TREE, spare["id"])
    wait(page, 'button[aria-label="Edit Browser spare…"]', problems)
    page.click('button[aria-label="Edit Browser spare…"]')
    wait(page, '.dialog button:has-text("Delete")', problems)
    page.click('.dialog button:has-text("Delete")')
    wait(page, '.dialog-ask-box button:text-is("Yes")', problems)
    page.click('.dialog-ask-box button:text-is("Yes")')
    wait(page, ".dialog", problems, state="detached")
    assert "Browser spare" not in cats(h)
    assert problems == []
    page.close()


TOP = ".dialog-layer:not([inert])"


def test_a_new_category_from_a_dialog_opens_over_it_and_is_chosen(browser, household):
    """S12.15.7: New category… opens New category over the transaction's dialog, which waits
    as it was; saved there, the category is chosen in the field that offered it. Cancelled,
    the choice is as it was."""
    h = household
    path = f"/ui/accounts/{h.checking['id']}/transactions"
    page, problems = signed_in(browser, h, path, 'main button:has-text("Add")')
    page.click('main button:has-text("Add")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill(".dialog #f-date", f"{months_back(1)}-14")
    page.fill(".dialog #f-amount", "-31.00")
    page.fill(".dialog #f-payee", "Browser vet")
    choose(page, ".dialog #f-category", "new-category")
    wait(page, f"{TOP} #d1-f-name", problems)
    assert page.locator(".dialog").count() == 2
    press_in_dialog(page, "Escape")
    wait(page, ".dialog-layer", problems, state="attached")
    until(page, "document.querySelectorAll('.dialog').length === 1")
    until(page, "document.querySelector('.dialog #f-category')?.dataset.value === ''")
    assert page.input_value(".dialog #f-payee") == "Browser vet", "the dialog beneath waits"
    choose(page, ".dialog #f-category", "new-category")
    wait(page, f"{TOP} #d1-f-name", problems)
    page.fill(f"{TOP} #d1-f-name", "Browser vet bills")
    choose(page, f"{TOP} #d1-f-under", label="Health")
    choose(page, f"{TOP} #d1-f-tax-tag", "medical")
    page.click(f"{TOP} footer button.primary")
    until(page, "document.querySelectorAll('.dialog').length === 1")
    made_cat = cats(h)["Health › Browser vet bills"]
    assert made_cat["taxTag"] == "medical"
    until(
        page, f"document.querySelector('.dialog #f-category')?.dataset.value === {made_cat['id']!r}"
    )
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    rows = h.c.get("/ui/api/transactions", params={"payee": "Browser vet"}).json()["items"]
    assert [t["categoryId"] for t in rows] == [made_cat["id"]]
    assert problems == []
    page.close()


def test_a_new_category_from_a_rows_list_opens_its_own_dialog(browser, household):
    h = household
    t = made(
        make(
            h.c,
            "Txn",
            accountId=h.checking["id"],
            date=f"{months_back(1)}-16",
            amount="-12.00",
            payee="Browser florist",
        )
    )
    path = f"/ui/accounts/{h.checking['id']}/transactions"
    page, problems = signed_in(browser, h, path, CHECKING_TXNS)
    row = row_by_id(page, CHECKING_TXNS, t["id"])
    # The row's category changed in its cell (S12.20.13), made there with New category….
    row.locator("[role=gridcell]", has_text="Uncategorized").dblclick()
    choose(page.get_by_label("Category of Browser florist"), None, "new-category")
    wait(page, ".dialog #f-name", problems)
    page.fill(".dialog #f-name", "Browser flowers")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    expect(row.locator(".pill", has_text="Browser flowers")).to_be_visible()
    page.get_by_role("button", name="Save", exact=True).click()
    wait(page, ".toast:has-text('Saved')", problems)
    assert (
        h.c.get(f"/ui/api/transactions/{t['id']}").json()["categoryId"]
        == cats(h)["Browser flowers"]["id"]
    )
    assert problems == []
    page.close()


def test_a_merge_maps_each_of_its_categories(browser, household):
    h = household
    pet = new(h, "Browser pet")
    dog = new(h, "Dog", parentId=pet["id"])
    cat = new(h, "Cat", parentId=pet["id"])
    pets = new(h, "Browser pets two")
    dogs = new(h, "dog", parentId=pets["id"])
    new(h, "Birds", parentId=pets["id"])
    page, problems = signed_in(browser, h, TAB, ROWS)
    row_by_id(page, TREE, pet["id"])
    wait(page, 'button[aria-label="Merge Browser pet…"]', problems)
    page.click('button[aria-label="Merge Browser pet…"]')
    wait(page, ".dialog #f-merge-into", problems)
    choose(page, ".dialog #f-merge-into", label="Browser pets two")
    dog_pick, cat_pick = (
        f".dialog #x-merge-child-{dog['id']}",
        f".dialog #x-merge-child-{cat['id']}",
    )
    wait(page, dog_pick, problems)
    # Dog meets dog, whatever the case; Cat has no namesake, so it moves across.
    assert value_of(page, dog_pick) == dogs["id"]
    assert value_of(page, cat_pick) == cat["id"]
    wait(page, '.dialog [data-help="merge-budgets"]', problems)
    page.click(".dialog footer button.danger")
    wait(page, '.dialog-ask-box button:text-is("Yes")', problems)
    page.click('.dialog-ask-box button:text-is("Yes")')
    wait(page, ".dialog", problems, state="detached")
    now = cats(h)
    assert "Browser pet" not in now and "Browser pets two › Cat" in now
    assert now["Browser pets two › dog"]["id"] == dogs["id"]
    assert problems == []
    page.close()


def test_documents_kept_under_seven_years_warn_only_while_under(browser, household):
    """S14.10.1.1, R3.12: Keep documents for warns at 6 years; the warning goes at 7, and again
    once it is blank. Left unsaved, the category keeps its period."""
    h = household
    before = cats(h)["Entertainment"]["keepDocumentsYears"]
    keep = '[role=grid][aria-label="Keep documents for"]'
    page, problems = signed_in(browser, h, "/ui/settings/storage", f"{keep} {GRID_ROWS}")
    # Its row drawn first: the list holds every category, and draws those in view.
    scrolled_to(page, keep, "Entertainment").get_by_role(
        "button", name="Edit Entertainment"
    ).click()
    years = ".dialog #f-keep-documents-years"
    hint = ".dialog .field:has(#f-keep-documents-years) .hint"
    wait(page, years, problems)
    assert page.locator(hint).count() == 0, "a blank keeps them for ever: no warning"
    page.fill(years, "6")
    wait(page, f'{hint}:text-is("Under 7 years: shorter than some IRS audit windows.")', problems)
    page.fill(years, "7")
    wait(page, hint, problems, state="detached")
    page.fill(years, "6")
    wait(page, hint, problems)
    page.fill(years, "")
    wait(page, hint, problems, state="detached")
    page.keyboard.press("Escape")  # blank again, it is unchanged: it closes without asking
    wait(page, ".dialog", problems, state="detached")
    assert cats(h)["Entertainment"]["keepDocumentsYears"] == before
    assert problems == []
    page.close()


def test_storage_counts_deleted_documents_files_and_prune_offers_them_on_their_own(
    browser, household
):
    """S14.10.4, S14.10.5: the deleted documents' files are a part of the pie of their own and
    a row of Prune's preview; unticked, Prune leaves them, and says so to the server."""
    import json

    h = household
    sent = []

    def storage(route):
        out = pass_on(route)
        body = {
            **out.json(),
            "expired": {"files": 2, "bytes": 2048},
            "expiredBy": [{"category": "Groceries", "files": 2, "bytes": 2048}],
            "deleted": {"files": 3, "bytes": 3072},
        }
        route.fulfill(response=out, body=json.dumps(body))

    def prune(route):
        sent.append(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json", body='{"files":2,"bytes":2048}')

    button = 'button:has-text("Prune 5 Files (5 KB)")'
    page, problems = signed_in(browser, h, "/ui/settings/storage", "h3")
    page.route("**/ui/api/settings/storage", storage)
    page.route("**/ui/api/settings/storage/prune", prune)
    page.reload()
    wait(page, button, problems)
    assert "Deleted documents, can be pruned · 3 · 3 KB" in page.inner_text("main")
    page.click(button)
    row = '.dialog label:has-text("Deleted documents")'
    wait(page, row, problems)
    wait(page, '.dialog label:has-text("Type 5 to confirm")', problems)
    page.click(f"{row} input")
    wait(page, '.dialog label:has-text("Type 2 to confirm")', problems)
    page.fill(".dialog #f-prune-count", "2")
    page.click(".dialog footer button.danger")
    wait(page, ".dialog", problems, state="detached")
    assert sent == [{"categories": ["Groceries"], "deleted": False, "count": 2}]
    assert problems == []
    page.close()
