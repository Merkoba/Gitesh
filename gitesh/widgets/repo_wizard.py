"""Wizard to register a repository: pick a path, optionally give it a name."""

from __future__ import annotations

import shutil
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

from gitesh import git
from gitesh.config import default_repo_name, guess_projects_folder, normalize_path
from gitesh.theme import FONT_UI, FONT_UI_BOLD, FONT_UI_SMALL, FONT_UI_TITLE, Colors
from gitesh.widgets.common import FlatButton, PlaceholderEntry
from gitesh.widgets.dialogs import Modal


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
    """

    def __init__(self, parent: tk.Misc, existing_paths: list[str]) -> None:
        super().__init__(parent, "Add repository")
        self.existing_paths = existing_paths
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
