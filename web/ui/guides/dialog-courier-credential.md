# Set a Credential for Courier

A password or key that MoolaKata Courier keeps for one host, typed here and never kept by this
server.

## The credential {#credential-value}

Type it whole. **Seal and Send** encrypts it in this browser to Courier's sealing key, checked
first against the Courier fingerprint an admin confirmed, together with the one host it may be
sent to and when it was sealed. This server keeps only the sealed box, which it cannot open,
and hands it to Courier at its next check; Courier files it bound to that host and sends it
nowhere else. A host changed later clears it, so it is typed again for the new one. It is never
shown again, here or anywhere.

Sending it asks for your password again when it was given over 10 minutes ago.
