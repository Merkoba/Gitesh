"""Syntax highlighting: token kinds, lexing lines and coloring diff documents."""

from __future__ import annotations

from gitesh.diff import DiffLine
from gitesh.syntax import MAX_HIGHLIGHT_LINE_CHARS, highlight_lines


def test_highlight_colors_known_language() -> None:
    lines = [DiffLine("add", "def main():", None, 1)]
    highlight_lines(lines, "a.py")
    assert (0, 3, "keyword") in lines[0].spans
    assert (4, 8, "function") in lines[0].spans


def test_highlight_skips_unknown_language() -> None:
    lines = [DiffLine("add", "def main():", None, 1)]
    highlight_lines(lines, "a.unknown-extension")
    assert lines[0].spans == []


def test_highlight_leaves_long_lines_plain() -> None:
    # One huge line (like a minified SVG) would freeze the Tk text widget.
    long_text = '<path d="M 0 0"/>' * (MAX_HIGHLIGHT_LINE_CHARS // 10)

    lines = [
        DiffLine("add", "<svg>", None, 1),
        DiffLine("add", long_text, None, 2),
        DiffLine("add", '<rect x="1"/>', None, 3),
    ]

    highlight_lines(lines, "a.svg")
    assert lines[0].spans
    assert lines[1].spans == []

    # Lines after the long one are still colored.
    assert lines[2].spans
