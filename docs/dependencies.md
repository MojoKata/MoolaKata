# Dependencies

Every library MoolaKata runs with: what it is for, why it was chosen, what it could do that
MoolaKata must not (above all, reach out of the house), and when to look at it again. The
requirements set the rules (S17.2 the server's, S17.3.1 the browser's, S13.5 egress); this
page is the register.

**Audited against:** the hashes of `web/server/uv.lock` and `web/ui/vendor/manifest.json`
recorded in `web/audit.json` by `web/dev.sh audit --accept`, with what the scan found for each
package; `web/check` fails when either file no longer matches.

## The egress audit rule

A dependency can open a connection the egress guard (S13.5) never sees: the guard covers the
server's own HTTP client, not native code or a library's own client. So:

1. **Every change to `uv.lock` or `manifest.json` is followed by an audit** before it is
   committed: `web/dev.sh audit` scans the installed wheels and the vendored files for URLs
   and the words of telemetry and update checks, leaving out only the URLs that name
   documentation (a documentation site by its exact host, a repository's pages on GitHub, a
   project's page on PyPI, the names reserved for examples), so an API or download host is
   always a finding, diffs the findings against this page, and
   runs the server and the document worker in a network namespace with no interfaces through a
   document read, a price refresh against the stubs, a backup and a pass of the tasks, failing
   on any socket opened to a non-loopback address. There a call out fails at once and leaves
   nothing to find afterwards, so the run is traced by `strace` through every process it
   starts, and every connect and send (`connect`, `sendto`, `sendmsg`, `sendmmsg`) is judged by
   its destination: one that is neither a Unix socket nor loopback, by Python or native code,
   fails the run. The audit needs `strace` and an unprivileged user namespace on the machine
   (`unshare -U -n`, which some distributions turn off).
2. **`web/check` only checks that the audit happened**: the hashes in `web/audit.json` must
   match the files, which costs nothing, and that check is the gate. The audit itself is run
   by hand, on a developer's machine, when a dependency changes; no CI job runs it.
3. **A finding is recorded here, with its switch.** A library that *can* reach out is marked
   **egress** in its Risks column with what turns it off and where MoolaKata does so; a
   library that is *known* to send telemetry is marked **telemetry** as well, and is the first
   to revisit when an alternative appears.

## Python (the server)

Pinned with hashes in `web/server/uv.lock`; Python 3.14 (every native wheel below exists for cp314 on both architectures, checked on PyPI 2026-10-15); installed in the image from wheels
for amd64 and arm64 (S17.8.1). *Direct* means named in `pyproject.toml`.

### Direct

| Library | Version | Purpose | Decision | Risks | Revisit |
|---|---|---|---|---|---|
| fastapi | 0.143.0 | the routes and the generated OpenAPI (R3.9) | the common choice with Pydantic; the contract check (S17.5) needs its OpenAPI | **egress** from the browser: its docs pages load Swagger UI and ReDoc from `cdn.jsdelivr.net` and their fonts from `fonts.googleapis.com`; `app.py:198–200` turns the pages and the OpenAPI route off (`openapi_url`, `docs_url`, `redoc_url` are `None`), so no page loads them. Pulls starlette and anyio | if the OpenAPI output drifts between releases and the typedef check keeps breaking |
| pydantic | 2.14.1 | request and response models, exact decimals (S13.8.2) | FastAPI's own; pydantic-core is Rust | none known; `raw.githubusercontent.com` is named only in a docstring of `pydantic.v1`'s date parser, crediting the source it was taken from, and never fetched | with FastAPI |
| hypercorn | 0.19.2 | the listener: HTTP/1.1 and HTTP/2, TLS in `tls` mode, SSE (S13.3) | the ASGI server with HTTP/2 and no C extension; uvicorn had no HTTP/2 | none known | if HTTP/2 or the graceful stop (S13.6) misbehave behind a proxy |
| sqlalchemy | 2.1.4 | Core tables mapped onto dataclasses (S14.1) | Core without the ORM's models keeps the schema free of logic; SQLModel rejected (rejected ideas 8) | none known; greenlet for its async bits, unused | — |
| alembic | 1.20.0 | numbered schema revisions (S14.1.3) | SQLAlchemy's own migration tool | none known | — |
| argon2-cffi | 25.1.0 | password hashes, argon2id (S13.7.3) | the reference binding | none known | — |
| cryptography | 50.0.2 | AES-GCM, HKDF, Ed25519 for links and the connector, X25519 for documents, copies and sealed boxes (S15.3, S11.9.6, S18.4.5) | the one maintained Python crypto library with these primitives; Rust and OpenSSL inside | none known | on every OpenSSL advisory it carries |
| httpx | 0.28.1 | the one outbound client, behind the egress guard (S13.5) | sync and async, HTTP/2, a transport the guard can wrap | **the** egress path, by design: every call goes through the guard | — |
| sqlcipher3 | 0.6.3 | SQLCipher for the main database and the linked copies (S14.1, S11.9.11), and the connector's vault (S18.3.1, below) | the wheel that bundles SQLCipher, so the image compiles nothing | few maintainers; a stale wheel would pin SQLCipher's version | each release: is its SQLCipher current, and does the arm64 wheel exist; 0.7.0 is [F#1060](https://github.com/MojoKata/MoolaKata/issues/1060) |
| ofxtools | 1.1.1 | reading OFX and QFX (S1.3.2) | the only maintained parser; pure Python; GPL-3.0-only, compatible | slow releases | if an institution's file it refuses can't be worked around |
| pillow | 12.3.0 | thumbnails, EXIF orientation, preparing images for OCR (S9.5, S9.8.2) | the standard | a decoder bug is reachable from an upload: the decompression-bomb limit and the pixel cap (S9.8.4.3) guard it; the worker is separate | on every Pillow security advisory |
| numpy | 2.5.4 | projections (S6.9) and RapidOCR's arrays | required by the OCR stack anyway | none known | — |
| google-re2 | 1.1.20251105 | a rule's `re:` pattern (S2.7.1) | Google's RE2 matches in time linear in the payee, so no pattern a user saves can hold the server; Python's `re` backtracks; wheels for cp314 on both architectures, no dependencies | parses each user's pattern: the 200-character limit and RE2's own memory budget bound it | if a release stops shipping cp314 wheels for arm64 |
| python-multipart | 0.0.32 | multipart uploads | FastAPI's parser for files | parsing untrusted input: the request limits (S13.7.6) bound it | on its advisories |
| segno | 1.6.6 | the two-step QR code (S10.1.6) | pure Python, no image dependency | none known | — |
| pypdfium2 | 5.14.0 | a PDF's text layer and first-page render (S9.5, S9.8.2) | PDFium is the engine browsers ship; wheels for both architectures | parses untrusted PDFs: only in the worker, with its limits | on PDFium advisories |
| pi-heif | 1.4.0 | reading iPhone photos (HEIC) (S9.1) | decodes only, smaller than pillow-heif | libheif parses untrusted input: worker only | — |
| rapidocr | 3.10.0 | the OCR pipeline over the PP-OCR models (S9.8) | runs the models on ONNX Runtime with no service and no GPU; ships the models in its wheel | **egress**: downloads a model when its path is missing (`requests`); MoolaKata names every model's path and checks its hash first (S9.8.3), so it never does. Brings opencv, shapely, pyclipper, omegaconf, tqdm, requests, six, colorlog | when a smaller English-only model ships, or an engine without the `requests` and `tqdm` baggage |
| onnxruntime | 1.31.0 | runs the OCR models on the CPU (S9.8.2) | the runtime RapidOCR targets; CPU wheels for amd64 and arm64 | **egress, telemetry**: carries Microsoft's 1DS telemetry client with its collector URL (`mobile.events.data.microsoft.com`) compiled in. MoolaKata calls `disable_telemetry_events()` before the first session (`documents/ocr.py`); a probe of the image saw no connection either way. Its model tools (`onnxruntime.transformers`) download models from `storage.googleapis.com` and name a nightly index on `test.pypi.org` in their usage notes; nothing in MoolaKata imports them. In the image, where the home directory is unwritable, the import logs *Failed to persist telemetry device ID; using an in-memory identifier* once per worker start: expected, and better than the file it wanted to write. First on the list to replace | each release: whether the wheel's telemetry became opt-out at run time, and whether a build without it (or another runtime) is available; 1.32.0 is [F#1061](https://github.com/MojoKata/MoolaKata/issues/1061) |

### Transitive, worth knowing

| Library | Version | Pulled by | Risks |
|---|---|---|---|
| opencv-python-headless | 5.0.0.93 | rapidocr | native; parses images, but only after Pillow has decoded them; no network code known |
| requests, urllib3 | 2.34.2, 2.8.0 | rapidocr | **egress**: a general HTTP client; nothing in MoolaKata calls it; rapidocr uses it only for a model download that never happens (above) |
| tqdm | 4.70.1 | rapidocr | progress bars; **egress** by name only: its optional notifiers for Slack, Telegram and Discord, which nothing in MoolaKata or rapidocr imports |
| opentelemetry-api | from `uv.lock` | fastapi | the tracing API alone, which records nothing and sends nothing without an SDK and an exporter, neither of which is installed; its files name telemetry, which is what the audit's word scan flags |
| email-validator, dnspython | from `uv.lock` | fastapi (its email field types) | dnspython can look up DNS; email validation's deliverability check, which would, is never asked for |
| omegaconf, pyyaml | 2.4.0, 6.0.3 | rapidocr | config parsing; none |
| shapely, pyclipper | 2.2.0, 1.4.0 | rapidocr | geometry for text boxes; none |
| protobuf, flatbuffers | 7.36.2, 25.12.19 | onnxruntime | model file formats; parses only the shipped, hash-checked models |
| starlette, anyio, h11, h2 | 1.7.0, 4.15.1, 0.16.0, 4.4.1 | fastapi, hypercorn, httpx | the HTTP stack; parses untrusted requests behind the request limits |
| certifi | 2026.7.22 | httpx, requests | the CA bundle for outbound TLS; a stale bundle refuses a renewed root |
| cffi, argon2-cffi-bindings, greenlet, markupsafe, charset-normalizer, pydantic-core | — | the above | native, no network code known |

### Development only (never in the image)

| Tool | Version | Purpose | Risks |
|---|---|---|---|
| pytest | from `uv.lock` | the tests | — |
| pytest-xdist, execnet | from `uv.lock` | the server tests across workers, one process each (S17.5) | none; execnet starts its workers as local subprocesses, and its files name only its documentation |
| hypothesis, sortedcontainers | from `uv.lock` | property tests of the pure parts: loan schedules, carried lots, flows, transfer matching (S17.5) | none; its files name only documentation hosts and the list of top-level domains it draws URLs from; its example database is off (`database=None`), so it writes nothing |
| ruff | from `uv.lock` | lint and format | — |
| mutmut, libcst, textual, click, setproctitle, linkify-it-py, mdit-py-plugins | from `uv.lock`, group `mutation` | mutation runs (`web/dev.sh mutate`, S17.5.12), installed only in the run's scratch copy, never by `setup` | none; their files name only documentation hosts (textual's include its docs' and example apps'), with no telemetry words; setproctitle renames mutmut's workers (`mutmut: <change>`), so the run measures memory by process tree |
| coverage | from `uv.lock` | what the tests reach, in `web/check` and `web/dev.sh coverage` (S17.5.8) | none; its files name only its documentation |
| playwright | from `uv.lock` | browser tests, on its headless Chromium, which `web/dev.sh setup` fetches from Playwright's CDN itself and refuses unless the archive's SHA-256 is `web/pins`' (amd64; the revision and version are the ones this playwright runs) | **egress** at `web/dev.sh setup` only |
| mcr.microsoft.com/playwright | by digest in `web/pins`, its tag the version of the playwright in `uv.lock` | the ui-kit's data grid in Firefox and WebKit (`web/dev.sh kit-engines`, S17.5.13): their builds need Ubuntu's libraries, which the image holds | **egress** at its pull only; the tests run in it with no network (`--network none`) |
| ubuntu:24.04 | by digest in `web/server/src/moolakata/dev/truenas_lab/qemu.Dockerfile`; its packages (qemu-system-x86, qemu-utils, ovmf, socat) as Ubuntu's archive has them at the build | the TrueNAS lab's QEMU (`web/dev.sh truenas-lab`, docs/test-plan.md) | **egress** at its build only; the container runs with `/dev/kvm` on the host's network, QEMU's forwards on the loopback alone |
| TrueNAS-SCALE-25.10.7.iso | the machine's shared copy (coworker), checked against its SHA-256 before each install | the TrueNAS lab VM's system | **egress** at coworker's fetch only; the VM reaches the internet through QEMU's user-mode network, and the lab's checks through it (the catalog, the container-utils image) |
| sigstore | from `uv.lock` | verifying npm provenance in `vendor add` (S17.3.1) | **egress** at `vendor add` only. Its sign-in for signing (`accounts.google.com`, `token.actions.githubusercontent.com`) is used only to sign, as a CI job does; `vendor add` only verifies, so never signs in |
| securesystemslib, id | from `uv.lock` | sigstore's signers and its sign-in for signing | **egress** when signing only: securesystemslib's Sigstore signer (`token.actions.githubusercontent.com`) and id's ambient credentials (`iamcredentials.googleapis.com`, `www.googleapis.com`) fetch an identity token to sign with, as a CI job does; `vendor add` only verifies, so neither is called |
| uv | 0.12.5 | the build stage's installer (`install/build-requirements.txt`, hashed), and the development environment's: `web/dev.sh setup` installs it from the same file into its own venv in `web/.tools` (`web/uv-path`) | fetches wheels at image build and at setup only |
| hatchling, packaging, pathspec, pluggy, tomlkit, trove-classifiers | 1.33.0, 26.4, 1.1.1, 1.7.0, 0.15.3, 2026.9.21.13 | the build backend of MoolaKata's wheel in each release's worker bundle (`install/bundle-build-requirements.txt`, hashed; the Dockerfile's bundle stage, S17.10.2) | fetches wheels at the bundle's build only |
| Deno | 2.9.7 | type-check, lint and format of the browser app (`web/pins`) | **egress** at `setup` only |
| python:3.14-slim-bookworm | by digest in the Dockerfile | the image's base | security updates arrive only when the digest moves: with each release and on a Debian or Python fix, by `web/dev.sh base-update`, which the weekly base image workflow runs once the tag moves (S17.8.5). Last moved: 2026-12-31, Python 3.14.8 → 3.14.11, picked up 24 Debian packages, among them libssl3 3.0.22-1~deb12u1 → 3.0.22-1~deb12u2, openssl 3.0.22-1~deb12u1 → 3.0.22-1~deb12u2, zlib1g 1:1.2.13.dfsg-1 → 1:1.2.13.dfsg-1+deb12u1 (Docker Hub's build of 2026-12-19) |

## The connector

`connector/requirements.txt`, pinned with hashes for CPython 3.14 on amd64 and arm64; Python
3.14; the standard library and two dependencies (S18.1.2), each at the version and by hashes of
the wheels the server's `uv.lock` holds (a connector test fails otherwise). No driver has a
dependency yet.

| Library | Version | Purpose | Decision | Risks | Revisit |
|---|---|---|---|---|---|
| cryptography | 50.0.2 | the action, status and sealing keys, the vault key's HKDF, opening sealed credentials | the one library with Ed25519, X25519, HKDF and AES-GCM; the standard library has none | none known; with the server's copy | with the server's |
| cffi, pycparser | 2.1.1, 3.11 | cryptography's binding | come with it | none known | — |
| sqlcipher3 | 0.6.3 | the vault, `vault.db`, a SQLCipher database under the raw key its words derive (S18.3.1) | the wheel the server's database uses, which bundles SQLCipher, so the image compiles nothing; the standard library's sqlite3 has no encryption | as the server's copy: few maintainers, and a stale wheel would pin SQLCipher's version | with the server's |
| python:3.14-slim-bookworm | by digest in `connector/Dockerfile` | the image's base | the same digest as the server's; moved with it (S17.8.5) | as the server's | with the server's |

## Courier

`courier/requirements.txt`, pinned with hashes for CPython 3.14 on amd64 and arm64, each the
version the server's `uv.lock` pins; Python 3.14; the standard library and three dependencies
(S19.1.2). No job has a dependency of its own yet. Courier parses the internet's answers, so a
library here that turns hostile holds none of the household's data and reaches nothing of the
server's (S19.2.5).

| Library | Version | Purpose | Decision | Risks | Revisit |
|---|---|---|---|---|---|
| cryptography | 50.0.2 | the Courier key, the certificate it serves, opening sealed credentials | the one library with Ed25519, X25519, ECDSA certificates and AES-GCM | none known; with the server's copy | with the server's |
| cffi, pycparser | 2.1.1, 3.11 | cryptography's binding | come with it | none known | — |
| sqlcipher3 | 0.6.3 | the store, a SQLCipher database (S19.4.1) | the server's own store's library, with its SQLCipher built in | native code, reading only Courier's own store | with the server's |
| httpx | 0.28.1 | the jobs' HTTP client, beneath the egress guard (S19.3.4) | the server's own client: the guard's checks and ceilings are the server's | **egress**: only through `egress.Client`, which checks each connection's address | with the server's |
| httpcore, h11, anyio, idna, certifi, typing-extensions | 1.0.9, 0.16.0, 4.15.1, 3.20, 2026.7.22, 4.16.0 | httpx's transport, parser and names; certifi's roots unused, since TLS is verified against the system's | come with httpx | as the server's copies | with the server's |
| python:3.14-slim-bookworm | by digest in `courier/Dockerfile` | the image's base | the same digest as the server's; moved with it (S17.8.5) | as the server's | with the server's |

## TrueNAS's catalog apps

What the two apps in `publish/truenas/` (S17.8.3.1) run with that is TrueNAS's, on a NAS or
while they are tried. None of it is in either image or in this repository: TrueNAS's tools copy
their library into the proposal itself.

| What | Version | Purpose | Risks | Revisit |
|---|---|---|---|---|
| TrueNAS's rendering library | `lib_version` in each `app.yaml` (2.3.25) | turns each template and the household's form into the compose file the NAS runs | TrueNAS's code, run by TrueNAS's middleware | when the catalog has a newer one: `lib_version`, then `check.sh` |
| ghcr.io/truenas/containers/container-utils | 1.1.1, by digest in each `ix_values.yaml` | the permissions step that gives the storage to each app's account before it starts | runs as root with CHOWN, FOWNER and DAC_OVERRIDE and no network, for a moment, on the household's NAS | TrueNAS's bot moves it once the apps are in the catalog; before then, at each proposal |
| ghcr.io/truenas/apps_validation:slim | TrueNAS's current, unpinned | the renderer `check.sh`, `create-pr.sh` and `web/dev.sh truenas-lab test` run through TrueNAS's `ci.py` | **the Docker socket**: it renders with the machine's Docker, so run them on a development machine only; **egress** while they run (the catalog and the images) | — |

## GitHub Actions (checks and releases)

The workflows in `.github/workflows/` (S17.10) use GitHub's own actions only, each pinned by
the commit its release tag named; a release is adopted after 14 days, as a browser library is
(S17.3.1). Everything else they run is the repository's own scripts.

| Action | Version | Commit | Purpose | Risks | Revisit |
|---|---|---|---|---|---|
| actions/checkout | 7.0.1 (2026-07-20) | `3d3c42e5aac5ba805825da76410c181273ba90b1` | the source, in every workflow, without keeping the token (`persist-credentials: false`) | none known | when its major version changes |
| actions/download-artifact | 8.0.2 (2026-10-07) | `9000827ccba6bdab643e8b6fd33ac0654aef8333` | the test jobs' coverage data, into the `check` run's coverage job, and on `main` the coverage site and the generated mockup, into its Pages job; the `mutate` run's test map and its stats' parts, into its plan, and the map and the merged stats into its jobs; the `release` run's worker bundles (S17.10.2) and their attestation, into its attesting and drafting jobs | none known: it reads the run's own artifacts with the job's token | when its major version changes |
| actions/upload-artifact | 7.0.2 (2026-10-07) | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` | the coverage reports (S17.5.8) and the generated mockup (S12.9, the file itself) of each `check` run, kept 30 days, and each test job's coverage data for the coverage job, kept a day; the `mutate` run's test map and stats (a week; each part of the stats, a day) and each of its jobs' outcomes and survivors (90 days, for `web/dev.sh mutate gather`); each `release` build's worker bundle and the bundles' attestation (S17.10.2, a day); and the tree each passing pull-request run of `check` or `release` tested (`tested-tree`, 30 days, S17.10.1) | none known: it writes to the run's own storage with the job's token | when its major version changes |
| actions/upload-pages-artifact | 5.0.0 (2026-04-10) | `fc324d3547104276b827a68afc52ff2a11cc49c9` | the coverage site (S17.5.8), with the mockups (S12.9), packed for publishing, after a passing `check` on `main` | none known: it packs the folder with `tar` and hands it to actions/upload-artifact, pinned by commit in its own steps | when its major version changes |
| actions/deploy-pages | 5.0.1 (2026-09-01) | `368f82528645a54fb793d4d04e342629a3f51346` | publishes the coverage site to the repository's GitHub Pages | it publishes, by design: its job alone holds `pages: write` and `id-token: write`, in the `github-pages` environment, which takes `main` only | when its major version changes |
| actions/attest-build-provenance | 4.2.2 (2026-08-06) | `4d101475d8b20a2381f78447822ac1eab6504dd8` | the build-provenance attestation of each released image, and one of both architectures' worker bundles (S17.10.2) (Sigstore's public instance) | **egress** to Sigstore and the registry, by design, in the release's joining and attesting job (`publish`) only, which alone holds `id-token: write` | when its major version changes |
| GitHub-hosted runners | `ubuntu-24.04`, `ubuntu-24.04-arm` | — | the checks; the amd64 and arm64 builds and smoke runs | the images are GitHub's; free for a public repository | if GitHub's terms for public repositories change |

## JavaScript (the browser app)

Vendored as npm tarballs under `web/ui/vendor/`, adopted only through `web/dev.sh vendor
add` (S17.3.1): a 14-day cooldown, the registry's integrity hash, Sigstore provenance where the
package publishes it, and a reviewed diff. Loaded under a CSP with no third-party origin
(S17.3.3), so a library can't reach out even if it tried; the risk is what a release could do
inside the page.

| Library | Version | Published | Provenance | Purpose | Decision | Risks | Revisit |
|---|---|---|---|---|---|---|---|
| preact | 10.29.8 | 2026-08-01 | verified | rendering | small, no build step, HTM-friendly (R1.1) | none known | — |
| htm | 3.1.1 | 2022-04-26 | none | JSX-like templates without a compiler | the only way to write components with no build step | unmaintained since 2022 and publishes no provenance; stable, and the surface is tiny | if a Preact release stops working with it |
| @preact/signals-core | 1.14.4 | 2026-07-07 | verified | the signal primitives | pulled by @preact/signals | none known | — |
| @preact/signals | 2.11.3 | 2026-09-30 | verified | state (R1.1) | Preact's own | none known | — |
| preact-iso | 2.12.2 | 2026-08-11 | verified | routes and lazy screens (R1.1) | Preact's own router | none known | — |
| echarts | 6.1.0 | 2026-05-19 | none | every chart (S17.4) | the only candidate covering donut, treemap, Sankey and the fan without code of our own | large surface (~330 KB gzip, loaded only by chart screens); publishes no provenance, so a release is trusted on the integrity hash and the diff alone | if a smaller library gains treemap and Sankey, or if ECharts starts publishing provenance |
| prosemirror-model | 1.25.12 | 2026-09-21 | none | the document and its schema | the Note editor's core (S12.18.15): a schema of our own drops what it doesn't allow, pasted or typed | loaded only when a Note is edited (~140 KB gzip for the set); publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| prosemirror-transform | 1.12.4 | 2026-10-22 | none | the edits a document takes | pulled by the others | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| prosemirror-state | 1.4.4 | 2025-10-23 | none | the editor's state and selection | pulled by the others | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| prosemirror-view | 1.42.8 | 2026-10-24 | none | the editable view; paste and copy | pulled by the others; its pasted HTML is parsed in a detached, inert document and kept only as the schema allows | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| prosemirror-commands | 1.7.2 | 2026-08-05 | none | the toolbar's and keys' commands | pulled by the editor | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| prosemirror-keymap | 1.2.3 | 2025-05-04 | none | the editor's shortcuts | pulled by the editor | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| prosemirror-history | 1.5.1 | 2026-09-29 | none | undo and redo | pulled by the editor | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| prosemirror-inputrules | 1.5.1 | 2025-10-15 | none | the list shortcuts (`- `, `* `, `1. `) and Backspace undoing one | Backspace-undo built in, rather than our own editing code | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| prosemirror-schema-list | 1.6.0 | 2026-10-30 | none | lists: a new item on Enter, indent and outdent, a paragraph made a list | pulled by the editor; its list commands rather than our own | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| orderedmap | 2.1.1 | 2023-05-17 | none | the schema's ordered maps | pulled by prosemirror-model | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| rope-sequence | 1.3.4 | 2023-05-17 | none | the undo history's list | pulled by prosemirror-history | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| w3c-keyname | 2.2.8 | 2023-06-07 | none | key names across browsers | pulled by prosemirror-keymap | publishes no provenance, so a release is trusted on the integrity hash and the diff alone; one maintainer for the whole set | if ProseMirror starts publishing provenance |
| @tanstack/table-core | 9.3.1 | 2026-10-12 | verified | the data grid's state: sorting, column order, widths, visibility and pinning, selection, opened rows (#680) | headless, so the kit draws the grid in its own theme, inputs and drafts; MIT | 77 unbundled modules; v9 is recent (first released 2026-08-04), so its newer features have had less use than v8's | if a release changes its feature API again |
| @tanstack/store | 0.11.3 | 2026-11-22 | verified | the state store table-core is built on | pulled by @tanstack/table-core | none known | with table-core |
| @tanstack/virtual-core | 3.19.16 | 2026-11-30 | verified | the data grid's virtual rows: which rows are in view, their measured heights, scrolling to a row (#680) | headless, no dependencies; MIT | releases often (49 in 2026), so the 14-day rule holds updates back | if its measuring stops working with rows of different heights |

## Copied code

Code adapted into MoolaKata from an open-source project, rather than loaded as a library: it is
the repository's own from then on, tested with it, and never updated by itself; a later fix
there is copied as a change of its own (S17.3.10.5). Its license and what was taken where are
in the notice beside it.

| Source | Commit | License | Into | What | Notice | Revisit |
|---|---|---|---|---|---|---|
| preact-components (the fork MojoKata/preact-components, of spy4x/preact-components) | `5be54c4` (14.6.0) | MIT | `web/ui/kit/listbox.js`, `web/ui/kit/tags.js` | the list's key table; the tag box's rules (names split at commas, case aside, the keys) | `web/ui/kit/NOTICE.md` | when a fix to those rules lands there |

## Shipped data

Figures MoolaKata ships from a published source rather than computes: each is copied into the
code with its source named beside it, shipped and updated with the tax tables (S16.11), and
taken only from a source whose terms let it ship.

| Data | Into | Source | Terms | Taken | Revisit |
|---|---|---|---|---|---|
| Yearly returns, 1928 to 2025, of US stocks (the S&P 500 with dividends), 10-year Treasury bonds, 3-month Treasury bills, US home prices and gold (S6.4.2.5) | `projections/pastreturns.py` | Aswath Damodaran, NYU Stern: *Historical Returns on Stocks, Bonds and Bills*, his page of them (`histretSP.html` on pages.stern.nyu.edu, the returns by year, updated January 5, 2026), every figure checked against it | his *Usage rules* (`datahistory.html` on pages.stern.nyu.edu): "there are no strings attached", "I want the data to be widely used", "this data is here for you to use", acknowledgment optional | Jan 1, 2027 | each January, when he updates it: the new year's row, and any year he revised |
| International stocks (S6.4.2.5) | none | MSCI EAFE, from 1970 | MSCI's index terms allow informational, non-commercial use only and no redistribution without its written consent: not shipped | — | when an index of them whose terms let its yearly figures ship is found ([G#1066](https://github.com/MojoKata/MoolaKata/issues/1066)) |
| The ages RMDs start at, by birth date, each tax year's (S8.6, S16.11) | `projections/taxtables.py` | IRC §401(a)(9)(C) as the SECURE Act §114 and the SECURE 2.0 Act §107 amended it; for the 73 and 75 spans, the IRS's 2024 regulations, read in Internal Revenue Bulletin 2024-33 on irs.gov: Treas. Reg. §1.401(a)(9)-2(b)(2)(iv) and (vi) (T.D. 10001, 89 FR 58886), which reserve (v) for those born in 1959, and the proposed (v), 73 for them (REG-103529-23, 89 FR 58644) | US law and regulations, in the public domain | Jan 1, 2027 | when REG-103529-23's (v) is made final, or a law moves an age |
| College costs a year, public and private (S6.2.2) | `projections/taxtables.py` | NCES *Digest of Education Statistics*, table 330.10 | a US government work, in the public domain | with each year's tables | each year's *Digest* |
