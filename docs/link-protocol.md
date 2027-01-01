# The link protocol

How two MoolaKata servers talk once their admins have linked them (requirements S11). This
document is the protocol's statement; the code that speaks it is `web/server/src/moolakata/links/`.

## 1. Transport

1. Links are HTTPS POSTs of JSON to the peer's **link address**, the base URL under which
   its `/link/v1/` paths are reached: the public URL by default, or the address set in
   Settings › Linked servers when `/link` is exposed apart from `/ui` (a forwarded port, a
   reverse proxy rule, or an overlay network such as Tailscale).
2. A link address is `https`, with no query or fragment, and never resolves to a loopback,
   link-local or cloud metadata address, whoever names it (S13.5); it may be on the LAN or an
   overlay. **The caller verifies the peer's TLS certificate**: a public one against the
   system's roots, and one that is the peer's own (S13.3) against the fingerprint of its key
   that the link code carried (`t`, section 4.1) or that the peer has announced since (section
   4.5). TLS keeps each message private on the way; the signatures (section 3) prove who wrote
   it; and the shared data itself is sealed to the receiving copy's key (section 4.4), so not
   even a proxy in front of the peer reads it.
3. Everything but `hello` is signed, and every answer to a signed call is signed back, but for
   the refusals §7 marks unsigned, which come before the answering server can sign to the call.
4. Calls and answers are `application/json`, UTF-8, at most 20 MB, but for a document's
   sealed bytes, `application/octet-stream` (below). The receiver refuses a call of any other
   type, or of none, with `type-unsupported`, and the caller treats an answer of any other type
   as a failed call. A caller waits 10 seconds to connect and 20 seconds
   for each read, and cuts off an answer past 20 MB as it decodes (a caller asks for gzip or
   deflate at most, and refuses any other content coding). A document's sealed bytes (a `deliver`
   body, the document named in the path's `file`, a `file` answer) are read as they arrive, never whole in memory,
   and are bounded instead by the largest document Settings allows (S16.10, 100 MB) sealed: its
   header and a 16-byte tag for each 64 KiB chunk (section 4.4). Each side bounds them so,
   whatever its own document setting, so a document either side may keep can cross.

## 2. Keys and fingerprints

1. Each server has one **link key**, an Ed25519 key pair made the first time it is needed.
   The private half is a sealed secret (S14.4) and never leaves the server.
2. A key's **fingerprint** is the SHA-256 of its raw 32-byte public key, in hex. Link codes
   carry it whole; screens show its first 16 digits in four groups (`3f9a 21c0 9b7e d4e5`)
   for admins to compare.
3. Keys travel as their raw 32 bytes in unpadded base64url.

## 3. Signed calls

1. A call carries these headers:

   | Header | Value |
   |---|---|
   | `MK-Link-Key` | the caller's public key |
   | `MK-Link-Time` | Unix seconds |
   | `MK-Link-Nonce` | 16 random bytes, base64url |
   | `MK-Link-Signature` | Ed25519 over the lines below, base64url |
   | `MK-Link-Body-SHA256` | the SHA-256 of the body, hex: the hash the signature covers, named so the receiver checks the signature before it reads the body |
   | `MK-Link-Protocol` | the protocol version the call speaks (section 5) |
   | `MK-Link-Version` | the caller's MoolaKata version, for Settings to show |
   | `MK-Link-Build` | the caller's build id, 64 lowercase hex digits: the SHA-256 of its release's inputs, its source commit, lock file and pages, the same on every architecture (S11.10.2, S17.10.2); absent from a server not built by the Dockerfile (dev mode, a checkout), which reports none |

   The signed text is these lines, joined by `\n`:

   ```
   MK-LINK-1
   <method, upper case>
   <path with its query>
   <SHA-256 of the body, hex>
   <time>
   <nonce>
   <the receiver's fingerprint>
   ```

   Naming the receiver's fingerprint means a call can't be replayed against another server.
2. The receiver refuses, with the codes in section 7: a call without these headers, a time
   more than **60 seconds** from its own clock, a signature that doesn't verify, a nonce it
   has seen from that key in the last two minutes, and a key it has no link with or whose
   link is not in a state that allows the call. **All of this is checked before a byte of the
   body is read**, against the hash `MK-Link-Body-SHA256` names; the body is then read and
   must hash to it. So only a call a linked server signed has its body read, and only such a
   call counts against its link's limit (S13.7.5.4), whatever key header a caller sends; one
   that fails counts against its address. The time is the call's when it arrives: a body that
   takes long to come is no clock problem. Both hosts therefore keep their clocks with NTP; a
   `clock-skew` refusal is named as such on the link's state (S12.11.1.1).
3. **Answers** are signed the same way: `MK-Link-Time` and `MK-Link-Signature` over

   ```
   MK-LINK-1-ANSWER
   <HTTP status>
   <SHA-256 of the body, hex>
   <time>
   <the call's nonce>
   <the caller's fingerprint>
   <SHA-256 of the call's body, hex>
   ```

   The caller refuses an answer that isn't signed by the key it expects, or names another
   caller or another request, so an answer can't be handed on to anyone else, and holds its
   time to when the answer's headers arrived, not to when its body was read. Refusals are
   signed too when the call carried a nonce, a fault in a route included (`server-error`), so
   a refusal can be told from a forgery.

## 4. Calls

| Path | Signed | Link states | What it does |
|---|---|---|---|
| `GET /link/v1/hello` | no | any | `{protocol, fingerprint, key}`, `key` being the link key's public half, whose SHA-256 is the fingerprint: lets a joining server check the fingerprint in a link code before it sends anything; unsigned, it names no MoolaKata release |
| `POST /link/v1/ping` | yes | pending, requested, active, paused | `{protocol, version, build, state}`: the link's state on the answering side |
| `POST /link/v1/join` | yes, by the caller's own key | an invitation | answers a link code (section 4.1); no directory crosses |
| `POST /link/v1/exchange` | yes | active; paused, for removals and narrowings alone (section 4.3.6); pending on the joining side | the directories both ways, and the answering side's change for the caller (section 4.3) |
| `POST /link/v1/next` | yes | active | the next part of a large change the caller is pulling (section 4.4) |
| `POST /link/v1/deliver` | yes | active; paused, a change of removals and narrowings alone, or `refused` alone (section 4.3.6) | the caller's change for the answering side; or, before it, one of its files, sealed, as `deliver?file=<id>` (section 4.3); or `{refused: {message}}`, that the caller refused a change of the answering side's, as its answer carried it or as its copy applied it (section 4.3.5) |
| `POST /link/v1/file` | yes | active | `{id}`: one of the answering side's files, sealed to the caller's copy key (section 4.4) as it is sealed whenever it is asked for, as `application/octet-stream`, refused `not-shared` unless a share to that link includes it; the answer's signature takes the sealed bytes' SHA-256 in place of the body's hash, and the caller checks it, and the sealed length and SHA-256 the registry named, before keeping the file, which it can while its copy is locked; the plaintext's SHA-256, which the change carried sealed, is checked by the copy's worker as it places and shows the file (S11.9.6.4) |
| `POST /link/v1/certificate` | yes | active, paused | `{fingerprint}`: the caller's next TLS certificate key, announced before it is used (section 4.5) |
| `POST /link/v1/end` | yes | requested, pending, active, paused | the link ended on the calling side |

### 4.1 Joining

1. A link code is `mkl1.` and unpadded base64url of `{"a": address, "f": fingerprint, "c":
   secret, "t": certificate}`, `t` being the SHA-256 of the inviting side's TLS certificate key
   when that certificate is its own, and absent when it is a public one. The inviting side
   keeps only the SHA-256 of the secret, and the code works once, for 24 hours.
2. The joining server connects to the address, verifying TLS as section 1.2 says, calls `hello`
   and refuses to go on unless the key it answers with hashes to the code's fingerprint. It
   then calls `join`, signed by its own key, with `{code, address, t}`, `t` being its own
   certificate key's fingerprint when its certificate is its own: the inviting side has no link
   with that key yet, so the signature only proves the caller holds the key it sends, and the
   secret proves it was given the code.
3. The inviting side turns the invitation into a request from that key and answers with its
   `version`, its `build` beside it, and no directory; its admin approves or rejects it. Directories cross from the first exchange after
   the approval. The joining side's link waits as **pending** until the first `exchange` from
   the inviting side, which only an approved link makes, or until its own `exchange` is
   answered as active. **Approving calls `exchange` at once**: the inviting side makes it as
   soon as the approval is saved, so the joining side learns of it then when it can be
   reached; when it can't, the approval stands and the joining side learns at its own next
   exchange (hourly, or at *Pull now*).

### 4.2 Directories

Every `exchange` carries the sender's directory, and its answer the receiver's, from the first
exchange after the link is approved:

```json
{
  "household": {"serverName": "doe-parents", "name": "Jeremy & Candace", "avatar": {...}},
  "users": [{"id": "User_…", "username": "candace", "displayName": "Candace Doe",
             "email": "candace@parents.example", "sex": "female"}]
}
```

Only active local users are listed. The receiver keeps each as a remote user by its `id`:
added, updated in place, soft-deleted when it leaves the list and restored when it returns.
It keeps a display name of up to 120 characters and a username of up to 64, cutting a longer
one there, each on one line (a control character in it, or in the server's or household's
name, becomes a space), and a sex other than `female` or `male` as `male`; of each item, a kind of up to 20
characters and an owner's name of up to 120, cut there and on one line in the same way.

Every field is checked before any of the directory is kept, each absent or `null` or within
its bound:

| Field | Bound |
|---|---|
| `household` | an object |
| `serverName`, `name` | text of up to 60 characters |
| `avatar` | as requirements S16.1 holds it: `{"kind": "initials", "initials", "color"}`, one to three letters and a color, its key in the palette (requirements S12.8.1): `c` and a whole number from 1, such as `c5`; a key past the receiver's palette is kept as the key it folds onto, `((k − 1) mod N) + 1`; anything that is no key (a `#rrggbb` value, malformed or missing) as `c5`: the color never refuses the directory; or `{"kind": "image", "image"}`, a PNG, JPEG or WebP image of up to 192 KB, as a base64 `data:` URL (up to 256 KB of text) |
| `users` | a list of at most 200 objects |
| `id` | text of up to 64 characters, never absent |
| `username`, `displayName` | text, cut as above, never absent or empty |
| `email` | text of 1 to 254 characters |

A directory that doesn't fit is refused whole: the receiver keeps the household and users it
had, the link shows *refusing* with why (section 4.3.5), and the exchange goes on.
Each remote user has a person here, with the name and sex the directory gives (requirements
S10.10.1), used only for gifts.

### 4.3 Exchanges

1. Either side may make an exchange, hourly and when an admin presses **Pull now**; whichever
   can reach the other does, so one reachable side is enough. A server makes one exchange of a
   link at a time; while its own runs, it answers the peer's `exchange`, `next` and change
   `deliver` for that link with `busy` (section 7) rather than wait, so two servers exchanging
   with each other at once never wait on each other.
2. The caller sends `{…directory, have, wantFull, registryOnly, copyKey, cursor}`: `have` is the
   `upTo` of the last change it took from the answering side (section 4.4), `wantFull` asks
   for everything (a new or reset copy, a change out of sequence, a copy at a later schema
   revision than the change), `registryOnly` asks for the registry alone, while the caller's
   copy can't take data (its inbox at its cap, S11.9.5.4, until the inbox is applied, which
   needs the copy unlocked and a worker for the answering side's release; until then a copy
   takes everything into its inbox, section 5.5), or its removals and narrowings
   alone, while its link is
   paused (section 4.3.6), and `copyKey` is the public key of the caller's linked copy for
   this link (S11.9.2.2), which the answering side seals its change to, and `cursor`, sent
   only while a change from the answering side is under way here, is the `cursor` of the last
   part taken, so the change carries on from it rather than starting again (section 4.4.3).
   Before the caller's copy has an access key, `copyKey` is absent and the answer carries only
   the change's registry (section 4.4).
3. The answer carries `{…directory, state, version, build, protocol, have, wantFull, registryOnly,
   copyKey, cursor}` for the other direction, `protocol` being the one it answers in, and
   `change`, the first part of the answering side's change for the caller, when there is one,
   or the part the caller's `cursor` names, when it starts from the caller's `have`, with
   `cursor` when more parts are to come (section 4.4.3); the caller asks for each with
   `next`, sending its `have` and the `cursor`, until a part comes without one. While the
   answering side's copy refuses a change of the caller's (section 4.3.5), the answer carries
   `refused: {message}` too.
4. The caller then makes its own change for the answering side, from the `have`, `wantFull` and
   `copyKey` in the answer, carrying on from the answer's `cursor` when it names a change of
   the caller's under way there, and sends it with `deliver`, a part at a time, each answered
   with the new `have`, which reaches the change's `upTo` with its last part. The caller's files for a part travel in `deliver` calls of their own
   before it: each one's sealed bytes as the body, `application/octet-stream`, to
   `/link/v1/deliver?file=<id>`, so the file's id is in the path the signature covers
   (section 3.1) and the answering side refuses one it doesn't find there; the call is signed
   over the sealed bytes' SHA-256 and read as it arrives, never whole in memory; the answering
   side keeps each as it came, in a folder of its own, until the part that names it arrives,
   then checks it against the sealed length and SHA-256 that part's registry names (section
   4.4), so it never has to call back to fetch it. A delivered file waits for its part only
   while the change it belongs to is under way, never for ever: once that change is given up
   (a part refused, the caller's next exchange begun, which reads its change again from the
   same `have` and delivers the files again, or a restart on the answering side), it no
   longer waits, and is swept as a file no record names (S11.9.6.6). The caller fetches the
   answering side's files with `file`.
5. **A file never holds a change back.** One that can't be delivered or fetched (a
   connection dropped, its file gone at the source), or that does not match the sealed length
   and SHA-256 its registry names, is left out: the change is taken without it, the receiver
   keeps the file as not arrived, and asks for it with `file` at each exchange until it comes,
   a damaged one recorded as refused by its name. A call after the `exchange` call that gets
   no answer is recorded on the link as a failed call is, so a link that keeps failing is
   alerted (S12.11.1). What the peer sends that is refused here, either side (a directory
   that doesn't fit, section 4.2; a change that doesn't check, or a paused link's holding
   more than removals and narrowings, section 4.3.6; a file that came damaged), or an
   exchange failing here on something unexpected, is recorded apart, as refused, with its
   reason: the peer answered, so the link shows *refusing*, never *unreachable*, and is
   alerted at once (requirements S11.7, S12.11.1.1), until an exchange takes all it sends. A
   `change-refused` answer to this side's `deliver` is the other way round: recorded apart
   again, with the peer's reason (its `message`, its HTML tags stripped, kept only when what
   is left is one printable line of up to 200 characters, section 7), the link shows
   *refused by* the peer, never *unreachable*, and is alerted at once, until the peer takes a
   change this side delivers or has all this side has. A caller that refuses the change the
   answer to its `exchange` carried tells the answering side at once, in a `deliver` of
   `{refused: {message}}` with its reason, which the answering side records as it records a
   `change-refused` answer: it shows *refused by* the caller until the caller's next `have`
   reaches the change it answered with last, or all it has, so *refused by* holds whichever
   side calls. A change the receiver took, and its copy's worker later refused as it applied
   it (S11.9.5.3), is told the same way at each exchange while the refusal stands: by the
   receiver's `deliver` of `{refused: {message}}` when it calls, right after its `exchange`
   call, or, when the sender calls, in the answer to that `exchange`, which the sender records
   after its own change is taken. The message is the worker's one-line reason, naming the
   change and the item or file by name.
6. **A paused link exchanges its removals and narrowings alone**, in both directions,
   whichever side paused it, so a share taken back, or a person taken off a share, still
   crosses it while data and files don't (S11.4); an end crosses with `end`, as on any link.
   A side whose link is paused still makes its exchanges and answers the peer's, and sends
   `registryOnly` whether it calls, answers or delivers; neither side sends its directory.
   Each change either way, from the paused side or to it, is its removals and narrowings
   alone: `removed`, the items no longer shared, and `narrowed`, each item still shared that
   names fewer of the receiver's people than the sender last sent (its `id`, and in
   `viewers` those it no longer names), and, in `filesRemoved`, the files the sender sent of
   the items removed, with no `items`, no `sealed` part, no further parts and no files to
   fetch. The receiver removes the items, and takes the people named off theirs,
   in its registry and in the copy, where they no longer see the item or its documents;
   nothing else about the item changes. A change moves no `have`, so the first exchange after
   the pause catches up from where the last one before it stopped, and the sender sends the
   same removals and narrowings again at each paused exchange until then, so one lost on the
   way still arrives. The receiver takes nothing more from a paused link: a paused side
   refuses data with `link-paused`, its message saying until when (`next`, a document's
   `deliver`, a delivered change holding more than removals and narrowings, and `file`), and
   the caller waits and doesn't count it as a failure, so no one is alerted; the other side
   refuses such a change as it refuses one that isn't in the shape of a change. The side
   that didn't pause shows the link paused on the other server, and isn't alerted either.

### 4.4 Changes

A change brings the receiver from its `have` to now. It has two parts, the **registry**, which
the receiving server keeps in its main database while the copy is locked (S11.9.1), and the
**sealed** part, which only the copy opens:

| Field | Part | Meaning |
|---|---|---|
| `from` | registry | the `have` it starts from: the `upTo` of the change before it, or none for everything |
| `upTo` | registry | the sender's data version when its first part was read (schema.md §8): the change holds what was written up to it |
| `release` | registry | the sender's MoolaKata release: its `version`, its `build` digest (as `MK-Link-Build` names it, absent when it reports none) and its schema `revision`, which draw and migrate the receiver's copy (section 5.5) |
| `asOf` | registry | when it was read |
| `full` | registry | it replaces everything the receiver has from this link |
| `items` | registry | items added or changed: `id`, `kind` (section 6), `ownerName`, `sharedAt`, `viewers` (the receiver's user ids it names), `includeReceipts`, `includeDocuments`, `version` |
| `removed` | registry | ids of items no longer shared |
| `whole` | registry | in a change's first part, ids of the items it sends whole (section 4.4.1), whose rows the receiver's copy clears before it applies the part |
| `narrowed` | registry | in a paused link's change alone (section 4.3.6): each item still shared whose people some were taken off, its `id` and the `viewers` it no longer names |
| `progress` | registry | in a large change's parts: `from`, the date of the oldest record the change holds; `through`, the newest date the parts so far reach; `records`, how many records (`rows`) they hold, and `recordsTotal`, how many the whole change holds; `fileBytes`, the bytes of the files they send (`fetch`, or the `deliver` calls before them), and `fileBytesTotal`, those of every file the whole change sends. The sender counts both totals exactly, in the read transaction of the first part, so they stay the same in every part |
| `cursor` | registry | in a large change's parts, where the next part starts (the date and record reached); absent in the last part |
| `fetch` | registry | the files (documents and documents) the part sends, each its `id`, its `name` (the file's own, which the receiver keeps on one line, its tags stripped, cut at 120 characters, for its reasons), and `sealedLength` and `sealedSha256`, the length and SHA-256 of the sealed blob as it crosses, so the receiver can fetch each (or take it from the `deliver` calls before it) and check it while its copy is locked, never opening it |
| `filesRemoved` | registry | the ids of the files the receiver had that it no longer should: unshared, a share no longer including their kind (S11.5.1), an item removed, or pruned at the source (S14.10.6) |
| `sealed` | sealed | the rest, sealed to the receiver's `copyKey` in the streaming format of S11.9.6 under the label `moolakata link change`, its associated data naming the link (the sender's and the receiver's fingerprints, `<sender>><receiver>`, so a change sealed for one direction opens for no other) and `upTo`, in unpadded base64url: each item's `name` (which the receiver keeps on one line, a control character in it a space, and cut at 80 characters, a local account's or plan's bound); `rows`, records added or changed (their table, and the row whole in the sender's schema, with its `changeSeq`); `totals`, a budget's monthly totals added or changed (`itemId`, `viewer`, the `key` and its `figures`, and the `stamp` they were worked out at, section 6); `totalsRemoved` (`itemId`, `viewer`, `key`); `docs`, documents added or changed (`itemId`, `path`, `viewer`, `body`, `stamp`); `docsRemoved`; and `files`, the files added, when their share includes them (their id, item, length, hash and thumbnail, and in `meta` its kind (S9.9) and what was read from them: a document's date, amount, payee and text, its public tags (never a private one, S9.6.1) and what it is attached to (a transaction, an account, a gift, a donation), a document shared as an item of its own and kept on people, `about`, a list of those of them who are users on the sender, each by their `id` in its directory (section 4.2), in the order it was kept on them, absent when none is a user there; a tax book document's date, form and issuer (as its payee) and text, with no amount or transaction; but no type: the receiver's copy finds that from the bytes) |
| `signature` | — | Ed25519 by the sender's link key over the registry and the SHA-256 of `sealed`, as canonical JSON (keys sorted, no spaces) |

A file's bytes are sealed by the source the same way, under the label `moolakata link
file`, the associated data naming the link (as for a change) and the file, and cross in
`deliver` or in the answer to `file`. The source seals a file the same way each time: its
one-time key, salt and nonce prefix are derived from a sealing secret of the source's (HKDF-SHA256
over its link key's private bytes, under `moolakata link file seal secret`), the copy's key,
the direction, the file's id and its bytes' SHA-256, so the blob that crosses is always the
one `fetch` names. The source reads the bytes whole and checks them against that SHA-256 before
sealing, so two contents are never sealed under one key and its nonces. Every field a key is
derived from, and the associated data, is length-prefixed (4 bytes, big-endian), never joined by
a separator. A copy key of low order, whose exchange is all zeros, is refused when it is
received. The receiver checks each against its `sealedLength` and
`sealedSha256` and keeps it as it came, never opening it. Its copy's worker opens it, checks
it against the hash `files` signed, finds its type from its bytes when the file arrives in
it (as the change that names it is applied, or, for a file that comes after its change, as
it is placed), keeps that in `shared.db`, and never takes it from the change (S11.9.6.5).

1. **What a change holds**, by kind (section 6): the records of its shared items with a
   `changeSeq` above `from` and up to `upTo` (all of them when `full`, or for an item sent
   whole: one newly shared, naming other people than it did, or whose share's Include receipts or Include documents
   changed, and every person, gift plan, budget and tax book when any item is shared, taken
   back or names other people, their rows hanging on the others; the first part names them in
   `whole`, and the receiver's copy clears their rows before it applies it, so it holds only
   what is shared);
   a budget's monthly totals; and the documents the sender
   works out, each for the person it names (`viewer`), with the code its own screens use. A
   row or figure names the accounts an item is built from by their ids (S10.3.4), and any
   other account that isn't shared with the same people only as *an account not shared*; no
   transaction of an account not shared with the same people crosses by its id (S11.3.1).
2. **Finding what changed.** Records are found by their `changeSeq` (schema.md §8), so the
   sender keeps nothing for them but what the receiver tells it in `have`; a row an item's
   own rows use (a category, an instrument, a close) crosses when it was written after `from`
   or when every row that uses it was, so a row newly used crosses with the first that uses
   it. Documents' files are found the same way, by the `changeSeq` of the document, of what
   attaches it and of its tags, read a chunk at a time, so a part holds no more of them than
   it sends; an item's files go whole when the peer has none of them (the item new to it, or
   its share starting to include receipts), and a share that stops takes back, in `filesRemoved`, every file it
   sent, as a document detached, deleted or pruned is. Totals and
   documents are worked out in the same read transaction as the records, its data version
   read first, so all of a change is as of one `upTo`; each carries its `stamp`, that version
   and the day. The sender keeps, for each, the stamp and hash it sent, and works it out again
   only when the data version has moved past its stamp or the day has turned, sending it only
   when its hash differs. A receiver whose `have` isn't an `upTo` the sender sent gets
   everything.
3. **A large change travels in parts**, oldest to newest across every item together (S11.4):
   the first part carries the items and what was removed, then the records follow by date,
   cut at about 4 MB on whole records up to a date (a day whose records are larger than a part
   cut between them, by date then id), each part signed as a change of its own
   with its `progress` and `cursor`; totals and documents come in the last part. The sender
   reads each part when `next` asks for it, from the `cursor` the caller sends, in a read
   transaction of its own, and holds nothing between parts: a restart on either side carries
   on from the `cursor`. A record written while the parts are being read has a `changeSeq`
   above `upTo`, so the next change holds it. The copy fills from its earliest records and is
   usable up to a date while the rest arrives, and the receiver shows how far it has come
   from the last part's `progress`, in three bars (S11.7.1): by date, `from` to today filled
   to `through`; by records, `records` of `recordsTotal`; and by file bytes, the bytes of the
   files that have arrived of `fileBytesTotal`, shown only while some are due, and again for
   a later exchange that sends files (*Up to Jul 1, 2024 · 412,300 of 1,904,112 records ·
   47 MB of 1.2 GB of files*).
4. The receiver checks the signature and that `from` is its `have` (or that the change is
   `full`); otherwise it asks for everything at its next exchange. A change without its
   `asOf`, or with an item without its `kind`, `ownerName` or `version`, or a file to fetch
   without its `sealedLength` and `sealedSha256`, is refused whole before any of it is kept,
   never filled in. It keeps the registry in its main database, never opens the `sealed` part
   and never checks its shape, and stages the change as it came, sealed to its copy's key
   (S11.9.5), where the worker running the sender's release (section 5.5) applies it once the
   copy is unlocked: it opens it, checks its shape and that it follows the last change it
   applied (kept in the copy with the data), and writes it in one transaction. It applies a
   row only when its `changeSeq` is above the one the copy holds for that row, so nothing
   steps back; a change it has applied before, by its signature, it takes as applied. A
   change the worker refuses is set aside and told to the sender (section 4.3.5), and
   everything is asked for once. A change taken while the receiver asks for everything, and
   that isn't everything, is not staged: it can't follow the copy. Until the copy has an
   access key (S11.9.2.1), a pull keeps the registry only; making the key asks for
   everything at the next exchange.
5. **Nothing counts as sent until the receiver has it.** The sender keeps a change's totals'
   and documents' stamps and hashes as pending, and makes them the ones it sent only when a
   later `have` reaches that change's `upTo`. A change that never arrived is read again from
   the same `have`.
6. **Registry only.** A caller that sends `registryOnly` because its copy can't take data gets
   a change with its registry alone (`items`, `removed`, the directory) and no `sealed` part,
   so removals and an end take effect while its copy takes no data; its `have` stays where it
   was, and its first exchange without `registryOnly` catches up from it. A paused link's
   changes hold less: their removals and narrowings alone, either way (section 4.3.6).

### 4.5 A new certificate

A server whose certificate is its own (S13.3) and whose key changes calls `certificate`,
signed, on each active or paused link as soon as it sees the change, before its next exchange
(read by connecting to the server's own link address, or, when that can't be reached and the
server serves TLS itself, from its listener's file). It keeps, for each link, the key that
peer last confirmed, and calls again at every run of its hourly task until each has: a peer
down at the change is told once it answers. A public certificate is not announced. The peer
keeps the new fingerprint beside the old, and accepts either until
an exchange over the new one succeeds. A certificate whose key changes unannounced is refused, and the link shows *the
peer's certificate changed* until an admin there accepts the new fingerprint, which the peer's
admin reads out from their Settings › Linked servers.

### 4.6 A link's states

A link is **invited**, **requested**, **pending**, **active**, **paused** or **ended**; the
calls each allows are the table's in section 4. **Broken** is a mark on a pending, active or
paused link, never a state: the peer answered `not-linked`. These events move a link, and
nothing else does (`links/lifecycle.py`, held to this table by a test):

| Event | From | To |
|---|---|---|
| `invite`: an admin makes a link code | — | invited |
| `join-here`: an admin enters the other server's code | — | pending |
| `join-arrives`: the other server answers this one's code | invited | requested |
| `approve` | requested | active |
| `peer-active`: the other side's exchange, or its answer, says active | pending, active | active |
| `pause` | active | paused |
| `resume`: an admin, or the pause running out | paused | active |
| `end-here` | invited, requested, pending, active, paused | ended |
| `link-ended`: the peer's signed `link-ended` | requested, pending, active, paused, ended | ended |
| `not-linked`: the peer's answer; marks the link broken | pending, active, paused | the same |
| `good-call`: any answered call; the broken mark goes | any | the same |
| `link-again`: a new link with the same peer, either side's join | ended; a broken pending, active or paused | ended, and put aside |

Linking again (S11.6) is a join like any other, from either side: the link already held with
that key, ended or broken, is put aside in the join's own transaction (a broken one ended
first, its copy deleted), and the new link takes its place; a link that is neither is the one
the two servers have, and the join is refused `already-linked`. The new link pulls in full.

## 5. Versions

1. The protocol has one number, `1`, sent in `MK-Link-Protocol` on every call. A server
   answers the versions it lists as supported, and refuses any other with
   `protocol-unsupported`, naming those it speaks in `protocols` (a list of numbers), so the
   admins learn which server needs updating. A newer MoolaKata keeps answering the older protocol for at least one release
   after it adds a new one.
2. Within a protocol version, a message may gain fields: a receiver ignores fields it doesn't
   know, and a sender never relies on a new field being understood.
3. Shared items carry their kind (section 6). An item of a kind this server doesn't know is
   kept in the linked copy but not shown, and the window notes that a newer MoolaKata on the
   other side shares something this one can't show yet.
4. Each server shows the peer's MoolaKata version (from `MK-Link-Version`, and the `version`
   of the peer's signed answers) in Settings › Linked servers, and beside it the protocol the
   peer last spoke (from its `hello` when this side joins, its calls' `MK-Link-Protocol`, and
   the `protocol` its `exchange` answers name). The peer's build is kept with its version,
   from the same call or answer (`MK-Link-Build`, `build`): a version named without a build is
   one whose build is not known, and one naming no version keeps both as they were.
5. **The copy follows the sender's release** (S11.10). Each change names the sender's release
   and schema revision (`release`, section 4.4). The receiver draws the copy, applies its
   changes and migrates it with a worker running that release, its window's pages the
   release's own (S11.10.1.1), from the entry of its repository of releases whose build id
   is the sender's (S11.10.2): one an admin uploaded, or the release's bundle on GitHub
   (S17.10.2), checked against its attestation, while its downloads are on. A sender that
   reports no build is drawn only by the uploaded build its admin chose for its link. When
   an exchange shows the peer on a release the receiver doesn't have, it fetches it at once. A
   change from a later revision than the copy's is applied after that release's worker
   migrates the copy; one from an earlier revision asks for everything. A release's bundle is
   one per architecture, MoolaKata's wheel and every dependency's, attested, so the worker
   needs nothing but GitHub. The receiver itself only checks, keeps and stages what crosses
   (section 4.4.4): the worker opens, checks and writes it, and serves the copy's window and
   files, so the two servers may run releases years apart. A release that wasn't published isn't run; until a worker can
   run, the receiver still takes every change in full into the copy's inbox, applied once
   one can, up to the inbox's cap (S11.9.5.4), and its window says what's missing
   (S12.10.6). Any published release is run however old; one
   published more than 12 months before the day the receiver checks (whatever release it
   runs) is shown with a notice asking the sender's household to update (S11.10.5). A sender
   on the receiver's own release needs no bundle: its worker runs the receiver's own code.

## 6. Shared items

Each shared item travels as its source's own release needs to draw it (S11.3.1), in the
changes of section 4.4. Its `kind` is one of the eight of S10.3, or a gift plan sent to the
linked readers it names (S7.8.5), spelled exactly as the first column has it, in every
release:

| Kind | Records (`rows`) | Worked out at the source |
|---|---|---|
| `account` | the account and its type's rows, its transactions, splits, reimbursements, transfer pairs, lots, picks, corporate actions, stated holdings, holding checks, option contracts, strategies, statement balances and reconciliations; the instruments and categories they use; its transactions' public tags; its documents' links (how many a transaction has); the closes of what it holds, has held or has options on, and its owner's typed prices for them; a wallet as its balance, transactions and holdings, never its keys or addresses; never its connection, its node wallet's name or what an import keyed it by | — |
| `person` | the person (their name, sex, birth date, the date they died, when they have, and notes), and relationships between two people both shared with the viewer | — |
| `gift-plan` | the plan, its receivers (each person's name and sex alone), givers, budgets and gifts; a gift's linked transaction as a small entry (date, amount, account or *an account not shared*); a gift's documents (their file names, notes and links) and their files (`files`), each only when the plan ticks its kind for its linked readers (Include receipts for a receipt, Include documents for any other kind), else it stays home (S11.5.1) | — |
| `portfolio` | the portfolio and which accounts it holds, by their ids (another's shared with the owner only when it crosses as an item of its own, R3.4); the closes of its benchmark, from the earliest day of its accounts | `docs`: the portfolio as its viewer reads it, naming every account it is built from (S10.3.4), with its holdings, returns and value over time of those shared with the viewer |
| `budget` | the budget, the accounts it counts by month, the transactions it leaves out, its plan lines, moves and reviews, and the categories they name with their parents; an account these rows name (one counted, what pays or feeds it, a reserve's, a card paid) by its id when it is the owner's own or crosses as an item of its own, another's shared with the owner never (its month row stays home, any other column crosses empty, R3.4); a move's transaction of an account not shared with the same people by a stand-in of the budget and the transaction (`~` and 12 hex digits); a transaction it leaves out only when its account is shared with the same people | `totals`, each for one `viewer` and keyed (S7.3.10): `month:YYYY-MM`, for every month from the first transaction of an account the budget counts (or its first line, move or start, and a year back at the latest) to this month, each account the budget counts that month by its id, with whether it is a card, its place among them by name, per category the signed total and the first day counted, what moved out and in with no category, how many are uncategorized, and an envelope budget's month-end balance and payments to a card from the budget's own accounts, and `moved`, what the month lists to sort in its order there: a transfer of an account shared with the viewer as its `transaction`, `account`, `other` (the other account, when the viewer sees it named; else empty) and `otherDeleted`, read whole from that account's own rows, and of any other account one `amount` each way; `plan`, the accounts the budget is built from (id, name and kind, S10.3.4), the categories the totals name with their parents, each year's Gifts and Giving amounts, and the projections of its savings lines the viewer may read, and `users`, the names of who made its moves; `recurring`, each recurring series as the Recurring tab lists it. No plan from history |
| `tax-book` | the book, its filers, the accounts it counts, dependents and their accounts (by their ids, S10.3.4), filings, changes, estimated payments and documents; a document's file (`files`) and file name when the share ticks its file's kind (Include receipts for a receipt, Include documents for a tax form or any other kind); otherwise the document alone, with no file name or file (S11.5.1) | `docs`: each panel; a document whose file's kind is not ticked is listed without its file name |
| `giving-plan` | the plan, its owner's organizations and the donations of its year; a donation's documents and their files (`files`), each only when the share ticks its kind, as a gift's | `docs`: the year's giving and its donations |
| `document` | a filed document (S9.10), its file (`files`) and what was read from it, with no tick; never its private tags | — |
| `projection` | — | `docs`: the projection |

Items of a kind the receiver's worker doesn't know are kept in its copy and not shown
(section 5.3).

## 7. Refusals

A refusal is JSON `{code, message}`, with HTTP 403 unless the table says otherwise, signed to
the call as section 3 says, unless the table says unsigned. A refusal whose words come from the
server's message table also carries `reason`, `values` and `parts`: the code of its words, their
values and the words in pieces (requirements S17.3.11); a receiver may ignore them. The `message` is for the caller's
log: the caller tells its admins of a refusal in its own words, by its code, and never copies the
message into an alert or an email (S13.7.9), but for `change-refused`'s: the peer's reason for
refusing a change, shown as its reason with its HTML tags (`<` and a letter, `/`, `!` or `?`,
up to the next `>`) stripped, when what is left is one printable line of up to 200 characters,
and never when it is anything else, a tag left by the stripping among them (section 4.3.5).

| Code | When |
|---|---|
| `unsigned` | the signing headers are missing or malformed |
| `clock-skew` | the call's time is more than 60 seconds off |
| `bad-signature` | the signature doesn't match the key, method, path, body, time, nonce and receiver |
| `replayed` | the nonce was seen from that key in the last two minutes |
| `not-linked` | the key has no link here, refused on the call's headers before its body is read |
| `link-<state>` | the link exists here but its state doesn't allow the call |
| `limit` | (429, with `Retry-After`) the 60 calls a minute of S13.7.5.4: signed when they are the link's, unsigned when they are an address's, refused before the call is checked; the caller tries again at its next exchange |
| `type-unsupported` | (415) the call's body isn't `application/json`, or, for a document's `deliver`, `application/octet-stream` |
| `too-large` | (413) a `join` over 16 KB, signed; unsigned, a body past the hard limit (20 MB of JSON, the largest sealed document), refused before it is read |
| `server-error` | (500) a fault in the route, logged on the answering side |
| `busy` | (429, with `Retry-After`) the answering server is making its own exchange of this link (section 4.3); the caller tries again at its next exchange, and isn't alerted |
| `locked` | (503, unsigned) the answering server is locked (S13.6); the caller tries again at its next exchange |
| `not-shared` | a file no share to that link includes |
| `file-refused` | a delivered file whose path doesn't name one file id in `file` |
| `protocol-unsupported` | (426) the call's protocol isn't one this server answers; `protocols` lists those it does (section 5) |
| `code-used` | a link code was used, expired or withdrawn |
| `already-linked` | the two servers already have a link that is neither ended nor broken (section 4.6) |
| `change-refused` | a delivered change is refused: it fails its signature check or another of its checks, or holds more than a paused link takes (section 4.3.6); `message` says why. A change the receiver's copy refused later, as it applied it, is told by `{refused: {message}}` instead (section 4.3.5) |

A `link-ended` answer to a signed call ends the link on the calling side, as `end` would: its
copy, the shares to it and its remote users go. A `not-linked` answer (a peer restored from an
older backup, say) only marks the link broken and alerts admins (S11.6). A caller takes an
unsigned `limit`, `locked` or `too-large` as the table says, and refuses any other answer that
isn't signed as `answer-unsigned`.
