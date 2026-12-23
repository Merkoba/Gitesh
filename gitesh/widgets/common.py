"""Small reusable widgets: flat buttons, placeholder entries and tooltips."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar

from gitesh.theme import FONT_UI, FONT_UI_SMALL, Colors


@dataclass(frozen=True)
class ButtonStyle:
    """Colors of a FlatButton. An empty bg means "same as the parent"."""

    bg: str
    fg: str
    hover_bg: str
    hover_fg: str
    press_bg: str


BUTTON_STYLES: dict[str, ButtonStyle] = {
    "accent": ButtonStyle(
        Colors.accent,
        Colors.accent_text,
        Colors.accent_hover,
        Colors.accent_text,
        Colors.accent_press,
    ),
    "normal": ButtonStyle(
        Colors.button,
        Colors.text,
        Colors.button_hover,
        Colors.text_bright,
        Colors.button_press,
    ),
    "danger": ButtonStyle(
        Colors.danger,
        Colors.accent_text,
        Colors.danger_hover,
        Colors.accent_text,
        Colors.danger_press,
    ),
    "ghost": ButtonStyle(
        "",
        Colors.text_dim,
        Colors.button_hover,
        Colors.text_bright,
        Colors.button_press,
    ),
    "ghost_danger": ButtonStyle(
        "", Colors.text_faint, Colors.danger_soft_bg, Colors.danger, Colors.button_press
    ),
    "segment": ButtonStyle(
        Colors.button,
        Colors.text_dim,
        Colors.button_hover,
        Colors.text,
        Colors.button_press,
    ),
    "segment_on": ButtonStyle(
        Colors.select,
        Colors.text_bright,
        Colors.select,
        Colors.text_bright,
        Colors.select,
    ),
}


def pointer_inside(widget: tk.Misc) -> bool:
    """True if the mouse pointer is over widget or one of its children."""
    try:
        x, y = widget.winfo_pointerxy()
        under = widget.winfo_containing(x, y)
    except (tk.TclError, KeyError):
        return False

    if under is None:
        return False

    # Compare whole path parts, so ".!frame2" doesn't match ".!frame23".
    name = str(widget)
    return str(under) == name or str(under).startswith(name + ".")


def copy_to_clipboard(widget: tk.Misc, text: str) -> None:
    """Put text on the system clipboard so clipboard managers see every copy.

    Tk claims the CLIPBOARD selection only on the first copy: while it still owns it,
    later copies just swap its internal buffer. Pasting gets the new text, but no
    "owner changed" event fires, so clipboard managers (and the Wayland clipboard
    behind Xwayland) never notice. Giving up ownership first makes Tk claim it again.
    """
    # Only matters on X11; harmless elsewhere, but never let it block the copy.
    try:
        widget.selection_clear(selection="CLIPBOARD")
    except tk.TclError:
        pass

    widget.clipboard_clear()
    widget.clipboard_append(text)


class FlatButton(tk.Label):
    """A flat, themed, mouse-driven button built on a Label.

    The command runs on mouse release (only if the pointer is still over the
    button), like a regular push button.
    """

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command: Callable[[], None] | None = None,
        *,
        kind: str = "normal",
        font: str = FONT_UI,
        padx: int = 10,
        pady: int = 4,
        tooltip: str | None = None,
    ) -> None:
        super().__init__(
            master,
            text=text,
            font=font,
            padx=padx,
            pady=pady,
            bd=0,
            highlightthickness=0,
        )

        self.command = command
        self.kind = kind
        self.enabled = True
        self.hovered = False
        self.pressed = False
        self.bind("<Enter>", self.on_enter)
        self.bind("<Leave>", self.on_leave)
        self.bind("<ButtonPress-1>", self.on_press)
        self.bind("<ButtonRelease-1>", self.on_release)
        self.refresh_colors()

        if tooltip:
            Tooltip(self, tooltip)

    def refresh_colors(self) -> None:
        """Repaint according to kind and the hover/press/enabled state."""
        style = BUTTON_STYLES[self.kind]
        base_bg = style.bg or str(self.master.cget("bg"))

        if not self.enabled:
            disabled_bg = (
                Colors.button if self.kind in ("accent", "danger") else base_bg
            )

            self.configure(bg=disabled_bg, fg=Colors.text_faint)
        elif self.pressed and self.hovered:
            self.configure(bg=style.press_bg, fg=style.hover_fg)
        elif self.hovered:
            self.configure(bg=style.hover_bg, fg=style.hover_fg)
        else:
            self.configure(bg=base_bg, fg=style.fg)

    def set_kind(self, kind: str) -> None:
        """Switch to another style from BUTTON_STYLES."""
        self.kind = kind
        self.refresh_colors()

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable the button."""
        self.enabled = enabled
        self.refresh_colors()

    def set_text(self, text: str) -> None:
        """Change the label, only touching Tk when it actually differs."""
        if str(self.cget("text")) != text:
            self.configure(text=text)

    def on_enter(self, _event: tk.Event[tk.Misc]) -> None:
        self.hovered = True
        self.refresh_colors()

    def on_leave(self, _event: tk.Event[tk.Misc]) -> None:
        self.hovered = False
        self.refresh_colors()

    def on_press(self, _event: tk.Event[tk.Misc]) -> None:
        self.pressed = True
        self.refresh_colors()

    def on_release(self, _event: tk.Event[tk.Misc]) -> None:
        clicked = self.pressed and self.hovered and self.enabled
        self.pressed = False
        self.refresh_colors()

        # The command may destroy this button, so nothing touches self after it.
        if clicked and self.command is not None:
            self.command()


class CheckToggle(FlatButton):
    """A checkbox drawn as a flat ghost button: "☐ Label" / "☒ Label". Read .checked."""

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        checked: bool = False,
        tooltip: str | None = None,
        on_change: Callable[[bool], None] | None = None,
    ) -> None:
        self.label = text
        self.checked = checked
        self.on_change = on_change
        super().__init__(master, "", self.toggle, kind="ghost", tooltip=tooltip)
        self.refresh_label()

    def refresh_label(self) -> None:
        mark = "☒" if self.checked else "☐"
        self.set_text(f"{mark} {self.label}")

    def set_checked(self, checked: bool) -> None:
        self.checked = checked
        self.refresh_label()

    def toggle(self) -> None:
        """A click: flip it and tell on_change (set_checked() alone doesn't)."""
        self.set_checked(not self.checked)

        if self.on_change is not None:
            self.on_change(self.checked)


# Space between an entry's border and its text (tk.Entry has no padx option).
ENTRY_PADDING = 6

# Width of an entry's border (its highlight ring).
ENTRY_BORDER = 1


# Tk's X11 keys follow Emacs: Ctrl+A is "start of line" and "select all" is Ctrl+/.
SELECT_ALL_KEYS = ("<Control-Key-a>", "<Control-Lock-Key-A>")


def setup_select_all_key(root: tk.Misc) -> None:
    """Make Ctrl+A select all the text in every input and text box (X11 only).

    Windows already does it and macOS uses Cmd+A, with Ctrl+A as its own
    "start of line", so both are left alone. Home still moves to the line start.
    """
    if root.tk.call("tk", "windowingsystem") != "x11":
        return

    root.event_delete("<<LineStart>>", *SELECT_ALL_KEYS)
    root.event_add("<<SelectAll>>", *SELECT_ALL_KEYS)


class PlaceholderEntry(tk.Entry):
    """A themed single-line input that shows a dim hint while empty."""

    def __init__(
        self,
        master: tk.Misc,
        placeholder: str = "",
        font: str = FONT_UI,
        focus_ring: bool = True,
    ) -> None:
        # Without a focus ring the border keeps its idle color while focused.
        self.focus_color = Colors.accent if focus_ring else Colors.border

        super().__init__(
            master,
            font=font,
            bg=Colors.input,
            fg=Colors.text,
            insertbackground=Colors.text_bright,
            # A flat border is painted with the input color, so it works as inner padding.
            relief="flat",
            bd=ENTRY_PADDING,
            highlightthickness=ENTRY_BORDER,
            highlightbackground=Colors.border,
            highlightcolor=self.focus_color,
            selectbackground=Colors.select,
            selectforeground=Colors.text_bright,
        )

        self.placeholder = placeholder
        self.showing_placeholder = False
        self.flash_job: str | None = None
        self.bind("<FocusIn>", self.on_focus_in, add="+")
        self.bind("<FocusOut>", self.on_focus_out, add="+")
        self.show_placeholder()

    def show_placeholder(self) -> None:
        """Display the hint if the entry is empty and not focused."""
        if self.get() or self.focus_get() is self or not self.placeholder:
            return

        self.showing_placeholder = True
        self.configure(fg=Colors.text_faint)
        self.insert(0, self.placeholder)

    def hide_placeholder(self) -> None:
        """Remove the hint so the user can type."""
        if self.showing_placeholder:
            self.delete(0, "end")
            self.configure(fg=Colors.text)
            self.showing_placeholder = False

    def set_placeholder(self, placeholder: str) -> None:
        """Change the hint text."""
        if self.showing_placeholder:
            self.hide_placeholder()
            self.placeholder = placeholder
            self.show_placeholder()
        else:
            self.placeholder = placeholder

    def value(self) -> str:
        """The typed text (never the placeholder)."""
        return "" if self.showing_placeholder else self.get()

    def set_value(self, text: str) -> None:
        """Replace the content."""
        self.hide_placeholder()
        self.delete(0, "end")
        self.insert(0, text)

        if not text:
            self.show_placeholder()

    def clear(self) -> None:
        """Empty the entry."""
        self.set_value("")

    def flash_error(self) -> None:
        """Briefly paint the border red to signal a problem (e.g. empty message)."""
        if self.flash_job is not None:
            self.after_cancel(self.flash_job)

        self.configure(highlightbackground=Colors.danger, highlightcolor=Colors.danger)
        self.flash_job = self.after(700, self.end_flash)

    def end_flash(self) -> None:
        self.flash_job = None

        self.configure(
            highlightbackground=Colors.border, highlightcolor=self.focus_color
        )

    def on_focus_in(self, _event: tk.Event[tk.Misc]) -> None:
        self.hide_placeholder()

    def on_focus_out(self, _event: tk.Event[tk.Misc]) -> None:
        self.show_placeholder()


# Bind tag every widget with a tooltip gets, placed before its own tags.
# Tk runs only the most specific binding per tag, so the widget's own
# <ButtonPress-1> or <Button-1> would hide a plain <ButtonPress> bound on it:
# a separate tag makes the tooltip see every event whatever the widget binds.
TOOLTIP_TAG = "GiteshTooltip"


def tooltip_event(path: str, kind: str, mode: str = "") -> None:
    """Pass a Tk event on the TOOLTIP_TAG bindings to the widget's Tooltip."""
    tooltip = Tooltip.instances.get(path)

    if tooltip is None:
        return

    if kind == "enter":
        tooltip.on_enter(mode)
    elif kind == "leave":
        tooltip.on_leave(mode)
    elif kind == "press":
        tooltip.on_press()
    else:
        tooltip.on_destroy()


def add_tooltip_bindings(widget: tk.Widget) -> None:
    """Put TOOLTIP_TAG on the widget, binding the tag once per Tk interpreter."""
    if not widget.bind_class(TOOLTIP_TAG):
        root = widget.nametowidget(".")

        # tkinter's Event has no Enter/Leave mode, so the command gets Tk's %m directly.
        command = root.register(tooltip_event)
        root.bind_class(TOOLTIP_TAG, "<Enter>", f"{command} %W enter %m")
        root.bind_class(TOOLTIP_TAG, "<Leave>", f"{command} %W leave %m")
        root.bind_class(TOOLTIP_TAG, "<ButtonPress>", f"{command} %W press")
        root.bind_class(TOOLTIP_TAG, "<Destroy>", f"{command} %W destroy")

    tags = widget.bindtags()

    if TOOLTIP_TAG not in tags:
        widget.bindtags((TOOLTIP_TAG, *tags))


# Widest a tooltip gets, in pixels: longer text wraps onto more lines.
TOOLTIP_WRAP = 480

# Pixels between a tooltip and what it's about, and kept from the screen edges.
TOOLTIP_GAP = 6
TOOLTIP_MARGIN = 4


def tooltip_position(
    x: int, top: int, bottom: int, size: tuple[int, int], screen: tuple[int, int]
) -> tuple[int, int]:
    """Where a tooltip of size (width, height) goes, in screen pixels.

    Under the anchor (what it's about, from top to bottom, starting at x), or
    above it when there's no room below, shifted left to stay on screen.
    """
    width, height = size
    screen_width, screen_height = screen
    y = bottom + TOOLTIP_GAP

    if y + height > screen_height - TOOLTIP_MARGIN:
        y = top - TOOLTIP_GAP - height

    x = max(TOOLTIP_MARGIN, min(x, screen_width - TOOLTIP_MARGIN - width))
    y = max(TOOLTIP_MARGIN, y)
    return x, y


class Tooltip:
    """A small hint shown when hovering a widget for a moment.

    Empty text shows nothing. delay_ms is shared by every tooltip (the
    tooltip_delay setting, set by the app).
    Clicking the widget aborts the hint, and it stays off until the pointer
    really leaves and comes back.
    """

    delay_ms = 1000

    # The tooltip of each widget, by Tk path name, for the shared bindings.
    instances: ClassVar[dict[str, Tooltip]] = {}

    def __init__(
        self,
        widget: tk.Widget,
        text: str,
        place: Callable[[], tuple[int, int, int] | None] | None = None,
    ) -> None:
        self.widget = widget
        self.text = text

        # What the hint is about as (x, top, bottom) on screen, for widgets
        # whose parts have their own hints (lines of a Text). None, or a None
        # result, means the whole widget.
        self.place = place

        self.job: str | None = None
        self.window: tk.Toplevel | None = None
        self.label: tk.Label | None = None
        self.clicked = False
        Tooltip.instances[str(widget)] = self
        add_tooltip_bindings(widget)

    def on_enter(self, mode: str) -> None:
        # Menus and dialogs opened by a click grab the pointer, and closing them
        # sends an Enter with mode NotifyUngrab while the pointer never left, so
        # only a normal Enter (a real new hover) clears the click suppression.
        if mode == "NotifyNormal":
            self.clicked = False

        if not self.clicked:
            self.schedule()

    def on_leave(self, mode: str) -> None:
        if mode == "NotifyNormal":
            self.clicked = False

        self.hide()

    def on_press(self) -> None:
        """Abort the hint: the user knows what the widget does."""
        self.clicked = True
        self.hide()

    def on_destroy(self) -> None:
        self.hide()
        Tooltip.instances.pop(str(self.widget), None)

    def schedule(self) -> None:
        self.cancel()
        self.job = self.widget.after(Tooltip.delay_ms, self.show)

    def set_text(self, text: str) -> None:
        """Change the hint, updating it in place if it's on screen."""
        self.text = text

        if self.label is not None:
            try:
                self.label.configure(text=text)
            except tk.TclError:
                pass

    def cancel(self) -> None:
        if self.job is not None:
            try:
                self.widget.after_cancel(self.job)
            except tk.TclError:
                pass

            self.job = None

    def show(self) -> None:
        self.job = None

        if not self.text or not self.widget.winfo_exists():
            return

        widget = self.widget
        anchor = self.place() if self.place is not None else None

        if anchor is None:
            top = widget.winfo_rooty()
            anchor = (widget.winfo_rootx() + 4, top, top + widget.winfo_height())

        # Built hidden: its size is only known once laid out, and the position depends on it.
        self.window = tk.Toplevel(widget, bg=Colors.border)
        self.window.withdraw()
        self.window.wm_overrideredirect(True)

        self.label = tk.Label(
            self.window,
            text=self.text,
            bg=Colors.menu_bg,
            fg=Colors.text,
            font=FONT_UI_SMALL,
            padx=8,
            pady=4,
            justify="left",
            wraplength=TOOLTIP_WRAP,
        )

        self.label.pack(padx=1, pady=1)
        self.window.update_idletasks()
        size = (self.window.winfo_reqwidth(), self.window.winfo_reqheight())
        screen = (widget.winfo_screenwidth(), widget.winfo_screenheight())
        x, y = tooltip_position(*anchor, size, screen)
        self.window.wm_geometry(f"+{x}+{y}")
        self.window.deiconify()

    def hide(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        self.cancel()

        if self.window is not None:
            try:
                self.window.destroy()
            except tk.TclError:
                pass

            self.window = None
            self.label = None
