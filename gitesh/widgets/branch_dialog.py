"""The branch picker: switch, create, rename, delete, merge or push a repository's branches.

A filter box over a list of branches, like VS Code's. Typing filters the list;
a name that isn't a branch yet gets a "Create branch" row. Up/Down move the
selection, Enter (or a double-click) switches to it or creates it. The dialog
only returns the choice (BranchChoice); RepoActions confirms and runs git.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from gitesh.branches import (
    BranchChoice,
    PickerRow,
    can_delete,
    can_merge,
    can_push,
    can_rename,
    default_selection,
    picker_rows,
    primary_action,
    row_detail,
)
from gitesh.git import BranchList
from gitesh.text import plural
from gitesh.theme import (
    FONT_MONO,
    FONT_MONO_BOLD,
    FONT_UI,
    FONT_UI_BOLD,
    FONT_UI_TITLE,
    Colors,
)
from gitesh.widgets.common import FlatButton, PlaceholderEntry
from gitesh.widgets.dialogs import Modal
from gitesh.widgets.link_text import LinkText

# Text tags of the branch list.
LIST_TAGS = {
    "marker": {"foreground": Colors.success, "font": FONT_MONO_BOLD},
    "local": {"foreground": Colors.text_bright},
    "current": {"foreground": Colors.text_bright, "font": FONT_MONO_BOLD},
    "remote": {"foreground": Colors.text},
    "create": {"foreground": Colors.accent, "font": FONT_MONO_BOLD},
    "invalid": {"foreground": Colors.danger},
    "detail": {"foreground": Colors.text_faint},
    "selected": {"background": Colors.select},
}

# Rows shown before the list scrolls.
VISIBLE_ROWS = 14


class BranchDialog(Modal):
    """The picker. After show(), choice holds what was picked (None if closed)."""

    def __init__(
        self,
        parent: tk.Misc,
        repo_name: str,
        info: BranchList,
        changed_files: int,
        select: str | None = None,
    ) -> None:
        super().__init__(parent, f"{repo_name}: branches", resizable=True)
        self.info = info

        # Branch to start on (the picker was opened for it), used by the first listing only.
        self.preferred = select

        self.choice: BranchChoice | None = None
        self.rows: list[PickerRow] = []
        self.selected: int | None = None
        self.query: str | None = None
        tk.Frame(self, bg=Colors.accent, height=3).pack(fill="x", side="top")
        body = tk.Frame(self, bg=Colors.panel, padx=24, pady=20)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text=f"Branches in {repo_name}",
            font=FONT_UI_TITLE,
            fg=Colors.text_bright,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x")

        self.entry = PlaceholderEntry(
            body, placeholder="Filter, or type a name for a new branch"
        )

        self.entry.pack(fill="x", pady=(12, 0))
        self.entry.bind("<KeyRelease>", lambda _event: self.refilter())
        self.entry.bind("<Down>", lambda _event: self.move(1))
        self.entry.bind("<Up>", lambda _event: self.move(-1))
        self.entry.bind("<Next>", lambda _event: self.move(VISIBLE_ROWS))
        self.entry.bind("<Prior>", lambda _event: self.move(-VISIBLE_ROWS))
        self.entry.bind("<Return>", self.on_return)
        self.initial_focus = self.entry

        # Buttons are packed before the list so they stay visible when the window shrinks.
        buttons = tk.Frame(body, bg=Colors.panel)
        buttons.pack(fill="x", side="bottom", pady=(16, 0))

        self.primary = FlatButton(
            buttons,
            "Switch",
            self.activate,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=16,
            pady=6,
        )

        self.primary.pack(side="right")

        FlatButton(buttons, "Close", self.close, padx=16, pady=6).pack(
            side="right", padx=(0, 8)
        )

        self.rename_button = FlatButton(
            buttons, "Rename…", lambda: self.pick("rename"), padx=16, pady=6
        )

        self.rename_button.pack(side="left")

        self.delete_button = FlatButton(
            buttons, "Delete…", lambda: self.pick("delete"), padx=16, pady=6
        )

        self.delete_button.pack(side="left", padx=(8, 0))

        self.merge_button = FlatButton(
            buttons,
            "Merge…",
            lambda: self.pick("merge"),
            padx=16,
            pady=6,
            tooltip="Merge the selected branch into the main branch, after a preview",
        )

        self.merge_button.pack(side="left", padx=(8, 0))

        self.push_button = FlatButton(
            buttons,
            "Push",
            lambda: self.pick("push"),
            padx=16,
            pady=6,
            tooltip="Push the selected branch without switching to it",
        )

        self.push_button.pack(side="left", padx=(8, 0))

        # Switching carries uncommitted changes along, which is worth saying up front.
        hint = (
            f"{plural(changed_files, 'uncommitted change')} will come along when switching. "
            "If they'd conflict with the other branch, git refuses and nothing changes."
            if changed_files
            else "Enter switches to the selected branch, or creates the typed one."
        )

        tk.Label(
            body,
            text=hint,
            font=FONT_UI,
            fg=Colors.text_dim,
            bg=Colors.panel,
            wraplength=560,
            justify="left",
            anchor="w",
        ).pack(fill="x", side="bottom", pady=(12, 0))

        self.build_list(body)
        self.refilter()

    def build_list(self, body: tk.Frame) -> None:
        """The scrollable branch list (read-only; a click selects, a double-click activates)."""
        box = tk.Frame(body, bg=Colors.border)
        box.pack(fill="both", expand=True, pady=(10, 0))

        self.text = text = LinkText(
            box,
            self.on_click,
            height=VISIBLE_ROWS,
            width=72,
            wrap="none",
            font=FONT_MONO,
            bg=Colors.bg,
            fg=Colors.text,
            bd=0,
            highlightthickness=0,
            padx=6,
            pady=6,
            insertwidth=0,
            cursor="",
            selectbackground=Colors.bg,
            selectforeground=Colors.text,
            inactiveselectbackground=Colors.bg,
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

        text.bind("<Double-Button-1>", self.on_double_click)

        # Keep the keyboard in the filter box: a click on the list's empty area would
        # otherwise focus the Text, and Up/Down/Enter would stop working.
        text.bind("<FocusIn>", lambda _event: self.entry.focus_set())
        text.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        scrollbar.pack(side="right", fill="y")

    def refilter(self) -> None:
        """Rebuild the rows when the typed text changed."""
        query = self.entry.value()

        if query == self.query:
            return

        self.query = query
        self.rows = picker_rows(self.info, query)
        text = self.text
        text.configure(state="normal")
        text.delete("1.0", "end")

        if not self.rows:
            text.insert("end", "  No branches yet", "detail")

        for index, row in enumerate(self.rows):
            if index:
                text.insert("end", "\n")

            text.insert("end", *self.row_parts(row))

        text.configure(state="disabled")
        text.set_clickable(range(1, len(self.rows) + 1))
        self.select(default_selection(self.rows, self.preferred))
        self.preferred = None

    def row_parts(self, row: PickerRow) -> tuple[str, ...]:
        """The (text, tag, text, tag...) arguments to insert one row."""
        detail = row_detail(row)

        if row.kind == "create":
            tag = "invalid" if row.problem else "create"

            return (
                "  + ",
                tag,
                f"Create branch {row.name}",
                tag,
                f"   {detail}",
                "detail",
            )

        current = row.branch is not None and row.branch.current
        marker = "  ● " if current else "    "
        name_tag = "current" if current else row.kind
        return (marker, "marker", row.name, name_tag, f"   {detail}", "detail")

    def select(self, index: int | None) -> None:
        """Highlight a row and update the buttons for it."""
        self.selected = index
        text = self.text
        text.tag_remove("selected", "1.0", "end")

        if index is not None:
            line = index + 1
            text.tag_add("selected", f"{line}.0", f"{line}.0 lineend +1c")
            text.tag_raise("selected")
            text.see(f"{line}.0")

        row = self.selected_row()
        creating = row is not None and row.kind == "create"
        self.primary.set_text("Create" if creating else "Switch")
        self.primary.set_enabled(primary_action(row) is not None)
        self.rename_button.set_enabled(can_rename(row))
        self.delete_button.set_enabled(can_delete(row))
        self.merge_button.set_enabled(can_merge(row))
        self.push_button.set_enabled(can_push(row))

    def selected_row(self) -> PickerRow | None:
        if self.selected is None or self.selected >= len(self.rows):
            return None

        return self.rows[self.selected]

    def move(self, step: int) -> str:
        """Move the selection by step rows, stopping at the ends."""
        if self.rows:
            current = self.selected if self.selected is not None else -1
            self.select(min(max(current + step, 0), len(self.rows) - 1))

        return "break"

    def on_click(self, line: int) -> None:
        self.select(line - 1)

    def on_return(self, _event: tk.Event[tk.Misc]) -> str:
        """Enter in the filter box."""
        self.activate()
        return "break"

    def on_double_click(self, event: tk.Event[tk.Misc]) -> str:
        """Activate the row under the pointer; double-clicks on the empty area do nothing."""
        line = self.text.line_at(event.x, event.y)
        box = self.text.dlineinfo(f"{line}.0")
        on_line = box is not None and box[1] <= event.y < box[1] + box[3]

        if on_line and 1 <= line <= len(self.rows):
            self.select(line - 1)
            self.activate()

        return "break"

    def activate(self) -> None:
        """Switch to or create the selected row (Enter, double-click or the main button)."""
        row = self.selected_row()
        action = primary_action(row)

        if row is None or action is None:
            self.entry.flash_error()
            return

        self.finish(BranchChoice(action, row.name, row.branch))

    def pick(self, action: str) -> None:
        """Rename… / Delete… / Merge… / Push: close and let the caller confirm."""
        row = self.selected_row()

        if row is None or row.branch is None:
            return

        if action == "rename" and can_rename(row):
            self.finish(BranchChoice("rename", row.name, row.branch))
        elif action == "delete" and can_delete(row):
            self.finish(BranchChoice("delete", row.name, row.branch))
        elif action == "merge" and can_merge(row):
            self.finish(BranchChoice("merge", row.name, row.branch))
        elif action == "push" and can_push(row):
            self.finish(BranchChoice("push", row.name, row.branch))

    def finish(self, choice: BranchChoice) -> None:
        self.choice = choice
        self.close()


def ask_branch(
    parent: tk.Misc,
    repo_name: str,
    info: BranchList,
    changed_files: int,
    select: str | None = None,
) -> BranchChoice | None:
    """Show the branch picker and return what was picked, or None if it was closed.

    select names the local branch to start on, instead of the usual first row.
    """
    dialog = BranchDialog(parent, repo_name, info, changed_files, select)
    dialog.show()
    return dialog.choice
