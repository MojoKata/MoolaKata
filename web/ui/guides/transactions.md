# Transactions

Every account's transactions together, newest first.

![Transactions](shots/transactions.png)

## Search {#search}

Finds a payee or memo containing what you type.

## Filter {#filter}

Each column's **⋮** has **Filter**: what to keep, by that column. Text matches as it contains,
equals, starts or ends with what you type, ignoring case and accents (`cafe` finds Café) unless
you check **Exact case**; an amount equals, is at least, at most or between what you type,
**Either sign** comparing its size in or out (`25` finds −$30.00 and +$40.00 at least); a date
is on, after, before or between, or in a period (*Last 30 days*, *This month*) that moves with
the day; an account, a category or a tag is one of those you check, a category with its
subcategories. **Negate** keeps the rest. Nothing given keeps the rows with no value: a
Category filter with nothing checked keeps the **uncategorized**, to sort. Filter's box turns it
off and on again, keeping what you gave; a column filtered shows a funnel by its name, which
says the filter. The search above the list holds as well: a row must match both.

## Filters {#filters}

Beside Filter, **Filters** keeps the filters you set under a name, in this browser, to put back
whole; **Reset › Filters** clears them all.

## Tags

Each in its color. A private tag is yours alone, and shows a padlock; a public one is the
household's, seen with the transaction by everyone who can see it. In the column's Filter a private
tag shows its padlock too, apart from a public one of its name. The **Tags** tab lists them.

## Rules

The **Rules** tab holds your categorization rules: what a payee looks like, and the category,
payee and tags to set. They run on what you import, and on the uncategorized when you choose. A
transaction's own dialog offers **Make Rule** from it.

## Import

OFX, QFX or CSV into one of your accounts.

## Add

Types a transaction by hand.

## Categorize

Tick rows with their boxes (the box in the header ticks every row of the list, those not shown
yet too), then **Categorize…** and choose the category. One row's category changes in its cell:
Enter or a double click opens the list; **Save** keeps what you changed, **Discard** puts it
back.

## Document

A clip where documents are attached; its tooltip counts them. On a row you may change, the dim
clip attaches one you have uploaded.

## Attach… {#attach-document}

Attaches documents you have uploaded on **Documents** to the rows ticked, those you may change.
Documents are not uploaded here: upload them on Documents, where they wait in the inbox. The list
starts on the **Inbox**; **All** lists every document, since one can go on many things, such as an
invoice paid in parts. **Kind** starts on Receipt; choose another kind, or Any kind, for any other
document. Search finds one by its text, payee or amount. Tick the documents and
**Attach**; Activity says how many transactions they went on.

## Out of date

The orange ↻ at the list's end: transactions this list would show arrived after you started
reading it, or some changed since. The rows you are reading stay where they are; ↻ reads the
list afresh, from its top. A filter changed does that too.
