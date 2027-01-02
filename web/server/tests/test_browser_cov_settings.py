"""Settings (requirements S16), in headless Chromium, as the household's admin: each change is
put back after it, so the household the other browser tests share is as it was. Sign-up's
domains and the network's ranges; price sources added, keyed, switched and removed; tax-table
figures corrected, refused and put back; documents read again; email's test and its queue;
backups made, their copies and time; key storage's test, Verify Key, Rotate and Re-encrypt
refused or cancelled, a copy's removal refused, and the states only a host makes (previous
keys, a re-encryption's report, a restore's); the rotation reminder; each section failed."""

import datetime as dt
import re

import pytest
from browser import GRID_ROWS, SAVED_TOAST, choose, pass_on, picked, signed_in, wait
from edits import save_settings
from playwright.sync_api import expect

from moolakata import words as msg
from moolakata import words as table
from moolakata.dev.waits import eventually
from moolakata.projections import pastreturns

# One after another on one worker: each test puts back what it changed.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov-settings")]

DIALOG = ".dialog"
WRONG = "abandon " * 11 + "about"  # a phrase, of another key


def form(h3: str) -> str:
    return f"form:has(h3:text-is('{h3}'))"


def put_back(h, values: dict) -> None:
    r = save_settings(h.c, values)
    assert r.status_code == 200, r.text


def test_sign_up_domains_and_link_ranges_are_saved_as_lists(browser, household):
    h = household
    was = h.c.get("/ui/api/settings").json()["values"]
    page, problems = signed_in(browser, h, "/ui/settings/signup", "#f-signup-domains")
    try:
        page.fill("#f-signup-domains", "home.lan, , shaw.family")
        page.click(f"{form('Sign-Up')} button.primary")
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        page.goto(h.base + "/ui/settings/network")
        wait(page, "#f-network-link-ranges", problems)
        page.fill("#f-network-link-ranges", "127.0.0.0/8\n10.0.0.0/8, ")
        page.click(f"{form('Network')} button.primary")
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        now = h.c.get("/ui/api/settings").json()["values"]
        assert now["signupDomains"] == ["home.lan", "shaw.family"]
        assert now["networkLinkRanges"] == ["127.0.0.0/8", "10.0.0.0/8"]
    finally:
        put_back(h, {"signupDomains": was["signupDomains"],
                     "networkLinkRanges": was["networkLinkRanges"]})  # fmt: skip
    assert problems == []
    page.close()


def _b64(b: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _courier_view():
    """A Courier as Settings › Courier shows one confirmed: its key, and its sealing key signed
    by it as Courier signs it (S19.6.2); and the sealing key's private half, to open a box."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    signer, sealing = Ed25519PrivateKey.generate(), X25519PrivateKey.generate()
    public = sealing.public_key().public_bytes_raw()
    view = {
        "courierKey": _b64(signer.public_key().public_bytes_raw()),
        "sealingKey": _b64(public),
        "sealingSignature": _b64(signer.sign(b"moolakata courier sealing key\x00" + public)),
    }
    return view, sealing


def _opened(box: str, sealing, setting: str) -> dict:
    """A box opened as Courier opens it (courier/protocol.md §5.1)."""
    import base64
    import json

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    raw = base64.urlsafe_b64decode(box + "=" * (-len(box) % 4))
    shared = sealing.exchange(X25519PublicKey.from_public_bytes(raw[:32]))
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=setting.encode(),
               info=b"moolakata courier credential").derive(shared)  # fmt: skip
    return json.loads(AESGCM(key).decrypt(raw[32:44], raw[44:], None))


def test_a_price_source_is_added_keyed_switched_off_and_removed(browser, household):
    """S4.2.3, S19.6.2, S19.10.3: with no Courier, Settings › Prices says so and no key can be
    set; with one confirmed, a key typed is refused unless it reads as a key, then sealed in the
    browser for the source's host and setting alone and sent as a box the server cannot open;
    the key's states show in its column."""
    import json

    h = household
    v = h.c.get("/ui/api/price-sources").json()
    added = {s["name"] for s in v["sources"]}
    src = next(s for s in v["available"] if s["needsKey"] and s["name"] not in added)
    page, problems = signed_in(browser, h, "/ui/settings/prices", "main .card h3")
    pill = page.locator('main .card h3 .pill:text-is("no Courier")')
    expect(pill).to_have_count(1)
    assert "none is paired" in pill.get_attribute("data-tip")
    page.get_by_role("button", name="Add Source").click()
    wait(page, f'{DIALOG}:has-text("Add Price Source") .picker', problems)
    choose(page, f"{DIALOG} .picker", src["name"])
    if src.get("keyUrl"):
        link = page.locator(DIALOG).get_by_role("link", name="Get a free key")
        assert link.get_attribute("href") == src["keyUrl"]
    page.locator(DIALOG).get_by_role("button", name="Save", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("{src["label"]} added: set its key to enable it")',
         problems)  # fmt: skip
    row = f'main {GRID_ROWS}:has(b:text-is("{src["label"]}"))'
    try:
        wait(page, row, problems)
        set_key = page.locator(row).get_by_role("button", name="Set Key")
        expect(set_key).to_be_disabled()
        assert set_key.get_attribute("data-tip").startswith("Pair and confirm Courier first")
        # A Courier confirmed, and the source's key in each of its states (S19.6.2).
        courier, sealing = _courier_view()
        # Shown on, as a source is whose key Courier lost (a Courier paired again): its key
        # sealed again leaves it on.
        keys = {"key": None, "enabled": True}

        def sources(route):
            got = pass_on(route).json()
            for s in got["sources"]:
                if s["name"] == src["name"]:
                    s.update(keys)
            route.fulfill(json={**got, "courier": "ready"})

        def courier_view(route):
            got = pass_on(route).json()
            route.fulfill(json={**got, **courier})

        sent = []

        def credential(route):
            sent.append((route.request.url, json.loads(route.request.post_data)))
            route.fulfill(json={})

        page.route("**/ui/api/price-sources", sources)
        page.route("**/ui/api/settings/courier", courier_view)
        page.route("**/ui/api/settings/courier/credentials/*", credential)
        page.reload()
        wait(page, row, problems)
        expect(page.locator('main .card h3 .pill:text-is("no Courier")')).to_have_count(0)
        page.locator(row).get_by_role("button", name="Set Key").click()
        wait(page, f"{DIALOG} #f-api-key", problems)
        host = src["keyHost"]
        expect(page.locator(f'{DIALOG} [data-help="key-sealed-for"]')).to_have_text(
            f"Sealed for {host} only"
        )
        for bad, words in (("", msg.text("price-key-required")),
                           ("a key", msg.text("price-key-invalid"))):  # fmt: skip
            page.fill(f"{DIALOG} #f-api-key", bad)
            page.locator(DIALOG).get_by_role("button", name="Save", exact=True).click()
            wait(page, f'{DIALOG} .err:has-text("{words}")', problems)
        assert sent == []
        page.fill(f"{DIALOG} #f-api-key", "  a-test-key-123 ")
        page.locator(DIALOG).get_by_role("button", name="Save", exact=True).click()
        words = f"{src['label']}'s key is sealed for Courier and the source is on"
        wait(page, f'{SAVED_TOAST}:has-text("{words}")', problems)
        [(url, body)] = sent
        setting = src["keySetting"]
        assert url.endswith("/ui/api/settings/courier/credentials/" + setting.replace(":", "%3A"))
        assert body["host"] == host and "a-test-key-123" not in json.dumps(body)
        assert _opened(body["box"], sealing, setting) == {
            "setting": setting, "host": host, "value": "a-test-key-123",
            "sealedAt": body["sealedAt"],
        }  # fmt: skip
        sealed = {"host": host, "sealedAt": "2026-10-12T21:00:00Z", "sealedBy": "Ada Admin",
                  "setAt": None, "setBy": None, "problem": None}  # fmt: skip
        for key, pill, tip in (
            ({**sealed, "waiting": True}, ".pill.info", "Waiting for Courier"),
            ({**sealed, "waiting": False, "problem": "box-unopened"}, ".pill.bad",
             "sealed for another Courier"),
            ({**sealed, "waiting": False, "setAt": "2026-10-12T21:01:00Z", "setBy": "Ada Admin"},
             ".pill.ok", f"Sealed for {host} only"),
        ):  # fmt: skip
            keys["key"] = key
            page.reload()
            wait(page, f"{row} {pill}", problems)
            assert tip in page.locator(f"{row} {pill}").get_attribute("data-tip")
        # A source that is off: its key sealed turns it on in the same go (S4.2.3).
        keys.update(key=None, enabled=False)
        saved = []

        def save(route):
            saved.append(route.request.post_data_json)
            route.fulfill(json={"saved": []})

        page.route("**/ui/api/save", save)
        page.reload()
        wait(page, row, problems)
        page.locator(row).get_by_role("button", name="Set Key").click()
        wait(page, f"{DIALOG} #f-api-key", problems)
        page.fill(f"{DIALOG} #f-api-key", "a-test-key-456")
        page.locator(DIALOG).get_by_role("button", name="Save", exact=True).click()
        wait(page, f'{SAVED_TOAST}:has-text("{words}")', problems)
        assert len(sent) == 2
        [op] = saved[0]["ops"]
        assert op["fields"]["enabled"] is True
        page.unroute("**/ui/api/save")
        # A browser that cannot seal says so, and a key cannot be saved in it.
        page.evaluate(
            "() => { SubtleCrypto.prototype.generateKey = () => Promise.reject(new Error('no')); }"
        )
        page.locator(row).get_by_role("button", name="Set Key").click()
        wait(page, f'{DIALOG}:has-text("This browser cannot seal a key")', problems)
        save_button = page.locator(DIALOG).get_by_role("button", name="Save", exact=True)
        expect(save_button).to_be_disabled()
        page.locator(DIALOG).get_by_role("button", name="Discard").click()
        wait(page, DIALOG, problems, state="detached")
        page.unroute("**/ui/api/price-sources")
        page.unroute("**/ui/api/settings/courier")
        page.unroute("**/ui/api/settings/courier/credentials/*")
        page.reload()
        wait(page, row, problems)
        page.locator(row).get_by_role("button", name="Remove").click()
        page.get_by_role("button", name="No", exact=True).click()
        expect(page.locator(row)).to_have_count(1)
        page.locator(row).get_by_role("button", name="Remove").click()
        page.get_by_role("button", name="Yes", exact=True).click()
        wait(page, f'{SAVED_TOAST}:has-text("{src["label"]} removed")', problems)
        wait(page, row, problems, state="detached")
    finally:
        left = [s for s in h.c.get("/ui/api/price-sources").json()["sources"]
                if s["name"] == src["name"]]  # fmt: skip
        if left:
            from edits import remove

            remove(h.c, "Src", left[0])
    was = h.c.get("/ui/api/settings").json()["values"]["priceRefreshTime"]
    try:
        page.fill("#f-daily-refresh-at", "05:15")
        page.click("form:has(#f-daily-refresh-at) button.primary")
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        assert h.c.get("/ui/api/settings").json()["values"]["priceRefreshTime"] == "05:15"
    finally:
        put_back(h, {"priceRefreshTime": was})
    page.get_by_role("button", name="Refresh Prices").click()
    wait(page, f'{SAVED_TOAST}:has-text("Refreshing prices")', problems)
    assert [p for p in problems if not p.startswith(("409 for", "503 for"))] == []
    page.close()


def test_a_source_needing_no_key_is_switched_off_and_on(browser, household):
    """S4.2.3: the Enabled switch saves at once, off and on again."""
    h = household
    v = h.c.get("/ui/api/price-sources").json()
    added = {s["name"] for s in v["sources"]}
    src = next(s for s in v["available"] if not s["needsKey"] and s["fetches"]
               and s["name"] not in added)  # fmt: skip
    from edits import make, remove

    made = make(h.c, "Src", name=src["name"]).json()
    page, problems = signed_in(browser, h, "/ui/settings/prices", "main .card h3")
    row = f'main {GRID_ROWS}:has(b:text-is("{src["label"]}"))'
    try:
        wait(page, row, problems)
        expect(page.locator(f"{row} .small.dim", has_text="none needed")).to_have_count(1)

        def enabled():
            return next(s for s in h.c.get("/ui/api/price-sources").json()["sources"]
                        if s["name"] == src["name"])["enabled"]  # fmt: skip

        switch = page.locator(row).get_by_role("switch")
        switch.click()
        eventually(lambda: not enabled(), what="the source switched off")
        # The switch shows what the page read back after its save: until it shows off, the page
        # holds the version before, and a second save from it is refused as out of date.
        expect(switch).to_have_attribute("aria-checked", "false")
        switch.click()
        eventually(enabled, what="the source switched on")
        expect(switch).to_have_attribute("aria-checked", "true")
    finally:
        remove(h.c, "Src", {**made, "version": next(
            s for s in h.c.get("/ui/api/price-sources").json()["sources"]
            if s["name"] == src["name"])["version"]})  # fmt: skip
    assert problems == []
    page.close()


def test_with_every_source_added_there_is_none_to_add(browser, household):
    # The list of sources is the test's own: every one shipped, added.
    h = household
    v = h.c.get("/ui/api/price-sources").json()
    every = {**v, "sources": [{**s, "id": f"PrcSr_{i:026d}", "version": 1, "enabled": False,
                               "key": None, "lastRunAt": None, "lastError": "Refused: 401",
                               "terms": s.get("terms", "")}
                              for i, s in enumerate(v["available"])]}  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/price-sources", lambda route: route.fulfill(json=every))
    page.goto(h.base + "/ui/settings/prices")
    wait(page, "main [role=grid]", problems)
    refused = page.locator('main [role=gridcell] div:text-is("Refused: 401")')
    expect(refused).to_have_count(len(v["available"]))
    page.get_by_role("button", name="Add Source").click()
    wait(page, f'{DIALOG} .empty:has-text("Every source this release ships is added")', problems)
    expect(page.locator(DIALOG).get_by_role("button", name="Save", exact=True)).to_be_disabled()
    page.click(".dialog-x")
    assert problems == []
    page.close()


def test_a_tax_figure_is_corrected_refused_and_put_back(browser, household):
    h = household
    v = h.c.get("/ui/api/settings/tax-tables").json()
    one = next(r for r in v["rows"] if r["kind"] == "money" and not r["corrected"])
    page, problems = signed_in(browser, h, "/ui/settings/tax-tables", "main form h3")
    box = page.get_by_label(one["label"], exact=True)
    shipped = box.input_value()
    try:
        box.fill("lots")
        page.click(f"{form('Tax Tables')} button.primary")
        wait(page, f'main tr:has(input[aria-label="{one["label"]}"]) .err', problems)
        assert page.locator(
            f'main tr:has(input[aria-label="{one["label"]}"]) .err'
        ).inner_text() == table.text("input.value-not-number")
        # The year can't change while a change waits.
        expect(page.locator("#f-year")).to_be_disabled()
        box.fill(str(float(one["shipped"]) + 1))
        page.click(f"{form('Tax Tables')} button.primary")
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        corrected = f'main tr:has(input[aria-label="{one["label"]}"]) .pill.warn'
        wait(page, corrected, problems)
        assert page.locator(corrected).get_attribute("title") == f"Shipped: {shipped}"
        # The shipped value again removes the correction.
        page.get_by_label(one["label"], exact=True).fill(shipped)
        page.click(f"{form('Tax Tables')} button.primary")
        wait(page, corrected, problems, state="detached")
    finally:
        rows = h.c.get("/ui/api/settings/tax-tables").json()["rows"]
        assert not next(r for r in rows if r["key"] == one["key"])["corrected"]
    other = next(str(y) for y in v["years"] if y != v["year"])
    choose(page, "#f-year", other)
    wait(page, f'#f-year[data-value="{other}"]', problems)
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_a_due_dates_day_its_month_hasnt_is_refused_and_both_save_together(browser, household):
    """S16.11: the due date's month is picked and its day typed, one value each; a day its
    month hasn't is refused at Save, and the month changed with it in the same save fits."""
    h = household
    page, problems = signed_in(browser, h, "/ui/settings/tax-tables", "main form h3")
    day = page.get_by_label("Federal return due, day", exact=True)
    try:
        day.fill("31")
        page.click(f"{form('Tax Tables')} button.primary")
        err = 'main tr:has(input[aria-label="Federal return due, day"]) .err'
        wait(page, err, problems)
        assert page.locator(err).inner_text() == (
            msg.text("due-day-not-in-month", {"label": "Federal return due, day"})
        )
        choose(page, "#f-federalDueMonth", "5")
        page.click(f"{form('Tax Tables')} button.primary")
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        corrected = 'main tr:has(input[aria-label="Federal return due, day"]) .pill.warn'
        wait(page, corrected, problems)
        # Both back as shipped, together.
        page.get_by_label("Federal return due, day", exact=True).fill("15")
        choose(page, "#f-federalDueMonth", "4")
        page.click(f"{form('Tax Tables')} button.primary")
        wait(page, corrected, problems, state="detached")
    finally:
        rows = h.c.get("/ui/api/settings/tax-tables").json()["rows"]
        assert not any(r["corrected"] for r in rows if r["key"].startswith("federalDue"))
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_rmds_waived_is_switched_on_for_a_year_and_back(browser, household):
    """S16.11: a yes/no figure is a switch: switched on, saved, it is marked corrected with
    the shipped value in its tooltip; switched off again, the correction goes."""
    h = household
    page, problems = signed_in(browser, h, "/ui/settings/tax-tables", "main form h3")
    switch = 'main button[role="switch"][aria-label="RMDs waived"]'
    corrected = 'main tr:has(button[aria-label="RMDs waived"]) .pill.warn'
    try:
        expect(page.locator(switch)).to_have_attribute("aria-checked", "false")
        page.click(switch)
        expect(page.locator(switch)).to_have_attribute("aria-checked", "true")
        page.click(f"{form('Tax Tables')} button.primary")
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        wait(page, corrected, problems)
        assert page.locator(corrected).get_attribute("title") == "Shipped: no"
        # Off, then on again before a save: the correction taken away comes back as it was.
        page.click(switch)
        expect(page.locator(switch)).to_have_attribute("aria-checked", "false")
        page.click(switch)
        expect(page.locator(switch)).to_have_attribute("aria-checked", "true")
        page.click(switch)
        page.click(f"{form('Tax Tables')} button.primary")
        wait(page, corrected, problems, state="detached")
    finally:
        rows = h.c.get("/ui/api/settings/tax-tables").json()["rows"]
        assert not next(r for r in rows if r["key"] == "rmdWaived")["corrected"]
    assert problems == []
    page.close()


def test_a_bitcoin_models_figure_is_corrected_refused_out_of_order_and_put_back(browser, household):
    """S16.19: each model under its name and source, a field a figure; a target that breaks
    bear, base, bull is refused at Save; a correction is marked and the shipped value removes
    it."""
    h = household
    page, problems = signed_in(browser, h, "/ui/settings/bitcoin-models", "main form h3")
    assert page.locator("main h4").all_inner_texts() == [
        "Power law", "Log regression", "Stock-to-flow", "Saylor, 2045", "ARK, 2030"]  # fmt: skip
    base = page.get_by_label("ARK, 2030: Base", exact=True)
    assert base.input_value() == "1200000"
    row = 'main tr:has(input[aria-label="ARK, 2030: Base"])'
    try:
        base.fill("9000000")
        page.click(f"{form('Bitcoin Models')} button.primary")
        wait(page, f"{row} .err", problems)
        assert page.locator(f"{row} .err").inner_text() == (
            msg.text("scenarios-out-of-order", {"name": "ARK, 2030"})
        )
        base.fill("1500000")
        page.click(f"{form('Bitcoin Models')} button.primary")
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        wait(page, f"{row} .pill.warn", problems)
        assert page.locator(f"{row} .pill.warn").get_attribute("title") == "Shipped: 1200000"
        box = page.get_by_label("ARK, 2030: Base", exact=True)
        # The shipped value takes the correction out of the draft; another brings it back,
        # and the shipped value again takes it out (S16.19).
        box.fill("1200000")
        box.fill("1400000")
        assert box.input_value() == "1400000"
        box.fill("1200000")
        page.click(f"{form('Bitcoin Models')} button.primary")
        wait(page, f"{row} .pill.warn", problems, state="detached")
    finally:
        rows = h.c.get("/ui/api/settings/bitcoin-models").json()["rows"]
        assert not any(r["corrected"] for r in rows)
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_documents_are_queued_to_be_read_again(browser, household):
    # The host's sandbox, and a queue never run, are the test's own (S9.8.7).
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    queue = {"waiting": 1, "reading": 0, "read": 0, "failed": 0, "lastRun": None,
             "fileSandbox": False}  # fmt: skip
    page.route("**/ui/api/settings/documents", lambda route: route.fulfill(json=queue))
    page.goto(h.base + "/ui/settings/documents")
    wait(page, "main h3:text-is('Reading')", problems)
    assert (
        page.locator("[data-help=file-sandbox]")
        .inner_text()
        .startswith("Reading runs without its file sandbox")
    )
    assert page.locator('main .list-item:has-text("Last read")').inner_text().endswith("never")
    page.get_by_role("button", name="Re-read All Receipts").click()
    wait(page, f'{SAVED_TOAST}:has-text("Every receipt is queued to be read again")', problems)
    assert problems == []
    page.close()


def test_a_backup_is_made_its_copies_and_time_changed(browser, household):
    h = household
    was = h.c.get("/ui/api/settings/backups").json()
    page, problems = signed_in(browser, h, "/ui/settings/backups", "main h3:text-is('Backups')")
    try:
        page.get_by_role("button", name="Backup Now").click()
        wait(page, f'{SAVED_TOAST}:has-text("Backing up now")', problems)
        wait(page, f'main [role=grid][aria-label="Backups kept"] {GRID_ROWS}', problems)
        page.locator("[data-help=copies-kept]").get_by_role("button", name="Change").click()
        wait(page, f"{DIALOG} #f-days-of-backups-kept", problems)
        page.fill(f"{DIALOG} #f-days-of-backups-kept", str(was["copies"] + 3))
        page.locator(DIALOG).get_by_role("button", name="Save").click()
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        wait(page, f'[data-help=copies-kept] span:text-is("{was["copies"] + 3} days")', problems)
        page.fill("#f-time-of-day", "04:30")
        page.click(f"{form('Backups')} button.primary")
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
        assert h.c.get("/ui/api/settings").json()["values"]["backupTime"] == "04:30"
    finally:
        put_back(h, {"backupTime": was["time"]})
        r = h.c.post("/ui/api/settings/backups/copies", json={"copies": was["copies"]})
        assert r.status_code == 200, r.text
    assert problems == []
    page.close()


def test_the_outbox_says_each_state_and_why_and_a_password_waits_for_courier(browser, household):
    """S16.2, S19.6.2: the outbox lists each email by its kind and recipient, waiting (for
    Courier while it is away, else with its tries and next), sent or failed, each with why in
    its tooltip; the password shows where it is sealed for; with no Courier confirmed it cannot
    be typed, and a test needs a host. The outbox and Courier are the test's own."""
    h = household
    outbox = [
        {"id": "Email_1", "recipient": "jane@doe.example", "kind": "Alert summary",
         "queuedAt": "2026-12-27T21:30:00Z", "state": "waiting", "tries": 3,
         "triedAt": "2026-12-27T21:40:00Z", "nextAt": "2026-12-27T21:45:00Z", "sentAt": None,
         "failedAt": None, "reply": None, "error": "the SMTP server did not answer"},
        {"id": "Email_2", "recipient": "dave@ortiz.example", "kind": "Invitation",
         "queuedAt": "2026-12-27T20:02:00Z", "state": "sent", "tries": 0, "triedAt": None,
         "nextAt": None, "sentAt": "2026-12-27T20:02:05Z", "failedAt": None,
         "reply": "250 2.0.0 queued", "error": None},
        {"id": "Email_3", "recipient": "bart@doe.example", "kind": "Password reset",
         "queuedAt": "2026-12-26T07:15:00Z", "state": "failed", "tries": 0, "triedAt": None,
         "nextAt": None, "sentAt": None, "failedAt": "2026-12-26T07:15:04Z",
         "reply": "550 5.1.1 mailbox unavailable",
         "error": "the SMTP server refused it: 550 5.1.1 mailbox unavailable"},
    ]  # fmt: skip
    email = {
        "password": {"host": "smtp.fastmail.com", "waiting": False,
                     "sealedAt": "2026-01-02T10:00:00Z", "setAt": "2026-01-02T10:00:00Z",
                     "setBy": "Admin", "problem": None},
        "sealable": False,
        "courier": "Courier is locked",
        "outbox": outbox,
    }  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/settings/email", lambda route: route.fulfill(json=email))
    page.goto(h.base + "/ui/settings/email")
    wait(page, "main h3:text-is('Outbox')", problems)
    # The password's state as every credential for Courier shows it: its pill, the rest in its
    # tooltip.
    cred = page.locator(".row:has(#f-smtp-password) .pill")
    expect(cred).to_have_text("set")
    assert cred.get_attribute("data-tip").endswith(" by Admin. Sealed for smtp.fastmail.com only.")
    expect(page.locator("#f-smtp-password")).to_be_disabled()
    tip = page.locator("#f-smtp-password").get_attribute("data-tip")
    assert tip == "Pair Courier and confirm it first (Settings › Courier)."
    expect(page.get_by_role("button", name="Send Test Email")).to_be_disabled()
    outbox = page.locator("main .card:has(h3:text-is('Outbox'))")
    pill = outbox.locator(".pill", has_text=re.compile("^waiting$"))
    expect(pill).to_have_count(1)
    assert pill.get_attribute("data-tip").startswith(
        "Waiting for Courier: Courier is locked. It is sent once Courier answers"
    )
    sent = outbox.locator(".pill", has_text=re.compile("^sent$"))
    assert sent.get_attribute("data-tip").endswith(": 250 2.0.0 queued.")
    failed = outbox.locator(".pill", has_text="failed")
    assert failed.get_attribute("data-tip") == (
        "the SMTP server refused it: 550 5.1.1 mailbox unavailable."
    )
    assert page.get_by_text("to bart@doe.example").count() == 1
    # By its kind, the server keeping none of its words (S19.7.3.4).
    expect(
        outbox.locator("div:has(> div.small.dim)", has_text="to bart@doe.example")
    ).to_contain_text("Password reset")
    # Courier back: a waiting email says its tries and its next.
    email.update(courier=None, sealable=True)
    email["password"] = {**email["password"], "waiting": True}
    page.reload()
    wait(page, "main h3:text-is('Outbox')", problems)
    waiting = outbox.locator(".pill", has_text=re.compile("^waiting$"))
    assert waiting.get_attribute("data-tip").startswith("Tried 3 times · next at ")
    assert waiting.get_attribute("data-tip").endswith(": the SMTP server did not answer.")
    expect(cred).to_have_text("waiting")
    assert cred.get_attribute("data-tip").startswith("Waiting for Courier: it takes the box")
    expect(page.locator("#f-smtp-password")).to_be_enabled()
    # A password typed and cleared changes nothing.
    page.fill("#f-smtp-password", "secret")
    page.fill("#f-smtp-password", "")
    page.fill("#f-smtp-port", "")
    assert problems == []
    page.close()


def test_fewer_copies_than_the_days_kept_asks_for_the_phrase(browser, household):
    # Backups on five days are the test's own: the household's are all from today.
    h = household
    real = h.c.get("/ui/api/settings/backups").json()
    days = [{"name": f"moolakata-2026010{d}-0300.tar", "made": f"2026-01-0{d}T03:00:00Z",
             "bytes": 2048 * 1048576, "masterKey": "a1b2"} for d in range(1, 6)]  # fmt: skip
    fake = {**real, "copies": 7, "backups": days, "lastRun": "2026-01-05T03:00:00Z",
            "lastError": "disk full"}  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/settings/backups", lambda route: route.fulfill(json=fake))
    page.goto(h.base + "/ui/settings/backups")
    wait(page, "[data-help=copies-kept]", problems)
    assert ": failed (disk full)" in page.locator("main .notice.bad").inner_text()
    expect(page.locator('main [role=gridcell]:text-is("2048 MB")')).to_have_count(5)
    page.locator("[data-help=copies-kept]").get_by_role("button", name="Change").click()
    wait(page, f"{DIALOG} #f-days-of-backups-kept", problems)
    page.fill(f"{DIALOG} #f-days-of-backups-kept", "4")
    wait(page, f"{DIALOG} #f-recovery-phrase", problems)
    assert "fewer than the 5 days of backups kept" in page.locator(DIALOG).inner_text()
    page.fill(f"{DIALOG} #f-days-of-backups-kept", "7")
    wait(page, f"{DIALOG} #f-recovery-phrase", problems, state="detached")
    page.click(".dialog-x")
    assert problems == []
    page.close()


def test_an_electrum_servers_certificate_is_offered_and_trusted(browser, household):
    # The node's answer is the test's own: no Electrum server answers here (S1.6.2.4).
    h = household
    sha = "ab" * 32
    answer = {"answer": f"Reached it: certificate SHA-256 {sha} (not trusted yet)"}
    trusted = []
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/settings/bitcoin/test", lambda route: route.fulfill(json=answer))
    page.route(
        "**/ui/api/settings/bitcoin/certificate",
        lambda route: (trusted.append(route.request.post_data_json), route.fulfill(status=204)),
    )
    page.goto(h.base + "/ui/settings/bitcoin")
    wait(page, "#f-explorer-or-node", problems)
    # A node's password is Courier's: with none paired, its field is off and says it is not set.
    choose(page, "#f-explorer-or-node", "bitcoinNode")
    wait(page, "#f-node-password", problems)
    assert page.locator("#f-node-password").is_disabled()
    expect(page.locator("[data-help=node-password] .pill")).to_have_text("not set")
    choose(page, "#f-explorer-or-node", "electrum")
    tls = page.get_by_role("switch", name="TLS")
    if tls.get_attribute("aria-checked") != "true":
        tls.click()
    wait(page, "[data-help=certificate]", problems)
    page.get_by_role("button", name="Test", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Reached it")', problems)
    wait(page, 'main button:has-text("Trust This Certificate")', problems)
    page.get_by_role("button", name="Trust This Certificate").click()
    wait(page, f'{SAVED_TOAST}:has-text("Certificate trusted")', problems)
    assert trusted == [{"sha256": sha}]
    assert problems == []
    page.close()


def test_a_nodes_password_is_sealed_in_the_browser_at_save_for_the_host_it_names(
    browser, household
):
    """S19.6.2: Save seals the password in the browser to the sealing key the confirmed Courier
    key signed, with the node's host as this save names it and the time, and carries the box as
    the setting's value: the server is sent the box, which opens only with Courier's sealing
    key. Courier's view is the test's own; the server, paired with none, refuses the save at
    the password, so nothing of the household changes."""
    import json

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    h = household
    signer, sealing = Ed25519PrivateKey.generate(), X25519PrivateKey.generate()
    public = sealing.public_key().public_bytes_raw()
    courier = {
        "state": "paired",
        "confirmedAt": "2026-12-27T21:00:00+00:00",
        "fingerprint": "7a3e 19d0 c4b2 66f1",
        "courierKey": _b64(signer.public_key().public_bytes_raw()),
        "sealingKey": _b64(public),
        "sealingSignature": _b64(signer.sign(b"moolakata courier sealing key\x00" + public)),
        # Each section shows its own credential's state: the SMTP password is Email's.
        "credentials": [
            {"setting": setting, "host": host, "waiting": waiting,
             "sealedAt": "2026-12-27T21:00:00Z", "sealedBy": "Ada Admin",
             "setAt": None if waiting else "2026-12-27T21:01:00Z",
             "setBy": None if waiting else "Ada Admin", "problem": None}
            for setting, host, waiting in (("smtpPassword", "smtp.home.lan", False),
                                           ("bitcoinPassword", "node.lan", True))
        ],
    }  # fmt: skip
    sent = []

    def saved_node(route):
        # The section as saved with a node at node.lan.
        got = pass_on(route).json()
        got["values"] |= {"bitcoinSource": "bitcoinNode", "bitcoinNodeHost": "node.lan"}
        route.fulfill(json=got)

    def save(route):
        sent.append(route.request.post_data_json)
        route.continue_()

    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/settings/courier", lambda route: route.fulfill(json=courier))
    page.route("**/ui/api/settings", saved_node)
    page.route("**/ui/api/save", save)
    form = page.locator('form.card:has(h3:text-is("Bitcoin"))')
    page.goto(h.base + "/ui/settings/bitcoin")
    wait(page, "#f-node-password:enabled", problems)
    cred = page.locator(".row:has(#f-node-password) .pill")
    expect(cred).to_have_text("waiting")
    assert cred.get_attribute("data-tip").startswith("Waiting for Courier: it takes the box")
    page.fill("#f-node-password", "rpc-pass")
    form.locator("button.primary").click()
    wait(page, '.field:has(#f-node-password) :text("Not confirmed yet")', problems)
    (body,) = sent
    (op,) = [o for o in body["ops"] if o["fields"].get("key") == "bitcoinPassword"]
    value = op["fields"]["value"]
    assert op["fields"]["key"] == "bitcoinPassword" and value["host"] == "node.lan"
    assert value["sealedAt"].endswith("+00:00") and "rpc-pass" not in json.dumps(body)
    raw = __import__("base64").urlsafe_b64decode(value["box"] + "=" * (-len(value["box"]) % 4))
    shared = sealing.exchange(X25519PublicKey.from_public_bytes(raw[:32]))
    key = HKDF(hashes.SHA256(), 32, b"bitcoinPassword", b"moolakata courier credential").derive(
        shared
    )
    plain = json.loads(AESGCM(key).decrypt(raw[32:44], raw[44:], None))
    assert plain == {"setting": "bitcoinPassword", "host": "node.lan", "value": "rpc-pass",
                     "sealedAt": value["sealedAt"]}  # fmt: skip
    # A sealing key the confirmed key did not sign: refused at the field, and nothing is sent.
    courier["sealingSignature"] = _b64(signer.sign(b"something else"))
    page.reload()
    wait(page, "#f-node-password:enabled", problems)
    page.fill("#f-node-password", "rpc-pass")
    form.locator("button.primary").click()
    wait(page, '.field:has(#f-node-password) :text("not signed by the key")', problems)
    assert len(sent) == 1
    problems[:] = [p for p in problems if "/ui/api/save" not in p]
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_an_smtp_password_is_never_sealed_to_a_key_courier_did_not_sign(browser, household):
    """S19.6.2: Settings › Email seals the password only to the sealing key the confirmed
    Courier key signed; another is refused at the password, and nothing is saved. Courier's
    view is the test's own."""
    h = household
    courier, _ = _courier_view()
    courier |= {"state": "paired", "confirmedAt": "2026-12-27T21:00:00+00:00", "credentials": []}
    signed = courier["sealingSignature"]
    courier["sealingSignature"] = _b64(bytes(64))
    sent = []

    def sealable(route):
        route.fulfill(json={**pass_on(route).json(), "sealable": True})

    def save(route):
        sent.append(route.request.post_data_json)
        route.continue_()

    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/settings/courier", lambda route: route.fulfill(json=courier))
    page.route("**/ui/api/settings/email", sealable)
    page.route("**/ui/api/save", save)
    page.goto(h.base + "/ui/settings/email")
    wait(page, "#f-smtp-password:enabled", problems)
    page.fill("#f-smtp-host", "smtp.home.lan")
    page.fill("#f-smtp-password", "app password")
    page.locator("form:has(#f-smtp-password) button.primary").click()
    words = msg.text("courier-key-unsigned")
    wait(page, f'.field:has(#f-smtp-password) :text("{words}")', problems)
    assert sent == []
    # Signed, but the browser fails to seal: the save stops, saying why.
    courier["sealingSignature"] = signed
    page.reload()
    wait(page, "#f-smtp-password:enabled", problems)
    page.evaluate(
        "() => { SubtleCrypto.prototype.deriveBits = () => Promise.reject(new Error('no key')); }"
    )
    page.fill("#f-smtp-host", "smtp.home.lan")
    page.fill("#f-smtp-password", "app password")
    page.locator("form:has(#f-smtp-password) button.primary").click()
    wait(page, 'form:has(#f-smtp-password) :text("no key")', problems)
    assert sent == []
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_key_storage_is_tested_and_wrong_phrases_are_refused(browser, household):
    h = household
    page, problems = signed_in(
        browser, h, "/ui/settings/keys?verify", f'{DIALOG}:has-text("Verify Key")'
    )
    # Opened by the yearly alert's link: Verify Key at once, the address put back.
    assert page.url.endswith("/ui/settings/keys")
    page.fill(f"{DIALOG} #f-recovery-phrase", WRONG)
    page.locator(DIALOG).get_by_role("button", name="Verify", exact=True).click()
    wait(page, f'{DIALOG} .field:has(#f-recovery-phrase) .err[data-code="phrase-wrong"]', problems)
    page.click(".dialog-x")
    wait(page, DIALOG, problems, state="detached")
    page.get_by_role("button", name="Test", exact=True).click()
    wait(page, "main h3 .pill:has-text('everything opens')", problems)
    assert page.locator("main ul.small li").count() >= 2
    # Rotate: the lost phrase's code, then the phrase, refused once the words are typed back.
    page.get_by_role("button", name="Rotate", exact=True).click()
    wait(page, f'{DIALOG}:has-text("Rotate the Master Key")', problems)
    page.get_by_role("button", name="No, the phrase is lost").click()
    wait(page, f"{DIALOG} #f-break-glass-code", problems)
    page.get_by_role("button", name="Yes, I have the recovery phrase").click()
    page.fill(f"{DIALOG} #f-current-recovery-phrase", WRONG)
    page.get_by_role("button", name="Show New Phrase").click()
    wait(page, f'{DIALOG}:has-text("The New Recovery Phrase") ol.phrase li', problems)
    words = page.locator(f"{DIALOG} ol.phrase li").all_inner_texts()
    page.check("#f-phrase-written")
    page.locator(DIALOG).get_by_role("button", name="Continue", exact=True).click()
    wait(page, f'{DIALOG}:has-text("Check What You Wrote")', problems)
    # A word typed wrong is refused at it, and Back shows the phrase again.
    boxes = page.locator(f"{DIALOG} input[id^=f-rotate-word-]")
    numbers = [int(x.split("-")[-1]) for x in boxes.evaluate_all("bs => bs.map((b) => b.id)")]
    boxes.first.fill("zoo")
    for n in numbers[1:]:
        page.fill(f"#f-rotate-word-{n}", words[n - 1])
    page.get_by_role("button", name="Rotate and Restart").click()
    wait(page, f"{DIALOG} .field:has(#f-rotate-word-{numbers[0]}) .err", problems)
    page.get_by_role("button", name="Back").click()
    wait(page, f'{DIALOG}:has-text("The New Recovery Phrase")', problems)
    page.check("#f-phrase-written")
    page.locator(DIALOG).get_by_role("button", name="Continue", exact=True).click()
    page.fill(f"#f-rotate-word-{numbers[0]}", words[numbers[0] - 1])
    page.get_by_role("button", name="Rotate and Restart").click()
    wait(page, f'{DIALOG} .notice.bad[data-code~="phrase-wrong"]',
         problems)  # fmt: skip
    # Back goes to the phrase, refused at its field.
    page.get_by_role("button", name="Back").click()
    err = f"{DIALOG} .field:has(#f-current-recovery-phrase) .err"
    wait(page, err, problems)
    wait(page, f'{DIALOG}:has-text("Rotate the Master Key") #f-current-recovery-phrase', problems)
    page.click(".dialog-x")
    wait(page, DIALOG, problems, state="detached")
    # Re-encrypt Now asks first, and Cancel puts it away.
    page.get_by_role("button", name="Re-encrypt Now").click()
    wait(page, 'main form:has-text("The server restarts at once, locked.")', problems)
    page.get_by_role("button", name="Cancel").click()
    wait(page, 'main button:has-text("Re-encrypt Now")', problems)
    assert [p for p in problems if not p.startswith(("403 for", "422 for"))] == []
    page.close()


def test_a_copys_removal_asks_for_the_phrase(browser, household):
    from test_accounts import wait_job

    h = household
    job = h.c.post("/ui/api/settings/backups/run")
    assert job.status_code == 202, job.text
    wait_job(h.c, job.json())
    copies = f'main [role=grid][aria-label="Copies on this host"] {GRID_ROWS}'
    page, problems = signed_in(browser, h, "/ui/settings/keys", copies)
    first = page.locator(copies).first
    name = first.locator("code").first.inner_text()
    assert "opens with this phrase" in first.inner_text()
    # Re-encrypting, each copy's choice is offered.
    page.get_by_role("button", name="Re-encrypt Now").click()
    choice = page.locator("[data-help=copies-at-re-encryption] .picker").first
    wait(page, "[data-help=copies-at-re-encryption] .picker", problems)
    assert picked(choice) == "reencrypt"
    choose(choice, None, "leave")
    page.get_by_role("button", name="Cancel").click()
    first.get_by_role("button", name="Remove").click()
    wait(page, f'{DIALOG}:has-text("Remove {name}") #f-recovery-phrase', problems)
    assert "It cannot be put back." in page.locator(DIALOG).inner_text()
    page.fill(f"{DIALOG} #f-recovery-phrase", WRONG)
    page.locator(DIALOG).get_by_role("button", name="Remove", exact=True).click()
    err = f"{DIALOG} .field:has(#f-recovery-phrase) .err"
    wait(page, err, problems)
    assert page.locator(err).inner_text() == msg.text("phrase-wrong")
    page.click(".dialog-x")
    wait(page, DIALOG, problems, state="detached")
    assert page.locator(copies).count() >= 1
    assert [p for p in problems if not p.startswith("403 for")] == []
    page.close()


def test_what_only_the_host_brings_about_is_said_on_key_storage(browser, household):
    """S15.7, S15.6.8: previous keys, a re-encryption's report and one scheduled, and a
    restore's: states the host's commands bring about, here the test's own answer."""
    h = household
    real = h.c.get("/ui/api/settings/keys").json()
    fp = "a1b2-c3d4"
    keys = {**real, "reminderDue": True, "reminderMonths": 12,
            "previous": [{"fingerprint": fp, "removableAfter": "2027-01-01"}],
            "confirmations": [{"at": "2020-01-01T00:00:00Z", "fingerprint": real["fingerprint"],
                               "matched": True, "how": "verify"}],
            "scheduled": {"at": "2026-01-01T00:00:00Z", "why": "rotation", "copies": {},
                          "started": False},
            "lastReencryption": {"finishedAt": "2026-01-01T00:00:00Z", "why": "host",
                                 "documentsSetAside": ["r1"], "secretsSetAside": [],
                                 "copies": {"db-old.sqlite": "left under an old key"},
                                 "rotationUnfinished": "e5f6-a7b8"},
            "lastRestore": {"at": "2026-01-01T00:00:00Z", "source": "backup-1.tar",
                            "documentsSetAside": [], "documentsUnopened": ["x"],
                            "secretsUnopened": []}}  # fmt: skip
    copies = {"copies": [
        {"name": "db-a.sqlite", "what": "a database copy", "made": "2026-01-01T00:00:00Z",
         "bytes": 1048576, "opens": "phrase", "kind": "database", "masterKey": None},
        {"name": "db-b.sqlite", "what": "a database copy", "made": "2026-01-01T00:00:00Z",
         "bytes": 1048576, "opens": "previous", "kind": "database", "masterKey": fp},
        {"name": "keyring.old", "what": "a keyring", "made": "2026-01-01T00:00:00Z",
         "bytes": 1024, "opens": "unreadable", "kind": "keyring", "masterKey": None}],
        "note": "Snapshots the host keeps are listed by the host."}  # fmt: skip
    failed = {"ok": False, "checks": [
        {"name": "keyring", "ok": True, "detail": "opens"},
        {"name": "a secret", "ok": False, "detail": "will not open"}]}  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/settings/keys", lambda route: route.fulfill(json=keys))
    page.route("**/ui/api/settings/keys/copies", lambda route: route.fulfill(json=copies))
    page.route("**/ui/api/settings/keys/test", lambda route: route.fulfill(json=failed))
    forgot = []
    page.route(
        f"**/ui/api/settings/keys/previous/{fp}",
        lambda route: (forgot.append(route.request.method), route.fulfill(status=204)),
    )
    page.goto(h.base + "/ui/settings/keys")
    wait(page, "main [data-help=last-reencryption]", problems)
    text = re.sub(r"\s+", " ", page.locator("main .card").first.inner_text())
    assert "rotation due" in text
    assert "and by the host's snapshots until it prunes them" in text
    assert "Last confirmed with moolakata keys verify on " in text
    assert "Without the recovery phrase, nothing here or in a backup opens." in text
    assert ", on the host: set aside 1 document files and left 0 secrets" in text
    assert "The rotation did not finish: re-encrypted under e5f6-a7b8" in text
    expect(page.locator("main .pill.warn:has-text('old key')")).to_have_count(1)
    assert "A re-encryption, brought by a rotation, waits for the restart" in text
    assert "After the restore of backup-1.tar: 1 documents' files do not open" in text
    # Waiting for the restart, there is nothing to rotate or re-encrypt.
    expect(page.get_by_role("button", name="Rotate", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Forget").click()
    assert page.locator("#confirm-title").inner_text() == f"Forget {fp}?"
    page.get_by_role("button", name="No", exact=True).click()
    page.get_by_role("button", name="Forget").click()
    page.get_by_role("button", name="Yes", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("{fp} forgotten")', problems)
    assert forgot == ["DELETE"]
    said = re.sub(r"\s+", " ", page.locator("main .card").first.inner_text())
    assert "opens with this phrase (an earlier data key)" in said
    assert f"needs a previous phrase {fp}" in said and "its keyring cannot be read" in said
    assert "Snapshots the host keeps are listed by the host." in said
    page.get_by_role("button", name="Test", exact=True).click()
    wait(page, "main h3 .pill.bad:text-is('a problem')", problems)
    assert "✗ a secret: will not open" in page.locator("main ul.small").last.inner_text()
    # Never confirmed: unchecked, and Verify Key from its row.
    keys["confirmations"] = []
    keys["scheduled"] = None
    page.reload()
    wait(page, "main .pill.warn:text-is('unchecked')", problems)
    assert "Not confirmed since install." in page.locator("main .card").first.inner_text()
    page.get_by_role("button", name="Verify Key").click()
    wait(page, f'{DIALOG}:has-text("Verify Key")', problems)
    # The words typed open the key: recorded as checked, the toast naming its fingerprint.
    page.route(
        "**/ui/api/settings/keys/verify",
        lambda route: route.fulfill(json={"fingerprint": real["fingerprint"], "matched": True}),
    )
    page.locator(f"{DIALOG} input").fill(WRONG)
    page.locator(f"{DIALOG} footer button.primary").click()
    verified = msg.text("result.key-verified", {"fingerprint": real["fingerprint"]})
    wait(page, f'{SAVED_TOAST}:has-text("{verified}")', problems)
    wait(page, DIALOG, problems, state="detached")
    # Re-encrypting, each copy's choice: re-encrypt those that open, leave the rest.
    page.get_by_role("button", name="Re-encrypt Now").click()
    picks = page.locator("[data-help=copies-at-re-encryption] .picker")
    wait(page, "[data-help=copies-at-re-encryption] .picker", problems)
    assert [picked(x) for x in picks.all()] == ["reencrypt", "leave", "leave"]
    page.get_by_role("button", name="Cancel").click()
    assert problems == []
    page.close()


def test_a_source_whose_terms_were_checked_says_when_as_it_is_added(browser, household):
    """S16.5: Add Price Source says the source's terms and the day they were last checked, or
    its terms alone where they never were. The sources' answer is changed in the page; nothing
    is added."""
    h = household
    checked = {"on": None}

    def sources(route):
        got = pass_on(route)
        body = got.json()
        body["available"] = [{**s, "termsChecked": checked["on"]} for s in body["available"]]
        route.fulfill(response=got, json=body)

    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/price-sources", sources)
    terms = f"{DIALOG} p.small.dim"
    try:
        page.goto(h.base + "/ui/settings/prices")
        page.get_by_role("button", name="Add Source").click()
        wait(page, terms, problems)
        expect(page.locator(terms)).not_to_contain_text("Terms checked")
        page.click(".dialog-x")
        checked["on"] = "2026-10-01"
        page.reload()
        page.get_by_role("button", name="Add Source").click()
        said = msg.text("label.terms-checked", {"on": "2026-10-01"})
        expect(page.locator(terms, has_text=said)).to_have_count(1)
        page.click(".dialog-x")
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert problems == []
    page.close()


def test_a_test_email_sent_names_whom_it_went_to(browser, household):
    """S16.2: Send Test Email, with an SMTP host set, says whom the test went to. The settings'
    and the test's answers are changed in the page; nothing is sent."""
    h = household

    def settings(route):
        got = pass_on(route)
        body = got.json()
        body["values"] = {**body["values"], "smtpHost": "smtp.example.com"}
        route.fulfill(response=got, json=body)

    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/settings", settings)
    page.route("**/ui/api/settings/email/test",
               lambda route: route.fulfill(json={"to": "admin@home.lan"}))  # fmt: skip
    try:
        page.goto(h.base + "/ui/settings/email")
        page.get_by_role("button", name="Send Test Email").click()
        said = msg.text("result.test-email-sent", {"to": "admin@home.lan"})
        wait(page, f'{SAVED_TOAST}:has-text("{said}")', problems)
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert problems == []
    page.close()


def test_the_rotation_reminder_is_changed(browser, household):
    h = household
    was = h.c.get("/ui/api/settings").json()["values"]["keyReminderMonths"]
    page, problems = signed_in(browser, h, "/ui/settings/keys", "#x-rotation-reminder")
    try:
        choose(page, "#x-rotation-reminder", "6" if was != 6 else "12")
        page.click("form:has(#x-rotation-reminder) button.primary")
        wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    finally:
        put_back(h, {"keyReminderMonths": was})
    assert problems == []
    page.close()


@pytest.mark.parametrize(
    ("section", "path"),
    [
        ("general", "**/ui/api/settings"),
        ("prices", "**/ui/api/price-sources"),
        ("tax-tables", "**/ui/api/settings/tax-tables*"),
        ("bitcoin-models", "**/ui/api/settings/bitcoin-models"),
        ("past-returns", "**/ui/api/settings/past-returns"),
        ("email", "**/ui/api/settings/email"),
        ("backups", "**/ui/api/settings/backups"),
        ("keys", "**/ui/api/settings/keys"),
        ("network", "**/ui/api/settings/listener"),
    ],
)
def test_each_section_that_fails_to_load_says_so(browser, household, section, path):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(path, lambda route: route.fulfill(status=500, json={}))
    page.goto(h.base + f"/ui/settings/{section}")
    wait(page, "main .notice.bad", problems)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


def test_past_returns_show_each_class_its_years_and_the_returns_by_year(browser, household):
    """S16.21: read only, each class shipped with its series and years, the source and the date
    taken, the classes that ship none named, and the returns one year to a row."""
    h = household
    page, problems = signed_in(browser, h, "/ui/settings/past-returns", "main .card h3")
    series = page.locator('main [data-help="past-series"] .list-item')
    expect(series).to_have_count(5)
    expect(series.first).to_contain_text("US stocks")
    expect(series.first).to_contain_text("1928 to")
    expect(page.locator('main [data-help="none-shipped"]')).to_have_text(
        "None shipped: International stocks, Crypto"
    )
    taken = dt.date.fromisoformat(pastreturns.TAKEN)
    expect(
        page.locator("main").get_by_text(f"taken {taken:%b} {taken.day}, {taken.year}")
    ).to_have_count(1)
    expect(page.locator(f"main {GRID_ROWS}").first).to_contain_text("43.81")
    expect(page.locator("main input")).to_have_count(0)
    assert problems == []
    page.close()
