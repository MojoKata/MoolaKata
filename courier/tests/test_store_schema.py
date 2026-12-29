"""Courier's store follows docs/schema.md as the server's database does (§10, S19.4.1): its
tables as its steps make them, held to §1's names, §2's ids and §3's prefixes."""

import os
import re

import pytest
import sqlcipher3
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


def test_a_forgotten_credential_keeps_its_row_and_none_of_its_value(tmp_path):
    """schema.md §10: the store's record tables soft-delete. A credential forgotten keeps its
    row, for audit, with when it went and none of the secret; reads skip it, the same setting
    files again in a row of its own, and one filed over it is the same row, changed."""
    s = store.Store(tmp_path / "store.db")
    s.unlock(os.urandom(32), make=True)
    s.file("smtpPassword", "smtp.a.example", "one", "2026-12-01T00:00:00+00:00", "User_1")
    s.file("smtpPassword", "smtp.a.example", "two", "2026-12-02T00:00:00+00:00", "User_1")
    assert s.forget("smtpPassword") is True and s.forget("smtpPassword") is False
    assert s.credential("smtpPassword") is None and s.settings() == []
    s.file("smtpPassword", "smtp.b.example", "three", "2026-12-03T00:00:00+00:00", None)
    assert s.credential("smtpPassword").value == "three"
    assert [r[:2] for r in s.settings()] == [("smtpPassword", "smtp.b.example")]
    rows = s.rows("SELECT host, value, deleted, deletedAt IS NOT NULL FROM Credential ORDER BY id")
    assert rows == [("smtp.a.example", None, 1, 1), ("smtp.b.example", "three", 0, 0)]
    # The secret is there exactly while the row is not deleted, the sealing key's too.
    with pytest.raises(sqlcipher3.IntegrityError):
        s.write("UPDATE Credential SET value = 'x' WHERE deleted")
    with pytest.raises(sqlcipher3.IntegrityError):
        s.write("UPDATE SealingKey SET deletedAt = '2026-12-04T00:00:00+00:00'")
    # A sealing key deleted is one the store no longer has: a new one is made only at `make`.
    key = os.urandom(32)
    other = store.Store(tmp_path / "other.db")
    first = other.unlock(key, make=True)
    other.write("UPDATE SealingKey SET deletedAt = '2026-12-04T00:00:00+00:00', private = NULL")
    other.lock()
    with pytest.raises(store.WrongKey):
        other.unlock(key)
    assert other.unlock(key, make=True) != first
    assert len(other.rows("SELECT id FROM SealingKey")) == 2
    assert schema_check.check_sqlite(s._c(), "store.db") == []
    s.lock()
    other.lock()
