"""Settings › Courier driven in headless Chromium against the seeded dev server (requirements
S19.9, S19.5, S19.8): each state Courier can be in, as the section draws it, with the server's
answers stood in for where a state cannot be made here (a Courier silent, locked, its store
not opening, a code out); Confirm and Unpair; the pairing dialog and its code; the hosts it
reaches; and the address the server reaches it at, saved."""

import copy

import pytest
from browser import GRID_ROWS, press_in_dialog
from devapp import visit
from playwright.sync_api import expect

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_courier")]

CARD = '.card:has(h3:has-text("Courier"))'
HOSTS = '.card:has(h3:text-is("Hosts It Reaches"))'
NOW = "2026-12-28T18:00:00Z"
BASE = {
    "state": "paired", "via": "page", "address": "https://courier:37376",
    "fingerprint": "7a3e 19d0 c4b2 66f1",
    "serverFingerprint": "1111 2222 3333 4444", "courierKey": None, "sealingKey": None,
    "sealingSignature": None, "pinnedAddress": None, "addressMoved": False, "locked": False,
    "wrongKey": False, "lockedAlert": False,
    "pairedAt": NOW, "pairedBy": "Jane Doe", "confirmedAt": NOW, "confirmedBy": "Jane Doe",
    "lastHeardAt": NOW, "silentForSeconds": None, "lastFailure": None, "lastError": None,
    "courierVersion": "1.7.0",
    "codeExpiresAt": None, "jobs": [], "hosts": [], "credentials": [],
}  # fmt: skip


def shown(page, /, **changes) -> None:
    """Settings › Courier drawn from an answer of BASE with `changes`."""
    view = copy.deepcopy(BASE) | changes
    page.unroute("**/ui/api/settings/courier")
    page.route("**/ui/api/settings/courier", lambda route: route.fulfill(json=view))
    visit(page, "/ui/settings/courier")
    expect(page.locator(CARD)).to_be_visible()


def answered(page, what: str, body=None, status: int = 200) -> list[str]:
    """POST /settings/courier/<what> answered as given, its requests counted."""
    sent: list[str] = []

    def answer(route):
        sent.append(route.request.url)
        route.fulfill(status=status, json=body or {})

    page.route(f"**/ui/api/settings/courier/{what}", answer)
    return sent


def pill(page):
    return page.locator(f"{CARD} h3 .pill")


def test_each_state_reads_as_its_pill_with_why_in_its_tooltip(page):
    """S19.8, S19.9: silent from its 15 minutes on, locked as the alert says (its store not
    opening, or still locked after its key), paired and not confirmed, locked until its key,
    paired and unlocked, a code out beside it or with none paired, or nothing paired."""
    shown(page, silentForSeconds=1260)
    expect(pill(page)).to_have_text("silent")
    assert (
        pill(page)
        .get_attribute("data-tip")
        .endswith(": it is stopped, down, or out of this server's reach.")
    )
    shown(page, locked=True, lockedAlert=True, wrongKey=True)
    expect(pill(page)).to_have_text("locked")
    assert (
        pill(page)
        .get_attribute("data-tip")
        .startswith("Its store did not open with the key this server holds")
    )
    shown(page, locked=True, lockedAlert=True)
    expect(pill(page)).to_have_attribute(
        "data-tip", "It is still locked after this server handed it its key."
    )
    shown(page, locked=True)
    expect(pill(page)).to_have_text("locked")
    expect(pill(page)).to_have_attribute(
        "data-tip", "This server hands it its key within a minute."
    )
    shown(page, confirmedAt=None, confirmedBy=None)
    expect(pill(page)).to_have_text("not confirmed")
    expect(page.locator(CARD)).to_contain_text("Fingerprints not compared yet")
    # Paired and unlocked: its version; never heard from, with why.
    shown(page, lastHeardAt=None, lastFailure="unreachable")
    expect(pill(page)).to_have_text("paired · unlocked")
    card = page.locator(CARD)
    expect(card).to_contain_text("version 1.7.0")
    expect(card.locator('[data-help="version-other"]')).to_have_count(0)
    heard = card.locator(".list-item", has_text="Last heard from")
    expect(heard).to_contain_text("never")
    expect(heard.locator(".pill")).to_have_text("unreachable")
    expect(card.locator(".list-item", has_text="Confirmed")).to_contain_text("by Jane Doe")
    # Of another release (S19.5.4): the notice names both and which to update, and the last
    # call's pill says so, its words in the tooltip.
    other = {"code": "courier-version-other", "values": {}, "parts": ["Courier not reached"]}
    shown(page, lastFailure="version-other", lastError=other)
    expect(page.locator(f'{CARD} [data-help="version-other"]')).to_have_text("Courier not reached")
    heard = page.locator(CARD).locator(".list-item", has_text="Last heard from")
    expect(heard.locator(".pill")).to_have_text("another release")
    # A replacement code out shows beside the paired Courier, never in its place.
    shown(page, codeExpiresAt=NOW)
    code = page.locator(CARD).locator(".list-item", has_text="Replacement code").locator(".pill")
    expect(code).to_have_text("code out")
    assert code.get_attribute("data-tip").endswith(
        ": pairing with it replaces this Courier, and Unpair withdraws it."
    )
    expect(page.locator(CARD).get_by_role("button", name="Pair Replacement…")).to_be_visible()
    shown(page, state="pairing", codeExpiresAt=NOW, fingerprint=None, confirmedAt=None)
    expect(pill(page)).to_have_text("pairing")
    out = page.locator(CARD).locator(".pill", has_text="code out")
    assert out.get_attribute("data-tip").endswith(
        ": give it to Courier on its page, then compare the fingerprint both sides show."
    )
    expect(page.locator(CARD).get_by_role("button", name="Unpair…")).to_be_visible()
    # Beside this server: the code left in the folder the two share (S19.5.2).
    shown(page, state="pairing", via="folder", codeExpiresAt=NOW, fingerprint=None,
          confirmedAt=None)  # fmt: skip
    out = page.locator(CARD).locator(".pill", has_text="code out")
    expect(out).to_have_attribute(
        "data-tip", "Left for the Courier beside this server, which pairs with it once it runs."
    )
    # Paired beside it, confirmed here: when, and both fingerprints, with no Confirm.
    shown(page, via="folder", confirmedBy="System")
    card = page.locator(CARD)
    expect(card.locator(".list-item", has_text="Paired")).to_be_visible()
    expect(card.locator(".list-item", has_text="This server")).to_contain_text(
        "1111 2222 3333 4444"
    )
    expect(card.locator(".list-item", has_text="Confirmed")).to_have_count(0)
    shown(page, via="folder", confirmedAt=None, confirmedBy=None, locked=True)
    expect(pill(page)).to_have_attribute(
        "data-tip", "Paired beside this server: it is handed its store key within a minute."
    )
    expect(page.locator(CARD)).not_to_contain_text("Fingerprints not compared yet")
    shown(page, state="none", via=None, fingerprint=None, pairedAt=None, confirmedAt=None)
    expect(pill(page)).to_have_text("not paired")
    expect(page.locator(CARD)).to_contain_text("No Courier paired")
    expect(page.locator(CARD)).to_contain_text("1111 2222 3333 4444")
    expect(page.locator(CARD).get_by_role("button", name="Pair…")).to_be_visible()
    expect(page.locator(CARD).get_by_role("button", name="Unpair…")).to_have_count(0)
    assert page.problems == []


@pytest.mark.parametrize(
    ("code", "text", "words", "why"),
    [
        (
            "unreachable",
            None,
            "unreachable",
            "Nothing answers at https://courier:37376: check that Courier runs, and that it"
            " listens at that address. It is tried again within a minute.",
        ),
        (
            "not-moolakata-courier",
            None,
            "invalid",
            "Not Courier: the service at https://courier:37376 does not answer as Courier. Check"
            " the address.",
        ),
        (
            "certificate-mismatch",
            None,
            "invalid",
            "Another certificate: the service at Courier’s address shows another certificate than"
            " the one paired. Unpair it, and pair the Courier there again.",
        ),
        ("answer-unsigned", None, "invalid", None),
        ("answer-invalid", None, "invalid", None),
        (
            "store-missing",
            "Courier has no store: pair it again.",
            "refused",
            "Courier refused the last call: Courier has no store: pair it again. It is tried"
            " again within a minute.",
        ),
        (
            "store-missing",
            None,
            "refused",
            "Courier refused the last call: store-missing. It is tried again within a minute.",
        ),
    ],
)
def test_a_pairing_that_cannot_reach_courier_shows_why_until_it_answers(
    page, code, text, words, why
):
    """S19.9: while a pairing (or a paired Courier's status) cannot reach Courier, its last
    error shows as one of three pills beside it: unreachable, invalid (which one and what to do
    in its tooltip) or refused (Courier's own words in its tooltip); none shows once Courier
    answers."""
    pairing = {"state": "pairing", "via": "folder", "codeExpiresAt": NOW, "fingerprint": None,
               "confirmedAt": None}  # fmt: skip
    shown(page, **pairing, lastFailure=code, lastError=text)
    expect(pill(page)).to_have_text("pairing")
    row = page.locator(CARD).locator(".list-item", has_text="Courier").first
    error = row.locator(".pill")
    expect(error).to_have_text(words)
    assert len(words.split()) <= 2
    tip = error.get_attribute("data-tip")
    assert tip and (why is None or tip == why), tip
    assert row.get_attribute("data-help") == "courier-error"
    shown(page, **pairing)
    expect(page.locator(CARD).locator(".list-item", has_text="Courier")).to_have_count(0)
    shown(page, lastFailure=code, lastError=text)
    heard = page.locator(CARD).locator(".list-item", has_text="Last heard from").locator(".pill")
    expect(heard).to_have_text(words)
    expect(heard).to_have_attribute("data-tip", tip)
    assert page.problems == []


def test_a_public_address_changed_since_the_pairing_shows_the_one_pinned_and_what_follows(page):
    """S19.7.3.2: while the public URL is another than the pairing carried, Links pinned to
    shows that one, and a pill: pairing again beside this server, needs code on its own; none
    while they agree."""
    shown(page, pinnedAddress="https://money.home.lan")
    expect(page.locator(CARD).locator(".list-item", has_text="Links pinned to")).to_have_count(0)
    for via, words, tone in (("folder", "pairing again", "info"), ("page", "needs code", "warn")):
        shown(page, via=via, pinnedAddress="https://money.home.lan", addressMoved=True)
        row = page.locator(CARD).locator(".list-item", has_text="Links pinned to")
        expect(row).to_contain_text("https://money.home.lan")
        assert row.get_attribute("data-help") == "courier-address-moved"
        expect(row.locator(".pill")).to_have_text(words)
        expect(row.locator(".pill")).to_have_class(f"pill {tone}")
        assert (
            row.locator(".pill")
            .get_attribute("data-tip")
            .startswith("The public address changed: ")
        )
    shown(page, via="page", pinnedAddress=None, addressMoved=True)
    row = page.locator(CARD).locator(".list-item", has_text="Links pinned to")
    expect(row).to_contain_text("none")
    assert page.problems == []


def test_the_hosts_it_reaches_name_their_section_and_last_call(page):
    shown(page)
    expect(page.locator(HOSTS)).to_contain_text("No hosts yet")
    hosts = [
        {"host": "smtp.fastmail.com:587", "what": "Email (SMTP)", "section": "email",
         "lastAt": NOW, "outcome": "ok"},
        {"host": "api.tiingo.com", "what": "Tiingo", "section": "prices", "lastAt": None,
         "outcome": None},
    ]  # fmt: skip
    shown(page, hosts=hosts)
    rows = page.locator(f"{HOSTS} {GRID_ROWS}")
    expect(rows).to_have_count(2)
    smtp = rows.filter(has_text="smtp.fastmail.com:587")
    expect(smtp).to_contain_text("Email (SMTP)")
    expect(smtp).to_contain_text("ok")
    expect(smtp.get_by_role("link", name="email")).to_have_attribute("href", "/ui/settings/email")
    expect(rows.filter(has_text="api.tiingo.com")).to_contain_text("none yet")
    assert page.problems == []


def test_confirm_says_it_is_done_or_why_not(page):
    """S19.5.2: fingerprints compared, Confirm; Courier refusing it says why."""
    shown(page, confirmedAt=None, confirmedBy=None)
    sent = answered(page, "confirm")
    page.locator(CARD).get_by_role("button", name="Confirm").click()
    expect(
        page.locator('.toast:has-text("Pairing confirmed: Courier made its store")')
    ).to_be_visible()
    assert len(sent) == 1
    page.unroute("**/ui/api/settings/courier/confirm")
    no = {
        "code": "store-missing",
        "detail": "Store not opened: Courier has no store (pair it again)",
    }
    answered(page, "confirm", no, 502)
    page.locator(CARD).get_by_role("button", name="Confirm").click()
    words = no["detail"]
    expect(page.locator(f'.toast:has-text("{words}")')).to_be_visible()
    page.unroute("**/ui/api/settings/courier/*")
    page.problems[:] = [p for p in page.problems if not p.startswith("502 for ")]
    assert page.problems == []


@pytest.mark.parametrize("state", ["paired", "pairing"])
def test_unpair_asks_first_then_tells_courier_to_delete_its_store(page, state):
    shown(page, state=state)
    sent = answered(page, "unpair")
    page.locator(CARD).get_by_role("button", name="Unpair…").click()
    ask = page.get_by_role("alertdialog")
    expect(ask.locator("#confirm-detail")).to_have_text(
        "Courier deletes its store, and every credential it kept is typed again for the next one."
    )
    ask.get_by_role("button", name="No").click()
    assert sent == []
    page.locator(CARD).get_by_role("button", name="Unpair…").click()
    ask.get_by_role("button", name="Yes").click()
    words = "Unpaired: Courier deletes its store, and every credential it kept is typed again"
    expect(page.locator(f'.toast:has-text("{words}")')).to_be_visible()
    assert len(sent) == 1
    page.unroute("**/ui/api/settings/courier/*")
    assert page.problems == []


def test_the_pairing_code_is_shown_for_couriers_page_and_copied(page):
    """S19.5.1, S19.5.2: Pair Replacement… makes a code, shows it for Courier's page and
    copies it; a replacement warns that the Courier paired now is replaced."""
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    shown(page)
    answered(page, "pairings", {"code": "mkc1.example", "expiresAt": NOW, "via": "page"})
    page.locator(CARD).get_by_role("button", name="Pair Replacement…").click()
    dialog = page.locator(".dialog")
    expect(dialog.locator("code").first).to_have_text("mkc1.example")
    expect(dialog).to_contain_text("Pairing replaces the Courier paired now")
    dialog.get_by_role("button", name="Copy Code").click()
    expect(page.locator('.toast:has-text("Copied")')).to_be_visible()
    assert page.evaluate("navigator.clipboard.readText()") == "mkc1.example"
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_have_count(0)
    page.unroute("**/ui/api/settings/courier/*")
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
    page.unroute("**/ui/api/settings/courier/*")
    page.problems[:] = [p for p in page.problems if not p.startswith("409 for ")]
    assert page.problems == []


def test_a_code_left_for_the_courier_beside_this_server_is_never_shown(page):
    """S19.5.2: with the folder the two share, Pair leaves the code there: the dialog says so,
    shows no code and offers none to copy."""
    shown(page, state="none", via=None, fingerprint=None)
    answered(page, "pairings", {"code": None, "expiresAt": NOW, "via": "folder"})
    page.locator(CARD).get_by_role("button", name="Pair…").click()
    dialog = page.locator(".dialog")
    expect(dialog).to_contain_text("Left for the Courier beside this server")
    expect(dialog.locator("code")).to_have_count(0)
    expect(dialog.get_by_role("button", name="Copy Code")).to_have_count(0)
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_have_count(0)
    page.unroute("**/ui/api/settings/courier/*")
    assert page.problems == []


def test_the_address_the_server_reaches_courier_at_is_saved(page):
    page.unroute("**/ui/api/settings/courier")
    visit(page, "/ui/settings/courier")
    field = page.locator("#f-courier-address")
    expect(field).to_be_visible()
    field.fill("https://courier.home.lan:37376")
    page.locator(f"{CARD} form button.primary").click()
    expect(page.locator('.toast:has-text("Saved")')).to_be_visible()
    visit(page, "/ui/settings/courier")
    expect(page.locator("#f-courier-address")).to_have_value("https://courier.home.lan:37376")
    page.locator("#f-courier-address").fill("")
    page.locator(f"{CARD} form button.primary").click()
    expect(page.locator('.toast:has-text("Saved")').last).to_be_visible()
    visit(page, "/ui/settings/courier")
    expect(page.locator("#f-courier-address")).to_have_value("")
    assert page.problems == []
