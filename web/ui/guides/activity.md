# Activity

What happened, newest first: who changed what. It never names an amount.

![Activity](shots/activity.png)

## Filter {#filter}

Each column's **⋮** has **Filter**. **When** keeps a day, days before or after one, or a period
(*Last 7 days*), each day as your time zone has it. **Affected** keeps what you check, grouped
by kind: checking *Accounts* keeps everything about any account, and its submenu one account
alone. **Action** matches what you type against the kind of change (*categorised*, *signed in*)
and the name of what it is about, not its details. **Negate** keeps the rest.

## Affected

What the change is about, as it is named now: an account, a person, a group. A dash where it is
about none.

## Who

The person who did it, or **System** for what MoolaKata does on its own: a scheduled task, a
wallet's sync, what a linked server did. What someone did through something else says so: *Jane,
via MoolaKata Connector (Jane's Schwab login)* for a file the connector posted from her
Connection, *Jane, via access token Claude* for a read by her token, *System, via the host* for a
command run on the host.

## Out of date

The orange ↻ at the list's end: entries this list would show arrived after you started
reading it, or some changed since. The rows you are reading stay where they are; ↻ reads the
list afresh, from its top. A filter changed does that too.
