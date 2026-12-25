# S11.10. Drawn by the source's own release

10. **Drawn by the source's own release.** A linked copy is read and drawn by a **worker**
    running the exact MoolaKata release its source runs, so a copy is only ever shown by the
    code that wrote it, whichever releases the two servers run and as they move on.
    1. **The worker** is a sandboxed process, as the receipt reader is (S9.8.4): that
       release's server and pages, with no network and nothing on disk but its copies'
       folders (S11.9.1): each copy's hand-off, which it only reads, and its own folder, where
       it may do anything; this server's own folder beside them is out of its reach. Its
       first message names its own folder and the hand-off of each copy it draws. A copy is
       always drawn by its source's release run as a worker, this server's own release too.
       It is installed from the release's **bundle** (S17.10.2), one per architecture, which
       holds MoolaKata's wheel and every dependency's and is attested as the release's images
       are, so a worker is installed from GitHub alone; the bundle is checked against its
       attestation before it is installed. It integrates the copy's incoming changes and files
       (S11.9.5.3), which this server has checked by their signatures and registry and staged
       sealed, and serves the whole linked window (S12.10), the copy's files included, through
       this server, to the people the copy's shares name; the copy is its alone. It holds the
       copy's database key and private key only while the copy is unlocked (S11.9.3). One
       worker serves every link whose source runs that release; this server starts it on its
       own when one of its copies is viewed or has changes to apply, or once its release is
       installed, and stops it when none of its copies is open; the only step a person takes
       is the unlock. A copy it refuses as written by a later release than its source now runs
       (S11.9.11) has its worker's folder deleted whole, and everything is asked for.
       1. **Its pages**: while the copy is unlocked, the window's page and every file it loads
          come from the worker too, from the release's own pages, under a path of that release
          (`/ui/linked/<link-id>/v/<version>/`) and a policy that loads no script, style or font
          from anywhere else (S17.3.3), so a browser never mixes this server's files with the
          release's. The page asks this server only for what is this server's: who is signed
          in, the copy's lock and unlock, and the color chosen for the window; those answers
          keep their shape from release to release, gaining fields only, as the link protocol's
          messages do (link-protocol.md §5.2).
       2. **This server's own pages** draw the rest: signing in, the request for the access key
          (S12.10.4), what's missing (S12.10.6), and every window of a source on this server's
          own release (S11.10.5). Once the copy opens, the window asks for its page again and
          gets the release's; if this server's own comes back again, the window says so, *MoolaKata
          1.6 could not draw this window: reload the page*, and reads nothing of the copy.
    2. **Consent**: fetching a release from GitHub is a call out (R3.1), which the receiving
       admin allows once per link with **Allow downloads** (Settings › Linked Servers,
       S11.7.3). It covers that server's later releases until the link ends.
    3. **Across time**: each change names the source's release and schema revision (S11.4).
       When the source runs a release this server doesn't have, it is fetched at once, so its
       worker is ready before the first change in the new schema is applied. The bundle comes
       from the release on GitHub with its attestation beside it, and is installed only once
       the attestation names it, by its file's name and SHA-256, as built by MoolaKata's release
       workflow from that release's tag on GitHub's own runners, signed through Sigstore and in
       its transparency log; its date is GitHub's for the release. Its worker runs that
       release's own packages alone, not this server's.
    4. **When no worker can run**: the source runs a release that wasn't published (a
       development build), or its release isn't yet allowed, downloaded or checked (a download
       that failed). Its pulls still bring everything (S11.4) into the inbox, applied by that
       release's worker once one can run. At the inbox's cap the link pulls only what is shared
       and removed, as a locked copy's does, and carries on from the last change it took once
       the inbox is applied (S11.9.5.4), its sync state naming what's missing: *synced 2 days
       ago · inbox full: allow downloads in Settings › Linked Servers*, and, while the copy is
       locked as well, *… · inbox full: waiting for an unlock, and allow downloads in Settings ›
       Linked Servers*. Its window says what is
       missing (S12.10.6): *doe-parents runs MoolaKata 1.6, which this server cannot show yet:
       allow downloads in Settings › Linked Servers*, *…: downloading it*, *…: it is not a
       published release*, or *…: it could not be fetched*, with why. It shows as soon as a
       worker can run.
    5. **An old release**: any published, attested release is drawn in its sandbox, however
       old. One that GitHub dates more than 12 months before today, counted back from the day
       this server checks, whatever release it runs itself, is still shown, with a notice in
       the window and on the copy's row in Settings › Linked Servers: *doe-parents runs
       MoolaKata 1.2 from March 2025: ask them to update*.
       A source running this server's own release, published or not, needs none of this: its
       worker runs this server's own code, which this server runs anyway, with nothing fetched.
