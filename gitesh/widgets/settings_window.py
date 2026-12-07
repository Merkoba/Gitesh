"""Settings editor: the TOML settings file in a text editor with Save / Restore defaults."""

from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from gitesh import confirms
from gitesh.config import (
    SETTINGS_PATH,
    Settings,
    SettingsError,
    add_repo_text,
    parse_settings,
    read_settings_text,
    restore_defaults_text,
    save_settings_text,
)
from gitesh.theme import (
    FONT_MONO,
    FONT_UI,
    FONT_UI_BOLD,
    FONT_UI_SMALL,
    FONT_UI_TITLE,
    Colors,
)
from gitesh.widgets.common import FlatButton, PlaceholderEntry
from gitesh.widgets.dialogs import Modal, ask_confirm
from gitesh.widgets.repo_wizard import RepoWizard

KEY_RE = re.compile(r"^\s*([A-Za-z0-9_\-]+)\s*=")
STRING_RE = re.compile(r'"(?:[^"\\]|\\.)*"')
VALUE_RE = re.compile(r"=\s*(true|false|[-+]?[0-9][0-9_.]*)\s*$")

TOML_TAGS = {
    "toml_comment": Colors.toml_comment,
    "toml_header": Colors.toml_header,
    "toml_key": Colors.toml_key,
    "toml_string": Colors.toml_string,
    "toml_value": Colors.toml_value,
}

# Find bar highlights: every match, and the one the cursor is on (drawn above the others).
FIND_TAGS = {
    "find_match": Colors.find_match,
    "find_current": Colors.find_current,
}


def find_matches(text: str, query: str) -> list[tuple[int, int]]:
    """Character spans (start, end) of every case-insensitive occurrence of query."""
    if not query:
        return []

    return [
        (match.start(), match.end())
        for match in re.finditer(re.escape(query), text, re.IGNORECASE)
    ]


def match_index(
    matches: list[tuple[int, int]], offset: int, backwards: bool = False
) -> int | None:
    """Index of the first match starting at or after offset (or the last one
    starting before it when going backwards), wrapping around the ends."""
    if not matches:
        return None

    if backwards:
        before = [i for i, (start, _end) in enumerate(matches) if start < offset]
        return before[-1] if before else len(matches) - 1

    return next((i for i, (start, _end) in enumerate(matches) if start >= offset), 0)


def comment_start(line: str) -> int | None:
    """Column where a # comment starts, ignoring # inside quoted strings."""
    quote: str | None = None
    escaped = False

    for column, char in enumerate(line):
        if escaped:
            escaped = False
        elif char == "\\" and quote == '"':
            escaped = True
        elif quote is not None:
            if char == quote:
                quote = None
        elif char in ('"', "'"):
            quote = char
        elif char == "#":
            return column

    return None


def highlight_toml(text: tk.Text) -> None:
    """Simple per-line TOML syntax highlighting."""
    for tag in TOML_TAGS:
        text.tag_remove(tag, "1.0", "end")

    for row, line in enumerate(text.get("1.0", "end-1c").split("\n"), start=1):
        start = comment_start(line)
        code = line if start is None else line[:start]

        if start is not None:
            text.tag_add("toml_comment", f"{row}.{start}", f"{row}.end")

        if code.strip().startswith("["):
            text.tag_add("toml_header", f"{row}.0", f"{row}.{len(code.rstrip())}")
            continue

        key = KEY_RE.match(code)

        if key:
            text.tag_add("toml_key", f"{row}.{key.start(1)}", f"{row}.{key.end(1)}")

        for match in STRING_RE.finditer(code):
            text.tag_add(
                "toml_string", f"{row}.{match.start()}", f"{row}.{match.end()}"
            )

        value = VALUE_RE.search(code)

        if value:
            text.tag_add(
                "toml_value", f"{row}.{value.start(1)}", f"{row}.{value.end(1)}"
            )


class SettingsWindow(Modal):
    """Edits ~/.config/gitesh/settings.toml as text. Nothing is applied until Save."""

    def __init__(self, parent: tk.Misc, on_saved: Callable[[Settings], None]) -> None:
        super().__init__(parent, "Gitesh settings", resizable=True)
        self.on_saved = on_saved
        self.highlight_job: str | None = None
        self.find_matches: list[tuple[int, int]] = []
        self.find_current: int | None = None
        self.find_query = ""

        # Where the search starts as the query is typed, so the current match stays put.
        self.find_anchor = 0

        try:
            self.original = read_settings_text()
        except OSError as exc:
            self.original = f"# Could not read {SETTINGS_PATH}: {exc}\n"

        tk.Frame(self, bg=Colors.accent, height=3).pack(fill="x", side="top")
        header = tk.Frame(self, bg=Colors.panel, padx=20, pady=14)
        header.pack(fill="x")

        tk.Label(
            header,
            text="Settings",
            font=FONT_UI_TITLE,
            fg=Colors.text_bright,
            bg=Colors.panel,
        ).pack(side="left")

        tk.Label(
            header,
            text=str(SETTINGS_PATH),
            font=FONT_UI_SMALL,
            fg=Colors.text_faint,
            bg=Colors.panel,
        ).pack(side="left", padx=(12, 0), pady=(4, 0))

        footer = tk.Frame(self, bg=Colors.panel, padx=20, pady=14)
        footer.pack(fill="x", side="bottom")

        self.message_label = tk.Label(
            footer,
            text="Edit the text and press Save. Lines starting with # are comments.",
            font=FONT_UI,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
            justify="left",
            wraplength=760,
        )

        self.message_label.pack(fill="x", pady=(0, 12))
        buttons = tk.Frame(footer, bg=Colors.panel)
        buttons.pack(fill="x")

        FlatButton(
            buttons,
            "Save",
            self.save,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=20,
            pady=6,
        ).pack(side="right")

        FlatButton(buttons, "Cancel", self.close, padx=16, pady=6).pack(
            side="right", padx=(0, 8)
        )

        FlatButton(
            buttons,
            "+ Add repo…",
            self.add_repo,
            padx=14,
            pady=6,
            tooltip="Append a [[repo]] block",
        ).pack(side="left")

        FlatButton(
            buttons,
            "Restore defaults",
            self.restore_defaults,
            kind="ghost_danger",
            padx=14,
            pady=6,
            tooltip="Reset everything except the [[repo]] entries",
        ).pack(side="left", padx=(8, 0))

        FlatButton(
            buttons,
            "Find…",
            self.open_find,
            padx=14,
            pady=6,
            tooltip="Find text in the settings (Ctrl+F)",
        ).pack(side="left", padx=(8, 0))

        box = tk.Frame(self, bg=Colors.border)
        box.pack(fill="both", expand=True, padx=20)
        self.build_find_bar(box)

        self.text = tk.Text(
            box,
            font=FONT_MONO,
            bg=Colors.bg,
            fg=Colors.text,
            insertbackground=Colors.text_bright,
            selectbackground=Colors.select,
            selectforeground=Colors.text_bright,
            bd=0,
            highlightthickness=0,
            padx=14,
            pady=10,
            undo=True,
            wrap="none",
            spacing1=1,
            spacing3=1,
        )

        scrollbar = ttk.Scrollbar(
            box,
            orient="vertical",
            command=self.text.yview,
            style="Thin.Vertical.TScrollbar",
        )

        self.text.configure(yscrollcommand=scrollbar.set)
        self.text.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        scrollbar.pack(side="right", fill="y")

        for tag, color in TOML_TAGS.items():
            self.text.tag_configure(tag, foreground=color)

        for tag, color in FIND_TAGS.items():
            self.text.tag_configure(tag, background=color)

        self.text.bind("<Control-f>", self.on_find_key)
        self.bind("<Control-f>", self.on_find_key)

        self.text.insert("1.0", self.original)
        self.text.edit_reset()
        self.text.bind("<<Modified>>", self.on_modified)
        highlight_toml(self.text)
        self.after_idle(self.text.focus_set)

    def show_settings(self) -> None:
        """Open the editor and block until it's closed."""
        self.show(width=860, height=720)

    def current_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def set_text(self, text: str) -> None:
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        highlight_toml(self.text)

    def set_message(self, message: str, color: str = Colors.text_dim) -> None:
        self.message_label.configure(text=message, fg=color)

    def on_modified(self, _event: tk.Event[tk.Misc]) -> None:
        # Highlight shortly after typing stops, and re-arm the <<Modified>> event.
        self.text.edit_modified(False)

        if self.highlight_job is not None:
            self.after_cancel(self.highlight_job)

        self.highlight_job = self.after(120, self.run_highlight)

    def run_highlight(self) -> None:
        self.highlight_job = None
        highlight_toml(self.text)

        # Keep the find highlights in step with the edited text (without moving the cursor).
        if self.find_bar.winfo_ismapped():
            self.search(self.cursor_offset(), move=False)

    def build_find_bar(self, box: tk.Frame) -> None:
        """The find bar under the text: query, match count, Prev / Next / Close.
        Hidden until opened with Ctrl+F or the Find button."""
        self.find_box = box
        self.find_bar = tk.Frame(self, bg=Colors.panel, padx=20)
        self.find_entry = PlaceholderEntry(self.find_bar, "Find in settings")
        self.find_entry.pack(side="left", fill="x", expand=True)

        self.find_count = tk.Label(
            self.find_bar,
            font=FONT_UI_SMALL,
            fg=Colors.text_dim,
            bg=Colors.panel,
            width=12,
        )

        self.find_count.pack(side="left", padx=(8, 0))

        FlatButton(
            self.find_bar, "↑", lambda: self.find_step(True), tooltip="Previous match"
        ).pack(side="left", padx=(4, 0))

        FlatButton(
            self.find_bar, "↓", lambda: self.find_step(False), tooltip="Next match"
        ).pack(side="left", padx=(4, 0))

        FlatButton(
            self.find_bar, "✕", self.close_find, kind="ghost", tooltip="Close (Esc)"
        ).pack(side="left", padx=(4, 0))

        self.find_entry.bind("<KeyRelease>", self.on_find_typed)
        self.find_entry.bind("<Return>", lambda _event: self.on_find_enter(False))
        self.find_entry.bind("<KP_Enter>", lambda _event: self.on_find_enter(False))
        self.find_entry.bind("<Shift-Return>", lambda _event: self.on_find_enter(True))
        self.find_entry.bind("<Escape>", self.on_find_escape)

    def on_find_key(self, _event: tk.Event[tk.Misc]) -> str:
        # "break" stops Tk's own Ctrl+F in the text (move forward one character).
        self.open_find()
        return "break"

    def open_find(self) -> None:
        """Show the find bar and focus it, starting with the selected text if any."""
        if not self.find_bar.winfo_ismapped():
            self.find_bar.pack(
                fill="x", side="bottom", pady=(10, 0), before=self.find_box
            )

        try:
            selected = self.text.get("sel.first", "sel.last")
        except tk.TclError:
            selected = ""

        if selected and "\n" not in selected:
            self.find_entry.set_value(selected)
            self.find_anchor = len(self.text.get("1.0", "sel.first"))
        else:
            self.find_anchor = self.cursor_offset()

        self.find_entry.focus_set()
        self.find_entry.select_range(0, "end")
        self.find_query = self.find_entry.value()
        self.search(self.find_anchor)

    def close_find(self) -> None:
        """Hide the find bar, leaving the current match selected in the text."""
        current = self.current_span()
        self.find_bar.pack_forget()
        self.find_query = ""
        self.find_matches = []
        self.find_current = None

        for tag in FIND_TAGS:
            self.text.tag_remove(tag, "1.0", "end")

        if current is not None:
            self.text.tag_remove("sel", "1.0", "end")
            self.text.tag_add("sel", *current)

        self.text.focus_set()

    def on_find_escape(self, _event: tk.Event[tk.Misc]) -> str:
        # "break" keeps Escape from also closing the whole settings window.
        self.close_find()
        return "break"

    def on_find_typed(self, _event: tk.Event[tk.Misc]) -> None:
        # Only search again when the query changed (not on Enter or arrow keys).
        query = self.find_entry.value()

        if query != self.find_query:
            self.find_query = query
            self.search(self.find_anchor)

    def cursor_offset(self) -> int:
        """The text cursor as a character offset from the start."""
        return len(self.text.get("1.0", "insert"))

    def offset_index(self, offset: int) -> str:
        """Tk text index of a character offset."""
        return f"1.0 + {offset} chars"

    def current_span(self) -> tuple[str, str] | None:
        """Tk indexes of the current match, if any."""
        if self.find_current is None:
            return None

        start, end = self.find_matches[self.find_current]
        return self.offset_index(start), self.offset_index(end)

    def search(self, offset: int, move: bool = True) -> None:
        """Highlight every match and make the first one at or after offset current."""
        self.find_matches = find_matches(self.current_text(), self.find_query)
        self.text.tag_remove("find_match", "1.0", "end")

        for start, end in self.find_matches:
            self.text.tag_add(
                "find_match", self.offset_index(start), self.offset_index(end)
            )

        self.set_current(match_index(self.find_matches, offset), move)

    def on_find_enter(self, backwards: bool) -> str:
        self.find_step(backwards)
        return "break"

    def find_step(self, backwards: bool) -> None:
        """Move to the next (or previous) match, wrapping around the ends."""
        if self.find_query != self.find_entry.value():
            self.find_query = self.find_entry.value()
            self.search(self.find_anchor)

        if self.find_current is None:
            return

        start = self.find_matches[self.find_current][0]
        offset = start if backwards else start + 1
        self.set_current(match_index(self.find_matches, offset, backwards))

        # Typing more of the query continues from the match reached.
        if self.find_current is not None:
            self.find_anchor = self.find_matches[self.find_current][0]

    def set_current(self, index: int | None, move: bool = True) -> None:
        """Mark a match as current, update the count label and, with move,
        put the cursor on it and scroll it into view."""
        self.find_current = index
        self.text.tag_remove("find_current", "1.0", "end")
        span = self.current_span()

        if span is not None:
            self.text.tag_add("find_current", *span)

        if span is not None and move:
            self.text.mark_set("insert", span[0])
            self.text.see(span[0])

        if not self.find_query:
            self.find_count.configure(text="", fg=Colors.text_dim)
        elif index is None:
            self.find_count.configure(text="No matches", fg=Colors.danger)
        else:
            self.find_count.configure(
                text=f"{index + 1} of {len(self.find_matches)}", fg=Colors.text_dim
            )

    def save(self) -> None:
        """Validate and save. On errors keep the window open and explain."""
        try:
            settings = save_settings_text(self.current_text())
        except SettingsError as exc:
            self.set_message(f"Not saved: {exc}", Colors.danger)
            return
        except OSError as exc:
            self.set_message(f"Could not write the file: {exc}", Colors.danger)
            return

        self.original = self.current_text()
        self.close()
        self.on_saved(settings)

    def restore_defaults(self) -> None:
        if ask_confirm(self, confirms.restore_defaults()):
            self.set_text(restore_defaults_text(self.current_text()))

            self.set_message(
                "Defaults restored (your repos were kept). Press Save to apply.",
                Colors.accent,
            )

    def add_repo(self) -> None:
        """Run the wizard and append the new [[repo]] block to the text."""

        try:
            existing = {repo.path for repo in parse_settings(self.current_text()).repos}
        except SettingsError:
            existing = set()

        wizard = RepoWizard(self, existing)
        wizard.show()

        if wizard.result is None:
            return

        name, path = wizard.result
        self.set_text(add_repo_text(self.current_text(), name, path))
        self.text.see("end")

        self.set_message(
            "Repository added at the end. Press Save to apply.", Colors.accent
        )

    def close(self) -> None:
        """Close, asking first if there are unsaved edits."""

        if self.current_text() != self.original and not ask_confirm(
            self, confirms.discard_edits()
        ):
            return

        super().close()
