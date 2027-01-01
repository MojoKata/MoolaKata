# Running MoolaKata

How to install, upgrade, watch, back up and restore a MoolaKata server. The requirements say
what the server does (S13 architecture, S14 storage, S15 the master key, S17.8 packaging);
this page says what to do. Commands are run from the folder holding `compose.yaml`.

## 1. What runs where

The server is one container, from one image (`moolakata:<version>`), as an unprivileged user
(uid 10001), listening on port 37373. MoolaKata Courier runs beside it in the same compose
project, from an image of its own (§9), and the connector where it is used (§8). The server
needs three things from the host, and one thing from a person:

| On the host     | In the container          | Holds                                          |
|-----------------|---------------------------|------------------------------------------------|
| `data/`         | `/var/lib/moolakata`      | the database, its keyring, documents, linked copies and the releases that draw them (§1.2), copies made before upgrades |
| `backups/`      | `/var/backups/moolakata`  | the daily backups                               |
| `moolakata.toml`| `/etc/moolakata.toml` (read only) | the configuration; never a secret       |

The master key is the **recovery phrase**, and it is never stored: a new server's page
welcomes its first admin and shows the phrase once, and after that the server starts locked
after every start (a restart, an upgrade, a reboot) until someone enters the phrase, on the
locked screen in a browser or with `docker compose exec moolakata moolakata keys unlock`
(S15.4). Nothing on the host holds a key, so the host can be snapshotted and backed up whole.

`install/compose.yaml` runs it behind the household's reverse proxy (`proxy` mode);
`install/proxy/` has Caddy, nginx and haproxy examples. `install/compose.tls.yaml` runs its
own HTTPS (`tls` mode): with a certificate given in `[tls]`, for real use, or with none, a
self-signed one it makes, for trying it on a local network. That one is kept unencrypted in
the data directory, so anyone with a copy of the directory could pose as the server; a given
certificate is kept outside it. A given certificate is read at start: a renewed one takes
effect at the next, which starts locked (§2 step 5). The self-signed one is signed again, with
the same key, within 30 days of its end, while the server runs. Each release
has these files attached as they are at its tag
(`https://github.com/MojoKata/MoolaKata/releases/download/v<version>/<file>`).

### 1.1 Exposing only `/link/`

A linked server (S11) reaches this one at its own address under `/link/`; there is no
separate port. To let a linked household in without exposing the app, have the reverse proxy
pass only that path from the outside, for example with Caddy:

```
money.example.org {
    @link path /link/*
    handle @link {
        reverse_proxy moolakata:37373
    }
    respond 404
}
```

The app itself (`/ui`) stays reachable only on the household's own network or overlay.

### 1.2 The releases that draw linked copies

A linked copy is drawn by a sandboxed worker of the release its source runs (S11.10), installed
from that release's **bundle**, one per architecture among the release's files on GitHub
(`moolakata-<version>-<arch>.bundle.tar`, its attestation beside it as `.sigstore.json`). The
server keeps them in `data/releases/`, listed in the Releases grid of Settings › Linked Servers:

- **Downloaded through Courier** while **Download the releases linked servers need** is on
  (Settings › Linked Servers, on by default): a source's release is fetched once a copy needs
  it, and checked against its attestation before it is installed.
- **Uploaded** with **Upload Release…** on the Releases grid, for a server with no Courier or
  with downloads off: both files of the release, from an admin's browser, checked the same way.
  A build with no attestation (a `-dev` build, say) is uploaded only knowingly, with the
  password again (S11.10.2.3).

An entry stays until an admin removes it there; one that no copy draws any more raises an alert.
A copy whose release is missing keeps pulling, and its sync state says what to supply.

## 2. Installing

1. **Get the image.** Each release is published as `ghcr.io/mojokata/moolakata:<version>`
   (and `ghcr.io/mojokata/moolakata-connector` and `ghcr.io/mojokata/moolakata-courier`), one
   tag for amd64 and arm64 (S17.8.2), which the compose files name: Docker pulls it the first
   time a command needs it. The same images, with the same digests, are on Docker Hub as
   `mojokata/moolakata`, `mojokata/moolakata-connector` and `mojokata/moolakata-courier`, and
   either registry works in the `image:` lines.
   `gh attestation verify` checks that the image is the one the release workflow built from
   the release's tag ([`DEPLOY.md`](DEPLOY.md) §2 has the command). To build it yourself
   instead, from a checkout of the release's tag, or to carry it to a host with no internet
   access:

   ```sh
   git checkout v0.2.0                                                            # the release's source
   docker buildx build -f web/install/Dockerfile -t ghcr.io/mojokata/moolakata:0.2.0 --load .
   docker save ghcr.io/mojokata/moolakata:0.2.0 | gzip > moolakata-0.2.0.tar.gz   # on the build machine
   docker load < moolakata-0.2.0.tar.gz                                           # on the server
   ```

   `web/install/smoke.sh [linux/arm64]` builds the three images for a platform and runs them
   once, as a release's gate does (S17.8.1): a refused start, the welcome's key and first
   admin, a locked restart and its unlock, health, a sign-in, a document read, Courier's
   pairing and the server's unlocks of it, the connector's vault and unlock, and clean stops. Another
   platform than the machine's own runs under QEMU (`docker run --privileged --rm
   tonistiigi/binfmt --install arm64`, once).
2. **Make the folders**, owned by the container's user:

   ```sh
   mkdir -p data backups && sudo chown 10001:10001 data backups
   ```

   Keep `backups/` inside what the host backs up, beside `data/` (S14.6): a backup here is the
   database only, and the host's own backup of both is what keeps the documents. A further copy
   off the host is welcome, as long as the phrase never goes with it.
3. **Start it**: `docker compose up -d`, then point the reverse proxy at it and set
   `trusted_proxies` in `moolakata.toml` to the proxy's own address, never a whole range
   (S13.3): anything else in the range could pose as the proxy, so a range refuses the start. The listener speaks plain HTTP
   in `proxy` mode, so the compose file publishes it on the host's loopback only. A proxy in
   the same compose project (`proxy/` is written that way) reaches `moolakata:37373` by name
   and has an address of its own to trust, which is the setup to prefer: the compose file fixes
   the project's range at `172.30.37.0/24` and gives its commented-out proxy `172.30.37.10`,
   the address the example `moolakata.toml` trusts. A proxy on the host reaches
   `127.0.0.1:37373` from the bridge's gateway, `172.30.37.1`, as every other process on the
   host does. The compose file gives the container the host's time zone (`/etc/localtime` and
   `TZ`), which backups follow, and each user's daily summary while their time zone is **Auto**
   (S14.9); a user who sets their own gets it in theirs (S12.11.5).
4. **Open it: the welcome.** With no keyring, the server starts uninitialized and its page
   welcomes the first admin (S15.4.4): **Show my recovery phrase** shows the 12 words once,
   three typed back make the key, and **Set up the admin account** makes `admin`, signed in at
   once (S10.1.2). The phrase is the key: nothing of it is written, and nothing shows it again.
   Store it as S15.6 says: two copies in two places, one offline, never with the backups.
   Whoever reaches a new server first can finish its welcome; one that asks for words nobody
   wrote down is stopped, its `data/` and `backups/` emptied, everything in them and not only
   the keyring (a new key can't open the database left behind, nor the backups), and
   started again. The welcome is the only way to make the key: no
   command shows a phrase, since Docker's log keeps what a container's terminal shows.
5. **Unlock it after every start**: it starts locked. Open the app and enter the phrase on the
   locked screen, or run `docker compose exec moolakata moolakata keys unlock` and type it
   there.

### 2.1 On Proxmox

- **In a VM**: [`DEPLOY.md`](DEPLOY.md) §3 makes a fresh Debian VM on Proxmox VE with Docker
  and runs a test server on it in `tls` mode; for real use, the same VM runs §2's steps, with
  `compose.yaml` behind your reverse proxy, or `compose.tls.yaml` given a certificate (§1). Give
  the VM 4 GB of memory, as `DEPLOY.md` §1 says: the server stays under 1 GB and the reader of
  documents and statements may hold 1.5 GB more (S9); 2 GB with both turned off (Settings › Documents,
  Settings › Imports).
- **In an LXC container** (*not yet tried on a real host*): turn on **nesting** (Options ›
  Features), install Docker inside, then as above.
- Proxmox's own backups of the VM or container can include everything: no key is on the
  disk, and nothing in them opens without the phrase.

### 2.2 On TrueNAS

[`DEPLOY.md`](DEPLOY.md) §4 installs it on TrueNAS Community Edition manually, step by step,
with nothing typed in a shell: three datasets, for data, backups and Courier; a **custom app**
from **Install via YAML** (`install/compose.truenas.yaml`), with the datasets as host paths,
one-time `permissions` and `courier-permissions` steps that give them to uid 10001 and to
Courier's uid 10003, and the configuration in
`MOOLAKATA_CONFIG` (the same TOML as `moolakata.toml`, which the server reads when no file is
named with `--config`); and the welcome, which makes the key and the admin.

That install is a test server: it serves the self-signed certificate it makes (§1). A server
the household relies on is given a certificate:

- **From TrueNAS's catalog**, once MoolaKata is listed there (requirements S17.8.3.1), choose
  one from **System › Certificates** in the app's form. TrueNAS restarts the app when it renews
  it.
- **Until then**, put the certificate's files (`fullchain.pem` and `privkey.pem`) in a dataset
  that is **not** replicated with the data, such as `tank/certs/moolakata`, readable by uid
  10001; uncomment the volume marked *given* in `compose.truenas.yaml`, and add under `[tls]` in
  `MOOLAKATA_CONFIG`:

  ```toml
  cert = "/etc/moolakata/tls/fullchain.pem"
  key = "/etc/moolakata/tls/privkey.pem"
  ```

  When the certificate is renewed, copy the new files in and restart the app.

Either way the server starts locked after the restart (§2 step 5). Settings › Network shows
which certificate it serves.
The datasets go into snapshot and replication tasks as they are: nothing in them opens
without the phrase. Unlock after each start (§2 step 5).

### 2.3 On ZFS, with snapshots and replication

- Snapshot and replicate the datasets holding `data/` and `backups/` as you do the rest of
  the host: nothing in them opens without the phrase, and a raw send of an encrypted dataset
  opens only with the dataset's own key as well. Keep the phrase out of them.
- Every snapshot and replica is a **copy** (S15.8): it opens with the phrase of its day for
  as long as it exists, and MoolaKata cannot see or prune it. After a rotation or a leak,
  the snapshots made before are yours to destroy, on both ends of the replication.
- The live database file in a snapshot is crash-consistent at best; the verified copy in
  `backups/` from the same day is the one to restore from.

## 3. Upgrading

1. **Read the release's notes** on the
   [releases page](https://github.com/MojoKata/MoolaKata/releases). A major release opens
   with **Before you upgrade**, which says what the upgrade needs from you. Do that first.
2. **Change the tags** in `compose.yaml` to the new version, on the `moolakata`, `courier` and
   `connector` services' `image:` lines: Courier and the connector take the server's version.
   The key commands run through the `moolakata` service, so they follow it. Then pull the new
   images and restart:

   ```sh
   docker compose pull
   docker compose up -d
   ```

   On TrueNAS, change the tags in each app's YAML instead ([`DEPLOY.md`](DEPLOY.md) §6). A
   host with no internet access loads the new images first (`docker load`, §2 step 1).
3. At the unlock the server copies the database into `data/pre-upgrade/` and checks the copy,
   then migrates it one revision at a time. The three newest copies are kept.
4. Unlock it (§2 step 5), and the connector on its page (§8 step 4); the server unlocks
   Courier itself (§9 step 2). Then watch the server come up: `/healthz` answers `ok` once it
   serves.

**Going back** to the earlier release: stop it, set the old tag again, and restore the copy
made before the upgrade (`ls data/pre-upgrade/`) with `docker compose run --rm moolakata db
restore /var/lib/moolakata/pre-upgrade/<copy>`, as §6.1 restores a backup (or the last
backup, §6). An
older release refuses a database that a newer one has migrated: it starts, and refuses the
unlock with a `refusing to unlock (server-cannot-unlock):` line, staying locked (§5.1).

## 4. Backups

- **The host backs up the files.** MoolaKata's own backup never copies the document files,
  the linked copies or anything else in `data/`: your backup of the host does (snapshots,
  replication, any backup tool), and `data/` is safe to back up whole, since nothing in it
  opens without the phrase. Put `backups/` inside what the host backs up too.
- **Every day** at the time in Settings › Backups, the server writes a coherent, verified
  copy of the database with its keyring into `backups/moolakata-<date>-<time>/`, with a
  `manifest.json` of each file's size and hash, so the host's backup holds a consistent
  database beside the live one it also picks up. **Backup pruning** keeps the number of
  copies set there (14 by default) and removes older ones. No backup runs while a
  re-encryption does; each waits for the other.
- **Now**: Settings › Backups › **Backup Now**, or `docker compose exec moolakata moolakata db
  backup` on the host, which asks the running server; with the server stopped, `docker compose
  run --rm moolakata db backup`, with the phrase.
- A backup opens only with the phrase of its day; each carries its own keyring, and a rotation
  re-encrypts them (§7).
- A backup that fails raises an alert for admins (and an email, for those who chose it).

## 5. Watching it

- **Clocks**: keep the host's clock with NTP (as the connector's host and every linked
  household do): signed calls between servers and from the connector are refused when the
  clocks differ by more than a minute, and two-step codes drift with them.
- **Health**: the image checks itself every 30 seconds (`moolakata health`, which asks
  `/healthz`): it is healthy whenever the server answers, ready, locked or uninitialized, so
  `docker compose ps` (and an orchestrator waiting for healthy containers) shows `healthy`
  while the server waits for its phrase, and `unhealthy` only when nothing answers (S13.6).
  Whether it is ready is `/healthz`'s own answer. From outside,
  point an uptime monitor (Uptime Kuma, for example) at `https://<your address>/healthz`: it
  answers `{"status": "ok"}` once the server is unlocked and ready, 503 with
  `"re-encrypting"` while a re-encryption runs at the unlock, 503 with `"starting"` between
  the unlock and readiness, for a few seconds, 503 with `"locked"` while it
  waits for the phrase, which is how anyone learns that a reboot happened and the phrase is
  needed, and 503 with `"uninitialized"` on a new server, until its welcome makes the key.
  It answers anyone, so it names no release: the version is in Settings and the log.
- **Alerts**: problems that need someone show in Alerts for admins, and are emailed to those
  who chose it: a failed backup, a price source, email, the bitcoin node or a linked server
  failing for longer than Settings › Alerts allows, Courier or the connector locked or not
  heard from for 15 minutes (§8, §9), a release no linked copy draws any more (§1.2), and a
  recovery phrase not confirmed.
- **Logs**: one line per event on the container's output, `docker compose logs -f moolakata`.
  They never hold amounts, names of accounts or payees, secrets or passwords. The example
  compose files keep five files of 10 MB each.
- **Space**: Settings › Storage shows the size of the database and the documents, and what
  could be removed by file pruning (S14.10).

### 5.1 When it won't start

A problem only you can fix stops the start with one line beginning `refusing to start:`
and exit code 78. The compose file tries again with Docker's back-off, which reaches once a
minute, so `docker compose ps` shows it `Restarting` until the cause is fixed or it is stopped
(`docker compose stop moolakata`). `docker compose logs moolakata` shows the line. The usual
causes:

| The line says                         | Do                                                      |
|---------------------------------------|---------------------------------------------------------|
| the keyring can't be read              | restore it with a backup (§6); a new server has no keyring at all, and starts uninitialized |
| the database has no keyring beside it  | restore a backup, which brings its keyring (§6); a new server whose welcome someone else finished is emptied instead (§2 step 4) |
| the config file has a problem, or a key it doesn't know | fix `moolakata.toml` as the line says |
| the data directory is in use          | another server, or a host command, is using the same `data/`: stop it |

A server that started but stays locked after the phrase was entered says why in its log
(`refusing to unlock (server-cannot-unlock):`): a database from a newer release (run that
release or a later one,
or restore a backup made by this one), or a keyring the phrase doesn't open (the wrong
phrase, or the keyring from another server: the line names its fingerprint).

## 6. Restoring

### 6.1 A backup onto the same server

1. Choose the backup: `ls backups/`. Check it first:
   `docker compose run --rm moolakata db verify-backup /var/backups/moolakata/<backup>`,
   which asks for the phrase and says when the backup was made, by its manifest; it refuses a
   backup whose name says another time.
2. Stop the server: `docker compose stop moolakata`.
3. Restore it: `docker compose run --rm moolakata db restore /var/backups/moolakata/<backup>`,
   with the phrase. It checks the backup again, refuses one from a newer release, and moves
   what it replaces (the database, its keyring and the linked copies) into
   `data/before-restore-<time>/` rather than deleting it. The document files stay where they
   are; when a re-encryption came after the backup, the restore re-wraps them to the backup's
   key, asking for the replaced keyring's phrase if it is another. A backup made under an
   earlier phrase restores under that phrase: the restore names it and asks first. Settings ›
   Storage then counts any file the restored database no longer names, with Remove.
4. Start and unlock: `docker compose up -d`, then §2 step 5. The server opens the restored
   database, migrates it if it came from an earlier release, and reports anything it can't
   open. Linked households pull their copies again in full. A backup older than the
   connector's pairing ends it: the restored server knows neither the pairing nor its
   Connections, so the connector forgets them and deletes their credentials at its next
   report; pair it again (§8 step 5), and each owner makes their Connections and enters their
   sign-ins again.
5. Once you're satisfied, remove `data/before-restore-<time>/`.

### 6.2 Onto a new host

1. Install the image and make the folders as in §2, but don't start it: a server started on
   an empty `data/` would welcome a new admin and make a new key, and the backup brings its own
   keyring, under its phrase.
2. Put `data/documents/` back from the host's own backup, taken as near the backup's time as it
   has: a backup here holds no documents (§4).
3. Copy the backup folder into the new `backups/`, then restore, start and unlock as in §6.1,
   steps 3 and 4. The restore checks the phrase opens the backup before it changes anything.

### 6.3 Drills

- **Monthly**: `docker compose run --rm moolakata db verify-backup`, with the phrase. It
  checks the newest backup's hashes, when it was made and that it opens, and changes nothing.
- **Yearly**: rehearse §6.2 into a throwaway folder on another machine or a scratch VM, with
  the phrase from its offline copy. That proves the backups, the phrase and these steps
  together. In the same sitting, check the phrase's copies are readable and check each with
  **Verify key** in Settings › Key storage (or `docker compose run --rm moolakata keys verify`,
  S15.6.5). Every unlock after a restart is a check as well.

## 7. Keys

- **Unlock after a start**: `docker compose exec moolakata moolakata keys unlock`, which hands
  the phrase to the server over its socket, or the locked screen in a browser. Nothing shows
  the phrase again: it is never stored.
- **Check a copy of the phrase**: **Verify key** in Settings › Key storage, or `docker compose
  run --rm moolakata keys verify`.
- **Rotate the master key** (S15.7.1): Settings › Key storage › **Rotate**. A rotation brings a
  new data key as well, so the data is re-encrypted. It asks for your password and the current
  phrase, lists every copy on the host (backups, pre-upgrade copies, before-restore folders)
  with **re-encrypt** (the default), **delete** or **leave** for each, shows the new phrase and
  asks three words back. MoolaKata then restarts itself, locked: unlock it with the new phrase
  and the re-encryption runs first, a few minutes, its progress on the locked screen. Store the
  new phrase before anything else. Settings › Key storage then says which copies, if any, still
  need the previous phrase; the host's snapshots and backups made before the rotation always
  do, until you destroy them. When nothing needs it, **Forget** it there and destroy its
  copies.
- **A lost phrase, the server still running** (S15.5.2): rotate before it ever restarts, with a
  break-glass code in place of the phrase. `docker compose exec moolakata moolakata keys
  break-glass` prints one; type it into **Rotate** within 15 minutes. It works once, and every
  admin is alerted that one was asked for.
- **Re-encrypt the data** (S15.7.2), the phrase unchanged: Settings › Key storage ›
  **Re-encrypt now**. MoolaKata restarts; unlock it and the re-encryption runs before the
  server serves, with its progress on the locked screen. Or, with the server stopped,
  `docker compose run --rm moolakata keys reencrypt`. For when the data key may have been read:
  a memory dump, or a debugging session on the live server. A leaked phrase calls for a
  rotation (below).
- **The maintenance shell**: `docker compose exec moolakata moolakata db shell`, beside the
  running server. Run with `docker compose run` instead (a server that won't start), it asks
  first: Docker's log keeps what it shows there.

### 7.1 When the key or phrase may have leaked

A leaked phrase is a leaked copy (S15.8): whoever has the phrase and any backup or copy of
`data/` made under it has everything in that copy, for ever. In this order:

1. Revoke and reissue every secret at its source: price-source keys, the bitcoin node's
   password, the SMTP password; unpair the connector and pair it again (§8).
2. Settings › Key storage › **Rotate**, store the new phrase in two places, then unlock with
   it after the restart, so its re-encryption runs. The leaked phrase no longer unlocks the
   server, and copies made from then on don't open with it.
3. Delete every backup and copy made before step 2, wherever it is: `backups/` (prune by hand:
   `rm -r backups/moolakata-<date>-*` for the old ones), the NAS or bucket, snapshots and VM
   images, `data/pre-upgrade/` and `data/before-restore-*/`. A copy you cannot delete is one
   the finder can read.
4. Then destroy the old phrase's sheet and password-manager entry.

## 8. The MoolaKata Connector

The connector (S18) keeps accounts current from their institutions, holding their credentials
where MoolaKata can't. It is the `connector` service in `compose.yaml`, from the
`moolakata-connector` image of the same version (`connector/Dockerfile`, built from the
repository's root), with a volume of its own, `connector-data`, that MoolaKata never mounts: the
vault (`vault.db`, a SQLCipher database that opens only with its words, and its fingerprint,
`vault.id`), the pairing (`pairing.json`) and its page's certificate (`tls/`). It
calls out, to MoolaKata and to each driver's institution, and publishes one port, **37374**: its
own page, where its vault is made, its words given and its pairing done (S18.11). On TrueNAS it
is an app of its own (DEPLOY.md §8.2).

1. **Its image** is published beside MoolaKata's, as
   `ghcr.io/mojokata/moolakata-connector:<version>`, and pulled by the steps below; or build it
   (`docker buildx build -f connector/Dockerfile -t ghcr.io/mojokata/moolakata-connector:0.2.0
   --load .`, from the repository's root) and carry it over as in §2.
2. **Start it and make its vault**: set `MOOLAKATA_CONNECTOR_NAMES` in `compose.yaml` to the
   addresses browsers use for its page (its certificate names them, and MoolaKata links to the
   first), `docker compose up -d connector`, and open `https://<address>:37374`. Its welcome
   shows **12 words**: save them in the household's password manager, type three back, and the
   vault is made, unlocked. They open the connector's vault, and nothing else can. On a
   terminal instead, before the first start: `docker compose run --rm connector init`, which
   shows the words on the terminal only.
3. **Its page for anyone on the network** shows whether it is locked, what it is paired with,
   its last report and how many Connections work, never a name, an account or a credential;
   every action there asks for the words, and wrong ones are logged with their address. A
   certificate of your own instead of its self-signed one: `MOOLAKATA_CONNECTOR_TLS_CERT` and
   `MOOLAKATA_CONNECTOR_TLS_KEY`, mounted read only.
4. **Unlock it after every start** (a restart, an update, the host's reboot): **Unlock** on its
   page with the 12 words, or `docker compose exec connector moolakata-connector unlock`. They
   are never stored. MoolaKata alerts admins while it is locked. Words that are a valid phrase
   but not this vault's are refused by its fingerprint; when the words are its own and it
   answers that its file is damaged or changed, `vault.db` is no longer as the connector wrote
   it, and nothing in it can be read: reset it (step 11).
5. **Pair it**: in MoolaKata, Settings › Connector › Pair… shows a code; paste it into **Pair**
   on the connector's page with the words (or run `docker compose exec connector
   moolakata-connector pair <code>` with the vault unlocked) and compare the fingerprints both
   sides show. If they match, **Confirm** in Settings › Connector: until then
   the connector gets no sign-in and posts no file. If they differ, someone else answered the
   code: Unpair. Pairing makes the connector's keys and files the private halves of its action
   and sealing keys in the vault, so `pair` is refused while the vault is locked. The connector
   reaches MoolaKata at the address in the code: Settings › Connector's **The connector reaches
   this server at**, or, when it is empty, the public URL; never the link address. That address
   must resolve from inside the container: on one host, the compose service name or the host's LAN address,
   not `localhost`. It verifies MoolaKata's certificate: a public one, or one of MoolaKata's
   own whose fingerprint the code carries.
6. **Banks with nothing to fetch from** (UMB, say) have no driver: download their statements
   and exports and upload them to the account as usual (S1.3).
7. **Credentials typed on the host** (the stricter way, S18.7.2): `docker compose exec
   connector moolakata-connector connect <connection id>`, which shows the host the credentials
   will go to and asks you to confirm it, then asks for each field without echo and files them
   in the vault.
8. **Watching it**: `docker compose exec connector moolakata-connector status` says whether
   it is paired and locked, when it last reported, and each Connection's state; MoolaKata's
   Settings › Connector shows the same from its reports, and alerts when the connector is
   locked or silent for 15 minutes.
9. **On another machine** instead (a laptop): run the same image there with its own
   `connector-data` volume, reaching MoolaKata's address, and add where it calls from to
   Settings › Network › Allowed to connect; nothing else changes.
10. **Unpair**: Settings › Connector › Unpair in MoolaKata, or **Unpair** on the connector's
    page (or `moolakata-connector unpair` on the host); either way the connector deletes the
    credentials it held for that server, at its next report after an Unpair in MoolaKata. A
    locked connector deletes them at its next unlock; `unpair` on its host asks for the words
    to do it at once.
11. **Lost words**: `docker compose exec connector moolakata-connector reset` makes a new vault
    and new words and unpairs, telling MoolaKata (when it says MoolaKata could not be told,
    Unpair there); pair again (step 5), and every Connection's credentials are entered again. **Reset** on its page does the same with the words still known, when some
    may have been seen. A new connector whose page asks for words nobody wrote down (someone
    else finished its welcome first): stop it, empty its volume, start it again.
12. **Its logs** say what it did and what failed, never a credential, an amount or an account
    number beyond its last four digits: `docker compose logs -f connector`.
13. **A lost host or volume** (a stolen laptop, a disk sold with the volume on it): Unpair in
    MoolaKata at once. The copy holds the status key, so until then whoever has it can report
    that the connector is locked, and nothing more; the vault stays closed without the words,
    so no action key, no sign-in and no sealed credential, before or after, opens for them. Then make a fresh vault
    on the new host (its page's welcome), pair again, and have each owner enter their sign-ins again.
14. **A Connection that says *the server address changed***: its OFX server address was edited
    after the sign-in was filed. The connector sends nothing to the new address until the owner
    enters the sign-in again under Profile › Connections, which seals it with the new address
    and binds it there.

## 9. MoolaKata Courier

Courier (S19) makes MoolaKata's calls to the internet and keeps the credentials they need in a
store of its own. It is the `courier` service, from the `moolakata-courier` image of the same
version, built from `courier/` and the message file (`messages/`), with a volume of its own,
`courier-data`, mounted at
`/var/lib/moolakata-courier`, that MoolaKata never mounts. It publishes no port: it listens on
**37376** on the `courier` network, which only MoolaKata joins with it, and MoolaKata calls it
there; Courier never calls MoolaKata. `docs/DEPLOY.md` §9 sets it up; its commands run in its
container (on TrueNAS, the `courier` container's **Shell**), each reaching the running Courier
over its socket, `/run/moolakata-courier/sock`.

1. **Pairing beside MoolaKata is automatic**: the two share a volume of their own,
   `courier-pairing`, at `/var/lib/moolakata-pairing` (MoolaKata's to write, Courier's read
   only). Once MoolaKata is unlocked with no Courier ever paired, it leaves a one-time code
   there, Courier takes it within seconds, and within a minute or two Settings › Courier shows
   Courier paired and unlocked, with both fingerprints for reference: MoolaKata confirms that
   pairing itself, as no one else can have read the code. After an Unpair, Settings ›
   Courier › Pair… (your password again) leaves a new code there the same way. Pairing again
   replaces the store, and every credential Courier kept is typed again.
   **A Courier on its own** (another host, or one added later) is paired on its page: Settings ›
   Courier › Pair… shows a code; open `https://<its address>:37376/` within 15 minutes of
   Courier's start (restart it to open its page again), paste the code and **Pair**, and the
   page shows Courier's fingerprint. Within 15 seconds Settings › Courier shows a fingerprint
   too: if the two match, **Confirm** (your password again), and MoolaKata makes the key of
   Courier's store and hands it over. If they differ, another service answered at Courier's
   address: Unpair.
2. **Unlocking is MoolaKata's**: Courier starts locked after every restart, and MoolaKata, once
   it is itself unlocked, hands it the key of its store within a minute. There are no words to
   keep for Courier.
3. **Status**: `docker compose exec courier moolakata-courier status` says whether it is paired
   and locked, its fingerprint and the server's, and each job's last call and outcome (`status
   --json` gives the same as fields, for a script); Settings
   › Courier shows the same, and MoolaKata alerts admins when Courier is locked or has not been
   heard from for 15 minutes.
4. **Lock**: `docker compose exec courier moolakata-courier lock` shuts its store at once;
   MoolaKata unlocks it again at its next status call.
5. **Unpair**: Settings › Courier › Unpair tells Courier to delete its store, its keys and the
   pairing; a Courier that cannot be reached keeps them until `docker compose exec courier
   moolakata-courier unpair` deletes them, or, for one on its own, **Unpair** on its page
   (UNPAIR typed, within 15 minutes of its start). Unpair at once when Courier's volume or host
   is lost.
6. **Reset**: a Courier that does not start (its volume damaged): stop it, run `docker compose
   run --rm courier reset`, which clears the volume as Unpair would and refuses while Courier
   runs, start it again, then in Settings › Courier unpair it and pair it again (step 1).
7. **Its logs** name each call, its time and its outcome, never what it carried (but each email's
   recipient) or a credential: `docker compose logs -f courier`.
8. **The emails it sent**: each with its recipient, its `Message-ID` and its time, never its
   subject or body, for 30 days, in `mail-sent.log` in its volume, one JSON line each: `docker
   compose exec courier cat /var/lib/moolakata-courier/mail-sent.log`. It sends at most 200
   emails in a day; past that it holds the rest, and MoolaKata alerts admins (S19.8.3), which
   is the time to read this log for what was sent and to whom.
9. **Where it keeps things**: `MOOLAKATA_COURIER_DATA` (the volume, `/var/lib/moolakata-courier`),
   `MOOLAKATA_COURIER_PAIRING` (the folder it shares with MoolaKata, `/var/lib/moolakata-pairing`;
   MoolaKata's own is `[paths] pairing`),
   `MOOLAKATA_COURIER_SOCKET` (`/run/moolakata-courier/sock`), `MOOLAKATA_COURIER_PORT` (37376)
   and `MOOLAKATA_COURIER_HOST` (the address it listens on, every one of its container's by
   default) move them. The compose files set `MOOLAKATA_COURIER_HOST` to Courier's fixed
   address on the `courier` network, `172.30.38.3`, so it never listens on `courier-out`
   (`docs/DEPLOY.md` §9.1). `MOOLAKATA_COURIER_NAMES` (comma separated) names the addresses a
   Courier installed on its own is reached at, which the certificate it serves carries beside
   `courier`; a change to them signs it again with the same key at the next start, so
   MoolaKata's pin holds, and a name that is no host name or IP address stops it from starting
   (`docs/DEPLOY.md` §9.2).
