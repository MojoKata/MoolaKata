# S12.3. Privacy mode

3. **Privacy mode**: a button in the header (an eye) blurs every amount on the page until
   clicked again, for using the app with someone looking over your shoulder. The browser
   remembers it.
   1. **Every amount**: a figure in a sentence is blurred as one in a table, whether the
      browser wrote the sentence or the server did: the server sends a line that names an
      amount (an alert, a Dashboard line, a tax issue, a refusal) as its words with a place for
      each amount and the amounts as data, never as text it formatted, and the browser draws
      each amount in the person's formats.
   2. **Dropdowns**: a dropdown's options can't blur part of themselves, so while privacy mode
      is on, options that name an amount (a move's categories with what each has left, a
      donation's lots with their basis, a filing's transactions) show their names alone, and
      the chosen option's amount stands beside the dropdown, blurred. Off, the options read
      with their amounts.
