"""The "Recent activity" overview shown in the diff pane when no file is selected.

A read-only, vertically scrolling Text. The content comes from
gitesh/activity.py (activity_lines()); this widget inserts it, keeps the
opened commits, highlights clickable lines and reports clicks: a file at a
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
from gitesh.widgets.common import pointer_inside
from gitesh.widgets.wheel import set_wheel_handler

WHEEL_LINES = 3

# A release this many pixels from its press still clicks the pressed line,
# even if it slipped onto the next one (the lines are close together).
CLICK_SLOP = 6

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
    # Room around an opened commit and its files (pixels, on top of the
    # widget's own spacing), so the group stands apart from its neighbors.
    "group_top": {"spacing1": 8},
    "group_end": {"spacing3": 10},
    "link": {"foreground": Colors.accent},
    "text": {"foreground": Colors.text},
    "dim": {"foreground": Colors.text_dim},
    "hover": {"background": Colors.card_hover},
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

        # Clickable line under the last button press, acted on if the release is on it too.
        self.pressed_line: int | None = None
        self.press_xy = (0, 0)

        self.text = text = tk.Text(
            self,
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

        text.bind("<Motion>", self.on_motion)
        text.bind("<Leave>", lambda _event: self.set_hover(None))
        text.bind("<ButtonPress-1>", self.on_press)
        text.bind("<ButtonRelease-1>", self.on_release)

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

        top = self.text.yview()[0]
        text = self.text
        text.configure(state="normal")
        text.delete("1.0", "end")
        pieces = [item for part in layout.parts for item in part]

        # The leading empty piece only gives the call a plain str first argument.
        if pieces:
            text.insert("end", "", (), *pieces)

        text.configure(state="disabled")
        text.yview_moveto(top)
        pressed = self.pressed_line

        # A press survives the rebuild if its line still does the same thing.
        if pressed is not None:
            action = layout.actions.get(pressed)

            if action is None or action != old.actions.get(pressed):
                self.pressed_line = None

        self.refresh_hover()

    def refresh_hover(self) -> None:
        """Highlight the clickable line under the pointer, wherever the text moved."""
        if not pointer_inside(self.text):
            self.set_hover(None)
            return

        x = self.text.winfo_pointerx() - self.text.winfo_rootx()
        y = self.text.winfo_pointery() - self.text.winfo_rooty()
        line = int(self.text.index(f"@{x},{y}").split(".")[0])
        self.set_hover(line if line in self.layout.actions else None)

    def line_at(self, event: tk.Event[tk.Misc]) -> int:
        return int(self.text.index(f"@{event.x},{event.y}").split(".")[0])

    def set_hover(self, line: int | None) -> None:
        """Highlight a clickable line (the hand cursor says it can be clicked)."""
        self.text.tag_remove("hover", "1.0", "end")

        if line is None:
            self.text.configure(cursor="")
        else:
            self.text.tag_add("hover", f"{line}.0", f"{line + 1}.0")
            self.text.configure(cursor="hand2")

    def on_motion(self, event: tk.Event[tk.Misc]) -> None:
        line = self.line_at(event)
        self.set_hover(line if line in self.layout.actions else None)

    def on_press(self, event: tk.Event[tk.Misc]) -> None:
        """Arm a clickable line (presses elsewhere do nothing)."""
        line = self.line_at(event)
        self.pressed_line = line if line in self.layout.actions else None
        self.press_xy = (event.x, event.y)

    def on_release(self, event: tk.Event[tk.Misc]) -> str | None:
        """Act on the clicked line (press and release on the same line)."""
        pressed = self.pressed_line
        self.pressed_line = None

        if pressed is None:
            return None

        dx = abs(event.x - self.press_xy[0])
        dy = abs(event.y - self.press_xy[1])
        near = dx <= CLICK_SLOP and dy <= CLICK_SLOP

        if not near and self.line_at(event) != pressed:
            return None

        action = self.layout.actions[pressed]
        key = (action.repo_path, action.sha)

        if action.kind == "toggle":
            self.expanded ^= {key}
            self.render()
        elif action.kind == "more":
            self.show_all.add(key)
            self.render()
        else:
            self.on_action(action)

        return "break"
