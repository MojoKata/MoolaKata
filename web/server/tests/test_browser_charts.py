"""A chart's table view (requirements S17.4, S12.8): "Show as table" draws the table, and it
stays drawn whether the chart had been drawn already or its library arrives only after the
click, as on a slow machine: the chart's element is never the table's, so nothing the chart
does to its element (drawing late, being disposed) touches the table. Each wrapper is tried:
TimeChart (an account's balance), the shared Chart (a projection's fan, Compare's paths).
"""

import pytest
from browser import made, signed_in, wait
from edits import make, remove
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

ECHARTS = "**/vendor/echarts/**"


def _card(page, heading: str):
    """The first chart of the card with this heading, its tools with it: a retirement's card
    draws its fan, then its Balance by Bucket (S6.5.5)."""
    card = page.locator(".card", has=page.locator("h3", has_text=heading))
    return card.locator("div:has(> .chart-tools)").first


def _shows_its_table(page, card, problems, heads: int) -> None:
    """Show as table, then the table's heads drawn, and still there once the page settles."""
    card.locator("button", has_text="Show as table").click()
    expect(card.locator("button", has_text="Show as chart")).to_have_count(1, timeout=30_000)
    wait(page, "main", problems)  # the page settled: every effect after the click has run
    expect(card.locator("thead th")).to_have_count(heads, timeout=30_000)
    assert card.locator(".chart-box").count() == 0


def _pages(h):
    """Each chart with a table view: where it is, the heading of its card, its table's heads."""
    retire = h.extra["retire"]["id"]
    return [
        (f"/ui/accounts/{h.checking['id']}", "Balance", 2),
        (f"/ui/projections/{retire}", "Projected Value", 4),
        ("/ui/projections/compare", "Median Paths", None),
    ]


@pytest.mark.parametrize("where", [0, 1, 2], ids=["time", "fan", "paths"])
def test_a_charts_table_stays_once_the_chart_is_drawn(browser, household, where):
    """The chart drawn first, then its table shown: the table stays."""
    h = household
    other = made(make(h.c, "Prjct", name="Chart table other", goal="retirement",
                      builtOn={"kind": "typed", "taxable": 1000},
                      inputs={**h.c.get(f"/ui/api/projections/{h.extra['retire']['id']}")
                              .json()["inputs"]}))  # fmt: skip
    path, heading, heads = _pages(h)[where]
    try:
        page, problems = signed_in(browser, h, path, f".card:has(h3:has-text('{heading}'))")
        card = _card(page, heading)
        wait(page, f".card:has(h3:has-text('{heading}')) .chart-box svg", problems)
        names = card.locator(".legend span").count()
        _shows_its_table(page, card, problems, heads or 1 + names)
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Prjct", h.c.get(f"/ui/api/projections/{other['id']}").json(),
                    confirm=True))  # fmt: skip


@pytest.mark.parametrize("where", [0, 1, 2], ids=["time", "fan", "paths"])
def test_a_charts_table_stays_when_the_chart_library_arrives_after_the_click(
    browser, household, where
):
    """The chart library held back until after Show as table: when it arrives, the chart
    draws nothing into the table's place, and the table stays."""
    h = household
    other = made(make(h.c, "Prjct", name="Chart table late", goal="retirement",
                      builtOn={"kind": "typed", "taxable": 1000},
                      inputs={**h.c.get(f"/ui/api/projections/{h.extra['retire']['id']}")
                              .json()["inputs"]}))  # fmt: skip
    path, heading, heads = _pages(h)[where]
    held = []
    try:
        page, problems = signed_in(browser, h, "/ui/", "main")
        page.route(ECHARTS, lambda route: held.append(route))
        page.goto(h.base + path)
        card = _card(page, heading)
        expect(card.locator(".chart-box")).to_have_count(1, timeout=30_000)
        names = card.locator(".legend span").count()
        card.locator("button", has_text="Show as table").click()
        expect(card.locator("thead th")).to_have_count(heads or 1 + names, timeout=30_000)
        # The library arrives now; whatever the chart does with it lands after the table.
        assert held, "the chart asked for its library"
        with page.expect_response(ECHARTS):
            for route in held:
                route.continue_()
        page.unroute(ECHARTS)
        wait(page, "main", problems)
        expect(card.locator("thead th")).to_have_count(heads or 1 + names, timeout=30_000)
        assert card.locator("[_echarts_instance_]").count() == 0
        # And back: the chart draws in its own element.
        card.locator("button", has_text="Show as chart").click()
        wait(page, f".card:has(h3:has-text('{heading}')) .chart-box svg", problems)
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Prjct", h.c.get(f"/ui/api/projections/{other['id']}").json(),
                    confirm=True))  # fmt: skip


def test_a_charts_table_marks_what_a_series_has_no_figure_for(browser, household):
    """S12.8: a table puts each series in a column; where one has no figure for a row (a
    benchmark with no prices yet, a projection running fewer years than another), its cell
    says so (—), never a figure from elsewhere."""
    h = household
    retire = h.c.get(f"/ui/api/projections/{h.extra['retire']['id']}").json()["inputs"]
    longer = made(make(h.c, "Prjct", name="Chart table longer", goal="retirement",
                       builtOn={"kind": "typed", "taxable": 1000},
                       inputs={**retire, "horizonAge": 105}))  # fmt: skip
    try:
        for path, heading in (
            (f"/ui/portfolios/{h.extra['portfolio']['id']}/performance", "Value over Time"),
            ("/ui/projections/compare", "Median Paths"),
        ):
            page, problems = signed_in(browser, h, path, f".card:has(h3:has-text('{heading}'))")
            card = _card(page, heading)
            wait(page, f".card:has(h3:has-text('{heading}')) .chart-box svg", problems)
            card.locator("button", has_text="Show as table").click()
            blank = card.locator("tbody td").filter(has_text="—")
            expect(blank.first).to_be_visible(timeout=30_000)
            assert problems == []
            page.close()
    finally:
        made(remove(h.c, "Prjct", h.c.get(f"/ui/api/projections/{longer['id']}").json(),
                    confirm=True))  # fmt: skip
