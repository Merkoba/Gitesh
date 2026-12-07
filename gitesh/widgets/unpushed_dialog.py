"""The "Unpushed commits" dialog: what a push would upload, commit by commit.

Commits are listed newest first, the order "Undo last commit" takes them
back, each with the files it changed. A file changed by several commits
shows up under each of them; the summary counts it once. Clicking a file
closes the dialog and shows that commit's version in the diff pane.
"Undo last commit…" is a shortcut to the ⋯ menu's (it reopens the list afterwards).

push_hint_text() is the short version of the same list, for the Push tooltip.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass, field
from tkinter import ttk

from gitesh.git import CommittedFile, UnpushedCommit, unique_files
from gitesh.theme import (
    FONT_MONO,
    FONT_MONO_BOLD,
    FONT_UI,
    FONT_UI_BOLD,
    FONT_UI_TITLE,
    STATUS_COLORS,
    Colors,
)
from gitesh.widgets.common import FlatButton
from gitesh.widgets.dialogs import Modal

# Text tags of the commit list (status letters use "status_<letter>").
LIST_TAGS = {
    "sha": {"foreground": Colors.accent, "font": FONT_MONO_BOLD},
    "subject": {"foreground": Colors.text_bright, "font": FONT_MONO_BOLD},
    "date": {"foreground": Colors.text_faint},
    "path": {"foreground": Colors.text},
    "dim": {"foreground": Colors.text_dim},
    "hover": {"background": Colors.card_hover},
}

# Called with the commit and file of a clicked line.
OpenFile = Callable[[UnpushedCommit, CommittedFile], None]

# Most files named in the Push tooltip before "… and N more".
HINT_FILES = 12


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def summary_text(commits: list[UnpushedCommit], limit: int) -> str:
    """One line over the list: how many commits and distinct files."""
    if not commits:
        return "Nothing to push: every commit is already on the remote."

    files = plural(len(unique_files(commits)), "file")
    count = plural(len(commits), "commit")
    more = f" (only the newest {limit} are listed)" if len(commits) >= limit else ""

    return (
        f"{count} touching {files}{more}. Newest first: "
        '"Undo last commit" takes back the top one. '
        "Click a file to see that commit's changes."
    )


def push_hint_text(commits: list[UnpushedCommit], limit: int = HINT_FILES) -> str:
    """Tooltip of the Push button: counts and the distinct files, a few at most."""
    if not commits:
        return ""

    files = unique_files(commits)
    count = plural(len(commits), "commit")
    lines = [f"{count} touching {plural(len(files), 'file')}:", *files[:limit]]

    if len(files) > limit:
        lines.append(f"… and {len(files) - limit} more")

    return "\n".join(lines)


@dataclass
class ListLayout:
    """The text of the list as (text, tag) pairs, and the file shown on each line.

    files maps a Text line number (1-based) to (commit index, file index).
    """

    parts: list[tuple[str, str]] = field(default_factory=list)
    files: dict[int, tuple[int, int]] = field(default_factory=dict)


def list_lines(commits: list[UnpushedCommit]) -> ListLayout:
    """Lay out the list, to insert in order into a Text widget."""
    layout = ListLayout()
    parts = layout.parts

    # Text lines start at 1, and every line below ends with a newline.
    line = 1

    for index, commit in enumerate(commits):
        if index:
            parts.append(("\n", ""))
            line += 1

        parts.append((commit.short, "sha"))
        parts.append(("  ", ""))
        parts.append((commit.subject, "subject"))
        parts.append((f"  {commit.date}\n", "date"))
        line += 1

        if not commit.files:
            parts.append(("    (no file changes)\n", "dim"))
            line += 1

        for file_index, file in enumerate(commit.files):
            parts.append(("    ", ""))
            parts.append((file.status, f"status_{file.status}"))
            parts.append(("  ", ""))

            if file.orig_path:
                parts.append((f"{file.orig_path} → ", "dim"))

            parts.append((f"{file.path}\n", "path"))
            layout.files[line] = (index, file_index)
            line += 1

    return layout


class UnpushedDialog(Modal):
    """Read-only list of the unpushed commits and their files."""

    def __init__(
        self,
        parent: tk.Misc,
        name: str,
        commits: list[UnpushedCommit],
        limit: int,
        on_open: OpenFile,
        on_undo: Callable[[], None],
    ) -> None:
        super().__init__(parent, f"{name}: unpushed commits", resizable=True)
        self.commits = commits
        self.on_open = on_open
        self.on_undo = on_undo
        self.layout = list_lines(commits)

        # File line under the last button press, opened if the release is on it too.
        self.pressed_line: int | None = None
        tk.Frame(self, bg=Colors.accent, height=3).pack(fill="x", side="top")
        body = tk.Frame(self, bg=Colors.panel, padx=24, pady=20)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text=f"Unpushed commits in {name}",
            font=FONT_UI_TITLE,
            fg=Colors.text_bright,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            body,
            text=summary_text(commits, limit),
            font=FONT_UI,
            fg=Colors.text_dim,
            bg=Colors.panel,
            wraplength=640,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(8, 0))

        # Buttons are packed before the list so they stay visible when the window shrinks.
        buttons = tk.Frame(body, bg=Colors.panel)
        buttons.pack(fill="x", side="bottom", pady=(18, 0))

        FlatButton(
            buttons,
            "Close",
            self.close,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=16,
            pady=6,
        ).pack(side="right")

        if commits:
            FlatButton(buttons, "Copy file list", self.copy, padx=16, pady=6).pack(
                side="right", padx=(0, 8)
            )

            # Takes back the top commit of the list; kept apart, on the left.
            FlatButton(buttons, "Undo last commit…", self.undo, padx=16, pady=6).pack(
                side="left"
            )

            self.build_list(body)

    def build_list(self, body: tk.Frame) -> None:
        """The scrollable, read-only commit list."""
        box = tk.Frame(body, bg=Colors.border)
        box.pack(fill="both", expand=True, pady=(14, 0))
        parts = self.layout.parts
        lines = sum(text.count("\n") for text, _tag in parts)

        self.text = text = tk.Text(
            box,
            height=min(max(lines, 4), 24),
            width=90,
            wrap="none",
            font=FONT_MONO,
            bg=Colors.bg,
            fg=Colors.text,
            bd=0,
            highlightthickness=0,
            padx=10,
            pady=8,
            insertwidth=0,
            selectbackground=Colors.select,
            selectforeground=Colors.text_bright,
            inactiveselectbackground=Colors.select,
        )

        scrollbar = ttk.Scrollbar(
            box,
            orient="vertical",
            command=text.yview,
            style="Thin.Vertical.TScrollbar",
        )

        text.configure(yscrollcommand=scrollbar.set)

        for tag, options in LIST_TAGS.items():
            text.tag_configure(tag, options)

        for letter, color in STATUS_COLORS.items():
            text.tag_configure(
                f"status_{letter}", foreground=color, font=FONT_MONO_BOLD
            )

        text.insert("1.0", *[item for part in parts for item in part])
        text.configure(state="disabled")
        text.bind("<Motion>", self.on_motion)
        text.bind("<Leave>", lambda _event: self.set_hover(None))
        text.bind("<ButtonPress-1>", self.on_press)
        text.bind("<ButtonRelease-1>", self.on_release)
        text.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        scrollbar.pack(side="right", fill="y")

    def line_at(self, event: tk.Event[tk.Misc]) -> int:
        return int(self.text.index(f"@{event.x},{event.y}").split(".")[0])

    def set_hover(self, line: int | None) -> None:
        """Highlight a file line (the hand cursor says it can be clicked)."""
        self.text.tag_remove("hover", "1.0", "end")

        if line is None:
            self.text.configure(cursor="")
        else:
            self.text.tag_add("hover", f"{line}.0", f"{line + 1}.0")
            self.text.configure(cursor="hand2")

    def on_motion(self, event: tk.Event[tk.Misc]) -> None:
        line = self.line_at(event)
        self.set_hover(line if line in self.layout.files else None)

    def on_press(self, event: tk.Event[tk.Misc]) -> str | None:
        """Arm a file line; clicks elsewhere select text as usual."""
        line = self.line_at(event)
        self.pressed_line = line if line in self.layout.files else None
        return "break" if self.pressed_line is not None else None

    def on_release(self, event: tk.Event[tk.Misc]) -> str | None:
        """Open the clicked file at its commit (press and release on the same line).

        Done on release: closing on press would leave the button held over the
        diff view, and moving the mouse before letting go would select its text.
        """

        pressed = self.pressed_line
        self.pressed_line = None

        if pressed is None or self.line_at(event) != pressed:
            return None

        commit_index, file_index = self.layout.files[pressed]
        commit = self.commits[commit_index]
        file = commit.files[file_index]
        self.close()
        self.on_open(commit, file)
        return "break"

    def undo(self) -> None:
        """Close the list, then undo the last commit (it asks for confirmation itself)."""
        self.close()
        self.on_undo()

    def copy(self) -> None:
        """Copy every changed path, once each, one per line."""
        self.clipboard_clear()
        self.clipboard_append("\n".join(unique_files(self.commits)))


def show_unpushed(
    parent: tk.Misc,
    name: str,
    commits: list[UnpushedCommit],
    limit: int,
    on_open: OpenFile,
    on_undo: Callable[[], None],
) -> None:
    """Show the unpushed commits dialog and wait until it's closed."""
    UnpushedDialog(parent, name, commits, limit, on_open, on_undo).show()
