"""Tests for gitesh.suggest: the input sent to the message command and the cleanup of its output."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from gitesh import git, suggest
from gitesh.suggest import (
    MessageCommandError,
    build_input,
    clean_message,
    command_args,
    truncate,
)


def run(repo: Path, *args: str) -> None:
    """Run a git command in a test repo, with a fixed identity."""

    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def python_command(code: str) -> str:
    """A message_command running a Python snippet with this interpreter."""
    return shlex.join([sys.executable, "-c", code])


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with one commit adding a.txt."""
    run(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("one\ntwo\n")
    run(tmp_path, "add", "a.txt")
    run(tmp_path, "commit", "-q", "-m", "First")
    return tmp_path


@pytest.mark.parametrize(
    ("output", "message"),
    [
        ("Fix the parser\n", "Fix the parser"),
        ('"Fix the parser"', "Fix the parser"),
        ("```\nFix the parser\n```\n", "Fix the parser"),
        (
            "Fix the parser\n\nIt skipped empty lines.\n",
            "Fix the parser It skipped empty lines.",
        ),
        ("  \n\n", ""),
        ('Use "quotes" inside', 'Use "quotes" inside'),
    ],
)
def test_clean_message(output: str, message: str) -> None:
    assert clean_message(output) == message


def test_command_args() -> None:
    assert command_args("claude -p 'Write a message'") == [
        "claude",
        "-p",
        "Write a message",
    ]

    # The documented way to skip Claude Code hooks: the JSON stays one argument.
    hooks_off = command_args(
        """claude -p --settings '{"disableAllHooks": true}' "Don't add a body\""""
    )

    assert hooks_off == [
        "claude",
        "-p",
        "--settings",
        '{"disableAllHooks": true}',
        "Don't add a body",
    ]

    with pytest.raises(ValueError, match="empty"):
        command_args("  ")


def test_truncate_cuts_at_a_line_end() -> None:
    text = "".join(f"line {index}\n" for index in range(100))
    assert truncate(text, 10_000) == text
    cut = truncate(text, 30)
    assert cut.startswith("line 0\nline 1\nline 2\nline 3\n")
    assert "more lines" in cut
    assert "line 4" not in cut


def test_build_input() -> None:
    text = build_input(
        ["Older", "Newest"], " M a.txt\n", "diff --git a/a.txt b/a.txt\n"
    )

    assert text.startswith("Recent commit messages (newest first):\nOlder\nNewest\n\n")
    assert "Changed files (git status --short):\n M a.txt\n\n" in text
    assert text.endswith("Diff:\ndiff --git a/a.txt b/a.txt\n")
    assert "Recent commit" not in build_input([], "?? a.txt", "")
    assert "Instructions" not in text


def test_build_input_adds_instructions_last() -> None:
    text = build_input([], " M a.txt", "diff\n", "  No trailers.\n")
    assert text.endswith("diff\n\nInstructions for the commit message:\nNo trailers.\n")
    assert "Instructions" not in build_input([], " M a.txt", "diff\n", "  \n")


def test_collect_changes_includes_untracked_files(repo: Path) -> None:
    (repo / "a.txt").write_text("one\nTWO\n")
    (repo / "b.txt").write_text("brand new\n")
    status = git.get_status(str(repo))
    text = suggest.collect_changes(str(repo), status)
    assert "Recent commit messages (newest first):\nFirst\n" in text
    assert "?? b.txt" in text
    assert "+TWO" in text
    assert "+brand new" in text


def test_collect_changes_without_commits(tmp_path: Path) -> None:
    run(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("first file\n")
    status = git.get_status(str(tmp_path))
    text = suggest.collect_changes(str(tmp_path), status)
    assert "Recent commit" not in text
    assert "+first file" in text


def test_suggest_message_reads_stdin_and_cleans_output(repo: Path) -> None:
    (repo / "a.txt").write_text("one\nTWO\n")
    status = git.get_status(str(repo))

    # Answers with the changed file names it finds on stdin, in quotes, like a chatty model.
    command = python_command(
        "import sys; text = sys.stdin.read(); "
        "print('\"Update a.txt\"' if ' M a.txt' in text else 'nothing')"
    )

    assert suggest.suggest_message(command, str(repo), status) == "Update a.txt"


def test_suggest_message_sends_instructions(repo: Path) -> None:
    (repo / "a.txt").write_text("one\nTWO\n")
    status = git.get_status(str(repo))

    # Echoes the last stdin line, which should be the instructions.
    command = python_command("import sys; print(sys.stdin.read().splitlines()[-1])")

    message = suggest.suggest_message(command, str(repo), status, "No trailers.")
    assert message == "No trailers."


def test_suggest_message_errors(repo: Path) -> None:
    (repo / "a.txt").write_text("changed\n")
    status = git.get_status(str(repo))

    with pytest.raises(MessageCommandError, match="not found"):
        suggest.suggest_message("no-such-program-gitesh", str(repo), status)

    failing = python_command(
        "import sys; print('bad key', file=sys.stderr); sys.exit(3)"
    )

    with pytest.raises(MessageCommandError, match="bad key") as info:
        suggest.suggest_message(failing, str(repo), status)

    assert info.value.code == 3
    assert info.value.command() == failing

    with pytest.raises(MessageCommandError, match="printed nothing"):
        suggest.suggest_message(python_command("print()"), str(repo), status)
