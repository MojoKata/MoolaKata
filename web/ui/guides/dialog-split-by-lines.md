# Split by Lines

The receipt's lines, each with the category it goes to, and the parts they make. Nothing is saved
here: **Done** fills the transaction's parts, replacing any it had, and the transaction's **Save**
saves them; **Discard** leaves the transaction as it was.

## Category {#split-by-lines}

The category each line goes to. Each starts at the category a line of the same description went to
last time at this merchant, or else the transaction's own. A discount or coupon goes with the line
above it, and follows it when its category changes.

## Parts {#parts}

The lines of each category added up, in the order of their first line, each with its share of the
receipt's tax in proportion to its amount, rounded to the cent. A cent left over by rounding goes
to the largest part, so the parts add up to the transaction exactly. A purchase's parts are
spending; a refund's are money in.
