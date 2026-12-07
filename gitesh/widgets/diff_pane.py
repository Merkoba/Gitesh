"""Right pane: shows a file's diff, steps through its history, and opens it.

Layout: a toolbar (title, Older / Newer | Prev / Next | Full file / Changes | Open),
an info line describing the version shown, and the body made of a line
number gutter, the read-only text and the minimap scrollbar.

Position 0 is the working copy (uncommitted changes vs HEAD). Positions
1..N are the commits that touched the file, newest first.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import font as tkfont
from tkinter import ttk

from gitesh import git
from gitesh.config import Settings
from gitesh.diff import DiffDoc, load_commit_doc, load_working_doc
from gitesh.git import FileChange, HistoryEntry
from gitesh.syntax import highlight_lines
from gitesh.tasks import TaskRunner
from gitesh.theme import (
    FONT_MONO,
    FONT_UI,
    FONT_UI_BOLD,
    FONT_UI_SMALL,
    STATUS_LABELS,
    SYNTAX_COLORS,
    Colors,
)
from gitesh.widgets.common import FlatButton
from gitesh.widgets.minimap import Minimap
from gitesh.widgets.wheel import wheel_steps

WHEEL_LINES = 3

# Left padding of the text. Done with tag margins instead of the widget's
# padx, because lmargincolor lets line backgrounds reach the gutter.
TEXT_MARGIN = 12

# Must match the text widget's spacing1 + spacing3 (pixels added to every line).
LINE_SPACING = 2

# Lines kept above a change when scrolling to it.
CHANGE_CONTEXT = 6

# Lines left free at the bottom of the view when lumping changes into one group.
GROUP_BOTTOM_MARGIN = 2

TEXT_TAGS = {
    "ctx": {"lmargincolor": Colors.diff_bg},
    "add": {"background": Colors.add_bg, "lmargincolor": Colors.add_bg},
    "del": {"background": Colors.del_bg, "lmargincolor": Colors.del_bg},
    "hunk": {
        "background": Colors.hunk_bg,
        "foreground": Colors.hunk_fg,
        "lmargincolor": Colors.hunk_bg,
    },
}

GUTTER_TAGS = {
    "add": {"background": Colors.add_gutter, "foreground": Colors.add_fg},
    "del": {"background": Colors.del_gutter, "foreground": Colors.del_fg},
    "hunk": {"background": Colors.hunk_bg, "foreground": Colors.hunk_fg},
}

SIGNS = {"add": "+", "del": "-", "ctx": " ", "hunk": " "}

# Keys that step through the changes (navigate): -1 = previous, 1 = next.
NAV_KEYS = {"<Up>": -1, "<Left>": -1, "<Down>": 1, "<Right>": 1}


@dataclass
class DiffTarget:
    """The file shown in the pane. change is None when it has no uncommitted changes."""

    repo_path: str
    repo_name: str
    path: str
    change: FileChange | None
    has_head: bool

    def history_path(self) -> str:
        # A rename staged in the index has no history under its new name yet.
        if (
            self.change is not None
            and self.change.status == "R"
            and self.change.orig_path
        ):
            return self.change.orig_path

        return self.path


@dataclass
class LoadResult:
    """What a background load produces."""

    doc: DiffDoc
    history: list[HistoryEntry]
    position: int


class PendingInsert:
    """Collects (text, tags) pairs for Text.insert, merging neighbors that share tags."""

    def __init__(self, args: list[str | tuple[str, ...]]) -> None:
        self.args = args
        self.pieces: list[str] = []
        self.tags: tuple[str, ...] = ()

    def add(self, piece: str, tags: tuple[str, ...]) -> None:
        if tags != self.tags:
            self.flush()
            self.tags = tags

        self.pieces.append(piece)

    def flush(self) -> None:
        if self.pieces:
            self.args.extend(("".join(self.pieces), self.tags))
            self.pieces.clear()


class DiffPane(tk.Frame):
    """The content pane. The app calls show_file(), notify_change() and clear()."""

    def __init__(
        self,
        master: tk.Misc,
        runner: TaskRunner,
        on_open: Callable[[DiffTarget, int], None],
        on_navigate_file: Callable[[int], bool],
    ) -> None:
        super().__init__(master, bg=Colors.diff_bg)
        self.runner = runner
        self.on_open = on_open
        self.on_navigate_file = on_navigate_file
        self.target: DiffTarget | None = None
        self.history: list[HistoryEntry] | None = None

        # Set when the file changed while an older version is shown: the next load refetches the history.
        self.history_stale = False

        self.position = 0
        self.default_mode = "full"
        self.mode = "full"
        self.context_lines = 3
        self.max_bytes = 2048 * 1024
        self.syntax_highlighting = True
        self.doc: DiffDoc | None = None

        # Pixel width of the longest line of the document (decides the horizontal scrollbar).
        self.doc_width = 0

        self.generation = 0
        self.loading = False

        # Up/Down navigation between groups of changes. Groups are identified by the
        # index of their first line. nav_top is the top line the last jump left in
        # view: if it differs, the user scrolled by hand and the trail continues
        # from the group in view instead.
        self.nav_doc: DiffDoc | None = None
        self.nav_top = -1
        self.nav_current: int | None = None

        # Set before moving to another file: land on its "first" or "last" group.
        self.pending_land: str | None = None

        self.build_toolbar()
        self.build_body()
        self.update_controls()
        self.show_notice("Select a file to see its changes")

    def add_separator(self, row: tk.Frame) -> None:
        """Pack a thin vertical line to the right side of the toolbar row, between button groups."""

        tk.Frame(row, bg=Colors.border, width=1).pack(
            side="right", fill="y", pady=4, padx=(0, 14)
        )

    def build_toolbar(self) -> None:
        bar = tk.Frame(self, bg=Colors.toolbar)
        bar.pack(fill="x", side="top")
        row = tk.Frame(bar, bg=Colors.toolbar)
        row.pack(fill="x", padx=12, pady=(10, 4))

        self.open_button = FlatButton(
            row,
            "Open",
            self.open_file,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=14,
            pady=5,
            tooltip="Open in the configured editor",
        )

        self.open_button.pack(side="right")
        self.add_separator(row)
        modes = tk.Frame(row, bg=Colors.toolbar)
        modes.pack(side="right", padx=(0, 14))

        self.full_button = FlatButton(
            modes,
            "Full file",
            lambda: self.set_mode("full"),
            kind="segment",
            padx=12,
            pady=5,
            tooltip="The whole file with changes highlighted",
        )

        self.full_button.pack(side="left")

        self.changes_button = FlatButton(
            modes,
            "Changes",
            lambda: self.set_mode("changes"),
            kind="segment",
            padx=12,
            pady=5,
            tooltip="Only the changed parts",
        )

        self.changes_button.pack(side="left", padx=(1, 0))
        self.add_separator(row)
        changes = tk.Frame(row, bg=Colors.toolbar)
        changes.pack(side="right", padx=(0, 14))

        self.prev_button = FlatButton(
            changes,
            "\u2191 Prev",
            lambda: self.navigate(-1),
            kind="normal",
            padx=10,
            pady=5,
            tooltip="Previous change, or previous file (Up / Left)",
        )

        self.prev_button.pack(side="left")

        self.next_button = FlatButton(
            changes,
            "Next \u2193",
            lambda: self.navigate(1),
            kind="normal",
            padx=10,
            pady=5,
            tooltip="Next change, or next file (Down / Right)",
        )

        self.next_button.pack(side="left", padx=(1, 0))
        self.add_separator(row)
        history = tk.Frame(row, bg=Colors.toolbar)
        history.pack(side="right", padx=(0, 14))

        self.older_button = FlatButton(
            history,
            "\u2039 Older",
            self.go_older,
            kind="normal",
            padx=10,
            pady=5,
            tooltip="Previous version of this file",
        )

        self.older_button.pack(side="left")

        self.newer_button = FlatButton(
            history,
            "Newer \u203a",
            self.go_newer,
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
            bar,
            text="",
            bg=Colors.toolbar,
            fg=Colors.text_dim,
            font=FONT_UI_SMALL,
            anchor="w",
        )

        self.info_label.pack(fill="x", padx=12, pady=(0, 8))
        tk.Frame(self, bg=Colors.border, height=1).pack(fill="x", side="top")

    def build_body(self) -> None:
        self.body = tk.Frame(self, bg=Colors.diff_bg)
        self.body.pack(fill="both", expand=True)
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_columnconfigure(1, weight=1)
        # The gutter and the text must share font and spacing so their lines align.
        self.gutter = tk.Text(
            self.body,
            width=8,
            bg=Colors.gutter_bg,
            fg=Colors.text_faint,
            padx=0,
            state="disabled",
            font=FONT_MONO,
            wrap="none",
            bd=0,
            highlightthickness=0,
            spacing1=1,
            spacing3=1,
            takefocus=0,
        )

        self.gutter.grid(row=0, column=0, sticky="ns")

        self.text = tk.Text(
            self.body,
            font=FONT_MONO,
            wrap="none",
            bd=0,
            highlightthickness=0,
            spacing1=1,
            spacing3=1,
            takefocus=0,
            bg=Colors.diff_bg,
            fg=Colors.text,
            padx=0,
            insertwidth=0,
            selectbackground=Colors.select,
            selectforeground=Colors.text_bright,
            inactiveselectbackground=Colors.select,
            state="disabled",
        )

        self.text.grid(row=0, column=1, sticky="nsew")

        self.minimap = Minimap(
            self.body,
            on_scroll_to=self.scroll_to_fraction,
            on_wheel=lambda steps: self.text.yview_scroll(steps * WHEEL_LINES, "units"),
        )

        # Spanning the scrollbar row keeps the minimap's height (and scale) fixed
        # whether the horizontal scrollbar is shown or not.
        self.minimap.grid(row=0, column=2, rowspan=2, sticky="ns")

        self.hscroll = ttk.Scrollbar(
            self.body,
            orient="horizontal",
            command=self.text.xview,
            style="Thin.Horizontal.TScrollbar",
        )

        self.hscroll.grid(row=1, column=1, sticky="ew")

        self.text.configure(
            yscrollcommand=self.on_text_yscroll, xscrollcommand=self.on_text_xscroll
        )

        for kind, options in TEXT_TAGS.items():
            self.text.tag_configure(
                kind, {"lmargin1": TEXT_MARGIN, "lmargin2": TEXT_MARGIN, **options}
            )

        # Syntax tags only set the text color, so the line kind's background shows through.
        for token, color in SYNTAX_COLORS.items():
            self.text.tag_configure(f"syn_{token}", foreground=color)

        for kind, options in GUTTER_TAGS.items():
            self.gutter.tag_configure(kind, options)

        self.text.tag_raise("sel")

        # The gutter follows the text; wheel over it scrolls the text instead.
        self.gutter.bind("<MouseWheel>", self.on_gutter_wheel)
        self.gutter.bind("<Button-4>", self.on_gutter_wheel)
        self.gutter.bind("<Button-5>", self.on_gutter_wheel)

        # Replace the Text class bindings, which would move the hidden cursor and scroll.
        for widget in (self.text, self.gutter):
            for key, step in NAV_KEYS.items():
                widget.bind(key, self.make_arrow_handler(step))

        self.notice = tk.Label(
            self.body,
            text="",
            bg=Colors.diff_bg,
            fg=Colors.text_dim,
            font=FONT_UI,
            justify="center",
        )

        self.update_tabs()

    def apply_settings(self, settings: Settings) -> None:
        """Take the settings that affect rendering. Reloads the current file."""

        new_values = (
            settings.context_lines,
            settings.max_file_kb * 1024,
            settings.syntax_highlighting,
        )

        changed = new_values != (
            self.context_lines,
            self.max_bytes,
            self.syntax_highlighting,
        )

        self.default_mode = settings.default_view
        self.context_lines, self.max_bytes, self.syntax_highlighting = new_values
        self.update_tabs()

        if changed and self.target is not None:
            self.load(keep_view=True, refresh_history=False)

    def update_tabs(self) -> None:
        """Tab stops every 4 characters of the mono font."""
        width = tkfont.nametofont(FONT_MONO).measure("    ")
        self.text.configure(tabs=(width,))

    # ----- Public API used by the app -----

    def show_file(self, target: DiffTarget) -> None:
        """Show a file. Re-selecting the current file just refreshes it."""
        current = self.target

        if current is not None and (current.repo_path, current.path) == (
            target.repo_path,
            target.path,
        ):
            self.target = target
            self.load(keep_view=True, refresh_history=True)
            return

        self.target = target
        self.history = None
        self.position = 0
        self.mode = self.default_mode
        self.load(keep_view=False, refresh_history=True)

    def notify_change(self, change: FileChange | None, has_head: bool) -> None:
        """Called on every status update of the target's repo; reloads if the file changed."""
        target = self.target

        if target is None:
            return

        old_key = target.change.state_key() if target.change else None
        new_key = change.state_key() if change else None

        if old_key == new_key and target.has_head == has_head:
            return

        target.change = change
        target.has_head = has_head

        # Don't yank the view away while the user is looking at an older version.
        if self.position == 0:
            self.load(keep_view=True, refresh_history=True)
        else:
            self.history_stale = True

    def clear(self) -> None:
        """Show nothing (e.g. after the repo was removed)."""
        self.generation += 1
        self.loading = False
        self.pending_land = None
        self.target = None
        self.history = None
        self.doc = None
        self.clear_text()
        self.update_controls()
        self.show_notice("Select a file to see its changes")

    # ----- Loading and rendering -----

    def load(
        self, keep_view: bool, refresh_history: bool, anchor_line: int | None = None
    ) -> None:
        """Build the document in a background thread, then render it."""
        target = self.target

        if target is None:
            return

        self.generation += 1
        generation = self.generation
        history = None if refresh_history or self.history_stale else self.history
        self.history_stale = False
        position = self.position
        mode = self.mode
        context = self.context_lines
        max_bytes = self.max_bytes
        highlight = self.syntax_highlighting
        view = (self.text.yview()[0], self.text.xview()[0]) if keep_view else None

        def work() -> LoadResult:
            entries = (
                history
                if history is not None
                else git.file_history(target.repo_path, target.history_path())
            )

            index = min(position, len(entries))

            if index == 0:
                doc = load_working_doc(
                    target.repo_path,
                    target.path,
                    target.change,
                    target.has_head,
                    mode,
                    context,
                    max_bytes,
                )
            else:
                doc = load_commit_doc(
                    target.repo_path, entries[index - 1], mode, context, max_bytes
                )

            if highlight:
                highlight_lines(doc.lines, target.path)

            return LoadResult(doc, entries, index)

        def done(result: LoadResult) -> None:
            if generation != self.generation:
                return

            self.loading = False
            self.history = result.history
            self.position = result.position
            self.render(result.doc, view, anchor_line)
            self.update_controls()

        def failed(exc: Exception) -> None:
            if generation == self.generation:
                self.loading = False
                self.pending_land = None

                # Forget the previous document, or Up/Down would navigate its changes.
                self.doc = None

                self.clear_text()
                self.update_controls()
                self.show_notice(f"Could not load this file:\n{exc}")

        self.loading = True
        self.update_controls()
        self.runner.run(work, done, failed)

    def render(
        self, doc: DiffDoc, view: tuple[float, float] | None, anchor_line: int | None
    ) -> None:
        """Fill the gutter, the text and the minimap with a document."""
        self.doc = doc
        self.clear_text()

        if doc.notice:
            self.show_notice(doc.notice)
            return

        self.hide_notice()

        numbers = [
            number
            for line in doc.lines
            for number in (line.old_no, line.new_no)
            if number is not None
        ]

        digits = len(str(max(numbers, default=1)))
        self.gutter.configure(width=digits * 2 + 6)

        # Everything is inserted in one call per widget as (text, tags) pairs.
        # Neighboring pieces with the same tags are merged, so a run of lines of
        # the same kind without syntax colors becomes a single pair (much faster).
        text_args: list[str | tuple[str, ...]] = []
        gutter_args: list[str | tuple[str, ...]] = []
        text_pending = PendingInsert(text_args)
        gutter_pending = PendingInsert(gutter_args)

        for line in doc.lines:
            kind = (line.kind,)
            old = "" if line.old_no is None else str(line.old_no)
            new = "" if line.new_no is None else str(line.new_no)
            pos = 0

            for start, end, token in line.spans:
                if start > pos:
                    text_pending.add(line.text[pos:start], kind)

                text_pending.add(line.text[start:end], (line.kind, f"syn_{token}"))
                pos = end

            text_pending.add(line.text[pos:] + "\n", kind)

            if line.kind == "hunk":
                gutter_pending.add(" " * (digits * 2 + 3) + "⋯\n", kind)
            else:
                gutter_pending.add(
                    f" {old:>{digits}} {new:>{digits}}  {SIGNS[line.kind]}\n", kind
                )

        text_pending.flush()
        gutter_pending.flush()

        for widget, args in ((self.text, text_args), (self.gutter, gutter_args)):
            widget.configure(state="normal")

            # The leading empty piece only gives the call a plain str first argument.
            if args:
                widget.insert("end", "", (), *args)

            widget.configure(state="disabled")

        longest = max((len(line.text.expandtabs(4)) for line in doc.lines), default=0)

        self.doc_width = TEXT_MARGIN + longest * tkfont.nametofont(FONT_MONO).measure(
            "0"
        )

        self.minimap.set_lines(
            [line.kind for line in doc.lines], [line.text for line in doc.lines]
        )

        self.restore_view(doc, view, anchor_line)

    def restore_view(
        self, doc: DiffDoc, view: tuple[float, float] | None, anchor_line: int | None
    ) -> None:
        """Scroll after rendering: keep the old position, go to a line, or to the first change."""
        total = max(len(doc.lines), 1)

        if self.pending_land is not None:
            edge = self.pending_land
            self.pending_land = None
            groups = self.change_groups()

            if groups:
                self.jump_to_group(groups[0] if edge == "first" else groups[-1])
                return

        if view is not None:
            self.text.yview_moveto(view[0])
            self.text.xview_moveto(view[1])
            return

        index: int | None = None

        if anchor_line is not None:
            index = next(
                (
                    i
                    for i, line in enumerate(doc.lines)
                    if line.new_no is not None and line.new_no >= anchor_line
                ),
                None,
            )

        if index is None and self.mode == "full":
            index = doc.first_change()

        self.text.yview_moveto(
            max((index or 0) - CHANGE_CONTEXT, 0) / total if index else 0.0
        )

        self.text.xview_moveto(0.0)

    def clear_text(self) -> None:
        for widget in (self.text, self.gutter):
            widget.configure(state="normal")
            widget.delete("1.0", "end")
            widget.configure(state="disabled")

        self.doc_width = 0
        self.minimap.set_lines([], [])

    def show_notice(self, message: str) -> None:
        self.notice.configure(text=message)
        self.notice.place(relx=0.5, rely=0.4, anchor="center")
        self.notice.lift()

    def hide_notice(self) -> None:
        self.notice.place_forget()

    # ----- Controls -----

    def update_controls(self) -> None:
        """Refresh titles, the info line and which buttons are enabled."""
        target = self.target
        history = self.history or []
        has_target = target is not None

        self.older_button.set_enabled(
            has_target and self.history is not None and self.position < len(history)
        )

        self.newer_button.set_enabled(has_target and self.position > 0)
        self.open_button.set_enabled(has_target)
        self.full_button.set_enabled(has_target)
        self.changes_button.set_enabled(has_target)
        self.full_button.set_kind("segment_on" if self.mode == "full" else "segment")

        self.changes_button.set_kind(
            "segment_on" if self.mode == "changes" else "segment"
        )

        if target is None:
            self.repo_label.configure(text="")
            self.path_label.configure(text="No file selected")
            self.info_label.configure(text="Click a file in the left pane.")
            return

        self.repo_label.configure(text=target.repo_name)
        self.path_label.configure(text=target.path)

        if self.position == 0:
            state = (
                STATUS_LABELS.get(target.change.status, "Changed")
                if target.change
                else "No uncommitted changes"
            )

            count = (
                f"  ·  {len(history)} commit(s) touched this file"
                if self.history is not None
                else ""
            )

            self.info_label.configure(text=f"Now  ·  Working copy  ·  {state}{count}")
            return

        # Only while the history is being (re)loaded.
        if self.position > len(history):
            self.info_label.configure(text=f"Version {self.position}")
            return

        entry = history[self.position - 1]
        renamed = f"   (as {entry.path})" if entry.path != target.path else ""

        self.info_label.configure(
            text=f"{self.position} / {len(history)}  ·  {entry.short}  {entry.subject}   ·  {entry.author}  ·  {entry.date}{renamed}"
        )

    def set_mode(self, mode: str) -> None:
        """Switch between "full" and "changes", trying to keep the same line in view."""

        if mode == self.mode or self.target is None:
            return

        anchor = self.current_line()
        self.mode = mode
        self.load(keep_view=False, refresh_history=False, anchor_line=anchor)

    def go_older(self) -> None:
        if self.history is not None and self.position < len(self.history):
            self.position += 1
            self.load(keep_view=False, refresh_history=False)

    def go_newer(self) -> None:
        if self.position > 0:
            self.position -= 1
            self.load(keep_view=False, refresh_history=self.position == 0)

    def open_file(self) -> None:
        if self.target is not None:
            self.on_open(self.target, self.current_line())

    # ----- Up/Down navigation -----

    def make_arrow_handler(self, step: int) -> Callable[[tk.Event[tk.Misc]], str]:
        """Key handler for the diff text: navigate and stop the Text class bindings."""

        def handler(_event: tk.Event[tk.Misc]) -> str:
            self.navigate(step)
            return "break"

        return handler

    def navigate(self, step: int) -> None:
        """Down (step 1) / Up (step -1): jump to the next / previous group of changes.

        The groups of all the files form one trail: after the last group of a
        file comes the first group of the next file, and before the first group
        comes the last group of the previous file. Going back retraces the same
        steps, and only the file list wraps around (see App.navigate_file).
        """
        if self.loading:
            return

        if self.target is None or self.doc is None:
            self.leave_file(step)
            return

        groups = self.change_groups()

        if not groups:
            self.leave_file(step)
            return

        # -1 when the view is above every change: the first group is next, the previous file is before.
        current = self.current_group(groups)
        index = -1 if current is None else groups.index(current)
        target = index + step

        if not 0 <= target < len(groups):
            self.leave_file(step)
            return

        self.jump_to_group(groups[target])

    def leave_file(self, step: int) -> None:
        """Ask the app for the next / previous file, landing on its first / last group."""
        self.pending_land = "first" if step > 0 else "last"

        if not self.on_navigate_file(step):
            self.pending_land = None

    def change_groups(self) -> list[int]:
        """First line index of every group of changes.

        A block of consecutive added/deleted lines joins the current group when
        it would still be on screen after jumping to that group, so changes that
        are visible together count as one stop.
        """
        doc = self.doc

        if doc is None or doc.notice:
            return []

        line_height = tkfont.nametofont(FONT_MONO).metrics("linespace") + LINE_SPACING
        view_lines = max(self.text.winfo_height() // line_height, 1)
        span = max(view_lines - CHANGE_CONTEXT - GROUP_BOTTOM_MARGIN, 1)
        groups: list[int] = []
        previous_changed = False

        for index, line in enumerate(doc.lines):
            changed = line.kind in ("add", "del")

            if (
                changed
                and not previous_changed
                and (not groups or index >= groups[-1] + span)
            ):
                groups.append(index)

            previous_changed = changed

        return groups

    def current_group(self, groups: list[int]) -> int | None:
        """Where the trail stands, or None when the view is above every change.

        That's the group of the last jump, or the group in view if the user scrolled since.
        """

        top = self.top_line()

        if (
            self.nav_doc is self.doc
            and self.nav_top == top
            and self.nav_current in groups
        ):
            return self.nav_current

        lines = self.doc.lines if self.doc else []

        bottom = (
            int(self.text.index(f"@0,{self.text.winfo_height()}").split(".")[0]) - 1
        )

        visible = next(
            (
                i
                for i in range(top, min(bottom + 1, len(lines)))
                if lines[i].kind in ("add", "del")
            ),
            None,
        )

        anchor = top if visible is None else visible
        return next((group for group in reversed(groups) if group <= anchor), None)

    def jump_to_group(self, line: int) -> None:
        """Scroll a group into view with some context above it."""
        self.text.yview(f"{max(line - CHANGE_CONTEXT, 0) + 1}.0")
        self.text.xview_moveto(0.0)

        # Near the end Tk can't put the line at the top: remember where it really went.
        self.text.update_idletasks()

        self.nav_doc = self.doc
        self.nav_top = self.top_line()
        self.nav_current = line

    def top_line(self) -> int:
        """Index (0-based) of the first visible line."""
        return int(self.text.index("@0,0").split(".")[0]) - 1

    def current_line(self) -> int:
        """Line to open the editor at: first visible change, else the top visible line."""
        doc = self.doc

        if doc is None or not doc.lines:
            return 1

        top = int(self.text.index("@0,0").split(".")[0]) - 1

        bottom = (
            int(self.text.index(f"@0,{self.text.winfo_height()}").split(".")[0]) - 1
        )

        lines = doc.lines
        start = top

        for index in range(top, min(bottom + 1, len(lines))):
            if lines[index].kind in ("add", "del"):
                start = index
                break

        # Deleted lines have no new number: use the next line that has one.
        for index in range(start, len(lines)):
            number = lines[index].new_no

            if number is not None:
                return number

        return next(
            (line.new_no for line in reversed(lines) if line.new_no is not None), 1
        )

    # ----- Scroll synchronization -----

    def on_text_yscroll(self, first: float | str, last: float | str) -> None:
        self.gutter.yview_moveto(float(first))
        self.minimap.set_view(*self.line_view(float(first), float(last)))

    def line_count(self) -> int:
        """Lines in the text (every inserted line ends with a newline)."""
        return int(self.text.index("end-1c").split(".")[0]) - 1

    def line_view(self, first: float, last: float) -> tuple[float, float]:
        """The visible region as fractions of the line count, for the minimap.

        Tk's own yview fractions are pixel estimates that it keeps refining in the
        background on large files, so the minimap rectangle would drift and change
        size while nothing scrolls. This uses the top line's real index and a fixed
        span (viewport height / line height), which only change on a real scroll.
        """
        total = self.line_count()

        if total <= 0:
            return first, last

        line_height = tkfont.nametofont(FONT_MONO).metrics("linespace") + LINE_SPACING
        top_line = int(self.text.index("@0,0").split(".")[0])
        info = self.text.dlineinfo(f"{top_line}.0")

        # Part of the top line hidden above the viewport (after a pixel-precise scroll).
        hidden = min(max(-info[1] / line_height, 0.0), 1.0) if info else 0.0

        span = min(self.text.winfo_height() / line_height / total, 1.0)
        start = min((top_line - 1 + hidden) / total, 1.0 - span)
        return start, start + span

    def scroll_to_fraction(self, fraction: float) -> None:
        """Minimap jump: put the line at that fraction of the document at the top."""
        total = self.line_count()

        if total <= 0:
            self.text.yview_moveto(fraction)
            return

        line = min(int(fraction * total), total - 1) + 1
        self.text.yview(f"{line}.0")

    def on_text_xscroll(self, first: float | str, last: float | str) -> None:
        """Update the horizontal scrollbar, shown when any line of the document is too wide.

        Tk only measures the lines on screen, so its fractions alone would toggle the
        scrollbar while scrolling past long lines, changing the text's height each time.
        """

        self.hscroll.set(first, last)

        if (
            float(first) > 0.0
            or float(last) < 1.0
            or self.doc_width > self.text.winfo_width()
        ):
            self.hscroll.grid()
        else:
            self.hscroll.grid_remove()

    def on_gutter_wheel(self, event: tk.Event[tk.Misc]) -> str:
        self.text.yview_scroll(wheel_steps(event) * WHEEL_LINES, "units")
        return "break"
