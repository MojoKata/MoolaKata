"""A tag's uses (requirements S12.18.12): how many records the caller sees carry it, so a tag
box lists the most used first. Records deleted, and records the caller no longer sees, don't
count."""

import pytest
from conftest import make_user, sign_in
from edits import change, make, new_id, remove, saved, share, tag
from test_accounts import add, new_account


def uses(c) -> dict[str, int]:
    return {t["name"]: t["uses"] for t in c.get("/ui/api/tags").json()["items"]}


def test_a_tag_counts_the_records_the_caller_sees_carrying_it(server):
    u = {n: make_user(server, n) for n in ("jane", "john")}
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    own = new_account(jane)
    make(jane, "Txn", accountId=own["id"], date="2026-09-01", amount="-4.00", tags=["work"])
    make(jane, "Txn", accountId=own["id"], date="2026-09-02", amount="-5.00",
         tags=["work", "coffee"])  # fmt: skip
    gone = make(jane, "Txn", accountId=own["id"], date="2026-09-03", amount="-6.00",
                tags=["work"])  # fmt: skip
    make(jane, "Rule", payeeMatch="blue bottle", tags=["coffee"])
    assert uses(jane) == {"coffee": 2, "work": 3}

    # A deleted transaction no longer counts.
    assert remove(jane, "Txn", gone.json()).status_code == 200
    assert uses(jane) == {"coffee": 2, "work": 2}

    # Jane's tag on John's shared account counts while she sees it, and not once she doesn't.
    theirs = new_account(john, name="Joint")
    assert share(john, "account", theirs["id"], users={u["jane"].id: "write"}).status_code == 200
    add(jane, theirs["id"], "-7.00", payee="Lunch")
    t = next(x for x in jane.get("/ui/api/transactions").json()["items"] if x["payee"] == "Lunch")
    r = change(jane, "Txn", t, tagIds={"add": [tag(jane, "work")], "remove": []})
    assert r.status_code == 200, r.text
    assert uses(jane)["work"] == 3
    assert share(john, "account", theirs["id"], users={u["jane"].id: "none"}).status_code == 200
    assert uses(jane)["work"] == 2
    # John's tags are his own: Jane's don't show for him at all.
    assert uses(john) == {}


def _tags(c) -> list[dict]:
    return c.get("/ui/api/tags").json()["items"]


def test_a_tag_deleted_comes_off_everything_that_carried_it(server):
    """S2.6: a tag deleted takes itself off its transactions and its rules; making one of the
    same name again starts with nothing carrying it."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    own = new_account(jane)
    t = make(jane, "Txn", accountId=own["id"], date="2026-09-01", amount="-4.00", tags=["work"])
    assert t.status_code == 200, t.text
    rule = make(jane, "Rule", payeeMatch="blue bottle", tags=["work"])
    assert rule.status_code == 200, rule.text
    assert uses(jane) == {"work": 2}
    [work] = _tags(jane)
    assert remove(jane, "Tag", work).status_code == 200
    assert uses(jane) == {}
    [txn] = jane.get("/ui/api/transactions").json()["items"]
    assert txn["tagIds"] == []
    assert [r["tagIds"] for r in jane.get("/ui/api/rules").json()["items"]] == [[]]
    tag(jane, "work")
    assert uses(jane) == {"work": 0}


# Each problem its own code (S13.8.3).
TAG_CODES = {
    "This field is required.": "tag-required",
    "At most 40 characters.": "tag-too-long",
    "Must not have a comma.": "tag-has-comma",
}


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("", "This field is required."),
        ("   ", "This field is required."),
        ("x" * 41, "At most 40 characters."),
        ("work, play", "Must not have a comma."),
    ],
)
def test_a_tag_blank_too_long_or_with_a_comma_is_refused_at_its_name(server, name, words):
    """S2.6, R3.11: a tag of up to 40 characters, without a comma; never blank."""
    from edits import new_id

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    op = {"op": "create", "entity": "Tag", "id": new_id("Tag"), "fields": {"name": name}}
    r = jane.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 422
    [error] = r.json()["errors"]
    assert (error["field"], error["code"], error["message"]) == ("name", TAG_CODES[words], words)


def test_a_tag_made_twice_is_refused_and_only_those_the_user_sees_are_taken(unscoped):
    from moolakata import tags
    from moolakata.errors import Problem

    s, owner = unscoped
    work = tags.make(s, owner, " Work ")
    assert work.name == "work"
    with pytest.raises(Problem) as e:
        tags.make(s, owner, "work")
    assert e.value.code == "tag-taken"
    assert tags.usable(s, owner, [work.id]) == [work]
    with pytest.raises(Problem) as e:
        tags.usable(s, owner, [work.id, "Tag_someone_elses"], field="tags")
    [error] = e.value.errors
    assert (error.field, error.code, error.message) == (
        "tags",
        "tag-unknown",
        "Must be tags of yours or the household's.",
    )


def test_a_tag_taken_off_and_put_back_on_is_the_same_link_again(server):
    """A tag's link to its record is kept when taken off, and put back as it was: once, with
    nothing told twice."""
    from moolakata import tags
    from moolakata.store.entities.accounts import RuleTag

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    assert make(jane, "Rule", payeeMatch="blue bottle", tags=["coffee"]).status_code == 200
    [rule] = jane.get("/ui/api/rules").json()["items"]
    [coffee] = rule["tagIds"]
    with server.db.tx(unscoped="test") as s:
        owner = s.get(tags.Tag, coffee).ownerId
        assert not tags.add_on(s, "rule", rule["id"], coffee), "already on"
        tags.set_on(s, "rule", rule["id"], owner, [], owner)
        s.flush()
        assert tags.ids_of(s, "rule", owner, rule["id"]) == []
        assert tags.add_on(s, "rule", rule["id"], coffee), "put back"
        s.flush()
        tags.set_on(s, "rule", rule["id"], owner, [], owner)
        s.flush()
        tags.set_on(s, "rule", rule["id"], owner, [coffee], owner)
        s.flush()
        assert tags.ids_of(s, "rule", owner, rule["id"]) == [coffee]
        links = s.query(RuleTag).filter_by(ruleId=rule["id"]).all()
        assert len(links) == 1 and not links[0].deleted


# ---- A tag's name, its owner's once (S2.6) ----


def _mine(c) -> dict[str, dict]:
    return {t["name"]: t for t in c.get("/ui/api/tags").json()["items"]}


def _refused(r) -> list[tuple[str | None, str, str]]:
    assert r.status_code == 409, r.text
    return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]


def test_a_tag_name_is_its_owners_once_and_only_its_owner_changes_it(server):
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    tag(jane, "work")
    tag(jane, "coffee")
    op = {"op": "create", "entity": "Tag", "id": new_id("Tag"), "fields": {"name": " Work "}}
    taken = [("name", "tag-taken", "Already taken: you have a tag work.")]
    assert _refused(jane.post("/ui/api/save", json={"ops": [op]})) == taken
    have = _mine(jane)
    assert _refused(change(jane, "Tag", have["coffee"], name="WORK")) == taken
    # The same name, as typed: nothing changes, and nothing is recorded.
    r = change(jane, "Tag", have["work"], name="Work")
    assert r.status_code == 200, r.text
    assert _mine(jane)["work"]["version"] == have["work"]["version"]
    # Another's tag is not found, to change or to delete.
    for r in (change(john, "Tag", have["work"], name="mine"), remove(john, "Tag", have["work"])):
        assert r.status_code == 404, r.text
        assert [(e["code"], e["message"]) for e in r.json()["errors"]] == [
            ("not-found", "Not found")
        ]
    assert set(_mine(jane)) == {"coffee", "work"}
    # Renamed, it is kept as typed in lower case, and the change recorded.
    r = change(jane, "Tag", have["coffee"], name="Espresso")
    assert r.status_code == 200, r.text
    assert set(_mine(jane)) == {"espresso", "work"}
    kinds = [x["kind"] for x in jane.get("/ui/api/activity").json()["items"]]
    assert kinds.count("tag.renamed") == 1


def test_a_document_carrying_a_tag_counts_and_a_new_tag_counts_none(server):
    """S12.18.12: a tag's uses count the documents carrying it as well as the transactions and
    rules; a tag just made is carried by nothing, in the save's answer too."""
    from edits import edit
    from test_documents import png, upload

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    op = {"op": "create", "entity": "Tag", "id": new_id("Tag"), "fields": {"name": "work"}}
    r = jane.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 200, r.text
    assert r.json()["saved"][0]["record"]["uses"] == 0
    rid = upload(jane, png()).json()["id"]
    r = edit(jane, "Docmt", f"/ui/api/documents/{rid}", tagIds=[op["id"]])
    assert r.status_code == 200, r.text
    assert uses(jane) == {"work": 1}


def test_a_rename_is_in_activity_by_who_made_it_and_a_delete_records_who_did_it(server):
    """S10.8: a tag renamed is in its owner's Activity, named for who renamed it; schema.md's
    who-columns: a tag deleted, and each link it is taken off, keep who deleted it."""
    from moolakata.store.entities.accounts import RuleTag, Tag, TransactionTag

    u = make_user(server, "jane")
    jane = sign_in(server, "jane")
    own = new_account(jane)
    t = make(jane, "Txn", accountId=own["id"], date="2026-09-01", amount="-4.00", tags=["work"])
    assert t.status_code == 200, t.text
    assert make(jane, "Rule", payeeMatch="blue bottle", tags=["work"]).status_code == 200
    [work] = _tags(jane)
    work = {**work, **saved(change(jane, "Tag", work, name="Office"))}
    texts = [x["text"] for x in jane.get("/ui/api/activity").json()["items"]]
    assert "Jane renamed a tag" in texts, texts
    assert remove(jane, "Tag", work).status_code == 200
    with server.db.read(unscoped="test") as s:
        assert s.get(Tag, work["id"]).deletedById == u.id
        links = [*s.query(TransactionTag).filter_by(tagId=work["id"]),
                 *s.query(RuleTag).filter_by(tagId=work["id"])]  # fmt: skip
        assert [(x.deleted, x.deletedById) for x in links] == [(True, u.id)] * 2


def test_only_its_owner_changes_a_live_tag_even_read_as_the_server(server):
    """S2.6: a tag is changed only by its owner, and not once deleted, also in a session that
    isn't scoped to them (schema.md §7.6)."""
    from moolakata.errors import Problem
    from moolakata.store.entities.users import User
    from moolakata.ui import save
    from moolakata.ui import tags as tag_routes
    from moolakata.ui.deps import Caller

    u = {n: make_user(server, n) for n in ("jane", "john")}
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    tag(jane, "gone")
    [gone] = _tags(jane)
    assert remove(jane, "Tag", gone).status_code == 200
    johns = tag(john, "his")
    with server.db.tx(unscoped="test") as s:
        ctx = save.Ctx(s, Caller(s.get(User, u["jane"].id), s, False), None, frozenset())
        for tag_id in (gone["id"], johns):
            with pytest.raises(Problem) as refused:
                tag_routes._editable(ctx, tag_id)
            assert (refused.value.status, refused.value.code, refused.value.detail) == (
                404, "not-found", "Not found")  # fmt: skip


def test_a_renamed_tags_save_answer_counts_what_carries_it(server):
    """S12.18.12: the save's answer for a renamed tag carries its uses as the tag list counts
    them, not 0 (GH #850)."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    own = new_account(jane)
    t = make(jane, "Txn", accountId=own["id"], date="2026-09-01", amount="-4.00", tags=["work"])
    assert t.status_code == 200, t.text
    assert make(jane, "Rule", payeeMatch="blue bottle", tags=["work"]).status_code == 200
    [work] = _tags(jane)
    assert saved(change(jane, "Tag", work, name="office"))["uses"] == 2
