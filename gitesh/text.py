"""Small text helpers shared by the messages and labels of the app."""

from __future__ import annotations


def plural(count: int, word: str) -> str:
    """The count with the word, plural unless it's 1: "1 file", "3 files"."""
    return f"{count} {word}{'' if count == 1 else 's'}"
