"""A physical asset's item dialog driven in headless Chromium through its refusals and a reload
(requirements S1.10.4, S1.10.6, S12.15.4, S12.15.5): a residence period refused at both its
ends says both on its line; a valuation or an improvement refused twice over says each
refusal on its line; after a change made elsewhere, Reload shows the item as it now stands,
each of its documents by its name."""

import json

import pytest
from browser import made, signed_in, wait
from edits import edit, make
from test_browser_cov_documents import uploaded  # noqa: F401 (a fixture)
from test_browser_cov_items import opened, tab
from test_documents import png, upload

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_item_refusals")]

READ_ONLY = msg.text("share-read-only", {"what": "account"})


def home(h, account: str, name: str, acquired: str = "2020-06-01") -> tuple[dict, dict]:
    homes = made(make(h.c, "Acct", name=account, type="real-estate"))
    it = made(make(h.c, "Item", accountId=homes["id"], name=name, acquiredOn=acquired,
                   costBasis="100000"))  # fmt: skip
    return homes, it


def test_a_residence_line_refused_at_both_its_ends_says_both(browser, household):
    h = household
    homes, cabin = home(h, "Cov cabins", "Lake cabin", acquired="1990-06-01")
    r = edit(h.c, "Item", f"/ui/api/items/{cabin['id']}", confirm=True, soldOn="1991-02-01",
             proceeds="120000", saleFees="0")  # fmt: skip
    assert r.status_code == 200, r.text
    path = f"/ui/accounts/{homes['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Lake cabin") .row-tool'
    )
    opened(page, problems, "Lake cabin")
    page.fill("#x-lived-from", "1990-01-01")
    page.fill("#x-lived-until", "1991-06-01")
    page.click('.dialog button:has-text("Add Period")')
    page.click(".dialog footer button.primary")
    line = page.locator('.dialog .list-item:has(button[aria-label^="Change You, "])')
    wait(page, '.dialog .list-item:has(button[aria-label^="Change You, "]) .err', problems)
    said = line.locator(".err").inner_text()
    assert all(msg.text(c) in said for c in ("date-before-acquired", "date-after-sold")), said
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_a_line_refused_twice_over_says_each_refusal(browser, household):
    """A valuation and an improvement refused at their date, then refused whole (the account
    read only by the next save): each line says both."""
    h = household
    homes, _ = home(h, "Cov bungalows", "Bay bungalow")
    path = f"/ui/accounts/{homes['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Bay bungalow") .row-tool'
    )
    opened(page, problems, "Bay bungalow")
    tab(page, problems, "Valuation")
    ahead = "2999-01-01"
    page.fill("#x-valuation-value", "350000")
    page.fill("#x-valuation-date", ahead)
    page.click('.dialog button:has-text("Add"):not(:has-text("Improvement"))')
    page.fill("#x-improvement-description", "Cov deck")
    page.fill("#x-improvement-amount", "5000")
    page.fill("#x-improvement-date", ahead)
    page.click('.dialog button:has-text("Add Improvement")')
    page.click(".dialog footer button.primary")
    wait(page, '.dialog .list-item:has-text("Cov deck") .err', problems)

    def refused_whole(route):
        ops = json.loads(route.request.post_data)["ops"]
        errors = [{"field": None, "code": "share-read-only", "message": READ_ONLY,
                   "id": op["id"]} for op in ops]  # fmt: skip
        body = {"status": 403, "code": "share-read-only", "detail": READ_ONLY,
                "errorId": "err_t", "errors": errors}  # fmt: skip
        route.fulfill(status=403, content_type="application/problem+json", body=json.dumps(body))

    page.route("**/ui/api/save", refused_whole)
    page.get_by_role("button", name="Record Sale…").click()
    page.click(".dialog footer button.primary")
    wait(page, f'.dialog .list-item:has-text("Cov deck") .err:has-text("{READ_ONLY}")', problems)
    for line in ("Cov deck", "Estimate"):
        said = page.locator(".dialog .list-item", has_text=line).locator(".err").inner_text()
        assert said == f"{msg.text('date-today-or-earlier-required')} {READ_ONLY}", line
    assert [p for p in problems if not p.startswith(("422 for", "403 for"))] == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_reload_after_a_change_elsewhere_names_each_document(browser, household, uploaded):  # noqa: F811
    """S12.15.5: the item changed meanwhile (a document kept with it), Save says so and Reload
    reads it again: the document is listed by its file's name."""
    h = household
    coll = made(make(h.c, "Acct", name="Cov coins", type="collectibles"))
    coin = made(make(h.c, "Item", accountId=coll["id"], name="Double eagle",
                     acquiredOn="2018-03-01", costBasis="2500"))  # fmt: skip
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Double eagle") .row-tool'
    )
    opened(page, problems, "Double eagle")
    page.fill("#f-name", "Double eagle 1907")
    r = upload(h.c, png((150, 120, 20)), name="eagle.png")
    assert r.status_code in (200, 201), r.text
    kept = edit(h.c, "Item", f"/ui/api/items/{coin['id']}", documentIds=[r.json()["id"]])
    assert kept.status_code == 200, kept.text
    page.click(".dialog footer button.primary")
    reload = page.locator(".dialog footer").get_by_role("button", name="Reload")
    reload.wait_for()
    reload.click()
    wait(page, ".dialog footer button.primary:enabled", problems)
    # Its photos and documents follow its fields on the General tab (S1.10.6).
    wait(page, '.dialog .list-item:has-text("eagle.png")', problems)
    assert page.locator('.dialog button[aria-label="Remove eagle.png"]').count() == 1
    assert [p for p in problems if not p.startswith("412 for")] == []
    page.close()
    # Let go of the document, so its document can be deleted.
    assert edit(h.c, "Item", f"/ui/api/items/{coin['id']}", documentIds=[]).status_code == 200
