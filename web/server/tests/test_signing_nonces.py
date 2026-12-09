"""A signed call's nonce (requirements S11.1.3; link-protocol.md §3, connector-protocol.md §3):
16 random bytes, base64url, and refused from the same key for two minutes after it was seen."""

import pytest
from starlette.datastructures import Headers

from moolakata.links import keys, signing


@pytest.mark.parametrize("scheme", [signing.LINK, signing.CONN])
def test_a_calls_nonce_is_16_random_bytes_base64url(scheme):
    key = signing.Ed25519PrivateKey.generate()
    nonces = []
    for _ in range(2):
        s = signing.sign_request(key, "POST", "/p", b"", "f" * 64, now=1000, scheme=scheme)
        sent = Headers(s.headers)  # as the receiver reads them, in any case
        assert sent[scheme.h("Nonce")] == s.nonce
        assert len(keys.unb64(s.nonce)) == 16
        assert keys.b64(keys.unb64(s.nonce)) == s.nonce, "base64url, unpadded"
        nonces.append(s.nonce)
    assert nonces[0] != nonces[1], "random: the same call made twice differs"


def test_a_nonce_is_kept_its_two_minutes_while_older_ones_are_forgotten():
    """Only the nonces past their two minutes are forgotten, oldest first: one seen later is
    still refused until its own two minutes are up."""
    now = [0.0]
    nonces = signing.Nonces(clock=lambda: now[0])
    assert nonces.first("k", "old")
    now[0] = 100.0
    assert nonces.first("k", "recent")
    now[0] = signing.NONCE_SECONDS + 1.0  # "old" is past its two minutes, "recent" is not
    assert nonces.first("k", "new")
    assert not nonces.first("k", "recent"), "a replay within its two minutes"
    assert nonces.first("k", "old"), "forgotten after them"
