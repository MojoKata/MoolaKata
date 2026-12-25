# Account: Settings

The account's name, how it is kept current, and its lot method.

![An account's Settings](shots/account-settings.png)

## Name

What the account is called in your lists.

## Institution

The bank, broker or plan administrator: a label, not a connection.

## Last 4 {#mask}

The last four digits of the account number, to tell accounts apart.

## Lot method

Which lots a sale takes: **FIFO** the oldest first (the default), **LIFO** the newest, **HIFO** the
most expensive, **specific identification** the ones you pick, or **average cost** (for funds
and coins; a share in the account is sold oldest first). The method in force at a sale is
recorded with it.

## Opening balance

A balance before the first transaction, with its date. Leave it empty to work it out from the
earliest balance the institution reported.

## Opening balance date {#opening-date}

The day the opening balance applies to.

## Closed on

The day the account closed; empty while it is open. A closed account counts in your figures up
to that day, budgets and returns included, and stays for history and taxes, marked closed. It
closed on or after its latest transaction: an earlier day is refused, and once it is closed,
anything that would move money later is refused too: a transaction, an imported row, a
donation, a loan payment, a 529 contribution, an option settled or a corporate action. A
wallet's **Check Now** leaves out what came after and says how many. To remove one made by
mistake, delete it instead.

## Count in net worth

Whether your totals include it.

## Delete Account

Deletes it with its transactions, only by its owner. Deleting is for an account made by
mistake: its transactions leave every past figure too, budgets, returns and taxes. To keep its
history, close it instead. The click asks again first.

## Count in my totals

On an account shared with you: whether your net worth includes it. Off by default: a shared
account counts only if you say so, so a spouse's accounts count once.

{{account-type settings}}

## Method {#kept-by}

How the account is kept current: by imports (files and statements alike), or by hand. It sets only
whether statements are expected. Files are OFX, QFX or CSV, imported from the Transactions tab; a
CSV's columns are asked once per institution and remembered.

## Sync using MoolaKata Connector {#sync-using-moolakata-connector}

The connector fetches this account from its institution with one of your connections and
imports what it fetches as an upload would; the sign-in stays yours. Only the account's owner
turns it on; an account shared with write cannot be. **Save** keeps the choice with the rest of the
settings. Each post shows in Activity as by the connector and the connection.

## Connection

One of your own sign-ins kept by the connector (Profile › Connections), or **New Connection…**
to start one here.

## Institution account

Which of the connection's accounts at the institution this account is, by name and last four
digits, from what the driver found on its first run; typed until then.

## Statements expected {#statements-expected}

How often the institution issues statements: monthly, quarterly, yearly or none. Left as the type,
it follows the account's type: monthly for banking, cards, brokerage, crypto exchanges, IRAs, HSAs
and loans; quarterly for 401(k)s, 403(b)s, 457(b)s, 529s and donor-advised funds; none for `cash`
accounts and other accounts kept by hand, watched wallets and physical assets. A statement is overdue once
its period has passed and a grace after it (15 days monthly, 30 quarterly, 60 yearly): an alert
names the one missing, and clears when it arrives, read or kept. Once three statements or imports
have arrived, MoolaKata proposes the interval they arrive at when it differs; dismissed, it is not
proposed again once the settings are saved.

## Withdrawals allowed a month {#withdrawals-a-month}

A savings or money-market account's limit on transfers out, the bank's; empty for none. A budget's
**Where the Money Is** sums the moves back to checking into one transfer a month and warns before it
would go past the limit.
