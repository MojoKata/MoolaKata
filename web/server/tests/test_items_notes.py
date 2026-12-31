"""An item's notes are capped as an account's are (requirements S1.10.1): up to 20,000
characters, longer refused at `notes` in plain words, made or changed."""

import pytest
from conftest import make_user, sign_in
from edits import change, make
from test_accounts import new_account
from test_assets import item

from moolakata import clock
from moolakata import words as msg

WORDS = msg.text("notes-too-long")


@pytest.fixture
def jane(server):
    clock.fix(None)
    make_user(server, "jane")
    return sign_in(server, "jane")


def refused_at_notes(r) -> None:
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("notes", "notes-too-long", WORDS)
    ]


def test_an_items_notes_are_up_to_20000_characters(jane):
    coll = new_account(jane, name="Coll", type="collectibles")
    body = {"name": "Coin", "acquiredOn": "2024-01-10", "costBasis": "100"}
    refused_at_notes(make(jane, "Item", accountId=coll["id"], notes="n" * 20001, **body))
    coin = item(jane, coll["id"], notes="n" * 20000)
    assert len(jane.get(f"/ui/api/items/{coin['id']}").json()["notes"]) == 20000
    got = jane.get(f"/ui/api/items/{coin['id']}").json()
    refused_at_notes(change(jane, "Item", got, notes="n" * 20001))
    assert jane.get(f"/ui/api/items/{coin['id']}").json()["notes"] == "n" * 20000
