"""Operating system differences: data folders, process flags and opening files/URLs.

Data folders come from platformdirs: XDG base directories on Linux, ~/Library
on macOS, %APPDATA% / %LOCALAPPDATA% on Windows. Everything else in Gitesh asks
this module instead of hardcoding Linux paths or commands.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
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
# NEW_CONSOLE_FLAGS does the opposite for launching a terminal on Windows.
if sys.platform == "win32":
    NO_WINDOW_FLAGS = subprocess.CREATE_NO_WINDOW
    NEW_CONSOLE_FLAGS = subprocess.CREATE_NEW_CONSOLE
else:
    NO_WINDOW_FLAGS = 0
    NEW_CONSOLE_FLAGS = 0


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


# Common Linux terminal emulators tried when the "terminal" setting is empty.
LINUX_TERMINALS = (
    "x-terminal-emulator",
    "kitty",
    "ghostty",
    "alacritty",
    "wezterm",
    "konsole",
    "gnome-terminal",
    "xfce4-terminal",
    "foot",
    "tilix",
    "terminator",
    "mate-terminal",
    "lxterminal",
    "xterm",
)


def terminal_command_for(parts: list[str], path: str) -> list[str]:
    """Add working-directory arguments for terminals that may ignore cwd."""
    if len(parts) == 1:
        name = Path(parts[0]).name

        if name == "ghostty":
            return [parts[0], f"--working-directory={path}"]

        if name == "wezterm":
            return [parts[0], "start", "--cwd", path]

    return parts


def default_terminal_command(path: str) -> list[str] | None:
    """Command that opens a terminal in path when the terminal setting is empty, or None."""
    if IS_MAC:
        return ["open", "-a", "Terminal", path]

    if IS_WINDOWS:
        if shutil.which("wt"):
            return ["wt", "-d", path]

        return ["cmd"]

    env_terminal = os.environ.get("TERMINAL", "").strip()

    if env_terminal:
        try:
            parts = shlex.split(env_terminal)
        except ValueError:
            parts = []

        if parts and shutil.which(parts[0]):
            return terminal_command_for(parts, path)

    for name in LINUX_TERMINALS:
        if shutil.which(name):
            return terminal_command_for([name], path)

    return None


def login_shell() -> str | None:
    """The current user's login shell from the system account database, or None."""
    if sys.platform == "win32":
        return None

    import pwd

    try:
        return pwd.getpwuid(os.getuid()).pw_shell or None
    except KeyError:
        return None


def terminal_env(
    environ: Mapping[str, str] | None = None, user_shell: str | None = None
) -> dict[str, str] | None:
    """Environment for launching a terminal, fixing Nix dev shells' non-interactive SHELL.

    `nix develop` (used by run.sh) sets SHELL to stdenv's non-interactive bash,
    which makes terminals like Ghostty launch a broken prompt instead of the
    user's login shell. Returns None when the current environment can be used as is.
    """
    env = os.environ if environ is None else environ

    if not env.get("IN_NIX_SHELL"):
        return None

    current = env.get("SHELL", "")

    if current and not current.startswith("/nix/store/"):
        return None

    shell = login_shell() if user_shell is None else user_shell

    if not shell:
        return None

    cleaned = dict(env)
    cleaned["SHELL"] = shell
    return cleaned
