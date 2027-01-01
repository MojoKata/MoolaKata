# S11.10. Drawn by the source's own release

10. **Drawn by the source's own release.** A linked copy is read and drawn by a **worker**
    running the exact MoolaKata release its source runs, so a copy is only ever shown by the
    code that wrote it, whichever releases the two servers run and as they move on.
    1. **The worker** is a sandboxed process, as the document reader is (S9.8.4): that
       release's server and pages, with no network and nothing on disk but its copies'
       folders (S11.9.1): each copy's hand-off, which it only reads, and its own folder, where
       it may do anything; this server's own folder beside them is out of its reach. Its
       first message names its own folder and the hand-off of each copy it draws. A copy is
       always drawn by its source's release run as a worker, this server's own release too.
       It is installed from the release's **bundle** (S17.10.2), one per architecture, which
       holds MoolaKata's wheel, every dependency's and its message file, and is attested as
       the release's images are, so a worker is installed from GitHub alone, downloaded
       through MoolaKata Courier or uploaded by an admin (S11.10.2); its own architecture is
       checked at upload and
       download, and the bundle is checked against its attestation
       before it is installed, but for an unattested build an admin uploaded knowingly
       (S11.10.2.3). It integrates the copy's incoming changes and files
       (S11.9.5.3), which this server has checked by their signatures and registry and staged
       sealed, and serves the whole linked window (S12.10), the copy's files included, through
       this server, to the people the copy's shares name; the copy is its alone. It holds the
       copy's database key and private key only while the copy is unlocked (S11.9.3). One
       worker serves every link whose copy its release's entry draws (S11.10.2); this server
       starts it on its own when one of its copies is viewed or has changes to apply, or once
       its release is installed, and stops it when none of its copies is open; the only step a
       person takes is the unlock. A copy it refuses as written by a later release than its
       source now runs (S11.9.11) has its worker's folder deleted whole, and everything is
       asked for.
       1. **Its pages**: while the copy is unlocked, the window's page and every file it loads
          come from the worker too, from the release's own pages, under a path of that release
          (`/ui/linked/<link-id>/v/<version>/`) and a policy that loads no script, style or font
          from anywhere else (S17.3.3), so a browser never mixes this server's files with the
          release's. The page asks this server only for what is this server's: who is signed
          in, the copy's lock and unlock, the color chosen for the window, and whether its
          release is an unattested build uploaded here, by whom and when (S11.10.2.3); those
          answers keep their shape from release to release, gaining fields only, as the link
          protocol's messages do (link-protocol.md §5.2).
       2. **This server's own pages** draw the rest: signing in, the request for the access key
          (S12.10.4), what's missing (S12.10.6), and every window of a source on this server's
          own release (S11.10.5). Once the copy opens, the window asks for its page again and
          gets the release's; if this server's own comes back again, the window says so,
          *Window not drawn: version 1.6 could not draw it (reload the page)*, and reads
          nothing of the copy.
    2. **The repository of releases**: this server keeps the releases its copies are drawn by
       in one repository. Each **entry** is a release's version and its **build id**, attested
       or not, built for this server's architecture: one entry per version and build, so
       builds of one version sit side by side. The build id is the SHA-256 of the release's
       inputs, its source commit, its lock file, its pages and its message file (S17.10.2), the
       same on every architecture, so a source on arm64 and a server on amd64 name one
       release's build alike. Entries come from an admin's upload, with or without an attestation, and from
       downloads through Courier, which are always attested. An attested entry replaces only
       an unattested one of the same build; an unattested upload never replaces an attested
       one, refused as *Release not uploaded: version 1.6.0 (attested) is already uploaded*.
       Each server names its build beside its version in every call and answer of the link
       protocol (link-protocol.md §3.1), the release image recording its own (S17.10.2), so
       **a link's copy is drawn by the entry whose build id is its source's**, then by a
       download through Courier while **Download the releases linked servers need** is on and
       the version is published; otherwise its window says what is missing (S11.10.4). A
       server not built by the Dockerfile (dev mode, a checkout) reports no build, and its copy
       is drawn only by the uploaded entry of its version an admin chooses for its link from
       the copy's **(missing)** (S11.7.3), recorded with who chose it and when, and in Activity
       (S11.8): nothing else says which build it runs, and no download is fetched for it. The
       choice follows its build when an attested entry replaces it, and draws the copy only
       while the source runs its version. An entry is kept until an admin removes it in the
       **Releases** grid (S11.7.5), which is refused while a link's copy is drawn by it; one
       that drew a copy and draws none now is alerted to admins (S12.11.1), so they remove it
       or keep it.
       1. **Downloads**: fetching a release from GitHub is a call out (R3.1), which MoolaKata
          Courier makes for the server (S19.7.4), revealing only the version wanted, while
          **Download the releases linked servers need** is on (Settings › Linked Servers,
          S11.7.5), as it is by default. It covers every link: the release a copy's source
          runs is fetched when none here draws it and the source names its build, and only
          that build's download is kept. Turned on, each copy's missing release is fetched at
          once. Courier only carries the files: the server checks them as S11.10.3 says, and
          Courier is never trusted on whether a bundle is genuine. A download is the release's
          attested entry.
       2. **Upload Release…** (the Releases grid's card, S11.7.5) takes a published release's
          bundle and its attestation, as the release's files on GitHub hold them
          (`moolakata-1.6.0-amd64.bundle.tar` and the `.sigstore.json` beside it), from an
          admin's browser, for a household with no Courier or one that keeps downloads off,
          into the repository, for no link of its own: the entry records who uploaded it and
          when. They are checked exactly as a download is (S11.10.3), and refused as a
          download would be. The bundle draws every copy whose source runs its build.
       3. **Without attestation**: any admin may upload, with **Upload Release…**, a bundle
          with no attestation, of any version: a build never published (a `-dev` version, the
          Dockerfile's `bundle` stage built from the source's checkout), a build of a
          published version number, or a build for an architecture no release is built for,
          once a confirmation says what it is: *This build is not attested: nothing checks its
          code. It runs as the worker of every linked copy whose source runs this build, with
          that copy's data.* It takes the password again (S13.7.2). Its manifest must name
          this server's architecture; anything else is refused at the file (*Bundle must be
          built for amd64, this server's architecture*), every problem of the file said at
          once, and a version no published release carries (one ending in `-dev`, S17.10.2.2)
          is uploaded only this way (*Unattested must be on: 1.6.0-dev is not a published
          release (upload its build without attestation)*). It draws every copy whose source runs exactly that build. Activity
          records who uploaded it, and when (S11.8). A copy it draws is marked with a **dev**
          pill where the copy's release is shown, in Settings › Linked Servers (S11.7.3) and in
          the linked window's header strip (S12.10.3.3), the pill's tooltip saying what it is,
          who uploaded it and when: *A dev build, not a published release: uploaded by Jane on
          Dec 27*, or *Not attested, though 1.6.0 is a published version: uploaded by Jane on
          Dec 27*; the pill alone marks it, with no *(uploaded)* beside it (S11.7.3).
       4. **This server's own release**, published or not, is never uploaded or downloaded: a
          source running it (the same version and the same build, both reported) needs no
          worker of its own (S11.10.5), and an upload of it is refused (*Bundle must be another
          release: it is this server's own*). A server that reports no build is never taken for another:
          nothing says which build either runs, but in dev mode (S17.7), whose sources on its
          version are its own seeded link and other checkouts, never a household.
       5. **An architecture no release is built for** (riscv64, say) downloads nothing: its
          copies are **(missing)** until an admin uploads a build made for it, unattested,
          with the source's build id, the (missing) dropdown's tooltip saying so: *No release
          is built for riscv64, this server's architecture: upload a build made for it.*
    3. **Across time**: each change names the source's release, its build and schema revision
       (S11.4). When the source runs a release this server does not have, it is fetched at
       once where downloads are allowed, so its worker is ready before the first change in the
       new schema is applied. The bundle comes from the release on GitHub with its attestation
       beside it, through Courier or an upload, and is installed only once the attestation
       names it, by its file's name and SHA-256, as built by MoolaKata's release workflow from
       that release's tag on GitHub's own runners, signed through Sigstore and in its
       transparency log; its date is when the attestation entered that log, which the
       attestation proves. Its worker runs that release's own packages alone, not this
       server's.
    4. **When no worker can run**: the source runs a release that was not published (a
       development build), a build this server has no entry of, or names no build and none
       was chosen for it, and no build of it was uploaded; or downloads are off, or its
       release is not yet downloaded, uploaded or checked (a download that failed); or no
       release is built for this server's architecture. Its pulls still bring everything
       (S11.4) into the inbox, applied by that release's worker once one can run. At the
       inbox's cap the link pulls only what is shared and removed, as a locked copy's does,
       and carries on from the last change it took once the inbox is applied (S11.9.5.4), its
       sync state naming what is missing, one problem and its action, with upload as a way to
       supply the release: *synced 2 days ago · inbox full: version 1.6.0 is not here (upload
       it, or turn on downloads, in Settings › Linked Servers)*, and, while the copy is locked
       as well, *… · inbox full: waiting for an unlock, and version 1.6.0 is not here (…)*; for
       a release that was not published, *… · inbox full: version 1.6.0-dev is not a published
       release (upload its build in Settings › Linked Servers)*; for a build this server has no
       entry of, *… · inbox full: its build of version 1.6.0 is not here (upload that build in
       Settings › Linked Servers)*; for a source that names no build, *… · inbox full: it
       reports no build (upload its build in Releases and choose it from its version's
       (missing) menu)*; and for a download that failed, with why, *… · inbox full: version
       1.6.0 could not be fetched because Courier is not paired (upload it in Settings › Linked
       Servers)*. Its window says what is missing whole, in the action form, one problem and its
       one action (the (missing) mark is on the copy's line in Settings already, S11.7.3,
       S12.10.6): *Copy not drawn: doe-parents runs version 1.6.0, which this server does not
       have (upload it, or turn on downloads, in Settings › Linked Servers)*, *Copy not drawn
       yet: doe-parents runs version 1.6.0, which this server is downloading*, *Copy not drawn:
       doe-parents runs version 1.6.0-dev, which is not a published release (upload its build
       in Settings › Linked Servers)*, *Copy not drawn: doe-parents runs a build of version
       1.6.0 this server does not have (upload that build in Settings › Linked Servers)*, *Copy
       not drawn: doe-parents reports no build (upload its build in Releases and choose it from
       its version's (missing) menu)*, *Copy not drawn: doe-parents runs version 1.6.0, and no
       release is built for riscv64, this server's architecture (upload a build made for it in
       Settings › Linked Servers)*, or *Copy not drawn: doe-parents runs version 1.6.0, which
       could not be fetched because Courier is not paired (upload it in Settings › Linked
       Servers)*. A source with no name yet is *the linked server*. It shows as soon as a
       worker can run.
    5. **An old release**: any published, attested release is drawn in its sandbox, however
       old. One dated (S11.10.3) more than 12 months before today, counted back from the day
       this server checks, whatever release it runs itself, is still shown, with a notice in
       the window and on the copy's row in Settings › Linked Servers: *Copy drawn by an old
       release: doe-parents runs version 1.2 from March 2025 (ask them to update)*.
       A source running this server's own release, published or not, needs none of this: its
       worker runs this server's own code, which this server runs anyway, with nothing fetched.
