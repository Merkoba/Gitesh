"""Launching external programs: the configured editor, the file manager, the browser and notify-send."""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from gitesh.info import APP_NAME

# Placeholders supported in the "editor" setting (documented in the settings file and README).
PLACEHOLDERS = ("file", "relfile", "line", "repo")


def build_editor_command(template: str, values: dict[str, str]) -> list[str]:
    """Turn the editor setting into an argv list.

    If the template uses any placeholder, each one is substituted inside its
    argument. Otherwise the file path is appended as the last argument.
    """
    parts = shlex.split(template)

    if not parts:
        raise ValueError('The "editor" setting is empty.')

    if not any("{" + name + "}" in template for name in PLACEHOLDERS):
        return [*parts, values["file"]]

    filled: list[str] = []

    for part in parts:
        value = part

        for name in PLACEHOLDERS:
            value = value.replace("{" + name + "}", values[name])

        filled.append(value)

    return filled


def launch(command: list[str], cwd: str) -> None:
    """Start a program detached from Gitesh, ignoring its output."""
    subprocess.Popen(
        command,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def open_in_editor(template: str, repo: str, rel_path: str, line: int) -> None:
    """Open a file of a repository in the configured editor."""
    values = {
        "file": str(Path(repo) / rel_path),
        "relfile": rel_path,
        "line": str(max(line, 1)),
        "repo": repo,
    }

    launch(build_editor_command(template, values), repo)


def open_folder(path: str) -> None:
    """Open a folder in the desktop's file manager."""
    launch(["xdg-open", path], path)


def open_url(url: str, cwd: str) -> None:
    """Open a URL in the default browser."""
    launch(["xdg-open", url], cwd)


def notify(title: str, body: str, icon: str) -> None:
    """Show a desktop notification through notify-send. Does nothing if it's not installed."""
    try:
        launch(["notify-send", "--app-name", APP_NAME, "--icon", icon, title, body], str(Path.home()))
    except OSError:
        pass
