"""Unified diff parsing and document building (gitesh/diff.py)."""

from __future__ import annotations

from gitesh.diff import (
    DiffDoc,
    DiffLine,
    build_doc,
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
