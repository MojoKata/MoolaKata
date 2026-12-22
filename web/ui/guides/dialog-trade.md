# Add Trade

A buy or sale of shares or coins. An open position's **Close…** starts it on that holding, in its
account, selling all it holds (buying back all of a short one).

## Kind {#kind}

**Stock / ETF** for shares of a stock, an ETF or a fund; **Option** for a contract; **Crypto** for
coins. Each kind keeps what you typed in it while you look at another; **Record** records the one
shown. The kind is chosen here, whatever Positions shows: **Add Trade** on Positions opens on
**Option**, and an account's own on the kind it holds (**Crypto** for a crypto exchange or a
wallet, **Stock / ETF** for any other).

## Account

The account the trade was made in: for a stock, ETF or fund, an investing account that holds
securities; for coins, a crypto exchange or a wallet.

## Symbol

The stock, fund or coin traded, such as `VTI` or `BTC`.

## Action {#side}

**Buy** or **Sell**.

## Quantity

How many shares or units. Bitcoin is typed in your unit (Profile › Bitcoin in): BTC to 8
places, or whole sats; it is kept to the sat either way.

## Price

Per share or unit. Once it and the quantity are typed, the dialog shows the cash paid or
received, fees included.

## Fees

Commission and fees, 0 for none: a trade starts at 0, and left blank they're refused. They come
off the cash, and so out of the gain.

## Date

The trade date. Type it as `10/12/2026`, `10/12` (this year), `oct 12`, `today`, `yesterday` or
`tomorrow`, or press ↓ for the calendar.

## Lots

A sale lists the lots held on its date: when each was bought, how many are held, their cost, and
whether a sale that day is long or short term. Type how many to take from each to pick them
(specific identification): the sale takes those, and what isn't picked goes by the account's lot
method, named under the lots: FIFO, LIFO or HIFO; first in when the account uses specific
identification, or average cost for a listed share. Leave them empty and the account's lot method
chooses. A lot a wash sale split is shown whole, and a pick takes from both parts. A fund's or
coin's shares in an account that uses average cost are one pool: there are no lots to pick.

## Take {#take}

How many shares of that lot the sale takes; no more than the lot holds. Bitcoin is typed in your
unit (Profile › Bitcoin in): BTC to 8 places, or whole sats.
