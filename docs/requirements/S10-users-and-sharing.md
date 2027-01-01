# S10. Users, groups and sharing

1. **Users, groups and sign-in**:
   1. A user has a unique username, a display name, a unique **email address**, an optional
      avatar, and a password stored as an argon2id hash. They sign in with username or email.
      The password's rules are S13.7.3's: a minimum length that admins set (12 by default), a
      maximum, and none of the most common passwords. A username is 2 to 32 lowercase letters,
      digits, dots, dashes or underscores, beginning with a letter or digit; usernames and
      email addresses match without regard to case. A display name is at most 80 characters,
      on one line (no line break, Unicode's line and paragraph separators and next line
      among them, tab or other control character; a person's name, a group's and the first
      admin's alike), an email address at most 254.
   2. **The first admin** is made by the welcome (S12.14): once the key is made, **Set up the
      admin account** asks for the admin's name, sex (S10.10.1), email address and password,
      makes `admin` with them, and signs them in; the price sources follow (S12.14.1). No
      password is published, and nobody signs
      in before the admin exists. A server whose key was made on a terminal shows the same
      step at its first unlock, for as long as it has no users.
   3. **Invitations.** Admins never set passwords. Creating a user (name, sex, username,
      email, groups) emails an invitation link, and the user chooses their password from it.
      The link works once, for 7 days; sending a new one ends the one before. An admin's
      correction of an invited user's address sends a new one to it; with no public URL to
      build the link from, none is sent, the admin is told, and **Resend Invitation**, a row
      action of Users (S12.20.19) shown off once the user has chosen a password, sends it
      once there is one.
   4. **Sign-up**, when an admin turns it on (it needs SMTP and the public URL, and can be
      limited to email domains): a person gives their name, sex and email, confirms the email,
      and waits on a *waiting for approval* screen until an admin approves or rejects the
      request.
      1. **Asking**: from **Sign up** on the sign-in screen, with a username and a password
         chosen then, so approval leaves nothing more to do. The answer is the same, and takes
         as long, whether or not the address already has an account or the username is taken;
         only a new address gets a link, which works once, for 24 hours. The username is checked
         once the link confirms the address: when a user or a request already waiting has it,
         the page the link opens says it is taken and asks for another, and the request reaches
         the admins only with a free one. Approval checks it again.
      2. **Deciding**: confirmed requests show under **Requests** in Users and Groups, with a
         count on its badge, each with the group it goes into and its row actions
         (S12.20.19): **Approve**, a thumb up, makes the user, in a group if one is chosen;
         **Reject**, a thumb down, turns it down. An email tells the person either way, and Activity records
         the request and the decision. The request stays as the record of it, keeping no
         password once it is decided or its link lapses unopened (`schema.md` §4.4.1).
   5. **Password reset** by an emailed link from *Forgot password?*. A changed email address
      takes effect only when a link sent to the new address is opened; the address already
      held, asked for again, is no change, and nothing is mailed or logged. A reset link works
      once, for an hour, and a new request ends the one before; an email-change link works
      once, for 24 hours. An admin corrects a user's email address only until the user has
      joined; after that the user changes it in Profile. Either way, a new address ends every
      invitation and reset link sent to the old one.
   6. **Two-step sign-in**, optional for everyone: a TOTP code from an authenticator app after
      the password, set up with a QR code; ten recovery codes shown once; and an admin's
      reset as the last resort.
      1. **The code**: TOTP as authenticator apps read it (RFC 6238: SHA-1, six digits,
         30-second steps), with one step either side allowed for a phone's clock, and no step
         accepted twice. Its seed is a secret (S14.4).
      2. **Turning it on**, in Profile: a QR code and the same key as text, then a code from
         the app to confirm it, and only then is it on. The ten **recovery codes** follow,
         shown once, to copy or download, closed once *I have saved the recovery codes* is ticked
         (S12.15.8.4): each 16 characters of a 31-letter alphabet (about
         79 bits, so a hash of one cannot be searched), written in four groups of four, and
         taken with any case or spacing; only their hashes are kept. Profile shows how many
         are left, warns at three, and **New recovery codes** replaces them all.
      3. **Signing in**: a right password leads to the code, through a token that lasts five
         minutes; no session exists until the code is right. A recovery code is taken in place
         of the code, once. Wrong codes count toward the same lockout of the address as wrong
         passwords (S13.7.5), and five wrong codes end the token, so the password is needed
         again.
      4. **Turning it off** in Profile, or an **admin's reset** in Users (for someone who
         has lost both the app and the codes), removes the seed and the codes; the reset also
         ends that user's sessions. Each, and turning it on, is emailed to the user and
         recorded in Activity, as is a sign-in with a recovery code. Each needs the password
         again under S13.7.2.
   7. **Active.** Each user has an **active** flag, which admins switch off and on. An inactive
      user cannot sign in, and cannot be added to a share, here or from a linked server; shares
      they already hold give them nothing while they are inactive. They are left out of what
      offers people for something new, never out of a record that names them (R3.14). Switching it off ends their
      sessions at once and shows an *account is disabled* screen, from which they can ask to be
      reactivated (once a week), with their username and password, which count toward the
      lockout of S13.7.5.1 as a sign-in's do. Users and Groups lists those who asked under
      **Asked to Be Made Active Again**, each with **Activate**, a row action (S12.20.19) drawn
      as a check, which switches them on as their **Active** switch does; made active again, a
      user who has joined is told by email. What they shared stays shared: one it is
      shared with still reads it, named as theirs and marked *inactive*. Users and groups
      are deactivated rather than deleted.
   8. **Groups**: admins make named groups of users. Being an admin is membership of the
      built-in **Admins** group. The last active admin cannot be removed or deactivated.
      The built-in **Everyone** group holds every local user of this server, by itself:
      each user added later joins it as they are made, an inactive user stays a member
      and still cannot sign in, and a linked server's user is never one (groups hold
      local users alone, S10.3.3.2). It cannot be renamed, made inactive, deleted or have
      its members changed, and it is offered in every Share dialog and share picker
      (S10.4), where sharing with it shares with the whole household.
   9. **Emails** (plain text): invitation, sign-up confirmation and decision, reset,
      email-change confirmation (to the new address) and notice (to the old one, once the
      change took effect, so a change the person didn't make is noticed), a sign-in from an
      address the user hasn't signed in from in 30 days (once they have signed in before,
      however long ago, accepting an invitation counting as their first; the addresses seen
      are kept on the user for those 30 days, and each session records its own), password
      changed, two-step turned on or off, a sign-in with a recovery
      code, an access token made (S10.9.1), reactivated, and alerts (S12.11). In dev mode they
      are written to a folder (S17.7).
   10. **System.** Every record that says who did something names a user: what the server
       does on its own is done by **System**, a user every database has from its making. Its
       id is the user prefix followed by zeros, so it sorts first (`schema.md` §2). System
       never signs in: it has no password, email address, two-step, keys or sessions, and no
       person. It cannot be shared with, chosen, added to a group, made inactive, renamed or
       deleted; it is left out of every list of users, the counts of users and admins
       included, and of what a linked server is sent (S11.3); wherever it is named it reads
       *System*.
       1. **What System does**: the first admin's setup, whose person System makes (an invited
          user's person is made by the admin who invites them, an approved one's by the admin
          who approves), the shipped categories, what a linked server does here (its users and
          their people, a link it asks for or ends, and the shares and users a link's end
          removes), the wallets' syncs, a link's pause that runs out, the scheduled tasks
          (pruning, expiries, sweeps), a sign-in that failed or a request for an account,
          before anyone is known, and what the host's commands do (S15.4.7).
       2. **Acting for a user**: a Connection of the MoolaKata Connector acts as the user who
          made it, and the connector itself as the admin who paired it (S18); an access token
          acts as the user who made it (S10.9). There are no service users: Activity names the
          user and what they acted through (S10.8).
2. **Admins are trusted operators.** An admin manages users, groups and Settings, and the app
   shows them only what is shared with them: another user's money stays off their screens. It
   cannot keep them out: an admin holds the recovery phrase and the host (S15), opens the
   emails written while SMTP isn't set up (S16.2), resets a user's two-step (S10.1.6.4), and
   chooses the SMTP host and the public URL that links are built from, so an admin who sets out
   to can reach any account. Opening a written email is recorded in Activity, with the user it
   is addressed to as its owner (S10.8). Users are not deleted: a user who leaves is made
   inactive (S10.1.7), and their data stays.
3. **What can be shared**: eight kinds of item, each with one owner and its own list of shares
   (people are the household's, S10.10.2):
   | Kind | A share includes |
   |---|---|
   | **Account** | its transactions, holdings, positions and documents; a loan's payoff plans and a physical-asset account's items |
   | **Portfolio** | its charts and the accounts in it, as S5.1 says |
   | **Budget** | its plan (a line per category), moves, leave-outs, actuals, reserves and trends (S7.1) |
   | **Giving plan** | its target, pace, donations and organizations (S7.9.1) |
   | **Tax book** | its panels, filings and documents (S8.14.3) |
   | **Projection** | its inputs, results and tracking (S6) |
   | **Person** | a private person: their name, birth date and relationships (S10.10.2) |
   | **Document** | its file, what was read from it, its notes and tags (S9.6, S9.10) |

   A gift plan is not shared: its givers plan it together, and it names its linked readers
   itself (S7.7.5, S7.8.5).

   Each can be shared with a **user** or a **group**, at:
   1. **read**: see everything about it. A read share cannot change it, attach documents or
      re-share it.
   2. **write**: also change what the item holds: for an account, add and edit transactions,
      import, categorize and attach documents; for the other kinds, edit their entries. A
      write share cannot delete the item, change its sharing, change its settings or what it
      covers (an account's settings are what its Settings tab holds: its name, institution,
      mask, method, opening balance and its date, how it is kept, when it closed and whether
      it counts in net worth; a budget's or a tax book's accounts, which projection is
      active), or see or change its secrets (keys and credentials): those stay the owner's (a
      tax book's filers', S8.14.1). An account's notes are among what it holds.

   What anyone holds of anything is decided once, for every read and every write, by each
   table's access view ([`schema.md`](schema.md) §7): read, and the permissions to change
   what it holds, delete it, share it, and change its settings, what it covers and its
   secrets.
   3. **People on linked servers**: any of the eight kinds can also be shared with named users
      of a linked server (S11), always **read**. Each server sends its peers its list of active
      users (display name, username, email, sex and stable id, S11.3), so they can be chosen
      like local users. Groups are not sent. When a remote user is deactivated, their shares
      are suspended. When the link ends, the shares are removed.
      1. **A remote user is a `User` record** with its `linkId` set, so it appears wherever
         a share is chosen, beside local users, under its server's name. It has no password,
         two-step or sessions (a `CHECK` enforces it), and its fields come only from its
         server (S11.3), within the bounds of `docs/link-protocol.md` §4.2 rather than
         S10.1.1's: a display name of up to 120 characters and a username of up to 64 in any
         form, a longer one cut there, never refused.
      2. **Only local users** appear where a user signs in, owns or changes something here:
         sign-in, Users and Groups, group membership (a group can hold write shares, and a
         remote user only ever reads), the Admins group, tax-book filers (S8.14.1), a
         spouse (S10.10.4), the owner of anything, and who receives alerts (S12.11). A
         remote user has a person too, filled from its server and used only for gifts
         and the documents its server shares about them (S10.10.1).
      3. **Settings › Linked Servers** lists each link's users, read only.
   4. **What an item is built from is named with it.** A budget, a portfolio, a tax book, a
      gift plan and a projection are built from other items: accounts, for most, and a tax
      book's dependents are people. Each shows the names, kinds and ids of the items it is
      built from to everyone it is shared with, shared with them or not, here and on a linked
      server, and nothing more of them: no transaction's id, date or payee, no balance beyond
      the item's own figures. An account someone else shared with the owner is named only to
      one it is shared with too (R3.4). A portfolio lists the accounts it is built from, and its
      figures, for each viewer, count only those shared with them (S5.1.1); a budget's recurring
      payments in an account not shared with the viewer are one entry for that account, its
      name and amount a month (S7.5.3). A name that shouldn't be seen stays home by not
      sharing what is built on it; the Share dialog's guide says so (*sharing a budget shows the
      names of the accounts it counts*).
4. **The Share dialog** lists every active user, then every active group but the built-in
   Admins group, the built-in Everyone group (S10.1.8) first, then the people on each linked server, each list alphabetical under a heading
   with a line on what sharing gives; a list with no one in it has no heading (no groups, no
   *Groups*). Admins is never a grantee: a share to it is refused at the group. Local users and groups have a three-way switch **None ·
   Read · Write**. People on a linked server have **None · Read**, under the server's name,
   which notes that it confirms who they are. Each linked server with anyone set to Read has
   **Include receipts** and **Include documents** (both off by default, S11.5.1): the
   first sends the documents of kind receipt that the item's screens name, the second every
   other kind; a document's own Share dialog has neither, since the document is what it
   sends. A grant to a local user or a group has neither, and one sent with either is
   refused at it (R3.11). A user who has access only through a group is
   shown *via* it. Nothing changes until **Save** (with **Discard** beside it): each grant is a
   record of the dialog's draft (S12.15), made, changed or removed by its switch, and Include
   receipts and Include documents are set on the grants of that server's people. When a share is removed, the
   receiver's access ends on their next request. Their own annotations, such as their private
   tags on the account's transactions (S2.6.1), are deleted.
5. **Through a group**: every member holds the share while they are in the group and it is
   active. A user with both a direct and a group share gets the higher level.
6. **A shared account appears in the receiver's lists** with a *shared with me* mark, the
   owner's avatar, and the level (an eye for read, a pencil for write). The owner's lists
   mark *shared by me* and how many people have it. Filters: All, Mine, Shared with me,
   Shared by me. A linked household's accounts are never among them: they open in its own
   window (S12.10.1, S12.10.5).
7. **A receiver's totals** (net worth, Dashboard) include shared accounts only if the
   receiver ticks **Count in my totals** on them, which is off by default. A spouse's accounts
   then count once, and a parent's shared accounts don't inflate a child's net worth. What a
   linked server shares never counts in this household's totals: it is shown only in its
   own window (S12.10).
8. **Activity** lists the changes worth showing, each naming who made it, a user or System
   (S10.1.10), and what it is about,
   to the people concerned (the owner, the receivers of any of the eight kinds, a gift plan's
   givers (S7.8.8), and admins for users, groups and links): shares given or taken away,
   accounts created, closed or deleted, imports, balance adjustments with their notes (S1.11.4),
   rule changes, links made or ended, a written email opened (S10.2), changes to the
   categories (to every local user, S7.2.5), and who did each. What a user did through
   something else names that too: *Jane, via the connector (Jane's Schwab login)*, *Jane,
   via access token Claude*, and *System, via the host* for a host command. A
   receiver whose share is removed keeps the entry that says so. Deleting a record is a
   cleanup at a point in time, and Activity records what happened before it: a deleted item's
   entries stay for those who saw them, its owner included. Amounts are never named (R3.8).
9. **Agents (MCP).** An AI assistant can read, and never change, what a user can see,
   through a **Model Context Protocol** endpoint at `/mcp` (Streamable HTTP).
   1. **Access tokens**: each user makes their own in **Profile › Access tokens**: a name,
      what it can read (everything the user can see, or chosen items), and an expiry (30
      days, 90 days by default, or a year). The token is shown once and stored as a hash.
      The list shows each token's name, scope, expiry and last use, with **Revoke**. A token
      reads `mkt_<id>.<secret>`; only a SHA-256 hash of its random secret is kept, and it is
      sent as a bearer token. Chosen items are accounts and portfolios the user can see; a
      token for everything has none, and one sent with items is refused at them (R3.11).
   2. **Read only, always.** There is no write scope. The tools list and read accounts,
      balances, holdings, transactions, portfolios, budgets, gifts, giving and tax panels,
      through the user's shares at the moment of the call. A write share gives a token no
      more than read.
   3. **Never through a token**: secrets, Settings, other users' data that isn't shared with
      the user, and linked households, whose access key is for a person at the screen
      (S11.9).
   4. A token works only at `/mcp`, never at `/ui/api`. It stops when it is revoked or expires,
      when its user is made inactive, and when its user's password is changed or reset. Each
      call is recorded in Activity as its user's, via the token, by name (S10.8), and calls are
      limited to 60 a minute per token.
   5. **The tools**: `list_accounts`, `get_account_holdings`, `list_transactions` (one
      account or all, between dates, by payee, at most 500), `list_positions`,
      `list_portfolios`, `get_portfolio` (value, holdings and returns), `list_budgets`,
      `get_budget_month`, `list_upcoming_gifts`, `get_giving` (the user's own giving, or a
      plan shared with them, as the Giving screen chooses it, S7.9.1), `list_tax_books` and
      `get_tax_panels`. Each answers with what the matching screen shows. A token with chosen
      items reads only those accounts and portfolios; the tools about the whole household
      (budgets, gifts, giving, taxes) refuse it.
   6. **The protocol**: JSON-RPC 2.0 over POST, answered as JSON (no server-sent stream, so
      GET is refused); the token as a bearer token; a request whose Origin header names
      another site is refused, so a web page can't use a token it has found.
10. **People and relationships.**
    1. **A person** has a name, a **sex** (*male* or *female*, required), an optional **birth
       date** (`birthDate`), a full date when given, and, once they have died, the date
       (`diedOn`). The birth date gives their age (a tax book's limits and RMDs, S8.6, and
       projections, S6) and their birthday (gift plans, S7.7.1); one whose year is not known is
       given any year, and then its age is that year's, so where the age counts the year given
       is the real one. It is a date field, in Profile and in a person's dialog, refused as any
       date is, and within the last 120 years, not ahead. A person also has optional **notes**,
       free text of up to 20,000 characters (sizes, what they collect, what to avoid), edited in
       the same places and shown on their page, seen by whoever sees the person. **Every
       user is a person**: a user's display name, birth date and notes are their person's, edited in
       Profile (the name by an admin in Edit user too). A remote user's person is filled from its server (S10.3.3.1) and is used only
       for gifts, its page also showing, read only, the documents its server shares about
       them (S11.5.1.2). A new local user whose name is already that of a person here who isn't a user
       becomes that person. A remote user gets a person of its own, joined to an existing
       person only when a local user who can change that person confirms it, which never
       changes whether the person is private.
    2. **People are the household's.** A new person is seen by every local user. Its creator
       may make it **private**, and then share it as any item (S10.3); a person who is a user
       here is never made private, by anyone. A private person is left out of the lists and
       choices of those it isn't shared with, never out of a record that names them, which
       shows their name and no more (R3.14). A person is changed by
       that person once they are a user here, by its creator until then (and for a linked
       server's user, who never signs in here), and by an admin. A user's death is recorded
       by an admin.
    3. **One person, once.** Adding a person whose name matches one already here, ignoring
       case, shows that person instead and asks *Is this the same person?* (S12.19.4). Its
       **Yes** uses that person, or, for a private one, asks its creator and the admins to
       share it (an alert, S12.11). **No** adds the new one as a different person only once
       both have birth dates and they differ, so the two can be told apart. The
       dialog asks on any match; Save refuses only a person, added or changed, who can't be
       told apart from one here of that name (either birth date missing, or the same): at
       the name, or at the birth date once marked a different person. A person added from a
       gift plan's dialog, as one of its receivers, is part of the plan's draft: saved with
       the plan in its one Save, and gone if the plan is cancelled (S7.7.1). A user renamed, in
       Profile or Edit user, to the name of someone else here is refused at the name.
    4. **A relationship** joins two people from a date (optional) to a later date (empty
       while it holds), holding up to, not on, that end date: *spouse*, *couple*, *child*, *friend*, *colleague* or *family*, the last with an
       optional label (*godmother*). *Child* runs from the parent to the child; the rest run
       both ways. A user adds relationships they are in; an admin adds any. A spouse needs one
       of the two people's confirmation. A user who enters or changes a marriage they are in
       confirms their own side by doing so, so it counts at once; one an admin enters for two
       other users waits until either of them confirms it from their own Profile, by
       **Confirm**, a row action of its relationship there (S12.20.19), shown off once it
       is confirmed or while it waits on the other spouse. An admin
       confirms for a person who isn't a user. Until either has confirmed it, the marriage
       counts for gifts only, not for wash sales (S3.8) or a joint tax book (S8.14.1). Nothing
       changes when a person becomes a user: a confirmed marriage stays confirmed, and either
       spouse may remove it from Profile.
       1. **At most one spouse at a time**, and no one is their own ancestor.
       2. **A marriage or a couple ends** by its end date (a marriage's divorce) or by
          death (either one's `diedOn`: it holds through that day and ends after it). The
          same two people can marry again: a new row.
       3. **The spouse** is read for wash sales on the date of the sale (S3.8) and for a
          joint tax book on the last day of its year (S8.14.1). Couples, friends and
          colleagues are for gifts and sharing only.
    5. **The family tree** is worked out from *child*, *spouse* and *couple*, never stored,
       as of a date, so a past year shows that year's family (R3.10):

       | Shown as | Worked out from |
       |---|---|
       | mother, father / son, daughter | *child* |
       | sister, brother | both parents shared |
       | half-sister, half-brother | one parent shared |
       | grandmother, grandfather / granddaughter, grandson; great- and further | chains of *child* |
       | aunt, uncle / niece, nephew | a parent's sibling |
       | cousin | a child of a parent's sibling; anyone further out is a *relative* |
       | stepmother, stepfather / stepdaughter, stepson / stepsister, stepbrother | a parent's spouse who isn't a parent, and their children |
       | mother-in-law, father-in-law / daughter-in-law, son-in-law / sister-in-law, brother-in-law | through a spouse, or a child's spouse |
       | ex-wife, ex-husband | a marriage ended by divorce; the in-laws through it end with it |
       | wife, husband, widow, widower | *spouse*, ended by death for the last two; the in-laws and step-family through a marriage a death ended stay |

       The words follow each person's sex. Someone related two ways as near is named by the
       step-family before the in-laws: a stepmother who is also a mother-in-law is a
       stepmother. Adoption and guardianship are *child*. A person
       related in a way the tree can't show is entered as *family* with a label. Someone
       entered twice (as a friend and as a colleague) is named by the relationship entered
       first. A relation
       worked out through someone the viewer can't see isn't shown to them, on this server as
       on a linked one (S11.3.1).
    6. **Shown** in the person's dialog as their relationships, stored and worked out,
       and on the Gifts screen as the person's relation to the user (*Lisa, your
       granddaughter*). Profile lists the user's own with their dates, adds them, and changes
       or removes them; an admin's dialog also names whose relationship it is (S12.2).
    7. **The order people are named in.** A name the app makes of a couple, as a joint tax
       book's (*2026 · John & Jane (joint)*, S8.14.1), names them by **(sex, name)**, men first.
       A person's children (sons, daughters, grandchildren and stepchildren) are listed
       **oldest first**: one whose birth date isn't known after those whose is, and twins by
       name. So are a tax book's dependents and the people it suggests as dependents (S8.14.5),
       children first, then anyone else by name; and Profile's relationships, nearest first,
       and as near the younger generation first (descendants before ancestors: a son before
       a mother, a granddaughter before a grandfather), within a generation blood relatives,
       then step-family, then in-laws, then the rest (a stepson before a daughter-in-law, a
       stepbrother before a sister-in-law), any other relative last. Two listed alike in all
       of these (two cousins of one name) keep one order every time they are listed. A list
       of everyone, such as the Gifts screen's people, keeps its own order.
