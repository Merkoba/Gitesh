"""Commit message suggestions from an external command (the message_command setting).

The command (for example `claude -p "..."`) runs inside the repository and gets
the pending changes on stdin: recent commit subjects (to copy their style),
the short status, the diff (untracked files included), and the
message_instructions setting, if any. Whatever it prints
becomes the message, flattened to the single line the commit box holds.

Blocking: run it in a background thread (see tasks.TaskRunner). Nothing here touches Tk.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess

from gitesh import git
from gitesh.git import EMPTY_TREE, GitError, RepoStatus
from gitesh.system import NO_WINDOW_FLAGS

# Seconds before the command is abandoned (language models can take a while).
COMMAND_TIMEOUT = 180

# The diff sent on stdin is cut beyond this many characters, to keep big changes affordable.
MAX_DIFF_CHARS = 60_000

# Recent commit subjects sent along, so the suggestion matches the repo's style.
RECENT_SUBJECTS = 10


class MessageCommandError(Exception):
    """The message command failed. Holds the command line and its output."""

    def __init__(self, template: str, output: str, code: int) -> None:
        super().__init__(output.strip() or f"The command exited with code {code}")
        self.template = template
        self.output = output.strip()
        self.code = code

    def command(self) -> str:
        """The failed command, for error messages."""
        return self.template


def command_args(template: str) -> list[str]:
    """Split the message_command setting into an argv list. Raises ValueError when empty."""
    parts = shlex.split(template)

    if not parts:
        raise ValueError('The "message_command" setting is empty.')

    return parts


def truncate(text: str, limit: int) -> str:
    """Cut text to limit characters at a line end, noting how much was left out."""
    if len(text) <= limit:
        return text

    cut = text.rfind("\n", 0, limit)

    if cut <= 0:
        cut = limit

    left = text[cut:].count("\n")
    return text[:cut] + f"\n[... diff cut here, {left} more lines ...]\n"


def build_input(
    subjects: list[str], status_text: str, diff_text: str, instructions: str = ""
) -> str:
    """The text sent to the command's stdin. Instructions go last, after the diff."""
    parts: list[str] = []

    if subjects:
        recent = "\n".join(subjects)
        parts.append(f"Recent commit messages (newest first):\n{recent}")

    parts.append(f"Changed files (git status --short):\n{status_text.rstrip()}")
    parts.append(f"Diff:\n{truncate(diff_text, MAX_DIFF_CHARS).rstrip()}")

    if instructions.strip():
        parts.append(f"Instructions for the commit message:\n{instructions.strip()}")

    return "\n\n".join(parts) + "\n"


def clean_message(output: str) -> str:
    """Turn the command's output into a one-line commit message.

    Code fences and blank lines are dropped and the remaining lines joined with
    spaces, since the commit box holds a single line. Quotes wrapping the whole
    message are removed.
    """
    lines = [
        line.strip()
        for line in output.splitlines()
        if line.strip() and not line.strip().startswith("```")
    ]

    message = " ".join(lines)

    if len(message) >= 2 and message[0] == message[-1] and message[0] in "\"'`":
        message = message[1:-1].strip()

    return message


def collect_changes(repo: str, status: RepoStatus, instructions: str = "") -> str:
    """Gather what the command is told about the pending changes (blocking git calls)."""
    try:
        subjects = git.commit_subjects(repo, "HEAD", RECENT_SUBJECTS)
    except GitError:
        # No commits yet.
        subjects = []

    status_text = git.run_git(repo, ["status", "--short", "--untracked-files=all"])
    base = "HEAD" if status.has_head else EMPTY_TREE
    diff = git.run_git(repo, [*git.diff_args(3), base])

    # git diff leaves untracked files out: add them one by one until the budget is spent.
    for change in status.files:
        if change.status != "U" or len(diff) > MAX_DIFF_CHARS:
            continue

        diff += git.working_diff(repo, change, change.path, status.has_head, 3)

    return build_input(subjects, status_text, diff, instructions)


def run_command(template: str, repo: str, stdin_text: str) -> str:
    """Run the message command inside repo with stdin_text and return its stdout."""
    parts = command_args(template)

    # Resolving through PATH also finds Windows launchers like claude.cmd, which Popen alone doesn't.
    program = shutil.which(parts[0])

    if program is None:
        raise MessageCommandError(template, f'"{parts[0]}" was not found.', -1)

    try:
        proc = subprocess.run(
            [program, *parts[1:]],
            cwd=repo,
            input=stdin_text.encode(),
            capture_output=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
            creationflags=NO_WINDOW_FLAGS,
            start_new_session=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise MessageCommandError(
            template, f"Timed out after {COMMAND_TIMEOUT} seconds", -1
        ) from exc
    except OSError as exc:
        raise MessageCommandError(template, str(exc), -1) from exc

    stdout = proc.stdout.decode("utf-8", errors="replace")

    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace")
        raise MessageCommandError(template, f"{stderr}\n{stdout}", proc.returncode)

    return stdout


def suggest_message(
    template: str, repo: str, status: RepoStatus, instructions: str = ""
) -> str:
    """Run the message command on the repo's changes and return the cleaned message.

    instructions (the message_instructions setting) are added to the end of stdin.
    """
    stdin_text = collect_changes(repo, status, instructions)
    output = run_command(template, repo, stdin_text)
    message = clean_message(output)

    if not message:
        raise MessageCommandError(template, "The command printed nothing.", 0)

    return message
