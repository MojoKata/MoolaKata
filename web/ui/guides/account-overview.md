# Account: Overview

One account's balance over time and its details.

![An account's Overview](shots/account-overview.png)

A loan's schedule is computed from its terms, set in its Settings.

## Range

How far back the chart goes. **Show as table** lists every point.

## Details

The account's type, institution, how it is kept current and its tax treatment.

## Opening balance

The balance before the first transaction. When none was typed, it is worked out from the earliest
balance the institution reported, and marked **stand-in**: it stands in for history that was not
imported.

{{account-type overview}}

## Options · capital at risk {#capital-at-risk}

Its options' market value, and what they put at risk: the most each strategy can lose at expiry, and
each option on its own counted the same way, as a strategy of its shape: a long option its premium,
a short put its strike less its premium, a short call the account's shares cover as a covered
call, and an uncovered one *unlimited*. Allocation charts keep market value.

## Documents {#documents}

What is kept on the account itself, but its statements: a card's agreement, a letter from the bank,
a loan's closing disclosure, the note, a payoff letter. **Add Document** uploads files and keeps
them with the account, asking first whether they are receipts: a receipt is read for its date,
total and lines, any other file has its kind guessed. **Attach from the inbox** keeps a document
already uploaded; × detaches one, back to the inbox. Each is seen by whoever can read the account.
A loan's are kept while the loan is open, and from the day it is paid off (closed) for as long as
statements are kept (Settings › Storage). Statements come by an import or the connector, and are
listed on the **Documents** tab.
