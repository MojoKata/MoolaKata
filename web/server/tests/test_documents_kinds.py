"""A document's kind, Filed, its own shares, a person's documents and the Everyone group
(requirements S9.1.1, S9.3, S9.6, S9.9, S9.10, S10.1.8)."""

import pytest
from conftest import make_user, sign_in
from edits import attach, change, create, edit, saved
from test_documents import png, upload

from moolakata.documents import kinds
from moolakata.ids import EVERYONE


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


@pytest.mark.parametrize(
    ("lines", "media", "kind"),
    [
        (["Form 1099-B 2025", "Fidelity"], "application/pdf", "tax-form"),
        (["2025 W-2 Wage and Tax Statement"], "application/pdf", "tax-form"),
        (["Form 1098 Mortgage Interest"], "application/pdf", "tax-form"),
        (["Total 1098.00"], "application/pdf", "other"),  # an amount is no form
        (["UMB Bank", "Statement period 09/01 - 09/30"], "application/pdf", "statement"),
        ([], "image/jpeg", "photo"),
        (["   "], "image/png", "photo"),
        ([], "application/pdf", "other"),  # a PDF with no text is no photo
        (["Dear Jane, about your policy"], "image/jpeg", "other"),
    ],
)
def test_a_files_kind_is_guessed_from_what_it_says(lines, media, kind):
    """S9.9.1: a tax form's number, a statement's period, an image with no text, else other."""
    assert kinds.guess(lines, media) == kind


def _shown(c, **params) -> list[str]:
    return [r["id"] for r in c.get("/ui/api/documents", params=params).json()["items"]]


def test_an_upload_not_of_receipts_is_filed_out_of_the_inbox_and_its_kind_kept(server, jane):
    """S9.1.1, S9.10: Receipt(s)? off makes the file other until it is read, and filed: out of
    the inbox and its count, listed under Filed; a receipt goes to the inbox. Kind filters the
    list (S12.2.11), and the dialog changes the kind and unfiles it."""
    from moolakata import documents

    r = upload(jane, png((1, 2, 3)))
    assert r.status_code == 201 and r.json()["kind"] == "receipt" and not r.json()["filed"]
    paper = jane.post(
        "/ui/api/documents",
        files={"file": ("will.png", png((4, 5, 6)), "application/octet-stream")},
        data={"receipt": "false", "filed": "true"},
    ).json()
    assert (paper["kind"], paper["filed"]) == ("other", True)
    receipt = r.json()["id"]
    assert _shown(jane, show="inbox") == [receipt]
    assert _shown(jane, show="filed") == [paper["id"]]
    assert _shown(jane, kind="other") == [paper["id"]]
    with server.db.read(unscoped="test") as s:
        owner = s.get(documents.Document, receipt).ownerId
        assert documents.in_inbox(s, owner) == 1
    got = saved(edit(jane, "Docmt", f"/ui/api/documents/{paper['id']}", kind="contract",
                     filed=False))  # fmt: skip
    assert (got["kind"], got["filed"]) == ("contract", False)
    assert set(_shown(jane, show="inbox")) == {receipt, paper["id"]}
    bad = jane.post("/ui/api/documents", files={"file": ("x.png", png((7, 8, 9)))},
                    data={"kind": "letter"})  # fmt: skip
    assert bad.status_code == 422


def test_a_dialogs_kind_is_given_to_its_file(jane):
    """S9.1.1: a tax document's file is a tax form, given by the dialog that uploads it."""
    r = jane.post("/ui/api/documents", files={"file": ("w2.png", png((9, 9, 9)))},
                  data={"kind": "tax-form"})  # fmt: skip
    assert r.status_code == 201 and r.json()["kind"] == "tax-form"


def test_a_document_made_a_receipt_is_read_again(server, jane):
    """S9.9: made a receipt, a document is queued to be read for its fields."""
    from moolakata.store.entities.documents import Document

    paper = jane.post("/ui/api/documents", files={"file": ("p.png", png((11, 2, 3)))},
                      data={"receipt": "false"}).json()  # fmt: skip
    with server.db.tx(unscoped="test") as s:
        d = s.get(Document, paper["id"])
        d.readStatus = "read"
    saved(edit(jane, "Docmt", f"/ui/api/documents/{paper['id']}", kind="receipt"))
    with server.db.read(unscoped="test") as s:
        assert s.get(Document, paper["id"]).readStatus == "waiting"


def test_a_filed_document_is_its_owners_alone_until_shared_with_everyone(server, jane):
    """S9.6, S9.10, S10.1.8: with no shares only Jane sees her filed document; shared with
    Everyone at Read, every local user reads it, one added later too, and none may change it;
    Include receipts on a document's own share is refused at it (S10.4)."""
    make_user(server, "john")
    john = sign_in(server, "john")
    doc = jane.post("/ui/api/documents", files={"file": ("w.png", png((12, 2, 3)))},
                    data={"receipt": "false", "filed": "true"}).json()["id"]  # fmt: skip
    assert john.get(f"/ui/api/documents/{doc}").status_code == 404
    refused = create(jane, "DcShr", targetId=doc, groupId=EVERYONE, allow="read",
                     includeReceipts=True)  # fmt: skip
    assert refused.status_code == 422
    assert refused.json()["errors"][0]["field"] == "includeReceipts"
    saved(create(jane, "DcShr", targetId=doc, groupId=EVERYONE, allow="read"))
    held = john.get(f"/ui/api/documents/{doc}").json()["access"]
    assert (held["writable"], held["mine"], held["shareable"]) == (False, False, False)
    make_user(server, "lisa")
    assert sign_in(server, "lisa").get(f"/ui/api/documents/{doc}").status_code == 200
    mine = jane.get(f"/ui/api/documents/{doc}").json()["access"]
    assert mine["shareable"] and mine["deletable"]


def test_everyone_is_offered_first_and_cannot_be_changed(server, admin_client, jane):
    """S10.1.8, S10.4: the upload's picker and every Share dialog offer Everyone first, its
    members every local user; it is not renamed, made inactive or given members."""
    who = jane.get("/ui/api/shares/grantees").json()
    assert who["groups"][0]["id"] == EVERYONE and who["groups"][0]["name"] == "Everyone"
    assert who["groups"][0]["members"] == 2  # the admin and Jane
    g = next(x for x in admin_client.get("/ui/api/groups").json()["items"] if x["id"] == EVERYONE)
    for fields in ({"name": "All"}, {"active": False}, {"memberIds": []}):
        r = change(admin_client, "Group", g, **fields)
        assert r.status_code == 422 and r.json()["errors"][0]["code"] == "group-built-in"


def test_a_persons_documents_are_seen_as_the_person_is(server, jane):
    """S9.3, S9.6: a document kept on a person is listed on their page for whoever sees the
    person, read only to one who cannot change them, and kept for ever."""
    make_user(server, "john")
    john = sign_in(server, "john")
    me = jane.get("/ui/api/profile").json()["personId"]
    doc = upload(jane, png((13, 2, 3))).json()["id"]
    assert saved(attach(jane, doc, me, kind="person"))["kind"] == "person"
    assert [d["id"] for d in jane.get(f"/ui/api/persons/{me}/documents").json()["items"]] == [doc]
    seen = john.get(f"/ui/api/persons/{me}/documents").json()["items"]
    assert [d["id"] for d in seen] == [doc] and not seen[0]["access"]["writable"]
    got = jane.get(f"/ui/api/documents/{doc}").json()
    assert got["links"][0]["kind"] == "person" and got["keptState"] == "forever"
    assert jane.get("/ui/api/persons/Persn_00000000000000000000000000/documents").status_code == 404
