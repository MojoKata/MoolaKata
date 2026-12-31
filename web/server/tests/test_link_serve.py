"""What this server sends a linked server (requirements S11.3, S11.4, S11.5): the items shared
with that link's live people, each named and owned as its screens show it, and the documents
their screens read, each as its viewer would read it here."""

import datetime as dt
import re

import pytest
from conftest import make_user, sign_in
from edits import attach, giving_plan, make, remove, saved
from sqlalchemy import select

from moolakata import clock, exactjson, ids
from moolakata import words as msg
from moolakata.ids import SYSTEM
from moolakata.store.entities.users import User
from moolakata.store.tables.shares import CLASSES

READ = CLASSES["read"]


def _link(s, name: str) -> str:
    from moolakata.store.entities.links import Link

    row = Link(
        createdById=SYSTEM,
        id=ids.new_id("Link"),
        state="active",
        address="https://peer.test",
        role="inviter",
        peerName=name,
    )
    s.add(row)
    s.flush()
    return row.id


def _directory(s, link_id: str, *names: str) -> dict[str, User]:
    """The peer's users as its directory names them, kept here as remote users by name."""
    from moolakata.links import manage
    from moolakata.store.entities.links import Link

    users = [{"id": n.lower(), "username": n.lower(), "displayName": n} for n in names]
    manage.apply_directory(s, s.get(Link, link_id), {"users": users})
    return {u.displayName: u for u in s.scalars(select(User).where(User.linkId == link_id))}


def _share(s, kind: str, target: str, user: User, at: dt.datetime, **kw) -> None:
    from moolakata.store.entities.sharing import SHARE_ENTITIES
    from moolakata.store.tables.shares import SHARES

    s.add(
        SHARE_ENTITIES[kind](
            id=ids.new_id(SHARES[kind].info["prefix"]),
            targetId=target,
            accessClassId=kw.pop("access", READ),
            userId=user.id,
            createdAt=at,
            **{"createdById": SYSTEM, **kw},
        )
    )


def _at(hour: int) -> dt.datetime:
    return dt.datetime(2026, 11, 1, hour, 30, tzinfo=dt.UTC)


def _sent(srv, link_id: str) -> tuple[dict, set[str]]:
    from moolakata.links import serve

    items, people = serve.shared_items(srv, link_id)
    got = {
        i.id: (i.kind, i.name, i.ownerName, i.sharedAt, i.viewers, i.includeReceipts)
        for i in items.values()
    }
    return got, {u.remoteId for u in people.values()}


def test_a_link_is_sent_what_its_live_people_may_read_each_named_and_owned_as_shown(server):
    """S11.3, S11.5: an item crosses when it is shared at Read with a person of this link who is
    neither removed nor inactive, as one item naming each of them, shared since its share was
    made; a giving plan is named as the Share dialog names it, and a person System made is
    owned by System (S10.1.10). A gift plan crosses to the linked readers it names, named by
    its occasion and receivers and owned by its givers, since it named them; one for one of
    that server's own people never crosses (S7.8.5)."""
    from moolakata import people
    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.education import (
        GiftPlan,
        GiftPlanGiver,
        GiftPlanReader,
        GiftPlanReceiver,
        Person,
    )
    from moolakata.store.entities.giving import GivingPlan

    make_user(server, "jane")
    make_user(server, "bob")
    with server.db.tx(unscoped="test") as s:
        jane, bob = (
            s.scalars(select(User).where(User.username == n)).one() for n in ("jane", "bob")
        )
        ours, theirs = _link(s, "doe-parents"), _link(s, "doe-cousins")
        _directory(s, ours, "Bart", "Lisa", "Maggie", "Homer")
        remote = _directory(s, ours, "Bart", "Lisa", "Homer")  # Maggie removed there
        remote["Homer"].active = False
        patty = _directory(s, theirs, "Patty")["Patty"]
        bart, lisa = remote["Bart"], remote["Lisa"]

        def account(name: str) -> str:
            a = Account(id=ids.new_id("Acct"), ownerId=jane.id, name=name, type="checking")
            s.add(a)
            return a.id

        checking = account("Checking")
        _share(s, "account", checking, bart, _at(9))
        _share(s, "account", checking, lisa, _at(9), includeReceipts=True)
        _share(s, "account", checking, bob, _at(9))  # a local reader is no one's on the link
        _share(s, "account", account("Savings"), patty, _at(9))  # the other link's
        _share(s, "account", account("Maggie's"), remote["Maggie"], _at(9))
        _share(s, "account", account("Homer's"), remote["Homer"], _at(9))

        giving = GivingPlan(id=ids.new_id("GvPln"), ownerId=jane.id, year=2025)
        grandma = people.make(s, "Grandma", "female", jane.id)
        # A person no user owns, as a user's own person is (S10.10.1).
        abe = Person(ownerId=SYSTEM, id=ids.new_id("Persn"), name="Abe", sex="male")
        s.add_all([giving, abe])
        s.flush()

        def gift_plan(receiver: str, reader: User) -> str:
            gp = GiftPlan(id=ids.new_id("GfPln"), occasion="birthday")
            s.add(gp)
            s.flush()
            s.add_all([
                GiftPlanReceiver(planId=gp.id, personId=receiver, createdAt=_at(11)),
                GiftPlanGiver(planId=gp.id, userId=jane.id, createdAt=_at(11)),
                GiftPlanReader(planId=gp.id, userId=reader.id, createdAt=_at(11)),
            ])  # fmt: skip
            return gp.id

        for_grandma = gift_plan(grandma.id, bart)
        gift_plan(bart.personId, lisa)
        _share(s, "giving-plan", giving.id, lisa, _at(10))
        _share(s, "person", abe.id, bart, _at(12))
        ids_ = (checking, giving.id, for_grandma, abe.id)

    got, names = _sent(server, ours)
    checking, giving, for_grandma, abe = ids_
    assert got == {
        checking: ("account", "Checking", "Jane", _at(9).isoformat(), {"bart", "lisa"}, True),
        giving: ("giving-plan", "Giving plan 2025", "Jane", _at(10).isoformat(), {"lisa"}, False),
        for_grandma: (
            "gift-plan",
            "Grandma's birthday",
            "Jane",
            _at(11).isoformat(),
            {"bart"},
            False,
        ),
        abe: ("person", "Abe", "System", _at(12).isoformat(), {"bart"}, False),
    }
    assert names == {"bart", "lisa"}


def test_an_item_since_deleted_is_never_sent_even_if_handed_over(server, monkeypatch):
    """S11.3: a deleted item never crosses, though its share is still live, and the items
    shared after it still do. Kept as a second guard behind `sharing.item`'s own refusal: the
    stand-in hands the deleted row over."""
    from moolakata import sharing
    from moolakata.store.entities.accounts import Account

    make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        jane = s.scalars(select(User).where(User.username == "jane")).one()
        ours = _link(s, "doe-parents")
        bart = _directory(s, ours, "Bart")["Bart"]
        kept = Account(id=ids.new_id("Acct"), ownerId=jane.id, name="Checking", type="checking")
        gone = Account(id=ids.new_id("Acct"), ownerId=jane.id, name="Savings", type="savings")
        gone.mark_deleted(SYSTEM)
        s.add_all([kept, gone])
        _share(s, "account", gone.id, bart, _at(8))
        _share(s, "account", kept.id, bart, _at(9))
        kept_id = kept.id

    monkeypatch.setattr(sharing, "item", lambda s, kind, item_id: s.get(Account, item_id))
    got, _ = _sent(server, ours)
    assert list(got) == [kept_id]


def _gift_plans(s, jane: User):
    """A gift plan for a person of `jane`'s, named by occasion, its givers and its readers each
    named at a moment: its id."""
    from moolakata import people
    from moolakata.store.entities.education import (
        GiftPlan,
        GiftPlanGiver,
        GiftPlanReader,
        GiftPlanReceiver,
    )

    grandma = people.make(s, "Grandma", "female", jane.id)

    def plan(occasion: str, readers: list[tuple[User, int]], givers=(jane,), receiver=None) -> str:
        gp = GiftPlan(id=ids.new_id("GfPln"), occasion=occasion)
        s.add(gp)
        s.flush()
        s.add(GiftPlanReceiver(planId=gp.id, personId=receiver or grandma.id, createdAt=_at(8)))
        s.add_all([GiftPlanGiver(planId=gp.id, userId=g.id, createdAt=_at(8)) for g in givers])
        s.add_all([GiftPlanReader(planId=gp.id, userId=u.id, createdAt=_at(h)) for u, h in readers])
        s.flush()
        return gp.id

    return plan


def test_a_gift_plan_crosses_to_this_links_readers_alone_each_as_their_view_reads_it(server):
    """S7.8.5, S11.5.2: a gift plan crosses to the readers of this link it names, the oldest
    named first: one a local user reads never crosses, one for a user of that server never
    crosses and holds back none named after it, and one with no giver who is a user here is
    owned by no one known ("?")."""
    make_user(server, "jane")
    make_user(server, "bob")
    with server.db.tx(unscoped="test") as s:
        jane, bob = (
            s.scalars(select(User).where(User.username == n)).one() for n in ("jane", "bob")
        )
        ours = _link(s, "doe-parents")
        remote = _directory(s, ours, "Bart", "Lisa")
        bart, lisa = remote["Bart"], remote["Lisa"]
        plan = _gift_plans(s, jane)
        # A local user named a reader too (no save makes one: readers are a link's users),
        # here also a giver, so they read it: still no one's on the link.
        plan("birthday", [(bob, 8)], givers=(jane, bob))
        plan("wedding", [(lisa, 9)], receiver=bart.personId)  # for one of that server's
        birthday = plan("birthday", [(lisa, 10)])
        unknown = plan("wedding", [(bart, 11)], givers=())
    got, _ = _sent(server, ours)
    assert got == {
        birthday: ("gift-plan", "Grandma's birthday", "Jane", _at(10).isoformat(), {"lisa"},
                   False),
        unknown: ("gift-plan", "Grandma's wedding anniversary", "?", _at(11).isoformat(), {"bart"},
                  False),
    }  # fmt: skip


def test_a_gift_plans_reader_taken_off_is_never_sent_even_if_its_view_lets_them_read(
    server, monkeypatch
):
    """S7.8.5: a reader taken off a gift plan no longer reads it, so it doesn't cross to them.
    Kept as a second guard behind the access view's own: the stand-in lets every reader
    read."""
    from moolakata import access
    from moolakata.store.entities.education import GiftPlanReader

    make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        jane = s.scalars(select(User).where(User.username == "jane")).one()
        ours = _link(s, "doe-parents")
        lisa = _directory(s, ours, "Lisa")["Lisa"]
        gone = _gift_plans(s, jane)("birthday", [(lisa, 9)])
        s.scalars(select(GiftPlanReader).where(GiftPlanReader.planId == gone)).one().mark_deleted(
            SYSTEM
        )
    monkeypatch.setattr(access, "perms", lambda s, entity, row_id, user_id: object())
    got, _ = _sent(server, ours)
    assert got == {}


# A day in June, so a plan for 2026 is this year's and one for 2025 another year's.
T0 = dt.datetime(2026, 6, 15, 12, tzinfo=dt.UTC)


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane")
    yield sign_in(server, "jane")
    clock.fix(None)


def _made(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def _to_bart(
    server,
    *shared: tuple[str, str],
    receipts: tuple[str, ...] = (),
    documents: tuple[str, ...] = (),
) -> str:
    """A link whose one person, Bart, reads each (kind, id) shared, with Include receipts ticked
    for those in `receipts` and Include documents for those in `documents`: the link's id. A
    gift plan names him as its linked reader (S7.8.5)."""
    from moolakata.store.entities.education import GiftPlan, GiftPlanReader

    with server.db.tx(unscoped="test") as s:
        ours = _link(s, "doe-parents")
        bart = _directory(s, ours, "Bart")["Bart"]
        for kind, item_id in shared:
            if kind == "gift-plan":
                s.add(GiftPlanReader(planId=item_id, userId=bart.id, createdAt=_at(9)))
                s.get(GiftPlan, item_id).includeReceipts = item_id in receipts
                s.get(GiftPlan, item_id).includeDocuments = item_id in documents
                continue
            _share(s, kind, item_id, bart, _at(9), includeReceipts=item_id in receipts,
                   includeDocuments=item_id in documents)  # fmt: skip
    return ours


def _api_docs(server, link_id: str) -> dict[str, dict[str, object]]:
    """What the link sends Bart: each item's documents by path, numbers read back as numbers."""
    from moolakata.links import serve

    _, docs = serve.work_out(server, link_id)
    out: dict[str, dict[str, object]] = {}
    for (item, path, viewer), doc in docs.items():
        if path.startswith("file:"):
            continue  # a file is the link's, for no one person (S11.5.1)
        assert viewer == "bart"
        out.setdefault(item, {})[path] = exactjson.loads(exactjson.dumps(doc))
    return out


def test_each_kind_sends_the_documents_its_screens_read_as_its_viewer_reads_them(server, jane):
    """S11.4, S11.3.1: an item travels with every document its linked screens read, each this
    server's answer for the viewer: an account's details, value over time, holdings
    and whole history (a page from its start holding every transaction); a portfolio's, a
    budget's, a tax book's and a projection's own."""
    me = jane.get("/ui/api/session").json()["user"]["id"]
    a = _made(make(jane, "Acct", name="Checking", type="checking", openingBalance="100.00",
                   openingDate="2026-01-01"))  # fmt: skip
    first, second = (
        _made(make(jane, "Txn", accountId=a["id"], date=d, amount=x))["id"]
        for d, x in (("2026-02-01", "-10.00"), ("2026-03-01", "-20.00"))
    )
    p = _made(make(jane, "Portf", name="Mine", accountIds=[a["id"]]))
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a["id"]]))
    t = _made(make(jane, "TaxBk", year=2025, filers=[me]))
    grow = {"target": 50000, "date": "2030-01-01", "monthly": 100, "fees": 0.1}
    pr = _made(make(jane, "Prjct", name="Grow", goal="savings",
                    builtOn={"kind": "accounts", "ids": [a["id"]]}, inputs=grow))  # fmt: skip
    kinds = (("account", a), ("portfolio", p), ("budget", b), ("tax-book", t), ("projection", pr))
    got = _api_docs(server, _to_bart(server, *((k, x["id"]) for k, x in kinds)))

    ai, pi, bi, ti, ri = (x["id"] for _, x in kinds)
    # Each item's row (path "") is `_rows`' to send; these are the documents its screens read. A
    # budget's figures cross as its monthly totals instead, the copy working them out (S7.3.10).
    months = {k for k in got[bi] if k.startswith("totals:month:")}
    assert months
    assert {item: set(docs) - {""} - months for item, docs in got.items()} == {
        ai: {f"/accounts/{ai}", f"/accounts/{ai}/series?range=All",
             f"/accounts/{ai}/holdings", f"/transactions?account={ai}"},
        pi: {f"/portfolios/{pi}", f"/portfolios/{pi}/holdings", f"/portfolios/{pi}/returns",
             f"/portfolios/{pi}/series?range=All"},
        bi: {"totals:plan", "totals:recurring"},
        ti: {f"/tax-books/{ti}", f"/tax-books/{ti}/panels"},
        ri: {f"/projections/{ri}"},
    }  # fmt: skip
    account = got[ai]
    assert account[f"/accounts/{ai}"]["id"] == ai
    assert account[f"/accounts/{ai}/series?range=All"]["points"]
    assert account[f"/accounts/{ai}/holdings"]["total"] == exactjson.loads("70.00")
    history = account[f"/transactions?account={ai}"]
    assert [x["id"] for x in history["items"]] == [second, first]
    assert (history["total"], history["offset"]) == (2, 0)
    assert history["limit"] >= history["total"]
    book = got[ti]
    assert (book[f"/tax-books/{ti}"]["id"], book[f"/tax-books/{ti}"]["year"]) == (ti, 2025)
    assert book[f"/tax-books/{ti}/panels"]["year"] == 2025
    assert got[pi][f"/portfolios/{pi}"]["id"] == pi
    assert got[ri][f"/projections/{ri}"]["id"] == ri


def test_a_portfolios_and_gift_plans_documents_are_its_screens_answers(server, jane):
    """S11.4, S11.3.1: a portfolio's holdings, returns and value over time, a budget's recurring
    payments and a gift plan's years each travel as this server answers them, here as their
    owner reads them, their viewer reading everything they do (the plan's with Include
    documents, so nothing stays home)."""
    a = _made(make(jane, "Acct", name="Checking", type="checking", openingBalance="100.00",
                   openingDate="2026-01-01"))  # fmt: skip
    _made(make(jane, "Txn", accountId=a["id"], date="2026-02-01", amount="-10.00"))
    p = _made(make(jane, "Portf", name="Mine", accountIds=[a["id"]]))["id"]
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a["id"]]))["id"]
    g = _made(make(jane, "GfPln", name="Lisa Doe", sex="female"))["id"]
    shared = (("account", a["id"]), ("portfolio", p), ("budget", b), ("gift-plan", g))
    got = _api_docs(server, _to_bart(server, *shared, receipts=(g,)))
    paths = (f"/portfolios/{p}/holdings", f"/portfolios/{p}/returns",
             f"/portfolios/{p}/series?range=All", f"/budgets/{b}/recurring",
             f"/gift-plans/{g}/years")  # fmt: skip
    for path in paths:
        item = path.split("/")[2]
        own = jane.get("/ui/api" + path)
        assert own.status_code == 200, own.text
        # A budget's recurring payments cross among its totals (S11.3.1.2).
        sent = got[item].get(path) or got[item]["totals:recurring"]
        want = exactjson.loads(own.content)
        if isinstance(want, dict) and "limit" in want:  # a list: sent whole, as one page
            want, sent = want["items"], sent["items"]
        assert sent == want, path


def _giving(jane, year: int, amount: str) -> tuple[str, dict[int, str]]:
    """Jane's plan for `year`, and a donation of hers in each of 2025 and 2026, by year."""
    plan = saved(giving_plan(jane, year, targetKind="amount", amount=amount))["id"]
    bank = _made(make(jane, "Orgzn", name="Food Bank"))["id"]
    gifts = {
        y: _made(make(jane, "Dnatn", date=f"{y}-03-01", kind="cash", organizationId=bank,
                      amount="100"))["id"]
        for y in (2025, 2026)
    }  # fmt: skip
    return plan, gifts


def test_a_giving_plan_sends_its_owners_giving_never_its_viewers(server, jane):
    """S7.9.1, S11.4: a shared giving plan crosses as the plan itself and the donations it
    counts, its owner's, though its viewer has none of their own."""
    plan, gifts = _giving(jane, 2026, "5000")
    got = _api_docs(server, _to_bart(server, ("giving-plan", plan)))[plan]
    by_route = {path.split("?")[0]: doc for path, doc in got.items()}
    assert set(by_route) == {"", "/giving", "/giving/donations"}
    assert (by_route[""]["id"], by_route[""]["year"]) == (plan, 2026)
    assert by_route["/giving"]["plan"]["id"] == plan
    assert [x["id"] for x in by_route["/giving/donations"]["items"]] == [gifts[2026]]


def test_a_giving_plan_travels_under_its_own_year(server, jane):
    """S7.9.1, S11.4: a giving plan's documents are its year's, kept under that year's paths
    as its linked Giving screen asks for them, whatever year it is now: its row names it."""
    plan, gifts = _giving(jane, 2025, "4000")
    got = _api_docs(server, _to_bart(server, ("giving-plan", plan)))
    assert set(got.get(plan, {})) == {"", "/giving?year=2025", "/giving/donations?year=2025"}
    assert got[plan][""]["year"] == 2025
    assert got[plan]["/giving?year=2025"]["plan"]["id"] == plan
    assert [x["id"] for x in got[plan]["/giving/donations?year=2025"]["items"]] == [gifts[2025]]


def _document(jane, shade: int) -> str:
    """A new document of Jane's: an image of its own shade, since the same file uploaded again is
    the document already kept."""
    from test_documents import png

    image = png(color=(shade, 30, 30))
    up = jane.post(
        "/ui/api/documents", files={"file": ("r.png", image, "application/octet-stream")}
    )
    assert up.status_code == 201, up.text
    return up.json()["id"]


def test_each_shared_item_crosses_with_its_row_as_its_list_shows_its_viewer(server, jane):
    """S11.3.1, S11.4: an item travels with its row (path "") as its kind's list answers its
    viewer here: an account's, a portfolio's, a budget's, a projection's and a gift plan's."""
    a = _made(make(jane, "Acct", name="Checking", type="checking", openingBalance="100.00",
                   openingDate="2026-01-01"))  # fmt: skip
    p = _made(make(jane, "Portf", name="Mine", accountIds=[a["id"]]))
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a["id"]]))
    grow = {"target": 50000, "date": "2030-01-01", "monthly": 100, "fees": 0.1}
    pr = _made(make(jane, "Prjct", name="Grow", goal="savings",
                    builtOn={"kind": "accounts", "ids": [a["id"]]}, inputs=grow))  # fmt: skip
    g = _made(make(jane, "GfPln", name="Lisa Doe", sex="female"))
    kinds = (("account", a), ("portfolio", p), ("budget", b), ("projection", pr), ("gift-plan", g))
    got = _api_docs(server, _to_bart(server, *((k, x["id"]) for k, x in kinds)))
    assert {i: (got[i][""]["id"], got[i][""].get("name")) for i in got} == {
        a["id"]: (a["id"], "Checking"),
        p["id"]: (p["id"], "Mine"),
        b["id"]: (b["id"], "Household"),
        pr["id"]: (pr["id"], "Grow"),
        g["id"]: (g["id"], None),  # a birthday plan has no name of its own
    }
    assert got[g["id"]][""]["title"] == "Lisa Doe's birthday"


def test_a_shared_tax_book_crosses_with_its_row(server, jane):
    """S11.3.1.3, S11.4: a tax book travels as its own rows, the book's among them: its row as
    the tax books' list shows it to its viewer here."""
    me = jane.get("/ui/api/session").json()["user"]["id"]
    t = _made(make(jane, "TaxBk", year=2025, filers=[me]))
    got = _api_docs(server, _to_bart(server, ("tax-book", t["id"])))
    assert (got[t["id"]][""]["id"], got[t["id"]][""]["year"]) == (t["id"], 2025)


def test_documents_are_for_the_links_people_here_and_its_items_as_they_are_now(server, jane):
    """S11.3: a link's documents are worked out for its people here, as the items are when
    they are worked out: none for a person who has left the link since its items were read,
    and no monthly totals for a budget deleted since."""
    from moolakata.links import serve
    from moolakata.store.entities.budgets import Budget

    a = _made(make(jane, "Acct", name="Checking", type="checking"))["id"]
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[a]))["id"]
    link_id = _to_bart(server, ("account", a), ("budget", b))
    items, _ = serve.shared_items(server, link_id)
    assert any(p.startswith(serve.TOTALS) for i, p, _ in serve.doc_keys(server, link_id, items))
    items[a].viewers.add("lisa")  # a person of the link's who has left it since
    with server.db.tx(unscoped="test") as s:
        s.get(Budget, b).mark_deleted(SYSTEM)
    keyed = serve.doc_keys(server, link_id, items)
    assert {v for _, _, v in keyed} == {"bart"}
    assert {(i, p) for i, p, _ in keyed if p.startswith(serve.TOTALS)} == set()


def test_a_gifts_documents_cross_only_with_include_receipts(server, jane):
    """S11.3.1.1.3, S11.5.1: a gift plan's gifts cross with their documents when it includes
    documents for its linked readers, and with none when it doesn't."""
    plans = {n: _made(make(jane, "GfPln", name=n, sex="female")) for n in ("Lisa Doe", "Meg Doe")}
    docs = {}
    for shade, (n, plan) in enumerate(plans.items()):
        docs[n] = _document(jane, shade)
        _made(make(jane, "Gift", description=f"For {n}", planId=plan["id"],
                   people=plan["receivers"], status="given", occasionYear=2026, cost="40.00",
                   documentIds=[docs[n]]))  # fmt: skip
    lisa, meg = plans["Lisa Doe"]["id"], plans["Meg Doe"]["id"]
    ours = _to_bart(server, ("gift-plan", lisa), ("gift-plan", meg), receipts=(lisa,))
    got = _api_docs(server, ours)
    sent = {
        i: [
            (x["description"], [d["id"] for d in x["documents"]])
            for x in got[i][f"/gifts?plan={i}"]["items"]
        ]
        for i in (lisa, meg)
    }
    assert sent == {lisa: [("For Lisa Doe", [docs["Lisa Doe"]])], meg: [("For Meg Doe", [])]}


def test_an_items_files_are_sent_for_the_item_not_for_one_viewer(server, jane):
    """S11.5.1, S11.4: an account's documents and a tax book's document files cross with
    Include receipts as the item's, kept for no one viewer (viewer ""), so taking one of its
    people off never reads as its files being taken back."""
    from moolakata.links import serve

    me = jane.get("/ui/api/session").json()["user"]["id"]
    a = _made(make(jane, "Acct", name="Checking", type="checking", openingBalance="100.00",
                   openingDate="2026-01-01"))  # fmt: skip
    t = _made(make(jane, "Txn", accountId=a["id"], date="2026-02-01", amount="-10.00"))
    document = _document(jane, 0)
    saved(attach(jane, document, t["id"]))
    book = _made(make(jane, "TaxBk", year=2025, filers=[me]))
    form = _document(jane, 1)
    _made(make(jane, "TxDoc", bookId=book["id"], form="W-2", issuer="Acme Corp", documentId=form))
    ours = _to_bart(server, ("account", a["id"]), ("tax-book", book["id"]),
                    receipts=(a["id"], book["id"]))  # fmt: skip
    _, docs = serve.work_out(server, ours)
    files = {k: v["id"] for k, v in docs.items() if k[1].startswith("file:")}
    assert files == {
        (a["id"], f"file:{document}", ""): document,
        (book["id"], f"file:{form}", ""): form,
    }


def _in_both_row_orders(server, read):
    """`read()` twice: with SQLite's rows turned round where a query asks no order
    (`reverse_unordered_selects`), then as it gives them, so a result that leans on the order
    the store happens to give differs in one of the two; the second leaves the connections as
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


def _upload(jane, name: str, data: bytes) -> dict:
    """A document of Jane's uploaded from `data`: its id, the file's length and its hash."""
    import hashlib

    up = jane.post("/ui/api/documents", files={"file": (name, data, "application/octet-stream")})
    assert up.status_code == 201, up.text
    return {"id": up.json()["id"], "length": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _stated(got: list[dict], want: list[dict]) -> list[dict]:
    """Each file sent, by id, as far as the test states it, its meta too: a key it doesn't
    state isn't pinned."""
    want = sorted(want, key=lambda f: f["id"])
    out = []
    for f, w in zip(sorted(got, key=lambda f: f["id"]), want, strict=True):
        out.append({k: f[k] for k in w} | {"meta": {k: f["meta"][k] for k in w["meta"]}})
    return out


def test_an_accounts_documents_cross_with_their_files_and_what_was_read_from_them(server, jane):
    """S11.5.1, S14.10.6: an account's documents cross as those attached to its live
    transactions and to the account itself, each with its file's length and hash, its
    thumbnail as an image's data URL the other server keeps (S11.9.6.5), and what was read from
    it: its date, amount, payee and text, and the transaction it is attached to, each None
    where none is known. A document detached, pruned or deleted, or attached only to a deleted
    transaction or to another account or its transactions, stays home; whatever order the
    store gives the links in, none of them stops the rest crossing."""
    import base64

    from edits import detach, edit, remove
    from test_documents import png

    from moolakata.documents import retention
    from moolakata.links import copyapply, serve
    from moolakata.store.entities.documents import Document

    me = jane.get("/ui/api/session").json()["user"]["id"]
    opened = {"type": "checking", "openingBalance": "100.00", "openingDate": "2026-01-01"}
    a, b = (_made(make(jane, "Acct", name=n, **opened))["id"] for n in ("Checking", "Savings"))
    spent, more, gone, theirs = (
        _made(make(jane, "Txn", accountId=acct, date="2026-02-01", amount="-10.00"))
        for acct in (a, a, a, b)
    )
    read = _upload(jane, "read.png", png(color=(1, 30, 30)))
    # A PDF with no page to draw keeps no thumbnail (S9.5).
    bare = _upload(jane, "bare.pdf", b"%PDF-1.4\n%no page\n")
    stay = {
        n: _upload(jane, f"{n}.png", png(color=(10 + k, 30, 30)))["id"]
        for k, n in enumerate(("detached", "gone", "pruned", "deleted", "theirs", "savings"))
    }
    for document, item, kind in (
        (read["id"], spent["id"], "transaction"),
        (bare["id"], a, "account"),
        (stay["detached"], more["id"], "transaction"),
        (stay["gone"], gone["id"], "transaction"),
        (stay["pruned"], more["id"], "transaction"),
        (stay["deleted"], more["id"], "transaction"),
        (stay["theirs"], theirs["id"], "transaction"),
        (stay["savings"], b, "account"),
    ):
        saved(attach(jane, document, item, kind))
    saved(edit(jane, "Docmt", f"/ui/api/documents/{read['id']}", date="2026-01-31",
               amount="10.00", payee="Corner Shop"))  # fmt: skip
    saved(detach(jane, stay["detached"], more["id"]))
    saved(remove(jane, "Txn", jane.get(f"/ui/api/transactions/{gone['id']}").json(), True))
    with server.db.tx(unscoped="test") as s:
        # The text is the reader's, written by its worker (S9.8).
        s.get(Document, read["id"]).text = "CORNER SHOP 10.00"
        retention.mark_pruned(s, [s.get(Document, stay["pruned"])], me)
        # A document is deleted only once nothing links to it (S9.7): a deleted one still attached
        # is made by hand, for the check behind that refusal.
        deleted = s.get(Document, stay["deleted"])
        deleted.deletedAt, deleted.deletedById = clock.now(), me
    thumbnail = jane.get(f"/ui/api/documents/{read['id']}/thumbnail").content

    for got in _in_both_row_orders(server, lambda: serve.document_files(server, a)):
        got = sorted(got, key=lambda f: f["id"])
        url = {f["id"]: f.pop("thumbnail") for f in got}
        assert url[bare["id"]] is None
        assert copyapply.THUMBNAIL.fullmatch(url[read["id"]])
        assert base64.b64decode(url[read["id"]].split(",", 1)[1]) == thumbnail
        known = {"date": "2026-01-31", "amount": "10.00", "payee": "Corner Shop",
                 "text": "CORNER SHOP 10.00", "transactionId": spent["id"]}  # fmt: skip
        unknown = dict.fromkeys(("date", "amount", "payee", "text", "transactionId"))
        want = [
            {**read, "itemId": a, "meta": known},
            {**bare, "itemId": a, "meta": unknown},
        ]
        assert _stated(got, want) == sorted(want, key=lambda f: f["id"])


def test_a_documents_thumbnail_crosses_named_as_the_webp_it_is(server, jane):
    """S9.5, S11.5.1: a thumbnail is a small WebP image, and the data URL it crosses as says so."""
    from moolakata.links import serve

    a = _made(make(jane, "Acct", name="Checking", type="checking", openingBalance="100.00",
                   openingDate="2026-01-01"))  # fmt: skip
    document = _document(jane, 0)
    saved(attach(jane, document, a["id"], "account"))
    (sent,) = serve.document_files(server, a["id"])
    assert sent["thumbnail"].startswith("data:image/webp;base64,")


def test_a_file_crosses_with_no_type_the_receiver_finds_that_from_its_bytes(server, jane):
    """link-protocol.md §4.4: a change's files carry their id, item, length, hash, thumbnail
    and what was read from them, but no type."""
    from test_documents import png

    from moolakata.links import serve

    me = jane.get("/ui/api/session").json()["user"]["id"]
    a = _made(make(jane, "Acct", name="Checking", type="checking", openingBalance="100.00",
                   openingDate="2026-01-01"))  # fmt: skip
    saved(attach(jane, _document(jane, 0), a["id"], "account"))
    book = _made(make(jane, "TaxBk", year=2025, filers=[me]))["id"]
    _filed(jane, book, "W-2", "Acme Corp", _upload(jane, "w2.png", png(color=(2, 30, 30)))["id"])
    for (f,) in (serve.document_files(server, a["id"]), serve.tax_document_files(server, book)):
        assert set(f) == {"id", "itemId", "length", "sha256", "thumbnail", "meta"}


def _filed(jane, book_id: str, form: str, issuer: str | None, document: str | None) -> str:
    """A document of the book's, `form` from `issuer`, its file `document`: its id."""
    book = make(jane, "TxDoc", bookId=book_id, form=form, issuer=issuer, documentId=document)
    return next(d["id"] for d in book.parent()["received"] if d["form"] == form)


def test_a_tax_books_document_files_cross_named_by_form_and_issuer_with_what_was_read(server, jane):
    """S11.5.1, S14.10.6: a tax book's document files cross as those of its live documents,
    each named by its form and issuer, with its file's length and hash, its thumbnail as an
    image's data URL the other server keeps (S11.9.6.5), and the date and text read from it,
    each None where none is known. A file pruned or deleted, or of a deleted document or
    another book's, stays home; whatever order the store gives the documents in, none of them
    stops the rest crossing."""
    import base64

    from edits import edit
    from test_documents import png

    from moolakata.documents import retention
    from moolakata.links import copyapply, serve
    from moolakata.store.entities.documents import Document

    me = jane.get("/ui/api/session").json()["user"]["id"]
    book, other = (_made(make(jane, "TaxBk", year=y, filers=[me]))["id"] for y in (2025, 2024))
    read = _upload(jane, "w2.png", png(color=(2, 30, 30)))
    # A PDF with no page to draw keeps no thumbnail (S9.5).
    bare = _upload(jane, "1099.pdf", b"%PDF-1.4\n%no page\n")
    stay = {
        n: _upload(jane, f"{n}.png", png(color=(20 + k, 30, 30)))["id"]
        for k, n in enumerate(("gone", "pruned", "deleted", "other"))
    }
    _filed(jane, book, "W-2", "Acme Corp", read["id"])
    _filed(jane, book, "1099-INT", None, bare["id"])
    _filed(jane, book, "1098", "Rocket", None)
    gone = _filed(jane, book, "1099-DIV", "Fund Co", stay["gone"])
    _filed(jane, book, "1099-B", "Broker Co", stay["pruned"])
    _filed(jane, book, "1099-R", "Pension Co", stay["deleted"])
    _filed(jane, other, "W-2", "Acme Corp", stay["other"])
    saved(edit(jane, "Docmt", f"/ui/api/documents/{read['id']}", date="2026-01-31"))
    (doc,) = (
        d for d in jane.get(f"/ui/api/tax-books/{book}").json()["received"] if d["id"] == gone
    )
    saved(remove(jane, "TxDoc", doc))
    with server.db.tx(unscoped="test") as s:
        # The text is the reader's, written by its worker (S9.8).
        s.get(Document, read["id"]).text = "W-2 WAGE AND TAX STATEMENT"
        retention.mark_pruned(s, [s.get(Document, stay["pruned"])], me)
        # A document is deleted only once nothing links to it (S9.7): a deleted one still a
        # document's file is made by hand, for the check behind that refusal.
        deleted = s.get(Document, stay["deleted"])
        deleted.deletedAt, deleted.deletedById = clock.now(), me
    thumbnail = jane.get(f"/ui/api/documents/{read['id']}/thumbnail").content

    for got in _in_both_row_orders(server, lambda: serve.tax_document_files(server, book)):
        got = sorted(got, key=lambda f: f["id"])
        url = {f["id"]: f.pop("thumbnail") for f in got}
        assert url[bare["id"]] is None
        assert copyapply.THUMBNAIL.fullmatch(url[read["id"]])
        assert base64.b64decode(url[read["id"]].split(",", 1)[1]) == thumbnail
        read_from = {"date": "2026-01-31", "payee": "W-2 · Acme Corp",
                     "text": "W-2 WAGE AND TAX STATEMENT"}  # fmt: skip
        unread = {"date": None, "payee": "1099-INT", "text": None}
        want = [
            {**read, "itemId": book, "meta": read_from},
            {**bare, "itemId": book, "meta": unread},
        ]
        assert _stated(got, want) == sorted(want, key=lambda f: f["id"])


def test_a_tax_books_document_file_crosses_with_no_amount_document_or_transaction(server, jane):
    """S11.5.1, link-protocol.md §4.4: a tax book's document file crosses with the date, the
    name (its form and issuer) and the text read from it; no amount, document or transaction."""
    from test_documents import png

    from moolakata.links import serve

    me = jane.get("/ui/api/session").json()["user"]["id"]
    book = _made(make(jane, "TaxBk", year=2025, filers=[me]))["id"]
    _filed(jane, book, "W-2", "Acme Corp", _upload(jane, "w2.png", png(color=(2, 30, 30)))["id"])
    (f,) = serve.tax_document_files(server, book)
    assert set(f["meta"]) == {"date", "payee", "text"}


def test_a_file_is_the_links_only_when_its_account_or_tax_book_is_shared_with_documents(
    server, jane
):
    """S11.5.1: a link's people may have a document only when it is a file of an account or a
    tax book shared with them with Include receipts ticked: never one of an item shared without
    the tick, nor a document of no item shared, whatever else is shared with it."""
    from moolakata.links import serve

    me = jane.get("/ui/api/session").json()["user"]["id"]
    opened = {"type": "checking", "openingBalance": "100.00", "openingDate": "2026-01-01"}
    a, b = (_made(make(jane, "Acct", name=n, **opened))["id"] for n in ("Checking", "Savings"))
    book = _made(make(jane, "TaxBk", year=2025, filers=[me]))["id"]
    ticked, unticked, form, unshared = (_document(jane, shade) for shade in range(4))
    saved(attach(jane, ticked, a, "account"))
    saved(attach(jane, unticked, b, "account"))
    _filed(jane, book, "W-2", "Acme Corp", form)
    ours = _to_bart(server, ("account", a), ("account", b), ("tax-book", book),
                    receipts=(a, book))  # fmt: skip
    allowed = {r: serve.allowed_file(server, ours, r) for r in (ticked, unticked, form, unshared)}
    assert allowed == {ticked: True, unticked: False, form: True, unshared: False}


def test_a_document_hashes_as_its_content_whatever_order_its_keys_were_made_in():
    """link-protocol.md §4.4: a document worked out again is sent only when its hash differs, so
    the same content hashes the same however its dicts were built, and other content doesn't."""

    from moolakata.links import parts

    body = {"id": "a", "rows": [{"x": 1, "y": [2, 3]}], "total": exactjson.loads("70.00")}
    turned = {"total": exactjson.loads("70.00"), "rows": [{"y": [2, 3], "x": 1}], "id": "a"}
    assert parts._hash(body) == parts._hash(turned)
    assert parts._hash(body) != parts._hash({**body, "total": exactjson.loads("70.01")})


def _paired(server, link_id: str, copy_key: bool = True):
    """The link paired with a peer: its link key and, unless not yet sent, its copy's access
    key set, as a pairing leaves them, and this server's link key made. Returns the copy's
    private key and the direction this server seals for it."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    from moolakata.links import keys
    from moolakata.store.entities.links import Link

    peer = keys.raw_public(Ed25519PrivateKey.generate().public_key())
    copy = X25519PrivateKey.generate()
    with server.db.tx(unscoped="test") as s:
        link = s.get(Link, link_id)
        link.peerKey = keys.b64(peer)
        if copy_key:
            raw = copy.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
            link.peerCopyKey = keys.b64(raw)
    _, own = keys.own_public(server)
    return copy, keys.direction(own, keys.fingerprint(peer))


def _opened(server, link_id: str, peer, have: int, full: bool = False) -> list[dict]:
    """The parts of the change the link sends a peer that holds `have`, opened as its copy
    opens them; none when nothing changed."""
    from moolakata.links import changes, keys, parts

    copy, way = peer
    out = []
    part = parts.change_for(server, link_id, have, full)
    while part is not None:
        out.append(changes.open_part(copy, part, way, keys.unb64(part["sealed"])))
        if not part.get("cursor"):
            break
        part = parts.next_part(server, link_id, have, part["cursor"])
    return out


def _bart_and_lisa(server, jane) -> dict[str, str]:
    """Jane's Checking, a document attached to it, shared with Bart, with Include receipts, and
    with Lisa, and her portfolio Mine shared with Bart, over one link: their ids by name."""
    a = _made(make(jane, "Acct", name="Checking", type="checking", openingBalance="100.00",
                   openingDate="2026-01-01"))["id"]  # fmt: skip
    p = _made(make(jane, "Portf", name="Mine", accountIds=[a]))["id"]
    document = _document(jane, 0)
    saved(attach(jane, document, a, "account"))
    with server.db.tx(unscoped="test") as s:
        link = _link(s, "doe-parents")
        remote = _directory(s, link, "Bart", "Lisa")
        _share(s, "account", a, remote["Bart"], _at(9), includeReceipts=True)
        _share(s, "account", a, remote["Lisa"], _at(10))
        _share(s, "portfolio", p, remote["Bart"], _at(11))
    return {"link": link, "account": a, "portfolio": p, "document": document}


def _unshare(server, kind: str, item_id: str, remote_id: str) -> None:
    """The item's share with the link's person `remote_id` taken off."""
    from moolakata.store.entities.sharing import SHARE_ENTITIES

    with server.db.tx(unscoped="test") as s:
        user = s.scalars(select(User).where(User.remoteId == remote_id)).one()
        share = SHARE_ENTITIES[kind]
        s.scalars(select(share).where(share.targetId == item_id, share.userId == user.id)).one()\
            .mark_deleted(SYSTEM)  # fmt: skip


def test_a_link_sends_each_change_once_naming_the_items_it_touches(server, jane):
    """S11.4, link-protocol.md §4.4: the first change carries every shared item, each with
    its kind, name, owner, when it was shared, its people, whether it includes receipts and
    the data version it reaches (its `upTo`), and every document and file; then, once the
    peer says it has it, nothing until something changes, and a change carries only what did:
    a person taken off an item sends that item's row again and those of its documents worked
    out for them as removed, and a file taken off sends its id as removed, never as a
    document."""
    from edits import detach

    from moolakata.links import serve

    made = _bart_and_lisa(server, jane)
    link, a, p, document = made["link"], made["account"], made["portfolio"], made["document"]
    peer = _paired(server, link)
    _, docs = serve.work_out(server, link)

    (first,) = _opened(server, link, peer, 0, full=True)
    assert (first["from"], first["full"], first["removed"]) == (None, True, [])
    up_to = first["upTo"]
    row = {"kind": "account", "name": "Checking", "ownerName": "Jane",
           "sharedAt": _at(9).isoformat(), "includeReceipts": True,
           "includeDocuments": False}  # fmt: skip
    assert {it["id"]: it for it in first["items"]} == {
        a: {"id": a, **row, "viewers": ["bart", "lisa"], "version": up_to},
        p: {"id": p, "kind": "portfolio", "name": "Mine", "ownerName": "Jane",
            "sharedAt": _at(11).isoformat(), "viewers": ["bart"], "includeReceipts": False,
            "includeDocuments": False, "version": up_to},
    }  # fmt: skip
    sent = {(d["itemId"], d["path"], d["viewer"]) for d in first["docs"]}
    assert sent == {k for k in docs if not k[1].startswith("file:")}
    assert [f["id"] for f in first["files"]] == [document]
    assert (first["docsRemoved"], first["filesRemoved"]) == ([], [])

    assert _opened(server, link, peer, up_to) == []

    _unshare(server, "account", a, "lisa")
    (taken_off,) = _opened(server, link, peer, up_to)
    assert (taken_off["from"], taken_off["full"], taken_off["removed"]) == (up_to, False, [])
    assert taken_off["items"] == [
        {"id": a, **row, "viewers": ["bart"], "version": taken_off["upTo"]}
    ]
    assert (taken_off["docs"], taken_off["files"], taken_off["filesRemoved"]) == ([], [], [])
    lisas = sorted(k[1] for k in docs if k[2] == "lisa")
    assert lisas
    assert taken_off["docsRemoved"] == [{"itemId": a, "path": x, "viewer": "lisa"} for x in lisas]

    saved(detach(jane, document, a))
    (detached,) = _opened(server, link, peer, taken_off["upTo"])
    assert (detached["files"], detached["filesRemoved"]) == ([], [document])
    assert detached["docsRemoved"] == []


def test_a_paused_link_sends_what_was_taken_off_and_counts_each_once(server, jane):
    """S11.4, link-protocol.md §4.3.6: while paused, a link sends the items no longer shared
    with its people and those still shared that name fewer of them, signed, at every exchange
    until the resume; each is named for Activity only the first time it is sent."""
    from moolakata.links import changes, keys, serve

    made = _bart_and_lisa(server, jane)
    link, a, p = made["link"], made["account"], made["portfolio"]
    peer = _paired(server, link)
    (sent,) = _opened(server, link, peer, 0, full=True)
    assert serve.removals_for(server, link) == (None, [])

    _unshare(server, "account", a, "lisa")
    _unshare(server, "portfolio", p, "bart")
    # The last change sent, which it doesn't move.
    want = {"upTo": sent["upTo"], "asOf": T0.isoformat(), "removed": [p],
            "narrowed": [{"id": a, "viewers": ["lisa"]}]}  # fmt: skip
    first, newly = serve.removals_for(server, link)
    changes.verify(keys.own_public(server)[0], first)
    assert ({k: v for k, v in first.items() if k != "signature"}, newly) == (want, sorted([a, p]))
    again, newly = serve.removals_for(server, link)
    assert (again, newly) == (first, [])


def test_a_paused_link_names_the_files_of_the_items_it_removes(server, jane):
    """link-protocol.md §4.3.6, S11.5.1: the receiving server knows a file by its id alone, so
    a paused link's change names, with each item removed, the files it sent of it; an item
    still shared, only narrowed, keeps its files."""
    from moolakata.links import serve

    made = _bart_and_lisa(server, jane)
    link, a, document = made["link"], made["account"], made["document"]
    peer = _paired(server, link)
    _opened(server, link, peer, 0, full=True)
    _unshare(server, "account", a, "lisa")
    narrowed, _ = serve.removals_for(server, link)
    assert "filesRemoved" not in narrowed, "still shared with Bart: its files stay"
    _unshare(server, "account", a, "bart")
    gone, _ = serve.removals_for(server, link)
    assert gone["removed"] == [a] and gone["filesRemoved"] == [document]


def test_a_parts_files_stop_at_its_file_bytes_and_their_digests_are_kept_bounded(
    server, jane, monkeypatch
):
    """S11.4, link-protocol.md §4.4.3: a part names files up to PART_FILE_BYTES of their bytes,
    the next part carrying on with the rest, so sealing a part to name its files' sealed hashes
    stays short; the digests worked out are kept up to DIGESTS_KEPT, then started afresh."""
    from moolakata.links import parts, serve

    made = _bart_and_lisa(server, jane)
    link, a = made["link"], made["account"]
    saved(attach(jane, _document(jane, 77), a, "account"))
    peer = _paired(server, link)
    monkeypatch.setattr(parts, "PART_FILE_BYTES", 1)
    monkeypatch.setattr(serve, "DIGESTS_KEPT", 1)
    monkeypatch.setattr(serve, "_DIGESTS", {})
    opened = _opened(server, link, peer, 0, full=True)
    fetched = [[f["id"] for f in part["fetch"]] for part in opened]
    assert [len(ids) for ids in fetched if ids] == [1, 1], "a file a part"
    assert len(serve._DIGESTS) == 1, "kept up to its bound, then started afresh"


def test_a_document_is_sealed_only_to_a_peer_copys_key(server, jane):
    """S11.9.6, S11.5.1: a document crosses sealed to the peer's copy key, opening there to its
    own bytes, with the sealed file's hash to sign; with no copy key yet, or no such document,
    nothing is sealed."""
    import hashlib

    from test_documents import png

    from moolakata.links import changes, sealed, serve

    image = png(color=(7, 30, 30))
    document = _upload(jane, "r.png", image)["id"]
    with server.db.tx(unscoped="test") as s:
        link = _link(s, "doe-parents")
    _paired(server, link, copy_key=False)
    with pytest.raises(
        changes.ChangeError,
        match=re.escape(msg.text("file-copy-key-missing", {})),
    ):
        serve.sealed_document(server, link, document)
    copy, way = _paired(server, link)
    # Its words say what happened; the route refuses it as not shared (S11.5.1).
    with pytest.raises(changes.ChangeError, match=re.escape(msg.text("file-not-kept", {}))):
        serve.sealed_document(server, link, "Docmt_00000000000000000000000000")

    path, digest = serve.sealed_document(server, link, document)
    try:
        # Written aside as a sealed file the passing sweep takes once old, never sent
        # (S11.9.6.6).
        assert (path.parent.name, path.suffix) == ("links-out", ".mkr")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
        with open(path, "rb") as f:
            assert b"".join(sealed.open_sealed(copy, sealed.FILE, way, document, f)) == image
    finally:
        path.unlink()


def test_a_file_is_sealed_the_same_each_time_and_its_registry_names_that_blob(server, jane):
    """link-protocol.md §4.4, S11.9.5.2: a file is sealed to the peer's copy the same way each
    time it is asked for, so the sealed length and SHA-256 its registry names (with its id and
    name) are those of what `file` and `deliver` send; another copy key seals it otherwise."""
    import hashlib

    from test_documents import png

    from moolakata.links import sealed, serve

    image = png(color=(9, 40, 40))
    document = _upload(jane, "lunch.png", image)["id"]
    with server.db.tx(unscoped="test") as s:
        link = _link(s, "doe-parents")
    _paired(server, link)
    one, digest = serve.sealed_document(server, link, document)
    two, again = serve.sealed_document(server, link, document)
    try:
        assert digest == again and one.read_bytes() == two.read_bytes()
        assert len(one.read_bytes()) == sealed.sealed_size(len(image))
    finally:
        one.unlink()
        two.unlink()
    file = {"id": document, "sha256": hashlib.sha256(image).hexdigest()}
    with server.db.read(unscoped="test") as s:
        from moolakata.store.entities.documents import Document

        r = s.get(Document, document)
    stored = {"fileId": r.fileId, "fileName": "lunch\nnote.png"}
    entry = serve.fetch_entry(server, serve.sealing(server, link), file, stored)
    assert entry == {
        "id": document,
        "name": "lunch note.png",
        "sealedLength": sealed.sealed_size(len(image)),
        "sealedSha256": digest,
    }
    assert serve.fetch_entry(server, (None, "", b""), file, stored) is None, "no copy key yet"
    gone = {"fileId": "Rcfil_missing", "fileName": "x.png"}
    moved = {**file, "sha256": "0" * 64}
    assert serve.fetch_entry(server, serve.sealing(server, link), moved, gone) is None, (
        "a file whose bytes cannot be read here is named in the change, not to fetch"
    )
    _paired(server, link)  # another copy key: sealed otherwise
    other = serve.sealing(server, link)
    assert serve.fetch_entry(server, other, file, stored)["sealedSha256"] != digest


def test_a_sealed_document_is_hashed_as_it_is_read_never_whole_in_memory(server, jane, monkeypatch):
    """Link protocol §1.4: a sealed document's bytes are read piece by piece, here to hash them
    before they are sent, never whole in memory."""
    import builtins

    from test_documents import png

    from moolakata.links import sealed, serve

    document = _upload(jane, "r.png", png(color=(9, 30, 30)))["id"]
    with server.db.tx(unscoped="test") as s:
        link = _link(s, "doe-parents")
    _paired(server, link)
    asked: list[tuple] = []

    def tapped(*a, **kw):
        f = builtins.open(*a, **kw)  # noqa: SIM115 (closed by the stand-in's own `with`)

        def read(*n):
            asked.append(n)
            return f.read(*n)

        return _Tap(f, read)

    monkeypatch.setattr(serve, "open", tapped, raising=False)
    path, _ = serve.sealed_document(server, link, document)
    path.unlink()
    assert asked and all(n == (sealed.READ,) for n in asked), asked


class _Tap:
    """A file whose reads are told: what a read of it asks for, the file's own answer."""

    def __init__(self, f, read):
        self.f, self.read = f, read

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()


def test_a_sealed_file_streams_in_pieces_then_is_gone(tmp_path):
    """Link protocol §1.4: a sealed file is sent as it is read, in pieces, never whole in
    memory, and goes once sent."""
    from moolakata.links import sealed, serve

    data = bytes(range(256)) * (sealed.READ // 256 * 2 + 1)
    path = tmp_path / "x.mkr"
    path.write_bytes(data)
    pieces = list(serve.stream_file(path))
    assert b"".join(pieces) == data and max(map(len, pieces)) < len(data)
    assert not path.exists()


@pytest.mark.parametrize(
    ("receipts", "others", "kept"),
    [(False, False, []), (True, False, ["D1"]), (False, True, ["D2"]), (True, True, ["D1", "D2"])],
)
def test_a_gifts_documents_stay_home_by_kind_and_any_other_document_passes_as_it_is(
    receipts, others, kept
):
    """S11.5.1: each gift of a plan's list crosses with the documents of the kinds its plan
    ticks (a receipt with Include receipts, any other with Include documents), whatever else it
    holds; a row that has none (a plan's year) crosses as this server answers it, gaining no
    key; a document that isn't such a list (a plan's row, a refusal's stand-in) passes
    untouched."""
    from moolakata.links import serve

    it = serve.Item("P1", "gift-plan", "Plan", "Jane", "", includeReceipts=receipts,
                    includeDocuments=others)  # fmt: skip
    docs = [{"id": "D1", "kind": "receipt"}, {"id": "D2", "kind": "contract"}]
    page = {"items": [{"id": "G1", "documents": docs}, {"id": "G2"}], "total": 2}
    got = serve._without_documents(page, it)
    assert [d["id"] for d in got["items"][0]["documents"]] == kept
    assert got["items"][1] == {"id": "G2"} and got["total"] == 2
    years = {"items": [{"year": 2026, "budget": "100.00", "spent": "40.00"}], "total": 1}
    assert serve._without_documents(years, it) == years
    assert serve._without_documents({"id": "P1"}, it) == {"id": "P1"}
    assert serve._without_documents([{"documents": ["D1"]}], it) == [{"documents": ["D1"]}]


def _list_doc(days: list[str], per_day: list[int]) -> tuple[dict, list[dict]]:
    """An account's transactions document, newest first, `per_day[n % len(per_day)]` records
    on the nth day, of uneven sizes so a piece's cut falls inside a day as well as between."""
    on_day = [(d, k) for n, d in enumerate(days) for k in range(per_day[n % len(per_day)])]
    rows = [
        {"id": f"Txn_{d}_{k}", "date": d, "payee": "Shop", "memo": "m" * (600 + (i * 37) % 700)}
        for i, (d, k) in enumerate(on_day)
    ]
    doc = {"itemId": "Acct_1", "path": "/transactions?account=Acct_1", "viewer": "",
           "body": {"items": rows, "total": len(rows), "offset": 0}}  # fmt: skip
    return doc, rows


def _reassembled(pieces: list[dict]) -> list[dict]:
    """The list as the receiver keeps it (`changes`, S11.4): the first piece replaces the
    document, each after it puts its records ahead of those before."""
    rows: list[dict] = []
    for p in pieces:
        assert p.get("append") is (True if rows else None)
        rows = p["body"]["items"] + rows
    return rows


def test_a_long_list_comes_in_pieces_of_whole_days_oldest_first_none_larger_than_a_part():
    """S11.4: a long list document (an account's transactions, newest first) travels as
    pieces of whole records up to a date, oldest first, so the copy is usable up to a date
    while the rest arrives: no day's records are in two pieces, and no piece is larger than a
    part (each part costs the source one part's memory)."""
    from moolakata.links import serve

    start = dt.date(2026, 11, 30)
    days = [(start - dt.timedelta(days=n)).isoformat() for n in range(4000)]
    doc, rows = _list_doc(days, per_day=[1, 3, 2])
    assert serve._size(doc) > serve.PART_BYTES, "longer than a part"

    pieces = serve.pieces(doc)
    assert len(pieces) > 2
    # Compared whole but reported in brief: a failing diff of thousands of records is slow.
    whole = _reassembled(pieces) == rows
    assert whole, "together, the pieces are the list"
    for p in pieces:
        assert {k: v for k, v in p.items() if k not in ("body", "append")} == {
            k: v for k, v in doc.items() if k != "body"
        }
        assert {k: v for k, v in p["body"].items() if k != "items"} == {
            "total": len(rows),
            "offset": 0,
        }
    assert all(p["body"]["items"] for p in pieces)
    assert max(serve._size(p) for p in pieces) < serve.PART_BYTES
    newest_of = [p["body"]["items"][0]["date"] for p in pieces]
    oldest_of = [p["body"]["items"][-1]["date"] for p in pieces]
    assert all(newest_of[i] < oldest_of[i + 1] for i in range(len(pieces) - 1)), "whole days"


def test_a_long_list_all_of_one_day_is_one_piece():
    """S11.4: one day's records that fit in a part stay in one piece, however long a piece
    would otherwise be."""
    from moolakata.links import serve

    for n in range(1500, 1504):
        doc, _rows = _list_doc(["2026-03-02"], per_day=[n])
        assert serve._size(doc) > serve.PART_BYTES // 4, "long enough to be cut"
        pieces = serve.pieces(doc)
        assert [len(p["body"]["items"]) for p in pieces] == [n]
        same = pieces == [doc]
        assert same, "the document as it is"


def test_a_day_that_fits_a_part_but_not_with_the_days_before_starts_the_next_piece():
    """S11.4: a day's records that fit in a part stay in one piece: when they don't fit with
    the older records a piece already holds, that piece ends before the day, which goes whole
    in the next."""
    from moolakata.links import serve

    doc, rows = _list_doc(["2026-03-02", "2026-03-01"], per_day=[3600, 700])
    rows.sort(key=lambda r: (r["date"], r["id"]), reverse=True)  # the document's own list
    new, old = rows[:3600], rows[3600:]
    assert serve._size(old) < serve.PART_BYTES // 4 < serve._size(new) < serve.PART_BYTES
    assert serve._size(rows) > serve.PART_BYTES
    pieces = serve.pieces(doc)
    assert [p["body"]["items"] for p in pieces] == [old, new]


def test_a_document_that_isnt_a_list_of_records_is_one_piece():
    """S11.4: only a list document's records are cut into pieces; any other document, however
    long, travels whole."""
    from moolakata.links import serve

    long = "x" * serve.PART_BYTES
    for body in ([long], long, None, {"items": long}, {"text": long}):
        doc = {"itemId": "Acct_1", "path": "/accounts/Acct_1", "viewer": "", "body": body}
        assert serve.pieces(doc) == [doc]


def _sized(entry: dict, pad: dict, key: str, size: int) -> dict:
    """`entry` with `pad[key]` grown so the entry is exactly `size` bytes as a part counts it."""
    from moolakata.links import serve

    pad[key] = ""
    pad[key] = "x" * (size - serve._size(entry))
    assert serve._size(entry) == size
    return entry


def _doc_of(path: str, day: str, size: int) -> dict:
    body = {"id": "Acct_1", "asOf": day}
    return _sized(
        {"itemId": "Acct_1", "path": path, "viewer": "", "body": body}, body, "note", size
    )


def _file_of(document_id: str, day: str, size: int) -> dict:
    meta = {"date": day, "amount": None, "payee": None, "transactionId": None}
    entry = {"id": document_id, "itemId": "Acct_1", "length": 9, "sha256": "ab" * 32,
             "thumbnail": None, "meta": meta}  # fmt: skip
    return _sized(entry, meta, "text", size)


def _change(docs: list[dict], files: list[dict]) -> dict:
    return {"seq": 7, "asOf": "2026-11-30T12:00:00+00:00", "full": True,
            "items": [{"id": "Acct_1", "kind": "account", "name": "Checking", "version": 1}],
            "removed": ["Port_9"], "docsRemoved": [{"itemId": "Bud_3", "path": "/budgets/Bud_3",
                                                    "viewer": "Usr_2"}],
            "filesRemoved": ["Docmt_8"], "docs": docs, "files": files}  # fmt: skip


def _record_of(day: str, n: int, size: int) -> dict:
    """A record of the day whose text is exactly `size` characters."""
    row = {"id": f"Txn_{day}_{n:06d}", "date": day, "memo": ""}
    row["memo"] = "m" * (size - len(exactjson.dumps(row)))
    return row


def _list_of(rows: list[dict], viewer: str = "") -> dict:
    return {"itemId": "Acct_1", "path": "/transactions?account=Acct_1", "viewer": viewer,
            "body": {"items": rows, "total": len(rows), "offset": 0}}  # fmt: skip


def _filled(rows: list[dict], each: int, left: int) -> tuple[dict, int]:
    """The list document of `rows`, its viewer's name padded so the records a piece after the
    first may take (its document then exactly a part) are a whole number of records of
    `each` characters and `left` more: the document, and that number of records."""
    from moolakata.links import serve

    def room(viewer: str) -> int:
        empty = {**_list_of([], viewer), "append": True}
        empty["body"]["total"] = len(rows)
        # A piece's records are joined by ", ", their list's brackets in place of `[]`'s.
        return serve.PART_BYTES - len(exactjson.dumps(empty)) + 2

    pad = (room("") - left) % (each + 2)
    assert (room("v" * pad) - left) % (each + 2) == 0
    return _list_of(rows, "v" * pad), (room("v" * pad) - left) // (each + 2)


@pytest.mark.parametrize("left", [0, 20_001], ids=["exactly", "a-byte-short"])
def test_a_day_larger_than_a_part_is_cut_into_pieces_each_as_full_as_a_part_allows(left):
    """S11.4: a day larger than a part is cut between records into pieces as full as a part
    allows: each holds every record that fits with its document in a part, here up to a part
    exactly, or short of it where one more record would pass it by a byte."""
    from moolakata.links import serve

    rows = [_record_of("2026-03-02", n, 20_000) for n in range(700)]
    doc, fit = _filled(rows, 20_000, left)
    pieces = serve.pieces(doc)
    whole = _reassembled(pieces) == rows
    assert whole, "together, the pieces are the list"
    assert [len(p["body"]["items"]) for p in pieces] == [*[fit] * (700 // fit), 700 % fit]
    sizes = [serve._size(p) for p in pieces]
    assert max(sizes) <= serve.PART_BYTES
    assert sizes[1] == serve.PART_BYTES - left, "a piece after the first, with `append`"


def test_a_record_too_large_for_the_piece_its_day_is_cut_into_starts_the_next():
    """S11.4: cutting a day larger than a part, a piece takes the day's records in the list's
    order while each fits; the first that doesn't (here one of 2.5 MB among records of 20 KB)
    starts the next piece, however small the records beyond it."""
    from moolakata.links import serve

    day = "2026-03-02"
    rows = [_record_of(day, n, 20_000) for n in range(10)]
    rows += [_record_of(day, 10, 2_500_000)]
    rows += [_record_of(day, n, 20_000) for n in range(11, 121)]
    pieces = serve.pieces(_list_of(rows))
    assert [p["body"]["items"] for p in pieces] == [rows[11:], rows[:11]]
    assert max(serve._size(p) for p in pieces) <= serve.PART_BYTES


def test_a_day_that_fills_a_part_exactly_with_the_days_before_it_goes_in_their_piece():
    """S11.4: a day's records that, with the older records a piece holds, fill a part exactly
    go whole in that piece; the newer day after them starts the next."""
    from moolakata.links import serve

    y, o = _record_of("2026-03-03", 0, 1_000), _record_of("2026-03-01", 0, 1_000)
    empty = {**_list_of([]), "append": True}
    empty["body"]["total"] = 3
    room = serve.PART_BYTES - serve._size(empty) + 2
    # The middle day's one record, sized so it and the older day's fill a part exactly.
    big = _record_of("2026-03-02", 0, room - serve._size(o) - 4)
    rows = [y, big, o]
    assert serve._size([big, o]) == room
    pieces = serve.pieces(_list_of(rows))
    assert [p["body"]["items"] for p in pieces] == [[big, o], [y]]
    assert serve._size({**pieces[0], "append": True}) == serve.PART_BYTES


def test_a_day_larger_than_a_part_with_days_on_both_sides_ends_the_older_days_piece():
    """S11.4: reaching a day larger than a part, the piece of the older days ends before it,
    whatever days come after it; the day is then cut, and the newer days follow."""
    from moolakata.links import serve

    newer = [_record_of("2026-03-03", n, 1_000) for n in range(3)]
    day = [_record_of("2026-03-02", n, 20_000) for n in range(300)]
    older = [_record_of("2026-03-01", n, 1_000) for n in range(3)]
    rows = newer + day + older
    pieces = serve.pieces(_list_of(rows))
    assert pieces[0]["body"]["items"] == older
    whole = _reassembled(pieces) == rows
    assert whole, "together, the pieces are the list"
    assert max(serve._size(p) for p in pieces) <= serve.PART_BYTES


def test_a_piece_is_made_to_a_quarter_of_a_part_then_to_its_last_days_end():
    """S11.4: a list's pieces are each made to a quarter of a part from the oldest record,
    then to the end of the day they reached: a day ending exactly at a quarter of a part ends
    its piece, and short days go together up to one."""
    from moolakata.links import serve

    quarter = serve.PART_BYTES // 4
    each = quarter // 64  # 64 records of the oldest day: a quarter of a part exactly
    oldest = [_record_of("2026-03-01", n, each) for n in range(64)][::-1]
    days = [f"2026-03-{d:02d}" for d in range(2, 12)]  # ten days of 300 KB after it
    later = [_record_of(d, n, 30_000) for d in days for n in range(10)][::-1]
    rows = later + oldest
    pieces = serve.pieces(_list_of(rows))
    by_piece = [sorted({r["date"] for r in p["body"]["items"]}) for p in pieces]
    assert by_piece == [["2026-03-01"], days[:4], days[4:8], days[8:]]
