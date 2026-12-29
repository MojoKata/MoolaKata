# Upload Release

Adds the release a linked server runs to this server's releases from its files, for a server
with no Courier or one that keeps downloads off. A published release is uploaded as its page on
GitHub holds it: its **Bundle** and its **Attestation**, checked exactly as a download is. The
upload is your consent for that release alone. A refusal shows at the file it is about.

## Bundle {#release-bundle}

The release's bundle for this server's architecture, such as `moolakata-1.6.0-amd64.bundle.tar`:
its wheels, their lock and its pages, at most 1 GB. Its manifest must name the release the linked
server runs and this server's architecture, and be the very build it runs when it names its
build; anything else is refused at the file.

## Attestation {#release-attestation}

The file beside the bundle on the release's page, ending in `.sigstore.json`: it proves the
bundle was built by the release workflow of MojoKata/MoolaKata from that release's tag, and when, which is the
date the release is shown with.

## Without attestation {#dev-build}

For a linked server that runs a build of its own: a build never published, one whose version
ends in `-dev`, or its own build of a published version. Its bundle, built from its source with
the Dockerfile's `bundle` stage, has no attestation. **Upload** asks you to confirm that nothing
checks its code and that it runs as the worker of every copy whose source runs this build, with
that copy's data, then asks for your password again. Activity records who uploaded it, and each
copy it draws is marked **dev**, here and in its household's window. It stays in **Releases**
until an admin removes it. A release already here with its attestation is never replaced this
way.
