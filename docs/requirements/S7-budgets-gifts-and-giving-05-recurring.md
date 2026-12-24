# S7.5. Recurring transactions

5. **Recurring** transactions (rent, subscriptions, salary) are detected from history and
   listed with their next expected date and amount. A missed or changed one is flagged.
   1. **A series** is three or more transactions in one account with the same payee (its
      reference numbers aside) and sign, at a weekly, two-weekly, twice-monthly, monthly,
      quarterly or yearly interval, give or take a few days, with amounts within half of
      the usual one; a yearly series is two such transactions about a year apart, their
      amounts within half of each other, since 15 months hold no third. They are found in the
      last 15 months, back to the same day 15 calendar months ago (the month's last day where
      it has no such day), each time the list is shown. A series
      has a **schedule on the calendar**, found from its history: a weekday every one or two
      weeks, or the days of the month it mostly falls on (*the 1st and the 15th*, *the 15th
      and the last day*) every month, quarter or year, a day past a short month's end falling
      on its last day. Its next expected date, and any after it, come from the schedule, so a
      salary on the 15th is expected on the 15th.
   2. **Missed**: the next one is more than a few days late. **Changed**: the last amount
      moved 5% or more from the usual, flagged only where the amounts are otherwise fixed
      (a subscription, rent), since a utility bill varies anyway.
   3. **An account not shared with the viewer** of a shared budget (S7.1.1) is two entries,
      by its name (S10.3.4): what its series of money in come to a month, and what its series
      of money out do, each series' usual amount at its interval, added up (a weekly one 52
      times a year, over 12), to the cent. An account with series only one way has only that
      entry. They have no payee, date, count or flag, and are listed after the series, by the
      account's name, money in first; the same in a linked copy (S11.3.1.2).
