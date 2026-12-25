# Add Trade

## Kind {#kind}

**Stock / ETF** for shares of a stock, an ETF or a fund; **Option** for a contract; **Crypto** for
coins. Each kind keeps what you typed in it while you look at another; **Save** records the one
shown. The kind is chosen here, whatever Positions shows: **Add Trade** on Positions opens on
**Option**, and an account's own on the kind it holds (**Crypto** for a crypto exchange or a
wallet, **Stock / ETF** for any other).

## Trade {#action}

**Buy to open** a long call or put; **sell to open** writes one, a short position: a negative lot
whose credit is its basis, realized at close or expiry; **buy to close** and **sell to close** end them. Expiry, assignment and exercise are
recorded on their own. An open option's **Close…** starts the dialog on that contract itself,
an adjusted one with its own root too, so its underlying, strike and expiry are not asked, and
with the trade that closes it: buy to close a short one, sell to close a long one.

A contract is held one way at a time: a buy to open while the account is short it, or a sell to
open while it is long, is refused, naming the close to record instead. So is a trade dated before
another trade to open that it would leave opening against it.

## Account

The investing account it is in.

## Date

The trade date.

## Underlying

The stock or fund the contract is on: MSFT.

## Call or put {#right}

A call is the right to buy at the strike; a put, the right to sell.

## Strike

The price per share the contract is for: 480.

## Expiry

The last day it can be exercised.

## Contracts

How many: each covers 100 shares. A whole number; a close takes no more than the account holds
on its side at the end of the trade's day.

## Premium

The price per share, as quoted: a contract costs 100 times it. Once it and the contracts are
typed, the dialog shows the cash paid or received, fees included.

## Fees and commission {#fees}

What the broker charged. They come off the cash, and so out of the gain. The dialog starts at
$0.65, and **default** under the field puts that back; type 0 for none. Left blank, they are refused.
