# A Linked Household, Cannot Show Yet

What another household shares with you is shown by their own MoolaKata release, which this server
runs apart, with no network. Until it can run that release, the window shows only the household,
when it last synced and what is missing. The copy still takes everything the other household
sends, waiting to be applied by their release, so it is up to date the moment it can be shown.
Once 1,000 changes or 500 MB wait, the sync line says **inbox full** with what is missing: only
what is shared and removed arrives until then, and the next pull carries on from there.

## What is missing {#cant-show}

- **Allow downloads or upload it in Settings › Linked Servers**: an admin here lets MoolaKata
  Courier fetch the other household's release from GitHub, once for the link, or uploads its
  files with **Upload Release…**; this server checks either against its signatures.
- **Downloading it**: it is on its way, and shows once it is checked and installed.
- **It could not be fetched**: the download failed or did not check against its signatures; the
  reason follows, such as Courier not being paired. It is tried again at the next exchange.
- **It is not a published release**: the other household runs a build that was not released. An
  admin here may upload that build without attestation, which nothing checks.
- **It runs a build this server does not have**: the other household runs its own build of a
  version, not the one here or published. An admin here may upload that build without
  attestation.
