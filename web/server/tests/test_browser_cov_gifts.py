"""Gifts (requirements S7.7, S7.8, S12.2.8), in headless Chromium: Upcoming's occasions (today,
tomorrow, inside the reminder time, an anniversary's count) and a gift added from one; a gift's
dialog (its status, occasion, the purchase it was paid with, a receipt attached, deleted); a
gift plan's dialog (holidays, a date added, a birthday refused at its field, the person's
relationships, a private person asked to be shared, the plan and the person deleted); the gift
above the annual exclusion flagged on Spending; each tab empty, and failed."""

import datetime as dt
import re

import pytest
from browser import SAVED_TOAST, made, months_back, press_in_dialog, signed_in, wait
from edits import make, remove, share
from joined import join, signed_in_as, their_client
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov-gifts")]

DIALOG = ".dialog"
TODAY = dt.date.today()
TOMORROW = TODAY + dt.timedelta(days=1)


def person_id(h, name: str) -> str:
    return next(p["id"] for p in h.c.get("/ui/api/persons").json()["items"] if p["name"] == name)


@pytest.fixture(scope="module")
def max_plan(household):
    """Max, born on this day in 1985 and married to Mia tomorrow in 2018, a friend of the
    admin's; his plan reminds him 30 days ahead, gives for Christmas, and keeps a day of his
    own (his adoption of a dog, tomorrow in 2020) and an anniversary (moving in, a year ago
    tomorrow)."""
    h = household
    plan = made(
        make(h.c, "GfPln", name="Max Gifts", sex="male", birthMonth=TODAY.month,
             birthDay=TODAY.day, birthYear=1985, leadDays=30,
             occasions=[{"kind": "holiday", "holiday": "christmas"},
                        {"kind": "custom", "name": "Dog day", "month": TOMORROW.month,
                         "day": TOMORROW.day, "year": 2020},
                        {"kind": "anniversary", "name": "Moved in", "month": TOMORROW.month,
                         "day": TOMORROW.day, "year": TOMORROW.year - 1}])
    )  # fmt: skip
    mia = made(make(h.c, "Persn", name="Mia Gifts", sex="female", birthYear=1986))
    made(make(h.c, "Rltn", person1Id=plan["personId"], person2Id=mia["id"], relation="spouse",
              fromDate=f"2018-{TOMORROW:%m-%d}"))  # fmt: skip
    me = h.c.get("/ui/api/profile").json()["personId"]
    made(make(h.c, "Rltn", person1Id=me, person2Id=plan["personId"], relation="friend"))
    return plan


def upcoming_row(name: str, label: str) -> str:
    return f'main .card .list-item:has(.row-name:text-is("{name} · {label}"))'


def test_upcoming_shows_today_tomorrow_and_the_reminder_and_adds_a_gift_from_one(
    browser, household, max_plan
):
    h = household
    birthday = upcoming_row("Max Gifts", f"Birthday (turns {TODAY.year - 1985})")
    page, problems = signed_in(browser, h, "/ui/gifts", birthday)
    more = page.locator(f"{birthday} .row-more").inner_text()
    assert more.endswith("· today · soon"), more
    # An anniversary's count, and a day of the plan's own, tomorrow.
    years = TOMORROW.year - 2018
    wedding = upcoming_row("Max Gifts", f"Wedding anniversary ({years} years)")
    wait(page, wedding, problems)
    assert page.locator(f"{wedding} .row-more").inner_text().endswith("· in 1 day · soon")
    dog = upcoming_row("Max Gifts", f"Dog day ({TOMORROW.year - 2020} years)")
    expect(page.locator(dog)).to_have_count(1)
    expect(page.locator(upcoming_row("Max Gifts", "Moved in (1 year)"))).to_have_count(1)
    page.get_by_role("button", name="Add a gift for Max Gifts's birthday").click()
    wait(page, f'{DIALOG}:has-text("Add a Gift") footer button.primary:enabled', problems)
    assert page.locator(f"{DIALOG} #x-status [aria-checked=true]").inner_text() == "Planned"
    assert page.locator(f"{DIALOG} #f-occasion option:checked").inner_text() == (
        f"Birthday {TODAY.year}"
    )
    page.fill(f"{DIALOG} #f-description", "Kite")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Gift saved")', problems)
    [kite] = [g for g in h.c.get("/ui/api/gifts").json()["items"] if g["description"] == "Kite"]
    assert (kite["status"], kite["occasion"], kite["occasionYear"]) == (
        "planned",
        "birthday",
        TODAY.year,
    )
    assert [p["id"] for p in kite["people"]] == [max_plan["personId"]]
    # Added from the list's own button, a gift is an idea, for no one yet.
    page.locator("main").get_by_role("button", name="Add a Gift", exact=True).click()
    wait(page, f'{DIALOG}:has-text("Add a Gift") footer button.primary:enabled', problems)
    assert page.locator(f"{DIALOG} #x-status [aria-checked=true]").inner_text() == "Idea"
    assert page.locator(f"{DIALOG} #f-occasion option:checked").inner_text() == (
        "No date (an idea)"
    )
    press_in_dialog(page, "Escape")
    wait(page, DIALOG, problems, state="detached")
    assert problems == []
    page.close()


def test_a_gift_is_paid_with_a_purchase_given_a_receipt_and_deleted(browser, household, max_plan):
    from test_receipts import png  # a colour of its own: the same file is the same receipt

    h = household
    made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{TODAY - dt.timedelta(days=2)}",
              amount="-45.00", payee="Toy Shop"))  # fmt: skip
    made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{TODAY - dt.timedelta(days=3)}",
              amount="-12.00"))  # fmt: skip
    made(make(h.c, "Gift", description="Train set", people=[max_plan["personId"]],
              status="idea"))  # fmt: skip
    row = 'main tr:has-text("Train set")'
    page, problems = signed_in(browser, h, "/ui/gifts/gifts", row)
    page.locator(f"{row} .row-tool").click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    # Received, it is from someone, with a thank-you; bought, it was paid with something.
    page.locator(f"{DIALOG} #x-status").get_by_role("radio", name="Received").click()
    wait(page, f'{DIALOG} label:text-is("From")', problems)
    expect(page.locator(DIALOG).get_by_role("switch", name="Thank-you sent")).to_have_count(1)
    page.locator(f"{DIALOG} #x-status").get_by_role("radio", name="Bought").click()
    wait(page, f"{DIALOG} #f-paid-with", problems)
    # The wedding anniversary is one of his occasions; this year's Christmas chosen, then none.
    labels = page.eval_on_selector_all(
        f"{DIALOG} #f-occasion option", "os => os.map((o) => o.textContent)"
    )
    assert f"Wedding anniversary {TODAY.year}" in labels
    page.select_option(f"{DIALOG} #f-occasion", label=f"Christmas {TODAY.year}")
    page.select_option(f"{DIALOG} #f-occasion", label="No date (an idea)")
    # A purchase with no payee is named a purchase.
    unnamed = page.locator(f"{DIALOG} #f-paid-with option", has_text="Purchase · ")
    assert unnamed.first.inner_text().endswith("Checking -12.00")
    option = page.locator(f"{DIALOG} #f-paid-with option", has_text="Toy Shop")
    page.select_option(f"{DIALOG} #f-paid-with", value=option.get_attribute("value"))
    # Its cost is the purchase's, until one is typed.
    assert page.input_value(f"{DIALOG} #f-cost") == "45.00"
    page.set_input_files(
        "#f-gift-files",
        files=[{"name": "train.png", "mimeType": "image/png", "buffer": png((90, 60, 200))}],
    )
    wait(page, f'{DIALOG} label[for=f-gift-files]:has-text("Attach a Receipt (1)")', problems)
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Gift saved")', problems)
    [g] = [x for x in h.c.get("/ui/api/gifts").json()["items"] if x["description"] == "Train set"]
    assert (g["status"], g["occasion"], float(g["cost"])) == ("bought", None, 45.0)
    assert g["paid"]["payee"] == "Toy Shop" and len(g["documents"]) == 1
    # Deleted from its dialog, asked first.
    page.locator(f"{row} .row-tool").click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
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
    made(make(h.c, "Gift", description="Rocking horse", people=[max_plan["personId"]],
              status="bought", cost="80", transactionId=old["id"]))  # fmt: skip
    row = 'main tr:has-text("Rocking horse")'
    page, problems = signed_in(browser, h, "/ui/gifts/gifts", row)
    page.locator(f"{row} .row-tool").click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    chosen = page.locator(f"{DIALOG} #f-paid-with option:checked").inner_text()
    assert chosen.startswith("Old Toy Shop · "), chosen
    press_in_dialog(page, "Escape")
    wait(page, DIALOG, problems, state="detached")
    assert problems == []
    page.close()


def test_a_plans_holidays_dates_and_birthday_are_changed_and_refused_at_their_field(
    browser, household, max_plan
):
    h = household
    made(make(h.c, "GfPln", name="Ned Gifts", sex="male", birthMonth=3, birthDay=4,
              occasions=[{"kind": "holiday", "holiday": "christmas"}]))  # fmt: skip
    row = 'main tr:has-text("Ned Gifts")'
    page, problems = signed_in(browser, h, "/ui/gifts/people", row)
    page.locator(f"{row} .row-tool").click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    christmas = page.locator(f"{DIALOG} #x-holidays").get_by_role("button", name="Christmas")
    christmas.click()
    expect(christmas).to_have_attribute("aria-pressed", "false")
    christmas.click()
    expect(christmas).to_have_attribute("aria-pressed", "true")
    valentines = page.locator(f"{DIALOG} #x-holidays").get_by_role("button", name="Valentine's Day")
    valentines.click()
    wait(page, f"{DIALOG} #x-holiday-budget-valentines", problems)
    page.locator(DIALOG).get_by_role("button", name="Add a Date").click()
    wait(page, f"{DIALOG} #x-date-name-0", problems)
    page.fill(f"{DIALOG} #x-date-name-0", "Name day")
    page.fill(f"{DIALOG} [aria-label=On]", "12")
    page.fill(f"{DIALOG} [aria-label=On]", "")
    page.fill(f"{DIALOG} [aria-label=On]", "12-06")
    # A birthday typed some other way is refused, in the words saying how to type it.
    page.fill(f"{DIALOG} #f-birthday", "March 4th")
    page.click(f"{DIALOG} footer button.primary")
    err = f"{DIALOG} .field:has(#f-birthday) .err"
    wait(page, err, problems)
    assert page.locator(err).inner_text() == "Type 2018-10-20, or 10-20 without the year."
    page.fill(f"{DIALOG} #f-birthday", "2016-03-05")
    page.click(f"{DIALOG} footer button.primary")
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)
    ned = h.c.get(f"/ui/api/persons/{person_id(h, 'Ned Gifts')}").json()
    assert (ned["birthMonth"], ned["birthDay"], ned["birthYear"]) == (3, 5, 2016)
    [plan] = [p for p in h.c.get("/ui/api/gift-plans").json()["items"]
              if p["personId"] == ned["id"]]  # fmt: skip
    got = sorted(
        (o["kind"], o.get("name"), o.get("month"), o.get("day")) for o in plan["occasions"]
    )
    assert got == [("anniversary", "Name day", 12, 6), ("holiday", None, None, None),
                   ("holiday", None, None, None)]  # fmt: skip
    assert sorted(o["holiday"] for o in plan["occasions"] if o["holiday"]) == [
        "christmas",
        "valentines",
    ]
    assert problems == []
    page.close()


def test_a_plans_person_shows_their_relationships_and_what_they_were_given(
    browser, household, max_plan
):
    h = household
    made(make(h.c, "Gift", description="Scarf", people=[max_plan["personId"]], status="given",
              occasion="birthday", occasionYear=TODAY.year - 1, cost="35"))  # fmt: skip
    made(make(h.c, "Gift", description="Card", people=[max_plan["personId"]], status="given",
              occasion="holiday:christmas", occasionYear=TODAY.year - 1))  # fmt: skip
    row = 'main tr:has-text("Max Gifts")'
    page, problems = signed_in(browser, h, "/ui/gifts/people", row)
    page.locator(f"{row} .row-tool").click()
    wait(page, f"{DIALOG} [data-help=their-relationships]", problems)
    said = page.locator(f"{DIALOG} [data-help=the-person] .small:has(b)").inner_text()
    assert re.sub(r"\s+", " ", said) == "Friend to you, worked out from relationships."
    family = page.locator(f"{DIALOG} [data-help=their-relationships]").inner_text()
    assert family.startswith("Max's family and friends: ")
    assert "Mia Gifts (wife)" in family and "Admin (friend)" in family, family
    wait(page, f"{DIALOG} [data-help=given-before]", problems)
    given = page.locator(f'{DIALOG} .list-item:has-text("Scarf")').inner_text()
    assert re.sub(r"\s+", " ", given).startswith(f"Scarf · Birthday {TODAY.year - 1}"), given
    # One given with no cost shows none.
    card = page.locator(f'{DIALOG} .list-item:has-text("Card")')
    expect(card.locator(".amt")).to_have_count(0)
    press_in_dialog(page, "Escape")
    wait(page, DIALOG, problems, state="detached")
    # Opened, last year's occasion is its own choice, beside this year's and next.
    page.goto(h.base + "/ui/gifts/gifts")
    wait(page, 'main tr:has-text("Scarf") .row-tool', problems)
    page.locator('main tr:has-text("Scarf") .row-tool').click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    assert page.locator(f"{DIALOG} #f-occasion option:checked").inner_text() == (
        f"Birthday {TODAY.year - 1}"
    )
    press_in_dialog(page, "Escape")
    wait(page, DIALOG, problems, state="detached")
    assert problems == []
    page.close()


def test_a_plan_shared_reads_its_holidays_and_its_person_is_its_owners_to_change(
    browser, household
):
    """S12.18.6, S10.10.1: a plan shared to read shows its holidays read; one shared to change
    leaves its person, the owner's, read; the owner's private person says so."""
    h = household
    ivan = join(h, "ivan", "Ivan Gifts")
    pri = made(make(h.c, "Persn", name="Rae Private", sex="female", private=True))
    read = made(make(h.c, "GfPln", personId=pri["id"],
                     occasions=[{"kind": "holiday", "holiday": "christmas"}]))  # fmt: skip
    write = made(make(h.c, "GfPln", name="Sol Gifts", sex="male"))
    made(share(h.c, "gift-plan", read["id"], users={ivan["id"]: "read"}))
    made(share(h.c, "gift-plan", write["id"], users={ivan["id"]: "write"}))
    # The owner sees their private person marked so.
    page, problems = signed_in(browser, h, "/ui/gifts/people", 'main tr:has-text("Rae Private")')
    page.locator('main tr:has-text("Rae Private") .row-tool').click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    assert page.locator(f"{DIALOG} [data-help=the-person] .small.dim").first.inner_text() == (
        "The person (private: listed only for those it is shared with)"
    )
    assert problems == []
    page.close()
    page, problems = signed_in_as(browser, h, "ivan", "/ui/gifts/people", 'main tr:has-text("Sol")')
    page.locator('main tr:has-text("Rae Private") .row-tool').click()
    wait(page, f"{DIALOG} [aria-label=Holidays]", problems)
    assert page.locator(f"{DIALOG} [aria-label=Holidays]").inner_text() == "Christmas"
    press_in_dialog(page, "Escape")
    wait(page, DIALOG, problems, state="detached")
    page.locator('main tr:has-text("Sol Gifts") .row-tool').click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    expect(page.locator(f"{DIALOG} .reads [data-help=the-person]")).to_have_count(1)
    expect(page.locator(f"{DIALOG} #x-holidays .chips")).to_have_count(1)
    press_in_dialog(page, "Escape")
    wait(page, DIALOG, problems, state="detached")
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
        browser, h, "hank", "/ui/gifts/people", 'button:has-text("Add a Gift Plan")'
    )
    page.click('button:has-text("Add a Gift Plan")')
    wait(page, f"{DIALOG} #f-name", problems)
    page.fill(f"{DIALOG} #f-name", "Pat Private")
    page.select_option(f"{DIALOG} #f-sex", "female")
    page.click(f"{DIALOG} footer button.primary")
    notice = f'{DIALOG} .notice:has-text("Pat Private is already here")'
    wait(page, notice, problems)
    assert ", kept private by Gina Gifts." in page.locator(notice).inner_text()
    page.locator(notice).get_by_role("button", name="Ask to Share").click()
    wait(page, f'{SAVED_TOAST}:has-text("Asked Gina Gifts to share Pat Private")', problems)
    wait(page, DIALOG, problems, state="detached")
    # The save refused for the name already here is the answer the test brought about.
    assert [p for p in problems if "/ui/api/save" not in p] == []
    page.close()


def test_a_plan_is_shared_and_deleted_then_a_person_with_it(browser, household):
    h = household
    made(make(h.c, "GfPln", name="Ola Gifts", sex="female"))
    made(make(h.c, "GfPln", name="Pia Gifts", sex="female"))
    page, problems = signed_in(browser, h, "/ui/gifts/people", 'main tr:has-text("Ola Gifts")')
    page.locator('main tr:has-text("Ola Gifts") .row-tool').click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    page.locator(DIALOG).get_by_role("button", name="Share").click()
    share = '.dialog:has-text("Share “Gift plan for Ola Gifts”")'
    wait(page, share, problems)
    press_in_dialog(page, "Escape")
    wait(page, share, problems, state="detached")
    # Delete Plan, asked first: No keeps it, Yes deletes it, the person kept.
    page.locator(DIALOG).get_by_role("button", name="Delete Plan").click()
    page.get_by_role("button", name="No", exact=True).click()
    page.locator(DIALOG).get_by_role("button", name="Delete Plan").click()
    assert page.locator("#confirm-title").inner_text() == "Delete the plan?"
    page.get_by_role("button", name="Yes", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Gift plan deleted")', problems)
    wait(page, 'main tr:has-text("Ola Gifts")', problems, state="detached")
    assert person_id(h, "Ola Gifts")
    # Delete Person: the person goes, for everyone, with the plan.
    page.locator('main tr:has-text("Pia Gifts") .row-tool').click()
    wait(page, f"{DIALOG} footer button.primary:enabled", problems)
    page.locator(DIALOG).get_by_role("button", name="Delete Person").click()
    assert page.locator("#confirm-title").inner_text() == "Delete Pia Gifts for everyone?"
    page.get_by_role("button", name="Yes", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Pia Gifts deleted")', problems)
    names = [p["name"] for p in h.c.get("/ui/api/persons").json()["items"]]
    assert "Pia Gifts" not in names
    assert problems == []
    page.close()


def test_a_gift_above_the_exclusion_is_flagged_and_a_deleted_person_named_so(browser, household):
    h = household
    quinn = made(make(h.c, "GfPln", name="Quinn Gifts", sex="male",
                      occasions=[{"kind": "holiday", "holiday": "christmas"}]))  # fmt: skip
    made(make(h.c, "Gift", description="Down payment", people=[quinn["personId"]],
              status="given", occasion="holiday:christmas", cost="25000", cash=True,
              occasionYear=TODAY.year))  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/gifts/spending", "main .card h3")
    flag = page.locator('main .notice:has-text("Quinn Gifts")')
    wait(page, 'main .notice:has-text("Quinn Gifts")', problems)
    said = re.sub(r"\s+", " ", flag.inner_text())
    assert re.fullmatch(
        rf"Quinn Gifts: \$25,000 given in {TODAY.year}, above the \$[\d,]+ exclusion · Form 709",
        said,
    ), said
    # Without a budget, the person's line shows what was spent alone.
    line = page.locator('main .card:has(h3:has-text("By Person")) .list-item', has_text="Quinn")
    expect(line.locator(".bar")).to_have_count(0)
    # Deleted, the person is still named, as deleted (S7.8.6).
    person = h.c.get(f"/ui/api/persons/{quinn['personId']}").json()
    made(remove(h.c, "Persn", person, confirm=True))
    page.reload()
    wait(page, 'main .notice:has-text("Quinn Gifts (deleted): ")', problems)
    assert problems == []
    page.close()


def test_each_tab_is_empty_for_one_with_nothing(browser, household):
    h = household
    join(h, "hana", "Hana Empty")
    page, problems = signed_in_as(browser, h, "hana", "/ui/gifts", "main .empty")
    assert page.locator("main .empty").inner_text() == "Nothing in the next 60 days"
    page.goto(h.base + "/ui/gifts/people")
    wait(page, 'main .empty:has-text("No people yet")', problems)
    page.goto(h.base + "/ui/gifts/gifts")
    wait(page, 'main .empty:has-text("No gifts yet")', problems)
    page.get_by_role("button", name="Given", exact=True).click()
    wait(page, 'main .empty:has-text("No gifts with that status yet")', problems)
    page.goto(h.base + "/ui/gifts/spending")
    wait(page, 'main .card:has(h3:has-text("By Person")) .empty', problems)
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
        ("/people", "**/ui/api/gift-plans*"),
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
