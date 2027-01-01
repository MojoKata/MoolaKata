# Watchlist

Instruments you follow without holding them: stocks, ETFs, funds, coins and metals. Your
Watchlist is yours alone: nobody else sees it, and it never goes to a linked household.

![Watchlist](shots/watchlist.png)

## Symbol

The ticker to add, such as `AAPL`, `VTSAX` or `BRK.B`: one to five letters or digits, starting
with a letter, and a class letter after a dot or a dash. A symbol this server already knows is
that instrument; a new one is a fund when it is five letters ending in X, a stock otherwise.

## Coin

On, the symbol is a coin's (`BTC`, `ETH`), as a coin and a listed share may share a ticker.

## Add

Adds the symbol to the end of the list. Its closes and its quote are fetched at once from the
price sources an admin enabled, a year of closes back for its year's change. A symbol already on
the list, or one with no price of its own (cash, a money-market fund), is refused.

## Price

Through the day, the latest quote: stocks and ETFs from CBOE's delayed quotes while the US market
is open (weekdays, 9:30 to 4:00 PM Eastern) and once after it closes, coins from Coinbase at
any hour, every 2 hours by default (Settings › Prices). A quote is never kept: once the day's
close is fetched, the close shows instead. On a day the market never opens, such as a holiday, a
stock's quote stays at its last trade before it. A fund's NAV, a symbol only Tiingo serves, or one with
no source that quotes shows its last close. The Watchlist is the one place quotes are used:
holdings, net worth and charts are valued at daily closes.

## Day

The price against the last close before its day, in percent.

## 1Y

The price against the close a year back, in percent. Blank until a year of closes is fetched.

## 30 Days

The last 30 days' closes, ending at the quote when there is one: green when it ends at or above
where it starts, red below.

## Source

Where the price came from, and when: a quote's delay and time (*15 minutes delayed · Nov 18, 2:45
PM*), or a close's day. **stale** marks a quote older than the quote interval and its delay,
counted in the market's open hours for a stock, so a weekend or a holiday never makes one stale,
nor do the hours after an early close; and a close past its own limit, two trading days for a
stock.

## Remove

The × at a row's end takes its symbol off your Watchlist, after asking.
