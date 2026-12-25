# S11.9. Linked copies

9. **Linked copies: kept apart and encrypted**. What a link brings in is someone else's
   money. A copy of it should not sit readable on this server's disk or in its backups, or be
   readable by malware on this server while nobody is using it. Its access key protects it
   at rest. Who sees what in it is decided by the owner's shares, not by the key.
   1. **The linked copy.** Each link's received shares live in one folder under the data
      directory, `links/<random name>/`, never in the main database:

      ```
      links/<random name>/        named at random, never by the link's id (schema.md §2)
        database/shared.db        SQLCipher: the shared items' rows in the source's own
                                  schema (S11.3.1), budgets' monthly totals, the documents
                                  worked out at the source, receipt records, the text read
                                  from receipts, thumbnails, and what has been applied;
                                  only what is shared now: an item sent whole drops the
                                  rows it held before (S11.4.1)
        receipts/<random-id>.mkr  one encrypted file per receipt (S11.9.6)
        inbox/<sequence>.mks      sealed changes waiting to be applied (S11.9.5)
      ```

      The main database holds only what is needed while the copy is locked: the link, the
      shared items' ids, kinds, owner's display name and the people they name (not their
      names or values), the household's name and avatar, the copy's public key, the copy's
      folder name, the source's release and schema revision, the inbox's length and
      newest `as_of`, and each receipt's file name, type, length and hash, from which this
      server serves it (S11.9.6.4). File and folder names are
      random, so the folder shows no names, payees or dates, and not even when the link was
      made. A change waiting in the inbox is kept as it came, sealed, beside what is needed to
      check and apply it (its registry, which the source's signature covers with it, and the
      random names its receipts were kept under), sealed to the copy's public key too: the
      inbox shows only random names, sizes and file times.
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
         the main database.
      3. The copy key is **never stored**, in any form. The server holds it only in memory
         while the copy is unlocked. There is **no master-key slot**: the master key (S15)
         cannot open a linked copy.
   3. **Unlocking.** The copy is unlocked for the whole server, not per user.
      1. When someone the copy's shares name opens its window (S12.10) while it is locked,
         the server asks them for the 12 words. It checks the checksum and that the words
         derive the copy's stored public key, then holds the copy key in memory and hands
         the database key to the copy's worker (S11.10.1), which holds it in memory alone.
         Nothing about it reaches the browser.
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
         overwrites its key the same way. Python cannot promise that no other copy lingers in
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
      1. Each change arrives **sealed** by the source to the copy's public key (S11.4) and is
         written to `inbox/` as it came, as the next numbered file. Sealing needs only the
         public key, so the receiving server never holds a change in the clear.
      2. Receipts arrive sealed the same way and are written straight into `receipts/`. They
         never wait in the inbox; one that arrives after its change (S11.4) reaches the copy
         once that is applied and the copy open to its worker. One whose record in the copy
         already holds its file counts as arrived, and isn't asked for again.
      3. The inbox is **applied** in order, in one transaction, as soon as the copy is
         unlocked and a worker can run its release (S11.10.4): this server checks each
         change's signature, opens it with the copy's key, which never leaves it, checks its
         order and types its receipts; the worker writes it into the copy in its release's
         schema and records it applied (S11.10.1). Where it starts is in its registry, which
         the signature covers and which waits beside it sealed to the copy's key (S11.9.1),
         and must be where the last one applied reached (S11.4); where it reaches is named in
         its sealed part's associated data, so the sealed part opens only as the change the
         registry says. An older change put back is therefore refused; a change that fails
         (its signature, its sequence or its shape, or as the worker writes it) is set aside
         and reported, and the copy asks the source for everything; a worker that can't start
         or open the copy leaves the inbox waiting, tried again at each exchange. Applied
         files are deleted. While both hold, new pulls are applied as they arrive.
      4. When the inbox reaches 1,000 changes or 500 MB, the server takes no more data for
         that link and keeps what it has: its pulls bring only what is shared and removed
         (S11.4), and the link shows *inbox full*, with what applying it needs. Once it is
         applied, the next pull carries on from the last change it received, so nothing is
         discarded or sent twice.
      5. A copy shows its sync state from the main database: *synced 5 minutes ago · 12
         changes waiting · locked*, or at the cap *synced 2 days ago · waiting for an unlock*,
         *… · inbox full:* and what's missing for its release (S11.10.4, S12.10.6), or, for an
         unlocked copy whose release is ready, *… · inbox full: its worker couldn't apply it*.
   6. **Encrypted files** (receipts and inbox changes) use one streaming format, so a 25 MB
      receipt is never held whole in memory. A household's own receipts use it too (S9.2),
      under the receipts key (S15.3.2.2) in place of the copy's key.
      1. **Header**: magic and version (`MKR1`), a one-time X25519 public key, a random 32-byte
         salt, a 7-byte nonce prefix, and the chunk size (64 KiB).
      2. **Key**: HKDF-SHA256 over the X25519 exchange between the one-time key and the copy's
         key, with the salt, under a label for what the file is: `moolakata link receipt`,
         `moolakata link change`, or `moolakata link inbox entry` for what a locked copy's
         inbox keeps beside a change (S11.9.1); a household's own receipt, under the receipts
         key, takes `moolakata receipt`. Every file therefore has its own key.
      3. **Chunks**: each 64 KiB chunk is sealed with AES-256-GCM. Its nonce is the prefix, a
         4-byte chunk counter and a last-chunk flag, so a chunk cannot be reordered, dropped or
         cut off unnoticed. The associated data names the link, the receipt or change, and the
         chunk's number; a household's own receipt's names its file's id and the chunk's
         number. So a file renamed or copied onto another receipt fails to open.
      4. This server keeps each receipt's file name, type, length and plaintext SHA-256 (the
         last two signed at the source) in its main database (S11.9.1), and serves it from
         them, never reading the copy. The hash is checked as the file is shown, before its
         last part is sent, so an older copy swapped in is caught.
      5. **Showing a receipt** streams it through decryption into the response, with the type
         checked from its bytes when it arrived (S9.4) and the headers of S13.7.7, as a local
         receipt is. **Plaintext never touches the disk**: there are no temporary files, and
         thumbnails are kept in `shared.db`.
      6. **Writing**: each file is written under a temporary name, synced to disk and renamed
         before its row is committed. A sweeper removes files that no row names, left behind
         after a crash, by the one rule every receipts folder has: never while a pull or an
         apply is under way or changes wait (their receipts are named only in what they hold,
         or in the inbox, until their rows are written), never a file a delivered or a late
         receipt waits in, and only once a file is half an hour old. The same sweep takes a file a
         stopped server left on its way in or out: a receipt the peer delivers, written as it
         streams in, and one of this server's, sealed to the peer before it is sent, once half
         an hour old. A change whose receipt's file is gone by the time it is applied, whatever
         took it, keeps that receipt as not arrived, asked for again (S11.4).
      7. This is the AES-GCM-HKDF streaming construction (the one Tink uses), built on the
         `cryptography` library. It needs no further dependency.
   7. **Who can open what.** The owner's shares decide what each user sees (S11.3), and the
      words decide whether the copy can be opened at all. A share removed at the source
      reaches the copy at its next exchange (S11.4), which then hides the item from that user,
      with no re-keying. New words are needed only if they reach someone who could also read
      this server's disk (S11.9.10).
   8. **Lost words.** **Reset copy** (Settings › Linked Servers, admins) deletes the folder,
      makes a new copy key with new words, and, once they are saved (S11.9.2.1), pulls
      everything again from the source. Nothing is lost: the linked copy is only a copy,
      and the source keeps the data. The master key has a recovery phrase because it is the
      only way into this server's own data (S15.6); a copy key does not need one.
   9. **Backups** leave linked copies out (S14.6); the host's own backup of the data
      directory carries them, encrypted under their access keys. After a restore, which sets
      them aside, the admin makes a new access key for each link, and each copy is pulled in
      full from its source.
   10. **What this protects against, and what it does not.** A stolen disk, a backup that
       leaves the house, and root reading files while the copy is locked reveal nothing of a
       linked copy beyond its size, its number of receipts and when changes arrived, unless
       they also have the words, which the receiving admin makes and holds (S11.9.2.1, S10.2).
       It does **not** protect against root, or malware running as the server, while the copy
       is unlocked: the key is then in the server's memory, and no design changes that.
       Releasing the key after an hour unused keeps that window short. Nor does it protect
       against someone with the words reading the copy's files outside the app. The source's
       owner is trusting the people they name and the household that keeps the words.
   11. **The engine**: SQLCipher through the `sqlcipher3` wheel, which bundles SQLCipher,
       opened by the copy's worker alone (S11.10.1). The copy's schema is the source's, at
       the revision its last change was read at: a change from a later revision is applied by
       that release's worker once its open has migrated the copy with the release's own
       revisions (as Alembic does for the main database, S14.1), and one from an earlier
       revision than the copy's asks for everything.
