"""Diff model: turns git's unified diffs into lines the diff pane can render.

Two modes are supported with the same parser:
- "full": the diff is requested with a huge context, so the single hunk
  contains the whole file with additions and deletions in place.
- "changes": normal context, hunk headers are kept as separators.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from gitesh import git
from gitesh.git import FileChange, HistoryEntry
from gitesh.images import ImageVersion, decode_image, is_image_path

if TYPE_CHECKING:
    from gitesh.markdown import MarkdownLayout

# Context used for the "full" mode: larger than any file we would render.
FULL_CONTEXT = 1_000_000

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")

# Syntax token in a line: (start, end, token kind), see syntax.py.
Span = tuple[int, int, str]

# Changed character range within a modified line: (start, end).
InlineSpan = tuple[int, int]

# Tokens for intra-line diffs: words, whitespace runs, or single punctuation characters.
INLINE_TOKEN_RE = re.compile(r"\w+|\s+|[^\w\s]")

# Limits so huge refactors and minified lines stay fast and avoid noisy highlights.
MAX_INLINE_LINE_CHARS = 500
MAX_INLINE_BLOCK = 25
INLINE_MIN_RATIO = 0.45


@dataclass
class DiffLine:
    """One rendered line. kind is "add", "del", "ctx" or "hunk".

    spans hold syntax tokens; inline holds changed character ranges within paired lines.
    """

    kind: str
    text: str
    old_no: int | None = None
    new_no: int | None = None
    spans: list[Span] = field(default_factory=list)
    inline: list[InlineSpan] = field(default_factory=list)


@dataclass
class DiffDoc:
    """A rendered document, or a notice explaining why there is none.

    Image files have images (Before / After) instead of lines, and Markdown
    previews (gitesh/markdown.py) have markdown.
    """

    lines: list[DiffLine] = field(default_factory=list)
    notice: str | None = None
    images: list[ImageVersion] = field(default_factory=list)
    markdown: MarkdownLayout | None = None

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


def inline_line_diff(
    old: str, new: str
) -> tuple[float, list[InlineSpan], list[InlineSpan]] | None:
    """Compare two lines token by token; returns (ratio, old_spans, new_spans) or None.

    Similarity is measured by matched non-whitespace characters so unrelated lines
    that only share spaces or punctuation (like indentation and a trailing period)
    don't get noisy highlights. Returns None when too long or too different.
    """
    if (
        not old
        or not new
        or len(old) > MAX_INLINE_LINE_CHARS
        or len(new) > MAX_INLINE_LINE_CHARS
    ):
        return None

    old_tokens = list(INLINE_TOKEN_RE.finditer(old))
    new_tokens = list(INLINE_TOKEN_RE.finditer(new))
    old_parts = [match.group() for match in old_tokens]
    new_parts = [match.group() for match in new_tokens]

    total_chars = sum(len(part) for part in old_parts if not part.isspace()) + sum(
        len(part) for part in new_parts if not part.isspace()
    )

    if total_chars == 0:
        return None

    matcher = difflib.SequenceMatcher(None, old_parts, new_parts, autojunk=False)
    matched_chars = 0
    old_spans: list[InlineSpan] = []
    new_spans: list[InlineSpan] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            matched_chars += sum(
                len(part) for part in old_parts[i1:i2] if not part.isspace()
            )
            continue

        if i1 < i2:
            old_spans.append((old_tokens[i1].start(), old_tokens[i2 - 1].end()))

        if j1 < j2:
            new_spans.append((new_tokens[j1].start(), new_tokens[j2 - 1].end()))

    ratio = (2.0 * matched_chars) / total_chars

    if ratio < INLINE_MIN_RATIO or (not old_spans and not new_spans):
        return None

    return ratio, old_spans, new_spans


def pair_inline_block(dels: list[DiffLine], adds: list[DiffLine]) -> None:
    """Fill inline diff spans for a contiguous block of deleted then added lines."""
    if len(dels) > MAX_INLINE_BLOCK or len(adds) > MAX_INLINE_BLOCK:
        return

    if len(dels) == len(adds):
        for old_line, new_line in zip(dels, adds, strict=True):
            result = inline_line_diff(old_line.text, new_line.text)

            if result is not None:
                _, old_line.inline, new_line.inline = result

        return

    # Unequal counts (e.g. a line edited plus another inserted): walk the shorter
    # side and greedily pick the closest matching line in order from the longer side.
    if len(dels) < len(adds):
        next_add = 0

        for old_line in dels:
            best_index = -1
            best_result: tuple[float, list[InlineSpan], list[InlineSpan]] | None = None

            for index in range(next_add, len(adds)):
                result = inline_line_diff(old_line.text, adds[index].text)

                if result is not None and (
                    best_result is None or result[0] > best_result[0]
                ):
                    best_index = index
                    best_result = result

            if best_result is not None:
                _, old_line.inline, adds[best_index].inline = best_result
                next_add = best_index + 1
    else:
        next_del = 0

        for new_line in adds:
            best_index = -1
            best_result = None

            for index in range(next_del, len(dels)):
                result = inline_line_diff(dels[index].text, new_line.text)

                if result is not None and (
                    best_result is None or result[0] > best_result[0]
                ):
                    best_index = index
                    best_result = result

            if best_result is not None:
                _, dels[best_index].inline, new_line.inline = best_result
                next_del = best_index + 1


def compute_inline_diffs(lines: list[DiffLine]) -> None:
    """Annotate paired deleted/added lines with changed character spans in place."""
    index = 0
    total = len(lines)

    while index < total:
        if lines[index].kind != "del":
            index += 1
            continue

        del_start = index

        while index < total and lines[index].kind == "del":
            index += 1

        add_start = index

        while index < total and lines[index].kind == "add":
            index += 1

        if index > add_start:
            pair_inline_block(lines[del_start:add_start], lines[add_start:index])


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
        compute_inline_diffs(lines)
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
