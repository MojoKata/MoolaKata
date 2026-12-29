"""A category's merge driven in headless Chromium (requirements S7.2.4, S12.6): a category
added under the one being merged while its dialog is open shows there at once, moving across
until another place is chosen for it."""

import pytest
from browser import choose, made, row_by_id, shown, signed_in, wait
from edits import make
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_merge")]

TAB = "/ui/budgets/none/categories"
TREE = "[role=grid][aria-label=Categories]"


def new(h, name: str, **kw) -> dict:
    return made(make(h.c, "Cat", name=name, kind="expense", **kw))


def test_a_category_added_while_merging_moves_across(browser, household):
    h = household
    garden = new(h, "Cov garden")
    new(h, "Seeds", parentId=garden["id"])
    new(h, "Cov yard")
    page, problems = signed_in(browser, h, TAB, TREE)
    # The household's categories grow with every test a worker runs: its row scrolled to.
    row_by_id(page, TREE, garden["id"])
    page.click('button[aria-label="Merge Cov garden…"]')
    wait(page, ".dialog #f-merge-into", problems)
    choose(page, ".dialog #f-merge-into", label="Cov yard")
    wait(page, '.dialog h4:text("Its Categories")', problems)
    tools = new(h, "Tools", parentId=garden["id"])
    pick = page.locator(f".dialog #x-merge-child-{tools['id']}")
    pick.wait_for()
    expect(pick).to_have_attribute("data-value", tools["id"])
    assert shown(pick) == "Tools (moves across)"
    assert problems == []
    page.close()
