"""Settings › Storage driven in headless Chromium against the seeded dev server (requirements
S16.17, S14.10): what expires each year, files no record names removed, Prune by category
with the password asked for again, how long statements are kept, and a category's period with
its parent's. The dev server has no expired files, so the section's figures and Prune's and
Remove's answers are stood in for."""

import contextlib

import pytest
from browser import pass_on
from devapp import api_items, toast, visit
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect

from moolakata import words as msg

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_storage")]

PASSWORD = "moolakata-dev"
FIGURES = {
    "databaseBytes": 3_813_376, "documentsBytes": 451_343,
    "expired": {"files": 3, "bytes": 2_000_000}, "later": {"files": 1, "bytes": 1000},
    "forever": {"files": 2, "bytes": 4000}, "deleted": {"files": 2, "bytes": 3000},
    "pruned": 5,
    "byYear": [
        {"year": 2027, "categories": [{"category": "Groceries", "files": 2, "bytes": 1000},
                                      {"category": "Medical", "files": 1, "bytes": 3000}]},
        {"year": 2028, "categories": [{"category": "Medical", "files": 1, "bytes": 500}]},
    ],
    "expiredBy": [{"category": "Groceries", "files": 2, "bytes": 1_500_000},
                  {"category": "Medical", "files": 1, "bytes": 500_000}],
    "keepStatementsYears": None,
    "orphans": {"files": 4, "bytes": 2_000_000_000},
}  # fmt: skip
AGAIN = {"code": "reauth-required", "detail": msg.text("reauth-required")}
CARD = '.card:has(h3:text-matches("^Storage"))'


def figures(page, **changes) -> None:
    """The section's figures stood in for, with `changes`; a request the page left is answered
    by nobody."""
    page.unroute_all(behavior="ignoreErrors")

    def answer(route):
        with contextlib.suppress(PlaywrightError):
            route.fulfill(json=FIGURES | changes)

    page.route("**/ui/api/settings/storage", answer)


def answers(page, url: str, *out: tuple[int, dict]) -> list[dict]:
    """`url` answered with each (status, body) in turn; what was sent, kept."""
    sent: list[dict] = []
    left = list(out)

    def answer(route):
        sent.append(route.request.post_data_json or {})
        status, body = left.pop(0)
        route.fulfill(status=status, json=body)

    page.route(url, answer)
    return sent


def test_what_expires_each_year_and_files_no_record_names(page):
    figures(page)
    visit(page, "/ui/settings/storage")
    bars = page.locator('[role=img][aria-label="What expires each year"]')
    expect(bars).to_be_visible()
    expect(bars.locator("[title^='Medical: 1 files']")).to_have_count(2)
    expect(page.locator(".legend", has_text="Groceries").last).to_contain_text("Medical")
    expect(page.locator("main")).to_contain_text("5 files pruned before.")
    orphans = page.locator(".list-item", has_text="files no record names")
    expect(orphans).to_contain_text("4 files no record names1.9 GB")
    answers(page, "**/ui/api/settings/storage/orphans/remove",
            (409, {"code": "busy", "detail": "A backup is running: try again after it."}),
            (200, {"files": 4, "bytes": 2_000_000_000}))  # fmt: skip
    orphans.get_by_role("button", name="Remove").click()
    toast(page, "A backup is running: try again after it.")
    orphans.get_by_role("button", name="Remove").click()
    toast(page, "4 files removed, 1.9 GB freed")
    page.unroute_all(behavior="ignoreErrors")
    page.problems[:] = [p for p in page.problems if not p.startswith("409 for ")]
    assert page.problems == []


def test_prune_by_category_asks_the_password_again(page):
    """S14.10.5: each category and the deleted documents ticked or not, the count typed to
    confirm; the password given again when the server asks for it."""
    figures(page)
    visit(page, "/ui/settings/storage")
    page.locator(CARD).get_by_role("button", name="Prune 5 Files (1.9 MB)").click()
    dialog = page.locator(".dialog")
    title = dialog.get_by_role("heading").first
    expect(title).to_have_text("Prune 5 Files")
    dialog.get_by_role("checkbox", name="Groceries").uncheck()
    expect(title).to_have_text("Prune 3 Files")
    dialog.get_by_role("checkbox", name="Deleted documents").uncheck()
    expect(title).to_have_text("Prune 1 Files")
    dialog.get_by_role("checkbox", name="Deleted documents").check()
    dialog.get_by_role("checkbox", name="Groceries").check()
    expect(title).to_have_text("Prune 5 Files")
    wrong = {"code": "count-wrong", "detail": "Type 5, the files to prune.",
             "errors": [{"field": "count", "code": "count-wrong",
                         "message": "Type 5, the files to prune."}]}  # fmt: skip
    sent = answers(page, "**/ui/api/settings/storage/prune", (422, wrong),
                   (403, AGAIN), (200, {"files": 5, "bytes": 2_003_000}))  # fmt: skip
    page.fill("#f-prune-count", "4")
    dialog.get_by_role("button", name="Prune").click()
    expect(page.locator("#f-prune-count-err")).to_have_text("Type 5, the files to prune.")
    page.fill("#f-prune-count", "5")
    dialog.get_by_role("button", name="Prune").click()
    page.fill("#f-reauth-password", PASSWORD)
    dialog.get_by_role("button", name="Prune").click()
    toast(page, "5 files pruned, 1.9 MB freed")
    expect(dialog).to_have_count(0)
    assert sent[-1] == {"categories": ["Medical", "Groceries"], "deleted": True, "count": 5}
    page.unroute_all(behavior="ignoreErrors")
    # With no deleted documents, the dialog offers none.
    figures(page, deleted={"files": 0, "bytes": 0})
    visit(page, "/ui/settings/storage")
    # Its figures drawn again first, so a page that draws others says what it drew instead.
    expect(page.locator(".content")).to_contain_text("Prune 3 Files (1.9 MB)")
    page.locator(CARD).get_by_role("button", name="Prune 3 Files (1.9 MB)").click()
    expect(dialog.get_by_role("checkbox", name="Deleted documents")).to_have_count(0)
    dialog.get_by_role("button", name="Close").click()
    page.unroute_all(behavior="ignoreErrors")
    page.problems[:] = [p for p in page.problems if not p.startswith(("403 for ", "422 for "))]
    assert page.problems == []


def test_how_long_statements_are_kept_is_saved_and_blank_again(page):
    visit(page, "/ui/settings/storage")
    field = page.locator("#f-keep-statements-years")
    field.fill("7")
    page.locator(f"{CARD} button.primary").click()
    toast(page, "Saved")
    visit(page, "/ui/settings/storage")
    expect(page.locator("#f-keep-statements-years")).to_have_value("7")
    page.locator("#f-keep-statements-years").fill("")
    page.locator(f"{CARD} button.primary").click()
    expect(page.locator(".toast", has_text="Saved")).to_have_count(1)
    assert page.problems == []


def period_row(page, path: str):
    """A category's rows in Keep Documents For, on the grid (#932)."""
    return page.locator("[role=row]", has=page.locator("[role=gridcell]", has_text=path))


def test_a_categorys_period_offers_its_parents(page):
    """S14.10.1.1: a category whose parent keeps its documents for 7 years shows the parent's
    period; under 7 years warns of audit windows; saved, the list reads again."""
    cats = api_items(page, "/ui/api/categories")
    child = next(c for c in cats if c.get("parentId") and c["kind"] != "transfer")
    parent_id = child["parentId"]

    def with_parent(route):
        v = pass_on(route).json()
        for c in v["items"]:
            if c["id"] == parent_id:
                c["keepDocumentsYears"] = 7
        route.fulfill(json=v)

    page.route("**/ui/api/categories", with_parent)
    visit(page, "/ui/settings/storage")
    row = period_row(page, child["path"])
    expect(row.first).to_contain_text("7 years, its parent's")
    row.first.get_by_role("button").click()
    dialog = page.locator(".dialog")
    field = dialog.locator("#f-keep-documents-years")
    expect(field).to_have_attribute("placeholder", "its parent's (7 years)")
    field.fill("3")
    expect(dialog).to_contain_text("Under 7 years: shorter than some IRS audit windows.")
    dialog.locator("footer button.primary").click()
    toast(page, "Saved")
    expect(dialog).to_have_count(0)
    page.unroute_all(behavior="ignoreErrors")
    expect(row.first).to_contain_text("3 years")
    # A category with no parent: a blank keeps its documents for ever.
    top = next(c for c in cats if not c.get("parentId") and c["kind"] != "transfer")
    period_row(page, top["path"]).first.get_by_role("button").click()
    expect(dialog.locator("#f-keep-documents-years")).to_have_attribute("placeholder", "for ever")
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_have_count(0)
    assert page.problems == []
