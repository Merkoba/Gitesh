"""A repository card in the left pane: header buttons, commit input and changed files."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, Protocol

from gitesh.config import RepoEntry
from gitesh.git import FileChange, RepoStatus
from gitesh.system import CONTEXT_MENU_EVENTS
from gitesh.text import plural
from gitesh.theme import (
    FONT_UI,
    FONT_UI_BOLD,
    FONT_UI_MONO_BOLD,
    FONT_UI_SMALL,
    FONT_UI_SMALL_BOLD,
    FONT_UI_STRIKE,
    STATUS_COLORS,
    STATUS_LABELS,
    Colors,
)
from gitesh.widgets.common import (
    ENTRY_BORDER,
    FlatButton,
    PlaceholderEntry,
    Tooltip,
    pointer_inside,
)

# Rendering thousands of rows would make the pane sluggish.
MAX_FILES_SHOWN = 300

# A message box starting with this filters the card's file list instead of being a commit message.
FILTER_PREFIX = "/"

# Typed twice it escapes the filter: "//var moved" commits "/var moved".
ESCAPED_PREFIX = FILTER_PREFIX * 2

# Most branch names spelled out by the "other branches have unpushed commits" hint.
MAX_BRANCHES_NAMED = 3

# Pixels kept free at the right of the info line when wrapping it (the label's own padding).
INFO_WRAP_MARGIN = 4

# How long an operation runs before its busy text covers the message box. Quick
# ones (a local commit) finish first, so the text doesn't flash for a split second.
BUSY_OVERLAY_DELAY_MS = 500


class CardHandler(Protocol):
    """What a card asks the application to do. Implemented by App."""

    def on_commit(self, repo_path: str, message: str, push: bool = False) -> None: ...

    def message_history(self, repo_path: str) -> list[str]: ...

    def on_suggest_message(self, repo_path: str) -> None: ...

    def on_push(self, repo_path: str) -> None: ...

    def on_tag(self, repo_path: str) -> None: ...

    def on_branches(self, repo_path: str, select: str | None = None) -> None: ...

    def on_refresh(self, repo_path: str) -> None: ...

    def on_menu(self, repo_path: str, anchor: tk.Widget) -> None: ...

    def on_select_file(self, repo_path: str, change: FileChange) -> None: ...

    def on_file_menu(
        self,
        repo_path: str,
        change: FileChange,
        anchor: tk.Widget,
        event: tk.Event[tk.Misc],
    ) -> None: ...

    def on_discard_file(self, repo_path: str, change: FileChange) -> None: ...

    def on_discard_all(self, repo_path: str) -> None: ...

    def on_collapse(self, repo_path: str, collapsed: bool) -> None: ...


@dataclass(frozen=True)
class PrimaryButton:
    """What the button next to the message box shows and does (action None = disabled)."""

    text: str
    action: Literal["commit", "push"] | None


def can_push(status: RepoStatus | None) -> bool:
    """Whether the branch has a remote to push to (not detached, no status error)."""
    return (
        status is not None
        and not status.error
        and status.has_remote
        and status.branch != "(detached)"
    )


def is_repo_clean(status: RepoStatus | None) -> bool:
    """Whether a repo has no uncommitted changes, no unpushed/incoming commits, and no error."""
    return (
        status is not None
        and not status.error
        and not status.files
        and status.ahead == 0
        and status.behind == 0
        and not status.unpushed_branches
    )


def other_branches_hint(names: list[str]) -> str:
    """Info line for branches that aren't checked out but hold unpushed commits ("" for none)."""
    if not names:
        return ""

    if len(names) == 1:
        return f"{names[0]} has unpushed commits. Click to see it in the branches."

    shown = ", ".join(names[:MAX_BRANCHES_NAMED])
    more = len(names) - MAX_BRANCHES_NAMED
    listed = f"{shown} and {more} more" if more > 0 else shown
    return f"{len(names)} other branches have unpushed commits: {listed}."


def has_push(status: RepoStatus | None) -> bool:
    """Whether a push would upload something: unpushed commits, or a new branch to publish.

    A new branch with no commits of its own yet (made from one already on the
    remote) can still be published, so it exists there and tracks it.
    """
    if status is None or not can_push(status):
        return False

    return status.ahead > 0 or (status.upstream is None and status.has_head)


def primary_button(
    status: RepoStatus | None, busy: bool, filtering: bool = False
) -> PrimaryButton:
    """Commit while there are changes, then Push (N) once they're all committed.

    A new branch without an upstream and without commits of its own reads Publish.

    Like VS Code: the button never pushes while there's something to commit, so
    clicking it after typing a message can't push by accident. While the repo is
    busy it keeps its label and is only disabled: the busy text goes over the
    message box, so the button doesn't jump between labels.

    While the box holds a file filter (filtering), Commit is disabled the same
    way, so the filter can't become a commit message. Push doesn't read the box,
    so it stays.
    """
    idle = idle_button(status)

    if busy or (filtering and idle.action == "commit"):
        return PrimaryButton(idle.text, None)

    return idle


def idle_button(status: RepoStatus | None) -> PrimaryButton:
    """The primary button of a repo that isn't busy (see primary_button())."""
    if status is None or status.error:
        return PrimaryButton("Commit", None)

    if status.files:
        return PrimaryButton("Commit", "commit")

    if not has_push(status):
        return PrimaryButton("Push", None)

    if status.ahead > 0:
        return PrimaryButton(f"Push ({status.ahead})", "push")

    return PrimaryButton("Publish", "push")


def split_path(path: str) -> tuple[str, str]:
    """Split a repo-relative path into (file name, parent folder)."""
    pure = PurePosixPath(path)
    parent = str(pure.parent)
    return pure.name, "" if parent == "." else parent


def filter_query(message: str) -> str | None:
    """The file filter typed in the message box: the text after a leading "/", else None.

    An empty filter (just "/") is still a filter, so it already blocks the commit.
    A doubled "//" isn't a filter but a message starting with "/" (see box_to_message()).
    """
    if not message.startswith(FILTER_PREFIX) or message.startswith(ESCAPED_PREFIX):
        return None

    return message[len(FILTER_PREFIX) :].strip()


def message_placeholder(filter_enabled: bool) -> str:
    """The hint shown in the empty message box, mentioning the filter only when it's on."""
    return "Message or /filter" if filter_enabled else "Message (Enter to commit)"


def box_to_message(text: str) -> str:
    """The commit message for the box's text: a leading "//" commits as a single "/"."""
    return text[len(FILTER_PREFIX) :] if text.startswith(ESCAPED_PREFIX) else text


def message_to_box(message: str) -> str:
    """The box text for a message (history, ✨, undo): a leading "/" is doubled so it isn't a filter."""
    return FILTER_PREFIX + message if message.startswith(FILTER_PREFIX) else message


def filter_files(files: list[FileChange], query: str) -> list[FileChange]:
    """The files whose path holds every word of the query, ignoring case (all of them for "")."""
    words = query.lower().split()
    return [change for change in files if all(w in change.path.lower() for w in words)]


def filter_count_text(matches: int, total: int, filtering: bool) -> str:
    """The CHANGES pill: the file count, or "matches/total" while filtering."""
    return f"{matches}/{total}" if filtering else str(total)


def stat_texts(added: int | None, deleted: int | None) -> tuple[str, str]:
    """The green "+N" and red "-N" texts of a line count, empty for a side that is zero or unknown."""
    return (f"+{added}" if added else "", f"-{deleted}" if deleted else "")


def badge_hint(status: RepoStatus) -> str:
    """Tooltip of the collapsed card's badge: the changed files and their line totals."""
    hint = plural(len(status.files), "changed file")
    totals = " ".join(text for text in stat_texts(*status.line_totals()) if text)
    return f"{hint}  ·  {totals}" if totals else hint


def pack_moves[T](current: list[T], wanted: list[T]) -> list[tuple[T, T | None]]:
    """The fewest repacks that turn the current order of rows into the wanted one.

    Each move is (item, item to pack it before), None meaning the end. Items of
    current that aren't wanted are ignored (the caller destroys them), and items
    of wanted that aren't in current are new rows to pack. Rows already in place
    aren't touched, so one changed file doesn't repack the whole list.
    """
    keep = set(wanted)
    order = [item for item in current if item in keep]
    moves: list[tuple[T, T | None]] = []

    for index, item in enumerate(wanted):
        if index < len(order) and order[index] == item:
            continue

        if item in order:
            order.remove(item)

        order.insert(index, item)
        before = order[index + 1] if index + 1 < len(order) else None
        moves.append((item, before))

    return moves


class FileRow(tk.Frame):
    """One changed file: status letter, name, folder, line counts and a Discard button."""

    def __init__(
        self,
        master: tk.Misc,
        change: FileChange,
        on_select: Callable[[], None],
        on_discard: Callable[[], None],
        on_menu: Callable[[tk.Widget, tk.Event[tk.Misc]], None],
    ) -> None:
        super().__init__(master, bg=Colors.card)
        self.change = change
        self.selected = False
        self.hovered = False

        self.discard_button = FlatButton(
            self,
            "Discard",
            on_discard,
            kind="ghost_danger",
            font=FONT_UI_SMALL,
            padx=6,
            pady=0,
            tooltip="Discard the changes of this file",
        )

        self.discard_button.pack(side="right", padx=(4, 2))

        # Added / deleted lines, packed on the right before the name and the folder
        # so a narrow sidebar clips those and not the counts.
        self.deleted_label = tk.Label(
            self, fg=Colors.deleted, bg=Colors.card, font=FONT_UI_SMALL, padx=0
        )

        self.deleted_label.pack(side="right", padx=(4, 0))

        self.added_label = tk.Label(
            self, fg=Colors.added, bg=Colors.card, font=FONT_UI_SMALL, padx=0
        )

        self.added_label.pack(side="right", padx=(6, 0))
        self.letter = tk.Label(self, bg=Colors.card, font=FONT_UI_MONO_BOLD, width=2)
        self.letter.pack(side="left", padx=(2, 2))
        self.name_label = tk.Label(self, fg=Colors.text, bg=Colors.card, anchor="w")
        self.name_label.pack(side="left")

        self.folder_label = tk.Label(
            self,
            fg=Colors.text_faint,
            bg=Colors.card,
            font=FONT_UI_SMALL,
            anchor="w",
        )

        self.folder_label.pack(side="left", padx=(6, 0))
        self.tooltip = Tooltip(self.name_label, "")
        self.shown_key: tuple[object, ...] | None = None
        self.set_change(change)

        def open_menu(event: tk.Event[tk.Misc]) -> str:
            on_menu(self, event)

            # "break" keeps Control+click (macOS) from also selecting the row.
            return "break"

        for widget in self.parts():
            widget.bind("<Button-1>", lambda _event: on_select(), add="+")
            widget.bind("<Enter>", self.on_enter, add="+")
            widget.bind("<Leave>", self.on_leave, add="+")

            for event_name in CONTEXT_MENU_EVENTS:
                widget.bind(event_name, open_menu)

        self.discard_button.bind("<Enter>", self.on_enter, add="+")
        self.discard_button.bind("<Leave>", self.on_leave, add="+")

    def parts(self) -> tuple[tk.Frame | tk.Label, ...]:
        """The row and its labels: what selects the file on a click and follows the row's background."""
        return (
            self,
            self.letter,
            self.name_label,
            self.folder_label,
            self.added_label,
            self.deleted_label,
        )

    def set_change(self, change: FileChange) -> None:
        """Show a change, reconfiguring the labels only when what they show differs.

        Rows are kept across status updates (see RepoCard.update_files()), so a
        file whose letter changes (M -> D) is updated in place, not rebuilt.
        """
        self.change = change
        added, deleted = stat_texts(change.added, change.deleted)
        key = (change.path, change.status, change.orig_path, added, deleted)

        if key == self.shown_key:
            return

        self.shown_key = key
        name, folder = split_path(change.path)
        color = STATUS_COLORS.get(change.status, Colors.text)
        name_font = FONT_UI_STRIKE if change.status == "D" else FONT_UI
        self.letter.configure(text=change.status, fg=color)
        self.name_label.configure(text=name, font=name_font)
        self.folder_label.configure(text=folder)
        self.added_label.configure(text=added)
        self.deleted_label.configure(text=deleted)
        hint = f"{STATUS_LABELS.get(change.status, change.status)}: {change.path}"

        if change.orig_path:
            hint += f"\n(renamed from {change.orig_path})"

        self.tooltip.text = hint

    def on_enter(self, _event: tk.Event[tk.Misc]) -> None:
        self.hovered = True
        self.repaint()

    def on_leave(self, _event: tk.Event[tk.Misc]) -> None:
        # Moving between the row and its own labels fires Leave on the row.
        self.hovered = pointer_inside(self)
        self.repaint()

    def set_selected(self, selected: bool) -> None:
        if selected != self.selected:
            self.selected = selected
            self.repaint()

    def repaint(self) -> None:
        bg = (
            Colors.select
            if self.selected
            else Colors.card_hover
            if self.hovered
            else Colors.card
        )

        for widget in self.parts():
            widget.configure(bg=bg)

        self.discard_button.refresh_colors()


class RepoCard(tk.Frame):
    """Card for one registered repository."""

    def __init__(self, master: tk.Misc, entry: RepoEntry, handler: CardHandler) -> None:
        super().__init__(
            master,
            bg=Colors.card,
            highlightthickness=1,
            highlightbackground=Colors.border,
            highlightcolor=Colors.border,
        )

        self.entry = entry
        self.handler = handler
        self.status: RepoStatus | None = None

        # Branch the info line links to (it's the "other branches" hint then), and the line's color.
        self.info_branch: str | None = None
        self.info_color = Colors.text_dim

        self.primary = PrimaryButton("Commit", None)
        self.collapsed = False
        self.dragging = False
        self.busy_text: str | None = None
        self.busy_overlay_job: str | None = None
        self.selected_path: str | None = None
        self.rows: list[FileRow] = []

        # Up/Down recall: -1 is the text the user was typing (kept in history_draft).
        self.history_index = -1
        self.history_draft = ""

        # The file filter typed as "/words" in the message box (None = not filtering).
        # filter_enabled follows the file_filter setting (set_filter_enabled()).
        self.filter_text: str | None = None
        self.filter_enabled = True

        self.build_header()
        self.build_body()
        self.update_all()

    def build_header(self) -> None:
        header = tk.Frame(self, bg=Colors.card)
        header.pack(fill="x", padx=8, pady=(8, 6))

        # Right-side buttons are packed first so they never get clipped.
        self.menu_button = FlatButton(
            header,
            "⋯",
            self.open_menu,
            kind="ghost",
            font=FONT_UI_BOLD,
            padx=8,
            pady=1,
            tooltip="More actions",
        )

        self.menu_button.pack(side="right")

        self.refresh_button = FlatButton(
            header,
            "↻",
            lambda: self.handler.on_refresh(self.entry.path),
            kind="ghost",
            font=FONT_UI_BOLD,
            padx=7,
            pady=1,
            tooltip="Refresh",
        )

        self.refresh_button.pack(side="right", padx=(2, 0))

        self.tag_button = FlatButton(
            header,
            "Tag",
            lambda: self.handler.on_tag(self.entry.path),
            kind="ghost",
            font=FONT_UI_SMALL,
            padx=8,
            pady=2,
            tooltip="Tag with the commit count and push it",
        )

        self.tag_button.pack(side="right", padx=(2, 0))

        # Drag handle: the Sidebar binds the drag to it (see Sidebar.bind_drag).
        self.grip = tk.Label(
            header,
            text="✥",
            bg=Colors.card,
            fg=Colors.text_faint,
            font=FONT_UI_BOLD,
            cursor="fleur",
            padx=6,
        )

        self.grip.pack(side="right", padx=(2, 0))
        self.grip.bind("<Enter>", lambda _event: self.hover_grip(True))
        self.grip.bind("<Leave>", lambda _event: self.hover_grip(False))
        Tooltip(self.grip, "Drag to reorder")

        self.toggle_button = FlatButton(
            header,
            "▾",
            self.toggle,
            kind="ghost",
            padx=4,
            pady=0,
            tooltip="Collapse / expand",
        )

        self.toggle_button.pack(side="left")

        self.name_label = tk.Label(
            header,
            text=self.entry.name,
            bg=Colors.card,
            fg=Colors.text_bright,
            font=FONT_UI_BOLD,
        )

        self.name_label.pack(side="left", padx=(2, 8))
        self.name_label.bind("<Button-1>", lambda _event: self.toggle())
        Tooltip(self.name_label, self.entry.path)

        self.branch_label = tk.Label(
            header, text="", bg=Colors.card, fg=Colors.text_dim, font=FONT_UI_SMALL
        )

        self.branch_label.pack(side="left")

        # Clicking the branch name opens the branch picker (also in the ⋯ menu).
        self.branch_label.bind(
            "<Button-1>", lambda _event: self.handler.on_branches(self.entry.path)
        )

        self.branch_label.bind("<Enter>", lambda _event: self.hover_branch(True))
        self.branch_label.bind("<Leave>", lambda _event: self.hover_branch(False))
        Tooltip(self.branch_label, "Switch, create, rename or delete branches")

        # Changed-file count shown in the header while the card is collapsed (packed by update_badge).
        self.badge = tk.Label(
            header,
            text="",
            bg=Colors.pill,
            fg=Colors.modified,
            font=FONT_UI_SMALL_BOLD,
            padx=7,
        )

        self.badge.bind("<Button-1>", lambda _event: self.toggle())
        self.badge_tooltip = Tooltip(self.badge, "")

    def build_body(self) -> None:
        self.body = tk.Frame(self, bg=Colors.card)
        self.body.pack(fill="x", padx=10, pady=(0, 10))
        self.body.grid_columnconfigure(0, weight=1)
        message_row = tk.Frame(self.body, bg=Colors.card)
        message_row.grid(row=0, column=0, sticky="ew")

        self.primary_button = FlatButton(
            message_row,
            "Commit",
            self.on_primary,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=14,
            pady=0,
        )

        # Stretched to the entry's height, inset a bit more than its barely visible
        # border, so the bright button doesn't look taller than the entry.
        self.primary_button.pack(
            side="right", fill="y", padx=(6, 0), pady=ENTRY_BORDER + 1
        )

        # Only set while the button pushes (see update_primary), empty shows nothing.
        self.primary_tooltip = Tooltip(self.primary_button, "")

        # Packed by set_suggest_visible() when the message_command setting is set.
        self.suggest_button = FlatButton(
            message_row,
            "✨",
            lambda: self.handler.on_suggest_message(self.entry.path),
            kind="ghost",
            padx=6,
            pady=0,
            tooltip="Write a message with the message_command setting (Ctrl+Space)",
        )

        self.suggest_visible = False

        self.message = PlaceholderEntry(
            message_row,
            placeholder=message_placeholder(self.filter_enabled),
            focus_ring=False,
        )

        self.message.pack(side="left", fill="x", expand=True)

        # Every change of the box's text (typing, history, ✨, clearing) updates
        # the file filter, so it never goes out of sync with what the box shows.
        # The variable starts with the box's text, so the placeholder already shown survives.
        self.message_var = tk.StringVar(self.message, value=self.message.get())
        self.message.configure(textvariable=self.message_var)
        self.message_var.trace_add("write", lambda *_args: self.on_message_change())
        self.message.bind("<Return>", self.on_enter_key)
        self.message.bind("<KP_Enter>", self.on_enter_key)
        self.message.bind("<Control-Return>", self.on_control_enter_key)
        self.message.bind("<Control-KP_Enter>", self.on_control_enter_key)
        self.message.bind("<Up>", lambda _event: self.recall_message(1))
        self.message.bind("<Down>", lambda _event: self.recall_message(-1))
        self.message.bind("<Escape>", self.on_escape_key)
        self.message.bind("<Control-space>", self.on_suggest_key)

        # Busy text ("Pushing…") shown over the message box while the repo is busy,
        # instead of a line that appears and disappears and makes the card jump.
        # It covers the box without touching its text, so a typed message is kept.
        self.busy_overlay = tk.Label(
            self.message,
            text="",
            bg=Colors.input,
            fg=Colors.accent,
            font=FONT_UI,
            anchor="w",
            padx=0,
            pady=0,
            bd=0,
        )

        self.info_label = tk.Label(
            self.body,
            text="",
            bg=Colors.card,
            fg=Colors.text_dim,
            font=FONT_UI_SMALL,
            anchor="w",
            justify="left",
        )

        self.info_label.grid(row=1, column=0, sticky="ew", pady=(6, 0))

        # Wrap the line at the card's width instead of clipping it. A little less than
        # the label's width, so the wrapped text never asks for more room than it has.
        self.info_label.bind(
            "<Configure>",
            lambda event: self.info_label.configure(
                wraplength=max(event.width - INFO_WRAP_MARGIN, 1)
            ),
        )

        self.info_label.bind("<Button-1>", lambda _event: self.click_info())
        self.info_label.bind("<Enter>", lambda _event: self.hover_info(True))
        self.info_label.bind("<Leave>", lambda _event: self.hover_info(False))
        self.changes_header = tk.Frame(self.body, bg=Colors.card)
        self.changes_header.grid(row=2, column=0, sticky="ew", pady=(10, 4))

        self.changes_label = tk.Label(
            self.changes_header,
            text="CHANGES",
            bg=Colors.card,
            fg=Colors.text_dim,
            font=FONT_UI_SMALL_BOLD,
        )

        self.changes_label.pack(side="left")

        self.count_label = tk.Label(
            self.changes_header,
            text="0",
            bg=Colors.pill,
            fg=Colors.text,
            font=FONT_UI_SMALL_BOLD,
            padx=7,
        )

        self.count_label.pack(side="left", padx=(8, 0))

        # Added / deleted lines of all the changed files together.
        self.total_added_label = tk.Label(
            self.changes_header,
            fg=Colors.added,
            bg=Colors.card,
            font=FONT_UI_SMALL_BOLD,
            padx=0,
        )

        self.total_added_label.pack(side="left", padx=(8, 0))

        self.total_deleted_label = tk.Label(
            self.changes_header,
            fg=Colors.deleted,
            bg=Colors.card,
            font=FONT_UI_SMALL_BOLD,
            padx=0,
        )

        self.total_deleted_label.pack(side="left", padx=(4, 0))
        hint = "Lines added and deleted in all the changed files"
        Tooltip(self.total_added_label, hint)
        Tooltip(self.total_deleted_label, hint)

        self.discard_all_button = FlatButton(
            self.changes_header,
            "Discard all",
            lambda: self.handler.on_discard_all(self.entry.path),
            kind="ghost_danger",
            font=FONT_UI_SMALL,
            padx=8,
            pady=1,
            tooltip="Discard every change in this repository",
        )

        self.discard_all_button.pack(side="right")
        self.files_frame = tk.Frame(self.body, bg=Colors.card)
        self.files_frame.grid(row=3, column=0, sticky="ew")

        # "… and N more files" under the rows, shown past MAX_FILES_SHOWN.
        self.more_label = tk.Label(
            self.body,
            text="",
            bg=Colors.card,
            fg=Colors.text_faint,
            font=FONT_UI_SMALL,
            anchor="w",
        )

        self.more_label.grid(row=4, column=0, sticky="ew", padx=6, pady=(4, 0))
        self.more_label.grid_remove()

    def set_entry(self, entry: RepoEntry) -> None:
        """Update the name/path after a settings change."""
        self.entry = entry
        self.name_label.configure(text=entry.name)

    def update_status(self, status: RepoStatus) -> None:
        """Show a new status snapshot (nothing to do when it's the same as the last one)."""
        if status == self.status:
            return

        self.status = status
        self.update_all()

    def update_all(self) -> None:
        self.update_branch()
        self.update_primary()
        self.update_info()
        self.update_files()
        self.update_badge()

    def hover_grip(self, inside: bool) -> None:
        """Brighten the drag handle under the pointer (it stays bright while dragging)."""
        bright = inside or self.dragging
        self.grip.configure(fg=Colors.text if bright else Colors.text_faint)

    def set_dragging(self, dragging: bool) -> None:
        """Outline the card while it's being dragged to another place in the list."""
        self.dragging = dragging
        color = Colors.accent if dragging else Colors.border
        self.configure(highlightbackground=color, highlightcolor=color)
        self.hover_grip(pointer_inside(self.grip))

    def hover_branch(self, inside: bool) -> None:
        """Brighten the branch name under the pointer, a hint that it can be clicked."""
        hovered = inside and self.status is not None and self.status.has_head
        self.branch_label.configure(fg=Colors.text if hovered else Colors.text_dim)

    def update_branch(self) -> None:
        status = self.status

        if status is None or status.error:
            self.branch_label.configure(text="")
            return

        text = status.branch or "?"

        if status.ahead:
            text += f"  ↑{status.ahead}"

        if status.behind:
            text += f"  ↓{status.behind}"

        self.branch_label.configure(text=text)

    def update_primary(self) -> None:
        """The main button: Commit while there are changes, else Push (N) (see primary_button())."""
        idle = self.busy_text is None
        self.tag_button.set_enabled(idle)
        self.suggest_button.set_enabled(idle)
        self.refresh_button.set_enabled(idle)
        self.discard_all_button.set_enabled(idle)
        filtering = self.filter_text is not None
        self.primary = primary_button(self.status, not idle, filtering)
        self.primary_button.set_text(self.primary.text)
        self.primary_button.set_enabled(self.primary.action is not None)
        push = self.primary.action == "push"

        self.primary_tooltip.text = (
            "Ctrl+Enter in the message box pushes too" if push else ""
        )

    def on_primary(self) -> None:
        """Commit with the typed message, or push, depending on what the button shows."""
        action = self.primary.action

        if action == "commit":
            self.handler.on_commit(self.entry.path, self.message_text())
        elif action == "push":
            self.handler.on_push(self.entry.path)

    def update_info(self) -> None:
        """Small status line: errors and hints. Hidden when empty.

        Busy text goes over the message box instead (see update_busy_overlay()).
        """
        status = self.status
        text = ""
        color = Colors.text_dim
        branch: str | None = None

        if status is None:
            text = "Loading…"
        elif status.error:
            text, color = status.error, Colors.danger
        elif not status.has_head:
            text = "No commits yet"
        elif status.behind:
            text, color = (
                f"{plural(status.behind, 'incoming commit')}. Use ⋯ → Pull.",
                Colors.warning,
            )
        elif not status.has_remote:
            text = "No remote configured"
        elif status.branch == "(detached)":
            text = "Detached HEAD: check out a branch to push."
        elif status.upstream is None:
            action = "Publish" if status.ahead == 0 else "Push"
            text = f"Branch not published yet. {action} will set the upstream."
        elif status.unpushed_branches:
            # This hint is a link: a click opens the branch picker on the first branch.
            text = other_branches_hint(status.unpushed_branches)
            branch = status.unpushed_branches[0]

        self.info_branch = branch
        self.info_color = color
        cursor = "hand2" if branch else ""
        self.info_label.configure(text=text, fg=color, cursor=cursor)

        if text:
            self.info_label.grid()
        else:
            self.info_label.grid_remove()

    def click_info(self) -> None:
        """A click on the "other branches have unpushed commits" hint opens the picker on that branch."""
        if self.info_branch is not None:
            self.handler.on_branches(self.entry.path, self.info_branch)

    def hover_info(self, inside: bool) -> None:
        """Brighten the info line under the pointer while it's a link."""
        bright = inside and self.info_branch is not None
        self.info_label.configure(fg=Colors.text if bright else self.info_color)

    def update_badge(self) -> None:
        """Show the number of changed files next to the branch while the card is collapsed."""
        count = len(self.status.files) if self.status else 0

        if not self.collapsed or count == 0:
            self.badge.pack_forget()
            return

        self.badge.configure(text=f"● {count}")
        self.badge_tooltip.text = badge_hint(self.status) if self.status else ""

        if not self.badge.winfo_manager():
            self.badge.pack(side="left", padx=(8, 0))

    def update_files(self) -> None:
        """Make the file rows match the status, reusing the rows of files still listed.

        Rebuilding every row on each change made the sidebar jump: new rows are
        measured at almost no height at first, so the list shrank for a moment
        and the scroll position was clamped to it (often back to the top).
        Rows are kept by path instead, only added files get new rows, and rows
        are only repacked when their order changes.
        """
        files = self.status.files if self.status else []
        filtering = self.filter_text is not None

        # The filter runs before the row cap, so it also finds files past MAX_FILES_SHOWN.
        matches = filter_files(files, self.filter_text) if self.filter_text else files

        shown = matches[:MAX_FILES_SHOWN]
        count = filter_count_text(len(matches), len(files), filtering)
        self.count_label.configure(text=count)
        totals = self.status.line_totals() if self.status else (0, 0)
        added, deleted = stat_texts(*totals)
        self.total_added_label.configure(text=added)
        self.total_deleted_label.configure(text=deleted)
        old_rows = {row.change.path: row for row in self.rows}
        rows: list[FileRow] = []

        for change in shown:
            row = old_rows.pop(change.path, None)

            if row is None:
                row = FileRow(
                    self.files_frame,
                    change,
                    self.make_select(change.path),
                    self.make_discard(change.path),
                    self.make_file_menu(change.path),
                )

                row.set_selected(change.path == self.selected_path)
            else:
                row.set_change(change)

            rows.append(row)

        for row in old_rows.values():
            row.destroy()

        for row, before in pack_moves(self.rows, rows):
            if before is None:
                row.pack(fill="x", pady=0)
            else:
                row.pack(fill="x", pady=0, before=before)

        self.rows = rows
        hidden = len(matches) - len(shown)

        if hidden > 0:
            self.more_label.configure(text=f"… and {hidden} more files")
            self.more_label.grid()
        elif files and not matches:
            self.more_label.configure(text="No files match the filter")
            self.more_label.grid()
        else:
            self.more_label.grid_remove()

        if files:
            self.changes_header.grid()
            self.files_frame.grid()
        else:
            self.changes_header.grid_remove()
            self.files_frame.grid_remove()

    def make_select(self, path: str) -> Callable[[], None]:
        def select() -> None:
            change = self.find_change(path)

            if change is not None:
                self.open_file(change)

        return select

    def open_file(self, change: FileChange) -> None:
        """Show a file of this card in the diff pane, clearing the file filter first.

        Cleared before the app moves the focus to the diff pane, so the box
        shows its placeholder again once it loses the focus.
        """
        if self.filter_text is not None:
            self.message.clear()

        self.handler.on_select_file(self.entry.path, change)

    def on_message_change(self) -> None:
        """Filter the file rows (and block Commit) while the box starts with FILTER_PREFIX."""
        text = self.message.value()
        query = filter_query(text) if self.filter_enabled else None

        if query == self.filter_text:
            return

        self.filter_text = query
        self.update_primary()
        self.update_files()

    def set_filter_enabled(self, enabled: bool) -> None:
        """Turn the "/" file filter on or off (the file_filter setting).

        Turning it off while filtering shows every file again and lets the
        text in the box be committed as it is.
        """
        if enabled == self.filter_enabled:
            return

        self.filter_enabled = enabled
        self.message.set_placeholder(message_placeholder(enabled))
        self.on_message_change()

    def box_text(self, message: str) -> str:
        """A message as it goes in the box: escaped with "//" only while the filter is on."""
        return message_to_box(message) if self.filter_enabled else message

    def on_escape_key(self, _event: tk.Event[tk.Misc]) -> str:
        """Escape: drop the file filter (if any) and leave the box."""
        if self.filter_text is not None:
            self.message.clear()

        self.release_message()
        return "break"

    def make_discard(self, path: str) -> Callable[[], None]:
        def discard() -> None:
            change = self.find_change(path)

            if change is not None and self.busy_text is None:
                self.handler.on_discard_file(self.entry.path, change)

        return discard

    def make_file_menu(
        self, path: str
    ) -> Callable[[tk.Widget, tk.Event[tk.Misc]], None]:
        def open_menu(anchor: tk.Widget, event: tk.Event[tk.Misc]) -> None:
            change = self.find_change(path)

            if change is not None:
                self.handler.on_file_menu(self.entry.path, change, anchor, event)

        return open_menu

    def find_change(self, path: str) -> FileChange | None:
        """Latest FileChange for a path (rows can hold slightly stale ones)."""
        return self.status.find(path) if self.status else None

    def set_selected(self, path: str | None) -> None:
        """Highlight the row of the file shown in the diff pane."""
        self.selected_path = path

        for row in self.rows:
            row.set_selected(row.change.path == path)

    def set_busy(self, text: str | None) -> None:
        """Show an operation in progress (disables the action buttons)."""
        self.busy_text = text
        self.update_primary()
        self.update_busy_overlay()

    def update_busy_overlay(self) -> None:
        """Cover the message box with the busy text after a short delay, or uncover it when idle."""
        if self.busy_overlay_job is not None:
            self.after_cancel(self.busy_overlay_job)
            self.busy_overlay_job = None

        if self.busy_text is None:
            self.busy_overlay.place_forget()
            return

        # Typing would go into the box while it's busy, so the focus leaves it right away.
        self.release_message()
        delay = BUSY_OVERLAY_DELAY_MS
        self.busy_overlay_job = self.after(delay, self.show_busy_overlay)

    def show_busy_overlay(self) -> None:
        """Put the busy text over the message box (once the delay has passed)."""
        self.busy_overlay_job = None

        if self.busy_text is None or not self.winfo_exists():
            return

        self.busy_overlay.configure(text=self.busy_text)

        # place() measures from inside the box's border and padding, so this covers
        # just its text area and the busy text starts where typed text does.
        self.busy_overlay.place(x=0, y=0, relwidth=1, relheight=1)

    def clear_message(self) -> None:
        """Empty the box after a commit, and stop its cursor blinking."""
        self.message.clear()
        self.history_index = -1
        self.release_message()

    def message_focused(self) -> bool:
        """Whether the message box has (or will get back) the keyboard focus."""
        return self.message.focus_lastfor() is self.message

    def release_message(self) -> None:
        """Move the keyboard focus out of the message box, to the window itself.

        The window keeps its key bindings (Up/Down through the changes), and Tk
        won't put the focus back in the box when the window is focused again.
        """
        if self.message_focused():
            self.winfo_toplevel().focus_set()

    def set_suggest_visible(self, visible: bool) -> None:
        """Show the ✨ button between the message box and the main button, or hide it."""
        if visible == self.suggest_visible:
            return

        self.suggest_visible = visible

        if visible:
            # Packed before the message box so it sits left of the main button, not after the box.
            self.suggest_button.pack(
                side="right", fill="y", padx=(4, 0), before=self.message
            )
        else:
            self.suggest_button.pack_forget()

    def set_message(self, text: str) -> None:
        """Replace the box's text with a suggested message, ready to commit with Enter."""
        self.message.set_value(self.box_text(text))
        self.history_index = -1
        self.message.focus_set()
        self.message.icursor("end")

    def restore_message(self, text: str) -> None:
        """Put a message back in the box (after undoing a commit), unless something is typed."""
        if not self.message.value().strip():
            self.message.set_value(self.box_text(text))
            self.history_index = -1

    def recall_message(self, step: int) -> str:
        """Move through the commit message history (step 1 = older, -1 = newer).

        Not while filtering: a recalled message would replace the filter.
        """
        if self.filter_text is not None:
            return "break"

        # As the box shows them, so a message starting with "/" comes back escaped, not as a filter.
        history = [
            self.box_text(message)
            for message in self.handler.message_history(self.entry.path)
        ]

        current = self.message.value()

        # Editing a recalled message makes it the new draft, so Up starts over from the newest.
        if self.history_index >= 0 and (
            self.history_index >= len(history) or current != history[self.history_index]
        ):
            self.history_index = -1

        if self.history_index == -1:
            self.history_draft = current

        index = max(-1, min(self.history_index + step, len(history) - 1))

        if index != self.history_index:
            self.history_index = index

            self.message.set_value(
                self.history_draft if index == -1 else history[index]
            )

            self.message.icursor("end")

        return "break"

    def message_text(self) -> str:
        """The commit message typed in the box ("//" unescaped to "/" while the filter is on)."""
        text = self.message.value()
        return box_to_message(text) if self.filter_enabled else text

    def flash_message(self) -> None:
        """Signal an empty message without taking the focus (clicking the box focuses it)."""
        self.message.flash_error()

    def toggle(self) -> None:
        """Collapse or expand the body of the card (a click), and let the app remember it."""
        self.set_collapsed(not self.collapsed)
        self.handler.on_collapse(self.entry.path, self.collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        """Show or hide the body of the card."""

        if collapsed == self.collapsed:
            return

        self.collapsed = collapsed
        self.toggle_button.set_text("▸" if self.collapsed else "▾")

        if self.collapsed:
            self.body.pack_forget()
        else:
            self.body.pack(fill="x", padx=10, pady=(0, 10))

        self.update_badge()

    def open_menu(self) -> None:
        self.handler.on_menu(self.entry.path, self.menu_button)

    def on_enter_key(self, _event: tk.Event[tk.Misc]) -> str:
        # While filtering, Enter opens the first matching file instead of committing.
        if self.filter_text is not None:
            files = self.status.files if self.status else []
            matches = filter_files(files, self.filter_text)

            if matches:
                self.open_file(matches[0])
            else:
                self.message.flash_error()

            return "break"

        # Enter always commits; the button commits too while there are changes.
        if self.busy_text is None:
            self.handler.on_commit(self.entry.path, self.message_text())

        return "break"

    def on_suggest_key(self, _event: tk.Event[tk.Misc]) -> str:
        """Ctrl+Space: same as the ✨ button, while it's shown and the repo is idle."""
        if self.suggest_visible and self.busy_text is None:
            self.handler.on_suggest_message(self.entry.path)

        return "break"

    def on_control_enter_key(self, _event: tk.Event[tk.Misc]) -> str:
        """Ctrl+Enter: commit the typed message then push, or just push when the box is empty.

        Like the main button, it only pushes when there's somewhere to push to,
        and with an empty box only when there are commits to push.
        """
        # A filter isn't a message: nothing to commit, and pushing would be a surprise.
        if self.busy_text is not None or self.filter_text is not None:
            return "break"

        message = self.message_text()

        if message.strip():
            self.handler.on_commit(self.entry.path, message, push=can_push(self.status))
        elif self.primary.action == "push":
            self.handler.on_push(self.entry.path)
        else:
            self.message.flash_error()

        return "break"
