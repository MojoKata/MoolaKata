"""The coverage site's pages open in Chromium without an error (requirements S17.5.8,
S17.5.8.6): the hardening page draws its tables in the browser, so a script error would publish
an empty page that no check of the built HTML would notice."""

import json

import pytest
from test_hardening import ISSUES

from moolakata.dev import coverage, hardening
from moolakata.dev import coverage_site as cs

pytestmark = pytest.mark.browser


def area(lines, branches):
    """An area of one file, 1,000 lines and as many branches, at these percentages."""
    return coverage.counted(1, 1000, round(lines * 10), 1000, round(branches * 10))


@pytest.fixture
def site(monkeypatch, tmp_path):
    """The site built from areas in every band, a merge before them where the sweep began, and
    a sweep's issues."""
    out = tmp_path / "coverage"
    (out / "html").mkdir(parents=True)
    totals = {"server/core": area(97.2, 91.0), "server/taxes": area(92.4, 83.2),
              "browser/app": area(86.4, 89.8), "kit": area(98.4, 95.5),
              "connector": area(70.0, 55.0)}  # fmt: skip
    (out / "totals.json").write_text(json.dumps(totals))
    (out / "files.json").write_text("[]")
    before = {"commit": "0" * 40, "date": "2026-11-14T06:00:00-05:00", "pr": 553,
              "subject": "before", "areas": {k: area(90.0, 85.0) for k in totals},
              "hardening": {}}  # fmt: skip
    monkeypatch.setattr(coverage, "OUT", out)
    monkeypatch.setattr(cs, "SITE", out / "site")
    monkeypatch.setattr(cs, "MOCKUPS", tmp_path / "no-mockups")
    monkeypatch.setattr(cs, "get", lambda url: json.dumps([before]).encode())
    monkeypatch.setattr(hardening, "fetch_issues", lambda repo: ISSUES)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert cs.build() == 0
    return out / "site"


@pytest.mark.parametrize("name", ["index", "hardening"])
def test_a_coverage_page_opens_without_an_error_and_stars_its_top_figures(browser, site, name):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    problems = []
    page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
    page.goto((site / f"{name}.html").as_uri())
    assert problems == []
    # Every row drawn, and the figures at 95% or more starred: server/core's lines, the kit's
    # lines and branches, and the Kit sum's on the coverage page.
    assert page.locator("td .star[title]").count() >= 3
    page.close()


def test_the_hardening_banner_shows_the_sweep_s_gains_in_the_key_s_colours(browser, site):
    """The headline is the sweep's gains (S17.5.8.6): the server's coverage since the sweep's
    first merge, each figure in its band's colour, and the mutation score; the findings closed
    in the page's blue."""
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto((site / "hardening.html").as_uri())

    def color(selector, var=None):
        """An element's colour; with `var`, the colour that token gives it instead."""
        return page.evaluate(
            "([s, v]) => { const e = document.querySelector(s); if (v) e.style.color = `var(${v})`;"
            " return getComputedStyle(e).color; }",
            [selector, var],
        )

    cov = page.locator("#cov")
    assert cov.locator(".big").inner_text() == "94.8% / 87.1%"
    assert cov.locator(".sub").inner_text() == "+4.8 / +2.1 since the sweep began (Nov 14)"
    assert cov.locator(".band.good").count() == 2
    assert color("#cov .band.good") == color("#asof", "--good")
    assert color("#banner .big.closed") == color("#asof", "--lines")
    score = page.locator("#score")
    assert score.locator(".big").inner_text().endswith("%")
    assert "the baseline, before the sweep" in score.inner_text()
    assert "Changes are since the sweep began" in page.locator("#asof").inner_text()
    page.close()
