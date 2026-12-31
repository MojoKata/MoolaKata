"""The household's categories (requirements S7.2): who adds one, who changes its name, parent,
kind, tax tag and documents' keeping, who deletes one, what counts as in use, and the Activity
every change leaves for every user (S7.2.3, S10.8)."""

import json

import pytest
from conftest import NUDGES, make_user, sign_in
from edits import change, make, remove, saved
from sqlalchemy import select, text
from test_accounts import add, new_account

from moolakata import ids
from moolakata.categories import SERVER_KEYS
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Category

FIELDS = ("name", "parentId", "kind", "taxTag", "keepDocumentsYears")


def rows(c) -> dict[str, dict]:
    return {x["path"]: x for x in c.get("/ui/api/categories").json()["items"]}


def row(c, cat_id: str) -> dict:
    return next(x for x in c.get("/ui/api/categories").json()["items"] if x["id"] == cat_id)


def new(c, name, kind="expense", **kw) -> dict:
    r = make(c, "Cat", name=name, kind=kind, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def error(r) -> tuple[int, str | None, str]:
    e = r.json()["errors"][0]
    return r.status_code, e.get("field"), e["code"]


@pytest.fixture
def people(server, admin_client):
    a, b = make_user(server, "jane"), make_user(server, "john")
    return {
        "admin": admin_client,
        "jane": sign_in(server, "jane"),
        "john": sign_in(server, "john"),
        "ids": {"jane": a.id, "john": b.id},
    }


def test_anyone_adds_a_category_at_either_level_with_any_tax_tag(people):
    jane, john = people["jane"], people["john"]
    pets = new(jane, "Pets")
    vet = new(jane, "Vet", parentId=pets["id"], taxTag="medical")
    church = new(john, "Church", parentId=rows(john)["Giving"]["id"], taxTag="charitable")
    seen = rows(john)
    assert seen["Pets › Vet"]["taxTag"] == "medical" and seen["Pets"]["createdById"]
    assert not seen["Pets"]["shipped"] and seen["Giving › Church"]["id"] == church["id"]
    # The maker may still change its parent, kind and tax tag; others may only rename it.
    assert seen["Pets › Vet"]["allowed"] == {
        "rename": True,
        "change": False,
        "delete": False,
        "merge": False,
    }
    assert row(jane, vet["id"])["allowed"] == {
        "rename": True,
        "change": True,
        "delete": True,
        "merge": False,
    }


NAMES = [
    ("", "name-required"),
    ("   ", "name-required"),
    ("x" * 61, "name-too-long"),
    ("Pets › Vet", "name-has-chevron"),
    ("food", "category-name-taken"),  # a top-level Food ships; names match in any case
    ("  Food  ", "category-name-taken"),  # trimmed first
]


@pytest.mark.parametrize("name,code", NAMES)
def test_a_name_is_refused(people, name, code):
    r = make(people["jane"], "Cat", name=name, kind="expense")
    assert error(r) == (422, "name", code)


def test_a_name_is_trimmed_and_may_repeat_under_another_parent(people):
    jane = people["jane"]
    one = new(jane, "x" * 60)
    assert one["name"] == "x" * 60 and new(jane, " Pets ")["name"] == "Pets"
    # Insurance ships under Housing; another parent may have one too.
    health = rows(jane)["Health"]["id"]
    assert new(jane, "Insurance ", parentId=health)["path"] == "Health › Insurance"
    r = make(jane, "Cat", name="INSURANCE", kind="expense", parentId=health)
    assert error(r) == (422, "name", "category-name-taken")


def test_a_kind_parent_and_tax_tag_are_checked(people, server):
    jane = people["jane"]
    have = rows(jane)
    gone = new(jane, "Gone")
    saved(remove(jane, "Cat", gone))
    cases = [
        ({"kind": "spending"}, ("kind", "kind-invalid")),
        ({"parentId": have["Food › Groceries"]["id"]}, ("parentId", "parent-not-top")),
        ({"parentId": gone["id"]}, ("parentId", "parent-not-top")),
        ({"parentId": ids.new_id("Cat")}, ("parentId", "parent-not-top")),
        ({"taxTag": "hobby"}, ("taxTag", "tax-tag-invalid")),
    ]
    for fields, (field, code) in cases:
        body = {"name": "Odd", "kind": "expense", **fields}
        assert error(make(jane, "Cat", **body))[1:] == (field, code), fields
    for kind in ("expense", "income", "savings", "transfer"):
        assert new(jane, f"A {kind}", kind=kind)["kind"] == kind
    for tag in (
        "medical",
        "charitable",
        "business",
        "childcare",
        "education",
        "loan-interest",
        "property-tax",
        "retirement",
    ):
        assert new(jane, f"Tagged {tag}", taxTag=tag)["taxTag"] == tag


def _origin(people, origin: str) -> dict:
    jane = people["jane"]
    if origin == "shipped":
        return rows(jane)["Entertainment"]
    return new(jane, "Hobbies")


def _use(people, cat_id: str) -> None:
    jane = people["jane"]
    acct = new_account(jane)
    add(jane, acct["id"], "-12.00", payee="Toy shop", categoryId=cat_id)


def _value(people, field: str, cat: dict):
    return {
        "name": "Fun and games",
        "parentId": rows(people["jane"])["Personal"]["id"],
        "kind": "income",
        "taxTag": "business",
        "keepDocumentsYears": 3,
    }[field]


def _allowed(caller: str, origin: str, used: bool, field: str) -> bool:
    """S7.2.3 written out: the name is anyone's; parent, kind and tax tag the maker's while
    nothing uses it, else an admin's; documents' keeping an admin's."""
    if field == "name":
        return True
    if field == "keepDocumentsYears":
        return caller == "admin"
    return caller == "admin" or (caller == "jane" and origin == "jane's" and not used)


def _admins_only(caller: str, origin: str, field: str) -> str:
    """Why only admins change it, by its code (S7.2.3): a shipped category, another user's, or
    one in use; documents' keeping is an admin's whatever the category."""
    if field == "keepDocumentsYears":
        return "admins-only"
    if origin == "shipped":
        return "admins-only-shipped"
    return "admins-only-others" if caller != "jane" else "admins-only-in-use"


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("used", [False, True], ids=["unused", "in use"])
@pytest.mark.parametrize("origin", ["shipped", "jane's"])
@pytest.mark.parametrize("caller", ["admin", "jane", "john"])
def test_who_changes_what(people, caller, origin, used, field):
    cat = _origin(people, origin)
    if used:
        _use(people, cat["id"])
    c = people[caller]
    before = row(c, cat["id"])
    assert before["inUse"] is used
    r = change(c, "Cat", before, **{field: _value(people, field, cat)})
    if _allowed(caller, origin, used, field):
        assert r.status_code == 200, r.text
        assert saved(r)[field] == _value(people, field, cat)
    else:
        assert error(r) == (403, field, _admins_only(caller, origin, field))
    if field in ("parentId", "kind", "taxTag"):
        assert before["allowed"]["change"] is _allowed(caller, origin, used, field)


USES = ["transaction", "split", "rule", "plan line", "move", "loan", "loan part", "child"]


def _put_to_use(c, cat_id: str, how: str) -> None:
    acct = new_account(c, name=f"For {how}", mask="9999")
    if how == "transaction":
        add(c, acct["id"], "-5.00", categoryId=cat_id)
    elif how == "split":
        other = row(c, cat_id)
        add(
            c,
            acct["id"],
            "-5.00",
            splits=[
                {"categoryId": other["id"], "amount": "-2.00"},
                {"categoryId": None, "amount": "-3.00"},
            ],
        )
    elif how == "rule":
        saved_rule = make(c, "Rule", payeeMatch="toys", categoryId=cat_id)
        assert saved_rule.status_code == 200, saved_rule.text
    elif how in ("plan line", "move"):
        from test_budgets import save_plan

        b = make(c, "Bdgt", name=f"B {how}", accountIds=[acct["id"]], method="envelope").json()
        if how == "plan line":
            assert (
                save_plan(
                    c, b, "2026-10-01", [{"categoryId": cat_id, "amount": "10.00"}]
                ).status_code
                == 200
            )
        else:
            food = rows(c)["Food"]["id"]
            r = make(
                c,
                "BdgMv",
                budgetId=b["id"],
                month="2026-10-01",
                fromCategoryId=food,
                toCategoryId=cat_id,
                amount="1.00",
            )
            assert r.status_code == 200, r.text
    elif how == "loan":
        loan = new_account(c, name="Car loan", type="auto-loan", mask="7777")
        from edits import terms

        r = terms(
            c,
            loan["id"],
            principal="9000.00",
            rate="5",
            termMonths=48,
            startDate="2026-11-01",
            budgetCounting="whole",
            budgetCategoryId=cat_id,
        )
        assert r.status_code == 200, r.text
    elif how == "loan part":
        # A split's part named in it, as its fees (S1.9.7.1).
        loan = new_account(c, name="Van loan", type="auto-loan", mask="7778")
        from edits import terms

        r = terms(c, loan["id"], principal="9000.00", rate="5", termMonths=48,
                  startDate="2026-11-01", feesCategoryId=cat_id)  # fmt: skip
        assert r.status_code == 200, r.text
    else:
        new(c, "Inside", parentId=cat_id)


@pytest.mark.parametrize("how", USES)
def test_each_use_makes_a_category_in_use(people, how):
    jane = people["jane"]
    mine = new(jane, "Hobbies")
    assert not row(jane, mine["id"])["inUse"]
    _put_to_use(jane, mine["id"], how)
    now = row(jane, mine["id"])
    assert now["inUse"] and not now["allowed"]["change"] and not now["allowed"]["delete"]
    # A use the maker can't see counts too: the admin's view says the same.
    assert row(people["john"], mine["id"])["inUse"]
    assert error(change(jane, "Cat", now, kind="income")) == (403, "kind", "admins-only-in-use")
    assert error(remove(jane, "Cat", now))[2] == "category-in-use"
    assert error(remove(people["admin"], "Cat", now))[2] == "category-in-use"


def test_a_parent_is_checked_when_it_changes(people):
    admin = people["admin"]
    have = rows(admin)
    food = have["Food"]
    pets = new(admin, "Pets")
    # One with children stays at the top: the tree has two levels.
    r = change(admin, "Cat", food, parentId=pets["id"])
    assert error(r) == (422, "parentId", "parent-has-children")
    r = change(admin, "Cat", pets, parentId=pets["id"])
    assert error(r) == (422, "parentId", "parent-not-top")
    r = change(admin, "Cat", pets, parentId=have["Food › Groceries"]["id"])
    assert error(r) == (422, "parentId", "parent-not-top")
    # Moving under a parent with a child of the same name is refused at the name.
    dining = new(admin, "Dining out")
    r = change(admin, "Cat", dining, parentId=food["id"])
    assert error(r) == (422, "name", "category-name-taken")
    vet = saved(change(admin, "Cat", new(admin, "Vet"), parentId=pets["id"]))
    assert vet["path"] == "Pets › Vet"
    top = saved(change(admin, "Cat", vet, parentId=None))
    assert top["path"] == "Vet" and top["parentId"] is None
    # A rename that changes only the case is no clash with itself.
    assert saved(change(admin, "Cat", top, name="VET"))["name"] == "VET"


def test_what_the_server_counts_in_keeps_its_kind_and_stays(people):
    admin = people["admin"]
    have = {x["id"]: x for x in admin.get("/ui/api/categories").json()["items"]}
    named = [x for x in have.values() if x["serverNamed"]]
    with_key = {x["path"] for x in named}
    assert {"Gifts", "Giving", "Cash", "Fees and charges", "Loan payments"} <= with_key
    for x in named:
        assert (
            error(
                change(admin, "Cat", x, kind="transfer" if x["kind"] != "transfer" else "expense")
            )[2]
            == "category-kept"
        )
        assert error(remove(admin, "Cat", x))[2] == "category-kept-delete"
        assert not x["allowed"]["delete"] and not x["allowed"]["merge"]
    gifts = next(x for x in named if x["path"] == "Gifts")
    renamed = saved(change(admin, "Cat", gifts, name="Presents", taxTag="business"))
    assert renamed["name"] == "Presents" and renamed["taxTag"] == "business"


def test_every_key_the_server_names_is_kept(server):
    """A key the server's code looks a category up by is one of SERVER_KEYS: a source test,
    so a new one can't be merged away unnoticed."""
    import pathlib
    import re

    import moolakata

    root = pathlib.Path(moolakata.__file__).parent
    found = set()
    pattern = re.compile(r'(?:\.key\(|builtIn == )"([a-z.-]+)"')
    for path in root.rglob("*.py"):
        if "dev" in path.relative_to(root).parts or "alembic" in path.parts:
            continue
        found |= set(pattern.findall(path.read_text()))
    found -= {"admins", "everyone"}  # the built-in groups' keys, not a category's
    assert found and found <= SERVER_KEYS, found - SERVER_KEYS


DELETES = [
    # (caller, origin, allowed)
    ("admin", "shipped", True),
    ("jane", "shipped", False),
    ("admin", "jane's", True),
    ("jane", "jane's", True),
    ("john", "jane's", False),
]


@pytest.mark.parametrize("caller,origin,allowed", DELETES)
def test_who_deletes_a_category_nothing_uses(people, caller, origin, allowed):
    cat = _origin(people, origin)
    c = people[caller]
    current = row(c, cat["id"])
    assert current["allowed"]["delete"] is allowed
    r = remove(c, "Cat", current)
    if allowed:
        assert r.status_code == 200, r.text
        assert cat["id"] not in {x["id"] for x in c.get("/ui/api/categories").json()["items"]}
    else:
        assert error(r) == (403, None, "admins-only-delete")


def _texts(c) -> list[str]:
    return [a["text"] for a in c.get("/ui/api/activity").json()["items"]]


def test_every_change_goes_to_activity_for_every_user(people, server):
    admin, jane, john = people["admin"], people["jane"], people["john"]
    pets = new(jane, "Pets")
    vet = new(jane, "Vet")
    vet = saved(change(jane, "Cat", vet, parentId=pets["id"]))
    vet = saved(change(jane, "Cat", vet, name="Vets"))
    vet = saved(change(jane, "Cat", vet, taxTag="medical"))
    vet = saved(change(jane, "Cat", vet, kind="income"))
    vet = saved(change(admin, "Cat", vet, keepDocumentsYears=7))
    saved(remove(jane, "Cat", row(jane, vet["id"])))
    want = [
        "Jane deleted the category Pets › Vets",
        "Ada Admin set how long Pets › Vets's documents are kept to 7 years"
        " (it was its parent's, or for ever)",
        "Jane made Pets › Vets a income category (it was expense)",
        "Jane changed Pets › Vets's tax tag from none to medical",
        "Jane renamed the category Pets › Vet to Pets › Vets",
        "Jane moved the category Vet from the top level to Pets",
        "Jane added the category Vet",
        "Jane added the category Pets",
    ]
    for c in (admin, jane, john):
        got = [t for t in _texts(c) if "categor" in t or "Vet" in t]
        assert got == want, got
    # Never to a linked server's user, who reads only what is shared with them (S10.3.3).
    with server.db.tx(unscoped="test") as s:
        from moolakata.links.manage import apply_directory
        from moolakata.store.entities.links import Link
        from moolakata.store.entities.users import User

        link = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
        )
        s.add(link)
        s.flush()
        apply_directory(
            s,
            link,
            {
                "users": [
                    {"id": "r-jeremy", "username": "jeremy", "displayName": "Jeremy", "sex": "male"}
                ]
            },
        )
        jeremy = s.scalars(select(User).where(User.linkId == link.id)).one()
        s.flush()
        seen = s.execute(
            text(
                'SELECT COUNT(*) FROM "ActivityAccess" AS v '
                'JOIN "Activity" AS e ON e.id = v."targetId" '
                'WHERE v."userId" = :u AND e."subjectKind" = \'category\''
            ),
            {"u": jeremy.id},
        ).scalar()
        assert seen == 0
        johns = s.execute(
            text(
                'SELECT COUNT(*) FROM "ActivityAccess" AS v '
                'JOIN "Activity" AS e ON e.id = v."targetId" '
                'JOIN "User" AS u ON u.id = v."userId" '
                "WHERE u.username = 'john' AND e.\"subjectKind\" = 'category'"
            ),
        ).scalar()
        assert johns == len(want)


def test_a_category_changed_by_another_page_is_stale(people):
    jane = people["jane"]
    pets = new(jane, "Pets")
    saved(change(jane, "Cat", pets, name="Pet"))
    assert change(jane, "Cat", pets, name="Animals").status_code == 412


def test_a_shipped_categorys_key_stays_when_renamed(people, server):
    admin = people["admin"]
    food = rows(admin)["Food"]
    saved(change(admin, "Cat", food, name="Groceries and dining"))
    with server.db.read(unscoped="test") as s:
        got = s.scalars(select(Category).where(Category.builtIn == "food")).one()
        assert got.name == "Groceries and dining"


def test_a_category_made_in_a_dialogs_draft_is_made_before_what_names_it(people):
    """New category… in a transaction's dialog (S12.15.7): the category comes after the
    transaction in the draft, and the save makes it first, so the transaction finds it; a
    refusal of either saves neither."""
    from edits import new_id

    jane = people["jane"]
    acct = new_account(jane)
    txn, cat = new_id("Txn"), new_id("Cat")

    def ops(name):
        return [
            {
                "op": "create",
                "entity": "Txn",
                "id": txn,
                "fields": {
                    "accountId": acct["id"],
                    "date": "2026-10-02",
                    "amount": "-9.00",
                    "kind": "withdrawal",
                    "payee": "Vet",
                    "categoryId": cat,
                },
            },
            {
                "op": "create",
                "entity": "Cat",
                "id": cat,
                "fields": {
                    "name": name,
                    "kind": "expense",
                    "parentId": None,
                    "taxTag": None,
                    "keepDocumentsYears": None,
                },
            },
        ]

    r = jane.post("/ui/api/save", json={"ops": ops("")})
    assert r.status_code == 422 and cat in {e["id"] for e in r.json()["errors"]}
    assert "Vet bills" not in rows(jane)
    r = jane.post("/ui/api/save", json={"ops": ops("Vet bills")})
    assert r.status_code == 200, r.text
    got = jane.get(f"/ui/api/transactions/{txn}").json()
    assert got["categoryId"] == cat == rows(jane)["Vet bills"]["id"]


# ---------- each refusal's whole answer: what the dialog shows ----------


def answer(r) -> tuple:
    e = r.json()["errors"][0]
    return r.status_code, e.get("field"), e["code"], e["message"]


TOP_TAKEN = "There is a category with this name at the top level already."
NAME_WORDS = "This field is required."
TWO_LEVELS = "Must be a top-level category: categories have two levels."
YEARS = "Must be a whole number of years, from 1."


def test_what_a_new_category_is_refused_says(people):
    admin, jane = people["admin"], people["jane"]
    food = rows(jane)["Food"]["id"]

    def made(c, **fields):
        return answer(make(c, "Cat", **{"name": "Odd", "kind": "expense", **fields}))

    assert made(jane, name=" ") == (422, "name", "name-required", NAME_WORDS)
    assert made(jane, name="FOOD") == (422, "name", "category-name-taken", TOP_TAKEN)
    assert made(jane, name="groceries", parentId=food) == (
        422,
        "name",
        "category-name-taken",
        "There is a category with this name beside it already.",
    )
    assert made(jane, kind="spending") == (
        422,
        "kind",
        "kind-invalid",
        "Must be expense, income, savings or transfer.",
    )
    assert made(jane, parentId=rows(jane)["Food › Groceries"]["id"]) == (
        422,
        "parentId",
        "parent-not-top",
        TWO_LEVELS,
    )
    assert made(jane, taxTag="hobby") == (
        422,
        "taxTag",
        "tax-tag-invalid",
        "Must be one of the tax tags, or none.",
    )
    assert made(jane, keepDocumentsYears=5) == (
        403,
        "keepDocumentsYears",
        "admins-only",
        "Only admins can do this.",
    )
    assert made(admin, keepDocumentsYears=0) == (422, "keepDocumentsYears", "years-invalid", YEARS)
    assert new(admin, "Kept five", keepDocumentsYears=5)["keepDocumentsYears"] == 5


@pytest.mark.parametrize("years,ok", [(0, False), (1, True), (100, True), (101, False)])
def test_how_long_documents_are_kept_is_from_1_to_100_years(people, years, ok):
    admin = people["admin"]
    cat = new(admin, f"Kept {years}")
    r = change(admin, "Cat", cat, keepDocumentsYears=years)
    if ok:
        assert saved(r)["keepDocumentsYears"] == years
        # Emptied again: for ever, or as its parent says.
        assert (
            saved(change(admin, "Cat", row(admin, cat["id"]), keepDocumentsYears=None))[
                "keepDocumentsYears"
            ]
            is None
        )
    else:
        assert answer(r) == (422, "keepDocumentsYears", "years-invalid", YEARS)


def test_what_a_change_refused_says(people):
    admin, jane, john = people["admin"], people["jane"], people["john"]
    have = rows(admin)
    mine = new(jane, "Mine")
    _use(people, mine["id"])
    cases = [
        (
            john,
            have["Entertainment"],
            {"kind": "income"},
            (
                403,
                "kind",
                "admins-only-shipped",
                "Only admins change a shipped category's parent, kind or tax tag.",
            ),
        ),
        (
            john,
            row(john, mine["id"]),
            {"taxTag": "medical"},
            (
                403,
                "taxTag",
                "admins-only-others",
                "Only admins change another user's category's parent, kind or tax tag.",
            ),
        ),
        (
            jane,
            row(jane, mine["id"]),
            {"parentId": have["Food"]["id"]},
            (
                403,
                "parentId",
                "admins-only-in-use",
                "Only admins change a category's parent, kind or tax tag once it is in use.",
            ),
        ),
        (
            admin,
            have["Gifts"],
            {"kind": "income"},
            (
                422,
                "kind",
                "category-kept",
                "Cannot change this category's kind: a gift plan's spending is counted in it, "
                "so its kind is kept.",
            ),
        ),
        (
            admin,
            have["Food"],
            {"parentId": have["Health"]["id"]},
            (
                422,
                "parentId",
                "parent-has-children",
                "Must stay at the top: it has categories of its own, and categories have two "
                "levels.",
            ),
        ),
        (
            admin,
            have["Travel"],
            {"taxTag": "hobby"},
            (422, "taxTag", "tax-tag-invalid", "Must be one of the tax tags, or none."),
        ),
        (
            admin,
            have["Travel"],
            {"keepDocumentsYears": 0},
            (422, "keepDocumentsYears", "years-invalid", YEARS),
        ),
        (admin, have["Travel"], {"name": "food"}, (422, "name", "category-name-taken", TOP_TAKEN)),
    ]
    for c, cat, fields, want in cases:
        assert answer(change(c, "Cat", cat, **fields)) == want, fields


def test_what_a_delete_refused_says(people):
    admin, jane, john = people["admin"], people["jane"], people["john"]
    have = rows(admin)
    used = new(jane, "Used")
    _use(people, used["id"])
    mine = new(jane, "Spare")
    cases = [
        (
            admin,
            have["Gifts"],
            (
                422,
                None,
                "category-kept-delete",
                "Cannot delete this category: a gift plan's spending is counted in it, so it is "
                "kept.",
            ),
        ),
        (
            admin,
            row(admin, used["id"]),
            (
                422,
                None,
                "category-in-use",
                (
                    "Cannot delete this category: it is in use (1 use you cannot see). An "
                    "admin can merge it into another category."
                ),
            ),
        ),
        (
            jane,
            have["Travel"],
            (403, None, "admins-only-delete", "Only admins delete a shipped category."),
        ),
        (
            john,
            row(john, mine["id"]),
            (403, None, "admins-only-delete", "Only admins delete another user's category."),
        ),
    ]
    for c, cat, want in cases:
        assert answer(remove(c, "Cat", cat)) == want, cat["path"]


def test_a_deleted_category_is_not_found_and_its_name_is_free_again(people, server):
    jane = people["jane"]
    gone = new(jane, "Gone soon")
    saved(remove(jane, "Cat", gone))
    with server.db.read(unscoped="test") as s:
        got = s.get(Category, gone["id"])
        assert got.deleted and got.deletedById == got.createdById  # Jane, who deleted it
    for r in (change(jane, "Cat", gone, name="Back"), remove(jane, "Cat", gone)):
        assert answer(r) == (404, None, "not-found", "Not found")
    assert new(jane, "Gone soon")["id"] != gone["id"]


def test_a_row_names_its_maker_and_the_save_answers_with_the_row(people):
    admin, jane = people["admin"], people["jane"]
    mine = new(jane, "Named")
    assert row(admin, mine["id"])["createdByName"] == "Jane"
    # A shipped one is System's (S10.1.10).
    assert rows(admin)["Food"]["createdByName"] == "System" and rows(admin)["Food"]["shipped"]
    _use(people, mine["id"])
    renamed = saved(change(admin, "Cat", row(admin, mine["id"]), name="Named again"))
    assert renamed["inUse"] is True and renamed["createdByName"] == "Jane"
    assert saved(change(admin, "Cat", rows(admin)["Travel"], name="Trips"))["inUse"] is False


def test_each_change_names_its_category_and_tells_every_page(people, server, monkeypatch):
    admin, jane = people["admin"], people["jane"]
    told = []
    monkeypatch.setattr(server.events, "publish", lambda kind, data=None, **kw: told.append(kind))
    pets = new(jane, "Pets")
    vet = new(jane, "Vet", parentId=pets["id"])
    vet = saved(change(jane, "Cat", vet, parentId=rows(jane)["Health"]["id"]))
    vet = saved(change(admin, "Cat", vet, keepDocumentsYears=7))
    saved(change(admin, "Cat", row(admin, vet["id"]), keepDocumentsYears=3))
    saved(change(admin, "Cat", row(admin, vet["id"]), keepDocumentsYears=1))
    saved(change(jane, "Cat", row(jane, pets["id"]), taxTag="medical"))
    saved(change(jane, "Cat", row(jane, pets["id"]), taxTag=None))
    assert told.count("category") == 8
    items = admin.get("/ui/api/activity").json()["items"]
    cats = [a for a in items if a["kind"].startswith("category.")]
    assert {a["subjectKind"] for a in cats} == {"category"}
    assert {a["subjectId"] for a in cats} == {pets["id"], vet["id"]}
    texts = [a["text"] for a in cats]
    assert "Jane moved the category Vet from Pets to Health" in texts
    assert (
        "Ada Admin set how long Health › Vet's documents are kept to 1 year (it was 3 years)"
        in texts
    )
    assert "Jane changed Pets's tax tag from medical to none" in texts
    assert "Jane changed Pets's tax tag from none to medical" in texts
    assert (
        "Ada Admin set how long Health › Vet's documents are kept to 3 years (it was 7 years)"
        in texts
    )
    assert (
        "Ada Admin set how long Health › Vet's documents are kept to 7 years"
        " (it was its parent's, or for ever)" in texts
    )


def test_two_new_categories_naming_each_other_are_refused_not_lost(people):
    """The save puts a create another names first; two that name each other can't both go
    first, and are refused as any parent that isn't there yet is."""
    from edits import new_id

    jane = people["jane"]
    a, b = new_id("Cat"), new_id("Cat")
    ops = [
        {
            "op": "create",
            "entity": "Cat",
            "id": a,
            "fields": {
                "name": "A",
                "kind": "expense",
                "parentId": b,
                "taxTag": None,
                "keepDocumentsYears": None,
            },
        },
        {
            "op": "create",
            "entity": "Cat",
            "id": b,
            "fields": {
                "name": "B",
                "kind": "expense",
                "parentId": a,
                "taxTag": None,
                "keepDocumentsYears": None,
            },
        },
    ]
    r = jane.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 422, r.text
    assert {e["code"] for e in r.json()["errors"]} == {"parent-not-top"}


def test_a_save_that_changes_nothing_records_nothing(people, server):
    from moolakata.categories import used

    jane = people["jane"]
    pets = new(jane, "Pets")
    before = len(jane.get("/ui/api/activity").json()["items"])
    assert saved(change(jane, "Cat", pets, name="Pets"))["version"] == pets["version"]
    assert len(jane.get("/ui/api/activity").json()["items"]) == before
    with server.db.read(unscoped="test") as s:
        assert used(s, []) == set()


# ---------- its uses (S12.2.6, S12.17.6) ----------


def uses(c, cat_id: str) -> dict:
    r = c.get(f"/ui/api/categories/{cat_id}/uses")
    assert r.status_code == 200, r.text
    return r.json()


KIND = {
    "transaction": "transactions",
    "split": "transactions",
    "rule": "rules",
    "plan line": "planLines",
    "move": "moves",
    "loan": "loans",
    "loan part": "loans",
    "child": "categories",
}
# Who else sees each kind of use, as made in an account or budget of the maker's own: a child
# category is the household's; the rest are the maker's until shared (S10.3).
EVERYONE_SEES = {"child"}


def _listed(u: dict, kind: str) -> int:
    v = u[KIND[kind]]
    return v if kind in ("transaction", "split") else len(v)


@pytest.mark.parametrize("how", USES)
def test_each_use_is_listed_for_its_maker_and_counted_for_others(people, how):
    jane, john = people["jane"], people["john"]
    mine = new(jane, "Hobbies")
    empty = uses(jane, mine["id"])
    assert empty == {
        "gone": False,
        "seen": 0,
        "unseen": 0,
        "transactions": 0,
        "rules": [],
        "planLines": [],
        "moves": [],
        "loans": [],
        "categories": [],
    }
    _put_to_use(jane, mine["id"], how)
    u = uses(jane, mine["id"])
    assert (u["seen"], u["unseen"], _listed(u, how)) == (1, 0, 1)
    assert all(_listed(u, k) == 0 for k in USES if KIND[k] != KIND[how])
    other = uses(john, mine["id"])
    if how in EVERYONE_SEES:
        assert (other["seen"], other["unseen"], _listed(other, how)) == (1, 0, 1)
    else:
        assert (other["seen"], other["unseen"], _listed(other, how)) == (0, 1, 0)


def test_what_each_use_says(people):
    jane = people["jane"]
    pets = new(jane, "Pets")
    for how in USES:
        _put_to_use(jane, pets["id"], how)
    u = uses(jane, pets["id"])
    assert (u["seen"], u["unseen"], u["transactions"]) == (8, 0, 2)
    assert u["rules"] == [{"id": u["rules"][0]["id"], "payeeMatch": "toys", "position": 0}]
    assert [(x["budgetName"], x["month"]) for x in u["planLines"]] == [
        ("B plan line", "2026-10-01")
    ]
    assert [(x["budgetName"], x["month"]) for x in u["moves"]] == [("B move", "2026-10-01")]
    assert sorted(x["name"] for x in u["loans"]) == ["Car loan", "Van loan"]
    assert [x["name"] for x in u["categories"]] == ["Inside"]
    budgets = {b["name"]: b["id"] for b in jane.get("/ui/api/budgets").json()["items"]}
    assert u["planLines"][0]["budgetId"] == budgets["B plan line"]
    assert u["moves"][0]["budgetId"] == budgets["B move"]


def test_a_transaction_counts_once_whatever_its_parts(people):
    jane = people["jane"]
    pets = new(jane, "Pets")
    acct = new_account(jane)
    split = [
        {"categoryId": pets["id"], "amount": "-2.00"},
        {"categoryId": pets["id"], "amount": "-3.00"},
    ]
    add(jane, acct["id"], "-5.00", splits=split)
    add(jane, acct["id"], "-4.00", categoryId=pets["id"])
    u = uses(jane, pets["id"])
    assert (u["transactions"], u["seen"]) == (2, 2)
    # As the Transactions page filtered to it counts them.
    listed = jane.get(
        "/ui/api/transactions", params={"filter": json.dumps({"category": {"$in": [pets["id"]]}})}
    ).json()
    assert listed["total"] == 2


def test_a_shared_account_shows_its_uses(people):
    from edits import share

    jane, john = people["jane"], people["john"]
    pets = new(jane, "Pets")
    acct = new_account(jane)
    for amount in ("-1.00", "-2.00", "-3.00"):
        add(jane, acct["id"], amount, categoryId=pets["id"])
    hidden = new_account(jane, name="Mine alone", mask="4242")
    add(jane, hidden["id"], "-9.00", categoryId=pets["id"])
    assert (uses(john, pets["id"])["seen"], uses(john, pets["id"])["unseen"]) == (0, 4)
    share(jane, "account", acct["id"], users={people["ids"]["john"]: "read"})
    u = uses(john, pets["id"])
    assert (u["seen"], u["unseen"], u["transactions"]) == (3, 1, 3)


def test_deleted_uses_count_for_nothing(people):
    jane = people["jane"]
    pets = new(jane, "Pets")
    acct = new_account(jane)
    whole = add(jane, acct["id"], "-4.00", categoryId=pets["id"])
    parts = [{"categoryId": pets["id"], "amount": "-2.00"}, {"categoryId": None, "amount": "-3.00"}]
    split = add(jane, acct["id"], "-5.00", splits=parts)
    assert uses(jane, pets["id"])["seen"] == 2
    for t in (whole, split):
        saved(remove(jane, "Txn", t))
    # A deleted transaction's parts name nothing either: the category may go.
    u = uses(jane, pets["id"])
    assert (u["seen"], u["unseen"], u["transactions"]) == (0, 0, 0)
    assert not row(jane, pets["id"])["inUse"]


def test_the_uses_of_no_category(people):
    jane = people["jane"]
    assert jane.get("/ui/api/categories/Cat_nothing/uses").status_code == 404
    gone = new(jane, "Gone")
    assert remove(jane, "Cat", row(jane, gone["id"])).status_code == 200
    # One deleted says so, for a tour open on it.
    assert uses(jane, gone["id"]) == {
        "gone": True,
        "seen": 0,
        "unseen": 0,
        "transactions": 0,
        "rules": [],
        "planLines": [],
        "moves": [],
        "loans": [],
        "categories": [],
    }


@pytest.mark.parametrize(
    "seen,unseen,words",
    [
        (1, 0, "1 use you can see"),
        (2, 0, "2 uses you can see"),
        (0, 1, "1 use you cannot see"),
        (0, 3, "3 uses you cannot see"),
        (1, 1, "1 use you can see, and 1 you cannot"),
        (47, 22, "47 uses you can see, and 22 you cannot"),
    ],
)
def test_how_uses_are_counted_in_words(seen, unseen, words):
    from moolakata.ui.categories import uses_words

    assert uses_words(seen, unseen) == words


def test_a_refused_delete_counts_both(people):
    jane, john = people["jane"], people["john"]
    pets = new(jane, "Pets")
    _put_to_use(jane, pets["id"], "transaction")
    new(john, "Inside", parentId=pets["id"])
    r = remove(people["admin"], "Cat", row(people["admin"], pets["id"]))
    assert r.json()["errors"][0]["message"] == (
        "Cannot delete this category: it is in use (1 use you can see, and 1 you cannot)."
        " An admin can merge it into another category."
    )
    r = remove(john, "Cat", row(john, pets["id"]))
    assert r.json()["errors"][0]["message"].startswith(
        "Cannot delete this category: it is in use (1 use you can see, and 1"
    )


def test_a_save_tells_the_savers_own_pages(people, server, monkeypatch):
    """S12.6: a save, a bulk categorize and rules applied each tell the pages of the user who
    made them, so a tour's counts follow (S12.17.4); nothing at all, or nothing changed, tells
    no one."""
    jane = people["jane"]
    told = []
    monkeypatch.setattr(
        server.events,
        "publish",
        lambda kind, data=None, users=None, **kw: (
            kind in NUDGES or told.append((kind, data, users))
        ),
    )
    me = [people["ids"]["jane"]]
    acct = new_account(jane)
    t = add(jane, acct["id"], "-3.00", payee="Toy shop")
    assert ("saved", None, me) in told
    told.clear()
    pets = new(jane, "Pets")
    told.clear()
    r = jane.post(
        "/ui/api/transactions/categorize", json={"ids": [t["id"]], "categoryId": pets["id"]}
    )
    assert r.json() == {"changed": 1} and told == [("saved", None, me)]
    told.clear()
    jane.post("/ui/api/transactions/categorize", json={"ids": [t["id"]], "categoryId": pets["id"]})
    assert told == [], "nothing changed"
    make(jane, "Rule", payeeMatch="toy", categoryId=pets["id"])
    add(jane, acct["id"], "-4.00", payee="Toy barn")
    told.clear()
    assert jane.post("/ui/api/rules/apply", json={}).json() == {"changed": 1}
    assert told == [("saved", None, me)]
    told.clear()
    assert jane.post("/ui/api/rules/apply", json={}).json() == {"changed": 0}
    assert told == []
    r = jane.post("/ui/api/save", json={"ops": [], "confirm": []})
    assert r.status_code == 200 and told == []


def test_a_categorys_uses_are_its_own_live_ones_in_order(people):
    """Only what names this category, not another's; nothing deleted (a rule, a plan line, a
    move, a loan, a part taken out of a live transaction); each kind in its order: rules as the
    list, plan lines and moves by budget then month, categories by name in any case."""
    from edits import terms
    from test_budgets import save_plan

    jane = people["jane"]
    mine, other = new(jane, "Mine"), new(jane, "Other")
    acct = new_account(jane)
    # Transactions: its own, one through a part, and another category's of each sort.
    add(jane, acct["id"], "-1.00", categoryId=mine["id"])
    add(jane, acct["id"], "-2.00", categoryId=other["id"])
    parts = [
        {"categoryId": other["id"], "amount": "-1.00"},
        {"categoryId": None, "amount": "-1.00"},
    ]
    add(jane, acct["id"], "-2.00", splits=parts)
    gone_part = add(
        jane,
        acct["id"],
        "-3.00",
        splits=[
            {"categoryId": mine["id"], "amount": "-1.00"},
            {"categoryId": None, "amount": "-2.00"},
        ],
    )
    live = jane.get(f"/ui/api/transactions/{gone_part['id']}").json()
    part = next(x for x in live["splits"] if x["categoryId"] == mine["id"])
    saved(change(jane, "Split", part, categoryId=other["id"]))
    # A part deleted from a live transaction, the rest made to add up in the same save.
    three = add(
        jane,
        acct["id"],
        "-3.00",
        splits=[
            {"categoryId": mine["id"], "amount": "-1.00"},
            {"categoryId": None, "amount": "-1.00"},
            {"categoryId": None, "amount": "-1.00"},
        ],
    )
    have_parts = jane.get(f"/ui/api/transactions/{three['id']}").json()["splits"]
    cut = next(x for x in have_parts if x["categoryId"] == mine["id"])
    grow = next(x for x in have_parts if x["categoryId"] is None)
    r = jane.post(
        "/ui/api/save",
        json={
            "ops": [
                {"op": "delete", "entity": "Split", "id": cut["id"], "version": cut["version"]},
                {
                    "op": "update",
                    "entity": "Split",
                    "id": grow["id"],
                    "version": grow["version"],
                    "fields": {"amount": "-2.00"},
                },
            ]
        },
    )
    assert r.status_code == 200, r.text
    # Rules: two of its own, out of the order they were made in once moved; one deleted; one
    # of another category.
    first = make(jane, "Rule", payeeMatch="zzz", categoryId=mine["id"]).json()
    second = make(jane, "Rule", payeeMatch="aaa", categoryId=mine["id"]).json()
    make(jane, "Rule", payeeMatch="other", categoryId=other["id"]).json()
    dropped = make(jane, "Rule", payeeMatch="dropped", categoryId=mine["id"]).json()
    saved(remove(jane, "Rule", dropped))
    have = {r["id"]: r for r in jane.get("/ui/api/rules").json()["items"]}
    saved(change(jane, "Rule", have[second["id"]], position=0))
    # Plan lines and moves in two budgets, the later budget's earlier, each month made late.
    b1 = make(jane, "Bdgt", name="B one", accountIds=[acct["id"]], method="envelope").json()
    b2 = make(jane, "Bdgt", name="B two", accountIds=[acct["id"]], method="envelope").json()
    line = lambda c: {"categoryId": c, "amount": "5.00"}  # noqa: E731
    for b, months in ((b1, ("2026-09-01", "2026-07-01")), (b2, ("2026-05-01",))):
        for m in months:
            assert save_plan(jane, b, m, [line(mine["id"]), line(other["id"])]).status_code == 200
    assert save_plan(jane, b2, "2026-06-01", [line(other["id"])]).status_code == 200
    # Taken out from April, then planned again from April: the line taking it out is deleted.
    b3 = make(jane, "Bdgt", name="B three", accountIds=[acct["id"]], method="envelope").json()
    for month, cat in (("2026-03-01", mine), ("2026-04-01", other), ("2026-04-01", mine)):
        r = save_plan(jane, b3, month, [line(cat["id"])])
        assert r.status_code == 200, r.text
    food = rows(jane)["Food"]["id"]
    move = lambda b, m, a, z: make(  # noqa: E731
        jane, "BdgMv", budgetId=b["id"], month=m, fromCategoryId=a, toCategoryId=z, amount="1.00"
    ).json()
    move(b1, "2026-09-01", food, mine["id"])
    move(b1, "2026-07-01", mine["id"], food)
    move(b2, "2026-05-01", food, other["id"])
    move(b2, "2026-03-01", mine["id"], food)  # the later budget's, an earlier month
    gone = move(b2, "2026-04-01", food, mine["id"])
    saved(remove(jane, "BdgMv", gone))
    # Loans: one counting in it, one in another, one whose terms went.
    for name, cat in (("Loan mine", mine), ("Loan other", other), ("Loan gone", mine)):
        loan = new_account(jane, name=name, type="auto-loan", mask="7777")
        made_terms = terms(
            jane,
            loan["id"],
            principal="9000.00",
            rate="5",
            termMonths=48,
            startDate="2026-11-01",
            budgetCounting="whole",
            budgetCategoryId=cat["id"],
        )
        assert made_terms.status_code == 200, made_terms.text
        if name == "Loan gone":  # its terms go with its account
            saved(remove(jane, "Acct", jane.get(f"/ui/api/accounts/{loan['id']}").json()))
    # Categories under it, named in either case.
    for name in ("beta", "Alpha", "a_b", "aZ"):
        new(jane, name, parentId=mine["id"])
    new(jane, "Elsewhere", parentId=other["id"])

    u = uses(jane, mine["id"])
    assert u["transactions"] == 1
    assert [r["payeeMatch"] for r in u["rules"]] == ["aaa", "zzz"]
    assert [r["position"] for r in u["rules"]] == sorted(r["position"] for r in u["rules"])
    assert [(x["budgetName"], x["month"]) for x in u["planLines"]] == [
        ("B one", "2026-07-01"),
        ("B one", "2026-09-01"),
        ("B two", "2026-05-01"),
        ("B two", "2026-06-01"),  # where the plan takes it out: a line that names it too
        ("B three", "2026-03-01"),
        ("B three", "2026-04-01"),
    ]
    assert [(x["budgetName"], x["month"]) for x in u["moves"]] == [
        ("B one", "2026-07-01"),
        ("B one", "2026-09-01"),
        ("B two", "2026-03-01"),
    ]
    assert [x["name"] for x in u["loans"]] == ["Loan mine"]
    assert [x["name"] for x in u["categories"]] == ["a_b", "Alpha", "aZ", "beta"]
    # A deleted account's loan names nothing: a deleted account can't come back on its own.
    assert u["seen"] == 1 + 2 + 6 + 3 + 1 + 4 and u["unseen"] == 0
    assert first["id"] in {r["id"] for r in u["rules"]}


def test_a_deleted_move_leaves_its_category_unused(people):
    """`used` reads moves as the count does: a deleted one names nothing."""
    jane = people["jane"]
    spare = new(jane, "Spare")
    acct = new_account(jane)
    b = make(jane, "Bdgt", name="B", accountIds=[acct["id"]], method="envelope").json()
    food = rows(jane)["Food"]["id"]
    for a, z in ((spare["id"], food), (food, spare["id"])):
        m = make(
            jane,
            "BdgMv",
            budgetId=b["id"],
            month="2026-10-01",
            fromCategoryId=a,
            toCategoryId=z,
            amount="1.00",
        ).json()
        assert row(jane, spare["id"])["inUse"]
        saved(remove(jane, "BdgMv", m))
        assert not row(jane, spare["id"])["inUse"]


def test_what_a_deleted_account_or_budget_held_names_nothing(people):
    """A deleted account's transactions and their parts, and a deleted budget's plan lines and
    moves, count for nothing, seen or unseen, and leave the category free to delete: they are
    deleted with what they belong to (schema.md §4.2)."""
    from test_budgets import save_plan

    jane = people["jane"]
    pets = new(jane, "Pets")
    acct = new_account(jane, name="Closed for good", mask="1212")
    add(jane, acct["id"], "-1.00", categoryId=pets["id"])
    parts = [{"categoryId": pets["id"], "amount": "-1.00"}, {"categoryId": None, "amount": "-1.00"}]
    add(jane, acct["id"], "-2.00", splits=parts)
    keep = new_account(jane, name="Kept", mask="3434")
    b = make(jane, "Bdgt", name="Gone budget", accountIds=[keep["id"]], method="envelope").json()
    assert (
        save_plan(jane, b, "2026-10-01", [{"categoryId": pets["id"], "amount": "5.00"}]).status_code
        == 200
    )
    food = rows(jane)["Food"]["id"]
    make(jane, "BdgMv", budgetId=b["id"], month="2026-10-01", fromCategoryId=food,
         toCategoryId=pets["id"], amount="1.00")  # fmt: skip
    u = uses(jane, pets["id"])
    assert (u["seen"], u["transactions"], len(u["planLines"]), len(u["moves"])) == (4, 2, 1, 1)
    saved(remove(jane, "Acct", jane.get(f"/ui/api/accounts/{acct['id']}").json()))
    saved(remove(jane, "Bdgt", jane.get(f"/ui/api/budgets/{b['id']}").json()))
    for who in ("jane", "john"):
        u = uses(people[who], pets["id"])
        assert (u["seen"], u["unseen"]) == (0, 0), who
    assert not row(jane, pets["id"])["inUse"]
    assert remove(jane, "Cat", row(jane, pets["id"])).status_code == 200


def test_only_a_transaction_of_no_transfer_or_trade_needs_a_category(unscoped):
    """S7.3.1: a transaction with no category still needs one, unless it is a matched
    transfer or an investment trade, which never do."""
    from decimal import Decimal

    from test_budgets import _figures_world, _txn

    from moolakata.categories import needs_category
    from moolakata.store.entities.accounts import Instrument, Transaction

    s, owner = unscoped
    w = _figures_world(s, owner)
    plain = _txn(s, w, "-1")
    moved = _txn(s, w, "-2", to=w.Savings)
    fund = Instrument(id=ids.new_id("Instr"), symbol="VTI", instrumentClass="etf")
    s.add(fund)
    s.flush()
    trade = Transaction(createdById=SYSTEM,
                        id=ids.new_id("Txn"), accountId=w.Checking, date=moved.date, kind="buy",
                        amount=Decimal("-300"), instrumentId=fund.id,
                        quantity=Decimal("1"))  # fmt: skip
    s.add(trade)
    s.flush()
    asked = s.scalars(
        select(Transaction.id).where(Transaction.accountId == w.Checking, needs_category())
    )
    assert set(asked) == {plain.id}


def test_a_new_loans_parts_start_in_the_live_shipped_categories_only(unscoped):
    """S1.9.7.1: a new loan's split parts start in the shipped categories, each by its key;
    a shipped category deleted (which the app never does: made so by hand here) names none."""
    from moolakata.categories import loan_parts

    s, _ = unscoped
    shipped = {
        c.builtIn: c for c in s.scalars(select(Category).where(Category.builtIn.like("loans.%")))
    }
    shipped["loans.pmi"].mark_deleted(SYSTEM)
    s.flush()
    assert loan_parts(s) == {
        "interestCategoryId": shipped["loans.interest"].id,
        "escrowCategoryId": shipped["loans.escrow"].id,
        "pmiCategoryId": None,
        "feesCategoryId": shipped["loans.fees"].id,
        "principalCategoryId": shipped["loans.principal"].id,
    }
