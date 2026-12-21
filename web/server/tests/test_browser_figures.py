"""The screens built on an account's parts: a portfolio's Holdings shows a loan and an item on
rows of their own and totals the portfolio's value; a projection names what it leaves out; a
loan's screen offers to pair a bank debit with a payment already recorded, and its payment
dialog finds the bank's half already there. The records made are taken away again, so the
shared household's other figures stay as they were.
"""

import datetime as dt
import json
import re
from decimal import Decimal

import pytest
from browser import choose, made, pass_on, signed_in, wait
from edits import change, loan_payment, make, remove, saved, terms

pytestmark = pytest.mark.browser


def _money(text: str) -> Decimal:
    t = text.replace("−", "-").replace(",", "").replace("$", "").strip()
    m = re.search(r"-?\d+(\.\d+)?", t)
    assert m, text
    return Decimal(m.group(0))


def _drop(c, kind: str, path: str) -> None:
    made(remove(c, kind, c.get("/ui/api" + path).json(), confirm=True))


def test_holdings_and_a_projection_show_loans_and_items(browser, household):
    h = household
    bank = made(make(h.c, "Acct", name="Figures checking", type="checking", mask="7101"))
    made(make(h.c, "Txn", accountId=bank["id"], date="2026-01-05", amount="5000.00",
              kind="deposit"))  # fmt: skip
    loan = made(make(h.c, "Acct", name="Figures mortgage", type="mortgage", mask="7102"))
    saved(terms(h.c, loan["id"], principal="200000", startDate="2026-01-01", termMonths=360,
                rate="6"))  # fmt: skip
    homes = made(make(h.c, "Acct", name="Figures home", type="real-estate"))
    made(make(h.c, "Item", accountId=homes["id"], name="27 Oak Ln", acquiredOn="2024-01-10",
              costBasis="400000", valuation="valuations"))  # fmt: skip
    ids = [bank["id"], loan["id"], homes["id"]]
    p = made(make(h.c, "Portf", name="Figures", accountIds=ids))
    pr = made(make(h.c, "Prjct", name="Figures grow", goal="savings",
                   builtOn={"kind": "portfolio", "id": p["id"]},
                   inputs={"target": 50000, "date": "2030-01-01", "monthly": 0,
                           "fees": 0.1}))  # fmt: skip
    try:
        # Read exactly: a float parse of $207,036.40 is 207036.3999… (money is a JSON number).
        api = json.loads(
            h.c.get(f"/ui/api/portfolios/{p['id']}/holdings").text, parse_float=Decimal
        )
        grid = '[role=grid][aria-label^="Holdings of"]'
        page, problems = signed_in(
            browser, h, f"/ui/portfolios/{p['id']}/holdings", f"{grid} .grid-item > .grid-row"
        )
        table = page.locator(grid)
        text = table.inner_text()
        assert "Owed on the loan" in text and "Figures mortgage" in text
        assert "27 Oak Ln" in text and "Item" in text
        foot = table.locator('.grid-foot [role=row]:has-text("Total")')
        total = foot.locator(".num", has_text="$").first.inner_text()
        assert _money(total) == Decimal(api["total"])
        page.goto(h.base + f"/ui/projections/{pr['id']}")
        wait(page, 'p:has-text("Left out:")', problems)
        left = page.locator('p:has-text("Left out:")').inner_text()
        assert "Figures mortgage" in left and "27 Oak Ln" in left
        assert problems == []
        page.close()
    finally:
        _drop(h.c, "Prjct", f"/projections/{pr['id']}")
        _drop(h.c, "Portf", f"/portfolios/{p['id']}")
        for a in ids:
            _drop(h.c, "Acct", f"/accounts/{a}")


def test_a_loans_screen_pairs_and_its_dialog_finds_the_bank_half(browser, household):
    h = household
    bank = made(make(h.c, "Acct", name="Pairing checking", type="checking", mask="7201"))
    made(make(h.c, "Txn", accountId=bank["id"], date="2026-01-05", amount="9000.00",
              kind="deposit"))  # fmt: skip
    loan = made(make(h.c, "Acct", name="Pairing mortgage", type="mortgage", mask="7202"))
    saved(terms(h.c, loan["id"], principal="200000", startDate="2026-01-01", termMonths=360,
                rate="6"))  # fmt: skip
    try:
        # A payment recorded on the loan alone, its debit in the bank unpaired from it.
        today = dt.date.today()
        paid, seen = today - dt.timedelta(days=12), today - dt.timedelta(days=11)
        assert loan_payment(h.c, loan["id"], paid.isoformat(), "1199.10").status_code == 200
        debit = made(make(h.c, "Txn", accountId=bank["id"], date=seen.isoformat(),
                          amount="-1199.10", payee="ROCKET MORTGAGE"))  # fmt: skip
        now = h.c.get(f"/ui/api/transactions/{debit['id']}").json()
        if now.get("transferId"):
            made(change(h.c, "Txn", now, transferWithId=None))
        page, problems = signed_in(browser, h, f"/ui/accounts/{loan['id']}", "main .card")
        wait(page, '.card:has(h3:text("Looks like a Payment"))', problems)
        card = page.locator('.card:has(h3:text("Looks like a Payment"))')
        assert "pair with the payment of" in card.inner_text()
        card.locator('button:text("Pair")').click()
        wait(page, '.toast:has-text("Paired")', problems)
        rows = [r for r in h.c.get("/ui/api/transactions", params={"pageSize": 1000}).json()[
            "items"] if r["accountId"] == loan["id"]]  # fmt: skip
        assert len(rows) == 1 and rows[0]["transferId"] == debit["id"]
        # A second debit already in the bank: the dialog finds it and pairs with it.
        later = today - dt.timedelta(days=2)
        second = made(make(h.c, "Txn", accountId=bank["id"], date=later.isoformat(),
                           amount="-1199.10", payee="ROCKET MORTGAGE"))  # fmt: skip
        page.get_by_role("button", name="Record a Payment").click()
        dialog = page.locator(".dialog")
        dialog.locator("#f-paid-on").fill(later.isoformat())
        dialog.locator("#f-amount").fill("1199.10")
        choose(dialog.locator("#f-from-account"), None, bank["id"])
        wait(page, '.dialog .notice:has-text("already holds this payment")', problems)
        assert problems == []
        page.close()
        del second
    finally:
        _drop(h.c, "Acct", f"/accounts/{loan['id']}")
        _drop(h.c, "Acct", f"/accounts/{bank['id']}")


def test_an_uncovered_call_on_its_own_risks_without_limit(browser, household):
    """An option outside a strategy counts as its shape: an uncovered short call makes
    the account's capital at risk unlimited; the trade's return is on its capital required."""
    from edits import option_trade

    h = household
    a = made(make(h.c, "Acct", name="Calls only", type="brokerage", mask="7301"))
    today = dt.date.today()
    opened = (today - dt.timedelta(days=5)).isoformat()
    expiry = (today + dt.timedelta(days=40)).isoformat()
    r = option_trade(h.c, a["id"], opened, "sell-to-open", "CRMX", "call", "120", expiry, 1, "2.10")
    assert r.status_code == 200, r.text
    try:
        page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", "main .card")
        wait(page, '[data-help="capital-at-risk"]', problems)
        line = page.locator('.list-item:has([data-help="capital-at-risk"])').inner_text()
        assert "unlimited" in line
        page.goto(h.base + "/ui/positions/trades")
        wait(page, '[role=columnheader]:has-text("Capital Required")', problems)
        assert problems == []
        page.close()
    finally:
        _drop(h.c, "Acct", f"/accounts/{a['id']}")


def test_with_no_bitcoin_price_no_model_is_drawn_or_followed(browser, household):
    """S6.3.1.5: the household has no bitcoin price; Compare models says so, and a projection
    that chose a model says under its chart that it isn't used."""
    h = household
    crypto = {"kind": "typed", "amount": 50000, "allocation": {"crypto": 100}}
    goal = {"target": 90000, "date": "2030-01-01", "monthly": 0, "fees": 0.1, "bitcoinModel": "ark"}
    pr = made(make(h.c, "Prjct", name="Figures stack", goal="savings", builtOn=crypto, inputs=goal))
    try:
        page, problems = signed_in(browser, h, "/ui/profile", 'button:has-text("Compare models")')
        page.click('button:has-text("Compare models")')
        wait(page, '.dialog .empty:has-text("No bitcoin price yet")', problems)
        page.goto(h.base + f"/ui/projections/{pr['id']}")
        wait(page, "text=Bitcoin: no model, no price yet", problems)
        assert problems == []
        page.close()
    finally:
        _drop(h.c, "Prjct", f"/projections/{pr['id']}")


@pytest.mark.parametrize(("share", "line"), [(0.5, True), (None, False)])
def test_a_bitcoin_model_is_named_only_with_its_share(browser, household, share, line):
    """S6.1: the bitcoin share is of the mix of what it is built on; sent none (a viewer not
    shared every account), the screen names no model under the chart. Named, it is by its
    name, as Compare models shows it, never its key."""
    h = household
    pid = h.extra["retire"]["id"]

    def answer(route):
        got = pass_on(route)
        body = got.json()
        body["result"].update(bitcoinModel="powerLaw", bitcoinShare=share)
        route.fulfill(response=got, json=body)

    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(f"**/ui/api/projections/{pid}", answer)
    page.goto(h.base + f"/ui/projections/{pid}")
    wait(page, "text=Seed:", problems)
    assert page.locator("text=Bitcoin: the Power law model").count() == (1 if line else 0)
    assert problems == []
    page.close()


@pytest.mark.parametrize("whole", [True, False])
def test_one_not_shared_its_mix_sees_the_fan_and_no_model(browser, household, whole):
    """S6.3.1.4, S6.1: the bear, base and bull cases and the bitcoin model follow the bitcoin
    in its mix: one not shared it (sent no mix) sees the fan and no bitcoin model line, the
    no-price one included; one shared it, the cases."""
    h = household
    pid = h.extra["retire"]["id"]

    def answer(route):
        got = pass_on(route)
        body = got.json()
        r = body["result"]
        cases = {
            k: r["percentiles"][n] for k, n in (("bear", "10"), ("base", "50"), ("bull", "90"))
        }
        r.update(bitcoinModel="ark", bitcoinShare=None, noBitcoinPrice=True, scenarios=cases)
        if not whole:
            r["weights"] = None
        route.fulfill(response=got, json=body)

    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(f"**/ui/api/projections/{pid}", answer)
    page.goto(h.base + f"/ui/projections/{pid}")
    wait(page, "text=Seed:", problems)
    card = page.locator('.card:has(h3:has-text("Projected Value"))')
    head = card.locator("h3").inner_text()
    assert ("Bear, Base and Bull" in head) == whole and ("Monte Carlo" in head) != whole
    assert page.locator("text=Bitcoin: no model, no price yet").count() == (1 if whole else 0)
    assert problems == []
    page.close()


def test_compare_models_shows_a_dash_after_a_targets_year(browser, household):
    """S6.3.1.6: a target's figures after its year are none, shown as —."""
    h = household
    ark = {"model": "ark", "path": [[2026, 100000], [2030, 1200000]],
           "at": {"2030": 1200000, "2035": None, "2045": None}, "record": "ARK"}  # fmt: skip
    power = {**ark, "model": "powerLaw", "path": [[2026, 100000], [2045, 900000]],
             "at": {"2030": 200000, "2035": 400000, "2045": 900000}}  # fmt: skip
    body = {"price": 100000, "rows": [power, ark], "history": [], "figuresYear": 2026}
    page, problems = signed_in(browser, h, "/ui/profile", 'button:has-text("Compare models")')
    page.route("**/ui/api/bitcoin-models", lambda route: route.fulfill(json=body))
    page.click('button:has-text("Compare models")')
    # On the grid: a model's name, its three years, then its source.
    ark = '.dialog [role=row]:has-text("ARK base")'
    wait(page, ark, problems)
    cells = page.locator(f"{ark} [role=gridcell]").all_inner_texts()[1:4]
    assert cells == ["$1.2M", "—", "—"]
    law = page.locator('.dialog [role=row]:has-text("Power law") [role=gridcell]')
    assert law.all_inner_texts()[1:4] == ["$200K", "$400K", "$900K"]
    assert problems == []
    page.close()


@pytest.mark.parametrize(
    ("kind", "why"),
    [("typed", "Built on a typed amount"), ("accounts", "None of the accounts it is built on")],
)
def test_an_untracked_projection_says_why(browser, household, kind, why):
    """S6.7.3: an active projection with no balance to track, built on a typed amount or on
    accounts none of which is left, is untracked, its pill saying which."""
    h = household
    pid = h.extra["retire"]["id"]

    def answer(route):
        got = pass_on(route)
        body = got.json()
        body.update(active=True, status="untracked", builtOn={"kind": kind, "ids": []})
        body["tracking"] = {"status": "untracked", "points": [], "since": "2026-01-01"}
        route.fulfill(response=got, json=body)

    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(f"**/ui/api/projections/{pid}", answer)
    page.goto(h.base + f"/ui/projections/{pid}")
    wait(page, "text=Seed:", problems)
    pill = page.locator('.pill[data-tip]:text-is("untracked")')
    assert pill.get_attribute("data-tip").startswith(why)
    assert problems == []
    page.close()
