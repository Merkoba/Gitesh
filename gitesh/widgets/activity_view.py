"""The "Recent activity" overview shown in the diff pane when no file is selected.

A read-only, vertically scrolling Text. The content comes from
gitesh/activity.py (activity_lines()); this widget inserts it, keeps the
opened commits and reports clicks on its lines (LinkText): a file at a
commit or a repo's unpushed commits go to on_action, opening a commit's file
list is handled here.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from tkinter import ttk
from typing import Any

from gitesh.activity import Action, ActivityLayout, RepoFeed, activity_lines
from gitesh.theme import FONT_MONO, FONT_MONO_BOLD, Colors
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

    def __init__(self, master: tk.Misc, on_action: Callable[[Action], None]) -> None:
        super().__init__(master, bg=Colors.diff_bg)
        self.on_action = on_action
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

        text.pack(side="left", fill="both", expand=True)

    def on_yscroll(self, first: float | str, last: float | str) -> None:
        """Show the scrollbar only when the content is taller than the view."""
        self.scrollbar.set(first, last)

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
        elif action.kind == "more":
            self.show_all.add(key)
            self.render()
        else:
            self.on_action(action)
