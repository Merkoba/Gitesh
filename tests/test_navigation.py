"""Tests for gitesh/navigation.py: stepping through the changed files."""

from gitesh.navigation import FileKey, next_after_removed, step_file
from gitesh.widgets.diff_view import FILE_NAV_KEYS, NAV_KEYS

KEYS: list[FileKey] = [
    ("/a", "one.py"),
    ("/a", "two.py"),
    ("/b", "three.py"),
    ("/b", "four.py"),
    ("/b", "five.py"),
]


def test_empty_list() -> None:
    assert step_file([], None, 1) is None
    assert step_file([], ("/a", "one.py"), -1) is None


def test_steps_within_repo() -> None:
    assert step_file(KEYS, ("/a", "one.py"), 1) == (1, False)
    assert step_file(KEYS, ("/b", "four.py"), -1) == (2, False)


def test_wraps_within_repo_instead_of_next_repo() -> None:
    assert step_file(KEYS, ("/a", "two.py"), 1) == (0, True)
    assert step_file(KEYS, ("/b", "five.py"), 1) == (2, True)
    assert step_file(KEYS, ("/b", "three.py"), -1) == (4, True)


def test_single_file_repo_wraps_to_itself() -> None:
    keys: list[FileKey] = [("/a", "one.py"), ("/b", "two.py")]
    assert step_file(keys, ("/b", "two.py"), 1) == (1, True)


def test_missing_file_starts_in_its_repo() -> None:
    assert step_file(KEYS, ("/b", "gone.py"), 1) == (2, False)
    assert step_file(KEYS, ("/b", "gone.py"), -1) == (4, False)


def test_no_current_repo_starts_at_ends() -> None:
    assert step_file(KEYS, None, 1) == (0, False)
    assert step_file(KEYS, None, -1) == (4, False)
    assert step_file(KEYS, ("/c", "x.py"), 1) == (0, False)


def test_arrow_key_bindings() -> None:
    assert NAV_KEYS == {"<Up>": -1, "<Down>": 1}
    assert FILE_NAV_KEYS == {"<Left>": -1, "<Right>": 1}
    assert NAV_KEYS.keys().isdisjoint(FILE_NAV_KEYS.keys())


def test_next_after_removed() -> None:
    assert next_after_removed(["a", "b", "c"], ["a", "c"], "b") == 1
    assert next_after_removed(["a", "b", "c"], ["a", "b"], "c") == 1
    assert next_after_removed(["a", "b", "c"], ["b", "c"], "a") == 0
    assert next_after_removed(["a"], [], "a") is None
    assert next_after_removed(["a", "b"], ["x", "y"], "missing") == 0
