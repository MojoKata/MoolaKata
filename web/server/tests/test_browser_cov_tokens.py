"""Profile › Access tokens driven in headless Chromium against the seeded dev server
(requirements S10.9.1): a token made for chosen items, shown once and copied, listed with what
it reads, its expiry and its last use, and revoked after asking."""

import pytest
from browser import choose, pass_on
from devapp import visit
from playwright.sync_api import expect

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_tokens")]

CARD = "#access-tokens"


def test_a_token_for_chosen_items_is_shown_once_copied_and_listed(page):
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    visit(page, "/ui/profile")
    card = page.locator(CARD)
    expect(card).to_contain_text("No access tokens yet")
    dialog = page.locator(".dialog")
    # Closed without making one: nothing is shown after it.
    card.get_by_role("button", name="New Token").click()
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_have_count(0)
    card.get_by_role("button", name="New Token").click()
    expect(dialog.get_by_role("heading")).to_have_text("New Access Token")
    page.fill("#f-token-name", "Chosen reader")
    choose(dialog.get_by_label("Can read"), None, "chosen")
    boxes = dialog.locator("[data-help=chosen-items] label")
    # Both lists arrived: a portfolio and one of the seed's accounts.
    expect(boxes.filter(has_text="(portfolio)").first).to_be_visible()
    expect(boxes.filter(has_text="Everyday checking")).to_be_visible()
    names = boxes.all_inner_texts()
    # All my accounts is no item of its own: Everything I can see is that choice.
    assert "All my accounts (portfolio)" not in names
    portfolio = next(n for n in names if n.endswith("(portfolio)"))
    account = next(n for n in names if not n.endswith("(portfolio)"))
    other = next(n for n in names if n not in (portfolio, account))
    # Back to Everything I can see, the items picked go: none are sent with it (R3.11).
    dialog.get_by_role("checkbox", name=account, exact=True).check()
    choose(dialog.get_by_label("Can read"), None, "all")
    choose(dialog.get_by_label("Can read"), None, "chosen")
    expect(dialog.get_by_role("checkbox", name=account, exact=True)).not_to_be_checked()
    for name in (account, portfolio, other):
        dialog.get_by_role("checkbox", name=name, exact=True).check()
    dialog.get_by_role("checkbox", name=other, exact=True).uncheck()
    dialog.get_by_role("button", name="Save", exact=True).click()
    expect(dialog.get_by_role("heading")).to_have_text("Your New Access Token")
    secret = dialog.locator("[data-help=token] code").inner_text()
    dialog.get_by_role("button", name="Copy").click()
    expect(page.locator(".toast", has_text="Copied")).to_be_visible()
    assert page.evaluate("navigator.clipboard.readText()") == secret
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_have_count(0)
    row = card.locator(".list-item", has_text="Chosen reader")
    expect(row).to_contain_text(account)
    expect(row).to_contain_text(portfolio.removesuffix(" (portfolio)"))
    expect(row).not_to_contain_text(other)
    expect(row).to_contain_text("never used")
    expect(row).to_contain_text("expires")
    assert page.problems == []


def test_an_expired_or_used_token_says_so_and_one_is_revoked_after_asking(page):
    """S10.9.1: an expired token is marked; one used says when; Revoke asks, and No keeps it."""

    def aged(route):
        v = pass_on(route).json()
        v["items"] = [t | {"expired": True, "lastUsedAt": "2026-11-28T10:00:00Z"}
                      for t in v["items"]]  # fmt: skip
        route.fulfill(json=v)

    page.route("**/ui/api/profile/tokens", aged)
    visit(page, "/ui/profile")
    row = page.locator(CARD).locator(".list-item", has_text="Chosen reader")
    expect(row.locator(".pill.warn", has_text="expired")).to_be_visible()
    expect(row).to_contain_text("last used")
    page.unroute("**/ui/api/profile/tokens")
    row.get_by_role("button", name="Revoke").click()
    ask = page.get_by_role("alertdialog")
    expect(ask.locator("#confirm-title")).to_have_text("Revoke This Token?")
    ask.get_by_role("button", name="No").click()
    expect(row).to_have_count(1)
    row.get_by_role("button", name="Revoke").click()
    ask.get_by_role("button", name="Yes").click()
    expect(page.locator(".toast", has_text="Chosen reader: revoked")).to_be_visible()
    expect(page.locator(CARD)).to_contain_text("No access tokens yet")
    assert page.problems == []
