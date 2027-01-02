"""Forms that edit a draft, driven in headless Chromium (requirements S12.15, S17.5.2).

Saved unchanged, every form changes nothing: one table, a row per form. What every draft form
does (the question before discarding, Back, a click outside, typed text, questions, a reload
after a 412) is tested once, on the shared form pieces, through the budget's plan dialog."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

import pytest
from browser import (
    CHECKING_TXNS,
    GRID_ROWS,
    SAVED_TOAST,
    Household,
    asked_discard,
    changed_cell,
    choices,
    choose,
    column_of,
    drawn_row,
    expect_choice,
    grid_cell,
    grid_named,
    grid_rows,
    made,
    months_back,
    pass_on,
    pick_documents,
    press_in_dialog,
    row_by_id,
    signed_in,
    value_of,
    wait,
)
from edits import (
    change,
    create,
    default_set,
    edit,
    make,
    option_trade,
    remove,
    save_settings,
    saved,
    terms,
)
from playwright.sync_api import expect
from test_budgets import save_plan

from moolakata import words as msg
from moolakata.dev.waits import until

pytestmark = pytest.mark.browser
# Lists of the household's that its tests add to: a row is scrolled to before it is used.
DOCUMENTS = '[aria-label="Documents"]:is([role=grid], [role=list])'
TAX_DOCUMENTS = '[role=grid][aria-label="Documents received and expected"]'
DONATIONS = '[role=grid][aria-label="Donations"]'
# A row's last action opens it (S12.19.5), after any others it holds (S12.20.19).
OPENS = "button.row-tool:last-of-type"
OPEN_POSITIONS = '[role=grid][aria-label="Open positions"]'


def blue_bottle(page, h: Household):
    """The document the household was seeded with, its card scrolled to: the documents its tests
    upload since may come before it."""
    return row_by_id(page, DOCUMENTS, h.extra["document"]["id"]).get_by_role(
        "button", name="Document Blue Bottle"
    )


def plan_of(h: Household, b: dict) -> list[dict]:
    r = h.c.get(f"/ui/api/budgets/{b['id']}/plan", params={"month": months_back(0)})
    assert r.status_code == 200, r.text
    return sorted(r.json()["lines"], key=lambda x: x["id"])


@dataclass
class Form:
    """A form in the table: where it is, how it opens (a button's text), and what reads its
    records back. A screen's form (`opens` empty) is the one `ready` names, with its own Save."""

    name: str
    path: Callable[[Household], str]
    ready: str
    opens: str
    reads: Callable[[Household], object]
    # The words of the row (or card) of the list `ready` names whose `opens` opens it: a list
    # the household's tests add to, its row scrolled to first (`drawn_row`).
    row: str | re.Pattern | None = None


def row_form(
    name: str, path, grid: str, words: str | re.Pattern, reads, opens: str = OPENS
) -> Form:
    """A dialog opened from its row's tool in the household's list labeled `grid`."""
    return Form(name, path, f'[aria-label="{grid}"]:is([role=grid], [role=list])', opens, reads,
                row=words)  # fmt: skip


def txn_of(h: Household, name: str) -> dict:
    return h.c.get(f"/ui/api/transactions/{h.extra[name]['id']}").json()


def paid_back(h: Household) -> tuple:
    """The bill as read, and what is still awaited of it: nothing, its part paid back."""
    paid = h.c.get(f"/ui/api/budgets/{h.budget['id']}/reimbursements").json()["items"]
    return txn_of(h, "bill"), paid


def holding(h: Household) -> tuple:
    """The shares moved in as read, and the holding they make, basis and all."""
    t = txn_of(h, "moved")
    return t, h.c.get(f"/ui/api/accounts/{t['accountId']}/holdings").json()


def gift_plan(h: Household) -> tuple:
    """Lisa's graduation plan as read, and the gifts with their plans and occasions."""
    plan = h.c.get(f"/ui/api/gift-plans/{h.extra['grad']['id']}").json()
    gifts = h.c.get("/ui/api/gifts").json()["items"]
    return plan, [(g["description"], g["planId"], g["occasionLabel"]) for g in gifts]


def filings(h: Household) -> list:
    """The book's filings as read, payments and carried figures with them."""
    return h.c.get(f"/ui/api/tax-books/{h.extra['book']['id']}").json()["filings"]


def giving_of(h: Household) -> tuple:
    """The year's giving as read: the plan, the organizations, the donations."""
    c = h.c
    return (c.get("/ui/api/giving").json()["plan"],
            c.get("/ui/api/giving/organizations").json()["items"],
            c.get("/ui/api/giving/donations").json()["items"],
            c.get("/ui/api/gifts").json()["items"])  # fmt: skip


def users_of(h: Household) -> tuple:
    """The users and groups as an admin reads them; the admin's own row moves with each
    sign-in, so it is left out."""
    users = [u for u in h.c.get("/ui/api/users").json()["items"] if u["username"] != "admin"]
    return users, h.c.get("/ui/api/groups").json()["items"]


def book_of(h: Household) -> dict:
    """The tax book as read: its dependents and documents with it."""
    return h.c.get(f"/ui/api/tax-books/{h.extra['book']['id']}").json()


def account(h: Household, name: str) -> tuple:
    """An account as read, and a loan's terms with it."""
    a = h.c.get(f"/ui/api/accounts/{h.extra[name]['id']}").json()
    loan = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json() if a["type"] == "mortgage" else None
    return a, loan and loan["terms"]


def home(h: Household) -> dict:
    """The home as read, with its valuation, improvement, sale and documents."""
    return h.c.get(f"/ui/api/items/{h.extra['home']['id']}").json()


def budget_of(h: Household) -> dict:
    """The budget as read: its accounts, options and roles."""
    return h.c.get(f"/ui/api/budgets/{h.budget['id']}").json()


def document_of(h: Household) -> dict:
    """The document's fields as read; what reading it adds is the server's, not the form's."""
    r = h.c.get(f"/ui/api/documents/{h.extra['document']['id']}").json()
    return {k: r[k] for k in ("date", "amount", "payee", "notes", "tags", "keep", "links")}


def profile_of(h: Household) -> dict:
    """The profile as read, but its version, which each sign-in moves."""
    return {k: v for k, v in h.c.get("/ui/api/profile").json().items() if k != "version"}


def settings_of(h: Household) -> dict:
    """The settings as read: every key, at the version they share."""
    return h.c.get("/ui/api/settings").json()


# What a section's background task records of its own runs (the mail queue, the wallets'
# sync): it moves whenever the task runs, as the server's first run can during a test, and a
# save neither reads nor writes it.
RUNS = ("waiting", "setAside", "lastRun", "lastError")


def settings_form(name: str, section: str, ready: str, also: str | None = None) -> Form:
    """A Settings section's form, saved untouched: its keys, and what its route reads but for
    its task's runs."""

    def reads(h):
        answer = also and h.c.get(f"/ui/api{also}").json()
        return settings_of(h), answer and {k: v for k, v in answer.items() if k not in RUNS}

    return Form(name, lambda h: f"/ui/settings/{section}", ready, "", reads)


FORMS = [
    Form(
        "the plan, tracking with reserves and moves",
        lambda h: f"/ui/budgets/{h.budget['id']}/month",
        'button:has-text("Edit Plan")',
        'button:has-text("Edit Plan")',
        lambda h: plan_of(h, h.budget),
    ),
    Form(
        "the plan, envelope with a yearly line",
        lambda h: f"/ui/budgets/{h.envelope['id']}/month",
        'button:has-text("Edit Plan")',
        'button:has-text("Edit Plan")',
        lambda h: plan_of(h, h.envelope),
    ),
    Form(
        "a budget's settings, with its accounts and their roles",
        lambda h: f"/ui/budgets/{h.budget['id']}/month",
        'button:has-text("Settings")',
        'button:has-text("Settings")',
        budget_of,
    ),
    row_form(
        "a transaction split, a part paid back",
        lambda h: f"/ui/accounts/{h.checking['id']}/transactions",
        "Transactions of Checking",
        "Grand Hotel",
        paid_back,
    ),
    row_form(
        "shares moved in, with their basis",
        lambda h: f"/ui/accounts/{h.extra['brokerage']['id']}/transactions",
        "Transactions of Brokerage",
        "transfer-in VTI",
        holding,
    ),
    Form(
        "a portfolio of a brokerage account on a 60/40 benchmark",
        lambda h: f"/ui/portfolios/{h.extra['portfolio']['id']}/holdings",
        'button:has-text("Edit")',
        'button:has-text("Edit")',
        lambda h: h.c.get(f"/ui/api/portfolios/{h.extra['portfolio']['id']}").json(),
    ),
    row_form(
        "a document kept for ever, with its notes and tags",
        lambda h: "/ui/documents",
        "Documents",
        "Blue Bottle",
        document_of,
        'button[aria-label="Document Blue Bottle"]',
    ),
    Form(
        "an active retirement projection's inputs, a fixed withdrawal among them",
        lambda h: f"/ui/projections/{h.extra['retire']['id']}",
        'form.card:has-text("Inputs")',
        "",
        lambda h: {
            k: v
            for k, v in h.c.get(f"/ui/api/projections/{h.extra['retire']['id']}").json().items()
            if k in ("name", "inputs", "builtOn", "baselineAt", "version")
        },
    ),
    Form(
        "a portfolio's shares, John at Read",
        lambda h: f"/ui/portfolios/{h.extra['portfolio']['id']}/holdings",
        'button:has-text("Share")',
        'button:has-text("Share")',
        lambda h: h.c.get(f"/ui/api/shares/portfolio/{h.extra['portfolio']['id']}").json(),
    ),
    row_form(
        "a gift plan for a graduation, with its budget and a gift in it",
        lambda h: "/ui/gifts/plans",
        "Plans",
        "Graduation: Lisa Doe",
        gift_plan,
    ),
    Form(
        "a filed return with a matched payment and carried figures",
        lambda h: "/ui/taxes/filings",
        'h3:has-text("Form 1040") .row-tool',
        'h3:has-text("Form 1040") .row-tool',
        filings,
    ),
    row_form("a user invited into a group", lambda h: "/ui/users", "Users", "John Doe", users_of),
    row_form("a group with a member", lambda h: "/ui/users", "Groups", "Household", users_of),
    row_form(
        "a gift planned for an occasion, with its cost",
        lambda h: "/ui/gifts/gifts",
        "Gifts",
        "Watch",
        giving_of,
    ),
    row_form(
        "an organization with causes and a monthly pledge",
        lambda h: "/ui/giving/organizations",
        "Organizations",
        "St. Mark",
        giving_of,
    ),
    row_form(
        "a donation recorded, with its notes",
        lambda h: "/ui/giving/donations",
        "Donations",
        # The seeded one, by its amount: the household's tests give St. Mark's more.
        re.compile(r"St\. Mark.*\$300\.00"),
        giving_of,
    ),
    Form(
        "the year's giving plan on gross income",
        lambda h: "/ui/giving",
        '.card button:has-text("Edit")',
        '.card button:has-text("Edit")',
        giving_of,
    ),
    Form(
        "a dependent with the months they lived with the filers",
        lambda h: "/ui/taxes/summary",
        '.list-item:has-text("Lisa Doe") .row-tool',
        '.list-item:has-text("Lisa Doe") .row-tool',
        book_of,
    ),
    row_form(
        "a W-2 kept with its file and notes",
        lambda h: "/ui/taxes/documents",
        "Documents received and expected",
        "Acme Corp",
        book_of,
    ),
    Form(
        "a savings account's settings, with a withdrawals limit",
        lambda h: f"/ui/accounts/{h.extra['savings']['id']}/settings",
        "form.draft-form",
        "",
        lambda h: account(h, "savings"),
    ),
    Form(
        "a mortgage's settings and terms, a reset among them",
        lambda h: f"/ui/accounts/{h.extra['mortgage']['id']}/settings",
        'form.draft-form:has-text("Loan Terms")',
        "",
        lambda h: account(h, "mortgage"),
    ),
    Form(
        "a wallet's settings, its key watched past a gap of 25",
        lambda h: f"/ui/accounts/{h.extra['cold']['id']}/settings",
        'form.draft-form:has-text("Keys and Addresses")',
        "",
        lambda h: (
            account(h, "cold"),
            h.c.get(f"/ui/api/accounts/{h.extra['cold']['id']}/wallet").json(),
        ),
    ),
    Form(
        "a home with its valuation and improvement",
        lambda h: f"/ui/accounts/{h.extra['homes']['id']}/items",
        ':is(tr, [role=row]):has-text("1428 Elm St") .row-tool',
        ':is(tr, [role=row]):has-text("1428 Elm St") .row-tool',
        home,
    ),
    Form(
        "the profile, a birth date and a time zone among it",
        lambda h: "/ui/profile",
        'form.card:has-text("Display name")',
        "",
        profile_of,
    ),
    Form(
        "the assumptions, the shipped figures still",
        lambda h: "/ui/profile",
        'form.card:has-text("Expected return")',
        "",
        lambda h: h.c.get("/ui/api/assumptions").json(),
    ),
    settings_form("Settings › General", "general", 'form.card:has-text("Household name")'),
    settings_form("Settings › Sign-Up", "signup", 'form.card:has-text("Allowed email domains")'),
    settings_form(
        "Settings › Email, its password kept",
        "email",
        'form.card:has-text("From address")',
        "/settings/email",
    ),
    # Settings › Bitcoin's untouched save writes its source the first time: its own
    # test below, on a server of its own, so no wallet of the household is ever read.
    settings_form("Settings › Prices' refresh time", "prices", 'form:has-text("Daily refresh")'),
    settings_form(
        "Settings › Tax Tables",
        "tax-tables",
        'form.card:has-text("Tax Tables")',
        "/settings/tax-tables",
    ),
    settings_form(
        "Settings › Bitcoin Models",
        "bitcoin-models",
        'form.card:has-text("Bitcoin Models")',
        "/settings/bitcoin-models",
    ),
    settings_form("Settings › Backups", "backups", 'form.card:has-text("Copies Kept")'),
    settings_form(
        "Settings › Key Storage's reminder", "keys", 'form.card:has-text("Remind admins")'
    ),
    settings_form("Settings › Storage", "storage", 'form.card:has-text("Keep statements for")'),
    settings_form("Settings › Linked Servers' address", "links", 'form:has-text("link address")'),
]


@pytest.mark.parametrize("form", FORMS, ids=[f.name for f in FORMS])
def test_saved_unchanged_a_form_changes_nothing(browser, household, form):
    """What a form shows (moves, carried remainders, a reserve's balance, a
    yearly line) never flows back into its records when it is saved untouched."""
    h = household
    before = form.reads(h)
    page, problems = signed_in(browser, h, form.path(h), form.ready)
    if form.opens:
        opener = drawn_row(page, form.ready, form.row) if form.row else page
        opener.locator(form.opens).click()
        wait(page, ".dialog footer button.primary:enabled", problems)
        page.click(".dialog footer button.primary")
        wait(page, ".dialog", problems, state="detached")
    else:
        page.click(f"{form.ready} button.primary:enabled")
        wait(page, SAVED_TOAST, problems)
    assert form.reads(h) == before
    assert problems == []
    page.close()


def test_a_plan_from_history_leaves_the_lines_it_doesnt_propose(browser, household):
    """An estimate from history keeps the reserve it doesn't propose, target and all."""
    h = household
    b = fresh_budget(h, "Estimated")
    before = {x["categoryId"]: x for x in plan_of(h, b)}
    page, problems = signed_in(browser, h, f"/ui/budgets/{b['id']}/month", EDIT)
    page.click('button:has-text("Estimate from history")')
    wait(page, f'.dialog [role=grid][aria-label="Lines from your spending"] {GRID_ROWS}', problems)
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    after = {x["categoryId"]: x for x in plan_of(h, b)}
    assert h.cats["Food › Groceries"] in set(after) - set(before), "groceries proposed, planned"
    for cat, line in before.items():
        assert after[cat] == line, "a line not proposed stays exactly as it was"
    assert problems == []
    page.close()


# ---------- what every draft form does, tested once on the shared pieces ----------

EDIT = 'button:has-text("Edit Plan")'


def fresh_budget(h: Household, name: str) -> dict:
    """A budget of the test's own, so what it saves touches no other test: a reserve planned
    from two months back (it holds money now), and a line for dining out."""
    b = made(make(h.c, "Bdgt", name=name, accountIds=[h.checking["id"]]))
    made(edit(h.c, "Bdgt", f"/ui/api/budgets/{b['id']}", reserves=True))
    b = h.c.get(f"/ui/api/budgets/{b['id']}").json()
    repair, dining = h.cats["Transportation › Car maintenance"], h.cats["Food › Dining out"]
    lines = [{"categoryId": repair, "amount": "100.00", "target": "1000.00"},
             {"categoryId": dining, "amount": "300.00"}]  # fmt: skip
    made(save_plan(h.c, b, f"{months_back(2)}-01", lines))
    return b


def opened(browser, h: Household, b: dict):
    page, problems = signed_in(browser, h, f"/ui/budgets/{b['id']}/month", EDIT)
    page.click(EDIT)
    wait(page, PLAN_ROWS, problems)
    return page, problems


def besides(problems: list, expected: str) -> list:
    """What the page reported, but for the answer the test brought about."""
    return [p for p in problems if not p.startswith(expected)]


# The plan's lines, on the dialog's grid (S12.20).
PLAN_ROWS = f'.dialog [role=grid][aria-label="The plan\'s lines"] {GRID_ROWS}'


PLAN = '.dialog [role=grid][aria-label="The plan\'s lines"]'


def plan_row(page, n: int = 0, has_text: str | None = None):
    """A plan line: the nth, or the one naming `has_text`."""
    rows = page.locator(PLAN_ROWS)
    return rows.filter(has_text=has_text) if has_text else rows.nth(n)


def plan_cell(page, header: str, n: int = 0, has_text: str | None = None):
    """A plan line's cell under `header`."""
    return grid_cell(plan_row(page, n, has_text), column_of(page.locator(PLAN), header))


def typed_in(page, header: str, text: str, n: int = 0, has_text: str | None = None) -> None:
    """A plan line's cell changed in place (S12.20.13)."""
    changed_cell(page.locator(PLAN), plan_row(page, n, has_text), header, text)


def amount_shown(page, n: int = 0) -> str:
    """A plan line's amount as its cell shows it at rest."""
    return plan_cell(page, "Amount", n).inner_text().strip()


def test_a_form_holding_changes_asks_before_discarding_them(browser, household):
    """S12.15.6: Escape asks; Keep editing keeps the dialog and what was typed; a click on the
    dimmed content does nothing; ✕ asks too, and Discard closes, saving nothing."""
    h = household
    b = fresh_budget(h, "Discarded")
    before = plan_of(h, b)
    page, problems = opened(browser, h, b)
    typed_in(page, "Amount", "12.")
    page.keyboard.press("Escape")
    wait(page, "text=Save your changes?", problems)
    # Keep editing, focused and what Escape answers; Discard, in red; and Save.
    buttons = page.locator(".dialog-ask-buttons button")
    assert buttons.all_inner_texts() == ["Keep Editing", "Discard", "Save"]
    assert "danger" in (buttons.nth(1).get_attribute("class") or "")
    expect(buttons.nth(0)).to_be_focused()
    page.keyboard.press("Escape")
    assert page.locator(".dialog-ask").count() == 0
    assert amount_shown(page) == "$12.00", "what was typed stays, at its places"
    page.mouse.click(5, 5)
    assert page.locator(".dialog").count() == 1, "a click outside does not close it"
    page.click(".dialog-x")
    asked_discard(page).click()
    wait(page, ".dialog", problems, state="detached")
    assert plan_of(h, b) == before
    assert problems == []
    page.close()


def test_save_in_the_question_saves_and_closes(browser, household):
    """S12.15.6: Save in the question saves the draft, and the dialog goes as its own Save
    would take it; one refused stays, showing why."""
    h = household
    b = fresh_budget(h, "Saved from the question")
    page, problems = opened(browser, h, b)
    typed_in(page, "Amount", "1.2.3")
    page.keyboard.press("Escape")
    wait(page, "text=Save your changes?", problems)
    page.click('.dialog-ask-buttons button:has-text("Save")')
    wait(page, ".dialog .info-bar", problems)
    assert page.locator(".dialog-ask").count() == 0, "a refusal shows in the dialog"
    assert msg.text("draft-fields-invalid") in page.inner_text(".dialog")
    typed_in(page, "Amount", "12.00")
    page.keyboard.press("Escape")
    wait(page, "text=Save your changes?", problems)
    page.click('.dialog-ask-buttons button:has-text("Save")')
    wait(page, ".dialog", problems, state="detached")
    assert 12 in [float(x["amount"]) for x in plan_of(h, b)]
    assert problems == []
    page.close()


def test_a_form_set_back_closes_without_asking(browser, household):
    """S12.15.1: a field set back to the value it had is unchanged, so Escape just closes."""
    h = household
    b = fresh_budget(h, "Set back")
    page, problems = opened(browser, h, b)
    was = amount_shown(page)
    typed_in(page, "Amount", "12.00")
    typed_in(page, "Amount", was.replace("$", "").replace(",", ""))
    page.keyboard.press("Escape")
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_back_asks_and_text_that_doesnt_read_counts_as_a_change(browser, household):
    """S12.15.6, S12.15.2: text typed that doesn't read yet is a change; Back asks before it
    goes, Discard lets it go; and Save sends nothing while it is there."""
    h = household
    b = fresh_budget(h, "Unread")
    before = plan_of(h, b)
    page, problems = opened(browser, h, b)
    typed_in(page, "Amount", "1.2.3")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog .info-bar", problems)
    assert msg.text("draft-fields-invalid") in page.inner_text(".dialog")
    page.go_back()
    wait(page, "text=Save your changes?", problems)
    asked_discard(page).click()
    wait(page, ".dialog", problems, state="detached")
    assert plan_of(h, b) == before
    assert problems == []
    page.close()


QUESTION = ".dialog-ask-box.question"


def test_a_question_is_asked_in_its_own_box_and_confirm_saves(browser, household):
    """S12.15.4: a reserve that stops being kept while it holds money asks first, in a box of
    its own over the dialog: Cancel keeps the dialog as it was, unsaved; Confirm saves."""
    h = household
    b = fresh_budget(h, "Asked")
    page, problems = opened(browser, h, b)
    typed_in(page, "Target", "", has_text="Car maintenance")
    page.click(".dialog footer button.primary")
    box = f'{QUESTION}[data-code="question.reserve-ended"]'
    wait(page, box, problems)
    assert page.inner_text(".dialog footer button.primary") == "Save"
    buttons = page.locator(f"{box} .dialog-ask-buttons button").all_inner_texts()
    assert buttons == ["Cancel", "Confirm"], "a single question"
    page.click(f'{box} button:has-text("Cancel")')
    wait(page, QUESTION, problems, state="detached")
    assert page.locator(".dialog").count() == 1, "the dialog stays, nothing saved"
    page.click(".dialog footer button.primary")
    page.click(f'{box} button:has-text("Confirm")')
    wait(page, ".dialog", problems, state="detached")
    repair = h.cats["Transportation › Car maintenance"]
    line = next(x for x in plan_of(h, b) if x["categoryId"] == repair)
    assert line["target"] is None
    assert besides(problems, "409 for") == []
    page.close()


def _asking(page, asks: list) -> list:
    """The save stood in for while it asks: a save with no answers refused with `asks`, the
    server's 409 as its save makes it; one with answers passed on. Each save's answers and its
    confirm header, in order."""
    import json

    from moolakata import errors

    asked = errors.problem_body(409, "confirmation-needed", {"of": "save"}, extra={"confirm": asks})
    sent = []

    def save(route):
        given = route.request.post_data_json.get("confirmation", [])
        sent.append((given, route.request.headers.get("x-moolakata-confirm")))
        if given:
            return route.fulfill(response=pass_on(route))
        body = json.dumps(asked, default=str)
        route.fulfill(status=409, content_type="application/problem+json", body=body)

    page.route("**/ui/api/save", save)
    return sent


# A filed year's gains, moved by a save, as its question names them (S2.8.2).
FILED = "question.filed-gains-changed"
MOVED = {"moves": [msg.entry("entry.year-move", year=2025, move="-5")], "n": 1, "deleted": "no"}


def _buttons(page, box: str):
    return page.locator(f"{box} .dialog-ask-buttons button")


def test_a_saves_filed_year_question_is_asked_once_and_answered_in_the_save(browser, household):
    """S2.8.2, S12.15.4, S13.8.11.5: a save that moves a filed year's gains asks it as the
    save's question, once: Cancel closes it, asks nothing again and sends nothing; answered,
    the save goes again with the answer in it, never a route's confirm header."""
    from moolakata import questions

    h = household
    b = fresh_budget(h, "Asked once")
    page, problems = opened(browser, h, b)
    sent = _asking(page, [questions.asked(b["id"], FILED, MOVED)])
    typed_in(page, "Amount", "150.00", has_text="Car maintenance")
    box = f'{QUESTION}[data-code="{FILED}"]'
    page.click(".dialog footer button.primary")
    wait(page, box, problems)
    _buttons(page, box).first.click()
    wait(page, QUESTION, problems, state="detached")
    expect(page.locator(".dialog")).to_have_count(1)
    assert sent == [([], None)], "asked once, nothing sent again"
    page.click(".dialog footer button.primary")
    wait(page, box, problems)
    page.locator(f'{box} input[data-code="answer.change-them"]').check()
    _buttons(page, box).last.click()
    wait(page, ".dialog", problems, state="detached")
    answer = {"recordId": b["id"], "code": FILED, "answer": "answer.change-them"}
    assert sent == [([], None), ([], None), ([answer], None)]
    assert besides(problems, "409 for") == []
    page.close()


def test_a_series_of_questions_goes_back_and_on_and_escape_cancels_the_series_alone(
    browser, household
):
    """S12.15.4: two questions, a box each. The first of two has Cancel and Next, Next off
    until one of its answers is chosen; the last has Back, which keeps the answer chosen, and
    Confirm. Escape cancels the series and leaves the dialog open and unsaved, asking nothing
    else, and a second one before the box is gone answers nothing again. Asked anew, nothing is
    chosen; confirmed, the save goes again with each question's answer. The server's questions
    are stood in for; the save they answer is its own."""
    from moolakata import questions

    h = household
    b = fresh_budget(h, "Asked twice")
    held = {"kept": "yes", "label": "Car maintenance", "held": "200.00"}
    page, problems = opened(browser, h, b)
    sent = _asking(page, [questions.asked(b["id"], FILED, MOVED),
                          questions.asked(b["id"], "question.reserve-ended", held)])  # fmt: skip
    repair = "Car maintenance"
    typed_in(page, "Amount", "150.00", has_text=repair)
    first = f'{QUESTION}[data-code="{FILED}"]'
    last = f'{QUESTION}[data-code="question.reserve-ended"]'
    page.click(".dialog footer button.primary")
    wait(page, first, problems)
    assert page.locator(first).inner_text().startswith("1 of 2")
    assert _buttons(page, first).all_inner_texts() == ["Cancel", "Next"]
    expect(_buttons(page, first).last).to_be_disabled()
    page.locator(f'{first} input[data-code="answer.change-them"]').check()
    _buttons(page, first).last.click()
    wait(page, last, problems)
    assert page.locator(last).inner_text().startswith("2 of 2")
    assert _buttons(page, last).all_inner_texts() == ["Back", "Cancel", "Confirm"]
    _buttons(page, last).first.click()
    expect(page.locator(f'{first} input[data-code="answer.change-them"]')).to_be_checked()
    _buttons(page, first).last.click()
    wait(page, last, problems)
    # A key other than Escape ends nothing.
    page.keyboard.press("Tab")
    expect(page.locator(last)).to_be_visible()
    # Escape twice in one go, the second before the box is drawn away: the series ends once.
    page.evaluate("""() => {
      for (const _ of [1, 2]) {
        document.activeElement.dispatchEvent(
          new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
      }
    }""")
    wait(page, QUESTION, problems, state="detached")
    expect(page.locator(".dialog")).to_have_count(1)
    expect(page.get_by_text("Save your changes?")).to_have_count(0)
    assert sent == [([], None)], "nothing sent again"
    expect(plan_cell(page, "Amount", has_text=repair)).to_have_text("$150.00")
    # Asked anew: nothing chosen; answered and confirmed, both answers go with the save.
    page.click(".dialog footer button.primary")
    wait(page, first, problems)
    expect(_buttons(page, first).last).to_be_disabled()
    page.locator(f'{first} input[data-code="answer.import-it"]').check()
    _buttons(page, first).last.click()
    wait(page, last, problems)
    _buttons(page, last).last.click()
    wait(page, ".dialog", problems, state="detached")
    assert sent[-1] == (
        [
            {"recordId": b["id"], "code": FILED, "answer": "answer.import-it"},
            {"recordId": b["id"], "code": "question.reserve-ended", "answer": "answer.change-it"},
        ],
        None,
    )
    kept = h.cats["Transportation › Car maintenance"]
    line = next(x for x in plan_of(h, b) if x["categoryId"] == kept)
    assert float(line["amount"]) == 150
    assert besides(problems, "409 for") == []
    page.close()


def test_turning_reserves_off_asks_about_their_balances_then_takes_the_targets_off(
    browser, household
):
    """S7.1.4, S7.10.3: Reserves turned off in the settings dialog while a reserve holds money
    asks first, naming its balance; Save anyway turns them off, every target off with them."""
    from playwright.sync_api import expect

    h = household
    b = fresh_budget(h, "Reserves off")
    settings = 'button:has-text("Settings")'
    page, problems = signed_in(browser, h, f"/ui/budgets/{b['id']}/month", settings)
    expect(page.locator(".pill", has_text="reserve")).to_have_count(1)
    page.click(settings)
    switch = '.dialog button[role="switch"][aria-label="Reserves"]'
    wait(page, switch, problems)
    page.click(switch)
    page.click(".dialog footer button.primary")
    box = f'{QUESTION}[data-code="question.reserves-ended"]'
    wait(page, box, problems)
    assert "Car maintenance holds" in page.inner_text(box)
    page.click(f'{box} button:has-text("Confirm")')
    wait(page, ".dialog", problems, state="detached")
    assert [x["target"] for x in plan_of(h, b)] == [None, None]
    assert h.c.get(f"/ui/api/budgets/{b['id']}").json()["reserves"] is False
    expect(page.locator(".pill", has_text="reserve")).to_have_count(0)
    assert besides(problems, "409 for") == []
    page.close()


def test_a_record_changed_meanwhile_saves_nothing_and_reloads(browser, household):
    """S12.15.5: a line changed elsewhere after the dialog read it: nothing saved, the dialog
    says so, and Reload opens it again from the records as they stand."""
    h = household
    b = fresh_budget(h, "Stale")
    page, problems = opened(browser, h, b)
    repair, dining = h.cats["Transportation › Car maintenance"], h.cats["Food › Dining out"]
    lines = [{"categoryId": repair, "amount": "100.00", "target": "1000.00"},
             {"categoryId": dining, "amount": "333.00"}]  # fmt: skip
    made(save_plan(h.c, b, f"{months_back(0)}-01", lines))
    typed_in(page, "Amount", "150.00", 0)
    page.click(".dialog footer button.primary")
    wait(page, "text=changed since you opened this", problems)
    after = {x["categoryId"]: x["amount"] for x in plan_of(h, b)}
    assert float(after[dining]) == 333, "nothing saved"
    page.click('.dialog footer button:has-text("Reload")')
    from playwright.sync_api import expect

    expect(plan_cell(page, "Amount", 0)).to_have_text("$333.00")
    assert besides(problems, "412 for") == []
    page.close()


# ---------- what the transaction dialog alone does ----------


def test_an_edited_split_transaction_keeps_its_parts_and_their_payback(browser, household):
    """A memo added in the dialog leaves the parts as they were, ids and all, so the
    part paid back stays paid back."""
    h = household
    before, _ = paid_back(h)
    path = f"/ui/accounts/{h.checking['id']}/transactions"
    page, problems = signed_in(browser, h, path, CHECKING_TXNS)
    row_by_id(page, CHECKING_TXNS, h.extra["bill"]["id"]).locator(".row-tool").click()
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill("#f-memo", "two nights")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    after, awaited = paid_back(h)
    assert after["memo"] == "two nights"
    assert [x["id"] for x in after["splits"]] == [x["id"] for x in before["splits"]]
    assert awaited == []
    assert problems == []
    page.close()


def test_an_ira_contribution_is_marked_deductible_or_not_whole_or_part_by_part(browser, household):
    """S8.6: a traditional IRA contribution is Not decided until marked; split, each part is
    marked instead (a contribution deducted in part)."""
    from test_accounts import add, new_account

    h = household
    ira = new_account(h.c, name="Drafts IRA", type="ira")["id"]
    t = add(h.c, ira, "7000.00", months_back(1) + "-10", kind="deposit", payee="Backdoor")
    path = f"/ui/accounts/{ira}/transactions"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Backdoor") .row-tool'
    )
    page.click(':is(tr, [role=row]):has-text("Backdoor") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)
    seg = '.dialog [role=radiogroup][aria-label="Deductible"]'
    assert page.get_attribute(f'{seg} button:has-text("Not decided")', "aria-checked") == "true"
    page.click(f'{seg} button:has-text("Not deductible")')
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    assert h.c.get(f"/ui/api/transactions/{t['id']}").json()["deductible"] is False
    page.click(':is(tr, [role=row]):has-text("Backdoor") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.click('.dialog button:has-text("Split…")')
    page.fill("#x-split-0-amount", "3000.00")
    page.click('.dialog button:has-text("Add Part")')
    page.fill("#x-split-1-amount", "4000.00")
    assert page.locator(seg).count() == 0
    page.click('.dialog [aria-label="Part 1 deductible"] button:has-text("Deductible")')
    page.click('.dialog [aria-label="Part 2 deductible"] button:has-text("Not deductible")')
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    got = h.c.get(f"/ui/api/transactions/{t['id']}").json()
    assert got["deductible"] is None
    assert sorted((Decimal(str(x["amount"])), x["deductible"]) for x in got["splits"]) == [
        (Decimal(3000), True), (Decimal(4000), False)]  # fmt: skip
    assert problems == []
    page.close()


def test_an_add_dialog_left_untouched_closes_without_asking(browser, household):
    """S12.15.6: a new transaction's starting values are no change of the person's."""
    h = household
    path = f"/ui/accounts/{h.checking['id']}/transactions"
    page, problems = signed_in(browser, h, path, 'button:has-text("Add")')
    page.click('main button:has-text("Add")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


# ---------- what the gift plan's dialog alone does ----------


def test_a_gift_plan_changed_keeps_its_gifts(browser, household):
    """Its notes and reminder changed: the watch in it stays, as it was."""
    h = household
    before, gifts = gift_plan(h)
    path = f"/ui/gifts/plans/{h.extra['grad']['id']}"
    page, problems = signed_in(browser, h, path, 'button:has-text("Edit Plan")')
    page.click('button:has-text("Edit Plan")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill("#f-notes", "likes paints and puzzles")
    page.fill("#f-remind-us", "30")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    after, gifts_after = gift_plan(h)
    assert (after["notes"], after["leadDays"]) == ("likes paints and puzzles", 30)
    assert after["budgets"] == before["budgets"]
    assert gifts_after == gifts
    assert problems == []
    page.close()


def test_a_new_gift_plan_for_a_new_person_added_over_it(browser, household):
    """S12.15.7: New Person… opens the person's dialog over the plan's; Done keeps them in the
    plan's draft, unsaved, one of its receivers, and the plan's one Save makes both."""
    from playwright.sync_api import expect

    h = household
    page, problems = signed_in(browser, h, "/ui/gifts/plans", 'button:has-text("New Gift Plan")')
    page.click('button:has-text("New Gift Plan")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.click('.dialog button:has-text("New Person")')
    wait(page, "#d1-f-name", problems)
    page.fill("#d1-f-name", "Leo Doe")
    choose(page, "#d1-f-sex", "male")
    page.fill("#d1-f-birth-date", "Mar 4, 2021")
    page.locator('.dialog footer button:text-is("Done")').click()
    wait(page, '.dialog .tag[aria-label="Leo Doe"]', problems)
    expect(page.locator(".dialog")).to_have_count(1)
    names = [p["name"] for p in h.c.get("/ui/api/persons").json()["items"]]
    assert "Leo Doe" not in names, "kept in the plan's draft, not saved"
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    leo = next(p for p in h.c.get("/ui/api/persons").json()["items"] if p["name"] == "Leo Doe")
    assert leo["birthDate"] == "2021-03-04"
    plans = h.c.get("/ui/api/gift-plans").json()["items"]
    plan = next(p for p in plans if p["receivers"] == [leo["id"]])
    assert (plan["occasion"], plan["title"]) == ("birthday", "Leo Doe's birthday")
    assert problems == []
    page.close()


def test_a_filing_changed_keeps_its_payments_match(browser, household):
    """A confirmation and a carried figure changed: the estimated payment keeps its id and the
    transaction it was matched to, which the dialog once dropped on every save."""
    h = household
    (before,) = filings(h)
    page, problems = signed_in(browser, h, "/ui/taxes/filings", 'h3:has-text("Form 1040")')
    page.click('h3:has-text("Form 1040") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill("#f-confirmation", "IRS-456")
    page.fill("#x-carried-agi", "98,100")
    # Form 8606 is the filer's own: their basis is typed in a field of theirs (S8.17).
    me = h.c.get("/ui/api/session").json()["user"]["id"]
    page.fill(f"#x-carried-basis8606-{me}", "6,500")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    (after,) = filings(h)
    assert after["confirmation"] == "IRS-456"
    assert float(after["carried"]["agi"]) == 98100
    assert {u: float(v) for u, v in after["carried"]["basis8606"].items()} == {me: 6500}
    assert after["payments"] == before["payments"]
    assert problems == []
    page.close()


def test_a_screens_form_holding_changes_asks_before_moving_elsewhere(browser, household):
    """S12.15.6: a link in the app, or Back, asks before a screen's form loses its changes;
    Keep editing stays, Discard goes."""
    h = household
    at = f"/ui/accounts/{h.extra['savings']['id']}"
    page, problems = signed_in(browser, h, at, 'a.tab:has-text("Settings")')
    page.click('a.tab:has-text("Settings")')
    path = at + "/settings"
    wait(page, "form.draft-form", problems)
    page.fill("#f-name", "Storm fund")
    page.click('a.nav-item:has-text("Budgets")')
    wait(page, "text=Save your changes?", problems)
    page.click('button:has-text("Keep Editing")')
    assert page.url.endswith(path) and page.input_value("#f-name") == "Storm fund"
    page.go_back()
    wait(page, "text=Save your changes?", problems)
    page.get_by_role("button", name="Discard", exact=True).click()
    page.wait_for_url(f"**{at}")
    assert account(h, "savings")[0]["name"] == "Savings"
    assert problems == []
    page.close()


def test_save_in_a_screens_question_saves_and_moves_on(browser, household):
    """S12.15.6: on a screen's form, Save in the question saves, then goes where the link
    led."""
    h = household
    at = f"/ui/accounts/{h.extra['savings']['id']}"
    page, problems = signed_in(browser, h, at + "/settings", "form.draft-form #f-name")
    page.fill("#f-name", "Rainy day fund")
    page.click('a.nav-item:has-text("Budgets")')
    wait(page, "text=Save your changes?", problems)
    page.click('.dialog footer button:has-text("Save")')
    page.wait_for_url("**/ui/budgets**")
    assert account(h, "savings")[0]["name"] == "Rainy day fund"
    assert problems == []
    page.close()


# ---------- what the accounts' forms alone do ----------


def test_a_new_mortgage_is_made_with_its_terms_in_one_save(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", 'button:has-text("New Account")')
    page.click('button:has-text("New Account")')
    page.click('button.type-card:has-text("Mortgage")')
    page.fill("#f-name", "Cabin mortgage")
    page.fill("#f-original-principal", "200000")
    page.fill("#f-start-date", "2024-06-01")
    page.fill("#f-interest-rate", "6.5")
    page.click(".dialog footer button.primary")
    page.wait_for_url("**/ui/accounts/Acct_*")
    a = next(
        x for x in h.c.get("/ui/api/accounts").json()["items"] if x["name"] == "Cabin mortgage"
    )
    t = h.c.get(f"/ui/api/accounts/{a['id']}/loan").json()["terms"]
    assert (t["principal"], t["termMonths"], t["rate"]) == (200000, 360, 6.5)
    assert problems == []
    page.close()


def test_a_new_wallet_is_made_with_its_keys_in_one_save(browser, household):
    from test_wallets import ZPUB

    h = household
    page, problems = signed_in(browser, h, "/ui/accounts", 'button:has-text("New Account")')
    page.click('button:has-text("New Account")')
    page.click('button.type-card:has-text("Self-custody")')
    page.fill("#f-name", "Hardware wallet")
    page.fill("#f-wallet-keys", ZPUB)
    page.click(".dialog footer button.primary")
    page.wait_for_url("**/ui/accounts/Acct_*")
    a = next(
        x for x in h.c.get("/ui/api/accounts").json()["items"] if x["name"] == "Hardware wallet"
    )
    assert h.c.get(f"/ui/api/accounts/{a['id']}/wallet").json()["watched"] == 40
    assert problems == []
    page.close()


def test_an_items_valuation_and_sale_are_saved_with_it(browser, household):
    h = household
    coll = make(h.c, "Acct", name="Watches", type="collectibles").json()
    watch = make(
        h.c,
        "Item",
        accountId=coll["id"],
        name="Speedmaster",
        acquiredOn="2020-01-10",
        costBasis="5000",
    ).json()
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Speedmaster") .row-tool'
    )
    page.click(':is(tr, [role=row]):has-text("Speedmaster") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)
    # The valuations, the chart and the sale are on the Valuation tab (S1.10.6).
    page.click('.dialog [role=tab]:has-text("Valuation")')
    wait(page, ".dialog .chart-box", problems)
    page.fill("#x-valuation-value", "6200")
    page.click('.dialog button:has-text("Add")')
    page.click('.dialog button:has-text("Record Sale…")')
    page.fill("#x-proceeds", "6100")
    page.fill("#x-sale-fees", "0")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    it = h.c.get(f"/ui/api/items/{watch['id']}").json()
    assert [float(v["value"]) for v in it["valuations"]] == [6200]
    assert float(it["sale"]["proceeds"]) == 6100
    assert problems == []
    page.close()


def test_a_new_items_refusal_brings_its_tab_forward(browser, household):
    """S1.10.6: a new item's Valuation tab is off until it is added; saved from Notes with no
    name, the refusal shows at the name, its General tab forward."""
    h = household
    coll = make(h.c, "Acct", name="Pens", type="collectibles").json()
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(browser, h, path, 'button:has-text("Add Item")')
    page.click('button:has-text("Add Item")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    tab = page.locator('.dialog [role=tab]:has-text("Valuation")')
    assert tab.get_attribute("aria-disabled") == "true" and tab.get_attribute("data-tip")
    page.click('.dialog [role=tab]:has-text("Notes")')
    page.fill("#f-notes", "From my grandfather.")
    page.click(".dialog footer button.primary")
    wait(page, '.dialog [role=tab][aria-selected=true]:has-text("General")', problems)
    assert page.locator(".dialog .err").first.inner_text()
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_an_items_history_that_fails_says_so_on_its_valuation_tab(browser, household):
    """S1.10.6: the month-end chart is read when the Valuation tab opens; a read that fails
    says so there, and the rest of the tab is as it was."""
    h = household
    coll = make(h.c, "Acct", name="Clocks", type="collectibles").json()
    make(h.c, "Item", accountId=coll["id"], name="Carriage clock", acquiredOn="2020-01-10",
         costBasis="800")  # fmt: skip
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Carriage clock") .row-tool'
    )
    page.route("**/history", lambda route: route.fulfill(status=500, body="{}"))
    page.click(':is(tr, [role=row]):has-text("Carriage clock") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.click('.dialog [role=tab]:has-text("Valuation")')
    wait(page, ".dialog .notice.bad", problems)
    assert page.locator(".dialog .chart-box").count() == 0
    assert page.locator('.dialog button:has-text("Record Sale…")').count() == 1
    assert [p for p in problems if "500" not in p] == []
    page.close()


def test_a_residence_periods_refusal_shows_on_its_line_on_the_general_tab(browser, household):
    """S1.10.4, S1.10.6: a residence period refused at Save shows why on its line, and the
    General tab, where it is, comes forward from whichever tab was open."""
    h = household
    homes = make(h.c, "Acct", name="Cabins", type="real-estate").json()
    make(h.c, "Item", accountId=homes["id"], name="Lake cottage", acquiredOn="2020-06-01",
         costBasis="90000")  # fmt: skip
    path = f"/ui/accounts/{homes['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Lake cottage") .row-tool'
    )
    page.click(':is(tr, [role=row]):has-text("Lake cottage") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill("#x-lived-from", "2019-01-01")
    page.click('.dialog button:has-text("Add Period")')
    page.click('.dialog [role=tab]:has-text("Notes")')
    page.click(".dialog footer button.primary")
    wait(page, '.dialog [role=tab][aria-selected=true]:has-text("General")', problems)
    line = page.locator('.dialog .list-item:has-text("You, Jan 1, 2019")')
    wait(page, '.dialog .list-item:has-text("You, Jan 1, 2019") .err', problems)
    assert line.locator(".err").inner_text() == msg.text("date-before-acquired")
    assert [p for p in problems if not p.startswith("422 for")] == []
    page.close()


def test_held_since_shows_for_a_gift_and_is_saved_with_it(browser, household):
    """S1.10.1: the giver's day is asked only for a gift; a gift's is saved with the item."""
    h = household
    coll = make(h.c, "Acct", name="Fountain pens", type="collectibles").json()
    pen = make(h.c, "Item", accountId=coll["id"], name="Waterman", acquiredOn="2024-01-10",
               costBasis="300").json()  # fmt: skip
    path = f"/ui/accounts/{coll['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("Waterman") .row-tool'
    )
    page.click(':is(tr, [role=row]):has-text("Waterman") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)
    assert page.locator("#f-held-from").count() == 0
    choose(page, "#f-acquired-how", "gift")
    wait(page, "#f-held-from", problems)
    page.fill("#f-held-from", "2001-05-01")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    got = h.c.get(f"/ui/api/items/{pen['id']}").json()
    assert (got["acquiredHow"], got["heldFrom"]) == ("gift", "2001-05-01")
    assert problems == []
    page.close()


def test_a_homes_residence_period_is_saved_with_it_for_each_person_chosen(browser, household):
    """S1.10.4: a home's residence periods are added in its General tab, one for each person
    chosen under Who (the one adding it, until others are), shown as one line and saved with
    it; no end is up to the sale."""
    h = household
    home = h.extra["home"]
    path = f"/ui/accounts/{h.extra['homes']['id']}/items"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("1428 Elm St") .row-tool'
    )
    page.click(':is(tr, [role=row]):has-text("1428 Elm St") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)
    before = h.c.get(f"/ui/api/items/{home['id']}").json()["residencePeriods"]
    assert before == []
    people = {p["name"]: p for p in h.c.get("/ui/api/persons").json()["items"]}
    other = next(p for p in people.values() if p["relation"] != "you")
    page.fill("#x-lived-from", home["acquiredOn"])
    page.click(f'.dialog .chips button:has-text("{other["name"]}")')
    page.click('.dialog button:has-text("Add Period")')
    line = f'.dialog .list-item:has-text("You and {other["name"]}, ")'
    wait(page, f'{line}:has-text("to the sale")', problems)
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    got = h.c.get(f"/ui/api/items/{home['id']}").json()["residencePeriods"]
    me = next(p["id"] for p in people.values() if p["relation"] == "you")
    assert sorted((p["personId"], p["fromDate"], p["toDate"]) for p in got) == sorted(
        [(me, home["acquiredOn"], None), (other["id"], home["acquiredOn"], None)]
    )
    # The other moves out: the line opened, only they left chosen, an end given, one edit; the
    # line splits in two, and mine is as it was.
    page.click(':is(tr, [role=row]):has-text("1428 Elm St") .row-tool')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.click(f'.dialog button[aria-label^="Change You and {other["name"]}, "]')
    page.click('.dialog .chips button:has-text("You")')
    page.fill("#x-lived-until", "2025-06-30")
    page.click('.dialog button:has-text("Change Period")')
    wait(
        page, f'.dialog .list-item:has-text("{other["name"]}, "):has-text("Jun 30, 2025")', problems
    )
    wait(page, '.dialog .list-item:has-text("You, "):has-text("to the sale")', problems)
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    got = h.c.get(f"/ui/api/items/{home['id']}").json()["residencePeriods"]
    assert sorted((p["personId"], p["toDate"]) for p in got) == sorted(
        [(me, None), (other["id"], "2025-06-30")]
    )
    assert problems == []
    page.close()


# ---------- what the documents' dialog alone does ----------


def test_a_document_is_attached_and_detached_with_save(browser, household):
    """Attach and Detach change its draft; the link is made, or taken away, on Save."""
    h = household
    r = h.extra["document"]
    t = made(make(h.c, "Txn", accountId=h.checking["id"], date=r["date"], amount="-6.40",
                  payee="Blue Bottle Coffee"))  # fmt: skip
    links = lambda: h.c.get(f"/ui/api/documents/{r['id']}").json()["links"]  # noqa: E731
    page, problems = signed_in(browser, h, "/ui/documents", DOCUMENTS)
    blue_bottle(page, h).click()
    wait(page, '.dialog button:has-text("Attach")', problems)
    page.click('.dialog button:has-text("Attach")')
    wait(page, "text=attached when you save", problems)
    assert links() == [], "nothing is sent before Save"
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    assert [x["itemId"] for x in links()] == [t["id"]]
    blue_bottle(page, h).click()
    wait(page, '.dialog button[aria-label="Detach"]', problems)
    page.click('.dialog button[aria-label="Detach"]')
    wait(page, ".dialog .empty:has-text('Nothing yet')", problems)
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    assert links() == []
    assert problems == []
    page.close()


def test_keep_says_how_long_the_file_is_kept_and_warns_only_while_it_expires(browser, household):
    """S14.10.3, R3.12: Keep's tooltip says how long the file is kept and why; a warning pill
    by it only while the file expires within 90 days, and Keep is off: on, it is kept for
    ever."""
    import json

    h = household
    r = h.extra["document"]
    why = "Kept until Dec 2026: Dining keeps documents 2 years"

    def soon(route):
        out = pass_on(route)
        body = {**out.json(), "keptWhy": why, "keptWarn": "Expires Dec 2026", "keep": False}
        route.fulfill(response=out, body=json.dumps(body))

    page, problems = signed_in(browser, h, "/ui/documents", DOCUMENTS)
    page.route(f"**/ui/api/documents/{r['id']}", soon)
    blue_bottle(page, h).click()
    keep = page.locator('.dialog span[tabindex="0"]:text-is("Keep")')
    wait(page, '.dialog .pill.warn:has-text("Expires Dec 2026")', problems)
    assert keep.get_attribute("data-tip") == why
    assert page.locator(".dialog .pill.warn").get_attribute("data-tip") == why
    assert page.locator(".dialog :text('keeps documents')").count() == 0, "no hint line"
    page.click("#f-keep")
    wait(page, ".dialog .pill.warn", problems, state="detached")
    assert keep.get_attribute("data-tip") == "Kept for ever"
    assert problems == []
    page.close()


def test_a_document_whose_file_was_pruned_has_no_read_again(browser, household):
    """S14.10.5, S9.8.6: a pruned file never comes back, so its document has nothing to read
    again; the button is left out, not shown off (the file's note says why)."""
    import json

    h = household
    r = h.extra["document"]
    again = '.dialog button:has-text("Read Again")'
    page, problems = signed_in(browser, h, "/ui/documents", DOCUMENTS)
    blue_bottle(page, h).click()
    wait(page, again, problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")

    def pruned(route):
        out = pass_on(route)
        body = {
            **out.json(),
            "filePrunedAt": "2026-10-01T12:00:00Z",
            "kept": "File pruned Oct 1, 2026",
        }
        route.fulfill(response=out, body=json.dumps(body))

    page.route(f"**/ui/api/documents/{r['id']}", pruned)
    blue_bottle(page, h).click()
    wait(page, ".dialog :text('File pruned Oct 1, 2026')", problems)
    assert page.locator(again).count() == 0
    assert problems == []
    page.close()


def test_a_total_the_text_and_the_scan_disagree_on_is_confirmed_by_picking_one(browser, household):
    """S9.8.2.1.1: both readings shown; picking one confirms the amount, sent with the save."""
    import json

    h = household
    r = h.extra["document"]
    flag = ".dialog .notice:has-text('The text and the scan disagree')"
    page, problems = signed_in(browser, h, "/ui/documents", DOCUMENTS)

    def disagreeing(route):
        out = pass_on(route)
        got = out.json()
        total = {"value": r["amount"], "confidence": 100}
        body = {**got, "suggested": {**got["suggested"], "total": total}}
        body |= {"scanTotal": "6.90", "totalChecked": False}
        route.fulfill(response=out, body=json.dumps(body))

    sent = []

    def confirmed(route):
        # What the dialog sends is the test's; the server, whose document was never read so,
        # gets the save without it.
        body = json.loads(route.request.post_data)
        sent.append(body["ops"][0]["fields"])
        body["ops"][0]["fields"] = {}
        route.continue_(post_data=json.dumps(body))

    page.route(f"**/ui/api/documents/{r['id']}", disagreeing)
    page.route("**/ui/api/save", confirmed)
    blue_bottle(page, h).click()
    wait(page, flag, problems)
    assert "Text $6.40 · scan $6.90" in page.inner_text(flag)
    page.click(f"{flag} button:has-text('Use $6.40')")
    wait(page, flag, problems, state="detached")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    assert sent == [{"totalChecked": True}], "the amount it had, confirmed"
    assert problems == []
    page.close()


def test_a_document_added_to_a_transaction_is_attached_on_save(browser, household):
    """Picked from those uploaded (S12.2.3); attached by the transaction's draft on Save."""
    h = household
    t = made(make(h.c, "Txn", accountId=h.checking["id"], date=f"{months_back(1)}-03",
                  amount="-18.00", payee="Corner Bakery"))  # fmt: skip
    path = f"/ui/accounts/{h.checking['id']}/transactions"
    page, problems = signed_in(browser, h, path, CHECKING_TXNS)
    row_by_id(page, CHECKING_TXNS, t["id"]).locator(".row-tool").click()
    wait(page, ".dialog footer button.primary:enabled", problems)
    made(h.c.post("/ui/api/documents", files={
        "file": ("bakery.pdf", b"%PDF-1.4 bakery", "application/pdf")
    }))  # fmt: skip
    add = page.locator(".dialog #x-documents").get_by_role("button", name="Attach…", exact=True)
    # Closed without a choice: nothing added.
    add.click()
    picker = page.get_by_role("dialog", name="Attach Document", exact=True)
    picker.get_by_role("button", name="Cancel", exact=True).click()
    picker.wait_for(state="detached")
    assert page.locator(".dialog #x-documents .pill.info").count() == 0
    add.click()
    pick_documents(page, ["bakery.pdf"])
    wait(page, '.dialog .pill:has-text("bakery.pdf")', problems)
    # Picked again while in the draft: added once.
    add.click()
    pick_documents(page, ["bakery.pdf"])
    assert page.locator(".dialog #x-documents .pill.info").count() == 1
    documents = lambda: h.c.get(f"/ui/api/transactions/{t['id']}/documents").json()["items"]  # noqa: E731
    assert documents() == [], "uploaded, not yet attached"
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    assert [x["fileName"] for x in documents()] == ["bakery.pdf"]
    assert problems == []
    page.close()


# ---------- what is saved at once, a record's field changed ----------


def test_a_rule_moved_and_a_budget_made_active_are_saved_at_once(browser, household):
    """↑ moves a rule to its new position, and Make active sets the budget followed, each a
    change of a record through the save."""
    h = household
    first = made(make(h.c, "Rule", payeeMatch="bakery", categoryId=h.cats["Food › Groceries"]))
    second = made(make(h.c, "Rule", payeeMatch="bagel", categoryId=h.cats["Food › Groceries"]))
    order = lambda: [x["id"] for x in h.c.get("/ui/api/rules").json()["items"]]  # noqa: E731
    up = f'button[aria-label="Move rule {order().index(second["id"]) + 1} up"]'
    page, problems = signed_in(browser, h, "/ui/transactions/rules", up)
    page.click(up)
    wait(page, f"{up}:enabled", problems)
    assert order().index(second["id"]) < order().index(first["id"])
    for gone in (first["id"], second["id"]):  # each read anew: a delete renumbers the rest
        r = next(x for x in h.c.get("/ui/api/rules").json()["items"] if x["id"] == gone)
        saved(remove(h.c, "Rule", r))
    page.goto(f"{h.base}/ui/budgets/{h.budget['id']}/list")
    item = '.list-item:has-text("Envelopes")'
    wait(page, f'{item} button[aria-label="Make Active…"]', problems)
    page.click(f'{item} button[aria-label="Make Active…"]')
    page.click('.dialog footer button:has-text("Make Active")')
    wait(page, ".dialog", problems, state="detached")
    assert h.c.get("/ui/api/profile").json()["activeBudgetId"] == h.envelope["id"]
    saved(change(h.c, "User", h.c.get("/ui/api/profile").json(), activeBudgetId=h.budget["id"]))
    assert problems == []
    page.close()


def test_not_a_transfer_undoes_the_match_through_the_save(browser, household):
    """The match undone is a change of the transaction's draft: both halves let go."""
    h = household
    savings = made(make(h.c, "Acct", name="Rainy day", type="savings"))
    day = f"{months_back(1)}-20"
    out = made(make(h.c, "Txn", accountId=h.checking["id"], date=day, amount="-250.00",
                    payee="To Rainy day"))  # fmt: skip
    into = made(make(h.c, "Txn", accountId=savings["id"], date=day, amount="250.00",
                     payee="From checking", kind="deposit"))  # fmt: skip
    pair = lambda: h.c.get(f"/ui/api/transactions/{into['id']}").json()["transferId"]  # noqa: E731
    assert pair() == out["id"], "matched when it was added"
    path = f"/ui/accounts/{savings['id']}/transactions"
    page, problems = signed_in(
        browser, h, path, ':is(tr, [role=row]):has-text("From checking") .row-tool'
    )
    page.click(':is(tr, [role=row]):has-text("From checking") .row-tool')
    wait(page, '.dialog button:has-text("Unpair Transfer"):enabled', problems)
    page.click('.dialog button:has-text("Unpair Transfer")')
    wait(page, ".dialog", problems, state="detached")
    assert pair() is None
    assert h.c.get(f"/ui/api/transactions/{out['id']}").json()["transferId"] is None
    assert problems == []
    page.close()


def test_an_actions_leg_shows_not_a_transfer_off_saying_why(browser, household):
    """S2.4.7, S12.19.1: a corporate action's two transactions are never let go of each other,
    so Unpair Transfer is shown off on its leg, its tooltip why its figures are kept."""
    h = household
    acct = made(make(h.c, "Acct", name="Leg brokerage", type="brokerage"))
    buy = saved(create(h.c, "Txn", accountId=acct["id"], date=f"{months_back(2)}-03", kind="buy",
                       symbol="OLDCO", quantity="5", price="10", amount="-50.00"))  # fmt: skip
    saved(create(h.c, "CorpA", accountId=acct["id"], instrumentId=buy["instrumentId"],
                 kind="symbol-change", date=f"{months_back(1)}-05", newSymbol="NEWCO"))  # fmt: skip

    def paired() -> list:
        items = h.c.get("/ui/api/transactions", params={"account": acct["id"]}).json()["items"]
        return [x["transferId"] for x in items if x["symbol"] == "NEWCO"]

    before = paired()
    assert before != [None]
    path = f"/ui/accounts/{acct['id']}/transactions"
    row = ':is(tr, [role=row]):has-text("NEWCO") .row-tool'
    page, problems = signed_in(browser, h, path, row)
    page.click(row)
    off = page.locator('.dialog button:has-text("Unpair Transfer")')
    wait(page, '.dialog button:has-text("Unpair Transfer")[aria-disabled="true"]', problems)
    why = "A corporate action's transaction changes only its memo, category, tags and mark."
    assert off.get_attribute("data-tip") == why
    off.click(force=True)  # a click on a button shown off does nothing
    assert page.locator(".dialog").is_visible()
    assert paired() == before
    assert problems == []
    page.close()


def test_a_delete_asks_first_and_no_leaves_everything_as_it_was(browser, household):
    """S12.16: No is focused, so Enter and Escape answer it, and the dialog stays open; Yes
    deletes through the save."""
    h = household
    day = f"{months_back(1)}-21"
    t = made(make(h.c, "Txn", accountId=h.checking["id"], date=day, amount="-12.34",
                  payee="Drafts delete bakery"))  # fmt: skip
    path = f"/ui/accounts/{h.checking['id']}/transactions"
    page, problems = signed_in(browser, h, path, CHECKING_TXNS)
    row_by_id(page, CHECKING_TXNS, t["id"]).locator(".row-tool").click()
    wait(page, '.dialog button:has-text("Delete"):enabled', problems)
    for key in ("Enter", "Escape"):
        page.click('.dialog button:has-text("Delete")')
        wait(page, '[role=alertdialog]:has-text("Delete this transaction?")', problems)
        wait(page, '[role=alertdialog] button:focus:has-text("No")', problems)
        page.keyboard.press(key)
        wait(page, "[role=alertdialog]", problems, state="detached")
        assert page.is_visible(".dialog"), f"{key} answers No and leaves the dialog open"
    assert h.c.get(f"/ui/api/transactions/{t['id']}").status_code == 200
    page.click('.dialog button:has-text("Delete")')
    page.click('[role=alertdialog] button:text-is("Yes")')
    wait(page, ".dialog", problems, state="detached")
    assert h.c.get(f"/ui/api/transactions/{t['id']}").status_code == 404
    assert problems == []
    page.close()


def test_a_typed_reinvestments_delete_says_its_income_goes_with_it(browser, household):
    """S2.4.8, S2.5.1: the register marks the buy as its income reinvested, and its delete asks
    for both, which go together."""
    h = household
    acct = made(make(h.c, "Acct", name="Reinvesting", type="brokerage"))
    day = f"{months_back(1)}-22"
    buy = made(make(h.c, "Txn", accountId=acct["id"], date=day, amount="-62.40",
                    kind="reinvest", symbol="SCHD", quantity="2.3112", price="27",
                    fees="0"))  # fmt: skip
    rows = h.c.get(f"/ui/api/transactions?account={acct['id']}").json()["items"]
    income = next(x for x in rows if x["reinvestmentId"] == buy["id"])
    path = f"/ui/accounts/{acct['id']}/transactions"
    row = ':is(tr, [role=row]):has-text("income reinvested") .row-tool'
    page, problems = signed_in(browser, h, path, row)
    page.click(row)
    wait(page, '.dialog button:has-text("Delete"):enabled', problems)
    page.click('.dialog button:has-text("Delete")')
    wait(page, '[role=alertdialog]:has-text("Delete the reinvestment and its income?")', problems)
    page.click('[role=alertdialog] button:text-is("Yes")')
    wait(page, ".dialog", problems, state="detached")
    for t in (buy, income):
        assert h.c.get(f"/ui/api/transactions/{t['id']}").status_code == 404
    assert problems == []
    page.close()


# ---------- what the taxes' dialogs alone do ----------


def test_a_kept_document_opens_to_change_it_and_to_remove_it(browser, household):
    """A document kept is changed, then removed, from its row."""
    h = household
    b = h.extra["book"]["id"]
    rocket = made(make(h.c, "TxDoc", bookId=b, form="1098", issuer="Rocket"))
    page, problems = signed_in(browser, h, "/ui/taxes/documents", TAX_DOCUMENTS)
    row_by_id(page, TAX_DOCUMENTS, rocket["id"]).locator(OPENS).click()
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill("#f-notes", "for the home in Utah")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    got = next(x for x in book_of(h)["received"] if x["issuer"] == "Rocket")
    assert got["notes"] == "for the home in Utah"
    row_by_id(page, TAX_DOCUMENTS, rocket["id"]).locator(OPENS).click()
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.click('.dialog footer button:has-text("Remove")')
    page.click('[role=alertdialog] button:text-is("Yes")')
    wait(page, ".dialog", problems, state="detached")
    assert "Rocket" not in {x["issuer"] for x in book_of(h)["received"]}
    assert problems == []
    page.close()


# ---------- what the gifts' and giving's dialogs alone do ----------


def test_a_donations_acknowledgment_is_kept_with_save(browser, household):
    """Its file uploaded, the acknowledgment counts as received once the dialog saves."""
    h = household
    # The household is shared with other tests, which add and acknowledge donations of their
    # own: this one makes its own, by an amount no other has, and judges that one alone.
    church = next(o for o in giving_of(h)[1] if o["name"].startswith("St. Mark"))
    mine = made(make(h.c, "Dnatn", date=f"{months_back(0)}-01", kind="cash",
                     organizationId=church["id"], amount="417.23"))  # fmt: skip
    assert not mine["acknowledged"]
    page, problems = signed_in(browser, h, "/ui/giving/donations", DONATIONS)
    row_by_id(page, DONATIONS, mine["id"]).locator(".row-tool").click()
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.set_input_files("#f-ack-files", files=[
        {"name": "ack.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 thank you"}
    ])  # fmt: skip
    wait(page, "text=1 acknowledgment to keep on Save", problems)
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    (d,) = [d for d in giving_of(h)[2] if d["id"] == mine["id"]]
    assert d["acknowledged"]
    assert problems == []
    page.close()


def test_cancel_asks_before_discarding_too(browser, household):
    """S12.15.6: a dialog's Cancel asks as Escape does."""
    h = household
    path = f"/ui/accounts/{h.checking['id']}/transactions"
    page, problems = signed_in(browser, h, path, CHECKING_TXNS)
    row_by_id(page, CHECKING_TXNS, h.extra["bill"]["id"]).locator(".row-tool").click()
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill("#f-memo", "not kept")
    page.click('.dialog footer button:has-text("Discard")')
    wait(page, "text=Save your changes?", problems)
    asked_discard(page).click()
    wait(page, ".dialog", problems, state="detached")
    assert txn_of(h, "bill")["memo"] != "not kept"
    assert problems == []
    page.close()


def test_a_new_access_token_shows_its_secret_once(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/profile", 'button:has-text("New Token")')
    page.click('button:has-text("New Token")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    page.fill("#f-token-name", "Reports")
    page.click(".dialog footer button.primary")
    wait(page, "text=Your new access token", problems)
    assert page.locator(".dialog code.mono").inner_text().startswith("mkt_")
    names = [t["name"] for t in h.c.get("/ui/api/profile/tokens").json()["items"]]
    assert "Reports" in names
    assert problems == []
    page.close()


def test_a_529s_contribution_and_expense_recorded_and_tagged(browser, household):
    h = household
    a = made(make(h.c, "Acct", name="Lisa's 529", type="529"))
    path = f"/ui/accounts/{a['id']}/contributions"
    page, problems = signed_in(browser, h, path, 'form:has-text("Add Contribution")')
    page.fill("#f-amount", "2500")
    page.click('form:has-text("Add Contribution") button.primary')
    wait(page, '.toast:has-text("Contribution recorded")', problems)
    url = f"/ui/api/accounts/{a['id']}/contributions"
    (row,) = h.c.get(url).json()["rows"]
    assert (row["amount"], row["contributor"]) == (2500, "owner")
    row = grid_rows(grid_named(page, "Contributions")).first
    expect(row).to_be_visible()
    grid_cell(row, 1).dblclick()
    choose(page, '.picker[aria-label^="Who the"]', label="Lisa Doe")
    page.keyboard.press("Enter")
    wait(page, '.toast:has-text("Saved")', problems)
    assert h.c.get(url).json()["rows"][0]["name"] == "Lisa Doe"
    page.goto(page.url.replace("/contributions", "/withdrawals"))
    wait(page, 'form:has-text("Add Qualified Expense")', problems)
    page.fill("#f-amount", "800")
    page.fill("#f-description", "Books")
    page.click('form:has-text("Add Qualified Expense") button.primary')
    wait(page, '.toast:has-text("Expense added")', problems)
    (e,) = h.c.get(f"/ui/api/accounts/{a['id']}/withdrawals").json()["expenses"]
    assert (e["amount"], e["description"], e["kind"]) == (800, "Books", "tuition")
    assert problems == []
    page.close()


def test_an_active_projections_new_inputs_ask_about_its_baseline(browser, household):
    h = household
    p = h.extra["retire"]
    was = h.c.get(f"/ui/api/projections/{p['id']}").json()
    page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-fees")
    page.fill("#f-fees", "0.3")
    page.click('form.card:has-text("Inputs") button.primary')
    wait(page, '.dialog:has-text("Re-baseline?")', problems)
    page.click('.dialog button:has-text("Keep Baseline")')
    wait(page, '.toast:has-text("Recomputed")', problems)
    now = h.c.get(f"/ui/api/projections/{p['id']}").json()
    assert now["inputs"]["fees"] == 0.3 and now["baselineAt"] == was["baselineAt"]
    assert problems == []
    page.close()


def test_a_projections_blank_figures_are_refused_and_their_words_fill_them_in(browser, household):
    """R3.11: fees left blank are refused at their field, never read as the default, which
    **default** under the field fills in; the age it runs to has its own, and a contribution's
    three amounts, a blank none (S6.1.2), say so in place of one."""
    h = household
    p = h.extra["retire"]
    page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-fees")
    form = 'form.card:has-text("Inputs")'
    assert page.get_by_role("button", name="Use the default: 95").is_disabled()
    for k in ("taxable", "deferred", "free"):
        assert page.get_attribute(f"#x-contribution-{k}", "placeholder") == "None"
    fees = page.get_by_role("button", name="Use the default: 0.1%")
    page.fill("#f-fees", "")
    page.click(f"{form} button.primary")
    wait(page, '.dialog:has-text("Re-baseline?")', problems)
    page.click('.dialog button:has-text("Keep Baseline")')
    wait(page, f'{form} .field:has(#f-fees) .err[data-code="input-required"]', problems)
    fees.click()
    assert page.input_value("#f-fees") == "0.1" and fees.is_disabled()
    page.click(f"{form} button.primary")
    wait(page, '.dialog:has-text("Re-baseline?")', problems)
    page.click('.dialog button:has-text("Keep Baseline")')
    wait(page, '.toast:has-text("Recomputed")', problems)
    assert h.c.get(f"/ui/api/projections/{p['id']}").json()["inputs"]["fees"] == 0.1
    assert [x for x in problems if not x.startswith("422 for")] == [], "the blank, refused"
    page.close()


def test_a_blank_contribution_growth_is_refused_and_min_or_default_fills_it_in(browser, household):
    """R3.11: the contribution's growth left blank is refused at its field, never read as no
    growth; **min** under it fills in its least, −20%, and **default** its default, 0%."""
    h = household
    inputs = {**h.extra["retire"]["inputs"], "fees": 0.1}
    typed = {"kind": "typed", "taxable": 100000, "allocation": {"usStocks": 100}}
    p = made(make(h.c, "Prjct", name="Drafts growth", goal="retirement", builtOn=typed,
                  inputs=inputs))  # fmt: skip
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-fees")
        form = 'form.card:has-text("Inputs")'
        words = page.locator(".field:has(#f-contribution-growth) .value-bar button")
        assert words.all_inner_texts() == ["min", "default"]
        least, usual = words.nth(0), page.get_by_role("button", name="Use the default: 0%")
        page.fill("#f-contribution-growth", "")
        page.click(f"{form} button.primary")
        growth = f"{form} .field:has(#f-contribution-growth) .err"
        wait(page, f'{growth}[data-code="input-required"]', problems)
        least.click()
        assert page.input_value("#f-contribution-growth") == "-20" and least.is_disabled()
        usual.click()
        assert page.input_value("#f-contribution-growth") == "0" and usual.is_disabled()
        page.click(f"{form} button.primary")
        wait(page, '.toast:has-text("Recomputed")', problems)
        got = h.c.get(f"/ui/api/projections/{p['id']}").json()["inputs"]["contribution"]
        assert got["growth"] == 0
        assert [x for x in problems if not x.startswith("422 for")] == [], "the blank, refused"
        page.close()
    finally:
        made(remove(h.c, "Prjct", h.c.get(f"/ui/api/projections/{p['id']}").json(), confirm=True))


def test_one_input_changed_keeps_the_others_figures_with_a_point(browser, household):
    """R1.9: a projection's input with a decimal point (its fees, 0.1) arrives exact; changing
    another keeps it as it was, never sent as nothing and refused."""
    h = household
    on = {"kind": "accounts", "ids": [h.extra["savings"]["id"]]}
    goal = {"target": 50000, "date": "2030-01-01", "monthly": 0, "fees": 0.1}
    p = made(make(h.c, "Prjct", name="Drafts kept", goal="savings", builtOn=on, inputs=goal))
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-monthly")
        page.fill("#f-monthly", "250")
        page.click('form.card:has-text("Inputs") button.primary')
        wait(page, '.toast:has-text("Recomputed")', problems)
        inputs = h.c.get(f"/ui/api/projections/{p['id']}").json()["inputs"]
        assert (inputs["monthly"], inputs["fees"]) == (250, 0.1)
        assert problems == []
        page.close()
    finally:
        made(remove(h.c, "Prjct", h.c.get(f"/ui/api/projections/{p['id']}").json(), confirm=True))


def test_one_assumption_changed_keeps_the_others(browser, household):
    """R1.9, S6.3: the assumptions arrive exact; changing one keeps every other as it was."""
    h = household
    shipped = default_set(h.c)["figures"]
    page, problems = signed_in(browser, h, "/ui/profile", 'form.card:has-text("Expected return")')
    try:
        page.fill('[aria-label="Bonds expected return"]', "4.5")
        page.click('form.card:has-text("Expected return") button.primary')
        wait(page, '.toast:has-text("Saved · projections recompute")', problems)
        got = default_set(h.c)
        assert got["figures"]["classes"]["bonds"]["return"] == 4.5
        got["figures"]["classes"]["bonds"]["return"] = shipped["classes"]["bonds"]["return"]
        assert got["figures"] == shipped
        assert problems == []
        page.close()
    finally:
        # The figures as they were: a default stays (S6.3.2.2).
        mine = default_set(h.c)
        if mine["id"]:
            saved(change(h.c, "Asmpt", mine, figures=shipped))


def test_making_a_savings_target_active_asks_about_one_on_the_same_account(browser, household):
    """S6.7.1: an account backs at most one active savings target; the dialog names the one
    it turns off and the account they share."""
    h = household
    on = {"kind": "accounts", "ids": [h.extra["savings"]["id"]]}
    goal = {"target": 50000, "date": "2030-01-01", "monthly": 0, "fees": 0.1}
    car = made(make(h.c, "Prjct", name="Drafts car", goal="savings", builtOn=on, inputs=goal))
    house = made(make(h.c, "Prjct", name="Drafts house", goal="savings", builtOn=on, inputs=goal))
    try:
        made(h.c.post(f"/ui/api/projections/{car['id']}/activate"))
        page, problems = signed_in(browser, h, f"/ui/projections/{house['id']}", "#f-fees")
        page.click('.toolbar button:has-text("Make Active")')
        name = account(h, "savings")[0]["name"]  # renamed by another test, maybe
        wait(page, f'.dialog:has-text("Drafts car is active on {name}.")', problems)
        assert "Make Drafts house active instead?" in page.locator(".dialog").inner_text()
        page.click('.dialog footer button:has-text("Make Active")')
        wait(page, '.toast:has-text("Drafts house is the active plan")', problems)
        assert not h.c.get(f"/ui/api/projections/{car['id']}").json()["active"]
        assert problems == []
        page.close()
    finally:
        for p in (car, house):
            made(remove(h.c, "Prjct", h.c.get(f"/ui/api/projections/{p['id']}").json(),
                        confirm=True))  # fmt: skip


def test_a_settings_section_saves_its_keys_and_a_password_sealed_for_courier(browser, household):
    """S16.2, S19.6.2: the password typed is sealed in the browser for Courier's sealing key,
    once its signature by the confirmed Courier key checks, for the host the save names: the
    save carries the box, which opens with Courier's key to the setting, the host, the value and
    when it was sealed, and never the password. The household has no Courier: Settings ›
    Courier is the test's own, and the save goes on without the box."""
    import json

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    from moolakata.links import keys

    h = household
    sealing, signer = X25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    public = sealing.public_key().public_bytes_raw()
    courier = {
        **h.c.get("/ui/api/settings/courier").json(),
        "courierKey": keys.b64(signer.public_key().public_bytes_raw()),
        "sealingKey": keys.b64(public),
        "sealingSignature": keys.b64(signer.sign(b"moolakata courier sealing key\x00" + public)),
    }
    email = {**h.c.get("/ui/api/settings/email").json(), "sealable": True}
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route("**/ui/api/settings/courier", lambda route: route.fulfill(json=courier))
    page.route("**/ui/api/settings/email", lambda route: route.fulfill(json=email))
    carried = []

    def save(route):
        body = json.loads(route.request.post_data)
        ops = []
        for op in body["ops"]:
            fields = op.get("fields", {})
            if fields.get("key") == "smtpPassword" or isinstance(fields.get("value"), dict):
                carried.append(fields["value"])
                continue
            ops.append(op)
        route.continue_(post_data=json.dumps({**body, "ops": ops}))

    page.route("**/ui/api/save", save)
    page.goto(h.base + "/ui/settings/email")
    wait(page, 'form.card:has-text("From address")', problems)
    page.fill("#f-smtp-host", "SMTP.Home.lan")
    page.fill("#f-smtp-password", "app password")
    page.click('form.card:has-text("From address") button.primary')
    wait(page, '.toast:has-text("Saved")', problems)
    [v] = carried
    assert v["host"] == "smtp.home.lan" and set(v) == {"box", "host", "sealedAt"}
    raw = keys.unb64(v["box"])
    shared = sealing.exchange(X25519PublicKey.from_public_bytes(raw[:32]))
    key = HKDF(hashes.SHA256(), 32, b"smtpPassword", b"moolakata courier credential").derive(shared)
    plain = json.loads(AESGCM(key).decrypt(raw[32:44], raw[44:], None))
    assert plain == {
        "setting": "smtpPassword",
        "host": "smtp.home.lan",
        "value": "app password",
        "sealedAt": v["sealedAt"],
    }
    values = h.c.get("/ui/api/settings").json()["values"]
    assert values["smtpHost"] == "smtp.home.lan" and "smtpPassword" not in values
    # Put back as it was, so other tests' emails are written to the folder.
    r = save_settings(h.c, {"smtpHost": None})
    assert r.status_code == 200, r.text
    assert problems == []
    page.close()


def test_a_statement_ticked_off_and_reconciled_through_the_save(browser, household):
    h = household
    a = made(
        make(
            h.c,
            "Acct",
            name="Ticked",
            type="checking",
            openingBalance="0.00",
            openingDate=f"{months_back(2)}-28",
        )
    )
    made(
        make(
            h.c,
            "Txn",
            accountId=a["id"],
            date=f"{months_back(1)}-03",
            amount="100.00",
            kind="deposit",
            payee="Paycheck",
        )
    )
    path = f"/ui/accounts/{a['id']}/reconcile"
    page, problems = signed_in(browser, h, path, 'button:has-text("Tick off against")')
    page.click('button:has-text("Tick off against")')
    page.fill("#f-statement-date", f"{months_back(1)}-28")
    page.fill("#f-statement-balance", "100")
    page.click(".dialog footer button.primary")
    # Cleared is the row's switch on the grid (S12.20.13): ← from its Date, Space turns it.
    cleared = page.locator('[role=switch][aria-label="Cleared: Paycheck"]')
    expect(cleared).to_have_attribute("aria-checked", "false")
    row = page.locator('[role=grid][aria-label="Transactions to tick"] [role=row]', has=cleared)
    row.get_by_role("gridcell").nth(1).click()
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("Space")
    expect(cleared).to_have_attribute("aria-checked", "true")
    wait(page, '.dialog footer button.primary:has-text("Mark Reconciled"):enabled', problems)
    page.click(".dialog footer button.primary")
    wait(page, '.toast:has-text("reconciled")', problems)
    (rec,) = h.c.get(f"/ui/api/accounts/{a['id']}/reconcile").json()["reconciliations"]
    assert rec["finishedAt"] and rec["difference"] == 0
    assert problems == []
    page.close()


def test_a_share_given_and_taken_away_saves_its_grants(browser, household):
    h = household
    b = made(make(h.c, "Bdgt", name="Joint budget", accountIds=[]))
    page, problems = signed_in(
        browser, h, f"/ui/budgets/{b['id']}/month", 'button:has-text("Share")'
    )
    page.click('button:has-text("Share")')
    wait(page, '[aria-label="Access for Household"]', problems)
    page.click('[aria-label="Access for Household"] button:has-text("Write")')
    page.click('[aria-label="Access for John Doe"] button:has-text("Read")')
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    v = h.c.get(f"/ui/api/shares/budget/{b['id']}").json()
    assert {g["name"]: g["allow"] for g in v["groups"]}["Household"] == "write"
    assert {u["displayName"]: u["allow"] for u in v["users"]}["John Doe"] == "read"
    page.click('button:has-text("Share")')
    wait(page, '[aria-label="Access for John Doe"]', problems)
    page.click('[aria-label="Access for John Doe"] button:has-text("None")')
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    v = h.c.get(f"/ui/api/shares/budget/{b['id']}").json()
    assert {u["displayName"]: u["allow"] for u in v["users"]}["John Doe"] == "none"
    assert problems == []
    page.close()


def test_share_these_accounts_too_shares_with_the_group_the_portfolio_is_shared_with(
    browser, household
):
    # S5.1.2, S10.5: a portfolio shared with Household; the dialog names Household, and the
    # button shares its account with it, not with each of its members.
    h = household
    acct = made(make(h.c, "Acct", name="Group Only", type="brokerage"))
    p = made(make(h.c, "Portf", name="For the Group", accountIds=[acct["id"]]))
    page, problems = signed_in(browser, h, f"/ui/portfolios/{p['id']}", 'button:has-text("Share")')
    page.click('button:has-text("Share")')
    wait(page, '[aria-label="Access for Household"]', problems)
    page.click('[aria-label="Access for Household"] button:has-text("Read")')
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    page.click('button:has-text("Share")')
    wait(page, 'button:has-text("Share These Accounts Too")', problems)
    # The notice names the group, as the button shares, not its members of the moment.
    notice = page.locator(".dialog .notice").inner_text()
    assert "Household sees Group Only by name alone" in notice and "John Doe" not in notice
    page.click('button:has-text("Share These Accounts Too")')
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    v = h.c.get(f"/ui/api/shares/account/{acct['id']}").json()
    assert [g["name"] for g in v["groups"] if g["allow"] == "read"] == ["Household"]
    assert [u["displayName"] for u in v["users"] if u["allow"] != "none"] == []
    assert problems == []
    page.close()


def test_tags_typed_are_made_with_the_save_and_a_rename_reaches_them(browser, household):
    h = household
    path = f"/ui/accounts/{h.checking['id']}/transactions"
    page, problems = signed_in(browser, h, path, CHECKING_TXNS)
    row_by_id(page, CHECKING_TXNS, h.extra["bill"]["id"]).locator(".row-tool").click()
    wait(page, "#f-tags", problems)
    # Names no tag has: each made by New Tag (S12.18.12.1), private as Private starts.
    new_tag = page.locator(".dialog .tag-slot").get_by_role("button", name="New Tag")
    page.click("#f-tags")
    page.keyboard.type("Travel")
    new_tag.click()
    page.keyboard.type("work trip")
    new_tag.click()
    expect(page.locator(".dialog .tag-box .tag")).to_have_count(2)
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    t = next(
        x
        for x in h.c.get("/ui/api/transactions", params={"account": h.checking["id"]}).json()[
            "items"
        ]
        if x["payee"] == "Grand Hotel"
    )
    assert t["tags"] == ["travel", "work trip"]
    mine = {x["name"]: x for x in h.c.get("/ui/api/tags").json()["items"]}
    saved(change(h.c, "Tag", mine["work trip"], name="conference"))
    t = h.c.get(f"/ui/api/transactions/{t['id']}").json()
    assert t["tags"] == ["conference", "travel"]
    assert problems == []
    page.close()


def test_a_tax_books_account_left_out_and_counted_again(browser, household):
    h = household
    name = h.checking["name"]
    row = f'.list-item:has-text("{name}") button'
    page, problems = signed_in(browser, h, "/ui/taxes/summary", f'{row}[aria-label="Leave Out"]')
    page.click(f'{row}[aria-label="Leave Out"]')
    wait(page, f'{row}[aria-label="Count It"]', problems)
    assert name in [a["name"] for a in book_of(h)["leftOut"]]
    page.click(f'{row}[aria-label="Count It"]')
    wait(page, f'{row}[aria-label="Leave Out"]', problems)
    b = book_of(h)
    assert name in [a["name"] for a in b["accounts"]]
    assert name not in [a["name"] for a in b["leftOut"]]
    assert problems == []
    page.close()


def test_a_choice_that_takes_effect_when_made_saves_its_record(browser, household):
    # A link setting typed (a setting's record), a draft saved at once: the release is a
    # duration in S16.9's range (S12.13), saved when Enter is pressed and shown back as one;
    # one out of it is marked, never saved.
    h = household
    page, problems = signed_in(browser, h, "/ui/settings/links", "#f-link-release")
    assert page.input_value("#f-link-release") == "1h"
    # Typed in words, the field takes it (S12.13), shown back in the short form.
    page.fill("#f-link-release", "1 hour and 30 minutes")
    page.press("#f-link-release", "Enter")
    wait(page, '.toast:has-text("Saved")', problems)
    assert h.c.get("/ui/api/settings").json()["values"]["linkReleaseMinutes"] == 90
    until(page, lambda: page.input_value("#f-link-release") == "1h 30m", what="shown back")
    page.fill("#f-link-release", "2m")
    page.press("#f-link-release", "Enter")
    tip = msg.text("setting-duration-too-small", {"least": 300})
    wait(page, f'#f-link-release[data-tip="{tip}"]', problems)
    assert h.c.get("/ui/api/settings").json()["values"]["linkReleaseMinutes"] == 90
    r = save_settings(h.c, {"linkReleaseMinutes": 60})
    assert r.status_code == 200, r.text
    assert problems == []
    page.close()


def test_the_timings_are_durations_in_their_ranges(browser, household):
    # S16.3, S16.16, S12.13: each timing is typed as a duration, kept in minutes and shown back
    # as a duration; one outside its range, or not a duration, is refused at its field.
    h = household
    form = 'form.card:has-text("Idle timeout")'
    page, problems = signed_in(browser, h, "/ui/settings/sessions", form)
    fields = ("#f-idle-timeout", "#f-longest-session", "#f-lockout")
    assert [page.input_value(f) for f in fields] == ["8h", "4w 2d", "15m"]
    page.fill("#f-idle-timeout", "12h")
    page.fill("#f-longest-session", "2w")
    page.fill("#f-lockout", "1h 30m")
    page.click(f"{form} button.primary")
    wait(page, '.toast:has-text("Saved")', problems)
    values = h.c.get("/ui/api/settings").json()["values"]
    kept = [values[k] for k in ("sessionIdleMinutes", "sessionAbsoluteMinutes", "lockoutMinutes")]
    assert kept == [720, 20160, 90]
    # Text that doesn't read as a duration never reaches the server.
    page.fill("#f-idle-timeout", "3d 2w")
    page.click(f"{form} button.primary")
    wait(
        page, f'#f-idle-timeout-err:has-text("{msg.text("duration-units-out-of-order")}")', problems
    )
    page.fill("#f-idle-timeout", "2w")
    page.click(f"{form} button.primary")
    too_long = msg.text("setting-duration-too-large", {"most": 604800})
    wait(
        page,
        f'#f-idle-timeout-err:has-text("{too_long}")',
        problems,
    )
    assert [p.split(" http")[0] for p in problems] == ["422 for"], "the server's refusal"
    problems.clear()
    # The server's refusal is the value's: a new value clears it, as at any other field.
    page.click('.field:has(#f-idle-timeout) button[aria-label="Use the default: 8h"]')
    until(page, lambda: page.locator("#f-idle-timeout-err").count() == 0, what="cleared")
    page.click(f"{form} button.primary")
    until(
        page,
        lambda: h.c.get("/ui/api/settings").json()["values"]["sessionIdleMinutes"] == 480,
        what="the default saved",
    )
    alerts = 'form.card:has-text("Daily summary at")'
    page.goto(page.url.replace("/ui/settings/sessions", "/ui/settings/alerts"))
    wait(page, alerts, problems)
    assert page.input_value("#f-alert-source") == "2d"
    page.fill("#f-alert-source", "36h")
    page.click(f"{alerts} button.primary")
    wait(page, '.toast:has-text("Saved")', problems)
    assert h.c.get("/ui/api/settings").json()["values"]["alertSourceMinutes"] == 36 * 60
    page.reload()
    wait(page, alerts, problems)
    assert page.input_value("#f-alert-source") == "1d 12h"
    defaults = {"sessionAbsoluteMinutes": 43200, "lockoutMinutes": 15, "alertSourceMinutes": 2880}
    r = save_settings(h.c, defaults)
    assert r.status_code == 200, r.text
    assert problems == []
    page.close()


def test_a_loan_payment_is_recorded_split_with_its_bank_half(browser, household):
    # S1.9.3: the loan's transaction, its parts and the bank's half, in one save; a bank
    # transaction that looks like a payment linked as the other half.
    h = household
    loan = made(make(h.c, "Acct", name="Boat loan", type="auto-loan"))
    saved(terms(h.c, loan["id"], principal="20000", startDate=f"{months_back(3)}-01",
                termMonths=60, rate="6"))  # fmt: skip
    due = h.c.get(f"/ui/api/accounts/{loan['id']}/loan").json()
    page, problems = signed_in(
        browser, h, f"/ui/accounts/{loan['id']}", 'button:has-text("Add Payment")'
    )
    page.click('button:has-text("Add Payment")')
    wait(page, "#f-from-account", problems)
    choose(page, "#f-from-account", label=h.checking["name"])
    page.click('button:has-text("Show Split")')
    wait(page, "#x-part-principal", problems)
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    (t,) = h.c.get("/ui/api/transactions", params={"account": loan["id"]}).json()["items"]
    assert t["transferAccountName"] == h.checking["name"]
    assert t["amount"] == due["total"] and len(t["splits"]) >= 2
    assert sum(Decimal(str(x["amount"])) for x in t["splits"]) == Decimal(str(due["total"]))
    day = f"{months_back(0)}-02"
    owed = f"-{due['total']}"
    bill = saved(create(h.c, "Txn", accountId=h.checking["id"], date=day, amount=owed,
                        kind="withdrawal", payee="BOAT LOAN"))  # fmt: skip
    page.reload()
    wait(page, 'button[aria-label="Link"]', problems)
    page.click('button[aria-label="Link"]')
    wait(page, '.toast:has-text("Linked")', problems)
    paid = h.c.get(f"/ui/api/transactions/{bill['id']}").json()
    assert paid["transferAccountName"] == "Boat loan"
    assert problems == []
    page.close()


def test_an_option_trade_is_saved_as_a_transaction_with_its_contract(browser, household):
    # S3.2: the trade's kind, the contract and the cash it comes to, one record of the save.
    h = household
    acct = h.extra["brokerage"]["id"]
    page, problems = signed_in(
        browser, h, f"/ui/accounts/{acct}/holdings", 'button:has-text("Add Trade")'
    )
    page.click('button:has-text("Add Trade")')
    # A brokerage's own Add Trade opens on the shares it holds (S12.2.5): Option is chosen.
    wait(page, "#f-symbol", problems)
    page.locator(".dialog").get_by_role("button", name="Option", exact=True).click()
    wait(page, "#f-underlying", problems)
    page.fill("#f-underlying", "MSFT")
    page.fill("#f-strike", "480")
    page.fill("#f-expiry", f"{int(months_back(0)[:4]) + 1}-01-15")
    page.fill("#f-premium", "6.40")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    items = h.c.get("/ui/api/transactions", params={"account": acct}).json()["items"]
    (t,) = [x for x in items if x["kind"] == "sell-to-open"]
    assert t["symbol"].startswith("MSFT ") and t["symbol"].endswith(" 480 P")
    assert t["amount"] == 639.35, "100 × 6.40 less 0.65"
    assert problems == []
    page.close()


def test_a_corporate_action_is_a_record_its_transactions_made_from(browser, household):
    # S2.4: a symbol change typed in its dialog, its pair of transactions made from it.
    h = household
    acct = made(make(h.c, "Acct", name="Renamed", type="brokerage"))
    saved(create(h.c, "Txn", accountId=acct["id"], date=f"{months_back(2)}-03", kind="buy",
                 symbol="OLDCO", quantity="5", price="10", amount="-50.00"))  # fmt: skip
    page, problems = signed_in(
        browser, h, "/ui/positions/open", 'button:has-text("Add Corporate Action")'
    )
    page.click('button:has-text("Add Corporate Action")')
    wait(page, "#f-holding", problems)
    choose(page, "#f-holding", label="OLDCO in Renamed")
    choose(page, "#f-action", "symbol-change")
    wait(page, "#f-new-symbol", problems)
    page.fill("#f-new-symbol", "NEWCO")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    items = h.c.get("/ui/api/transactions", params={"account": acct["id"]}).json()["items"]
    assert sorted(x["kind"] for x in items) == ["buy", "symbol-change", "symbol-change"]
    held = h.c.get(f"/ui/api/accounts/{acct['id']}/holdings").json()["holdings"]
    assert [x["symbol"] for x in held] == ["NEWCO"]
    assert problems == []
    page.close()


def test_a_corporate_action_offers_what_was_held_on_its_date(browser, household):
    # S2.4.1: shares sold since are offered once the date goes back to when they were held,
    # and the action recorded late reaches them.
    h = household
    acct = made(make(h.c, "Acct", name="Sold Since", type="brokerage"))
    for day, kind, amount in ((f"{months_back(2)}-03", "buy", "-50.00"),
                              (f"{months_back(1)}-03", "sell", "60.00")):  # fmt: skip
        saved(create(h.c, "Txn", accountId=acct["id"], date=day, kind=kind, symbol="GONECO",
                     quantity="5", price=str(-float(amount) / 5), amount=amount))  # fmt: skip
    page, problems = signed_in(
        browser, h, "/ui/positions/open", 'button:has-text("Add Corporate Action")'
    )
    page.click('button:has-text("Add Corporate Action")')
    wait(page, "#f-holding", problems)
    assert "GONECO in Sold Since" not in choices(page, "#f-holding"), "not held today"
    page.fill("#f-date", f"{months_back(2)}-10")
    expect_choice(page, "#f-holding", "GONECO in Sold Since")
    choose(page, "#f-holding", label="GONECO in Sold Since")
    choose(page, "#f-action", "symbol-change")
    wait(page, "#f-new-symbol", problems)
    page.fill("#f-new-symbol", "NEWGONE")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    items = h.c.get("/ui/api/transactions", params={"account": acct["id"]}).json()["items"]
    assert sorted(x["kind"] for x in items) == ["buy", "sell", "symbol-change", "symbol-change"]
    assert problems == []
    page.close()


def test_legs_proposed_together_are_grouped_or_turned_down_as_a_strategy(browser, household):
    # S3.5: Group them makes a strategy of the proposal's legs; Not a strategy keeps the
    # proposal turned down, so it isn't proposed again.
    h = household
    acct = made(make(h.c, "Acct", name="Spreads", type="brokerage"))
    expiry = f"{int(months_back(0)[:4]) + 1}-03-19"
    day = f"{months_back(0)}-01"
    for sym, action, strike, premium in (
        ("QQQ", "sell-to-open", "540", "2.00"), ("QQQ", "buy-to-open", "530", "1.20"),
        ("IWM", "sell-to-open", "240", "2.00"), ("IWM", "buy-to-open", "230", "1.20"),
    ):  # fmt: skip
        saved(option_trade(h.c, acct["id"], day, action, sym, "put", strike, expiry, "1",
                           premium))  # fmt: skip
    page, problems = signed_in(
        browser, h, "/ui/positions/strategies", 'button[aria-label="Yes, group them as a strategy"]'
    )
    yes = 'button[aria-label="Yes, group them as a strategy"]'
    page.locator('.notice:has-text("on QQQ")').locator(yes).click()
    wait(page, '.toast:has-text("Grouped")', problems)
    no = 'button[aria-label="No, they are not a strategy"]'
    page.locator('.notice:has-text("on IWM")').locator(no).click()
    wait(page, '.toast:has-text("Left as they are")', problems)
    v = h.c.get("/ui/api/positions/strategies").json()
    mine = [x for x in v["strategies"] if x["accountId"] == acct["id"]]
    assert [x["underlying"] for x in mine] == ["QQQ"]
    assert not [p for p in v["proposals"] if p["accountId"] == acct["id"]]
    assert problems == []
    page.close()


def lot_row(page, bought: str):
    """A sale's lot on the dialog's Lots grid, by the day it was bought."""
    return grid_rows(grid_named(page.locator(".dialog"), "Lots")).filter(has_text=bought)


def take_from(page, bought: str, quantity: str) -> None:
    """Take typed into a lot's cell, changed in place (S12.20.13)."""
    lots = grid_named(page.locator(".dialog"), "Lots")
    changed_cell(lots, lot_row(page, bought), "Take", quantity)


def test_a_sale_picks_its_lots_in_the_dialog(browser, household):
    # S2.3: a sale lists the lots held on its day; the quantity typed against one is
    # a pick, saved as a record of the sale, and the rest goes oldest first.
    h = household
    acct = made(make(h.c, "Acct", name="Picked", type="brokerage"))
    for day, price in ((f"{months_back(6)}-03", "100"), (f"{months_back(4)}-03", "300")):
        saved(create(h.c, "Txn", accountId=acct["id"], date=day, kind="buy", symbol="IBM",
                     quantity="10", price=price, amount=f"-{int(price) * 10}.00"))  # fmt: skip
    newer = f"{months_back(4)}-03"
    path = f"/ui/accounts/{acct['id']}/transactions"
    page, problems = signed_in(browser, h, path, 'main button:has-text("Add")')
    page.click('main button:has-text("Add")')
    wait(page, ".dialog footer button.primary:enabled", problems)
    choose(page, "#f-kind", "sell")
    page.fill("#f-date", f"{months_back(1)}-03")
    page.fill("#f-symbol", "IBM")
    page.fill("#f-quantity", "12")
    page.fill("#f-price", "250")
    page.fill("#f-amount", "3000.00")
    expect(lot_row(page, newer)).to_have_count(1)
    # Escape puts back what the cell held: nothing taken.
    grid_cell(lot_row(page, newer), 4).dblclick()
    take = msg.text("label.take-from-lot", {"on": newer})
    page.locator(f'[aria-label="{take}"]').fill("3")
    page.keyboard.press("Escape")
    expect(grid_cell(lot_row(page, newer), 4)).to_have_text("")
    take_from(page, newer, "8")
    expect(grid_cell(lot_row(page, newer), 4)).to_have_text("8")
    wait(page, '.dialog :text("8 of 12 picked")', problems)
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    items = h.c.get("/ui/api/transactions", params={"account": acct["id"]}).json()["items"]
    (sale,) = [x for x in items if x["kind"] == "sell"]
    lots = h.c.get(f"/ui/api/accounts/{acct['id']}/lots", params={"date": newer}).json()["items"]
    (lot,) = [x for x in lots if x["acquiredOn"] == newer]
    assert [(p["lotId"], p["quantity"]) for p in sale["picks"]] == [(lot["lotId"], 8)]
    assert problems == []
    page.close()


def test_bitcoin_is_typed_in_sats_when_the_person_counts_in_sats(browser, household):
    # S1.6.4, #58: chosen in Profile, sats are what a bitcoin trade's quantity, its lots and
    # its picks show and take, whole; the record holds BTC. The unit is put back after.
    h = household
    me = h.c.get("/ui/api/profile").json()
    saved(change(h.c, "User", me, bitcoinUnit="sats"))
    try:
        acct = made(make(h.c, "Acct", name="Sat desk", type="crypto-exchange"))
        for day in (f"{months_back(6)}-03", f"{months_back(4)}-03"):
            saved(create(h.c, "Txn", accountId=acct["id"], date=day, kind="buy", symbol="BTC",
                         quantity="0.5", price="60000", amount="-30000.00"))  # fmt: skip
        newer = f"{months_back(4)}-03"
        path = f"/ui/accounts/{acct['id']}/transactions"
        page, problems = signed_in(browser, h, path, 'main button:has-text("Add")')
        page.click('main button:has-text("Add")')
        wait(page, ".dialog footer button.primary:enabled", problems)
        choose(page, "#f-kind", "sell")
        page.fill("#f-date", f"{months_back(1)}-03")
        page.fill("#f-symbol", "BTC")
        quantity = page.locator("#f-quantity")
        wait(page, '.dialog .field:has(#f-quantity) :text-is("sats")', problems)
        quantity.fill("60000000")
        page.fill("#f-price", "70000")
        page.fill("#f-amount", "42000.00")
        expect(lot_row(page, newer)).to_have_count(1)
        held = grid_cell(lot_row(page, newer), 1).inner_text()
        assert held == "50,000,000 sats", held
        take_from(page, newer, "40000000")
        wait(page, '.dialog :text("40,000,000 sats of 60,000,000 sats picked")', problems)
        page.click(".dialog footer button.primary")
        wait(page, ".dialog", problems, state="detached")
        items = h.c.get("/ui/api/transactions", params={"account": acct["id"]}).json()["items"]
        (sale,) = [x for x in items if x["kind"] == "sell"]
        assert Decimal(str(sale["quantity"])) == Decimal("0.6")
        assert [Decimal(str(p["quantity"])) for p in sale["picks"]] == [Decimal("0.4")]
        # A transfer in: its quantity and its lot as bought, in sats too.
        bought = f"{months_back(9)}-15"
        page.click('main button:has-text("Add")')
        wait(page, ".dialog footer button.primary:enabled", problems)
        choose(page, "#f-kind", "transfer-in")
        page.fill("#f-symbol", "BTC")
        wait(page, '.dialog .field:has(#f-quantity) :text-is("sats")', problems)
        page.fill("#f-quantity", "25,000,000")
        page.fill("#f-amount", "0")
        page.get_by_role("button", name="Add Lot").click()
        page.get_by_label("Lot 1: bought on").fill(bought)
        lot = page.get_by_label("Lot 1: quantity")
        wait(page, '.dialog #f-transfer-lots :text-is("sats")', problems)
        lot.fill("25000000")
        page.get_by_label("Lot 1: cost basis").fill("15000")
        page.click(".dialog footer button.primary")
        wait(page, ".dialog", problems, state="detached")
        [btc] = h.c.get(f"/ui/api/accounts/{acct['id']}/holdings").json()["holdings"]
        lots = {x["acquiredOn"]: Decimal(str(x["quantity"])) for x in btc["lots"]}
        assert lots[bought] == Decimal("0.25"), lots
        # Counted in BTC, the same field takes BTC, to the satoshi.
        saved(change(h.c, "User", h.c.get("/ui/api/profile").json(), bitcoinUnit="btc"))
        page.reload()
        wait(page, 'main button:has-text("Add")', problems)
        page.click('main button:has-text("Add")')
        wait(page, ".dialog footer button.primary:enabled", problems)
        choose(page, "#f-kind", "buy")
        page.fill("#f-symbol", "BTC")
        wait(page, '.dialog .field:has(#f-quantity) :text-is("BTC")', problems)
        assert problems == []
        page.close()
    finally:
        saved(change(h.c, "User", h.c.get("/ui/api/profile").json(), bitcoinUnit="btc"))


def test_an_options_end_takes_a_count_from_1_to_those_held(browser, household):
    # R3.11: the settle dialog's Contracts starts empty; 0 is marked when the field is
    # left (and refused if saved); All fills in the contracts held and grays out; Record settles
    # them.
    h = household
    acct = made(make(h.c, "Acct", name="Settled", type="brokerage"))
    expiry = f"{months_back(1)}-15"
    saved(option_trade(h.c, acct["id"], f"{months_back(2)}-01", "sell-to-open", "KO", "put",
                       "60", expiry, "2", "1.10"))  # fmt: skip
    page, problems = signed_in(browser, h, "/ui/positions/open", OPEN_POSITIONS)
    drawn_row(page, OPEN_POSITIONS, re.compile(r"KO .* 60 P")).locator(".grid-toggle").click()
    page.get_by_role("button", name="Expired, Assigned or Exercised…").click()
    wait(page, ".dialog .value-input input", problems)
    # The dialog puts the focus in its first field once drawn; typed before that, the field
    # would be left, and checked, when it does.
    wait(page, ".dialog .body :focus", problems)
    field = page.locator(".dialog .value-input input")
    assert field.input_value() == ""
    field.fill("0")
    assert page.locator(".dialog .value-input input.bad").count() == 0, "not while typed"
    page.keyboard.press("Tab")
    wait(page, ".dialog .value-input input.bad", problems)
    page.get_by_role("button", name="All: 2 contracts").click()
    assert field.input_value() == "2"
    assert page.get_by_role("button", name="All: 2 contracts").is_disabled()
    assert page.locator(".dialog .value-input input.bad").count() == 0
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    held = h.c.get(f"/ui/api/accounts/{acct['id']}/holdings").json()["holdings"]
    assert [x["symbol"] for x in held if x["symbol"].startswith("KO ")] == []
    assert problems == []
    page.close()


def test_a_529s_beneficiary_added_in_a_dialog_over_its_settings(browser, household):
    """S12.15.7: Add a person… opens Add Person over the 529's Settings; cancelled, the
    choice is as it was; saved, the person is made and chosen, and the plan saves with them."""
    h = household
    a = made(make(h.c, "Acct", name="Browser 529", type="529"))
    path = f"/ui/accounts/{a['id']}/settings"
    page, problems = signed_in(browser, h, path, "#f-beneficiary")
    choose(page, "#f-beneficiary", "new")
    wait(page, ".dialog #f-their-name", problems)
    press_in_dialog(page, "Escape")
    wait(page, ".dialog", problems, state="detached")
    # The choice goes back once the dialog has gone.
    until(page, lambda: value_of(page, "#f-beneficiary") == "", what="the choice back")
    choose(page, "#f-beneficiary", "new")
    wait(page, ".dialog #f-their-name", problems)
    page.fill(".dialog #f-their-name", "Browser Wren")
    page.fill(".dialog #f-birth-date", "Mar 4, 2019")
    page.click(".dialog footer button.primary")
    wait(
        page, f'.dialog .err:has-text("{msg.text("sex-invalid")}")', problems
    )  # refused at its field
    problems.clear()  # the refused save's 422, expected
    choose(page, ".dialog #f-sex", "female")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    people = {p["name"]: p["id"] for p in h.c.get("/ui/api/persons").json()["items"]}
    wren = people["Browser Wren"]
    until(page, lambda: value_of(page, "#f-beneficiary") == wren, what="Wren chosen")
    page.click("form.draft-form button.primary")
    wait(page, SAVED_TOAST, problems)
    plan = h.c.get(f"/ui/api/accounts/{a['id']}/plan529").json()
    assert plan["beneficiaryId"] == wren
    assert problems == []
    page.close()
