# S17.1. Layout

1. **Layout**:

   ```
   README.md             what MoolaKata is, its release, the dashboard (CI's, on the Pages site)
   DEVELOP.md            the build's status, the conventions, the stack, setting up
   .github/workflows/    check.yml (web/check on every pull request), release.yml (S17.10),
                         mutate.yml (S17.10.4), base-image.yml (S17.8.5)
   docs/                 requirements/ (README.md and its sections), schema.md,
                         schema-review.md (what a review of the schema looks at), api.md,
                         link-protocol.md, connector/ and courier/ (each one's own
                         documents: protocol.md, S19.5.4), draft-record.md (the
                         drafts and their one save), operations.md, DEPLOY.md (a test
                         server on Proxmox or TrueNAS, its screenshots in deploy/),
                         dependencies.md (the register, S17.2.1), test-plan.md (the manual
                         tests), RELEASE.md (making a release, S17.10, its screenshots in
                         release/), GENESIS.md (the one-time setup for publishing),
                         REVIEW.md (how a review is run), mutation-testing.md (S17.5.12),
                         mutation-baseline.md and hardening/mutation/ (the CI baseline and
                         its survivors), external/ (copies of the outside documents the
                         requirements rest on), relay/ (a relay's brief, batches and
                         progress, on its work branch only and deleted before that branch's
                         pull request merges), mockups/ (MoolaKata-mock.html; check.py,
                         which opens its every view; and MoolaKata-app.html, which
                         web/ui/mockup/build.py writes there and git leaves out, S12.9)
   web/
     VERSION  dev.sh  release.sh  check  pins
     ui/                 index.html, deno.json, kit/ (the ui-kit, S17.3.10: its controls,
                         value types, theme/{tokens,base,kit}.css and icons.svg, pages/,
                         tests/), app/{main,router,config,hooks,draft}.js, api/, store/,
                         screens/, components/, charts/ (the chart wrappers),
                         account-types/ (one module per type: fields, icon, help),
                         styles/components.css, assets/, guides/, vendor/, tests/, mockup/
     server/             src/moolakata/: main.py, app.py, config.py, runtime.py, listener.py,
                         middleware.py, static.py, settings.py, tasks.py, alerts.py, mail.py,
                         mcp.py, ui/ (routes per area), auth/, keys/ (the master key, its
                         phrase, secrets), store/ (tables/, entities/, repos/, mapping.py,
                         alembic/), ledger/ (lots, gains, corporate actions), washes.py,
                         options/, prices/ (what is priced and when, asked of Courier),
                         bitcoin/ (descriptors, the batches of addresses sent to Courier),
                         courier/ (the pairing and the calls to Courier), importers/ (ofx,
                         csv, statements),
                         budgets/, projections/, loans/ (schedules, payoff planner), assets/
                         (items, valuations), education/, people/, gifts/ (occasions, holiday
                         tables), giving/, taxes/ (8949, txf, limits tables), documents/
                         (storage, thumbnails, the reader and its worker, the field parser,
                         retention), links/, dev/ (dev mode, seed data, the wheel check,
                         truenas_lab/: the TrueNAS lab, its QEMU image and its checks;
                         release/: web/release.sh's parts written in Python)
     install/            Dockerfile, compose.yaml, compose.tls.yaml, compose.truenas.yaml,
                         compose.connector-truenas.yaml, compose.courier.yaml (a Courier
                         on its own host), moolakata.toml, smoke.sh, images.json (the
                         images a release publishes, S17.8.2), proxy/ (reverse-proxy
                         examples)
   connector/            the MoolaKata Connector (S18): its core, drivers, page and image
   courier/              MoolaKata Courier (S19): its core, its store, providers/ (one per
                         price source), bitcoin/ (esplora, electrum, core), mail, releases,
                         and its image
   messages/             messages.json, the message table of the server, Courier, the
                         connector and the browser (S17.3.11)
   publish/truenas/      the server's and the connector's apps for TrueNAS's catalog,
                         check.sh, which tries them, and create-pr.sh, which proposes them
                         (S17.8.3.1)
   ```
