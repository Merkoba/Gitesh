"""Toolbar of the diff pane.

A row with the repo name and file path on the left, then the button groups
Wrap | Older / Newer | < / Prev / Next / > | Full file / Changes (/ Preview) | Open
on the right, and an info line below describing the version shown. Preview is
only there for Markdown files.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from gitesh.clock import clock_text
from gitesh.git import HistoryEntry
from gitesh.text import plural
from gitesh.theme import FONT_UI_BOLD, FONT_UI_SMALL, STATUS_LABELS, Colors
from gitesh.widgets.common import FlatButton, Tooltip

if TYPE_CHECKING:
    from gitesh.widgets.diff_pane import DiffTarget


def info_parts(
    target: DiffTarget, history: list[HistoryEntry] | None, position: int
) -> tuple[str, str, str]:
    """The info line for a version of the target, split as (before, date, after).

    The date is the relative date of the commit shown ("" for the working copy),
    kept apart so it can have its own tooltip. history is None while it loads.
    """
    entries = history or []

    if position == 0:
        state = (
            STATUS_LABELS.get(target.change.status, "Changed")
            if target.change
            else "No uncommitted changes"
        )

        count = (
            f"  ·  {plural(len(entries), 'commit')} touched this file"
            if history is not None
            else ""
        )

        return f"Now  ·  Working copy  ·  {state}{count}", "", ""

    # Only while the history is being (re)loaded.
    if position > len(entries):
        return f"Version {position}", "", ""

    entry = entries[position - 1]
    renamed = f"   (as {entry.path})" if entry.path != target.path else ""
    before = f"{position} / {len(entries)}  ·  {entry.short}  {entry.subject}   ·  {entry.author}  ·  "
    return before, entry.date, renamed


def info_text(
    target: DiffTarget, history: list[HistoryEntry] | None, position: int
) -> str:
    """The info line for a version of the target, as one string."""
    return "".join(info_parts(target, history, position))


def exact_date(timestamp: int) -> str:
    """A unix time as a full local date, for the relative date's tooltip."""
    if timestamp <= 0:
        return ""

    moment = datetime.fromtimestamp(timestamp)
    return f"{moment:%A %d %B %Y}, {clock_text(moment, seconds=True)}"


def entry_at(history: list[HistoryEntry] | None, position: int) -> HistoryEntry | None:
    """The history entry shown at position (0 is the working copy, so None)."""
    if history is None or not 0 < position <= len(history):
        return None

    return history[position - 1]


class DiffToolbar(tk.Frame):
    """Titles, the info line and the buttons. The pane passes the callbacks and calls update_state()."""

    def __init__(
        self,
        master: tk.Misc,
        on_wrap: Callable[[], None],
        on_older: Callable[[], None],
        on_newer: Callable[[], None],
        on_navigate: Callable[[int], None],
        on_navigate_file: Callable[[int], None],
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

        # Packed by update_state() for Markdown files only.
        self.preview_button = FlatButton(
            modes,
            "Preview",
            lambda: on_mode("preview"),
            kind="segment",
            padx=12,
            pady=5,
            tooltip="The Markdown file rendered",
        )

        self.add_separator(row)
        changes = self.add_group(row)

        self.prev_file_button = FlatButton(
            changes,
            "<",
            lambda: on_navigate_file(-1),
            kind="normal",
            padx=8,
            pady=5,
            tooltip="Previous file (Left)",
        )

        self.prev_file_button.pack(side="left")

        self.prev_button = FlatButton(
            changes,
            "Prev",
            lambda: on_navigate(-1),
            kind="normal",
            padx=10,
            pady=5,
            tooltip="Previous change, or previous file (Up)",
        )

        self.prev_button.pack(side="left", padx=(1, 0))

        self.next_button = FlatButton(
            changes,
            "Next",
            lambda: on_navigate(1),
            kind="normal",
            padx=10,
            pady=5,
            tooltip="Next change, or next file (Down)",
        )

        self.next_button.pack(side="left", padx=(1, 0))

        self.next_file_button = FlatButton(
            changes,
            ">",
            lambda: on_navigate_file(1),
            kind="normal",
            padx=8,
            pady=5,
            tooltip="Next file (Right)",
        )

        self.next_file_button.pack(side="left", padx=(1, 0))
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
        self.add_separator(row)
        wrap = self.add_group(row)

        self.wrap_button = FlatButton(
            wrap,
            "Wrap",
            on_wrap,
            kind="segment",
            padx=10,
            pady=5,
            tooltip="Wrap long lines",
        )

        self.wrap_button.pack(side="left")
        titles = tk.Frame(row, bg=Colors.toolbar)
        titles.pack(side="left", fill="x", expand=True, padx=(0, 12))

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

        # The info line is three labels in a row so the date can have its own
        # tooltip with the exact date: before the date, the date, after it.
        info_row = tk.Frame(self, bg=Colors.toolbar)
        info_row.pack(fill="x", padx=12, pady=(0, 8))
        self.info_label = self.make_info_label(info_row)
        self.date_label = self.make_info_label(info_row)
        self.info_after_label = self.make_info_label(info_row)
        self.date_tooltip = Tooltip(self.date_label, "")

    def make_info_label(self, row: tk.Frame) -> tk.Label:
        """Pack a piece of the info line to the left of the row."""

        label = tk.Label(
            row,
            text="",
            bg=Colors.toolbar,
            fg=Colors.text_dim,
            font=FONT_UI_SMALL,
            anchor="w",
            padx=0,
        )

        label.pack(side="left")
        return label

    def set_info(
        self, before: str, date: str = "", after: str = "", exact: str = ""
    ) -> None:
        """Show the info line, with exact as the date's tooltip."""
        self.info_label.configure(text=before)
        self.date_label.configure(text=date)
        self.info_after_label.configure(text=after)
        self.date_tooltip.set_text(exact)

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
        wrap: bool,
        home_enabled: bool,
        can_preview: bool,
    ) -> None:
        """Refresh titles, the info line and which buttons are enabled (or shown: Preview)."""
        has_target = target is not None

        self.older_button.set_enabled(
            has_target and history is not None and position < len(history)
        )

        self.newer_button.set_enabled(has_target and position > 0)
        self.home_button.set_enabled(home_enabled)
        self.open_button.set_enabled(has_target)
        self.full_button.set_enabled(has_target)
        self.changes_button.set_enabled(has_target)
        self.wrap_button.set_enabled(has_target and mode != "preview")
        self.full_button.set_kind("segment_on" if mode == "full" else "segment")
        self.changes_button.set_kind("segment_on" if mode == "changes" else "segment")
        self.wrap_button.set_kind("segment_on" if wrap else "segment")
        self.preview_button.set_kind("segment_on" if mode == "preview" else "segment")

        if not can_preview:
            self.preview_button.pack_forget()
        elif not self.preview_button.winfo_manager():
            self.preview_button.pack(side="left", padx=(1, 0))

        if target is None:
            # Fills the repo line so the titles stay balanced with the ⌂ button.
            self.repo_label.configure(text="All repositories")

            self.path_label.configure(text="Recent activity")

            self.set_info(
                "Click a commit to list its files, a file to see its changes."
            )

            return

        self.repo_label.configure(text=target.repo_name)
        self.path_label.configure(text=target.path)
        entry = entry_at(history, position)
        exact = exact_date(entry.timestamp) if entry is not None else ""
        self.set_info(*info_parts(target, history, position), exact=exact)
