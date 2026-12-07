"""Per-repository history of commit messages, recalled with Up/Down in a card.

Messages are kept newest first, without duplicates, in
commit_history.json in the state folder (keyed by repo path, see system.state_dir), so they
survive restarts. The file is tiny, so it's read and written on the Tk thread.
"""

from __future__ import annotations

import json
from pathlib import Path

from gitesh.system import state_dir

STATE_DIR = state_dir()
HISTORY_PATH = STATE_DIR / "commit_history.json"

# Messages remembered per repo.
MAX_MESSAGES = 50


class CommitHistory:
    """Commit messages per repo path, newest first. Owned by App."""

    def __init__(self, path: Path = HISTORY_PATH) -> None:
        self.path = path
        self.messages: dict[str, list[str]] = self.load()

    def load(self) -> dict[str, list[str]]:
        """Read the file, ignoring it if it's missing or malformed."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

        if not isinstance(data, dict):
            return {}

        return {
            repo: [m for m in items if isinstance(m, str)][:MAX_MESSAGES]
            for repo, items in data.items()
            if isinstance(repo, str) and isinstance(items, list)
        }

    def save(self) -> None:
        """Write the file. A failure only loses the history, so it's ignored."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.messages, indent=2), encoding="utf-8")
        except OSError:
            pass

    def get(self, repo: str, default: str) -> list[str]:
        """Messages for a repo (newest first), or the default if there are none.

        An empty default means a repo without history offers nothing.
        """
        return self.messages.get(repo) or ([default] if default else [])

    def add(self, repo: str, message: str) -> None:
        """Remember a message as the newest one (moving it up if already known)."""
        items = [m for m in self.messages.get(repo, []) if m != message]
        items.insert(0, message)
        self.messages[repo] = items[:MAX_MESSAGES]
        self.save()
