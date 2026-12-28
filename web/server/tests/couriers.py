"""A MoolaKata Courier as the server's tests need one without a Courier running (S19.5): its row
paired and confirmed, with a sealing key, so a section can seal a credential for it; and a box
as a browser seals it, which the server keeps and cannot open. Courier's own tests
(courier/tests/) pair a real one."""

import os

from moolakata import clock, ids
from moolakata.ids import SYSTEM
from moolakata.links import keys
from moolakata.store.entities.courier import Courier

SEALED_AT = "2026-10-12T21:00:00+00:00"


def confirmed(server, **kw) -> str:
    """A Courier paired and confirmed, unlocked; its id."""
    now = clock.now()
    fields = {
        "state": "paired",
        "courierKey": keys.b64(os.urandom(32)),
        "certificate": "ab" * 32,
        "sealingKey": keys.b64(bytes(range(32, 64))),
        "sealingSignature": keys.b64(bytes(64)),
        "pairedAt": now,
        "pairedById": SYSTEM,
        "confirmedAt": now,
        "confirmedById": SYSTEM,
        "lastHeardAt": now,
        "locked": False,
    }
    with server.db.tx(unscoped="test") as s:
        r = Courier(id=ids.new_id("Cour"), **(fields | kw))
        s.add(r)
        return r.id


def box() -> str:
    """A box as a browser seals it: an ephemeral key, a nonce and a ciphertext."""
    return keys.b64(os.urandom(32 + 12 + 40))


def seal_key(client, source: str, host: str, sealed_at: str = SEALED_AT):
    """A source's key sealed for Courier, as Settings › Prices sends it (S19.6.2)."""
    return client.post(
        f"/ui/api/settings/courier/credentials/priceKey:{source}",
        json={"box": box(), "host": host, "sealedAt": sealed_at},
    )
