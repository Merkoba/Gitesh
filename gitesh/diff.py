"""Diff model: turns git's unified diffs into lines the diff pane can render.

Two modes are supported with the same parser:
- "full": the diff is requested with a huge context, so the single hunk
  contains the whole file with additions and deletions in place.
- "changes": normal context, hunk headers are kept as separators.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from gitesh import git
from gitesh.git import FileChange, HistoryEntry
from gitesh.images import ImageVersion, decode_image, is_image_path

# Context used for the "full" mode: larger than any file we would render.
FULL_CONTEXT = 1_000_000

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")

# Syntax token in a line: (start, end, token kind), see syntax.py.
Span = tuple[int, int, str]


@dataclass
class DiffLine:
    """One rendered line. kind is "add", "del", "ctx" or "hunk". spans hold syntax tokens."""

    kind: str
    text: str
    old_no: int | None = None
    new_no: int | None = None
    spans: list[Span] = field(default_factory=list)


@dataclass
class DiffDoc:
    """A rendered document, or a notice explaining why there is none.

    Image files have images (Before / After) instead of lines.
    """

    lines: list[DiffLine] = field(default_factory=list)
    notice: str | None = None
    images: list[ImageVersion] = field(default_factory=list)

    def first_change(self) -> int | None:
        """Index of the first added or deleted line."""
        for index, line in enumerate(self.lines):
            if line.kind in ("add", "del"):
                return index

        return None


def hunk_title(match: re.Match[str]) -> str:
    """Readable separator text for a hunk header."""
    start = int(match.group(3))
    count = int(match.group(4)) if match.group(4) is not None else 1
    end = max(start + count - 1, start)
    title = f"⋯  Lines {start} - {end}"
    context = match.group(5).strip()
    return f"{title}   {context}" if context else title


def parse_unified(raw: str, keep_hunks: bool) -> list[DiffLine]:
    """Parse unified diff text into DiffLines (file headers are skipped)."""
    lines: list[DiffLine] = []
    old_no = 0
    new_no = 0
    in_hunk = False

    for line in raw.split("\n"):
        if line.startswith("@@"):
            match = HUNK_RE.match(line)

            if match is None:
                continue

            old_no = int(match.group(1))
            new_no = int(match.group(3))
            in_hunk = True

            if keep_hunks:
                lines.append(DiffLine("hunk", hunk_title(match)))

            continue

        if line.startswith("diff --git"):
            in_hunk = False
            continue

        if not in_hunk or not line:
            continue

        prefix = line[0]
        text = line[1:].rstrip("\r")

        if prefix == "+":
            lines.append(DiffLine("add", text, None, new_no))
            new_no += 1
        elif prefix == "-":
            lines.append(DiffLine("del", text, old_no, None))
            old_no += 1
        elif prefix == " ":
            lines.append(DiffLine("ctx", text, old_no, new_no))
            old_no += 1
            new_no += 1

    return lines


def plain_lines(content: str) -> list[DiffLine]:
    """Lines of an unchanged file, all shown as context."""

    if content.endswith("\n"):
        content = content[:-1]

    return [
        DiffLine("ctx", text.rstrip("\r"), number, number)
        for number, text in enumerate(content.split("\n"), start=1)
    ]


def is_binary_diff(raw: str) -> bool:
    """git prints "Binary files ... differ" instead of hunks for binary files."""
    return "@@" not in raw and ("Binary files " in raw or "GIT binary patch" in raw)


def too_large_notice(size: int) -> str:
    """Notice for files above the max_file_kb setting."""
    return f"This file is too large to display ({size // 1024} KB).\nRaise max_file_kb in the settings to see it."


def build_doc(
    raw: str,
    mode: str,
    max_bytes: int,
    empty_notice: str,
    fallback: Callable[[], str | None],
) -> DiffDoc:
    """Build a DiffDoc from raw diff text.

    When the diff is empty (nothing changed), the full mode shows the plain
    content returned by fallback, and the changes mode shows empty_notice.
    """
    if len(raw) > max_bytes * 2:
        return DiffDoc(notice=too_large_notice(len(raw) // 2))

    if is_binary_diff(raw):
        return DiffDoc(notice="Binary file. There's nothing to show as text.")

    lines = parse_unified(raw, keep_hunks=mode == "changes")

    if lines:
        return DiffDoc(lines=lines)

    if mode == "changes":
        return DiffDoc(notice=empty_notice)

    content = fallback()

    if content is None:
        return DiffDoc(notice="This file doesn't exist in this version.")

    if "\0" in content[:8192]:
        return DiffDoc(notice="Binary file. There's nothing to show as text.")

    if len(content) > max_bytes:
        return DiffDoc(notice=too_large_notice(len(content)))

    return DiffDoc(lines=plain_lines(content))


def image_doc(old: bytes | None, new: bytes | None) -> DiffDoc:
    """Document for an image file: Before and After when it changed, else the one version there is."""
    if old is not None and old == new:
        old = None

    if old is None and new is None:
        return DiffDoc(notice="This file doesn't exist in this version.")

    if old is None:
        return DiffDoc(images=[decode_image(new or b"", "")])

    if new is None:
        return DiffDoc(images=[decode_image(old, "Deleted")])

    return DiffDoc(images=[decode_image(old, "Before"), decode_image(new, "After")])


def read_bytes(path: Path) -> bytes | None:
    """Read a working-tree file as bytes, or None if it doesn't exist."""
    try:
        return path.read_bytes()
    except OSError:
        return None


def read_text(path: Path) -> str | None:
    """Read a working-tree file as text, or None if it doesn't exist."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def load_working_doc(
    repo: str,
    path: str,
    change: FileChange | None,
    has_head: bool,
    mode: str,
    context: int,
    max_bytes: int,
) -> DiffDoc:
    """Document for the working copy of a file (uncommitted changes vs HEAD)."""
    full_path = Path(repo) / path

    if is_image_path(path):
        old = None

        # Files without uncommitted changes show only their current version.
        if change is not None and has_head:
            old = git.show_file_bytes(repo, "HEAD", change.orig_path or path)

        return image_doc(old, read_bytes(full_path))

    try:
        size = full_path.stat().st_size
    except OSError:
        size = 0

    if size > max_bytes:
        return DiffDoc(notice=too_large_notice(size))

    lines = FULL_CONTEXT if mode == "full" else context
    raw = git.working_diff(repo, change, path, has_head, lines)

    return build_doc(
        raw,
        mode,
        max_bytes,
        "No uncommitted changes in this file.",
        lambda: read_text(full_path),
    )


def load_commit_doc(
    repo: str, entry: HistoryEntry, mode: str, context: int, max_bytes: int
) -> DiffDoc:
    """Document for a file as changed by a commit from its history."""

    if is_image_path(entry.path):
        old = None

        if entry.parent is not None:
            old = git.show_file_bytes(repo, entry.parent, entry.old_path)

        return image_doc(old, git.show_file_bytes(repo, entry.commit, entry.path))

    lines = FULL_CONTEXT if mode == "full" else context
    raw = git.commit_diff(repo, entry, lines)

    return build_doc(
        raw,
        mode,
        max_bytes,
        "This commit didn't change the file's content.",
        lambda: git.show_file(repo, entry.commit, entry.path),
    )
