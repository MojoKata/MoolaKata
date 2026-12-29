# Email (SMTP)

How this server sends its emails: invitations, password resets, sign-up links and decisions, alerts.
Until a host is set, each email is written to the `mail` folder in the data directory instead, in
the clear, and listed here for an admin to pass its link on.

Emails go out in the background, so nothing waits on the mail server. Each waits in the
**outbox**, in the database, which is encrypted, and Courier, the service beside this
server that makes its calls to the internet, sends it through the mail server and says how it
went. Courier writes every email from its own fixed wording, its subject starting with
*MoolaKata ·*, and sends links only to this server's public URL as it first mailed it: after
the public URL changes, pair Courier again (Settings › Courier) for emails with links to go. Pair and confirm Courier in Settings › Courier first: until then emails wait for it, and
the password cannot be typed.

![Settings: Email](shots/settings-email.png)

## Host {#smtp-host}

The mail server's name, such as your email provider's SMTP server or a relay on your network.
Courier reaches only this host for email. Changing it asks for your password again and clears
the stored SMTP password, so it is never sent to the new host: type it again for that host.

## Port {#smtp-port}

587 for STARTTLS, 465 for TLS, 25 for a plain relay.

## Security {#smtp-security}

**STARTTLS** (on port 587) and **TLS** (on 465) encrypt the connection and check the server's
certificate. **None** sends in the clear: only for a relay on your own network that needs no
sign-in. Your password is never sent unencrypted, so a username or password with **None** is
refused at Save.

## Username {#smtp-username}

The account to sign in to the mail server with, often an email address. Signing in needs STARTTLS
or TLS, and the username's password: a username with no password is refused at Save. Leave it
empty for a relay that needs none; emptying it clears the stored password too.

## Password {#smtp-password}

Kept by Courier, never by this server. Type it and **Save**: your browser seals it for Courier
and the host this save names, so a new host and its password are saved together, or neither is;
only the sealed box is sent, which this server cannot open. The pill says where it stands:
*set*, its tooltip saying when, by whom and for which host; *waiting*, until Courier takes it at
its next check, within a minute; *set elsewhere*, for a host the section no longer names, to
enter again; *refused*, when Courier could not take it; *not set*. It is never shown again, and
a new one replaces it. Courier must be paired and confirmed first. Many providers want an app
password rather than your own. Your password is asked again when it was given over 10 minutes
ago.

## From address {#smtp-from}

The sender emails show, such as `Doe Household <money@example.com>`. Your provider may insist it matches
the username.

## Most emails a day {#mail-daily-most}

How many emails Courier sends in any 24 hours: a whole number from 1 to 200, 200 by default.
Courier never sends more than 200 in a day, whatever is set here, so this can only lower it. Past
it the rest wait in the outbox until the day's count allows, and admins are alerted.

## Send Test Email

Sends one to your own address now, through Courier and the saved settings, and says what failed
if it could not.

## Outbox {#outbox}

Each email this server sends, by who it is for, its kind (*Invitation*, *Password reset*, …) and
when it was queued, never what it says: its words are Courier's alone.

- **waiting**: not sent yet, with its tries and the next one in its tooltip after a try that failed
  for a reason that passes (the mail server put it off, or did not answer). It is tried again
  every five minutes, until its link expires, or for a day when it has no link. Its tooltip says
  **Waiting for Courier** while Courier is locked, out of reach or not paired: no try is counted.
- **sent**: the mail server took it, with its reply in the tooltip.
- **failed**: the mail server refused it outright, or its time ran out, with the reason in its
  tooltip. Only who it was for, its kind and the error are kept.

Sent and failed emails stay listed for a week. Courier sends at most the **Most emails a day**:
past that the rest wait until the day's count allows, and admins are alerted.

## Written to the mail folder {#written-emails}

The emails written while no host was set, newest first: who each is for, its subject and when.
Courier writes each one from its template, within a minute while it is paired; until then, or
with no Courier at all, an email shows its kind in place of its subject. The eye at the end of
its row shows one, links and all, after your password: as Courier wrote it, or its kind, who it
is for and the values it was made from, the link among them. A link in it signs someone in or
resets a password. Each file is removed once its link has expired: a password reset's after an
hour, an invitation's after a week, the others' after a day.
