# S17.6. `web/dev.sh`

6. **`web/dev.sh`** is the developer's front door: alone it prints its commands (`setup`,
   `run`, `test`, `check`, `codegen`, `mockup`, `make-screenshots`,
   `download-screenshots`, `pr-screenshots`, `kit-engines`, `deno`, `vendor`,
   `audit`, `base-update`, `mocks`, `mutate`). **`codegen`** writes the generated code only: the OpenAPI
   document, the browser's types and its drafts' fields (`web/ui/api/`), found from the routes
   and the kinds the save takes (S13.8.11), and the browser's message codes
   (`web/ui/kit/messages.json`, from `messages/messages.json`, S17.3.11), in a few seconds;
   `web/check`'s drift step fails
   when any is out of date. The generated mockup (`mockup`) and the app's screenshots
   (`make-screenshots`, S12.7.5) are other generated content, with commands of their own;
   `download-screenshots` fetches main's guides' screenshots instead, and `pr-screenshots` shows
   images in a pull request's conversation. **`mutate`** is a mutation run
   (S17.5.12) over the modules named: a scratch copy of the server in `web/.dev/mutate` with what
   it reads from beside itself linked, the lock's `mutation` group installed there, the fast
   tests that import the modules (never the generated worlds or the browser's), a test map
   built afresh every run, its memory watched and the run stopped past a limit; it ends with
   the outcomes by file and the survivors by function. `mutate preflight` collects every test
   file a run may use in the copy, naming each that fails to collect. `mutate check` runs one
   change against one test file. `web/pins` holds the versions and hashes of the dev-only downloads
   (Deno, Playwright's Chromium, and by its digest the Playwright image **`kit-engines`** runs
   the ui-kit's data grid in, in Firefox and WebKit, with no network). Each download **`setup`** makes (uv by the hashes in
   `web/install/build-requirements.txt`, Python and the locked wheels by `uv sync`, Deno,
   Chromium) is tried up to four times, the pause between tries growing from five seconds: a
   refusal, a dropped connection or a body whose hash isn't the pinned one is fetched again, and
   a body of another hash is deleted, never kept. After the last try `setup` fails, naming the
   download (by its address, for the ones `dev.sh` fetches itself) and what went wrong.
