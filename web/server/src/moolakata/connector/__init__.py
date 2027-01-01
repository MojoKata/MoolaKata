"""The MoolaKata Connector's side on the server (requirements S18, docs/connector/protocol.md):
the `/connector/` listener, pairing, reports, credentials and file posts. MoolaKata holds the
connector's public keys and these records, never a credential. The connector speaks only to
its own release, the server's (docs/connector/protocol.md §5, `tandem`)."""
