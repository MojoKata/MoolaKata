"""Assumption sets on Profile › Assumptions and in a projection's dialog, in headless Chromium
(requirements S6.3.2), for a user who joined for the test: the card shows one set, chosen beside
its title, New Set… adding a copy; its ⋮ renames it (saved with Save), makes it the default and
deletes it, asking first and naming the projections that follow the default; a projection names
its set."""

import pytest
from browser import choices, choose, made, picked, wait
from edits import make
from joined import join, signed_in_as, their_client
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("assumption_sets")]

FORM = "form.card:has(#f-assumption-set)"
SAVE = {"target": 20000, "date": "2030-01-01", "monthly": 0, "fees": 0.1}


def _sets(h, username: str) -> list[dict]:
    c = their_client(h, username)
    out = c.get("/ui/api/assumptions").json()["sets"]
    c.close()
    return out


def _named(page, name: str):
    """The card's ⋮ menu's item by name."""
    page.get_by_role("button", name="The set’s menu").click()
    return page.get_by_role("menuitem", name=name)


def _new_set(page, name: str) -> None:
    choose(page, "#f-assumption-set", "new")
    dialog = page.locator(".dialog")
    dialog.locator("#f-name").fill(name)
    dialog.get_by_role("button", name="Save", exact=True).click()
    expect(dialog).to_have_count(0)


def test_a_set_is_added_renamed_made_the_default_and_deleted(browser, household):
    h = household
    join(h, "sela", "Sela Sets")
    page, problems = signed_in_as(browser, h, "sela", "/ui/profile", "#f-assumption-set")
    # The one started with, the default: its own menu can't make it the default or delete it.
    assert choices(page, "#f-assumption-set") == ["My assumptions · default", "New Set…"]
    item = _named(page, "Delete…")
    expect(item).to_have_attribute("aria-disabled", "true")
    page.keyboard.press("Escape")
    # New Set… asks its name and shows the copy, the one started with made too.
    _new_set(page, "Careful")
    expect(page.locator("#f-assumption-set")).to_contain_text("Careful")
    assert [x["name"] for x in _sets(h, "sela")] == ["Careful", "My assumptions"]
    # A name taken is refused in its dialog.
    choose(page, "#f-assumption-set", "new")
    page.locator(".dialog #f-name").fill("Careful")
    page.locator(".dialog").get_by_role("button", name="Save", exact=True).click()
    expect(page.locator(".dialog")).to_contain_text("Already taken: you have a set by that name.")
    page.keyboard.press("Escape")
    # Rename… is kept in the card's draft, saved with Save; while changed, the picker is off.
    _named(page, "Rename…").click()
    page.locator(".dialog #f-name").fill("Cautious")
    page.locator(".dialog").get_by_role("button", name="Done", exact=True).click()
    expect(page.locator("#f-assumption-set")).to_have_attribute("aria-disabled", "true")
    page.click(f"{FORM} button.primary")
    wait(page, '.toast:has-text("Saved")', problems)
    expect(page.locator("#f-assumption-set")).to_contain_text("Cautious")
    # Made the default, the other gives way.
    _named(page, "Make Default").click()
    expect(page.locator("#f-assumption-set")).to_contain_text("Cautious · default")
    assert [(x["name"], x["isDefault"]) for x in _sets(h, "sela")] == [
        ("Cautious", True),
        ("My assumptions", False),
    ]
    # Deleting the other asks first, naming the projections that follow the default.
    c = their_client(h, "sela")
    mine = next(x for x in _sets(h, "sela") if x["name"] == "My assumptions")
    made(make(c, "Prjct", name="On mine", goal="savings",
              builtOn={"kind": "typed", "amount": 1000, "allocation": {"bonds": 100}},
              inputs={**SAVE, "assumptionSetId": mine["id"]}))  # fmt: skip
    c.close()
    page.reload()
    wait(page, "#f-assumption-set", problems)
    choose(page, "#f-assumption-set", mine["id"])
    _named(page, "Delete…").click()
    ask = page.get_by_role("alertdialog")
    expect(ask).to_contain_text("Delete My assumptions?")
    expect(ask).to_contain_text("On mine uses it: it will follow your default, Cautious.")
    ask.get_by_role("button", name="Yes").click()
    wait(page, '.toast:has-text("My assumptions deleted")', problems)
    assert [x["name"] for x in _sets(h, "sela")] == ["Cautious"]
    # The name taken was refused (422) and the delete asked (409), as meant.
    assert [p for p in problems if not p.startswith(("422 for", "409 for"))] == []
    page.close()


def test_a_projection_names_its_set(browser, household):
    h = household
    join(h, "nyla", "Nyla Named")
    c = their_client(h, "nyla")
    p = made(make(c, "Prjct", name="Mine", goal="savings",
                  builtOn={"kind": "typed", "amount": 1000, "allocation": {"bonds": 100}},
                  inputs=SAVE))  # fmt: skip
    c.close()
    page, problems = signed_in_as(browser, h, "nyla", "/ui/profile", "#f-assumption-set")
    _new_set(page, "Bold")
    page.goto(h.base + f"/ui/projections/{p['id']}")
    wait(page, "#f-assumption-set", problems)
    # Made by New Set…, the one started with is named too (S6.3.2.1).
    assert choices(page, "#f-assumption-set") == [
        "Default (My assumptions)",
        "Bold",
        "My assumptions",
    ]
    bold = next(x for x in _sets(h, "nyla") if x["name"] == "Bold")
    choose(page, "#f-assumption-set", bold["id"])
    page.get_by_role("button", name="Run").click()
    wait(page, '.toast:has-text("Recomputed"), .toast:has-text("Saved")', problems)
    c = their_client(h, "nyla")
    got = c.get(f"/ui/api/projections/{p['id']}").json()
    c.close()
    assert (got["inputs"]["assumptionSetId"], got["assumptionSet"]) == (bold["id"], "Bold")
    assert picked(page, "#f-assumption-set") == bold["id"]
    assert problems == []
    page.close()


def test_a_sets_name_and_delete_are_refused_where_they_should_be(browser, household):
    """S6.3.2.2, S6.3.2.4: a blank name and one taken are refused in their dialog; Delete
    answered No keeps the set; a delete the server refuses says nothing was deleted."""
    h = household
    join(h, "rhea", "Rhea Refused")
    page, problems = signed_in_as(browser, h, "rhea", "/ui/profile", "#f-assumption-set")
    _new_set(page, "Spare")
    # A blank name, in New Set…
    choose(page, "#f-assumption-set", "new")
    page.locator(".dialog").get_by_role("button", name="Save", exact=True).click()
    expect(page.locator(".dialog")).to_contain_text("This field is required.")
    page.keyboard.press("Escape")
    expect(page.locator(".dialog")).to_have_count(0)
    # A name another set has, in Rename…
    _named(page, "Rename…").click()
    page.locator(".dialog #f-name").fill("My assumptions")
    page.locator(".dialog").get_by_role("button", name="Done", exact=True).click()
    expect(page.locator(".dialog")).to_contain_text("Already taken: you have a set by that name.")
    page.keyboard.press("Escape")
    # Delete… answered No keeps it.
    _named(page, "Delete…").click()
    page.get_by_role("alertdialog").get_by_role("button", name="No").click()
    assert "Spare" in [x["name"] for x in _sets(h, "rhea")]
    # A delete the server refuses says nothing was deleted.
    page.route(
        "**/ui/api/save",
        lambda route: route.fulfill(status=500, json={"code": "broken", "detail": "Broken."}),
        times=1,
    )
    _named(page, "Delete…").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes").click()
    wait(page, '.toast:has-text("Nothing was deleted.")', problems)
    assert "Spare" in [x["name"] for x in _sets(h, "rhea")]
    assert [p for p in problems if not p.startswith("500 for")] == []
    page.close()


def test_a_projection_set_back_to_the_default_names_none(browser, household):
    """S6.3.2.3: Default, chosen again, names no set: it follows whichever is the default."""
    h = household
    join(h, "dara", "Dara Default")
    page, problems = signed_in_as(browser, h, "dara", "/ui/profile", "#f-assumption-set")
    _new_set(page, "Bright")
    bright = next(x for x in _sets(h, "dara") if x["name"] == "Bright")
    c = their_client(h, "dara")
    p = made(make(c, "Prjct", name="Back", goal="savings",
                  builtOn={"kind": "typed", "amount": 1000, "allocation": {"bonds": 100}},
                  inputs={**SAVE, "assumptionSetId": bright["id"]}))  # fmt: skip
    c.close()
    page.goto(h.base + f"/ui/projections/{p['id']}")
    wait(page, "#f-assumption-set", problems)
    assert picked(page, "#f-assumption-set") == bright["id"]
    choose(page, "#f-assumption-set", "")
    page.get_by_role("button", name="Run").click()
    wait(page, '.toast:has-text("Recomputed")', problems)
    c = their_client(h, "dara")
    got = c.get(f"/ui/api/projections/{p['id']}").json()
    c.close()
    assert "assumptionSetId" not in got["inputs"] and got["assumptionSet"] == "My assumptions"
    assert problems == []
    page.close()
