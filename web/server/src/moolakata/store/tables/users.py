"""Users, groups, sessions and one-time tokens (requirements S10.1, S13.7.1)."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Text,
    text,
)

from ... import ids
from ..sortings import folded
from ..types import Day, UtcTimestamp
from ._base import Seen, done_by, exception, pairs, record, unique_live, versioned

User = record(
    "User",
    "User",
    Column("username", Text, nullable=False),
    Column("displayName", Text, nullable=False),
    Column("email", Text),
    Column("active", Boolean, nullable=False, server_default=text("1")),
    # A password is set from an invitation or the welcome (S10.1.2); until then, none. The hash
    # is made again at a sign-in, held by no draft and watched by none: a change of password
    # moves the version with when it was changed (schema.md §2).
    Column("passwordHash", Text, info=versioned(None)),
    Column("passwordChangedAt", UtcTimestamp),
    Column("avatar", Text),
    # The one in effect now, kept from the time zones' records (S14.9.2), which drafts hold:
    # watched by none (schema.md §2).
    Column("timeZone", Text, nullable=False, server_default=text("'auto'"), info=versioned(None)),
    # Their person (S10.10.1): name, sex, birthday and relationships. System has none: it is
    # no one in the household's life (S10.1.10).
    Column(
        "personId",
        Text,
        ForeignKey("Person.id", use_alter=True, name="fk_User_personId_Person"),
    ),
    Column("alertEmails", Text, nullable=False, server_default=text("'daily'")),
    # How bitcoin amounts are shown to them: BTC or sats (S1.6.4).
    Column("bitcoinUnit", Text, nullable=False, server_default=text("'btc'")),
    # What signing in keeps (S10.1): held by no draft and watched by none, so a sign-in on
    # another device never makes an open Profile stale (schema.md §2).
    Column("lastSignInAt", UtcTimestamp, info=versioned(None)),
    Column("reactivationAskedAt", UtcTimestamp),
    # Two-step sign-in (S10.1.6): on since this time. Its TOTP seed is a secret (S14.4); the
    # last step a code was accepted for, so a code is never accepted twice: kept by signing in,
    # watched by none, as turning it on or off moves the version with `twoStepAt`.
    Column("twoStepAt", UtcTimestamp),
    Column("totpLastStep", Integer, info=versioned(None)),
    # The addresses this user signed in from in the last 30 days, JSON {address: when}, so a
    # sign-in from a new one is noticed by email (S10.1.9): signing in's, watched by none.
    Column(
        "recentAddresses", Text, nullable=False, server_default=text("'{}'"), info=versioned(None)
    ),
    # When the last daily summary of alerts was sent (S12.11.5): the summary's own, watched by
    # none, so an open Profile isn't made stale by it (schema.md §2).
    Column("alertSummaryAt", UtcTimestamp, info=versioned(None)),
    # A user of a linked server (S10.3.3.1): its link, and its id there. It never signs in here,
    # so it has no password or two-step sign-in.
    Column("linkId", Text, ForeignKey("Link.id", use_alter=True, name="fk_User_linkId_Link")),
    Column("remoteId", Text),
    # The budget they follow; the others they can see are scenarios (S7.12).
    Column(
        "activeBudgetId",
        Text,
        ForeignKey(
            "Budget.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_User_activeBudgetId_Budget",
        ),
    ),
    CheckConstraint("\"alertEmails\" IN ('each', 'daily', 'none')", name="alert_emails"),
    CheckConstraint("\"bitcoinUnit\" IN ('btc', 'sats')", name="bitcoin_unit"),
    CheckConstraint(
        '"linkId" IS NULL OR ("passwordHash" IS NULL AND "twoStepAt" IS NULL '
        'AND "remoteId" IS NOT NULL)',
        name="remote",
    ),
    # System never signs in: no password, two-step, email or link (S10.1.10).
    CheckConstraint(
        f"(id = '{ids.SYSTEM}') = (\"personId\" IS NULL) AND (id != '{ids.SYSTEM}' OR "
        '("passwordHash" IS NULL AND "twoStepAt" IS NULL AND email IS NULL '
        'AND "linkId" IS NULL))',
        name="system",
    ),
    seen=Seen.rule(),
    sortings={"default": (folded("displayName"), "id")},
)
# Usernames and emails are unique among this server's own users; a linked server's users are
# told apart by their link (S10.3.3.1).
Index(
    "ux_User_username",
    User.c.username,
    unique=True,
    sqlite_where=text('NOT deleted AND "linkId" IS NULL'),
)
Index(
    "ux_User_email",
    User.c.email,
    unique=True,
    sqlite_where=text('NOT deleted AND "linkId" IS NULL'),
)
unique_live(User, "personId")
Index(
    "ux_User_linkId_remoteId",
    User.c.linkId,
    User.c.remoteId,
    unique=True,
    sqlite_where=text("NOT deleted"),
)

Group = record(
    "Group",
    "Group",
    Column("name", Text, nullable=False),
    Column("active", Boolean, nullable=False, server_default=text("1")),
    # The built-in Admins group: membership is what makes an admin (S10.1.8).
    Column("builtIn", Text),
    # The built-in groups (S10.1.8): Admins, and Everyone, every local user by being one.
    CheckConstraint(
        "\"builtIn\" IS NULL OR \"builtIn\" IN ('admins', 'everyone')", name="built_in"
    ),
    seen=Seen.rule(),
    sortings={"default": (folded("name"), "id")},
)
unique_live(Group, "name")

UserGroups = pairs(
    "UserGroups",
    Column("userId", Text, ForeignKey("User.id", ondelete="CASCADE"), nullable=False),
    Column("groupId", Text, ForeignKey("Group.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("userId", "groupId"),
    sortings={"default": ("createdAt", "userId", "groupId")},
)

Session = exception(
    "Session",
    "sessions are removed when they end or expire (§4.4.1)",
    Column("tokenHash", Text, nullable=False, unique=True),
    Column("userId", Text, ForeignKey("User.id"), nullable=False),
    Column("createdAt", UtcTimestamp, nullable=False),
    Column("lastSeenAt", UtcTimestamp, nullable=False),
    Column("expiresAt", UtcTimestamp, nullable=False),
    # When the password was last given in this session, for re-authentication (S13.7.2).
    Column("authAt", UtcTimestamp, nullable=False),
    Column("address", Text),  # the client's address at sign-in (S10.1.9)
    Column("admin", Boolean, nullable=False, server_default=text("0")),
    Index("ix_Session_userId", "userId"),
    prefix="Sessn",
    seen=Seen.server(),
    not_figures="sign-ins, written on every request",
    sortings={"default": ("-lastSeenAt", "-id")},
)

OneTimeToken = exception(
    "OneTimeToken",
    "one-time tokens are removed when used or expired (§4.4.1)",
    Column("tokenHash", Text, nullable=False, unique=True),
    Column("purpose", Text, nullable=False),
    Column("userId", Text, ForeignKey("User.id"), nullable=False),
    Column("data", Text),
    Column("createdAt", UtcTimestamp, nullable=False),
    Column("expiresAt", UtcTimestamp, nullable=False),
    CheckConstraint(
        "purpose IN ('invitation', 'reset', 'email-change', 'two-step')", name="purpose"
    ),
    Index("ix_OneTimeToken_userId", "userId"),
    prefix="OTTkn",
    seen=Seen.server(),
    not_figures="one-time sign-in and invitation tokens",
    sortings={"default": ("createdAt", "id")},
)

# Ten per user, each usable once in place of a two-step code (S10.1.6).
RecoveryCode = exception(
    "RecoveryCode",
    "two-step recovery codes are removed when used or replaced (§4.4.1)",
    Column("codeHash", Text, nullable=False, unique=True),
    Column("userId", Text, ForeignKey("User.id"), nullable=False),
    Column("createdAt", UtcTimestamp, nullable=False),
    Index("ix_RecoveryCode_userId", "userId"),
    prefix="RCode",
    seen=Seen.server(),
    not_figures="two-step recovery codes",
    sortings={"default": ("createdAt", "id")},
)

# A person's request for an account (S10.1.4): confirmed by an emailed link, then approved or
# rejected by an admin. Approval makes the User; the request stays as the record of it, its
# password hash cleared once it is decided or lapses (schema.md §4.4.1).
SignupRequest = record(
    "SignupRequest",
    "Sgnup",
    Column("displayName", Text, nullable=False),
    Column("username", Text, nullable=False),
    Column("email", Text, nullable=False),
    Column("passwordHash", Text),
    Column("sex", Text, nullable=False),  # for their person (S10.10.1)
    Column("status", Text, nullable=False, server_default=text("'confirming'")),
    # The emailed link's token, as its hash, until it is opened.
    Column("confirmTokenHash", Text),
    Column("confirmBy", UtcTimestamp, nullable=False),
    Column("confirmedAt", UtcTimestamp),
    Column("decidedAt", UtcTimestamp),
    Column("decidedById", Text, ForeignKey("User.id")),
    Column("userId", Text, ForeignKey("User.id")),
    CheckConstraint("status IN ('confirming', 'waiting', 'approved', 'rejected')", name="status"),
    CheckConstraint("sex IN ('male', 'female')", name="sex"),
    done_by("decidedAt", "decidedById", "decided_by"),
    Index("ix_SignupRequest_confirmTokenHash", "confirmTokenHash"),
    seen=Seen.admin(),
    sortings={"default": ("confirmedAt", "id")},
)

# A user's read-only token for the MCP endpoint (S10.9.1): shown once, kept as a hash of its
# secret part. Revoking it deletes it (soft, so Activity still names it).
# A user's time zones over time (S14.9.2): each in effect from 00:00 of its date, in itself,
# until the next; before the first, the first. `User.timeZone` is the one in effect now. A
# bitcoin transaction is dated in the one in effect at its moment (S1.6.2.6.1).
UserTimeZone = record(
    "UserTimeZone",
    "UsrTz",
    Column("userId", Text, ForeignKey("User.id"), nullable=False),
    Column("timeZone", Text, nullable=False),  # a zone's name, or "auto": the server's
    Column("since", Day, nullable=False),
    seen=Seen.per_user("userId"),
    sortings={"default": ("since", "id")},
)
unique_live(UserTimeZone, "userId", "since")

AccessToken = record(
    "AccessToken",
    "Token",
    Column("userId", Text, ForeignKey("User.id"), nullable=False),
    Column("name", Text, nullable=False),
    Column("scope", Text, nullable=False),  # all, or chosen
    Column("items", Text, nullable=False, server_default=text("'[]'")),  # chosen: kind and id
    Column("secretHash", Text, nullable=False),
    Column("expiresAt", UtcTimestamp, nullable=False),
    Column("lastUsedAt", UtcTimestamp),
    CheckConstraint("scope IN ('all', 'chosen')", name="scope"),
    Index("ix_AccessToken_userId", "userId"),
    seen=Seen.per_user("userId"),
    sortings={"default": ("-createdAt", "-id")},
)
