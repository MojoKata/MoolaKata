"""A loan's payments, servicer's balance and rate resets driven in headless Chromium
(requirements S1.9, S1.9.3, S1.11.2): a bank row with no payee is offered as a payment; a loan
paid off records its next payment on today; Save before a split is worked out records
nothing, and a split that fails says why; a payment the bank already holds is paired with
it; the principal owed cleared is refused at its field; a second reset typed leaves the first
as it was."""

import datetime as dt
import json

import pytest
from browser import choose, made, months_back, pass_on, press_in_dialog, signed_in, wait
from edits import change, loan_payment, make, remove
from playwright.sync_api import expect
from test_browser_loans import iso, new_loan  # noqa: F401 (a fixture)

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_loan_payments")]

FACTS = '.card.facts:has(h3:has-text("Loan"))'
FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)


def mortgage(new_loan, name: str) -> dict:  # noqa: F811
    """$200,000 over 30 years at 6%, made two months ago: $1,199.10 a month."""
    return new_loan(name, principal="200000", startDate=f"{months_back(2)}-01", termMonths=360,
                    rate="6")  # fmt: skip


def paying(page, problems) -> None:
    page.get_by_role("button", name="Add Payment").click()
    wait(page, ".dialog #f-paid-on", problems)


def test_a_bank_row_with_no_payee_is_offered_as_a_payment(browser, household, new_loan):  # noqa: F811
    h = household
    a = mortgage(new_loan, "Cov payee-less mortgage")
    row = {"transactionId": "Txn_cov", "accountId": h.checking["id"], "accountName": "Checking",
           "date": f"{months_back(0)}-01", "amount": -1199.1, "payee": None,
           "pairWith": None}  # fmt: skip

    def offered(route):
        got = pass_on(route)
        route.fulfill(response=got, body=json.dumps({**got.json(), "items": [row]}))

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/loan/candidates*", offered)
    page.goto(h.base + f"/ui/accounts/{a['id']}")
    card = page.locator('.card:has(h3:text("Looks like a Payment"))')
    wait(page, '.card:has(h3:text("Looks like a Payment")) .list-item', problems)
    assert card.locator(".list-item .grow").inner_text().startswith("Payment\nChecking · ")
    assert card.get_by_role("button", name="Link").count() == 1
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_paid_off_loans_payment_is_dated_today(browser, household, new_loan):  # noqa: F811
    """With no payment due, the dialog starts on today, as the servicer's balance does."""
    h = household
    a = new_loan("Cov paid-off loan", type="loan", principal="1200",
                 startDate=f"{months_back(3)}-01", termMonths=12, rate="5")  # fmt: skip
    assert loan_payment(h.c, a["id"], f"{months_back(2)}-01", "1205").status_code == 200
    assert h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["nextDate"] is None
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", FACTS)
    paying(page, problems)
    paid_on = iso(page.locator("#f-paid-on").input_value())
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    page.locator(FACTS).get_by_role("button", name="Type It").click()
    wait(page, ".dialog #f-as-of", problems)
    assert paid_on == iso(page.locator("#f-as-of").input_value())
    assert problems == []
    page.close()


def test_save_before_a_split_records_nothing_and_a_split_that_fails_says_why(
    browser,
    household,
    new_loan,  # noqa: F811
):
    h = household
    a = mortgage(new_loan, "Cov unsplit mortgage")
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", FACTS)
    paying(page, problems)
    sent = []
    page.on("request", lambda r: r.url.endswith("/ui/api/save") and sent.append(r.url))
    # Nothing to split: Record is off, and Save from the question on leaving sends nothing
    # either, the dialog staying open.
    page.fill("#f-amount", "0")
    record = page.locator(".dialog footer button.primary").first
    expect(record).to_be_disabled()
    page.keyboard.press("Escape")
    ask = page.locator(".dialog-ask")  # its Save, apart from the dialog's own (S12.15.8.1)
    ask.get_by_role("button", name="Save", exact=True).click()
    wait(page, '.dialog:has-text("Save Your Changes?")', problems, state="detached")
    assert page.locator(".dialog").count() == 1
    assert sent == []
    # The schedule's split refused: why, and still nothing to record.
    page.route("**/loan/split*", lambda route: route.fulfill(status=500, body=FAILED))
    page.fill("#f-amount", "1199.10")
    wait(page, '.dialog .notice.bad:has-text("Something broke.")', problems)
    expect(record).to_be_disabled()
    assert sent == []
    assert [p for p in problems if "500 for" not in p] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_payment_the_bank_already_holds_is_paired_with_it(browser, household, new_loan):  # noqa: F811
    """S1.7, S1.9.3: the bank's half recorded first, Record pairs the payment with it, making
    no second debit."""
    h = household
    a = mortgage(new_loan, "Cov paired mortgage")
    bank = made(make(h.c, "Acct", name="Cov paired checking", type="checking", mask="7301"))
    try:
        paid = (dt.date.today() - dt.timedelta(days=2)).isoformat()
        debit = made(make(h.c, "Txn", accountId=bank["id"], date=paid, amount="-1199.10",
                          payee="COV MORTGAGE"))  # fmt: skip
        now = h.c.get(f"/ui/api/transactions/{debit['id']}").json()
        if now.get("transferId"):
            made(change(h.c, "Txn", now, transferWithId=None))
        page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", FACTS)
        paying(page, problems)
        page.fill("#f-paid-on", paid)
        page.fill("#f-amount", "1199.10")
        choose(page, "#f-from-account", bank["id"])
        wait(page, '.dialog .notice:has-text("already holds this payment")', problems)
        wait(page, ".dialog footer button.primary:enabled", problems)
        page.click(".dialog footer button.primary")
        wait(page, ".dialog", problems, state="detached")
        page.locator(".toast", has_text="Payment recorded and split").wait_for()
        rows = h.c.get("/ui/api/transactions", params={"pageSize": 1000}).json()["items"]
        loan_rows = [r for r in rows if r["accountId"] == a["id"]]
        bank_rows = [r for r in rows if r["accountId"] == bank["id"] and r["amount"] < 0]
        assert len(loan_rows) == 1 and [r["id"] for r in bank_rows] == [debit["id"]]
        assert loan_rows[0]["transferId"] == debit["id"]
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Acct", h.c.get(f"/ui/api/accounts/{bank['id']}").json(), confirm=True))


def test_the_principal_owed_cleared_is_refused_at_its_field(browser, household, new_loan):  # noqa: F811
    h = household
    a = mortgage(new_loan, "Cov servicer cleared")
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", FACTS)
    page.locator(FACTS).get_by_role("button", name="Type It").click()
    wait(page, ".dialog #f-owed", problems)
    page.fill("#f-owed", "1000")
    page.fill("#f-owed", "")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog .field:has(#f-owed) .err", problems)
    assert page.locator(".dialog .field:has(#f-owed) .err").inner_text() == msg.text(
        "draft-required"
    )
    assert h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["servicer"] is None
    assert problems == []
    page.close()


def test_a_second_reset_typed_leaves_the_first_as_it_was(browser, household, new_loan):  # noqa: F811
    h = household
    a = mortgage(new_loan, "Cov two resets")
    form = 'form.draft-form:has-text("Loan Terms")'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/settings", form)
    page.get_by_role("button", name="Add Reset").click()
    page.fill("#x-rate-date-0", "2029-01-01")
    page.fill("#x-rate-0", "7.25%")
    page.get_by_role("button", name="Add Reset").click()
    page.fill("#x-rate-date-1", "2030-01-01")
    page.fill("#x-rate-1", "8%")
    page.click(f"{form} button.primary:enabled")
    wait(page, '.toast:has-text("Saved")', problems)
    t = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["terms"]
    assert t["resets"] == [{"date": "2029-01-01", "rate": 7.25}, {"date": "2030-01-01", "rate": 8}]
    assert problems == []
    page.close()
