"""Command line: `gitesh` starts the app, a few flags do one-off jobs instead.

The Tk app is imported only when it starts, so the flags work without a display.
"""

from __future__ import annotations

import argparse
import sys

from gitesh import desktop
from gitesh.info import APP_ID, APP_NAME, VERSION
from gitesh.system import IS_MAC, IS_WINDOWS


def write_out(text: str) -> None:
    """Print a line to stdout (print() is reserved for debugging by the linter).

    The stream is None without a console (the gui-script on Windows runs pythonw).
    """
    if sys.stdout:
        sys.stdout.write(text + "\n")


def write_error(text: str) -> None:
    """Print a line to stderr, if there is one."""
    if sys.stderr:
        sys.stderr.write(text + "\n")


def build_parser() -> argparse.ArgumentParser:
    """Parser for Gitesh's command line flags."""
    parser = argparse.ArgumentParser(
        prog=APP_ID,
        description=f"{APP_NAME}: a mouse-driven git overview for multiple repositories.",
    )

    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")

    # One job per run: both desktop flags together is an error.
    desktop_flags = parser.add_mutually_exclusive_group()

    desktop_flags.add_argument(
        "--install-desktop",
        action="store_true",
        help="add Gitesh to the app launchers (Linux, writes ~/.local/share/applications/gitesh.desktop)",
    )

    desktop_flags.add_argument(
        "--uninstall-desktop",
        action="store_true",
        help="remove the launcher entry added by --install-desktop",
    )

    return parser


def report_not_linux() -> bool:
    """Report and return True on Windows and macOS, where the desktop flags don't apply."""
    if IS_WINDOWS or IS_MAC:
        write_error("The desktop entry flags are for Linux app launchers only.")
        return True

    return False


def install_desktop() -> int:
    """Run --install-desktop. Returns the exit code."""
    if report_not_linux():
        return 1

    if desktop.is_nix_store(desktop.launch_command(sys.argv[0], sys.executable)):
        write_error("Not needed with Nix: the Nix package has its own launcher entry.")
        return 1

    try:
        entry = desktop.install_desktop_entry()
    except OSError as error:
        write_error(f"Could not install the desktop entry: {error}")
        return 1

    write_out(f"Installed {entry}")
    return 0


def uninstall_desktop() -> int:
    """Run --uninstall-desktop. Returns the exit code."""
    if report_not_linux():
        return 1

    try:
        removed = desktop.uninstall_desktop_entry()
    except OSError as error:
        write_error(f"Could not remove the desktop entry: {error}")
        return 1

    for path in removed:
        write_out(f"Removed {path}")

    if not removed:
        write_out("No desktop entry was installed.")

    return 0


def main(argv: list[str] | None = None) -> None:
    """Entry point of the `gitesh` command and main.py."""
    args = build_parser().parse_args(argv)

    if args.install_desktop:
        sys.exit(install_desktop())

    if args.uninstall_desktop:
        sys.exit(uninstall_desktop())

    from gitesh import app

    app.main()
