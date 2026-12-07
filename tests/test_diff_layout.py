"""Rendering arguments and navigation math of the diff view (gitesh/diff_layout.py)."""

from __future__ import annotations

from gitesh.diff import DiffLine
from gitesh.diff_layout import (
    anchor_index,
    build_render_args,
    change_groups,
    editor_line,
    group_in_view,
    longest_line,
    number_digits,
)


def doc_lines(kinds: str) -> list[DiffLine]:
    """Lines from a compact description: c = context, a = added, d = deleted, h = hunk.

    Line numbers are filled in like git would.
    """
    lines: list[DiffLine] = []
    old_no = 1
    new_no = 1

    for index, kind in enumerate(kinds):
        if kind == "c":
            lines.append(DiffLine("ctx", f"line {index}", old_no, new_no))
            old_no += 1
            new_no += 1
        elif kind == "a":
            lines.append(DiffLine("add", f"line {index}", None, new_no))
            new_no += 1
        elif kind == "d":
            lines.append(DiffLine("del", f"line {index}", old_no, None))
            old_no += 1
        else:
            lines.append(DiffLine("hunk", "⋯"))

    return lines


def test_render_args_merge_same_tags() -> None:
    args = build_render_args(doc_lines("ccc"))
    assert args.text == ["line 0\nline 1\nline 2\n", ("ctx",)]
    assert args.digits == 1


def test_render_args_syntax_spans() -> None:
    line = DiffLine("add", "def f", None, 10, spans=[(0, 3, "keyword")])
    args = build_render_args([line])
    assert args.text == ["def", ("add", "syn_keyword"), " f\n", ("add",)]
    assert args.gutter == ["    10  +\n", ("add",)]
    assert args.digits == 2


def test_render_args_hunk_gutter() -> None:
    args = build_render_args(doc_lines("h"))
    assert args.gutter == ["     ⋯\n", ("hunk",)]


def test_number_digits_and_longest_line() -> None:
    assert number_digits([]) == 1
    assert number_digits([DiffLine("del", "", 1234, None)]) == 4
    assert longest_line([DiffLine("ctx", "\tab"), DiffLine("ctx", "abc")]) == 6


def test_change_groups_split_by_span() -> None:
    lines = doc_lines("ccaacccdcccccccaa")

    # Blocks start at 2, 7 and 15.
    assert change_groups(lines, span=100) == [2]
    assert change_groups(lines, span=5) == [2, 7, 15]
    assert change_groups(lines, span=6) == [2, 15]


def test_change_groups_none() -> None:
    assert change_groups(doc_lines("ccc"), span=5) == []


def test_group_in_view() -> None:
    lines = doc_lines("ccaacccccccaacc")
    groups = [2, 11]

    # A visible change wins over the top line.
    assert group_in_view(groups, lines, 5, 12) == 11

    # No visible change: the last group above the top line.
    assert group_in_view(groups, lines, 5, 9) == 2

    # Above every change.
    assert group_in_view(groups, lines, 0, 1) is None


def test_editor_line() -> None:
    lines = doc_lines("ccdac")

    # The deleted line has no new number: the added line after it gives 3.
    assert editor_line(lines, 0, 4) == 3

    # No change in view: the top line.
    assert editor_line(lines, 1, 1) == 2
    assert editor_line([], 0, 0) == 1

    # Only deleted lines from the top: falls back to the last numbered line.
    assert editor_line(doc_lines("cd"), 1, 1) == 1


def test_anchor_index() -> None:
    lines = doc_lines("cdac")
    assert anchor_index(lines, 2) == 2
    assert anchor_index(lines, 99) is None
