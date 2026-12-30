"""Maps each entity onto its table (requirements S14.1.2). Imported once, at start."""

from sqlalchemy import Column, event, inspect
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import registry

from .entities import Kept, SoftDeleted, _now
from .entities import accounts as acc
from .entities import assets as asx
from .entities import budgets as bd
from .entities import connector as cn
from .entities import courier as cr
from .entities import documents as rc
from .entities import education as ed
from .entities import giving as gv
from .entities import links as lk
from .entities import prices as pr
from .entities import projections as pj
from .entities import sharing as sh
from .entities import taxes as tx
from .entities.alerts import Alert, AlertState
from .entities.core import Activity, QueuedEmail, Secret, Setting, TaskRun
from .entities.users import (
    AccessToken,
    Group,
    OneTimeToken,
    RecoveryCode,
    Session,
    SignupRequest,
    User,
    UserGroup,
    UserTimeZone,
)
from .tables import (
    accounts,
    activity,
    alerts,
    assets,
    budgets,
    connector,
    core,
    courier,
    documents,
    education,
    giving,
    links,
    loans,
    options,
    people,
    prices,
    projections,
    shares,
    sharing,
    taxes,
    users,
    wallets,
)
from .tables._base import COUNTER, counter_of

mapper_registry = registry()
_done = False


def _map(entity, table, **kw) -> None:
    """Map an entity. A soft-deleting table's `deleted` is generated from `deletedAt` (schema.md
    §4.1), so the ORM never writes it: the entity's property reads it, and in a query it is
    `deletedAt IS NOT NULL`."""
    # `changeSeq` is the triggers' alone (schema.md §8.6): the ORM never reads or writes it.
    stamp = ["changeSeq"] if "changeSeq" in table.c else []
    if not table.info.get("softDelete"):
        mapper_registry.map_imperatively(entity, table, exclude_properties=stamp, **kw)
        return
    mapper_registry.map_imperatively(entity, table, exclude_properties=["deleted", *stamp], **kw)
    entity.deleted = hybrid_property(
        SoftDeleted.deleted.fget, expr=lambda cls: cls.deletedAt.is_not(None)
    )


def _versioned(entity, table) -> None:
    """A table written only within a person's save (schema.md §2): its version is the lock a
    save is checked against. `_touch` moves it, only when a field it governs changes."""
    _map(entity, table, version_id_col=table.c.version, version_id_generator=False)


# The tables the server writes in the background, outside a person's save (schema.md §2): the
# version counts their saves and locks nothing, so a background write never fails on it.
COUNTED: set[type] = set()


def _counted(entity, table) -> None:
    COUNTED.add(entity)
    # The count is read back with the save, so a record held after its session has it.
    _map(entity, table, eager_defaults=True)


def map_all() -> None:
    global _done
    if _done:
        return
    _done = True
    # The daily alert summary (S12.11.5) and the hourly exchange's linked users (S11.4).
    _counted(User, users.User)
    _versioned(UserTimeZone, users.UserTimeZone)
    _versioned(Group, users.Group)
    _versioned(AccessToken, users.AccessToken)
    _map(UserGroup, users.UserGroups)
    _counted(Session, users.Session)
    _counted(OneTimeToken, users.OneTimeToken)
    _counted(RecoveryCode, users.RecoveryCode)
    _counted(SignupRequest, users.SignupRequest)  # the hourly prune's lapsed links (S10.1.4)
    _counted(Alert, alerts.Alert)
    _counted(AlertState, alerts.AlertState)
    for entity, table in (
        (acc.Category, accounts.Category),
        (acc.ImportMapping, accounts.ImportMapping),
        (acc.Rule, accounts.Rule),
        (acc.StatementLayout, accounts.StatementLayout),
        (acc.Loan, loans.Loan),
        (acc.Strategy, options.Strategy),
        (acc.WalletKey, wallets.WalletKey),
        (acc.PayoffPlan, loans.PayoffPlan),
        (tx.TaxBook, taxes.TaxBook),
        (tx.Filing, taxes.Filing),
        (tx.TaxBookDependent, taxes.TaxBookDependent),
        (tx.EstimatedPayment, taxes.EstimatedPayment),
        (tx.TaxDocument, taxes.TaxDocument),
        (gv.GivingPlan, giving.GivingPlan),
        (gv.Organization, giving.Organization),
        (gv.Donation, giving.Donation),
        (ed.Relationship, people.Relationship),
        (ed.GiftPlan, people.GiftPlan),
        (ed.GiftBudget, people.GiftBudget),
        (ed.Gift, people.Gift),
        (ed.GiftLine, people.GiftLine),
        (ed.EducationPlan, education.EducationPlan),
        (ed.Contribution, education.Contribution),
        (ed.QualifiedExpense, education.QualifiedExpense),
        (asx.Item, assets.Item),
        (asx.ItemValuation, assets.ItemValuation),
        (asx.Improvement, assets.Improvement),
        (asx.ResidencePeriod, assets.ResidencePeriod),
        (acc.CorporateAction, accounts.CorporateAction),
        (acc.Split, accounts.Split),
        (acc.Reimbursement, accounts.Reimbursement),
        (acc.Reconciliation, accounts.Reconciliation),
    ):
        _versioned(entity, table)
    # Written by the connector's files as well as a person's save (S18.8); transactions by the
    # bitcoin sync (S1.6.2) and the hourly option expiry (S3.6) too, and transfer matches by
    # the sync's proposals.
    _counted(acc.Import, accounts.Import)
    _counted(acc.ImportLeftOut, accounts.ImportLeftOut)
    # The connector's unpairing, or a new pairing, turns its accounts' syncs off (S18.4.4).
    _counted(acc.Account, accounts.Account)
    # The price refresh's misses (S16.7), the bitcoin sync's coin (S1.6.2), and the symbols
    # and option contracts the connector's files bring in (S18.8).
    _counted(acc.Instrument, accounts.Instrument)
    _counted(acc.OptionContract, options.OptionContract)
    # A closed year's gains moved by any write of the server's own, recorded on its book (S2.8).
    _counted(tx.TaxBookChange, taxes.TaxBookChange)
    _counted(ed.Person, people.Person)  # a linked user's own, kept by the exchange (S11.4)
    _counted(acc.Transaction, accounts.Transaction)
    _counted(acc.Anchor, accounts.Anchor)
    _counted(acc.HoldingCheck, accounts.HoldingCheck)
    _counted(acc.TransferMatch, accounts.TransferMatch)
    _counted(acc.Lot, accounts.Lot)
    _counted(acc.Holding, accounts.Holding)
    _versioned(acc.Tag, accounts.Tag)
    _map(acc.TransactionTag, accounts.TransactionTags)
    _map(acc.RuleTag, accounts.RuleTags)
    _versioned(acc.LotPick, accounts.LotPick)
    _counted(pr.PriceSource, prices.PriceSource)  # the price refresh's run (S16.7)
    _counted(pr.Price, prices.Price)
    _versioned(pr.TypedPrice, prices.TypedPrice)
    _versioned(pr.WatchedInstrument, prices.WatchedInstrument)
    _counted(pr.Quote, prices.Quote)  # the quote task's (S4.4)
    _versioned(sh.Portfolio, sharing.Portfolio)
    _versioned(sh.AccessClass, shares.AccessClass)
    # A linked server ending its link ends the shares naming its users (S11.6).
    for kind, entity in sh.SHARE_ENTITIES.items():
        _counted(entity, shares.SHARES[kind])
    _map(sh.PortfolioAccount, sharing.PortfolioAccounts)
    _versioned(bd.Budget, budgets.Budget)
    _versioned(bd.BudgetLine, budgets.BudgetLine)
    _versioned(bd.BudgetMove, budgets.BudgetMove)
    _versioned(bd.BudgetReview, budgets.BudgetReview)
    _versioned(bd.BudgetReviewViewer, budgets.BudgetReviewViewer)
    _versioned(bd.BudgetAccount, budgets.BudgetAccount)
    _map(bd.BudgetLeaveOut, budgets.BudgetLeaveOuts)
    _counted(rc.Document, documents.Document)  # the document reader's readings (S9.8.4)
    _counted(rc.DocumentLink, documents.DocumentLink)  # the connector's statements kept (S18.8)
    _counted(rc.DocumentLine, documents.DocumentLine)  # the reader's lines, read again (S9.8.6)
    _map(rc.DocumentTag, documents.DocumentTags)
    _map(ed.GiftPerson, people.GiftPersons)
    _map(ed.GiftReceiver, people.GiftReceivers)
    _map(ed.GiftPlanGiver, people.GiftPlanGivers)
    _map(ed.GiftPlanGroup, people.GiftPlanGroups)
    _map(ed.GiftPlanReceiver, people.GiftPlanReceivers)
    _map(ed.GiftPlanReader, people.GiftPlanReaders)
    _counted(acc.WashSale, options.WashSale)
    _versioned(acc.StrategyLeg, options.StrategyLeg)
    _counted(acc.WalletAddress, wallets.WalletAddress)
    _map(acc.TransactionWalletKey, wallets.TransactionWalletKeys)
    _versioned(tx.TaxBookFiler, taxes.TaxBookFiler)
    _versioned(tx.TaxBookAccount, taxes.TaxBookAccount)
    _map(tx.TaxDependentAccount, taxes.TaxDependentAccounts)
    _versioned(pj.AssumptionSet, projections.AssumptionSet)
    _versioned(pj.Projection, projections.Projection)
    _versioned(pj.TaxFigure, projections.TaxFigure)
    _versioned(pj.ModelFigure, projections.ModelFigure)
    _map(pj.ShownProjection, projections.ShownProjections)
    _versioned(sh.CountedAccount, sharing.CountedAccount)
    _counted(Setting, core.Setting)  # the bitcoin sync's certificate offer (S1.6.2)
    _counted(lk.Link, links.Link)  # the hourly exchange (S11.4)
    # The connector's reports (S18.5).
    _counted(cn.Connector, connector.Connector)
    _counted(cn.Connection, connector.Connection)
    # Courier's status every minute, and the credentials it takes (S19.6, S19.8).
    _counted(cr.Courier, courier.Courier)
    _counted(cr.CourierCredential, courier.CourierCredential)
    _counted(lk.LinkedItem, links.LinkedItem)
    _counted(lk.LinkSent, links.LinkSent)
    _counted(lk.LinkFile, links.LinkFile)
    _versioned(lk.LinkColor, links.LinkColor)
    _counted(lk.Release, links.Release)  # downloads through Courier, in the background
    _counted(Secret, core.Secret)
    _map(TaskRun, core.TaskRun)
    _counted(QueuedEmail, core.QueuedEmail)
    _counted(Activity, activity.Activity)


def set_fields(mapper, target) -> list[Column]:
    """The fields this write sets, to the value they had or not, its counters aside: each one
    set since the record was read or last saved."""
    state = inspect(target)
    out = []
    for prop in mapper.column_attrs:
        col = prop.columns[0]
        if col.name.startswith(COUNTER) or col.table is not mapper.local_table:
            continue
        if prop.key in state.committed_state:
            out.append(col)
    return out


def _changes(state, key: str) -> bool:
    """Whether a field set holds another value than the one it was read with."""
    h = state.attrs[key].history
    return bool(h.added) and not (h.deleted and h.added[0] == h.deleted[0])


@event.listens_for(Kept, "before_update", propagate=True)
def _touch(mapper, connection, target) -> None:
    """A write stamps `updatedAt` and moves each counter governing a field it sets, to the
    value it had or not, by 1, and no other (schema.md §2), so a handler needn't: a field
    nothing watches moves none. A counter moves only when the write changes something it
    governs or the stamp: a same value set in the moment of the last save, under a stopped
    clock, changes neither."""
    written = set_fields(mapper, target)
    if not written:
        return
    state = inspect(target)
    now = _now()
    stamped = state.committed_state.get("updatedAt", target.updatedAt) != now
    changed = {counter_of(c) for c in written if _changes(state, c.key)}
    target.updatedAt = now
    table = mapper.local_table
    governing = {c for c in map(counter_of, written) if c is not None}
    for counter in sorted(c for c in governing if stamped or c in changed):
        if counter == COUNTER and mapper.version_id_col is not None:
            # The lock: the next version, checked against the one the copy was read at.
            target.version = target.version + 1
        else:
            # Counted in the database, so a save from a copy read earlier is counted too.
            setattr(target, counter, table.c[counter] + 1)
