"""Left pane: app header with global buttons and the scrollable list of repo cards."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from gitesh.info import APP_NAME, VERSION
from gitesh.theme import FONT_UI, FONT_UI_BOLD, FONT_UI_SMALL, FONT_UI_TITLE, Colors
from gitesh.widgets.common import FlatButton, Tooltip
from gitesh.widgets.repo_card import RepoCard
from gitesh.widgets.scroll_frame import ScrollFrame


class Sidebar(tk.Frame):
    """Holds the repo cards. Cards must be created with `self.container` as master."""

    def __init__(
        self,
        master: tk.Misc,
        on_add: Callable[[], None],
        on_refresh_all: Callable[[], None],
        on_settings: Callable[[], None],
        on_app_menu: Callable[[tk.Widget], None],
    ) -> None:
        super().__init__(master, bg=Colors.panel)
        header = tk.Frame(self, bg=Colors.panel)
        header.pack(fill="x", padx=12, pady=(12, 8))

        # The app name opens the app menu (About, Expand / Collapse all, ...).
        self.app_name = tk.Label(
            header,
            text=APP_NAME,
            bg=Colors.panel,
            fg=Colors.accent,
            font=FONT_UI_TITLE,
            cursor="hand2",
        )

        self.app_name.pack(side="left")
        self.app_name.bind("<Enter>", lambda _event: self.hover_name(True))
        self.app_name.bind("<Leave>", lambda _event: self.hover_name(False))
        self.app_name.bind("<ButtonRelease-1>", lambda _e: on_app_menu(self.app_name))
        Tooltip(self.app_name, "Menu")

        tk.Label(
            header,
            text=VERSION,
            bg=Colors.panel,
            fg=Colors.text_faint,
            font=FONT_UI_SMALL,
        ).pack(side="left", padx=(6, 0), pady=(4, 0))

        FlatButton(
            header,
            "⚙ Settings",
            on_settings,
            kind="ghost",
            font=FONT_UI_SMALL,
            padx=8,
            pady=3,
            tooltip="Edit the settings",
        ).pack(side="right")

        FlatButton(
            header,
            "↻ Refresh",
            on_refresh_all,
            kind="ghost",
            font=FONT_UI_SMALL,
            padx=8,
            pady=3,
            tooltip="Refresh every repository",
        ).pack(side="right", padx=(0, 2))

        FlatButton(
            header,
            "+ Add repo",
            on_add,
            kind="ghost",
            font=FONT_UI_SMALL,
            padx=8,
            pady=3,
            tooltip="Register a repository",
        ).pack(side="right", padx=(0, 2))

        tk.Frame(self, bg=Colors.border, height=1).pack(fill="x")
        self.scroll = ScrollFrame(self, bg=Colors.panel)
        self.scroll.pack(fill="both", expand=True)
        self.container = self.scroll.inner
        self.empty = tk.Frame(self.container, bg=Colors.panel)

        tk.Label(
            self.empty,
            text="No repositories yet",
            bg=Colors.panel,
            fg=Colors.text,
            font=FONT_UI_BOLD,
        ).pack(pady=(40, 6))

        tk.Label(
            self.empty,
            text="Register the repositories you work on\nto see their changes here.",
            bg=Colors.panel,
            fg=Colors.text_dim,
            font=FONT_UI,
        ).pack()

        FlatButton(
            self.empty,
            "Add a repository",
            on_add,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=16,
            pady=6,
        ).pack(pady=(16, 0))

        self.cards: list[RepoCard] = []

        # Clicking the pane's background takes the focus away from a message box.
        for widget in (self, header, self.scroll.canvas, self.container):
            widget.bind("<Button-1>", self.take_focus, add="+")

    def hover_name(self, inside: bool) -> None:
        """Brighten the clickable app name while the pointer is over it."""
        self.app_name.configure(fg=Colors.accent_hover if inside else Colors.accent)

    def take_focus(self, _event: tk.Event[tk.Misc]) -> None:
        """Move the keyboard focus to the pane itself (the window still gets its keys)."""
        self.focus_set()

    def show_cards(self, cards: list[RepoCard]) -> None:
        """Display the given cards in order."""
        for card in self.cards:
            if card.winfo_exists():
                card.pack_forget()

        self.cards = cards

        if not cards:
            self.empty.pack(fill="x")
            return

        self.empty.pack_forget()

        for index, card in enumerate(cards):
            card.pack(fill="x", padx=10, pady=(10 if index == 0 else 0, 10))
