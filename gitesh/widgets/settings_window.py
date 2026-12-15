"""Settings window with two tabs: Settings (the user's TOML file, edited as text, with
Save / Restore defaults) and Reference (every setting with its comments, read only,
with Copy to settings)."""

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
    insert_settings_text,
    parse_settings,
    read_settings_text,
    restore_defaults_text,
    save_settings_text,
    top_level_keys,
)
from gitesh.removed_repos import RemovedRepos
from gitesh.theme import (
    FONT_MONO,
    FONT_UI,
    FONT_UI_BOLD,
    FONT_UI_SMALL,
    Colors,
)
from gitesh.widgets.common import FlatButton
from gitesh.widgets.dialogs import Modal, ask_confirm
from gitesh.widgets.find_bar import FindBar
from gitesh.widgets.repo_wizard import RepoWizard

KEY_RE = re.compile(r"^\s*([A-Za-z0-9_\-]+)\s*=")

# The two tabs of the window.
EDIT = "edit"
REFERENCE = "reference"

# Footer hints of each tab.
EDIT_HINT = (
    "Only the settings you change go here, above the [[repo]] blocks. "
    "Find the rest in Reference. Lines starting with # are comments."
)

REFERENCE_HINT = (
    "Every setting with its default value (read only). Select lines and press "
    "Copy to settings, or copy them with Ctrl+C."
)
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

    The Reference tab shows DEFAULT_SETTINGS_TEXT (every setting with its
    comments) read only. Switching tabs (or Ctrl+Tab) keeps the unsaved edits.
    """

    def __init__(
        self,
        parent: tk.Misc,
        on_saved: Callable[[Settings], None] | None = None,
        removed: RemovedRepos | None = None,
    ) -> None:
        super().__init__(parent, "Gitesh settings", resizable=True)
        self.on_saved = on_saved
        self.removed = removed
        self.highlight_job: str | None = None
        self.mode = EDIT

        # Last footer message of each tab, so switching back shows it again (a save error).
        self.messages = {EDIT: (EDIT_HINT, Colors.text_dim)}
        self.messages[REFERENCE] = (REFERENCE_HINT, Colors.text_dim)

        try:
            self.original = read_settings_text()
        except OSError as exc:
            self.original = f"# Could not read {SETTINGS_PATH}: {exc}\n"

        tk.Frame(self, bg=Colors.accent, height=3).pack(fill="x", side="top")
        header = tk.Frame(self, bg=Colors.panel, padx=20, pady=14)
        header.pack(fill="x")
        self.build_tabs(header)

        self.path_label = tk.Label(
            header,
            text="",
            font=FONT_UI_SMALL,
            fg=Colors.text_faint,
            bg=Colors.panel,
        )

        self.path_label.pack(side="left", padx=(14, 0))
        footer = tk.Frame(self, bg=Colors.panel, padx=20, pady=14)
        footer.pack(fill="x", side="bottom")

        self.message_label = tk.Label(
            footer,
            text="",
            font=FONT_UI,
            fg=Colors.text_dim,
            bg=Colors.panel,
            anchor="w",
            justify="left",
            wraplength=760,
        )

        self.message_label.pack(fill="x", pady=(0, 12))
        self.edit_buttons = tk.Frame(footer, bg=Colors.panel)
        self.reference_buttons = tk.Frame(footer, bg=Colors.panel)
        self.build_edit_buttons(self.edit_buttons)
        self.build_reference_buttons(self.reference_buttons)
        self.edit_box, self.text, self.find_bar = self.build_pane("insert")

        self.reference_box, self.reference_text, self.reference_find = self.build_pane(
            "@0,0"
        )

        self.text.insert("1.0", self.original)
        self.text.edit_reset()
        highlight_toml(self.text)
        self.text.bind("<<Modified>>", self.on_modified)
        self.reference_text.insert("1.0", DEFAULT_SETTINGS_TEXT)
        highlight_toml(self.reference_text)

        # Read only, but selecting, copying and Find still work.
        self.reference_text.configure(state="disabled")

        self.bind("<Control-f>", self.on_find_key)
        self.bind("<Control-s>", self.on_save_key)
        self.bind("<Control-S>", self.on_save_key)
        self.bind("<F3>", lambda _event: self.current_find().find_again(False))
        self.bind("<Shift-F3>", lambda _event: self.current_find().find_again(True))
        self.bind_switch_keys(self)

        for text in (self.text, self.reference_text):
            text.bind("<Control-f>", self.on_find_key)
            self.bind_switch_keys(text)

        self.show_mode()

    def bind_switch_keys(self, widget: tk.Misc) -> None:
        """Ctrl+Tab and Ctrl+Shift+Tab switch tabs (only two, so both directions toggle)."""
        widget.bind("<Control-Tab>", self.on_switch_key)
        widget.bind("<Control-Shift-Tab>", self.on_switch_key)

        # X11 sends Shift+Tab as ISO_Left_Tab. Other systems may not know the name.
        try:
            widget.bind("<Control-ISO_Left_Tab>", self.on_switch_key)
        except tk.TclError:
            pass

    def build_tabs(self, header: tk.Frame) -> None:
        """The Settings | Reference switch, styled like the diff view's mode buttons."""
        tabs = tk.Frame(header, bg=Colors.panel)
        tabs.pack(side="left")

        self.edit_tab = FlatButton(
            tabs,
            "Settings",
            lambda: self.set_mode(EDIT),
            kind="segment",
            font=FONT_UI_BOLD,
            padx=14,
            pady=5,
            tooltip="Your settings file (Ctrl+Tab switches)",
        )

        self.edit_tab.pack(side="left")

        self.reference_tab = FlatButton(
            tabs,
            "Reference",
            lambda: self.set_mode(REFERENCE),
            kind="segment",
            font=FONT_UI_BOLD,
            padx=14,
            pady=5,
            tooltip="Every setting with its comments and default value (Ctrl+Tab switches)",
        )

        self.reference_tab.pack(side="left", padx=(1, 0))

    def build_edit_buttons(self, buttons: tk.Frame) -> None:
        """Footer buttons of the Settings tab."""
        FlatButton(
            buttons,
            "Save",
            self.save,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=20,
            pady=6,
            tooltip="Check and save the settings (Ctrl+S)",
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
            tooltip="Clear every setting (back to their defaults), keeping the [[repo]] entries",
        ).pack(side="left", padx=(8, 0))

        self.build_find_button(buttons)

    def build_reference_buttons(self, buttons: tk.Frame) -> None:
        """Footer buttons of the Reference tab."""
        FlatButton(
            buttons,
            "Copy to settings",
            self.copy_to_settings,
            kind="accent",
            font=FONT_UI_BOLD,
            padx=20,
            pady=6,
            tooltip="Add the selected lines to your settings, above the [[repo]] blocks",
        ).pack(side="right")

        self.build_find_button(buttons, first=True)

    def build_find_button(self, buttons: tk.Frame, first: bool = False) -> None:
        FlatButton(
            buttons,
            "Find…",
            lambda: self.current_find().open(),
            padx=14,
            pady=6,
            tooltip="Find text in the settings (Ctrl+F)",
        ).pack(side="left", padx=(0 if first else 8, 0))

    def build_pane(self, start_index: str) -> tuple[tk.Frame, tk.Text, FindBar]:
        """A tab's text box with its scrollbar, and its find bar. Packed by show_mode()."""
        box = tk.Frame(self, bg=Colors.border)

        text = tk.Text(
            box,
            font=FONT_MONO,
            bg=Colors.bg,
            fg=Colors.text,
            insertbackground=Colors.text_bright,
            selectbackground=Colors.select,
            selectforeground=Colors.text_bright,
            # Keeps the selection visible while the focus is on a button (Copy to settings).
            inactiveselectbackground=Colors.select,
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
            command=text.yview,
            style="Thin.Vertical.TScrollbar",
        )

        # The scrollbar is packed first so it keeps its place when the window is narrow.
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True, padx=1, pady=1)

        for tag, color in TOML_TAGS.items():
            text.tag_configure(tag, foreground=color)

        # Between the text and the footer, hidden until Ctrl+F.
        find_bar = FindBar(
            self,
            text,
            placeholder="Find in settings",
            pack_options={
                "fill": "x",
                "side": "bottom",
                "pady": (10, 0),
                "before": box,
            },
            padx=20,
            start_index=start_index,
        )

        return box, text, find_bar

    def show_settings(self) -> None:
        """Open the window and block until it's closed."""
        self.show(width=860, height=720)

    def set_mode(self, mode: str) -> None:
        """Switch between the Settings and Reference tabs, keeping the edits."""
        if mode == self.mode:
            return

        self.current_find().close(focus=False)
        self.mode = mode
        self.show_mode()

    def show_mode(self) -> None:
        """Show the current tab's text, buttons, header and footer message."""
        editing = self.mode == EDIT
        self.edit_tab.set_kind("segment_on" if editing else "segment")
        self.reference_tab.set_kind("segment" if editing else "segment_on")
        self.path_label.configure(text=str(SETTINGS_PATH) if editing else "Read only")
        shown, hidden = (self.edit_box, self.reference_box)

        if not editing:
            shown, hidden = hidden, shown

        hidden.pack_forget()
        shown.pack(fill="both", expand=True, padx=20)
        buttons = self.edit_buttons if editing else self.reference_buttons
        other = self.reference_buttons if editing else self.edit_buttons
        other.pack_forget()
        buttons.pack(fill="x")
        message, color = self.messages[self.mode]
        self.message_label.configure(text=message, fg=color)
        self.after_idle(self.current_text_widget().focus_set)

    def current_text_widget(self) -> tk.Text:
        return self.text if self.mode == EDIT else self.reference_text

    def current_find(self) -> FindBar:
        return self.find_bar if self.mode == EDIT else self.reference_find

    def current_text(self) -> str:
        """The settings being edited (whichever tab shows)."""
        return self.text.get("1.0", "end-1c")

    def set_text(self, text: str) -> None:
        """Replace the settings text as one undo step (Copy, Restore defaults, Add repo).

        With Tk's automatic separators, the delete and the insert would be two
        steps, and the first Ctrl+Z would leave an empty editor.
        """
        self.text.configure(autoseparators=False)
        self.text.edit_separator()
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.edit_separator()
        self.text.configure(autoseparators=True)
        highlight_toml(self.text)

    def set_message(
        self, message: str, color: str = Colors.text_dim, mode: str = EDIT
    ) -> None:
        """Set a tab's footer message (shown right away if that tab is open)."""
        self.messages[mode] = (message, color)

        if mode == self.mode:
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
        self.current_find().open()
        return "break"

    def on_save_key(self, _event: tk.Event[tk.Misc]) -> str:
        # Works from either tab (and the find bar): a failed save comes back to Settings.
        self.save()
        return "break"

    def on_switch_key(self, _event: tk.Event[tk.Misc]) -> str:
        # "break" stops Tk's own Ctrl+Tab (focus traversal) as well.
        self.set_mode(REFERENCE if self.mode == EDIT else EDIT)
        return "break"

    def selected_reference_lines(self) -> str | None:
        """The reference lines touched by the selection (whole lines), or None."""
        text = self.reference_text

        if not text.tag_ranges("sel"):
            return None

        start = text.index("sel.first linestart")
        end = text.index("sel.last")

        # A selection ending at the start of a line (whole lines dragged) doesn't include it.
        if end.endswith(".0") and end != start:
            end = text.index(f"{end} -1c")

        snippet = text.get(start, f"{end} lineend")
        return snippet if snippet.strip() else None

    def copy_to_settings(self) -> None:
        """Add the selected reference lines to the settings, then show them there."""
        snippet = self.selected_reference_lines()

        if snippet is None:
            self.set_message(
                "Select the lines to copy first (the comments too, if you want them).",
                Colors.warning,
                REFERENCE,
            )

            return

        current = self.current_text()

        # A key set twice is a TOML error on Save: show the line already there instead.
        repeated = sorted(top_level_keys(snippet) & top_level_keys(current))

        if repeated:
            self.set_mode(EDIT)
            self.reveal_key(repeated[0])
            names = ", ".join(f'"{key}"' for key in repeated)
            verb = "is" if len(repeated) == 1 else "are"

            self.set_message(
                f"{names} {verb} already in your settings: change the value here.",
                Colors.warning,
            )

            return

        text, line = insert_settings_text(current, snippet)
        self.set_text(text)
        self.reference_text.tag_remove("sel", "1.0", "end")
        self.set_message(REFERENCE_HINT, mode=REFERENCE)
        self.set_mode(EDIT)
        last = line + snippet.strip("\n").count("\n")
        self.text.tag_add("sel", f"{line}.0", f"{last}.end")
        self.text.mark_set("insert", f"{last}.end")
        self.text.see(f"{last}.end")
        self.text.see(f"{line}.0")

        self.set_message(
            "Copied. Change the values and press Save (Ctrl+Z undoes it).",
            Colors.accent,
        )

    def reveal_key(self, key: str) -> None:
        """Select the line that sets key in the settings text and scroll to it."""
        pattern = rf"^\s*{re.escape(key)}\s*="
        start = self.text.search(pattern, "1.0", "end", regexp=True)

        if not start:
            return

        self.text.tag_remove("sel", "1.0", "end")
        self.text.tag_add("sel", start, f"{start} lineend")
        self.text.mark_set("insert", f"{start} lineend")
        self.text.see(start)

    def save(self) -> None:
        """Validate and save. On errors keep the window open and explain."""
        try:
            settings = save_settings_text(self.current_text())
        except SettingsError as exc:
            self.set_mode(EDIT)
            self.set_message(f"Not saved: {exc}", Colors.danger)
            return
        except OSError as exc:
            self.set_mode(EDIT)
            self.set_message(f"Could not write the file: {exc}", Colors.danger)
            return

        self.original = self.current_text()
        self.close()

        if self.on_saved is not None:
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
            existing = [repo.path for repo in parse_settings(self.current_text()).repos]
        except SettingsError:
            existing = []

        wizard = RepoWizard(self, existing, self.removed)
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
