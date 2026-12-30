"""The folders of files that rows name (S9.7, S11.9.6.6): what the sweep and a removal do when a
file or its folder is already gone, and a file held until its transaction ends."""

import os

from moolakata.filestore import FileStore


def test_removing_a_file_already_gone_frees_nothing(tmp_path):
    store = FileStore(tmp_path)
    (tmp_path / "a.mkr").write_bytes(b"12345")
    assert store.remove("a.mkr") == 5
    assert store.remove("a.mkr") == 0


def test_a_store_is_busy_while_an_operation_names_files_in_bulk(tmp_path):
    store = FileStore(tmp_path)
    assert not store.is_busy()
    with store.busy():
        assert store.is_busy()
        assert store.sweep(lambda: set(), (".mkr",), grace=0) == []
    assert not store.is_busy()


def test_a_sweep_of_a_folder_not_made_yet_or_of_a_file_gone_meanwhile_removes_nothing(tmp_path):
    """No document yet: no folder, nothing to sweep. A file that goes as the sweep reads it (a
    link to nothing stands for it here) is passed over."""
    assert FileStore(tmp_path / "documents").sweep(lambda: set(), (".mkr",), grace=0) == []
    os.symlink(tmp_path / "nowhere.mkr", tmp_path / "gone.mkr")
    (tmp_path / "old.mkr").write_bytes(b"123")
    os.utime(tmp_path / "old.mkr", (0, 0))
    store = FileStore(tmp_path)
    assert store.sweep(lambda: set(), (".mkr",), grace=60) == [("old.mkr", 3)]


def test_a_file_held_for_a_transaction_is_let_go_once_whichever_way_it_ends(tmp_path, monkeypatch):
    """Kept from the sweep until its transaction commits or rolls back; the other ending, had
    it come too, lets nothing go twice."""
    from sqlalchemy import event

    endings = {}
    monkeypatch.setattr(
        event, "listen", lambda session, name, fn, once: endings.setdefault(name, fn)
    )
    store = FileStore(tmp_path)
    with store.writing("b.mkr"):
        store.hold_until_done(object(), "b.mkr")
        endings["after_commit"](None)
        endings["after_rollback"](None)
        assert store._writing["b.mkr"] == 1, "the block's own hold stays"
    assert "b.mkr" not in store._writing


def test_a_file_named_in_a_transaction_is_kept_from_the_sweep_until_it_ends(tmp_path):
    """S9.7: a file a row names is kept from the sweep however old, until the transaction that
    writes the row is committed or rolled back; then it is the sweep's like any other."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    store = FileStore(tmp_path)
    engine = create_engine("sqlite://")
    try:
        for name, end in (("kept.mkr", Session.commit), ("undone.mkr", Session.rollback)):
            (tmp_path / name).write_bytes(b"12")
            os.utime(tmp_path / name, (0, 0))
            with Session(engine) as s:
                s.execute(text("select 1"))
                store.hold_until_done(s, name)
                assert store.sweep(lambda: set(), (".mkr",), grace=0) == []
                end(s)
            assert store.sweep(lambda: set(), (".mkr",), grace=0) == [(name, 2)]
    finally:
        engine.dispose()


def test_a_file_exactly_the_grace_old_is_swept(tmp_path, monkeypatch):
    """S9.7: the sweep takes a file from the moment it is the grace old (an expiry counts from
    its instant on); a moment younger, it stays."""
    import types

    from moolakata import filestore

    for name, mtime in (("due.mkr", 1000), ("young.mkr", 1001)):
        (tmp_path / name).write_bytes(b"1")
        os.utime(tmp_path / name, (mtime, mtime))
    monkeypatch.setattr(filestore, "time", types.SimpleNamespace(time=lambda: 1060.0))
    assert FileStore(tmp_path).sweep(lambda: set(), (".mkr",), grace=60) == [("due.mkr", 1)]


def test_a_file_another_remover_takes_as_the_sweep_removes_it_is_no_error(tmp_path):
    """S9.7: a file that goes between the sweep's look at it and its removal (another remover,
    stood in for by a folder whose file goes once looked at) stops nothing: the rest are
    swept."""

    class Racing(type(tmp_path)):
        def stat(self, *a, **k):
            st = super().stat(*a, **k)
            if self.name == "raced.mkr":
                os.unlink(self)
            return st

    for name in ("raced.mkr", "old.mkr"):
        (tmp_path / name).write_bytes(b"123")
        os.utime(tmp_path / name, (0, 0))
    gone = dict(FileStore(Racing(tmp_path)).sweep(lambda: set(), (".mkr",), grace=60))
    assert gone["old.mkr"] == 3
    assert not (tmp_path / "raced.mkr").exists() and not (tmp_path / "old.mkr").exists()
