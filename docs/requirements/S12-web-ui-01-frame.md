# S12.1. Frame

1. **Frame**: drawn once around every signed-in screen, from one list of navigation entries;
   no screen draws or changes it.
   1. A **sidebar** pinned to the viewport: the household's avatar and name (a red **DEV**
      pill beside the name in dev mode) with the version number alone under it, the navigation with its count badges, and at its
      foot the signed-in user's
      tile with the **theme** button (crescent moon for dark, lightbulb for light, palette
      for the system's; a click moves to the next). The navigation has the household's money
      at the top and what keeps it running at its foot (Activity, Alerts, then Users and
      Groups and Settings for an admin, S12.2), with the space between them; when the window
      is too short for both, the space closes first and the navigation then scrolls. A round
      button on its edge collapses it to icons and opens it again; the browser remembers which.
      1. **Count badges**: an entry's badge counts what waits on the person to act on, never
         what is new since they looked, and shows only while there is any:
         1. **Transactions**: the transactions to categorize (S7.3.1) in the accounts the
            person may change, as the Dashboard's line counts them (S12.2.1); those of an
            account shared with them to read are another's to categorize;
         2. **Gifts**: the occasions inside their lead time with a receiver nothing is bought
            for yet (S7.7.3);
         3. **Taxes**: in the tax books the person may change, each filing past its due date,
            not filed and with no extension running, and each year whose realized gains
            changed after its federal return was filed (S8.15), as the Dashboard lists them;
            and, in a book whose year no federal return has closed yet, each of its Issues
            (S8.4) the person acts on that clears once they have: a possible wash sale left
            for the preparer (S3.8.5), a sale without a lot to match or with no cost basis, an
            option whose end isn't recorded, a sale of shares moved in without the day they
            were bought, their share of a joint return's carryover not typed (S8.17), and a
            person claimed on two books (S8.14.5). A sale counts once, however many of its
            lot, its basis and its day bought are missing: its gain is unknown until its cost
            is typed, and the return's figures wait on it. Once the year's federal return is
            filed, they stop counting;
         4. **Documents**: the person's documents in the inbox, kept with nothing yet (S9.3),
            as the Dashboard's line and the Documents list's Inbox count them; another's inbox
            never counts;
         5. **Alerts**: the open alerts the person hasn't dismissed (S12.11.4);
         6. **Users and Groups** (admins): the sign-up requests waiting (S10.1.4.2).

         Not counted, on purpose: what an alert already counts (an account's balance out of
         step, a connection that needs a sign-in, a pledge due) on any other entry, so nothing
         is counted twice; lots still held without a cost basis, which stay on the Dashboard
         (S12.2.1), since no return waits on them until they are sold and old lots moved in
         would keep the badge high; and Issues that only inform (an account left out of a
         book, Form 8615, a gift's carried-over basis). A write that moves a person's counts
         (a transaction categorized, a document uploaded, attached, detached or deleted, a
         filing saved, a change after filing settled, an alert dismissed) reaches the badges
         of every page they have open through the live stream (S12.6), without a reload; so
         does a count the clock alone moves (a filing falling due, an occasion entering its
         lead time), within the quarter of an hour the alerts are checked in (S12.11.2).
   2. The **help pane** on the right (S12.7), and a **toast** area for confirmations: each
      slides up from the bottom, stays a moment and slides back down, so it is noticed (no
      movement with reduced motion).
   3. Shared components: one popup menu (closes on choosing, Escape, or a click or focus
      outside; its items in sentence case, each with its icon (a check's box, a household's
      avatar) in one place before its words, so a menu's words line up; ↑ and ↓ going through
      them; **type down**: each letter, digit, punctuation mark or space typed adds to a prefix
      kept for the menu, and the highlight moves down from where it is to the first item whose
      words start with it, that prefix marked in the item, a closed submenu's items included
      (opening it); a prefix that matches none clears the mark, and an arrow or any other key
      starts the prefix afresh; a long menu as tall as ten items, never past the window, and
      scrolling, only the items in view drawn (S12.20.18); a submenu, marked ›, opens beside its item on a click, on the pointer resting on it
      or on →, and closes back to it on ← or Escape; a check, such as a column shown, stays open when pressed; a submenu
      may hold a small form, a field, radios and checks, the field taking the keys while it
      holds the focus; an item may carry an × that removes what it names; an item that can't
      be used now is shown off, its tooltip saying why), dialogs, styled tooltips that also show on keyboard focus and reach screen
      readers, and the **data grid** for the lists of records (S12.20). Every password field
      (a password, an API key, the SMTP or node password) carries an **eye** button at its
      right end that shows what was typed and hides it again (the eye struck through while
      shown), labeled for screen readers. A secret that isn't the person's own sign-in (a
      recovery phrase, an API key, a bank's password for the connector) is plain text drawn as
      discs (blurred past reading where a browser draws no discs) until the eye shows it, so a
      password manager neither offers to fill it nor fills the person's MoolaKata password
      into it; the person's own password (signing in, setting it, changing it, confirming who
      they are) stays a password field, for the manager. A segmented choice (None · Read ·
      Write) cross-fades from one button to the next, as do tabs and chips (Month · Quarter ·
      Year); a tab's background changes under the pointer as a button's does, its words never
      underlined. A list opens and closes with a short fade where the browser can, and at once
      where it can't. A **dialog** masks the content, not the guide: the sidebar and the page
      are dimmed and out of reach, for the pointer, the keyboard and screen readers, while the
      help pane beside it shows the dialog's guide and stays in reach, its links and terms
      working. A dialog opened over another, and the question over a dialog, darken the page
      once: only the top one's mask is drawn, and Escape or the browser's Back closes the top
      one alone. The dialog is centered over the content; its first field takes the focus as
      it is drawn (once what the dialog reads has come), unless the focus was moved
      meanwhile, into the guide or elsewhere in the dialog; Tab goes round its fields and then
      the guide's, Escape or a click on the dimmed content closes it (unless it holds changes
      not saved, S12.15.6), and focus returns to where it was.
   4. An orange **update** pill under the brand when the server was upgraded since the page
      loaded; a click reloads.
   5. **A page's head stays.** A screen's title, and everything under it down to and including
      its tabs (an account's name and balance, a portfolio's name and its buttons, Positions'
      figures and its Show chips), stays in place; only what is below the tabs scrolls. A
      screen without tabs keeps its title alone. A form on the page keeps its own heading and
      buttons in view while it scrolls (S12.15.9). A tall head folds once what is below it
      scrolls, where it would still scroll folded: a row of figures (Positions' four) becomes one line, each figure beside its
      label without the line under it, and unfolds at the top. How a page with a data grid
      scrolls is S12.20.16.
