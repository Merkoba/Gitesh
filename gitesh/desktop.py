"""Linux app launcher entry (gitesh.desktop) for installs without a system package.

`gitesh --install-desktop` writes a desktop entry and a copy of the icon to the
user's data folder (~/.local/share), so app launchers (rofi, GNOME, KDE, ...)
list Gitesh. The Nix package ships its own entry and doesn't need this.
"""

from __future__ import annotations

import contextlib
import shutil
import sys
from pathlib import Path

from gitesh import system
from gitesh.info import APP_ID, APP_NAME, ICON_PATH

DESKTOP_FILE_NAME = f"{APP_ID}.desktop"
ICON_FILE_NAME = f"{APP_ID}.png"

# Characters that must be backslash-escaped inside a quoted Exec argument.
EXEC_ESCAPED = '"`$\\'

# Characters that force an Exec argument to be quoted.
EXEC_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


def quote_exec_arg(arg: str) -> str:
    """Quote one argument for a desktop entry's Exec key.

    The spec quotes arguments with reserved characters in double quotes and
    escapes " ` $ \\ inside them. The whole value is then a desktop "string", so
    every backslash is doubled once more. A literal % is written as %%.
    """
    arg = arg.replace("%", "%%")

    if arg and not EXEC_RESERVED.intersection(arg):
        return arg

    quoted = "".join(f"\\{char}" if char in EXEC_ESCAPED else char for char in arg)
    return '"' + quoted.replace("\\", "\\\\") + '"'


def build_desktop_entry(command: list[str], icon: str) -> str:
    """Text of the desktop entry that runs `command`.

    `icon` is an absolute path (user installs) or an icon name looked up in the
    system icon folders (distro packages, see packaging/arch/PKGBUILD).
    """
    exec_line = " ".join(quote_exec_arg(arg) for arg in command)

    # StartupWMClass matches Tk's WM_CLASS class (APP_ID "gitesh" capitalized by Tk).
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={APP_NAME}",
        "GenericName=Git Overview",
        "Comment=A mouse-driven git overview for multiple repositories",
        f"Exec={exec_line}",
        f"Icon={icon}",
        "Terminal=false",
        "Categories=Development;RevisionControl;",
        f"StartupWMClass={APP_NAME}",
    ]

    return "\n".join(lines) + "\n"


def launch_command(argv0: str, python: str) -> list[str]:
    """Command that starts this same Gitesh again, as an absolute path.

    An installed `gitesh` script is run directly. From the source tree (main.py)
    the current Python runs the script, since it may not be executable.
    Symlinks are kept: pipx's ~/.local/bin/gitesh link survives pipx recreating its venv.
    """
    script = Path(argv0).absolute()

    # `python -m gitesh`: running gitesh/__main__.py as a file can't import the
    # package, so use the checkout's main.py, or -m when Gitesh is installed.
    if script.name == "__main__.py":
        main_script = script.parent.parent / "main.py"

        if main_script.is_file():
            return [python, str(main_script)]

        return [python, "-m", APP_ID]

    if script.suffix == ".py":
        return [python, str(script)]

    return [str(script)]


def is_nix_store(command: list[str]) -> bool:
    """Whether the command runs from the Nix store, where paths change on every update and GC.

    The Nix package ships its own launcher entry, so --install-desktop isn't needed there.
    """
    return any(arg.startswith("/nix/store/") for arg in command)


def install_desktop_entry() -> Path:
    """Write the desktop entry and its icon. Returns the entry's path. Raises OSError."""
    icon = system.data_dir() / ICON_FILE_NAME
    icon.parent.mkdir(parents=True, exist_ok=True)

    # A copy, not the package's own file: its path changes when pip or pipx reinstall Gitesh.
    shutil.copyfile(ICON_PATH, icon)

    entry = system.applications_dir() / DESKTOP_FILE_NAME
    entry.parent.mkdir(parents=True, exist_ok=True)
    command = launch_command(sys.argv[0], sys.executable)
    system.write_text_atomic(entry, build_desktop_entry(command, str(icon)))
    return entry


def uninstall_desktop_entry() -> list[Path]:
    """Remove the desktop entry and its icon. Returns the files that were removed."""
    removed: list[Path] = []

    for path in (
        system.applications_dir() / DESKTOP_FILE_NAME,
        system.data_dir() / ICON_FILE_NAME,
    ):
        if path.exists():
            path.unlink()
            removed.append(path)

    # The icon's folder only holds the icon: drop it too once it's empty.
    with contextlib.suppress(OSError):
        system.data_dir().rmdir()

    return removed
