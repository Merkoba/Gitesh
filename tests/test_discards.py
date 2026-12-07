"""Discard backups shared by several running instances (gitesh/discards.py)."""

from __future__ import annotations

from pathlib import Path

from gitesh.discards import DiscardStore


def make_repo(tmp_path: Path) -> Path:
    """A folder with one file to back up."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.txt").write_text("mine\n")
    return repo


def test_instances_keep_their_own_backups(tmp_path: Path) -> None:
    """A second instance starting up must not delete or overwrite the first one's backups."""
    root = tmp_path / "discards"
    repo = make_repo(tmp_path)
    first = DiscardStore(10, root)
    batch = first.snapshot(str(repo), "a.txt", ["a.txt"])
    second = DiscardStore(10, root)
    (repo / "a.txt").write_text("other\n")
    second.snapshot(str(repo), "a.txt", ["a.txt"])

    # Both instances number their batches from 1: the backups must not collide.
    assert batch.batch_id == 1

    (repo / "a.txt").unlink()
    assert first.restore(batch.batch_id) == 1
    assert (repo / "a.txt").read_text() == "mine\n"

    first.close()
    second.close()


def test_stale_backups_are_removed(tmp_path: Path) -> None:
    """Backups of an instance that is gone (lock not held) are cleaned up at startup."""
    root = tmp_path / "discards"
    repo = make_repo(tmp_path)
    old = DiscardStore(10, root)
    old.snapshot(str(repo), "a.txt", ["a.txt"])

    # Simulate a crash: the lock is released but the files stay.
    assert old.lock_file is not None
    old.lock_file.close()
    old.lock_file = None
    assert old.folder.is_dir()

    new = DiscardStore(10, root)
    assert not old.folder.exists()
    assert not old.lock_path.exists()
    assert new.lock_path.exists()

    new.close()
    assert not new.lock_path.exists()
