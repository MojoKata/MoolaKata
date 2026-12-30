# Transaction

A change that moves the realized gains of a year whose return is filed asks first, naming the
year: **Change it anyway** makes it, and the return may need amending. The tax book lists the change
in its Issues until an amended return is added or someone says none is needed. While an amended
federal return is being prepared, the year is open and nothing is asked.

## Account

The account it belongs to.

## Date

As the institution wrote it. Type it as `10/12/2026`, `10/12` (this year), `oct 12`, `today`, `yesterday` or `tomorrow`, or press ↓ for the calendar. In a closed account, it is on or before the day the account closed: a later one is refused.

## Kind

What it is: money in or out, a transfer, interest, a fee; or for an investing account a buy, a sale,
a dividend, shares moved in or out, coins received as income (staking, rewards: their quantity and
the day's price, no cash), or foreign tax a fund paid.

A **Reinvested dividend** is the dividend and the shares it bought, typed once: it records both,
the dividend coming in and the buy going out, so do not type the dividend separately. A sweep's
is recorded as interest; a money market fund's is a dividend, as any fund's is. Changing it
changes its dividend, and deleting either deletes both.

Each kind has its own fields: a trade its quantity, price and fees; shares moved in their lots
and basis; money in its contribution year and source. Switching the kind clears what the new one
does not have.

## Symbol

The instrument traded, such as `VTI`.

## Quantity

How many shares or units. Bitcoin is typed in your unit (Profile › Bitcoin in): BTC to 8
places, or whole sats; it is kept to the sat either way. An option's contracts move whole, and
no more move out than the account holds of them, long, at the end of that day.

## Price

Per share or unit.

## Amount

The cash effect on the account: − for money out (a buy), + for money in (a sale), after fees.
For a reinvested dividend: what it bought, as money out; its dividend comes in beside it, so the
cash nets to none. For coins received as income: no cash moves, so 0; the coins are income at the day's price, and
that value is their basis. For foreign tax: what the fund paid abroad, as money out (1099-DIV box
7). Typed from the cents, as a cash register takes it: `4250` is $42.50, and `-` makes it money out.

## Fees

Commission and fees, 0 for none: a trade starts at 0, and left blank they are refused.

## Lots

A sale lists the lots held on its date: when each was bought, how many are held, their cost, and
whether a sale that day is long or short term. Type how many to take from each to pick them
(specific identification): the sale takes those, and what is not picked goes by the account's lot
method, named under the lots: FIFO, LIFO or HIFO; first in when the account uses specific
identification, or average cost for a listed share. Leave them empty and the account's lot method
chooses. A lot a wash sale split is shown whole, and a pick takes from both parts. A fund's or
coin's shares in an account that uses average cost are one pool: there are no lots to pick.

## Take {#take}

How many shares of that lot the sale takes; no more than the lot holds. Bitcoin is typed in
your unit (Profile › Bitcoin in): BTC to 8 places, or whole sats.

## Lots, as bought {#transfer-lots}

For shares moved in from another broker: each lot as it was bought, its day, how many and what it
cost, adding up to the shares moved in, so a sale's term and gain are counted from the day bought.
None typed, they arrive as one lot whose day bought is missing: its term shows as unknown, and the
tax book lists it until you add it. A lot without its cost is marked **basis missing** until you
add it, and the dialog says so while one is blank. Shares moved between two of your own accounts
are offered as a pair instead, and carry their lots with them.

## Payee

Who was paid, or who paid you.

## Category

Where the money went, for budgets and taxes. **Make Rule** opens **New Rule** over this dialog,
to file this payee the same way from now on, from what you import; this transaction stays as it
is.

## New category…

At the end of the list: opens **New Category** over this dialog. The category it makes
is chosen here when you add it, and everyone sees it: the household has one tree of categories.

## Split {#split}

One transaction across several categories; the parts must add up to its amount.

## Split by Lines… {#split-by-lines}

Splits the transaction by the lines of its document: each line gets a category, and the lines of a
category make one part, with their share of the receipt's tax. It is offered when a document
attached to the transaction has lines that add up to its total, and that total is the
transaction's amount; otherwise its tooltip says what is missing.

## Contribution year

For a retirement account: the tax year a contribution counts for. One made before the April deadline
may be for the year before.

## Contributed by {#contribution-source}

You, your employer (a match), a rollover, or a Roth conversion. A transfer matched from another
retirement account says it by itself.

## Deductible {#deductible}

For your own contribution to a traditional IRA: whether you deduct it on your return. **Not
deductible** contributions make your Form 8606 basis, so a later Roth conversion is taxed only on
the rest (the tax book's Retirement panel works it out). Until you choose, it is **Not decided**,
and a conversion that year waits for it. Deducted only in part? Split it: each part is marked.
Whether you can deduct it depends on your income and a workplace plan; your preparer decides.

## Memo

A note.

## Tags

A private tag is yours alone, its padlock saying so; a public one is the household's, seen by
everyone who can see the transaction and set by anyone who can change it. Each shows in its
color, set on **Transactions › Tags**. Type and the tags holding what you typed are listed, the
most used first; ↓ and ↑ move to one, and Enter or a comma adds it, or the tag whose name is
what you typed. Only a tag's whole name adds it: part of one stays in the box. A name no tag
has: **New Tag** at the list's foot makes it, private while **Private** is on, public when you
turn it off; until then the name is refused when you save. Backspace in the empty box takes off
the last; ← from the box, or a click on a tag, moves along the tags, and Backspace or Delete
takes the one there off. On a transaction shared with you to read, nothing is added and only
your own private tags come off.

## Reimbursable

Spending someone pays back: an employer's expense, a roommate's half. It keeps its category, for taxes
and reports, and budgets do not count it while it is awaited. It is listed under **Reimbursements** on
Budgets, where a deposit that may pay it back is offered to pair; the paired part of the deposit
is not income. A split transaction is marked whole or part by part, never both.

## Reimbursable amount

All of it unless you type less. Lower it to what was paid back, or turn **Reimbursable** off, and the
rest counts as spending again, in the month it was spent.

## Owed by

Who pays it back, as you want to see it: _Acme Corp_, _Sam_.

## Leave Out {#leave-out}

Each budget counting this transaction, and what it counts as there. **Leave Out** is that budget's
own, for a one-off such as a car bought outright: it then counts nowhere in that budget, and
Activity records it. The category is the transaction's, the same in every budget: changing it changes every budget that
counts it.

## Receipts

The documents attached to it, its receipts most often; each opens its file. **Attach Document…**
picks one or more you have uploaded and attaches them here when you save. Whoever can read this
account can see its documents.

## Attach Document… {#attach-document}

Lists the documents you have uploaded on **Documents**, the inbox first; **All** lists every one.
**Kind** starts on Receipt; choose another kind, or Any kind, to attach a statement, a contract or
any other document. Those you tick are attached to this transaction when you save; ✕ leaves one
where it was. Upload a new one on Documents first.
