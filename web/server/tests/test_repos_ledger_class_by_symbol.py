"""A security's class from its symbol alone (store/repos/ledger.py `class_by_symbol`, S2.1)."""

import pytest

from moolakata.store.repos.ledger import class_by_symbol


@pytest.mark.parametrize("symbol", [None, "", "   "])
def test_a_security_with_no_symbol_is_of_no_known_class(symbol):
    """S2.1: with no symbol there is no shape to go by: neither a fund nor a listed share."""
    assert class_by_symbol(symbol) == "other"
