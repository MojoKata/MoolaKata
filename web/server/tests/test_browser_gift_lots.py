"""A gift of shares lists the lot it gave in its transaction's dialog, as a sale lists its
picks (requirements S2.3, S7.9.3; GH #863 item 2)."""

import pytest
from browser import grid_named, grid_rows, made, months_back, signed_in
from edits import create, make, saved
from playwright.sync_api import expect

pytestmark = pytest.mark.browser


def test_a_gift_of_shares_shows_the_lot_it_gave_in_its_dialog(browser, household):
    # S7.9.3: shares given from a lot are a transfer out; its dialog lists the lot given, when
    # it was bought, how many were held, their cost and term, and how many were given, to read.
    h = household
    acct = made(make(h.c, "Acct", name="Gift desk", type="brokerage"))
    older, newer = f"{months_back(20)}-03", f"{months_back(4)}-03"
    for day, price in ((older, "100"), (newer, "300")):
        saved(create(h.c, "Txn", accountId=acct["id"], date=day, kind="buy", symbol="IBM",
                     quantity="10", price=price, amount=f"-{int(price) * 10}.00"))  # fmt: skip
    held = h.c.get(f"/ui/api/accounts/{acct['id']}/lots", params={"date": newer})
    lots = held.json()["items"]
    (lot,) = [x for x in lots if x["acquiredOn"] == older]
    org = made(make(h.c, "Orgzn", name="Gift Lots Food Pantry"))
    r = make(h.c, "Dnatn", date=f"{months_back(1)}-03", kind="securities",
             organisationId=org["id"], fromAccountId=acct["id"], lotId=lot["lotId"],
             quantity="4", amount="1200")  # fmt: skip
    assert r.status_code == 200, r.text
    path = f"/ui/accounts/{acct['id']}/transactions"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Gift Lots Food Pantry")'
    )
    page.click(':is(tr, [role=row]):has-text("Gift Lots Food Pantry") .row-tool')
    rows = grid_rows(grid_named(page.locator(".dialog"), "Lots given"))
    expect(rows).to_have_count(1)
    cells = [rows.nth(i).get_by_role("gridcell").all_inner_texts() for i in range(rows.count())]
    # Quantities as a sale's lots show them, as people write them (no trailing ".0").
    assert cells == [[older, "10", "$1,000.00", "long", "4"]], cells
    assert page.locator('.dialog [aria-label^="Take from the lot"]').count() == 0
    assert problems == []
    page.close()
