"""Public and private tags through the API (requirements S2.6.1, S9.6.1, S12.2.3.3): who sees a
tag, who renames, recolors, deletes and makes it public, and what each does to the transactions
and documents carrying it. Jane makes the tags; John reads and writes her account through a share
(the other user); the admin is the third."""

import pytest
from conftest import make_user, sign_in
from edits import attach, change, new_id, remove, saved, share
from test_accounts import add, new_account
from test_documents import png, upload

from moolakata import words as msg


@pytest.fixture
def hh(server, admin_client):
    """Jane's account, shared with John to write, holding a transaction with a document."""
    u = {n: make_user(server, n) for n in ("jane", "john")}
    c = {**{n: sign_in(server, n) for n in u}, "admin": admin_client}
    acct = new_account(c["jane"])
    assert share(c["jane"], "account", acct["id"], users={u["john"].id: "write"}).status_code == 200
    t = add(c["jane"], acct["id"], "-4.00", "2026-09-01", payee="Lunch")
    rid = upload(c["jane"], png()).json()["id"]
    assert saved(attach(c["jane"], rid, t["id"]))["itemId"] == t["id"]
    return u, c, acct, t["id"], rid


def new_tag(c, name: str, public: bool = False, **fields):
    op = {
        "op": "create",
        "entity": "Tag",
        "id": new_id("Tag"),
        "fields": {"name": name, "public": public, **fields},
    }
    return c.post("/ui/api/save", json={"ops": [op]})


def listed(c) -> dict[str, dict]:
    return {
        f"{t['name']}:{'public' if t['public'] else 'private'}": t
        for t in c.get("/ui/api/tags").json()["items"]
    }


def _item(c, kind: str, item_id: str) -> dict:
    if kind == "transaction":
        return c.get(f"/ui/api/transactions/{item_id}").json()
    return c.get(f"/ui/api/documents/{item_id}").json()


def tag_item(c, kind: str, item_id: str, tag_ids: list[str]):
    """The tags the caller sees on the item made `tag_ids`, as its dialog's draft sets them."""
    rec = _item(c, kind, item_id)
    entity = "Txn" if kind == "transaction" else "Docmt"
    return change(c, entity, rec, tagIds=tag_ids)


def names_on(c, kind: str, item_id: str) -> list[str]:
    return sorted(_item(c, kind, item_id)["tags"])


def test_the_list_is_the_users_private_tags_and_the_households_public_ones(hh):
    """S2.6.1.4: each with its kind, its color, its maker and what the reader may do."""
    u, c, *_ = hh
    saved(new_tag(c["jane"], "mine"))
    saved(new_tag(c["jane"], "home", public=True))
    saved(new_tag(c["john"], "his"))
    jane, john, admin = (listed(c[n]) for n in ("jane", "john", "admin"))
    assert set(jane) == {"home:public", "mine:private"}
    assert set(john) == {"home:public", "his:private"}
    assert set(admin) == {"home:public"}, "an admin sees no one's private tags"
    home = john["home:public"]
    assert (home["ownerId"], home["ownerName"]) == (u["jane"].id, "Jane")
    assert not home["access"]["writable"] and not home["access"]["mine"]
    assert jane["home:public"]["access"]["writable"] and jane["home:public"]["access"]["mine"]
    assert admin["home:public"]["access"]["writable"]
    assert jane["mine:private"]["access"]["deletable"]
    # In turn: Jane's first two are c1 and c2; John's his sees home, so it is c2 too.
    assert (jane["mine:private"]["color"], jane["home:public"]["color"]) == ("c1", "c2")
    assert john["his:private"]["color"] == "c2"


# Who changes a tag (S2.6.1.3): a private one its user alone, whom no one else even reads; a
# public one its maker and an admin, another reading it without changing it.
WHO = [
    (False, "jane", 200),
    (False, "admin", 404),
    (False, "john", 404),
    (True, "jane", 200),
    (True, "admin", 200),
    (True, "john", 403),
]


@pytest.mark.parametrize("what", ["rename", "color", "delete"])
@pytest.mark.parametrize(("public", "who", "status"), WHO)
def test_who_renames_recolors_and_deletes_a_tag(hh, public, who, status, what):
    _, c, *_ = hh
    t = saved(new_tag(c["jane"], "work", public=public))
    if what == "rename":
        r = change(c[who], "Tag", t, name="office")
    elif what == "color":
        r = change(c[who], "Tag", t, color="c12")
    else:
        r = remove(c[who], "Tag", t)
    assert r.status_code == status, r.text
    mine = listed(c["jane"])
    key = f"work:{'public' if public else 'private'}"
    if status != 200:
        code = "tag-not-yours" if status == 403 else "resource-not-found"
        assert [e["code"] for e in r.json()["errors"]] == [code]
        assert mine[key]["color"] == t["color"]
    elif what == "rename":
        assert key not in mine and f"office:{key.split(':')[1]}" in mine
    elif what == "color":
        assert mine[key]["color"] == "c12"
    else:
        assert key not in mine


@pytest.mark.parametrize("kind", ["transaction", "document"])
def test_a_public_tag_on_an_item_is_seen_by_all_who_see_it_and_a_private_one_by_its_user(hh, kind):
    """S2.6.1, S9.6.1: Jane's public tag on the item shows to John, who reads it; her private
    one doesn't. John's tags leave her private one on it, and his taking the public one off
    takes it off for her too, as tagging is an edit."""
    _, c, _, txn, rid = hh
    item = txn if kind == "transaction" else rid
    home = saved(new_tag(c["jane"], "home", public=True))
    mine = saved(new_tag(c["jane"], "mine"))
    his = saved(new_tag(c["john"], "his"))
    assert tag_item(c["jane"], kind, item, [home["id"], mine["id"]]).status_code == 200
    assert names_on(c["jane"], kind, item) == ["home", "mine"]
    assert names_on(c["john"], kind, item) == ["home"]
    r = tag_item(c["john"], kind, item, [home["id"], his["id"]])
    assert r.status_code == 200, r.text
    assert names_on(c["jane"], kind, item) == ["home", "mine"]
    assert names_on(c["john"], kind, item) == ["his", "home"]
    assert tag_item(c["john"], kind, item, [his["id"]]).status_code == 200
    assert names_on(c["jane"], kind, item) == ["mine"]
    # Another's private tag is no tag of John's to set.
    r = tag_item(c["john"], kind, item, [mine["id"]])
    assert r.status_code == 422
    assert [e["code"] for e in r.json()["errors"]] == ["tag-unknown"]


@pytest.mark.parametrize("kind", ["transaction", "document"])
def test_only_who_can_change_the_item_sets_its_tags(hh, kind):
    """S2.6.1, S9.6.1: tagging is an edit. Read only, John adds no tag to the item, public or
    his own, and takes no public one off; his own private tags, put on while he could change
    it, he may take off, and nothing else in the same change."""
    u, c, acct, txn, rid = hh
    item = txn if kind == "transaction" else rid
    home = saved(new_tag(c["jane"], "home", public=True))
    his = saved(new_tag(c["john"], "his"))
    mine, more = saved(new_tag(c["john"], "mine")), saved(new_tag(c["john"], "more"))
    on = [home["id"], mine["id"], more["id"]]
    assert tag_item(c["john"], kind, item, on).status_code == 200
    assert share(c["jane"], "account", acct["id"], users={u["john"].id: "read"}).status_code == 200
    for tags in ([*on, his["id"]], [mine["id"], more["id"]], [more["id"], his["id"]]):
        r = tag_item(c["john"], kind, item, tags)
        assert r.status_code == 403, r.text
    assert names_on(c["john"], kind, item) == ["home", "mine", "more"]
    # His own private one taken off: allowed, the public one and his other staying.
    r = tag_item(c["john"], kind, item, [home["id"], more["id"]])
    assert r.status_code == 200, r.text
    assert names_on(c["john"], kind, item) == ["home", "more"]
    assert names_on(c["jane"], kind, item) == ["home"]
    if kind == "transaction":
        # Taking one off is all he may change: with another field, the change is refused.
        rec = _item(c["john"], kind, item)
        r = change(c["john"], "Txn", rec, tagIds=[home["id"]], memo="mine now")
        assert r.status_code == 403, r.text
    else:
        rec = _item(c["john"], kind, item)
        r = change(c["john"], "Docmt", rec, tagIds=[home["id"]], notes="mine now")
        assert r.status_code == 403, r.text
    assert names_on(c["john"], kind, item) == ["home", "more"]


def test_the_tags_page_counts_transactions_and_documents_apart(hh):
    """S12.2.3.3: how many transactions and documents each is on, rules in its uses alone."""
    _, c, _, txn, rid = hh
    work = saved(new_tag(c["jane"], "work", public=True))
    for kind, item in (("transaction", txn), ("document", rid)):
        assert tag_item(c["jane"], kind, item, [work["id"]]).status_code == 200
    for who in ("jane", "john"):
        t = listed(c[who])["work:public"]
        assert (t["transactions"], t["documents"], t["uses"]) == (1, 1, 2), who
    assert listed(c["admin"])["work:public"]["transactions"] == 0, "counts what its reader sees"


def make_public(c, t: dict):
    return c.post(f"/ui/api/tags/{t['id']}/public", headers={"If-Match": str(t["version"])})


def test_a_private_tag_made_public_is_the_households_with_its_color(hh):
    """S2.6.1.1: John then sees it with what carries it; it is never made private again."""
    _, c, _, txn, rid = hh
    work = saved(new_tag(c["jane"], "work"))
    work = saved(change(c["jane"], "Tag", work, color="c7"))
    for kind, item in (("transaction", txn), ("document", rid)):
        assert tag_item(c["jane"], kind, item, [work["id"]]).status_code == 200
    # Made public only by Make Public, never by a save of it.
    r = change(c["jane"], "Tag", work, public=True)
    assert [(e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("tag-private-fixed", msg.text("tag-private-fixed"))
    ]
    r = make_public(c["jane"], work)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["id"], out["public"], out["color"]) == (work["id"], True, "c7")
    assert names_on(c["john"], "transaction", txn) == ["work"]
    assert names_on(c["john"], "document", rid) == ["work"]
    again = make_public(c["jane"], out)
    assert again.status_code == 409 and again.json()["errors"][0]["code"] == "tag-public-already"
    back = change(c["jane"], "Tag", out, public=False)
    assert [e["code"] for e in back.json()["errors"]] == ["tag-public-fixed"]
    activity = [x["kind"] for x in c["jane"].get("/ui/api/activity").json()["items"]]
    assert "tag.made-public" in activity


def test_a_private_tag_made_public_where_a_public_one_has_its_name_takes_that_one(hh):
    """S2.6.1.1, S2.6.1.5.2: its transactions and documents take John's public dining, and its
    color, and the private one goes."""
    _, c, _, txn, rid = hh
    saved(new_tag(c["john"], "dining", public=True))
    # A private one isn't made while the public one has the name: made before it.
    assert new_tag(c["jane"], "dining").json()["errors"][0]["code"] == "tag-public-taken"
    public = listed(c["jane"])["dining:public"]
    saved(change(c["john"], "Tag", public, name="eating"))
    mine = saved(new_tag(c["jane"], "dining"))
    saved(change(c["john"], "Tag", listed(c["john"])["eating:public"], name="dining"))
    for kind, item in (("transaction", txn), ("document", rid)):
        assert tag_item(c["jane"], kind, item, [mine["id"]]).status_code == 200
    r = make_public(c["jane"], mine)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == public["id"]
    have = listed(c["jane"])
    assert set(have) == {"dining:public"}
    assert (have["dining:public"]["transactions"], have["dining:public"]["documents"]) == (1, 1)
    assert have["dining:public"]["color"] == public["color"]


@pytest.mark.parametrize("merged", [False, True])
def test_make_public_is_refused_while_the_tag_is_on_what_its_user_can_only_read(hh, merged):
    """S2.6.1.1, S9.6.1: made public, the tag is set publicly on all it is on. John's, put on
    while he could write, is refused once his share is narrowed to Read, naming how many, as
    its merge into Jane's public tag of its name is; taken off them, it is made public."""
    u, c, acct, txn, rid = hh
    other = add(c["jane"], acct["id"], "-6.00", "2026-09-02", payee="Dinner")["id"]
    his = saved(new_tag(c["john"], "his"))
    if merged:
        saved(new_tag(c["jane"], "his", public=True))
    for kind, item in (("transaction", txn), ("transaction", other), ("document", rid)):
        assert tag_item(c["john"], kind, item, [his["id"]]).status_code == 200
    assert share(c["jane"], "account", acct["id"], users={u["john"].id: "read"}).status_code == 200
    his = listed(c["john"])["his:private"]
    r = make_public(c["john"], his)
    assert r.status_code == 409, r.text
    assert [(e["code"], e["message"]) for e in r.json()["errors"]] == [
        (
            "tag-on-read-only",
            msg.text(
                "tag-on-read-only", {"on": "on 2 transactions and 1 document you can only read"}
            ),
        )
    ]
    assert names_on(c["jane"], "transaction", txn) == [], "nothing set publicly"
    # Taken off them, still only reading them (S2.6.1), it is made public.
    for kind, item in (("transaction", txn), ("transaction", other), ("document", rid)):
        assert tag_item(c["john"], kind, item, []).status_code == 200
    r = make_public(c["john"], listed(c["john"])["his:private"])
    assert r.status_code == 200, r.text
    assert set(listed(c["john"])) == {"his:public"}


def test_make_public_is_its_users_alone_at_the_version_they_read(hh):
    _, c, *_ = hh
    work = saved(new_tag(c["jane"], "work"))
    for who in ("john", "admin"):
        assert make_public(c[who], work).status_code == 404
    stale = make_public(c["jane"], {**work, "version": work["version"] + 1})
    assert stale.status_code == 412
    r = c["jane"].post(f"/ui/api/tags/{work['id']}/public")
    assert r.status_code == 428


def test_a_public_tag_deleted_comes_off_everyones_transactions_and_documents(hh):
    """S2.6.1.3, S12.2.3.3: an admin deletes Jane's public tag: it comes off what John tagged
    with it as well."""
    _, c, _, txn, rid = hh
    home = saved(new_tag(c["jane"], "home", public=True))
    assert tag_item(c["john"], "transaction", txn, [home["id"]]).status_code == 200
    assert tag_item(c["john"], "document", rid, [home["id"]]).status_code == 200
    assert remove(c["admin"], "Tag", listed(c["admin"])["home:public"]).status_code == 200
    for who in ("jane", "john"):
        assert names_on(c[who], "transaction", txn) == []
        assert names_on(c[who], "document", rid) == []


@pytest.mark.parametrize("color", ["c0", "c13", "C1", "c01", "#b2403d", "blue", "", 3])
def test_a_color_that_is_no_key_of_the_palette_is_refused_at_the_color(hh, color):
    """S2.6.1.5.1, S12.8.1.2: a tag keeps its color's key; a color's value, a key past the
    palette or anything else is refused at the color, and the tag keeps the one it had."""
    _, c, *_ = hh
    t = saved(new_tag(c["jane"], "work"))
    r = change(c["jane"], "Tag", t, color=color)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] in (
        [("color", "color-invalid")],
        [("color", "input.value-not-text")],
    )
    assert listed(c["jane"])["work:private"]["color"] == t["color"]


@pytest.mark.parametrize("public", [False, True])
def test_a_tag_made_with_a_color_keeps_it_and_one_made_without_takes_the_next_in_turn(hh, public):
    """S2.6.1.5.1: the color a tag is made with is its own, out of turn; the next one made
    without a color takes the next in turn, the count of tags its maker then sees."""
    _, c, *_ = hh
    assert saved(new_tag(c["jane"], "work", public, color="c9"))["color"] == "c9"
    assert saved(new_tag(c["jane"], "home", public))["color"] == "c2"


@pytest.mark.parametrize("color", ["c0", "c13", "C1", "c01", "#b2403d", "blue", "", 3])
def test_a_tag_made_with_a_color_that_is_no_key_is_refused_at_the_color(hh, color):
    """S2.6.1.5.1, S12.8.1.2: refused as a change of color is, and no tag is made."""
    _, c, *_ = hh
    r = new_tag(c["jane"], "work", color=color)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] in (
        [("color", "color-invalid")],
        [("color", "input.value-not-text")],
    )
    assert listed(c["jane"]) == {}


@pytest.mark.parametrize("key", ["c1", "c12"])
def test_each_key_of_the_palette_is_a_tags_color(hh, key):
    """S2.6.1.5.2: its first and last keys, kept as given."""
    _, c, *_ = hh
    t = saved(new_tag(c["jane"], "work"))
    assert saved(change(c["jane"], "Tag", t, color=key))
    assert listed(c["jane"])["work:private"]["color"] == key


def test_a_rename_onto_a_public_tags_name_is_refused_and_a_public_one_onto_a_private_one_isnt(hh):
    """S2.6.1.2: a private tag isn't named as a public one is; a public tag may share its name
    with private tags."""
    _, c, *_ = hh
    saved(new_tag(c["john"], "home", public=True))
    mine = saved(new_tag(c["jane"], "mine"))
    r = change(c["jane"], "Tag", mine, name="Home")
    assert [(e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("tag-public-taken", msg.text("tag-public-taken", {"name": "home"}))
    ]
    work = saved(new_tag(c["jane"], "work", public=True))
    assert saved(change(c["jane"], "Tag", work, name="mine"))["name"] == "mine"
    assert set(listed(c["jane"])) == {"home:public", "mine:public", "mine:private"}
    other = saved(new_tag(c["jane"], "other", public=True))
    r = change(c["jane"], "Tag", other, name="home")
    assert r.json()["errors"][0]["code"] == "tag-public-taken"


def test_a_removed_receivers_private_tags_go_and_public_ones_stay(hh):
    """S10.4: taken off the share, John loses his private tags on Jane's transactions; a public
    tag he set is the household's, and stays."""
    u, c, acct, txn, _ = hh
    home = saved(new_tag(c["john"], "home", public=True))
    his = saved(new_tag(c["john"], "his"))
    assert tag_item(c["john"], "transaction", txn, [home["id"], his["id"]]).status_code == 200
    assert share(c["jane"], "account", acct["id"], users={u["john"].id: "none"}).status_code == 200
    assert names_on(c["jane"], "transaction", txn) == ["home"]
    assert share(c["jane"], "account", acct["id"], users={u["john"].id: "read"}).status_code == 200
    assert names_on(c["john"], "transaction", txn) == ["home"]
