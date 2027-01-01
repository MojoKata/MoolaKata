import re

import pytest
from conftest import NUDGES, make_user, sign_in
from edits import change, create, make, new_id, remove, saved, share_prefix, tag
from edits import share as shared
from test_accounts import add, new_account

from moolakata import words as msg
from moolakata.ids import EVERYONE, SYSTEM


def share(c, kind, item, users=None, groups=None, too=False):
    """Shared as the dialog shares it; the shares as read after, with how many accounts
    Share these accounts too shared."""
    before = c.get(f"/ui/api/shares/{kind}/{item}").json()
    r = shared(c, kind, item, users=users, groups=groups, too=too)
    assert r.status_code == 200, r.text
    v = c.get(f"/ui/api/shares/{kind}/{item}").json()
    hidden = sum(len(x) for x in before["hidden"].values()) if too else 0
    return {"view": v, "alsoShared": len(r.json()["saved"]) if too and hidden else 0}


def setup(server):
    users = {n: make_user(server, n) for n in ("jane", "john", "bart")}
    return users, {n: sign_in(server, n) for n in users}


def test_read_and_write_shares(server):
    u, c = setup(server)
    a = new_account(c["jane"], openingBalance="100.00", openingDate="2026-08-31")
    add(c["jane"], a["id"], "-10.00", payee="Shop")
    assert c["john"].get(f"/ui/api/accounts/{a['id']}").status_code == 404
    share(c["jane"], "account", a["id"], users={u["john"].id: "read"})
    seen = c["john"].get("/ui/api/accounts").json()["items"]
    assert len(seen) == 1 and not seen[0]["access"]["writable"] and seen[0]["ownerName"] == "Jane"
    assert seen[0]["counted"] is False  # Count in my totals is off by default (S10.7)
    assert c["jane"].get("/ui/api/accounts").json()["items"][0]["sharedWith"] == 1
    assert len(c["john"].get("/ui/api/transactions").json()["items"]) == 1
    r = make(c["john"], "Txn", accountId=a["id"], date="2026-09-02", amount="-1.00")
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "share-read-only"
    assert c["john"].get(f"/ui/api/shares/account/{a['id']}").status_code == 403
    share(c["jane"], "account", a["id"], users={u["john"].id: "write"})
    add(c["john"], a["id"], "-2.00", payee="John's coffee")
    acct = c["john"].get(f"/ui/api/accounts/{a['id']}").json()
    r = change(c["john"], "Acct", acct, lotMethod="lifo")
    assert r.status_code == 403  # a write share doesn't change the account's settings
    r = remove(c["john"], "Acct", acct)
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "record-owner-only"


def test_groups_via_and_the_higher_level(server, admin_client):
    u, c = setup(server)
    g = make(admin_client, "Group", name="Household", memberIds=[u["john"].id, u["bart"].id]).json()
    a = new_account(c["jane"])
    view = share(
        c["jane"], "account", a["id"], users={u["john"].id: "write"}, groups={g["id"]: "read"}
    )["view"]
    john = next(x for x in view["users"] if x["id"] == u["john"].id)
    bart = next(x for x in view["users"] if x["id"] == u["bart"].id)
    assert john["allow"] == "write" and john["via"][0]["groupName"] == "Household"
    assert bart["allow"] == "none" and bart["via"][0]["allow"] == "read"
    assert not c["bart"].get("/ui/api/accounts").json()["items"][0]["access"]["writable"]
    assert c["john"].get("/ui/api/accounts").json()["items"][0]["access"]["writable"]
    saved(change(admin_client, "Group", g, active=False))
    assert (
        c["bart"].get("/ui/api/accounts").json()["items"] == []
    )  # an inactive group gives nothing


def test_removing_a_share_ends_access_and_drops_their_tags(server):
    u, c = setup(server)
    a = new_account(c["jane"])
    t = add(c["jane"], a["id"], "-5.00", payee="Shop")
    share(c["jane"], "account", a["id"], users={u["john"].id: "write"})
    r = change(c["john"], "Txn", t, tagIds={"add": [tag(c["john"], "johns")], "remove": []})
    assert saved(r)["tags"] == ["johns"]
    assert c["jane"].get("/ui/api/transactions").json()["items"][0]["tags"] == []
    share(c["jane"], "account", a["id"], users={u["john"].id: "none"})
    assert c["john"].get(f"/ui/api/accounts/{a['id']}").status_code == 404
    share(c["jane"], "account", a["id"], users={u["john"].id: "read"})
    assert c["john"].get("/ui/api/transactions").json()["items"][0]["tags"] == []


def test_inactive_users_cant_be_added(server, admin_client):
    """S10.4, R3.14: an inactive user is refused at the user chosen, by name."""
    u, c = setup(server)
    a = new_account(c["jane"])
    row = next(
        x for x in admin_client.get("/ui/api/users").json()["items"] if x["username"] == "bart"
    )
    saved(change(admin_client, "User", row, active=False))
    r = shared(c["jane"], "account", a["id"], users={u["bart"].id: "read"})
    _refused(r, 422, "userId", "user-inactive", msg.text("user-inactive", {"displayName": "Bart"}))


def test_count_in_my_totals_and_all_my_accounts(server):
    u, c = setup(server)
    mine = new_account(c["john"], name="John's", openingBalance="10.00", openingDate="2026-01-01")
    hers = new_account(c["jane"], openingBalance="1000.00", openingDate="2026-01-01")
    share(c["jane"], "account", hers["id"], users={u["john"].id: "read"})
    everything = c["john"].get("/ui/api/portfolios").json()["items"][0]
    assert everything["implicit"] and everything["accountIds"] == [mine["id"]]
    assert everything["value"] == "10.00"
    saved(create(c["john"], "CntAc", accountId=hers["id"], counted=True))
    everything = c["john"].get("/ui/api/portfolios/all").json()
    assert sorted(everything["accountIds"]) == sorted([mine["id"], hers["id"]])
    assert everything["value"] == "1010.00"
    r = create(c["jane"], "CntAc", accountId=hers["id"], counted=True)
    _refused(r, 409, None, "own-accounts-choice-fixed",
             msg.text("own-accounts-choice-fixed"))  # fmt: skip


def test_a_portfolio_names_anothers_account_only_to_one_it_is_shared_with_too(server):
    """R3.4, S10.3.4: Bart shares his IRA with Jane, who puts it in her portfolio; John, reading
    the portfolio, never sees it named, until Bart shares it with him too. Jane's own accounts
    are all named to him, and every one to Jane."""
    u, c = setup(server)
    mine = new_account(c["jane"], name="Jane's IRA", type="ira")
    theirs = new_account(c["bart"], name="Bart's IRA", type="ira")
    share(c["bart"], "account", theirs["id"], users={u["jane"].id: "read"})
    p = make(c["jane"], "Portf", name="Both", accountIds=[mine["id"], theirs["id"]]).json()
    share(c["jane"], "portfolio", p["id"], users={u["john"].id: "read"})
    path = f"/ui/api/portfolios/{p['id']}"

    def named(who):
        return [(a["name"], a["shared"]) for a in c[who].get(path).json()["builtFrom"]]

    assert named("jane") == [("Bart's IRA", True), ("Jane's IRA", True)]
    assert named("john") == [("Jane's IRA", False)]
    assert theirs["id"] not in c["john"].get(path).text
    share(c["bart"], "account", theirs["id"], users={u["jane"].id: "read", u["john"].id: "read"})
    assert named("john") == [("Bart's IRA", True), ("Jane's IRA", False)]
    # All my accounts names what it counts, each shared.
    every = c["jane"].get("/ui/api/portfolios/all").json()["builtFrom"]
    assert [(a["name"], a["shared"]) for a in every] == [("Jane's IRA", True)]


def test_portfolio_viewers_see_only_their_accounts(server):
    u, c = setup(server)
    checking = new_account(c["jane"], openingBalance="100.00", openingDate="2026-01-01")
    brokerage = new_account(
        c["jane"],
        name="Brokerage",
        type="brokerage",
        mask="9999",
        openingBalance="500.00",
        openingDate="2026-01-01",
    )
    p = make(c["jane"], "Portf", name="Family", accountIds=[checking["id"], brokerage["id"]]).json()
    assert p["value"] == "600.00"
    share(c["jane"], "account", checking["id"], users={u["john"].id: "read"})
    saved = share(c["jane"], "portfolio", p["id"], users={u["john"].id: "read"})
    assert saved["view"]["hidden"] == {u["john"].id: [brokerage["id"]]}
    seen = c["john"].get(f"/ui/api/portfolios/{p['id']}").json()
    assert seen["accountIds"] == [checking["id"]] and seen["value"] == "100.00"
    # S10.3.4: every account it is built from is named, with its kind and id; the brokerage's
    # figures are in none of John's.
    assert [(a["id"], a["name"], a["type"], a["shared"]) for a in seen["builtFrom"]] == [
        (brokerage["id"], "Brokerage", "brokerage", False),
        (checking["id"], checking["name"], "checking", True),
    ]
    base = f"/ui/api/portfolios/{p['id']}"
    returns = c["john"].get(f"{base}/returns").json()["items"]
    assert [r["id"] for r in returns] == [checking["id"], p["id"]]
    assert brokerage["id"] not in c["john"].get(f"{base}/holdings").text
    listed = next(
        x for x in c["john"].get("/ui/api/portfolios").json()["items"] if x["id"] == p["id"]
    )
    assert listed["builtFrom"] == seen["builtFrom"]
    saved = share(c["jane"], "portfolio", p["id"], users={u["john"].id: "read"}, too=True)
    assert saved["alsoShared"] == 1 and saved["view"]["hidden"] == {}
    seen = c["john"].get(f"/ui/api/portfolios/{p['id']}").json()
    assert seen["value"] == "600.00" and all(a["shared"] for a in seen["builtFrom"])
    r = change(c["john"], "Portf", seen, name="Mine now")
    assert r.status_code == 403
    r = make(c["jane"], "Portf", name="Not mine", accountIds=["Acct_00000000000000000000000000"])
    assert r.json()["errors"][0]["field"] == "accountIds"


def test_share_these_accounts_too_gives_a_person_their_own_only_what_no_group_gives():
    """S5.1.2: John holds the portfolio through Household and by his own share, Eve by hers:
    what John can't see goes to Household alone; Eve's goes to her."""
    from moolakata.ui.sharing import _share_too

    got = _share_too({"john": ["a", "b"], "eve": ["b"]}, ["hh"], ["john", "eve"],
                     {"hh": ["john"], "other": ["eve"]})  # fmt: skip
    assert [(x.groupId, x.userId, x.accountIds) for x in got] == [
        ("hh", None, ["a", "b"]),
        (None, "eve", ["b"]),
    ]


def test_share_these_accounts_too_shares_with_the_group_the_portfolio_is_shared_with(
    server, admin_client
):
    """S5.1.2, S10.5: Jane's portfolio shared with the group Household; Share these accounts
    too shares her brokerage with the group, not with each member: John, leaving the group,
    loses both, and Bart, joining it, gains both. Bart's own share of the portfolio asks for
    nothing the group's doesn't already give him."""
    u, c = setup(server)
    g = make(admin_client, "Group", name="Household", memberIds=[u["john"].id]).json()
    brokerage = new_account(c["jane"], name="Brokerage", type="brokerage",
                            openingBalance="500.00", openingDate="2026-01-01")  # fmt: skip
    p = make(c["jane"], "Portf", name="Family", accountIds=[brokerage["id"]]).json()
    v = share(c["jane"], "portfolio", p["id"], groups={g["id"]: "read"})["view"]
    assert v["shareToo"] == [{"groupId": g["id"], "userId": None, "accountIds": [brokerage["id"]]}]
    share(c["jane"], "portfolio", p["id"], groups={g["id"]: "read"}, too=True)
    held = c["jane"].get(f"/ui/api/shares/account/{brokerage['id']}").json()
    assert [x["id"] for x in held["groups"] if x["allow"] == "read"] == [g["id"]]
    assert [x["id"] for x in held["users"] if x["allow"] != "none"] == []

    def sees(who):
        return c[who].get(f"/ui/api/portfolios/{p['id']}").json().get("value")

    assert sees("john") == "500.00"
    g = saved(change(admin_client, "Group", g, memberIds={"add": [u["bart"].id],
                                                          "remove": [u["john"].id]}))  # fmt: skip
    assert sees("john") is None and c["john"].get("/ui/api/accounts").json()["items"] == []
    assert sees("bart") == "500.00"
    v = share(c["jane"], "portfolio", p["id"], users={u["bart"].id: "read"})["view"]
    assert v["hidden"] == {} and v["shareToo"] == []


def test_share_these_accounts_too_passes_over_an_inactive_group(server, admin_client):
    """S5.1.2, S10.5: an inactive group gives its members nothing, so what John can't see goes
    to his own share, not to the inactive group that also holds the portfolio."""
    u, c = setup(server)
    g = make(admin_client, "Group", name="Household", memberIds=[u["john"].id]).json()
    brokerage = new_account(c["jane"], name="Brokerage", type="brokerage")
    p = make(c["jane"], "Portf", name="Family", accountIds=[brokerage["id"]]).json()
    share(c["jane"], "portfolio", p["id"], users={u["john"].id: "read"}, groups={g["id"]: "read"})
    saved(change(admin_client, "Group", g, active=False))
    v = c["jane"].get(f"/ui/api/shares/portfolio/{p['id']}").json()
    assert v["shareToo"] == [{"groupId": None, "userId": u["john"].id,
                              "accountIds": [brokerage["id"]]}]  # fmt: skip


def _linked_user(server, name, state="active"):
    """A user of a linked server, on a link in this state."""
    from moolakata import ids, people
    from moolakata.store.entities.links import Link
    from moolakata.store.entities.users import User

    with server.db.tx(unscoped="test") as s:
        link = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state=state,
            address="https://peer.test",
            role="inviter",
        )
        s.add(link)
        s.flush()
        u = User(id=ids.new_id("User"), personId=people.make(s, name, "female", owner_id=SYSTEM).id,
                 username=name.lower(), displayName=name, linkId=link.id,
                 remoteId=name.lower(), alertEmails="none")  # fmt: skip
        s.add(u)
        return u.id, link.id


def _refused(r, status, field, code, message=None):
    assert r.status_code == status, r.text
    e = r.json()["errors"][0]
    assert (e["field"], e["code"]) == (field, code), e
    if message:
        assert e["message"] == message


def test_a_grant_names_one_active_user_or_group_once(server, admin_client):
    """S10.4, R3.14: a grant is for a user or a group, one that is there and active, and only
    once; it keeps its item and grantee, changing only what it allows."""
    from edits import create

    from moolakata.ids import new_id as ids_new

    u, c = setup(server)
    a = new_account(c["jane"])
    grant = {"targetId": a["id"], "allow": "read"}
    _refused(create(c["jane"], "AcShr", **grant), 422, "userId", "grantee-missing",
             msg.text("grantee-missing"))  # fmt: skip
    for who in (u["jane"].id, ids_new("User")):  # oneself, or no one
        _refused(create(c["jane"], "AcShr", **grant, userId=who), 422, "userId", "user-not-listed",
                 msg.text("user-not-listed"))  # fmt: skip
    g = make(admin_client, "Group", name="Household", memberIds=[u["john"].id]).json()
    both = {**grant, "userId": u["john"].id, "groupId": g["id"]}
    _refused(create(c["jane"], "AcShr", **both), 422, "userId", "grantee-missing")
    from moolakata import ids

    _refused(create(c["jane"], "AcShr", **grant, groupId=ids.new_id("Group")), 422, "groupId",
             "group-not-listed", msg.text("group-not-listed"))  # fmt: skip
    idle = make(admin_client, "Group", name="Idle", memberIds=[u["bart"].id]).json()
    saved(change(admin_client, "Group", idle, active=False))
    _refused(create(c["jane"], "AcShr", **grant, groupId=idle["id"]), 422, "groupId",
             "group-inactive", msg.text("group-inactive", {"name": "Idle"}))  # fmt: skip
    first = saved(create(c["jane"], "AcShr", **grant, groupId=g["id"]))
    _refused(
        create(c["jane"], "AcShr", **grant, groupId=g["id"]),
        409,
        "groupId",
        "grantee-shared-already",
        msg.text("grantee-shared-already"),
    )
    _refused(change(c["jane"], "AcShr", first, groupId=None, userId=u["bart"].id), 422,
             "userId", "share-fixed",
             msg.text("share-fixed"))  # fmt: skip
    johns = saved(create(c["jane"], "AcShr", **grant, userId=u["john"].id))
    _refused(
        create(c["jane"], "AcShr", **grant, userId=u["john"].id),
        409,
        "userId",
        "grantee-shared-already",
        msg.text("grantee-shared-already"),
    )
    saved(remove(c["jane"], "AcShr", first))
    gone = {**first, "version": first["version"] + 1}
    _refused(
        change(c["jane"], "AcShr", gone, allow="write"),
        404,
        None,
        "resource-not-found",
        msg.text("resource-not-found"),
    )
    never = {**johns, "id": new_id("AcShr")}  # a grant never made
    _refused(change(c["jane"], "AcShr", never, allow="write"), 404, None, "resource-not-found",
             msg.text("resource-not-found"))  # fmt: skip


def test_a_grant_to_a_linked_server_is_read_only_and_needs_its_link_live(server):
    """S11.2, S10.3.3: a linked server's user is given Read only, and only while their link
    is active or paused; a link with no one active left isn't listed in the dialog."""
    from edits import create

    _, c = setup(server)
    a = new_account(c["jane"])
    ann, _ = _linked_user(server, "Ann")
    ended, _ = _linked_user(server, "Eda", state="ended")
    gone, gone_link = _linked_user(server, "Gus")
    with server.db.tx(unscoped="test") as s:
        from moolakata.store.entities.users import User

        s.get(User, gone).active = False
    grant = {"targetId": a["id"]}
    _refused(create(c["jane"], "AcShr", **grant, userId=ann, allow="write"), 422, "allow",
             "linked-user-read-only",
             msg.text("linked-user-read-only", {"displayName": "Ann"}))  # fmt: skip
    _refused(create(c["jane"], "AcShr", **grant, userId=ended, allow="read"), 422, "userId",
             "link-not-active", msg.text("link-not-active"))  # fmt: skip
    v = c["jane"].get(f"/ui/api/shares/account/{a['id']}").json()
    assert gone_link not in [x["linkId"] for x in v["links"]]
    assert [x["users"][0]["displayName"] for x in v["links"]] == ["Ann"]


def test_count_in_my_totals_is_set_once_per_account_and_stays_with_it(server):
    """S10.7: a receiver's Count in my totals is one record per account, changed in place,
    never moved to another account; another's isn't theirs to change."""
    from edits import create

    u, c = setup(server)
    hers = new_account(c["jane"])
    other = new_account(c["jane"], name="Other")
    share(c["jane"], "account", hers["id"], users={u["john"].id: "read", u["bart"].id: "read"})
    share(c["jane"], "account", other["id"], users={u["john"].id: "read"})
    mine = saved(create(c["john"], "CntAc", accountId=hers["id"], counted=True))
    _refused(create(c["john"], "CntAc", accountId=hers["id"], counted=False), 409, "accountId",
             "account-chosen-already", msg.text("account-chosen-already"))  # fmt: skip
    _refused(change(c["john"], "CntAc", mine, accountId=other["id"]), 422, "accountId",
             "counted-fixed", msg.text("counted-fixed"))  # fmt: skip
    mine = saved(change(c["john"], "CntAc", mine, counted=False))
    assert mine["counted"] is False
    r = change(c["bart"], "CntAc", mine, counted=True)
    assert r.status_code == 404, r.text
    assert [(e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("resource-not-found", msg.text("resource-not-found"))
    ]


def test_activity_goes_to_the_people_concerned_without_amounts(server, admin_client):
    u, c = setup(server)
    a = new_account(c["jane"], name="Joint checking")
    private = new_account(c["jane"], name="Secret savings", type="savings", mask="0001")
    t = add(c["jane"], a["id"], "-1234.56", payee="Shop")
    add(c["jane"], private["id"], "-9.99", payee="Hidden")
    cats = {x["path"]: x["id"] for x in c["jane"].get("/ui/api/categories").json()["items"]}
    c["jane"].post(
        "/ui/api/transactions/categorize",
        json={"ids": [t["id"]], "categoryId": cats["Food › Groceries"]},
    )
    share(c["jane"], "account", a["id"], users={u["john"].id: "read"})
    john = [x["text"] for x in c["john"].get("/ui/api/activity").json()["items"]]
    assert "Jane changed the category of 1 transaction in Joint checking" in john
    assert "Jane shared Joint checking with John (read)" in john
    assert not any("Secret savings" in x for x in john)
    jane = [x["text"] for x in c["jane"].get("/ui/api/activity").json()["items"]]
    assert any("Secret savings" in x for x in jane)
    assert not any(re.search(r"\d+\.\d\d", x) for x in jane)  # never an amount
    admin = [x["text"] for x in admin_client.get("/ui/api/activity").json()["items"]]
    assert any("Ada Admin" in x and "set up" in x for x in admin)
    assert not any("Joint checking" in x for x in admin)  # admins see only what is shared
    page = c["jane"].get("/ui/api/activity", params={"limit": 1}).json()
    token = page["cursorToken"]
    add(c["jane"], a["id"], "-1.00", payee="x")
    c["jane"].post(
        "/ui/api/transactions/categorize",
        json={"ids": [t["id"]], "categoryId": cats["Food › Dining out"]},
    )
    newer = c["jane"].get("/ui/api/activity/newer", params={"cursorToken": token}).json()
    assert newer == {"outOfDate": True}
    filtered = c["jane"].get("/ui/api/activity", params={"account": private["id"]}).json()
    assert all("Secret savings" in x["text"] for x in filtered["items"])


def test_receivers_see_what_happens_to_what_is_shared_and_its_removal(server):
    """S10.8: whoever a projection or a person is shared with sees its entries in Activity,
    and someone whose share is removed keeps the one entry that says so."""
    u, c = setup(server)
    p = make(
        c["jane"],
        "Prjct",
        name="Retire early",
        goal="savings",
        builtOn={"kind": "typed", "amount": "1000"},
        inputs={"target": 5000, "date": "2031-01-01", "monthly": 0, "fees": 0.1},
    ).json()
    share(c["jane"], "projection", p["id"], users={u["john"].id: "read"})
    texts = [e["text"] for e in c["john"].get("/ui/api/activity").json()["items"]]
    assert any("shared Retire early with John" in t for t in texts), texts
    share(c["jane"], "projection", p["id"], users={u["john"].id: "none"})
    texts = [e["text"] for e in c["john"].get("/ui/api/activity").json()["items"]]
    assert any("stopped sharing Retire early with John" in t for t in texts), texts
    barts = [e["text"] for e in c["bart"].get("/ui/api/activity").json()["items"]]
    assert not any("Retire early" in t for t in barts)


def _link_with(server, peer, household, *people, inactive=()):
    """A live link to a server named `peer` (None: it gave no name), with these people of it
    in this order, those in `inactive` deactivated there; their ids by name."""
    from moolakata import ids
    from moolakata import people as persons
    from moolakata.store.entities.links import Link
    from moolakata.store.entities.users import User

    out = {}
    with server.db.tx(unscoped="test") as s:
        link = Link(createdById=SYSTEM,
                    id=ids.new_id("Link"), state="active", role="inviter", peerName=peer,
                    address="https://peer.test",
                    householdName=household)  # fmt: skip
        s.add(link)
        s.flush()
        for name in people:
            person = persons.make(s, name, "female", SYSTEM)
            u = User(id=ids.new_id("User"), personId=person.id, username=name.lower(),
                     displayName=name, linkId=link.id, remoteId=name.lower(),
                     alertEmails="none", active=name not in inactive)  # fmt: skip
            s.add(u)
            out[name] = u.id
        return link.id, out


def test_the_share_dialog_lists_the_active_people_and_groups_by_name_each_with_its_grant(
    server, admin_client
):
    """S10.4, R3.14: the Share dialog offers the active users but its owner, by name, each
    with their picture, their grant as saved and the groups that give them the item; the
    active groups by name, an empty one too; and each linked server's active people, by
    server name then person, a server without people left out. The owner is an admin here,
    who reads inactive users and groups too, so only the dialog's own choice leaves them out."""
    from moolakata.store.entities.users import User

    u, _ = setup(server)  # made Jane, John, Bart: not in name order
    cy = make_user(server, "cy")
    with server.db.tx(unscoped="test") as s:
        s.get(User, cy.id).active = False
        s.get(User, u["john"].id).avatar = "data:image/png;base64,AAAA"
    zed = make(admin_client, "Group", name="Zed", memberIds=[u["john"].id]).json()
    alpha = make(admin_client, "Group", name="Alpha", memberIds=[]).json()
    idle = make(admin_client, "Group", name="Idle", memberIds=[u["bart"].id]).json()
    saved(change(admin_client, "Group", idle, active=False))
    zulu, zs = _link_with(server, "Zulu", "The Zs", "Yan", "Wes", "Xia", inactive=("Wes",))
    _link_with(server, "Able", "Nobody left", "Vic", inactive=("Vic",))
    unnamed, un = _link_with(server, None, None, "Una")
    a = new_account(admin_client)
    john = saved(create(admin_client, "AcShr", targetId=a["id"], userId=u["john"].id,
                        allow="read"))  # fmt: skip
    empty = saved(create(admin_client, "AcShr", targetId=a["id"], groupId=alpha["id"],
                         allow="write"))  # fmt: skip
    zed_share = saved(create(admin_client, "AcShr", targetId=a["id"], groupId=zed["id"],
                             allow="read"))  # fmt: skip
    v = admin_client.get(f"/ui/api/shares/account/{a['id']}").json()

    def person(uid, name, **kw):
        return {"id": uid, "displayName": name, "avatar": None, "allow": "none", "via": [],
                "shareId": None, "version": 0, "includeReceipts": False,
                "includeDocuments": False, **kw}  # fmt: skip

    via = [{"groupId": zed["id"], "groupName": "Zed", "allow": "read"}]
    assert v["users"] == [
        person(u["bart"].id, "Bart"),
        person(u["jane"].id, "Jane"),
        person(
            u["john"].id,
            "John",
            avatar="data:image/png;base64,AAAA",
            allow="read",
            via=via,
            shareId=john["id"],
            version=john["version"],
        ),
    ]
    groups = [(g["name"], g["allow"], g["members"], g["shareId"]) for g in v["groups"]]
    # Everyone first, its members every active local user (S10.1.8).
    assert groups == [
        ("Everyone", "none", 5, None),
        ("Alpha", "write", 0, empty["id"]),
        ("Zed", "read", 1, zed_share["id"]),
    ]
    assert v["links"] == [
        {"linkId": unnamed, "serverName": "a linked server", "householdName": None,
         "includeReceipts": False, "includeDocuments": False, "users": [person(un["Una"], "Una")]},
        {"linkId": zulu, "serverName": "Zulu", "householdName": "The Zs",
         "includeReceipts": False, "includeDocuments": False,
         "users": [person(zs["Xia"], "Xia"), person(zs["Yan"], "Yan")]},
    ]  # fmt: skip


def test_share_these_accounts_too_gives_a_group_what_each_member_cant_see():
    """S5.1.2: a group the portfolio is shared with gets every account any of its members
    can't see, each once; a group with no members gets nothing and asks for nothing."""
    from moolakata.ui.sharing import _share_too

    got = _share_too({"john": ["a", "b"], "bart": ["b", "c"]}, ["empty", "hh"], ["bart"],
                     {"hh": ["john", "bart"]})  # fmt: skip
    assert [(x.groupId, x.userId, x.accountIds) for x in got] == [("hh", None, ["a", "b", "c"])]


def test_a_share_to_the_admins_group_is_refused_at_the_group(server):
    """S10.4: Admins is never a grantee (GH #865): a share to it is refused at its field, in
    MoolaKata's words."""
    _, c = setup(server)
    from sqlalchemy import select

    from moolakata.store.entities.users import Group

    with server.db.read(unscoped="test") as s:
        admins = s.scalar(select(Group.id).where(Group.builtIn == "admins"))
    a = new_account(c["jane"])
    r = create(c["jane"], "AcShr", targetId=a["id"], allow="read", groupId=admins)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("groupId", "group-is-admins", msg.text("group-is-admins"))
    ]


def test_the_share_dialog_offers_no_admins_group(server):
    """S10.4: the built-in Admins group is not among the groups the Share dialog offers
    (GH #840)."""
    _, c = setup(server)
    a = new_account(c["jane"])
    v = c["jane"].get(f"/ui/api/shares/account/{a['id']}").json()
    assert "Admins" not in [g["name"] for g in v["groups"]]


def test_include_receipts_on_a_share_to_a_local_user_or_a_group_is_refused_at_it(
    server, admin_client
):
    """S11.5.1, R3.11 (GH #755): Include receipts is a linked server's person's, so a grant to
    a local user or a group sending it is refused at `includeReceipts`, made or changed."""
    u, c = setup(server)
    g = make(admin_client, "Group", name="Household", memberIds=[u["john"].id]).json()
    a = new_account(c["jane"])
    grant = {"targetId": a["id"], "allow": "read", "includeReceipts": True}

    def refused(r):
        assert r.status_code == 422, r.text
        assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
            ("includeReceipts", "field-not-of-kind")
        ]

    refused(create(c["jane"], "AcShr", **grant, userId=u["john"].id))
    refused(create(c["jane"], "AcShr", **grant, groupId=g["id"]))
    first = saved(create(c["jane"], "AcShr", targetId=a["id"], allow="read", userId=u["bart"].id))
    refused(change(c["jane"], "AcShr", first, includeReceipts=True))


def _share_op(kind, target, **grantee):
    """One grant at Read, as a create op of the save."""
    entity = share_prefix(kind)
    return {"op": "create", "entity": entity, "id": new_id(entity),
            "fields": {"targetId": target, "allow": "read", **grantee}}  # fmt: skip


def test_a_shares_kind_is_told_once_the_save_commits_to_each_user_it_reaches(
    server, admin_client, monkeypatch
):
    """S12.6: once a save of shares has committed, the live stream tells the users each kind's
    shares reach, once per kind: a user given one, and the members a group given one has now,
    not one who left it nor another group's; two kinds in one save each tell their own."""
    u, c = setup(server)
    cy, dee = make_user(server, "cy"), make_user(server, "dee")
    hh = make(admin_client, "Group", name="Household", memberIds=[u["bart"].id, cy.id]).json()
    saved(change(admin_client, "Group", hh, memberIds={"add": [], "remove": [cy.id]}))
    make(admin_client, "Group", name="Other", memberIds=[dee.id])
    checking = new_account(c["jane"])
    savings = new_account(c["jane"], name="Savings", type="savings", mask="0002")
    p = make(c["jane"], "Portf", name="Family", accountIds=[savings["id"]]).json()
    told = []

    def publish(kind, data=None, users=None, **_):
        if kind not in NUDGES:
            told.append((kind, data, None if users is None else set(users)))

    monkeypatch.setattr(server.events, "publish", publish)

    def save(*ops):
        told.clear()
        r = c["jane"].post("/ui/api/save", json={"ops": list(ops)})
        assert r.status_code == 200, r.text
        return [t for t in told if t[0] != "saved"]  # the save's own event aside

    assert save(
        _share_op("account", checking["id"], userId=u["john"].id),
        _share_op("account", checking["id"], groupId=hh["id"]),
    ) == [("share", {"kind": "account"}, {u["john"].id, u["bart"].id})]
    assert save(
        _share_op("account", savings["id"], userId=dee.id),
        _share_op("portfolio", p["id"], groupId=hh["id"]),
    ) == [
        ("share", {"kind": "account"}, {dee.id}),
        ("share", {"kind": "portfolio"}, {u["bart"].id}),
    ]


def test_a_share_with_a_group_is_in_activity_naming_the_group(server, admin_client):
    """S10.8: a share given to a group says, in Activity, which group it was given to."""
    u, c = setup(server)
    g = make(admin_client, "Group", name="Household", memberIds=[u["john"].id]).json()
    a = new_account(c["jane"], name="Joint checking")
    share(c["jane"], "account", a["id"], groups={g["id"]: "read"})
    texts = [x["text"] for x in c["jane"].get("/ui/api/activity").json()["items"]]
    assert "Jane shared Joint checking with Household (read)" in texts


def test_a_share_someone_else_gave_stays_in_the_owners_activity_once_the_item_is_deleted(
    server, admin_client
):
    """S10.8: a share is the item's owner's concern though an admin gave it, and a deleted
    item's entries stay for its owner: Jane deletes Ruth, whom an admin shared with John."""
    u, c = setup(server)
    ruth = make(c["jane"], "Persn", name="Ruth Doe", sex="female", birthDate="1950-01-01").json()
    share(admin_client, "person", ruth["id"], users={u["john"].id: "read"})
    ruth = c["jane"].get(f"/ui/api/persons/{ruth['id']}").json()
    saved(remove(c["jane"], "Persn", ruth))
    texts = [x["text"] for x in c["jane"].get("/ui/api/activity").json()["items"]]
    assert "Ada Admin shared something with John (read)" in texts


def test_more_sent_to_a_linked_server_needs_the_password_again(server):
    """S13.7.2, S11.5.1: a grant to a linked server's person, or Include receipts turned on in
    one, needs the password given in the last 10 minutes; a grant to a local user, or one to
    a linked person changed with Include receipts left off, doesn't."""
    from conftest import stale

    u, c = setup(server)
    a = new_account(c["jane"])
    ann, _ = _linked_user(server, "Ann")
    bea, _ = _linked_user(server, "Bea")
    beas = saved(create(c["jane"], "AcShr", targetId=a["id"], userId=bea, allow="read"))
    stale(server)
    again = (403, None, "reauth-required", msg.text("reauth-required"))
    _refused(create(c["jane"], "AcShr", targetId=a["id"], userId=ann, allow="read"), *again)
    saved(create(c["jane"], "AcShr", targetId=a["id"], userId=u["john"].id, allow="read"))
    beas = saved(change(c["jane"], "AcShr", beas, includeReceipts=False))
    _refused(change(c["jane"], "AcShr", beas, includeReceipts=True), *again)


def test_a_linked_persons_grant_keeps_include_receipts_as_saved(server):
    """S11.5.1: Include receipts on a grant to a linked server's person is kept as saved:
    made on, turned off, turned on again; the dialog shows it on the person and their server."""
    _, c = setup(server)
    a = new_account(c["jane"])
    ann, _ = _linked_user(server, "Ann")

    def shown():
        v = c["jane"].get(f"/ui/api/shares/account/{a['id']}").json()
        (server_,) = v["links"]
        return server_["includeReceipts"], server_["users"][0]["includeReceipts"]

    g = saved(create(c["jane"], "AcShr", targetId=a["id"], userId=ann, allow="read",
                     includeReceipts=True))  # fmt: skip
    assert g["includeReceipts"] is True and shown() == (True, True)
    g = saved(change(c["jane"], "AcShr", g, includeReceipts=False))
    assert g["includeReceipts"] is False and shown() == (False, False)
    g = saved(change(c["jane"], "AcShr", g, includeReceipts=True))
    assert g["includeReceipts"] is True and shown() == (True, True)


def test_a_grant_changed_or_taken_away_is_told_to_whoever_it_reached(server, admin_client,
                                                                     monkeypatch):  # fmt: skip
    """S12.6: a grant changed tells its user, and one taken away tells its group's members,
    once the save has committed."""
    u, c = setup(server)
    hh = make(admin_client, "Group", name="Household", memberIds=[u["bart"].id]).json()
    a = new_account(c["jane"])
    johns = saved(create(c["jane"], "AcShr", targetId=a["id"], userId=u["john"].id,
                         allow="read"))  # fmt: skip
    hhs = saved(create(c["jane"], "AcShr", targetId=a["id"], groupId=hh["id"], allow="read"))
    told = []
    monkeypatch.setattr(server.events, "publish",
                        lambda kind, data=None, users=None, **_: kind in NUDGES or told.append(
                            (kind, data, None if users is None else set(users))))  # fmt: skip
    saved(change(c["jane"], "AcShr", johns, allow="write"))
    saved(remove(c["jane"], "AcShr", hhs))
    assert [t for t in told if t[0] != "saved"] == [
        ("share", {"kind": "account"}, {u["john"].id}),
        ("share", {"kind": "account"}, {u["bart"].id}),
    ]


def test_a_grant_given_changed_and_taken_away_is_each_in_activity(server):
    """S10.8: Activity says what a grant allows when it is given and when that changes, and
    when it is taken away."""
    u, c = setup(server)
    a = new_account(c["jane"], name="Joint checking")
    g = saved(create(c["jane"], "AcShr", targetId=a["id"], userId=u["john"].id, allow="read"))
    g = saved(change(c["jane"], "AcShr", g, allow="write"))
    saved(remove(c["jane"], "AcShr", g))
    texts = [x["text"] for x in c["jane"].get("/ui/api/activity").json()["items"]]
    assert texts[:3] == [
        "Jane stopped sharing Joint checking with John",
        "Jane changed John's access to Joint checking (write)",
        "Jane shared Joint checking with John (read)",
    ]


def test_a_grant_records_who_made_it_and_who_took_it_away(server):
    """schema.md's who-columns: a grant keeps who made it, and who took it away."""
    from moolakata.store.entities.sharing import SHARE_ENTITIES

    u, c = setup(server)
    a = new_account(c["jane"])
    g = saved(create(c["jane"], "AcShr", targetId=a["id"], userId=u["john"].id, allow="read"))
    with server.db.read(unscoped="test") as s:
        assert s.get(SHARE_ENTITIES["account"], g["id"]).createdById == u["jane"].id
    saved(remove(c["jane"], "AcShr", g))
    with server.db.read(unscoped="test") as s:
        row = s.get(SHARE_ENTITIES["account"], g["id"])
        assert (row.deleted, row.deletedById) == (True, u["jane"].id)


def test_each_share_kinds_record_is_in_the_contract_with_its_items_prefix():
    """S17.3.9.2: each shareable kind's grant is a record of the save the browser's drafts
    type from the contract: named for its table, marked with its prefix, described as a grant,
    its item an id of that kind's table."""
    from moolakata import contract
    from moolakata.ui.sharing import ShareFields

    doc: dict = {}
    contract._saved(doc)
    schemas = doc["components"]["schemas"]
    got = {name: (x["x-entity"], x["properties"]["targetId"]["x-prefix"], x["description"])
           for name, x in schemas.items() if name.endswith("ShareRecord")}  # fmt: skip
    d = ShareFields.__doc__
    assert got == {
        "AccountShareRecord": ("AcShr", "Acct", d),
        "BudgetShareRecord": ("BdShr", "Bdgt", d),
        "DocumentShareRecord": ("DcShr", "Docmt", d),
        "GivingPlanShareRecord": ("GvShr", "GvPln", d),
        "PersonShareRecord": ("PnShr", "Persn", d),
        "PortfolioShareRecord": ("PfShr", "Portf", d),
        "ProjectionShareRecord": ("PjShr", "Prjct", d),
        "TaxBookShareRecord": ("TbShr", "TaxBk", d),
    }


def test_each_share_kinds_save_kind_works_on_its_own_kind_and_table():
    """S13.8.11: each shareable kind's grants are a save kind of their own: its share table's
    prefix and entity; a record named for its table, described as a grant, whose item is a
    required id of the kind's own table; the save's work given that kind and table; and an
    answer that is the record with its id and version."""
    from moolakata.store.entities.sharing import SHARE_ENTITIES
    from moolakata.ui import sharing as ui

    prefixes = {"account": ("AcShr", "Acct"), "budget": ("BdShr", "Bdgt"),
                "giving-plan": ("GvShr", "GvPln"),
                "person": ("PnShr", "Persn"), "portfolio": ("PfShr", "Portf"),
                "projection": ("PjShr", "Prjct"), "tax-book": ("TbShr", "TaxBk"),
                "document": ("DcShr", "Docmt")}  # fmt: skip
    assert set(SHARE_ENTITIES) == set(prefixes)
    for kind, entity in SHARE_ENTITIES.items():
        k = ui._share_kind(kind, entity)
        own, target = prefixes[kind]
        assert (k.prefix, k.entity) == (own, entity)
        assert k.fields.__name__ == f"{entity.__name__}Record"
        assert issubclass(k.fields, ui.ShareFields)
        assert k.fields.__doc__ == ui.ShareFields.__doc__
        schema = k.fields.model_json_schema()
        assert schema["properties"]["targetId"]["x-prefix"] == target
        assert "targetId" in schema["required"]
        work = [(f.func, f.args) for f in (k.create, k.editable, k.update, k.delete)]
        assert work == [
            (ui._share_create, (kind, entity)),
            (ui._share_editable, (kind, entity)),
            (ui._share_update, (kind,)),
            (ui._share_delete, (kind,)),
        ]
        assert k.current is ui._share_current
        assert k.read.func is ui._share_read
        read_entity, out = k.read.args
        assert read_entity is entity and out.__name__ == f"{entity.__name__}Out"
        assert issubclass(out, k.fields)
        own_fields = [(f, out.model_fields[f].annotation, out.model_fields[f].is_required())
                      for f in ("id", "version")]  # fmt: skip
        assert own_fields == [("id", str, True), ("version", int, True)]


def test_taking_a_share_away_drops_only_the_tags_of_whoever_no_longer_reaches_it(
    server, admin_client
):
    """S10.4: John's share taken away drops his tags on the account; Bart, who still reaches
    it through his group, and Jane, its owner, keep theirs."""
    u, c = setup(server)
    hh = make(admin_client, "Group", name="Household", memberIds=[u["bart"].id]).json()
    a = new_account(c["jane"])
    t = add(c["jane"], a["id"], "-5.00", payee="Shop")
    johns = saved(create(c["jane"], "AcShr", targetId=a["id"], userId=u["john"].id,
                         allow="write"))  # fmt: skip
    saved(create(c["jane"], "AcShr", targetId=a["id"], groupId=hh["id"], allow="write"))
    for who in ("jane", "john", "bart"):
        t = c[who].get(f"/ui/api/transactions/{t['id']}").json()
        saved(change(c[who], "Txn", t, tagIds={"add": [tag(c[who], who)], "remove": []}))
    saved(remove(c["jane"], "AcShr", johns))
    saved(create(c["jane"], "AcShr", targetId=a["id"], userId=u["john"].id, allow="read"))
    tags = {w: c[w].get(f"/ui/api/transactions/{t['id']}").json()["tags"]
            for w in ("jane", "john", "bart")}  # fmt: skip
    assert tags == {"jane": ["jane"], "john": [], "bart": ["bart"]}


def test_each_receiver_sets_count_in_my_totals_once_for_each_account_shared_with_them(server):
    """S10.7: Count in my totals is each receiver's own, one for each account: John's on one
    account leaves Bart free to set his on it, and John free to set his on another; a
    receiver's off stays off."""
    u, c = setup(server)
    hers = new_account(c["jane"], openingBalance="100.00", openingDate="2026-01-01")
    other = new_account(c["jane"], name="Other", openingBalance="7.00", openingDate="2026-01-01")
    share(c["jane"], "account", hers["id"], users={u["john"].id: "read", u["bart"].id: "read"})
    share(c["jane"], "account", other["id"], users={u["john"].id: "read"})
    saved(create(c["john"], "CntAc", accountId=hers["id"], counted=True))
    assert saved(create(c["john"], "CntAc", accountId=other["id"], counted=True))["counted"]
    bart = saved(create(c["bart"], "CntAc", accountId=hers["id"], counted=False))
    assert bart["counted"] is False
    johns = c["john"].get("/ui/api/portfolios/all").json()
    assert (sorted(johns["accountIds"]), johns["value"]) == (
        sorted([hers["id"], other["id"]]), "107.00")  # fmt: skip
    barts = c["bart"].get("/ui/api/portfolios/all").json()
    assert (barts["accountIds"], barts["value"]) == ([], "0.00")


def test_count_in_my_totals_is_its_receivers_own_even_read_as_the_server(server):
    """S10.7: the accounts a user counts are their own live records ticked, and only theirs
    changes or makes one, also in a session that isn't scoped to them (schema.md §7.6)."""
    from moolakata.errors import Problem
    from moolakata.store.entities.sharing import CountedAccount
    from moolakata.store.entities.users import User
    from moolakata.ui import save, sharing
    from moolakata.ui.deps import Caller
    from moolakata.ui.sharing import CountedRecord, counted_for

    u, c = setup(server)
    a, b, d, e = (new_account(c["jane"], name=n) for n in ("A", "B", "D", "E"))
    for x in (a, b, d):
        share(c["jane"], "account", x["id"], users={u["john"].id: "read"})
    share(c["jane"], "account", a["id"], users={u["john"].id: "read", u["bart"].id: "read"})
    share(c["jane"], "account", e["id"], users={u["bart"].id: "read"})
    saved(create(c["john"], "CntAc", accountId=a["id"], counted=True))
    gone = saved(create(c["john"], "CntAc", accountId=b["id"], counted=True))
    saved(remove(c["john"], "CntAc", gone))
    saved(create(c["john"], "CntAc", accountId=d["id"], counted=False))
    barts = saved(create(c["bart"], "CntAc", accountId=e["id"], counted=True))

    def ctx(s, who):
        return save.Ctx(s, Caller(s.get(User, u[who].id), s, False), None, frozenset())

    with server.db.tx(unscoped="test") as s:
        assert counted_for(s, u["john"].id) == {a["id"]}
        for row in (gone, barts):
            with pytest.raises(Problem) as refused:
                sharing._counted_editable(ctx(s, "john"), row["id"])
            assert (refused.value.status, refused.value.code, refused.value.detail) == (
                404, "resource-not-found", msg.text("resource-not-found"))  # fmt: skip
        # Bart sets his own on A, which John counts.
        new = new_id("CntAc")
        sharing._counted_create(
            ctx(s, "bart"), new, CountedRecord(accountId=a["id"], counted=False)
        )
        assert (s.get(CountedAccount, new).userId, s.get(CountedAccount, new).counted) == (
            u["bart"].id, False)  # fmt: skip
        s.rollback()


def test_the_share_dialog_offers_no_one_removed_though_left_active(server, admin_client):
    """S10.4: the Share dialog offers nothing removed: a user, a group, a linked server's link or
    one of its people deleted (rows made by hand, still active) is left out beside the live
    ones. The owner's session reads none of them; the dialog leaves them out itself too, read
    as the server reads it."""
    from sqlalchemy import select

    from moolakata.store.entities.links import Link
    from moolakata.store.entities.users import Group, User
    from moolakata.ui import sharing as sharing_ui

    liv, rex = make_user(server, "liv"), make_user(server, "rex")
    kept = make(admin_client, "Group", name="Kept", memberIds=[]).json()
    gone = make(admin_client, "Group", name="Gone", memberIds=[]).json()
    live, people = _link_with(server, "Live", "The Ls", "Lea", "Lou")
    dead, _ = _link_with(server, "Dead", "The Ds", "Dee")
    with server.db.tx(unscoped="test: removed, as no save leaves them") as s:
        s.get(User, rex.id).mark_deleted(SYSTEM)
        s.get(Group, gone["id"]).mark_deleted(SYSTEM)
        s.get(Link, dead).mark_deleted(SYSTEM)
        s.get(User, people["Lou"]).mark_deleted(SYSTEM)
    a = new_account(admin_client)
    with server.db.read(unscoped="test: the dialog read as the server") as s:
        owner = s.scalars(select(User).where(User.username == "admin")).one()
        unscoped = sharing_ui.view(s, owner, "account", a["id"]).model_dump()
    for v in (admin_client.get(f"/ui/api/shares/account/{a['id']}").json(), unscoped):
        # Read as the server, the System user is there too, never offered by the API.
        assert [x["id"] for x in v["users"] if x["id"] != SYSTEM] == [liv.id]
        assert [g["id"] for g in v["groups"]] == [EVERYONE, kept["id"]]
        assert [(x["linkId"], [p["displayName"] for p in x["users"]]) for x in v["links"]] == [
            (live, ["Lea"])
        ]


def test_a_write_to_a_shared_accounts_transactions_tells_everyone_who_reads_it(server, monkeypatch):
    """S12.6, S12.20.1.1: a transaction saved in a shared account tells everyone who reads the
    account (`transactions`), and an Activity entry everyone it shows to (`activity`), as bare
    events; no one else hears them, and a write rolled back tells no one."""
    u, c = setup(server)
    a = new_account(c["jane"])
    share(c["jane"], "account", a["id"], users={u["john"].id: "read"})
    told = []
    monkeypatch.setattr(
        server.events,
        "publish",
        lambda kind, data=None, users=None, **kw: told.append((kind, data, set(users or ()))),
    )
    add(c["jane"], a["id"], "-3.00", payee="Shop")
    heard = {kind: who for kind, data, who in told if kind in ("transactions", "activity")}
    assert heard["transactions"] == {u["jane"].id, u["john"].id}
    assert u["bart"].id not in heard["transactions"]
    assert all(data in (None, {}) for kind, data, _ in told if kind == "transactions")
    # A change of a split or a tag reaches the same readers through its transaction.
    told.clear()
    t = c["jane"].get("/ui/api/transactions").json()["items"][0]
    groceries = tag(c["jane"], "groceries")
    told.clear()
    assert change(c["jane"], "Txn", t, tagIds=[groceries]).status_code == 200
    assert ("transactions", None, {u["jane"].id, u["john"].id}) in told
    # An Activity entry (Jane shares with Bart) reaches those it shows to: Jane, Bart.
    told.clear()
    share(c["jane"], "account", a["id"], users={u["john"].id: "read", u["bart"].id: "read"})
    activity = set().union(*(who for kind, _, who in told if kind == "activity"))
    assert {u["jane"].id, u["bart"].id} <= activity
    # Rolled back: nothing.
    told.clear()
    with pytest.raises(RuntimeError), server.db.tx(unscoped="test: rolled back") as s:
        from moolakata.store.entities.accounts import Transaction

        s.get(Transaction, t["id"]).memo = "never"
        s.flush()
        raise RuntimeError
    assert [k for k, *_ in told if k == "transactions"] == []


def test_a_write_stands_when_telling_its_readers_fails(server, caplog):
    """The telling comes after the commit: a listener that fails is logged, and the write it
    was told of stands."""
    _, c = setup(server)
    a = new_account(c["jane"])

    def boom(touched):
        raise RuntimeError("the stream is down")

    server.db.on_commit = boom
    try:
        add(c["jane"], a["id"], "-2.00", payee="Kept")
    finally:
        server.hear_writes()
    assert [t["payee"] for t in c["jane"].get("/ui/api/transactions").json()["items"]] == ["Kept"]
    assert "telling who reads what a write touched" in caplog.text
