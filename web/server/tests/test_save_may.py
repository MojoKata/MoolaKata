"""Who may make a record under another (requirements S13.8.11.4, docs/schema.md §7.9): the
save's check of its parent, through the app's own kinds of record."""

from conftest import make_user, sign_in
from edits import make, share

from moolakata import words as msg


def test_a_record_made_under_one_only_read_names_it_in_words(server):
    """S13.8.11.4, S10.3: a record made under one the user only reads is refused at its key,
    naming that one in words: a tax book shared to read is "this tax book"."""
    make_user(server, "jane")
    make_user(server, "dave")
    jane, dave = sign_in(server, "jane"), sign_in(server, "dave")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    dave_id = dave.get("/ui/api/session").json()["user"]["id"]
    r = make(jane, "TaxBk", year=2026, filers=[jane_id])
    assert r.status_code == 200, r.text
    b = r.json()
    assert share(jane, "tax-book", b["id"], users={dave_id: "read"}).status_code == 200
    r = make(dave, "Filng", bookId=b["id"])
    assert r.status_code == 403, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("bookId", "share-read-only", msg.text("share-read-only", {"what": "tax book"}))
    ]
