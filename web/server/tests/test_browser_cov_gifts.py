"""Gifts (requirements S7.7, S7.8, S12.2.8), in headless Chromium: Upcoming's plans (today,
tomorrow, inside the lead time, an anniversary's count, each receiver's gaps) and a gift added
within one; the Plans tab and Past plans; a plan's dialog (made new with a holiday and a budget,
a custom date refused at its field, a birthday's one receiver, the last giver kept, a giver group
holding a receiver, this year's budget and each receiver's, the active budget's own Gifts line
taken out, deleted with its gifts); a plan's page and a person's page; a gift's dialog (its plan
and who will see it, only its maker taking it out, an idea given a year, a purchase and a
document, received with its receivers and the thank-you ticked by another); the person's own
dialog (a private person asked to be shared, deleted); the gift above the annual exclusion
flagged on Spending; each tab empty, and failed."""

import datetime as dt
import re

import pytest
from browser import (
    SAVED_TOAST,
    choices,
    choose,
    made,
    months_back,
    pass_on,
    press_in_dialog,
    row_by_id,
    shown,
    signed_in,
    value_of,
    wait,
)
from edits import make, remove
from joined import join, signed_in_as, their_client
from playwright.sync_api import expect

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov-gifts")]

DIALOG = ".dialog"
SAVE = f"{DIALOG} footer button.primary"
TODAY = dt.date.today()
TOMORROW = TODAY + dt.timedelta(days=1)
# The household's plans and gifts, which its tests add to: a row is scrolled to first.
PLANS = '[role=grid][aria-label="Plans"]'
GIFTS = '[role=grid][aria-label="Gifts"]'


def person_id(h, name: str) -> str:
    return next(p["id"] for p in h.c.get("/ui/api/persons").json()["items"] if p["name"] == name)


def user_person(h, user_id: str) -> str:
    return next(p["id"] for p in h.c.get("/ui/api/persons").json()["items"]
                if p["userId"] == user_id)  # fmt: skip


def plan_of(c, plan_id: str) -> dict:
    return c.get(f"/ui/api/gift-plans/{plan_id}").json()


def gift_named(c, description: str) -> dict:
    [g] = [x for x in c.get("/ui/api/gifts").json()["items"] if x["description"] == description]
    return g


def me(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


@pytest.fixture(scope="module")
def max_plan(household):
    """Max, born on this day in 1985 and married to Mia tomorrow in 2018, a friend of the
    admin's: his birthday plan reminds 30 days ahead with a budget of 300; the couple's wedding
    anniversary plan; and a custom plan for both, their dog's day, tomorrow since 2020."""
    h = household
    born = TODAY.replace(year=1985).isoformat()
    plan = made(make(h.c, "GfPln", name="Max Gifts", sex="male", birthDate=born, leadDays=30,
                     budget="300"))  # fmt: skip
    max_ = plan["receivers"][0]
    mia = made(make(h.c, "Persn", name="Mia Gifts", sex="female", birthDate="1986-01-01"))
    made(make(h.c, "Rltn", person1Id=max_, person2Id=mia["id"], relation="spouse",
              fromDate=f"2018-{TOMORROW:%m-%d}"))  # fmt: skip
    made(make(h.c, "Rltn", person1Id=h.c.get("/ui/api/profile").json()["personId"],
              person2Id=max_, relation="friend"))  # fmt: skip
    made(make(h.c, "GfPln", occasion="wedding", receivers=[max_, mia["id"]]))
    made(make(h.c, "GfPln", occasion="custom", name="Dog day", month=TOMORROW.month,
              day=TOMORROW.day, year=2020, receivers=[max_, mia["id"]]))  # fmt: skip
    return {**plan, "personId": max_, "mia": mia["id"]}


def upcoming_row(title: str) -> str:
    return f'main .card .list-item:has(a.row-name:text-is("{title}"))'


def test_upcoming_lists_each_plans_date_and_gaps_and_adds_a_gift_within_one(
    browser, household, max_plan
):
    h = household
    birthday = upcoming_row(f"Max Gifts's birthday (turns {TODAY.year - 1985})")
    page, problems = signed_in(browser, h, "/ui/gifts", birthday)
    assert page.locator(f"{birthday} .row-more").inner_text().endswith("· today · soon")
    assert "no gift yet" in page.locator(birthday).inner_text()
    assert "of $300" in page.locator(birthday).inner_text()
    # An anniversary's count, and a custom plan's, tomorrow; two receivers' gaps each.
    years = TOMORROW.year - 2018
    wedding = upcoming_row(f"Max Gifts and Mia Gifts's wedding anniversary ({years} years)")
    wait(page, wedding, problems)
    assert page.locator(f"{wedding} .row-more").inner_text().endswith("· in 1 day · soon")
    dog = upcoming_row(f"Dog day: Max Gifts and Mia Gifts ({TOMORROW.year - 2020} years)")
    expect(page.locator(dog)).to_contain_text("Max Gifts: no gift yet · Mia Gifts: no gift yet")
    # Add Gift: within the plan, planned for the occasion's year, for its one receiver; its
    # givers will see it.
    page.get_by_role("button", name="Add a gift to Max Gifts's birthday").click()
    wait(page, f'{DIALOG}:has-text("New Gift") footer button.primary:enabled', problems)
    assert page.locator(f"{DIALOG} #x-status [aria-checked=true]").inner_text() == "Planned"
    assert page.input_value(f"{DIALOG} #f-year") == str(TODAY.year)
    assert shown(page, f"{DIALOG} #f-plan") == "Max Gifts's birthday"
    assert page.locator(f"{DIALOG} .field:has(#f-plan) .hint").inner_text() == (
        "The plan’s givers (Admin) will see it."
    )
    expect(page.locator(f'{DIALOG} .tag[aria-label="Max Gifts"]')).to_have_count(1)
    expect(page.locator(f"{DIALOG} #f-occasion")).to_have_count(0)
    # A gift in a plan is never received.
    received = page.locator(f"{DIALOG} #x-status").get_by_role("radio", name="Received")
    assert received.get_attribute("data-tip") == "Only a direct gift is received."
    page.fill(f"{DIALOG} #f-description", "Kite")
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Gift saved")', problems)
    kite = gift_named(h.c, "Kite")
    assert (kite["status"], kite["planId"], kite["occasionYear"]) == (
        "planned",
        max_plan["id"],
        TODAY.year,
    )
    assert [p["id"] for p in kite["people"]] == [max_plan["personId"]]
    wait(page, f'{birthday}:has-text("1 planned, nothing bought")', problems)
    assert problems == []
    page.close()


def test_a_new_plan_for_a_holiday_is_made_with_its_budget_and_listed_on_plans(browser, household):
    h = household
    ned = made(make(h.c, "Persn", name="Ned Gifts", sex="male"))
    page, problems = signed_in(browser, h, "/ui/gifts/plans", 'button:has-text("New Gift Plan")')
    page.click('button:has-text("New Gift Plan")')
    wait(page, f"{SAVE}:enabled", problems)
    # It starts with its maker as its giver, who can't be taken off while alone.
    off = page.locator(f'{DIALOG} button[aria-label="Remove Admin"]')
    assert off.get_attribute("aria-disabled") == "true"
    assert off.get_attribute("data-tip") == "The last giver cannot leave: add another giver first."
    assert value_of(page, f"{DIALOG} #f-remind-us") == "14"
    choose(page, f"{DIALOG} #f-occasion", "holiday")
    choose(page, f"{DIALOG} #f-holiday", "valentines")
    page.fill(f"{DIALOG} #f-receivers", "Ned Gifts")
    page.press(f"{DIALOG} #f-receivers", "Enter")
    wait(page, f'{DIALOG} .tag[aria-label="Ned Gifts"]', problems)
    page.fill(f"{DIALOG} #f-budget", "50")
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Gift plan made")', problems)
    [plan] = [x for x in h.c.get("/ui/api/gift-plans").json()["items"]
              if x["receivers"] == [ned["id"]]]  # fmt: skip
    assert (plan["occasion"], plan["holiday"], plan["title"]) == (
        "holiday",
        "valentines",
        "Valentine's Day: Ned Gifts",
    )
    assert plan["givers"] == [me(h.c)] and float(plan["budget"]) == 50
    assert [(b["year"], b["personId"]) for b in plan["budgets"]] == [(TODAY.year, None)]
    row = row_by_id(page, PLANS, plan["id"])
    assert "of $50" in row.inner_text()
    assert problems == []
    page.close()


def test_a_new_person_is_left_out_by_cancel_and_by_the_plan_discarded(browser, household):
    """S12.15.7: New Person… fills in a person the plan's draft makes: Cancel takes them back
    out; kept with Done, they go when the plan is discarded, so nobody is left behind."""
    h = household
    page, problems = signed_in(browser, h, "/ui/gifts/plans", 'button:has-text("New Gift Plan")')
    page.click('button:has-text("New Gift Plan")')
    wait(page, f"{SAVE}:enabled", problems)
    page.click(f'{DIALOG} button:has-text("New Person")')
    wait(page, "#d1-f-name", problems)
    page.fill("#d1-f-name", "Vic Gifts")
    page.locator(f'{DIALOG} footer button:text-is("Discard")').last.click()
    page.click('.dialog-ask-buttons button:has-text("Discard")')
    expect(page.locator(DIALOG)).to_have_count(1)
    expect(page.locator(f'{DIALOG} .tag[aria-label="Vic Gifts"]')).to_have_count(0)
    page.click(f'{DIALOG} button:has-text("New Person")')
    wait(page, "#d1-f-name", problems)
    page.fill("#d1-f-name", "Vic Gifts")
    choose(page, "#d1-f-sex", "male")
    page.locator(f'{DIALOG} footer button:text-is("Done")').click()
    wait(page, f'{DIALOG} .tag[aria-label="Vic Gifts"]', problems)
    # Taken off the receivers, they aren't made; put back, they are again.
    page.click(f'{DIALOG} button[aria-label="Remove Vic Gifts"]')
    press_in_dialog(page, "Escape")
    page.click('.dialog-ask-buttons button:has-text("Discard")')
    wait(page, DIALOG, problems, state="detached")
    names = [p["name"] for p in h.c.get("/ui/api/persons").json()["items"]]
    assert "Vic Gifts" not in names
    assert problems == []
    page.close()


def test_a_new_person_by_a_name_already_here_is_used_instead(browser, household):
    """S10.10.3: Done on a name already here shows them; Use chooses them as a receiver."""
    h = household
    wes = made(make(h.c, "Persn", name="Wes Gifts", sex="male"))
    page, problems = signed_in(browser, h, "/ui/gifts/plans", 'button:has-text("New Gift Plan")')
    page.click('button:has-text("New Gift Plan")')
    wait(page, f"{SAVE}:enabled", problems)
    page.click(f'{DIALOG} button:has-text("New Person")')
    wait(page, "#d1-f-name", problems)
    page.fill("#d1-f-name", "Wes Gifts")
    page.locator(f'{DIALOG} footer button:text-is("Done")').click()
    wait(page, f'{DIALOG} .notice:has-text("Wes Gifts is already here")', problems)
    page.click(f'{DIALOG} button[aria-label="Yes, use Wes Gifts"]')
    wait(page, f'{DIALOG} .tag[aria-label="Wes Gifts"]', problems)
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Gift plan made")', problems)
    plans = h.c.get("/ui/api/gift-plans").json()["items"]
    assert [x["receivers"] for x in plans if x["receivers"] == [wes["id"]]] == [[wes["id"]]]
    assert [x["name"] for x in h.c.get("/ui/api/persons").json()["items"]].count("Wes Gifts") == 1
    assert problems == []
    page.close()


def test_a_new_receiver_by_a_name_already_here_answered_different_warns_by_birth_date(
    browser, household
):
    """S10.10.3: in a gift plan's New Person, No (a different person) to the one already here
    warns by Birth date that the birth date must differ from theirs; the name typed again, the
    warning goes."""
    h = household
    made(make(h.c, "Persn", name="Vic Gifts", sex="male"))
    page, problems = signed_in(browser, h, "/ui/gifts/plans", 'button:has-text("New Gift Plan")')
    page.click('button:has-text("New Gift Plan")')
    wait(page, f"{SAVE}:enabled", problems)
    page.click(f'{DIALOG} button:has-text("New Person")')
    wait(page, "#d1-f-name", problems)
    page.fill("#d1-f-name", "Vic Gifts")
    page.locator(f'{DIALOG} footer button:text-is("Done")').click()
    wait(page, f'{DIALOG} .notice:has-text("Vic Gifts is already here")', problems)
    hint = f"{DIALOG} .field:has(#d1-f-birth-date) .hint"
    assert page.locator(hint).count() == 0, "not yet marked a different person"
    page.click(f'{DIALOG} button[aria-label="No, a different person"]')
    wait(page, f'{hint}:text-is("A birth date that differs from theirs.")', problems)
    page.fill("#d1-f-name", "Vic Giftz")
    wait(page, hint, problems, state="detached")
    assert problems == []
    page.close()


def test_a_new_receiver_kept_private_by_another_is_asked_to_be_shared(browser, household):
    """S10.10.3: in a gift plan's New Person, Done on the name of one another user keeps
    private asks Is this the same person?; Yes asks its maker to share them, saying whom, and
    the person's dialog closes, the plan's staying."""
    h = household
    join(h, "kimg", "Kim Gifts")
    join(h, "leog", "Leo Gifts")
    c = their_client(h, "kimg")
    kept = made(make(c, "Persn", name="Pam Private", sex="female", private=True))
    c.close()
    page, problems = signed_in_as(
        browser, h, "leog", "/ui/gifts/plans", 'button:has-text("New Gift Plan")'
    )
    asked = []
    page.on("request", lambda r: r.url.endswith("/ask-to-share") and asked.append(r.url))
    page.click('button:has-text("New Gift Plan")')
    wait(page, f"{SAVE}:enabled", problems)
    page.click(f'{DIALOG} button:has-text("New Person")')
    wait(page, "#d1-f-name", problems)
    page.fill("#d1-f-name", "Pam Private")
    page.locator(f'{DIALOG} footer button:text-is("Done")').click()
    notice = f'{DIALOG} .notice:has-text("Pam Private is already here")'
    wait(page, notice, problems)
    said = page.locator(notice).inner_text()
    assert ", kept private by Kim Gifts. Is this the same person?" in said, said
    page.locator(notice).get_by_role("button", name="Yes, ask to share").click()
    wait(page, f'{SAVED_TOAST}:has-text("Asked Kim Gifts to share Pam Private")', problems)
    expect(page.locator(DIALOG)).to_have_count(1)  # the plan's, the person's gone
    assert [u.rsplit("/", 2)[-2] for u in asked] == [kept["id"]]
    assert problems == []
    page.close()


def test_a_giver_leaving_with_gifts_of_their_own_is_asked_first(browser, household):
    """S7.7.5: the admin takes herself off a plan she made a gift in: the save asks first,
    naming it; Confirm leaves the plan, and the gift with it."""
    h = household
    zed = join(h, "zedg", "Zed Gifts")
    plan = made(make(h.c, "GfPln", name="Yan Gifts", sex="male", givers=[me(h.c), zed["id"]]))
    made(make(h.c, "Gift", description="Kazoo", planId=plan["id"], people=plan["receivers"]))
    page, problems = signed_in(browser, h, f"/ui/gifts/plans/{plan['id']}", "text=Kazoo")
    page.get_by_role("button", name="Edit Plan").click()
    wait(page, f"{SAVE}:enabled", problems)
    page.click(f'{DIALOG} button[aria-label="Remove Admin"]')
    page.click(SAVE)
    box = '.dialog-ask-box.question[data-code="question.gifts-left"]'
    wait(page, f'{box}:has-text("Kazoo")', problems)
    page.click(f'{box} button:has-text("Confirm")')
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    page.wait_for_url("**/ui/gifts/plans")
    assert h.c.get(f"/ui/api/gift-plans/{plan['id']}").status_code == 404
    assert not [g for g in h.c.get("/ui/api/gifts").json()["items"] if g["description"] == "Kazoo"]
    # The save that asked first is the answer the test brought about.
    assert [p for p in problems if "409 for" not in p and "404 for" not in p] == []
    page.close()


def test_a_plan_whose_last_receiver_is_deleted_shows_under_past_plans(browser, household):
    h = household
    plan = made(make(h.c, "GfPln", name="Pip Gifts", sex="male"))
    pip = h.c.get(f"/ui/api/persons/{plan['receivers'][0]}").json()
    made(remove(h.c, "Persn", pip, confirm=True))
    past = 'main .card:has(h3:has-text("Past Plans"))'
    page, problems = signed_in(browser, h, "/ui/gifts/plans", past)
    # It is named by its occasion alone, its receiver gone.
    expect(page.locator(past)).to_contain_text("Birthday")
    page.goto(h.base + f"/ui/gifts/plans/{plan['id']}")
    wait(page, 'main .pill:text-is("past")', problems)
    expect(page.get_by_role("button", name="Add Gift")).to_have_count(0)
    assert problems == []
    page.close()


def test_a_custom_date_and_a_birthdays_receivers_are_refused_at_their_field(browser, household):
    h = household
    plan = made(make(h.c, "GfPln", name="Rex Gifts", sex="male"))
    other = made(make(h.c, "Persn", name="Ria Gifts", sex="female"))
    page, problems = signed_in(browser, h, f"/ui/gifts/plans/{plan['id']}", "text=Edit Plan")
    page.get_by_role("button", name="Edit Plan").click()
    wait(page, f"{SAVE}:enabled", problems)
    # A birthday is one person's.
    page.fill(f"{DIALOG} #f-receivers", "Ria Gifts")
    page.press(f"{DIALOG} #f-receivers", "Enter")
    page.click(SAVE)
    err = f"{DIALOG} .field:has(#f-receivers) .err"
    wait(page, err, problems)
    assert page.locator(err).inner_text() == msg.text(
        "receivers-count-invalid", {"occasion": "birthday"}
    )
    # A custom occasion's date is typed as its month and day.
    choose(page, f"{DIALOG} #f-occasion", "custom")
    page.fill(f"{DIALOG} #f-occasion-name", "Graduation")
    page.fill(f"{DIALOG} #f-date", "June 5")
    page.click(SAVE)
    date_err = f"{DIALOG} .field:has(#f-date) .err"
    wait(page, date_err, problems)
    assert page.locator(date_err).inner_text() == msg.text("month-day-unread")
    page.fill(f"{DIALOG} #f-date", "06-05")
    page.fill(f"{DIALOG} #f-year-it-began", "2024")
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    now = plan_of(h.c, plan["id"])
    assert (now["occasion"], now["name"], now["month"], now["day"], now["year"]) == (
        "custom",
        "Graduation",
        6,
        5,
        2024,
    )
    assert sorted(now["receivers"]) == sorted([plan["receivers"][0], other["id"]])
    # The page's title follows its new name.
    wait(page, "text=Graduation: Rex Gifts and Ria Gifts", problems)
    assert [p for p in problems if "/ui/api/save" not in p] == []
    page.close()


def test_a_giver_group_holding_a_receiver_says_whom_it_leaves_out(browser, household):
    """S7.8.5: Ivan receives in the plan, and the group the plan names as a giver holds him and
    the admin: the group is named as leaving him out, and with it the admin's chip comes off."""
    h = household
    ivan = join(h, "ivang", "Ivan Gifts")
    group = made(make(h.c, "Group", name="Gift Family", memberIds=[me(h.c), ivan["id"]]))
    plan = made(make(h.c, "GfPln", occasion="holiday", holiday="christmas",
                     receivers=[user_person(h, ivan["id"])], givers=[me(h.c)],
                     giverGroups=[group["id"]]))  # fmt: skip
    page, problems = signed_in(browser, h, f"/ui/gifts/plans/{plan['id']}", "text=Edit Plan")
    givers = 'main .card:has(h3:text-is("Givers"))'
    expect(page.locator(givers)).to_contain_text("Gift Family (not Ivan Gifts, who receives)")
    page.get_by_role("button", name="Edit Plan").click()
    wait(page, f"{SAVE}:enabled", problems)
    chip = f'{DIALOG} .tag[aria-label="Gift Family (not Ivan Gifts, who receives)"]'
    expect(page.locator(chip)).to_have_count(1)
    page.click(f'{DIALOG} button[aria-label="Remove Admin"]')
    # The group alone is the last giver now.
    left = page.locator(f'{DIALOG} button[aria-label^="Remove Gift Family"]')
    assert left.get_attribute("aria-disabled") == "true"
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    now = plan_of(h.c, plan["id"])
    assert (now["givers"], now["giverGroups"]) == ([], [group["id"]])
    assert problems == []
    page.close()


def test_this_years_budget_and_each_receivers_are_saved_and_last_years_kept(
    browser, household, max_plan
):
    h = household
    mia = max_plan["mia"]
    plan = made(make(h.c, "GfPln", occasion="holiday", holiday="christmas",
                     receivers=[max_plan["personId"], mia], budget="100",
                     budgetYear=TODAY.year - 1))  # fmt: skip
    page, problems = signed_in(browser, h, f"/ui/gifts/plans/{plan['id']}", "text=Edit Plan")
    page.get_by_role("button", name="Edit Plan").click()
    wait(page, f"{SAVE}:enabled", problems)
    # Last year's budget holds this year until it is changed.
    assert page.input_value(f"{DIALOG} #f-budget") == "100.00"
    page.fill(f"{DIALOG} #f-budget", "150")
    page.fill(f'{DIALOG} [aria-label="Mia Gifts’s budget"]', "60")
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    budgets = sorted((b["year"], b["personId"] or "", float(b["amount"]))
                     for b in plan_of(h.c, plan["id"])["budgets"])  # fmt: skip
    assert budgets == sorted([(TODAY.year - 1, "", 100.0), (TODAY.year, "", 150.0),
                              (TODAY.year, mia, 60.0)])  # fmt: skip
    # Changed again, this year's own row is changed in place.
    page.get_by_role("button", name="Edit Plan").click()
    wait(page, f"{SAVE}:enabled", problems)
    page.fill(f"{DIALOG} #f-budget", "")
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    now = plan_of(h.c, plan["id"])
    assert len(now["budgets"]) == 3 and now["budget"] is None
    assert problems == []
    page.close()


def test_a_new_plan_takes_the_active_budgets_own_gifts_line_out(browser, household):
    """S7.7.4: Gwen's active budget plans Gifts itself; her first plan offers to take that line
    out, and taken out, the plan's budget sets it."""
    h = household
    join(h, "gweng", "Gwen Gifts")
    c = their_client(h, "gweng")
    acct = made(make(c, "Acct", name="Gwen's checking", type="checking"))
    budget = made(make(c, "Bdgt", name="Gwen's budget", accountIds=[acct["id"]]))
    gifts = next(x["id"] for x in c.get("/ui/api/categories").json()["items"]
                 if x["builtIn"] == "gifts")  # fmt: skip
    from test_budgets import save_plan

    month = f"{months_back(0)}-01"
    made(save_plan(c, budget, month, [{"categoryId": gifts, "amount": "40.00"}]))
    made(make(c, "Persn", name="Gus Gifts", sex="male"))
    c.close()
    page, problems = signed_in_as(
        browser, h, "gweng", "/ui/gifts/plans", 'button:has-text("New Gift Plan")'
    )
    page.click('button:has-text("New Gift Plan")')
    notice = f'{DIALOG} .notice:has-text("has its own Gifts line")'
    wait(page, notice, problems)
    assert "Gwen's budget has its own Gifts line" in page.locator(notice).inner_text()
    page.get_by_role("switch", name="Take it out").click()
    page.fill(f"{DIALOG} #f-receivers", "Gus Gifts")
    page.press(f"{DIALOG} #f-receivers", "Enter")
    page.fill(f"{DIALOG} #f-budget", "120")
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Gift plan made")', problems)
    c = their_client(h, "gweng")
    lines = c.get(f"/ui/api/budgets/{budget['id']}/plan", params={"month": month[:7]}).json()
    assert gifts not in {x["categoryId"] for x in lines["lines"]}
    c.close()
    assert problems == []
    page.close()


def test_deleting_a_plan_asks_and_its_gifts_go_with_it(browser, household):
    h = household
    plan = made(make(h.c, "GfPln", name="Dot Gifts", sex="female"))
    made(make(h.c, "Gift", description="Yo-yo", planId=plan["id"], people=plan["receivers"]))
    page, problems = signed_in(browser, h, f"/ui/gifts/plans/{plan['id']}", "text=Yo-yo")
    page.get_by_role("button", name="Edit Plan").click()
    wait(page, f"{SAVE}:enabled", problems)
    page.locator(DIALOG).get_by_role("button", name="Delete Plan").click()
    assert page.locator("#confirm-title").inner_text() == "Delete Dot Gifts's birthday?"
    page.get_by_role("button", name="No", exact=True).click()
    page.locator(DIALOG).get_by_role("button", name="Delete Plan").click()
    page.get_by_role("button", name="Yes", exact=True).click()
    box = '.dialog-ask-box.question[data-code="question.plan-gifts-deleted"]'
    wait(page, box, problems)
    page.click(f'{box} button:has-text("Confirm")')
    wait(page, f'{SAVED_TOAST}:has-text("Gift plan deleted")', problems)
    page.wait_for_url("**/ui/gifts/plans")
    assert h.c.get(f"/ui/api/gift-plans/{plan['id']}").status_code == 404
    assert not [g for g in h.c.get("/ui/api/gifts").json()["items"] if g["description"] == "Yo-yo"]
    # The save that asked first is the answer the test brought about.
    assert [p for p in problems if "409 for" not in p] == []
    page.close()


def test_a_plans_page_shows_its_people_gifts_spending_and_activity(browser, household, max_plan):
    h = household
    made(make(h.c, "Gift", description="Wallet", planId=max_plan["id"],
              people=[max_plan["personId"]], status="bought", occasionYear=TODAY.year,
              cost="45"))  # fmt: skip
    page, problems = signed_in(browser, h, f"/ui/gifts/plans/{max_plan['id']}", "text=Wallet")
    receivers = page.locator('main .card:has(h3:text-is("Receivers"))')
    expect(receivers.get_by_role("link", name="Max Gifts")).to_have_count(1)
    expect(receivers).to_contain_text("friend")
    expect(page.locator('main .card:has(h3:text-is("Givers"))')).to_contain_text("Admin")
    expect(page.locator('main .card:has(h3:text-is("Linked Readers"))')).to_contain_text("None")
    gifts = page.locator('main .card:has(h3:has-text("Gifts"))')
    expect(gifts.locator("h4", has_text="Max Gifts")).to_have_count(1)
    expect(gifts).to_contain_text("Wallet")
    year = (
        'main .card:has(h3:text-is("Spending")) '
        f'[role=row]:has([role=gridcell]:text-is("{TODAY.year}"))'
    )
    wait(page, year, problems)
    spend = page.locator(year)
    assert re.sub(r"\s+", " ", spend.inner_text()).split(" ")[1:] == ["$45", "$300"]
    activity = 'main .card:has(h3:text-is("Activity"))'
    wait(page, f'{activity}:has-text("made the gift plan")', problems)
    expect(page.locator(activity)).to_contain_text("“Wallet”")
    # The receiver's name opens their page.
    receivers.get_by_role("link", name="Max Gifts").click()
    page.wait_for_url(f"**/ui/gifts/people/{max_plan['personId']}")
    assert problems == []
    page.close()


def test_a_person_a_linked_servers_user_may_be_is_named_on_their_dialog(
    browser, household, max_plan
):
    """S10.3, S11.5.1.2: a person a linked server's user may be is named on the person's
    dialog with that server, Join Them beside. The person's answer is changed in the page."""
    h = household
    pid = max_plan["personId"]
    them = {"id": "User_linked", "name": "Max Doe", "server": "doe-parents"}

    def person(route):
        got = pass_on(route)
        route.fulfill(response=got, json={**got.json(), "sameAs": [them]})

    page, problems = signed_in(browser, h, "/ui/gifts/people", "main")
    page.route(re.compile(rf"/ui/api/persons/{pid}(\?|$)"), person)
    try:
        page.goto(f"{h.base}/ui/gifts/people/{pid}")
        page.get_by_role("button", name="Edit Person").click()
        said = msg.text(
            "note.linked-person-may-be", {"them": "Max Doe", "server": "doe-parents",
                                          "name": "Max Gifts"}
        )  # fmt: skip
        notice = page.locator(f"{DIALOG} .attention", has_text=said)
        expect(notice.get_by_role("button", name="Join Them")).to_be_visible()
        page.click(".dialog-x")
    finally:
        page.unroute_all(behavior="ignoreErrors")
    assert problems == []
    page.close()


def test_a_persons_page_shows_their_plans_ideas_and_what_was_given(browser, household, max_plan):
    h = household
    made(make(h.c, "Gift", description="Telescope", people=[max_plan["personId"]]))
    made(make(h.c, "Gift", description="Scarf", people=[max_plan["personId"]], status="given",
              occasion="birthday", occasionYear=TODAY.year - 1, cost="35"))  # fmt: skip
    page, problems = signed_in(
        browser, h, f"/ui/gifts/people/{max_plan['personId']}", "text=Telescope"
    )
    plans = page.locator('main .card:has(h3:text-is("Plans They Receive In"))')
    expect(plans).to_contain_text("Max Gifts's birthday")
    expect(plans).to_contain_text("Dog day: Max Gifts and Mia Gifts")
    ideas = page.locator('main .card:has(h3:text-is("Ideas"))')
    expect(ideas.locator(".list-item", has_text="Telescope")).to_contain_text("Direct")
    given = page.locator('main :is(tr, [role=row]):has-text("Scarf")')
    assert re.sub(r"\s+", " ", given.inner_text()).startswith(
        f"{TODAY.year - 1} Scarf Direct · Birthday Given"
    )
    # Edit Person holds the person's own fields and their relationships.
    page.get_by_role("button", name="Edit Person").click()
    wait(page, f"{DIALOG} [data-help=their-relationships]", problems)
    assert page.input_value(f"{DIALOG} #f-name") == "Max Gifts"
    said = re.sub(r"\s+", " ", page.locator(f"{DIALOG} .small:has(b)").first.inner_text())
    assert said == "Friend to you"  # how it is worked out is the guide's (R3.12)
    family = page.locator(f"{DIALOG} [data-help=their-relationships]").inner_text()
    assert "Mia Gifts (wife)" in family and "Admin (friend)" in family, family
    expect(page.locator(f"{DIALOG} #f-budget")).to_have_count(0)
    press_in_dialog(page, "Escape")
    wait(page, DIALOG, problems, state="detached")
    assert problems == []
    page.close()


def test_a_gift_put_into_a_plan_says_who_sees_it_and_only_its_maker_takes_it_out(
    browser, household
):
    h = household
    nia = join(h, "niag", "Nia Gifts")
    plan = made(make(h.c, "GfPln", name="Oli Gifts", sex="male", givers=[me(h.c), nia["id"]]))
    oli = plan["receivers"][0]
    drum = made(make(h.c, "Gift", description="Drum", people=[oli]))
    c = their_client(h, "niag")
    flute = made(make(c, "Gift", description="Flute", planId=plan["id"], people=[oli]))
    c.close()
    page, problems = signed_in(browser, h, "/ui/gifts/gifts", GIFTS)
    # Not its maker: the plan field is off, saying who takes it out.
    row_by_id(page, GIFTS, flute["id"]).locator(".row-tool").click()
    wait(page, f"{SAVE}:enabled", problems)
    locked = page.locator(f"{DIALOG} #f-plan")
    assert locked.get_attribute("aria-disabled") == "true"
    assert (
        locked.get_attribute("data-tip") == "Only Nia Gifts, who made it, takes it out of its plan."
    )
    press_in_dialog(page, "Escape")
    wait(page, DIALOG, problems, state="detached")
    # A direct gift of the admin's, put into the plan: its givers will see it.
    row_by_id(page, GIFTS, drum["id"]).locator(".row-tool").click()
    wait(page, f"{SAVE}:enabled", problems)
    assert page.locator(f"{DIALOG} .field:has(#f-plan) .hint").count() == 0
    choose(page, f"{DIALOG} #f-plan", plan["id"])
    hint = page.locator(f"{DIALOG} .field:has(#f-plan) .hint").inner_text()
    assert hint in (
        "The plan’s givers (Admin, Nia Gifts) will see it.",
        "The plan’s givers (Nia Gifts, Admin) will see it.",
    ), hint
    expect(page.locator(f"{DIALOG} #f-occasion")).to_have_count(0)
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Gift saved")', problems)
    assert gift_named(h.c, "Drum")["planId"] == plan["id"]
    in_plan = row_by_id(page, GIFTS, drum["id"]).locator(f'a:text-is("{plan["title"]}")')
    expect(in_plan).to_be_visible()
    assert problems == []
    page.close()


def test_an_idea_given_a_year_is_planned_and_planned_again_as_an_idea_has_none(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/gifts/gifts", 'button:has-text("Add Gift")')
    page.click('button:has-text("Add Gift")')
    wait(page, f"{SAVE}:enabled", problems)
    status = f"{DIALOG} #x-status [aria-checked=true]"
    assert page.locator(status).inner_text() == "Idea"
    assert shown(page, f"{DIALOG} #f-plan") == "None: a direct gift"
    assert page.get_attribute(f"{DIALOG} #f-year", "placeholder") == "none: an idea"
    page.fill(f"{DIALOG} #f-year", str(TODAY.year))
    wait(page, f'{status}:text-is("Planned")', problems)
    page.locator(f"{DIALOG} #x-status").get_by_role("radio", name="Idea").click()
    assert page.input_value(f"{DIALOG} #f-year") == ""
    # A named occasion has its name.
    choose(page, f"{DIALOG} #f-occasion", "custom")
    wait(page, f"{DIALOG} #f-occasion-name", problems)
    choose(page, f"{DIALOG} #f-occasion", "birthday")
    expect(page.locator(f"{DIALOG} #f-occasion-name")).to_have_count(0)
    press_in_dialog(page, "Escape")
    page.click('.dialog-ask-buttons button:has-text("Discard")')
    wait(page, DIALOG, problems, state="detached")
    assert problems == []
    page.close()


def test_a_gift_is_paid_with_a_purchase_given_a_document_and_deleted(browser, household, max_plan):
    from test_documents import png  # a color of its own: the same file is the same document

    h = household
    made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{TODAY - dt.timedelta(days=2)}",
              amount="-45.00", payee="Toy Shop"))  # fmt: skip
    made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{TODAY - dt.timedelta(days=3)}",
              amount="-12.00"))  # fmt: skip
    train = made(make(h.c, "Gift", description="Train set", people=[max_plan["personId"]],
                      status="idea"))  # fmt: skip
    row = 'main :is(tr, [role=row]):has-text("Train set")'
    page, problems = signed_in(browser, h, "/ui/gifts/gifts", GIFTS)
    row_by_id(page, GIFTS, train["id"]).locator(".row-tool").click()
    wait(page, f"{SAVE}:enabled", problems)
    # Received, it is from someone, with its receivers and a thank-you; bought, paid with
    # something.
    page.locator(f"{DIALOG} #x-status").get_by_role("radio", name="Received").click()
    wait(page, f'{DIALOG} label:text-is("From")', problems)
    expect(page.locator(DIALOG).get_by_role("switch", name="Thank-you sent")).to_have_count(1)
    me_chip = page.locator(f'{DIALOG} button[aria-label="Remove Admin"]')
    assert me_chip.get_attribute("data-tip") == "Whoever records it is always one of them."
    page.locator(f"{DIALOG} #x-status").get_by_role("radio", name="Bought").click()
    wait(page, f"{DIALOG} #f-paid-with", problems)
    choose(page, f"{DIALOG} #f-occasion", "holiday:christmas")
    choose(page, f"{DIALOG} #f-occasion", "")
    page.fill(f"{DIALOG} #f-year", str(TODAY.year))
    # A purchase with no payee is named a purchase.
    paid = choices(page, f"{DIALOG} #f-paid-with")
    unnamed = [x for x in paid if "Purchase · " in x]
    assert unnamed[0].endswith("Checking -12.00"), unnamed
    choose(page, f"{DIALOG} #f-paid-with", label=next(x for x in paid if "Toy Shop" in x))
    # Its cost is the purchase's, until one is typed.
    assert page.input_value(f"{DIALOG} #f-cost") == "45.00"
    page.set_input_files(
        "#f-gift-files",
        files=[{"name": "train.png", "mimeType": "image/png", "buffer": png((90, 60, 200))}],
    )
    wait(page, f'{DIALOG} label[for=f-gift-files]:has-text("Attach Document (1)")', problems)
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Gift saved")', problems)
    g = gift_named(h.c, "Train set")
    assert (g["status"], g["occasion"], float(g["cost"]), g["receivers"]) == (
        "bought",
        None,
        45.0,
        [],
    )
    assert g["paid"]["payee"] == "Toy Shop" and len(g["documents"]) == 1
    # Deleted from its dialog, asked first.
    row_by_id(page, GIFTS, train["id"]).locator(".row-tool").click()
    wait(page, f"{SAVE}:enabled", problems)
    page.locator(DIALOG).get_by_role("button", name="Delete").click()
    assert page.locator("#confirm-title").inner_text() == "Delete This Gift?"
    page.get_by_role("button", name="No", exact=True).click()
    expect(page.locator(row)).to_have_count(1)
    page.locator(DIALOG).get_by_role("button", name="Delete").click()
    page.get_by_role("button", name="Yes", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Gift deleted")', problems)
    wait(page, row, problems, state="detached")
    assert problems == []
    page.close()


def test_a_gift_paid_long_ago_keeps_its_purchase_among_the_choices(browser, household, max_plan):
    # The purchases offered are the last 90 days'; the one the gift was paid with stays.
    h = household
    old = made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{months_back(5)}-10",
                    amount="-80.00", payee="Old Toy Shop"))  # fmt: skip
    horse = made(make(h.c, "Gift", description="Rocking horse", people=[max_plan["personId"]],
                      status="bought", occasionYear=TODAY.year, cost="80",
                      transactionId=old["id"]))  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/gifts/gifts", GIFTS)
    row_by_id(page, GIFTS, horse["id"]).locator(".row-tool").click()
    wait(page, f"{SAVE}:enabled", problems)
    chosen = shown(page, f"{DIALOG} #f-paid-with")
    assert chosen.startswith("Old Toy Shop · "), chosen
    press_in_dialog(page, "Escape")
    wait(page, DIALOG, problems, state="detached")
    assert problems == []
    page.close()


def test_a_received_gifts_other_receiver_reads_it_and_ticks_the_thank_you(browser, household):
    """S7.8.3: the admin records a gift from Tia that came to her and Uma; Uma sees it read, but
    for the thank-you, which she ticks."""
    h = household
    uma = join(h, "umag", "Uma Gifts")
    tia = made(make(h.c, "Persn", name="Tia Gifts", sex="female"))
    jam = made(make(h.c, "Gift", description="Jam", people=[tia["id"]], status="received",
                    occasion="holiday:christmas", occasionYear=TODAY.year - 1,
                    receivers=[me(h.c), uma["id"]]))  # fmt: skip
    page, problems = signed_in_as(browser, h, "umag", "/ui/gifts/gifts", GIFTS)
    row_by_id(page, GIFTS, jam["id"]).locator(".row-tool").click()
    wait(page, f"{SAVE}:enabled", problems)
    expect(page.locator(f"{DIALOG} .reads").first).to_be_visible()
    assert page.locator(f"{DIALOG} #f-year").inner_text() == str(TODAY.year - 1)
    delete = page.locator(DIALOG).get_by_role("button", name="Delete")
    assert delete.get_attribute("data-tip") == "Only Admin, who recorded it, changes it."
    page.locator(DIALOG).get_by_role("switch", name="Thank-you sent").click()
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Gift saved")', problems)
    assert gift_named(h.c, "Jam")["thankYou"] is True
    assert problems == []
    page.close()


def test_a_private_person_by_the_name_typed_is_asked_to_be_shared(browser, household):
    # Hidden from one who isn't an admin, and isn't shared it (R3.14).
    h = household
    join(h, "gina", "Gina Gifts")
    join(h, "hank", "Hank Gifts")
    c = their_client(h, "gina")
    made(make(c, "Persn", name="Pat Private", sex="female", private=True))
    c.close()
    page, problems = signed_in_as(
        browser, h, "hank", "/ui/gifts/people", 'button:has-text("Add Person")'
    )
    page.click('button:has-text("Add Person")')
    wait(page, f"{DIALOG} #f-name", problems)
    page.fill(f"{DIALOG} #f-name", "Pat Private")
    choose(page, f"{DIALOG} #f-sex", "female")
    page.click(SAVE)
    notice = f'{DIALOG} .notice:has-text("Pat Private is already here")'
    wait(page, notice, problems)
    assert ", kept private by Gina Gifts." in page.locator(notice).inner_text()
    page.locator(notice).get_by_role("button", name="Yes, ask to share").click()
    wait(page, f'{SAVED_TOAST}:has-text("Asked Gina Gifts to share Pat Private")', problems)
    wait(page, DIALOG, problems, state="detached")
    # The save refused for the name already here is the answer the test brought about.
    assert [p for p in problems if "/ui/api/save" not in p] == []
    page.close()


def test_a_person_already_here_is_used_and_another_is_added_then_deleted(browser, household):
    h = household
    made(make(h.c, "Persn", name="Ola Gifts", sex="female"))
    page, problems = signed_in(browser, h, "/ui/gifts/people", 'button:has-text("Add Person")')
    # By a name already here: Use shows that person's page instead.
    page.click('button:has-text("Add Person")')
    page.fill(f"{DIALOG} #f-name", "Ola Gifts")
    choose(page, f"{DIALOG} #f-sex", "female")
    page.click(SAVE)
    wait(page, f'{DIALOG} .notice:has-text("Ola Gifts is already here")', problems)
    page.click(f'{DIALOG} button[aria-label="Yes, use Ola Gifts"]')
    page.wait_for_url(f"**/ui/gifts/people/{person_id(h, 'Ola Gifts')}")
    # A new one is added and its page shown; deleted, it goes for everyone.
    page.goto(h.base + "/ui/gifts/people")
    page.click('button:has-text("Add Person")')
    page.fill(f"{DIALOG} #f-name", "Pia Gifts")
    choose(page, f"{DIALOG} #f-sex", "female")
    page.fill(f"{DIALOG} #f-birth-date", "Mar 5, 2016")
    page.fill(f"{DIALOG} #f-notes", "Size 8 shoes.\nCollects blue glass.")
    page.click(SAVE)
    wait(page, f'{SAVED_TOAST}:has-text("Pia Gifts added")', problems)
    pia = person_id(h, "Pia Gifts")
    page.wait_for_url(f"**/ui/gifts/people/{pia}")
    p = h.c.get(f"/ui/api/persons/{pia}").json()
    assert (p["birthDate"], p["notes"]) == ("2016-03-05", "Size 8 shoes.\nCollects blue glass.")
    wait(page, '.card:has(h3:text-is("Notes")):has-text("Collects blue glass.")', problems)
    page.get_by_role("button", name="Edit Person").click()
    wait(page, f"{SAVE}:enabled", problems)
    page.locator(DIALOG).get_by_role("button", name="Delete Person").click()
    assert page.locator("#confirm-title").inner_text() == "Delete Pia Gifts for Everyone?"
    page.get_by_role("button", name="Yes", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Pia Gifts deleted")', problems)
    names = [x["name"] for x in h.c.get("/ui/api/persons").json()["items"]]
    assert "Pia Gifts" not in names
    page.wait_for_url("**/ui/gifts/people")
    assert [x for x in problems if "/ui/api/save" not in x] == []
    page.close()


def test_a_gift_above_the_exclusion_is_flagged_and_a_deleted_person_named_so(browser, household):
    h = household
    quinn = made(make(h.c, "Persn", name="Quinn Gifts", sex="male"))
    plan = made(make(h.c, "GfPln", occasion="holiday", holiday="christmas",
                     receivers=[quinn["id"]], budget="20000"))  # fmt: skip
    made(make(h.c, "Gift", description="Down payment", people=[quinn["id"]], planId=plan["id"],
              status="given", cost="25000", cash=True, occasionYear=TODAY.year))  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/gifts/spending", "main .card h3")
    flag = page.locator('main .notice:has-text("Quinn Gifts")')
    wait(page, 'main .notice:has-text("Quinn Gifts")', problems)
    said = re.sub(r"\s+", " ", flag.inner_text())
    assert re.fullmatch(
        rf"Quinn Gifts: \$25,000 given in {TODAY.year}, above the \$[\d,]+ exclusion · Form 709",
        said,
    ), said
    # By plan, against its budget; by person, what was spent alone.
    by_plan = page.locator('main .card:has(h3:has-text("By Plan")) .list-item',
                           has_text="Christmas: Quinn Gifts")  # fmt: skip
    expect(by_plan).to_contain_text("of $20,000")
    expect(by_plan.locator(".bar")).to_have_count(1)
    line = page.locator('main .card:has(h3:has-text("By Person")) .list-item', has_text="Quinn")
    expect(line.locator(".bar")).to_have_count(0)
    # Deleted, the person is still named, as deleted (S7.8.6).
    made(remove(h.c, "Persn", h.c.get(f"/ui/api/persons/{quinn['id']}").json(), confirm=True))
    page.reload()
    wait(page, 'main .notice:has-text("Quinn Gifts (deleted): ")', problems)
    assert problems == []
    page.close()


def test_each_tab_is_empty_for_one_with_nothing(browser, household):
    h = household
    join(h, "hana", "Hana Empty")
    page, problems = signed_in_as(browser, h, "hana", "/ui/gifts", "main .empty")
    assert page.locator("main .empty").inner_text() == "No occasions in the next 60 days"
    page.goto(h.base + "/ui/gifts/plans")
    wait(page, 'main .grid-status:has-text("No gift plans yet")', problems)
    expect(page.locator('main h3:has-text("Past Plans")')).to_have_count(0)
    page.goto(h.base + "/ui/gifts/gifts")
    wait(page, 'main .grid-status:has-text("No gifts yet")', problems)
    page.get_by_role("button", name="Given", exact=True).click()
    wait(page, 'main .grid-status:has-text("No gifts with that status yet")', problems)
    page.goto(h.base + "/ui/gifts/spending")
    wait(page, 'main .card:has(h3:has-text("By Person")) .empty', problems)
    assert page.locator('main .card:has(h3:has-text("By Plan")) .empty').inner_text() == (
        "No gift plans yet"
    )
    assert page.locator('main .card:has(h3:has-text("By Person")) .empty').inner_text() == (
        "No people yet"
    )
    assert page.locator('main .card:has(h3:has-text("By Occasion")) .empty').inner_text() == (
        "Nothing bought or given yet"
    )
    assert problems == []
    page.close()


@pytest.mark.parametrize(
    ("tab", "path"),
    [
        ("", "**/ui/api/gifts/upcoming*"),
        ("/plans", re.compile(r"/ui/api/gift-plans(\?|$)")),
        ("/people", re.compile(r"/ui/api/persons(\?|$)")),
        ("/gifts", re.compile(r"/ui/api/gifts(\?|$)")),
        ("/spending", "**/ui/api/gifts/spending*"),
    ],
)
def test_each_tab_that_fails_to_load_says_so(browser, household, tab, path):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(path, lambda route: route.fulfill(status=500, json={}))
    page.goto(h.base + "/ui/gifts" + tab)
    wait(page, "main .notice.bad", problems)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()


def test_a_plans_page_that_fails_to_load_says_so(browser, household, max_plan):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(f"**/ui/api/gift-plans/{max_plan['id']}", lambda r: r.fulfill(status=500, json={}))
    page.goto(h.base + f"/ui/gifts/plans/{max_plan['id']}")
    wait(page, "main .notice.bad", problems)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()
