# The manual test plan

What the build can't try by itself: each test names the environment
it needs, its steps and what passing looks like. The build proves the same code against mocks
(`web/dev.sh mocks`, the connector's fakes, the arm64 image under emulation); these runs prove
it against the real thing. A release says which of them were run, by whom and on what, and
which were not.

| Id | Test | Needs |
|---|---|---|
| T1 | Wallets against Fulcrum | an Electrum server (Fulcrum) on the LAN |
| T2 | Wallets against electrs | electrs |
| T3 | Wallets against a Bitcoin node | Bitcoin Core 27 or later (or a fork that keeps its RPC, such as Bitcoin Knots) with RPC on |
| T4 | Wallets against a self-hosted mempool | a mempool or Esplora instance |
| T5 | A link over an overlay network | two servers on Tailscale, WireGuard or ZeroTier |
| T6 | A link over a forwarded port | two networks, one with a forwarded port or a reverse proxy passing `/link/` |
| T7 | The arm64 image on real hardware | a Raspberry Pi 4 or 5, or an arm64 NAS, with Docker |
| T8 | The Schwab driver with a real account | a Schwab developer account with an app approved for the Trader API |
| T9 | OFX Direct Connect with a real institution | an institution still running an OFX server, and its ORG and FID |
| T10 | An install on Proxmox | a Proxmox host |
| T11 | An install on TrueNAS | a TrueNAS Community Edition box |
| T12 | A restore onto a new host | a second machine or a scratch VM, and the phrase from its offline copy |
| T13 | The connector on another machine | a laptop reaching the server's address |
| T14 | Courier's calls to the real internet | a price source's key, an SMTP account, and a host whose route out can be cut |
| T15 | A linked copy drawn by a published release | two servers on different releases, one of them published on GitHub |

Each test starts from a server at the release being tested, installed as `operations.md` says,
with the dev seed's figures where a figure is named.

## T1–T4: wallets against a live node

**Needs:** the node, reachable from the server's host, and a bitcoin wallet whose xpub (or
descriptor) and a few of whose transactions are known. Mainnet.

1. Settings › Bitcoin: choose the node's kind, enter its host, port and (for a Bitcoin node) its RPC user
   and password; **Test**. Passing: *answered: block N* with the current height; for an
   Electrum server with TLS, its certificate's SHA-256, which you confirm and Test again.
2. Make a `crypto-wallet` account with the xpub. Passing: Settings lists the derived addresses
   on both chains, 20 past the last used.
3. **Check now** on the wallet. Passing: every known transaction appears once, with its date
   and net amount; the balance matches the wallet's own software; the network fee of a send
   is a sale of that many sats beside a fee (S8.19); nothing under 6 confirmations is
   recorded.
4. Receive a small amount to a fresh address past the gap. Passing: within an hour (or at
   once with Check now) the transaction appears and more addresses are derived.
5. For a Bitcoin node (T3): the node shows a wallet `moolakata-` and a random name (never the account's
   id) with the descriptors imported, watch-only, rescanned from the start. Restart MoolaKata
   and Check now. Passing: the same wallet is read again, and no other is made.
6. Stop the node for longer than Settings › Alerts allows. Passing: one alert for admins and
   one for the wallet's owner, naming no address or amount; both resolve when it is back.
7. For an Electrum server (T1, T2): replace its certificate. Passing: reads stop, admins are
   alerted *the node's certificate changed*, and Test shows the new fingerprint to confirm.

## T5–T6: a link across two real networks

**Needs:** two servers at the same release on two networks, admins on both.

1. On A, Settings › General: the public URL as B reaches it (over the overlay, or through the
   forwarded port, or the proxy passing only `/link/`); on B likewise.
2. A: Settings › Linked servers › Invite a server; B: Enter a link code; A: compare the
   fingerprints by phone, Approve. Passing: both show *active* within a minute (A's approval
   calls B at once), with the other's household name, users and version.
3. On A, share an account, a budget and a tax book with a named user of B; tick Include
   documents on the account. On B, Create the access key, open the linked window, enter the
   words. Passing: every shared screen shows as the owner sees it, read only; documents open;
   nothing shared appears in B's own lists or totals.
4. Make the two servers reach each other one way only (close the forwarded port on one side).
   Passing: the link keeps syncing from the side that can reach, and Settings says so.
5. Pause on B for `1h`. Passing: both show paused until then; no data or documents cross
   either way, but a share removed on A leaves B at the next exchange (Pull now on either
   side); Resume now ends it early.
6. End the link on A. Passing: B learns at its next call; B's copy is deleted; A keeps its
   data.
7. With the proxy setup (T6), from outside the proxy: `/ui` answers 404 and `/link/v1/hello`
   answers.

## T7: the arm64 image on real hardware

**Needs:** a Raspberry Pi 4 (4 GB) or 5, or an arm64 NAS, with Docker, and the images built
with `--platform linux/amd64,linux/arm64`.

1. Load the three images; install as `operations.md` §2; start; make the key in the welcome;
   see Courier pair by itself (`DEPLOY.md` §9.2); restart and unlock with the phrase. Passing: `/healthz` says `locked` first, `docker compose ps` shows healthy within
   two minutes of the unlock, and the welcome makes the first admin.
2. Upload a document photo and a statement PDF. Passing: both are read; note the seconds each
   took (S9.8.4.5 expects 3–10 s a document on a Pi 5).
3. Run a day of use: imports, a backup at its time, a price refresh. Passing: no `unhealthy`,
   no restart, and memory stays under 2 GB with reading on (1 GB with it off).
4. Start the connector image, make its vault on its page and pair it there. Passing: it
   reports, and Settings › Connector shows it, linked to its page.

## T8: the Schwab driver with a real account

**Needs:** a Schwab developer account, an app approved for the Trader API with
`https://127.0.0.1` as its callback, and a brokerage account.

1. Profile › Connections › New connection: Schwab, the app key. Passing: within five minutes
   the connection says *needs a sign-in* with the sign-in address.
2. Open it, sign in at Schwab, paste the address you land on and the app secret; Seal and send.
   Passing: the sign-in address showed `api.schwabapi.com` as its host; the state turns *ok*
   within a minute (the landed address is exchanged within seconds, S18.5), listing the account
   by its last four digits.
3. On the brokerage account's Settings, turn on Sync using MoolaKata Connector, choose the
   connection and the account. Passing: within a day (or sooner after the connector's next
   run) positions, the last 45 days of trades and dividends, and the cash balance appear,
   matching Schwab's own pages; Activity shows each post as by the connector.
4. Wait eight days. Passing: the connection asks for a sign-in again, the owner is alerted,
   and Sign in again repeats step 2.

## T9: OFX Direct Connect with a real institution

**Needs:** an institution running OFX Direct Connect, its URL, ORG and FID (a directory such
as ofxhome.com lists them), a routing and account number, and a sign-in.

1. New connection: OFX Direct Connect with those settings, credentials sealed. Passing: *ok*
   within a day with the account's last four digits.
2. Sync a matching account. Passing: the OFX statement's transactions and balance arrive as
   an upload of the same file would; a second run adds nothing.
3. Change the password at the institution. Passing: the next run says *needs a sign-in* and
   the owner is alerted.

## T10–T11: Proxmox and TrueNAS

Follow `DEPLOY.md` §3 or §4 on the real host; `web/release.sh deploy` runs them there with
a published release's images, as `docs/RELEASE.md` §10 says, and counts as T10 or T11 for a
host its hosts file names so. Passing: the welcome makes the key and the
admin, and `/healthz` answers `ok`; a restart comes back locked and the phrase opens it with the data intact, a
snapshot of the host holds no key (search it for the keyring's fingerprint and the phrase's
words: neither is there), and the daily backup lands in `backups/`. Record what the page
didn't say and fix it.

## The TrueNAS lab

A TrueNAS Community Edition VM on a development machine, which tries T11's install paths
against images built from the checkout, with no NAS and no hands: `web/dev.sh truenas-lab`.
It runs TrueNAS 25.10.7 under QEMU and KVM, QEMU from a container of Ubuntu's packages (Ubuntu
pinned by digest, `web/server/src/moolakata/dev/truenas_lab/qemu.Dockerfile`), 8 GB and 4 vCPUs,
on two thin disks (20 GB for the system, 24 GB for the pool `tank`). The ISO is the machine's
shared copy (Shared ISOs, below). The VM's web UI and API, and the apps the checks install,
are forwarded to this machine's loopback alone: `https://127.0.0.1:38443` as `truenas_admin`.

Run it after a change to what a TrueNAS install runs or how Courier pairs: the install files
(`compose.truenas.yaml` and DEPLOY.md §4's copy of it, `publish/truenas/`), DEPLOY.md §9,
Courier's pairing (S19.5) or its unlock (S19.4.2); and before a release, as T11's first
pass. It needs Docker and `/dev/kvm`, about 9 GB of memory while the VM runs and 15 GB of disk.
Once a release is published, `web/release.sh deploy <version> --lab` installs it there from
DEPLOY.md's YAML with its published images, beside this machine's Docker (RELEASE.md §10).

    web/dev.sh truenas-lab up        # once: the VM, TrueNAS installed unattended, its pool and Apps
    web/dev.sh truenas-lab test      # the five checks below; --only 1,4 runs some of them
    web/dev.sh truenas-lab status    # the VM, its disks, what its API answers
    web/dev.sh truenas-lab down      # the VM stopped; --wipe deletes its disks too

`up` is safe to run again: it starts a stopped VM, and installs only on new disks
(`install` and `setup` are its two steps alone). `up --adopt DIR` moves the disks of a lab VM
made elsewhere into this one, stopping its VM first. Everything the lab keeps is in
`web/.dev/truenas-lab/` (`MK_TRUENAS_LAB` names another folder): `vm/` (the disks), the images
a test built, and `runs/<time>/`, each test's `log.txt`, `summary.json` and `shots/`.

`test` builds the server's and Courier's images from the checkout, loads them on the NAS
under the names the install files give, and checks, logging the seconds each step took:

1. DEPLOY.md §4.2's YAML as written: its networks have IPv6 off; Courier pairs beside the
   server by itself within about two minutes of the welcome (S19.5.2), the code is gone from
   the folder the two share, Unpair then Pair pairs again with no code shown, and a restart of
   Courier, of the server or of both leaves Courier unlocked again within a minute or so.
2. The catalog app, rendered by TrueNAS's own current tools with their metadata step, on a
   bridge network and on the host's: the same, its permissions step leaving the shared volume
   to uid 10001, and on the host's network Courier listening on the NAS's loopback alone.
3. DEPLOY.md §9.3's rule on check 1's server: it reaches neither the internet nor the LAN but
   still reaches Courier, Courier keeps its own way out, the page still answers; and the
   server has no IPv6 address but `::1`.
4. A Courier installed on its own from DEPLOY.md §9.2's YAML as written, the NAS's addresses in
   `MOOLAKATA_COURIER_NAMES`, beside a server installed with none: the certificate it serves
   names those addresses; paired on its page from a browser and confirmed in Settings ›
   Courier; its start-up says it shares no folder.
5. Courier stopped during a pairing: Settings › Courier says *unreachable* (S19.9), and the
   two pair once it is back.

Passing: the run ends `all checks passed`, with no page or console error in its screenshots.

## Shared ISOs

The installer ISOs for T10 and T11 are kept on a development machine for scratch-VM runs, shared
with the machine's other projects by [coworker](https://github.com/MojoKata/coworker), which
this repository carries as its `coworker/` submodule and calls only through it. They live in the
machine's coworker home (`~/coworker/downloads` unless `COWORKER_HOME` says otherwise), each
beside its SHA-256. MoolaKata claims two under its name, `MoolaKata` (its checkout directory's),
as `<iso>.MoolaKata`: `proxmox-ve_9.2-1.iso` and `TrueNAS-SCALE-25.10.7.iso`, the versions
`DEPLOY.md` was run on. From the repository's root:

    coworker/bin/downloads fetch ISO MoolaKata ISO_URL SHA_URL    # fetches (resuming), checks, claims
    coworker/bin/downloads claim ISO MoolaKata
    coworker/bin/downloads release ISO MoolaKata                  # the ISO goes with its last claim
    coworker/bin/downloads list

The two fetches, should either ISO be missing:

    coworker/bin/downloads fetch proxmox-ve_9.2-1.iso MoolaKata \
      https://enterprise.proxmox.com/iso/proxmox-ve_9.2-1.iso \
      https://enterprise.proxmox.com/iso/SHA256SUMS
    coworker/bin/downloads fetch TrueNAS-SCALE-25.10.7.iso MoolaKata \
      https://download.sys.truenas.net/TrueNAS-SCALE-Goldeye/25.10.7/TrueNAS-SCALE-25.10.7.iso \
      https://download.sys.truenas.net/TrueNAS-SCALE-Goldeye/25.10.7/TrueNAS-SCALE-25.10.7.iso.sha256

Never download an ISO into this repository's folders. MoolaKata uses no shared VM.

## T12: a restore onto a new host

Follow `operations.md` §6.2 with the phrase read from its offline copy, the documents directory
restored from the host's own backup. Passing: the restore refuses a changed backup, a wrong
phrase, and accepts the real one with the real phrase; the server starts locked and unlocks
with the phrase; every account is there, every document opens, Settings › Storage counts no
file no record names (or only those written after the backup), and linked copies pull
again. Record the time it took.

## T13: the connector on another machine

**Needs:** a laptop on the household's overlay, or whose address can be added to Settings ›
Network › Allowed to connect.

1. Run the connector image on the laptop with its own volume, its page's address in
   `MOOLAKATA_CONNECTOR_NAMES`; make its vault on its page; restart it and unlock it there;
   pair it there with a code from the server. Passing: both fingerprints match; the server shows
   it paired, linked to its page, and, until Confirm is pressed, no sign-in can be sealed for
   it, and its page says *not confirmed yet*; Pair with wrong words is refused, and logged with
   the address it came from.
2. Over a network you don't trust (a café's Wi-Fi), with MoolaKata behind a public certificate,
   let the connector report. Passing: the reports go through; with a relay in the path that
   presents another certificate, the connector sends nothing and says why; the laptop's address
   outside the allowed ranges is refused (404) until it is added.
3. Close the laptop for twenty minutes. Passing: admins are alerted *not heard from*; it
   resolves when the laptop is back and reports.
4. With an OFX Direct Connect Connection working, change its server address in Profile ›
   Connections. Passing: the next run sends nothing, the Connection reports *needs a
   sign-in: the server address changed*, and entering the sign-in again makes it run.

## T14: Courier's calls to the real internet

**Needs:** a server installed from `compose.tls.yaml` with Courier paired beside it (`DEPLOY.md`
§9.2), a price source that takes a key and that key, an SMTP account, and the host's
`iptables` (`DEPLOY.md` §9.3).

1. Settings › Prices: turn on a source that needs no key, and file the key of one that does
   (sealed for Courier). Passing: prices arrive for the dev seed's symbols at the next refresh;
   Settings › Courier lists each source's host under **Hosts It Reaches**, with its last call
   and outcome; the key is never shown again, in Settings or in Courier's log.
2. Settings › Email (SMTP): the account's host, user and password; **Send Test Email**.
   Passing: the email arrives; `mail-sent.log` in Courier's volume names its recipient,
   `Message-ID` and time, and nothing of its subject or body (`operations.md` §9 step 8).
3. Lower **Most emails a day** in the same section, and send past it (invitations, say).
   Passing: the rest wait in the outbox, admins are alerted once that day (S19.8.3), and they
   go the next day.
4. Settings › Bitcoin on the public explorer, with a wallet of known transactions. Passing:
   they are read as T1–T4 step 3 says, and only addresses leave the server (S19.7.2).
5. Cut the server's route out (`DEPLOY.md` §9.3). Passing: the check there times out, and
   prices, the test email and the wallet's read all still work through Courier.
6. Stop Courier for twenty minutes. Passing: admins are alerted *not heard from*; prices and
   mail wait and go once it is back, unlocked by the server within a minute.

## T15: a linked copy drawn by a published release

**Needs:** two servers at different releases, linked as T5–T6 say: a source at a release
published on GitHub, and a receiver at another (a later release, or a `-dev` build), with
Courier paired beside it.

1. On the receiver, keep **Download the releases linked servers need** on (Settings › Linked
   Servers) and open the source's linked window. Passing: the source's release is fetched
   through Courier from the release on GitHub, checked against its attestation and listed
   in the Releases grid as attested; the window is drawn by it, its pages under
   `/ui/linked/<link-id>/v/<version>/`.
2. Remove that entry (once no copy is drawn by it, after ending the link, or on a second
   receiver), turn downloads off, and upload the release's two files from its GitHub page
   (`moolakata-<version>-<arch>.bundle.tar` and its `.sigstore.json`) with **Upload
   Release…**. Passing: the upload is accepted as attested and draws the window as the
   download did; the same bundle with its attestation file changed, or for the other
   architecture, is refused at the file.
3. Upgrade the source to a release the receiver does not have. Passing: with downloads on,
   that release is fetched before the first change in its schema is applied (S11.10.3);
   with them off, the link's sync state says what is missing and how to supply it
   (S11.10.4), and the copy is drawn once it is uploaded.
