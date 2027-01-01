# S16. Settings (admins)

One screen with a section list on the left, **General first** and selected when Settings opens.
Each section has its own help guide. In the order below, except Storage (17), which follows
Backups, Connector (18), which follows Linked servers, Bitcoin models (19), which follows Tax
tables, Past returns (21), which follows Bitcoin models, and Courier (20), which follows
Connector; 15 is not a section:

1. **General**: server name (shown to linked servers), the **household name and avatar** (a
   PNG, JPEG or WebP image of up to 192 KB, or one to three letters on a color; shown at the top of the sidebar here, and sent to linked servers,
   which always show them as set here, S12.10), public URL (links in emails are built from
   it, never from the request; Courier's pairing carries it, and Courier sends links only to
   it, so a change re-pairs Courier: by itself for a Courier beside the server, while one on
   its own shows in Settings › Courier that it needs a code, S19.7.3.2; its guide says so),
   and the server's time zone, read from the host (S14.9).
   1. **The avatar's color** is one of the palette's (S12.8.1), the colors a linked
      household's window is tinted from too (S12.10.3.2), kept as its key: its letters are in
      the text color the theme sets for it, so they read on each in the dark and the light
      theme alike. It is picked with the color picker button (S17.3.10.9) beside the
      initials, which shows a small swatch of it; a new server's avatar is on green (`c5`). A
      color that is none of the palette's keys is refused at Save, at the color (*Must be
      one of the palette's colors.*). A linked server sends the key (S11), shown here on
      this server's palette: a key past it taken as S12.8.1.3 says, and anything that is no
      key as S12.8.1.4 says, never refused.
2. **Email (SMTP)**: host, port, security (STARTTLS, TLS or none), username, password (sealed
   in the browser for MoolaKata Courier, which sends every email, with the password again,
   S19.6), from address, **Most emails a day**, and **Send Test Email**, which sends to the
   admin at once through Courier and says what failed. **Most emails a day** is a whole number
   from 1 to 200, 200 by default: Courier sends no more in a rolling 24 hours than it, or than
   its own cap of 200, so it can only lower that cap (S19.3.5.1); a blank, 0, a number past 200
   or one not whole is refused at Save, and its guide says the most it allows is 200. Every
   email is one of Courier's own templates, its words Courier's and its subject starting with
   *MoolaKata ·* (S19.7.3). A sign-in needs STARTTLS or TLS: with security
   none, a username or a stored password is refused at Save (*Security must be STARTTLS or TLS to sign in*),
   and MoolaKata signs in only over an encrypted connection, so none is for a relay that needs
   no sign-in. A username signs in with its password: one with no password stored is refused
   at Save, at the password (*Password is required to sign in with the username*), and
   clearing the username clears the password. Changing the host asks for the password again and
   clears the stored SMTP password, which is entered again for the new host (S13.7.2). Until a
   host is set, an email is **kept** in the **outbox**, a table in the database, which is
   encrypted, and a paired Courier writes it from its template within a minute, sending it
   nowhere; the outbox keeps the message beside it (S19.7.3.4). **Open** on a kept email shows
   it, links and all, after the admin's password again: as Courier wrote it, or, with no
   Courier paired or one that refused it, its kind, recipient and values, the link among them,
   so an invitation or reset link can be passed on. Open records the opening in Activity with
   the user it is addressed to as its owner (S10.2). A kept email is deleted, its message and
   values cleared, once its link has expired: an hour after it was made for a password reset, a
   week for an invitation, and a day for the rest, an email with no link among them (S10.1,
   S15.1.7). With a host, each email waits in the outbox as its template's name and values, and
   the server hands it to Courier in the background, which writes it from its template, sends
   it through the SMTP server and answers what came of it (S19.7.3). The server keeps none of an
   email's words (S19.7.3.4). The section shows the outbox, each email by its recipient, its
   kind (*Invitation*, *Password reset*, …, Courier's templates' own) and when it was queued,
   never its words, in one of four states:
   1. **waiting**: not yet sent, while Courier is locked, out of reach or not paired (*waiting
      for Courier*), or after a try that failed for a reason that passes, with how many tries,
      the last one's error and the next (*tried 3 times · next at 9:45 PM: the SMTP server
      did not answer*); it is tried again every five minutes, until its link expires, or a day
      after it was queued for an email with no link, and is then **failed**;
   2. **sent**: the SMTP server took it, with when; kept in the list for a week;
   3. **failed**: refused outright by the SMTP server, or out of time, keeping only its
      recipient, kind and the error, for a week;
   4. **kept**: made while no host was set, sent nowhere, with **Open**, until its link
      expires.

   A sent or failed email is deleted a week after, keeping only its recipient, kind and when.
3. **Sign-in and sessions**: idle and absolute session lifetimes (`8h` by default, `1h` to
   `1w`, and `30d`, `1d` to `52w`), and the lockout of an address after failed sign-ins (10
   failures, 3 to 100, for `15m`, `1m` to `1d`, S13.7.5.1); the lifetimes and the lockout's
   length are durations (S12.13). These figures are in the database, so while the server is
   locked the unlock (S15.4.3) uses the defaults.
4. **Sign-up**: on or off (it needs SMTP), optionally limited to email domains.
5. **Passwords**: the minimum length (12 by default, 8 to 128).
6. **Prices** (S4.2.3): the enabled sources with their classes, keys, order, last run and
   error, every source fetched by MoolaKata Courier and each key sealed in the browser for it
   (S19.6, S19.7.1), and Courier's state while none is confirmed (*no Courier*,
   *unconfirmed*); **Add source**; the time of the daily refresh (6:00 PM Eastern by default); and
   **Watchlist quotes every**, how often the Watchlist's instruments are quoted through the
   day (S4.4.1): a duration (S12.13) from 15 minutes to a day, in steps of 15 minutes, 2 hours
   by default.
7. **Bitcoin** (S1.6): the explorer or node for self-custody wallets: a public Esplora
   (mempool.space suggested, or Blockstream) or the household's own node (its own mempool or
   Esplora by its address, which a Save left without it refuses rather than read as the
   public one's; an **Electrum server** by host, port and TLS; a **Bitcoin node (RPC)**,
   Bitcoin Core or a fork that keeps its RPC such as Bitcoin Knots, by host, port, RPC user
   and password), with when the wallets were last read and a **Test** button. No
   wallet is read until an admin saves this section (R3.5), the suggested choice untouched
   included; until then it says *Not saved yet* in place of when the wallets were last read.
   Changing the node's host clears its stored password, which is entered again for the new
   host. Every read and **Test** goes through MoolaKata Courier, which the server sends the
   wallets' addresses to and never their keys, and the node's password is sealed in the
   browser for Courier (S19.6, S19.7.2) at **Save**, for the host that save names, and carried
   in it, so the host and its password change together, all or nothing; its state is a pill
   (*set*, *waiting*, *set elsewhere*, *refused*, *not set*). With no Courier
   paired and confirmed, no wallet is read and the section says *Waiting for Courier* in
   place of when the wallets were last read; each wallet says so too, its **Check Now** off
   (S19.10.3).
8. **Imports** (S1.3): the size accepted for statement import (25 MB by default, 1 to 100,
   as for a document, S16.10, so one file fits in the uploads a user may have in flight,
   S13.7.6; the file types accepted are in its guide), and whether statements are read on the server
   (in the document reader's worker, S9.8).
9. **Linked servers** (S11.7): this server's **link address** (its public URL when not set,
   S11.2), the links, and each linked copy's state: changes waiting, its access key (*Create
   the access key*, made when and by whom), locked or unlocked (by whom, and when it will
   lock), the source's release (marked *(uploaded)* or *(missing)*, its dropdown choosing an
   upload, and a **dev build** pill for one uploaded unattested, S11.7.3, S11.10.2), *Lock
   now* and *Reset copy*, and **Release linked keys after** (a duration unused, `1h` by
   default, `5m` to `1d`); and the Releases grid (S11.7.5), with **Upload Release…** and
   **Download the releases linked servers need** (on by default).
10. **Documents**: the size limit (25 MB by default, 1 to 100); **Read receipts** on or off,
    jobs at a time (1 by default, at most 4), the reading queue, and **Re-read all receipts**
    (S9.8.7). On a host without Landlock, the section says that reading runs without its file
    sandbox here, which admins are alerted to as well (S9.8.4.2).
11. **Tax tables**: per year, for every year a tax book may cover (S8.14), shipped and
    correctable: contribution limits and thresholds, the Roth IRA phase-outs by filing status
    (where each starts and where it ends, S8.6), the annual gift exclusion, the 529-to-Roth
    lifetime limit, the QCD limit, the collectibles rate, the unearned income above which Form
    8615 applies (S8.14.5.3), the federal return's due date (its **month** and **day** in the
    year after, before IRC §7503's moves, S8.15.3), the shipped college-cost averages (S6.2.2),
    the metal per share of SLV, PPLT and PALL (S4.3), and the required minimum distributions'
    rules (S6.5.3, S8.6), each tax year's as the law had them that year, with their sources:
    the age they start at for each span of birth dates (born before July 1, 1949, July 1, 1949
    to 1950, 1951 to 1959, 1960 or later: 70½ for every span through 2019, 72 from the second
    on from 2020, 73 and 75 for the last two from 2023, each span's source naming the IRS's
    2024 regulations that settle 1959 as 73, S8.6), and the Uniform Lifetime Table's
    period at each of its ages (Treas. Reg. §1.401(a)(9)-9's table of 2002 through 2021, 70 to
    *115 and over*; its 2022 table from then on, 72 to *120 and over*), and **RMDs waived**, a
    yes or no, a switch: yes for 2020 (the CARES Act §2203), no for every other year. Each
    field holds one value, with its own label and refusal: an age is in whole or half years
    (70½ typed as 70.5), 1 to 120; a period is above zero; a yes or no is one; a phase-out's end is above its start, and the
    due date's day is one its month has, each refused at Save. A corrected figure is marked, with the shipped value
    beside it; setting it back to the shipped value removes the correction. A year after the
    latest shipped uses the latest: for the due date, its month and day in the year after that
    year. The college-cost averages and the metal per share arrive with the features that use
    them (529s, physical assets).
12. **Backups**: the time of day (02:30 by default) and the **copies kept**: the days of
    backups kept, every backup of each of the most recent days that have one (14 by default,
    3 to 365, so one bad copy is never the only one); a second backup the same day, **Backup
    Now**, never pushes out an earlier day's. Fewer days than the backups there are deletes
    some at the next backup, so it asks for the password again and the recovery phrase, as
    **Remove** does (S16.13): an admin's session alone deletes no backup. Each backup is
    listed with its size and the key it opens with, with **Backup Now**; the backup
    directory is set on the host. The section says what a backup is: the
    database with its keyring, never the document files, which the host's own backup of the
    data directory holds (S14.6).
13. **Key storage** (S15): the master key's fingerprint and age, when
    the phrase last opened the keyring and how (an unlock, **Verify key**, or `keys verify` on
    the host), the previous keys, each with how many copies on this host still need its phrase
    and **Forget**, the **copies on this host** (every backup, pre-upgrade copy, before-restore
    folder and set-aside keyring, with its date, size and how it opens, and **Remove**, which
    asks for the password and the phrase) under one line that says the host's own snapshots
    and backups are copies too (counting the backup directory's own copies only, and saying
    so: copies kept elsewhere are the admin's to count, S15.7.1.4), and **the last
    re-encryption**, always: when, why (a rotation, Settings or the host), anything it set
    aside that opened under neither key, each copy's outcome with those still under an old
    key marked, and a rotation that didn't finish. Buttons: **Verify key** (the 12 words,
    checked against the keyring without changing anything and recorded as a confirmation,
    S15.6.5); **Test**, which writes nothing and checks that the keyring on disk is the one
    the phrase unlocked and that the database and a secret open with the data key in memory,
    recorded in Activity; **Rotate** (S15.7.1: the password again and the current phrase or
    a break-glass code, each copy's choice, the new phrase shown and three of its words
    typed back); and **Re-encrypt now**, which asks, for each copy on the host, whether to
    re-encrypt, delete or leave it, with what re-encryption is for and that it closes no copy
    made before it (S15.7.2). Both restart the server, which then asks for the phrase; the
    page waits on the locked screen. Its one setting is the rotation reminder's period,
    **Remind admins to rotate after** (12 months by default, or **Never**, S15.8.4).
14. **Network**: the address ranges allowed to reach each path, one list per line, empty for
    any: **Allowed to use the app** (`/ui`, and `/mcp` with it: an agent sits where a person's
    browser does, and its token is already the user's); **Allowed to link**, for linked servers
    (`/link`); and **Allowed to connect**, for the connector (`/connector`, S18), by default
    the private ranges and the overlays' (`127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`,
    `192.168.0.0/16`, `100.64.0.0/10` for Tailscale, `::1`, `fc00::/7`), so a connector on a laptop away from home (S18.1) needs an admin to widen it.
    The address checked is the client's as the trusted proxy forwards it (S13.3). `/healthz`
    and `/demo` answer any address. An address outside a path's ranges is answered 404, as for
    what doesn't exist. The ranges are in the database, so while the server is locked they
    can't be read: the locked screen and the unlock then answer any address that reaches the
    listener, and the proxy is what limits them. The section also shows, read only, how the
    listener runs: its mode (`proxy` or `tls`), its port, and in `proxy` mode the trusted
    proxies' addresses, in `tls` mode whether its certificate was given or is its own, the
    one for testing (S13.3), all set in its configuration (`moolakata.toml`, or
    `MOOLAKATA_CONFIG`, S17.8).
15. *Not a section*: the listener's mode and certificate (S13.3) are set in the configuration,
    and Settings › Network shows how the listener runs.
16. **Alerts** (S12.11): how long a source may fail before it raises an alert (a duration,
    `2d` by default, `1h` to `2w`), and the time of the daily summary email (07:00 by
    default, in each user's time zone).
17. **Storage** (S14.10): the size of the database and of the documents directory, files
    expired against the rest and the deleted documents' files, the files no record names with **Remove** (S14.6), what
    expires each coming year by category, **Keep statements for** (years, empty for ever),
    each category's **Keep documents for**, and **Prune**.
18. **Connector** (S18): pairing with the MoolaKata Connector (**The connector reaches this
    server at**, the address a pairing code carries, the public URL when empty, S18.4.1; **Pair**, whose
    code shows while it can be used: with no connector paired, until it expires, when none
    shows; a replacement code beside the connector paired now, which stays shown until the code
    pairs another; the connector's fingerprint, its version and the connector protocol it speaks, **Confirm** once
    the fingerprints were compared, who confirmed and when, **Unpair**), whether it is locked, its last report and the address it reports from (with
    **Accept** when that address changed, S18.2.4.4), and every Connection's state, owner,
    accounts and the host its credentials go to, never the credentials.
19. **Bitcoin models** (S6.3.1): the published figures of each model, kept once, not by tax
    year: the power law's A and n, the log regression's a and b, stock-to-flow's a and b, and
    the bear, base and bull targets of Saylor (2045) and ARK (2030). Each model is headed by its
    name and its source, and each figure has a field of its own. They ship with MoolaKata and
    are corrected as the tax tables are: a corrected figure is marked, with the shipped value
    beside it, and setting it back to the shipped value removes the correction. A coefficient
    is any number; a target is an amount above zero, and a model's bear is below its base, and
    its base below its bull, refused at Save.
20. **Courier** (S19.9): pairing with MoolaKata Courier (**The server reaches Courier at**,
    `https://courier:37376` when empty; **Pair**, **Confirm** and **Unpair**, each with the
    password again, S13.7.2), its state, when it was last heard from, its version and protocol,
    and the hosts it reaches, never its credentials, which the sections that set them show.
21. **Past returns** (S6.4.2.5): the yearly returns a projection draws whole past years from,
    read only: each class by its name, with its series, its source, its first and last year
    and the date they were taken, then a grid of the returns, one year to a row and one class
    to a column. A class with none shipped (international stocks, crypto) is named so, as one
    drawn from its assumptions. They
    ship with MoolaKata and are updated with the tax tables; a past year's return is not
    corrected here.
