"""An inactive user's person in the browser (requirements R3.14, S10.1.7), driven in headless
Chromium: left out of every choice of people, kept where a record names them, with their
relation to the reader. One server of its own, since a user is never deleted: the user made
inactive here leaves the shared household as it was."""

from types import SimpleNamespace

import pytest
from browser import (
    PASSWORD,
    SAVED_TOAST,
    choices,
    client,
    expect_choice,
    grid_cell,
    grid_named,
    grid_rows,
    made,
    picked,
    shown,
    signed_in,
    stop,
    unlocked,
    wait,
)
from edits import change, make, plan529, save_settings, saved
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("inactive_person")]

NAME = "Ivo Smith"


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """A server with its first admin, Jane Doe, and her son Ivo, a user she has made inactive:
    a 529 for him, a contribution from him and a gift plan for him, each made while he was
    active. Its base address, Jane's API client and the records."""
    base, proc = unlocked(tmp_path_factory.mktemp("inactive"))
    c = client(base)
    # Stopped however its making ends: a refusal there would leave it running otherwise.
    try:
        yield _made(base, c)
    finally:
        c.close()
        stop(proc)


def _made(base: str, c) -> SimpleNamespace:
    made(
        c.post(
            "/ui/api/welcome/admin",
            json={"password": PASSWORD, "email": "jane@home.lan", "displayName": "Jane Doe",
                  "sex": "female"},
        )
    )  # fmt: skip
    made(save_settings(c, {"publicUrl": base}))  # an invitation's links are built from it
    user = made(make(c, "User", displayName=NAME, username="ivo.smith", email="ivo.smith@home.lan",
                     sex="male"))  # fmt: skip
    ivo = next(p for p in c.get("/ui/api/persons").json()["items"] if p["userId"] == user["id"])
    me = c.get("/ui/api/profile").json()["personId"]
    made(make(c, "Rltn", person1Id=me, person2Id=ivo["id"], relation="child"))
    a = made(make(c, "Acct", name="College", type="529", institution="my529"))
    saved(plan529(c, a["id"], planName="my529", beneficiaryId=ivo["id"]))
    made(make(c, "Cntrb", accountId=a["id"], date="2025-06-01", amount="300",
              contributor=f"person:{ivo['id']}"))  # fmt: skip
    plan = made(make(c, "GfPln", occasion="custom", name="Graduation", month=6, day=5,
                     receivers=[ivo["id"]]))  # fmt: skip
    row = next(u for u in c.get("/ui/api/users").json()["items"] if u["id"] == user["id"])
    made(change(c, "User", row, active=False))
    return SimpleNamespace(base=base, c=c, ivo=ivo, account=a, plan=plan)


def test_a_529_names_him_and_offers_him_for_nothing_new(browser, site):
    """R3.14: his 529's contribution From names him at rest and in its picker, a new
    contribution's From does not offer him, and the Beneficiary offers him only as chosen; the
    plan still saves, keeping him."""
    path = f"/ui/accounts/{site.account['id']}"
    page, problems = signed_in(browser, site, f"{path}/contributions", "text=Contributions")
    row = grid_rows(grid_named(page, "Contributions")).first
    expect(grid_cell(row, 1)).to_contain_text(NAME)
    grid_cell(row, 1).dblclick()
    who = '[aria-label="Who the Jun 1, 2025 contribution was from"]'
    expect_choice(page, who, NAME)
    assert shown(page, who) == NAME
    page.keyboard.press("Escape")
    expect_choice(page, "#f-contributor", "You")
    assert NAME not in choices(page, "#f-contributor")
    page.goto(f"{site.base}{path}/settings")
    expect_choice(page, "#f-beneficiary", NAME)
    assert choices(page, "#f-beneficiary").count(NAME) == 1
    assert picked(page, "#f-beneficiary") == site.ivo["id"]
    page.fill("#f-plan-name", "my529 Plus")
    page.click("form.draft-form button.primary")
    wait(page, SAVED_TOAST, problems)
    plan = site.c.get(f"/ui/api/accounts/{site.account['id']}/plan529").json()
    assert (plan["planName"], plan["beneficiaryId"]) == ("my529 Plus", site.ivo["id"])
    assert problems == []
    page.close()


def test_a_gift_plan_names_him_with_his_relation_and_people_leaves_him_out(browser, site):
    """R3.14, S10.10.5: Plans names him as the plan does, with his relation to Jane, and so does
    the plan's page; the household's people no longer list him."""
    [ref] = site.c.get(f"/ui/api/gift-plans/{site.plan['id']}").json()["people"]
    assert (ref["name"], ref["relation"]) == (NAME, "son")
    page, problems = signed_in(browser, site, "/ui/gifts/plans", f"text={NAME}")
    expect(page.locator("main", has_text=f"{NAME} · son")).to_have_count(1)
    page.goto(f"{site.base}/ui/gifts/plans/{site.plan['id']}")
    receivers = page.locator(".card", has=page.get_by_role("heading", name="Receivers"))
    expect(receivers).to_contain_text(NAME)
    expect(receivers).to_contain_text("son")
    page.goto(f"{site.base}/ui/gifts/people")
    expect(page.locator("main [role=grid]", has_text="Jane Doe")).to_have_count(1)
    expect(page.locator("main", has_text=NAME)).to_have_count(0)
    assert problems == []
    page.close()
