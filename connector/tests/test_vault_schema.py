"""The connector's vault follows docs/schema.md as the server's database does (§10, S18.3.1):
its tables as its migrations make them, held to §1's names, §2's ids and §3's prefixes."""

import re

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
