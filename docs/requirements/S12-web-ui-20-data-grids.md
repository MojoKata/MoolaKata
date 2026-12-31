# S12.20. Data grids

20. **Data grids.** The lists of records are one grid, the kit's (S17.3.10): Transactions,
    Activity, an account's Transactions and Holdings, a portfolio's Holdings, and each of
    Positions' tabs. The same keys, look and behavior hold on each; what differs is its
    columns and what its rows open to. Its decisions and the libraries weighed are on [#680](https://github.com/MojoKata/MoolaKata/issues/680).
    Every list in the app is on it ([#932](https://github.com/MojoKata/MoolaKata/issues/932)),
    with no header where it is a list of choices (S12.20.18). A small table of figures (a
    portfolio's returns by period, a payoff's comparison, a projection's answers) is a grid
    too, its columns resized and hidden as every list's are. A form of named values laid out
    in rows (Profile › Assumptions, Tax Tables, a projection's own figures, a gift plan's budget
    per receiver) stays a form (S12.18).
    1. **The whole list scrolls.** A long list (Transactions, Activity, an account's
       Transactions) is never cut into pages: its scrollbar covers every row, and only the
       rows in view, with a few around them, are fetched from the server, a block at a time
       (S13.8.5). A row not yet fetched shows *Loading…* in its first cell; a jump anywhere
       (the scrollbar dragged, Ctrl+End) fetches just what lands in view. A list the screen
       holds whole (Holdings, Positions' tabs) is read at once and scrolls the same way.
       1. **A result holds still.** What the list shows is one result of its query, read a
          block at a time through the cursor its first block gave (S13.8.5), so the rows in view
          never move. Once rows its query keeps arrive (an import, another person's save), or a
          block read later doesn't meet the one held beside it (a row changed or deleted
          meanwhile), the result is out of date: a reload tool (↻) shows at the grid's top in
          the warning tone, its tooltip *Your search result is out of date*. Pressing it reads
          the result afresh, from its top.
       2. **A sort, a filter or a grouping** is a new result, fetched from its top.
       3. **Rows that didn't load** say so in the grid with the server's reason and a **Try
          Again** button; nothing is asked again until it is pressed.
       4. **An empty list** says what is empty, in the screen's words (*No transactions in this
          account yet*), under the grid's header; the header stays, and so does the keyboard on
          it.
    2. **Rows and columns.** The header and every row share one set of column widths, so a
       column lines up all the way down. A row is one line, or two where its first holds a name
       and its second a detail (an instrument's name; a warning in its place, the name in its
       tooltip); a cell's longer text is cut with "…" and given whole in its tooltip. One
       column takes the width the others leave (a description, an instrument), never less than
       its least; the number columns fit their figures, a header's words ending where its
       figures end. A window too narrow for the columns scrolls the grid sideways rather than
       squeezing it. The header stays in view as the rows scroll, above everything the rows
       draw.
    3. **Sorting.** A click on a sortable column's header, or Enter on it, sorts by it: up
       first, then down, then not at all, its arrow showing which; another header's click
       sorts by that one alone. A list the server holds is sorted by the server. The sort is
       kept with the columns (S12.20.4).
    4. **Columns a person arranges.** Each column's header has a **⋮** menu, a tool at its end
       (S12.20.15) after its words, a number column's too, shown while the header is pointed at
       or holds the keyboard and also opened by Alt+↓ on it. Its items, each with an icon in the place Filter's box
       takes, so their words line up: for the column, Sort ascending and Sort descending, and
       **Move**, a submenu: Move left, Move right, a divider, Pin left, Pin right and Unpin, each
       shown off, its tooltip saying why, where it can't be done (the first of its neighbors,
       a column not pinned); after a divider, **Filter** and **Filters** (S12.20.17); then, after a divider, for the whole grid:
       1. **Reset**, a submenu: Columns, Filters (the filters in force, S12.20.17), Sorting, a
          divider, and All of these, each putting that part back as the screen sets it, and
          shown off, its tooltip saying so, where it is so already.
       2. **Columns**, a submenu: every column a person may show or hide, in the order drawn
          (those pinned to the start first, those pinned to the end last), each shown one
          checked. A check shows or hides its column and leaves the menu open. The last column
          shown can't be hidden: its check is shown off, its tooltip *A grid shows at least one
          column*; a column the screen always shows is listed shown off, *Always shown*. The
          grid's own columns (the tick box, the drag handle) and a column with no header (the
          row actions, S12.20.19) aren't listed.

       A column is resized by dragging the edge between its header
       and the next; the one that takes the spare width, once resized, takes the width given. A
       column is moved by dragging its header: a copy of the header follows the pointer just
       below the headers, so the line showing where it lands and the headers beside it stay in
       sight, and the column is faded where it was; or by Ctrl+Shift+← and → on its header; it
       moves within its group only. How a person has arranged a grid (its sort, and its
       columns' order, widths, those hidden and those pinned) is kept in their browser
       (S17.3.7), each grid's apart by its name, and is how it opens next time; a grid opened in
       a row's body is kept once for all such rows (every position's lots alike). The rows
       opened, ticked and selected are not kept. A list the server holds is fetched in its kept
       sort from its first block. **Reset State** on Profile forgets every grid's (S12.2.16).
    5. **Grouped headers.** Columns that belong together (a quarter's months and its total)
       sit under a header of their own above theirs, and move only among themselves.
    6. **Frozen columns and rows.** A column pinned to the start (an instrument, an account) or
       to the end (a year's total) stays at its edge as the others scroll under it, a line
       marking where. The keys go along a row as if nothing were pinned (←, →, and Tab while a
       cell is changed), the grid scrolling sideways to bring the cell reached into sight
       beside the pinned ones. A total row is frozen at the grid's foot (or above the rows,
       under the header), the rows scrolling past it; the keys reach it as any row, ↓ from the
       last row, ↑ from the first.
    7. **A row that opens.** Where a row has more to show (a position's lots, a strategy's
       legs), a ▸ at its first cell, or Enter on that cell, opens it to a body under it, as
       tall as what it holds; ▾ or Enter again closes it. The body is a grid of its own where
       it holds rows: a position's lots, read, with Acquired, Quantity, Held, Term and Cost
       Basis, one level deep. A row's actions are in its body (*Expires …*, **Expired,
       Assigned or Exercised…**, **Type a Mark…**), never in a column of buttons. The keyboard
       goes from an opened row to its body with ↓ and back with ↑, into a grid in it with
       Enter, and out with Escape.
    8. **Rows grouped.** Where a list is read in groups (a day's transactions), each group's
       rows follow a header row naming it and what it holds (*Dec 1, 2026 · 7 transactions ·
       −$1,617.88*). While any of a group's rows show, its header is kept at the top, under
       the grid's header, its foot going no lower than the foot of the group's last row: as
       that row leaves, it pushes the header up, and the two scroll off together. The keyboard crosses a group's header row, keeping its column.
    9. **Merged cells.** Where neighboring rows hold the same value in a column (a report's
       account), the value is shown once, in one cell as tall as those rows; its label stays
       under the grid's header while any of the cell shows. A summary row's label (an
       account's subtotal) runs across the columns before the figures. A merge stops at a
       frozen column's edge.
    10. **Rows ticked.** Where rows are acted on together, a tick box at each row's start
        ticks it, as does Space; Shift with a click or Space ticks the rows from the last one
        ticked. The header's box ticks every row of the list, the rows not yet fetched
        included, and shows when some are ticked; unticked, a row stays out of the list's
        whole. The count ticked is said beside the actions it enables.
    11. **Cells selected.** In a grid of figures (a report), cells are selected in a range by
        dragging across them or by Shift and the arrows, Ctrl+A selecting them all; the range
        is outlined, and a plain arrow clears it.
    12. **Rows put in order.** Where the order is the person's own (a plan's lines), a row is
        dragged by its handle (⋮⋮) at its start: a copy of it follows just below the pointer and
        a little to the right, so the line showing where it lands stays in sight, and the row
        is faded where it was; Alt+↑ and Alt+↓ move the row the
        keyboard is on, and at the list's first or last row leave it there, the page as it
        was (not scrolled a screenful, as the browser's own Alt+↑ and Alt+↓ would). Such a
        list is never sorted.
    13. **A cell edited in place.** A grid shows no field (no text box, no list to choose
        from) until a cell is changed: at rest a cell shows its value, a choice its words, its
        picker (S12.18.16) drawn only while the cell is changed. A **switch** is the one field
        live at rest: a yes or no that saves at once (a user's Active, a price source's Enabled,
        a transaction's Cleared) is its switch in the cell, turned by a click or Space (S12.18.17).
        A tick box only ticks rows (S12.20.10). Where a column can be
        changed in the grid (an amount, a mark, a category), Enter, F2 or a double click turns
        its cell into the field for its kind of value (S12.18), its text selected; a row's cell
        that may not change (a row shared to read, one reconciled) never opens, says so to a
        screen reader, and Tab passes it. Enter, or leaving the cell, keeps what was typed; Escape
        puts the cell back as it was. Tab, while a cell is changed, keeps it and changes the
        next cell that can be, along the row and on to the next row (Shift+Tab the one before);
        past the last, the change ends. A field's own keys come first: Enter in a tag box adds
        its tag. Changing a whole row at once is
        [F#918](https://github.com/MojoKata/MoolaKata/issues/918). A change is the draft's
        (S12.15): the grid shows **Save** and **Discard** for all its changes, a value refused
        at Save is marked at its cell with its reason as the cell's tooltip, and a grid read
        (S12.18.6) edits nothing.
    14. **The keyboard and screen readers.** A grid is the ARIA grid pattern: one cell in the
        tab order, its role, its rows' and columns' places and counts, its headers' sort, its
        rows' opened and ticked states said. A column's header is named by its words alone, so
        its tools are not said again with every cell of the column. A row's ▸ is the pointer's
        way to Enter and is not read: the row says it is open or closed. The keys:

        | Keys | Do |
        |---|---|
        | Arrows | Move the active cell; ↑ from the first row reaches a total frozen above, then the header; ↓ from the last, a total at the foot |
        | ←, → | Also through a cell's or a header's tools on the way (S12.20.15) |
        | Home, End | The row's first or last cell |
        | Ctrl+Home, Ctrl+End | The first row's first cell, or the last row's last |
        | Page Up, Page Down | A screenful up or down |
        | Enter | On a tool: press it. On a header: sort by it. On a row's first cell: open or close it. On a cell that can be changed: change it |
        | F2 | Change the cell |
        | Escape | Put a changed cell back; leave a grid in a row's body |
        | Tab, Shift+Tab | While a cell is changed: keep it and change the next or the one before; otherwise, leave the grid |
        | Space | On a tool: press it. Tick or untick the row; on the header, every row |
        | Alt+↓ | On a header: its menu |
        | Ctrl+Shift+←, → | On a header: move its column, the keyboard going with it |
        | Alt+↑, Alt+↓ | In a list put in order by hand: move the row |
        | Shift+arrows, Ctrl+A | In a grid of figures: grow the range; select all |
    15. **Tools.** Icon buttons sit in a grid's cells, its columns' headers, its groups' headers
        and its total rows, each at its place's start, at its end, or beside its content
        (after a column of words' text, before a column of figures; the grid keeps no room for
        it, the screen places them so figures still read down their column). Each has its
        glyph, its tooltip (a pressed one's name for a screen reader too), its look (the
        theme's tones, or a screen's own), and an order among those of its place, the column
        menu's ⋮ last at a header's end unless one asks to follow it. One may show only while
        its row (a header: the header) is pointed at or holds the keyboard, its room kept so
        nothing moves; one may be shown off, its tooltip saying why (S12.19.1). A passive one only
        shows: it is no button and the keys pass it, though its tooltip shows. ← and → go
        through a cell's tools on their way along the row; Enter or Space presses one; ↑ and ↓
        go on from cell to cell. A tool's press is its own: it sorts no header, opens no row
        and starts no change. A row's own buttons are its row actions (S12.20.19).
    16. **Pages and their grids.** A page's head stays (S12.1.5); below it, a page is one of
        two kinds, so every page scrolls the same way:
        1. **A list page** is one list: Transactions, Activity, an account's Transactions and
           Holdings, and Positions' Open, Strategies, Closed and Option Trades. Everything above
           its rows stays in place too (its search and filters, the count ticked and its
           actions, the reload tool), and its grid fills the rest of the window, its rows
           scrolling under its header and above its foot. A taller window shows more rows; the
           page itself never scrolls.
        2. **Any other page** (Gains, a portfolio, an account's Overview, a linked copy, Taxes,
           Gifts, Giving, Users and Groups) scrolls what is below its head as a whole. Each grid
           in it is as tall as its rows, with no scrollbar of its own: its header row stays at
           the top of what scrolls while its rows pass under it, and its foot (a total) at the
           bottom, until the grid itself scrolls past.
        3. **Both are drawn in view only.** On either kind, only the rows in view, with a few
           around them, are drawn (S12.20.1); a list of a hundred rows or of thousands scrolls
           alike. A grid in a row's body draws its few rows whole.
    17. **Filters.** A grid filters its own rows, by its columns. A screen's own search box or
        segmented buttons above it (Show, Year) are the screen's, and every one in force, the
        grid's filters with them, must hold of a row for it to show.
        1. **A column's Filter.** Each column's ⋮ menu has **Filter**, a submenu whose items
           are the column's kind's (below). Filter is checked while the column's filter is in
           force; unchecking it turns the filter off and keeps what its submenu holds, and
           checking it again puts that back. A column filtered shows a funnel mark beside its
           header's words, its tooltip the filter in words (*Amount: at least $100, either
           sign*). A filter is in force only once it is
           complete: a value typed that reads as its kind, both ends of a Between, a period, a
           value checked. One still being filled in (a radio chosen, its field still empty; a
           Between with one end; a value that doesn't read, marked) leaves every row as it was
           and Filter unchecked. Nothing given at all is a filter only when Filter's box itself
           is checked: it keeps the rows with no value in the column; with Negate, those with
           one. A filter of text
           typed takes hold after a short pause, or at once on Enter; Escape closes the menu
           and keeps it.
        2. **Text** (a payee, a memo, a name): a field; a divider; the radios Contains, Equals,
           Starts with and Ends with; a divider; **Exact case**, off at first, and Negate. Case
           and accents are ignored, *cafe* finding *Café*, unless Exact case is checked: then
           letters compare as written, case and accents.
        3. **Numbers** (an amount, a quantity, a price, a percent): a field, and a second,
           *and*, for Between; a divider; the radios Equals, At least, At most and Between,
           each including the value given; a divider; Negate (Not equal, Not between). The
           fields read what is typed as the column's kind does (S12.18). An amount's adds
           **Either sign** above Negate: its values compare by size, money in or out.
        4. **Dates**: the date field (S12.18), and a second for Between; a divider; the radios
           On, On or after, On or before and Between; a divider; the periods Today, Last 7
           days, Last 30 days, This month, Last month, This year and Last year, which need no
           field and stay relative, so a period saved moves with the day; a divider; Negate.
        5. **Choices** (an account, a category, a tag, a side, a term, a status): a check for
           each value the column can hold, not only those in the rows read, staying open as
           they are checked, typed down (S12.1.3); a divider; Negate
           (none of these). A category with subcategories is a check whose own submenu holds
           theirs, each a check; checking it checks them all, and unchecking one of them
           unchecks it. A column of several values a row
           (tags) keeps a row with any value checked, or, with **All of these** above Negate,
           only one with every one. A tag is a check of its own, by name, a private one
           showing its padlock as its chip does (S2.6.1.5), so a public and a private tag of
           one name are told apart.
        6. **Yes or no**: a check for Yes and for No, in the column's own words where it has
           them (Cleared, Not cleared), and **Not set** where it may be unset (a nullable
           boolean); no Negate.
        7. **Saved filters.** **Filters**, beside Filter, lists the filters saved for this grid,
           each with an × that removes it, and **Save…** at its foot, after a divider once any
           are saved. Save… asks for a name and keeps the column filters in force under it, in
           the browser with the grid's state (S12.20.4); a name already saved asks first to
           replace it. Choosing a saved filter puts its column filters in force in place of
           those there; its check, like Filter's, turns it off and on again, and it is checked
           while what is in force is just it, Save… then shown off. Reset › Filters and All of
           these clear the filters in force; the saved ones stay, until Reset State (S12.2.16).
        8. **Where rows are filtered.** A grid whose rows are read whole filters them in the
           browser; one read a block at a time (Transactions, Activity) sends its column
           filters to the server with its query (S13.8.5.3), a change starting a new result
           from its top (S12.20.1.2). Both match by the same rules, the kit's and the
           server's checked against each other on the same cases. A column of such a list that
           its server can't filter has no Filter.
    18. **Lists without a header.** The same grid draws a list with no header, of one column
        or several: a picker's options (S12.18.16), a long menu (S12.1.3), a list on a page.
        1. **Its role is where it is used**: in a picker a listbox of options under the
           combobox its field is, the chosen one selected ("option, 3 of 40"); in a menu a menu
           of items and checks; on a page a grid. Its keys follow the role: a listbox or a menu
           moves by row (↑, ↓, Home, End, type down), a grid by cell (S12.20.14).
        2. **Height**: in a picker or a menu, as tall as its rows up to ten, never past the
           window's room, then scrolling; on a page, as the page's rules have it (S12.20.16).
           Only the rows in view are drawn.
        3. **A list the server holds** is read a block at a time (S12.20.1); type down scans
           the rows held from the highlighted one, and asks the server for the next match
           only where it reaches a row not yet read (S13.8.5.4).
    19. **Row actions.** What a row's own buttons do to it (open it, S12.19.5; Remove, Pull Now,
        Resend Invitation) are its row actions, the same on every grid and every list of
        records (a list's rows: Users' requests, a person's relationships, a loan's saved plans
        and the payments it looks like, the ignored statement lines, alerts, a budget's moves
        and loose ends, Connections, access tokens, a tax book's issues, an import's gaps, an
        item's valuations, periods and documents, a record's documents):
        1. **Icon-only buttons**, each named by its tooltip in the words a button would show
           (*Pull Now*, *Edit Whole Foods…*, *Pause…*), its name for a screen reader too. The
           name ends in "…" exactly when pressing it opens a dialog or asks first (*Pause…*,
           *End Link…*, *Edit Whole Foods…*), and never otherwise (*Pull Now*, *Lock Now*,
           *Keep It*). An action that asks first still asks (*End this link?*), and one that
           opens a dialog still opens it. ▶ is *Resume*'s alone: a budget's *Make Active…* is a
           star, a user's *Activate* a check.
        2. **Shown off, never hidden,** while it cannot be done, its tooltip saying why
           (S12.19.1): its row's state (*Waiting for the other server to approve the link*,
           *Cannot be removed while in use by linked servers*) or a permission on its record
           (*Shared with you to read*). An action of a role the reader does not have is left out
           of every row (S12.19.1.2), and one that has nothing to act on in a row (an eye on a
           row that shows all it holds, S12.19.5.2; *Keep It* on a transaction still on the
           chain) is not drawn there; every other action keeps its place, so each lines up down
           the column.
        3. **In the last column**, as wide as the most actions a row has, never resized, hidden
           or listed in the Columns menu: it has no header (S12.20.4.2). In a list, at the
           row's end, in the same places on every row.
        4. **No other cell holds a button** (in a list, no other part of the row): a cell shows
           its value, with a switch (S12.20.13),
           a link to a page, a name that shows more of its row (S12.19.5.4), or a value that
           opens its own choices (a tag's color, a linked copy's *(missing)*, S11.7.3).
