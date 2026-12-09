"""Modal dialogs: the generic confirm system and the error dialog.

Confirmations are described by a ConfirmSpec (see confirms.py for the
presets used across the app) and shown with ask_confirm(), which blocks
until the user answers and returns True only on an explicit confirm.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk

from gitesh.theme import FONT_MONO, FONT_UI, FONT_UI_BOLD, FONT_UI_TITLE, Colors
from gitesh.widgets.common import FlatButton, PlaceholderEntry, copy_to_clipboard

WRAP = 440


class Modal(tk.Toplevel):
    """Base for themed modal windows centered over their parent window."""

    def __init__(self, parent: tk.Misc, title: str, resizable: bool = False) -> None:
        self.parent_window = parent.winfo_toplevel()
        super().__init__(self.parent_window, bg=Colors.panel)
        self.title(title)
        self.transient(self.parent_window)
        self.resizable(resizable, resizable)
        self.previous_grab = str(self.tk.call("grab", "current"))
        self.initial_focus: tk.Misc = self
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())

    def show(self, width: int | None = None, height: int | None = None) -> None:
        """Center, grab input and block until the window is closed."""
        self.update_idletasks()
        w = width or self.winfo_reqwidth()
        h = height or self.winfo_reqheight()

        x = (
            self.parent_window.winfo_rootx()
            + (self.parent_window.winfo_width() - w) // 2
        )

        y = (
            self.parent_window.winfo_rooty()
            + (self.parent_window.winfo_height() - h) // 3
        )

        size = f"{w}x{h}" if width and height else ""
        self.geometry(f"{size}+{max(x, 0)}+{max(y, 0)}")

        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass

        self.initial_focus.focus_set()
        self.wait_window()

    def close(self) -> None:
        """Destroy the window and hand the grab back to a parent modal, if any."""
        previous = self.previous_grab
        self.destroy()

        if previous:
            try:
                self.parent_window.tk.call("grab", "set", previous)
            except tk.TclError:
                pass


@dataclass(frozen=True)
class ConfirmSpec:
    """Describes a confirmation: texts and whether the action is destructive."""

    title: str
    message: str
    detail: str = ""
    confirm_text: str = "Confirm"
    cancel_text: str = "Cancel"
    danger: bool = False
    # When set, the dialog shows a single-line input with this hint (read it with ask_confirm_input).
    input_placeholder: str | None = None

    # Text the input starts with, all selected so typing replaces it.
    input_value: str = ""


class ConfirmDialog(Modal):
    """Shows a ConfirmSpec. Cancel is focused, Enter does nothing on purpose.

    With an input (spec.input_placeholder), the input is focused instead and
    Enter in it confirms, since typing there is already a deliberate choice.
    """

    def __init__(self, parent: tk.Misc, spec: ConfirmSpec) -> None:
        super().__init__(parent, spec.title)
        self.confirmed = False
        self.value = ""
        self.entry: PlaceholderEntry | None = None

        tk.Frame(
            self, bg=Colors.danger if spec.danger else Colors.accent, height=3
        ).pack(fill="x", side="top")

        body = tk.Frame(self, bg=Colors.panel, padx=24, pady=20)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text=spec.message,
            font=FONT_UI_TITLE,
            fg=Colors.text_bright,
            bg=Colors.panel,
            wraplength=WRAP,
            justify="left",
            anchor="w",
        ).pack(fill="x")

        if spec.detail:
            detail = tk.Label(
                body,
                text=spec.detail,
                font=FONT_UI,
                fg=Colors.text_dim,
                bg=Colors.panel,
                wraplength=WRAP,
                justify="left",
                anchor="w",
            )

            detail.pack(fill="x", pady=(10, 0))

        if spec.input_placeholder is not None:
            self.entry = PlaceholderEntry(body, placeholder=spec.input_placeholder)
            self.entry.pack(fill="x", pady=(14, 0))

            if spec.input_value:
                self.entry.set_value(spec.input_value)
                self.entry.select_range(0, "end")
                self.entry.icursor("end")

            self.entry.bind("<Return>", lambda _event: self.on_confirm())
            self.initial_focus = self.entry

        buttons = tk.Frame(body, bg=Colors.panel)
        buttons.pack(fill="x", pady=(22, 0))
        kind = "danger" if spec.danger else "accent"

        FlatButton(
            buttons,
            spec.confirm_text,
            self.on_confirm,
            kind=kind,
            font=FONT_UI_BOLD,
            padx=16,
            pady=6,
        ).pack(side="right")

        FlatButton(buttons, spec.cancel_text, self.close, padx=16, pady=6).pack(
            side="right", padx=(0, 8)
        )

    def on_confirm(self) -> None:
        if self.entry is not None:
            self.value = self.entry.value().strip()

        self.confirmed = True
        self.close()


def ask_confirm(parent: tk.Misc, spec: ConfirmSpec) -> bool:
    """Show a confirmation and return True only if the user confirmed."""
    dialog = ConfirmDialog(parent, spec)
    dialog.show()
    return dialog.confirmed


def ask_confirm_input(parent: tk.Misc, spec: ConfirmSpec) -> str | None:
    """Show a confirmation with an input. Returns the typed text (stripped, maybe empty), or None if canceled."""
    dialog = ConfirmDialog(parent, spec)
    dialog.show()
    return dialog.value if dialog.confirmed else None


class ErrorDialog(Modal):
    """An error message with the (scrollable, copyable) output of the failed command."""

    def __init__(self, parent: tk.Misc, title: str, message: str, output: str) -> None:
        super().__init__(parent, title)
        self.output = output
        tk.Frame(self, bg=Colors.danger, height=3).pack(fill="x", side="top")
        body = tk.Frame(self, bg=Colors.panel, padx=24, pady=20)
        body.pack(fill="both", expand=True)

        tk.Label(
            body,
            text=title,
            font=FONT_UI_TITLE,
            fg=Colors.text_bright,
            bg=Colors.panel,
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            body,
            text=message,
            font=FONT_UI,
            fg=Colors.text_dim,
            bg=Colors.panel,
            wraplength=560,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(8, 0))

        if output:
            box = tk.Frame(body, bg=Colors.border)
            box.pack(fill="both", expand=True, pady=(14, 0))
            lines = min(max(output.count("\n") + 1, 3), 14)

            text = tk.Text(
                box,
                height=lines,
                width=80,
                wrap="word",
                font=FONT_MONO,
                bg=Colors.bg,
                fg=Colors.text,
                bd=0,
                highlightthickness=0,
                padx=10,
                pady=8,
            )

            scrollbar = ttk.Scrollbar(
                box,
                orient="vertical",
                command=text.yview,
                style="Thin.Vertical.TScrollbar",
            )

            text.configure(yscrollcommand=scrollbar.set)
            text.insert("1.0", output)
            text.configure(state="disabled")
            text.pack(side="left", fill="both", expand=True, padx=1, pady=1)
            scrollbar.pack(side="right", fill="y")

        buttons = tk.Frame(body, bg=Colors.panel)
        buttons.pack(fill="x", pady=(18, 0))

        FlatButton(
            buttons,
            "Close",
            self.close,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=16,
            pady=6,
        ).pack(side="right")

        if output:
            FlatButton(buttons, "Copy output", self.copy, padx=16, pady=6).pack(
                side="right", padx=(0, 8)
            )

    def copy(self) -> None:
        copy_to_clipboard(self, self.output)


def show_error(parent: tk.Misc, title: str, message: str, output: str = "") -> None:
    """Show an error dialog and wait until it's closed."""
    ErrorDialog(parent, title, message, output).show()
