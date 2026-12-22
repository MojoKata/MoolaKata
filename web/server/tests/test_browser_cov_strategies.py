"""Strategies driven in headless Chromium (requirements S3.5, S3.10.2): a list that fails says
why; a strategy whose expiry isn't known shows its P/L only; a roll proposed for a strategy no
longer listed does nothing; an unnamed strategy's dialog offers its shape, a short put's
Cash-secured, and Ungroup asked, kept on No and when it fails; a stock and an option grouped
by hand, legs of two accounts not; and the adjustment dialog with no open options, or one
contract whose deliverable is a symbol alone and whose cash is left blank."""

import json

import pytest
from browser import (
    SAVED_TOAST,
    changed_cell,
    grid_named,
    grid_rows,
    pass_on,
    press_in_dialog,
    signed_in,
    wait,
)
from edits import create, saved
from test_browser_positions import (
    FOOT,
    OPENED,
    brokerage,
    legs_of,
    open_rows,
    option,
    row,
    shown,
    sides,
    tick,
    trade,
)

from moolakata.dev.settled import SETTLED

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_strategies")]

FAILED = json.dumps(
    {"status": 500, "code": "internal", "detail": "Something broke.", "errorId": "err_t"}
)
PATH = "/ui/positions/strategies"
ASK = ".dialog-ask-box"


def answered(page, pattern: str, change) -> None:
    def fulfil(route):
        if route.request.method != "GET":
            return route.continue_()
        got = pass_on(route)
        return route.fulfill(response=got, body=json.dumps(change(got.json())))

    page.route(pattern, fulfil)


def done(page) -> None:
    page.unroute_all(behavior="ignoreErrors")
    page.close()


@pytest.fixture(scope="module")
def spread(household):
    """A bull put spread, grouped and left to go by its shape: its account's id."""
    h = household
    acct = brokerage(h, "Cov strategies")
    option(h, acct, OPENED, "sell-to-open", "ZCS", "put", "40", premium="2.00")
    option(h, acct, OPENED, "buy-to-open", "ZCS", "put", "35", premium="0.50")
    saved(create(h.c, "Strat", accountId=acct, legs=legs_of(h, acct)))
    return acct


def test_a_strategy_list_that_fails_says_why(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route(
        "**/ui/api/positions/strategies",
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
    )
    page.goto(h.base + PATH)
    wait(page, "main .notice.bad", problems)
    assert page.locator("main .notice.bad").inner_text() == "Something broke. (err_t)"
    assert [p for p in problems if "500 for" not in p] == []
    done(page)


def test_a_strategy_with_no_known_expiry_shows_its_pl_only(browser, household, spread):
    """S3.5.4: with an expiry not known, its maximums and breakeven are a dash and why; a leg
    closed with no day says closed."""
    h = household

    def unknown(body):
        for x in body["strategies"]:
            if x["accountId"] == spread:
                x["expiryKnown"] = False
                x["legs"][0] = {**x["legs"][0], "quantity": "0", "closedOn": None}
        return body

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    answered(page, "**/ui/api/positions/strategies", unknown)
    page.goto(h.base + PATH)
    r = row(page, "Cov strategies")
    wait(page, 'main .grid-row:has-text("Cov strategies")', problems)
    cells = r.locator("[role=gridcell]").all_inner_texts()
    assert [c.strip() for c in cells[3:6]] == ["—", "—", "P/L only: it rests on volatility"]
    assert "closed" in sides(r)
    assert problems == []
    done(page)


def test_a_roll_proposed_for_a_strategy_no_longer_listed_does_nothing(browser, household):
    h = household

    def proposed(body):
        p = {"kind": "roll", "strategyId": "Strat_gone", "shape": "Bull put spread",
             "underlying": "ZGN", "accountName": "Cov gone", "openedOn": OPENED,
             "legs": [{"symbol": "ZGN", "instrumentId": "Inst_gone"}]}  # fmt: skip
        return {**body, "proposals": [p]}

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    answered(page, "**/ui/api/positions/strategies", proposed)
    page.goto(h.base + PATH)
    wait(page, 'main button[aria-label="Yes, keep it in the strategy"]', problems)
    sent = []
    page.on("request", lambda r: "/roll" in r.url and sent.append(r.url))
    page.click('main button[aria-label="Yes, keep it in the strategy"]')
    page.click('main button[aria-label="No, it isn\'t a roll"]')
    # Settled, so a request either click made has been sent, answered and said (S17.5.8).
    page.wait_for_function(SETTLED)
    assert sent == [] and page.locator(SAVED_TOAST).count() == 0
    assert problems == []
    done(page)


def test_an_unnamed_strategys_dialog_and_its_ungroup(browser, household, spread):
    """S3.5.3: going by its shape, its name is blank and offers the shape; a short put asks
    whether it is cash-secured; Ungroup asks first, No keeps it, a save that fails keeps it."""
    h = household
    page, problems = signed_in(browser, h, PATH, 'main .grid-row:has-text("Cov strategies")')
    page.locator('main .grid-row:has-text("Cov strategies") .row-tool').click()
    wait(page, ".dialog #f-strategy-name", problems)
    assert page.input_value(".dialog #f-strategy-name") == ""
    assert "its shape" in page.get_attribute(".dialog #f-strategy-name", "placeholder")
    assert page.locator(".dialog").get_by_role("switch", name="Cash-secured").count() == 1
    page.click('.dialog footer button:has-text("Ungroup")')
    page.click(f'{ASK} button:text-is("No")')
    wait(page, ASK, problems, state="detached")
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(status=500, content_type="application/json", body=FAILED),
    )
    page.click('.dialog footer button:has-text("Ungroup")')
    page.click(f'{ASK} button:text-is("Yes")')
    wait(page, ".dialog .info-bar", problems)
    assert page.locator('.dialog footer button:has-text("Ungroup")').is_enabled()
    page.unroute("**/ui/api/save")
    page.keyboard.press("Escape")
    wait(page, ".dialog", problems, state="detached")
    v = h.c.get("/ui/api/positions/strategies").json()
    assert any(x["accountId"] == spread for x in v["strategies"])
    assert [p for p in problems if "500 for" not in p] == []
    done(page)


def test_a_stock_and_an_option_are_grouped_and_two_accounts_legs_are_not(browser, household):
    """S3.5.1: a stock leg is grouped by its shares; legs of two accounts can't be grouped,
    and say why."""
    h = household
    acct = brokerage(h, "Cov covered")
    trade(h, acct, OPENED, "buy", "ZCC", "100", 20)
    option(h, acct, OPENED, "sell-to-open", "ZCC", "call", "25", premium="1.00")
    other = brokerage(h, "Cov elsewhere")
    option(h, other, OPENED, "buy-to-open", "ZEL", "call", "30", premium="1.00")
    page, problems = signed_in(browser, h, "/ui/positions/open", "text=ZCC")
    for r in open_rows(h, acct):
        tick(page, shown(r["symbol"]))
    page.get_by_role("button", name="Group 2 legs").click()
    wait(page, '.toast:has-text("Grouped as a strategy")', problems)
    v = h.c.get("/ui/api/positions/strategies").json()
    [st] = [x for x in v["strategies"] if x["accountId"] == acct]
    assert sorted(float(x["quantity"]) for x in st["legs"]) == [-1, 100]
    [zel] = open_rows(h, other)
    tick(page, shown(zel["symbol"]))
    tick(page, "ZCC")
    group = page.locator("main button", has_text="Group 2 Legs")
    assert group.is_disabled() and group.get_attribute("title") == "Legs in one account"
    assert problems == []
    done(page)


def test_the_adjustment_dialog_with_none_or_one_contract(browser, household):
    """S3.10.2: with no open options it says so, and offers nothing to do; with one, its
    deliverable a symbol alone and its cash blank, it sends those, and says one was adjusted."""
    h = household
    page, problems = signed_in(browser, h, PATH, 'main button:has-text("An Underlying Was")')
    answered(page, "**/ui/api/options/adjustable", lambda body: {**body, "items": []})
    page.click('main button:has-text("An Underlying Was")')
    wait(page, '.dialog:has-text("No open options")', problems)
    d = page.locator(".dialog")
    assert "Adjusted Options" in d.locator("h2, h3").first.inner_text()
    assert d.locator("footer button.primary").count() == 0
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    page.unroute("**/ui/api/options/adjustable")
    one = {"underlyingId": "Inst_zad", "underlying": "ZAD", "contracts": [
        {"instrumentId": "Inst_zad1", "symbol": "ZAD 19MAR27 50 C", "strike": 50,
         "held": ["Cov adjust: 1"]}]}  # fmt: skip
    answered(page, "**/ui/api/options/adjustable", lambda body: {**body, "items": [one]})
    sent = []

    def adjusted(route):
        sent.append(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json", body='{"contracts": 1}')

    page.route("**/ui/api/options/adjust", adjusted)
    page.click('main button:has-text("An Underlying Was")')
    wait(page, '.dialog footer button.primary:has-text("Adjust 1 Contract")', problems)
    adjust = grid_named(page.locator(".dialog"), "Contracts adjusted")
    contract = grid_rows(adjust).first
    changed_cell(adjust, contract, "Deliverable", "ZADW")
    changed_cell(adjust, contract, "Cash", "")
    page.click(".dialog footer button.primary")
    wait(page, '.toast:has-text("1 contract adjusted")', problems)
    [c] = sent[0]["contracts"]
    assert c["deliverable"] == [{"shares": "", "symbol": "ZADW"}] and c["cash"] == "0"
    # Two, each its own row, said as two.
    page.unroute("**/ui/api/options/adjustable")
    second = {**one["contracts"][0], "instrumentId": "Inst_zad2", "symbol": "ZAD 19MAR27 55 C"}
    two = {**one, "contracts": [*one["contracts"], second]}
    answered(page, "**/ui/api/options/adjustable", lambda body: {**body, "items": [two]})
    page.unroute("**/ui/api/options/adjust")
    page.route(
        "**/ui/api/options/adjust",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body='{"contracts": 2}'
        ),
    )
    page.click('main button:has-text("An Underlying Was")')
    wait(page, '.dialog footer button.primary:has-text("Adjust 2 Contracts")', problems)
    page.click(".dialog footer button.primary")
    wait(page, '.toast:has-text("2 contracts adjusted")', problems)
    assert problems == []
    done(page)


def test_a_named_strategy_with_no_short_put_and_none_open(browser, household, spread):
    """S3.5.3, S3.5.5: one named by hand keeps its name; with no short put there is no
    Cash-secured; with none open there is no total."""
    h = household

    def shaped(body):
        for x in body["strategies"]:
            x["closedOn"] = x.get("closedOn") or OPENED
            if x["accountId"] == spread:
                x["name"] = "Cov income"
                x["legs"] = [{**leg, "kind": "call"} for leg in x["legs"]]
        return body

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    answered(page, "**/ui/api/positions/strategies", shaped)
    page.goto(h.base + PATH)
    wait(page, 'main .grid-row:has-text("Cov income")', problems)
    assert page.locator(FOOT).count() == 0
    page.locator('main .grid-row:has-text("Cov income") .row-tool').click()
    wait(page, ".dialog #f-strategy-name", problems)
    assert page.input_value(".dialog #f-strategy-name") == "Cov income"
    assert page.locator(".dialog").get_by_role("switch", name="Cash-secured").count() == 0
    assert problems == []
    done(page)
