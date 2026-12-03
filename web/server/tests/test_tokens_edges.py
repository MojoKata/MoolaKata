"""Access tokens' edges (requirements S10.9.1): what a new token's fields accept and refuse,
with the words shown at each field, what a token made keeps, and the activity it leaves."""

import json

import pytest
from conftest import make_user, sign_in
from edits import make
from sqlalchemy import select
from test_accounts import new_account

from moolakata.errors import Problem
from moolakata.store.entities.core import Activity
from moolakata.store.entities.users import AccessToken, Session, User
from moolakata.ui import tokens as ui_tokens
from moolakata.ui.deps import Caller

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
