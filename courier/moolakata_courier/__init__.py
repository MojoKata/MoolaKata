"""MoolaKata Courier (requirements S19): the service beside the server that makes its calls to
the internet, holds the credentials they need in a SQLCipher store of its own, and parses every
answer they bring. Python with the standard library, `cryptography`, `sqlcipher3` and `httpx`;
nothing from MoolaKata is imported (S19.1.2). docs/courier-protocol.md states the wire."""

VERSION = "0.2.0-dev"
# The protocol this Courier speaks, and every one it answers (courier-protocol.md §6).
PROTOCOL = 1
SUPPORTED = (1,)
