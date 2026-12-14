"""Small helpers: editor command templates, commit message history, the diff toolbar's info line, atomic file writes."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from gitesh import editor, system
from gitesh.editor import build_editor_command, build_terminal_command
from gitesh.git import FileChange, HistoryEntry
from gitesh.history import MAX_MESSAGES, CommitHistory
from gitesh.system import default_terminal_command, terminal_env, write_text_atomic
from gitesh.text import plural
from gitesh.widgets.diff_pane import DiffTarget, commit_position
from gitesh.widgets.diff_toolbar import entry_at, exact_date, info_parts, info_text

VALUES = {"file": "/r/a b.py", "relfile": "a b.py", "line": "7", "repo": "/r"}


def test_editor_command_placeholders() -> None:
    assert build_editor_command("code -g {file}:{line}", VALUES) == [
        "code",
        "-g",
        "/r/a b.py:7",
    ]


def test_editor_command_appends_file() -> None:
    assert build_editor_command("'my editor' --new", VALUES) == [
        "my editor",
        "--new",
        "/r/a b.py",
    ]


def test_editor_command_empty() -> None:
    with pytest.raises(ValueError, match="empty"):
        build_editor_command("  ", VALUES)


def test_terminal_command_explicit_and_placeholder() -> None:
    assert build_terminal_command("kitty", "/r") == ["kitty"]

    assert build_terminal_command("ghostty", "/r") == [
        "ghostty",
        "--working-directory=/r",
    ]

    assert build_terminal_command(
        "alacritty --working-directory {repo}", "/r/my app"
    ) == ["alacritty", "--working-directory", "/r/my app"]


def test_terminal_command_autodetect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(editor, "default_terminal_command", lambda path: ["foot", path])
    assert build_terminal_command("", "/r") == ["foot", "/r"]

    monkeypatch.setattr(editor, "default_terminal_command", lambda _path: None)

    with pytest.raises(ValueError, match="terminal"):
        build_terminal_command("  ", "/r")


def test_default_terminal_ghostty_sets_working_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(system, "IS_MAC", False)
    monkeypatch.setattr(system, "IS_WINDOWS", False)
    monkeypatch.delenv("TERMINAL", raising=False)

    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: "/usr/bin/ghostty" if name == "ghostty" else None,
    )

    assert default_terminal_command("/repo/dir") == [
        "ghostty",
        "--working-directory=/repo/dir",
    ]

    # $TERMINAL set to bare ghostty gets the same working-directory flag.
    monkeypatch.setenv("TERMINAL", "ghostty")

    assert default_terminal_command("/repo/dir") == [
        "ghostty",
        "--working-directory=/repo/dir",
    ]


def test_terminal_env_restores_login_shell_inside_nix_dev_shell() -> None:
    nix_env = {
        "IN_NIX_SHELL": "impure",
        "SHELL": "/nix/store/abc-bash-5.3/bin/bash",
        "HOME": "/home/yo",
    }

    cleaned = terminal_env(nix_env, user_shell="/run/current-system/sw/bin/fish")
    assert cleaned is not None
    assert cleaned["SHELL"] == "/run/current-system/sw/bin/fish"
    assert cleaned["HOME"] == "/home/yo"

    # Empty SHELL inside a Nix shell is restored too.
    empty_cleaned = terminal_env(
        {"IN_NIX_SHELL": "impure", "SHELL": ""}, user_shell="/bin/fish"
    )

    assert empty_cleaned == {"IN_NIX_SHELL": "impure", "SHELL": "/bin/fish"}

    # Outside a Nix shell, or when SHELL isn't a nix-store bash, leave env untouched.
    assert terminal_env({"SHELL": "/bin/fish"}, user_shell="/bin/fish") is None

    assert (
        terminal_env(
            {"IN_NIX_SHELL": "impure", "SHELL": "/run/current-system/sw/bin/fish"},
            user_shell="/run/current-system/sw/bin/fish",
        )
        is None
    )


def test_commit_history_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "state" / "history.json"
    history = CommitHistory(path)
    assert history.get("/r", "Mods") == ["Mods"]
    assert history.get("/r", "") == []

    history.add("/r", "one")
    history.add("/r", "two")
    history.add("/r", "one")
    assert CommitHistory(path).get("/r", "Mods") == ["one", "two"]

    for index in range(MAX_MESSAGES + 5):
        history.add("/r", str(index))

    assert len(history.get("/r", "")) == MAX_MESSAGES


def test_commit_history_ignores_bad_file(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    path.write_text("[1, 2]")
    assert CommitHistory(path).messages == {}


def test_info_text() -> None:
    target = DiffTarget("/r", "r", "a.py", FileChange("a.py", "M"), True)
    entry = HistoryEntry("c1", "c1", "Fix", "Me", "today", 0, None, "old.py", "old.py")
    assert info_text(target, None, 0).startswith("Now  ·  Working copy  ·  ")
    assert info_text(target, [entry], 0).endswith("1 commit touched this file")
    assert info_text(target, None, 2) == "Version 2"
    assert info_text(target, [entry], 1).endswith("(as old.py)")

    # The relative date is its own part, for its tooltip.
    before, date, after = info_parts(target, [entry], 1)
    assert before.endswith("Me  ·  ")
    assert date == "today"
    assert after == "   (as old.py)"
    assert info_parts(target, None, 0)[1:] == ("", "")


def test_entry_at_and_exact_date() -> None:
    entry = HistoryEntry(
        "c1", "c1", "Fix", "Me", "today", 1700000000, None, "a.py", "a.py"
    )

    assert entry_at([entry], 1) is entry
    assert entry_at([entry], 0) is None
    assert entry_at([entry], 2) is None
    assert entry_at(None, 1) is None
    assert "2023" in exact_date(entry.timestamp)
    assert exact_date(0) == ""


def test_commit_position() -> None:
    entries = [
        HistoryEntry("c2", "c2", "New", "T", "now", 0, "c1", "a.py", "a.py"),
        HistoryEntry("c1", "c1", "Old", "T", "then", 0, None, "a.py", "a.py"),
    ]

    assert commit_position(entries, "c2") == 1
    assert commit_position(entries, "c1") == 2
    assert commit_position(entries, "missing") == 0


def test_write_text_atomic(tmp_path: Path) -> None:
    """Replaces the file (creating its folder) and leaves no temporary file behind."""
    path = tmp_path / "state" / "file.json"
    write_text_atomic(path, "one")
    write_text_atomic(path, "two")
    assert path.read_text() == "two"
    assert [child.name for child in path.parent.iterdir()] == ["file.json"]


def test_plural() -> None:
    assert plural(1, "file") == "1 file"
    assert plural(0, "file") == "0 files"
    assert plural(3, "incoming commit") == "3 incoming commits"
