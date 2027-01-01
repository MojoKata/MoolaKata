"""MoolaKata Courier (requirements S19): the service beside the server that makes its calls to
the internet, holds the credentials they need in a SQLCipher store of its own, and parses every
answer they bring. Python with the standard library, `cryptography`, `sqlcipher3` and `httpx`;
nothing from MoolaKata is imported (S19.1.2). docs/courier/protocol.md states the wire."""

# Its release, the server's too: they speak only to each other's same release (S19.1,
# courier/protocol.md §6).
VERSION = "0.2.0"
