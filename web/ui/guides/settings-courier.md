# Courier

Courier is a service beside this server that makes its calls to the internet: it
fetches prices, reads bitcoin wallets from the explorer or node, sends email, and downloads a
linked server's release from GitHub. This server reaches nothing else but its linked servers,
and takes back only plain answers it checks. Courier keeps the keys and passwords those calls
need, sealed in your browser for it, in a store that opens only with a key this server hands it
at each unlock, so there are no words to keep for it. Admins only.

![Courier](shots/settings-courier.png)

The card shows whether a Courier is paired, its fingerprint and this server's, the version it
runs, how the pairing was made and when, and when it was last heard
from. This server asks Courier for its status every minute.

## Its state {#courier-state}

**paired · unlocked**: it answers, and makes the calls the other sections set up. **locked**:
it restarted, and this server hands it its key within a minute; or its store did not open with
the key this server holds, because its volume was replaced or its store damaged: unpair it and
pair it again, then type its keys and passwords again. **silent**: it has not answered
for 15 minutes; it is stopped, down, or out of this server's reach. Admins are alerted to a
store that does not open, to a Courier still locked five minutes after this server handed it its
key, and to one not heard from, and what waits on Courier waits until it answers.

## Another release {#version-other}

Courier and this server are updated together: each speaks only to its own release, so a Courier
of another release answers no call, and admins are alerted. The notice names both versions and
which side to update; a `-dev` build counts as its version.

## Last call failed: unreachable, invalid or refused {#courier-error}

Why this server's last call to Courier failed, while it pairs or once it is paired, shown until
Courier answers; this server tries again within a minute. **unreachable**: nothing answers at
Courier's address: Courier is stopped, or it listens at another address than **The server
reaches Courier at** names. **invalid**: what answers is not the Courier paired, its tooltip
says which: not Courier at all (check the address), another certificate, or an answer not
signed by Courier's key or that cannot be read; for another certificate or an unsigned answer,
unpair it and pair the Courier there again. **another release**: Courier runs another release
than this server's, the two versions and which to update in the pill's tooltip and in the
notice above it. **refused**: Courier refused the call, in its own words in the pill's tooltip.

## Links pinned to {#courier-address-moved}

The address Courier was paired with, which every link in an email must be at, shown while
**Settings › General › Public URL** names another. **pairing again**: Courier installed beside
this server is paired again by itself, carrying the new address, and the credentials it kept
are typed again in their sections. **needs code**: a Courier installed on its own is paired
again from its page: **Pair Replacement…**, then give it the code. Until then, emails without
links still go, and those with links wait.

## Paired {#paired-beside}

A Courier installed with this server pairs with it at the first start, with no one handling a
code: the two share a folder only they can read, this server leaves a one-time code there once
it is unlocked, and Courier takes it. As no one else can have seen the code, this server
confirms the pairing itself and hands Courier the key of its store. The two fingerprints are
shown for reference.

## The server reaches Courier at {#courier-address}

Courier's address, on the network it shares with this server alone, as `https://…` with its
port and no path. Empty, it is the compose files' `https://courier:37376`. This is the one
address this server reaches besides its linked servers.

## Pair {#pair}

A one-time code, good for 24 hours. With Courier installed beside this server, it is left in
the folder the two share and the pairing is confirmed here. For a Courier installed on its own,
it is shown: open Courier's page, at its address on port 37376, within 15 minutes of its
start, paste the code and **Pair**, and the page shows Courier's fingerprint; this server calls
Courier's address every 15 seconds while the code waits, and once this section shows a
fingerprint too, compare them. Pairing another Courier replaces this one, and its keys and
passwords are typed again. Needs your password again when it was given over 10 minutes ago.

## Confirm {#confirm}

For a Courier paired on its page: once the fingerprint its page showed and the one shown here
are the same, **Confirm**, after your password: this server then makes the key of Courier's
store and hands it over, and Courier makes its store. Until then Courier is handed no key, no
password and no call. Fingerprints that differ mean another service answered at that address:
**Unpair**.

## Unpair {#unpair}

Has Courier delete its store, its keys and the pairing, and this server forgets Courier's keys
and the key of its store; every key and password kept for it shows as not set. A Courier that
cannot be reached keeps them until it is unpaired on its page, or with
`moolakata-courier unpair` on its host. Unpair at once when Courier's volume or host is lost.
A Courier beside this server is not paired again on its own after an Unpair: **Pair** does
it. Needs your password again when it was given over 10 minutes ago.

## Hosts It Reaches {#hosts-it-reaches}

Every host Courier calls for this server, gathered from the sections that set them: each enabled
price source, the bitcoin explorer or node, the SMTP server, and GitHub while a link allows
downloads. Each shows its last call and how it went; the section that sets it is linked beside
it. Courier's keys and passwords are shown in those sections, never here.
