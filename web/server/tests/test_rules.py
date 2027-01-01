"""Categorization and payee rules (requirements S2.7)."""

import datetime as dt
import io
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from edits import change, make, new_id, remove, saved, tag
from PIL import Image
from sqlalchemy import false, select
from sqlalchemy import text as sql
from test_accounts import FIX, add, new_account, upload
from test_documents import upload as upload_document

from moolakata import words as table
from moolakata.ids import SYSTEM
from moolakata.ledger import rules as match


def cats(c) -> dict[str, str]:
    return {x["path"]: x["id"] for x in c.get("/ui/api/categories").json()["items"]}


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


# ---- matching ----


def m(**kw):
    rule = type(
        "R", (), {"amountMin": None, "amountMax": None, "direction": "any", "accountId": None} | kw
    )
    return match.matcher(rule)


def test_text_matches_anywhere_case_aside_and_re_by_its_pattern():
    assert match.matches(m(payeeMatch="whole foods"), "WHOLE FOODS #123", D("-40"), "A")
    assert not match.matches(m(payeeMatch="whole foods"), "WHOLEFOODS", D("-40"), "A")
    assert match.matches(m(payeeMatch="re:^amzn"), "AMZN Mktp US", D("-12"), "A")
    assert not match.matches(m(payeeMatch="re:^amzn"), "PAYPAL *AMZN", D("-12"), "A")


def test_amount_direction_and_account_narrow_a_rule():
    r = m(payeeMatch="sq *", amountMax=D(20), direction="out", accountId="A")
    assert match.matches(r, "SQ *BLUE BOTTLE", D("-5.75"), "A")
    assert not match.matches(r, "SQ *BLUE BOTTLE", D("-25.00"), "A")  # over the range
    assert not match.matches(r, "SQ *BLUE BOTTLE", D("5.75"), "A")  # money in
    assert not match.matches(r, "SQ *BLUE BOTTLE", D("-5.75"), "B")  # another account


@pytest.mark.parametrize("bad", ["", "re:", "re:(unclosed", "re:a{2,1}", "re:a++", "x" * 201])
def test_patterns_that_cant_be_kept_are_refused(bad):
    with pytest.raises(match.Invalid):
        match.compile_pattern(bad)


NO_BACKTRACKING = "pattern-no-lookaround"
NO_ATOMIC = "pattern-no-atomic"
FLAGS = "pattern-flags-unsupported"


@pytest.mark.parametrize(
    ("pattern", "code"),
    [
        # Every form of Python's syntax that RE2 hasn't: look-arounds,
        (r"re:(?=AMZN)", NO_BACKTRACKING),
        (r"re:(?!AMZN)", NO_BACKTRACKING),
        (r"re:(?<=SQ )x", NO_BACKTRACKING),
        (r"re:(?<!SQ )x", NO_BACKTRACKING),
        # back-references, by number and by name, in each spelling,
        (r"re:(a)\1", NO_BACKTRACKING),
        (r"re:(a)(b)(c)(d)(e)(f)(g)(h)(i)\9", NO_BACKTRACKING),
        (r"re:(a)\g<1>", NO_BACKTRACKING),
        (r"re:(?P<n>a)(?P=n)", NO_BACKTRACKING),
        (r"re:(?<n>a)\k<n>", NO_BACKTRACKING),
        # atomic groups, possessive repeats and conditionals,
        (r"re:(?>a+)b", NO_ATOMIC),
        (r"re:a++", NO_ATOMIC),
        (r"re:a*+", NO_ATOMIC),
        (r"re:a?+", NO_ATOMIC),
        (r"re:a{2}+", NO_ATOMIC),
        (r"re:(a)?(?(1)b|c)", NO_ATOMIC),
        # and the inline flags RE2 hasn't.
        (r"re:(?x) a", FLAGS),
        (r"re:(?a)a", FLAGS),
        (r"re:(?L)a", FLAGS),
        (r"re:(?u)a", FLAGS),
        (r"re:(?-x)a", FLAGS),
    ],
)
def test_what_python_has_and_re2_hasnt_is_refused_by_a_code_of_its_own(pattern, code):
    """RE2's syntax (S2.7.1): what Python's has and RE2's hasn't is named by its code."""
    with pytest.raises(match.Invalid) as e:
        match.compile_pattern(pattern)
    assert (e.value.code, e.value.values) == (code, {})


def test_any_other_refusal_gives_re2s_reason():
    with pytest.raises(match.Invalid) as e:
        match.compile_pattern("re:(")
    assert (e.value.code, e.value.values) == ("pattern-invalid", {"why": "missing ): ("})


@pytest.mark.parametrize(
    ("pattern", "payee", "hit"),
    [
        (r"re:^whole ?foods", "WHOLE FOODS #12", True),
        (r"re:[[:digit:]]{4}$", "CHECK 1042", True),
        (r"re:\bfuel\b", "KROGER FUEL #3", True),
        (r"re:\bfuel\b", "KROGERFUELS", False),
        (r"re:(?P<store>kroger|aldi) #\d+", "ALDI #77", True),
        (r"re:^(sq|tst)\s*\*", "TST* BLUE BOTTLE", True),
        (r"re:café$", "CAFÉ", True),  # case aside beyond ASCII too
        (r"re:\z", "anything", True),
        # RE2's own inline flags: (?i) changes nothing; (?-i) turns case on, as the user asks.
        (r"re:(?i)amzn", "AMZN MKTP", True),
        (r"re:(?-i)AMZN", "amzn mktp", False),
        (r"re:(?-i)AMZN", "AMZN MKTP", True),
        (r"re:(?-i:AMZN) mktp", "AMZN MKTP", True),
        (r"re:(?s)a.b", "A\nB", True),
        # \10 is no back-reference in RE2: it is the character with octal code 10.
        (r"re:(a)\10", "A\x08", True),
        (r"re:(a)\10", "AA", False),
    ],
)
def test_re2_patterns_match_as_written(pattern, payee, hit):
    assert match.matches(m(payeeMatch=pattern), payee, D("-1"), "A") is hit


@pytest.mark.parametrize(
    "pattern", [r"re:((a+))+$", r"re:(?:(a+))+$", r"re:((ab)+)+$", r"re:(a|aa)+$", "re:a.*a.*a.*b"]
)
def test_no_pattern_holds_the_server(pattern):
    """Each of these backtracked for ever in Python's re on a payee that nearly matches; RE2 reads
    the 500 characters once. The bound is generous: a backtracking engine takes days here, RE2
    microseconds."""
    import time

    r = m(payeeMatch=pattern)
    t = time.perf_counter()
    for payee in ("a" * 600 + "!", "ab" * 300 + "!", "a" * 499 + "c"):
        match.matches(r, payee, D("-1"), "A")
    assert time.perf_counter() - t < 2.0


# ---- through the API ----


def test_rules_are_kept_in_order_and_first_match_wins(jane):
    c = cats(jane)
    r = make(jane, "Rule", payeeMatch="re:(?=a)", categoryId=c["Food › Groceries"])
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "payeeMatch"
    assert r.json()["errors"][0]["message"] == table.text("pattern-no-lookaround")
    r = make(jane, "Rule", payeeMatch="kroger")
    assert r.json()["errors"][0]["code"] == "rule-action-missing"
    make(jane, "Rule", payeeMatch="kroger", categoryId=c["Food › Groceries"])
    r = make(
        jane, "Rule", payeeMatch="re:^KROGER #1", categoryId=c["Food › Dining out"], payee="Kroger"
    )
    assert r.status_code == 200, r.text
    first, second = jane.get("/ui/api/rules").json()["items"]
    assert (first["position"], second["position"]) == (0, 1)
    # Moved up, through the save: the other closes up behind it.
    assert saved(change(jane, "Rule", second, position=0))["position"] == 0
    assert [x["id"] for x in jane.get("/ui/api/rules").json()["items"]] == [
        second["id"],
        first["id"],
    ]
    a = new_account(jane)
    job = upload(jane, a["id"], "bank.ofx", (FIX / "bank.ofx").read_bytes())
    assert job["result"]["categorized"] == 1, job
    items = jane.get("/ui/api/transactions", params={"account": a["id"]}).json()["items"]
    kroger = next(t for t in items if t["payeeRaw"] == "KROGER #123")
    assert kroger["categoryId"] == c["Food › Dining out"] and kroger["payee"] == "Kroger"
    feed = jane.get("/ui/api/activity").json()["items"]
    assert any("reordered their categorization rules" in x["text"] for x in feed)


def test_applied_on_demand_to_the_uncategorized_only(jane):
    c = cats(jane)
    a = new_account(jane)
    add(jane, a["id"], "-42.00", "2026-10-01", payee="WHOLE FOODS #77")
    add(
        jane,
        a["id"],
        "-18.00",
        "2026-10-02",
        payee="WHOLE FOODS #77",
        categoryId=c["Food › Dining out"],
    )
    r = make(
        jane, "Rule", payeeMatch="whole foods", categoryId=c["Food › Groceries"], tags=["Food"]
    )
    assert r.status_code == 200, r.text
    assert jane.get("/ui/api/rules").json()["uncategorized"] == 1
    assert jane.post("/ui/api/rules/apply").json()["changed"] == 1
    items = jane.get("/ui/api/transactions", params={"account": a["id"]}).json()["items"]
    got = sorted((t["amount"], t["categoryId"], t["tags"]) for t in items)
    assert got == [
        ("-42.00", c["Food › Groceries"], ["food"]),
        ("-18.00", c["Food › Dining out"], []),
    ]
    assert jane.post("/ui/api/rules/apply").json()["changed"] == 0
    feed = jane.get("/ui/api/activity").json()["items"]
    assert any("rules set 1 transaction" in x["text"] for x in feed)


def test_a_rule_is_its_owners_alone_and_can_be_deleted(server, jane):
    make_user(server, "john")
    john = sign_in(server, "john")
    c = cats(jane)
    r = make(jane, "Rule", payeeMatch="acme", categoryId=c["Income › Salary"]).json()
    assert john.get("/ui/api/rules").json()["items"] == []
    assert remove(john, "Rule", r).status_code == 404
    assert remove(jane, "Rule", r).status_code == 200
    assert jane.get("/ui/api/rules").json()["items"] == []


def test_a_rule_changed_keeps_its_place_and_sets_what_it_says(server, jane):
    c = cats(jane)
    for payee in ("acme", "shop"):
        make(jane, "Rule", payeeMatch=payee, categoryId=c["Income › Salary"])
    first, second = jane.get("/ui/api/rules").json()["items"]
    work = tag(jane, "Work")
    r = change(jane, "Rule", first, payee="Acme Corp", tagIds={"add": [work], "remove": []})
    assert r.status_code == 200, r.text
    items = jane.get("/ui/api/rules").json()["items"]
    assert [x["id"] for x in items] == [first["id"], second["id"]]
    assert (items[0]["payee"], items[0]["tags"]) == ("Acme Corp", ["work"])
    r = change(jane, "Rule", items[1], categoryId=None)
    assert r.json()["errors"][0]["code"] == "rule-action-missing"


def test_a_documents_merchant_is_renamed_by_the_rules(server, jane):
    from moolakata.documents.reading import save_reading
    from moolakata.store.entities.documents import Document

    make(jane, "Rule", payeeMatch="re:blue ?bottle", payee="Blue Bottle")
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(buf, "PNG")
    rid = upload_document(jane, buf.getvalue()).json()["id"]
    with server.db.tx(unscoped="test") as s:
        save_reading(s, s.get(Document, rid), ["BLUEBOTTLE CAFE", "TOTAL 5.75"], "text", "test")
    assert jane.get(f"/ui/api/documents/{rid}").json()["payee"] == "Blue Bottle"


def test_user_text_reaches_a_regular_expression_only_through_a_rule():
    """Every case of one kind of bug: a pattern a user typed, run by a backtracking engine. Python's
    `re` is called only with patterns written in the code; the rest are named here with what they
    are built from, never a user's text. A user's pattern goes through `compile_pattern`."""
    import ast

    from moolakata import paths

    built = {
        "exactjson.py": "its own marker pattern, as bytes",
        "mcp.py": "the patterns its tools declare for their arguments",
        "middleware.py": "the API's route paths",
        "store/schema_check.py": "the words schema.md §11 names a column for",
    }
    calls = {"compile", "search", "match", "fullmatch", "sub", "subn", "split", "findall"}
    calls.add("finditer")
    # The repository's source, not the package imported: a mutation run imports its copy
    # (web/server/mutants/src), whose changed versions pass other arguments.
    root = paths.ROOT / "web/server/src/moolakata"
    found = set()
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "re"
                and node.func.attr in calls
            ):
                continue
            given = (k.value for k in node.keywords if k.arg == "pattern")
            arg = node.args[0] if node.args else next(given, None)
            if not isinstance(arg, ast.Constant):
                found.add(path.relative_to(root).as_posix())
    assert found == set(built)


@pytest.mark.parametrize(
    ("args", "code", "values"),
    [
        ((b"missing ): (",), "pattern-invalid", {"why": "missing ): ("}),
        (("as text",), "pattern-invalid", {"why": "as text"}),
        ((b"bad \xff byte",), "pattern-invalid", {"why": "bad � byte"}),
        ((), "pattern-invalid", {"why": ""}),
        ((b"invalid perl operator: (?<=",), "pattern-no-lookaround", {}),
        ((b"invalid escape sequence: \\9",), "pattern-no-lookaround", {}),
    ],
)
def test_re2s_reason_is_read_whatever_form_it_comes_in(args, code, values):
    """RE2 gives its reason as bytes; text, a byte that isn't UTF-8 and none at all read too."""
    import re2

    got = match._refusal(re2.error(*args))
    assert (got.code, got.values) == (code, values)


AMOUNT = table.text("amount-has-sign")


@pytest.mark.parametrize(
    ("fields", "refused"),
    [
        ({"payeeMatch": "re:(?=a)"},
         ("payeeMatch", "pattern-no-lookaround", table.text("pattern-no-lookaround"))),
        ({"direction": "sideways"},
         ("direction", "direction-invalid", table.text("direction-invalid"))),
        ({"amountMin": "-0.01"}, ("amountMin", "amount-has-sign", AMOUNT)),
        ({"amountMax": "-0.01"}, ("amountMax", "amount-has-sign", AMOUNT)),
        ({"amountMin": "10", "amountMax": "9.99"},
         ("amountMax", "range-invalid", table.text("range-invalid"))),
        ({"accountId": "theirs"},
         ("accountId", "account-not-changeable", table.text("account-not-changeable"))),
        ({"categoryId": "gone"}, ("categoryId", "category-unknown",
         table.text("category-unknown"))),
        ({"payee": "x" * 201}, ("payee", "payee-too-long", table.text("payee-too-long"))),
        ({"tags": 11}, ("tagIds", "tags-invalid", table.text("tags-invalid"))),
        ({"payee": "   ", "categoryId": None},
         ("categoryId", "rule-action-missing", table.text("rule-action-missing"))),
        # Each bound's own side is kept, and an account of the caller's own.
        ({"direction": "in"}, None),
        ({"amountMin": "0", "amountMax": "0"}, None),
        ({"payee": " " + "x" * 200 + " "}, None),
        ({"tags": 10}, None),
        ({"tags": 1, "categoryId": None}, None),
        ({"accountId": "mine"}, None),
    ],
)  # fmt: skip
def test_each_part_of_a_rule_is_refused_on_its_own_field(server, jane, fields, refused):
    """S2.7: what a rule matches and sets is checked field by field, each refusal saying what
    the field takes (R3.11)."""
    fields = {"payeeMatch": "acme", **fields}
    fields.setdefault("categoryId", cats(jane)["Food › Groceries"])
    if fields.get("accountId") == "theirs":
        make_user(server, "john")
        fields["accountId"] = new_account(sign_in(server, "john"), name="John's")["id"]
    if fields.get("accountId") == "mine":
        fields["accountId"] = new_account(jane, name="Mine")["id"]
    if fields.get("categoryId") == "gone":
        fields["categoryId"] = new_id("Cat")
    if "tags" in fields:
        fields["tagIds"] = [tag(jane, f"t{i}") for i in range(fields.pop("tags"))]
    r = make(jane, "Rule", **fields)
    if refused is None:
        assert r.status_code == 200, r.text
        return
    assert r.status_code == 422, r.text
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"], e["message"]) == refused


# ---- the list, its records and what each change leaves (S2.7) ----


def rule(c, **fields) -> dict:
    r = make(c, "Rule", **fields)
    assert r.status_code == 200, r.text
    return r.json()


def feed(c):
    me = c.get("/ui/api/session").json()["user"]["id"]
    items = c.get("/ui/api/activity").json()["items"]
    return me, [x for x in items if x["kind"].startswith("rule")]


def test_a_rule_lists_what_it_matches_and_sets_with_the_names_it_shows(server, jane):
    """S2.7: each rule as listed: its bounds, its account by name, its category by its path,
    what it renames to and its tags; a rule of none of these lists none, and a rule goes with
    the account it names."""
    c = cats(jane)
    a = new_account(jane, name="Joint")
    full = rule(
        jane,
        payeeMatch=" acme ",
        amountMin="5.00",
        amountMax="50.00",
        direction="out",
        accountId=a["id"],
        categoryId=c["Food › Groceries"],
        payee=" Acme ",
        tagIds=[tag(jane, "Work")],
    )
    bare = rule(jane, payeeMatch="shop", payee="Shop")
    got = {r["id"]: r for r in jane.get("/ui/api/rules").json()["items"]}
    f, b = got[full["id"]], got[bare["id"]]
    assert {
        k: f[k]
        for k in (
            "payeeMatch",
            "amountMin",
            "amountMax",
            "direction",
            "accountId",
            "accountName",
            "categoryId",
            "categoryPath",
            "categoryDeleted",
            "payee",
            "tags",
        )
    } == {
        "payeeMatch": "acme",
        "amountMin": "5.00",
        "amountMax": "50.00",
        "direction": "out",
        "accountId": a["id"],
        "accountName": "Joint",
        "categoryId": c["Food › Groceries"],
        "categoryPath": "Food › Groceries",
        "categoryDeleted": False,
        "payee": "Acme",
        "tags": ["work"],
    }
    assert (b["accountId"], b["accountName"]) == (None, None)
    assert (b["categoryId"], b["categoryPath"], b["categoryDeleted"]) == (None, None, False)
    assert (b["amountMin"], b["amountMax"], b["tags"]) == (None, None, [])
    saved(remove(jane, "Acct", jane.get(f"/ui/api/accounts/{a['id']}").json(), confirm=True))
    assert [r["id"] for r in jane.get("/ui/api/rules").json()["items"]] == [bare["id"]]


def test_each_change_to_a_rule_is_the_owners_activity_and_only_what_happened(server, jane):
    """S2.7, S12.11: made, moved, changed and deleted are each recorded once, by the owner,
    about themselves; a move alone is no change, and a change in place no move; applying
    says how many changed."""
    c = cats(jane)
    first = rule(jane, payeeMatch="acme", categoryId=c["Food › Groceries"])
    rule(jane, payeeMatch="shop", categoryId=c["Food › Groceries"])
    me, items = feed(jane)
    assert [x["kind"] for x in items] == ["rule.created", "rule.created"]
    assert {(x["actorId"], x["subjectKind"], x["subjectId"]) for x in items} == {(me, "user", me)}
    first = saved(change(jane, "Rule", first, position=1))
    assert next(x["kind"] for x in feed(jane)[1]) == "rule.moved"
    first = saved(change(jane, "Rule", first, payee="Acme"))
    kinds = [x["kind"] for x in feed(jane)[1]]
    assert kinds[0] == "rule.updated" and kinds.count("rule.moved") == 1, kinds
    saved(remove(jane, "Rule", first))
    assert next(x["kind"] for x in feed(jane)[1]) == "rule.deleted"
    a = new_account(jane, name="Joint")
    for payee in ("ACME 1", "ACME 2"):
        add(jane, a["id"], "-5.00", payee=payee)
    rule(jane, payeeMatch="acme", categoryId=c["Food › Groceries"])
    assert jane.post("/ui/api/rules/apply").json()["changed"] == 2
    applied = feed(jane)[1][0]
    assert applied["kind"] == "rules.applied" and "2" in applied["text"], applied
    from moolakata.store.entities.core import Activity

    with server.db.read(unscoped="test") as s:
        rows = s.query(Activity).filter(Activity.kind.like("rule%")).all()
        assert {r.ownerId for r in rows} == {me}
        assert {r.kind: r.detail for r in rows if r.detail != "{}"} == {
            "rules.applied": '{"count": 2}'
        }


def test_a_rule_deleted_closes_the_list_up_and_its_tags_taken_off_say_by_whom(server, jane):
    """S2.7, S2.6: the rules after a deleted one move up; a tag taken off a rule goes, marked
    as taken off by its owner; a deleted rule, or another's, is not found."""
    from moolakata.store.entities.accounts import RuleTag

    c = cats(jane)
    rules = [rule(jane, payeeMatch=p, categoryId=c["Food › Groceries"]) for p in ("a", "b", "c")]
    saved(remove(jane, "Rule", rules[0]))
    from moolakata.store.entities.accounts import Rule

    me = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(unscoped="test") as s:
        assert s.get(Rule, rules[0]["id"]).deletedById == me
    listed = jane.get("/ui/api/rules").json()["items"]
    assert [(r["payeeMatch"], r["position"]) for r in listed] == [("b", 0), ("c", 1)]
    work = tag(jane, "Work")
    b = saved(change(jane, "Rule", listed[0], tagIds={"add": [work], "remove": []}))
    b = saved(change(jane, "Rule", b, tagIds={"add": [], "remove": [work]}))
    assert b["tags"] == []
    with server.db.read(unscoped="test") as s:
        (link,) = s.query(RuleTag).filter_by(ruleId=b["id"]).all()
        assert link.deletedById == me
    r = change(jane, "Rule", rules[0], payee="x")
    assert (r.status_code, r.json()["errors"][0]["code"]) == (404, "rule-not-found"), r.text
    assert r.json()["errors"][0]["message"] == table.text("rule-not-found")
    make_user(server, "john")
    r = change(sign_in(server, "john"), "Rule", b, payee="x")
    assert (r.status_code, r.json()["errors"][0]["message"]) == (
        404,
        table.text("rule-not-found"),
    ), r.text


def test_a_rule_names_an_account_of_the_callers_own_when_changed_too(server, jane):
    c = cats(jane)
    r = rule(jane, payeeMatch="acme", categoryId=c["Food › Groceries"])
    a = new_account(jane, name="Mine")
    assert saved(change(jane, "Rule", r, accountId=a["id"]))["accountId"] == a["id"]


def test_five_hundred_rules_and_no_more(server, jane):
    """S2.7: a user keeps at most 500 rules: the 500th is made, the 501st refused."""
    from moolakata import ids
    from moolakata.store.entities.accounts import Rule

    me = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.tx(unscoped="test: 499 rules") as s:
        for i in range(499):
            s.add(
                Rule(id=ids.new_id("Rule"), ownerId=me, position=i, payeeMatch=f"p{i}", payee="x")
            )
    rule(jane, payeeMatch="last", payee="x")
    r = make(jane, "Rule", payeeMatch="over", payee="x")
    assert r.status_code == 422, r.text
    e = r.json()["errors"][0]
    assert (e["code"], e["message"]) == ("rules-too-many", table.text("rules-too-many"))


def test_uncategorized_counts_what_a_rule_would_set_in_the_callers_accounts_alone(server, jane):
    """S2.7.4: the count is of live, uncategorized transactions that are neither trades nor a
    transfer's half, in accounts the caller can change, that a rule matches by the bank's words
    and the account the rule names."""
    from moolakata.store.entities.accounts import Transaction

    c = cats(jane)
    a = new_account(jane, name="Joint")
    b = new_account(jane, name="Other", mask="9999")
    brk = new_account(jane, name="Brokerage", type="brokerage")
    counted = add(jane, a["id"], "-5.00", payee="Acme")
    add(jane, b["id"], "-5.00", payee="Acme")  # another account than the rule names
    gone = add(jane, a["id"], "-6.00", payee="Acme")
    saved(remove(jane, "Txn", gone))
    add(
        jane,
        brk["id"],
        "-50.00",
        kind="buy",
        symbol="VTI",
        quantity="1",
        price="50",
        fees="0",
        payee="Acme",
    )
    out = add(jane, a["id"], "-500.00", "2026-09-15", payee="Acme")
    add(jane, b["id"], "500.00", "2026-09-16", kind="deposit", payee="Acme")  # its pair
    make_user(server, "john")
    john = sign_in(server, "john")
    add(john, new_account(john, name="John's")["id"], "-5.00", payee="Acme")
    with server.db.tx(unscoped="test: the bank's words, renamed") as s:
        t = s.get(Transaction, counted["id"])
        t.payeeRaw, t.payee = "ACME STORE 1", "Corner shop"
    rule(jane, payeeMatch="acme store", accountId=a["id"], categoryId=c["Food › Groceries"])
    assert jane.get(f"/ui/api/transactions/{out['id']}").json()["transferId"]
    assert jane.get("/ui/api/rules").json()["uncategorized"] == 1


def test_the_uncategorized_a_rule_is_tried_on_are_live_transactions(server, jane):
    """S2.7.4: what Apply now and the count try a rule on are live transactions: a deleted one,
    though uncategorized and in the caller's account, is none. Read in a session that doesn't
    scope, so the query alone decides."""
    from moolakata.store.entities.users import User
    from moolakata.ui.rules import _uncategorized

    a = new_account(jane, name="Joint")
    live = add(jane, a["id"], "-5.00", payee="Acme")
    gone = add(jane, a["id"], "-6.00", payee="Acme")
    saved(remove(jane, "Txn", gone))
    with server.db.read(unscoped="test: the uncategorized") as s:
        me = s.scalars(select(User.id).where(User.username == "jane")).one()
        assert [t.id for t in _uncategorized(s, me)] == [live["id"]]


@pytest.mark.parametrize(
    ("rule", "payee", "amount", "account", "hit"),
    [
        # Direction: money in is more than none, money out less; none is neither.
        ({"direction": "in"}, "Acme", "0.01", "A", True),
        ({"direction": "in"}, "Acme", "0", "A", False),
        ({"direction": "out"}, "Acme", "-0.01", "A", True),
        ({"direction": "out"}, "Acme", "0", "A", False),
        ({"direction": "any"}, "Acme", "0", "A", True),
        # Bounds are sizes, each its own side kept.
        ({"amountMin": D(5)}, "Acme", "-5", "A", True),
        ({"amountMin": D(5)}, "Acme", "-4.99", "A", False),
        ({"amountMax": D(5)}, "Acme", "5", "A", True),
        ({"amountMax": D(5)}, "Acme", "5.01", "A", False),
        # The account it names, and no other.
        ({"accountId": "A"}, "Acme", "-1", "A", True),
        ({"accountId": "A"}, "Acme", "-1", "B", False),
        # No payee matches nothing; a payee is read to its 500th character.
        ({"payeeMatch": "x"}, None, "-1", "A", False),
        ({"payeeMatch": "zz"}, "a" * 499 + "zz", "-1", "A", False),
        ({"payeeMatch": "z"}, "a" * 499 + "z", "-1", "A", True),
    ],
)
def test_a_rule_matches_by_direction_size_account_and_the_payees_first_500_characters(
    rule, payee, amount, account, hit
):
    """S2.7.1."""
    r = m(**({"payeeMatch": "acme"} | rule))
    assert match.matches(r, payee, D(amount), account) is hit
    assert (match.first_match([("R", r)], payee, D(amount), account) == "R") is hit


@pytest.mark.parametrize(
    ("pattern", "code", "values"),
    [
        ("", "pattern-required", {}),
        ("x" * 201, "pattern-too-long", {"most": 200}),
        ("re:", "pattern-re-empty", {}),
        ("RE:  ", "pattern-re-empty", {}),
    ],
)
def test_a_pattern_empty_or_too_long_is_refused_by_its_code(pattern, code, values):
    with pytest.raises(match.Invalid) as e:
        match.compile_pattern(pattern)
    assert (e.value.code, e.value.values) == (code, values)


def test_a_pattern_of_200_characters_is_kept():
    assert match.compile_pattern("x" * 200) is None
    assert match.matcher(SimpleNamespace(payeeMatch="acme", amountMin=D(2), amountMax=D(9),
                                         direction="out", accountId="A")) == match.Matcher(
        "acme", D(2), D(9), "out", "A"
    )  # fmt: skip


def test_uncategorized_leaves_out_deleted_trades_transfers_and_others_accounts(server, jane):
    """S2.7.4: of the transactions a rule matches, only the live, uncategorized ones that are
    neither a trade nor a transfer's half, in an account the caller can change, are counted."""
    c = cats(jane)
    a = new_account(jane, name="Joint")
    b = new_account(jane, name="Other", mask="9999")
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, a["id"], "-5.00", payee="Acme")  # the one counted
    saved(remove(jane, "Txn", add(jane, a["id"], "-6.00", payee="Acme")))
    add(jane, brk["id"], "-50.00", kind="buy", symbol="VTI", quantity="1", price="50",
        fees="0", payee="Acme")  # fmt: skip
    out = add(jane, a["id"], "-500.00", "2026-09-15", payee="Acme")
    add(jane, b["id"], "500.00", "2026-09-16", kind="deposit", payee="Acme")
    assert jane.get(f"/ui/api/transactions/{out['id']}").json()["transferId"]
    from edits import share

    make_user(server, "john")
    john = sign_in(server, "john")
    add(john, new_account(john, name="John's")["id"], "-5.00", payee="Acme")
    # Shared with Jane to read: she sees it, but it isn't hers to change.
    seen = new_account(john, name="John's shared", mask="7777")
    add(john, seen["id"], "-5.00", payee="Acme")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    saved(share(john, "account", seen["id"], users={me: "read"}))
    assert jane.get(f"/ui/api/accounts/{seen['id']}").status_code == 200
    rule(jane, payeeMatch="acme", categoryId=c["Food › Groceries"])
    assert jane.get("/ui/api/rules").json()["uncategorized"] == 1


def test_a_rule_changed_is_the_callers_own_and_live_even_read_unscoped(server):
    """S2.7, S10.3: the save's scoped session already hides another's rules and deleted ones;
    `_own` refuses them too, the second guard should the session ever read more."""
    from moolakata.errors import Problem
    from moolakata.ui import rules as ui_rules

    jane = make_user(server, "jane").id
    make_user(server, "john")
    j, o = sign_in(server, "jane"), sign_in(server, "john")
    mine = make(j, "Rule", payeeMatch="kroger", payee="Kroger").json()
    theirs = make(o, "Rule", payeeMatch="aldi", payee="Aldi").json()
    gone = make(j, "Rule", payeeMatch="costco", payee="Costco").json()
    assert remove(j, "Rule", gone).status_code == 200
    with server.db.read(unscoped="test") as s:
        caller = SimpleNamespace(id=jane)
        assert ui_rules._own(s, caller, mine["id"]).id == mine["id"]
        for other in (theirs["id"], gone["id"], new_id("Rule")):
            with pytest.raises(Problem) as e:
                ui_rules._own(s, caller, other)
            assert (e.value.status, e.value.code) == (404, "rule-not-found"), other


def test_the_rules_skip_one_that_cant_be_kept_and_leave_what_they_never_touch(unscoped):
    """S2.7: a rule kept before today's checks that no longer compiles matches nothing; a
    holding's row, a transfer, a deleted transaction or (unless asked) a categorized one is
    never changed; a blank payee is shown as it is."""
    from moolakata import ids
    from moolakata.store.entities.accounts import Rule
    from moolakata.store.repos.rules import Rules

    s, uid = unscoped
    for position, text in enumerate(("re:(", "Corner")):
        s.add(Rule(id=ids.new_id("Rule"), ownerId=uid, position=position, payeeMatch=text,
                   payee="Corner Bakery"))  # fmt: skip
    s.flush()
    rules = Rules(s, uid)
    assert [r.payeeMatch for r, _ in rules.matched] == ["Corner"]
    row = {"instrumentId": None, "transferId": None, "deleted": False, "categoryId": None}
    for changed in ({"instrumentId": "Instr_x"}, {"transferId": "Txn_x"}, {"deleted": True},
                    {"categoryId": "Cat_x"}):  # fmt: skip
        assert rules.apply(SimpleNamespace(**{**row, **changed})) is False, changed
    # A rule naming no category shows its payee and leaves the category as it is.
    t = SimpleNamespace(**row, id="Txn_x", payeeRaw="CORNER 12", payee=None, amount=D("-5"),
                        accountId="Acct_x")  # fmt: skip
    assert rules.apply(t) is True and (t.payee, t.categoryId) == ("Corner Bakery", None)
    assert (rules.rename(None), rules.rename(""), rules.rename("CORNER 12")) == (
        None,
        "",
        "Corner Bakery",
    )


# ---- the rules as the server's own work reads them: unscoped, every user's rows in reach ----


def _rows(s, owner: str):
    """Makers of the rows a rule reads, straight in the session, each owned by `owner`."""
    from moolakata import ids
    from moolakata.store.entities.accounts import (
        Account,
        Category,
        Rule,
        RuleTag,
        Split,
        Tag,
        Transaction,
    )

    def add(row):
        s.add(row)
        s.flush()
        return row

    account = add(Account(id=ids.new_id("Acct"), ownerId=owner, name="Checking", type="checking"))

    def category(name, gone=False):
        c = add(Category(createdById=SYSTEM, id=ids.new_id("Cat"), name=name, kind="expense"))
        if gone:
            c.mark_deleted(owner)
        return c.id

    def tag(name):
        return add(Tag(id=ids.new_id("Tag"), ownerId=owner, name=name)).id

    def rule(position, text, tags=(), gone_tags=(), **kw):
        r = add(
            Rule(id=ids.new_id("Rule"), ownerId=owner, position=position, payeeMatch=text, **kw)
        )
        for t in (*tags, *gone_tags):
            on = add(RuleTag(ruleId=r.id, tagId=t))
            if t in gone_tags:
                on.mark_deleted(owner)
        return r

    def txn(payee_raw, payee=None, split=None, **kw):
        t = add(Transaction(id=ids.new_id("Txn"), accountId=account.id, date=dt.date(2026, 9, 1),
                            kind="withdrawal", amount=D("-5"), payeeRaw=payee_raw, payee=payee,
                            **{"createdById": SYSTEM, **kw}))  # fmt: skip
        if split is not None:
            part = add(Split(id=ids.new_id("Split"), transactionId=t.id, amount=D("-5")))
            if split == "gone":
                part.mark_deleted(owner)
        return t

    s.flush()
    return SimpleNamespace(account=account.id, category=category, tag=tag, rule=rule, txn=txn)


def _other_user(s) -> str:
    from moolakata import ids, people
    from moolakata.store.entities.users import User

    u = User(id=ids.new_id("User"), personId=people.make(s, "John", "male", SYSTEM).id,
             username="john",
             displayName="John")  # fmt: skip
    s.add(u)
    s.flush()
    return u.id


def _both_row_orders(s, read):
    """`read()` with SQLite returning unordered rows forward and then backward, so an order
    the query leaves to the rows' storage shows as two answers (#778)."""
    got = []
    try:
        for on in (0, 1):
            s.execute(sql(f"PRAGMA reverse_unordered_selects = {on}"))
            got.append(read())
    finally:
        s.execute(sql("PRAGMA reverse_unordered_selects = 0"))
    return got


def test_a_users_rules_are_their_own_live_ones_by_position_then_age(unscoped):
    """S2.7: a user's rules are theirs alone and live, first by place in the list, then, at
    one place, the older first; read unscoped as an import reads them."""
    from moolakata.store.repos.rules import Rules, of_user

    s, uid = unscoped
    r = _rows(s, uid)
    day = dt.datetime(2026, 9, 1, tzinfo=dt.UTC)
    newer = r.rule(0, "newer", payee="Newer", createdAt=day + dt.timedelta(hours=1))
    older = r.rule(0, "older", payee="Older", createdAt=day)
    last = r.rule(1, "last", payee="Last", createdAt=day - dt.timedelta(days=1))
    r.rule(0, "gone", payee="Gone", createdAt=day - dt.timedelta(days=2)).mark_deleted(uid)
    theirs = _rows(s, _other_user(s))
    theirs.rule(0, "theirs", payee="Theirs", createdAt=day - dt.timedelta(days=3))
    s.flush()
    want = [older.id, newer.id, last.id]
    assert _both_row_orders(s, lambda: [x.id for x in of_user(s, uid)]) == [want, want]
    assert [x.id for x, _ in Rules(s, uid).matched] == want


def test_a_rule_categorizes_an_uncategorized_transaction_without_parts_in_its_account(unscoped):
    """S2.7: the first matching rule sets its category, a live one, only where the transaction
    has none and isn't split into parts (a deleted part is no part); a rule naming an account
    matches in it; a rule naming no payee leaves the one shown."""
    from moolakata.store.repos.rules import Rules

    s, uid = unscoped
    r = _rows(s, uid)
    food, gone, other = r.category("Food"), r.category("Gone", gone=True), r.category("Other")
    r.rule(0, "corner", categoryId=food, accountId=r.account)
    r.rule(1, "bakery", categoryId=gone)
    plain = r.txn("CORNER 12", payee="Corner")
    split = r.txn("CORNER 13", split="live")
    unsplit = r.txn("CORNER 14", split="gone")
    filed = r.txn("CORNER 15", categoryId=other)
    bakery = r.txn("BAKERY 1")
    rules = Rules(s, uid)
    assert rules.apply(plain) is True and (plain.categoryId, plain.payee) == (food, "Corner")
    assert rules.apply(split) is False and split.categoryId is None
    assert rules.apply(unsplit) is True and unsplit.categoryId == food
    assert rules.apply(filed, only_uncategorized=False) is False and filed.categoryId == other
    assert rules.apply(bakery) is False and bakery.categoryId is None


def test_a_rule_says_it_changed_a_transaction_only_when_it_did(unscoped):
    """S2.7: applying a rule is True only when the payee shown or a tag changed: a payee
    already shown, or tags already on, change nothing; a rule puts on its own live tags."""
    from moolakata.store.entities.accounts import TransactionTag
    from moolakata.store.repos.rules import Rules

    s, uid = unscoped
    r = _rows(s, uid)
    mine, taken_off, others = r.tag("mine"), r.tag("taken-off"), r.tag("others")
    r.rule(0, "kiosk", payee="Kiosk")
    r.rule(1, "tagged", tags=[mine], gone_tags=[taken_off])
    r.rule(2, "another", tags=[others])
    shown = r.txn("KIOSK 9", payee="Kiosk")
    tagged = r.txn("TAGGED 1", payee="Tagged")
    rules = Rules(s, uid)
    assert rules.apply(shown) is False and shown.payee == "Kiosk"
    assert rules.apply(tagged) is True and tagged.payee == "Tagged"
    s.flush()
    on = s.scalars(
        select(TransactionTag.tagId).where(
            TransactionTag.transactionId == tagged.id, TransactionTag.deleted == false()
        )
    ).all()
    assert on == [mine]
    assert rules.apply(tagged) is False
