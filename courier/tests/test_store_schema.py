"""Courier's store follows docs/schema.md as the server's database does (§10, S19.4.1): its
tables as its steps make them, held to §1's names, §2's ids and §3's prefixes."""

import os
import re

from moolakata_courier import store

from moolakata.store import schema_check


def test_the_store_s_tables_follow_schema_md(tmp_path):
    s = store.Store(tmp_path / "store.db")
    s.unlock(os.urandom(32), make=True)
    assert schema_check.check_sqlite(s._c(), "store.db") == []
    s.lock()


def test_a_new_id_is_its_tables_prefix_and_a_uuid7_in_its_one_spelling():
    ids = [store.new_id("MlSnt") for _ in range(50)]
    assert all(re.fullmatch(r"MlSnt_[0-7][0-9a-hjkmnp-tv-z]{25}", i) for i in ids)
    # UUIDv7s sort by when they were made, and so do their ids.
    assert ids == sorted(ids) and len(set(ids)) == 50
