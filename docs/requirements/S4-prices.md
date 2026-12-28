# S4. Prices

1. **What prices must be**: **free** for a household to use, and **daily**. An end-of-day
   close is enough, and a delay of hours is fine: MoolaKata is not a trading app, and holdings,
   net worth and charts are valued at daily closes alone. The one exception is the Watchlist
   (S12.2.12), whose instruments are quoted through the day (S4.4.1). A source that needs a
   paid plan can be added (S4.2), but none is required.
2. **Price sources are providers in MoolaKata Courier, behind one interface.** Each is one
   module in Courier's `providers/` that registers itself, so adding a source is adding a
   module there; the server decides what is priced and when, and asks Courier (S19.7.1).
   1. **What a source declares**: its name, the instrument classes it serves, the hosts it
      reaches, whether it needs an **API key** (and where to get a free one), its rate limits,
      and the terms it was written against, with the date. The server knows each source by
      the same declaration, kept beside Courier's provider and held to it by a test; a source
      that makes no call (typed prices, dev mode's stub) is the server's alone.
   2. **What it does**: the latest close of some symbols, or a symbol's daily closes over a
      range of dates, each answered in Courier's one plain shape (symbol, class, price, time
      and source, S19.7.1), or an answer that it does not list the symbol. A source that quotes
      through the day with no key declares its delay and answers a quote, its price and the
      moment it traded (S4.4.1).
      A symbol is checked by the daily refresh (S4.4), with whichever sources the server has:
      a held or watched instrument with no stored close that every enabled source serving its
      class was asked for, and either didn't list or knew no close of, is recorded as one no
      price source knows. Its holding, its position and its Watchlist row say *No price source
      knows VTIX*, and Settings › Prices lists it. Its first close clears it, as does a refresh
      that finds it no longer held or watched, or has no source to ask; a source that fails leaves it as it was. An option's ticker
      and a metal's proxy are MoolaKata's own and never recorded.
   3. **Settings › Prices** lists the sources added, in the order they were added, each with
      its classes, whether it is enabled, its key (a key, as the source gives it: 8 to 200
      characters with no spaces, is sealed in the browser for Courier, which checks that shape
      again when it opens it and keeps it bound to the source's host, S19.6: *set*, with when,
      by whom and the one host it is sealed for; *waiting* until Courier takes it; *refused*
      when Courier could not open it, found it not in a key's shape or holds a newer one), its
      order of preference per class, its last run and its last error, and
      below them **Symbols No Source Knows**
      (S4.2.2): each symbol priced for an account the admin can see (what it holds, an open
      option's underlying or deliverable parts, a spot metal's spot) or as a benchmark, its
      class and since when, and how many more there are, counted and never named (R1.6). A
      symbol on the admin's own Watchlist is named too; another user's is counted.
      **Add source** picks from every source MoolaKata ships. A source added comes last in
      the order of preference of each class it serves, and first for a class no other source
      serves. A source that needs a key can't be enabled without one. **Set Key** is refused at
      its Save for a key Courier finds not in a key's shape, in the words the browser's own
      check uses. A source removed takes its key with it: Courier is told to forget it once
      the save commits (S19.6.3). A new server enables no
      source (R3.5): the welcome offers the ones that need no key, each off until the admin
      turns it on (S12.14.1). Until
      a source that fetches is enabled, nothing is priced: the header's price status reads
      *No price source*, its tip saying an admin adds one in Settings › Prices, and for an
      admin it links there (S12.5); a benchmark chart says it has no prices yet (S5.2.1).
      Until a Courier is paired and confirmed (S19.5), no source Courier fetches is asked and
      no key can be set: the section says so beside its heading (*no Courier*, or
      *unconfirmed* while a pairing waits for an admin's **Confirm**), Set Key is off with why
      in its tooltip, and only the sources that make no call price anything (S19.10.3).
3. **Starting sources**, chosen for being free and daily. Their terms change, so each is
   checked again when a release ships.

   | Need | Source | Key | Notes |
   | --- | --- | --- | --- |
   | US stocks and ETFs, benchmarks (VT, SPY) | **CBOE delayed quotes** | none | anything listed on an exchange: daily closes back to 2010 for a backfill, and the day's close from the quote once the market has closed (4:15 PM Eastern); a symbol it doesn't list goes to the next source. Not an official API, for personal, non-commercial use |
   | Fallback for stocks and ETFs | **Tiingo** | free | 500 symbols a month, 50 requests an hour, 1,000 a day; for personal use |
   | Mutual funds | **Tiingo** | free | daily NAVs, posted around midnight Eastern; CBOE doesn't list them |
   | Money-market funds | none | — | held at $1.00, shown as such |
   | Crypto, major coins | **Coinbase** public prices | none | |
   | Crypto, other coins | **manual** | — | a typed price, with its date; a source for them comes later ([F#564](https://github.com/MojoKata/MoolaKata/issues/564)) |
   | Gold spot | **PAXG** (a token backed by one troy ounce of gold), from Coinbase | none | tracks spot closely; a proxy |
   | Silver, platinum and palladium spot | **SLV**, **PPLT** and **PALL** from CBOE (or Tiingo), divided by each fund's metal per share in the year of the close | free | the metal per share ships with the tax tables (S16.11) and is updated with them; within a fraction of a percent of spot |
   | Options | **CBOE delayed quotes** | none | the JSON behind cboe.com's quote pages: an underlying's whole chain in one answer, 15 minutes delayed, read after the close. Not an official API: CBOE offers it for personal, non-commercial use and may change it, so Settings says so |
   | Options, fallback | **Massive** (formerly Polygon.io), Basic plan | free | end-of-day prices and two years of history; 5 calls a minute, each page of a result counting as one |
   | Treasuries, I bonds and EE bonds | **manual** | — | a value typed from TreasuryDirect's published figures, with its date; a source for the Treasury's yield curve and savings-bond rates comes later ([F#559](https://github.com/MojoKata/MoolaKata/issues/559)) |
   | No free ticker: 529 portfolios, 401(k) collective trusts, individual corporate and municipal bonds | **manual** | — | a value from a statement or an import, or a typed price, with its date. A statement's value is marked stale once the statement after it is overdue (S1.11.7.3), or a year and 60 days on in an account that expects none, and raises an alert (S12.11) unless that overdue statement's own alert is up: it is for statements that arrive without valuing the holding |

4. **Schedule**: once a day, after the US market close (6:00 PM Eastern by default), a
   background task loads the day's close for every **held or watched** instrument (watched:
   the underlying of an open option, or an adjusted contract's deliverable parts, whether or
   not the account holds it, from the option's first trade, so its expiry has a close to decide
   it, S3.6; and an instrument on a user's Watchlist, from a year back, for its year's change,
   S12.2.12), and backfills history when an instrument is first held, from a week before its first
   transaction and at most five years back. A self-custody wallet's first coins start a refresh
   at once (S1.6.2.6), even when their owner has typed a bitcoin price, which stays the price
   of its day for them (S4.10). SPY, VT and BND are loaded as the benchmarks
   (S5.2.1), held or not, once a source that serves them is enabled. **Refresh prices** does the same on demand. Courier spreads the requests to
   stay inside each source's limits (S19.7.1; Tiingo's 50 an hour means a few hours for a large
   household): a refresh that would wait more than five minutes on a source's limits sets that
   source aside for the rest of it, tries the next one for that class, and runs again once the
   limits allow, picking up what was left. A source that fails falls back to the next one
   for that class; Settings shows the last error, and a failure lasting past the alert
   threshold raises an alert (S12.11).
   1. **The Watchlist's quotes**: through the day, every 2 hours by default (Settings ›
      Prices, S16.6), each instrument on a Watchlist is quoted by the enabled sources that
      quote with no key, in its class's order of preference: **CBOE's delayed quotes** for
      stocks and ETFs while the US market is open (9:30 AM to 4:00 PM Eastern, Monday to
      Friday) and once after it closes, for the day's last price, and **Coinbase** for coins
      at any hour. A quote is the latest price only, replacing the one before: it is never kept
      as history or as a close, values nothing, and goes once no Watchlist holds its
      instrument. One that can't be taken leaves the one before, which turns stale (S4.7). A
      day the market never opens (a holiday, an unplanned close) is learned from the quotes:
      once a share's quote taken that day, past the open and its source's delay, carries an
      earlier day's trade and none carries that day's, SPY is quoted from the same source,
      once that day, and only if its quote also carries an earlier day's trade is the market
      shut: no share is quoted again that day. SPY trading that day, the market is open, and a
      share that hasn't traded (a halt) turns stale as any other does. SPY's quote is kept only
      for a Watchlist that holds SPY; one that can't be had leaves the shares' quotes to
      decide. A
      mutual fund, a metal, a symbol only Tiingo serves, or one no source quotes shows its last
      close. Nothing else is quoted through the day.
5. **Option marks**: the day's close from the source that serves options, else manual or
   intrinsic value (S3.7). Other option sources come later ([F#558](https://github.com/MojoKata/MoolaKata/issues/558)). A close older than the last trading day is marked stale.
   An option is named by its OCC ticker, as S2.1 has it (`MSFT  261120P00480000`: the root
   padded to six characters, expiry, put or call, and the strike in thousandths).
   1. **CBOE** is asked for each underlying's chain once a day, after the close, and every
      held contract on it is marked from that one answer: at the middle of its bid and ask,
      rounded to the cent, or at its last trade when it has no two-sided quote. The mark is
      dated by the underlying's last trade, so a chain read on a holiday adds nothing new.
   2. **Index options** are in their index's chain (`_SPX`), where weeklies and PM-settled
      contracts carry their own root: an SPX contract is looked for as SPX and then SPXW,
      and likewise NDX and NDXP, RUT and RUTW, VIX and VIXW.
   3. **Massive** is asked for one contract at a time, with its history, by its OCC ticker in
      Massive's own form: `O:` before it and the root unpadded (`O:MSFT261120P00480000`).
   4. **Without a close**, from any source: a typed mark, a price on the option's instrument
      entered from the open position (**Type Mark…**); failing that, its intrinsic value, the
      underlying's latest close past the strike, never below zero. The Open tab labels a mark
      that is typed or intrinsic. Greeks are out of scope
      ([NO#588](https://github.com/MojoKata/MoolaKata/issues/588)).
6. **Stored prices** are kept: daily closes for ever, each from a source that fetches (a
   price typed is the typer's own, S4.10, never a stored close).
   Charts read stored prices only, never a price source during a request.
7. **Every price carries its source and `as_of`.** The UI shows *delayed* or *as of 4:00 PM*
   on every value derived from it. A price older than a threshold (2 trading days for a
   stock) is marked stale, and so is one taken from a trade (S4.10), dated by its trade, by
   the same threshold. A Watchlist's quote (S4.4.1) shows its source's delay and when it
   traded (*15 min delayed · Nov 18, 2:45 PM*), and is stale once older than the quote
   interval and that delay, counted in the market's open hours for a stock and by the clock
   for a coin, from when it was taken less that delay (a stock that hasn't traded since, as
   after an early close, is no older for it); a day its quote shows the market never opened
   counts for none. Once its day's close is stored, the close shows instead.
8. **US dollars only**: every account, holding, price and total is in USD. Prices are fetched
   in USD, including crypto and metals spot. An instrument that trades only in another
   currency is priced by hand.
9. **Linked servers never call price sources for each other.** A peer's shared data carries its
   own stored closes, with their dates, for what its shared accounts hold or watch and for each
   shared portfolio's benchmark from the earliest day of its accounts, and the owner's typed
   prices for what those accounts hold (S11.3.1).
10. **A typed price** is its typer's: it values their own accounts, and another user's only
    when they type one too. It is for an instrument held or watched (S4.4) in an account the
    typer can change: a holding, or the underlying of an option traded there. Where an instrument has no stored close, a holding is valued from
    the viewer's own trades in it, never from another user's.
