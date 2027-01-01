"""What crosses a link, by kind (requirements S11.3.1, S11.5; link-protocol.md §6): each kind's
own rows and the rows they use, and what never crosses: another account's rows, a private tag,
a wallet's keys and addresses, a relationship to someone not shared, a gift's documents without
Include receipts, another user's typed prices."""

import datetime as dt
from decimal import Decimal

import pytest
from edits import make, new_id, saved, tag
from test_documents import png
from test_link_serve import _document, _giving, _made, _paired, _to_bart, jane  # noqa: F401 - fixture
from test_link_sync_core import _rows, _whole_change

from moolakata import ids
from moolakata.links import copyapply, records
from moolakata.store import data_version
from moolakata.store.entities.accounts import Category, Holding, Instrument, Tag
from moolakata.store.entities.documents import DocumentLink
from moolakata.store.entities.education import Relationship
from moolakata.store.entities.prices import Price, TypedPrice
from moolakata.store.entities.users import User
from moolakata.store.tables import metadata


def _add(server, cls, **kw) -> str:
    """A row made as the server's own, its id from its table's prefix."""
    prefix = cls.__table__.info["prefix"]
    with server.db.tx(unscoped="test") as s:
        if "createdById" in cls.__table__.c:
            kw.setdefault("createdById", ids.SYSTEM)
        row = cls(id=ids.new_id(prefix), **kw)
        s.add(row)
        return row.id


def _jane_id(server) -> str:
    with server.db.read(unscoped="test") as s:
        return next(u.id for u in s.query(User).all() if u.username == "jane")


def _change(server, *shared, receipts=(), documents=(), have: int = 0) -> list[dict]:
    link_id = _to_bart(server, *shared, receipts=receipts, documents=documents)
    return _whole_change(server, link_id, _paired(server, link_id), have)


def _keys(opened, table: str) -> set[str]:
    return {r["key"] for r in _rows(opened, table)}


def _account(jane, name="Checking", **kw) -> str:  # noqa: F811
    return _made(make(jane, "Acct", name=name, type="checking", **kw))["id"]


def _txn(jane, account: str, day: str = "2026-03-01", **kw) -> str:  # noqa: F811
    fields = {"accountId": account, "date": day, "amount": "-5.00", "payee": "Shop", **kw}
    return _made(make(jane, "Txn", **fields))["id"]


def _category(server, name: str, parent: str | None = None) -> str:
    return _add(server, Category, name=name, kind="expense", parentId=parent)


def test_every_source_is_a_table_that_crosses():
    """S11.5.2: a kind sends only tables stamped to cross, so a wallet's keys and addresses,
    rules, imports and connections never can."""
    assert {s.table for s in records.SOURCES} <= data_version.CROSSES
    never = {"WalletKey", "WalletAddress", "Rule", "Import", "Connection", "User"}
    assert not never & {s.table for s in records.SOURCES}


def test_an_account_sends_its_rows_and_what_they_use_and_never_another_accounts(server, jane):  # noqa: F811
    """S11.3.1.1.1: the account, its transactions and splits, the categories they use with
    their parents, what it holds and the closes of it, and its owner's typed prices for it;
    never another account's rows, a category only it uses, or another user's typed prices."""
    me = _jane_id(server)
    food = _category(server, "Food")
    grocery = _category(server, "Grocery", parent=food)
    only_b = _category(server, "Hobby")
    a, b = _account(jane), _account(jane, "Other")
    t = _txn(jane, a, categoryId=grocery)
    _txn(jane, b, categoryId=only_b)
    x = _add(server, Instrument, symbol="XYZ", name="XYZ Corp", instrumentClass="equity")
    y = _add(server, Instrument, symbol="NOPE", name="Not held", instrumentClass="equity")
    _add(
        server, Holding, accountId=a, instrumentId=x, asOf=dt.date(2026, 3, 1), quantity=Decimal(3)
    )
    closes = [
        _add(
            server,
            Price,
            instrumentId=x,
            date=dt.date(2026, 3, d),
            close=Decimal(10 + d),
            source="test",
        )
        for d in (1, 2)
    ]
    _add(server, Price, instrumentId=y, date=dt.date(2026, 3, 1), close=Decimal(1), source="test")
    mine = _add(
        server, TypedPrice, instrumentId=x, userId=me, date=dt.date(2026, 3, 3), close=Decimal(12)
    )
    other = _add(
        server,
        TypedPrice,
        instrumentId=x,
        userId=SYSTEM_ID,
        date=dt.date(2026, 3, 3),
        close=Decimal(9),
    )
    opened = _change(server, ("account", a))
    assert _keys(opened, "Account") == {a}
    assert _keys(opened, "Transaction") == {t}
    assert _keys(opened, "Category") == {food, grocery}
    assert _keys(opened, "Instrument") == {x}
    assert _keys(opened, "Price") == set(closes)
    assert _keys(opened, "TypedPrice") == {mine} and other not in _keys(opened, "TypedPrice")
    assert all(r["itemId"] == a for r in _rows(opened))
    (acct,) = _rows(opened, "Account")
    assert acct["row"]["connectionId"] is None and acct["row"]["bitcoinNodeWallet"] is None
    assert acct["row"]["name"] == "Checking" and "changeSeq" in acct["row"]


SYSTEM_ID = ids.SYSTEM


def test_a_category_newly_used_crosses_with_the_transaction_that_first_uses_it(server, jane):  # noqa: F811
    """S11.4.1: a change holds a row written after its `from`, and a row newly used by one; a
    category used before and unchanged since doesn't cross again."""
    food, rent = _category(server, "Food"), _category(server, "Rent")
    a = _account(jane)
    _txn(jane, a, categoryId=food)
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    (first,) = _whole_change(server, link_id, peer, 0)
    assert _keys([first], "Category") == {food}
    t2 = _txn(jane, a, "2026-03-02", categoryId=rent)
    _txn(jane, a, "2026-03-03", categoryId=food)
    (second,) = _whole_change(server, link_id, peer, first["upTo"])
    assert _keys([second], "Category") == {rent}
    assert t2 in _keys([second], "Transaction")


def test_a_private_tag_never_crosses_and_a_public_one_does(server, jane):  # noqa: F811
    """S2.6.1, S11.5.2: a transaction's public tags cross with it, never a private one."""
    a = _account(jane)
    _txn(jane, a, tags=["mine"])
    link_id = _to_bart(server, ("account", a))
    peer = _paired(server, link_id)
    opened = _whole_change(server, link_id, peer, 0)
    assert not _rows(opened, "Tag") and not _rows(opened, "TransactionTags")
    if "public" not in metadata.tables["Tag"].c:
        return  # every tag is its user's own until tags may be public (S2.6.1)
    with server.db.tx(unscoped="test") as s:
        s.query(Tag).update({"public": True})
    again = _whole_change(server, link_id, peer, 0)
    assert _rows(again, "Tag") and _rows(again, "TransactionTags")


def test_a_wallet_crosses_without_the_node_wallet_or_connection_naming_it(server, jane):  # noqa: F811
    """S11.3.1.1.1, S11.5.2: an account crosses without its node wallet or its connection's
    account, and no kind sends a wallet's keys or addresses (`CROSSES` holds neither)."""
    a = _account(jane, "Cold")
    acct = metadata.tables["Account"]
    with server.db.tx(unscoped="test") as s:
        s.execute(
            acct.update()
            .where(acct.c.id == a)
            .values(bitcoinNodeWallet="moolakata-abc", syncAccount="x")
        )
    opened = _change(server, ("account", a))
    (row,) = _rows(opened, "Account")
    assert row["row"]["bitcoinNodeWallet"] is None and row["row"]["syncAccount"] is None
    assert not {"WalletKey", "WalletAddress"} & {r["table"] for r in _rows(opened)}
    assert not {"WalletKey", "WalletAddress"} & data_version.CROSSES


def _person(jane, name: str, sex: str = "female", **kw) -> str:  # noqa: F811
    return _made(make(jane, "Persn", name=name, sex=sex, **kw))["id"]


def test_a_relationship_crosses_only_between_two_people_both_shared(server, jane):  # noqa: F811
    """S11.3.1.1.2: a person's row, and each relationship between two people both shared with
    the viewer; one to someone not shared stays home."""
    ann, bob = _person(jane, "Ann Doe"), _person(jane, "Bob Doe", "male")
    cy = _person(jane, "Cy Doe")

    def pair(x, y, relation):  # a symmetric relation names its two in order
        p1, p2 = sorted((x, y))
        return _add(server, Relationship, person1Id=p1, person2Id=p2, relation=relation)

    both, alone = pair(ann, bob, "spouse"), pair(ann, cy, "friend")
    opened = _change(server, ("person", ann), ("person", bob))
    assert _keys(opened, "Person") == {ann, bob}
    got = {(r["key"], r["itemId"]) for r in _rows(opened, "Relationship")}
    assert got == {(both, ann), (both, bob)}
    assert alone not in _keys(opened, "Relationship")


def test_a_relation_worked_out_through_someone_unseen_isnt_shown_here_either(server, jane):  # noqa: F811
    """S10.10.5, S11.3.1.1.2: a grandparent worked out through a parent the viewer can't see
    isn't shown, to a user here or to a linked viewer, whose document is worked out here."""
    from conftest import make_user, sign_in
    from test_link_serve import _at, _share

    from moolakata.links import serve

    gran, mom = _person(jane, "Gran Doe", private=True), _person(jane, "Mom Doe", private=True)
    kid = _person(jane, "Kid Doe", private=True)
    _add(server, Relationship, person1Id=gran, person2Id=mom, relation="child")
    _add(server, Relationship, person1Id=mom, person2Id=kid, relation="child")
    make_user(server, "max")
    with server.db.tx(unscoped="test") as s:
        maxu = next(u for u in s.query(User).all() if u.username == "max")
        for p in (gran, kid):
            _share(s, "person", p, maxu, _at(9))
    jane_sees = {
        r["personId"] for r in jane.get(f"/ui/api/persons/{gran}/relations").json()["items"]
    }
    assert jane_sees == {mom, kid}
    seen = sign_in(server, "max").get(f"/ui/api/persons/{gran}/relations").json()
    assert {r["personId"] for r in seen["items"]} == set()
    link_id = _to_bart(server, ("person", gran), ("person", kid))
    _, docs = serve.work_out(server, link_id)
    assert docs[(gran, f"/persons/{gran}/relations", "bart")]["items"] == []


def _gift_plan(jane, server, name: str, shade: int, account: str | None = None):  # noqa: F811
    plan = _made(make(jane, "GfPln", name=name, sex="female"))
    doc = _document(jane, shade)
    paid = {"transactionId": _txn(jane, account)} if account else {}
    gift = _made(make(jane, "Gift", description=f"For {name}", planId=plan["id"],
                      people=plan["receivers"], status="given", occasionYear=2026, cost="40.00",
                      documentIds=[doc], **paid))  # fmt: skip
    return plan, gift["id"], doc


@pytest.mark.parametrize("ticked", [True, False])
@pytest.mark.parametrize("shared_account", [True, False])
def test_a_gift_plan_sends_its_gifts_and_documents_only_with_include_receipts(
    server,
    jane,  # noqa: F811
    ticked,
    shared_account,
):
    """S11.3.1.1.3, S11.5.1: the plan, its receivers by name, its gifts, a gift's transaction as
    a small entry (its account only when that account is shared with the same people, else
    *an account not shared*), and its documents and their links only with Include receipts."""
    a = _account(jane)
    plan, _, doc = _gift_plan(jane, server, "Lisa Doe", 1, account=a)
    shared = [("gift-plan", plan["id"])] + ([("account", a)] if shared_account else [])
    opened = _change(server, *shared, receipts=(plan["id"],) if ticked else ())
    mine = [r for r in _rows(opened) if r["itemId"] == plan["id"]]
    tables = {r["table"] for r in mine}
    assert {"GiftPlan", "GiftPlanReceivers", "Gift", "Person", "Transaction"} <= tables
    (person,) = [r["row"] for r in mine if r["table"] == "Person"]
    assert person["name"] == "Lisa Doe" and person["birthDate"] is None
    (paid,) = [r["row"] for r in mine if r["table"] == "Transaction"]
    assert paid["amount"] == "-5.00" and paid["payee"] is None
    assert paid["accountId"] == (a if shared_account else None)
    documents = {r["key"] for r in mine if r["table"] == "Document"}
    links = {r["row"]["kind"] for r in mine if r["table"] == "DocumentLink"}
    assert (documents, links) == (({doc}, {"gift"}) if ticked else (set(), set()))


@pytest.mark.parametrize("ticked", [True, False])
def test_a_tax_book_sends_its_documents_and_their_file_names_only_with_include_receipts(
    server,
    jane,  # noqa: F811
    ticked,
):
    """S11.3.1.3, S11.5.1: the book's own rows and its documents; their file names (the
    documents' rows) only with Include receipts, a document's own row holding none."""
    me = jane.get("/ui/api/session").json()["user"]["id"]
    book = _made(make(jane, "TaxBk", year=2026, filers=[me]))["id"]
    rid = _document(jane, 7)
    d = _made(make(jane, "TxDoc", bookId=book, form="W-2", issuer="Acme Corp", documentId=rid))
    opened = _change(server, ("tax-book", book), receipts=(book,) if ticked else ())
    assert _keys(opened, "TaxBook") == {book} and _keys(opened, "TaxBookFiler")
    (row,) = _rows(opened, "TaxDocument")
    assert row["key"] == d["id"] and "fileName" not in row["row"]
    assert _keys(opened, "Document") == ({rid} if ticked else set())
    if ticked:
        (r,) = _rows(opened, "Document")
        assert r["row"]["fileName"] == "r.png" and r["row"]["mediaType"] is None


def test_a_portfolio_sends_its_accounts_and_its_benchmarks_closes_from_their_first_day(
    server,
    jane,  # noqa: F811
):
    """S11.3.1.1.4, S11.3.1.1.5: which accounts it holds, and its benchmark's closes from the
    earliest day of its accounts, none before."""
    a = _account(jane)
    _txn(jane, a, "2026-03-02")
    p = _made(make(jane, "Portf", name="Mine", accountIds=[a]))["id"]
    vt = _add(server, Instrument, symbol="VT", name="Total World", instrumentClass="etf")
    before, after = (
        _add(server, Price, instrumentId=vt, date=dt.date(2026, 3, d), close=Decimal(100 + d),
             source="test")
        for d in (1, 2)
    )  # fmt: skip
    opened = _change(server, ("portfolio", p))
    assert _keys(opened, "Portfolio") == {p} and len(_rows(opened, "PortfolioAccounts")) == 1
    assert _keys(opened, "Instrument") == {vt}
    assert _keys(opened, "Price") == {after} and before not in _keys(opened, "Price")
    assert not _rows(opened, "Transaction")  # its accounts cross as accounts of their own


def test_a_linked_portfolio_is_what_a_reader_with_the_same_shares_sees_at_its_source(
    server,
    jane,  # noqa: F811
):
    """S11.3, S10.3.4, S5.1.1: Bart's linked portfolio, built from Jane's Checking, shared with
    him, and her Brokerage, not shared, is what Lee, reading the same at the source, sees: both
    accounts named, the Brokerage marked not shared, and every figure the Checking's alone.
    Another's account shared with Jane, in it too, crosses in no row of it (R3.4)."""
    from conftest import make_user, sign_in
    from edits import share
    from test_link_serve import _api_docs

    from moolakata import exactjson
    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.sharing import PortfolioAccount

    a = _account(jane, openingBalance="500.00", openingDate="2026-01-01")
    hidden = _made(make(jane, "Acct", name="Brokerage", type="brokerage",
                        openingBalance="900.00", openingDate="2026-01-01"))["id"]  # fmt: skip
    p = _made(make(jane, "Portf", name="Mine", accountIds=[a, hidden]))["id"]
    bob = make_user(server, "bob")
    theirs = _add(server, Account, ownerId=bob.id, name="Bob's IRA", type="ira")
    with server.db.tx(unscoped="test") as s:
        s.add(PortfolioAccount(portfolioId=p, accountId=theirs, createdAt=dt.datetime.now(dt.UTC)))
    lee = make_user(server, "lee")
    for kind, item in (("portfolio", p), ("account", a)):
        assert share(jane, kind, item, users={lee.id: "read"}).status_code == 200
    link = _to_bart(server, ("portfolio", p), ("account", a))
    docs = _api_docs(server, link)[p]
    reader = sign_in(server, "lee")
    for path in (f"/portfolios/{p}", f"/portfolios/{p}/holdings", f"/portfolios/{p}/returns",
                 f"/portfolios/{p}/series?range=All"):  # fmt: skip
        got, want = docs[path], exactjson.loads(reader.get("/ui/api" + path).content)
        if "items" in want:  # a list's paging is the page's own; what it lists is the same
            got, want = got["items"], want["items"]
        assert got == want, path
    row = docs[f"/portfolios/{p}"]
    assert [(x["id"], x["name"], x["shared"]) for x in row["builtFrom"]] == [
        (hidden, "Brokerage", False),
        (a, "Checking", True),
    ]
    assert row["accountIds"] == [a] and row["value"] == Decimal("500.00")
    opened = _change(server, ("portfolio", p))
    assert {r["row"]["accountId"] for r in _rows(opened, "PortfolioAccounts")} == {a, hidden}
    assert theirs not in str(opened)


def test_a_budget_sends_its_own_rows_and_the_categories_its_lines_name(server, jane):  # noqa: F811
    """S11.3.1.2: the budget, the accounts it counts and its plan lines, with the categories they
    name; never the counted accounts' transactions, which cross as its totals."""
    food = _category(server, "Food")
    a = _account(jane)
    _txn(jane, a, categoryId=food)
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a]))["id"]
    from moolakata.store.entities.budgets import BudgetLine

    line = _add(server, BudgetLine, budgetId=b, categoryId=food, fromMonth=dt.date(2026, 3, 1),
                amount=Decimal(100), cadence="month")  # fmt: skip
    opened = _change(server, ("budget", b))
    assert _keys(opened, "Budget") == {b} and len(_rows(opened, "BudgetAccount")) == 1
    assert _keys(opened, "BudgetLine") == {line} and _keys(opened, "Category") == {food}
    assert not _rows(opened, "Transaction") and not _rows(opened, "Account")


def _copy_of(opened):
    """A copy in memory with the change applied."""
    from sqlalchemy import create_engine

    from moolakata.links import copydb

    engine = create_engine("sqlite://")
    copydb.upgrade(engine)
    with engine.begin() as conn:
        for part in opened:
            copyapply._apply_one(conn, part, {})
    return engine


def test_a_budgets_linked_screens_are_worked_out_from_its_totals_as_its_own_are(server, jane):  # noqa: F811
    """S7.3.10, S11.3.1.2: a budget crosses as its rows and its monthly totals, with no
    document of its figures; the copy works its month, trends and cash flow out from them with
    the source's own code, the same figures its owner sees, and its recurring series as the
    source lists them. A plan from history isn't among them, nor anything else the copy can't
    show."""
    from sqlalchemy import select

    from moolakata import clock, exactjson
    from moolakata.links import copydb
    from moolakata.links.window import _budget_doc

    food, pay = _category(server, "Food"), _add(server, Category, name="Pay", kind="income")
    a = _account(jane, openingBalance="500.00", openingDate="2026-01-01")
    today = clock.today()
    month = today.replace(day=1)
    for day, amount, cat in ((1, "2000.00", pay), (2, "-120.00", food), (3, "-35.50", food)):
        _txn(jane, a, month.replace(day=day).isoformat(), amount=amount, categoryId=cat)
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a]))["id"]
    from moolakata.store.entities.budgets import BudgetLine

    _add(server, BudgetLine, budgetId=b, categoryId=food, fromMonth=month,
         amount=Decimal(300), cadence="month", rollover=True)  # fmt: skip
    opened = _change(server, ("budget", b), ("account", a))
    assert not [d for p in opened for d in p["docs"] if d["itemId"] == b and d["path"]]
    keys = {t["key"] for p in opened for t in p["totals"] if t["itemId"] == b}
    assert {"plan", "recurring", f"month:{month.isoformat()[:7]}"} <= keys
    assert all(k.startswith("month:") or k in ("plan", "recurring") for k in keys)
    engine = _copy_of(opened)
    with engine.connect() as conn:
        (viewer,) = set(conn.execute(select(copydb.Totals.c.viewer)).scalars())
        for screen, path in (("month", "month"), ("trends", "trends"), ("cash-flow", "cash-flow"),
                             ("recurring", "recurring")):  # fmt: skip
            got = exactjson.loads(_budget_doc(conn, viewer, b, screen, None))
            want = exactjson.loads(jane.get(f"/ui/api/budgets/{b}/{path}").content)
            if isinstance(want, dict) and "limit" in want:
                want, got = want["items"], got["items"]
            assert got == want, screen
        # Asked by month, as the window asks (S12.10.3).
        got = exactjson.loads(_budget_doc(conn, viewer, b, "month", f"month={month:%Y-%m}"))
        own = jane.get(f"/ui/api/budgets/{b}/month", params={"month": f"{month:%Y-%m}"})
        assert got == exactjson.loads(own.content)
        assert got["spent"] == exactjson.loads(own.content)["spent"] != 0
        trends = exactjson.loads(_budget_doc(conn, viewer, b, "trends", "months=3"))
        assert len(trends["items"]) == 3
        assert _budget_doc(conn, viewer, b, "month", None) is not None
        # Never a plan from history; nor anything for someone it isn't shared with.
        assert _budget_doc(conn, "someone-else", b, "month", None) is None
        assert _budget_doc(conn, viewer, "Bdgt_none", "month", None) is None
    with engine.begin() as conn:
        # Totals not arrived yet: nothing to show.
        conn.execute(copydb.Totals.delete())
        assert _budget_doc(conn, viewer, b, "recurring", None) is None
        assert _budget_doc(conn, viewer, b, "month", None) is None


def _reader_and_copy(server, jane, *budget_accounts: str, shared: tuple[str, ...], b=None):  # noqa: F811
    """A budget over `budget_accounts` (or `b`), shared with Lee here and Bart on a link, each
    reading the accounts `shared` too: the budget's id, Lee, and Bart's copy."""
    from conftest import make_user, sign_in
    from edits import share

    if b is None:
        b = _made(make(jane, "Bdgt", name="Household", accountIds=list(budget_accounts)))["id"]
    lee = make_user(server, "lee")
    for kind, item in (("budget", b), *(("account", a) for a in shared)):
        assert share(jane, kind, item, users={lee.id: "read"}).status_code == 200
    opened = _change(server, ("budget", b), *(("account", a) for a in shared))
    return b, sign_in(server, "lee"), _copy_of(opened)


def _linked(conn, b: str, screen: str, query: str | None = None):
    from moolakata import exactjson
    from moolakata.links.window import _budget_doc

    got = exactjson.loads(_budget_doc(conn, "bart", b, screen, query))
    return got["items"] if isinstance(got, dict) and "limit" in got else got


def _sourced(reader, b: str, screen: str, params=None):
    from moolakata import exactjson

    got = exactjson.loads(reader.get(f"/ui/api/budgets/{b}/{screen}", params=params).content)
    return got["items"] if isinstance(got, dict) and "limit" in got else got


def test_a_linked_budget_is_what_a_reader_with_the_same_shares_sees_at_its_source(server, jane):  # noqa: F811
    """S11.3, S10.3.4: Bart's linked budget, which counts Jane's Checking, shared with him, and
    her card, not shared, shows what Lee, reading the same at the source, sees: the same
    figures, the card named with its id in the recurring payments as an entry of what its money
    in comes to a month and one of its money out, with no payee or date (S7.5.3), none of its
    transactions. (The month's
    lists to sort and of moves are compared on their own.)"""
    from moolakata import clock

    food = _category(server, "Food")
    pay = _add(server, Category, name="Pay", kind="income")
    a = _account(jane, openingBalance="500.00", openingDate="2026-01-01")
    card = _made(make(jane, "Acct", name="Visa", type="credit-card"))["id"]
    month = clock.today().replace(day=1)
    for m in range(4):
        day = (month - dt.timedelta(days=28 * m)).replace(day=2).isoformat()
        _txn(jane, a, day, amount="2000.00", categoryId=pay, payee="Payroll")
        _txn(jane, card, day, amount="-15.49", categoryId=food, payee="Netflix")
        _txn(jane, card, day, amount="20.00", categoryId=pay, payee="Cashback")
    b, lee, engine = _reader_and_copy(server, jane, a, card, shared=(a,))
    with engine.connect() as conn:
        for screen in ("month", "trends", "cash-flow", "recurring"):
            got, want = _linked(conn, b, screen), _sourced(lee, b, screen)
            if screen == "month":
                for d in (got, want):
                    d.pop("moved"), d.pop("moves")
            assert got == want, screen
        recurring = _linked(conn, b, "recurring")
        month_doc = str(_linked(conn, b, "month"))
    assert [
        (r["payee"], r["accountName"], r["every"], r["usual"], r["next"])
        for r in recurring
        if r["accountId"] == card
    ] == [
        (None, "Visa", "month", Decimal("20.00"), None),
        (None, "Visa", "month", Decimal("-15.49"), None),
    ]
    assert "Netflix" not in str(recurring) and "Cashback" not in str(recurring)
    assert "Payroll" in str(recurring)
    with server.db.read(unscoped="test") as s:
        from sqlalchemy import select

        from moolakata.store.entities.accounts import Transaction

        hidden = s.scalars(select(Transaction.id).where(Transaction.accountId == card)).all()
    assert hidden and not any(t in month_doc for t in hidden)


def _moving_world(server, jane):  # noqa: F811
    """Jane's Checking and card, the budget's, and her Savings outside it: this month and one
    18 months back, transfers with no category between Savings and each (to sort), spending on
    both, and a move from Food to Fun. Returns the accounts and the old month."""
    from moolakata import clock
    from moolakata.store.entities.budgets import BudgetMove

    food, fun = _category(server, "Food"), _category(server, "Fun")
    a = _account(jane, openingBalance="500.00", openingDate="2024-01-01")
    card = _made(make(jane, "Acct", name="Visa", type="credit-card"))["id"]
    savings = _account(jane, "Savings")
    month = clock.today().replace(day=1)
    old = (month - dt.timedelta(days=540)).replace(day=1)
    for m in (old, month):
        day = m.replace(day=3).isoformat()
        _txn(jane, a, day, amount="-40.00", categoryId=food, payee="Grocer")
        _txn(jane, card, day, amount="-25.00", categoryId=fun, payee="Cinema")
        for n, (acct, amount) in enumerate(
            ((a, "-200.00"), (card, "30.00"), (a, "75.00"), (card, "-20.00"), (card, "12.00"))
        ):
            on = m.replace(day=4 + n).isoformat()
            back = f"-{amount}" if amount[0] != "-" else amount[1:]
            for where, value in ((acct, amount), (savings, back)):
                kind = {"kind": "deposit"} if value[0] != "-" else {}
                _txn(jane, where, on, amount=value, payee="Sweep", **kind)
    return a, card, savings, month, old, (food, fun, BudgetMove)


def test_a_linked_budgets_lists_to_sort_and_its_moves_are_a_readers_at_its_source(server, jane):  # noqa: F811
    """S11.3, S7.3.2, S7.11: Bart's linked budget lists what left or entered it to sort, and the
    month's moves, as Lee, reading the same at the source, sees them: each transfer of the
    Checking shared with them by its day, payee and transaction, the other side an account not
    shared; of the card, not shared, one sum each way under its name, standing where its
    first one does, with no transaction; the moves by who made them, a card's payment line by
    the card's name. And a month a year and a half back crossed too, the same as the source's."""
    a, card, savings, month, old, (food, fun, BudgetMove) = _moving_world(server, jane)
    jane_id = _jane_id(server)
    b = _made(make(jane, "Bdgt", name="Household", method="envelope", accountIds=[a, card]))["id"]
    for m in (old, month):
        _add(server, BudgetMove, budgetId=b, month=m, amount=Decimal(10),
             fromCategoryId=food, toCategoryId=fun, createdById=jane_id)  # fmt: skip
        _add(server, BudgetMove, budgetId=b, month=m, amount=Decimal(5), fromCategoryId=food,
             cardId=card, createdById=jane_id)  # fmt: skip
    b, lee, engine = _reader_and_copy(server, jane, b=b, shared=(a,))
    with engine.connect() as conn:
        for m in (month, old):
            q = f"month={m:%Y-%m}"
            got = _linked(conn, b, "month", q)
            want = _sourced(lee, b, "month", {"month": f"{m:%Y-%m}"})
            assert got == want, m
            assert len(want["moved"]) == 4 and len(want["moves"]) == 2
    rows = {(x["accountName"], x["transactionId"] is None) for x in want["moved"]}
    assert rows == {("Checking", False), ("Visa", True)}
    assert [x["toLabel"] for x in want["moves"]][1] == "Visa's payment"
    with server.db.read(unscoped="test") as s:
        from sqlalchemy import select

        from moolakata.store.entities.accounts import Transaction

        hidden = s.scalars(select(Transaction.id).where(Transaction.accountId == card)).all()
    crossed = str(_change(server, ("budget", b), ("account", a)))
    assert hidden and not any(t in crossed for t in hidden)
    assert savings not in crossed


def test_a_budgets_totals_leave_the_copy_with_the_budget(server, jane):  # noqa: F811
    """S11.4: a budget no longer shared takes its totals with it, and a key the source no
    longer sends is taken out."""
    from sqlalchemy import select

    from moolakata.links import copydb

    a = _account(jane)
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a]))["id"]
    engine = _copy_of(_change(server, ("budget", b)))
    with engine.begin() as conn:
        (viewer,) = set(conn.execute(select(copydb.Totals.c.viewer)).scalars())
        copyapply._apply_one(
            conn, {"totalsRemoved": [{"itemId": b, "viewer": viewer, "key": "plan"}]}, {}
        )
        keys = set(conn.execute(select(copydb.Totals.c.key)).scalars())
        assert keys and "plan" not in keys
        copyapply._apply_one(conn, {"narrowed": [{"id": b, "viewers": [viewer]}]}, {})
        assert not conn.execute(select(copydb.Totals)).all()
    engine = _copy_of(_change(server, ("budget", b)))
    with engine.begin() as conn:
        copyapply._apply_one(conn, {"removed": [b]}, {})
        assert not conn.execute(select(copydb.Totals)).all()
    engine = _copy_of(_change(server, ("budget", b)))
    with engine.begin() as conn:
        copyapply._apply_one(conn, {"full": True}, {})
        assert not conn.execute(select(copydb.Totals)).all()


def test_a_budgets_rows_name_the_accounts_it_is_built_from_by_their_ids(server, jane):  # noqa: F811
    """S10.3.4, S11.3: a budget's own rows (the accounts it counts and what pays and feeds them,
    a reserve's account, a payment to a card) name the owner's accounts by their ids, shared
    with its people or not; another's account shared with the owner only when it crosses as an
    item of its own, as the budget names it to no one else (R3.4): its row of the budget's
    accounts stays home, and a row naming it crosses without it."""
    from conftest import make_user

    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.budgets import BudgetAccount, BudgetLine, BudgetMove

    food = _category(server, "Food")
    a, hidden = _account(jane), _account(jane, "Card")
    bob = make_user(server, "bob")
    theirs = _add(server, Account, ownerId=bob.id, name="Bob's card", type="credit-card")
    b = _made(make(jane, "Bdgt", name="Household", method="envelope", accountIds=[a]))["id"]
    month = dt.date(2026, 3, 1)
    counted = _add(server, BudgetAccount, budgetId=b, accountId=hidden, paidFromId=a)
    fed = _add(server, BudgetAccount, budgetId=b, accountId=a, movedFromId=hidden)
    another = _add(server, BudgetAccount, budgetId=b, accountId=theirs, paidFromId=hidden)
    line = _add(server, BudgetLine, budgetId=b, categoryId=food, fromMonth=month,
                amount=Decimal(100), target=Decimal(500), heldInId=hidden)  # fmt: skip
    paid = _add(server, BudgetMove, budgetId=b, month=month, amount=Decimal(20), cardId=hidden)
    lent = _add(server, BudgetMove, budgetId=b, month=month, amount=Decimal(5), cardId=theirs)
    opened = _change(server, ("budget", b), ("account", a))
    rows = {r["key"]: r["row"] for r in _rows(opened) if r["itemId"] == b}
    assert (rows[counted]["accountId"], rows[counted]["paidFromId"]) == (hidden, a)
    assert (rows[fed]["accountId"], rows[fed]["movedFromId"]) == (a, hidden)
    assert rows[line]["heldInId"] == hidden and rows[paid]["cardId"] == hidden
    assert another not in rows and rows[lent]["cardId"] is None
    assert theirs not in str(opened)
    # Shared with the same people or not, the same.
    alone = _change(server, ("budget", b))
    assert {r["row"]["accountId"] for r in _rows(alone, "BudgetAccount")} == {a, hidden}


def test_a_budget_names_no_transaction_of_an_account_not_shared(server, jane):  # noqa: F811
    """S10.3.4, S11.3: a transaction the budget leaves out crosses only when its account is
    shared with the same people (the pair is its key); a move naming one (landed money) names
    it by a stand-in, so no id of that account's transactions appears in what crosses, though
    the account is named."""
    from moolakata.store.entities.budgets import BudgetLeaveOut, BudgetMove

    a, hidden = _account(jane), _account(jane, "Savings")
    t, h = _txn(jane, a), _txn(jane, hidden)
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a, hidden]))["id"]
    with server.db.tx(unscoped="test") as s:
        for x in (t, h):
            s.add(BudgetLeaveOut(budgetId=b, transactionId=x, createdAt=dt.datetime.now(dt.UTC)))
    month = dt.date(2026, 3, 1)
    landed = [
        _add(server, BudgetMove, budgetId=b, month=month, amount=Decimal(5), transactionId=x)
        for x in (t, h)
    ]
    opened = _change(server, ("budget", b), ("account", a))
    assert {r["row"]["transactionId"] for r in _rows(opened, "BudgetLeaveOuts")} == {t}
    moves = {r["key"]: r["row"]["transactionId"] for r in _rows(opened, "BudgetMove")}
    assert moves == {landed[0]: t, landed[1]: records.stand_in(b, h)}
    stood = records.stand_in(b, h)
    assert stood.startswith("~") and len(stood) == 13 and h not in str(opened)
    assert hidden in {r["row"]["accountId"] for r in _rows(opened, "BudgetAccount")}


def test_a_tax_book_names_every_account_it_counts(server, jane):  # noqa: F811
    """S10.3.4, S8.14.2: an account the book counts is named by its id, shared with the same
    people or not, and so is a dependent's account, as its panels name them."""
    from moolakata.store.entities.education import Person
    from moolakata.store.entities.taxes import TaxBookAccount, TaxBookDependent, TaxDependentAccount

    me = jane.get("/ui/api/session").json()["user"]["id"]
    a, hidden = _account(jane), _account(jane, "Kid's savings")
    book = _made(make(jane, "TaxBk", year=2026, filers=[me]))["id"]
    counted = {
        x: _add(server, TaxBookAccount, bookId=book, accountId=x, counted=True, addedById=me)
        for x in (a, hidden)
    }
    kid = _add(server, Person, ownerId=me, name="Kid", sex="female")
    dep = _add(server, TaxBookDependent, bookId=book, personId=kid, claimedAs="qualifying child")
    with server.db.tx(unscoped="test") as s:
        for x in (a, hidden):
            s.add(
                TaxDependentAccount(dependentId=dep, accountId=x, createdAt=dt.datetime.now(dt.UTC))
            )
    opened = _change(server, ("tax-book", book), ("account", a))
    rows = {r["key"]: r["row"]["accountId"] for r in _rows(opened, "TaxBookAccount")}
    assert rows == {counted[a]: a, counted[hidden]: hidden}
    assert {r["row"]["accountId"] for r in _rows(opened, "TaxDependentAccounts")} == {a, hidden}


def test_a_giving_plan_sends_its_organizations_and_its_years_donations(server, jane):  # noqa: F811
    """S11.3.1.4: the plan, its organizations and the donations of its year, none of another."""
    plan, gifts = _giving(jane, 2026, "1000")
    opened = _change(server, ("giving-plan", plan))
    assert _keys(opened, "GivingPlan") == {plan} and len(_rows(opened, "Organization")) == 1
    assert _keys(opened, "Donation") == {gifts[2026]}


def test_the_copy_holds_every_shared_kinds_rows(server, jane):  # noqa: F811
    """S11.9.1: the linked copy keeps each shared item's rows in the source's own schema, every
    kind's, as the change brought them, each under the item it came for."""
    import json

    from sqlalchemy import create_engine, select

    from moolakata.links import copydb

    me = jane.get("/ui/api/session").json()["user"]["id"]
    a = _account(jane)
    _txn(jane, a)
    ann, bob = _person(jane, "Ann Doe"), _person(jane, "Bob Doe", "male")
    plan, _, _ = _gift_plan(jane, server, "Lisa Doe", 2)
    giving, _ = _giving(jane, 2026, "500")
    shared = {
        "account": a,
        "person": ann,
        "gift-plan": plan["id"],
        "portfolio": _made(make(jane, "Portf", name="Mine", accountIds=[a]))["id"],
        "budget": _made(make(jane, "Bdgt", name="Household", accountIds=[a]))["id"],
        "tax-book": _made(make(jane, "TaxBk", year=2026, filers=[me]))["id"],
        "giving-plan": giving,
    }
    opened = _change(server, *shared.items(), ("person", bob))
    engine = create_engine("sqlite://")
    copydb.metadata.create_all(engine)
    with engine.begin() as conn:
        for part in opened:
            copyapply._apply_one(conn, part, {})
        held = conn.execute(select(copydb.Row.c.itemId, copydb.Row.c.tbl, copydb.Row.c.body)).all()
    own = {"account": "Account", "person": "Person", "gift-plan": "GiftPlan",
           "portfolio": "Portfolio", "budget": "Budget", "tax-book": "TaxBook",
           "giving-plan": "GivingPlan"}  # fmt: skip
    for kind, item in shared.items():
        mine = {(t, json.loads(b)["id"]) for i, t, b in held if i == item and t == own[kind]}
        assert mine == {(own[kind], item)}, kind
    sent = {(r["itemId"], r["table"], r["key"]) for r in _rows(opened)}
    assert len(held) == len(sent)  # every row sent is kept, once


def _files(opened) -> dict[str, dict]:
    return {f["id"]: f for p in opened for f in p["files"]}


def _removed(opened) -> set[str]:
    return {fid for p in opened for fid in p["filesRemoved"]}


def test_documents_files_are_found_by_changeseq_and_their_tick(server, jane):  # noqa: F811
    """S11.4.1, S11.5.1: a later change sends only a document attached since, never the files
    the peer has; a document detached is taken back; untick the share and every file it sent
    is taken back, tick it again and they go whole."""
    from edits import attach, detach

    from moolakata.store.entities.sharing import SHARE_ENTITIES

    a = _account(jane)
    t1, t2 = _txn(jane, a), _txn(jane, a, "2026-03-04")
    r1 = _document(jane, 10)
    attach(jane, r1, t1)
    link_id = _to_bart(server, ("account", a), receipts=(a,))
    peer = _paired(server, link_id)
    (first,) = _whole_change(server, link_id, peer, 0)
    assert set(_files([first])) == {r1}
    r2 = _document(jane, 11)
    attach(jane, r2, t2)
    (second,) = _whole_change(server, link_id, peer, first["upTo"])
    assert set(_files([second])) == {r2} and not _removed([second])
    detach(jane, r1, t1)
    (third,) = _whole_change(server, link_id, peer, second["upTo"])
    assert not _files([third]) and _removed([third]) == {r1}
    share = SHARE_ENTITIES["account"]
    with server.db.tx(unscoped="test") as s:
        for g in s.query(share).all():
            g.includeReceipts = False
    (off,) = _whole_change(server, link_id, peer, third["upTo"])
    assert not _files([off]) and _removed([off]) == {r2}
    with server.db.tx(unscoped="test") as s:
        for g in s.query(share).all():
            g.includeReceipts = True
    (on,) = _whole_change(server, link_id, peer, off["upTo"])
    assert set(_files([on])) == {r2}


def test_a_documents_meta_carries_its_public_tags_and_no_type(server, jane):  # noqa: F811
    """S9.6.1, S11.9.6.5: what was read from a document and its public tags cross with it, never
    a private tag and never its type, which the receiver finds from its bytes."""
    from edits import attach

    from moolakata.store.entities.documents import Document

    a = _account(jane)
    t = _txn(jane, a)
    rid = _document(jane, 12)
    attach(jane, rid, t)
    secret = tag(jane, "secret")

    def public_tag(name):
        op = {"op": "create", "entity": "Tag", "id": new_id("Tag"),
              "fields": {"name": name, "public": True}}  # fmt: skip
        return saved(jane.post("/ui/api/save", json={"ops": [op]}))["id"]

    public = [public_tag(name) for name in ("zoo", "home")]
    with server.db.tx(unscoped="test") as s:
        s.get(Document, rid).payee = "Corner Shop"
        for t_id in (secret, *public):
            s.execute(
                metadata.tables["DocumentTags"]
                .insert()
                .values(documentId=rid, tagId=t_id, createdAt=dt.datetime.now(dt.UTC))
            )
    (f,) = _files(_change(server, ("account", a), receipts=(a,))).values()
    assert f["meta"]["payee"] == "Corner Shop" and f["meta"]["transactionId"] == t
    # Its public tags by name; a private tag stays home.
    assert f["meta"]["tags"] == ["home", "zoo"]
    assert not {"type", "contentType", "mediaType"} & (set(f) | set(f["meta"]))
    assert f["thumbnail"] is None or f["thumbnail"].startswith("data:image/webp;base64,")


@pytest.mark.parametrize("ticked", [True, False])
def test_a_gifts_documents_files_cross_only_with_include_receipts(server, jane, ticked):  # noqa: F811
    """S11.5.1: a gift's documents' files cross when its plan includes receipts for its linked
    readers, and stay home when it doesn't."""
    plan, _, doc = _gift_plan(jane, server, "Meg Doe", 13)
    opened = _change(server, ("gift-plan", plan["id"]), receipts=(plan["id"],) if ticked else ())
    files = _files(opened)
    assert set(files) == ({doc} if ticked else set())
    if ticked:
        meta = files[doc]["meta"]
        assert files[doc]["itemId"] == plan["id"] and "transactionId" not in meta
        assert meta["kind"] == "receipt" and meta["giftId"].startswith("Gift_")


@pytest.mark.parametrize("ticked", [True, False])
def test_a_giving_plans_donation_documents_cross_with_include_receipts_for_its_year_alone(
    server,
    jane,  # noqa: F811
    ticked,
):
    """S11.3.1.4, S11.5.1: a donation's receipt crosses with the giving plan of the donation's
    year, named by its donation, while the plan's share includes receipts; one on a donation
    of another year stays home with that year's plan."""
    plan, _ = _giving(jane, 2026, "1000")
    church = _made(make(jane, "Orgzn", name="St. Mark's Parish"))["id"]
    docs, gifts = {}, {}
    for y in (2025, 2026):
        docs[y] = _document(jane, 40 + y % 10)
        made = make(jane, "Dnatn", date=f"{y}-05-01", kind="cash", organizationId=church,
                    amount="50", documentIds=[docs[y]])  # fmt: skip
        gifts[y] = _made(made)["id"]
    files = _files(_change(server, ("giving-plan", plan), receipts=(plan,) if ticked else ()))
    assert set(files) == ({docs[2026]} if ticked else set())
    if ticked:
        f = files[docs[2026]]
        assert f["itemId"] == plan and f["meta"]["kind"] == "receipt"
        assert f["meta"]["donationId"] == gifts[2026] and "transactionId" not in f["meta"]


def test_a_tax_books_files_are_named_by_form_and_issuer(server, jane):  # noqa: F811
    """S11.5.1: a tax book's document files with the tick, named by form and issuer, with no
    amount or transaction."""
    me = jane.get("/ui/api/session").json()["user"]["id"]
    book = _made(make(jane, "TaxBk", year=2026, filers=[me]))["id"]
    rid = _document(jane, 14)
    make(jane, "TxDoc", bookId=book, form="1099-INT", issuer="Bank", documentId=rid)
    (f,) = _files(_change(server, ("tax-book", book), receipts=(book,))).values()
    assert f["meta"]["payee"] == "1099-INT · Bank" and "amount" not in f["meta"]


class _Copy:
    """A link to Bart and Carl, and its copy as each change is applied to it in turn."""

    def __init__(self, server):
        from sqlalchemy import create_engine
        from test_link_serve import _directory, _link

        from moolakata.links import copydb

        self.server = server
        with server.db.tx(unscoped="test") as s:
            self.link_id = _link(s, "doe-parents")
            self.users = {n: u.id for n, u in _directory(s, self.link_id, "Bart", "Carl").items()}
        self.peer = _paired(server, self.link_id)
        self.have = 0
        self.engine = create_engine("sqlite://")
        copydb.metadata.create_all(self.engine)

    def share(self, kind: str, target: str, *names: str, receipts: bool = False) -> None:
        from test_link_serve import _at, _share

        with self.server.db.tx(unscoped="test") as s:
            for n in names:
                user = s.get(User, self.users[n])
                if kind == "gift-plan":
                    from moolakata.store.entities.education import GiftPlan, GiftPlanReader

                    s.add(GiftPlanReader(planId=target, userId=user.id, createdAt=_at(9)))
                    s.get(GiftPlan, target).includeReceipts = receipts
                else:
                    _share(s, kind, target, user, _at(9), includeReceipts=receipts)

    def unshare(self, kind: str, target: str, name: str) -> None:
        from moolakata.store.entities.sharing import SHARE_ENTITIES

        share = SHARE_ENTITIES[kind]
        with self.server.db.tx(unscoped="test") as s:
            for g in s.query(share).filter_by(targetId=target, userId=self.users[name]).all():
                s.delete(g)

    def pull(self) -> list[dict]:

        opened = _whole_change(self.server, self.link_id, self.peer, self.have)
        with self.engine.begin() as conn:
            for part in opened:
                copyapply._apply_one(conn, part, {})
        if opened:
            self.have = opened[-1]["upTo"]
        return opened

    def rows(self, table: str) -> set[tuple[str, str]]:
        from sqlalchemy import select

        from moolakata.links import copydb

        r = copydb.Row.c
        with self.engine.connect() as conn:
            got = conn.execute(select(r.itemId, r.key).where(r.tbl == table)).all()
        return {(i, k) for i, k in got}


def _related(server, a: str, b: str) -> str:
    p1, p2 = sorted((a, b))
    return _add(server, Relationship, person1Id=p1, person2Id=p2, relation="spouse")


def test_a_person_unshared_leaves_no_relationship_to_them_in_the_copy(server, jane):  # noqa: F811
    """S11.9.1, link-protocol.md §4.4.1: once one of two people is no longer shared, the
    relationship between them leaves the copy with them, the other sent whole again."""
    ann, bob = _person(jane, "Ann Doe"), _person(jane, "Bob Doe", "male")
    rel = _related(server, ann, bob)
    copy = _Copy(server)
    copy.share("person", ann, "Bart")
    copy.share("person", bob, "Bart")
    copy.pull()
    assert copy.rows("Relationship") == {(ann, rel), (bob, rel)}
    copy.unshare("person", bob, "Bart")
    (second,) = copy.pull()
    assert second["removed"] == [bob] and ann in second["whole"]
    assert copy.rows("Relationship") == set()
    assert copy.rows("Person") == {(ann, ann)}


def test_a_share_narrowed_leaves_no_relationship_its_people_no_longer_share(server, jane):  # noqa: F811
    """S11.3.1.1.2, S11.9.1: a relationship crosses while one of the viewer's people sees both;
    once the person who did is taken off one of them, it leaves the copy."""
    ann, bob = _person(jane, "Ann Doe"), _person(jane, "Bob Doe", "male")
    rel = _related(server, ann, bob)
    copy = _Copy(server)
    copy.share("person", ann, "Bart", "Carl")
    copy.share("person", bob, "Carl")
    copy.pull()
    assert copy.rows("Relationship") == {(ann, rel), (bob, rel)}
    copy.unshare("person", ann, "Carl")
    (second,) = copy.pull()
    assert set(second["whole"]) == {ann, bob}
    assert copy.rows("Relationship") == set()


def test_a_budget_goes_whole_when_an_account_it_counts_is_shared_or_unshared(server, jane):  # noqa: F811
    """S11.4.1: what a budget's rows name hangs on which accounts are shared, so it goes whole
    when that changes, and the copy holds the transaction it leaves out only while its account
    is shared too."""
    from moolakata.store.entities.budgets import BudgetLeaveOut

    a = _account(jane)
    t = _txn(jane, a)
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a]))["id"]
    with server.db.tx(unscoped="test") as s:
        s.add(BudgetLeaveOut(budgetId=b, transactionId=t, createdAt=dt.datetime.now(dt.UTC)))
    copy = _Copy(server)
    copy.share("budget", b, "Bart")
    copy.pull()
    assert copy.rows("BudgetLeaveOuts") == set()
    copy.share("account", a, "Bart")
    (second,) = copy.pull()
    assert b in second["whole"] and len(copy.rows("BudgetLeaveOuts")) == 1
    copy.unshare("account", a, "Bart")
    (third,) = copy.pull()
    assert third["removed"] == [a] and b in third["whole"]
    assert copy.rows("BudgetLeaveOuts") == set()


def test_an_items_files_are_named_removed_when_it_is_unshared(server, jane):  # noqa: F811
    """S11.5.1, link-protocol.md §4.4.1: an item taken off the link is removed, and its files
    with it, each named in `filesRemoved`, as the receiving server knows a file by its id alone
    and deletes it by that."""
    from edits import attach

    a, other = _account(jane), _account(jane, "Savings")
    rid = _document(jane, 13)
    attach(jane, rid, _txn(jane, a))
    copy = _Copy(server)
    copy.share("account", a, "Bart", receipts=True)
    copy.share("account", other, "Bart", receipts=True)
    (first,) = copy.pull()
    assert [f["id"] for f in first["files"]] == [rid]
    copy.unshare("account", a, "Bart")
    (second,) = copy.pull()
    assert second["removed"] == [a] and second["filesRemoved"] == [rid]


def test_an_item_reticked_holds_its_documents_only_while_ticked(server, jane):  # noqa: F811
    """S11.5.1, S11.9.1: a gift's documents' rows leave the copy when its plan stops including
    documents, and come back whole when it includes them again."""
    from moolakata.store.entities.education import GiftPlan

    plan, _, doc = _gift_plan(jane, server, "Lisa Doe", 21)
    copy = _Copy(server)
    copy.share("gift-plan", plan["id"], "Bart", receipts=True)
    copy.pull()
    assert copy.rows("Document") == {(plan["id"], doc)}

    def tick(on: bool):
        with server.db.tx(unscoped="test") as s:
            s.get(GiftPlan, plan["id"]).includeReceipts = on

    tick(False)
    (off,) = copy.pull()
    assert plan["id"] in off["whole"] and off["filesRemoved"] == [doc]
    assert copy.rows("Document") == set() and copy.rows("DocumentLink") == set()
    assert copy.rows("Gift"), "the rest of it is sent again"
    tick(True)
    copy.pull()
    assert copy.rows("Document") == {(plan["id"], doc)}


def test_an_unchanged_item_is_never_sent_whole_again(server, jane):  # noqa: F811
    """link-protocol.md §4.4.1: an item sent whole once, its people and tick as they were, sends
    only what changed after; the copy keeps the rest."""
    a = _account(jane)
    t = _txn(jane, a)
    copy = _Copy(server)
    copy.share("account", a, "Bart")
    copy.pull()
    _txn(jane, a, "2026-03-05")
    (second,) = copy.pull()
    assert second["whole"] == []
    assert (a, t) in copy.rows("Transaction") and len(copy.rows("Transaction")) == 2


@pytest.mark.parametrize(
    ("body", "takes"),
    [
        ({"change": {"upTo": 1, "asOf": "2026-03-01T00:00:00+00:00", "removed": ["Acct_x"]}}, True),
        ({"change": {"upTo": 1, "asOf": "2026-03-01T00:00:00+00:00", "rows": []}}, False),
        ({"refused": {"message": "change 7 fails its signature check"}}, True),
        ({"refused": "no"}, False),
        ({}, False),
    ],
)
def test_a_paused_link_takes_removals_or_word_of_a_refusal_alone(body, takes):
    """link-protocol.md §4.3.5, §4.3.6: a paused link's `deliver` takes a change of removals and
    narrowings alone, or word that the caller refused this side's change, nothing else."""
    from moolakata.links.routes import _paused_takes

    assert _paused_takes(body) is takes


def test_a_projection_sends_no_records(server, jane):  # noqa: F811
    """S11.3.1.5: a projection crosses as the source works it out, its document alone."""
    a = _account(jane)
    grow = {"target": 50000, "date": "2030-01-01", "monthly": 100, "fees": 0.1}
    pr = _made(make(jane, "Prjct", name="Grow", goal="savings",
                    builtOn={"kind": "accounts", "ids": [a]}, inputs=grow))["id"]  # fmt: skip
    opened = _change(server, ("projection", pr))
    assert not _rows(opened)
    assert any(d["path"] == f"/projections/{pr}" for p in opened for d in p["docs"])


@pytest.mark.parametrize(("receipts", "others"), [(False, False), (True, False), (False, True),
                                                  (True, True)])  # fmt: skip
def test_a_shares_ticks_send_the_documents_of_their_kinds_alone(server, jane, receipts, others):  # noqa: F811
    """S11.5.1 (#184): Include receipts sends the receipts an account's screens name (one on a
    transaction), Include documents every other kind (a contract kept on the account); with
    neither nothing crosses. Each file names its kind."""
    from edits import attach, edit

    a = _account(jane)
    receipt = _document(jane, 21)
    attach(jane, receipt, _txn(jane, a))
    contract = _document(jane, 22)
    assert edit(jane, "Docmt", f"/ui/api/documents/{contract}", kind="contract").status_code == 200
    attach(jane, contract, a, kind="account")
    files = _files(_change(server, ("account", a), receipts=(a,) if receipts else (),
                           documents=(a,) if others else ()))  # fmt: skip
    assert set(files) == {d for d, on in ((receipt, receipts), (contract, others)) if on}
    assert {f["meta"]["kind"] for f in files.values()} <= {"receipt", "contract"}
    if receipts:
        assert files[receipt]["meta"]["transactionId"].startswith("Txn_")


def test_a_ticks_kind_taken_off_takes_back_its_files_alone(server, jane):  # noqa: F811
    """S11.5.1: with both ticks a receipt and a contract cross; Include documents taken off
    takes back the contract, and the receipt stays."""
    from edits import attach, edit

    from moolakata.store.entities.sharing import SHARE_ENTITIES

    a = _account(jane)
    receipt = _document(jane, 23)
    attach(jane, receipt, _txn(jane, a))
    contract = _document(jane, 24)
    edit(jane, "Docmt", f"/ui/api/documents/{contract}", kind="contract")
    attach(jane, contract, a, kind="account")
    link_id = _to_bart(server, ("account", a), receipts=(a,), documents=(a,))
    peer = _paired(server, link_id)
    (first,) = _whole_change(server, link_id, peer, 0)
    assert set(_files([first])) == {receipt, contract}
    with server.db.tx(unscoped="test") as s:
        for g in s.query(SHARE_ENTITIES["account"]).all():
            g.includeDocuments = False
    later = _whole_change(server, link_id, peer, first["upTo"])
    assert _removed(later) == {contract} and receipt not in _removed(later)


def test_a_filed_document_shared_with_a_linked_person_crosses_file_and_all(server, jane):  # noqa: F811
    """S9.10, S11.5.1: a filed document is an item a link can share: shared with Bart, its file
    crosses with no tick, named by its kind, its item itself."""
    from edits import edit

    doc = _document(jane, 25)
    edit(jane, "Docmt", f"/ui/api/documents/{doc}", kind="certificate", filed=True)
    opened = _change(server, ("document", doc))
    assert [it["kind"] for p in opened for it in p["items"]] == ["document"]
    files = _files(opened)
    assert set(files) == {doc}
    assert files[doc]["itemId"] == doc and files[doc]["meta"]["kind"] == "certificate"


def test_a_persons_document_names_the_users_it_is_about(server, jane):  # noqa: F811
    """S11.5.1.2, link-protocol.md §4.4: a document shared on its own and kept on people who
    are users here crosses naming each of those users (`about`), by their ids in the
    directory, in the order it was kept on them; kept on a person who is no user, it names no
    one; kept on Jane later, a change sends it again naming her."""
    from conftest import make_user
    from edits import attach

    me = _jane_id(server)
    make_user(server, "john", sex="male")
    with server.db.read(unscoped="test") as s:
        john = next(u for u in s.query(User).all() if u.username == "john")
        john_id, his = john.id, john.personId
    mine = jane.get("/ui/api/profile").json()["personId"]
    other = _made(make(jane, "Persn", name="Lisa Doe", sex="female"))["id"]
    hers, theirs, ours = _document(jane, 28), _document(jane, 29), _document(jane, 30)
    attach(jane, hers, mine, kind="person")
    attach(jane, theirs, other, kind="person")
    for who in (other, mine):
        assert attach(jane, ours, who, kind="person").is_success
    # Then kept on John by him, whose person Jane only reads: as the row his save makes.
    with server.db.tx(unscoped="test: a row John's own save makes") as s:
        s.add(DocumentLink(linkedById=john_id, documentId=ours, kind="person", itemId=his))
    link_id = _to_bart(server, ("document", hers), ("document", theirs), ("document", ours))
    peer = _paired(server, link_id)
    (first,) = _whole_change(server, link_id, peer, 0)
    files = _files([first])
    assert files[hers]["meta"]["about"] == [me]
    assert files[ours]["meta"]["about"] == [me, john_id]
    assert "about" not in files[theirs]["meta"]
    attach(jane, theirs, mine, kind="person")
    later = _files(_whole_change(server, link_id, peer, first["upTo"]))
    assert set(later) == {theirs} and later[theirs]["meta"]["about"] == [me]


def test_a_batch_shared_with_a_linked_person_at_upload_crosses_file_and_all(server, jane):  # noqa: F811
    """S9.1.1, S11.5.1: the upload's Shared With offers each linked server's people beside the
    local users and groups; a batch shared with one at Read, as the dialog saves it, crosses
    that link, each document an item of its own, file and all, a receipt in the inbox and a
    filed paper alike."""
    from edits import create

    link_id = _to_bart(server)
    offered = jane.get("/ui/api/shares/grantees").json()
    (linked,) = offered["links"]
    assert linked["linkId"] == link_id and [u["displayName"] for u in linked["users"]] == ["Bart"]
    bart = linked["users"][0]["id"]
    receipt = _document(jane, 26)
    paper = jane.post("/ui/api/documents", data={"receipt": "false", "filed": "true"},
                      files={"file": ("p.png", png((27, 30, 30)))}).json()["id"]  # fmt: skip
    for doc in (receipt, paper):
        saved(create(jane, "DcShr", targetId=doc, userId=bart, allow="read"))
    (first,) = _whole_change(server, link_id, _paired(server, link_id), 0)
    assert sorted(it["id"] for it in first["items"] if it["kind"] == "document") == sorted(
        (receipt, paper)
    )
    files = _files([first])
    assert set(files) == {receipt, paper}
    assert all(files[d]["itemId"] == d for d in files)
    assert files[receipt]["meta"]["kind"] == "receipt"
