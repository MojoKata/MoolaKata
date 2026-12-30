"""A loan's left-out rows and documents driven in headless Chromium (requirements S1.9.3,
S1.9.8): rows the start now lets in are added, one or more, and one with no payee goes as a
row; read only, Move Start is off with why; a Leave Them Out that fails says why; files
added are kept, counted, and a keep that fails says why."""

import json

import pytest
from browser import months_back, pass_on, signed_in, upload_asked, wait
from test_browser_cov_documents import uploaded  # noqa: F401 (a fixture)
from test_browser_loans import new_loan  # noqa: F401 (a fixture)
from test_documents import png

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_loans")]

FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)
CARD = '.card:has(h3:text("Left Out of Imports"))'


def failing(route):
    route.fulfill(status=500, content_type="application/json", body=FAILED)


@pytest.fixture
def left_out(household, new_loan):  # noqa: F811
    """A mortgage whose import left a row out, dated before it starts."""
    from test_accounts import wait_job
    from test_loans_routes import loan_ofx

    h = household
    a = new_loan("Cov left-out", principal="300000", startDate=f"{months_back(1)}-01",
                 termMonths=360, rate="6")  # fmt: skip
    first = months_back(2).replace("-", "")
    r = h.c.post(
        f"/ui/api/accounts/{a['id']}/imports",
        files={"file": ("home.ofx", loan_ofx((f"{first}15", "500.00", "cov1")))},
    )
    assert r.status_code == 202, r.text
    assert wait_job(h.c, r.json())["state"] == "done"
    return a


def rows_as(page, change) -> None:
    def fulfill(route):
        if route.request.method != "GET":
            return route.continue_()
        got = pass_on(route)
        body = got.json()
        return route.fulfill(
            response=got, body=json.dumps({**body, "items": change(body["items"])})
        )

    page.route("**/ui/api/imports/*/left-out*", fulfill)


@pytest.mark.parametrize(("many", "said"), [(1, "1 row added"), (2, "2 rows added")])
def test_rows_the_start_now_lets_in_are_added(browser, household, left_out, many, said):
    h = household
    a = left_out
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    rows_as(
        page,
        lambda items: [
            {**items[0], "id": f"{items[0]['id']}{n}", "fits": True, "payee": None}
            for n in range(many)
        ],
    )
    added = []

    def add(route):
        if route.request.method != "POST":
            return route.fallback()
        added.append(json.loads(route.request.post_data)["rows"])
        return route.fulfill(status=200, content_type="application/json", body="{}")

    page.route("**/ui/api/imports/*/left-out", add)
    page.goto(h.base + f"/ui/accounts/{a['id']}")
    wait(page, CARD, problems)
    card = page.locator(CARD)
    assert card.locator(".list-item .grow").first.inner_text().startswith("Row")
    assert "on or after the start now" in card.inner_text()
    assert card.locator(".pill.warn").count() == 0
    card.get_by_role("button", name="Add Them").click()
    page.locator(".toast", has_text=said).wait_for()
    assert len(added) == 1 and len(added[0]) == many
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_an_add_that_fails_says_why(browser, household, left_out):
    h = household
    a = left_out
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    rows_as(page, lambda items: [{**items[0], "fits": True}])
    page.route(
        "**/ui/api/imports/*/left-out",
        lambda route: failing(route) if route.request.method == "POST" else route.fallback(),
    )
    page.goto(h.base + f"/ui/accounts/{a['id']}")
    wait(page, CARD, problems)
    page.locator(CARD).get_by_role("button", name="Add Them").click()
    page.locator(".toast", has_text="Something broke.").wait_for()
    assert page.locator(CARD).count() == 1
    assert [p for p in problems if "500 for" not in p] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_read_only_move_the_start_is_off_and_a_leave_out_that_fails_says_why(
    browser, household, left_out
):
    h = household
    a = left_out

    def read_only(route):
        got = pass_on(route)
        body = got.json()
        body["access"] = {**body["access"], "writable": False}
        route.fulfill(response=got, body=json.dumps(body))

    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", CARD)
    card = page.locator(CARD)
    page.route("**/ui/api/save", failing)
    card.get_by_role("button", name="Leave Them Out").click()
    page.locator(".toast", has_text="Something broke.").wait_for()
    assert card.count() == 1
    page.unroute("**/ui/api/save")
    page.route(f"**/ui/api/accounts/{a['id']}", read_only)
    page.reload()
    wait(page, CARD, problems)
    move = card.get_by_role("button", name="Move Start")
    assert move.get_attribute("aria-disabled") == "true" and move.get_attribute("data-tip")
    assert [p for p in problems if "500 for" not in p] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_documents_added_are_kept_and_a_keep_that_fails_says_why(
    browser,
    household,
    uploaded,  # noqa: F811 (set up first, so it tidies up after the loan has gone)
    new_loan,  # noqa: F811
):
    h = household
    a = new_loan("Cov loan papers", principal="20000", startDate=f"{months_back(3)}-01",
                 termMonths=60, rate="5")  # fmt: skip
    docs = '.card:has(h3:text("Documents"))'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", docs)
    files = page.locator("#f-account-files")
    files.set_input_files(
        [
            {"name": "note.png", "mimeType": "image/png", "buffer": png((1, 2, 3))},
            {"name": "deed.png", "mimeType": "image/png", "buffer": png((3, 2, 1))},
        ]
    )
    upload_asked(page)
    page.locator(".toast", has_text="2 documents kept").wait_for()
    wait(page, f'{docs} .list-item:has-text("deed.png")', problems)
    page.route("**/ui/api/save", failing)
    files.set_input_files({"name": "lien.png", "mimeType": "image/png", "buffer": png((9, 9, 9))})
    upload_asked(page)
    page.locator(".toast", has_text="Something broke.").wait_for()
    assert page.locator(f"{docs} .list-item", has_text="lien.png").count() == 0
    assert [p for p in problems if "500 for" not in p] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()
