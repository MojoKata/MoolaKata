"""A self-custody wallet's Settings in headless Chromium (requirements S1.6.1, S1.6.3): its keys
listed by kind, a descriptor as a descriptor with its addresses (a multisig "k of n"), the
addresses watched by chain, the secrets the keys box clears before anything is sent, Check Now
in each of its answers, and a wallet that fails to load."""

import pytest
from browser import grid_cell, grid_named, grid_rows, made, pass_on, signed_in, wait
from edits import make, saved, wallet
from playwright.sync_api import expect
from test_descriptors import TR_XPUB, as_xpub
from test_wallets import HEX, WIF, XPRV, XPUB, ZPUB

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_wallet")]

CARD = '.card:has(h3:text-is("Keys and Addresses"))'
X = as_xpub(ZPUB)
SINGLE = f"wpkh([73c5da0a/86'/0'/0']{TR_XPUB}/<0;1>/*)"
MULTI = f"wsh(sortedmulti(2,[aaaaaaaa/48'/0'/0'/2']{X}/<0;1>/*,{TR_XPUB}/<0;1>/*,{XPUB}/<0;1>/*))"
ADDRESS = "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"


def a_wallet(h, name: str, text: str | None = None) -> dict:
    w = made(make(h.c, "Acct", name=name, type="crypto-wallet"))
    if text:
        saved(wallet(h.c, w["id"], text))
    return w


def labels(page) -> list[str]:
    return page.locator(f"{CARD} .list-item .small.dim").all_inner_texts()


def test_each_key_is_listed_as_its_kind_a_descriptor_with_its_signers(browser, household):
    """S1.6.1.4: an extended key, a single-key descriptor, a multisig descriptor and an address
    each say what they are; a descriptor counts the addresses it derives, a multisig how many
    of its keys sign."""
    h = household
    w = a_wallet(h, "Cov kinds", "\n".join([ZPUB, SINGLE, MULTI, ADDRESS]))
    page, problems = signed_in(browser, h, f"/ui/accounts/{w['id']}/settings", CARD)
    expect(page.locator(f"{CARD} .list-item")).to_have_count(4)
    assert sorted(got := labels(page)) == [
        "Address · script (3…)",
        "Descriptor · 2 of 3 · segwit script (bc1q…) · 40 addresses",
        "Descriptor · native segwit (bc1q…) · 40 addresses",
        "Extended public key · native segwit (bc1q…) · 40 addresses",
    ], got
    assert problems == []
    page.close()


def test_the_keys_box_clears_each_kind_of_secret_before_anything_is_sent(browser, household):
    """S1.6.3: twelve words (any one mistyped, the first too, numbered or not), 64 hex digits, an
    extended private key or a WIF key is cleared from the box at once with its refusal at the
    field; public text clears the refusal. Nothing is sent."""
    h = household
    w = a_wallet(h, "Cov secrets")
    page, problems = signed_in(browser, h, f"/ui/accounts/{w['id']}/settings", CARD)
    sent = []
    page.on("request", lambda r: r.method != "GET" and sent.append(r.url))
    box = page.locator("#f-wallet-keys")
    err = page.locator("#f-wallet-keys-err")
    words = ("abandon " * 5) + "abandxn9 " + ("abandon " * 5) + "about"
    numbered = " ".join(f"{i}. abandon" for i in range(1, 12)) + " 12. about"
    first_mistyped = "abandxn9 " + ("abandon " * 10) + "about"
    cases = [
        (words, "seed phrase"),
        (numbered, "seed phrase"),
        (first_mistyped, "seed phrase"),
        (HEX, "private key (64 hex digits)"),
        (f"wpkh({XPRV}/0/*)", "extended private key"),
        (WIF, "private key (WIF)"),
    ]
    for text, what in cases:
        box.fill(text)
        expect(err).to_have_text(
            f"That looks like a {what}, which this server never accepts. Nothing was saved: "
            "enter an extended public key (xpub, ypub or zpub), a public descriptor or "
            "addresses instead."
        )
        expect(box).to_have_value("")
    # Words broken by other text, twice over, are no phrase.
    box.fill("abandon abandon 1x2 bc1q9 about abandon zz9 about")
    expect(err).to_have_count(0)
    box.fill(ADDRESS)
    expect(box).to_have_value(ADDRESS)
    assert sent == []
    assert problems == []
    page.close()


def test_a_wallet_without_keys_cant_be_checked_and_its_addresses_list_by_chain(browser, household):
    """S1.6.1.2: no key yet, Check Now is off and says why; with a key and an address typed,
    the addresses watched list receive and change by index and the typed one as typed, and
    Check Now with no explorer saved says so at the card."""
    h = household
    w = a_wallet(h, "Cov chains")
    page, problems = signed_in(browser, h, f"/ui/accounts/{w['id']}/settings", CARD)
    card = page.locator(CARD)
    check = card.get_by_role("button", name="Check Now")
    expect(check).to_have_attribute("aria-disabled", "true")
    expect(check).to_have_attribute("data-tip", "Give it a key or an address first")
    # No Courier is paired here: no wallet is read, and the card says so (S19.10.3).
    expect(card.locator("p.small.dim")).to_have_text(
        "0 addresses watched, 0 used: waiting for Courier"
    )
    saved(wallet(h.c, w["id"], f"{ZPUB}\n{ADDRESS}"))
    page.reload()
    wait(page, f"{CARD} details", problems)
    expect(check).to_have_attribute(
        "data-tip", "Waiting for Courier: an admin pairs it in Settings › Courier."
    )

    def first_used(route):
        v = pass_on(route).json()
        v["addresses"][0]["used"] = True
        v["waitsForCourier"] = False
        route.fulfill(json=v)

    # The first address as the explorer found it used, through a Courier the test stands in
    # for: nothing is read here.
    page.route("**/ui/api/accounts/*/wallet", first_used)
    page.reload()
    wait(page, f"{CARD} details", problems)
    card.locator("details summary").click()
    rows = grid_rows(grid_named(card, "Addresses watched"))
    chains = [grid_cell(rows.nth(i), 1).inner_text() for i in range(rows.count())]
    assert {"receive 0", "change 0", "typed"} <= set(chains), chains
    expect(card.locator("details .pill", has_text="used")).to_have_count(1)
    check.click()
    expect(card.locator(".notice.bad[role=alert]")).to_be_visible()
    problems[:] = [p for p in problems if "/wallet/sync" not in p]
    assert problems == []
    page.close()


def test_check_now_says_what_it_recorded(browser, household):
    """S1.6.4: one transaction, several, or nothing new, each in its own words; a closed
    wallet's check says how many it left out as dated after it closed (S1.2)."""
    h = household
    w = a_wallet(h, "Cov checked wallet", ZPUB)
    page, problems = signed_in(browser, h, "/ui/", "main")

    def read_through_courier(route):
        route.fulfill(json=pass_on(route).json() | {"waitsForCourier": False})

    page.route("**/ui/api/accounts/*/wallet", read_through_courier)
    page.goto(h.base + f"/ui/accounts/{w['id']}/settings")
    wait(page, CARD, problems)
    answers = [{"recorded": 1, "afterClosing": 0}, {"recorded": 3, "afterClosing": 0},
               {"recorded": 0, "afterClosing": 0}, {"recorded": 1, "afterClosing": 2},
               {"recorded": 0, "afterClosing": 1}]  # fmt: skip
    page.route("**/wallet/sync", lambda route: route.fulfill(json=answers.pop(0)))
    check = page.locator(CARD).get_by_role("button", name="Check Now")
    for words in ("1 transaction recorded", "3 transactions recorded", "Checked: nothing new",
                  "1 transaction recorded · 2 dated after it closed left out",
                  "Checked: nothing new · 1 dated after it closed left out"):  # fmt: skip
        check.click()
        expect(page.locator(f'.toast:has-text("{words}")')).to_be_visible()
    assert problems == []
    # The wallet read through the stand-in may still be on its way: let it go first.
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_a_wallet_failing_to_load_says_so(browser, household):
    h = household
    w = a_wallet(h, "Cov failing", ZPUB)
    page, problems = signed_in(browser, h, f"/ui/accounts/{w['id']}/settings", CARD)
    page.route(
        "**/ui/api/accounts/*/wallet",
        lambda route: route.fulfill(status=500, json={"code": "error", "detail": "Broken here."}),
    )
    page.reload()
    wait(page, 'main .notice.bad:has-text("Broken here.")', problems)
    problems[:] = [p for p in problems if not p.startswith("500 for ")]
    assert problems == []
    page.close()
