"""Popup menus described as data (MenuItem lists), styled for the dark theme."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from gitesh.theme import FONT_UI, Colors

# The menu shown by the last popup_menu() call, destroyed by the next one.
last_popup: list[tk.Menu] = []


@dataclass
class MenuItem:
    """A menu entry. Use separator=True for a divider, children for a submenu."""

    label: str = ""
    command: Callable[[], None] | None = None
    enabled: bool = True
    danger: bool = False
    separator: bool = False
    children: list[MenuItem] | None = None


def build_menu(parent: tk.Misc, items: list[MenuItem]) -> tk.Menu:
    """Create a tk.Menu from MenuItems.

    A menu's 3D border is shaded from its background, which is nearly invisible on
    the dark theme. So the menu's own background is the border color, shown by the
    1px border only, and every entry paints itself with the real menu background.
    """

    menu = tk.Menu(
        parent,
        tearoff=False,
        bg=Colors.menu_border,
        fg=Colors.text,
        activebackground=Colors.select,
        activeforeground=Colors.text_bright,
        disabledforeground=Colors.text_faint,
        bd=1,
        relief="flat",
        activeborderwidth=0,
        font=FONT_UI,
    )

    for item in items:
        state: Literal["normal", "disabled"] = "normal" if item.enabled else "disabled"
        command = item.command or (lambda: None)
        label = f"  {item.label}    "
        background = Colors.menu_bg

        if item.separator:
            menu.add_separator(background=background)
        elif item.children is not None:
            menu.add_cascade(
                label=label,
                menu=build_menu(menu, item.children),
                state=state,
                background=background,
            )
        elif item.danger:
            menu.add_command(
                label=label,
                command=command,
                state=state,
                background=background,
                foreground=Colors.danger,
                activeforeground=Colors.danger,
            )
        else:
            menu.add_command(
                label=label, command=command, state=state, background=background
            )

    return menu


def new_popup(parent: tk.Widget, items: list[MenuItem]) -> tk.Menu:
    """Build a popup menu, destroying the previous one.

    A popup can't be destroyed right after tk_popup (it returns while the menu is
    still open on X11), so the previous one is destroyed here instead of piling up.
    """
    for old in last_popup:
        try:
            old.destroy()
        except tk.TclError:
            pass

    menu = build_menu(parent, items)
    last_popup[:] = [menu]
    return menu


def popup_menu(
    anchor: tk.Widget,
    items: list[MenuItem],
    align: Literal["left", "right"] = "right",
) -> None:
    """Show a menu right below the anchor widget, aligned to its left or right edge."""
    menu = new_popup(anchor, items)
    menu.update_idletasks()
    x = anchor.winfo_rootx()

    if align == "right":
        x += anchor.winfo_width() - menu.winfo_reqwidth()

    y = anchor.winfo_rooty() + anchor.winfo_height() + 2

    # On X11 tk_popup returns immediately and the menu keeps a grab while open.
    # That grab is what lets a click outside close it, so it must not be released here.
    menu.tk_popup(max(x, 0), y)


def popup_at_pointer(
    parent: tk.Widget, items: list[MenuItem], event: tk.Event[tk.Misc]
) -> None:
    """Show a context menu at the mouse pointer (event is the click that opened it)."""
    new_popup(parent, items).tk_popup(event.x_root, event.y_root)
