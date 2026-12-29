"""The lab's browser: Settings › Courier and Courier's page in headless Chromium at 1440×900,
saved as PNG of 256 colors, and the pairing of a Courier installed on its own as an admin goes
through it in a browser (DEPLOY.md §9.2)."""

import re
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from .client import PASSWORD, Server

VIEW = {"width": 1440, "height": 900}
CODE = re.compile(r"mkc1\.[A-Za-z0-9_\-.=]+")


def save(page, out: Path) -> Path:
    raw = out.with_suffix(".raw.png")
    page.screenshot(path=str(raw))
    Image.open(raw).convert("RGB").quantize(256).save(out)
    raw.unlink()
    return out


class Browser:
    """One Chromium, its pages signed in to a lab server, each page and console error kept."""

    def __init__(self):
        self.pw = sync_playwright().start()
        self.chromium = self.pw.chromium.launch()
        self.errors: list[str] = []

    def page(self, server: Server | None = None):
        ctx = self.chromium.new_context(viewport=VIEW, ignore_https_errors=True)
        page = ctx.new_page()
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        if server:
            r = ctx.request.post(
                server.base + "/ui/api/session",
                data={"login": "admin", "password": PASSWORD},
                headers={"Origin": server.base},
            )
            assert r.status == 200, f"the browser's sign-in: {r.status}"
        return page

    def settings(self, server: Server, out: Path) -> Path:
        page = self.page(server)
        page.goto(server.base + "/ui/settings/courier", wait_until="networkidle")
        time.sleep(2)
        save(page, out)
        page.context.close()
        return out

    def pair_apart(self, server: Server, courier_page: str, address: str, shots: Path, log) -> str:
        """Settings › Courier's address set to the NAS's, Pair, the code taken to Courier's page and
        given there, the fingerprints compared, Confirm. Returns the fingerprint both showed."""
        page = self.page(server)
        page.goto(server.base + "/ui/settings/courier", wait_until="networkidle")
        page.locator("input[placeholder*='courier:37376']").fill(address)
        page.get_by_role("button", name="Save").click()
        time.sleep(2)
        save(page, shots / "4-address-saved.png")
        page.get_by_role("button", name=re.compile(r"^Pair(\.\.\.|…)$")).click()
        time.sleep(2)
        _password_if_asked(page)
        save(page, shots / "4-code-shown.png")
        found = CODE.search(page.inner_text("body"))
        assert found, "Pair showed no code"
        code = found.group(0)
        page.get_by_role("button", name="Done").click()
        log(f"Pair showed a code ({code[:9]}…)")

        cp = self.page()
        cp.goto(courier_page, wait_until="networkidle")
        save(cp, shots / "4-courier-page.png")
        cp.locator("input:not([type=hidden])").first.fill(code)
        cp.get_by_role("button", name="Pair").click()
        cp.wait_for_load_state("networkidle")
        time.sleep(1)
        save(cp, shots / "4-courier-page-paired.png")
        text = cp.inner_text("body")
        shown = re.search(r"\b([0-9a-f]{4} [0-9a-f]{4} [0-9a-f]{4} [0-9a-f]{4})\b", text)
        assert shown, f"Courier's page showed no fingerprint: {text[:300]}"
        cp.context.close()
        log(f"Courier's page took the code and shows {shown.group(1)}")

        took, _ = server.wait_courier(
            lambda v: v.get("fingerprint") == shown.group(1),
            60,
            "Settings › Courier showing the page's fingerprint",
        )
        log(f"Settings › Courier shows the same fingerprint after {took:.0f}s")
        server.signin()
        page.reload(wait_until="networkidle")
        time.sleep(1)
        save(page, shots / "4-settings-before-confirm.png")
        page.get_by_role("button", name="Confirm", exact=True).click()
        time.sleep(2)
        _password_if_asked(page)
        time.sleep(2)
        page.reload(wait_until="networkidle")
        time.sleep(2)
        save(page, shots / "4-settings-paired.png")
        page.context.close()
        return shown.group(1)

    def close(self) -> None:
        self.chromium.close()
        self.pw.stop()


def _password_if_asked(page) -> None:
    """An action asking for the password again (S13.7.2) is given it."""
    box = page.query_selector("[role=dialog] input[type=password], dialog input[type=password]")
    if box:
        box.fill(PASSWORD)
        box.press("Enter")
        time.sleep(2)
