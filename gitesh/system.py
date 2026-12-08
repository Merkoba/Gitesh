"""Operating system differences: data folders, process flags and opening files/URLs.

Data folders come from platformdirs: XDG base directories on Linux, ~/Library
on macOS, %APPDATA% / %LOCALAPPDATA% on Windows. Everything else in Gitesh asks
this module instead of hardcoding Linux paths or commands.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import BinaryIO

import platformdirs

from gitesh.info import APP_ID

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

# Mouse events that open a context menu. On macOS the right button is Button-2 in
# Tk 8.6 and Button-3 in Tk 8.7+, and Control+click is the usual alternative.
CONTEXT_MENU_EVENTS = (
    ("<Button-2>", "<Button-3>", "<Control-Button-1>") if IS_MAC else ("<Button-3>",)
)

# Keeps git and other helpers from flashing a console window on Windows.
if sys.platform == "win32":
    NO_WINDOW_FLAGS = subprocess.CREATE_NO_WINDOW
else:
    NO_WINDOW_FLAGS = 0


def config_dir() -> Path:
    """Folder for the settings file."""
    return platformdirs.user_config_path(APP_ID, appauthor=False, roaming=True)


def state_dir() -> Path:
    """Folder for data Gitesh keeps between runs (window layout, message history)."""
    return platformdirs.user_state_path(APP_ID, appauthor=False)


def cache_dir() -> Path:
    """Folder for disposable data (discard backups)."""
    return platformdirs.user_cache_path(APP_ID, appauthor=False)


def data_dir() -> Path:
    """Folder for installed files that aren't settings (the launcher icon)."""
    return platformdirs.user_data_path(APP_ID, appauthor=False)


def applications_dir() -> Path:
    """Folder where app launchers look for the user's .desktop entries (Linux, ~/.local/share/applications)."""
    return platformdirs.user_data_path(appauthor=False) / "applications"


def try_lock(handle: BinaryIO) -> bool:
    """Take an exclusive lock on an open file without waiting.

    Returns False if another open handle (another process) already holds it.
    The lock goes away when the handle is closed or its process ends, even on a crash.
    """
    try:
        if sys.platform == "win32":
            import msvcrt

            # Windows locks byte ranges from the current position: always lock byte 0.
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False

    return True


def write_text_atomic(path: Path, text: str) -> None:
    """Write a text file in one step: a crash mid-write leaves the old file, never half of it.

    The text goes to a uniquely named temporary file next to it (two Gitesh windows
    can save at once), which then replaces the file. Raises OSError.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")

    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)

        Path(temp_name).replace(path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def open_command(target: str) -> list[str] | None:
    """Command that opens a file, folder or URL with the default app (None = use os.startfile)."""
    if IS_WINDOWS:
        return None

    return ["open" if IS_MAC else "xdg-open", target]
