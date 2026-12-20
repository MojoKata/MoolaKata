"""A loan's screens driven in headless Chromium (requirements S1.9, S6.10): the Payoff tab with
each kind of extra and what it comes to, a plan saved, followed, shown again and deleted; the
Schedule tab; a loan with no terms, one paid off, a HELOC in its draw period, an ARM's assumed
rates; the terms form's refusals, its resets and recasts; the servicer's balance; a payment's
split corrected. What the screen shows is checked against what the API works out for the same
plan. Each test's loans are deleted again, so the shared household's figures stay as they were.
"""

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

import pytest
from browser import (
    GRID_ROWS,
    choices,
    choose,
    expect_choice,
    made,
    months_back,
    picked,
    signed_in,
    value_of,
    wait,
)
from edits import loan_payment, make, plain, remove, saved, terms

from moolakata import paths
from moolakata.dev.waits import until

pytestmark = pytest.mark.browser

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
RESULTS = '.card:has(h3:text("Balance: The Schedule against Your Plan"))'
SAVED = '.card:has(h3:text("Saved Plans"))'
# The schedules, on the grid (#932): drawn as they come into view, so read whole by every_row.
PLAN = '[role=grid][aria-label="The schedule with your plan"]'
PLAN_ROWS = f"{PLAN} {GRID_ROWS}"
SCHEDULE = '[role=grid][aria-label="Amortization schedule"]'
SCHEDULE_ROWS = f"{SCHEDULE} {GRID_ROWS}"

# Each row of a flowing grid, its cells' words: the page's scrolling part is scrolled through
# it, since the grid draws only the rows in view, and the rows met are kept by their place.
EVERY_ROW = """async (grid) => {
  let page = grid.parentElement;
  while (page && !/auto|scroll/.test(getComputedStyle(page).overflowY)) page = page.parentElement;
  page = page || document.scrollingElement;
  const frame = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const met = new Map();
  const read = () => {
    for (const row of grid.querySelectorAll('.grid-item > .grid-row:not(.loading)')) {
      met.set(+row.getAttribute('aria-rowindex'),
        [...row.querySelectorAll('[role=gridcell]')].map((c) => c.innerText));
    }
  };
  page.scrollTop = 0;
  await frame();
  read();
  for (let last = -1; page.scrollTop !== last;) {
    last = page.scrollTop;
    page.scrollTop += Math.max(100, page.clientHeight / 2);
    await frame();
    read();
  }
  page.scrollTop = 0;
  await frame();
  return [...met.entries()].sort((a, b) => a[0] - b[0]).map(([, cells]) => cells);
}"""


def money(v, cents: bool = True) -> str:
    """An amount as the screen shows it: "$1,234.56", or "$1,235" without cents."""
    d = Decimal(str(v))
    a = abs(d)
    if cents:
        out = f"${a.quantize(Decimal('0.01')):,}"
    else:
        out = f"${a.quantize(Decimal('1'), rounding=ROUND_HALF_UP):,}"
    return ("−" + out) if d < 0 and out not in ("$0", "$0.00") else out


def day(iso: str) -> str:
    """ "2054-01-01" as "Jan 1, 2054"."""
    y, m, d = iso[:10].split("-")
    return f"{MONTHS[int(m) - 1]} {int(d)}, {y}"


def month(iso: str | None) -> str:
    """ "2054-01-01" as "Jan 2054"; none as a dash."""
    if not iso:
        return "—"
    y, m, _ = iso.split("-")
    return f"{MONTHS[int(m) - 1]} {y}"


def ahead(n: int) -> str:
    """The first of the month `n` months from now, as 2027-01-01."""
    return f"{months_back(-n)}-01"


def flat(text: str) -> str:
    return " ".join(text.split())


@pytest.fixture
def new_loan(household):
    """A loan account made for one test, with its terms when given; deleted after it."""
    c = household.c
    ids = []

    def new(name: str, type: str = "mortgage", **values) -> dict:
        a = made(make(c, "Acct", name=name, type=type))
        ids.append(a["id"])
        if values:
            saved(terms(c, a["id"], **values))
        return a

    new.ids = ids
    yield new
    for i in ids:
        r = c.get(f"/ui/api/accounts/{i}")
        if r.status_code == 200:
            made(remove(c, "Acct", r.json(), confirm=True))


def fixed(new_loan, name: str) -> dict:
    """A fixed-rate mortgage of $300,000 at 6% made this month, with escrow for its taxes: its
    first payment is next month's."""
    return new_loan(name, principal="300000", startDate=f"{months_back(0)}-01", termMonths=360,
                    rate="6", escrowTax="300")  # fmt: skip


def plan(h, a: dict, **body) -> dict:
    """What the API works out for a plan, as the Payoff tab sends it."""
    r = h.c.post(f"/ui/api/accounts/{a['id']}/loan/payoff", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def planner(browser, h, a: dict):
    return signed_in(browser, h, f"/ui/accounts/{a['id']}/payoff", f"{RESULTS} .kv")


def worked_out(page, problems, act) -> None:
    """`act` changes the plan, and leaving the field takes it (S12.18.4); then its answer, and
    the page settled."""
    with page.expect_response(lambda r: "/loan/payoff" in r.url):
        act()
        page.keyboard.press("Tab")
    wait(page, f"{RESULTS} .kv", problems)


def figure(page, label: str) -> str:
    return page.locator(f'{RESULTS} .kv > div:has(.k:text-is("{label}")) .v').inner_text()


def assert_outcome(page, r: dict) -> None:
    """The figures beside the chart are the plan's, as the API worked them out."""
    p, s = r["plan"], r["schedule"]
    assert figure(page, "Paid off") == month(p["payoffDate"])
    scheduled = page.locator(f'{RESULTS} .kv > div:has(.k:text-is("Paid off")) .small')
    assert scheduled.inner_text() == f"scheduled {month(s['payoffDate'])}"
    assert figure(page, "Months saved") == str(p["monthsSaved"])
    assert figure(page, "Interest saved") == money(p["interestSaved"], cents=False)
    assert figure(page, "Interest still to pay") == money(p["interest"], cents=False)
    assert figure(page, "Total paid") == money(p["paid"], cents=False)


def invested_notice(r: dict, label: str) -> str:
    p, i = r["plan"], r["invested"]
    pct = f"{Decimal(str(i['rate'])).normalize():f}%"
    return (
        f"Investing the same {money(i['contributed'], False)} in {label} at {pct} a year "
        f"instead would be worth about {money(i['value'], False)} by {month(p['payoffDate'])}, "
        f"against {money(p['interestSaved'], False)} of interest saved."
    )


def tab(page, problems, name: str, ready: str) -> None:
    """Another of the account's tabs, as its link opens it: the same page, so what it ran
    before counts too."""
    page.get_by_role("tab", name=name).click()
    wait(page, ready, problems)


def value(page, selector: str) -> Decimal:
    """An amount as its field holds it, its grouping commas aside (S12.18.8)."""
    return Decimal(page.locator(selector).input_value().replace(",", ""))


def iso(shown: str) -> str:
    """A date as its field shows it (`Nov 13, 2026`, S12.18.10), as the API holds it."""
    return dt.datetime.strptime(shown, "%b %d, %Y").date().isoformat()


def every_row(page, grid: str) -> list[list[str]]:
    """Each row of the grid, its cells' words, the rows out of view too."""
    return page.locator(grid).evaluate(EVERY_ROW)


def extras(page) -> list[tuple[str, str]]:
    """The plan's schedule shown: each row's due date and its extra."""
    return [(cells[0], cells[3]) for cells in every_row(page, PLAN)]


# ---------- the Payoff tab ----------


def test_an_empty_plan_shows_the_schedule(browser, household, new_loan):
    h = household
    a = fixed(new_loan, "Payoff empty mortgage")
    r = plan(h, a)
    page, problems = planner(browser, h, a)
    assert_outcome(page, r)
    assert figure(page, "Months saved") == "0" and figure(page, "Interest saved") == "$0"
    assert month(r["plan"]["payoffDate"]) == month(r["schedule"]["payoffDate"])
    card = page.locator(RESULTS)
    assert card.locator(".legend").inner_text().split() == ["Schedule", "With", "your", "plan"]
    assert flat(page.locator(SAVED).inner_text()).startswith("Saved Plans No saved plans")
    # The plan's schedule, shown and hidden again: no extra on any row.
    page.get_by_role("button", name="Show the Plan’s Schedule").click()
    wait(page, PLAN_ROWS, problems)
    shown = extras(page)
    assert len(shown) == len(r["planRows"])
    assert shown[0][0] == day(r["planRows"][0]["date"])
    assert {x for _, x in shown} == {"—"}
    page.get_by_role("button", name="Hide the Plan’s Schedule").click()
    wait(page, PLAN_ROWS, problems, state="detached")
    assert problems == []
    page.close()


def test_an_empty_plan_asks_for_an_overpayment(browser, household, new_loan):
    h = household
    a = fixed(new_loan, "Payoff unchanged mortgage")
    page, problems = planner(browser, h, a)
    card = page.locator(RESULTS)
    try:
        assert "Investing the same" not in card.inner_text()
        assert "No overpayment in the plan" in card.inner_text()
        assert problems == []
    finally:
        page.close()


def test_a_monthly_extra_from_and_until_and_where_it_would_be_invested(
    browser, household, new_loan
):
    h = household
    a = fixed(new_loan, "Payoff monthly mortgage")
    start, until = ahead(2), ahead(7)
    page, problems = planner(browser, h, a)
    worked_out(page, problems, lambda: page.fill("#f-extra-each-month", "$1,000"))
    worked_out(page, problems, lambda: page.fill("#f-monthly-from", start))
    worked_out(page, problems, lambda: page.fill("#f-monthly-until", until))
    r = plan(h, a, monthly="1000", monthlyFrom=start, monthlyUntil=until)
    assert r["plan"]["monthsSaved"] > 0
    assert_outcome(page, r)
    notice = page.locator(f'{RESULTS} .notice:has-text("Investing the same")')
    assert flat(notice.inner_text()) == invested_notice(r, "US stocks")
    # Six payments carry it, from the first due on or after its start to the last before its end.
    page.get_by_role("button", name="Show the Plan’s Schedule").click()
    wait(page, PLAN_ROWS, problems)
    carried = [(d, x) for d, x in extras(page) if x != "—"]
    assert carried == [(day(ahead(n)), "$1,000.00") for n in range(2, 8)]
    # Invested in another class, at its own expected return.
    classes = h.c.get("/ui/api/assumptions").json()["classes"]
    other, label = next((k, v) for k, v in classes if k != "usStocks")
    worked_out(page, problems, lambda: choose(page, "#f-invest-class", other))
    r = plan(h, a, monthly="1000", monthlyFrom=start, monthlyUntil=until, investClass=other)
    assert flat(notice.inner_text()) == invested_notice(r, label)
    assert problems == []
    page.close()


def test_a_yearly_extra_goes_with_the_payment_of_its_month(browser, household, new_loan):
    h = household
    a = fixed(new_loan, "Payoff yearly mortgage")
    page, problems = planner(browser, h, a)
    worked_out(page, problems, lambda: page.fill("#f-extra-once-a-year", "5000"))
    worked_out(page, problems, lambda: choose(page, "#f-yearly-month", "3"))
    r = plan(h, a, yearly="5000", yearlyMonth=3)
    assert_outcome(page, r)
    assert r["plan"]["monthsSaved"] > 0
    page.get_by_role("button", name="Show the Plan’s Schedule").click()
    wait(page, PLAN_ROWS, problems)
    carried = [(d, x) for d, x in extras(page) if x != "—"]
    assert len(carried) >= 5
    # Every one a March payment, of $5,000 but the last, which pays off what is left.
    assert all(d.startswith("Mar 1,") for d, _ in carried)
    assert {x for _, x in carried[:-1]} == {"$5,000.00"}
    assert problems == []
    page.close()


def test_lump_sums_shorten_the_loan_or_recast_it(browser, household, new_loan):
    h = household
    a = fixed(new_loan, "Payoff lumps mortgage")
    first, second = ahead(4), ahead(16)
    page, problems = planner(browser, h, a)
    add = page.get_by_role("button", name="Add a Lump Sum")
    for i, (when, amount) in enumerate([(first, "20000"), (second, "10000")]):
        add.click()
        page.fill(f"#x-lump-date-{i}", when)
        worked_out(page, problems, lambda i=i, amount=amount: page.fill(f"#x-lump-amount-{i}",
                                                                         amount))  # fmt: skip
    lumps = [{"date": first, "amount": "20000"}, {"date": second, "amount": "10000"}]
    assert_outcome(page, plan(h, a, lumps=lumps))
    assert page.locator("#f-recast-fee").count() == 0
    worked_out(page, problems, lambda: page.click("#f-recast-after-the-lump-sums"))
    worked_out(page, problems, lambda: page.fill("#f-recast-fee", "250"))
    r = plan(h, a, lumps=lumps, recast=True, recastFee="250")
    p, rc = r["plan"], r["recast"]
    assert_outcome(page, r)
    card = page.locator(RESULTS)
    assert "Recast" in card.locator(".legend").inner_text()
    rows = card.locator('table:has(caption:text("Shortening the loan")) tbody tr')
    shorten = rows.nth(0).locator("td").all_inner_texts()
    recast = rows.nth(1).locator("td").all_inner_texts()
    assert shorten == ["Shorten the loan", money(p["paymentAfter"]), month(p["payoffDate"]),
                       money(p["interestSaved"], False)]  # fmt: skip
    assert recast == ["Recast · $500.00 in fees", money(rc["paymentAfter"]),
                      month(rc["payoffDate"]), money(rc["interestSaved"], False)]  # fmt: skip
    # Recast, the payment drops and the payoff date stays; shortened, it ends sooner.
    assert Decimal(str(rc["paymentAfter"])) < Decimal(str(p["paymentAfter"]))
    assert rc["payoffDate"] == r["schedule"]["payoffDate"] > p["payoffDate"]
    # The second lump sum taken away, and the recast without a fee.
    drop = page.get_by_role("button", name="Remove the lump sum").nth(1)
    worked_out(page, problems, drop.click)
    worked_out(page, problems, lambda: page.fill("#f-recast-fee", ""))
    r = plan(h, a, lumps=lumps[:1], recast=True)
    assert_outcome(page, r)
    assert rows.nth(1).locator("td").first.inner_text() == "Recast"
    assert rows.nth(1).locator("td").nth(1).inner_text() == money(r["recast"]["paymentAfter"])
    assert page.locator("#x-lump-date-1").count() == 0
    assert problems == []
    page.close()


def test_biweekly_payments_and_rounding_each_payment_up(browser, household, new_loan):
    h = household
    a = fixed(new_loan, "Payoff biweekly mortgage")
    page, problems = planner(browser, h, a)
    worked_out(page, problems, lambda: page.click("#f-biweekly-payments"))
    assert page.locator("#f-biweekly-payments").get_attribute("aria-checked") == "true"
    biweekly = plan(h, a, biweekly=True)
    assert biweekly["plan"]["monthsSaved"] > 0
    assert_outcome(page, biweekly)
    worked_out(page, problems, lambda: page.fill("#f-round-to", "100"))
    both = plan(h, a, biweekly=True, roundTo="100")
    assert both["plan"]["monthsSaved"] > biweekly["plan"]["monthsSaved"]
    assert_outcome(page, both)
    # Rounding alone: each payment of $2,098.65 with its escrow made $2,100.
    worked_out(page, problems, lambda: page.click("#f-biweekly-payments"))
    rounded = plan(h, a, roundTo="100")
    assert_outcome(page, rounded)
    page.get_by_role("button", name="Show the Plan’s Schedule").click()
    wait(page, PLAN_ROWS, problems)
    assert extras(page)[0][1] == "$1.35"
    assert problems == []
    page.close()


def test_an_arms_rates_after_today_are_named_as_assumed(browser, household, new_loan):
    h = household
    a = new_loan("Payoff ARM", principal="300000", startDate="2024-01-01", termMonths=360,
                 rate="6", resets=[{"date": "2030-04-01", "rate": "7.125"},
                                   {"date": "2031-04-01", "rate": "7.5"}])  # fmt: skip
    page, problems = planner(browser, h, a)
    warn = page.locator(f"{RESULTS} .notice.warn")
    assert flat(warn.inner_text()) == "Assumed rates: 7.125% from Apr 2030, 7.5% from Apr 2031"
    assert_outcome(page, plan(h, a))
    # Its Overview calls the rate adjustable.
    tab(page, problems, "Overview", '.card.facts:has(h3:has-text("Loan"))')
    rate = page.locator('.card.facts .list-item:has-text("Rate")').inner_text()
    assert flat(rate) == "Rate 6.0% adjustable · monthly amortization"
    assert problems == []
    page.close()


def test_the_plans_refusals_show_at_their_fields(browser, household, new_loan):
    h = household
    a = fixed(new_loan, "Payoff refused mortgage")
    page, problems = planner(browser, h, a)
    worked_out(page, problems, lambda: page.fill("#f-extra-each-month", "100"))
    # A minus isn't one of an amount's characters here: refused, and marked with what it takes.
    page.fill("#f-extra-each-month", "-5")
    extra = page.locator("#f-extra-each-month")
    assert extra.input_value() == "100.00"
    assert extra.get_attribute("data-tip") == "Digits and . only."
    # One that doesn't read is marked when left, and the plan stays as it was worked out.
    extra.fill("1.2.3")
    extra.press("Tab")
    assert extra.get_attribute("data-tip") == "Type an amount, such as 1234.50."
    assert_outcome(page, plan(h, a, monthly="100"))
    extra.fill("100")
    worked_out(page, problems, lambda: page.fill("#f-monthly-from", ahead(6)))
    good = plan(h, a, monthly="100", monthlyFrom=ahead(6))
    worked_out(page, problems, lambda: page.fill("#f-monthly-until", ahead(3)))
    assert page.locator("#f-monthly-until-err").inner_text() == "After the start."
    page.get_by_role("button", name="Add a Lump Sum").click()
    page.fill("#x-lump-date-0", ahead(2))
    worked_out(page, problems, lambda: page.fill("#x-lump-amount-0", "0"))
    assert page.locator("#x-lump-amount-0-err").inner_text() == "More than zero."
    # Each refusal at its field alone, none again below the form; the last figures stay.
    assert page.locator('.card:has(h3:text("Your Plan")) .notice.bad').count() == 0
    assert_outcome(page, good)
    # Corrected, the refusals go and the plan is worked out again.
    worked_out(page, problems, lambda: page.fill("#f-monthly-until", ""))
    worked_out(page, problems, lambda: page.fill("#x-lump-amount-0", "2500"))
    assert page.locator(".field .err").count() == 0
    r = plan(h, a, monthly="100", monthlyFrom=ahead(6), lumps=[{"date": ahead(2),
                                                                "amount": "2500"}])  # fmt: skip
    assert_outcome(page, r)
    assert [p for p in problems if "/loan/payoff" not in p or not p.startswith("422")] == []
    page.close()


def test_a_lump_sum_half_filled_is_left_out_then_refused_at_its_row(browser, household, new_loan):
    """S6.10.1, S12.18.4: a lump sum missing its date or amount is left out of the plan worked
    out, unmarked, while it is filled; a refusal of the one after it lands at that one's row;
    Save plan refuses the half-filled one at its own field and saves nothing."""
    h = household
    a = fixed(new_loan, "Payoff lumps mortgage")
    page, problems = planner(browser, h, a)
    page.get_by_role("button", name="Add a Lump Sum").click()
    page.get_by_role("button", name="Add a Lump Sum").click()
    page.fill("#x-lump-date-0", ahead(3))  # a date only
    page.fill("#x-lump-date-1", ahead(2))
    worked_out(page, problems, lambda: page.fill("#x-lump-amount-1", "0"))
    assert page.locator("#x-lump-amount-1-err").inner_text() == "More than zero."
    assert page.locator("#x-lump-amount-0-err").count() == 0, "not the row left out"
    worked_out(page, problems, lambda: page.fill("#x-lump-amount-1", "5000"))
    assert_outcome(page, plan(h, a, lumps=[{"date": ahead(2), "amount": "5000"}]))
    assert page.locator(".field .err").count() == 0, "a row being filled isn't refused"
    page.fill("#f-plan-name", "Half filled")
    page.click(f'{SAVED} button:has-text("Save Plan")')
    wait(page, "#x-lump-amount-0-err", problems)
    said = page.locator("#x-lump-amount-0-err").inner_text()
    assert said == "A date and an amount, or remove the lump sum."
    assert page.locator("#x-lump-date-0-err, #x-lump-amount-1-err").count() == 0
    saved_plans = h.c.get(f"/ui/api/accounts/{a['id']}/loan/plans").json()["items"]
    assert [p["name"] for p in saved_plans] == []
    # Typed in, the refusal goes; saved, it holds both lump sums.
    worked_out(page, problems, lambda: page.fill("#x-lump-amount-0", "1000"))
    assert page.locator(".field .err").count() == 0
    page.click(f'{SAVED} button:has-text("Save Plan")')
    wait(page, f'{SAVED} .list-item:has-text("Half filled")', problems)
    [p] = h.c.get(f"/ui/api/accounts/{a['id']}/loan/plans").json()["items"]
    assert [(x["date"], float(x["amount"])) for x in p["inputs"]["lumps"]] == [
        (ahead(3), 1000),
        (ahead(2), 5000),
    ]
    assert [x for x in problems if not x.startswith("422")] == []
    page.close()


def test_a_plan_saved_followed_shown_again_and_deleted(browser, household, new_loan):
    h = household
    a = fixed(new_loan, "Payoff saved mortgage")
    page, problems = planner(browser, h, a)
    worked_out(page, problems, lambda: page.fill("#f-extra-each-month", "200"))
    page.get_by_role("button", name="Add a Lump Sum").click()
    page.fill("#x-lump-date-0", ahead(5))
    worked_out(page, problems, lambda: page.fill("#x-lump-amount-0", "15000"))
    worked_out(page, problems, lambda: page.click("#f-recast-after-the-lump-sums"))
    worked_out(page, problems, lambda: page.fill("#f-recast-fee", "300"))
    page.fill("#f-plan-name", "Extra $200 and a bonus")
    page.get_by_role("button", name="Save Plan").click()
    wait(page, '.toast:has-text("Plan saved")', problems)
    wait(page, f'{SAVED} .list-item:has-text("Extra $200 and a bonus")', problems)
    (kept,) = h.c.get(f"/ui/api/accounts/{a['id']}/loan/plans").json()["items"]
    item = page.locator(f"{SAVED} .list-item")
    assert plain(kept["headline"]).startswith("Paid off ")
    assert (
        flat(item.inner_text()) == f"Extra $200 and a bonus {plain(kept['headline'])} Show Follow"
    )
    assert page.locator("#f-plan-name").input_value() == ""
    # Followed from today.
    item.get_by_role("button", name="Follow").click()
    wait(page, '.toast:has-text("Following it from today")', problems)
    wait(page, f'{SAVED} button[aria-pressed="true"]', problems)
    (kept,) = h.c.get(f"/ui/api/accounts/{a['id']}/loan/plans").json()["items"]
    assert kept["following"]
    # The text runs on into the headline: no space is written after the "·".
    since = flat(item.locator(".small").inner_text())
    assert since.startswith(f"the plan you're following, since {day(kept['followingSince'])} ·")
    # With the help pane open, the plan's words keep their width and its buttons go
    # below them, never one word to a line.
    if page.locator(".help .guide").count() == 0:
        page.get_by_role("button", name="Show help (F1)").click()
    wait(page, ".help .guide", problems)
    grow = item.first.locator(".grow")
    assert grow.evaluate("(e) => e.getBoundingClientRect().width") >= 180
    name = grow.evaluate("(e) => e.firstChild.textContent")
    assert "\n" not in grow.inner_text().split("the plan")[0].strip(), name
    assert since.endswith(plain(kept["headline"]))
    # Opened again, the planner starts from the plan being followed.
    tab(page, problems, "Overview", '.card.facts:has-text("Following")')
    following = page.locator('.card.facts .list-item:has-text("Following")').inner_text()
    assert flat(following) == "Following Extra $200 and a bonus · ahead by $0.00"
    tab(page, problems, "Payoff", f"{RESULTS} .kv")
    assert value(page, "#f-extra-each-month") == 200
    assert iso(page.locator("#x-lump-date-0").input_value()) == ahead(5)
    assert value(page, "#x-lump-amount-0") == 15000
    assert page.locator("#f-recast-after-the-lump-sums").get_attribute("aria-checked") == "true"
    assert value(page, "#f-recast-fee") == 300
    assert page.locator("#f-extra-once-a-year").input_value() == ""
    assert_outcome(page, plan(h, a, **kept["inputs"]))
    # Cleared, then Show puts the plan back.
    worked_out(page, problems, lambda: page.fill("#f-extra-each-month", ""))
    worked_out(page, problems, lambda: item.get_by_role("button", name="Show").click())
    assert value(page, "#f-extra-each-month") == 200
    # No longer followed, then deleted.
    item.get_by_role("button", name="Following").click()
    wait(page, '.toast:has-text("No longer following it")', problems)
    wait(page, f'{SAVED} button:text-is("Follow")', problems)
    page.get_by_role("button", name="Delete Extra $200 and a bonus").click()
    wait(page, '.toast:has-text("Extra $200 and a bonus deleted")', problems)
    wait(page, f'{SAVED} .empty:has-text("No saved plans")', problems)
    assert h.c.get(f"/ui/api/accounts/{a['id']}/loan/plans").json()["items"] == []
    assert problems == []
    page.close()


def test_a_late_answer_never_replaces_a_newer_plans(browser, household, new_loan):
    # The answer to $100 a month held back until the one to $200 is in: the screen keeps $200's.
    h = household
    a = fixed(new_loan, "Payoff late mortgage")
    page, problems = planner(browser, h, a)
    held = []
    page.route("**/loan/payoff", lambda route: held.append(route))
    with page.expect_request("**/loan/payoff"):
        page.fill("#f-extra-each-month", "100")
        page.keyboard.press("Enter")
    with page.expect_request("**/loan/payoff"):
        page.fill("#f-extra-each-month", "200")
        page.keyboard.press("Enter")
    # Each request reaches its handler a moment after it is sent.
    until(page, lambda: len(held) == 2, what="both requests held")
    first, second = held
    with page.expect_response(lambda r: r.request == second.request):
        second.continue_()
    with page.expect_response(lambda r: r.request == first.request):
        first.continue_()
    wait(page, f"{RESULTS} .kv", problems)
    page.unroute("**/loan/payoff")
    assert_outcome(page, plan(h, a, monthly="200"))
    assert problems == []
    page.close()


# ---------- a loan's states ----------


def test_a_loan_without_terms_says_where_to_set_them(browser, household, new_loan):
    h = household
    a = new_loan("Termless loan", type="loan")
    summary = '.card:has(h3:text-is("Loan"))'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", f"{summary} .empty")
    # S12.19.2: the empty line, beside the way to its Settings, where the terms are set.
    settings = f"/ui/accounts/{a['id']}/settings"
    assert flat(page.locator(f"{summary} .empty").inner_text()) == "No terms yet Settings"
    assert page.locator(f"{summary} .empty a").get_attribute("href") == settings
    for name in ("Payoff", "Schedule"):
        tab(page, problems, name, 'main .empty:has-text("No terms yet")')
        assert flat(page.locator("main .empty").inner_text()) == "No terms yet Settings"
        assert page.locator("main .empty a").get_attribute("href") == settings
    assert problems == []
    page.close()


def test_a_paid_off_loan(browser, household, new_loan):
    # S1.9.2: the whole balance and its month's interest paid with the first payment.
    h = household
    start = f"{months_back(3)}-01"
    a = new_loan("Paid-off loan", type="loan", principal="1200", startDate=start, termMonths=12,
                 rate="5")  # fmt: skip
    paid = f"{months_back(2)}-01"
    assert loan_payment(h.c, a["id"], paid, "1205").status_code == 200
    v = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()
    assert v["balance"] == 0 and v["nextDate"] is None
    facts = '.card.facts:has(h3:has-text("Loan"))'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", facts)
    text = page.locator(facts).inner_text()
    assert "Next due\n—" in text
    assert f"Paid off\n{month(paid)} · scheduled {month(v['originalPayoff'])}" in text
    assert f"Overpaid\n{money(v['overpaid'])}" in text
    # Its schedule: the one payment, paid, with what it paid beyond the schedule.
    tab(page, problems, "Schedule", SCHEDULE_ROWS)
    rows = page.locator(SCHEDULE_ROWS)
    assert rows.count() == 1
    assert rows.first.locator(".pill.ok").inner_text() == "paid"
    assert rows.first.locator("[role=gridcell]").all_inner_texts() == [
        f"{day(paid)} paid", "$1,205.00", "$1,200.00", "$5.00", money(v["overpaid"]), "$0.00"
    ]  # fmt: skip
    # Nothing left to plan: no payoff date, and nothing an overpayment would save.
    tab(page, problems, "Payoff", f"{RESULTS} .kv")
    assert figure(page, "Paid off") == "—"
    assert figure(page, "Interest still to pay") == "$0"
    assert figure(page, "Months saved") == "0" and figure(page, "Interest saved") == "$0"
    assert problems == []
    page.close()


def test_a_helocs_draw_period_is_interest_only(browser, household, new_loan):
    h = household
    a = new_loan("Draw-period HELOC", type="heloc", principal="50000",
                 startDate=f"{months_back(12)}-01", termMonths=360, rate="8",
                 drawMonths=120)  # fmt: skip
    v = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()
    facts = '.card.facts:has(h3:has-text("Loan"))'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", facts)
    text = page.locator(facts).inner_text()
    assert f"Payment\n$333.33\ninterest only until {day(v['interestOnlyUntil'])}" in text
    # The schedule: interest alone until the draw period ends, all of it on asking. None
    # recorded, the days passed are assumed as scheduled (S1.9.3): three are shown before the
    # next.
    tab(page, problems, "Schedule", SCHEDULE_ROWS)
    rows = every_row(page, SCHEDULE)
    assert len(rows) == 15
    assert page.locator(SCHEDULE_ROWS).first.locator(".pill.info").inner_text() == "assumed"
    assert rows[3] == [day(v["nextDate"]), "$333.33", "$0.00", "$333.33", "—", "$50,000.00"]
    head = page.locator(f"{SCHEDULE} .grid-hlabel").all_inner_texts()
    assert "Escrow and PMI" not in head
    note = page.locator('.toolbar:has(button:text("Show All")) .small').inner_text()
    assert note == f"{len(v['rows'])} payments"
    page.get_by_role("button", name="Show All").click()
    wait(page, 'button:text("Show Fewer")', problems)
    rows = every_row(page, SCHEDULE)
    assert len(rows) == len(v["rows"])
    assert rows[-1][0] == day(v["payoffDate"]) and rows[-1][-1] == "$0.00"
    page.get_by_role("button", name="Show Fewer").click()
    wait(page, 'button:text("Show All")', problems)
    assert len(every_row(page, SCHEDULE)) == 15
    # Its payoff plan: an extra each month during the draw period pays principal down.
    tab(page, problems, "Payoff", f"{RESULTS} .kv")
    worked_out(page, problems, lambda: page.fill("#f-extra-each-month", "250"))
    r = plan(h, a, monthly="250")
    assert r["plan"]["monthsSaved"] > 0
    assert_outcome(page, r)
    assert problems == []
    page.close()


def test_the_schedule_shows_escrow_paid_rows_and_an_overpayment(browser, household, new_loan):
    h = household
    # Paid through this month's due day, so the next row is due ahead whatever today's date:
    # a day left unpaid would show as missed once its 15 days' grace pass (S1.9.3.1).
    a = new_loan("Schedule mortgage", principal="240000", startDate=f"{months_back(2)}-01",
                 termMonths=360, rate="6.5", escrowTax="250", pmi="80")  # fmt: skip
    due = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()
    first, second = f"{months_back(1)}-01", f"{months_back(0)}-01"
    assert loan_payment(h.c, a["id"], first, due["total"]).status_code == 200
    extra = Decimal(str(due["total"])) + 500
    assert loan_payment(h.c, a["id"], second, str(extra)).status_code == 200
    v = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/schedule", SCHEDULE_ROWS)
    head = page.locator(f"{SCHEDULE} .grid-hlabel").all_inner_texts()
    assert head == ["Due", "Payment", "Principal", "Interest", "Escrow and PMI", "Extra",
                    "Balance"]  # fmt: skip
    rows = page.locator(SCHEDULE_ROWS)
    cells = every_row(page, SCHEDULE)
    # The date and its pill are written without a space between them.
    assert [c[0] for c in cells[:3]] == [f"{day(first)} paid", f"{day(second)} paid",
                                         day(v["nextDate"])]  # fmt: skip
    assert rows.nth(1).locator(".pill.ok").inner_text() == "paid"
    dim = [("dim" in (rows.nth(i).get_attribute("class") or "").split()) for i in (0, 2)]
    assert dim == [True, False]
    assert {c[4] for c in cells} == {"$330.00"}
    assert cells[0][5] == "—" and cells[1][5] == "$500.00" and cells[2][5] == "—"
    assert cells[1][1] == money(extra)
    assert problems == []
    page.close()


def test_a_loan_that_cant_be_read_says_so_on_each_tab(browser, household, new_loan):
    h = household
    a = fixed(new_loan, "Unreadable mortgage")
    busy = {
        "type": "about:blank",
        "title": "Unavailable",
        "status": 503,
        "detail": "The server is busy; try again.",
        "code": "busy",
        "errorId": "err_busy",
    }
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", "main .tabs")
    page.route(
        lambda url: url.split("?")[0].endswith(f"/accounts/{a['id']}/loan"),
        lambda route: route.fulfill(status=503, json=busy,
                                    headers={"Content-Type": "application/problem+json"}),
    )  # fmt: skip
    for name in ("Schedule", "Payoff", "Overview"):
        tab(page, problems, name, 'main .notice.bad:has-text("The server is busy")')
        # The message and its error id, which run together: no space is written between them.
        alert = flat(page.locator("main .notice.bad").first.inner_text())
        assert alert.startswith("The server is busy; try again.") and alert.endswith("(err_busy)")
    assert [p for p in problems if not p.startswith("503 for")] == []
    page.close()


# ---------- the terms ----------


def test_the_terms_form_refuses_what_a_loan_cant_be(browser, household, new_loan):
    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", 'button:has-text("New Account")')
    page.click('button:has-text("New Account")')
    page.click('button.type-card:has-text("HELOC")')
    wait(page, "#f-draw-months", problems)
    assert page.locator("#f-draw-months").input_value() == "120"
    assert page.locator("#f-term-months").input_value() == "360"
    page.fill("#f-name", "Refused HELOC")
    # A HELOC may open at $0 (Min fills it in), never below: a minus is no amount's character
    # here, so it is refused as typed and the field marked with what it takes (S12.18.2).
    principal = page.locator("#f-original-principal")
    principal.fill("-5")
    assert principal.input_value() == ""
    assert principal.get_attribute("data-tip") == "Digits and . only."
    page.get_by_role("button", name="Min: $0.00").click()
    assert principal.input_value() == "0.00"
    page.fill("#f-start-date", f"{months_back(6)}-01")
    page.fill("#f-term-months", "700")
    page.fill("#f-interest-rate", "45")
    # Past 40%, the rate is marked when it is left (S12.18.3); the server refuses it at Save.
    page.keyboard.press("Tab")
    assert page.locator("#f-interest-rate").get_attribute("data-tip") == "40% or less."
    page.fill("#f-draw-months", "800")
    page.click(".dialog footer button.primary")
    wait(page, "#f-term-months-err", problems)
    said = {
        f: page.locator(f"#f-{f}-err").inner_text()
        for f in ("term-months", "interest-rate", "draw-months")
    }
    assert said == {
        "term-months": "Between 1 and 600 months.",
        "interest-rate": "Between 0% and 40%.",
        "draw-months": "Shorter than the term.",
    }
    assert page.locator("#f-original-principal-err").count() == 0
    assert page.locator(".dialog").count() == 1
    # Corrected, it is made, with its terms.
    page.fill("#f-original-principal", "40000")
    page.fill("#f-term-months", "300")
    page.fill("#f-interest-rate", "8.25")
    page.fill("#f-draw-months", "120")
    page.click(".dialog footer button.primary")
    page.wait_for_url("**/ui/accounts/Acct_*")
    a = next(x for x in h.c.get("/ui/api/accounts").json()["items"] if x["name"] == "Refused HELOC")
    new_loan.ids.append(a["id"])
    t = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["terms"]
    assert (t["principal"], t["termMonths"], t["rate"], t["drawMonths"]) == (40000, 300, 8.25, 120)
    wait(page, '.card.facts:has-text("interest only until")', problems)
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_a_split_names_each_parts_category_and_whole_refuses_a_blank(browser, household, new_loan):
    """S1.9.7.1: a mortgage's terms name a category for each part of a split payment, the
    shipped ones to start; counted whole, a blank category is refused at Save and **default**
    fills in Loan payments (R3.11); back to split, the parts are as they were."""
    h = household
    a = fixed(new_loan, "Parts mortgage")
    by_path = {x["path"]: x["id"] for x in h.c.get("/ui/api/categories").json()["items"]}
    form = 'form.draft-form:has-text("Loan Terms")'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/settings", form)
    wait(page, "#f-escrow-category", problems)
    shown = {
        f: value_of(page, f"#f-{f}-category")
        for f in ("interest", "escrow", "pmi", "fees", "principal")
    }
    assert shown == {
        "interest": by_path["Loan payments › Interest"],
        "escrow": by_path["Loan payments › Escrow"],
        "pmi": by_path["Loan payments › PMI"],
        "fees": by_path["Loan payments › Fees"],
        "principal": by_path["Loan payments › Principal"],
    }
    # Principal is offered savings categories alone.
    offered = choices(page, "#f-principal-category")
    # Each by its name, under its group (S12.18.16.2).
    assert "Groceries" not in offered and "Emergency fund" in offered
    choose(page, "#f-escrow-category", by_path["Housing › Property tax"])
    page.click(f"{form} button.primary:enabled")
    wait(page, '.toast:has-text("Saved")', problems)
    t = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["terms"]
    assert t["escrowCategoryId"] == by_path["Housing › Property tax"]
    # Whole, its category starts blank and is refused so at Save.
    choose(page, "#f-in-budgets", "whole")
    assert page.locator("#f-escrow-category").count() == 0
    assert picked(page, "#f-budget-category") == ""
    page.click(f"{form} button.primary:enabled")
    wait(page, "#f-budget-category-err", problems)
    said = page.locator("#f-budget-category-err").inner_text()
    assert said in ("The category the whole payment counts in.", "Required.")
    page.get_by_role("button", name="Use the default: Loan payments").click()
    assert picked(page, "#f-budget-category") == by_path["Loan payments"]
    page.click(f"{form} button.primary:enabled")
    wait(page, '.toast:has-text("Saved")', problems)
    t = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["terms"]
    assert (t["budgetCounting"], t["budgetCategoryId"]) == ("whole", by_path["Loan payments"])
    assert t["escrowCategoryId"] == by_path["Housing › Property tax"], "kept while whole"
    choose(page, "#f-in-budgets", "split")
    escrow = page.locator("#f-escrow-category")
    until(page, lambda: value_of(escrow) == by_path["Housing › Property tax"], what="escrow")
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_a_loans_documents_are_uploaded_attached_and_detached_on_its_overview(
    browser, household, new_loan
):
    """S9.3: the loan's Overview keeps its documents other than its statements: one uploaded
    there, one attached from the inbox, each detached again back to the inbox."""
    h = household
    a = fixed(new_loan, "Documents mortgage")
    docs = lambda: [  # noqa: E731
        x["fileName"] for x in h.c.get(f"/ui/api/accounts/{a['id']}/documents").json()["items"]
    ]
    pdf = {"mimeType": "application/pdf", "buffer": b"%PDF-1.4 a note"}
    r = h.c.post("/ui/api/receipts", files={"file": ("note.pdf", b"%PDF-1.4 the note", "a/b")})
    assert r.status_code == 201, r.text
    card = '.card:has(> h3:text-is("Documents"))'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", card)
    wait(page, f'{card} :text("No documents yet")', problems)
    add = page.locator(f'{card} label[for="f-loan-files"]')
    assert add.inner_text().strip() == "Add Document"
    assert add.get_attribute("data-tip") == "Upload and attach a loan document"
    page.set_input_files("#f-loan-files", files=[{"name": "closing.pdf", **pdf}])
    wait(page, f'{card} button:has-text("closing.pdf")', problems)
    assert docs() == ["closing.pdf"]
    choose(page, "#f-attach-document", label="note.pdf")
    wait(page, f'{card} button:has-text("note.pdf")', problems)
    assert docs() == ["closing.pdf", "note.pdf"]
    page.get_by_role("button", name="Detach closing.pdf").click()
    wait(page, f'{card} button:has-text("closing.pdf")', problems, state="detached")
    assert docs() == ["note.pdf"]
    inbox = h.c.get("/ui/api/receipts", params={"show": "inbox"}).json()["items"]
    assert "closing.pdf" in {x["fileName"] for x in inbox}
    assert problems == []
    page.close()


def test_resets_and_recasts_are_typed_in_the_terms(browser, household, new_loan):
    h = household
    a = fixed(new_loan, "Resets mortgage")
    form = 'form.draft-form:has-text("Loan Terms")'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/settings", form)
    resets = page.locator('.mt:has(> .toolbar b:text("Rate resets"))')
    recasts = page.locator('.mt:has(> .toolbar b:text("Recasts"))')
    assert "No rate resets" in resets.inner_text()
    assert "No recasts" in recasts.inner_text()
    page.get_by_role("button", name="Add a reset").click()
    page.fill("#x-rate-date-0", "2029-01-01")
    page.fill("#x-rate-0", "7.25%")
    page.get_by_role("button", name="Add a recast").click()
    page.fill("#x-fee-date-0", "2027-06-01")
    page.fill("#x-fee-0", "$250")
    assert "No rate resets" not in resets.inner_text()
    page.click(f"{form} button.primary:enabled")
    wait(page, '.toast:has-text("Saved")', problems)
    t = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["terms"]
    assert t["resets"] == [{"date": "2029-01-01", "rate": 7.25}]
    assert t["recasts"] == [{"date": "2027-06-01", "fee": 250}]
    # The reset taken away again; the recast stays.
    wait(page, "#x-rate-date-0", problems)
    resets.get_by_role("button", name="Remove").click()
    assert page.locator("#x-rate-date-0").count() == 0
    page.click(f"{form} button.primary:enabled")
    wait(page, '.toast:has-text("Saved")', problems)
    t = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["terms"]
    assert t["resets"] == [] and t["recasts"] == [{"date": "2027-06-01", "fee": 250}]
    assert problems == []
    page.close()


def test_the_payments_setting_and_a_payment_missed(browser, household, new_loan):
    """S1.9.3: a payment recorded, Automatic reads as recorded here: the days after it with
    none recorded are missed on the Schedule, and the Overview says how many and what is
    overdue. Payments in Settings names what Automatic reads as; assumed as scheduled, nothing
    is missed."""
    h = household
    a = new_loan("Missed mortgage", principal="200000", startDate=f"{months_back(4)}-01",
                 termMonths=360, rate="6")  # fmt: skip
    due = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["total"]
    assert loan_payment(h.c, a["id"], f"{months_back(3)}-01", due).status_code == 200
    v = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()
    assert v["paymentsResolved"] == "recorded" and v["missed"] >= 2
    # The Overview: how many are missed and what is overdue, the pill and the amount apart.
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", "#loan-missed")
    assert flat(page.locator("#loan-missed").inner_text()) == (
        f"Missed {v['missed']} payments {money(v['overdue'])} overdue"
    )
    # The Schedule: each a row marked missed, with what was due and the balance as it was.
    tab(page, problems, "Schedule", SCHEDULE_ROWS)
    rows = page.locator(SCHEDULE_ROWS)
    missed = [r for r in v["rows"] if r["status"] == "missed"]
    shown = rows.filter(has=page.locator(".pill.bad"))
    assert shown.count() == min(len(missed), 3)
    last = missed[-1]
    cells = shown.last.locator("[role=gridcell]").all_inner_texts()
    assert cells[0] == f"{day(last['date'])} missed" and cells[-1] == money(v["balance"])
    assert cells[1] == money(last["payment"])
    assert "dim" not in (shown.last.get_attribute("class") or "").split()
    # Settings: Automatic names what it reads as; assumed as scheduled, nothing is missed.
    form = 'form.draft-form:has-text("Loan Terms")'
    tab(page, problems, "Settings", form)
    expect_choice(page, "#f-payments-mode", "Automatic: recorded here")
    options = choices(page, "#f-payments-mode")
    assert options == ["Automatic: recorded here", "Recorded here", "Assumed as scheduled"]
    assert picked(page, "#f-payments-mode") == ""
    choose(page, "#f-payments-mode", "assumed")
    page.click(f"{form} button.primary:enabled")
    wait(page, '.toast:has-text("Saved")', problems)
    v = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()
    assert v["terms"]["paymentsMode"] == "assumed" and v["missed"] == 0
    tab(page, problems, "Overview", '.card.facts:has(h3:has-text("Loan"))')
    assert page.locator("#loan-missed").count() == 0
    # Back to Automatic: recorded here again.
    tab(page, problems, "Settings", form)
    choose(page, "#f-payments-mode", "")
    page.click(f"{form} button.primary:enabled")
    wait(page, '.toast:has-text("Saved")', problems)
    v = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()
    assert v["terms"]["paymentsMode"] is None and v["missed"] >= 2
    assert problems == []
    page.close()


# ---------- the Overview's dialogs ----------


def test_the_servicers_balance_is_typed_and_checked(browser, household, new_loan):
    h = household
    # Made last month: $300,000 owed until its first payment day, this month's (none recorded,
    # it then counts as paid as scheduled, S1.9.3).
    a = new_loan("Servicer mortgage", principal="300000", startDate=f"{months_back(1)}-01",
                 termMonths=360, rate="6")  # fmt: skip
    facts = '.card.facts:has(h3:has-text("Loan"))'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", facts)
    row = page.locator(f'{facts} .list-item:has-text("Servicer\'s balance")')
    assert flat(row.inner_text()) == "Servicer's balance not typed Type It"
    row.get_by_role("button", name="Type It").click()
    wait(page, ".dialog #f-owed", problems)
    dialog = page.locator(".dialog")
    assert "The principal still owed" not in dialog.inner_text(), "it is in the guide (R3.12)"
    guide = " ".join((paths.UI / "guides" / "dialog-servicer-balance.md").read_text().split())
    assert "The principal still owed, typed from the servicer's statement" in guide
    earlier = f"{months_back(1)}-15"
    page.fill("#f-as-of", earlier)
    page.fill("#f-owed", "300,000")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    wait(page, f"{facts} .pill.ok", problems)
    assert flat(row.inner_text()) == (
        f"Servicer's balance $300,000.00 on {day(earlier)} matches Type It"
    )
    # A later statement, $1,000 under the schedule's balance.
    row.get_by_role("button", name="Type It").click()
    wait(page, ".dialog #f-owed", problems)
    as_of = iso(page.locator("#f-as-of").input_value())
    page.fill("#f-owed", "299000")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    wait(page, f"{facts} .pill.warn", problems)
    # A later statement, $299,000, against the schedule's balance that day.
    s = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["servicer"]
    assert s["date"] == as_of and Decimal(str(s["difference"])) == 299000 - Decimal(
        str(s["computed"])
    )
    assert flat(row.inner_text()) == f"Servicer's balance $299,000.00 on {day(as_of)} off by " \
        f"{money(s['difference'])} Type It"  # fmt: skip
    assert problems == []
    page.close()


def test_a_payments_split_is_corrected_before_it_is_recorded(browser, household, new_loan):
    h = household
    a = new_loan("Split auto loan", type="auto-loan", principal="18000",
                 startDate=f"{months_back(2)}-01", termMonths=60, rate="6")  # fmt: skip
    due = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}",
                               'button:has-text("Record a Payment")')  # fmt: skip
    page.click('button:has-text("Record a Payment")')
    wait(page, ".dialog #f-from-account", problems)
    wait(page, '.dialog button:text("Show the Split"):enabled', problems)
    page.click('.dialog button:text("Show the Split")')
    wait(page, "#x-part-principal", problems)
    principal = value(page, "#x-part-principal")
    interest = value(page, "#x-part-interest")
    assert principal + interest == Decimal(str(due["total"]))
    # The servicer's statement put $10 more to interest.
    page.fill("#x-part-principal", str(principal - 10))
    page.fill("#x-part-interest", str(interest + 10))
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    (t,) = h.c.get("/ui/api/transactions", params={"account": a["id"]}).json()["items"]
    assert t["kind"] == "deposit" and t["transferAccountName"] is None
    got = sorted(Decimal(str(x["amount"])) for x in t["splits"])
    assert got == sorted([principal - 10, interest + 10])
    assert problems == []
    page.close()


def test_rows_an_import_left_out_are_shown_and_let_go(browser, household, new_loan):
    """S1.9.3: a loan's rows an import left out, dated before it starts, are listed on its
    Overview with why; Add Them is off until the start is on or before them, and Leave Them Out
    lets them go."""
    from test_accounts import wait_job
    from test_loans_routes import loan_ofx

    h = household
    start = f"{months_back(1)}-01"
    a = new_loan("Left-out mortgage", principal="300000", startDate=start, termMonths=360,
                 rate="6")  # fmt: skip
    first = months_back(2).replace("-", "")
    r = h.c.post(
        f"/ui/api/accounts/{a['id']}/imports",
        files={"file": ("home.ofx", loan_ofx((f"{first}15", "500.00", "lo1")))},
    )
    assert r.status_code == 202, r.text
    assert wait_job(h.c, r.json())["state"] == "done"
    card = '.card:has(h3:text("Left Out of Imports"))'
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}", card)
    words = f"A loan's payment can't be dated before it starts ({day(start)})."
    assert page.locator(f"{card} .pill.warn").get_attribute("aria-description") == words
    add = page.locator(card).get_by_role("button", name="Add Them")
    assert add.get_attribute("data-tip") == "Dated before the loan starts: move the start first"
    page.locator(card).get_by_role("button", name="Leave Them Out").click()
    wait(page, card, problems, state="detached")
    [imp] = h.c.get(f"/ui/api/accounts/{a['id']}/imports").json()["items"]
    assert imp["leftOutRows"] == 0
    assert problems == []
    page.close()


def test_a_loans_statement_line_before_the_start_shows_it_will_be_left_out(
    browser, household, new_loan
):
    """S1.9.3, R3.12: checking a loan's statement, a line dated before the loan starts carries
    Before start while it would be imported, its tooltip saying it is left out and
    kept; one left unticked carries none. Saving it is the server's to allow (test_statements)."""
    from test_reading import text_pdf
    from test_statements import MORTGAGE

    h = household
    a = new_loan("Pill mortgage", principal="300000", startDate="2026-01-01", termMonths=360,
                 rate="6")  # fmt: skip
    page, problems = signed_in(browser, h, f"/ui/accounts/{a['id']}/transactions", ".toolbar")
    page.get_by_role("button", name="Import").first.click()
    wait(page, ".dialog input[type=file]", problems)
    pdf = text_pdf(MORTGAGE.splitlines())
    page.set_input_files(
        ".dialog input[type=file]",
        files=[{"name": "mortgage.pdf", "mimeType": "application/pdf", "buffer": pdf}],
    )
    page.click(".dialog footer button.primary")
    rows = ".dialog table.t tbody tr"
    wait(page, f"{rows} .pill.warn", problems)
    pill = page.locator(f"{rows} .pill.warn")
    assert pill.count() == 1 and pill.inner_text() == "Before start"
    assert pill.get_attribute("aria-description") == (
        "The loan starts Jan 1, 2026: this line is left out and kept with the import until "
        "the start is moved or it is left out."
    )
    page.locator(rows).first.locator("input[type=checkbox]").click()
    wait(page, f"{rows} .pill.warn", problems, state="detached")
    assert problems == []
    page.close()
