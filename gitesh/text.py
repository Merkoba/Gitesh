"""Small text helpers shared by the messages and labels of the app."""

from __future__ import annotations


def plural(count: int, word: str) -> str:
    """The count with the word, plural unless it's 1: "1 file", "3 files"."""
    return f"{count} {word}{'' if count == 1 else 's'}"


def error_summary(exc: Exception, limit: int = 200) -> str:
    """First non-empty line of an error, shortened, for a notification body or a status line."""
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    text = lines[0] if lines else type(exc).__name__
    return text if len(text) <= limit else text[: limit - 1] + "…"
