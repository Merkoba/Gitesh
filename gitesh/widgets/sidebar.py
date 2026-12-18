"""Left pane: app header with global buttons and the scrollable list of repo cards."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from gitesh.info import APP_NAME, VERSION
from gitesh.theme import FONT_UI, FONT_UI_BOLD, FONT_UI_SMALL, FONT_UI_TITLE, Colors
from gitesh.widgets.common import FlatButton, Tooltip
from gitesh.widgets.repo_card import RepoCard
from gitesh.widgets.scroll_frame import ScrollFrame

# Space between two cards (the bottom padding of each card).
CARD_GAP = 10

# Dragging a card this close to the top / bottom edge of the list scrolls it.
SCROLL_EDGE = 28
SCROLL_INTERVAL_MS = 40

# A card's (top, bottom) inside the list.
Span = tuple[int, int]


def drop_slot(spans: list[Span], y: int) -> int:
    """The gap a card dropped at y lands in: 0 is above the first card, len(spans) below the last.

    A card counts as above the pointer once the pointer is past its middle.
    """
    return sum(1 for top, bottom in spans if y > (top + bottom) / 2)


def slot_offset(index: int, slot: int) -> int:
    """How many places the card at index moves when dropped in a slot (negative = up).

    The slots right above and right below the card itself leave it where it is.
    """
    return (slot if slot <= index else slot - 1) - index


def slot_line(spans: list[Span], slot: int) -> int:
    """The y of the drop line of a slot: the middle of the gap between its two cards."""
    if not spans:
        return 0

    if slot <= 0:
        return spans[0][0] - CARD_GAP // 2

    if slot >= len(spans):
        return spans[-1][1] + CARD_GAP // 2

    return (spans[slot - 1][1] + spans[slot][0]) // 2


def edge_scroll_step(y: int, height: int) -> int:
    """Scroll direction (-1 up, 1 down, 0 none) for a drag at y in a list this tall."""
    if y < SCROLL_EDGE:
        return -1

    return 1 if y > height - SCROLL_EDGE else 0


class Sidebar(tk.Frame):
    """Holds the repo cards. Cards must be created with `self.container` as master."""

    def __init__(
        self,
        master: tk.Misc,
        on_add: Callable[[], None],
        on_refresh_all: Callable[[], None],
        on_settings: Callable[[], None],
        on_app_menu: Callable[[tk.Widget], None],
        on_move: Callable[[str, int], None],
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

        # Double-clicking the empty space below the cards adds a repo. Only the canvas
        # area the inner frame doesn't cover gets these clicks, so cards are unaffected.
        self.scroll.canvas.bind("<Double-Button-1>", lambda _e: on_add())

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
        self.on_move = on_move

        # Reordering by dragging a card's handle: the card dragged, where the pointer
        # is (screen y), and the line showing where the card would land.
        self.dragged: RepoCard | None = None
        self.drag_y_root = 0
        self.scroll_job: str | None = None
        self.drop_line = tk.Frame(self.container, bg=Colors.accent, height=2)

    def hover_name(self, inside: bool) -> None:
        """Turn the clickable app name orange while the pointer is over it."""
        self.app_name.configure(fg=Colors.title_hover if inside else Colors.accent)

    def show_cards(self, cards: list[RepoCard]) -> None:
        """Display the given cards in order."""
        for card in self.cards:
            if card.winfo_exists():
                card.pack_forget()

        self.end_drag()
        self.cards = cards

        if not cards:
            self.empty.pack(fill="x")
            return

        self.empty.pack_forget()

        for index, card in enumerate(cards):
            card.pack(fill="x", padx=10, pady=(CARD_GAP if index == 0 else 0, CARD_GAP))
            self.bind_drag(card)

    # ----- Reordering by dragging -----

    def bind_drag(self, card: RepoCard) -> None:
        """Make a card's handle drag it (binding again replaces the earlier bindings)."""
        card.grip.bind("<ButtonPress-1>", lambda event: self.start_drag(card, event))
        card.grip.bind("<B1-Motion>", self.on_drag)
        card.grip.bind("<ButtonRelease-1>", self.on_drop)

    def start_drag(self, card: RepoCard, event: tk.Event[tk.Misc]) -> None:
        if len(self.cards) < 2:
            return

        self.dragged = card
        self.drag_y_root = event.y_root
        card.set_dragging(True)
        self.autoscroll()

    def on_drag(self, event: tk.Event[tk.Misc]) -> None:
        if self.dragged is not None:
            self.drag_y_root = event.y_root
            self.update_drop_line()

    def on_drop(self, event: tk.Event[tk.Misc]) -> None:
        """Move the dragged card to the slot under the pointer."""
        card = self.dragged

        if card is None:
            return

        self.drag_y_root = event.y_root
        offset = self.drop_offset()
        self.end_drag()

        if offset:
            self.on_move(card.entry.path, offset)

    def end_drag(self) -> None:
        """Leave the drag state: no outline, no drop line, no scrolling."""
        if self.scroll_job is not None:
            self.after_cancel(self.scroll_job)
            self.scroll_job = None

        self.drop_line.place_forget()

        if self.dragged is not None and self.dragged.winfo_exists():
            self.dragged.set_dragging(False)

        self.dragged = None

    def card_spans(self) -> list[Span]:
        return [
            (card.winfo_y(), card.winfo_y() + card.winfo_height())
            for card in self.cards
        ]

    def drop_target(self) -> tuple[int, int]:
        """(slot under the pointer, places the dragged card would move) of the drag."""
        if self.dragged is None or self.dragged not in self.cards:
            return 0, 0

        y = self.drag_y_root - self.container.winfo_rooty()
        slot = drop_slot(self.card_spans(), y)
        return slot, slot_offset(self.cards.index(self.dragged), slot)

    def drop_offset(self) -> int:
        return self.drop_target()[1]

    def update_drop_line(self) -> None:
        """Show the line where the card would land, or nothing if it would stay in place."""
        slot, offset = self.drop_target()

        if not offset:
            self.drop_line.place_forget()
            return

        y = slot_line(self.card_spans(), slot) - 1
        self.drop_line.place(x=10, y=y, relwidth=1.0, width=-20)
        self.drop_line.lift()

    def autoscroll(self) -> None:
        """While dragging, scroll the list when the pointer is held near its top or bottom."""
        self.scroll_job = None

        if self.dragged is None:
            return

        canvas = self.scroll.canvas
        y = self.drag_y_root - canvas.winfo_rooty()
        step = edge_scroll_step(y, canvas.winfo_height())

        if step:
            canvas.yview_scroll(step, "units")
            self.update_drop_line()

        self.scroll_job = self.after(SCROLL_INTERVAL_MS, self.autoscroll)
