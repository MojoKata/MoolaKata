# A Linked Household, Can't Show Yet

What another household shares with you is shown by their own MoolaKata release, which this server
runs apart, with no network. Until it can run that release, the window shows only the household,
when it last synced and what's missing. The copy still takes everything the other household
sends, waiting to be applied by their release, so it is up to date the moment it can be shown.
Once 1,000 changes or 500 MB wait, the sync line says **inbox full** with what's missing: only
what is shared and removed arrives until then, and the next pull carries on from there.

## What's missing {#cant-show}

- **Allow downloads in Settings › Linked Servers**: an admin here lets this server fetch the
  other household's release from GitHub, once for the link.
- **Downloading it**: it is on its way, and shows once it is checked and installed.
- **It couldn't be fetched**: the download failed or didn't check against its signatures; the
  reason follows. It is tried again at the next exchange.
- **It isn't a published release**: the other household runs a build that wasn't released.
