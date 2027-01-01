# S11.7. Settings › Linked Servers

7. **Settings › Linked Servers** lists each link: the peer's name and address, its
   fingerprint, its MoolaKata version (marked as its copy's is, S11.7.3, from the moment its
   link waits to be approved, the join having read its version and build) and the link protocol
   it speaks, state (invited, requested, pending, active, paused, unreachable, refusing,
   refused by *<peer's server name>*, broken, ended; until when a pause lasts, since when it
   is unreachable, and what was refused and why in the state's tooltip), the last pull, and
   what flows each way, with its row actions (S12.20.19), each in its place on every row and
   shown off, its tooltip saying why, while the link's state keeps it: *Approve* a request (a
   thumb up, as on a sign-up request, S10.1.4.2), or in its place *Accept Certificate* (a check)
   once its certificate changed (S11.1); *Pull Now*; *Pause…*, or *Resume Now* on a paused
   link; and *End Link…*, which is *Reject* (a thumb down) on a request and *Withdraw…* on an
   invitation. **Unreachable** is a peer
   that doesn't answer; **refusing** is one that answers but whose data this server refuses:
   a directory that doesn't fit (`docs/link-protocol.md` §4.2), a change that doesn't check,
   a file that came damaged, named by its name, a paused link's change holding more than
   removals and narrowings, or an exchange failing here on something unexpected. It lasts
   until an exchange takes all the peer sends. A change the copy's worker refuses is
   *refusing* too, with the worker's one-line reason naming the change and the item or file
   by name, and lasts until the copy applies a change (S11.9.5.3).
   **Refused by** the peer is the other way round: it refused a change this server sent,
   whichever side called (`change-refused`, `docs/link-protocol.md` §4.3.5), its reason in the
   tooltip and alert (its HTML tags stripped, one printable line of up to 200 characters; any
   other reason isn't shown, and *it gave no reason this server shows* is said instead), and
   it lasts until the peer takes a change this server sends, or has all of it. *Pull now*
   says each the same way its alert does (S12.11.1.1).
   1. **Progress**: while a pull is under way, how far it has come, in **three thin bars**
      under a line that says the same: *Up to Jul 1, 2024 · 412,300 of 1,904,112 records ·
      47 MB of 1.2 GB of files*.
      1. **By date**: from the oldest record the change holds to today, filled to the newest
         day the parts taken so far reach.
      2. **By records**: the records taken so far of the change's whole, an exact count the
         source makes as it reads the change's first part (`docs/link-protocol.md` §4.4).
      3. **By file bytes**: the bytes of the change's documents that have arrived
         of all it sends, exact, the source counting them at the first part too. It shows only
         while files are due: not for a change that sends none, and gone once they have all
         arrived, or once the change is taken and those still missing wait as *not arrived*
         (S11.4); a later exchange that sends files shows it again.
   2. **Pause** stops data and files crossing the link, both ways, for a **duration** the
      admin types (S12.13), at most 52 weeks, after which the link resumes on its own; a longer
      stop is what *End link* is for. A paused link still pulls, and answers the peer's pulls,
      for its removals and narrowings alone, so a share taken back, or someone taken off one,
      still crosses, as an end does (S11.4). The field starts empty, its **default** fills in
      `1d` and its **max** `52w` (R3.11); a blank is refused. *Resume now* ends it early. A paused link shows when it resumes, and isn't alerted as unreachable.
   3. **The linked copy**: its size and its files, the size of its worker's own folder
      (S11.9.1), which this server measures and never reads, alerted to admins past 2 GB
      (S12.11.1), the changes waiting to be applied (*inbox full* at the inbox's cap, with
      each step applying them still needs, an unlock and a worker for the source's release, or
      that its worker couldn't apply them, S11.9.5.4), when its access key was made and by
      whom, whether it is unlocked (by whom, and when it will lock, counted down to the minute:
      *by Jane · locks in 29 minutes unused*, S12.13.1), and the source's release
      with whether this server can draw it (*Version 1.6.0 · ready*, or what's missing, and
      the notice for a release more than 12 months old, S11.10.4, S11.10.5, and a **dev**
      pill for a copy an unattested build draws, S11.10.2.3). The copy's release is checked
      as its link is made and at each change of its release, and its version is marked:
      *Version 1.6.0 (uploaded)* when an attested upload draws it, who uploaded it, or chose
      it, and when in its tooltip; *Version 1.6.0 (missing)* when nothing here draws it and it
      cannot be fetched; nothing more when a download draws it, one is on its way, or it is
      this server's own release, and nothing more than its **dev** pill when an unattested
      upload draws it (S11.10.2.3).
      **(missing)** opens a dropdown of the uploaded entries that copy may use (the same
      version, and the same build when the source reports one, each by its build's short id,
      who uploaded it and when), a divider, and **Releases…**, which goes to the Releases grid
      (S11.7.5); on an architecture no release is built for, its tooltip says so
      (S11.10.2.5). Choosing an entry draws the copy of a source that reports no build
      (S11.10.2). Its row actions are *Create Access Key…* (S11.9.2), *Lock Now* and *Reset
      Copy…* (S11.9.8), as row actions are (S12.20.19): each shown off, its tooltip
      saying why, while it cannot be done. The section also sets **Release linked keys
      after** (S11.9.4), one hour unused by default.
   4. **Upload Release…**, on the Releases grid's card (S11.7.5), opens a dialog: the **Bundle**
      and its **Attestation** to choose, and **Without attestation**, a checkbox that sets the
      attestation aside and asks the unattested build's confirmation at **Upload**
      (S11.10.2.3). The files are checked as they arrive, and a refusal shows at the file it
      is about. Once checked, the release is stored as its build's entry in the repository of
      releases (S11.10.2), for no link of its own, and every copy whose source runs its build
      reads *ready*.
   5. **Releases** lists the repository of releases (S11.10.2) in a grid below the links,
      newest first, one row per entry: its **Version** with its build's short id beside it
      (*1.6.0 build 1a2b3c4d*), whether it is **Attested** (its date, when its attestation
      entered the transparency log, in the tooltip), **From** (*GitHub* for a download, the
      uploader's name for an upload, with no tooltip), **When** it came, and **Links**, the
      count of links whose copy it draws, their servers named in its tooltip. Every entry is
      this server's architecture, which the grid does not show. Its values sit at rest, with
      no fields in its cells, and the grid fits a 1440×900 window with the help pane open.
      **Remove…** is the row's action: an icon-only button, its tooltip naming it, in the
      grid's last column, as wide as its row actions and never resized, hidden or listed in
      the Columns menu (S12.20.19); it deletes the entry and its files, recorded in Activity
      (S11.8), and is shown off while a link's copy is drawn by it, its tooltip *Cannot be
      removed while in use by linked servers*; a removal refused for that names them (*Must
      be unused: the copy from doe-parents is drawn by it.*). An entry whose count drops to 0
      from 1 or more raises an alert to admins naming it (S12.11.1), and stays until an admin
      removes it or keeps it by dismissing the alert; one that never drew a copy (an upload
      waiting to be chosen, one made ahead of a source's upgrade) raises nothing, its count of
      0 saying it is unused. An entry has drawn a copy once that copy opened in its worker
      (S11.10.1), the one place every draw passes through. The card holds **Upload Release…**
      (S11.7.4) and the switch **Download the releases linked servers need** (S11.10.2.1), on
      by default and saved at once.
