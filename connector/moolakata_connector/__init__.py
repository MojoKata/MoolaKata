"""The MoolaKata Connector (requirements S18): a second service that keeps institutions'
credentials in a vault of its own, fetches with its drivers, and pushes what they fetch into
MoolaKata's import. Python with the standard library and `cryptography`; nothing from
MoolaKata is imported (S18.1.2). docs/connector/protocol.md states the wire."""

# Its release, MoolaKata's too: they speak only to each other's same release (S18.4.3,
# protocol §5).
VERSION = "0.2.0"
