"""A signed call's checks on arrival (requirements S11.1.3; link-protocol.md §3.2,
connector-protocol.md §3): its time within a minute of the receiver's clock, its signature,
and its nonce; each refusal at its code and in its words, which the caller shows as the link's
or the Connector's state (S12.11.1.1)."""

import pytest
from starlette.datastructures import Headers

from moolakata.links import keys, signing

OWN_FP = "f" * 64
NOW = 1_700_000_000


def _call(key, nonce: str, t: int = NOW, scheme=signing.LINK) -> Headers:
    """A call's headers signed over the text §3.1 names, with a nonce of the test's choosing,
    read as the receiver reads them."""
    text = "\n".join([scheme.label, "POST", "/p", signing.body_hash(b""), str(t), nonce, OWN_FP])
    return Headers(
        {
            scheme.h("Key"): keys.b64(keys.raw_public(key.public_key())),
            scheme.h("Time"): str(t),
            scheme.h("Nonce"): nonce,
            scheme.h("Signature"): keys.b64(key.sign(text.encode())),
        }
    )


def _verify(headers, now=NOW, nonces=None, scheme=signing.LINK):
    nonces = nonces if nonces is not None else signing.Nonces(clock=lambda: now)
    return signing.verify_request(headers, "POST", "/p", b"", OWN_FP, nonces, now, scheme)


def _refused(headers, **kw) -> tuple[str, str]:
    with pytest.raises(signing.Refused) as e:
        _verify(headers, **kw)
    return e.value.code, e.value.message


def test_a_calls_time_may_be_off_by_a_minute_and_not_more_by_the_receivers_clock():
    """§3.2: more than 60 seconds from the receiver's clock is refused; `now` is that clock."""
    key = signing.Ed25519PrivateKey.generate()
    for off in (-60, 60):
        assert _verify(_call(key, f"nonce{off:+04d}", NOW + off)).nonce == f"nonce{off:+04d}"
    for off in (-61, 61):
        assert _refused(_call(key, f"nonce{off:+04d}", NOW + off)) == (
            "clock-skew",
            "Not accepted: the call's time is more than a minute off this server's.",
        )


def test_a_call_signed_by_another_key_than_it_names_is_refused():
    key, other = signing.Ed25519PrivateKey.generate(), signing.Ed25519PrivateKey.generate()
    forged = dict(_call(other, "n" * 22))
    forged["mk-link-key"] = keys.b64(keys.raw_public(key.public_key()))
    assert _refused(Headers(forged)) == (
        "bad-signature",
        "The call's signature does not match its key.",
    )


def test_a_nonce_is_refused_again_from_its_key_and_taken_from_another():
    """§3.2: a nonce seen from that key in the last two minutes is refused; the same nonce
    from another key is that key's own."""
    key, other = signing.Ed25519PrivateKey.generate(), signing.Ed25519PrivateKey.generate()
    nonces = signing.Nonces(clock=lambda: NOW)
    assert _verify(_call(key, "n" * 22), nonces=nonces).public == keys.raw_public(key.public_key())
    assert _verify(_call(other, "n" * 22), nonces=nonces).nonce == "n" * 22
    assert _refused(_call(key, "n" * 22), nonces=nonces) == (
        "replayed",
        "This call was already made.",
    )
