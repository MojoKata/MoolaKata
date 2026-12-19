"""The grids read in full, filtered in the browser by their columns (requirements S12.20.17):
Positions' tabs, their lots and legs, Strategies, and a portfolio's and an account's Holdings.
Each test keeps a filter in force on every column that has one: on one column the filter
narrows the list to the test's own symbol; on the others it is negated and never holds, so
every row passes it, but each column's value is still read for every row. A foot totals the
rows shown."""

import json
import re

import pytest
from browser import made, months_back, signed_in, wait
from edits import create, make, saved
from test_browser_positions import CLOSED, OPENED, brokerage, legs_of, option, trade

pytestmark = pytest.mark.browser

ROWS = ".grid-item > .grid-row:not(.loading)"

# A lots grid's columns (Holdings', a position's), each read for every lot.
LOTS = {"acquired": "date", "quantity": "number", "held": "number", "term": "choice",
        "basis": "amount"}  # fmt: skip

# Per kind, a negated filter that never holds, so every row passes it.
NEVER = {
    "text": {"match": "contains", "a": "no-such-text"},
    "number": {"match": "equals", "a": "987654321"},
    "amount": {"match": "equals", "a": "987654321"},
    "date": {"match": "on", "a": "1901-01-01"},
    "choice": {"vals": ["no-such-value"]},
}


def _filter(kind: str, **given) -> dict:
    blank = {"on": True, "match": "any", "a": "", "b": "", "period": "", "vals": [],
             "neg": False, "either": False, "all": False, "exact": False}  # fmt: skip
    return {**blank, **given}


def keep(page, name: str, others: dict[str, str], narrow: tuple[str, str] | None = None) -> None:
    """Grid `name`'s filters, in the browser before it opens: `narrow` (a text column and the
    symbol it keeps), and each of `others` (column: kind) negated, never holding."""
    filters = {}
    if narrow:
        filters[narrow[0]] = _filter("text", match="contains", a=narrow[1])
    for c, kind in others.items():
        filters[c] = _filter(kind, neg=True, **NEVER[kind])
    page.evaluate(
        "([k, v]) => localStorage.setItem(k, v)",
        [f"mk-grid-{name}", json.dumps({"filters": filters})],
    )


def funnels(page, grid: str) -> int:
    return page.get_by_role("grid", name=grid).locator(".grid-funnel").count()


def test_open_positions_and_their_lots(browser, household):
    h = household
    acct = brokerage(h, "Filters open")
    trade(h, acct, f"{months_back(30)}-03", "buy", "ZFO", 10, 100)
    trade(h, acct, OPENED, "buy", "ZFP", 4, 50)
    page, problems = signed_in(browser, h, "/ui/positions/open", "main .grid-hcell")
    keep(
        page,
        "positions-open",
        {
            "account": "choice",
            "side": "choice",
            "quantity": "number",
            "cost": "amount",
            "value": "amount",
            "unrealized": "amount",
            "term": "choice",
        },
        ("instrument", "ZFO"),
    )
    keep(page, "position-lots", LOTS)
    page.reload()
    wait(page, f'{ROWS}:has-text("ZFO")', problems)
    assert page.locator(f'{ROWS}:has-text("ZFP")').count() == 0
    assert funnels(page, "Open positions") == 8
    page.locator(f'{ROWS}:has-text("ZFO") [role=gridcell] >> nth=1').click()
    page.keyboard.press("Enter")
    lots = page.get_by_role("grid", name="Lots of ZFO")
    lots.wait_for()
    assert lots.locator(".grid-funnel").count() == 5
    assert lots.locator(ROWS).count() == 1
    assert problems == []
    page.close()


def test_closing_trades_and_their_foot_of_the_rows_shown(browser, household):
    h = household
    acct = brokerage(h, "Filters closed")
    trade(h, acct, OPENED, "buy", "ZFC", 10, 100)
    trade(h, acct, CLOSED, "sell", "ZFC", 10, 110)
    trade(h, acct, OPENED, "buy", "ZFD", 10, 100)
    trade(h, acct, CLOSED, "sell", "ZFD", 10, 90)
    page, problems = signed_in(browser, h, "/ui/positions/closed", "main .grid-hcell")
    keep(
        page,
        "positions-closed",
        {
            "account": "choice",
            "opened": "date",
            "closed": "date",
            "how": "choice",
            "proceeds": "amount",
            "cost": "amount",
            "realized": "amount",
            "term": "choice",
        },
        ("instrument", "ZFC"),
    )
    page.reload()
    wait(page, f'{ROWS}:has-text("ZFC")', problems)
    assert page.locator(f'{ROWS}:has-text("ZFD")').count() == 0
    assert funnels(page, "Closing trades") == 9
    # The foot totals the rows shown: ZFC's $100.00, not ZFD's loss with it.
    foot = page.get_by_role("grid", name="Closing trades").locator(
        ".grid-row", has_text="Realized, all shown"
    )
    assert "$100.00" in foot.inner_text()
    assert problems == []
    page.close()


def test_option_trades(browser, household):
    h = household
    acct = brokerage(h, "Filters options")
    option(h, acct, OPENED, "sell-to-open", "ZFQ", "put", "40", premium="2.00")
    option(h, acct, OPENED, "sell-to-open", "ZFR", "put", "40", premium="2.00")
    page, problems = signed_in(browser, h, "/ui/positions/trades", "main .grid-hcell")
    keep(
        page,
        "positions-option-trades",
        {
            "account": "choice",
            "opened": "date",
            "closed": "date",
            "in": "amount",
            "out": "amount",
            "pl": "amount",
            "capital": "amount",
            "return": "number",
        },
        ("contract", "ZFQ"),
    )
    page.reload()
    wait(page, f'{ROWS}:has-text("ZFQ")', problems)
    assert page.locator(f'{ROWS}:has-text("ZFR")').count() == 0
    assert funnels(page, "Option trades") == 9
    assert problems == []
    page.close()


def test_strategies_and_their_legs(browser, household):
    h = household
    acct = brokerage(h, "Filters strategies")
    option(h, acct, OPENED, "sell-to-open", "ZFS", "put", "40", premium="2.00")
    option(h, acct, OPENED, "buy-to-open", "ZFS", "put", "35", premium="0.50")
    saved(create(h.c, "Strat", accountId=acct, legs=legs_of(h, acct)))
    page, problems = signed_in(browser, h, "/ui/positions/strategies", "main .grid-hcell")
    keep(
        page,
        "strategies",
        {
            "credit": "amount",
            "pl": "amount",
            "maxProfit": "amount",
            "maxLoss": "amount",
            "now": "amount",
            "atOpen": "amount",
        },
        ("strategy", "ZFS"),
    )
    keep(page, "strategy-legs", {"side": "choice", "quantity": "number"}, ("leg", "ZFS"))
    page.reload()
    wait(page, f'{ROWS}:has-text("ZFS")', problems)
    assert funnels(page, "Strategies") == 7
    page.locator(f'{ROWS}:has-text("ZFS") [role=gridcell] >> nth=0').click()
    page.keyboard.press("Enter")
    legs = page.get_by_role("grid", name=re.compile("^Legs of"))
    legs.wait_for()
    assert legs.locator(".grid-funnel").count() == 3
    assert legs.locator(ROWS).count() == 2
    assert problems == []
    page.close()


def test_a_portfolios_holdings_and_their_lots(browser, household):
    h = household
    acct = brokerage(h, "Filters holdings")
    trade(h, acct, OPENED, "buy", "ZFH", 10, 100)
    trade(h, acct, OPENED, "buy", "ZFI", 10, 100)
    p = made(make(h.c, "Portf", name="Filters", accountIds=[acct]))
    page, problems = signed_in(browser, h, f"/ui/portfolios/{p['id']}/holdings", "main .grid-hcell")
    keep(
        page,
        "portfolio-holdings",
        {
            "name": "text",
            "quantity": "number",
            "price": "amount",
            "value": "amount",
            "cost": "amount",
            "gain": "amount",
            "weight": "number",
        },
        ("symbol", "ZFH"),
    )
    page.reload()
    wait(page, f'{ROWS}:has-text("ZFH")', problems)
    assert page.locator(f'{ROWS}:has-text("ZFI")').count() == 0
    assert funnels(page, "Holdings of Filters") == 8
    assert problems == []
    page.close()


def test_an_accounts_holdings_open_to_their_lots(browser, household):
    h = household
    acct = brokerage(h, "Filters held")
    trade(h, acct, OPENED, "buy", "ZFJ", 10, 100)
    trade(h, acct, CLOSED, "buy", "ZFJ", 5, 110)
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct}/holdings", "main .grid-hcell")
    keep(page, "account-holdings", {"quantity": "number"}, ("symbol", "ZFJ"))
    keep(page, "holding-lots", LOTS)
    page.reload()
    wait(page, f'{ROWS}:has-text("ZFJ")', problems)
    page.locator(f'{ROWS}:has-text("ZFJ") [role=gridcell] >> nth=0').click()
    page.keyboard.press("Enter")
    lots = page.get_by_role("grid", name="Lots of ZFJ")
    lots.wait_for()
    assert lots.locator(".grid-funnel").count() == 5
    assert lots.locator(ROWS).count() == 2
    assert problems == []
    page.close()
