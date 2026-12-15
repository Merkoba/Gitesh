"""The "Merge branch" dialog: what merging a branch into the main one would do.

It's the local stand-in for a pull request page: the commits that would land, the
files they touch and whether they merge cleanly, all worked out beforehand
(git.merge_preview) without touching the working tree. Conflicts are only reported:
with any, there's no Merge button. The dialog only answers (MergeChoice); RepoActions
runs git.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk

from gitesh.git import MergePreview
from gitesh.text import plural
from gitesh.theme import (
    FONT_MONO,
    FONT_MONO_BOLD,
    FONT_UI,
    FONT_UI_BOLD,
    FONT_UI_TITLE,
    STATUS_COLORS,
    Colors,
)
from gitesh.widgets.common import CheckToggle, FlatButton, PlaceholderEntry
from gitesh.widgets.dialogs import Modal

# Text tags of the list (status letters use "status_<letter>").
LIST_TAGS = {
    "heading": {"foreground": Colors.text_dim, "font": FONT_MONO_BOLD},
    "conflict": {"foreground": Colors.danger},
    "sha": {"foreground": Colors.accent, "font": FONT_MONO_BOLD},
    "subject": {"foreground": Colors.text_bright},
    "path": {"foreground": Colors.text},
    "dim": {"foreground": Colors.text_dim},
}

# Colors of the summary line, by summary_text() kind.
SUMMARY_COLORS = {
    "ok": Colors.success,
    "warning": Colors.warning,
    "danger": Colors.danger,
}


SQUASH_HINT = (
    "The branch's changes land as a single new commit instead of its own commits. "
    "The branch isn't recorded as merged then: keep working on a new branch afterwards, "
    "since merging this one again would bring the same changes twice."
)


@dataclass(frozen=True)
class MergeChoice:
    """What was picked in the dialog. squash_message is None for a normal merge."""

    push: bool
    squash_message: str | None = None


def can_merge(preview: MergePreview) -> bool:
    """Whether the dialog offers Merge: not with conflicts or a main branch that can't be updated."""
    return not preview.conflicts and not preview.diverged


def remote_note(preview: MergePreview) -> str:
    """Extra sentence of the summary about the remote's main branch ("" when there's nothing to say)."""
    target = preview.target
    upstream = preview.target_upstream
    notes: list[str] = []

    if preview.fetch_error is not None:
        notes.append(
            f" Couldn't reach the remote ({preview.fetch_error}), so this is compared "
            f"with {upstream} as it was fetched last."
        )

    if preview.target_behind and not preview.diverged:
        commits = plural(preview.target_behind, "commit")
        notes.append(f" {target} is {commits} behind {upstream}: it's updated first.")

    return "".join(notes)


def summary_text(preview: MergePreview) -> tuple[str, str]:
    """The verdict over the list, as (text, kind): ok, warning (can't be sure) or danger (can't merge)."""
    size = f"{plural(preview.count, 'commit')} touching {plural(len(preview.files), 'file')}."
    note = remote_note(preview)

    if preview.diverged:
        return (
            f"{size} {preview.target} and {preview.target_upstream} each have commits the "
            f"other doesn't, so {preview.target} can't be updated before the merge. Pull it "
            f"first (switch to {preview.target}, then ⋯ → Pull), then come back.{note}",
            "danger",
        )

    if preview.conflicts is None:
        return (
            f"{size} This git can't check for conflicts beforehand (it needs 2.38 or newer): "
            f"if there are any, the merge is taken back.{note}",
            "warning",
        )

    if preview.conflicts:
        return (
            f"{size} {plural(len(preview.conflicts), 'file')} would conflict, so it can't be "
            f"merged from here. Merge {preview.target} into {preview.source} in a terminal, "
            f"solve the conflicts there, then come back.{note}",
            "danger",
        )

    kind = "ok" if preview.fetch_error is None else "warning"
    return f"{size} No conflicts.{note}", kind


def plan_text(preview: MergePreview, squash: bool) -> str:
    """What pressing Merge does, in one paragraph."""
    source = preview.source
    target = preview.target

    how = (
        f"the changes of {source} are added to it as one new commit"
        if squash
        else f"{source} is merged into it"
    )

    return (
        f"{target} is checked out and {how}. "
        f"{source} is kept as it is, and you end up on {target}."
    )


def push_hint(preview: MergePreview) -> str:
    """Tooltip of the push toggle."""
    if preview.target_upstream is None:
        return f"After the merge, {preview.target} is published on the remote."

    return (
        f"{preview.target} is updated from {preview.target_upstream} right before the merge "
        "(so nothing on the remote is missed) and pushed there after it."
    )


def default_squash_message(preview: MergePreview) -> str:
    """Commit message of a squash when none is typed: the only commit's subject, else "Merge <branch>"."""
    if preview.count == 1 and preview.commits:
        subject = preview.commits[0].partition("  ")[2].strip()

        if subject:
            return subject

    return f"Merge {preview.source}"


def list_lines(preview: MergePreview) -> list[tuple[str, str]]:
    """The list as (text, tag) pairs: conflicts first, then the commits, then the files."""
    parts: list[tuple[str, str]] = []

    if preview.conflicts:
        parts.append(("CONFLICTS\n", "heading"))
        parts += [(f"    {path}\n", "conflict") for path in preview.conflicts]
        parts.append(("\n", ""))

    parts.append(("COMMITS\n", "heading"))

    for line in preview.commits:
        sha, _, subject = line.partition("  ")
        parts.append((f"    {sha}", "sha"))
        parts.append((f"  {subject}\n", "subject"))

    hidden = preview.count - len(preview.commits)

    if hidden > 0:
        parts.append((f"    …and {hidden} more\n", "dim"))

    parts.append(("\n", ""))
    parts.append(("FILES\n", "heading"))

    if not preview.files:
        parts.append(("    (no file changes)\n", "dim"))

    for file in preview.files:
        parts.append(("    ", ""))
        parts.append((file.status, f"status_{file.status}"))
        parts.append(("  ", ""))

        if file.orig_path:
            parts.append((f"{file.orig_path} → ", "dim"))

        parts.append((f"{file.path}\n", "path"))

    return parts


class MergeDialog(Modal):
    """Preview of a merge. After show(), choice holds what was picked (None if canceled)."""

    def __init__(
        self, parent: tk.Misc, name: str, preview: MergePreview, squash: bool
    ) -> None:
        title = f"Merge {preview.source} into {preview.target}"
        super().__init__(parent, f"{name}: {title}", resizable=True)
        self.preview = preview
        self.choice: MergeChoice | None = None
        self.push_toggle: CheckToggle | None = None
        self.squash_toggle: CheckToggle | None = None
        self.plan_label: tk.Label | None = None
        self.list_box: tk.Frame | None = None
        mergeable = can_merge(preview)
        text, kind = summary_text(preview)
        tk.Frame(self, bg=Colors.accent, height=3).pack(fill="x", side="top")
        body = tk.Frame(self, bg=Colors.panel, padx=24, pady=20)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text=f"{title}?" if mergeable else title,
            font=FONT_UI_TITLE,
            fg=Colors.text_bright,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            body,
            text=text,
            font=FONT_UI,
            fg=SUMMARY_COLORS[kind],
            bg=Colors.panel,
            wraplength=640,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(8, 0))

        if mergeable:
            self.plan_label = tk.Label(
                body,
                text=plan_text(preview, squash),
                font=FONT_UI,
                fg=Colors.text_dim,
                bg=Colors.panel,
                wraplength=640,
                justify="left",
                anchor="w",
            )

            self.plan_label.pack(fill="x", pady=(6, 0))

        # Buttons are packed before the list so they stay visible when the window shrinks.
        buttons = tk.Frame(body, bg=Colors.panel)
        buttons.pack(fill="x", side="bottom", pady=(18, 0))

        # The squash commit's message, only shown while squashing (see on_squash_change).
        self.message_row = tk.Frame(body, bg=Colors.panel)

        self.message_entry = PlaceholderEntry(
            self.message_row, placeholder=default_squash_message(preview)
        )

        self.message_entry.pack(fill="x")

        if mergeable:
            self.build_merge_controls(buttons, squash)
        else:
            FlatButton(buttons, "Close", self.close, padx=16, pady=6).pack(side="right")

        self.build_list(body, list_lines(preview))

    def build_merge_controls(self, buttons: tk.Frame, squash: bool) -> None:
        """Merge / Cancel and the toggles, for a preview that can be merged."""
        preview = self.preview

        FlatButton(
            buttons,
            "Merge",
            self.on_confirm,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=16,
            pady=6,
        ).pack(side="right")

        FlatButton(buttons, "Cancel", self.close, padx=16, pady=6).pack(
            side="right", padx=(0, 8)
        )

        # Without a remote there's nowhere to push, so the merge stays local.
        if preview.has_remote:
            self.push_toggle = CheckToggle(
                buttons,
                f"Push {preview.target} afterwards",
                checked=True,
                tooltip=push_hint(preview),
            )

            self.push_toggle.pack(side="left", padx=(0, 8))

        self.squash_toggle = CheckToggle(
            buttons,
            "Squash into one commit",
            checked=squash,
            tooltip=SQUASH_HINT,
            on_change=self.on_squash_change,
        )

        self.squash_toggle.pack(side="left")
        self.message_entry.bind("<Return>", lambda _event: self.on_confirm())
        self.on_squash_change(squash)

    def on_squash_change(self, squash: bool) -> None:
        """Show the message box only while squashing, and say what Merge will do."""
        if squash and self.list_box is not None:
            # Packed after the list it would get no room: the list takes all that's left.
            self.message_row.pack(
                fill="x", side="bottom", pady=(14, 0), before=self.list_box
            )
        elif squash:
            self.message_row.pack(fill="x", side="bottom", pady=(14, 0))
        else:
            self.message_row.pack_forget()

        if self.plan_label is not None:
            self.plan_label.configure(text=plan_text(self.preview, squash))

    def build_list(self, body: tk.Frame, parts: list[tuple[str, str]]) -> None:
        """The scrollable, read-only list of conflicts, commits and files."""
        self.list_box = box = tk.Frame(body, bg=Colors.border)
        box.pack(fill="both", expand=True, pady=(14, 0))
        lines = sum(part.count("\n") for part, _tag in parts)

        text = tk.Text(
            box,
            height=min(max(lines, 4), 22),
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
        text.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        scrollbar.pack(side="right", fill="y")

    def on_confirm(self) -> None:
        push = self.push_toggle is not None and self.push_toggle.checked
        squash = self.squash_toggle is not None and self.squash_toggle.checked
        typed = self.message_entry.value().strip()
        message = (typed or default_squash_message(self.preview)) if squash else None
        self.choice = MergeChoice(push, message)
        self.close()


def ask_merge(
    parent: tk.Misc, name: str, preview: MergePreview, squash: bool
) -> MergeChoice | None:
    """Show the merge preview (squash: how its toggle starts). Returns the choice, or None if canceled."""
    dialog = MergeDialog(parent, name, preview, squash)
    dialog.show()
    return dialog.choice
