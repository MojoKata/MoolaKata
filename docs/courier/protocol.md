# The Courier protocol

How a MoolaKata server talks to the MoolaKata Courier it is paired with (requirements S19).
This document is the protocol's statement; the code that speaks it is
`web/server/src/moolakata/courier/` on the server's side and `courier/moolakata_courier/` on
Courier's. It follows the link protocol (`link-protocol.md`) wherever the two do the same
thing, so one reading covers both. **The server calls Courier, and Courier answers**: Courier
never calls the server, and the server answers nothing from Courier's address (S19.3.3).

**Terms.** The **link key** (Ed25519) is the server's own (`link-protocol.md` §2) and signs
every call; the **Courier key** (Ed25519) is made at pairing, kept beside the store, and signs
every answer; the **store** is Courier's SQLCipher database, which opens only with the **store
key** the server makes at the confirmation and hands over at every **unlock**; the **sealing
key** (X25519) is made in the store, its public half held by the server and given to browsers,
its private half the only thing that opens a **sealed box**; a credential's **bound host** is
the one host it may ever be sent to. Requirements S19 defines them in full.

**The calls at a glance.**

```
 MoolaKata server                                             Courier
   |  GET  /courier/hello                                       |  unsigned: {version, state, key}
   |----------------------------------------------------------->|
   |  POST /courier/pair  {version}  + MK-Courier-Code          |  once, while a code waits: answered
   |----------------------------------------------------------->|   {key, certificate, version}
   |                                                            |   + MK-Courier-Code
   |  POST /courier/unlock {key, make}                          |  the store key; at the confirmation
   |----------------------------------------------------------->|   `make`: answered {sealingKey,
   |                                                            |   sealingSignature}
   |  POST /courier/status {}                                   |  every minute: {locked, version,
   |----------------------------------------------------------->|   jobs, …}
   |  POST /courier/credential {setting, box, sealedAt, by}     |  a sealed box, filed bound to its
   |----------------------------------------------------------->|   host: {setting, host, sealedAt}
   |  POST /courier/<job> {…}                                   |  a job (prices, bitcoin, mail,
   |----------------------------------------------------------->|   release): its plain shape
   |  POST /courier/unpair {}                                   |  Courier deletes its store, keys
   |----------------------------------------------------------->|   and pairing
   every call but hello is signed by the server's link key; every answer by the Courier key;
   each call and each answer names its release in MK-Version (section 6)
```

## 1. Transport

1. **HTTPS on port 37376**, on the `courier` network Courier shares with the server alone
   (S19.3.2), at the address Settings › Courier names (`https://courier:37376` when empty).
   Courier listens from its start, with the certificate made then; at every path but
   `/courier/` it serves its page (section 8).
2. **The certificate is Courier's own**: self-signed, an ECDSA P-256 key, made at its first
   start and kept across pairings, good for 825 days, made again with the same key within
   30 days of its end, so its pin holds.
   The server pins it by the SHA-256 of its SubjectPublicKeyInfo, in hex: during pairing it
   takes the one it is shown and checks it against the `certificate` Courier's pairing answer
   names, under the code's HMAC (section 4.2); from then on it refuses any other
   (`certificate-mismatch`).
3. The server reaches Courier through its egress guard, which allows Courier's host by name
   for Courier's client alone, so a Courier on the loopback or a private address is reached,
   and no other client is let through to it (S13.5). Each call connects within 10 seconds,
   waits at most 20 seconds for each read, follows no redirect, and reads at most 20 MB of an
   answer, but a release's streamed files (section 4.7.4).
4. Calls are `POST`s of `application/json`, UTF-8, at most 2 MB (a 1 MB message, encoded,
   S19.7.3); `hello` is a `GET`. Answers are `application/json`, but a release's files
   (section 4.7.4). Courier answers a call of any other type with `type-unsupported`, and one
   past 2 MB with `call-too-large` before reading it.

## 2. Keys and fingerprints

1. Courier has three keys:
   1. the **Courier key** (Ed25519), made for every pairing code it takes, kept **beside**
      the store in `pairing.json` (mode 0600), so a locked Courier still signs its answers;
   2. its **certificate's key** (ECDSA P-256), made at its first start, in `tls/`
      (section 1.2);
   3. the **sealing key** (X25519), made with the store at the first unlock, kept **in** the
      store, so a copy of the volume opens no box without the store key the server holds.

   The server holds only their public halves. Courier's **fingerprint**, the one an admin
   compares and confirms, is its Courier key's.
2. The server signs its calls with its **link key**, the same key its linked servers know; a
   server without a link yet makes it at the first pairing.
3. A key's **fingerprint** is the SHA-256 of its raw 32-byte public key, in hex. The pairing code
   carries the server's whole; screens show the first 16 digits in four groups (`7a3e 19d0 c4b2
   66f1`).
4. Keys travel as their raw 32 bytes in unpadded base64url.
5. The Courier key signs the sealing key: Ed25519 over `moolakata courier sealing key`, a zero
   byte, and the sealing key's 32 bytes. A browser checks that signature, by the Courier key
   an admin confirmed, before it seals anything (S19.6.2).

## 3. Signed calls

1. A call carries these headers:

   | Header | Value |
   |---|---|
   | `MK-Courier-Key` | the server's link key, its public half |
   | `MK-Courier-Time` | Unix seconds |
   | `MK-Courier-Nonce` | 16 random bytes, base64url |
   | `MK-Courier-Signature` | Ed25519 over the lines below, base64url |
   | `MK-Version` | the server's release (section 6), also on `hello` |

   The signed text is these lines, joined by `\n`:

   ```
   MK-COURIER-1
   <method, upper case>
   <path>
   <SHA-256 of the body, hex>
   <time>
   <nonce>
   <Courier's fingerprint>
   ```

   Naming Courier's fingerprint means a call cannot be replayed against another Courier.
2. Courier refuses, with the codes of section 7: a call without these headers, a time more than
   **60 seconds** from its own clock, a signature that does not verify, a nonce it has seen from
   that key in the last two minutes, and a key that is not the paired server's (but at `pair`,
   section 4.2). A call's body is read whole (at most 2 MB) and checked against the signature
   before anything in it is used.
3. **Answers** are signed by the Courier key: `MK-Courier-Time` and `MK-Courier-Signature` over

   ```
   MK-COURIER-1-ANSWER
   <HTTP status>
   <SHA-256 of the answer's body, hex>
   <time>
   <the call's nonce>
   <the server's fingerprint>
   <SHA-256 of the call's body, hex>
   ```

   A refusal is signed too whenever the call carried a nonce and Courier is paired; only a
   refusal made before Courier has a key, or of a call with no nonce, is unsigned. The server
   reads no answer that is not signed by the Courier key it paired with (`answer-unsigned`), a
   refusal's included, so a service pretending to be Courier can say nothing the server acts
   on.
4. Every answer's body is one JSON object. Courier keeps nothing of a call once it answered it,
   but what its job keeps (S19.7), and its log names each call, its time and its outcome,
   never what it carried.

## 4. Calls

| Path | Signed | While locked | What it does |
|---|---|---|---|
| `GET /courier/hello` | no | answered | `{version, state, key}`: `state` is `unpaired`, `waiting` (a code waits for its server) or `paired`; `key` the Courier key's public half, once it took a code; nothing of what it holds |
| `POST /courier/pair` | the server's link key, and the code's HMAC | answered | the server finishes the pairing (section 4.2) |
| `POST /courier/unlock` | yes | answered | `{key, make}`: the store key; `make` at the confirmation (section 4.3) |
| `POST /courier/status` | yes | answered | `{locked, storeMade, wrongKey, version, certificate, jobs}`, and unlocked `limits` and `credentials` (section 4.4) |
| `POST /courier/credential` | yes | refused `locked` | a sealed box filed, or a credential forgotten (section 5) |
| `POST /courier/unpair` | yes | answered | `{unpaired: true}`, signed, then the store, the keys and the pairing are deleted |
| `POST /courier/<job>` | yes | refused `locked` | one of the jobs (section 4.6) |

### 4.1 The pairing code

An admin's **Pair** (Settings › Courier, the password again) makes a code, and so does the
server itself, once it is unlocked with no Courier ever paired and a folder shared with the
Courier beside it (S19.5.2): `mkc1.` and unpadded base64url of `{"f": fingerprint, "c":
secret}`, `f` the server's whole link-key fingerprint and `c` a random secret of 24 bytes in
base64url. It works once, for 24 hours; a new code withdraws the one before. The server keeps
only the secret's SHA-256 (hex), which is also the key of the pairing's HMACs:
`HMAC-SHA256(key = SHA-256(secret), text)`, in hex.

It reaches Courier one of two ways:

1. **The shared folder**, beside the server: the server writes it, one line, to `code` in
   the folder the two alone mount (`/var/lib/moolakata-pairing`, Courier's read only),
   whole or not at all (a temporary file renamed over it), mode 0644, and never shows it.
   Courier reads the folder every 2 seconds and takes a code whose SHA-256 is not the one it
   was last paired from. The server deletes the file once the pairing is made, or the code
   expires or is withdrawn; text there that is no code is passed over, said once in
   Courier's log. A folder the server cannot write is taken as none.
2. **Courier's page**, on its own: the server shows the code, and an admin pastes it into the
   page's form (section 8).

### 4.2 Pairing

1. Courier, given a code, makes a new Courier key, keeps it with the code's fingerprint, its
   HMAC key and the code's SHA-256 in `pairing.json`, and deletes any store and pairing before
   it, as Unpair would; its page then shows Courier's fingerprint.
2. While the code waits, the server calls Courier's address, every 15 seconds for a code an
   admin made and every minute for one it made itself: `hello`, over TLS
   it takes as it is shown and remembers; when `hello` answers `waiting` with a `key`, `pair`
   with `{version, address}`, signed by the link key for that key's fingerprint, with the header
   `MK-Courier-Code`, the HMAC of the call's signed text (section 3.1). `address` is the
   server's public URL (S16.1), or null with none. Courier refuses a link key that does not hash
   to the code's fingerprint (`code-server-other`), a missing or wrong HMAC
   (`code-secret-missing`), an `address` that is not one (`pairing-address-invalid`: http or
   https, a host and a path at most, 500 characters), and with no code waiting `code-used`.
3. Courier keeps the link key and the address, in `pairing.json`, as the one every link an
   email carries must be at (section 4.7.3), and answers `{key, certificate, version}`, signed by
   the Courier key, with `MK-Courier-Code`, the HMAC of the answer's signed text (section 3.3).
   The server checks the signature by the key `hello` named, the HMAC, that `key` is that key,
   and that `certificate` is the certificate it was served over (`certificate-mismatch`
   otherwise). It then records Courier's key, its certificate pin and the address it sent, and
   Settings › Courier shows Courier's fingerprint. Once the public URL is another than that
   address, the server pairs Courier again: beside it, by a new code left in the shared folder
   at once, as Pair leaves one; a Courier on its own is shown needing a code (S19.7.3.2). A pairing before it ends, as Unpair ends one, but Courier is not told:
   a new pairing at the same address is the Courier that was told already.
4. Until the first unlock, Courier answers the same server's `pair` again, an answer it lost;
   another server's it refuses (`code-server-other`). From the first unlock the code is gone.
5. **A pairing from the page is not trusted until an admin confirms it** (Settings › Courier ›
   Confirm, the password again, S19.5.2): until then the server calls nothing but `hello`,
   `pair` and `status`, and hands over no key, no box and no job. **A pairing from the shared
   folder the server confirms itself**, at once: no one but the two can have read its code.

### 4.3 The store key and the unlock

1. **At the confirmation** the server makes the store key (32 random bytes), keeps it as a
   secret (S14.4), and calls `unlock` with `{key, make: true}`, the key in base64url. Courier
   makes `store.db` with it, makes the sealing key inside it, and answers `{locked: false,
   sealingKey, sealingSignature}`. The server checks the signature (section 2.5) and keeps the
   sealing key; from then on it sends `make: false`, and a sealing key other than the one kept is
   refused (`answer-invalid`). A confirmation whose `unlock` does not reach Courier records
   nothing but the key, which the next one hands over again.
2. **Locked at every start**: Courier starts locked, and answers only `hello`, `pair`, `status`,
   `unlock` and `unpair`. The server's status call every minute (section 4.4) answers a locked
   Courier at once with `unlock`; Courier opens the store and keeps the key in memory only.
   `moolakata-courier lock` on its host locks it at once.
3. A key that opens no store is refused `store-key-wrong`; no store at all, with `make: false`,
   `store-missing`. Either leaves Courier locked and the server marks it, raising the alert of
   S19.8.1, until a key opens it or an admin pairs again.

### 4.4 Status

`status` answers `{locked, storeMade, wrongKey, version, certificate, jobs}`: whether
the store is shut, whether it was ever made, whether the last unlock's key opened it,
Courier's version, the SHA-256 of its certificate's key, and each job's last call
as `{name: {at, outcome}}`, `outcome` being `ok`, `failed`, the code of the job's refusal, or
an outcome the job names (mail's `try-again`, `refused` and `capped`). Unlocked, it also
answers `limits`, where each job's limits stand (`{mail: {sent, cap, capped, until}}`: the
emails sent in the rolling day, the cap in force (200, or the fewer the last `mail` call's
`most` asked for), whether it is reached and when it lifts), and
`credentials`, `{setting: host}` for each credential the store holds, never a value.
The server asks every minute while it is unlocked; it records when Courier was last heard from,
and alerts admins when Courier is locked (its store did not open, or it is still locked five
minutes after the key was handed over), has not been heard from for 15 minutes, or says its
daily send cap is reached (S19.8). It has Courier forget each credential its Settings section
no longer names the host of, or that was cleared (section 5.3). The server keeps each job's
last call only in this shape.

### 4.5 Unpair

`unpair` is answered `{unpaired: true}`, signed by the Courier key, and then Courier deletes the
store, its keys and its pairing; its certificate stays, and it goes on listening, for its page.
The server ends the pairing whether or not Courier could be told, forgets Courier's keys and
the store key, deletes the boxes still waiting, and takes away a code it left in the shared
folder (S19.5.5). Courier's page (section 8) and `moolakata-courier unpair` on its host do the
same on Courier's side.

### 4.6 Jobs, and how one is added

A job is one more call in Courier's registry (`courier/moolakata_courier/calls.py`), made only
while Courier is unlocked, answered in one plain shape the server checks before it uses
anything (S19.7). To add one:

1. Courier: a module in `courier/moolakata_courier/jobs/`, imported by its `__init__.py`, that
   registers `Call(name, run, job=True, hosts=…, typed=…)`. `hosts` names, from the call's body,
   the hosts the job may reach, and `typed` those of them an admin typed (the SMTP server, the
   explorer or node), which may be private addresses. `run(courier, body)` makes the call through
   `egress.Client(courier.guard, hosts, typed)` (with `plain=`, the typed hosts an admin chose
   plain HTTP for, the only ones reached without TLS), or `egress.connect` for a plain socket, and
   answers a JSON object, or raises `Refused(code, **values)` with the code of the one problem
   it is: its words are made from Courier's message table (section 7). A test holds each job's
   module to the hosts it declares.
2. This document: the job's call and answer in section 4.7, its codes in section 7.
3. The server: the call made with `courier.client.call(srv, peer, name, body)`, its answer
   checked field by field; the setting whose credential it needs registered in
   `courier.manage.CREDENTIALS` with the host its section names now; and its hosts added to
   Settings › Courier's list (`ui/courier.py`'s `HOSTS`).

### 4.7 The jobs

Prices are 4.7.1, bitcoin 4.7.2, mail 4.7.3 and a release's files 4.7.4.

#### 4.7.1 Prices

`POST /courier/prices` (S19.7.1, S4.4): one source, what is wanted, and up to 200 symbols.

```json
{"source": "tiingo", "want": "closes",
 "symbols": [{"symbol": "VTI", "class": "etf", "from": "2026-10-12", "to": "2026-10-14"}]}
```

1. `source` is a provider's name (`tiingo`, `massive`, `cboe`, `coinbase`); `want` is `closes`
   (each symbol's daily closes from its `from` to its `to`, both ISO dates), `latest` (its
   latest close, from the last ten days) or `quote` (its price through the day, for a source
   that quotes, S4.4.1). Each symbol names its class (S2.1); an option is named by its OCC
   ticker in the source's own form (`O:MSFT261120P00480000`). A call that names them otherwise
   is refused `prices-want-invalid` (what is wanted), `source-no-quotes` (a quote of a source
   that does not quote) or `prices-symbols-invalid` (its symbols), and one for a source Courier
   has no provider of `source-unknown`.
2. The job reaches the provider's hosts alone (the call's `hosts`), with its key, when it needs
   one, from the credential `priceKey:<source>`, sent only to the host it is bound to; one not
   held is refused `price-key-unset`, and one bound to another host `price-key-elsewhere`, each
   naming `host` and `bound`, the host it is set for, or null (section 5.4).
3. Each call the provider makes is counted against its rate limits in the store before it is
   made (S19.4.1). Courier never waits on a limit, and starts no call 25 seconds into the job,
   so it answers within a minute.
4. The answer has one entry a symbol, in the order asked:

   ```json
   {"source": "tiingo", "want": "closes", "answers": [
     {"symbol": "VTI", "class": "etf", "outcome": "ok",
      "prices": [{"price": "250.5", "time": "2026-10-13"}, {"price": "251.25", "time": "2026-10-14"}]},
     {"symbol": "VTIX", "class": "etf", "outcome": "not-listed"}]}
   ```

   | `outcome` | What it says |
   |---|---|
   | `ok` | `prices`: each `price` exact decimal text, each `time` a close's market day (an ISO date) or, for a quote, the moment it traded (ISO, UTC), with the source's `delay` in minutes |
   | `not-listed` | the source does not list the symbol, or does not serve its class (S4.2.2) |
   | `no-close` | the source lists it and has no close of it in the days asked, or no quote now |
   | `failed` | the source failed for it: `error`, worded for Settings (never a key), and `code` and `values`, its words' code and values (section 7) |
   | `limited` | the source's limits held it back: `until`, the moment they allow more (ISO, UTC); every symbol after it is answered the same |
   | `unasked` | the job's time ran out before it: asked again in another call |

5. The server checks each entry before it uses anything (S19.7.1): an entry for a symbol and
   class it did not ask for is ignored, and one asked for and not answered is not asked; a
   price is plain decimal text above zero, of at most 15 digits before the point and 18 after
   (S14.3); a close's day is inside what was asked and not after today, once each; a quote is
   one price at a moment no later than a minute past the server's clock and no older than 31
   days, with the delay the source declares. A value that fails fails its symbol's answer,
   named so as the source's last error; an answer of another shape fails the call.

#### 4.7.2 `bitcoin` (S19.7.2, S1.6.2)

The server derives each wallet's addresses and sends them a batch at a time, never a
descriptor, an extended public key or a derivation path. `courier/moolakata_courier/jobs/
bitcoin.py` reads the explorer or node; the server's side is `bitcoin/sources.py`.

1. **The call**: `{source, addresses}`, or `{source, test: true}` for Settings › Bitcoin's
   **Test**. `addresses` holds at most 1,000 mainnet addresses (the server sends 100 at a time);
   a bech32 one is answered in lower case. `source` is one of:

   | `kind` | Its other fields | Hosts it reaches |
   |---|---|---|
   | `esplora` | `url`: the API's address, `https`, or `http` for an own instance | the URL's host; typed unless it is `mempool.space` or `blockstream.info` or under them |
   | `electrum` | `host`, `port`, `tls`, `certificate`: the SHA-256 (hex) of the certificate an admin confirmed, or null | `host`, typed |
   | `bitcoinNode` | `host`, `port`, `tls`, `user`: the RPC user, `wallet`: the account's *Bitcoin node wallet*, needed for a read | `host`, typed |
   | `stub` | `at`: the server's moment, ISO 8601 with its offset | none: dev mode's canned chain (S17.7) |

   A typed host may be a private address (S19.3.4), and is reached over plain HTTP when its
   source says so (an Esplora `http` address, a node with `tls` false); every other call is
   HTTPS. A node's password is the credential `bitcoinPassword`, sent only to the host it is
   bound to (section 5.4).
2. **A read's answer**:

   ```
   {"height": 919402,
    "addresses": {"bc1q…": ["<txid>", …], …},
    "transactions": {"<txid>": {"height": 900100, "time": 1760070000,
                                "inputs":  [{"address": "bc1q…", "sats": 50000000}],
                                "outputs": [{"address": "3J98…", "sats": 20000000}, …],
                                "fee": 1000}, …}}
   ```

   `height` is the chain's (0 from an Electrum server for a batch no transaction touches,
   whose tip it is not asked for); a transaction's `height` and `time` (Unix seconds) are its block's,
   both null while it is unconfirmed or where the source names no block. Each input and output
   is `{address, sats}`: `address` null for a script that pays none (`OP_RETURN`, bare
   multisig) or an input the source cannot say (a coinbase, or someone else's coins a node's
   wallet does not hold), and an input's `sats` null with it; `fee` is the source's, or what
   the inputs less the outputs come to when every input is known, else null. An address asked
   that no transaction touches is absent. Courier lists a transaction under an address only
   when one of its inputs or outputs names it.
3. **How each is read**: Esplora, `/blocks/tip/height`, then `/address/<a>/txs` and its
   confirmed pages 25 at a time (`/txs/chain/<last txid>`). An Electrum server,
   `server.version`, `blockchain.scripthash.get_history` for each address's script,
   `blockchain.headers.subscribe` for the tip, `blockchain.block.header` for a block's time and
   `blockchain.transaction.get` for each transaction and every input's previous one, each raw
   transaction parsed and its id checked against the one asked for. A Bitcoin node,
   `listwallets`, then `loadwallet` or `createwallet` (watch-only, blank, descriptors), the
   batch's addresses not yet held imported with `importdescriptors` as `addr(<a>)#<checksum>`
   rescanned from timestamp 0 (the node answers once it has rescanned: Courier waits 10 minutes
   for it, and the server 11 for a node's read, every other call keeping 20 seconds; a rescan
   past that goes on in the node, and the next read finds the addresses held), `getblockchaininfo` (mainnet only), `listtransactions "*"` 500 at
   a time with watch-only entries, and `gettransaction` (verbose) for each transaction and each
   input's previous one the wallet holds.
4. **Test's answer**: `{height, server, certificate}`: the chain's height; an Electrum
   server's name from `server.version`, printable text of at most 100 characters, else null;
   and over TLS the SHA-256 of the certificate it presented, whether or not one is confirmed.
5. **The server's checks** (S19.7.2), before anything is used: `height` a whole number to
   10^8; each txid 64 lower-case hex digits; each transaction's height at most the chain's and
   its time from the first block's (1231006505) to two hours past now; every amount and fee
   whole sats of at most 21 million bitcoin, an output's always given and an input's whenever it
   names its address; only addresses asked for, each listed with transactions that touch it,
   and no transaction listed under none. A transaction read in two batches must agree in both:
   one may know an input's address and amount the other did not, and its place in the chain is
   the later read's. Anything else fails the whole answer, and the wallet's read with it.

The job's codes, one problem each: a call whose source or addresses are not whole
(`bitcoin-source-missing`, `esplora-address-missing`, `explorer-https-only`,
`node-host-missing`, `node-port-missing`, `node-tls-missing`, `node-user-invalid`,
`node-wallet-invalid`, `node-wallet-missing`, `certificate-not-sha256`, `stub-moment-missing`,
`bitcoin-addresses-not-mainnet`, `bitcoin-addresses-too-many`); the source's failure, what it did
not answer, refused or answered that does not read, or the guard's refusal of where it is
(`bitcoin-unread`, `bitcoin-batch-too-many`, `source-*`, `node-silent`, `electrum-*`, `rpc-*`,
and the guard's codes of section 7: its words name the source and the kind of failure, never an
address or an amount); an Electrum server presenting a certificate other than the one confirmed
(`certificate-untrusted`) or with none confirmed yet (`certificate-unconfirmed`), each with
`certificate`, the one presented; and the node's password not held (`node-password-unset`) or
held for another host (`node-password-elsewhere`), with `host`, the node's, and `bound`, the
host the password is set for, or null.

#### 4.7.3 `mail` (S19.7.3)

One email a call, from the outbox or Settings › Email's **Send Test Email**, as one of Courier's
templates and its values. Its words are codes of the message file
(`messages/messages.json`, S17.3.11), which `mail_templates.py` names with
the email's values; what each template takes, its kind and its values with each key's kind
and limit, is `courier/moolakata_courier/mail_schema.json`, which the server's image carries
too, and the server checks every email against it as it makes it (S19.7.3.4):

```
{id, host, port, security, username, address, most,
 message: {from, to, template, values, messageId, date}}
```

`id` is the email's own (`Email_…`, its outbox row's); `host`, `port`, `security` (`starttls`,
`tls` or `none`) and `username` (or null) are Settings › Email's; `address` is the server's, its
public URL (S16.1), or null when it has none; `most` is Settings › Email's most emails a day, from
1 to 200. `message` names `template`, one of Courier's, and `values`, an object of exactly the
keys the template takes:

| Template | Its values |
|---|---|
| `alert` | `name`, `title` (200), `about` (500), `fix` (60, the link's label), `link` (or null) |
| `alert-digest` | `name`, `alerts` (at most 100 entries, each `title` and `about`), `more` (the count past them) |
| `two-step-on`, `two-step-off` | `name`, `username`, `server` (the server's name) |
| `two-step-off-by-admin` | `name`, `username`, `server`, `by` (the admin's name) |
| `access-token` | `name`, `username`, `server`, `token` (its name), `until` (a day, `2026-12-28`) |
| `invitation` | `name`, `by`, `household`, `username`, `link`, `days` (1 to 30) |
| `reset-password` | `name`, `username`, `link`, `hours` (1 to 48) |
| `password-changed` | `name`, `username`, `revoked` (the access tokens revoked) |
| `email-change-confirm` | `name`, `username`, `link`, `hours` (1 to 168) |
| `email-changed` | `name`, `username`, `address` (the new one, 254) |
| `account-active` | `name`, `by` |
| `signup-confirm` | `name`, `household`, `link`, `hours` |
| `signup-approved` | `name`, `by`, `username`, `link` |
| `signup-declined` | `name`, `household` |
| `recovery-code-sign-in` | `name`, `username`, `left` (0 to 100) |
| `new-address-sign-in` | `name`, `username`, `address` (the network address, 100), `days` |
| `test` | `server` |

A text value is one line, its limit the number beside it (`name`, `by` and `username` 100;
`household` and `server` 60). A value is text, never HTML: Courier escapes it into the HTML
part, which is its own markup. A link is at most 2,000 characters and must be at the address
Courier holds: the address itself, or under it (`<address>/…`, `#…` or `?…`). Courier holds the
`address` its pairing carried (section 4.2); a call naming another, or naming one when the
pairing carried none, is refused `mail-address-changed`, naming the one held in `held` (null
for none), and the server keeps the email waiting, untried, for Courier to be paired again
(S19.7.3.2); a call naming none has its links checked against the one held, and with none held a
link is refused. Every subject
starts with `MoolaKata · `. Courier writes the message itself from the template, its text and
HTML parts, so a call carries one email to one recipient and no header of the server's choosing;
the message whole is at most 1 MB. Courier reaches `host` alone, a host an admin typed, so it may
be a private address (S19.3.4), connects within 10 seconds and waits 20 for each reply, verifies
TLS against the system's roots, signs in only over STARTTLS or TLS with the password bound to
`host` (section 5.4), and answers:

| Answer | When |
|---|---|
| `{id, status: "sent", reply}` | the SMTP server took it; `reply` is its reply to the message (`250 2.0.0 queued as …`); `again: true` when the id was sent in the last day already, so it is not sent twice |
| `{id, status: "try-again", reply, why, every}` | a refusal the SMTP server marks as passing (a 4xx reply), a sign-in it refused, a connection that failed or a wait that ran out; `every` when every email would meet the same now (the server out of reach, the sign-in), so the server tries the rest at its next run |
| `{id, status: "try-again", why, every: true, capped: true, cap}` | the daily send cap is reached: `cap`, the lower of 200 and the call's `most`, messages in a rolling 24 hours, kept in the store; nothing is sent until the day's count allows |
| `{id, status: "refused", reply, why}` | a refusal the SMTP server marks as lasting (a 5xx reply) |

Each `why` comes with `code` and `values`, its words' code and values (section 7).

`why` says it in words an admin can act on (*the SMTP server did not answer*). Courier keeps the
ids of the emails sent in the last day, and logs each one sent with its recipient, its
`Message-ID` and its time, never its subject or body, in `mail-sent.log` beside the store, for
30 days. Its refusals, one problem each: a call that does not make one email
(`mail-id-missing`, `mail-host-missing`, `mail-port-invalid`, `mail-security-invalid`,
`mail-most-invalid`, `mail-text-invalid` for its username or a header, `mail-address-invalid`,
`mail-message-missing`, `mail-not-an-email`, `mail-addresses-missing`, `mail-too-large`); its
template and values (`mail-template-unknown`, `mail-value-missing`, `mail-value-extra`,
`mail-value-too-long`, `mail-list-too-long`, `mail-value-not-text`, `mail-value-not-one-line`,
`mail-value-not-link`, `mail-value-not-count`, `mail-value-not-day`, `mail-value-not-list`,
`mail-values-not-keyed`, `mail-link-elsewhere`); `mail-address-changed`; `sign-in-needs-tls` (a
username with `security` none); and the password not set for `host` (`smtp-password-unset`) or
bound to another (`smtp-password-elsewhere`), `host` and `bound` naming both. The server fails an email
Courier refuses for its call's shape or values, without another try, but for
`mail-address-changed`, which waits. Dev mode's Courier (S19.10.2) never sends: it answers
every email `rendered`, as with no host.

**With no SMTP host** (S19.7.3.4) the email is kept in the server's outbox, and the server asks
Courier to write it: `mail` with `host`, `port`, `security`, `username` and `most` null, and
`address` and `message` as above, its From the household's own on this server. Courier checks
them as for an email it sends, with the same refusals, and answers `{id, status: "rendered",
eml}`: the message whole (RFC 5322), as it would send it. It sends nothing, keeps nothing,
counts nothing against the daily cap and logs nothing. The server takes the answer only whole
(its `id`, `rendered`, the message at most 2 MB of text, to the email's recipient, with a
subject) and keeps it beside the email for Open; a refusal of the email leaves it as its kind,
recipient and values.

#### 4.7.4 A release's files

While the server's downloads are on (S11.10.2.1), the server asks for the release a copy's source
runs: `POST /courier/release` with `{version, arch}`, the version a published release's
(`MAJOR.MINOR.PATCH`) and the architecture `amd64` or `arm64`. Courier reaches GitHub's hosts
alone: `api.github.com`, `github.com`, and those GitHub sends a release's file on to
(`release-assets.githubusercontent.com`, `objects.githubusercontent.com`).

1. Courier asks GitHub for the release by its tag (`GET
   https://api.github.com/repos/MojoKata/MoolaKata/releases/tags/v<version>`): none, or a draft,
   is refused `release-not-published`. Among the release's files it finds the bundle,
   `moolakata-<version>-<arch>.bundle.tar`, and its attestation beside it,
   `<bundle>.sigstore.json` (S17.10.2), with the size GitHub lists for each: no bundle is refused
   `release-bundle-not-built`, no attestation `release-attestation-missing`, and a bundle listed past 1 GB or an attestation
   past 1 MB `release-too-large`.
2. It downloads each from `https://github.com/MojoKata/MoolaKata/releases/download/v<version>/
   <name>`, following GitHub's redirects to the host that serves it, at most three, each to one of
   those hosts over https (S19.3.4). The attestation is read whole; the bundle's answer is opened,
   and its status and length checked against what GitHub listed, before anything is answered. An
   answer of GitHub's that is an error, not in the shape GitHub gives, sent elsewhere or not the
   size listed is refused (502) by the code of what went wrong: `github-unreached`,
   `github-release-http-refused`, `github-release-unread`, `github-release-shape-invalid`,
   `github-download-http-refused`, `github-download-size-mismatch`, `github-download-too-short`,
   `github-elsewhere`, `github-redirects-too-many`, `attestation-unread`, or the guard's codes.
3. **The answer is the files**, passed on as they arrive, never kept: HTTP 200 with
   `Content-Type: application/vnd.moolakata.courier-files`, chunked, and `MK-Courier-Time`. Its
   body is frames and files, each frame an 8-byte big-endian length and that many bytes:

   ```
   <frame: the head, JSON>   {"version", "arch", "files": [{"name": "attestation", "length": n},
                                                           {"name": "bundle", "length": m}]}
   <n bytes: the attestation>
   <m bytes: the bundle>
   <frame: the signature, JSON>  {"signature": <the Courier key's, base64url>}
   ```

   The signature is the Courier key's over an answer's signed text (section 3.3), the SHA-256 in
   it that of every byte before its frame, and the time `MK-Courier-Time`'s; a refusal before the
   files start is an ordinary signed answer. A bundle GitHub sends longer or shorter than it
   listed is cut off part-way: its chunks end with no last chunk and no signature.
4. **The server** writes each file to a folder of its own as it arrives, holding each to its
   ceiling and taking only the files it asked for at the lengths the head names; it checks the
   signature once every byte has arrived (its time checked against its own clock when the answer
   starts), and nothing more may follow it. An answer cut off, or one whose signature does not
   check, is taken as no answer (`unreachable`, `answer-unsigned`, `answer-invalid`). It then
   checks the bundle against its attestation itself (S11.10.3): Courier is never trusted on
   whether a bundle is genuine.

## 5. Credentials

1. **Sealed in the browser** (S19.6.2): an admin types a credential in the section that sets it
   with the password again; the browser fetches Courier's keys (`GET /ui/api/settings/courier`:
   `courierKey`, `sealingKey`, `sealingSignature`), checks the signature by the Courier key whose
   fingerprint was confirmed, and seals `{setting, host, value, sealedAt}` as an X25519 sealed
   box: an ephemeral X25519 key, HKDF-SHA256 over the exchange with the label `moolakata courier
   credential` and the setting's name as salt, AES-256-GCM with a random 96-bit nonce; the box is
   the ephemeral public key, the nonce and the ciphertext, base64url. It sends the box, the host
   and `sealedAt` to `POST /ui/api/settings/courier/credentials/{setting}`, which refuses a host
   other than the one the section names now (`host-changed`); a credential whose host is a field
   of the same section (`bitcoinPassword`, beside `bitcoinNodeHost`; `smtpPassword`, beside `smtpHost`) is sealed at that section's
   Save instead, for the host the save names, and carried in it as the setting's value `{box,
   host, sealedAt}`, refused with the save when it cannot be kept. The server stores the box,
   which it cannot open.
2. In the same request, once the box is kept, when its last status said Courier is unlocked,
   or else at its next check of an unlocked, confirmed Courier, the server calls `credential`
   with `{setting, box, sealedAt, by}`, `by` the admin who sealed it. Courier opens the box with
   the sealing key, refuses one that does not open (`box-unopened`: sealed for another Courier
   or another setting), one that names no setting (`credential-unnamed`) or is no box with its time
   (`credential-unsealed`), one whose setting is not the call's or whose time is another moment
   than the call's (`credential-other`; the same moment written another way, `Z` for
   `+00:00` or another offset, is the same), a price source's key (`priceKey:<source>`) that is
   not 8 to 200 characters with no spaces, the browser's own rule (`price-key-invalid`, S4.2.3), and
   one older than the credential it holds for that setting (`credential-older`), and files the
   value
   in the store **bound to the host sealed with it**, with who set it and when. It answers
   `{setting, host, sealedAt, filed: true}`. The server deletes that box, and only that one (a
   newer one sealed meanwhile waits for the next check), and records the credential as set, by
   whom and for which host; a refused box is deleted too, and the section names the refusal. A
   refusal in the request that sealed it is that request's answer: `price-key-invalid` at the Set
   Key dialog's field (`apiKey`), in the browser's words.
3. `{setting, forget: true}` deletes the credential held for a setting, as a host changed in
   Settings asks (S19.6.3): answered `{setting, forgotten}`. The server sends it once the save
   that changed the host, cleared the credential or removed its price source commits, and, as
   the backstop for a Courier away then, at its check for each credential `status` names
   (section 4.4) that its section no longer names the host of, or that was cleared there, but
   one whose box it handed over in the same check.
4. **Bound to one host** (S19.6.3): a job sends a credential only to the host it was filed for;
   a job that names another host for that setting gets none, and is refused by its job's code
   for a credential set elsewhere (`price-key-elsewhere`, `node-password-elsewhere`,
   `smtp-password-elsewhere`) naming both hosts.
5. No answer of Courier's carries a credential, none is written to its log, and the server never
   sends one back to a browser.

## 6. Versions

1. The protocol has no number: Courier ships with the server, in an image of the same version
   (S19.1), and the two are updated together, so each speaks only to its own release. Each call,
   `hello` too, names the server's release in `MK-Version`, and each answer Courier's, as the
   version string (`0.2.1`); a `-dev` build counts as its version. Courier refuses a signed call
   naming another release with `version-other` and HTTP 426, once its signature checks, naming
   both and which side to update, its own in `version`; one naming none is refused
   `call-version-unnamed`. The server refuses an answer of another release, a refusal and
   `hello`'s included, in its own words (`version-other`), so the admin learns which side to
   update. Only the link protocol spans releases (`link-protocol.md` §5).
2. Within a version, a message may gain fields: a receiver ignores fields it does not know, and
   a sender never relies on a new field being understood.
3. Settings › Courier shows Courier's version, and while it runs another release than the
   server's, both and which to update; admins are alerted (S19.8).

## 7. Refusals

A refusal is JSON `{code, message, values, parts}` with HTTP 403 unless the table says
otherwise, signed as section 3.3 says. `code` is the one problem it is, of the table below;
`message` is its words, made by that code and `values` from the message file
(`messages/messages.json`, its `courier.` code where Courier's words differ from another
program's; agents' formatter copied at its pin, requirements
S17.3.11); `parts` are the words in pieces, each value its own. The server tells admins of a
refusal in its own words, by its code, and Settings › Courier's routes answer a refusal of
Courier's own with Courier's code, words, values and pieces as they came.

| Code | When |
|---|---|
| `unsigned` | the signing headers are missing or malformed |
| `clock-skew` | the call's time is more than 60 seconds off Courier's |
| `bad-signature` | the signature does not match the key, method, path, body, time, nonce and Courier |
| `replayed` | the nonce was seen from that key in the last two minutes |
| `not-paired` | Courier is not paired |
| `paired-elsewhere` | the key is not the paired server's |
| `code-used` | a `pair` with no code waiting |
| `code-server-other` | a `pair` from a key the code does not name |
| `code-secret-missing` | a `pair` without the code's HMAC |
| `pairing-address-invalid` | a `pair` whose `address` is not a server's |
| `call-not-object` | the body is not a JSON object |
| `locked` | (423) the call needs the store, which is shut until the server's next unlock |
| `store-key-wrong` | the store does not open with the key |
| `store-missing` | there is no store, and the unlock does not make it |
| `credential-unnamed` | a credential call that names no setting |
| `credential-unsealed` | a credential call with no box or no time |
| `credential-other` | a box holding another setting or time than the call's |
| `box-unopened` | the box does not open with the sealing key |
| `credential-older` | Courier holds a newer credential for the setting |
| `price-key-invalid` | a price source's key that is not 8 to 200 characters with no spaces (section 5.2) |
| `price-key-unset`, `node-password-unset`, `smtp-password-unset` | a job needs a credential Courier does not hold: `host`, the one named, and `bound` null |
| `price-key-elsewhere`, `node-password-elsewhere`, `smtp-password-elsewhere` | a job names a host its setting's credential is not bound to: `host`, the one named, and `bound`, the host it is set for |
| `source-unknown` | a `prices` call names a source Courier has no provider for (section 4.7.1) |
| `prices-want-invalid`, `source-no-quotes`, `prices-symbols-invalid` | a `prices` call that does not want closes, the latest close or a quote; a quote of a source that does not quote; symbols not named whole (section 4.7.1) |
| `bitcoin-source-missing`, `esplora-address-missing`, `explorer-https-only`, `node-host-missing`, `node-port-missing`, `node-tls-missing`, `node-user-invalid`, `node-wallet-invalid`, `node-wallet-missing`, `certificate-not-sha256`, `stub-moment-missing`, `bitcoin-addresses-not-mainnet`, `bitcoin-addresses-too-many` | a `bitcoin` call whose source or addresses are not whole, each field by its own (section 4.7.2) |
| `bitcoin-unread`, `bitcoin-batch-too-many`, `source-address-too-many`, `source-silent`, `source-limited`, `bitcoin-source-http-refused`, `node-silent`, `electrum-closed`, `electrum-not-asked`, `electrum-request-other`, `electrum-refused`, `electrum-stopped`, `electrum-too-large`, `electrum-unread`, `rpc-not-imported`, `rpc-not-mainnet`, `rpc-refused`, `rpc-sign-in-refused`, `rpc-silent`, `rpc-http-refused`, `rpc-unread`, `rpc-wallet-too-many` | the explorer or node did not answer, refused, or answered what does not read |
| `certificate-untrusted`, `certificate-unconfirmed` | an Electrum server presented a certificate other than the one confirmed, or none is confirmed yet; `certificate` names the one presented |
| `host-not-the-jobs`, `host-is-ipv6`, `host-no-ipv4`, `host-refused`, `scheme-refused`, `encoding-refused`, `answer-too-large` | the guard stopped a job's call (S19.3.4): a host the job does not reach, an address it never reaches, a scheme other than https, an answer in an encoding it does not read or past its limit; a job passes the code on as its own refusal |
| `release-invalid` | a `release` that names no published version or no architecture a release is built for |
| `release-not-published` | GitHub has no published release of that version |
| `release-bundle-not-built` | the release has no bundle for that architecture |
| `release-attestation-missing` | the release's bundle has no attestation beside it |
| `release-too-large` | GitHub lists a bundle past 1 GB or an attestation past 1 MB |
| `github-unreached`, `github-release-http-refused`, `github-release-unread`, `github-release-shape-invalid`, `github-download-http-refused`, `github-download-size-mismatch`, `github-download-too-short`, `github-elsewhere`, `github-redirects-too-many`, `attestation-unread` | (502) GitHub could not be reached, answered with an error, in a shape it does not give, elsewhere than its own hosts, or not with the size it listed |
| `mail-id-missing`, `mail-host-missing`, `mail-port-invalid`, `mail-security-invalid`, `mail-most-invalid`, `mail-text-invalid`, `mail-address-invalid`, `mail-message-missing`, `mail-not-an-email`, `mail-addresses-missing` | a `mail` call that does not make one email, each part by its own (section 4.7.3) |
| `mail-too-large` | a message past 1 MB |
| `mail-template-unknown` | a `mail` call naming a template Courier does not have |
| `mail-value-missing` | a `mail` call's values lacking a key its template takes |
| `mail-value-extra` | a `mail` call's values holding a key its template does not take |
| `mail-value-too-long`, `mail-list-too-long` | a value past its limit, or a list of more entries than it takes |
| `mail-value-not-text`, `mail-value-not-one-line`, `mail-value-not-link`, `mail-value-not-count`, `mail-value-not-day`, `mail-value-not-list`, `mail-values-not-keyed` | a value of another kind than its template's, out of its range, or holding a line break |
| `mail-link-elsewhere` | a link not at the server's address Courier holds |
| `mail-address-changed` | a `mail` call naming an address other than the one Courier's pairing carried; `held` names it, null for none |
| `call-too-large` | (413, unsigned) a body past 2 MB, refused before it is read |
| `sign-in-needs-tls` | a `mail` call with a username and security `none` |
| `not-found` | (404) a method other than the call's, or a path outside `/courier/` |
| `call-unknown` | (404) no such call; `call` names it |
| `call-version-unnamed` | (426) the call names no release in `MK-Version`; `header` names it |
| `version-other` | (426) the call's release is another than Courier's; `server`, `courier` and `newer` name both and the newer, `version` Courier's |
| `type-unsupported` | (415) the call's body is not `application/json` |
| `call-failed` | (500) Courier could not answer the call; its log says why, and its answer names only the kind of failure |

The server refuses on its own side, calling nothing further: `unreachable` (Courier did not
answer at its address), `not-moolakata-courier` (the address does not answer `hello` as
Courier), `answer-unsigned` (an answer not signed by the Courier key, or at pairing without the
code's HMAC), `version-other` (an answer, or `hello`, naming another release than the server's,
section 6), `answer-invalid` (an answer that is not a JSON object, or a sealing key not signed
by the Courier key) and `certificate-mismatch` (a certificate other than the one pinned, or at
pairing one other than Courier's answer names).

## 8. Its page

A Courier installed on its own is paired on a page it serves on its listening address, at every
path but `/courier/` (S19.5.6), over the same TLS as the server's calls. It is HTML forms with
no JavaScript; every answer carries `Cache-Control: no-store`, `X-Frame-Options: DENY` and a
content policy that allows its own stylesheet and nothing else.

| Request | What it does |
|---|---|
| `GET /` | its status: not paired, waiting or paired, locked or unlocked, Courier's fingerprint and its server's, its version; and, while its actions are open, their forms |
| `GET /style.css` | its stylesheet |
| `POST /pair` | `code`, a pairing code (section 4.1): taken as section 4.2.1 says, answered with Courier's fingerprint to compare; one that is no code is refused (422) |
| `POST /unpair` | `confirm`, `UNPAIR` typed: Courier unpaired as section 4.5 says, answered with a redirect to `/`; any other text is refused (422) and nothing changes |

A form is taken only from the page itself (`Sec-Fetch-Site: same-origin`, or an `Origin` of the
address asked), else refused (403); at most 16 KB, else refused (413) before it is read; and only
in the first 15 minutes after Courier starts, else refused (403), so pairing or unpairing it there
takes a restart on its host. Five refused forms a minute from one address make it refuse that
address's forms for a minute (429). Any other path or method is answered 404.

## 9. The store's tables

`store.db` (S19.4.1) is made by the steps of `courier/moolakata_courier/store.py`, numbered by
`PRAGMA user_version`, each run once at the unlock that finds it missing. Its tables follow
`schema.md` as the server's do (`schema.md` §10): each row known by an `id` of its table's
prefix (`schema.md` §3), the key the code looks it up by a unique column beside it. The
record tables soft-delete, for auditability (`schema.md` §10): `deletedAt`, when, and
`deleted`, generated from it; a delete sets them and clears the secret the row held (a
credential's `value`, the sealing key's `private`), held exactly while the row is not deleted,
and every read skips deleted rows, every unique index leaving them out. The counters,
`ProviderCall` and `MailSent`, prune their rows instead.

| Table | Prefix | Columns | Holds |
|---|---|---|---|
| `SealingKey` | `SlKey` | `private`, `deletedAt`, `deleted` | the sealing key's private half (section 2.1), one a store not deleted |
| `Credential` | `Crdnl` | `setting` (unique among those not deleted), `host`, `value`, `sealedAt`, `setById`, `filedAt`, `deletedAt`, `deleted` | each credential, by the setting it is for, bound to its host (section 5): when the browser sealed it, the user the server named, when Courier filed it; one filed over it is the same row, changed, and one forgotten is deleted, its value cleared |
| `ProviderCall` | `PvCal` | `provider`, `at` | each call a price provider made, by its moment, kept for its longest limit's window (section 4.7.1) |
| `MailSent` | `MlSnt` | `emailId` (unique), `sentAt`, `reply` | each email sent in the last day, by the server's id of it, with the SMTP server's reply: what an email handed again is answered, and what the daily send cap counts (section 4.7.3) |
| `MailServer` | `MlSrv` | `most`, `deletedAt`, `deleted` | the most emails a day the server last asked for, one a store not deleted (section 4.7.3); the address its emails' links must be at is the pairing's, in `pairing.json` (section 4.2) |
