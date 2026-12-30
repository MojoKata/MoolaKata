"""The connector's vault follows docs/schema.md as the server's database does (§10, S18.3.1):
its tables as its migrations make them, held to §1's names, §2's ids and §3's prefixes."""

import re

import pytest
import sqlcipher3
from moolakata_connector import vault

from moolakata.store import schema_check


def test_the_vault_s_tables_follow_schema_md(tmp_path):
    v = vault.Vault(tmp_path / "vault.db")
    v.create()
    v.put("Conn_1", {"a": "b"}, "h.example", at=5)
    v.keep_keys(b"s" * 32, b"a" * 32)
    with v._use() as db:
        assert schema_check.check_sqlite(db, "vault.db") == []
        ids = [r[0] for r in db.execute("SELECT id FROM ConnectionCredential UNION ALL "
                                        "SELECT id FROM PairingKey ORDER BY 1")]  # fmt: skip
    assert [i.split("_")[0] for i in ids] == ["CnCrd", "PrKey", "PrKey"]
    assert all(re.fullmatch(r"[A-Za-z]+_[0-7][0-9a-hjkmnp-tv-z]{25}", i) for i in ids)
    v.lock()


def test_a_delete_keeps_the_row_and_clears_its_secret(tmp_path):
    """schema.md §10: the vault's record tables soft-delete. A Connection's credentials deleted
    keep their row, for audit, with when it went and none of the secret; reads skip it, and the
    same Connection files again in a row of its own. A pairing's keys replaced or forgotten go
    the same way."""
    v = vault.Vault(tmp_path / "vault.db")
    v.create()
    v.put("Conn_1", {"password": "hunter2"}, "h.example", at=5)
    v.put("Conn_1", {"password": "hunter3"}, "h.example")  # the same row, changed
    v.delete("Conn_1")
    assert (v.get("Conn_1"), v.host("Conn_1"), v.sealed_at("Conn_1"), v.ids()) == (
        None,
        None,
        0,
        [],
    )
    v.delete("Conn_1")  # nothing live: nothing more
    v.put("Conn_1", {"password": "new"}, "h.example", at=9)
    assert v.get("Conn_1") == {"password": "new"} and v.ids() == ["Conn_1"]
    v.keep_keys(b"s" * 32, b"a" * 32)
    v.keep_keys(b"t" * 32, b"b" * 32)
    assert (v.sealing_key(), v.action_key()) == (b"t" * 32, b"b" * 32)
    v.keep_keys(b"", b"")
    assert (v.sealing_key(), v.action_key()) == (None, None)
    with v._use() as db:
        rows = db.execute(
            "SELECT connectionId, credentials, host, deleted, deletedAt IS NOT NULL "
            "FROM ConnectionCredential ORDER BY id"
        ).fetchall()
        assert rows == [("Conn_1", None, "h.example", 1, 1), ("Conn_1", '{"password": "new"}',
                                                             "h.example", 0, 0)]  # fmt: skip
        keys = db.execute("SELECT name, raw, deleted FROM PairingKey ORDER BY id").fetchall()
        assert sorted(keys) == [(n, None, 1) for n in ("action", "action", "sealing", "sealing")]
        # The secret is there exactly while the row is not deleted.
        with pytest.raises(sqlcipher3.IntegrityError):
            db.execute("UPDATE ConnectionCredential SET credentials = '{}' WHERE deleted")
        with pytest.raises(sqlcipher3.IntegrityError):
            db.execute("UPDATE ConnectionCredential SET deletedAt = 'x' WHERE NOT deleted")
        with pytest.raises(sqlcipher3.IntegrityError):
            db.execute("UPDATE PairingKey SET raw = x'00' WHERE deleted")
        assert schema_check.check_sqlite(db, "vault.db") == []
    v.lock()
