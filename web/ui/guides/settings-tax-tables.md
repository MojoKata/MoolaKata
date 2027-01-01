# Tax Tables

Figures that change each year and ship with each release: contribution limits, the Roth IRA
phase-outs, the gift exclusion, the QCD limit, the federal return's due date, the required minimum
distributions' ages and table, and more. They are
updated with each release; correct one here if it changes before an update. A corrected figure is
marked, and setting it back to the shipped value removes the correction. The bitcoin models'
figures are in Settings › Bitcoin Models.

![Settings: Tax Tables](shots/settings-tax-tables.png)

## Year

The tax year shown. A year after the latest shipped uses the latest.

## Figure

One value each: dollars, a percentage or a number. A Roth IRA phase-out is two figures, where it
starts and where it ends; its end must be above its start. The federal return's due date is its
month, chosen from the list, and its day, 1 to 31, in the year after the tax year; the day must be
one its month has every year (February 29 is refused). Either is refused at Save, so both of a
pair can be changed before saving.

The required minimum distributions' figures are each year's own, as the law had them that year,
each with its source: the age they start at for each span of birth dates, in whole or half years
(70½ typed as 70.5), and the Uniform Lifetime Table's period at each of its ages, above zero: a
year's RMD is the balance at the end of the year before over it. Through 2019 the age is 70½ for
every span; from 2020, 72 for those born July 1, 1949 or later; from 2023, 73 born 1951 to 1959
and 75 born 1960 or later. The law's text gives those born in 1959 both 73 and 75; the IRS's 2024
regulations settle it as 73: Treas. Reg. §1.401(a)(9)-2(b)(2)(iv) and (vi) (`T.D. 10001`) set the
73 and 75 spans and reserve (v) for 1959, which `REG-103529-23` proposes as 73. A half-year age is
reached six months after that birthday. The table is the one of 2002 through 2021, ages 70 to 115
and over, and the one of 2022 from then on, 72 to 120 and over. Tax books read their own year's; projections read this year's.

## RMDs waived {#rmds-waived}

On in a year whose required minimum distributions the law waived: 2020's, by §2203 of the
Coronavirus Aid, Relief, and Economic Security Act, and no other year as shipped. A tax book of that year owes no RMD and says so; a projection takes
none in that year. Switch it on for another year if a law waives that year's too.
