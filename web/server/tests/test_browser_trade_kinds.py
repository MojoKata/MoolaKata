"""The trade dialog's kinds driven in headless Chromium (requirements S3.2, S2.3, S12.2.5): Add
Trade records a stock, ETF or fund, an option, or coins, the kind chosen by the dialog's chips
and never by the Positions screen's Show filter, each kind with a draft of its own; a sale picks
its lots, a bitcoin sale in sats for one who counts in them; a position's Close… starts the trade
that closes it, of its kind."""

import re
from decimal import Decimal

import pytest
from browser import (
    changed_cell,
    choices,
    choose,
    grid_cell,
    grid_named,
    grid_rows,
    made,
    months_back,
    signed_in,
    wait,
)
from edits import change, make, saved
from playwright.sync_api import expect
from test_browser_positions import OPEN, brokerage, open_rows, row, toast, trade

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("trade_kinds")]

OLDER, NEWER = f"{months_back(6)}-03", f"{months_back(4)}-03"


def exchange(h, name: str) -> str:
    return made(make(h.c, "Acct", name=name, type="crypto-exchange"))["id"]


def adding(page, problems) -> None:
    """Positions' Add Trade, open on its Option chip."""
    page.click('button:has-text("Add Trade")')
    wait(page, "#f-underlying", problems)


def kind(page, words: str, problems) -> None:
    """A kind chosen by its chip; its fields drawn."""
    page.locator(".dialog").get_by_role("button", name=words, exact=True).click()
    wait(page, "#f-symbol" if words != "Option" else "#f-underlying", problems)


def pressed(page) -> list[str]:
    """The kind chips pressed."""
    return page.locator('.dialog [aria-label="Kind"] [aria-pressed=true]').all_inner_texts()


def lot_row(page, bought: str):
    """A sale's lot on the dialog's Lots grid, by the day it was bought."""
    return grid_rows(grid_named(page.locator(".dialog"), "Lots")).filter(has_text=bought)


def take_from(page, bought: str, quantity: str) -> None:
    """Take typed into a lot's cell, changed in place (S12.20.13)."""
    changed_cell(grid_named(page.locator(".dialog"), "Lots"), lot_row(page, bought), "Take",
                 quantity)  # fmt: skip


def cash_line(page, words: str) -> None:
    """The cash a trade comes to, once its quantity and price are given: its words and the
    amount, an element of its own, read whole."""
    line = page.locator(".dialog p.small.dim").filter(has_text=re.compile("^(Paid|Received):"))
    expect(line).to_have_text(words)


def txns(h, acct: str) -> list[dict]:
    return h.c.get("/ui/api/transactions", params={"account": acct}).json()["items"]


def test_the_kind_is_chosen_by_its_chips_each_with_its_own_draft(browser, household):
    # S12.2.5: Show filtering crypto doesn't choose the kind; each kind offers the accounts that
    # hold it, and what was typed under one kind is still there when it is chosen again.
    h = household
    brokerage(h, "Kinds desk")
    exchange(h, "Kinds coins")
    page, problems = signed_in(browser, h, "/ui/positions/open", 'button:has-text("Add Trade")')
    page.get_by_role("group", name="Show").get_by_role("button", name="Crypto").click()
    adding(page, problems)
    assert pressed(page) == ["Option"]
    page.fill("#f-underlying", "ZKD")
    kind(page, "Stock / ETF", problems)
    assert pressed(page) == ["Stock / ETF"]
    offered = choices(page, "#f-account")
    assert "Kinds desk" in offered and "Kinds coins" not in offered, offered
    page.fill("#f-symbol", "ZKS")
    kind(page, "Crypto", problems)
    offered = choices(page, "#f-account")
    assert "Kinds coins" in offered and "Kinds desk" not in offered, offered
    assert page.input_value("#f-symbol") == "", "a draft of its own"
    kind(page, "Stock / ETF", problems)
    assert page.input_value("#f-symbol") == "ZKS"
    kind(page, "Option", problems)
    assert page.input_value("#f-underlying") == "ZKD"
    assert problems == []
    page.close()


def test_a_stock_buy_is_recorded_with_the_cash_it_comes_to(browser, household):
    # S2.6: a buy's quantity, price and fees, its amount the cash paid, fees included.
    h = household
    acct = brokerage(h, "Buy desk")
    page, problems = signed_in(browser, h, "/ui/positions/open", 'button:has-text("Add Trade")')
    adding(page, problems)
    kind(page, "Stock / ETF", problems)
    choose(page, "#f-account", label="Buy desk")
    page.fill("#f-symbol", "ZBY")
    page.fill("#f-quantity", "10")
    page.fill("#f-price", "25.50")
    # An amount is typed from the cents, as a register takes it (S12.18.8): 1.00 is $1.
    page.fill("#f-fees", "1.00")
    cash_line(page, "Paid: $256.00.")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    toast(page, "Trade recorded", problems)
    (t,) = txns(h, acct)
    assert (t["kind"], t["symbol"], t["amount"]) == ("buy", "ZBY", -256.0)
    assert Decimal(str(t["quantity"])) == 10
    [held] = open_rows(h, acct)
    assert held["symbol"] == "ZBY"
    assert problems == []
    page.close()


def test_a_stock_sale_picks_its_lots_in_the_trade_dialog(browser, household):
    # S2.3: a sale lists the lots held on its day; a quantity taken from one is a pick, saved
    # with the sale; the rest goes by the account's method, named under the lots: newest first.
    h = household
    acct = made(make(h.c, "Acct", name="Sale desk", type="brokerage", lotMethod="lifo"))["id"]
    trade(h, acct, OLDER, "buy", "ZSL", 10, 100)
    trade(h, acct, NEWER, "buy", "ZSL", 10, 300)
    page, problems = signed_in(browser, h, "/ui/positions/open", 'button:has-text("Add Trade")')
    adding(page, problems)
    kind(page, "Stock / ETF", problems)
    choose(page, "#f-account", label="Sale desk")
    choose(page, "#f-side", "sell")
    page.fill("#f-symbol", "ZSL")
    page.fill("#f-quantity", "12")
    page.fill("#f-price", "250")
    expect(lot_row(page, NEWER)).to_have_count(1)
    take_from(page, NEWER, "8")
    line = "8 of 12 picked. What is not picked goes by the account's method: LIFO."
    expect(page.locator(".dialog").get_by_text(line, exact=True)).to_be_visible()
    cash_line(page, "Received: $3,000.00.")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    (sale,) = [x for x in txns(h, acct) if x["kind"] == "sell"]
    assert sale["amount"] == 3000.0
    lots = h.c.get(f"/ui/api/accounts/{acct}/lots", params={"date": NEWER}).json()["items"]
    (lot,) = [x for x in lots if x["acquiredOn"] == NEWER]
    assert [(p["lotId"], p["quantity"]) for p in sale["picks"]] == [(lot["lotId"], 8)]
    # The other 4, newest first: the newer lot's last 2, then 2 of the older.
    later = f"{int(months_back(0)[:4]) + 1}-01-01"
    after = h.c.get(f"/ui/api/accounts/{acct}/lots", params={"date": later})
    left = {x["acquiredOn"]: Decimal(str(x["quantity"])) for x in after.json()["items"]}
    assert left == {OLDER: 8}
    assert problems == []
    page.close()


def test_a_saved_picks_take_emptied_goes_and_typed_again_comes_back(browser, household):
    # S2.3: a sale opened with its pick: the Take emptied takes the pick away (none picked),
    # typed again brings it back with its new quantity, and Save keeps that one pick.
    h = household
    acct = brokerage(h, "Repick desk")
    trade(h, acct, OLDER, "buy", "ZRP", 10, 100)
    trade(h, acct, NEWER, "buy", "ZRP", 10, 300)
    day = f"{months_back(1)}-03"
    lots = h.c.get(f"/ui/api/accounts/{acct}/lots", params={"date": day}).json()["items"]
    (lot,) = [x for x in lots if x["acquiredOn"] == NEWER]
    sale = made(make(h.c, "Txn", accountId=acct, date=day, kind="sell", symbol="ZRP",
                      quantity="12", price="250", amount="3000.00",
                      picks=[{"lotId": lot["lotId"], "quantity": "8"}]))  # fmt: skip
    tool = ':is(tr, [role=row]):has-text("sell ZRP") .row-tool'
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct}/transactions", tool)
    page.click(tool)
    expect(lot_row(page, NEWER)).to_have_count(1)
    status = page.locator(".dialog fieldset [role=status]")
    expect(status).to_have_text(
        "8 of 12 picked. What is not picked goes by the account's method: FIFO."
    )
    take_from(page, NEWER, "")
    expect(status).to_have_text("None picked: the account's lot method chooses.")
    take_from(page, NEWER, "6")
    expect(status).to_have_text(
        "6 of 12 picked. What is not picked goes by the account's method: FIFO."
    )
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    picks = h.c.get(f"/ui/api/transactions/{sale['id']}").json()["picks"]
    assert [(p["lotId"], Decimal(str(p["quantity"]))) for p in picks] == [(lot["lotId"], 6)]
    assert problems == []
    page.close()


def test_a_funds_shares_sold_at_average_cost_have_no_lots_to_pick(browser, household):
    # S2.3: under average cost a fund's shares are one pool: the sale shows no lots to pick.
    h = household
    acct = made(make(h.c, "Acct", name="Pool desk", type="brokerage", lotMethod="average"))["id"]
    trade(h, acct, OLDER, "buy", "ZPOLX", 10, 100)
    page, problems = signed_in(browser, h, "/ui/positions/open", 'button:has-text("Add Trade")')
    adding(page, problems)
    kind(page, "Stock / ETF", problems)
    choose(page, "#f-account", label="Pool desk")
    choose(page, "#f-side", "sell")
    page.fill("#f-symbol", "ZPOLX")
    page.fill("#f-quantity", "4")
    dialog = page.locator(".dialog")
    expect(dialog.get_by_text("Average cost: no lots to pick", exact=True)).to_be_visible()
    expect(grid_named(dialog, "Lots")).to_have_count(0)
    assert problems == []
    page.close()


@pytest.mark.parametrize(
    ("type_", "chip"), [("brokerage", "Stock / ETF"), ("crypto-exchange", "Crypto")]
)
def test_an_accounts_own_add_trade_opens_on_the_kind_it_holds(browser, household, type_, chip):
    # S12.2.5: from an account's Holdings the dialog opens on the kind the account holds.
    h = household
    acct = made(make(h.c, "Acct", name=f"Own {type_}", type=type_))["id"]
    page, problems = signed_in(
        browser, h, f"/ui/accounts/{acct}/holdings", 'button:has-text("Add Trade")'
    )
    page.click('button:has-text("Add Trade")')
    wait(page, "#f-symbol", problems)
    assert pressed(page) == [chip]
    assert problems == []
    page.close()


def test_a_bitcoin_sale_is_typed_in_sats_for_one_who_counts_in_sats(browser, household):
    # S1.6.4: the quantity, the lots held and the picks in sats, whole; the record holds BTC.
    h = household
    me = h.c.get("/ui/api/profile").json()
    saved(change(h.c, "User", me, bitcoinUnit="sats"))
    try:
        acct = exchange(h, "Sats desk")
        for day in (OLDER, NEWER):
            trade(h, acct, day, "buy", "BTC", "0.5", 60000)
        page, problems = signed_in(browser, h, "/ui/positions/open", 'button:has-text("Add Trade")')
        adding(page, problems)
        kind(page, "Crypto", problems)
        choose(page, "#f-account", label="Sats desk")
        choose(page, "#f-side", "sell")
        page.fill("#f-symbol", "BTC")
        wait(page, '.dialog .field:has(#f-quantity) :text-is("sats")', problems)
        page.fill("#f-quantity", "60000000")
        page.fill("#f-price", "70000")
        expect(lot_row(page, NEWER)).to_have_count(1)
        assert grid_cell(lot_row(page, NEWER), 1).inner_text() == "50,000,000 sats"
        take_from(page, NEWER, "40000000")
        wait(page, '.dialog :text("40,000,000 sats of 60,000,000 sats picked")', problems)
        cash_line(page, "Received: $42,000.00.")
        page.click(".dialog footer button.primary")
        wait(page, ".dialog", problems, state="detached")
        (sale,) = [x for x in txns(h, acct) if x["kind"] == "sell"]
        assert Decimal(str(sale["quantity"])) == Decimal("0.6")
        assert [Decimal(str(p["quantity"])) for p in sale["picks"]] == [Decimal("0.4")]
        assert problems == []
        page.close()
    finally:
        saved(change(h.c, "User", h.c.get("/ui/api/profile").json(), bitcoinUnit="btc"))


@pytest.mark.parametrize(
    ("chip", "sym", "qty", "shown"),
    [("Stock / ETF", "ZCS", "15", "15"), ("Crypto", "ZCC", "2.5", "2.5")],
)
def test_a_positions_close_sells_all_it_holds_in_its_kind(browser, household, chip, sym, qty,
                                                          shown):  # fmt: skip
    # S12.2.5: a stock's or a coin's Close… opens the dialog named for it, on its kind and
    # account, selling all held; recorded, the position is closed.
    h = household
    acct = exchange(h, f"Closing {sym}") if chip == "Crypto" else brokerage(h, f"Closing {sym}")
    trade(h, acct, OLDER, "buy", sym, qty, 40)
    page, problems = signed_in(browser, h, "/ui/positions/open", OPEN)
    row(page, sym).locator(".grid-toggle").click()
    page.get_by_role("button", name="Close…").click()
    wait(page, "#f-symbol", problems)
    title = page.locator(".dialog h2, .dialog h3").first.inner_text()
    assert title == f"Close {sym}", title
    assert pressed(page) == [chip]
    assert page.input_value("#f-symbol") == sym
    assert page.input_value("#f-quantity") == shown
    assert re.search(r"\bSell\b", page.locator(".dialog .field:has(#f-side)").inner_text())
    page.fill("#f-price", "45")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    toast(page, "Trade recorded", problems)
    assert open_rows(h, acct) == []
    (sale,) = [x for x in txns(h, acct) if x["kind"] == "sell"]
    assert sale["accountId"] == acct
    assert problems == []
    page.close()
