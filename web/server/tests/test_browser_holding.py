"""A holding's Day, its dialog and a portfolio's lots in the browser (requirements S5.2.3): Day
with the day it covers in its tooltip; 👁 opens the holding, its figures, its chart with the
trades marked (listed in its table view) and its lots; a portfolio's holding opens to its lots,
each naming its account."""

import datetime as dt

import pytest
from browser import GRID_ROWS, made, signed_in, wait
from edits import make
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("holding")]

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def test_day_the_holdings_dialog_and_a_portfolios_lots(browser, household):
    h = household
    one = made(make(h.c, "Acct", name="Cov day one", type="brokerage"))
    two = made(make(h.c, "Acct", name="Cov day two", type="brokerage"))
    made(make(h.c, "Txn", accountId=one["id"], date="2026-09-01", kind="buy", symbol="ZDAY",
              quantity="2", price="100.00", amount="-200.00"))  # fmt: skip
    made(make(h.c, "Txn", accountId=two["id"], date="2026-09-02", kind="buy", symbol="ZDAY",
              quantity="1", price="105.00", amount="-105.00"))  # fmt: skip
    [held] = h.c.get(f"/ui/api/accounts/{one['id']}/holdings").json()["holdings"]
    # Two typed prices a day apart: Day is the change between them, on the later one's day.
    today = dt.date.today()
    before, last = today - dt.timedelta(days=2), today - dt.timedelta(days=1)
    for day, close in ((before, "100.00"), (last, "110.00")):
        made(make(h.c, "TyPrc", instrumentId=held["instrumentId"], date=day.isoformat(),
                  close=close))  # fmt: skip
    # A trade with no price of its own: its mark sits on that day's price, its price a dash.
    made(make(h.c, "Txn", accountId=one["id"], date=before.isoformat(), kind="buy",
              symbol="ZDAY", quantity="1", amount="-100.00"))  # fmt: skip
    path = f"/ui/accounts/{one['id']}/holdings"
    rows = f"main {GRID_ROWS}"
    page, problems = signed_in(browser, h, path, f'{rows}:has-text("ZDAY")')
    row = page.locator(rows, has_text="ZDAY").first
    day = row.locator("[data-tip^='Change on']")
    expect(day).to_have_text("+10.00%")
    said = f"Change on {WEEKDAYS[last.weekday()]}, {MONTHS[last.month - 1]} {last.day}"
    assert day.get_attribute("data-tip") == said
    # Its 👁: the holding, its figures, its chart and its lots.
    row.get_by_role("button", name="View ZDAY").click()
    dialog = page.get_by_role("dialog", name="ZDAY · Holding", exact=True)
    dialog.wait_for()
    expect(dialog.locator(".holding-figures")).to_contain_text("+10.00%")
    expect(dialog.locator(".holding-figures")).to_contain_text("A typed price")
    dialog.locator(".chart-box").wait_for()
    dialog.get_by_role("button", name="Show as table").click()
    table = dialog.locator(".chart-table")
    expect(table.locator("tbody tr")).to_have_count(2)
    expect(table.locator("tbody tr").nth(0)).to_contain_text("Buy")
    expect(table.locator("tbody tr").nth(0)).to_contain_text("$100.00")
    expect(table.locator("tbody tr").nth(0)).to_contain_text("Cov day one")
    expect(table.locator("tbody tr").nth(1)).to_contain_text("—")
    lots = dialog.get_by_role("grid", name="Lots of ZDAY")
    expect(lots.locator(GRID_ROWS)).to_have_count(2)
    expect(lots.locator(GRID_ROWS).first).to_contain_text("$100.00")  # its cost a share
    assert lots.get_by_text("Account", exact=True).count() == 0, "one account: none named"
    dialog.get_by_role("button", name="Close", exact=True).last.click()
    dialog.wait_for(state="detached")
    # A portfolio of both: the holding opens to its lots, each naming its account.
    p = made(make(h.c, "Portf", name="Cov day both", accountIds=[one["id"], two["id"]]))
    page.goto(f"{page.url.split('/ui/')[0]}/ui/portfolios/{p['id']}/holdings")
    row = page.locator(rows, has_text="ZDAY").first
    row.wait_for()
    row.locator(".grid-toggle").click()
    lots = page.get_by_role("grid", name="Lots of ZDAY")
    expect(lots.locator(GRID_ROWS)).to_have_count(3)
    expect(lots.locator(GRID_ROWS).nth(0)).to_contain_text("Cov day one")
    expect(lots.locator(GRID_ROWS).nth(1)).to_contain_text("Cov day two")
    expect(lots.locator(GRID_ROWS).nth(2)).to_contain_text("Cov day one")
    # Its 👁 marks the trades of both accounts.
    row.get_by_role("button", name="View ZDAY").click()
    dialog = page.get_by_role("dialog", name="ZDAY · Holding", exact=True)
    dialog.get_by_role("button", name="Show as table").click()
    expect(dialog.locator(".chart-table tbody tr")).to_have_count(3)
    wait(page, ".dialog .chart-table", problems)
    assert problems == []
    page.close()
