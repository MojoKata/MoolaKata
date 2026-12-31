"""An option's end (requirements S3.4, S3.6) refuses a count of contracts that isn't 1 to those
held at its field, in the field's own words (R3.11): blank, missing, 0, past those held, a
part of one or no number at all, never a parser's words, and never read as all of them."""

import pytest
from test_accounts import new_account
from test_options import _held, frozen, jane, opt  # noqa: F401 (fixtures)

from moolakata import words as msg

WORDS = ("contracts", "contracts-too-many", msg.text("contracts-too-many", {"held": 2}))


@pytest.mark.parametrize(
    "contracts",
    ["", "  ", None, "0", "-1", "3", "1.5", "two", "NaN", "Infinity", "missing"],
)
def test_a_count_of_contracts_that_isnt_1_to_those_held_is_refused_in_plain_words(
    jane,  # noqa: F811
    contracts,
):
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    opt(jane, brk, "sell-to-open", "2026-09-02", "6.40", contracts="2", fees="0")
    put = _held(jane, brk, "MSFT 20NOV26 480 P")
    body = {"how": "assign", "date": "2026-11-20"}
    if contracts != "missing":
        body["contracts"] = contracts
    r = jane.post(f"/ui/api/accounts/{brk}/options/{put['instrumentId']}/settle", json=body)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [WORDS]
    assert _held(jane, brk, "MSFT 20NOV26 480 P")["quantity"] == "-2.0"  # nothing ended


def test_a_count_given_as_a_number_settles_that_many(jane):  # noqa: F811
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    opt(jane, brk, "sell-to-open", "2026-09-02", "6.40", contracts="2", fees="0")
    put = _held(jane, brk, "MSFT 20NOV26 480 P")
    r = jane.post(
        f"/ui/api/accounts/{brk}/options/{put['instrumentId']}/settle",
        json={"how": "expired", "date": "2026-11-20", "contracts": 1},
    )
    assert r.status_code == 201, r.text
    assert _held(jane, brk, "MSFT 20NOV26 480 P")["quantity"] == "-1.0"
