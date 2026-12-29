"""The Reconcile tab as the account page shows it, in headless Chromium (requirements S1.11):
every account kept from files or statements has one, retirement, plan and exchange accounts
among them, and a plan's statement values and holdings are checked there; cash on hand and a
loan have none. The tab follows the account's own `reconcilable`, as the server sends it."""

import pytest
from browser import Household, made, signed_in, wait
from edits import make
from test_accounts import upload, wait_job
from test_brokerage import EMPOWER
from test_reading import text_pdf
from test_statements import _import

pytestmark = pytest.mark.browser

TABS = "[role=tablist]"


def account(h: Household, name: str, kind: str, **more) -> str:
    return made(make(h.c, "Acct", name=name, type=kind, **more))["id"]


def tabs(browser, h: Household, acct: str) -> list[str]:
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct}", f"{TABS} >> text=Overview")
    got = [t.strip() for t in page.locator(f"{TABS} a").all_inner_texts()]
    assert problems == []
    page.close()
    return got


@pytest.mark.parametrize("kind", ["401k", "ira", "crypto-exchange"])
def test_a_retirement_or_exchange_account_has_a_reconcile_tab(browser, household, kind):
    acct = account(household, f"Reconciled {kind}", kind)
    assert "Reconcile" in tabs(browser, household, acct)


@pytest.mark.parametrize("kind", ["cash", "auto-loan"])
def test_cash_on_hand_and_a_loan_have_none(browser, household, kind):
    acct = account(household, f"Unreconciled {kind}", kind)
    assert "Reconcile" not in tabs(browser, household, acct)


def test_a_plans_statement_values_show_on_its_reconcile_tab(browser, household):
    h = household
    acct = account(h, "Acme 401(k) checked", "401k", institution="Empower")
    review = _import(h.c, acct, text_pdf(EMPOWER.splitlines()))["result"]
    body = {
        "periodStart": review["periodStart"],
        "periodEnd": review["periodEnd"],
        "endingValue": review["summary"]["ending"],
        "positions": [
            {k: p[k] for k in ("label", "quantity", "price", "marketValue")}
            for p in review["positions"]
        ],
        "rows": [],
    }
    r = h.c.post(f"/ui/api/imports/{review['uploadId']}/brokerage", json=body)
    assert r.status_code == 200, r.text
    page, problems = signed_in(
        browser, h, f"/ui/accounts/{acct}/reconcile", "h3:has-text('Statement Values')"
    )
    card = page.locator(".card", has=page.locator("h3:has-text('Statement Values')"))
    assert "93,710.55" in card.inner_text()
    assert problems == []
    page.close()


def test_a_mismatch_names_the_first_parting_row_and_opens_it(browser, household):
    """S1.11.3: with a running-balance column, the mismatch names the first row where the
    balances part, by its date, payee and amount, and **Open** shows it; S1.11.5: a possible
    duplicate is two identical rows on one day, or two rows the file gave the same id."""
    h = household
    # An institution of its own: a CSV's columns, once saved for an owner's institution, are
    # read without asking (S1.3.2), and another test of the shared household saves Parting CU's.
    acct = account(h, "Parting checking", "checking", institution="Parting CU reconciled")
    data = (
        b"Date,Description,Amount,Balance\n"
        b"2026-09-01,Pay,100.00,100.00\n"
        b"2026-09-02,Corner Shop,-10.00,95.00\n"
        b"2026-09-03,Coffee,-4.50,90.50\n"
        b"2026-09-03,Coffee,-4.50,86.00\n"
    )
    result = upload(h.c, acct, "parting.csv", data)["result"]
    # Read as proposed and not kept, so no later import into the household reads them unasked.
    mapping = {"mapping": result["mapping"], "save": False}
    r = h.c.post(f"/ui/api/imports/{result['uploadId']}/mapping", json=mapping)
    assert r.status_code == 202, r.text
    assert wait_job(h.c, r.json())["result"]["added"] == 4
    page, problems = signed_in(
        browser, h, f"/ui/accounts/{acct}/reconcile", "text=running balance parts from"
    )
    card = page.locator(".card", has=page.locator("h3:has-text('Mismatch on')"))
    text = " ".join(card.inner_text().split())
    assert "parts from the ledger's at Sep 2, 2026 · Corner Shop · −$10.00." in text, text
    assert "2 identical rows on one day, or rows the file gave the same id." in text
    parting = card.locator(".list-item", has_text="parts from")
    parting.get_by_role("button", name="Open").click()
    wait(page, ".dialog #f-payee", problems)
    assert page.input_value(".dialog #f-payee") == "Corner Shop"
    assert problems == []
    page.close()
