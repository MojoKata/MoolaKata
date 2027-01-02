"""The Watchlist (requirements S12.2.12, S4.4.1, S4.7) and its quote interval (S16.6), in headless
Chromium as the household's admin: a symbol added, refused at its field when blank, not one, or
on the list already; a coin told from a share; Remove asking first; nothing on it yet; and each
row's price as the server sends it: a quote with its delay, today's by its time, a close, stale,
no price yet, a symbol no source knows; blurred in privacy mode. Every entry a test adds is
taken away after it, so the household is as it was."""

import datetime as dt

import pytest
from browser import SAVED_TOAST, signed_in, wait
from edits import create, remove, save_settings, saved
from playwright.sync_api import expect

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("watchlist")]

# The Watchlist's rows, on the grid (#932).
ROWS = ".grid-item > .grid-row:not(.loading)"
AMT = "[role=gridcell] .amt"

NOW = dt.datetime.now(dt.UTC).replace(microsecond=0)


def clear(h) -> None:
    for x in h.c.get("/ui/api/watchlist").json()["items"]:
        r = remove(h.c, "Watch", x)
        assert r.status_code == 200, r.text


@pytest.fixture
def emptied(household):
    clear(household)
    yield household
    clear(household)


def row(**kw) -> dict:
    out = {
        "id": "Watch_01kaaaaaaaaaaaaaaaaaaaaaaa",
        "version": 1,
        "instrumentId": "Instr_x",
        "symbol": "AAPL",
        "name": "Apple Inc.",
        "instrumentClass": "equity",
        "priceKind": None,
        "price": None,
        "quotedAt": None,
        "delayMinutes": None,
        "closeDate": None,
        "source": None,
        "stale": False,
        "dayChange": None,
        "yearChange": None,
        "spark": [],
        "unknownSymbol": False,
    }
    return out | kw


def test_a_symbol_is_added_refused_at_its_field_and_removed(browser, emptied):
    h = emptied
    page, problems = signed_in(browser, h, "/ui/watchlist", "#f-symbol")
    expect(page.locator(".empty")).to_have_text("Nothing on your Watchlist yet")
    add = page.get_by_role("button", name="Add", exact=True)
    add.click()
    expect(page.locator("#f-symbol-err")).to_have_text(msg.text("symbol-required"))
    page.fill("#f-symbol", "aapl!")
    add.click()
    expect(page.locator("#f-symbol-err")).to_have_text(msg.text("symbol-letters-invalid"))
    page.fill("#f-symbol", "aapl")
    add.click()
    expect(page.locator(f"{ROWS} b")).to_have_text(["AAPL"])
    expect(page.locator("#f-symbol")).to_have_value("")
    expect(page.locator("#f-symbol-err")).to_have_count(0)
    page.fill("#f-symbol", "AAPL")
    add.click()
    expect(page.locator("#f-symbol-err")).to_have_text(
        msg.text("symbol-watched-already", {"symbol": "AAPL"})
    )
    # A coin's ticker: the switch says so, and the same letters as a share are a coin.
    page.fill("#f-symbol", "aapl")
    page.get_by_role("switch", name="Coin").click()
    add.click()
    expect(page.locator(f"{ROWS} b")).to_have_text(["AAPL", "AAPL"])
    expect(page.get_by_role("switch", name="Coin")).to_have_attribute("aria-checked", "false")
    classes = [x["instrumentClass"] for x in h.c.get("/ui/api/watchlist").json()["items"]]
    assert classes == ["equity", "crypto"]
    # Remove asks first: No keeps it, Yes takes it off.
    page.get_by_role("button", name="Remove AAPL").first.click()
    expect(page.locator(".confirm, [role=alertdialog], .dialog").last).to_contain_text(
        "Remove AAPL from Your Watchlist?"
    )
    page.get_by_role("button", name="No", exact=True).click()
    expect(page.locator(ROWS)).to_have_count(2)
    page.get_by_role("button", name="Remove AAPL").first.click()
    page.get_by_role("button", name="Yes", exact=True).click()
    expect(page.locator(ROWS)).to_have_count(1)
    assert [x["instrumentClass"] for x in h.c.get("/ui/api/watchlist").json()["items"]] == [
        "crypto"
    ]
    # The refusals the save answered, and nothing else.
    assert problems and all(p.startswith(("422 for", "409 for")) for p in problems)
    page.close()


def view(items, quoting=True, minutes=120) -> dict:
    return {"items": items, "quoteMinutes": minutes, "quoting": quoting}


def shown(browser, h, answer: dict):
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/watchlist*", lambda route: route.fulfill(json=answer))
    page.goto(h.base + "/ui/watchlist")
    wait(page, "#f-symbol", problems)
    return page, problems


def test_each_rows_price_says_where_it_came_from_and_when(browser, household):
    older = "2026-10-12T18:45:00Z"
    items = [
        row(symbol="GOOGL", priceKind="quote", price=201.3, quotedAt=NOW.isoformat(),
            delayMinutes=15, source="CBOE delayed quotes", dayChange=0.8, yearChange=22.1,
            spark=[190, 195, 201.3]),
        row(symbol="BTC", instrumentClass="crypto", priceKind="quote", price=67250,
            quotedAt=older, delayMinutes=0, source="Coinbase", stale=True,
            dayChange=-1.9, spark=[70000, 67250]),
        row(symbol="VTSAX", instrumentClass="mutual-fund", priceKind="close", price=148.2,
            closeDate="2026-10-09", source="Tiingo", stale=True),
        row(symbol="NEWCO"),
        row(symbol="VTIX", unknownSymbol=True),
    ]  # fmt: skip
    page, problems = shown(browser, household, view(items))
    expect(page.locator(".toolbar .small.dim").last).to_have_text("Quotes every 2 hours")
    rows = page.locator(ROWS)
    expect(rows).to_have_count(5)
    source = rows.locator("[role=gridcell]:nth-child(7)")
    time = page.evaluate(
        "(iso) => new Intl.DateTimeFormat('en-US', {timeZone: 'UTC', timeStyle: 'short'})"
        ".format(new Date(iso))",
        NOW.isoformat(),
    )
    expect(source.nth(0)).to_have_text(f"CBOE delayed quotes15 minutes delayed · {time}")
    expect(source.nth(1)).to_contain_text("CoinbaseOct 12, 2026, 6:45 PM")
    expect(source.nth(1).locator(".pill")).to_have_text("stale")
    expect(source.nth(1).locator(".pill")).to_have_attribute(
        "data-tip", "Older than the quote interval: the next quote could not be taken yet."
    )
    expect(source.nth(2)).to_contain_text("Tiingoclose · Oct 9, 2026")
    expect(source.nth(2).locator(".pill")).to_have_attribute(
        "data-tip", "Its last close is older than its kind allows."
    )
    expect(source.nth(3)).to_have_text("—")
    expect(rows.nth(4)).to_contain_text("No price source knows VTIX")
    expect(rows.locator(AMT)).to_have_text(["$201.30", "$67,250.00", "$148.20", "—", "—"])
    expect(rows.nth(0).locator("[role=gridcell]:nth-child(4)")).to_have_text("+0.8%")
    expect(rows.nth(1).locator("[role=gridcell]:nth-child(4)")).to_have_text("−1.9%")
    expect(rows.nth(2).locator("[role=gridcell]:nth-child(5)")).to_have_text("—")
    expect(rows.nth(0).locator("svg.spark polyline")).to_have_attribute("stroke", "var(--ok)")
    expect(rows.nth(1).locator("svg.spark polyline")).to_have_attribute("stroke", "var(--deny)")
    expect(rows.nth(0).locator("svg.spark")).to_have_attribute(
        "aria-label", "GOOGL, the last 30 days"
    )
    # Privacy mode blurs the prices (S12.3).
    page.evaluate("localStorage.setItem('mk-privacy', 'true')")
    try:
        page.goto(household.base + "/ui/watchlist")
        wait(page, f"{ROWS} .amt", problems)
        assert "blur" in rows.locator(AMT).first.evaluate("e => getComputedStyle(e).filter")
    finally:
        page.evaluate("localStorage.setItem('mk-privacy', 'false')")
    assert problems == []
    page.close()


def test_with_no_source_that_quotes_the_toolbar_says_daily_closes(browser, household):
    page, problems = shown(browser, household, view([], quoting=False))
    expect(page.locator(".toolbar .small.dim").last).to_have_text("Daily closes")
    expect(page.locator(".empty")).to_have_text("Nothing on your Watchlist yet")
    assert problems == []
    page.close()


def test_a_watchlist_that_fails_to_load_says_so(browser, household):
    page, problems = signed_in(browser, household, "/ui/", "main")
    page.route("**/ui/api/watchlist*", lambda route: route.fulfill(status=500, json={}))
    page.goto(household.base + "/ui/watchlist")
    wait(page, ".content .notice, .content [role=alert]", [])
    expect(page.locator(ROWS)).to_have_count(0)
    assert all(p.startswith("500 for") for p in problems)
    page.close()


def test_the_quote_interval_is_saved_and_refused_between_its_steps(browser, household):
    h = household
    was = h.c.get("/ui/api/settings").json()["values"]["watchlistQuoteMinutes"]
    page, problems = signed_in(browser, h, "/ui/settings/prices", "#f-watchlist-quotes-every")
    field = page.locator("#f-watchlist-quotes-every")
    expect(field).to_have_value("2h")
    save = page.locator("form:has(#f-watchlist-quotes-every) button.primary")
    try:
        field.fill("50m")
        save.click()
        expect(page.locator("#f-watchlist-quotes-every-err")).to_have_text(
            msg.text("setting-duration-not-in-steps", {"each": 900})
        )
        field.fill("45m")
        save.click()
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        assert h.c.get("/ui/api/settings").json()["values"]["watchlistQuoteMinutes"] == 45
    finally:
        r = save_settings(h.c, {"watchlistQuoteMinutes": was})
        assert r.status_code == 200, r.text
    assert all(p.startswith("422 for") for p in problems)
    page.close()


def test_removing_an_entry_already_gone_says_why_and_keeps_the_page(browser, emptied):
    """Removed on another page first: the save's refusal shows as a toast."""
    h = emptied
    entry = saved(create(h.c, "Watch", symbol="MSFT"))
    page, problems = signed_in(browser, h, "/ui/watchlist", ROWS)
    assert remove(h.c, "Watch", entry).status_code == 200
    page.get_by_role("button", name="Remove MSFT").click()
    page.get_by_role("button", name="Yes", exact=True).click()
    wait(page, SAVED_TOAST, problems)
    expect(page.locator(SAVED_TOAST).last).not_to_be_empty()
    expect(page.locator(ROWS)).to_have_count(1)  # as the page read it
    assert problems and all(" for " in p for p in problems)
    page.close()
