"""One smoke test drives a running server in headless Chromium (requirements S17.5)."""

import httpx
import pytest
from browser import RESET_RETRIES, choose, open_page, start, stop, unlocked

from moolakata.dev.waits import until
from moolakata.keys import phrase

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def running(tmp_path_factory):
    base, proc = unlocked(tmp_path_factory.mktemp("smoke"))
    yield base
    stop(proc)


def test_app_loads_under_its_csp(running, browser):
    page, problems = open_page(browser, running + "/ui/")
    page.wait_for_selector("#app > *")
    assert problems == []
    page.close()


def test_demo_runs_in_its_sandbox(running, browser):
    page, problems = open_page(browser, running + "/demo#/dashboard")
    until(page, "typeof window.MOCK_INDEX === 'object'")
    assert problems == []
    page.close()


def test_a_server_with_no_price_source_says_so_in_its_header(running, browser):
    """S4.2.3, S12.5: a new server enables no source (R3.5); the header reads No price source,
    its tip saying where one is added, and for an admin it links to Settings › Prices."""
    page, problems = open_page(browser, running + "/ui/")
    r = page.request.post(
        running + "/ui/api/welcome/admin",
        data={"displayName": "Pat Tester", "sex": "female", "email": "pat@home.lan",
              "password": "a long admin passphrase"},
        headers={"Origin": running},
        max_retries=RESET_RETRIES,
    )  # fmt: skip
    assert r.ok, r.text()
    page.goto(running + "/ui/")
    status = page.locator(".price-status")
    link = status.get_by_role("link", name="No price source")
    link.wait_for(timeout=30000)
    assert status.get_attribute("data-tip") == "An admin adds one in Settings › Prices"
    link.click()
    page.get_by_text("No sources yet").wait_for()
    assert problems == []
    page.close()


def test_the_welcome_makes_the_key_and_the_first_admin(tmp_path, browser):
    """A new server, no keyring: the welcome in the browser shows a phrase, takes three of its
    words back, and sets up the first admin; last, the price sources that need no key, each
    off until turned on, and the admin lands on the Dashboard (S12.14.1, S10.1.2, R3.5)."""
    import re

    base, proc, _ = start(tmp_path, keyed=False)
    try:
        page, problems = open_page(browser, base + "/ui/")
        page.get_by_role("button", name="Show My Recovery Phrase").click()
        page.locator("ol.phrase").wait_for()
        words = page.locator("ol.phrase li").all_inner_texts()
        assert len(words) == 12 and phrase.from_words(words)
        page.check("#f-phrase-written")
        page.get_by_role("button", name="Continue", exact=True).click()
        page.get_by_role("button", name="Make Key").wait_for()
        asked = [
            int(re.search(r"\d+", label).group())
            for label in page.locator("label").all_inner_texts()
            if label.startswith("Word")
        ]
        for n in asked:
            page.locator(f"#x-word-{n}").fill(words[n - 1][:4])
        page.get_by_role("button", name="Make Key").click()
        page.get_by_text("Set Up the Admin Account").wait_for(timeout=60000)
        assert httpx.get(base + "/healthz").status_code == 200
        page.locator("#f-your-name").fill("Pat Tester")
        choose(page.locator(".picker"), None, "female")
        page.locator("#f-email-address").fill("pat@home.lan")
        page.locator("#f-password").fill("a long admin passphrase")
        page.get_by_role("button", name="Save and Continue").click()
        page.get_by_role("heading", name="Price Sources").wait_for(timeout=30000)
        cboe, coinbase = (page.get_by_role("switch", name=n) for n in ("CBOE delayed quotes",
                                                                       "Coinbase"))  # fmt: skip
        assert [cboe.get_attribute("aria-checked"), coinbase.get_attribute("aria-checked")] == [
            "false", "false"]  # fmt: skip
        page.get_by_text("api.exchange.coinbase.com").wait_for()
        coinbase.click()
        page.get_by_role("button", name="Continue").click()
        page.get_by_role("heading", name="Dashboard").first.wait_for(timeout=30000)
        view = page.evaluate("fetch('/ui/api/price-sources').then((r) => r.json())")
        added = view["sources"]
        assert [(s["name"], s["enabled"]) for s in added] == [("coinbase", True)]
        assert problems == []
        page.close()
    finally:
        stop(proc)


def test_rotate_restarts_the_server_and_it_opens_with_the_new_phrase(tmp_path, browser):
    """S15.7.1, S15.7.2: Rotate in Settings › Key Storage shows a new phrase and takes three
    of its words back; the server restarts itself, in the same process, locked; the new
    phrase unlocks it, re-encrypting first, and the old one no longer does."""
    import re

    base, proc, key = start(tmp_path, keyed=True)
    try:
        old = " ".join(phrase.to_words(key))
        # An unlock opens the store and brings it up to date: as long as `unlocked` waits for one.
        r = httpx.post(
            base + "/ui/api/unlock", json={"phrase": old}, headers={"Origin": base}, timeout=60
        )
        assert r.status_code == 200, r.text
        page, problems = open_page(browser, base + "/ui/")
        r = page.request.post(
            base + "/ui/api/welcome/admin",
            data={
                "displayName": "Pat Tester",
                "sex": "female",
                "email": "pat@home.lan",
                "password": "a long admin passphrase",
            },
            headers={"Origin": base},
            max_retries=RESET_RETRIES,
        )
        assert r.ok, r.text()
        page.goto(base + "/ui/settings/keys")
        page.get_by_role("button", name="Rotate", exact=True).click()
        page.get_by_label("Current recovery phrase").fill(old)
        page.get_by_role("button", name="Show New Phrase").click()
        page.locator(".dialog ol.phrase").wait_for()
        words = page.locator(".dialog ol.phrase li").all_inner_texts()
        assert len(words) == 12
        page.check("#f-phrase-written")
        page.get_by_role("button", name="Continue", exact=True).click()
        page.get_by_role("button", name="Rotate and Restart").wait_for()
        asked = [
            int(re.search(r"\d+", label).group())
            for label in page.locator(".dialog label").all_inner_texts()
            if label.startswith("Word")
        ]
        for n in asked:
            page.get_by_label(f"Word {n}", exact=True).fill(words[n - 1][:4])
        page.get_by_role("button", name="Rotate and Restart").click()
        page.get_by_text("The Server Is Locked").wait_for(timeout=60000)
        assert proc.poll() is None, "the same process, started again"
        page.locator("#f-recovery-phrase").fill(old)
        page.get_by_role("button", name="Unlock").click()
        # Refused at the phrase field, outlined, by its code (S15.4, S17.3.11).
        at = page.locator(".field:has(#f-recovery-phrase)")
        at.locator('.err[data-code="phrase-wrong"]').wait_for()
        assert at.locator("#f-recovery-phrase").get_attribute("aria-invalid") == "true"
        page.locator("#f-recovery-phrase").fill(" ".join(words))
        page.get_by_role("button", name="Unlock").click()
        page.get_by_role("heading", name="Key Storage", exact=True).wait_for(timeout=60000)
        assert httpx.get(base + "/healthz").status_code == 200
        page.get_by_text("with a rotation").wait_for()
        # The wrong phrase above answered 403, as it should.
        assert [p for p in problems if "403" not in p] == []
        page.close()
    finally:
        stop(proc)
