"""Tk-free layout computations for the diff view.

Everything here works on plain DiffLine lists and line indexes, so it can be
tested without a display: building the (text, tags) insert arguments for the
gutter and the text, grouping changes for Up/Down navigation, and picking
the lines used to anchor the view or open the editor.
"""

from __future__ import annotations

from dataclasses import dataclass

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
    """Insert arguments for the text and the gutter, and the digits of the widest line number."""

    text: InsertArgs
    gutter: InsertArgs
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


def build_render_args(lines: list[DiffLine]) -> RenderArgs:
    """Build the insert arguments of the whole document.

    Everything is inserted in one call per widget as (text, tags) pairs.
    Neighboring pieces with the same tags are merged, so a run of lines of
    the same kind without syntax colors becomes a single pair (much faster).
    Syntax spans get a syn_<kind> tag on top of the line kind's tag.
    """
    digits = number_digits(lines)
    text_args: InsertArgs = []
    gutter_args: InsertArgs = []
    text_pending = PendingInsert(text_args)
    gutter_pending = PendingInsert(gutter_args)

    for line in lines:
        kind = (line.kind,)
        old = "" if line.old_no is None else str(line.old_no)
        new = "" if line.new_no is None else str(line.new_no)
        pos = 0

        for start, end, token in line.spans:
            if start > pos:
                text_pending.add(line.text[pos:start], kind)

            text_pending.add(line.text[start:end], (line.kind, f"syn_{token}"))
            pos = end

        text_pending.add(line.text[pos:] + "\n", kind)

        if line.kind == "hunk":
            gutter_pending.add(" " * (digits * 2 + 3) + "⋯\n", kind)
        else:
            gutter_pending.add(
                f" {old:>{digits}} {new:>{digits}}  {SIGNS[line.kind]}\n", kind
            )

    text_pending.flush()
    gutter_pending.flush()
    return RenderArgs(text_args, gutter_args, digits)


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
