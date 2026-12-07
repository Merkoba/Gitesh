"""Backups of discarded changes so a discard can be undone.

Before a discard, every affected path is copied to the "discards" folder in
the cache folder (see system.cache_dir), or recorded as "absent". Undo puts
each path back to exactly that state. Batches only live for the session.

Each running Gitesh gets its own subfolder, locked by a "<name>.lock" file next
to it while it runs, so several instances never touch each other's backups.
At startup, folders whose lock nobody holds (instances that quit or crashed) are removed.
"""

from __future__ import annotations

import itertools
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

from gitesh.clock import clock_text
from gitesh.system import cache_dir, try_lock

CACHE_DIR = cache_dir() / "discards"


@dataclass
class SavedPath:
    """A path inside a repo and its backup (None means it didn't exist)."""

    rel_path: str
    backup: Path | None


@dataclass
class DiscardBatch:
    """Everything saved for one discard action (one file, or "discard all")."""

    batch_id: int
    repo_path: str
    label: str
    created: float
    folder: Path
    entries: list[SavedPath]

    def describe(self) -> str:
        """Menu label: what was discarded and when."""
        stamp = clock_text(datetime.fromtimestamp(self.created), seconds=True)
        return f"{self.label}  ({stamp})"


class DiscardStore:
    """Keeps the most recent discard batches. Safe to use from worker threads."""

    def __init__(self, limit: int, root: Path = CACHE_DIR) -> None:
        self.limit = limit
        self.batches: list[DiscardBatch] = []
        self.lock = threading.Lock()
        self.counter = itertools.count(1)
        remove_stale_folders(root)

        # Locked before the folder holds anything, so other instances leave it alone.
        name = uuid.uuid4().hex
        self.folder = root / name
        self.lock_path = root / f"{name}.lock"
        self.lock_file: BinaryIO | None = open_lock(self.lock_path)

    def close(self) -> None:
        """Delete this session's backups and release the lock (on quit)."""
        shutil.rmtree(self.folder, ignore_errors=True)

        if self.lock_file is not None:
            self.lock_file.close()
            self.lock_file = None
            self.lock_path.unlink(missing_ok=True)

    def snapshot(
        self, repo_path: str, label: str, rel_paths: list[str]
    ) -> DiscardBatch:
        """Back up the current state of the given paths and register the batch."""

        with self.lock:
            batch_id = next(self.counter)

        folder = self.folder / f"{batch_id:05d}"
        entries: list[SavedPath] = []

        for index, rel_path in enumerate(dict.fromkeys(rel_paths)):
            source = Path(repo_path) / rel_path

            if source.is_file() or source.is_symlink():
                backup = folder / str(index)
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, backup, follow_symlinks=False)
                entries.append(SavedPath(rel_path, backup))
            else:
                entries.append(SavedPath(rel_path, None))

        batch = DiscardBatch(batch_id, repo_path, label, time.time(), folder, entries)

        with self.lock:
            self.batches.append(batch)
            self.trim()

        return batch

    def trim(self) -> None:
        """Drop the oldest batches above the limit (call with the lock held)."""
        while len(self.batches) > self.limit:
            old = self.batches.pop(0)
            shutil.rmtree(old.folder, ignore_errors=True)

    def get(self, batch_id: int) -> DiscardBatch | None:
        """Find a batch by id."""

        with self.lock:
            return next(
                (batch for batch in self.batches if batch.batch_id == batch_id), None
            )

    def for_repo(self, repo_path: str) -> list[DiscardBatch]:
        """Batches of a repository, newest first."""

        with self.lock:
            return [
                batch
                for batch in reversed(self.batches)
                if batch.repo_path == repo_path
            ]

    def restore(self, batch_id: int) -> int:
        """Put every path of a batch back as it was. Returns the number of paths."""
        batch = self.get(batch_id)

        if batch is None:
            raise ValueError("This discard can no longer be undone.")

        for entry in batch.entries:
            target = Path(batch.repo_path) / entry.rel_path

            if entry.backup is None:
                if target.is_file() or target.is_symlink():
                    target.unlink()

                continue

            target.parent.mkdir(parents=True, exist_ok=True)

            if target.is_symlink():
                target.unlink()

            shutil.copy2(entry.backup, target, follow_symlinks=False)

        with self.lock:
            if batch in self.batches:
                self.batches.remove(batch)

        shutil.rmtree(batch.folder, ignore_errors=True)
        return len(batch.entries)


def open_lock(path: Path) -> BinaryIO | None:
    """Create and lock an instance's lock file. None if that fails (backups still work)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("wb")
    except OSError:
        return None

    try_lock(handle)
    return handle


def remove_stale_folders(root: Path) -> None:
    """Remove the backups of instances that aren't running anymore.

    An instance is gone when its lock file can be locked, or is missing.
    Folders of running instances are left alone.
    """
    try:
        children = list(root.iterdir())
    except OSError:
        return

    names = {
        child.stem if child.suffix == ".lock" else child.name for child in children
    }

    for name in names:
        lock_path = root / f"{name}.lock"

        if lock_path.exists() and not lock_is_free(lock_path):
            continue

        shutil.rmtree(root / name, ignore_errors=True)
        lock_path.unlink(missing_ok=True)


def lock_is_free(path: Path) -> bool:
    """Whether no running instance holds this lock file."""
    try:
        with path.open("ab") as handle:
            return try_lock(handle)
    except OSError:
        return False
