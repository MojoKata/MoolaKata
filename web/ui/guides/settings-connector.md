# Connector

The connector is a second service that keeps people's sign-ins at their institutions,
fetches with its drivers, and pushes what it fetches into imports. This server cannot reach it or
read its vault: it only hears its signed reports, every five minutes. Admins only.

![Connector](shots/settings-connector.png)

The card shows whether a connector is paired, its key's fingerprint, the version it runs, when
it last reported and whether it is **locked**. It starts locked after every restart of its own;
an admin unlocks it with its 12 words on its page, or on its host. A connector not heard from
for 15 minutes is marked **silent**; silent or locked, it raises an alert for admins. **Confirmed** says when an admin compared
the fingerprints, and who.

After pairing, compare the fingerprint shown here with the one the connector's page showed, or that
`moolakata-connector pair` printed on its host. If they match, confirm: until then the connector
gets no sign-in and posts no file. If they differ, someone else answered the code first: unpair.

## Another release {#version-other}

The connector and this server are updated together: each speaks only to its own release, so the
calls of a connector of another release are refused, and admins are alerted. The notice names
both versions and which side to update; a `-dev` build counts as its version.

## Its page {#its-page}

The connector serves a small page of its own, on its own port, linked here once it has
reported. There its vault is made and its words are given: **Unlock** after a restart,
**Lock**, **Pair** with the code from here, **Unpair** and **Reset**. Anyone on the network can
see its status there, which names no institution, sign-in or account; every action asks for
the words. This server only links to it and never sees the words.

## The connector reaches this server at {#connector-address}

The address a pairing code carries, as `https://…` with its port and no path: where the
connector sends its reports and files, under `/connector/`. The connector usually runs on the
household's own network, so this is often the server's own address there
(`https://money.lan:37373`), not a public URL that leads out through a proxy or a tunnel and
back. Empty, the public URL is used. Never the link address: a proxy for linked servers may pass
only `/link/`. The certificate a pairing code carries for the connector to pin is the one read
at this address. A change applies to the next pairing.

## Pair {#pair}

Shows a one-time pairing code, valid 24 hours, to paste into **Pair** on the connector's page
with its words, or in the command to run on its host. It holds the address above (or the public
URL) and this server's key fingerprint; the connector then introduces itself, and
both sides show its fingerprint for you to compare. One connector is paired at a time: pairing
another replaces it, as Unpair does. While a replacement code is out, the card still shows the
connector paired now, with **code out** and when the code expires beside it, until the code is
used, expires or is withdrawn by Unpair or another Pair. A first code, with no connector paired,
shows until it expires; from then no connector shows, and Pair makes a new code. Needs your
password again when it was given over 10 minutes ago.

## Confirm {#confirm}

After pairing, compare the fingerprint shown here with the one the connector's page showed (or
`moolakata-connector pair` printed on its host). If they match, **Confirm**, after your password: only then does
the connector get sealed sign-ins and post files. If they differ, someone else answered the
pairing code first: **Unpair**. Until confirmed, people see in the connection dialog that no
sign-in can be sealed yet.

## Accept {#accept}

Shown when the connector reported from an address other than the one known, and kept until an
admin answers it, whichever address reports next. If the connector moved (a laptop on another
network, a new host), **Accept** the new address, after your password, and the alert closes. If
it did not, its host or volume may have been copied: **Unpair** at once, since whoever has the
copy can report as the connector.

## Unpair {#unpair}

Refuses the connector's key from then on, removes every Connection (their names are free for new
ones), and turns every account's sync off. The connector deletes the credentials it held for this
server. Needs your password again when it was given over 10 minutes ago. Unpair at once when the
connector's host or its volume is lost or stolen. The copy holds only its status key, which can say
no more than that the connector is locked; the vault, with the sign-ins and the keys that act as the
connector and open sealed credentials, stays closed without the words.

## Connections {#connections}

Every person's sign-ins, kept by the connector: who owns each, its driver (OFX Direct Connect or
Schwab), the accounts it keeps current, the host its credentials go to and no other (the OFX
server's, from the address its owner gave, or the institution's own), and its state from the
last report: **ok**, **waiting** for credentials, **needs sign-in** or **failing**, with what the last
run added or the connector's words in its tooltip. **sealed** marks new credentials sealed
by their owner that the connector has not collected yet. Credentials are never shown here, or anywhere: they exist
only in the connector's vault. People start and change their own under Profile › Connections.

## Host {#host}

The host each Connection's credentials go to, and no other: an OFX server's, from the address
its owner gave and sealed with the sign-in, or the institution's own for a driver with a fixed
one (`api.schwabapi.com`). An address that is not the institution's is worth a word with its
owner.
