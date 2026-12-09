"""Shares moved between the owner's accounts proposed as a pair (requirements S1.7.1)."""

import pytest
from conftest import make_user, sign_in
from edits import drop
from test_accounts import add, new_account


@pytest.mark.xfail(
    strict=True,
    reason="mutation bug: the side left by a deleted proposed pair isn't proposed with another "
    "that matches until another shares transfer is made or a file imported (#848)",
)
def test_the_side_left_by_a_deleted_pair_is_proposed_with_another_that_matches(server):
    """S1.7.1: a transfer out and a transfer in of the same shares within days are proposed
    as a pair. One side deleted, the pair goes, and the side left is proposed with another
    that matches it, as it would have been had the deleted one never been."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="A", type="brokerage", mask="1111")["id"]
    b = new_account(c, name="B", type="brokerage", mask="2222")["id"]
    d = new_account(c, name="D", type="brokerage", mask="3333")["id"]
    add(c, a, "0.00", "2026-03-02", kind="transfer-out", symbol="KO", quantity="5")
    first = add(c, b, "0.00", "2026-03-03", kind="transfer-in", symbol="KO", quantity="5")
    add(c, d, "0.00", "2026-03-04", kind="transfer-in", symbol="KO", quantity="5")

    def proposed():
        items = c.get("/ui/api/transfers/bitcoin").json()["items"]
        return [(x["fromAccount"], x["toAccount"]) for x in items]

    assert proposed() == [("A", "B")], "the nearer day first"
    assert drop(c, "Txn", f"/ui/api/transactions/{first['id']}").status_code == 200
    assert proposed() == [("A", "D")]
