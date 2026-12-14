"""Unified diff parsing and document building (gitesh/diff.py)."""

from __future__ import annotations

from gitesh.diff import (
    MAX_INLINE_LINE_CHARS,
    DiffDoc,
    DiffLine,
    build_doc,
    compute_inline_diffs,
    inline_line_diff,
    is_binary_diff,
    parse_unified,
    plain_lines,
)

RAW = """\
diff --git a/f.py b/f.py
index 111..222 100644
--- a/f.py
+++ b/f.py
@@ -1,4 +1,4 @@ def main():
 one
-two
+TWO
+extra
 three
"""


def test_parse_unified_numbers_lines() -> None:
    lines = parse_unified(RAW, keep_hunks=False)

    assert [(line.kind, line.text, line.old_no, line.new_no) for line in lines] == [
        ("ctx", "one", 1, 1),
        ("del", "two", 2, None),
        ("add", "TWO", None, 2),
        ("add", "extra", None, 3),
        ("ctx", "three", 3, 4),
    ]


def test_parse_unified_keeps_hunk_titles() -> None:
    lines = parse_unified(RAW, keep_hunks=True)
    assert lines[0].kind == "hunk"
    assert lines[0].text == "⋯  Lines 1 - 4   def main():"


def test_parse_unified_skips_file_headers_and_strips_cr() -> None:
    raw = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\r\n+b\r\n"
    lines = parse_unified(raw, keep_hunks=False)
    assert [(line.kind, line.text) for line in lines] == [("del", "a"), ("add", "b")]


def test_plain_lines_drops_final_newline() -> None:
    assert plain_lines("a\nb\n") == [
        DiffLine("ctx", "a", 1, 1),
        DiffLine("ctx", "b", 2, 2),
    ]


def test_is_binary_diff() -> None:
    assert is_binary_diff("Binary files a/x and b/x differ\n")
    assert not is_binary_diff(RAW)


def test_build_doc_falls_back_to_plain_content_in_full_mode() -> None:
    doc = build_doc("", "full", 1000, "empty", lambda: "x\ny\n")
    assert doc.notice is None
    assert [line.text for line in doc.lines] == ["x", "y"]


def test_build_doc_notices() -> None:
    assert build_doc("", "changes", 1000, "empty", lambda: "x").notice == "empty"
    assert build_doc("", "full", 1000, "empty", lambda: None).notice is not None
    assert "Binary" in (build_doc("", "full", 1000, "e", lambda: "a\0b").notice or "")
    assert "too large" in (build_doc("", "full", 2, "e", lambda: "abc").notice or "")
    assert "too large" in (build_doc(RAW, "full", 10, "e", lambda: None).notice or "")


def test_first_change() -> None:
    assert DiffDoc(parse_unified(RAW, keep_hunks=False)).first_change() == 1
    assert DiffDoc(plain_lines("a\n")).first_change() is None


def test_inline_line_diff_marks_changed_tokens() -> None:
    result = inline_line_diff("timeout = 10", "timeout = 20")
    assert result is not None
    _ratio, old_spans, new_spans = result
    assert old_spans == [(10, 12)]
    assert new_spans == [(10, 12)]


def test_inline_line_diff_skips_unrelated_and_long_lines() -> None:
    assert inline_line_diff("return x", "completely_different(1, 2, 3)") is None

    # Lines sharing only whitespace or punctuation must not produce checkerboard spans.
    assert inline_line_diff("    foo bar baz qux", "    one two three four") is None
    assert inline_line_diff("  and Quit.", "  fullscreen.") is None
    assert inline_line_diff("  ", "    ") is None

    # A pure indentation change on an otherwise identical line is still highlighted.
    indent = inline_line_diff("    foo()", "        foo()")
    assert indent is not None
    assert indent[1:] == ([(0, 4)], [(0, 8)])

    long_line = "a " * MAX_INLINE_LINE_CHARS
    assert inline_line_diff(long_line, long_line + "b") is None


def test_compute_inline_diffs_pairs_equal_and_unequal_blocks() -> None:
    # Unequal block: 1 deleted line matched against the closer of 2 added lines.
    lines = [
        DiffLine("del", "color = 'red'"),
        DiffLine("add", "# header comment"),
        DiffLine("add", "color = 'blue'"),
    ]

    compute_inline_diffs(lines)
    assert lines[0].inline == [(9, 12)]
    assert lines[1].inline == []
    assert lines[2].inline == [(9, 13)]

    # 2 deleted + 1 added: matches the closer deleted line.
    lines2 = [
        DiffLine("del", "# old comment"),
        DiffLine("del", "count = 1"),
        DiffLine("add", "count = 2"),
    ]

    compute_inline_diffs(lines2)
    assert lines2[0].inline == []
    assert lines2[1].inline == [(8, 9)]
    assert lines2[2].inline == [(8, 9)]


def test_build_doc_populates_inline_spans() -> None:
    raw = "@@ -1 +1 @@\n-value = 1\n+value = 2\n"
    doc = build_doc(raw, "changes", 1000, "empty", lambda: None)
    assert doc.lines[1].inline == [(8, 9)]
    assert doc.lines[2].inline == [(8, 9)]
