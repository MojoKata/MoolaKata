# S6. Projections

1. **A projection** asks how money will grow and what it will pay for. It has an owner, a name,
   a **goal type** (S6.2), what it is **built on**, its **assumptions** (one of its owner's
   sets, S6.3.2), and whether it is **active** (S6.7). It is shared like an account (S10.3): a
   viewer sees its results, worked out over its owner's accounts and set, and the values and
   tracking of only the accounts shared with them. What it is
   built on is named to them as its owner names it, shared with them or not (S10.3.4): the
   portfolio's name, the account's, or how many accounts. The value it starts from is one of
   its results; the mix
   of asset classes it starts from is what the accounts hold, shown only to one shared every
   account it is built on (S5.1.1), with its mix by year (S6.4.3.4): to another, *its mix: not
   shared with you*. One who may
   change it, its owner too, chooses among the accounts shared with them, and those that
   aren't stay as they are; shared none of them, or built on a portfolio not shared with them, they see what it
   is built on by its name, shown off, and change the rest, and it stays built on
   them.
   1. **Built on** chosen accounts, one or several, a portfolio, or a typed amount for a
      what-if (for a retirement, three: one per bucket, S6.5.1). Built on accounts or a portfolio, it starts from their **current values** each
      time it opens, with their *as of*, and from their allocation by asset class. Built on a
      portfolio its owner no longer reads (deleted, or no longer shared with them), it waits
      for them to choose again: it says *Built on is required* in place of its
      figures, the field's label as its subject as there is none beside it (S12.15.4), and a
      save asks for that choice. It names a deleted portfolio, marked deleted (*Portfolio: Nest
      egg (deleted)*), only to one who read it until it was deleted (R3.14); to anyone else,
      one its owner no longer reads, deleted since or not, is *a portfolio not shared with
      you*.
   2. **Contributions**: an amount, a year for retirement and a month for education and a
      savings target, as their answers are worded (for a retirement three, one per bucket:
      taxable, tax-deferred and tax-free, a blank none, and for a couple **Whose** the
      tax-deferred one is, one of the two, the first person at first, S6.5.1); its growth per
      year (0% by default), which a retirement's three share; and
      **until** when. By default they go on until retirement (the year the last of its people
      reaches the retirement age set in that projection, so a scenario's ages move it), school's
      start or the target date; or they stop earlier, at an age (one of retirement's people's,
      an education goal's beneficiary's, or for a savings target a household person's: *until
      Jane is 60*), whose birth date is then needed, or on a date, never after. Capping them, for
      retirement accounts, by the limits of S1.4 comes later
      ([F#563](https://github.com/MojoKata/MoolaKata/issues/563)).
2. **Goal types.** All three use the same models (S6.4).
   1. **Retirement**, for one person or a **couple**: each the household person they are
      (S10.10), the user and their partner, whose name and birth date are read from that person
      each time, never kept in the projection, so a birth date changed in Profile moves its
      ages; one not set is refused at Save, by name, and while it is unset the projection says
      so in place of its figures. Each person's retirement age, and the accounts that are
      theirs. After retirement come
      **withdrawals** (the 4% rule: 4% of the balance at retirement, then that amount rising
      with inflation; a fixed amount rising with inflation; or a percentage of each year's
      balance) set against **other income**: Social Security, a pension, each with its name,
      whose it is, the age it starts at, its amount a month before tax (as a statement shows
      it), whether it rises with inflation, and the share of it that is **Taxed** (S6.5.2),
      added as rows by kind (**Social Security**, **Pension** or **Other Income**), which fills
      in its name and its taxed share (85% for Social Security, 100% for a pension or any other),
      and removed. A withdrawal is what the year needs after tax:
      drawn from the taxable, tax-deferred and tax-free buckets in its **Draw From** order,
      after the year's RMDs, and grossed up for the tax it pays (S6.5). The answer: the
      **chance the money lasts** to the horizon (the youngest's age, 95 by default, at the
      household's retirement or later), the balance by age, the **taxes on withdrawals and
      RMDs** (the median run's, in today's dollars) and the year **RMDs** start, and whose
      (S6.5.5).
   2. **Education**, for one beneficiary, built on their 529 accounts (S1.8). The beneficiary's
      birth date and the age school starts give the first year of school, which starts on
      Sep 1; contributions go on until then. A birth date not set is refused at Save, by name,
      at the person picker, saying where it is set (*Projection not run: Jane's birth date not
      set (set it on Jane's page)*, a user's in their Profile),
      and while it is unset the projection says so in place of its figures. The user sets the
      age school starts, the years of school and the yearly cost in today's dollars:
      typed, or a shipped average of tuition, fees, room and board for public four-year
      (in-state) and private nonprofit four-year colleges, from the National Center for
      Education Statistics' *Digest of Education Statistics* (table 330.10, public domain,
      updated yearly and shipped with the tax tables), and the contributions, flagged where one
      person's gifts pass the annual exclusion (S1.8.2). The answer: the projected balance when
      school starts against the cost, the **percentage funded**, and the monthly contribution
      that would fund it fully, or *no monthly saving reaches it by then*. A 529's **Goal** tab
      shows this projection.
   3. **Savings target**: an amount by a date (a house deposit, a car), built on any
      accounts. The answer: the **chance of reaching it** by the date, and the monthly
      saving that would, or *no monthly saving reaches it by then*.
3. **Assumptions**, kept per user in **Profile › Assumptions** as named **sets** (S6.3.2).
   A set holds expected return and volatility for each asset class (US stocks, international
   stocks, bonds, cash, crypto, real estate, metals), general inflation (2.5% by default),
   education inflation (5% by default), the income and gains tax rates a retirement's
   withdrawals pay (22% and 15% by default, 0% to 60%, S6.5.2), its bitcoin model
   (S6.3.1), and how a Monte Carlo run draws its returns, its **Draw Returns**: *from your
   assumptions* (the shipped default) or *from past years* (S6.4.2.5), within its **Span of
   Years**, **From** and **To**, the first and last years shipped by default. The shipped figures
   stand until the user saves their own; a save holds every figure, each checked, and what is
   saved is read as saved, never filled in from the shipped ones (R3.11). Every projection
   uses its set, the user's default unless it names another, and overrides a figure where it
   has its own (an asset class's return or volatility, inflation, its Draw Returns, its span's
   From or To, or for a retirement a tax rate; a blank one follows its
   set), so the user's projections and the payoff planner (S6.10) agree with each other.
   Fees per projection.
   1. **Bitcoin models.** For the bitcoin in what a projection is built on, the user can choose
      a published model in place of the crypto assumption, in Profile › Assumptions or per
      projection. Other coins keep the crypto assumption; a typed amount names no coins, so
      its crypto is taken as bitcoin. Each model gives a median path from
      today's price, which the crypto assumption's volatility spreads into the Monte Carlo fan,
      as it does the default's:

      | Model | What it is |
      |---|---|
      | **Your assumption** (the default) | log-normal at the crypto return and volatility above |
      | **Power law** (Santostasi) | price = A × (days since the genesis block)^n, n ≈ 5.8 |
      | **Log regression** (the "rainbow chart") | a logarithmic curve fitted to the price history |
      | **Stock-to-flow** (PlanB) | value from the ratio of supply to new issuance, stepping up at each halving |
      | **Saylor, Bitcoin24** (2024) | $3M, $13M and $49M by 2045 (bear, base, bull) |
      | **ARK Invest** (2030 targets) | $500K, $1.2M and $2.4M by 2030 (bear, base, bull) |

      1. **Compare models** shows every model's median path on one chart (log scale) with
         the price history behind it (bitcoin's stored daily closes, S4.6), and a table of each
         model's figures for 2030, 2035 and 2045.
      2. **Each model states its source and record.** Stock-to-flow has run below its own
         band since 2022; the targets of Saylor and ARK are forecasts by people with a stake
         in the outcome; the curve fits describe the past and say nothing about why it
         should continue. MoolaKata shows these as models others publish, not as its own
         view, and not as advice (R1.16).
      3. **Their figures ship with the app**, dated and with their source, in Settings ›
         Bitcoin Models (S16.19), kept once rather than by tax year, and are updated with it
         (a new ARK target, a refit of the power law).
      4. A projection that uses a model with bear, base and bull cases shows those three
         paths in place of a fan, since they are not percentiles. They follow the bitcoin in
         its mix, so one shared it but not every account it is built on (S6.1) sees the fan of
         the same runs in their place, and no bitcoin model named under its chart, nor that
         there is no price for one.
      5. **No bitcoin price, no model.** A model starts from today's price, and nothing stands
         in for one the server doesn't have (price sources are off until set up, R3.5):
         *Compare models* shows *No bitcoin price yet*, with where an admin sets up a price
         source, and a projection's bitcoin grows by the crypto assumption, with *No bitcoin
         price yet: the model is not used* under its chart.
      6. **A target stops at its year.** A model of targets (ARK's for 2030, Saylor's for 2045)
         says nothing of the years after them: *Compare models* draws its path to its target's
         year and shows *—* for its figures after it, and a projection following it grows its
         bitcoin by the crypto assumption from the year after.
   2. **Sets.** One set or more, so a plan can be seen under more than one outlook. A user
      starts with one, *My assumptions*, the shipped figures, their **default**; MoolaKata
      ships no other outlooks, as what counts as conservative or optimistic is the user's to
      say (R1.16).
      1. **The card shows one set**, chosen in a picker beside its title, which lists them by
         name, the default marked; Save writes to the set shown. Its last entry, **New
         Set…**, asks for a name and starts the set as a copy of the one shown.
      2. **Its ⋮ menu** acts on the set shown: **Rename…** asks for its name, which is saved
         with the card's Save; **Make Default**; and **Delete…**, which asks first and
         deletes at once, the card then showing the default. The default can't be deleted
         (shown off: *Make another set the default first*). While the card holds changes, the
         picker and Delete… are off (*Save or put back the changes first*).
      3. **A projection names its set** in its dialog's **Assumption set**: *Default
         (My assumptions)*, which follows whichever set is the default, or one by name. A set
         deleted while projections name it asks first, naming them, and they then follow the
         default.
      4. A set's name is the user's own: unique among their sets, refused blank.
4. **Models:**
   1. **deterministic**: future value at a constant rate, in nominal and today's dollars;
   2. **Monte Carlo**: *N* runs (1000 by default) drawing yearly returns from the asset
      classes' mean and volatility (log-normal), or as whole past years from a shipped table
      of yearly returns per asset class over the span of years the user chooses (S6.4.2.5),
      showing the 10th/50th/90th percentile **fan** and the type's answer (S6.2).
      1. **Each year**, the balance grows by that year's mix of asset classes' returns (the
         mix it starts from, or the one its Mix over Time gives the year, S6.4.3), each drawn
         log-normal on its own (correlation between classes is not modeled), or every class
         from one past year (S6.4.2.5), less fees;
         contributions are added, rising by their growth, until their end (S6.1.2): an age
         ends them the year the person reaches it, a date part-way through its year; a
         retirement's RMDs are taken from each person's required age; after retirement the
         withdrawal, less what other income covers, is drawn from its buckets in their Draw
         From order, grossed up for its tax (S6.5). A couple's
         household retires when the last of them does. A target date part-way
         through a year counts that part of it. A run's money **lasts** while it pays each
         year's need in full (a withdrawal less other income, after tax; a year of school),
         to the cent, whatever is left after: a plan with nothing to pay lasts in every run,
         and one ending at exactly $0 has lasted.
      2. **The mix it starts from** comes from the holdings of what it is built on, and holds
         for the whole run unless its Mix over Time changes it (S6.4.3): cash and money-market
         funds are cash, bonds and bond funds bonds, crypto crypto, metals metals (precious-
         metal items too, at spot); other funds and shares are US stocks unless their name, or
         their symbol, each read on its own, says international, emerging or real estate. An
         allocation shows the same classes
         (S5.2.4). A typed amount gives its own mix (60/40
         stocks and bonds unless set). A loan, an item other than a precious metal (a home, a
         car) and options aren't grown: the projection leaves them out of its start and its
         tracking alike and names each, with its value, under its chart, to a viewer only where
         they can see the account.
      3. **A bitcoin model** sets the median growth of the bitcoin each year, and the
         crypto volatility spreads it.
      4. **The savings answer** names the monthly saving that reaches the target with a 90%
         chance, to the dollar a year, a date part-way through a year counting only that
         part of a year's saving.
      5. **Past years.** Drawing *from past years*, each year of each run is one whole year
         of its Span of Years, every year of the span as likely, and each asset class grows by
         what it returned that year, so the classes move together as they did. The yearly
         returns ship with MoolaKata and are updated with the tax tables, each class's with its
         series, source, first and last year and the date they were taken, shown in Settings ›
         Past Returns (S16.21):

         | Class | Series | From |
         |---|---|---|
         | US stocks | the S&P 500 with dividends (other large-company indexes before 1957) | 1928 |
         | Bonds | the 10-year US Treasury bond, its maturity kept at 10 years | 1928 |
         | Cash | the 3-month US Treasury bill, at the year's average rate | 1928 |
         | Real estate | US home prices (Shiller's series, the Case-Shiller index from 1977), their price alone, without rent | 1928 |
         | Metals | gold, by the ounce | 1928 |

         Each from Aswath Damodaran's historical returns (NYU Stern), whose terms put no
         conditions on their use. International stocks ship none: no index of them is known
         whose terms let its yearly figures ship
         ([G#1066](https://github.com/MojoKata/MoolaKata/issues/1066)).
         1. **A class without the drawn year** (international stocks, or a year of the span
            before a class's first or after its last) draws that year log-normal from its
            assumptions, while the others take the drawn year. Each such class it holds is
            named under the chart, with the years it is drawn so where it has others
            (*International stocks: drawn from your assumptions*, *US stocks: drawn from your
            assumptions before 1928*).
         2. **Crypto always follows its bitcoin model** (S6.3.1), drawn log-normal around the
            model's median, or at the crypto assumption under *Your assumption*: bitcoin's
            short history is not a sample of its future, which is why the models exist. Held,
            it is named under the chart: *Crypto: drawn from its bitcoin model*, or *Crypto:
            drawn from your assumptions*.
         3. **With a Mix over Time**, each year's mix (S6.4.3) applies to the drawn year's
            returns.
         4. **The deterministic model is unchanged**: it, the expected path and the education
            goal's discounting grow at the assumptions' expected returns.
         5. **Named under the chart** with its span: *Returns: whole past years, 1928 to
            2025*. The classes' notes name the classes it holds, so they show only to one
            shared every account it is built on, as the mix does (S6.1).
         6. **Refused at Save** (R3.11), at its field: a From or To that is not a whole year;
            a To before its From; and a span holding no year shipped, at To when it ends before
            the first and at From when it starts after the last. A projection's own From or To
            is checked against the other its set gives; a span that its set's later change
            leaves with no year shipped, or out of order, says so at its field in place of its
            figures until it is changed.
   3. **Glide path**: the mix changes over a projection's run as the user describes it in its
      **Mix over Time**, with no schedule built in, as the plan is the user's (R1.16). It is a
      list of points, added (**Add Point**, starting from the point before it, or from the mix
      it starts from) and removed as Other Income's rows are (S6.2.1), each a time and the mix
      then: a percentage per asset class, a blank none, the row adding up to 100%. A
      time is a date, or an age of one of the projection's people (a retirement's people, an
      education goal's beneficiary: *Jane at 65*), the year that person reaches it; a savings
      target's points are dates. No points: the mix it starts from holds for the whole run.
      1. **The path** starts from the mix it starts from (S6.4.2.2: the holdings', or a typed
         amount's own) and moves evenly to the first point by its time, then from point to
         point; past the last point, the last mix holds. A point at an age the person reaches
         this year sets the mix it starts from. A shift from one mix to another over a span is two points. A point
         that has passed since it was saved is left behind, the path starting from the holdings
         toward the next; when every point has passed, the last mix holds from today.
      2. **Each year grows by the mix it starts with**, in the deterministic model and in each
         Monte Carlo run alike (S6.4.2.1): each of a retirement's buckets by that one mix
         (S6.5.1), and a bitcoin model driving the bitcoin's part of the year's crypto
         (S6.4.2.3; a typed amount's crypto is bitcoin). An education goal's need when school
         starts is discounted by the expected returns of the years of school's mixes.
      3. **Refused at Save, by row** (R3.11): a mix not adding up to 100%, or a share outside 0%
         to 100%; a date not in the future; an age before the one the person reaches this year,
         or with no birth date set for them (by name, as S6.2.1 refuses one); a point not after
         the one before it; and more than 10 points.
      4. **Mix by Year**, under the fan (and under Balance by Bucket for a retirement): the
         asset classes stacked as shares of the whole over the same years, its first year the
         mix it starts from, each point marked by its date or age (*Jane at 65*) on it and on
         the fan. Shown only to one shared every account it is built on, as the mix is (S6.1),
         and only for a projection with points.
5. **Tax-aware buckets.** A retirement projection projects its money in three buckets, apart,
   by how it is taxed, in the deterministic model and in each Monte Carlo run alike. An
   education goal and a savings target project one balance: a 529 pays for school untaxed, and
   a savings target draws nothing before its date.
   1. **Which money is which**, by account type. **Tax-deferred**: a 401(k), a 403(b), a
      457(b) and a traditional IRA. **Tax-free**: a Roth IRA, and an HSA, read as kept for
      medical costs. **Taxable**: brokerage, cash, crypto, metals and every other account. An
      employer plan holding Roth money (a 401(k), a 403(b) or a 457(b)) has a **Roth part** in
      the projection, the percentage of it that is tax-free, a blank meaning none. Tax-deferred
      money is its account owner's when they are one of the projection's people; an account
      owned by neither counts under the first person's RMDs, and is named under the chart
      (*Ann's IRA: counted with Jane's RMDs*). Built on a typed amount, it is typed as three
      amounts, one per bucket, a blank meaning none; for a couple, its tax-deferred money is
      the person chosen in its **Whose** (the first person's at first). Each bucket grows by
      the year's mix (S6.4.2.2, S6.4.3); contributions go to each bucket as their own three
      amounts say (S6.1.2), never split as the money is today; for a couple, the
      tax-deferred one is the person chosen in its own **Whose** (the first person's at
      first).
   2. **How each is taxed**, at two rates of the user's own, kept in their assumption set
      (S6.3) and never worked out from the tax tables: the **income tax rate** on what is
      drawn from tax-deferred money and on each RMD, and the **gains tax rate** on the gain's
      share of what is drawn from taxable money. That share starts from the unrealized gain of
      the accounts' lots today (S3), a metals fund's by its lots and a metals item's by its own
      cost basis (S1.10), cash counting none and a typed amount none; a holding whose basis is
      not known counts its whole value as gain, and is named under the chart by a security's
      ticker, its name after it in parentheses when one is recorded, an item by its name, and its
      account (*Basis not known: VTSAX (Vanguard Total Stock Market) in Schwab counted as all
      gain*). It grows with the returns.
      What is drawn from tax-free money is untaxed. Other income's **Taxed** share pays the
      income tax rate, and what is left of it after tax is set against the need.
   3. **RMDs** come first. From each person's required age, which their birth date sets
      under this year's rules (72 born July 1, 1949 to 1950, 73 born 1951 to 1959, 75 born
      1960 or later; 70½ for those born earlier, all past it), a year's RMD is their
      tax-deferred money at the end of the year before over the Uniform Lifetime Table's
      period for their age. Each tax year's ages and table are the law's that year, in the
      tax tables (S16.11), shipped and corrected like their other figures; a projection
      reads this year's, as it runs into years no table ships, and a tax book its own year's
      (S8.6). A year whose tax tables waive its RMDs (**RMDs waived**) takes none; a year no
      table ships waives none. An employer plan's Roth part, a Roth IRA and an HSA take none. An RMD, less its tax, pays the
      year's need first; what is left of it after tax is reinvested in the taxable bucket,
      before retirement too.
   4. **Draw From**: the order the rest of each year's need is drawn from the buckets, in the
      projection's inputs, filled in at first as taxable, then tax-deferred, then tax-free and
      shown as such, since the order is the user's to choose (R1.16). Each withdrawal is
      grossed up so the need is met after tax; a bucket with nothing left passes to the next.
   5. **Shown**: the fan stays the total balance. Under it, **Balance by Bucket** shows the
      median run's three balances (the run in the middle by its final balance) as stacked
      areas over the same years, the first RMD year marked; as the mix is, it shows only to
      one shared every account it is built on (S6.1). The answer adds *Taxes on withdrawals
      and RMDs (median, today's dollars): $…*, the taxes of that median run, counted from its
      first withdrawal or RMD, whichever comes first, each year's in today's dollars, and
      *RMDs from <year> (<person> at <age>)*, the first person to reach their required age
      with tax-deferred money, when one does within the horizon.
6. **Scenarios compare** side by side, for example retiring at 60 against 65, or contributing
   $500 more a month. Projections that are not active are the scenarios. **Compare** sets two or
   more projections of one goal type side by side, active or not: each one's answer in a row
   (its chance, its median at its target, and the monthly saving that would reach it) and their
   median paths on one chart, each worked out as it is when opened.
7. **Active projections** are the plans being followed.
   1. **At most one per subject**: one retirement projection per person or couple, one
      education projection per beneficiary, and one savings target per account: tracking
      counts the whole balance of what a projection is built on (S6.7.3), so two active
      savings targets sharing an account, directly or through a portfolio, would count the
      same money toward both. One built on a typed amount shares no account. Making one
      active asks before turning off those it replaces, naming each and, for a savings
      target, the accounts they share (*Car is active on Joint Savings. Make House active
      instead?*).
   2. **The baseline**: making a projection active stores its median path and its 10th–90th
      percentile band as of that day.
   3. **Tracking**: the actual balance of what it is built on, plotted against the baseline
      to date, and a status: **on track** inside the band, **ahead** above it, **behind**
      below it. The band grows from the actual balance on the baseline's day (prices that
      arrive later that day don't count against it), and is never narrower than 2% of its
      median either way, so day-to-day noise isn't called a plan going wrong. A projection built on a
      typed amount, or on accounts none of which is left, has nothing to track: it is
      **untracked**. Beside it, the type's answer run again from today's balance.
   4. **Changing an active projection's inputs** asks whether to **re-baseline**. Without
      it, tracking keeps comparing against the plan as it was made active.
   5. **Falling behind** raises an alert (S12.11), checked monthly, and resolves when the
      balance is back inside the band.
8. **Where active projections show:**
   1. the **Dashboard's Plans** card: one row each, with the type and name, the status, the
      type's headline figure (*87% chance of success*, *64% funded*, *$28,000 of $40,000 by
      2028*), and a small chart of the actual balance against the baseline;
   2. **on what it is built on**, when that is one account or one portfolio: a 529's Goal
      tab, an account's Overview, or a portfolio's *Projections* tab. A projection built on
      several accounts shows only on the Dashboard and the Projections screen;
   3. an active projection **shared with you** shows on your Dashboard only when you tick
      **Show on my Dashboard** on it, which is off by default, as **Count in my totals** is
      for accounts (S10.7). A linked household's projections show only in its window
      (S12.10).
9. **The computation runs on the server**, seeded so a scenario's figures are reproducible, and
   returns percentiles per year. It uses NumPy, in floats: the one exception to R1.9, since its
   figures are estimates. Its percentiles are rounded to cents and sent as exact numbers
   (S13.8.2.1), and the start value and the tracking figures stay exact. The screen states its
   assumptions in full under the chart, each a labeled line, and its guide says plainly that it
   is a model, not a forecast (R3.12).
10. **Loan payoff planner** (on each loan's *Payoff* tab, S1.9.5). It compares the schedule
    with the user's **overpayment** plans:
    1. **Plans**, combined freely: an extra amount every month (from a date, until a date),
       an extra amount once a year in the month chosen (a bonus month), one-time **lump sums**
       on dates, **biweekly** payments (26 half-payments a year), and rounding each payment
       up. Each amount is *none* while blank. A lump sum needs its date and its amount: one
       missing either is left out of the results while it is being filled, and refused when
       the plan is saved.
    2. **Results** for each plan against the schedule: the new payoff date, months saved,
       **interest saved**, total paid, and the balance over time as two lines on one chart,
       with the amortization schedule of each.
    3. **Recast**: after a lump sum, a mortgage can be **recast** (the term kept, the payment
       lowered) instead of shortened. The planner shows both, with the servicer's recast fee.
    4. **Against investing the extra**: the same money invested in an asset class the user
       picks, at their default set's expected return for it (S6.3), named beside it, shows
       its value at the payoff date next to the interest saved.
       It is a comparison, not advice, and says so (R1.16).
    5. **Saved plans** are kept per loan, each listed with its payoff month and interest saved
       as shortened, and its row actions (S12.20.19): **Show** puts its inputs in the
       planner, **Follow** (a toggle, named *Stop Following* while on) marks it **the plan
       I'm following**, and **Delete**
       removes it. The loan's screen then
       shows whether actual overpayments since it was chosen are ahead of it or behind. The *Payoff* tab opens on that plan.
    6. Rates for an ARM's future resets are the user's assumption, shown as such.
