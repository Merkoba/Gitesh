"""Wizard to register a repository: pick a path, optionally give it a name."""

from __future__ import annotations

import shutil
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

from gitesh import git
from gitesh.config import (
    RepoEntry,
    default_repo_name,
    guess_projects_folder,
    normalize_path,
)
from gitesh.removed_repos import RemovedRepos, display_name, short_path
from gitesh.theme import FONT_UI, FONT_UI_BOLD, FONT_UI_SMALL, FONT_UI_TITLE, Colors
from gitesh.widgets.common import FlatButton, PlaceholderEntry
from gitesh.widgets.dialogs import Modal
from gitesh.widgets.scroll_frame import ScrollFrame

# Tallest the "recently removed" list gets before it scrolls, in pixels.
MAX_REMOVED_HEIGHT = 190


def pick_directory(parent: tk.Misc, start: str) -> str | None:
    """Ask for a folder with the desktop's dialog (zenity/kdialog), else Tk's own."""
    start = start if Path(start).is_dir() else str(Path.home())

    if shutil.which("zenity"):
        command = [
            "zenity",
            "--file-selection",
            "--directory",
            "--title=Choose a repository",
            f"--filename={start}/",
        ]
    elif shutil.which("kdialog"):
        command = [
            "kdialog",
            "--getexistingdirectory",
            start,
            "--title",
            "Choose a repository",
        ]
    else:
        return (
            filedialog.askdirectory(parent=parent, initialdir=start, mustexist=True)
            or None
        )

    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError:
        return (
            filedialog.askdirectory(parent=parent, initialdir=start, mustexist=True)
            or None
        )

    path = result.stdout.strip()
    return path if result.returncode == 0 and path else None


class RepoWizard(Modal):
    """After show(), `result` is (name, path) or None if cancelled. name may be "".

    existing_paths are the registered repos, oldest first: Browse starts in the
    folder most of them live in (guess_projects_folder), else the home folder.

    With `removed`, the repos taken off the list before are offered under the
    inputs: a click adds one back, its ✕ forgets it.
    """

    def __init__(
        self,
        parent: tk.Misc,
        existing_paths: list[str],
        removed: RemovedRepos | None = None,
    ) -> None:
        super().__init__(parent, "Add repository")
        self.existing_paths = existing_paths
        self.removed = removed
        self.start_folder = guess_projects_folder(existing_paths) or str(Path.home())
        self.result: tuple[str, str] | None = None
        tk.Frame(self, bg=Colors.accent, height=3).pack(fill="x", side="top")
        body = tk.Frame(self, bg=Colors.panel, padx=24, pady=20)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text="Add a repository",
            font=FONT_UI_TITLE,
            fg=Colors.text_bright,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            body,
            text="Pick any folder inside a git repository. The name is optional.",
            font=FONT_UI,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x", pady=(4, 16))

        tk.Label(
            body,
            text="PATH",
            font=FONT_UI_SMALL,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x")

        path_row = tk.Frame(body, bg=Colors.panel)
        path_row.pack(fill="x", pady=(4, 12))

        FlatButton(path_row, "Browse…", self.browse, padx=12, pady=5).pack(
            side="right", padx=(8, 0)
        )

        self.path_entry = PlaceholderEntry(path_row, placeholder="/path/to/repository")
        self.path_entry.configure(width=52)
        self.path_entry.pack(side="left", fill="x", expand=True)
        self.path_entry.bind("<KeyRelease>", lambda _event: self.update_name_hint())

        tk.Label(
            body,
            text="NAME (OPTIONAL)",
            font=FONT_UI_SMALL,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x")

        self.name_entry = PlaceholderEntry(
            body, placeholder="Defaults to the folder name"
        )

        self.name_entry.pack(fill="x", pady=(4, 0))
        self.build_removed_list(body)

        self.error_label = tk.Label(
            body,
            text="",
            font=FONT_UI,
            fg=Colors.danger,
            bg=Colors.panel,
            anchor="w",
            justify="left",
            wraplength=480,
        )

        self.error_label.pack(fill="x", pady=(12, 0))
        buttons = tk.Frame(body, bg=Colors.panel)
        buttons.pack(fill="x", pady=(10, 0))

        FlatButton(
            buttons,
            "Add",
            self.submit,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=18,
            pady=6,
        ).pack(side="right")

        FlatButton(buttons, "Cancel", self.close, padx=16, pady=6).pack(
            side="right", padx=(0, 8)
        )

        self.bind("<Return>", lambda _event: self.submit())
        self.after_idle(self.path_entry.focus_set)

    def build_removed_list(self, body: tk.Frame) -> None:
        """Add the "recently removed" rows, if there are repos to offer."""
        entries = self.removed.available(self.existing_paths) if self.removed else []

        if not entries:
            return

        self.removed_frame = tk.Frame(body, bg=Colors.panel)
        self.removed_frame.pack(fill="x", pady=(14, 0))

        tk.Label(
            self.removed_frame,
            text="RECENTLY REMOVED (CLICK TO ADD BACK)",
            font=FONT_UI_SMALL,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        self.removed_scroll = ScrollFrame(self.removed_frame, bg=Colors.panel)
        self.removed_scroll.pack(fill="x")

        for entry in entries:
            self.add_removed_row(entry)

        self.fit_removed_list()

    def add_removed_row(self, entry: RepoEntry) -> None:
        """One remembered repo: a wide button that adds it back and a ✕ that forgets it."""
        row = tk.Frame(self.removed_scroll.inner, bg=Colors.panel)
        row.pack(fill="x")

        FlatButton(
            row,
            "✕",
            lambda: self.forget_removed(entry, row),
            kind="ghost_danger",
            padx=8,
            tooltip="Forget this repository",
        ).pack(side="right")

        button = FlatButton(
            row,
            f"{display_name(entry)}   ·   {short_path(entry.path)}",
            lambda: self.add_removed(entry),
            kind="ghost",
            padx=8,
            tooltip=entry.path,
        )

        button.configure(anchor="w")
        button.pack(side="left", fill="x", expand=True)

    def fit_removed_list(self) -> None:
        """Make the list as tall as its rows, up to MAX_REMOVED_HEIGHT (then it scrolls)."""
        inner = self.removed_scroll.inner
        inner.update_idletasks()

        self.removed_scroll.canvas.configure(
            height=min(inner.winfo_reqheight(), MAX_REMOVED_HEIGHT)
        )

    def add_removed(self, entry: RepoEntry) -> None:
        """Fill the inputs with a remembered repo and submit, so one click adds it back."""
        self.path_entry.set_value(entry.path)
        self.name_entry.set_value(entry.name)
        self.update_name_hint()
        self.submit()

    def forget_removed(self, entry: RepoEntry, row: tk.Frame) -> None:
        """Drop a remembered repo for good and take its row away."""
        if self.removed is not None:
            self.removed.forget(entry.path)

        row.destroy()

        if self.removed_scroll.inner.winfo_children():
            self.fit_removed_list()
        else:
            self.removed_frame.destroy()

    def update_name_hint(self) -> None:
        """Show the name that will be used when none is typed."""
        path = self.path_entry.value().strip()

        hint = (
            default_repo_name(normalize_path(path))
            if path
            else "Defaults to the folder name"
        )

        self.name_entry.set_placeholder(hint)

    def browse(self) -> None:
        current = self.path_entry.value().strip()

        path = pick_directory(
            self, str(Path(current).expanduser()) if current else self.start_folder
        )

        if path:
            self.path_entry.set_value(path)
            self.update_name_hint()

    def submit(self) -> None:
        """Validate the input and close with a result."""
        raw = self.path_entry.value().strip()

        if not raw:
            self.error_label.configure(text="Please choose a folder.")
            return

        path = normalize_path(raw)

        if not Path(path).is_dir():
            self.error_label.configure(text=f"Folder not found: {path}")
            return

        top = git.repo_toplevel(path)

        if top is None:
            self.error_label.configure(
                text="That folder is not inside a git repository."
            )

            return

        top = normalize_path(top)

        if top in self.existing_paths:
            self.error_label.configure(text=f"Already registered: {top}")
            return

        self.result = (self.name_entry.value().strip(), top)
        self.close()
