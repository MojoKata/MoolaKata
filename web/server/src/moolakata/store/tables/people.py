"""People and their relationships (requirements S10.10), the gift plans their givers keep for
them (S7.7), and the gifts given them or received from them (S7.8). A 529's
beneficiary is a person (S1.8.1)."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    Text,
    func,
    text,
)

from ..sortings import folded, ranked, unknown_last
from ..types import Cents, Day, Dec, UtcTimestamp
from ._base import Seen, pairs, record, unique_live

# Someone in the household's life: every user is one (User.personId), and so are people who
# never sign in. Seen by every local user unless `private` (S10.10.2).
Person = record(
    "Person",
    "Persn",
    # Who added it: for a user's own person, who made the user (System for the first admin and
    # a linked server's users, S10.1.10).
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),
    Column("name", Text, nullable=False),
    Column("sex", Text, nullable=False),
    # The birthday: the year is optional, for their age.
    Column("birthMonth", Integer),
    Column("birthDay", Integer),
    Column("birthYear", Integer),
    Column("diedOn", Day),
    Column("private", Boolean, nullable=False, server_default=text("0")),
    CheckConstraint("sex IN ('male', 'female')", name="sex"),
    CheckConstraint('"birthMonth" IS NULL OR "birthMonth" BETWEEN 1 AND 12', name="birth_month"),
    CheckConstraint('"birthDay" IS NULL OR "birthDay" BETWEEN 1 AND 31', name="birth_day"),
    Index("ix_Person_name", "name"),
    seen=Seen.rule("person", "PnShr"),
    sortings={
        "default": (folded("name"), "id"),
        "couple": (ranked("sex", "male", "female"), folded("name"), "id"),
        "oldest first": (
            unknown_last("birthYear"),
            unknown_last("birthMonth"),
            unknown_last("birthDay"),
            folded("name"),
            "id",
        ),
    },
)

# A dated link between two people (S10.10.4). A child runs from the parent (person1) to the
# child (person2); the others run both ways, with person1Id < person2Id.
Relationship = record(
    "Relationship",
    "Rltn",
    Column("person1Id", Text, ForeignKey("Person.id"), nullable=False),
    Column("person2Id", Text, ForeignKey("Person.id"), nullable=False),
    Column("relation", Text, nullable=False),
    Column("label", Text),  # family's: godmother
    Column("fromDate", Day),
    Column("toDate", Day),  # empty while it holds
    # A spouse's confirmations, by each of the two (S10.10.4): until both are set, the marriage
    # counts for gifts only. Empty for the other relations.
    Column("confirmed1At", UtcTimestamp),
    Column("confirmed2At", UtcTimestamp),
    CheckConstraint(
        "relation IN ('spouse', 'couple', 'child', 'friend', 'colleague', 'family')",
        name="relation",
    ),
    CheckConstraint('"person1Id" <> "person2Id"', name="two_people"),
    CheckConstraint('relation = \'child\' OR "person1Id" < "person2Id"', name="ordered"),
    CheckConstraint(
        '"toDate" IS NULL OR "fromDate" IS NULL OR "toDate" >= "fromDate"', name="dates"
    ),
    # Only a family relation is named by a label (S10.10.4).
    CheckConstraint("label IS NULL OR relation = 'family'", name="label"),
    Index("ix_Relationship_person2Id", "person2Id"),
    seen=Seen.rule(),
    sortings={"default": ("relation", "fromDate", "id"), "entered first": ("createdAt", "id")},
)
unique_live(Relationship, "person1Id", "person2Id", "relation", "fromDate")

# A gift plan (S7.7.1): for one occasion, which sets its date (a birthday's and a wedding's come
# from its people, a holiday's from the shipped list, a custom one's here), with its lead time
# and notes. Its givers plan it together for its receivers; it is shared with no one (S7.7.5).
GiftPlan = record(
    "GiftPlan",
    "GfPln",
    Column("occasion", Text, nullable=False),
    Column("holiday", Text),  # a holiday plan's key
    Column("name", Text),  # a custom plan's
    Column("month", Integer),  # a custom plan's date
    Column("day", Integer),
    Column("year", Integer),  # the year a custom occasion began, when known
    Column("leadDays", Integer, nullable=False, server_default=text("14")),
    Column("notes", Text),
    # Whether its gifts' documents go to its linked readers, by kind: its receipts, and every
    # other kind (S11.5.1).
    Column("includeReceipts", Boolean, nullable=False, server_default=text("0")),
    Column("includeDocuments", Boolean, nullable=False, server_default=text("0")),
    CheckConstraint("occasion IN ('birthday', 'wedding', 'holiday', 'custom')", name="occasion"),
    CheckConstraint("(occasion = 'holiday') = (holiday IS NOT NULL)", name="holiday"),
    CheckConstraint("(occasion = 'custom') = (name IS NOT NULL)", name="name"),
    CheckConstraint(
        "CASE WHEN occasion = 'custom' THEN month BETWEEN 1 AND 12 AND day BETWEEN 1 AND 31 "
        "ELSE month IS NULL AND day IS NULL AND year IS NULL END",
        name="date",
    ),
    CheckConstraint('"leadDays" BETWEEN 0 AND 120', name="lead_days"),
    seen=Seen.rule(creates="anyone"),
    sortings={"default": ("createdAt", "id")},
)

# A plan's givers (S7.7.5): local users, and groups whose members give while in them.
GiftPlanGivers = pairs(
    "GiftPlanGivers",
    Column("planId", Text, ForeignKey("GiftPlan.id", ondelete="CASCADE"), nullable=False),
    Column("userId", Text, ForeignKey("User.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("planId", "userId"),
    Index("ix_GiftPlanGivers_userId", "userId"),
    sortings={"default": ("createdAt", "planId", "userId")},
)
GiftPlanGroups = pairs(
    "GiftPlanGroups",
    Column("planId", Text, ForeignKey("GiftPlan.id", ondelete="CASCADE"), nullable=False),
    Column("groupId", Text, ForeignKey("Group.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("planId", "groupId"),
    Index("ix_GiftPlanGroups_groupId", "groupId"),
    sortings={"default": ("createdAt", "planId", "groupId")},
)

# The people a plan is for (S7.7.1); a deleted person leaves it (S7.8.6).
GiftPlanReceivers = pairs(
    "GiftPlanReceivers",
    Column("planId", Text, ForeignKey("GiftPlan.id", ondelete="CASCADE"), nullable=False),
    Column("personId", Text, ForeignKey("Person.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("planId", "personId"),
    Index("ix_GiftPlanReceivers_personId", "personId"),
    sortings={"default": ("createdAt", "planId", "personId")},
)

# Users of a linked server who read a plan (S7.8.5, S11.5).
GiftPlanReaders = pairs(
    "GiftPlanReaders",
    Column("planId", Text, ForeignKey("GiftPlan.id", ondelete="CASCADE"), nullable=False),
    Column("userId", Text, ForeignKey("User.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("planId", "userId"),
    Index("ix_GiftPlanReaders_userId", "userId"),
    sortings={"default": ("createdAt", "planId", "userId")},
)

# A plan's budget from a year, or one receiver's within it (`personId`), until a later one for
# the same; an empty amount is none from that year (S7.7.4).
GiftBudget = record(
    "GiftBudget",
    "GfBdg",
    Column("planId", Text, ForeignKey("GiftPlan.id", ondelete="CASCADE"), nullable=False),
    Column("personId", Text, ForeignKey("Person.id", ondelete="CASCADE")),
    Column("year", Integer, nullable=False),
    Column("amount", Cents),
    CheckConstraint("amount IS NULL OR amount >= 0", name="amount"),
    Index("ix_GiftBudget_planId", "planId"),
    Index("ix_GiftBudget_personId", "personId"),
    seen=Seen.child("planId"),
    sortings={"default": ("year", "createdAt", "id")},
)
Index(
    "ux_GiftBudget_planId_person_year",
    GiftBudget.c.planId,
    func.coalesce(GiftBudget.c.personId, ""),
    GiftBudget.c.year,
    unique=True,
    sqlite_where=text("NOT deleted"),
)

# A gift, from idea to given, for one or more people (S7.8.1): within a plan (`planId`), whose
# occasion is the plan's, or direct, with an occasion of its own or none; or one received from
# someone (S7.8.3). An idea has no year; every other status has one (S7.8.2).
Gift = record(
    "Gift",
    "Gift",
    Column("ownerId", Text, ForeignKey("User.id"), nullable=False),  # its maker
    Column("planId", Text, ForeignKey("GiftPlan.id", ondelete="CASCADE")),
    # A direct gift's: birthday, wedding, holiday:<key> or custom (named); none within a plan.
    Column("occasion", Text),
    Column("occasionName", Text),  # a custom occasion's name
    Column("occasionYear", Integer),  # the gift's year
    Column("description", Text, nullable=False),
    Column("status", Text, nullable=False, server_default=text("'idea'")),
    Column("cost", Cents),
    Column("transactionId", Text, ForeignKey("Transaction.id", ondelete="SET NULL")),
    Column("store", Text),  # where it was bought
    Column("link", Text),
    Column("notes", Text),
    Column("cash", Boolean, nullable=False, server_default=text("0")),  # money, for Form 709
    Column("thankYou", Boolean, nullable=False, server_default=text("0")),  # a received one's
    CheckConstraint("status IN ('idea', 'planned', 'bought', 'given', 'received')", name="status"),
    CheckConstraint("(status = 'idea') = (\"occasionYear\" IS NULL)", name="year"),
    CheckConstraint(
        "\"planId\" IS NULL OR (occasion IS NULL AND status <> 'received')", name="plan"
    ),
    CheckConstraint(
        "(coalesce(occasion, '') = 'custom') = (\"occasionName\" IS NOT NULL)",
        name="occasion_name",
    ),
    Index("ix_Gift_ownerId", "ownerId"),
    Index("ix_Gift_planId", "planId"),
    seen=Seen.rule(),
    sortings={"default": ("createdAt", "id"), "by description": (folded("description"), "id")},
)

# A document's line a gift's cost is made of, and how many of it (S7.8.9): another gift from the
# same document is offered only what is left, and a re-reading keeps the line (S9.8.6).
GiftLine = record(
    "GiftLine",
    "GfLin",
    Column("giftId", Text, ForeignKey("Gift.id", ondelete="CASCADE"), nullable=False),
    Column("lineId", Text, ForeignKey("DocumentLine.id", ondelete="CASCADE"), nullable=False),
    Column("quantity", Dec, nullable=False),
    Index("ix_GiftLine_lineId", "lineId"),
    seen=Seen.child("giftId"),
    sortings={"default": ("createdAt", "id")},
)
unique_live(GiftLine, "giftId", "lineId")

# Who a gift is for, or for a received one, who it came from.
GiftPersons = pairs(
    "GiftPersons",
    Column("giftId", Text, ForeignKey("Gift.id", ondelete="CASCADE"), nullable=False),
    Column("personId", Text, ForeignKey("Person.id"), nullable=False),
    PrimaryKeyConstraint("giftId", "personId"),
    Index("ix_GiftPersons_personId", "personId"),
    sortings={"default": ("createdAt", "giftId", "personId")},
)

# The users a received gift came to (S7.8.3): its recorder and any who got it with them.
GiftReceivers = pairs(
    "GiftReceivers",
    Column("giftId", Text, ForeignKey("Gift.id", ondelete="CASCADE"), nullable=False),
    Column("userId", Text, ForeignKey("User.id"), nullable=False),
    PrimaryKeyConstraint("giftId", "userId"),
    Index("ix_GiftReceivers_userId", "userId"),
    sortings={"default": ("createdAt", "giftId", "userId")},
)
