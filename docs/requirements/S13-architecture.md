# S13. Architecture

1. One HTTPS address. `/` redirects to `/ui`. `/ui/*` serves the app and `/ui/api/*` its API.
   `/link/*` is the linked-server API (S11). `/connector/*` is where the paired
   MoolaKata Connector posts its reports and files (S18.4.3). `/mcp` is the read-only
   endpoint for agents (S10.9). `/healthz` is the health check. `/demo` serves the clickable mockup (S12.9) to
   anyone, without signing in: it holds only sample data, runs in a sandbox with an opaque
   origin, and can reach neither the app's cookie nor its API. One process answers all of
   them on one event loop, so no request holds the loop with database, file or network work:
   that runs on a thread, and the loop only reads and writes the requests (a signed call's
   route, `links/gate.py`, as every other).
2. **Authentication**: server-side sessions for `/ui/api` (a random token stored hashed, in an
   HttpOnly, Secure, SameSite=Strict cookie, with an `Origin` check on every change; idle and
   absolute lifetimes are Settings). Signed peer requests for `/link` (S11.1), and the paired
   connector's signed requests for `/connector` (S18.4.3). None is accepted on another's
   path; `/mcp` takes only its access tokens (S10.9).
3. **Port 37373**, on all of the container's interfaces; the host's port mapping and firewall
   decide what reaches it. **Two listener modes**, one switch in `moolakata.toml`: **`proxy`**,
   plain HTTP behind haproxy, Caddy or nginx, which ends TLS (forwarded headers are trusted
   only from the configured proxy addresses, each the proxy's own address and never a whole
   private range, since anything else in it could pose as the proxy: a range refuses the
   start); or **`tls`**, its own
   HTTPS listener with HTTP/2 (forwarded headers ignored). Either serves a household:
   **`proxy`** behind its proxy, or **`tls`** with a certificate given in `[tls]` (on TrueNAS,
   one from System › Certificates, S17.8.3.2). Given no certificate, the server makes a
   self-signed one on first start and keeps it in the data directory (`tls/`, the key mode
   0600), which is for testing on a local network: browsers warn about it, and the pair is
   not encrypted, so it protects the listener, not the data, and the listener must read it
   before any key is entered (S15.1.7). A certificate given in `[tls]` is read at start: a
   renewed one takes effect at the next, which starts locked (S15.4). It names the server (`[server] name`) and
   `localhost`, and
   the names and addresses listed in `[tls] names`, which are how browsers on the network reach
   it; a change to the list makes it again, and so does a start within 30 days of its end or
   one that finds it isn't its key's, each time with the same key, which peers and the
   connector pin (S11.1.3): a new key is made only when none can be read. A daily task makes
   the same check while the server runs, and the listener serves a certificate signed again
   to its next connections, with no restart. Each file is written whole or not at all. A certificate named in `[tls]` lives wherever the
   admin keeps it. From a trusted proxy, `X-Forwarded-For`, `X-Forwarded-Proto` and
   `X-Forwarded-Host` are believed, and the client is the right-most address in
   `X-Forwarded-For` that is not a trusted proxy. `[server] host` sets the listening address,
   all interfaces by default.
   1. **The configuration** (`moolakata.toml`, or the same TOML in `MOOLAKATA_CONFIG`,
      S17.8) holds no secret, and these keys alone: any other refuses the start (S13.6).
      1. `[server] name`: the server's own name, `moolakata` by default, in its log, its
         self-signed certificate, each backup's manifest and the recovery phrase's sheet at
         the welcome and at a rotation (S15.4.4), which come before the database or without
         it. The name linked servers see is Settings › General's (S16.1).
      2. `[server] mode`: `proxy` (the default) or `tls`; `[server] port`, 37373 by default;
         `[server] host`, the listening address; `[server] trusted_proxies`, in `proxy` mode
         the proxy's own addresses.
      3. `[paths] data` and `[paths] backups`: absolute paths, set, the backups outside the
         data; `[paths] socket`, where host commands reach the running server (S13.6),
         `/run/moolakata/sock` by default; `[paths] pairing`, the folder it shares with the
         Courier installed beside it (S19.5.2), `/var/lib/moolakata-pairing` by default.
      4. `[tls] cert` and `[tls] key`, both or neither: a certificate and its key for `tls`
         mode; `[tls] names`, the names and addresses the self-signed certificate carries.
4. **Background tasks** in the server process: price refresh and the Watchlist's quotes (S4.4), bitcoin wallet reads
   (S1.6), link pulls (S11.4), option expiry (S3.6), backups (S14.6), sending email (S16.2),
   alerts and their daily summary (S12.11), document and statement reading (S9.8, S1.3, in its
   own worker process), the linked copies' sweeper (S11.9.4), and the check for statements
   overdue (S1.11.7) and a silent connector (S18.5), Courier's status every minute and the
   credentials waiting for it (S19.8, S19.6.2), the events host commands queue, taken
   every few minutes (S15.4.7), an hourly prune that removes expired sessions and one-time
   tokens (`schema.md` §4.4.1), and a daily look at the self-signed certificate (S13.3). Recurring transactions are found when they are shown (S7.5).
   Each records its last run and error, which Settings shows. They run in a thread pool and
   never block a request. Courier keeps each price provider's rate limits (S19.7.1); a task
   never waits more than five minutes on what they hold back, but ends and runs again once
   they allow (S4.4).
5. **Outbound calls** go through one httpx client with an **egress guard**, which allows two
   kinds of host and no other: **linked servers** (and this server's own link address, read
   behind a proxy for the certificate it presents, S11.1.3, which counts as public only when
   the system's roots verify it, never when it cannot be read), and **MoolaKata Courier**, at
   the address Settings › Courier names (S19.9), while one is paired or a pairing code waits
   for one. Every other call out (a price source, the
   bitcoin explorer or node, the SMTP server, GitHub for a linked server's release) is
   Courier's, made at the server's request (S19.7), so the server holds no client for any of
   them. The guard never allows loopback, link-local or cloud metadata addresses unless an
   admin allows one by name, and the only host allowed by name is Courier's, an address an
   admin types in Settings, for Courier's client alone: a link's address, which another server
   supplies, never is, even when its host is one of theirs. **MoolaKata does not support
   IPv6**: the guard reaches IPv4 addresses alone, dropping a name's IPv6 answers, and refuses
   a name with no IPv4 address and an address typed as IPv6; a host Settings names is refused
   at Save when it is typed as an IPv6 address; and every network an install makes has IPv6
   off (`enable_ipv6: false`, `docs/DEPLOY.md` §9), whatever the host's Docker turns on, so the
   server's routes are IPv4 alone. Every address a name resolves to is checked, and each call
   connects to an address the guard checked, never to a second lookup, so a name cannot change
   its answer between the check and the connection; a name with several IPv4 addresses is
   tried at each in turn until one connects. The guard sees only the server's own clients, not
   a library's own client or native code, so every dependency is audited for what it could
   reach on its own, each time a dependency changes (S17.2.1), and any switch that turns such a
   call off is thrown before the library is first used. Each call connects to each address
   within 10 seconds and waits at most 20 seconds for each read, and every answer is cut off
   past 20 MB, whether or not it announces its length, counted in the bytes it decodes to: only
   gzip and deflate are asked for, decoded by MoolaKata as they arrive, and an answer in any
   other content coding is refused. A release's files streamed from Courier are cut off as
   Courier cuts them, past 1 GB for a bundle and 1 MB for its attestation (S19.7.4). Courier's
   own client keeps the same rules for its own calls, IPv4 alone, the single lookup, the
   timeouts and the ceilings among them (S19.3.4), and so does the Connector's (S18.2.2).
6. **Stopping**: on SIGTERM the server ends every event stream, lets requests in flight finish
   for up to 5 seconds, and stops; a second signal stops at once. It doesn't wait for
   background tasks: a run it cuts off is made again once the server is back, a backup's
   part-made file cleared first. **A refused start**: when it
   cannot start for a reason only an operator can fix (a config file it can't use or with a key
   it doesn't know, a keyring it can't read, a certificate it can't load, a data directory
   another server is using), it says why in one `refusing to start:` line and exits 78
   (`EX_CONFIG`). The example compose files restart it unless it was stopped
   (`unless-stopped`), so it comes back after every reboot, locked: a server stopped by a
   shutdown stopped cleanly, and a policy of restarting only on failure would leave it down. A
   refused start is retried with Docker's back-off, which reaches once a minute, each try
   saying why in its one line, until an operator fixes the cause or stops it. **An
   uninitialized start**: with no keyring, the server comes up **uninitialized**: `/healthz`
   answers 503 `uninitialized`, `/ui` serves only the welcome (S12.14.1) and the routes it
   calls, and every other path answers 503, until the key is made (S15.4.4). **A locked
   start**: with no key anywhere (S15.4), the server comes up **locked**: `/healthz` answers
   503 `locked`, `/ui` serves only the locked screen, and every other path, `/link`,
   `/connector` and `/mcp` included, answers 503 `locked` with `Retry-After`, until an admin
   enters the recovery phrase (S15.4.3). What the phrase then cannot open (a database from a
   newer release) is refused at the unlock, with the reason in the log, and the server stays
   locked. `/healthz` answers 503 `re-encrypting` while a re-encryption runs at the unlock
   (S15.7.2) and `starting` between the unlock and readiness, while every path the locked
   server keeps closed answers 503 `server-not-started` with `Retry-After`, and `GET /ui/api/unlock` tells
   anyone who reaches `/ui` whether the server is uninitialized or locked, the fingerprint its
   keyring is wrapped under, the version, and, once unlocked, whether the first admin is still
   to be set up (S10.1.2). The image's own health check asks only whether the server answers,
   at the address `[server] host` binds (loopback when that is every interface):
   ready, starting, re-encrypting, locked or uninitialized, it is alive, so an orchestrator
   that waits for healthy containers (TrueNAS's catalog among them) lets it wait for its
   phrase; whether it is ready is `/healthz`'s answer, for an uptime monitor. `/healthz` and the
   unsigned `hello` of `/link` and `/connector` answer whoever reaches them, so they name no
   release: the version is on signed answers and signed-in screens, and in `GET /ui/api/unlock`
   and the app's asset paths wherever `/ui` is reached. **Host commands**
   (`keys unlock`, `keys break-glass`, `db backup`, S15.4.7) reach the running server over its Unix
   socket, `/run/moolakata/sock`, in a 0700 directory of the server's account on a tmpfs
   (`web/.dev/` in dev mode), never over the listener.
7. **Security policies**. One place for the rules every request
   passes through; other sections refer here.
   1. **Sessions**: a 256-bit random token in a cookie named `mk_session`, `HttpOnly`,
      `Secure`, `SameSite=Strict`, `Path=/ui`, stored as its SHA-256. A new token at sign-in
      and at every change of privilege (two-step passed, made admin), so a token from before
      sign-in never works after it. Idle lifetime 8 hours and absolute 30 days by default
      (Settings › Sign-In and Sessions). Signing out, a password change and deactivation end
      every session of that user at once; a request already running is answered as it began,
      and the next is refused (401). The cookie's `Max-Age` is the absolute lifetime, so
      a browser restart keeps the session. After a password change, the browser that made it
      gets a new session, its old one ending at once with the others. Its tabs make the swap
      safe, every request going through the browser's API client: the changing tab tells the
      others of the change first, over a channel of the browser's own; each tab holds every
      request asked for from then and lets those in flight finish, then answers; the change
      goes once every tab has answered, or after 5 seconds, so a closed or frozen tab cannot
      hold it. Its answer sets the new cookie; the changing tab then tells the others it is
      done, and each sends what it held with the cookie the browser now holds (a tab told of
      a change that never says it is done goes on after 30 seconds). The changing tab's live
      stream (S12.6) closes before the change and opens again on the new session; another
      tab's goes on as the new session's. Accepting an invitation signs in, and a reset does
      not. The new
      token at a change of privilege starts its own absolute lifetime.
   2. **Re-authentication**: changing the password, the email address or two-step, an admin
      resetting another user's two-step (S10.1.6.4), making an access token, creating a linked
      copy's access key, resetting a linked copy, sharing with a linked server, pairing,
      confirming or unpairing the connector or accepting its new address (S18.2.4.4), pairing,
      confirming or unpairing Courier (S19.5), uploading a release without its attestation (S11.10.2.3),
      sealing a Connection's credentials or changing its server's address, sealing a
      credential for Courier in Settings (the SMTP password, the node's password, a price
      source's key, S19.6.2), changing the
      SMTP host or the public URL, changing Settings › Network, changing who is in Admins,
      re-encrypting, removing a copy (which also asks for the phrase, S16.13) or forgetting a
      previous key, pruning files, removing orphan files, and opening a written email each need
      the password again if it was last given more than 10 minutes ago.
   3. **Passwords**: argon2id (64 MiB, 3 passes, parallelism 1), the minimum length of
      S16.5, at most 1,024 characters, and no other rules. Checked against a shipped list of
      the 100,000 most common passwords, which are refused. A password is checked, and a new
      one hashed, outside any write to the database (sign-in, re-authentication, the first
      admin's setup, an invitation accepted, a change, a reset, sign-up and a reactivation
      request), and at most two passwords are hashed or checked at once: one past them waits
      up to three seconds, then is answered 429 with a `Retry-After`.
   4. **Cross-site requests**: `SameSite=Strict` plus an `Origin` check on every request
      that changes something; a missing or foreign `Origin` is refused with 403. No CORS: the
      API answers only its own origin.
   5. **Rate limits**, per client address and per user, answered with 429 and a
      `Retry-After`:
      1. sign-in, two-step codes, re-authentication, the current-password check, a reactivation
         request, a phrase checked in Settings (**Verify key** and the others, S15.6.5) and
         the unlock (S15.4.3): the failures S16.3 sets (10 by default) within 15 minutes lock
         **the address they came from** for the length S16.3 sets (15 minutes by default),
         whoever they named, and so do as many password-reset requests; the unlock, with the
         database not yet read, uses the defaults;
         an attempt still being checked counts toward them, so attempts sent at once are
         refused unchecked once they and the failures reach it; IPv6 is not supported (S13.5),
         so an IPv6 address counts as one address, its own, never with its neighbors; a username that keeps failing, from anywhere, is only slowed (half a second per
         failure past the third, up to five), never locked, so nobody can lock an admin out
         from afar (S10.1);
      2. linked copies' access keys: S11.9.3.3;
      3. the API: 600 requests a minute per session; uploads: 60 files an hour per user;
      4. `/mcp`: 60 calls a minute per token (S10.9.4); `/link`: 60 calls a minute per link,
         counted only once a call's signature checks, so a call naming a linked server's key
         costs that link nothing unless that server signed it; a call that fails its checks, a
         stranger's join and the hello count 60 a minute against their address instead, and an
         address past them is refused before its call is checked; `/connector`: the same, 60
         calls a minute for the paired connector, its files counted against the upload limit
         above. All of it is checked on a call's headers, before a byte of its body is read.
      5. The counters are held in memory: a restart clears them, and each is dropped once what
         it counted has lapsed.
   6. **Request limits**: JSON bodies up to 1 MB (a linked server's up to 20 MB,
      `docs/link-protocol.md` §1.4); uploads up to the sizes in Settings (25 MB by default): a
      document up to S16.10's, a statement or other import file up to S16.8's, and a file the
      connector posts, a statement, up to S16.8's; a document a linked server delivers up to the
      largest document Settings allows, sealed (link protocol §1.4); at most 100 MB of uploads in
      flight per user (never less than that largest sealed document), past which 429, while one
      upload past it alone is refused for its size (413), never told to wait, and
      256 MB for every caller together, past which 503 with `Retry-After: 30`; and request
      headers up to 16 KB. An upload to the app's API (a form's file, or any body past
      64 KB) has its session checked on its headers, before a byte of its body is read:
      without a live one it is refused (401), and the user it names is the one it counts
      against. The connector's and a linked
      server's uploads are counted as they are read, never by the length a call declares: a
      signed call's body is read only once its signature, over the hash the call names,
      checks out (`docs/connector/protocol.md` §3.2, `docs/link-protocol.md` §3.2), so the key
      a call names is never charged for a body its holder didn't sign. A link's `join` and the
      connector's `pair` take a body of 16 KB and 64 KB at most. Each upload's
      type is checked from its content, never its name (S9.1), and an upload is held in memory,
      never spooled to a temporary file, but a release's bundle an admin uploads (S11.10.2.2):
      the request's whole body, up to 1 GB, written as it arrives to the server's own folder
      for it, as Courier's download of one is (S19.7.4), and so counted in no upload in
      flight; one at a time for each link, its session checked before a byte is read. An import waiting for its mapping or its check (S1.3)
      counts against its user's uploads in flight while it waits: past them, the user's
      oldest waiting upload is let go, and its dialog asks for the file again. Closing the
      dialog lets its upload go at once.
   7. **Response headers** on every response, refusals included: the CSP of S17.3.3,
      `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`,
      `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`,
      `Permissions-Policy` denying camera, microphone, geolocation and payment, and
      `frame-ancestors 'none'`. In `tls` mode, `Strict-Transport-Security` for a year. Document
      and statement files, a linked household's among them, are served with
      `Content-Disposition`, their checked type, and a `sandbox` CSP, so a PDF can't run script
      in the app's origin. `/demo` has a CSP of its own: `sandbox allow-scripts allow-popups`,
      inline script and style allowed (the mockup is one file), and `connect-src 'none'`.
   8. **Errors** never include a stack trace, a SQL statement, a path on the host or a secret.
      Each error carries an id that is also in the log, with its status and code, refusals
      included, so an admin can find the detail.
   9. **Logging**: no amounts, names of accounts or payees, secrets, tokens or passwords; user
      ids, record ids, routes and outcomes only (R3.8). Sign-ins, failures, lockouts and every
      admin action are logged and recorded in Activity. A problem answered is logged by its
      error id, status and code: a server error (5xx) as a warning, every other as info.
      A request whose client left before its answer was sent (a page load cancels what the
      last page was still loading, its live stream among it) is logged by its access line
      only, never as an error.
      Statement logging (SQLAlchemy's echo, a
      slow-query log) is never turned on: the database key travels in the `PRAGMA key`
      statement, and a logged statement would hold it. The engines hide statement parameters
      from their errors, so a failed write logs no value, and a linked server's own message is
      kept in the log, never copied into an alert or an email, but for its reason for refusing
      a change this server sent, shown with its HTML tags stripped and only as one printable
      line of up to 200 characters (S11.7, `docs/link-protocol.md` §7). A value it sent that
      this server's own reasons quote (a change's sequence, a document's id, the protocols it
      speaks, an error's words) is quoted by the same rule, or not at all.
   10. **TLS** (in `tls` mode): TLS 1.2 and 1.3 only, with the server's default modern cipher
       suites; HTTP/2.
   11. **Supply chain**: Python dependencies pinned with hashes in `uv.lock`; the image built
       from a base pinned by digest, which moves with each release and between releases when
       Debian or Python publishes a fix for something the image uses (S17.8.5), since the
       same digest always gives the same packages. Browser libraries are vendored
       (S17.3.1) and adopted only through one gate, which is what stands against a
       compromised release upstream: a version is taken only after a 14-day cooldown (most
       malicious releases are found and pulled within days), its download must match the
       registry's integrity hash, its provenance must verify where the package publishes it
       (and a package that published it before may not stop), and the diff of the files the
       browser loads is reviewed before the commit. The hash kept in `manifest.json` records
       exactly what was adopted and refuses a tarball changed afterwards; it does not judge a
       release.
8. **API conventions**, for `/ui/api` and, where they apply, `/mcp`.
   The OpenAPI document is generated from the routes (R3.9); `docs/api.md` says how to use
   `/ui/api` and `/mcp`.
   1. **Resources and methods**: plural nouns (`/ui/api/accounts`, `/ui/api/accounts/{id}`).
      `GET` reads. Records are made, changed and deleted through one route, the save
      (S13.8.11): a kind of record it takes has only its reads and its actions, an action
      that is not a change of fields being a `POST` to a verb under the resource
      (`/ui/api/links/{id}/pull`). A `POST` makes something of its own only where no
      record's draft can: an upload (a document, a statement), signing in and the first
      start's steps, pairing a linked server or the connector. The app is the API's only
      caller.
      1. **`DELETE`** soft-deletes (`schema.md` §4) and answers 200 with
         `{deleted, parent}`: `deleted` is what went (its id, or a pair's two keys joined by
         a slash, its `deletedAt` and its version), and `parent` is what it belonged to as it
         now stands (an item, when one of its valuations goes), or `null` for a record that
         belongs to nothing. A client may ignore `parent`. Signing out (`DELETE
         /ui/api/session`) answers 204.
   2. **Names and values in JSON**: field names camelCase, as in the database (`schema.md`
      §1); `/mcp`'s tool names and arguments are snake_case, as MCP tools' are (S10.9.5), and
      its answers' fields camelCase. Ids are the prefixed strings of `schema.md` §2. Dates are `YYYY-MM-DD`; timestamps
      are RFC 3339 in UTC (`2026-10-12T14:05:00Z`, S14.9). A field with no value is `null`,
      never left out.
      1. **Numbers are exact JSON numbers.** Money (`1234.50`, two places), quantities and
         prices (to their own scale, S14.3) and the ratios the server works out (a percentage,
         a rate, years) are number literals written with their own digits and always a
         decimal point, so `10` shares is `10.0`; a whole number with no decimal point (a
         count, a year, a version, an amount of bitcoin in sats, S1.6.4) is an integer. The
         server never writes a binary float, nor a zero with a sign (`0.00`, never `-0.00`,
         here and in its exports and sentences).
      2. **Each is declared** in the OpenAPI document as `"type": "number"` with
         `"format": "money"` or `"decimal"`, and the browser's types (S17.3) mark it as an
         exact decimal.
      3. **One edge on each side.** The server writes and reads JSON only through its exact
         encoder (`moolakata/exactjson.py`): the API's responses, the live stream, MCP and
         `/link`. The browser reads it only through `parseJson`, which makes every number with a
         decimal point an exact decimal (S12.12).
      4. **Requests** send amounts the same way, as exact numbers. A decimal string, as a form
         field gives it, is accepted too; more places than a field allows is refused.
   3. **Errors** are `application/problem+json` (RFC 9457): `type`, `title`, `status`,
      `detail`, the error id of S13.7.8, and `errors`, a list of `{field, code, message}` so
      the UI shows each refusal at its field (R3.7); a save's errors also name the record
      (`id`, S13.8.11). Codes are stable strings
      (`key-too-short`, `share-not-allowed`), listed in the OpenAPI document.
   4. **Status codes**: 200, 201 with `Location` (where the record made is read: its own path
      where it has one, otherwise the list or the record that holds it; a 201 whose record
      nothing reads names none), 202 for work that continues (S13.8.7),
      204 for signing out and changes that answer nothing, 400 for a malformed request, 401
      when not signed in, 403 when not allowed, 404 for what doesn't exist *or* isn't visible
      to the caller (never revealing which), 409 for a conflict, 412 for a stale version, 413,
      415, 422 for a valid request that breaks a rule, 428 for a change sent without its
      version, 429, 502 when a server MoolaKata calls (a linked server, a price or wallet
      source, the mail server) can't be reached or fails, and 503 while the server is
      starting or a linked copy is locked.
   5. **Lists**: every list takes `?offset=` (0 by default, any row of the list) and
      `?limit=` (500 by default, at most 1000) and answers `{items, total, offset, limit,
      cursorToken}`: the rows from `offset`, how many the caller can see in all, where they
      start, and for a list read from the database its cursor. The data grid fetches a long
      list a block of 100 rows at a time as they come into view, its scrollbar sized by
      `total` (S12.20.1). Sorting with `?sort=field` or `-field` on the fields each list
      declares; filters as named query parameters. A list a screen holds whole (a household's
      accounts, Holdings) is read the same way, its `items` taken whole, with no cursor.
      1. **One result.** A query (its filters, sort and grouping) read once is a result. Its
         first answer's `cursorToken`, opaque to the caller, goes back with each later block
         as `?cursorToken=`, and the server reads only the rows that first read found: it
         marks the highest id the result held, and ids sort in the order their rows were made
         (docs/schema.md §2). Rows that arrive meanwhile shift no block and leave `total` as
         it was. A row changed or deleted meanwhile still can shift one; the grid sees it where
         a block meets one it holds (S12.20.1.1). A cursor the server didn't give is refused
         (400 `cursor-invalid`). Another filter, sort or grouping, or the reload tool, starts a
         new result.
      2. **Out of date.** A long list has a `…/newer` check that takes its filters and the
         result's `cursorToken` and answers `{outOfDate}`: whether rows its query keeps arrived
         since. A screen asks it when the live stream (S12.6) says the list's data changed.
      3. **Column filters.** A list read a block at a time takes its grid's column filters
         (S12.20.17) as `?filter=`, a query document in JSON, a strict subset of MongoDB's:
         `{"payee": {"$contains": "whole"}, "amount": {"$gte": 10, "$lte": 50}}`.
         1. **Fields.** A key names a field the list declares as it declares those it sorts
            by; `{"field": value}` is `{"field": {"$eq": value}}`, and several keys must all
            hold. A date of a moment (Activity's When) is the day it falls on in the person's
            time zone; a field may be one worked out as it is read (Activity's Action), each
            list saying what of it a text operator matches.
         2. **Operators.** `$eq`, `$ne`, `$gt`, `$gte`, `$lt`, `$lte`, `$in` and `$nin`; `$all`
            for a field of several values (tags), every one there; `$contains`, `$startsWith`
            and `$endsWith` for text; `$period` for a date, one of the periods (`today`,
            `last7Days`, `last30Days`, `thisMonth`, `lastMonth`, `thisYear`, `lastYear`) on the
            person's today in their time zone (S14.9.2); `$not` around a field's operators. Text
            compares with case and accents ignored unless `"$exactCase": true` sits beside the
            operator. `null` is no value: `{"$eq": null}` keeps the rows with none, and
            `$in` may hold it (a nullable boolean not set). A choice of a category holds the
            rows of its subcategories too.
         3. **Logic.** `$and`, `$or` and `$nor`, each a list of documents, nested at most four
            deep. A row with no value fails every operator but `$eq: null` and those it is
            negated by (`$not`, `$ne`, `$nin`, `$nor`).
         4. **Refused** (400 `filter-invalid`): a field the list doesn't declare, an operator
            not above or not of its field's kind, a value not of the field's kind, a document
            nested deeper, and anything else MongoDB has (`$regex`, `$where`, `$expr`).
         5. **The grid's.** A column's filter is one field's operators; Negate wraps them in
            `$not`; an amount's Either sign is an `$or` of the two ranges (`$nor` negated); the
            column filters in force are one document, several under `$and`. Every filter must
            hold with the list's search and its named filters beside it. The same document is
            the cursor's and the `…/newer` check's.
      4. **Type down.** A list read a block at a time that a picker or a menu shows has a
         `…/find` check: with the list's filters and cursor, a `prefix` and the place `after`
         which to look, it answers `{at}`, the place in the list's order of the first row after
         it whose words (the field the list names for them) start with the prefix, case and
         accents ignored as text filters ignore them, or `null` where none does (S12.20.18.3).
   6. **Versions**: each record has a `version` that goes up with every save of what a person
      edits. A field only the server writes counts its changes elsewhere, and one nothing
      watches counts none, so a change is checked only against the counter governing what it
      writes: the server's writes of other fields never make it stale. A change or a delete
      through the save names the version with each op (S13.8.11); a `DELETE` of a record with
      a version sends the version it was made against in `If-Match`:
      1. without it, the change is refused with 428 `version-required`;
      2. with a stale one, it is refused with 412 `record-version-stale`, carrying the record as it is
         now (`current`) and its `version`, for a caller that starts again from it; the
         browser's dialogs reload (S12.15.5);
      3. with the current one, it is applied and the version goes up with what it changed.

      Pure relations, two keys and nothing of their own (a user in a group), have no
      version. A secret (a password) is
      written with the record it belongs to, a setting's among them, and never read back. A
      test walks every route and fails when a change skips its version or a `DELETE` answers
      another shape.
   7. **Long work** (an import, a statement read, a projection run, a reset copy) answers
      202 with a job resource (`/ui/api/jobs/{id}`: state, progress, result), and the live
      stream announces its end (S12.6).
   8. **Idempotency**: the save (S13.8.11) may carry `Idempotency-Key`; a repeat within 24
      hours returns the first answer. Imports are idempotent by their content (S1.3).
   9. **Versioning**: `/ui/api` is served with the app and changes with it, so it carries no
      version; the OpenAPI document states the release. `/link` is versioned in its protocol
      (`docs/link-protocol.md`), `/connector` by nothing, the connector speaking only to its own
      release and each call naming it (S18.4.3), and `/mcp` by the protocol version the
      client and server agree on.
   10. **Visibility**: every read goes through the caller's shares (S10.3) and the soft-delete
       views (`schema.md` §4.2). A list never counts or hints at what the caller can't see,
       but for a category's uses, counted and never named, so it can be cleared (S12.2.6).
   11. **The save** (`POST /ui/api/save`): a form's draft (S12.15) in one request,
       applied in one database transaction or not at all.
       1. **The request** is `{ops, confirmation}`. Each op is `{op, entity, id, version, fields}`:
          `op` is `create`, `update` or `delete`; `entity` the record's prefix (`schema.md`
          §3); `version` the one the record was read at, for an update or a delete (S13.8.6);
          `fields`, for a create, every field, and for an update only those changed, put onto
          the record as it is before the whole record is checked. A set of pairs (a gift's
          people, a transaction's tags) is sent on the record that holds it as
          `{add, remove}`. A save holds at most 1000 ops, within the request limit of
          S13.7.6.
       2. **Ids.** A create names its record's id, made in the browser (`schema.md` §2). An
          id of the wrong prefix or form, one whose time is more than a day from the server's
          clock ("this computer's clock is off by more than a day"), or one already taken is
          refused at its field with 422. Every other id a save names is checked against the
          prefix of what it refers to, refused the same way.
       3. **Applying.** Creates come first, then updates, then deletes, with foreign keys
          checked at the commit, so the order of the ops can't break a reference. Each op is
          checked by its kind: shares (S10.3), rules, versions.
          Deleting a record deletes what is deleted with it (`schema.md` §4).
       4. **Refusals.** Every op is checked and every refusal gathered before the transaction
          rolls back, each error naming its record's `id` beside its `field`, `code` and
          `message` (S13.8.3). A stale version anywhere refuses the whole save with 412
          `record-version-stale`, listing each stale record as it stands.
       5. **Questions.** A change that asks first is gathered with the others; the save rolls
          back and answers 409 `confirmation-needed` with `confirm`, a list of
          `{recordId, code, text, values, parts, answers}`: the record it is about, the
          question's code, `question.<subject>-<change>`, its words and its values in pieces
          (S12.15.4), and the answers it offers, each `{code, text}` of a small shared set
          (`answer.change-it`). Sent again with `confirmation`, a list of
          `{recordId, code, answer}`, it goes ahead when every question it raises is answered
          there with an answer it offers; one not answered so is asked again. The server keeps
          nothing between rounds: a question is matched by its record and code, asked once per
          record and code in a save, and a round lists only the questions not yet answered.
          Cancel is never an answer: it sends nothing. Every answer is one the server acts on:
          1. `question.filed-gains-changed`, a write moving a filed year's realized gains
             (S2.8.2): `answer.change-them` makes it and lists it on the tax book;
             `answer.import-it`, offered in its place at a statement's review, imports it so.
          2. `question.reconciled-changed`, a transaction of a reconciled period changed
             (S1.11.6): `answer.change-it` changes it.
          3. `question.reserve-ended`, a line that stops keeping a balance it holds (S7.10.3):
             `answer.change-it` ends it, an envelope's money staying in the envelope.
          4. `question.reserves-ended`, a budget's reserves turned off while some hold money
             (S7.1.4): `answer.change-them` takes every target off.
          5. `question.plan-gifts-deleted`, a gift plan with gifts deleted (S7.7.5):
             `answer.delete-them` deletes them with it.
          6. `question.gifts-left`, a giver leaving a plan with gifts of their own in it
             (S7.7.5): `answer.leave-them` leaves them with the plan.
          7. `question.picks-dropped`, a trade whose lots a later sale picks changed (S2.3):
             `answer.change-it` drops the picks, the sale taking its lots by its method.
          8. `question.set-deleted`, an assumption set projections name deleted (S6.3.2.3):
             `answer.delete-it` deletes it, the projections following the default.
          9. `question.active-replaced`, below: `answer.replace-it` turns the other off.

          The checks that span records (a transaction's parts adding up to it) and
          `question.filed-gains-changed` are judged once the save's other questions are
          answered, on everything it does, never on what is left of it while a question waits;
          the latter is asked of the save's first record. A route outside the save that moves a
          filed year's gains answers 409 `confirmation-needed` with that question, and goes ahead
          when sent again with its code in the `X-MoolaKata-Confirm` header. A step of its own
          that asks first does so in the same shape: `POST /ui/api/projections/{id}/activate`
          answers 409 `confirmation-needed` with a `question.active-replaced` question for each
          active projection it would turn off (S6.7.1), and goes ahead when sent again with
          each of them answered in `confirmation`.
       6. **After the commit**, the live stream's events (S12.6), alerts and the work that
          follows a change run once for the whole save, and Activity records each change.
       7. **The answer** is 200 with each record the save touched: its id, its new version
          and the record as read, or, for a delete, what went (S13.8.1.1).
