"""About dialog (app menu): name, version, description, credits and license."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from PIL import Image, ImageTk

from gitesh.info import (
    APP_NAME,
    AUTHOR,
    CONTACT,
    DESCRIPTION,
    HOMEPAGE,
    ICON_PATH,
    LICENSE_NAME,
    VERSION,
    YEAR,
)
from gitesh.theme import FONT_UI, FONT_UI_BOLD, FONT_UI_SMALL, FONT_UI_TITLE, Colors
from gitesh.widgets.common import FlatButton
from gitesh.widgets.dialogs import Modal

ICON_SIZE = 96
WRAP = 360


def load_icon(size: int) -> ImageTk.PhotoImage | None:
    """The app icon shrunk to size x size, or None if it can't be read."""
    try:
        with Image.open(ICON_PATH) as image:
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            return ImageTk.PhotoImage(image)
    except OSError:
        return None


class AboutDialog(Modal):
    """Centered credits card. on_homepage opens the project page in the browser."""

    def __init__(self, parent: tk.Misc, on_homepage: Callable[[], None]) -> None:
        super().__init__(parent, f"About {APP_NAME}")
        self.on_homepage = on_homepage
        tk.Frame(self, bg=Colors.accent, height=3).pack(fill="x", side="top")
        body = tk.Frame(self, bg=Colors.panel, padx=32, pady=24)
        body.pack(fill="both", expand=True)

        # Kept on the dialog: Tk drops images that Python no longer references.
        self.icon = load_icon(ICON_SIZE)

        if self.icon is not None:
            tk.Label(body, image=self.icon, bg=Colors.panel).pack()

        title = tk.Frame(body, bg=Colors.panel)
        title.pack(pady=(10, 0))

        tk.Label(
            title, text=APP_NAME, font=FONT_UI_TITLE, fg=Colors.accent, bg=Colors.panel
        ).pack(side="left")

        tk.Label(
            title,
            text=VERSION,
            font=FONT_UI_SMALL,
            fg=Colors.text_faint,
            bg=Colors.panel,
        ).pack(side="left", padx=(6, 0), pady=(4, 0))

        self.add_line(body, DESCRIPTION, Colors.text, FONT_UI, (8, 14))
        self.add_line(body, f"Made by {AUTHOR} in {YEAR}", Colors.text, FONT_UI_BOLD)
        self.add_line(body, f"License: {LICENSE_NAME}", Colors.text_dim, FONT_UI)
        self.add_line(body, CONTACT, Colors.text_dim, FONT_UI)
        buttons = tk.Frame(body, bg=Colors.panel)
        buttons.pack(pady=(20, 0))

        FlatButton(
            buttons,
            "Homepage",
            self.open_homepage,
            padx=16,
            pady=6,
            tooltip=HOMEPAGE,
        ).pack(side="left", padx=(0, 8))

        close = FlatButton(
            buttons,
            "Close",
            self.close,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=18,
            pady=6,
        )

        close.pack(side="left")
        self.bind("<Return>", lambda _event: self.close())

    def add_line(
        self,
        parent: tk.Misc,
        text: str,
        color: str,
        font: str,
        pady: tuple[int, int] = (0, 2),
    ) -> None:
        """A centered, wrapped line of text."""

        tk.Label(
            parent,
            text=text,
            font=font,
            fg=color,
            bg=Colors.panel,
            wraplength=WRAP,
            justify="center",
        ).pack(pady=pady)

    def open_homepage(self) -> None:
        self.close()
        self.on_homepage()
