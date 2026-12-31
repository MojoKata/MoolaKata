# S12.6. Live updates

6. **Live updates**: the frame keeps one Server-Sent Events stream open (`GET /ui/api/events`).
   It carries fingerprints and counts, never data: prices refreshed, the Watchlist's quotes
   taken (to the users watching them), an import finished, a
   statement read, a share received or removed, the categories changed, a linked pull done, a
   background task finished (a backup, a re-encryption), a sign-up request (for admins), a new
   alert (its count, never its title), the badges' counts (S12.1.1.1; to each user a write
   or the clock moved them for), a save, bulk
   categorize or rules applied (to the user who made it, so their other pages read again),
   transactions written, by anyone or anything (to everyone who can read their accounts), a
   document read, by its id (to its owner), a document deleted, by its id (to everyone who could
   read it as the save began, through whatever it was kept with: its access, S9.6), an
   Activity entry made (to everyone it shows to), and the server's version. A long list asks its
   out-of-date check when one of these says its data changed (S12.20.1.1); a document the
   stream says was deleted goes from a documents list at once, in either view, before its card
   asks for anything of it. A screen whose data changed reloads it through its usual routes. The stream never
   extends the session, ends after a few minutes (the browser reconnects) and at once when the
   browser closes it, and takes the page
   to sign-in or *account is disabled* when the session ends.
