"""Colors, fonts and ttk styles. Everything visual that is shared lives here."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any


class Colors:
    """The dark palette used across the whole interface."""

    # Surfaces
    bg = "#121418"
    panel = "#16191e"
    card = "#1c1f26"
    card_hover = "#22262e"
    toolbar = "#181b21"
    input = "#121418"
    border = "#2a2e37"
    sash = "#1f232a"
    pill = "#2a2f3a"
    menu_bg = "#1e2129"
    menu_border = "#454c5c"
    toast_bg = "#20242c"

    # Text
    text = "#c9ced8"
    text_bright = "#eef1f6"
    text_dim = "#8a92a3"
    text_faint = "#596070"

    # Accent and buttons
    accent = "#7aa2f7"
    accent_hover = "#93b4fa"
    accent_press = "#628be0"
    accent_text = "#0e1015"
    title_hover = "#ff9e64"
    button = "#272b35"
    button_hover = "#323844"
    button_press = "#3b4250"
    select = "#263150"
    danger = "#f7768e"
    danger_hover = "#ff8fa3"
    danger_press = "#e0607a"
    danger_soft_bg = "#3a2027"
    success = "#9ece6a"
    warning = "#e0af68"

    # File status letters
    modified = "#e0af68"
    added = "#9ece6a"
    deleted = "#f7768e"
    renamed = "#bb9af7"
    untracked = "#73daca"
    conflict = "#ff9e64"

    # Diff view
    diff_bg = "#121418"
    gutter_bg = "#15181d"
    add_bg = "#1b2f23"
    add_word_bg = "#2b5239"
    add_gutter = "#21392a"
    add_fg = "#9ece6a"
    del_bg = "#371e25"
    del_word_bg = "#5b2b37"
    del_gutter = "#43232c"
    del_fg = "#f7768e"
    hunk_bg = "#1a2131"
    hunk_fg = "#7aa2f7"

    # Checkerboard behind transparent images
    checker_light = "#2c3039"
    checker_dark = "#1f232a"

    # Syntax highlighting in the diff view (see syntax.TOKEN_KINDS)
    syn_keyword = "#bb9af7"
    syn_constant = "#ff9e64"
    syn_type = "#2ac3de"
    syn_function = "#7aa2f7"
    syn_string = "#9ece6a"
    syn_number = "#ff9e64"
    syn_comment = "#6b7489"

    # Minimap
    minimap_bg = "#14161b"
    minimap_view = "#232833"
    minimap_view_outline = "#3a4150"
    minimap_text = "#363c48"
    minimap_add = "#9ece6a"
    minimap_add_bg = "#284a33"
    minimap_add_text = "#5f8f4e"
    minimap_del = "#f7768e"
    minimap_del_bg = "#552a35"
    minimap_del_text = "#9d4b5c"
    minimap_hunk = "#3d5a99"

    # Scrollbars
    scroll_thumb = "#2c313b"
    scroll_thumb_hover = "#3c4351"

    # Settings editor (TOML highlighting)
    toml_comment = "#5f6778"
    toml_header = "#bb9af7"
    toml_key = "#7aa2f7"
    toml_string = "#9ece6a"
    toml_value = "#ff9e64"

    # Settings editor find bar (match backgrounds)
    find_match = "#3a3424"
    find_current = "#6b5626"

    # Markdown preview: code backgrounds, quotes and horizontal rules
    md_code_bg = "#1b1f27"
    md_quote = "#9aa3b5"
    md_rule = "#2a2e37"


# Color and human label for each file status letter (see git.status_letter).
STATUS_COLORS = {
    "M": Colors.modified,
    "A": Colors.added,
    "D": Colors.deleted,
    "R": Colors.renamed,
    "U": Colors.untracked,
    "C": Colors.conflict,
}

STATUS_LABELS = {
    "M": "Modified",
    "A": "Added",
    "D": "Deleted",
    "R": "Renamed",
    "U": "Untracked",
    "C": "Conflict",
}

# Text color of each syntax token kind (see syntax.TOKEN_KINDS).
SYNTAX_COLORS = {
    "keyword": Colors.syn_keyword,
    "constant": Colors.syn_constant,
    "type": Colors.syn_type,
    "function": Colors.syn_function,
    "string": Colors.syn_string,
    "number": Colors.syn_number,
    "comment": Colors.syn_comment,
}

# Named Tk fonts. Widgets reference them by name, so reconfiguring the
# font (e.g. after a settings change) updates every widget at once.
FONT_UI = "GiteshUi"
FONT_UI_BOLD = "GiteshUiBold"
FONT_UI_SMALL = "GiteshUiSmall"
FONT_UI_SMALL_BOLD = "GiteshUiSmallBold"
FONT_UI_TITLE = "GiteshUiTitle"
FONT_UI_STRIKE = "GiteshUiStrike"
FONT_UI_ITALIC = "GiteshUiItalic"
FONT_UI_BOLD_ITALIC = "GiteshUiBoldItalic"

# Headings of the Markdown preview (h4 to h6 use FONT_UI_BOLD).
FONT_MD_H1 = "GiteshMdH1"
FONT_MD_H2 = "GiteshMdH2"
FONT_MD_H3 = "GiteshMdH3"
FONT_MONO = "GiteshMono"
FONT_MONO_BOLD = "GiteshMonoBold"

# Monospace at the interface size, for short codes inside the UI (like the
# status letters of the file lists) that must not follow the diff font size.
FONT_UI_MONO_BOLD = "GiteshUiMonoBold"

UI_FONT_CANDIDATES = (
    "Inter",
    "Noto Sans",
    "Cantarell",
    "Ubuntu",
    "DejaVu Sans",
    "Liberation Sans",
    "Segoe UI",
    "Helvetica Neue",
)

MONO_FONT_CANDIDATES = (
    "JetBrains Mono",
    "Fira Code",
    "Cascadia Code",
    "Source Code Pro",
    "Noto Sans Mono",
    "DejaVu Sans Mono",
    "Liberation Mono",
    "Consolas",
    "Menlo",
)


def pick_family(root: tk.Misc, preferred: str, candidates: tuple[str, ...]) -> str:
    """Return the preferred family if installed, else the first installed candidate."""
    available = set(tkfont.families(root))

    if preferred and preferred in available:
        return preferred

    for family in candidates:
        if family in available:
            return family

    return "TkDefaultFont"


class Fonts:
    """Creates the named fonts and reconfigures them from the settings."""

    def __init__(self, root: tk.Misc) -> None:
        self.root = root

        names = (
            FONT_UI,
            FONT_UI_BOLD,
            FONT_UI_SMALL,
            FONT_UI_SMALL_BOLD,
            FONT_UI_TITLE,
            FONT_UI_STRIKE,
            FONT_UI_ITALIC,
            FONT_UI_BOLD_ITALIC,
            FONT_MD_H1,
            FONT_MD_H2,
            FONT_MD_H3,
            FONT_MONO,
            FONT_MONO_BOLD,
            FONT_UI_MONO_BOLD,
        )

        self.fonts = {
            name: tkfont.Font(root=root, name=name, exists=False) for name in names
        }

    def apply(
        self, ui_family: str, ui_size: int, mono_family: str, mono_size: int
    ) -> None:
        """Set families and sizes. Empty family names mean automatic."""
        ui = pick_family(self.root, ui_family, UI_FONT_CANDIDATES)
        mono = pick_family(self.root, mono_family, MONO_FONT_CANDIDATES)
        small = max(ui_size - 1, 6)
        self.fonts[FONT_UI].configure(family=ui, size=ui_size)
        self.fonts[FONT_UI_BOLD].configure(family=ui, size=ui_size, weight="bold")
        self.fonts[FONT_UI_SMALL].configure(family=ui, size=small)

        self.fonts[FONT_UI_SMALL_BOLD].configure(
            family=ui, size=max(ui_size - 2, 6), weight="bold"
        )

        self.fonts[FONT_UI_TITLE].configure(family=ui, size=ui_size + 2, weight="bold")
        self.fonts[FONT_UI_STRIKE].configure(family=ui, size=ui_size, overstrike=True)
        self.fonts[FONT_UI_ITALIC].configure(family=ui, size=ui_size, slant="italic")

        self.fonts[FONT_UI_BOLD_ITALIC].configure(
            family=ui, size=ui_size, weight="bold", slant="italic"
        )

        self.fonts[FONT_MD_H1].configure(family=ui, size=ui_size + 8, weight="bold")
        self.fonts[FONT_MD_H2].configure(family=ui, size=ui_size + 5, weight="bold")
        self.fonts[FONT_MD_H3].configure(family=ui, size=ui_size + 2, weight="bold")
        self.fonts[FONT_MONO].configure(family=mono, size=mono_size)
        self.fonts[FONT_MONO_BOLD].configure(family=mono, size=mono_size, weight="bold")

        self.fonts[FONT_UI_MONO_BOLD].configure(
            family=mono, size=ui_size, weight="bold"
        )


def setup_styles(root: tk.Tk) -> None:
    """Apply the dark palette to Tk defaults and configure thin ttk scrollbars."""
    root.tk_setPalette(
        background=Colors.panel,
        foreground=Colors.text,
        activeBackground=Colors.button_hover,
        activeForeground=Colors.text_bright,
        selectBackground=Colors.select,
        selectForeground=Colors.text_bright,
        insertBackground=Colors.text,
        highlightColor=Colors.accent,
        highlightBackground=Colors.border,
        troughColor=Colors.bg,
    )

    # One mouse pointer everywhere. An empty cursor inherits the window's default
    # pointer, replacing Tk's per-class defaults (I-beam on Text/Entry, the old
    # X11 "arrow" on menus). Explicit cursor= arguments would still override this.
    root.option_add("*cursor", "")

    style = ttk.Style(root)
    style.theme_use("clam")

    # Scrollbars without arrows: just a trough and a thumb.
    for orient in ("Vertical", "Horizontal"):
        name = f"Thin.{orient}.TScrollbar"
        thumb = (f"{orient}.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})

        layout: Any = [
            (f"{orient}.Scrollbar.trough", {"sticky": "nswe", "children": [thumb]})
        ]

        style.layout(name, layout)

        style.configure(
            name,
            troughcolor=Colors.panel,
            background=Colors.scroll_thumb,
            bordercolor=Colors.panel,
            lightcolor=Colors.scroll_thumb,
            darkcolor=Colors.scroll_thumb,
            gripcount=0,
            arrowsize=10,
            relief="flat",
        )

        style.map(
            name,
            background=[("active", Colors.scroll_thumb_hover)],
            lightcolor=[("active", Colors.scroll_thumb_hover)],
            darkcolor=[("active", Colors.scroll_thumb_hover)],
        )
