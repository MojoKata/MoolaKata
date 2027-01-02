# Settings: Prices

Where daily closes come from. Prices are free and daily; only the Watchlist's are quoted through
the day.

![Settings: Prices](shots/settings-prices.png)

## Price Sources

The sources added, in the order they were added, each with the classes it serves. For each class
the first enabled source in the order is used, and the next one when it fails. Every price shows
its source and date.

Until a source is added, prices are off: holdings are valued from the brokers' files and the last
trade.

## Courier's state {#no-courier}

Every source that calls out is fetched by Courier, which this server asks for its
prices. **no Courier**: none is paired; **unconfirmed**: one is paired and an admin has not
confirmed it yet. Either way no source Courier fetches is asked, and no key can be set, until
one is confirmed in Settings › Courier. Typed prices go on as ever.

## Symbols No Source Knows {#unknown-symbols}

Held or watched symbols that every enabled source serving their kind was asked for at the last
daily refresh, and none knew: a typing mistake, or a fund the sources do not list. Each leaves the
list once a source gives it a price, or once nobody holds or watches it. Only symbols in accounts
you can see, on your own Watchlist, and the benchmarks, are named; the rest are counted, as
*in unshared accounts*: accounts not shared with you.

## Add Source

Every source this release ships. A source added comes last in the order for each class it serves, and
first for a class no other source serves. One that needs a key cannot be enabled until its key is
set.

## Enabled {#enabled}

Whether the source is used.

## Key

A source's key is sealed in your browser for Courier, which fetches the source's prices
and sends the key to that source's host alone. This server stores only the sealed box until Courier
takes it, and never shows the key again: **set**, with when, by whom and the host it is sealed
for; **waiting** until Courier takes it, within a minute while Courier answers; **refused** when
Courier could not open it (sealed for another Courier), found it not in a key's shape (8 to 200
characters, with no spaces), or holds one sealed after it: set it again. A Courier paired again
holds no key: each is set again. Removing a source has Courier forget its key.

## Last Run

When the source was last used, and its last error.

## Daily refresh at

When the daily refresh runs, in the time zone the field names, after the US market close. 6:00 PM
Eastern by default.

## Watchlist quotes every

How often the instruments on Watchlists are quoted through the day, by the enabled sources that
need no key: stocks and ETFs while the US market is open and once after it closes, coins at any
hour. A duration such as `2h`, `45 minutes` or `1 hour 30 minutes`, in steps of 15 minutes,
from `15m` to `1d`; `2h` by default. Nothing else is quoted: holdings and charts stay on daily closes.

## Refresh Prices

Runs the daily refresh now.

{{part prices-tiingo}} {{part prices-coinbase}} {{part prices-manual}}
