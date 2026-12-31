"""What a signed call's signature covers (requirements S11.1.3; link-protocol.md §3,
connector/protocol.md §3): its lines, in the order the protocols name them, joined by `\n`.
A linked server or the Connector builds the same text on its own to check it."""

import hashlib

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from starlette.datastructures import Headers

from moolakata.links import keys, signing


@pytest.mark.parametrize("scheme", [signing.LINK, signing.CONN])
def test_a_call_and_its_answer_are_signed_over_their_lines_joined_by_newlines(scheme):
    key = signing.Ed25519PrivateKey.generate()
    public = Ed25519PublicKey.from_public_bytes(keys.raw_public(key.public_key()))
    receiver_fp, body = "f" * 64, b'{"a":1}'
    digest = hashlib.sha256(body).hexdigest()

    path, now = "/link/v1/pull?have=3", 1_700_000_000
    s = signing.sign_request(key, "post", path, body, receiver_fp, now=now, scheme=scheme)
    # Read as the receiver reads them: an HTTP header's name is the same in any case.
    sent = Headers(s.headers)
    nonce = sent[scheme.h("Nonce")]
    text = "\n".join([scheme.label, "POST", path, digest, "1700000000",
                      nonce, receiver_fp])  # fmt: skip
    public.verify(keys.unb64(sent[scheme.h("Signature")]), text.encode())

    asked = signing.Asked(nonce, "c" * 64, digest)
    answer = signing.sign_answer(key, 200, b"{}", asked, now=1_700_000_001, scheme=scheme)
    text = "\n".join([scheme.label + "-ANSWER", "200", hashlib.sha256(b"{}").hexdigest(),
                      "1700000001", nonce, "c" * 64, digest])  # fmt: skip
    public.verify(keys.unb64(answer[scheme.h("Signature")]), text.encode())


@pytest.mark.parametrize(
    ("scheme", "who"), [(signing.LINK, "linked server"), (signing.CONN, "server")]
)
def test_an_answer_signed_by_another_key_is_refused_naming_who_should_have_signed(scheme, who):
    """link-protocol.md §3.3, connector/protocol.md §3.3: the caller refuses an answer that
    isn't signed by the key it expects; the refusal's words are what the link (S12.11.1.1)
    shows."""
    expected = signing.Ed25519PrivateKey.generate()
    other = signing.Ed25519PrivateKey.generate()
    asked = signing.Asked("n" * 22, "c" * 64, "d" * 64)
    answer = signing.sign_answer(other, 200, b"{}", asked, now=1000, scheme=scheme)
    public = keys.raw_public(expected.public_key())
    with pytest.raises(signing.Refused) as e:
        signing.verify_answer(public, 200, b"{}", asked, answer, now=1000, scheme=scheme)
    assert (e.value.code, e.value.reason, e.value.values) == (
        "bad-signature",
        "answer-forged",
        {"who": "link" if scheme is signing.LINK else "server"},
    )
    assert who in e.value.message
