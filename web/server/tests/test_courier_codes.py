"""Courier's refusals as the server reads them (courier/protocol.md §7, requirements S19): each
of Courier's codes names one problem, so every branch of the server's reads a list of them. Each
list names only codes Courier refuses with (the protocol's table, which Courier's own test holds
to the codes it makes) or the server's own, and the bitcoin job's list of a source's failures is
Courier's own."""

import re
import sys

import pytest

from moolakata import paths
from moolakata.bitcoin import sources
from moolakata.courier import mail, manage
from moolakata.courier.client import CourierError
from moolakata.prices import courier as prices_courier
from moolakata.releases import catalog
from moolakata.ui import courier as ui_courier


def _couriers() -> set[str]:
    """Every code of the protocol's table of refusals (§7)."""
    doc = (paths.ROOT / "docs" / "courier" / "protocol.md").read_text()
    table = doc[doc.index("## 7. Refusals") : doc.index("The server refuses on its own side")]
    rows = table.split("| Code | When |", 1)[1]
    return {
        c for line in rows.splitlines() for c in re.findall(r"`([a-z0-9-]+)`", line.split(" | ")[0])
    }


COURIERS = _couriers()
# The server's own codes for a call that did not get Courier's answer (§7's last paragraph).
OWN = set(CourierError.CODES)


def test_the_table_is_read():
    assert {
        "call-not-object",
        "price-key-unset",
        "mail-value-not-text",
        "github-redirects-too-many",
    } <= COURIERS
    assert "call-invalid" not in COURIERS, "one code a problem"


@pytest.mark.parametrize(
    ("where", "codes"),
    [
        ("prices: a key Courier does not hold", prices_courier.NEEDS_KEY),
        ("prices: refusals worded for Settings", set(prices_courier.WORDS)),
        ("bitcoin: a password Courier does not hold", sources.NEEDS_PASSWORD),
        ("bitcoin: a certificate not confirmed", sources.CERTIFICATE_CHANGED),
        ("bitcoin: the source's failure", sources.SOURCE_FAILED),
        ("mail: the email fails", mail.LASTING),
        ("mail: the email waits for Courier", mail.AWAY),
        ("a box that ends", set(manage.BOX_ENDED) - {"answer-invalid"}),
        ("a store that does not open", manage.NO_STORE),
        ("a box refused at its field", set(ui_courier.AT_FIELD)),
        ("a release's refusals", set(catalog.WHY)),
    ],
)
def test_each_list_names_couriers_codes_or_the_servers_own(where, codes):
    assert not set(codes) - COURIERS - OWN, (where, sorted(set(codes) - COURIERS - OWN))


def test_a_sources_failure_is_the_one_courier_answers():
    """S19.7.2: what Courier refuses as the source's failure, the server reads as the
    wallet's, in Courier's words; a code one side adds the other reads."""
    if str(paths.ROOT / "courier") not in sys.path:
        sys.path.insert(0, str(paths.ROOT / "courier"))
    from moolakata_courier.jobs import bitcoin as courier_bitcoin

    assert sources.SOURCE_FAILED == courier_bitcoin.SOURCE_FAILED
