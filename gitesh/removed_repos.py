"""Repositories removed from the list, offered again by the Add repo wizard.

They're kept newest first in removed_repos.json in the state folder (see
system.state_dir), so a repo can be taken off the list and put back later without
typing its path again. The file is tiny, so it's read and written on the Tk thread.
"""

from __future__ import annotations

import json
from pathlib import Path

from gitesh.config import RepoEntry, default_repo_name
from gitesh.system import state_dir, write_text_atomic

REMOVED_PATH = state_dir() / "removed_repos.json"

# Removed repositories remembered; the oldest ones drop off.
MAX_REMOVED = 30


def custom_name(entry: RepoEntry) -> str:
    """The name the user gave a repo, or "" when it's just its folder name."""
    return "" if entry.name == default_repo_name(entry.path) else entry.name


def display_name(entry: RepoEntry) -> str:
    """Name shown for a remembered repo: its own, else the folder name."""
    return entry.name or default_repo_name(entry.path)


def short_path(path: str, home: str | None = None) -> str:
    """The path with the home folder written as ~, to keep the list rows short."""
    home = str(Path.home()) if home is None else home

    if path == home:
        return "~"

    for separator in ("/", "\\"):
        if path.startswith(home.rstrip(separator) + separator):
            return "~" + path[len(home.rstrip(separator)) :]

    return path


class RemovedRepos:
    """Recently removed repos, newest first. name is "" for a default name. Owned by App."""

    def __init__(self, path: Path = REMOVED_PATH) -> None:
        self.path = path
        self.entries: list[RepoEntry] = self.load()

    def load(self) -> list[RepoEntry]:
        """Read the file, ignoring it if it's missing or malformed."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

        if not isinstance(data, list):
            return []

        entries: list[RepoEntry] = []

        for item in data:
            if not isinstance(item, dict):
                continue

            name = item.get("name", "")
            path = item.get("path")

            if isinstance(name, str) and isinstance(path, str) and path:
                entries.append(RepoEntry(name, path))

        return entries[:MAX_REMOVED]

    def save(self) -> None:
        """Write the file. A failure only loses the list, so it's ignored."""
        data = [{"name": entry.name, "path": entry.path} for entry in self.entries]

        try:
            write_text_atomic(self.path, json.dumps(data, indent=2))
        except OSError:
            pass

    def update(self, before: list[RepoEntry], after: list[RepoEntry]) -> None:
        """Follow a change of the registered repos (the settings were saved).

        Repos that left the list are remembered as the newest ones, and repos that
        are registered (again) are dropped. Comparing the lists, instead of hooking
        "Remove from list", also covers blocks deleted by hand in the settings editor.
        """
        registered = {entry.path for entry in after}

        removed = [
            RepoEntry(custom_name(entry), entry.path)
            for entry in before
            if entry.path not in registered
        ]

        gone = {entry.path for entry in removed}

        kept = [
            entry
            for entry in self.entries
            if entry.path not in registered and entry.path not in gone
        ]

        entries = (removed[::-1] + kept)[:MAX_REMOVED]

        if entries != self.entries:
            self.entries = entries
            self.save()

    def forget(self, path: str) -> None:
        """Drop a repo from the list (the ✕ of its row in the wizard)."""
        entries = [entry for entry in self.entries if entry.path != path]

        if entries != self.entries:
            self.entries = entries
            self.save()

    def available(self, registered: list[str]) -> list[RepoEntry]:
        """The repos that can be added back: not registered, and the folder is still there.

        A missing folder is only hidden, not forgotten: it may be on a drive that
        isn't mounted right now.
        """
        return [
            entry
            for entry in self.entries
            if entry.path not in registered and Path(entry.path).is_dir()
        ]
