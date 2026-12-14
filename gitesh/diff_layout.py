"""Tk-free layout computations for the diff view.

Everything here works on plain DiffLine lists and line indexes, so it can be
tested without a display: building the (text, tags) insert arguments for the
text, formatting gutter lines, grouping changes for Up/Down navigation, and
picking the lines used to anchor the view or open the editor.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

from gitesh.diff import DiffLine

# Sign shown at the end of the gutter for each line kind.
SIGNS = {"add": "+", "del": "-", "ctx": " ", "hunk": " "}

CHANGED_KINDS = ("add", "del")

# Arguments for one Text.insert call: alternating text and tag tuples.
InsertArgs = list[str | tuple[str, ...]]


class PendingInsert:
    """Collects (text, tags) pairs for Text.insert, merging neighbors that share tags."""

    def __init__(self, args: InsertArgs) -> None:
        self.args = args
        self.pieces: list[str] = []
        self.tags: tuple[str, ...] = ()

    def add(self, piece: str, tags: tuple[str, ...]) -> None:
        if tags != self.tags:
            self.flush()
            self.tags = tags

        self.pieces.append(piece)

    def flush(self) -> None:
        if self.pieces:
            self.args.extend(("".join(self.pieces), self.tags))
            self.pieces.clear()


@dataclass
class RenderArgs:
    """Insert arguments for the text and the digits of the widest line number."""

    text: InsertArgs
    digits: int


def number_digits(lines: list[DiffLine]) -> int:
    """Digits of the largest old or new line number (at least 1)."""

    numbers = [
        number
        for line in lines
        for number in (line.old_no, line.new_no)
        if number is not None
    ]

    return len(str(max(numbers, default=1)))


def gutter_width(digits: int) -> int:
    """Gutter width in characters: " old new  sign" with room on the right."""
    return digits * 2 + 6


def gutter_label(line: DiffLine, digits: int) -> str:
    """Formatted gutter text for one line: " old new  sign", or "⋯" on a hunk header."""
    if line.kind == "hunk":
        return " " * (digits * 2 + 3) + "⋯"

    old = "" if line.old_no is None else str(line.old_no)
    new = "" if line.new_no is None else str(line.new_no)
    return f" {old:>{digits}} {new:>{digits}}  {SIGNS[line.kind]}"


def wrapped_line_view(
    top_line: int, bottom_line: int, total: int
) -> tuple[float, float]:
    """Visible region as fractions of the line count when line wrapping is on.

    top_line and bottom_line are 0-based indices of the first and last logical
    lines on screen, clamped into [0, total - 1].
    """
    if total <= 0:
        return 0.0, 1.0

    top = max(0, min(top_line, total - 1))
    bottom = max(top, min(bottom_line, total - 1))
    return top / total, (bottom + 1) / total


def line_pieces(line: DiffLine) -> list[tuple[str, tuple[str, ...]]]:
    """Split a line into (text, tags) pieces combining syntax and intra-line diff spans."""
    kind = (line.kind,)

    if not line.spans and not line.inline:
        return [(line.text + "\n", kind)]

    if not line.inline:
        pieces: list[tuple[str, tuple[str, ...]]] = []
        pos = 0

        for start, end, token in line.spans:
            if start > pos:
                pieces.append((line.text[pos:start], kind))

            pieces.append((line.text[start:end], (line.kind, f"syn_{token}")))
            pos = end

        pieces.append((line.text[pos:] + "\n", kind))
        return pieces

    word_tag = f"{line.kind}_word"
    cuts = {0, len(line.text)}

    for start, end, _token in line.spans:
        cuts.add(start)
        cuts.add(end)

    for start, end in line.inline:
        cuts.add(start)
        cuts.add(end)

    points = sorted(cuts)
    pieces = []
    syn_index = 0
    inline_index = 0

    for a, b in pairwise(points):
        while syn_index < len(line.spans) and line.spans[syn_index][1] <= a:
            syn_index += 1

        while inline_index < len(line.inline) and line.inline[inline_index][1] <= a:
            inline_index += 1

        tags = [line.kind]

        if (
            inline_index < len(line.inline)
            and line.inline[inline_index][0] <= a
            and b <= line.inline[inline_index][1]
        ):
            tags.append(word_tag)

        if (
            syn_index < len(line.spans)
            and line.spans[syn_index][0] <= a
            and b <= line.spans[syn_index][1]
        ):
            tags.append(f"syn_{line.spans[syn_index][2]}")

        pieces.append((line.text[a:b], tuple(tags)))

    pieces.append(("\n", kind))
    return pieces


def build_render_args(lines: list[DiffLine]) -> RenderArgs:
    """Build the insert arguments of the whole document.

    Everything is inserted in one call as (text, tags) pairs. Neighboring
    pieces with the same tags are merged, so a run of lines of the same kind
    without syntax colors becomes a single pair (much faster).
    Syntax spans get a syn_<kind> tag on top of the line kind's tag, and
    changed ranges inside paired lines get an add_word / del_word tag.
    """
    digits = number_digits(lines)
    text_args: InsertArgs = []
    text_pending = PendingInsert(text_args)

    for line in lines:
        for piece, tags in line_pieces(line):
            text_pending.add(piece, tags)

    text_pending.flush()
    return RenderArgs(text_args, digits)


def longest_line(lines: list[DiffLine]) -> int:
    """Characters in the longest line, with tabs expanded to 4 columns."""
    return max((len(line.text.expandtabs(4)) for line in lines), default=0)


def is_changed(line: DiffLine) -> bool:
    return line.kind in CHANGED_KINDS


def change_groups(lines: list[DiffLine], span: int) -> list[int]:
    """First line index of every group of changes.

    A block of consecutive added/deleted lines joins the current group when it
    starts less than span lines below the group's first line, so changes that
    are visible together after jumping to a group count as one stop.
    """
    groups: list[int] = []
    previous_changed = False

    for index, line in enumerate(lines):
        changed = is_changed(line)

        if (
            changed
            and not previous_changed
            and (not groups or index >= groups[-1] + span)
        ):
            groups.append(index)

        previous_changed = changed

    return groups


def first_visible_change(lines: list[DiffLine], top: int, bottom: int) -> int | None:
    """Index of the first changed line between top and bottom (both included)."""

    return next(
        (i for i in range(top, min(bottom + 1, len(lines))) if is_changed(lines[i])),
        None,
    )


def group_in_view(
    groups: list[int], lines: list[DiffLine], top: int, bottom: int
) -> int | None:
    """The group the view stands in, or None when the view is above every group.

    That's the group holding the first visible change, or else the last group above the top line.
    """
    visible = first_visible_change(lines, top, bottom)
    anchor = top if visible is None else visible
    return next((group for group in reversed(groups) if group <= anchor), None)


def editor_line(lines: list[DiffLine], top: int, bottom: int) -> int:
    """Line number to open the editor at: first visible change, else the top visible line.

    Deleted lines have no new number, so the next line that has one is used.
    """
    if not lines:
        return 1

    visible = first_visible_change(lines, top, bottom)
    start = top if visible is None else visible

    for index in range(start, len(lines)):
        number = lines[index].new_no

        if number is not None:
            return number

    return next((line.new_no for line in reversed(lines) if line.new_no is not None), 1)


def anchor_index(lines: list[DiffLine], new_line: int) -> int | None:
    """Index of the first line at or after a new-file line number (to keep it in view across modes)."""

    return next(
        (
            i
            for i, line in enumerate(lines)
            if line.new_no is not None and line.new_no >= new_line
        ),
        None,
    )
