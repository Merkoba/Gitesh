"""Launching external programs: the configured editor, the file manager, the browser and notifications."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from gitesh.info import APP_NAME
from gitesh.system import (
    IS_MAC,
    NEW_CONSOLE_FLAGS,
    NO_WINDOW_FLAGS,
    default_terminal_command,
    open_command,
    terminal_command_for,
    terminal_env,
)

# Placeholders supported in the "editor" setting (documented in the settings file and README).
PLACEHOLDERS = ("file", "relfile", "line", "repo")
REPO_PLACEHOLDER = "{" + "repo" + "}"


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


def build_terminal_command(template: str, repo: str) -> list[str]:
    """Turn the terminal setting into an argv list (auto-detecting when empty).

    Substitutes {repo} when present; otherwise the terminal is launched with
    cwd set to the repository folder.
    """
    parts = shlex.split(template)

    if not parts:
        detected = default_terminal_command(repo)

        if detected is None:
            raise ValueError(
                'No terminal emulator was found. Set "terminal" in the settings.'
            )

        return detected

    if any(REPO_PLACEHOLDER in part for part in parts):
        return [part.replace(REPO_PLACEHOLDER, repo) for part in parts]

    return terminal_command_for(parts, repo)


def launch(
    command: list[str],
    cwd: str,
    env: Mapping[str, str] | None = None,
    console: bool = False,
) -> None:
    """Start a program detached from Gitesh, ignoring its output."""
    # Resolving through PATH also finds Windows launchers like code.cmd, which Popen alone doesn't.
    program = shutil.which(command[0]) or command[0]
    flags = NEW_CONSOLE_FLAGS if console else NO_WINDOW_FLAGS

    subprocess.Popen(
        [program, *command[1:]],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        creationflags=flags,
    )


def system_open(target: str, cwd: str) -> None:
    """Open a file, folder or URL with the desktop's default application."""
    command = open_command(target)

    if command is not None:
        launch(command, cwd)
    elif sys.platform == "win32":
        os.startfile(target)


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
    system_open(path, path)


def open_terminal(template: str, repo: str) -> None:
    """Open a terminal emulator in a repository's folder."""
    launch(
        build_terminal_command(template, repo), repo, env=terminal_env(), console=True
    )


def open_url(url: str, cwd: str) -> None:
    """Open a URL in the default browser."""
    system_open(url, cwd)


def notify(title: str, body: str, icon: str) -> None:
    """Show a desktop notification (notify-send, or osascript on macOS).

    Does nothing when no notifier is available (Windows has none on the command line).
    """
    if IS_MAC:
        # Passed as script arguments so quotes in the texts can't break the script.
        script = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
        command = ["osascript", "-e", script, f"{APP_NAME}: {title}", body]
    else:
        command = ["notify-send", "--app-name", APP_NAME, "--icon", icon, title, body]

    try:
        launch(command, str(Path.home()))
    except OSError:
        pass
