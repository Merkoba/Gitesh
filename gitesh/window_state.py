"""Main window size, position, maximized state and sidebar width, kept across restarts.

Most window managers (KWin included) don't remember the size of non-KDE windows,
so Gitesh stores it itself in ~/.local/state/gitesh/window.json when the window
closes and restores it at startup.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from gitesh.history import STATE_DIR

WINDOW_PATH = STATE_DIR / "window.json"

# Used on the first start or when the file is missing or malformed.
DEFAULT_WIDTH = 1440
DEFAULT_HEIGHT = 880
DEFAULT_SIDEBAR_WIDTH = 420

# Tk geometry strings: "WxH+X+Y" (offsets may be negative, e.g. "+-10").
GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$")


@dataclass
class WindowState:
    """What is remembered about the main window. x/y are None when unknown."""

    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    x: int | None = None
    y: int | None = None
    maximized: bool = False
    sidebar_width: int = DEFAULT_SIDEBAR_WIDTH


def parse_geometry(geometry: str) -> tuple[int, int, int, int] | None:
    """Split a Tk geometry string into (width, height, x, y)."""
    match = GEOMETRY_RE.match(geometry)

    if match is None:
        return None

    width, height, x, y = match.groups()
    return int(width), int(height), int(x.lstrip("+")), int(y.lstrip("+"))


def load_window_state(path: Path = WINDOW_PATH) -> WindowState:
    """Read the file, falling back to the defaults for anything missing or invalid."""
    state = WindowState()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state

    if not isinstance(data, dict):
        return state

    for name in ("width", "height", "sidebar_width"):
        value = data.get(name)

        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            setattr(state, name, value)

    for name in ("x", "y"):
        value = data.get(name)

        if isinstance(value, int) and not isinstance(value, bool):
            setattr(state, name, value)

    if isinstance(data.get("maximized"), bool):
        state.maximized = data["maximized"]

    return state


def save_window_state(state: WindowState, path: Path = WINDOW_PATH) -> None:
    """Write the file. A failure only means the next start uses the old values."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(state), indent=2), encoding="utf-8")
    except OSError:
        pass
