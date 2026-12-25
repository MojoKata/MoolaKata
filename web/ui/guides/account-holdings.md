# Account: Holdings

What the account holds, worked out from its trades and lots.

![An account's Holdings](shots/account-holdings.png)

Holdings come from the broker's file, or from trades added here: **Add Trade** records a buy or
sale of shares or coins, or an option trade, in this account, its kind chosen in the dialog, which
opens on the kind the account holds. **▸** at a holding, or Enter on its symbol, opens its lots:
the day each was acquired, how many, how long held, the term, and the cost basis.

A sale without a lot, or a position the imported history does not explain, is counted as a thing to
check.

## Day

The change on the price's own day against the close or typed price before it, the day named in its
tooltip: on a weekend, Friday's. A holding valued from a statement or its last trade shows a dash,
having no price from the day before to compare; cash and a money-market fund show 0.00%.

## View

**👁** at a holding's end opens it: its price, Day, value, cost basis and gain; its price over two
years, your buys ▲ and sells ▼ in this account marked, each mark's tooltip its day, quantity,
price and account; and its lots.

## Price

The latest daily close, delayed. Hover it for its source and date: a close from a price source, the broker's
statement value, a price the account's owner typed, or their last trade when nothing else is known.

## Stale

A price past its age: a close, or a last trade standing in for one, more than two trading days
old, a price typed over 90 days ago, or a statement value whose next statement is overdue. Import the newer statement, or type a price.

## No price source knows it

The last daily refresh asked every price source that serves the holding's kind, and none knew its
symbol: it is valued from a statement, a typed price or its last trade. Check the symbol on its
trades; a fund a source does not list may need another source in Settings › Prices.

## Cost Basis

What you paid for what you still hold, fees included. A sale's gain or loss is its proceeds less the
cost basis of the lots it sold.

## Lots

A click on a holding lists its lots: each purchase, with its date, quantity and basis. A lot held
more than a year is **long term**, which taxes treat differently.

## Basis missing

A lot whose cost is not known yet, such as shares transferred in. Add it from the transaction.

## Stand-in

A lot made from the broker's position, where the imported history does not explain what is held. Its
basis is missing until you add the earlier history or the basis.
