# S7.6. Budget alerts

6. **Budget alerts** come from a user's active budget only (S7.12), raised as alerts to each
   user whose active budget it is, its owner or one it is shared with (S12.11):
   1. **Cash before payday**, for each checking account in the budget with recurring payments
      out (S7.5): when its balance, less the recurring payments expected from it before its
      next expected money in (income landing there, or a regular transfer in), would fall
      below zero, an alert names the account (to a follower it isn't shared with too, as the
      budget names its accounts, S7.1.1) and the day (*John's Checking dips below zero on the
      26th, before the transfer from Joint on the 1st*). It resolves when the figures no
      longer say so. The balance is carried day by day: every payment the schedules expect
      before the money comes in is taken off on its day (a weekly one each week), payments out
      before money in on the same day; one due today, or a few days late but within its
      series' tolerance, is expected today, and one later still is *missed* and not expected,
      for payments and money in alike. Money in is looked for over the next 62 days; with
      none expected in them, the next 31 days count. An account already below zero raises the
      alert at once, naming today as the day it is short.
   2. Later ([F#572](https://github.com/MojoKata/MoolaKata/issues/572)): a category passing a threshold, a large transaction.
