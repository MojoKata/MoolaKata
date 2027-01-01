"""The MoolaKata Connector's side on the server (requirements S18, docs/connector/protocol.md):
the `/connector/v2/` listener, pairing, reports, credentials and file posts. MoolaKata holds the
connector's public keys and these records, never a credential."""

# The protocol, the release's: the connector of a release speaks its own, and no other is
# answered (docs/connector/protocol.md §5).
PROTOCOL = 2
SUPPORTED = (2,)
