# S7.8. Gifts

8. **Gifts.**
   1. **A gift** is for one or more people: a description, a **status** (*idea*, *planned*,
      *bought*, *given*, or *received* for a gift to the user, S7.8.3), its year (from 1900 to
      a hundred years on), its cost, where it was bought, a link (a web address, `http://` or
      `https://` and a host, up to 2,000 characters), notes, and documents (S9). A cost is
      linked to its transaction, which needs write on its account and is recorded in
      Activity, or typed. One purchase can be split across several gifts. A gift is made one
      of two ways:
      1. **within a plan**: for one or more of the plan's receivers, never anyone else, and
         its occasion is the plan's; the plan's givers see it (S7.8.5);
      2. **directly**: for any people, and any occasion or none (a birthday, a wedding
         anniversary, a holiday, or one named); only its maker sees it.

      A gift is in a plan only when someone puts it there: whoever makes a gift may make it
      within a plan they give in, and its maker may put a direct gift into such a plan, whose
      dialog says the plan's givers will see it. Only its maker takes a gift out of its plan,
      to none or to another they give in. The server never moves a gift.
   2. **Ideas**: an idea is a gift with the status *idea* and no year, direct (its maker's) or
      within a plan (for some of its receivers, seen by its givers). Choosing it for a year
      gives it that year and makes it *planned*; every other status has a year. A person's
      page lists every idea the reader can see for them.
   3. **Gifts received** are always direct, with the status *received*: its people are whom
      it came from, with an occasion and its year, a **thank-you sent** switch, which no other
      status has, and its **receivers**: the user who records it and any other local users
      who got it with them (a couple). All of its receivers see it and turn on the thank-you;
      only its recorder changes the rest.
   4. **History**: a person's page shows what was given to them over the years, from every
      plan and direct gift the reader can see, so it isn't given twice. A plan's page shows
      its spending per year against its budget, and each receiver's against theirs. A gift
      counts in its own year, the same for whoever reads it; linking its purchase offers that
      purchase's year. Per year: gift spending by person, everyone it was spent on with a
      row, and by occasion. Gift transactions are categorized *Gifts* in budgets (S7.2).
   5. **Who sees what**: a gift plan and the gifts in it are its givers', their makers among
      them only while they give in it; a direct gift is its maker's alone, and a received one
      its receivers'. **A
      receiver is never a giver**: a receiver's own user chosen as a giver is refused, and a
      giver group holding a receiver counts only its other members, which the Givers field
      says (*Family (not Mom, who receives)*). So no user ever sees a plan they receive in, or
      a gift for them before it is received, nor anything kept with it (a document, S9.6),
      however a group they are in is chosen. A plan may name **people on linked servers** who
      may read it, under their own heading in its dialog, never a receiver: a linked user
      whose person is one of its receivers is refused. It is sent to their server with its
      gifts as S11.5 says, a gift's documents only when **Include receipts** is on for
      them, and nothing of it reaches anyone else there.
   6. **A deleted person** leaves every plan's receivers. Gifts bought, given or received
      for them stay, still count in past spending, and show the person as *Lisa (deleted)*
      (R3.10). Ideas and planned gifts for that person alone are deleted with them, whoever's
      they are; one for others too loses only that person. A plan whose last receiver is
      deleted keeps its gifts and history, raises no more occasions, and shows under **Past
      plans**.
   7. **Gift-tax flag**: money a user gives one person in a year, across plans and direct
      gifts (the cash gifts they made, or that were paid from their own accounts, whether or
      not they still see them in a plan, never another giver's; and contributions to any of
      the user's 529s, a five-year election counted as S1.8.2 spreads it), above the annual
      exclusion is flagged for Form 709 (S8.11). It stays per person, whichever plans the
      gifts were in.
   8. **Activity** records every change to a plan, its givers and its gifts (made, changed,
      put into or taken out of a plan, deleted) with who did it, what it was and what it
      became, its amounts never named (R3.8). A plan's entries, its gifts' among them, are
      seen by its givers at the time it is read; a direct gift's entries are its maker's.
      Receivers never see any.
   9. **Cost from lines**: a gift's dialog offers **Cost from Lines…** when a receipt kept
      with the gift, or being attached by its draft, has lines that add up (S9.8.9.3);
      otherwise it is shown off, its tooltip saying why (*No receipt with lines is attached*,
      *The receipt's lines do not add up to its total*, *Every line is another gift's*).
      1. **Its dialog** lists the receipt's lines that are left: each line less what other
         gifts use of it. The person ticks the line or lines the gift is, and gives a
         quantity on a line of several of the same item (1 of a line of 3); a discount line
         goes with the line above it, in the same share.
      2. **The cost** is those lines' amounts, the quantity's share of a line (its amount
         times the quantity over the line's), and their share of the receipt's tax in
         proportion to the lines' amounts, rounded to the cent.
      3. **Done** puts the cost in the gift dialog's draft, and records which lines it used,
         and how many of each, with the gift; nothing is saved until that dialog's **Save**,
         and its **Discard** puts the cost back (S12.15.7). Another gift from the same
         document is offered only what is left, and a line a gift uses stays through a
         re-reading (S9.8.6). Deleting the gift frees its lines, and so does detaching the
         document from it: the gift's lines of that document go, left for other gifts and for a
         re-reading, and its cost stays as it was entered.
