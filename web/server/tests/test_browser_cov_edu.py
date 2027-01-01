"""A 529's tabs driven in headless Chromium (requirements S1.8): its beneficiary chosen in
Settings, the facts on its Overview, a deposit tagged with who made it, a gift over the
exclusion, the years' withdrawals against expenses, a qualified expense's year, a qualified
expense with its document and removed, and the Goal tab from no beneficiary to a projection;
each list that fails to load says why, and one who only reads sees the expense's actions off."""

import json
import re

import pytest
from browser import (
    GRID_ROWS,
    choose,
    grid_cell,
    grid_named,
    grid_rows,
    made,
    months_back,
    pass_on,
    signed_in,
    wait,
)
from edits import make, plan529, saved
from playwright.sync_api import expect
from test_browser_cov_documents import uploaded  # noqa: F401 (a fixture)
from test_documents import png

from moolakata import words as msg
from moolakata.dev.waits import until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_edu")]

FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)


def answered(page, pattern: str, change) -> None:
    """The server's answer at `pattern`, changed by `change` (its body in, a body out)."""

    def fulfill(route):
        got = pass_on(route)
        route.fulfill(response=got, body=json.dumps(change(got.json())))

    page.route(pattern, fulfill)


def failing(page, pattern: str) -> None:
    page.route(
        pattern,
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
    )


def a_529(h, name: str, beneficiary: bool = True) -> dict:
    a = made(make(h.c, "Acct", name=name, type="529", institution="my529"))
    if beneficiary:
        lisa = h.extra["lisa"]["personId"]
        saved(plan529(h.c, a["id"], planState="Utah", planName="my529", beneficiaryId=lisa,
                      openedOn="2018-05-02"))  # fmt: skip
    return a


def test_the_beneficiary_is_chosen_in_settings_and_named_on_the_overview(browser, household):
    """S1.8.1: Settings › The Plan chooses the beneficiary from the household's people; the
    Overview names them, and the plan opened, with no Roth rollover day yet, says only when."""
    h = household
    a = a_529(h, "Cov 529 plan", beneficiary=False)
    lisa = h.c.get(f"/ui/api/persons/{h.extra['lisa']['personId']}").json()
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/settings", "#f-beneficiary")
    choose(page, "#f-beneficiary", lisa["id"])
    page.fill("#f-opened-on", "2019-08-01")
    page.click('main button.primary:has-text("Save")')
    page.locator(".toast", has_text="Saved").wait_for()
    plan = h.c.get(f"/ui/api/accounts/{a['id']}/plan529").json()
    assert (plan["beneficiaryId"], plan["openedOn"]) == (lisa["id"], "2019-08-01")

    def no_rollover(body):
        return {**body, "rollover": {**body["rollover"], "possibleFrom": None}}

    answered(page, f"**/ui/api/accounts/{a['id']}/plan529", no_rollover)
    page.goto(h.base + f"/ui/accounts/{a['id']}")
    opened = page.locator(".facts .list-item", has_text="Opened")
    wait(page, '.facts .list-item:has-text("Opened")', problems)
    assert " ".join(opened.inner_text().split()) == "Opened Aug 1, 2019"
    assert lisa["name"] in page.locator(".facts .list-item", has_text="Beneficiary").inner_text()
    assert problems == []
    page.close()


def test_a_deposit_is_tagged_with_who_made_it_and_a_gift_over_the_exclusion_is_marked(
    browser, household
):
    """S1.8.2: a deposit not yet tagged is from the owner until its From is changed, which
    saves at once; a year's gift past the annual exclusion is marked over, for Form 709."""
    h = household
    a = a_529(h, "Cov 529 gifts")
    y = months_back(0)[:4]
    made(make(h.c, "Cntrb", accountId=a["id"], date=f"{y}-02-01", amount="25000"))
    made(make(h.c, "Txn", accountId=a["id"], date=f"{y}-03-05", kind="deposit", amount="300"))
    path = f"/ui/accounts/{a['id']}/contributions"
    page, problems = signed_in(browser, h, path, "text=Against the Annual Gift Exclusion")
    over = grid_named(page, "Contributions by contributor and year").locator(".pill")
    assert over.inner_text() == "over"
    assert over.get_attribute("data-tip") == "Over the exclusion, so it is reported on Form 709."
    lisa = h.extra["lisa"]["personId"]
    # From is changed in its cell (S12.20.13): its picker drawn there, kept with Enter.
    march = grid_rows(grid_named(page, "Contributions")).filter(has_text="Mar 5")
    grid_cell(march, 1).dblclick()
    choose(page, '[aria-label^="Who the Mar 5"]', f"person:{lisa}")
    page.keyboard.press("Enter")
    page.locator(".toast", has_text="Saved").wait_for()
    rows = h.c.get(f"/ui/api/accounts/{a['id']}/contributions").json()["rows"]
    [tagged] = [r for r in rows if r["date"] == f"{y}-03-05"]
    assert (tagged["contributor"], bool(tagged["id"])) == (f"person:{lisa}", True)
    assert problems == []
    page.close()


@pytest.mark.parametrize(
    ("tab", "fails"),
    [
        ("contributions", "contributions"),
        ("contributions", "plan529"),
        ("withdrawals", "withdrawals"),
        ("goal", "goal"),
    ],
)
def test_a_529_tab_that_fails_to_load_says_why(browser, household, tab, fails):
    """S12.19.2: the tab's list, or the plan it is read with, failing says why."""
    h = household
    a = a_529(h, f"Cov 529 failing {tab} {fails}")
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", ".facts")
    failing(page, f"**/ui/api/accounts/{a['id']}/{fails}")
    page.goto(h.base + f"/ui/accounts/{a['id']}/{tab}")
    wait(page, ".notice.bad", problems)
    assert page.locator(".notice.bad").inner_text() == "Something broke. (err_t)"
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


def test_withdrawals_name_what_was_rolled_over_and_not_covered(browser, household):
    """S1.8.3: a year's distributions against its qualified expenses, with what was rolled
    over and what no expense covers, marked."""
    h = household
    a = a_529(h, "Cov 529 years")

    def years(body):
        y = {"year": 2025, "distributions": "9000", "expenses": "6000", "rolledOver": "1000",
             "notCovered": "2000"}  # fmt: skip
        return {**body, "years": [y]}

    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", ".facts")
    answered(page, f"**/ui/api/accounts/{a['id']}/withdrawals", years)
    page.goto(h.base + f"/ui/accounts/{a['id']}/withdrawals")
    grid = grid_named(page, "Distributions against qualified expenses")
    wait(page, f"[role=grid] {GRID_ROWS}", problems)
    cells = grid.locator(GRID_ROWS).first.locator("[role=gridcell]")
    assert cells.all_inner_texts() == ["2025", "$9,000.00", "$6,000.00", "$1,000.00", "$2,000.00"]
    assert (
        grid_cell(grid.locator(GRID_ROWS).first, 4).locator(".pill.warn").inner_text()
        == "$2,000.00"
    )
    assert problems == []
    page.close()


def test_a_qualified_expense_keeps_its_document_and_is_removed(browser, household, uploaded):  # noqa: F811
    """S1.8.3, S9.3: an expense paid in December counted in the next year says so; a document
    added to it is uploaded and kept with it, counted on its line; it is removed by its
    button."""
    h = household
    a = a_529(h, "Cov 529 expenses")
    y = int(months_back(0)[:4]) - 1
    made(make(h.c, "QExpn", accountId=a["id"], date=f"{y}-12-28", kind="tuition",
              amount="4000", year=y + 1, description="Spring tuition"))  # fmt: skip
    # One with no description goes by its kind.
    made(make(h.c, "QExpn", accountId=a["id"], date=f"{y}-09-01", kind="books", amount="90"))
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/withdrawals",
                               '.list-item:has-text("Spring tuition")')  # fmt: skip
    line = page.locator(".list-item", has_text="Spring tuition")
    assert f"counts in {y + 1}" in line.inner_text()
    files = line.locator('input[type="file"]')
    bill = {"name": "bill.png", "mimeType": "image/png", "buffer": png((30, 60, 200))}
    stub = {"name": "stub.png", "mimeType": "image/png", "buffer": png((200, 60, 30))}
    held = []
    page.route(
        "**/ui/api/documents", lambda route: route.continue_() if held else held.append(route)
    )
    files.set_input_files([bill])
    # Its row action is off while it uploads (S12.20.19).
    line.locator('button[aria-label^="Add a document"][data-tip="Uploading…"]').wait_for()
    until(page, lambda: held, what="the upload held")
    held[0].continue_()
    page.unroute("**/ui/api/documents")
    page.locator(".toast", has_text="Uploaded 1 document").wait_for()
    wait(page, '.list-item:has-text("Spring tuition"):has-text("1 document")', problems)
    # The same file again is the document kept already: only the other is kept with it too.
    files.set_input_files([bill, stub])
    page.locator(".toast", has_text="Uploaded 2 documents").wait_for()
    wait(page, '.list-item:has-text("Spring tuition"):has-text("2 documents")', problems)
    # A link that can't be saved says why.
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
    )
    files.set_input_files([{**bill, "name": "late.png", "buffer": png((90, 90, 90))}])
    page.locator(".toast", has_text="Something broke.").wait_for()
    page.unroute("**/ui/api/save")
    wait(
        page,
        '.list-item:has-text("Spring tuition") button[aria-label^="Add a document"]'
        ':not([aria-disabled="true"])',
        problems,
    )
    assert "2 documents" in line.inner_text()
    page.click('button[aria-label="Remove Spring tuition"]')
    page.locator(".toast", has_text="Expense removed").wait_for()
    wait(page, '.list-item:has-text("Spring tuition")', problems, state="detached")
    assert page.locator('button[aria-label^="Remove Books"]').count() == 1
    left = h.c.get(f"/ui/api/accounts/{a['id']}/withdrawals").json()["expenses"]
    assert [x["kind"] for x in left] == ["books"]
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


def test_an_expenses_year_is_saved_and_one_too_far_refused_at_its_field(browser, household):
    """S1.8.3, R3.11: Add Qualified Expense's Year says what a blank gets, the year of the
    date as typed; a year two from the year paid is refused at the Year field with why, and
    the year after it is saved and said on the expense's line."""
    h = household
    a = a_529(h, "Cov 529 year")
    form_at = 'form:has-text("Add Qualified Expense")'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/withdrawals", form_at)
    form = page.locator(form_at)
    year = form.locator("#f-year")
    expect(year).to_have_attribute("placeholder", re.compile(r"^\d{4}, the year paid$"))
    y = int(months_back(0)[:4]) - 1
    form.locator("#f-paid-on").fill(f"{y}-12-28")
    expect(year).to_have_attribute("placeholder", f"{y}, the year paid")
    form.locator("#f-amount").fill("4000")
    form.locator("#f-description").fill("Spring term")
    year.fill(str(y + 2))
    form.locator("button.primary").click()
    expect(form.locator("#f-year-err")).to_contain_text(
        msg.text("year-too-far", {"first": y - 1, "last": y + 1})
    )
    url = f"/ui/api/accounts/{a['id']}/withdrawals"
    assert h.c.get(url).json()["expenses"] == []
    year.fill(str(y + 1))
    expect(form.locator("#f-year-err")).to_have_count(0)
    form.locator("button.primary").click()
    page.locator(".toast", has_text="Expense added").wait_for()
    (e,) = h.c.get(url).json()["expenses"]
    assert (e["date"], e["year"], e["description"]) == (f"{y}-12-28", y + 1, "Spring term")
    expect(page.locator(".list-item", has_text="Spring term")).to_contain_text(f"counts in {y + 1}")
    # The refusal is the save's answer, a 422; nothing else went wrong.
    assert [p for p in problems if "422 for" not in p] == []
    page.close()


def test_one_who_only_reads_sees_an_expenses_actions_off_and_who_made_a_deposit(browser, household):
    """S12.19.1, S12.18.6: read only, an expense's Document and remove are shown off with why,
    and a deposit with no one named reads as a dash."""
    h = household
    a = a_529(h, "Cov 529 read")
    y = months_back(0)[:4]
    made(make(h.c, "QExpn", accountId=a["id"], date=f"{y}-01-10", kind="books",
              amount="120"))  # fmt: skip
    made(make(h.c, "Txn", accountId=a["id"], date=f"{y}-01-05", kind="deposit", amount="50"))

    def read_only(body):
        return {**body, "access": {**body["access"], "writable": False}}

    def unnamed(body):
        return {**body, "rows": [{**r, "name": None} for r in body["rows"]]}

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    answered(page, f"**/ui/api/accounts/{a['id']}", read_only)
    answered(page, f"**/ui/api/accounts/{a['id']}/contributions", unnamed)
    page.goto(h.base + f"/ui/accounts/{a['id']}/withdrawals")
    wait(page, '.list-item:has-text("Books")', problems)
    line = page.locator(".list-item", has_text="Books")
    for b in (
        line.locator('button[aria-label^="Add a document"]'),
        line.locator('button[aria-label^="Remove"]'),
    ):
        assert b.get_attribute("aria-disabled") == "true"
        assert b.get_attribute("data-tip")
    assert line.locator('input[type="file"]').count() == 0
    page.goto(h.base + f"/ui/accounts/{a['id']}/contributions")
    # Whom a deposit was from reads as its value, a dash for none, its cell never opened.
    row = grid_rows(grid_named(page, "Contributions")).first
    expect(grid_cell(row, 1)).to_contain_text("—")
    expect(grid_cell(row, 1)).to_have_attribute("aria-readonly", "true")
    assert problems == []
    page.close()


def test_the_goal_tab_asks_for_a_beneficiary_then_projects_their_education(browser, household):
    """S1.8.4: with no beneficiary, Goal points to Settings; with one and no projection yet,
    its button makes one, shown with its funding, its years and their costs."""
    h = household
    a = a_529(h, "Cov 529 goal", beneficiary=False)
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/goal",
                               "text=No beneficiary chosen")  # fmt: skip
    settings = page.locator("main a.btn", has_text="Settings")
    assert settings.get_attribute("href") == f"/ui/accounts/{a['id']}/settings"
    lisa = h.extra["lisa"]["personId"]
    saved(plan529(h.c, a["id"], beneficiaryId=lisa, openedOn="2018-05-02"))
    page.reload()
    wait(page, "text=No education projection yet", problems)
    page.click('main button:has-text("Education")')
    page.locator(".toast", has_text="Education projection made").wait_for()
    wait(page, "main .chart-box", problems)
    assert page.locator("main a", has_text="Change it in Projections").count() == 1
    assert "% funded" in page.locator("main h3 .pill").inner_text()
    assert page.locator(".facts h3", has_text="Its Years").count() == 1
    assert problems == []
    page.close()


@pytest.mark.parametrize(
    ("funded", "basis", "status", "tone", "said"),
    [
        ("100", "typed", "on track", "ok", "typed"),
        ("40", "public", "untracked", "warn", "the shipped public average"),
    ],
)
def test_a_goals_funding_tone_cost_and_status(browser, household, funded, basis, status, tone,
                                              said):  # fmt: skip
    """S1.8.4: fully funded is shown ok, under it a warning; a cost typed says so, a shipped
    one names its average; a tracked status is shown, untracked is not."""
    h = household
    a = a_529(h, f"Cov 529 goal {tone}")
    r = h.c.post(f"/ui/api/accounts/{a['id']}/goal")
    assert r.status_code in (200, 201), r.text

    def shaped(body):
        x = body["projection"]
        ans = {**x["result"]["answer"], "funded": funded, "costBasis": basis}
        x = {**x, "status": status, "result": {**x["result"], "answer": ans}}
        return {**body, "projection": x}

    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", ".facts")
    answered(page, f"**/ui/api/accounts/{a['id']}/goal", shaped)
    page.goto(h.base + f"/ui/accounts/{a['id']}/goal")
    wait(page, "main .chart-box", problems)
    assert page.locator("main h3 .pill").get_attribute("class") == f"pill {tone}"
    assert f"today, {said}" in page.locator("main p.small.dim").inner_text()
    pills = page.locator("main .toolbar .pill")
    assert pills.all_inner_texts() == ([] if status == "untracked" else [status])
    assert problems == []
    page.close()
