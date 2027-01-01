# S8. Taxes

The Taxes screen gathers, for one **tax book** (one user or married couple, one tax year,
S8.14), what a preparer or tax software needs. It
produces worksheets and exports. It never files, and says so (R1.16).

1. **Realized gains and losses**: every sale and closed option in taxable accounts, as **Form
   8949** rows (description, acquired, sold, proceeds, cost basis, adjustment code and amount,
   gain or loss), split into short- and long-term and by the box that the broker's basis
   reporting determines, with **Schedule D** totals. Securities go in A, B or C (short-term)
   and D, E or F (long-term). From tax year 2025, digital assets have boxes of their own, and
   never C or F: G, H or I short-term and J, K or L long-term, for basis reported to the IRS on
   a Form 1099-DA, basis not reported, and no 1099-DA at all; a self-custody wallet's sales go
   in I or L. Years before 2025 put them in A to F. What a crypto account holds (an exchange's
   or a wallet's) is a digital asset, whether typed or imported. A written option's row has
   the premium received as its proceeds and what closing it cost as its basis, dated from its
   opening to its close; a row's acquired date is *VARIOUS* only when a snapshot stood in for
   the lot's history (R3.2). A sale without a matching lot (4) has its acquired date missing,
   as its basis is: never the day it was sold; it counts as short-term until the lot is
   entered. Sources: the [2025 Form
   8949](https://www.irs.gov/pub/irs-pdf/f8949.pdf) and [its
   instructions](https://www.irs.gov/pub/irs-pdf/i8949.pdf), kept in `docs/external/`.
2. **Exports**: Form 8949 CSV, **TXF** (which TurboTax and others import), and a PDF summary
   for a preparer. Each export says what it covers and what it does not. TXF (format V042)
   carries boxes A to F and the wash-sale adjustment only: a row with another code (C, L), in
   a digital asset's box (G to L), without a matching lot (no date to write; the CSV leaves
   it blank), or without its basis (never written as 0) is left out of it and entered from
   the CSV. A book with such
   rows counts them by why beside the TXF export (*TXF leaves out 4 sales (3 digital assets,
   1 collectible): enter them from the CSV.*).
3. **Wash sales** found (S3.8), with the disallowed amounts and the replacement lots, and
   the flags left for review, each also listed in the Issues (S8.4).
4. **Missing or doubtful data**: lots without a basis, sales without a matching lot, options
   with an unresolved expiry, transfers between users' accounts (a gift's carry-over basis),
   crypto without a known acquisition, possible wash sales the rules leave to the
   preparer (S3.8.5), and edits made since the federal return was filed (S8.15).
5. **Income**: interest (1099-INT), dividends ordinary, qualified and capital-gain
   distributions (1099-DIV), foreign tax paid, and crypto income (staking, rewards) at fair
   value when received. Interest and dividends are listed **by payer**, so each 1099 can be
   checked against them: each taxable account that paid any (an account sends its own 1099,
   so two at one institution are two payers), named by its institution and its name, with its
   form (1099-INT, 1099-DIV, or both) and its figures by box: interest (1099-INT box 1),
   ordinary dividends (1099-DIV box 1a, qualified ones in it), qualified dividends (1b),
   capital-gain distributions (2a) and return of capital (3), totaled below. Foreign tax is a transaction of its own kind (`foreign-tax`, money
   out, of the fund that paid it), shown by payer as box 7; a broker's file brings it on its
   own line (Fidelity's *Foreign Tax Paid*), and it can be typed. Coins received as income are
   a `reward`: a quantity at the day's price (typed, else the owner's price that day), no
   cash; that value is the ordinary income, by account, and the basis of the lot it makes. An
   exchange's file brings them as its *Staking Income* and *Rewards Income* lines.
6. **Retirement**: contributions per account against the year's limits (with catch-up by
   age), Roth eligibility by MAGI as the user enters it, backdoor-Roth steps (non-deductible
   contribution, conversion, Form 8606 figures), distributions, and RMDs due, by the rules
   the law had in the book's own year, from its tax tables (S16.11): from the year the owner
   reaches the age their birth date sets (70½ through 2019; from 2020, 72 for those born
   July 1, 1949 or later; from 2023, 73 born 1951 to 1959 and 75 born 1960 or later, the
   SECURE 2.0 Act §107's two ages for 1959 settled as 73 by the IRS's 2024 regulations:
   Treas. Reg. §1.401(a)(9)-2(b)(2)(iv) and (vi) of T.D. 10001, 89 FR 58886, and its
   reserved (v), which REG-103529-23, 89 FR 58644, proposes as 73), at the
   Uniform Lifetime Table's period for their age that year (the 2002 table through 2021, the
   2022 one from then on). A half-year age is reached six months after that birthday, so one
   born July to December reaches 70½ the year after turning 70; a birth month not recorded
   reads as the year's first half, the earlier RMD. In a year whose RMDs the law waived
   (the tax tables' **RMDs waived**: 2020's, by the CARES Act §2203), none is due, and the
   panel says so where one would be (*No RMD for 2020: waived*). The MAGI is the tax book's, typed from its return; each Roth IRA contribution is read against the year's
   phase-out for the federal return's filing status (a joint book's is joint; S16.11):
   eligible, partly, with the most it allows (the limit cut in proportion, raised to the next
   $10, and to $200 when less, never past the limit), or not, and flagged past it. It waits, saying for what, while
   the MAGI or the status isn't typed (R3.11). Each movement of
   money into or out of a retirement account is one thing, told once: a **contribution** (the
   owner's, or the employer's), a **rollover** (between accounts of the same tax treatment, a
   trustee-to-trustee move too), a **conversion** (pre-tax to Roth) or a **distribution**. A
   matched transfer tells it by its other half's account; a source set on the transaction
   says it otherwise. Only contributions count against a limit; rollovers and conversions are
   listed apart, a conversion with its part taxed by Form 8606's pro rata rule, and neither is
   a distribution. Form 8606 is each filer's own, so on a joint book each filer's conversions
   are taxed by their own basis over their own traditional IRAs, told apart by account, never
   by name. A filer's basis is what their return carried from last year (S8.17) plus this
   year's **nondeductible contributions**: the parts of their own contributions to a
   traditional IRA for the year marked not deductible (S1.4). The basis's share is at most the
   whole conversion, so none of it is taxed when the basis passes what the IRAs held. A
   conversion's taxed part waits, saying for what, while any of the filer's contributions for
   the year is not yet marked or last year's basis isn't typed: neither is read as 0 (R3.11).
   Whether a contribution can be deducted (income, a workplace plan) is the filer's to decide
   ([G#578](https://github.com/MojoKata/MoolaKata/issues/578)). An HSA's limit is its
   coverage's (self-only or family, set on the account; unset, the family limit, and the panel
   asks), $1,000 more at 55, and the employer's money counts against it with the owner's.
7. **Deductions and credits**: totals of tax-tagged categories (S7.2) with their
   transactions and how many of them have a **document** attached; a charitable gift's
   written acknowledgment, which any single gift of $250 or more needs, shows on the
   Giving panel (S8.9). Medical, childcare, education, HSA, and estimated tax payments by
   quarter.
8. **Documents checklist**: the 1099s, W-2s and statements expected for the year from the
   accounts held, each marked received (attach the PDF, S9) or missing (S8.16). A received 1099-B can
   be **reconciled** against MoolaKata's own totals, with the differences listed.
9. **Charitable giving** (S7.9): deductible donations by organization and type (cash,
   goods, appreciated securities, DAF contributions; QCDs apart, since they are not
   deducted), each with its acknowledgment: a written acknowledgment is flagged as
   missing for any single gift of $250 or more, goods over $500 in a year note Form 8283,
   and an item over $5,000 notes that it needs an appraisal. Grants from a DAF and gifts to
   non-deductible organizations are listed apart, as not deductible.
10. **Education (529)** (S1.8): contributions per beneficiary and per contributor (with what
    the owner noted about the state deduction), distributions from Form 1099-Q against the
    qualified expenses and their documents and what was rolled over (S1.8.3), and the part not
    covered, whose earnings may be taxable with a 10% additional tax. MoolaKata shows the figures. The preparer applies the
    rules, and the coordination with education credits.
11. **Gifts** (S7.8.7): each person who received more than the annual exclusion in the
    year, from cash gifts and 529 contributions, with the five-year 529 elections still
    running, as a prompt to file **Form 709**.
12. **Loans** (S1.9.6): mortgage interest, points (a purchase's in the year paid, a
    refinance's share of the year), PMI and property tax paid through escrow (Form 1098) per
    property, and student-loan interest (Form 1098-E).
13. **Physical assets** (S1.10.5): sales of items, with collectibles (metals included) marked
    on Form 8949 for the collectibles rate, and losses on personal-use property shown as not
    deductible. An inherited item is long-term on any sale; a gift held since the giver's day
    counts its term, and its date acquired, from that day (S1.10.1). An inherited item's date
    acquired reads *INHERITED*, as the form's instructions say, with the day it came beside
    it. A sold home with residence periods (S1.10.4) shows its gain, the years owned and each
    person's years lived in within the five years before the sale. The exclusion is the
    preparer's to apply.
14. **Tax books.** A tax book is the tax record of one **tax year** for one user, or for a
    married couple filing jointly. Each household member who files has their own, and a
    couple filing separately has two.
    1. **Filers**: one user, or two who are spouses (S10.10.4) on the last day of the year, or
       of whom one died during it. Creating a tax book names the year and the filers, and the
       book is called by them, a joint one's named as S10.10.7 orders a couple
       (*2026 · John & Jane (joint)*). A user
       named as a filer by someone else accepts before the tax book counts their accounts or
       shows anything from their year before, or **declines**, which takes them off it and
       tells its owner in Activity. A filer is on one tax book a year: naming one already a
       filer on a book of the year, or accepting a second, is refused, naming the other
       (*You are a filer on 2025's tax book with John*); an invitation not yet accepted blocks
       nothing.
    2. **Accounts counted**: the filers' own accounts, each counted once even when the filers
       share it with each other. A filer can add an account they can see (a custodial account
       in a child's name) or leave one out, and the panels say what was left out. An added
       account counts whole, whoever owns it (its sales and their wash sales among them), and
       only while the filer who added it can still see it.
    3. **Helping**: the filers hold the tax book as its owners, and any of them changes its
       sharing. Anyone else sees it only through a share: to users and groups, or, read only,
       to named people on a linked server, such as a preparer with a server of their own
       (S10.3.3). A user who helps prepare the return, such as a grown child or a preparer with
       an account here, gets **write**: they can edit filings, attach documents and resolve
       issues, but not add accounts, delete the tax book or change its sharing.
    4. **New tax book**, started from last year (a choice it keeps), copies the accounts and
       dependents from the year before, and turns last year's received documents into this
       year's expected ones (S8.16), once every filer of the new book has accepted it. Last
       year's book is, for each filer, the one they were an accepted filer of: one book, or two
       after filing separately, each copied from. Not started from last year, nothing is
       copied or expected.
    5. **Dependents**: the people the filers claim for the year, chosen from the household's
       people (S10.10) and listed as S10.10.7 orders them, children oldest first. MoolaKata
       doesn't decide who qualifies (S8.18); dependents feed the panels, the checklist and a
       few flags.
       1. **Each** has how they are claimed (*qualifying child* or *qualifying relative*,
          suggested from the family tree: a child or grandchild under 19, or under 24 and a
          student), the months they lived with the filers, a *full-time student* tick, and
          the accounts the book counts that are in their name (a custodial account).
       2. **One tax book a year**: a person claimed on two tax books for the same year is
          flagged on both, without saying whose the other is. A dependent can still have a tax
          book of their own, which notes that they are claimed on another.
       3. **What they feed**: each one's age on Dec 31 in Deductions and credits (S8.7),
          with who is under 17, who is under 13, and who ages out this year; a dependent
          student's 1098-T and 529 withdrawals in Education (S8.10); their expected documents
          in the checklist (S8.8), such as a student's 1098-T or, when childcare was paid for
          one under 13, a childcare provider's statement; and a dependent child's unearned
          income (interest, dividends and gains) in the accounts in their name flagged when it
          passes the year's threshold for Form 8615, from the tax tables (S16.11).
       4. **A new tax book** copies them a year older, and leaves out anyone past a
          qualifying child's age who isn't claimed as a relative, saying whom: its Dependents
          card names them to every filer (*Left out from last year: Sam Doe and Tom Doe, past a
          qualifying child's age*), worked out from last year's books, until the book claims
          them.
       5. **Their relation** to the filers on Dec 31 is one word, the same in the list and
          when choosing: the first filer's, unless only the other filer's is a descendant (a
          stepdaughter of one filer and a daughter of the other is a *daughter*).
15. **Filings**: one per return: federal (Form 1040), a state's or a locality's. An
    **amended return** is a filing of its own that names the one it amends, and is filed no
    earlier than it: an amendment's filing day before its original's is refused, and so is
    an original's moved after its amendment's, naming that day. Each filing has:
    1. the jurisdiction, the form, and the **filing status** as typed (MoolaKata never
       chooses it);
    2. who prepared it, and how it was sent (e-file or paper);
    3. its **progress** (not started, in progress, filed, accepted or rejected), the due date
       (federal from Settings › Tax Tables, moved past a Saturday, a Sunday or a legal
       holiday, federal or the District of Columbia's Emancipation Day as observed, IRC
       §7503; others typed), an **extension** (date filed, new due date), the date filed,
       and the confirmation or submission number. A return or an extension is never filed
       on a day not come: a date filed after the filer's today (in their time zone, S14.9.5)
       is refused (R3.11);
    4. the **result**: the refund or the amount owed, matched to the transaction that paid or
       received it (nothing due, or not known yet, has neither), and any overpayment applied
       to the next year;
    5. the **estimated payments** for its jurisdiction, by quarter, matched to transactions
       (S8.7);
    6. its **documents** (S8.16.2): the forms as filed, and what the tax authority sent.

    A filing past its due date that is not filed and has no extension shows in the
    Dashboard's *Needs attention*.

    **Changed after filing.** An edit made anyway to a closed year (S2.8.3) is listed in the
    tax book's Issues (S8.4) and in the Dashboard's *Needs attention*, with how much the
    realized gains moved since the federal return was filed and in which accounts
    (*Realized gains changed by +$412.50 after the federal return was filed: Brokerage, 2
    edits*). It stays until a filer or a helper with write adds an amended federal return,
    which settles every change made before it, or chooses **No amendment needed**, which
    settles them with their name and the day. A later edit made anyway, once the year is
    closed again (S2.8.1), is listed afresh. The tax book also keeps its realized gains by
    account as they were when the federal return closed the year (filed or accepted, or an
    amended one filed): a difference from them that no change recorded here explains (a rule
    corrected since, a backup restored) is listed in the Issues on its own, with the accounts
    it is in, so the return can be checked.
16. **Tax documents**: each has its form, who issued it, the account it is for (if any, a
    filed one's too), notes, and its file, which is kept as a document (S9) with the same
    storage and protection. One kept opens to change any of these, its file given later among
    them, or to remove it; a filer or a helper with write changes one another filer attached
    a file to.
    1. **Received**, kept in the tax book: W-2s, 1099s, 1098s, 1095s, K-1s, 5498s and
       property-tax bills. They make up the checklist of S8.8, expected from the accounts
       held and last year's documents, each received or missing: **Attach…**, a row action
       (S12.20.19), adds a missing one, and is shown off once it is received.
    2. **Filed**, kept in a filing: the return as filed with its schedules, the e-file
       acknowledgment, an extension, the preparer's copy and worksheets, and what the tax
       authority sends, such as notices, letters, the reply and transcripts. MoolaKata
       doesn't produce these. It keeps them because next year's preparation often needs
       them.
17. **Carried forward**: on each filing, the figures next year needs, typed from the filed
    return: adjusted gross income (needed to sign next year's e-filed return), total tax, the
    overpayment applied, capital-loss carryovers (short and long term), the Form 8606 basis,
    and charitable-contribution carryovers; the refund or amount owed is the filing's own
    result (S8.15.4). The next tax book shows them, the result among them, under **From last
    year**, from each of last year's books (S8.14.4) with whose it
    was. It also puts the capital-loss carryover in its Summary and the 8606 basis in the
    backdoor-Roth figures (S8.6), and shows last year's total tax beside the estimated
    payments: joint after separate, the two returns' carryovers and total tax are added, and
    each filer's 8606 basis stays their own. A joint return carries an 8606 basis for each of
    its filers, typed apart, since each files their own Form 8606. Separate after joint, the joint return's figures
    show marked *joint*; splitting its carryover is the filers' to decide (S8.18), so each book
    counts the share its filer types, none until then, and, when the joint return carries a
    loss forward (more than 0), its Issues ask for it. A book has one share: when both its
    filers bring a joint return to split, the share they type is of both, counted once.
18. **What MoolaKata does not do**: compute the tax owed, choose a filing status, apply state
    rules, or decide questions of judgment (substantially identical, cost-basis elections).
    It shows the numbers and their sources.
19. **Bitcoin network fees**: paying a network fee in bitcoin disposes of that bitcoin, and
    is recorded as a **sale** of the fee's sats at their market value that day, taken from
    the lots like any sale (by the account's lot method), its small gain or loss in the Form
    8949 rows; until that day has a price of bitcoin, the sale and its fee wait at $0
    (S1.6.2.6). This is the common reading and the default; a tax book's settings (chosen with
    it, and changed later) can treat fees on transfers between the owner's own accounts as not
    taxed instead, for a preparer who reads it so: those sales leave Form 8949, their basis
    going with them. The exports say which was used.
