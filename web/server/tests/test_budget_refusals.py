"""What a budget's routes and records refuse, each at its field with its code and words, and
what they find no record of (requirements S7.1, S7.10.5, S7.11, S13.8.11.4)."""

import datetime as dt
from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from edits import budget_accounts, change, make, new_id, remove, saved, share
from test_accounts import add, new_account
from test_budgets import cats, plan, setup_budget
from test_moves import move, moves_on
from test_reserves import landed, put_plan, reserves_on

from moolakata import clock
from moolakata.errors import FieldError, Problem
from moolakata.ui.budgets import _make_budget

T0 = dt.datetime(2026, 10, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def refused(r, field, code, words, status=422):
    assert r.status_code == status, r.text
    e = r.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (field, code, words)


def problem(r, status, code, words):
    assert r.status_code == status, r.text
    assert (r.json()["code"], r.json()["detail"]) == (code, words)


def save(c, *ops):
    return c.post("/ui/api/save", json={"ops": list(ops)})


def update(entity, record, **fields):
    return {"op": "update", "entity": entity, "id": record["id"], "version": record["version"],
            "fields": {**{k: v for k, v in record.items() if k not in ("id", "version",
                                                                       "access")},
                       **fields}}  # fmt: skip


# ---------- a month asked for ----------


def test_a_month_that_isnt_one_is_refused(server, frozen):
    c, _, _, b = setup_budget(server)
    for bad in ("2026-13", "October"):
        r = c.get(f"/ui/api/budgets/{b['id']}/month", params={"month": bad})
        problem(r, 422, "month-invalid", "A month such as 2026-10.")


def test_a_month_asked_by_a_day_in_it_is_that_month(server, frozen):
    """A month is asked as 2026-10, or by a day in it, such as the first day a view answers
    with: either way the view is that whole month."""
    c, _, _, b = setup_budget(server)
    for asked in ("2026-09", "2026-09-01", "2026-09-17"):
        r = c.get(f"/ui/api/budgets/{b['id']}/month", params={"month": asked})
        assert r.status_code == 200, (asked, r.text)
        assert r.json()["month"] == "2026-09-01", asked


# ---------- a budget: its name and method (S7.1.3, S7.12.4) ----------


def test_a_budgets_name_is_up_to_80_characters_made_or_changed(server, frozen):
    """Exactly 80 characters is a name; one more is refused at the name, with its words, on a
    new budget and a changed one."""
    c, acct, _, b = setup_budget(server)
    words = "Must be a name of 1 to 80 characters."
    refused(make(c, "Bdgt", name="x" * 81, accountIds=[acct["id"]]), "name", "name-invalid", words)
    refused(change(c, "Bdgt", b, name="y" * 81), "name", "name-invalid", words)
    made = make(c, "Bdgt", name="x" * 80, accountIds=[acct["id"]])
    assert made.status_code == 200, made.text
    assert made.json()["name"] == "x" * 80
    assert saved(change(c, "Bdgt", b, name="y" * 80))["name"] == "y" * 80


def test_a_budget_is_renamed_but_keeps_its_method(server, frozen):
    c, _, _, b = setup_budget(server)
    assert saved(change(c, "Bdgt", b, name=" Home "))["name"] == "Home"
    b = c.get(f"/ui/api/budgets/{b['id']}").json()
    refused(
        change(c, "Bdgt", b, method="envelope"),
        "method",
        "method-fixed",
        "Can't change a budget's method: copy it as a scenario.",
    )
    # A method other than the two is the record's own refusal, before any rule of the budget's.
    r = change(c, "Bdgt", b, method="zero")
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "method"


def test_an_envelope_budgets_moves_stay_on(server, frozen):
    """S7.1.4: an envelope budget always has moves; turning them off is refused at moves."""
    c, acct, _, _ = setup_budget(server)
    env = make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[acct["id"]])
    assert env.status_code == 200 and env.json()["moves"] is True, env.text
    words = "Must have moves: an envelope budget always has them."
    refused(change(c, "Bdgt", env.json(), moves=False), "moves", "moves-needed", words)


def test_a_budget_is_made_only_as_tracking_or_envelope():
    """S7.1.3: a budget's method is tracking or envelope; any other is refused at the method,
    with its code and words, before anything is made. (The draft's record refuses it first;
    this states the maker's own rule.)"""
    with pytest.raises(Problem) as refusal:
        _make_budget(None, None, SimpleNamespace(method="zero", name="Try"), "Bdgt-try")
    p = refusal.value
    assert (p.status, p.code, p.detail) == (422, "method-invalid", "Must be tracking or envelope.")
    assert p.errors == [FieldError("method", "method-invalid", "Must be tracking or envelope.")]


@pytest.mark.parametrize(
    ("body", "field", "code", "words"),
    [
        ({"name": "Try", "method": "zero"}, "method", "method-invalid",
         "Must be tracking or envelope."),
        ({"name": "  ", "method": "envelope"}, "name", "name-invalid",
         "Must be a name of 1 to 80 characters."),
        ({"name": "x" * 81, "method": "envelope"}, "name", "name-invalid",
         "Must be a name of 1 to 80 characters."),
    ],
)  # fmt: skip
def test_a_copy_as_scenario_needs_a_method_and_a_name(server, frozen, body, field, code, words):
    c, _, _, b = setup_budget(server)
    refused(c.post(f"/ui/api/budgets/{b['id']}/copy", json=body), field, code, words)


# ---------- a plan line (S7.1.2, S7.2.1) ----------


def _line(b, category, **fields):
    return {"op": "create", "entity": "BdgLn", "id": new_id("BdgLn"),
            "fields": {"budgetId": b["id"], "categoryId": category, "fromMonth": "2026-10-01",
                       "amount": "100.00", **fields}}  # fmt: skip


def test_a_line_needs_a_category_it_can_count_and_a_projection_of_the_owners(server, frozen):
    c, _, cat, b = setup_budget(server)
    between = make(c, "Cat", name="Between mine", kind="transfer").json()
    refused(
        save(c, _line(b, between["id"])),
        "categoryId",
        "category-unknown",
        "Must be a category from the list.",
    )
    nowhere = new_id("Prjct")
    refused(
        save(c, _line(b, cat["Savings › Investing"], projectionId=nowhere)),
        "projectionId",
        "projection-unknown",
        "Must be a projection from the list.",
    )
    # Monthly or yearly is the record's own refusal, before the line's rules.
    r = save(c, _line(b, cat["Food"], cadence="week"))
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "cadence"
    r = save(c, _line(b, cat["Food"], overspend="later"))
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "overspend"


def test_a_line_plans_zero_or_more(server, frozen):
    """S7.1.2: a line plans zero or more; a cent below is refused at its amount."""
    c, _, cat, b = setup_budget(server)
    refused(
        save(c, _line(b, cat["Food"], amount="-0.01")),
        "amount",
        "amount-negative",
        "Must be zero or more.",
    )
    assert save(c, _line(b, cat["Food"], amount="0")).status_code == 200


def test_gifts_planned_by_a_gift_plan_are_refused_at_the_lines_category(server, frozen):
    """S7.3.6: Gifts takes its plan from the gift plans, never typed: a line of its own is
    refused at its category, with its words."""
    c, _, cat, b = setup_budget(server)
    assert make(c, "GfPln", name="Lisa Doe", sex="female", budget="600").status_code == 200
    refused(
        save(c, _line(b, cat["Gifts"])),
        "categoryId",
        "planned-elsewhere",
        "Not here: your gift or giving plans plan this category.",
    )


def test_a_target_is_a_monthly_lines_in_a_budget_with_reserves_aiming_above_zero(server, frozen):
    """S7.10.1: a reserve is a monthly line with a target, in a budget with reserves (S7.1.4).
    A target without reserves or on a yearly line is not of the line's kind, and one of nothing
    is refused, each at the target (R3.11); a dollar is a target."""
    c, _, cat, b = setup_budget(server)
    words = "Not a field of the kind chosen."
    roof = cat["Housing › Maintenance"]
    refused(save(c, _line(b, roof, target="500")), "target", "not-of-kind", words)
    reserves_on(c, b)
    refused(save(c, _line(b, roof, target="500", cadence="year")), "target", "not-of-kind", words)
    refused(
        save(c, _line(b, roof, target="0")), "target", "target-invalid", "Must be more than zero."
    )
    assert save(c, _line(b, roof, target="1.00")).status_code == 200


def test_a_reserve_is_held_in_one_of_the_budgets_accounts(server, frozen):
    """S7.10.4: a reserve's money is held in one of the budget's accounts; another of the
    owner's own is refused at the held-in account."""
    c, _, cat, b = setup_budget(server)
    ally = new_account(c, name="Ally", type="savings", mask="2222")
    reserves_on(c, b)
    refused(
        save(c, _line(b, cat["Housing › Maintenance"], target="500", heldInId=ally["id"])),
        "heldInId",
        "account-unknown",
        "Must be one of the budget's accounts.",
    )


def test_what_only_a_reserve_or_a_savings_line_has_is_refused_at_it_on_another(server, frozen):
    """S7.10.4, S7.1.2, R3.11: an account to hold it in is a reserve's, a projection a savings
    category's; sent with any other line, each is refused at its field, never taken and
    dropped."""
    c, _, cat, b = setup_budget(server)
    ally = new_account(c, name="Ally", type="savings", mask="2222")
    words = "Not a field of the kind chosen."
    held = _line(b, cat["Housing › Maintenance"], heldInId=ally["id"])
    refused(save(c, held), "heldInId", "not-of-kind", words)
    followed = _line(b, cat["Food"], projectionId=new_id("Prjct"))
    refused(save(c, followed), "projectionId", "not-of-kind", words)


def test_a_lines_cadence_is_monthly_or_yearly_and_overspending_carried_or_next():
    """S7.1.2, S7.13.3: a line comes monthly or yearly, and its overspending is carried
    negative or taken from next month's To Budget; any other is refused at its field, with its
    code and words. (The draft's record refuses both first; this states the line's own rule.)"""
    from decimal import Decimal

    from moolakata.ui.budgets import _line_errors

    ln = SimpleNamespace(categoryId="Cat_food", amount=Decimal("100.00"), cadence="week",
                         overspend="later", target=None, heldInId=None, projectionId=None,
                         fromMonth=dt.date(2026, 10, 1))  # fmt: skip
    cats = {"Cat_food": SimpleNamespace(kind="expense")}
    assert _line_errors(None, SimpleNamespace(reserves=False), ln, cats, set()) == [
        FieldError("cadence", "cadence-invalid", "Must be monthly or yearly."),
        FieldError(
            "overspend",
            "overspend-invalid",
            "Must be carried negative, or from next month's To Budget.",
        ),
    ]


def test_a_line_keeps_its_category_and_one_not_there_is_not_found(server, frozen):
    c, _, cat, b = setup_budget(server)
    plan(c, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    (ln,) = c.get(f"/ui/api/budgets/{b['id']}/plan", params={"month": "2026-10"}).json()["lines"]
    refused(
        save(c, update("BdgLn", ln, categoryId=cat["Travel"])),
        "categoryId",
        "line-fixed",
        "Can't move a line to another budget or category.",
    )
    gone = {**ln, "id": new_id("BdgLn")}
    refused(save(c, update("BdgLn", gone, amount="1.00")), None, "not-found", "Not found", 404)


def test_a_plan_line_is_checked_only_for_one_who_writes_the_budget(server, frozen):
    """S7.1.1: one the budget is shared with to read sees its plan, never changes it. The
    line's own check says so whatever reached it (the save asks first, for a new line)."""
    from moolakata.ui.budgets import LineIn, _line_checked

    c, _, cat, b = setup_budget(server)
    make_user(server, "john")
    john_id = sign_in(server, "john").get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={john_id: "read"})
    body = LineIn(budgetId=b["id"], categoryId=cat["Food"], fromMonth="2026-10-01", amount="100.00")
    with server.db.read(user=john_id) as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=john_id))
        with pytest.raises(Problem) as e:
            _line_checked(ctx, body)
    assert (e.value.status, e.value.code, e.value.detail) == (
        403,
        "share-read-only",
        "You can read this budget but not change it.",
    )


def test_a_budgets_settings_are_changed_only_by_one_who_writes_it(server, frozen):
    """S7.1.1: one the budget is shared with to read never changes its name or options. The
    change's own check says so whatever reached it (the save asks first)."""
    from moolakata.store.entities.budgets import Budget
    from moolakata.ui.budgets import BudgetRecord, _budget_update

    c, _, _, b = setup_budget(server)
    make_user(server, "john")
    john_id = sign_in(server, "john").get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={john_id: "read"})
    with server.db.read(user=john_id) as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=john_id))
        with pytest.raises(Problem) as e:
            _budget_update(ctx, s.get(Budget, b["id"]), BudgetRecord(name="Ours"))
    assert (e.value.status, e.value.code, e.value.detail) == (
        403,
        "share-read-only",
        "You can read this budget but not change it.",
    )


def test_a_category_is_planned_once_a_line_changed_from_its_own_month_and_never_deleted(
    server, frozen
):
    """S7.1.2: a category is planned once in a month; a line changes from its own month on;
    it is taken out by setting it to nothing, never deleted. Each refused with its words."""
    c, _, cat, b = setup_budget(server)
    plan(c, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    (ln,) = c.get(f"/ui/api/budgets/{b['id']}/plan", params={"month": "2026-10"}).json()["lines"]
    refused(
        save(c, _line(b, cat["Food"])),
        "categoryId",
        "category-twice",
        "Must name each category once.",
    )
    refused(
        save(c, update("BdgLn", ln, amount="1.00", fromMonth="2026-09-01")),
        "fromMonth",
        "month-earlier",
        "Must hold from its own month on.",
    )
    refused(
        remove(c, "BdgLn", ln),
        None,
        "plan-line-delete",
        "Can't take a plan line out this way: set it to nothing from a month on.",
    )


def test_a_reader_of_a_budget_is_refused_a_change_to_its_lines_before_all_else(server, frozen):
    """S7.1.1, S10.3: John reads Jane's budget. Deleting a line of it, changing its category,
    or changing it from a version since gone by is refused him as a reader, never answered by
    what the change would break."""
    c, _, cat, b = setup_budget(server)
    make_user(server, "john")
    john = sign_in(server, "john")
    share(c, "budget", b["id"], users={john.get("/ui/api/session").json()["user"]["id"]: "read"})
    plan(c, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    (ln,) = c.get(f"/ui/api/budgets/{b['id']}/plan", params={"month": "2026-10"}).json()["lines"]
    for r in (
        remove(john, "BdgLn", ln),
        save(john, update("BdgLn", ln, categoryId=cat["Travel"])),
        save(john, update("BdgLn", {**ln, "version": ln["version"] + 1}, amount="1.00")),
    ):
        refused(r, None, "share-read-only", "You can read this budget but not change it.", 403)


# ---------- a move (S7.11) ----------


def test_a_move_is_of_more_than_nothing_between_categories_with_a_short_note(server, frozen):
    c, _, cat, b = setup_budget(server)
    moves_on(c, b)
    between = make(c, "Cat", name="Between mine", kind="transfer").json()
    base = {"month": "2026-10-01", "fromCategoryId": cat["Food"], "toCategoryId": cat["Travel"]}
    refused(
        move(c, b, **{**base, "fromCategoryId": between["id"]}, amount="5"),
        "fromCategoryId",
        "category-unknown",
        "Must be a category from the list.",
    )
    for nothing in ("0", "-5.00"):
        refused(
            move(c, b, **base, amount=nothing),
            "amount",
            "amount-invalid",
            "Must be more than nothing.",
        )
    refused(
        move(c, b, **base, amount="5", note="x" * 201),
        "note",
        "note-too-long",
        "At most 200 characters.",
    )
    made = move(c, b, **base, amount="5", note="x" * 200).json()
    fields = {"budgetId": b["id"], **base, "amount": "6.00"}
    op = {"op": "update", "entity": "BdgMv", "id": made["id"], "version": made["version"],
          "fields": fields}  # fmt: skip
    refused(
        save(c, op),
        None,
        "move-fixed",
        "A move isn't changed: delete it, and move again.",
    )
    saved(remove(c, "BdgMv", made))
    refused(remove(c, "BdgMv", made), None, "not-found", "No such move.", 404)


def test_a_reader_of_a_budget_is_refused_deleting_its_move(server, frozen):
    """S7.1.1, S7.11: John reads Jane's budget and sees its moves; undoing one is hers or a
    writer's, refused him as a reader, and the move stays."""
    c, _, cat, b = setup_budget(server)
    moves_on(c, b)
    made = move(c, b, month="2026-10-01", fromCategoryId=cat["Food"],
                toCategoryId=cat["Travel"], amount="5.00").json()  # fmt: skip
    make_user(server, "john")
    john = sign_in(server, "john")
    share(c, "budget", b["id"], users={john.get("/ui/api/session").json()["user"]["id"]: "read"})
    r = remove(john, "BdgMv", made)
    refused(r, None, "share-read-only", "You can read this budget but not change it.", 403)
    moves = c.get(f"/ui/api/budgets/{b['id']}/month", params={"month": "2026-10"}).json()["moves"]
    assert [m["id"] for m in moves] == [made["id"]]


def test_a_move_needs_moves_on_and_one_category_to_another_to_budget_an_envelopes_alone(
    server, frozen
):
    """S7.1.4, S7.11: a move in a budget without moves is refused at moves; one from a category
    to itself, or in a tracking budget from or to To Budget, at where it goes."""
    c, _, cat, b = setup_budget(server)
    base = {"month": "2026-10-01", "amount": "5"}
    food, fun = cat["Food"], cat["Entertainment"]
    refused(
        move(c, b, **base, fromCategoryId=fun, toCategoryId=food),
        "moves",
        "moves-off",
        "Not on: turn on moves in the budget's settings.",
    )
    moves_on(c, b)
    words = "From one category to another; To Budget only in an envelope budget."
    for sides in (
        {"fromCategoryId": food, "toCategoryId": food},
        {"toCategoryId": food},
        {"fromCategoryId": food},
    ):
        refused(move(c, b, **base, **sides), "toCategoryId", "move-invalid", words)


def test_a_move_to_a_cards_line_is_an_envelope_budgets_to_a_card_it_counts_that_month(
    server, frozen
):
    """S7.13.2: a move into a card's payment line is refused at the card unless the budget is
    an envelope budget counting that card in the move's month, and the move names no category
    to go to: a tracking budget's card, a card counted only from the month after, an account
    other than a card, one not there, and a card with a category beside it are all refused."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    chk = new_account(c)
    visa = new_account(c, name="Visa", type="credit-card", mask="1111")
    amex = new_account(c, name="Amex", type="credit-card", mask="2222")
    food = cats(c)["Food"]
    tracking = make(c, "Bdgt", name="Household", accountIds=[chk["id"], visa["id"]]).json()
    moves_on(c, tracking)
    env = make(
        c, "Bdgt", name="Envelopes", method="envelope", accountIds=[chk["id"], visa["id"]]
    ).json()
    assert (
        budget_accounts(c, env, [chk["id"], visa["id"], amex["id"]], "2026-11").status_code == 200
    )
    base = {"month": "2026-10-01", "amount": "5"}
    words = "Must be one of an envelope budget's cards."
    refused(move(c, tracking, **base, cardId=visa["id"]), "cardId", "card-unknown", words)
    for wrong in (
        {"cardId": amex["id"]},
        {"cardId": chk["id"]},
        {"cardId": new_id("Acct")},
        {"cardId": visa["id"], "toCategoryId": food},
    ):
        refused(move(c, env, **base, **wrong), "cardId", "card-unknown", words)
    assert move(c, env, **base, cardId=visa["id"]).status_code == 200
    assert move(c, env, **{**base, "month": "2026-11-01"}, cardId=amex["id"]).status_code == 200


# ---------- landed money given (S7.10.5) ----------


def test_landed_money_is_given_only_from_where_it_landed_to_a_reserve_held_there(server, frozen):
    c, acct, cat, b = setup_budget(server)
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    reserves_on(c, b)
    from edits import budget_accounts

    assert budget_accounts(c, b, [acct["id"], savings["id"]]).status_code == 200
    roof = cat["Housing › Maintenance"]
    line = {"categoryId": roof, "amount": "100", "target": "900", "heldInId": savings["id"]}
    assert put_plan(c, b, "2026-10-01", [line]).status_code == 200
    interest = add(c, savings["id"], "4.00", "2026-10-02", payee="Interest", kind="interest")
    fee = add(c, savings["id"], "-2.00", "2026-10-03", payee="Fee")
    refused(
        landed(c, b, fee, {roof: "2.00"}), "transactionId", "not-found", "No such money landed."
    )
    gone = {**interest, "id": new_id("Txn")}
    refused(
        landed(c, b, gone, {roof: "1.00"}), "transactionId", "not-found", "No such money landed."
    )
    refused(
        landed(c, b, interest, {cat["Food"]: "4.00"}),
        "toCategoryId",
        "reserve-unknown",
        "Must be one of the reserves held there.",
    )
    refused(
        landed(c, b, interest, {roof: "4.00"}, month_="2026-09-01"),
        "month",
        "month-invalid",
        "Must be the month it landed, or one after.",
    )
    for amount in ("0", "4.01"):
        refused(
            landed(c, b, interest, {roof: amount}),
            "amount",
            "amount-invalid",
            "No more than is unassigned of it.",
        )
    fields = {"budgetId": b["id"], "month": "2026-10-01", "fromCategoryId": cat["Food"],
              "toCategoryId": roof, "amount": "1.00", "transactionId": interest["id"]}  # fmt: skip
    op = {"op": "create", "entity": "BdgMv", "id": new_id("BdgMv"), "fields": fields}
    refused(save(c, op), "fromCategoryId", "move-invalid", "Must come from where the money landed.")
    assert landed(c, b, interest, {roof: "4.00"}).status_code == 200


NO_MONEY_LANDED = ("transactionId", "not-found", "No such money landed.")
NOT_UNASSIGNED = ("amount", "amount-invalid", "No more than is unassigned of it.")
NO_RESERVE_HELD = ("transactionId", "no-reserve-held", "No reserve is held where it landed.")


def _held_in_ally(c, acct, cat, b):
    """Jane's budget counts her checking and Ally, a reserve for the roof held in Ally."""
    ally = new_account(c, name="Ally", type="savings", mask="2222")
    reserves_on(c, b)
    assert budget_accounts(c, b, [acct["id"], ally["id"]]).status_code == 200
    roof = cat["Housing › Maintenance"]
    line = {"categoryId": roof, "amount": "100", "target": "900", "heldInId": ally["id"]}
    assert put_plan(c, b, "2026-10-01", [line]).status_code == 200
    return ally, roof


def test_landed_money_is_money_in_where_the_budget_counts_it_and_a_reserve_is_held(server, frozen):
    """S7.10.5, S7.3.5: landed money is money in, of a cent or more, in an account the budget
    counts and a reserve is held in, refused at the transaction where none is; left out of the
    budget, none of it is unassigned. Money landed of exactly a dollar is given whole."""
    c, acct, cat, b = setup_budget(server)
    ally, roof = _held_in_ally(c, acct, cat, b)
    other = new_account(c, name="Other", mask="3333")

    def interest(account, amount):
        return add(c, account["id"], amount, "2026-10-02", payee="Interest", kind="interest")

    refused(landed(c, b, interest(other, "4.00"), {roof: "4.00"}), *NO_MONEY_LANDED)
    refused(landed(c, b, interest(ally, "0.00"), {roof: "1.00"}), *NO_MONEY_LANDED)
    refused(landed(c, b, interest(acct, "4.00"), {roof: "4.00"}), *NO_RESERVE_HELD)
    left = c.get(f"/ui/api/transactions/{interest(ally, '4.00')['id']}").json()
    left = saved(change(c, "Txn", left, leftOutOf={"add": [b["id"]], "remove": []}))
    refused(landed(c, b, left, {roof: "4.00"}), *NOT_UNASSIGNED)
    assert landed(c, b, interest(ally, "1.00"), {roof: "1.00"}).status_code == 200


def test_landed_money_is_kept_as_the_accounts_own_only_from_itself_or_money_moved_in_once(
    server, frozen
):
    """S7.10.4, S7.10.5: what is kept as the account's own is of money landed not yet given, or
    of a transfer in from the budget's accounts that month, kept once; never of other money
    because another transfer in is not kept."""
    c, acct, cat, b = setup_budget(server)
    ally, roof = _held_in_ally(c, acct, cat, b)
    interest = add(c, ally["id"], "4.00", "2026-10-02", payee="Interest", kind="interest")
    add(c, acct["id"], "-100.00", "2026-10-05", payee="To Ally")
    moved = add(c, ally["id"], "100.00", "2026-10-05", payee="From checking", kind="deposit")
    assert moved["transferId"]
    assert landed(c, b, interest, {roof: "4.00"}).status_code == 200
    refused(landed(c, b, interest, {None: "1.00"}), *NOT_UNASSIGNED)
    assert landed(c, b, moved, {None: "60.00"}).status_code == 200
    refused(landed(c, b, moved, {None: "10.00"}), *NOT_UNASSIGNED)


def test_landed_money_is_what_the_giver_counts_as_landed(server, frozen):
    """S7.1.1, S7.10.5: what is unassigned is what Where the money is shows the giver. Money
    moved into Ally from Bob's savings, which Jane's budget counts and which is shared with Jane
    alone (to write, so she matches the transfer), is moved in from the budget's accounts to Jane,
    landed money to John."""
    c, acct, cat, b = setup_budget(server)
    ally, roof = _held_in_ally(c, acct, cat, b)
    make_user(server, "bob")
    make_user(server, "john")
    bob, john = sign_in(server, "bob"), sign_in(server, "john")
    jane_id, john_id = (x.get("/ui/api/session").json()["user"]["id"] for x in (c, john))
    bobs = new_account(bob, name="Bob savings", type="savings", mask="7001")
    assert share(bob, "account", bobs["id"], users={jane_id: "write"}).status_code == 200
    assert share(c, "account", ally["id"], users={john_id: "read"}).status_code == 200
    assert share(c, "budget", b["id"], users={john_id: "write"}).status_code == 200
    ids = [acct["id"], ally["id"], bobs["id"]]
    assert budget_accounts(c, b, ids).status_code == 200
    out = add(bob, bobs["id"], "-100.00", "2026-10-05", payee="To Ally")
    into = add(c, ally["id"], "100.00", "2026-10-05", payee="From Bob", transferWithId=out["id"])
    assert into["transferId"] == out["id"]
    refused(landed(c, b, into, {roof: "100.00"}), *NOT_UNASSIGNED)
    assert landed(john, b, into, {roof: "100.00"}).status_code == 200


# ---------- a transaction's budgets (S7.3.5) ----------


def test_the_budgets_of_a_transaction_not_there_are_not_found(server, frozen):
    c, *_ = setup_budget(server)
    r = c.get(f"/ui/api/transactions/{new_id('Txn')}/budgets")
    problem(r, 404, "not-found", "No such transaction.")


# ---------- a budget's accounts over months (S7.1.7) ----------


def _ba(b, account, **fields):
    return {"op": "create", "entity": "BdgAc", "id": new_id("BdgAc"),
            "fields": {"budgetId": b["id"], "accountId": account, **fields}}  # fmt: skip


def test_a_budgets_accounts_are_the_owners_to_choose_in_whole_months(server, frozen):
    c, acct, _, b = setup_budget(server)
    savings = new_account(c, name="Ally", type="savings", mask="2222")
    card = new_account(c, name="Visa", type="credit-card", mask="1111")
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    theirs = new_account(bob, name="Bob's checking", mask="9999")
    refused(
        save(c, _ba(b, theirs["id"])),
        "accountId",
        "account-unknown",
        "Must be accounts you own or that are shared with you.",
    )
    refused(
        save(c, _ba(b, savings["id"], fromMonth="2026-10-15")),
        "fromMonth",
        "month-invalid",
        "Must be a month: its first day.",
    )
    refused(
        save(c, _ba(b, savings["id"], untilMonth="2026-10-02")),
        "untilMonth",
        "month-invalid",
        "Must be a month: its first day.",
    )
    refused(
        save(c, _ba(b, savings["id"], fromMonth="2026-10-01", untilMonth="2026-09-01")),
        "untilMonth",
        "months-order",
        "Must be after the first month.",
    )
    refused(
        save(c, _ba(b, card["id"], paidFromId=savings["id"])),
        "paidFromId",
        "account-unknown",
        "Must be one of the budget's accounts.",
    )
    (counted,) = c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"]
    refused(
        save(c, update("BdgAc", counted, accountId=savings["id"])),
        "accountId",
        "account-fixed",
        "Can't change a budget account's account.",
    )
    gone = {**counted, "id": new_id("BdgAc")}
    refused(
        save(c, update("BdgAc", gone, untilMonth="2026-10-01")), None, "not-found", "Not found", 404
    )
    # One who writes the budget changes its plan, never its accounts (S7.1.1).
    bob_id = bob.get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={bob_id: "write"})
    # Making one is refused as any record of the budget's is; changing one, by the rule itself.
    refused(
        save(bob, _ba(b, theirs["id"])),
        "budgetId",
        "owner-only",
        "Only the budget's owner can do this.",
        403,
    )
    refused(
        save(bob, update("BdgAc", counted, untilMonth="2026-10-01")),
        None,
        "owner-only",
        "Only the owner chooses the accounts.",
        403,
    )
    assert [
        x["accountId"] for x in c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"]
    ] == [acct["id"]]


def test_an_accounts_records_in_a_budget_never_hold_the_same_month(server, frozen):
    """S7.1.7: an account counted for one month alone ends the month it begins. Another record
    of the same account is refused, at its first month, when it holds any month an earlier one
    holds, even just the month where one ends and the other begins, whatever other accounts'
    records are read before its own; one between two others, touching neither, is taken."""
    c, acct, _, b = setup_budget(server)  # Checking, counted since the budget began
    savings = new_account(c, name="Ally", type="savings", mask="2222")["id"]
    # Another account's record beginning before every one of Ally's: the records are read by
    # first month, so it comes before them wherever one with no first month is listed.
    other = new_account(c, name="Marcus", type="savings", mask="3333")["id"]
    saved(save(c, _ba(b, other, fromMonth="2025-12-01")))
    saved(save(c, _ba(b, savings, fromMonth="2026-06-01", untilMonth="2026-06-01")))
    saved(save(c, _ba(b, savings, fromMonth="2026-01-01", untilMonth="2026-03-01")))
    refused(
        save(c, _ba(b, savings, fromMonth="2026-03-01", untilMonth="2026-05-01")),
        "fromMonth",
        "months-overlap",
        "The budget counts this account then already.",
    )
    saved(save(c, _ba(b, savings, fromMonth="2026-04-01", untilMonth="2026-05-01")))
    listed = c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"]
    assert [(x["accountId"], x["fromMonth"], x["untilMonth"]) for x in listed] == [
        (acct["id"], None, None),
        (other, "2025-12-01", None),
        (savings, "2026-01-01", "2026-03-01"),
        (savings, "2026-04-01", "2026-05-01"),
        (savings, "2026-06-01", "2026-06-01"),
    ]


def test_a_budgets_accounts_are_checked_only_for_one_who_writes_it(server, frozen):
    """S7.1.1: one the budget is shared with to read never chooses its accounts. The record's
    own check says so whatever reached it (the save asks first)."""
    from moolakata.ui.budgets import BudgetAccountRecord, _ba_checked

    c, acct, _, b = setup_budget(server)
    make_user(server, "john")
    john_id = sign_in(server, "john").get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={john_id: "read"})
    body = BudgetAccountRecord(budgetId=b["id"], accountId=acct["id"], fromMonth="2026-10-01")
    with server.db.read(user=john_id) as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=john_id))
        with pytest.raises(Problem) as e:
            _ba_checked(ctx, body, new_id("BdgAc"))
    assert (e.value.status, e.value.code, e.value.detail) == (
        403,
        "share-read-only",
        "You can read this budget but not change it.",
    )


def test_a_reader_of_a_budget_is_refused_a_change_to_its_accounts_before_all_else(server, frozen):
    """S7.1.1, S10.3: John reads Jane's budget. Deleting one of its accounts' records, changing
    its account, or changing it from a version since gone by is refused him as a reader, never
    answered by what the change would break."""
    c, _, _, b = setup_budget(server)
    make_user(server, "john")
    john = sign_in(server, "john")
    share(c, "budget", b["id"], users={john.get("/ui/api/session").json()["user"]["id"]: "read"})
    savings = new_account(c, name="Ally", type="savings", mask="2222")["id"]
    (counted,) = c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"]
    for r in (
        remove(john, "BdgAc", counted),
        save(john, update("BdgAc", counted, accountId=savings)),
        save(john, update("BdgAc", {**counted, "version": counted["version"] + 1})),
    ):
        refused(r, None, "share-read-only", "You can read this budget but not change it.", 403)
    assert c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"] == [counted]


def test_only_its_owner_takes_an_account_out_of_a_budget_and_the_row_says_she_did(server, frozen):
    """S7.1.1, S7.1.7: John writes Jane's budget and changes its plan, never its accounts:
    deleting one of their records is refused him. Jane deletes it (a correction: never
    counted then, R3.10): the budget lists it no more, and its row says she deleted it
    (docs/schema.md §4)."""
    from moolakata.store.entities.budgets import BudgetAccount

    c, acct, _, b = setup_budget(server)
    jane_id = c.get("/ui/api/session").json()["user"]["id"]
    make_user(server, "john")
    john = sign_in(server, "john")
    share(c, "budget", b["id"], users={john.get("/ui/api/session").json()["user"]["id"]: "write"})
    savings = new_account(c, name="Ally", type="savings", mask="2222")["id"]
    ally = saved(save(c, _ba(b, savings, fromMonth="2026-10-01")))
    refused(
        remove(john, "BdgAc", ally), None, "owner-only", "Only the owner chooses the accounts.", 403
    )
    listed = c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"]
    assert [x["accountId"] for x in listed] == [acct["id"], savings]
    assert remove(c, "BdgAc", ally).status_code == 200
    listed = c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"]
    assert [x["accountId"] for x in listed] == [acct["id"]]
    with server.db.read(unscoped="test") as s:
        assert s.get(BudgetAccount, ally["id"]).deletedById == jane_id


def test_a_budgets_account_is_taken_out_only_by_one_who_writes_it(server, frozen):
    """S7.1.1: one the budget is shared with to read never takes out its accounts. The delete's
    own check says so whatever reached it (the save asks first)."""
    from moolakata.store.entities.budgets import BudgetAccount
    from moolakata.ui.budgets import _ba_delete

    c, _, _, b = setup_budget(server)
    make_user(server, "john")
    john_id = sign_in(server, "john").get("/ui/api/session").json()["user"]["id"]
    share(c, "budget", b["id"], users={john_id: "read"})
    (counted,) = c.get(f"/ui/api/budgets/{b['id']}/accounts").json()["items"]
    with server.db.read(user=john_id) as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=john_id))
        with pytest.raises(Problem) as e:
            _ba_delete(ctx, s.get(BudgetAccount, counted["id"]))
    assert (e.value.status, e.value.code, e.value.detail) == (
        403,
        "share-read-only",
        "You can read this budget but not change it.",
    )
