"""Opening a credential sealed in an admin's browser (requirements S19.6.2,
docs/courier-protocol.md §5): an X25519 sealed box made with WebCrypto, as for the Connector,
salted by the setting it is for, so a box handed over for another setting does not open. The
sealing key comes from the store, so this runs only while Courier is unlocked.

    box = ephemeral public key (32) || nonce (12) || AES-256-GCM ciphertext, base64url
    key = HKDF-SHA256(X25519(ephemeral, sealing key), salt = the setting,
                      info = "moolakata courier credential")
    plaintext = {"setting", "host", "value", "sealedAt"}, JSON
"""

import json

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .keys import unb64

LABEL = b"moolakata courier credential"
LEAST = 32 + 12 + 16


def open_box(box: str, sealing: X25519PrivateKey, setting: str) -> dict:
    """The box's plaintext, or ValueError for one that does not open or is not whole."""
    raw = unb64(box)
    if len(raw) < LEAST:
        raise ValueError("not a sealed box")
    shared = sealing.exchange(X25519PublicKey.from_public_bytes(raw[:32]))
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=setting.encode(), info=LABEL).derive(
        shared
    )
    try:
        out = json.loads(AESGCM(key).decrypt(raw[32:44], raw[44:], None))
    except Exception:
        raise ValueError("the box does not open with this sealing key") from None
    if not isinstance(out, dict) or not all(
        isinstance(out.get(k), str) and out.get(k) for k in ("setting", "host", "value", "sealedAt")
    ):
        raise ValueError("a sealed credential names its setting, host, value and time")
    return out
