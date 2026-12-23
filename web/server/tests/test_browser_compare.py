"""Budgets' Compare and a reserve's month as the budget screen shows them, in headless Chromium
(requirements S7.12.3, S7.10.4): per category what is available, spent and left in each, a
reserve by its balance, the totals, To Budget for an envelope budget, and the lines where the
two part marked; a reserve held in no account reads *in the budget's accounts*."""

from decimal import Decimal

import pytest
from browser import Household, choose, drawn_row, months_back, signed_in
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

TABLE = '[role=grid][aria-label="Budgets compared"]'
# Each budget's To Budget, beneath the grid.
TO_BUDGET = '.kv > div:has-text("To Budget")'


def dollars(v: Decimal, signed: bool = False) -> str:
    sign = ("+" if v > 0 else "−" if v < 0 else "") if signed else ("−" if v < 0 else "")
    return f"{sign}${abs(v):,.2f}"


def compared(h: Household) -> dict:
    """The seeded Household beside its Envelopes, this month, as the server answers it."""
    r = h.c.get(
        f"/ui/api/budgets/{h.budget['id']}/compare",
        params={"other": h.envelope["id"], "month": months_back(0)},
    )
    assert r.status_code == 200, r.text
    return r.json()


def cells(page, row) -> list[str]:
    return [" ".join(t.split()) for t in row.get_by_role("gridcell").all_inner_texts()]


def test_compare_shows_reserves_by_balance_the_totals_to_budget_and_where_they_part(
    browser, household
):
    h = household
    v = compared(h)
    rows = {r["label"]: r for r in v["rows"]}
    page, problems = signed_in(
        browser, h, f"/ui/budgets/{h.budget['id']}/compare", f"{TABLE} >> text=Total"
    )
    choose(page, "#f-compared-with", h.envelope["id"])
    # Settled on the envelope budget's answer: the one first compared may have a To Budget too.
    expect(page.locator(TO_BUDGET).last).to_contain_text("$")

    def shown(category: str, first: str) -> list[str]:
        """A line's cells, by its category and its first cell's words: its row scrolled to, as
        the lines are each category the household's checking spends in, which its tests add
        to."""
        rows = drawn_row(page, TABLE, category).all()
        return next(c for c in (cells(page, r) for r in rows) if c[0] == first)

    # The reserve: its Left is its balance, unsigned, with its pill; the other budget plans
    # nothing there, so the two part.
    repair = rows["Transportation › Car maintenance"]
    assert repair["balance"] is not None and repair["otherBalance"] is None
    line = shown(
        "Transportation › Car maintenance", "Transportation › Car maintenance reserve differs"
    )
    assert line[3] == dollars(Decimal(repair["balance"]))
    assert line[4:] == ["—", "—", "—"]
    # A line both plan, differently, is marked; its Left is available less spent, signed.
    fun = rows["Entertainment"]
    line = shown("Entertainment", "Entertainment differs")
    left = Decimal(fun["available"]) - Decimal(fun["spent"])
    assert line[1:4] == [
        dollars(Decimal(fun["available"])),
        dollars(Decimal(fun["spent"])),
        dollars(left, signed=True),
    ]

    # The totals, each side's own, a reserve counted by its balance.
    def total(side: str) -> list[Decimal]:
        a, s, b = ("available", "spent", "balance") if side == "a" else (
            "otherAvailable", "otherSpent", "otherBalance")  # fmt: skip
        out = [Decimal(0)] * 3
        for r in v["rows"]:
            if r[a] is not None:
                out[0] += Decimal(r[a])
                out[1] += Decimal(r[s])
                out[2] += Decimal(r[b]) if r[b] is not None else Decimal(r[a]) - Decimal(r[s])
        return out

    ta, tb = total("a"), total("b")
    foot = page.locator(f"{TABLE} .grid-foot [role=row]", has_text="Total")
    assert cells(page, foot)[1:] == [
        dollars(ta[0]), dollars(ta[1]), dollars(ta[2], signed=True),
        dollars(tb[0]), dollars(tb[1]), dollars(tb[2], signed=True),
    ]  # fmt: skip
    # To Budget: a tracking budget has none (its tooltip says why); the envelope budget's is shown.
    assert v["toBudget"] is None and v["otherToBudget"] is not None
    to_budget = [" ".join(t.split()) for t in page.locator(TO_BUDGET).all_inner_texts()]
    assert to_budget == [
        f"{h.budget['name']}: To Budget none",
        f"{h.envelope['name']}: To Budget {dollars(Decimal(v['otherToBudget']), signed=True)}",
    ]
    tip = page.locator(f"{TABLE} .pill:has-text('differs')").first.get_attribute("data-tip")
    assert tip == "The two budgets part on this line."
    assert problems == []
    page.close()


def test_a_line_both_budgets_plan_alike_is_not_marked(browser, household):
    """Compared with a copy of itself, nothing parts: no line says *differs*, and both To
    Budgets of two tracking budgets say there is none."""
    h = household
    r = h.c.post(
        f"/ui/api/budgets/{h.budget['id']}/copy",
        json={"name": "Compare twin", "method": "tracking", "withMoves": True},
    )
    assert r.status_code == 201, r.text
    twin = r.json()
    page, problems = signed_in(
        browser, h, f"/ui/budgets/{twin['id']}/compare", f"{TABLE} >> text=Total"
    )
    choose(page, "#f-compared-with", h.budget["id"])
    expect(page.locator(f"{TABLE} [role=columnheader]").nth(4)).to_contain_text("Household")
    texts = " ".join((page.locator(TABLE).inner_text() + page.locator(".kv").inner_text()).split())
    assert "differs" not in texts, texts
    assert page.locator('.kv [data-tip="A tracking budget has none"]').count() == 2
    assert problems == []
    page.close()


def test_a_reserve_held_in_no_account_reads_in_the_budgets_accounts(browser, household):
    """S7.10.4: the seeded reserve names no account to hold it."""
    h = household
    page, problems = signed_in(
        browser, h, f"/ui/budgets/{h.budget['id']}/month", ".budget-row >> text=reserve"
    )
    row = page.locator(".budget-row", has_text="Car maintenance")
    assert "in the budget's accounts" in row.inner_text()
    assert problems == []
    page.close()
