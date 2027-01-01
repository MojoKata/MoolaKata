# S19. MoolaKata Courier

**MoolaKata Courier** makes every call MoolaKata needs on the internet but those to its linked
servers and the Connector's to its institutions: it fetches prices, reads bitcoin wallets from
the explorer or node, sends email, and downloads a linked server's release from GitHub. It is a
service of its own, beside the server, that holds the credentials those calls need in a store
of its own and parses every answer they bring. The server, which holds the household's data,
reaches only its linked servers and Courier (R3.1, S13.5): it says what each call is for, and
takes back only a plain answer it checks.

**Terms used here.**

| Term | What it is |
|---|---|
| **the store** | Courier's SQLCipher database, in its volume: every credential with the host it is bound to, the sealing key's private half, each provider's use of its limits, the emails it sent in the last day, and the most emails a day the server last asked for (S19.4). |
| **template** | one of Courier's own emails: its subject and every sentence, filled in from the values the server names, each of a kind and length the template fixes (S19.7.3). |
| **the store key** | the random 256-bit key the store opens with, made by the server at pairing and kept by the server as a secret (S14.4), never in Courier's volume (S19.4.1). |
| **locked / unlocked** | whether the server has handed Courier the store key since Courier last started. Locked, Courier answers that it is locked and does nothing else. |
| **Courier key** | an Ed25519 key pair made at pairing, kept **beside** the store, whose private half signs every answer Courier gives, so the server knows it reached the Courier it paired with. Its fingerprint is Courier's, the one an admin confirms (S19.5.2). |
| **sealing key** | an X25519 key pair made when the store is made. The server holds the public half, signed by the Courier key, and gives it to browsers; the private half lives **in** the store and is the only thing that opens a sealed box (S19.6). |
| **sealed box** | a credential encrypted in an admin's browser to the sealing key, which the server stores and hands over but cannot open (S19.6.2). |
| **pairing / pairing code** | the one-time introduction of Courier to a server, from a code the server leaves in the folder the two share beside each other, or an admin types on Courier's page (S19.5). |
| **bound host** | the one host a credential may be sent to, sealed with it and fixed when Courier files it (S19.6.3). |
| **job** | one kind of call Courier makes for the server: prices, bitcoin, mail or a release (S19.7). |
| **provider** | Courier's code for one price source: its hosts, its rate limits, what it needs and how its answers are read (S19.7.1). |

**What each side holds, and what crosses.**

```
   admin's browser
        |  seals a credential, with its host, to the sealing key's public half
        v
 +------------------------------+   signed calls (link key)    +--------------------------------+
 | MoolaKata server             | ---------------------------> |  MoolaKata Courier              |
 |                              |   status, unlock, a box,     |                                 |
 |  holds: the store key (a     |   a job: symbols, addresses, |  beside the store:              |
 |         secret, S14.4)       |   a message, a release       |    Courier key (signs answers)  |
 |         Courier's public keys|                              |    the server's link key        |
 |         sealed boxes (cannot | <--------------------------- |  in the store (needs the key):  |
 |         open them)           |   signed answers in one      |    sealing key (opens boxes)    |
 |         every figure and name|   plain shape, a release's   |    credentials, each bound to   |
 |  reaches: linked servers and |   files streamed             |    one host                     |
 |           Courier, no more   |                              |                                 |
 +------------------------------+                              +--------------------------------+
                                                                       |  only to each job's hosts
                                                                       v
                                   price sources, the explorer or node, the SMTP server, GitHub
```

1. **What it is**: one program, `moolakata-courier`, built from `courier/` in this repository
   into an image of its own, `moolakata-courier`, of the same version as the server's, and run
   beside the server as a third compose service (`courier`) on the same host (S19.10).
   1. **A core** (the store, the pairing, the signed answers and its egress guard) and **its
      jobs**: prices, with one provider per price source (S4.2); bitcoin, with one reader per
      kind of explorer or node (S1.6.2); mail, through SMTP; and a release's files, from
      GitHub (S19.7).
   2. **Its dependencies**: Python with the standard library (its SMTP client, `ssl` and
      sockets for an Electrum server), `cryptography` for its keys, `sqlcipher3` for the
      store, and `httpx` for its HTTP client, each pinned with its hash and ruled on in the
      register as the server's are (S17.2.1); no import from MoolaKata. Each provider and
      reader declares the hosts it reaches, and a test fails when one reaches another.
2. **Why it is a service of its own**: what the design does, by what it guards against.
   1. **Exfiltration**: the server, which holds every figure and name, has no route to the
      internet but to its linked servers. What it sends anywhere else goes through Courier,
      in the shape a job allows, and a household with no linked servers can cut the server's
      route out entirely (`docs/DEPLOY.md` §9).
   2. **What a call reveals**: each job's shape fixes what a provider learns (the symbols
      priced, the wallet addresses read, an email's recipient), and nothing else of the
      household reaches Courier to be sent.
   3. **Vendor keys**: a price source's key, the SMTP password and the node's password live
      in Courier's store, never in the server's database or its backups.
   4. **Untrusted answers**: every answer from the internet is read by Courier, its parsers
      and the libraries under them, never by the server, which holds the keys to everything;
      the server reads only Courier's plain shape, and checks it (S19.7).
   5. **A compromised dependency**: an HTTP library, a parser or a provider's code that turns
      hostile runs in Courier, which holds none of the household's data and reaches nothing
      of the server's.
   6. **Requests sent where they should not go**: an address an admin types, or a linked
      server's release, is reached by Courier, whose guard refuses the server, the
      household's other services' addresses but those an admin named, and the host's own;
      the server's guard allows two kinds of host only.
   7. **After a breach**: a compromised server cannot reach the internet to send what it
      holds, but through Courier's jobs (S19.3.5.1); a compromised Courier holds no figure.
   8. **Isolated deployments**: a household that wants no call out runs no Courier, and the
      server still runs whole, priced by hand, its wallets and email aside (S19.10.3).
   9. **Coupling**: a provider that changes its API changes Courier's code alone, and the
      server's checks of the plain shape stay as they were.
   10. **The Connector kept small**: the Connector holds institutions' credentials and
       nothing else (S18), so its code stays small enough to read whole; the internet's other
       services are Courier's.
3. **Isolation**: the rules the design rests on.
   1. **Separate**: its own process, unprivileged user (uid 10003), image and volume
      (`courier-data`), mounted at `/var/lib/moolakata-courier` (mode 0700): `store.db`, the
      store; `pairing.json` (mode 0600: the server's link key, the Courier key's private
      half, the digest of the code it was paired from, the fingerprint of the certificate it
      serves, and the server's address its emails' links are held to, which the pairing
      carried, S19.7.3.2); and `mail-sent.log` (mode 0600: each email sent in the last 30 days,
      S19.7.3). `tls/` holds the certificate it serves, made at its first start and good for
      825 days, made again with the same key within 30 days of its end. It names `courier`,
      and each name in `MOOLAKATA_COURIER_NAMES` (the addresses a Courier installed on its own
      is reached at, comma separated); a change to them signs it again with the same key at
      the next start, so the server's pin holds (S19.5.3), and a name that is no host name or
      IP address keeps Courier from starting. The socket is
      `/run/moolakata-courier/sock` (mode 0600, on a tmpfs), for the commands an admin runs on
      its host. The server never mounts its volume; Courier never mounts the server's data,
      keys or backups. Beside the server, the two share one folder of their own,
      `/var/lib/moolakata-pairing`, Courier's read only, where the server leaves a pairing
      code (S19.5.2). `MOOLAKATA_COURIER_DATA`, `MOOLAKATA_COURIER_PAIRING`,
      `MOOLAKATA_COURIER_SOCKET` and `MOOLAKATA_COURIER_PORT` move them, and
      `MOOLAKATA_COURIER_HOST` names the address it listens on (every one of its container's by
      default; dev mode's, the loopback).
   2. **Its networks**: `courier`, an internal network it shares with the server alone, and
      `courier-out`, its own route to the internet, each with IPv6 off (S13.5). It publishes no
      port: it listens on port 37376, on the `courier` network only, at its IPv4 address there.
      Installed on its own (`install/compose.courier.yaml`, S19.10.1), its port is published
      for the server and for its page (S19.5.6).
   3. **One way.** The server calls Courier, and Courier answers; Courier never calls the
      server. It takes a call only when it is signed by the link key of the server it paired
      with (S19.5.4), and the server answers nothing that comes from Courier's address on any
      path, as for an address outside Settings › Network's ranges (S16.14).
   4. **Its egress guard**, S13.5's rules for its own client: each job reaches only the hosts
      it may (S19.7), at their IPv4 addresses alone, and connects to an address the guard
      checked, never to a second lookup, each tried in turn until one connects.
      It refuses loopback, link-local and cloud metadata addresses, the `courier` network and
      the server's own addresses, and a private address but for a host an admin typed in
      Settings › Email or Settings › Bitcoin, for that job alone. It follows no redirect but
      GitHub's from a release's file to the host that serves it, at most three, each checked
      as the first. A call connects within 10 seconds, waits at most 20 seconds for each read
      (but a Bitcoin node's import of new addresses, which it answers once it has rescanned the
      chain: 10 minutes, the server waiting 11 for that read),
      and reads at most 20 MB of an answer, counted in the bytes it decodes to, only gzip and
      deflate asked for; a release's bundle at most 1 GB and its attestation 1 MB (S19.7.4).
      SMTP waits 20 seconds. Every TLS certificate is verified against the system's roots,
      but an Electrum server's, which is checked against the fingerprint an admin confirmed
      (S1.6.2.4), and Courier's own, which the server pins (S19.5.3). A call goes over HTTPS
      but to a host an admin typed with TLS off (a Bitcoin node's RPC, an own Esplora at an
      `http` address), which is reached over plain HTTP.
   5. **What a compromise costs**, stated for each thing that can be taken:
      1. **A compromised server** gets no credential: the boxes it holds open only in the
         store, and it can open the store only with Courier's volume as well. It can serve
         altered code to a browser and capture a credential typed after the compromise, and
         change the settings each job reads: which symbols are priced, which addresses are
         read, which hosts the explorer, node and SMTP server are. A credential is bound to
         its host (S19.6.3), so a changed host sends it nowhere. It can send out only what a
         job carries, and mail is the widest of them, which Courier narrows: an email is only
         one of **Courier's own templates** (S19.7.3), so the server sends no words of its own
         but values of a fixed kind and length (a name, an alert's title and about line), never
         markup; **every link must be at the server's address Courier holds**, the one its
         pairing carried, signed (S19.7.3.2), so a compromised server cannot point a reset or
         an invitation elsewhere. What it can still
         send is those values to any recipient, through the SMTP server named, as any server
         that sends mail can. Courier holds that way out to a **daily send cap**, 200 messages
         in a day or the fewer Settings › Email's **Most emails a day** sets (S16.2), past
         which it answers **try again** and admins are alerted (S19.8.3); and it logs each
         message's recipient on its own host, out of the server's reach, so what was sent and
         to whom can be read after a breach.
      2. **A compromised Courier**, running and unlocked, holds the credentials it was given,
         and learns what its jobs carry: the symbols held or watched, the wallets' addresses,
         and every email, the links in them included, as the SMTP server does. It can answer
         falsely: a price or a wallet's history that passes the server's checks is stored, so
         a source's figures are only as good as Courier (S19.7.1, S19.7.2). It cannot make the
         server install a release, whose attestation the server checks (S19.7.4), nor reach
         the server, which takes no call from it. It never learns an account, a balance or a
         person beyond an email's recipient.
      3. **Root on Courier's host** can read its memory while it is unlocked, the store key
         and credentials included, and no design changes that.
      4. **A stolen volume, disk or backup of Courier** yields the Courier key, the pairing
         and the store, which opens only with the store key the server holds under its
         recovery phrase (S15). Whoever has it can answer as Courier only where the server
         reaches Courier's address; an admin therefore **unpairs** a Courier whose volume is
         lost (S19.5.5) and pairs it again, its credentials typed again.
      5. **Someone on the network** reaches nothing: Courier publishes no port, and on its
         `courier` network only the server reaches it.
4. **The store and its key.**
   1. **The store** is a SQLCipher database, `store.db`, as the server's own is (S14.1), its
      key the 256-bit raw key the server made at pairing and keeps as a secret (S14.4), and
      never in Courier's volume. It holds each credential with its bound host, who set it and
      when (S19.6); the sealing key's private half; each provider's use of its rate limits, so
      a restart keeps to them; the ids of the emails sent in the last day; and the most
      emails a day the server last asked for (S19.7.3). For auditability its record tables remove nothing: a credential forgotten
      keeps its row, with its host and when it went, and none of its value, which the delete
      clears; what a provider's limits and the daily send cap count are pruned instead
      (`docs/schema.md` §10).
   2. **Locked at every start**: Courier starts locked and answers only `hello` and `status`,
      signed by its Courier key, saying so. The server, unlocked and paired with a Courier
      it has confirmed, asks for its status every minute (S19.8), and answers a locked one at
      once with `unlock`, which carries the store key; Courier opens the store and keeps the
      key in memory only. A restart, a crash or the host's reboot locks it again, until the
      server's next status call. `moolakata-courier lock` on its host locks it at once, and
      the server unlocks it again at its next call. While the server is locked, Courier is
      not called, and keeps what it holds as it was.
   3. **A store that does not open**: a key that opens no store (a volume replaced, a store
      damaged) is answered `store-key-wrong`, and Courier stays locked; admins are alerted (S19.8)
      and pair it again (S19.5).
5. **Pairing with the server**, once, as the Connector is paired (S18.4): with no one handling a
   code when Courier is installed beside the server, and on Courier's page when it runs on its
   own.
   1. **The pairing code**: Settings › Courier's **The server reaches Courier at** names where
      the server reaches Courier (`https://courier:37376` by default, the compose files' name,
      S19.9), and a **pairing code** is in the form of a link code (`mkc1.`,
      `docs/link-protocol.md` §4.1): the fingerprint of the server's link key and a one-time
      secret, valid 24 hours, of which the server keeps only the secret's hash. **Pair** (the
      password again) makes one, and a new code withdraws the one before.
   2. **How the code reaches Courier, and the exchange.**
      1. **Beside the server** (the compose files, TrueNAS's app and dev mode, S19.10): the
         two share a folder, `/var/lib/moolakata-pairing` (`[paths] pairing`, S13.3, and
         `MOOLAKATA_COURIER_PAIRING` for Courier), a volume of their own that no other service
         mounts, the server's to write and Courier's read only. Once the server is unlocked
         with no Courier ever paired, it makes a code by itself and leaves it there, never
         shown; **Pair** leaves its code there too. Courier looks at the folder every
         2 seconds and takes a code it has not taken before, as its page would. The exchange
         below pairs them, and **the server confirms the pairing itself**: no one but the two
         can have read the code, so no fingerprints wait to be compared, and Settings ›
         Courier shows Courier paired, with both fingerprints for reference. The server takes
         the code away once it is used, expires or is withdrawn, and leaves another when one
         it made itself expired unanswered; an admin's Unpair ends that, and pairing again is
         **Pair**. A folder the server cannot write is passed over, and the code is shown, as
         for a Courier on its own.
      2. **On its own** (another host, or Courier added to an install later): the code is shown,
         and an admin gives it to Courier on its page (S19.5.6), which shows Courier's
         fingerprint.
      3. **The exchange**, either way: Courier makes the **Courier key** and keeps it with the
         code beside the store; Courier's fingerprint is the first 16 hex digits of the SHA-256 of
         its public key. While a code waits, the server calls Courier's address, every 15 seconds
         for a code an admin made and every minute for one it left itself: `GET
         /courier/hello`, then `POST /courier/pair` with its link key, its address (its
         public URL, S16.1, or none) and an HMAC-SHA256 under the code's secret over the call.
         Courier checks that the key hashes to the code's fingerprint and the HMAC, keeps the
         link key and the address, to which it holds every link an email carries (S19.7.3.2),
         and answers with its public key and the
         fingerprint of the certificate it serves, signed by the Courier key and under an HMAC of
         the same secret, so no one without the code pairs either side; the server checks that
         fingerprint against the certificate it was served. The code works once: Courier drops it
         at its first unlock and takes no code twice, and the server keeps nothing of it.
      4. **A pairing made on Courier's page is not trusted until an admin confirms it** (Settings ›
         Courier › **Confirm**, the password again), once the fingerprint the page showed and the
         one Settings shows are the same; until then Courier is handed no key, no box and no job.
         Fingerprints that differ mean another service answered at that address: Unpair.
   3. **At the confirmation**, the admin's or the server's own, the server makes the store key
      and hands it to Courier (`unlock`); Courier makes the store, makes the **sealing key** in
      it, and answers with its public half signed by the Courier key, which the server keeps.
      From then on the server pins Courier's certificate by the fingerprint it gave, and every
      later unlock opens that store.
   4. **Every call is signed** by the server's link key, with a timestamp and a nonce, as
      link calls are (S11.1.3), at `/courier/` on Courier's address, and every answer is
      signed by the Courier key, its body included, so the server knows it reached the Courier
      it paired with and that nothing was changed on the way. **Updated in tandem**, each
      speaks only to its own release: each call and answer names it (`MK-Version`, a `-dev`
      build its version's), and one of another is refused, in the action form (*Courier not
      reached: it runs 0.2.0 and this server 0.2.1 (update Courier to 0.2.1)*), shown in
      Settings › Courier and alerted (S19.8). `docs/courier/protocol.md` states the protocol
      in the link protocol's form. One Courier is paired at a time: another replaces it.
   5. **Unpair** (Settings › Courier, the password again) tells Courier (`unpair`), which
      deletes its store, its keys and the pairing, and the server forgets Courier's keys and
      the store key, deletes the boxes still waiting and shows every credential as not set.
      A Courier that cannot be reached keeps them until it is unpaired on its page, or by
      `moolakata-courier unpair` on its host, or a new pairing replaces them. A server restored
      from a backup older than the pairing knows no store key: it shows Courier as not paired,
      and an admin pairs it again.
   6. **Its page**, for a Courier installed on its own: HTTPS on its listening address, at
      every path but the server's calls' (`/courier/`), with the certificate it serves the
      server, made at its first start and kept across pairings.
      1. **Its status, for anyone who reaches it**: not paired, waiting for its server, or
         paired, locked or unlocked; Courier's fingerprint and its server's; its version. Never a credential, a host it reaches or a job.
      2. **Its actions**: **Pair**, with the code from Settings › Courier, after which it shows
         Courier's fingerprint to compare with Settings › Courier, where an admin confirms it;
         pairing again replaces the server Courier is paired with, and its store. **Unpair**,
         with UNPAIR typed, for a Courier whose server is gone: its store, its keys and the
         pairing deleted, as Unpair from Settings has it do. The host commands stay for what
         the page cannot reach: `moolakata-courier reset` clears the volume of a Courier that
         does not start, and `moolakata-courier unpair` unpairs one beside the server, whose
         page no browser reaches.
      3. **What it guards**: its actions are taken only in the first 15 minutes after Courier
         starts, so only someone who can restart it on its host pairs or unpairs it there, and
         a Courier left unpaired cannot be claimed from the network later; the code's secret
         crosses TLS, and Courier keeps only its hash, as the server does; the fingerprints
         compared before Confirm catch a code answered by another service. Forms post only to
         the page itself, and one from another origin is refused; a form's body is at most
         16 KB; five refused a minute from one address make it wait a minute; no answer is
         cached or framed, and its content policy allows its own stylesheet and nothing else.
      4. **How it is built**: forms Courier renders itself, with no JavaScript, from the
         standard library's HTTP server and `ssl`; its stylesheet uses the app's color and type
         tokens, light and dark as the browser prefers, held equal to them by a test. Its
         messages (a refusal, a notice, what a command did, not its page text or help) and the
         refusals that reach Settings › Courier come from the message table by code (S17.3.11):
         a refusal in its form (R3.11), no contraction, US English, no product name as a noun.
6. **Credentials**: the secrets Courier's jobs need, and none the server keeps.
   1. **Which**: a price source's key (S4.2.3), the SMTP password (S16.2) and a Bitcoin node's
      RPC password (S1.6.2.2). Each is a setting of the server's, kept by Courier.
   2. **Sealed for Courier**: an admin types one in its Settings section, with the password
      again (S13.7.2), once Courier's pairing is confirmed. **The browser encrypts it to
      Courier's sealing key** before anything is sent (an X25519 sealed box made with the
      browser's own WebCrypto, as for the Connector, S18.7.1), having checked the sealing key's
      signature by the Courier key the admin confirmed, and seals with it the host it is for
      (the price source's, the SMTP host or the node's, as the section shows it: *Sealed for
      smtp.fastmail.com only*), which setting it is and the time. A credential whose host is a
      field of the same section (the node's password beside the node's address) is sealed at
      that section's **Save**, for the host the save names, and carried in it, so the host and
      the credential change together or not at all; one bound to a fixed host (a price source's
      key) is sent on its own. The server stores the box, which it cannot open, and hands it to
      Courier at once while Courier is unlocked, else at its next call (`credential`). Courier
      opens it, refuses one older than the credential it holds for that setting, and a price
      source's key not in a key's shape (8 to 200 characters with no spaces, the browser's own
      check, S4.2.3), which the key's dialog then refuses at its Save in the browser's words;
      it files the credential in the store bound to its host, and answers which box it took
      (by its time); the server then deletes the box, and the section shows the credential
      *set*, with when, by whom and for which host. A box waits while Courier is locked or out of reach, and the section
      says so (*Waiting for Courier*).
   3. **Bound to one host.** Courier sends a credential to the host it was filed for, and
      nowhere else. A job that names another host for that setting gets no credential: Courier
      refuses it as set elsewhere, naming both hosts, and the section shows *set for
      smtp.old.example: enter it again for smtp.new.example*. Changing a host in Settings
      clears its credential and asks for it again for the new host (S16.2, S16.7), and
      removing a price source takes its key with it (S4.2.3): either way Courier is told to
      forget the credential once the save commits, and one out of reach then forgets it at
      the next status check, which finds no section naming its host (S19.8).
   4. **Never shown**: no answer of Courier's carries a credential, none is written to its
      log, and the server never sends one back to a browser.
7. **The jobs**: each is one signed call from the server and Courier's signed answer, in one
   plain shape the server checks before it uses anything; a value that fails the check is
   dropped and named as the job's last error. Courier keeps nothing of a job once it has
   answered, but the use of a provider's limits and the ids of emails sent, and its log names
   each call's job, host, time and outcome, never what it carried.
   1. **Prices** (S4): the server decides what is priced and when (S4.4), and asks Courier by
      source: `prices` with the source, what is wanted (closes over a range of dates, the
      latest close, or a quote through the day, S4.4.1) and the symbols with their classes.
      Courier holds each source's provider: its hosts, its limits, its terms and its key, and
      reads its answers. It answers each symbol with one plain shape: **symbol, class, price,
      time and source**, the price exact decimal text and the time a close's market day or a
      quote's moment with its delay; or that the source does not list it, or knows no close of
      it (S4.2.2). What the source's limits hold back is answered `limited`, with when they
      allow more, so the server moves on to the next source as S4.4 says; Courier answers
      within a minute and never waits on a limit, and what its minute does not reach is
      answered *not asked*, for the server to ask again. The server asks for many symbols of
      one source in a call. A source's key is the setting `priceKey:<source>`, sealed for the
      source's first host. The server takes a value only for a symbol
      and class it asked for, a price above zero within its column's places (S14.3), and a
      time inside what it asked and not in the future, and stores it as the source's.
   2. **Bitcoin** (S1.6): the server derives each wallet's addresses from its keys (S1.6.1)
      and sends them in batches: `bitcoin` with the explorer or node from Settings › Bitcoin
      (its kind, host, port and TLS, an Electrum server's confirmed fingerprint, and for a
      Bitcoin node the wallet's *Bitcoin node wallet* name) and the addresses, then the next
      batch, until each chain's gap limit is reached (S1.6.1.2). Each address is sent once in a
      read: a round the gap limit adds sends only the addresses it derived. Courier asks the explorer or
      node and answers, for each address, its transactions: each **txid**, the block
      **height** (none while unconfirmed), the block's **time**, every input's and output's
      address and amount in sats, and the fee; and the chain's height. For a Bitcoin node
      over RPC, Courier imports the addresses into the named wallet as `addr()` descriptors,
      so the node watches them. **The descriptor, the extended public keys and the
      derivation never leave the server**: only addresses do. The server takes a txid of 64
      hex digits, whole sats of at most 21 million bitcoin, heights no greater than the
      chain's, only the addresses it asked for, each with transactions that touch it, and a
      transaction read in two batches that agrees with itself; it works out each transaction's
      effect on the wallet and its confirmations itself (S1.6.2.6). An Electrum server that presents a certificate other than the one
      confirmed is answered `certificate-changed`, with the new fingerprint, and never read
      (S1.6.2.4). **Test** in Settings › Bitcoin asks Courier for the chain's height and, for
      an Electrum server, its certificate's fingerprint.
   3. **Mail** (S16.2): the **outbox** is a table in the server's database (`QueuedEmail`,
      `schema.md`), where every email waits as the name of one of Courier's templates and its
      values. The server hands each one to Courier on its own: `mail` with the SMTP host, port,
      security and username from Settings › Email, the server's address (its public URL,
      S16.1) and its most emails a day, and the email: from, to, the template and its values,
      its `Message-ID` and date.
      1. **Courier's templates**: one for each email the server sends (an alert; the daily
         summary of alerts; two-step sign-in turned on, turned off, or turned off by an admin;
         an access token made; an invitation; a password reset; a password changed; a new
         email address to confirm; an email address changed, told to the old one; an account
         active again; a sign-up's address to confirm; a sign-up approved; a sign-up declined;
         a sign-in with a recovery code; a sign-in from a new address; and the test email),
         each with the values it takes: which keys, each one's kind (text of a length, a link,
         a whole number in a range, a day, a list of entries) and its limit. **Values are text,
         never HTML**: Courier escapes them into the HTML part, which is its own markup, styled
         freely. Every subject starts with *MoolaKata ·* (*MoolaKata · Reset your password*),
         so the household's mail from it filters and reads at a glance; no text or HTML part
         names the product, and a household's name, a person's and the server's address come
         only as values. Courier fills the template in and writes the message itself, so a call
         carries one email to one recipient and no header of the server's choosing.
      2. **Links**: every link value must be at the server's address Courier holds, the one
         its pairing carried, signed (S19.5.2.3, S19.3.5.1); with none, no email carries a
         link. A call naming another address is refused (`mail-address-changed`), and the email
         waits for Courier, untried. **Changing the public URL re-pairs Courier by itself**,
         since only a new pairing holds another address: the server makes a new code at once,
         as **Pair** does, and leaves it for a Courier beside it in the folder they share,
         which takes it and pairs, the server confirming it itself (S19.5.2.1); its store is
         new, so the credentials it kept are typed again in their sections (S19.6.2). A Courier
         on its own cannot be given a code by the server: Settings › Courier shows it needs one
         (S19.9), and an admin pairs it again on its page. Until then, emails with links
         wait.
      3. **Refused for good**: a call naming a template Courier does not have, a missing or
         extra value, a value of another kind or past its limit, or a link not at the address
         held, is refused, each with its own code (`docs/courier/protocol.md` §7), and the email
         fails without another try.
      4. **The server keeps none of an email's words.** The templates without their words are
         a data file of Courier's, `courier/moolakata_courier/mail_schema.json`: for each
         template its name, its **kind** (the short name Settings › Email lists each email by,
         *Invitation*, *Password reset*, S16.2), its keys, each key's kind (text, a link, a
         count, a day, a list of entries) and limit. Courier loads it, and its words use only
         the keys it declares, a test holding each template's words to it both ways. The
         server's image carries that file and not the words, and the server checks every email
         fully as it makes it: a template it declares, exactly its keys, each of its kind and
         within its limit, and each link at the server's own public address; one that fails is
         a fault where the code makes it, never an email that fails later. With no SMTP host
         set, the email is **kept** in the outbox, and the mail task hands it to a paired
         Courier with no host: Courier checks it as one to send, writes it from its template
         and answers with the message whole (RFC 5322), sending nothing, counting nothing
         against the daily cap and logging nothing. The outbox keeps that message beside the
         email, for **Open**; with no Courier paired, or one that refused it, **Open** shows the
         kind, the recipient and the values, the link among them, so an invitation or reset
         link can still be passed on, and the email is written once a Courier is paired.

      Courier sends it through the SMTP server with the password bound to that host, and
      answers with one status saying what happened: **sent**, with the server's reply; **try
      again**,
      for a refusal the SMTP server marks as passing (a 4xx reply), a connection that failed
      or a wait that ran out; or **refused**, for a refusal it marks as lasting (a 5xx reply),
      with that reply. Courier keeps each email's id for a day, so one handed again after an
      answer that was lost is answered **sent** and not sent twice. Courier sends at most
      200 messages in a day (a rolling 24 hours, kept in its store), or the fewer the call's
      most emails a day asks for (S16.2), never more: past the cap it answers
      **try again** and sends nothing more until the day's count allows, and its status names
      the cap reached, which alerts admins (S19.8). It logs each message it sent with its
      recipient, its `Message-ID` and its time on its own host, never its subject or body,
      for 30 days. The server marks the
      email sent, keeps it waiting for its next try (every five minutes, until its link
      expires, or a day after it was queued for one with no link), or marks it failed, and
      Settings › Email shows the outbox (S16.2).
   4. **A release's files** (S11.10.2): while **Download the releases linked servers need** is
      on (S11.10.2.1), the server asks `release` with the version a copy's source runs and
      this server's architecture, which is all GitHub learns. Courier asks GitHub for
      the release by its tag (none is answered `release-not-published`), downloads the bundle and its
      attestation from the release's files (S17.10.2), and streams them to the server in its
      answer, the attestation first and then the bundle, each with its length, keeping
      neither. The server writes them to a folder of its own and checks them exactly as
      S11.10.3 says before anything is unpacked. **Courier is never trusted on whether a
      bundle is genuine**: one that does not check against its attestation is refused, whatever
      Courier said; a Courier that answers falsely can only keep a release from arriving. A
      release's date is when its attestation entered the transparency log, which the
      attestation itself proves (S11.10.5), never Courier's word.
8. **Status and alerts.** Every minute while the server is unlocked, the server asks Courier
   for its status. Courier's signed answer says whether it is locked, its version, and each
   job's last call and outcome. The server shows it (S19.9) and alerts admins (S12.11):
   1. **Courier is locked**: its store did not open with its key (S19.4.3), or it is still
      locked five minutes after the server handed the key;
   2. **Courier has not been heard from for 15 minutes**: it is stopped, down, or out of the
      server's reach;
   3. **Courier reached its daily send cap** (S19.7.3): once each day it is reached, the
      emails past it waiting in the outbox, naming the cap in force (Settings › Email's most
      emails a day, at most Courier's 200).
   4. **Courier runs another release** (S19.5.4): naming both and which to update.

   A job's own failures raise their source's alerts as they do without Courier: a price
   source, the explorer or node, email that cannot be sent, a release that could not be
   fetched (S12.11.1), each naming Courier when it is Courier that could not be reached.
9. **Settings › Courier**, a section of Settings (S16) after Connector: pairing (**The server
   reaches Courier at**; **Pair**, whose code is left for a Courier beside the server, never
   shown, and for one on its own shows while it can be used, beside a Courier paired now
   until it pairs another; Courier's fingerprint and this server's, its version, and while it
   runs another release both and which to update; when it was paired beside the server, or for one paired on its page
   **Confirm** once the fingerprints were compared, who confirmed and when; while the public
   URL is another than the one the pairing carried, **Links pinned to** with that one and a
   pill, *pairing again* for a Courier beside the server, *needs code* for one on its own
   (S19.7.3.2); **Unpair**), its
   state (*paired · unlocked*, *locked*, *silent*, when it was last heard from
   in its tooltip), when it was last heard from, why the last call to it failed, while a
   pairing waits or once it is paired, until Courier answers, as one of three pills:
   *unreachable* (nothing answers), *invalid* (what answers is not Courier, shows another
   certificate, or gives a bad answer: which one, and what to do, in its tooltip) or *refused*
   (Courier's own words in its tooltip), and **the hosts it reaches**, gathered from each source's
   settings, each with the section that sets it, its last call and its outcome: each enabled
   price source's hosts (Settings › Prices), the explorer or node (Settings › Bitcoin), the
   SMTP host (Settings › Email), and GitHub's, while downloads are on and a link is live
   (Settings › Linked Servers). Courier's credentials are shown in the sections that set them, never
   here.
10. **Packaging**:
    1. **The service**: `install/compose.yaml` and `install/compose.tls.yaml` carry the
       `courier` service, from the `moolakata-courier` image of the same version,
       `restart: unless-stopped`, read only, all capabilities dropped, no published port, its
       own volume, and its two networks (S19.3.2); the server joins `courier` too. The two
       share `courier-pairing`, a volume of their own for the folder they pair through, so
       they pair at the first start with no one handling a code (S19.5.2). On TrueNAS it is
       a third service in MoolaKata's own app (`install/compose.truenas.yaml`, and the app in
       TrueNAS's catalog, S17.8.3.1), with a dataset of its own and the same shared volume.
       A Courier installed on its own runs from `install/compose.courier.yaml`: the same
       service with no server beside it, its own volume, its port published and the host's
       address in `MOOLAKATA_COURIER_NAMES`. `docs/DEPLOY.md` §9 shows them all, how a Courier
       installed on its own is paired on its page, and how a household with no linked servers
       cuts the server's own route out.
    2. **Dev mode** (S17.7): `moolakata dev` runs a Courier from the checkout beside the
       server, paired and confirmed at its start through a folder the two share, as an
       install beside each other is (S19.5.2), whose providers answer from the canned
       price feeds and whose bitcoin job answers the stub source from a canned chain, dated
       from the server's clock (S17.7); dev mode never sends an email: with an SMTP host set
       or not, each one is kept in the outbox, written by the dev Courier from its templates
       and answered `rendered`, never sent, and opened as with no SMTP host (S19.7.3.4), so a
       developer can read every one.
       The wallets are read as soon as it answers.
    3. **No Courier**: a server with no Courier paired calls nothing but its linked servers.
       Prices are typed (S4.10), wallets are not read and say they wait for Courier, emails
       wait in the outbox (S16.2), and a linked server's release is uploaded rather than
       downloaded (S11.10.2.2); Settings › Courier says what each waits for.
