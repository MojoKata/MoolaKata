"""Finding or making an instrument (store/repos/ledger.py `instrument`, S2.1): one known by its
CUSIP is found by it, whatever symbol a file gives, and a deleted one is never found."""

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Instrument
from moolakata.store.repos import ledger

CUSIP = "30303M102"


def _count(s) -> int:
    return s.query(Instrument).count()


def test_an_instrument_known_by_its_cusip_is_found_by_it_whatever_the_symbol(unscoped):
    """S2.1: a CUSIP names one security; a file naming it by another symbol (one since
    changed) or by none finds the instrument known by it, and makes no other."""
    s, _ = unscoped
    meta = Instrument(id=ids.new_id("Instr"), symbol="META", instrumentClass="equity",
                      cusip=CUSIP)  # fmt: skip
    s.add(meta)
    s.flush()
    before = _count(s)
    assert ledger.instrument(s, "FB", "Facebook", "equity", CUSIP) is meta
    assert ledger.instrument(s, None, None, "equity", CUSIP) is meta
    assert _count(s) == before
    # What it lacked, the file gives; its symbol stays.
    assert (meta.symbol, meta.name) == ("META", "Facebook")


def test_a_deleted_instrument_is_not_found_by_its_cusip(unscoped):
    """S2.1: a deleted instrument is gone: its CUSIP finds a new one, made under the symbol
    the file gives."""
    s, _ = unscoped
    old = Instrument(id=ids.new_id("Instr"), symbol="OLD", instrumentClass="equity",
                     cusip=CUSIP)  # fmt: skip
    s.add(old)
    s.flush()
    old.mark_deleted(SYSTEM)
    s.flush()
    made = ledger.instrument(s, "NEW", "New Co", "equity", CUSIP)
    assert made is not old and not made.deleted
    assert (made.symbol, made.name, made.instrumentClass, made.cusip) == (
        "NEW",
        "New Co",
        "equity",
        CUSIP,
    )


def test_a_deleted_instrument_is_not_found_by_its_symbol(unscoped):
    """S2.1: a file naming a deleted instrument's symbol, with no CUSIP, gets a new one."""
    s, _ = unscoped
    old = Instrument(id=ids.new_id("Instr"), symbol="OLD", instrumentClass="equity")
    s.add(old)
    s.flush()
    old.mark_deleted(SYSTEM)
    s.flush()
    made = ledger.instrument(s, "old", "Old Co", "equity")
    assert made is not old and not made.deleted
    assert (made.symbol, made.name, made.cusip) == ("OLD", "Old Co", None)


def test_an_instrument_found_by_its_symbol_keeps_the_cusip_it_has(unscoped):
    """S2.1: found by its symbol, an instrument takes a file's CUSIP when it has none, and
    keeps its own when it has one (a file's other CUSIP finds nothing of its own)."""
    s, _ = unscoped
    known = Instrument(id=ids.new_id("Instr"), symbol="KNWN", instrumentClass="equity",
                       cusip=CUSIP)  # fmt: skip
    bare = Instrument(id=ids.new_id("Instr"), symbol="BARE", instrumentClass="equity")
    s.add_all([known, bare])
    s.flush()
    assert ledger.instrument(s, "KNWN", None, "equity", "123456789") is known
    assert known.cusip == CUSIP
    assert ledger.instrument(s, "BARE", None, "equity", "987654321") is bare
    assert bare.cusip == "987654321"


def test_an_instrument_named_by_nothing_is_made_as_a_question_mark(unscoped):
    """S2.1: a security a file names by no symbol, CUSIP or name is still kept, as "?"."""
    s, _ = unscoped
    made = ledger.instrument(s, None, None, "other")
    assert (made.symbol, made.name, made.cusip, made.instrumentClass) == ("?", None, None, "other")
