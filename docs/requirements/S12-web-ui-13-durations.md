# S12.13. Durations

13. **Durations** are typed in one grammar wherever a length of time is asked for (pausing a
    link, S11.7.2, and Settings' timings: the session lifetimes and the lockout, S16.3,
    **Release linked keys after**, S16.9, and the alert threshold, S16.16): one or more
    parts, each a whole number and a unit, largest first, each unit at most once. A unit is
    weeks (`w`, `wk`, `wks`, `week`, `weeks`), days (`d`, `day`, `days`), hours (`h`, `hr`,
    `hrs`, `hour`, `hours`) or minutes (`m`, `min`, `mins`, `minute`, `minutes`), in any case,
    singular or plural; a number and its unit may have a space between them, and parts may
    have spaces, a comma, *and*, or nothing between them, the two forms mixed: `1d`, `90m`,
    `2w 3d 4h`, `2w3d`, `2 weeks, 3 days`, `1 hour and 30 minutes`, `2w 3 days`. A duration
    is at least a minute and at most 52 weeks (`52w`). It is read by one helper on each side
    (`web/ui/kit/duration.js`, `moolakata/duration.py`), both held to one list of cases
    (`web/ui/kit/duration-cases.json`), which refuses anything else and says why (*Duration
    must be at most 52 weeks*), and shown back in its short form, largest unit first, so
    `2 weeks, 3 days` reads as `2w 3d`. A field with a range of its own names its ends in
    words (*Value must be at most 1 week*), as a number field names its own (*Value must be at
    most 100*).
    1. **A duration in words**, wherever one is said (a bound, a lock line, how long an alert's
       cause has failed, the Watchlist's interval), is exact, in whole units largest first, each
       with its count: *1 hour*, *1 hour 30 minutes*, *2 days 4 hours*, *52 weeks*. A count of
       time left or gone by is counted down first, as its line says (a copy's *locks in 29
       minutes unused*, S11.7.3; an alert's *not reached for 2 days*, S12.11.1.1).
