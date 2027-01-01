"""Every screen, tab and dialog of the browser app has its guide, and each field's label finds a
heading in it, in the page's order (S12.7.6), on a seeded dev server in headless Chromium
(requirements S17.5). The screens and dialogs are split into parts, each with a page and a
session of its own, so the parts run on several workers at once; each worker starts the dev
server once for this module."""

import re

import pytest
from browser import choose, press_in_dialog
from devapp import (
    SETTINGS_SECTIONS,
    account_ids,
    api_items,
    as_jane,
    check_guide,
    close_dialog,
    open_dialog,
    visit,
    wait_guide,
)

from moolakata import words as msg

pytestmark = pytest.mark.browser

# Parts of about half a minute each on a standard CI runner.
SCREEN_PARTS = 6
DIALOG_PARTS = 3


@pytest.fixture
def fresh(dev_server):
    """A page of its own, signed in as jane."""
    with as_jane(dev_server) as pg:
        yield pg


def screens(page) -> list[str]:
    """Every screen and tab, from the seed's accounts, portfolios, projections and budgets."""
    ids = account_ids(page)
    ports = [p["id"] for p in api_items(page, "/ui/api/portfolios")]
    paths = [
        "/ui/",
        "/ui/accounts",
        "/ui/transactions",
        "/ui/transactions/rules",
        "/ui/transactions/rules/new",
        "/ui/transactions/tags",
        "/ui/portfolios",
        "/ui/positions/open",
        "/ui/positions/closed",
        "/ui/positions/trades",
        "/ui/positions/gains",
        "/ui/activity",
        "/ui/alerts",
        "/ui/documents",
        "/ui/watchlist",
        "/ui/projections",
        "/ui/projections/compare",
        "/ui/gifts/upcoming",
        "/ui/gifts/plans",
        "/ui/gifts/people",
        "/ui/gifts/gifts",
        "/ui/gifts/spending",
        "/ui/giving/overview",
        "/ui/giving/donations",
        "/ui/giving/organizations",
        "/ui/giving/fund",
        "/ui/taxes/summary",
        "/ui/taxes/filings",
        "/ui/taxes/documents",
        "/ui/taxes/gains",
        "/ui/taxes/income",
        "/ui/taxes/retirement",
        "/ui/taxes/deductions",
        "/ui/taxes/giving",
        "/ui/taxes/education",
        "/ui/taxes/property",
        "/ui/taxes/issues",
        "/ui/users",
        "/ui/profile",
    ]
    for t in ("checking", "brokerage", "401k", "credit-card"):
        for tab in (
            "overview",
            "holdings",
            "positions",
            "transactions",
            "reconcile",
            "documents",
            "sharing",
            "settings",
        ):
            paths.append(f"/ui/accounts/{ids[t]}/{tab}")
    for t in ("mortgage", "auto-loan"):
        for tab in ("overview", "schedule", "payoff", "transactions", "sharing", "settings"):
            paths.append(f"/ui/accounts/{ids[t]}/{tab}")
    for tab in ("overview", "holdings", "settings"):
        paths.append(f"/ui/accounts/{ids['daf']}/{tab}")
    for tab in ("overview", "holdings", "contributions", "withdrawals", "goal", "settings"):
        paths.append(f"/ui/accounts/{ids['529']}/{tab}")
    for t in ("precious-metals", "collectibles", "real-estate", "vehicle"):
        for tab in ("overview", "items", "transactions", "sharing", "settings"):
            paths.append(f"/ui/accounts/{ids[t]}/{tab}")
    for tab in ("overview", "holdings", "transactions", "sharing", "settings"):
        paths.append(f"/ui/accounts/{ids['crypto-wallet']}/{tab}")
    for p in ports:
        paths += [f"/ui/portfolios/{p}/{t}" for t in ("performance", "holdings", "projections")]
    # A gift plan's page and its first receiver's (S12.2.8).
    plan = next(x for x in api_items(page, "/ui/api/gift-plans") if x["receivers"])
    paths += [f"/ui/gifts/plans/{plan['id']}", f"/ui/gifts/people/{plan['receivers'][0]}"]
    budgets = [b["id"] for b in api_items(page, "/ui/api/budgets")]
    for x in api_items(page, "/ui/api/projections"):
        paths.append(f"/ui/projections/{x['id']}")
    for b in budgets:
        paths += [f"/ui/budgets/{b}/{t}" for t in ("month", "cash-flow", "trends", "recurring")]
    paths.append(f"/ui/budgets/{budgets[0]}/categories")
    for s in SETTINGS_SECTIONS:
        paths.append(f"/ui/settings/{s}")
    # A rule chosen on Transactions › Rules, its fields on the right.
    paths.append(f"/ui/transactions/rules/{api_items(page, '/ui/api/rules')[0]['id']}")
    return paths


@pytest.mark.parametrize("part", range(SCREEN_PARTS))
def test_every_screen_and_tab_has_its_guide(fresh, part):
    for path in screens(fresh)[part::SCREEN_PARTS]:
        visit(fresh, path)
        check_guide(fresh, ".content", path)
    assert fresh.problems == []


def dialogs(page) -> list[tuple[str, str, str]]:
    """Every dialog a screen's button opens: the screen, the button, the dialog's guide."""
    ids = account_ids(page)
    return [
        ("/ui/accounts", "New Account", "dialog-new-account"),
        ("/ui/accounts", "Import", "dialog-import"),
        ("/ui/accounts", "Share Everyday checking", "dialog-share"),
        ("/ui/transactions", "Add", "dialog-transaction"),
        (
            f"/ui/accounts/{ids['checking']}/reconcile",
            "Type Today's Balance",
            "dialog-type-balance",
        ),
        (
            f"/ui/accounts/{ids['checking']}/reconcile",
            "Tick Off against Statement",
            "dialog-tick-off",
        ),
        (f"/ui/accounts/{ids['mortgage']}", "Add Payment", "dialog-loan-payment"),
        (f"/ui/accounts/{ids['mortgage']}", "Type It", "dialog-servicer-balance"),
        ("/ui/portfolios", "New Portfolio", "dialog-portfolio"),
        ("/ui/budgets", "New Budget", "dialog-budget"),
        ("/ui/budgets", "Edit Plan", "dialog-plan"),
        ("/ui/budgets", "Settings", "dialog-budget-settings"),
        ("/ui/budgets", "Estimate from History…", "dialog-estimate"),
        ("/ui/budgets/x/reimbursements", "Pair Payback", "dialog-pair"),
        ("/ui/budgets/x/where", "Assign", "dialog-assign"),
        ("/ui/budgets", "Move", "dialog-move"),
        ("/ui/budgets/x/list", "Copy as Scenario", "dialog-copy"),
        ("/ui/budgets/x/list", "Make Active", "dialog-make-active"),
        ("/ui/budgets/x/categories", "Add Category", "dialog-edit-category"),
        ("/ui/budgets/x/categories", "Edit Food › Groceries", "dialog-edit-category"),
        ("/ui/budgets/x/categories", "Merge Entertainment", "dialog-merge-category"),
        ("/ui/documents", "Document Blue Bottle Coffee", "dialog-document"),
        ("/ui/projections", "New Projection", "dialog-new-projection"),
        ("/ui/gifts/plans", "New Gift Plan", "dialog-gift-plan"),
        ("/ui/gifts/people", "Add Person", "dialog-person"),
        ("/ui/gifts/gifts", "Add Gift", "dialog-gift"),
        ("/ui/giving/donations", "Add Donation", "dialog-donation"),
        ("/ui/positions/open", "Add Trade", "dialog-option-trade"),
        ("/ui/positions/open", "Add Corporate Action", "dialog-corporate-action"),
        ("/ui/giving/organizations", "Add Organization", "dialog-organization"),
        ("/ui/taxes/summary", "New Tax Book", "dialog-tax-book"),
        ("/ui/taxes/filings", "Add Filing", "dialog-filing"),
        ("/ui/taxes/documents", "Add Document", "dialog-tax-document"),
        ("/ui/profile", "Compare models", "dialog-bitcoin-models"),
        ("/ui/profile", "New Token", "dialog-new-token"),
        ("/ui/profile", "New Connection", "dialog-connection"),
        ("/ui/users", "New User", "dialog-new-user"),
        ("/ui/users", "New Group", "dialog-group"),
        ("/ui/settings/prices", "Add Source", "dialog-add-source"),
        ("/ui/settings/links", "Enter Link Code", "dialog-link-join"),
        ("/ui/settings/connector", "Pair Replacement…", "dialog-connector-pair"),
    ]


@pytest.mark.parametrize("part", range(DIALOG_PARTS))
def test_every_dialog_has_its_guide(fresh, part):
    for path, button, guide in dialogs(fresh)[part::DIALOG_PARTS]:
        open_dialog(fresh, path, button, guide)
        close_dialog(fresh)
    assert fresh.problems == []


def test_every_dialog_reached_through_another_has_its_guide(fresh):
    """A dialog, or a part of one, reached from another or by what is typed in it; some save
    (a token, a linked copy's reset, a link address), so on this module's own server."""
    page = fresh
    ids = account_ids(page)
    # Make a rule opens New rule over the transaction's dialog (S2.7.6).
    visit(page, "/ui/transactions")
    # The grid draws only the rows in view: searched, Kroger's are the ones drawn.
    page.fill("#f-search", "Kroger")
    kroger = page.locator(".grid-item > .grid-row:not(.loading)", has_text="Kroger").first
    kroger.wait_for()
    kroger.locator(".row-tool").click()
    wait_guide(page, "dialog-transaction")
    page.get_by_role("button", name="Make Rule").click()
    wait_guide(page, "dialog-rule")
    check_guide(page, ".dialog-layer:not([inert]) .dialog", "a new rule")
    press_in_dialog(page, "Escape")
    wait_guide(page, "dialog-transaction")
    close_dialog(page)
    # New category… opens New category over the dialog that chose it, with its own guide; the
    # one beneath's comes back when it closes (S12.15.7).
    open_dialog(page, f"/ui/accounts/{ids['checking']}/transactions", "Add", "dialog-transaction")
    choose(page, ".dialog #f-category", "new-category")
    wait_guide(page, "dialog-edit-category")
    check_guide(page, ".dialog-layer:not([inert]) .dialog", "a transaction's new category")
    press_in_dialog(page, "Escape")
    wait_guide(page, "dialog-transaction")
    close_dialog(page)
    # A merge into a category with categories of its own maps each of them.
    open_dialog(page, "/ui/budgets/x/categories", "Merge Health", "dialog-merge-category")
    choose(page, ".dialog #f-merge-into", label="Personal")
    page.wait_for_selector('.dialog [data-help="merge-budgets"]')
    check_guide(page, ".dialog", "a merge with categories of its own")
    close_dialog(page)
    # The type picker leads to the form.
    open_dialog(page, "/ui/accounts", "New Account", "dialog-new-account")
    page.get_by_role("button", name=re.compile("^Brokerage")).click()
    wait_guide(page, "dialog-account-form")
    check_guide(page, ".dialog", "the account form")
    close_dialog(page)
    for loan in ("Mortgage", "HELOC"):
        open_dialog(page, "/ui/accounts", "New Account", "dialog-new-account")
        page.get_by_role("button", name=re.compile(f"^{loan}")).click()
        wait_guide(page, "dialog-account-form")
        check_guide(page, ".dialog", f"the {loan} form")
        close_dialog(page)
    # A payment's split names its heading; an ARM's resets add rows that do too.
    open_dialog(page, f"/ui/accounts/{ids['mortgage']}", "Add Payment", "dialog-loan-payment")
    page.get_by_role("button", name="Show Split").click()
    page.wait_for_selector(".dialog #x-part-principal")
    check_guide(page, ".dialog", "a payment's split")
    close_dialog(page)
    visit(page, f"/ui/accounts/{ids['auto-loan']}/settings")
    page.get_by_role("button", name="Add Reset").click()
    page.get_by_role("button", name="Add Recast").click()
    check_guide(page, ".content", "a loan's resets and recasts")
    # The planner's lump sums add rows, and a recast its fee.
    visit(page, f"/ui/accounts/{ids['mortgage']}/payoff")
    page.get_by_role("button", name="Add Lump Sum").click()
    page.get_by_role("switch", name="Recast after the lump sums").click()
    page.wait_for_selector("#f-recast-fee")
    check_guide(page, ".content", "a payoff plan with a lump sum and a recast")
    # Each kind of item opens in its dialog, with valuations, improvements and the sale.
    for t, name in (
        ("precious-metals", "Silver bar"),
        ("collectibles", "Rolex"),
        ("real-estate", "1428 Elm St"),
        ("vehicle", "Outback"),
    ):
        visit(page, f"/ui/accounts/{ids[t]}/items")
        page.get_by_role("row", name=re.compile(name)).locator(".row-tool").click()
        page.wait_for_selector(".dialog")
        wait_guide(page, "dialog-item")
        if page.get_by_role("button", name="Record Sale…").count():
            page.get_by_role("button", name="Record Sale…").click()
        check_guide(page, ".dialog", f"a {t} item")
        close_dialog(page)
    open_dialog(page, f"/ui/accounts/{ids['collectibles']}/items", "Add Item", "dialog-item")
    close_dialog(page)
    # A person with their relationships, a plan with two receivers, and a gift with its
    # purchase.
    visit(page, "/ui/gifts/people")
    page.get_by_role("button", name=re.compile(r"^(Edit|View) Lisa Doe…$")).click()
    wait_guide(page, "dialog-person")
    check_guide(page, ".dialog", "a person with relationships")
    close_dialog(page)
    visit(page, "/ui/gifts/plans")
    plan = 'main [role=row]:has-text("Christmas"):has-text("Bart Doe") .row-tool'
    page.locator(plan).first.click()
    wait_guide(page, "dialog-gift-plan")
    check_guide(page, ".dialog", "a plan with two receivers")
    close_dialog(page)
    visit(page, "/ui/gifts/gifts")
    page.get_by_role("row", name=re.compile("Riding lessons")).locator(".row-tool").click()
    wait_guide(page, "dialog-gift")
    check_guide(page, ".dialog", "a planned gift")
    close_dialog(page)
    # The giving plan, a donation of shares, a recorded donation and an organization.
    visit(page, "/ui/giving/overview")
    page.get_by_role("button", name="Edit").click()
    wait_guide(page, "dialog-giving-plan")
    check_guide(page, ".dialog", "the giving plan")
    close_dialog(page)
    open_dialog(page, "/ui/giving/donations", "Add Donation", "dialog-donation")
    choose(page, ".dialog #f-kind", "securities")
    choose(page, ".dialog #f-from-account", label="Taxable brokerage")
    page.wait_for_selector(".dialog #f-lot")
    check_guide(page, ".dialog", "a donation of shares")
    close_dialog(page)
    visit(page, "/ui/giving/donations")
    page.get_by_role("row", name=re.compile("American Red Cross")).locator(".row-tool").click()
    wait_guide(page, "dialog-donation")
    check_guide(page, ".dialog", "a recorded donation")
    close_dialog(page)
    visit(page, "/ui/giving/organizations")
    page.get_by_role("row", name=re.compile("Goodwill")).locator(".row-tool").click()
    wait_guide(page, "dialog-organization")
    check_guide(page, ".dialog", "an organization")
    close_dialog(page)
    # A filed return, with its payments and carried figures; a filed document.
    visit(page, "/ui/taxes/filings")
    page.locator("h3 .row-tool").first.click()
    wait_guide(page, "dialog-filing")
    page.get_by_role("button", name="Add Payment").click()
    check_guide(page, ".dialog", "a filing")
    close_dialog(page)
    open_dialog(page, "/ui/taxes/documents", "Add Filed Document", "dialog-tax-document")
    close_dialog(page)
    # An open option's end.
    visit(page, "/ui/positions/open")
    page.get_by_role("row", name=re.compile("MSFT .* 480 P")).locator(".grid-toggle").click()
    page.get_by_role("button", name="Expired, Assigned or Exercised…").click()
    page.wait_for_selector(".dialog")
    wait_guide(page, "dialog-option-settle")
    check_guide(page, ".dialog", "an option's end")
    close_dialog(page)
    page.get_by_role("button", name="Type Mark…").click()
    page.wait_for_selector(".dialog")
    wait_guide(page, "dialog-option-mark")
    check_guide(page, ".dialog", "an option's mark")
    close_dialog(page)
    # Add Trade's Stock / ETF chip: a trade of shares or coins has a guide of its own (S12.2.5).
    page.get_by_role("button", name="Add Trade").click()
    wait_guide(page, "dialog-option-trade")
    page.locator(".dialog").get_by_role("button", name="Stock / ETF").click()
    wait_guide(page, "dialog-trade")
    check_guide(page, ".dialog", "a trade of shares")
    close_dialog(page)
    # A 529's form, with a person added in it.
    open_dialog(page, "/ui/accounts", "New Account", "dialog-new-account")
    page.get_by_role("button", name=re.compile("^529 plan")).click()
    wait_guide(page, "dialog-account-form")
    check_guide(page, ".dialog", "the 529 form")
    choose(page, ".dialog #f-beneficiary", "new")
    wait_guide(page, "dialog-new-person")
    check_guide(page, ".dialog-layer:not([inert]) .dialog", "a 529's new person")
    press_in_dialog(page, "Escape")
    wait_guide(page, "dialog-account-form")
    close_dialog(page)
    # A token's chosen items, then the token shown once.
    open_dialog(page, "/ui/profile", "New Token", "dialog-new-token")
    choose(page, ".dialog #f-can-read", "chosen")
    check_guide(page, ".dialog", "a token's chosen items")
    page.fill(".dialog #f-token-name", "A test token")
    choose(page, ".dialog #f-can-read", "all")
    page.locator(".dialog").get_by_role("button", name="Save", exact=True).click()
    wait_guide(page, "dialog-token-shown")
    check_guide(page, ".dialog", "a token shown once")
    assert "mkt_" in page.inner_text(".dialog")
    close_dialog(page)
    # A linked copy's access key, shown once: Reset Copy opens it once confirmed (S11.9.8).
    visit(page, "/ui/settings/links")
    page.get_by_role("button", name="Reset Copy").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes", exact=True).click()
    wait_guide(page, "dialog-copy-key")
    page.wait_for_selector(".dialog .words")
    check_guide(page, ".dialog", "a linked copy's access key")
    close_dialog(page)
    # Sharing with a linked server's people, and its Include receipts.
    open_dialog(page, "/ui/accounts", "Share Everyday checking", "dialog-share")
    page.get_by_role("radiogroup", name="Access for Candace Doe").get_by_role(
        "radio", name="Read"
    ).click()
    page.wait_for_selector(".dialog [data-help=include-documents]")
    check_guide(page, ".dialog", "a share with a linked server's people")
    close_dialog(page)
    # An invitation, once this server has a link address.
    visit(page, "/ui/settings/links")
    page.fill(".content #f-link-address", page.url.split("/ui/")[0])
    page.get_by_role("button", name="Save", exact=True).click()
    page.wait_for_selector("text=Saved")
    open_dialog(page, "/ui/settings/links", "Invite Server", "dialog-link-invite")
    page.wait_for_selector(".dialog code")
    check_guide(page, ".dialog", "an invitation's code")
    assert "mkl1." in page.inner_text(".dialog")
    close_dialog(page)
    # Settings › Bitcoin with each kind of node's fields.
    visit(page, "/ui/settings/bitcoin")
    for node in ("esplora", "electrum", "bitcoinNode"):
        choose(page, ".content #f-explorer-or-node", node)
        check_guide(page, ".content", f"Settings › Bitcoin ({node})")
    # A wallet's form, which clears a seed phrase at once.
    open_dialog(page, "/ui/accounts", "New Account", "dialog-new-account")
    page.get_by_role("button", name=re.compile("^Self-custody wallet")).click()
    wait_guide(page, "dialog-account-form")
    check_guide(page, ".dialog", "the wallet form")
    # On one line: Playwright fills a textarea's lines with extra input events, which a paste
    # doesn't send.
    numbered = " ".join(f"{i}. {w}" for i, w in enumerate(["abandon"] * 11 + ["about"], 1))
    wif = "5HueCGU8rMjxEXxiPuD5BDku4MkFqeZyd4dZ1jvhTVqvbTLvyTJ"
    for secret, what in (
        ("abandon " * 11 + "about", "seed phrase"),
        (numbered, "seed phrase"),
        (f"wpkh({wif})#qwer1234", "private key (WIF)"),
    ):
        page.fill(".dialog #f-wallet-keys", secret)
        assert page.input_value(".dialog #f-wallet-keys") == "", secret
        said = msg.text("wallet-keys-not-public", {"what": what})
        assert page.inner_text(".dialog #f-wallet-keys-err") == said, secret
    close_dialog(page)
    # An education projection's inputs.
    open_dialog(page, "/ui/projections", "New Projection", "dialog-new-projection")
    page.get_by_role("radio", name="Education").click()
    check_guide(page, ".dialog", "a new education projection")
    close_dialog(page)
    # Splits add rows that name their heading.
    open_dialog(page, "/ui/transactions", "Add", "dialog-transaction")
    choose(page, ".dialog #f-account", label="Everyday checking")
    page.get_by_role("button", name="Split…").click()
    check_guide(page, ".dialog", "a split transaction")
    close_dialog(page)
    assert page.problems == []
