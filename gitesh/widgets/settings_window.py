"""Settings editor: the TOML settings file in a text editor with Save / Restore defaults,
plus a read-only reference mode that shows every available setting."""

from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from gitesh import confirms
from gitesh.config import (
    DEFAULT_SETTINGS_TEXT,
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
from gitesh.widgets.common import FlatButton
from gitesh.widgets.dialogs import Modal, ask_confirm
from gitesh.widgets.find_bar import FindBar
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
    """Edits ~/.config/gitesh/settings.toml as text. Nothing is applied until Save.
    With reference=True it instead shows the default settings text (every setting
    with its comments) read only, with Find and a button back to the editor."""

    def __init__(
        self,
        parent: tk.Misc,
        on_saved: Callable[[Settings], None] | None = None,
        reference: bool = False,
    ) -> None:
        title = "Gitesh settings reference" if reference else "Gitesh settings"
        super().__init__(parent, title, resizable=True)
        self.on_saved = on_saved
        self.highlight_job: str | None = None

        if reference:
            self.original = DEFAULT_SETTINGS_TEXT
        else:
            try:
                self.original = read_settings_text()
            except OSError as exc:
                self.original = f"# Could not read {SETTINGS_PATH}: {exc}\n"

        tk.Frame(self, bg=Colors.accent, height=3).pack(fill="x", side="top")
        header = tk.Frame(self, bg=Colors.panel, padx=20, pady=14)
        header.pack(fill="x")

        tk.Label(
            header,
            text="Settings reference" if reference else "Settings",
            font=FONT_UI_TITLE,
            fg=Colors.text_bright,
            bg=Colors.panel,
        ).pack(side="left")

        tk.Label(
            header,
            text="Read only" if reference else str(SETTINGS_PATH),
            font=FONT_UI_SMALL,
            fg=Colors.text_faint,
            bg=Colors.panel,
        ).pack(side="left", padx=(12, 0), pady=(4, 0))

        footer = tk.Frame(self, bg=Colors.panel, padx=20, pady=14)
        footer.pack(fill="x", side="bottom")

        edit_message = (
            "Edit the text and press Save. Lines starting with # are comments."
        )

        reference_message = (
            "Every available setting with its default value. Copy what you need."
        )

        message = reference_message if reference else edit_message

        self.message_label = tk.Label(
            footer,
            text=message,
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

        if reference:
            self.build_reference_buttons(buttons)
        else:
            self.build_edit_buttons(buttons)

        box = tk.Frame(self, bg=Colors.border)
        box.pack(fill="both", expand=True, padx=20)
        self.build_text(box)

        # Between the text and the footer, hidden until Ctrl+F.
        self.find_bar = FindBar(
            self,
            self.text,
            placeholder="Find in settings",
            pack_options={
                "fill": "x",
                "side": "bottom",
                "pady": (10, 0),
                "before": box,
            },
            padx=20,
        )

        self.text.bind("<Control-f>", self.on_find_key)
        self.bind("<Control-f>", self.on_find_key)
        self.bind("<F3>", lambda _event: self.find_bar.find_again(False))
        self.bind("<Shift-F3>", lambda _event: self.find_bar.find_again(True))
        self.text.insert("1.0", self.original)
        self.text.edit_reset()
        highlight_toml(self.text)

        # The reference can't be edited, but it still allows selecting, copying and Find.
        if reference:
            self.text.configure(state="disabled")
        else:
            self.text.bind("<<Modified>>", self.on_modified)

        self.after_idle(self.text.focus_set)

    def build_edit_buttons(self, buttons: tk.Frame) -> None:
        """Footer buttons of the editor."""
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

        self.build_find_button(buttons)

        FlatButton(
            buttons,
            "Reference",
            self.open_reference,
            padx=14,
            pady=6,
            tooltip="Every available setting with its comments and default value (read only)",
        ).pack(side="left", padx=(8, 0))

    def build_reference_buttons(self, buttons: tk.Frame) -> None:
        """Footer buttons of the read-only reference: only Find and the way back."""
        FlatButton(
            buttons,
            "Back to editing",
            self.close,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=20,
            pady=6,
        ).pack(side="right")

        self.build_find_button(buttons, first=True)

    def build_find_button(self, buttons: tk.Frame, first: bool = False) -> None:
        FlatButton(
            buttons,
            "Find…",
            lambda: self.find_bar.open(),
            padx=14,
            pady=6,
            tooltip="Find text in the settings (Ctrl+F)",
        ).pack(side="left", padx=(0 if first else 8, 0))

    def build_text(self, box: tk.Frame) -> None:
        """The text widget with its scrollbar and highlight colors."""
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
            # A small requested width: the text fills the space left by the
            # scrollbar instead of asking for 80 columns and pushing it out.
            width=1,
        )

        scrollbar = ttk.Scrollbar(
            box,
            orient="vertical",
            command=self.text.yview,
            style="Thin.Vertical.TScrollbar",
        )

        # The scrollbar is packed first so it keeps its place when the window is narrow.
        self.text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True, padx=1, pady=1)

        for tag, color in TOML_TAGS.items():
            self.text.tag_configure(tag, foreground=color)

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
        self.find_bar.refresh()

    def on_find_key(self, _event: tk.Event[tk.Misc]) -> str:
        # "break" stops Tk's own Ctrl+F in the text (move forward one character).
        self.find_bar.open()
        return "break"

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

        if self.on_saved is not None:
            self.on_saved(settings)

    def open_reference(self) -> None:
        """Show the read-only reference over the editor. Closing it comes back
        here with the edits untouched."""
        SettingsWindow(self, reference=True).show_settings()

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
            existing = [repo.path for repo in parse_settings(self.current_text()).repos]
        except SettingsError:
            existing = []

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
