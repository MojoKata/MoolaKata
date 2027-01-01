"""The tax book's panels as each shape of their rows draws (requirements S8.10–S8.14), driven
in headless Chromium on the household's book, its panels' answer changed: Form 8606 bases
with contributions still to mark, one and more; a conversion whose taxed part is neither
known nor waiting; a contribution with no limit; a dependent under 17; a 529 with a rollover
and no state deduction; a refinance's points; an item sold with no gain worked out; a year
whose RMDs are waived; and nothing to look at."""

import json

import pytest
from browser import pass_on, signed_in, wait

from moolakata import words as table

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_taxpanels")]


def like(rows: list, **fields) -> dict:
    """A row as the list's own are, with `fields`."""
    return {**(rows[0] if rows else {}), **fields}


def retirement(p):
    r = p["retirement"]
    r["bases"] = [
        like(r["bases"], owner="Cov One", carried=None, nondeductible="0", undecided=1),
        like(r["bases"], owner="Cov Two", carried="100", nondeductible="50", undecided=2),
    ]
    convert = {"fromAccount": "Cov IRA", "toAccount": "Cov Roth", "date": "2026-03-01"}
    r["conversions"] = [like(r["conversions"], **convert,
                             amount="1000", taxable=None, waiting=None)]  # fmt: skip
    r["contributions"] = [like(r["contributions"], account="Cov HSA", kind="HSA", owner="Cov",
                               contributed="100", across=None, limit=None, note=None)]  # fmt: skip
    # A year whose RMDs are waived says so where an RMD would show (S8.6).
    r["rmdWaived"] = table.text("note.rmd-waived", {"year": "2026"})
    return p


def deductions(p):
    p["dependents"] = [like(p["dependents"], name="Cov kid", relation=None, agesOut=[], age=15,
                            under13=False, under17=True),
                       like(p["dependents"], name="Cov grown", relation=None, agesOut=[], age=18,
                            under13=False, under17=False)]  # fmt: skip
    return p


def education(p):
    p["education"] = [like(p["education"], account="Cov 529", beneficiary="Cov kid",
                           contributions=[], stateDeduction=None, distributions="100",
                           expenses="50", rolledOver="25", notCovered="0")]  # fmt: skip
    return p


def property_(p):
    p["loans"] = [like(p["loans"], account="Cov loan", form="1098", securedBy=None,
                       interest="10", points="5", pointsPurpose="refinance", pmi="0")]  # fmt: skip
    p["rows"] = [*p["rows"], like([r for r in p["rows"] if r.get("kind") == "item"], kind="item",
                                  description="Cov thing", sold="2026-01-02", collectible=False,
                                  code=None, gain=None)]  # fmt: skip
    return p


def issues(p):
    p["issues"] = []
    return p


@pytest.mark.parametrize(
    ("tab", "change", "said"),
    [
        ("retirement", retirement, ["1 contribution still to mark deductible or not",
                                    "2 contributions still to mark deductible or not",
                                    "Cov IRA → Cov Roth", "No RMD for 2026: waived"]),
        ("deductions", deductions, ["15 · under 17", "Cov grown"]),
        ("education", education, ["Rolled over"]),
        ("property", property_, ["Points (refinance): this year’s share", "Cov thing"]),
        ("issues", issues, ["Nothing to look at"]),
    ],
)  # fmt: skip
def test_a_panels_rows_draw_as_their_shape(browser, household, tab, change, said):
    h = household

    def fulfill(route):
        got = pass_on(route)
        route.fulfill(response=got, body=json.dumps(change(got.json())))

    page, problems = signed_in(browser, h, "/ui/accounts", "main")
    page.route("**/ui/api/tax-books/*/panels", fulfill)
    page.goto(h.base + f"/ui/taxes/{tab}")
    wait(page, "#f-tax-book", problems)
    for words in said:
        wait(page, f'main :text("{words}")', problems)
    if tab == "retirement":
        line = page.locator("main .list-item", has_text="Cov IRA → Cov Roth")
        assert "taxed" not in line.inner_text() and "waits" not in line.inner_text()
    if tab == "property":
        assert "$0.00" in page.locator("main .list-item", has_text="Cov thing").inner_text()
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()
