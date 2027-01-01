"""Settings › Connector driven in headless Chromium against the seeded dev server (requirements
S16.18, S18.4, S18.5): each state the connector can be in, as the section draws it, with the
server's answers stood in for where a state can't be made here (a connector silent, reporting
from a new address); Confirm, Accept and Unpair; the pairing dialog and its code; and the
address the connector reaches this server at, saved."""

import copy

import pytest
from browser import GRID_ROWS, press_in_dialog
from devapp import visit
from playwright.sync_api import expect

from moolakata import words as msg

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_connector")]

CARD = '.card:has(h3:has-text("Connector"))'
CONNECTIONS = '.card:has(h3:text-is("Connections"))'
NOW = "2026-11-29T18:00:00Z"
BASE = {
    "state": "paired", "fingerprint": "aaaa bbbb cccc dddd", "serverFingerprint": "1111 2222",
    "sealingKey": None, "locked": False, "pairedAt": NOW, "pairedBy": "Jane Doe",
    "confirmedAt": NOW, "confirmedBy": "Jane Doe", "lastAddress": "10.0.0.5",
    "knownAddress": "10.0.0.5", "newAddress": None, "lastReportAt": NOW,
    "page": None, "silentForSeconds": None, "connectorVersion": None, "codeExpiresAt": None,
    "connections": [],
}  # fmt: skip
CONNECTION = {
    "id": "Conn_1", "ownerId": "User_1", "ownerName": "Jane Doe", "driver": "ofx-direct",
    "label": "Credit union", "state": "new", "message": None, "lastRunAt": None,
    "lastRunAdded": None, "institutionAccounts": [], "accounts": [], "credentialWaiting": True,
    "signInAddress": None, "host": None, "address": None, "settings": None,
    "createdAt": NOW, "version": 1,
}  # fmt: skip


def shown(page, /, **changes) -> None:
    """Settings › Connector drawn from an answer of BASE with `changes`."""
    view = copy.deepcopy(BASE) | changes
    page.unroute("**/ui/api/settings/connector")
    page.route("**/ui/api/settings/connector", lambda route: route.fulfill(json=view))
    visit(page, "/ui/settings/connector")
    expect(page.locator(CARD)).to_be_visible()


def answered(page, what: str, body=None, status: int = 200) -> list[str]:
    """POST /settings/connector/<what> answered as given, its requests counted."""
    sent: list[str] = []

    def answer(route):
        sent.append(route.request.url)
        route.fulfill(status=status, json=body or {})

    page.route(f"**/ui/api/settings/connector/{what}", answer)
    return sent


def pill(page):
    return page.locator(f"{CARD} h3 .pill")


def test_a_paired_connector_not_yet_confirmed_is_confirmed_and_its_new_address_accepted(page):
    """S18.4.3, S18.5.4: fingerprints not compared yet: Confirm; reports from an address no
    admin accepted: Accept. Its page and version show; a connection waiting for its sealed
    credentials, with no accounts and no host, says each."""
    conn = CONNECTION | {"state": "failing", "message": "The bank refused the sign-in."}
    shown(page, confirmedAt=None, newAddress="10.0.0.9", page="https://connector.lan:8443",
          connectorVersion="0.2.0", connections=[conn])  # fmt: skip
    card = page.locator(CARD)
    expect(pill(page)).to_have_text("paired · unlocked")
    expect(card.get_by_role("link", name="https://connector.lan:8443")).to_be_visible()
    expect(card).to_contain_text("version 0.2.0")
    confirm = answered(page, "confirm")
    card.get_by_role("button", name="Confirm").click()
    expect(page.locator('.toast:has-text("Pairing confirmed")')).to_be_visible()
    assert len(confirm) == 1
    accept = answered(page, "accept-address")
    card.get_by_role("button", name="Accept").click()
    expect(page.locator('.toast:has-text("Address accepted")')).to_be_visible()
    assert len(accept) == 1
    row = page.locator(f"{CONNECTIONS} {GRID_ROWS}")
    expect(row).to_contain_text("OFX Direct Connect driver")
    expect(row).to_contain_text("none yet")
    expect(row).to_contain_text("not set")
    expect(row.locator(".pill", has_text="failing")).to_have_attribute(
        "data-tip", "The bank refused the sign-in."
    )
    expect(row.locator(".pill", has_text="sealed")).to_be_visible()
    page.unroute("**/ui/api/settings/connector/*")
    assert page.problems == []


def test_confirm_and_accept_refused_say_why(page):
    shown(page, confirmedAt=None, newAddress="10.0.0.9")
    no = {"code": "refused", "detail": "Not now."}
    answered(page, "confirm", no, 409)
    page.locator(CARD).get_by_role("button", name="Confirm").click()
    expect(page.locator('.toast:has-text("Not now.")')).to_be_visible()
    page.unroute("**/ui/api/settings/connector/confirm")
    answered(page, "accept-address", no, 409)
    page.locator(CARD).get_by_role("button", name="Accept").click()
    expect(page.locator('.toast:has-text("Not now.")').nth(1)).to_be_visible()
    page.unroute("**/ui/api/settings/connector/*")
    page.problems[:] = [p for p in page.problems if not p.startswith("409 for ")]
    assert page.problems == []


def test_each_state_reads_as_its_pill(page):
    """S18.5: silent from its 15 minutes on, locked, a replacement code out beside the paired
    connector, a code out with none paired, or nothing paired."""
    shown(page, silentForSeconds=1260)
    expect(pill(page)).to_contain_text("silent")
    said = msg.text("state.connector-silent", {"silent": 1260})
    expect(pill(page)).to_have_attribute("data-tip", said)
    shown(page, locked=True, lastReportAt=None, pairedAt=None)
    expect(pill(page)).to_contain_text("paired · locked")
    expect(page.locator(CARD)).to_contain_text("Last report")
    expect(page.locator(CARD)).to_contain_text("never")
    # A replacement code out shows beside the paired connector, never in its place (#707).
    shown(page, codeExpiresAt=NOW)
    expect(pill(page)).to_contain_text("paired · unlocked")
    expect(page.locator(CARD)).to_contain_text("aaaa bbbb cccc dddd")
    expect(page.locator(CARD)).to_contain_text("Replacement code")
    expect(page.locator(CARD).locator(".pill", has_text="code out")).to_be_visible()
    expect(page.locator(CARD).get_by_role("button", name="Pair Replacement…")).to_be_visible()
    shown(page, state="pairing", codeExpiresAt=NOW, fingerprint=None)
    expect(pill(page)).to_contain_text("pairing")
    expect(page.locator(CARD).locator(".pill", has_text="code out")).to_be_visible()
    expect(page.locator(CARD).get_by_role("button", name="Unpair…")).to_be_visible()
    shown(page, state="none", fingerprint=None, pairedAt=None, confirmedAt=None)
    expect(pill(page)).to_contain_text("not paired")
    expect(page.locator(CARD)).to_contain_text("No connector paired")
    expect(page.locator(CARD).get_by_role("button", name="Pair…")).to_be_visible()
    expect(page.locator(CARD).get_by_role("button", name="Unpair…")).to_have_count(0)
    assert page.problems == []


def test_unpair_asks_first_then_stops_every_connection(page):
    shown(page)
    sent = answered(page, "unpair")
    page.locator(CARD).get_by_role("button", name="Unpair…").click()
    ask = page.get_by_role("alertdialog")
    expect(ask.locator("#confirm-detail")).to_have_text(
        "Every Connection stops and every account's sync turns off."
    )
    ask.get_by_role("button", name="No").click()
    assert sent == []
    page.locator(CARD).get_by_role("button", name="Unpair…").click()
    ask.get_by_role("button", name="Yes").click()
    expect(
        page.locator('.toast:has-text("Unpaired: every Connection removed and every sync is off")')
    ).to_be_visible()
    assert len(sent) == 1
    page.unroute("**/ui/api/settings/connector/*")
    assert page.problems == []


def test_the_pairing_code_is_shown_and_copied(page):
    """S18.4.1: Pair Replacement… makes a code, shows it with its command and copies it; a
    replacement warns that the paired connector's Connections stop."""
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    shown(page)
    run = "docker compose exec connector moolakata-connector pair mkc1.example"
    answered(page, "pairings", {"code": "mkc1.example", "expiresAt": NOW, "command": run})
    page.locator(CARD).get_by_role("button", name="Pair Replacement…").click()
    dialog = page.locator(".dialog")
    expect(dialog.locator("code").first).to_have_text("mkc1.example")
    expect(dialog).to_contain_text("Pairing replaces the connector paired now")
    dialog.get_by_role("button", name="Copy Code").click()
    expect(page.locator('.toast:has-text("Copied")')).to_be_visible()
    assert page.evaluate("navigator.clipboard.readText()") == "mkc1.example"
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_have_count(0)
    page.unroute("**/ui/api/settings/connector/*")
    # Nothing paired: no warning; a code refused says why, and nothing can be copied.
    shown(page, state="none", fingerprint=None)
    answered(
        page, "pairings", {"code": "link-address-unset", "detail": "No address to put in it."}, 409
    )
    page.locator(CARD).get_by_role("button", name="Pair…").click()
    expect(dialog.locator(".notice.bad")).to_contain_text("No address to put in it.")
    expect(dialog).not_to_contain_text("Pairing replaces")
    expect(dialog.get_by_role("button", name="Copy Code")).to_be_disabled()
    press_in_dialog(page, "Escape")
    expect(dialog).to_have_count(0)
    page.unroute("**/ui/api/settings/connector/*")
    page.problems[:] = [p for p in page.problems if not p.startswith("409 for ")]
    assert page.problems == []


def test_the_address_it_reaches_moolakata_at_is_saved(page):
    page.unroute("**/ui/api/settings/connector")
    visit(page, "/ui/settings/connector")
    field = page.locator("#f-connector-address")
    expect(field).to_be_visible()
    field.fill("https://money.home.lan:8443")
    page.locator(f"{CARD} form button.primary").click()
    expect(page.locator('.toast:has-text("Saved")')).to_be_visible()
    visit(page, "/ui/settings/connector")
    expect(page.locator("#f-connector-address")).to_have_value("https://money.home.lan:8443")
    page.locator("#f-connector-address").fill("")
    page.locator(f"{CARD} form button.primary").click()
    expect(page.locator('.toast:has-text("Saved")').last).to_be_visible()
    assert page.problems == []
