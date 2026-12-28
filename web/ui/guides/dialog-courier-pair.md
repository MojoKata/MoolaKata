# Pair Courier

Pairs MoolaKata Courier with this server, with a one-time code.

## Left for the Courier beside this server {#paired-beside}

When Courier is installed with this server, the two share a folder only they can read, and
the code is left there and never shown. Courier takes it within seconds of running, both sides
prove they hold it, and this server confirms the pairing itself and hands Courier the key of
its store: no fingerprints wait to be compared, as no one else can have seen the code. Pairing
again replaces the Courier paired, and the keys and passwords it kept are typed again.

## Pairing code {#pairing-code}

For a Courier installed on its own, on another host or added later. Open Courier's page, at
its address on port 37376, within 15 minutes of its start (restart it on its host to open its
page again), paste the code and **Pair**: the page shows Courier's fingerprint. The code holds
this server's key fingerprint and a one-time secret, of which this server keeps only a hash;
it works once, within 24 hours. This server calls Courier's address every 15 seconds while the
code waits, and both sides prove they hold the code before either trusts the other. Settings ›
Courier then shows Courier's fingerprint: compare the two and confirm. Pairing another Courier
replaces the one paired, and the keys and passwords it kept are typed again.
