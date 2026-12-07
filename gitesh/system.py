"""Operating system differences: data folders, process flags and opening files/URLs.

Data folders come from platformdirs: XDG base directories on Linux, ~/Library
on macOS, %APPDATA% / %LOCALAPPDATA% on Windows. Everything else in Gitesh asks
this module instead of hardcoding Linux paths or commands.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import platformdirs

from gitesh.info import APP_ID

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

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


def open_command(target: str) -> list[str] | None:
    """Command that opens a file, folder or URL with the default app (None = use os.startfile)."""
    if IS_WINDOWS:
        return None

    return ["open" if IS_MAC else "xdg-open", target]
