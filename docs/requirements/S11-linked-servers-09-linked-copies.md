# S11.9. Linked copies

9. **Linked copies: kept apart and encrypted**. What a link brings in is someone else's
   money. A copy of it should not sit readable on this server's disk or in its backups, or be
   readable by malware on this server while nobody is using it. Its access key protects it
   at rest. Who sees what in it is decided by the owner's shares, not by the key.
   1. **The linked copy.** Each link's received shares live in one folder under the data
      directory, `links/<random name>/`, never in the main database. It holds three folders,
      each with its own rights:

      ```
      links/<random name>/        named at random, never by the link's id (schema.md §2)
        handoff/                  this server writes it; the copy's worker only reads it
          inbox/<sequence>.mkc    changes waiting to be applied, each as it came, sealed
                                  to the copy's key (S11.9.5)
          files/<file id>.mkr     files fetched (documents), each sealed as its
                                  source sealed it, checked, then moved in whole (S11.9.6),
                                  named by its id at the source
        worker/                   the worker's own: it makes, writes and removes anything
                                  in it, its database and whatever its release needs; this
                                  server never looks inside, but measures its size (S11.7.3)
          shared.db               SQLCipher: the shared items' rows in the source's own
                                  schema (S11.3.1), budgets' monthly totals, the documents
                                  worked out at the source, file records, the text read
                                  from files, thumbnails, and what has been applied; only
                                  what is shared now: an item sent whole drops the rows it
                                  held before (S11.4.1)
        server/                   this server's own, out of the worker's reach: changes
                                  set aside, and files on their way in
      ```

      The main database holds only the registry, what is needed while the copy is locked and
      what this server needs to fetch: the link, the shared items' ids, kinds, owner's display
      name and the people they name (not their names or values), the household's name and
      avatar, the copy's public key, the copy's folder name, the source's release, the sync's
      position (how far the last change taken reaches, and where a change under way carries
      on), the inbox's newest `as_of`, and each file to fetch by its id, its name, and the
      length and SHA-256 of its sealed blob and, while it has not arrived, since when, how many
      tries and why the last failed; its staged blob is named by its id, so no name is kept for
      it, and a name on disk leads to its record. This server never opens a change's sealed
      part or a file, and never checks a change's shape: the copy's worker does (S11.10.1).
      Folder names are random and a staged file's is its id, so the folder shows no names or
      payees, nor when the link was made; an id carries the time its record was made at the
      source, which a staged file's name therefore shows. A registry naming a file by an id
      that is not safe as a file's name (only letters, digits, `_` and `-`) is refused. A
      change waiting in the inbox is kept as it came, its registry and signature with its
      sealed part, the whole sealed to the copy's public key: the inbox shows only random
      names, sizes and file times.
   2. **The access key.** Each linked copy has a random 128-bit **copy key**, shown once as
      **12 words** from the BIP39 English word list (the last word carries a checksum). The
      words are the copy's **access key**.
      1. **Made by the receiving admin**, when the link's first share arrives: Settings ›
         Linked Servers › **Create Access Key**, on an active or a paused link. The server makes the copy key, shows the
         words once, and asks the admin to confirm they have saved them, typically in the
         household's password manager, where the people the shares name can reach them. The
         receiving admin is trusted with the copy: holding the words, they could open it, as
         anyone with the words could (S11.9.10).
         Pulls into the copy begin then.
      2. Separate keys are derived from the copy key with HKDF-SHA256, each under its own
         label: the **database key**, which SQLCipher uses as its raw key (`PRAGMA key =
         "x'…'"`), and the **copy's private key** (X25519), whose public half is stored in
         the main database, and which opens the copy's changes and files.
      3. The copy key is **never stored**, in any form. The server holds it only in memory
         while the copy is unlocked. There is **no master-key slot**: the master key (S15)
         cannot open a linked copy.
   3. **Unlocking.** The copy is unlocked for the whole server, not per user.
      1. When someone the copy's shares name opens its window (S12.10) while it is locked,
         the server asks them for the 12 words. It checks the checksum and that the words
         derive the copy's stored public key, then holds the copy key in memory and hands
         the database key and the copy's private key to the copy's worker (S11.10.1), which
         holds them in memory alone. Nothing about it reaches the browser.
      2. While it is unlocked, **the owner's shares alone decide who sees what** (S11.3):
         each user sees only the items that name them. Anyone named can open the window
         without the words until the copy locks again. Knowing the words without a share
         opens nothing.
      3. **Wrong words**: five in a row make that user wait 15 minutes, and the copy
         accepts at most 20 attempts an hour from all users together.
   4. **Locking.**
      1. The key is **released after it goes unused** for the time set in Settings › Linked
         servers (S11.7), one hour by default. *Used* means a read made for a person: a
         screen or export in the linked household's window. Background work, such as
         applying a pull, does not count.
      2. A sweeper task checks every minute and locks each copy past its time. Locking closes
         the copy's SQLCipher connections, which wipes SQLCipher's own copy of the key, and
         overwrites the server's copy of the key bytes, which each new connection reads, so
         none opens after the release; the copy's worker closes its connections and
         overwrites its keys the same way. Python cannot promise that no other copy lingers in
         memory until it is reclaimed, so this is a release, overwritten where possible, not a
         guaranteed erasure.
      3. It also locks at **Lock now** (in the linked household's window, and in Settings ›
         Linked Servers for admins), which anyone the copy shares with can press, and when
         the server restarts.
      4. While a copy is locked, its window asks for the words. Nothing from it appears
         anywhere else at any time (S12.10).
      5. The window's header says who unlocked it and when it will lock: *unlocked by Jane
         at 14:05 · locks after an hour unused*. Every unlock, failure and release is
         recorded (S11.8).
   5. **Staying in sync while locked.** Pulls (S11.4) never wait for an unlock.
      1. **This server receives and stages.** It checks the signature on every change and on
         every file it fetches, reads and keeps the registry alone (S11.9.1), and writes each
         change to the hand-off's `inbox/` as it came, as the next numbered file, sealed to
         the copy's public key whole. Sealing needs only the public key, so the receiving
         server never holds a change in the clear.
      2. **Files** are fetched by id, each written into this server's own folder as it
         arrives, checked against the sealed length and SHA-256 its registry names, and moved
         whole into the hand-off's `files/`, never opened. They never wait in the inbox. One
         that does not match is deleted and fetched again at the next exchange, the link
         refusing it by its name (S11.7); one the registry removes is deleted; once the last
         part of a full change is taken, every file it did not name is deleted. One whose
         blob is staged as its registry names it now is not fetched again.
      3. **The worker integrates.** As soon as the copy is unlocked and a worker can run its
         release (S11.10.4), this server tells the worker over its pipe that changes wait,
         and hands them over a change at a time, in order. The worker opens each with the
         copy's private key, checks its shape and that it follows the last one applied (the
         order is kept in the copy, written in the same transaction as the change), and
         writes it in one transaction; it opens the files a change names from their staged
         blobs, each checked against the content hash signed inside the sealed part, and
         types them from their bytes. Where a change reaches is named in its sealed part's
         associated data, so the sealed part opens only as the change its registry says. The
         copy records each change applied by its signature, so one staged again after a stop
         is taken as applied, never applied twice. Each change applied is deleted from the
         inbox; a file staged after its change is placed once the worker is told of it.

         **A change the worker cannot apply** is set aside: this server moves it, with those
         after it, into its own folder, records the worker's one-line reason on the link,
         naming the change and the item or file by name (*refusing*, alerted to admins,
         S12.11.1), tells the source at its next exchange (`change-refused`,
         `docs/link-protocol.md` §4.3.5), so its admin sees *refused by* with why, and asks
         for everything once. If what comes of that is refused too, the link stays refusing
         with the copy as last applied, and asks again only when the source runs another
         release, sends a new change after it was told, or an admin presses *Pull now*. A
         worker that stops mid-apply (a crash, its memory, its time) leaves the change
         waiting, tried again at the next exchange; after its third stop on the same change,
         that change is refused as above. A worker that cannot start or open the copy leaves
         the inbox waiting, tried again at each exchange, and refuses nothing.
      4. When the inbox reaches 1,000 changes or 500 MB, the server takes no more data for
         that link and keeps what it has: its pulls bring only what is shared and removed
         (S11.4), and the link shows *inbox full*, with what applying it needs. Once it is
         applied, the next pull carries on from the last change it received, so nothing is
         discarded or sent twice.
      5. A copy shows its sync state from the main database: *synced 5 minutes ago · 12
         changes waiting · locked*, or at the cap *synced 2 days ago · inbox full:* and each
         step still missing, the unlock first, each dropping once it is done (*inbox full:
         waiting for an unlock, and version 1.6.0 is not here: upload it, or turn on
         downloads, in Settings › Linked Servers*; for a download that failed, *inbox full:
         version 1.6.0 could not be fetched (Courier is not paired): upload it in Settings ›
         Linked Servers*; S11.10.4,
         S12.10.6), or, for an unlocked copy whose release is ready, *… · inbox full: its
         worker could not apply it*.
   6. **Encrypted files** (the copy's files and its inbox's changes) use one streaming
      format, so a 25 MB document is never held whole in memory as it crosses, is fetched or is
      kept; it is held whole only where its hash is checked before any of it is used: when
      its source seals it, and when the copy's worker shows it. A household's own documents use
      it too (S9.2), under the documents key (S15.3.2.2) in place of the copy's key.
      1. **Header**: magic and version (`MKR1`), a one-time X25519 public key, a random 32-byte
         salt, a 7-byte nonce prefix, and the chunk size (64 KiB).
      2. **Key**: HKDF-SHA256 over the X25519 exchange between the one-time key and the copy's
         key, with the salt, under a label for what the file is: `moolakata link file`,
         `moolakata link change`, or `moolakata link inbox entry` for a change as the inbox
         keeps it (S11.9.1); a household's own document, under the documents key, takes
         `moolakata receipt`, a label that stays as it is. Every file therefore has its own key. A file a source sends
         takes its one-time key, salt and nonce prefix from a sealing secret of the source's
         (derived from its link key for this alone), the copy's key, the direction, the file's
         id and the SHA-256 of its bytes, each field length-prefixed, so it is sealed the same
         way each time it is sent; its bytes are checked against that SHA-256 before any of
         them is sealed, so only the same bytes are ever sealed under the same key. A one-time
         key or copy key of low order is refused, never taken as a key.
      3. **Chunks**: each 64 KiB chunk is sealed with AES-256-GCM. Its nonce is the prefix, a
         4-byte chunk counter and a last-chunk flag, so a chunk cannot be reordered, dropped or
         cut off unnoticed. The associated data names the link, the document or change, and the
         chunk's number; a household's own document's names its file's id and the chunk's number;
         each field length-prefixed. So a file renamed or copied onto another document fails to
         open.
      4. This server keeps each file's name and the length and SHA-256 of its sealed blob,
         from the registry (S11.9.1), and checks each blob against them as it arrives; it
         never opens one. The copy's worker keeps each file's type, length and plaintext
         SHA-256 (the last two signed at the source) in the copy, and checks the hash when
         the file is shown, over the whole of it before any part is sent, so an older blob
         swapped in shows nothing.
      5. **Showing a file**: the copy's worker streams it from its blob through decryption,
         its type checked from its bytes when it was placed and again as it is shown (S9.4),
         an iPhone photo turned into JPEG; this server passes it on through its guard, which
         adds its own rules for a file (S12.10.3). **Plaintext never touches the disk**: there
         are no temporary files, and thumbnails are kept in `shared.db`.
      6. **Writing**: each file is written under a temporary name, synced to disk and renamed
         before its record is committed. A sweeper removes files that no record names, left
         behind after a crash, by the one rule every folder of files has: never while a pull
         or an apply is under way, never a file a delivered file waits in, and only once a
         file is half an hour old: a staged blob no record names, a file delivered for a
         change that never came, and one half fetched. The same sweep takes a file a stopped
         server left on its way in or out: a file the peer delivers, written as it streams
         in, and one of this server's, sealed to the peer before it is sent, once half an hour
         old. A file whose blob is gone, whatever took it, is one not arrived, fetched again
         (S11.4).
      7. This is the AES-GCM-HKDF streaming construction (the one Tink uses), built on the
         `cryptography` library. It needs no further dependency.
   7. **Who can open what.** The owner's shares decide what each user sees (S11.3), and the
      words decide whether the copy can be opened at all. A share removed at the source
      reaches the copy at its next exchange (S11.4), which then hides the item from that user,
      with no re-keying. What a user sees is bounded by this server's own records of the
      shares, never by the copy alone: the window names to the worker the items those
      records name the person for, so a copy that refuses its source still hides a share
      taken back. New words are needed only if they reach someone who could also read
      this server's disk (S11.9.10).
   8. **Lost words.** **Reset copy** (Settings › Linked Servers, admins) deletes the folder,
      its worker's with it, makes a new copy key with new words, and, once they are saved (S11.9.2.1), pulls
      everything again from the source. Nothing is lost: the linked copy is only a copy,
      and the source keeps the data. The master key has a recovery phrase because it is the
      only way into this server's own data (S15.6); a copy key does not need one.
   9. **Backups** leave linked copies out (S14.6); the host's own backup of the data
      directory carries them, encrypted under their access keys. After a restore, which sets
      them aside, the admin makes a new access key for each link, and each copy is pulled in
      full from its source.
   10. **What this protects against, and what it does not.** A stolen disk, a backup that
       leaves the house, and root reading files while the copy is locked reveal nothing of a
       linked copy beyond its size, its number of files and when changes arrived, and, in the
       main database, each file's name, unless
       they also have the words, which the receiving admin makes and holds (S11.9.2.1, S10.2).
       It does **not** protect against root, or malware running as the server, while the copy
       is unlocked: its keys are then in the server's memory and its worker's, and no design
       changes that.
       Releasing the key after an hour unused keeps that window short. Nor does it protect
       against someone with the words reading the copy's files outside the app. The source's
       owner is trusting the people they name and the household that keeps the words.
   11. **The engine**: SQLCipher through the `sqlcipher3` wheel, which bundles SQLCipher,
       opened by the copy's worker alone (S11.10.1). The copy's schema is the source's, at
       the revision its last change was read at: a change from a later revision is applied by
       that release's worker once its open has migrated the copy with the release's own
       revisions (as Alembic does for the main database, S14.1), and one from an earlier
       revision than the copy's asks for everything.
