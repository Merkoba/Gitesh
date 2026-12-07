"""Toasts: small notifications in the bottom-right corner, optionally with an action (e.g. Undo)."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from gitesh.theme import FONT_UI, FONT_UI_BOLD, Colors
from gitesh.widgets.common import FlatButton

KIND_COLORS = {
    "info": Colors.accent,
    "success": Colors.success,
    "warning": Colors.warning,
    "error": Colors.danger,
}


class ToastManager:
    """Shows one toast at a time over the main window. Hovering pauses the timer."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.frame: tk.Frame | None = None
        self.hide_job: str | None = None

    def show(
        self,
        message: str,
        kind: str = "info",
        action: tuple[str, Callable[[], None]] | None = None,
        timeout_ms: int = 4000,
    ) -> None:
        """Display a toast, replacing the current one."""
        self.hide()
        frame = tk.Frame(self.root, bg=Colors.toast_bg, highlightthickness=1, highlightbackground=Colors.border)
        tk.Frame(frame, bg=KIND_COLORS.get(kind, Colors.accent), width=4).pack(side="left", fill="y")
        FlatButton(frame, "✕", self.hide, kind="ghost", padx=8, pady=2).pack(side="right", padx=(0, 6))

        if action is not None:
            label, callback = action

            def run_action() -> None:
                self.hide()
                callback()

            FlatButton(frame, label, run_action, kind="accent", font=FONT_UI_BOLD, padx=12, pady=4).pack(side="right", padx=(8, 4))

        tk.Label(frame, text=message, bg=Colors.toast_bg, fg=Colors.text_bright, font=FONT_UI, padx=14, pady=10, wraplength=420, justify="left").pack(side="left")
        frame.place(relx=1.0, rely=1.0, x=-18, y=-18, anchor="se")
        frame.lift()
        frame.bind("<Enter>", lambda _event: self.cancel_timer())
        frame.bind("<Leave>", lambda _event: self.start_timer(2500))
        self.frame = frame
        self.start_timer(timeout_ms)

    def start_timer(self, delay_ms: int) -> None:
        self.cancel_timer()
        self.hide_job = self.root.after(delay_ms, self.hide)

    def cancel_timer(self) -> None:
        if self.hide_job is not None:
            self.root.after_cancel(self.hide_job)
            self.hide_job = None

    def hide(self) -> None:
        """Remove the current toast, if any."""
        self.cancel_timer()

        if self.frame is not None:
            self.frame.destroy()
            self.frame = None
