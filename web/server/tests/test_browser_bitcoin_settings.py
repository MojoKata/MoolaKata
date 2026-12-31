"""Settings › Bitcoin in headless Chromium (requirements S16.7): no wallet is read
until an admin saves the section, so its first Save writes the source even at the suggested
default, and until then the section says it isn't saved. A server of its own, with no wallet,
so nothing is ever read from an explorer."""

import pytest
from browser import (
    PASSWORD,
    RESET_RETRIES,
    SAVED_TOAST,
    choose,
    client,
    made,
    open_page,
    save,
    stop,
    unlocked,
    value_of,
    wait,
)

from moolakata import words as msg

pytestmark = pytest.mark.browser

FORM = 'form.card:has(h3:text-is("Bitcoin"))'
UNSAVED = "text=Not saved yet"


def test_the_first_save_writes_the_source_and_a_saved_section_saves_nothing(tmp_path, browser):
    base, proc = unlocked(tmp_path)
    try:
        c = client(base)
        made(
            c.post(
                "/ui/api/welcome/admin",
                json={"password": PASSWORD, "email": "admin@home.lan", "displayName": "Admin",
                      "sex": "female"},
            )
        )  # fmt: skip
        page, problems = open_page(browser, base + "/ui/")
        r = page.request.post(
            base + "/ui/api/session",
            data={"login": "admin", "password": PASSWORD},
            headers={"Origin": base},
            max_retries=RESET_RETRIES,
        )
        assert r.ok, r.text()

        def settings() -> dict:
            return c.get("/ui/api/settings").json()

        def save_untouched() -> None:
            page.click(f"{FORM} button.primary:enabled")
            wait(page, SAVED_TOAST, problems)
            page.locator(SAVED_TOAST).first.wait_for(state="detached", timeout=30_000)

        # Untouched, at the suggested mempool.space: the source alone is written.
        before = settings()
        page.goto(base + "/ui/settings/bitcoin")
        wait(page, UNSAVED, problems)
        save_untouched()
        after = settings()
        assert set(after["records"]) - set(before["records"]) == {"bitcoinSource"}
        assert after["values"] == before["values"], "written at the value it stood at"
        # Saved, with no Courier paired: no wallet is read, and the section says so (S19.10.3).
        wait(page, f'{FORM} .notice.attention:has-text("Waiting for Courier")', problems)
        assert page.locator(UNSAVED).count() == 0

        # Saved, then saved untouched again: nothing changes.
        save_untouched()
        assert settings() == after

        # Back to unsaved, then Blockstream picked: a URL alone would leave the source at its
        # default, and the source is written all the same.
        ref = after["records"]["bitcoinSource"]
        made(save(c, [{"op": "delete", "entity": "Setng", "id": ref["id"],
                       "version": ref["version"]}]))  # fmt: skip
        page.reload()
        wait(page, UNSAVED, problems)
        choose(page.get_by_label("Explorer or node"), None, "blockstream")
        save_untouched()
        got = settings()
        assert "bitcoinSource" in got["records"] and got["values"]["bitcoinSource"] == "esplora"
        assert got["values"]["bitcoinEsploraUrl"] == "https://blockstream.info/api"
        assert problems == []
        page.close()
    finally:
        stop(proc)


# Each own node, as its form is filled: the field set (by its id), and what the first Save
# must write.
OWN_NODES = [
    ("esplora", "#f-esplora-url", "http://192.168.1.20:3000/api",
     {"bitcoinSource": "esplora", "bitcoinEsploraUrl": "http://192.168.1.20:3000/api"}),
    ("electrum", "#f-node-host", "192.168.1.20",
     {"bitcoinSource": "electrum", "bitcoinNodeHost": "192.168.1.20"}),
    ("bitcoinNode", "#f-node-host", "192.168.1.21",
     {"bitcoinSource": "bitcoinNode", "bitcoinNodeHost": "192.168.1.21"}),
]  # fmt: skip


def test_the_first_save_of_an_own_node_writes_its_source_and_address(tmp_path, browser):
    """Across the sources: whichever own node is chosen, the section's first Save
    writes the source with its address, and the section stops saying it isn't saved."""
    base, proc = unlocked(tmp_path)
    try:
        c = client(base)
        made(
            c.post(
                "/ui/api/welcome/admin",
                json={"password": PASSWORD, "email": "admin@home.lan", "displayName": "Admin",
                      "sex": "female"},
            )
        )  # fmt: skip
        page, problems = open_page(browser, base + "/ui/")
        r = page.request.post(
            base + "/ui/api/session",
            data={"login": "admin", "password": PASSWORD},
            headers={"Origin": base},
            max_retries=RESET_RETRIES,
        )
        assert r.ok, r.text()
        for node, field, value, want in OWN_NODES:
            got = c.get("/ui/api/settings").json()
            if "bitcoinSource" in got["records"]:
                ref = got["records"]["bitcoinSource"]
                made(save(c, [{"op": "delete", "entity": "Setng", "id": ref["id"],
                               "version": ref["version"]}]))  # fmt: skip
            page.goto(base + "/ui/settings/bitcoin")
            wait(page, UNSAVED, problems)
            choose(page.get_by_label("Explorer or node"), None, node)
            page.locator(f"{FORM} {field}").fill(value)
            page.click(f"{FORM} button.primary:enabled")
            wait(page, SAVED_TOAST, problems)
            page.locator(SAVED_TOAST).first.wait_for(state="detached", timeout=30_000)
            values = c.get("/ui/api/settings").json()["values"]
            assert {k: values[k] for k in want} == want, node
            assert page.locator(UNSAVED).count() == 0, node
        assert problems == []
        page.close()
    finally:
        stop(proc)


def test_an_own_esplora_left_blank_is_refused_not_read_as_the_public_one(tmp_path, browser):
    """Choosing an own Esplora keeps the choice and shows its address field (it snapped back to
    mempool.space while the address was the public one's); left blank, Save refuses it at the
    field, since a blank would be read as the public default, and nothing is sent. Another
    choice clears the refusal."""
    base, proc = unlocked(tmp_path)
    try:
        c = client(base)
        made(
            c.post(
                "/ui/api/welcome/admin",
                json={"password": PASSWORD, "email": "admin@home.lan", "displayName": "Admin",
                      "sex": "female"},
            )
        )  # fmt: skip
        page, problems = open_page(browser, base + "/ui/")
        r = page.request.post(
            base + "/ui/api/session",
            data={"login": "admin", "password": PASSWORD},
            headers={"Origin": base},
            max_retries=RESET_RETRIES,
        )
        assert r.ok, r.text()
        page.goto(base + "/ui/settings/bitcoin")
        wait(page, UNSAVED, problems)
        choice = page.get_by_label("Explorer or node")
        choose(choice, None, "esplora")
        assert value_of(choice) == "esplora"
        page.locator(f"{FORM} #f-esplora-url").wait_for()
        # Nothing is said while it is being filled; Save is when a blank is refused.
        assert page.locator(f'{FORM} :text("{msg.text("esplora-url-required")}")').count() == 0
        page.click(f"{FORM} button.primary:enabled")
        wait(page, f'{FORM} .err:has-text("{msg.text("esplora-url-required")}")', problems)
        assert "bitcoinSource" not in c.get("/ui/api/settings").json()["records"]
        choose(choice, None, "blockstream")
        assert page.locator(f'{FORM} :text("{msg.text("esplora-url-required")}")').count() == 0
        page.click(f"{FORM} button.primary:enabled")
        wait(page, SAVED_TOAST, problems)
        page.locator(SAVED_TOAST).first.wait_for(state="detached", timeout=30_000)
        values = c.get("/ui/api/settings").json()["values"]
        assert values["bitcoinEsploraUrl"] == "https://blockstream.info/api"
        assert problems == []
        page.close()
    finally:
        stop(proc)
