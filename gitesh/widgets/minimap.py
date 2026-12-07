"""Minimap: a zoomed-out overview of the document that doubles as its scrollbar.

Each line becomes a thin bar shaped like the line's text (indent + length).
Added/removed lines get colored backgrounds and a strong marker on the left
edge, so changes are easy to spot. Click to jump, drag to scroll.
"""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable

from gitesh.theme import Colors
from gitesh.widgets.wheel import WheelHandler, set_wheel_handler

MINIMAP_WIDTH = 84
MAX_LINE_PX = 3.0
SILHOUETTE_CHARS = 110
TEXT_X = 9
MIN_VIEW_PX = 10

# When several lines share one pixel row, the most important kind wins.
PRIORITY = {"": 0, "ctx": 1, "hunk": 2, "del": 3, "add": 4}

ROW_COLORS = {
    "add": (Colors.minimap_add_bg, Colors.minimap_add, Colors.minimap_add_text),
    "del": (Colors.minimap_del_bg, Colors.minimap_del, Colors.minimap_del_text),
    "hunk": (Colors.minimap_hunk, "", Colors.minimap_text),
}


class Minimap(tk.Canvas):
    """Overview canvas. Call set_lines() with the document, set_view() on scroll."""

    def __init__(
        self,
        master: tk.Misc,
        on_scroll_to: Callable[[float], None],
        on_wheel: WheelHandler,
    ) -> None:
        super().__init__(
            master,
            width=MINIMAP_WIDTH,
            bg=Colors.minimap_bg,
            highlightthickness=0,
            bd=0,
        )

        self.on_scroll_to = on_scroll_to
        self.kinds: list[str] = []
        self.shapes: list[tuple[int, int]] = []
        self.first = 0.0
        self.last = 1.0
        self.drag_offset = 0.0
        self.drag_span = 0.0
        self.dragging = False
        self.real_view = (0.0, 1.0)
        self.redraw_job: str | None = None
        self.bind("<Configure>", lambda _event: self.schedule_redraw())
        self.bind("<ButtonPress-1>", self.on_press)
        self.bind("<B1-Motion>", self.on_drag)
        self.bind("<ButtonRelease-1>", self.on_release)
        set_wheel_handler(self, on_wheel)

    def set_lines(self, kinds: list[str], texts: list[str]) -> None:
        """Set the document: one kind ("add", "del", "ctx", "hunk") and text per line."""
        self.kinds = kinds
        self.shapes = [line_shape(text) for text in texts]
        self.schedule_redraw()

    def set_view(self, first: float, last: float) -> None:
        """Update the visible-region rectangle (fractions of the document)."""
        self.real_view = (first, last)

        # While dragging, the rectangle follows the mouse instead of the text's
        # reported position, which snaps to lines and wobbles (Tk estimates line heights).
        if self.dragging:
            return

        self.first = first
        self.last = last
        self.update_view()

    def line_scale(self) -> float:
        """Pixels per line: up to MAX_LINE_PX, smaller for long documents."""
        count = len(self.kinds)
        height = max(self.winfo_height(), 1)
        return min(MAX_LINE_PX, height / count) if count else 1.0

    def content_height(self) -> float:
        return len(self.kinds) * self.line_scale()

    def schedule_redraw(self) -> None:
        if self.redraw_job is None:
            self.redraw_job = self.after_idle(self.redraw)

    def redraw(self) -> None:
        """Draw the whole minimap from scratch."""
        self.redraw_job = None
        self.delete("all")

        if not self.kinds:
            return

        scale = self.line_scale()
        width = self.winfo_width()
        char_w = (width - TEXT_X - 4) / SILHOUETTE_CHARS

        # The view rectangle is drawn first so the lines stay visible on top of it.
        self.create_rectangle(
            0, 0, 0, 0, fill=Colors.minimap_view, outline="", tags="view"
        )

        if scale >= 1:
            gap = 0.6 if scale >= 2 else 0.0

            for index, kind in enumerate(self.kinds):
                top = index * scale

                self.draw_row(
                    kind,
                    self.shapes[index],
                    top,
                    top + max(scale - gap, 1),
                    width,
                    char_w,
                )
        else:
            # Several lines per pixel row: merge them, keeping the most important kind.
            rows = math.ceil(len(self.kinds) * scale)

            row_kinds = [""] * rows
            row_shapes = [(SILHOUETTE_CHARS, 0)] * rows

            for index, kind in enumerate(self.kinds):
                row = min(int(index * scale), rows - 1)

                if PRIORITY[kind] > PRIORITY[row_kinds[row]]:
                    row_kinds[row] = kind

                indent, end = self.shapes[index]

                if end:
                    old_indent, old_end = row_shapes[row]
                    row_shapes[row] = (min(old_indent, indent), max(old_end, end))

            for row in range(rows):
                self.draw_row(
                    row_kinds[row], row_shapes[row], row, row + 1, width, char_w
                )

        self.create_rectangle(
            0, 0, 0, 0, outline=Colors.minimap_view_outline, tags="view_outline"
        )

        self.update_view()

    def draw_row(
        self,
        kind: str,
        shape: tuple[int, int],
        top: float,
        bottom: float,
        width: int,
        char_w: float,
    ) -> None:
        """Draw one line (or merged pixel row) of the minimap."""

        background, marker, text_color = ROW_COLORS.get(
            kind, ("", "", Colors.minimap_text)
        )

        if background:
            self.create_rectangle(0, top, width, bottom, fill=background, outline="")

        if marker:
            self.create_rectangle(0, top, 4, bottom, fill=marker, outline="")

        indent, end = shape

        if end > indent:
            left = TEXT_X + indent * char_w
            right = TEXT_X + min(end, SILHOUETTE_CHARS) * char_w

            self.create_rectangle(
                left, top, max(right, left + 1), bottom, fill=text_color, outline=""
            )

    def view_bounds(self) -> tuple[float, float]:
        """Pixel top/bottom of the visible-region rectangle."""
        height = self.content_height()
        top = self.first * height
        bottom = max(self.last * height, top + MIN_VIEW_PX)
        return top, bottom

    def update_view(self) -> None:
        if not self.kinds:
            return

        top, bottom = self.view_bounds()
        width = self.winfo_width()
        self.coords("view", 0, top, width, bottom)
        self.coords("view_outline", 0, top, width - 1, bottom)

    def on_press(self, event: tk.Event[tk.Misc]) -> None:
        if not self.kinds:
            return

        top, bottom = self.view_bounds()
        self.dragging = True
        self.drag_span = self.last - self.first

        # Grabbing the rectangle keeps the grab point; clicking elsewhere centers on it.
        if top <= event.y <= bottom:
            self.drag_offset = event.y - top
        else:
            self.drag_offset = (bottom - top) / 2
            self.scroll_to_pixel(event.y)

    def on_drag(self, event: tk.Event[tk.Misc]) -> None:
        if self.kinds:
            self.scroll_to_pixel(event.y)

    def on_release(self, _event: tk.Event[tk.Misc]) -> None:
        """End the drag and show where the text actually ended up."""
        if not self.dragging:
            return

        self.dragging = False
        self.set_view(*self.real_view)

    def scroll_to_pixel(self, y: float) -> None:
        """Scroll so the rectangle's top sits under the mouse (minus the grab offset)."""
        fraction, at_end = drag_fraction(
            y - self.drag_offset, self.content_height(), self.drag_span
        )

        # Move the rectangle right away, keeping its size fixed during the drag.
        self.first = fraction
        self.last = fraction + self.drag_span
        self.update_view()

        # The rectangle's span is an estimate (viewport / line height) and the text
        # scrolls by whole lines, so pinned at the bottom it asks for the real end
        # instead of stopping a few pixels short.
        self.on_scroll_to(1.0 if at_end else fraction)


def drag_fraction(top: float, height: float, span: float) -> tuple[float, bool]:
    """Document fraction for a view rectangle whose top is at pixel top.

    Clamped so the rectangle stays inside the minimap; the flag is True when
    it's pinned at the bottom (the view should go to the very end).
    """

    limit = max(1.0 - span, 0.0)
    fraction = min(max(top / max(height, 1), 0.0), limit)
    return fraction, fraction >= limit


def line_shape(text: str) -> tuple[int, int]:
    """(indent, end) of a line in characters, with tabs counted as 4."""
    expanded = text.expandtabs(4).rstrip()
    stripped = expanded.lstrip()

    if not stripped:
        return 0, 0

    return len(expanded) - len(stripped), len(expanded)
