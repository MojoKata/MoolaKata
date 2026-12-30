"""Every table, on one MetaData, one module per area (requirements S14.1.1)."""

from .. import data_version
from . import (  # noqa: F401 - each adds its tables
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
from ._base import metadata

# The tables that cross a link carry `changeSeq` (docs/schema.md §8.6).
data_version.stamp_columns(metadata)

__all__ = ["metadata"]
