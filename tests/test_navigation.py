"""Tests for gitesh/navigation.py: stepping through the changed files."""

from gitesh.navigation import FileKey, step_file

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
