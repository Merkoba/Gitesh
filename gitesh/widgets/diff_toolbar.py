"""Toolbar of the diff pane.

A row with the repo name and file path on the left, then the button groups
Older / Newer | Prev / Next | Full file / Changes | Open on the right, and an
info line below describing the version shown.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from gitesh.git import HistoryEntry
from gitesh.theme import FONT_UI_BOLD, FONT_UI_SMALL, STATUS_LABELS, Colors
from gitesh.widgets.common import FlatButton

if TYPE_CHECKING:
    from gitesh.widgets.diff_pane import DiffTarget


def info_text(
    target: DiffTarget, history: list[HistoryEntry] | None, position: int
) -> str:
    """The info line for a version of the target. history is None while it loads."""
    entries = history or []

    if position == 0:
        state = (
            STATUS_LABELS.get(target.change.status, "Changed")
            if target.change
            else "No uncommitted changes"
        )

        count = (
            f"  ·  {len(entries)} commit(s) touched this file"
            if history is not None
            else ""
        )

        return f"Now  ·  Working copy  ·  {state}{count}"

    # Only while the history is being (re)loaded.
    if position > len(entries):
        return f"Version {position}"

    entry = entries[position - 1]
    renamed = f"   (as {entry.path})" if entry.path != target.path else ""
    return f"{position} / {len(entries)}  ·  {entry.short}  {entry.subject}   ·  {entry.author}  ·  {entry.date}{renamed}"


class DiffToolbar(tk.Frame):
    """Titles, the info line and the buttons. The pane passes the callbacks and calls update_state()."""

    def __init__(
        self,
        master: tk.Misc,
        on_older: Callable[[], None],
        on_newer: Callable[[], None],
        on_navigate: Callable[[int], None],
        on_mode: Callable[[str], None],
        on_open: Callable[[], None],
        on_home: Callable[[], None],
    ) -> None:
        super().__init__(master, bg=Colors.toolbar)
        row = tk.Frame(self, bg=Colors.toolbar)
        row.pack(fill="x", padx=12, pady=(10, 4))

        # Back to the recent activity overview (closes the file).
        self.home_button = FlatButton(
            row,
            "\u2302",
            on_home,
            kind="ghost",
            font=FONT_UI_BOLD,
            padx=8,
            pady=5,
            tooltip="Recent activity",
        )

        self.home_button.pack(side="left", padx=(0, 10))

        self.open_button = FlatButton(
            row,
            "Open",
            on_open,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=14,
            pady=5,
            tooltip="Open in the configured editor",
        )

        self.open_button.pack(side="right")
        self.add_separator(row)
        modes = self.add_group(row)

        self.full_button = FlatButton(
            modes,
            "Full file",
            lambda: on_mode("full"),
            kind="segment",
            padx=12,
            pady=5,
            tooltip="The whole file with changes highlighted",
        )

        self.full_button.pack(side="left")

        self.changes_button = FlatButton(
            modes,
            "Changes",
            lambda: on_mode("changes"),
            kind="segment",
            padx=12,
            pady=5,
            tooltip="Only the changed parts",
        )

        self.changes_button.pack(side="left", padx=(1, 0))
        self.add_separator(row)
        changes = self.add_group(row)

        self.prev_button = FlatButton(
            changes,
            "\u2191 Prev",
            lambda: on_navigate(-1),
            kind="normal",
            padx=10,
            pady=5,
            tooltip="Previous change, or previous file (Up / Left)",
        )

        self.prev_button.pack(side="left")

        self.next_button = FlatButton(
            changes,
            "Next \u2193",
            lambda: on_navigate(1),
            kind="normal",
            padx=10,
            pady=5,
            tooltip="Next change, or next file (Down / Right)",
        )

        self.next_button.pack(side="left", padx=(1, 0))
        self.add_separator(row)
        history = self.add_group(row)

        self.older_button = FlatButton(
            history,
            "\u2039 Older",
            on_older,
            kind="normal",
            padx=10,
            pady=5,
            tooltip="Previous version of this file",
        )

        self.older_button.pack(side="left")

        self.newer_button = FlatButton(
            history,
            "Newer \u203a",
            on_newer,
            kind="normal",
            padx=10,
            pady=5,
            tooltip="Next version of this file",
        )

        self.newer_button.pack(side="left", padx=(1, 0))
        titles = tk.Frame(row, bg=Colors.toolbar)
        titles.pack(side="left", fill="x", expand=True)

        self.repo_label = tk.Label(
            titles,
            text="",
            bg=Colors.toolbar,
            fg=Colors.text_dim,
            font=FONT_UI_SMALL,
            anchor="w",
        )

        self.repo_label.pack(fill="x")

        self.path_label = tk.Label(
            titles,
            text="",
            bg=Colors.toolbar,
            fg=Colors.text_bright,
            font=FONT_UI_BOLD,
            anchor="w",
        )

        self.path_label.pack(fill="x")

        self.info_label = tk.Label(
            self,
            text="",
            bg=Colors.toolbar,
            fg=Colors.text_dim,
            font=FONT_UI_SMALL,
            anchor="w",
        )

        self.info_label.pack(fill="x", padx=12, pady=(0, 8))

    def add_separator(self, row: tk.Frame) -> None:
        """Pack a thin vertical line to the right side of the row, between button groups."""

        tk.Frame(row, bg=Colors.border, width=1).pack(
            side="right", fill="y", pady=4, padx=(0, 14)
        )

    def add_group(self, row: tk.Frame) -> tk.Frame:
        """Pack a frame for a group of buttons to the right side of the row."""
        group = tk.Frame(row, bg=Colors.toolbar)
        group.pack(side="right", padx=(0, 14))
        return group

    def update_state(
        self,
        target: DiffTarget | None,
        history: list[HistoryEntry] | None,
        position: int,
        mode: str,
    ) -> None:
        """Refresh titles, the info line and which buttons are enabled."""
        has_target = target is not None

        self.older_button.set_enabled(
            has_target and history is not None and position < len(history)
        )

        self.newer_button.set_enabled(has_target and position > 0)
        self.home_button.set_enabled(has_target)
        self.open_button.set_enabled(has_target)
        self.full_button.set_enabled(has_target)
        self.changes_button.set_enabled(has_target)
        self.full_button.set_kind("segment_on" if mode == "full" else "segment")
        self.changes_button.set_kind("segment_on" if mode == "changes" else "segment")

        if target is None:
            self.repo_label.configure(text="")
            self.path_label.configure(text="Recent activity")

            self.info_label.configure(
                text="Click a commit to list its files, a file to see its changes."
            )

            return

        self.repo_label.configure(text=target.repo_name)
        self.path_label.configure(text=target.path)
        self.info_label.configure(text=info_text(target, history, position))
