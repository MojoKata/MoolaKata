"""Privacy mode (requirements S12.3), in headless Chromium: with it on, every screen and tab
the seeded household opens shows no amount in the clear. Each amount is drawn by the one
component that carries the blur (`Amt`, its `.amt`), so a dollar figure in a screen's text or
a tooltip outside one is an amount the eye would leave readable over a shoulder."""

import json

import pytest
from browser import signed_in, wait

pytestmark = pytest.mark.browser

# Each screen's own text read for a dollar figure outside `.amt`, and each native tooltip
# (`title`, which nothing can blur). A styled tooltip (`data-tip`) draws its amounts as such.
# The help pane is left out: a guide's figures ($1 of tolerance) are no one's money.
LEAKS = r"""() => {
  const re = /[$]\s?\d/;
  const main = document.querySelector('main');
  const out = [];
  for (const el of main.querySelectorAll('*')) {
    if (el.closest('.amt, .help')) continue;
    const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent)
      .join('');
    if (re.test(own) && el.getClientRects().length) out.push(own.trim().slice(0, 90));
    const t = el.getAttribute('title');
    if (t && re.test(t)) out.push(`title: ${t.slice(0, 90)}`);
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
    "/ui/receipts",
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


def test_a_tooltips_amounts_are_blurred_in_privacy_mode(browser, household):
    """S12.3: a styled tooltip that names an amount draws it as one, blurred with the rest."""
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.evaluate("localStorage.setItem('mk-privacy', 'true')")
    settled(page, problems, "/ui/")
    page.evaluate(
        """() => {
      const b = document.createElement('button');
      b.id = 'tp-tip';
      b.dataset.tip = 'Owed $1,234.50, due −$12 later';
      document.querySelector('main').append(b);
    }"""
    )
    page.hover("#tp-tip")
    wait(page, ".tooltip .amt", problems)
    amounts = page.locator(".tooltip .amt").all_inner_texts()
    assert amounts == ["$1,234.50", "−$12"]
    assert "blur" in page.evaluate(
        "getComputedStyle(document.querySelector('.tooltip .amt')).filter"
    )
    assert problems == []
    page.close()
