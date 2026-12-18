"""Right pane: shows a file's diff, steps through its history, and opens it.

Layout: a DiffToolbar (diff_toolbar.py) on top, then a DiffView (diff_view.py)
with the gutter, the text and the minimap. This module is the controller: it
holds the file shown and the version, loads documents in the background, and
drives Up/Down navigation (the grouping math lives in gitesh/diff_layout.py).

Position 0 is the working copy (uncommitted changes vs HEAD). Positions
1..N are the commits that touched the file, newest first.

With no file selected, the "Recent activity" overview (activity_view.py)
covers the diff view. on_activity_shown asks the app to fill it.

Markdown files have a third mode, "preview": the file rendered
(gitesh/markdown.py) instead of its diff, shown by the view's MarkdownView.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

from gitesh import git
from gitesh.activity import Action
from gitesh.config import Settings
from gitesh.diff import DiffDoc, load_commit_doc, load_working_doc
from gitesh.diff_layout import anchor_index, change_groups, editor_line, group_in_view
from gitesh.git import FileChange, HistoryEntry
from gitesh.markdown import (
    is_markdown_path,
    link_target,
    load_markdown_doc,
)
from gitesh.syntax import highlight_lines
from gitesh.tasks import TaskRunner
from gitesh.theme import Colors
from gitesh.widgets.activity_view import ActivityView
from gitesh.widgets.diff_toolbar import DiffToolbar
from gitesh.widgets.diff_view import CHANGE_CONTEXT, DiffView
from gitesh.widgets.find_bar import FindBar

# Lines left free at the bottom of the view when lumping changes into one group.
GROUP_BOTTOM_MARGIN = 2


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


class DiffPane(tk.Frame):
    """The content pane. The app calls show_file(), notify_change(), navigate(), navigate_file() and clear()."""

    def __init__(
        self,
        master: tk.Misc,
        runner: TaskRunner,
        on_open: Callable[[DiffTarget, int], None],
        on_navigate_file: Callable[[int], bool],
        on_activity: Callable[[Action], None],
        on_activity_shown: Callable[[], None],
        on_home: Callable[[], None],
        on_wrap_change: Callable[[bool], None],
        on_open_link: Callable[[str, str], None],
        wrap: bool = False,
    ) -> None:
        super().__init__(master, bg=Colors.diff_bg)
        self.runner = runner
        self.on_open = on_open

        # Opens a URL or file from a Markdown preview: (target, repo path).
        self.on_open_link = on_open_link

        self.on_navigate_file = on_navigate_file
        self.on_activity_shown = on_activity_shown
        self.on_wrap_change = on_wrap_change
        self.target: DiffTarget | None = None
        self.history: list[HistoryEntry] | None = None

        # Set when the file changed while an older version is shown: the next load refetches the history.
        self.history_stale = False

        self.position = 0
        self.default_mode = "full"

        # The markdown_preview setting: Markdown files open in "preview" instead of default_mode.
        self.markdown_preview = False

        self.mode = "full"
        self.wrap = wrap
        self.context_lines = 3
        self.max_bytes = 2048 * 1024
        self.syntax_highlighting = True
        self.doc: DiffDoc | None = None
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

        self.toolbar = DiffToolbar(
            self,
            on_wrap=self.toggle_wrap,
            on_older=self.go_older,
            on_newer=self.go_newer,
            on_navigate=self.navigate,
            on_navigate_file=self.navigate_file,
            on_mode=self.set_mode,
            on_open=self.open_file,
            on_home=on_home,
        )

        self.toolbar.pack(fill="x", side="top")
        tk.Frame(self, bg=Colors.border, height=1).pack(fill="x", side="top")

        self.view = DiffView(
            self,
            on_navigate=self.navigate,
            on_navigate_file=self.navigate_file,
            on_link=self.open_link,
        )

        self.view.set_wrap(self.wrap)
        self.view.pack(fill="both", expand=True)

        # Under the view, hidden until Ctrl+F. Starts from the top line in view.
        self.find_bar = FindBar(
            self,
            self.view.text,
            placeholder="Find in this file",
            pack_options={"fill": "x", "side": "bottom", "before": self.view},
            bg=Colors.toolbar,
            padx=12,
            pady=6,
            start_index="@0,0",
        )

        # Shown over the view while no file is selected (it starts out loading).
        self.activity = ActivityView(
            self,
            on_action=on_activity,
            on_opened_change=self.update_controls,
        )

        self.activity.place(in_=self.view, x=0, y=0, relwidth=1, relheight=1)
        self.update_controls()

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
        self.markdown_preview = settings.markdown_preview
        self.context_lines, self.max_bytes, self.syntax_highlighting = new_values
        self.view.update_tabs()

        if changed and self.target is not None:
            self.load(keep_view=True, refresh_history=False)

    # ----- Public API used by the app -----

    def show_file(self, target: DiffTarget, mode: str | None = None) -> None:
        """Show a file, in mode or the mode files open in (initial_mode()).

        Re-selecting the current file just refreshes it (or switches to mode).
        """
        self.pending_land = None
        current = self.target

        if current is not None and (current.repo_path, current.path) == (
            target.repo_path,
            target.path,
        ):
            self.target = target

            if mode is not None and mode != self.mode:
                self.set_mode(mode)
            else:
                self.load(keep_view=True, refresh_history=True)

            return

        self.activity.place_forget()
        self.target = target
        self.history = None
        self.position = 0
        self.mode = mode or self.initial_mode(target)
        self.load(keep_view=False, refresh_history=True)

    def initial_mode(self, target: DiffTarget) -> str:
        """The mode a file opens in: default_view, or preview for Markdown with markdown_preview on."""
        if self.markdown_preview and is_markdown_path(target.path):
            return "preview"

        return self.default_mode

    def show_commit_file(self, target: DiffTarget, commit: str) -> None:
        """Show a file as one commit changed it.

        Falls back to the working copy if the commit isn't in the file's history.
        """
        self.pending_land = None
        self.activity.place_forget()
        self.target = target
        self.history = None
        self.position = 0
        self.mode = self.initial_mode(target)
        self.load(keep_view=False, refresh_history=True, commit=commit)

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
        """Drop the file shown and show the recent activity overview instead."""
        self.generation += 1
        self.loading = False
        self.pending_land = None
        self.target = None
        self.history = None
        self.doc = None
        self.view.clear()
        self.view.hide_notice()
        self.find_bar.close(focus=False)
        self.update_controls()
        self.activity.place(in_=self.view, x=0, y=0, relwidth=1, relheight=1)
        self.activity.lift()
        self.on_activity_shown()

    def showing_activity(self) -> bool:
        return self.target is None

    def has_find(self) -> bool:
        """Whether the find bar can search what's shown (a file's text or its preview, not images)."""
        doc = self.doc
        return doc is not None and not (doc.images or doc.notice)

    def open_find(self) -> None:
        """Ctrl+F: search the text of the file shown."""
        if not self.has_find():
            return

        self.find_bar.open()

    def find_again(self, backwards: bool) -> None:
        """F3 / Shift+F3: next or previous match in the file shown."""
        if not self.has_find():
            return

        self.find_bar.find_again(backwards)

    # ----- Loading and rendering -----

    def load(
        self,
        keep_view: bool,
        refresh_history: bool,
        anchor_line: int | None = None,
        commit: str | None = None,
    ) -> None:
        """Build the document in a background thread, then render it.

        commit (a full sha) picks that commit's version from the history
        instead of the current position.
        """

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
        view = self.view.get_view() if keep_view else None

        def work() -> LoadResult:
            entries = (
                history
                if history is not None
                else git.file_history(target.repo_path, target.history_path())
            )

            index = min(position, len(entries))

            if commit is not None:
                index = commit_position(entries, commit)

            if mode == "preview":
                entry = entries[index - 1] if index else None
                doc = load_markdown_doc(target.repo_path, target.path, entry, max_bytes)
                return LoadResult(doc, entries, index)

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

                self.view.clear()
                self.update_controls()
                self.view.show_notice(f"Could not load this file:\n{exc}")

        self.loading = True
        self.update_controls()
        self.runner.run(work, done, failed)

    def render(
        self, doc: DiffDoc, view: tuple[float, float] | None, anchor_line: int | None
    ) -> None:
        """Show a document, then scroll to where it should be seen."""
        self.doc = doc
        self.view.render(doc)

        if doc.markdown is not None:
            # A preview opens at the top, and keeps its position when it reloads.
            self.pending_land = None

            if view is not None:
                self.view.set_view(view)
        elif not doc.notice and not doc.images:
            self.restore_view(doc, view, anchor_line)
        else:
            self.pending_land = None

        # An open find bar keeps its query and searches the new text (the preview's, for Markdown).
        preview = doc.markdown is not None
        text = self.view.markdown_view.text if preview else self.view.text
        self.find_bar.set_text(text)
        self.find_bar.refresh()

    def restore_view(
        self, doc: DiffDoc, view: tuple[float, float] | None, anchor_line: int | None
    ) -> None:
        """Scroll after rendering: land on a group, keep the old position, go to a line, or to the first change."""

        if self.pending_land is not None:
            edge = self.pending_land
            self.pending_land = None
            groups = self.change_groups()

            if groups:
                self.jump_to_group(groups[0] if edge == "first" else groups[-1])
                return

        if view is not None:
            self.view.set_view(view)
            return

        index = None if anchor_line is None else anchor_index(doc.lines, anchor_line)

        if index is None and self.mode == "full":
            index = doc.first_change()

        self.view.scroll_to_index(index)

    def open_link(self, href: str) -> None:
        """A link clicked in a Markdown preview: jump to a heading, or open the URL or file."""
        target = self.target

        if target is None:
            return

        destination = link_target(href, target.repo_path, target.path)

        if destination is None:
            return

        if destination.kind == "anchor":
            self.view.markdown_view.scroll_to_anchor(destination.value)
        else:
            self.on_open_link(destination.value, target.repo_path)

    # ----- Controls -----

    def update_controls(self) -> None:
        # ⌂ goes back to the overview from a file, or closes the overview's opened commits.
        home_enabled = self.target is not None or self.activity.has_opened()

        self.toolbar.update_state(
            self.target,
            self.history,
            self.position,
            self.mode,
            self.wrap,
            home_enabled,
            self.can_preview(),
        )

    def can_preview(self) -> bool:
        """Whether the file shown is Markdown (the Preview mode is offered)."""
        return self.target is not None and is_markdown_path(self.target.path)

    def toggle_wrap(self) -> None:
        """Toggle soft wrapping of long lines in the diff view (previews always wrap)."""
        if self.target is None or self.mode == "preview":
            return

        self.wrap = not self.wrap
        self.view.set_wrap(self.wrap)
        self.update_controls()
        self.on_wrap_change(self.wrap)

    def set_mode(self, mode: str) -> None:
        """Switch between "full", "changes" and "preview", trying to keep the same line in view."""

        if mode == self.mode or self.target is None:
            return

        if mode == "preview" and not self.can_preview():
            return

        # The preview starts at the top; the diff modes keep the line in view.
        anchor = None if mode == "preview" else self.current_line()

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

    def current_line(self) -> int:
        """Line to open the editor at: first visible change, else the top visible line."""

        if self.doc is None:
            return 1

        # The source line of the block at the top of a preview.
        if self.doc.markdown is not None:
            return self.doc.markdown.source_line(self.view.markdown_view.top_line())

        return editor_line(
            self.doc.lines, self.view.top_line(), self.view.bottom_line()
        )

    # ----- Up/Down navigation -----

    def navigate(self, step: int) -> None:
        """Down (step 1) / Up (step -1): jump to the next / previous group of changes.

        The groups of a repo's files form one trail: after the last group of a
        file comes the first group of the next file, and before the first group
        comes the last group of the previous file. Going back retraces the same
        steps, and only the repo's file list wraps around, never moving on to
        another repo (see App.navigate_file).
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

    def navigate_file(self, step: int) -> None:
        """Left (step -1) / Right (step 1): jump straight to the previous / next file."""
        if self.loading:
            return

        self.leave_file(step, land="first")

    def leave_file(self, step: int, land: str | None = None) -> None:
        """Ask the app for the next / previous file, landing on its first / last group."""
        if self.on_navigate_file(step):
            self.pending_land = land or ("first" if step > 0 else "last")

    def change_groups(self) -> list[int]:
        """First line index of every group of changes, lumped by what fits in the view."""
        doc = self.doc

        if doc is None or doc.notice:
            return []

        span = max(self.view.view_lines() - CHANGE_CONTEXT - GROUP_BOTTOM_MARGIN, 1)
        return change_groups(doc.lines, span)

    def current_group(self, groups: list[int]) -> int | None:
        """Where the trail stands, or None when the view is above every change.

        That's the group of the last jump, or the group in view if the user scrolled since.
        """

        top = self.view.top_line()

        if (
            self.nav_doc is self.doc
            and self.nav_top == top
            and self.nav_current in groups
        ):
            return self.nav_current

        lines = self.doc.lines if self.doc else []
        return group_in_view(groups, lines, top, self.view.bottom_line())

    def jump_to_group(self, line: int) -> None:
        """Scroll a group into view and remember where the trail stands."""
        self.view.scroll_to_line(line)

        # Near the end Tk can't put the line at the top: remember where it really went.
        self.nav_doc = self.doc
        self.nav_top = self.view.top_line()
        self.nav_current = line


def commit_position(entries: list[HistoryEntry], commit: str) -> int:
    """Position of a commit in a file's history (1 = newest), 0 if it isn't there."""
    for index, entry in enumerate(entries):
        if entry.commit == commit:
            return index + 1

    return 0
