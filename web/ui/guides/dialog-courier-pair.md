# Pair Courier

A one-time code that pairs MoolaKata Courier with this server.

## Pairing code {#pairing-code}

Run it on Courier's host within 24 hours, with the Docker Compose command under it, or on
TrueNAS in the `courier` container's Shell as `moolakata-courier pair <code>`. The code holds
this server's key fingerprint and a one-time secret, of which this server keeps only a hash;
it works once. Courier makes its keys and its certificate and prints its fingerprint; this
server calls Courier's address every 15 seconds while the code waits, and both sides prove they
hold the code before either trusts the other. Settings › Courier then shows Courier's
fingerprint: compare the two and confirm. Pairing another Courier replaces the one paired, and
the keys and passwords it kept are typed again.
