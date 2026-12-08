"""LinkText: a read-only Text whose lines can be clicked like links.

Used by the recent activity overview and the unpushed commits dialog. The
owner says which lines are clickable (set_clickable()) and gets the number
of the clicked line. Clickable lines are highlighted under the pointer, with
a hand cursor. A click acts on release, on the line that was pressed.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Container
from typing import Any

from gitesh.theme import Colors
from gitesh.widgets.common import pointer_inside

# A release this many pixels from its press still clicks the pressed line,
# even if it slipped onto the next one (the lines are close together).
CLICK_SLOP = 6


class LinkText(tk.Text):
    """A Text with clickable lines. options are the usual tk.Text options."""

    def __init__(
        self, master: tk.Misc, on_click: Callable[[int], None], **options: Any
    ) -> None:
        super().__init__(master, **options)
        self.on_click = on_click
        self.clickable: Container[int] = ()

        # Clickable line under the last button press, clicked if the release is on it too.
        self.pressed_line: int | None = None
        self.press_xy = (0, 0)

        self.tag_configure("hover", background=Colors.card_hover)
        self.bind("<Motion>", self.on_motion)
        self.bind("<Leave>", lambda _event: self.set_hover(None))
        self.bind("<ButtonPress-1>", self.on_press)
        self.bind("<ButtonRelease-1>", self.on_release)

    def set_clickable(self, lines: Container[int]) -> None:
        """The line numbers (1-based) that can be clicked, after the text changed."""
        self.clickable = lines
        self.refresh_hover()

    def line_at(self, x: int, y: int) -> int:
        return int(self.index(f"@{x},{y}").split(".")[0])

    def set_hover(self, line: int | None) -> None:
        """Highlight a clickable line (the hand cursor says it can be clicked)."""
        self.tag_remove("hover", "1.0", "end")

        if line is None:
            self.configure(cursor="")
        else:
            # Above the owner's tags, which are configured after this one.
            self.tag_raise("hover")

            self.tag_add("hover", f"{line}.0", f"{line + 1}.0")
            self.configure(cursor="hand2")

    def refresh_hover(self) -> None:
        """Highlight the clickable line under the pointer, wherever the text moved."""
        if not pointer_inside(self):
            self.set_hover(None)
            return

        x = self.winfo_pointerx() - self.winfo_rootx()
        y = self.winfo_pointery() - self.winfo_rooty()
        line = self.line_at(x, y)
        self.set_hover(line if line in self.clickable else None)

    def on_motion(self, event: tk.Event[tk.Misc]) -> None:
        line = self.line_at(event.x, event.y)
        self.set_hover(line if line in self.clickable else None)

    def on_press(self, event: tk.Event[tk.Misc]) -> str | None:
        """Arm a clickable line. Presses elsewhere keep the usual behavior (selecting text)."""
        line = self.line_at(event.x, event.y)
        self.pressed_line = line if line in self.clickable else None
        self.press_xy = (event.x, event.y)
        return "break" if self.pressed_line is not None else None

    def on_release(self, event: tk.Event[tk.Misc]) -> str | None:
        """Click the pressed line if the release is on it too (or very close).

        Done on release: acting on press would leave the button held over
        whatever the click opens, and moving the mouse before letting go
        would select its text.
        """

        pressed = self.pressed_line
        self.pressed_line = None

        if pressed is None:
            return None

        dx = abs(event.x - self.press_xy[0])
        dy = abs(event.y - self.press_xy[1])
        near = dx <= CLICK_SLOP and dy <= CLICK_SLOP

        if not near and self.line_at(event.x, event.y) != pressed:
            return None

        self.on_click(pressed)
        return "break"
