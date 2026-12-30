# Account: Payoff

The payoff planner: what overpaying would do, against the schedule. It is worked out again as you
leave each field, from the loan's terms and the payments made so far; a field marked leaves it as it
was until it is corrected.

![A loan's Payoff](shots/account-payoff.png)

The planner needs the loan's terms, set in its Settings.

## The chart

The balance owed on the schedule (dashed), with your plan, and recast after the lump sums when you
ask for it.

## Paid Off

The payoff date with the plan, against the scheduled one. **Months saved**, **interest saved** and
**interest still to pay** follow from it; **total paid** counts everything paid from now on, escrow
and fees included. Until the plan has an overpayment there is nothing saved to show, and while a
field is marked nothing shows until it is corrected.

## Shorten or recast

After a lump sum the servicer can **recast** the loan: the balance is re-amortized over the rest of
the term, so the payment drops and the payoff date stays. Shortening keeps the payment and ends the
loan sooner, and saves more interest. The recast fee is taken off its interest saved.

## Investing instead

The same money invested on the days it would have been paid, at your expected return for the asset
class you choose, and its value at the plan's payoff date. A comparison, not advice: the return is
an assumption, the interest saved is certain.

## Assumed rates {#assumed-rates}

An adjustable rate's resets after today, as typed in the loan's terms: they are your assumption, not
known yet, and the payoff after the first is worked out from them.

## Extra each month

Added to principal with every payment. Blank: none.

## From {#monthly-from}

The first payment it goes with. Blank: the next one.

## Until {#monthly-until}

The last payment it goes with. Blank: until the loan is paid.

## Extra once a year

A bonus payment once a year, with the payment due in the month you choose. Blank: none.

## In {#yearly-month}

The month of the yearly extra.

## Lump sums

One-time payments toward principal, each with the first payment due on or after its date. One
missing its date or amount is left out while you fill it in; **Save Plan** refuses it until it has
both, or is removed.

## Biweekly payments

Half a payment every two weeks makes 26 half-payments, one extra payment a year: here, a twelfth of
the payment more each month.

## Round each payment up to {#round-to}

Each payment, escrow included, rounded up to the next multiple of this; the difference goes to
principal: 100 makes $2,154 into $2,200. Blank: none.

## Recast after the lump sums

Also works out the loan recast after each lump sum, beside it shortened: the term kept and the
payment lowered, instead of paying off sooner.

## Recast fee

What the servicer charges for each recast, often $250 to $500. Blank: none.

## Invest the extra in {#invest-class}

The asset class for the comparison; its expected return is yours, from Profile › Assumptions.

## Saved Plans

Plans kept for this loan. **Show** puts one back in the form. **Follow** makes it the plan you are
following: from that day, the loan's Overview shows whether what you have overpaid is ahead of it or
behind. On the plan followed it is **Stop Following**.

## Plan name

What the plan is called in the list.
