# S12.18. Typed inputs

18. **Typed inputs.** Each kind of value is typed in an input of its own, the same on every
    screen, so what it takes, when it is checked and how it is shown never vary (R3.11):
    1. **The kinds**, each with the characters it takes and the form it is checked against:
       an **amount** (digits and one `.`, at most two places), a **quantity** or ratio (digits
       and one `.`), a **percent** (digits, one `.`, and `%` at its end), a **count** (digits),
       a **duration** (digits, `w`, `d`, `h`, `m` and spaces, read as S12.13 says), a **date**
       (S12.18.10), a **time of day** (S12.18.11), a **web address** (no spaces; `http://` or
       `https://`, then a host) and **text** (anything). An amount, quantity or count takes a
       `-` where the field takes a negative.
    2. **A key or a paste outside the kind's characters is not taken**, and the field is
       marked with what it takes (*Digits and . only*). A paste, or text put in whole (by
       autofill or dictation), is cleaned first: a dollar sign, spaces and non-breaking spaces
       are dropped, commas where they group thousands, a typographic minus becomes `-`, and an
       amount in parentheses becomes negative where the field takes one. Anything else left
       refuses the whole of it, never a part.
    3. **Checked when the field is left, and at Save**: its form, its bounds, and a bound
       another field sets (*At most* under *At least*). A value that fails is marked: a red
       border, and a tooltip saying why, which a screen reader reads with the field. Any
       change to the field clears its mark; it is checked again when next left. Save marks
       every field that fails and goes on, so each refusal shows under its field (S12.15.4).
    4. **Without a Save** (a filter, a preview), Enter or leaving the field is when its value
       is taken: one not yet checked, or marked, is left out, and what is shown stays as it
       was until the value passes.
    5. **What is shown and what is stored** are the input's own: an amount is shown grouped at
       its two places (`1,234.50`) and stored as an exact decimal (S12.12), a quantity is shown
       grouped, a percent is shown with its `%` and stored as the number, a duration reads back
       as typed (S12.13), a date is shown as `Oct 12, 2026` and stored as `YYYY-MM-DD`, and a
       time of day is shown as `5:30 PM` and stored as `HH:MM`.
    6. **Read**: every input has a read persona, drawn where the person may only read (a
       record shared with them to read, a form they don't own), never as a control that is
       off:
       1. **Its kind decides how it reads**: an amount as `$1,234.50`, a quantity or count
          grouped, a percent with its `%`, a date as `Oct 12, 2026`, a choice as the chosen
          option's words, a yes or no as a check or a dash in the switch's place, a long text
          with its lines; a blank as `—`, or as *None* where a blank means none (an amount
          whose placeholder, *None*, says so to one who edits it: a projection's contribution).
       2. **A link where it leads somewhere**: a web address opens in a new tab, and a
          reference to a record with a page of its own (an account, a budget, a portfolio, a
          projection) links to that page when the person can see the record. One they can't
          see reads *Not shared with you*, never its id.
       3. **The edit footprint**: the read value sits in the control's own box, unframed, at
          its height and width, with a list's chevron space kept, so a form drawn read and
          drawn to edit don't move. It is reached by Tab, so the guide follows it (S12.7.3),
          and named by its label. A form that flips from read to edit fades its frames in
          over 150 ms (none with reduced motion), its Edit focuses the first field, and Save
          or Cancel takes the focus back to Edit.
       4. **One switch per form**: a dialog or a screen's form reads as a whole, and a control
          may read on its own. The form's own actions (add a part, remove a row, Save) are
          shown off, saying why (S12.19.1), and it closes with Close.
       5. **Only what the row doesn't say**: a dialog that reads leaves out a field with
          nothing in it (a blank, a switch that is off) and, opened from a record's row, the
          fields that row shows. Opened from elsewhere (a link, a tour), it keeps every field
          that has a value.
    7. **The server checks every value again**, whatever the browser did (S13.8).
    8. **Numbers as they are typed** (amounts and quantities; a count, a year or a code is not
       grouped): the digits sit at the field's right end and the commas that group them appear
       as they are typed, so the number grows to the left. After each change the caret keeps
       its place among the digits (as many digits to its right as before), and Backspace just
       after a comma takes the digit before it.
       1. **An amount in dollars is typed from its cents**, as a cash register takes it: each
          digit comes in at the right, so `1` reads `0.01`, `12` reads `0.12` and `123` reads
          `1.23`. A `.` is passed over, and Backspace takes the last digit off.
       2. **A quantity, and bitcoin, are typed as written**: a `.` starts the fraction, and
          leaving the field pads the fraction to the places its kind has, where it has a fixed
          number. A field with fixed places takes no digit past them as it is typed: the key is
          refused and the field marked (*Value must have at most 2 places*).
       3. A paste is read as a whole value (S12.18.2), whichever way the field is typed:
          `$1,234.5` pasted into an amount is `1,234.50`. A `-` changes the sign where the field
          takes a negative.
    9. **Units**: an amount in dollars shows `$` before its digits, inside the field; a quantity
       shows its unit after them (`shares`, `days`, `%`, or `BTC` or `sats`, as the user chose
       in Profile, S1.6.4). A unit is neither typed nor stored: a click on it puts the caret in
       the field, and a `%` typed into a percent is taken and dropped.
    10. **Dates**: at rest a date reads `Oct 12, 2026`. In the field it can be typed as
        `10/12/2026`, `10/12/26`, `10/12` (this year), `oct 12`, `Oct 12, 2026`, `today`,
        `tomorrow` or `yesterday`;
        leaving the field shows it as `Oct 12, 2026` again, and anything else is marked
        (S12.18.3, *Date must be a date, such as 10/12/2026*).
        1. **The calendar**: a button at the field's right end, or ↓ (with Alt or without),
           opens a month of days below it, on the field's date or today. In it, the arrows
           move a day or a week, Page Up and Page Down a month, Home and End to the week's
           first and last day; Enter or a click picks the day, Escape closes it, and either
           way the focus goes back to the field. The grid is always six weeks, so it keeps
           its size from month to month.
        2. **Bounds**: a day before or after the field's bounds is shown off in the calendar,
           and a typed one is refused in the bound's words (*Date must be on or after Jan 1, 2020*).
    11. **Times of day**: at rest a time reads `5:30 PM`. It can be typed as `5:30 pm`,
        `5:30p`, `530p`, `5p`, `17:30`, `noon` or `midnight`; without am or pm a time is read
        on the 24-hour clock (`5:30` is morning). Anything else is marked (*Type a time, such
        as 5:30 PM.*).
        1. **The picker**: a clock button at the field's right end, or ↓, opens the times of
           day below it by the quarter hour: a row an hour, under **AM** and **PM** headings,
           each row the hour (`7:00`, bold), `:15`, `:30` (bold) and `:45`, a dot between,
           lined up on their colons. It shows 7 AM to 6 PM, stretched to take in the field's
           time; a chevron at its top left shows three hours earlier until midnight is in it,
           one at its bottom left three hours later until 11 PM is, in a margin of their own
           that stays when they go, so the times never move and the scroll bar has the right. It is as tall as 7 AM to
           6 PM, and scrolls, to the hours just shown, once more are. While the page is open,
           it opens again showing the hours it last showed. The field's time is marked (a time
           between quarters marks the quarter before it, outlined) and has the focus: ← → move a quarter, ↑ ↓ an hour, Page Up and Page Down
           three hours, Home and End to the hour's :00 and :45, showing more hours as they go
           past those shown; Enter or a click picks, Escape closes, and the focus goes back to
           the field.
    12. **Several of a list** (a record's tags, a gift's people): each chosen item is a chip
        with its own ×, and after them a box to type in; a tag's chip, here and in the list,
        is drawn in its color, with a padlock when it is private (S2.6.1.5). Typing lists
        those whose name holds what was typed anywhere, case aside (tags most used first,
        people by name), with none highlighted until ↓ or ↑ reaches one; Enter, or a comma,
        adds the one highlighted, or the one whose name is what was typed, and the list stays
        open for the next. Only an exact name becomes a chip: what was typed in part stays in
        the box, never taken for the first it matches. Backspace in the empty box takes off the
        last chip; a paste of names separated by commas adds each that is one. A click on a chip, or ← at
        the start of the box, takes the focus to the chips: the arrows move along them, Home
        and End to the first and back to the box, and Backspace or Delete takes the chip off.
        What was typed becomes a chip when the field is left, not when a chip takes the
        focus, if it is one's name. Two names that differ only in case are one, and the
        spelling chosen first is kept; an item already chosen is not added again.
        1. **New items**: a name that is none's stays in the box as typed, and is refused at
           Save. Where the list may grow (a record's tags, never a filter), the list then
           ends in a bar with **New Tag** on its right, which makes a tag of each name the box
           holds (a paste may leave several, at commas: each trimmed, a blank left out, one
           that is a tag's name already that tag), each a chip, made with the record when it is
           saved; until then the box's text is refused as *Not a
           tag yet: New Tag makes it*. For a transaction's tags, a document's and a rule's, the
           bar's left has a **Private** switch, on to start, saying which the new tag is
           (S2.6.1). Where
           the list can't grow (people, who are added on their own page), the text is refused
           as *No match*.
        2. **Many chips**: the field grows a row at a time to three rows of chips, and then
           scrolls. A field kept to one line (a filter) scrolls sideways instead, showing its
           end (the box to type in) at rest, and a count over its left edge (‹ 3) says how
           many chips are out of sight there; a click on it goes back to the first, and a
           screen reader reads it as *3 before*.
    13. **The focus and the keys stay with the field**: a click on anything in or under it (its ×, a word
        under it, a list's option, a calendar's day, a picker's time, a chevron) leaves the
        focus in the field, never on the page. In anything typed into, Home and End go to the
        start and end of the line as drawn (with Shift, selecting to it; with Ctrl or Cmd, in a
        box of several lines, to its start and end), on a Mac too, where a browser would
        otherwise scroll the page; an open list's Home and End stay its own.
    14. **Small counts are stepped**: a whole number with bounds a hundred or so apart (months
        lived with a dependent, a loan's term and draw period, a wallet's gap limit, the days
        of backups kept, the years documents and statements are kept, lockout failures, a
        password's least length, the largest document, a projection's ages and years) has, at
        its right end, a chevron up and one down that step it by one, as ↑ and ↓ do (Page Up and
        Page Down by ten), each off at its bound; a blank steps from its least. A wider one
        steps further: the largest import by 5 MB (1 to 100). A step lands on a multiple of it
        (37 ↑ by 5 is 40). It is still typed, and checked, as a count is.
    15. **A note** is formatted text, kept as a document of the parts it may hold and never as
        markup (a table of them, `web/ui/kit/note-spec.json`, is the editor's schema and what
        the server checks a saved note against):
        1. **What it holds**: paragraphs and line breaks, headings of three levels (**Heading
           1** to **3**, kept as the note's own levels 1 to 3), bulleted and numbered lists
           (three deep at most), quotes, **Pre-formatted** blocks (text kept as typed, in a
           fixed-width font, with no other formatting), and on its words bold, italic,
           underline, strikethrough, a one-color highlight, **Monospace** and links. A pasted
           image, file or table's frame is left out (a table's cells come in as paragraphs,
           #57 for images), as is anything else not named here.
        2. **The toolbar** above the text: a list of the block's kind (*Paragraph · Heading 1 ·
           Heading 2 · Heading 3 · Pre-formatted · Quote*), the marks, Link, the two lists,
           Outdent and Indent. A button is on while the selection carries what it does, and
           off, saying why, where it can't apply (a mark in pre-formatted text). The toolbar is
           one Tab stop: ← → move along it, Alt+F10 reaches it from the text and Escape goes
           back. Each button's tooltip names its keys: Ctrl/Cmd+B, I, U, Ctrl/Cmd+Shift+X
           (strike), H (highlight), M (monospace), Ctrl/Cmd+Alt+0 (paragraph) and 1, 2, 3 (the
           headings), Ctrl/Cmd+Z and Shift+Z. The editor draws the headings as h1 to h3. `- ` or `* ` at a paragraph's start makes a bulleted list and `1. ` a
           numbered one, Backspace straight after putting the text back; nothing else typed
           turns into formatting. In a list Tab indents and Shift+Tab outdents, and Tab doesn't
           leave the note; elsewhere it goes on to the next field.
        3. **Links** go to an http or https address, or to a page of MoolaKata. Ctrl/Cmd+K or
           Link opens a popover under the selection with the **Address** (×) and **Apply**,
           and **Remove** for a link already there; an address pasted over words links them,
           pasted alone or typed and followed by a space it becomes a link of itself. With the
           caret in a link, a popover names where it goes, with **open · edit · remove**;
           Ctrl/Cmd+Enter or Ctrl/Cmd+click opens it, a plain click places the caret. An
           address of this server's own pages is kept as the page alone (`accounts/Acct_…`),
           so it opens on whichever server shows the note: a linked household's window opens
           it under its own address, and draws it as its text, grayed, saying *Not shared with
           you*, where that page isn't shown there. Other addresses of this server (its files,
           its API), other schemes and an address with a password in it are refused at the
           address.
        4. **Read**, a note is drawn from its document without the editor, which loads the
           first time a note is edited. The screen says which heading levels it gives a note:
           from h2, three of them, unless it says otherwise (h4 to h6 in a card, say); a level
           past those it gives is drawn as the last; a heading copied from a note read keeps
           the note's level when pasted. An
           address opens in a new tab, its address its tooltip; a page opens in place, its
           tooltip naming it (*Accounts › Everyday Checking*).
        5. **Its own look**: a note is the person's writing, not MoolaKata's, and is drawn in a
           look of its own, set apart from the screen round it (read, a sheet of a paper-like
           tone), by heading level the same written or read. None of the app's styles reach
           inside it; it follows the theme's light and dark, and nothing else of the app's.
        6. **Limits**: 20,000 characters (a count shows from 16,000), lists three deep, a link
           of 2,000 characters, and the document kept at 256 KB. Past them the note is marked
           when it is left and at Save, as any field is (R3.11). A note with no text is no
           note (null). Beside it the server keeps the note's plain text, for search, exports
           and summaries.
    16. **Choices**: one value chosen from a list (a category, an account, a kind, a time zone)
        is the kit's picker, never the browser's own list: a field showing the chosen
        option's words, which opens its options as a list without a header (S12.20.18) below
        it, or above where the window has more room there.
        1. **Keys**: closed, ↓, Alt+↓, Enter or Space opens it, and a click. Open, ↑ and ↓
           move the highlight, Home and End go to the ends, and type down (S12.1.3) moves it to
           what is typed; Enter or a click chooses; Escape, Tab or a click outside leaves it as
           it was. The focus stays in the field.
        2. **Groups**: options in groups (a category's subcategories, each by its name) sit
           under their group, every group open as the list opens; ← closes one and → opens it
           again; type down passes through a closed group, opening it. The field shows a chosen
           subcategory by its path.
        3. **Its words** are what type down matches: an option leads with the words a person
           looks for (a time zone its city, `Chicago — America`).
        4. **Amounts** in an option read as every amount does, blurred while privacy mode is
           on (S12.3.2).
        5. **A long list the server holds** (a filing's payment among every transaction) is
           read a block at a time, as any such list (S12.20.18.3).
        6. **Blank**: a picker that may be left blank offers it first, in the words a blank
           means there (*None*, *Choose…*, a default's own words, S12.18.4).
    17. **Yes or no**: a value that is yes or no is a **switch**, in a form, a dialog or a grid's
        cell (S12.20.13), never a check box. A **check box** only chooses: rows of a list to act
        on together (S12.20.10), several items of a list (a user's groups, a budget's
        accounts), or the rows of a review to bring in or keep. A menu's item that is on or off
        carries a check mark, as menus do (S12.1.3).
