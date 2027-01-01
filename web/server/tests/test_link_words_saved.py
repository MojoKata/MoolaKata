"""A linked copy's pull of everything begins once its access key's words are saved (requirements
S11.9.2.1, S11.9.8): the words dialog's confirmation starts it, after Create Access Key and
after Reset Copy alike, with no Pull Now and no waiting for the next exchange."""

from conftest import make_user, sign_in
from edits import make, share
from linkpair import linked
from test_accounts import wait_job
from test_links import admins, docs_in, links_of, pair  # noqa: F401 (fixtures)

from moolakata.store.entities.links import Link


def _shared(admins):  # noqa: F811
    """A link with an account of Jane's on A shared with Bart on B: B's link id, the account."""
    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    _a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="IRA", type="ira").json()
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"})
    return b_id, acct["id"]


def _pulled(b, b_id: str, words: list[str]) -> set[str]:
    """What the copy holds, opened with its words by the person it is shared with."""
    bart = sign_in(b, "bart")
    r = bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 200, r.text
    return set(docs_in(b, b_id)[0])


def test_the_words_saved_start_the_pull_of_everything(admins):  # noqa: F811
    _, b, _, cb, _ = admins
    b_id, acct = _shared(admins)
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    r = cb.post(f"/ui/api/settings/links/{b_id}/copy-key/saved")
    assert r.status_code == 202, r.text
    assert wait_job(cb, r.json())["state"] == "done"
    assert _pulled(b, b_id, words) == {acct}


def test_after_a_reset_the_new_words_saved_pull_everything_again(admins):  # noqa: F811
    _, b, _, cb, _ = admins
    b_id, acct = _shared(admins)
    cb.post(f"/ui/api/settings/links/{b_id}/copy-key")
    wait_job(cb, cb.post(f"/ui/api/settings/links/{b_id}/copy-key/saved").json())
    wait_job(cb, cb.post(f"/ui/api/settings/links/{b_id}/reset-copy").json())
    with b.db.read(unscoped="test") as s:
        assert s.get(Link, b_id).needsFull  # nothing pulled into a copy with no key
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    wait_job(cb, cb.post(f"/ui/api/settings/links/{b_id}/copy-key/saved").json())
    assert _pulled(b, b_id, words) == {acct}
    with b.db.read(unscoped="test") as s:
        assert not s.get(Link, b_id).needsFull


def test_words_saved_for_a_copy_with_no_key_or_no_link_are_refused(admins):  # noqa: F811
    _, _, _, cb, _ = admins
    b_id, _ = _shared(admins)
    r = cb.post(f"/ui/api/settings/links/{b_id}/copy-key/saved")
    assert (r.status_code, r.json()["code"]) == (409, "copy-access-key-unset")
    r = cb.post("/ui/api/settings/links/Link_none/copy-key/saved")
    assert (r.status_code, r.json()["code"]) == (404, "link-not-found")


def test_only_an_admin_says_the_words_are_saved(admins):  # noqa: F811
    _, b, _, cb, _ = admins
    b_id, _ = _shared(admins)
    cb.post(f"/ui/api/settings/links/{b_id}/copy-key")
    bart = sign_in(b, "bart")
    assert bart.post(f"/ui/api/settings/links/{b_id}/copy-key/saved").status_code == 403
