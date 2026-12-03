"""Access tokens' edges (requirements S10.9.1): what a new token's fields accept and refuse,
with the words shown at each field, what a token made keeps, and the activity it leaves."""

import email
import email.policy
import json
import re

import pytest
from conftest import make_user, sign_in
from edits import make, new_id, remove
from sqlalchemy import select
from test_accounts import new_account

from moolakata.errors import Problem
from moolakata.store.entities.core import Activity
from moolakata.store.entities.users import AccessToken, Session, User
from moolakata.ui import tokens as ui_tokens
from moolakata.ui.deps import Caller
from moolakata.ui.save import Ctx

NAME = ("name", "name-invalid", "A name to tell it apart: up to 60 letters.")
DAYS = ("days", "days-invalid", "30 days, 90 days or a year.")
ITEMS = ("items", "items-missing", "Choose at least one account or portfolio.")
UNSEEN = ("items", "not-found", "Only accounts and portfolios you can see.")


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def _refusals(r) -> list[tuple]:
    assert r.status_code == 422, r.text
    return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]


def test_a_token_name_is_one_to_60_letters_once_trimmed(server, jane):
    kept = make(jane, "Token", name=" " + "n" * 60 + " ")
    assert kept.status_code == 200, kept.text
    assert kept.json()["name"] == "n" * 60
    assert _refusals(make(jane, "Token", name="n" * 61)) == [NAME]


def test_every_field_refused_is_refused_at_once_with_the_words_shown(server, jane):
    """R3.7: each refusal at its field, all of them in one answer."""
    r = make(jane, "Token", name="  ", scope="chosen", items=[], days=7)
    assert _refusals(r) == [NAME, DAYS, ITEMS]


def test_a_refused_tokens_problem_is_its_first_refusal(server, jane):
    """The problem's own code and words are its first refusal's, as refuse_all makes them, for a
    caller that reads them."""
    with server.db.tx(unscoped="test") as s:
        user = s.scalars(select(User).where(User.username == "jane")).one()
        session = s.scalars(select(Session).where(Session.userId == user.id)).one()
        with pytest.raises(Problem) as refused:
            ui_tokens._made(s, Caller(user, session, False), ui_tokens.NewToken(name="", days=7))
    p = refused.value
    assert (p.status, p.code, p.detail) == (422, *NAME[1:])
    assert [(e.field, e.code, e.message) for e in p.errors] == [NAME, DAYS]


def test_a_token_names_only_items_its_maker_can_see(server, jane):
    make_user(server, "john")
    johns = new_account(sign_in(server, "john"), name="John's checking")
    r = make(
        jane, "Token", name="x", scope="chosen", items=[{"kind": "account", "id": johns["id"]}]
    )
    assert _refusals(r) == [UNSEEN]


def test_a_token_for_everything_neither_reads_nor_keeps_items(server, jane):
    """Items are read only for a token limited to chosen ones (S10.9.1): one for everything
    keeps none, and isn't refused for one sent that its maker can't see."""
    make_user(server, "john")
    johns = new_account(sign_in(server, "john"), name="John's checking")
    mine = new_account(jane, name="Brokerage", type="brokerage")
    sent = [{"kind": "account", "id": mine["id"]}, {"kind": "account", "id": johns["id"]}]
    r = make(jane, "Token", name="All", scope="all", items=sent)
    assert r.status_code == 200, r.text
    assert r.json()["items"] == []
    with server.db.read(unscoped="test") as s:
        assert s.get(AccessToken, r.json()["id"]).items == "[]"


def test_a_token_made_is_its_makers_own_doing_named_as_kept(server, jane):
    """S10.8: Activity names who made it and which token, for its maker to see."""
    r = make(jane, "Token", name="  Laptop  ")
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        jane_id = s.scalars(select(User.id).where(User.username == "jane")).one()
        rows = s.scalars(select(Activity).where(Activity.kind == "token.created")).all()
        assert [(a.actorId, a.ownerId, json.loads(a.detail)) for a in rows] == [
            (jane_id, jane_id, {"name": "Laptop"})
        ]


def _subjects_to(server) -> list[tuple[str, str, str]]:
    """The mails sent so far: each one's address, subject and body."""
    folder = server.config.mail_dir
    sent = [
        email.message_from_bytes(p.read_bytes(), policy=email.policy.default)
        for p in sorted(folder.iterdir())
    ] if folder.exists() else []  # fmt: skip
    return [(m["To"], m["Subject"], m.get_content()) for m in sent]


def test_each_token_one_save_makes_is_emailed_to_its_maker(server, jane):
    """S10.1.9: making a token is emailed; two made in one save are two mails, one naming
    each, not one for the save."""
    ops = [
        {"op": "create", "entity": "Token", "id": new_id("Token"), "fields": {"name": n}}
        for n in ("Laptop", "Desktop")
    ]
    r = jane.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text
    told = [(to, re.search(r'named "([^"]*)"', body).group(1))
            for to, subject, body in _subjects_to(server)
            if subject == "An access token was made"]  # fmt: skip
    assert sorted(told) == [("jane@home.lan", "Desktop"), ("jane@home.lan", "Laptop")]


def test_a_token_not_there_is_refused_as_not_found_in_its_words(server, jane):
    """Revoking a token that isn't there, or isn't the caller's, is not-found, its words shown
    at the record."""
    gone = {"id": new_id("Token"), "version": 1}
    r = remove(jane, "Token", gone)
    assert r.status_code == 404, r.text
    assert [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]] == [
        (None, "not-found", "No such token.", gone["id"])
    ]


def test_only_its_makers_live_token_is_theirs_to_revoke(server, jane):
    """S10.9.1: a token is its maker's alone, and a revoked one is gone. Read in an unscoped
    session, where this check alone stands between the caller and the row."""
    make_user(server, "john")
    johns = make(sign_in(server, "john"), "Token", name="John's").json()
    mine = make(jane, "Token", name="Mine").json()
    revoked = make(jane, "Token", name="Revoked").json()
    assert remove(jane, "Token", revoked).status_code == 200
    with server.db.tx(unscoped="test") as s:
        user = s.scalars(select(User).where(User.username == "jane")).one()
        session = s.scalars(select(Session).where(Session.userId == user.id)).one()
        ctx = Ctx(s, Caller(user, session, False), None, frozenset())
        assert ui_tokens._token_editable(ctx, mine["id"]).name == "Mine"
        for other in (johns["id"], revoked["id"]):
            with pytest.raises(Problem) as refused:
                ui_tokens._token_editable(ctx, other)
            assert refused.value.code == "not-found", other


def test_a_token_revoked_is_its_makers_own_doing_named_as_kept(server, jane):
    """S10.8: the revoke is the maker's, on the row and in Activity, naming the token."""
    made = make(jane, "Token", name="  Laptop  ").json()
    assert remove(jane, "Token", made).status_code == 200
    with server.db.read(unscoped="test") as s:
        jane_id = s.scalars(select(User.id).where(User.username == "jane")).one()
        assert s.get(AccessToken, made["id"]).deletedById == jane_id
        rows = s.scalars(select(Activity).where(Activity.kind == "token.revoked")).all()
        assert [(a.actorId, a.ownerId, json.loads(a.detail)) for a in rows] == [
            (jane_id, jane_id, {"name": "Laptop"})
        ]


def test_a_token_read_carries_its_secret_only_on_the_save_that_made_it(server, jane):
    """S10.9.1: the secret is shown once, in the answer to the save that made it (the note its
    create left); the token read on any other save has no secret field at all."""
    made = make(jane, "Token", name="Laptop").json()
    assert made["secret"]
    with server.db.read(unscoped="test") as s:
        user = s.scalars(select(User).where(User.username == "jane")).one()
        session = s.scalars(select(Session).where(Session.userId == user.id)).one()
        ctx = Ctx(s, Caller(user, session, False), None, frozenset())
        read = ui_tokens._token_read(ctx, made["id"])
        assert (read["name"], "secret" in read) == ("Laptop", False)
        ctx.notes[made["id"]] = "mkt_shown.once"
        assert ui_tokens._token_read(ctx, made["id"])["secret"] == "mkt_shown.once"


@pytest.mark.xfail(
    strict=True,
    reason="mutation bug: a stale revoke of a token answers 500, the token's dates not "
    "written as JSON in the current record (See GH #746)",
)
def test_a_stale_revoke_answers_with_the_token_as_it_is_now(server, jane):
    """S13.8.6: a change made against an old version is answered 412 with the record as it is
    now, its secret not among it."""
    made = make(jane, "Token", name="Laptop").json()
    r = remove(jane, "Token", {"id": made["id"], "version": made["version"] + 1})
    assert r.status_code == 412, r.text
    current = r.json()["current"][0]["current"]
    assert current["name"] == "Laptop"
    assert "secret" not in current
