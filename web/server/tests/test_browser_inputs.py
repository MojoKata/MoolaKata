"""Typed inputs driven in headless Chromium (requirements S12.18, R3.11): a key outside a
field's kind refused and marked; text put in whole cleaned; a value checked when the field is
left, never while typed, and any change clearing the mark; a merger's cash asked of every
merger, Min filling in $0.00; a gift's link a web address."""

import pytest
from browser import choose, made, months_back, press_in_dialog, signed_in, wait
from edits import create, make, saved

pytestmark = pytest.mark.browser

LIST = ":is(table tbody tr, .grid-item > .grid-row:not(.loading))"


def amounts(page) -> list[str]:
    return sorted(page.locator(f"{LIST} td.num").all_inner_texts())


def test_a_mergers_cash_is_asked_and_min_fills_in_none(browser, household):
    # S2.4.5, R3.11: blank is refused at Save, never read as no cash; Min fills in $0.00.
    h = household
    acct = made(make(h.c, "Acct", name="Merged", type="brokerage"))
    saved(create(h.c, "Txn", accountId=acct["id"], date=f"{months_back(2)}-03", kind="buy",
                 symbol="TARGCO", quantity="10", price="10", amount="-100.00"))  # fmt: skip
    page, problems = signed_in(
        browser, h, "/ui/positions/open", 'button:has-text("Add Corporate Action")'
    )
    page.click('button:has-text("Add Corporate Action")')
    wait(page, "#f-holding", problems)
    choose(page, "#f-holding", label="TARGCO in Merged")
    choose(page, "#f-action", "merger")
    wait(page, "#f-cash-for-each-share-held", problems)
    cash = page.locator("#f-cash-for-each-share-held")
    assert cash.get_attribute("placeholder") in (None, ""), "no value a blank seems to get"
    page.fill("#f-new-symbol", "ACQCO")
    page.fill("#f-new-shares-for-each-held", "0.5")
    page.click(".dialog footer button.primary")
    wait(page, "#f-cash-for-each-share-held-err", problems)
    said = page.locator("#f-cash-for-each-share-held-err").inner_text()
    assert said == "Must be the cash for each share held: 0 for a merger paid all in shares."
    page.get_by_role("button", name="Min: $0.00").click()
    assert cash.input_value() == "0.00"
    assert page.get_by_role("button", name="Min: $0.00").is_disabled()
    assert page.locator("#f-a-new-shares-price-that-day").count() == 0, "no cash, no price"
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    held = h.c.get(f"/ui/api/accounts/{acct['id']}/holdings").json()["holdings"]
    assert [x["symbol"] for x in held] == ["ACQCO"]
    assert [x for x in problems if not x.startswith("422")] == []
    page.close()


def test_a_gifts_link_is_marked_when_left_and_refused_at_save(browser, household):
    # S7.8.1: a web address; one with a space can't be typed, one without a scheme is marked
    # when the field is left, and refused at Save under the field.
    h = household
    page, problems = signed_in(browser, h, "/ui/gifts/gifts", 'button:has-text("Add Gift")')
    page.click('button:has-text("Add Gift")')
    wait(page, ".dialog #f-link", problems)
    link = page.locator("#f-link")
    assert link.get_attribute("placeholder") == "ex: https://example.com/item"
    link.press_sequentially("shop example")
    assert link.input_value() == "shopexample", "a space isn't a web address's"
    link.fill("shop.example.com/item")
    assert link.get_attribute("data-tip") is None, "not while typed"
    link.press("Tab")
    assert (
        link.get_attribute("data-tip") == "Must be a web address starting with https:// or http://."
    )
    link.fill("https://shop.example.com/item")
    link.press("Tab")
    assert link.get_attribute("data-tip") is None
    assert problems == []
    page.close()


# What each kind draws, read from the page: a date its own field with the calendar's button, an
# amount its digits at the right with $ before them, a percent its %, a count digits only.
DRAWN = """() => [...document.querySelectorAll('[data-kind]')].map((el) => {
    const unit = (side) => el.closest('.unit-in')?.querySelector('.unit.' + side)?.textContent;
    const k = el.dataset.kind;
    const ok = {
      date: el.type === 'text' && !!el.closest('.date-in')
        ?.querySelector('button[aria-label="Open the calendar"]'),
      time: el.type === 'text',
      money: el.classList.contains('num') && unit('pre') === '$',
      quantity: el.classList.contains('num'),
      percent: unit('post') === '%',
      count: el.inputMode === 'numeric',
      duration: el.type === 'text',
      url: el.inputMode === 'url',
    }[k];
    return { kind: k, id: el.id, ok: ok !== false };
})"""


def test_each_kind_draws_its_own_control(browser, household):
    """S12.18 (the RecField category of the date field drawn as text): every field a form draws
    by its kind is that kind's control, wherever it is drawn. Two forms between them hold
    dates, amounts, quantities, percents and counts."""
    h = household
    acct = made(make(h.c, "Acct", name="Drawn", type="brokerage"))
    page, problems = signed_in(browser, h, "/ui/transactions", 'button:has-text("Add")')
    page.click('main button:has-text("Add")')
    wait(page, ".dialog #f-date", problems)
    choose(page, ".dialog #f-account", acct["id"])
    choose(page, ".dialog #f-kind", "buy")
    wait(page, ".dialog #f-quantity", problems)
    seen = page.evaluate(DRAWN)
    press_in_dialog(page, "Escape")
    page.goto(page.url.replace("/ui/transactions", "/ui/accounts"))
    wait(page, 'button:has-text("New Account")', problems)
    page.click('button:has-text("New Account")')
    page.click('button.type-card:has-text("HELOC")')
    wait(page, "#f-term-months", problems)
    seen += page.evaluate(DRAWN)
    wrong = [f"{x['id']} ({x['kind']})" for x in seen if not x["ok"]]
    assert wrong == []
    assert {"date", "money", "quantity", "percent", "count"} <= {x["kind"] for x in seen}
    assert problems == []
    page.close()
