"""The "Recent activity" overview shown in the diff pane when no file is selected.

A read-only, vertically scrolling Text. The content comes from
gitesh/activity.py (activity_lines()); this widget inserts it, keeps the
opened commits and reports clicks on its lines (LinkText): a file at a
commit or a repo's unpushed commits go to on_action, opening a commit's file
list is handled here. Lines with a hint (a shortened subject) show it as a
tooltip by the line.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from tkinter import ttk
from typing import Any

from gitesh.activity import Action, ActivityLayout, RepoFeed, activity_lines
from gitesh.theme import FONT_MONO, FONT_MONO_BOLD, Colors
from gitesh.widgets.common import Tooltip
from gitesh.widgets.link_text import LinkText
from gitesh.widgets.wheel import set_wheel_handler

WHEEL_LINES = 3

# Text tags used by activity_lines().
ACTIVITY_TAGS: dict[str, dict[str, Any]] = {
    "day": {"foreground": Colors.text_dim, "font": FONT_MONO_BOLD, "spacing1": 4},
    "time": {"foreground": Colors.text_faint},
    "repo": {"foreground": Colors.accent},
    "subject": {"foreground": Colors.text_bright},
    "author": {"foreground": Colors.renamed},
    "marker": {"foreground": Colors.text_faint},
    "unpushed": {"foreground": Colors.warning},
    "tag": {"foreground": Colors.success},
    "path": {"foreground": Colors.text},
    "path_dir": {"foreground": Colors.text_dim},
    "guide": {"foreground": Colors.text_faint},
    "stat_added": {"foreground": Colors.added},
    "stat_deleted": {"foreground": Colors.deleted},
    # Room below an opened commit's files (pixels, on top of the widget's own
    # spacing), so the group stands apart from the next commit. Nothing goes
    # above the commit line: it would push the clicked line down and make its
    # hover highlight taller.
    "group_end": {"spacing3": 10},
    "link": {"foreground": Colors.accent},
    "text": {"foreground": Colors.text},
    "dim": {"foreground": Colors.text_dim},
}


class ActivityView(tk.Frame):
    """Shows the overview. The pane places it over the diff view and calls set_feeds()."""

    def __init__(
        self,
        master: tk.Misc,
        on_action: Callable[[Action], None],
        on_opened_change: Callable[[], None],
    ) -> None:
        super().__init__(master, bg=Colors.diff_bg)
        self.on_action = on_action

        # Called when commits get opened or closed (the pane enables ⌂ to close them all).
        self.on_opened_change = on_opened_change

        self.feeds: list[RepoFeed] = []
        self.days = 7
        self.loading = True
        self.layout = ActivityLayout()

        # Commits whose files are listed, and those listed past the first few: (repo path, sha).
        self.expanded: set[tuple[str, str]] = set()
        self.show_all: set[tuple[str, str]] = set()

        self.text = text = LinkText(
            self,
            self.on_click,
            wrap="none",
            font=FONT_MONO,
            bg=Colors.diff_bg,
            fg=Colors.text,
            bd=0,
            highlightthickness=0,
            padx=24,
            pady=18,
            spacing1=2,
            spacing3=2,
            insertwidth=0,
            takefocus=0,
            state="disabled",
        )

        # Without the Text class bindings the mouse can't select text (drag,
        # double / triple click). Wheel scrolling goes through the wheel router.
        text.bindtags(tuple(tag for tag in text.bindtags() if tag != "Text"))

        self.scrollbar = ttk.Scrollbar(
            self,
            orient="vertical",
            command=text.yview,
            style="Thin.Vertical.TScrollbar",
        )

        text.configure(yscrollcommand=self.on_yscroll)

        for tag, options in ACTIVITY_TAGS.items():
            text.tag_configure(tag, options)

        set_wheel_handler(
            text, lambda steps: text.yview_scroll(steps * WHEEL_LINES, "units")
        )

        # One tooltip for the whole text, its hint following the line under the pointer.
        self.hint_line: int | None = None
        self.view_top = ""
        self.tooltip = Tooltip(text, "", place=self.hint_spot)
        text.bind("<Motion>", self.on_hint_motion, add="+")
        text.bind("<Leave>", lambda _event: self.clear_hint(), add="+")

        text.pack(side="left", fill="both", expand=True)

    def on_hint_motion(self, event: tk.Event[tk.Misc]) -> None:
        """Show the hint of the line under the pointer, after the usual delay."""
        line = self.text.line_at(event.x, event.y)

        if line == self.hint_line:
            return

        hint = self.layout.hints.get(line, "")
        self.hint_line = line
        tooltip = self.tooltip
        tooltip.hide()
        tooltip.set_text(hint)

        # Another line is a new hover, even after a click on the previous one.
        tooltip.clicked = False

        if hint:
            tooltip.schedule()

    def clear_hint(self) -> None:
        """Hide the hint and forget its line, so the next motion picks one again."""
        self.hint_line = None
        self.tooltip.hide()
        self.tooltip.set_text("")

    def hint_spot(self) -> tuple[int, int, int] | None:
        """What the hint is about, for its position: its line, from the pointer on."""
        if self.hint_line is None:
            return None

        text = self.text
        info = text.dlineinfo(f"{self.hint_line}.0")

        if info is None:
            return None

        top = text.winfo_rooty() + info[1]
        return text.winfo_pointerx() + 4, top, top + info[3]

    def on_yscroll(self, first: float | str, last: float | str) -> None:
        """Show the scrollbar only when the content is taller than the view."""
        self.scrollbar.set(first, last)

        # Scrolled under the pointer: its hint is for a line that moved away.
        # Tk also calls this when only tags change (the hover highlight on
        # every motion), so only a real change of position counts.
        if str(first) != self.view_top:
            self.view_top = str(first)
            self.clear_hint()

        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.pack_forget()
        elif not self.scrollbar.winfo_ismapped():
            self.scrollbar.pack(side="right", fill="y", before=self.text)

    def set_feeds(self, feeds: list[RepoFeed], days: int, loading: bool) -> None:
        """New data: re-render, keeping the scroll position and the opened commits."""
        self.feeds = feeds
        self.days = days
        self.loading = loading
        self.render()

    def collapse_all(self) -> None:
        """Close every opened commit (and drop their "show all files")."""
        if not self.expanded and not self.show_all:
            return

        self.expanded.clear()
        self.show_all.clear()
        self.render()
        self.on_opened_change()

    def has_opened(self) -> bool:
        """Whether any commit is opened (what collapse_all() would close)."""
        return bool(self.expanded or self.show_all)

    def render(self) -> None:
        """Rebuild the text, unless it would come out the same.

        set_feeds() runs on every status poll while the overview shows, so an
        unchanged layout must leave the widget alone: rebuilding would drop
        the hover highlight and a click in progress every couple of seconds.
        """

        old = self.layout

        layout = activity_lines(
            self.feeds,
            self.days,
            datetime.now(),
            self.expanded,
            self.show_all,
            self.loading,
        )

        self.layout = layout

        if layout.parts == old.parts:
            return

        text = self.text

        # The lines moved: the hint may belong to another line now.
        self.clear_hint()

        # Remember the top visible line and how far up it's scrolled, in
        # pixels: a fraction of the total height (yview) would land elsewhere
        # once the content grows or shrinks, like when a commit opens below.
        anchor = text.index("@0,0")
        info = text.dlineinfo(anchor)
        anchor_y = info[1] if info else 0

        text.configure(state="normal")
        text.delete("1.0", "end")
        pieces = [item for part in layout.parts for item in part]

        # The leading empty piece only gives the call a plain str first argument.
        if pieces:
            text.insert("end", "", (), *pieces)

        text.configure(state="disabled")
        self.restore_scroll(anchor, anchor_y)
        pressed = text.pressed_line

        # A press survives the rebuild if its line still does the same thing.
        if pressed is not None:
            action = layout.actions.get(pressed)

            if action is None or action != old.actions.get(pressed):
                text.pressed_line = None

        text.set_clickable(layout.actions)

    def restore_scroll(self, anchor: str, anchor_y: int) -> None:
        """Scroll back so the line at index anchor sits at pixel anchor_y again."""
        text = self.text
        text.yview(anchor)
        info = text.dlineinfo(anchor)

        if info and info[1] != anchor_y:
            text.yview_scroll(info[1] - anchor_y, "pixels")

    def on_click(self, line: int) -> None:
        """A clicked line: open / close a commit, list all its files, or tell the app."""
        action = self.layout.actions[line]
        key = (action.repo_path, action.sha)

        if action.kind == "toggle":
            self.expanded ^= {key}
            self.render()
            self.on_opened_change()
        elif action.kind == "more":
            self.show_all.add(key)
            self.render()
        else:
            self.on_action(action)
