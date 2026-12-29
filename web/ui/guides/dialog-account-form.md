# New Account: Details

The new account's details, which its type decides. A physical asset's items (real estate, a vehicle,
collectibles, precious metals) are added after making the account, each with its purchase date, cost
basis, notes and documents.

## Name

What it is called in your lists, such as _Individual brokerage_ or _Everyday checking_.

## Institution

The bank, broker or plan administrator.

## Last 4 {#mask}

The last four digits of the account number.

## Plan state {#plan-state}

A 529's sponsoring state, which may not be yours.

## Plan name {#plan-name}

my529, Bright Start, and so on.

## Beneficiary

Who a 529 is for: one of the household's people, or **Add a Person…**, which opens **Add Person**
over this dialog: the one it adds is chosen here.

## Opened {#opened-on}

The day it was opened: a Roth IRA rollover is possible 15 years on.

## State tax deduction a year {#state-deduction}

What you expect to deduct on your state return each year, typed.

## Extended public keys or addresses {#wallet-keys}

Bitcoin only; other coins come later. A self-custody wallet's public data only: an **xpub**,
**ypub** or **zpub** (exported from the wallet as its account's extended public key), an **output
descriptor** (`wpkh`, `tr`, a `wsh` multisig…), or bitcoin addresses, one a line. From a key,
this server derives the wallet's receive and change addresses itself.

> Never enter a seed phrase or a private key. The form clears anything that looks like one (12 or 24
> words, any one of them mistyped or not; a WIF or 64-hex private key; an xprv) at once, and
> this server never stores or logs it. A transaction id is 64 hex digits too, so it is cleared as a
> private key would be.

## Gap limit

How many unused addresses past the last used one are derived and watched on each chain. 20 suits
most wallets; raise it for one that skipped addresses.

## Keep it current by {#kept-by}

**Imports**: files and statements you import, or the connector fetches; statements are then
expected. Or **Manual**: typed by hand. Whether its positions are its holdings is told by its
trades, not by this.

## Lot method

Which lots a sale takes; FIFO, the oldest first, unless you choose otherwise. **Average cost** is
for funds and coins; a share in the account is sold oldest first. The method in force at a sale is
recorded with it.

## Opening balance

Optional. Without it, the first balance an imported file reports stands in.

## Opening balance date {#opening-date}

The day the opening balance applies to.

## Original principal

A loan's amount borrowed, from the closing disclosure or the loan agreement: more than $0. A HELOC's
may be $0, a line opened with nothing drawn: **Min** fills it in.

## Start date

The day the loan was made; the first payment is due a month later.

## Term (months) {#term-months}

In months: 360 for a 30-year mortgage, 60 for a five-year car loan.

## Interest rate

The note rate, not the APR, to three places as the note states it (6.875%). An adjustable rate's
resets, to four places, are typed when known.

## Interest method

Most mortgages amortize monthly. Most car loans charge simple interest daily.

## Scheduled payment

Principal and interest per payment. Blank: computed from the terms.

## Property tax escrow per payment {#escrow-tax}

A mortgage's property tax collected with each payment. Blank: none.

## Insurance escrow per payment {#escrow-insurance}

Homeowner's insurance collected with each payment. Blank: none.

## PMI per month {#pmi}

Mortgage insurance, until it can be dropped. Blank: none.

## Points paid {#points}

Points (discount points, origination points) paid at closing to lower the rate. Blank: none. Their
day and what they paid for are then asked.

## Points paid on {#points-paid-on}

The closing day: by the first payment at the latest.

## Points for {#points-for}

**Buying the home**: the points show in Taxes in the year paid, as on Form 1098. **A refinance**:
they are deducted over the loan, so Taxes shows each year's share, spread evenly over its payments,
and what is left in the year it is paid off.

## Secured by {#secured-by}

The property or vehicle the loan is secured by, from a physical-asset account. The Overview then
shows your equity in it and the loan-to-value.

## Home's original value {#original-value}

The appraisal or price when the loan was made. Left blank, the linked home's cost then stands in.
PMI can be dropped on request once the balance is 80% of it, and ends by itself at 78%.

## Draw period (months) {#draw-months}

A HELOC's months of drawing. While drawing, payments are interest only; after it, the balance is
repaid over the rest of the term.

## In budgets {#in-budgets}

How its payments count in budgets, at the bank account each comes from. **Split by the schedule**
puts each part of a payment in the category the loan names for it below: interest, escrow, PMI and
fees as spending, principal as saved. A new loan starts with the shipped ones under _Loan
payments_, so a plan line on _Loan payments_ counts the whole payment until one is changed. **The
whole payment** counts it all in one category; the parts' categories are kept for a return to the
split.

## Counts in {#budget-category}

The category the whole payment counts in. It cannot be left blank: **default** fills in _Loan
payments_.

## Interest {#interest-category}

The category a payment's interest counts in, _Loan payments › Interest_ to start with. It cannot be
left blank: **default** fills in that one.

## Escrow {#escrow-category}

The category a payment's escrow counts in, its property tax and insurance together: _Loan payments
› Escrow_ to start with, or _Housing › Property tax_ for a household that budgets them there. It
cannot be left blank: **default** fills in _Loan payments › Escrow_.

## PMI {#pmi-category}

The category a payment's private mortgage insurance counts in, _Loan payments › PMI_ to start
with. It cannot be left blank: **default** fills in that one.

## Fees {#fees-category}

The category a payment's fees count in, _Loan payments › Fees_ to start with. It cannot be left
blank: **default** fills in that one.

## Principal {#principal-category}

The savings category a payment's principal counts in as saved, an overpayment with it:
_Loan payments › Principal_ to start with, or a savings category of your own. Only a savings
category can hold it, and it cannot be left blank: **default** fills in _Loan payments ›
Principal_.

## New category…

At the end of the list: opens **New Category** over this dialog. The category it makes is chosen
here when you add it, and everyone sees it: the household has one tree of categories.
