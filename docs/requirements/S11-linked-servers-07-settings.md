# S11.7. Settings › Linked Servers

7. **Settings › Linked Servers** lists each link: the peer's name and address, its
   fingerprint, its MoolaKata version and the link protocol it speaks, state (invited, requested, pending, active, paused, unreachable, refusing,
   refused by *<peer's server name>*, broken, ended; until when a pause lasts, since when it
   is unreachable, and what was refused and why in the state's tooltip), the last pull, and
   what flows each way, with *Pull now*, *Pause* and *End link*. **Unreachable** is a peer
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
      3. **By file bytes**: the bytes of the change's receipts and documents that have arrived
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
      whom, whether it is unlocked (by whom, and when it will lock), and the source's release
      with whether this server can draw it (*Version 1.6 · ready*, or what's missing, and
      the notice for a release more than 12 months old, S11.10.4, S11.10.5, and a **dev**
      pill for a copy an unattested build draws, S11.10.2.3), with *Create the access key*
      (S11.9.2), **Allow downloads** (S11.10.2.1), **Upload Release…** (S11.10.2.2), *Lock
      now* and *Reset copy* (S11.9.8). The section also sets **Release linked keys after**
      (S11.9.4), one hour unused by default.
   4. **Upload Release…** opens a dialog for a copy whose source's release this server cannot
      run yet: the release it needs (*doe-parents runs version 1.6.0*), the **Bundle** and
      its **Attestation** to choose, and **Without attestation**, a checkbox that sets the
      attestation aside and asks the unattested build's confirmation at **Upload**
      (S11.10.2.3). The files are checked as they arrive, and a refusal shows at the file it
      is about. Once checked, the release is stored as its entry in the repository of
      releases (S11.10.2) and the copy's release reads *ready*.
   5. **Releases** lists the repository of releases (S11.10.2) in a grid below the links,
      newest first, one row per entry: its **Version**, **Architecture**, whether it is
      **Attested** (its date, when its attestation entered the transparency log, in the
      tooltip), **From** (*Uploaded by Jane* or *Downloaded*), **When** it came, and **Links**,
      the count of links whose copy it draws, their servers named in its tooltip. Its values
      sit at rest, with no fields in its cells. **Remove** on a row deletes the entry and its
      files, recorded in Activity (S11.8); it is shown off while a link's copy is drawn by
      it, its tooltip saying which (*The copy from doe-parents is drawn by it*), and a
      removal refused for that says the same (*Must be unused: the copy from doe-parents is
      drawn by it.*). An entry whose count drops to 0 raises an alert to admins naming it
      (S12.11.1), and stays until an admin removes it or keeps it by dismissing the alert.
