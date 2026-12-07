"""Find bar helpers: matching, match stepping and the counter text."""

from __future__ import annotations

from gitesh.find import count_text, find_matches, match_index


def test_find_matches_case_insensitive() -> None:
    assert find_matches("Repo repo\nREPO", "repo") == [(0, 4), (5, 9), (10, 14)]


def test_find_matches_literal_and_empty() -> None:
    assert find_matches("a.b axb", "a.b") == [(0, 3)]
    assert find_matches("anything", "") == []
    assert find_matches("anything", "zzz") == []


def test_match_index_forward_wraps() -> None:
    matches = [(0, 2), (10, 12), (20, 22)]
    assert match_index(matches, 0) == 0
    assert match_index(matches, 1) == 1
    assert match_index(matches, 21) == 0


def test_match_index_backward_wraps() -> None:
    matches = [(0, 2), (10, 12), (20, 22)]
    assert match_index(matches, 10, backwards=True) == 0
    assert match_index(matches, 0, backwards=True) == 2


def test_match_index_no_matches() -> None:
    assert match_index([], 5) is None


def test_count_text() -> None:
    assert count_text("", None, 0) == ""
    assert count_text("x", None, 0) == "No matches"
    assert count_text("x", 1, 7) == "2 of 7"
