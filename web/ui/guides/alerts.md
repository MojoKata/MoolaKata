# Alerts

What needs you. Activity records what happened; an alert asks you to do something about it.

![Alerts](shots/alerts.png)

## Open

One alert per cause: a failing price source raises one alert, not one per try. It stays open while
the cause lasts and **resolves by itself** when the cause clears. The arrow beside it goes where to
fix it. **Dismiss** hides it for you alone; it stays open for anyone else it is for. The badge on
Alerts counts the open ones you have not dismissed. An admin who owns
what failed, such as their own Connection, sees it once, as its owner.

What raises one, by whom it is for:

- **Admins**: a price source, the bitcoin explorer or node, email, or a linked server failing for
  longer than Settings › Alerts allows; a linked server whose data is refused, one that refuses
  what this server sent, one marked broken, one whose certificate changed, a first share
  waiting for its access key, and a linked copy whose worker's folder passes 2 GB; a release
  in Settings › Linked Servers that no linked copy is drawn by, to remove or keep; the bitcoin
  node showing a certificate other than the one trusted;
  the connector locked, not heard from for 15 minutes, reporting from a new address, or
  running another release than this server's;
  a Connection needing a sign-in or failing; Courier locked, its store not opening with
  its key or still locked five minutes after this server handed it, Courier not heard from
  for 15 minutes, or Courier running another release than this server's, each opening
  Settings › Courier, and Courier reaching its daily send cap of 200
  emails, which opens Settings › Email; a failed backup; the yearly check of the master
  key's recovery phrase, and its rotation once due; a break-glass code asked for on the host; and
  the document reader running without its file sandbox on a host that does not offer Landlock.
- **An account's owner**: their wallets' explorer or node failing; the next statement or import
  overdue; a balance that has disagreed with the institution's for a week (a loan's with the
  servicer's balance typed on its Overview); a Connection that keeps their accounts current
  needing a sign-in or failing; a wallet transaction the chain has dropped; an option past its
  expiry that was not settled, asking what happened; a holding still valued from an older
  statement while newer ones arrive; and a loan's rows an import left out for being dated before
  the loan starts. That alert has **Move Start**, which opens the loan's terms, and **Leave
  Them Out**, which lets the rows go and ends it at once; once the start is on or before them,
  **Add Them** goes to the loan's Overview, where they are added.
- **Everyone**: a request to share a private person they made (the admins see it too), an
  occasion within its lead time, an option expiring within a week, a pledge due, an active
  projection falling behind, and the budget's cash running short before payday.

## Resolved

Alerts whose cause cleared, kept for 90 days.

## Emails

Profile says how alerts reach you by email: each one as it opens, a daily summary, or none. They
never name an amount. Without email set up on the server, nothing is sent.
