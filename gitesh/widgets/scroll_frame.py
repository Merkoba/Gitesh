"""A vertically scrollable container (canvas + inner frame)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from gitesh.widgets.wheel import set_wheel_handler


class ScrollFrame(tk.Frame):
    """Put children in `self.inner`. Scrolls with the wheel and a thin scrollbar."""

    def __init__(self, master: tk.Misc, bg: str) -> None:
        super().__init__(master, bg=bg)

        self.canvas = tk.Canvas(
            self, bg=bg, highlightthickness=0, bd=0, yscrollincrement=24
        )

        self.scrollbar = ttk.Scrollbar(
            self,
            orient="vertical",
            command=self.canvas.yview,
            style="Thin.Vertical.TScrollbar",
        )

        self.inner = tk.Frame(self.canvas, bg=bg)
        self.window = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.on_scroll)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.inner.bind("<Configure>", self.update_region)
        self.canvas.bind("<Configure>", self.on_canvas_configure)
        set_wheel_handler(self, self.on_wheel)

    def update_region(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        """Keep the scroll region in sync with the content height."""
        height = max(self.inner.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), height))

    def on_canvas_configure(self, event: tk.Event[tk.Misc]) -> None:
        # The inner frame always matches the visible width.
        self.canvas.itemconfigure(self.window, width=event.width)
        self.update_region()

    def on_scroll(self, first: float | str, last: float | str) -> None:
        """Update the scrollbar and hide it when everything fits."""
        self.scrollbar.set(first, last)

        if float(first) <= 0.0 and float(last) >= 1.0:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()

    def on_wheel(self, steps: int) -> None:
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(steps * 2, "units")
