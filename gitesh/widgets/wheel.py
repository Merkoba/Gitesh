"""Routes mouse wheel events to the scrollable area under the pointer.

Tk delivers wheel events to the widget under the pointer, which inside a
scrollable list is usually a label or a button, not the canvas. Containers
register a handler here, and a global binding walks up from the widget under
the pointer to the nearest registered container.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

# Called with the number of steps to scroll (negative = up).
WheelHandler = Callable[[int], None]

handlers: dict[str, WheelHandler] = {}


def set_wheel_handler(widget: tk.Misc, handler: WheelHandler) -> None:
    """Make wheel events over widget (or any of its children) call handler."""
    name = str(widget)
    handlers[name] = handler

    def forget(event: tk.Event[tk.Misc]) -> None:
        if str(event.widget) == name:
            handlers.pop(name, None)

    widget.bind("<Destroy>", forget, add="+")


def wheel_steps(event: tk.Event[tk.Misc]) -> int:
    """Convert a wheel event into scroll steps (X11 buttons 4/5 or MouseWheel delta)."""
    if event.num == 4:
        return -1

    if event.num == 5:
        return 1

    if event.delta == 0:
        return 0

    steps = -round(event.delta / 120)
    return steps or (-1 if event.delta > 0 else 1)


def install_wheel_router(root: tk.Tk) -> None:
    """Install the global wheel bindings. Call once after creating the root."""

    def route(event: tk.Event[tk.Misc]) -> str | None:
        try:
            widget = root.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, KeyError):
            return None

        name = str(widget) if widget is not None else ""

        while name:
            handler = handlers.get(name)

            if handler is not None:
                handler(wheel_steps(event))
                return "break"

            name = name.rpartition(".")[0]

        return None

    root.bind_all("<MouseWheel>", route, add="+")

    # Tk 8.6 reports X11 wheel motion as buttons 4 and 5; Tk 8.7+ uses MouseWheel.
    if tk.TkVersion < 8.7:
        root.bind_all("<Button-4>", route, add="+")
        root.bind_all("<Button-5>", route, add="+")
