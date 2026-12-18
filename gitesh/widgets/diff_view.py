"""Body of the diff pane: line number gutter, read-only text and minimap.

DiffView renders a DiffDoc and keeps the gutter, the minimap and the
horizontal scrollbar in sync with the text. It knows nothing about files or
history: the pane decides what to show and where to scroll, and the view
answers questions about lines (top_line(), bottom_line(), view_lines()).
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import font as tkfont
from tkinter import ttk

from gitesh.diff import DiffDoc, DiffLine
from gitesh.diff_layout import (
    build_render_args,
    gutter_label,
    gutter_width,
    longest_line,
    wrapped_line_view,
)
from gitesh.system import CONTEXT_MENU_EVENTS
from gitesh.theme import FONT_MONO, FONT_UI, SYNTAX_COLORS, Colors
from gitesh.widgets.common import copy_to_clipboard
from gitesh.widgets.image_view import ImageView
from gitesh.widgets.markdown_view import MarkdownView
from gitesh.widgets.menus import MenuItem, popup_at_pointer
from gitesh.widgets.minimap import Minimap
from gitesh.widgets.wheel import set_wheel_handler

WHEEL_LINES = 3

# Horizontal padding of the text. Done with tag margins instead of the widget's
# padx, because lmargincolor / rmargincolor let line backgrounds reach the edges.
TEXT_MARGIN = 12

# Must match the text widget's spacing1 + spacing3 (pixels added to every line).
LINE_SPACING = 2

# Lines kept above a change when scrolling to it.
CHANGE_CONTEXT = 6

# Keys that step through changes (-1 = previous, 1 = next) or straight between files.
NAV_KEYS = {"<Up>": -1, "<Down>": 1}
FILE_NAV_KEYS = {"<Left>": -1, "<Right>": 1}

TEXT_TAGS = {
    "ctx": {"lmargincolor": Colors.diff_bg, "rmargincolor": Colors.diff_bg},
    "add": {
        "background": Colors.add_bg,
        "lmargincolor": Colors.add_bg,
        "rmargincolor": Colors.add_bg,
    },
    "del": {
        "background": Colors.del_bg,
        "lmargincolor": Colors.del_bg,
        "rmargincolor": Colors.del_bg,
    },
    "hunk": {
        "background": Colors.hunk_bg,
        "foreground": Colors.hunk_fg,
        "lmargincolor": Colors.hunk_bg,
        "rmargincolor": Colors.hunk_bg,
    },
}

# Brighter background for changed words/tokens inside paired del/add lines.
INLINE_TAGS = {
    "add_word": {"background": Colors.add_word_bg},
    "del_word": {"background": Colors.del_word_bg},
}

# (background, foreground) of each line kind in the gutter canvas.
GUTTER_COLORS = {
    "add": (Colors.add_gutter, Colors.add_fg),
    "del": (Colors.del_gutter, Colors.del_fg),
    "hunk": (Colors.hunk_bg, Colors.hunk_fg),
}


class DiffView(tk.Frame):
    """Gutter + text + minimap + horizontal scrollbar, and a centered notice.

    on_navigate gets -1 / 1 for Up/Down (NAV_KEYS) and on_navigate_file gets
    -1 / 1 for Left/Right (FILE_NAV_KEYS) when pressed in the text or the gutter.
    on_link gets the target of a link clicked in a Markdown preview.
    """

    def __init__(
        self,
        master: tk.Misc,
        on_navigate: Callable[[int], None],
        on_navigate_file: Callable[[int], None],
        on_link: Callable[[str], None],
    ) -> None:
        super().__init__(master, bg=Colors.diff_bg)
        self.on_navigate = on_navigate
        self.on_navigate_file = on_navigate_file

        # Pixel width of the longest line of the document (decides the horizontal scrollbar).
        self.longest_chars = 0
        self.doc_width = 0

        self.wrap = False
        self.lines: list[DiffLine] = []
        self.digits = 1
        self.gutter_px = 0
        self.sync_job: str | None = None
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        # Drawn from the text's visible display lines (dlineinfo), so wrapped lines stay aligned.
        self.gutter = tk.Canvas(
            self,
            width=0,
            bg=Colors.gutter_bg,
            bd=0,
            highlightthickness=0,
            takefocus=0,
        )

        self.gutter.grid(row=0, column=0, sticky="ns")

        self.text = tk.Text(
            self,
            font=FONT_MONO,
            wrap="none",
            bd=0,
            highlightthickness=0,
            spacing1=1,
            spacing3=1,
            takefocus=0,
            bg=Colors.diff_bg,
            fg=Colors.text,
            padx=0,
            insertwidth=0,
            selectbackground=Colors.select,
            selectforeground=Colors.text_bright,
            inactiveselectbackground=Colors.select,
            state="disabled",
        )

        self.text.grid(row=0, column=1, sticky="nsew")

        self.minimap = Minimap(
            self,
            on_scroll_to=self.scroll_to_fraction,
            on_wheel=lambda steps: self.text.yview_scroll(steps * WHEEL_LINES, "units"),
        )

        # Spanning the scrollbar row keeps the minimap's height (and scale) fixed
        # whether the horizontal scrollbar is shown or not.
        self.minimap.grid(row=0, column=2, rowspan=2, sticky="ns")

        self.hscroll = ttk.Scrollbar(
            self,
            orient="horizontal",
            command=self.text.xview,
            style="Thin.Horizontal.TScrollbar",
        )

        self.hscroll.grid(row=1, column=1, sticky="ew")

        self.text.configure(
            yscrollcommand=self.on_text_yscroll, xscrollcommand=self.on_text_xscroll
        )

        for kind, options in TEXT_TAGS.items():
            self.text.tag_configure(
                kind,
                {
                    "lmargin1": TEXT_MARGIN,
                    "lmargin2": TEXT_MARGIN,
                    "rmargin": TEXT_MARGIN,
                    **options,
                },
            )

        # Configured after TEXT_TAGS so their brighter background overrides add/del.
        for kind, options in INLINE_TAGS.items():
            self.text.tag_configure(kind, options)

        # Syntax tags only set the text color, so the line kind's background shows through.
        for token, color in SYNTAX_COLORS.items():
            self.text.tag_configure(f"syn_{token}", foreground=color)

        self.text.tag_raise("sel")

        # Wheel over the gutter scrolls the text.
        set_wheel_handler(
            self.gutter,
            lambda steps: self.text.yview_scroll(steps * WHEEL_LINES, "units"),
        )

        # Resizes can change where wrapped lines break, so re-align the gutter and overlays.
        self.text.bind("<Configure>", lambda _event: self.schedule_sync())
        self.gutter.bind("<Configure>", lambda _event: self.schedule_sync())

        # Replace the Text class bindings, which would move the hidden cursor and scroll.
        for widget in (self.text, self.gutter):
            for key, step in NAV_KEYS.items():
                widget.bind(key, self.make_arrow_handler(self.on_navigate, step))

            for key, step in FILE_NAV_KEYS.items():
                widget.bind(key, self.make_arrow_handler(self.on_navigate_file, step))

        for event in CONTEXT_MENU_EVENTS:
            self.text.bind(event, self.show_context_menu)

        # Ctrl+C: the Text class copy has the same clipboard manager problem as a plain
        # clipboard_append (see copy_to_clipboard), so use the menu's copy instead.
        self.text.bind("<<Copy>>", self.on_copy_key)

        self.notice = tk.Label(
            self,
            text="",
            bg=Colors.diff_bg,
            fg=Colors.text_dim,
            font=FONT_UI,
            justify="center",
        )

        # Covers the whole view when the document is an image file.
        self.image_view = ImageView(self)

        # Covers the whole view when the document is a Markdown preview.
        self.markdown_view = MarkdownView(
            self,
            on_link=on_link,
            on_navigate=on_navigate,
            on_navigate_file=on_navigate_file,
            nav_keys=NAV_KEYS,
            file_nav_keys=FILE_NAV_KEYS,
        )

        self.update_tabs()

    def update_tabs(self) -> None:
        """Tab stops every 4 characters, gutter width and doc width for the mono font."""
        font = tkfont.nametofont(FONT_MONO)
        self.text.configure(tabs=(font.measure("    "),))
        self.update_gutter_width()
        self.update_doc_width()
        self.schedule_sync()

    def update_gutter_width(self) -> None:
        """Size the gutter canvas to fit the current line-number digits in the mono font."""
        char_width = tkfont.nametofont(FONT_MONO).measure("0")
        self.gutter_px = gutter_width(self.digits) * char_width
        self.gutter.configure(width=self.gutter_px)

    def update_doc_width(self) -> None:
        """Pixel width of the longest line in the current mono font (0 when empty)."""
        if self.longest_chars <= 0:
            self.doc_width = 0
            return

        char_width = tkfont.nametofont(FONT_MONO).measure("0")
        self.doc_width = TEXT_MARGIN * 2 + self.longest_chars * char_width

    def set_wrap(self, wrap: bool) -> None:
        """Toggle soft wrapping of long lines, keeping the top visible line in view."""
        if wrap == self.wrap:
            return

        top = self.top_line() if self.lines else 0
        self.wrap = wrap
        self.text.configure(wrap="word" if wrap else "none")

        if self.lines:
            self.text.yview(f"{top + 1}.0")

        self.text.xview_moveto(0.0)
        self.update_hscroll(*self.text.xview())
        self.schedule_sync()

    def make_arrow_handler(
        self, callback: Callable[[int], None], step: int
    ) -> Callable[[tk.Event[tk.Misc]], str]:
        """Key handler for the text and gutter: run callback and stop the Text class bindings."""

        def handler(_event: tk.Event[tk.Misc]) -> str:
            callback(step)
            return "break"

        return handler

    def selected_text(self) -> str:
        """The text selected with the mouse, or an empty string."""
        try:
            return self.text.get("sel.first", "sel.last")
        except tk.TclError:
            return ""

    def copy_selection(self) -> None:
        """Put the selected text on the clipboard."""
        selected = self.selected_text()

        if selected:
            copy_to_clipboard(self, selected)

    def on_copy_key(self, _event: tk.Event[tk.Misc]) -> str:
        """Copy shortcut of the text: copy the selection, skipping the Text class copy."""
        self.copy_selection()
        return "break"

    def select_all(self) -> None:
        self.text.tag_add("sel", "1.0", "end-1c")

    def show_context_menu(self, event: tk.Event[tk.Misc]) -> str:
        """Right-click menu of the text: Copy (the selection) and Select all."""
        has_text = self.line_count() > 0

        items = [
            MenuItem(
                "Copy", command=self.copy_selection, enabled=bool(self.selected_text())
            ),
            MenuItem("Select all", command=self.select_all, enabled=has_text),
        ]

        popup_at_pointer(self.text, items, event)

        # "break" keeps Control+click (macOS) from also starting a selection.
        return "break"

    # ----- Content -----

    def render(self, doc: DiffDoc) -> None:
        """Fill the gutter, the text and the minimap with a document (or show its notice)."""
        self.clear()

        if doc.notice:
            self.show_notice(doc.notice)
            return

        self.hide_notice()

        if doc.images:
            self.image_view.place(x=0, y=0, relwidth=1, relheight=1)
            self.image_view.show(doc.images)
            return

        if doc.markdown is not None:
            self.markdown_view.place(x=0, y=0, relwidth=1, relheight=1)
            self.markdown_view.show(doc.markdown)
            return

        args = build_render_args(doc.lines)
        self.lines = doc.lines
        self.digits = args.digits
        self.update_gutter_width()
        self.text.configure(state="normal")

        # The leading empty piece only gives the call a plain str first argument.
        if args.text:
            self.text.insert("end", "", (), *args.text)

        self.text.configure(state="disabled")
        self.longest_chars = longest_line(doc.lines)
        self.update_doc_width()

        self.minimap.set_lines(
            [line.kind for line in doc.lines], [line.text for line in doc.lines]
        )

        self.schedule_sync()

    def clear(self) -> None:
        """Empty the gutter, the text and the minimap."""
        self.longest_chars = 0
        self.doc_width = 0
        self.lines = []
        self.cancel_sync()
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self.gutter.delete("all")
        self.hscroll.grid_remove()
        self.minimap.set_lines([], [])
        self.image_view.clear()
        self.image_view.place_forget()
        self.markdown_view.clear()
        self.markdown_view.place_forget()

    def schedule_sync(self) -> None:
        """Defer redrawing the gutter and overlays until Tk finishes laying out wrapped lines."""
        if self.sync_job is None:
            self.sync_job = self.after_idle(self.sync_overlays)

    def cancel_sync(self) -> None:
        if self.sync_job is not None:
            self.after_cancel(self.sync_job)
            self.sync_job = None

    def sync_overlays(self) -> None:
        """Refresh the gutter, minimap viewport and horizontal scrollbar after layout changes."""
        self.sync_job = None
        self.redraw_gutter()
        self.update_hscroll(*self.text.xview())

        if self.lines:
            first, last = self.text.yview()
            self.minimap.set_view(*self.line_view(first, last))

    def redraw_gutter(self) -> None:
        """Draw gutter backgrounds and line numbers for the currently visible lines."""
        self.gutter.delete("all")

        if not self.lines:
            return

        top_info = self.text.dlineinfo("@0,0")

        if top_info is None:
            return

        ascent = tkfont.nametofont(FONT_MONO).metrics("ascent")
        width = max(self.gutter.winfo_width(), self.gutter_px)
        height = self.gutter.winfo_height()
        first_index = max(self.top_line(), 0)
        last_index = min(self.bottom_line(), len(self.lines) - 1)

        for index in range(first_index, last_index + 1):
            line = self.lines[index]
            line_no = index + 1
            first_info = self.text.dlineinfo(f"{line_no}.0")

            # Only the first visible line can start above the viewport; a later None is off-screen below.
            if first_info is None and index > first_index:
                break

            last_info = self.text.dlineinfo(f"{line_no}.end")
            y_top = first_info[1] if first_info is not None else top_info[1]
            y_bottom = last_info[1] + last_info[3] if last_info is not None else height
            bg, fg = GUTTER_COLORS.get(line.kind, ("", Colors.text_faint))

            if bg:
                self.gutter.create_rectangle(
                    0, y_top, width, y_bottom, fill=bg, outline=""
                )

            # Skip the label when the start of a wrapped line is scrolled above the view.
            if first_info is not None:
                text_y = first_info[1] + first_info[4] - ascent

                self.gutter.create_text(
                    0,
                    text_y,
                    text=gutter_label(line, self.digits),
                    anchor="nw",
                    font=FONT_MONO,
                    fill=fg,
                )

            if last_info is None:
                break

    def show_notice(self, message: str) -> None:
        self.notice.configure(text=message)
        self.notice.place(relx=0.5, rely=0.4, anchor="center")
        self.notice.lift()

    def hide_notice(self) -> None:
        self.notice.place_forget()

    # ----- Line queries and scrolling -----

    def line_height(self) -> int:
        return tkfont.nametofont(FONT_MONO).metrics("linespace") + LINE_SPACING

    def view_lines(self) -> int:
        """How many lines fit in the view (at least 1)."""
        return max(self.text.winfo_height() // self.line_height(), 1)

    def top_line(self) -> int:
        """Index (0-based) of the first visible line."""
        return int(self.text.index("@0,0").split(".")[0]) - 1

    def bottom_line(self) -> int:
        """Index (0-based) of the last visible line."""
        return int(self.text.index(f"@0,{self.text.winfo_height()}").split(".")[0]) - 1

    def line_count(self) -> int:
        """Lines in the text (every inserted line ends with a newline)."""
        return int(self.text.index("end-1c").split(".")[0]) - 1

    def scroll_to_line(self, index: int) -> None:
        """Put a line (0-based) near the top with CHANGE_CONTEXT lines above it, at the left edge.

        Near the end Tk can't put the line at the top: read top_line() afterwards
        to know where it really went (the view is updated before returning).
        """
        self.text.yview(f"{max(index - CHANGE_CONTEXT, 0) + 1}.0")
        self.text.xview_moveto(0.0)
        self.text.update_idletasks()

    def scroll_to_index(self, index: int | None) -> None:
        """Scroll to a line (0-based) with CHANGE_CONTEXT lines above it, or the top if None."""
        if index:
            self.text.yview(f"{max(index - CHANGE_CONTEXT, 0) + 1}.0")
        else:
            self.text.yview_moveto(0.0)

        self.text.xview_moveto(0.0)

    def get_view(self) -> tuple[float, float]:
        """Vertical and horizontal scroll fractions, to restore with set_view().

        For a Markdown preview, its vertical fraction (it doesn't scroll sideways).
        """
        if self.markdown_view.winfo_manager():
            return self.markdown_view.get_view(), 0.0

        return self.text.yview()[0], self.text.xview()[0]

    def set_view(self, view: tuple[float, float]) -> None:
        if self.markdown_view.winfo_manager():
            self.markdown_view.set_view(view[0])
            return

        self.text.yview_moveto(view[0])
        self.text.xview_moveto(view[1])

    def on_text_yscroll(self, first: float | str, last: float | str) -> None:
        self.redraw_gutter()
        self.minimap.set_view(*self.line_view(float(first), float(last)))

    def line_view(self, first: float, last: float) -> tuple[float, float]:
        """The visible region as fractions of the line count, for the minimap.

        Tk's own yview fractions are pixel estimates that it keeps refining in the
        background on large files, so the minimap rectangle would drift and change
        size while nothing scrolls. This uses the top line's real index and a fixed
        span (viewport height / line height), which only change on a real scroll;
        when wrapping is on, the visible logical line range is used instead.
        """
        total = self.line_count()

        if total <= 0:
            return first, last

        if self.wrap:
            return wrapped_line_view(self.top_line(), self.bottom_line(), total)

        line_height = self.line_height()
        top_line = self.top_line() + 1
        info = self.text.dlineinfo(f"{top_line}.0")

        # Part of the top line hidden above the viewport (after a pixel-precise scroll).
        hidden = min(max(-info[1] / line_height, 0.0), 1.0) if info else 0.0

        span = min(self.text.winfo_height() / line_height / total, 1.0)
        start = min((top_line - 1 + hidden) / total, 1.0 - span)
        return start, start + span

    def scroll_to_fraction(self, fraction: float) -> None:
        """Minimap jump: put the line at that fraction of the document at the top.

        1.0 means the very end (the last line at the bottom of the view).
        """

        total = self.line_count()

        if total <= 0 or fraction >= 1.0:
            self.text.yview_moveto(fraction)
            return

        line = min(int(fraction * total), total - 1) + 1
        self.text.yview(f"{line}.0")

    def on_text_xscroll(self, first: float | str, last: float | str) -> None:
        self.update_hscroll(float(first), float(last))

    def update_hscroll(self, first: float, last: float) -> None:
        """Update the horizontal scrollbar, hidden while line wrapping is on.

        When wrapping is off, show it whenever any line of the document is too wide:
        Tk only measures the lines on screen, so its fractions alone would toggle
        the scrollbar while scrolling past long lines, changing the text's height.
        """
        self.hscroll.set(first, last)

        if not self.wrap and (
            first > 0.0 or last < 1.0 or self.doc_width > self.text.winfo_width()
        ):
            self.hscroll.grid()
        else:
            self.hscroll.grid_remove()
