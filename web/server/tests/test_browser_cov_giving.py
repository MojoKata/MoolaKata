"""Giving (requirements S7.9, S12.2.9), in headless Chromium: last year without a plan, its
target set as a fixed amount and then a percent of the AGI; the plan shared; goods worth an
appraisal noted on Overview; a donation recorded from a transaction, from shares, and deleted;
a donor-advised fund's grant recorded and paid, and one funded from shares; an acknowledgement
attached; a donation read by one who reads the plan; the organisations listed and failed."""

import datetime as dt
import re

import pytest
from browser import (
    SAVED_TOAST,
    choices,
    choose,
    drawn_row,
    expect_choice,
    grid_cell,
    made,
    signed_in,
    wait,
)
from edits import make, remove, share
from joined import join, signed_in_as
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov-giving")]

DIALOG = ".dialog"
YEAR = dt.date.today().year
# The household's donations and organisations, which its tests add to: a row is scrolled to.
DONATIONS = '[role=grid][aria-label="Donations"]'
ORGANISATIONS = '[role=grid][aria-label="Organisations"]'


def donations(h) -> list[dict]:
    return h.c.get("/ui/api/giving/donations", params={"year": YEAR}).json()["items"]


def test_last_years_target_is_set_as_an_amount_then_a_percent_of_the_agi(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/giving", "main .card.kpi")
    page.get_by_role("button", name=str(YEAR - 1), exact=True).click()
    wait(page, f'main .empty:has-text("No giving plan for {YEAR - 1} yet")', problems)
    page.get_by_role("button", name="Set Target").click()
    wait(page, f'{DIALOG}:has-text("Giving Plan {YEAR - 1}") #x-target-kind', problems)
    page.locator(f"{DIALOG} #x-target-kind").get_by_role("radio", name="A fixed amount").click()
    page.fill(f"{DIALOG} #f-amount", "5,000")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Giving plan saved")', problems)
    target = "[data-help=target] .delta"
    wait(page, f'{target}:has-text("a fixed amount")', problems)
    # Changed to a percent of the AGI estimate, typed.
    page.locator(target).get_by_role("button", name="Edit").click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    page.locator(f"{DIALOG} #x-target-kind").get_by_role("radio", name="Percent of income").click()
    choose(page, f"{DIALOG} #f-income-basis", "agi")
    wait(page, f'{DIALOG} label[for=f-income]:text-is("AGI estimate")', problems)
    page.fill(f"{DIALOG} #f-income", "120,000")
    page.click(f"{DIALOG} footer button.primary")
    # The percent, never set on a fixed amount, is refused blank (R3.11).
    wait(page, f"{DIALOG} .field:has(#f-percent) .err", problems)
    page.fill(f"{DIALOG} #f-percent", "8")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{target}:has-text("estimated AGI")', problems)
    plan = h.c.get("/ui/api/giving", params={"year": YEAR - 1}).json()["plan"]
    assert (plan["targetKind"], plan["incomeBasis"], float(plan["income"])) == (
        "percent",
        "agi",
        120000,
    )
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_the_plan_is_shared_from_its_target(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/giving", "[data-help=target] .delta")
    page.locator("[data-help=target] .delta a", has_text="Share").click()
    share = f'.dialog:has-text("Share “Giving plan {YEAR}”")'
    wait(page, share, problems)
    page.click(".dialog-x")
    wait(page, share, problems, state="detached")
    assert problems == []
    page.close()


def test_goods_worth_an_appraisal_are_noted_and_a_donation_is_deleted(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/giving/donations", "main [role=grid]")
    page.locator("main").get_by_role("button", name="Add Donation").click()
    wait(page, f"{DIALOG} #f-kind", problems)
    choose(page, f"{DIALOG} #f-kind", "goods")
    wait(page, f'{DIALOG} label[for=f-amount]:text-is("Fair market value")', problems)
    expect(page.locator(f"{DIALOG} #f-from-account")).to_have_count(0)
    choose(page, f"{DIALOG} #f-organisation", label="St. Mark's Parish")
    page.fill(f"{DIALOG} #f-amount", "6,000")
    page.fill(f"{DIALOG} #f-description", "Upright piano")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Donation recorded")', problems)
    page.goto(h.base + "/ui/giving")
    notes = "main .notice.mt:not(.bad)"
    wait(page, f'{notes}:has-text("Form 8283")', problems)
    said = [re.sub(r"\s+", " ", x) for x in page.locator(notes).all_inner_texts()]
    assert any("Upright piano to St. Mark's Parish is over $5,000" in x for x in said), said
    # Its row opens what changes after the fact; deleted, asked first.
    page.goto(h.base + "/ui/giving/donations")
    # Its row by its kind and value: the household's tests give other goods.
    piano = re.compile(r"(?=.*Goods)(?=.*\$6,000\.00)")
    drawn_row(page, DONATIONS, piano).locator(".row-tool").click()
    wait(page, f"{DIALOG} footer button.primary", problems)
    assert "Upright piano" in page.locator(DIALOG).inner_text()
    page.locator(DIALOG).get_by_role("button", name="Delete").click()
    page.get_by_role("button", name="No", exact=True).click()
    page.locator(DIALOG).get_by_role("button", name="Delete").click()
    page.get_by_role("button", name="Yes", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Donation deleted")', problems)
    expect(page.locator(f"{DONATIONS} [role=row]", has_text=piano)).to_have_count(0)
    assert not [d for d in donations(h) if d["kind"] == "goods"]
    assert problems == []
    page.close()


def test_a_transaction_filed_under_giving_is_recorded_as_a_donation(browser, household):
    h = household
    made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{YEAR}-01-20", amount="-75.00",
              payee="Red Cross", categoryId=h.cats["Giving"]))  # fmt: skip
    row = 'main [role=row]:has-text("from a transaction")'
    page, problems = signed_in(browser, h, "/ui/giving/donations", DONATIONS)
    drawn_row(page, DONATIONS, "from a transaction").locator(".row-tool").click()
    wait(page, f"{DIALOG} #f-kind", problems)
    # Cash alone, from the transaction: no account to choose.
    kinds = choices(page, f"{DIALOG} #f-kind", values=True)
    assert kinds == ["cash"]
    expect(page.locator(f"{DIALOG} #f-from-account")).to_have_count(0)
    assert page.input_value(f"{DIALOG} #f-amount") == "75.00"
    choose(page, f"{DIALOG} #f-organisation", label="St. Mark's Parish")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Donation recorded")', problems)
    wait(page, row, problems, state="detached")
    [d] = [x for x in donations(h) if x["date"] == f"{YEAR}-01-20"]
    assert (d["kind"], float(d["amount"]), d["name"]) == ("cash", 75.0, "St. Mark's Parish")
    assert problems == []
    page.close()


def test_shares_are_given_from_a_lot_with_an_acknowledgement(browser, household):
    from test_receipts import png  # a colour of its own: the same file is the same receipt

    h = household
    page, problems = signed_in(browser, h, "/ui/giving/donations", "main [role=grid]")
    page.locator("main").get_by_role("button", name="Add Donation").click()
    wait(page, f"{DIALOG} #f-kind", problems)
    choose(page, f"{DIALOG} #f-kind", "qcd")
    expect_choice(page, f"{DIALOG} #f-from-account", "Choose…")
    choose(page, f"{DIALOG} #f-kind", "securities")
    choose(page, f"{DIALOG} #f-organisation", label="St. Mark's Parish")
    choose(page, f"{DIALOG} #f-from-account", label="Brokerage")
    expect_choice(page, f"{DIALOG} #f-lot", "VTI")
    lot = next(x for x in choices(page, f"{DIALOG} #f-lot") if "VTI" in x)
    assert "basis $2,400" in lot
    choose(page, f"{DIALOG} #f-lot", label=lot)
    page.fill(f"{DIALOG} #f-quantity", "2")
    page.locator(f"{DIALOG} #f-quantity").blur()
    page.fill(f"{DIALOG} #f-amount", "560")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Donation recorded")', problems)
    # Its row by the shares given: another of the household's donations may name VTI.
    given = re.compile(r"(?<!\d)2 VTI")
    drawn_row(page, DONATIONS, given).locator(".row-tool").click()
    wait(page, f"{DIALOG} footer button.primary", problems)
    shares = page.locator(f'{DIALOG} .list-item:has-text("Shares")').inner_text()
    assert re.sub(r"\s+", " ", shares).startswith("Shares 2 VTI · basis $")
    page.set_input_files(
        "#f-ack-files",
        files=[{"name": "ack.png", "mimeType": "image/png", "buffer": png((10, 140, 60))}],
    )
    wait(page, f'{DIALOG} label:has-text("1 acknowledgement to keep on Save")', problems)
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    [d] = [x for x in donations(h) if x.get("symbol") == "VTI"]
    assert d["acknowledged"] is True
    assert problems == []
    page.close()


def test_a_funds_grant_is_recorded_paid_and_counted_when_it_grants(browser, household):
    h = household
    made(make(h.c, "Acct", name="Giving fund", type="daf"))
    page, problems = signed_in(browser, h, "/ui/giving/fund", "main .card.kpi")
    fund = page.locator("main .card.kpi", has_text="Giving fund")
    assert fund.locator(".delta").inner_text() == "the fund · not in net worth"
    # How the plan counts the fund is the guide's, not a line on the card (R3.12).
    assert not page.locator('main .card:has(h3:text-is("Grants")) p.small').count()
    page.goto(h.base + "/ui/giving/donations")
    wait(page, "main [role=grid]", problems)
    page.locator("main").get_by_role("button", name="Add Donation").click()
    wait(page, f"{DIALOG} #f-kind", problems)
    # An account picked for cash goes with it when the type becomes a grant, which has none
    # (S7.9.3, R3.11): the save would refuse it.
    expect_choice(page, f"{DIALOG} #f-from-account", "Brokerage")
    choose(page, f"{DIALOG} #f-from-account", label="Brokerage")
    choose(page, f"{DIALOG} #f-kind", "daf-grant")
    expect(page.locator(f"{DIALOG} #f-from-account")).to_have_count(0)
    choose(page, f"{DIALOG} #f-organisation", label="St. Mark's Parish")
    choose(page, f"{DIALOG} #f-fund", label="Giving fund")
    page.fill(f"{DIALOG} #f-amount", "250")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Donation recorded")', problems)
    # A grant recorded is a grant made; its row's pill says it isn't deducted again.
    row = drawn_row(page, DONATIONS, "Grant")
    expect(row.locator(".pill:text-is('grant')")).to_be_visible()
    row.locator(".row-tool").click()
    wait(page, f"{DIALOG} footer button.primary", problems)
    paid = page.locator(DIALOG).get_by_role("switch", name="Paid by the fund")
    expect(paid).to_have_attribute("aria-checked", "true")
    assert "Deductible\nno" in page.locator(DIALOG).inner_text().replace("\t", "\n")
    page.click(".dialog-x")
    wait(page, DIALOG, problems, state="detached")
    page.goto(h.base + "/ui/giving/fund")
    grants = 'main .card:has(h3:text-is("Grants"))'
    wait(page, f"{grants} .list-item", problems)
    assert page.locator(f"{grants} .list-item .pill").inner_text() == "paid"
    assert problems == []
    page.close()


def test_an_organisation_without_causes_shows_none_and_a_failed_list_says_so(browser, household):
    h = household
    made(make(h.c, "Orgzn", name="Food Bank", causes=[]))
    page, problems = signed_in(browser, h, "/ui/giving/organisations", ORGANISATIONS)
    assert grid_cell(drawn_row(page, ORGANISATIONS, "Food Bank"), 3).inner_text() == "—"
    page.route("**/ui/api/giving/organisations*", lambda r: r.fulfill(status=500, json={}))
    page.reload()
    wait(page, "main .notice.bad", problems)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


def test_one_who_reads_the_plan_sees_a_donations_details_and_attaches_nothing(browser, household):
    """S12.18.6.5: opened from its row by one who reads it, a donation shows what the row
    doesn't (what was given), and its Attach is off saying why."""
    h = household
    gail = join(h, "gail", "Gail Giving")
    plan = h.c.get("/ui/api/giving", params={"year": YEAR}).json()["plan"]
    made(share(h.c, "giving-plan", plan["id"], users={gail["id"]: "read"}))
    church = h.extra["church"]["id"]
    made(make(h.c, "Dnatn", date=f"{YEAR}-02-03", kind="goods", organisationId=church,
              amount="120", description="Winter coats"))  # fmt: skip
    page, problems = signed_in_as(browser, h, "gail", "/ui/giving/donations", "main .chips")
    page.get_by_role("button", name="Admin’s", exact=True).click()
    # Its row by its kind and value: the household's tests give other goods.
    coats = re.compile(r"(?=.*Goods)(?=.*\$120\.00)")
    drawn_row(page, DONATIONS, coats).locator(".row-tool").click()
    wait(page, f'{DIALOG}:has-text("Winter coats")', problems)
    text = page.locator(DIALOG).inner_text()
    assert "Date" not in text and "Deductible" not in text
    attach = page.locator(DIALOG).get_by_role("button", name="Attach Acknowledgement")
    assert attach.get_attribute("data-tip") == "Shared with you to read"
    page.click(".dialog-x")
    wait(page, DIALOG, problems, state="detached")
    assert problems == []
    page.close()
    made(share(h.c, "giving-plan", plan["id"], users={gail["id"]: "none"}))
    [d] = [x for x in donations(h) if x.get("description") == "Winter coats"]
    made(remove(h.c, "Dnatn", d))


def test_a_fund_funded_from_an_investing_account_takes_shares_from_a_lot(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/giving/donations", "main [role=grid]")
    page.locator("main").get_by_role("button", name="Add Donation").click()
    wait(page, f"{DIALOG} #f-kind", problems)
    choose(page, f"{DIALOG} #f-kind", "daf-contribution")
    expect(page.locator(f"{DIALOG} #f-organisation")).to_have_count(0)
    choose(page, f"{DIALOG} #f-from-account", label="Brokerage")
    expect_choice(page, f"{DIALOG} #f-lot", "VTI")
    assert page.locator(f"{DIALOG} label[for=f-amount]").inner_text() == "Market value"
    page.click(".dialog-x")
    page.click('.dialog-ask-buttons button:has-text("Discard")')
    wait(page, DIALOG, problems, state="detached")
    assert problems == []
    page.close()
