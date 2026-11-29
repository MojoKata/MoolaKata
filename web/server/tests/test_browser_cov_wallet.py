"""A self-custody wallet's Settings in headless Chromium (requirements S1.6.1, S1.6.3): its keys
listed by kind, a descriptor as a descriptor with its addresses (a multisig "k of n"), the
addresses watched by chain, and the secrets the keys box clears before anything is sent."""

import pytest
from browser import made, signed_in
from edits import make, saved, wallet
from playwright.sync_api import expect
from test_descriptors import TR_XPUB, as_xpub
from test_wallets import XPUB, ZPUB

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
