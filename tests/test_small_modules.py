"""Small helpers: editor command templates, commit message history, the diff toolbar's info line, atomic file writes."""

from __future__ import annotations

from pathlib import Path

import pytest

from gitesh.editor import build_editor_command
from gitesh.git import FileChange, HistoryEntry
from gitesh.history import MAX_MESSAGES, CommitHistory
from gitesh.system import write_text_atomic
from gitesh.widgets.diff_pane import DiffTarget, commit_position
from gitesh.widgets.diff_toolbar import info_text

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
    entry = HistoryEntry("c1", "c1", "Fix", "Me", "today", None, "old.py", "old.py")
    assert info_text(target, None, 0).startswith("Now  ·  Working copy  ·  ")
    assert info_text(target, [entry], 0).endswith("1 commit(s) touched this file")
    assert info_text(target, None, 2) == "Version 2"
    assert info_text(target, [entry], 1).endswith("(as old.py)")


def test_commit_position() -> None:
    entries = [
        HistoryEntry("c2", "c2", "New", "T", "now", "c1", "a.py", "a.py"),
        HistoryEntry("c1", "c1", "Old", "T", "then", None, "a.py", "a.py"),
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
