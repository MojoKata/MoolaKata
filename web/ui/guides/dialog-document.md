# Document

The document, its fields, and what it is attached to. A photo opens full size; a PDF opens in the
browser's own viewer.

When a receipt was uploaded, this server read it: its date, total, tax and merchant fill the
empty fields, marked _read from the receipt_ with how sure the reader was. Check them; anything you type
stays yours and is never replaced. **Read Again** reads it once more.

A document whose file is pruned keeps its record: its amounts, dates and links, and the text read
from it; with no file, it has no **Read Again**. One being read on the server fills in its fields
when it is done, and they can be typed meanwhile; one that could not be read is typed by hand.

A PDF is read page by page: a page with text in it directly, a scanned page by OCR, so an emailed
letter with a scanned document behind it is read whole.

A transaction of the document's amount within five days of its date is offered to attach it to; one
that has not arrived is attached from the transaction when it does. A document without a date and
amount is attached from the transaction itself.

## Kind {#document-kind}

What the document is: Receipt, Statement, Contract, Correspondence, Appraisal, Certificate,
Photo, Tax form or Other. Only a receipt is read for its date, total and lines and offered a
transaction to attach to; made a receipt, it is read. Made another kind, it keeps what was read
and typed. The kind decides what a share to a linked server sends of it: a receipt with
**Include receipts**, any other with **Include documents**.

## Filed {#document-filed}

Kept on its own: out of the inbox and its count, listed under **Filed**. A filed document is seen
by you and those you share it with; attached to something, it stays filed.

## Share {#share}

Shares the document itself with users, groups (**Everyone** among them) or people on a linked
server, as any item is shared. Only its owner shares it. Shared with a linked server's people,
it crosses file and all.

## The text and the scan disagree

A total read from a PDF's text is checked against the picture of that page. When they differ (a
scanner's own text can misread a digit), both readings are shown and no transaction is offered
until you confirm the amount: **Use** one of them, or type it, and save. It is then yours, as a
typed amount is.

## Keep

Keeps the file for ever, whatever its retention: for a warranty, or a medical bill an HSA may repay
later. Its tooltip says how long the file is kept otherwise, and what sets it.

A file is kept for as long as what it is attached to needs it, then the period its category sets
(**Keep documents for**, Settings › Storage; a subcategory without one takes its parent's). The
date is counted from when what it is attached to ended: a transaction's date, a lot's last sale, a
gift's occasion; over everything it is kept with, the latest end and the longest period win.
Where several share the longest period, the tooltip names the one that ends latest, then the first
category by name; while some are still open, the first open one by category name. A transfer, an
uncategorized transaction or a category with no period keeps it for ever, as does being attached
to nothing. A statement is kept for the statements' period after its own last day;
a loan's other documents (a closing disclosure) are kept while the loan is open, then the
statements' period from the day it is paid off. The category that sets the date is named only when
it is shared with you, else _Kept for something not shared with you_.

A warning shows by Keep only while it applies: _Expires Dec 2026_ within 90 days of the date, and
_Expired, prunable_ once it has passed, when an admin may prune the file in Settings › Storage. A
pruned file's record keeps its amounts, dates and links.

## Date {#document-date}

The date on the document: the transaction it belongs to is looked for within five days of it.

## Amount {#document-amount}

The total paid. A transaction up to 25% larger still matches, for a tip added after the document was
printed.

## Tax {#document-tax}

The tax the document shows. It is the document's own, never a line: with the lines it adds up to the
amount, and a split by lines or a gift's cost from lines spreads it over them in proportion.

## Payee {#document-payee}

Who was paid, as the document says, renamed by your payee rules or, when none renames it, as a payee
of your own accounts' transactions that has its words: _Blue Bottle Coffee #042_ is read as _Blue
Bottle Coffee Hayes Valley_ when that is how your transactions name it.

## Notes {#document-notes}

Anything worth keeping with it.

## Tags {#document-tags}

Labels for finding documents later, such as _medical_ or _warranty_: the same tags transactions
take. A private tag is yours alone, its padlock saying so; a public one is seen by everyone who
can see the document, and set by anyone who can change it. Type and the tags holding what you
typed are listed; Enter or a comma adds the one you move to, or the tag whose name is what you
typed. A name no tag has: **New Tag** makes it, private while **Private** is on. On a
document shared with you to read, nothing is added and only your own private tags come off.

## Attached To {#attached-to}

The transactions it supports, and what else it is kept with. Until it is attached to something, it
waits in the inbox. **Attach** takes the best match among
your transactions with the same amount near its date; the buttons beside it are the next two.
**Detach** returns it to the inbox when nothing else links to it. Both happen when you save.
What it is kept with that is not shared with you is only counted: _Also kept with 2 things not
shared with you_, never named.

## Text read from the receipt

Everything the reader found, which the Documents screen searches.

## Delete

Only its owner, and only once nothing links to it, including what is not shared with them.

## Lines {#lines}

What the document lists, line by line: what it is, how many, the price of one where it is printed,
and the amount. A discount or a coupon is a line with a negative amount. Lines read from the receipt
are marked _read_ until you change them; a changed or added line is yours, and reading the document
again keeps it. Double-click a cell, or press Enter on it, to change it; **Add Line** adds one, and
**Remove** takes one away, except while a split part or a gift uses it (its tooltip says which).
Lines are saved with the rest of the document.

A line the reader could not make sense of is left out, and is still in the text read from the
document.

## The lines do not add up to the total

The lines and the tax should add up to the amount. While they do not (a line misread, one missing),
the document says so, with the lines' sum, the tax and the amount, until the lines are corrected.
Only lines that add up can split a transaction or make a gift's cost.
