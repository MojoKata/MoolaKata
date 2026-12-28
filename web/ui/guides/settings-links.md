# Linked Servers

Other MoolaKata servers that share read-only with this one: another household's, or a
preparer's. Admins only.

![Linked servers](shots/settings-links.png)

**Invite Server** makes a one-time code for the other server's admin. **Enter Link Code**
answers one: MoolaKata connects to the address in the code, checks the server's key against the
fingerprint in it, and asks to link. The inviting side then lists it as a **request**: compare
the fingerprint shown with what the other admin sees for their own server (by phone, in person)
and **Approve** or **Reject** it.

## This server's link address {#link-address}

Where other servers reach this one, as `https://…` without a path: MoolaKata answers them under
`/link/`. It must be reachable from the other server: a forwarded port, a reverse proxy that
passes `/link/`, or both servers on one overlay network such as Tailscale or WireGuard (the easy
way, with no open port). Empty, the public URL is used.

A link works when either side can reach the other: each exchange carries both directions.

Each link shows its state, its fingerprint and MoolaKata version, and when the last exchange
worked. **Pull Now** exchanges at once rather than at the next hour. **Pause** stops data and
receipts crossing, both ways, for a time you choose (a share taken back, a person taken off
one, or the link ended, still crosses); it shows **paused** (until when, in its tooltip) and resumes on its own, or at
once with **Resume Now**. **End Link** ends it on both sides: the other side learns at once, or
at its next call; its users are removed here, and nothing is deleted on the server that shared.
A server that cannot be reached shows **unreachable**, since when in its tooltip, and the reason.
One that answers, but whose data this server refuses (a list of users that does not fit, a change
that does not check, a file that came damaged), shows **refusing**, what was refused and why in its
tooltip, and admins are alerted at once; it is fixed on the other server, and clears at the first
exchange that takes all it sends. A change the copy's own release cannot apply is refusing too:
the other server is told why at the next exchange, and everything is asked for once. If that
fails as well, the copy stays as it was until the other server runs another release, sends
something new, or you press **Pull Now**; it clears once a change is applied. One that refuses what this server sent shows **refused by** its name, its reason
in the tooltip, and admins are alerted at once; it is fixed on this server, and clears once the
other server takes what this one sends. One that answers it has no link with this one (restored from an older backup, say) shows **broken**: end the link, or
link again. Only the other server ending the link ends it here.

What crosses a link is sealed by the server that sends it to the receiving copy's key, so
nothing between the two servers, not even a proxy in front of one of them, reads it.

## Its certificate changed {#certificate-changed}

The connection to each server is TLS, checked before anything is sent: a public certificate
against the system's trusted roots, and a server's own certificate by its key, pinned when the
link was made. A server whose own certificate's key changes tells its peers first. One that
presents a key it did not announce is refused, and the link shows the new key: ask its admin to
read out **Its own certificate's key** from their Linked servers, compare it, and **Accept It**
(it asks for your password again). This server's own certificate's key, when it has one of its
own, is shown at the top of this section.

## Syncing {#progress}

A large change, such as the first pull into a new copy, arrives in parts of about 4 MB, oldest
first across everything shared, so the copy fills from its earliest records and is usable up to a
day while the rest arrives. While parts are still coming the link shows how far it has come
(*Up to Jul 1, 2024 · 412,300 of 1,904,112 records · 47 MB of 1.2 GB of files*), with three
thin bars: by date, from its oldest record to today; by records, of the exact count the other
server took when it began; and by the bytes of the receipts and documents it sends, shown only
while some are still to arrive. They move at different rates, since recent years usually hold
most of the records. A pull cut short carries on where it stopped.

## Linked Copies {#linked-copies}

What each link brings in is kept apart from this household's data, in its own encrypted copy under
its own **access key**: 12 words. This server's master key cannot open it, and backups leave it
out. **Create Access Key** once the link is active: MoolaKata shows the words once, for the
household's password manager, where the people its shares name can reach them. Once you say they
are saved, everything shared is pulled into the copy. A copy is kept for each active link, so there
is none before the first.

The first person its shares name who opens the household's window enters the words; the copy then
stays unlocked for everyone it shares with, each seeing only what names them, until it goes unused.
Each copy shows its size and its files, the size of its worker's own folder, the changes
**waiting** (pulled while it was locked or its release could not run here, sealed so only its
words open them, and applied once it is unlocked and its release runs), when its key was made and
by whom, and who unlocked it. **Lock Now**
locks it at once. **Reset Copy** (if the words are lost) deletes the copy and makes a new access
key, showing its words once as **Create Access Key** does; once they are saved, everything is
pulled again from the other server, where nothing was lost.

## Inbox full {#inbox-full}

A copy keeps at most 1,000 changes or 500 MB waiting. At that point it takes no more data until
they are applied, which needs the copy unlocked and its release running here: the pill's
tooltip names each step still missing, an unlock and what its release needs (allowing
downloads, or uploading it; after a download that failed, why it failed and uploading it), each
gone once it is done, or says that its worker could not apply them, which each
exchange tries again. What is shared and removed still arrives, and the next pull after they are
applied carries on from the last change it took, so nothing is lost or sent twice.

## Its release {#its-release}

A linked household's copy is shown by their own MoolaKata release, which this server runs apart,
with no network, so the two servers need not run the same one. **ready**: it runs here. **cannot
show yet**: downloads are not allowed, it is being downloaded, it could not be fetched, it is not a
published release, or it is a build this server does not have; the copy still takes everything the other server sends, waiting to be applied,
and shows as soon as its release runs here. A release published more than 12 months ago is still shown, with a note
asking the other household to update.

**Allow Downloads** lets MoolaKata Courier fetch a linked server's MoolaKata release from GitHub
for this server, which checks it against its signatures before it shows the copy: Courier only
carries the files. Given once for each link, it covers that server's later releases until the
link ends.

**Upload Release…** adds the release from its files instead: its bundle and its attestation,
as the release's page on GitHub holds them, checked exactly as a download is. For a linked server
that runs a build of its own, **Without attestation** takes its bundle alone, after you confirm
that nothing checks its code and that it runs as the worker of every copy whose source runs that
build, with that copy's data, and your password again. Activity records who uploaded it, and the
copy is marked **dev**.

## Dev {#dev-build}

This copy is drawn by a build an admin of this server uploaded with no attestation, so nothing
has checked its code: a dev build, never published, or a build of a published version. Its
tooltip says which, and who uploaded it and when. It draws every copy whose source runs that
very build, and stays in **Releases** until an admin removes it.

## An old release {#old-release}

A linked server on a MoolaKata release published more than 12 months ago is still shown, with a
note here and in its household's window asking them to update: an old release goes without the
fixes made since.

## Its worker's folder {#worker-folder}

Each copy is applied and shown by the other household's own release, which keeps its database
and whatever else it needs in a folder of its own. This server measures that folder and never
reads it; admins are alerted once it passes 2 GB. **Reset Copy** starts it over, and everything
is pulled again.

## Release linked keys after {#link-release}

How long an unlocked copy's key stays in memory with nobody viewing it: a duration such as `30m`,
`1h` or `4h`, largest unit first, `5m` to `1d`, `1h` by default (**min**, **default** and
**max** under the field fill those in). It is saved when you leave the field or press Enter.
Background work, such as a pull, does not count as viewing. A restart locks every copy.

## Releases {#releases}

The releases this server keeps for its linked copies, one row for each version and architecture:
uploaded by an admin or downloaded through Courier. **Attested** says whether its attestation
checked (its tooltip gives the day it entered the transparency log), or **dev** for one uploaded
without. **Links** counts the copies it draws, their servers in its tooltip. A copy is drawn by
the release whose build is the very one its server runs, which each server names beside its
version; a server built outside the release workflow names none, and is drawn only by a build
uploaded for its own link. A release with its attestation takes the place of one without; one
without never takes the place of one with.

**Remove** deletes the release and its files, recorded in Activity. It is off while a copy is
drawn by it, its tooltip naming which. A release that no copy is drawn by raises an
alert to admins, so they remove it, or keep it by dismissing the alert.

## Shared from here {#outgoing}

What this server sends each linked server at its pulls: each item shared with people there, by
its kind and its owner here, since when, and the people there it names. They see it read only,
and only what changes travels after the first pull.

## Shared from a linked server {#incoming}

What each linked server shares with people here, as an admin sees it: only its kind, its owner's
name, when it was shared and the people here it names. Its name and figures stay inside the
encrypted copy, for those people. The owner there decides who sees what; an admin here cannot
change it, and nothing shared from there can be shared on.

## Users on Linked Servers {#linked-users}

Each linked server's active users, sent at every exchange and updated in place: a new user is
added, a changed name or email is updated, and a user no longer on the list is removed (and comes
back if they return). People here can share with them, always read only. They never sign in here,
join a group, own anything or receive alerts.
