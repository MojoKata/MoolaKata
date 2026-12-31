"""Profile › Connections and an account's sync, driven in headless Chromium against the seeded
dev server (requirements S18.6, S18.7): a new OFX Connection typed on the connector's host, a
Schwab one refused at its seal (the dev connector's sealing key is signed by no key an admin
confirmed), a browser that can't seal, Sign In Again, removing one after asking, and the sync
switch on an account's Settings.

Its tests share one page and its dev server, in whatever order and on whichever worker they
come: a test that removes a Connection or needs one in a state of its own makes it first, and
the seeded ones ("Schwab login", "Credit union") are only read."""

import pytest
from browser import choices, choose, client, made, pass_on
from devapp import api_items, toast, visit
from edits import make
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_connections")]

CARD = "#connections"


@pytest.fixture(scope="module")
def jane(dev_server):
    """Jane's API client on the dev server, whose Connections the page shows."""
    c = client(dev_server)
    r = c.post("/ui/api/session", json={"login": "jane", "password": "moolakata-dev"})
    assert r.status_code == 200, r.text
    yield c
    c.close()


def own_connection(c, label: str, driver: str) -> dict:
    """A Connection of the test's own, made as the dialog's draft makes it."""
    settings = (
        {"appKey": f"{label} key"}
        if driver == "schwab"
        else {"url": "https://ofx.own.example/ofx", "org": "OWN", "fid": "7",
              "accountType": "CHECKING", "accountId": "1234"}
    )  # fmt: skip
    return made(make(c, "Conn", driver=driver, label=label, settings=settings))


def new_connection(page):
    visit(page, "/ui/profile")
    page.locator(CARD).get_by_role("button", name="New Connection").click()
    dialog = page.locator(".dialog")
    expect(dialog.get_by_role("heading")).to_have_text("New Connection")
    return dialog


def test_a_connection_closed_unmade_makes_nothing(page):
    before = len(api_items(page, "/ui/api/profile/connections"))
    dialog = new_connection(page)
    expect(page.locator(CARD).locator(".list-item")).to_have_count(before)
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_have_count(0)
    expect(page.locator(CARD).locator(".list-item")).to_have_count(before)
    assert len(api_items(page, "/ui/api/profile/connections")) == before
    assert page.problems == []


def test_an_ofx_connection_typed_on_the_connectors_host_shows_its_command(page):
    """S18.7.1: the OFX server's address names the host its credentials are sealed for, none
    while it isn't an address; typed on the host, the Connection is made and its command
    shown."""
    dialog = new_connection(page)
    choose(dialog.get_by_label("Institution"), None, "ofx-direct")
    page.fill("#f-label", "Hometown CU")
    page.fill("#f-ofx-url", "not an address")
    expect(dialog.locator("[data-help=sealed-for]")).to_have_count(0)
    page.fill("#f-ofx-url", "https://OFX.Hometown.example/ofx")
    expect(dialog.locator("[data-help=sealed-for]")).to_have_text(
        "Sealed for: ofx.hometown.example"
    )
    page.fill("#f-ofx-org", "HCU")
    page.fill("#f-ofx-fid", "4321")
    page.fill("#f-ofx-bank-id", "101000695")
    choose(dialog.get_by_label("Account type"), None, "SAVINGS")
    page.fill("#f-ofx-account-id", "998877")
    choose(dialog.get_by_label("How you sign in"), None, "host")
    dialog.get_by_role("button", name="Show Command").click()
    command = dialog.locator("[data-help=connect-command] code")
    expect(command).to_contain_text("docker compose exec connector moolakata-connector connect ")
    made = next(c for c in api_items(page, "/ui/api/profile/connections")
                if c["label"] == "Hometown CU")  # fmt: skip
    assert command.inner_text().endswith(made["id"])
    assert made["settings"] == {"url": "https://OFX.Hometown.example/ofx", "org": "HCU",
                                "fid": "4321", "accountType": "SAVINGS",
                                "accountId": "998877", "bankId": "101000695"}  # fmt: skip
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_have_count(0)
    expect(page.locator(CARD).locator(".list-item", has_text="Hometown CU")).to_be_visible()
    assert page.problems == []


def test_a_schwab_connection_is_made_and_its_seal_refused_unconfirmed(page):
    """S18.7.1: the Connection is made with the draft's save; the credentials are sealed only
    to a key signed by the connector an admin confirmed, so here nothing is sent and the
    dialog says so; closed, the list shows the Connection made."""
    dialog = new_connection(page)
    expect(dialog).to_contain_text("Connector not confirmed by an admin yet")
    page.fill("#f-label", "Schwab two")
    page.fill("#f-schwab-app-key", "app-key-2")
    expect(dialog.locator("[data-help=sealed-for]")).to_have_text("Sealed for: api.schwabapi.com")
    page.fill("#f-schwab-app-secret", "a secret")
    page.fill("#f-landed", "https://127.0.0.1/?code=abc")
    dialog.get_by_role("button", name="Seal and Send").click()
    expect(dialog.locator(".notice.bad")).to_contain_text(
        "The connector's sealing key is not signed by the key an admin confirmed"
    )
    dialog.get_by_role("button", name="Close").click()
    ask = page.locator(".dialog-ask")
    if ask.count():
        ask.get_by_role("button", name="Discard").click()
    expect(dialog).to_have_count(0)
    expect(page.locator(CARD).locator(".list-item", has_text="Schwab two")).to_be_visible()
    assert page.problems == []


def test_a_browser_that_cant_seal_says_so(page):
    dialog = new_connection(page)
    page.evaluate(
        "() => { SubtleCrypto.prototype.generateKey = () => Promise.reject(new Error('no')); }"
    )
    dialog.get_by_role("button", name="Close").click()
    page.locator(CARD).get_by_role("button", name="New Connection").click()
    expect(dialog).to_contain_text("This browser cannot seal credentials")
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_have_count(0)
    assert page.problems == []


def test_sign_in_again_opens_schwabs_page(page):
    """S18.7.1: a Connection wanting a new sign-in links to Schwab's page, by its host."""

    def wanting(route):
        v = pass_on(route).json()
        for c in v["items"]:
            if c["driver"] == "schwab":
                c["signInAddress"] = "https://api.schwabapi.com/v1/oauth/authorize?x=1"
                c["signInHost"] = "api.schwabapi.com"
        route.fulfill(json=v)

    page.route("**/ui/api/profile/connections", wanting)
    visit(page, "/ui/profile")
    row = page.locator(CARD).locator(".list-item", has_text="Schwab login")
    row.get_by_role("button", name="Sign In Again").click()
    dialog = page.locator(".dialog")
    link = dialog.get_by_role("link", name="Open Schwab's sign-in at api.schwabapi.com")
    expect(link).to_have_attribute("href", "https://api.schwabapi.com/v1/oauth/authorize?x=1")
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_have_count(0)
    page.unroute_all(behavior="ignoreErrors")
    assert page.problems == []


def test_new_credentials_typed_on_the_host_read_the_list_again(page):
    visit(page, "/ui/profile")
    row = page.locator(CARD).locator(".list-item", has_text="Credit union")
    row.get_by_role("button", name="Sign In Again").click()
    dialog = page.locator(".dialog")
    choose(dialog.get_by_label("How you sign in"), None, "host")
    dialog.get_by_role("button", name="Show Command").click()
    expect(dialog.get_by_role("heading")).to_have_text("Change Credentials")
    with page.expect_response(lambda r: r.url.endswith("/ui/api/profile/connections")):
        dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_have_count(0)
    assert page.problems == []


def test_no_connector_paired_means_no_connections_and_no_sync(page):
    page.route("**/ui/api/connector", lambda route: route.fulfill(json={"paired": False}))
    visit(page, "/ui/profile")
    expect(page.locator(CARD)).to_contain_text("No connector paired")
    expect(page.locator(CARD).get_by_role("button", name="New Connection")).to_have_count(0)
    acct = next(a for a in api_items(page, "/ui/api/accounts") if a["name"] == "Taxable brokerage")
    visit(page, f"/ui/accounts/{acct['id']}/settings")
    expect(page.locator("#f-name")).to_be_visible()
    expect(page.get_by_role("switch", name="Sync using the connector")).to_have_count(0)
    page.unroute_all(behavior="ignoreErrors")
    assert page.problems == []


def test_a_connection_is_removed_after_asking(page, jane):
    own_connection(jane, "Removed CU", "ofx-direct")
    visit(page, "/ui/profile")
    row = page.locator(CARD).locator(".list-item", has_text="Removed CU")
    row.get_by_role("button", name="Remove").click()
    ask = page.get_by_role("alertdialog")
    expect(ask.locator("#confirm-title")).to_have_text("Remove This Connection?")
    ask.get_by_role("button", name="No").click()
    expect(row).to_have_count(1)
    row.get_by_role("button", name="Remove").click()
    ask.get_by_role("button", name="Yes").click()
    toast(page, "Removed CU: removed; its accounts' sync is off")
    expect(row).to_have_count(0)
    assert page.problems == []


def test_an_accounts_sync_picks_its_connection_and_institution_account(page, jane):
    """S18.6.2: the switch shows the Connection and which of its institution accounts this is,
    chosen from those it found, or typed when it found none; New connection… opens its dialog;
    the switch off clears both."""
    own_connection(jane, "Schwab for sync", "schwab")  # one that has found no accounts yet
    acct = next(a for a in api_items(page, "/ui/api/accounts") if a["name"] == "Taxable brokerage")
    visit(page, f"/ui/accounts/{acct['id']}/settings")
    connection = page.locator("#f-connection")
    expect(connection).to_be_visible()
    which = page.locator("#f-institution-account")
    expect(which).to_have_attribute("data-value", "Individual ••4417")
    names = dict(zip(choices(connection), choices(connection, values=True), strict=True))
    choose(connection, None, names["Schwab for sync"])
    expect(page.locator("input#f-institution-account")).to_have_attribute(
        "placeholder", "ex: Individual ••4417"
    )
    page.fill("#f-institution-account", "Joint ••1111")
    choose(connection, None, names["Credit union"])
    found = page.locator(".picker#f-institution-account")
    choose(found, None, "Everyday Checking ••1204")
    expect(found).to_have_attribute("data-value", "Everyday Checking ••1204")
    choose(connection, None, "new")
    dialog = page.locator(".dialog")
    expect(dialog.get_by_role("heading")).to_have_text("New Connection")
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_have_count(0)
    # One made there is the account's Connection at once.
    choose(connection, None, "new")
    page.fill("#f-label", "Made from sync")
    page.fill("#f-schwab-app-key", "app-key-3")
    choose(dialog.get_by_label("How you sign in"), None, "host")
    dialog.get_by_role("button", name="Show Command").click()
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_have_count(0)
    made = next(c for c in api_items(page, "/ui/api/profile/connections")
                if c["label"] == "Made from sync")  # fmt: skip
    expect(connection).to_have_attribute("data-value", made["id"])
    page.get_by_role("switch", name="Sync using the connector").click()
    expect(connection).to_have_count(0)
    assert page.problems == []
