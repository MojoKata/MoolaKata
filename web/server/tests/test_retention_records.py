"""What a file's retention reads from the records it is attached to (requirements S14.10.2):
a split transaction's period, the longest of its live splits'; a transfer's, none; a deleted
buy's end, its date; and a deleted record's end, no later than its deletion, nor later than
its own end. Records are real, made through the API and the test worlds; `retention` is
read as Settings › Storage and the document dialog read it."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import attach, make, remove, save_settings, saved
from sqlalchemy import select
from test_accounts import add, new_account
from test_documents import png, upload

from moolakata import clock
from moolakata.documents import retention
from moolakata.store.entities.accounts import Category, Split
from moolakata.store.entities.documents import Document

T0 = dt.datetime(2033, 3, 1, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


@pytest.fixture
def jane(server, frozen):
    """Jane signed in on the fixed day, so her session is current then."""
    make_user(server, "jane")
    return sign_in(server, "jane")


def cats(c) -> dict[str, str]:
    return {x["path"]: x["id"] for x in c.get("/ui/api/categories").json()["items"]}


def keep(server, years: dict[str, int | None]) -> None:
    """Each category's own period, by id."""
    with server.db.tx(unscoped="test") as s:
        for cid, n in years.items():
            s.get(Category, cid).keepDocumentsYears = n


def document_on(c, txn_id, data):
    rid = upload(c, data).json()["id"]
    saved(attach(c, rid, txn_id))
    return rid


def shown(c, rid):
    d = c.get(f"/ui/api/documents/{rid}").json()
    return d["keptState"], d["keptWhy"]


def test_a_split_transactions_period_is_the_longest_of_its_live_splits(server, frozen):
    """S14.10.2: a transaction split across categories keeps its document for the longest of
    its splits' periods, named by that split's category; a split taken off counts for nothing,
    nor do another transaction's splits."""
    owner = make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane)
    ids = cats(jane)
    three = [ids["Food › Groceries"], ids["Food › Dining out"], ids["Health › Doctor"]]
    # A split taken off this one, and another transaction's, in a category kept for ever.
    unkept = ids["Personal › Clothing"]
    t = add(jane, a["id"], "-101.00", "2030-05-01", payee="Costco",
            splits=[{"categoryId": three[0], "amount": "-50.00"},
                    {"categoryId": three[1], "amount": "-30.00"},
                    {"categoryId": three[2], "amount": "-20.00"},
                    {"categoryId": unkept, "amount": "-1.00"}])  # fmt: skip
    add(jane, a["id"], "-9.00", "2030-05-02", payee="Gap",
        splits=[{"categoryId": unkept, "amount": "-9.00"}])  # fmt: skip
    with server.db.tx(unscoped="test") as s:
        live = list(s.scalars(select(Split).where(Split.transactionId == t["id"])))
        next(x for x in live if x.categoryId == unkept).mark_deleted(owner.id)
        # The splits come back in their ids' order, which is random: the longest period goes
        # to a split neither first in that order nor last by name, so neither stands in for
        # the rule.
        order = [x.categoryId for x in live if x.categoryId != unkept]
        names = {cid: s.get(Category, cid).name for cid in three}
    longest = next(x for x in order[1:] if names[x] != max(names.values()))
    keep(server, {unkept: None, **{x: 4 if x == longest else 2 for x in three}})
    rid = document_on(jane, t["id"], png((31, 32, 33)))
    assert shown(jane, rid) == (
        "until",
        f"Kept until May 2034: {names[longest]} keeps documents 4 years",
    )


def test_splits_kept_as_long_name_the_largest_amounts_category_then_the_first_by_name(server, jane):
    """S14.10.2: among splits kept equally long, the one of the largest amount names the
    period, its sign aside; among those of the same amount too, the first category by name.
    Read with the store's rows turned round as well, so no order it gives them in decides."""
    from test_documents_retention import in_both_row_orders

    a = new_account(jane)
    ids = cats(jane)
    dining, doctor = ids["Food › Dining out"], ids["Health › Doctor"]
    groceries = ids["Food › Groceries"]
    keep(server, {dining: 3, doctor: 3, groceries: 3})
    largest = add(jane, a["id"], "-100.00", "2030-05-01", payee="Costco",
                  splits=[{"categoryId": dining, "amount": "-30.00"},
                          {"categoryId": doctor, "amount": "-50.00"},
                          {"categoryId": groceries, "amount": "-20.00"}])  # fmt: skip
    tied = add(jane, a["id"], "-100.00", "2030-05-02", payee="Target",
               splits=[{"categoryId": doctor, "amount": "-40.00"},
                       {"categoryId": dining, "amount": "-40.00"},
                       {"categoryId": groceries, "amount": "-20.00"}])  # fmt: skip
    by_amount = document_on(jane, largest["id"], png((34, 35, 36)))
    by_name = document_on(jane, tied["id"], png((37, 38, 39)))
    for got in in_both_row_orders(server, lambda: (shown(jane, by_amount), shown(jane, by_name))):
        assert got == (
            ("until", "Kept until May 2033: Doctor keeps documents 3 years"),
            ("until", "Kept until May 2033: Dining out keeps documents 3 years"),
        )


def test_a_transfer_of_shares_has_no_period_even_with_a_category(server, jane):
    """S14.10.2: a transfer, matched or not (shares moved in from outside), has no period, so
    its document is kept for ever whatever category it carries."""
    a = new_account(jane, type="brokerage")
    groceries = cats(jane)["Food › Groceries"]
    keep(server, {groceries: 1})
    r = make(jane, "Txn", accountId=a["id"], date="2020-01-02", kind="transfer-in",
             symbol="VTI", quantity="10", amount="0.00", categoryId=groceries)  # fmt: skip
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["transferId"] is None and t["categoryId"] == groceries
    rid = document_on(jane, t["id"], png((41, 42, 43)))
    assert shown(jane, rid)[0] == "forever"


def test_a_deleted_buy_ended_on_its_date_not_at_its_deletion(server, jane):
    """S14.10.2: a buy's document is kept while its lot is open; the buy deleted, its lot goes
    with it, and the document's record ended on the buy's date (the earlier of its end and its
    deletion), never left open nor ended at the deletion."""
    a = new_account(jane, type="brokerage")
    groceries = cats(jane)["Food › Groceries"]
    keep(server, {groceries: 2})
    r = make(jane, "Txn", accountId=a["id"], date="2020-01-02", kind="buy", symbol="VTI",
             quantity="10", price="100", amount="-1000.00", categoryId=groceries)  # fmt: skip
    assert r.status_code == 200, r.text
    rid = document_on(jane, r.json()["id"], png((51, 52, 53)))
    assert shown(jane, rid)[0] == "open"
    saved(remove(jane, "Txn", jane.get(f"/ui/api/transactions/{r.json()['id']}").json(), True))
    with server.db.read(unscoped="test") as s:
        got = retention.retention(retention.Context(s), s.get(Document, rid))
    assert (got.state, got.until) == ("expired", dt.date(2022, 1, 2))


def test_a_deleted_accounts_statement_ends_at_the_earlier_of_its_close_and_deletion(
    server, frozen, admin_client
):
    """schema.md §6.2, S14.10.2: a statement with no period of its own ends when its account
    closes; the account deleted, at the deletion if that came first (one left open), and at
    the close if it came first."""
    from moolakata import documents
    from moolakata.store.entities.accounts import Account

    owner = make_user(server, "jane")
    c = sign_in(server, "jane")
    saved(save_settings(admin_client, {"keepStatementsYears": 3}))
    open_ = new_account(c, name="Open")
    closed = new_account(c, name="Closed", closedOn="2028-06-30")
    rids = {}
    for n, acct in enumerate((open_, closed)):
        rid = upload(c, png((61, 62, 63 + n))).json()["id"]
        with server.db.tx(unscoped="test") as s:
            documents.attach_account(s, owner.id, s.get(Document, rid), acct["id"])
        rids[acct["id"]] = rid
    assert shown(c, rids[open_["id"]])[0] == "open"
    with server.db.tx(unscoped="test") as s:
        for acct in (open_, closed):
            s.get(Account, acct["id"]).mark_deleted(owner.id)
    with server.db.read(unscoped="test") as s:
        ctx = retention.Context(s)
        got = {
            a: (x.state, x.until)
            for a, rid in rids.items()
            for x in [retention.retention(ctx, s.get(Document, rid))]
        }
    assert got == {
        open_["id"]: ("until", dt.date(2036, 3, 1)),
        closed["id"]: ("expired", dt.date(2031, 6, 30)),
    }
