"""A linked copy's database as its worker reads it, for a test to see what was applied or to
set a copy up: the server itself reads none of it (requirements S11.10.1). Each engine opened
here is disposed of when its test ends (conftest.py)."""

from moolakata.links import copydb
from moolakata.links.copy import DB_FILE, worker_folder
from moolakata.store.db import make_engine

OPENED: list = []


def copy_engine(server, link_id: str):
    """The unlocked copy's database under its held key, brought to this release's revision as
    its worker's open brings it."""
    o = server.copies.get(link_id, for_person=False)
    assert o is not None, "the copy is locked"
    engine = make_engine(worker_folder(server.config.data_dir, link_id) / DB_FILE, o.db_key)
    copydb.upgrade(engine)
    OPENED.append(engine)
    return engine


def dispose() -> None:
    while OPENED:
        OPENED.pop().dispose()
