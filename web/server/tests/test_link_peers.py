"""The linked servers' hosts on their own (links/peers.py; requirements S11.1, S13.5)."""

import datetime as dt

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.links import peers
from moolakata.store.entities.links import Link

EARLIER = dt.datetime(2026, 3, 1, tzinfo=dt.UTC)


def test_the_egress_guard_reaches_the_hosts_of_links_that_exchange_each_once_in_lower_case(
    server,
):
    """S13.5, S11.1.2: the hosts of links waiting for the other server's admin, active or
    paused, each once, in lower case as a host name compares; never a request not yet
    approved here, an invitation, an ended link or a removed one, nor a link with no address."""
    rows = [
        ("pending", "https://Peer-A.Test:8443", None),
        ("active", "https://peer-b.test", None),
        ("paused", "https://PEER-B.TEST/link", None),
        ("active", None, None),
        ("requested", "https://requested.test", None),
        ("invited", "https://invited.test", None),
        ("ended", "https://ended.test", None),
        ("active", "https://removed.test", EARLIER),
    ]
    with server.db.tx(unscoped="test") as s:
        for state, address, removed in rows:
            s.add(
                Link(
                    createdById=SYSTEM,
                    id=ids.new_id("Link"),
                    state=state,
                    role="inviter",
                    address=address,
                    deletedAt=removed,
                    deletedById=SYSTEM if removed is not None else None,
                )
            )
    with server.db.read(unscoped="test") as s:
        assert peers.hosts(s) == ["peer-a.test", "peer-b.test"]
