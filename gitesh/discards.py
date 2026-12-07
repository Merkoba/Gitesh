"""Backups of discarded changes so a discard can be undone.

Before a discard, every affected path is copied to the "discards" folder in
the cache folder (see system.cache_dir), or recorded as "absent". Undo puts
each path back to exactly that state. Batches only live for the session: the folder is cleared on startup.
"""

from __future__ import annotations

import itertools
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from gitesh.system import cache_dir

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
        stamp = time.strftime("%H:%M:%S", time.localtime(self.created))
        return f"{self.label}  ({stamp})"


class DiscardStore:
    """Keeps the most recent discard batches. Safe to use from worker threads."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.batches: list[DiscardBatch] = []
        self.lock = threading.Lock()
        self.counter = itertools.count(1)
        shutil.rmtree(CACHE_DIR, ignore_errors=True)

    def snapshot(
        self, repo_path: str, label: str, rel_paths: list[str]
    ) -> DiscardBatch:
        """Back up the current state of the given paths and register the batch."""

        with self.lock:
            batch_id = next(self.counter)

        folder = CACHE_DIR / f"{batch_id:05d}"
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
