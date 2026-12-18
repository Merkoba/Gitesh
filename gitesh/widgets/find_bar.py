"""Find bar for a Text widget: query, match count, Previous / Next / Close.

Used by the settings editor and the diff view. The owner decides where the bar
goes (pack_options) and calls open() (Ctrl+F), find_again() (F3 / Shift+F3)
and refresh() (after the text changes).
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

from gitesh.find import count_text, find_matches, match_index
from gitesh.theme import FONT_UI_SMALL, Colors
from gitesh.widgets.common import FlatButton, PlaceholderEntry

# Stands for an embedded image or window in the searched text (a Markdown
# preview's pictures and rules): Tk indexes count them, Text.get() skips them.
EMBEDDED_CHAR = "\ufffc"

# Highlights in the text: every match, and the current one (raised above the others).
FIND_TAGS = {
    "find_match": Colors.find_match,
    "find_current": Colors.find_current,
}


class FindBar(tk.Frame):
    """Case-insensitive search in a Text widget, hidden until open() is called.

    start_index is the Tk index the search starts from when the bar opens:
    "insert" for an editable text, "@0,0" (top of the view) for a read-only one.
    """

    def __init__(
        self,
        master: tk.Misc,
        text: tk.Text,
        *,
        placeholder: str = "Find",
        pack_options: dict[str, Any],
        bg: str = Colors.panel,
        padx: int = 0,
        pady: int = 0,
        start_index: str = "insert",
    ) -> None:
        super().__init__(master, bg=bg, padx=padx, pady=pady)
        self.text = text
        self.pack_options = pack_options
        self.start_index = start_index
        self.matches: list[tuple[int, int]] = []
        self.current: int | None = None
        self.query = ""

        # Where the search starts as the query is typed, so the current match stays put.
        self.search_start = 0

        self.entry = PlaceholderEntry(self, placeholder)
        self.entry.pack(side="left", fill="x", expand=True)

        self.count = tk.Label(
            self, font=FONT_UI_SMALL, fg=Colors.text_dim, bg=bg, width=12
        )

        self.count.pack(side="left", padx=(8, 0))

        FlatButton(
            self,
            "↑",
            lambda: self.step(True),
            tooltip="Previous match (Shift+Enter, Shift+F3)",
        ).pack(side="left", padx=(4, 0))

        FlatButton(
            self, "↓", lambda: self.step(False), tooltip="Next match (Enter, F3)"
        ).pack(side="left", padx=(4, 0))

        FlatButton(self, "✕", self.close, kind="ghost", tooltip="Close (Esc)").pack(
            side="left", padx=(4, 0)
        )

        self.configure_tags()
        self.entry.bind("<KeyRelease>", self.on_typed)
        self.entry.bind("<Return>", lambda _event: self.on_enter(False))
        self.entry.bind("<KP_Enter>", lambda _event: self.on_enter(False))
        self.entry.bind("<Shift-Return>", lambda _event: self.on_enter(True))
        self.entry.bind("<Escape>", self.on_escape)

    def set_text(self, text: tk.Text) -> None:
        """Search another Text widget from now on (the diff pane's view or its Markdown preview).

        Highlights in the previous one are removed; an open bar searches the new one on refresh().
        """
        if text is self.text:
            return

        for tag in FIND_TAGS:
            self.text.tag_remove(tag, "1.0", "end")

        self.text = text
        self.configure_tags()

    def configure_tags(self) -> None:
        """Match highlight colors in the searched text, above its other tags."""
        for tag, color in FIND_TAGS.items():
            self.text.tag_configure(tag, background=color)
            self.text.tag_raise(tag)

    def is_open(self) -> bool:
        return bool(self.winfo_ismapped())

    def open(self) -> None:
        """Show the bar and focus it, starting with the selected text if any."""
        if not self.is_open():
            self.pack(**self.pack_options)

        try:
            selected = self.text.get("sel.first", "sel.last")
        except tk.TclError:
            selected = ""

        if selected and "\n" not in selected:
            self.entry.set_value(selected)
            self.search_start = self.offset_of("sel.first")
        else:
            self.search_start = self.offset_of(self.start_index)

        self.entry.focus_set()
        self.entry.select_range(0, "end")
        self.query = self.entry.value()
        self.search(self.search_start)

    def find_again(self, backwards: bool) -> None:
        """F3 / Shift+F3: move to the next (or previous) match. When the bar is
        hidden it reopens with the last search, or like open() without one."""
        if self.is_open():
            self.step(backwards)
        elif self.entry.value():
            self.reopen(backwards)
        else:
            self.open()

    def reopen(self, backwards: bool) -> None:
        """Show the bar again with the query it had, and go to the match after
        (or before) start_index, skipping one that starts right there (the
        cursor sits on the match it last went to)."""
        self.pack(**self.pack_options)
        self.entry.focus_set()
        self.entry.select_range(0, "end")
        self.query = self.entry.value()
        offset = self.offset_of(self.start_index)
        self.search(offset + 1, move=not backwards)

        if backwards:
            self.set_current(match_index(self.matches, offset, backwards=True))

        if self.current is not None:
            self.search_start = self.matches[self.current][0]

    def close(self, focus: bool = True) -> None:
        """Hide the bar and remove its highlights.
        With focus, the text gets the keyboard focus back."""
        if not self.is_open():
            return

        self.pack_forget()
        self.query = ""
        self.matches = []
        self.current = None

        for tag in FIND_TAGS:
            self.text.tag_remove(tag, "1.0", "end")

        if focus:
            self.text.focus_set()

    def refresh(self) -> None:
        """Search the changed text again, without moving the cursor or the view."""
        if self.is_open():
            self.search(self.offset_of(self.start_index), move=False)

    def on_enter(self, backwards: bool) -> str:
        self.step(backwards)
        return "break"

    def on_escape(self, _event: tk.Event[tk.Misc]) -> str:
        # "break" keeps Escape from also reaching the window (it closes dialogs).
        self.close()
        return "break"

    def on_typed(self, _event: tk.Event[tk.Misc]) -> None:
        # Only search again when the query changed (not on Enter or arrow keys).
        if self.entry.value() != self.query:
            self.query = self.entry.value()
            self.search(self.search_start)

    def offset_of(self, index: str) -> int:
        """A Tk text index as a character offset from the start."""
        return len(self.content("1.0", index))

    def content(self, start: str, end: str) -> str:
        """The text between two indexes, with EMBEDDED_CHAR for each embedded image or window.

        Keeps offsets in step with Tk's "+N chars" indexes, which count them.
        """
        if not self.text.image_names() and not self.text.window_names():
            return self.text.get(start, end)

        pieces = [
            value if key == "text" else EMBEDDED_CHAR
            for key, value, _index in self.text.dump(
                start, end, text=True, image=True, window=True
            )
        ]

        return "".join(pieces)

    def index_of(self, offset: int) -> str:
        """Tk text index of a character offset."""
        return f"1.0 + {offset} chars"

    def current_span(self) -> tuple[str, str] | None:
        """Tk indexes of the current match, if any."""
        if self.current is None:
            return None

        start, end = self.matches[self.current]
        return self.index_of(start), self.index_of(end)

    def search(self, offset: int, move: bool = True) -> None:
        """Highlight every match and make the first one at or after offset current."""
        self.matches = find_matches(self.content("1.0", "end-1c"), self.query)
        self.text.tag_remove("find_match", "1.0", "end")

        for start, end in self.matches:
            self.text.tag_add("find_match", self.index_of(start), self.index_of(end))

        self.set_current(match_index(self.matches, offset), move)

    def step(self, backwards: bool) -> None:
        """Move to the next (or previous) match, wrapping around the ends."""
        if self.query != self.entry.value():
            self.query = self.entry.value()
            self.search(self.search_start)

        if self.current is None:
            return

        start = self.matches[self.current][0]
        offset = start if backwards else start + 1
        self.set_current(match_index(self.matches, offset, backwards))

        # Typing more of the query continues from the match reached.
        if self.current is not None:
            self.search_start = self.matches[self.current][0]

    def set_current(self, index: int | None, move: bool = True) -> None:
        """Mark a match as current, update the counter and, with move,
        put the cursor on it and scroll it into view."""
        self.current = index
        self.text.tag_remove("find_current", "1.0", "end")
        span = self.current_span()

        if span is not None:
            self.text.tag_add("find_current", *span)

        if span is not None and move:
            self.text.mark_set("insert", span[0])
            self.text.see(span[0])

        color = Colors.danger if self.query and index is None else Colors.text_dim
        self.count.configure(
            text=count_text(self.query, index, len(self.matches)), fg=color
        )
