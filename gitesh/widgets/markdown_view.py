"""Markdown previews in the diff pane: a rendered, read-only, word-wrapped text.

The content arrives rendered (gitesh/markdown.py: a MarkdownLayout). This
widget configures the tags, inserts the parts in one call, puts the local
images' pictures in place of their placeholders (fitted to the width, again
after resizes), draws horizontal rules, and reports link clicks (the pane
resolves them). The pane places it over the diff view, like the image previews.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from PIL import Image, ImageTk

from gitesh.images import ImageVersion, fit_size
from gitesh.markdown import MarkdownLayout
from gitesh.system import CONTEXT_MENU_EVENTS
from gitesh.theme import (
    FONT_MD_H1,
    FONT_MD_H2,
    FONT_MD_H3,
    FONT_MONO,
    FONT_MONO_BOLD,
    FONT_UI,
    FONT_UI_BOLD,
    FONT_UI_BOLD_ITALIC,
    FONT_UI_ITALIC,
    FONT_UI_SMALL,
    SYNTAX_COLORS,
    Colors,
)
from gitesh.widgets.common import copy_to_clipboard
from gitesh.widgets.menus import MenuItem, popup_at_pointer
from gitesh.widgets.wheel import set_wheel_handler

# Lines of body text one wheel step scrolls. Scrolled in pixels: Tk's "units"
# are display lines, and a line holding a picture would go by in one step.
WHEEL_LINES = 3

# The text's spacing1 + spacing3 (pixels added to every line).
LINE_SPACING = 4

# Space around the text (pixels).
PAD_X = 28
PAD_Y = 20

# Tallest a picture is shown (pixels); pictures also shrink to the text's width.
MAX_PICTURE_HEIGHT = 640

# Wait this long after the last resize before refitting the pictures.
RESIZE_DELAY_MS = 120

# Tags that only set fonts and colors (see gitesh/markdown.py for where they go).
MARKDOWN_TAGS: dict[str, dict[str, Any]] = {
    "h1": {"font": FONT_MD_H1, "foreground": Colors.text_bright, "spacing1": 6},
    "h2": {"font": FONT_MD_H2, "foreground": Colors.text_bright, "spacing1": 4},
    "h3": {"font": FONT_MD_H3, "foreground": Colors.text_bright, "spacing1": 2},
    "h4": {"font": FONT_UI_BOLD, "foreground": Colors.text_bright},
    "h5": {"font": FONT_UI_BOLD, "foreground": Colors.text_bright},
    "h6": {"font": FONT_UI_BOLD, "foreground": Colors.text_dim},
    "bold": {"font": FONT_UI_BOLD, "foreground": Colors.text_bright},
    "italic": {"font": FONT_UI_ITALIC},
    "bold_italic": {"font": FONT_UI_BOLD_ITALIC, "foreground": Colors.text_bright},
    "code": {"font": FONT_MONO},
    "code_bg": {"background": Colors.md_code_bg},
    "code_block": {"font": FONT_MONO, "background": Colors.md_code_bg},
    # Tables keep their columns aligned: no wrapping, the view scrolls sideways instead.
    "table": {"font": FONT_MONO, "wrap": "none"},
    "table_head": {
        "font": FONT_MONO_BOLD,
        "foreground": Colors.text_bright,
        "wrap": "none",
    },
    "quote": {"foreground": Colors.md_quote},
    "strike": {"overstrike": True},
    "bullet": {"foreground": Colors.text_dim},
    "image": {"foreground": Colors.renamed},
    "center": {"justify": "center"},
    "gap": {"font": FONT_UI_SMALL, "spacing1": 0, "spacing3": 0},
    "hr": {"font": FONT_UI_SMALL},
    # Configured last so links keep their color inside bold or quoted text.
    "link": {"foreground": Colors.accent, "underline": True},
}


class MarkdownView(tk.Frame):
    """A rendered Markdown file. on_link gets the target of a clicked link."""

    def __init__(
        self,
        master: tk.Misc,
        on_link: Callable[[str], None],
        on_navigate: Callable[[int], None],
        on_navigate_file: Callable[[int], None],
        nav_keys: dict[str, int],
        file_nav_keys: dict[str, int],
    ) -> None:
        super().__init__(master, bg=Colors.diff_bg)
        self.on_link = on_link
        self.layout = MarkdownLayout()
        self.rules: list[tk.Frame] = []

        # Embedded pictures by image name (with their width hint), and their Tk images (collected = blank).
        self.pictures: dict[str, tuple[ImageVersion, int | None]] = {}
        self.photos: dict[str, ImageTk.PhotoImage] = {}
        self.picture_width = 0
        self.resize_job: str | None = None
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.text = text = tk.Text(
            self,
            wrap="word",
            font=FONT_UI,
            bg=Colors.diff_bg,
            fg=Colors.text,
            bd=0,
            highlightthickness=0,
            padx=PAD_X,
            pady=PAD_Y,
            spacing1=2,
            spacing3=2,
            insertwidth=0,
            takefocus=0,
            selectbackground=Colors.select,
            selectforeground=Colors.text_bright,
            inactiveselectbackground=Colors.select,
            state="disabled",
        )

        self.scrollbar = ttk.Scrollbar(
            self,
            orient="vertical",
            command=text.yview,
            style="Thin.Vertical.TScrollbar",
        )

        # For wide tables only.
        self.hscroll = ttk.Scrollbar(
            self,
            orient="horizontal",
            command=text.xview,
            style="Thin.Horizontal.TScrollbar",
        )

        text.configure(yscrollcommand=self.on_yscroll, xscrollcommand=self.on_xscroll)
        text.grid(row=0, column=0, sticky="nsew")

        for tag, options in MARKDOWN_TAGS.items():
            text.tag_configure(tag, options)

        for token, color in SYNTAX_COLORS.items():
            text.tag_configure(f"syn_{token}", foreground=color)

        text.tag_raise("sel")
        text.tag_bind("link", "<Enter>", lambda _event: text.configure(cursor="hand2"))
        text.tag_bind("link", "<Leave>", lambda _event: text.configure(cursor=""))
        text.tag_bind("link", "<ButtonRelease-1>", self.on_link_click)

        set_wheel_handler(text, self.on_wheel)

        # The pane's Up/Down and Left/Right, instead of the Text class moving a hidden cursor.
        for keys, callback in (
            (nav_keys, on_navigate),
            (file_nav_keys, on_navigate_file),
        ):
            for key, step in keys.items():
                text.bind(key, self.make_key_handler(callback, step))

        for event in CONTEXT_MENU_EVENTS:
            text.bind(event, self.show_context_menu)

        # Ctrl+C copies with copy_to_clipboard (see DiffView.on_copy_key).
        text.bind("<<Copy>>", self.on_copy_key)

        # Rules and pictures follow the text's width.
        text.bind("<Configure>", self.on_configure, add="+")

    def on_wheel(self, steps: int) -> None:
        """Scroll WHEEL_LINES lines of body text per step, in pixels (smooth past pictures)."""
        line = tkfont.nametofont(FONT_UI).metrics("linespace") + LINE_SPACING
        self.text.yview_scroll(steps * WHEEL_LINES * line, "pixels")

    def make_key_handler(
        self, callback: Callable[[int], None], step: int
    ) -> Callable[[tk.Event[tk.Misc]], str]:
        def handler(_event: tk.Event[tk.Misc]) -> str:
            callback(step)
            return "break"

        return handler

    def on_yscroll(self, first: float | str, last: float | str) -> None:
        """Show the scrollbar only when the content is taller than the view."""
        self.scrollbar.set(first, last)

        if float(first) <= 0.0 and float(last) >= 1.0:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid(row=0, column=1, sticky="ns")

    def on_xscroll(self, first: float | str, last: float | str) -> None:
        """Show the horizontal scrollbar only while a table is wider than the view."""
        self.hscroll.set(first, last)

        if float(first) <= 0.0 and float(last) >= 1.0:
            self.hscroll.grid_remove()
        else:
            self.hscroll.grid(row=1, column=0, sticky="ew")

    def on_configure(self, _event: tk.Event[tk.Misc]) -> None:
        self.fit_rules()

        if self.resize_job is not None:
            self.after_cancel(self.resize_job)

        self.resize_job = self.after(RESIZE_DELAY_MS, self.fit_pictures)

    # ----- Content -----

    def show(self, layout: MarkdownLayout) -> None:
        """Replace the preview with a rendered document, scrolled to the top."""
        self.clear()
        self.layout = layout
        self.configure_margins(layout.depth)
        text = self.text
        text.configure(state="normal")

        # The leading empty piece only gives the call a plain str first argument.
        flat = [item for text_part, tags in layout.parts for item in (text_part, tags)]

        if flat:
            text.insert("end", "", (), *flat)

        self.add_rules()
        self.add_pictures()
        text.configure(state="disabled")
        text.yview_moveto(0.0)
        text.xview_moveto(0.0)

    def clear(self) -> None:
        for rule in self.rules:
            rule.destroy()

        self.rules = []
        self.pictures = {}
        self.photos = {}
        self.picture_width = 0
        self.layout = MarkdownLayout()
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def configure_margins(self, depth: int) -> None:
        """Margin tags for list and quote levels up to depth.

        margin_<d> indents content; hang_<d> puts a list marker in the margin
        before it, with a tab stop on the content margin so the item's text
        lines up with its wrapped lines.
        """
        # Measured on every document: the font size may have changed in the settings.
        font = tkfont.nametofont(FONT_UI)
        step = font.measure("0000")
        marker = font.measure("00. ")

        for level in range(1, depth + 1):
            margin = level * step + marker
            self.text.tag_configure(f"margin_{level}", lmargin1=margin, lmargin2=margin)

            self.text.tag_configure(
                f"hang_{level}",
                lmargin1=margin - marker,
                lmargin2=margin,
                tabs=(margin,),
            )

            # Below the other tags, so code blocks keep their own background.
            self.text.tag_lower(f"margin_{level}")
            self.text.tag_lower(f"hang_{level}")

    def add_rules(self) -> None:
        """Draw a thin line on every "hr" line (a frame embedded in the text)."""
        ranges = self.text.tag_ranges("hr")

        for start in ranges[::2]:
            rule = tk.Frame(self.text, bg=Colors.md_rule, height=2, width=1)
            self.text.window_create(start, window=rule, align="center")
            self.rules.append(rule)

        self.fit_rules()

    def fit_rules(self) -> None:
        width = max(self.text.winfo_width() - PAD_X * 2 - 4, 1)

        for rule in self.rules:
            rule.configure(width=width)

    def add_pictures(self) -> None:
        """Put each decoded picture in place of its "[alt]" placeholder.

        The picture takes over the placeholder's tags (its link, margins and
        centering), so clicking it opens the same target.
        """
        self.picture_width = self.picture_box()

        for index, version in self.layout.pictures.items():
            ranges = self.text.tag_ranges(f"img_{index}")

            if not ranges:
                continue

            start, end = str(ranges[0]), str(ranges[1])
            tags = self.text.tag_names(start)
            width = self.layout.image_widths.get(index)
            photo = self.photo_for(version, width)
            name = self.text.image_create(start, image=photo)
            self.text.delete(f"{start}+1c", f"{end}+1c")

            for tag in tags:
                self.text.tag_add(tag, start)

            self.pictures[name] = (version, width)
            self.photos[name] = photo

    def picture_box(self) -> int:
        """The width pictures fit in (a guess until the text is mapped)."""
        width = self.text.winfo_width()
        return max(width - PAD_X * 2 - 8, 1) if width > 1 else 800

    def photo_for(self, version: ImageVersion, width: int | None) -> ImageTk.PhotoImage:
        """A Tk image of a picture's first frame, shrunk to fit the current width (and its width hint)."""
        image = version.frames[0]
        box = min(self.picture_box(), width or self.picture_box())
        size = fit_size(image.width, image.height, box, MAX_PICTURE_HEIGHT)

        if image.size != size:
            image = image.resize(size, Image.Resampling.LANCZOS)

        return ImageTk.PhotoImage(image)

    def fit_pictures(self) -> None:
        """Refit the pictures when the width changed (after a resize)."""
        self.resize_job = None
        width = self.picture_box()

        if width == self.picture_width:
            return

        self.picture_width = width

        for name, (version, hint) in self.pictures.items():
            photo = self.photo_for(version, hint)
            self.photos[name] = photo
            self.text.image_configure(name, image=photo)

    # ----- Links and positions -----

    def on_link_click(self, event: tk.Event[tk.Misc]) -> None:
        """Open the link under the pointer, unless the click was the end of a selection."""
        if self.selected_text():
            return

        for tag in self.text.tag_names(f"@{event.x},{event.y}"):
            if tag.startswith("link_"):
                index = int(tag.removeprefix("link_"))

                if 0 <= index < len(self.layout.links):
                    self.on_link(self.layout.links[index])

                return

    def scroll_to_anchor(self, slug: str) -> bool:
        """Scroll a heading to the top of the view; False when there's no such heading."""
        anchor = self.layout.anchors.get(slug)

        if anchor is None:
            return False

        ranges = self.text.tag_ranges(f"anchor_{anchor}")

        if not ranges:
            return False

        self.text.yview(ranges[0])
        return True

    def top_line(self) -> int:
        """The preview line at the top of the view."""
        return int(self.text.index("@0,0").split(".")[0])

    def get_view(self) -> float:
        return float(self.text.yview()[0])

    def set_view(self, fraction: float) -> None:
        self.text.yview_moveto(fraction)

    # ----- Copy -----

    def selected_text(self) -> str:
        try:
            return self.text.get("sel.first", "sel.last")
        except tk.TclError:
            return ""

    def copy_selection(self) -> None:
        selected = self.selected_text()

        if selected:
            copy_to_clipboard(self, selected)

    def on_copy_key(self, _event: tk.Event[tk.Misc]) -> str:
        self.copy_selection()
        return "break"

    def show_context_menu(self, event: tk.Event[tk.Misc]) -> str:
        """Right-click menu: Copy (the selection) and Select all."""

        items = [
            MenuItem(
                "Copy", command=self.copy_selection, enabled=bool(self.selected_text())
            ),
            MenuItem(
                "Select all",
                command=lambda: self.text.tag_add("sel", "1.0", "end-1c"),
                enabled=bool(self.layout.parts),
            ),
        ]

        popup_at_pointer(self.text, items, event)
        return "break"
