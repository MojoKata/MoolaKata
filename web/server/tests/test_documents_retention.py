"""When a document's file expires (requirements S14.10.2, S14.10.3), at its edges: which record
sets the date and which the period, a gift's end, a document's account, a link taken away, and
the days exactly on the bounds."""

import datetime as dt
from functools import partial

import pytest
from conftest import make_user, sign_in
from edits import detach, drop, make, save_settings
from sqlalchemy import false, select
from test_accounts import add, new_account
from test_documents import png, upload
from test_retention import _linked, _reauth, cat, document_on, kept

from moolakata import clock
from moolakata.ids import SYSTEM
from moolakata.store.entities.documents import Document

T0 = dt.datetime(2033, 3, 1, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def in_both_row_orders(server, read):
    """`read()` twice: with SQLite's rows turned round where a query asks no order
    (`reverse_unordered_selects`), then as it gives them, so a result that leans on an order
    the store never promises differs in one of the two; the second leaves the connections as
    they were."""
    from sqlalchemy import event

    out = []
    for reverse in ("ON", "OFF"):

        def order(conn, reverse=reverse):
            conn.exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")

        event.listen(server.db.engine, "begin", order)
        try:
            out.append(read())
        finally:
            event.remove(server.db.engine, "begin", order)
    return out


def detail(c, rid: str) -> tuple:
    d = c.get(f"/ui/api/documents/{rid}").json()
    return d["keptState"], d["kept"], d["keptSoon"], d["keptWhy"]


def test_a_statement_of_an_account_not_there_is_kept_for_the_statements_period(
    server, frozen, admin_client
):
    """S14.10.2, S14.10.4: a statement whose account isn't there ended long ago, so it counts
    from its upload, and takes Statements' period: Settings › Storage counts it under
    Statements in the year it expires."""
    from moolakata.ids import new_id

    make_user(server, "jane")
    c = sign_in(server, "jane")
    rid = _linked(server, c, "account", new_id("Acct"))
    assert save_settings(admin_client, {"keepStatementsYears": 5}).status_code == 200
    assert detail(c, rid)[:3] == ("until", "Kept until Mar 2038", False)
    st = admin_client.get("/ui/api/settings/storage").json()
    assert [(y["year"], [x["category"] for x in y["categories"]]) for y in st["byYear"]] == [
        (2038, ["Statements"])
    ]


def test_a_gift_given_or_received_ends_at_the_later_of_its_occasion_and_its_purchase(
    server, frozen
):
    """S14.10.2: a gift received ends as one given does, at its occasion's year end; one
    bought after its occasion ends at its purchase."""
    from moolakata.ids import new_id
    from moolakata.store.entities.education import Gift

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    cid, _ = cat(server, "Groceries", 2)
    t = add(c, new_account(c)["id"], "-40.00", "2029-05-01", categoryId=cid)
    received, late = new_id("Gift"), new_id("Gift")
    with server.db.tx(unscoped="test") as s:
        s.add(Gift(id=received, ownerId=jane.id, description="Scarf", status="received",
                   occasionYear=2030, transactionId=t["id"]))  # fmt: skip
        s.add(Gift(id=late, ownerId=jane.id, description="Book", status="given",
                   occasionYear=2028, transactionId=t["id"]))  # fmt: skip
    assert kept(c, _linked(server, c, "gift", received)) == (
        "expired",
        "Expired Dec 2032, prunable",
    )
    assert kept(c, _linked(server, c, "gift", late, (4, 5, 6))) == (
        "expired",
        "Expired May 2031, prunable",
    ), "bought in May 2029, after its occasion's year"


def test_a_gift_with_no_purchase_is_kept_for_ever_without_asking_the_store_for_none(server, frozen):
    """S14.10.2: a gift with no transaction has no period, so its file is kept for ever. Its
    transaction isn't looked up by a null key, which SQLAlchemy warns may become an error."""
    import warnings

    from sqlalchemy.exc import SAWarning

    from moolakata.documents import retention
    from moolakata.ids import new_id
    from moolakata.store.entities.education import Gift

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    gid = new_id("Gift")
    with server.db.tx(unscoped="test") as s:
        s.add(Gift(id=gid, ownerId=jane.id, description="Scarf", status="given", occasionYear=2020))
    rid = _linked(server, c, "gift", gid)
    with server.db.read(unscoped="test") as s, warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        rt = retention.retention(retention.Context(s), s.get(Document, rid))
    assert rt == retention.Retention("forever")


def test_a_link_taken_away_no_longer_keeps_the_file(server, frozen):
    """S14.10.2: a file attached to nothing is kept for ever; a link taken away is not one it
    is attached to, though the server reads every row to work it out."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    cid, _ = cat(server, "Groceries", 1)
    t = add(c, new_account(c)["id"], "-12.00", "2030-01-02", categoryId=cid)
    rid = document_on(c, t["id"], png((3, 1, 4)))
    assert kept(c, rid)[0] == "expired"
    assert detach(c, rid, t["id"]).status_code == 200
    assert kept(c, rid) == ("forever", "Kept for ever")


def test_the_latest_end_and_the_longest_period_may_be_two_records(server, frozen):
    """S14.10.2: a file expires at the latest end plus the longest period, each whichever
    record has it, and the tooltip names the category with the longest."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    fuel, _ = cat(server, "Fuel", 3)
    groceries, _ = cat(server, "Groceries", 1)
    acct = new_account(c)
    early = add(c, acct["id"], "-30.00", "2029-01-10", categoryId=fuel)
    latest = add(c, acct["id"], "-20.00", "2031-06-01", categoryId=groceries)
    rid = document_on(c, early["id"], png((2, 7, 2)))
    r = make(c, "DcLnk", documentId=rid, kind="transaction", itemId=latest["id"])
    assert r.status_code == 200, r.text
    assert detail(c, rid) == (
        "until",
        "Kept until Jun 2034",
        False,
        "Kept until Jun 2034: Fuel keeps documents 3 years",
    )


def test_links_kept_as_long_are_named_by_a_stated_order_whatever_order_the_rows_come_in(
    server, frozen, admin_client
):
    """S14.10.2, S14.10.3: among links that keep the file for the same longest period, the
    tooltip names the one whose record ends latest, then the first category by name, then the
    link's id; among records still open, the first by name (Groceries before Statements),
    then the link's id. Never the order the database returns the links in: each document is
    read with its links turned round (`reverse_unordered_selects`) and as they come, and the
    later link is given the earlier id, so neither order matches the ids'."""
    from moolakata.documents import retention
    from moolakata.ids import new_id
    from moolakata.store.entities.documents import DocumentLink

    make_user(server, "jane")
    c = sign_in(server, "jane")
    assert save_settings(admin_client, {"keepStatementsYears": 3}).status_code == 200
    fuel, _ = cat(server, "Fuel", 3)
    groceries, _ = cat(server, "Groceries", 3)
    acct = new_account(c, name="Checking")
    loan = new_account(c, name="Mortgage", type="mortgage")
    brokerage = new_account(c, name="Brokerage", type="brokerage")

    def txn(day, cid):
        return add(c, acct["id"], "-10.00", day, categoryId=cid)["id"]

    buy = make(c, "Txn", accountId=brokerage["id"], date="2030-01-02", kind="buy", symbol="VTI",
               quantity="10", price="100", amount="-1000.00", categoryId=groceries)  # fmt: skip
    assert buy.status_code == 200, buy.text

    def document(color, *links):
        """A document on `links` (kind, record), the later link with the earlier id."""
        rid = upload(c, png(color)).json()["id"]
        ids = sorted((new_id("DcLnk") for _ in links), reverse=True)
        with server.db.tx(unscoped="test") as s:
            for link_id, (kind, item) in zip(ids, links, strict=True):
                s.add(
                    DocumentLink(
                        linkedById=SYSTEM, id=link_id, documentId=rid, kind=kind, itemId=item
                    )
                )
        return rid, ids

    later = document((9, 1, 1), ("transaction", txn("2029-01-10", fuel)),
                    ("transaction", txn("2031-06-01", groceries)))  # fmt: skip
    by_name = document((9, 1, 2), ("transaction", txn("2031-06-01", groceries)),
                      ("transaction", txn("2031-06-01", fuel)))  # fmt: skip
    by_id = document((9, 1, 3), ("transaction", txn("2031-06-01", groceries)),
                    ("transaction", txn("2031-06-01", groceries)))  # fmt: skip
    name_not_id = document((9, 1, 6), ("transaction", txn("2031-06-01", fuel)),
                          ("transaction", txn("2031-06-01", groceries)))  # fmt: skip
    open_by_name = document((9, 1, 4), ("transaction", buy.json()["id"]),
                           ("account", loan["id"]))  # fmt: skip
    open_by_id = document((9, 1, 5), ("account", acct["id"]), ("account", loan["id"]))
    documents = (later, by_name, by_id, open_by_name, open_by_id, name_not_id)

    def read():
        with server.db.read(unscoped="test: the order the links are read in") as s:
            ctx = retention.Context(s)
            return [retention.retention(ctx, s.get(Document, rid)) for rid, _ in documents]

    back, ahead = in_both_row_orders(server, read)
    until = dt.date(2034, 6, 1)
    assert back == ahead
    kept_until = partial(retention.Retention, "until", until, years=3)
    assert back == [
        kept_until(category="Groceries", link=later[1][1]),
        kept_until(category="Fuel", link=by_name[1][1]),
        kept_until(category="Groceries", link=by_id[1][1]),
        retention.Retention("open", openWhat="the lot"),
        retention.Retention(
            "open",
            openWhat="the loan",
            category="Statements",
            years=3,
            link=open_by_id[1][1],
            document=True,
        ),
        kept_until(category="Fuel", link=name_not_id[1][0]),  # by name, the later id
    ]


@pytest.mark.parametrize(
    ("day", "state", "label", "soon"),
    [
        ("2030-03-01", "expired", "Expired Mar 2033, prunable", False),  # until today
        ("2030-03-02", "until", "Kept until Mar 2033", True),
        ("2030-05-30", "until", "Kept until May 2033", True),  # until in exactly 90 days
        ("2030-05-31", "until", "Kept until May 2033", False),  # in 91
    ],
)
def test_a_file_expires_on_its_day_and_is_soon_from_90_days_before(
    server, frozen, day, state, label, soon
):
    """S14.10.2, S14.10.3: an expiry counts from its day, so a file whose period ends today
    has expired; the warning shows from 90 days before, that day included."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    cid, _ = cat(server, "Groceries", 3)
    t = add(c, new_account(c)["id"], "-10.00", day, categoryId=cid)
    rid = document_on(c, t["id"], png((5, 3, 5)))
    assert detail(c, rid)[:3] == (state, label, soon)


def test_a_document_on_an_account_is_kept_while_it_is_open_then_the_statements_period(
    server, frozen, admin_client
):
    """S14.10.1.2, S9.3: a document on an account that isn't a statement is kept while the
    account is open (the loan, for a loan's), then for Statements' period from its closing;
    what sets it is that link, Statements, and its years."""
    from moolakata.documents import retention
    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.documents import DocumentLink

    make_user(server, "jane")
    c = sign_in(server, "jane")
    assert save_settings(admin_client, {"keepStatementsYears": 5}).status_code == 200
    checking = new_account(c, name="Checking")
    loan = new_account(c, name="Mortgage", type="mortgage")
    on_checking = upload(c, png((6, 6, 1))).json()["id"]
    on_loan = upload(c, png((6, 6, 2))).json()["id"]
    for rid, acct in ((on_checking, checking), (on_loan, loan)):
        r = make(c, "DcLnk", documentId=rid, kind="account", itemId=acct["id"])
        assert r.status_code == 200, r.text
    assert detail(c, on_checking) == (
        "open",
        "Kept while the account is open",
        False,
        "Kept while the account is open, then Statements' 5 years",
    )

    def found(rid):
        with server.db.read(unscoped="test") as s:
            link = s.scalar(select(DocumentLink.id).where(DocumentLink.documentId == rid))
            return retention.retention(retention.Context(s), s.get(Document, rid)), link

    rt, link = found(on_loan)
    assert rt == retention.Retention(
        "open", openWhat="the loan", category="Statements", years=5, link=link, document=True
    )
    with server.db.tx(unscoped="test") as s:
        s.get(Account, loan["id"]).closedOn = dt.date(2027, 6, 30)
    rt, link = found(on_loan)
    assert rt == retention.Retention(
        "expired", dt.date(2032, 6, 30), category="Statements", years=5, link=link, document=True
    )
    assert detail(c, on_loan)[3] == (
        "Expired Jun 2032: Statements keeps a loan's documents 5 years after it is paid off"
    )


def test_storage_counts_each_file_once_in_its_part_its_category_and_its_year(
    server, frozen, admin_client
):
    """S14.10.4: Settings › Storage adds up every file in its part (expired, later, for ever,
    deleted documents', no record's), each category's expired files and each coming year's; a
    file several documents share counts once; a pruned file counts in none, only in the files
    pruned before; so the parts add up to the folder's size."""
    import os

    from moolakata.documents import file_path, retention

    make_user(server, "jane")
    make_user(server, "john")
    c, john = sign_in(server, "jane"), sign_in(server, "john")
    groceries, _ = cat(server, "Groceries", 1)
    fuel, _ = cat(server, "Fuel", 3)
    acct = new_account(c)

    def on(day, cid, color):
        return document_on(c, add(c, acct["id"], "-9.00", day, categoryId=cid)["id"], png(color))

    pruned = on("2030-01-02", groceries, (1, 1, 1))
    expired = [on("2030-01-02", groceries, (2, 1, 1)), on("2030-02-03", groceries, (2, 2, 1))]
    later = [on("2031-06-01", fuel, (3, 1, 1)), on("2031-07-01", fuel, (3, 2, 1))]
    forever = [upload(who, png((4, 1, 1))).json()["id"] for who in (c, john)]  # one file
    gone = [upload(who, png((5, 1, 1))).json()["id"] for who in (c, john)]  # one file
    gone.append(upload(c, png((5, 2, 1))).json()["id"])
    for rid, who in zip(gone, (c, john, c), strict=True):
        assert drop(who, "Docmt", f"/ui/api/documents/{rid}").status_code == 200
    folder = server.config.documents_dir
    (folder / ("1" * 32 + ".mkr")).write_bytes(b"stray")
    (folder / ("2" * 32 + ".mkr")).write_bytes(b"strayer")
    with server.db.read(unscoped="test") as s:

        def size(*ids):
            return sum(os.path.getsize(file_path(folder, s.get(Document, r).fileId)) for r in ids)

        sizes = {
            "expired": size(*expired),
            "later": size(*later),
            "forever": size(forever[0]),
            "gone": size(gone[0], gone[2]),
        }
    st = admin_client.get("/ui/api/settings/storage").json()
    assert st["pruned"] == 0, "none pruned yet"
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, pruned)
        files = retention.mark_pruned(s, [r], r.ownerId)
    assert retention.remove_pruned(server, files) > 0

    def look():
        with server.db.read(unscoped="test: the order the count reads the documents in") as s:
            first = s.scalars(select(Document).where(Document.deleted == false())).first().id
        return first, admin_client.get("/ui/api/settings/storage").json()

    # The pruned file passed over leaves the rest to be counted, wherever it comes.
    (first, st), (first_back, st_back) = in_both_row_orders(server, look)
    assert first != first_back, "the documents are read in two orders"
    assert st_back == st
    parts = ("expired", "later", "forever", "deleted", "orphans")
    assert {k: st[k] for k in (*parts, "pruned", "byYear", "expiredBy")} == {
        "expired": {"files": 2, "bytes": sizes["expired"]},
        "later": {"files": 2, "bytes": sizes["later"]},
        "forever": {"files": 2, "bytes": sizes["forever"]},
        "deleted": {"files": 3, "bytes": sizes["gone"]},
        "orphans": {"files": 2, "bytes": 12},
        "pruned": 1,
        "byYear": [
            {
                "year": 2034,
                "categories": [{"category": "Fuel", "files": 2, "bytes": sizes["later"]}],
            }
        ],
        "expiredBy": [{"category": "Groceries", "files": 2, "bytes": sizes["expired"]}],
    }
    assert sum(st[k]["bytes"] for k in parts) == st["documentsBytes"]
    # Counted as of the day asked: by the end of 2034 the Fuel files have expired too.
    with server.db.read(unscoped="test") as s:
        on_day = retention.storage(s, folder, dt.date(2034, 12, 31))
    assert (on_day.expired.files, on_day.later.files, on_day.byYear) == (4, 0, {})


def test_storage_counts_the_documents_after_a_pruned_one_newest_first(server, frozen):
    """S14.10.4: a pruned file counts in no part, and the documents read after it are still
    counted: the newest pruned, the one before it is kept for ever."""
    from moolakata.documents import retention

    make_user(server, "jane")
    c = sign_in(server, "jane")
    upload(c, png((6, 1, 1)))
    newest = upload(c, png((6, 2, 1))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, newest)
        files = retention.mark_pruned(s, [r], r.ownerId)
    assert retention.remove_pruned(server, files) > 0
    with server.db.read(unscoped="test") as s:
        st = retention.storage(s, server.config.documents_dir)
    assert (st.pruned, st.forever.files, st.expired.files, st.later.files) == (1, 1, 0, 0)


def test_a_file_a_pruned_document_and_deleted_ones_name_is_the_deleted_documents(
    server, frozen, admin_client
):
    """S14.10.4, S14.10.5, S9.7: a file a live document needed stays when another document over
    it is pruned; once that live one is deleted too, the file is the deleted documents' part,
    and Prune removes it: the pruned document keeps no file and needs none."""
    from moolakata.documents import file_path, retention

    make_user(server, "jane")
    make_user(server, "john")
    c, john = sign_in(server, "jane"), sign_in(server, "john")
    cid, _ = cat(server, "Groceries", 1)
    t = add(c, new_account(c)["id"], "-12.00", "2030-01-02", categoryId=cid)
    rid = document_on(c, t["id"], png((8, 1, 8)))
    his = upload(john, png((8, 1, 8))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, rid)
        path = file_path(server.config.documents_dir, r.fileId)
        assert retention.mark_pruned(s, [r], r.ownerId) == set(), "John's still needs it"
    assert drop(john, "Docmt", f"/ui/api/documents/{his}").status_code == 200
    st = admin_client.get("/ui/api/settings/storage").json()
    assert st["deleted"] == {"files": 1, "bytes": path.stat().st_size}
    _reauth(server)
    r = admin_client.post(
        "/ui/api/settings/storage/prune", json={"categories": [], "deleted": True, "count": 1}
    )
    assert r.status_code == 200, r.text
    assert r.json()["files"] == 1 and not path.exists()


def test_removing_orphans_keeps_every_file_a_document_names_however_old(
    server, frozen, admin_client
):
    """S14.6, S16.17: *Remove orphans* removes only the files no document names, a deleted
    one's included, even once they are all older than the sweep's grace."""
    import os
    import time

    from moolakata.documents import file_path

    make_user(server, "jane")
    c = sign_in(server, "jane")
    live = upload(c, png((7, 1, 7))).json()["id"]
    gone = upload(c, png((7, 2, 7))).json()["id"]
    assert drop(c, "Docmt", f"/ui/api/documents/{gone}").status_code == 200
    folder = server.config.documents_dir
    stray = folder / ("3" * 32 + ".mkr")
    stray.write_bytes(b"stray")
    with server.db.read(unscoped="test") as s:
        named = [file_path(folder, s.get(Document, r).fileId) for r in (live, gone)]
    day_ago = time.time() - 86400
    for p in (*named, stray):
        os.utime(p, (day_ago, day_ago))
    _reauth(server)
    r = admin_client.post("/ui/api/settings/storage/orphans/remove")
    assert r.status_code == 200, r.text
    assert r.json() == {"files": 1, "bytes": 5}
    assert not stray.exists() and all(p.exists() for p in named)


def test_a_file_a_write_left_under_its_temporary_name_is_one_no_record_names(
    server, frozen, admin_client
):
    """S14.10.4, S14.10.5: a file written under its temporary name and never renamed (the
    server stopped mid-write) is counted among the files no record names, and *Remove* takes
    it once it is older than the grace, as it does any other; a younger one stays, as a write
    under way may still be making it."""
    import os
    import time

    make_user(server, "jane")
    c = sign_in(server, "jane")
    upload(c, png((7, 3, 7)))
    folder = server.config.documents_dir
    left = folder / ("4" * 32 + ".tmp")
    left.write_bytes(b"half a file")
    writing = folder / ("5" * 32 + ".tmp")
    writing.write_bytes(b"half")
    day_ago = time.time() - 86400
    os.utime(left, (day_ago, day_ago))
    assert admin_client.get("/ui/api/settings/storage").json()["orphans"] == {
        "files": 2,
        "bytes": 15,
    }
    _reauth(server)
    r = admin_client.post("/ui/api/settings/storage/orphans/remove")
    assert r.status_code == 200, r.text
    assert r.json() == {"files": 1, "bytes": 11}
    assert not left.exists() and writing.exists()


def test_a_prune_takes_only_the_expired_files_of_the_categories_ticked(
    server, frozen, admin_client
):
    """S14.10.5: Prune removes the expired files of the categories ticked, none of another
    category nor one of a ticked category not yet expired, and records in Activity the bytes
    the files took, a file already lost from the folder taking none."""
    import json

    from moolakata.documents import file_path
    from moolakata.store.entities.core import Activity

    make_user(server, "jane")
    c = sign_in(server, "jane")
    groceries, _ = cat(server, "Groceries", 1)
    fuel, _ = cat(server, "Fuel", 3)
    acct = new_account(c)

    def on(day, cid, data):
        return document_on(c, add(c, acct["id"], "-9.00", day, categoryId=cid)["id"], data)

    ticked = [
        on("2030-01-02", groceries, png((1, 2, 3), (60, 90))),
        on("2030-02-03", groceries, png((1, 2, 4), (120, 90))),
        on("2030-03-04", groceries, png((1, 2, 5))),  # its file lost below
    ]
    fuel_expired = on("2029-01-02", fuel, png((6, 1, 1)))  # until 2032
    not_yet = on("2032-12-01", groceries, png((6, 2, 1)))  # until Dec 2033
    folder = server.config.documents_dir
    with server.db.read(unscoped="test") as s:
        paths = {
            r: file_path(folder, s.get(Document, r).fileId)
            for r in (*ticked, fuel_expired, not_yet)
        }
    paths[ticked[2]].unlink()
    sizes = [paths[r].stat().st_size for r in ticked[:2]]
    assert sizes[0] != sizes[1]
    _reauth(server)
    body = {"categories": ["Groceries"], "deleted": False, "count": 3}
    r = admin_client.post("/ui/api/settings/storage/prune", json=body)
    assert r.status_code == 200, r.text
    assert r.json() == {"files": 3, "bytes": sum(sizes)}
    with server.db.read(unscoped="test") as s:
        (act,) = s.scalars(select(Activity).where(Activity.kind == "files.pruned"))
        detail = json.loads(act.detail)
        pruned = {r for r in paths if s.get(Document, r).filePrunedAt is not None}
    assert detail == {
        "files": 3,
        "bytes": sum(sizes),
        "categories": ["Groceries"],
        "deleted": False,
    }
    assert pruned == set(ticked)
    assert [paths[r].exists() for r in (*ticked, fuel_expired, not_yet)] == [
        False,
        False,
        False,
        True,
        True,
    ]


def test_the_prunable_files_are_every_expired_one_on_the_day_asked_and_deleted_ones_if_asked(
    server, frozen
):
    """S14.10.5: with no category named, every expired file is prunable, whatever its
    category, and none not yet expired; one expiring by the day asked is prunable on it; the
    files only deleted documents name only when asked for."""
    from moolakata.documents import retention

    make_user(server, "jane")
    c = sign_in(server, "jane")
    groceries, _ = cat(server, "Groceries", 1)
    fuel, _ = cat(server, "Fuel", 3)
    acct = new_account(c)

    def on(day, cid, color):
        return document_on(c, add(c, acct["id"], "-9.00", day, categoryId=cid)["id"], png(color))

    expired = {on("2030-01-02", groceries, (5, 5, 1)), on("2029-01-02", fuel, (5, 5, 2))}
    by_june = on("2032-06-01", groceries, (5, 5, 3))  # until 1 Jun 2033
    gone = upload(c, png((5, 5, 4))).json()["id"]
    assert drop(c, "Docmt", f"/ui/api/documents/{gone}").status_code == 200

    def ids(rows):
        return {r.id for r in rows}

    with server.db.read(unscoped="test") as s:
        assert ids(retention.prunable(s, None)) == expired
        assert ids(retention.prunable(s, None, deleted=True)) == expired | {gone}
        assert ids(retention.prunable(s, None, today=dt.date(2033, 6, 1))) == expired | {by_june}


def test_a_document_keeps_when_and_by_whom_its_file_was_first_pruned(server, frozen):
    """S14.10.5: a document pruned while another live one still needed its file shows *File
    pruned* on the day it was, by whoever did it, when that file goes with a later prune."""
    from moolakata.documents import retention

    make_user(server, "jane")
    make_user(server, "john")
    c, john = sign_in(server, "jane"), sign_in(server, "john")
    hers = upload(c, png((6, 6, 1))).json()["id"]
    his = upload(john, png((6, 6, 1))).json()["id"]  # the same file
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, hers)
        assert retention.mark_pruned(s, [r], r.ownerId) == set(), "John's still needs it"
    with server.db.read(unscoped="test") as s:
        r = s.get(Document, hers)
        first = (r.filePrunedAt, r.filePrunedById)
    assert drop(john, "Docmt", f"/ui/api/documents/{his}").status_code == 200
    clock.fix(T0 + dt.timedelta(days=1))
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, his)
        assert retention.mark_pruned(s, [r], r.ownerId) == {r.fileId}
    with server.db.read(unscoped="test") as s:
        r, h = s.get(Document, hers), s.get(Document, his)
        assert (r.filePrunedAt, r.filePrunedById) == first
        assert (h.filePrunedAt, h.filePrunedById) != first, "the later prune's own"


def test_a_prune_removes_every_file_no_live_document_needs_whichever_it_meets_first(server, frozen):
    """S14.10.5: of the files a prune's documents name, those a live document still needs stay
    and every other goes, whichever order they come in; one named again before the removal
    stays too, and the bytes freed are the rest's."""
    import os

    from moolakata.documents import file_path, retention

    make_user(server, "jane")
    make_user(server, "john")
    c, john = sign_in(server, "jane"), sign_in(server, "john")
    # Several of each, so whatever order a set gives the files in, a file still needed comes
    # before one that isn't (all of one before all of the other: 1 in 12,870).
    shared = [upload(c, png((7, n, 1))).json()["id"] for n in range(8)]
    for n in range(8):
        upload(john, png((7, n, 1)))  # his keep each needed
    own = [upload(c, png((7, n, 2), (60 + 9 * n, 90))).json()["id"] for n in range(8)]
    with server.db.tx(unscoped="test") as s:
        rows = [s.get(Document, r) for r in (*shared, *own)]
        files = retention.mark_pruned(s, rows, rows[0].ownerId)
        own_files = {s.get(Document, r).fileId: r for r in own}
        shared_files = {s.get(Document, r).fileId for r in shared}
    assert files == set(own_files)
    # The first the removal meets (it goes in order) is named again before it.
    again = min(files)
    with server.db.tx(unscoped="test") as s:
        back = s.get(Document, own_files[again])
        back.filePrunedAt = back.filePrunedById = None
    folder = server.config.documents_dir
    rest = files - {again}
    sizes = [os.path.getsize(file_path(folder, f)) for f in rest]
    assert retention.remove_pruned(server, files) == sum(sizes)
    assert file_path(folder, again).exists()
    assert all(file_path(folder, f).exists() for f in shared_files)
    assert not any(file_path(folder, f).exists() for f in rest)
