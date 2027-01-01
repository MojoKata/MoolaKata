# Profile

Your name, email, password, two-step sign-in and how the app shows things to you. **Sign Out**, at
the top right, ends your session in this browser.

![Profile](shots/profile.png)

## Change avatar {#avatar}

An image, made small in your browser before it is saved.

## Display name

Your name as others see it, and your person's in People, gift plans and the family tree. The
name of someone else already here is refused: one person, once.

## Time zone

Times show in it. **Auto** follows the server's. A bitcoin transaction is a moment on the chain: it
is dated in the time zone you were in when it was confirmed.

## Since when? {#since-when}

Asked when you change your time zone: the date the new one is in effect from. **Today**, the usual,
is a move: what came before keeps the time zone it had, and nothing is dated again. An earlier date
is a correction, when you were already there then: bitcoin transactions confirmed from that date on
are dated again in the new time zone, their network fee's sale valued at the new day's price, and a
date you typed yourself stays. When that moves the gains of a year whose return is filed, Save asks
first, and the tax book lists the change. A blank date, one before 1900, or one still to come where
the new time zone is, is refused.

## Sex

Chooses the words for the family tree: wife or husband, mother-in-law or father-in-law.

## Birth date

The day you were born: Apr 12, 1979. For retirement contribution catch-up limits, required minimum
distributions, your age in projections, and your birthday in the household's gift plans.

## Notes

Anything worth keeping about you for the household, free text of up to 20,000 characters: sizes,
what you collect, what to avoid. Seen by the household, and shown on your page in Gifts.

## Alert emails

Whether alerts reach you by email: each one, a daily summary, or none. Alerts always show in
the app; this is only about email.

## Bitcoin in {#bitcoin-unit}

How amounts of bitcoin are shown to you, and typed: **BTC** (0.12345678 BTC) or **sats** (12,345,678
sats). They are kept to the sat either way.

## Relationships

Your spouse, children, friends and colleagues, each from a date and, once over, to a date. Parents,
grandparents, cousins and in-laws are worked out from them. Your spouse on the day of a sale counts
for **wash sales** (a loss sale with a purchase of the same thing within 30 days either side), and
your spouse on the last day of a year for a joint tax book, once either of you has confirmed the
marriage: entering it confirms your side, and one an admin entered shows **Confirm** here. A
marriage is marked **confirmed** once either has confirmed it and it counts for those, or
**waiting** while neither has, when it counts for gifts only. Under **Worked Out from These** are
the relatives found through them. The pencil at a row's end changes its dates, such as a divorce's,
or removes it.

## New email address

It takes effect when you open the link sent to it.

## Your password {#reauth-password}

Asked again when you last gave it more than 10 minutes ago.

## Current password

Your password now.

## New password

At least the minimum length, and not a common password. Changing it signs out your other sessions.

## Two-Step Sign-In {#two-step}

After your password, a code from an authenticator app on your phone, so a stolen password alone
cannot sign in. While it is on, the card shows how many recovery codes are left. **Turn On** shows a
QR code to scan; **New Recovery Codes** replaces the ten codes that sign in when the phone is lost.
Turning it on or off emails you.

## Your password {#two-step-password}

Asked again when you last gave it more than 10 minutes ago.

## Connections {#connections}

Your sign-ins at institutions, kept by the connector and never by this server: each with its
driver (Schwab or OFX Direct Connect), the institution accounts the driver
found, the accounts here it keeps current, and its state from the connector's last report. **New
Connection** starts one; **Sign In Again** or **Change Credentials** gives the connector new ones,
sealed in this browser to its key so this server cannot read them; **Remove** (the click asks again)
turns its accounts' sync off, and the connector deletes its credentials. A connection that needs a
sign-in, as Schwab's does each week, alerts you. **sealed** marks new credentials the connector
has not collected yet. With no connector paired, there are none: an admin pairs one under Settings ›
Connector.

## Access Tokens {#access-tokens}

Let an AI assistant, or another tool that speaks the Model Context Protocol, read your finances at
the MCP endpoint shown. A token reads, never changes anything, and sees only what you can see, or
the accounts and portfolios you chose for it; never secrets, Settings or linked households. Each
shows what it can read, when it expires and when it was last used. **Revoke** stops it at once (the
click asks again first). Its calls are recorded in Activity under its name.

## Ignored Statement Lines {#ignored-statement-lines}

The starts of statement lines you asked to ignore, with **Remember…** when checking a statement, by
institution. **Remove** reads them again from its next statement.

## This Browser {#this-browser}

What this browser keeps for you, and only here: each list's sort and columns as you arranged them,
the theme, the sidebar folded or open. **Reset State** forgets all of it, after asking, and the
page starts again from the defaults. You stay signed in.

## Assumptions {#assumption-set}

Each asset class's expected yearly return and volatility, inflation, a bitcoin model and how runs
draw their returns, kept as named sets so a plan can be seen under more than one outlook. You
start with **My assumptions**, your default. **New Set…**, at the list's end, starts one as a
copy of the set shown; **⋮** renames it, makes it the default, or deletes it. Every projection uses the default unless it
names another set, and the payoff planner uses the default. While the card holds changes, save
or put them back before choosing another set. Long-run figures, not forecasts.

## A set's name {#name}

Your own, one per set: two of yours cannot share a name, and a name cannot be blank.

## Expected return {#expected-return}

The average yearly return you expect of the class, in percent.

## Volatility

How much a year's return swings around it (its standard deviation), in percent. Monte Carlo draws
each year's return from these.

## General inflation (%) {#general-inflation}

For today's dollars and withdrawals that rise with prices. 2.5% by default.

## Education inflation (%) {#education-inflation}

College costs rise faster: 5% by default.

## Income tax rate (%) {#income-tax-rate}

What a retirement's withdrawals from tax-deferred money (a 401(k), 403(b), 457(b) or traditional
IRA) and its RMDs pay in tax, from 0% to 60%: your own figure, 22% until you save one. Left blank,
it is refused.

## Gains tax rate (%) {#gains-tax-rate}

What the gain in a withdrawal from taxable money pays, from 0% to 60%: your own figure, 15% until
you save one. Only the gain's share is taxed: what was paid for the holdings is not. Left blank,
it is refused.

## Bitcoin model

For the bitcoin in your projections: your crypto assumption, or a published model. **Compare
models** shows them side by side with their sources and records. Other coins use the crypto row.
With no bitcoin price on the server yet, no model is used: bitcoin grows by the crypto row.

## Draw Returns {#draw-returns}

How a Monte Carlo run draws each year's returns. **From your assumptions**, the default: each
class on its own, log-normal at its expected return and volatility above. **From past years**: one
whole year of the Span of Years for each year of each run, every class what it returned that year,
so they move together as they did. A class without that year, and international stocks, which
ship none, draw from your assumptions; crypto always follows its bitcoin model. The past years'
returns ship with each release, from 1928, with their sources (Settings › Past Returns).

## Span of Years {#span-of-years}

The past years a run draws from, From and To, each year as likely: the whole of them by default.
A short span draws only the years it holds, its booms or its busts.

## From {#span-from}

The first year drawn, a whole year: no later than To, and no later than the last year shipped.
Left blank, it is refused.

## To {#span-to}

The last year drawn, a whole year: no earlier than From, and no earlier than 1928, the first year
shipped. Left blank, it is refused.
