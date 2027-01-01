"""Privacy mode (requirements S12.3), in headless Chromium: with it on, every screen and tab
the seeded household opens shows no amount in the clear. Each amount is drawn by the one
component that carries the blur (`Amt`, its `.amt`), so a dollar figure in a screen's text or
a tooltip outside one is an amount the eye would leave readable over a shoulder. The server's
lines that name amounts send them as data, drawn the same way; a dropdown, which can't blur part
of an option, shows its options' names alone and the chosen one's amount beside it."""

import json
import re
from decimal import Decimal

import pytest
from browser import choices, months_back, press_in_dialog, signed_in, wait
from edits import giving_plan, saved

pytestmark = pytest.mark.browser

# Each screen's own text read for a dollar figure outside `.amt`, and each tooltip (`title`,
# `data-tip`), which can't blur part of itself, and each dropdown's options. The help pane is
# left out: a guide's figures ($1 of tolerance) are no one's money.
LEAKS = r"""() => {
  const re = /[$]\s?\d/;
  const main = document.querySelector('main');
  const out = [];
  for (const el of main.querySelectorAll('*')) {
    if (el.closest('.amt, .help')) continue;
    const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent)
      .join('');
    if (re.test(own) && el.getClientRects().length) out.push(own.trim().slice(0, 90));
    for (const a of ['title', 'data-tip']) {
      const t = el.getAttribute(a);
      if (t && re.test(t)) out.push(`${a}: ${t.slice(0, 90)}`);
    }
  }
  return out;
}"""

SCREENS = [
    "/ui/",
    "/ui/accounts",
    "/ui/transactions",
    "/ui/portfolios",
    "/ui/positions",
    "/ui/budgets",
    "/ui/projections",
    "/ui/gifts",
    "/ui/giving",
    "/ui/taxes",
    "/ui/documents",
    "/ui/watchlist",
    "/ui/activity",
    "/ui/alerts",
]


def tabs(page) -> list[str]:
    """The tabs the screen shows, as addresses."""
    return page.eval_on_selector_all(
        "main [role=tablist] a[href]", "as => as.map((a) => a.getAttribute('href'))"
    )


def settled(page, problems, path: str) -> None:
    page.goto(page.url.split("/ui/")[0] + path)
    wait(page, "main", problems)
    page.wait_for_load_state("networkidle")
    wait(page, "main", problems)


def test_privacy_mode_leaves_no_amount_in_the_clear_on_any_screen(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.evaluate("localStorage.setItem('mk-privacy', 'true')")
    accounts = h.c.get("/ui/api/accounts").json()["items"]
    portfolios = h.c.get("/ui/api/portfolios").json()["items"]
    projections = h.c.get("/ui/api/projections").json()["items"]
    paths = [
        *SCREENS,
        *(f"/ui/accounts/{a['id']}" for a in accounts),
        *(f"/ui/portfolios/{p['id']}" for p in portfolios),
        *(f"/ui/projections/{p['id']}" for p in projections),
    ]
    seen, found = set(), {}
    while paths:
        path = paths.pop(0)
        if path in seen:
            continue
        seen.add(path)
        settled(page, problems, path)
        assert page.evaluate("document.body.classList.contains('privacy')"), path
        leaks = page.evaluate(LEAKS)
        if leaks:
            found[path] = leaks
        paths.extend(t for t in tabs(page) if t not in seen)
    assert not found, json.dumps(found, indent=1, ensure_ascii=False)
    assert problems == []
    page.close()


def private(page, problems, path: str, on: bool) -> None:
    page.evaluate(f"localStorage.setItem('mk-privacy', '{'true' if on else 'false'}')")
    settled(page, problems, path)


def move_dialog(page, problems, h) -> None:
    page.goto(f"{h.base}/ui/budgets/{h.budget['id']}/month")
    wait(page, "h3:has-text('Moves in') button:has-text('Move')", problems)
    page.click("h3:has-text('Moves in') button:has-text('Move')")
    wait(page, ".dialog #f-from", problems)


def test_a_dropdowns_amounts_stand_beside_it_in_privacy_mode(browser, household):
    """S12.3.2: with privacy mode off, a move's From lists each category with what it has
    left; on, the names alone, and the chosen one's amount beside the list, blurred."""
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    private(page, problems, "/ui/", False)
    move_dialog(page, problems, h)
    names = choices(page, ".dialog #f-from")
    assert any(re.search(r": \$[\d,]+\.\d\d (left|over)$", n) for n in names), names
    blur = "e => getComputedStyle(e).filter"
    field = page.locator(".dialog #f-from")
    field.click()
    amount = page.get_by_role("listbox").locator("[role=option] .amt").first
    amount.wait_for()
    assert "blur" not in amount.evaluate(blur)
    field.press("Escape")
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    private(page, problems, "/ui/", True)
    move_dialog(page, problems, h)
    # S12.3.2: the options keep their words, each amount in them blurred, in the list and in
    # the field showing the chosen one.
    assert choices(page, ".dialog #f-from") == names
    field.click()
    amounts = page.get_by_role("listbox").locator("[role=option] .amt")
    amounts.first.wait_for()
    assert amounts.count() and all("blur" in a.evaluate(blur) for a in amounts.all())
    field.press("Escape")
    chosen = field.locator(".pick-shown .amt")
    if chosen.count():
        assert "blur" in chosen.evaluate(blur)
    assert problems == []
    page.close()


def test_the_servers_lines_draw_their_amounts_blurred_and_in_the_persons_format(browser, household):
    """S12.3.1: the Dashboard's line on giving behind pace comes as words and an amount; the
    amount is drawn as one, in whole dollars as its place says, and blurred in privacy mode."""
    h = household
    # An income the household's donations are behind the pace to on any day, January 1 too,
    # when the pace is a day's share of the year's target.
    year = int(months_back(0)[:4])
    saved(giving_plan(h.c, year, income="185000000"))
    try:
        _the_giving_line_drawn(browser, h)
    finally:
        saved(giving_plan(h.c, year, income="185000"))


def _the_giving_line_drawn(browser, h) -> None:
    (line,) = [
        a["text"]
        for a in h.c.get("/ui/api/dashboard").json()["attention"]
        if a["kind"] == "giving-behind"
    ]
    assert line["text"].startswith("Giving is $") and line["code"] == "headline.giving-behind"
    whole = f"${round(Decimal(str(line['values']['behind']))):,}"
    page, problems = signed_in(browser, h, "/ui/", "main")
    private(page, problems, "/ui/", True)
    wait(page, "text=behind pace", problems)
    row = page.locator(".list-item", has_text="behind pace")
    assert row.locator(".amt").inner_text() == whole
    assert "blur" in row.locator(".amt").evaluate("e => getComputedStyle(e).filter")
    assert f"Giving is {whole} behind pace" in row.inner_text()
    assert problems == []
    page.close()
