"""A receipt's reading that lands while its dialog holds a person's change (requirements S9.8.4,
S13.8.6): the dialog shows the reading as it comes, keeping the change, and Save goes in against
the version the dialog read, as the reading moves only the receipt's back-end counter."""

import pytest
from browser import signed_in, wait
from playwright.sync_api import expect
from test_browser_cov_receipts import uploaded  # noqa: F401 (a fixture)
from test_receipts import png

from moolakata.dev.waits import eventually, until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("receipt_reading_while_open")]


def _read(h, path: str, what: str) -> dict:
    eventually(
        lambda: h.c.get(path).json()["readStatus"] not in ("waiting", "reading"),
        timeout=60,
        what=what,
    )
    return h.c.get(path).json()


def test_a_reading_that_lands_while_a_change_is_open_shows_and_save_goes_in(
    browser,
    household,
    uploaded,  # noqa: F811
):
    h = household
    page, problems = signed_in(browser, h, "/ui/receipts", ".receipts .receipt")
    page.locator("#f-receipt-files").set_input_files(
        {"name": "open.png", "mimeType": "image/png", "buffer": png((30, 60, 200))}
    )
    wait(page, ".dialog footer", problems)
    rid = next(r["id"] for r in h.c.get("/ui/api/receipts", params={"limit": 500}).json()["items"]
               if r["fileName"] == "open.png")  # fmt: skip
    path = f"/ui/api/receipts/{rid}"
    first = _read(h, path, "the uploaded receipt read")
    dialog = page.locator(".dialog")
    expect(dialog.get_by_text("Being read on the server")).to_have_count(0)
    page.locator("#f-receipt-notes").fill("Lunch with Lisa")
    got = []
    page.on(
        "response", lambda r: r.url.endswith(path) and r.request.method == "GET" and got.append(r)
    )
    # Read again by another of their pages: its reading lands while the change is open.
    assert h.c.post(f"{path}/read").status_code in (200, 202)
    again = _read(h, path, "the receipt read again")
    assert again["version"] == first["version"]
    assert again["versionBackEnd"] > first["versionBackEnd"]
    until(
        page,
        lambda: any(r.json()["versionBackEnd"] == again["versionBackEnd"] for r in got),
        timeout=60,
        what="the dialog's receipt as read again",
    )
    expect(dialog.get_by_text("Being read on the server")).to_have_count(0)
    expect(page.locator("#f-receipt-notes")).to_have_value("Lunch with Lisa")
    dialog.locator("footer").get_by_role("button", name="Save").click()
    page.locator(".toast", has_text="Saved").wait_for()
    wait(page, ".dialog", problems, state="detached")
    assert h.c.get(path).json()["notes"] == "Lunch with Lisa"
    assert problems == []
    page.close()
