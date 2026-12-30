# A Linked Household, Cannot Show Yet

What another household shares with you is shown by their own release, which this server
runs apart, with no network. Until it can run that release, the window shows only the household,
when it last synced and what is missing. The copy still takes everything the other household
sends, waiting to be applied by their release, so it is up to date the moment it can be shown.
Once 1,000 changes or 500 MB wait, the sync line says **inbox full** with what is missing: only
what is shared and removed arrives until then, and the next pull carries on from there.

## What is missing {#cant-show}

The window says the one thing missing and what an admin here does about it:

- **Which this server does not have**: an admin here uploads the other household's release with
  **Upload Release…**, or turns on *Download the releases linked servers need*, so Courier
  fetches it from GitHub; this server checks either against its signatures.
- **Which this server is downloading**: it is on its way, and shows once it is checked and
  installed.
- **Which could not be fetched**: the download failed or did not check against its signatures;
  the reason follows, such as Courier not being paired. It is tried again at the next exchange,
  or an admin uploads it.
- **Which is not a published release**: the other household runs a build that was not released.
  An admin here may upload that build without attestation, which nothing checks.
- **A build this server does not have**: the other household runs its own build of a version,
  not the one here or published. An admin here may upload that build without attestation.
- **Reports no build**: the other household runs its server from a checkout, which names no
  build. An admin here uploads its build in Releases and chooses it from its version's
  **(missing)** menu.
- **No release is built for this server's architecture**: only a build made for it, uploaded by
  an admin here, shows it.
