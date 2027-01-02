# S17.3. The browser app

3. **The browser app: no build step.** The files in `web/ui` are the files the browser loads.
   1. **Libraries**: Preact (rendering), HTM (JSX-like tagged templates, no `eval`),
      @preact/signals (state), preact-iso (routes and lazy screens), the chart library
      (S17.4), and TanStack Table and TanStack Virtual for the data grid (S12.20), with
      TanStack Store, which TanStack Table is built on. Each is **vendored**: its npm tarball is committed under `web/ui/vendor/`,
      named with its exact version in `manifest.json`, and `vendor.py extract` unpacks the
      files the import map points at. No npm, no network at install.
      1. **Adopting a version** goes only through `web/dev.sh vendor add NAME VERSION`. It
         refuses a version published less than 14 days ago unless `--young` gives the reason
         (a security fix), which the manifest entry keeps. It checks the download against
         the registry's integrity hash. Where the registry holds SLSA provenance, it verifies
         it through Sigstore: built by GitHub Actions from the repository the manifest
         records for the package, for this name, version and tarball. A package whose pinned
         version had provenance is refused a version without it. It warns of npm
         dependencies, which must be vendored too unless the served files bundle them. It
         writes the manifest entry (version, publish date, tarball, integrity, repository,
         whether provenance was verified, the unpack directory and the served files), and,
         for an update, a diff of the served files, which is reviewed before the commit.
      2. **The hash** in `manifest.json` is npm's own integrity value for the tarball, so
         anyone can confirm the committed file is what the registry published. `vendor.py
         extract` (in `web/check`, `web/dev.sh` and the image build) refuses a tarball that
         doesn't match it.
   2. **An import map** in `index.html` resolves `import 'preact'` to the vendored file.
      JavaScript with JSDoc types, type-checked by Deno. No minification and no source maps,
      so a stack trace names a file in the repository.
   3. **Strict Content Security Policy**: `script-src 'self' 'nonce-…'` (the nonce covers only
      the import map), `style-src 'self'`, no inline scripts or styles, no `eval`. No
      third-party requests: no CDN, no web fonts, no analytics. A linked window drawn by its
      source's release (S11.10.1.1) takes its scripts, styles and fonts from that release's
      path alone, its requests to this server's API and those files, and its pictures from
      them and the copy's documents, with `default-src 'none'`.
   4. **The first paint loads only what it draws.** The first paint of an address is the frame
      (the entry point, the stylesheets the page links and what they import) and that screen's
      own static import graph. Everything else is loaded by a native `import()` after the
      screen renders, at the first quiet moment, so it is usually there before its first use;
      a use that comes sooner loads it at once and waits for it: the kit's fields, dialogs,
      menus and pickers, the question asked before a destructive action and a save's
      questions, the help pane's
      Markdown, sign-in once signed in, and a screen's dialogs, forms and other tabs' bodies.
      A part drawn at first paint is static, with every card it draws, so none pops in after
      it; one not drawn until it is chosen (a dialog, a tab other than the first) loads on its
      first use, whole, its cards with it: an account's Overview cards are in the account
      page's static graph, with them the tabs whose modules draw an Overview card (Items, a
      loan's Schedule, a 529's Contributions and Withdrawals), and its other tabs (Holdings,
      Positions, Transactions, Reconcile, Documents, Sharing, Payoff, Goal and Settings) load
      when opened, the Settings tab with its sync card and a 529's Goal tab with its education
      projection's cards.
      While a part waits for its module, or for what it reads, it draws its **loading
      skeleton** (`kit/skeleton.js`), which is its busy marker: drawn at once at the part's
      size, transparent and `aria-busy="true"`, so a page waiting to settle waits for it; it
      fades in by a CSS animation delayed 300 ms, never a script's timer, so a part that
      comes sooner is never seen to load. Its shape is its kind's: a grid's header and rows, a
      card's title and lines, a dialog's title and fields in a dialog's frame.
      A module that does not load (the connection dropped while it came) stays failed for the
      page's life, as the browser keeps a failed `import()`: the screen or part says so in its
      place, *Screen not loaded: the connection to the server dropped while it came (reload
      the page)*, or *Part of the page not loaded: …* for a tab's body, a form or a dialog (in
      a dialog's frame, with Close), or for the kit's dialogs, menus and pickers, where the
      toasts are, with Reload, which loads the page again.
      The entry point imports none of the kit's fields, dialogs, menus or pickers; the frame's
      own menu loads the kit's at its first open; a screen that draws a form at once imports
      its fields. Every screen is a module of its own, loaded by `import()` on its first visit,
      and the data grid loads only the TanStack Table features it uses, each from its own
      module. A linked household's window loads nothing ahead of its use: its pages load only
      what the release that draws them carries (S11.10.1.1).
      1. **The first screen** (sign-in, the Dashboard) is under 180 KB compressed.
      2. **Held per part.** A first paint is measured in parts, each file gzipped on its own:
         the frame; the grid (the kit's grid and the TanStack modules every list screen
         shares); and each screen's own modules beyond the frame and, where it draws it, the
         grid. `web/ui/first-screen.json` records each part's modules and gzipped size, and
         for each screen the router and the entry point name whether its first paint draws the
         grid. A test fails when a part gains a module the file does not list (named, with the
         module that imports it), when it grows more than 2 KB over its recorded size, when a
         screen starts or stops drawing the grid with the file unchanged, and when a part
         passes its own backstop: the frame 100 KB, the grid 150 KB, a screen's own 300 KB.
         `web/dev.sh first-screen` writes the file, in the change that adds to a first paint,
         so the growth shows in its diff; CI prints each part's size, its change and its
         backstop.
   5. **Cache-busting**: the app is served under `/ui/v/<version>/`, with a one-year cache
      in a release. A build between releases (a `-dev` version, S17.10.2.2) and the dev server
      serve the same paths with `no-cache`, since their files change under one version.
      `index.html`, templated with the version, where its files are and the nonce, is
      `no-store`. A linked window drawn by its source's release has that release's files
      under `/ui/linked/<link-id>/v/<version>/`, served by its worker by the release's own
      rules (S11.10.1.1); a page of a release its source no longer runs is told to reload, as
      a page from before an upgrade is.
   6. **Plain CSS** with custom properties and `@layer`: the ui-kit's theme (S17.3.10:
      `tokens.css`, colors and sizes, dark first; `kit.css`, its controls), then the app's
      `base.css` and `components.css`, which draw their colors and sizes from the tokens.
      Icons are one SVG sprite, the kit's.
   7. **The server is the only state.** The browser remembers only how the page looks: theme,
      sidebar, help pane, a tour's width, each data grid's sort and columns as arranged
      (S12.20.4, kept by the kit under the grid's name, `mk-grid-` and the name), privacy
      mode; and, for a tab, the tour
      open in it and the counts it started from (S12.17.2).
   8. Current Chrome, Edge, Safari and Firefox; no polyfills.
   9. **Editing records** (S12.15) goes through one module, `app/draft.js`, never through
      request bodies a dialog builds itself.
      1. **`Record`** holds a record's kind, id, version and state (new, read or deleted), its
         values (`data`) and, for each field changed, the value it had (`modified`). It reads
         and sets fields, puts one or all back, says whether anything changed, and gives the
         changes in the API's form. It neither reads, saves nor draws.
      2. **Fields** come from the OpenAPI document: `moolakata.contract write` writes
         `api/fields.js` beside `api/types.js`, each field's name, type, whether it may be
         empty, its choices and, for a reference, the prefix of what it refers to, so the
         browser's fields can't drift from the server's models (S17.5). Each type parses what
         is typed, formats a value for its input, compares two values and writes the API's
         form. An entity class (`Transaction`, `Gift`, `BudgetLine`) extends `Record` and adds
         what only the browser needs (labels, input hints, defaults, values worked out for
         display), never a field's type.
      3. **Rules** are declared on the entity class: a field that applies only when another
         has a value, and what it becomes otherwise; a field set when. Whether a field must
         have a value is the server's to say, at Save. The same declarations decide which
         inputs a dialog shows. A hook that runs on a change may do what a declaration
         can't, and is used only then. An edit a rule makes
         is tied to the edit that caused it, and is put back with it.
      4. **Related records** are records of the draft, tied by their reference fields; a
         reference marked as deleted with what it refers to (`schema.md` §4) makes the draft
         delete, and put back, the records it owns with their owner. A set of pairs with no id
         of its own is a list field of the record that holds it.
      5. **`Draft`** reads the records a dialog edits, keeps one Preact signal per record (so
         an edit redraws what reads that record), makes new records' ids, marks checkpoints
         for a dialog opened from a dialog (S12.15.7), and saves through S13.8.11, keeping its
         `Idempotency-Key` while a retry sends the same ops. The live stream (S12.6) never
         changes a draft. It is dropped after a save that succeeds or a **Discard**, and kept
         after a question, a refusal or a lost connection. In the generated mockup's build
         (S12.9) the ids it makes repeat from run to run, counted apart from the server's.
      6. **The shared form pieces** (`components/draft-form.js`) make a form its fields and
         nothing more: `useDraft` reads its records into a draft and reads them again after
         a 412; `<DraftDialog>` and `<DraftForm>` bring the question before discarding (with a
         guard on the router for a screen's form), the button that saves, then saves anyway
         or reloads, and what a save came to above it; `<RecField>` draws a field by its type
         (its kind's typed input for money, quantities, whole numbers and dates, a list for a
         choice or a reference, a switch for yes or no) bound to its record: its value, what
         was typed, its mark and its refusal, and hidden while a rule says it doesn't apply.
      7. **A record that holds from a date on** (a budget's plan line, from a month on: a
         change adds a row from then, earlier months keeping theirs): its entity class says
         which month the form changes it from and sends it with every change (a `changes()`
         that adds it), is taken out by a change rather than deleted (`removal`), and its
         kind on the server makes a row from that month, or changes the record when it starts
         then. A row from that month made since the record was read (a change saved
         meanwhile) makes the change stale (S12.15.5) rather than overwriting it unseen. The
         save's answer names the record as it was sent. One kind is built this way; a
         second would make it a declaration of the draft and the save.
      8. **Typed inputs** (S12.18) are one component, `<TypedInput>` in
         `kit/fields.js`, given a kind from `kit/kinds.js`: the kind's characters (a
         pattern each typed or pasted character is tested against, in `beforeinput`), its
         paste clean-up (also for text put in whole), its whole-value check and what it says
         when one fails. Over
         `<ValueInput>`'s controls (× in the field; min · default · max or all under it), it keeps the mark: set when the field is
         left, at Save, or when a key or paste is refused, and cleared by any change. Kinds are
         plain data and functions, tested without a page. Read (S12.18.6), every input of
         the kit draws `<ReadValue>` instead, the text its kind gives it (`readText`, and a
         record's page from its id's prefix, which the app passes in); a form reads through
         the kit's one context, `Reading`, which `<DraftDialog read>` and `<DraftForm read>`
         set, its value the reason the form's own actions show.
      9. **Actions and state** (S12.19) are components of `kit/state.js`: `<Action>`
         (a button; given `why`, it is `aria-disabled`, ignores its click and Enter, and shows
         `why` as its tooltip and screen-reader description), `<Empty>` (a line and its
         action), `<StatePill>` (a pill whose tooltip, reached by Tab, explains it),
         `<Attention>` (a one-line notice and its action buttons) and `<RowTool>` (a row's
         pencil or eye, S12.19.5).
   10. **The ui-kit** (`web/ui/kit/`): the app's controls and theme as a package of their own,
       which the app builds on and which never imports the app.
       1. **What it holds**: the theme (`theme/tokens.css`, every color, size and radius as a
          custom property, dark first and then light, the palette's keys among them, S12.8.1; `theme/kit.css`, the controls' styles,
          drawn only from the tokens; the icon sprite); the HTM binding (`kit/html.js`, which
          `app/html.js` passes on); the value types (exact decimals, durations, the kinds of
          S12.18, and formatting, told the user's choices by the app); the fields
          (`Field`, `Input`, `TypedInput`, `NumberInput`, `ValueInput`, `CountInput`,
          `SpinInput` (a small whole number stepped by chevrons and ↑ ↓), `NoteInput` and
          `NoteView` (a note written and read, S12.18.15; its editor on ProseMirror, loaded on
          demand; its text drawn in the theme's last cascade layer, `note`, which sets
          everything inside back to the browser's defaults before the note's own look, so no
          rule of the app's reaches it: every stylesheet writes in a layer, and only reduced
          motion is `!important`),
          `Select`, `Switch`, `ReadValue`, `TagInput`, `DateInput`, `TimeInput`); the building
          blocks (tabs,
          chips, avatars, tiles, loading and failure, amounts and percents, and the
          components of S17.3.9.9); and the overlays (the dialog shell and its stack, the
          question before an action, menus, tooltips, toasts); the data grid (`kit/grid/`,
          S17.3.10.6); and the keys every field shares (Home and End in typed text). What knows records,
          drafts, guides, screens or the server stays in the app: `RecField` binds a kit
          control to a record's field, a dialog's guide and its guard against losing changes
          are passed to the dialog shell, and a grid's rows, its cell editors and what its
          rows open to are passed to the grid.
       2. **A control's contract**: its value in and its change out, `readOnly` (its read
          persona, S12.18.6), `invalid` and `disabled`. The `id` it is given is on the element
          that takes the focus, so the app's guide follows it (S12.7.3). It keeps no state
          its caller can't set. What depends on the person is a prop that wins over its part
          of the page's: `readonly` over `Reading`, and `timezone` (a date's *today*) and
          `bitcoinUnit` (BTC or sats) over `Formats`, which the app sets at its root from the
          session. The format functions that depend on the person (a moment, a day, today,
          this year, bitcoin) keep no module state: a component takes them from
          `useFormats()`, bound to its part of the page's, and code outside a component is
          handed them by the component that builds it.
       3. **On its own**: a module in `kit/` imports only `kit/` and the vendored libraries,
          and a check fails on any other import. So the kit's tests run only when the kit
          changes (S17.10.1), while the app's tests, which draw the kit's controls, run on
          every change.
       4. **Its pages**: `kit/pages/` holds a page per component, its states side by side
          (empty, filled, many and long values, refused, off, read; dark and light), each
          instance with a line saying what it last reported, and beside them its keys, its
          states and its props, written for a reader without the code. The pages load the
          vendored libraries through an import map and carry the app's CSP in a `<meta>`
          tag. They are what the kit's browser tests drive (S17.5.13), and they are
          published: main's on the Pages site under `/kit/`, a pull request's as its run's
          artifact (`web/dev.sh kit-link PR`), linked at the end of its description. Each
          page has a letter and each of its demos an id, the letter and a number (D4), shown
          before the demo's title and the letter before the page's name: what a component is
          named by when people talk about it. `kit/pages/ids.js` lists each page's demos; a
          demo's number is its place in that list, so one added goes at the end and one
          removed leaves its place empty, and no id is given to another demo. An address
          naming an id (`#D4`) opens its page with the demo in view.
       5. **Copied code**: what the kit adapts from an open-source project keeps its license.
          `kit/NOTICE.md` names the project, the commit and what was taken into each file,
          with the license's text; each such file says so in its first line; the dependency
          register lists it (S17.2.1). It is never updated on its own: a later fix there is
          copied as a change of its own, read like any other.
       6. **The data grid** (S12.20) is `kit/grid/`. TanStack Table holds its columns (groups,
          order, widths, pinning, visibility, the sort) and, for rows held whole, merged cells
          and cell ranges; TanStack Virtual says which rows are in view and measures each as
          drawn: against the grid's own box where it fills a list page, against the page's
          scrolling part where it is as tall as its rows (S12.20.16), its header and foot held
          at its edges: by `position: sticky` in the grid's own box, by the grid itself in the
          page's (its box still scrolls sideways, so nothing can stick to the page's). What the grid draws and every key and pointer action are the kit's: one column
          template for the header and every row, the ARIA grid pattern with one cell in the tab
          order, kept in a ref the key handler reads so keys quicker than the drawing see where
          the last one left the keyboard. Its rows come from a source (`source.js`): held
          whole, grouped under header rows, or fetched a block at a time as they come into
          view, the blocks read last kept and the oldest let go, an answer to a request made
          before a new sort dropped. Its tools (S12.20.15) are laid out by `arrange.js`, which
          draws nothing, and drawn by `tools.js`; a row's actions (S12.20.19) are one column of
          them, made by `row-actions.js`, a `null` among them a place kept empty; the keyboard's place is a cell and a part of
          it, its tools before it negative and after it positive, the rows frozen above and at
          the foot rows of the keys like the others. Its ticked rows are ids, or all but ids
          for a list not all fetched (`selection.js`). Each row carries its key as `data-id`,
          its record's own id unless the screen keys its rows otherwise, so tests and anything
          else needing a specific row find it by the id the API gave rather than by its words;
          a total or a group's header carries none, and a gallery's card carries its key the
          same way. Its state (the sort, the columns'
          layout, the rows opened, ticked and selected) comes in as props and goes out through
          callbacks; where a caller passes none, the grid keeps its own. Both TanStack
          libraries read `process.env.NODE_ENV`, which a bundler would replace:
          `kit/grid/env.js`, imported before them, gives them `production`.
       7. **Popups over everything** (`float.js`): a field's popup (the calendar, the time
          picker, the tag box's list) and the tooltip are drawn in the browser's top layer
          (`popover="manual"`), so no box they sit in clips them: a grid's cell, a list that
          scrolls, a dialog. Each stays where it is among the page's elements, so the focus,
          the keys and every "is it inside?" check stay its field's; it is placed by script
          under its field, or above it where the window has no room below, and follows it as
          anything scrolls. The tooltip is shown again with each tip, which keeps it above a
          popup.
       8. **Several of a list** (`TagInput`, S12.18.12) adds what is typed in one of two modes,
          its caller's choice:
          1. **auto-add**: a name that is no item's becomes a new one as it is added (Enter, a
             comma, the field left), its key given by the caller;
          2. **confirmed-add**: only an item's exact name becomes a chip, case aside, and a name
             that is none's stays in the box, for the caller to refuse or make. The caller
             supplies a component for a slot at the bottom of the list, which the picker draws
             under the options while what is typed is no item's name, handing it what is
             typed and the names in it that are none's, in the order typed (a paste may leave
             several, at commas); what it makes for them goes on as chips with the items the
             box names, in that order: a record's tags put the **Private** switch and **New
             Tag** there (S12.18.12.1).

          The picker knows nothing of the records behind its chips: each item comes in as its
          key, name and uses, and how its chip looks (a tag's color and padlock, S2.6.1.5),
          and the keys chosen go out. Each mode has a demo of its own on the picker's kit page
          (S17.3.10.4), with the kit's tests of it.
       9. **The color picker button** (`ColorButton`): a button that shows either the palette
          icon or a small swatch of the color it holds, its caller's choice, and opens the one
          popup menu (S12.1.3) of the palette's colors (S12.8.1), each drawn as a swatch by
          its key, in a column, the one it holds marked. It holds and gives a key (`c3`),
          never a color, a key past the palette held as the color it folds onto
          (S12.8.1.3). A click on a swatch, or Enter on the one ↑ and ↓ have reached, sets
          the color and closes the menu; Escape, or a click or focus outside it, closes it
          unchanged. Each swatch is named for a screen reader by its color (*teal*), and the
          menu by what it colors (*Color for “work”*). A linked household's (S12.10.3.2),
          the household avatar's (S16.1.1) and a tag's (S2.6.1.5) colors are picked with it.
          Off (`disabled`), it opens nothing, its tooltip the caller's reason. It has its own
          page among the kit's pages (S17.3.10.4), with a demo of each look, of a key past the
          palette and of it off, and the kit's tests of it. The palette itself is the kit's
          (`palette.js`, its keys' names and the folding of a key, beside the theme's tokens),
          and a test holds that every theme in `tokens.css` sets the same keys, as many as
          the palette has, each with a text color that reads on it at 4.5:1 or better.
   11. **Messages**: a message's words (a refusal, an answer's detail, a check's mark, an
       alert's title and about, an Activity entry's sentence) are made only by the formatter
       from one table of codes to templates, one file for the server, Courier, the connector
       and the browser: `messages/messages.json` at the repository's root, which each of the
       three images is built with. A code two programs would say in different words takes
       Courier's or the connector's prefix (`courier.locked`, `connector.clock-skew`), which
       its call sites leave off; the server's codes take none, and a code said alike is one
       entry. The browser loads only the codes `web/ui/` names outright where `kit/words.js`
       makes their words (`text('code', …)`, `said('code')`, `parts('code', …)`, as
       `msg.text('code', …)` too, and `data-code="code"`): `web/ui/kit/messages.json`, made
       from the one file by `web/dev.sh codegen` and held to it by `web/check static`, so no
       first paint carries the server's templates (S17.3.4); a test refuses a call there whose
       code is built at runtime. The templates
       are agents' subset of ICU MessageFormat, and the formatters are agents' own, copied byte
       for byte from the `agents/` pin: `moolakata/messages.py` on the server
       (`moolakata/words.py` loads the table), `moolakata_courier/messages.py` and
       `moolakata_connector/messages.py` (their `texts.py`) and `kit/messages.js` in the
       browser (`kit/words.js`), a test holding each copy to its pin and to agents' cases. The
       project's own types, `{a, money}` (with the styles `whole`, `signed` and `signed-whole`),
       `{d, date}` (with `month`, *Oct 2026*, and `day`, *Oct 14*), `{l, list}`, entries each
       a code and its values (*2024 by +$5.00 and 2025 by −$7.00*, or with `semicolon`),
       `{s, duration}`, seconds in words by the largest unit that counts them at least twice
       (*45 seconds*, *90 minutes*, *2 hours*, *3 days*; with `typed`, as S12.13 types one:
       *1w 2d*), and `{p, percent}`, a fraction as a whole percent (*40%*), or at an ICU
       number skeleton's places (`::.#` at most one, *12.5%*; `::.00` exactly two, *12.50%*),
       rounded on the digits the reader sees, half to even unless the skeleton says
       `rounding-mode-half-up`, are written alike
       by both; a template writes each value in one type and style, in every case of a plural
       or select, and a table that does not is refused when it loads. A reason a message names
       (why a release could not be fetched, why a host is refused, why a price source failed)
       is a list of one entry, so its words are the
       table's too; words from elsewhere (a worker's, Courier's) are one value said as they
       came. An answer carries a list's entries each in its own pieces, so the
       screen draws each amount in it as one, and words a screen shows that name amounts (a
       tax issue, a headline, a Dashboard line) come the same way, as their code, values and
       pieces (`said`, S12.3.1). A field's message opens with its subject,
       the words that name the value, marked by the table's one tag, `<subject>` (*Value must
       be at most 10*); away from its field (a problem's detail, the info bar, a toast, a
       projection's headline) the field's label takes the subject's place, on the server
       (`errors.away_from`, the problem's `detail` and `parts`) and in the browser
       (`kit/amount.js`'s `awayFrom`), S12.15.4. Any other refusal is the action form (R3.11).
       1. **A call site names a code and its values**, never words: `refuse(field, code,
          **values)`, `FieldError(field, code, values)`, `Problem(status, code, values)` on the
          server, `text(code, values)` in the browser. A code names one problem, and one
          template; a code an interface names (`confirmation-needed`, `locked`, `filter-invalid`)
          keeps it, its cases a `select` over a value.
       2. **The words are made in one place on the server**: where a problem becomes its answer
          (`problem_body`). The answer carries the words (`detail`, each refusal's `message`)
          beside the code, its `values` and the words in pieces (`parts`, each value its own,
          an amount with its money style), so a reader of the API or MCP has sentences and the
          browser draws each amount as one (S12.3) without making the words again. Courier and
          the connector are one universe with the server: each makes its words from the one
          file with its own copy of agents' formatter, held to its pin and to the same wording
          rules, a Connection's state one `connection.` code both say it by, and
          its refusal carries its code, its words, their own code (`reason`, where one code of
          its protocol names several problems), the values and the pieces; the server says
          them as they came, with those values and pieces. A code an interface names (a
          link's, Courier's, the connector's) keeps it, its words made from the table by their
          own code (`errors.passed_on`). A linked server's own words are never said (S13.7.9):
          this server says its refusal in its own words, by its code.
       3. **A change of template engine** changes the table and the two formatters, nothing else.
       4. **Tests check a refusal by its code and values**, and words they show by the table's
          words for a code and its values; the words themselves are checked by the wording
          rules (R3.11, R3.15, R3.16) over the table and by one test that renders the whole
          table with both formatters, every plural category and select case among the samples,
          and gets the same words and pieces. The wording rules hold each refusal to its form:
          a field's, its subject then *must* or *is*, a missing value its one problem, a limit
          named, never what the value is over; any other, the action form, its head a thing and
          its state, no filler remedy; one statement, with no period and no label as a suffix.
          Each exception is listed with its reason. Activity's sentences and alerts' words are
          statements, held to R3.15 and R3.16 but not to a refusal's forms. A test holds that
          no call site passes words, that every code the server answers or the browser refuses
          with is in the table, that every code in the table is used, and that every kind of
          Activity entry the code records has its words (S10.8). A refusal on the page
          carries its code on its element (`data-code`, each code of a list of them, and
          `data-values`, one refusal's values), and a browser test reads them there, never a
          substring of its words that other refusals share (*is required*, *must be a date*).
          A screen builds no sentence of its own around a value (`${o.account}: counted with
          ${o.person}'s RMDs`): words around a value a person reads come from the table, made
          where the words are shown (the server's notes under a projection's chart, a screen's
          own label, toast or tooltip by `text` or `shown` in `kit/words.js`), so the value is
          written by its type, reaches the page as text and takes its styling from a tag; a
          test finds words joined to an interpolation in the screens and components and holds
          every one to none.
       5. **Text, never markup**: every piece goes to the page as text (Preact's own escaping),
          and a test holds that no HTML sink (`innerHTML =`, `outerHTML =`,
          `insertAdjacentHTML(`, `dangerouslySetInnerHTML`) appears in the browser app's code
          outside its vendored libraries.
       6. **A stored message keeps its code, its values and the words made when it was
          stored** (an alert's title, why a link's last exchange failed, why an email failed,
          an Activity entry's sentence (S10.8), docs/schema.md §11), and is read from its code
          and values while the table has the code and the values give every name its template
          takes, else by the words kept: a
          code the code no longer raises leaves the table, and its rows read as they did.
          Words from outside the table (a linked server's, Courier's, the connector's, a
          library's) are one value, kept as they came. An email's words are Courier's table's,
          each sentence a code named with the email's values (S19.7.3), its subject starting
          *MoolaKata · *.
       7. **A code's shape says its kind**, in the one file, after a program's prefix where it
          has one: a problem is `[<family>.]<subject>-<problem>`, its
          subject first, so dropping words from the left generalizes it
          (`bitcoin-address-invalid` is an `address-invalid`), and its problem a word from a
          listed vocabulary (`invalid`, `required`, `taken`, `unknown`…) or a phrase opened by
          one of a listed few (`not-`, `too-`, `no-`, `before-`, `is-`…): `name-too-long`,
          `account-not-529`, `date-before-acquired`. The request model's own checks are the one
          family of problems, `input.` (`input.value-not-whole`), one code for the kinds of
          check that are one problem to the reader. Any other message is
          `<family>.<subject>`, its family where it is shown: `activity.` an Activity entry's
          sentence, `alert.` an alert's title and about, `question.` and `answer.` a change's
          questions and their answers, `note.` a note beside a screen's figures, `headline.` a
          headline naming figures, `state.` a thing's state as a screen shows it (Courier's, a
          wallet's sync, a price source's), `notice.` a linked server's release notice and its
          window's inbox, `connection.` a Connection's state, `reason.` a cause another message
          names, `entry.` a value's words inside another message, `label.` a screen's own
          words around a value, and `title.` a heading's or a dialog's title naming one;
          `result.` what an action did, a screen's toast or a command of Courier's or the
          connector's as it prints it (*Courier locked: …*, *Unpaired: …*), and Courier's
          `mail.` (an email's sentences). Courier's and the connector's page text and command help (a
          page's headings, instructions, labels and buttons, a command's help and its prompts)
          are text in their code, outside the table: the table holds a text that code or a test
          tells apart as a result, a refusal, an error or a state, never pure text nothing
          reads that way. The link protocol's refusals span releases and keep their names
          (docs/link-protocol.md §7), as do the signed calls' refusals Courier's and the
          connector's protocols share with it (`bad-signature`, `not-paired`). A test holds
          every code of the file to its kind's shape. A stored message keeps the code it was
          stored with: a code renamed later reads its old rows by the words they kept (6).
